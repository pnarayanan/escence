ALTER TABLE locations DROP CONSTRAINT IF EXISTS locations_name_check;

ALTER TABLE locations
    ADD CONSTRAINT locations_name_format_check
    CHECK (name ~ '^[a-z0-9]+(_[a-z0-9]+)*$');

ALTER TABLE locations
    ADD CONSTRAINT locations_name_length_check
    CHECK (char_length(name) BETWEEN 1 AND 60);
