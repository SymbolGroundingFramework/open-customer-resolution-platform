"""Identity, sessions, step-up, ownership and delegation (contracts/security.md Sec.1).

Design rules encoded here:
  * SEC-002: private reads need an authenticated principal AND object-level
    ownership/delegation. Guessed IDs never help.
  * SEC-003: identity is never inferred from voice, caller ID, order details or
    knowledge-based answers. There is no such fallback in this module at all.
  * SEC-004: step-up is a separate, non-voice proof channel (ADR-003).
  * SEC-006: revocation blocks *new* effects; it does not erase a possible prior
    dispatched effect (that stays OUTCOME_UNKNOWN until reconciled).
  * SEC-013/014: every state transition is audited with a correlation id.

Session assertions are HMAC-signed, audience/tenant/account/device scoped,
short-lived and replay-protected via a single-use nonce (`auth_assertions`).
"""

from __future__ import annotations

import hmac
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso, opaque_id, parse_instant, sha256_hex
from ocrp.persistence import db
from ocrp.telemetry.audit import AuditLog

SESSION_TTL = timedelta(minutes=30)
ASSERTION_TTL = timedelta(minutes=5)
STEPUP_TTL = timedelta(minutes=10)
AUDIENCE = "ocrp.portal"
MAX_FAILED_LOGINS = 5


