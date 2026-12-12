# 1. What does this feel like from the customer's side?

Three complaints about automated support come up constantly, and they are worth
taking at face value before any architecture is discussed.

The first is comprehension. A customer calls support, reaches a voice that is
not from anywhere near them, and cannot follow it. Offshore service centres
save money, and the voice that results costs the customer attention on every
sentence.

The second is interruption. The customer starts talking over the agent, and the
system goes quiet for a long moment while something resets. Then it either
resumes the answer they were trying to stop, or asks them to repeat themselves.

The third is waiting. The customer finishes a sentence and then sits in silence
while the system thinks.

These are usually treated as user-experience problems, to be solved with
tuning. They are better understood as questions about what the system knows and
when. The three have very different answers, and it is worth separating them
now, because everything later in this book exists downstream of them.

## The accent

The complaint is real, and the usual framing is wrong in an important way. The
problem is not that a machine has an accent. The problem is that the accent was
chosen by someone optimising a cost centre, not by anyone who has to listen to
it.

When speech synthesis runs on the device or on a server you control, the voice
is a file. It is not a carrier default, not a vendor's catalogue, and not a
consequence of where the work was outsourced. The voice that speaks to
customers can be selected by whoever owns the customer relationship.

That is a genuine advantage of local speech, and it is worth stating precisely
rather than overselling. In the reference implementation, speech output is a
Piper voice model, discovered from a file path or a directory. Nothing in the
code maps a customer's region to a voice. If you want a customer to hear a
voice from their region, you either ship that voice and configure it, or you add
the routing yourself. The system gives you the control, not the policy.

So the honest summary is: local speech removes the reason the bad accent
existed, and hands the choice to the people who should have had it. It does not
choose for them.

## The interruption

This one is a design failure, and the code addresses it directly, so it is
worth walking through.

Consider what happens when a customer interrupts. The obvious implementation
stops the audio and returns to listening. That is the audio half of the
problem. The other half is the text generation that was already running behind
the audio.

If you stop playback but do not cancel the generation, the model finishes the
answer the customer interrupted. That answer is then spoken, late, over
whatever the customer is now saying. From the customer's side this presents as
the system being unable to hear them: they spoke, the agent went quiet, and then
it carried on as though nothing had happened.

The pause itself usually comes from the same place. If the system treats an
interruption as a shutdown and restart, it has to re-establish the model call,
and the customer listens to the cost of that restart.

The reference implementation does it differently. Each agent utterance is
tracked as a generation with an identity, and an interruption cancels that
specific generation rather than tearing down the session. When an utterance is
classified as substantive, playback stops and the generation is marked
cancelled, and the system records the stop along with how much of the answer had
already been heard. Because the session is untouched, the next turn starts
immediately rather than after a reconnect.

One thing the implementation is careful about, and it is worth quoting because
it is a decision rather than an accident: interrupting cancels speech only. It
does not cancel transactions. A customer saying "stop" while the agent is
mid-sentence ends the sentence, and does not unwind a refund that was already
dispatched. Those are different kinds of stopping and conflating them would be
a safety defect.

There is a second distinction that matters more than it first appears. A
customer saying "mm-hmm" or "right" while the agent talks is not interrupting.
Treating every noise as an interruption produces an agent that stops constantly
and cannot finish a sentence. The implementation classifies utterances, and a
backchannel does not end the customer's turn: it is acknowledged and the agent
continues.

That classification is a fixed list of short tokens and phrases, checked
against utterance length. It is not acoustic analysis, and it will not
distinguish a contemplative "hmm" from a skeptical one. If a customer says
"yeah" to mean "I disagree," the system will take it as encouragement. That is
a real limitation, stated here because it will matter to anyone building this,
and because the code's approach to it, a word list, is the kind of thing that
looks brittle in production and is much harder to replace than it looks.

What the interruption handling does solve is the structural problem: an
interrupted answer cannot be delivered later, because it no longer exists.

## The waiting

This is the least solvable of the three with the approach here, and the most
honest to state plainly.

Where latency accumulates is not mysterious. The customer's speech must be
transcribed, the transcript must be carried into a model turn, the model may
call a tool, the reply must be synthesised to speech, and the first audio must
start playing. Each hop adds time. If the model runs behind a network call to
someone else's servers, that hop tends to dominate everything else.

Running the model locally removes that hop. The transcription, the model turn
and the synthesis all happen on the same machine, and no round trip to a
provider sits in the middle. This is the main structural reason to run
inference locally for voice, and it has nothing to do with safety: it is about
the customer hearing an answer while it is still useful.

Beyond that, the reference implementation records what it measures. Speech
recognition returns a latency figure, text synthesis is timed, and the agent
turn is timed, and those samples are written to a table rather than merely
logged. The voice contract states the targets the design aims at. What the
repository does not contain is a measured run against a real microphone on real
hardware, because that run was never performed.

That distinction is the one to carry forward. Timings that are recorded are not
the same as timings that are met. This book will keep returning to it: a
number in a log records what happened, and a number in a contract records what
was intended, and confusing the two is how systems acquire claims they never
earned.

## What these three have in common

The accent problem is about who chooses. The interruption problem is about what
the system knows is still in flight. The waiting problem is about what the
system can promise and what it has actually measured.

Each of them is a question of state: who decided, what is pending, what was
observed. None of them is solved by making the model better.

That is the pattern the rest of the book follows.

And it raises the first architectural question. These three complaints are all
about what the system does while it is talking. But a support system does not
only talk. It refunds money, changes orders, and closes cases. The moment it
can do those things, a fourth category appears that none of the three above
covers, and it is worse than all of them: the customer is told something
happened, and it did not.

Where does the authority to do anything live?
