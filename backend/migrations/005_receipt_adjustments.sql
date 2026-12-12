CREATE TABLE IF NOT EXISTS receipt_adjustments (
    id INTEGER PRIMARY KEY,
    receipt_id INTEGER NOT NULL REFERENCES job_receipts(id) ON DELETE CASCADE,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    request_key TEXT NOT NULL,
    previous_cents INTEGER NOT NULL CHECK (previous_cents >= 0),
    adjusted_cents INTEGER NOT NULL CHECK (adjusted_cents >= 0),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (receipt_id, request_key)
);
CREATE INDEX IF NOT EXISTS receipt_adjustments_latest ON receipt_adjustments(receipt_id, id DESC);
