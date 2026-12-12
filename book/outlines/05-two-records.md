# Chapter 5 outline -- Why keep two records of the same money?

## The question

Chapter 4 established that resolving an unknown means asking another system and
believing a particular form of answer. That only works if the other system's
record is genuinely independent of ours. So why does the system keep two records
of the same money, and what makes the second one trustworthy?

## The first answer, and why it fails

The first answer is a single database. The application owns orders, payments,
refunds, entitlements and operations, and everything it needs to know is in
there. One schema, one transaction, foreign keys, no reconciliation.

It fails because a system cannot detect its own error from inside its own record.
If the refund code writes the wrong row, or writes no row when it should have,
the only account of what happened is the one produced by the faulty code. There
is nothing to compare against. Consider the verification tests: they read the
same tables the code wrote, so a bug that produces consistent-looking wrong
state passes.

The failure is not a bug in any particular function. It is the absence of a
second opinion.

## What the system does instead

Four separate databases, deliberately.

- `ocrp.sqlite` -- the application: cases, claims, operations, entitlements,
  ledger, audit.
- `processor.sqlite` -- payment capture and refund effects.
- `warehouse.sqlite` -- inventory, holds, exchanges, shipping.
- `carrier.sqlite` -- tracking events and claims.

The business mirror lives in the application database because those are the
retailer's own records. The external systems are separate files with their own
schemas, and the effects inside them are written by the simulator, not by the
gateway.

The contract between them: `execute(operation_key, idempotency_key, payload)`
causes an effect, and `query_by_operation_key(operation_key)` answers whether one
exists. Reconciliation uses the second. It never infers from a callback body, and
it never asks the application database what it thinks happened.

**The replication-lag detail is worth its own paragraph.** The simulator's query
honours a `visible_after` column: a committed effect that is not yet readable
returns `None`. That is the honest model of eventual consistency, and it is
exactly the case where a single negative read would cause a double refund. This
is why chapter 4 needed two gates rather than one.

**The forensic escape hatch.** The simulator also exposes `peek_raw`, which reads
the committed row ignoring replication visibility. Its docstring says what it is
for: forensics and incident tooling only. The gateway must never call it, because
bypassing replication on a normal read path is its own hazard. The distinction
between "an operator investigating an incident" and "the payment path making a
decision" is enforced by documentation rather than by code, and that is worth
admitting.

**What the gateway trusts.** Verification is by operation key only. A callback
body saying "success" is data, not proof; a receipt is compared against the
processor's own record.

## What is not solved

- If the processor's database lies, or its simulator is later swapped for an API
  that reports incorrectly, nothing here detects it. Independence detects
  disagreement; it does not establish truth.
- The four databases are SQLite files on one host. A host administrator can read
  and write all of them. The separation is logical, not a security boundary.
- The operation-key contract requires the external system to support lookup by a
  key we generate. Many real payment APIs support idempotency keys for writes but
  offer no equivalent query, which means adopting this design requires a processor
  that can answer the question.
- Reconciliation is a pull. There is no push path, and no mechanism to notice that
  an unknown has been sitting unresolved for too long other than an operator
  looking.

## How we know

- The fault-injection and conformance suites assert against the simulator's
  `list_effects`, not against the application's own tables, which is the property
  that makes the tests meaningful.
- The evaluator reads all four databases directly and never imports the
  application, so the disagreement it reports is between two independently
  produced records.
- Not covered: a test where the processor's record is corrupted or dishonest. The
  simulators are trustworthy by construction.

## What it raises

Reconciliation resolves one operation at a time, reading the external record and
comparing. Nothing so far addresses two operations arriving at the same moment,
each individually legitimate, each reading a record that the other has not yet
changed.

What happens when two refunds arrive together?

## Notes for drafting

- Do not overstate "four databases = isolation". Say plainly that it is logical
  separation on one host.
- The `visible_after` / `peek_raw` pair is the best concrete material here; use it.
- Avoid claiming the system is more secure because of the split.
- Length target ~6 pages.
