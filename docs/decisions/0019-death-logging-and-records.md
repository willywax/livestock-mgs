# 0019: Structured death logging and the death list

Date: 2026-12-23 · Branch `feat/death-logging` (covers the MR-1 "death logging" and MR-2 "death records" specs)

## Context
Deaths came from six write paths (batch daily log, single event, event edit, daily-log move, animal page, register status edit) with different checks. Count-only deaths with no animal were allowed, so per-animal mortality analysis was impossible. The mortality dashboard showed totals that could not be opened to see the animals behind them.

## Decision
1. **One validator.** `services/death_logging.validate_death` runs on every death write path. It requires a tag resolved by `tag_match` within the log's farm and species, an ACTIVE animal, a matching category, `count` equal to the number of animals, a `death_type`, and the type's own field (SUDDEN `last_seen_healthy`, ILLNESS `sick_since`, SLAUGHTER `slaughter_reason`). Dates must not be after the death date, and the death date must not be after today (EAT). Failures are 422 with a plain string. Status and stock sync are unchanged.
2. **Additive columns** on `events` (`migrations/add_death_logging.sql`, also run by bootstrap): `death_type`, `last_seen_healthy`, `sick_since`, `predator`, `slaughter_reason`, `logged_at` (server-set, default `now()`, backfilled from `created_at`). The existing `cause_of_death(_id)` is shown as "Logged cause".
3. **Legacy count-only deaths stay readable.** API `animal_label = "untagged"`.
4. **Death list = one row per animal**, plus one `untagged` row holding any head an event counted without a linked animal. Every row carries `head`, so `total_head` for a filter equals the report's sum of `Event.count` for the same filter. That is the drill-down contract, and tests cover it.
5. **Filters run on the server.** Date, farm, species, category, death type and `cause_id` filter in SQL. Age group, sex, tag, cause text, treated by, review status, preventable and sorting run in Python over that result. At farm scale (thousands of deaths) this is cheap.
6. **Excel without a dependency.** A minimal OOXML workbook is written with `zipfile`. Tags are always text cells. CSV prefixes tags with a tab.

## Not built (no data exists yet)
There is no death review table, so `cause_confirmed`, `preventable`, `review_status` (always `unreviewed`), reviewer fields and `review` are placeholders. No per-animal health treatments are recorded, so the record's "health events for that animal" are its `animal_notes` in the 30-day window, plus group `farm_health_events` at the farm. Event edits are not audited, so the change history holds only the "logged" entry.

## Consequences
New deaths cannot be saved untagged for any species. Dashboards that need review data need a review feature first; the list and export columns are already in place. Apply `add_death_logging.sql` on `dev-ai` first. Rollback: the columns are nullable, so leave them in place.
