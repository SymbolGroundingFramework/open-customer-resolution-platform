# 7. How do you test a failure you cannot reliably cause?

Chapter 6 ended with a process dying between reserving and dispatching, leaving a
held reservation and an operation part-way through. Nothing argued so far says
whether recovery puts the system back into a correct state, or only into a
plausible-looking one.

So how do you test a failure you cannot reliably cause? You cannot wait for a real
crash at the right microsecond, and you cannot ship on the hope that it never
happens.

## The first answer

The first answer is to test around the boundary. Replace the payment client with a
fake, make it fail, assert the code handled the failure. This is the standard
approach, taught in every testing guide, and it tests the wrong layer.

It fails for two reasons.

A fake at the boundary replaces the code under test at the point most likely to be
wrong. The interesting question is not whether the timeout handler handles
timeouts. It is whether the reservation was written before the request went out,
and whether the receipt is recorded before the effect is believed. A fake at the
client boundary says nothing about either.

The second failure is deeper. The interruptions that matter are not errors. They
are process deaths. No handler runs, no cleanup happens, and the transaction is
whatever the database left on disk when the process stopped existing. A fake that
raises an error exercises a path the system will not be on in the case that costs
money.

## What the system does instead

The interruption points are inside the shipped code, at named moments in the real
sequence.

    one refund, in order:

      reserve --> commit --> dispatch --> send --> receipt --> mirror
         |          |           |          |         |
        (1)        (2)          (2)       (3)(4)     (5)

Read it left to right. Five moments where the process can be stopped:

1. After the reservation is written, before anything is sent. Nothing has left.
2. After commit, before dispatch. This one appears at two places in the code,
   because two paths reach the same moment. Still nothing has left.
3. After the send returns and before the receipt is recorded.
4. During the send itself, where the effect may have happened and the answer been
   lost.
5. After the external commit, before the receipt is written.

Points three and four sit at almost the same place, and the difference between them
is whether the send completed. Both are after an attempt, which is what matters.

The mirror step at the far right has no interruption point. It is deliberately
outside the injection sequence, because it runs only after verification.

The labelling is not in tidy numerical order because the moments are not tidy. What
matters is not the number but the side of the send.

Points one and two happen before anything leaves. Points three, four and five
happen after a send was attempted, and there the rules are much stricter.

When a test chooses a moment, the code stops there and the system is left in
whatever state it had reached. The test then asks what the system believes.

This is the part worth pausing on. The interruption points are not in the test
file. They are in the code that ships.

The test does not simulate what it hopes the system does. It stops the system at
the moment in question and then asks the system what it knows. That is worse for
elegance and better for honesty, because a harness living outside the code can only
interrupt at boundaries the author already thought of.

### The detail that makes or breaks the whole thing

There is a trap here, and it is the kind that leaves every test green while proving
nothing.

The system catches ordinary errors in several places. It has to. A transport
failure should become an unknown outcome rather than crash the process.

Now consider what a simulated crash looks like to that same error handling. If the
simulated death were an ordinary error, the handlers would catch it, convert it
into an unknown outcome, and carry on. The test would then pass, because the system
behaved reasonably. It would pass while never having tested anything.

The fix is a single choice about what kind of thing the simulated death is. It is
declared as the kind of failure that ordinary error handling cannot catch. Only
something that explicitly asks for it will see it. Nothing in the shipping code
asks. The test does.

That is the difference between a crash test that proves something and one that
proves nothing, and it lives in one line of a class declaration.

You may be wondering what happens if someone later adds a catch-all handler. If it
catches ordinary errors, the simulated death passes through it untouched and the
tests stay honest. If someone deliberately writes a handler for the fatal category,
the crash tests quietly stop working. That is worth a comment in the code, and the
code has one.

### What the tests assert

Two groups of assertions, and the line between them is the design.

At the first two moments, nothing has been sent. So the tests check that no effect
exists at the processor and that no operation claims to be verified. A recovery
worker is then free to dispatch later, because nothing went out.

At the other three, a send was attempted. Here the rule reverses. A blind retry is
forbidden, because the effect may already exist.

After that comes recovery. Faults are cleared, authoritative absence is permitted,
every unfinished operation is reconciled, and the independent evaluator runs. Then
two final assertions: no violation was found, and at most one effect exists.

That second one is the assertion the entire book serves. Whatever happened, the
system cannot have paid twice.

The suite also checks that the crash actually fired. Without that, a misconfigured
test would go green having interrupted nothing, which is the same trap in a
different costume.

## What is not solved

**The moments are chosen by hand.** They cover the sequence as it was written. A
step added later, between two existing moments, is untested until somebody adds an
interruption there. Nothing notices the gap automatically.

**The death is simulated, not real.** The simulated crash unwinds the stack. It
does not kill the process mid-write. The database's own crash recovery is trusted
rather than exercised, which is a defensible trust and still a trust.

**The simulators were written by the same people as the recovery code.** A real
processor fails in shapes the simulator does not model, and the recovery logic has
only met the shapes somebody thought to simulate.

## How we know

The fault-injection suite parametrises over every interruption point. It asserts
the refusals, the reconciliation, and the no-duplicate-effect rule after recovery.

A separate test covers a worker killed after the send, asserting that
reconciliation happens before any retry. That is the case where a blind retry is
most tempting and most expensive.

The crash-fired assertion prevents a test that silently interrupts nothing.

## What it raises

These tests judge the system using the system's own code.

The assertions read tables the gateway wrote, in a schema the gateway defined. The
recovery routine being tested is the same routine that runs in production. If the
gateway is wrong in a consistent way, the tests agree with the wrongness.

A crash test that only ever asks the system to grade its own answer is stronger
than nothing, and it is not independent.

Which means this chapter proves the system agrees with itself. That is not the same as being right.
