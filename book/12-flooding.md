# 12. What stops the system being flooded?

Chapter 11 ended with a partner submitting a conversation, an identity assertion
and a transcript through a door the system deliberately opened. That is one of
four ways in, alongside the customer portal, the agent's tool calls and the voice
bridge.

Four doors, each legitimate, each reachable. So what stops someone from using all
of them at once?

## The first answer

The first answer is not to worry about it. The system runs on a local machine, on
a loopback address, in front of one customer. There is nothing to flood.

That is true of the demo and false of the next step. The moment the same code sits
behind a real deployment, the budgets that were unnecessary become the difference
between a slow afternoon and an outage. The design question is not whether to have
limits but what they should be tied to.

## What the system does instead

### Token buckets, scoped separately

Four budgets, each a token bucket with a capacity and a refill rate:

- `session_requests` -- 60 requests, refilling at 30 per minute.
- `principal_actions` -- 20 actions, refilling at 10 per minute.
- `ip_requests` -- 200 requests, refilling at 100 per minute.
- `tool_calls` -- 40 calls, refilling at 20 per minute.

The scoping is the interesting part. One bucket across everything would let a
single angry session exhaust the budget for every other customer. Four scopes mean
exhausting one does not exhaust another, and the per-tool bucket bounds the agent's
own loop separately from the customer's requests.

### Budgets are not fraud determinations

The module states its purpose in a sentence worth keeping: budgets bound resource
exhaustion without ever being a fraud determination. Exhausting a budget yields a
retryable refusal and an appeal or handoff path, never a silent denial.

That distinction is the same one the threat model makes about fairness. Being
noisy, fast, or unlucky enough to hit a limit is not evidence of wrongdoing. A
system that treats rate exhaustion as suspicion ends up punishing the customers who
need help most urgently.

### A body cap

Requests larger than a fixed limit are refused before they are parsed. The limit is
a memory bound and it is enforced by length check rather than by reading the body
and hoping.

## What is not solved

**There is no circuit breaker.** The threat model's wording suggested one; reading
the code, the budget module has token buckets and nothing else. Repeated
downstream failures are not short-circuited, so a broken processor will keep
receiving attempts at the permitted rate. This is a real gap between the design
document and the implementation, and it is the kind of thing worth checking rather
than assuming.

**Budgets are per process and per database.** Two instances of the system behind a
load balancer would each keep their own buckets, so the effective limit multiplies
with the instance count.

**Nothing limits work in flight.** A budget bounds the rate of new requests. It
does not bound how many are concurrently blocked waiting on a slow processor. A
slow backend under steady load can accumulate waiting work even at a compliant
request rate.

**The voice path has its own buffer limit but no separate budget.** Audio buffers
are capped, which bounds per-session memory. Aggregate voice load is not budgeted
separately from requests.

## How we know

The rate limiter has unit coverage: the bucket arithmetic, the refill, and the
retryable refusal.

The body cap is enforced in the request handler and exercised by tests that send
oversized requests.

Not covered: a load test at realistic concurrency. The numbers above are
configuration, and nothing in the repository shows where they stop being adequate.

## What it raises

The system has answers for customers, partners, imports, identity, claims,
concurrency, crashes and independence. Every answer so far has been presented as a
deliberate design.

But a design assembled this carefully still has defects in it, and the ones worth
knowing about are not the theoretical ones.

Where did this system get it wrong?
