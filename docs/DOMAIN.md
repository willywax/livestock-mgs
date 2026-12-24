# Domain rules and glossary

> 2026-12-22 (decision 0018): [Family productivity](FAMILY_PRODUCTIVITY.md) supersedes older rules below. Calvings are CALVED cycles (twins once); registered calves follow `dam_id`. Weaned percentage divides calves known alive at seven calendar months by all live-born calves. Abortions, stillbirths and pre-weaning deaths are separate. This-year figures use birth cohorts for live/weaned, result dates for cycles and event dates for sales/deaths. Stored dam dates never supply interval baselines.
Counts-based livestock inventory for a Tanzanian ranch: species cattle, sheep, goat; several farm locations; categories shown in Swahili. Sources: `memory/PRD.md` (historical, validate), `backend/seed_data.py`, `backend/models/`. Fuller glossary: [context/glossary.md](context/glossary.md).

## Rules
- Animals are tracked as COUNTS per location + species + category; individual animals are an optional separate register.
- Events: birth, death, sold, missing, gift in/out, bought, transfer, category change, abortion (early/mid/late), weaning, and the non-stock PD test and service.
- Opening balances per period seed the counts; daily logs may be "no events" and can be locked.
- Negative stock is blocked for non-admins; admin may override (from PRD; exact enforcement Unverified).
- Roles: admin (everything), data_entry (create logs/events/animals), viewer (read).
- Farm health: dipping, deworming, vaccination with configurable intervals and overdue/upcoming views. Rotation of chemicals and outbound notifications are not implemented.
- Tag identity is local: `animals.tag_number` plus `animal_identifiers` (visual tags, EIDs); events cite tags as free text. The external Registry integration was removed.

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


## Calendar-year reporting (decisions 0013, 0016)
- Every yearly figure (mortality, calving rate) runs over the calendar year, 1 January to 31 December. It resets on 1 January; there is no rolling 12 months and no farm-specific season.
- "Year to date" runs from 1 Jan of the report year to the report date (`as_of`, default today in East Africa Time, UTC+03:00; 31 Dec for a past year). Last year's figure uses the same window one year earlier; 29 Feb compares with 28 Feb.
- The year's starting herd is the head on 1 Jan (see Mortality). Closing and locking the past year (R15) is not built yet.

## Births and offspring tags (branch `feat/birth-tags`; details in [birth-tags.md](birth-tags.md))
- Every birth needs a dam and one row per offspring. Count-only births are refused (422). Each offspring row has `outcome` LIVE or STILLBIRTH and `sex` male or female.
- The dam tag must resolve, through the tag search below, to exactly one active female of the same species registered at the birth farm. No match or several matches is refused.
- A live offspring needs either a real tag (not already used by an active animal or identifier, not `TEMP...`, `NEW` or `UNTAGGED`, unique within the birth) or "Not tagged yet" (`temp: true`), which generates a `TEMP-<farm>-<date>-NNN` tag. Stillbirths need no tag and create no animal.
- The same rules apply to every species (cattle, sheep, goats) and to every entry path: daily-log birth events, the Reproduction page, reproductive-cycle create/update, standalone calving events, registering an animal as born, and born rows in the animals CSV import. Live offspring are registered in Ndama Dume/Jike (cattle) or Vichinda Dume/Jike (sheep, goats).
- One birth = one reproductive cycle. Twins share the cycle; a second save for the same dam and date is refused unless it edits that birth. A birth closes the dam's newest cycle without a result, else creates a cycle.
- Temporary tags: Animals > To tag lists active animals whose tag is still temporary and who have no real active identifier. Age counts from birth (acquisition date for old records). Amber from 30 days, red after `TEMP_TAG_MAX_DAYS` (default 45). It is a reminder; nothing is blocked. Retagging keeps the temporary tag as an inactive identifier.
- Registered offspring cannot be removed by deleting or retyping their birth; a daily log with a structured birth cannot change farm or date.

## Tag search (branch `fix/tag-search`, `backend/services/tag_search.py`)
- One search is used by the Animal register, the tag pickers, birth/abortion dam resolution, `mother_tag` resolution and identifier lookup. It searches the animal's primary `tag_number` and every active identifier (visual tag, EID and other types). Names and the legacy `registry_tag_id` are not searched.
- Input and stored values are normalised: upper case, spaces, hyphens, tabs and line breaks removed.
- Tiers, first non-empty tier wins, and only that tier is returned: (1) exact match; for EIDs a 15-digit decimal also matches the same number in hex (optional `0x`, leading zeros ignored); (2) ends with the query, only for queries of 3 characters or more; (3) starts with the query. A query matching no tier returns nothing. There is no "contains" match.
- Filters (species, farm, sex, status) are applied before the tier is chosen. Where one animal is required (dam, lookup), several matches are an error, not a guess.

