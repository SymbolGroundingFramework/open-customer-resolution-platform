# HANDOFF - OCRP v4.2 construction

> Written 2026-12-11 by the previous session. Read this first; it is the fastest
> orientation into the state of the repo, what a fresh session must do next, and
> how the spec bundle changed. The reader is assumed to be an OCRP construction
> agent continuing this project.

## 1. What this project is

OCRP = **Open Customer Resolution Platform**: a local-first, open-source
demonstration of "speech to authorized effect" for a fictional retailer,
**Ledbetter Outfitters**. An authenticated customer talks or types; refunds /
exchanges / credits happen only through a deterministic server-side **Action
Gateway**; an **independent oracle** (never importing application code) verifies
every business outcome against raw external ledgers.

**The whole point is trust, not demos.** The model proposes, the gateway decides,
the oracle proves. A successful model response is never proof that money moved.

## 2. Where everything is (repo root: `C:\voice_system_1\ocrp`)

| Path | Purpose |
|---|---|
| `src/ocrp/core/gateway.py` | The Action Gateway (the ONLY writer of business state) |
| `src/ocrp/core/ledger.py` | Per-unit economic entitlement ledger |
| `src/ocrp/core/policy.py` | Deterministic versioned return/exchange policy |
| `src/ocrp/interaction/voice.py` | Duplex / interruption / intent-revision controller |
| `src/ocrp/interaction/agent.py` | Proposal-only LLM agent + typed tool catalog |
| `src/ocrp/api/app.py` | HTTP portal + loopback-only server + voice bridge wiring |
| `evaluator/ocrp_evaluator/` | Independent economic oracle (never imports `ocrp.*`) |
| `tests/` | unit / integration / conformance / fault_injection / protected |
| `docs/release_evidence.md` | The honest, evidence-only status record |
| `docs/requirements.csv` | Machine requirement register (synced via `scripts/sync_requirements.py`) |
| `docs/threat_model.md` | SEC-009 threat table |
| `docs/decisions.md` | ADR-001..016 design decisions & ambiguities |
| `docs/extension_points.md` | Publication posture: seams for real-world attachment + deliberate non-features |
| `scripts/{probe_env,start_demo,run_benchmarks,sync_requirements,ascii_clean,reinstall_smoke}.py` | CLI tooling |

Normative spec sources: the authoritative package is `OCRP_v4.2` (see section 4).
The engineering evidence lives in `docs/release_evidence.md`; do not trust prose
in README over the executed evidence.

## 3. Verified state at handoff (from `tests/` green + benchmarks run)

Full suite at session-3 handoff: **168 passed** (2026-12-11, `py -3.12 -m
pytest tests -q`, 270 s), including the new 11 protected integration tests.

- **T0** environment + SROOT migrations + `probe_env.py` : QUALIFIED (real probe
  on this Windows host, AMD Ryzen AI Max+ 395 / Radeon 8060S, torch ROCm,
  faster-whisper, Piper voice).
- **T1** deterministic Ledbetter fixtures + separate processor/warehouse/carrier
  DBs + fault-injection sims : QUALIFIED. `smoke` seed 117 reproduces byte-for-byte
  (canonical hash, 3 independent builds equal).
- **T2** identity/consent/step-up/ownership/delegation/audit/threat : QUALIFIED.
  Session tokens are single-use-free bearer tokens; SINGLE-USE assertions used for
  step-up. Money consent requires fresh step-up (L3).
- **T3** economic core + FIVE-REFUND-001 : TESTED. 100 randomized concurrent
  schedules, all clean; independent oracle green; reached `CORE_VERIFIED`-grade
  invariants. `tests/protected/test_five_refund.py` + `run_benchmarks.py
  --suite five-refund`.
- **T4** real local Qwen4 proposal-only agent + HTTP portal : QUALIFIED (text).
  Live model at `127.0.0.1:8080`, tool calls verified. Tools are READ/PROPOSE only;
  no effect verb.
