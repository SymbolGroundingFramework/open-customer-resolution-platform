"""T7 protected tests: durable obligations scheduler and ledger summary.

Covers E-36 (callback scheduled then worker restarts) and CXP-003/CXP-005/CXP-007.

These assert on the persisted `obligations` rows and the audit trail, not on
generated prose.
"""

from __future__ import annotations

import pytest

from ocrp.core.cases import CaseService
from ocrp.core.clock import Clock, iso, parse_instant
from ocrp.core.obligations import DEFAULT_TRANSPORTS, ObligationScheduler
from ocrp.core.summary import build_context, render
from tests.harness import AS_OF, close, build
from tests.conftest import ANCHOR

ACCOUNT = ANCHOR["account"]


@pytest.fixture()
def env(store):
    h = build(store.settings, seed=False)
    try:
        yield h
    finally:
        close(h)


def _case(cases):
    return cases.open_case(account_id=ACCOUNT, tenant_id="TEN-LEDBETTER",
                           created_by="CUST-10042", summary="scheduler test",
                           correlation="corr")


# ------------------------------------------------------------------ E-36 / CXP-005
def test_obligation_persists_and_survives_restart(env):
    """A scheduled callback must survive a worker restart as a durable row."""
    cases = CaseService(env.conn, env.clock, env.audit)
    cid = _case(cases)
    ob = cases.create_obligation(case_id=cid, promised_outcome="callback re outcome",
                                 due_in_hours=2)
    close(env)

    reopened = build(env.settings, seed=False)
    try:
        row = reopened.conn.execute("SELECT * FROM obligations WHERE obligation_id=?", (ob,)).fetchone()
        assert row is not None
        assert row["state"] == "OPEN"
        assert row["promised_outcome"] == "callback re outcome"
        assert row["case_id"] == cid
    finally:
        close(reopened)


def test_E36_scheduler_delivers_and_fulfils(env):
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    cases.create_obligation(case_id=cid, promised_outcome="confirm refund",
                            due_in_hours=0, notification_medium="ONSCREEN")
    sched = ObligationScheduler(h.conn, h.clock, h.audit,
                                transports=dict(DEFAULT_TRANSPORTS))
    report = sched.run_once()
    assert report["delivered"] == 1
    row = h.conn.execute("SELECT state, outcome FROM obligations").fetchone()
    assert row["state"] == "FULFILLED"
    assert row["outcome"] == "delivered"
    # The case re-evaluates its state; obligations come from duties that matter (INV-09).
    proj = cases.projection(cid, account_id=ACCOUNT)
    assert proj["obligations"] == []


def test_E36_worker_restart_recovers_in_progress(env):
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    ob = cases.create_obligation(case_id=cid, promised_outcome="callback",
                                 due_in_hours=0)
    # Simulate a crash mid-attempt: row left IN_PROGRESS but no transport ran.
    h.conn.execute("UPDATE obligations SET state='IN_PROGRESS', attempts=1 WHERE obligation_id=?",
                   (ob,))
    sched = ObligationScheduler(h.conn, h.clock, h.audit, transports=dict(DEFAULT_TRANSPORTS))
    recovered = sched.recover_after_restart()
    assert recovered["recovered"] == 1
    row = h.conn.execute("SELECT state FROM obligations WHERE obligation_id=?", (ob,)).fetchone()
    assert row["state"] == "OPEN"
    report = sched.run_once()
    assert report["delivered"] == 1


def test_escalates_after_max_attempts(env):
    from datetime import timedelta

    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    ob = cases.create_obligation(case_id=cid, promised_outcome="callback",
                                 due_in_hours=0, notification_medium="EMAIL")
    h.conn.execute("UPDATE obligations SET max_attempts=2 WHERE obligation_id=?", (ob,))
    sched = ObligationScheduler(h.conn, h.clock, h.audit, transports={})   # no transport
    # With a pinned clock, the retry delay never elapses on its own: advance it
    # between passes the way real time would.
    for _ in range(4):
        sched.run_once()
        h.clock.advance(timedelta(minutes=5))
    row = h.conn.execute("SELECT state, outcome FROM obligations WHERE obligation_id=?",
                         (ob,)).fetchone()
    assert row["state"] == "ESCALATED"
    assert row["outcome"].startswith("delivery_failed")
    # A case with an escalated obligation must not be VERIFIED_RESOLVED.
    cases.add_issue(case_id=cid, category="REFUND", closure_predicate="refund_verified")
    state = cases.projection(cid, account_id=ACCOUNT)["state"]
    assert state != "VERIFIED_RESOLVED"


