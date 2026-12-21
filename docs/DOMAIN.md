# Domain rules and glossary
Counts-based livestock inventory for a Tanzanian ranch: species cattle, sheep, goat; several farm locations; categories shown in Swahili. Sources: `memory/PRD.md` (historical, validate), `backend/seed_data.py`, `backend/models.py`. Fuller glossary: [context/glossary.md](context/glossary.md).

## Rules
- Animals are tracked as COUNTS per location + species + category; individual animals are an optional separate register.
- Events: birth, death, sold, missing, gift in/out, bought, transfer, category change, abortion (early/mid/late), weaning.
- Opening balances per period seed the counts; daily logs may be "no events" and can be locked.
- Negative stock is blocked for non-admins; admin may override (from PRD; exact enforcement Unverified).
- Roles: admin (everything), data_entry (create logs/events/animals), viewer (read).
- Farm health: dipping, deworming, vaccination with configurable intervals and overdue/upcoming views. Rotation of chemicals and outbound notifications are not implemented.
- Tag identity is local free text (animal tags on events, `animals.tag_number`). The external Registry integration was removed.

## Glossary
| Term | Meaning |
|---|---|
| Shamba | farm |
| Koo | breeding females (cows; does/ewes) |
| Mitamba | heifers (label reused for small stock) |
| Achishwa | weaners |
| Ndama (Dume/Jike) | calves (bull/heifer) |
| Vichinda | kids/lambs |
| Maksai | steers / castrated males |
| Mbegu / Dume Mbegu | breeding males |
| Dume Wadogo | young males |
| Dume / Jike | male / female |
| EPC | RFID electronic product code |

## Reproductive status board
The board covers active registered females, with overlapping categories rather than a partition. The revised requirements define both close-to-calving and due-this-month as the next 30 days; recently aborted also uses 30 days. Estimated dates use recorded pregnancy months at the last PD test, not the animal's current age. Unknown age remains in unknown status unless another attention rule applies. Breeding-age unknown females, stale pregnancy PD (>180 days), and repeat breeders (>=3 services) need attention. Failed-service rows are amber at 3–4 and red at 5+. See context/api.md for exact boundaries.

## Category transitions
- Animals move up a category chain by age (7 and 18 months by default, editable per rule) or on first calving. The queue only lists animals; staff confirm each move.
- Confirming changes `animals.category_id` and moves one head between `stock_levels` rows in the same transaction. It writes no daily-log event, so do NOT also log a `category_change` event for the same move or stock moves twice.
- Needs a birth date for age rules. Source stock must be at least 1 at the animal's location, otherwise the confirm is refused (409) rather than driving stock negative.
- First calving only fires for a female whose current category is the rule's source (Mitamba) and who has no earlier `first_calving` transition.
- UI: Animals > Transition Queue (`/animals/transitions`, admin and data entry) lists due animals per rule with a farm/species filter; selecting rows and confirming calls the bulk-confirm route. Thresholds are edited by an admin in Settings > Category Transition Rules. An animal's profile shows its last category changes under "Category history".

## Cycle results (2026-12-21, decision 0014)
- Every reproductive cycle has one result: Calved (date, live / stillbirth / assisted), Aborted (date, stage), Open (not pregnant or PD error), Unknown (lost track) or In progress. An in-progress cycle past its expected date is overdue.
- A daily-log abortion (dam = mother tag, or the animal tag when there is no mother tag) and a Reproduction-page abortion close the dam's newest cycle without a result as Aborted on that date; with no such cycle a new Aborted cycle is created. A birth closes the same cycle (one shared lookup). Deleting or editing the daily-log abortion undoes its close unless the cycle was changed since. The close is part of the save: an abortion naming a tag that is not a registered female is refused. When the dam's tag fell off, record the abortion without a tag; retag her within 30 days and add her tag to the abortion from the To tag page, which then closes her cycle.
- Admins close old cycles in bulk or from a CSV on Breeding -> "Close old cycles". Every change records who, when, and the values before and after.

## Family tab (2026-12-21, decision 0015)
- A dam is `dam_id`, else a `mother_tag` naming exactly one female of the same species on the calf's farm. The sire is not recorded.
- Offspring are listed per calving (cycle with a CALVED or ABORTED result); twins share a row group, stillbirths show without a tag, abortions show as a row with no calf.
- Weaned = a registered live calf that reached 7 months alive, or left (sold, died, missing) at 7 months or older. Calves under 7 months are not in the base. Weaned % = weaned ÷ base.
- Offspring sales = live offspring with status sold by a SOLD event (gifts out excluded); price per head from the sale detail.
- Set dam (admin): same species, female, at least one gestation older (cattle 283 days, sheep/goats 150); unknown birth dates are allowed and logged as unchecked.

## Mortality (2026-12-21, decision 0016)
- Year = calendar year (1 Jan to 31 Dec). Rates compare with the same day one year earlier (29 Feb uses 28 Feb).
- At risk for a farm, species and category = head on 1 Jan + births, purchases, gifts in, transfers in and category moves into the category (daily-log category change or weaning, and register transitions such as Ndama to Achishwa) up to the report date. A death counts against the category recorded on the death. Herd and farm totals count each animal once: moves between categories, and transfers between farms in the filter, are not added again.
- Rate = deaths ÷ at risk × 100. Projected full year = deaths so far ÷ days elapsed × days in the year.
- Head on 1 Jan: the year close's opening balances dated 1 Jan when they exist, otherwise rebuilt from events. A scheduled job saves it in `herd_opening` at 00:30 EAT on 1 January; until then reports compute it without saving ("computed (not saved)"). Any change to data dated before a saved 1 Jan (events, daily-log dates, opening balances, including the year close itself, and register transitions) marks that year stale; an admin rebuild refreshes it and clears the flag. Reports never write.
- Targets: an admin sets a target % per year and species, optionally per category (category target first, else the species target).
- Calf loss = registered calves born this year that died before 7 months ÷ registered calves born this year.
- Insights compare each category and each farm with the same point last year. They appear only with at least 5 deaths and a Poisson p-value under 0.05, worst first, at most 5.

 (2026-12-20, decision 0013)
- A calving is one `reproductive_cycles` row with an actual calving date. Same dam, births within 2 days = one calving (twins); a twin count is the number of calvings with two or more offspring.
- Cows calved = distinct dams. Born = offspring of those calvings (live + stillbirths); a calving recorded without offspring counts as one.
- Calving rate (calendar year Jan-Dec) = calves born from 1 Jan to the report end date ÷ breeding females on 1 Jan, by farm and species. Breeding females = Koo and Mitamba females at breeding age on 1 Jan (cattle 24 months, sheep and goats 18), alive and on the farm that day (location from the move log). The previous year's figure covers the same window and is shown only when that year has any calving.
