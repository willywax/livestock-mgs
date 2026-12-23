# Release 2026-12: death logging, death records, live dam productivity, death reviews

For the person running the release (owner). Covers `main` from `3c4e5de` (live since 2026-12-21, see [DEPLOYMENT.md](DEPLOYMENT.md)) to this release: `ebed205` (death logging, death records, live dam productivity; decisions 0018-0019), `ce8e642` (death reviews; decision 0020) and `chore/release-2026-12` (reviews start date, this file). No other feature changes.

Rules that still apply: run everything on the Neon `dev-ai` branch first, then production. Never paste a connection string into a file, chat or command line; set `DATABASE_URL` in the shell or job environment. Keep the old revisions for rollback.

## 1. Migrations

All files are in `backend/migrations/`. "Applied" status comes from DEPLOYMENT.md (2026-12-21 release); nobody re-checked the live database for this note, so confirm with the checks in section 1.3.

### 1.1 Order and status
| # | File | What it does | Live status | Safe to re-run? |
|---|---|---|---|---|
| 1 | `add_tag_search_indexes.sql` | 6 expression indexes for tag/EID search (`CREATE INDEX CONCURRENTLY IF NOT EXISTS`) | applied 2026-12-21 | Yes. Must run **outside a transaction** (psql without `-1`, no `BEGIN`) |
| 2 | `add_birth_tags.sql` | `animals.dam_id`, `birth_farm_id`, `birth_cycle_id`; `reproductive_cycles.offspring`, `birth_farm_id`, `birth_event_id` (+ unique index); `events.offspring` | applied 2026-12-21 | Yes (`IF NOT EXISTS`). Not run by startup |
| 3 | `add_cycle_source.sql` | `reproductive_cycles.source` (calving backfill marker) | applied 2026-12-21 | Yes. Startup runs the same statement |
| 4 | `add_cycle_outcome.sql` | `reproductive_cycles.closed_result`; table `reproductive_cycle_changes` | applied 2026-12-21 | Yes. Startup does the same |
| 5 | `add_animal_dam_changes.sql` | table `animal_dam_changes` (Set dam audit) | applied 2026-12-21 | Yes. Startup `create_all` does the same |
| 6 | `add_mortality_year.sql` | tables `herd_opening`, `mortality_targets` | applied 2026-12-21 | Yes. Startup `create_all` does the same |
| 7 | `add_herd_opening_stale.sql` | `herd_opening.stale` | applied 2026-12-21 | Yes. Startup does the same |
| 8 | `add_death_logging.sql` | `events.death_type`, `last_seen_healthy`, `sick_since`, `predator`, `slaughter_reason`, `logged_at`; fills `logged_at` from `created_at` for existing rows, then default `now()` | **not applied** | Yes: later runs only touch rows with no `logged_at` or legacy deaths whose `logged_at` drifted. See the note below |
| 9 | `add_death_reviews.sql` | 7 new tables: `people`, `death_reviews`, `death_review_deaths`, `death_review_treatments`, `death_review_actions`, `death_review_files`, `death_review_changes`, with indexes (3 partial unique) | **not applied** | Yes (`IF NOT EXISTS` everywhere). Startup `create_all` creates the same tables |

There are no other migration files dated after 1 Dec. The November files (`add_daily_reproductive_sync.sql`, `add_perf_indexes.sql`, `add_lifetime_calvings.sql`) were applied in earlier releases and are not part of this one.

**Note on #8.** The backend runs this file on every start (`bootstrap.py`), but do not rely on that for the first run. The first run updates every row in `events` in one statement, and the file has no `lock_timeout`. Run it by hand before deploying, at a quiet time. After that, each start re-runs it cheaply (no rows match), with a brief lock for `ALTER COLUMN ... SET DEFAULT`.

### 1.2 What to run for this release
1. **dev-ai:** run 8, then 9 (both `psql -v ON_ERROR_STOP=1 -f ...`). If dev-ai might be behind, run 1 to 7 first in the table order (all re-runnable; 1 outside a transaction).
2. Run section 1.3 checks on dev-ai, then the dry runs in section 2.
3. **Production:** take a Neon branch/snapshot of production first, then run 8, then 9. Re-run checks.

