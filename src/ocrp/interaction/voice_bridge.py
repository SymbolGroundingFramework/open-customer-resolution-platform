"""WebSocket voice bridge: browser <-> deterministic voice controller.

Transport contract with the browser (all messages JSON except audio):
  client -> server
    {"type":"hello","case_id":...,"language":"en"}
    {"type":"user_speech_started","monotonic_ms":N}
    {"type":"audio_chunk","pcm_b64":"...","sample_rate":16000}   (16-bit mono LE)
    {"type":"user_audio_end","monotonic_ms":N}
    {"type":"audio_progress","generation_id":"...","played_ms":N,"monotonic_ms":N}
    {"type":"audio_started","generation_id":"...","monotonic_ms":N}
    {"type":"audio_finished","generation_id":"..."}
    {"type":"playback_stopped_ack","generation_id":"...","monotonic_ms":N}
    {"type":"text","text":"..."}          (text fallback within the same case)
    {"type":"bye"}
  server -> client
    {"type":"ready","voice_session_id":...}
    {"type":"partial","text":...}          (caption while speaking)
    {"type":"final","text":...,"class":...,"interrupted":bool}
    {"type":"speak","generation_id":...,"audio_b64":...,"sample_rate":...,"text":...}
    {"type":"stop_playback","generation_id":...,"reason":...}
    {"type":"status","case_state":...,"intent_revision":N}
    {"type":"degraded","reason":...}
    {"type":"error","code":...}

Authentication: the FIRST message must carry the portal bearer token, or the
connection is closed. A LiveKit room token is obtained separately via
/v1/voice/token and grants NO business authority by itself (SEC-001).
"""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import time
from dataclasses import dataclass

from ocrp.core.cases import CaseError, CaseService
from ocrp.core.clock import Clock, iso
from ocrp.interaction.voice import EventType, VoiceController, classify_utterance
from ocrp.persistence import db
from ocrp.security.consent import ConsentService
from ocrp.security.identity import AuthError, IdentityService
from ocrp.telemetry.audit import AuditLog

MAX_BUFFERED_AUDIO_BYTES = 16000 * 2 * 60   # 60 s of 16 kHz mono at most
MAX_SESSION_SECONDS = 1200


@dataclass
class VoiceDeps:
    settings: object
    stt: object
    tts: object
    agent: object
    gateway: object
    consent: object
    clock: object = None
    stt_status: str = "UNKNOWN"
    tts_status: str = "UNKNOWN"


