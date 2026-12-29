CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL UNIQUE,
    name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE households (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE memberships (
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('owner', 'member')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (household_id, user_id)
);

CREATE TABLE locations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (name IN ('fridge', 'freezer', 'pantry', 'counter')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (household_id, name),
    UNIQUE (household_id, id)
);

CREATE TABLE scans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    location_id UUID NOT NULL,
    created_by UUID,
    tier TEXT NOT NULL CHECK (tier IN ('routine', 'thorough', 'reanalyze')),
    status TEXT NOT NULL CHECK (
        status IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING', 'COMPLETED', 'FAILED')
    ),
    video_path TEXT,
    raw_response_path TEXT,
    transcript TEXT,
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (household_id, id),
    FOREIGN KEY (household_id, location_id) REFERENCES locations(household_id, id)
);

CREATE TABLE items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    location_id UUID,
    label TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT,
    position_note TEXT,
    storage_tip TEXT,
    quantity_note TEXT,
    status TEXT NOT NULL CHECK (status IN ('PRESENT', 'UNSEEN', 'CONSUMED', 'WASTED')),
    missed_scans INTEGER NOT NULL DEFAULT 0 CHECK (missed_scans >= 0),
    last_seen_scan_id UUID,
    bought_at DATE NOT NULL DEFAULT CURRENT_DATE,
    expires_at DATE,
    resolved_at DATE,
    last_user_action_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (household_id, label),
    UNIQUE (household_id, id),
    FOREIGN KEY (household_id, location_id) REFERENCES locations(household_id, id),
    FOREIGN KEY (household_id, last_seen_scan_id) REFERENCES scans(household_id, id)
);

CREATE TABLE jobs (
    scan_id UUID PRIMARY KEY,
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('QUEUED', 'PROCESSING', 'COMPLETED', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_expires_at TIMESTAMPTZ,
    lease_token UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (household_id, scan_id) REFERENCES scans(household_id, id) ON DELETE CASCADE
);

CREATE TABLE item_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    item_id UUID NOT NULL,
    scan_id UUID,
    user_id UUID,
    old_status TEXT,
    new_status TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (household_id, item_id) REFERENCES items(household_id, id) ON DELETE CASCADE,
    FOREIGN KEY (household_id, scan_id) REFERENCES scans(household_id, id),
    FOREIGN KEY (household_id, user_id) REFERENCES memberships(household_id, user_id)
);

CREATE TABLE usage_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    scan_id UUID NOT NULL,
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
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (household_id, scan_id) REFERENCES scans(household_id, id) ON DELETE CASCADE
);

CREATE FUNCTION current_household_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.household_id', true), '')::uuid
$$;

CREATE FUNCTION current_user_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.user_id', true), '')::uuid
$$;

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
CREATE POLICY users_household_isolation ON users
    USING (
        id = current_user_id()
        OR EXISTS (
            SELECT 1
            FROM memberships m
            WHERE m.household_id = current_household_id()
              AND m.user_id = users.id
        )
    )
    WITH CHECK (
        id = current_user_id()
        OR EXISTS (
            SELECT 1
            FROM memberships m
            WHERE m.household_id = current_household_id()
              AND m.user_id = users.id
        )
    );

ALTER TABLE households ENABLE ROW LEVEL SECURITY;
CREATE POLICY households_isolation ON households
    USING (id = current_household_id())
    WITH CHECK (id = current_household_id());

ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
CREATE POLICY memberships_isolation ON memberships
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE locations ENABLE ROW LEVEL SECURITY;
CREATE POLICY locations_isolation ON locations
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE scans ENABLE ROW LEVEL SECURITY;
CREATE POLICY scans_isolation ON scans
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE items ENABLE ROW LEVEL SECURITY;
CREATE POLICY items_isolation ON items
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
CREATE POLICY jobs_isolation ON jobs
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE item_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY item_events_isolation ON item_events
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

ALTER TABLE usage_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY usage_log_isolation ON usage_log
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

GRANT USAGE ON SCHEMA public TO escence_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    users,
    households,
    memberships,
    locations,
    scans,
    items,
    jobs,
    item_events,
    usage_log
TO escence_app;
