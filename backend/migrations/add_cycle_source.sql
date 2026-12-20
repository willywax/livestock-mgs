-- Calving backfill marker (feat/calving). Additive, nullable, rerunnable.
-- Apply before deploying and before running scripts/backfill_calvings.py.
-- bootstrap.py runs the same statement on startup.
BEGIN;
SET LOCAL lock_timeout = '10s';
ALTER TABLE reproductive_cycles ADD COLUMN IF NOT EXISTS source VARCHAR(20);
COMMIT;
-- Rollback: leave the nullable column in place; old code ignores it.
