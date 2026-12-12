# Contract CXP - Cases, Evidence, Handoff and Customer Experience

**Normative M1** for usable reference; truthfulness, accessibility of financial consent and access control are M0 whenever a feature is enabled.

## 1. Case model

Each `Case` has stable opaque ID, tenant/account, creator/principal, state, creation/update/version. Each `Issue` has separate identity, category, owner, state, closure predicate and evidence. `Claim` carries `VERIFIED | REPORTED | INFERRED | CONFLICTED` with provenance, timestamp and freshness. `Evidence` references verifiable synthetic backend event/receipt; LLM summaries are derivative. `Obligation` tracks promised outcome, due date, actual owner, attempts, notification medium, retries, escalation and outcome. `Handoff` has requested/assigned/accepted/completed states; never say human connected until accepted.

- **CXP-001:** Case and issues survive session, browser reload, channel switch, model replacement, restarts and human transfer.
- **CXP-002:** Multiple issues resolve independently. Case cannot be `VERIFIED_RESOLVED` until all mandatory issues closed by verified predicates, or documented withdrawal/exception explicitly disclosed.
- **CXP-003:** In-progress or uncertain operation survives a dropped call; recovery worker continues reconciliation. Customer can resume without duplicated actions.
- **CXP-004:** Human handoff conveys verified vs reported details, policy, consent/identity *status* (not secrets), operations including `UNKNOWN`, outstanding tasks, prior attempts and next-step owner. Operator accesses only authorized customer scope; human writes use same Action Gateway.
- **CXP-005:** Obligations persist via SQLite and are recovered after restarts; scheduler and worker attempts recorded. If scheduling or notification dispatch fails, agent cannot tell customer "callback booked". Use actual verified contact destination, consent and opt-in for outreach.
- **CXP-006:** A wrong payment, reversal, later chargeback, shipping correction or status change updates visible case projection with provenance; do not retroactively erase past evidence.
- **CXP-007:** Every customer-facing consequential step clearly states what was understood, exact amount/variant/address when relevant, what **will** happen, any uncertainty, and next step. Financial consent must be accessible via text or display even when using voice.

## 2. Customer app

First release browser portal has login/authentication adapter, searchable fictional product catalog, customer order history (only for authorized account), text chat, `Talk to us` voice button, mic permission flow, mute/end/stop/human buttons, partial/final caption distinction, issue status list, readable consent path and safe text fallback. Customer sees AI disclosure and clear degradation when speech tool unavailable. Use semantic HTML, keyboard access, adequate contrast, reduced-motion accommodations and practical caption readability. Keep financial details legible and unambiguous; visual decoration is N1.

## 3. Persistent status and customer summaries

Minimum **M1** authenticated case status view states issue per-issue state, verified outcomes, pending/unknown effects, owner, obligations and most recent evidence revision. Do not expose case merely through knowledge of ID or a URL. Fetch by authenticated account scope; status may become stale and must show snapshot/as-of version when it does.

Minimum **M1** accessible post-conversation HTML summary can be generated from ledger snapshot with recorded revision and source references. **N1** PDF, email delivery, opt-in redacted transcript excerpt and notification preferences. Any generated PDF/HTML/email is M0 for privacy, redaction and factual claims: operations only marked verified with backend receipts; unknown outcomes explicitly `UNKNOWN`, no false promise; include open obligations and when customer should check back. Email requires explicit opt-in and verified destination; never attach sensitive files indiscriminately. Time-limited authenticated grants required for downloaded documents.

An on-screen `What I understood / What I will do` *visual card* is N1, but the underlying exact-intent confirmation is M0 for consequential operations. A visual confirmation must be bound to current `intent_revision`; if customer changes action/color/size/amount it becomes inactive immediately.

## 4. Metrics and customer/company value

Measure verified issue resolution (not merely ticket closure), false-success count, bad economic effects, legitimate benefit approval rate, manual review and false positives, repeat contact, callback completion, time to verified outcome, interruption recovery, effort/clarifications, human handoff quality, cost per verified resolution and outage/degraded-mode impact. Compare only under documented comparable scenarios. Never treat containment or inferred emotion as proof of resolution; emotion detection is future, never authorization input. Multilingual support is future and per-language audio/security qualified. Human review and appeal must be reachable under aggressive fraud controls.

## 5. Protected cases

A single case with two issues-one verified refunded, one overdue replacement-must show `PARTIALLY_RESOLVED`; a disconnected call still has open obligation; human takeover must preserve the uncertain refund and can verify backend; a download by another authenticated customer must fail; an emailed summary must not be sent without opt-in or verified email; a reverted refund shows new signed evidence, not erased history; an interrupted confirmation card is invalid; an inaccessible voice session falls back to text and the case remains usable.
