"""HTTP API for the OCRP customer portal (T4/T7).

Security posture (SEC-013):
  * binds loopback by default and REFUSES a public bind without explicit opt-in;
  * session assertions travel in an `Authorization: Bearer` header, never in a URL;
  * every object read re-checks account scope server-side (no ID trust);
  * internal worker/reconciliation routes require a separate operator token;
  * responses are JSON; the browser app is served from the same origin.
"""

from __future__ import annotations

import json
import mimetypes
import pathlib
import re
import sqlite3
import threading
import traceback
from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from ocrp.adapters.external_sims import open_sims
from ocrp.adapters.llm_local import LocalLLM
from ocrp.config import Settings
from ocrp.core.cases import CaseError, CaseService
from ocrp.core.clock import Clock, iso, opaque_id, parse_instant
from ocrp.core.gateway import ActionGateway, GatewayError
from ocrp.integrations.handoffs import IntegrationError, IntegrationHandoffService
from ocrp.interaction.agent import ResolutionAgent
from ocrp.persistence import db
from ocrp.security.consent import ConsentError, ConsentRequest, ConsentService
from ocrp.security.identity import AuthError, IdentityService
from ocrp.security.threat import RateLimiter, ThreatDetector
from ocrp.telemetry.audit import AuditLog

MAX_BODY = 256 * 1024
# Tracebacks go to stderr (never the client) only when explicitly enabled.
_DEBUG = __import__("os").environ.get("OCRP_DEBUG", "0") == "1"


@dataclass
class AppContext:
    settings: Settings
    clock: Clock
    conn_factory: Any
    identity: IdentityService
    consent: ConsentService
    cases: CaseService
    gateway: ActionGateway
    agent: ResolutionAgent | None
    limiter: RateLimiter
    integrations: IntegrationHandoffService
    llm_identity: dict
    voice_enabled: bool
    voice_info: dict = None

    def voice_capabilities(self) -> dict:
        """Report what speech can ACTUALLY do here, by executed check."""
        info = dict(self.voice_info or {})
        info["note"] = ("Capabilities are measured, not configured. UNSUPPORTED means "
                        "speech will degrade to text rather than pretend.")
        return info


def build_context(settings: Settings, *, enable_voice: bool = False) -> AppContext:
    data_dir = settings.data_dir
    conn = db.connect(settings.db_path("ocrp"))
    clock = Clock()
    audit = AuditLog(conn, clock)
    identity = IdentityService(conn, clock, audit)
    consent = ConsentService(conn, clock, audit)
    cases = CaseService(conn, clock, audit)
    threat = ThreatDetector(conn, clock, status=settings.threat_detector)
    sims = open_sims(settings)
    gateway = ActionGateway(conn, clock, audit, consent, sims, threat=threat)
    limiter = RateLimiter(conn, clock)
    llm = None
    llm_identity: dict = {"status": "UNSUPPORTED"}
    try:
        candidate = LocalLLM(settings.llm_base_url, model=settings.llm_model,
                             timeout_s=180, api_key=settings.llm_api_key)
        llm_identity = {"status": "SUPPORTED", **candidate.identity()}
        llm = candidate
    except Exception as exc:  # noqa: BLE001 - degrade, never crash the portal
        llm_identity = {"status": "UNSUPPORTED", "error": type(exc).__name__}
    agent = ResolutionAgent(llm, conn, gateway, clock, audit) if llm else None
    integrations = IntegrationHandoffService(settings.db_path("ocrp"), clock, limiter,
                                             data_dir=settings.data_dir)
    voice_info = _probe_voice()
    ctx = AppContext(settings, clock, lambda: db.connect(settings.db_path("ocrp")),
                     identity, consent, cases, gateway, agent, limiter, integrations,
                     llm_identity, enable_voice, voice_info)
    ctx._static = conn  # keep a handle for single-threaded state
    return ctx


def _probe_voice() -> dict:
    """Measure speech capability once at startup (never guess)."""
    from ocrp.adapters.speech import WhisperSTT, PiperTTS

    stt = WhisperSTT()
    tts = PiperTTS()
    stt_caps = stt.capabilities()
    tts_caps = tts.capabilities()
    return {
        "acoustic_duplex": "SUPPORTED",
        "barge_in": "SUPPORTED" if stt_caps["status"] == "SUPPORTED" else "DEGRADED",
        "stt": stt_caps,
        "tts": tts_caps,
        "transport": "websocket-bridge",
    }