### 1.3 Checks after migrating (read-only SQL)
- `SELECT count(*) FROM events WHERE logged_at IS NULL;`: expect 0 (or only rows with no `created_at`).
- `SELECT count(*) FROM information_schema.tables WHERE table_name IN ('people','death_reviews','death_review_deaths','death_review_treatments','death_review_actions','death_review_files','death_review_changes');`: expect 7.
- `SELECT count(*) FROM death_reviews;`: expect 0. No backfill creates reviews.
- `SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;`: expect no rows (a failed `CONCURRENTLY` build would show here).

Rollback for every file: leave it in place. All changes are new nullable columns or new tables, which the previous release ignores.

## 2. Backfill scripts (after migrating; dry run, then real)
Run from `backend/` with `DATABASE_URL` set in the shell to dev-ai first, then production. None of them run startup DDL or seeding. Each one writes in one transaction and is idempotent (a second run changes nothing). Record each dry-run count before the real run.

| Order | Dry run | Real run | What it does |
|---|---|---|---|
| 1 | `python -m scripts.backfill_calvings --dry-run` | `python -m scripts.backfill_calvings` | Builds calving cycles from calves with a dam and birth date (source `BACKFILL`). Needs migration 3 |
| 2 | `python -m scripts.backfill_abortions` (dry run is the default) | `python -m scripts.backfill_abortions --apply` | Applies past abortions to cycles (closes them), logged as `BACKFILL` under an inactive "system" user. Needs migration 4 |
| 3 | `python -m scripts.recompute_dam_summaries --dry-run` | `python -m scripts.recompute_dam_summaries` | Rebuilds stored dam summaries (lifetime calvings, last calving, intervals) from live records (decision 0018). Run after 1 and 2, because they change cycles |
| 4 | `python -m scripts.herd_opening_check --year 2026` | (read-only, no real run) | Compares the rebuilt 1 Jan head with current stock; non-zero `diff` rows need a look before trusting 2026 mortality rates |
| 5 | `python -m scripts.diagnose_deaths` | (read-only) | Counts deaths with no linked animal (legacy "untagged" deaths) |

None of these have been run on any database yet. Stop and investigate if a dry run reports surprising numbers (for example more calvings created than calves with a dam).

## 3. Environment variables (backend service)
Names only; values live in the Cloud Run service configuration.

| Variable | Needed for | Status |
|---|---|---|
| `REVIEWS_START_DATE` | **New, set at deploy (step 4). Value: the production deployment date**, `YYYY-MM-DD` in EAT (owner decision 2026-12-23). Go-live date for death reviews. Deaths logged before it get no automatic review, show "not reviewed (pre-review)" and never count as overdue. Unset or not a valid date: reviews are switched off (logged as an error), so nothing floods the dashboard | not set |
| `GCS_BUCKET_NAME` | Animal photos, and now death review evidence (photos, vet/lab PDFs under `death-reviews/`). Without it uploads return 503 | set to the private photo bucket in an earlier release (DEPLOYMENT.md). The runtime service account needs to create, read (signed URLs) and delete objects; same permissions as photos |
| `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS` | Backend basics | unchanged |
| `TEMP_TAG_MAX_DAYS` (default 45), `ABORTION_RETAG_DAYS` (default 30) | Birth temp tags | optional, unchanged |
| `INTERNAL_JOB_AUDIENCE`, `INTERNAL_JOB_SERVICE_ACCOUNTS` | 1 Jan close-year job (Cloud Scheduler, 00:30 EAT on 1 Jan) | **Configured in this release (owner decision 2026-12-23): the job runs every 1 January at 00:30 EAT.** Set both at deploy step 5 with the scheduler job (DEPLOYMENT.md, "Scheduled job: close-year"). Must be in place before 1 Jan 2027; fallback if it fails that night: save the 2027 1 Jan head by hand (admin Rebuild) |
| `REACT_APP_BACKEND_URL` (frontend, build time) | Frontend API base | unchanged |

