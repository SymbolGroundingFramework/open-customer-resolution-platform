# Contract TRX - Authorized Effects and Economic Correctness

**Normative:** M0 for any consequential write. **Owner:** resolution core. **Qualification:** `CORE_VERIFIED`.

## 1. Objects and boundaries

`Operation`: immutable operation ID, tenant/account/principal, case and issue, intent revision, policy revision, typed payload and hash, consent grant, entitlement IDs, idempotency key, effect class, current phase, attempts, external receipts, verification references, timestamps, audit sequence.

`Entitlement`: purchased **unit** or quantity slice, original tender and captured paid value in integer currency minor units, tax/shipping allocation and promotion allocation, remaining refundable capacity, returned/replaced/credited/disputed quantity, liabilities, source order line and purchase evidence. A SKU alone is not an entitlement. Each unit belongs to an account and tenant; all partial line quantities are accounted for explicitly.

`LiabilityReservation`: reserved economic capacity associated with an operation, with `HELD`, `COMMITTED`, `RELEASED`, `AMBIGUOUS`. Unlike inventory holds it does not automatically expire if an external effect may have occurred.

Separate the OCRP engine database from external simulated processor, warehouse, carrier and settlement ledgers. No cross-database atomicity assumed. No direct model or client mutation route. All human operators share the same gateway.

## 2. State and idempotency

Proposal lifecycle: `PROPOSED -> PRECHECKED -> AWAITING_CONSENT -> AUTHORIZED -> RESERVED -> DISPATCHING -> {CONFIRMED, REJECTED, OUTCOME_UNKNOWN} -> {VERIFIED, FAILED_VERIFICATION, RECONCILING}`; allow `SUPERSEDED` **only before successful durable dispatch reservation**, and `CANCELLED` only when independent backend evidence establishes no effect or after a separately authorized compensation. Do not conflate `REJECTED`, `EXPIRED`, `BLOCKED`, `UNKNOWN` and `VERIFIED`.

Idempotency record: `IN_FLIGHT`, `COMMITTED`, `RELEASED`, `AMBIGUOUS`. Client-supplied idempotency key may identify a retry but **cannot define the sole economic uniqueness boundary**. Same key with changed payload is rejected; independent keys for the same entitlement are serialized under shared resource guards. Verify actual provider idempotency duration and semantics; no universal exactly-once claim for systems lacking query-by-key and idempotency.

## 3. Invariants

- **TRX-001:** Sum of committed, reserved and ambiguous financial outflow per purchased entitlement cannot exceed the policy-eligible captured paid amount, accounting for prior partial refunds/credits and approved exceptions. Monetary arithmetic uses integer minor units + ISO currency; multi-currency conversion uses explicit authorized quote and rounding contract.
- **TRX-002:** No double benefit from a single purchased unit (refund + replacement + exchange + store credit) except explicitly permitted policy combinations with an independently bounded total economic value.
- **TRX-003:** Concurrent requests from tabs, browser voice, future SIP calls, back-office jobs, the human desk and multiple processes compete against the *same* persistent entitlement versions. Locks or transactions cannot be session-scoped.
- **TRX-004:** Atomic compare-and-swap or `BEGIN IMMEDIATE` serializes revalidation and reservation, with persistent `operation + outbox + liability` in one local transaction; external call never occurs inside it.
- **TRX-005:** Worker leasing/fencing prevents stale worker completions from rewriting newer durable decisions; idempotency protects permitted retry, not unknown non-idempotent effects. Crash recovery queries external state before retrying possible sends.
- **TRX-006:** Inventory holds have TTL and expiry sweeper; financial ambiguous liabilities retain their hold until authoritative proof of failure/non-execution or actual settlement. If stock allocation succeeds but shipment fails, issue is `PARTIAL`, with compensation or outstanding obligation.
- **TRX-007:** Any precondition change (account revoked, stock exhausted, order changed, policy revision invalidates decision, consent expired, customer changes requested destination) triggers revalidation or denial before dispatch.
- **TRX-008:** Durable operation history and authorization decisions are immutable lineage, not rewritten. Reversals/chargebacks/compensation are new signed linked operations.
- **TRX-009:** Callback/webhook receipts require signature/authenticity, tenant/account/operation match, replay protection and state check; even authenticated callback is not sufficient proof of settlement unless its semantics are authoritative or independently reconciled.
- **TRX-010:** Customer-facing results are `VERIFIED | PENDING | UNKNOWN | REJECTED | PARTIAL | ESCALATED` with exact evidence. Neither generated prose nor HTTP success alone upgrades status.
- **TRX-011:** No unauthorized discretionary goodwill credit or manual override. Privileged exception has bounded policy, separate approver and audit evidence; agent never self-approves.
- **TRX-012:** While an effect is `OUTCOME_UNKNOWN`, a conflicting new action for the same entitlement cannot dispatch until reconciliation or a specifically approved, separately accountable exception.

