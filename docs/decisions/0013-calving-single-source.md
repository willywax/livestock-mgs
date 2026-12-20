# 0013: Calvings come from reproductive_cycles only, filled by a one-off backfill

Date: 2026-12-20. Status: accepted (branch `feat/calving`).

## Context
`GET /api/reports/calving` merged four sources: cycles, daily-log BIRTH events, standalone CALVING events, and calves whose `mother_tag` named a dam. De-duplication was by exact dam and date, so the same calving on different days counted twice, and twins gave one row per calf. Since birth-tags (`services/births.py`), every new birth writes one cycle with its offspring. Historical calves have no `dam_id`, because birth-tags deliberately did not infer historical dams.

## Decision
- The calving report and the calving rate read only `reproductive_cycles` with an `actual_calving_date` (abortions excluded). One row is one calving.
- `scripts/backfill_calvings.py` (`services/calving.py`) turns historical calves into cycles. It runs once, manually, with `--dry-run` first. This reverses the birth-tags note "do not infer historical dams": the backfill sets `animals.dam_id` when the dam is unambiguous. The dam comes from the calf's BIRTH event (its `mother` link, else that event's `mother_tag`), else from the calf's own `mother_tag`, using the report's existing resolver (`services/dam_resolution.py`). Ambiguous matches, and dams not older than the calf, are skipped and counted.
- Same dam, births within 2 days = one calving (twins). When a cycle already covers the date, the calves join it: `calf_animal_id` is set only if empty, and the others link through `birth_cycle_id` and count via `dam_id`.
- New cycles carry `reproductive_cycles.source = 'BACKFILL'`, a new nullable column added via `ADD COLUMN IF NOT EXISTS`. API-created cycles leave it NULL.
- Dam totals (`calving_interval_days`, `days_to_service`, `lifetime_calvings`, `last_calving_date`) are recomputed for the dams touched, with the same rules as `save_birth`. `last_calving_date` never moves backwards.

## Consequences
Historical calvings with no calf animal (count-only daily-log births, standalone CALVING events) cannot become cycles and leave the report. The dry run counts them. Until the backfill runs, the report shows only births recorded since birth-tags. No category transitions, stock changes or reproductive-status updates are made by the backfill.
