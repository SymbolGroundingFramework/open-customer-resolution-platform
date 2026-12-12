# Chapter 3 outline -- What did the customer actually agree to?

## The question

Chapter 2 established a wall: the model cannot reach a business effect. But a
wall that lets well-formed proposals through says nothing about whether the
customer wanted this one. So how does the system know that an agreement covers
the specific thing about to happen?

## The first answer, and why it fails

The first answer is a consent flag. Record that the customer agreed, store a
boolean or a timestamp, check it before executing.

It fails because a consent record with no payload is a permission to do
*approximately* the thing discussed. Describe the failure precisely: the agent
quotes a refund at one amount, the customer says yes, and the executed payload
carries a different amount, a different unit, or a different destination. The
record is satisfied. Nothing is technically violated.

The failure has a second form that is nastier: the same consent being reused for
a different action, because the record says "customer agreed to refund" and not
"customer agreed to this refund of these 8995 minor units against this
entitlement."

## What the system does instead

Consent bound to a canonical hash of the payload, plus seven other conditions,
consumed atomically. `ConsentService.validate_and_bind` is the whole chapter and
it should be walked through check by check, because each one exists because of a
specific way consent can be meaningfully wrong.

The eight conditions, in order:

1. The grant exists.
2. It is ACTIVE. If it was already CONSUMED the refusal is `consent_replayed`; any
   other state is `consent_inactive`. Both are audited as `CONSENT_REJECTED`.
3. It has not expired. Expiry is ten minutes, and an expired grant is marked
   EXPIRED with reason `ttl` rather than merely refused.
4. It belongs to the same principal.
5. It belongs to the same account.
6. The action type matches.
7. The intent revision matches. A grant issued against an older revision of the
   conversation is refused as `consent_stale_intent`.
8. The policy version matches. If the rules changed between grant and execution,
   the grant does not carry over.

Then the payload hash comparison, using `hmac.compare_digest`, with the
refusal message naming the kind of difference without naming the value.

Consumption is a conditional update: `UPDATE consent_grants SET state='CONSUMED'
... WHERE consent_id=? AND state='ACTIVE'`, followed by a check that exactly one
row changed. If zero rows changed, another execution consumed it first, and that
is `consent_race`. This runs inside the gateway's transaction so that consumption
and reservation commit together.

The role of `_normalise`: explain why the hash is over a canonical form, and the
two opposite failures of an impure normalizer (collisions defeat binding; two
spellings of one intent break the happy path).

## What is not solved

- Consent is a proof that the customer acted on a control, not a proof they
  understood. A customer can confirm a refund they misunderstood.
- The ten-minute window is a tradeoff, not a guarantee. Long conversations with
  slow confirmations will hit expiry and must re-ask.
- The `hmac.compare_digest` prevents timing leakage in comparison, not the
  possibility that the payload itself was wrong when the customer saw it.
- Voice cannot supply consent at all: a spoken yes is structurally incapable of
  being a payload-bound record. State this and note the accessibility cost, which
  the voice contract handles by falling back to an on-screen confirmation.

## How we know

- Consent replay, wrong-principal and payload-substitution all have protected
  tests, and T8 exercises a real step-ed-up principal granting one consent and
  proving it single-use in isolation from policy state.
- The `consent_replayed` and `consent_payload_changed` refusal codes are
  asserted by name in the test suite. `consent_stale_intent` is implemented and
  reachable but has no test that asserts it by name, which the chapter must say
  rather than claim otherwise.
- Not covered: a test that proves the hash is collision resistant. That is a
  property of SHA-256, cited rather than demonstrated.

## What it raises

Consent covers the request. It says nothing about what happens when the system
asks the back-end to carry it out and the back-end does not answer. So what do
you record when you do not know?

## Notes for drafting

- Do not open with a customer dialogue scene.
- The eight conditions are the spine. Present them as a table or a numbered list
  rather than eight paragraphs of prose.
- Keep the impure-normalizer discussion short; it is a hazard note, not the
  chapter.
- Length target ~6 pages. If the list of conditions plus the normalizer runs long,
  move the normalizer detail to chapter 13 where the defects live.
