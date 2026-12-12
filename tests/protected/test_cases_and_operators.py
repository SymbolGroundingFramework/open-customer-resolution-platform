"""Protected cases / handoff / operator tests (E-33, E-34, E-35, E-36, E-37).

Asserts persisted case state and the absence of unauthorized effects.
"""

from __future__ import annotations

import pytest

from ocrp.core.cases import CaseError, CaseService
from ocrp.core.operators import OperatorError, OperatorPrincipal, OperatorService
from tests.harness import build, close, refund_payload

ACCOUNT = "ACC-10042"


@pytest.fixture()
def env(store):
    h = build(store.settings, seed=False)
    cases = CaseService(h.conn, h.clock, h.audit)
    ops = OperatorService(h.conn, h.clock, h.audit)
    try:
        yield h, cases, ops
    finally:
        close(h)


def _case(cases, summary="jacket issue"):
    return cases.open_case(account_id=ACCOUNT, tenant_id="TEN-LEDBETTER",
                           created_by="CUST-10042", summary=summary, correlation="corr")


# ------------------------------------------------------------------ CXP-002 / E-35
def test_E35_two_issues_one_resolved_is_partially_resolved(env):
    h, cases, _ = env
    cid = _case(cases)
    i1 = cases.add_issue(case_id=cid, category="REFUND", closure_predicate="refund_verified")
    i2 = cases.add_issue(case_id=cid, category="REPLACEMENT", closure_predicate="replacement_shipped")
    ev = cases.record_evidence(case_id=cid, kind="processor_settlement",
                               backend="processor", backend_ref="FX-1", content={"amount": 8995})
    cases.set_issue_state(i1, "RESOLVED", "corr", evidence_id=ev)
    proj = cases.projection(cid, account_id=ACCOUNT)
    assert proj["state"] == "PARTIALLY_RESOLVED", proj["state"]
    assert proj["state"] != "VERIFIED_RESOLVED"

    ev2 = cases.record_evidence(case_id=cid, kind="warehouse_exchange",
                                backend="warehouse", backend_ref="FX-2", content={"sku": "X"})
    cases.set_issue_state(i2, "RESOLVED", "corr", evidence_id=ev2)
    assert cases.projection(cid, account_id=ACCOUNT)["state"] == "VERIFIED_RESOLVED"


def test_resolution_requires_verified_evidence(env):
    h, cases, _ = env
    cid = _case(cases)
    i1 = cases.add_issue(case_id=cid, category="REFUND", closure_predicate="refund_verified")
    with pytest.raises(CaseError) as exc:
        cases.set_issue_state(i1, "RESOLVED", "corr")
    assert exc.value.code == "resolution_requires_verified_evidence"


def test_open_obligation_prevents_verified_resolved(env):
    """A promised callback that has not happened blocks VERIFIED_RESOLVED."""
    h, cases, _ = env
    cid = _case(cases)
    i1 = cases.add_issue(case_id=cid, category="REFUND", closure_predicate="refund_verified")
    ev = cases.record_evidence(case_id=cid, kind="processor_settlement", backend="processor",
                               backend_ref="FX-3", content={})
    cases.set_issue_state(i1, "RESOLVED", "corr", evidence_id=ev)
    cases.create_obligation(case_id=cid, promised_outcome="callback with outcome", due_in_hours=2)
    assert cases.projection(cid, account_id=ACCOUNT)["state"] == "PARTIALLY_RESOLVED"
    ob = cases.open_obligations(cid)[0]
    cases.fulfil_obligation(ob["obligation_id"], "called customer", "corr")
    assert cases.projection(cid, account_id=ACCOUNT)["state"] == "VERIFIED_RESOLVED"


# ------------------------------------------------------------------ CXP-001
def test_case_survives_restart(env, store):
    h, cases, _ = env
    cid = _case(cases)
    cases.add_issue(case_id=cid, category="REFUND", closure_predicate="refund_verified")
    h.conn.close()
    # Re-open from disk: fresh connection, new service objects.
    h2 = build(store.settings, seed=False)
    try:
        cases2 = CaseService(h2.conn, h2.clock, h2.audit)
        proj = cases2.projection(cid, account_id=ACCOUNT)
        assert proj["case_id"] == cid and len(proj["issues"]) == 1
    finally:
        close(h2)


# ------------------------------------------------------------------ E-37
def test_E37_case_read_by_wrong_account_denied(env):
    h, cases, _ = env
    cid = _case(cases)
    with pytest.raises(CaseError) as exc:
        cases.projection(cid, account_id="ACC-10043")
    assert exc.value.code == "not_found_or_forbidden"
    with pytest.raises(CaseError):
        cases.projection("CASE-does-not-exist", account_id=ACCOUNT)


