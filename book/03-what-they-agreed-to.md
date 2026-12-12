# 3. What did the customer actually agree to?

Chapter 2 put a wall between the model and every business effect. But a wall
that lets well-formed proposals through has no opinion about whether the
customer wanted this particular one. A refund proposal can be perfectly shaped
and completely unwanted.

So how does the system know that an agreement covers the specific thing about to
happen, rather than something approximately like it?

## The first answer

The obvious design is a consent flag. When the customer agrees, record it: a
boolean, a timestamp, maybe a row saying "customer consented to refund". Before
executing, check the flag.

The problem is that a consent record with no payload attached is permission to
do approximately the thing discussed.

Consider what the two sides actually say to each other. The agent describes a
refund of a particular amount for a particular item. The customer says yes. Now
the execution path builds a payload: an entitlement id, an amount, a reason
code. If consent was recorded as "agreed", that record is satisfied by any
payload the execution path produces. The amount can be wrong. The unit can be
the wrong one. The destination can differ. Nothing in the consent record knows
the difference, because it never knew what it was agreeing to.

There is a second failure mode that is worse, because it survives even when the
first one is fixed. A record meaning "customer agreed to a refund" can be
replayed. The customer agrees to one refund, the execution consumes the
agreement, and a later execution uses the same record for a second refund. The
record was true when it was made. It is still true-looking when it is reused.

## What the system does instead

Consent is bound to a canonical hash of the payload, and validated against eight
conditions before it is consumed. The function is `validate_and_bind`, and the
conditions are worth walking through, because each one closes a specific way an
agreement can be meaningfully wrong.

The conditions, in the order the code checks them:

| # | Condition | Refusal if it fails |
|---|---|---|
| 1 | The grant exists | `consent_not_found` |
| 2 | It is ACTIVE | `consent_replayed` if already consumed, else `consent_inactive` |
| 3 | It has not expired | `consent_expired`, and the row is marked EXPIRED with reason `ttl` |
| 4 | Same principal | `consent_wrong_principal` |
| 5 | Same account | `consent_wrong_account` |
| 6 | Same action type | `consent_action_mismatch` |
| 7 | Same intent revision | `consent_stale_intent` |
| 8 | Same policy version | `consent_policy_changed` |

Then the payload hash is compared, using `hmac.compare_digest`, and a mismatch is
`consent_payload_changed` with a message that names the kind of difference
without naming the value.

Four of those deserve comment.

The distinction between `consent_replayed` and `consent_inactive` matters
operationally. A replayed consent is a signal that something tried to use an
agreement twice; an inactive one is usually just a customer who changed their
mind. Collapsing both into "invalid consent" would lose that.

The intent revision check is the one most easily omitted. Consent is granted
against a specific revision of the conversation. If the conversation moves on,
if the customer adds a detail or changes a quantity, the revision advances and
the old grant stops matching. That is correct: the customer agreed to the
situation as it stood, and the situation is no longer that.

The policy version check handles a change the customer had no part in. If the
rules governing refunds changed between the grant and the execution, the grant
does not carry over. That is conservative, and it is the right direction to err.

The expiry is ten minutes. It is a tradeoff, not a guarantee, and it is discussed
below.

Consumption is a conditional update inside the gateway's transaction:

    UPDATE consent_grants SET state='CONSUMED', consumed_by_operation_id=?
     WHERE consent_id=? AND state='ACTIVE'

followed by a check that exactly one row changed. If zero rows changed, another
execution consumed the grant first, and that is `consent_race`. Because this runs
inside the same transaction as the reservation, a grant cannot be consumed by an
execution that then fails to reserve.

### Why the hash is over a canonical form

The hash is not computed over the payload as submitted. It is computed over
`_normalise(action_type, payload)`, which sorts the keys, drops any field whose
value is `None`, and coerces `qty` and `amount_minor` to integers.

That function is six lines and it carries real weight. It must be a pure
function of its arguments: no clock, no database, no randomness. If it were not,
the same payload could hash differently on two calls and a legitimate consent
would stop matching.

The failure works in both directions, and both are bad. If normalization lets two
different payloads collapse to the same canonical form, the hash stops binding:
consent for one thing would authorize another. If normalization is unstable, if
one intent can be spelled two ways and hash differently, the customer's genuine
agreement silently fails to match and the happy path breaks. Securing a system
and breaking it look similar from inside the normalizer, which is why it is worth
being a pure, boring, six-line function.

## What is not solved

**Consent proves action, not understanding.** A customer can confirm a refund they
misread. The system knows they operated a control that was bound to these bytes.
It does not know they understood the consequences.

**Ten minutes is a tradeoff.** A long conversation with a slow confirmation will
expire and the customer must be asked again. Making the window longer weakens the
link between the agreement and the current situation; making it shorter produces
more re-asks. There is no setting that is correct for all cases.

**Timing-safe comparison is not payload correctness.** `hmac.compare_digest`
prevents the comparison from leaking information through timing. It says nothing
about whether the amount shown to the customer was right when they saw it. That
is a display problem, and chapter 13 has a defect in exactly that area.

**Voice cannot supply consent at all.** A spoken yes cannot be a payload-bound
record, because a spoken sentence is not bound to a hash. The system's answer is
structural: voice can request that a consent control be shown, and the record is
created by the authenticated client when the customer acts on it. The cost of
that design is accessibility. A customer on a voice channel must complete an
on-screen confirmation for anything involving money, and the voice contract
handles it by falling back rather than by accepting a spoken agreement.

## How we know

Consent replay has a protected test that works at the gateway and consent level in
isolation from policy state: a fully stepped-up principal grants one consent, and
a second use of it is refused. Payload substitution and wrong-principal cases are
also tested.

The `consent_replayed` and `consent_payload_changed` refusal codes are asserted by
name in the suite. `consent_stale_intent` is implemented and reachable, but no
test asserts it by name. That is a real gap in coverage rather than a rhetorical
one, and it is stated here rather than left for the reader to discover.

What is not tested at all: that the hash is collision resistant. That is a
property of SHA-256, cited rather than demonstrated, and a book that claimed to
have tested it would be lying.

## What it raises

Consent covers the request. It says nothing about what happens when the system
hands that request to the back-end and the back-end does not answer.

The customer has agreed, the payload is bound, the grant is consumed, and then
the payment processor takes thirty seconds and never replies. What does the
system write down?
