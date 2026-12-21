# 0014: One result per reproductive cycle; abortions close cycles; logged bulk closes

Date: 2026-12-21. Status: accepted (branch `feat/cycle-outcome`).

## Context
Cycles stayed PREGNANT or SERVED for good when a daily-log or Reproduction-page abortion was recorded: only births (`save_birth`) closed a cycle. The status enum has no UNKNOWN, and its OPEN value is also the default for a new cycle, so "closed: not pregnant" could not be told apart from "just started". Nothing recorded who changed a cycle.

## Decision
- The result is derived, not stored in a new enum: ABORTED (status ABORTED or outcome ABORTION) > CALVED (calving date or status CALVED) > `closed_result` (new nullable VARCHAR: OPEN or UNKNOWN) > OPEN for PD open > IN_PROGRESS. Code: `services/cycle_outcome.py` `cycle_result`. No enum change.
- `find_open_cycle` (newest cycle without a result) is shared by `save_birth` and the abortion close. Closed OPEN/UNKNOWN and aborted cycles are no longer reused by a birth.
- Daily-log ABORTION (in `_sync_daily_links`) and Reproduction-page ABORTION close that cycle as ABORTED on the event date, or create an ABORTED cycle. Deleting/editing the daily-log event reverts the close unless the cycle changed since.
- Admin bulk and CSV closes (`routers/cycle_outcomes.py`) accept only IN_PROGRESS cycles. CALVED reuses `save_birth` when a calf is registered; otherwise it sets the cycle and recomputes the dam as the backfill does.
- New table `reproductive_cycle_changes` (owner-approved exception to "nullable ADD COLUMN only": a new, additive table created by `create_all`) logs each change with before/after JSON.

## Consequences
Apply `backend/migrations/add_cycle_outcome.sql` on the test DB first. Abortions already recorded are not applied to old cycles retroactively. Limitations: docs/KNOWN_ISSUES.md "Cycle results and closing old cycles".

## Amendment 2026-12-22
- The abortion close is no longer best-effort: it runs in the event's own transaction (daily-log create/edit/delete, Reproduction page). A named dam that is not one registered female is a 422 and nothing is saved. An untagged abortion (tag fell off) saves as dam pending; the To tag page lists it with a 30-day retag window (`ABORTION_RETAG_DAYS`), and adding her tag closes the cycle.
- Every change-log row has a user; jobs use the inactive "system" user.
- `scripts/backfill_abortions.py` applies past abortions (source BACKFILL), idempotent, dry run by default.
