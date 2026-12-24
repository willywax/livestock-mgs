# ShambaManager — Project Context (handoff file)

> Working-branch update 2026-12-24: `feat/mortality-analytics` (from `main` at `36e7532`, not committed, pushed or deployed) adds decision 0021: `GET /api/reports/mortality/analytics` (every Mortality page figure built from the death list rows, each bucket with its `/api/deaths` drill-down filters), new additive death-list filters, sudden-death cluster alerts in a new `mortality_alerts` table (checked on every death save and by a nightly `POST /api/internal/mortality-alerts/scan`, admin acknowledges with a note, red Dashboard alert), and the Mortality page tabs. Migration `backend/migrations/add_mortality_alerts.sql` not yet applied anywhere; the scan Scheduler job is not created.

> Working-branch update 2026-12-23: `feat/death-review` is based on `main` at `ebed205` (death logging + death records + live dam productivity, decisions 0018-0019; not pushed or deployed). It adds death reviews (decision 0020, roadmap R22): an automatic PENDING review per dead animal due 3 days after logging, an admin review form with submit/lock and a reasoned change log, group and stillbirth/abortion reviews, follow-up actions, evidence files in Cloud Storage, Settings → People, Dashboard due/overdue counts, and reports that use the submitted confirmed cause. Seven new tables (`backend/migrations/add_death_reviews.sql`, also created by `create_all`); nothing existing changes. Not yet applied to `dev-ai` or production, and not deployed.

> Working-branch update 2026-12-22: `fix/family-productivity` is based on `main` at `a49312b`. Shared live dam productivity, transactional summary refreshes, year/lifetime Family columns and `scripts.recompute_dam_summaries --dry-run` are implemented with no schema changes. See [diagnosis and write-path audit](FAMILY_PRODUCTIVITY.md) and decision 0018. This branch has not been deployed or repaired a live database; the deployment note below remains the live release.

> Deployment update 2026-12-21: application commit `3c4e5de` is on `origin/main` and live on both Cloud Run services in `elitagroup`, `us-central1`, with all seven December SQL migrations applied. See [DEPLOYMENT.md](DEPLOYMENT.md) for verification and rollback. The refresh snapshot below predates this deployment.

Refreshed 2026-12-21 by `/update-context` on branch `docs/dec-2026` at `697ce8f` (the code is identical to `main` = `feat/mortality` = `cd3cda6`). All 14 sections were re-checked against the repo. Deployment and database state were not inspected (Unverified). Earlier releases recorded in `docs/DEPLOYMENT.md`: `9e88f27` (2026-11-10, daily-log reproductive sync), `8fcc4ca` (2026-11-21, lifetime calvings and reports router) and later report releases; none of the December 2026 branches is recorded as deployed.

## 1. How to use this file
This is a standalone briefing on the ShambaManager repo (folder name `livestock-mgs`). You (the AI reading it) cannot see the code. Use it to understand the project and to write accurate prompts for Claude Code, which can see the repo.
If a prompt depends on a file's real contents (a function body, a schema, exact line numbers), do not guess: ask the user to paste that file or part of it. Anything marked "Unverified" was inferred, not confirmed by code or a command.
Line numbers drift quickly; treat them as hints and have Claude Code re-locate them.

## 2. Snapshot
- Project: ShambaManager (a.k.a. SRC stock; repo folder `livestock-mgs`).
- Purpose: multi-location livestock stock and farm-operations app for a ranching business in Tanzania. Livestock are tracked mainly as COUNTS per location + species + category, driven by daily-log events; an individual-animal register, births with offspring tags, reproduction tracking (cycles with one result each), family links, farm-health scheduling and calendar-year reporting (mortality, calving rate) sit alongside.
- Users (roles): `admin`, `data_entry` (office staff entering logs), `viewer` (read-only). Login is by phone number + password (JWT).
- Status: actively developed and in use; current live state Unverified.
- Last updated: 2026-12-21.
- Branch/commit: `docs/dec-2026` at `697ce8f` (one docs-only commit on top of `cd3cda6`). Working tree clean. Local `main`, `feat/mortality` and the docs branch's base are all `cd3cda6`; `main` is 10 commits ahead of `origin/main` and the docs branch 11 (nothing pushed by Claude; push state otherwise Unverified).
- The December 2026 work is a straight line of branches, each containing the previous: `fix/tag-search` (b8d31f4) -> `feat/birth-tags` (4857977) -> `feat/calving` (6a64e8f) -> `feat/cycle-outcome` (4e36ce7) -> `feat/family-tab` (025247a, e00e170) -> `feat/mortality` (871e68b, 7b8d98b, 1305757, cd3cda6). Summary per branch in `CHANGELOG.md` at the repo root.
- Older local branches (`ft/*`, `ft-edit-event`, `ft-schedule`, `new-ft`, `feat/lifetime-calvings`, `fix/calving-report`) and remote `origin/fx-changes` were not re-inspected (Unverified whether they hold unmerged work).

