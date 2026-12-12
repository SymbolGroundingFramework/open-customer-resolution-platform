# Chapter 4 outline -- What do you record when you don't know?

## The question

Chapter 3 closed with consent consumed and a request on its way to the payment
processor. The processor does not answer. So what does the system write down
about an operation whose outcome nobody knows?

## The first answer, and why it fails

The first answer is two states: success and failure. A request either worked or
it did not. On a timeout, record failure and let the customer retry.

It fails in the most expensive way possible. A timeout is not evidence of
failure. The processor may have committed the refund and lost the response, or
committed nothing at all. Recording "failed" asserts something the system cannot
know. The customer retries, the second attempt succeeds, and the customer is paid
twice. Nothing in the system recorded a lie; it recorded a guess.

The mirror-image failure is recording success on timeout. The customer is told
they were refunded, the ticket closes, and the money never moves.

Both failures come from forcing an unknown into a binary.

## The second answer, and why it also fails

The next design is a third state: unknown. On timeout, record unknown. That is
better, and it is still not sufficient.

The failure now appears during reconciliation rather than at dispatch. To resolve
an unknown, the system asks the processor whether the effect happened. The
processor answers "no such effect". The obvious reading is that the operation
failed and the liability can be released.

That reading is wrong. An absent effect and a not-yet-visible effect are
indistinguishable from the outside. A write that failed and a write that has not
replicated look identical to a reader. Releasing on that single negative answer
reproduces the double refund one step later.

## What the system does instead

Three things, and the third is the one that is usually missing.

**Sixteen phases rather than three.** The operations table constrains phase to a
list including PROPOSED, PRECHECKED, AWAITING_CONSENT, AUTHORIZED, RESERVED,
DISPATCHING, CONFIRMED, REJECTED, OUTCOME_UNKNOWN, VERIFIED, FAILED_VERIFICATION,
RECONCILING, SUPERSEDED, CANCELLED, PARTIAL, EXPIRED. The point is not the count
but that unknown is a peer of the others, storable, queryable, and counted in
arithmetic (chapter 6 depends on this).

**Absence requires authority, and stability.** Reconciliation refuses to release
liability when the effect is absent. Two independent gates must both pass.

The first is an explicit authoritative-absence confirmation from the backend.
Without it the code records that dispatch was attempted and backend absence is
not authoritative, and the operation stays OUTCOME_UNKNOWN.

The second is stability. A single "not found" can be replication lag or a
partially applied write, so the reconciler requires a number of consecutive
negative reads (`_stable_absent`, two by default) before liability moves. Each
negative read is written to the audit log as `RECONCILE_ABSENCE_OBSERVED` with
its own observation, so the chain of negative evidence is visible afterwards
rather than inferred. The check queries all three simulator backends per pass,
and a single positive anywhere aborts the release.

The dependency between the gates is worth stating: stability alone does not
justify release, and an authoritative flag alone is not trusted to mean "and we
looked twice".

**A hold survives the unknown.** The reservation taken before dispatch stays in
place through the unknown state. This is what makes the third state useful rather
than merely honest, and it is the hinge for chapter 6.

## What is not solved

- The authoritative-absence confirmation is modelled in the reference
  implementation as an explicit flag the reconciliation path checks, in a
  simulator the tests control. A real processor has to offer an equivalent, and
  many do not: "list transactions by idempotency key" is not the same as "confirm
  this idempotency key produced no effect".
- An unknown can persist indefinitely if the backend never settles. There is an
  operator path for that, but it is a human judgement, not a proof.
- The system cannot distinguish a processor that is slow from one that is
  partitioned from one that silently dropped the request. It only knows it does
  not know.
- Nothing here protects against a processor that reports an effect that did not
  happen. Verification is by operation key against the processor's own ledger;
  a lying ledger defeats it.

## How we know

- The fault-injection suite injects a timeout-after-commit at the external
  boundary and asserts the operation is not marked VERIFIED, then reconciles and
  asserts at most one effect exists.
- The independent evaluator independently reads the operation phases and the
  processor's effects, so a phase the gateway writes cannot be self-certified.
- Not covered: a test for the case where the processor reports authoritative
  absence incorrectly. The flag is trusted by construction.

## What it raises

An unknown state holds liability until something resolves it. Resolving it means
asking another system, and believing the answer only in a particular form. That
implies the system must keep a record that is not derived from its own code. Why
keep two records of the same money?

## Notes for drafting

- The two-state failure and the naive-unknown failure are the heart. Do not
  compress them into one paragraph.
- Present the phases as a list, not a table of sixteen rows.
- Do not claim the system detects a lying processor.
- Length target ~6 pages.