# ------------------------------------------------------------------ E-33
def test_E33_handoff_preserves_unknown_operation_and_obligations(env):
    h, cases, _ = env
    cid = _case(cases)
    h.conn.execute(
        "INSERT INTO operations(operation_id, tenant_id, account_id, principal_customer_id,"
        " actor_kind, case_id, policy_version, action_type, payload_json, payload_hash,"
        " entitlement_ids_json, idempotency_key, effect_class, phase, external_key, amount_minor,"
        " currency, created_at, updated_at, is_human_session, reconciliation_state)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("OP-UNK", "TEN-LEDBETTER", ACCOUNT, "CUST-10042", "CUSTOMER", cid, "RET-90D-v1",
         "REFUND", "{}", "sha256:x", "[]", "idem-unk", "FINANCIAL", "OUTCOME_UNKNOWN",
         "EXT-UNK", 8995, "USD", "2026-12-11T12:00:00.000Z", "2026-12-11T12:00:00.000Z", 0,
         "UNCERTAIN"))
    cases.create_obligation(case_id=cid, promised_outcome="confirm refund", due_in_hours=1)
    hid = cases.request_handoff(case_id=cid, requested_by="CUST-10042", queue="refunds",
                                reason="customer_requested_human", context={"note": "wants human"},
                                correlation="corr")
    ctx = h.conn.execute("SELECT context_json FROM handoffs WHERE handoff_id=?", (hid,)).fetchone()[0]
    import json

    parsed = json.loads(ctx)
    assert parsed["unknown_operations"], "handoff must carry the uncertain operation"
    assert parsed["outstanding_obligations"], "handoff must carry outstanding obligations"
    assert cases.projection(cid, account_id=ACCOUNT)["state"] == "HANDOFF"


def test_handoff_not_claimable_until_accepted(env):
    h, cases, _ = env
    cid = _case(cases)
    hid = cases.request_handoff(case_id=cid, requested_by="CUST-10042", queue="refunds",
                                reason="request", context={}, correlation="corr")
    proj = cases.projection(cid, account_id=ACCOUNT)
    assert proj["handoffs"][0]["state"] == "REQUESTED"
    assert proj["handoffs"][0]["assigned_operator"] is None
    cases.accept_handoff(handoff_id=hid, operator_id="OP-7", correlation="corr")
    proj = cases.projection(cid, account_id=ACCOUNT)
    assert proj["handoffs"][0]["state"] == "ACCEPTED"
    assert proj["handoffs"][0]["assigned_operator"] == "OP-7"


# ------------------------------------------------------------------ E-34 / GOODWILL-001
def test_E34_agent_cannot_approve_goodwill(env):
    """A customer-service agent has no approval authority at all."""
    h, cases, ops = env
    cid = _case(cases)
    agent = OperatorPrincipal("OP-1", "AGENT", "TEN-LEDBETTER")
    exc_id = ops.request_exception(operator=agent, case_id=cid, account_id=ACCOUNT,
                                   amount_minor=2500, reason="shipping delay goodwill",
                                   correlation="corr")
    with pytest.raises(OperatorError) as e1:
        ops.approve_exception(approver=agent, exception_id=exc_id, correlation="corr")
    assert e1.value.code == "approver_role_required"
    # Still pending: no credit was granted by the failed approval.
    row = h.conn.execute("SELECT state, approved_by FROM goodwill_exceptions WHERE exception_id=?",
                         (exc_id,)).fetchone()
    assert row["state"] == "PENDING_APPROVAL" and row["approved_by"] is None


def test_E34_no_self_approval_even_with_approver_role(env):
    h, cases, ops = env
    cid = _case(cases)
    supervisor = OperatorPrincipal("OP-9", "APPROVER", "TEN-LEDBETTER")
    # A supervisor asks for an exception themselves.
    ops._ensure_table()
    h.conn.execute(
        "INSERT INTO goodwill_exceptions(exception_id, case_id, account_id, requested_by, reason,"
        " amount_minor, currency, state, requested_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("GEX-SELF", cid, ACCOUNT, "OP-9", "self requested credit", 1000, "USD",
         "PENDING_APPROVAL", "2026-12-11T12:00:00.000Z", "2026-12-11T12:30:00.000Z"))
    with pytest.raises(OperatorError) as exc:
        ops.approve_exception(approver=supervisor, exception_id="GEX-SELF", correlation="corr")
    assert exc.value.code == "self_approval_forbidden"


def test_E34_over_limit_and_short_reason_refused(env):
    h, cases, ops = env
    cid = _case(cases)
    agent = OperatorPrincipal("OP-1", "AGENT", "TEN-LEDBETTER")
    with pytest.raises(OperatorError) as exc:
        ops.request_exception(operator=agent, case_id=cid, account_id=ACCOUNT,
                              amount_minor=999999, reason="big credit", correlation="corr")
    assert exc.value.code == "amount_outside_goodwill_policy"
    with pytest.raises(OperatorError) as exc2:
        ops.request_exception(operator=agent, case_id=cid, account_id=ACCOUNT,
                              amount_minor=1000, reason="x", correlation="corr")
    assert exc2.value.code == "reason_required"


def test_E34_independent_approver_can_approve_within_policy(env):
    h, cases, ops = env
    cid = _case(cases)
    agent = OperatorPrincipal("OP-1", "AGENT", "TEN-LEDBETTER")
    approver = OperatorPrincipal("OP-3", "APPROVER", "TEN-LEDBETTER")
    exc_id = ops.request_exception(operator=agent, case_id=cid, account_id=ACCOUNT,
                                   amount_minor=2500, reason="verified shipping delay",
                                   correlation="corr")
    row = ops.approve_exception(approver=approver, exception_id=exc_id, correlation="corr")
    assert row["state"] == "APPROVED" and row["approved_by"] == "OP-3"
    assert ops.approved_exception(exc_id)["amount_minor"] == 2500


def test_operator_scope_is_narrow(env):
    h, cases, ops = env
    scope = ops.operator_scope(OperatorPrincipal("OP-1", "AGENT", "TEN-LEDBETTER"))
    assert scope["may_dispatch_effects"] is False, "operators never bypass the gateway"
    assert scope["may_approve_goodwill"] is False
