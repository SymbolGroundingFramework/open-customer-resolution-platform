# Third-party notices

Supports threat model row 15 (dependency compromise). The honest summary:

## Runtime: zero third-party dependencies

The OCRP runtime is pure Python standard library (http.server, sqlite3, hmac,
json, subprocess). There is nothing to pin, nothing to poison, and no paid API
in the DEFAULT request path (local model server; a cloud LLM endpoint is
operator opt-in via `OCRP_LLM_API_KEY` per ADR-017). This is the strongest
form of row 15 for the default configuration.

## Optional extras (installed only if explicitly requested)

| Extra | Packages | Notes |
|---|---|---|
| `voice` | livekit, faster-whisper, piper-tts | Local speech only; all run on-device, no cloud calls. A vendored LiveKit copy lives under `vendor/livekit/` (see `vendor/livekit/LICENSE`). |
| `browser-evidence` | playwright | Used only by the recorded browser-handoff evidence run. |
| `dev` | pytest, pytest-asyncio, pytest-timeout | Test tooling only; never imported by `ocrp.*`. |

Each upstream package carries its own license; check the installed
distribution metadata (`pip show <name>`) for the exact version and license at
install time. This repo does not bundle any of them except the vendored
LiveKit copy noted above. The dev box keeps a vendored Windows LiveKit server
under `vendor/livekit/` (an executable plus its install zip, not referenced by
any code); the portable release intentionally excludes it - install LiveKit
through the `voice` extra or the official LiveKit releases.

## Project license

This repository is Apache-2.0 (see `LICENSE`).