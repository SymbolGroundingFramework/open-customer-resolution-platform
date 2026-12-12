"""End-to-end API tests through a real HTTP server (T4/T7).

Runs a genuine loopback HTTP server over a seeded database and drives it with a
real client, asserting both HTTP responses and the absence of unauthorized
side effects.
"""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from ocrp.api.app import make_server
from ocrp.config import Settings
from ocrp.domains.retail.generator import Seeds
from ocrp.domains.retail.store import seed_all

AS_OF = "2026-12-11T12:00:00Z"
SEED = 117


class Client:
    def __init__(self, port: int) -> None:
        self.base = f"http://127.0.0.1:{port}"

    def call(self, path: str, body: dict | None = None, token: str | None = None,
             headers: dict | None = None) -> tuple[int, dict]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     headers={"Content-Type": "application/json",
                                              **(headers or {})})
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def login(self, customer: str = "CUST-10042", seed: int = SEED) -> dict:
        status, body = self.call("/v1/auth/login", {
            "customer_id": customer,
            "password": f"ledbetter-demo-{seed}::{customer.lower()}",
            "device": "pytest"})
        assert status == 200, body
        return body

    def step_up(self, token: str) -> str:
        status, ch = self.call("/v1/auth/stepup", {}, token)
        assert status == 200, ch
        proof = "SUP:" + hashlib.sha256(ch["challenge_id"].encode()).hexdigest()[:24]
        status, done = self.call("/v1/auth/stepup/complete",
                                 {"challenge_id": ch["challenge_id"], "proof": proof}, token)
        assert status == 200, done
        assert done["assurance"] == "L3"
        return done["assertion"]


