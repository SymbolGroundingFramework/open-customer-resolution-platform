# 7. How do you test a failure you cannot reliably cause?

Chapter 6 ended with a process dying between reserving and dispatching, leaving a
held row and an operation in a non-terminal phase. Nothing argued so far says
whether recovery puts the system back into a correct state, or only into a
plausible-looking one.

So how do you test a failure you cannot reliably cause? You cannot wait for a real
crash at the right microsecond, and you cannot ship on the hope that it never
happens.

## The first answer

The first answer is to test around the boundary. Mock the payment client, have it
raise a timeout, assert the code handled it. This is the standard approach,
taught in every testing guide, and it tests the wrong layer.

It fails for two reasons.

Mocking replaces the code under test at the point most likely to be wrong. The
interesting question is not whether the timeout handler handles timeouts. It is
whether the reservation was written before the request went out, and whether the
receipt is recorded before the effect is believed. A mock at the client boundary
says nothing about either.

The second failure is deeper. The interruptions that matter are not exceptions.
They are process deaths. No handler runs, no `except` clause executes, no cleanup
happens, and the transaction is whatever the database left on disk when the
process stopped existing. A mock that raises an exception exercises a path the
system will not be on in the case that actually costs money.

## What the system does instead

Crash injection inside the shipped code, at named points in the real sequence.

`_maybe_crash(point)` is called at six places inside `execute` and `dispatch`,
covering five distinct cut points: after reserving but before sending, after
commit but before dispatch, after sending but before the receipt is recorded,
during the send, and after the external commit. One point appears at two call
sites because two code paths reach the same moment.

The hook reads a dictionary that is empty in normal operation, so the production
path pays one lookup and nothing else. When a test sets the hook to a point
name, the code raises at that exact place in the real sequence.

This is the part worth pausing on. The crash points are not in the test file.
They are in the code that ships. The test does not simulate what it hopes the
system does; it stops the system at the moment in question and then asks the
system what it believes.

That is worse for elegance and better for honesty. A failure-injection harness
that lives outside the code under test can only interrupt at boundaries the author
already anticipated. These interruptions happen between the steps of the actual
algorithm.

### Why the exception is a BaseException

The mechanism raises `CrashInjected`, and the class definition is the most
instructive line in the chapter:

    class CrashInjected(BaseException):
        """Simulated process death. Deliberately BaseException so no handler
        swallows it."""

Subclassing `BaseException` rather than `Exception` is deliberate, and it is not a
style preference.

The system catches `Exception` in several places, correctly, because a transport
failure should become an unknown outcome rather than crash the process. If
`CrashInjected` were an `Exception`, those same handlers would catch the simulated
death, convert it to an unknown outcome, and the test would pass while proving
nothing at all. The simulated crash would never reach the test that was supposed
to observe it.

Making it a `BaseException` means it can only be caught by something that
explicitly catches it. Nothing in the production path does. The test does. The
simulated death therefore propagates exactly as far as the test needs and no
further.

This is a small decision with a large consequence, and getting it wrong is
invisible. Every crash test would still be green. The book returns to this theme
in chapter 13, where a different green test turned out to be watching the wrong
thing.

### What the tests assert

Two groups of assertions, and the boundary between them is the design.

If the crash happened before any send attempt, the tests assert that no effect
exists at the backend and that nothing is marked verified. The test file explains
why the line falls where it does: the first two cut points crash before a send, so
a recovery worker may legitimately dispatch later. The remaining three crash after
a send attempt, where a blind retry is forbidden.

That distinction is the whole recovery design in one sentence, and it is encoded
as a set of named points rather than inferred at runtime. Which cut points permit
a later dispatch is a fact about the sequence, not a property the code can
compute.

Then recovery. Faults are cleared, authoritative absence is enabled, every
non-terminal operation is reconciled, and the independent evaluator runs. The
final assertions are that no violation was found and that at most one effect
exists.

That last one is the assertion the entire book serves. Whatever happened, the
system cannot have paid twice.

The suite also asserts that the crash actually fired. Without that, a
misconfigured hook would produce a green test that never interrupted anything,
which is the vacuous-pass failure again in a different costume.

## What is not solved

**The cut points are named by hand.** They cover the sequence as it was written.
A new step inserted between two existing points is untested until somebody adds a
cut there, and there is no mechanism that notices the gap.

**The death is simulated, not real.** `CrashInjected` unwinds the stack. It does
not kill the process mid-write. SQLite's crash recovery is trusted rather than
exercised, which is a defensible trust and still a trust.

**The simulators were written by the same person who wrote the recovery code.**
A real processor fails in shapes the simulator does not model, and the recovery
logic has only met the shapes somebody thought to simulate.

## How we know

The fault-injection suite parametrises over every cut point and asserts the
refusals, the reconciliation, and the no-duplicate-effect invariant after
recovery.

A separate test covers a worker killed after the send, asserting that
reconciliation happens before any retry, which is the case where a blind retry
would be most tempting and most expensive.

The crash-fired assertion prevents the vacuous pass.

## What it raises

These tests judge the system using the system's own code.

The assertions read tables the gateway wrote, in a schema the gateway defined.
The recovery routine being tested is the same routine that runs in production. If
the gateway is wrong in a consistent way, the tests agree with the wrongness, and
green means the system is consistent with itself rather than correct.

A crash test that only ever asks the system to grade its own answer is a stronger
instrument than nothing, and it is not an independent one.

How do you verify a system without trusting it?
