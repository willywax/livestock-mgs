# 0015: Animal Family tab and audited "Set dam"

Date: 2026-12-21. Status: accepted (branch `feat/family-tab`, built on the uncommitted `feat/cycle-outcome` work).

## Context
The animal page listed offspring inside the Breeding tab, from `reproductive-history`: live registered calves only, with no stillbirths, abortions, twin grouping, sale or death detail. There was no view of a dam's productivity or of siblings, and a wrong dam could be fixed only by editing the free-text `mother_tag`, which leaves no audit trail.

## Decision
- Tabs: Overview (notes, movement history) · Family · Breeding (females at breeding age, with no birth date, or with any cycle) · Health (BCS, health timeline items) · Timeline (activity and daily-log views). The old offspring card is removed from Breeding.
- `GET /api/animals/{id}/family` (any role), `services/family.py`:
  - **Dam:** `dam_id`, else `mother_tag` naming exactly one female of the same species at the calf's farm (the register's rule). **Sire:** always "Not recorded" (`father_tag` is free text and is not shown).
  - **Offspring (females):** one group per CALVED or ABORTED cycle (`cycle_result`, decision 0014), newest first. Twins are one group, stillbirths are rows without a tag, an abortion is a group with no calves. Children linked only by `dam_id`/`mother_tag` get a NO_RECORD group and are not counted in productivity.
  - **Weaned:** the base is registered live calves born at least 7 months ago. A calf is weaned if active or transferred, or if it left (sold, died, missing) at 7 months or older; the exit date is the daily-log event date, else `status_changed_at`.
  - **Sale price:** `sale_details.price_per_head`, else total ÷ event count. GIFT_OUT is not a sale.
- `POST /api/animals/{id}/dam` (ADMIN): `tag_match` must find exactly one female of the same species (not the animal itself). She may not descend from the animal, and must be at least one gestation older (cattle 283 days, sheep/goats 150). When either birth date is unknown, the change is allowed and recorded with `age_checked = false`. The route writes `dam_id`, `mother_tag` and one `animal_dam_changes` row in one transaction. Cycles, stock and `lifetime_calvings` are not touched.
- New table `animal_dam_changes`: an additive table created by `create_all`, the same owner-approved exception as `reproductive_cycle_changes` (0014).

## Consequences
Apply `backend/migrations/add_animal_dam_changes.sql` on the test DB first. Rollback: drop the table (only audit rows are lost). Limitations are listed in docs/KNOWN_ISSUES.md under "Family tab".