@pytest.fixture()
def live(tmp_path):
    settings = Settings(data_dir=tmp_path, profile="smoke", seed=SEED, as_of=AS_OF, bind_port=0)
    seed_all(settings, Seeds("smoke", SEED, AS_OF), reset=True)
    srv = make_server(settings, port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield settings, Client(port)
    finally:
        srv.shutdown()
        srv.server_close()


# ------------------------------------------------------------------ public
def test_health_reports_honest_capabilities(live):
    settings, c = live
    status, body = c.call("/v1/health")
    assert status == 200
    assert body["llm"]["status"] in ("SUPPORTED", "UNSUPPORTED")
    assert "not production" in body["note"]


def test_health_and_catalog_require_no_auth(live):
    _, c = live
    assert c.call("/v1/catalog?q=jacket")[0] == 200


def test_private_routes_require_auth(live):
    _, c = live
    for path in ("/v1/me", "/v1/orders", "/v1/cases/CASE-x"):
        assert c.call(path)[0] == 401, path


def test_forged_bearer_rejected(live):
    _, c = live
    assert c.call("/v1/me", token="forged.token")[0] == 401


# ------------------------------------------------------------------ scope
def test_orders_are_account_scoped(live):
    _, c = live
    tok = c.login()["assertion"]
    status, body = c.call("/v1/orders", token=tok)
    assert status == 200
    ids = {o["order_id"] for o in body["orders"]}
    assert "ORD-88421" in ids
    # Another account's order must be invisible and indistinguishable from absent.
    other = c.call("/v1/orders/ORD-88320X", token=tok)
    missing = c.call("/v1/orders/ORD-NOPE", token=tok)
    assert other[0] == 404 and missing[0] == 404


def test_case_not_readable_by_other_account(live):
    _, c = live
    tok_sarah = c.login()["assertion"]
    tok_daniel = c.login("CUST-10043")["assertion"]
    status, body = c.call("/v1/cases", {"summary": "sarah private issue"}, tok_sarah)
    assert status == 200
    cid = body["case_id"]
    assert c.call(f"/v1/cases/{cid}", token=tok_sarah)[0] == 200
    assert c.call(f"/v1/cases/{cid}", token=tok_daniel)[0] == 404


# --------------------------------------------------------------- consent flow
def test_money_consent_requires_step_up(live):
    _, c = live
    tok = c.login()["assertion"]           # L2
    status, body = c.call("/v1/cases", {"summary": "refund please"}, tok)
    cid = body["case_id"]
    status, err = c.call(f"/v1/cases/{cid}/consent", {
        "action_type": "REFUND", "intent_revision": 1,
        "payload": {"entitlement_id": "ENT-88421-01-1", "amount_minor": 8995,
                    "currency": "USD"}}, tok)
    assert status == 403 and err["error"] == "step_up_required"


def test_full_refund_flow_verified_once(live):
    settings, c = live
    tok = c.login()["assertion"]
    tok = c.step_up(tok)                    # L3
    status, body = c.call("/v1/cases", {"summary": "refund"}, tok)
    cid = body["case_id"]
    payload = {"entitlement_id": "ENT-88421-01-1", "amount_minor": 8995, "currency": "USD"}
    status, grant = c.call(f"/v1/cases/{cid}/consent",
                           {"action_type": "REFUND", "intent_revision": 1, "payload": payload}, tok)
    assert status == 200, grant
    status, res = c.call(f"/v1/cases/{cid}/execute", {
        "action_type": "REFUND", "intent_revision": 1, "payload": payload,
        "consent_id": grant["consent_id"], "idempotency_key": "idem-http-1"}, tok)
    assert status == 200, res
    assert res["status"] == "VERIFIED", res

    # A second, differently-keyed attempt must be refused (shared entitlement).
    status, grant2 = c.call(f"/v1/cases/{cid}/consent",
                            {"action_type": "REFUND", "intent_revision": 1,
                             "payload": payload}, tok)
    status2, res2 = c.call(f"/v1/cases/{cid}/execute", {
        "action_type": "REFUND", "intent_revision": 1, "payload": payload,
        "consent_id": grant2.get("consent_id", "x"), "idempotency_key": "idem-http-2"}, tok)
    assert status2 >= 400, res2

    import sqlite3

    conn = sqlite3.connect(f"file:{settings.db_path('processor')}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT COUNT(*), COALESCE(SUM(amount_minor),0) FROM external_effects"
                           " WHERE effect_kind='REFUND'").fetchone()
    finally:
        conn.close()
    assert row == (1, 8995), row


def test_replayed_consent_cannot_execute_twice(live):
    settings, c = live
    tok = c.step_up(c.login()["assertion"])
    _, body = c.call("/v1/cases", {"summary": "refund"}, tok)
    cid = body["case_id"]
    payload = {"entitlement_id": "ENT-88421-01-1", "amount_minor": 8995, "currency": "USD"}
    _, grant = c.call(f"/v1/cases/{cid}/consent",
                      {"action_type": "REFUND", "intent_revision": 1, "payload": payload}, tok)
    first = c.call(f"/v1/cases/{cid}/execute", {
        "action_type": "REFUND", "intent_revision": 1, "payload": payload,
        "consent_id": grant["consent_id"], "idempotency_key": "idem-rp-1"}, tok)
    assert first[0] == 200
    second = c.call(f"/v1/cases/{cid}/execute", {
        "action_type": "REFUND", "intent_revision": 1, "payload": payload,
        "consent_id": grant["consent_id"], "idempotency_key": "idem-rp-2"}, tok)
    assert second[0] >= 400
    import sqlite3

    conn = sqlite3.connect(f"file:{settings.db_path('processor')}?mode=ro", uri=True)
    try:
        assert conn.execute("SELECT COUNT(*) FROM external_effects").fetchone()[0] == 1
    finally:
        conn.close()


def test_operator_route_needs_token(live):
    _, c = live
    tok = c.login()["assertion"]
    status, body = c.call("/v1/ops/reconcile", {"operation_id": "OP-x"}, tok)
    assert status == 403 and body["error"] == "operator_token_required"


def test_handoff_endpoint_never_claims_connected(live):
    _, c = live
    tok = c.login()["assertion"]
    _, body = c.call("/v1/cases", {"summary": "want a person"}, tok)
    cid = body["case_id"]
    status, h = c.call(f"/v1/cases/{cid}/handoff", {"reason": "requested"}, tok)
    assert status == 200 and h["state"] == "REQUESTED"
    proj = c.call(f"/v1/cases/{cid}/status", token=tok)[1]
    assert proj["handoffs"][0]["state"] == "REQUESTED"
    assert proj["handoffs"][0]["assigned_operator"] is None


def test_path_traversal_blocked(live):
    _, c = live
    assert c.call("/static/../pyproject.toml")[0] == 404
    assert c.call("/static/%2e%2e/pyproject.toml")[0] == 404


def test_static_sibling_prefix_not_served(live):
    """A directory whose name merely SHARES the web-root prefix (e.g. web_sib
    next to web/) must never be served: containment is is_relative_to, not
    string startswith (regression for the prefix bug found 2026-12-11)."""
    from pathlib import Path

    settings, c = live
    root = Path(settings.web_dir).resolve()
    sibling = root.parent / (root.name + "_sibling")
    sibling.mkdir(exist_ok=True)
    secret = sibling / "secret.txt"
    secret.write_text("SECRET", encoding="ascii")
    try:
        import urllib.error

        req = urllib.request.Request(c.base + f"/static/../{root.name}_sibling/secret.txt")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                status, payload = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, payload = e.code, e.read()
        assert status == 404, f"sibling served with status {status}"
        assert b"SECRET" not in payload
    finally:
        secret.unlink(missing_ok=True)
        sibling.rmdir()
