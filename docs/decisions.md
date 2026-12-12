# OCRP decisions and resolved ambiguities

Format: `ADR-NNN`. Every material ambiguity found while reading the v4.1 construction package is recorded here with the
resolution applied, per `SPEC.md` Sec.0 (conflict rule) and Sec.9 (change control). Ordinary implementation details are not
listed.

Status vocabulary follows `SPEC.md` Sec.0: `SPECIFIED | IMPLEMENTED | TESTED | QUALIFIED | BLOCKED | DEFERRED`.

---

## ADR-001 - Repository location

- **Decision:** the isolated repository is `C:\voice_system_1\ocrp`. The extracted package (`C:\voice_system_1\OCRP_v4.1`)
  and the untouched archive (`C:\voice_system_1\reference\OCRP_v4.1_construction_package.zip`, SHA-256
  `3F4AC2A3D256D6C1B457DB42D1B20B73410100291DB50B0E6E7F6F11698229D1`) are preserved for reference.
- **Rationale:** `harness/BUILD.md` Sec.5 requires an isolated repo; `SPEC.md` Sec.9 forbids touching 3x5OS, the software
  factory, or DeepSeek Harness.

## ADR-002 - Local model identity (discovered, not assumed)

- **Observed:** `llama-server` b13077-9b2d8001a on `http://127.0.0.1:8080`, alias/model id `qwen4`, GGUF
  `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf`, `n_params` 56,376,690,560, file size 36,228,357,632 B,
  ftype `Q4_K - Medium`, `n_ctx` 262144, `n_ctx_train` 1048576, vision+video, no audio, `--tools all --jinja`,
  reasoning effort levels `low|high|xhigh`, tool calls returned as OpenAI `tool_calls` (**probed**, see `artifacts/probe.json`).
- **Decision:** the model is treated strictly as `LLMAdapter` endpoint config. **No identifier is hardcoded**; the
  adapter discovers via `GET /v1/models` and validates with a real tool-calling probe. Reasoning effort is pinned to
  `low` for interactive turns to bound latency; this is a runtime setting, not a contract change.
- **Note:** the alias `qwen4` is what the local server advertises; OCRP never asserts a specific upstream checkpoint
  family beyond what `/v1/models` and `/props` report.

## ADR-003 - Conflict: `SEC-004` step-up versus "no spoken OTP"

- **Text:** `contracts/security.md` SEC-004 requires action-specific step-up before monetary outflow. `contracts/voice.md`
  Sec.6 forbids asking for spoken OTP/card/password on telephony, and SEC-003 forbids knowledge-based fallbacks.
- **Resolution:** step-up is performed as a **non-voice, phishing-resistant channel** (a real HTTP API call carrying a
  short-lived, single-use step-up grant bound to the session and account). Voice can *request* step-up but can never
  *supply* the proof. Browser voice sessions therefore fall back to an on-screen confirmation for step-up
  (SEC-004 "high-impact browser actions prefer authenticated on-screen confirmation"). This matches SEC-003's
  prohibition and does not weaken SEC-004.

## ADR-004 - Ambiguity: consent spoken during overlap versus "partial/overlapped speech does not grant consent"

- **Text:** INV-03 and SEC-004 state partial/overlapped spoken consent is invalid. `contracts/voice.md` Sec.3.2 lists
  `CONFIRMATION` as a classifiable overlap.
- **Resolution:** consent is never derived from a voice transcript at all. For **all** channels, the transactional
  consent proof is a structured `POST /v1/consent` carrying `intent_revision` + `payload_hash` + nonce, issued by the
  authenticated client only when the customer acts on an unambiguous, complete control. A transcript can only cause
  the *assistant* to prompt for that step. This makes E-14/E-26/E-29 structurally impossible to fail via voice, and
  satisfies CXP-007 ("financial consent must be accessible via text or display even when using voice").
  This is stricter than requiring spoken consent, so it cannot weaken a safety requirement.

## ADR-005 - Ambiguity: entitlement scope for exchanges (TRX-002)

- **Text:** TRX-002 forbids double benefit from one purchased unit across refund/replacement/exchange/credit, "except
  explicitly permitted policy combinations".
- **Resolution:** documented policy `RET-90D-v1`: an **exchange or replacement consumes the unit's refundable monetary
  capacity** (`refundable_capacity_minor` drops by the value granted for merchandise plus the refundable residual),
  because the customer ends up holding replacement merchandise of equal-or-greater value plus the return. A subsequent
  refund of the same unit is therefore capped at the **residual** difference (implemented as `price_difference_minor`).
  The evaluator encodes this independently from the declarative policy, not from gateway code.