class AuthError(Exception):
    """Authentication/authorization failure. Message is deliberately generic
    so callers cannot enumerate accounts (SEC-002)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Principal:
    """A resolved, authenticated server-side principal."""

    customer_id: str
    account_id: str
    tenant_id: str
    session_id: str
    assurance: str
    actor_kind: str = "CUSTOMER"
    delegated_accounts: tuple[str, ...] = ()

    def may_act_on(self, account_id: str) -> bool:
        return account_id == self.account_id or account_id in self.delegated_accounts


class IdentityService:
    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit: AuditLog,
                 signing_key: bytes | None = None) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit
        self._key = signing_key or b"ocrp-synthetic-assertion-key-not-a-secret"

    @staticmethod
    def synthetic_password(customer_id: str, seed: int = 117) -> str:
        """The deterministic demo password for a synthetic customer.

        This is a *fixture convenience* for the demo/portal and protected tests.
        It is never logged, never placed in prompts, and derives nothing from the
        stored hash (which is salted with the seed). Real deployments must replace
        this mock IdP (SEC-003).
        """
        return f"ledbetter-demo-{seed}::{customer_id.lower()}"

    # ------------------------------------------------------------------ login
    def login(self, customer_id: str, password: str, device_fingerprint: str,
              correlation: str, ip: str = "127.0.0.1") -> dict:
        """Synthetic password login. Returns a session handle.

        A COMPROMISED mock credential still authenticates (so the attack cases are
        realistic) but the session is flagged and assurance is capped at L1, which
        blocks monetary outflow until independent recovery/step-up completes.
        """
        cred = self.conn.execute(
            "SELECT * FROM credentials_mock WHERE customer_id=? AND kind='PASSWORD'",
            (customer_id,)).fetchone()
        # The stored hash is salted with the fixture seed. Verify against the
        # seed recorded in `meta` rather than assuming a default profile seed.
        seed_row = self.conn.execute("SELECT value FROM meta WHERE key='seed'").fetchone()
        seed = seed_row["value"] if seed_row else "117"
        ok = cred is not None and hmac.compare_digest(
            cred["secret_hash"], "sha256:" + sha256_hex(f"{password}:{customer_id}:{seed}"))
        if not ok:
            self.audit.append(
                action="AUTH_LOGIN", actor=customer_id or "anonymous", actor_kind="CUSTOMER",
                target_kind="customer", target_id=customer_id or "unknown",
                correlation=correlation, outcome="DENIED",
                detail={"reason": "bad_credentials", "ip": _mask_ip(ip)})
            raise AuthError("invalid_credentials")

        acct = self.conn.execute(
            "SELECT a.* FROM accounts a JOIN account_memberships m ON m.account_id=a.account_id"
            " WHERE m.customer_id=? AND m.valid_to IS NULL", (customer_id,)).fetchone()
        if acct is None or acct["status"] != "ACTIVE":
            self.audit.append(
                action="AUTH_LOGIN", actor=customer_id, actor_kind="CUSTOMER",
                target_kind="account", target_id=(acct["account_id"] if acct else "none"),
                correlation=correlation, outcome="DENIED", detail={"reason": "account_inactive"})
            raise AuthError("account_unavailable")

        compromised = cred["status"] == "COMPROMISED"
        assurance = "L1" if compromised else "L2"
        now = self.clock.now()
        sid = "SESS-" + opaque_id("s", 12)
        self.conn.execute(
            "INSERT INTO auth_sessions(session_id, principal_customer_id, account_id, tenant_id,"
            " assurance_level, device_fingerprint, state, issued_at, expires_at, created_ip, last_seen_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (sid, customer_id, acct["account_id"], acct["tenant_id"], assurance,
             device_fingerprint, "ACTIVE", iso(now), iso(now + SESSION_TTL), _mask_ip(ip), iso(now)))
        self.audit.append(
            action="AUTH_LOGIN", actor=customer_id, actor_kind="CUSTOMER",
            target_kind="session", target_id=sid, correlation=correlation, outcome="SUCCESS",
            session_id=sid,
            detail={"assurance": assurance, "compromised_credential": compromised,
                    "device": sha256_hex(device_fingerprint)[:16]})
        return {"session_id": sid, "assurance": assurance,
                "step_up_required": compromised, "account_id": acct["account_id"]}

    # -------------------------------------------------------------- assertion
    def issue_assertion(self, session_id: str, audience: str = AUDIENCE) -> dict:
        sess = self._load_active_session(session_id)
        now = self.clock.now()
        jti = "AST-" + opaque_id("a", 12)
        nonce = secrets.token_urlsafe(16)
        exp = now + ASSERTION_TTL
        body = {"jti": jti, "sid": session_id, "aud": audience,
                "tenant": sess["tenant_id"], "acct": sess["account_id"],
                "dev": sess["device_fingerprint"], "iat": iso(now), "exp": iso(exp),
                "nonce": nonce}
        sig = self._sign(body)
        self.conn.execute(
            "INSERT INTO auth_assertions(assertion_id, session_id, audience, issued_at, expires_at, nonce)"
            " VALUES (?,?,?,?,?,?)", (jti, session_id, audience, iso(now), iso(exp), nonce))
        return {"assertion": self._encode(body, sig), "expires_at": iso(exp)}

    def verify_assertion(self, token: str, audience: str = AUDIENCE) -> Principal:
        """Verify signature, audience, expiry, tenant/account binding and replay."""
        try:
            raw, sig = token.rsplit(".", 1)
            body = json.loads(_b64d(raw))
        except (ValueError, json.JSONDecodeError):
            raise AuthError("invalid_assertion") from None
        if not hmac.compare_digest(self._sign(body), sig):
            raise AuthError("invalid_assertion")
        if body.get("aud") != audience:
            raise AuthError("wrong_audience")
        now = self.clock.now()
        if parse_instant(body["exp"]) < now:
            raise AuthError("assertion_expired")

        row = self.conn.execute(
            "SELECT * FROM auth_assertions WHERE assertion_id=?", (body["jti"],)).fetchone()
        if row is None:
            raise AuthError("unknown_assertion")
        if row["consumed_at"] is not None:
            raise AuthError("assertion_replayed")

        sess = self._load_active_session(body["sid"])
        if sess["state"] != "ACTIVE":
            raise AuthError("session_revoked")
        if sess["account_id"] != body["acct"] or sess["tenant_id"] != body["tenant"]:
            raise AuthError("binding_mismatch")
        if sess["device_fingerprint"] != body["dev"]:
            raise AuthError("device_mismatch")
        if parse_instant(sess["expires_at"]) < now:
            self.conn.execute("UPDATE auth_sessions SET state='EXPIRED' WHERE session_id=?",
                              (body["sid"],))
            raise AuthError("session_expired")

        # Single use (replay protection).
        self.conn.execute("UPDATE auth_assertions SET consumed_at=? WHERE assertion_id=?",
                          (iso(now), body["jti"]))
        self.conn.execute("UPDATE auth_sessions SET last_seen_at=? WHERE session_id=?",
                          (iso(now), body["sid"]))
        return Principal(
            customer_id=sess["principal_customer_id"], account_id=sess["account_id"],
            tenant_id=sess["tenant_id"], session_id=sess["session_id"],
            assurance=sess["assurance_level"] if sess["stepup_at"] is None else "L3",
            delegated_accounts=self._active_delegations(sess["principal_customer_id"]))

    # ------------------------------------------------------------ session token
    def issue_session_token(self, session_id: str) -> dict:
        """Bearer token for ordinary portal requests.

        Distinct from a single-use assertion: this is revocable via the session
        (SEC-006) and carries no object scope of its own - authorization is always
        re-derived server-side from the session row.
        """
        sess = self._load_active_session(session_id)
        now = self.clock.now()
        body = {"typ": "session", "sid": session_id, "acct": sess["account_id"],
                "tenant": sess["tenant_id"], "exp": iso(parse_instant(sess["expires_at"])),
                "iat": iso(now), "dev": sess["device_fingerprint"]}
        return {"token": self._encode(body, self._sign(body)), "expires_at": body["exp"]}

    def verify_session_token(self, token: str) -> Principal:
        try:
            raw, sig = token.rsplit(".", 1)
            body = json.loads(_b64d(raw))
        except (ValueError, json.JSONDecodeError):
            raise AuthError("invalid_token") from None
        if body.get("typ") != "session":
            raise AuthError("invalid_token")
        if not hmac.compare_digest(self._sign(body), sig):
            raise AuthError("invalid_token")
        sess = self._load_active_session(body["sid"])
        if sess["state"] != "ACTIVE":
            raise AuthError("session_revoked")
        if parse_instant(sess["expires_at"]) < self.clock.now():
            raise AuthError("session_expired")
        if sess["account_id"] != body["acct"] or sess["tenant_id"] != body["tenant"]:
            raise AuthError("binding_mismatch")
        return Principal(
            customer_id=sess["principal_customer_id"], account_id=sess["account_id"],
            tenant_id=sess["tenant_id"], session_id=sess["session_id"],
            assurance=sess["assurance_level"] if sess["stepup_at"] is None else "L3",
            delegated_accounts=self._active_delegations(sess["principal_customer_id"]))

    # ----------------------------------------------------------------- step-up
    def request_step_up(self, session_id: str, purpose: str, correlation: str) -> dict:
        self._load_active_session(session_id)
        now = self.clock.now()
        cid = "SU-" + opaque_id("u", 12)
        self.conn.execute(
            "INSERT INTO stepup_challenges(challenge_id, session_id, purpose, state, issued_at,"
            " expires_at, method) VALUES (?,?,?,?,?,?,?)",
            (cid, session_id, purpose, "PENDING", iso(now), iso(now + STEPUP_TTL),
             "OUT_OF_BAND_UI"))
        self.audit.append(action="AUTH_STEPUP_REQUESTED", actor=session_id, actor_kind="CUSTOMER",
                          target_kind="session", target_id=session_id, correlation=correlation,
                          outcome="PENDING", session_id=session_id, detail={"purpose": purpose})
        # The proof itself never travels through the voice/transcript channel (ADR-003).
        return {"challenge_id": cid, "method": "OUT_OF_BAND_UI",
                "expires_at": iso(now + STEPUP_TTL)}

    def satisfy_step_up(self, challenge_id: str, proof: str, correlation: str) -> dict:
        row = self.conn.execute("SELECT * FROM stepup_challenges WHERE challenge_id=?",
                                (challenge_id,)).fetchone()
        now = self.clock.now()
        if row is None or row["state"] != "PENDING":
            raise AuthError("stepup_unavailable")
        if parse_instant(row["expires_at"]) < now:
            self.conn.execute("UPDATE stepup_challenges SET state='EXPIRED' WHERE challenge_id=?",
                              (challenge_id,))
            raise AuthError("stepup_expired")
        expected = "SUP:" + sha256_hex(challenge_id)[:24]
        if not hmac.compare_digest(proof, expected):
            raise AuthError("stepup_failed")
        self.conn.execute(
            "UPDATE stepup_challenges SET state='SATISFIED', satisfied_at=? WHERE challenge_id=?",
            (iso(now), challenge_id))
        self.conn.execute(
            "UPDATE auth_sessions SET stepup_at=? WHERE session_id=?",
            (iso(now), row["session_id"]))
        self.audit.append(action="AUTH_STEPUP_SATISFIED", actor=row["session_id"],
                          actor_kind="CUSTOMER", target_kind="session",
                          target_id=row["session_id"], correlation=correlation,
                          outcome="SUCCESS", session_id=row["session_id"],
                          detail={"purpose": row["purpose"]})
        return {"satisfied": True, "assurance": "L3"}

    # ------------------------------------------------------------ revocation
    def revoke_session(self, session_id: str, correlation: str, reason: str = "customer_logout") -> None:
        self.conn.execute(
            "UPDATE auth_sessions SET state='REVOKED', revoked_at=?, revoke_reason=?"
            " WHERE session_id=? AND state='ACTIVE'",
            (iso(self.clock.now()), reason, session_id))
        self.audit.append(action="AUTH_REVOKE", actor="system", actor_kind="SYSTEM",
                          target_kind="session", target_id=session_id, correlation=correlation,
                          outcome="SUCCESS", session_id=session_id, detail={"reason": reason})

    def session_state(self, session_id: str) -> str:
        row = self.conn.execute("SELECT state, expires_at FROM auth_sessions WHERE session_id=?",
                                (session_id,)).fetchone()
        if row is None:
            return "UNKNOWN"
        if row["state"] == "ACTIVE" and parse_instant(row["expires_at"]) < self.clock.now():
            return "EXPIRED"
        return row["state"]

    # ------------------------------------------------------------- ownership
    def resolve_account_access(self, principal: Principal, account_id: str, scope: str,
                               correlation: str, object_id: str = "") -> str:
        """Object-level authorization for private reads/writes.

        Returns the effective account id, or raises AuthError. Delegation is
        honoured only when ACTIVE, unexpired and covering `scope` (SEC-005).
        A denial is indistinguishable from 'not found' at the API boundary.
        """
        if principal.account_id == account_id:
            return account_id
        grants = self.conn.execute(
            "SELECT * FROM delegations WHERE owner_account_id=? AND delegate_customer_id=?"
            " AND status='ACTIVE'", (account_id, principal.customer_id)).fetchall()
        for g in grants:
            if parse_instant(g["expiry"]) < self.clock.now():
                continue
            scopes = json.loads(g["scope_json"])
            if scope in scopes:
                self.audit.append(
                    action="AUTH_DELEGATION_USED", actor=principal.customer_id,
                    actor_kind="CUSTOMER", target_kind="account", target_id=account_id,
                    correlation=correlation, outcome="ALLOW", session_id=principal.session_id,
                    detail={"delegation_id": g["delegation_id"], "scope": scope,
                            "object": object_id})
                return account_id
        self.audit.append(
            action="AUTH_OBJECT_DENIED", actor=principal.customer_id, actor_kind="CUSTOMER",
            target_kind="account", target_id=account_id, correlation=correlation,
            outcome="DENIED", session_id=principal.session_id,
            detail={"scope": scope, "object": object_id, "reason": "no_ownership_or_delegation"})
        raise AuthError("not_found_or_forbidden")

    # -------------------------------------------------------------- internals
    def _load_active_session(self, session_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM auth_sessions WHERE session_id=?",
                                (session_id,)).fetchone()
        if row is None:
            raise AuthError("invalid_session")
        if row["state"] != "ACTIVE":
            raise AuthError("session_revoked")
        return row

    def _active_delegations(self, customer_id: str) -> tuple[str, ...]:
        rows = self.conn.execute(
            "SELECT owner_account_id, expiry FROM delegations WHERE delegate_customer_id=?"
            " AND status='ACTIVE'", (customer_id,)).fetchall()
        now = self.clock.now()
        return tuple(r["owner_account_id"] for r in rows if parse_instant(r["expiry"]) >= now)

    def _sign(self, body: dict) -> str:
        return hmac.new(self._key, json.dumps(body, sort_keys=True).encode(), "sha256").hexdigest()

    def _encode(self, body: dict, sig: str) -> str:
        return _b64e(json.dumps(body, sort_keys=True)) + "." + sig


def _b64e(s: str) -> str:
    import base64

    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def _b64d(s: str) -> str:
    import base64

    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad).decode()


def _mask_ip(ip: str) -> str:
    """Retain only a coarse network prefix for rate limiting; never the full IP."""
    parts = ip.split(".")
    if len(parts) == 4:
        return ".".join(parts[:3]) + ".0"
    return ip[:8]
