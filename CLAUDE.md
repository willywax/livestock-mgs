# ShambaManager
Livestock stock + farm-operations app for a Tanzanian ranch (cattle/sheep/goats): daily-log events, aggregate stock counts, individual animal register, farm-health scheduling, reports. Repo folder is `livestock-mgs`. FastAPI/async SQLAlchemy/PostgreSQL backend, React 19 (CRA/CRACO, JSX) frontend, Cloud Run.
The Herd Tag Registry integration was REMOVED (docs/decisions/0007). Table `registry_sync_outbox` and column `animals.registry_tag_id` remain in the database as inert legacy data; no code touches the table or writes the column (it is only echoed in `AnimalResponse`). Do not reintroduce Registry calls without a full design review. Never drop that table/column in routine work.
Snapshot facts come from source; deployment state is Unverified. Standalone summary for other AI sessions: [PROJECT_CONTEXT](docs/PROJECT_CONTEXT.md).

## Commands
Configure `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS`, `REACT_APP_BACKEND_URL` (and optionally `GCS_BUCKET_NAME` for animal photos and review files, `REVIEWS_START_DATE` for the death review go-live date; unset = reviews off) via the shell/environment. Never paste values into files, docs or chat.
| Purpose | Command (from) | Status |
|---|---|---|
| Import smoke test | `python -c "import server"` (backend; set dummy `DATABASE_URL` and `JWT_SECRET` in the shell first) | works (2026-12-24, 171 /api routes). Starts nothing and connects to nothing, but proves imports/routes load. Other test modules are live-HTTP (off-limits) |
| Backend tests | `python -m pytest tests -q` (backend; no env needed: `tests/conftest.py` overwrites `DATABASE_URL` with in-memory SQLite and sets a test `JWT_SECRET`, so a `dev-ai` URL in the shell is never used) | works (2026-12-24, `feat/mortality-analytics`): 446 passed in ~330s. Runs every SQLite-mocked module; `tests/conftest.py` `collect_ignore` keeps the three live-HTTP modules out, so no `--ignore` flags are needed. Quick subset: `python -m pytest tests/test_auth.py tests/test_stock.py tests/test_events.py tests/test_reproduction.py -q`. SQLite in-memory via aiosqlite, `httpx.ASGITransport`, no server/network/Neon; needs `pytest-asyncio`. Does NOT validate PostgreSQL enums/JSONB/locking |
| Syntax lint | `python -m flake8 --select=E9,F63,F7,F82 .` (backend) | works (0 findings). Full flake8 has ~1,270 style findings: no baseline, do not "fix" them |
| Test DB | `docker compose -f docker-compose.test.yml up -d --wait` then `down -v` | not verified (Docker daemon was off). Port 5433, loopback only, no password |
| Backend run | `python -m uvicorn server:app --reload --port 8000` (backend) | denied for Claude in settings; the user runs it. Needs a reachable DB and runs DDL + seeding: use `dev-ai` or the test DB only (Safe database workflow) |
| Backend install | `python -m pip install -r requirements.txt` (backend) | not verified |
| Frontend install/run | `yarn install --frozen-lockfile`; `npm start` (frontend) | not verified |
| Frontend build (+ESLint) | `npm run build` (frontend) | works (2026-12-24, compiled; 4 older exhaustive-deps warnings). Overwrites ignored `frontend/build/` |
| Frontend tests | `npm test -- --watchAll=false` (frontend) | works (2026-12-24): 17 suites, 72 tests (jest via craco) |
| Migrations | none. See Schema safety | n/a |
| Abortion backfill | `python -m scripts.backfill_abortions` (dry run, the default), then `--apply` (backend) | not run on any database; needs migrations/add_cycle_outcome.sql applied first (decision 0014). Writes data in one transaction |
| Calving backfill | `python -m scripts.backfill_calvings --dry-run`, then without the flag (backend) | not run on any database; owner runs it against the test DB first (decision 0013). Writes data in one transaction |
| Deploy | `gcloud ...` in README_DEPLOY_GCP.md, frontend/cloudbuild.yaml | not verified; only via `/release`, only when asked |

## Safe database workflow
- Tests never need a database server: the suite above forces SQLite in memory (`tests/conftest.py`), whatever `DATABASE_URL` the shell has. Use it first.
- For anything that needs real PostgreSQL (migrations, backfill dry runs, `bench_mortality_report`), use only the Neon `dev-ai` branch or the Docker test DB. Never production, never an unverified URL.
- The `dev-ai` `DATABASE_URL` reaches the terminal through the VS Code environment that the owner set up (git-ignored `.vscode/`). Do not open, print, echo, log or copy it; do not paste any connection string into a file, doc, commit, command line or chat. If `DATABASE_URL` is unset or you cannot tell which database it points at, stop and ask.
- Apply migrations and run backfills (dry run first) on `dev-ai` before the owner applies them to production. Schema rules: Never section and `/db-change`.

