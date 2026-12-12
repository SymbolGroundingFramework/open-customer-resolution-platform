# Book build status

## Current structure

14 chapters, a preface, and two appendices. 18,633 words, about 67 printed pages
at 280 words per page.

| File | Words |
|---|---|
| 00-preface.md | 970 |
| 01-what-it-feels-like.md | 1319 |
| 02-where-authority-lives.md | 1539 |
| 03-what-they-agreed-to.md | 1428 |
| 04-when-you-dont-know.md | 1297 |
| 05-two-records.md | 1038 |
| 06-two-refunds.md | 1524 |
| 07-testing-failure.md | 1268 |
| 08-independent-verification.md | 1004 |
| 09-policy-and-operators.md | 1129 |
| 10-partner-handoff.md | 975 |
| 11-flooding.md | 985 |
| 12-where-it-went-wrong.md | 1262 |
| 13-left-ugly.md | 759 |
| 14-what-remains-unproven.md | 888 |
| 15-appendix.md | 678 |
| 16-appendix-invariants.md | 570 |

## Chapters removed, and why

Two chapters were deleted after failing the load-bearing test: if the section goes
and the book loses no argument, it was not carrying one.

**Old chapter 9, "Who is this, and what are they allowed to do?"** Identity,
assurance, step-up, delegation. Every consequential claim about identity is already
made where it matters: consent binds to a principal in chapter 3, operators are
scoped principals in chapter 9 of the current numbering, and INV-02 and INV-13 cover
the rest in the appendix.

What survived was folded into chapter 2, where authority is defined: a suspicious
login lowers what a session can do rather than denying it, money requires the
highest level checked at the point of use, and a spoken answer can never satisfy a
step-up.

**Old chapter 10, "What does the system know, and how does it know it?"** Claims,
provenance, obligations, the audit chain. Mostly inventory. The one genuinely
load-bearing fragment, the audit chain's honest limitation, moved to the chapter on
defects, beside the other things the system cannot do.

## What was added

- **Appendix B: the fifteen invariants**, from the construction specification, each
  followed by the chapter that earns it.
- **The five things that count as P0**, in the defects chapter.
- **One conversation end to end**, in the chapter on concurrency: a refund
  interrupted by an exchange request, followed through.
- **The gift-card rule and the operator approval flow**, in the policy chapter.

## Defects found in the source while writing

1. **`ledger.transition` docstring contradicts its own table.** Documents
   `AMBIGUOUS -> HELD` as legal; the table forbids it.
2. **`illegal_transition` has no test.** Zero references in the suite.
3. **The threat model overstates the denial-of-service row.** Names "concurrency
   caps; circuit breakers"; the code has token buckets only.
4. **The rate limiter loses writes under concurrency.** Read, compute, write, with
   no transaction and no conditional update. No concurrency test exists. Found while
   writing the flooding chapter.
5. **Two earlier claims in this build were false and were corrected:** that the
   agent holds no database handle (it holds one, with a single non-effect write),
   and that consent refusal codes are individually asserted (one is not).

## Provenance

The reference implementation was written by Qwen 4. This book was written by a
different model auditing and documenting it. "I found" in the text refers only to
work performed during this review. Decisions the original author made are described
as the system's choices.
