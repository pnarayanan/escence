ALTER TABLE items
    ADD COLUMN IF NOT EXISTS last_missed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS resolved_by TEXT CHECK (resolved_by IN ('user', 'scan')),
    ADD COLUMN IF NOT EXISTS pending_question TEXT CHECK (pending_question IN ('used_or_tossed'));

CREATE TABLE shopping_list_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'purchased', 'dismissed')),
    source_item_id UUID REFERENCES items(id) ON DELETE SET NULL,
    last_outcome TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (household_id, id)
);

CREATE UNIQUE INDEX idx_shopping_one_open_per_food
    ON shopping_list_items (household_id, normalized_name)
    WHERE status = 'open';

CREATE INDEX idx_shopping_household_status
    ON shopping_list_items (household_id, status, updated_at DESC);

ALTER TABLE shopping_list_items ENABLE ROW LEVEL SECURITY;
CREATE POLICY shopping_list_isolation ON shopping_list_items
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON shopping_list_items TO escence_app;
