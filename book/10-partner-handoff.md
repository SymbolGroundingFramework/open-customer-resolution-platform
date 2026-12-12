# 10. What happens when a partner starts the conversation?

Chapter 9 ended with the rules, and with the people allowed to override them. Both
of those assume the customer arrived through your own portal.

But a customer can arrive from somewhere else entirely. A partner chatbot hands the
conversation over, mid-topic, with an identity claim attached and a transcript full
of text the partner wrote.

That input is the most useful thing in the system and the most hostile, which is
exactly why it needs its own chapter.

## The first answer

The first answer is a redirect. The partner passes a session token or a URL with a
customer id in it, and the support system picks up where the chatbot left off.

It fails on three counts at once.

A URL with a customer id is an authorization token that anyone can guess or
change. A session token minted by the partner does not prove the customer exists,
let alone that they are who the partner says. And the conversation transcript, if
it is passed along, is text from a system outside your control being fed into
yours as though it were fact.

## What the system does instead

Three separations, and the first one is the design.

### The signature covers the whole request

Partner requests are signed over the request itself, not over something beside it.
What gets hashed is the timestamp, the nonce, the method, the path, and a hash of the
body, joined in that order and signed as one unit.

The server recomputes that from the bytes it received, at the moment it receives
them.

The consequence is worth spelling out, because it is the whole point. A proxy in the
middle cannot alter the body without breaking the signature, because the body's own
hash is part of what was signed. A request cannot be replayed with an old timestamp
and nonce, because freshness is part of what was signed too.

The timestamp window is five minutes in either direction. A request outside it is
refused outright rather than accepted with a warning.

Nonces are single-use. Replaying a signed request therefore fails on the nonce
rather than on the signature. That distinction matters operationally: it lets an
operator tell the difference between a partner retrying because a response was lost,
and an attacker replaying a captured request.

### The proof is single-use and not a credential

A successful handoff produces a launch token, and the response tells the browser
where to go. That token is what claims the handoff.

Two properties matter more than the mechanism.

First, only the hash of that token is stored. The system never keeps a usable copy
of a credential it issued, which means a database read does not produce something
that can be replayed.

Second, consumption is atomic. The redemption path updates the row only if it has
not been consumed, and a concurrent double-redemption results in exactly one
success. A launch token is single-use in a way a test can attempt to violate and
observe failing.

The token is also not a business credential. Using it against another API does not
work, and it can never carry money authority. It claims a handoff; nothing else.

### Imported conversation is data with provenance

The partner's transcript lands as reported claims. Each carries provenance
identifying which integration supplied it, and a reference back to the partner's
conversation.

Reported means reported, and it carries no authority. A
line in the imported transcript saying the refund was already approved is a
reported claim from a partner. It is not a verified fact, it is not a consent, and
it does not cause an effect. The authorization lane and the data lane run in
parallel and do not touch.

This is the separation worth naming plainly: a compromised partner signing key
yields reported claims. It does not yield effects.

### Identity assertion, with a fallback

If the handoff carries an identity assertion from the configured identity provider,
redemption can verify it, and the result is a restricted session at the lower
assurance level, scoped to that identity.

If it does not, the response says authentication is required, and the browser
continues through a normal login.

An invalid assertion fails the handoff closed rather than degrading quietly.

You may be wondering whether all of this is necessary for a chatbot handover. It is
worth asking, because the setup looks heavy for the feature.

The answer is that a handover is the one moment where another company's text enters
your system carrying an implication of authority. Everything after it - the consent,
the refund, the case - depends on that moment having been narrow. If the handoff is
loose, nothing downstream can be strict.

## What is not solved

**The demo secret is derived, not issued.** The demo partner secret is computed from
the data directory so the demo chatbot and the server agree without a secrets file.
The documentation says what a real deployment does instead: per-client secrets from
a secrets manager, rotated. In this system the secret sits as a plaintext row, which
makes the local database the trust anchor.

**The identity provider is a mock.** Verification checks an issuer, a nonproduction
flag, expiry and tenant. That is the shape of an identity assertion exchange, not a
real federation.

**The rate limit is per client, not per customer.** A partner with a valid key can
submit many handoffs for many people. The budget constrains volume, not intent.

**Transcript import is bounded but not proven harmless.** Length caps and a
content scan for credential-shaped strings are applied. The structural defence is
that imported text is data; the scan is defence in depth, and the system's threat
model records prompt injection as advisory-detected rather than prevented by
detection.

## How we know

The integration contract has a protected suite covering the flow end to end against
a real loopback server and a genuinely separate mock chatbot on its own port, with
assertions on the delivered database state rather than only the responses.

That suite covers signature validation, replay, concurrent redemption, import as
reported claims, and the revocation behaviour described below.

Not covered: a real external partner, a real identity provider, or a load test of
concurrent handoffs.

## What it raises

The system now handles customers, partners, imported text and identity assertions,
each with its own trust level and its own path in.

That is four doors into one system, and nothing in this chapter says what happens when they are all opening at once.
