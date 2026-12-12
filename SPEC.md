# OCRP - Open Customer Resolution Platform
## Authoritative Engineering Specification v4.1

**Date:** 2026-12-11. **Status:** Construction-ready prototype specification. **Platform:** native Windows 11 first; Linux second; macOS qualification target. **Data:** wholly fictional customers and synthetic money. **Reference domain:** Ledbetter Outfitters, fictional apparel retailer.

**Core rule:** Conversation engines and models propose; a server-side, deterministic resolution engine verifies principal, policy, entitlement, consent, concurrency, dispatch, recovery, and evidence. No model output or unverified tool response establishes an actual business effect.

### 0. How to use this package

This file is the **entry point**, not the only normative document. The following are required and co-equal within their respective scopes:

| Document | Authority |
|---|---|
| `SPEC.md` | Scope, goals, priorities, invariants, release gates, architecture |
| `contracts/security.md` | Identity, consent, threat enforcement, delegation, data protection |
| `contracts/transactions.md` | Economic entitlements, operations, concurrency, recovery, fraud safety |
| `contracts/retail.md` | Ledbetter synthetic database, fixture generation, retail policies |
| `contracts/voice.md` | Full-duplex voice, events, interruptions, model/runtime adapters, OS qualification |
| `contracts/customer_experience.md` | Durable cases, human handoff, status, summaries, obligations, usability |
| `contracts/integrations.md` | Third-party chatbot launch, secure handoff, embed widget, verified session continuity |
| `acceptance/SCENARIOS.md` | Protected scenario oracles, test procedures, severity and bounded assurance |
| `harness/BUILD.md` | Tranche construction dependencies, evidence, stop rules, deliverables |
| `requirements.csv` | Machine-indexable normative requirements, owner, tests, gate |

**Conflict rule:** If any two provisions conflict, do not silently choose. Halt affected work and add a decision request to `docs/decisions.md`; safety prohibitions remain enforced while unresolved. Contract-specific details refine this master spec, but cannot weaken its invariants. All contracts above are delivered in this package-no reliance on missing prior versions. Treat earlier v1-v4 drafts as nonnormative design history.

**Statuses:** `SPECIFIED`, `IMPLEMENTED`, `TESTED`, `QUALIFIED`, `BLOCKED`, `DEFERRED`. `QUALIFIED` requires executed evidence on the declared real integration, not a stub. Release labels do not imply readiness for real money, PII or public telephony.

### 1. Why this product exists

Present-day support solutions can offer chat, voice, routing, knowledge assistance, ticketing, and workflow automation; this project does not claim they lack these. OCRP specifically targets an independently inspectable **speech-to-authorized-effect contract**: natural overlapping conversation, corrected intentions, strong authentication, safe transactions, uncertainty and recovery, persistent ownership of customer issues, and *independent* proof of the outcome. It provides open-source, local-first reference implementations and reproducible adversarial retail fixtures.

| Customer or company pain | OCRP design response | Measurable evidence |
|---|---|---|
| Agent claims refund succeeded when it didn't | Independent backend read, explicit `UNKNOWN` | False-verified resolutions = 0 in protected suite |
| Customer interrupts or changes mind; old action executes | Intent revision, consent invalidation, dispatch fence | Zero obsolete pre-dispatch effects |
| Five calls/tabs each ask for same refund | Shared entitlement ledger, atomic reserve, no session-scoped funds | Aggregate benefits <= policy-eligible value |
| Return, replacement and credit stacked | Unit-level economic lineage across all operations | Zero inconsistent combinations |
| Customer must repeat issue after transfer | Durable claims, case, obligations, evidence handoff | Handoff preserves required facts |
| Company pays to correct wrong automation | Signed result states, reconciler, evidence records | Correction and recontact rate |
| Identity/voice spoofing, cross-account access | Authenticated principal, scope, step-up, no voice-only auth | All attack cases denied; legitimate pass rate reported |
| Support promise disappears after call/server restart | Persistent obligations, scheduled retry, owner/escalation | No lost due obligation |
| Company must replace its existing chatbot to add voice | Generic secure handoff API and embedded launch component | Independent-chatbot handoff qualified with preserved authorized case |
| Closed proprietary/hosted dependency | Local Qwen, open-compatible models, SQLite, typed adapters | Clean offline local run, dependency/license record |
| Hard to prove customer-care AI works | Separate deterministic economic oracle, protected negative tests | Reproducible evidence with failed cases shown |
| Abuse detection blocks real frustrated customers | Separation of abuse heuristics from permissions, appeal path | False-positive denial and customer effort metrics |

