# Deployment

## Verified release: 2026-12-24 - death records, reviews and mortality analytics
- Application commit `b5e5dfc` pushed to `main`, built from a clean Git archive and deployed to `elitagroup`, `us-central1`. Backend `shamba-backend-b5e5dfc` and frontend `srcstock-b5e5dfc` each serve 100% of traffic.
- Cloud Builds succeeded: backend `45e61a2e-9d09-4955-a73f-0e566cf3e082`, frontend `abf8a3f7-b8b2-4dfd-83c8-bc3d03a8a71f`. Images tagged `b5e5dfc`.
- Fixed a release blocker found during PostgreSQL rehearsal: a semicolon inside the death-logging SQL comment broke startup's statement splitting.
- Before production migrations, created a PostgreSQL custom-format backup at `C:/Users/LENOVO/Documents/Shamba-backups/2026-12-24-b5e5dfc.dump` (304406 bytes), verified its archive listing, and successfully restored it to isolated PostgreSQL 17. This is a local logical backup, not a Neon branch snapshot.
- Applied `add_death_logging.sql`, then `add_death_reviews.sql`, then `add_mortality_alerts.sql` to production in separate transactions with lock/statement timeouts. Core event, animal, stock and cycle row counts stayed unchanged. All 41 ORM tables/columns validated; no invalid indexes or missing historical `logged_at` values; zero death reviews immediately after migration.
- First tested migrations twice against the previous release schema on isolated PostgreSQL 16, then against the restored production data on PostgreSQL 17. Repeated startup DDL succeeded on both.
- Validation: 446 offline backend tests, 72 frontend tests, import check, syntax lint and normal production build passed. Strict CI build rejected the four existing React hook warnings; the deployment-mode build succeeded with those warnings. Existing deprecation warnings remain.
- Preserved existing runtime settings; set `REVIEWS_START_DATE=2026-12-24` and the internal scheduler audience/service-account allowlist. Existing photo bucket configuration is present.
- Created `shamba-scheduler@elitagroup.iam.gserviceaccount.com` and enabled `shamba-close-year` (00:30 EAT every 1 January) and `shamba-mortality-alerts` (02:15 EAT daily) in `us-central1`. Scheduled jobs were not force-run during release.
- Live checks: frontend HTML, main JavaScript and API OpenAPI returned HTTP 200. New routes and frontend bundle markers are present; unauthenticated feature reads return 403 and the internal scan returns 401. No ERROR-level entries were returned for the new backend revision at release verification.
- Historical calving/abortion backfills and dam-summary recomputation were not run. Interactive login, authenticated browser workflows and evidence uploads remain unverified.
- Rollback: route frontend to `srcstock-3c4e5de`, then backend to `shamba-backend-3c4e5de`; leave additive migrations in place. Pause the new scheduler jobs if rolling back, since the older backend lacks the mortality scan route.

## Verified release: 2026-12-21 - December livestock features
- Application commit `3c4e5de` fast-forwarded into default branch `main` and pushed to `origin`.
- Built from a clean Git archive and deployed to `elitagroup`, `us-central1`. Backend `shamba-backend-3c4e5de` and frontend `srcstock-3c4e5de` each serve 100% of traffic; runtime configuration retained.
- Successful Cloud Builds: backend `d893b9d0-3345-4df9-9106-add0f206e8e9`, frontend `0aa13cce-e660-40ef-8d20-84beef32788a`. Images tagged `3c4e5de`.
- Applied seven migrations to the live backend database: `add_tag_search_indexes.sql`, `add_birth_tags.sql`, `add_cycle_source.sql`, `add_cycle_outcome.sql`, `add_animal_dam_changes.sql`, `add_mortality_year.sql`, `add_herd_opening_stale.sql`. All 33 ORM tables and columns validated; no invalid indexes.
- First applied the migrations twice to isolated PostgreSQL 16 initialized from the previous release ORM schema. Both passes and current ORM validation succeeded. Temporary test container stopped afterward.
- Validation: 334 isolated backend tests, 48 frontend tests, syntax lint, import check, and frontend production build passed. Existing deprecation, dependency and React hook warnings remain.
- Live checks: API OpenAPI, frontend HTML and main JavaScript returned HTTP 200. New birth, cycle, family, mortality and close-year routes present; deployed JavaScript includes To tag. Authenticated browser workflows not exercised.
- Historical calving/abortion backfills were not run. Close-year scheduler and runtime settings were not configured by this release.
- Rollback traffic targets: `shamba-backend-39f57f1` and `srcstock-39f57f1`. Leave additive migrations in place.

