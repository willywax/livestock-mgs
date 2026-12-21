-- feat/family-tab: audit table for the admin "Set dam" action (decision 0015). Additive only.
-- Apply to the test DB first. Startup (bootstrap.py create_all) creates the same table.
BEGIN;
SET LOCAL lock_timeout = '10s';
CREATE TABLE IF NOT EXISTS animal_dam_changes (
    id SERIAL PRIMARY KEY,
    animal_id INTEGER NOT NULL REFERENCES animals(id),
    old_dam_id INTEGER,
    new_dam_id INTEGER,
    old_mother_tag VARCHAR(100),
    new_mother_tag VARCHAR(100),
    age_checked BOOLEAN NOT NULL,
    note TEXT,
    changed_by INTEGER NOT NULL REFERENCES users(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_animal_dam_changes_id ON animal_dam_changes (id);
CREATE INDEX IF NOT EXISTS ix_animal_dam_changes_animal_id ON animal_dam_changes (animal_id);
COMMIT;