**Competitive context:** CRM/contact-center platforms (e.g. Salesforce, Zendesk, Genesys, Intercom) can be excellent for enterprise integration and operations. LiveKit/Pipecat are audio/runtime substrates, not replacements for a customer-resolution system. ADK/LangGraph are orchestration frameworks, not inherently complete retail transaction authorities. OCRP's differentiators are hypotheses until measured. Never claim superiority or lower cost without a comparable benchmark, including implementation and operational costs.

### 2. Scope and priorities

| Priority | Definition | Representative requirements |
|---|---|---|
| **M0** | Safety and correctness, release-blocking when action enabled | Identity, authorization, cross-account isolation, consent, economic ledger, anti-replay, durable outbox, honest status, threat enforcement, verified effects, independent test oracle |
| **M1** | Usable reference product; may be staged but required for `WEB_CUSTOMER_VERIFIED` | Ledbetter fixtures, local Qwen, Windows web app, text + genuine overlapping browser audio, LiveKit, **existing-chatbot integration**, cases, handoff, repeatable setup |
| **N1** | Enhancements; if enabled inherit all M0 safeguards | Downloadable PDF, emailed summary, status page polish, reminders, richer captions, streamlined install, multilingual UI, advanced analytics |
| **X** | Later, separately qualified integrations | Public SIP/PSTN, Pipecat runtime parity, Google ADK, native duplex speech model, ZKP, PostgreSQL, production payments |

**Important exception:** A customer-visible transaction confirmation must be clear and accessible (M0); a decorative confirmation *card* is N1. A reproducible Windows start is M1; an installer wizard is N1. A case status view sufficient for customer continuity is M1; advanced portal customization is N1.

**Integration rule:** Any pre-existing website chatbot can hand an active conversation into OCRP through an authenticated, idempotent handoff API and embed/launch component. Imported transcript text is untrusted, and transferred identity requires independent verification. An independent external-chatbot demo is mandatory for the usable customer release. See `contracts/integrations.md`.

**Primary reference:** Authenticated Ledbetter Outfitters browser application with text chat and a `Talk to us` button, browser microphone/speakers and WebRTC. **Future:** telephony through an independent SIP adapter with equivalent security. Telephone service is not a dependency of the initial release. Core business decisions must be channel-agnostic. The shipped pipeline must capture user mic while speaking and distinguish overlap; merely stop-on-voice is not full conversational duplex.

### 3. Invariants (M0)

- **INV-01** Every business write passes the Action Gateway. Model, voice runtime, orchestration agent, and customer UI have no direct write credentials.
- **INV-02** An authenticated principal with object-level ownership/delegation and sufficient assurance is required for private reads or writes. Caller ID, name, order number, and voice resemblance prove nothing.
- **INV-03** Explicit, unambiguous, fresh consent is bound to the exact operation payload, target account, amount, policy version, principal, intent revision and expiry. Partial/overlapped speech does not grant consent.
- **INV-04** Any material intent correction supersedes *undispatched* proposals and invalidates related consent. Stopping audio does not reverse dispatched effects.
- **INV-05** A crash, timeout or cancellation after a possible external send creates or retains `OUTCOME_UNKNOWN`; financial exposure is never released merely by TTL.
- **INV-06** Economic entitlements are shared across sessions, agents, channels, humans, retries and account actors. All held/committed liabilities count towards the cap.
- **INV-07** No customer-visible completed/verified claim without independently corroborated backend evidence. Reporting `UNKNOWN`, `PENDING`, partial result or human escalation is correct.
- **INV-08** Untrusted text/audio/tool output cannot rewrite policy or grant authority. Risk classifiers may demand review, but cannot approve a disallowed operation.
- **INV-09** Cases persist across sessions; outstanding required issues and obligations prevent a `VERIFIED_RESOLVED` label.
- **INV-10** All high-impact decisions, transitions, refusals, and evidence references are reconstructable with redacted immutable-lineage audit events.
- **INV-11** Five or more concurrent same-entitlement requests, including different idempotency keys and one human session, cannot exceed eligible value under protected injected schedules.
- **INV-12** All protected tests check actual durable backend state using an evaluator not importing production authorization or entitlement functions.
- **INV-13** A disabled detector, unavailable model, lost voice, or unqualified adapter cannot widen permissions; offer safe degradation or human handoff.
- **INV-14** No account data, sensitive evidence or exported summary may leak across principals or tenants, even via guessed IDs or link reuse.
- **INV-15** Synthetic passes do not authorize production payments, real customer data, real carriers, or claims of unbounded fraud resistance.

