# Changelog

## Release startup fix (2026-12-24)
- Removed a semicolon from the death-logging migration comment: startup splits this file on semicolons, so the comment previously caused a PostgreSQL syntax error. Verified migrations twice and repeated startup DDL on isolated PostgreSQL.

## feat/mortality-analytics (2026-12-24)
- `GET /api/reports/mortality/analytics` (decision 0021): tiles (preventable % of reviewed, sudden %, not yet reviewed, overdue reviews, open actions), death type by farm/category/month, preventability by farm/category/cause/treated by, logged vs confirmed cause agreement, age histogram and young-stock loss, illness (days sick, days to first treatment, treated vs not, outcomes by treated by), prevention status at death vs farm health intervals, dams with 2+ offspring deaths, logging/review/action discipline. Built from the death list rows; every bucket returns its `/api/deaths` filters and a test opens all of them. `/api/reports/mortality` is unchanged.
- New additive `/api/deaths` filters and row fields for those drill-downs (bands, treated, dam, cause match, prevention, review awaiting/overdue).
- Sudden-death cluster alerts: 2+ sudden head on one farm and species within 7 days open a `mortality_alerts` row (checked on every death save and by `POST /api/internal/mortality-alerts/scan` nightly); no duplicates; admin acknowledges with a note. Red alerts on the Dashboard and the Mortality page link to the deaths.
- Mortality page tabs: Overview, Causes, Age, Illness & treatment, Prevention, Discipline, Deaths list; category filter; mobile layout.
- One new table (`migrations/add_mortality_alerts.sql`, also `create_all`). Tests: `tests/test_mortality_breakdowns.py` (12), `tests/test_mortality_alerts.py` (10), frontend `MortalityAlertStrip.test.jsx`, `MortalitySections.test.jsx`.

## chore/release-2026-12 (2026-12-23)
- Release prep, no feature changes: `docs/RELEASE_2026-12.md` (migration order and status, backfill dry-run/real order, env vars, deploy order, smoke tests).
- Death reviews start at `REVIEWS_START_DATE` (EAT date, decision 0020 point 11): deaths logged before it get no automatic review (also when edited later, which previously created an instantly overdue review), show "not reviewed (pre-review)" and never count as due/overdue. Unset or invalid = reviews off. Tests in `tests/test_death_reviews.py`; `tests/conftest.py` sets 2000-01-01.

## feat/death-review (2026-12-23)
- Death reviews (decision 0020, R22): every new death gets one PENDING review per animal, due `logged_at + 3 days`, created in the death's transaction on all six write paths. Stillbirths/abortions: no auto review, admin opens one from the dam's cycle.
- Undo removes pending reviews; a draft/submitted review blocks it (409) until deleted with a reason. Admin review form (Cause, Illness, Treatment prefilled from the farm health log, Circumstances, Prevention + actions, Evidence); save draft; submit needs confirmed cause, cause group, preventable and locks; later edits need a reason and are logged with before/after.
- Group review from Death records multi-select. Reviews page (pending/draft/overdue/submitted), Dashboard "Reviews due" / red "Overdue" counts and admin banner, Settings → People.
- Reports use the submitted confirmed cause per head (`services/death_reviews.cause_heads`): mortality `by_cause`, year cause matrix/insights and the death list `cause_id` filter; drill-down totals still match. Death list/record/export review columns are now real.
- Seven new tables (`migrations/add_death_reviews.sql`, also `create_all`); GCS helpers moved to `services/gcs_storage.py`. Tests: `tests/test_death_reviews.py` (16), frontend `lib/deathReviews.test.js`, `pages/DeathReviewStrip.test.jsx`.

## feat/death-logging (2026-12-23)
- One death validator for every write path (`services/death_logging.py`): tag via `tag_match`, alive, same farm/species/category, `death_type` with per-type fields, no future dates; plain 422s. Count-only untagged deaths are rejected for all species (decision 0019).
- Additive `events` columns `death_type`, `last_seen_healthy`, `sick_since`, `predator`, `slaughter_reason`, `logged_at` (`migrations/add_death_logging.sql`; backfill from `created_at`). "How did it die?" radio in the daily-log form and a Record death dialog on the animal page. Legacy deaths are labelled `untagged`.
- `GET /api/deaths` (filtered, sorted, 50/200 pages), `GET /api/deaths/{id}`, `GET /api/deaths/export?format=csv|xlsx`; Death records and Death record pages. Every mortality-dashboard number links to the matching list. `by_cause[].cause_id` added to `/reports/mortality`.
- Read-only `python -m scripts.diagnose_deaths` lists the write paths and counts deaths with no linked animal.

