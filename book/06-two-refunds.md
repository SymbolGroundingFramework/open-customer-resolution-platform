# 6. What happens when two refunds arrive together?

Chapter 5 showed that the record an operation leaves has to be readable from the
outside. Every mechanism so far handles one operation at a time. Consent is checked per
request. Reconciliation resolves one unknown. Verification reads one external key.
None of it has addressed two legitimate requests arriving at the same moment, each
reading a record the other has not yet changed.

So what happens when two refunds arrive together?

## The first answer

The first answer is a balance check. Before refunding, read how much the customer
has left to be refunded. If the requested amount fits, proceed. Wrap it in a
transaction and let the database keep you safe.

This fails at the read rather than the write, which is why it is easy to miss.

Both requests read the same figure. Neither has written anything yet, so both see
enough capacity. Both proceed.

If the whole check-and-write happens inside one serialised transaction, only one
can succeed, and the database really does keep you safe. But that requires the check
and the write to be in the same transaction, and requires the isolation to
serialise them. Split the check from the write, or run at a level where both
transactions see the pre-write state, and both refunds land.

The failure is invisible in tests that submit one request at a time. That is every
test a developer writes first. It only appears under concurrency, which means it
appears in production.

## What the system does instead

The answer has three parts, each addressing a different fact about concurrency.

### What is left is not a balance

The system does not ask how much money is left. It computes what is still
available, and the subtraction is the whole idea.

Picture the value the customer actually paid for one item, as a single bar. That
bar is the ceiling, and nothing can push the total refunds past it.

    [======= paid ========]
    |-- spent --|-- held --|-- uncertain --|-- available --|

Three things are subtracted.

**Spent.** Money already refunded and confirmed. This has left.

**Held.** Money reserved for an operation that is under way right now. It has not
left yet, which is why the capacity figure alone does not account for it.

**Uncertain.** Money reserved for an operation whose outcome nobody knows. This is
chapter 4 arriving here. That money may already be gone.

Only what remains after all three is available to a new request.

You may be wondering why spent is subtracted at all, if the capacity figure already
reflects it. It does, and that is exactly why the other two have to be subtracted
explicitly. The recorded capacity drops at the moment a refund becomes confirmed.
Anything still held or still uncertain has not caused that drop yet.

The uncertain segment is the one that gets forgotten, and forgetting it is how
concurrent refunds leak. Two requests cannot both succeed while the first is
unresolved, because the uncertain segment still occupies its share of the bar.

### Reserve before the effect

Before anything is sent to the processor, a reservation is written in a held
state. Then the entitlement's version number is checked and bumped in one step:
the update only applies if the version is still the one that was read.

If the update changed no rows, another writer moved the version first. Our decision
was made against a figure that has since changed, so it is invalid, and the code
refuses rather than proceeding.

The refusal carries a specific instruction: re-evaluate, do not retry blind. That
is not pedantry. A blind retry re-reads the same stale figure and reserves against
a number that has already moved. That is how a retry loop becomes an over-refund.

### Serialise the critical section

Every mutating section runs in a transaction that takes the write lock at the start
rather than at the first write. That removes the window where two transactions both
read and only later discover they intend to write.

## The lifecycle that keeps the arithmetic honest

A reservation moves through a small set of states, and the moves are constrained by
a table rather than by convention. Held can become uncertain, confirmed or
released. Uncertain can become confirmed or released. Confirmed and released are
the end.

The rule written beside that table is the one to carry away: no transition is ever
allowed to reduce recorded outflow without proof.

Money does not un-spend itself because a timer fired or a retry arrived. It moves
from held to confirmed when the effect is verified. It moves to released only on
the terms chapter 4 described.

## What is not solved

**The refusal needs handling upstream.** "Re-evaluate" is a signal, and an agent
loop that treats it as a transient error and retries immediately will spin rather
than resolve. The mechanism is correct. The code around it has to be correct too.

**The lock is local.** Serialising writers works within one database file. It is
not a distributed transaction and it does nothing across the processor boundary.
Concurrency between the application and the external processor is handled by
idempotency keys, which is a different mechanism with different failure modes.

**The arithmetic is shaped for one domain.** One entitlement, a capacity that
shrinks, merchandise consuming cash capacity. Chapter 13 is about what happens when
that shape meets a different business.

**Contention is not characterised.** Taking the write lock on every mutation makes
correctness easier and throughput worse. There is no benchmark here showing where
that trade becomes unacceptable for a given load. A book that reported one without
running it would be inventing a number.

## How we know

The five-refund scenario repeatedly attempts refunds against a single entitlement,
and asserts that the total leaving never exceeds what was paid. The independent
evaluator checks the same invariant from outside.

The wide-concurrency tests launch real separate operating-system processes rather
than threads. What gets exercised is the database's locking, not a particular
thread scheduler's behaviour. That distinction matters, because a thread-based test
can pass while the database-level race stays open.

Not covered: a contention benchmark at realistic load. The tests prove correctness
under conflict, not performance under pressure.

## One conversation, end to end

The mechanisms in this chapter are easier to hold onto as a sequence than as a set
of rules. Here is one conversation, followed through.

A customer is looking at an order for a navy jacket, size medium, and asks for a
refund on the voice channel. The agent works out what is eligible and proposes a
refund. That proposal is a row in a table. Nothing has left the building.

The customer starts talking over the agent. They want to exchange the jacket for a
large in red instead.

Three things happen in order, and the order is the point.

First, the audio stops and the answer being generated is cancelled, so the agent
cannot finish the refund speech it was in the middle of.

Second, the correction is recognised as a material change of intent. The
undispatched refund proposal is superseded. A consent granted against the old intent
no longer matches, because the conversation revision has moved.

Third, the agent checks eligibility and stock against fresh data and proposes the
exchange. The customer is asked to confirm the revised request, and the consent that
comes back is bound to the exchange's exact values, not the refund's.

One exchange then occurs. The inventory record, the return record and the effect
record agree with each other afterwards, and the case shows the accurate result.

Now the harder variant, and the reason this chapter exists. Suppose the refund had
already been sent before the customer changed their mind.

Then the interruption cancels the speech, and it does not cancel the refund. The
refund is out, and its outcome is unknown. The system records that. It reconciles
before offering anything else, because a second action against the same unit
before the first is resolved would be exactly the concurrency mistake this chapter
is about.

Notice that no single mechanism handled that conversation. Cancelling generation
was chapter 1. Intent revision is chapter 3. The unknown is chapter 4. The shared
entitlement is here. What makes the conversation safe is that the mechanisms were
placed in the right order, and none of them tried to do another's job.

If you are building this, that is the test worth writing first. Interrupt a refund
proposal with an exchange request, then ask what is left in the table. If a
superseded proposal is still live, or a consent still matches an intent that no
longer exists, you have found the defect before a customer did.

## What it raises

The design now has a shape. A wall, a bound consent, a third state, a second
record, and arithmetic that holds under concurrent access.

None of it has been shown to survive being interrupted. A process that dies between
reserving and dispatching leaves a held row and an operation part-way through, and
nothing argued so far says whether recovery puts the system back into a correct
state or merely a plausible one.

Which leaves a question this chapter cannot answer, because no test written so far has ever killed the process between two steps.
