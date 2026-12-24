# Known issues
Current state on `docs/dec-2026` (code = `main` = `feat/mortality`, cd3cda6), 2026-12-21. Only open items are listed; fixed items were removed (see [CHANGELOG](../CHANGELOG.md) and git history). "Unverified" = not reproduced by running code. Fix by plan (`/plan-feature`, `/fix-bug`); do not fix opportunistically. Close an item by deleting it in the commit that fixes it and noting that in CHANGELOG.md.

Pre-split anchors: `backend/server.py:NNN` / `backend/models.py:NNN` refer to the files before decision 0012 (git `5ddbe1b`); find the current location in [context/backend-map.md](context/backend-map.md).

## Cross-cutting
| ID | Sev | Area | Issue | Files | Status |
|---|---|---|---|---|---|
| K01 | Critical | Secrets | JWT secret has a literal code fallback; a fixed default admin is seeded when no users exist. `.env` files, a local DB and logs were tracked in git in the past (untracked since 2026-11-08, history still holds them). Owner must rotate the DB credential and JWT secret and change the default admin. | backend/auth.py, backend/seed_data.py, backend/bootstrap.py | Open (history not rewritten; ROADMAP R2) |
| K07 | High | Concurrency | Stock read-modify-write without lock/atomic increment; event counts not validated positive (mortality at-risk relies on negative counts for some outflow types). | backend/services/stock.py; backend/schemas/daily_logs.py | Open (Unverified under load; R6) |
| K11 | Medium | Deploy | Checked-in region is us-central1, target is africa-south1; README frontend command out of date (use cloudbuild.yaml); secrets are passed via `--set-env-vars` in the README. | README_DEPLOY_GCP.md, frontend/cloudbuild.yaml | Open (R8) |
| K14 | Medium | Performance | Per-row queries in health-category resolution and bulk import. | backend/routers/farm_health.py, backend/routers/animals.py (bulk import) | Open |
| K15 | Medium | Tests | SQLite in-memory backend suite (22 modules, 334 tests on 2026-12-21) and frontend jest (11 suites) exist. Missing: PostgreSQL-backed tests (enums, JSONB, row locks, startup DDL, concurrency). Three live-HTTP modules and root `backend_test.py` are excluded by `collect_ignore` (one has a hardcoded remote fallback). | backend/tests/conftest.py | Open (R4) |
| K16 | Low | Deps | requirements.txt lists many packages with no observed import; full flake8 ~1,270 style findings. | backend/requirements.txt | Open |
| K17 | Low | Clutter | Unused helpers; stale root files (`commands.txt`, `test_result.md`, `backend_test_results.json`, `backend/sampe.txt`); placeholder README; stale `MONGO_URL` name in a local env file (Unverified). `frontend/src/components/ReportTabs.jsx` is imported nowhere and still expects the old calving shape. | various | Open |
| K18 | Low | Docs | `memory/PRD.md` describes SQLite and says notifications are not needed; code uses PostgreSQL. | memory/PRD.md | Open |
| K19 | Low | Roles docs | Route comments can lag actual roles (add-event ADMIN, update-event ADMIN/DATA_ENTRY, lock ADMIN/VIEWER). | backend/routers/daily_logs.py | Open |
| K20 | Low | Legacy data | Table `registry_sync_outbox`, its PostgreSQL enum types and `animals.registry_tag_id` remain as inert legacy data (deliberately not dropped). Env vars `REGISTRY_*`, `INTERNAL_SYNC_*` and any Cloud Scheduler drain job should be removed by the owner. | backend/models/animals.py | Open (owner action) |
| K21 | Low | Public templates | `GET /api/templates/opening-balances` and `GET /api/templates/animals` are public (plain download link, no JWT) but read location and category names from the DB. | backend/routers/imports.py, backend/routers/animals.py | Open (needs frontend change) |
| K22 | Medium | Reproduction schema | Production DDL and GCS were verified 2026-11-08. Remaining: browser/API photo workflow, and the `cycle_number` MAX+1 race (unique constraint returns 409; no row lock). Backfilled cycles also take MAX+1, so numbers are not chronological. | backend/routers/reproductive_cycles.py | Open |
| K23 | Medium | Species gestation | `services/common.py` `GESTATION_DAYS = 283` (cattle) is used for every species when a cycle is created or its service date changes without `expected_calving_date`. Other modules use per-species values that also disagree (status board: sheep 147; cycle results and reports: sheep 150). The Reproduction page sends the date explicitly. | backend/services/common.py, backend/routers/reproductive_cycles.py, backend/routers/status_board.py | Open (R13) |
| K25 | Low | Animal profile UI | The Animals list detail Sheet is unreachable (rows open `/animals/:id`); Edit/Transfer use `?edit=`/`?transfer=`. The `STOCK_EVENT` timeline colour is never used. Profile page never exercised in a browser or against a real GCS bucket. | frontend/src/pages/Animals.jsx, AnimalDetail.jsx | Open |
| K27 | Low | Navigation | Sidebar links `/stock`, `/reports/sales` and `/customers` have no frontend route; the catch-all redirects to the dashboard. | frontend/src/App.js, components/SidebarNavigation.jsx | Open |
| K28 | Low | Animal register list | `GET /api/animals` paging is opt-in; `Animals.jsx` and the pickers still load the full list (ROADMAP AR-0..3). | frontend/src/pages/Animals.jsx | Open |

