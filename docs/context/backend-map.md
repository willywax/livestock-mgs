# Backend module map

> 2026-12-22: `services/dam_productivity.py` owns live `dam_productivity`, batch input loading, exit valuation and transactional `refresh_dam_summary` (plus related/event wrappers). `scripts/recompute_dam_summaries.py --dry-run` repairs caches idempotently. Existing calving/family/report modules delegate to it. See [mutation-path audit](../FAMILY_PRODUCTIVITY.md).

Read this first for any backend task. Since decision 0012 (2026-11-21) the former 7,437-line `backend/server.py` and 708-line `backend/models.py` are split by domain. Behaviour, URLs, OpenAPI and DDL are unchanged (verified: identical OpenAPI JSON, identical PostgreSQL `CREATE TABLE`/`CREATE INDEX` output, same 246 SQLite tests).

## Layout
```
backend/
  server.py        app wiring only: env, CORS, startup/shutdown, router registration (~70 lines)
  bootstrap.py     startup: create_all + additive DDL (ADD COLUMN/VALUE/INDEX IF NOT EXISTS) + seed data
  routers/         HTTP endpoints, one module per domain; each exposes `router = APIRouter()`
    __init__.py    ROUTERS list = registration ORDER (matters, see below)
  services/        helpers shared by several routers (no endpoints)
  models/          ORM tables + enums by domain; `from models import X` still works
  schemas/         Pydantic contracts by domain; `from schemas import X` still works (re-exported in __init__.py)
  reports_router.py  read-only reproduction reports, prefix /api/reports (included after ROUTERS)
  auth.py, database.py, seed_data.py   unchanged
```

## routers/ (all under `/api`)
| Module | Lines | Routes | Owns |
|---|---|---|---|
| `routers/animal_identifiers.py` | 216 | 5 | Animal identifiers (EID, brand, ...) and the identifier import. `/admin/import/animal-identifiers`, `/animals/{id}/identifiers` |
| `routers/animal_notes.py` | 82 | 4 | Animal notes |
| `routers/animal_photos.py` | 232 | 4 | Photos in Google Cloud Storage (`_gcs_*` helpers, `MAX_PHOTO_BYTES` live here) |
| `routers/animal_family.py` | 40 | 2 | Family tab and admin Set dam (`services/family.py`). `/animals/{id}/family`, `/animals/{id}/dam` |
| `routers/animal_timeline.py` | 117 | 2 | Animal activity timelines |
| `routers/animals.py` | 678 | 12 | Animal register: list/create/update, bulk import, lookup, repeat breeders, transfer, replace-tag, location history, `/templates/animals` |
| `routers/auth.py` | 108 | 6 | Login, `/auth/me`, user CRUD |
| `routers/bcs_records.py` | 98 | 4 | Body-condition scores |
| `routers/bull_assignments.py` | 123 | 4 | Bull assignments |
| `routers/daily_logs.py` | 818 | 8 | Daily logs, add/edit/delete events, lock. Calls `services/stock` + `services/animal_sync` in one transaction |
| `routers/dashboard.py` | 274 | 1 | `/dashboard` |
| `routers/farm_health.py` | 484 | 12 | Farm-health events, intervals, upcoming, last events |
| `routers/imports.py` | 259 | 4 | CSV templates and imports (locations, opening balances) |
| `routers/locations.py` | 74 | 4 | Locations |
| `routers/deaths.py` | 70 | 3 | `/deaths`, `/deaths/export`, `/deaths/{event_id}` (read-only, any role; decision 0019) |
| `routers/death_reviews.py` | ~190 | 12 | `/death-reviews/summary` (before `/{review_id}`), list, create (manual/group/cycle), detail, treatment-prefill, save, submit, delete, actions, files (read any role, write admin; decision 0020) |
| `routers/people.py` | ~70 | 3 | `/people` list (any role), create/update (admin; deactivate, no delete) |
| `routers/mortality_alerts.py` | ~55 | 3 | `/mortality-alerts` list, acknowledge (admin), `/internal/mortality-alerts/scan` (OIDC; decision 0021) |
| `routers/mortality.py` | 380 | 15 | Death causes, mortality thresholds, `/reports/mortality` (+ calendar-year analytics), `/reports/mortality/analytics` (decision 0021), mortality targets, `/herd-opening`, admin rebuild, `/internal/herd-opening/close-year` (OIDC) |
| `routers/opening_balances.py` | 128 | 3 | Opening balances |
| `routers/pd_import.py` | 99 | 1 | `/admin/import/pd-tests` |
| `routers/reconciliation.py` | 162 | 4 | Physical tag reconciliation sessions |
| `routers/reference_data.py` | 114 | 5 | Categories, diseases |
| `routers/reports.py` | 729 | 4 | `/reports/daily`, `/range`, `/analytics` (about 500 lines), `/detailed` |
| `routers/reproduction_analytics.py` | 196 | 1 | `/analytics/reproduction` |
| `routers/reproductive_cycles.py` | 307 | 6 | Cycles (with derived `result`/`overdue`), `/animals/{id}/reproductive-history`, `_sync_lifetime_calvings` |
| `routers/cycle_outcomes.py` | 90 | 4 | `/cycle-outcomes/candidates`, `/apply`, `/csv-preview` (admin), `/reproductive-cycles/{id}/changes` |
| `routers/reproductive_events.py` | 122 | 4 | Standalone reproductive events/summary (ABORTION closes the open cycle), `/admin/tasks/sync-reproductive-status` |
| `routers/sales.py` | 230 | 9 | Customers, sale details, `/reports/sales` |
| `routers/status_board.py` | 107 | 1 | `/reproduction/status-board` |
| `routers/stock_levels.py` | 62 | 2 | `/stock-levels`, `/stock-levels/recompute` |
| `routers/system.py` | 8 | 1 | `GET /api/` |
| `routers/transitions.py` | 126 | 7 | Category-transition rules, queue, confirm endpoints |
| `routers/vaccine_types.py` | 159 | 5 | Vaccine types, `/farm-health-events/last-vaccinations` |

