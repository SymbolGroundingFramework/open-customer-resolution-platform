# 11. What happens when a partner starts the conversation?

Everything so far assumes the customer arrived through the portal. But a customer
can arrive from somewhere else entirely: a partner chatbot hands the conversation
over, mid-topic, with an identity claim attached and a transcript full of text the
partner wrote.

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

Partner requests are signed with HMAC-SHA256 over the exact material:

    {timestamp}.{nonce}.{METHOD}.{path}.{sha256(body)}

The server recomputes that from the bytes it received, at the moment it receives
them. A proxy or an intermediary cannot alter the body without invalidating the
signature, because the body hash is part of what was signed. A request cannot be
replayed with an old timestamp and nonce, because freshness is part of what was
signed too.

The timestamp window is five minutes in either direction. A request outside it is
refused with an authentication failure rather than accepted with a warning.

Nonces are single-use. Replaying a signed request fails on the nonce rather than
on the signature, which is the distinction that lets an operator tell the
difference between a partner retrying and an attacker replaying.

### The proof is single-use and not a credential

A successful handoff produces a launch token. Its path in the response includes
`/static/embed/launch.html`, and the token is what the browser uses to claim the
handoff.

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

The partner's transcript lands as claims in state `REPORTED`, with provenance
identifying which integration supplied them and a source reference to the partner's
conversation.

`REPORTED` is the same status chapter 10 described, and it carries no authority. A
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

## What is not solved

**The demo secret is derived, not issued.** `demo_client_secret` hashes the data
directory to produce a stable secret so the demo chatbot and the server agree
without a secrets file. Its docstring says what a real deployment does instead: per
client secrets from a secrets manager, rotated. In this system the secret is stored
as a plaintext row, which makes the local database the trust anchor.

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

That is a lot of ways to reach it. What stops all of them arriving at once?
