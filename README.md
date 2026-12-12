# OCRP v4.2 - Open Customer Resolution Platform

Local-first, safety-gated customer resolution: an AI agent and voice/chat
channels propose; a deterministic Action Gateway is the ONLY path to a
business effect. Synthetic data only - no real payments, identities, or
carrier networks.

**This repository is a reference architecture, published with its evidence.**
It is not a product catalog. Start here:

- `docs/release_evidence.md` - what was executed, what passed, and the
  honest closure statement (what is and is NOT verified). Read before
  claiming anything about this system.
- `SECURITY.md` - scope and safety boundaries (reference architecture,
  synthetic data only, not for production use).
- `CHANGELOG.md` - what shipped in this release and what remains unverified.
- `docs/extension_points.md` - the seams for real-world attachment (gateway
  operations, external-system adapters, integrations, speech/LLM backends,
  outbox) and the deliberate non-features.
- `docs/porting_guide.md` + `docs/adapting_the_gateway.md` - how to swap in
  your own back-ends, and the deep cut on adapting the Action Gateway to your
  own domain (decision points, invariants to preserve, what not to touch).
- `HANDOFF.md` - current verified state, defects found, next steps.
- `SPEC.md` + `contracts/` + `acceptance/SCENARIOS.md` - the normative v4.2
  construction package (unchanged; conflicts are resolved via ADRs in
  `docs/decisions.md`, never silently).

## What is implemented and verified

- Deterministic Action Gateway: entitlement ledger (integer minor units),
  idempotency, outbox, UNKNOWN-keeps-liability, crash-cut fault injection.
- Identity before account access; step-up + explicit payload-bound consent
  before money; prompt-injection-safe handling of imported content.
- Retail domain for the fictional "Ledbetter Outfitters": customers,
  catalog, orders, payments, shipping, returns, refunds, exchanges - with
  an independent evaluator oracle that never imports app code.
- HTTP portal + web chat over the live local LLM (discovered, not
  hardcoded); speech adapters (Whisper STT, Piper TTS) and a LiveKit
  voice bridge at adapter level.
- External-chatbot integration contract INT-001..013: partner-signed handoff
  API, one-time launch proofs, mock-IdP identity, untrusted context imported
  as REPORTED claims only. Protected suite APP-HANDOFF-001..008, plus a
  real-browser (Edge/Playwright) handoff run recorded in
  `artifacts/browser_evidence/`.

Verified status per requirement: `docs/requirements.csv` (regenerate with
`py -3.12 scripts/sync_requirements.py`). Evidence discipline:
`.SKIPPED` is never a pass; QUALIFIED requires executed commands recorded
in `docs/release_evidence.md`.

## Installing and running

Windows or Linux (no WSL, no platform-specific tooling). Python 3.11+;
the runtime itself is pure standard library.

```
# create an isolated environment (Windows PowerShell/cmd shown; on Linux
# the venv activate/pip paths are .venv/bin/...)
py -3.12 -m venv .venv            # Windows launcher; on Linux: python3 -m venv .venv
.venv\Scripts\pip install .       # Linux: .venv/bin/pip install .

# fixtures + server + tests (same on both OSes)
.venv\Scripts\python -m ocrp seed --database data/ocrp.sqlite --reset
.venv\Scripts\python -m ocrp serve
.venv\Scripts\python -m pytest tests -q     # Linux: .venv/bin/python
```

Optional extras, installed from the same pyproject:

- `pip install ".[voice]"` - livekit, faster-whisper (CPU), and Piper
  (pip-provided `piper` executable, all platforms). Point the adapter at a
  voice with `OCRP_PIPER_VOICE=/path/to/voice.onnx`, or a custom binary with
  `OCRP_PIPER_EXE`; without speech capabilities the system degrades to text
  and says so (never pretends speech happened).
- `pip install ".[browser-evidence]"` - Playwright, for the recorded
  browser-handoff evidence run (`scripts/browser_handoff_evidence.py`;
  tries Edge, then Chrome, then bundled Chromium).