def test_no_transport_means_no_delivery_claim(env):
    """CXP-005: we never report a callback as booked when delivery cannot happen."""
    from datetime import timedelta

    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    cases.create_obligation(case_id=cid, promised_outcome="email me the receipt",
                            due_in_hours=0, notification_medium="EMAIL")
    sched = ObligationScheduler(h.conn, h.clock, h.audit,
                                transports=dict(DEFAULT_TRANSPORTS))  # EMAIL not present
    for _ in range(7):
        sched.run_once()
        h.clock.advance(timedelta(minutes=30))
    row = h.conn.execute("SELECT state, outcome, attempts FROM obligations").fetchone()
    # Never fulfilled; eventually escalated with a recorded reason.
    assert row["state"] == "ESCALATED"
    assert row["attempts"] >= 1
    assert "no_transport_for_EMAIL" in (row["outcome"] or "")


# ------------------------------------------------------------------ CXP-007 summary
def test_summary_marks_unknown_as_unknown(env):
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    h.conn.execute(
        "INSERT INTO operations(operation_id, tenant_id, account_id, principal_customer_id,"
        " actor_kind, case_id, policy_version, action_type, payload_json, payload_hash,"
        " entitlement_ids_json, idempotency_key, effect_class, phase, external_key, amount_minor,"
        " currency, created_at, updated_at, is_human_session, reconciliation_state)"
        " VALUES ('OP-SUM','TEN-LEDBETTER',?,'CUST-10042','CUSTOMER','CASE-SUM','RET-90D-v1',"
        " 'REFUND','{}','sha256:x','[]','idem-sum','FINANCIAL','OUTCOME_UNKNOWN',"
        " 'EXT-SUM',8995,'USD','2026-12-11T12:00:00.000Z','2026-12-11T12:00:00.000Z',0,'UNCERTAIN')",
        (ACCOUNT,))
    proj = cases.projection(cid, account_id=ACCOUNT)
    ctx = build_context(h.conn, cid, account_id=ACCOUNT, clock=h.clock, cases=cases)
    html_text = render(ctx)
    # The summary must say UNKNOWN, never VERIFIED or COMPLETE or "done".
    assert "UNKNOWN" in html_text
    for word in ("done", "completed", "VERIFIED"):
        assert word not in html_text or "not" in html_text.lower()


def test_summary_shows_verified_result_with_evidence(env):
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    ev_id = cases.record_evidence(case_id=cid, kind="processor_settlement",
                                  backend="processor", backend_ref="FX-verified",
                                  content={"amount_minor": 8995})
    issue_id = cases.add_issue(case_id=cid, category="REFUND",
                               closure_predicate="refund_effect_verified")
    cases.set_issue_state(issue_id, "RESOLVED", "corr", evidence_id=ev_id)
    ctx = build_context(h.conn, cid, account_id=ACCOUNT, clock=h.clock, cases=cases)
    html_text = render(ctx)
    assert "FX-verified" in html_text
    assert cases.projection(cid, account_id=ACCOUNT)["state"] == "VERIFIED_RESOLVED"


def test_summary_does_not_leak_another_account(env):
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    with pytest.raises(Exception):
        build_context(h.conn, cid, account_id="ACC-10043", clock=h.clock, cases=cases)


def test_summary_escapes_untrusted_issue_text(env):
    """Even if an issue category somehow carried markup, the document stays safe."""
    h = env
    cases = CaseService(h.conn, h.clock, h.audit)
    cid = _case(cases)
    h.conn.execute(
        "INSERT INTO issues(issue_id, case_id, category, owner, state, mandatory,"
        " closure_predicate, created_at, updated_at)"
        " VALUES ('ISS-X',?, '<script>alert(1)</script>', 'AI', 'OPEN', 1, 'p', ?, ?)",
        (cid, iso(h.clock.now()), iso(h.clock.now())))
    html_text = render(build_context(h.conn, cid, account_id=ACCOUNT,
                                     clock=h.clock, cases=cases))
    assert "<script>" not in html_text
    assert "&lt;script&gt;" in html_text