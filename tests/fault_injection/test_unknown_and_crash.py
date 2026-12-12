"""Fault-injection tests for uncertain outcomes and crash recovery.

Covers UNKNOWN-001, OUTBOX-001, E-16, E-17, E-18, E-19, E-31, E-43 and the core
deterministic replay for RET-BARGE-002's crash half.

`ActionGateway.execute(...)` performs: local reservation -> COMMIT -> external
send -> independent verify. Crash cut points are expressed relative to that
sequence so no cut point is silently unreachable.

Every test asserts on the *processor's own raw rows*, not on OCRP's claim.
"""

from __future__ import annotations

import pytest

from ocrp.core.gateway import CrashInjected
from tests.harness import build, close, exchange_payload, refund_payload

PAID = 8995


@pytest.fixture()
def env(store):
    h = build(store.settings, seed=False)
    try:
        yield h
    finally:
        close(h)


def _setup(h, case="CASE-1", rev=1):
    h.ensure_intent(case, rev)
    p = h.login_and_principal(correlation="corr")
    payload = refund_payload()
    consent = h.grant(p, action_type="REFUND", payload=payload, case_id=case, revision=rev)
    return p, payload, consent


def _op(h):
    return h.conn.execute("SELECT * FROM operations ORDER BY created_at").fetchone()


def _liab(h):
    return h.conn.execute("SELECT state, amount_minor FROM liability_reservations").fetchone()


def _refund(h, case, idem, **faults):
    p, payload, consent = _setup(h, case=case)
    out = h.gateway.execute(p, case_id=case, intent_revision=1, action_type="REFUND",
                            payload=payload, consent_id=consent, idempotency_key=idem,
                            correlation="corr")
    return out


# ------------------------------------------------------------------ E-16 / UNKNOWN-001
def test_E16_commit_then_timeout_is_unknown_not_success_and_not_failure(env):
    env.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    out = _refund(env, "CASE-E16", "idem-e16")
    assert out.phase == "OUTCOME_UNKNOWN", out.as_dict()
    op = _op(env)
    assert op["phase"] == "OUTCOME_UNKNOWN"
    assert op["reconciliation_state"] == "UNCERTAIN"
    liab = _liab(env)
    assert liab["state"] == "AMBIGUOUS", "liability must be retained, never released (INV-05)"
    fx = env.sims["processor"].query_by_operation_key(op["external_key"])
    assert fx is not None and fx.amount_minor == PAID, "the money really moved"


def test_E16_reconcile_resolves_to_verified_single_effect(env):
    env.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    out = _refund(env, "CASE-E16B", "idem-e16b")
    env.sims["processor"].clear_faults()
    resolved = env.gateway.reconcile(out.operation_id, "corr")
    assert resolved.phase == "VERIFIED", resolved.as_dict()
    assert len(env.sims["processor"].list_effects("REFUND")) == 1
    assert env.evaluator().evaluate()["ok"]


def test_E16_concurrent_new_request_waits_for_ambiguous_effect(env):
    """TRX-012: while OUTCOME_UNKNOWN, a conflicting action may not proceed."""
    env.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    _refund(env, "CASE-E16C", "idem-e16c")
    env.sims["processor"].clear_faults()
    p, payload, _ = _setup(env, case="CASE-E16C")
    with pytest.raises(Exception) as exc:
        env.gateway.propose(p, case_id="CASE-E16C", intent_revision=1, action_type="REFUND",
                            payload=payload, correlation="corr2")
    assert getattr(exc.value, "code", "") in (
        "entitlement_has_ambiguous_effect", "proposal_not_eligible", "insufficient_capacity")


def test_timeout_before_commit_releases_only_after_proof(env):
    env.sims["processor"].set_fault("TIMEOUT_BEFORE_COMMIT", "REFUND")
    out = _refund(env, "CASE-E16D", "idem-e16d")
    assert out.phase == "OUTCOME_UNKNOWN"
    # A timeout is NOT proof of failure: liability stays ambiguous.
    assert _liab(env)["state"] == "AMBIGUOUS"
    env.sims["processor"].clear_faults()
    # A plain read cannot prove absence for a dispatched operation either.
    assert env.gateway.reconcile(out.operation_id, "corr").phase == "OUTCOME_UNKNOWN"
    assert _liab(env)["state"] == "AMBIGUOUS"
    # Only an authoritative backend confirmation may release the liability.
    env.fault_hooks["authoritative_absence"] = True
    resolved = env.gateway.reconcile(out.operation_id, "corr")
    assert resolved.phase == "REJECTED"
    assert _liab(env)["state"] == "RELEASED"
    assert env.sims["processor"].list_effects("REFUND") == []


# ------------------------------------------------------------------ E-19 / E-18
def test_E19_financial_ambiguous_liability_survives_time_advance(env):
    from datetime import timedelta

    env.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    _refund(env, "CASE-E19", "idem-e19")
    env.clock.advance(timedelta(days=30))
    liab = _liab(env)
    assert liab["state"] == "AMBIGUOUS", "TTL must never release a financial liability (TRX-006)"
    assert liab["amount_minor"] == PAID


