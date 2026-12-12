# Preface

You are probably building, or about to build, a customer support system where a
machine talks to people and then does things on their behalf. It listens to a
customer, works out what they want, and then refunds money, changes an order,
closes a case.

The talking part is largely solved. Speech recognition is good now, and so is
synthesis. Language models can hold a conversation well enough that customers
stop noticing.

The doing part is not solved, and it is where this book lives.

## The part that bites

Here is the shape of the problem. An agent decides a customer should be refunded.
It calls a tool. The tool sends a request to a payment processor.

The processor does not answer.

Not an error. Not a refusal. The connection opens, the request goes out, and then
nothing happens until something gives up.

Now what does your system write down?

If it records a failure, the customer retries, the retry succeeds, and they have
been refunded twice. If it records a success, the customer is told the money is
coming, and it never moves. Either way the system stated something it could not
know.

This is not a rare edge case. It is a Tuesday. Every system that moves money
across a network meets it, and most of them meet it by guessing.

## What this book is about

On the surface, this is a book about building a customer support system that takes
voice and chat and acts on what it hears against back-end systems: understanding a
customer, deciding what they are entitled to, and pushing a change through to a
payment processor or a warehouse without losing money or drifting out of sync.

That is the work, and the book shows how one implementation does it.

Go one level down, and the real subject is a single design question. How does a
system let an AI agent take an action that costs money, when the agent cannot be
trusted to know whether the action succeeded?

The first framing is the job. The second is why the job is hard, and it reaches
almost everything above it: who is allowed to ask, what they actually agreed to,
what gets written down when the answer never arrives, who checks the code that did
the checking, and what happens when two requests arrive at once.

## What you are holding

An explanation of a worked design. A reference implementation exists, it is open
source under Apache-2.0, and the address is at the end of this preface.

Everything described here was built, tested and recorded. Where a claim does not
have that support, the text says so in the same paragraph rather than burying it.

It is not a product announcement and not a proposal for a standard. The design has
never been deployed against real customers. Its identity provider is a mock, its
retailer is fictional, and several of its own acceptance scenarios were never
executed. The repository publishes a document listing exactly those gaps, and the
final chapter is built around them.

The reason to read a design that admits its limits is that you can check it.

## The rule it argues

One rule runs through everything, and every chapter is a consequence of it:

**The model proposes. Deterministic code decides.**

That sentence is easy to agree with and hard to build, because the hard questions
are not about the separation. They start immediately after the decision to act.

What did the customer actually agree to? What do you record when the answer never
arrived? How do you know the effect happened? Who checks the code that did the
checking? What happens when a second request arrives while the first is still
unknown?

Those are the chapters.

## How it is organized

Each chapter asks one question and answers it. That answer raises the next
question, and the next chapter takes it up.

Nothing is held back for a later reveal. The answer to the question in the heading
appears in that chapter, not three chapters later.

The order is not arbitrary. Chapter 6 depends on chapter 4, because you cannot
reason about two concurrent refunds until you have a state for "we do not know
yet". Chapter 8 depends on chapter 7, because there is nothing to verify
independently until there are failures being tested.

Building the same design in a different order gives you the same pieces and a
system that does not work.

There are fourteen chapters, in four movements. The first is what the customer
experiences. The second is what has to be true before money can move: authority,
consent, the unknown, the second record, concurrency, and the proof that it holds
under interruption. The third is the judgement around it: the rules, the people
allowed to override them, the partner door, and the limits. The fourth is what went
wrong and what is still unproven.

Two appendices follow. The first is a map of where the decisions live in the code,
for readers who will work in it. The second is fifteen invariants, reproduced from
the system's specification, which is the shortest version of this book's argument
that exists.

If you have an hour and you want the argument without the detail, read the fourth
movement first. Chapters 12, 13 and 14 are the honest ones.

## What you need to bring

Curiosity about distributed systems, and nothing else. You do not need to know the
codebase, and you do not need to read code to follow the argument. Code appears
where a specific line is what makes a claim true; showing it is faster than
describing it.

You should be comfortable with three facts. A network call can time out. A
database write can succeed without your process learning about it. Two requests
can arrive at the same moment.

Those three facts are the entire source of difficulty here. Everything else is
bookkeeping.

## What is not here

This is not a guide to prompt engineering, model selection, or agent frameworks.
Those are upstream. This book starts at the moment an agent has already decided
what it wants to do, and asks what has to be true before that decision is allowed
to change the world.

## The code

    https://github.com/SymbolGroundingFramework/open-customer-resolution-platform

Apache-2.0. Python standard library only, no runtime dependencies, Windows and
Linux. The document to read alongside this book is the release evidence file in
the repository, which records what was executed and, in the same place, what was
not.

If this book disagrees with the code, the code is right and the book is out of
date. Tell me, and I will fix the book.
