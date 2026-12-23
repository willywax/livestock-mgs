# Family productivity diagnosis and repair

Branch: `fix/family-productivity`, based on `main` at `a49312b` (all December features).
Diagnosis describes that base; implementation below supersedes its productivity behavior.

## Diagnosis: where the old Family figures came from

| Figure | Source at the base commit | Stored or live? | Problem |
|---|---|---|---|
| Calvings | `family._offspring`: count cycles where `cycle_result == CALVED` | Live, not `animals.lifetime_calvings` | Reports/history used other filters and counters. |
| Live calves | Count LIVE rows in cycle `offspring`, falling back to `calf_animal_id` | Live JSON count | `dam_id` children without a cycle were omitted; Set dam could leave an animal counted under its old dam. |
| Weaned / percent | Registered children; birth/acquisition date, current status, latest active exit link (or `status_changed_at`) | Live | Denominator excluded calves younger than seven months and differed from the live-calves count. |
| Average interval | Mean of `reproductive_cycles.calving_interval_days` | Computed average of stored values | Stale intervals and stored dam baseline dates could change the answer. There is no interval column on `animals`. |
| Last calving | Maximum actual date of CALVED cycles | Live | Other screens used `animals.last_calving_date`; abortion replay could clear that cache. |
| Offspring sold | SOLD registered children, excluding GIFT_OUT | Live | Inherited the ambiguous child lookup and separately committed register updates. |
| Offspring TZS | Latest active sale link, `sale_details.price_per_head`, else total/count | Live | Ignored legacy `events.sale_price`; explicit total did not override per-head price. |
| Abortions / stillbirths / deaths before weaning | Visible as some offspring rows; no productivity counts | Absent | No year/lifetime comparison. |

## Diagnosis: all mutation paths and their old refresh behavior

“Live” means the next GET recalculated from the inputs available to that view; there was no Family cache.
“Summary” means stored dam totals and cycle intervals, not the Family response itself.

| Input path | Owning code | Before this fix | After this fix |
|---|---|---|---|
| Birth save: Birth API, register BORN create/import, daily-log create/edit, standalone CALVING, cycle create/edit | `services/births.save_birth`, `save_daily_birth` | Recounted calvings/date/intervals inline; accepted an old stored date as an interval baseline. Live Family changed but NO_RECORD calves were omitted. | Shared refresh before the caller commits. Live calculator uses canonical cycles/children. |
| Stillbirth | Same birth helper; bulk `_calve` | Counted as a calving; no separate productivity count. | Calving count plus separate stillborn-offspring count; no live-calf increment. |
| Daily-log abortion close/edit/delete; standalone abortion | `close_aborted`, `close_daily_abortion`, `revert_source` | Cycles updated, but no consistent count/date/interval refresh. Replay could clear the dam's last date. | Shared refresh after close and undo. Abortions never enter the calving interval sequence or subtract live calves/calvings. |
| Bulk close and CSV preview/apply | `cycle_outcome.apply_result`; `routers/cycle_outcomes` | CALVED refreshed via another implementation; ABORTED/OPEN/UNKNOWN did not consistently refresh. Preview writes nothing. | Every saved result refreshes in its existing per-item transaction/savepoint. Preview remains read-only. |
| CALV backfill | `services/calving.backfill_calvings`, `scripts/backfill_calvings` | `recompute_dams` retained a baseline date, did not clear empty summaries, and could keep stale values. | Compatibility wrapper delegates to the one refresh helper, including inferred-dam changes. |
| Abortion backfill | `services/abortion_backfill.backfill_abortions` | Cycle writes and audit, no summary refresh. | Refresh after each applied change, within the script transaction. |
| Set dam | `services/family.set_dam` | Changed `dam_id`, `mother_tag`, audit only. Old cycle JSON could still attribute the calf to its former dam. | Refresh both dams. Registered offspring follow `dam_id`; old cycle text cannot override it. Calving ownership itself is unchanged. |
| Offspring sale / death / gift-out / missing, including edits and deletes | `daily_logs`, `animal_sync._sync_animals_from_event`, `_reverse_animal_sync` | Register/link updates used separate best-effort commits; no dam refresh. | Event, stock, relevant register/link changes and dam refresh commit together. Failures propagate so the request rolls back. Missing/unresolved tags still produce the existing warnings. |
| Sale price edit | `routers/sales.save_sale_detail`; legacy event edit | Live price could change without any summary refresh. | Shared refresh in the sale-detail transaction. Explicit total/count takes precedence; legacy event total/count is a fallback. |
| Retag temporary or real tag; identifier create/edit/delete | `retag_temporary`, `update_animal`, `animal_identifiers` | No dam summary refresh. | Refresh related dams. Identity-based productivity remains numerically unchanged by retagging. |
| Direct animal status/birth-date edit | `routers/animals.update_animal` | No dam refresh. | Refresh related dams before commit. |
| Direct cycle create/edit/delete | `routers/reproductive_cycles` | Several interval/count writers; count update was best-effort after commit; date could stay stale after deletion. | One refresh before commit; removing the final calving resets count/date/intervals. |
| Daily-log date edit | `routers/daily_logs.update_daily_log` | Date committed before reproductive replay; abortion cycle dates were not moved. | Move source-owned abortion results and replay/link dates, then refresh related dams in the same transaction. Sales/deaths immediately move to the correct year. Birth-log date/farm changes remain rejected. |
| Identifier CSV reproductive baseline | `routers/animal_identifiers.import_animal_identifiers` | Wrote `animals.last_calving_date` directly. | A supplied historical date becomes an idempotent CALVED observation with `source=IMPORT_LAST_CALVING` and unknown calf outcome. Then refresh; no invented live calf. |

