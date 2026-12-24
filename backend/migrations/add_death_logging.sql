-- Structured death logging (all nullable, repeatable). Bootstrap runs it on every start.
ALTER TABLE events ADD COLUMN IF NOT EXISTS death_type VARCHAR(20);
ALTER TABLE events ADD COLUMN IF NOT EXISTS last_seen_healthy DATE;
ALTER TABLE events ADD COLUMN IF NOT EXISTS sick_since DATE;
ALTER TABLE events ADD COLUMN IF NOT EXISTS predator TEXT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS slaughter_reason TEXT;
-- Add without a default first, so historical rows are backfilled from created_at, not migration time.
ALTER TABLE events ADD COLUMN IF NOT EXISTS logged_at TIMESTAMPTZ;
UPDATE events SET logged_at = created_at WHERE logged_at IS NULL AND created_at IS NOT NULL;
ALTER TABLE events ALTER COLUMN logged_at SET DEFAULT now();
-- Databases that ran the first version of this file got now() on old death rows: repair those once.
UPDATE events SET logged_at = created_at WHERE event_type = 'DEATH' AND death_type IS NULL AND logged_at IS DISTINCT FROM created_at;