## 4. Deploy order
1. Merge and push `main` (owner).
2. Migrations 8 and 9 on dev-ai, then checks, then backfill dry runs on dev-ai.
3. Production snapshot, then migrations 8 and 9 on production, then checks.
4. Set `REVIEWS_START_DATE` on the backend service to **today's date in EAT** (the deployment date, `YYYY-MM-DD`), and confirm `GCS_BUCKET_NAME`. If the deploy slips past midnight EAT, use the date it actually goes live.
5. Close-year job (owner runs the gcloud commands in DEPLOYMENT.md, "Scheduled job: close-year", steps 1-3): create the `shamba-scheduler` service account, set `INTERNAL_JOB_AUDIENCE` (the backend's Cloud Run URL, no trailing slash) and `INTERNAL_JOB_SERVICE_ACCOUNTS` (that account's email) on the backend, and create the job `shamba-close-year` with schedule `30 0 1 1 *`, time zone `Africa/Dar_es_Salaam` (00:30 EAT every 1 January). Steps 4 and 5 can go in the same `--update-env-vars` call.
6. Deploy the **backend** (startup re-runs the additive DDL, which is a no-op after step 3). Wait until it serves 100%.
7. Deploy the **frontend**. It calls new routes (`/api/deaths*`, `/api/death-reviews*`, `/api/people`) that the old backend does not have.
8. Backfills (section 2), real runs, at a quiet time.
9. Smoke tests (section 5).
10. Record the release in DEPLOYMENT.md (commit, revisions, migrations, backfill counts, what was not checked).

Rollback: route traffic back to `shamba-backend-3c4e5de` and `srcstock-3c4e5de` (frontend first, then backend). Leave the migrations in place. Reviews written meanwhile stay in their tables, unused.

## 5. Smoke-test checklist (production, after deploy)
Use a test animal or a death you will keep. Note anything you skip.

Basics
- [ ] The API's OpenAPI page and the frontend load; log in as admin and as a viewer.
- [ ] Dashboard loads. "Reviews due 0" and "Overdue 0" show, and there is no overdue banner (older deaths are pre-review).

Death logging (decision 0019)
- [ ] Daily log: add a death for a tagged animal with "How did it die?". It saves, stock drops by 1 and the animal shows dead.
- [ ] A death without a tag, or for a dead animal, is refused with a clear message.
- [ ] Animal page "Record death" works.

Death records
- [ ] Reports → Death records lists the new death. Older deaths show "not reviewed (pre-review)". Export CSV and Excel open; tags keep leading zeros.
- [ ] Mortality dashboard numbers open the matching death list, with the same head count.

Death reviews (decision 0020)
- [ ] The new death has a pending review due 3 days after logging (Death reviews → Pending; death record shows it).
- [ ] Settings → People: add a staff member and a vet.
- [ ] Open the review: the treatment section prefills from the farm health log (if any group treatment covers it); save draft; Submit is refused until confirmed cause, cause group and preventable are set; submit. It shows locked and Submitted.
- [ ] Edit the submitted review: refused without a reason, saved with one, and the change history shows it.
- [ ] Add an action, mark it done, check the closed date.
- [ ] Upload a photo or PDF, open its link, delete it.
- [ ] Mortality report: the confirmed cause now appears for that death.
- [ ] Undo protection: deleting that death's event is refused while the review exists. Do this only on a test death: delete the review (with a reason), then the event.
- [ ] Group review: tick two deaths in Death records, then "Start group review". One review covers both.
- [ ] Breeding tab of a dam with a stillbirth or abortion: "Review this loss" opens a review.

Family / productivity (decision 0018)
- [ ] A dam's Family tab shows This year / Lifetime figures after the dam-summary rebuild.

Close-year job (decision 0017)
- [ ] `gcloud scheduler jobs describe shamba-close-year` shows schedule `30 0 1 1 *`, time zone `Africa/Dar_es_Salaam`, and the backend URL ending `/api/internal/herd-opening/close-year`.
- [ ] Force one run (`gcloud scheduler jobs run shamba-close-year ...`). The backend log shows `close-year job by shamba-scheduler@...` and status `saved` or `already_saved`. A 503 means the two variables are missing; 401/403 means the audience or account email is wrong. Note: a run in December acts on **2026** (the current EAT year): it answers `already_saved` if the 2026 1 Jan rows exist, otherwise it saves them from today's data. If you do not want that, check the 2026 rows first (Herd opening page) or skip the forced run and only check the configuration.
- [ ] On 1 Jan 2027, after 00:30 EAT: the job's last run succeeded and the 2027 1 Jan head is saved.

After 3 days
- [ ] Any unreviewed post-go-live death shows as Overdue (red count and admin banner).

## 6. Not verified before this release
- Migrations 8 and 9 were never run on PostgreSQL (SQLite tests and generated DDL only). dev-ai first is the check.
- The backfill and check scripts were never run on real data.
- Cloud Storage upload, signed links and delete for review files were not exercised.
- The new screens were not checked in a browser, only by build and unit tests.
- The close-year job has never run against production; its configuration is done at deploy step 5 and checked in section 5.
