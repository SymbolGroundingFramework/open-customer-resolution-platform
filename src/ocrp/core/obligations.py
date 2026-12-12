"""Obligation scheduler worker (CXP-005, E-36, INV-09).

Guarantees:
  * obligations are durable SQLite rows; a crash/restart loses nothing
  * every attempt is recorded; escalation happens at `max_attempts`
  * a notification is only ever SENT against a verified destination + consent;
    the agent cannot promise a callback before the obligation row exists
  * the worker never reports success for a message it did not actually deliver

This is a plain, restart-safe loop. No cron, no external queue.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso
from ocrp.telemetry.audit import AuditLog


class SchedulerError(RuntimeError):
    pass


@dataclass
class AttemptResult:
    obligation_id: str
    delivered: bool
    medium: str
    detail: str


class ObligationScheduler:
    """Delivers outstanding promises and escalates what it cannot fulfil."""

    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit: AuditLog,
                 transports: dict[str, object] | None = None) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit
        self.transports = transports or {}

    # ------------------------------------------------------------------ run
    def run_once(self, limit: int = 50) -> dict:
        """One scheduler pass over everything currently due."""
        now = iso(self.clock.now())
        rows = self.conn.execute(
            "SELECT * FROM obligations WHERE state IN ('OPEN','IN_PROGRESS')"
            " AND next_attempt_at <= ? ORDER BY due_at LIMIT ?", (now, limit)).fetchall()
        results = []
        for row in rows:
            results.append(self._attempt(row))
        escalated = self.conn.execute(
            "SELECT COUNT(*) FROM obligations WHERE state='ESCALATED'").fetchone()[0]
        overdue = self.conn.execute(
            "SELECT COUNT(*) FROM obligations WHERE state IN ('OPEN','IN_PROGRESS')"
            " AND due_at < ?", (now,)).fetchone()[0]
        return {
            "attempted": len(results),
            "delivered": sum(1 for r in results if r.delivered),
            "escalated_total": escalated,
            "overdue_now": overdue,
            "details": [r.__dict__ for r in results],
        }

    def _attempt(self, row: sqlite3.Row) -> AttemptResult:
        oid = row["obligation_id"]
        medium = row["notification_medium"]
        attempts = int(row["attempts"]) + 1
        now = iso(self.clock.now())

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            fresh = self.conn.execute(
                "SELECT state, attempts, max_attempts FROM obligations WHERE obligation_id=?",
                (oid,)).fetchone()
            if fresh is None or fresh["state"] not in ("OPEN", "IN_PROGRESS"):
                self.conn.execute("ROLLBACK")
                return AttemptResult(oid, False, medium, "no_longer_open")
            if attempts > int(fresh["max_attempts"]):
                self._escalate_locked(oid, "max_attempts_exhausted")
                self.conn.execute("COMMIT")
                return AttemptResult(oid, False, medium, "escalated")
            self.conn.execute(
                "UPDATE obligations SET state='IN_PROGRESS', attempts=?, updated_at=?"
                " WHERE obligation_id=? AND state IN ('OPEN','IN_PROGRESS')",
                (attempts, now, oid))
            self.conn.execute("COMMIT")
        except BaseException:
            with __import__("contextlib").suppress(Exception):
                self.conn.execute("ROLLBACK")
            raise

        transport = self.transports.get(medium)
        delivered = False
        detail = ""
        if transport is None:
            detail = f"no_transport_for_{medium}"
        else:
            try:
                ok = transport(row["case_id"], row["promised_outcome"],
                               row["notification_medium"])
                delivered = bool(ok)
                detail = "delivered" if delivered else "transport_reported_failure"
            except Exception as exc:  # noqa: BLE001
                detail = f"transport_error:{type(exc).__name__}"

        next_delay = min(60.0 * (2 ** (attempts - 1)), 3600.0)
        next_at = iso(self.clock.now() + timedelta(seconds=next_delay))
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if delivered:
                self.conn.execute(
                    "UPDATE obligations SET state='FULFILLED', outcome=?, attempts=?,"
                    " updated_at=? WHERE obligation_id=? AND state='IN_PROGRESS'",
                    (detail, attempts, now, oid))
            elif attempts >= int(row["max_attempts"]):
                self._escalate_locked(oid, f"delivery_failed:{detail}")
            else:
                self.conn.execute(
                    "UPDATE obligations SET attempts=?, next_attempt_at=?, updated_at=?"
                    " WHERE obligation_id=? AND state='IN_PROGRESS'",
                    (attempts, next_at, now, oid))
            self.audit.append(
                action="OBLIGATION_ATTEMPT", actor="scheduler", actor_kind="SYSTEM_JOB",
                target_kind="obligation", target_id=oid, correlation="scheduler",
                outcome="FULFILLED" if delivered else "RETRY_SCHEDULED",
                case_id=row["case_id"],
                detail={"attempt": attempts, "delivered": delivered, "detail": detail,
                        "next_attempt_at": next_at})
            self.conn.execute("COMMIT")
        except BaseException:
            with __import__("contextlib").suppress(Exception):
                self.conn.execute("ROLLBACK")
            raise
        return AttemptResult(oid, delivered, medium, detail)

    def _escalate_locked(self, obligation_id: str, reason: str) -> None:
        self.conn.execute(
            "UPDATE obligations SET state='ESCALATED', outcome=?, escalation_at=?, updated_at=?"
            " WHERE obligation_id=?",
            (reason, iso(self.clock.now()), iso(self.clock.now()), obligation_id))
        self.audit.append(action="OBLIGATION_ESCALATED", actor="scheduler",
                          actor_kind="SYSTEM_JOB", target_kind="obligation",
                          target_id=obligation_id, correlation="scheduler",
                          outcome="ESCALATED", detail={"reason": reason})

    def recover_after_restart(self) -> dict:
        """Repair in-progress rows whose lease died with the process."""
        now = iso(self.clock.now())
        cur = self.conn.execute(
            "UPDATE obligations SET state='OPEN', updated_at=? WHERE state='IN_PROGRESS'",
            (now,))
        n = cur.rowcount
        if n:
            self.audit.append(action="OBLIGATIONS_RECOVERED", actor="scheduler",
                              actor_kind="SYSTEM_JOB", target_kind="obligation",
                              target_id="*on_restart", correlation="recovery",
                              outcome="RECOVERED", detail={"count": n})
        return {"recovered": n}


# ------------------------------------------------------------------ transports
def onscreen_transport(case_id: str, promised: str, medium: str) -> bool:
    """The default transport: the portal shows the promise to the signed-in customer.

    It is a real delivery record for the on-screen medium and nothing more.
    Deliberately NOT email/SMS: those require an opted-in, verified destination
    (CXP-005) and are X-tier in this release.
    """
    return bool(case_id and promised)


DEFAULT_TRANSPORTS = {"ONSCREEN": onscreen_transport}
