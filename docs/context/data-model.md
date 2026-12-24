# Data model

> 2026-12-22: Decision 0018 adds no schema. Dam count/date and cycle interval/service-day columns are caches owned by `refresh_dam_summary`; productivity GETs calculate live. `source=IMPORT_LAST_CALVING` preserves imported date observations without inventing calf outcomes. See [repair procedure](../FAMILY_PRODUCTIVITY.md).

> **Updated 2026-11-08:** the Herd Tag Registry integration was removed from the application (docs/decisions/0007). Content below was trimmed accordingly; line numbers are from the 2026-10-08 snapshot and have shifted. Treat anything still mentioning the Registry as historical.


Snapshot: 2026-10-08. This is declared source schema, not verified live schema. Every column is listed below.
Notation: `?` nullable; `!` NOT NULL; PK primary key; UQ unique; IX single-column index; FK names the target and delete behavior. Defaults are ORM-side unless marked server. SQLAlchemy Column without nullable is nullable unless PK; Mapped annotations infer nullability and SQL type when omitted.

## users / User
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `phone: String(20) ! [UQ; IX]`; `password_hash: String(255) !`.
- `name: String(100) !`; `role: SQLEnum(UserRole) ! [default=UserRole.VIEWER]`; `is_active: Boolean ? [default=True]`.
- `created_at: DateTime(timezone=True) ? [default=UTC now]`; `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`.
- ORM relationships: none declared.

## locations / Location
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `name: String(100) ! [UQ]`; `description: Text ?`.
- `is_active: Boolean ? [default=True]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`; `created_by: Integer ? [FK users.id]`.
- `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`; `updated_by: Integer ? [FK users.id]`.
- ORM relationships: none declared.

## categories / Category
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `name_sw: String(100) !`; `name_en: String(100) !`.
- `species: SQLEnum(SpeciesType) !`; `sort_order: Integer ? [default=0]`; `is_active: Boolean ? [default=True]`.
- Table constraints/indexes: `(UniqueConstraint('name_sw', 'species', name='uq_category_species'),)`.
- ORM relationships: none declared.

## opening_balances / OpeningBalance
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `location_id: Integer ! [FK locations.id]`; `species: SQLEnum(SpeciesType) !`.
- `category_id: Integer ! [FK categories.id]`; `count: Integer ! [default=0]`; `period_start: Date !`.
- `created_at: DateTime(timezone=True) ? [default=UTC now]`; `created_by: Integer ? [FK users.id]`; `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`.
- `updated_by: Integer ? [FK users.id]`.
- Table constraints/indexes: `(UniqueConstraint('location_id', 'species', 'category_id', 'period_start', name='uq_opening_balance'),)`.
- ORM relationships: `location=relationship('Location')`; `category=relationship('Category')`.

## daily_logs / DailyLog
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `location_id: Integer ! [FK locations.id]`; `log_date: Date !`.
- `has_events: Boolean ? [default=False]`; `notes: Text ?`; `is_locked: Boolean ? [default=False]`.
- `locked_by: Integer ? [FK users.id]`; `locked_at: DateTime(timezone=True) ?`; `created_at: DateTime(timezone=True) ? [default=UTC now]`.
- `created_by: Integer ? [FK users.id]`; `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`; `updated_by: Integer ? [FK users.id]`.
- Table constraints/indexes: `(UniqueConstraint('location_id', 'log_date', name='uq_daily_log'),)`.
- ORM relationships: `location=relationship('Location')`; `events=relationship('Event', back_populates='daily_log', cascade='all, delete-orphan')`.

## diseases / Disease
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `name: String(255) ! [UQ]`; `description: Text ?`.
- `species: SQLEnum(SpeciesType) ?`; `is_active: Boolean ? [default=True]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`.
- ORM relationships: none declared.

