-- OCRP migration 0002: resolution core - operations, economic ledger, cases, audit
-- contracts/transactions.md Sec.1-Sec.4, contracts/customer_experience.md Sec.1, SPEC Sec.3.

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- intent & proposals
-- A proposal is what an agent/model may *suggest*. It never creates an effect.
CREATE TABLE intent_revisions (
    case_id           TEXT NOT NULL,
    intent_revision   INTEGER NOT NULL,
    state             TEXT NOT NULL CHECK (state IN ('ACTIVE','SUPERSEDED')),
    summary           TEXT NOT NULL,
    structured_json   TEXT NOT NULL,
    superseded_by     INTEGER,
    created_at        TEXT NOT NULL,
    actor             TEXT NOT NULL,
    PRIMARY KEY (case_id, intent_revision)
) STRICT;

CREATE TABLE proposals (
    proposal_id     TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL,
    intent_revision INTEGER NOT NULL,
    action_type     TEXT NOT NULL,
    payload_hash    TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('PROPOSED','PRECHECKED','AWAITING_CONSENT','AUTHORIZED','SUPERSEDED','EXPIRED','REJECTED')),
    decision_json   TEXT,
    policy_version  TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    FOREIGN KEY (case_id, intent_revision) REFERENCES intent_revisions(case_id, intent_revision)
) STRICT;

CREATE INDEX idx_proposals_case ON proposals(case_id, state);

-- ---------------------------------------------------------------- entitlements
-- Cumulative economic accounting per purchased unit. TRX-001 / TRX-002.
CREATE TABLE entitlements (
    entitlement_id            TEXT PRIMARY KEY,
    unit_id                   TEXT NOT NULL UNIQUE,
    account_id                TEXT NOT NULL REFERENCES accounts(account_id),
    tenant_id                 TEXT NOT NULL REFERENCES tenants(tenant_id),
    order_id                  TEXT NOT NULL,
    order_line_id             TEXT NOT NULL,
    sku_id                    TEXT NOT NULL,
    currency                  TEXT NOT NULL,
    captured_paid_minor       INTEGER NOT NULL CHECK (captured_paid_minor >= 0),
    refundable_capacity_minor INTEGER NOT NULL CHECK (refundable_capacity_minor >= 0),
    returned_qty              INTEGER NOT NULL DEFAULT 0,
    replaced_qty              INTEGER NOT NULL DEFAULT 0,
    exchanged_qty             INTEGER NOT NULL DEFAULT 0,
    credited_minor            INTEGER NOT NULL DEFAULT 0,
    disputed_minor            INTEGER NOT NULL DEFAULT 0,
    version                   INTEGER NOT NULL DEFAULT 1,
    updated_at                TEXT NOT NULL,
    CHECK (refundable_capacity_minor <= captured_paid_minor)
) STRICT;

CREATE INDEX idx_ent_acct ON entitlements(account_id);

-- ---------------------------------------------------------------- operations
CREATE TABLE operations (
    operation_id        TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL,
    account_id          TEXT NOT NULL REFERENCES accounts(account_id),
    principal_customer_id TEXT NOT NULL,
    actor_kind          TEXT NOT NULL CHECK (actor_kind IN ('CUSTOMER','OPERATOR','SYSTEM_JOB','DELEGATE')),
    case_id             TEXT,
    issue_id            TEXT,
    intent_revision     INTEGER,
    policy_version      TEXT NOT NULL,
    action_type         TEXT NOT NULL,
    payload_json        TEXT NOT NULL,
    payload_hash        TEXT NOT NULL,
    consent_id          TEXT,
    entitlement_ids_json TEXT NOT NULL,
    idempotency_key     TEXT NOT NULL,
    effect_class        TEXT NOT NULL CHECK (effect_class IN ('FINANCIAL','INVENTORY','MERCHANDISE','RECORD')),
    phase               TEXT NOT NULL CHECK (phase IN (
        'PROPOSED','PRECHECKED','AWAITING_CONSENT','AUTHORIZED','RESERVED','DISPATCHING',
        'CONFIRMED','REJECTED','OUTCOME_UNKNOWN','VERIFIED','FAILED_VERIFICATION','RECONCILING',
        'SUPERSEDED','CANCELLED','PARTIAL','EXPIRED')),
    external_key        TEXT NOT NULL UNIQUE,
    amount_minor        INTEGER,
    currency            TEXT,
    attempts            INTEGER NOT NULL DEFAULT 0,
    reconciliation_state TEXT NOT NULL DEFAULT 'NOT_REQUIRED' CHECK (reconciliation_state IN ('NOT_REQUIRED','PENDING','VERIFIED','FAILED','UNCERTAIN')),
    result_code         TEXT,
    result_json         TEXT,
    verification_ref    TEXT,
    is_human_session    INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    dispatched_at       TEXT,
    terminal_at         TEXT,
    UNIQUE (idempotency_key, account_id)
) STRICT;

