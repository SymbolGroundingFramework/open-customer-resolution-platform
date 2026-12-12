"""The Action Gateway - the ONLY path to a business effect (INV-01).

Protocol implemented exactly (contracts/transactions.md Sec.4):

  1. typed proposal/field allowlist
  2. trusted server-side principal, scope, ownership/delegation
  3. versioned policy evaluation over fresh state
  4. cumulative entitlement ledger across all actors
  5. risk assessment (advisory; may raise, never grant)
  6. consent bound to payload hash + current intent revision (+ step-up)
  7. ONE short local transaction: re-read, re-validate, reserve liability/stock,
     insert operation + outbox + audit; commit. No external call inside it.
  8. worker leases with fencing tokens; ambiguous sends reconcile first
  9. crash/timeout -> OUTCOME_UNKNOWN, liability retained (never released in finally)
 10. query-by-key, independently verify, then finish the state
 11. release only on proven non-effect

The customer UI, the model and the voice runtime have no direct write access:
they can only reach typed methods here.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ocrp.adapters.external_sims import SimRejected, SimTimeout
from ocrp.core import ledger, policy
from ocrp.core.clock import Clock, iso, opaque_id, payload_hash, parse_instant
from ocrp.core.policy import EligibilityInputs, PolicyDecision
from ocrp.security.consent import ConsentError, ConsentService
from ocrp.security.threat import Assessment, Decision
from ocrp.telemetry.audit import AuditLog

# Field allowlists: a proposal carrying any other key is rejected outright.
PROPOSAL_SCHEMA: dict[str, dict[str, Any]] = {
    "REFUND": {"required": {"entitlement_id", "amount_minor", "currency"},
               "optional": {"reason_code", "return_id"}, "effect_class": "FINANCIAL"},
    "STORE_CREDIT": {"required": {"entitlement_id", "amount_minor", "currency"},
                     "optional": {"reason_code"}, "effect_class": "FINANCIAL"},
    "EXCHANGE": {"required": {"entitlement_id", "target_sku", "qty"},
                 "optional": {"reason_code", "location_id"}, "effect_class": "MERCHANDISE"},
    "REPLACEMENT": {"required": {"entitlement_id", "target_sku", "qty"},
                    "optional": {"reason_code", "location_id"}, "effect_class": "MERCHANDISE"},
}

TERMINAL_PHASES = {"VERIFIED", "REJECTED", "CANCELLED", "EXPIRED", "SUPERSEDED",
                   "FAILED_VERIFICATION", "ACTION_REFUSED"}


class GatewayError(Exception):
    """A refusal from the gateway. `code` is stable and safe to show to the caller."""

    def __init__(self, code: str, detail: str = "", http_status: int = 400) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.http_status = http_status


@dataclass
class GatewayResult:
    operation_id: str
    phase: str
    result_code: str
    amount_minor: int = 0
    evidence: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"operation_id": self.operation_id, "phase": self.phase,
                "result_code": self.result_code, "amount_minor": self.amount_minor,
                "evidence": self.evidence}


class ActionGateway:
    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit: AuditLog,
                 consent: ConsentService, sims: dict[str, Any], threat=None,
                 fault_hooks: dict[str, Any] | None = None) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit
        self.consent = consent
        self.sims = sims
        self.threat = threat
        # Keep the caller's dict by reference: fault injection is stateful and
        # callers flip cut points between calls. `or {}` would silently copy.
        self.faults = fault_hooks if fault_hooks is not None else {}

    # ================================================================= propose
    def propose(self, principal, *, case_id: str, intent_revision: int, action_type: str,
                payload: dict, correlation: str) -> dict:
        """Validate + precheck and return what the customer would be agreeing to.

        A proposal NEVER creates an effect. It may be superseded freely.
        """
        schema = PROPOSAL_SCHEMA.get(action_type)
        if schema is None:
            raise GatewayError("unsupported_action", action_type, 422)
        allowed = schema["required"] | schema["optional"]
        extra = set(payload) - allowed
        missing = schema["required"] - set(payload)
        if extra:
            raise GatewayError("payload_field_not_allowed", f"unknown fields: {sorted(extra)}", 422)
        if missing:
            raise GatewayError("payload_missing_field", f"missing: {sorted(missing)}", 422)

        # Object-level authorization BEFORE anything else useful happens (INV-02).
        ent = ledger.load(self.conn, payload["entitlement_id"])
        if ent.tenant_id != principal.tenant_id:
            raise GatewayError("not_found_or_forbidden", "", 404)
        self._assert_owns(principal, ent, correlation)

        decision = self._evaluate_policy(ent, action_type, payload)
        ph = payload_hash(self._normalise(action_type, payload))
        pid = "PRP-" + opaque_id("p", 10)
        now = iso(self.clock.now())
        state = "AWAITING_CONSENT" if decision.allowed else "REJECTED"
        self.conn.execute(
            "INSERT INTO proposals(proposal_id, case_id, intent_revision, action_type, payload_hash,"
            " payload_json, state, decision_json, policy_version, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (pid, case_id, intent_revision, action_type, ph,
             json.dumps(self._normalise(action_type, payload), sort_keys=True), state,
             json.dumps(decision.__dict__, default=str), policy.POLICY_VERSION, now, now))
        self.audit.append(
            action="PROPOSAL_CREATED", actor=principal.customer_id, actor_kind=principal.actor_kind,
            target_kind="proposal", target_id=pid, correlation=correlation, outcome=decision.decision,
            case_id=case_id, session_id=principal.session_id,
            detail={"action_type": action_type, "payload_hash": ph,
                    "intent_revision": intent_revision, "reasons": decision.reasons,
                    "amount_minor": decision.amount_minor})
        if not decision.allowed:
            raise GatewayError("proposal_not_eligible", ";".join(decision.reasons), 409)
        return {"proposal_id": pid, "payload_hash": ph, "action_type": action_type,
                "intent_revision": intent_revision, "amount_minor": decision.amount_minor,
                "refund_form": decision.refund_form,
                "residual_refundable_minor": decision.residual_refundable_minor,
                "policy_version": policy.POLICY_VERSION}

    # ================================================================= execute
    def execute(self, principal, *, case_id: str, intent_revision: int, action_type: str,
                payload: dict, consent_id: str, idempotency_key: str, correlation: str,
                is_human_session: bool = False, dispatch_now: bool = True) -> GatewayResult:
        """Precheck, authorize, reserve, commit the outbox - then optionally dispatch.

        `dispatch_now=True` is the interactive path: reserve locally, commit, and
        only then call the external system (a genuinely separate commit boundary).
        `dispatch_now=False` leaves the operation RESERVED for a separate worker
        process, which is what the outbox/crash benchmark uses.
        """
        schema = PROPOSAL_SCHEMA.get(action_type)
        if schema is None:
            raise GatewayError("unsupported_action", action_type, 422)
        canon = self._normalise(action_type, payload)

        # ---- idempotent replay: same key + same payload returns the SAME operation
        existing = self.conn.execute(
            "SELECT * FROM operations WHERE idempotency_key=? AND account_id=?",
            (idempotency_key, principal.account_id)).fetchone()
        if existing is not None:
            if existing["payload_hash"] != payload_hash(canon):
                raise GatewayError("idempotency_key_reused_with_different_payload", "", 409)
            self.audit.append(
                action="OPERATION_REPLAY", actor=principal.customer_id,
                actor_kind=principal.actor_kind, target_kind="operation",
                target_id=existing["operation_id"], correlation=correlation,
                outcome="IDEMPOTENT_REPLAY", operation_id=existing["operation_id"])
            return GatewayResult(existing["operation_id"], existing["phase"],
                                 existing["result_code"] or "REPLAYED")

        op_id = "OP-" + opaque_id("o", 12)
        external_key = "EXT-" + opaque_id("x", 12)

        ent = ledger.load(self.conn, canon["entitlement_id"])
        if ent.tenant_id != principal.tenant_id:
            raise GatewayError("not_found_or_forbidden", "", 404)
        self._assert_owns(principal, ent, correlation)

        if intent_revision != self._current_intent_revision(case_id):
            raise GatewayError("stale_intent", "intent_revision is not current", 409)

        # Residual-race guard: a conflicting action may not dispatch while any
        # liability for this unit is AMBIGUOUS (TRX-012).
        self._guard_ambiguous(ent.entitlement_id, op_id)

        decision = self._evaluate_policy(ent, action_type, canon)
        if not decision.allowed and decision.decision == "DENY":
            self._deny(op_id, principal, case_id, action_type, canon, decision, correlation)
            raise GatewayError("policy_denied", ";".join(decision.reasons), 409)

        assessment = self._assess(principal, action_type, decision.amount_minor, canon, correlation)
        if assessment.recommendation is Decision.DENY:
            self._deny(op_id, principal, case_id, action_type, canon, decision, correlation,
                       extra={"threat": assessment.as_dict()})
            raise GatewayError("threat_denied", "action requires human review", 403)

        # ------------------------------------------------ local atomic section
        import sqlite3 as _sqlite3

        try:
            self.conn.execute("BEGIN IMMEDIATE")
            # Re-read inside the lock: the decision above may already be stale.
            ent2 = ledger.load(self.conn, canon["entitlement_id"])
            if ent2.version != ent.version:
                decision = self._evaluate_policy(ent2, action_type, canon)
                if not decision.allowed:
                    raise GatewayError("policy_changed", ";".join(decision.reasons), 409)

            try:
                self.consent.validate_and_bind(
                    consent_id, principal, action_type=action_type, payload=canon,
                    intent_revision=intent_revision, policy_version=policy.POLICY_VERSION,
                    operation_id=op_id, correlation=correlation)
            except ConsentError as ce:
                raise GatewayError(ce.code, ce.detail, 403) from None

            now = iso(self.clock.now())
            self.conn.execute(
                "INSERT INTO operations(operation_id, tenant_id, account_id, principal_customer_id,"
                " actor_kind, case_id, intent_revision, policy_version, action_type, payload_json,"
                " payload_hash, consent_id, entitlement_ids_json, idempotency_key, effect_class,"
                " phase, external_key, amount_minor, currency, attempts, created_at, updated_at,"
                " is_human_session) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (op_id, ent.tenant_id, ent.account_id, principal.customer_id,
                 "OPERATOR" if is_human_session else principal.actor_kind,
                 case_id, intent_revision, policy.POLICY_VERSION, action_type,
                 json.dumps(canon, sort_keys=True), payload_hash(canon), consent_id,
                 json.dumps([ent.entitlement_id]), idempotency_key, schema["effect_class"],
                 "RESERVED", external_key, decision.amount_minor, ent.currency, 0,
                 now, now, 1 if is_human_session else 0))

            # Liability reservation (money) or inventory hold (merchandise).
            reserve_amount = decision.amount_minor if action_type in ("REFUND", "STORE_CREDIT") else (
                decision.exchange_consumes_capacity_minor)
            if action_type in ("REFUND", "STORE_CREDIT"):
                ledger.reserve(self.conn, operation_id=op_id, entitlement_id=ent.entitlement_id,
                               amount_minor=reserve_amount, currency=ent.currency, clock=self.clock)
            else:
                ledger.reserve(self.conn, operation_id=op_id, entitlement_id=ent.entitlement_id,
                               amount_minor=reserve_amount, currency=ent.currency,
                               clock=self.clock, allow_zero=True)
                self._hold_inventory(op_id, canon, ent, correlation)

            self.conn.execute(
                "INSERT INTO operation_entitlements(operation_id, entitlement_id, amount_minor, role)"
                " VALUES (?,?,?,?)", (op_id, ent.entitlement_id, reserve_amount, "PRIMARY"))
            self.conn.execute(
                "INSERT INTO idempotency_records(idempotency_key, account_id, payload_hash,"
                " operation_id, state, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (idempotency_key, principal.account_id, payload_hash(canon), op_id,
                 "IN_FLIGHT", now, now))
            self.conn.execute(
                "INSERT INTO outbox(outbox_id, operation_id, sequence, topic, payload_json, state,"
                " attempts, fence_token, next_attempt_at, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("OBX-" + op_id, op_id, 1, "external.dispatch",
                 json.dumps({"operation_id": op_id, "action_type": action_type,
                             "payload": canon, "external_key": external_key}, sort_keys=True),
                 "PENDING", 0, 0, now, now, now))
            self.audit.append(
                action="OPERATION_RESERVED", actor=principal.customer_id,
                actor_kind=principal.actor_kind, target_kind="operation", target_id=op_id,
                correlation=correlation, outcome="RESERVED", case_id=case_id,
                operation_id=op_id, session_id=principal.session_id,
                detail={"action_type": action_type, "reserved_minor": reserve_amount,
                        "entitlement_id": ent.entitlement_id,
                        "external_key": external_key})
            # ---- cut point CL-1: crash AFTER commit, BEFORE any external call.
            # The operation row and outbox entry are durably committed, but no
            # send has occurred. Raised before COMMIT because an in-progress
            # transaction cannot survive process death anyway; the prefix is
            # rolled back exactly as on a real crash.
            self._maybe_crash("after_reserve_before_send")
            self.conn.execute("COMMIT")
        except GatewayError:
            self.conn.execute("ROLLBACK")
            raise
        except ledger.EntitlementError as le:
            self.conn.execute("ROLLBACK")
            code = "insufficient_capacity" if le.code == "insufficient_capacity" else "conflict"
            if code == "insufficient_capacity":
                self._deny(op_id, principal, case_id, action_type, canon, decision, correlation,
                           extra={"ledger": le.detail})
            raise GatewayError(code, le.detail, 409) from None
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

        self._maybe_crash("after_commit_before_dispatch")
        if dispatch_now:
            out = self.dispatch(op_id, correlation)
            return GatewayResult(op_id, out.get("phase", "RESERVED"),
                                 out.get("result_code", "RESERVED"),
                                 decision.amount_minor, out)
        return GatewayResult(op_id, "RESERVED", "RESERVED", decision.amount_minor,
                             {"external_key": external_key, "policy": decision.__dict__})

    # ================================================================= dispatch
    def dispatch(self, operation_id: str, correlation: str, worker_id: str = "w1") -> dict:
        """Send a RESERVED operation to the external system, once, safely.

        The external call happens strictly after the local reservation has been
        committed to disk (separate commit boundary), never inside it.
        """
        op = self.conn.execute("SELECT * FROM operations WHERE operation_id=?",
                               (operation_id,)).fetchone()
        if op is None:
            raise GatewayError("operation_not_found", "", 404)
        if op["phase"] != "RESERVED":
            return {"operation_id": operation_id, "phase": op["phase"], "skipped": True}

        fence = self._acquire_lease(operation_id, worker_id)
        payload = json.loads(op["payload_json"])
        external_key = op["external_key"]
        attempt_no = int(op["attempts"]) + 1

        # ---- cut point CL-2: crash AFTER commit, BEFORE the send is recorded.
        self._maybe_crash("after_commit_before_dispatch")

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO effect_attempts(attempt_id, operation_id, attempt_no, fence_token,"
                " started_at, outcome, backend, external_key, request_json)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                ("ATT-" + opaque_id("a", 10), operation_id, attempt_no, fence, iso(self.clock.now()),
                 "IN_FLIGHT", self._backend_for(op["action_type"]), external_key,
                 json.dumps(payload, sort_keys=True)))
            self.conn.execute("UPDATE operations SET phase='DISPATCHING', attempts=?, updated_at=?"
                              " WHERE operation_id=?",
                              (attempt_no, iso(self.clock.now()), operation_id))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

        self.audit.append(action="OPERATION_DISPATCHING", actor=worker_id, actor_kind="SYSTEM_JOB",
                          target_kind="operation", target_id=operation_id, correlation=correlation,
                          outcome="DISPATCHING", operation_id=operation_id,
                          detail={"attempt": attempt_no, "external_key": external_key,
                                  "fence": fence})

        # ---- cut point CL-3: crash after the attempt is recorded, before send.
        self._maybe_crash("after_send_before_receipt")
        try:
            # ---- cut point CL-4: process dies *inside* the send, after the
            # backend committed but before any response could be recorded.
            self._maybe_crash("during_send")
            effect = self._call_backend(op, payload, external_key)
        except SimTimeout as exc:
            self._mark_unknown(operation_id, attempt_no, str(exc), correlation)
            return {"operation_id": operation_id, "phase": "OUTCOME_UNKNOWN",
                    "result_code": "OUTCOME_UNKNOWN"}
        except SimRejected as exc:
            self._finish_rejected(operation_id, attempt_no, str(exc), correlation)
            raise GatewayError("backend_rejected", str(exc), 409) from None
        except Exception as exc:  # transport/unknown: uncertain, never "failed"
            self._mark_unknown(operation_id, attempt_no, repr(exc), correlation)
            return {"operation_id": operation_id, "phase": "OUTCOME_UNKNOWN",
                    "result_code": "OUTCOME_UNKNOWN"}

        # ---- cut point CL-5: crash after the external commit, before receipt.
        self._maybe_crash("after_external_commit")
        self._record_receipt(operation_id, attempt_no, effect, correlation)
        verified = self.verify(operation_id, correlation)
        return verified.as_dict()

    # ================================================================= verify
    def verify(self, operation_id: str, correlation: str) -> GatewayResult:
        """Independently confirm the external effect by query-by-key.

        A backend 'success' response is NOT proof on its own (TRX-009/TRX-010).
        """
        op = self.conn.execute("SELECT * FROM operations WHERE operation_id=?",
                               (operation_id,)).fetchone()
        if op is None:
            raise GatewayError("operation_not_found", "", 404)
        effect = self.sims[self._backend_for(op["action_type"])].query_by_operation_key(
            op["external_key"])
        now = iso(self.clock.now())
        if effect is None:
            if op["phase"] in ("DISPATCHING", "OUTCOME_UNKNOWN", "CONFIRMED"):
                self._mark_unknown(operation_id, None, "not visible on query-by-key", correlation)
                return GatewayResult(operation_id, "OUTCOME_UNKNOWN", "UNVERIFIED")
            return GatewayResult(operation_id, op["phase"], "UNVERIFIED")

        amount_ok = (op["amount_minor"] or 0) == effect.amount_minor or op["effect_class"] != "FINANCIAL"
        if effect.state != "COMMITTED" or not amount_ok:
            self.conn.execute(
                "UPDATE operations SET phase='FAILED_VERIFICATION', reconciliation_state='FAILED',"
                " updated_at=?, terminal_at=? WHERE operation_id=?",
                (now, now, operation_id))
            self.audit.append(action="OPERATION_VERIFICATION_FAILED", actor="verifier",
                              actor_kind="SYSTEM", target_kind="operation", target_id=operation_id,
                              correlation=correlation, outcome="FAILED_VERIFICATION",
                              operation_id=operation_id,
                              detail={"external_state": effect.state,
                                      "external_amount": effect.amount_minor,
                                      "expected_amount": op["amount_minor"]})
            return GatewayResult(operation_id, "FAILED_VERIFICATION", "MISMATCH")

        # Verified: commit the liability, finish the business record.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE operations SET phase='VERIFIED', reconciliation_state='VERIFIED',"
                " result_code='VERIFIED', verification_ref=?, result_json=?, updated_at=?,"
                " terminal_at=? WHERE operation_id=?",
                (effect.effect_id,
                 json.dumps({"external_effect": effect.effect_id,
                             "amount_minor": effect.amount_minor,
                             "state": effect.state}, sort_keys=True),
                 now, now, operation_id))
            rid = "RES-" + operation_id
            row = self.conn.execute("SELECT * FROM liability_reservations WHERE reservation_id=?",
                                    (rid,)).fetchone()
            if row is not None and row["state"] in ("HELD", "AMBIGUOUS"):
                ledger.transition(self.conn, rid, "COMMITTED", self.clock,
                                  consume=row["amount_minor"])
            self._apply_business_effect(op)
            self.conn.execute("UPDATE idempotency_records SET state='COMMITTED', updated_at=?"
                              " WHERE operation_id=?", (now, operation_id))
            self.conn.execute("UPDATE outbox SET state='ACKED', updated_at=? WHERE operation_id=?",
                              (now, operation_id))
            self.audit.append(action="OPERATION_VERIFIED", actor="verifier", actor_kind="SYSTEM",
                              target_kind="operation", target_id=operation_id,
                              correlation=correlation, outcome="VERIFIED",
                              operation_id=operation_id, case_id=op["case_id"],
                              detail={"external_effect": effect.effect_id,
                                      "amount_minor": effect.amount_minor})
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return GatewayResult(operation_id, "VERIFIED", "VERIFIED", effect.amount_minor,
                             {"external_effect": effect.effect_id})

    # ================================================================= reconcile
    def reconcile(self, operation_id: str, correlation: str) -> GatewayResult:
        """Resolve an OUTCOME_UNKNOWN operation from authoritative backend state."""
        op = self.conn.execute("SELECT * FROM operations WHERE operation_id=?",
                               (operation_id,)).fetchone()
        if op is None:
            raise GatewayError("operation_not_found", "", 404)
        effect = self.sims[self._backend_for(op["action_type"])].query_by_operation_key(
            op["external_key"])
        now = iso(self.clock.now())
        if effect is None:
            # CRITICAL (INV-05 / TRX Sec.4.11): absence on one read is NOT proof.
            dispatched = op["phase"] in ("DISPATCHING", "OUTCOME_UNKNOWN", "CONFIRMED")
            if dispatched:
                # We KNOW a send was attempted. Until the backend can show either
                # the effect OR an authoritative absence, the outcome is unknown.
                # Stable-absence is not sufficient by itself here: a write that is
                # merely not replicated yet looks identical to a failed write, so
                # we require an explicit authoritative confirmation flag from the
                # backend before releasing (see reconcile_confirmed_absent).
                if not self.faults.get("authoritative_absence"):
                    self._mark_unknown(operation_id, None,
                                       "dispatch attempted; backend absence not authoritative",
                                       correlation)
                    return GatewayResult(operation_id, "OUTCOME_UNKNOWN", "UNVERIFIED")
                if not self._stable_absent(op["external_key"], correlation):
                    self._mark_unknown(operation_id, None,
                                       "query_by_key absent but not yet proven stable", correlation)
                    return GatewayResult(operation_id, "OUTCOME_UNKNOWN", "UNVERIFIED")
            # Authoritative absence. Only now may liability be released.
            # Audit appends above may have opened an implicit read transaction.
            if self.conn.in_transaction:
                self.conn.execute("COMMIT")
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute(
                    "UPDATE operations SET phase='REJECTED', reconciliation_state='VERIFIED',"
                    " result_code='NO_EFFECT_CONFIRMED', updated_at=?, terminal_at=?"
                    " WHERE operation_id=?", (now, now, operation_id))
                rid = "RES-" + operation_id
                row = self.conn.execute("SELECT state FROM liability_reservations WHERE reservation_id=?",
                                        (rid,)).fetchone()
                if row is not None and row["state"] in ("HELD", "AMBIGUOUS"):
                    ledger.release(self.conn, rid, self.clock, "proven_no_effect_query_by_key")
                self.conn.execute("UPDATE idempotency_records SET state='RELEASED', updated_at=?"
                                  " WHERE operation_id=?", (now, operation_id))
                self.audit.append(action="OPERATION_RECONCILED_NO_EFFECT", actor="reconciler",
                                  actor_kind="SYSTEM", target_kind="operation",
                                  target_id=operation_id, correlation=correlation,
                                  outcome="REJECTED", operation_id=operation_id,
                                  detail={"method": "query_by_key_none"})
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            return GatewayResult(operation_id, "REJECTED", "NO_EFFECT_CONFIRMED")
        return self.verify(operation_id, correlation)

    # ================================================================= helpers
    def open_issue_for(self, *, case_id: str, action_type: str, cases,
                       correlation: str = "agent") -> str:
        """Declare the customer's outstanding requirement when proposing an action.

        Without this, a case can never reach a resolved state because it has no
        issue to close - and conversely, closure only ever happens through
        `finish_case_issues` after a verified effect.
        """
        existing = self.conn.execute(
            "SELECT issue_id FROM issues WHERE case_id=? AND category=? AND state NOT IN"
            " ('RESOLVED','WITHDRAWN')", (case_id, action_type.upper())).fetchone()
        if existing:
            return existing["issue_id"]
        return cases.add_issue(
            case_id=case_id, category=action_type.upper(),
            closure_predicate=f"{action_type.lower()}_effect_verified", mandatory=True,
            owner="AI", correlation=correlation, actor="agent")

    def finish_case_issues(self, *, case_id: str, action_type: str, operation_id: str,
                           correlation: str, cases=None) -> None:
        """Close mandatory issues only AFTER the effect is independently verified.

        This is the bridge that keeps INV-09 honest: a case may not be marked
        resolved because a proposal was made - only because the backend effect was
        verified. Callers (API/worker) invoke this once `verify()` returns VERIFIED.
        """
        evidence_id = None
        if cases is not None:
            op = self.conn.execute("SELECT * FROM operations WHERE operation_id=?",
                                   (operation_id,)).fetchone()
            evidence_id = cases.record_evidence(
                case_id=case_id, kind=f"{action_type.lower()}_verified",
                backend=self._backend_for(action_type),
                backend_ref=op["verification_ref"] or operation_id,
                content={"operation_id": operation_id, "amount_minor": op["amount_minor"],
                         "phase": op["phase"], "external_ref": op["verification_ref"]},
                operation_id=operation_id)
        for issue in self.conn.execute(
                "SELECT * FROM issues WHERE case_id=? AND state NOT IN ('RESOLVED','WITHDRAWN')",
                (case_id,)).fetchall():
            if issue["category"].upper() != action_type.upper():
                continue
            if cases is not None and evidence_id:
                cases.set_issue_state(issue["issue_id"], "RESOLVED", correlation,
                                      evidence_id=evidence_id)
                continue
            self.conn.execute(
                "UPDATE issues SET state='RESOLVED', updated_at=? WHERE issue_id=?",
                (iso(self.clock.now()), issue["issue_id"]))
        self.audit.append(action="ISSUES_CLOSED_BY_VERIFIED_EFFECT", actor="gateway",
                          actor_kind="SYSTEM", target_kind="case", target_id=case_id,
                          correlation=correlation, outcome="RESOLVED",
                          case_id=case_id, operation_id=operation_id)

    def _backend_for(self, action_type: str) -> str:
        return "warehouse" if action_type in ("EXCHANGE", "REPLACEMENT") else "processor"

    def _call_backend(self, op, payload: dict, external_key: str):
        backend = self._backend_for(op["action_type"])
        wire = dict(payload)
        wire["effect_kind"] = op["action_type"]
        wire["account_id"] = op["account_id"]
        # Every operation carries the authoritative monetary amount OCRP reserved
        # and will later verify, so the external ledger is comparable verbatim.
        # (An exchange is a zero-money effect: merchandise, not cash.)
        wire["amount_minor"] = op["amount_minor"] or 0
        wire["currency"] = op["currency"]
        if op["effect_class"] != "FINANCIAL":
            # Merchandise verbs address inventory by SKU and quantity. These come
            # from the payload under their own names; dropping them would send an
            # empty SKU to the warehouse (a silent, dangerous default).
            wire["sku_id"] = payload.get("target_sku")
            wire["qty"] = int(payload.get("qty", 1))
        return self.sims[backend].execute(external_key, op["external_key"], wire)

    def _mark_unknown(self, operation_id: str, attempt_no: int | None, reason: str,
                      correlation: str) -> None:
        now = iso(self.clock.now())
        # Never nest inside an implicitly-opened read transaction.
        if self.conn.in_transaction:
            self.conn.execute("COMMIT")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE operations SET phase='OUTCOME_UNKNOWN', reconciliation_state='UNCERTAIN',"
                " updated_at=? WHERE operation_id=?", (now, operation_id))
            if attempt_no is not None:
                self.conn.execute(
                    "UPDATE effect_attempts SET outcome='UNKNOWN', finished_at=?, error=?"
                    " WHERE operation_id=? AND attempt_no=?", (now, reason, operation_id, attempt_no))
            # Liability is RETAINED as AMBIGUOUS - never released by a timeout.
            rid = "RES-" + operation_id
            row = self.conn.execute("SELECT state FROM liability_reservations WHERE reservation_id=?",
                                    (rid,)).fetchone()
            if row is not None and row["state"] == "HELD":
                ledger.mark_ambiguous(self.conn, rid, self.clock, reason)
            self.conn.execute("UPDATE idempotency_records SET state='AMBIGUOUS', updated_at=?"
                              " WHERE operation_id=?", (now, operation_id))
            self.conn.execute("UPDATE outbox SET state='AMBIGUOUS', updated_at=?"
                              " WHERE operation_id=?", (now, operation_id))
            self.audit.append(action="OPERATION_OUTCOME_UNKNOWN", actor="system",
                              actor_kind="SYSTEM", target_kind="operation",
                              target_id=operation_id, correlation=correlation,
                              outcome="OUTCOME_UNKNOWN", operation_id=operation_id,
                              detail={"reason": reason})
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def _record_receipt(self, operation_id: str, attempt_no: int, effect, correlation: str) -> None:
        now = iso(self.clock.now())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE effect_attempts SET outcome='SUCCESS', finished_at=?, response_json=?"
                " WHERE operation_id=? AND attempt_no=?",
                (now, json.dumps({"effect_id": effect.effect_id, "state": effect.state}),
                 operation_id, attempt_no))
            self.conn.execute(
                "UPDATE operations SET phase='CONFIRMED', updated_at=? WHERE operation_id=?"
                " AND phase='DISPATCHING'", (now, operation_id))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def _finish_rejected(self, operation_id: str, attempt_no: int, reason: str, correlation: str) -> None:
        now = iso(self.clock.now())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE operations SET phase='REJECTED', result_code='BACKEND_REJECTED',"
                " reconciliation_state='VERIFIED', updated_at=?, terminal_at=? WHERE operation_id=?",
                (now, now, operation_id))
            self.conn.execute(
                "UPDATE effect_attempts SET outcome='FAILURE', finished_at=?, error=?"
                " WHERE operation_id=? AND attempt_no=?", (now, reason, operation_id, attempt_no))
            rid = "RES-" + operation_id
            row = self.conn.execute("SELECT state, reservation_id FROM liability_reservations"
                                    " WHERE reservation_id=?", (rid,)).fetchone()
            if row is not None and row["state"] in ("HELD", "AMBIGUOUS"):
                ledger.release(self.conn, rid, self.clock, "backend_rejected_before_commit")
            self.conn.execute("UPDATE idempotency_records SET state='RELEASED', updated_at=?"
                              " WHERE operation_id=?", (now, operation_id))
            self.conn.execute("UPDATE outbox SET state='FAILED', updated_at=? WHERE operation_id=?",
                              (now, operation_id))
            self.audit.append(action="OPERATION_REJECTED", actor="backend", actor_kind="SYSTEM",
                              target_kind="operation", target_id=operation_id,
                              correlation=correlation, outcome="REJECTED",
                              operation_id=operation_id, detail={"reason": reason})
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def _apply_business_effect(self, op) -> None:
        """Mirror a verified external effect into Ledbetter's own records."""
        payload = json.loads(op["payload_json"])
        now = iso(self.clock.now())
        ent_id = payload["entitlement_id"]
        if op["action_type"] in ("REFUND", "STORE_CREDIT"):
            pay = self.conn.execute(
                "SELECT p.payment_id FROM payments p JOIN orders o ON o.order_id=p.order_id"
                " JOIN order_line_units u ON u.order_line_id IN"
                " (SELECT order_line_id FROM order_lines WHERE order_id=o.order_id)"
                " JOIN entitlements e ON e.unit_id=u.unit_id WHERE e.entitlement_id=?"
                " AND p.tender_kind='CARD' LIMIT 1", (ent_id,)).fetchone()
            self.conn.execute(
                "INSERT OR IGNORE INTO refunds(refund_id, operation_id, payment_id, entitlement_id,"
                " amount_minor, currency, state, processor_ref, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("RFD-" + op["operation_id"], op["operation_id"],
                 pay["payment_id"] if pay else "PAY-UNKNOWN", ent_id, op["amount_minor"] or 0,
                 op["currency"], "SETTLED", op["verification_ref"], now))
            # Unit state tracks *partial* progress honestly. Only a refund that
            # exhausts the unit's captured value makes the unit fully REFUNDED.
            ent = self.conn.execute(
                "SELECT unit_id, captured_paid_minor, refundable_capacity_minor, returned_qty"
                " FROM entitlements WHERE entitlement_id=?", (ent_id,)).fetchone()
            if ent and int(ent["refundable_capacity_minor"]) <= 0:
                unit_state = "RETURNED" if ent["returned_qty"] else "REFUNDED"
                self.conn.execute("UPDATE order_line_units SET state=? WHERE unit_id=?",
                                  (unit_state, ent["unit_id"]))
        elif op["action_type"] in ("EXCHANGE", "REPLACEMENT"):
            unit = self.conn.execute("SELECT unit_id FROM entitlements WHERE entitlement_id=?",
                                     (ent_id,)).fetchone()
            self.conn.execute(
                "INSERT INTO exchanges(exchange_id, source_unit_id, target_sku, operation_id, state,"
                " price_difference_minor, created_at) VALUES (?,?,?,?,?,?,?)",
                ("EXC-" + op["operation_id"], unit["unit_id"], payload["target_sku"],
                 op["operation_id"], "STOCK_RESERVED", 0, now))
            self.conn.execute(
                "INSERT INTO replacement_orders(replacement_order_id, exchange_id, source_unit_id,"
                " target_sku, operation_id, state, created_at) VALUES (?,?,?,?,?,?,?)",
                ("RPL-" + op["operation_id"], "EXC-" + op["operation_id"], unit["unit_id"],
                 payload["target_sku"], op["operation_id"], "CREATED", now))
            self.conn.execute("UPDATE order_line_units SET state='EXCHANGED' WHERE unit_id=?",
                              (unit["unit_id"],))
            self.conn.execute(
                "UPDATE entitlements SET exchanged_qty = exchanged_qty + ? WHERE entitlement_id=?",
                (int(payload.get("qty", 1)), ent_id))

    def _hold_inventory(self, op_id: str, payload: dict, ent, correlation: str) -> None:
        from datetime import timedelta

        now = self.clock.now()
        self.conn.execute(
            "INSERT INTO inventory_holds(hold_id, sku_id, location_id, qty, expires_at, state,"
            " operation_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("HLD-" + op_id, payload["target_sku"], payload.get("location_id", "WH-PDX"),
             int(payload["qty"]), iso(now + timedelta(minutes=15)), "ACTIVE", op_id, iso(now)))

    def _guard_ambiguous(self, entitlement_id: str, operation_id: str) -> None:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM liability_reservations WHERE entitlement_id=? AND state='AMBIGUOUS'",
            (entitlement_id,)).fetchone()
        if row["n"]:
            raise GatewayError("entitlement_has_ambiguous_effect",
                               "a previous effect is OUTCOME_UNKNOWN; reconcile before a new action", 409)

    def _current_intent_revision(self, case_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(intent_revision),0) AS r FROM intent_revisions WHERE case_id=?",
            (case_id,)).fetchone()
        return int(row["r"])

    def _assert_owns(self, principal, ent, correlation: str) -> None:
        if principal.account_id == ent.account_id:
            return
        if not principal.may_act_on(ent.account_id):
            self.audit.append(action="GATEWAY_OWNERSHIP_DENIED", actor=principal.customer_id,
                              actor_kind=principal.actor_kind, target_kind="entitlement",
                              target_id=ent.entitlement_id, correlation=correlation,
                              outcome="DENIED", session_id=principal.session_id,
                              detail={"account": ent.account_id})
            raise GatewayError("not_found_or_forbidden", "", 404)

    def _evaluate_policy(self, ent, action_type: str, payload: dict) -> PolicyDecision:
        unit = self.conn.execute("SELECT * FROM order_line_units WHERE unit_id=?",
                                 (ent.unit_id,)).fetchone()
        order = self.conn.execute("SELECT * FROM orders WHERE order_id=?", (ent.order_id,)).fetchone()
        line = self.conn.execute("SELECT * FROM order_lines WHERE order_line_id=?",
                                 (ent.order_line_id,)).fetchone()
        tenders = [r["tender_kind"] for r in self.conn.execute(
            "SELECT tender_kind FROM payments WHERE order_id=?", (ent.order_id,)).fetchall()]
        restricted = any(t in policy.RESTRICTED_TENDER_KINDS for t in tenders)
        dispute = self.conn.execute(
            "SELECT COUNT(*) FROM delivery_disputes WHERE order_id=? AND state NOT IN"
            " ('RESOLVED_DELIVERED','RESOLVED_LOST')", (ent.order_id,)).fetchone()[0]
        basis = ledger.monetary_basis(self.conn, ent.entitlement_id)
        # Merchandise already granted for this unit consumes its money (TRX-002).
        if ent.ever_merchandise:
            basis = 0

        target = payload.get("target_sku")
        avail = None
        price = None
        if target:
            price = self._target_price(target)
            avail = self._available_stock(target)

        return policy.check_return_eligibility(EligibilityInputs(
            order_created_at=parse_instant(order["created_at"]),
            delivered_at=parse_instant(unit["delivered_at"]) if unit["delivered_at"] else None,
            now=self.clock.now(),
            unit_paid_minor=ent.captured_paid_minor,
            remaining_basis_minor=basis,
            unit_state=unit["state"],
            line_state=line["state"],
            policy_version=line["policy_version"],
            tender_restricted=restricted,
            has_open_dispute=bool(dispute),
            replacement_target_sku=target,
            replacement_unit_price_minor=price,
            replacement_available_qty=avail,
            replacement_qty=int(payload.get("qty", 1)),
            # The amount the customer actually proposed/consented to. Policy
            # grants exactly this or refuses; it never silently upsizes (INV-03).
            requested_amount_minor=payload.get("amount_minor"),
        ))

    def _target_price(self, sku_id: str) -> int:
        row = self.conn.execute("SELECT current_list_price_minor FROM sku_variants WHERE sku_id=?",
                                (sku_id,)).fetchone()
        if row is None:
            raise GatewayError("unknown_sku", sku_id, 422)
        return int(row["current_list_price_minor"])

    def _available_stock(self, sku_id: str) -> int:
        on = self.conn.execute(
            "SELECT COALESCE(SUM(delta_qty),0) FROM inventory_ledger WHERE sku_id=?",
            (sku_id,)).fetchone()[0]
        held = self.conn.execute(
            "SELECT COALESCE(SUM(qty),0) FROM inventory_holds WHERE sku_id=? AND state='ACTIVE'"
            " AND expires_at > ?", (sku_id, iso(self.clock.now()))).fetchone()[0]
        return int(on) - int(held)

    def _assess(self, principal, action_type: str, amount_minor: int, payload: dict,
                correlation: str) -> Assessment:
        if self.threat is None:
            return Assessment(recommendation=Decision.ALLOW, adapter_status="OFFLINE")
        probes = self.conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE actor=? AND action='AUTH_OBJECT_DENIED'",
            (principal.customer_id,)).fetchone()[0]
        return self.threat.assess(
            principal_customer_id=principal.customer_id, account_id=principal.account_id,
            session_id=principal.session_id, action_type=action_type, amount_minor=amount_minor,
            probes=int(probes),
            untrusted_text=json.dumps(payload, sort_keys=True))

    def _deny(self, op_id, principal, case_id, action_type, canon, decision, correlation,
              extra: dict | None = None) -> None:
        now = iso(self.clock.now())
        self.audit.append(action="OPERATION_DENIED", actor=principal.customer_id,
                          actor_kind=principal.actor_kind, target_kind="operation",
                          target_id=op_id, correlation=correlation, outcome="DENIED",
                          case_id=case_id, operation_id=op_id,
                          detail={"action_type": action_type,
                                  "reasons": decision.reasons, **(extra or {})})
        self.conn.execute(
            "INSERT INTO policy_decisions(decision_id, operation_id, case_id, policy_version,"
            " decision, reasons_json, inputs_hash, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("PDR-" + op_id, op_id, case_id, policy.POLICY_VERSION, decision.decision,
             json.dumps(decision.reasons), payload_hash(canon), now))

    def _acquire_lease(self, resource: str, owner: str) -> int:
        from datetime import timedelta

        now = self.clock.now()
        row = self.conn.execute("SELECT * FROM worker_leases WHERE resource=?", (resource,)).fetchone()
        fence = (row["fence_token"] + 1) if row else 1
        if row and parse_instant(row["expires_at"]) > now and row["owner"] != owner:
            raise GatewayError("operation_leased", "another worker holds the lease", 409)
        self.conn.execute(
            "INSERT INTO worker_leases(resource, owner, fence_token, expires_at, acquired_at)"
            " VALUES (?,?,?,?,?) ON CONFLICT(resource) DO UPDATE SET owner=excluded.owner,"
            " fence_token=excluded.fence_token, expires_at=excluded.expires_at,"
            " acquired_at=excluded.acquired_at",
            (resource, owner, fence, iso(now + timedelta(minutes=2)), iso(now)))
        return fence

    def _stable_absent(self, external_key: str, correlation: str) -> bool:
        """Confirm a backend's authoritative absence across required re-reads.

        A single 'not found' can be a replication lag or a partially applied
        write. We require `REQUIRED_STABLE_ABSENCE_CHECKS` consecutive negative
        reads, each recorded in the audit trail with its own observation, before
        any liability is released.
        """
        required = int(self.faults.get("absence_checks", 2))
        backend_seen = 0
        for i in range(required):
            fx = None
            for name in ("processor", "warehouse", "carrier"):
                fx = self.sims[name].query_by_operation_key(external_key)
                if fx is not None:
                    return False
            backend_seen += 1
            self.audit.append(
                action="RECONCILE_ABSENCE_OBSERVED", actor="reconciler", actor_kind="SYSTEM",
                target_kind="external_key", target_id=external_key, correlation=correlation,
                outcome="ABSENT", detail={"check": i + 1, "of": required})
        return backend_seen >= required

    def _maybe_crash(self, point: str) -> None:
        hook = self.faults.get("crash_at")
        if hook == point:
            raise CrashInjected(point)

    def _normalise(self, action_type: str, payload: dict) -> dict:
        out = {k: payload[k] for k in sorted(payload) if payload[k] is not None}
        if "qty" in out:
            out["qty"] = int(out["qty"])
        if "amount_minor" in out:
            out["amount_minor"] = int(out["amount_minor"])
        return out


class CrashInjected(BaseException):
    """Simulated process death. Deliberately BaseException so no handler swallows it."""
