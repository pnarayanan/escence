ALTER TABLE locations
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'pantry'
    CHECK (kind IN ('fridge', 'freezer', 'pantry', 'counter'));

UPDATE locations SET kind = name WHERE name IN ('fridge', 'freezer', 'pantry', 'counter');

ALTER TABLE items
    ADD COLUMN IF NOT EXISTS brand TEXT,
    ADD COLUMN IF NOT EXISTS identified BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS amount_left TEXT NOT NULL DEFAULT 'unknown'
        CHECK (amount_left IN ('full', 'some', 'low', 'unknown')),
    ADD COLUMN IF NOT EXISTS expiry_source TEXT
        CHECK (expiry_source IN ('label', 'estimate'));