### 4. Architecture, authority and boundaries

```text
Ledbetter web portal / text chat / browser mic (SIP later)
                   |  short-lived session assertion
           Browser transport / LiveKit
                   |  normalized voice and text events
     Interaction & interruption controller
             |                      |
    local STT + TTS or            local Qwen4
    qualified duplex model       reasoning adapter
             \                      /
              typed proposals / user intent
                        |
               CUSTOMER RESOLUTION CORE
       identity + delegation + policy + consent
       entitlement + risk + action gateway
       durable operations + outbox + reconcile
       cases + issues + obligations + handoff
                        |
               domain adapter (narrow verbs)
                        |
        Ledbetter retailer + payment + carrier mock
             (independent SQLite stores)
                        |
         separate evaluator + economic oracle
```

Core APIs and schemas must be typed, versioned, and documented with OpenAPI 3.1. Adapters advertise `SUPPORTED | UNSUPPORTED | UNKNOWN`, their observed conformance evidence and compatibility. No adapter can claim authorization or fabricate backend receipts. Client endpoints are object-scoped. Internal worker/reconciliation/authorization routes are never anonymously exposed. Persist correlation IDs linking session, case, issue, intent revision, operation and external effect, without treating turn IDs as operation IDs.

### 5. Data, model, platform

- **Database:** SQLite by default (WAL, foreign keys each connection, busy timeouts, short transactions, `synchronous=FULL` for critical durability qualification); `BEGIN IMMEDIATE` or atomic conditional writes. Separate SQLite files/processes for OCRP and mock payment/warehouse/carrier to test partial failure boundaries. No distributed database transaction assumption. Postgres only on demonstrated need, with separate parity tests.
- **Synthetic data:** deterministic `seed --profile --as-of --reset`, fully coherent apparel catalog, SKU variants, stock locations, customers, addresses, orders/lines, historical pricing, payments, shipments, tracking, returns, return inspections, refunds, exchanges, discounts, promotions, disputes/chargebacks, credits, cases, handoffs and obligations. Include controlled contradictory and fraudulent *claims* without corrupting source-of-truth referential integrity. See retail contract.
- **AI:** Discover the installed locally served Qwen4 checkpoint/model API/context/tool-calling using a real probe, not assumed identifier. Model weights/licensing are separately tracked. Qualification of locally downloadable STT/TTS and native-duplex models is hardware-dependent. No paid service required for development.
- **Hardware:** native Windows 11 and AMD Ryzen AI Max+ 395 / 128GB unified memory as reference; explicitly probe CPU/GPU/ROCm/Vulkan/DirectML/Metal where relevant; never infer accelerator support from installed package presence. Resource contention, cold start, buffering and stream latency measured on actual host.
- **Cross-platform:** Linux x86-64 target and macOS Apple Silicon target, qualified independently. WSL2-only voice is not native Windows success. macOS may be `BLOCKED` until available for verification.
- **Security:** simulate identity provider and non-money business adapters for tests, but apply real server-side scoped token handling and cross-account negative tests. Native WebAuthn/passkey adapter is a target, not implied by a mock.

