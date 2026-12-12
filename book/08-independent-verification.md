# 8. How do you verify a system without trusting it?

Chapter 7 ended on an uncomfortable position. The crash tests read tables the
gateway wrote, in a schema the gateway defined, and exercise the recovery routine
that production runs. A system that is consistently wrong passes consistently.

So how do you verify a system without trusting it?

## The first answer

The first answer is a better test suite. More assertions, more scenarios, more
coverage, written carefully and reviewed honestly.

It fails for a structural reason rather than a disciplinary one. Whoever writes a
test reads the implementation to decide what to assert. The test therefore encodes
the implementation's model of the problem. If that model is wrong, the test confirms
the wrong model.

Effort does not help. Attention does not help. The test and the code share a mind.

This is why "we have a hundred tests" is not evidence of correctness. It is evidence
of a hundred agreements between the code and the person who wrote the code.

## What the system does instead

Four decisions, each small, each load-bearing.

### The verifier is a separate program

The evaluator is its own package, outside the application's source tree, with its
own reader, its own checking logic, and its own copy of the policy numbers. It
depends on nothing from the application.

A directory layout by itself enforces nothing. It matters because of the next
decision.

### A guard that reads the code rather than the intention

A protected test parses every file in the evaluator and fails if any of them
imports the application.

Two details make this an enforcement rather than a convention. The check walks
imports inside function bodies, not only at the top of a file, because a lazily
imported helper in a rarely-called function is exactly the shape a violation takes.
And it asserts that the evaluator still produces a verdict when the application is
not installed at all.

That second assertion catches the sneakier version of the same failure: an import
that would resolve at runtime only because the application happened to be present.

"The evaluator must not import application code" is a sentence people agree with and
then violate under deadline. A test that parses the syntax tree is a sentence the
build will not let you violate.

### The policy numbers are copied, not shared

The evaluator restates the policy constants from the contract documents. A version,
a ninety-day window, and the identity of the anchor customer, item and paid amount.

Its own documentation says the important part, and it says it about the numbers
rather than about the file. These are transcribed from the contract, not imported
from the application, and changing them requires the same review as changing a
protected test.

This is the decision that costs something, and the cost deserves to be blunt.

Two copies of a number will drift. The evaluator's ninety-day window and the policy
engine's ninety-day window are two independent facts that must agree. Nothing
enforces agreement except a test that happens to exercise a boundary case. Change
one to ninety-one and forget the other, and the suite stays green unless some
scenario sits exactly on day ninety.

You may be wondering why anyone would accept that. The alternative is to import the
policy module, which buys agreement immediately and permanently.

It also buys silence. An evaluator that reads the policy from the code cannot
disagree with the policy in the code. At that point it is not an evaluator. It is a
second caller of the same function, dressed up as a check.

The drift is the price of being able to see the bug the evaluator exists to find.

### State is read raw, not through the application's own view

The evaluator reads the tables directly. It does not call the application's
projections.

This matters because projections are where interpretation lives. If the application
decides that a partially refunded item should be reported as refunded, that
judgement is baked into the projection, and everything downstream inherits it.
Reading the rows means the evaluator forms its own opinion about what they mean.

## What is not solved

**Drift is managed, not prevented.** The two policy copies agree today. Nothing
detects disagreement except a test covering the exact case where they differ.

**Shared specification, not shared implementation.** Both sides were written from
the same contract, by people reading the same sentences. An ambiguous sentence can
be independently misread in the same direction, which produces two implementations
that agree and are both wrong.

Independence protects against implementation bugs. It does not protect against a
specification everyone misread. That distinction is easy to forget when the
evaluator keeps coming back clean.

**The check only covers invariants somebody wrote down.** A clean report means no
violation of the enumerated rules. It does not mean no problem. The enumerated set
is itself a judgement about what can go wrong, and a missing rule is invisible in
every run.

**Structural independence has a limit.** The evaluator reads tables whose schema the
application designed. A schema that omits a fact makes that fact invisible to both
sides at once.

## How we know

The independence test is itself protected. Weakening it takes the same deliberate
act as weakening any safety scenario.

The assertion that the evaluator runs without the application installed is executed
rather than assumed.

And the imports are checkable by anyone. Searching the evaluator for an import of
the application returns nothing. During the audit that produced this chapter, that
search returned zero, and that is the evidence behind every claim above about the
evaluator's independence.

## What it raises

The evaluator can tell you that two records disagree. It cannot tell you which one
is right, and it only checks the rules somebody thought to write.

That leaves a specific and less comfortable position. This system has interruption
points inside the shipped code, an independent verifier, and a guard against import
creep.

What it does not have is a way to check the parts of the system that are not code at
all: the rules themselves, and the people allowed to override them.
