# Roadmap
Sizes: S = under a day, M = a few days, L = a week or more (estimates, Unverified). Order is priority. `/next-improvement` takes the first open item. Dairy is explicitly out of scope (owner, 2026-11-08). Updated 2026-12-21 (`docs/dec-2026`).

## Open
| # | Item | Size | Addresses | Notes |
|---|---|---|---|---|
| R2 | Remove JWT fallback and default-admin seed (fail closed); owner rotates exposed credentials | M | K01 | Needs a safe bootstrap path for the first admin; coordinate deploy env first |
| R4 | PostgreSQL-backed tests: verify `docker-compose.test.yml`, test startup DDL, enums/JSONB, stock concurrency, atomic event+stock. SQLite suite already has 334 tests | M | K07, K15 | Compose file exists, unverified |
| R6 | Atomic stock updates and positive-count validation | M | K07 | |
| R8 | Align deployment: target region, secret bindings, correct README; owner removes obsolete REGISTRY_*/INTERNAL_SYNC_* env vars and any drain scheduler job | S | K11, K20 | Owner decides region |
| R15 | Year close / lock: carry closing balances into opening balances dated 1 Jan and lock the past year against edits (admins included); then rebuild `herd_opening` for the new year | M | decisions 0016-0017; KNOWN_ISSUES mortality "stale opening" | Touches daily-log lock rules and opening balances (`routers/daily_logs.py`, `routers/opening_balances.py`); needs a plan and owner approval |
| R16 | Mortality dashboard UI for the calendar-year fields (tiles, by category, series, cumulative vs last year, cause matrix, calf loss, insights), stale banner with admin Rebuild, targets editor in Settings | M | decisions 0016-0017 | Backend done; frontend only |
| R17 | Register category moves write an event: confirmed register transitions (queue, first calving) are currently invisible to event-derived reports | M | KNOWN_ISSUES category transitions | Must not move stock twice (`services/transitions.py`, `services/stock.py`); scope via `/plan-feature` |
| R18 | Bulk link calves to dams (today only one at a time with Set dam) | M | Family tab, calving backfill leftovers | Reuse the Set dam checks and `animal_dam_changes` audit; scope via `/plan-feature` |
| R19 | Probable sire group (the sire is "Not recorded" today) | M | decision 0015 | Likely needs an additive data-model change; scope via `/plan-feature` |
| R20 | Cycle change-history screen: show `reproductive_cycle_changes` (who, when, source, before/after) on the animal Breeding tab and for admins | S | decision 0014 | API exists (`GET /api/reproductive-cycles/{id}/changes`, wrapper `getCycleChanges` unused) |
| AR-0..3 | Paginated animal register: move `Animals.jsx` and the tag pickers to paged `GET /api/animals` requests, then make paging the default | M | K28 | Phases AR-0 to AR-3 are the owner's plan; their breakdown is not recorded in the repo |
| R21 | AI Reports | L | | Designed, paused (owner). Design not in the repo; do not start without the owner |
| R13 | Backend species-aware gestation default (sheep 147 or 150, goat 150) instead of the 283-day constant, and one shared table of gestation days | S | K23 | Additive backend change; agree the sheep value first |
| R10 | CI workflow running backend SQLite and frontend jest suites (needs approval) | M | K15 | Frontend jest suites exist (11) |
| R11 | Chemical rotation policy/inventory and notifications | L | PRD backlog | |
| R23 | Per-animal treatment records and an audit of death-event edits (left out of the death review; reviews prefill from group health events) | M | decisions 0019-0020 | Additive tables; scope via `/plan-feature` |
| R24 | Overdue death review reminders (email/SMS or a daily digest) | S | decision 0020 | Needs a delivery channel; owner decision |
| R14 | Optional follow-up to decision 0012: break up the largest modules (`routers/daily_logs.py`, `routers/reports.py` analytics, `services/animal_sync.py`, `services/cycle_outcome.py`); tidy cross-module underscore imports | M | maintainability | Behaviour-neutral |

