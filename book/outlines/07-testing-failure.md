# Chapter 7 outline -- How do you test a failure you cannot reliably cause?

## The question

Chapter 6 ended with a process dying between reserving and dispatching, leaving a
held row and a non-terminal operation, and no argument saying whether recovery
returns the system to a correct state.

So: how do you test a failure you cannot reliably cause? You cannot wait for a
real crash at the right microsecond, and you cannot ship the system on the hope
that it is never interrupted.

## The first answer, and why it fails

The first answer is to test around the boundary. Mock the payment client, make it
raise a timeout, assert the code handled it. That is the standard approach and it
tests the wrong layer.

It fails for two reasons. First, mocking replaces the code under test for the
part most likely to be wrong: the sequence of operations around the call, not the
call itself. A mock proves `handle_timeout()` does what it does; it says nothing
about whether the reservation was written before the request went out.

Second, the failures that matter are not exceptions. They are process deaths. No
handler runs. No `except` clause executes, no cleanup happens, the transaction is
whatever SQLite left on disk. A mock that raises an exception tests a path the
code will never take in the case that matters.

## What the system does instead

Crash injection inside the shipped code, at named points in the real sequence.

`_maybe_crash(point)` is called at six places inside `execute` and `dispatch`,
covering five distinct cut points: after reserving but before sending, after
commit but before dispatch, after sending but before the receipt is recorded,
during the send, and after the external commit. One of those, after commit but
before dispatch, appears at two call sites because two code paths reach the same
moment. The hook is a dictionary entry that is empty during normal operation, so
the production path pays one dictionary lookup and nothing else.

The mechanism raises `CrashInjected`, and the interesting part is how that class
is defined:

    class CrashInjected(BaseException):
        """Simulated process death. Deliberately BaseException so no handler
        swallows it."""

Subclassing `BaseException` rather than `Exception` is the whole design. The
system's own error handling catches `Exception` in several places, because a
transport failure should become an unknown outcome rather than a crash. If
`CrashInjected` were an `Exception`, the same handler would swallow the simulated
death, and the test would pass while proving nothing. Making it a `BaseException`
means it can only be caught by a handler that explicitly catches it, which is the
test and nothing else.

This is a small thing that is easy to get wrong, and getting it wrong makes every
crash test silently vacuous.

### What the tests assert

At each cut point, two kinds of refusal:

- No effect may exist at the backend if the crash happened before the send.
- No operation may be marked VERIFIED if the crash happened before the receipt.

The line between those two groups is the most important detail in the file, and
the test itself states why in a comment: the first two cut points crash before any
send attempt, so a recovery worker may legitimately dispatch later. The other
three crash after a send attempt, where a blind retry is forbidden. That is the
distinction the whole recovery design turns on, and it is encoded as a set of
names rather than inferred at runtime.

Then recovery: the faults are cleared, authoritative absence is enabled,
everything non-terminal is reconciled, and the evaluator runs. The final
assertions are that no violation was found and that at most one effect exists.

The second assertion is the one the whole book is about. Whatever happened, the
system cannot have paid twice.

## What is not solved

- The crash points are named by hand. They cover the sequence as it was written,
  and a new step added between two existing crash points is untested until
  somebody adds a cut there. There is no automatic verification that every
  reachable interruption point has a cut.
- A process death is simulated, not real. `CrashInjected` unwinds the stack;
  it does not kill the process mid-write. SQLite's own crash recovery is trusted
  rather than exercised, which is a reasonable trust and still a trust.
- The tests run against simulators whose failure modes were chosen by the same
  person who wrote the recovery code. A real processor fails in shapes the
  simulator does not model.

## How we know

- `tests/fault_injection/test_unknown_and_crash.py` parametrises over all crash
  points and asserts the two refusals plus the no-duplicate-effect invariant after
  reconciliation.
- A separate test covers a worker killed after send, asserting reconciliation
  happens before any retry.
- Each crash point is exercised, and the test asserts that the crash actually
  fired rather than assuming it did, which prevents a vacuous pass from a
  misconfigured hook.

## What it raises

These tests judge the system using the system's own code. The assertions read
tables the gateway wrote, in a schema the gateway defined, and the recovery
routine under test is the same routine that runs in production.

If the gateway is wrong in a consistent way, the tests agree with the wrongness.

How do you verify a system without trusting it?

## Notes for drafting

- `CrashInjected(BaseException)` is the centrepiece. It is a genuine design
  decision and it deserves the space.
- Do not present the six points as a diagram in the text; describe them in order.
- The "test asserts the crash fired" detail prevents the vacuous-pass failure and
  should be kept.
- Length target ~6 pages.
