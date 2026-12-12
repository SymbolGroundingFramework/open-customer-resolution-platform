"""Transaction-specific consent (INV-03, SEC-004, ADR-004).

Consent is NEVER derived from a transcript. It is a structured grant bound to:
principal, account, action type, exact payload hash, intent revision, policy
version, amount/currency, destination hash, nonce, expiry and proof type.
It is single-use at successful dispatch reservation.

Any material change (amount, size, colour, SKU, address) changes the payload
hash, so the old grant can no longer match (E-27/STALE-001 structurally).
"""

from __future__ import annotations

import hmac
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso, opaque_id, parse_instant, payload_hash
from ocrp.persistence import db
from ocrp.telemetry.audit import AuditLog

CONSENT_TTL = timedelta(minutes=10)


class ConsentError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ConsentRequest:
    action_type: str
    payload: dict
    intent_revision: int
    policy_version: str
    case_id: str | None = None
    amount_minor: int | None = None
    currency: str | None = None
    destination: str | None = None
    proof_type: str = "ONSCREEN_CONFIRM"


class ConsentService:
    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit: AuditLog) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit

    def grant(self, principal, request: ConsentRequest, correlation: str) -> dict:
        """Record an explicit, transaction-specific consent from the authenticated client.

        Requires assurance >= L3 (fresh step-up) for monetary effects, per SEC-004.
        """
        if principal.assurance != "L3" and request.action_type in (
                "REFUND", "STORE_CREDIT", "GOODWILL_CREDIT", "EXCHANGE", "REPLACEMENT"):
            raise ConsentError("step_up_required",
                               "monetary/merchandise consent requires fresh step-up (SEC-004)")
        now = self.clock.now()
        cid = "CSN-" + opaque_id("c", 12)
        nonce = secrets.token_urlsafe(24)
        ph = payload_hash(request.payload)
        dest_hash = None
        if request.destination:
            dest_hash = payload_hash({"destination": request.destination})
        self.conn.execute(
            "INSERT INTO consent_grants(consent_id, session_id, principal_customer_id, account_id,"
            " tenant_id, case_id, action_type, payload_hash, intent_revision, policy_version,"
            " amount_minor, currency, destination_hash, proof_type, nonce, issued_at, expires_at, state)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, principal.session_id, principal.customer_id, principal.account_id,
             principal.tenant_id, request.case_id, request.action_type, ph,
             request.intent_revision, request.policy_version, request.amount_minor,
             request.currency, dest_hash, request.proof_type, nonce, iso(now),
             iso(now + CONSENT_TTL), "ACTIVE"))
        self.audit.append(
            action="CONSENT_GRANTED", actor=principal.customer_id, actor_kind=principal.actor_kind,
            target_kind="consent", target_id=cid, correlation=correlation, outcome="SUCCESS",
            case_id=request.case_id, session_id=principal.session_id,
            detail={"action_type": request.action_type, "payload_hash": ph,
                    "intent_revision": request.intent_revision,
                    "policy_version": request.policy_version,
                    "amount_minor": request.amount_minor, "proof_type": request.proof_type})
        return {"consent_id": cid, "nonce": nonce, "payload_hash": ph,
                "intent_revision": request.intent_revision,
                "expires_at": iso(now + CONSENT_TTL)}

    def validate_and_bind(self, consent_id: str, principal, *, action_type: str, payload: dict,
                          intent_revision: int, policy_version: str,
                          operation_id: str, correlation: str) -> dict:
        """Validate a grant and consume it for exactly one dispatch reservation.

        Called inside the gateway's local transaction (TRX Sec.4 step 7) so the
        consume and the reservation commit atomically.
        """
        row = self.conn.execute("SELECT * FROM consent_grants WHERE consent_id=?",
                                (consent_id,)).fetchone()
        if row is None:
            raise ConsentError("consent_not_found")
        if row["state"] != "ACTIVE":
            code = "consent_replayed" if row["state"] == "CONSUMED" else "consent_inactive"
            self.audit.append(
                action="CONSENT_REJECTED", actor=principal.customer_id, actor_kind="OPERATOR",
                target_kind="consent", target_id=consent_id, correlation=correlation,
                outcome="DENIED", operation_id=operation_id,
                detail={"reason": row["state"]})
            raise ConsentError(code, f"consent state {row['state']}")
        if parse_instant(row["expires_at"]) < self.clock.now():
            self.conn.execute("UPDATE consent_grants SET state='EXPIRED', invalidated_reason='ttl'"
                              " WHERE consent_id=?", (consent_id,))
            raise ConsentError("consent_expired")
        if row["principal_customer_id"] != principal.customer_id:
            raise ConsentError("consent_wrong_principal")
        if row["account_id"] != principal.account_id:
            raise ConsentError("consent_wrong_account")
        if row["action_type"] != action_type:
            raise ConsentError("consent_action_mismatch")
        if row["intent_revision"] != intent_revision:
            raise ConsentError("consent_stale_intent",
                               f"consent rev {row['intent_revision']} != current {intent_revision}")
        if row["policy_version"] != policy_version:
            raise ConsentError("consent_policy_changed")
        if not hmac.compare_digest(row["payload_hash"], payload_hash(payload)):
            raise ConsentError("consent_payload_changed",
                               "the agreed amount/size/colour/address differs from the grant")

        self.conn.execute(
            "UPDATE consent_grants SET state='CONSUMED', consumed_by_operation_id=?"
            " WHERE consent_id=? AND state='ACTIVE'", (operation_id, consent_id))
        if self.conn.execute("SELECT changes()").fetchone()[0] != 1:
            raise ConsentError("consent_race", "consent consumed concurrently")

        self.audit.append(
            action="CONSENT_CONSUMED", actor=principal.customer_id, actor_kind="OPERATOR",
            target_kind="consent", target_id=consent_id, correlation=correlation,
            outcome="SUCCESS", operation_id=operation_id,
            detail={"payload_hash": row["payload_hash"], "intent_revision": intent_revision})
        return dict(row)

    def invalidate_for_case(self, case_id: str, reason: str, correlation: str,
                            actor: str = "system") -> int:
        """Revoke undispatched consent when intent changes (INV-04)."""
        n = self.conn.execute(
            "UPDATE consent_grants SET state='INVALIDATED', invalidated_reason=?"
            " WHERE case_id=? AND state='ACTIVE'", (reason, case_id)).rowcount
        if n:
            self.audit.append(
                action="CONSENT_INVALIDATED", actor=actor, actor_kind="SYSTEM",
                target_kind="case", target_id=case_id, correlation=correlation,
                outcome="SUCCESS", case_id=case_id, detail={"reason": reason, "count": n})
        return n

    def invalidate_all_active(self, correlation: str) -> int:
        return self.conn.execute(
            "UPDATE consent_grants SET state='INVALIDATED', invalidated_reason='incident'"
            " WHERE state='ACTIVE'").rowcount
