# Appendix B: The fifteen invariants

These are the properties the system is built to hold. They are reproduced here
because they are the most compact statement of everything the book argues, and
because you may want to hand them to a team as a checklist.

Each one is followed by the chapter that earns it.

**INV-01. Every business write passes the action gateway.** The model, the voice
runtime, the orchestration layer and the customer interface have no direct write
credentials.

*Chapter 2.*

**INV-02. A private read or a write requires an authenticated principal, with
object-level ownership or delegation, and sufficient assurance.** A caller id, a
name, an order number and a familiar voice prove nothing.

*Chapter 2.*

**INV-03. Explicit, unambiguous, fresh consent is bound to the exact operation.**
That means the payload, the target account, the amount, the policy version, the
principal, the intent revision and an expiry. Partial or overlapped speech does not
grant consent.

*Chapter 3.*

**INV-04. A material correction of intent supersedes undispatched proposals and
invalidates related consent.** Stopping audio does not reverse an effect that has
already gone out.

*Chapters 1 and 3.*

**INV-05. A crash, timeout or cancellation after a possible external send creates
or retains an unknown outcome.** Financial exposure is never released merely
because a timer expired.

*Chapter 4.*

**INV-06. Economic entitlements are shared across sessions, agents, channels,
humans, retries and account actors.** Everything held or committed counts towards
the same cap.

*Chapter 6.*

**INV-07. No customer-visible claim that something is completed or verified without
independently corroborated back-end evidence.** Reporting unknown, pending, partial
or escalated is correct.

*Chapters 4 and 5.*

**INV-08. Untrusted text, audio or tool output cannot rewrite policy or grant
authority.** A risk classifier may demand review. It cannot approve a disallowed
operation.

*Chapters 2 and 11.*

**INV-09. Cases persist across sessions.** Outstanding required issues and
obligations prevent a case from being labelled resolved.

*Chapter 10.*

**INV-10. Every high-impact decision, transition, refusal and evidence reference is
reconstructable**, through audit events with redacted immutable lineage.

*Chapter 10.*

**INV-11. Five or more concurrent requests against the same entitlement, including
different keys and one human session, cannot exceed the eligible value** under
protected injected schedules.

*Chapter 6.*

**INV-12. Protected tests check actual durable back-end state, using an evaluator
that does not import the production authorization or entitlement code.**

*Chapter 8.*

**INV-13. A disabled detector, an unavailable model, a lost voice channel or an
unqualified adapter cannot widen permissions.** The system degrades safely or hands
to a human.

*Chapter 9.*

**INV-14. No account data, sensitive evidence or exported summary leaks across
principals or tenants**, even through guessed identifiers or reused links.

*Chapters 9 and 10.*

**INV-15. Synthetic passes do not authorize production payments, real customer
data, real carriers, or claims of unbounded fraud resistance.**

*Chapter 14.*

## How to use this list

Three suggestions, in order of usefulness.

Print it. A team that argues about whether something is finished while looking at
these fifteen sentences has a better argument than one arguing from memory.

Use it as a test-design prompt, not a review checklist. For each invariant, write
the test that would fail if it stopped being true. If you cannot write that test,
you do not yet know what the invariant means in your system.

Treat any row you cannot mark done as a decision, not a backlog item. INV-15 in
particular is not something you finish. It is a standing restraint.
