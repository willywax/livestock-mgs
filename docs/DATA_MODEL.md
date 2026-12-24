# Data model

> 2026-12-22 (decision 0018): `animals.lifetime_calvings` and `last_calving_date` are derived compatibility caches refreshed only through `refresh_dam_summary`. There is no dam interval column: `reproductive_cycles.calving_interval_days` and `days_to_service` are repaired by the same helper. Reads of productivity derive intervals from CALVED dates; no schema migration. Identifier CSV dates are preserved as CALVED cycles with `source=IMPORT_LAST_CALVING` and unknown calf outcome. See [definitions and repair](FAMILY_PRODUCTIVITY.md).
Every column, constraint and an ER diagram: [context/data-model.md](context/data-model.md). Source: `backend/models/` package (enums.py, core.py, animals.py, health.py, reproduction.py, reconciliation.py, sales.py, mortality.py, death_reviews.py).

## Entities (40 tables in the models package, 2026-12-23)
Core: `users`, `locations`, `categories`, `opening_balances`, `daily_logs`, `diseases`, `events`, `stock_levels`. Register: `animals`, `animal_identifiers`, `animal_location_history`, `animal_photos`, `animal_notes`, `animal_dam_changes`, `category_transition_rules`, `category_transitions`, `event_animal_links`. Health: `health_intervals`, `farm_health_events`, `vaccine_types`. Reproduction: `bull_assignments`, `reproductive_cycles`, `reproductive_cycle_changes`, `reproductive_events`, `bcs_records`. Reconciliation: `reconciliation_sessions`, `reconciliation_entries`. Sales: `customers`, `sale_details`. Mortality: `death_causes`, `mortality_thresholds`, `herd_opening`, `mortality_targets`. Death reviews (decision 0020): `people`, `death_reviews`, `death_review_deaths`, `death_review_treatments`, `death_review_actions`, `death_review_files`, `death_review_changes`. Mortality alerts (decision 0021): `mortality_alerts`. `animals.is_temp_tag` (boolean, added 2026-11-08) marks a generated temporary tag.

### Added on the December 2026 branches (all additive)
| Branch | Table / column | Type | How it reaches an existing DB |
|---|---|---|---|
| `fix/tag-search` | 6 expression indexes on normalised `animals.tag_number` and `animal_identifiers.id_value` (prefix and reverse/suffix, `text_pattern_ops`) | index only | `backend/migrations/add_tag_search_indexes.sql` (run outside a transaction; not in startup) |
| `feat/birth-tags` | `animals.dam_id` (FK animals, indexed), `animals.birth_farm_id` (FK locations), `animals.birth_cycle_id` (FK reproductive_cycles, indexed) | nullable INTEGER | `backend/migrations/add_birth_tags.sql` only (not in startup DDL) |
| `feat/birth-tags` | `reproductive_cycles.offspring` (JSON list of offspring rows), `.birth_farm_id` (FK locations), `.birth_event_id` (FK events, unique `uq_cycle_birth_event`) | nullable | `add_birth_tags.sql` only |
| `feat/birth-tags` | `events.offspring` (JSON, structured birth offspring) | nullable | `add_birth_tags.sql` only |
| `feat/calving` | `reproductive_cycles.source` (`BACKFILL` or NULL) | nullable VARCHAR(20) | startup DDL and `add_cycle_source.sql` |
| `feat/cycle-outcome` | `reproductive_cycles.closed_result` (`OPEN` / `UNKNOWN` / NULL) | nullable VARCHAR(20) | startup DDL and `add_cycle_outcome.sql` |
| `feat/cycle-outcome` | new table `reproductive_cycle_changes` (cycle result audit: who, when, source, before/after JSON) | table | `create_all` and `add_cycle_outcome.sql` |
| `feat/family-tab` | new table `animal_dam_changes` (Set dam audit) | table | `create_all` and `add_animal_dam_changes.sql` |
| `feat/mortality` | new tables `herd_opening` (head on 1 Jan) and `mortality_targets` | table | `create_all` and `add_mortality_year.sql` |
| `feat/mortality` | `herd_opening.stale` | nullable BOOLEAN DEFAULT FALSE | startup DDL and `add_herd_opening_stale.sql` |
| `feat/mortality-analytics` | new table `mortality_alerts` (sudden-death clusters, decision 0021) | table | `create_all` and `add_mortality_alerts.sql` |
| `feat/death-review` | new tables `people`, `death_reviews`, `death_review_deaths`, `death_review_treatments`, `death_review_actions`, `death_review_files`, `death_review_changes` (decision 0020) | tables | `create_all` and `add_death_reviews.sql` |
Every column is listed in [context/data-model.md](context/data-model.md). No column was dropped, renamed, retyped or tightened.

Legacy: table `registry_sync_outbox` still exists in existing databases but has no model; never drop it in routine work.

> 2026-12-23 (decision 0019): six nullable death columns on `events` (`death_type`, `last_seen_healthy`, `sick_since`, `predator`, `slaughter_reason`, `logged_at`); see context/data-model.md. New deaths always link their animals (`event_animal_links` role `subject`), so `count` equals the linked animals; legacy rows may not.

> 2026-12-23 (decision 0020): seven new tables for death reviews and people, nothing existing changed. Each new death's linked animal gets one `death_reviews` row (via `death_review_deaths`, at most one review per death by partial unique indexes); status and choice columns are plain strings, not PostgreSQL enums. `death_review_changes.review_id` has no FK, so the audit outlives a deleted review. Reports read the cause through `services/death_reviews.cause_heads` (a submitted confirmed cause replaces the logged cause for the head it covers).

