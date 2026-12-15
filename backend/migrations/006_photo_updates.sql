CREATE TABLE IF NOT EXISTS job_photo_updates (
    id INTEGER PRIMARY KEY,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    submitted_by INTEGER NOT NULL REFERENCES users(id),
    request_key TEXT NOT NULL,
    description TEXT NOT NULL,
    created_at TEXT NOT NULL,
    photo BLOB NOT NULL,
    UNIQUE (board_id, submitted_by, request_key)
);
CREATE INDEX IF NOT EXISTS photo_updates_by_board ON job_photo_updates(board_id, id);
