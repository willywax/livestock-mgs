# 0018: Live dam productivity and transactional summary caches

Date: 2026-12-22. Status: accepted for `fix/family-productivity`.

Family and reports previously mixed live cycle rows, stored intervals, and inconsistent offspring resolution.
Use `dam_productivity` for all dam productivity figures, with `dam_id` authoritative for registered offspring.
Use `refresh_dam_summary` for stored date/count/interval compatibility caches inside every relevant write transaction.
No new schema is needed; intervals are stored on cycles, not on the dam.

Family retains lifetime `productivity` and adds `productivity_this_year`, year and as-of date. Weaned percentage uses
all live-born calves. Abortions, stillbirths and offspring deaths before weaning are separate counts. Source backfills
establish missing history; `recompute_dam_summaries --dry-run` previews cache repairs and is idempotent.

This supersedes decision 0015's productivity denominator, sale-price precedence and cycle-first offspring attribution,
and the retained stored-date baseline in decision 0013. Relevant daily-log register changes now share the stock/event
transaction, superseding their best-effort boundary in decision 0009. Unexpected sync errors roll the request back;
unresolved tags retain their warnings. Bulk result imports retain per-item savepoints.

See [diagnosis, mutation paths, definitions and repair procedure](../FAMILY_PRODUCTIVITY.md).
