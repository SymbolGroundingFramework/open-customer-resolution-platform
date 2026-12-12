# Porting and integration guide

How a company would adapt OCRP to its own servers, systems and back-ends.
Companion to `docs/extension_points.md` (the "what"); this is the "how", with
an honest effort assessment. Verified against the code on 2026-12-11.

## 1. Overall assessment

The engine is domain-agnostic AT THE IMPORT LEVEL: no core module
(`core/gateway.py`, `core/ledger.py`, `core/policy.py`, `core/cases.py`,
`security/*`, `integrations/*`, the evaluator) imports `ocrp.domains.retail`.
The only bridges are `cli.py` (demo bootstrap: seed/verify) and the domain
package itself. A company can run the whole trust machinery - gateway,
entitlement ledger, consent/step-up, audit chain, handoffs, independent
oracle - untouched.

What is NOT pluggable today is the action catalog: `core/gateway.py` carries
retail-sematic branches (REFUND/STORE_CREDIT/EXCHANGE/REPLACEMENT), a
proposal-schema registry, and backend routing (`_backend_for`). Adding your
own operation types (WITHDRAWAL, PLAN_CHANGE, ...) means editing the gateway
module, not registering into a plug-in point. That is the single biggest
friction point; everything else is a contained swap. **The how-to for that
edit - the seven decision points, the invariants to preserve, the
"what not to touch" list, and the trap that the protected suite does not
guard your extension - is `docs/adapting_the_gateway.md`.**

## 2. What is domain-agnostic vs domain-specific

| Layer | Module(s) | Domain-specific? |
|---|---|---|
| Action gateway, ledger, cases, obligations | `src/ocrp/core/` | No (action types are retail-sematic, structure is generic) |
| Policy engine | `src/ocrp/core/policy.py` | Constants are retail (RET-90D-v1, 90-day window); the shape (versioned policy document -> decision) is generic |
| Consent, step-up, identity | `src/ocrp/security/` | No (identity is a synthetic mock - swap point) |
| Audit chain, threat assessment | `src/ocrp/core/`, `src/ocrp/security/threat.py` | No |
| Integration handoffs (external chatbots) | `src/ocrp/integrations/` | No |
| Independent evaluator oracle | `evaluator/ocrp_evaluator/` | Scenario semantics are retail; harness is generic |
| Fixtures / data | `src/ocrp/domains/retail/` | YES - the only domain package |
| External systems (processor/warehouse/carrier sims) | `src/ocrp/adapters/` sims | Simulated DBs; the `query_by_operation_key` contract is the swap seam |
| Web portal, agent loop, voice bridge | `src/ocrp/api/`, `src/ocrp/interaction/` | No |

## 3. The five swap points

1. DATA LAYER (`domains/retail/`). Replace `generator.py` + `store.py` with
   your schema and fixture generator. Contract to honour: STRICT tables,
   integer minor units for money (floats rejected), foreign keys,
   `BEGIN IMMEDIATE` for mutating sections, deterministic seeds so fixtures
   reproduce byte-for-byte.
2. ACTION CATALOG (`core/gateway.py`). Add your operation types to
   `PROPOSAL_SCHEMA`, `_normalise`, the money-movement branches, and
   `_backend_for`. Keep the existing invariants of each branch: payload-hash
   binding, idempotency keys, reserve-before-effect, OUTCOME_UNKNOWN keeps
   liability (a TTL never releases it).
3. POLICY (`core/policy.py`). Define your own versioned policy document and
   eligibility function (the shape: inputs -> PolicyDecision with version).
   Bump `POLICY_VERSION`; never edit a shipped version in place.
4. IDENTITY (`src/ocrp/security/identity.py`). The synthetic IdP is not
   production auth (stated residual risk). Plug your real IdP here; the rest
   of the system only consumes the principal + assurance level.
5. EXTERNAL SYSTEMS (adapters sims). Replace the simulated processor /
   warehouse / carrier DBs with real adapters. The contract the gateway
   relies on: effects are verifiable BY OPERATION KEY (`query_by_operation_key`)
   - reconciliation looks up by key, never trusts a callback body.

## 4. Invariants that must never break (the safety contract travels with you)

- The Action Gateway is the ONLY path to a business effect; models propose.
- Money is integer minor units; floats are rejected at the schema.
- Money effects need fresh step-up (L3) + explicit, on-screen, payload-bound
  consent; consent is single-use.
- Idempotency keys make retries safe; a retried call is never silently a new
  effect.
- `OUTCOME_UNKNOWN` keeps liability until reconciled against the external
  system by operation key.
- The audit log is append-only hash-chained; the evaluator oracle never
  imports `ocrp.*`.
- Protected tests (`tests/protected/`) may be added to, never weakened.

## 5. Worked example (sketch - NOT built, deliberately)

A telecom porting its support bot: new operation types WITHDRAWAL and
PLAN_CHANGE in the catalog; policy version TEL-ADJ-v1 with its own window and
proration rules; accounts/lines/billing-adjustments replacing the retail
tables; the same gateway, consent, ledger, handoff and oracle code unchanged.
The E-scenario evidence would need telecom-specific journeys written the same
way `acceptance/SCENARIOS.md` does for retail. This sketch exists to show the
seams are real; building it without a concrete customer is speculative work
and is out of scope (see the "boil the ocean" verdict in
`docs/threat_model.md`).

## 6. Verifying a port

The harness ships with the code:

```
python -m ocrp seed --reset        # your fixtures
python -m pytest tests -q          # full suite; protected tests are the contract
python -m ocrp eval ...            # independent oracle checks outcomes, not logs
```

A port is done when the protected suite passes against the new domain data and
the oracle verifies outcomes from the databases - not when the prose says so.

## 7. Effort tiers (honest)

- EASY (hours): branding, fixture data, policy constants, LLM provider
  (see ADR-017), portal text.
- MODERATE (days): action catalog additions in the gateway, real IdP
  integration, real external-system adapters behind the operation-key
  contract.
- LARGE (weeks+): production authentication, multi-tenant isolation beyond
  the existing tenant scoping, regulatory-grade audit storage, real carrier /
  payment APIs.

These tiers are deliberately coarse: a company with a concrete backend gets a
concrete estimate only after reading sections 2-3 against its own stack.