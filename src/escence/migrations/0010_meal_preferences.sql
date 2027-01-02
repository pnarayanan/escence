CREATE TABLE meal_preferences (
    household_id UUID PRIMARY KEY REFERENCES households(id) ON DELETE CASCADE,
    diet TEXT NOT NULL DEFAULT 'any'
        CHECK (diet IN ('any', 'vegetarian', 'vegan', 'mediterranean', 'high_protein', 'light')),
    cuisines TEXT[] NOT NULL DEFAULT '{}',
    meal_types TEXT[] NOT NULL DEFAULT ARRAY['breakfast', 'lunch', 'dinner'],
    avoid_ingredients TEXT[] NOT NULL DEFAULT '{}',
    max_prep_minutes INTEGER NOT NULL DEFAULT 45 CHECK (max_prep_minutes >= 5 AND max_prep_minutes <= 180),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE meal_preferences ENABLE ROW LEVEL SECURITY;
CREATE POLICY meal_preferences_isolation ON meal_preferences
    USING (household_id = current_household_id())
    WITH CHECK (household_id = current_household_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON meal_preferences TO escence_app;