## Cycle results (decision 0014)
- Every reproductive cycle has one result, derived in this order: Aborted (status ABORTED or outcome abortion; date, stage), Calved (a calving date; live / stillbirth / assisted), Open or Unknown when an admin closed it so (`closed_result`), Open when the PD said not pregnant, else In progress. An in-progress cycle past its expected date (the cycle's expected date, else PD date + gestation - months pregnant × 30; cattle 283 days, sheep and goats 150) is overdue.
- A daily-log abortion (dam = mother tag, or the animal tag when there is no mother tag) and a Reproduction-page abortion close the dam's newest cycle without a result as Aborted on that date; with no such cycle a new Aborted cycle is created. A birth closes the same cycle (one shared lookup). Deleting or editing the daily-log abortion undoes its close unless the cycle was changed since. The close is part of the save: an abortion naming a tag that is not one registered female is refused (422). When the dam's tag fell off, record the abortion without a tag; retag her within `ABORTION_RETAG_DAYS` (30) and add her tag to the abortion from the To tag page, which then closes her cycle.
- Admins close old cycles (in progress and past the expected date, or PD pregnant more than 10 months ago) in bulk or from a CSV on Breeding > "Close old cycles". Every change records who, when, and the values before and after (`reproductive_cycle_changes`). There is no screen for that history yet.

## Calving report and calving rate (decision 0013)
- A calving is one `reproductive_cycles` row with an actual calving date. Same dam, births within 2 days = one calving (twins); a twin count is the number of calvings with two or more offspring.
- Cows calved = distinct dams. Born = offspring of those calvings (live + stillbirths); a calving recorded without offspring counts as one.
- Calving rate (calendar year) = calves born from 1 Jan to the report end date ÷ breeding females on 1 Jan, by farm and species, in percent. Breeding females = Koo and Mitamba females at breeding age on 1 Jan (cattle 24 months, sheep and goats 18), alive and on the farm that day (location from the move log). The previous year's figure covers the same window and is shown only when that year has any calving.

## Family tab (decision 0015)
- A dam is `dam_id`, else a `mother_tag` naming exactly one female of the same species on the calf's farm.
- The sire is not recorded: the tab always shows "Not recorded".
- Offspring are listed per calving (cycle with a CALVED or ABORTED result); twins share a row group, stillbirths show without a tag, abortions show as a row with no calf.
- Weaned = a registered live calf that was still alive (active or transferred) at 7 months, or that left the herd (sold, given away, died, missing) at 7 months or older. Calves under 7 months are not in the base. Weaned % = weaned ÷ base.
- Offspring sales = live offspring with status sold by a SOLD event (gifts out excluded); price per head from the sale detail.
- Set dam (admin): same species, female, not the animal itself or a descendant, and at least one gestation older (cattle 283 days, sheep/goats 150); unknown birth dates are allowed and logged as unchecked. Every Set dam is logged in `animal_dam_changes`.

## Death logging and records (decision 0019)
- Every death names its animal: the tag (or EID/alias) must resolve to one ACTIVE animal at the log's farm and species, with the event's category. Count-only deaths are rejected for every species. Old ones stay and show as "untagged".
- "How did it die?" is required: SUDDEN needs last seen healthy, ILLNESS needs sick since, SLAUGHTER needs a reason, PREDATOR may name the predator, ACCIDENT and BIRTH_RELATED need nothing more. These dates and the death date cannot be in the future. The death date is the daily-log date. `logged_at` is when it was entered, and logging delay = EAT date of `logged_at` minus death date.
- The existing structured/free-text cause is the "logged cause". The "confirmed cause" comes from a submitted death review (below).
- Age groups at death: 0-7 days, 8-30 days, 31 days to 3 months, 3-7 months, 7-24 months, 2 years and over (calendar months from birth date; unknown birth date = no group).
- Drill-down contract: the death list's `total_head` for the same filters equals the dashboard number.

## Death reviews (decision 0020)
- Every new death gets one review per dead animal, status PENDING, due 3 days after it was logged (`logged_at + 3 days`). Reviews start at the go-live date `REVIEWS_START_DATE`. A death logged before it is "not reviewed (pre-review)": no automatic review (even when edited later), and a review an admin opens on it never counts as due or overdue. Without a valid date, reviews are off.
- Stillbirths and abortions get no automatic review; an admin can open one from the dam's breeding cycle ("Review this loss").
- Overdue = not submitted and the due time has passed. Dashboard shows "Reviews due" (not submitted, not yet due) and red "Overdue"; admins also see a banner.
- Only admins fill in reviews. Saving makes it DRAFT. Submit needs a confirmed cause (from the cause list), a cause group and preventable (yes / likely / no), then locks it. A locked review can still be corrected, but every change needs a reason and is logged with before/after values.
- Group review: tick several deaths in Death records (no review yet, or only a pending one) and start one review for all of them.
- Undoing a death removes its pending review, but a draft or submitted review blocks the undo until the review is deleted (with a reason).
- Days sick = death date minus first sick date. Days to treatment = first treatment date minus first sick date. Treatments are prefilled from the farm health log (group treatments covering the animal) and can be edited.
- Reports use the confirmed cause once a review is submitted, otherwise the logged cause. A death event that killed several animals can split across causes, one head per reviewed animal.
- Actions (what to change, owner, due date) stay open until marked done or dropped, also after the review is submitted.
- People (Settings → People) are the staff, vets and others named on reviews. Deactivate, never delete.

## Mortality analytics and cluster alerts (decision 0021)
- The Mortality page has tabs: Overview, Causes, Age, Illness & treatment, Prevention, Discipline and Deaths list. Every number is a count of head and opens the death list showing exactly those deaths.
- Preventable % = reviews marked yes or likely, out of submitted reviews. Sudden % = sudden head out of all head. "Not yet reviewed" leaves out pre-review deaths.
- Cause agreement: among reviewed deaths that had a cause logged, the share where the confirmed cause is the same as the logged cause.
- Young stock lost before weaning = deaths under 7 months (age groups 0-7d, 8-30d, 1-3m and 3-7m).
- Illness: days sick before death in bands. Days from first sick to first treatment come from submitted reviews (the first treatment date minus the first sick date). "Treated" and "treated by" mean the vet or person recorded on the death.
- Prevention at death (group level): for dipping, vaccination and deworming, was the farm's last matching group treatment that covered the animal's species and category within the farm's interval (Farm health → intervals) before the death?
  - Overdue: a schedule exists and the last treatment is too old, or there was none.
  - No schedule: no interval is configured.
  - A death is overdue if any of the three types is overdue.
- Dams with 2 or more offspring deaths: counted through the registered `dam_id`.
- Discipline: days from death to logging; reviews submitted on time (by the due date), out of submitted reviews; prevention actions open and past their due date.
- Sudden-death cluster alert:
  - It opens when sudden deaths on the same farm and species add up to 2 or more head within 7 days, meaning the first and last death are at most 6 days apart. Deaths 7 or more days apart do not trigger.
  - Further sudden deaths within 6 days of an open alert's window join it, so an open alert's window can grow past 7 days until it is acknowledged.
  - Each death is in at most one alert.
  - An admin acknowledges an alert with a note; this closes it. After that, a new alert needs 2 new head.
  - Open alerts show in red on the Dashboard and the Mortality page for everyone.

## Mortality (decisions 0016-0017)
- Year = calendar year (see above).
- At risk for a farm, species and category = head on 1 Jan + births, purchases, gifts in, transfers in and category moves into the category (daily-log category change or weaning, and register transitions such as Ndama to Achishwa) up to the report date. Sales, deaths and other exits are not subtracted. A death counts against the category recorded on the death. Herd and farm totals count each animal once: moves between categories, and transfers between farms in the filter, are not added again.
- Mortality rate = deaths ÷ at risk × 100. Projected full year = deaths so far ÷ days elapsed × days in the year.
- Head on 1 Jan: the year close's opening balances dated 1 Jan when they exist, otherwise rebuilt from events. A scheduled job saves it in `herd_opening` at 00:30 EAT on 1 January; until then reports compute it without saving ("computed (not saved)"). Any change to data dated before a saved 1 Jan (events, daily-log dates, opening balances, including the year close itself, and register transitions) marks that year stale; an admin rebuild refreshes it and clears the flag. Reports never write.
- Targets: an admin sets a target % per year and species, optionally per category (category target first, else the species target).
- Calf loss = registered calves born this year that died before 7 months ÷ registered calves born this year.
- Insights compare each category and each farm with the same point last year. They appear only with at least 5 deaths and a Poisson p-value under 0.05, worst first, at most 5.