## 3. Tech stack
| Layer | Technology (versions from `backend/requirements.txt`, `frontend/package.json`) |
|---|---|
| Backend language | Python (Dockerfile uses 3.11-slim; local `.venv` runs 3.13 and the tests pass) |
| Backend framework | FastAPI 0.110.1, uvicorn 0.25.0, Pydantic 2.12.5 |
| ORM / DB driver | SQLAlchemy 2.0.46 async, asyncpg 0.31.0 |
| Database | PostgreSQL on Neon (production, plus a Neon `dev-ai` branch for safe work). Historical PRD said SQLite; the code targets Postgres |
| Auth libs | python-jose 3.5.0 (JWT HS256, 24h), passlib + bcrypt 3.2.2; google-auth 2.49.0.dev0 verifies the Cloud Scheduler OIDC token for the close-year job (`backend/internal_auth.py`) |
| Frontend | React 19, react-router-dom 7, CRA 5 (react-scripts 5.0.1) with CRACO 7, Tailwind 3.4, Radix/shadcn-style components, Axios 1.8, Recharts 3, Sonner 2; JSX (no TypeScript) |
| Package managers | pip (backend); `yarn.lock` committed for frontend, `npm start` / `npm run build` / `npm test` are the scripts |
| Hosting | Google Cloud Run, two services (API container, Nginx-served React build), images via Cloud Build. Checked-in region `us-central1`; intended target `africa-south1` (Unverified which is live) |
| CI/CD | None (no `.github/`, no pipeline files) |
| Migrations | No Alembic setup. Startup DDL in `backend/bootstrap.py` plus hand-run additive SQL files in `backend/migrations/` |
| Test deps | Backend: `pytest` 9.0.2, `pytest-asyncio` 1.4.1, `aiosqlite`, `httpx`. Frontend: Jest through CRACO with `react-dom` `act` (no `@testing-library/react`). Optional `google-cloud-storage` (lazy import, photos; env `GCS_BUCKET_NAME`) |

## 4. Repo structure
```
livestock-mgs/
  CLAUDE.md                 project instructions for Claude Code (commands, safe DB workflow, never-list, definition of done)
  CHANGELOG.md              one entry per branch (added 2026-12-21)
  docker-compose.test.yml   throwaway PostgreSQL for tests (loopback port 5433; not verified)
  README.md                 placeholder only
  README_DEPLOY_GCP.md      Cloud Run deploy notes (region and one frontend command out of date)
  backend/
    server.py               app wiring only (CORS, startup/shutdown, router registration; decision 0012)
    bootstrap.py            startup: create_all + additive DDL + seeds
    routers/                35 endpoint modules + __init__.py (ROUTERS order matters); 171 /api routes in total (2026-12-24)
    reports_router.py       read-only /api/reports/{calving,reproductive-status,abortions}
    services/               shared logic: stock, stock_snapshot, animal_sync, births, tag_search, calving, dam_resolution,
                            cycle_outcome, abortion_backfill, family, reproduction, transitions, mortality,
                            mortality_analytics, mortality_breakdowns, mortality_alerts, death_context, herd_opening, common, seed (module map: docs/context/backend-map.md)
    models/                 SQLAlchemy models and enums by domain (package)
    schemas/                Pydantic request/response models by domain (package)
    internal_auth.py        Google OIDC check for the internal close-year job
    database.py, auth.py, seed_data.py, requirements.txt, Dockerfile
    migrations/             hand-run additive SQL: add_perf_indexes, add_daily_reproductive_sync, add_lifetime_calvings,
                            add_tag_search_indexes, add_birth_tags, add_cycle_source, add_cycle_outcome,
                            add_animal_dam_changes, add_mortality_year, add_herd_opening_stale, add_death_logging, add_death_reviews, add_mortality_alerts (+ backfill_daily_event_links.py)
    scripts/                backfill_calvings, backfill_abortions (dry run by default), bench_mortality_report, herd_opening_check
    tests/                  conftest.py + 22 offline SQLite modules (334 tests) + 3 live-HTTP modules excluded by collect_ignore
  frontend/
    src/App.js              all routes; src/index.js entry
    src/pages/              Dashboard, Locations, LocationDetail, Animals, AnimalDetail, ToTag, TransitionQueue, RepeatBreeders,
                            Reconciliation, Reproduction, ReproductiveStatusBoard, CloseCycles, MortalityDashboard, FarmHealth,
                            DailyLogs, DailyLogDetail, NewDailyLog, OpeningBalances, Reports, Users, Settings, Login
    src/components/         Layout, SidebarNavigation, EventForm, AnimalTagPicker, AnimalTags, BirthOffspringRows, CycleResult,
                            FamilyTab, DailyLogTimeline, DateRangePicker, ReproductionDialogs, ReproductiveEventDialog,
                            ReportTabs (unused), ui/ (shadcn-style primitives)
    src/context/AuthContext.js   session/role state
    src/lib/                api.js (Axios wrapper), useTagSearch.js, animalSearch.js, registerCoverage.js, utils.js
    11 jest test files (components, pages and lib)
    craco.config.js, tailwind.config.js, nginx.conf, Dockerfile, cloudbuild.yaml
  memory/PRD.md             historical product requirements (partly stale; validate against code)
  docs/                     ARCHITECTURE, DATA_MODEL, DEPLOYMENT, DOMAIN, KNOWN_ISSUES, ROADMAP, DAILY_REPRODUCTIVE_SYNC,
                            birth-tags.md, decisions/ (0001-0017), PROJECT_CONTEXT.md (this file)
  docs/context/             detailed references: architecture, data-model, api, backend-map, integration, codemap, glossary
  .claude/                  settings.json (+ settings-old.json, previous version), hooks/, rules/, agents/, skills/
  backend_test.py, backend_test_results.json, test_result.md, commands.txt, design_guidelines.json
                            legacy/ad-hoc root files (not part of the app)
```
Omitted: `.venv`, `node_modules`, `frontend/build`, caches, `.git`, `.vscode/` (git-ignored, local environment). Local DB/log files may exist; do not read them.

