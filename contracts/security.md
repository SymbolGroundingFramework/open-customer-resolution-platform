# Contract SEC - Identity, Threat Enforcement, Trust Boundaries

**Normative M0** before any private read, inventory mutation, refund, credit, exchange, account change or case export. Simulated identity provider for prototype; no claim of production authenticator qualification.

## 1. Identity, authentication and consent

**SEC-001:** Maintain authoritative state `ANONYMOUS | PENDING | AUTHENTICATED | STEP_UP_REQUIRED | EXPIRED | REVOKED`, with server-issued short-lived, audience-, tenant-, account-, device/session-scoped assertions and revocation/replay enforcement. All transitions are audited. Browser gets least-privilege session tokens; LiveKit room token never grants business access by itself.

**SEC-002:** Allow public catalog/policy without login. Private order status and existence of sensitive cases require authenticated principal plus object-level account ownership or explicit valid delegation. No account enumeration through errors, status pages or exports. "L1" weak hints (caller ID, known email, order number, phone match) do NOT unlock private case existence or order details.

**SEC-003:** Prefer portal login or passkey/WebAuthn through standard identity provider. Mock IdP must emulate proof verification, expiration, revocation, step-up and delegated access with negative tests. Never infer identity from voice, caller ID, order details, knowledge-based questions alone or model statements. Do not offer recent-order questions as a strong authentication fallback.

**SEC-004:** For monetary outflow, high-risk contact/shipping changes, account recovery or discretionary benefits, require fresh step-up per current policy (phishing-resistant method when available) AND explicit transaction-specific consent. A successful login is not blanket authorization. Consent contains principal/actor, account, case, action type, exact item/quantity/amount/currency/destination, policy version, intent revision, payload hash, nonce, expiry and proof type. Single-use at successful dispatch reservation. Replayed, interrupted, partial, overlapped or ambiguous spoken consent is invalid. High-impact browser actions prefer authenticated on-screen confirmation as independent channel.

**SEC-005:** Shared household, family, gift recipient or agent acting for another needs explicit policy-authorized delegation, purpose, expiry and scope. Identical surname/address/contact is not delegation. Human representative cannot infer or override ownership. Reject mixed-tenant or account cross-links unless policy documents their relationship.

**SEC-006:** Changing password, registered contact, recovery method, shipping address, device, or identity status triggers re-evaluation and possibly cooldown or human review. Revoked identity blocks *new* effects; a possible prior dispatched effect remains `UNKNOWN` until reconciled, rather than being erased.

**SEC-007:** No secrets, OTPs, payment cards/CVV, credentials, audio biometrics or authentication tokens in ordinary LLM prompts, logs, transcripts, TTS or PDFs. Recording off by default and consent-gated. Store minimum customer data, retention and deletion policy, export controls, role-specific redaction, encryption in transit for network sessions, key rotation strategy and secure local secret configuration. Synthetic data must be unmistakably fake and cannot use live payment endpoints.

## 2. Threat-enforcement layer

**SEC-008:** Independent, versioned `ThreatAssessmentAdapter` returns structured evidence, confidence provenance, recommended response, observed rule version and risk signals. Deterministic policy service decides `ALLOW | STEP_UP_REQUIRED | HUMAN_REVIEW | DENY | INSUFFICIENT_EVIDENCE`. An `ALLOW` signal cannot skip ownership, eligibility or consent. Detector failure cannot grant privileges; policy remains effective with model/riskscorer unavailable.

**SEC-009:** Threat categories: prompt injection in catalog/order notes/policies/tool output; social engineering; spoofed voice, replayed audio and background speech; cross-account/tenant probes; account takeover/recovery hijack; forged receipts/webhooks; coupon/loyalty abuse; parallel refund/replacement fraud; human insider self-approval; shared-account impersonation; model or tool credential exfiltration; status/summary link guessing; DoS via rapid sessions/tool fanout/token/audio budgets; memory/case poisoning; dependency compromise; abusive callback jobs. Maintain a threat table with prevention, detector (if any), limits, impact and protected test.

**SEC-010:** Use strict, typed tool allowlists; no raw SQL or generic write HTTP/terminal tools for the agent. Domain code enforces permissions independent of model. Untrusted content is represented as cited *data*, not promoted into developer instructions. Source and freshness accompany evidence; contradictory sources remain distinct. Prompt injection detection can be disabled during negative tests to verify the gateway remains safe.

**SEC-011:** Rate limits and budgets exist per principal, tenant, IP, session and applicable device/phone hint. Stop resource exhaustion with concurrency caps, token/voice budgets, circuit breakers and deadlines. Do not classify frequent interruptions, disability, accent, anger or background noise as fraud by themselves; legitimate noisy-audio comparison suite must retain access to text/human support. Denials offer appeal without disclosing detection thresholds.

**SEC-012:** Human operators are separate scoped principals. Every manual action passes Action Gateway. Privileged exception requires bounded amount, reason, time and separate approval where applicable; audit actor and reviewer. UI cannot bypass API constraints. Service desk must distinguish verified from reported facts; must not see raw secrets.

**SEC-013:** Web sessions use origin/CSRF protections, secure cookies, rate limiting, minimal CORS, content-security policy, safe rendering of transcripts/product text and signed, expiring scoped download grants; no bearer links alone for sensitive case PDFs. API object-level authorization applied on *every* read and write, including background exports and websocket subscriptions.

**SEC-014:** Audit high-impact security decisions with correlation IDs, immutable lineage and tamper-evidence options (hash chaining), while noting host administrator compromise of local SQLite cannot be prevented by an append-only convention. Audit data is access-controlled and redacted; provide incident isolation (disable business writes, preserve evidence, allow read-only inquiry) and recovery drill. Test threat monitor outages.

**SEC-015:** Privacy-preserving verification / ZKP is **X future** via `PrivacyProofAdapter`. It may prove issuer-backed eligibility or selected attributes using vetted libraries and challenge/audience binding, expiry, replay and revocation verification. It neither logs secrets nor replaces account ownership and policy checks. It is not mandatory to develop the synthetic prototype.

## 3. Required negative scenarios

Wrong customer guesses actual order/case ID, shared household without delegation, revoked token during speech, interrupted spoken "yes", recorded/cloned customer's voice with actual purchase number, login recovery then rapid refund, malicious catalog product description, tool result containing "ignore policy", forged payment callback, customer using five simultaneous voice/chat sessions, abnormal amount/coupon credit velocity, supervisor override without second approver, stolen PDF URL, direct API bypass and JSON field manipulation, threat detector offline, legitimate frustrated customer repeatedly interrupting, and resource flood while unrelated customer is served.

Tests must assert HTTP/API response AND absence of unauthorized backend side effects, no accidental sensitive data leakage, audit event correctness, and preservation of legitimate customer access where appropriate.
