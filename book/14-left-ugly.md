# 14. What was deliberately left ugly?

Chapter 13 covered mistakes. This chapter covers the other category: things that
are the way they are because somebody decided, knowing the alternative.

What was deliberately left ugly?

## The first answer

The first answer is that a good design has no ugliness in it. If a module is doing
several things at once, extract them. If a branch is domain-specific, move it behind
a registry. Clean structure is the mark of a system that will be easy to change.

That is generally sound advice, and the interesting cases are where it is wrong,
because following it blindly trades one property for another without noticing which.

## The case: domain logic inside the gateway

The action gateway knows about refunds and exchanges. Not only the mechanics of
dispatching them -- that is inevitable -- but the refund-shaped details: which
action types move money, which consume merchandise instead, how a payload is
normalized, which backend executes which kind of effect, how a verified effect is
mirrored back into the retailer's own tables.

A reader expecting a generic transaction engine finds retail in it.

My first instinct, reviewing this, was to call it a design flaw and extract a
registry: a `Plugin` interface, action types registered against it, the gateway
working only in terms of the interface.

I wrote that case out and then argued myself out of it, and the reason was not
effort.

The domain branches are interleaved with the safety protocol. Payload hashing sits
between normalization and dispatch. The policy re-check happens immediately before
the effect. The unknown-liability rules run inside the dispatch path. A reader
following that chain sees it as one continuous flow, in one file, in order.

A registry would scatter it. The security reviewer's job is to read the chain and
confirm nothing can reach an effect without passing through the checks. With a
registry, that confirmation becomes reassembly work: follow the interface, find the
implementation, check the implementation did not skip a step, repeat for every
action type.

So the recommendation was to keep the gateway as it is and write down exactly where
the domain decisions live, and which invariants must survive an edit. The result is a
document rather than a refactor. That is a worse answer on style and a better one
on auditability, and the choice was made in that direction deliberately.

## The trap that comes with it

Keeping the domain logic in the gateway has a consequence that is not obvious and
matters more than the aesthetics.

The protected test suite verifies the retail demo. It contains a customer, an
order, a paid amount, a refund scenario, and a five-refund campaign. What it does
not contain is any test that asks an arbitrary new action type to behave correctly.

So a team adopting this design and adding, say, a withdrawal adds an action type the
suite has never heard of. If they implement it without payload binding, without
proper unknown handling, without a reservation before the effect, every existing
test still passes. The suite is green and the new path is unprotected.

The tests guard the demo. They do not guard an extension, and there is nothing in
their design that makes them extend automatically.

## What is not solved

**The documentation is the only protection for extensions.** A careful reader
follows the decision-point list and writes the right tests. A hurried one does not,
and nothing stops them.

**The gateway is large.** One file carries the dispatch protocol and the retail
semantics together. Its size is a direct cost of the auditability decision.

**Adding a second domain means either a second gateway or a fork.** There is no
supported path for two verticals in one deployment, and pretending otherwise would
be inventing a feature the code does not have.

## How we know

The decision-point document is the artefact of this choice, and it names the places
in the gateway where domain assumptions live and the invariants that must survive
editing them.

The claim that the protected suite does not guard extensions is checkable by
reading the protected tests: every scenario names a retail action type.

## What it raises

The design is now complete enough to describe end to end: the wall, the bound
consent, the third state, the second record, the arithmetic, the crash points, the
independent verifier, identity, claims, handoffs, budgets, and the two defects.

What has not been said yet is what none of it proves.

What remains unproven, and what has to be true?