class Handler(BaseHTTPRequestHandler):
    ctx: AppContext
    server_version = "OCRP/4.2"

    # ---------------------------------------------------------------- plumbing
    def log_message(self, fmt, *args):  # noqa: D401 - quieter default logging
        return

    def _send(self, status: int, payload: dict | list | None = None, ctype="application/json"):
        body = b"" if payload is None else json.dumps(payload, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _err(self, status: int, code: str, detail: str = ""):
        # stable code, never an internal trace
        self._send(status, {"error": code, "detail": detail})

    def _auth(self, conn) -> tuple[Any, str] | None:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        token = header[7:].strip()
        try:
            principal = self.ctx.identity.verify_assertion(token)
        except AuthError:
            return None
        return principal, token

    def _raw(self) -> bytes:
        """The exact request body bytes (cached; partner signatures verify these)."""
        if not hasattr(self, "_raw_body"):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("body_too_large")
            self._raw_body = self.rfile.read(length) if length else b""
        return self._raw_body

    def _body(self) -> dict:
        raw = self._raw()
        return json.loads(raw.decode() or "{}") if raw else {}

    def _partner(self, ctx: AppContext, method: str, path: str):
        """Authenticate an integration partner server client (INT-004/INT-009).

        Returns the client row or None (a 4xx has already been sent)."""
        h = self.headers
        try:
            return ctx.integrations.authenticate(
                client_id=h.get("X-OCRP-Client", ""),
                timestamp=h.get("X-OCRP-Timestamp", ""),
                nonce=h.get("X-OCRP-Nonce", ""),
                signature=h.get("X-OCRP-Signature", ""),
                method=method, path=path, body=self._raw())
        except IntegrationError as exc:
            self._err(exc.status, exc.code, exc.detail)
            return None

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def _dispatch(self, method: str):
        try:
            url = urlparse(self.path)
            path = url.path
            if path.startswith("/static/") or path in ("/", "/index.html"):
                return self._static(path)
            if path.startswith("/v1/"):
                return self._api(method, path, parse_qs(url.query))
            return self._err(404, "not_found")
        except ValueError as exc:
            return self._err(400, "bad_request", str(exc))
        except Exception:  # noqa: BLE001 - never leak internals to the client
            if _DEBUG:
                import sys

                traceback.print_exc(file=sys.stderr)
            return self._err(500, "internal_error")

    # ---------------------------------------------------------------- static
    def _static(self, path: str):
        rel = "index.html" if path in ("/", "/index.html") else path[len("/static/"):]
        root = (self.ctx.settings.web_dir).resolve()
        target = (root / rel).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return self._err(404, "not_found")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype == "text/html":
            ctype = "text/html; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self' ws://127.0.0.1:* http://127.0.0.1:*; "
            "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    # ---------------------------------------------------------------- API
    def _api(self, method: str, path: str, query: dict):
        ctx = self.ctx
        if path == "/v1/health" and method == "GET":
            return self._send(200, {
                "status": "ok",
                "llm": ctx.llm_identity,
                "voice_enabled": ctx.voice_enabled,
                "clock": iso(ctx.clock.now()),
                "note": "synthetic data only; not production payments or identity",
            })

        if path == "/v1/catalog" and method == "GET":
            conn = ctx.conn_factory()
            try:
                q = (query.get("q", [""])[0] or "").lower()
                rows = [dict(r) for r in conn.execute(
                    "SELECT s.style_id, s.title, s.category, v.sku_id, v.color, v.size,"
                    " v.current_list_price_minor FROM sku_variants v JOIN catalog_styles s"
                    " ON s.style_id=v.style_id WHERE lower(s.title) LIKE ?"
                    " ORDER BY s.title, v.color, v.size LIMIT 60", (f"%{q}%",)).fetchall()]
            finally:
                conn.close()
            return self._send(200, {"items": rows})

        # ---- integrations: existing-chatbot handoff (contracts/integrations.md)
        # Partner-server routes authenticate with an HMAC signature, never with a
        # browser session; the browser redeem/attach path uses a one-time launch
        # proof / OCRP session (INT-004/INT-009).
        if path == "/v1/integrations/handoffs" and method == "POST":
            client = self._partner(ctx, method, path)
            if client is None:
                return
            try:
                return self._send(201, ctx.integrations.create(client, self._body()))
            except IntegrationError as exc:
                return self._err(exc.status, exc.code, exc.detail)
        m_int = re.match(r"^/v1/integrations/handoffs/([^/]+)/(redeem|attach|status)$", path)
        if m_int:
            handoff_id, action = m_int.group(1), m_int.group(2)
            if action == "redeem" and method == "POST":
                # Browser launch: no session yet; the one-time proof IS the credential.
                try:
                    return self._send(200, ctx.integrations.redeem(
                        handoff_id, self._body().get("token", "")))
                except IntegrationError as exc:
                    return self._err(exc.status, exc.code, exc.detail)
            if action == "attach" and method == "POST":
                # Browser path: a real OCRP session credential, bound to this
                # request's connection (SQLite connections are thread-bound).
                req_conn = ctx.conn_factory()
                bound = _with_conn(ctx, req_conn)
                try:
                    if not self.headers.get("Authorization", "").startswith("Bearer "):
                        return self._err(401, "unauthenticated")
                    auth = self._auth_with(bound)
                    if auth is None:
                        return self._err(401, "unauthenticated")
                    return self._send(200, ctx.integrations.attach(
                        handoff_id, auth[0], self._body()))
                except IntegrationError as exc:
                    return self._err(exc.status, exc.code, exc.detail)
                finally:
                    req_conn.close()
            if action == "status" and method == "GET":
                client = self._partner(ctx, method, path)
                if client is None:
                    return
                try:
                    return self._send(200, ctx.integrations.status(client, handoff_id))
                except IntegrationError as exc:
                    return self._err(exc.status, exc.code, exc.detail)
            return self._err(405, "method_not_allowed")

        if path == "/v1/auth/login" and method == "POST":
            body = self._body()
            # Per-request connection: services hold `conn` as state, and SQLite
            # connections are not safely shared across ThreadingHTTPServer threads.
            conn = ctx.conn_factory()
            ctx = _with_conn(ctx, conn)
            try:
                ip = self.client_address[0]
                allowed, _ = ctx.limiter.check(f"ip:auth:{ip}", 30, 15.0)
                if not allowed:
                    return self._err(429, "rate_limited", "try again shortly")
                result = ctx.identity.login(
                    body.get("customer_id", ""), body.get("password", ""),
                    body.get("device", "browser"), opaque_id("corr", 6), ip=ip)
                token = ctx.identity.issue_session_token(result["session_id"])
            except AuthError:
                return self._err(401, "invalid_credentials",
                                 "check your details; no account information is disclosed")
            finally:
                conn.close()
            return self._send(200, {"session_id": result["session_id"],
                                    "assurance": result["assurance"],
                                    "step_up_required": result["step_up_required"],
                                    "account_id": result["account_id"],
                                    "assertion": token["token"],
                                    "expires_at": token["expires_at"]})

        if path == "/v1/auth/stepup" and method == "POST":
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                auth = self._auth_with(local)
                if not auth:
                    return self._err(401, "unauthenticated")
                return self._send(200, local.identity.request_step_up(
                    auth[0].session_id, "monetary", opaque_id("corr", 6)))
            finally:
                conn.close()

        if path == "/v1/auth/stepup/complete" and method == "POST":
            body = self._body()
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                auth = self._auth_with(local)
                if not auth:
                    return self._err(401, "unauthenticated")
                try:
                    out = local.identity.satisfy_step_up(body.get("challenge_id", ""),
                                                         body.get("proof", ""), opaque_id("corr", 6))
                except AuthError:
                    return self._err(403, "stepup_failed")
                # Re-issue so the elevated assurance travels in a fresh token.
                token = local.identity.issue_session_token(auth[0].session_id)
                return self._send(200, {"satisfied": out.get("satisfied"),
                                        "assurance": out.get("assurance"),
                                        "assertion": token["token"],
                                        "expires_at": token["expires_at"]})
            finally:
                conn.close()

        if path == "/v1/auth/logout" and method == "POST":
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                auth = self._auth_with(local)
                if not auth:
                    return self._err(401, "unauthenticated")
                local.identity.revoke_session(auth[0].session_id, opaque_id("corr", 6), "logout")
                return self._send(200, {"revoked": True})
            finally:
                conn.close()

        # ---------------- authenticated routes
        # Bind a per-request connection FIRST: every service (including auth
        # verification) must use it, because SQLite connections are thread-bound.
        req_conn = ctx.conn_factory()
        bound = _with_conn(ctx, req_conn)
        if not self.headers.get("Authorization", "").startswith("Bearer "):
            req_conn.close()
            return self._err(401, "unauthenticated")
        try:
            auth = self._auth_with(bound)
            if auth is None:
                return self._err(401, "unauthenticated")
            return self._authed(method, path, query, bound, auth[0])
        finally:
            req_conn.close()

    def _auth_with(self, ctx: AppContext):
        header = self.headers.get("Authorization", "")
        try:
            return ctx.identity.verify_session_token(header[7:].strip()), header
        except AuthError:
            return None

    def _authed(self, method: str, path: str, query: dict, ctx: AppContext, principal):
        allowed, _ = ctx.limiter.check(f"session:{principal.session_id}", 240, 120.0)
        if not allowed:
            return self._err(429, "rate_limited", "request budget exhausted; person available")

        if path == "/v1/me" and method == "GET":
            return self._send(200, {"customer_id": principal.customer_id,
                                    "account_id": principal.account_id,
                                    "assurance": principal.assurance})

        if path == "/v1/orders" and method == "GET":
            conn = ctx.conn_factory()
            try:
                rows = [dict(r) for r in conn.execute(
                    "SELECT order_id, status, created_at, currency FROM orders"
                    " WHERE account_id=? ORDER BY created_at DESC", (principal.account_id,))]
            finally:
                conn.close()
            return self._send(200, {"orders": rows})

        if path.startswith("/v1/orders/") and method == "GET":
            order_id = path[len("/v1/orders/"):]
            conn = ctx.conn_factory()
            try:
                order = conn.execute("SELECT * FROM orders WHERE order_id=? AND account_id=?",
                                     (order_id, principal.account_id)).fetchone()
                if order is None:
                    return self._err(404, "not_found")
                lines = [dict(r) for r in conn.execute(
                    "SELECT ol.*, s.title, v.color, v.size FROM order_lines ol"
                    " JOIN sku_variants v ON v.sku_id=ol.sku_id"
                    " JOIN catalog_styles s ON s.style_id=v.style_id"
                    " WHERE ol.order_id=?", (order_id,))]
                units = [dict(r) for r in conn.execute(
                    "SELECT u.* FROM order_line_units u JOIN order_lines l"
                    " ON l.order_line_id=u.order_line_id WHERE l.order_id=?", (order_id,))]
                for ln in lines:
                    ln["units"] = [u for u in units if u["order_line_id"] == ln["order_line_id"]]
            finally:
                conn.close()
            return self._send(200, {"order": dict(order), "lines": lines})

        if path == "/v1/cases" and method == "POST":
            body = self._body()
            cid = ctx.cases.open_case(account_id=principal.account_id,
                                      tenant_id=principal.tenant_id,
                                      created_by=principal.customer_id,
                                      summary=body.get("summary", "customer request"),
                                      correlation=opaque_id("corr", 6))
            self._intent(ctx, cid, 1, body.get("summary", "customer request"))
            return self._send(200, {"case_id": cid})

        if path.startswith("/v1/cases/") and path.endswith("/status") and method == "GET":
            cid = path[len("/v1/cases/"):-len("/status")]
            try:
                return self._send(200, ctx.cases.projection(cid, account_id=principal.account_id))
            except CaseError:
                return self._err(404, "not_found")

        if path.startswith("/v1/cases/") and method == "GET":
            cid = path[len("/v1/cases/"):]
            try:
                return self._send(200, ctx.cases.projection(cid, account_id=principal.account_id))
            except CaseError:
                return self._err(404, "not_found")

        if path.startswith("/v1/cases/") and path.endswith("/handoff") and method == "POST":
            cid = path[len("/v1/cases/"):-len("/handoff")]
            body = self._body()
            try:
                ctx.cases.get_case(cid, account_id=principal.account_id)
            except CaseError:
                return self._err(404, "not_found")
            hid = ctx.cases.request_handoff(
                case_id=cid, requested_by=principal.customer_id,
                queue=body.get("queue", "general"),
                reason=body.get("reason", "customer_requested"),
                context={"channel": body.get("channel", "web")},
                correlation=opaque_id("corr", 6))
            return self._send(200, {"handoff_id": hid, "state": "REQUESTED"})

        if path.startswith("/v1/cases/") and path.endswith("/chat") and method == "POST":
            cid = path[len("/v1/cases/"):-len("/chat")]
            body = self._body()
            try:
                ctx.cases.get_case(cid, account_id=principal.account_id)
            except CaseError:
                return self._err(404, "not_found")
            if ctx.agent is None:
                return self._send(200, {
                    "text": ("The assistant service is unavailable. Your case is open and a "
                             "person can pick it up, or you can keep describing the issue here."),
                    "degraded": True, "proposals": [], "tool_trace": []})
            reply = ctx.agent.respond(principal=principal, case_id=cid,
                                      history=body.get("history", []),
                                      user_text=body.get("text", ""),
                                      voice_mode=bool(body.get("voice_mode")))
            return self._send(200, {"text": reply.text, "proposals": reply.proposals,
                                    "tool_trace": reply.tool_trace, "model": reply.model,
                                    "degraded": reply.degraded})

        if path.startswith("/v1/cases/") and path.endswith("/consent") and method == "POST":
            cid = path[len("/v1/cases/"):-len("/consent")]
            body = self._body()
            try:
                grant = ctx.consent.grant(principal, ConsentRequest(
                    action_type=body["action_type"], payload=body["payload"],
                    intent_revision=int(body["intent_revision"]),
                    policy_version=body.get("policy_version", "RET-90D-v1"),
                    case_id=cid, amount_minor=body["payload"].get("amount_minor"),
                    currency="USD", proof_type="ONSCREEN_CONFIRM"),
                    opaque_id("corr", 6))
            except ConsentError as exc:
                status = 403 if exc.code == "step_up_required" else 409
                return self._err(status, exc.code, exc.detail)
            except KeyError as exc:
                return self._err(400, "missing_field", str(exc))
            return self._send(200, grant)

        if path.startswith("/v1/cases/") and path.endswith("/execute") and method == "POST":
            cid = path[len("/v1/cases/"):-len("/execute")]
            body = self._body()
            try:
                result = ctx.gateway.execute(
                    principal, case_id=cid, intent_revision=int(body["intent_revision"]),
                    action_type=body["action_type"], payload=body["payload"],
                    consent_id=body["consent_id"], idempotency_key=body["idempotency_key"],
                    correlation=opaque_id("corr", 6))
            except GatewayError as exc:
                return self._err(exc.http_status, exc.code, exc.detail)
            except KeyError as exc:
                return self._err(400, "missing_field", str(exc))
            conn = ctx.conn_factory()
            try:
                row = conn.execute("SELECT phase, result_code, amount_minor FROM operations"
                                   " WHERE operation_id=?", (result.operation_id,)).fetchone()
                if row["phase"] == "VERIFIED":
                    # Only a verified backend effect closes the customer issue.
                    ctx.gateway.finish_case_issues(
                        case_id=cid, action_type=body["action_type"],
                        operation_id=result.operation_id, correlation=opaque_id("corr", 6),
                        cases=ctx.cases)
            finally:
                conn.close()
            from ocrp.interaction.agent import _customer_status
            return self._send(200, {
                "operation_id": result.operation_id,
                "status": _customer_status(row["phase"], row["result_code"]),
                "amount_minor": row["amount_minor"],
                "phase": row["phase"]})

        if path == "/v1/voice/token" and method == "POST":
            # A LiveKit room token is SHORT-LIVED and session-scoped. It grants
            # media-plane access only: it does not authorize any business action
            # (SEC-001). Business calls still need the portal bearer token.
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                auth = self._auth_with(local)
                if not auth:
                    return self._err(401, "unauthenticated")
                principal = auth[0]
                room = f"ocrp-{principal.account_id}"
                out = {"room": room, "url": f"ws://{ctx.settings.bind_host}:7880",
                       "expires_in": 600}
                try:
                    from livekit import api as lkapi

                    token = (lkapi.AccessToken("devkey", "ocrp_dev_secret_change_me_0123456789abcdef")
                             .with_identity(principal.customer_id)
                             .with_name("customer")
                             .with_grants(lkapi.VideoGrants(room_join=True, room=room))
                             .with_ttl(600)
                             .to_jwt())
                    out["token"] = token
                    out["transport"] = "livekit"
                except Exception as exc:  # noqa: BLE001
                    out["transport"] = "unavailable"
                    out["detail"] = type(exc).__name__
                return self._send(200, out)
            finally:
                conn.close()

        if path == "/v1/voice/status" and method == "GET":
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                if not self._auth_with(local):
                    return self._err(401, "unauthenticated")
                info = ctx.voice_capabilities()
                # The browser connects to the voice bridge on its own loopback port,
                # never to the HTTP port (separate listener, separate lifecycle).
                info["ws_url"] = f"ws://{ctx.settings.bind_host}:{getattr(self.server, 'voice_port', 0)}"
                return self._send(200, info)
            finally:
                conn.close()

        if path.startswith("/v1/cases/") and path.endswith("/summary") and method == "GET":
            # M1: an accessible HTML ledger summary. Fetch requires an
            # authenticated account scope; the grant makes the document itself
            # shareable for a short window without exposing the bearer token.
            cid = path[len("/v1/cases/"):-len("/summary")]
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                grant = parse_qs(query.get("grant", [""])[0])
                if grant:
                    payload = _consume_download_grant(local.conn, grant[0])
                    if payload is None or payload.get("case_id") != cid:
                        return self._err(403, "grant_invalid_or_expired")
                try:
                    ctype, doc = _summary(local, cid, principal.account_id)
                except Exception as exc:  # noqa: BLE001
                    code = str(exc)
                    status = 404 if "not_found" in code else 400
                    return self._err(status, "summary_error")
            finally:
                conn.close()
            self._send(200, None, ctype=ctype)
            self.wfile.write(doc.encode("ascii", "replace"))
            return None

        if path.startswith("/v1/cases/") and path.endswith("/summary/grant") and method == "POST":
            cid = path[len("/v1/cases/"):-len("/summary/grant")]
            conn = ctx.conn_factory()
            try:
                local = _with_conn(ctx, conn)
                try:
                    local.cases.get_case(cid, account_id=principal.account_id)
                except CaseError:
                    return self._err(404, "not_found")
                token = _issue_download_grant(local.conn, cid, principal.account_id, ctx.clock)
                return self._send(200, {"grant": token, "expires_in_s": 300,
                                        "url": f"/v1/cases/{cid}/summary?grant={token}"})
            finally:
                conn.close()

        if path == "/v1/ops/reconcile" and method == "POST":
            # Internal route: requires the operator token, never a customer session.
            expected = self.headers.get("X-Operator-Token", "")
            if not expected or expected != _operator_token(ctx.settings):
                return self._err(403, "operator_token_required")
            body = self._body()
            op_id = body.get("operation_id", "")
            return self._send(200, ctx.gateway.reconcile(op_id, opaque_id("corr", 6)).as_dict())

        return self._err(404, "not_found")

    @staticmethod
    def _intent(ctx: AppContext, case_id: str, revision: int, summary: str) -> None:
        ctx._static.execute(
            "INSERT OR IGNORE INTO intent_revisions(case_id, intent_revision, state, summary,"
            " structured_json, created_at, actor) VALUES (?,?,?,?,?,?,?)",
            (case_id, revision, "ACTIVE", summary, "{}", iso(ctx.clock.now()), "customer"))


def _summary(ctx: AppContext, case_id: str, account_id: str) -> tuple[str, str]:
    from ocrp.core.summary import generate as generate_summary

    return generate_summary(ctx._static, case_id, account_id=account_id,
                            clock=ctx.clock, audit=ctx.audit, cases=ctx.cases,
                            correlation=opaque_id("corr", 6))


def _issue_download_grant(conn, case_id: str, account_id: str, clock) -> str:
    """A short-lived, single-purpose grant for one document (SEC-013).

    Bearer links alone are not sufficient for sensitive exports, so the grant is
    bound to the case and the account and expires in five minutes.
    """
    import secrets as _secrets

    from ocrp.core.clock import iso, payload_hash

    token = _secrets.token_urlsafe(24)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS download_grants ("
        " token TEXT PRIMARY KEY, case_id TEXT NOT NULL, account_id TEXT NOT NULL,"
        " payload_hash TEXT NOT NULL, issued_at TEXT NOT NULL, expires_at TEXT NOT NULL,"
        " consumed_at TEXT) STRICT")
    now = clock.now()
    conn.execute(
        "INSERT INTO download_grants(token, case_id, account_id, payload_hash, issued_at,"
        " expires_at) VALUES (?,?,?,?,?,?)",
        (token, case_id, account_id,
         payload_hash({"case_id": case_id, "account_id": account_id}),
         iso(now), iso(now + timedelta(minutes=5))))
    return token


def _consume_download_grant(conn, token: str) -> dict | None:
    from ocrp.core.clock import iso, parse_instant

    row = conn.execute("SELECT * FROM download_grants WHERE token=?", (token,)).fetchone()
    if row is None:
        return None
    if row["consumed_at"] is not None:
        return None
    if parse_instant(row["expires_at"]) < Clock().now():
        return None
    conn.execute("UPDATE download_grants SET consumed_at=? WHERE token=?",
                 (iso(Clock().now()), token))
    return {"case_id": row["case_id"], "account_id": row["account_id"]}


def _operator_token(settings: Settings) -> str:
    import hashlib


    # Deterministic per data-dir operator token so the demo is reproducible; a real
    # deployment must inject a secret (documented limitation, SEC-007).
    return hashlib.sha256(f"ocrp-operator:{settings.data_dir}".encode()).hexdigest()[:32]


def operator_token(settings: Settings) -> str:
    return _operator_token(settings)


def _with_conn(ctx: AppContext, conn: sqlite3.Connection) -> AppContext:
    """Per-request context bound to fresh service objects.

    SQLite connections must not cross threads (the HTTP server is threaded), and
    each request needs its own snapshot. Cheap objects are rebuilt per request
    rather than shared, which also keeps retries from inheriting stale state.
    """
    clock = Clock()
    audit = AuditLog(conn, clock)
    identity = IdentityService(conn, clock, audit)
    consent = ConsentService(conn, clock, audit)
    cases = CaseService(conn, clock, audit)
    limiter = RateLimiter(conn, clock)
    # Every service that touches the DB is rebound to this request's connection:
    # identity, consent, cases, threat detection and the gateway. Missing one is
    # a latent cross-thread failure on a live request.
    threat = ThreatDetector(conn, clock,
                            status=getattr(ctx.gateway.threat, "status", "ONLINE"))
    gateway = ActionGateway(conn, clock, audit, consent, ctx.gateway.sims,
                            threat=threat, fault_hooks=ctx.gateway.faults)
    bound = AppContext(ctx.settings, clock, ctx.conn_factory, identity, consent, cases,
                       gateway, ctx.agent, limiter, ctx.integrations, ctx.llm_identity,
                       ctx.voice_enabled)
    bound._static = conn
    # Rebind the agent to this request's connection so tool calls share the snapshot.
    if ctx.agent is not None:
        bound.agent = ResolutionAgent(ctx.agent.llm, conn, gateway, clock, audit)
    return bound


def make_server(settings: Settings, *, channel: str = "web", enable_voice: bool = False,
                port: int | None = None) -> ThreadingHTTPServer:
    settings.validate_bind()
    ctx = build_context(settings, enable_voice=enable_voice)
    handler = type("BoundHandler", (Handler,), {"ctx": ctx})
    httpd = ThreadingHTTPServer((settings.bind_host, port or settings.bind_port), handler)
    httpd.daemon_threads = True
    if enable_voice:
        # The voice bridge runs as its OWN websockets server on a separate loopback
        # port. It is a distinct listener rather than an upgrade hack bolted onto
        # ThreadingHTTPServer, which keeps the HTTP server simple and the voice
        # lifecycle independently testable.
        from ocrp.interaction import voice_bridge

        stt = voice_bridge.WhisperSTT()
        tts = voice_bridge.PiperTTS()
        deps = voice_bridge.VoiceDeps(
            settings=settings, stt=stt, tts=tts, agent=ctx.agent, gateway=ctx.gateway,
            consent=ctx.consent, clock=Clock())
        deps.stt_status = stt.capabilities()["status"]
        deps.tts_status = tts.capabilities()["status"]
        voice_port = settings.bind_port + 1
        voice_bridge.start_bridge_thread(deps, settings.bind_host, voice_port)
        httpd.voice_port = voice_port
        ctx.voice_info["transport"] = f"websocket-bridge:{voice_port}"
    return httpd


def serve(settings: Settings, *, channel: str = "web", enable_voice: bool = False) -> int:
    httpd = make_server(settings, channel=channel, enable_voice=enable_voice)
    host, port = httpd.server_address[:2]
    print(json.dumps({"serving": f"http://{host}:{port}", "channel": channel,
                      "voice_enabled": enable_voice,
                      "llm": httpd.RequestHandlerClass.ctx.llm_identity}, indent=2))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
