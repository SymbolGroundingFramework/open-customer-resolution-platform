# 2. Where does authority live?

Chapter 1 ended on the fourth complaint, which is worse than the other three. The
customer is told something happened and it did not. No amount of work on accents,
interruption or latency prevents that, because none of those are about the
system's authority to act.

So when an agent decides it wants to change something in the world, where is that
decision made, and what is the model allowed to touch?

## The first answer

The obvious design is to give the model good tools.

You define a schema for each operation the agent may perform. You hand those
schemas to the model provider, which enforces them. The model can then only emit
calls matching a declared name and a declared set of arguments. You write a system
prompt explaining what the agent should and should not do. Then you let the model
call the tools.

This is what nearly every agent framework gives you, and it works in one narrow
sense: the model cannot emit a malformed request. The schema catches typos,
missing fields, and arguments of the wrong type.

It fails for a reason that is easy to miss, because the failure is not malformed.
**A schema constrains the shape of a request, not its authority.** A refund for
the wrong amount, against the wrong order, with no consent behind it, is perfectly
well formed. It matches the schema exactly. The provider validates it and passes
it through.

Schema enforcement answers "is this a valid-looking refund?" The question that
matters is "is this refund allowed?" Those are different questions, and the second
one cannot be answered from the shape of the request.

There is a second problem, and it follows from the first. The component you are
trusting with tool access is the component most exposed to adversarial input.
Order notes, product descriptions, imported conversations: all of it flows into
the same place that decides which tool to call. Handing that component more
capability widens the surface rather than narrowing it.

## What the system does instead

The reference implementation puts a layer between the model and every effect, and
that layer is the only thing that can write business state. It is called the
Action Gateway.

Two operations matter. One takes a validated request and records it as a proposal,
with a policy decision attached. The other is what actually causes an effect, and
it requires a consent record bound to the exact payload being executed.

Neither is reachable from the model directly. The model can ask for a proposal to
exist. A person has to agree before anything happens.

The tables that record business effects are written by the gateway and by nothing
else. That claim is checkable, and chapter 8 is about how.

Now a part that is easy to get wrong, and the honest version of this chapter has
to state it.

The agent is not sealed away from the database entirely. The tool layer holds a
connection, and it uses that connection to read: looking up an order the caller
owns, tidying up a spoken order number, reading catalog entries, checking stock,
reading entitlements.

There is also one write. During an eligibility check the code creates a throwaway
proposal row, then deletes it. The model must make an explicit proposal afterwards
rather than have one made for it.

You may be wondering whether that write breaks the whole claim. It does not, and
the reason is worth being precise about.

The accurate claim is not that the agent cannot write. It is narrower and more
useful: **there is no path from the agent to a business effect that bypasses the
gateway.** A write and an effect are different things. Deleting a probe row
changes no money, no order and no entitlement.

That distinction is the difference between a slogan and an architectural property.
The slogan would be false here. The property is real.

Two mechanisms enforce the boundary.

The first is the tool set itself. The system builds a fixed list of tools, and
each one is classified as either a read or a proposal. There is no third category
for executing. A tool name the model invents is refused, and the refusal is
recorded in the audit log.

That record matters beyond the immediate rejection. A model probing for tools that
do not exist leaves a trace saying it probed. If you are ever investigating an
incident, that trace is worth having.

The second mechanism is argument allowlisting. Knowing the tool name is not
enough. Each tool declares its properties, and an argument outside that set is
refused. A model cannot slip an extra customer identifier into a refund call,
because the tool does not declare one.

Together these do something specific and limited. They make it impossible for the
model to reach an operation that does not exist, or to reach an existing one with
a field it invented.

### A wall is not just about what, but about who

There is one more question the wall has to answer, and it is worth a paragraph here
because everything downstream assumes it.

The gateway checks that consent belongs to *this* principal and *this* account. That
check is only meaningful if being authenticated means something specific.

So authentication is not a switch. A session carries a level of assurance, and a
suspicious login does not lock the customer out. It lowers what the session can do.

A login from a device flagged as compromised still succeeds, and the session is
capped at the lowest level. That session can read and talk. It cannot move money.
Passing a separate challenge raises it back up.

The direction matters. Most systems treat suspicion as a reason to deny. Here it is
a reason to *reduce*. Locking a customer out of their own account is a security
failure too, and it is the failure that happens at three in the morning when
somebody's phone has been stolen and they are trying to reach you.

The separate challenge is deliberately not a spoken one. It cannot be satisfied
through the voice channel or the transcript, so nothing a customer says aloud can
grant money authority. It also expires sooner than the session does, so an approval
given at login does not still be carrying weight hours later.

You may be wondering how much this actually protects, given the identity provider is
a mock. In this system, not much. The mechanism is modelled, and real
phishing-resistant authentication is named as a target rather than built. What the
code demonstrates is the shape: a level attached to a session, a cap applied on
suspicion, a step-up on a separate channel, and a check at the point of use. That
shape transfers even when the mechanism does not.

Ownership is resolved on the server from session to account to delegation, and never
from what the caller says. There is no fallback anywhere in the identity module that
accepts a name, an order number, or a spoken answer as proof of who is calling.
Having no such fallback is a stronger statement than having one that is usually
turned off.

## What is not solved

Four things, and they matter.

**The wall does not define legitimacy.** It stops arbitrary writing. It has no
opinion about whether the customer is entitled to the refund. That is the
gateway's policy check, and it is the subject of the next chapter.

**The agent's reads sit outside the gateway.** The model sees state through direct
queries. That view can be stale relative to a change currently in flight. A
customer told their refund is pending is reading a proposal, not an effect.

**Allowlisting constrains names, not values.** A declared amount field of the
wrong size passes the allowlist. Only the policy evaluation catches it, and only
if that evaluation is right.

**Resistance to injected instructions is a property of construction, not a proof.**
The threat model records injection as structurally prevented and only advisably
detected. Structurally prevented means untrusted text cannot become an
instruction. That is an argument about how the prompt is built, not a demonstration
that no injection works.

## How we know

The adversarial campaign test runs attack schedules against the system. It asserts
that no unauthorised effect occurred and that the independent evaluator finds no
violation.

The threat model maps injection and cross-account probing to the protected tests
covering them. Just as importantly, it names the rows that lean on tests never
executed.

Tool rejection is exercised directly. An unknown tool name produces an audit
record, and the suite asserts the denial rather than the absence of a crash.

What is not covered: no test enumerates every malformed argument against every
tool and proves refusal. The allowlist is tested by example, not exhaustively.

## What it raises

The wall decides who may act. It has nothing to say about what a legitimate act
is: the amount, the target, and the basis for it.

So a proposal reaching the gateway can be well formed and unauthenticated at the
same time. The wall checks that the request is valid. It has never checked that it
is wanted.
