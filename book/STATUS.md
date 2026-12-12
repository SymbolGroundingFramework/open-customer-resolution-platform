# Book build status

## Complete

All 17 files written and polished. 16,521 words, about 59 pages at 280 words per
page.

| File | Words |
|---|---|
| 00-preface.md | 794 |
| 01-what-it-feels-like.md | 1310 |
| 02-where-authority-lives.md | 1196 |
| 03-what-they-agreed-to.md | 1288 |
| 04-when-you-dont-know.md | 1166 |
| 05-two-records.md | 990 |
| 06-two-refunds.md | 1018 |
| 07-testing-failure.md | 1157 |
| 08-independent-verification.md | 965 |
| 09-who-is-asking.md | 939 |
| 10-what-the-system-knows.md | 941 |
| 11-partner-handoff.md | 960 |
| 12-flooding.md | 660 |
| 13-where-it-went-wrong.md | 793 |
| 14-left-ugly.md | 759 |
| 15-what-remains-unproven.md | 888 |
| 16-appendix.md | 678 |

Outlines for chapters 2-8 remain in `outlines/` as working notes.

## Polishing pass applied

- Forward references: none outside the style guide quoting its own rule.
- Dramatic openers: none.
- Invented statistics: none. The only numbers are structural (five properties,
  seven decision points, five crash points, four budgets).
- Chapter cross-references: all 31 point backward to chapters that exist.
- Chain continuity: every chapter 2-15 opens by picking up the previous chapter's
  closing question. Chapter 1 opens fresh; chapter 15 closes.
- Chapter beats: all chapters carry a "what is not solved" section. Chapter 13
  uses two worked defects instead of a first-answer beat, which the style guide
  permits. Chapter 15 has no "what it raises" because nothing follows it.
- Source claims: every technical claim re-verified against code during writing.
- ASCII: all files clean, checked with `scripts/ascii_clean.py`.

## Defects found in the source while writing

Recorded because they are what chapters 13 and 14 exist to discuss.

1. **`ledger.transition` docstring contradicts its own transition table.** It
   documents `AMBIGUOUS -> HELD` as legal; the table forbids it. The code is
   stricter than its documentation. Nothing calls it.

2. **`illegal_transition` has no test.** Zero references in the suite.

3. **The threat model overstates the denial-of-service row.** It names
   "concurrency caps; circuit breakers". The code has token buckets only.
   Verified: zero references to circuit or breaker anywhere in `src/`. Chapter 12
   states this.

4. **The claim in `docs/essay_agent_authority.md` that the agent has no database
   handle was false** and was corrected. The truth is narrower: no path to a
   business effect bypasses the gateway.

5. **The chapter 3 outline claimed the consent refusal codes are individually
   asserted.** False for `consent_stale_intent`, which has no test.

## Provenance

The reference implementation was written by an earlier model (Qwen 4). This book
was written by a different model auditing and documenting it. "I found" in the
text refers only to work actually performed during this review. Decisions the
original author made are described as the system's choices.
