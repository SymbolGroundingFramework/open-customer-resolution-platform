# 13. Where did this system get it wrong?

Every chapter so far has presented a deliberate design. Deliberate design is not
the same as correct code, and the defects worth knowing about are rarely the
theoretical ones.

Where did this system get it wrong?

## Two defects

### A float division on money

The project states a rule: money is handled in integer minor units everywhere, and
floats are rejected at the schema. The ledger obeys it.

A display helper did not:

    return f"{sign}{currency} {abs(minor) / 100:.2f}"

Float division, in the function that renders operation amounts into the
customer-facing summary, inside a project whose most-repeated rule is that money is
never a float.

Nothing failed. At realistic amounts the expression returns the right string, so
the bug was invisible in every test that used plausible money. It is the exact
shape of a latent defect: a wrong implementation wearing the costume of a correct
one, inside the rule the project was proudest of stating.

The fix was a few lines, using integer division and remainder, matching a formatter
that already did it correctly in another module. The larger point is not the fix.
There were two money formatters. One was right, one was wrong, and nobody had
noticed because at ordinary amounts they agree.

### A path traversal in static file serving

The containment check for serving static files compared string prefixes:

    str(target).startswith(str(root))

A sibling directory whose name happens to share the web root's prefix passes that
check. A file outside the served directory is then served.

This one was found and fixed with a regression test that fails before the fix and
passes after it, replacing the string comparison with a path-aware containment
check. It is recorded here for a general reason: prefix matching is the standard
way this bug is written, it looks correct in review, and it only fails for names
someone did not think of.

## What these have in common

Neither defect was caught by a green test suite. Neither was in a safety-critical
path in the way the design anticipated.

The money bug lived in a display function, and display functions are not where
anyone looks for correctness problems. The traversal bug lived in a containment
check that a reader would skim and accept.

The tests failed for both because there was no test that formatted a large amount
and compared digits, and no test that created a sibling directory with a shared
prefix. Both tests are cheap once somebody has thought of them, and the thinking is
the expensive part.

## What this says about the rule

The claim in a README is not the behaviour in the code. They are two artifacts
written at different times by the same person with the same blind spots, and they
drift apart when nobody is looking.

The project's integer-only rule was true of the ledger and false of the summary.
Both statements were sincerely believed. The only thing that distinguished them was
somebody reading the code looking for the contradiction.

## What is not solved

**Reading found these two. Reading will not find the third.** A manual audit
finds what the auditor thinks to look for. The defects it misses are the ones
sharing the auditor's assumptions, which is the same structural problem chapter 8
addresses with the independent evaluator, and it is not fixed by more attention.

**The money bug is fixed; the class is not closed.** Money rendering still passes
through several functions. The one that was wrong is now right. Nothing guarantees
the next one written will be.

**The traversal fix is narrow.** It closes the sibling-prefix case. Whether the
containment check is correct for every other shape a path can take is not proven by
one regression test.

## How we know

Both defects were verified by execution rather than by reading: the traversal was
reproduced by requesting the sibling file and observing it served, and the fix was
confirmed by the same request failing. The regression test is in the suite.

The money fix was confirmed by formatting edge values -- zero, negative, a single
cent, and a large amount -- and comparing the output against the integer form. At
the values tested, the float version happened to produce the same string. That is
the point rather than a contradiction: the bug was latent, not active, and fixing
it removed a class of wrong answer before any amount found it.

## What it raises

Some things were fixed. Others were left as they are, on purpose, with the
reasoning recorded.

The difference between a defect and a deliberate choice is worth separating,
because one is a mistake and the other is a judgement someone will later question.

What was deliberately left ugly?