- **T5/T6** speech adapters (Piper TTS + faster-whisper STT) + LiveKit server
  (loopback) + WebSocket voice bridge + interruption controller : IMPLEMENTED +
  TESTED (real speech round-trip verified; `web/voice.js` for browser duplex is
  written). **Real Windows browser mic/speaker overlap run NOT yet executed**; the
  client exists but needs to be driven in a real browser to claim
  `WEB_VOICE_VERIFIED`. `_smoke_voice.py` proves the server path with real audio.
- **T7** durable cases/obligations scheduler/user+assistant HTML summary : IMPLEMENTED
  + TESTED (9+12 protected tests). Summary marks UNKNOWN as unknown, never "done".
- **T8** adversarial campaign (ADAPTIVE-ATTACK-001 core) + a 20-schedule benchmark :
  all schedules clean, **zero unauthorized gain**. `scripts/adversary.py` +
  `tests/protected/test_adversarial_campaign.py`.
- **Integrations tranche (v4.2 INT-001..013, gate T7)** : IMPLEMENTED + TESTED at
  API level (2026-12-11). Partner-signed handoff API (`src/ocrp/integrations/
  handoffs.py`, migration 0005), atomic single-use launch proofs, mock-IdP
  identity (nonproduction), untrusted-context import as REPORTED claims with
  provenance, tenant/object scoping, forbidden-content scanning, idempotency,
  revoked-client + stolen-launcher protection. Deliberately SEPARATE demo
  chatbot (`scripts/demo_existing_chatbot.py`, INT-003), popup-launch embed
  widget (`web/embed/`, no iframe per CSP, no mic auto-start), OpenAPI 3.1
  (`docs/integrations_openapi.yaml`), worked example (`docs/integrations_example.md`).
  Protected tests APP-HANDOFF-001..008 in `tests/protected/test_integrations_handoff.py`
  (11 tests, all green). Evidence + 6 real defects found/fixed recorded in
  `docs/release_evidence.md`; interpretation decisions in **ADR-015**.
  Real-browser handoff (Edge/Playwright) executed and verified in SQLite:
  `EXTERNAL_CHATBOT_TEXT_VERIFIED` recorded. Full-voice
  `EXTERNAL_CHATBOT_VERIFIED` and `WEB_VOICE_VERIFIED` remain open pending a
  real-device audio run.
- **Portability tranche (2026-12-11, user direction: Windows or Linux, no
  WSL, no Windows-only tooling, macOS dropped)** : DONE. Runtime was already
  pure stdlib; the only Windows-hardcoded discovery was Piper paths in
  `src/ocrp/adapters/speech.py` - replaced with cross-platform discovery
  (`OCRP_PIPER_EXE` / `OCRP_PIPER_VOICE` / `OCRP_PIPER_VOICES_DIR` env
  overrides, then PATH, then OS-typical locations; Windows defaults kept as
  fallback candidates only). `probe_env.py` now uses the same discovery.
  `pyproject.toml`: version 4.2.0, runtime deps zero, `voice` extra
  re-includes `piper-tts` (pip-provided `piper` binary on every platform).
  README rewritten as an OS-neutral install guide (ADR-016; original package
  README archived at `reference/v4.2/README_construction_package.md`).
  `scripts/reinstall_smoke.py`: one-command throwaway-venv clean-install +
  full-suite check that runs on Windows or Linux alike. Browser evidence
  script tries Edge, then Chrome, then bundled Chromium (`OCRP_BROWSER_CHANNEL`
  overrides).
- **T9 packaging status**: Windows reinstall smoke executed (fresh venv +
  clean `pip install .[dev]` + full suite - see `docs/release_evidence.md`).
  Linux: portability work done but NOT verified on a real Linux host; WSL is
  deliberately NOT used (this box's WSL is broken at the service level and
  the user rejected WSL-based assumptions). Run `scripts/reinstall_smoke.py`
  on any Linux host with Python 3.11+ to qualify it. macOS: dropped per user
  decision 2026-12-11.
