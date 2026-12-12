# 11. What stops the system being flooded?

Chapter 10 ended with a partner submitting a conversation, an identity assertion
and a transcript through a door the system deliberately opened. That is one of four
ways in, alongside the customer portal, the agent's tool calls and the voice
bridge.

Four doors, each legitimate, each reachable. So what stops someone from using all of
them at once?

## The first answer

The first answer is not to worry about it. The system runs on a local machine,
behind a loopback address, in front of one customer. There is nothing to flood.

That is true of the demo and false of the next step. The moment the same code sits
behind a real deployment, limits that were unnecessary become the difference between
a slow afternoon and an outage.

The design question is not whether to have limits. It is what to tie them to.

## What the system does instead

### Limits are counted per scope, not per system

Four separate allowances, each refilling over time:

- Sixty requests per session, refilling at thirty a minute.
- Twenty actions per principal, refilling at ten a minute.
- Two hundred requests per address, refilling at a hundred a minute.
- Forty tool calls, refilling at twenty a minute.

The scoping is the interesting part. A single global allowance would let one angry
session starve every other customer, and a busy customer would be punished for
someone else's noise.

Four scopes mean exhausting one does not exhaust another. The per-tool allowance
also bounds the agent's own loop separately from the customer's requests, which
matters because an agent retrying a failing tool is its own kind of flood.

### A limit is not an accusation

The module states its purpose in a sentence worth keeping: limits bound resource
exhaustion without ever being a fraud determination. Hitting one produces a
retryable refusal and a route to a human. It never produces a permanent denial.

That is the same line the threat model draws about fairness. Being noisy, fast, or
unlucky enough to hit a ceiling is not evidence of wrongdoing.

You may be wondering why this deserves a section of its own. It does, because the
temptation is strong and it points the wrong way. A rate limiter is a convenient
place to put a suspicion score, and every system that does it ends up punishing the
customers who are most upset and most in a hurry. The customers, in other words,
who most need a person.

### Oversized requests are refused before being read

A request larger than a fixed size is refused on its length, before anything parses
it. That is a memory bound, enforced cheaply.

## The defect this chapter found

Writing this chapter meant reading the limiter closely, and there is a real problem
in it worth reporting.

Counting a request works like this. Read the current allowance from the database.
Work out how much has refilled since the last update. Subtract one. Write the new
figure back.

There is no transaction around that sequence, and no conditional check on the write.
Two requests arriving together can both read the same allowance, both subtract one
from it, and both write. One of the subtractions is lost.

In practice this means the limiter under-counts under concurrency. A burst of
simultaneous requests gets more through than the configuration says it should.

You may be wondering how serious this is. It is not an economic defect. No money
moves incorrectly. But it is the *same* bug the book spends chapter 6 explaining,
sitting in the module that is supposed to protect everything else, and it has no
test that would catch it.

The general lesson is uncomfortable and worth taking: the concurrency reasoning you
apply to money has to be applied to every piece of shared state. A counter is shared
state. So is a bucket. The fact that the value is a number of requests rather than a
number of dollars changes the consequence, not the mechanism.

## What is not solved

**There is no circuit breaker.** The threat model's wording once suggested one.
Reading the code, the budget module has counters and nothing else. A failing
downstream service keeps receiving attempts at the permitted rate, because nothing
notices that the last twenty attempts failed.

**The counters live per process and per database.** Two instances behind a load
balancer each keep their own, so the effective limit multiplies with the instance
count. A shared limit needs shared state, and that is a design decision this system
has not made.

**Nothing bounds work already in flight.** A limit controls the rate of new
requests. It does not control how many are concurrently waiting on a slow processor.
Under steady load and a slow back end, waiting work accumulates even when every
request was within the allowance.

**The voice path has a buffer cap but no separate allowance.** Audio buffers are
bounded, which bounds memory per session. Total voice load is not counted separately
from ordinary requests.

## How we know

The counting arithmetic has unit coverage: refill, subtraction, and the retryable
refusal.

The size cap is enforced in the request handler and exercised by tests that send
oversized requests.

Not covered, and this is the honest part: there is no concurrency test for the
limiter. The defect above is reported from reading the code, not from a failing
test, because no test exists that would fail.

## What it raises

The system has answers for customers, partners, imports, identity, claims,
concurrency, interruption and independence. Nearly every answer has been presented
as a deliberate design.

But a design assembled this carefully still has defects in it. Two are known and
documented. The limiter's counting is a third, found while writing this chapter.
None of them is the kind you find by worrying abstractly.

Three defects are now known and documented. They were not found by testing. That is the detail worth carrying into the next chapter.