## ADR-006 - Ambiguity: `$89.95` anchor and tax/shipping allocation

- **Text:** `contracts/retail.md` Sec.4 fixes `ORD-88421 / OL-88421-01` "purchase paid `8995` cents".
- **Resolution:** `8995` is the **captured paid value of the entitlement unit** (captured money attributable to that
  line after discount, including its proportionally allocated tax), and is the refund cap. `unit_price_minor` is
  carried separately for display and price-difference arithmetic. The two are distinct fields so E-07 (historical
  price invariance) and E-10 (partial lines) remain checkable.

## ADR-007 - Ambiguity: fixture "byte-stable canonical records" across SQLite

- **Text:** `contracts/retail.md` Sec.1 requires identical seed/profile/clock/schema to generate "byte-stable canonical
  records" and a manifest SHA-256 of a "canonical export".
- **Resolution:** SQLite file bytes are not stable (page layout, freelists, rowids are implementation details). OCRP
  therefore defines a **canonical export**: for every table, rows ordered by primary key, serialized as
  `{"table","columns","rows"}` with sorted columns and JSON-normalised values, joined newline-delimited, hashed with
  SHA-256. Reproducibility is asserted on (a) this canonical hash and (b) `PRAGMA integrity_check` and
  `PRAGMA foreign_key_check` results, not on raw file hashes. IDs are deterministic and contain no randomness beyond
  the seeded PRNG.

## ADR-008 - Ambiguity: which database owns "authoritative" economic state

- **Text:** SPEC Sec.4 requires "a separate evaluator + economic oracle" and "separate SQLite files/processes"; SPEC Sec.5
  states "separate SQLite files/processes for OCRP and mock payment/warehouse/carrier".
- **Resolution:** four independent SQLite databases:
  1. `ocrp.sqlite` - application, cases, operations, entitlements, ledger, audit.
  2. `processor.sqlite` - payment capture/refund **raw effects** (`execute`/`query_by_operation_key`).
  3. `warehouse.sqlite` - inventory ledger, holds, exchanges, shipping.
  4. `carrier.sqlite` - tracking events and claims.
  Independent **business mirrors** (orders/payments/history) live in `ocrp.sqlite` because they represent Ledbetter's
  own system of record; external processors are separate. The evaluator reads all four and **no OCRP Python module**.

## ADR-009 - Ambiguity: `--reset` safety

- **Text:** `contracts/retail.md` Sec.1 - "`--reset` requires explicit dev-only confirmation and cannot affect an
  unrelated DB."
- **Resolution:** `--reset` requires `--i-am-developer` plus `OCRP_DEV_RESET_OK=1` in the environment, or interactive
  confirmation on a TTY. Reset refuses (exit 3) if the target path is outside the configured `data/` root, or if the
  existing DB's `meta` table has `profile` different from the requested one and no explicit `--force-profile-change`.

## ADR-010 - Status of the packet's `harness/BUILD.md` T0 "temporary deterministic stubs"

- **Text:** BUILD Sec.4 permits T0 interface scaffolding stubs but "never use stubbed speech or mock model replies to
  qualify later runtime tests".
- **Resolution:** stubs exist only behind explicit `OCRP_STUB_*` switches with names that report `UNSUPPORTED` in
  `/v1/health`. The protected tests refuse to run voice/aural assertions when stubs are active (the test asserts the
  adapter reports `SCAFFOLD`, and treats that as `SKIPPED`, never `PASS`).

## ADR-011 - Independent evaluator independence boundary

- **Decision:** `evaluator/ocrp_evaluator` is a **separate top-level package** with its own policy constants file
  (`policy_oracle.py`). It imports only `sqlite3`, `json`, `decimal`, `pathlib`, `dataclasses` from the standard library.
  A guard test (`tests/protected/test_evaluator_independence.py`) statically parses every evaluator source file and
  fails if it imports `ocrp.*`.
- **Rationale:** INV-12 / ACC-ORACLE.

## ADR-012 - Concurrency primitive

- **Decision:** SQLite in WAL mode with `synchronous=FULL` for the OCRP DB, `BEGIN IMMEDIATE` for every mutating
  critical section, `busy_timeout=5000`, and a `PRAGMA foreign_keys=ON` on every connection (applied by the connection
  factory, not remembered by callers). Wide concurrency tests use real separate OS processes.
- **Rationale:** TRX-003/TRX-004/SPEC Sec.5. No distributed transaction assumption.

## ADR-013 - Reported `TotalVisibleMemorySize` versus 128 GB