Live-HTTP tests (`backend/tests/test_disease_events.py`, `test_csv_import.py`, `test_dashboard_analytics.py`, root `backend_test.py`) call a URL from `REACT_APP_BACKEND_URL` (one falls back to a remote host). They are never collected (`collect_ignore` in `tests/conftest.py`); never run them unless that URL is the local test backend.

## Slash commands (`.claude/skills/`)
`/plan-feature` (clarify, explore, plan, wait) · `/fix-bug` (reproduce, failing test, fix, verify) · `/db-change` (schema changes) · `/ship-check` (all checks + diff review, pass/fail) · `/update-docs` · `/update-context` (refresh docs/PROJECT_CONTEXT.md) · `/next-improvement` (top ROADMAP item -> plan) · `/release` (manual only). Reviewer subagent: `.claude/agents/reviewer.md`. Path-scoped rules: `.claude/rules/`.

## Conventions that differ from defaults
- Backend is modular (decision 0012): `server.py` is wiring only; endpoints in `backend/routers/<domain>.py`, shared helpers in `backend/services/`, ORM in `backend/models/<domain>.py`, startup DDL/seed in `backend/bootstrap.py`. Start from [backend-map](docs/context/backend-map.md). Dependency direction `routers -> services -> models`; routers never import each other. New routers go into `ROUTERS` in `routers/__init__.py` (order matters: static paths before dynamic siblings). Tests monkeypatch the module where a name is used, not `server`. Do not refactor opportunistically.
- Python snake_case, PascalCase Pydantic/ORM; str enums; `async def` routes, `AsyncSession`, `await` execute/flush/commit, `selectinload` what responses need; `expire_on_commit=False`.
- Errors via `HTTPException(detail=...)`; writes guarded by `require_roles` (backend/auth.py). Backend auth is the real gate, frontend route guards are UI only.
- Event + stock changes commit together in one transaction; keep apply/reverse stock helpers symmetric.
- Frontend: JSX function components, PascalCase pages, local state, AuthContext, `lib/api.js` wrappers, Sonner toasts.

## Never
- Print, log, commit or write secrets, tokens or connection strings; read `.env` files (denied in settings). Credentials in git history must be rotated by the owner.
- Start the backend or run tests against production or any unverified database. Run `gcloud`, deploy, or push without being asked.
- Change schema other than nullable `ADD COLUMN IF NOT EXISTS`. Never drop, rename, retype or tighten columns, or edit enum members without a PostgreSQL plan (`/db-change`). `create_all` does not migrate existing tables.
- Reintroduce Registry/outbox/sync code or write `animals.registry_tag_id` (see docs/context/integration.md).
- Rename persisted category names (backend/seed_data.py).
- Touch auth/session code, Dockerfiles, cloudbuild.yaml or nginx.conf without explicit approval.
- Fix a bug you were not asked to fix: log it in docs/KNOWN_ISSUES.md instead.

## Do not touch casually
backend/bootstrap.py (startup DDL/seed) · backend/services/stock.py and services/animal_sync.py (stock projection, event reversal, commit ordering) · backend/routers/daily_logs.py · backend/models/, database.py · backend/seed_data.py · frontend/src/lib/api.js, context/AuthContext.js.

## Definition of done
1. Backend changes: `flake8 --select=E9,F63,F7,F82` clean AND the import smoke test passes. Frontend changes: `npm run build` passes. Also run the backend tests (command in the Commands table) when touching auth, stock or event code; add tests there for new behaviour. They use SQLite, so Postgres-specific behaviour is verified only by reading code or on the test DB.
2. State plainly which behaviours you could only verify by reading code.
3. Schema changes follow the additive policy via `/db-change`; anything needing a live DB uses the test DB only.
4. Update the docs that your change touches: docs/DATA_MODEL.md, docs/DOMAIN.md, docs/ARCHITECTURE.md, docs/context/*.
5. Add/close entries in docs/KNOWN_ISSUES.md (open items only) and docs/ROADMAP.md, add a CHANGELOG.md entry per branch; add a docs/decisions/ record for a lasting decision.
6. Run `/update-context` when the stack, commands, structure or roadmap changed. Keeping this setup current is part of the task.
7. Run `/ship-check` and report pass/fail honestly, including anything skipped.

## Docs (read on demand)
- [CHANGELOG](CHANGELOG.md) (one entry per branch) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [DATA_MODEL](docs/DATA_MODEL.md) · [DEPLOYMENT](docs/DEPLOYMENT.md) · [DOMAIN](docs/DOMAIN.md) · [KNOWN_ISSUES](docs/KNOWN_ISSUES.md) · [ROADMAP](docs/ROADMAP.md) · [decisions/](docs/decisions/)
- Detailed references: [architecture](docs/context/architecture.md), [data-model](docs/context/data-model.md) (every column), [api](docs/context/api.md) (every route + actual auth), [integration](docs/context/integration.md) (removal note), [backend-map](docs/context/backend-map.md) (module layout, rules) · [codemap](docs/context/codemap.md) (task -> files), [glossary](docs/context/glossary.md).
- `memory/PRD.md` is historical (it says SQLite/phone login in places); trust code over it. `../ANALYSIS_REPORT.md` (outside the repo) holds the original findings table.
