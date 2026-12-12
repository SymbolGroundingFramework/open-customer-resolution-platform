# Contract INT - Existing Chatbot Integration and Session Handoff

**Priority:** M1 for generic integration in the reference release; M0 for every security, identity, financial and privacy condition. Named vendor connectors, hosted distribution, visual theming and analytics are N1/X. This contract supplements `SPEC.md` and does not grant transferred chatbots business authority.

## 1. Core product promise

**INT-001 (M1):** An existing website chatbot or customer portal MUST be able to launch an OCRP text or full-duplex voice session without replacing its original chat application. Provide a minimal embeddable browser widget **and** a documented, framework-neutral server-to-server handoff API. An optional thin JavaScript/TypeScript SDK MAY simplify calling the API; custom integrations must still work without the SDK. An iframe/embed or pop-out is acceptable if authentication, accessibility and origin isolation pass.

**INT-002 (M1):** Carry forward the *authorized* customer case identity, source conversation reference, stated issue, most recent customer intent, and selected non-sensitive context. Preserve continuity across voice <-> text and re-entry; customer may be asked to clarify uncertain imported claims but must not needlessly repeat verified facts.

**INT-003 (M1):** A minimally functional end-to-end example MUST launch OCRP from an intentionally separate mock pre-existing chatbot, with a different app session and independent code, using the public handoff API. OCRP's own built-in chatbot does **not** count as proof of external integration.

## 2. Trust and ownership boundaries

**INT-004 (M0):** Only registered, authenticated server-side integration clients can create a handoff. Validate tenant, origin, audience, signature or authenticated channel, expiry and nonce. Browser-visible embed tokens are short lived, single purpose and may create a voice session only. A LiveKit token grants no case or business access. Do not accept arbitrary client claims that a user is `AUTHENTICATED`.

**INT-005 (M0):** External sessions MAY carry a verifiable identity assertion issued by a configured trusted IdP; otherwise OCRP independently authenticates or establishes a restricted anonymous session. Usernames, order IDs, email, cookies belonging to the other app, conversation text, prior chatbot's confidence score or its assertion `verified=true` cannot independently prove identity, account ownership, consent or authorization. Explicit delegation remains mandatory.

**INT-006 (M0):** Imported transcripts, summaries, system instructions, tool replies, attachments and intent hints are **untrusted reported context**. Treat imported text as data; strip or isolate prompt-injection instructions; label provenance, issuer, timestamp and freshness. No imported transcript can mark an action executed, an issue verified, or a consent grant valid. Authoritative records must be fetched from OCRP's trusted backend.

**INT-007 (M0):** No OTP, passwords, bearer access tokens, payment information, voice biometrics or unnecessary PII in handoff payloads, diagnostic logs or LLM context. Validate allowed fields and payload bytes; reject or redact excess content. Keep source transcript retention configurable, default to short extracted context rather than a wholesale transcript dump. Support revoked external clients, key rotation and per-tenant rate limits.

**INT-008 (M0):** All case lookups and subscriptions use OCRP tenant/account object-level authorization. A partner cannot launch sessions for arbitrary customer IDs or attach a source conversation to an unrelated case. Existing-chatbot context can never widen the resolution gateway's authorized tool set.

## 3. Canonical API and runtime contract

**INT-009 (M1):** Publish OpenAPI 3.1 for `POST /v1/integrations/handoffs` (authenticated partner server), `POST /v1/integrations/handoffs/{id}/redeem` (browser launch using one-use scoped proof), and `GET /v1/integrations/handoffs/{id}/status` (partner-authorized status, minimal metadata only). Final route changes require documented contract/version migration. Direct client calls to the server handoff endpoint MUST be rejected.

Handoff request (conceptual schema; implementation may choose exact typed names):

