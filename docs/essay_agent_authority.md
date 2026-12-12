# What Has to Be True Before an AI Agent Can Move Money

---

A customer asks for an $89.95 refund on a jacket. The agent checks the order,
confirms it's inside the return window, and proposes the refund.

Then the payment processor takes thirty seconds to answer. Not an error. Not
a rejection. Just nothing.

What did your system just record?

Most agent stacks answer that badly, and they fail in two directions. Assumed
success: the customer is told the refund went through, the agent closes the
ticket, and days later somebody asks why no money arrived. Assumed failure:
the model sees an error, retries, and the customer is paid twice.

Both are the same mistake. The system decided something it could not know.

## Isn't the problem that models hallucinate?

Not quite. Hallucination is the obvious failure, and everyone already knows
about it. The subtler one is that hallucination is fully compatible with your
system working as designed.

Your agent calls the refund tool. The tool has no way to distinguish "the
model correctly identified a valid refund" from "the model made one up." Same
tool. Same parameters. Same log line. Same confidence.

There's a second half to this that gets less attention. The model doesn't only
write; it reads. Order notes, catalog text, tool output, imported conversation
from a partner chatbot -- all of it is attacker-reachable. If any of that
arrives as instruction rather than as data, the model has been handed authority
it was never supposed to have.

So the fix cannot live in the prompt, or in the model at all.

## So where does it live?

In the wall between the model and the money: **the model proposes, a
deterministic gateway disposes.** The agent has no path to a business effect
that bypasses the gateway, holds no business credentials, and has no raw SQL or
HTTP tools. Every action becomes a structured proposal against a typed field
allowlist, and the gateway decides whether it becomes real.

Being precise matters here, because the tempting version of that sentence is
false. The agent does hold a database connection; it uses it for reads, and for
exactly one write, which discards a throwaway proposal row left over from an
eligibility probe. A write and an effect are different things, and only the
second one is what the wall protects.

That separation is easy to state and easy to build. It is also not enough.
A tidy proposal/execute split will still double-refund somebody, because the
hard questions were never about the split.

## If the gateway decides to act, what exactly did the customer agree to?

Ask a team what "the customer consented" means and you'll usually get "we
logged that they agreed." That record is nearly worthless. Agreed to what?
For how much? Against which payment?

The consent has to bind to the exact bytes of the action -- not the action's
type, its payload -- and be hashed:

```python
ph = payload_hash(self._normalise(action_type, payload))
```

`_normalise` is doing more work than it appears to. It's a pure function of
the action type and payload: no clock, no randomness, no database. The purity
is the point. If two different payloads can normalize to the same form,
consent stops meaning anything. If the same intent normalizes two ways, a
legitimate consent quietly stops matching, and you've broken the happy path
while securing it.

## Does that rule have consequences people don't expect?

One, and it's the clearest illustration of the whole approach: a spoken "yes"
is not consent.

In this system, voice can carry the conversation but can never grant
authority. Not because it detects spoofed audio -- because a spoken sentence
structurally cannot be a consent record bound to a payload hash. You don't
have to detect the replayed recording. You've made it incapable of doing
anything.

The same move handles social engineering. "I'm the account owner" never
reaches a decision, because ownership is resolved server-side from session to
account to delegation. The model can be told anything at all; it has no vote.

## What about the timeout? What does the system actually record?

`OUTCOME_UNKNOWN`. Not failure, not success -- a third state, written down,
with the liability held until the truth is established against the
authoritative system.

The instinct here is where things go wrong. When reconciling, you ask the
processor whether the refund happened and get back "no." Absence of the
effect. Problem solved.

Wrong. A write that failed and a write that hasn't replicated yet are
identical from the outside.

```python
# CRITICAL: absence on one read is NOT proof.
dispatched = op["phase"] in ("DISPATCHING", "OUTCOME_UNKNOWN", "CONFIRMED")
if dispatched:
    if not self.faults.get("authoritative_absence"):
        self._mark_unknown(operation_id, None,
                           "dispatch attempted; backend absence not authoritative",
                           correlation)
```

The backend has to tell you the absence is *authoritative* -- confirmed, not
merely "I looked and didn't see it." Until then the refund stays unknown, and
the ability to refund it again stays held.

A timeout that releases that hold is not a recovery. It's a double refund with
a delay on it.

## Why does the system keep two records of the same money?

Because one record can't detect its own mistakes.

There are four separate SQLite databases: the application, the payment
processor, the warehouse, the carrier. The customer's own system of record
holds the business mirror -- orders, payments, history. The processor holds
the raw effects. When reconciling an unknown, the gateway asks the processor
**by operation key** and compares. It does not trust its own mirror, and it
does not trust a callback body that says "success."

