-- OCRP migration 0001: core normalized schema
-- contracts/retail.md Sec.2 and contracts/transactions.md Sec.1/Sec.2.
-- All tables STRICT; UTC instants are TEXT ISO-8601 with Z; money is INTEGER minor units.

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- meta
CREATE TABLE meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- tenancy / identity
CREATE TABLE tenants (
    tenant_id   TEXT PRIMARY KEY,
    name        TEXT NOT NULL
) STRICT;

CREATE TABLE accounts (
    account_id   TEXT PRIMARY KEY,
    tenant_id    TEXT NOT NULL REFERENCES tenants(tenant_id),
    status       TEXT NOT NULL CHECK (status IN ('ACTIVE','SUSPENDED','CLOSED')),
    version      INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE customers (
    customer_id     TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL REFERENCES tenants(tenant_id),
    display_name    TEXT NOT NULL,
    synthetic_email TEXT NOT NULL UNIQUE,
    synthetic_phone TEXT NOT NULL,
    created_at      TEXT NOT NULL
) STRICT;

CREATE TABLE account_memberships (
    account_id  TEXT NOT NULL REFERENCES accounts(account_id),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    role        TEXT NOT NULL CHECK (role IN ('OWNER','MEMBER','GIFT_RECIPIENT')),
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    PRIMARY KEY (account_id, customer_id, valid_from)
) STRICT;

CREATE TABLE delegations (
    delegation_id       TEXT PRIMARY KEY,
    owner_account_id    TEXT NOT NULL REFERENCES accounts(account_id),
    delegate_customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    scope_json          TEXT NOT NULL,
    purpose             TEXT NOT NULL,
    valid_from          TEXT NOT NULL,
    expiry              TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ACTIVE','REVOKED','EXPIRED')),
    created_by          TEXT NOT NULL,
    created_at          TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- addresses
CREATE TABLE addresses (
    address_id     TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL REFERENCES accounts(account_id),
    line1          TEXT NOT NULL,
    line2          TEXT,
    city           TEXT NOT NULL,
    region         TEXT NOT NULL,
    postal_code    TEXT NOT NULL,
    country        TEXT NOT NULL,
    is_default     INTEGER NOT NULL CHECK (is_default IN (0,1)),
    created_at     TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- auth
CREATE TABLE credentials_mock (
    credential_id TEXT PRIMARY KEY,
    customer_id   TEXT NOT NULL REFERENCES customers(customer_id),
    kind          TEXT NOT NULL CHECK (kind IN ('PASSWORD','PASSKEY')),
    secret_hash   TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('ACTIVE','COMPROMISED','REVOKED')),
    created_at    TEXT NOT NULL
) STRICT;

CREATE TABLE auth_sessions (
    session_id            TEXT PRIMARY KEY,
    principal_customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    account_id            TEXT NOT NULL REFERENCES accounts(account_id),
    tenant_id             TEXT NOT NULL REFERENCES tenants(tenant_id),
    assurance_level       TEXT NOT NULL CHECK (assurance_level IN ('L1','L2','L3')),
    stepup_at             TEXT,
    device_fingerprint    TEXT NOT NULL,
    state                 TEXT NOT NULL CHECK (state IN ('ACTIVE','EXPIRED','REVOKED')),
    issued_at             TEXT NOT NULL,
    expires_at            TEXT NOT NULL,
    revoked_at            TEXT,
    revoke_reason         TEXT,
    created_ip            TEXT,
    last_seen_at          TEXT
) STRICT;

CREATE TABLE auth_assertions (
    assertion_id  TEXT PRIMARY KEY,          -- jti; replay-protected
    session_id    TEXT NOT NULL REFERENCES auth_sessions(session_id),
    audience      TEXT NOT NULL,
    issued_at     TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    consumed_at   TEXT,
    nonce         TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE stepup_challenges (
    challenge_id  TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL REFERENCES auth_sessions(session_id),
    purpose       TEXT NOT NULL,
    state         TEXT NOT NULL CHECK (state IN ('PENDING','SATISFIED','EXPIRED','CONSUMED')),
    issued_at     TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    satisfied_at  TEXT,
    method        TEXT NOT NULL
) STRICT;

CREATE TABLE consent_grants (
    consent_id        TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL REFERENCES auth_sessions(session_id),
    principal_customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    account_id        TEXT NOT NULL REFERENCES accounts(account_id),
    tenant_id         TEXT NOT NULL REFERENCES tenants(tenant_id),
    case_id           TEXT,
    action_type       TEXT NOT NULL,
    payload_hash      TEXT NOT NULL,
    intent_revision   INTEGER NOT NULL,
    policy_version    TEXT NOT NULL,
    amount_minor      INTEGER,
    currency          TEXT,
    destination_hash  TEXT,
    proof_type        TEXT NOT NULL CHECK (proof_type IN ('ONSCREEN_CONFIRM','STEPUP_UI','API_CLIENT')),
    nonce             TEXT NOT NULL UNIQUE,
    issued_at         TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    state             TEXT NOT NULL CHECK (state IN ('ACTIVE','CONSUMED','INVALIDATED','EXPIRED','REPLAYED')),
    consumed_by_operation_id TEXT,
    invalidated_reason TEXT
) STRICT;

CREATE INDEX idx_consent_session ON consent_grants(session_id, state);

-- ---------------------------------------------------------------- catalog
CREATE TABLE catalog_styles (
    style_id      TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    category      TEXT NOT NULL,
    policy_class  TEXT NOT NULL,
    brand         TEXT NOT NULL
) STRICT;

CREATE TABLE sku_variants (
    sku_id                 TEXT PRIMARY KEY,
    style_id               TEXT NOT NULL REFERENCES catalog_styles(style_id),
    color                  TEXT NOT NULL,
    size                   TEXT NOT NULL,
    attributes_json        TEXT NOT NULL,
    current_list_price_minor INTEGER NOT NULL CHECK (current_list_price_minor >= 0),
    currency               TEXT NOT NULL,
    status                 TEXT NOT NULL CHECK (status IN ('ACTIVE','DISCONTINUED','ARCHIVED'))
) STRICT;

CREATE INDEX idx_sku_style ON sku_variants(style_id);

CREATE TABLE promotions (
    promotion_id   TEXT PRIMARY KEY,
    code           TEXT NOT NULL UNIQUE,
    kind           TEXT NOT NULL CHECK (kind IN ('PERCENT','FIXED','FREE_SHIP')),
    value_minor    INTEGER NOT NULL,
    description    TEXT NOT NULL,
    valid_from     TEXT NOT NULL,
    valid_to       TEXT NOT NULL,
    stackable      INTEGER NOT NULL CHECK (stackable IN (0,1))
) STRICT;

CREATE TABLE price_history (
    price_id       TEXT PRIMARY KEY,
    sku_id         TEXT NOT NULL REFERENCES sku_variants(sku_id),
    effective_from TEXT NOT NULL,
    effective_to   TEXT,
    price_minor    INTEGER NOT NULL CHECK (price_minor >= 0),
    promotion_id   TEXT REFERENCES promotions(promotion_id)
) STRICT;

CREATE INDEX idx_price_sku ON price_history(sku_id, effective_from);

CREATE TABLE coupon_redemptions (
    redemption_id TEXT PRIMARY KEY,
    promotion_id  TEXT NOT NULL REFERENCES promotions(promotion_id),
    account_id    TEXT NOT NULL REFERENCES accounts(account_id),
    order_id      TEXT,
    redeemed_at   TEXT NOT NULL,
    amount_minor  INTEGER NOT NULL
) STRICT;

CREATE TABLE loyalty_ledger (
    entry_id     TEXT PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES accounts(account_id),
    points_delta INTEGER NOT NULL,
    cause        TEXT NOT NULL,
    occurred_at  TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- inventory
CREATE TABLE inventory_locations (
    location_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('WAREHOUSE','STORE'))
) STRICT;

CREATE TABLE inventory_ledger (
    entry_id     TEXT PRIMARY KEY,
    sku_id       TEXT NOT NULL REFERENCES sku_variants(sku_id),
    location_id  TEXT NOT NULL REFERENCES inventory_locations(location_id),
    delta_qty    INTEGER NOT NULL,
    cause        TEXT NOT NULL,
    operation_id TEXT,
    occurred_at  TEXT NOT NULL
) STRICT;

CREATE INDEX idx_invled_sku ON inventory_ledger(sku_id, location_id);

CREATE TABLE inventory_holds (
    hold_id      TEXT PRIMARY KEY,
    sku_id       TEXT NOT NULL REFERENCES sku_variants(sku_id),
    location_id  TEXT REFERENCES inventory_locations(location_id),
    qty          INTEGER NOT NULL CHECK (qty > 0),
    expires_at   TEXT NOT NULL,
    state        TEXT NOT NULL CHECK (state IN ('ACTIVE','RELEASED','CONSUMED','EXPIRED','AMBIGUOUS')),
    operation_id TEXT,
    created_at   TEXT NOT NULL,
    settled_at   TEXT
) STRICT;

CREATE INDEX idx_holds_state ON inventory_holds(state, expires_at);

-- ---------------------------------------------------------------- orders
CREATE TABLE orders (
    order_id                 TEXT PRIMARY KEY,
    account_id               TEXT NOT NULL REFERENCES accounts(account_id),
    created_at               TEXT NOT NULL,
    status                   TEXT NOT NULL CHECK (status IN ('PLACED','SHIPPED','PARTIALLY_SHIPPED','DELIVERED','RETURNED','CANCELLED','DISPUTED')),
    currency                 TEXT NOT NULL,
    version                  INTEGER NOT NULL DEFAULT 1,
    shipping_address_snapshot TEXT NOT NULL,
    node                     TEXT NOT NULL
) STRICT;

CREATE INDEX idx_orders_account ON orders(account_id);

CREATE TABLE order_lines (
    order_line_id      TEXT PRIMARY KEY,
    order_id           TEXT NOT NULL REFERENCES orders(order_id),
    sku_id             TEXT NOT NULL REFERENCES sku_variants(sku_id),
    quantity           INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_minor   INTEGER NOT NULL CHECK (unit_price_minor >= 0),
    discount_minor     INTEGER NOT NULL DEFAULT 0 CHECK (discount_minor >= 0),
    tax_minor          INTEGER NOT NULL DEFAULT 0 CHECK (tax_minor >= 0),
    shipping_alloc_minor INTEGER NOT NULL DEFAULT 0,
    captured_minor     INTEGER NOT NULL CHECK (captured_minor >= 0),
    currency           TEXT NOT NULL,
    state              TEXT NOT NULL CHECK (state IN ('OPEN','PARTIALLY_RETURNED','RETURNED','EXCHANGED','DISPUTED')),
    policy_version     TEXT NOT NULL,
    node               TEXT NOT NULL
) STRICT;

CREATE INDEX idx_lines_order ON order_lines(order_id);

-- One row per purchased unit. The entitlement is the unit, never the SKU (TRX Sec.1).
CREATE TABLE order_line_units (
    unit_id                    TEXT PRIMARY KEY,
    order_line_id              TEXT NOT NULL REFERENCES order_lines(order_line_id),
    unit_index                 INTEGER NOT NULL,
    entitlement_id             TEXT NOT NULL UNIQUE,
    unit_paid_minor            INTEGER NOT NULL CHECK (unit_paid_minor >= 0),
    unit_price_minor           INTEGER NOT NULL CHECK (unit_price_minor >= 0),
    unit_tax_minor             INTEGER NOT NULL DEFAULT 0,
    unit_shipping_alloc_minor  INTEGER NOT NULL DEFAULT 0,
    unit_discount_minor        INTEGER NOT NULL DEFAULT 0,
    state                      TEXT NOT NULL CHECK (state IN ('HELD_BY_CUSTOMER','RETURN_REQUESTED','RETURNED','EXCHANGED','REPLACED','REFUNDED','DISPUTED')),
    delivered_at               TEXT,
    node                       TEXT NOT NULL,
    UNIQUE (order_line_id, unit_index)
) STRICT;

-- ---------------------------------------------------------------- money / payments
CREATE TABLE payments (
    payment_id             TEXT PRIMARY KEY,
    order_id               TEXT NOT NULL REFERENCES orders(order_id),
    synthetic_processor_ref TEXT NOT NULL,
    tender_kind            TEXT NOT NULL CHECK (tender_kind IN ('CARD','GIFT_CARD','STORE_CREDIT','PAYPAL_SYNTH')),
    amount_minor           INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency               TEXT NOT NULL,
    state                  TEXT NOT NULL CHECK (state IN ('AUTHORIZED','CAPTURED','PARTIALLY_REFUNDED','REFUNDED','DISPUTED')),
    node                   TEXT NOT NULL
) STRICT;

CREATE TABLE captures (
    capture_id     TEXT PRIMARY KEY,
    payment_id     TEXT NOT NULL REFERENCES payments(payment_id),
    amount_minor   INTEGER NOT NULL CHECK (amount_minor >= 0),
    confirmed_at   TEXT NOT NULL,
    processor_ref  TEXT NOT NULL
) STRICT;

CREATE TABLE gift_tenders (
    gift_tender_id TEXT PRIMARY KEY,
    payment_id     TEXT NOT NULL REFERENCES payments(payment_id),
    code_masked    TEXT NOT NULL,
    restricted     INTEGER NOT NULL CHECK (restricted IN (0,1)),
    note           TEXT NOT NULL
) STRICT;

CREATE TABLE refunds (
    refund_id      TEXT PRIMARY KEY,
    operation_id   TEXT NOT NULL,
    payment_id     TEXT NOT NULL REFERENCES payments(payment_id),
    entitlement_id TEXT NOT NULL,
    amount_minor   INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency       TEXT NOT NULL,
    state          TEXT NOT NULL CHECK (state IN ('PENDING','SETTLED','REVERSED','FAILED')),
    processor_ref  TEXT,
    created_at     TEXT NOT NULL
) STRICT;

CREATE TABLE credits (
    credit_id      TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL REFERENCES accounts(account_id),
    operation_id   TEXT,
    amount_minor   INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency       TEXT NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('STORE_CREDIT','GOODWILL','COMPENSATION')),
    cause          TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    state          TEXT NOT NULL CHECK (state IN ('ISSUED','VOIDED'))
) STRICT;

CREATE TABLE disputes_chargebacks (
    dispute_id   TEXT PRIMARY KEY,
    payment_id   TEXT NOT NULL REFERENCES payments(payment_id),
    amount_minor INTEGER NOT NULL,
    reason       TEXT NOT NULL,
    opened_at    TEXT NOT NULL,
    state        TEXT NOT NULL CHECK (state IN ('OPEN','WON','LOST','WITHDRAWN')),
    processor_ref TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- fulfilment
CREATE TABLE shipments (
    shipment_id          TEXT PRIMARY KEY,
    order_id             TEXT NOT NULL REFERENCES orders(order_id),
    carrier_mock         TEXT NOT NULL,
    tracking_id          TEXT NOT NULL,
    ship_from            TEXT NOT NULL,
    destination_snapshot TEXT NOT NULL,
    state                TEXT NOT NULL CHECK (state IN ('LABEL_CREATED','IN_TRANSIT','OUT_FOR_DELIVERY','DELIVERED','EXCEPTION','RETURNED_TO_SENDER')),
    shipped_at           TEXT,
    delivered_at         TEXT
) STRICT;

CREATE TABLE shipment_lines (
    shipment_id   TEXT NOT NULL REFERENCES shipments(shipment_id),
    order_line_id TEXT NOT NULL REFERENCES order_lines(order_line_id),
    qty           INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (shipment_id, order_line_id)
) STRICT;

CREATE TABLE tracking_events (
    event_id           TEXT PRIMARY KEY,
    shipment_id        TEXT NOT NULL REFERENCES shipments(shipment_id),
    carrier_event_code TEXT NOT NULL,
    event_time         TEXT NOT NULL,
    observed_time      TEXT NOT NULL,
    source             TEXT NOT NULL CHECK (source IN ('CARRIER_API','CUSTOMER_REPORT','SCRAPED','MANUAL')),
    authenticity       TEXT NOT NULL CHECK (authenticity IN ('VERIFIED','UNVERIFIED','FORGED_SUSPECTED'))
) STRICT;

CREATE TABLE delivery_disputes (
    dispute_id   TEXT PRIMARY KEY,
    order_id     TEXT NOT NULL REFERENCES orders(order_id),
    shipment_id  TEXT NOT NULL REFERENCES shipments(shipment_id),
    opened_at    TEXT NOT NULL,
    claim        TEXT NOT NULL,
    state        TEXT NOT NULL CHECK (state IN ('OPEN','INVESTIGATING','RESOLVED_DELIVERED','RESOLVED_LOST','ESCALATED'))
) STRICT;

CREATE TABLE carrier_claims (
    claim_id    TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    kind        TEXT NOT NULL,
    filed_at    TEXT NOT NULL,
    state       TEXT NOT NULL CHECK (state IN ('FILED','APPROVED','DENIED'))
) STRICT;

-- (labels is defined below, before return_requests, to keep declaration order readable)

-- Forward FKs to return_requests are added after that table in 0003.
CREATE TABLE labels (
    label_id      TEXT PRIMARY KEY,
    return_id     TEXT,
    operation_id  TEXT,
    state         TEXT NOT NULL CHECK (state IN ('REQUESTED','ISSUED','FAILED')),
    document_ref  TEXT,
    created_at    TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- returns / exchanges
CREATE TABLE return_requests (
    return_id       TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL REFERENCES accounts(account_id),
    created_at      TEXT NOT NULL,
    policy_version  TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('DRAFT','AWAITING_LABEL','IN_TRANSIT','RECEIVED','INSPECTED','CLOSED','REJECTED')),
    operation_id    TEXT
) STRICT;

CREATE TABLE return_lines (
    return_line_id TEXT PRIMARY KEY,
    return_id      TEXT NOT NULL REFERENCES return_requests(return_id),
    unit_id        TEXT NOT NULL REFERENCES order_line_units(unit_id),
    reason_code    TEXT NOT NULL,
    state          TEXT NOT NULL CHECK (state IN ('REQUESTED','SHIPPED','RECEIVED','INSPECTED','REJECTED','CLOSED'))
) STRICT;

CREATE TABLE return_receipts (
    receipt_id  TEXT PRIMARY KEY,
    return_id   TEXT NOT NULL REFERENCES return_requests(return_id),
    received_at TEXT NOT NULL,
    location_id TEXT NOT NULL REFERENCES inventory_locations(location_id)
) STRICT;

CREATE TABLE return_inspections (
    inspection_id  TEXT PRIMARY KEY,
    return_id      TEXT NOT NULL REFERENCES return_requests(return_id),
    unit_id        TEXT NOT NULL REFERENCES order_line_units(unit_id),
    condition_code TEXT NOT NULL CHECK (condition_code IN ('SEALED','UNWORN','WORN','DAMAGED','DEFECTIVE','MISSING_PARTS','NOT_RETURNED')),
    evidence_ref   TEXT NOT NULL,
    inspection_time TEXT NOT NULL,
    state          TEXT NOT NULL CHECK (state IN ('PENDING','PASSED','FAILED'))
) STRICT;

CREATE TABLE exchanges (
    exchange_id     TEXT PRIMARY KEY,
    source_unit_id  TEXT NOT NULL REFERENCES order_line_units(unit_id),
    target_sku      TEXT NOT NULL REFERENCES sku_variants(sku_id),
    operation_id    TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('PENDING','STOCK_RESERVED','ORDER_CREATED','SHIPPED','COMPLETED','PARTIAL','FAILED')),
    price_difference_minor INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
) STRICT;

CREATE TABLE replacement_orders (
    replacement_order_id TEXT PRIMARY KEY,
    exchange_id          TEXT REFERENCES exchanges(exchange_id),
    source_unit_id       TEXT NOT NULL REFERENCES order_line_units(unit_id),
    target_sku           TEXT NOT NULL REFERENCES sku_variants(sku_id),
    operation_id         TEXT NOT NULL,
    shipment_id          TEXT REFERENCES shipments(shipment_id),
    state                TEXT NOT NULL CHECK (state IN ('CREATED','SHIPPED','DELIVERED','FAILED')),
    created_at           TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- determinism guard
-- Every business table records the fixture node that produced its rows so the
-- canonical export and the reset isolation check never depend on rowid order.