Death logging follow-up: run `python -m scripts.diagnose_deaths` on dev-ai (count of deaths with no linked animal), apply `add_death_logging.sql` there (bootstrap also runs it), browser-check the death form, Death records and dashboard links.

Family productivity follow-up: preview `scripts.recompute_dam_summaries --dry-run` on the verified dev DB, inspect the changed count, then apply through an authorized release. Browser-check year/lifetime comparisons.

Owner actions still open from the December branches: apply `add_tag_search_indexes.sql` (outside a transaction), `add_birth_tags.sql`, `add_cycle_source.sql`, `add_cycle_outcome.sql`, `add_animal_dam_changes.sql`, `add_mortality_year.sql`, `add_herd_opening_stale.sql`, `add_mortality_alerts.sql` on the dev DB, then production; run `scripts.backfill_calvings` and `scripts.backfill_abortions` (dry run first); set `TEMP_TAG_MAX_DAYS`, the close-year job env vars and the Cloud Scheduler jobs (close-year, mortality alert scan); browser-check the new screens.

## Done
| When | Branch | Item |
|---|---|---|
| 2026-12-24 | `feat/mortality-analytics` | Mortality page tabs (overview tiles, causes, age, illness & treatment, prevention, discipline, deaths), drill-down filters for every bucket, sudden-death cluster alerts with admin acknowledge and nightly scan (decision 0021) |
| 2026-12-23 | `feat/death-review` | Death reviews (R22): auto PENDING review per dead animal due logged + 3 days, admin review form with submit/lock/reason audit, group and birth-loss reviews, actions, evidence files, People settings, dashboard due/overdue, reports use confirmed causes (decision 0020) |
| 2026-12-23 | `feat/death-logging` | One death validator, structured death type fields, `logged_at`; death list/record/export and dashboard drill-down (decision 0019) |
| 2026-12-22 | `fix/family-productivity` | Shared live productivity; transactional summary caches; year/lifetime Family comparison; idempotent repair script (decision 0018) |
| 2026-12-20 | `fix/tag-search` | One server-side tiered tag search (exact, suffix, prefix; EID forms) for the register, pickers, dam resolution and lookup-by-id |
| 2026-12-20 | `feat/birth-tags` | Births require a dam and one row per offspring (real or temporary tag, all species); `POST /api/births`; Animals > To tag queue (45 days) |
| 2026-12-20 | `feat/calving` | Calving report from cycles only, calving rate (calendar year), backfill script, CSV/Excel export (decision 0013) |
| 2026-12-21 | `feat/cycle-outcome` | One result per cycle (Calved/Aborted/Open/Unknown/In progress), abortions close cycles, admin "Close old cycles" (bulk and CSV), change log (decision 0014) |
| 2026-12-21 | `feat/family-tab` | Strict abortion close in the event transaction, abortion backfill; animal Family tab with productivity and weaned %, audited Set dam (decision 0015) |
| 2026-12-21 | `feat/mortality` | Calendar-year mortality analytics (at risk, rate, projection, calf loss, insights), 1 Jan head (`herd_opening`) with stale marking and admin rebuild, targets, read-only report, scheduled close-year job (decisions 0016-0017) |
| 2026-11-21 | | Modular backend (decision 0012), Reports card catalog |
| 2026-11-20 | | `lifetime_calvings`, reproduction reports router, species filter on `/analytics/reproduction` |
| 2026-11-10 | | Status board, Transition Queue UI and rules, daily-log reproductive sync, opt-in list pagination API |
| 2026-11-08 | | R1 auth hardening, reproduction schema and dashboard, animal detail page (R12; browser/GCS check still open) |

Removed 2026-11-08 (obsolete after the Registry integration was removed): former R3, R5, R7, R9.

## Housekeeping (S)
Delete stale root files and `components/ReportTabs.jsx` (K17), trim unused dependencies after an import audit (K16), rewrite README, add frontend routes or repoint the sidebar for `/stock`, `/reports/sales`, `/customers` (K27).
