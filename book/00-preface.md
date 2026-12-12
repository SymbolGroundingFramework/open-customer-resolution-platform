# Preface

On the surface, this is a book about building a customer support system that
takes voice and chat conversations and acts on them against back-end
transactional systems. It covers the obvious pieces: understanding a customer,
deciding what they are entitled to, and pushing a change through to a payment
processor or a warehouse without losing money or going out of sync with them.

That is what you will be building, and the book will show you how one
implementation does it.

But go a level down and the real subject is one design question: how does a
system let an AI agent take an action that costs money, when the agent cannot be
trusted to know whether the action succeeded?

The first framing is the work. The second framing is why the work is hard, and
it turns out to reach almost everything above it: who is allowed to ask, what
they actually agreed to, what gets written down when the answer never arrives,
who checks the code that did the checking, and what happens when two requests
arrive at once.

## What this book is

It is an explanation of a worked design. A reference implementation exists, it
is open source under Apache-2.0, and the URL is at the end of this preface.
Every mechanism described here was built, tested and recorded, and where a claim
does not have that support, the text says so in the same paragraph.

It is not a product announcement, and it is not a proposal for a standard. The
design has never been deployed against real customers. Its identity provider is
a mock, its retailer is fictional, and several of its own acceptance scenarios
were never executed. The repository publishes a document listing exactly those
gaps, and the last chapter of this book is built around them.

The reason to read a design that admits its limits is that you can check it.

## The rule it argues

One rule runs through the whole book, and every chapter is a consequence of it:

**The model proposes. Deterministic code decides.**

That sentence is easy to agree with and hard to build, because the hard
questions are not about the separation. They start immediately after the
decision to act: what exactly did the customer agree to, what do you write down
when the answer never arrived, how do you know the effect happened, who checks
the code that did the checking, and what happens when a second request arrives
while the first is still unknown.

Those are the chapters.

## How the book is organized

Each chapter asks one question and answers it. The answer raises the next
question, and the following chapter takes that up. There is no collection of
independent essays here and nothing is held back for a later reveal: the answer
to the question in the heading appears in that chapter.

The order matters, and it is not arbitrary. Chapter 6 depends on chapter 4
because you cannot reason about two concurrent refunds until you have a state
for "we do not know yet." Chapter 8 depends on chapter 7 because there is
nothing to independently verify until there are failures being tested. Building
the same design in a different order produces the same pieces and a system that
does not work.

## What you need to bring

Nothing beyond ordinary curiosity about distributed systems. You do not need to
know the codebase, and you do not need to read the code to follow the argument.
Code appears where the code is the evidence: where a specific line is what makes
the claim true, showing it is faster than describing it.

You should be comfortable with the idea that a network call can time out, that
a database write can succeed without your process learning about it, and that
two requests can arrive at the same moment. Those three facts are the entire
source of difficulty in this problem. Everything else is bookkeeping.

## A note on what is not here

This is not a guide to prompt engineering, model selection, or agent
orchestration frameworks. Those are upstream concerns. This book starts at the
moment an agent has already decided what it wants to do, and asks what has to
be true for that decision to be allowed to affect the world.

## The reference implementation

The code is at:

    https://github.com/SymbolGroundingFramework/open-customer-resolution-platform

Apache-2.0. Pure Python standard library, no runtime dependencies, Windows and
Linux. The document to read alongside this book is `docs/release_evidence.md`,
which records what was executed and, in the same file, what was not.

If you find that this book disagrees with the code, the code is right and the
book is out of date. Tell me, and I will fix the book.
