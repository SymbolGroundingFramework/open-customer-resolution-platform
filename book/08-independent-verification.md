# 8. How do you verify a system without trusting it?

Chapter 7 ended on an uncomfortable position. The crash tests read tables the
gateway wrote, in a schema the gateway defined, and exercise the recovery routine
that production runs. A system that is consistently wrong passes consistently.

So how do you verify a system without trusting it?

## The first answer

The first answer is a better test suite. More assertions, more scenarios, more
coverage, written carefully and reviewed honestly.

It fails for a structural reason rather than a disciplinary one. The person
writing a test reads the implementation to decide what to assert, so the test
encodes the implementation's model of the problem. If that model is wrong, the
test confirms the wrong model. Effort does not help; attention does not help. The
test and the code share a mind.

This is why "we have a hundred tests" is not evidence of correctness. It is
evidence of a hundred agreements between the code and the person who wrote the
code.

## What the system does instead

Four decisions, each small, each load-bearing.

### A separate package

The evaluator lives in `evaluator/ocrp_evaluator/`, outside `src/ocrp/`. It has
its own reader, its own oracle, and its own policy constants. It imports
`sqlite3`, `json`, `decimal`, `pathlib` and `dataclasses`, and nothing else.

That is a directory layout, and by itself a directory layout enforces nothing. It
matters because of the second decision.

### A guard that parses the source

A protected test walks every evaluator file with Python's `ast` module and fails
on any import of `ocrp` or anything under it. It checks imports at module level
and imports inside function bodies, which is the case that matters: a lazy import
inside a rarely-called function would never appear at the top of a file.

The test also asserts that the evaluator produces a verdict with the application
absent from `sys.path`. That catches the sneakier version of the same failure, an
import that would resolve at runtime only because the application happened to be
installed.

The difference between a convention and an enforcement is a test like this. "The
evaluator must not import application code" is a sentence people agree with and
then violate under deadline. A test that parses the syntax tree is a sentence the
build will not let you violate.

### A transcribed policy, not an imported one

`policy_oracle.py` restates the policy constants from the contract documents: a
policy version, a ninety-day return window, and the anchor entitlement, unit,
paid amount and account.

Its docstring says the important part, and it says it about the numbers rather
than about the file: these are transcribed from the contract documents, not
imported from application code, and changing them requires the same review as
changing a protected test.

This is the decision that costs something, and it is worth being blunt about the
cost. Two copies of a number will drift. The oracle's ninety-day window and the
policy engine's ninety-day window are two independent facts that must agree, and
nothing enforces agreement except a test that happens to exercise a boundary case.
Change one to ninety-one and forget the other, and the suite stays green unless
some scenario sits exactly on day ninety.

The alternative is to import the policy module. That buys agreement, immediately
and permanently, at the cost of the oracle being unable to see the bug it exists
to find. An oracle that reads the policy from the code cannot disagree with the
policy in the code, and at that point it is not an oracle. It is a second caller
of the same function.

### An independent reading of state

The oracle reads raw tables. It does not call application projections.

This matters because projections are where interpretation lives. If the
application decides that a partially refunded unit should be reported as
"refunded", the projection encodes that judgement, and anything downstream
inherits it. Reading the rows directly means the oracle forms its own opinion
about what those rows mean.

## What is not solved

**Drift is managed, not prevented.** The two policy copies agree today. Nothing
detects disagreement except a test covering the exact case where they differ.

**Shared specification, not shared implementation.** Both sides were written from
the same contract, by people reading the same sentences. An ambiguous sentence can
be independently misread in the same direction, which produces two implementations
that agree and are both wrong. Independence protects against implementation bugs,
not against misread specifications, and the distinction is easy to forget when the
evaluator keeps coming back green.

**The oracle only checks invariants it knows about.** A clean report means no
violation of the enumerated invariants. It does not mean no problem. The
enumerated set is itself a judgement about what can go wrong.

**Structural independence has a limit.** The oracle reads tables whose schema the
gateway designed. A schema that omits a fact makes it invisible to both sides.

## How we know

The independence test is itself protected, so weakening it takes the same
deliberate act as weakening the safety scenarios.

The `sys.path` assertion is executed rather than assumed: the evaluator must
produce a verdict on its own.

And the imports are checkable by anyone: grepping the evaluator package for
`import ocrp` returns nothing. During the audit that produced this chapter, that
grep returned zero, which is the evidence behind every claim here about the
evaluator's independence.

## What it raises

The oracle can tell you that two records disagree. It cannot tell you which one is
right, and it only checks invariants somebody wrote down.

That leaves a specific and less comfortable question. In a system with crash
points inside the shipped code, an independent verifier, and a guard against
import creep, what does the code actually get wrong?
