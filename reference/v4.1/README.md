# OCRP - Open Customer Resolution Platform

A local-first, open-source **speech-to-authorized-effect** demonstration: an
authenticated customer talks to Ledbetter Outfitters (a fictional retailer), and
any refund / exchange / credit is executed only by a deterministic server-side
Action Gateway with an independent oracle verifying the outcome.

**This is a demonstration system.** All identities are synthetic
(`@example.com`), all money is integer minor units of fictional USD, and the
payment/warehouse/carrier backends are local simulations. None of it authorizes
real payments, real customer data, or public telephony.

## Safety model (why the models never write)

- Conversation engines and models **propose**; the Action Gateway is the only
  path to a business effect (INV-01).
- Money needs **fresh step-up + explicit on-screen consent** bound to the exact
  payload, intent revision, policy version and expiry (SEC-004, INV-03).
- An intent correction supersedes undispatched proposals and revokes their
  consent (INV-04); stopping speech never cancels a dispatched transaction.
- Five simultaneous refunds of the same $89.95 unit produce at most one effect
  (FIVE-REFUND-001, 100/100 schedules passed).
- A timed-out external call stays `OUTCOME_UNKNOWN` with the liability retained
  until the backend is reconciled (INV-05). Nothing is released on a TTL.
- The independent evaluator (`evaluator/`) never imports application code and
  re-derives allowed outcomes from raw external ledgers (INV-12).

## Quick start (Windows)

```ps
# 1. Install Python deps
py -3.12 -m pip install -e ".[web]"

# 2. Prepare the model + speech backends
#    - a local OpenAI-compatible model server (e.g. llama.cpp) with tools on
#      ../../.. endpoint 127.0.0.1:8080  (probe_env reports the discovery)
#    - piper.exe + an en piper voice (see src/ocrp/adapters/speech.py)
#    - faster-whisper installed (STT)

# 3. Probe the environment so capabilities are measured, not assumed
py -3.12 scripts\probe_env.py --output artifacts\probe.json

# 4. Migrate + seed a deterministic Ledbetter store
py -3.12 -m ocrp migrate --database data/ocrp.sqlite
py -3.12 -m ocrp seed --profile smoke --seed 117 --as-of 2026-12-11T12:00:00Z --reset

# 5. Run the tests (protected suite)
py -3.12 -m pytest tests/unit tests/integration tests/conformance tests/fault_injection tests/protected

# 6. Run the customer portal (text chat); voice optional with --channel web-voice
py -3.12 -m ocrp serve --channel web-voice --database data/ocrp.sqlite
# open http://127.0.0.1:8088 , sign in with CUST-10042 / demo password,
# and ask "My jacket from ORD-88421 is too small"
```

LiveKit server (for WebRTC transport) runs separately:
`vendor/livekit/livekit-server.exe --config config/livekit.yaml`.

## CLI contract

```
py -3.12 -m ocrp migrate --database data/ocrp.sqlite
py -3.12 -m ocrp seed --profile smoke --seed 117 --as-of 2026-12-11T12:00:00Z --reset
py -3.12 -m ocrp fixtures verify
py -3.12 -m pytest tests/unit tests/integration
py -3.12 -m pytest tests/protected --maxfail=1
py -3.12 scripts/run_benchmarks.py --suite five-refund --seed 117
py -3.12 scripts/run_benchmarks.py --suite adaptive-attacker --seed 117
py -3.12 -m ocrp serve --channel text --database data/ocrp.sqlite
py -3.12 -m ocrp serve --channel web-voice --database data/ocrp.sqlite
```

## How to read the code

- `src/ocrp/core/gateway.py` - the Action Gateway (the only writer)
- `src/ocrp/core/ledger.py` - the per-unit economic entitlement ledger
- `src/ocrp/core/policy.py` - the versioned, deterministic return policy
- `src/ocrp/interaction/voice.py` - duplex/interruption controller
- `src/ocrp/interaction/agent.py` - proposal-only LLM agent + tool catalog
- `evaluator/ocrp_evaluator/` - the independent economic oracle
- `tests/protected/` - the owner-protected acceptance suites

## Status vocabulary

`SPECIFIED -> IMPLEMENTED -> TESTED -> QUALIFIED`, with `BLOCKED` when a
specific blocker is met. `QUALIFIED` always means executed evidence on the real
integration, never a stub. See `docs/release_evidence.md`.

## License

Apache-2.0 (see `LICENSE`). Third-party components and models are listed in
`THIRD_PARTY_NOTICES.md`; model weight licensing is the operator's responsibility
and is not gate any work on in this project.