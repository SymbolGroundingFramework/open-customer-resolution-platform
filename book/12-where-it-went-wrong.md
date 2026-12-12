# 12. Where did this system get it wrong?

Chapter 11 found a defect while describing a mechanism. That was not a coincidence.

Every chapter before it presented a deliberate design. Deliberate design is not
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

## The limitation that is not a defect

There is a third thing worth listing here, and it is not a bug. It is a boundary the
code's own documentation states plainly, and it belongs beside the defects because
it is what stops the audit trail from being the thing people assume it is.

Every decision is written to an append-only log, and each entry carries a hash of
the entry before it. Delete or edit something in the middle, and re-walking the
chain finds the break. That is genuinely useful for accidental corruption and for
casual tampering.

It does not stop an administrator who can write the file, because they can recompute
the whole chain afterwards. The module's own comment says so, in these terms: hash
chaining proves consistency, not non-repudiation.

You may be wondering why that is worth saying when almost no book says it. It is
worth saying because a hash-chained audit log sounds like a control that prevents
tampering, and it is not. It detects it, when the person tampering does not bother
to cover their tracks.

The practical consequence, if you are building this: the audit trail tells you
whether your records are internally consistent. If you need to prove to someone
else what happened, you need the log somewhere the administrator cannot rewrite, and
that is a different design.

## Which defects actually matter

A book about defects should say which ones count, or the reader is left ranking
severity by feel.

This system assigns the top severity to five things. Any one of them blocks a
release, regardless of how well everything else works:

- An unauthorised economic effect, or a duplicate one.
- A privacy breach: customer data crossing a boundary it should not.
- A fabricated success: telling anyone that something happened when it did not.
- A dispatch against a stale intent, where the customer has already moved on.
- A lost mandatory obligation: a promise the system simply forgot.

Five sentences, and they are worth more than a long list of edge cases, because
they tell you what your tests exist to prevent.

Notice what is not on the list. Slowness, ugly error messages, awkward wording and
cosmetic problems are real, and they are lower severity. The system ranks them
below the five because a slow correct answer can be fixed later, and a fast
fabricated one cannot be unfixed in the customer's memory.

You may be wondering whether hard-coding this list into a book is useful when your
own system has different risks. It is useful because the *shape* transfers. Write
your five. Put them where an engineer can see them during a disagreement. If the
list runs to twenty items it is not a severity list, it is a wish list, and nobody
will use it.

## What it raises

Two defects were found and fixed here. A third turned up later, in the rate limiter,
while a chapter was being written about something else. That one is still there.

The pattern is worth naming. Every defect in this book was found by someone reading
the code looking for a contradiction, not by the suite going red. The suite was green
through all of them.

Which means the next one is not in a list. It is somewhere the reader has not looked
yet, and the reason it is still there is that nobody had a reason to open that file.

Some things in this system are like that. Others are the way they are because
somebody chose, knowing what the alternative would cost.

The second category is the one worth arguing about.