## Invariants
- Stock is per Location + Species + Category. `stock_levels` = opening balance + applied events; the recompute endpoint is the repair path.
- Event create/edit/delete adjust stock symmetrically in the same transaction as the event write.
- Transfer: subtract source, add destination, atomically. Category change: same location, atomic.
- Aggregate counts and the individual `animals` register are separate tables. Since `feat/birth-tags` a birth (from any entry path) creates one Animal row per live offspring and one reproductive cycle, in the same transaction as the event (`services/births.py`).
- `animals.registry_tag_id` is an inert legacy nullable column: echoed in responses, never written by code. Local Animal `birth_date`/`status` are Shamba's own data again.
- `animals.lifetime_calvings` (nullable INTEGER, added 2026-11-20) is a derived count of calving cycles (abortions excluded), backfilled once from `reproductive_cycles` and then recounted by `_sync_lifetime_calvings` after every cycle create, calving_outcome update or delete (best-effort: failures are logged as warnings and never raised, so the value can drift until the next save; births saved through `services/births.py` set it directly from the dam's calved cycles); exposed by `/api/reports/reproductive-status`. Run `backend/migrations/add_lifetime_calvings.sql` before release to add the column and initialize NULL counters; repeated runs preserve existing counters.
- `events.animal_tags` / `offspring_tags` / `mother_tag` are plain comma-separated text.
- Enums are native PostgreSQL enums. The database stores the uppercase member NAMES (e.g. `ADMIN`, `LIVE_CALF`); Python/API values are lowercase.
- Reproduction: one `reproductive_cycles` row per service/pregnancy/calving of a FEMALE animal (`cycle_number` per animal); `calving_interval_days`/`days_to_service` are derived from the previous calved cycle; bull assignments reference a MALE animal. `reproductive_cycles.source` (nullable VARCHAR(20), added 2026-12-20) is `BACKFILL` for cycles created by `backend/scripts/backfill_calvings.py`, NULL otherwise; apply `backend/migrations/add_cycle_source.sql` (startup DDL also adds it). Cycles with an `actual_calving_date` are the only source of calvings (decision 0013). Every cycle has one derived result (CALVED, ABORTED, OPEN, UNKNOWN, IN_PROGRESS; decision 0014): `reproductive_cycles.closed_result` (nullable VARCHAR(20), added 2026-12-21) holds an explicit OPEN/UNKNOWN close, and the new table `reproductive_cycle_changes` logs who changed a cycle result, when, and the before/after values; apply `backend/migrations/add_cycle_outcome.sql` (startup also creates both). Photos store only a GCS object path. `animal_dam_changes` (new table, 2026-12-21, decision 0015) logs each admin "Set dam" change (old/new dam id and tag, whether the age gap was checked, user, time); apply `backend/migrations/add_animal_dam_changes.sql` (startup also creates it).
- Mortality year (2026-12-21, decision 0016): new tables `herd_opening` (head per year, farm, species and category on 1 Jan; `source` = `opening_balance` or `reconstructed`; unique on year, farm, species, category; written only by the admin rebuild and the scheduled close-year job; `stale` (nullable BOOLEAN DEFAULT FALSE, added by `backend/migrations/add_herd_opening_stale.sql` and startup DDL) is set when data before that 1 Jan changes; decisions 0016-0017) and `mortality_targets` (year, species, optional category, target %; uniqueness checked in code because category may be NULL). Apply `backend/migrations/add_mortality_year.sql` (startup also creates both). No existing table changed.
- Category transitions: `category_transition_rules` (per species and source category: target category for females/males, trigger `age` + `trigger_age_months` or `event` + `trigger_event`; unique on species, source, trigger type) and `category_transitions` (audit log of each confirmed change). Both are new tables created by `create_all`; the trigger enum is a new native PG enum (stored as `AGE`/`EVENT`). No existing table changed.

## Migration rules (current policy)
- Only nullable `ADD COLUMN IF NOT EXISTS`, and new tables after review. Never drop/rename/retype/tighten.
- `create_all` does not alter existing tables, enum members, indexes or constraints. Alembic is installed but there is no migration directory.
- Existing startup DDL is in `backend/bootstrap.py` (`apply_additive_ddl`); it is not a general migration framework.
- Test every schema change on the Docker test DB (`docker-compose.test.yml`), use `/db-change`, keep old readers working, and record rollback.
- Performance indexes (2026-11-10): 16 btree indexes declared in `__table_args__` in `backend/models/` and created on existing databases by `backend/migrations/add_perf_indexes.sql` (manual, `CREATE INDEX CONCURRENTLY IF NOT EXISTS`, not in a transaction, run by the owner with `psql -f`). Index-only; no column/table changes. Names match between models and SQL. Gain unmeasured (Unverified). Rollback: `DROP INDEX CONCURRENTLY IF EXISTS <name>`. Skipped as redundant: `daily_logs(location_id[, log_date])` (uq_daily_log) and the `stock_levels` composite (uq_stock_level).

## Daily-log reproductive journal (2026-11-10)
`events` adds `pd_result` and `months_pregnant`; `eventtype` adds `PD_TEST` and
`SERVICE`. `event_animal_links` stores durable animal/event/role associations,
original tags, active flags, reproductive payloads/baselines, external source
keys and optional category-transition IDs. Event deletion retains inactive
journal rows with a null event ID so reproductive baselines remain available.
See [migration and replay details](DAILY_REPRODUCTIVE_SYNC.md).
