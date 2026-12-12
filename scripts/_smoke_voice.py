"""Voice bridge test: real Piper audio is sent as microphone input.

This exercises the genuine STT path (the bytes go through faster-whisper), which
is what distinguishes it from a text-only test. It is NOT a substitute for the
real-browser microphone evidence required by RET-BARGE-001.
"""

import asyncio
import base64
import json
import pathlib
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")):
    sys.path.insert(0, p)

from ocrp.adapters.speech import PiperTTS, WhisperSTT, resample_pcm16  # noqa: E402
from ocrp.config import Settings                                      # noqa: E402
from tests.harness import AS_OF, SEED, build, close                   # noqa: E402
from ocrp.api.app import build_context                                # noqa: E402
from ocrp.interaction import voice_bridge                             # noqa: E402


def main() -> int:
    td = pathlib.Path(tempfile.mkdtemp())
    s = Settings(data_dir=td, profile="smoke", seed=SEED, as_of=AS_OF, bind_port=0)
    h = build(s)   # seeds + gives services
    ctx = build_context(s)
    tts, stt = PiperTTS(), WhisperSTT()
    from ocrp.core.clock import Clock as _Clock

    # Voice runs on wall time (see VoiceSessionRunner._connect), so the demo token
    # is issued against a live clock rather than the pinned fixture clock.
    deps = voice_bridge.VoiceDeps(settings=s, stt=stt, tts=tts, agent=ctx.agent,
                                  gateway=h.gateway, consent=ctx.consent, clock=_Clock())
    deps.stt_status = stt.capabilities()["status"]
    deps.tts_status = tts.capabilities()["status"]
    print("stt:", deps.stt_status, "tts:", deps.tts_status)

    port = 7899
    voice_bridge.start_bridge_thread(deps, "127.0.0.1", port)
    time.sleep(1.0)

    from ocrp.security.identity import IdentityService
    conn = h.conn
    from ocrp.telemetry.audit import AuditLog as _AuditLog

    ident = IdentityService(conn, deps.clock, _AuditLog(conn, deps.clock))

    login = ident.login("CUST-10042", ident.synthetic_password("CUST-10042", SEED), "test", "c")
    tok = ident.issue_session_token(login["session_id"])["token"]
    print("token ok:", bool(tok))

    async def call():
        import websockets

        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(json.dumps({"token": tok, "type": "hello"}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 60))
                print("<-", msg.get("type"), {k: v for k, v in msg.items()
                                              if k in ("text", "case_id", "voice_session_id",
                                                       "reason", "utterance_class",
                                                       "interrupted", "degraded")})
                if msg.get("type") == "ready":
                    case_id = msg["case_id"]
                    break
            # wait for the greeting to be spoken, then report finishing it
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                print("<-", m.get("type"), m.get("text", "")[:80])
                if m.get("type") == "speak":
                    await ws.send(json.dumps({"type": "audio_started",
                                              "generation_id": m["generation_id"],
                                              "monotonic_ms": 100}))
                    await ws.send(json.dumps({"type": "audio_finished",
                                              "generation_id": m["generation_id"]}))
                    break
            # ---- real speech as microphone input
            wav = pathlib.Path(tempfile.mkdtemp()) / "utt.wav"
            tts.synthesize_to_wav("My jacket from order 88421 is too small and I want a refund.",
                                  wav)
            from ocrp.adapters.speech import read_wav

            pcm, rate, _ = read_wav(wav)
            pcm16 = resample_pcm16(pcm, rate, 16000)
            print(f"sending {len(pcm16)} bytes of synthesized speech as mic input")
            await ws.send(json.dumps({"type": "user_speech_started", "monotonic_ms": 1000}))
            for i in range(0, len(pcm16), 16000):
                chunk = pcm16[i:i + 16000]
                await ws.send(json.dumps({"type": "audio_chunk", "sample_rate": 16000,
                                          "pcm_b64": base64.b64encode(chunk).decode()}))
            await ws.send(json.dumps({"type": "user_audio_end", "monotonic_ms": 3000}))
            deadline = time.time() + 90
            while time.time() < deadline:
                m = json.loads(await asyncio.wait_for(ws.recv(), 90))
                if m.get("type") == "tool_trace":
                    print("   TOOLTRACE:", m.get("trace"))
                    continue
                print("<-", m.get("type"), str(m.get("text", ""))[:110])
                if m.get("type") == "speak":
                    await ws.send(json.dumps({"type": "audio_started",
                                              "generation_id": m["generation_id"],
                                              "monotonic_ms": 4000}))
                    await ws.send(json.dumps({"type": "audio_finished",
                                              "generation_id": m["generation_id"]}))
                if m.get("type") == "proposal":
                    print("   PROPOSAL:", m.get("proposal"))
                if m.get("type") in ("status", "proposal"):
                    return case_id

    case_id = asyncio.run(call())
    print("\ncase:", case_id)
    print("voice events:")
    for r in conn.execute("SELECT sequence, event_type, payload_json FROM voice_events"
                          " ORDER BY sequence").fetchall():
        payload = json.loads(r["payload_json"])
        print(" ", r["sequence"], r["event_type"], payload.get("tool", ""), {k: payload[k] for k in
                                                    ("text", "class", "overlapped",
                                                     "interrupt", "overlapping_agent_audio")
                                                    if k in payload})
    print("latency samples:",
          [tuple(x) for x in conn.execute(
              "SELECT metric, value_ms FROM latency_samples").fetchall()])
    close(h)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
