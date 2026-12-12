# 1. What does this feel like from the customer's side?

Three complaints about automated support come up constantly, and they are worth
taking at face value before any architecture is discussed.

The first is comprehension. A customer calls support, reaches a voice that is not
from anywhere near them, and cannot follow it. Offshore service centres save
money, and the voice that results costs the customer attention on every sentence.

The second is interruption. The customer starts talking over the agent, and the
system goes quiet for a long moment while something resets. Then it either
resumes the answer they were trying to stop, or asks them to repeat themselves.

The third is waiting. The customer finishes a sentence and then sits in silence
while the system thinks.

These are usually treated as user-experience problems, to be solved with tuning.
They are better understood as questions about what the system knows and when. The
three have very different answers, and it is worth separating them now, because
everything later in this book exists downstream of them.

## The accent

The complaint is real, and the usual framing is wrong in an important way. The
problem is not that a machine has an accent. The problem is that the accent was
chosen by someone optimising a cost centre, not by anyone who has to listen to it.

When speech synthesis runs on a machine you control, the voice is a file. It is
not a carrier default, not a vendor's catalogue, and not a consequence of where
the work was outsourced. The voice that speaks to customers can be selected by
whoever owns the customer relationship.

That is a genuine advantage of running speech locally, and it is worth stating
precisely rather than overselling. In the system this book describes, speech
output is a voice model discovered from a file path or a directory. Nothing in the
code maps a customer's region to a voice. If you want a customer to hear a voice
from their region, you ship that voice and configure it, or you add the routing
yourself. The system gives you the control. It does not make the choice.

So local speech removes the reason the bad accent existed, and hands the choice
to the people who should have had it. That is the whole of the claim.

You may be wondering whether this is a disguised argument for running everything
on premises. It is not. A cloud provider will happily let you choose a voice too.
The difference is who owns the decision. If a voice lives in a file you control,
nobody can change it under you in a pricing update.

## The interruption

This one is a design failure, and the code addresses it directly, so it is worth
walking through.

Consider what happens when a customer interrupts. The obvious implementation
stops the audio and returns to listening. That is the audio half of the problem.
The other half is the text generation already running behind it.

If you stop playback but do not stop the generation, the model finishes the answer
the customer interrupted. That answer is then spoken, late, over whatever the
customer is now saying. From their side it looks like the system cannot hear them:
they spoke, the agent went quiet, and then it carried on as though nothing had
happened.

The pause comes from the same place. If the system treats an interruption as a
shutdown and restart, it has to re-establish the model call, and the customer
listens to the cost of that restart.

The system this book describes does neither. Each thing the agent says is tracked
as a unit with its own identity, and an interruption cancels that unit rather than
tearing down the session. When what the customer said is judged substantive,
playback stops, the answer is marked cancelled, and the system records how much of
it had already been heard. Because the session itself is untouched, the next turn
starts immediately rather than after a reconnect.

One detail is worth quoting, because it is a decision rather than an accident:
interrupting cancels speech only. It does not cancel transactions. A customer
saying "stop" while the agent is mid-sentence ends the sentence, and does not
unwind a refund that was already dispatched. Those are different kinds of
stopping, and confusing them would be a safety defect.

There is a second distinction that matters more than it first appears. A customer
saying "mm-hmm" or "right" while the agent talks is not interrupting. Treating
every noise as an interruption produces an agent that stops constantly and cannot
finish a sentence. So utterances are sorted into kinds, and a backchannel does not
end the customer's turn. It is acknowledged, and the agent continues.

You may be wondering how a machine tells an encouraging noise from a skeptical one.
Here it does not. The sorting is a fixed list of short words and phrases, checked
against how long the utterance was. It is not acoustic analysis. A customer who
says "yeah" to mean "I disagree" will be taken as encouragement. That is a real
limitation, and it is the kind that looks manageable from a distance and turns out
to be hard to replace once it is in front of customers.

What the interruption handling does solve is the structural part: an interrupted
answer cannot be delivered later, because by then it no longer exists.

## The waiting

This is the least solvable of the three, and worth stating plainly.

Where the time goes is not mysterious. The customer's speech has to be transcribed.
The transcript has to be carried into a model turn. The model may call a tool. The
reply has to be synthesised back into speech. Then the first audio has to start
playing. Every one of those steps adds time, and if the model sits behind a network
call to someone else's servers, that step tends to swallow everything else.

Running the model locally removes that step. Transcription, the model turn and
synthesis all happen on one machine, with no round trip to a provider in the
middle. This is the main structural reason to run inference locally for voice, and
it has nothing to do with safety. It is about the customer hearing an answer while
it is still useful.

Beyond that, the system records what it measures. Speech recognition reports how
long it took, synthesis is timed, the agent turn is timed, and those samples go
into a table rather than a log line. The voice contract also states the targets
the design aims at.

Here is where you should be suspicious, and the book will keep returning to it. A
recorded timing is not a met target. The repository contains measurements and
stated targets. It does not contain a run against a real microphone on real
hardware, because that run was never performed. If somebody tells you this system
hits a latency goal, ask which of those two numbers they are quoting.

## What these three have in common

The accent problem is about who chooses. The interruption problem is about what
the system knows is still in flight. The waiting problem is about what the system
has measured versus what it has promised.

Each is a question of state: who decided, what is pending, what was observed. None
of them is solved by making the model better.

That is the pattern the rest of the book follows.

And these three all concern what the system does while it is talking. A support
system does not only talk. It refunds money, changes orders, and closes cases.

The moment it can do those things, a fourth kind of failure appears. None of the
three above covers it. It is worse than all of them: the customer is told
something happened, and it did not.

Three complaints about how it sounds, and one about whether it happened at all. The first three have partial answers. The fourth has not been addressed once in this book, because nothing so far decides anything.
