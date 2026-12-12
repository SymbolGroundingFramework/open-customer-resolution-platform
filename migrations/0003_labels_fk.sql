-- OCRP migration 0003: deferred foreign key for labels -> return_requests
-- SQLite cannot ALTER TABLE ADD CONSTRAINT; rebuild labels with the FK present.
-- No data exists at migration time on a fresh database, and the copy is
-- explicitly ordered so replay over an already-populated dev DB is safe.

PRAGMA foreign_keys = OFF;

CREATE TABLE labels_new (
    label_id      TEXT PRIMARY KEY,
    return_id     TEXT REFERENCES return_requests(return_id),
    operation_id  TEXT,
    state         TEXT NOT NULL CHECK (state IN ('REQUESTED','ISSUED','FAILED')),
    document_ref  TEXT,
    created_at    TEXT NOT NULL
) STRICT;

INSERT INTO labels_new (label_id, return_id, operation_id, state, document_ref, created_at)
SELECT label_id, return_id, operation_id, state, document_ref, created_at
FROM labels ORDER BY label_id;

DROP TABLE labels;
ALTER TABLE labels_new RENAME TO labels;

CREATE INDEX idx_labels_return ON labels(return_id);

PRAGMA foreign_keys = ON;
