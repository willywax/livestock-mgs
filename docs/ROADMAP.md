# Roadmap
Sizes: S = under a day, M = a few days, L = a week or more (estimates, Unverified). Order is priority. `/next-improvement` takes the first open item. Dairy is explicitly out of scope (owner, 2026-11-08).

| # | Item | Size | Addresses | Notes |
|---|---|---|---|---|
| R2 | Remove JWT fallback and default-admin seed (fail closed); owner rotates exposed credentials | M | K01 | Needs a safe bootstrap path for the first admin; coordinate deploy env first |
| R4 | Backend test suite: a SQLite in-memory suite exists (auth, stock helpers, events, reproduction; 40 functions). Remaining: verify `docker-compose.test.yml`, add Postgres-backed tests (stock concurrency, startup DDL, atomic event+stock) | M | K07, K15 | Compose file exists, unverified |
| R6 | Atomic stock updates and positive-count validation | M | K07 | |
| R8 | Align deployment: target region, secret bindings, correct README; owner removes obsolete REGISTRY_*/INTERNAL_SYNC_* env vars and any drain scheduler job | S | K11, K20 | Owner decides region |
| R10 | Frontend tests and CI workflow (needs approval) | M | K15 | |
| R12 | (done 2026-11-08, branch `ft/animal-detail`) Animal detail page for reproduction/profile; remaining: browser verification with real data and a GCS bucket | S | K22, K25 | Needs `GCS_BUCKET_NAME` configured for photos |
| R13 | Backend: species-aware gestation default (sheep 147, goat 150) instead of the 283-day constant. The `species` filter on `/analytics/reproduction` and removal of the browser-side KPI maths were done 2026-11-20 (uncommitted at the time) | S | K23, K24 | Additive backend change |
| R15 | Year close: carry closing balances (from `stock_levels` or the snapshot) into opening balances dated 1 Jan and lock the past year against edits, admins included; then rebuild `herd_opening` for the new year (the 00:30 EAT job of decision 0017 saves it before the close, so the close marks it stale) | M | decision 0016 | Touches daily-log lock rules and opening balances (`routers/daily_logs.py`, `routers/opening_balances.py`); needs a plan and owner approval |
| R16 | Mortality dashboard UI for the calendar-year fields (tiles, by category, series, cumulative vs last year, cause matrix, calf loss, insights), a stale banner with an admin Rebuild button (`stale`, `stale_years`, `POST /api/admin/herd-opening/{year}/rebuild`), and a targets editor in Settings | M | decisions 0016-0017 | Backend done on `feat/mortality`; frontend only |
| R11 | Chemical rotation policy/inventory and notifications | L | PRD backlog | |
| R14 | Optional follow-up to decision 0012: break up the largest modules (`routers/daily_logs.py`, `routers/reports.py` analytics handler, `services/animal_sync.py`); tidy cross-module underscore imports | M | maintainability | Behaviour-neutral; verify with the OpenAPI/DDL diff method in decision 0012 |

Done 2026-11-08: R1 (close unauthenticated reads) on `ft/r1-auth-hardening`; follow-up K21 needs a frontend change.
Done 2026-11-08: backend reproduction/animal-profile schema and routes (branch `ft/repro-schema`, decision 0008). Follow-ups: R13 backend species support; K22 verify on the PostgreSQL test DB and a real GCS bucket.
Done 2026-11-08: Reproduction dashboard page and shared dialogs (branch `ft/repro-frontend`).

Removed from the roadmap 2026-11-08 (obsolete after the Registry integration was removed): former R3 (wire vocabulary), R5 (correction/deletion of synced events), R7 (drain scheduler/reconciliation), R9 (Registry identity ownership).

## Housekeeping (S)
Delete stale root files (K17), trim unused dependencies after import audit (K16), rewrite README.
Done 2026-11-08: Animal detail page `/animals/:id` (branch `ft/animal-detail`).

## Status board delivery (2026-11-10)
Implemented the nine-bucket reproductive status board and collapsible sidebar groups. Remaining navigation work: implement Transition Queue, Stock Overview, Sales Report and Customers frontend pages at their requested routes. Existing links and role restrictions are retained. No deployment is included in this change.

## Reports page follow-ups (2026-11-20, updated 2026-11-21)
The Reports page is now a card catalog (11 reports in five groups) with a detail panel and client-side CSV export; the old tab duplication is gone. Remaining: browser-check it, delete unused `components/ReportTabs.jsx`, decide whether to restore the dropped analytics cards (deaths by cause, per-species abortions and sales) in Herd Analytics, add a `/reports/sales` frontend route (or repoint the sidebar link). The catalog is deployed as `984f42d`; the listed follow-ups remain.

## List performance (2026-11-10)
Done: opt-in pagination on `GET /api/animals` and `GET /api/daily-logs` (bare list stays the default so existing consumers keep working), `event_count` on daily-log rows, column pruning on embedded events and related rows, and a single-query transition queue (SQL birth-date cutoff). Remaining: move Animals.jsx / DailyLogs.jsx to paged requests (then the default can change), and an optional SQL rewrite of the status board (left as is: two queries, overlapping Python-side buckets).

## Delivered locally: daily-log reproductive sync (2026-11-10)
PD/service entry, mother reproductive updates and first-calving hooks, durable
animal links, replay on edit/delete, and a lazy paginated Daily Log Timeline.
SQLite backend suite: 228 passed; frontend: 26 passed. Production build passes.
Production SQL migrations and GCP deployment completed for `9e88f27`; optional
historical-link backfill remains available. See DAILY_REPRODUCTIVE_SYNC.md.

## Family tab (2026-12-21, branch `feat/family-tab`)
Done: Overview/Family/Breeding/Health/Timeline tabs, `GET /api/animals/{id}/family` (dam, offspring per calving with stillbirths, twins and abortions, productivity with weaned % and sales, siblings), admin Set dam with `animal_dam_changes` audit (decision 0015). Open: apply migrations/add_animal_dam_changes.sql on the test DB (owner); browser check; show the dam change history in the UI; decide whether `PUT /animals` `mother_tag` edits should also be audited; record sires.

## Cycle results (2026-12-21, branch `feat/cycle-outcome`)
Done: one derived result per cycle with badges on the animal Breeding tab, daily-log and Reproduction-page abortions close the open cycle, admin "Close old cycles" screen with bulk and CSV closes, change log table (decision 0014). Open: run the diagnosis queries and apply migrations/add_cycle_outcome.sql on the test DB (owner); browser check of the screen; show the change history in the UI (endpoint exists); old abortions: `scripts/backfill_abortions.py` (added 2026-12-22, dry run by default) to run on the test/dev DB, then production (owner). Abortion close is strict since 2026-12-22; untagged abortions wait on the To tag page.

## Calving report single source (2026-12-20, branch `feat/calving`)
Done: backfill script, cycles-only `GET /api/reports/calving` with calves per calving, calving rate with last-year comparison, Reports page presets, dam links and CSV/Excel export (decision 0013). Open: run the backfill dry run on the test DB, then production (owner); decide whether calf-less historical calvings (count-only BIRTH events, standalone CALVING events) should become cycles; browser check of the Calving Report.