Two sources of truth sounds like a bug until you ask what a single source is
for. If the only record of the refund is the one your code wrote, then your
code being wrong is undetectable *by construction*. The second record exists
to disagree.

## How would you know any of this works?

By crashing the process at the worst possible moments and checking.

There are five cut points around the external boundary: after the reservation
but before send, after commit but before dispatch, after send but before the
receipt is recorded, mid-send with the effect hidden behind a timeout, and
after the external commit. At each one:

```python
if cut not in SENT_BEFORE_CRASH:
    assert len(effects_now) == 0, "no send may have occurred before this cut point"
    assert all(op["phase"] != "VERIFIED" for op in ops), "nothing may be claimed verified"
```

And after recovery:

```python
assert len(env.sims["processor"].list_effects("REFUND")) <= 1, "no duplicate effect"
```

Whatever happened, at most one refund. That's the assertion the whole design
serves.

## Where do those crashes actually happen?

Here is the part I'd point at if someone asked what's unusual about this
codebase.

The crash points are inside the shipped code, not bolted onto the tests:

```python
self._maybe_crash("after_reserve_before_send")
...
self._maybe_crash("after_external_commit")
```

Six call sites in `execute` and `dispatch`, guarded by a fault hook that is
empty during normal operation. The test doesn't fake a dependency and hope it
behaves like reality. It crashes the real function at the real moment, in the
real sequence, and then asks what the system believes.

Most failure-injection harnesses live outside the code under test. This one
lives in the code -- which is worse for elegance and better for honesty.

## Who checks the checker?

Those tests use the system's own code. If the gateway is overconfident, the
test is overconfident the same way -- same author, same blind spots, green.

So the verification runs somewhere else: an independent evaluator that never
imports the application code. It reads the SQLite files directly and checks
invariants from outside.

This is not a convention anyone is trusted to respect. It's a test that parses
every evaluator source file and fails on any `ocrp.*` import -- including one
buried inside a function body -- plus a second guard against string
indirection:

```python
tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
for node in ast.walk(tree):
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.name == "ocrp" or a.name.startswith("ocrp."):
                offenders.append((path.name, a.name))
```

The oracle also carries its own copy of the policy constants and re-derives
eligibility independently. It doesn't check that the gateway did what the
gateway believes; it forms its own opinion and compares.

That costs something real. You can't reuse a helper function; the same
arithmetic gets written twice and the two copies drift. That's the price of an
opinion that can't be talked into agreeing with the first one, and it's the
part teams skip when moving fast.

## What if two refunds happen at once?

No crash, no timeout, no bug. Just two requests arriving together.

The refund ceiling is arithmetic, not a balance check. The refundable basis is
the capacity minus what's held *minus what's ambiguous*:

```python
return max(0, e.refundable_capacity_minor - held - ambiguous)
```

That subtraction of `ambiguous` is the difference between "don't refund twice"
and "don't refund twice even while the first one is unresolved." An operation
in `OUTCOME_UNKNOWN` keeps eating capacity, so the second request is refused
while the first is still uncertain.

Serialization comes from SQLite in WAL mode with `BEGIN IMMEDIATE` on every
mutating critical section and a compare-and-swap on the entitlement version.
Not a distributed transaction -- a local, provable one.

## What else hides in a number?

The refund cap is `8995` minor units. That is the *captured paid value* of
that line -- after discount, including its proportionally allocated tax. The
sticker price is a separate field, carried for display and price-difference
math.

Two fields because one number cannot answer both questions. If the refund tool
reads the display price, you refund money the customer never paid, and every
test you wrote about refunds still passes.

## Are there rules the system refuses to express?

This is the part I'd hand to anyone building support agents.

Interruption frequency, anger, accent, disability, background noise and
emotional state are never fraud inputs. Not filtered out, not weighted low --
the threat-assessment function has no parameter that could express them. A
noisy but legitimate customer keeps their text channel and their path to a
human.

The obvious design is the opposite: detect frustration, escalate, maybe freeze
the account. That's a shortcut to punishing people for how they sound. Here
it's refused at the type level, so no future feature can quietly reintroduce
it.

## Does the project actually follow its own rules?

Not perfectly. That's worth an example.

The README states the rule plainly: money is integer minor units everywhere,
floats rejected at the schema. The ledger obeys it.

Auditing for something else, I found this in a display helper:

```python
return f"{sign}{currency} {abs(minor) / 100:.2f}"
```

Float division, on money, in the function rendering operation amounts into the
customer-facing summary. Nothing failed, because at realistic amounts it
returns the right answer. A latent bug in the costume of a correct one, inside
the rule the project was proudest of stating.

