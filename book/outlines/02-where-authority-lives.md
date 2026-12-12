# Chapter 2 outline -- Where does authority live?

## The question

Chapter 1 ended on the fourth kind of complaint: the customer is told something
happened, and it did not. Nothing in accent, interruption or latency work
prevents that. So: when an agent wants to change something in the world, where
is the decision made, and what is the model allowed to touch?

## The first answer, and why it fails

The first answer is "give the model good tools and a good system prompt." Describe
the tool-calling model: the agent gets a JSON schema of allowed operations, the
provider enforces the schema, the prompt says not to do dangerous things.

Why it fails, specifically: schema enforcement constrains *shape*, not *authority*.
A perfectly shaped refund request for the wrong amount, the wrong order, or no
consent at all passes every validation the provider does. The model is also the
component most exposed to adversarial text, and the tool boundary gives it a
wider surface rather than a narrower one.

Second failure, less obvious: even a correct tool call does not tell you whether
the effect happened. That is chapter 4's territory and should be foreshadowed,
not solved here.

## What the system does instead

The gateway. Be precise and honest, because the naive version of this section is
where the book could mislead:

- Describe `ActionGateway.propose` and `execute` as the only path that can write
  business state. Name the tables they own: `operations`, `reservations`,
  `refunds`, `exchanges`, plus the audit log.
- Describe what the agent actually holds. It has a database connection and uses
  it for reads (`_own_order`, `_normalize_order_id`, catalog lookups,
  entitlement reads) and for exactly one write: deleting a throwaway proposal
  row created during an eligibility probe. That write is not an effect and the
  code comments why it exists. State this plainly -- the interesting claim is not
  "the agent has no database handle," it is "no path from the agent to a
  business effect bypasses the gateway."
- The allowlist: `ToolCatalog` rejects any tool name not registered, and any
  argument not declared in that tool's schema (the
  `arguments_not_allowed` refusal). This is the mechanism that stops the model
  from inventing fields.
- Untrusted text: order notes, catalog copy, imported partner conversation all
  arrive as data. The prompt does not treat them as instruction, and the tools
  that read them return strings. Mention that the independent evaluator's
  existence is what makes a strong claim about this checkable (chapter 8).

## What is not solved

- The wall does not define a legitimate action. It stops the model from writing
  arbitrarily; it does not know what the customer is entitled to.
- The agent's direct database reads mean the model's *view* of state comes from
  code paths outside the gateway. A read can be stale relative to a mutation in
  flight.
- Tool argument allowlisting constrains field names, not field values. A
  permitted `amount_minor` of the wrong size passes the allowlist; only the
  gateway's policy check catches it.
- Prompt-injection resistance is a property of how prompts are built, not a
  proof. The reference implementation states this as a residual risk rather
  than a solved problem.

## How we know

- `tests/protected/test_adversarial_campaign.py` -- attack schedules that assert
  zero unauthorized effects and `p0_count == 0` from the oracle.
- The threat model rows on prompt injection and cross-account probing name the
  protected tests that cover them, and name the ones that are advisory only.
- Evidence: the register marks prompt-injection prevention as deterministic with
  an advisory detector, which is a claim about mechanism, not about proof.

## What it raises

A wall decides who may act. It says nothing about what a legitimate act looks
like -- amount, target, and the basis for it. So what exactly did the customer
agree to, and how does the system know the agreement applies to this request?

## Notes for drafting

- Do not open on the jacket scene (prohibited).
- Avoid the phrase "no database handle" -- it is false here.
- The honest centrepiece is the distinction between *a write* and *an effect*.
  That distinction is worth a paragraph of its own.
- Length target: ~6 pages. If the `ToolCatalog` section grows past 2 pages, fold
  the detail into chapter 11 where tool exposure matters for partner imports.
