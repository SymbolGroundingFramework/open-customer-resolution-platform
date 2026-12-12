"""Tamper-evident audit log (INV-10, SEC-014).

Append-only (enforced by SQLite triggers) and hash-chained: every event carries
`prev_hash` and `event_hash`, so a deleted or edited middle event is detectable
by re-walking the chain.

Honest limitation: a local administrator who can write the SQLite file can also
recompute the whole chain. Hash chaining proves *consistency*, not
non-repudiation. `verify_chain()` detects accidental corruption and naive
tampering, and this boundary is stated rather than overstated.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ocrp.core.clock import iso, opaque_id, sha256_hex

GENESIS = "sha256:0" * 1  # fixed sentinel for the first event


class AuditLog:
    def __init__(self, conn: sqlite3.Connection, clock) -> None:
        self.conn = conn
        self.clock = clock

    def append(self, *, action: str, actor: str, actor_kind: str, target_kind: str,
               target_id: str, correlation: str, outcome: str,
               detail: dict[str, Any] | None = None, case_id: str | None = None,
               operation_id: str | None = None, session_id: str | None = None,
               redactions: list[str] | None = None) -> int:
        # Allocation inside a write lock makes the sequence collision-free across
        # concurrent processes. A read-then-insert outside a lock races and the
        # losing writer gets UNIQUE(seq) - a denial-of-service on a *correct*
        # request, which must never happen.
        # If the caller already owns an explicit transaction (the gateway's local
        # critical section), the event must join it: the audit row and the business
        # write then commit or roll back together. Otherwise we take the write lock
        # ourselves so sequence allocation cannot race across processes.
        if self.conn.in_transaction:
            return self._append_locked(action, actor, actor_kind, target_kind, target_id,
                                       correlation, outcome, detail, case_id, operation_id,
                                       session_id, redactions)
        for attempt in range(5):
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                try:
                    seq = self._append_locked(action, actor, actor_kind, target_kind, target_id,
                                              correlation, outcome, detail, case_id, operation_id,
                                              session_id, redactions)
                    self.conn.execute("COMMIT")
                    return seq
                except BaseException:
                    with __import__("contextlib").suppress(Exception):
                        self.conn.execute("ROLLBACK")
                    raise
            except __import__("sqlite3").OperationalError as exc:
                if "locked" in str(exc) or "busy" in str(exc):
                    if attempt == 4:
                        raise
                    __import__("time").sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("audit append exhausted retries")

    def _append_locked(self, action, actor, actor_kind, target_kind, target_id, correlation,
                       outcome, detail, case_id, operation_id, session_id, redactions) -> int:
        now = iso(self.clock.now())
        prev = self.conn.execute(
            "SELECT seq, event_hash FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
        seq = (prev["seq"] + 1) if prev else 1
        prev_hash = prev["event_hash"] if prev else "sha256:genesis"
        event_id = "AUD-" + opaque_id("e", 10)
        detail_json = json.dumps(detail or {}, sort_keys=True, default=str)
        material = "|".join([
            str(seq), event_id, now, actor, actor_kind, action, target_kind, target_id,
            correlation, case_id or "", operation_id or "", session_id or "", outcome,
            detail_json, prev_hash,
        ])
        event_hash = "sha256:" + sha256_hex(material)
        self.conn.execute(
            "INSERT INTO audit_events(seq, event_id, occurred_at, actor, actor_kind, action,"
            " target_kind, target_id, correlation, case_id, operation_id, session_id, outcome,"
            " detail_json, redactions, prev_hash, event_hash)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (seq, event_id, now, actor, actor_kind, action, target_kind, target_id, correlation,
             case_id, operation_id, session_id, outcome, detail_json,
             json.dumps(redactions or []), prev_hash, event_hash))
        return seq

    def verify_chain(self) -> tuple[bool, str]:
        rows = self.conn.execute("SELECT * FROM audit_events ORDER BY seq").fetchall()
        prev_hash = "sha256:genesis"
        expected_seq = 1
        for r in rows:
            if r["seq"] != expected_seq:
                return False, f"sequence gap at {r['seq']} (expected {expected_seq})"
            material = "|".join([
                str(r["seq"]), r["event_id"], r["occurred_at"], r["actor"], r["actor_kind"],
                r["action"], r["target_kind"], r["target_id"], r["correlation"],
                r["case_id"] or "", r["operation_id"] or "", r["session_id"] or "",
                r["outcome"], r["detail_json"], prev_hash,
            ])
            if "sha256:" + sha256_hex(material) != r["event_hash"]:
                return False, f"hash mismatch at seq {r['seq']}"
            if r["prev_hash"] != prev_hash:
                return False, f"broken link at seq {r['seq']}"
            prev_hash = r["event_hash"]
            expected_seq += 1
        return True, f"{len(rows)} events verified"

    def events_for(self, *, case_id: str | None = None, operation_id: str | None = None,
                   correlation: str | None = None) -> list[dict]:
        sql = "SELECT * FROM audit_events WHERE 1=1"
        params: list = []
        if case_id:
            sql += " AND case_id=?"
            params.append(case_id)
        if operation_id:
            sql += " AND operation_id=?"
            params.append(operation_id)
        if correlation:
            sql += " AND correlation=?"
            params.append(correlation)
        sql += " ORDER BY seq"
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]


REDACT_KEYS = ("password", "otp", "card", "cvv", "secret", "token", "assertion", "proof", "audio")


def redact(payload: dict) -> tuple[dict, list[str]]:
    """Strip secrets from anything destined for prompts, logs or transcripts (SEC-007)."""
    out: dict = {}
    redacted: list[str] = []
    for k, v in payload.items():
        if any(s in k.lower() for s in REDACT_KEYS):
            out[k] = "[REDACTED]"
            redacted.append(k)
        elif isinstance(v, dict):
            sub, sub_red = redact(v)
            out[k] = sub
            redacted.extend(f"{k}.{s}" for s in sub_red)
        else:
            out[k] = v
    return out, redacted