- Centralize live dam productivity for Family and reproduction reports; count CALVED cycles once, authoritative dam_id offspring, stillbirths, abortions, sales and pre-weaning deaths. Weaned percentage uses all live-born calves.
- Add This year / Lifetime Family columns, live date-derived intervals, and shared transactional cache refreshes across birth/result/backfill/dam/exit/retag paths (decision 0018).
- Add idempotent `scripts.recompute_dam_summaries --dry-run` with changed counts; preserve new imported calving-date observations as cycles. No schema migration.
- Add regression coverage for immediate figures, period boundaries, stale caches, stock rollback and repair idempotency. Full audit: `docs/FAMILY_PRODUCTIVITY.md`.

One entry per merged branch, newest first. Dates are commit dates (EAT). Deployment state of each entry is Unverified unless stated. Details: docs/DOMAIN.md, docs/context/api.md, docs/KNOWN_ISSUES.md.

## 2026-12-21 · `docs/dec-2026`
Documentation brought in line with the code at cd3cda6: domain rules, data model, API reference, known issues (current state only), roadmap, this changelog, and the safe-database workflow in CLAUDE.md. No code changes.

## 2026-12-21 · `feat/mortality` (7b8d98b, 1305757, cd3cda6)
- Calendar-year mortality on `GET /api/reports/mortality` (new params `year`, `as_of`, `farm`, `category_id`, `bucket`): at risk per category, rate, same point last year, projected full year, targets, series, cumulative curve, cause matrix, calf loss under 7 months, insights. Original fields unchanged.
- Head on 1 Jan saved in the new `herd_opening` table by a scheduled close-year job (`POST /api/internal/herd-opening/close-year`, Google OIDC) or the admin rebuild; reports never write. Back-dated changes mark a year `stale` (new column).
- Mortality targets: new `mortality_targets` table and CRUD routes; `GET /api/herd-opening`.
- Faster per-event loop (`scripts/bench_mortality_report.py` for timing).
- Migrations: `add_mortality_year.sql`, `add_herd_opening_stale.sql`. Decisions 0016, 0017. Frontend not updated yet (ROADMAP R16).

## 2026-12-21 · `feat/family-tab` (025247a, e00e170)
- Abortion close is strict and part of the event save: a named dam that is not one registered female returns 422; untagged abortions wait on the To tag page (30 days). `scripts/backfill_abortions.py` closes old abortions (dry run by default).
- Animal profile tabs (Overview, Family, Breeding, Health, Timeline). `GET /api/animals/{id}/family`: dam, siblings, offspring per calving, productivity (weaned %, offspring sales); sire "Not recorded".
- Admin Set dam (`POST /api/animals/{id}/dam`) with the new `animal_dam_changes` audit table (`add_animal_dam_changes.sql`). Decision 0015.

## 2026-12-21 · `feat/cycle-outcome` (4e36ce7)
- One derived result per reproductive cycle: Calved, Aborted, Open, Unknown, In progress (with overdue). New column `reproductive_cycles.closed_result` and new table `reproductive_cycle_changes`.
- Daily-log and Reproduction-page abortions close the dam's open cycle (or create an aborted cycle).
- Admin "Close old cycles" screen: candidates, bulk apply, CSV preview (`/api/cycle-outcomes/*`), change log route. Migration `add_cycle_outcome.sql`. Decision 0014.

## 2026-12-20 · `feat/calving` (6a64e8f)
- `GET /api/reports/calving` reads cycles only, with calves per calving, twins, intervals and the calendar-year calving rate with last-year comparison; Reports page presets and CSV/Excel export.
- `scripts/backfill_calvings.py` creates cycles for historical calves with an unambiguous dam. New column `reproductive_cycles.source` (`add_cycle_source.sql`). Decision 0013.

## 2026-12-20 · `feat/birth-tags` (4857977)
- Every birth needs a dam and one row per offspring (LIVE/STILLBIRTH, sex, real tag or temporary tag), for all species and every entry path (daily log, Reproduction page, cycles, register, CSV). Count-only births return 422. Saved in one transaction by `services/births.py`.
- `POST /api/births`; Animals > To tag (`GET /api/animals/to-tag`), amber at 30 days, red after `TEMP_TAG_MAX_DAYS` (45).
- New nullable columns `animals.dam_id`, `birth_farm_id`, `birth_cycle_id`; `reproductive_cycles.offspring`, `birth_farm_id`, `birth_event_id`; `events.offspring` (`add_birth_tags.sql`, not in startup DDL).

## 2026-12-20 · `fix/tag-search` (b8d31f4)
- One server-side tiered tag search (`services/tag_search.py`): normalised exact match (with EID decimal/hex forms), then suffix (3+ characters), then prefix, over primary tags and active identifiers. Used by `GET /api/animals?search=`, lookup-by-id, pickers and dam resolution. New `matched_tag` in animal responses (`search_tags` already existed). Before this, search was a case-insensitive "contains" match that also covered names and registry IDs.
- Expression indexes in `add_tag_search_indexes.sql` (run outside a transaction).