class VoiceSessionRunner:
    """One logical voice call. Owns its own DB connection and services."""

    def __init__(self, deps: VoiceDeps, token: str, websocket) -> None:
        self.deps = deps
        self.token = token
        self.ws = websocket
        self.loop: asyncio.AbstractEventLoop | None = None
        self.audio = bytearray()
        self.transcribing = False
        self.closed = False
        self.opened_at = time.monotonic()
        self._last_partial = ""
        self.conn = None          # set by _connect()
        self.stt = deps.stt
        self.tts = deps.tts
        self.stt_status = getattr(deps, "stt_status", "UNKNOWN")
        self.tts_status = getattr(deps, "tts_status", "UNKNOWN")

    # ------------------------------------------------------------------ setup
    def _connect(self):
        s = self.deps.settings
        self.conn = db.connect(s.db_path("ocrp"))
        # A live voice call runs on WALL time. A session token is validated against
        # the clock that will keep it fresh for its TTL; using a pinned fixture
        # clock here would make every real token look expired.
        self.clock = self.deps.clock if getattr(self.deps, "clock", None) is not None else Clock()
        self.audit = AuditLog(self.conn, self.clock)
        self.identity = IdentityService(self.conn, self.clock, self.audit)
        self.cases = CaseService(self.conn, self.clock, self.audit)
        self.principal = self.identity.verify_session_token(self.token)
        # Bind the agent and consent to THIS connection: they hold state.
        self.consent = ConsentService(self.conn, self.clock, self.audit)
        if self.deps.agent is not None:
            from ocrp.interaction.agent import ResolutionAgent

            self.agent = ResolutionAgent(self.deps.agent.llm, self.conn,
                                         self.deps.gateway, self.clock, self.audit)
        else:
            self.agent = None

    def _close_db(self) -> None:
        try:
            if self.conn is not None:
                self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ send
    async def send(self, obj: dict) -> None:
        try:
            await self.ws.send(json.dumps(obj, default=str))
        except Exception:  # noqa: BLE001 - peer gone
            self.closed = True

    async def speak(self, text: str) -> None:
        """Synthesize and stream one agent utterance, tracking its generation."""
        if not text.strip() or self.tts is None:
            return
        tts_status = self.tts_status
        if tts_status != "SUPPORTED":
            await self.send({"type": "degraded", "reason": "tts_unavailable",
                             "detail": "Speech output is unavailable; captions continue."})
            await self.send({"type": "transcript_only", "text": text})
            return
        t0 = time.perf_counter()
        try:
            pcm = await asyncio.to_thread(self.tts.synthesize, text)
        except Exception as exc:  # noqa: BLE001
            await self.send({"type": "degraded", "reason": "tts_failed",
                             "detail": type(exc).__name__})
            return
        synth_ms = round((time.perf_counter() - t0) * 1000, 1)
        rate = self.tts.sample_rate
        audio_ms = int(len(pcm) / 2 / rate * 1000)
        gen = self.controller.begin_generation(self.session, text, audio_ms)
        self.conn.execute(
            "INSERT INTO latency_samples(sample_id, metric, value_ms, session_ref, recorded_at)"
            " VALUES (?,?,?,?,?)",
            ("LAT-" + gen.generation_id, "tts_first_byte_estimate", int(round(synth_ms)),
             self.session.voice_session_id, iso(self.clock.now())))
        await self.send({
            "type": "speak", "generation_id": gen.generation_id, "text": text,
            "audio_b64": base64.b64encode(pcm).decode("ascii"),
            "sample_rate": rate, "audio_ms": audio_ms, "synth_ms": synth_ms,
        })

    # ------------------------------------------------------------------ main
    async def run(self, hello: dict | None = None) -> None:
        self.loop = asyncio.get_running_loop()
        try:
            self._connect()
        except AuthError:
            await self.send({"type": "error", "code": "unauthenticated"})
            return

        if hello is None:
            try:
                hello = json.loads(await self.ws.recv())
            except Exception:  # noqa: BLE001
                self._close_db()
                return
        case_id = hello.get("case_id")
        try:
            if case_id:
                self.cases.get_case(case_id, account_id=self.principal.account_id)
            else:
                case_id = self.cases.open_case(
                    account_id=self.principal.account_id,
                    tenant_id=self.principal.tenant_id,
                    created_by=self.principal.customer_id,
                    summary="voice session", correlation="voice")
                self._ensure_intent(case_id, 1, "voice session")
        except CaseError:
            await self.send({"type": "error", "code": "not_found_or_forbidden"})
            self._close_db()
            return

        self.controller = VoiceController(self.conn, self.clock, self.audit,
                                          consent=self.consent, cases=self.cases)
        self.session = self.controller.open(case_id=case_id,
                                            session_id=self.principal.session_id,
                                            runtime="ws-bridge")
        self.history: list[dict] = []
        adapter = self.stt_status
        await self.send({"type": "ready", "voice_session_id": self.session.voice_session_id,
                         "case_id": case_id, "stt": adapter,
                         "tts": self.tts_status,
                         "intent_revision": self.session.intent_revision})
        if adapter != "SUPPORTED":
            await self.send({"type": "degraded", "reason": "stt_unavailable",
                             "detail": "Type instead; your case is unchanged."})
        await self.speak("Hi, this is Ledbetter support. How can I help?")

        while not self.closed:
            if time.monotonic() - self.opened_at > MAX_SESSION_SECONDS:
                await self.send({"type": "error", "code": "session_timeout"})
                break
            try:
                raw = await asyncio.wait_for(self.ws.recv(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except Exception:  # noqa: BLE001
                break
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                continue
            await self.handle(msg)

        try:
            self.controller.close(self.session)
        except Exception:  # noqa: BLE001
            pass
        self._close_db()

    async def handle(self, msg: dict) -> None:
        t = msg.get("type")
        ctrl, sess = self.controller, self.session
        if t == "user_speech_started":
            info = ctrl.user_speech_started(sess, int(msg.get("monotonic_ms", 0)))
            if info.get("overlapping") and sess.active_generation:
                # Fast path: stop audio immediately, before transcription finishes.
                ctrl._stop_playback(sess, sess.active_generation,
                                    int(msg.get("monotonic_ms", 0)), reason="barge_in_fast_path")
                await self.send({"type": "stop_playback",
                                 "generation_id": msg.get("generation_id"),
                                 "reason": "barge_in"})
            elif sess.active_generation:
                await self.send({"type": "stop_playback",
                                 "generation_id": sess.active_generation.generation_id,
                                 "reason": "barge_in"})
        elif t == "audio_chunk":
            try:
                chunk = base64.b64decode(msg.get("pcm_b64", ""))
            except Exception:  # noqa: BLE001
                return
            if len(self.audio) + len(chunk) > MAX_BUFFERED_AUDIO_BYTES:
                await self.send({"type": "error", "code": "audio_budget_exceeded"})
                self.audio.clear()
                return
            self.audio.extend(chunk)
            asyncio.create_task(self._maybe_partial())
        elif t == "user_audio_end":
            await self._finalize(int(msg.get("monotonic_ms", 0)))
        elif t == "audio_started":
            ctrl.audio_started(sess, msg.get("generation_id", ""),
                               int(msg.get("monotonic_ms", 0)))
        elif t == "audio_progress":
            ctrl.audio_progress(sess, msg.get("generation_id", ""),
                                int(msg.get("played_ms", 0)), int(msg.get("monotonic_ms", 0)))
        elif t == "audio_finished":
            ctrl.audio_finished(sess, msg.get("generation_id", ""))
            self._record_playback_receipt(msg.get("generation_id", ""))
        elif t == "text":
            await self._turn(msg.get("text", ""), 0, source="text")
        elif t == "bye":
            self.closed = True

    # ---------------------------------------------------------------- STT path
    async def _maybe_partial(self) -> None:
        if self.transcribing or not self.audio:
            return
        self.transcribing = True
        try:
            pcm = bytes(self.audio)
            res = await asyncio.to_thread(self.stt.transcribe_bytes, pcm, 16000)
            if res.text and res.text != self._last_partial:
                self._last_partial = res.text
                self.controller.record(self.session, EventType.USER_TRANSCRIPT_PARTIAL,
                                       {"text": res.text, "audio_ms": res.audio_ms})
                await self.send({"type": "partial", "text": res.text})
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.transcribing = False

    async def _finalize(self, at_ms: int) -> None:
        pcm = bytes(self.audio)
        self.audio.clear()
        if not pcm:
            return
        try:
            res = await asyncio.to_thread(self.stt.transcribe_bytes, pcm, 16000)
        except Exception as exc:  # noqa: BLE001
            await self.send({"type": "degraded", "reason": "stt_failed",
                             "detail": type(exc).__name__})
            return
        if not res.text.strip():
            return
        self.controller.record(self.session, EventType.USER_TRANSCRIPT_FINAL,
                               {"text": res.text, "audio_ms": res.audio_ms,
                                "stt_latency_ms": res.latency_ms})
        await self._turn(res.text, at_ms, source="voice", stt_ms=res.latency_ms)

    # --------------------------------------------------------------- one turn
    async def _turn(self, text: str, at_ms: int, *, source: str, stt_ms: float = 0.0) -> None:
        ctrl, sess = self.controller, self.session
        outcome = ctrl.utterance_final(sess, text, at_ms)
        await self.send({"type": "final", "text": text, **outcome})
        if outcome.get("interrupted"):
            await self.send({"type": "stop_playback",
                             "generation_id": (sess.active_generation.generation_id
                                               if sess.active_generation else None),
                             "reason": "interruption_confirmed"})
        # A backchannel does not end the user's turn conversationally.
        if outcome.get("utterance_class") == "BACKCHANNEL":
            return
        if self.agent is None:
            await self.send({"type": "degraded", "reason": "agent_unavailable"})
            return
        t0 = time.perf_counter()
        # The agent runs on a worker thread so the event loop keeps servicing audio.
        # SQLite connections are thread-bound, so give that thread its own
        # connection and services; sharing the runner's connection raises
        # ProgrammingError and would silently disable every tool.
        reply = await asyncio.to_thread(self._agent_turn, text)
        agent_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.conn.execute(
            "INSERT INTO latency_samples(sample_id, metric, value_ms, session_ref, recorded_at)"
            " VALUES (?,?,?,?,?)",
            ("LAT-" + ctrl.record(sess, EventType.AGENT_GENERATION_STARTED,
                                  {"text": reply.text, "turn_id": f"turn-{sess.sequence}"})[:12],
             f"end_of_speech_to_agent_text_{source}", int(round(agent_ms)),
             sess.voice_session_id, iso(self.clock.now())))
        self.history += [{"role": "user", "content": text},
                         {"role": "assistant", "content": reply.text}]
        for prop in reply.proposals:
            await self.send({"type": "proposal", "proposal": prop})
        await self.send({"type": "tool_trace", "trace": reply.tool_trace})
        await self.send({"type": "status", "case_state": self._case_state(),
                         "intent_revision": sess.intent_revision})
        await self.speak(reply.text)

    def _agent_turn(self, text: str):
        """Run one agent turn on a thread-local connection.

        Everything the turn touches must be built on THIS connection: the agent,
        the audit log AND the Action Gateway (which holds consent + DB state).
        Sharing any of them across threads is a latent ProgrammingError.
        """
        from ocrp.core.gateway import ActionGateway
        from ocrp.interaction.agent import ResolutionAgent
        from ocrp.security.consent import ConsentService

        conn = db.connect(self.deps.settings.db_path("ocrp"))
        try:
            clock = self.clock
            audit = AuditLog(conn, clock)
            consent = ConsentService(conn, clock, audit)
            gateway = ActionGateway(conn, clock, audit, consent, self.deps.gateway.sims,
                                    threat=self.deps.gateway.threat,
                                    fault_hooks=self.deps.gateway.faults)
            agent = ResolutionAgent(self.deps.agent.llm, conn, gateway, clock, audit)
            return agent.respond(principal=self.principal, case_id=self.session.case_id,
                                 history=self.history, user_text=text, voice_mode=True)
        finally:
            conn.close()

    def _case_state(self) -> str:
        try:
            return self.cases.projection(self.session.case_id,
                                         account_id=self.principal.account_id)["state"]
        except Exception:  # noqa: BLE001
            return "UNKNOWN"

    def _record_playback_receipt(self, generation_id: str) -> None:
        g = self.session.projects.get(generation_id)
        if g is None:
            return
        frac = g.played_ms / g.audio_ms_total if g.audio_ms_total else 0
        self.conn.execute(
            "INSERT OR REPLACE INTO playback_receipts(receipt_id, voice_session_id,"
            " generation_id, audio_ms_played, played_chars, quality, observed_at)"
            " VALUES (?,?,?,?,?,?,?)",
            ("PR-" + generation_id, self.session.voice_session_id, generation_id,
             g.played_ms, int(len(g.text) * frac),
             "EXACT" if g.state == "COMPLETED" else "ESTIMATED", iso(self.clock.now())))

    def _ensure_intent(self, case_id: str, revision: int, summary: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO intent_revisions(case_id, intent_revision, state, summary,"
            " structured_json, created_at, actor) VALUES (?,?,?,?,?,?,?)",
            (case_id, revision, "ACTIVE", summary, "{}", iso(self.clock.now()), "customer"))


def start_bridge_thread(deps: VoiceDeps, host: str, port: int) -> tuple[threading.Thread, object]:
    """Run a small websockets server on its own thread inside the portal process."""
    from websockets.server import serve

    async def handler(ws):
        runner = None
        try:
            from websockets.exceptions import ConnectionClosed

            # Authenticate with the first frame before allocating a DB connection.
            auth_msg = await asyncio.wait_for(ws.recv(), timeout=15)
            payload = json.loads(auth_msg)
            runner = VoiceSessionRunner(deps, payload.get("token", ""), ws)
            await runner.run(hello=payload)
        except ConnectionClosed:
            return
        except Exception:  # noqa: BLE001 - a voice failure must not kill the server
            import os
            import traceback

            if os.environ.get("OCRP_DEBUG") == "1":
                traceback.print_exc()
            if runner is not None:
                await runner.send({"type": "error", "code": "voice_failed"})

    loop = asyncio.new_event_loop()

    def run():
        asyncio.set_event_loop(loop)
        stop_event = asyncio.Event()

        async def main():
            async with serve(handler, host, port, max_size=4 * 1024 * 1024,
                            ping_interval=20, ping_timeout=20):
                await stop_event.wait()

        try:
            loop.run_until_complete(main())
        finally:
            loop.close()

    thread = threading.Thread(target=run, daemon=True, name="voice-bridge")
    thread.start()
    return thread, loop