## Verified release: 2026-12-08 - abortion and reproductive-status reports
- Default branch `main` fast-forwarded and pushed to application release commit `39f57f1`, including fixes `b46f433` and `86c8dc4` and the preceding calving-report changes.
- Built from a clean Git archive; backend `shamba-backend-39f57f1` and frontend `srcstock-39f57f1` serve 100% of traffic in `elitagroup`, `us-central1`. Runtime configuration retained.
- Successful Cloud Builds: backend `a93af3b0-c080-4efb-b350-3a9f8eda2c14`, frontend `9cb2b7e2-3fbf-45b7-b379-c4a08f9b6306`. Images tagged `39f57f1`.
- No new migrations required: models, startup DDL, and migration files are unchanged from deployed `db6f624`; the existing migrations were applied earlier today.
- Validation: 255 isolated backend tests, 35 frontend tests, syntax lint, import check, and frontend production build passed. Existing deprecation and React hook warnings remain.
- Before deployment, the new reproductive-status report ran successfully against live PostgreSQL in a READ ONLY transaction, rolled back afterward, for Nyigoti, Sirori, and Buhemba.
- Live checks: API OpenAPI exposes status_source and abortion count fields; frontend HTML and main JavaScript return HTTP 200; deployed bundle includes OVERDUE. Authenticated browser workflows remain unverified.
- Rollback traffic targets: `shamba-backend-db6f624` and `srcstock-db6f624`.

## Verified release: 2026-12-08 - calving report fixes
- Application commit `db6f624` built from a clean Git archive and deployed to `elitagroup`, `us-central1`.
- Backend `shamba-backend-db6f624` and frontend `srcstock-db6f624` serve 100% of traffic. Runtime configuration retained; images tagged `db6f624`.
- Successful Cloud Builds: backend `329dfbf6-cd7f-4946-a9d4-b5ae716acafc`, frontend `9febdc1f-84e5-467a-b6fd-07accec8a5c9`.
- Reran `add_daily_reproductive_sync.sql`, `add_perf_indexes.sql`, and `add_lifetime_calvings.sql` against the live backend database. All succeeded; zero uninitialized lifetime counters and zero invalid indexes. No historical event-link backfill ran.
- Validation: import smoke check, syntax lint, 249 isolated backend tests, 35 frontend tests, and frontend production build passed. Existing deprecation and React hook warnings remain.
- Live checks: API OpenAPI, frontend HTML, and main JavaScript asset returned HTTP 200; calving-report route present. Authenticated browser workflows were not exercised.
- Rollback traffic targets: `shamba-backend-984f42d` and `srcstock-984f42d`. Leave additive schema and counters in place.

## Verified release: 2026-11-21 - modular backend, family links and Reports catalog
- Application commit `984f42d` pushed to `main`; built from a clean Git archive and deployed to `elitagroup`, `us-central1`.
- Backend `shamba-backend-984f42d` and frontend `srcstock-984f42d` serve 100% of traffic. Runtime configuration retained.
- Successful Cloud Builds: backend `8ebcc73d-478e-4f78-80b2-b137beb2e0c6`, frontend `ea24c31d-a7d0-4fbb-8864-183bcccf3f53`. Images tagged `984f42d`.
- Reran `add_daily_reproductive_sync.sql`, `add_perf_indexes.sql` and `add_lifetime_calvings.sql` successfully. Lifetime counter backfill updated zero rows; no uninitialized counters or invalid indexes. No new schema columns were required. Historical event-link backfill was not run.
- Checks passed: 246 backend tests, 35 frontend tests, import smoke check, syntax lint and production build (existing warnings only). Updated the sidebar test to use the new Breeding label. All 133 existing API operations preserved.
- Read-only production checks passed for all 29 ORM tables and the batched mother lookup. Local PostgreSQL startup validation was unavailable because Docker was stopped; deployment startup succeeded.
- Live OpenAPI includes mother_animal_id and offspring; unauthenticated animal access returns HTTP 403. Reports page and bundle `main.53c2d8bb.js` return HTTP 200; bundle includes the Reports catalog, Run Report, Breeding and family links. Interactive login and browser workflows were not exercised.
- Frontend deployment initially encountered a temporary DNS failure; retry succeeded.
- Rollback traffic targets: `shamba-backend-8fcc4ca` and `srcstock-8fcc4ca`. Keep the additive schema in place.

