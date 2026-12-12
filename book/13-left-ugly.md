# 13. What was deliberately left ugly?

Chapter 12 covered mistakes. This chapter covers the other category: things that are
the way they are because somebody looked at the alternative and chose against it.

## The first answer

The first answer is that a good design has no ugliness in it. If a module is doing
several things at once, extract them. If a branch is specific to one business, move
it out of the module and let something else supply it. Clean structure is the mark of
a system that will be easy to change.

That is generally sound advice. The interesting cases are where it is wrong, because
following it blindly trades one property for another without noticing which.

## What is actually in the gateway

The action gateway knows about refunds and exchanges. Not only the mechanics of
dispatching them, which is inevitable. The refund-shaped details too: which kinds of
action move money, which consume merchandise instead, how a request is tidied before
hashing, which outside system executes which kind of effect, and how a verified
effect is copied back into the retailer's own records.

A reader expecting a general transaction engine finds a clothing retailer in it.

When I reviewed this, my first instinct was to call it a design flaw and pull the
domain logic out into a registry: an interface every action type implements, with the
gateway working only through the interface.

I wrote that case out. Then I argued myself out of it, and the reason was not effort.

## Why the obvious answer is wrong here

The domain branches are threaded through the safety protocol. The request is hashed
between tidying and dispatch. The policy is re-checked immediately before the effect.
The rules about unknown outcomes run inside the dispatch path itself.

A reader following that chain sees it as one continuous flow, in one file, in order.

A registry would scatter it. The security reviewer's job is to read the chain and
confirm that nothing reaches an effect without passing the checks. With a registry,
that confirmation becomes reassembly work: follow the interface, find the
implementation, check it did not skip a step, then repeat for every action type.

You may be wondering whether auditability is worth this much ugliness. It is worth
being concrete about the trade. The registry version is easier to extend and harder
to inspect. The version that exists is harder to extend and easier to inspect.

For a system whose entire claim is that a machine cannot move money without checks,
inspectability is the property being sold. Extension is the property being bought by
whoever adopts it.

The recommendation was therefore to keep the gateway as it is, and write down exactly
where the domain decisions live and which invariants must survive a change. The
result is a document rather than a refactor.

That is a worse answer on style and a better one on trust, and the choice went in
that direction on purpose.

## The trap that comes with it

Keeping the domain logic in the gateway has a consequence that is not obvious and
matters more than the aesthetics.

The protected test suite verifies the retail demo. It contains a customer, an order, a
paid amount, a refund scenario, and a campaign of repeated refund attempts. What it
does not contain is a single test that asks an arbitrary new action type to behave
correctly.

So a team adopting this design and adding, say, a withdrawal adds an action type the
suite has never heard of.

If they implement it without payload binding, without handling the unknown case,
without a reservation before the effect, every existing test still passes. The suite
is green and the new path is unprotected.

The tests guard the demo. They do not guard an extension, and nothing in their design
makes them extend automatically.

If you take one practical thing from this book, take this one. Before you add an
action type to a system built like this, write its test first. Not because it is good
practice in general. Because the suite that exists has never asked your action to do
anything, and it will tell you it passed anyway.

## What is not solved

**Documentation is the only protection for extensions.** A careful reader follows the
list of decision points and writes the right tests. A hurried one does not, and
nothing stops them.

**The gateway is large.** One file carries the dispatch protocol and the retail rules
together. Its size is a direct cost of the auditability decision.

**A second domain means a second gateway or a fork.** There is no supported path for
two verticals in one deployment, and pretending otherwise would be inventing a
feature the code does not have.

## How we know

The decision-point document is the artefact of this choice. It names the places in
the gateway where domain assumptions live, and the invariants that must survive
editing them.

The claim that the protected suite does not guard extensions is checkable by reading
the protected tests: every scenario names a retail action type.

## What it raises

The design has now been described end to end. The wall, the bound consent, the third
state, the second record, the arithmetic, the interruption points, the independent
verifier, the rules and their human override, the partner door, the limits, and the
defects.

It sounds finished. That is the problem with describing a design this way. Every
chapter said what the mechanism does, and several said what it does not do. None of
them said what has never been proved at all.

There is a list of those things. It is longer than the list of defects, and it is the
one that decides whether any of this is worth anything to you.
