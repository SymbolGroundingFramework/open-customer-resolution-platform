# OCRP v4.1 - Construction Specification Package

Start with `SPEC.md`, then `harness/BUILD.md`. Do not supply old full-length numbered versions to the harness in place of this package.

This package contains a short master spec, complete domain/security/transaction/voice/customer contracts, a protected acceptance catalog and machine-readable requirements. The project is **not implemented**; this is its construction contract. `QUALIFIED` is a runtime evidence status, not a promise.

## Current core decisions

- Ledbetter Outfitters, synthetic classic outdoor apparel, with coherent SQLite customers/catalog/orders/payments/shipping/returns/refunds/exchanges.
- Native Windows 11 first, Linux second, macOS qualification target.
- Browser web chat + LiveKit full-duplex-capable cascade as reference; optional telephony and native speech-to-speech later.
- Installed local Qwen4 is the first LLM, discovered not hardcoded.
- Same deterministic authorization/economic gateway for all agents, humans and channels; independent evaluator.
- Identity before account access; step-up+explicit consent before money; no guessed credentials or voice-only authentication.
- Threat detection mandatory, optional ZKPs; finite adversarial suite, not claim of absolute fraud-proofing.
- No reliance on paid models, real customer data, real payments or real carrier network in prototype.

## Files

- `SPEC.md`: product goals, priorities, principal decisions, architecture and release gates.
- `contracts/transactions.md`: refund concurrency, economic ledger, outbox/recovery, fraud protections.
- `contracts/security.md`: authentication, authorization, prompt injection and threat response.
- `contracts/retail.md`: synthetic normalized relational schema and fixture generation.
- `contracts/voice.md`: local speech and real browser duplex qualification.
- `contracts/customer_experience.md`: durable issues, summaries, handoffs, obligations.
- `contracts/integrations.md`: secure launch from an independent existing chatbot, generic handoff API and embed widget.
- `acceptance/SCENARIOS.md`: protected 48-scenario catalog and adversarial test contracts.
- `harness/BUILD.md`: ordered tranches and evidence discipline.
- `requirements.csv`: requirements register skeleton; status is `SPECIFIED` until code/tests exist.

## Design choices versus expert v4.0

Adopted: compact harness entry point, typed narrow tool surface, explicit environment probe, SQLite, entitlement ledger, four-state idempotency, outbox and independent oracle, real audio evidence, declared model licenses, staged gates. Corrected: moved identity before money; retained web-first initial release rather than making SIP a prerequisite; kept early user/company pain-point rationale; preserved full synthetic historical schema and independent protected test outcomes rather than letting the harness invent them; corrected golden SKU anchors to `LED-*`. Added: consistent tranche dependencies, paired legitimate/fraud attack evaluation, financial ambiguity hold versus inventory TTL distinction, explicit per-OS qualification.

## v4.2 change

Adds mandatory existing-chatbot integration, 8 protected APP-HANDOFF cases, machine-indexed INT requirements, an independent source-chatbot demo and a `WEB_CUSTOMER_VERIFIED` integration subgate. All v4.1 safety/retail/voice requirements remain normative.