## services/
| Module | Lines | Owns |
|---|---|---|
| `services/stock.py` | 385 | `check_stock_availability`, `apply_event_to_stock`, `reverse_event_stock`, `adjust_stock`, `recompute_stock_levels`. Keep apply/reverse symmetric |
| `services/stock_snapshot.py` | 101 | `build_stock_snapshot`, `build_location_totals_from_snapshot` (dashboard, reports) |
| `services/animal_sync.py` | 587 | Daily-log event -> animal register sync, temp tags, daily reproduction replay/backfill, reversal. Best-effort: failures are logged and never break the log save |
| `services/transitions.py` | 286 | Seed rules, build queue, `_confirm_category_transition`, age helpers |
| `services/reproduction.py` | 44 | `_apply_reproductive_status`, `_sync_cycle_calving_status` |
| `services/calving.py` | 344 | `load_calvings`, `summarize`, `breeding_females`, `recompute_dams`, `backfill_calvings` (single calving source, decision 0013) |
| `services/cycle_outcome.py` | 468 | `cycle_result`, `is_overdue`, `find_open_cycle` (shared by births and abortions), `close_aborted`, `revert_source`, `apply_result`, `close_candidates`, `preview_csv`, change log (decision 0014) |
| `services/dam_resolution.py` | 109 | `_females_by_tag`, `_pick_dam` (moved from reports_router), `resolve_mother_tags`, `resolve_birth_event_dams` |
| `services/mortality.py` | 14 | `_validate_death_cause` |
| `services/death_logging.py` | ~120 | `validate_death` (one rule set for every death write path), `death_values`, `death_response` (`animal_label`), `save_animal_death` (animal page/register; decision 0019) |
| `services/death_records.py` | ~350 | `DeathFilters`, `load_rows` (one row per animal + untagged remainder), `death_record`, `attach_reviews` (review fields; confirmed cause becomes `cause_id`), `export_csv`, `export_xlsx` (stdlib) |
| `services/death_reviews.py` | ~560 | Death reviews (decision 0020; never commits): `sync_pending_reviews` (call after a death's links are synced), `guard_death_removal` / `release_event_reviews` (undo paths; 409 on draft/submitted), `create_review`, `update_review`, `submit_review`, `delete_review`, actions, `treatment_prefill`, `list_reviews`, `review_summary`, `reviews_by_death`, `cause_overrides` / `cause_heads` (reports' cause per head) |
| `services/gcs_storage.py` | ~60 | Google Cloud Storage helpers (sync, run in a thread; lazy import) shared by `routers/animal_photos.py` (which re-imports the names; tests patch them there) and `routers/death_reviews.py`; `_sniff_document_ext` adds PDF |
| `services/herd_opening.py` | 349 | `stock_deltas` (fast copy of `event_stock_adjustments`, kept equal by a test), `snapshots_at` (one-pass snapshots), `reconstruct_openings`, `load_herd_openings` (read-only), `rebuild_herd_opening`, `close_year`, `eat_today`, `transition_moves`, `_mark_stale` before_flush listener (decisions 0016-0017) |
| `services/mortality_breakdowns.py` | ~300 | Mortality page tabs (decision 0021): every figure from `death_records.load_rows`, each bucket with its `/api/deaths` filters |
| `services/death_context.py` | ~150 | Death-list derived fields: days sick / logging delay / treatment delay bands, prevention status at death (`attach_context`) |
| `services/mortality_alerts.py` | ~170 | Sudden-death cluster alerts: `check_sudden_clusters` (call on every DEATH write, next to `sync_pending_reviews`), `scan_recent` (nightly), `acknowledge` |
| `services/mortality_analytics.py` | 478 | `positive_deltas` (positive part of `event_stock_adjustments`, kept equal by a test), `year_analytics` (by_category, series, cause matrix, cumulative, tiles), `load_year`, at-risk helpers, `calf_loss`, `poisson_p`, `build_insights` (decision 0016) |
| `services/common.py` | 41 | `_ANY_ROLE`, gestation/breeding constants, `_require_animal`, `_require_location`, `_CYCLE_LOAD` |
| `services/seed.py` | 10 | `_seed_death_causes` (raw SQL, used by bootstrap) |