## Animal register sync (K26, decision 0009)
Best-effort sync of non-birth daily-log events to the register, verified on SQLite only. Births no longer use it (see Births below).
- Animals created by bought/gift_in events get no history row and are not deleted when the event is edited or deleted (delete returns a warning).
- Reversal restores status to `active`, not the unknown prior status.
- Reverse and sync are separate commits after the stock commit, so a failure between them leaves the register out of step until the event is re-saved (warnings are returned and logged).
- Sex is inferred from the category name; animals in a category outside the seeded list are not auto-created.
- Tag lookup prefers the log's location; a tag registered at several locations may match the wrong animal. Transfer/category change/weaning on a dead or sold animal is skipped with a warning.
- Replacing a temp tag does not rewrite `animal_tags` text on earlier events (re-saving such an event warns "not found"). Temp animals created by pre-`feat/birth-tags` birth events are matched by a marker in `animals.notes` (do not edit that note).
- `AnimalTagPicker` keeps selected tags when the species changes; count auto-fill overwrites a manual count when the selection changes.
- Register coverage figures: coverage = registered / stock over rows with stock > 0; the Dashboard card ignores location and period filters. CSV-imported animals write no history row.
- UI parts verified by build/jest only, never in a browser.

## Births and temporary tags (`feat/birth-tags`)
- Migrations `add_tag_search_indexes.sql` (outside a transaction) and `add_birth_tags.sql` are NOT run by startup DDL: until the owner applies them, a database lacks `animals.dam_id/birth_farm_id/birth_cycle_id`, `reproductive_cycles.offspring/birth_farm_id/birth_event_id` and `events.offspring`, and births will fail. Applied state of each database: Unverified.
- Count-only births are refused, so old count-only BIRTH events cannot be re-saved without adding offspring rows.
- The temp tag sequence is count-based; concurrent saves serialise on a PostgreSQL advisory lock (`pg_advisory_xact_lock(736205)`), which SQLite tests do not exercise.
- Historical calves get dams only through `scripts/backfill_calvings.py` (not run on any database).
- Verified on SQLite and jest/build only; no browser check.

## Reproductive status and abortions
- Served from the daily log: a daily-log or standalone SERVICE only increments `services_without_conception`. It creates no cycle and sets no date or status, so a female served through the daily log reads OPEN on `/api/reports/reproductive-status` (SERVED comes only from cycles) and the record's date ignores the service.
- `updated_at` changes on any cycle edit, so a note fix makes an old cycle "recent" in the status precedence. OVERDUE uses 283/150-day gestations (sheep 147 on the status board) and needs `months_pregnant` or a cycle expected date. "Today" is UTC+03:00.
- Abortion report: de-duplication is by exact dam and date, so one abortion recorded on different days by two sources counts twice. An untagged daily-log row cannot be matched against cycle/Reproduction rows. Untagged rows filter on the event's species and the log's location; tagged rows on the dam's current record.
- `mother_tag` matching in reports is the tiered tag search within species, preferring the calf's location. `mother_animal_id` (routers/animals.py) is same-location only, so the two can disagree.
- Reproduction KPIs: `live_calvings` now uses the shared cycle-derived productivity projection (decision 0018); historical count-only births need source backfill. `conception_rate` mixes PD_TEST event counts with cycle PD results. `open_cows` uses register Koo females only. Not checked in a browser.

## Cycle results and closing old cycles (`feat/cycle-outcome`, `feat/family-tab`)
- Strict abortion close (commit 025247a, 2026-12-21): a named dam tag that is not one registered female returns 422. Untagged abortions save as "dam pending" and wait on the To tag page for a year (red after `ABORTION_RETAG_DAYS`, 30; reminder only).
- On an abortion edit the best-effort register reverse still commits on its own first; a failure after it leaves the old links deactivated.
- A daily-log abortion closes only the newest cycle without a result whose service date is not after the abortion. Abortions recorded before this change are applied only by `scripts/backfill_abortions.py` (not run on any database) or the "Close old cycles" screen.
- Reproduction-page abortions cannot be deleted (no route), so their close is never reverted. A cycle changed after an abortion closed it is left as it is on revert.
- OPEN/UNKNOWN closes set the dam's `reproductive_status` only when it is her latest cycle and she reads pregnant; a later daily-log replay can bring back the journal's status. The status report ignores a cycle closed as UNKNOWN.
- There is no UI for the change history (`GET /api/reproductive-cycles/{id}/changes`; ROADMAP).
- "Possible calves" is a hint only; nothing is linked automatically. The CSV screen accepts at most 2 MB and 2,000 rows.
- Verified on SQLite and jest/build only; not on PostgreSQL or in a browser.