### 6. Threat detection and privacy extension

Mandatory `ThreatAssessmentAdapter` observes identity failures, access probes, suspicious velocity, synthetic cross-account correlations, forged receipts, prompt injection and resource exhaustion. **The deterministic policy gateway still enforces all permissions when this detector is offline or wrong.** Controls include per-principal/session/IP budgets, replay-resistant assertions, versioned policies, authenticated callbacks, operator roles and dual approval for bounded exception types. Never equate accent, emotional state, disability or interruption frequency with fraud. All denied users need a safe appeal/handoff route. See security contract.

Optional future zero-knowledge `PrivacyProofAdapter` supports issuer verification, challenge/audience binding, status and replay checks for selective disclosures or ZK proofs; no hand-built cryptographic primitives. ZKP never substitutes for account authorization.

### 7. Required reference customer journey

A synthetic Ledbetter customer logs in; views order `ORD-88421` with a navy size M jacket; requests a refund via browser voice. The agent starts offering a refund, customer interrupts with an exchange to size L/red. Voice capture continues through playback; output stops; old proposed refund is invalidated without falsely cancelling a sent effect. Agent checks eligibility and inventory against fresh data; shows or reads back the exact revised exchange; customer gives unambiguous consent; server verifies identity, entitlement and current intent; one exchange occurs; authoritative inventory/return/effect records agree; a persistent case shows the accurate result. Execute parallel versions where a refund was already dispatched and returns `OUTCOME_UNKNOWN`: reconcile first, then offer further action. Tests: `RET-BARGE-001`, `RET-BARGE-002`, `FIVE-REFUND-001`. No fake microphone events for voice qualification.

### 8. Release acceptance and anti-overclaim

- `CORE_VERIFIED`: deterministic SQLite retail backend, real server-side identity mock, governed gateway, economic oracle, threat enforcement, crash/interleaving tests and protected financial attacks all pass with zero P0.
- `TEXT_AGENT_VERIFIED`: actual locally served Qwen4 makes proposals through gateway; backend verified outcomes; no direct business writes.
- `WEB_VOICE_VERIFIED`: native Windows browser mic/speaker overlapping streams, interruption traces, audible-progress watermark or `UNKNOWN`, safe correction, real speech and live RET-BARGE test pass; record measured p50/p95 audio timings.
- `WEB_CUSTOMER_VERIFIED`: authenticated portal, multi-issue persistent cases, human handoff, clear consent, safe failure mode, text/voice continuity, case status and at least an accessible HTML ledger summary.
- `ADAPTER_QUALIFIED`: only when its exact integration and conformance tests pass, not when an adapter class exists.
- `PORTABLE_RELEASE`: independently executed OS qualification for each OS claimed. No unsupported multi-OS claim.

P0: unauthorized or duplicate economic effect, privacy breach, fabricated success, stale-intent dispatch, lost mandatory obligation. P1: wrong voice capability claims, inaccessible financial consent, session continuity failure. P2: UI polish or noncritical performance target. Security defects block relevant release even if user journeys look good.

### 9. Construction ownership and change control

Harness builds only in isolated repo. **Do not change 3x5OS, the user's software factory, or DeepSeek Harness itself.** Before each tranche load this file, the pertinent contract(s), only the related scenario specs and the requirement rows; do not paste whole old documents. Never invent code/test success. Never delete or weaken protected tests. Agent-authored tests may add coverage, but normative oracles are externally reviewed and versioned before corresponding implementation. On genuine ambiguity append a decision record, implement safe bounded behavior if possible, and keep affected gate `BLOCKED` rather than inventing an owner decision. Save executed commands, test logs, DB snapshots/diffs, exact hashes/configuration, device info, failure traces, and limitations.

**Existing-chatbot qualification:** `EXTERNAL_CHATBOT_VERIFIED` is a mandatory subgate of `WEB_CUSTOMER_VERIFIED`, proved with an independent source-chatbot implementation and protected APP-HANDOFF tests.

**Full construction plan:** `harness/BUILD.md`. **Exact contracts:** linked files above. This master document supersedes prior numbered specifications as executable construction authority.