## events / Event
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `daily_log_id: Integer ! [FK daily_logs.id]`; `event_type: SQLEnum(EventType) !`.
- `species: SQLEnum(SpeciesType) !`; `category_id: Integer ? [FK categories.id]`; `count: Integer ! [default=0]`.
- `from_location_id: Integer ? [FK locations.id]`; `to_location_id: Integer ? [FK locations.id]`; `from_category_id: Integer ? [FK categories.id]`.
- `to_category_id: Integer ? [FK categories.id]`; `notes: Text ?`; `is_stock_event: Boolean ? [default=True]`.
- `animal_tags: Text ?`; `cause_of_death: String(255) ?`; `disease_id: Integer ? [FK diseases.id]`.
- `days_sick: Integer ?`; `attending_vet: String(255) ?`; `abortion_stage: SQLEnum(AbortionStage) ?`.
- Death logging (2026-12-23, decision 0019, `migrations/add_death_logging.sql`, all nullable): `death_type: String(20) ?` (SUDDEN, ILLNESS, PREDATOR, ACCIDENT, BIRTH_RELATED, SLAUGHTER; null = legacy); `last_seen_healthy: Date ?`; `sick_since: Date ?`; `predator: Text ?`; `slaughter_reason: Text ?`; `logged_at: DateTime(tz) ?` (default `now()`, server-set on create, kept on edit; backfilled from `created_at`).
- `mother_tag: String(100) ?`; `offspring_tags: Text ?`; `buyer_name: String(255) ?`.
- `offspring: JSON ?` (added on `feat/birth-tags` by migrations/add_birth_tags.sql only, not startup DDL): structured birth offspring, a copy of the cycle's `offspring` list written by `services/births.py` `save_daily_birth`; `offspring_tags` and `count` are then derived from it (live offspring only).
- `buyer_phone: String(50) ?`; `buyer_address: Text ?`; `sale_price: Integer ?`.
- `gift_party_name: String(255) ?`; `gift_party_phone: String(50) ?`; `gift_reason: Text ?`.
- `created_at: DateTime(timezone=True) ? [default=UTC now]`; `created_by: Integer ? [FK users.id]`.
- ORM relationships: `daily_log=relationship('DailyLog', back_populates='events')`; `category=relationship('Category', foreign_keys=[category_id])`; `from_category=relationship('Category', foreign_keys=[from_category_id])`; `to_category=relationship('Category', foreign_keys=[to_category_id])`; `from_location=relationship('Location', foreign_keys=[from_location_id])`; `to_location=relationship('Location', foreign_keys=[to_location_id])`; `disease=relationship('Disease', foreign_keys=[disease_id])`.

## stock_levels / StockLevel
Source: `backend/models/core.py`.

- `id: Integer ! [PK; IX]`; `location_id: Integer ! [FK locations.id]`; `species: SQLEnum(SpeciesType) !`.
- `category_id: Integer ! [FK categories.id]`; `current_count: Integer ! [default=0]`; `last_updated: DateTime(timezone=True) ? [default=UTC now]`.
- Table constraints/indexes: `(UniqueConstraint('location_id', 'species', 'category_id', name='uq_stock_level'),)`.
- ORM relationships: `location=relationship('Location')`; `category=relationship('Category')`.

## animals / Animal
Source: `backend/models/animals.py`. Tag search indexes (`fix/tag-search`, migrations/add_tag_search_indexes.sql, `CREATE INDEX CONCURRENTLY`, not in startup): `ix_animals_normalized_tag_pattern`, `ix_animals_normalized_tag_reverse` on the normalised `tag_number`; `ix_identifiers_lower_pattern`, `ix_identifiers_reverse_pattern`, `ix_identifiers_normalized_pattern`, `ix_identifiers_normalized_reverse` on `animal_identifiers.id_value` (the normalised two are partial, `WHERE is_active`). The normalisation mirrors `services/tag_search.py` `normalized_tag_sql`.