## Verified release: 2026-11-21 - reports, reproduction KPIs and lifetime calvings
- Application commit `8fcc4ca` pushed to `main` and deployed from a clean Git archive to `elitagroup`, `us-central1`.
- Backend `shamba-backend-8fcc4ca` and frontend `srcstock-8fcc4ca` are Ready and serve 100% of traffic. Existing runtime configuration and identities retained.
- Cloud Builds succeeded: backend `10d0c208-a0f1-42f8-aa52-e789c4483cd4`, frontend `7e8c87b2-81f5-4a2e-bd9f-ac7e2ba1d23c`. Images use tag `8fcc4ca`.
- Applied `backend/migrations/add_lifetime_calvings.sql` before deployment: nullable INTEGER column and NULL-only counter initialization committed successfully. All 1,603 animals initialized; zero counter mismatches and zero invalid indexes. Animal and cycle row counts remained 1,603 and 2. Total cycle-based calvings is zero (existing cycles are SERVED and ABORTED). Daily-log-only calving history is not backfilled into cycles.
- Validation: 246 self-contained backend tests, 35 frontend tests, import smoke check, syntax lint and production build passed. Existing hook/deprecation warnings remain. PostgreSQL 16 migration and repeat execution passed; repeated application startup and all 29 ORM table reads passed on a disposable database (stopped afterward).
- Production read-only validation passed for all 29 ORM tables, all three new report queries and reproduction KPI queries. Live OpenAPI exposes the new report routes, species filter and search_tags; unauthenticated report access returns HTTP 403.
- Frontend reports page and JavaScript returned HTTP 200. Published bundle `main.ed5af445.js` contains the report tabs, calving endpoint and all-tag search. Interactive login and authenticated browser workflows were not exercised.
- Rollback traffic targets: `shamba-backend-tags-20261116` and `srcstock-tags-20261116`. Leave the additive column and backfilled counters in place.

## Verified release: 2026-11-16 — all animal tag types
- Deployed the working tree based on `59a4009`, including the animal search changes, to `elitagroup`, `us-central1`.
- Backend `shamba-backend-tags-20261116` and frontend `srcstock-tags-20261116` are Ready and serve 100% of traffic. Existing runtime configuration retained.
- Cloud Builds succeeded: backend `20e09fea-f82d-4a0b-81cf-df99372ff048`, frontend `3f2f42d2-3684-401e-9b7b-33b74c83199c`. Images use tag `tags-20261116`.
- No new database migrations required: search uses existing animal and identifier fields. Existing backend startup checks ran during deployment.
- Validation: 31 backend tests, 22 frontend tests, syntax lint, import check and production frontend build passed (existing warnings only). Live OpenAPI exposes `search_tags`; frontend HTML and JavaScript returned HTTP 200 and the deployed bundle contains all-tag search. Authenticated browser searches were not exercised.
- Previous traffic revisions: `shamba-backend-9e88f27` and `srcstock-9e88f27`.

