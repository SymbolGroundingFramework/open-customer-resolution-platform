# 6. What happens when two refunds arrive together?

Every mechanism so far handles one operation at a time. Consent is checked per
request. Reconciliation resolves one unknown. Verification reads one external
key. None of it has addressed two legitimate requests arriving at the same
moment, each reading a record the other has not yet changed.

So what happens when two refunds arrive together?

## The first answer

The first answer is a balance check. Before refunding, read how much the customer
has left to be refunded. If the requested amount fits, proceed. Wrap it in a
transaction and let the database keep you safe.

This fails at the read rather than the write, which is why it is easy to miss.
Both requests read the same basis. Neither has written anything yet, so both see
enough capacity, and both proceed. If the whole check-and-write happens inside a
single serialised transaction, only one of them can succeed, and the database
does keep you safe. But that requires the check and the write to be in the same
transaction and the isolation to actually serialise them. Split the check from
the write, or run at a level where both transactions see the pre-write state, and
both refunds land.

The failure is invisible in tests that submit one request at a time, which is
every test a developer writes first. It only appears under concurrency, and by
then it appears in production.

## What the system does instead

Three layers, each addressing a different part of the problem.

### A refundable basis, not a balance

`monetary_basis` computes what is still available as the unit's capacity minus
what is held minus what is ambiguous.

The subtle part is why held and ambiguous are subtracted at all, and the
docstring says it directly. `refundable_capacity_minor` is decremented exactly
once, at the moment a liability becomes COMMITTED. So the capacity figure already
reflects verified outflow. A reservation in HELD has not consumed it yet, which
means subtracting held is not double-counting; it is the only way the in-flight
reservation is accounted for.

Ambiguous has to be subtracted for a different reason. An operation sitting in
OUTCOME_UNKNOWN has a reservation in the AMBIGUOUS state, and that money might
already be gone. Not subtracting it would let a second refund proceed against
capacity that the first one may have consumed. This is the one most
implementations miss, and it is where chapter 4 and chapter 6 meet: the third
state only pays off because the arithmetic treats it as real.

### Reserve before effect

`reserve` inserts a liability row in state HELD, then performs a compare-and-swap
on the entitlement's version:

    UPDATE entitlements SET version = version + 1, updated_at=?
     WHERE entitlement_id=? AND version=?

If the row count is not exactly one, another writer moved the version first. The
code raises `Conflict`, and its docstring says what the caller must do: re-evaluate,
not retry blind. The distinction is not pedantic. A blind retry re-reads the same
stale basis and reserves against a number that has changed, which is how a retry
loop turns into an over-refund.

### Serialise the critical section

Every mutating section runs under an immediate transaction, taking the write lock
at the start rather than at the first write. That removes the window where two
transactions both read and only later contend.

## The lifecycle that keeps the arithmetic honest

The reservation states are constrained by a transition table rather than being
free-form strings: HELD can become AMBIGUOUS, COMMITTED or RELEASED. AMBIGUOUS can
become COMMITTED or RELEASED. COMMITTED and RELEASED are terminal.

The rule written into that table is the one worth carrying: no transition is ever
allowed to reduce recorded outflow without proof. Money does not un-spend itself
because a timer fired or a retry arrived. It moves from held to committed when the
effect is verified, and from held or ambiguous to released only on the terms
chapter 4 described.

## What is not solved

**The conflict response needs handling upstream.** `Conflict` is a signal to
re-evaluate. An agent loop that treats it as a transient error and retries
immediately will spin rather than resolve. The mechanism is correct and the
integration around it has to be written correctly too.

**The lock is local.** An immediate transaction serialises writers within one
database file. It is not a distributed transaction and it does nothing across the
processor boundary. Concurrency between the application and the external processor
is handled by idempotency keys, which is a different mechanism with different
failure modes.

**The arithmetic is retail-shaped.** One entitlement, a capacity that shrinks,
merchandise consuming cash capacity. That model is specific to this domain. Chapter
14 is about what happens when you try to reuse the gateway for something else.

**Contention is not characterised.** Taking the write lock on every mutation makes
correctness easier and throughput worse. There is no benchmark here showing where
that trade becomes unacceptable for a given load, and a book that reported one
without running it would be inventing a number.

## How we know

The five-refund protected scenario repeatedly attempts refunds against a single
entitlement and asserts that the total leaving never exceeds what was paid. The
independent evaluator checks the same invariant from outside.

The wide-concurrency tests use real separate OS processes rather than threads, so
what is exercised is SQLite's locking rather than a particular thread scheduler's
behaviour. That distinction matters, because thread-based tests can pass while the
database-level race remains open.

Not covered: a contention benchmark at realistic load. The tests prove correctness
under conflict, not performance under pressure.

## What it raises

The design now has a shape. A wall, a bound consent, a third state, a second
record, and arithmetic that holds under concurrent access.

None of it has been shown to survive being interrupted. A process that dies
between reserving and dispatching leaves a held row and an operation in a
non-terminal phase, and nothing argued so far says whether recovery puts the
system back into a correct state or merely a plausible one.

How do you test a failure you cannot reliably cause?
