# Changelog

## 4.2.0 (2026-12-11)

Reference-architecture release, published with its evidence.

### Added since the v4.1 era

- External-chatbot integration contract: `contracts/integrations.md`,
  INT-001..013 (partner-signed handoff API, one-time launch proofs, mock-IdP
  identity, untrusted context imported as REPORTED claims only) with the
  protected suite APP-HANDOFF-001..008. A real-browser (Edge/Playwright)
  handoff run is recorded in `artifacts/browser_evidence/`.
- LLM provider posture (ADR-017): any OpenAI-compatible endpoint, local by
  default, cloud opt-in via `OCRP_LLM_API_KEY` (read at call time, never
  logged); named failure codes, bounded retry with recorded attempts, model
  verification at startup.
- Porting guide (`docs/porting_guide.md`): five swap points for adapting to
  your own back-ends, the invariants that must never break, effort tiers.
- Extension-points map (`docs/extension_points.md`), including what was
  deliberately NOT built (telephony/SIP, outbound webhooks, multi-tenant
  hosting).
- Portability: pure-stdlib runtime, Windows + Linux, no WSL, cross-platform
  speech/LLM discovery (env overrides, then PATH, then per-OS locations).

### Status

- Full suite: 183 tests passing (2026-12-11, Windows 11, Python 3.12.9).
  Executed commands and the honest closure statement:
  `docs/release_evidence.md`.
- NOT verified: real-device microphone voice run, Linux-host reinstall
  smoke, cloud LLM providers (no key exercised), 7 E-scenarios. All are
  listed in the closure statement; do not claim beyond it.

Full working history: `HANDOFF.md`. Resolved ambiguities: `docs/decisions.md`
(ADRs).