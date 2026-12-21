-- feat/mortality: 1 Jan head and mortality targets (decision 0016). Additive only: two new tables.
-- Apply to the test DB first. Startup (bootstrap.py create_all) creates the same tables.
-- Rollback: DROP TABLE herd_opening, mortality_targets (herd_opening is recomputable; targets would be lost).
BEGIN;
SET LOCAL lock_timeout = '10s';
CREATE TABLE IF NOT EXISTS herd_opening (
    id SERIAL PRIMARY KEY,
    year INTEGER NOT NULL,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    species speciestype NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    head INTEGER NOT NULL,
    source VARCHAR(20) NOT NULL,
    computed_at TIMESTAMPTZ DEFAULT now(),
    computed_by INTEGER REFERENCES users(id),
    CONSTRAINT uq_herd_opening UNIQUE (year, location_id, species, category_id)
);
CREATE INDEX IF NOT EXISTS ix_herd_opening_year ON herd_opening (year);
CREATE TABLE IF NOT EXISTS mortality_targets (
    id SERIAL PRIMARY KEY,
    year INTEGER NOT NULL,
    species speciestype NOT NULL,
    category_id INTEGER REFERENCES categories(id),
    target_pct NUMERIC(5, 2) NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mortality_targets_year ON mortality_targets (year);
COMMIT;