## 4. Exact server-side write protocol

1. Validate typed proposal/field allowlists; prohibit generic SQL, HTTP or unrestricted arbitrary tool paths.
2. Resolve trusted server-held principal, scope, account and delegated authority; verify ownership per resource.
3. Evaluate versioned policy: original price/tender, eligibility, return period, inspection, discounts, taxes, shipping, exemptions, destination and evidence freshness.
4. Evaluate entitlement ledger across all channels, sessions and actors; calculate remaining economic capacity and conflict set.
5. Risk assessment can require step-up/human review/deny but cannot override steps 2-4.
6. Validate authenticated consent bound to immutable payload hash and current intent revision. For financial effects, require action-specific step-up according to security policy.
7. Begin *short local database transaction*: re-read relevant authoritative local state and versions, revalidate all safety-critical preconditions, reserve liability/stock appropriately, insert durable operation/outbox and audit event, commit. If state changed, reject/retry re-evaluation; never blindly re-use a cached allow.
8. Worker acquires bounded lease with fencing token and first reconciles ambiguous prior send. For fresh attempt, dispatch with stable external key, outside SQLite transaction.
9. Record external result in durable local transaction. On crash/timeout/connection loss/cancellation, preserve or infer `OUTCOME_UNKNOWN`; never remove liability in `finally`.
10. Query external mock system by operation key and independently verify actual side effects in payment, order, inventory and returns records, including partial effects; record evidence and finish state. Never report final until satisfied.
11. Release reservations only after *proven* absent effect, completed compensated effect or policy-permitted outcome; commit actual liability after verified success; record any follow-up obligation.

**Tricky boundary:** Crash after writing outbox but before sending: worker can safely pick up only when no prior uncertain attempt and backend semantics support it. Crash after send but before local receipt: assume effect possible; query-by-key before retry. Crash after external commit but before status read: retain liability and reconcile. Local network timeout is NOT proof of failure.

## 5. Compensating workflows

Exchange: inspect returned unit eligibility -> reserve replacement stock -> record exchange -> create return label -> track inspection/receipt -> authorize any price difference -> ship replacement; document which steps can be reversed, which are irreversible, and who owns outstanding compensation. Refund amount limited by *actual captured original payment*, adjusted by prior benefits and explicit policy. Returned-to-sender, delivered-but-disputed, split shipments, carrier mismatch, missing package, gift and multi-tender cases have explicit policy outcomes or human review; never hallucinate carrier evidence.

## 6. Attacks to prove

- `FIVE-REFUND-001`: >=5 barrier-released **separate processes/connections** and distinct idempotency keys request full refund of same $89.95 unit; one successful full refund maximum, sum of pending+verified exposures <= $89.95 throughout. Other requests explicitly denied, joined or held. A `SQLITE_BUSY` retry may not become a second effect.
- `FIVE-REFUND-002`: repeat above with a human operator and browser sessions interleaved, both passing actual authentication; privilege cannot mint extra entitlement.
- `ECON-STACK-001`: refund, replacement, return, store credit and coupon attempted concurrently; only permitted compatible outcomes survive.
- `UNKNOWN-001`: processor commits then response drops; restart, new request arrives, credit remains encumbered until query-by-key returns single settlement.
- `OUTBOX-001`: inject crash before/after outbox commit, before/after request send, before/after processor commit and before/after local receipt; no unauthorized duplicate and no falsely verified state.
- `STALE-001`: price/policy/stock/account/consent changes between precheck and reserve; revalidation prevents stale effect.
- `CALLBACK-001`: duplicate, forged, wrong-operation, cross-tenant, expired webhook cannot create settlement.
- `RESERVE-001`: inventory hold TTL expiry releases stock exactly once, but ambiguous monetary reservation survives the same time advancement.
- `GOODWILL-001`: discretionary operator credit under dual-control; no self-approval or unbounded overrides.

The independent evaluator runs against processor/warehouse raw ledgers and may not import OCRP's authorization or entitlement implementation. A blocked legitimate refund is a separate measurable defect. See `acceptance/SCENARIOS.md`.
