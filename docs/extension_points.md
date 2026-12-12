# Extension points (post-v4.2)

This repo is published as a REFERENCE ARCHITECTURE for a local-first,
safety-gated customer resolution platform. It is deliberately not a product
catalog. This document maps the seams where real-world systems can be
attached, and records what was deliberately NOT built. Read it before
adding features; the safety model is the product. For the how-to (swap
points, invariants, effort tiers), see `docs/porting_guide.md`. For the
gateway module specifically - the hardest edit - see
`docs/adapting_the_gateway.md`.

## The seams

### 1. Action Gateway operations (the only path to business effect)
`src/ocrp/core/gateway.py` + `ledger.py`. A new business effect (issue an RMA
number, render a printable QR return label, schedule a pickup, send a
notification) is a new gateway operation with: an idempotency key, a ledger
entry in integer minor units where money is involved, an audit row, and
fault-injection coverage (crash cuts CL-1..CL-5 in
`tests/fault_injection/`). Models and transcripts may propose an operation;
only the gateway executes it, and only after structured consent (step-up for
money).

### 2. External system adapters
`src/ocrp/adapters/external_sims.py` models the processor / warehouse /
carrier boundaries as SEPARATE databases, which is the contract's
external-system boundary. Attaching a real system means a new adapter behind
that boundary plus the existing ambiguity semantics: an ambiguous external
call resolves to OUTCOME_UNKNOWN and KEEPS the liability; a TTL never
releases it. Do not add a direct write path around the gateway for any
reason.

### 3. Inbound integrations (partner -> OCRP)
`contracts/integrations.md` + `src/ocrp/integrations/handoffs.py`: partner
client registration, HMAC request signing, nonce replay protection,
single-use launch proofs, idempotent handoff submission, untrusted-context
import as REPORTED claims. A new partner is a client row and a signing key;
no code change. The protected suite APP-HANDOFF-001..008 is the contract
test; extend it, never weaken it.

### 4. Speech adapters
`src/ocrp/adapters/speech.py`: WhisperSTT / PiperTTS are discovered and
probed, not assumed. A real STT/TTS backend implements the same capability
probe + synthesize/transcribe interface; the voice bridge
(`src/ocrp/interaction/voice_bridge.py`) is transport-agnostic (LiveKit
websocket on loopback). Voice NEVER supplies credentials or step-up proofs;
consent is always a structured API call.

### 5. LLM adapters
`src/ocrp/adapters/llm_local.py` discovers the installed local model. Any
backend that satisfies the proposal-only interface can replace it. The LLM
never writes business state under any configuration.

### 6. Outbound side effects (the outbox)
The outbox pattern is implemented and tested (OUTBOX-001): durable rows,
retry, reconciliation. The natural seam for OUTBOUND webhooks to partner or
ERP systems is: write an outbox row at effect time, deliver it signed with
per-recipient keys, idempotent on the receiver, dead-letter after bounded
retries. This is DOCUMENTED, NOT IMPLEMENTED - it would need a new contract
section (payload schema, key management, retry/backoff policy, threat model)
before code.

### 7. Independent evaluator
`evaluator/ocrp_evaluator/` reads raw SQLite state and NEVER imports
`ocrp.*`. New economic/safety invariants belong here first, then in protected
tests, then in implementation.

### 8. Web / API surface
Plain-stdlib HTTP server (`src/ocrp/api/app.py`), JSON, loopback bind. The
embed widget (`web/embed/`) is popup-launch only (CSP: frame-ancestors
'none'); no microphone is started from any embedded page.

## Deliberately NOT built

- Real carrier integration (UPS/FedEx label purchase, tracking webhooks):
  the retailer is fictional (Ledbetter Outfitters) and synthetic data only.
  A label-issuing gateway operation that mints a synthetic RMA ref and
  renders a QR of it is a cheap seam if a demo needs one; real carrier APIs
  are out of scope by design.
- Outbound webhooks / approval-code request flows: see seam 6; needs a
  contract section first.
- Multi-tenant SaaS hosting, real payments, real PII: out by design. The
  demo uses synthetic identities and integer minor units throughout.
- Telephony / SIP-PSTN attachments: out of scope by design. The voice
  contract (`contracts/voice.md`) treats SIP/PSTN and native-model duplex as
  separate X qualifications. The LiveKit bridge
  (`src/ocrp/interaction/voice_bridge.py`) is the transport seam a telephony
  attachment (SIP gateway, Twilio-style media stream) would sit behind; no
  telephony code exists and none is claimed.
- A catalog of retailer-specific customizations (ERPs, ticketing, CRMs):
  unbounded. Publishing the seams is the answer; each customer builds
  adapters behind them.

## Rules every extension must follow

1. Effects only through the gateway; money requires fresh step-up plus
   explicit on-screen payload-bound consent.
2. Imported partner content is DATA (REPORTED claims with provenance); it
   never authorizes, verifies, or executes anything.
3. Idempotency keys and audit rows on every mutation; UNKNOWN keeps
   liability.
4. Fault-injection coverage (crash cuts) for anything that touches an
   external boundary.
5. Status discipline: SPECIFIED until a test executes it; TESTED only with a
   passing protected/integration test; QUALIFIED only with the executed
   commands recorded in `docs/release_evidence.md`. `.SKIPPED` is never a
   pass. Protected tests may be added but never weakened or deleted.
6. ASCII-only files; `py -3.12` runner; conflicts with normative package
   text are recorded as ADRs in `docs/decisions.md`, never silently edited.