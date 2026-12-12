"""A deliberately SEPARATE mock pre-existing chatbot (INT-003 / APP-HANDOFF-001).

This is the "intentionally separate mock chatbot" the integration contract
requires: independent code, its own port, its own in-memory app session, and
NO import of ocrp.*. It holds the NONPRODUCTION demo partner client secret
(derived the same way `scripts/register_demo_partner.py` registers it) and
calls OCRP's public handoff API server-to-server, exactly like a real partner
integration would.

Run it next to a running OCRP portal:

    python3 scripts/demo_existing_chatbot.py [--port 8899]
    (Windows: substitute `py -3.12` if that is your interpreter launcher)
        [--ocrp http://127.0.0.1:8088] [--data-dir DIR]

Then open http://127.0.0.1:8899/ , chat with the mock bot, and press
"Continue by voice with OCRP".
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CLIENT_ID = "IC-DEMO-CHATBOT"
HANDOFF_PATH = "/v1/integrations/handoffs"
SCHEMA = "ocrp.handoff/1.0"


def derive_demo_secret(data_dir: Path) -> str:
    """Independent re-implementation of the NONPRODUCTION demo secret derivation.

    Deliberately duplicated (not imported from ocrp) so this demo stays
    independent code, per INT-003.
    """
    material = f"ocrp-demo-integration-partner::{Path(data_dir)}"
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def sign(secret: str, timestamp: str, nonce: str, method: str, path: str,
         body: bytes) -> str:
    material = f"{timestamp}.{nonce}.{method.upper()}.{path}.{hashlib.sha256(body).hexdigest()}"
    return hmac.new(secret.encode(), material.encode(), hashlib.sha256).hexdigest()


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Mock Existing Chatbot (NONPRODUCTION demo)</title>
<style>
 body{font-family:sans-serif;margin:2rem;max-width:40rem}
 #log{border:1px solid #999;border-radius:6px;padding:.75rem;min-height:8rem;
      white-space:pre-wrap;background:#fafafa}
 .warn{background:#fff3cd;border:1px solid #cfa;padding:.5rem;border-radius:6px}
 button{margin-top:.75rem;padding:.5rem 1rem}
</style>
</head>
<body>
<h1>Mock Existing Chatbot</h1>
<p class="warn">NONPRODUCTION demo of an existing chatbot integrating OCRP
(integrations contract INT-003). This app is separate from OCRP and keeps its
own chat session. Synthetic data only.</p>
<div id="log">bot: Hi! I am the mock shop chatbot. Tell me about your issue.</div>
<textarea id="msg" rows="2" style="width:100%" placeholder="Type a message..."></textarea>
<button id="send">Send to mock bot</button>
<button id="voice">Continue by voice with OCRP</button>
<p id="out"></p>
<script>
const log = document.getElementById("log");
const out = document.getElementById("out");
document.getElementById("send").onclick = async () => {
  const msg = document.getElementById("msg").value;
  if (!msg) return;
  document.getElementById("msg").value = "";
  log.textContent += "\\ncustomer: " + msg;
  const r = await fetch("/chatbot/reply", {method:"POST",
    headers:{"Content-Type":"application/json"}, body: JSON.stringify({message: msg})});
  const j = await r.json();
  log.textContent += "\\nbot: " + j.reply;
};
document.getElementById("voice").onclick = async () => {
  out.textContent = "Requesting an OCRP handoff from the mock bot server...";
  try {
    const r = await fetch("/chatbot/handoff", {method:"POST"});
    const j = await r.json();
    if (!r.ok) { out.textContent = "Handoff failed: " + (j.error || r.status); return; }
    out.textContent = "Handoff " + j.handoff_id + " (" + j.state + "). Opening OCRP...";
    window.open(j.launch_url, "_blank", "width=520,height=640");
  } catch (e) { out.textContent = "Handoff failed: " + e; }
};
</script>
</body>
</html>
"""


class ChatbotState:
    """The mock chatbot's OWN app session - unrelated to any OCRP session."""

    def __init__(self) -> None:
        self.app_session_id = secrets.token_hex(8)
        self.chat_log: list[dict] = []


