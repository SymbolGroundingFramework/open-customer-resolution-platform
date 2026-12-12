# 3. What did the customer actually agree to?

Chapter 2 put a wall between the model and every business effect. But a wall that
lets well-formed proposals through has no opinion about whether the customer
wanted this particular one. A refund proposal can be perfectly shaped and
completely unwanted.

So how does the system know that an agreement covers the specific thing about to
happen, rather than something approximately like it?

## The first answer

The obvious design is a consent flag. When the customer agrees, record it. A
boolean, a timestamp, maybe a row saying the customer consented to a refund.
Before executing, check the flag.

The problem is that a consent record with no payload attached is permission to do
approximately the thing discussed.

Consider what the two sides actually say to each other. The agent describes a
refund of a particular amount for a particular item. The customer says yes. Then
the execution path builds its payload: an item reference, an amount, a reason.

If consent was recorded merely as "agreed", that record is satisfied by anything
the execution path produces. The amount can be wrong. It can be the wrong item. It
can be a different destination. The record knows none of this, because it was
never told what it was agreeing to.

There is a second failure, worse because it survives even when the first is fixed.
A record meaning "the customer agreed to a refund" can be reused. They agree once,
the first refund consumes the agreement, and a later refund uses the same record.
The record was true when made. It still looks true when reused.

## What the system does instead

Consent is bound to a canonical fingerprint of the exact request, and checked
against eight conditions before it is used up. The conditions are worth walking
through, because each closes a specific way an agreement can be meaningfully
wrong.

In the order the code checks them:

1. **The agreement exists at all.** Otherwise it is refused as not found.

2. **It has not already been used.** If it was used, the refusal says so
   specifically, because a replay is a signal worth seeing. If it is in some other
   state, the refusal is a general inactive one.

3. **It has not expired.** An expired agreement is marked expired rather than
   merely refused, so the record shows why.

4. **It belongs to this person.** A consent granted to one customer cannot be used
   by another.

5. **It belongs to this account.** The same check one level out.

6. **It is for this kind of action.** A consent for a refund does not authorise an
   exchange.

7. **It matches this point in the conversation.** More on this below; it is the
   condition most often left out.

8. **It matches this version of the policy.** If the rules changed between the
   agreement and the execution, the agreement does not carry over.

Then comes the fingerprint itself. The stored fingerprint is compared against one
computed from the request being executed, using a constant-time comparison. A
mismatch is refused with a message that says what kind of difference it found
without printing the value.

Four of those deserve a comment.

**The replay distinction matters at three in the morning.** A refused replay means
something tried to use an agreement twice, which is worth investigating. An
inactive consent usually means a customer changed their mind. Collapsing both into
"invalid consent" throws away the difference between a customer and an incident.

**The conversation-position check is the one people forget.** Consent is granted
against a specific moment in the conversation. If the customer adds a detail, or
changes a quantity, the conversation has moved on and the old agreement stops
matching. That is correct. They agreed to the situation as it stood, and it is no
longer that situation.

**The policy-version check covers a change the customer had no part in.** If the
rules governing refunds changed between the agreement and the execution, the
agreement does not carry over. That is conservative, and conservative is the right
direction to be wrong in.

**The window is ten minutes.** It is a tradeoff rather than a guarantee, and the
reasons are in the section below.

Using an agreement up is a conditional write inside the gateway's transaction. It
only succeeds if the row is still unused, and then the code checks that exactly one
row changed. If none changed, another execution got there first, and that is
refused as a race. Because this happens in the same transaction as the reservation,
an agreement cannot be spent by an execution that then fails to reserve.

### Why the fingerprint is over a tidied-up form

The fingerprint is not computed over the request exactly as submitted. It is
computed over a tidied version that sorts the fields, drops empty ones, and coerces
the quantity and amount fields to whole numbers.

That tidying function is six lines, and it carries real weight. It has to be a pure
function of its inputs: no clock, no database, no randomness. If it were not, the
same request could fingerprint differently on two calls, and a genuine agreement
would silently stop matching.

The failure runs in both directions, and both are bad.

If tidying lets two different requests collapse to the same form, the fingerprint
stops binding. Consent for one thing would authorise another.

If tidying is unstable, if one intent can be written two ways and fingerprints
differently, then the customer's real agreement fails to match and the happy path
breaks.

Securing a system and breaking it look similar from inside that function. That is
why it is worth being small, pure, and boring.

## What is not solved

**Consent proves action, not understanding.** A customer can confirm a refund they
misread. The system knows they operated a control bound to these exact values. It
does not know they understood the consequences.

**Ten minutes is a tradeoff.** A long conversation with a slow confirmation will
expire and the customer must be asked again. Making the window longer weakens the
link between the agreement and the current situation. Making it shorter produces
more re-asks. No setting is right for every case.

**A constant-time comparison is not payload correctness.** It stops the comparison
leaking information through timing. It says nothing about whether the amount shown
to the customer was right when they saw it. That is a display problem, and chapter
13 has a real defect in exactly that area.

**Voice cannot supply consent at all.** A spoken yes cannot be bound to a
fingerprint of exact values, because a spoken sentence is not a set of values. The
answer here is structural. Voice can ask for a confirmation control to be shown,
and the record is created when the customer acts on it.

That has a cost, and it is worth naming. A customer on a voice channel must
complete an on-screen confirmation before anything involving money happens. The
design accepts that friction rather than accepting a spoken agreement.

You may be wondering whether that is an accessibility problem. It is. The system
chose safety over convenience, and it did not solve the convenience. A customer
who cannot use a screen has no path to a money-moving action in this design, and
that is a limitation rather than a design feature.

## How we know

Consent replay has a protected test working at the level of the gateway and the
consent record, isolated from policy state. A fully stepped-up principal grants one
consent, and a second use of it is refused.

Payload substitution and wrong-principal cases are also tested.

Two refusal reasons are asserted by name in the suite: the replay refusal and the
changed-payload refusal.

One is implemented and reachable but has no test asserting it by name: the
stale-conversation refusal. That is a real gap in coverage rather than a rhetorical
one, and it is stated here rather than left for you to discover.

What is not tested at all is that the fingerprint cannot be forged. That rests on
the strength of the hash function, which is cited rather than demonstrated. A book
claiming to have tested it would be lying.

## What it raises

Consent covers the request. It says nothing about what happens next.

The agreement has just been spent. The fingerprint is now tied to a request whose
fate nobody knows yet, and the customer cannot simply be asked again without a fresh
record.

Every state the system has, at this point, is either success or failure. It has no
third option to write down.