## models/
| Module | Owns |
|---|---|
| `models/enums.py` | every enum (native PostgreSQL enums; see /db-change before editing members) |
| `models/core.py` | User, Location, Category, OpeningBalance, DailyLog, Disease, Event, EventAnimalLink, StockLevel |
| `models/animals.py` | Animal, AnimalLocationHistory, AnimalPhoto, AnimalNote, AnimalIdentifier, CategoryTransitionRule, CategoryTransition |
| `models/health.py` | HealthInterval, FarmHealthEvent, VaccineType |
| `models/reproduction.py` | BullAssignment, ReproductiveCycle, BCSRecord, ReproductiveEvent |
| `models/reconciliation.py` | ReconciliationSession, ReconciliationEntry |
| `models/sales.py` | Customer, SaleDetail |
| `models/mortality.py` | DeathCause, MortalityThreshold, HerdOpening, MortalityTarget, MortalityAlert |

`models/__init__.py` imports every module (required so `create_all` and string `relationship()` targets see all tables) and re-exports every class, so route code keeps `from models import Animal`.

## schemas/
`auth`, `reference` (locations, categories, opening balances, diseases), `daily_logs` (events + logs), `stock`, `dashboard`, `reports`, `animals`, `animal_profile` (photos, notes, timelines), `health`, `reproduction` (cycles, BCS, analytics, repro events, PD import, status board), `reconciliation`, `sales`, `mortality`, `transitions`. A new schema goes into the matching module and into the import list in `schemas/__init__.py`. Only dependency between modules: `reports -> dashboard`.

## Rules for working in this layout
- **Dependency direction:** `routers -> services -> models`. Services never import routers; routers never import each other. If two routers need a helper, move it to `services/`. A dependency cycle check was clean at split time.
- **Route order:** `routers/__init__.py` `ROUTERS` is the registration order. Static paths must be registered before a dynamic sibling (`transitions` before `animals` because of `/animals/transition-queue` vs `/animals/{animal_id}`). New router: create `routers/<domain>.py` with `router = APIRouter()`, add it to the import and to `ROUTERS` in a safe position, and keep the explicit auth (`require_roles` / `get_current_user`) on every route.
- **Tests patch where a name is used**, not where it is defined: monkeypatch `routers.animal_photos._gcs_upload`, `services.animal_sync._find_animal`, `services.transitions._confirm_category_transition`, never `server.*`.
- **Imports are by name** (`from services.stock import apply_event_to_stock`). Patching the source module will not affect an already-imported name in another module.
- New table: add to the matching `models/<domain>.py` and to the lists in `models/__init__.py`; additive DDL goes in `bootstrap.py` via `/db-change`.
- Biggest files, candidates for a later split (no urgency): `routers/daily_logs.py`, `routers/reports.py` (the analytics handler), `routers/animals.py`, and `services/animal_sync.py`.
- Names with a leading underscore are still imported across modules (kept as-is to avoid touching logic). Treat them as module-internal to `services/` and the owning router.

## Where to change what
| Task | Files |
|---|---|
| Add endpoint to an existing domain | `routers/<domain>.py` + `schemas/<domain>.py` + `frontend/src/lib/api.js` |
| Daily-log create/edit/delete | `routers/daily_logs.py`, `services/stock.py`, `services/animal_sync.py` |
| Stock accounting | `services/stock.py` (+ `tests/test_stock.py`) |
| Register sync from events | `services/animal_sync.py` (+ `tests/test_sync.py`) |
| Category transitions | `services/transitions.py`, `routers/transitions.py` |
| Reproduction | `routers/reproductive_*.py`, `routers/bull_assignments.py`, `routers/bcs_records.py`, `services/reproduction.py`, `reports_router.py` |
| Cycle results / close old cycles | `services/cycle_outcome.py`, `routers/cycle_outcomes.py`, hooks in `services/animal_sync.py` (`_sync_daily_links`, `_remove_daily_reproduction`), `routers/reproductive_events.py`, `services/births.py`; frontend `pages/CloseCycles.jsx`, `components/CycleResult.jsx` (+ `tests/test_cycle_outcome.py`) |
| Mortality year (at risk, 1 Jan head, targets, insights) | `routers/mortality.py`, `services/mortality_analytics.py`, `services/herd_opening.py`, `scripts/herd_opening_check.py` (+ `tests/test_mortality_analytics.py`) |
| Calving report / rate / backfill | `reports_router.py` (`/calving`), `services/calving.py`, `services/dam_resolution.py`, `scripts/backfill_calvings.py` (+ `tests/test_calving.py`) |
| Reports / dashboard | `routers/reports.py`, `routers/dashboard.py`, `services/stock_snapshot.py` |
| Startup DDL / seeds | `bootstrap.py`, `services/seed.py`, `seed_data.py` |
| Auth / roles | `auth.py`, `routers/auth.py` (needs explicit approval, see CLAUDE.md) |
