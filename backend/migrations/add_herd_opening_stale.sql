-- feat/mortality round 2: herd_opening.stale (decision 0016). Additive only: one nullable column with a default.
-- Apply after add_mortality_year.sql, on the test DB first. Startup (bootstrap.py) adds the same column.
-- Rollback: ALTER TABLE herd_opening DROP COLUMN stale (only the flag is lost; rebuild a year to be safe).
BEGIN;
SET LOCAL lock_timeout = '10s';
ALTER TABLE herd_opening ADD COLUMN IF NOT EXISTS stale BOOLEAN DEFAULT FALSE;
COMMIT;