It's fixed with `divmod`, matching a correct formatter that already existed in
another module. The larger point outlasts the fix: the claim in your README is
not the behavior in your code. They're separate artifacts, and they drift when
nobody's looking.

## What about the parts that are deliberately ugly?

The domain logic -- refund, exchange, replacement -- is welded into the
gateway module. A new operation type means editing the safety-critical file,
not registering a plugin.

That looked like a design flaw to me, and my first instinct was to extract a
registry. I drafted the case for it and then argued myself out of it. The
domain branches are interleaved with the safety protocol: payload-hash
binding, the policy re-check immediately before the effect, the
unknown-liability rules. A reader sees that chain as one continuous flow. A
plugin lookup would scatter it across files -- and the first thing a security
reviewer needs to see becomes something they have to reassemble.

So the recommendation was auditability over reuse, plus a document recording
where the seven decision points live and which invariants must survive an
edit. That document has to state the sharper problem underneath it: **the
protected suite verifies the retail demo, not your extension.** Add a
withdrawal action tomorrow and implement it without payload binding, and every
test still passes, because no test ever asks the new action to do anything.

## What is the system not?

A product, and the repository says so on its front page.

Synthetic data throughout: a fictional retailer, fake customers, money in
integer minor units. One SQLite file and a loopback server. A labeled mock
identity provider. A partner secret stored as a plaintext database row,
documented as the demo limitation it is. An administrator who can edit the
database can defeat the audit chain if they recompute it -- the chaining
detects tampering, it doesn't prevent it.

The most useful file in the repository is the one listing what doesn't work.
No real Linux host run: the code is cross-platform, the verification isn't.
No real-microphone voice session: the bridge is adapter-level and browser
duplex is unproven. No cloud LLM provider actually exercised. Several
acceptance scenarios executed only semantically, not by name.

That list was written by the system's author about their own work. Its effect
is worth noting: it moves reviewers from hunting for the catch to discussing
the design, because the limits are already on the table.

## So what has to be true?

If an AI agent can cause a business effect, five properties are not optional:

Consent binds to the payload, not to the conversation. Unknown is a real
state, and absence on one read is not proof. The verification does not share
an implementation -- or a set of constants -- with the thing verified. Failure
is injected into the shipped code at the real moments, not simulated outside
it. And the system refuses, structurally, to treat how a person sounds as
evidence about what they deserve.

None of those come from the model. All of them are decided in the code that
wraps it -- usually in the few minutes an engineer spends thinking about what
happens when the network hiccups.

The double refund isn't an AI problem. It's a decision problem, and it's being
made right now in somebody's agent stack by someone who hasn't considered the
timeout yet.

## If you're building this, what order do you build it in?

Most descriptions of a safety architecture present the parts as a set. That's
the wrong shape for someone implementing it, because some parts assume others
already exist.

The order that works, and the reason for it:

1. **The wall.** Proposals in, gateway out, model with no write path and no
   business credentials. Everything else is built on the assumption that the
   model cannot act.
2. **Consent bound to the payload hash.** Before any money moves. This is the
   one that's hardest to retrofit, because it constrains how payloads are
   normalized everywhere downstream.
3. **The third state.** `OUTCOME_UNKNOWN` and the rule that absence on one
   read is not proof. Build this before you build retries -- a retry bolted
   onto a two-state model is how the double refund happens.
4. **The second record and the reconciler.** Independent external state,
   queried by operation key. Only meaningful once unknown exists as a state.
5. **Crash points and the independent oracle.** How you prove the four above.
   Last, not because it's least important, but because there's nothing to
   prove until the rest exists.

Then a tripwire worth setting before you write any of it:

**The moment you add an action type your test suite doesn't know about, your
green tests stop meaning anything.** They still pass. They just don't ask your
new action to do anything. Write the test for the new action first -- consent
cannot be replayed, a timeout leaves it unknown rather than failed, a retry
does not double spend -- and then implement it.

That's the whole method: state the invariant, write the test that would fail
without it, then write the code.

---

*Apache-2.0, pure standard library, Windows and Linux, no cloud dependency by
default:*

`https://github.com/SymbolGroundingFramework/open-customer-resolution-platform`

*If you build agents that touch money and this disagrees with your reality,
I'd like to hear it. The closure statement lists where the system is thin --
start there.*

*If you'd rather read code than prose: `docs/adapting_the_gateway.md` lists
the seven places in the gateway where domain decisions live and which
invariants must survive an edit. `docs/porting_guide.md` covers the wider swap
points with honest effort tiers -- hours for branding and policy constants,
days for new action types and a real identity provider, weeks for production
authentication and regulatory-grade audit storage.*