CREATE INDEX idx_ops_phase ON operations(phase);
CREATE INDEX idx_ops_account ON operations(account_id);

CREATE TABLE effect_attempts (
    attempt_id     TEXT PRIMARY KEY,
    operation_id   TEXT NOT NULL REFERENCES operations(operation_id),
    attempt_no     INTEGER NOT NULL,
    fence_token    INTEGER NOT NULL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    outcome        TEXT NOT NULL CHECK (outcome IN ('IN_FLIGHT','SUCCESS','FAILURE','UNKNOWN','CRASHED')),
    backend        TEXT NOT NULL,
    external_key   TEXT NOT NULL,
    request_json   TEXT,
    response_json  TEXT,
    error          TEXT,
    UNIQUE (operation_id, attempt_no)
) STRICT;

-- Mixed-benefit serialisation: every outbound effect names the entitlements it spends.
CREATE TABLE operation_entitlements (
    operation_id   TEXT NOT NULL REFERENCES operations(operation_id),
    entitlement_id TEXT NOT NULL,
    amount_minor   INTEGER NOT NULL,
    role           TEXT NOT NULL CHECK (role IN ('PRIMARY','DIFFERENCE','COMPENSATION')),
    PRIMARY KEY (operation_id, entitlement_id, role)
) STRICT;

-- ---------------------------------------------------------------- economic ledger
CREATE TABLE liability_reservations (
    reservation_id  TEXT PRIMARY KEY,
    operation_id    TEXT NOT NULL REFERENCES operations(operation_id),
    entitlement_id  TEXT NOT NULL REFERENCES entitlements(entitlement_id),
    amount_minor    INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency        TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('HELD','COMMITTED','RELEASED','AMBIGUOUS')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    release_reason  TEXT,
    -- Financial reservations deliberately carry NO TTL (TRX-006). Only the
    -- inventory hold table has expires_at; ambiguity survives any timeout.
    CONSTRAINT one_active_per_operation_entitlement UNIQUE (operation_id, entitlement_id)
) STRICT;

CREATE INDEX idx_liab_state ON liability_reservations(state);
CREATE INDEX idx_liab_ent ON liability_reservations(entitlement_id);

CREATE TABLE idempotency_records (
    idempotency_key    TEXT NOT NULL,
    account_id         TEXT NOT NULL,
    payload_hash       TEXT NOT NULL,
    operation_id       TEXT REFERENCES operations(operation_id),
    state              TEXT NOT NULL CHECK (state IN ('IN_FLIGHT','COMMITTED','RELEASED','AMBIGUOUS')),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    PRIMARY KEY (idempotency_key, account_id)
) STRICT;