- **LLM provider tranche (2026-12-11, ADR-017)**: DONE. Any
  OpenAI-compatible endpoint works (local default; cloud opt-in via
  `OCRP_LLM_API_KEY`, read at call time, never logged/never in errors).
  Lessons borrowed from `C:\multimedia\scripts\llm_wrapper.py`: named error
  codes, one retry on transient failures with failed attempts recorded on the
  turn, configured model REFUSED when the endpoint does not serve it
  (MODEL_NOT_FOUND). 12 new unit tests (`tests/unit/test_llm_adapter.py`)
  against a fake server; 8 protected live tests green against the real local
  qwen4. The cloud path is code-complete but NOT exercised against a real
  cloud provider (no key supplied) - stated honestly in ADR-017.
- **Porting guide added (2026-12-11)**: `docs/porting_guide.md` - the five
  swap points for a company adapting OCRP to its own back-ends, the invariants
  that must never break, and honest effort tiers. Prose only; cross-referenced
  from `docs/extension_points.md`. No second vertical built (deliberate -
  speculative work without a concrete customer).
- **Documentation audit + version sync (2026-12-11)**: found and fixed three
  real defects: (1) `__version__` and the `--version` banner still said
  4.1.0 while pyproject said 4.2.0 - now `ocrp 4.2.0`, proven by running it
  from both the smoke venv and `PYTHONPATH=src`; (2) `SCHEMA_VERSION` labels
  said 0004 while `migrations/0005_integrations.sql` exists - synced to 0005
  (the migrator discovers files by name, so this is a label, not a gate);
  (3) `docs/integrations_example.md` referenced a nonexistent
  `python -m ocrp.api.app` entry point - replaced with the real env-var +
  `ocrp serve` commands. Also: `THIRD_PARTY_NOTICES.md` paid-API wording
  updated for the ADR-017 cloud opt-in; README gained a "Third-party
  components you may need" section (Python, LLM server, Piper voices,
  browser); `docs/extension_points.md` gained a telephony/SIP "Deliberately
  NOT built" entry (LiveKit bridge is the seam; none claimed). Mechanical
  completeness check: every contract file + SPEC + SCENARIOS + BUILD has
  register rows (80 rows total). Full suite 183 passed, exit 0.
