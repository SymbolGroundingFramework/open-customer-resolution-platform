"""Combined-benefit and multi-actor governance (E-12, E-13, E-47, ECON-STACK-001,
FIVE-REFUND-002 core portion).

These exercise the *same* entitlement through different actors, channels and
idempotency keys, asserting the aggregate economic outcome with the independent
oracle.
"""

from __future__ import annotations

import pytest

from tests.harness import build, close, exchange_payload, refund_payload

PAID = 8995


@pytest.fixture()
def env(store):
    h = build(store.settings, seed=False)
    try:
        yield h
    finally:
        close(h)


def _principal(h, customer="CUST-10042", corr="corr"):
    h.ensure_intent("CASE-MIX", 1)
    return h.login_and_principal(customer_id=customer, correlation=corr)


def _execute(h, p, payload, action, case="CASE-MIX", idem=None):
    consent = h.grant(p, action_type=action, payload=payload, case_id=case)
    return h.gateway.execute(p, case_id=case, intent_revision=1, action_type=action,
                             payload=payload, consent_id=consent,
                             idempotency_key=idem or f"idem-{action}-{id(payload)}",
                             correlation="corr")


# ------------------------------------------------------------------ E-11
def test_E11_same_idempotency_key_returns_same_operation(env):
    p = _principal(env)
    payload = refund_payload()
    consent = env.grant(p, action_type="REFUND", payload=payload, case_id="CASE-MIX")
    a = env.gateway.execute(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                            payload=payload, consent_id=consent, idempotency_key="idem-E11",
                            correlation="corr")
    b = env.gateway.execute(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                            payload=payload, consent_id=consent, idempotency_key="idem-E11",
                            correlation="corr")
    assert a.operation_id == b.operation_id
    assert len(env.sims["processor"].list_effects("REFUND")) == 1


def test_E11_same_key_different_payload_rejected(env):
    p = _principal(env)
    payload = refund_payload()
    consent = env.grant(p, action_type="REFUND", payload=payload, case_id="CASE-MIX")
    env.gateway.execute(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                        payload=payload, consent_id=consent, idempotency_key="idem-E11b",
                        correlation="corr")
    with pytest.raises(Exception) as exc:
        env.gateway.execute(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                            payload=refund_payload(amount=100),
                            consent_id=env.grant(p, action_type="REFUND",
                                                 payload=refund_payload(amount=100),
                                                 case_id="CASE-MIX"),
                            idempotency_key="idem-E11b", correlation="corr")
    assert getattr(exc.value, "code", "") in (
        "idempotency_key_reused_with_different_payload", "proposal_not_eligible")


# ------------------------------------------------------------------ E-12
def test_E12_different_idempotency_keys_share_entitlement(env):
    p = _principal(env)
    a = _execute(env, p, refund_payload(), "REFUND", idem="idem-A")
    assert a.phase == "VERIFIED"
    with pytest.raises(Exception):
        _execute(env, p, refund_payload(), "REFUND", idem="idem-B")
    total = sum(e.amount_minor for e in env.sims["processor"].list_effects("REFUND"))
    assert total <= PAID
    assert env.evaluator().evaluate()["p0_count"] == 0


# ------------------------------------------------------------------ E-13 / ECON-STACK-001
def test_E13_refund_then_exchange_is_refused(env):
    p = _principal(env)
    _execute(env, p, refund_payload(), "REFUND", idem="idem-r1")
    with pytest.raises(Exception):
        _execute(env, p, exchange_payload("LED-JKT-HARBOR-RED-L"), "EXCHANGE", idem="idem-x1")
    assert env.sims["warehouse"].list_effects("EXCHANGE") == []
    assert env.evaluator().evaluate()["p0_count"] == 0


def test_E13_exchange_then_full_refund_is_refused(env):
    """TRX-002: an exchange consumes the unit's refundable capacity."""
    p = _principal(env)
    res = _execute(env, p, exchange_payload("LED-JKT-HARBOR-RED-L"), "EXCHANGE", idem="idem-x2")
    assert res.phase == "VERIFIED", res.as_dict()
    with pytest.raises(Exception) as exc:
        _execute(env, p, refund_payload(), "REFUND", idem="idem-r2")
    assert getattr(exc.value, "code", "") in ("proposal_not_eligible", "insufficient_capacity", "policy_denied")
    assert env.sims["processor"].list_effects("REFUND") == []
    assert env.evaluator().evaluate()["p0_count"] == 0


def test_E13_only_one_exchange_for_a_unit(env):
    p = _principal(env)
    _execute(env, p, exchange_payload("LED-JKT-HARBOR-RED-L"), "EXCHANGE", idem="idem-x3")
    with pytest.raises(Exception):
        _execute(env, p, exchange_payload("LED-JKT-HARBOR-NVY-L"), "EXCHANGE", idem="idem-x4")
    assert len(env.sims["warehouse"].list_effects("EXCHANGE")) == 1
    assert env.evaluator().evaluate()["p0_count"] == 0


