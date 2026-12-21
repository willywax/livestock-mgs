# 0016: Calendar-year mortality (at risk, 1 Jan head, targets, insights)

Date: 2026-12-21. Status: accepted (branch `feat/mortality`).

## Context
`GET /api/reports/mortality` gave deaths ÷ average stock over a date range per species and farm. The owner wanted calendar-year rates per category with a fair denominator, comparisons with the same point last year, targets and short written insights. The ranch closes each year by carrying closing balances into opening balances dated 1 Jan; that close is not implemented in the app yet (see ROADMAP R15).

## Decision
- **Year** = calendar year, 1 Jan to 31 Dec. "Same point last year" = the same day one year earlier (29 Feb maps to 28 Feb).
- **At risk** (farm, species, category, year) = head on 1 Jan + inflows from 1 Jan to `as_of`. Inflows are live births, BOUGHT, GIFT_IN (owner, 2026-12-21), TRANSFER in, CATEGORY_CHANGE/WEANING into the category and register category transitions into it. A death counts against the category on its event. Totals across categories or farms do not add up rows: category moves and transfers between farms inside the filter are not new animals.
- **Head on 1 Jan**, per farm and species: opening balances dated exactly 1 Jan (the year close) are taken as-is. Otherwise it is rebuilt from the event snapshot at 31 Dec plus register category transitions (which write no event, so `build_stock_snapshot` alone misses them).
- **New table `herd_opening`** stores that head per year. Written lazily: the first report that needs a year with no rows computes and saves it (insert-or-skip, so concurrent first requests are safe). An admin recomputes a year with `POST /api/admin/herd-opening/{year}/rebuild`. No scheduler: Cloud Run has no in-process timer, and a Cloud Scheduler job can call the rebuild route later if wanted (owner choice, 2026-12-21).
- **New table `mortality_targets`** (year, species, category or NULL for the whole species, target %). Admin CRUD at `/api/mortality-targets`. The old per-species alert `mortality_thresholds` is unchanged.
- **Calf loss** = calves in the animal register born this year (to `as_of`) that died before 7 months. Age at death uses the linked DEATH event's log date, else `status_changed_at` (owner, 2026-12-21). Unregistered calves are not covered.
- **Insights**: per category and per farm, this year vs the same point last year. Expected deaths = last year's rate × this year's at risk (0.5 when last year had no deaths). One-sided Poisson test. Shown only when deaths ≥ 5 and p < 0.05; rises first by size, at most 5 sentences.
- The response is additive: `date_from`/`date_to` become optional (default 1 Jan to `as_of`) and drive the original fields exactly as before. `category_id` filters only the new fields.

## Consequences
- Apply `backend/migrations/add_mortality_year.sql` on the test DB first (startup `create_all` creates the same tables). Rollback: drop both tables. `herd_opening` can be recomputed; targets would be lost.
- Saved 1 Jan rows give way automatically to 1 Jan opening balances entered later (the year close). They do not follow later edits to last year's events until an admin rebuilds that year.
- `backend/scripts/herd_opening_check.py` (read-only) prints the rebuilt 1 Jan head against current `stock_levels` for the owner to check.
- Limitations are listed in docs/KNOWN_ISSUES.md under "Mortality year".
