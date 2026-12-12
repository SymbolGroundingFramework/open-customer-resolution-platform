# 5. Why keep two records of the same money?

Chapter 4 established that resolving an unknown means asking another system and
believing a particular form of answer. That only works if the other system's
record is genuinely independent of ours.

So why does the system keep two records of the same money, and what makes the
second one worth trusting?

## The first answer

The first answer is a single database. The application owns orders, payments,
refunds, entitlements and operations. Everything the system needs to know lives
in one file with one schema, one transaction boundary and foreign keys keeping it
consistent.

This is the right shape for most software, and it fails here for a specific
reason: a system cannot detect its own error from inside its own record.

If the refund code writes the wrong row, or writes no row when it should have
written one, the only account of what happened is the account produced by the
code that was wrong. There is nothing to check it against. This is not
hypothetical; it is the normal condition of any single-database design. The
tests read the same tables the code writes, so a bug that produces
consistent-looking wrong state passes the tests.

The problem is not a bug in any particular function. It is the absence of a
second opinion.

## What the system does instead

Four separate databases.

`ocrp.sqlite` holds the application: cases, claims, operations, entitlements, the
liability ledger and the audit log. `processor.sqlite` holds payment capture and
refund effects. `warehouse.sqlite` holds inventory, holds, exchanges and shipping.
`carrier.sqlite` holds tracking events and claims.

The business mirror lives in the application database, because orders and
payments are the retailer's own records and the retailer must own them. The
external systems are separate files with their own schemas, and the effects
inside them are written by the simulator on the other side of the boundary, not
by the gateway.

The contract between the two sides is two functions. `execute(operation_key,
idempotency_key, payload)` causes an effect. `query_by_operation_key(operation_key)`
answers whether one exists.

Reconciliation uses the second. It does not read a callback body and trust it,
and it does not ask the application database what it believes happened. It asks
the system that owns the effect.

### The detail that makes the separation real

The simulator's query honours replication visibility. An effect can be committed
and still not be readable, because the simulator models a `visible_after` time: a
row exists in the table, and `query_by_operation_key` returns `None` for it until
that moment passes.

That single detail is why chapter 4 needed two gates rather than one. A system
that checked once and found nothing would be reading a committed effect as an
absent one, and would release the liability while the money had already moved.

The simulator also exposes `peek_raw`, which reads the committed row and ignores
replication visibility entirely. Its docstring says what it is for: forensics and
incident tooling. The gateway must never call it, because a normal read path that
bypasses replication is a hazard of its own, and the honest reading of a stale
replica is not the same as a direct read of the truth.

The prohibition is honoured in fact rather than merely written down. The gateway
makes no calls to `peek_raw`. Its absence from the payment path is checkable, and
it is checked here.

### What the gateway trusts

Verification is by operation key, and nothing else. A callback body that says the
refund succeeded is data. A receipt is compared against the processor's own
record of what it did. If the processor has no effect under that key, the gateway
does not believe the callback.

## What is not solved

**A lying external record defeats this.** Independence detects disagreement. It
does not establish truth. If the processor's database reports an effect that did
not occur, or omits one that did, the discrepancy is invisible from here, because
there is no third source to arbitrate.

**The four databases are SQLite files on one host.** The separation is logical,
not a security boundary. An administrator with filesystem access can read and
write all four. Nothing about this design prevents that, and chapter 10 covers
what the audit chain can and cannot detect.

**The contract requires the external system to answer the question.** Lookup by a
key we generate is the enabling assumption. Many real payment APIs accept an
idempotency key on writes but offer no equivalent query, which means adopting
this design requires a processor that can answer "did this key produce an
effect?" If the answer has to be inferred from a transaction listing, some of the
guarantee is already gone.

**Reconciliation is a pull.** There is no push path, and no mechanism to notice
that an unknown has been unresolved for too long other than an operator looking
at it. Chapter 12 discusses budgets, but not this particular staleness.

## How we know

The fault-injection and conformance suites assert against the simulator's
`list_effects`, not against the application's own tables. That is the property
making the tests meaningful: if they asserted against the tables the gateway
wrote, they would pass whenever the gateway was consistently wrong.

The independent evaluator reads all four databases directly, and never imports the
application. The disagreement it reports is between two records produced by
different code, which is the only kind of disagreement that tells you anything.

Not covered: a test in which the processor's record is corrupted or dishonest. The
simulators are trustworthy by construction, which is exactly the assumption a real
integration does not get to make.

## What it raises

Reconciliation resolves one operation at a time. It reads the external record,
compares, and decides.

Nothing so far addresses two operations arriving at the same moment. Each is
legitimate. Each is consented. Each reads a record that the other has not yet
changed, and neither has done anything wrong.

What happens when two refunds arrive together?
