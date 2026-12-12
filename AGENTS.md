# AGENTS.md - OCRP research & construction workspace

Project directory: `C:\voice_system_1\ocrp` (the working repo). The user also has a
few sibling files/directories in `C:\voice_system_1\` (spec zips, `reference\`,
`essay.md`, `integrations.md`) - treat those as inputs, not part of the deliverable.

## Start here on a fresh session

1. **Read `HANDOFF.md` first.** It is the single source of truth for current
   verified state, the v4.1 -> v4.2 spec-bundle change, and the ordered next
   steps. Re-read it before assuming what is done.
2. Then read `docs/release_evidence.md` for the executed evidence; read
   `docs/decisions.md` (ADRs) for resolved ambiguities; skim `tests/protected/`
   to know what is owner-guarded.
3. Do not trust prose in `README.md` over what `docs/release_evidence.md` records
   from real commands.

## Normative spec (unambiguous)

The normative v4.2 package lives directly in this repo: `SPEC.md`,
`contracts/`, `acceptance/SCENARIOS.md`, `harness/BUILD.md`,
`requirements.csv`. Those files were re-synced from the v4.2 construction
zip on 2026-12-11 (v4.2 ONLY materially adds `contracts/integrations.md`,
INT-001..013, and APP-HANDOFF-001..008; see ADR-014).

The source zip is NOT shipped in this repository - it contained only
frozen duplicates of the files above, and a second copy of the normative
spec invites silent conflict. Its provenance is recorded in ADR-014 and
`reference/v4.2/README_construction_package.md`. The v4.1-era docs are
archived under `reference/v4.1/` - do not build against them.

If any document conflicts, `SPEC.md` and the live contracts win; add a decision
record, do not silently pick. Protected tests may be added but never weakened or
deleted (`acceptance/SCENARIOS.md`).

## Non-negotiable engineering rules (echoed from the contract)

- **Safety model:** models and the LLM propose; the deterministic Action Gateway is
  the ONLY path to a business effect. Money needs fresh step-up + explicit,
  on-screen, payload-bound consent. The independent evaluator (never importing
  app code) verifies outcomes. `OUTCOME_UNKNOWN` keeps the liability; a TTL never
  releases it.
- **SQLite:** STRICT tables, integer minor units for money (reject floats),
  foreign keys, `BEGIN IMMEDIATE` for mutating sections. Separate
  processor/warehouse/carrier DBs are the external-system boundary.
- **Runner:** use `py -3.12`, never bare `python`. NETWORK-dependent commands must
  use cmd.exe; the DSH sandbox usually has no network. Prefer `run_in_background`
  for long benchmarks and do not poll them - wait for the completion notice.
- **"Qualified" means evidence:** mark `IMPLEMENTED/TESTED/QUALIFIED` only with real
  executed commands and DB/ledger assertions recorded. `.SKIPPED` is never a pass.
  Never weaken a protected test to get green.
- **Files:** this repo is ASCII-only (see `scripts/ascii_clean.py` + the guard
  test). Remove any non-ASCII punctuation you introduce; never add CJK.

## Layout cheat-sheet

- Core: `src/ocrp/core/{gateway,ledger,policy,cases,obligations,summary,operators}.py`
- Security: `src/ocrp/security/{identity,consent,threat}.py`
- Speech/LLM: `src/ocrp/adapters/{speech,llm_local,external_sims}.py`
- Interaction: `src/ocrp/interaction/{agent,voice,voice_bridge}.py`
- API: `src/ocrp/api/app.py`
- Independent oracle: `evaluator/ocrp_evaluator/`
- Tests: `tests/{unit,integration,conformance,fault_injection,protected}/`

## Status codes

`SPECIFIED | IMPLEMENTED | TESTED | QUALIFIED | BLOCKED | DEFERRED`. Use
`scripts/sync_requirements.py` to keep `docs/requirements.csv` current.

## Working style

- Keep the `HANDOFF.md` current at the end of every working session: record new
  verified tranches, any defects found, and update the "next steps" list.
- One task at a time; keep a TODO; close items before starting new ones.
- Verify the delivered artifact (blocks/DBs/ledger), not the logs.