## 5. Architecture
**Request flow:** React pages -> `frontend/src/lib/api.js` (Axios, attaches the JWT, redirects to login on 401) -> FastAPI routers in `backend/routers/` (prefix `/api`) -> Pydantic schemas -> services -> `AsyncSession` -> PostgreSQL. Dependency direction `routers -> services -> models`; routers never import each other (decision 0012).

**Key flows**
1. Daily log: one location + date container with events. Creating a log validates stock, creates events and adjusts `stock_levels` in ONE commit.
2. Event edit: reverse the old event's stock effect, apply the new one. Event delete: reverse stock and remove the event.
3. Stock: opening balances + events are the history; `stock_levels` is a projection a recompute endpoint can rebuild. The Animal register is separate from aggregate stock.
4. Births (`feat/birth-tags`, `backend/services/births.py`): every birth, from any entry path (daily log, Reproduction page, cycles, reproductive events, `POST /api/births`, register, CSV), needs a dam and one row per offspring (live or stillbirth, sex, real tag or temporary tag). It is saved in the event's own transaction: one reproductive cycle, one Animal row per live offspring, dam totals. Count-only births are refused. Animals > To tag lists temporary tags (red after 45 days) and untagged abortions waiting for a dam tag.
5. Tag search (`backend/services/tag_search.py`): one tiered search (exact, then suffix, then prefix, over primary tags and active identifiers) shared by the register, pickers, dam resolution and identifier lookup.
6. Event-to-register sync (decision 0009): non-birth daily-log events update matching `animals` rows (status, location, category) best-effort after the stock commit; `EventResponse.sync_warnings` reports skipped tags.
7. Reproduction: `reproductive_cycles` (each with one derived result: Calved, Aborted, Open, Unknown, In progress; decision 0014), `reproductive_events`, `bull_assignments`, `bcs_records`. Abortions close the dam's open cycle in the same commit; admins close old cycles on `/reproduction/close-cycles`; every result change is audited in `reproductive_cycle_changes`. Calving report and calving rate read cycles only (decision 0013).
8. Animal profile `/animals/:id`: tabs Overview, Family (dam, siblings, offspring per calving, weaned %, offspring sales; admin Set dam audited in `animal_dam_changes`; decision 0015), Breeding, Health, Timeline. Photos in GCS (paths only).
9. Mortality (decisions 0016-0017): calendar-year at risk, rate, projection, targets, calf loss and insights on `GET /api/reports/mortality`; head on 1 Jan saved in `herd_opening` by a Cloud Scheduler job (`POST /api/internal/herd-opening/close-year`, Google OIDC) or an admin rebuild; reports never write; back-dated changes mark a year stale. The dashboard UI does not show most of the calendar-year fields yet (R16). Since decision 0021 the Mortality page has tabs (Overview, Causes, Age, Illness & treatment, Prevention, Discipline, Deaths list) fed by `GET /api/reports/mortality/analytics`, and sudden-death clusters (2+ head, same farm and species, within 7 days) open `mortality_alerts` rows.
10. Category transitions (decision 0010): rules + audit tables; queue page `/animals/transitions`; first calving moves a heifer to Koo. Transitions move stock directly and write no event.
11. Identity, reconciliation, sales: `animal_identifiers`, `reconciliation_sessions/entries` (`/reconciliation`, PD-test import), `customers` and `sale_details`.
12. Startup: `bootstrap.py` runs `create_all`, nullable `ADD COLUMN IF NOT EXISTS` additions and seeds. Starting the backend therefore writes to whatever `DATABASE_URL` points at. Some columns (the birth-tags ones) come only from `backend/migrations/add_birth_tags.sql`, not startup.

