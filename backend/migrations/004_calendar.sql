CREATE TABLE IF NOT EXISTS calendar_meetings (
    id INTEGER PRIMARY KEY,
    request_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    starts_at INTEGER NOT NULL,
    duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 5 AND 480),
    location TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('scheduled','requested','cancelled')),
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS calendar_start ON calendar_meetings(starts_at);