def make_handler(state: ChatbotState, ocrp_base: str, secret: str,
                 identity_assertion_ref: str | None = None):
    class MockChatbotHandler(BaseHTTPRequestHandler):
        server_version = "MockExistingChatbot/1.0"

        def log_message(self, fmt, *args):
            return

        def _send(self, status: int, payload: dict):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _page(self, status: int, html: str):
            body = html.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.path in ("/", "/index.html"):
                return self._page(200, PAGE)
            return self._page(404, "not found")

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if self.path == "/chatbot/reply":
                try:
                    msg = json.loads(raw or b"{}").get("message", "")
                except json.JSONDecodeError:
                    msg = ""
                state.chat_log.append({"role": "customer", "text": msg,
                                       "at": time.time()})
                reply = ("Thanks - I logged that. For account changes and orders, "
                         "our resolution platform can take it from here.")
                state.chat_log.append({"role": "bot", "text": reply, "at": time.time()})
                return self._send(200, {"reply": reply})
            if self.path == "/chatbot/handoff":
                return self._handoff()
            return self._send(404, {"error": "not_found"})

        def _handoff(self):
            """Server-to-server: create the handoff via OCRP's public API."""
            last = next((m["text"] for m in reversed(state.chat_log)
                         if m["role"] == "customer"), "")
            payload = {
                "schema_version": SCHEMA,
                "source": "demo-existing-chatbot",
                "client_handoff_id": f"{state.app_session_id}:{uuid.uuid4().hex[:10]}",
                "source_conversation_ref": f"demo-chat:{state.app_session_id}",
                "target_channel": "voice",
                "context": {"customer_stated_issue": last[:500] or "no message yet"},
            }
            if identity_assertion_ref:
                # Optional: an assertion from the (nonproduction) mock IdP lets
                # the browser establish identity without a fresh OCRP login
                # (INT-005). Without it the handoff lands in the requires_auth
                # fallback - a partner's "verified" flag would prove nothing.
                payload["identity_assertion_ref"] = identity_assertion_ref
            body = json.dumps(payload, sort_keys=True).encode()
            ts = str(int(time.time()))
            nonce = secrets.token_hex(12)
            headers = {
                "Content-Type": "application/json",
                "X-OCRP-Client": CLIENT_ID,
                "X-OCRP-Timestamp": ts,
                "X-OCRP-Nonce": nonce,
                "X-OCRP-Signature": sign(secret, ts, nonce, "POST", HANDOFF_PATH, body),
            }
            req = Request(ocrp_base.rstrip("/") + HANDOFF_PATH, data=body, headers=headers)
            try:
                with urlopen(req, timeout=30) as r:
                    out = json.loads(r.read() or b"{}")
            except HTTPError as e:
                try:
                    detail = json.loads(e.read() or b"{}")
                except json.JSONDecodeError:
                    detail = {}
                return self._send(e.code, {"error": detail.get("error", "handoff_failed"),
                                           "detail": detail.get("detail", "")})
            state.chat_log.append({"role": "system", "text": f"handoff {out['handoff_id']}",
                                   "at": time.time()})
            return self._send(200, {"handoff_id": out["handoff_id"],
                                    "state": out["state"],
                                    "launch_url": ocrp_base.rstrip("/") + out["launch_path"]})

    return MockChatbotHandler


def serve(port: int = 8899, ocrp_base: str = "http://127.0.0.1:8088",
          data_dir: Path | str | None = None,
          identity_assertion_ref: str | None = None) -> ThreadingHTTPServer:
    """Start the mock chatbot; returns the server (call shutdown() to stop)."""
    secret = derive_demo_secret(Path(data_dir) if data_dir else Path("data"))
    state = ChatbotState()
    handler = make_handler(state, ocrp_base, secret,
                           identity_assertion_ref=identity_assertion_ref)
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.state = state  # type: ignore[attr-defined]
    return srv


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--ocrp", default="http://127.0.0.1:8088")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--identity-assertion-ref", default=None,
                    help="optional mock-IdP assertion ref so the browser skips "
                         "a fresh OCRP login (INT-005)")
    args = ap.parse_args()
    data_dir = Path(args.data_dir) if args.data_dir else Path(__file__).resolve().parents[1] / "data"
    srv = serve(args.port, args.ocrp, data_dir,
                identity_assertion_ref=args.identity_assertion_ref)
    host, port = srv.server_address[:2]
    print(json.dumps({"mock_chatbot": f"http://{host}:{port}", "ocrp": args.ocrp,
                      "note": "NONPRODUCTION demo; independent app session"}, indent=2))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())