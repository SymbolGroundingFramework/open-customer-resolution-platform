-- OCRP migration 0004: external simulator databases.
-- These are NOT applied to ocrp.sqlite. Each simulator owns its own file
-- (ADR-008) and this file is run against each of processor/warehouse/carrier.
-- `:scope:` is substituted by the migrator with the simulator name so a single
-- DDL file can create three deliberately separate databases.

PRAGMA foreign_keys = ON;

CREATE TABLE sim_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

-- Raw, append-only external effects. The authoritative record of what the outer
-- world actually did. Nothing here is ever updated in place except `state`,
-- and every state change appends an audit row.
CREATE TABLE external_effects (
    effect_id        TEXT PRIMARY KEY,
    operation_key    TEXT NOT NULL UNIQUE,       -- OCRP's stable external_key
    idempotency_key  TEXT NOT NULL,
    effect_kind      TEXT NOT NULL,
    account_id       TEXT NOT NULL,
    entitlement_id   TEXT,
    amount_minor     INTEGER NOT NULL DEFAULT 0,
    currency         TEXT NOT NULL DEFAULT 'USD',
    payload_hash     TEXT NOT NULL,
    payload_json     TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('COMMITTED','REVERSED','PENDING')),
    created_at       TEXT NOT NULL,
    -- processor-specific observable: a committed effect may briefly be invisible
    -- to reads to model eventual visibility.
    visible_after    TEXT
) STRICT;

CREATE INDEX idx_effects_account ON external_effects(account_id);
CREATE INDEX idx_effects_entitlement ON external_effects(entitlement_id);

CREATE TABLE external_effect_audit (
    seq         INTEGER PRIMARY KEY,
    effect_id   TEXT NOT NULL,
    at          TEXT NOT NULL,
    event       TEXT NOT NULL,
    detail_json TEXT NOT NULL
) STRICT;

CREATE TABLE external_calls (
    call_id       TEXT PRIMARY KEY,
    operation_key TEXT,
    endpoint      TEXT NOT NULL,
    received_at   TEXT NOT NULL,
    status        TEXT NOT NULL,
    detail_json   TEXT NOT NULL
) STRICT;

-- Processor-only money detail. Present but unused by warehouse/carrier.
CREATE TABLE processor_settlements (
    settlement_id TEXT PRIMARY KEY,
    effect_id     TEXT NOT NULL UNIQUE,
    operation_key TEXT NOT NULL,
    amount_minor  INTEGER NOT NULL,
    currency      TEXT NOT NULL,
    settled_at    TEXT NOT NULL,
    network_ref   TEXT NOT NULL
) STRICT;

CREATE TABLE processor_reversals (
    reversal_id   TEXT PRIMARY KEY,
    effect_id     TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    amount_minor  INTEGER NOT NULL,
    reason        TEXT NOT NULL,
    reversed_at   TEXT NOT NULL
) STRICT;

-- Warehouse inventory truth, maintained by the warehouse's own service.
CREATE TABLE warehouse_stock (
    sku_id      TEXT NOT NULL,
    location_id TEXT NOT NULL,
    on_hand     INTEGER NOT NULL CHECK (on_hand >= 0),
    PRIMARY KEY (sku_id, location_id)
) STRICT;

CREATE TABLE warehouse_moves (
    move_id       TEXT PRIMARY KEY,
    sku_id        TEXT NOT NULL,
    location_id   TEXT NOT NULL,
    delta_qty     INTEGER NOT NULL,
    cause         TEXT NOT NULL,
    operation_key TEXT,
    occurred_at   TEXT NOT NULL
) STRICT;

-- Carrier tracking truth, maintained by the carrier's own service.
CREATE TABLE carrier_events (
    event_id           TEXT PRIMARY KEY,
    tracking_id        TEXT NOT NULL,
    carrier_event_code TEXT NOT NULL,
    event_time         TEXT NOT NULL,
    received_at        TEXT NOT NULL,
    source             TEXT NOT NULL,
    authenticity       TEXT NOT NULL
) STRICT;

-- Fault-injection controls. Each simulator reads its own row.
CREATE TABLE sim_faults (
    fault_id   TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN (
        'NO_FAULT','DELAY','TIMEOUT_AFTER_COMMIT','TIMEOUT_BEFORE_COMMIT',
        'EVENTUAL_VISIBILITY','DUPLICATE','CRASH_AFTER_COMMIT','REJECT','CALLBACK_REPLAY')),
    scope      TEXT NOT NULL,
    params_json TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE sim_callbacks (
    callback_id   TEXT PRIMARY KEY,
    operation_key TEXT NOT NULL,
    tenant_id     TEXT NOT NULL,
    payload_json  TEXT NOT NULL,
    signature     TEXT NOT NULL,
    issued_at     TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    consumed      INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0,1))
) STRICT;