## Calving report and calving rate (`feat/calving`)
- The report reads cycles only. Until `scripts/backfill_calvings.py` runs, calvings recorded only through old daily logs, standalone CALVING events or `mother_tag` are missing from the report and the calving rate.
- Not backfillable (no calf animal to anchor a cycle): BIRTH events with a `mother` link but no `offspring` link, and standalone CALVING rows with no cycle within 2 days. The script prints both counts.
- Dam inference skips ambiguous tags and rejects a dam not older than the calf; it runs one query per distinct tag (slow, one-off). The backfill does not run first-calving transitions, stock changes or status updates.
- Calving rate uses the animal's current category, not its category on 1 Jan; a non-active animal with no `status_changed_at` is treated as gone before 1 Jan; a Mitamba with no birth date is not counted. Farm on 1 Jan comes from `animal_location_history`, else the current location.
- Excel export is Excel 2003 XML (`.xls`; Excel warns). CSV tag columns are written as `="TAG"`.
- The report loads all cycles into memory per call (fine at current scale). Not run on PostgreSQL or in a browser.

## Family tab (`feat/family-tab`, `fix/family-productivity`)
- Shared calculations and same-transaction cache refreshes are implemented (decision 0018). The recompute script has not been run on a live database. PostgreSQL locking/concurrency and interactive browser behavior remain unverified.
- `PUT /api/animals/{id}` still lets admin and data_entry edit `mother_tag` with no audit row; only Set dam is logged.
- Children found by `mother_tag` are prefiltered on exact normalised tag equality, so a `mother_tag` matching only by suffix or prefix is not listed as offspring or sibling.
- Productivity and own-offspring counts require `dam_id` for registered children; unresolved legacy `mother_tag`/cycle-only links need the source backfill. The lineage display can still show inferred children.
- Weaned/exit dates come from the latest active SOLD/GIFT_OUT/DEATH/MISSING daily-log link, else `status_changed_at`; a sold or dead calf with neither counts as not weaned.
- Set dam does not move the calf into the dam's cycles ("no calving record" until one is recorded or backfilled). The sire is never recorded.
- The family endpoint runs one tag lookup per candidate child (N+1); not meant for lists. Not on PostgreSQL or in a browser.

## Category transitions
- A failed first-calving transition (for example source stock is 0) is only logged; the animal stays a heifer until confirmed manually.
- `stock_levels` has no row lock; the guarded `UPDATE ... WHERE current_count >= 1` cannot go negative but can interleave with event stock edits.
- Register transitions create no event row. They are counted by the mortality at-risk, but not by other event-derived reports. Staff must not also log a `category_change` event for the same move. Register category moves writing an event is on the ROADMAP.
- Sheep and goat thresholds reuse the cattle values (7 and 18 months). The queue shows whole months overdue; there is no undo. Browser check not done.

## Mortality year (`feat/mortality`, decisions 0016-0017)
- Back-dated edits / stale opening: any change to data dated before a saved 1 Jan marks that year `stale`, and the report keeps showing the saved (older) 1 Jan head until an admin rebuilds. The UI banner and Rebuild button are not built (R16).
- Stale marking uses an ORM `before_flush` listener (imported via `routers/mortality.py`). Bulk `update()`/`delete()`, raw SQL and scripts that never import it (for example `scripts/backfill_*`) change data without marking stale. Changes to `animal_location_history` do not mark stale.
- The 00:30 EAT close-year job usually runs before staff enter the 1 Jan opening balances, so the new year goes stale as soon as they do; an admin must rebuild then. The year itself is not locked (R15).
- The close-year job needs `INTERNAL_JOB_AUDIENCE`, `INTERNAL_JOB_SERVICE_ACCOUNTS` and a Cloud Scheduler job (DEPLOYMENT.md); until then it answers 503 and reports compute the head in memory. OIDC tested with a faked verifier only.
- Speed: whole-herd full-year calls are under 1 s once 1 Jan rows are saved and can pass 1 s before (in-memory rebuild over three years of events; bench `python -m scripts.bench_mortality_report`, throwaway DB only). `snapshots_at`/`load_year` read through `db.connection()` (no autoflush).
- The original report fields (`by_species`, `by_farm`, average stock) ignore register transitions; the new fields include them, so per-category figures can disagree.
- Calf loss covers registered calves only; a death with no linked DEATH event uses `status_changed_at`. A death without a category shows as "Uncategorised" with at risk 0. Insights need last year's animals and are English only. The default bucket is never `month` (pass `bucket=month`).
- `MortalityDashboard.jsx` does not show the new fields yet (R16). Verified on SQLite and a throwaway PostgreSQL 16 container; not over HTTP on PostgreSQL or in a browser.

