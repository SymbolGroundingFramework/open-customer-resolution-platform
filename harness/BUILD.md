# OCRP v4.1 - DeepSeek Harness Construction Contract

**Authority:** `../SPEC.md` and referenced normative contracts. **Goal:** Working, independently verified software, not just generated files. **Default repository:** new isolated folder. **Prohibited:** modifying DeepSeek Harness itself, the owner's software factory, or 3x5OS. **Execution:** Windows 11 first, Linux secondary, macOS separately qualified. No real money, real customers or live PSTN.

## 1. Construction method

1. Read `SPEC.md`, this file, the current tranche's contracts, and relevant protected acceptance scenarios. Avoid loading every old specification into each prompt.
2. Produce a dependency/capability table and `probe.json` before choosing runtime variants. Existing installed Qwen4 endpoint is preferred; model ID, context and tool behavior **discovered**, not guessed. Backend port/user-provided configuration bounded to loopback.
3. Implement minimum general mechanism that satisfies tranche. Do not implement retail-specific hacks in core gateway, voice or policy adapters.
4. Run offline unit/property tests and all tranche-protected integration tests. Use separate process and DB for external payment effects. Record exact commands, exit codes, test reports, fixture seed, DB diff and error logs.
5. Mark `SPECIFIED -> IMPLEMENTED -> TESTED -> QUALIFIED` only with evidence. `BLOCKED` needs concrete cause, reproduction command, and safe current state. `SKIPPED`/`NOT_RUN` never mean pass. Test failures block advancing the affected gate; unrelated analysis can continue.
6. Keep `docs/requirements.csv` synced with root `requirements.csv`, adding implementation location, last test result and evidence path. Requirement ID and protected test definitions are never edited to hide a defect. Write decisions and unresolved conflicts to `docs/decisions.md`.
7. Before writing a "release verified" statement, run the independent evaluator (different implementation of economic rules) and security tests with threat detector offline, plus a clean-room Windows install.

## 2. Prerequisites and test independence

The authoritative scenario specs already exist in `acceptance/SCENARIOS.md`; preserve them. Generate executable tests from these declarations **before** implementing corresponding business logic, then freeze expected outcome predicates and keep independent reviewer/owner approval for any future change. Code-agent authored unit tests are encouraged, but are not substitutes for external oracle tests. Separate runtime credentials and databases for application, payment/warehouse/carrier simulations and evaluator. Avoid property tests comparing two functions that share the same implementation.

## 3. Ordered construction tranches

| Tranche | Deliverables | Dependencies | Qualification gate |
|---|---|---|---|
| **T0** Environment and repo | Native Windows clean checkout, Python environment/lockfile, `probe_env.py`, SQLite migration, logging, CLI, reproducible `start_demo.py` | none | Real `probe.json`; backend starts on loopback, migration and seed smoke command pass; no paid API |
| **T1** Synthetic retail | Normalized retail SQLite, seeded fixtures, independent processor/warehouse/carrier DB and mock APIs, deterministic fault hooks | T0 | Fixture integrity/repeatability; historical money and inventory tests; cross-DB effects observable |
| **T2** Identity and trust | Mock account login with token validation, expiry/revocation, scopes, step-up, ownership/delegation, consent, audit and threat-policy primitives | T1 | SEC negative tests (E-20-28, E-45-46); correct denial without model; authentication qualified *for synthetic demo only* |
| **T3** Governed economic core | Entitlement ledger, case/issue/obligations, gateway, outbox, leases, reconciliation, resource controls, independent economic evaluator | T1-T2 | FIVE-REFUND; unknown outcome, mixed benefit, crash faults, actor races, zero P0; real cross-process tests |
| **T4** Local text AI | Discover Qwen4, typed proposal interface, controlled tool catalog, chat UI, case integration | T3 | Model makes real proposals; no business API credentials; backend outcomes verified, injection test even detector off |
| **T5** LiveKit browser voice | Browser WebRTC + self-hosted LiveKit, local streaming STT/TTS, mic/speaker overlap, capture and playback metadata, partial/final ASR | T4 | Actual Windows browser microphone+speaker session; overlap timing trace; models/config/hardware recorded |
| **T6** Intent-interruption safety | Canonical events, playback-aware state, consent invalidation, audio stop, backchannels, event ordering, reconciling when already sent | T3+T5 | RET-BARGE-001/002 with **real audio** plus core deterministic crash/event replay tests; no fabricated voice evidence |
| **T7** Usable customer resolution | Customer portal continuity, **generic secure existing-chatbot handoff API + embed widget + independent partner demo**, basic status, human desk, obligation scheduler, authenticated HTML summary, text fallback, UX/accessibility | T4-T6 | Multi-issue, human handoff and restart tests; **APP-HANDOFF-001..008** with independent source chatbot; no false status or cross-account summary access |
| **T8** Adversarial campaign | Stateful attack runner, paired legitimate journeys, fairness tests, economic scoreboard, incident/runbooks | T3-T7 | ADAPTIVE-ATTACK-001, >=40 protected cases, no P0 in executed suite, honest residual/untested report |
| **T9** Open-source package and Linux | Windows reinstall, reproducible setup, docs, license manifest, Ubuntu Linux run, security evidence, benchmark report | T8 | Declared platforms verified independently; failed platform listed `BLOCKED` |
| **T10** Optional adapters | Pipecat, Google ADK, SIP simulator, native duplex model, ZKP, telecom pack, PostgreSQL | T9, each independently scoped | Each specific feature needs contract and conformance evidence; optional failure does not invalidate reference release |

