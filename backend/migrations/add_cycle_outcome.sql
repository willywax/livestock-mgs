-- feat/cycle-outcome: explicit cycle result + cycle change log. Additive only.
-- Apply to the test DB first. Startup (bootstrap.py) does the same via create_all + ADD COLUMN.
BEGIN;
SET LOCAL lock_timeout = '10s';
ALTER TABLE reproductive_cycles ADD COLUMN IF NOT EXISTS closed_result VARCHAR(20);
CREATE TABLE IF NOT EXISTS reproductive_cycle_changes (
    id SERIAL PRIMARY KEY,
    cycle_id INTEGER NOT NULL,
    animal_id INTEGER,
    changed_by INTEGER REFERENCES users(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source VARCHAR(30) NOT NULL,
    source_ref VARCHAR(50),
    before JSON,
    after JSON,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_reproductive_cycle_changes_cycle_id ON reproductive_cycle_changes (cycle_id);
CREATE INDEX IF NOT EXISTS ix_reproductive_cycle_changes_animal_id ON reproductive_cycle_changes (animal_id);
CREATE INDEX IF NOT EXISTS ix_reproductive_cycle_changes_id ON reproductive_cycle_changes (id);
COMMIT;
