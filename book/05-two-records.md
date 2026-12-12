# 5. Why keep two records of the same money?

Chapter 4 established that resolving an unknown means asking another system and
believing a particular form of answer. That only works if the other system's
record is genuinely independent of ours.

So why does the system keep two records of the same money, and what makes the
second one worth trusting?

## The first answer

The first answer is a single database. The application owns orders, payments,
refunds, entitlements and operations. Everything the system needs to know lives
in one file, with one schema, one transaction boundary, and foreign keys keeping
it consistent.

That is the right shape for most software. It fails here for a specific reason: a
system cannot detect its own error from inside its own record.

If the refund code writes the wrong row, or writes no row when it should have
written one, the only account of what happened is the account produced by the code
that was wrong. There is nothing to check it against.

This is not hypothetical. It is the normal condition of any single-database
design. The tests read the same tables the code writes, so a bug that produces
consistent-looking wrong state passes the tests.

The problem is not a bug in any particular function. It is the absence of a second
opinion.

## What the system does instead

Four separate databases.

The application database holds the customer's own records: cases, claims,
operations, entitlements, the liability ledger and the audit log.

Three more hold what the outside world did. One records payment captures and
refund effects. One records inventory, holds, exchanges and shipping. One records
tracking events and claims.

The business records live with the application because orders and payments are the
retailer's own records, and the retailer must own them. The external systems are
separate files with their own schemas, and the effects inside them are written by
the system on the other side of the boundary. Not by the gateway.

You may be wondering whether four files on one machine is a real separation. It is
not a security boundary, and nothing here pretends otherwise. The separation is
logical and it is about a different question: which code produced this record, and
can the other side disagree with it.

The contract between the two sides is two operations. One causes an effect. The
other answers whether an effect with a given key exists.

Reconciliation uses the second. It does not read a callback body and trust it, and
it does not ask the application database what it believes happened. It asks the
system that owns the effect.

### The detail that makes the separation real

The external query respects replication delay. An effect can be committed and
still not be readable, because the simulator models a moment after which a row
becomes visible. The row is in the table. Reading through the normal path returns
nothing until that moment passes.

That single detail is why chapter 4 needed two gates instead of one. A system that
checked once and found nothing would be reading a committed effect as an absent
one, and would release the liability while the money had already moved.

There is also a back door in the simulator, which reads the committed row and
ignores the replication delay. Its own documentation says what it is for:
forensics and incident work.

The gateway must never call it. A normal read path that bypasses replication is a
hazard of its own, and a stale replica read is not the same thing as looking
directly at the truth.

That prohibition is honoured in fact, not only in writing. The gateway makes no
calls to the back door. Its absence from the payment path is checkable, and it is
checked.

### What the gateway trusts

Verification is by key, and nothing else.

A callback body claiming the refund succeeded is data. A receipt is compared
against the processor's own record of what it did. If the processor has no effect
under that key, the gateway does not believe the callback.

## What is not solved

**A lying external record defeats this.** Independence detects disagreement. It
does not establish truth. If the processor's database reports an effect that did
not occur, or omits one that did, the discrepancy is invisible from here, because
there is no third source to settle it.

**The four databases share a machine.** As above, the separation is logical. An
administrator with file access can read and write all four, and chapter 12 covers
what the audit chain can and cannot detect about that.

**The contract requires the other side to answer the question.** Looking things up
by a key we generate is the enabling assumption. Many real payment APIs accept an
idempotency key when you write, and offer no equivalent query. Adopting this
design therefore requires a processor that can answer "did this key produce an
effect?" If the answer has to be inferred from a transaction listing, part of the
guarantee is already gone.

**Reconciliation is a pull.** There is no push path, and nothing notices that an
unknown has sat unresolved for too long except an operator looking at it.

## How we know

The fault-injection and conformance suites assert against the external record, not
against the application's own tables. That is what makes the tests meaningful. If
they asserted against the tables the gateway wrote, they would pass whenever the
gateway was consistently wrong.

The independent evaluator reads all four databases directly and never imports the
application. The disagreement it reports is between two records produced by
different code, which is the only kind of disagreement that tells you anything.

Not covered: a test in which the external record is corrupted or dishonest. The
simulators are trustworthy by construction, which is exactly the assumption a real
integration does not get to make.

## What it raises

Reconciliation resolves one operation at a time. It reads the external record,
compares, and decides.

Nothing so far addresses two operations arriving at the same moment. Each is
legitimate. Each is consented. Each reads a record the other has not yet changed,
and neither has done anything wrong.

Nothing so far survives two requests at once. Each resolves correctly, and together they still overdraw the customer.
