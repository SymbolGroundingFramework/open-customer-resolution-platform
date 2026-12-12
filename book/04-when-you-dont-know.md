# 4. What do you record when you don't know?

Chapter 3 ends with a consent consumed and a request on its way to the payment
processor. The processor does not answer.

Not with an error. Not with a rejection. The connection opens, the request is
sent, and then nothing happens until something gives up. So what does the system
write down about an operation whose outcome nobody knows?

## The first answer

The first answer is two states. An operation either succeeded or failed. On a
timeout, record failure and let the customer try again.

This fails in the most expensive way available, because a timeout is not evidence
of failure. The processor may have committed the refund and lost the response.
It may have committed nothing at all. The two cases are indistinguishable from
where the system is standing, and one of them means the money already moved.

Recording failure asserts something the system cannot know. The customer retries,
the retry succeeds, and they are paid twice. Nothing in the system lied. It
recorded a guess with the confidence of a fact.

The mirror image fails the same way. Record success on timeout and the customer
is told they were refunded, the ticket is closed, and the money never moves.
Whichever direction you guess, half the time you are wrong, and the wrong half
costs either money or trust.

Both failures share a cause. The system forced an unknowable outcome into a
binary that had no room for it.

## The second answer

The next design is an obvious improvement: a third state. On timeout, record
unknown.

That is better, and it is still not sufficient, because the failure moves rather
than disappears. It reappears during reconciliation.

To resolve an unknown, the system asks the processor whether the effect
happened. The processor answers that there is no such effect. The natural reading
is that the operation failed, so the liability can be released and the customer
may try again.

The natural reading is wrong. An effect that is absent and an effect that is not
yet visible look identical from the outside. A write that failed and a write that
has not replicated present the same answer to a reader. Release on that single
negative and you have reproduced the double refund one step later, having
documented the whole thing carefully along the way.

## What the system does instead

Three things distinguish this from the naive version.

### Unknown is a peer of every other state

The operations table constrains the phase column to a fixed list: PROPOSED,
PRECHECKED, AWAITING_CONSENT, AUTHORIZED, RESERVED, DISPATCHING, CONFIRMED,
REJECTED, OUTCOME_UNKNOWN, VERIFIED, FAILED_VERIFICATION, RECONCILING,
SUPERSEDED, CANCELLED, PARTIAL, EXPIRED.

The relevant fact is not that there are sixteen. It is that unknown is stored in
the same column, queried by the same code, and treated as a legitimate resting
place rather than an error to be cleared. Chapter 6 depends on this directly: an
operation in that state keeps consuming the customer's refundable capacity.

### Absence requires authority

Reconciliation will not release liability merely because the effect is missing.
Two independent gates must both pass, and they check different things.

The first is an explicit authoritative-absence confirmation from the backend.
Without it, the code records that dispatch was attempted and the backend's
absence is not authoritative, and the operation stays OUTCOME_UNKNOWN. The
distinction being drawn is between "I looked and did not see it" and "I confirm
nothing was produced."

The second gate is stability. A single not-found can be replication lag or a
partially applied write, so the reconciler requires a number of consecutive
negative reads before anything moves. Each negative read is written to the audit
log as an observation in its own right, which means the evidence for release is a
visible sequence rather than a single answer someone has to trust. Each pass
queries all three simulator backends, and one positive result anywhere aborts the
whole release.

Neither gate substitutes for the other. A confirmed absence that was observed
once is still one observation. Two consecutive observations without the backend's
confirmation are still not authoritative. Only both together justify releasing
the liability.

### The hold survives the unknown

The reservation taken before dispatch stays in place while the operation is
unknown. This is what makes the third state useful rather than merely honest. A
system that records unknown and then releases the hold has documented its
uncertainty and acted as though it had none.

## What is not solved

**The authoritative confirmation is modelled by a flag the tests control.** In
the reference implementation the simulator can assert authoritative absence
because the test harness says it can. A real processor has to offer an
equivalent, and many do not. Querying transactions by an idempotency key and
finding none is not the same as a positive statement that the key produced no
effect, and the gap between those two is exactly where double refunds live.

**Unknown can persist indefinitely.** If the backend never settles, the operation
stays unknown and the hold stays in place. There is an operator path for
resolving it, and that path is human judgement, not proof. It is worth knowing
which of your unknowns were closed by evidence and which by somebody deciding.

**The system cannot tell slow from broken.** A processor that is slow, one that
is partitioned, and one that silently dropped the request all look alike from
this side. The system knows only that it does not know, which is the honest
position and not a satisfying one.

**A lying ledger defeats verification.** Reconciliation trusts the processor's
own record of what happened. A processor that reports an effect which did not
occur, or omits one which did, is not detectable from here. Chapter 5 is about
why the system keeps a separate record anyway, but a separate record only helps
if the external one is truthful.

## How we know

The fault-injection suite injects a timeout after the external commit, at the
boundary, and asserts two things: that the operation is not marked verified, and
that after reconciliation at most one effect exists.

The independent evaluator reads operation phases and processor effects
separately, so a phase the gateway wrote is not self-certifying. If the gateway
claims verified and the processor has no effect, the evaluator sees a
disagreement.

What is not covered: a test for a processor that reports authoritative absence
incorrectly. The flag is trusted by construction, and the test suite cannot
exercise a backend that lies about its own emptiness.

## What it raises

An unknown holds liability until something resolves it, and resolving it means
asking another system and believing a particular form of answer.

That implies the system must keep a record that is not derived from its own code.
If the only account of what happened is the one written by the code that might be
wrong, no amount of care makes the account checkable.

So: why keep two records of the same money?
