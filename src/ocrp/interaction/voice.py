"""Voice session, overlap detection and interruption control (contracts/voice.md Sec.2-Sec.3).

Design: ONE deterministic controller owns the session's conversational state
(intent revision, pending proposal, consent revocation). Transports (LiveKit,
WebSocket) only deliver normalized events; the browser only reports what its
audio pipeline actually observed.

The critical separation, stated once and enforced everywhere:

    Stopping agent speech is NOT cancelling a business transaction.

Pausing/stopping playback cancels *audio and generation*. It does not touch a
dispatched operation. If a proposal was merely reserved, the intent revision bump
supersedes it; if anything was already sent, it stays OUTCOME_UNKNOWN until
reconciled (RET-BARGE-002).

Overlap is measured, not assumed: the client sends playback watermarks and the
controller records, for every confirmed interruption, the exact playback time and
how much agent audio had actually been played.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from enum import Enum

from ocrp.core.clock import Clock, iso, opaque_id

SCHEMA_VERSION = "voi-events/1"


class EventType(str, Enum):
    USER_SPEECH_STARTED = "USER_SPEECH_STARTED"
    USER_TRANSCRIPT_PARTIAL = "USER_TRANSCRIPT_PARTIAL"
    USER_TRANSCRIPT_FINAL = "USER_TRANSCRIPT_FINAL"
    USER_TURN_COMPLETED = "USER_TURN_COMPLETED"
    AGENT_GENERATION_STARTED = "AGENT_GENERATION_STARTED"
    AGENT_AUDIO_QUEUED = "AGENT_AUDIO_QUEUED"
    AGENT_AUDIO_STARTED = "AGENT_AUDIO_STARTED"
    AGENT_AUDIO_PROGRESS = "AGENT_AUDIO_PROGRESS"
    INTERRUPTION_CANDIDATE = "INTERRUPTION_CANDIDATE"
    INTERRUPTION_CONFIRMED = "INTERRUPTION_CONFIRMED"
    FALSE_INTERRUPTION = "FALSE_INTERRUPTION"
    AGENT_AUDIO_STOPPED = "AGENT_AUDIO_STOPPED"
    AGENT_GENERATION_CANCELED = "AGENT_GENERATION_CANCELED"
    SESSION_ENDED = "SESSION_ENDED"
    ADAPTER_ERROR = "ADAPTER_ERROR"
    # Declared here so the event vocabulary is complete and typed (VOI-Sec.2).
    # An intent revision is a first-class conversational event, not an implicit
    # side effect of a transcript.
    INTENT_REVISED = "INTENT_REVISED"


class UtteranceClass(str, Enum):
    CORRECTION = "CORRECTION"
    NEW_INTENT = "NEW_INTENT"
    STOP = "STOP"
    BACKCHANNEL = "BACKCHANNEL"
    CONFIRMATION = "CONFIRMATION"
    REJECTION = "REJECTION"
    UNCERTAIN = "UNCERTAIN"


BACKCHANNEL_TOKENS = {
    "uh huh", "uh-huh", "uhhuh", "mm hmm", "mm-hmm", "mmm", "yeah", "yep", "mmkay",
    "okay", "ok", "right", "sure", "i see", "uh", "um", "hmm", "mhm", "yes",
}
STOP_TOKENS = {"stop", "stop it", "wait", "hold on", "pause", "hang on", "one second"}
CORRECTION_VERBS = ("no ", "actually", "instead", "rather", "change", "make it",
                    "i meant", "not that", "wait no", "sorry", "let me change")
REJECTION_HINTS = ("no", "nope", "no thanks", "never mind", "nevermind", "don't",
                   "do not", "cancel", "not that")


@dataclass
class Generation:
    generation_id: str
    text: str
    started_ms: int
    audio_ms_total: int = 0
    played_ms: int = 0
    state: str = "QUEUED"        # QUEUED | PLAYING | STOPPED | COMPLETED | CANCELED
    stopped_at_ms: int | None = None
    stop_latency_ms: int | None = None
    heard_text: str = ""


@dataclass
class VoiceSession:
    voice_session_id: str
    case_id: str | None
    session_id: str | None
    origin: str
    sequence: int = 0
    intent_revision: int = 0
    active_generation: Generation | None = None
    speaking: bool = False
    last_user_speech_ms: int = 0
    projects: dict = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)

    def next_seq(self) -> int:
        self.sequence += 1
        return self.sequence


def classify_utterance(text: str) -> UtteranceClass:
    """Classify what the customer said.

    Order matters: a CORRECTION outranks a bare "no", because "no, make it red"
    is a change of mind, not a refusal. Only a *standalone* refusal counts as
    REJECTION.
    """
    t = (text or "").strip().lower().rstrip(".!? ")
    words = t.split()
    if not t:
        return UtteranceClass.UNCERTAIN
    if t in BACKCHANNEL_TOKENS and len(words) <= 2:
        return UtteranceClass.BACKCHANNEL
    if t in STOP_TOKENS:
        return UtteranceClass.STOP
    # A correction signal anywhere, or explicit change language, wins.
    if any(v in t for v in CORRECTION_VERBS) or (" instead" in t) or ("changed my mind" in t):
        return UtteranceClass.CORRECTION
    if t in ("no", "nope", "never mind", "nevermind", "no thanks", "cancel",
             "don't", "do not", "forget it"):
        return UtteranceClass.REJECTION
    if t in ("yes", "yes please", "correct", "confirm", "that's right", "thats right",
             "go ahead", "please do"):
        return UtteranceClass.CONFIRMATION
    if any(t.startswith(h) for h in REJECTION_HINTS if h not in ("no",)):
        return UtteranceClass.REJECTION
    if len(words) >= 3:
        return UtteranceClass.NEW_INTENT
    return UtteranceClass.UNCERTAIN


def is_substantive(cls: UtteranceClass) -> bool:
    """Backchannels must never stop speech or touch intent (E-29)."""
    return cls in (UtteranceClass.CORRECTION, UtteranceClass.NEW_INTENT,
                   UtteranceClass.STOP, UtteranceClass.REJECTION)


class VoiceController:
    """Deterministic voice state machine + durable event log."""

    def __init__(self, conn: sqlite3.Connection, clock: Clock, audit, consent=None,
                 cases=None, on_interrupt=None) -> None:
        self.conn = conn
        self.clock = clock
        self.audit = audit
        self.consent = consent
        self.cases = cases
        self.on_interrupt = on_interrupt     # callback: (session, class, text) -> None
        self.sessions: dict[str, VoiceSession] = {}

    # ------------------------------------------------------------------ session
    def open(self, *, case_id: str | None, session_id: str | None, origin: str = "BROWSER",
             adapter_status: str = "SUPPORTED", runtime: str = "webrtc") -> VoiceSession:
        vsid = "VS-" + opaque_id("s", 10)
        self.conn.execute(
            "INSERT INTO voice_sessions(voice_session_id, case_id, session_id, runtime, room_ref,"
            " opened_at, adapter_status) VALUES (?,?,?,?,?,?,?)",
            (vsid, case_id, session_id, runtime, "room-" + vsid, iso(self.clock.now()),
             adapter_status))
        s = VoiceSession(voice_session_id=vsid, case_id=case_id, session_id=session_id,
                         origin=origin)
        self.sessions[vsid] = s
        return s

    def close(self, s: VoiceSession) -> None:
        self.record(s, EventType.SESSION_ENDED, {"reason": "closed"})
        self.conn.execute("UPDATE voice_sessions SET closed_at=? WHERE voice_session_id=?",
                          (iso(self.clock.now()), s.voice_session_id))

    # -------------------------------------------------------------- agent audio
    def begin_generation(self, s: VoiceSession, text: str, audio_ms_total: int) -> Generation:
        g = Generation(generation_id="GEN-" + opaque_id("g", 8), text=text,
                       started_ms=self.clock.tick_ms(0), audio_ms_total=audio_ms_total)
        s.active_generation = g
        s.projects[g.generation_id] = g
        self.record(s, EventType.AGENT_GENERATION_STARTED,
                    {"generation_id": g.generation_id, "text": text,
                     "generated_text_len": len(text)})
        self.record(s, EventType.AGENT_AUDIO_QUEUED,
                    {"generation_id": g.generation_id, "audio_ms": audio_ms_total})
        return g

    def audio_started(self, s: VoiceSession, generation_id: str, at_ms: int) -> None:
        g = s.projects.get(generation_id)
        if g is None or g.state not in ("QUEUED", "PLAYING"):
            return   # stale generation update (VOI-Sec.2 idempotent/reordered handling)
        g.state = "PLAYING"
        self.record(s, EventType.AGENT_AUDIO_STARTED,
                    {"generation_id": generation_id, "monotonic_ms": at_ms})

    def audio_progress(self, s: VoiceSession, generation_id: str, played_ms: int,
                       at_ms: int) -> None:
        g = s.projects.get(generation_id)
        if g is None or g.state != "PLAYING":
            return
        g.played_ms = max(g.played_ms, int(played_ms))
        self.record(s, EventType.AGENT_AUDIO_PROGRESS,
                    {"generation_id": generation_id, "played_ms": g.played_ms,
                     "monotonic_ms": at_ms})

    def audio_finished(self, s: VoiceSession, generation_id: str) -> None:
        g = s.projects.get(generation_id)
        if g is None or g.state != "PLAYING":
            return
        g.state = "COMPLETED"
        g.played_ms = g.audio_ms_total
        g.heard_text = g.text
        s.active_generation = None

    # ------------------------------------------------------------ user speech
    def user_speech_started(self, s: VoiceSession, at_ms: int) -> dict:
        s.speaking = True
        s.last_user_speech_ms = at_ms
        g = s.active_generation
        overlapping = bool(g and g.state == "PLAYING")
        self.record(s, EventType.USER_SPEECH_STARTED,
                    {"monotonic_ms": at_ms, "overlapping_agent_audio": overlapping,
                     "agent_generation_id": g.generation_id if g else None,
                     "agent_played_ms_at_capture": g.played_ms if g else 0})
        return {"overlapping": overlapping}
        # NOTE: the mic is never muted here. Continuous capture during playback is
        # what makes this acoustic duplex rather than half duplex.

    def utterance_final(self, s: VoiceSession, text: str, at_ms: int) -> dict:
        """Handle a finalized user utterance: classify, maybe interrupt."""
        s.speaking = False
        cls = classify_utterance(text)
        substantive = is_substantive(cls)
        g = s.active_generation
        was_playing = bool(g and g.state == "PLAYING")
        result = {"utterance_class": cls.value, "interrupted": False,
                  "overlapped": was_playing, "intent_revision": s.intent_revision}

        if was_playing:
            self.record(s, EventType.INTERRUPTION_CANDIDATE,
                        {"generation_id": g.generation_id, "text": text,
                         "class": cls.value, "substantive": substantive})
            if substantive:
                latency = self._stop_playback(s, g, at_ms, reason=f"interruption:{cls.value}")
                self.record(s, EventType.INTERRUPTION_CONFIRMED,
                            {"generation_id": g.generation_id, "text": text,
                             "class": cls.value, "stop_latency_ms": latency,
                             "heard_ms": g.played_ms, "total_ms": g.audio_ms_total,
                             "overlap": True})
                result.update(interrupted=True, stop_latency_ms=latency,
                              heard_ms=g.played_ms)
            else:
                # Backchannel/uncertain noise: keep talking (E-29).
                self.record(s, EventType.FALSE_INTERRUPTION,
                            {"generation_id": g.generation_id, "text": text,
                             "class": cls.value})

        if cls in (UtteranceClass.CORRECTION, UtteranceClass.NEW_INTENT,
                   UtteranceClass.REJECTION):
            result["intent_revision"] = self.bump_intent(s, text, cls)
        elif cls is UtteranceClass.STOP:
            # "Stop talking" ends speech; it cancels nothing in the business layer.
            result["note"] = "stop_cancels_speech_only"
        return result

    def _stop_playback(self, s: VoiceSession, g: Generation, at_ms: int, reason: str) -> int:
        """Fast-path audio stop. Cancels generation/audio ONLY (never transactions)."""
        latency = max(0, int(at_ms) - int(s.last_user_speech_ms)) if s.last_user_speech_ms else 0
        g.state = "STOPPED"
        g.stopped_at_ms = at_ms
        g.stop_latency_ms = latency
        g.heard_text = _prefix_estimate(g.text, g.played_ms, g.audio_ms_total)
        s.active_generation = None
        self.record(s, EventType.AGENT_AUDIO_STOPPED,
                    {"generation_id": g.generation_id, "monotonic_ms": at_ms,
                     "heard_ms": g.played_ms, "total_ms": g.audio_ms_total,
                     "reason": reason, "stop_latency_ms": latency,
                     "playback_receipt_quality": "EXACT_CLIENT_WATERMARK"})
        self.record(s, EventType.AGENT_GENERATION_CANCELED,
                    {"generation_id": g.generation_id,
                     "note": "audio+generation canceled; no business operation touched"})
        return latency

    def bump_intent(self, s: VoiceSession, text: str, cls: UtteranceClass) -> int:
        """INV-04: a material correction supersedes undispatched proposals.

        The new revision must be strictly greater than whatever the case already
        holds - a voice session may attach to a case that text chat already
        advanced (or vice versa), so the controller re-reads the durable maximum
        instead of trusting its in-memory counter.
        """
        durable_max = 0
        if s.case_id:
            row = self.conn.execute(
                "SELECT COALESCE(MAX(intent_revision),0) AS m FROM intent_revisions"
                " WHERE case_id=?", (s.case_id,)).fetchone()
            durable_max = int(row["m"])
        s.intent_revision = max(s.intent_revision, durable_max) + 1
        if s.case_id:
            self.conn.execute(
                "INSERT INTO intent_revisions(case_id, intent_revision, state, summary,"
                " structured_json, superseded_by, created_at, actor)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (s.case_id, s.intent_revision, "ACTIVE", text[:400],
                 json.dumps({"voice_session": s.voice_session_id, "class": cls.value}),
                 None, iso(self.clock.now()), "customer_voice"))
            self.conn.execute(
                "UPDATE intent_revisions SET state='SUPERSEDED', superseded_by=?"
                " WHERE case_id=? AND intent_revision<? AND state='ACTIVE'",
                (s.intent_revision, s.case_id, s.intent_revision))
            self.conn.execute(
                "UPDATE cases SET current_intent_revision=?, version=version+1, updated_at=?"
                " WHERE case_id=?", (s.intent_revision, iso(self.clock.now()), s.case_id))
            if self.consent is not None:
                self.consent.invalidate_for_case(s.case_id, f"intent_revision:{cls.value}",
                                                 correlation=s.voice_session_id,
                                                 actor="voice_controller")
        self.audit.append(action="INTENT_REVISED", actor="customer_voice", actor_kind="CUSTOMER",
                          target_kind="case", target_id=s.case_id or s.voice_session_id,
                          correlation=s.voice_session_id, outcome="SUPERSEDED",
                          case_id=s.case_id, session_id=s.session_id,
                          detail={"intent_revision": s.intent_revision,
                                  "class": cls.value, "text": text[:200]})
        # Record the revision as a durable event so a replayed stream can rebuild
        # the same conversational state (E-30).
        self.record(s, EventType.INTENT_REVISED,
                    {"intent_revision": s.intent_revision, "class": cls.value,
                     "text": text[:400]})
        return s.intent_revision

    # ---------------------------------------------------------------- events
    def record(self, s: VoiceSession, etype: EventType, payload: dict,
               causal: list[str] | None = None) -> str:
        event_id = "VE-" + opaque_id("e", 10)
        seq = s.next_seq()
        pid = payload.get("generation_id")
        mono = payload.get("monotonic_ms", self.clock.tick_ms(0))
        self.conn.execute(
            "INSERT INTO voice_events(event_id, voice_session_id, schema_version, session_id,"
            " turn_id, generation_id, origin, event_type, source_monotonic_time_ms, received_utc,"
            " sequence, causal_parents, payload_json, evidence_ref)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (event_id, s.voice_session_id, SCHEMA_VERSION, s.session_id,
             payload.get("turn_id", f"turn-{seq}"), pid, s.origin, etype.value,
             int(mono), iso(self.clock.now()), seq,
             json.dumps(causal or []), json.dumps(payload, default=str),
             payload.get("evidence_ref")))
        ev = {"event_id": event_id, "sequence": seq, "event_type": etype.value,
              "payload": payload}
        s.events.append(ev)
        return event_id

    def replay(self, voice_session_id: str) -> list[dict]:
        """Idempotent replay: duplicates are collapsed by event_id, order by sequence."""
        rows = self.conn.execute(
            "SELECT * FROM voice_events WHERE voice_session_id=? ORDER BY sequence",
            (voice_session_id,)).fetchall()
        seen: set[str] = set()
        out = []
        for r in rows:
            if r["event_id"] in seen:
                continue
            seen.add(r["event_id"])
            d = dict(r)
            d["payload"] = json.loads(d["payload_json"])
            out.append(d)
        return out

    def apply_replayed(self, voice_session_id: str) -> dict:
        """Rebuild controller state from the durable log (E-30 regression basis).

        Reordered/duplicated events cannot revive a superseded proposal because
        the intent revision only ever increases and stale generations are ignored.
        """
        rows = self.replay(voice_session_id)
        revision = 0
        stopped: set[str] = set()
        for r in rows:
            et, p = r["event_type"], r["payload"]
            if et == EventType.INTENT_REVISED.value:
                # Revisions are monotonic; a late duplicate cannot lower them.
                revision = max(revision, int(p.get("intent_revision", 0)))
            if et == "AGENT_AUDIO_STOPPED" and p.get("generation_id"):
                stopped.add(p["generation_id"])
        # The durable table is authoritative and outranks the event stream.
        row = self.conn.execute(
            "SELECT COALESCE(MAX(intent_revision),0) AS m FROM intent_revisions"
            " WHERE case_id=(SELECT case_id FROM voice_sessions WHERE voice_session_id=?)",
            (voice_session_id,)).fetchone()
        if row is not None:
            revision = max(revision, int(row["m"]))
        return {"events": len(rows), "intent_revision": revision,
                "stopped_generations": sorted(stopped)}


def _prefix_estimate(text: str, played_ms: int, total_ms: int) -> str:
    """Best-effort 'what the customer could have heard'.

    Audio receipts cannot prove comprehension (VOI-Sec.2), so this is explicitly an
    estimate at a proportional character boundary and is labelled as such.
    """
    if total_ms <= 0:
        return ""
    frac = max(0.0, min(1.0, played_ms / total_ms))
    cut = int(len(text) * frac)
    return text[:cut]
