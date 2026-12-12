# What Has to Be True Before an Agent Can Move Money

## Book outline

Target: 95 pages, 15 chapters, 12 figures.

The organizing rule: every chapter asks one question and answers it. The answer
raises the next question, which the following chapter takes up. No chapter
exists to introduce material that another chapter depends on later; the
dependency runs only forward.

### Chapter template

Every chapter runs the same five beats, in order. This is what keeps six pages
dense instead of shapeless.

1. **The question.** Stated plainly, in one or two sentences.
2. **Why the obvious answer fails.** The design a competent person would
   reach for first, and the specific way it breaks.
3. **What the code does instead.** The mechanism, explained in ordinary
   language, with code shown only where the code is the evidence.
4. **How we know it works.** The test, the invariant, or the recorded run
   that supports the claim. If the support is partial, say what is missing.
5. **The question this raises.** One sentence, which is the next chapter's
   opening.

### Fluff test

If a paragraph can be deleted without losing an argument step, it is fluff and
it goes. Being true is not sufficient.

---

## Contents

| # | Chapter | Pages | Figure |
|---|---|---|---|
| -- | Preface, including the book map | 3 | 0.1 The question chain |
| 1 | What does this feel like from the customer's side? | 6 | 1.1 Where latency accumulates |
| 2 | Where does authority live? | 6 | 2.1 The wall |
| 3 | What did the customer actually agree to? | 6 | 3.1 Payload binding |
| 4 | What do you record when you don't know? | 6 | 4.1 Operation states |
| 5 | Why keep two records of the same money? | 6 | 5.1 Sources and the reconciler |
| 6 | What happens when two refunds arrive together? | 6 | 6.1 Capacity arithmetic |
| 7 | How do you test a failure you cannot reliably cause? | 6 | 7.1 Crash cut points |
| 8 | How do you verify a system without trusting it? | 5 | 8.1 Two readers of one database |
| 9 | Who is this, and what are they allowed to do? | 6 | 9.1 The assurance ladder |
| 10 | What does the system know, and how does it know it? | 6 | 10.1 Claim statuses |
| 11 | What happens when a partner starts the conversation? | 7 | 11.1 Handoff sequence; 11.2 Two lanes |
| 12 | What stops the system being flooded? | 4 | none |
| 13 | Where did this system get it wrong? | 6 | none |
| 14 | What was deliberately left ugly? | 6 | 14.1 The rejected registry |
| 15 | What remains unproven, and what has to be true? | 6 | 15.1 The build order |
| -- | Appendix: where the decisions live | 3 | A.1 Decision points in the gateway |

Total: 95 pages, 12 figures.

---

## Chapter summaries

**Preface.** What the book is, what it refuses to claim, and the one rule it
argues. Names the reference implementation on one page with its license and a
pointer to its closure statement. Explains the question-chaining structure and
why each chapter hands off to the next.

**1. What does this feel like from the customer's side?** Three complaints
taken at face value: an accent that is hard to understand, an interruption that
causes a long silent reset, and waiting while the system thinks. Answers each
honestly, including what is not solved. Raises: these are symptoms of a system
that knows what it is allowed to do, so where is that decided?

**2. Where does authority live?** The model proposes and deterministic code
decides. No database handle, no credentials, no raw tools. Untrusted text
arrives as data under a typed allowlist. Raises: a wall decides who acts; it
does not define a legitimate act.

**3. What did the customer actually agree to?** Consent bound to a canonical
payload hash rather than a conversation or an action type. Why the normalizer
must be pure. Why a spoken yes cannot be a consent record. Raises: consent
covers the request, not the slow answer.

**4. What do you record when you do not know?** Unknown as a first-class
state. Absence on one read is not proof. Authoritative absence as a separate
condition. Raises: an unknown is only useful if something can resolve it.

**5. Why keep two records of the same money?** Separate external databases,
reconciliation by operation key, callbacks not trusted as truth. Raises:
reconciliation resolves one operation at a time.

**6. What happens when two refunds arrive together?** The refund ceiling as
arithmetic, not a balance check; an unresolved operation keeps consuming
capacity; serialization by immediate transactions and compare-and-swap.
Raises: how do you know the design survives interruption?

**7. How do you test a failure you cannot reliably cause?** Crash points inside
the shipped code rather than simulated around it, and the invariants asserted
at each. Raises: these tests judge the system using the system's own code.

**8. How do you verify a system without trusting it?** An independent reader of
the database, a guard that forbids application imports, a second copy of the
policy constants, and what the duplication costs. Raises: independence catches
disagreement; it does not prevent error.

**9. Who is this, and what are they allowed to do?** Assurance levels and why a
compromised credential caps rather than grants. Step-up as a separate non-voice
channel. Delegation, revocation, and identical errors for absent and forbidden.
Raises: identity says who is asking, not what is true about them.

**10. What does the system know, and how does it know it?** Claims with
provenance, freshness, and conflicted as a legitimate status. Obligations as
durable rows. The audit chain and what it cannot prevent. Raises: a customer
can also arrive from a partner conversation.

**11. What happens when a partner starts the conversation?** Signed requests,
replay protection, single-use launch proofs, imported conversation as reported
claims with no authority. Raises: many kinds of input, so what about volume?

**12. What stops the system being flooded?** Budgets per scope, concurrency
caps, circuit breakers, callback matching. Raises: what did the builders get
wrong anyway?

**13. Where did this system get it wrong?** A float in a money formatter inside
a project whose rule is integers only; a path traversal found and fixed. Why
green tests caught neither. Raises: some defects were fixed; others were left.

**14. What was deliberately left ugly?** Domain logic welded into the gateway,
the registry considered and rejected, and the trap that passing tests do not
guard an extension. Raises: what remains unproven?

**15. What remains unproven, and what has to be true?** The unverified list,
then the five properties and the build order with its dependencies. Closes on
the rule: write the test for a new action before implementing it.

**Appendix.** The seven decision points in the gateway and the invariants that
must survive an edit; the wider swap points with honest effort tiers; what to
read first.