-- ---------------------------------------------------------------- outbox / worker leasing
CREATE TABLE outbox (
    outbox_id       TEXT PRIMARY KEY,
    operation_id    TEXT NOT NULL REFERENCES operations(operation_id),
    sequence        INTEGER NOT NULL,
    topic           TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('PENDING','CLAIMED','SENT','ACKED','FAILED','AMBIGUOUS')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    lease_owner     TEXT,
    lease_expires_at TEXT,
    fence_token     INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX idx_outbox_claim ON outbox(state, next_attempt_at);
CREATE INDEX idx_outbox_op ON outbox(operation_id);

CREATE TABLE worker_leases (
    resource     TEXT PRIMARY KEY,
    owner        TEXT NOT NULL,
    fence_token  INTEGER NOT NULL,
    expires_at   TEXT NOT NULL,
    acquired_at  TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- policy decisions
CREATE TABLE policy_decisions (
    decision_id    TEXT PRIMARY KEY,
    operation_id   TEXT,
    case_id        TEXT,
    policy_version TEXT NOT NULL,
    decision       TEXT NOT NULL CHECK (decision IN ('ALLOW','STEP_UP_REQUIRED','HUMAN_REVIEW','DENY','INSUFFICIENT_EVIDENCE')),
    reasons_json   TEXT NOT NULL,
    inputs_hash    TEXT NOT NULL,
    created_at     TEXT NOT NULL
) STRICT;

CREATE TABLE threat_assessments (
    assessment_id  TEXT PRIMARY KEY,
    principal_id   TEXT,
    session_id     TEXT,
    signal_json    TEXT NOT NULL,
    recommendation TEXT NOT NULL CHECK (recommendation IN ('ALLOW','STEP_UP_REQUIRED','HUMAN_REVIEW','DENY','INSUFFICIENT_EVIDENCE')),
    rule_version   TEXT NOT NULL,
    adapter_status TEXT NOT NULL CHECK (adapter_status IN ('ONLINE','OFFLINE','DEGRADED')),
    created_at     TEXT NOT NULL
) STRICT;

CREATE TABLE rate_buckets (
    bucket_key   TEXT PRIMARY KEY,
    tokens       REAL NOT NULL,
    updated_at   TEXT NOT NULL
) STRICT;

-- ---------------------------------------------------------------- cases (CXP)
CREATE TABLE cases (
    case_id            TEXT PRIMARY KEY,
    tenant_id          TEXT NOT NULL,
    account_id         TEXT NOT NULL REFERENCES accounts(account_id),
    created_by         TEXT NOT NULL,
    state              TEXT NOT NULL CHECK (state IN ('OPEN','PENDING_CUSTOMER','PENDING_SYSTEM','HANDOFF','PARTIALLY_RESOLVED','VERIFIED_RESOLVED','CLOSED_UNRESOLVED','WITHDRAWN')),
    version            INTEGER NOT NULL DEFAULT 1,
    current_intent_revision INTEGER NOT NULL DEFAULT 0,
    summary            TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
) STRICT;

CREATE INDEX idx_cases_account ON cases(account_id);

CREATE TABLE issues (
    issue_id        TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL REFERENCES cases(case_id),
    category        TEXT NOT NULL,
    owner           TEXT NOT NULL CHECK (owner IN ('AI','HUMAN','SYSTEM','CUSTOMER')),
    state           TEXT NOT NULL CHECK (state IN ('OPEN','IN_PROGRESS','AWAITING_CUSTOMER','AWAITING_SYSTEM','RESOLVED','WITHDRAWN','ESCALATED')),
    mandatory       INTEGER NOT NULL CHECK (mandatory IN (0,1)),
    closure_predicate TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX idx_issues_case ON issues(case_id);

CREATE TABLE claims (
    claim_id        TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL REFERENCES cases(case_id),
    issue_id        TEXT REFERENCES issues(issue_id),
    claim_type      TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('VERIFIED','REPORTED','INFERRED','CONFLICTED')),
    statement       TEXT NOT NULL,
    provenance      TEXT NOT NULL,
    source_ref      TEXT,
    freshness       TEXT NOT NULL,
    created_at      TEXT NOT NULL
) STRICT;

CREATE TABLE evidence (
    evidence_id     TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL REFERENCES cases(case_id),
    issue_id        TEXT REFERENCES issues(issue_id),
    operation_id    TEXT,
    kind            TEXT NOT NULL,
    backend         TEXT NOT NULL,
    backend_ref     TEXT NOT NULL,
    observed_at     TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    content_json    TEXT NOT NULL,
    revision        INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE obligations (
    obligation_id   TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL REFERENCES cases(case_id),
    issue_id        TEXT REFERENCES issues(issue_id),
    operation_id    TEXT,
    promised_outcome TEXT NOT NULL,
    due_at          TEXT NOT NULL,
    owner           TEXT NOT NULL CHECK (owner IN ('AI','HUMAN','SYSTEM')),
    assigned_operator TEXT,
    attempts        INTEGER NOT NULL DEFAULT 0,
    max_attempts    INTEGER NOT NULL DEFAULT 5,
    notification_medium TEXT NOT NULL,
    next_attempt_at TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('OPEN','IN_PROGRESS','FULFILLED','FAILED','ESCALATED','CANCELLED')),
    escalation_at   TEXT,
    outcome         TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX idx_oblig_due ON obligations(state, next_attempt_at);

CREATE TABLE handoffs (
    handoff_id     TEXT PRIMARY KEY,
    case_id        TEXT NOT NULL REFERENCES cases(case_id),
    requested_at   TEXT NOT NULL,
    requested_by   TEXT NOT NULL,
    queue          TEXT NOT NULL,
    assigned_operator TEXT,
    accepted_at    TEXT,
    completed_at   TEXT,
    state          TEXT NOT NULL CHECK (state IN ('REQUESTED','ASSIGNED','ACCEPTED','COMPLETED','ABANDONED')),
    context_json   TEXT NOT NULL,
    reason         TEXT NOT NULL
) STRICT;

CREATE TABLE notifications (
    notification_id TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL REFERENCES cases(case_id),
    obligation_id   TEXT,
    medium          TEXT NOT NULL CHECK (medium IN ('EMAIL','SMS','ONSCREEN')),
    destination_hash TEXT NOT NULL,
    consent_basis   TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('QUEUED','SENT','FAILED','SUPPRESSED')),
    created_at      TEXT NOT NULL,
    sent_at         TEXT
) STRICT;

-- ---------------------------------------------------------------- audit
CREATE TABLE audit_events (
    seq            INTEGER PRIMARY KEY,
    event_id       TEXT NOT NULL UNIQUE,
    occurred_at    TEXT NOT NULL,
    actor          TEXT NOT NULL,
    actor_kind     TEXT NOT NULL,
    action         TEXT NOT NULL,
    target_kind    TEXT NOT NULL,
    target_id      TEXT NOT NULL,
    correlation    TEXT NOT NULL,
    case_id        TEXT,
    operation_id   TEXT,
    session_id     TEXT,
    outcome        TEXT NOT NULL,
    detail_json    TEXT NOT NULL,
    redactions     TEXT NOT NULL DEFAULT '[]',
    prev_hash      TEXT NOT NULL,
    event_hash     TEXT NOT NULL
) STRICT;

CREATE TRIGGER audit_events_no_update
BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER audit_events_no_delete
BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE INDEX idx_audit_case ON audit_events(case_id, seq);
CREATE INDEX idx_audit_operation ON audit_events(operation_id, seq);

-- ---------------------------------------------------------------- voice / interaction (VOI)
CREATE TABLE voice_sessions (
    voice_session_id TEXT PRIMARY KEY,
    case_id          TEXT REFERENCES cases(case_id),
    session_id       TEXT REFERENCES auth_sessions(session_id),
    runtime          TEXT NOT NULL,
    room_ref         TEXT NOT NULL,
    opened_at        TEXT NOT NULL,
    closed_at        TEXT,
    adapter_status   TEXT NOT NULL CHECK (adapter_status IN ('SUPPORTED','UNSUPPORTED','UNKNOWN','SCAFFOLD'))
) STRICT;

CREATE TABLE voice_events (
    event_id        TEXT PRIMARY KEY,
    voice_session_id TEXT NOT NULL REFERENCES voice_sessions(voice_session_id),
    schema_version  TEXT NOT NULL,
    session_id      TEXT NOT NULL,
    turn_id         TEXT NOT NULL,
    generation_id   TEXT,
    origin          TEXT NOT NULL CHECK (origin IN ('BROWSER','SERVER','ADAPTER')),
    event_type      TEXT NOT NULL,
    source_monotonic_time_ms INTEGER NOT NULL,
    received_utc    TEXT NOT NULL,
    sequence        INTEGER NOT NULL,
    causal_parents  TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    evidence_ref    TEXT,
    UNIQUE (voice_session_id, sequence)
) STRICT;

CREATE TABLE playback_receipts (
    receipt_id       TEXT PRIMARY KEY,
    voice_session_id TEXT NOT NULL REFERENCES voice_sessions(voice_session_id),
    generation_id    TEXT NOT NULL,
    audio_ms_played  INTEGER NOT NULL,
    played_chars     INTEGER NOT NULL,
    quality          TEXT NOT NULL CHECK (quality IN ('EXACT','ESTIMATED','UNKNOWN')),
    observed_at      TEXT NOT NULL
) STRICT;

CREATE TABLE transcript_segments (
    segment_id       TEXT PRIMARY KEY,
    voice_session_id TEXT NOT NULL REFERENCES voice_sessions(voice_session_id),
    turn_id          TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('PARTIAL','FINAL')),
    text             TEXT NOT NULL,
    audio_start_ms   INTEGER NOT NULL,
    audio_end_ms     INTEGER NOT NULL,
    latency_ms       INTEGER,
    created_at       TEXT NOT NULL
) STRICT;

CREATE TABLE latency_samples (
    sample_id     TEXT PRIMARY KEY,
    metric        TEXT NOT NULL,
    value_ms      INTEGER NOT NULL,
    session_ref   TEXT,
    recorded_at   TEXT NOT NULL
) STRICT;
