CREATE TABLE IF NOT EXISTS walkthrough_requests (
    request_key TEXT PRIMARY KEY,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(id),
    client_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS walkthrough_client_time ON walkthrough_requests(client_hash, created_at);
CREATE TABLE IF NOT EXISTS walkthrough_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    booking_url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_receipts (
    id INTEGER PRIMARY KEY,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    submitted_by INTEGER NOT NULL REFERENCES users(id),
    request_key TEXT NOT NULL,
    vendor TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    purchased_on TEXT NOT NULL,
    created_at TEXT NOT NULL,
    photo BLOB NOT NULL,
    sample INTEGER NOT NULL DEFAULT 0,
    UNIQUE (board_id, submitted_by, request_key)
);
CREATE INDEX IF NOT EXISTS receipts_by_board ON job_receipts(board_id, id);
