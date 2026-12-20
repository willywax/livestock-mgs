-- Requires add_tag_search_indexes.sql. Additive; do not fabricate historical dams.
ALTER TABLE animals ADD COLUMN IF NOT EXISTS dam_id integer REFERENCES animals(id);
ALTER TABLE animals ADD COLUMN IF NOT EXISTS birth_farm_id integer REFERENCES locations(id);
ALTER TABLE animals ADD COLUMN IF NOT EXISTS birth_cycle_id integer REFERENCES reproductive_cycles(id);
CREATE INDEX IF NOT EXISTS ix_animals_dam_id ON animals(dam_id);
CREATE INDEX IF NOT EXISTS ix_animals_birth_cycle_id ON animals(birth_cycle_id);
ALTER TABLE reproductive_cycles ADD COLUMN IF NOT EXISTS offspring json;
ALTER TABLE reproductive_cycles ADD COLUMN IF NOT EXISTS birth_farm_id integer REFERENCES locations(id);
ALTER TABLE reproductive_cycles ADD COLUMN IF NOT EXISTS birth_event_id integer REFERENCES events(id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_cycle_birth_event ON reproductive_cycles(birth_event_id);
ALTER TABLE events ADD COLUMN IF NOT EXISTS offspring json;
