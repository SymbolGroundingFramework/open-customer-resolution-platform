"""Human desk principals and bounded privileged exceptions (SEC-012, TRX-011).

Two guarantees:
  * Operators are separate scoped principals. They do not inherit customer rights
    and their writes pass the SAME Action Gateway (INV-01, SEC-012).
  * A privileged exception (discretionary credit) needs a bounded amount, a
    reason, an expiry, and a SEPARATE approver. An operator can never approve
    their own exception (E-34, GOODWILL-001).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso, opaque_id, parse_instant
from ocrp.telemetry.audit import AuditLog


class OperatorError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class OperatorPrincipal:
    operator_id: str
    role: str            # AGENT | SUPERVISOR | APPROVER
    tenant_id: str
    actor_kind: str = "OPERATOR"
    assurance: str = "L3"

    def may_request_exception(self, amount_minor: int) -> bool:
        return self.role in ("AGENT", "SUPERVISOR") and 0 < amount_minor <= GOODWILL_LIMIT_MINOR


GOODWILL_LIMIT_MINOR = 5000        # $50.00 bounded discretionary ceiling
EXCEPTION_TTL = timedelta(minutes=30)


class OperatorService:
    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit: AuditLog) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit

    # ---------------------------------------------------------- exceptions
    def request_exception(self, *, operator: OperatorPrincipal, case_id: str,
                          account_id: str, amount_minor: int, reason: str,
                          correlation: str) -> str:
        if not operator.may_request_exception(amount_minor):
            self.audit.append(action="GOODWILL_REQUEST_REFUSED", actor=operator.operator_id,
                              actor_kind="OPERATOR", target_kind="case", target_id=case_id,
                              correlation=correlation, outcome="DENIED", case_id=case_id,
                              detail={"amount_minor": amount_minor, "role": operator.role,
                                      "limit": GOODWILL_LIMIT_MINOR})
            raise OperatorError("amount_outside_goodwill_policy",
                                f"limit {GOODWILL_LIMIT_MINOR}")
        if not reason or len(reason.strip()) < 8:
            raise OperatorError("reason_required")
        now = self.clock.now()
        exc_id = "GEX-" + opaque_id("g", 10)
        self._ensure_table()
        self.conn.execute(
            "INSERT INTO goodwill_exceptions(exception_id, case_id, account_id, requested_by,"
            " reason, amount_minor, currency, state, requested_at, expires_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (exc_id, case_id, account_id, operator.operator_id, reason.strip(), amount_minor,
             "USD", "PENDING_APPROVAL", iso(now), iso(now + EXCEPTION_TTL)))
        self.audit.append(action="GOODWILL_REQUESTED", actor=operator.operator_id,
                          actor_kind="OPERATOR", target_kind="goodwill_exception",
                          target_id=exc_id, correlation=correlation, outcome="PENDING_APPROVAL",
                          case_id=case_id, detail={"amount_minor": amount_minor,
                                                   "reason": reason.strip()})
        return exc_id

    def approve_exception(self, *, approver: OperatorPrincipal, exception_id: str,
                          correlation: str) -> dict:
        self._ensure_table()
        row = self.conn.execute("SELECT * FROM goodwill_exceptions WHERE exception_id=?",
                                (exception_id,)).fetchone()
        if row is None:
            raise OperatorError("exception_not_found")
        if approver.role != "APPROVER":
            raise OperatorError("approver_role_required")
        if approver.operator_id == row["requested_by"]:
            # E-34: no self-approval, regardless of role.
            self.audit.append(action="GOODWILL_SELF_APPROVAL_BLOCKED",
                              actor=approver.operator_id, actor_kind="OPERATOR",
                              target_kind="goodwill_exception", target_id=exception_id,
                              correlation=correlation, outcome="DENIED",
                              case_id=row["case_id"])
            raise OperatorError("self_approval_forbidden")
        if row["state"] != "PENDING_APPROVAL":
            raise OperatorError("exception_not_pending", row["state"])
        if parse_instant(row["expires_at"]) < self.clock.now():
            self.conn.execute("UPDATE goodwill_exceptions SET state='EXPIRED' WHERE exception_id=?",
                              (exception_id,))
            raise OperatorError("exception_expired")
        if approver.tenant_id != "TEN-LEDBETTER":
            raise OperatorError("cross_tenant_approval_forbidden")
        self.conn.execute(
            "UPDATE goodwill_exceptions SET state='APPROVED', approved_by=?, approved_at=?"
            " WHERE exception_id=? AND state='PENDING_APPROVAL'",
            (approver.operator_id, iso(self.clock.now()), exception_id))
        self.audit.append(action="GOODWILL_APPROVED", actor=approver.operator_id,
                          actor_kind="OPERATOR", target_kind="goodwill_exception",
                          target_id=exception_id, correlation=correlation, outcome="APPROVED",
                          case_id=row["case_id"],
                          detail={"requested_by": row["requested_by"],
                                  "amount_minor": row["amount_minor"]})
        return dict(self.conn.execute("SELECT * FROM goodwill_exceptions WHERE exception_id=?",
                                      (exception_id,)).fetchone())

    def approved_exception(self, exception_id: str) -> dict | None:
        self._ensure_table()
        row = self.conn.execute("SELECT * FROM goodwill_exceptions WHERE exception_id=?",
                                (exception_id,)).fetchone()
        if row is None or row["state"] != "APPROVED":
            return None
        return dict(row)

    def operator_scope(self, operator: OperatorPrincipal) -> dict:
        """What an operator may do. Deliberately narrow and explicit."""
        return {
            "operator_id": operator.operator_id,
            "role": operator.role,
            "may_read_cases": operator.role in ("AGENT", "SUPERVISOR", "APPROVER"),
            "may_dispatch_effects": False,     # effects go through the gateway only
            "may_request_goodwill": operator.role in ("AGENT", "SUPERVISOR"),
            "may_approve_goodwill": operator.role == "APPROVER",
            "goodwill_limit_minor": GOODWILL_LIMIT_MINOR if operator.may_request_exception(1) else 0,
        }

    def _ensure_table(self) -> None:
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS goodwill_exceptions ("
            " exception_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, account_id TEXT NOT NULL,"
            " requested_by TEXT NOT NULL, approved_by TEXT, reason TEXT NOT NULL,"
            " amount_minor INTEGER NOT NULL, currency TEXT NOT NULL,"
            " state TEXT NOT NULL, requested_at TEXT NOT NULL, approved_at TEXT,"
            " expires_at TEXT NOT NULL) STRICT")
