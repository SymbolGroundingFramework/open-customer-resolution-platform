# Contract VOI - Browser Voice, Full Duplex, Models and Runtime Adapters

**Normative M1** for `WEB_VOICE_VERIFIED`, with M0 consent and dispatch protection whenever voice can propose customer mutations. Voice application is browser-first. SIP/PSTN, Pipecat parity, ADK and native model duplex are separate X qualifications.

## 1. Duplex definitions and initial reference

- `ACOUSTIC_DUPLEX`: continuously capture microphone audio while agent audio is playing, across concurrent in/out streams; prove with timing traces.
- `BARGE_IN`: user can start speaking during agent playback, and system recognizes a substantive interruption and stops relevant playback with measured latency.
- `CONVERSATIONAL_DUPLEX`: system can classify meaningful overlap (correction, backchannel, new request, stop, uncertainty), respond appropriately and preserve speech/intent. Distinguish substantive interruption from "uh-huh" and ambient audio.
- `NATIVE_MODEL_DUPLEX`: a qualified speech-to-speech model models overlap internally. **Not a prerequisite for reference shipping cascade**, but requires separate experimental conformance and reliable structured intent before writes.

Reference must deliver acoustic duplex + barge-in + overlap handling using a real WebRTC browser and a streaming **local STT -> local Qwen4 -> streaming local TTS** cascade, with LiveKit as default. Do not falsely label cascade as native-model duplex. Optional Moshi/AmphionLive/other candidates qualify only if license/hardware, transcription/intent, tool/consent and real audio gates pass.

## 2. Normalized events and ordering

All runtime events include `schema_version`, `event_id`, `session_id`, `turn_id`, optional `generation_id`, `origin`, `event_type`, `source_monotonic_time_ms`, `received_utc`, monotonically ordered session `sequence`, `causal_parents`, `payload`, and capability/evidence reference. Required event types: `USER_SPEECH_STARTED`, `USER_TRANSCRIPT_PARTIAL`, `USER_TRANSCRIPT_FINAL`, `USER_TURN_COMPLETED`, `AGENT_GENERATION_STARTED`, `AGENT_AUDIO_QUEUED`, `AGENT_AUDIO_STARTED`, `AGENT_AUDIO_PROGRESS`, `INTERRUPTION_CANDIDATE`, `INTERRUPTION_CONFIRMED`, `FALSE_INTERRUPTION`, `AGENT_AUDIO_STOPPED`, `AGENT_GENERATION_CANCELED`, `SESSION_ENDED`, `ADAPTER_ERROR`. Idempotently process duplicate/reordered events and reject stale generation updates. Clocks from remote browser and server must never be casually equated; keep origin and measured offset uncertainty.

Separate `generated_text`, `queued_audio`, `transmitted_or_played_audio_range`, `playback_receipt_quality`, and `text_user_could_have_heard`. Audio receipts do not prove human comprehension. If no reliable watermark, mark `UNKNOWN` and avoid promising what customer heard.

Voice runtime adapter operations: `open_session`, `close_session`, `event_stream`, `play_audio_stream`, `stop_playback`, `get_playback_watermark`, `get_capabilities`. A real runtime emits evidence, not test-synthesized events for a live release. Pipecat adapter maps its native event/frame/control semantics to the same envelope without duplicating transport ownership unnecessarily.

## 3. Overlap and interruption protocol

1. Continuously capture mic during TTS, with echo suppression and noise mitigation. Detect candidate interruption without discarding the beginning of user speech.
2. Fast control path pauses/stops playback on sufficiently confirmed substantive interruption. Slow path classifies utterance: `CORRECTION`, `NEW_INTENT`, `STOP`, `BACKCHANNEL`, `CONFIRMATION`, `REJECTION`, `UNCERTAIN`.
3. Cancel LLM generation and unsent TTS buffers best-effort; do not mistake successful generation cancellation for external business cancellation. Record latency and actual delivered watermark/unknown.
4. On meaningful correction, increment durable `intent_revision` and supersede undispatched proposals, revoke obsolete consent and re-evaluate action. On uncertain speech, clarify and do not dispatch.
5. If operation might be dispatched, maintain or enter `OUTCOME_UNKNOWN` and reconcile. `Stop talking` terminates speech, not a committed refund.
6. On false interruption/backchannel, resume from reliable played boundary or regenerate safe response; do not repeat an invented confirmation.
7. Browser refresh, reconnect, microphone permission revoke, session expiry, speech model crash, partial ASR, duplicated/delayed events and second voice in room cannot produce accidental consent; text fallback preserves case and obligations.
8. Text/voice channel switch retains authenticated scope only if still fresh and valid. Transcript alone cannot represent an irrevocable financial approval; high-impact actions prefer on-screen confirmation.

## 4. Hardware, Windows and model qualification

`scripts/probe_env.py` reports Windows version, CPU/GPU, available inference backends proven by a *tiny actual operation*, unified RAM, measured memory, model servers on user-configured **loopback** endpoints, Qwen model identity/context/tool-call support, microphone/speaker devices, sample rates, and dependency health. Never scan external addresses or guess whether ROCm/Vulkan/DirectML works. Local server discovery should be configurable and bounded; no hardcoded Qwen variant. STT/TTS selection based on independently measured first-chunk latency, cancellation, memory, words and false interruption, license, Windows support. Consider sherpa-onnx/whisper.cpp and Piper/Pocket TTS/Kokoro as candidates, not guaranteed defaults.

Self-hosted LiveKit transport is preferred. WSL2 can support auxiliary components if documented, but the user-facing Windows app and audio verification must run on native Windows to claim Windows support. Linux x86-64 and macOS Apple Silicon each require their own qualification record. Publish model weight license, hashes, inference engine version, GPU backend, memory usage, TTFT and PCM audio traces, not just a marketing model name. WebRTC tokens are short-lived and session-scoped; no business authorization from room membership.

## 5. Test cases and metrics

Real browser input and output must overlap demonstrably. Inject known foreground speech at multiple offsets into agent output (including during consent prompts, TTS buffering, tool call and immediately before dispatch) and record VAD, ASR, audio stop, intent revision, dispatch ledger and actual effects. Separate controlled replay tests from real microphone tests. Script backchannels and echo, background speech, noise, whisper, wrong speaker, ASR partial correction, idle timeout and user manual mute. Measure p50/p95/p99 with published sample counts, hardware and config; **targets, not guaranteed:** end-of-speech to first audible audio p50 under 1 s for no-tool warm turn, confirmed barge-in to playback stop p95 under 300 ms, no false financial consent in protected tests. Correctness outranks latency. If device cannot meet target, record measured failure; do not silently change requirement or claim native duplex.

## 6. Future telephony adapter

SIP phone is a separate X milestone: LiveKit SIP/other qualified gateway, simulated local SIP softphone/trunk first, narrowband G.711 8-kHz sample rates and jitter/packet-loss tested separately; out-of-band verified identity; caller ID is not authentication; don't ask spoken OTP, card number or password; caller disclosure and recording consent; warm human transfer cannot claim completion until destination acceptance. Public carrier integration requires later security/cost/compliance approval and is not initial release.
