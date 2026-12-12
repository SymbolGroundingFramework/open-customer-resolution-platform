# 9. Whose judgement is this?

Chapter 8 ended with an independent verifier: a second opinion that can disagree
with the code, and cannot be talked into agreeing with it.

That covers mistakes. It does not cover the part of the system where nothing is
being checked, because a judgement is being made. Does this return fall inside the
window? Is this customer entitled to the money? What happens when a person wants to
grant something the rules do not allow?

So when the machine is not allowed to decide, who does, and what stops them being
wrong?

## The rule that is not about money

Start with the sharpest example in the policy, because it shows what these rules
are actually protecting.

A customer paid for an item with a gift card. They want a refund. The obvious
implementation refunds the money: same amount, same customer, done.

The policy says no. Restricted tender refunds to store credit, never cash.

You may be wondering why. The amount is correct. The customer is real. What is
wrong?

What is wrong is the form. A gift card is restricted tender: money that can only
be spent in one place. A refund to cash converts that restriction into unrestricted
money. The customer has not been over-refunded in the sense of getting too much.
They have been given something different from what they paid with.

That is not a rounding problem. It is the kind of thing an agent does cheerfully,
because the agent has no concept of tender form. It sees an amount and a customer
and a valid request. The rule has to live in code, and the code has to be
evaluated deterministically, because no amount of model judgement produces the
distinction.

## Rules that read state, not conversation

The policy engine is a set of pure functions. Given the same inputs it always
produces the same decision, and the decision records which version of the policy
produced it.

It never reads the session, the model's output, or anything a language model
judged. Chapter 3 quoted that as an aside about reproducibility. Here is what it
buys in practice.

The rules it encodes:

Returns and exchanges are allowed within ninety days of **delivery**, not purchase.

The form of a refund follows the original tender. The amount follows the captured
value.

An exchange consumes the unit's refundable capacity, because the customer gets
replacement merchandise and keeps possession of the returned item until it arrives.

If the replacement is cheaper, the difference is refundable, capped at what is
left.

Restricted tender refunds to store credit.

Five rules. The window runs from delivery, not from the order. A gift-card refund
goes back to credit. And the exchange rule, which is the subtle one: an exchange is
not free, because the customer ends up with goods and still has the old item.

## Why the version is in the decision

Every decision records a policy version. That is why chapter 3 checked the version
before using a consent: if the rules changed between the customer agreeing and the
action being executed, the agreement does not carry over.

The version exists because rules change. When they do, old decisions must remain
explicable. A refund approved under one version of the policy should still be
readable as approved-under-that-version, not re-judged against today's rules.

## When a person overrides the machine

There is a path that policy does not cover: a supervisor who decides a customer
deserves something the rules do not allow.

The system permits it, and the design of that permission is worth reading closely,
because it is where "insider risk" stops being a slide and becomes a set of checks.

An operator asks for a goodwill exception. The request carries an amount, a
reason, and an expiry. Three things have to be true.

The amount must be inside a limit for that role. An operator cannot grant an
unlimited exception.

The reason must exist and be long enough to be a reason. A single word is refused.

And then the request is not approved. It is pending.

## Why a supervisor cannot approve their own request

Approval requires a second person with a specific role. That check happens after
the role check, not instead of it.

The code refuses when the approver is the same person who requested.

The refusal is recorded as a distinct event, so a log reader can tell "an
unauthorised person tried to approve" from "the requester tried to approve their
own exception". Those are different incidents and they deserve different responses.

There is a second refusal: an approver from a different tenant. A goodwill
exception in one customer's tenant cannot be approved from another.

And a third: the approval expires. An exception that sat pending overnight cannot
be applied the next morning by whoever wanders past it.

You may be wondering what stops a supervisor from simply asking a colleague to
approve. Nothing in the code stops that. Separation of duties prevents the obvious
version of the attack, where one person is both halves of the control. It does not
prevent two people agreeing to something they should not. That requires
attention and audit, not code, and the audit trail is how you find it afterwards.

## What is not solved

**The list of rules is retail's, not yours.** Each of the five needs replacing for
another business. The shape, a versioned pure function over explicit state, is the
reusable part.

**The goodwill limits belong to a policy document, not the code.** A limit change is
a deployment. A better system would read limits from the same versioned policy the
rest of the rules live in.

**Separation of duties assumes honest people.** It bounds what one compromised
account can do. It does not detect collusion, and it will not notice a supervisor
who has learned to phrase requests so the right colleague keeps approving them.

**The audit record is only as good as the review.** Every one of these refusals
writes an event. Nobody is watching them unless somebody is watching them.

## How we know

The operator flow has a protected test covering the self-approval refusal, which
asserts the specific refusal rather than a generic failure.

The policy rules are exercised through the scenarios that depend on them: a
gift-card refund, an exchange reducing what is left, a cheaper replacement
producing a residual refund.

Not covered: a test that enumerates every combination of policy inputs. The rules
are tested by case, not exhaustively.

## What it raises

Everything so far assumes the conversation starts at the portal. But a customer can
arrive from a partner chatbot, mid-topic, with an identity claim and a transcript
the partner wrote.

That input is the most useful thing in the system and the most hostile.

None of it covers the customer who never arrives at your door at all.
