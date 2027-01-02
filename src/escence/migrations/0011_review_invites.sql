ALTER TABLE invites DROP CONSTRAINT invites_kind_check;
ALTER TABLE invites
    ADD CONSTRAINT invites_kind_check
    CHECK (kind IN ('new_household', 'join_household', 'review'));

ALTER TABLE invites DROP CONSTRAINT invites_check;
ALTER TABLE invites
    ADD CONSTRAINT invites_check
    CHECK (
        (kind IN ('new_household', 'review') AND household_id IS NULL)
        OR (kind = 'join_household' AND household_id IS NOT NULL)
    );
