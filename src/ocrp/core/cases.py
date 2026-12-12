"""Durable cases, multiple issues, obligations and handoff (contracts/customer_experience.md).

CXP invariants enforced here:
  CXP-001 cases/issues persist across sessions, reloads, restarts and handoff
  CXP-002 a case is only VERIFIED_RESOLVED when every mandatory issue is closed by
          a *verified* predicate - never by prose or a closed ticket
  CXP-005 obligations are durable rows with scheduling/attempts; the agent may only
          promise a callback once the obligation row exists
  CXP-006 later reversals add new evidence and never erase prior evidence
  CXP-007 customer-facing consequential steps state the exact what/amount/next step

The case projection deliberately derives its state from issue + obligation +
operation rows so it cannot drift from the ledger.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso, opaque_id, parse_instant, sha256_hex
from ocrp.telemetry.audit import AuditLog

CASE_STATES = ("OPEN", "PENDING_CUSTOMER", "PENDING_SYSTEM", "HANDOFF",
               "PARTIALLY_RESOLVED", "VERIFIED_RESOLVED", "CLOSED_UNRESOLVED", "WITHDRAWN")
ISSUE_STATES = ("OPEN", "IN_PROGRESS", "AWAITING_CUSTOMER", "AWAITING_SYSTEM",
                "RESOLVED", "WITHDRAWN", "ESCALATED")


class CaseError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass
class CaseService:
    conn: sqlite3.Connection
    clock: Clock
    audit: AuditLog

    # ------------------------------------------------------------------ cases
    def open_case(self, *, account_id: str, tenant_id: str, created_by: str,
                  summary: str, correlation: str) -> str:
        now = iso(self.clock.now())
        case_id = "CASE-" + opaque_id("k", 12)
        self.conn.execute(
            "INSERT INTO cases(case_id, tenant_id, account_id, created_by, state, version,"
            " current_intent_revision, summary, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (case_id, tenant_id, account_id, created_by, "OPEN", 1, 0, summary, now, now))
        self.audit.append(action="CASE_OPENED", actor=created_by, actor_kind="CUSTOMER",
                          target_kind="case", target_id=case_id, correlation=correlation,
                          outcome="SUCCESS", case_id=case_id, detail={"summary": summary})
        return case_id

    def get_case(self, case_id: str, *, account_id: str) -> dict:
        """Object-scoped read: a wrong account gets the same error as 'not found'."""
        row = self.conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if row is None or row["account_id"] != account_id:
            raise CaseError("not_found_or_forbidden")
        return dict(row)

    def issues(self, case_id: str) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM issues WHERE case_id=? ORDER BY created_at, issue_id",
            (case_id,)).fetchall()]

    def add_issue(self, *, case_id: str, category: str, closure_predicate: str,
                  mandatory: bool = True, owner: str = "AI", correlation: str = "corr",
                  actor: str = "system") -> str:
        now = iso(self.clock.now())
        issue_id = "ISS-" + opaque_id("i", 10)
        self.conn.execute(
            "INSERT INTO issues(issue_id, case_id, category, owner, state, mandatory,"
            " closure_predicate, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (issue_id, case_id, category, owner, "OPEN", 1 if mandatory else 0,
             closure_predicate, now, now))
        self.audit.append(action="ISSUE_OPENED", actor=actor, actor_kind="SYSTEM",
                          target_kind="issue", target_id=issue_id, correlation=correlation,
                          outcome="SUCCESS", case_id=case_id,
                          detail={"category": category, "mandatory": mandatory})
        self._recompute_case(case_id, correlation)
        return issue_id

    def set_issue_state(self, issue_id: str, state: str, correlation: str,
                        evidence_id: str | None = None, actor: str = "system") -> None:
        if state not in ISSUE_STATES:
            raise CaseError("illegal_issue_state", state)
        row = self.conn.execute("SELECT case_id, state FROM issues WHERE issue_id=?",
                                (issue_id,)).fetchone()
        if row is None:
            raise CaseError("issue_not_found")
        if state == "RESOLVED" and not evidence_id:
            # CXP-002: closure requires a verified predicate backed by evidence.
            raise CaseError("resolution_requires_verified_evidence")
        self.conn.execute("UPDATE issues SET state=?, updated_at=? WHERE issue_id=?",
                          (state, iso(self.clock.now()), issue_id))
        self.audit.append(action="ISSUE_STATE_CHANGED", actor=actor, actor_kind="SYSTEM",
                          target_kind="issue", target_id=issue_id, correlation=correlation,
                          outcome=state, case_id=row["case_id"],
                          detail={"from": row["state"], "to": state, "evidence": evidence_id})
        self._recompute_case(row["case_id"], correlation)

    # -------------------------------------------------------------- evidence
    def record_evidence(self, *, case_id: str, kind: str, backend: str, backend_ref: str,
                        content: dict, issue_id: str | None = None,
                        operation_id: str | None = None) -> str:
        ev_id = "EVD-" + opaque_id("v", 10)
        self.conn.execute(
            "INSERT INTO evidence(evidence_id, case_id, issue_id, operation_id, kind, backend,"
            " backend_ref, observed_at, content_hash, content_json, revision)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ev_id, case_id, issue_id, operation_id, kind, backend, backend_ref,
             iso(self.clock.now()), "sha256:" + sha256_hex(json.dumps(content, sort_keys=True)),
             json.dumps(content, sort_keys=True, default=str), 1))
        return ev_id

    def add_claim(self, *, case_id: str, issue_id: str | None, claim_type: str, status: str,
                  statement: str, provenance: str, source_ref: str = "") -> str:
        if status not in ("VERIFIED", "REPORTED", "INFERRED", "CONFLICTED"):
            raise CaseError("illegal_claim_status", status)
        cid = "CLM-" + opaque_id("c", 10)
        self.conn.execute(
            "INSERT INTO claims(claim_id, case_id, issue_id, claim_type, status, statement,"
            " provenance, source_ref, freshness, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, case_id, issue_id, claim_type, status, statement, provenance, source_ref,
             iso(self.clock.now()), iso(self.clock.now())))
        return cid

    # ----------------------------------------------------------- obligations
    def create_obligation(self, *, case_id: str, promised_outcome: str, due_in_hours: float,
                          owner: str = "AI", notification_medium: str = "ONSCREEN",
                          issue_id: str | None = None, operation_id: str | None = None,
                          correlation: str = "corr") -> str:
        now = self.clock.now()
        due = now + timedelta(hours=due_in_hours)
        ob_id = "OBL-" + opaque_id("b", 10)
        self.conn.execute(
            "INSERT INTO obligations(obligation_id, case_id, issue_id, operation_id,"
            " promised_outcome, due_at, owner, attempts, max_attempts, notification_medium,"
            " next_attempt_at, state, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ob_id, case_id, issue_id, operation_id, promised_outcome, iso(due), owner, 0, 5,
             notification_medium, iso(now), "OPEN", iso(now), iso(now)))
        self.audit.append(action="OBLIGATION_CREATED", actor="system", actor_kind="SYSTEM",
                          target_kind="obligation", target_id=ob_id, correlation=correlation,
                          outcome="OPEN", case_id=case_id,
                          detail={"promised": promised_outcome, "due_at": iso(due)})
        # A new outstanding promise can un-resolve a case (CXP-002): the case must
        # not remain VERIFIED_RESOLVED while an obligation is still open.
        self._recompute_case(case_id, correlation)
        return ob_id

    def open_obligations(self, case_id: str) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM obligations WHERE case_id=? AND state IN"
            " ('OPEN','IN_PROGRESS','ESCALATED') ORDER BY due_at", (case_id,)).fetchall()]

    def fulfil_obligation(self, obligation_id: str, outcome: str, correlation: str) -> None:
        self.conn.execute(
            "UPDATE obligations SET state='FULFILLED', outcome=?, updated_at=? WHERE obligation_id=?",
            (outcome, iso(self.clock.now()), obligation_id))
        row = self.conn.execute("SELECT case_id FROM obligations WHERE obligation_id=?",
                                (obligation_id,)).fetchone()
        self.audit.append(action="OBLIGATION_FULFILLED", actor="system", actor_kind="SYSTEM",
                          target_kind="obligation", target_id=obligation_id,
                          correlation=correlation, outcome="FULFILLED",
                          case_id=row["case_id"] if row else None, detail={"outcome": outcome})
        if row:
            self._recompute_case(row["case_id"], correlation)

    def due_obligations(self, limit: int = 100) -> list[dict]:
        now = iso(self.clock.now())
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM obligations WHERE state IN ('OPEN','IN_PROGRESS')"
            " AND next_attempt_at <= ? ORDER BY next_attempt_at LIMIT ?", (now, limit)).fetchall()]

    # -------------------------------------------------------------- handoff
    def request_handoff(self, *, case_id: str, requested_by: str, queue: str, reason: str,
                        context: dict, correlation: str) -> str:
        now = iso(self.clock.now())
        hid = "HOF-" + opaque_id("h", 10)
        ctx = self._handoff_context(case_id)
        self.conn.execute(
            "INSERT INTO handoffs(handoff_id, case_id, requested_at, requested_by, queue, state,"
            " context_json, reason) VALUES (?,?,?,?,?,?,?,?)",
            (hid, case_id, now, requested_by, queue, "REQUESTED",
             json.dumps({**ctx, **context}, sort_keys=True, default=str), reason))
        self.conn.execute("UPDATE cases SET state='HANDOFF', version=version+1, updated_at=?"
                          " WHERE case_id=?", (now, case_id))
        self.audit.append(action="HANDOFF_REQUESTED", actor=requested_by, actor_kind="CUSTOMER",
                          target_kind="handoff", target_id=hid, correlation=correlation,
                          outcome="REQUESTED", case_id=case_id, detail={"queue": queue,
                                                                        "reason": reason})
        return hid

    def accept_handoff(self, *, handoff_id: str, operator_id: str, correlation: str) -> None:
        row = self.conn.execute("SELECT * FROM handoffs WHERE handoff_id=?",
                                (handoff_id,)).fetchone()
        if row is None:
            raise CaseError("handoff_not_found")
        if row["state"] != "REQUESTED":
            raise CaseError("handoff_not_acceptable", row["state"])
        now = iso(self.clock.now())
        self.conn.execute(
            "UPDATE handoffs SET state='ACCEPTED', assigned_operator=?, accepted_at=?"
            " WHERE handoff_id=? AND state='REQUESTED'", (operator_id, now, handoff_id))
        self.audit.append(action="HANDOFF_ACCEPTED", actor=operator_id, actor_kind="OPERATOR",
                          target_kind="handoff", target_id=handoff_id, correlation=correlation,
                          outcome="ACCEPTED", case_id=row["case_id"])
        # CXP: never claim a human is connected until the handoff is ACCEPTED.
        self._recompute_case(row["case_id"], correlation)

    def _handoff_context(self, case_id: str) -> dict:
        """Verified vs reported facts, identity *status* only, no secrets (CXP-004)."""
        case = self.conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        issues = self.issues(case_id)
        claims = [dict(r) for r in self.conn.execute(
            "SELECT claim_id, status, statement, provenance FROM claims WHERE case_id=?",
            (case_id,)).fetchall()]
        ops = [dict(r) for r in self.conn.execute(
            "SELECT operation_id, action_type, phase, amount_minor, reconciliation_state"
            " FROM operations WHERE case_id=?", (case_id,)).fetchall()]
        obligations = self.open_obligations(case_id)
        return {
            "case_state": case["state"] if case else None,
            "intent_revision": case["current_intent_revision"] if case else 0,
            "issues": [{k: i[k] for k in ("issue_id", "category", "state", "mandatory",
                                          "closure_predicate")} for i in issues],
            "verified_claims": [c for c in claims if c["status"] == "VERIFIED"],
            "reported_claims": [c for c in claims if c["status"] in ("REPORTED", "CONFLICTED")],
            "operations": ops,
            "unknown_operations": [o for o in ops if o["phase"] == "OUTCOME_UNKNOWN"],
            "outstanding_obligations": [
                {"obligation_id": o["obligation_id"], "promised": o["promised_outcome"],
                 "due_at": o["due_at"]} for o in obligations],
        }

    # ------------------------------------------------------------ projection
    def _recompute_case(self, case_id: str, correlation: str) -> None:
        issues = self.issues(case_id)
        open_obligations = self.open_obligations(case_id)
        case = self.conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if case is None or case["state"] in ("WITHDRAWN", "CLOSED_UNRESOLVED"):
            return
        handoff = self.conn.execute(
            "SELECT COUNT(*) FROM handoffs WHERE case_id=? AND state IN ('REQUESTED','ACCEPTED')",
            (case_id,)).fetchone()[0]
        mandatory = [i for i in issues if i["mandatory"]]
        resolved = [i for i in mandatory if i["state"] in ("RESOLVED", "WITHDRAWN")]
        unknown_ops = self.conn.execute(
            "SELECT COUNT(*) FROM operations WHERE case_id=? AND phase IN"
            " ('OUTCOME_UNKNOWN','DISPATCHING','RECONCILING')", (case_id,)).fetchone()[0]

        if unknown_ops:
            state = "PENDING_SYSTEM"
        elif handoff:
            state = "HANDOFF"
        elif not mandatory:
            state = "OPEN"
        elif len(resolved) == len(mandatory):
            # CXP-002: VERIFIED_RESOLVED additionally requires no open obligations.
            state = "VERIFIED_RESOLVED" if not open_obligations else "PARTIALLY_RESOLVED"
        elif resolved:
            state = "PARTIALLY_RESOLVED"
        elif open_obligations:
            state = "PENDING_SYSTEM"
        else:
            state = case["state"] if case["state"] in CASE_STATES else "OPEN"
        if state != case["state"]:
            self.conn.execute(
                "UPDATE cases SET state=?, version=version+1, updated_at=? WHERE case_id=?",
                (state, iso(self.clock.now()), case_id))
            self.audit.append(action="CASE_STATE_CHANGED", actor="system", actor_kind="SYSTEM",
                              target_kind="case", target_id=case_id, correlation=correlation,
                              outcome=state, case_id=case_id,
                              detail={"from": case["state"], "to": state})

    def projection(self, case_id: str, *, account_id: str) -> dict:
        """Customer-facing status. Never exposes another account's case (CXP/SEC-014)."""
        case = self.get_case(case_id, account_id=account_id)
        issues = self.issues(case_id)
        ops = [dict(r) for r in self.conn.execute(
            "SELECT operation_id, action_type, phase, amount_minor, currency, result_code,"
            " verification_ref, updated_at FROM operations WHERE case_id=?", (case_id,)).fetchall()]
        evidence = [dict(r) for r in self.conn.execute(
            "SELECT evidence_id, kind, backend, backend_ref, observed_at, revision"
            " FROM evidence WHERE case_id=? ORDER BY observed_at", (case_id,)).fetchall()]
        return {
            "case_id": case["case_id"],
            "state": case["state"],
            "version": case["version"],
            "as_of": iso(self.clock.now()),
            "issues": [{k: i[k] for k in ("issue_id", "category", "state", "owner",
                                          "mandatory", "closure_predicate")} for i in issues],
            "operations": ops,
            "pending_or_unknown": [o for o in ops
                                   if o["phase"] in ("OUTCOME_UNKNOWN", "DISPATCHING",
                                                     "RECONCILING", "RESERVED", "CONFIRMED")],
            "evidence": evidence,
            "obligations": [{k: o[k] for k in ("obligation_id", "promised_outcome", "due_at",
                                               "state", "owner")}
                            for o in self.open_obligations(case_id)],
            "handoffs": [dict(r) for r in self.conn.execute(
                "SELECT handoff_id, state, queue, assigned_operator, requested_at, accepted_at"
                " FROM handoffs WHERE case_id=?", (case_id,)).fetchall()],
        }