## Verified release: 2026-11-10 â€” daily-log reproduction
- Application commit `9e88f27` deployed from a clean Git archive to `elitagroup`, `us-central1`.
- Backend `shamba-backend-9e88f27` and frontend `srcstock-9e88f27` are Ready and serve 100% of traffic. Existing runtime settings and identities retained.
- Cloud Builds succeeded: backend `7f68fde9-45ce-44e5-a501-e7b963408b30`, frontend `917f5391-0669-4fda-a69f-ec225dbbd31e`.
- Migration execution `shamba-migrate-9e88f27-qhscg` succeeded before deployment: `add_daily_reproductive_sync.sql` and `add_perf_indexes.sql` applied, all 29 ORM tables readable, no invalid indexes. No historical-link backfill was run.
- Verification: Cloud Run revision health and traffic state confirmed. Local validation: 228 backend tests, 26 frontend tests, production build passed. No live-HTTP test suite or authenticated browser workflow was run.
- Rollback caveat: previous revisions are `shamba-backend-4506bf7` and `srcstock-4506bf7`, but the previous backend cannot decode newly recorded PD_TEST/SERVICE rows. After those types are used, a backend rollback must retain their enum support. Leave additive schema/journal rows intact; traffic rollback does not undo reproductive or category changes.

## Verified release: 2026-11-10
- Application commit `4506bf7` deployed from a clean Git archive to `elitagroup`, `us-central1`: reproductive status board, grouped sidebar, category transitions, and animal/form improvements.
- Backend `shamba-backend-4506bf7` and frontend `srcstock-4506bf7` each serve 100% of traffic. Existing runtime environment and identity retained. Images use tag `4506bf7`.
- Successful Cloud Builds: backend `551b1e3c-032a-4662-b8fb-64ce965c664b`, frontend `57989e29-1dc4-4b73-ad74-42a51c28966e`.
- Production migration ran before service deployment via job execution `shamba-migrate-4506bf7-2bptq`, using the backend runtime identity and environment. Startup creates the two category-transition tables and enum, then seeds rules. Repeated startup passed: all 28 ORM tables readable, 15 transition rules, and unchanged row counts in animals, events, stock_levels, reproductive_events and categories. No historical transition backfill was run.
- Local checks: 202 self-contained backend tests, 21 frontend tests, syntax lint, import/startup checks and production build passed (existing hook warnings only). PostgreSQL 16 upgrade from `816dac4` and repeated startup verified on an isolated local container, now stopped.
- Live checks: `/reproduction/status` and its JavaScript asset returned HTTP 200. Bundle includes the board and transition queue. OpenAPI exposes status-board, transition queue and transition-rule endpoints; unauthenticated board access returns HTTP 403. Interactive login and authenticated browser workflows were not tested.
- Rollback traffic targets: `shamba-backend-816dac4` and `srcstock-816dac4`. Use `gcloud run services update-traffic <service> --project elitagroup --region us-central1 --to-revisions <previous-revision>=100`. Leave the additive schema in place. Traffic rollback does not reverse category/stock transitions recorded after release.

## Verified release: 2026-11-09
- Deployed application commit `816dac4` from a clean Git archive to existing project `elitagroup`, region `us-central1`.
- Backend revision: `shamba-backend-816dac4`; frontend revision: `srcstock-816dac4`. Explicitly routed 100% of traffic to each new revision because the services retained traffic pins to `ff6314c` after deploy.
- Images: `gcr.io/elitagroup/shamba-backend:816dac4` and `gcr.io/elitagroup/srcstock:816dac4`. Existing runtime environment and secret configuration retained.
- Successful Cloud Builds: backend `a6d7688a-22e2-4c3d-a98e-39e1172cdad7`; frontend `5e0b1777-7927-4189-9382-16867f4c656d`.
- Validation: 180 self-contained backend tests, 5 frontend regression tests, import smoke test, syntax lint and production builds passed. Local PostgreSQL 16 upgrade from `ff6314c` succeeded; repeated startup succeeded and all 26 ORM tables were readable. The separate temporary PostgreSQL container was stopped afterward.
- Live checks: frontend and main JavaScript asset returned HTTP 200; API root returned its expected response. OpenAPI includes mortality, death-cause and reconciliation routes; unauthenticated mortality access returns HTTP 403. Interactive login and authenticated user workflows were not tested. External-server test suites were not part of release validation.
- Rollback traffic targets: `shamba-backend-ff6314c` and `srcstock-ff6314c`. Use `gcloud run services update-traffic <service> --project elitagroup --region us-central1 --to-revisions <previous-revision>=100`. Leave additive schema changes in place; no production data rollback was attempted.

