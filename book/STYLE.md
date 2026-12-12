# Writing style guide

Applies to every chapter of this book. These rules are not preferences; they
are the standard the text is held to.

## The six prohibitions

**1. No academic posturing.** No taxonomy invented for the occasion, no
framework labels, no "we propose a methodology." Explain in plain sentences.
The subject is difficult enough without the vocabulary being difficult too.

**2. No carnival barker.** Nothing is promised in place of being delivered.
No "what you are about to learn," no "this changes everything," no exclamation.
If a sentence exists to raise the reader's pulse rather than to convey
information, it is deleted.

**3. No cryptic terse slogan writing.** Short does not mean portentous. One
sentence paragraphs are used for emphasis, rarely, and only when the sentence
carries real weight. T-shirt phrasing in a technical explanation is indecision
wearing a costume.

**4. Normal person speech.** Write the way a competent colleague explains
something at a whiteboard. Contractions are fine. Plain verbs are preferred.
Words like "utilize," "leverage" and "robust" are replaced with the word that
means what is intended.

**5. No manufactured drama.** No staged scenes, no invented customers, no
fabricated near-misses. The example below is a rejection, not a model:

> A customer asks for an $89.95 refund on a jacket. The agent checks the order,
> confirms it is inside the return window, and proposes the refund. Then the
> payment processor takes thirty seconds to answer. Not an error. Not a
> rejection. Just nothing.

That passage stages a scene that never happened and lands a dramatic beat. If a
real customer did, or a real processor did, the sentence says so. Otherwise
the text describes the class of situation directly.

**6. No invented statistics.** No latency figures, no test counts offered as
evidence of quality, no percentages. Numbers appear only when they are
structural and checkable: five properties, seven decision points, six crash
points, sixteen threat rows. If a number would need a footnote to defend it, it
does not belong in the sentence.

## What replaces the drama

The book's tension comes from a real place: a stated rule whose implementation
drifted, a design decision argued and reversed, a limit admitted. These are
true, specific and checkable, and they do more work than invented tension ever
could. When the text needs weight, it uses one of those.

## The chapter shape

Each chapter follows the same five beats. This is a guide, not a straitjacket:
where a chapter genuinely needs a different route (the defect chapter reads as
two short cases, for instance), take it. But the beats are the default because
they are what keep six pages dense.

1. State the question in one or two sentences.
2. Describe the design an experienced person would reach for first, and the
   specific way it fails.
3. Explain what the code does instead, in ordinary language, showing code only
   where the code is the evidence.
4. Say how we know it works, including the part that is not proven.
5. Raise the question the next chapter answers.

The fifth beat is what gives the book forward motion. A chapter that ends on a
summary breaks the chain and is rewritten.

### Chapter outline template

Before drafting a chapter, write its outline in this form. One page, no more.
If the outline needs two pages, the chapter is two chapters or the argument is
unclear.

    # Chapter N. <The question, as the heading>

    ## The question
    One or two sentences. What is unresolved at the end of the previous chapter?

    ## The first answer, and why it fails
    The design a competent engineer reaches for. Where it breaks, specifically.
    Usually one sentence describing the break, then two or three explaining why
    it is not obvious in advance.

    ## What the system does instead
    The mechanism, in the order the reader needs it. List the named parts:
    functions, states, tables, constants. This is where code excerpts are chosen.

    ## What is not solved
    The honest remainder. What this mechanism does not do, or does only partly.
    Never omit this section; if there is nothing honest to put here, the claim in
    the previous section is probably overstated.

    ## How we know
    The test, invariant, or recorded run that supports the claim. Name the
    artefact (test file, table, document section). If support is partial, say
    what is missing.

    ## What it raises
    One sentence, phrased as a question. This becomes chapter N+1's heading.

### Chapter anatomy, by page

For a six-page chapter, the beats occupy roughly:

- Opening question and the failure of the first answer: 1.5 pages
- What the system does instead: 2.5 pages
- What is not solved: 0.5 page
- How we know: 1 page
- What it raises: 0.5 page

If "what the system does instead" is running long, the chapter is explaining two
mechanisms and should be split. If "what is not solved" disappears, the chapter
has become a sales pitch.

### Chapter opening, second person or first

Address the reader directly when describing what they will face ("if you stop
playback but do not cancel the generation..."). Use first person only for things
that were actually done during this work ("auditing for something else, I found
this in a display helper"). Never use first person for decisions the code's
author made before this book existed; describe those as the system's choices.

## The two-level framing rule

This rule governs the preface above all, but it applies to any place the book
describes its own subject: chapter openings, back-cover copy, the introduction
to a section.

**State the surface first, then the depth. Never the depth alone.**

The surface is the work a reader might come here to do: build a customer support
system that handles voice and chat, and that acts on what it hears against
back-end transactional systems. That is what the book visibly contains, and
naming it is what tells a reader whether the book is for them.

The depth is the one design question underneath: how does a system let an agent
take an action that costs money, when the agent cannot be trusted to know
whether the action succeeded? That is why the work is hard, and it is the thread
connecting chapters that would otherwise look unrelated.

Stating the depth alone is a specific failure with a specific cost. It makes the
book sound narrower than it is, and it is also inaccurate: identity, assurance,
claims and provenance, partner handoffs and rate limiting are all in these pages,
and none of them is "did the action succeed." A reader who came to build the
surface system would not recognize their problem in the depth framing, and a
reader who wants the depth would not know the book has practical detail.

The shape, in practice:

1. "On the surface, this is a book about ..." and then the concrete thing built.
2. "But go a level down, and the real subject is ..." and then the design
   question.
3. One sentence connecting them: the first is the work, the second is why the
   work is hard.

This is not a marketing frame and it is not a hedge. It is a description of what
the book actually contains, written in the order a reader encounters it.

## No forward references to unwritten parts

Do not write "the figure on the next page," "as we will see in chapter 9," or
"the URL is on the following page" unless the thing referred to already exists
in the manuscript. A promise about a page the reader cannot yet turn to is the
same failure as manufactured drama: it asks for credit before delivery.

If a reference is needed, point at a section that exists, or move the material
to where it is needed.

## Sentences

Vary length. A longer sentence establishes context; a shorter one lands an
implication. Uniform sentence length is the most reliable way to make clear
prose unreadable.

Prefer concrete nouns and active verbs. Name the actor. "The gateway records
the outcome" rather than "the outcome is recorded."

Technical terms are introduced when the explanation needs them, not in advance
and not in a glossary. Describe the function first, then name it.

## Claims

Every claim of fact is either traceable to the code, to a recorded run, or
plainly marked as judgment. "In my reading of this code" is acceptable where
the claim is interpretive. Stating an opinion as a finding is not.

Limits are stated where the claim is made, not collected in an appendix. A
chapter that overstates its own case and corrects it in the closing section has
already lost the reader's trust.

## Things to avoid that are easy to slip in

- Em dashes used as a substitute for deciding where the sentence ends.
- Three-item lists where one item was the actual point.
- "Simply" and "just" before any sentence describing something users find hard.
- Summarizing the previous chapter in the opening paragraph.
- Ending a chapter with "and that's why X matters."