- **Publish staging set up (2026-12-11)**: snapshot at `C:\sgf_github\ocrp`
  - local-only git repo (no remote configured; NOT synced to any GitHub
    account), single commit `8620908`, 254 tracked files. Excluded from the
    snapshot: generated `data/*.sqlite` (regenerable via `ocrp seed`),
    `__pycache__`/`.pytest_cache`, `src/ocrp.egg-info/` (build artifacts -
    initially committed by mistake, stripped and gitignored), and `vendor/`
    (80 MB Windows-only LiveKit dev binaries; no code references them; now
    documented in `THIRD_PARTY_NOTICES.md`). `.gitignore` added to both
    source and snapshot. Stale `docs/sync_requirements.py` path in
    `AGENTS.md` corrected to `scripts/`. Root `requirements.csv` verified as
    the normative skeleton INPUT to `scripts/sync_requirements.py` (9-column
    base; `docs/` copy is the 10-column enriched output) - not a stale
    duplicate; both kept. Full suite executed INSIDE the snapshot copy:
    183 passed, exit 0 (conftest injects `<repo>/src` into sys.path, so the
    snapshot is self-contained without an install).
  - Completeness pass (same day): added `CHANGELOG.md` and `SECURITY.md`
    (scope/safety boundaries: reference architecture, synthetic data only,
    not for production) and linked both from the README start-here list;
    amended commit `f66ddcc`, 256 tracked files. Proved the fresh-clone
    install path: `ocrp seed` on an empty temp dir using ONLY the snapshot's
    code exits 0 and creates `data/ocrp.sqlite` (db.connect makes parent
    dirs; the `--reset` confirmation is a deliberate interactive safety gate
    with `--i-am-developer` as the script bypass).
  - Gateway adaptation guide (same day): `docs/adapting_the_gateway.md` -
    the seven domain decision points in `core/gateway.py` (PROPOSAL_SCHEMA,
    _normalise, _evaluate_policy, _backend_for, the money-reserve branch,
    _apply_business_effect, _hold_inventory) with line citations all
    verified against source; the invariants to preserve at each; an explicit
    "what NOT to touch" list (reconcile/_stable_absent/authoritative_absence,
    dispatch, _guard_ambiguous, payload-hash+consent checks); and the trap
    section: the protected suite exercises RETAIL action types only, so a
    badly implemented new action type passes unnoticed - write the protected
    test before the implementation. Linked from README, porting_guide and
    extension_points. Decision recorded: NOT refactoring gateway.py into a
    plugin registry - the domain branches are interleaved with the safety
    protocol (payload binding, policy re-check, unknown-liability), and an
    indirection would hurt auditability more than it helps reuse.
  - LICENSE defect found and fixed (same day): the source LICENSE was a
    truncated Apache 2.0 STUB (1,284 bytes, sections 1-3 only, literal "..."
    placeholder, claiming to grant a full copy it did not contain).
    GitHub would not have detected the license. Replaced with the complete
    canonical Apache 2.0 text (11,357 bytes, all 9 sections) and synced.

Known honesty gaps to track:
- `WEB_VOICE_VERIFIED` NOT yet claimed (no real-browser audio run).
- `EXTERNAL_CHATBOT_VERIFIED` (full voice) NOT claimed. The bounded
  `EXTERNAL_CHATBOT_TEXT_VERIFIED` IS recorded: APP-HANDOFF-001..008 green +
  independent demo client + real-browser (Edge/Playwright) handoff executed
  and verified in SQLite. Reproduce with
  `py -3.12 scripts/browser_handoff_evidence.py`; artifacts under
  `artifacts/browser_evidence/` (screenshots, browser-captured API
  responses, verification.json). Headless Edge has no mic; voice remains
  unclaimed (contract Sec.4).
- INT sub-gaps recorded in `scripts/sync_requirements.py` TRACE comments and
  `docs/release_evidence.md`: INT-007 no per-tenant aggregate limiter or
  key-rotation endpoint; INT-011 omits REQUESTED state (ADR-015); INT-012
  minimal widget. (INT-006 labelling verified complete: provenance/issuer +
  source_ref + freshness/created_at on every imported claim.)
- Defect found this tranche (pre-existing): `_issue_download_grant` used
  `timedelta` without importing it - every summary download would 500. Fixed;
  recorded in `docs/release_evidence.md`.
- Defect found in the 2026-12-11 bounded attack-surface review
  (`docs/threat_model.md` Sec. "Residual attack-surface review"): static-file
  containment used string `startswith`, so a sibling directory sharing the
  web-root name prefix could be served. Reproduced by execution, fixed to
  `Path.is_relative_to`, regression test
  `test_static_sibling_prefix_not_served` (red pre-fix, green post-fix).
  `THIRD_PARTY_NOTICES.md` created (threat-model row 15 cited a file that did
  not exist; runtime has zero deps per ADR-016).

## 4. **CRITICAL: the spec bundle changed from v4.1 to v4.2**

The user said v4.2  replaces v4.1. There are two packages on disk:

- `C:\voice_system_1\OCRP_v4.1_construction_package.zip` (used so far)
- `C:\voice_system_1\OCRP_v4.2_construction_package.zip` (**authoritative now**)