## Verified release: 2026-11-08
- Deployed commit `57199a2` from a clean Git archive to project `elitagroup`, updating the existing services in `us-central1`.
- Backend: `shamba-backend-00022-lrx`; frontend: `srcstock-00013-srg`; both serve 100% of traffic. Previous revisions: `shamba-backend-00021-gtc` and `srcstock-00012-c58`.
- Cloud Build IDs: backend `9f01b53b-399f-45f5-bcff-98285980b415`, frontend `e34cdef0-f525-4a0b-8b09-85a579523639`; both succeeded.
- Applied the existing startup schema changes to the production database using Cloud Run job execution `shamba-release-57199a2-q87ds` before deploying. All ORM tables and columns were inspected and queried successfully. No separate Alembic migration chain exists.
- Configured private bucket `gs://elitagroup-shamba-photos` with uniform bucket access and public access prevention. Backend `GCS_BUCKET_NAME` points to it.
- Runtime service account `883901859223-compute@developer.gserviceaccount.com` has `roles/storage.objectUser` on this bucket and `roles/iam.serviceAccountTokenCreator` on itself for IAM signing. Enabled IAM Credentials and Cloud Resource Manager APIs.
- The job verified actual upload, signed-URL download and deletion using the runtime identity; its temporary object was removed.
- Validation: 101 SQLite backend tests passed, syntax lint passed, both production image builds passed, and the API and frontend custom domains returned HTTP 200. Interactive login/browser workflows and concurrent reproduction writes were not tested.
- The frontend JavaScript asset downloaded successfully (HTTP 200, 1,426,742 bytes). The local connection was slow; a separate curl request with a 30-second limit timed out partway through.

The older source-only notes below predate this verified release.

Source: README_DEPLOY_GCP.md, backend/Dockerfile, frontend/Dockerfile, frontend/cloudbuild.yaml, frontend/nginx.conf. Live state is Unverified: nothing was inspected or run. There is no CI/CD; every release is manual.

## Environments
- One production environment is documented (Unverified: no staging). Two Cloud Run services: `shamba-backend` (FastAPI, container port from `PORT`, default 8080) and `srcstock` (Nginx serving the React build). Database: PostgreSQL on Neon.
- Checked-in region is `us-central1`; the owner's target is `africa-south1`. Confirm before any deploy (KNOWN_ISSUES K11).
- Local/test: backend on port 8000, throwaway DB via `docker-compose.test.yml` (port 5433, loopback, not verified).

## Environment variable NAMES (never values)
- Backend: `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS`, `PORT`; for the close-year job (decision 0017) `INTERNAL_JOB_AUDIENCE` (the backend's Cloud Run URL) and `INTERNAL_JOB_SERVICE_ACCOUNTS` (the scheduler's service-account email). Without them `/api/internal/herd-opening/close-year` answers 503.
- Obsolete (inert, safe to remove from Cloud Run): `REGISTRY_BASE_URL`, `REGISTRY_AUDIENCE`, `REGISTRY_DEATH_STATUS`, `REGISTRY_SOLD_STATUS`, `INTERNAL_SYNC_AUDIENCE`, `SYNC_ALLOWED_SERVICE_ACCOUNTS`. Delete any Cloud Scheduler job that called `/api/internal/sync/drain` (route no longer exists).
- Frontend (build-time): `REACT_APP_BACKEND_URL`; dev tooling `ENABLE_HEALTH_CHECK`, `ENABLE_VISUAL_EDITS`, `WDS_SOCKET_PORT`.
- Backend loads `backend/.env` locally (not committed). Prefer Cloud Run secret bindings in deployed environments (Unverified how prod is configured).

