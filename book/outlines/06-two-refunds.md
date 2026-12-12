# Chapter 6 outline -- What happens when two refunds arrive together?

## The question

Every mechanism so far handles one operation at a time. Consent is per-request,
reconciliation resolves one unknown, verification reads one external key. Nothing
has addressed two legitimate requests arriving at the same moment, each reading a
record the other has not yet changed.

So what happens when two refunds arrive together?

## The first answer, and why it fails

The first answer is a balance check. Before refunding, read the customer's
remaining refundable amount; if the requested amount fits, proceed. Do it inside
a transaction and the database will keep you safe.

It fails at the read, not the write. Both requests read the same basis. Both see
enough capacity, because neither has written anything yet. Both proceed. If the
balance check and the write are in the same transaction and that transaction is
serialised, only one survives; but a naive implementation splits the check from
the write, or uses a read-committed isolation level where both transactions see
the pre-write state.

The failure is invisible in tests using one request at a time, which is every
test a developer writes first.

## What the system does instead

Three layers, and they address different failures.

**A refundable basis, not a balance.** `monetary_basis` computes the remaining
amount as capacity minus what is HELD minus what is AMBIGUOUS. The docstring
explains the subtle part: `refundable_capacity_minor` is decremented exactly once,
at the moment a liability becomes COMMITTED, so it already reflects verified
outflow. A HELD reservation has not consumed it yet, which is why HELD must be
netted explicitly. AMBIGUOUS -- an operation in OUTCOME_UNKNOWN -- must be netted
too, and that is the part most implementations miss.

The consequence: an unresolved operation keeps consuming capacity. Two requests
cannot both be refunded while the first is still unknown.

**Reserve before effect.** `reserve` inserts a liability row in state HELD, then
performs a compare-and-swap on `entitlements.version`:

    UPDATE entitlements SET version = version + 1, updated_at=?
     WHERE entitlement_id=? AND version=?

If the row count is not exactly one, another writer moved the version first and
the decision is invalid. The code raises `Conflict`, with a docstring that says
the caller must re-evaluate rather than retry blind. That distinction matters: a
blind retry re-reads a basis that has changed, and would reserve against a stale
number.

**Serialise the whole critical section.** Every mutating section runs under
`BEGIN IMMEDIATE`, which takes the write lock at transaction start rather than at
first write. That removes the window in which two transactions both read and only
later try to write.

## What is not solved

- The conflict response is a re-evaluation, which means the caller must be
  written to handle it. An agent loop that treats `Conflict` as a transient error
  and retries immediately will produce a loop rather than a refund.
- `BEGIN IMMEDIATE` serialises writers within one database file. It is not a
  distributed transaction, and it does nothing across the processor boundary.
  Concurrency between the application and the external processor is handled by
  idempotency keys, not by this mechanism.
- The arithmetic assumes a single unit of capacity per entitlement. Partial
  refunds and merchandise consumption (exchanges reducing refundable capacity)
  are modelled, but the model is retail-specific and has to be rebuilt for
  another domain. Chapter 14 is about exactly this.
- Contention performance is not characterised. Running the write lock on every
  mutation makes correctness easier and throughput worse, and there is no
  benchmark here showing where that trade becomes unacceptable.

## How we know

- The FIVE-REFUND-001 protected scenario attempts repeated refunds against one
  entitlement and asserts that the sum of what leaves never exceeds what was
  paid, with the oracle verifying independently.
- Wide-concurrency tests use real separate OS processes rather than threads, so
  the test exercises SQLite's locking rather than a thread scheduler.
- Not covered: a benchmark of contention at realistic load. The tests prove
  correctness under conflict, not performance under pressure.

## What it raises

The design now has a shape: a wall, a bound consent, a third state, a second
record, and an arithmetic that holds under concurrency.

None of that has been shown to survive being interrupted. A process that dies
between reserving and dispatching leaves a HELD row and an operation in a
non-terminal phase, and no argument so far says whether recovery puts the system
back into a correct state.

How do you test a failure you cannot reliably cause?

## Notes for drafting

- The `monetary_basis` docstring is the centrepiece. Quote it.
- Distinguish clearly: balance check vs. basis-minus-blocking-states.
- Do not claim performance characteristics; say explicitly that they are not
  characterised.
- Length target ~6 pages.
