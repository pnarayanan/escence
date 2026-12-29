CREATE TABLE identities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (issuer, subject)
);

CREATE INDEX idx_identities_user_id ON identities (user_id);

CREATE TABLE sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash TEXT NOT NULL UNIQUE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_sessions_user_id ON sessions (user_id);

CREATE TABLE invites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('new_household', 'join_household')),
    household_id UUID REFERENCES households(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (kind = 'new_household' AND household_id IS NULL)
        OR (kind = 'join_household' AND household_id IS NOT NULL)
    )
);

DROP POLICY memberships_isolation ON memberships;
CREATE POLICY memberships_isolation ON memberships
    USING (
        household_id = current_household_id()
        OR user_id = current_user_id()
    )
    WITH CHECK (household_id = current_household_id());

DROP POLICY households_isolation ON households;
CREATE POLICY households_isolation ON households
    USING (
        id = current_household_id()
        OR EXISTS (
            SELECT 1
            FROM memberships m
            WHERE m.household_id = households.id
              AND m.user_id = current_user_id()
        )
    )
    WITH CHECK (id = current_household_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON
    identities,
    sessions,
    invites
TO escence_app;
