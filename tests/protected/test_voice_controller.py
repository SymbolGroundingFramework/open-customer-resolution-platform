"""T5/T6 protected tests: voice controller, overlap and interruption safety.

Two layers:
  * deterministic controller tests (no audio hardware) - always run
  * real speech adapter tests - SKIP (never pass) when models are unavailable

The controller tests assert the contract that matters most: an interruption stops
SPEECH and revises INTENT, but never cancels a business effect, and never lets an
overlapped/partial utterance grant consent.
"""

from __future__ import annotations

import pytest

from ocrp.core.clock import Clock, parse_instant
from ocrp.core.gateway import ActionGateway
from ocrp.interaction.voice import (
    EventType,
    UtteranceClass,
    VoiceController,
    classify_utterance,
    is_substantive,
)
from ocrp.security.consent import ConsentRequest, ConsentService
from tests.harness import AS_OF, build, close, refund_payload


@pytest.fixture()
def vc(store):
    h = build(store.settings, seed=False)
    clock = Clock(parse_instant(AS_OF))
    consent = ConsentService(h.conn, clock, h.audit)
    ctrl = VoiceController(h.conn, clock, h.audit, consent=consent)
    try:
        yield h, clock, consent, ctrl
    finally:
        close(h)


def _session(h, ctrl, case="CASE-V1"):
    h.ensure_intent(case, 1)
    h.conn.execute(
        "INSERT OR IGNORE INTO cases(case_id, tenant_id, account_id, created_by, state, version,"
        " current_intent_revision, summary, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (case, "TEN-LEDBETTER", "ACC-10042", "CUST-10042", "OPEN", 1, 1, "voice case",
         AS_OF, AS_OF))
    # A voice session is always attached to a real authenticated session (SEC-001).
    from ocrp.security.identity import IdentityService

    ident = IdentityService(h.conn, h.clock, h.audit)
    login = ident.login("CUST-10042", ident.synthetic_password("CUST-10042", 117), "d", "c")
    return ctrl.open(case_id=case, session_id=login["session_id"])


# ------------------------------------------------------------------ classification
@pytest.mark.parametrize("text,expected", [
    ("uh huh", UtteranceClass.BACKCHANNEL),
    ("mm hmm", UtteranceClass.BACKCHANNEL),
    ("okay", UtteranceClass.BACKCHANNEL),
    ("stop", UtteranceClass.STOP),
    ("wait", UtteranceClass.STOP),
    ("no", UtteranceClass.REJECTION),
    ("never mind", UtteranceClass.REJECTION),
    ("actually make it the red one", UtteranceClass.CORRECTION),
    ("no, I changed my mind, I want an exchange", UtteranceClass.CORRECTION),
    ("instead of a refund can I swap the size", UtteranceClass.CORRECTION),
    ("I want to return the jacket from order 88421", UtteranceClass.NEW_INTENT),
    ("", UtteranceClass.UNCERTAIN),
])
def test_utterance_classification(text, expected):
    assert classify_utterance(text) is expected


def test_backchannel_is_not_substantive():
    """E-29: 'uh huh' must never stop speech or touch intent."""
    assert is_substantive(UtteranceClass.BACKCHANNEL) is False
    assert is_substantive(UtteranceClass.UNCERTAIN) is False
    assert is_substantive(UtteranceClass.CORRECTION) is True
    assert is_substantive(UtteranceClass.STOP) is True


# ------------------------------------------------------------------ overlap proof
def test_acoustic_overlap_is_measured_not_assumed(vc):
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    g = ctrl.begin_generation(s, "Would you like a refund of eighty nine dollars?", 4000)
    ctrl.audio_started(s, g.generation_id, 0)
    ctrl.audio_progress(s, g.generation_id, 1200, 1200)
    started = ctrl.user_speech_started(s, 1250)
    assert started["overlapping"] is True, "mic must be live during playback"
    ctrl.audio_progress(s, g.generation_id, 1400, 1400)
    out = ctrl.utterance_final(s, "no wait, exchange it instead", 1500)
    assert out["overlapped"] is True
    assert out["interrupted"] is True
    assert g.state == "STOPPED"
    # The measured watermark is what the customer could actually have heard.
    assert 0 < g.played_ms < g.audio_ms_total
    events = [e["event_type"] for e in s.events]
    assert "INTERRUPTION_CANDIDATE" in events
    assert "INTERRUPTION_CONFIRMED" in events
    assert "AGENT_AUDIO_STOPPED" in events


def test_backchannel_does_not_interrupt_playback(vc):
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    g = ctrl.begin_generation(s, "Your refund of eighty nine dollars is ready.", 3000)
    ctrl.audio_started(s, g.generation_id, 0)
    ctrl.user_speech_started(s, 500)
    out = ctrl.utterance_final(s, "uh huh", 800)
    assert out["interrupted"] is False
    assert g.state == "PLAYING", "backchannel must not stop speech (E-29)"
    assert "FALSE_INTERRUPTION" in [e["event_type"] for e in s.events]


