"""Existing-chatbot integration and session handoff (contracts/integrations.md).

Implements INT-001..013 server-side:

  * partner SERVER clients authenticate with an HMAC signature over the exact
    request bytes (INT-004/INT-009); the tenant scope is DERIVED from the
    authenticated client row, never trusted from the payload;
  * browsers redeem a short-lived, single-purpose launch proof that is consumed
    atomically (INT-004, APP-HANDOFF-004/007); a launch proof is not a session
    and cannot call business endpoints;
  * identity may arrive as a verifiable assertion from a configured (mock,
    NONPRODUCTION-labelled) IdP; otherwise the browser must authenticate with
    OCRP itself before attaching (INT-005);
  * all imported transcript/context material is untrusted REPORTED data with
    provenance labels - it can never mark an action executed, an issue verified
    or a consent grant valid (INT-006);
  * payloads are field-allowlisted, size-capped and scanned for secrets/PII;
    forbidden content is rejected, and rejected values are never logged (INT-007);
  * every lookup is object-level authorized within the tenant (INT-008).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from ocrp.core.cases import CaseError, CaseService
from ocrp.core.clock import Clock, iso, opaque_id, parse_instant, sha256_hex
from ocrp.persistence import db
from ocrp.security.identity import IdentityService, Principal
from ocrp.security.threat import RateLimiter
from ocrp.telemetry.audit import AuditLog

HANDOFF_SCHEMA = "ocrp.handoff/1.0"
MOCK_IDP_ISSUER = "mock-idp-nonproduction"  # INT-013: labelled NONPRODUCTION
SESSION_TTL = timedelta(minutes=30)

ALLOWED_TOP_FIELDS = frozenset({
    "schema_version", "tenant_id", "source", "source_conversation_ref",
    "client_handoff_id", "target_channel", "existing_case_ref",
    "identity_assertion_ref", "context", "issued_at",
})
ALLOWED_CONTEXT_FIELDS = frozenset({
    "customer_stated_issue", "reported_order_ref", "last_customer_intent",
})
CLAIM_TYPE_BY_FIELD = {
    "customer_stated_issue": "STATED_ISSUE",
    "reported_order_ref": "REPORTED_ORDER_REF",
    "last_customer_intent": "REPORTED_INTENT",
}
MAX_CONTEXT_FIELD_CHARS = 4000
MAX_CONTEXT_TOTAL_CHARS = 16000
LAUNCH_TTL = timedelta(minutes=10)
SIG_SKEW_S = 300
MIN_NONCE_LEN = 16

# INT-007: no OTP, passwords, bearer tokens, payment data or unnecessary PII may
# travel in a handoff payload. Patterns are matched against string VALUES; the
# matched value is never logged or echoed - only the field path is reported.
FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("jwt_like_token", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("password_assignment", re.compile(r"(?i)\b(password|passwd|pwd)\b\s*[:=]")),
    ("otp_or_passcode", re.compile(
        r"(?i)\b(otp|one[-\s]?time\s+(?:code|password)|passcode)\b\s*[:=]?\s*[A-Za-z0-9-]{3,}")),
    ("card_pan", re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")),
    ("email_address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("ssn_like", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
)


class IntegrationError(Exception):
    """Rejected integration request. Carries a stable code and HTTP status."""

    def __init__(self, code: str, detail: str = "", status: int = 400) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.status = status


def sign_request(secret: str, timestamp: str, nonce: str, method: str,
                 path: str, body: bytes) -> str:
    """The partner-side signature: HMAC-SHA256 over the exact request material.

    Servers recompute this over the bytes they received, so a proxy or client
    cannot alter body, path or replay an old timestamp/nonce pair (INT-004).
    """
    material = f"{timestamp}.{nonce}.{method.upper()}.{path}.{sha256_hex(body)}"
    return hmac.new(secret.encode(), material.encode(), hashlib.sha256).hexdigest()


def demo_client_secret(data_dir: Path | str) -> str:
    """Deterministic secret for the NONPRODUCTION demo partner client.

    Mirrors the operator-token limitation: a demo convenience derived from the
    data directory so the standalone demo chatbot and OCRP agree without
    storing the secret on disk. Real deployments issue per-client secrets from
    a secrets manager and rotate them (INT-004/INT-007).
    """
    return sha256_hex(f"ocrp-demo-integration-partner::{Path(data_dir)}")[:32]


@dataclass
class IntegrationHandoffService:
    db_path: Path
    clock: Clock
    limiter: RateLimiter
    data_dir: Path | None = None

    # ------------------------------------------------------------ internals
    def _ctx(self) -> tuple[sqlite3.Connection, AuditLog]:
        conn = db.connect(self.db_path)
        return conn, AuditLog(conn, self.clock)

    @staticmethod
    def _now(conn: sqlite3.Connection) -> str:
        return iso(Clock().now())

    def _services(self, conn: sqlite3.Connection, audit: AuditLog):
        return (IdentityService(conn, self.clock, audit),
                CaseService(conn, self.clock, audit))

    # --------------------------------------------------------------- clients
    def register_client(self, client_id: str, tenant_id: str, display_name: str,
                        *, secret: str | None = None, nonproduction: int = 1,
                        rate_limit_per_min: int = 60) -> dict:
        conn, audit = self._ctx()
        try:
            existing = conn.execute("SELECT client_id FROM integration_clients"
                                    " WHERE client_id=?", (client_id,)).fetchone()
            if existing is not None:
                raise IntegrationError("client_already_exists", client_id, 409)
            secret = secret or secrets.token_urlsafe(32)
            now = iso(self.clock.now())
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO integration_clients(client_id, tenant_id, display_name,"
                    " nonproduction, status, secret, rate_limit_per_min, created_at)"
                    " VALUES (?,?,?,?,'ACTIVE',?,?,?)",
                    (client_id, tenant_id, display_name, nonproduction,
                     secret, rate_limit_per_min, now))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            audit.append(action="INTEGRATION_CLIENT_REGISTERED", actor=client_id,
                         actor_kind="system", target_kind="integration_client",
                         target_id=client_id, correlation="integration-setup",
                         outcome="SUCCESS",
                         detail={"tenant_id": tenant_id, "nonproduction": nonproduction})
            # The secret is a server-side shared key (like an API key); it is
            # returned once here and stored for HMAC recomputation only.
            return {"client_id": client_id, "secret": secret,
                    "nonproduction": nonproduction, "rate_limit_per_min": rate_limit_per_min}
        finally:
            conn.close()

    def revoke_client(self, client_id: str, correlation: str = "integration-admin") -> None:
        conn, audit = self._ctx()
        try:
            with db.immediate(conn):
                cur = conn.execute(
                    "UPDATE integration_clients SET status='REVOKED', revoked_at=?"
                    " WHERE client_id=? AND status='ACTIVE'", (iso(self.clock.now()), client_id))
                if cur.rowcount == 0:
                    raise IntegrationError("client_not_found", client_id, 404)
            audit.append(action="INTEGRATION_CLIENT_REVOKED", actor=client_id,
                         actor_kind="system", target_kind="integration_client",
                         target_id=client_id, correlation=correlation, outcome="SUCCESS")
        finally:
            conn.close()

    def ensure_demo_partner(self, tenant_id: str = "TEN-LEDBETTER",
                            client_id: str = "IC-DEMO-CHATBOT") -> dict:
        """Idempotently register the NONPRODUCTION demo partner client (INT-013)."""
        conn, _audit = self._ctx()
        try:
            row = conn.execute("SELECT client_id FROM integration_clients WHERE client_id=?",
                               (client_id,)).fetchone()
        finally:
            conn.close()
        if row is not None:
            return {"client_id": client_id, "registered": False, "nonproduction": 1}
        secret = demo_client_secret(self.data_dir or self.db_path.parent)
        self.register_client(client_id, tenant_id, "Demo Existing Chatbot (NONPRODUCTION)",
                             secret=secret)
        return {"client_id": client_id, "registered": True, "nonproduction": 1}

    def grant_idp_assertion(self, assertion_ref: str, customer_id: str, tenant_id: str,
                            *, ttl_minutes: int = 30,
                            issuer: str = MOCK_IDP_ISSUER) -> dict:
        """Mint a mock-IdP identity assertion for the NONPRODUCTION test adapter."""
        conn, audit = self._ctx()
        try:
            now = self.clock.now()
            with db.immediate(conn):
                conn.execute(
                    "INSERT INTO integration_idp_assertions(assertion_ref, tenant_id,"
                    " customer_id, issuer, issued_at, expires_at, nonproduction)"
                    " VALUES (?,?,?,?,?,?,1)",
                    (assertion_ref, tenant_id, customer_id, issuer, iso(now),
                     iso(now + timedelta(minutes=ttl_minutes))))
            audit.append(action="INTEGRATION_IDP_ASSERTION_ISSUED", actor=issuer,
                         actor_kind="system", target_kind="integration_client",
                         target_id=assertion_ref, correlation="integration-setup",
                         outcome="SUCCESS", detail={"customer_id": customer_id})
            return {"assertion_ref": assertion_ref, "issuer": issuer, "nonproduction": 1}
        finally:
            conn.close()

    # ----------------------------------------------------------- partner auth
    def authenticate(self, *, client_id: str, timestamp: str, nonce: str,
                     signature: str, method: str, path: str, body: bytes) -> dict:
        """Verify an authenticated server-side integration client (INT-004/INT-009)."""
        if not (client_id and timestamp and nonce and signature):
            raise IntegrationError("integration_auth_missing", "missing auth headers", 401)
        try:
            ts = int(timestamp)
        except ValueError:
            raise IntegrationError("integration_auth_failed", "bad timestamp", 401) from None
        if abs(time.time() - ts) > SIG_SKEW_S:
            raise IntegrationError("integration_auth_failed", "timestamp outside window", 401)
        if len(nonce) < MIN_NONCE_LEN:
            raise IntegrationError("integration_auth_failed", "short nonce", 401)
        conn, audit = self._ctx()
        try:
            client = conn.execute("SELECT * FROM integration_clients WHERE client_id=?",
                                  (client_id,)).fetchone()
            if client is None:
                raise IntegrationError("integration_client_unknown", client_id, 401)
            if client["status"] != "ACTIVE":
                raise IntegrationError("integration_client_revoked", client_id, 401)
            expected = sign_request(client["secret"], str(ts), nonce,
                                    method, path, body)
            if not hmac.compare_digest(expected, signature):
                audit.append(action="INTEGRATION_AUTH", actor=client_id, actor_kind="system",
                             target_kind="integration_client", target_id=client_id,
                             correlation="integration-auth", outcome="DENIED",
                             detail={"reason": "bad_signature"})
                raise IntegrationError("integration_auth_failed", "bad signature", 401)
            # Replay protection: the nonce is single-use per client.
            try:
                with db.immediate(conn):
                    conn.execute("INSERT INTO integration_nonces(client_id, nonce, seen_at)"
                                 " VALUES (?,?,?)", (client_id, nonce, iso(self.clock.now())))
            except sqlite3.IntegrityError:
                raise IntegrationError("integration_auth_failed", "nonce replayed", 401) from None
            # Rate limiting runs on THIS request's connection: RateLimiter holds
            # a sqlite conn and sqlite objects are not shareable across threads.
            # Bucket state persists in the DB, so per-call construction is exact.
            ok, retry = RateLimiter(conn, self.clock).check(
                f"integration:{client_id}",
                int(client["rate_limit_per_min"]),
                float(client["rate_limit_per_min"]))
            if not ok:
                raise IntegrationError("rate_limited", f"retry after {retry:.0f}s", 429)
            return dict(client)
        finally:
            conn.close()

    # ---------------------------------------------------------------- create
    def create(self, client: dict, payload: dict) -> dict:
        """POST /v1/integrations/handoffs - partner server creates a handoff (INT-009)."""
        if not isinstance(payload, dict):
            raise IntegrationError("invalid_payload", "expected a JSON object", 400)
        if payload.get("schema_version") != HANDOFF_SCHEMA:
            raise IntegrationError("invalid_schema", f"schema_version must be {HANDOFF_SCHEMA}", 400)
        unknown = set(payload) - ALLOWED_TOP_FIELDS
        if unknown:
            raise IntegrationError("unknown_field", ",".join(sorted(unknown)), 400)
        source = payload.get("source")
        chid = payload.get("client_handoff_id")
        channel = payload.get("target_channel")
        if not (isinstance(source, str) and source and isinstance(chid, str) and chid):
            raise IntegrationError("missing_field", "source and client_handoff_id required", 400)
        if channel not in ("voice", "text"):
            raise IntegrationError("invalid_channel", "target_channel must be voice|text", 400)
        # INT-009: tenant scope is derived from the authenticated client, never trusted.
        client_tenant = client["tenant_id"]
        if payload.get("tenant_id") is not None and payload["tenant_id"] != client_tenant:
            raise IntegrationError("tenant_mismatch", "tenant does not match client scope", 403)
        context = payload.get("context") or {}
        if not isinstance(context, dict):
            raise IntegrationError("invalid_context", "context must be an object", 400)
        bad_ctx = set(context) - ALLOWED_CONTEXT_FIELDS
        if bad_ctx:
            raise IntegrationError("unknown_field", "context." + ",".join(sorted(bad_ctx)), 400)
        # INT-007: size caps + secret/PII scan. Rejected values are never logged.
        # The content scan covers conversation-derived strings (context values,
        # source, conversation ref); opaque machine identifiers (handoff ids,
        # case refs) are size-capped but not content-scanned - hex ids can
        # contain digit runs that look like PANs.
        total = 0
        for field, value in payload.items():
            if isinstance(value, str) and len(value) > MAX_CONTEXT_FIELD_CHARS:
                raise IntegrationError("payload_too_large",
                                       f"field {field} exceeds {MAX_CONTEXT_FIELD_CHARS} chars", 422)
        for field, value in context.items():
            if not isinstance(value, str):
                continue
            if len(value) > MAX_CONTEXT_FIELD_CHARS:
                raise IntegrationError("payload_too_large",
                                       f"field {field} exceeds {MAX_CONTEXT_FIELD_CHARS} chars", 422)
            for name, pattern in FORBIDDEN_PATTERNS:
                if pattern.search(value):
                    raise IntegrationError("payload_contains_forbidden_content",
                                           f"field {field} contains {name}", 422)
            total += len(value)
        for field in ("source", "source_conversation_ref"):
            value = payload.get(field)
            if not isinstance(value, str):
                continue
            for name, pattern in FORBIDDEN_PATTERNS:
                if pattern.search(value):
                    raise IntegrationError("payload_contains_forbidden_content",
                                           f"field {field} contains {name}", 422)
        if total > MAX_CONTEXT_TOTAL_CHARS:
            raise IntegrationError("payload_too_large", "context total too large", 422)
        # INT-008: an existing_case_ref must resolve inside the client's tenant.
        case_ref = payload.get("existing_case_ref")
        conn, audit = self._ctx()
        try:
            if case_ref is not None:
                row = conn.execute("SELECT case_id FROM cases WHERE case_id=? AND tenant_id=?",
                                   (case_ref, client_tenant)).fetchone()
                if row is None:
                    raise IntegrationError("case_not_found_or_forbidden", case_ref, 404)
            idempotency_key = sha256_hex(json.dumps(payload, sort_keys=True, default=str))
            now = self.clock.now()
            handoff_id = "HND-" + opaque_id("h", 12)
            expires = iso(now + LAUNCH_TTL)
            context_json = json.dumps(context, sort_keys=True)
            with db.immediate(conn):
                # Idempotent replay of the SAME immutable payload returns the
                # SAME handoff state; a different payload under the same
                # client_handoff_id is a conflict (INT-009).
                prior = conn.execute(
                    "SELECT handoff_id, state, payload_hash, launch_expires_at"
                    " FROM integration_handoffs WHERE client_id=? AND client_handoff_id=?",
                    (client["client_id"], chid)).fetchone()
                if prior is not None:
                    if prior["payload_hash"] != idempotency_key:
                        raise IntegrationError("idempotency_conflict", chid, 409)
                    prior_row = conn.execute(
                        "SELECT created_at FROM integration_handoffs WHERE handoff_id=?",
                        (prior["handoff_id"],)).fetchone()
                    replay = {"handoff_id": prior["handoff_id"], "state": prior["state"],
                              "target_channel": channel, "idempotent_replay": True,
                              "launch_expires_at": prior["launch_expires_at"],
                              "created_at": prior_row["created_at"] if prior_row else None}
                    return replay
                conn.execute(
                    "INSERT INTO integration_handoffs(handoff_id, client_id, tenant_id,"
                    " client_handoff_id, source, source_conversation_ref, target_channel,"
                    " state, existing_case_ref, identity_assertion_ref, context_json,"
                    " payload_hash, launch_expires_at, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,'VALIDATED',?,?,?,?,?,?,?)",
                    (handoff_id, client["client_id"], client_tenant, chid, source,
                     payload.get("source_conversation_ref"), channel, case_ref,
                     payload.get("identity_assertion_ref"), context_json, idempotency_key,
                     expires, iso(now), iso(now)))
                launch_token = "hlp_" + secrets.token_urlsafe(24)
                conn.execute(
                    "INSERT INTO integration_launch_proofs(token_hash, handoff_id, tenant_id,"
                    " created_at, expires_at) VALUES (?,?,?,?,?)",
                    (sha256_hex(launch_token), handoff_id, client_tenant, iso(now), expires))
            audit.append(action="INTEGRATION_HANDOFF_CREATED", actor=client["client_id"],
                         actor_kind="system", target_kind="integration_handoff",
                         target_id=handoff_id, correlation=chid, outcome="SUCCESS",
                         detail={"source": source, "target_channel": channel,
                                 "tenant_id": client_tenant,
                                 "context_fields": sorted(context)})
            return {"handoff_id": handoff_id, "state": "VALIDATED",
                    "target_channel": channel, "launch_token": launch_token,
                    # Relative: the partner composes it against the OCRP base URL.
                    "launch_path": f"/static/embed/launch.html?handoff={handoff_id}"
                                   f"&token={launch_token}",
                    "launch_expires_at": expires, "created_at": iso(now)}
        finally:
            conn.close()

    # ---------------------------------------------------------------- redeem
    def redeem(self, handoff_id: str, token: str) -> dict:
        """POST /v1/integrations/handoffs/{id}/redeem - browser launch (INT-004/005).

        The launch proof is consumed atomically: ten concurrent redeems of the
        same proof yield exactly one success (APP-HANDOFF-004).
        """
        if not token:
            raise IntegrationError("invalid_launch_token", "token required", 401)
        token_hash = sha256_hex(token)
        conn, audit = self._ctx()
        try:
            identity_svc, _case_svc = self._services(conn, audit)
            now = self.clock.now()
            try:
                with db.immediate(conn):
                    handoff = conn.execute(
                        "SELECT * FROM integration_handoffs WHERE handoff_id=?",
                        (handoff_id,)).fetchone()
                    if handoff is None:
                        raise IntegrationError("handoff_not_found", handoff_id, 404)
                    proof = conn.execute(
                        "SELECT * FROM integration_launch_proofs WHERE token_hash=? AND handoff_id=?",
                        (token_hash, handoff_id)).fetchone()
                    if proof is None:
                        raise IntegrationError("invalid_launch_token", "unknown token", 401)
                    if proof["consumed_at"] is not None:
                        raise IntegrationError("handoff_already_redeemed", handoff_id, 409)
                    if parse_instant(proof["expires_at"]) < now:
                        raise IntegrationError("handoff_expired", handoff_id, 410)
                    if handoff["state"] == "VALIDATED" and parse_instant(handoff["launch_expires_at"]) < now:
                        raise IntegrationError("handoff_expired", handoff_id, 410)
                    if handoff["state"] in ("REDEEMED", "ATTACHED"):
                        raise IntegrationError("handoff_already_redeemed", handoff_id, 409)
                    if handoff["state"] in ("EXPIRED", "REVOKED"):
                        raise IntegrationError("handoff_expired", handoff_id, 410)
                    if handoff["state"] == "FAILED":
                        raise IntegrationError("handoff_failed", handoff_id, 409)
                    # Atomic consumption: the WHERE consumed_at IS NULL makes the
                    # single-use guarantee hold across concurrent threads/processes.
                    cur = conn.execute(
                        "UPDATE integration_launch_proofs SET consumed_at=?"
                        " WHERE token_hash=? AND consumed_at IS NULL", (iso(now), token_hash))
                    if cur.rowcount != 1:
                        raise IntegrationError("handoff_already_redeemed", handoff_id, 409)
                    customer_id = account_id = None
                    assertion_out = None
                    requires_auth = True
                    ref = handoff["identity_assertion_ref"]
                    if ref:
                        # INT-005: a verifiable assertion from the configured trusted
                        # IdP establishes identity; everything else needs OCRP auth.
                        a = conn.execute(
                            "SELECT * FROM integration_idp_assertions WHERE assertion_ref=?"
                            " AND issuer=? AND nonproduction=1", (ref, MOCK_IDP_ISSUER)).fetchone()
                        if (a is None or parse_instant(a["expires_at"]) < now
                                or a["tenant_id"] != handoff["tenant_id"]):
                            raise IntegrationError("identity_assertion_invalid", ref, 403)
                        cust = conn.execute("SELECT * FROM customers WHERE customer_id=?",
                                            (a["customer_id"],)).fetchone()
                        acct = conn.execute(
                            "SELECT a.account_id FROM accounts a"
                            " JOIN account_memberships m ON m.account_id=a.account_id"
                            " WHERE m.customer_id=? AND m.valid_to IS NULL AND a.status='ACTIVE'",
                            (a["customer_id"],)).fetchone()
                        if cust is None or acct is None:
                            raise IntegrationError("identity_assertion_invalid", ref, 403)
                        customer_id = cust["customer_id"]
                        account_id = acct["account_id"]
                        # Restricted L1 session: identity only. Money still requires
                        # fresh step-up through the normal gateway path (SEC-004).
                        session_id = "SES-" + opaque_id("s", 12)
                        conn.execute(
                            "INSERT INTO auth_sessions(session_id, principal_customer_id,"
                            " account_id, tenant_id, assurance_level, stepup_at,"
                            " device_fingerprint, state, issued_at, expires_at)"
                            " VALUES (?,?,?,?,'L1',NULL,?,'ACTIVE',?,?)",
                            (session_id, customer_id, account_id, handoff["tenant_id"],
                             "integration-handoff", iso(now), iso(now + SESSION_TTL)))
                        # The boundary verifies SESSION tokens (see _auth_with),
                        # so hand back a session token for this restricted L1
                        # session - same credential shape as /v1/auth/login.
                        assertion_out = identity_svc.issue_session_token(session_id)["token"]
                        requires_auth = False
                    cur = conn.execute(
                        "UPDATE integration_handoffs SET state='REDEEMED', redeemed_at=?, "
                        "customer_id=?, account_id=?, updated_at=? WHERE handoff_id=?",
                        (iso(now), customer_id, account_id, iso(now), handoff_id))
                    assert cur.rowcount == 1
            except IntegrationError as exc:
                if exc.code == "identity_assertion_invalid":
                    # Record the FAILED state OUTSIDE the rolled-back transaction
                    # so the handoff stays failed-closed (INT-005).
                    with db.immediate(conn):
                        self._mark(conn, handoff_id, "FAILED")
                    audit.append(action="INTEGRATION_HANDOFF_FAILED",
                                 actor=handoff["client_id"], actor_kind="system",
                                 target_kind="integration_handoff",
                                 target_id=handoff_id, correlation=handoff["client_handoff_id"],
                                 outcome="DENIED", detail={"reason": "identity_assertion_invalid"})
                elif exc.code == "handoff_expired":
                    cur_state = conn.execute(
                        "SELECT state FROM integration_handoffs WHERE handoff_id=?",
                        (handoff_id,)).fetchone()
                    if cur_state is not None and cur_state["state"] == "VALIDATED":
                        with db.immediate(conn):
                            self._mark(conn, handoff_id, "EXPIRED")
                raise
            audit.append(action="INTEGRATION_HANDOFF_REDEEMED",
                         actor=handoff["client_id"], actor_kind="system",
                         target_kind="integration_handoff", target_id=handoff_id,
                         correlation=handoff["client_handoff_id"], outcome="SUCCESS",
                         detail={"identified": customer_id is not None,
                                 "target_channel": handoff["target_channel"]})
            out: dict[str, Any] = {"handoff_id": handoff_id, "state": "REDEEMED",
                                   "target_channel": handoff["target_channel"],
                                   "requires_auth": requires_auth,
                                   "redeemed_at": iso(now)}
            if assertion_out:
                out["assertion"] = assertion_out  # single-use; for the attach call
                out["customer_id"] = customer_id
            if handoff["target_channel"] == "voice":
                out["voice_note"] = ("Voice requires measured browser capability; if "
                                     "unavailable the session degrades to text and says so.")
            return out
        finally:
            conn.close()

    # ---------------------------------------------------------------- attach
    def attach(self, handoff_id: str, principal: Principal, body: dict) -> dict:
        """POST /v1/integrations/handoffs/{id}/attach - browser attaches to a case.

        Object-level authorization (INT-008): an identified handoff only attaches
        for ITS customer; a case_id must belong to the caller's account.
        """
        conn, audit = self._ctx()
        try:
            _identity, case_svc = self._services(conn, audit)
            handoff = conn.execute("SELECT * FROM integration_handoffs WHERE handoff_id=?",
                                   (handoff_id,)).fetchone()
            if handoff is None:
                raise IntegrationError("handoff_not_found", handoff_id, 404)
            if handoff["state"] != "REDEEMED":
                raise IntegrationError("handoff_not_redeemed", handoff["state"], 409)
            if handoff["customer_id"] is not None and handoff["customer_id"] != principal.customer_id:
                self._mark(conn, handoff_id, "FAILED")
                raise IntegrationError("identity_mismatch", handoff_id, 403)
            if handoff["account_id"] is not None and handoff["account_id"] != principal.account_id:
                self._mark(conn, handoff_id, "FAILED")
                raise IntegrationError("identity_mismatch", handoff_id, 403)
            case_id = (body or {}).get("case_id")
            if case_id:
                try:
                    case_svc.get_case(case_id, account_id=principal.account_id)
                except CaseError:
                    # Guessed/foreign case: fail closed with the SAME error as
                    # 'not found' - no existence oracle (APP-HANDOFF-003).
                    self._mark(conn, handoff_id, "FAILED")
                    audit.append(action="INTEGRATION_HANDOFF_FAILED",
                                 actor=principal.customer_id, actor_kind="customer",
                                 target_kind="integration_handoff", target_id=handoff_id,
                                 correlation=handoff["client_handoff_id"], outcome="DENIED",
                                 detail={"reason": "case_not_found_or_forbidden"})
                    raise IntegrationError("case_not_found_or_forbidden", str(case_id), 404) from None
            else:
                context = json.loads(handoff["context_json"])
                summary = context.get("customer_stated_issue") or \
                    f"Handoff from {handoff['source']}"
                case_id = case_svc.open_case(
                    account_id=principal.account_id, tenant_id=principal.tenant_id,
                    created_by=principal.customer_id,
                    summary=summary[:200], correlation=handoff["client_handoff_id"])
            # INT-002/INT-006: carry context forward as REPORTED claims with
            # provenance. Imported text is data; it is never VERIFIED and never
            # marks an action executed or a consent valid.
            context = json.loads(handoff["context_json"])
            imported = 0
            for field, value in context.items():
                if not isinstance(value, str) or not value:
                    continue
                case_svc.add_claim(
                    case_id=case_id, issue_id=None,
                    claim_type=CLAIM_TYPE_BY_FIELD.get(field, "REPORTED_CONTEXT"),
                    status="REPORTED", statement=value,
                    provenance=f"integration:{handoff['client_id']}",
                    source_ref=handoff["source_conversation_ref"] or "")
                imported += 1
            now = self.clock.now()
            with db.immediate(conn):
                conn.execute(
                    "UPDATE integration_handoffs SET state='ATTACHED', case_id=?, account_id=?,"
                    " customer_id=?, attached_at=?, updated_at=? WHERE handoff_id=?",
                    (case_id, principal.account_id, principal.customer_id, iso(now),
                     iso(now), handoff_id))
            audit.append(action="INTEGRATION_HANDOFF_ATTACHED",
                         actor=principal.customer_id, actor_kind="customer",
                         target_kind="integration_handoff", target_id=handoff_id,
                         correlation=handoff["client_handoff_id"], outcome="SUCCESS",
                         detail={"case_id": case_id, "imported_claims": imported})
            return {"handoff_id": handoff_id, "state": "ATTACHED", "case_id": case_id,
                    "imported_claims": imported,
                    "note": "imported context is REPORTED, never verified (INT-006)"}
        finally:
            conn.close()

    # ---------------------------------------------------------------- status
    def status(self, client: dict, handoff_id: str) -> dict:
        """GET /v1/integrations/handoffs/{id}/status - minimal partner metadata.

        No transcript, no context contents, no secrets, no PII (INT-009/INT-011).
        A handoff outside the client's tenant is indistinguishable from missing.
        """
        conn, audit = self._ctx()
        try:
            row = conn.execute("SELECT * FROM integration_handoffs WHERE handoff_id=?",
                               (handoff_id,)).fetchone()
            if row is None or row["tenant_id"] != client["tenant_id"]:
                raise IntegrationError("handoff_not_found", handoff_id, 404)
            self._expire_if_stale(conn, row)
            row = conn.execute("SELECT * FROM integration_handoffs WHERE handoff_id=?",
                               (handoff_id,)).fetchone()
            out = {"handoff_id": row["handoff_id"], "state": row["state"],
                   "target_channel": row["target_channel"], "source": row["source"],
                   "source_conversation_ref": row["source_conversation_ref"],
                   "created_at": row["created_at"], "updated_at": row["updated_at"],
                   "redeemed_at": row["redeemed_at"], "attached_at": row["attached_at"],
                   "launch_expires_at": row["launch_expires_at"]}
            if row["state"] == "ATTACHED":
                out["case_id"] = row["case_id"]
            audit.append(action="INTEGRATION_HANDOFF_STATUS", actor=client["client_id"],
                         actor_kind="system", target_kind="integration_handoff",
                         target_id=handoff_id, correlation=row["client_handoff_id"],
                         outcome="SUCCESS", detail={"state": row["state"]})
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------- helpers
    def _mark(self, conn: sqlite3.Connection, handoff_id: str, state: str) -> None:
        conn.execute("UPDATE integration_handoffs SET state=?, updated_at=? WHERE handoff_id=?",
                     (state, iso(self.clock.now()), handoff_id))

    def _expire_if_stale(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        if (row["state"] == "VALIDATED"
                and parse_instant(row["launch_expires_at"]) < self.clock.now()):
            self._mark(conn, row["handoff_id"], "EXPIRED")