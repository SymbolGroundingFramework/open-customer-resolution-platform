-- 0005: existing-chatbot integration + session handoff (contracts/integrations.md,
-- INT-001..013). Additive; does not touch fixture tables, so the canonical
-- smoke fixture hash is unchanged.
--
-- Trust model (INT-004/INT-005): partner SERVERS authenticate with an HMAC
-- signature over the request; browsers redeem a short-lived single-purpose
-- launch proof. Neither token is a business credential. Imported context is
-- stored as REPORTED claims only (INT-006).

-- Shared secret for server-to-server HMAC (like an API key): the server MUST be
-- able to recompute the signature, so the plaintext lives here. The SQLite DB is
-- the trust anchor for partner credentials; production deployments protect it
-- accordingly and support rotation/revocation (INT-004/INT-007).
CREATE TABLE integration_clients (
    client_id           TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES tenants(tenant_id),
    display_name        TEXT NOT NULL,
    nonproduction       INTEGER NOT NULL DEFAULT 1 CHECK (nonproduction IN (0,1)),
    status              TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
    secret              TEXT NOT NULL,
    rate_limit_per_min  INTEGER NOT NULL DEFAULT 60,
    created_at          TEXT NOT NULL,
    revoked_at          TEXT
) STRICT;

-- Replay protection for partner signatures (INT-004): one row per seen nonce.
CREATE TABLE integration_nonces (
    client_id           TEXT NOT NULL REFERENCES integration_clients(client_id),
    nonce               TEXT NOT NULL,
    seen_at             TEXT NOT NULL,
    PRIMARY KEY (client_id, nonce)
) STRICT;

-- One row per handoff request. State machine (INT-011):
-- REQUESTED -> VALIDATED -> REDEEMED -> ATTACHED, with EXPIRED / REVOKED / FAILED
-- as fail-closed terminal states.
CREATE TABLE integration_handoffs (
    handoff_id              TEXT PRIMARY KEY,
    client_id               TEXT NOT NULL REFERENCES integration_clients(client_id),
    tenant_id               TEXT NOT NULL REFERENCES tenants(tenant_id),
    client_handoff_id       TEXT NOT NULL,
    source                  TEXT NOT NULL,
    source_conversation_ref TEXT,
    target_channel          TEXT NOT NULL CHECK (target_channel IN ('voice','text')),
    state                   TEXT NOT NULL CHECK (state IN ('REQUESTED','VALIDATED','REDEEMED','ATTACHED','EXPIRED','REVOKED','FAILED')),
    existing_case_ref       TEXT,
    identity_assertion_ref  TEXT,
    context_json            TEXT NOT NULL,
    payload_hash            TEXT NOT NULL,
    case_id                 TEXT,
    account_id              TEXT,
    customer_id             TEXT,
    launch_expires_at       TEXT NOT NULL,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    redeemed_at             TEXT,
    attached_at             TEXT,
    UNIQUE (client_id, client_handoff_id)
) STRICT;

-- Browser launch proofs (INT-004): opaque, short lived, single purpose, consumed
-- atomically. The plaintext token is never stored, only its hash.
CREATE TABLE integration_launch_proofs (
    token_hash          TEXT PRIMARY KEY,
    handoff_id          TEXT NOT NULL REFERENCES integration_handoffs(handoff_id),
    tenant_id           TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    expires_at          TEXT NOT NULL,
    consumed_at         TEXT
) STRICT;

-- Mock identity provider for the NONPRODUCTION test adapter (INT-013). A valid
-- assertion here establishes WHO the customer is; it never proves consent,
-- authorization or any executed action (INT-005).
CREATE TABLE integration_idp_assertions (
    assertion_ref       TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES tenants(tenant_id),
    customer_id         TEXT NOT NULL REFERENCES customers(customer_id),
    issuer              TEXT NOT NULL,
    issued_at           TEXT NOT NULL,
    expires_at          TEXT NOT NULL,
    nonproduction       INTEGER NOT NULL DEFAULT 1 CHECK (nonproduction IN (0,1))
) STRICT;

CREATE INDEX idx_integration_handoffs_state ON integration_handoffs(state, launch_expires_at);
CREATE INDEX idx_integration_launch_handoff ON integration_launch_proofs(handoff_id);