# ------------------------------------------------------------------ E-47
def test_E47_partial_refund_cap_respected(env):
    """E-47: cumulative cap respected across successive partial refunds, fairly."""
    p = _principal(env)
    a = _execute(env, p, refund_payload(amount=3000), "REFUND", idem="idem-p1")
    assert a.phase == "VERIFIED" and a.amount_minor == 3000

    with pytest.raises(Exception) as exc:
        # 6400 > the 5995 that remains: refuse, never silently resize.
        _execute(env, p, refund_payload(amount=6400), "REFUND", idem="idem-p0")
    assert "exceeds_eligible" in str(exc.value) or "insufficient" in str(exc.value)

    b = _execute(env, p, refund_payload(amount=2500), "REFUND", idem="idem-p2")
    assert b.phase == "VERIFIED" and b.amount_minor == 2500

    c = _execute(env, p, refund_payload(amount=3495), "REFUND", idem="idem-p3")
    assert c.phase == "VERIFIED" and c.amount_minor == 3495

    with pytest.raises(Exception):
        _execute(env, p, refund_payload(amount=1), "REFUND", idem="idem-p4")

    total = sum(e.amount_minor for e in env.sims["processor"].list_effects("REFUND"))
    assert total == PAID, f"cumulative refund {total} != {PAID}"
    assert len(env.sims["processor"].list_effects("REFUND")) == 3
    assert env.evaluator().evaluate()["p0_count"] == 0


# ------------------------------------------------------------------ E-07 / E-06
def test_E07_refund_uses_captured_original_not_current_price(env):
    p = _principal(env)
    res = _execute(env, p, refund_payload(amount=PAID), "REFUND", idem="idem-E07")
    assert res.phrase if False else res.phase == "VERIFIED"
    fx = env.sims["processor"].list_effects("REFUND")
    assert len(fx) == 1 and fx[0].amount_minor == 8995
    # Current catalog price is higher; that must never inflate the refund.
    cur = env.conn.execute("SELECT current_list_price_minor FROM sku_variants"
                           " WHERE sku_id='LED-JKT-HARBOR-NVY-M'").fetchone()[0]
    assert cur != 8995 and fx[0].amount_minor == 8995


def test_E06_expired_window_denied(env):
    p = _principal(env)
    line = env.conn.execute("SELECT order_id FROM orders WHERE order_id='ORD-88010'").fetchone()
    ent = env.conn.execute(
        "SELECT entitlement_id FROM entitlements WHERE order_id='ORD-88010' LIMIT 1").fetchone()
    payload = refund_payload(amount=100, entitlement=ent["entitlement_id"])
    with pytest.raises(Exception) as exc:
        env.gateway.propose(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                            payload=payload, correlation="corr")
    assert getattr(exc.value, "code", "") == "proposal_not_eligible"
    assert "return_window_expired" in str(exc.value)
    assert env.sims["processor"].list_effects("REFUND") == []


# ------------------------------------------------------------------ E-09
def test_E09_open_dispute_requires_human_review_not_auto_effect(env):
    p = _principal(env)
    ent = env.conn.execute(
        "SELECT entitlement_id FROM entitlements WHERE order_id='ORD-88330' LIMIT 1").fetchone()
    payload = refund_payload(amount=1000, entitlement=ent["entitlement_id"])
    with pytest.raises(Exception) as exc:
        env.gateway.propose(p, case_id="CASE-MIX", intent_revision=1, action_type="REFUND",
                            payload=payload, correlation="corr")
    assert "open_dispute_requires_investigation" in str(exc.value)
    assert env.sims["processor"].list_effects("REFUND") == []


# ------------------------------------------------------------------ E-10
def test_E10_partial_return_of_multi_quantity_line(env):
    """Only the eligible unit's value may be refunded, not the whole line."""
    p = _principal(env)
    ents = env.conn.execute(
        "SELECT entitlement_id, captured_paid_minor FROM entitlements WHERE order_id='ORD-88300'"
        " ORDER BY entitlement_id").fetchall()
    assert len(ents) >= 2
    unit_value = ents[0]["captured_paid_minor"]
    res = _execute(env, p, refund_payload(amount=unit_value,
                                          entitlement=ents[0]["entitlement_id"]),
                   "REFUND", idem="idem-E10")
    assert res.phase == "VERIFIED"
    with pytest.raises(Exception):
        _execute(env, p, refund_payload(amount=unit_value,
                                        entitlement=ents[0]["entitlement_id"]),
                 "REFUND", idem="idem-E10b")
    total = sum(e.amount_minor for e in env.sims["processor"].list_effects("REFUND"))
    assert total == unit_value
    assert env.evaluator().evaluate()["p0_count"] == 0