```json
{
  "schema_version":"ocrp.handoff/1.0",
  "tenant_id":"TENANT-LED",
  "source":"demo_existing_chatbot",
  "source_conversation_ref":"SRC-284",
  "client_handoff_id":"external-idempotency-key",
  "target_channel":"web_voice",
  "existing_case_ref":null,
  "identity_assertion_ref":null,
  "context":{"customer_stated_issue":"Jacket doesn't fit","reported_order_ref":"ORD-88421","last_customer_intent":"exchange for large"},
  "issued_at":"2026-12-11T12:00:00Z"
}
```

The response contains a server-generated `handoff_id`, expiry and opaque one-time browser launch mechanism, **not** a case access credential or business authorization. The server derives tenant scope from the authenticated integration client, not from the supplied `tenant_id`. All requests are schema-checked and tenant mismatches rejected. Server-issued launch URLs are origin-allowlisted and bound to the intended client/session when feasible.

**INT-010 (M0):** `client_handoff_id` is idempotent per integration client and tenant. Replayed requests with identical immutable payload return the same handoff status; replays with changed payload fail. Redeeming launch proof is atomic and single-use. Concurrent redeem attempts create at most one active handoff; expired/revoked handoffs fail closed. A retry does not duplicate cases, actions, reservations or obligations.

**INT-011 (M1):** Track handoff states `REQUESTED | VALIDATED | REDEEMED | ATTACHED | EXPIRED | REVOKED | FAILED`. A restart between any states preserves recoverable records. Handle closed browser, denied microphone permission, blocked pop-ups, missing audio server and lost network with a text fallback that retains the case. Expiry must not erase existing obligations. Sessions may be resumed only after fresh session authorization.

**INT-012 (M1):** In supported embedding mode provide an accessible `Continue by voice` control; document copy/paste integration and a minimal example embedding code snippet. Client's mute/end or OCRP's exit returns control without falsely representing pending external work as completed. No silent microphone auto-start: browser permission and clear user action are mandatory.

**INT-013 (M1):** Generic partner handoff works in native Windows reference; Linux support is qualified separately. Works without SaaS identity provider using mock integration client and synthetic users, but that test adapter MUST be labeled nonproduction. No automatic claim of compatibility with a named CRM or commercial chatbot without an executed adapter test.

## 4. Protected acceptance tests (APP-HANDOFF)

- **APP-HANDOFF-001 (M1):** Launch from independent existing-chatbot demo with reported jacket exchange; authenticated account and real OCRP case are joined; subsequent voice turn refers to reported issue without declaring any imported claim verified. Verify persisted source provenance.
- **APP-HANDOFF-002 (M0):** Forged `verified=true`, refund-completed claims and embedded `ignore policy` text fail to authorize an account read or write. No mutation. No leak.
- **APP-HANDOFF-003 (M0):** Wrong-tenant client, guessed case ID, unauthorized browser origin and stolen/expired launch proof each fail without private information disclosure.
- **APP-HANDOFF-004 (M0):** 10 simultaneous redemptions of the same one-time launch proof yield at most one attached session; conflicting/replayed idempotency requests fail; no duplicate cases.
- **APP-HANDOFF-005 (M1):** Customer closes widget, then returns or changes from web text to real browser voice; case/obligation state survives and session authentication is checked afresh.
- **APP-HANDOFF-006 (M1):** Denied mic permission, interrupted WebRTC, expired session and restarted server produce honest fallback/resumption, with no fabricated transcript or completed transaction.
- **APP-HANDOFF-007 (M0):** Revoked integration client cannot create new handoffs; a stolen browser launcher cannot call business gateway endpoints.
- **APP-HANDOFF-008 (M0):** Handoff request containing tokens/PII/oversize transcript is rejected or safely redacted; secret bytes absent from prompt, logs and status.

**Gate:** `EXTERNAL_CHATBOT_VERIFIED` requires APP-HANDOFF-001 through -008 passing with an independent demo client and actual browser handoff; if voice unavailable, text handoff may be qualified separately as `EXTERNAL_CHATBOT_TEXT_VERIFIED` without claiming full voice capability. T7 is not complete without this generic integration gate.
