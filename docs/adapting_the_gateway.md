# Adapting the Action Gateway to your own domain

`src/ocrp/core/gateway.py` (about 800 lines of code) is the module you will
edit most when you adapt OCRP to your business. This document tells you
exactly where the domain assumptions live, what to replace, and - most
importantly - which invariants you must carry across when you do.

Read `docs/porting_guide.md` first for the whole-system swap points. This is
the deep cut on the one module that is not cleanly pluggable.

Verified against the code on 2026-12-11 (`core/gateway.py` and
`core/policy.py`; all cited line numbers checked against the source).

## Why this is a document and not a plugin interface

We deliberately did NOT extract the action catalog into a registry. The
reason is not effort; it is auditability.

The domain branches in `gateway.py` are interleaved with the safety protocol
that makes the module worth having - payload-hash binding, the policy
re-check immediately before the effect, reserve-before-effect, and the
unknown-liability rules. A reader of `execute()` sees that chain as one
continuous flow. A plug-in registry would scatter it across files, and the
first thing a security reviewer needs to see would become something they
have to reassemble.

So: treat `gateway.py` as a REFERENCE IMPLEMENTATION to be re-read and
adapted, not a framework to be configured. When you copy a branch, you are
copying a worked example of the protocol. Keep that property in mind - and
keep the invariants.

## The seven decision points

Everything domain-specific is concentrated in these. Line numbers are
current at the time of writing; use the function names (stable) rather than
the numbers (they drift as the file grows).

### 1. `PROPOSAL_SCHEMA` (line 39)

The action catalog: which action types exist, which payload fields each
requires and permits, and what `effect_class` it belongs to (FINANCIAL vs
MERCHANDISE).

Replace with your operation types. For each one, decide:

- Required fields. Be minimal; every required field is a field the model
  must produce and consent must bind.
- The `effect_class`. This drives money handling downstream, so get it
  right: a plan change that prorates money is FINANCIAL, not MERCHANDISE.
- Money fields must be integer minor units, as `*_minor` - never floats.

Invariant to preserve: the schema is the ONLY allowlist. Unknown action
types must be refused here (see `propose`/`execute` schema lookup) rather
than falling through to a generic path.

### 2. `_normalise` (line 869)

Canonicalizes a payload before hashing and before policy evaluation, so that
field order or formatting cannot change the payload hash.

Replace the per-action-type normalization for your fields. Keep it a pure
function of (action_type, payload) with no clock, no DB, no randomness - the
payload hash depends on it, and consent is bound to that hash.

Invariant to preserve: normalization must be deterministic and total. If two
byte-different payloads can normalize to the same canonical form, consent
binding is defeated; if the same intent can normalize two ways, the same
consent will not match.

### 3. `_evaluate_policy` (line 737)

Applies your eligibility rules to an entitlement and returns a
`PolicyDecision` carrying a policy version.

Replace the retail rules. Keep the shape: inputs -> decision with an explicit
version. Bump `POLICY_VERSION` in `core/policy.py` for your rules; never edit
a shipped version in place, because historical decisions must remain
reproducible under the version that produced them.

Invariant to preserve: the decision must be a pure function of stored state
plus the version. Any rule needing external state (stock counts, fraud
scores) must be re-read at execution time and re-checked - which is what
`execute()` already does by calling `_evaluate_policy` again immediately
before the effect (lines 189 and 208).

### 4. `_backend_for` (line 554)

Routes an action type to the external system that executes it.

Replace with your routing. Keep the rule that a routing decision is
deterministic and total for every action type in your schema - an unrouted
action type must fail loudly, not silently pick a default.

Invariant to preserve: `_backend_for` is also used by `verify` and
`reconcile` to query backend state BY operation key. If your routing can
change after dispatch (e.g. a processor migration), reconciliation may look
in a backend that never saw the effect. Pin the backend used at dispatch time
if you have that risk.

