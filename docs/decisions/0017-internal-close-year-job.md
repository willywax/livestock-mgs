# 0017: Read-only mortality report, stale 1 Jan rows, scheduled close-year job

Date: 2026-12-21. Status: accepted (branch `feat/mortality`, amends decision 0016).

## Context
Decision 0016 let the first mortality report of a year save that year's 1 Jan head (a GET that writes, triggerable by a viewer). Saved rows also silently went out of date when someone edited last year's events. The owner asked for reports that never write, a flag for out-of-date rows, and a scheduled job that saves each new year's 1 Jan head.

## Decision
- **Reports never write.** `GET /api/reports/mortality` and `GET /api/herd-opening` only read. With no saved rows, the 1 Jan head is computed in memory (`opening_source: "computed (not saved)"`, else `"saved"`). Unsaved years in one report are rebuilt in one chronological pass (`services/herd_opening.py` `snapshots_at`).
- **Writes:** only `POST /api/admin/herd-opening/{year}/rebuild` (ADMIN) and the new job route.
- **`POST /api/internal/herd-opening/close-year`**, called by Cloud Scheduler at 00:30 EAT on 1 January. Saves the current EAT year's rows if none exist; otherwise leaves them untouched (`already_saved`), so retries are harmless. The year comes from the EAT clock (UTC+3), because Cloud Run runs in UTC and at 00:30 EAT it is still 31 Dec there.
- **Auth for the job:** new `backend/internal_auth.py` `require_scheduler_service_account`. Requires a Google-signed OIDC ID token with audience `INTERNAL_JOB_AUDIENCE` and a verified email in `INTERNAL_JOB_SERVICE_ACCOUNTS`; 401 missing/invalid token, 403 other account, 503 when either variable is unset. Certificate fetching runs in a thread. Same idea as the drain route removed with the Registry (decision 0007), new code and new variable names; the old `INTERNAL_SYNC_*`/`SYNC_*` names stay obsolete. This is the only route not guarded by `require_roles`/`get_current_user`.
- **`herd_opening.stale`** (nullable BOOLEAN DEFAULT FALSE, additive). A `before_flush` listener on every SQLAlchemy Session sets it, in the same transaction as the change, on saved years whose 1 Jan head can change. Covered: Event added, changed or deleted (old and new log date), DailyLog date/farm changed, added or deleted, OpeningBalance (an opening dated exactly 1 Jan counts for that year: the year close), CategoryTransition, all dated before that 1 Jan. The rule: a date in year Y marks years after Y; an opening balance on 1 Jan Y also marks Y. The report returns `stale` and `stale_years`; the rebuild clears it. Bulk `update()`/`delete()` statements bypass the listener (none exist on these tables today).
- Round 1's automatic rebuild inside the GET is removed; the stale flag replaces it.

## Consequences
- Apply `backend/migrations/add_herd_opening_stale.sql` (after `add_mortality_year.sql`); startup also adds the column.
- Cloud Run needs `INTERNAL_JOB_AUDIENCE` and `INTERNAL_JOB_SERVICE_ACCOUNTS`, and a Cloud Scheduler job (commands in docs/DEPLOYMENT.md). Until both exist, the route answers 503 and reports compute the head in memory.
- The 00:30 job usually runs before staff enter the year close. Those 1 Jan opening balances then mark the year stale, and an admin rebuilds.
- Timing on generated data (5,000 animals, 3 years, ~33,000 events): see docs/KNOWN_ISSUES.md "Mortality year".
