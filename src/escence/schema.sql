-- Escence SQLite schema (V1 local-first store)
-- Plain sqlite3; foreign keys are enforced per connection in db.connect().

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS scans (
    scan_id TEXT PRIMARY KEY,
    video_path TEXT NOT NULL,
    raw_response_path TEXT,
    tier TEXT NOT NULL CHECK (tier IN ('routine', 'thorough', 'reanalyze')),
    location TEXT CHECK (location IS NULL OR location IN ('fridge', 'freezer', 'pantry', 'counter')),
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'COMPLETED', 'FAILED')),
    transcript TEXT,
    warnings TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_items (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT,
    storage_location TEXT CHECK (
        storage_location IS NULL OR storage_location IN ('fridge', 'freezer', 'pantry', 'counter')
    ),
    position_note TEXT,
    storage_tip TEXT,
    quantity_note TEXT,
    status TEXT NOT NULL CHECK (status IN ('PRESENT', 'UNSEEN', 'CONSUMED', 'WASTED')),
    missed_scans INTEGER NOT NULL DEFAULT 0 CHECK (missed_scans >= 0),
    last_seen_scan_id TEXT REFERENCES scans(scan_id) ON DELETE SET NULL,
    bought_at TEXT NOT NULL,
    expires_at TEXT,
    resolved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id) ON DELETE CASCADE,
    tier TEXT NOT NULL CHECK (tier IN ('routine', 'thorough', 'reanalyze')),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    input_tokens INTEGER NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    reasoning_tokens INTEGER NOT NULL DEFAULT 0 CHECK (reasoning_tokens >= 0),
    video_fps_effective REAL CHECK (video_fps_effective IS NULL OR video_fps_effective > 0),
    frames_processed INTEGER CHECK (frames_processed IS NULL OR frames_processed >= 0),
    estimated_cost_usd REAL CHECK (estimated_cost_usd IS NULL OR estimated_cost_usd >= 0),
    warnings TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inventory_items_status
    ON inventory_items (status);

CREATE INDEX IF NOT EXISTS idx_usage_log_scan_id
    ON usage_log (scan_id);