I extracted v4.2 to a staging dir only for diffing: `C:\voice_system_1\OCRP_v4.2_stage\OCRP_v4.2\`.
**Do not build new work against the v4.1 tree.**

**DONE 2026-12-11 (session 2): the sync is complete.** The repo's `contracts/`
(incl. new `integrations.md`), `acceptance/SCENARIOS.md`, `harness/BUILD.md`,
`SPEC.md`, `README.md` and root `requirements.csv` are now the v4.2 package
contents (stage tree verified byte-identical to `OCRP_v4.2_construction_package.zip`
before copying; then ASCII-normalized via `scripts/ascii_clean.py`, 24
replacements, every other byte identical). The previous v4.1-era docs are
archived verbatim under `reference/v4.1/` (exempt from the ASCII guard by
design). `docs/requirements.csv` regenerated via `scripts/sync_requirements.py`:
80 rows, INT-001..013 present, all `SPECIFIED`, gate T7, tests
`APP-HANDOFF-001..008`. See **ADR-014** in `docs/decisions.md`, incl. one known
package slip: the v4.2 package's own `SPEC.md` header still says "v4.1" - kept
byte-faithful, do not fix locally. The previous session's rewritten project
README is archived at `reference/v4.1/README.md`.

### What v4.2 actually changes (diff is small but material)

1. **NEW contract** `contracts/integrations.md` + `SPEC.md` section on
   **Existing-chatbot integration and secure handoff**.
   - New requirement IDs **INT-001..INT-013** in `requirements.csv` (gate T7,
     tests `APP-HANDOFF-001..008`).
   - `EXTERNAL_CHATBOT_VERIFIED` is now a mandatory subgate of
     `WEB_CUSTOMER_VERIFIED`, and T7 is not complete without the generic
     integration gate:
     - `POST /v1/integrations/handoffs` (authenticated partner server),
     - `POST /v1/integrations/handoffs/{id}/redeem` (browser, one-use proof),
     - `GET /v1/integrations/handoffs/{id}/status` (partner, minimal),
     - a minimal embed widget + framework-neutral server-to-server handoff API,
     - an **independent existing-chatbot demo** (not OCRP's own chat) must launch
       OCRP and prove preservation of the authorized case.
     M0: idempotent `client_handoff_id`, atomic single-use redeem, untrusted
     imported transcript (never VERIFIED), object-scope auth, redaction of
     secrets/PII, revoked client / stolen launcher protections.
   - Protected scenarios are **Appendix F** in `acceptance/SCENARIOS.md`
     (APP-HANDOFF-001..008). Look plural: 8 scenarios.
2. **SPEC.md**: adds `contracts/integrations.md` to the authority table and one
   **Integration rule** summary. Priority tab now lists "existing-chatbot
   integration" in M1; the sentence "An independent external-chatbot demo is
   mandatory for the usable customer release" is new.
3. **`requirements.csv` grew** by INT-001..INT-013 (+ maybe a couple to re-sync).
   All `test_ids` = `APP-HANDOFF-001..008`; priorities M0/M1 as above.

Everything else (retail, transactions, security, voice, customer_experience,
harness/BUILD, most of SPEC/SCENARIOS) is byte-identical to v4.1; diff CONFIRMED no
changes in the other contracts. So the needed increment is basically just the
handoff/integration contract and its M-number to reach T7/T9+.

## 5. Concrete next steps (fresh session, in order)

1. ~~**Sync normative docs to v4.2**~~ **DONE 2026-12-11** (see section 4 and
   ADR-014). Remaining bookkeeping from this step: none - INT rows are in
   `docs/requirements.csv` as `SPECIFIED`, which is their correct pre-implementation
   status.
2. ~~**Implement `contracts/integrations.md` (INT-001..013)**~~ **DONE
   2026-12-11** (session 3): service `src/ocrp/integrations/handoffs.py` +
   migration `0005_integrations.sql`; routes in `src/ocrp/api/app.py`;
   protected tests APP-HANDOFF-001..008 (11 tests green); demo partner
   registration + separate demo chatbot; embed widget; OpenAPI 3.1 + example
   doc. See `docs/release_evidence.md` + ADR-015.
3. ~~**Browser handoff evidence**~~ **DONE 2026-12-11**: real Edge via
   Playwright executes chat -> handoff -> redeem -> attach; state verified in
   SQLite (`scripts/browser_handoff_evidence.py`, artifacts under
   `artifacts/browser_evidence/`). `EXTERNAL_CHATBOT_TEXT_VERIFIED` recorded;
   full-voice `EXTERNAL_CHATBOT_VERIFIED` and `WEB_VOICE_VERIFIED` still need
   a REAL-DEVICE audio run (headless has no mic; this host has none either).
4. ~~**T7/T8 bookkeeping + gap pass**~~ **DONE 2026-12-11**: register now
   48 traced (INT-001..013, CXP-001/002/003/005/007 added; final counts
   15 QUALIFIED / 24 TESTED / 9 IMPLEMENTED / 32 SPECIFIED). Requirement-by-
   requirement gap pass + honest closure statement recorded at the end of
   `docs/release_evidence.md` (includes the 7 E-scenarios NOT executed and
   the untraced INV/TRX/SEC/VOI/ACC rows - read it before claiming anything).
   REMAINING: T9 - Windows reinstall smoke **DONE 2026-12-11** (fresh venv +
   clean install + 168 passed, exit 0 - see `docs/release_evidence.md` T9);
   Linux leg **BLOCKED** pending a real Linux host (WSL deliberately NOT used:
   broken at service level on this box + user rejected WSL assumptions).
   Qualify Linux by running `python3 scripts/reinstall_smoke.py` on any Linux
   host (Python 3.11+) and recording the output. macOS dropped per user
   decision 2026-12-11.
5. ~~**Portability tranche**~~ **DONE 2026-12-11** (user direction: Windows or
   Linux, no WSL, no Windows-only tooling): Piper discovery env-driven +
   cross-platform (`src/ocrp/adapters/speech.py`, shared with `probe_env.py`);
   zero runtime deps + `piper-tts` in voice extra (`pyproject.toml` 4.2.0);
   OS-neutral README; `scripts/reinstall_smoke.py`; browser evidence script
   falls back Edge -> Chrome -> Chromium. ADR-016.
6. **Publish**: user chose "close + publish as reference architecture"
   (2026-12-11). Repo is publish-ready (README, LICENSE, `docs/
   extension_points.md`, evidence). Remaining: user decides destination
   (GitHub public/private, zip, other) - not done without their say-so.
7. ~~**POST-T9 deliberation**~~ **DONE 2026-12-11**: deliberation executed and
   recorded - bounded attack-surface review (1 real defect found, fixed,
   regression-tested; see `docs/threat_model.md` + `docs/release_evidence.md`),
   LLM provider tranche (ADR-017), `docs/porting_guide.md`. Section 7 below is
   marked EXECUTED. What remains open is user-blocked ONLY: real-device audio
   run (WEB_VOICE_VERIFIED / full-voice EXTERNAL_CHATBOT_VERIFIED), a real
   Linux host for `scripts/reinstall_smoke.py`, and the publish destination
   (item 6; user said "Not yet" 2026-12-11).

## 6. Environment & gotchas

- **Always `py -3.12`, never bare `python`** (Windows stub). Commands that need
  the network must use cmd.exe; the agent sandbox often has no network. Use
  `run_in_background` for long benchmarks, and never busy-poll a background job.
- **SQLite STRICT**: money must be `INTEGER` minor units, never `float`.
- **Project is ASCII-only** (guard test in `tests/integration/test_ascii_only.py`
  + `scripts/ascii_clean.py`): remove any em-dash / section-sign / quote to stop
  mojibake on Windows console and satisfy the guard. Do NOT introduce CJK.
- **Voice bridge runs on wall time** (`VoiceSessionRunner._connect`), so a token
  issued against a pinned fixture clock looks expired; tests that touch a voice
  session must use a live clock.
- **STT/TTS on CPU is slow per utterance** (Piper process spawn + Whisper on CPU).
  2600-4300 ms first byte estimate. The contract p50 targets (< 1 s) are NOT met;
  record measured numbers, don't claim them.
- **FIVE-REFUND** is best run via `scripts/run_benchmarks.py --suite five-refund`
  (100 schedules, each with real separate OS processes and its own SQLite store).
  `--suite adaptive-attacker` is the T8 campaign (also green).
- **Consent requires step-up (L3) for money.** A fixture customer's step-up proof
  is `SUP:<sha256(challenge_id)[:24]>` (see tests). Voice can request step-up but
  never supply it; consent is always a structured API call, never a transcript.
- The gateway runs dispatch inside `execute` (single-call semantics). Crash cut
  points (`CL-1..CL-5`) are tested in `tests/fault_injection/`. Do not "simplify"
  this into a less-safe fast path without re-running the fault suite.

## 7. At / after T9 completion - what to do next (decision for the fresh agent)

> **EXECUTED 2026-12-11 - this section is history, kept for provenance.**
> What actually happened after it was written: the requirement-by-requirement
> gap pass was done (48 traced, closure statement in `docs/release_evidence.md`);
> the documentation option was exercised (`docs/porting_guide.md`,
> `docs/extension_points.md`, README provider section); the bounded
> attack-surface review found and fixed one real defect (static-file
> containment prefix bug, regression-tested); the LLM provider tranche landed
> (ADR-017); T9's Windows leg was executed and the Linux leg is blocked on a
> real host. The refactor/telemetry items below were NOT done and remain
> optional future work - none is required to close the release honestly.

The user asked me to decide how to close the roadmap and reach a genuine
"can we claim this is done?" point. My recommendation, in priority order:

**FIRST: reconcile the code against the CURRENT spec (v4.2), not further build.**
We have clean tests and a broad feature set, but "tests pass" is not "spec is
implemented". Before writing any "complete" message:
- do a **requirement-by-requirement gap pass**: for each `ID` in
  `docs/requirements.csv` (all of v4.2: INV-*, TRX-*, SEC-*, CXP-*, RET-*,
  VOI-*, INT-*, BLD-*, ACC-*, plus every protected scenario E-01..E-48 and
  APP-HANDOFF-001..008), map `SPECIFIED -> IMPLEMENTED -> TESTED -> QUALIFIED`
  with a real test/command and an evidence path. Open `docs/release_evidence.md`
  for the evidence list and mark nothing QUALIFIED that lacks it.
- flag any requirement whose test is missing or whose gate is still SPECIFIED,
  rather than assuming it is done. This catches "did we miss any feature?"

**THEN, if that gap pass is clean and you still have budget**, in this order of
value to the user (they explicitly raised these options):
1. **Documentation** - `README`, `docs/`, per-contract mapping, sample walkthroughs,
   PDFable guidance. Cheap, high value for "does the reviewer get it."
2. **A "make the code 100x better" pass** - refactor only WHERE justified (do not
   creep scope or risk the fraud/concurrency gates):
   - runtime per-instance config instead of scattered env swarm;
   - add telemetry counters / structured metrics;
   - annotate type hints + `# noqa` trimming;
   - unify the handful of ad-hoc raw-SQL helpers into one clean data-access layer
     without changing SQLite/STRICT semantics.
3. **Compare code vs specs for missed features** - that IS the gap pass above,
   just the moment to write up the result as a tracked report (mark in
   `docs/requirements.csv` and `docs/release_evidence.md`).

After whichever of those you do, UPDATE the state file and close T9 with an honest
"what is and is not verified" statement. Set up a fresh goal for the next session
that reads "finish T7/T8/T9 + INT contract + v4.2 sync, then run the
spec-vs-code gap pass and close the release honestly."