- `id: Integer ! [PK; IX]`; `tag_number: String(100) ! [IX]`; `name: String(100) ?`.
- `species: SQLEnum(SpeciesType) !`; `category_id: Integer ! [FK categories.id]`; `location_id: Integer ! [FK locations.id]`.
- `sex: SQLEnum(AnimalSex) !`; `birth_date: Date ?`; `mother_tag: String(100) ?`.
- `dam_id: Integer ? [FK animals.id; IX]`, `birth_farm_id: Integer ? [FK locations.id]`, `birth_cycle_id: Integer ? [FK reproductive_cycles.id; IX]` (added on `feat/birth-tags` by migrations/add_birth_tags.sql only, not startup DDL). Written by `services/births.py` for every newborn, by scripts/backfill_calvings.py (dam and birth cycle), and by `POST /api/animals/{id}/dam` (`dam_id`). The Family tab resolves a dam as `dam_id`, else `mother_tag`.
- `father_tag: String(100) ?`; `acquisition_type: SQLEnum(AnimalAcquisitionType) !`; `acquisition_date: Date !`.
- `status: SQLEnum(AnimalStatus) ! [default=AnimalStatus.ACTIVE]`; `status_changed_at: DateTime(timezone=True) ?`; `notes: Text ?`.
- `registry_tag_id: String(100) ? [IX]`; `is_temp_tag: Boolean ! [default=False; server_default 'false']` (added 2026-11-08 via startup `ADD COLUMN IF NOT EXISTS is_temp_tag BOOLEAN DEFAULT FALSE`, nullable in existing PostgreSQL databases; the model says NOT NULL for fresh/SQLite databases; true while the tag is a generated `TEMP-<LOC>-<YYYYMMDD>-NNN` placeholder).
- `lifetime_calvings: Integer ?` (added 2026-11-20 via startup `ADD COLUMN IF NOT EXISTS lifetime_calvings INTEGER`; derived count of `reproductive_cycles` rows with `calving_outcome` in LIVE_CALF/STILLBIRTH/ASSISTED_LIVE/ASSISTED_DEAD (abortions excluded); NULL = not backfilled; initialized by migrations/add_lifetime_calvings.sql for NULL counters, not by startup code; afterwards `_sync_lifetime_calvings` (server.py, next to the reproductive-cycle routes) recounts it after cycle create / `calving_outcome` update / delete, best-effort in a savepoint with warnings only; since `feat/birth-tags` every birth path (daily log, reproductive events, cycles, register, CSV) writes a cycle through `services/births.py`, which sets it to the dam's number of non-abortion calved cycles; exposed by /api/reports/reproductive-status).
- `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`.
- `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`.
- Table constraints/indexes: `(UniqueConstraint('tag_number', 'species', 'location_id', name='uq_animal_tag'),)`.
- ORM relationships: `category=relationship('Category')`; `location=relationship('Location')`; `creator=relationship('User', foreign_keys=[created_by])`.

## health_intervals / HealthInterval
Source: `backend/models/health.py`.

- `id: Integer ! [PK; IX]`; `location_id: Integer ! [FK locations.id]`; `species: SQLEnum(SpeciesType) !`.
- `event_type: SQLEnum(HealthEventType) !`; `interval_days: Integer !`; `notes: Text ?`.
- `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`; `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`.
- Table constraints/indexes: `(UniqueConstraint('location_id', 'species', 'event_type', name='uq_health_interval'),)`.
- ORM relationships: `location=relationship('Location')`; `creator=relationship('User', foreign_keys=[created_by])`.

## farm_health_events / FarmHealthEvent
Source: `backend/models/health.py`.

- `id: Integer ! [PK; IX]`; `location_id: Integer ! [FK locations.id]`; `event_type: SQLEnum(HealthEventType) !`.
- `event_date: Date !`; `species: SQLEnum(SpeciesType) ?`; `category_scope: SQLEnum(CategoryScope) ?`.
- `category_ids: JSON ?`; `product_name: String(255) ?`; `dosage: String(100) ?`.
- `cost_per_head: Float ?`; `total_cost: Float ?`; `head_count: Integer ?`.
- `next_due_date: Date ?`; `notes: Text ?`; `created_by: Integer ? [FK users.id]`.
- `created_at: DateTime(timezone=True) ? [default=UTC now]`; `updated_at: DateTime(timezone=True) ? [default=UTC now; onupdate=UTC now]`; `vaccine_type_id: Integer ? [FK vaccine_types.id]`.
- ORM relationships: `location=relationship('Location')`; `creator=relationship('User', foreign_keys=[created_by])`; `vaccine_type=relationship('VaccineType')`.

## vaccine_types / VaccineType
Source: `backend/models/health.py`.

- `id: Integer ! [PK; IX]`; `name: String(255) ! [UQ]`; `description: Text ?`.
- `species_applicability: JSON ?`; `default_interval_days: Integer ?`; `is_active: Boolean ? [default=True]`.
- `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`; `updated_at: DateTime(timezone=True) ?`.
- ORM relationships: `creator=relationship('User', foreign_keys=[created_by])`.

## registry_sync_outbox (legacy, not in models.py)
Table remains in existing databases as inert data (columns were: id UUID PK, source_event_id, tag_id, action, intended_status, previous_status, payload JSONB, state, attempts, last_error, created_at, sent_at). The ORM model and its enums were removed 2026-11-08. Never drop it in routine work; fresh databases will not create it.

## Enum values

- `UserRole`: ADMIN=admin, DATA_ENTRY=data_entry, VIEWER=viewer (`backend/models/` package).
- `EventType`: BIRTH=birth, DEATH=death, SOLD=sold, MISSING=missing, GIFT_IN=gift_in, GIFT_OUT=gift_out, BOUGHT=bought, TRANSFER=transfer, CATEGORY_CHANGE=category_change, ABORTION=abortion, WEANING=weaning (`backend/models/` package).
- `SpeciesType`: CATTLE=cattle, SHEEP=sheep, GOAT=goat (`backend/models/` package).
- `AbortionStage`: EARLY=early, MID=mid, LATE=late (`backend/models/` package).
- `AnimalSex`: MALE=male, FEMALE=female (`backend/models/` package).
- `AnimalAcquisitionType`: BORN=born, BOUGHT=bought, GIFT_IN=gift_in (`backend/models/` package).
- `AnimalStatus`: ACTIVE=active, SOLD=sold, DEAD=dead, TRANSFERRED=transferred, MISSING=missing (`backend/models/` package).
- `HealthEventType`: DIPPING=dipping, VACCINATION=vaccination, DEWORMING=deworming, LOG=log (`backend/models/` package).
- `CategoryScope`: ALL=all, SPECIFIC=specific (`backend/models/` package).

## Foreign-key ER diagram

```mermaid
erDiagram
  users {
    int id PK
  }
  locations {
    int id PK
  }
  categories {
    int id PK
  }
  opening_balances {
    int id PK
  }
  daily_logs {
    int id PK
  }
  diseases {
    int id PK
  }
  events {
    int id PK
  }
  stock_levels {
    int id PK
  }
  animals {
    int id PK
  }
  health_intervals {
    int id PK
  }
  farm_health_events {
    int id PK
  }
  vaccine_types {
    int id PK
  }
  users |o--o{ locations : "created_by"
  users |o--o{ locations : "updated_by"
  locations ||--o{ opening_balances : "location_id"
  categories ||--o{ opening_balances : "category_id"
  users |o--o{ opening_balances : "created_by"
  users |o--o{ opening_balances : "updated_by"
  locations ||--o{ daily_logs : "location_id"
  users |o--o{ daily_logs : "locked_by"
  users |o--o{ daily_logs : "created_by"
  users |o--o{ daily_logs : "updated_by"
  daily_logs ||--o{ events : "daily_log_id"
  categories |o--o{ events : "category_id"
  locations |o--o{ events : "from_location_id"
  locations |o--o{ events : "to_location_id"
  categories |o--o{ events : "from_category_id"
  categories |o--o{ events : "to_category_id"
  diseases |o--o{ events : "disease_id"
  users |o--o{ events : "created_by"
  locations ||--o{ stock_levels : "location_id"
  categories ||--o{ stock_levels : "category_id"
  categories ||--o{ animals : "category_id"
  locations ||--o{ animals : "location_id"
  users |o--o{ animals : "created_by"
  locations ||--o{ health_intervals : "location_id"
  users |o--o{ health_intervals : "created_by"
  locations ||--o{ farm_health_events : "location_id"
  users |o--o{ farm_health_events : "created_by"
  vaccine_types |o--o{ farm_health_events : "vaccine_type_id"
  users |o--o{ vaccine_types : "created_by"
```

Diagram shows physical foreign keys only. Free-text category/location/status/tag references and JSON arrays do not imply relational constraints.

## Reproduction and animal profile tables (added 2026-11-08)
Source: `backend/models/health.py`.
New enums: `ServiceType {natural, ai}`, `PDResult {pregnant, open, repeat}`, `ReproductiveCycleStatus {open, served, pregnant, calved, aborted}`, `CalvingOutcome {live_calf, stillbirth, abortion, assisted_live, assisted_dead}`, `NoteType {observation, weight, measurement, incident, health, other}`. Reused: `AnimalSex`, `AbortionStage`.

## bull_assignments / BullAssignment
- `id: Integer ! [PK; IX]`; `bull_animal_id: Integer ! [FK animals.id]`; `location_id: Integer ! [FK locations.id]`.
- `assigned_date: Date !`; `removed_date: Date ?` (null = still assigned); `notes: Text ?`.
- `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`.
- Constraint: `uq_bull_assignment (bull_animal_id, location_id, assigned_date)`. Relationships: `bull` (Animal), `location`.

## reproductive_cycles / ReproductiveCycle
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `cycle_number: Integer !` (1 = first recorded, MAX+1 per animal; not renumbered on delete).
- `bull_assignment_id: Integer ? [FK bull_assignments.id]`; `service_date: Date ?`; `service_type: SQLEnum(ServiceType) ? [default NATURAL]`.
- `pd_check_date: Date ?`; `pd_result: SQLEnum(PDResult) ?`; `pd_months_pregnant: Integer ?`.
- `expected_calving_date: Date ?` (service_date + 283 days unless supplied); `actual_calving_date: Date ?`; `calving_outcome: SQLEnum(CalvingOutcome) ?`.
- `calf_sex: SQLEnum(AnimalSex) ?`; `calf_animal_id: Integer ? [FK animals.id]`; `abortion_stage: SQLEnum(AbortionStage) ?`.
- `bcs_at_service`, `bcs_at_calving: Numeric(3,1) ?` (API validates 1.0-5.0).
- `calving_interval_days`, `days_to_service: Integer ?` (computed on save from the previous cycle that has an `actual_calving_date`).
- `offspring: JSON ?` (list of `{outcome LIVE|STILLBIRTH, sex, temp, tag, animal_id, category_id?}`), `birth_farm_id: Integer ? [FK locations.id]`, `birth_event_id: Integer ? [FK events.id; unique uq_cycle_birth_event]` (all added on `feat/birth-tags` by migrations/add_birth_tags.sql only, not startup DDL). Written by `services/births.py`; `birth_event_id` links a cycle to the daily-log BIRTH event that created it.
- `source: String(20) ?` (added 2026-12-20 via startup `ADD COLUMN IF NOT EXISTS` and migrations/add_cycle_source.sql): `BACKFILL` when created by scripts/backfill_calvings.py; NULL for API/UI rows. Read by `/api/reports/calving`. The backfill also writes `animals.dam_id`, `animals.birth_date` (only when NULL), `animals.birth_cycle_id`, `calf_animal_id` (only when NULL) and the dam totals (decision 0013).
- `closed_result: String(20) ?` (added 2026-12-21 via startup `ADD COLUMN IF NOT EXISTS` and migrations/add_cycle_outcome.sql): `OPEN` (not pregnant / PD error) or `UNKNOWN` (lost track) when a cycle is closed on the "Close old cycles" screen; status is then set to OPEN. NULL otherwise. The derived result (`services/cycle_outcome.py` `cycle_result`) is ABORTED, CALVED, `closed_result`, OPEN for PD open, else IN_PROGRESS (decision 0014).
- `status: SQLEnum(ReproductiveCycleStatus) ! [default OPEN]`; `notes: Text ?`; `created_by: Integer ? [FK users.id]`; `created_at`, `updated_at: DateTime(timezone=True)`.
- Constraint: `uq_repro_cycle (animal_id, cycle_number)`. Relationships: `animal`, `bull_assignment`, `calf`.

## reproductive_cycle_changes / ReproductiveCycleChange (new table 2026-12-21, created by `create_all`; also migrations/add_cycle_outcome.sql)
- `id: Integer ! [PK; IX]`; `cycle_id: Integer ! [IX]` (no FK, so the history outlives a cycle removed by a reverted abortion); `animal_id: Integer ? [IX]`.
- `changed_by: Integer ? [FK users.id]` (always set by the code since commit 025247a, 2026-12-21; jobs use the inactive `system` user); `changed_at: DateTime(timezone=True) !`.
- `source: String(30) !`: `bulk`, `csv`, `daily_log`, `reproductive_event`, `revert`, `BACKFILL` (scripts/backfill_abortions.py); `source_ref: String(50) ?` (`event:<id>` for a daily-log abortion, `repro_event:<id>`).
- `before`, `after: JSON ?` (status, closed_result, actual_calving_date, calving_outcome, abortion_stage, calf_animal_id, calf_sex, birth_farm_id, offspring, notes; enum names). `before` NULL = the change created the cycle; `after` NULL = it removed it. `note: Text ?`.

## animal_dam_changes / AnimalDamChange (new table 2026-12-21, created by `create_all`; also migrations/add_animal_dam_changes.sql; decision 0015)
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `old_dam_id`, `new_dam_id: Integer ?` (no FK).
- `old_mother_tag`, `new_mother_tag: String(100) ?`; `age_checked: Boolean !` (False = a birth date was unknown, so the gestation-gap check did not run); `note: Text ?`.
- `changed_by: Integer ! [FK users.id]`; `changed_at: DateTime(timezone=True) !`. Written only by `POST /api/animals/{id}/dam` (admin). Append-only.

## herd_opening / HerdOpening (new table 2026-12-21, created by `create_all`; also migrations/add_mortality_year.sql; decision 0016)
- `id: Integer ! [PK]`; `year: Integer ! [IX ix_herd_opening_year]`; `location_id: Integer ! [FK locations.id]`; `species: Enum(SpeciesType) !`; `category_id: Integer ! [FK categories.id]`.
- `head: Integer !` (head on 1 Jan); `source: String(20) !` (`opening_balance` = 1 Jan opening balances, `reconstructed` = event snapshot at 31 Dec + register category transitions).
- `computed_at: DateTime(timezone=True) ? [server default now()]`; `computed_by: Integer ? [FK users.id]` (NULL for the scheduled job).
- `stale: Boolean ? [default False]` (added 2026-12-21 by `ADD COLUMN IF NOT EXISTS`, migrations/add_herd_opening_stale.sql, decision 0017): set by the `before_flush` listener in `services/herd_opening.py` when an Event, DailyLog, OpeningBalance or CategoryTransition dated before 1 Jan of `year` (an opening dated that 1 Jan too) is added, changed or deleted. NULL = False.
- Unique `uq_herd_opening` (year, location_id, species, category_id). Written by `services/herd_opening.py` only: `close_year` (insert-or-skip, scheduled job) and `rebuild_herd_opening` (delete + insert, admin; clears `stale`). Reports never write it. Recomputable, so safe to drop.

## mortality_targets / MortalityTarget (new table 2026-12-21, created by `create_all`; also migrations/add_mortality_year.sql; decision 0016)
- `id: Integer ! [PK]`; `year: Integer ! [IX]`; `species: Enum(SpeciesType) !`; `category_id: Integer ? [FK categories.id]` (NULL = whole species); `target_pct: Numeric(5,2) !` (0-100).
- `updated_by: Integer ? [FK users.id]`; `updated_at: DateTime(timezone=True) ? [server default now(), onupdate now()]`.
- No DB unique constraint: PostgreSQL treats NULL category as distinct, so `routers/mortality.py` `_check_target` refuses duplicates (409) and a category of another species (400).

## Death reviews (new tables 2026-12-23, created by `create_all`; also migrations/add_death_reviews.sql; decision 0020)
Status and choice columns are `String`, checked in `services/death_reviews.py` (not PostgreSQL enums).
- **people / Person**: `id: Integer ! [PK]`; `name: String(255) !`; `role: String(10) !` (STAFF / VET / OTHER); `farm_id: Integer ? [FK locations.id]`; `phone: String(50) ?`; `active: Boolean ! [default True]` (deactivate, never delete); `created_at`, `updated_at: DateTime(tz) ?`.
- **death_reviews / DeathReview**: `id: Integer ! [PK]`; `status: String(10) !` (PENDING / DRAFT / SUBMITTED); `due_at: DateTime(tz) !` (auto: `events.logged_at + 3 days`; manual: now + 3 days; group: earliest merged due); `submitted_at: DateTime(tz) ?`; `submitted_by: Integer ? [FK users.id]`; `confirmed_cause_id: Integer ? [FK death_causes.id]`; `confirmed_cause: Text ?` (detail); `cause_source: String(12) ?` (OBSERVED / VET / POST_MORTEM / LAB); `confidence: String(10) ?` (CONFIRMED / SUSPECTED / UNKNOWN); `cause_group: String(12) ?` (DISEASE / NUTRITION / PREDATOR / BIRTH / ACCIDENT / MANAGEMENT / UNKNOWN); `first_sick_date: Date ?`; `signs: JSONB ?` (list of checklist keys; JSON on SQLite); `signs_notes: Text ?`; `bcs_before: Numeric(3,1) ?` (1-5); `weight_before: Numeric(7,2) ?` (kg); `vet_called: Boolean ?`; `treated_by_person_id: Integer ? [FK people.id]`; `circumstances: Text ?`; `others_sick: Boolean ?`; `preventable: String(6) ?` (YES / LIKELY / NO); `prevention_notes: Text ?`; `locked: Boolean ! [default False]`; `created_by: Integer ? [FK users.id]`; `created_at`, `updated_at`. Index `ix_death_reviews_status_due` (status, due_at). Overdue is computed, not stored.
- **death_review_deaths / DeathReviewDeath**: `id`; `review_id: Integer ! [FK death_reviews.id ON DELETE CASCADE, IX]`; `event_id: Integer ? [FK events.id, IX]`; `animal_id: Integer ? [FK animals.id, IX]` (NULL with an event = that event's untagged remainder); `cycle_id: Integer ? [IX, no FK]` (a stillbirth or abortion cycle; the cycle can be reverted); `created_at`. Partial unique indexes: `uq_death_review_deaths_animal` (event_id, animal_id) WHERE animal_id IS NOT NULL; `uq_death_review_deaths_untagged` (event_id) WHERE animal_id IS NULL AND event_id IS NOT NULL; `uq_death_review_deaths_cycle` (cycle_id) WHERE cycle_id IS NOT NULL.
- **death_review_treatments / DeathReviewTreatment**: `id`; `review_id ! [FK CASCADE, IX]`; `drug: String(255) !`; `dose: String(100) ?`; `route: String(50) ?`; `treatment_date: Date ?`; `person_id: Integer ? [FK people.id]`; `source: String(12) !` (HEALTH_LOG / MANUAL); `source_ref: String(50) ?` (e.g. `farm_health_event:7`). Replaced as a whole list on each form save.
- **death_review_actions / DeathReviewAction**: `id`; `review_id ! [FK CASCADE, IX]`; `action: Text !`; `owner_person_id: Integer ? [FK people.id]`; `due_date: Date ?`; `status: String(8) !` (OPEN / DONE / DROPPED); `closed_at: DateTime(tz) ?` (set on DONE/DROPPED, cleared on reopen); `created_at`.
- **death_review_files / DeathReviewFile**: `id`; `review_id ! [FK CASCADE, IX]`; `kind: String(12) !` (PHOTO / VET_REPORT / LAB); `gcs_path: String(500) !` (object path only, never a URL; `death-reviews/{review_id}/{uuid}.{ext}`); `content_type: String(100) ?`; `caption: String(255) ?`; `uploaded_by: Integer ? [FK users.id]`; `uploaded_at`.
- **death_review_changes / DeathReviewChange**: `id`; `review_id: Integer ! [IX, no FK]` (outlives a deleted review); `changed_by: Integer ? [FK users.id]`; `changed_at: DateTime(tz) !`; `action: String(20) !` (CREATED / SUBMITTED / EDITED / ACTION / FILE / DELETED); `reason: Text ?` (required for EDITED on a locked review and for DELETED of a draft/submitted one); `before`, `after: JSON ?` (changed fields only for EDITED).
- Writers: `services/death_reviews.py` only (plus `routers/death_reviews.py` for files and `routers/people.py`). Deletes of a review use plain SQL child deletes (no reliance on FK cascades). No backfill: older deaths have no review rows.

## Mortality alerts (new table 2026-12-24, created by `create_all`; also migrations/add_mortality_alerts.sql; decision 0021)
- **mortality_alerts / MortalityAlert**: `id: Integer ! [PK]`; `kind: String(20) !` (SUDDEN_CLUSTER); `location_id: Integer ! [FK locations.id]`; `species: String(10) !` (SpeciesType value, plain string); `status: String(14) !` (OPEN / ACKNOWLEDGED); `window_start: Date !`, `window_end: Date !` (death dates of the first and last death); `event_ids: JSON !` (DEATH event ids, no FK: a deleted event leaves its id); `head: Integer !`; `created_at`, `updated_at` (server default now); `acknowledged_at: DateTime(tz) ?`; `acknowledged_by: Integer ? [FK users.id]`; `note: Text ?` (required by the acknowledge route). Index `ix_mortality_alerts_farm_species_status` (location_id, species, status).
- Writers: `services/mortality_alerts.py` only (every DEATH write path via `check_sudden_clusters`, the nightly scan, acknowledge).

## bcs_records / BCSRecord
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `score_date: Date !`; `bcs: Numeric(3,1) !`; `scored_by: String(255) ?`; `notes: Text ?`.
- `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True)`.

## animal_photos / AnimalPhoto
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `gcs_path: String(500) !` (object path `animals/{animal_id}/{uuid}.{ext}`, never a URL).
- `caption: String(255) ?`; `taken_date: Date ?`; `is_primary: Boolean ! [default False]`; `uploaded_by: Integer ? [FK users.id]`; `uploaded_at: DateTime(timezone=True)`.

## animal_notes / AnimalNote
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `note_date: Date !`; `note_type: SQLEnum(NoteType) ! [default OBSERVATION]`; `content: Text !`.
- `created_by: Integer ? [FK users.id]`; `created_at`, `updated_at: DateTime(timezone=True)`.

Rollback for this change (manual, only if needed and after checking the tables are empty): `DROP TABLE reproductive_cycles, bull_assignments, bcs_records, animal_photos, animal_notes;` then `DROP TYPE servicetype, pdresult, calvingoutcome, reproductivecyclestatus, notetype;`. Do NOT drop `abortionstage` or `animalsex`: existing tables use them.

## animal_location_history / AnimalLocationHistory (added 2026-11-08)
Append-only log of animal moves; written by the event-to-register sync on TRANSFER events (decision 0009). Created by `create_all` (new table, no DDL line).
- `id: Integer ! [PK; IX]`; `animal_id: Integer ! [FK animals.id; IX]`; `from_location_id: Integer ? [FK locations.id]` (null = first recorded location).
- `to_location_id: Integer ! [FK locations.id]`; `moved_date: Date !`; `event_id: Integer ? [FK events.id; IX]` (null for manual moves, or when the source event was deleted).
- `notes: Text ?`; `created_by: Integer ? [FK users.id]`; `created_at: DateTime(timezone=True) ? [default=UTC now]`.
- ORM relationships: `animal`, `from_location`, `to_location`.
- Rollback (manual, only if the table is empty or its data is not needed): `DROP TABLE animal_location_history;`

## Schema safety and future non-additive changes

- High: startup uses create_all plus a small set of nullable ALTER additions; it does not evolve existing enum types, nullability or constraints (`backend/server.py:98`, `backend/database.py:55`). Alembic is installed but no migration directory/config is present.
- Required policy: nullable `ADD COLUMN IF NOT EXISTS` only for future column additions. Never rely on create_all to change an existing table. New tables/indexes need an explicit reviewed plan; this analysis executes no DDL.
- Non-additive candidates: `animals.birth_date/status/tag_number/sex/species/category_id/location_id` if identity ownership changes; do not drop/rename/retype these in place (`backend/models/` package). Introduce nullable references/projections and transition reads first.
- `animals` uniqueness includes mutable location, and `registry_tag_id` is indexed but not unique (inert legacy column) (`backend/models/` package, `backend/models/` package); global identity enforcement requires reconciliation before any uniqueness change.
- SQLEnum-backed user roles, species, event types, abortion stages, animal sex/acquisition/status, health event/scope require explicit PostgreSQL enum work if members change. Python enum edits alone are insufficient (`backend/models/` package).
- `events.animal_tags/offspring_tags` CSV text, `farm_health_events.category_ids` JSON, Float costs, and integer sale_price require a parallel representation/backfill if normalized or made precise; no destructive conversion (`backend/models/` package, `backend/models/` package, `backend/models/` package).
- Added 2026-11-10 (script `backend/migrations/add_perf_indexes.sql`, models `__table_args__`): animals `ix_animals_{location_id,category_id,reproductive_status,birth_date}`, `ix_animals_species_category_status (species, category_id, status)`, `ix_animals_location_status (location_id, status)`; `ix_daily_logs_log_date`; `ix_events_daily_log_id`, `ix_events_event_type`; `ix_repro_events_{event_type,event_date}`, `ix_repro_events_animal_date (animal_id, event_date)`; `ix_animal_identifiers_id_value`, `ix_animal_identifiers_type_value (id_type, id_value)`; `ix_category_transitions_date`; `ix_recon_entries_match_status`. Existing DBs get them only when the owner runs the SQL.
- Remaining index candidates: `farm_health_events(location_id,event_type,species,event_date)` / next_due_date. Existing PK/UQ indexes are listed above; validate with query plans later (`backend/server.py:2014`, `backend/server.py:3658`).

## Category transitions (added 2026-11-10)
- `category_transition_rules`: id, species, from_category_id, to_category_id_f, to_category_id_m (nullable FKs to categories), trigger_type (`TransitionTriggerType`: AGE|EVENT), trigger_age_months, trigger_event (e.g. `first_calving`), is_active, notes. Unique `(species, from_category_id, trigger_type)`. Seeded at startup (15 rows, only missing ones inserted; edited rules are never overwritten): youngest -> Achishwa Dume/Jike at 7 months, Achishwa Dume -> Dume Wadogo and Achishwa Jike -> Mitamba at 18 months, Mitamba -> Koo on `first_calving`. Cattle youngest = Ndama Dume/Jike; sheep and goats = Vichinda Dume/Jike.
- `category_transitions`: id, animal_id (indexed), rule_id (nullable), from_category_id, to_category_id, transition_date, trigger (`age_7m`, `first_calving`, `manual`), notes, confirmed_by, created_at.
- Additive only: two new tables and one new PG enum type; no existing table touched.

### Daily-log reproductive sync (2026-11-10)
Events now include nullable `pd_result` and `months_pregnant`, with enum additions
`PD_TEST` and `SERVICE`. New `event_animal_links` supports multiple animals and
roles per event, durable links after retagging, and reproductive replay after
edits/deletion. See [operations and limitations](../DAILY_REPRODUCTIVE_SYNC.md).