## Shared calculation and definitions

`services/dam_productivity.py::dam_productivity(db, dam_id, year=None)` is the sole productivity calculator.
It is read-only. `productivity_inputs` batch-loads report inputs without a query per dam.
Family, female offspring's own counts, calving report/rate, reproductive history/summary, reproductive-status report,
status-board last-calving fields, and reproduction KPI live/interval figures consume it (directly or through `load_calvings`).
Stock-only counts and the detailed abortion-source audit remain event reports, not dam productivity.

- One CALVED cycle is one calving, including stillbirths; twins count once. ABORTED cycles count separately.
- Registered live-born offspring are counted once via `animals.dam_id`, including calves with no calving record.
  Explicit anonymous LIVE cycle rows remain birth evidence; a legacy LIVE outcome without linked offspring means one
  unregistered live birth. A linked calf moved to another dam is not recreated as an anonymous birth.
- Stillbirths count stillborn offspring, not animals in the register. A legacy stillbirth outcome without rows counts one.
- Weaned means known alive at seven calendar months, or a known exit on/after that date. A death after seven months
  therefore still qualifies as having survived to weaning. Missing/unknown exit dates do not establish survival.
  Percentage denominator is **all live-born calves**, including young/unregistered calves; zero live calves gives null percent.
- Average interval is the arithmetic mean of consecutive CALVED-date differences. Abortion dates and stored interval/date
  caches never participate. A selected year's first interval can start with the previous year's last calving.
- Last calving is the latest CALVED date in scope. No dates means null, not a stored baseline.
- Sales use the latest active SOLD exit per child; gifts are excluded. Explicit total/count, then price/head, then legacy
  event total/count determines TZS. Missing prices count as unpriced, not as known zero-value sales.
- Deaths before weaning require a known birth and death date, with death strictly before the seven-month anniversary.
- Calendar year: 1 January through today in East Africa, or 31 December for a completed year. Live/weaned figures use
  that year's birth cohort; calvings/stillbirths/abortions use result dates; sales/deaths use exit dates regardless of birth year.
  Future records are excluded. Unknown dates contribute to lifetime counts only where classification is known.

## Cache repair and execution

`refresh_dam_summary(db, dam_id)` locks the dam and refreshes `animals.lifetime_calvings`, `animals.last_calving_date`,
and `reproductive_cycles.calving_interval_days` / `days_to_service`. It flushes but never commits. All mutations above
call it directly or through `refresh_related_dams`, `refresh_event_dams`, or the compatibility `recompute_dams` wrapper.
Cache-only interval repairs preserve cycle observation timestamps so old calvings cannot become the newest status record.
The reproduction replay journal may retain historical observations, but it cannot overwrite the canonical calving cache.

No schema migration, enum change, startup DDL, or new endpoint is required. Existing cached-only historical dates are not
converted into invented cycles by the repair script. Use the source backfills to establish missing historical evidence.

From `backend/`, with an explicitly supplied, verified test/development `DATABASE_URL`:

```text
python -m scripts.recompute_dam_summaries --dry-run
python -m scripts.recompute_dam_summaries
python -m scripts.recompute_dam_summaries --dry-run
```

The script prints dams changed / checked, rolls back its dry run, and writes all repairs in one transaction otherwise.
“Changed” includes a dam whose cycle interval cache changed. A second run reports zero changes without intervening input
changes. It does not connect when DATABASE_URL is unset, load `.env`, start the server, or seed data.

## Verification

`tests/test_dam_productivity.py` exercises write paths through HTTP/services, refresh failure rollback (including stock),
twins, separate losses, year boundaries, seven-calendar-month survival, Set dam overriding old cycle links, stale caches,
read/report agreement, and real dry-run/idempotent repair against isolated SQLite. Existing relevant regression suites
are updated for the intentional cycle-only baseline and all-live denominator.
`FamilyTab.test.jsx` checks both columns, zeros, null dates/intervals, losses and percentages.
PostgreSQL locking/concurrency and interactive browser workflows require separate verification; no live repair is implied.

Final ship-check (2026-12-23):

| Check | Result |
|---|---|
| Complete offline backend suite | PASS: 352 tests, including 18 new productivity tests |
| Frontend suite | PASS: 49 tests in 11 suites |
| Frontend production build | PASS: existing React-hook and Browserslist warnings only |
| Backend syntax lint and import smoke test | PASS |
| Diff review, whitespace and source encoding | PASS; no schema, auth or deployment-configuration edits |
| Documentation and mutation-path audit | PASS |
| Live repair/deployment, PostgreSQL concurrency, interactive browser | SKIPPED; no production changes in this task |

No blocking findings remain. Existing deprecation/pytest warnings remain in the backend suite.
