"""Real-browser handoff evidence for the T7 gate (contracts/integrations.md).

Runs the FULL external-chatbot flow inside a real browser engine (Playwright
driving the installed Microsoft Edge), then verifies the delivered state in
the SQLite files and records artifacts under artifacts/browser_evidence/:

  1. seed a fresh NONPRODUCTION data dir + register the demo partner client;
  2. grant a mock-IdP assertion (labelled nonproduction, INT-013);
  3. start the OCRP server and the deliberately SEPARATE mock chatbot;
  4. in the browser: open the chatbot page, send a message, press
     "Continue by voice with OCRP", follow the popup launch page, which
     redeems the one-time proof and attaches the case;
  5. verify in the DB: handoff ATTACHED, case exists, imported context is
     REPORTED claims with provenance, zero operations, zero consents, launch
     proof consumed exactly once;
  6. write screenshots, captured browser-side API responses, console log
     and verification.json.

Voice capability is NOT claimed here: headless Edge has no microphone, and
the launch page never starts one (INT-012). This run supports at most the
bounded EXTERNAL_CHATBOT_TEXT_VERIFIED claim; WEB_VOICE_VERIFIED remains
open until a real browser audio run is executed.

Usage:
    python3 scripts/browser_handoff_evidence.py [--ocrp-port 8088]
    (Windows: substitute `py -3.12` if that is your interpreter launcher)
        [--chatbot-port 8899] [--data-dir DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ocrp import config  # noqa: E402
from ocrp.api import app as ocrp_app  # noqa: E402
from ocrp.core.clock import Clock  # noqa: E402
from ocrp.domains.retail.generator import Seeds  # noqa: E402
from ocrp.domains.retail.store import seed_all  # noqa: E402
from ocrp.integrations.handoffs import IntegrationHandoffService  # noqa: E402
from ocrp.persistence import db  # noqa: E402
from ocrp.security.threat import RateLimiter  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import demo_existing_chatbot as chatbot  # noqa: E402

TENANT = "TEN-LEDBETTER"
CLIENT_ID = "IC-DEMO-CHATBOT"
CUSTOMER = "CUST-10042"
IA_REF = "IA-BROWSER-1"
MESSAGE = ("My jacket arrived with a broken zipper and I would like it "
           "sorted out. The previous agent said it was already handled, "
           "but nothing happened.")


def wait_health(base: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urlopen(base + "/v1/health", timeout=3) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(0.25)
    raise SystemExit("OCRP server did not become healthy in time")


def verify_db(db_path: Path) -> dict:
    """Independent read-only verification of the delivered state."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        handoff = conn.execute(
            "SELECT handoff_id, state, case_id, customer_id, target_channel"
            " FROM integration_handoffs ORDER BY created_at DESC LIMIT 1").fetchone()
        assert handoff is not None, "no handoff row"
        claims = [dict(r) for r in conn.execute(
            "SELECT claim_id, issue_id, claim_type, status, provenance, source_ref,"
            " freshness, created_at FROM claims WHERE case_id=?", (handoff["case_id"],))]
        ops = conn.execute("SELECT COUNT(*) c FROM operations WHERE case_id=?",
                           (handoff["case_id"],)).fetchone()["c"]
        consents = conn.execute("SELECT COUNT(*) c FROM consent_grants WHERE case_id=?",
                                (handoff["case_id"],)).fetchone()["c"]
        proof = conn.execute(
            "SELECT consumed_at IS NOT NULL consumed, COUNT(*) c"
            " FROM integration_launch_proofs WHERE handoff_id=?",
            (handoff["handoff_id"],)).fetchone()
        audits = [r["action"] for r in conn.execute(
            "SELECT action FROM audit_events"
            " WHERE target_id=? ORDER BY rowid", (handoff["handoff_id"],))]
        return {
            "handoff": dict(handoff),
            "claims": claims,
            "operations_count": ops,
            "consent_grants_count": consents,
            "launch_proof_consumed_once": bool(proof["consumed"]) and proof["c"] == 1,
            "audit_actions": audits,
            "checks": {
                "handoff_attached": handoff["state"] == "ATTACHED",
                "case_bound": bool(handoff["case_id"]),
                "identity_bound": handoff["customer_id"] == CUSTOMER,
                "claims_reported": bool(claims) and all(c["status"] == "REPORTED"
                                                         for c in claims),
                "claims_provenance": bool(claims) and all(
                    c["provenance"] == f"integration:{CLIENT_ID}" for c in claims),
                "zero_operations": ops == 0,
                "zero_consents": consents == 0,
            },
        }
    finally:
        conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ocrp-port", type=int, default=8088)
    ap.add_argument("--chatbot-port", type=int, default=8899)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out_dir = Path(args.out) if args.out else ROOT / "artifacts" / "browser_evidence"
    data_dir = Path(args.data_dir) if args.data_dir else out_dir / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    # Re-runnable: wipe ONLY this script's own evidence data dir (audit_events
    # is append-only, so seed reset cannot run over an existing populated DB).
    data_dir.mkdir(parents=True, exist_ok=True)
    for stale in data_dir.glob("*.sqlite*"):
        stale.unlink()
    ocrp_base = f"http://127.0.0.1:{args.ocrp_port}"

    # ---- 1/2. fresh NONPRODUCTION data dir, partner client, mock IdP assertion
    settings = config.load(data_dir, profile="smoke", seed=117,
                           as_of="2026-12-11T12:00:00Z", bind_port=args.ocrp_port)
    seed_all(settings, Seeds(settings.profile, settings.seed, settings.as_of), reset=True)
    clock = Clock()
    conn = db.connect(settings.db_path("ocrp"))
    limiter = RateLimiter(conn, clock)
    svc = IntegrationHandoffService(settings.db_path("ocrp"), clock, limiter,
                                    data_dir=settings.data_dir)
    svc.ensure_demo_partner(tenant_id=TENANT, client_id=CLIENT_ID)
    svc.grant_idp_assertion(IA_REF, CUSTOMER, TENANT, ttl_minutes=30)
    conn.close()
    print(json.dumps({"setup": "seeded+partner+idp", "data_dir": str(data_dir)}))

    # ---- 3. servers
    ocrp_srv = ocrp_app.make_server(settings, enable_voice=False, port=args.ocrp_port)
    threading.Thread(target=ocrp_srv.serve_forever, daemon=True).start()
    health = wait_health(ocrp_base)
    cb_srv = chatbot.serve(args.chatbot_port, ocrp_base, data_dir,
                           identity_assertion_ref=IA_REF)
    print(json.dumps({"servers": {"ocrp": ocrp_base,
                                  "chatbot": f"http://127.0.0.1:{args.chatbot_port}"},
                      "health": health}, indent=2))

    failures: list[str] = []
    browser_responses: list[dict] = []
    console_lines: list[str] = []
    try:
        # ---- 4. the real browser flow (cross-platform: Edge or Chrome on
        # Windows, bundled Chromium anywhere; OCRP_BROWSER_CHANNEL overrides)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            headless = os.environ.get("OCRP_BROWSER_HEADLESS", "1") != "0"
            browser = None
            for channel in ([os.environ["OCRP_BROWSER_CHANNEL"]]
                            if os.environ.get("OCRP_BROWSER_CHANNEL")
                            else ["msedge", "chrome", None]):
                try:
                    browser = p.chromium.launch(channel=channel, headless=headless)
                    break
                except Exception:
                    continue
            if browser is None:
                raise RuntimeError("no launchable browser (tried msedge, chrome, "
                                   "chromium; run: playwright install chromium)")
            context = browser.new_context()
            page = context.new_page()

            def on_response(resp):
                if "/v1/" in resp.url or "/chatbot/" in resp.url:
                    try:
                        body = resp.json()
                    except Exception:
                        body = "<non-json>"
                    browser_responses.append({"url": resp.url, "status": resp.status,
                                              "body": body})
            page.on("response", on_response)
            page.on("console", lambda m: console_lines.append(f"{m.type}: {m.text}"))

            page.goto(f"http://127.0.0.1:{args.chatbot_port}/", wait_until="load")
            page.screenshot(path=str(out_dir / "01_chatbot_page.png"))
            page.fill("#msg", MESSAGE)
            page.click("#send")
            # Poll instead of wait_for_function: the OCRP CSP (script-src
            # 'self') blocks string-eval predicates in the page.
            deadline = time.time() + 15
            while time.time() < deadline:
                if "our resolution platform" in page.locator("#log").inner_text():
                    break
                time.sleep(0.25)
            else:
                raise SystemExit("chatbot reply never appeared")
            page.screenshot(path=str(out_dir / "02_chatbot_replied.png"))

            with context.expect_page(timeout=20000) as popup_info:
                page.click("#voice")
            launch_page = popup_info.value
            launch_page.on("response", on_response)
            launch_page.wait_for_load_state("load")
            deadline = time.time() + 20
            launch_text = ""
            while time.time() < deadline:
                launch_text = launch_page.locator("#out").inner_text()
                if "Case" in launch_text or "failed" in launch_text.lower() \
                        or "not established" in launch_text:
                    break
                time.sleep(0.25)
            else:
                raise SystemExit("launch page never produced a result")
            launch_page.screenshot(path=str(out_dir / "03_launch_attached.png"))
            m = re.search(r"Case (\S+) is ready", launch_text)
            case_id = m.group(1) if m else None
            browser.close()

        print(json.dumps({"browser": {"launch_text": launch_text,
                                      "case_id_from_page": case_id}}, indent=2))

        # ---- 5. verify the delivered state in SQLite (artifact, not logs)
        verification = verify_db(settings.db_path("ocrp"))
        verification["browser_case_id"] = case_id
        verification["checks"]["browser_and_db_agree"] = (
            case_id is not None and verification["handoff"]["case_id"] == case_id)
        for name, ok in verification["checks"].items():
            if not ok:
                failures.append(name)

        # ---- 6. artifacts
        (out_dir / "browser_responses.json").write_text(
            json.dumps(browser_responses, indent=2), encoding="ascii")
        (out_dir / "console.log").write_text("\n".join(console_lines),
                                             encoding="ascii")
        verification["failures"] = failures
        (out_dir / "verification.json").write_text(
            json.dumps(verification, indent=2), encoding="ascii")
    finally:
        cb_srv.shutdown()
        ocrp_srv.shutdown()

    print(json.dumps({"verification": verification, "failures": failures}, indent=2))
    if failures:
        print("BROWSER EVIDENCE FAILED: " + ", ".join(failures))
        return 1
    print("BROWSER EVIDENCE OK: full external-chatbot handoff executed in a real"
          " browser; state verified in SQLite. Voice NOT claimed (headless, no mic).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())