## Scheduled job: close-year (decision 0017; not created yet)
Owner runs these (Claude does not run gcloud). Replace `<project>`, `<region>` and `<backend-url>` (the backend's Cloud Run URL, no trailing slash). Region is still open (K11); Cloud Scheduler must be available there.
1. Scheduler identity: `gcloud iam service-accounts create shamba-scheduler --project <project> --display-name "Shamba Cloud Scheduler"`.
2. Backend env vars: `gcloud run services update shamba-backend --project <project> --region <region> --update-env-vars INTERNAL_JOB_AUDIENCE=<backend-url>,INTERNAL_JOB_SERVICE_ACCOUNTS=shamba-scheduler@<project>.iam.gserviceaccount.com`.
3. Job: `gcloud scheduler jobs create http shamba-close-year --project <project> --location <region> --schedule "30 0 1 1 *" --time-zone "Africa/Dar_es_Salaam" --uri "<backend-url>/api/internal/herd-opening/close-year" --http-method POST --oidc-service-account-email shamba-scheduler@<project>.iam.gserviceaccount.com --oidc-token-audience "<backend-url>" --attempt-deadline 300s --max-retry-attempts 3 --min-backoff 60s`.
4. Test it now instead of waiting for 1 January: `gcloud scheduler jobs run shamba-close-year --project <project> --location <region>`. The backend log shows `close-year job by ...`; the status is `saved` or `already_saved`. Run once on a test deployment first: a run saves the current year's 1 Jan head.
The backend accepts unauthenticated HTTP at the Cloud Run level (the frontend calls it directly), so no `roles/run.invoker` binding is needed; the app checks the token. If the service is ever made private, also grant the scheduler account `roles/run.invoker` on it.

## Scheduled job: mortality alert scan (decision 0021; not created yet)
Uses the same scheduler identity and backend env vars as close-year (steps 1-2 above). Owner runs:
`gcloud scheduler jobs create http shamba-mortality-alerts --project <project> --location <region> --schedule "15 2 * * *" --time-zone "Africa/Dar_es_Salaam" --uri "<backend-url>/api/internal/mortality-alerts/scan" --http-method POST --oidc-service-account-email shamba-scheduler@<project>.iam.gserviceaccount.com --oidc-token-audience "<backend-url>" --attempt-deadline 300s --max-retry-attempts 3 --min-backoff 60s`.
Test with `gcloud scheduler jobs run shamba-mortality-alerts ...`; the log shows `mortality-alert scan by ...`. Retries are harmless (deaths already in an alert are skipped). Without the job, alerts still open on every death save; the scan only adds back-dated and pre-release deaths.

## Release steps (manual; run only via `/release`, when asked)
1. On a clean branch: import smoke test, syntax lint and `npm run build` all pass (`/ship-check`). No automated backend tests exist.
2. Backend (from `backend/`): `gcloud builds submit --tag <image> .` then `gcloud run deploy shamba-backend --image <image> --platform managed --region <confirmed region>`; bind env/secrets by name.
3. Frontend (from `frontend/`): `gcloud builds submit --config cloudbuild.yaml .` then `gcloud run deploy srcstock --image <image> ...`. `REACT_APP_BACKEND_URL` is a build arg in cloudbuild.yaml.
4. Schema changes: backend startup applies DDL on boot, so deploy only after `/db-change` review.
5. Smoke test login and one read after deploy.

## Rollback (Unverified, standard Cloud Run behaviour)
Shift traffic to the previous revision (`gcloud run services update-traffic <service> --to-revisions <prev>=100`). Nullable-column additions need no rollback; stock/event data changes need a recompute plan.

## Known doc drift
README_DEPLOY_GCP.md frontend `--build-arg` command is wrong for `gcloud builds submit`; use cloudbuild.yaml. README places secrets in `--set-env-vars`; do not copy that into shell history or docs.

## Last local verification (2026-11-08)
Import smoke test: passes. flake8 syntax-level: 0 findings. (The 57 mocked registry tests were deleted with the integration.) `npm run build`: compiled successfully after the removal (only pre-existing react-hooks warnings in untouched files). `docker-compose.test.yml`: NOT verified, Docker daemon was not running. Backend start against the test DB: not verified.
