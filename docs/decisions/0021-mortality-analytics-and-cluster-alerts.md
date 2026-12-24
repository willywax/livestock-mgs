# 0021: Mortality analytics and sudden-death cluster alerts

Date: 2026-12-24 · Branch `feat/mortality-analytics` (builds on decisions 0019 death records and 0020 death reviews)

## Context
Deaths are now tagged and structured (0019) and reviewed (0020). The owner wants the Mortality page to show what that data says: what kills animals, how many deaths were preventable, whether treatment and prevention schedules were kept, how fast deaths are logged and reviewed. The owner also wants an early warning when sudden deaths bunch up on one farm.

## Decision
1. **A separate endpoint.** `GET /api/reports/mortality/analytics` takes the death list's page filters (year or date range, farm, species, category). The existing `/api/reports/mortality` response is unchanged.
2. **Built from the death list rows.** `services/mortality_breakdowns.py` computes every figure from `services/death_records.load_rows`, so every count is head and matches the death list. Each bucket returns `filters`: the `/api/deaths` query that lists exactly its deaths. A test opens every bucket and compares `total_head`.
3. **New death-list filters, all additive**, so each bucket can be drilled into: `treated`, `treated_by_is` (exact name; `(none)` = no name), `dam_id`, `cause_logged_id`, `cause_match`, `days_sick_band`, `delay_band`, `treatment_delay_band`, `prevention` (+ `prevention_type`), `age_group=unknown`, and `review_status` `awaiting` (not reviewed, not pre-review) and `overdue`. New row fields: `dam_id`, `days_sick_band`, `delay_band`, `prevention{dipping, vaccination, deworming}`, `prevention_status`, `treatment_delay_days`, `treatment_delay_band`.
4. **Definitions** (docs/DOMAIN.md "Mortality analytics"):
   - Preventable % = YES + LIKELY over submitted reviews.
   - "Treated by" is the death's logged `attending_vet`, not the review's person. The reason: the `treated_by` drill-down filters on that field.
   - Days to first treatment = earliest review treatment date minus the review's first sick date (else death date minus days sick). It comes from submitted reviews only.
   - Prevention status is group level only, because there are no per-animal treatments. For each of dipping, vaccination and deworming, the farm's latest covering `farm_health_events` row on or before the death is compared with the farm's `health_intervals` for that species and type.
   - Young stock = died under 7 months, the existing weaning age.
5. **Cluster alert.** SUDDEN deaths on one farm and species reaching 2 head with death dates at most 6 days apart (one 7-day window) open a `mortality_alerts` row.
   - Head is counted, so a single event of 2 head triggers.
   - A death belongs to at most one alert. A new sudden death within 6 days of an OPEN alert's window joins it. After acknowledgement, a new alert needs 2 head that are in no alert.
   - The check runs in the death's own transaction, on every DEATH write path next to `sync_pending_reviews`. It also runs nightly from `POST /api/internal/mortality-alerts/scan` (Cloud Scheduler OIDC, as in 0017; 30-day look-back). The nightly run catches back-dated and older deaths.
   - An admin acknowledges an alert with a required note. The Dashboard and the Mortality page show open alerts in red to every role, each linked to its deaths.
6. **Plain strings** for `kind`, `species` and `status` (decision 0020 style).

## Not built
- No merge of duplicate alerts created by two simultaneous saves (KNOWN_ISSUES).
- No notification beyond the dashboard.
- No per-vaccine schedules: `health_intervals` is per event type.
- Review-level and action figures (reviews on time, open actions) link to the review list, not to a filtered death list.

## Consequences
- **Schema:** one new table, `mortality_alerts` (`migrations/add_mortality_alerts.sql`, also created by `create_all`). Nothing existing changes.
- **Owner steps:** apply the migration on `dev-ai` first, and create the nightly Scheduler job (docs/DEPLOYMENT.md).
- **Rollback:** revert the branch. The table can stay; nothing else reads it.
