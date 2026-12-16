CREATE TABLE IF NOT EXISTS job_measurements (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('magicplan', 'hover')),
    filename TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS measurements_by_job ON job_measurements(job_id, id);
