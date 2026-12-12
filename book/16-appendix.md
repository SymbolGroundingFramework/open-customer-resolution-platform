# Appendix: where the decisions live

For readers who will work in the code rather than around it.

## The seven decision points in the gateway

The action gateway carries the safety protocol and the retail domain together, for
the reasons chapter 14 gives. If you are adding an action type or porting to another
domain, these are the places your change has to touch, and for each one the
invariant that must survive the edit.

Functions are named rather than numbered, because line numbers drift as the file
grows.

**1. The proposal schema.** The action catalog: which action types exist, which
payload fields each requires and permits, and what effect class each belongs to.
Change: your operation types. Preserve: this is the only allowlist, so an unknown
action type must be refused here rather than falling through to a generic path.

**2. Payload normalization.** Canonicalizes a payload before hashing and before
policy evaluation. Change: your fields. Preserve: determinism and totality. It must
be a pure function of action type and payload, with no clock, no database and no
randomness, because consent binds to its output.

**3. Policy evaluation.** Applies eligibility rules to an entitlement and returns a
decision carrying a policy version. Change: your rules. Preserve: the decision must
be reproducible from stored state plus the version, and it must be re-evaluated
immediately before the effect rather than trusted from proposal time.

**4. Backend routing.** Decides which external system executes an action type.
Change: your routing. Preserve: routing must be total and deterministic, because
verification and reconciliation both query the backend by operation key.

**5. The money-dispatch branches.** Decide how much capacity an operation reserves
and what it consumes. Change: your money model. Preserve: reserve before the
effect, release only on authoritative absence, and let an unknown state keep the
reservation.

**6. Business effect mirroring.** Writes a verified external effect into your own
tables. Change: your tables. Preserve: runs only after verification, keyed on the
operation so a replay cannot double-write, and never treats your tables as the
source of truth.

**7. Inventory holds.** Reserves merchandise where the domain has any. Change or
delete if your domain has none. Preserve: reserve before promising.

## What not to touch

The safety protocol lives in the same file and is not domain-specific:

- Reconciliation and the absence-stability check, including the requirement that
  absence be authoritative before liability moves.
- The unknown-marking, receipt-recording and rejection paths.
- Dispatch and external key construction.
- The guard that blocks new effects against an entitlement with an unresolved
  operation.
- Payload hashing and the consent checks.
- The stale-intent refusal.

## The wider swap points

Five places where the system attaches to real infrastructure:

1. **Data layer.** Replace the retail fixtures with your schema. Honour STRICT
   tables, integer minor units with floats rejected, foreign keys, immediate
   transactions for mutating sections, and deterministic seeds.
2. **Action catalog.** Point 1 above.
3. **Policy.** Define your versioned policy document. Bump the version; never edit a
   shipped version in place, because historical decisions must stay reproducible.
4. **Identity.** Replace the mock provider. The rest of the system consumes a
   principal and an assurance level, and nothing else about identity.
5. **External systems.** Replace the simulator databases with real adapters. The
   contract the gateway relies on is that effects are verifiable by operation key,
   and reconciliation looks up by key rather than trusting a callback body.

## Honest effort tiers

Based on what the code actually requires, not on what would be ideal:

**Hours.** Branding, fixture data, policy constants, portal text, choosing a
different language model provider.

**Days.** Adding action types to the gateway, integrating a real identity provider,
writing a real adapter for one external system behind the operation-key contract.

**Weeks or more.** Production authentication, tenant isolation beyond the scoping
already enforced, regulatory-grade audit storage, real payment or carrier APIs.

## Where to read first

`docs/release_evidence.md` records what was executed and, in the same file, what was
not. It is the shortest path to knowing whether any specific claim in this book has
a command behind it.