**External integrations:** Google Cloud Storage (photos) and Cloud Scheduler (close-year job). The Herd Tag Registry integration was removed 2026-11-08 (`docs/decisions/0007-remove-registry-integration.md`); table `registry_sync_outbox` and column `animals.registry_tag_id` remain as inert legacy data.

**Auth and roles**
- JWT bearer (HS256, 24h) from `/api/auth/login`. `require_roles(...)` in `backend/auth.py`; roles `admin`, `data_entry`, `viewer`. Per-route truth: `docs/context/api.md`.
- Every business endpoint requires a JWT; public: health, login, three CSV templates. The internal close-year route uses Google OIDC instead of a JWT.
- Frontend route guards are UI-only; backend enforcement is what counts.

**Frontend routes** (`frontend/src/App.js`): `/login`, `/`, `/locations`, `/locations/:id`, `/animals`, `/animals/repeat-breeders`, `/animals/transitions`, `/animals/to-tag`, `/animals/:id`, `/reproduction`, `/reproduction/status`, `/reproduction/close-cycles` (admin), `/farm-health`, `/daily-logs`, `/daily-logs/new`, `/daily-logs/:id`, `/opening-balances`, `/reports`, `/reports/mortality`, `/deaths`, `/deaths/:id`, `/death-reviews`, `/death-reviews/:id`, `/reconciliation`, `/admin/users`, `/settings`; redirects `/repeat-breeders`, `/mortality`, `/users`; `*` -> `/`. Sidebar links `/stock`, `/reports/sales`, `/customers` have no route.

## 6. Data model
41 tables in the `backend/models/` package (columns in `docs/context/data-model.md`): `users`, `locations`, `categories`, `opening_balances`, `daily_logs`, `diseases`, `events`, `stock_levels`, `animals`, `animal_identifiers`, `animal_location_history`, `animal_photos`, `animal_notes`, `animal_dam_changes`, `category_transition_rules`, `category_transitions`, `event_animal_links`, `health_intervals`, `farm_health_events`, `vaccine_types`, `bull_assignments`, `reproductive_cycles`, `reproductive_cycle_changes`, `reproductive_events`, `bcs_records`, `reconciliation_sessions`, `reconciliation_entries`, `customers`, `sale_details`, `death_causes`, `mortality_thresholds`, `herd_opening`, `mortality_targets`, `people`, `death_reviews`, `death_review_deaths`, `death_review_treatments`, `death_review_actions`, `death_review_files`, `death_review_changes`, `mortality_alerts` (plus the legacy `registry_sync_outbox` in the database without a model: inert, never drop).

Added in December 2026 (all additive; table in `docs/DATA_MODEL.md`): `animals.dam_id`, `birth_farm_id`, `birth_cycle_id`; `reproductive_cycles.offspring` (JSON), `birth_farm_id`, `birth_event_id`, `source`, `closed_result`; `events.offspring` (JSON); `herd_opening.stale`; new tables `reproductive_cycle_changes`, `animal_dam_changes`, `herd_opening`, `mortality_targets`; tag-search expression indexes.

Relationships (summary): a DailyLog belongs to a Location and has many Events; Events, OpeningBalances and StockLevels reference Location + Category + species; Animals reference Location + Category, optionally a dam (`dam_id`), birth farm and birth cycle; a ReproductiveCycle belongs to a female Animal and may link a birth Event and offspring; audit tables reference cycles/animals and users.

Enums (native PostgreSQL enums; API values lowercase, database stores the uppercase member NAMES): UserRole, EventType (incl. PD_TEST, SERVICE), SpeciesType {cattle,sheep,goat}, AnimalStatus, AnimalSex, HealthEventType, ServiceType, PDResult, ReproductiveCycleStatus, CalvingOutcome, AbortionStage, NoteType, ReproductiveEventType, AnimalIdentifierType, CustomerType, TransitionTriggerType and others; exact members in `backend/models/enums.py`.

