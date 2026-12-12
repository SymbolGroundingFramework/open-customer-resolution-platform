# Chapter 8 outline -- How do you verify a system without trusting it?

## The question

Chapter 7 ended with a problem: the crash tests read tables the gateway wrote, in
a schema the gateway defined, and exercise the same recovery routine production
uses. A system that is consistently wrong passes consistently.

So how do you verify a system without trusting it?

## The first answer, and why it fails

The first answer is a better test suite. More assertions, more scenarios, more
coverage. Write the tests carefully, review them, and keep them honest.

It fails because the tests and the code share a mind. The test author reads the
implementation to decide what to assert, which means the test encodes the
implementation's model of the problem. If the model is wrong, the tests confirm
the wrong model. This is not a discipline problem; it is structural. Effort does
not fix it.

The specific version of this failure in this system: the tests call
`evaluator().evaluate()` and assert `p0_count == 0`, but if the evaluator shares
code with the gateway, the evaluator's idea of what counts as a violation is the
gateway's idea.

## What the system does instead

Four decisions that together make the verification independent, each of which is
small and each of which is load-bearing.

**A separate top-level package.** `evaluator/ocrp_evaluator/` is not under
`src/ocrp/`. It has its own `reader.py` (109 lines), `oracle.py` (248), and
`policy_oracle.py` (35). It reads SQLite directly via `sqlite3`, `json`,
`decimal`, `pathlib` and `dataclasses` -- standard library only.

**A guard test that parses the source.** `test_evaluator_independence.py` walks
every evaluator file with the `ast` module and fails on any import of `ocrp` or
`ocrp.*`, including imports inside function bodies. It also asserts the evaluator
produces a verdict without the application on `sys.path`, which catches the
sneakier version of the dependency: an import that only resolves at runtime.

**A transcribed policy, not an imported one.** `policy_oracle.py` restates the
policy constants from the contract documents: `POLICY_VERSION = "RET-90D-v1"`,
`RETURN_WINDOW_DAYS = 90`, the anchor entitlement, unit, paid amount and account.
The docstring says the important part: these are transcribed from the contract,
not imported from application code, and changing them requires the same review as
changing a protected test.

This is the decision that costs something. Two copies of a constant will drift.
The oracle's 90-day window and the policy engine's 90-day window are two facts
that must agree, and nothing enforces agreement except the tests that would fail
if they disagreed about a case. Duplication is the price of independence, and the
alternative -- import the policy module -- buys agreement at the cost of the
oracle being able to see the bug it exists to find.

**An independent reading of state.** The oracle reads the raw tables, not
projections built by application code. If the application's projection logic
reported something wrong, the oracle would not inherit it.

## What is not solved

- **Drift is managed, not prevented.** Two copies of `RETURN_WINDOW_DAYS` agree
  today. A change to one and not the other produces a test failure *if a test
  exercises a boundary case*, and silence if not.
- **Shared specification, not shared implementation.** Both sides were written
  from the same contract by people reading the same document. If the contract
  text is ambiguous, both can independently misread it the same way.
- **The independent oracle only checks invariants it knows about.** It cannot
  find a class of failure nobody thought to encode. Its `p0_count == 0` means "no
  violation of the enumerated invariants", not "no problem".
- **"Never imports ocrp" is verified structurally, not behaviourally.** The guard
  test parses imports. It does not stop the oracle reading a table whose schema
  was designed by the gateway and which therefore encodes the gateway's model.

## How we know

- `test_evaluator_independence.py` is itself protected, so weakening it requires
  the same deliberate act as weakening any other protected test.
- The oracle produces a verdict with the application absent from `sys.path`,
  asserted directly rather than assumed.
- Grep confirms zero `import ocrp` statements across the evaluator package
  (verified during the audit that produced this chapter).

## What it raises

The oracle can tell you that two records disagree. It cannot tell you which one
is right, and it can only check invariants somebody wrote down.

That leaves a specific question. In a system this carefully checked -- crash
points in the shipped code, an independent verifier, a guard against import
creep -- what does the code actually get wrong?

## Notes for drafting

- The duplication tradeoff is the strongest material. Present it as a real cost
  paid deliberately, not as a virtue.
- Do not claim the oracle is exhaustive. It checks enumerated invariants.
- The `ast` guard detail (imports inside function bodies) is worth including;
  it is the difference between a convention and an enforcement.
- Length target ~6 pages.
