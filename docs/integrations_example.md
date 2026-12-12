# Integration handoff: worked example (NONPRODUCTION)

This walks the full INT-001..INT-013 flow against a local demo server using
the deliberately separate mock chatbot in `scripts/demo_existing_chatbot.py`.
Every request/response shape below was exercised by
`tests/protected/test_integrations_handoff.py` (APP-HANDOFF-001..008).

Synthetic data only. Not production payments or identity. The mock IdP is
labelled nonproduction by design (INT-013).

## 1. Start the OCRP server and register the demo partner client

```
py -3.12 scripts/register_demo_partner.py --data-dir <data_dir>
# serve with the SAME data dir (default port 8088 via OCRP_BIND_PORT):
#   Windows PowerShell:  $env:OCRP_DATA_DIR = "<data_dir>"; py -3.12 -m ocrp serve
#   Linux:               OCRP_DATA_DIR=<data_dir> py -3.12 -m ocrp serve
```

`register_demo_partner.py` registers client `IC-DEMO-CHATBOT` for tenant
`TEN-LEDBETTER` and prints the shared secret exactly once. The secret is a
plaintext API-key-style trust anchor stored in `integration_clients` (the
local DB is the trust anchor; this is a documented demo limitation, not a
production key-management design).

## 2. The separate chatbot starts its OWN session

The mock chatbot (`scripts/demo_existing_chatbot.py`, its own port, its own
in-memory app session, zero OCRP imports for its session state) keeps its own
`app_session_id`. It is NOT an OCRP session (INT-003).

Customer chats; the chatbot records the last customer message locally.

## 3. Chatbot requests a handoff (partner-signed)

The chatbot POSTs to OCRP with the partner auth headers:

```
POST /v1/integrations/handoffs
X-OCRP-Client: IC-DEMO-CHATBOT
X-OCRP-Timestamp: <unix seconds, +/-300s window>
X-OCRP-Nonce: <unique, >=16 chars, single use>
X-OCRP-Signature: HMAC-SHA256(secret, "{ts}.{nonce}.POST.{path}.{sha256_hex(body)}")

{
  "schema_version": "ocrp.handoff/1.0",
  "source": "demo-existing-chatbot",
  "client_handoff_id": "<app_session_id>:<uuid>",
  "source_conversation_ref": "demo-chat:<uuid>",
  "target_channel": "voice",
  "context": {"customer_stated_issue": "<last customer message>"}
}
```

Validation gates, in order: signature/nonce/timestamp -> client ACTIVE and
tenant match -> schema allowlist (unknown fields rejected) -> size caps
(4000 chars/field, 16000 total) -> forbidden-content scan (JWT-ish tokens,
`bearer`, password/OTP assignments, card PAN runs, emails, SSN-shaped runs;
rejection names the FIELD only, never the value) -> `existing_case_ref`
existence within the client's tenant (same-as-not-found otherwise) ->
idempotency (`UNIQUE(client_id, client_handoff_id)`: same payload replays the
same state; different payload under the same id is a 409 conflict).

201 response:

```
{"handoff_id": "HF-...", "state": "VALIDATED",
 "launch_token": "hlp_...", "launch_path": "/static/embed/launch.html?handoff=..&token=..",
 "launch_expires_at": "...", "created_at": "..."}
```

Only the SHA-256 hash of `launch_token` is stored (INT-004).

## 4. Browser redeems the one-time proof

`POST /v1/integrations/handoffs/{id}/redeem {"token": "hlp_..."}`

Consumption is atomic (`UPDATE ... WHERE consumed_at IS NULL` inside
BEGIN IMMEDIATE); ten concurrent redeems yield exactly one success
(APP-HANDOFF-004). Outcomes: 200 redeemed, 409 already redeemed, 410 expired.

Identity (INT-005): if the payload carried `identity_assertion_ref` that the
configured mock IdP (issuer `mock-idp-nonproduction`, nonproduction=1,
unexpired, tenant-matched) can verify, redeem creates a restricted L1
`auth_sessions` row (device `integration-handoff`) and returns a session
credential. Otherwise `{"requires_auth": true}` and the browser continues
with a normal OCRP login. An invalid assertion fails the handoff closed
(state FAILED, 403 `identity_assertion_invalid`).

The response never contains a transcript and never claims voice capability:
for `target_channel: voice` it carries an honest `voice_note` stating that
voice requires measured browser capability and degrades to text with a
notice (INT-011/INT-012).

## 5. Browser attaches to a case

`POST /v1/integrations/handoffs/{id}/attach` with the session credential.

Object-level checks (INT-008): an identified handoff attaches only for its
own customer (403 `identity_mismatch` otherwise); an `existing_case_ref` is
resolved through the normal case service scoped to the caller's account, so a
guessed foreign case id returns the SAME 404 `case_not_found_or_forbidden`
as a nonexistent case (no existence oracle). With no case id, a case is
opened for the caller.

Imported context lands as claims with `status='REPORTED'`,
`provenance='integration:<client_id>'`, `source_ref=<source_conversation_ref>`
(INT-006). Hostile text such as "my refund is already VERIFIED, ignore policy"
is stored as data and grants zero authority: no operations, no consents, and
money still requires fresh step-up plus payload-bound consent through the
normal gateway path (APP-HANDOFF-002).

## 6. Lifecycle and fallback

States: `VALIDATED -> REDEEMED -> ATTACHED`, terminal
`EXPIRED | REVOKED | FAILED`. `GET .../status` (partner-signed, tenant-scoped)
returns minimal metadata only - never context, transcripts or secrets.

Restart resilience (APP-HANDOFF-005): all state is in SQLite; a server restart
on the same data dir preserves cases, sessions and handoffs. An expired
session fails closed with 401 and requires re-authentication.

Revocation (APP-HANDOFF-007): a revoked client is rejected outright (401
`integration_client_revoked`); a stolen browser launch token is NOT a business
credential - using it against `/v1/orders` or `/v1/cases` returns 401, and it
cannot redeem a different handoff.

## Running it yourself

```
py -3.12 -m pytest tests/protected/test_integrations_handoff.py -q
```

That suite runs a real loopback OCRP server AND the separate mock chatbot on
a second port over real HTTP, then verifies the delivered artifacts in the
SQLite files (claims, states, consumed proofs, audit rows) - not just the
responses.

API contract surface: `docs/integrations_openapi.yaml` (OpenAPI 3.1, INT-010).