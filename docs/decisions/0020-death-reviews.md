# 0020: Death reviews and people

Date: 2026-12-23 · Branch `feat/death-review` (roadmap R22; builds on decision 0019)

## Context
Decision 0019 made every new death tagged and structured, and left review placeholders in the death list. The ranch needs each death looked at within days, with a confirmed cause, whether it was preventable, and follow-up actions, and the mortality reports should use the confirmed cause once someone has checked it.

## Decision
1. **One review per dead animal, created automatically.** Every DEATH write path (batch log, single event, event edit, animal page, register status edit) calls `services/death_reviews.sync_pending_reviews` inside the death's own transaction. Each linked animal gets a `PENDING` review due `events.logged_at + 3 days`. Stillbirths and abortions are not DEATH events and get no automatic review; an admin opens one by hand from the dam's breeding cycle (`death_review_deaths.cycle_id`, no FK, because a reverted abortion can remove the cycle).
2. **Undo is blocked by real review work.** Deleting a death, changing it to another type or removing an animal from it removes that death's `PENDING` review silently, but returns 409 if the review is `DRAFT` or `SUBMITTED`: "Delete the review first". Deleting a draft or submitted review needs a reason. The change log (`death_review_changes`) has no FK to the review, so it outlives a deletion.
3. **Group reviews.** An admin ticks deaths in the death list and opens one review for all of them. Chosen deaths may have no review or a `PENDING` one; pending reviews are merged in (logged as deleted, reason "Merged into a group review") and the group review keeps the earliest due date. A death belongs to at most one review (partial unique indexes on `death_review_deaths`).
4. **Submit and lock.** Saving the form moves `PENDING` to `DRAFT`. Submit needs `confirmed_cause_id`, `cause_group` and `preventable`; it sets `SUBMITTED`, `locked`, `submitted_at/by`. A locked review can still be changed, but only with a reason; each change is logged with before/after values of the changed fields, and the required fields cannot be cleared. Actions and evidence files stay editable after submit (closing an action is the point); those changes are logged without a reason.
5. **Confirmed cause comes from the cause list.** `confirmed_cause_id` references `death_causes`, the list the logged cause uses; `confirmed_cause` is optional free text. Only `SUBMITTED` reviews change reports.
6. **Reports split an event's head by cause.** `services/death_reviews.cause_heads` gives each death event a list of (cause, head): one head per reviewed animal under its confirmed cause, a reviewed untagged remainder moves all of its head, the rest keeps the logged cause. The mortality report `by_cause`, the year analytics cause matrix and insights, and the death list (`cause_id` filter, now applied per row) all use it, so drill-down totals still match (tests).
7. **Overdue** = not `SUBMITTED` and now is later than `due_at`. It is computed on read, never stored. The Dashboard shows "Reviews due" and "Overdue" counts to everyone and an overdue banner to admins.
8. **Treatment prefill.** No per-animal treatment records exist (decision 0019), so the form offers the farm's health events (product, dosage, date) for the animal's species and category between first sick (else `sick_since`, else 30 days before) and the death, saved as `HEALTH_LOG` rows that stay editable. The animal's health notes are shown for reference only.
9. **People** (`people`) are a plain list for "treated by" and action owners: admin creates and edits, any role reads, deactivate instead of delete.
10. **Plain strings, not PostgreSQL enums**, for every status and choice column, checked in the service. New values need no enum migration.
11. **Go-live date** (added on `chore/release-2026-12`). Reviews start at `REVIEWS_START_DATE` (EAT date). A death whose `logged_at` (else `created_at`) falls before it is pre-review: it never gets an automatic review, even when edited later, and a review an admin opens on it never counts as due or overdue (birth losses use the cycle's date). The date compared is when the death was logged, not when it happened, so a back-dated death entered after go-live is reviewed. Unset or invalid means reviews are off: fail safe, no flood of overdue reviews.
12. **Storage.** Review files reuse the animal-photo Google Cloud Storage helpers, now in `services/gcs_storage.py` (routers cannot import each other). PDF is accepted for vet and lab reports.

## Who can do what
Any signed-in role reads reviews, the summary counts and people. Only admins create, edit, submit or delete reviews, manage actions and files, and manage people.

## Not built
No reminders or notifications for overdue reviews. No backfill: no review rows are ever created for pre-review deaths. No reopen (unlock) action: a submitted review is changed with a reason instead. Deaths logged before this release get no automatic review (an admin can open one from the death record). A register status edit from DEAD back to ACTIVE leaves the death event, and so its review, in place (KNOWN_ISSUES).

## Consequences
Seven new tables (`migrations/add_death_reviews.sql`, also created by `create_all` at startup); nothing existing changes. Apply on `dev-ai` first. Rollback: revert the branch; the tables can stay, nothing else reads them.
