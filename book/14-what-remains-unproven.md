# 14. What remains unproven, and what has to be true?

Chapter 13 ended with a list of things left deliberately ugly, and with the reason
each one was kept. This chapter is about what none of it proves, and then about the
small number of things that have to be true regardless.

What remains unproven, and what has to be true?

## What remains unproven

**No real Linux host run.** The code is written to be cross-platform and avoids
platform-specific dependencies. That is a claim about the source. The verification
was performed on one operating system, and the other one has never executed the
suite.

**No real microphone session.** The voice bridge is adapter-level, and the browser
duplex path that the voice contract describes has not been exercised with actual
audio hardware. The interruption handling described in chapter 1 is built and unit
tested, and it has not met a real person speaking over a real speaker.

**No cloud language model provider.** The system supports an OpenAI-compatible
endpoint and defaults to local inference. The cloud path has never been run against
a live remote provider with a real key, because no key was available.

**Scenarios executed semantically but not by name.** Several acceptance scenarios
are covered by tests that exercise the same behaviour under a different label. That
is coverage of a kind, and it is not the same as executing the named scenario.

**A mock identity provider.** Described in chapter 2.

**A plaintext partner secret.** Described in chapter 10.

**An audit chain that detects but does not prevent.** Described in chapter 12, and
stated in the module itself.

**A threat model that overstates its own implementation in at least one row.** The
row for denial-of-service names concurrency caps and circuit breakers. Reading the
code, the budget module has token buckets and nothing else. That is a documentation
defect of exactly the kind chapter 12 discusses, and it was found by checking rather
than assumed away.

## Why the list is here rather than in an appendix

A limit stated where the claim is made is a fact. A limit collected at the back of
a book is a disclaimer, and readers correctly discount disclaimers.

The effect of putting these forward is not to weaken the design. It is to make the
rest of it checkable. A reader who knows which claims were executed can verify those
and weigh the others. A reader handed an unqualified description has to verify
everything or trust all of it.

## What has to be true

Five properties, and they are the whole argument of the book compressed.

**Consent binds to the payload, not to the conversation.** An agreement recorded
without the bytes it authorised is permission to do approximately the discussed
thing, and it cannot be replayed safely.

**Unknown is a real state, and absence on one read is not proof.** A timeout is not
evidence of failure. A negative read from a system with replication lag is not
evidence of absence. Both are evidence that you do not know yet.

**The verification does not share an implementation with the thing verified.** A
system that grades its own answer agrees with itself. Independence has a cost, and
the cost is duplication, and the duplication is the point.

**Failure is injected into the shipped code at the real moments, not simulated
outside it.** A mock at the boundary tests the boundary. The interesting failures
happen between the steps of the actual sequence.

**The system refuses to treat how a person sounds as evidence about what they
deserve.** This one is not about correctness. It is about the sort of system you are
willing to build.

None of these five come from the model. All of them are decided in the code that
wraps it.

## The order to build them in

If you are building this, the sequence matters, because each step assumes the last.

1. **The wall.** Proposals in, gateway out, no path from the model to an effect.
   Everything else assumes the model cannot act.
2. **Consent bound to the payload.** Before money moves. Hardest to retrofit,
   because it constrains normalization everywhere downstream.
3. **The third state.** Before retries exist, because a retry bolted onto a
   two-state model is precisely how the double refund happens.
4. **The second record and the reconciler.** Only meaningful once unknown exists.
5. **Crash points and the independent verifier.** Last, because there is nothing to
   prove until the previous four exist.

And the tripwire to set before any of it: **the moment you add an action type your
test suite has not seen, its green result stops meaning anything.** The tests still
pass. They simply do not ask your new action to do anything.

Write the test for the new action first -- consent cannot be replayed, a timeout
leaves it unknown rather than failed, a retry does not double spend -- and then
implement it.

That is the entire method. State the invariant, write the test that would fail
without it, and then write the code.

---

The system this book describes is open source under Apache-2.0, and its repository
publishes the same list of unproven things you have just read, in its own words,
next to the commands that produced the results that do exist.

If it disagrees with the code, the code is right and the book is out of date.