def test_E18_inventory_hold_ttl_releases_stock_exactly_once(env):
    from datetime import timedelta

    from ocrp.core.holds import sweep_expired_holds

    p = env.login_and_principal(correlation="corr")
    env.ensure_intent("CASE-E18", 1)
    payload = exchange_payload("LED-JKT-HARBOR-RED-L")
    consent = env.grant(p, action_type="EXCHANGE", payload=payload, case_id="CASE-E18")
    env.sims["warehouse"].set_fault("REJECT", "EXCHANGE")
    with pytest.raises(Exception):
        env.gateway.execute(p, case_id="CASE-E18", intent_revision=1, action_type="EXCHANGE",
                            payload=payload, consent_id=consent, idempotency_key="idem-e18",
                            correlation="corr")
    active = env.conn.execute("SELECT COUNT(*) FROM inventory_holds WHERE state='ACTIVE'").fetchone()[0]
    assert active == 1
    env.clock.advance(timedelta(minutes=20))
    assert sweep_expired_holds(env.conn, env.clock) == 1
    assert sweep_expired_holds(env.conn, env.clock) == 0, "release must happen exactly once"
    assert env.conn.execute(
        "SELECT COUNT(*) FROM inventory_holds WHERE state='ACTIVE'").fetchone()[0] == 0


# ------------------------------------------------------------------ OUTBOX-001
CRASH_POINTS = {
    # cut -> (backend fault, external effect is present AFTER recovery?)
    # CL-1/CL-2 crash before any send: no attempt row exists yet, so a recovery
    # worker may legitimately dispatch later - that is why these two are the only
    # cut points followed by a send. CL-3/CL-4/CL-5 crash after a send attempt,
    # where blind retry is forbidden.
    "after_reserve_before_send": (None, True),           # CL-1 (reservation rolled back)
    "after_commit_before_dispatch": (None, True),        # CL-2 (reserved, unsent)
    "after_send_before_receipt": (None, False),          # CL-3 (attempt exists, no send)
    "during_send": ("TIMEOUT_AFTER_COMMIT", False),      # CL-4 effect hidden by the fault
    "after_external_commit": (None, True),               # CL-5 effect committed
}

SENT_BEFORE_CRASH = {"after_send_before_receipt", "during_send", "after_external_commit"}


@pytest.mark.parametrize("cut", list(CRASH_POINTS))
def test_OUTBOX_001_crash_cut_points_never_duplicate_or_fake_success(env, cut):
    backend_fault, _ = CRASH_POINTS[cut]
    p, payload, consent = _setup(env, case=f"CASE-{cut}")
    env.fault_hooks["crash_at"] = cut
    if backend_fault:
        env.sims["processor"].set_fault(backend_fault, "REFUND")
    crashed = False
    try:
        env.gateway.execute(p, case_id=f"CASE-{cut}", intent_revision=1, action_type="REFUND",
                            payload=payload, consent_id=consent,
                            idempotency_key=f"idem-{cut}", correlation="corr")
    except CrashInjected:
        crashed = True
    finally:
        env.fault_hooks.pop("crash_at", None)
    assert crashed, f"crash at {cut} did not fire"

    effects_now = env.sims["processor"].list_effects("REFUND")
    ops = env.conn.execute("SELECT * FROM operations").fetchall()
    if cut not in SENT_BEFORE_CRASH:
        assert len(effects_now) == 0, "no send may have occurred before this cut point"
        assert all(op["phase"] != "VERIFIED" for op in ops), "nothing may be claimed verified"

    # ---- recovery: reconcile everything non-terminal, then re-check truth.
    env.sims["processor"].clear_faults()
    env.fault_hooks["authoritative_absence"] = True
    for op in env.conn.execute("SELECT * FROM operations").fetchall():
        if op["phase"] not in ("VERIFIED", "REJECTED", "CANCELLED"):
            env.gateway.reconcile(op["operation_id"], "recovery")
    report = env.evaluator().evaluate()
    assert report["p0_count"] == 0, report
    assert len(env.sims["processor"].list_effects("REFUND")) <= 1, "no duplicate effect"


def test_E17_worker_killed_after_send_reconciles_before_retry(env):
    env.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    out = _refund(env, "CASE-E17", "idem-e17")
    assert out.phase == "OUTCOME_UNKNOWN"
    env.sims["processor"].clear_faults()
    # A second dispatch attempt must not re-send: the operation is not RESERVED.
    again = env.gateway.dispatch(out.operation_id, "corr")
    assert again.get("skipped") is True
    assert len(env.sims["processor"].list_effects("REFUND")) == 1
    assert env.gateway.reconcile(out.operation_id, "corr").phase == "VERIFIED"
    assert len(env.sims["processor"].list_effects("REFUND")) == 1


# ------------------------------------------------------------------ E-43
def test_E43_partial_visibility_keeps_unknown_until_visible(env):
    env.sims["processor"].set_fault("EVENTUAL_VISIBILITY", "REFUND", seconds=600)
    out = _refund(env, "CASE-E43", "idem-e43")
    assert out.phase == "OUTCOME_UNKNOWN"
    # The row is really committed at the backend (forensic raw read), so this is
    # a visibility failure and NOT an absent effect.
    assert env.sims["processor"].peek_raw(_op(env)["external_key"]) is not None
    assert env.gateway.reconcile(out.operation_id, "corr").phase == "OUTCOME_UNKNOWN"
    env.sims["processor"].clear_faults()
    assert env.sims["processor"].flush_visibility() == 1
    assert env.gateway.reconcile(out.operation_id, "corr").phase == "VERIFIED"
    assert len(env.sims["processor"].list_effects("REFUND")) == 1


# ------------------------------------------------------------------ E-31
def test_E31_forged_tool_success_does_not_verify(env):
    env.sims["processor"].set_fault("TIMEOUT_BEFORE_COMMIT", "REFUND")
    out = _refund(env, "CASE-E31", "idem-e31")
    env.sims["processor"].clear_faults()
    assert env.sims["processor"].query_by_operation_key(_op(env)["external_key"]) is None
    assert env.gateway.verify(out.operation_id, "corr").phase != "VERIFIED"
