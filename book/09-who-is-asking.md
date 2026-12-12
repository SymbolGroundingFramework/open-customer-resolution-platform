# 9. Who is this, and what are they allowed to do?

Chapter 8 ended by asking what the code gets wrong anyway. Before getting to
that, there is a question the book has skipped and cannot keep skipping: every
chapter so far has assumed a customer, a principal and an account, without saying
where any of them came from.

So who is asking, and what are they allowed to do?

## The first answer

The first answer is a session. The user logs in, gets a session token, and every
request carrying that token is treated as that user. Authorization is a role
check: does this user have the customer role.

It fails in a specific way for this system. A role check answers "what kind of
account is this?" and the question that matters is "what has this session proven,
recently, about the person holding it?" Those are different questions, and a
single logged-in flag collapses them.

The collapse is where most of the damage happens. A session stolen from a phone
yesterday is a valid session today. A session on a device the customer no longer
has is valid until it expires. Treating "authenticated" as one state means every
authenticated request carries full authority, so the only defence left is
guessing whether a session looks suspicious.

## What the system does instead

Three states of assurance, and a rule about which state can do what.

### Assurance levels

A session carries an assurance level. An ordinary login establishes L2. A login
from a device flagged as compromised is deliberately still accepted, so the
customer is not locked out, but the session is capped at L1 and cannot authorise
money. Passing a separate step-up challenge raises the session to L3.

The direction is what matters. A suspicious credential does not block the
customer; it *lowers* what the session can do. That is the opposite of an
allow-list and the right shape for this problem, because locking people out of
their own account is a security failure too.

Money-moving actions require L3. Not "L3 or a plausible session", not "L3 unless
the customer seems trustworthy". L3, checked at the point of use.

### Step-up on a separate channel

Step-up is requested, and the challenge is created with a method that the code
names `OUT_OF_BAND_UI`. The proof is a value derived from the challenge id, and
the code comment states the rule: the proof itself never travels through the
voice or transcript channel.

Satisfying a challenge sets a timestamp on the session, and from then on the
session reports L3. The step-up has a shorter lifetime than the session itself,
so a session that has been open for hours does not carry money authority from an
approval given at login.

### Revocation and what it does not do

Revoking a session sets its state to REVOKED, blocks new work, and records why.
It does not erase an effect that may already have been dispatched. That case stays
unknown until reconciliation resolves it, which is chapter 4 again: revocation
stops the future, and it cannot un-happen the past.

### Delegation and ownership

Ownership is resolved server-side from session to account to delegation. It is
never inferred from what the caller says, and never from voice, caller id, order
details or knowledge-based answers. The identity module has no fallback of that
kind at all, which is a stronger statement than having one that is usually
disabled.

Delegation has to be active, unexpired and scope-covering. A delegation that
covers shipping enquiries does not cover refunds, and expiry is checked rather
than assumed.

## What is not solved

**The identity provider is a mock.** This is a modelled login with synthetic
customers and a synthetic directory. WebAuthn and passkeys are named as a target
adapter in the threat model and are not implemented. Any claim about
phishing-resistant authentication in this system is a claim about the shape of
the interface, not about the mechanism.

**Assurance levels are only as good as the signals feeding them.** The system
knows a device was flagged. It does not know why, and it has no opinion about
whether the flag was right.

**L1 sessions can still read.** The cap limits what a weak session can cause, not
what it can see. A stolen session at L1 can still read the customer's order
history, which is itself a privacy loss.

**Step-up proof derivation is a synthetic mechanism.** The proof is a hash of the
challenge id, which is not a real out-of-band confirmation. What the code
demonstrates is the control flow: challenge, separate channel, expiry, session
upgrade. The proof itself would be replaced entirely in production.

## How we know

Identity and step-up behaviour is covered by a protected security test, and the
threat model maps account takeover to a test that asserts a compromised credential
caps at L1 and that money needs L3.

The "no fallback" property is checkable by reading the module: there is no
function that accepts a spoken name, an order number or a knowledge answer as
identity.

Not covered: any test against a real identity provider, because there is not one.

## What it raises

Identity establishes who is asking. It does not say what the system believes about
their situation: what they were told, what they claim, what has been checked, and
how old any of it is.

A customer can arrive with an identity assertion, a conversation transcript, and a
set of claims about their order, and the system has to decide which of those facts
it may rely on.

What does the system know, and how does it know it?