- `pip install ".[dev]"` - the test suite.

### Third-party components you may need

The runtime itself needs nothing but Python (pure standard library - no
database server, no Node, no Docker, no WSL). Optional capabilities need:

- **Python 3.12** (required). Windows: the python.org installer provides the
  `py` launcher; `py -3.12` is the runner used throughout this repo. Linux:
  your distro's python3.12 (or any 3.11+) package.
- **A local LLM server** (required for the agent; any OpenAI-compatible
  one). Run a server exposing `/v1/chat/completions` on an address and port
  - llama.cpp (`llama-server`), Ollama (`ollama serve`), vLLM, or LM Studio
  all work - then point `OCRP_LLM_BASE_URL` at it (default
  `http://127.0.0.1:8080`). The system probes it at startup and degrades to
  text-only when absent; it never pretends. Cloud endpoints are opt-in via
  `OCRP_LLM_API_KEY` (see below).
- **Piper voice models** (optional, speech output only). The `voice` extra
  installs the `piper` executable, but voices are separate `.onnx` downloads
  (the public Piper voice collection on Hugging Face hosts many English
  voices). Point `OCRP_PIPER_VOICE` at one `.onnx` file, or
  `OCRP_PIPER_VOICES_DIR` at a directory. faster-whisper fetches its STT
  model on first use (network needed once).
- **A browser** (optional, evidence runs only). Windows 11 ships Edge, which
  the browser-evidence script tries first; Chrome and bundled Chromium are
  fallbacks.

OS handling is confined to discovery: `src/ocrp/adapters/speech.py` probes
env overrides, then PATH, then per-OS typical locations; `scripts/
reinstall_smoke.py` picks the correct venv layout per OS. Nothing else
assumes an OS. Windows 11 is the executed-and-verified platform (T9); Linux
support is code-complete and awaits a real-host verification run.

Licenses for every third-party piece: `THIRD_PARTY_NOTICES.md`.

Speech/LLM capabilities are probed at runtime, never assumed:
`python -m ocrp` subcommands `serve`, `seed`, `fixtures`, `migrate`, `eval`.

### Choosing an LLM provider (ADR-017)

Any OpenAI-compatible endpoint works; the system never assumes how the model
is hosted - it needs an address and a port:

- `OCRP_LLM_BASE_URL` - endpoint (default `http://127.0.0.1:8080`, e.g. a
  llama.cpp server, Ollama, vLLM, or LM Studio on any host).
- `OCRP_LLM_MODEL` - optional explicit model id; auto-discovered when unset.
  A configured model the endpoint does not serve is REFUSED at startup (a
  typo silently accepted is a wrong model billed to you).
- `OCRP_LLM_API_KEY` - optional bearer key, for an opted-in cloud endpoint
  (OpenAI, OpenRouter, ...). Read at call time, never logged, never written
  to files, never included in error messages. Local is the default; selecting
  a cloud provider sends conversation text to that provider - a data-flow
  change, stated here rather than discovered later.

The model is a proposal engine only, whichever provider serves it: it holds no
business credentials and cannot write (the Action Gateway remains the sole
path to any effect). If the endpoint is unreachable the portal reports
UNSUPPORTED and the agent degrades to text/human handoff - it never invents
results. Transient failures (429/408/5xx/timeouts) are retried once, with the
failed attempts recorded so a retried call never looks identical to a clean
one.

## Layout

`src/ocrp/` implementation (core, security, domains, adapters, interaction,
api, integrations) - `evaluator/` independent oracle - `tests/` (protected
acceptance suite under `tests/protected/`; never weaken) - `contracts/`,
`acceptance/`, `SPEC.md`, `harness/` normative package - `docs/` evidence,
ADRs, requirements - `scripts/` demo, probe, benchmark, evidence runners.

## License

Apache-2.0 (see `LICENSE`).