Rules that must always hold
- Stock is per Location + Species + Category; `stock_levels` = opening balance + applied events (recompute is the repair path). Category transitions are the one direct writer besides events.
- Event create/edit/delete adjust stock symmetrically, in the same transaction as the event write. Births and abortion cycle closes commit with the event.
- Transfer and category change move counts atomically.
- Negative stock is blocked for non-admins (admin override per PRD; Unverified exact enforcement). A locked daily log should not accept changes (Unverified exact paths).
- `animals.registry_tag_id` is inert legacy data: never write it, never drop it.
- Schema policy: nullable `ADD COLUMN IF NOT EXISTS` and reviewed new tables only. Never drop, rename, retype or tighten. `create_all` does NOT migrate existing tables, enum members, indexes or constraints.

## 7. Business rules and glossary
Domain: counts-based inventory for cattle, sheep and goats across several farms; categories in Swahili. Event types: birth, death, sold, missing, gift in/out, bought, transfer, category change, abortion (early/mid/late), weaning, plus non-stock PD test and service. Farm health: dipping, deworming, vaccination with configurable intervals. Chemical rotation and notifications are NOT implemented. Full rules: `docs/DOMAIN.md`.
- Reporting year = calendar year (1 Jan-31 Dec, resets each year); year to date compares with the same day last year.
- Mortality rate = deaths ÷ at risk × 100; at risk = head on 1 Jan + inflows (births, purchases, gifts in, transfers in, category moves in) to date.
- Calving rate = calves born 1 Jan to date ÷ Koo + Mitamba females at breeding age (cattle 24 months, sheep/goats 18) on 1 Jan.
- Births need a dam and a tag (or temporary tag) per live offspring; temp tags red after 45 days; all species.
- Weaned = registered calf alive at 7 months or that left the herd at 7 months or older. Sire is "Not recorded".

| Term | Meaning in this code |
|---|---|
| Koo | Breeding females: cows (cattle), does/ewes |
| Mitamba | Heifers (label reused for small stock) |
| Achishwa | Weaners (Dume/Jike) |
| Ndama | Calves; Ndama Dume = bull calves, Ndama Jike = heifer calves |
| Vichinda | Kids/lambs, Dume/Jike |
| Maksai | Steers / castrated males |
| Dume Mbegu | Breeding males |
| Dume Wadogo | Young males |
| Dume / Jike | Male / Female |
| Shamba | Farm |
| tag_number | Primary per-animal tag, unique within species/location; more IDs in `animal_identifiers` |
| Temp tag | Generated `TEMP-<farm>-<date>-NNN` for an untagged newborn |
| Transition chain | Ndama/Vichinda -> Achishwa (7 months) -> Dume Wadogo / Mitamba (18 months) -> Koo (first calving); editable in Settings |
| Head on 1 Jan | Herd per farm/species/category on 1 January (`herd_opening`) |

Persisted category names come from `backend/seed_data.py`: do not rename. More terms: `docs/context/glossary.md`.

## 8. Commands
Env var NAMES only: `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS`, `REACT_APP_BACKEND_URL`, `GCS_BUCKET_NAME` (optional), `REVIEWS_START_DATE` (death review go-live date; unset = reviews off), `TEMP_TAG_MAX_DAYS` (default 45), `ABORTION_RETAG_DAYS` (default 30), `INTERNAL_JOB_AUDIENCE`, `INTERNAL_JOB_SERVICE_ACCOUNTS` (close-year and mortality-alert scan jobs); frontend tooling `ENABLE_HEALTH_CHECK`, `ENABLE_VISUAL_EDITS`, `WDS_SOCKET_PORT`; container `PORT`. Obsolete and inert: `REGISTRY_*`, `INTERNAL_SYNC_AUDIENCE`, `SYNC_ALLOWED_SERVICE_ACCOUNTS`.