- **Observed:** `Win32_OperatingSystem.TotalVisibleMemorySize` = 33,184,580 KB (~31.6 GiB) and the GPU adapter reports
  4,293,918,720 B (UMA carve-out limit, not physical).
- **Meaning:** the OS reports a *visible* physical limit. `probe_env.py` records this verbatim rather than asserting
  128 GB. Where the package requires "128 GB unified memory as reference", the probe **reports the measured value** and
  any qualification statement is bounded to the measured hardware.

## ADR-014 - Normative docs re-synced from v4.1 to v4.2 (2026-12-11)

- **Action:** the repo's normative docs (`contracts/` incl. new `integrations.md`,
  `acceptance/SCENARIOS.md`, `harness/BUILD.md`, `SPEC.md`, `README.md`,
  `requirements.csv`) were replaced with the contents of
  `OCRP_v4.2_construction_package.zip` (stage tree verified byte-identical to the
  zip before copying). `docs/requirements.csv` was regenerated via
  `scripts/sync_requirements.py`: now 80 rows, INT-001..013 present, all
  `SPECIFIED` with gate T7 and test ids `APP-HANDOFF-001..008`.
- **Archive:** the previous v4.1-era docs (ASCII-cleaned working copies,
  including the previous session's rewritten project `README.md`) are preserved
  verbatim under `reference/v4.1/` for comparison. `reference/` is excluded from
  the ASCII guard and cleaner, by design.
- **ASCII normalization:** the v4.2 package files ship with UTF-8 typographic
  characters (em dashes etc., 24 replacements across 9 files). They were run
  through `scripts/ascii_clean.py` per repo policy; every other byte is
  identical to the package (verified by diff: only the normalized lines differ).
- **Known package slip, recorded not fixed:** the v4.2 package's own `SPEC.md`
  header still reads "Authoritative Engineering Specification v4.1" even though
  the file adds the integrations contract and handoff rules. The repo copy is
  kept byte-faithful to the package; do not "fix" the header locally without an
  updated package, or the repo and the authoritative bundle diverge.
- **README:** the package `README.md` (construction-contract README) replaces the
  previous session's project README at the repo root; the project README is
  archived at `reference/v4.1/README.md` and can be restored as
  `docs/project_readme.md` if a reviewer-facing readme is wanted again.

## ADR-015 - Integration handoff implementation decisions (2026-12-11)

Recorded while implementing `contracts/integrations.md` (INT-001..013).
These are interpretation/deviation decisions, not silent ones.

1. **State machine omits `REQUESTED` (INT-011 deviation).** The contract lists
   `REQUESTED | VALIDATED | REDEEMED | ATTACHED | EXPIRED | REVOKED | FAILED`.
   The implementation issues handoffs directly as `VALIDATED`: a payload that
   passes signature, schema, tenant, idempotency and content validation IS
   requested-and-validated in one server-side step; there is no asynchronous
   acceptance stage to represent. Adding a no-op `REQUESTED` state would be
   ceremony. The other six states match the contract exactly.
2. **Partner secret stored in plaintext (`integration_clients.secret`).**
   HMAC verification requires the server to recompute the MAC, which needs the
   plaintext shared secret; a hash-only store cannot verify. The local SQLite
   file is the trust anchor (same model as an API-key store). Documented as a
   demo limitation in `docs/integrations_example.md`; production would use a
   KMS/HSM-backed secret store. `register_client` returns the secret exactly
   once.
3. **Embedding uses popup launch, not iframe (INT-001).** The API serves CSP
   `frame-ancestors 'none'` + `X-Frame-Options: DENY` (SEC posture), so iframe
   embedding is blocked by design. The widget (`web/embed/ocrp_embed.js`)
   renders a `Continue by voice`-style button that opens the handoff launch
   page in a popup; the launch page never auto-starts a microphone (INT-012),
   and all embed JS is external files to satisfy `script-src 'self'`.
4. **Redeem returns an OCRP session credential, not a raw assertion (INT-005).**
   The API boundary verifies session tokens (`verify_session_token`), so the
   restricted L1 handoff session is issued a session token with the same shape
   as `/v1/auth/login`. Money remains impossible on it: L1 without step-up,
   and the gateway still requires fresh step-up + payload-bound consent.
5. **Anonymous fallback authenticates, it does not create anonymous sessions.**
   The contract allows "independently authenticates OR establishes a restricted
   anonymous session". The implementation takes the first branch: no IdP
   assertion means `requires_auth: true` and a normal OCRP login, which keeps
   object-level authorization (INT-008) on one code path.
6. **Rate limiting is per integration client** (`integration:{client_id}`),
   which is finer than the contract's per-tenant ask; a per-tenant aggregate
   limiter is recorded as a gap on INT-007, not silently claimed.

## ADR-016: README and pyproject reflect the implemented state (2026-12-11)

Decision (user-approved direction: "close and publish as reference"):

1. `README.md` is rewritten from the construction-package text ("the project
   is not implemented") into an honest implemented-state front door for
   publication. The original package README is archived at
   `reference/v4.2/README_construction_package.md`; the normative v4.2 zip at
   the repo root is untouched.
2. `SPEC.md`, `contracts/`, `acceptance/`, `harness/` and `requirements.csv`
   (root) remain byte-identical to the v4.2 package. Only repo tooling and
   publication docs change.
3. `pyproject.toml`: version 4.1.0 -> 4.2.0; runtime dependencies reduced to
   none (the implementation is pure stdlib; the package template's
   pydantic/httpx and fastapi/uvicorn entries were never imported - verified
   by grep). Extras kept accurate: voice (livekit, faster-whisper), browser
   evidence (playwright), dev (pytest suite).
4. `docs/extension_points.md` added: the publication posture is reference
   architecture with documented seams (gateway ops, external adapters,
   integrations, speech/LLM adapters, outbox, evaluator), and an explicit
   list of deliberate non-features (carrier APIs, outbound webhooks,
   multi-tenant SaaS, customization catalogs).

## ADR-017 - LLM provider posture: any OpenAI-compatible endpoint, local default, cloud opt-in (2026-12-11)

Context: user question - should the system be OpenAI-only, OpenRouter, local
only (Ollama/llama.cpp via IP+port), or both, and should it be configurable?
The adapter was already an OpenAI-compatible client configured by
`OCRP_LLM_BASE_URL` / `OCRP_LLM_MODEL` env vars, so "local only, host-agnostic"
was nearly true; the gaps were (a) no `Authorization` header, so no cloud
endpoint could authenticate, (b) bare error sentences instead of codes,
(c) no retry on transient failures, (d) a configured model id accepted blindly.

Decision:
1. Any OpenAI-compatible endpoint is supported (llama.cpp, Ollama, vLLM,
   LM Studio, OpenAI, OpenRouter). Local is the DEFAULT; cloud is opt-in via
   `OCRP_LLM_API_KEY` (read at CALL time, never logged, never in errors or
   files). Selecting cloud sends conversation text to the provider - recorded
   in the README as a data-flow posture change, not hidden.
2. Provider choice is security-irrelevant BY DESIGN: the model is a proposal
   engine (INV-01/SEC-010), holds no credentials, and the Action Gateway
   remains the sole path to effects. Cloud cannot grant authority.
3. Borrowed from `C:\multimedia\scripts\llm_wrapper.py` (user-directed):
   named error codes (UNREACHABLE/TIMEOUT/HTTP_<code>/MALFORMED_RESPONSE/
   MODEL_NOT_FOUND); ONE retry on 408/429/5xx/timeouts with failed attempts
   recorded on the turn (a retried call must not look identical to a clean
   one); credential read at call time so a mid-run env export works; an
   explicitly configured model REFUSED when the endpoint does not serve it.
4. Deliberately NOT borrowed: the subprocess/file CLI interface (OCRP imports
   in-process; a process boundary adds latency for nothing), the JSON config
   file (Windows-specific paths; violates the no-Windows-assumptions rule;
   env vars already are the config), Windows registry credential lookup,
   streaming (a voice-bridge concern, out of scope), and cost tracking
   (local-first; `usage` is already captured per turn).
5. `LLMError` stays backward compatible (`LLMError("msg")` still works) so
   protected tests are untouched.

Evidence: `tests/unit/test_llm_adapter.py` (12 tests against a fake
OpenAI-compatible server: codes, bounded retry + recording, fast-fail on
401, call-time key, key never in errors, MODEL_NOT_FOUND, discovery),
`tests/integration/test_llm_degrade.py` (2 tests: dead endpoint at startup
fails construction with the named UNREACHABLE code, and the portal still
starts, reports llm UNSUPPORTED, and serves the public catalog - this guards
the behavior shift that model verification introduced) and
`tests/protected/test_agent_live.py` (8 tests, real local qwen4, unchanged).
No paid API used; the cloud path is code-complete but was NOT exercised
against a real cloud provider (no key supplied) - stated honestly.

## Open questions carried forward

None presently block T0-T3. `SEC-015` (ZKP) is `DEFERRED` per package (`X` priority, T10).