## Death logging and records (`feat/death-logging`, decision 0019)
- "Health events for that animal" are its `animal_notes`; no per-animal treatment record exists. Event edits are not audited, so the record's change history shows only "logged".
- `cause` text matches the structured cause name, or the free text when no structured cause is set; an event with free text equal to a cause name but no `cause_id` matches `cause` but not the dashboard bar (which drills by `cause_id`).
- The dashboard's year analytics (category rows, cause matrix, insights, tiles) are not rendered yet (R16), so they have no links. The API filters that reproduce them exist (`year`, `category`, `species`), except the cause matrix `Unknown` cell (no "no cause" filter).
- `animals.dam_id` gives the dam tag, falling back to `mother_tag` text. Legacy untagged rows have no sex or age, so they drop out of `sex`/`age_group` filters.
- `add_death_logging.sql` runs on every startup (bootstrap). Its two UPDATEs only touch rows with a NULL `logged_at` or a legacy death with a drifted timestamp. Not run on PostgreSQL yet (dev-ai first). `scripts.diagnose_deaths` has not been run on any database.
- Filtering past SQL is in Python over the date/farm/species/category/type-filtered rows; fine at farm scale, not for very large histories. Browser checks of the new pages and dashboard links were not done.

## Mortality analytics and cluster alerts (`feat/mortality-analytics`, decision 0021)
- Two sudden deaths saved at the same instant on one farm can each open an alert (no row lock); the nightly scan does not merge them. Unverified under load.
- A deleted or edited death keeps its id and head in an alert; the alert's death list link then shows fewer deaths than its head.
- An alert's death-list link filters by farm, species, SUDDEN and its date window, not by its event ids (the death list has no event filter): if an older alert's window overlaps, the link also lists that alert's deaths.
- An open alert keeps growing while sudden deaths keep coming within 6 days of its window, so its window can be longer than 7 days until an admin acknowledges it (by design, decision 0021).
- The cluster check runs inside the death save: an error in it rolls back the death, as `sync_pending_reviews` already does.
- Prevention status is group-level only (no per-animal treatments, R23), and `health_intervals` is per event type, not per vaccine.
- "Treated by" figures use the death's logged `attending_vet`, not the review's treated-by person.
- When a category is chosen on the Mortality page, the original rate cards, monthly chart, cause chart and farm table still cover every category (only the new tiles and tabs filter by category).
- Each analytics call loads every matching death row and its health events in Python (fine at farm scale, not measured on PostgreSQL). `add_mortality_alerts.sql` and the JSON `event_ids` column were checked on SQLite only (Docker was not running). The new page tabs were checked by build and unit tests only, not in a browser or on a phone.

## Death reviews (`feat/death-review`, decision 0020)
- A register status edit from `dead` back to `active` (`PUT /api/animals/{id}`) changes only the animal; the DEATH event, and so its review, stays. This was already true for the event before reviews.
- A birth-loss review points at its cycle without a foreign key. If that abortion is reverted (cycle reopened or removed), the review stays and shows "record removed" or the cycle's new state; nothing blocks the revert.
- Overdue is computed on read with server UTC time; no reminder or notification is sent. A review opened by hand is due 3 days after opening, not after the death.
- Reviews start at `REVIEWS_START_DATE`; if it is unset or invalid, reviews are off and every death shows "not reviewed (pre-review)" (an error is logged once). A death logged before that date never gets an automatic review, even when edited. The `review_status` filter still lists pre-review deaths under "unreviewed".
- The year analytics' "previous year" data use confirmed causes too, so last year's cause figures change when an old review is submitted (no stale flag; causes are not in `herd_opening`).
- `add_death_reviews.sql`, the JSONB `signs` column and the partial unique indexes were checked on SQLite only (create_all); not yet on PostgreSQL (dev-ai first). File upload/sign/delete against Cloud Storage was not run (only the 503 path without `GCS_BUCKET_NAME` is reachable offline). Browser checks of the new pages were not done.

## Reports page
- Checked by build only. Daily Summary filters location client-side; Upcoming Treatments filters species client-side; Treatment History requests at most 500 events. Herd Analytics dropped the old per-species death/abortion/sales cards.

## Not run / not reproduced
Concurrency (K07) and the deployment state of every branch were assessed from source only. Which migrations have been applied to which database is Unverified.