Safe database workflow (CLAUDE.md): tests force SQLite in memory; anything needing real PostgreSQL uses only the Neon `dev-ai` branch (its `DATABASE_URL` comes from the owner's VS Code environment; never open, print or paste it) or the Docker test DB; never production.

| Purpose | Command (from) | Status |
|---|---|---|
| Import smoke test | `python -c "import server"` (backend; dummy `DATABASE_URL`/`JWT_SECRET` in the shell) | **verified** 2026-12-24 on `feat/mortality-analytics`: exit 0, 171 `/api` routes; starts nothing, connects to nothing |
| Syntax lint | `python -m flake8 --select=E9,F63,F7,F82 .` (backend) | **verified** 2026-12-23: 0 findings. Full flake8 ~1,270 style findings, no baseline |
| Backend tests | `python -m pytest tests -q` (backend; `tests/conftest.py` forces SQLite and a test JWT secret) | **verified** 2026-12-24 on `feat/mortality-analytics`: 446 passed in ~330 s. Not valid evidence for PG enums/JSONB/locking |
| Frontend tests | `npm test -- --watchAll=false` (frontend) | **verified** 2026-12-24 on `feat/mortality-analytics`: 17 suites, 72 tests |
| Frontend build / lint | `npm run build` (frontend; CRACO includes ESLint) | **verified** 2026-12-23: compiles; 4 older `react-hooks/exhaustive-deps` warnings (DailyLogs, Dashboard, LocationDetail, OpeningBalances) |
| Test database | `docker compose -f docker-compose.test.yml up -d --wait`, later `... down -v` | not verified. Loopback 5433 |
| Backend run | `python -m uvicorn server:app --reload --port 8000` (backend) | denied for Claude; the user runs it, against `dev-ai` or the test DB only (runs DDL + seeding) |
| Migrations | `psql -f backend/migrations/<file>.sql` by the owner (tag-search indexes outside a transaction) | not run from these sessions on any shared DB; applied state Unverified |
| Backfills | `python -m scripts.backfill_calvings --dry-run`; `python -m scripts.backfill_abortions` (dry run default, `--apply`) (backend) | not run on any database |
| Live-HTTP tests | `backend/tests/test_disease_events.py`, `test_csv_import.py`, `test_dashboard_analytics.py`, root `backend_test.py` | do not run (call `REACT_APP_BACKEND_URL`; one falls back to a remote host) |
| Install | `python -m pip install -r requirements.txt`; `yarn install --frozen-lockfile` | not verified |
| Deploy | `gcloud ...` in `README_DEPLOY_GCP.md`, `frontend/cloudbuild.yaml` | not verified; only via `/release`, only when asked |

## 9. Claude Code workflow
Everything below exists in the repo. Slash commands live in `.claude/skills/<name>/SKILL.md`.

| Command | Use it when | Side effects |
|---|---|---|
| `/plan-feature <idea>` | Starting any feature or change. Clarifies, explores, writes a plan, WAITS for approval | none until approved |
| `/fix-bug <bug or K-id>` | A defect: reproduce, failing test first, fix root cause, verify, update `docs/KNOWN_ISSUES.md` | edits code/tests/docs |
| `/db-change <desc>` | Any schema change (nullable column / new table): plan, test DB check, rollback, data checks | manual only |
| `/ship-check` | Before committing/merging: runs checks, reviews the diff, checks docs; reports PASS/FAIL | read-only + runs checks |
| `/release` | Preparing a Cloud Run release: prints the commands, the user runs them | manual only; `gcloud` denied |
| `/update-docs` | After code changes: syncs `docs/` and `CLAUDE.md` with the diff | edits docs only |
| `/update-context` | Refreshes this file from the repo | manual only; edits this file only |
| `/next-improvement` | Takes the top open `docs/ROADMAP.md` item into `/plan-feature` | none until approved |

- Subagent: `reviewer` (`.claude/agents/reviewer.md`), read-only (Read/Grep/Glob + git diff/log/status/show); checks a diff against `CLAUDE.md`, `.claude/rules/`, `docs/DOMAIN.md`.
- Rules (`.claude/rules/`, path-scoped): `backend.md`, `database.md`, `frontend.md`.
- Hook (`.claude/settings.json` -> `.claude/hooks/protect-files.py`): PreToolUse on Edit/Write/NotebookEdit; blocks `.env*` (except examples), database and log files.
- Permissions (`.claude/settings.json`; previous version kept as `.claude/settings-old.json`): allow = `cd`, `head`, `tail`, `ls`, `wc`, flake8, pytest, the import smoke test, `npm run build`, `npm test -- --watchAll=false`, the test-DB compose file, read-only git (status/diff/log/show/branch/rev-parse). Deny = reading `.env`/DB/log files, `node_modules`, `.venv`, `build`, `__pycache__` and two legacy result files; editing `.env`; `gcloud`, `git push`, `git reset --hard`, `git clean`, `git checkout -- `, `git branch -D`, `rm -rf`/`rm -r`, the live-HTTP tests and `uvicorn`.
- Gitignored local overrides: `CLAUDE.local.md`, `.claude/settings.local.json`, `.vscode/`.
- Definition of done (`CLAUDE.md`): syntax lint + import smoke test for backend, `npm run build` for frontend; backend tests when touching auth/stock/events, with new tests; state what was verified only by reading code; schema via `/db-change` (test DB only); update affected docs (`docs/*`, `docs/context/*`); KNOWN_ISSUES (open items only), ROADMAP, a CHANGELOG entry per branch, decisions; run `/update-context` when stack, commands, structure or roadmap change; finish with `/ship-check`.
- Not set up: CI, a format-on-edit hook, a migration-protection hook.

## 10. Current work
Recent commits (newest first): `697ce8f` docs for the December branches (`docs/dec-2026`); `cd3cda6` faster mortality per-event loop; `1305757` read-only mortality report, stale 1 Jan rows, close-year job; `7b8d98b` calendar-year mortality analytics; `871e68b` wider Claude Code allow list; `e00e170` Family tab with audited Set dam; `025247a` strict abortion close + abortion backfill; `4e36ce7` one result per cycle, close old cycles; `6a64e8f` calving report from cycles only; `4857977` birth tags; `b8d31f4` unified tag search; `ef50445`, `39f57f1` recorded report deployments; `86c8dc4`, `b46f433` reproductive report fixes.

In progress / next owner actions:
- `feat/death-review` (uncommitted when this note was written): apply `add_death_logging.sql` and `add_death_reviews.sql` on `dev-ai` first; browser-check Death records, Death reviews, the review form, Settings → People and the dashboard strip; configure `GCS_BUCKET_NAME` for review evidence files.
- Apply the December migrations on `dev-ai`, then production: `add_tag_search_indexes.sql` (outside a transaction), `add_birth_tags.sql` (required before births work; not in startup), `add_cycle_source.sql`, `add_cycle_outcome.sql`, `add_animal_dam_changes.sql`, `add_mortality_year.sql`, `add_herd_opening_stale.sql`.
- Dry-run then run `scripts.backfill_calvings` and `scripts.backfill_abortions` on `dev-ai`.
- Configure `TEMP_TAG_MAX_DAYS`, the close-year env vars and the Cloud Scheduler job; browser-check the new screens (To tag, Close old cycles, Family tab, Calving report).
- Merge/push decisions for `docs/dec-2026` and `main` (owner).

Known issues: `docs/KNOWN_ISSUES.md`, rewritten 2026-12-21 to list open items only (cross-cutting K01, K07, K11, K14-K23, K25, K27, K28, then sections for register sync, births, reproductive status, cycle results, calving, family tab, transitions, mortality and reports). Headline themes: credential hygiene (owner must rotate once-committed credentials), stock concurrency, no PostgreSQL-backed tests, migrations not applied by startup, a service recorded only in the daily log reads as OPEN, stale 1 Jan head after back-dated edits, and most new UIs unchecked in a browser. Exact weaknesses are in that file, not here.

## 11. Roadmap
Full table: `docs/ROADMAP.md` (sizes are estimates, Unverified). Dairy is out of scope (owner decision). Open, in priority order:
1. R2 Fail-closed secret/bootstrap handling; owner rotates credentials — medium.
2. R4 PostgreSQL-backed tests (SQLite suite of 420 already exists) — medium.
3. R6 Atomic stock updates + positive-count validation — medium.
4. R8 Align deployment config; owner removes obsolete Registry env vars — small.
5. R15 Year close / lock (1 Jan opening balances, lock the past year, rebuild the 1 Jan head) — medium, needs a plan.
6. R16 Mortality dashboard UI for the calendar-year fields, stale banner, targets editor — medium, frontend only.
7. R17 Register category moves write an event — medium.
8. R18 Bulk link calves to dams — medium.
9. R19 Probable sire group — medium.
10. R20 Cycle change-history screen (API exists) — small.
11. AR-0..3 Paginated animal register (phases defined by the owner, not in the repo) — medium.
12. R21 AI Reports — designed, paused by the owner; design not in the repo.
13. R13 species-aware gestation default; R10 CI; R11 chemical rotation; R14 module break-up; R23 per-animal treatment records and death-edit audit; R24 overdue review reminders.
Done in December 2026: tag search, birth tags, calving report, cycle results, family tab, mortality year, live dam productivity, death logging and records, death reviews (R22) (see `CHANGELOG.md`).

## 12. Constraints
Never, or only with explicit owner approval:
- Deploy, run `gcloud`, push, or touch production data/credentials; run live-HTTP tests against anything unverified; send real messages.
- Print, log, commit or paste secret values or connection strings (including the `dev-ai` URL); read or edit `.env` files.
- Start the backend purely to "look around" (it runs DDL/seeding); use only `dev-ai` or the test DB.
- Drop/rename/retype/tighten columns, or edit enum classes without a PostgreSQL enum plan. Only nullable additive columns and reviewed new tables (`/db-change`).
- Reintroduce Registry/outbox/sync code, write `animals.registry_tag_id`, or drop the legacy outbox table/column.
- Rename persisted category names in `backend/seed_data.py`.
- Change auth/session code (`backend/auth.py`, `frontend/src/lib/api.js`, `frontend/src/context/AuthContext.js`), Dockerfiles, `cloudbuild.yaml` or `nginx.conf` without explicit approval.
- Touch casually: `backend/bootstrap.py`, `backend/services/stock.py`, `backend/services/animal_sync.py`, `backend/routers/daily_logs.py`, `backend/models/`, `backend/database.py`.
- Fix a bug you were not asked to fix: log it in `docs/KNOWN_ISSUES.md` instead.
Must never break: stock arithmetic and the atomic event+stock commit (births and abortion closes included); role enforcement on the backend.

## 13. How to write prompts for this repo
Structure every prompt: goal in one sentence; area (backend/frontend/both); files to read first; constraints from section 12; required checks; "plan first, wait for approval" for anything touching stock, events, births or schema.
- Start from a slash command: `/plan-feature` for features, `/fix-bug` for defects, `/db-change` for schema, `/next-improvement` for the top roadmap item, `/ship-check` to finish, `/update-docs` then `/update-context` after docs-relevant changes.
- Files to name: use `docs/context/codemap.md` and `docs/context/backend-map.md`. Common sets: stock/events -> `backend/routers/daily_logs.py`, `backend/services/stock.py`, `backend/schemas/daily_logs.py`, `frontend/src/components/EventForm.jsx`; births -> `backend/services/births.py`, `backend/routers/births.py`, `frontend/src/components/BirthOffspringRows.jsx`, `frontend/src/pages/ToTag.jsx`; tag search -> `backend/services/tag_search.py`, `frontend/src/lib/useTagSearch.js`; cycles -> `backend/services/cycle_outcome.py`, `backend/routers/cycle_outcomes.py`, `frontend/src/pages/CloseCycles.jsx`; family -> `backend/services/family.py`, `frontend/src/components/FamilyTab.jsx`; mortality -> `backend/services/mortality_analytics.py`, `backend/services/herd_opening.py`, `backend/routers/mortality.py`, `frontend/src/pages/MortalityDashboard.jsx`; auth -> `backend/auth.py`, `frontend/src/context/AuthContext.js`.
- Checks to require: flake8 (syntax set) and the import smoke test in `backend/`, `python -m pytest tests -q` (safe: SQLite only, live-HTTP modules excluded), `npm run build` and `npm test -- --watchAll=false` for frontend work, docs per the definition of done. Ask it to state which behaviours were verified only by reading code (PostgreSQL behaviour is outside the SQLite suite).
- Tell it what NOT to do: run live-HTTP tests, start the server against anything but `dev-ai`/the test DB, run `gcloud`, push, or touch `.env` files.
- Gotcha: long quoted heredocs can fail in the Bash tool; Claude Code works around it by writing a script file first.

Example prompt:
> Run /plan-feature for ROADMAP R20: show the cycle change history on the animal Breeding tab. Area: frontend (`frontend/src/pages/AnimalDetail.jsx`, `frontend/src/components/CycleResult.jsx`) using the existing `getCycleChanges` wrapper in `frontend/src/lib/api.js` and `GET /api/reproductive-cycles/{id}/changes` (see `docs/context/api.md`). No backend or schema changes. Wait for my approval of the plan. After approval: implement, add a jest test, run `npm run build` and `npm test -- --watchAll=false`, then /ship-check, and report each step as pass/fail/skipped.

## 14. Open questions / Unverified
1. Which region/environment is live (`us-central1` vs `africa-south1`); staging beyond the Neon `dev-ai` branch? Unverified.
2. Which December branches, if any, are deployed, and which migrations have been applied to `dev-ai` and to production. Unverified.
3. Whether `scripts.backfill_calvings` / `scripts.backfill_abortions` give sensible counts on real data (never run).
4. The Docker test DB (`docker-compose.test.yml`): never verified.
5. Whether `pip install -r backend/requirements.txt` and `yarn install --frozen-lockfile` work on a clean machine; `npm start` not run; `npm run build` not re-run since 2026-11-08 per CLAUDE.md.
6. PostgreSQL-specific behaviour outside the SQLite suite: enums, JSON columns, `FOR UPDATE`, the births advisory lock, negative-stock override, locked-log edits.
7. Close-year job: Cloud Run env vars and the Cloud Scheduler job are not confirmed configured; a real Google OIDC token was never verified.
8. Browser behaviour of the new screens (To tag, Close old cycles, Family tab, Calving report, birth offspring rows) and older ones: build/jest only.
9. Scope of the roadmap items named by the owner but not described in the repo: AR-0..3 phases, AI Reports design, probable sire group.
10. Whether older local branches and `origin/fx-changes` hold unmerged work or can be deleted.
11. Gestation days for sheep: 147 (status board) vs 150 (cycle results, reports) — owner to decide (K23).
12. Whether credentials once committed to git history have been rotated (assumed not).
13. Death reviews on PostgreSQL: `add_death_reviews.sql` (JSONB `signs`, partial unique indexes) and review file upload/sign/delete against Cloud Storage were never run; SQLite tests only.
