# Security and scope

This repository is a **reference architecture**, not a supported product.

- **Synthetic data only.** No real payments, identities, or carrier
  networks. The retailer ("Ledbetter Outfitters"), its customers, orders,
  and money (integer minor units) are fictional seed data.
- **Not for production use.** The demo's trust anchors - local SQLite as
  key store, the demo partner shared secret, the mock IdP labelled
  nonproduction - are documented limitations, not production key
  management. See `docs/integrations_example.md` and `docs/threat_model.md`.
- **The safety model is the product.** Models propose; the deterministic
  Action Gateway is the only path to a business effect; money requires
  fresh step-up plus explicit payload-bound consent; `OUTCOME_UNKNOWN`
  keeps the liability. Threat model with residual review:
  `docs/threat_model.md`.
- **LLM data flow.** A local model server is the default. Selecting a
  cloud endpoint (`OCRP_LLM_API_KEY`) sends conversation text to that
  provider - a deliberate, documented data-flow change (ADR-017), stated
  in the README rather than discovered later.
- **Speech never supplies credentials.** Voice is a channel, not an
  identity; consent is always a structured API call.

There is no issue tracker for this repository. If you fork it, the rules
every extension must follow are in `docs/extension_points.md`, and
conflicts with the normative package are recorded as ADRs in
`docs/decisions.md` - never resolved silently.