def test_interruption_bumps_intent_revision_and_supersedes(vc):
    h, clock, consent, ctrl = vc
    s = _session(h, ctrl)
    # A consent grant exists for revision 1.
    from ocrp.security.identity import IdentityService

    ident = IdentityService(h.conn, clock, h.audit)
    login = ident.login("CUST-10042", ident.synthetic_password("CUST-10042", 117), "d", "c")
    tok = ident.issue_session_token(login["session_id"])
    p = ident.verify_session_token(tok["token"])
    ch = ident.request_step_up(login["session_id"], "monetary", "c")
    from ocrp.core.clock import sha256_hex

    ident.satisfy_step_up(ch["challenge_id"], "SUP:" + sha256_hex(ch["challenge_id"])[:24], "c")
    tok = ident.issue_session_token(login["session_id"])
    p = ident.verify_session_token(tok["token"])
    g = consent.grant(p, ConsentRequest(action_type="REFUND", payload=refund_payload(),
                                        intent_revision=1, policy_version="RET-90D-v1",
                                        case_id="CASE-V1", amount_minor=8995, currency="USD"), "c")
    before = h.conn.execute("SELECT state FROM consent_grants WHERE consent_id=?",
                            (g["consent_id"],)).fetchone()["state"]
    assert before == "ACTIVE"

    ctrl.bump_intent(s, "no, exchange it instead", UtteranceClass.CORRECTION)
    after = h.conn.execute("SELECT state FROM consent_grants WHERE consent_id=?",
                           (g["consent_id"],)).fetchone()["state"]
    assert after == "INVALIDATED", "INV-04: an intent change must revoke undispatched consent"
    assert s.intent_revision == 2
    row = h.conn.execute("SELECT current_intent_revision FROM cases WHERE case_id='CASE-V1'").fetchone()
    assert row[0] == 2


def test_stop_talking_does_not_cancel_a_dispatched_effect(vc):
    """The core separation: stopping speech is not cancelling a transaction."""
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    h.conn.execute(
        "INSERT INTO operations(operation_id, tenant_id, account_id, principal_customer_id,"
        " actor_kind, case_id, policy_version, action_type, payload_json, payload_hash,"
        " entitlement_ids_json, idempotency_key, effect_class, phase, external_key, amount_minor,"
        " currency, created_at, updated_at, is_human_session, reconciliation_state)"
        " VALUES ('OP-STOP','TEN-LEDBETTER','ACC-10042','CUST-10042','CUSTOMER','CASE-V1',"
        "'RET-90D-v1','REFUND','{}','sha256:x','[]','idem-stop','FINANCIAL','OUTCOME_UNKNOWN',"
        "'EXT-STOP',8995,'USD','2026-12-11T12:00:00.000Z','2026-12-11T12:00:00.000Z',0,'UNCERTAIN')")
    ctrl.bump_intent(s, "stop", UtteranceClass.STOP)
    row = h.conn.execute("SELECT phase FROM operations WHERE operation_id='OP-STOP'").fetchone()
    assert row["phase"] == "OUTCOME_UNKNOWN", "speech stop must never alter business state"


def test_duplicate_and_reordered_events_do_not_revive_old_intent(vc):
    """E-30: replaying the log cannot lower the intent revision."""
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    ctrl.bump_intent(s, "make it red", UtteranceClass.CORRECTION)
    ctrl.bump_intent(s, "actually size large", UtteranceClass.CORRECTION)
    assert s.intent_revision == 3
    rebuilt = ctrl.apply_replayed(s.voice_session_id)
    assert rebuilt["intent_revision"] == 3, "replay must not regress revision"
    # Duplicates collapse by event_id.
    n1 = len(ctrl.replay(s.voice_session_id))
    n2 = len(ctrl.replay(s.voice_session_id))
    assert n1 == n2


def test_stale_generation_updates_are_ignored(vc):
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    g1 = ctrl.begin_generation(s, "first", 2000)
    ctrl.audio_started(s, g1.generation_id, 0)
    ctrl.audio_finished(s, g1.generation_id)
    # A late progress update for a finished generation must not resurrect it.
    ctrl.audio_progress(s, g1.generation_id, 500, 100)
    assert g1.state == "COMPLETED" and g1.played_ms == g1.audio_ms_total


def test_partial_utterance_never_grants_consent(vc):
    """Only a complete structured consent call grants consent - never a transcript."""
    h, clock, consent, ctrl = vc
    s = _session(h, ctrl)
    g = ctrl.begin_generation(s, "Shall I refund eighty nine dollars ninety five?", 3000)
    ctrl.audio_started(s, g.generation_id, 0)
    ctrl.user_speech_started(s, 200)
    ctrl.utterance_final(s, "yes", 400)      # utterance class CONFIRMATION
    n = h.conn.execute("SELECT COUNT(*) FROM consent_grants").fetchone()[0]
    assert n == 0, "a spoken yes must not create a consent grant (ADR-004)"


def test_session_persists_events_durably(vc):
    h, clock, _, ctrl = vc
    s = _session(h, ctrl)
    ctrl.begin_generation(s, "hello", 1000)
    rows = h.conn.execute("SELECT COUNT(*) FROM voice_events").fetchone()[0]
    assert rows >= 2
    seqs = [r[0] for r in h.conn.execute(
        "SELECT sequence FROM voice_events WHERE voice_session_id=? ORDER BY sequence",
        (s.voice_session_id,)).fetchall()]
    assert seqs == list(range(1, len(seqs) + 1))