### 5. The money-dispatch branches in `execute` (lines 236-238)

Decides the reserve amount and the units consumed by the operation.

This is the highest-risk edit in the file. The retail logic distinguishes
"spends down captured value" (REFUND/STORE_CREDIT) from "consumes capacity
without moving cash" (EXCHANGE/REPLACEMENT).

Replace with your money model. Ask two questions explicitly for each new
action type: does it reserve capacity, and does it consume it? Answering
"neither" for something that does move money is how double-spend gets in.

Invariant to preserve: reserve BEFORE the effect, release only on
authoritative absence, and let `OUTCOME_UNKNOWN` keep the reservation.

### 6. `_apply_business_effect` (line 656)

Mirrors a verified external effect into your own tables.

Replace with your post-verification writes. Note the discipline in the
existing code and keep it: `INSERT OR IGNORE` keyed on operation id so a
replay cannot double-write; unit state updated only when the arithmetic
actually exhausts the value (a partial refund does not mark the unit fully
refunded); the external effect is the source of truth and your tables are
the mirror, never the reverse.

Invariant to preserve: this function runs only after the external effect is
verified. Never write business state on an unverified or unknown outcome.

### 7. `_hold_inventory` (line 702) and its payload fields

Reserves merchandise for exchange/replacement.

If your domain has no inventory, delete it and its call site. If it does,
keep the reserve-then-verify shape; an unreserved exchange is a promise you
cannot keep.

## What NOT to touch

Leave alone unless you fully understand it. These implement the safety
protocol, not your domain:

- `reconcile` (line 442) and `_stable_absent` - the "absence is not proof"
  logic, including the `authoritative_absence` fault gate.
- `_mark_unknown`, `_record_receipt`, `_finish_rejected`.
- `dispatch` (line 302) - external key construction and attempt recording.
- `_guard_ambiguous` - blocks new effects against an entitlement that has an
  unresolved operation.
- The payload-hash and consent checks in `execute` (lines 144-208).
- `_current_intent_revision` - stale-intent refusal.

## The trap: the protected suite does not guard your extension

This is the one thing that surprises people.

`tests/protected/` and the independent oracle verify the RETAIL demo:
CUST-10042, ORD-88421, the 8995-minor refund, the five-refund campaign. If
you add a WITHDRAWAL action and implement it without payload binding or
unknown-liability handling, the suite will still pass - it never asks your
action type to do anything.

Therefore:

1. Write the protected test for your new action FIRST, asserting the same
   properties the retail ones assert: consent cannot be replayed, a timeout
   leaves the operation unknown rather than failed, a retry does not double
   spend, the oracle sees no unauthorized effect.
2. Add a fault-injection cut at your new external boundary if you added one
   (see `tests/fault_injection/` for the CL-1..CL-5 pattern).
3. Then implement.

## A checklist for adding one action type

- [ ] Added to `PROPOSAL_SCHEMA` with a correct `effect_class`
- [ ] `_normalise` handles it deterministically
- [ ] `_evaluate_policy` returns a decision with a version, from stored state
- [ ] `_backend_for` routes it explicitly; reconciliation-safe
- [ ] Reserve/consume decision made explicitly (money model)
- [ ] `_apply_business_effect` writes are idempotent on operation id
- [ ] New protected test asserts consent binding, retry safety, unknown-liability
- [ ] Fault-injection cut added at any new external boundary
- [ ] `docs/requirements.csv` updated; status is SPECIFIED until the test runs

## How a code harness should be used here

A capable agent can make these edits well, because the invariants are written
down, the failure modes are documented, and the existing suite catches
regressions in the RETAIL paths. What it will not catch on its own is a
missing invariant in a NEW action type.

So the working order is: state the invariant you are preserving, write the
test that would fail without it, then let the harness change the code and
prove it against that test. Do not ask for a feature and accept a green
suite as evidence - the green suite only proves the demo still works.