**Ordering note:** Identity is T2 **before** money gateway T3; previous expert v4.0 placed this too late. Telephony remains T10 because the owner prioritized authenticated browser voice; synthetic SIP is a useful but optional qualification campaign. `CORE_VERIFIED` after T3 plus required attack tests; `TEXT_AGENT_VERIFIED` after T4; `WEB_VOICE_VERIFIED` after T6; `WEB_CUSTOMER_VERIFIED` after T8; `PORTABLE_RELEASE` after T9 only for OSes actually verified.

## 4. Required executable commands (interface contract, implementation supplies code)

```
python scripts/probe_env.py --output artifacts/probe.json
python -m ocrp migrate --database data/ocrp.sqlite
python -m ocrp seed --profile smoke --seed 117 --as-of 2026-12-11T12:00:00Z --reset
python -m ocrp fixtures verify
python -m pytest tests/unit tests/integration
python -m pytest tests/protected --maxfail=1
python scripts/run_benchmarks.py --suite five-refund --seed 117
python scripts/run_benchmarks.py --suite adaptive-attacker --seed 117
python scripts/start_demo.py --channel text --domain retail
python scripts/start_demo.py --channel web-voice --domain retail
```

If a command changes, update the public CLI contract/README and record the reason; never invent a result for a command not run. T0 may provide temporary deterministic stubs for **interface scaffolding** but never use stubbed speech or mock model replies to qualify later runtime tests. Avoid changing interface spec to match accidental code.

## 5. Essential files and repo layout

```
ocrp/
  SPEC.md  requirements.csv  README.md  SECURITY.md  LICENSE  THIRD_PARTY_NOTICES.md
  pyproject.toml  lockfile  .env.example
  contracts/{security,transactions,retail,voice,customer_experience,integrations}.md
  acceptance/SCENARIOS.md
  harness/BUILD.md
  docs/{decisions,requirements,feature_register,threat_model,release_evidence}.md/csv
  migrations/  data/  src/ocrp/{api,core,adapters,domains,interaction,persistence,security,telemetry}/
  evaluator/  web/  scripts/{probe_env,start_demo,run_benchmarks}.py
  tests/{unit,integration,property,conformance,protected,real_audio,fault_injection}/
  artifacts/{runs,fixtures,security_evidence}/
```

OpenAPI 3.1 service contracts, versioned adapter protocols, SQL migrations and exact generated Python code are **implementation deliverables**, not assumed preexisting components. Security isolation requires separate simulator credentials and no public network bind by default. Configuration should be discoverable and documented, never secretly tied to the owner's local Windows paths.

## 6. Acceptance evidence template

```
tranche:
status: SPECIFIED | IMPLEMENTED | TESTED | QUALIFIED | BLOCKED
requirements: [IDs]
commands: [exact command + exit status]
platform: OS/build, CPU/GPU/backend, driver, Python, dependencies
models: IDs, hashes, quantizations, context, runtime, license
fixtures: seed, as_of, schema revision, manifest hash
protected_results: scenario -> PASS | FAIL | SKIPPED | NOT_RUN
independent_oracle: name, version, database/event evidence
voice_evidence: browser/device, capture/playback traces, latency p50/p95/p99, or NOT_RUN
security_evidence: no effects/DB diffs/denials and audit correlation IDs
known_defects: severity, reproduction, owner
claims: exact bounded qualification statement
```

Stop affected gate on any P0. Recovery and cleanup must not erase evidence of a possible effect. P1 forbids milestone claim; P2 may be accepted with documented owner decision. Do not solve installation failures by claiming Windows support through WSL2 alone.

## 7. Launch directive for DeepSeek Harness

> Build OCRP from this package, treating `SPEC.md` and its five contracts plus protected `acceptance/SCENARIOS.md` as normative. Use the tranche plan in `harness/BUILD.md`. Work in a new isolated project directory. Keep all existing projects and DeepSeek Harness unchanged. Focus first on native Windows 11, SQLite, Ledbetter Outfitters, a separate independent payment/warehouse simulation, identity/consent, durable operation gateway, and the simultaneous five-refund campaign. Then integrate locally installed Qwen4, LiveKit browser voice with genuine overlapping audio, safe interruptions, durable cases and an adaptive red-team campaign. Test against actual persisted backend state. No real money, customers or telephone traffic. Produce a complete evidence report after each tranche. Never claim features, platforms, compatibility or security are qualified without executed tests. When blocked, record exact cause, keep M0 safeguards fail-closed, and continue only with unaffected work.
