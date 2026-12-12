# 10. What does the system know, and how does it know it?

Chapter 9 established who is asking. It said nothing about what the system believes
about that person's situation: what they were told, what they claim, what has been
checked, and how old any of it is.

So what does the system know, and how does it know it?

## The first answer

The first answer is a notes field. When something is learned, append it to a
running record: the customer says the zipper broke, the refund is pending, the
address changed.

It fails because a notes field has no notion of *who said it* or *when the saying
expired*. The agent's summary, the customer's claim, and a verified fact from the
payment processor all end up as sentences in the same list, and everything
downstream treats them as equally true.

The failure is quiet. Nothing breaks. The system simply acts on a mixture of
evidence and hearsay without distinguishing them.

## What the system does instead

### Claims with a status

Facts about a case are stored as claims, and every claim has a status drawn from a
fixed set: `VERIFIED`, `REPORTED`, `INFERRED`, `CONFLICTED`.

Each claim also carries provenance and a source reference. An imported partner
conversation produces `REPORTED` claims with provenance identifying the integration
that supplied them, and a reference to the source conversation. A claim the agent
derived is `INFERRED`. Nothing in the system promotes a claim's status because it
sounded convincing.

`CONFLICTED` is a first-class status rather than an error. Two claims saying
different things about the same subject is a legitimate state for the system to be
in, and representing it explicitly means downstream code can see the disagreement
instead of silently receiving whichever claim was written last.

The status is validated at write time: the insert rejects any status outside the
four, so a caller cannot invent `PROBABLY_TRUE` and have it stored.

### Obligations that outlive the conversation

Some promises are not actions. "We will email you when the replacement ships" is a
commitment with no immediate effect and a future delivery.

Obligations are durable rows with retry accounting. The module states its
guarantees plainly: a crash or restart loses nothing, every attempt is recorded,
escalation happens at a maximum attempt count, and a notification is only ever sent
against a verified destination and consent. The last one is the important one,
because it means the agent cannot promise a callback before the obligation row
exists.

There is also an explicit statement about what the worker will not do: it never
reports success for a message it did not actually deliver.

### An audit log that states its own limit

Every state transition is appended to an audit log with a correlation id. The log
is append-only, enforced by database triggers rather than by convention, and
hash-chained: each event carries its previous event's hash, so deleting or editing
a middle event breaks the chain when it is re-walked.

The module's docstring then says the thing most systems leave out, and it is worth
quoting because it is the model for how the rest of this book tries to state
limits:

> Honest limitation: a local administrator who can write the SQLite file can also
> recompute the whole chain. Hash chaining proves *consistency*, not
> non-repudiation.

That is exactly right, and it is a sentence a lot of systems avoid writing. A
verification function that detects accidental corruption and naive tampering is
genuinely useful. It is not a defence against someone with write access and
motivation, and calling it one would be the central overstatement in any product
description of this design.

## What is not solved

**An administrator can rewrite history.** As stated above. The chain detects
casual tampering and nothing else.

**Claim freshness is a field, not an expiry mechanism.** Claims carry freshness
information; nothing forces a stale claim to be re-checked before it is used. A
policy decision made from a claim about stock, an address or a return window is only
as good as the last time that claim was verified, and the system records when that
was rather than refusing to act after a threshold.

**Conflicted claims do not block actions by themselves.** The status exists so the
disagreement is representable. What happens next is decided by the policy
evaluation, and a system that ignores `CONFLICTED` when reading claims would lose
the benefit silently.

**The obligation worker is restart-safe, not exactly-once.** An attempt is recorded,
so a crash in the middle of a delivery attempt leaves a record that the attempt
happened. Whether the recipient received the message cannot be determined from
here.

## How we know

The claim statuses are constrained at write time and exercised by the case tests.
Provenance and source references are asserted in the integration handoff suite,
which checks that imported conversation lands as `REPORTED` with the right
provenance rather than as verified fact.

The audit chain's tamper detection is covered, and the module states its own
boundary rather than requiring the reader to work it out.

Not covered: a test for an administrator recomputing the chain. The limitation is
documented as an accepted residual risk rather than defended against.

## What it raises

Everything so far assumes the customer arrived through the portal. But a customer
can arrive from somewhere else entirely: a partner chatbot hands the conversation
over, mid-topic, with an identity claim attached and a transcript full of text the
partner wrote.

That input is interesting because it is simultaneously the most useful thing in the
system and the most hostile.

What happens when a partner starts the conversation?
