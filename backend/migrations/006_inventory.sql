CREATE TABLE IF NOT EXISTS inventory_items (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL COLLATE NOCASE UNIQUE,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    storage TEXT NOT NULL,
    reorder_milli INTEGER NOT NULL CHECK (reorder_milli >= 0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_moves (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    job_id INTEGER REFERENCES jobs(id) ON DELETE RESTRICT,
    request_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('receive','issue','return','count')),
    delta_milli INTEGER NOT NULL,
    job_net_milli INTEGER,
    balance_milli INTEGER NOT NULL CHECK (balance_milli >= 0),
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS inventory_moves_item ON inventory_moves(item_id,id DESC);
CREATE INDEX IF NOT EXISTS inventory_moves_job ON inventory_moves(item_id,job_id,kind);
CREATE TABLE IF NOT EXISTS inventory_quotes (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    supplier TEXT NOT NULL,
    supplier_key TEXT NOT NULL,
    observed_on TEXT NOT NULL,
    unit_cents INTEGER NOT NULL CHECK (unit_cents > 0),
    reference TEXT NOT NULL,
    UNIQUE(item_id, supplier_key, observed_on)
);
CREATE INDEX IF NOT EXISTS inventory_quotes_item_date ON inventory_quotes(item_id, observed_on DESC, id DESC);
