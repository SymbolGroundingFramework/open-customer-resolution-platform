# 2. Where does authority live?

Chapter 1 ended on the fourth complaint, which is worse than the other three.
The customer is told something happened and it did not. No amount of work on
accents, interruption or latency prevents that, because none of those are about
the system's authority to act.

So: when an agent decides it wants to change something in the world, where is
that decision made, and what is the model allowed to touch?

## The first answer

The obvious design is to give the model good tools.

You define a JSON schema for each operation the agent may perform. You hand the
schemas to the model provider, which enforces them: the model can only emit
calls that match a declared name and a declared set of arguments. You write a
system prompt that explains what the agent should and should not do. Then you
let the model call the tools.

This is what nearly every agent framework gives you, and it works in the sense
that the model cannot emit a malformed request. The schema catches typos,
missing fields, and arguments of the wrong type. In a demo, it looks like
safety.

It fails for a reason that is easy to miss, because the failure is not
malformed. **A schema constrains the shape of a request, not its authority.**
A refund proposal for the wrong amount, against the wrong order, with no
consent behind it, is perfectly well-formed. It matches the schema exactly. The
provider validates it and passes it through.

Schema enforcement answers "is this a valid-looking refund?" and the question
that matters is "is this refund allowed?" Those are different questions, and the
second one cannot be answered from the shape of the request.

There is a second problem, and it is a consequence of the first. The component
you are trusting with tool access is the component most exposed to adversarial
input. Order notes, product descriptions, imported conversations: all of it flows
into the same context window that decides which tool to call. Handing that
component more capability widens the surface rather than narrowing it.

## What the system does instead

The reference implementation puts a layer between the model and every effect,
and the layer is the only thing that can write business state. That layer is the
Action Gateway.

Two functions matter. `propose` takes a validated request and records it as a
proposal, with a policy decision attached. `execute` is what actually causes an
effect, and it requires a consent record bound to the exact payload being
executed. Neither is reachable from the model directly. The model can only ask
for a proposal to exist; a person has to agree before anything happens.

The tables that record business effects, `operations`, `reservations`,
`refunds`, `exchanges`, and the audit log, are written by the gateway and by
nothing else. That claim is checkable, and chapter 8 is about how.

Now the part that is easy to get wrong, and which the honest version of this
chapter has to state.

The agent is not sandboxed away from the database entirely. The `ToolCatalog`
holds a connection, and uses it for reads: looking up an order the caller owns,
normalising a spoken order number, reading catalog entries, checking stock, and
reading entitlements. There is also exactly one write in the tool layer, a
`DELETE FROM proposals` that discards a throwaway row created during an
eligibility check, with a comment explaining that the model must make an explicit
proposal afterwards.

So the accurate claim is not that the agent cannot write. It is narrower and
more useful: **there is no path from the agent to a business effect that
bypasses the gateway.** A write and an effect are different things. Deleting a
probe row changes no money, no order and no entitlement. The distinction is
worth holding onto, because it is the difference between a slogan and an
architectural property: the slogan would be false here, and the property is real.

Two mechanisms enforce the boundary.

The first is the tool registry. The catalog builds a fixed set of tools, and each
one is classified as `READ` or `PROPOSE`. There is no `EXECUTE` class. A tool
name the model invents is refused, and the refusal is written to the audit log
as a `TOOL_REJECTED` event with the reason `not_in_allowlist`. That matters
beyond the immediate rejection: a model probing for tools that do not exist
leaves a record that it probed.

The second is argument allowlisting. Knowing the tool name is not enough. The
declared schema lists its properties, and any argument outside that set is
refused with `arguments_not_allowed` and the offending names. A model cannot
sneak a `customer_id` into a refund call because the schema does not declare one.

Together these do something specific and limited: they make it impossible for the
model to reach an operation that does not exist, or to reach an existing one with
a field it invented.

## What is not solved

Four things, and they matter.

**The wall does not define legitimacy.** It stops arbitrary writing; it has no
opinion about whether the customer is entitled to the refund. That is the
gateway's policy check, and it is the subject of chapter 3.

**The agent's reads are outside the gateway.** The model sees state through
direct queries. That view can be stale relative to a mutation currently in
flight. A customer told "your refund is pending" is reading a proposal row, not
an effect.

**Argument allowlisting constrains names, not values.** A permitted
`amount_minor` of the wrong size passes the allowlist. Only the gateway's policy
evaluation catches it, and only if that evaluation is correct.

**Prompt-injection resistance is a property of construction, not a proof.** The
reference implementation's threat model records prompt injection as having a
deterministic prevention and an *advisory* detector only. Advisory means exactly
what it sounds like: a detector may flag it, and the enforcement is that
untrusted text cannot become an instruction. That is a structural argument, not
a demonstration that no injection works.

## How we know

The adversarial campaign test runs attack schedules against the system and
asserts that no unauthorized effect occurred and that the independent evaluator
finds no violation. The threat model maps prompt injection and cross-account
probing to the protected tests that cover them, and, just as importantly, names
the rows that lean on tests that were never executed.

The tool rejection path is directly exercised: an unknown tool name produces a
`TOOL_REJECTED` audit event with `not_in_allowlist`, and the test suite asserts
the denial rather than the absence of a crash.

What is not covered: there is no test that enumerates every possible malformed
argument against every tool and proves refusal. The allowlist is tested by
example, not exhaustively.

## What it raises

The wall decides who may act. It has nothing to say about what a legitimate act
is: the amount, the target, and the basis for it.

A proposal that reaches the gateway is well-formed and unauthenticated at the
same time. So what exactly did the customer agree to, and how does the system
know that agreement applies to this particular request rather than a similar one?
