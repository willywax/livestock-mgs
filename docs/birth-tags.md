# Birth tags

`feat/birth-tags` builds on `fix/tag-search`. Apply `backend/migrations/add_tag_search_indexes.sql` outside a transaction (it creates indexes concurrently), then `backend/migrations/add_birth_tags.sql` before deploying this branch. The latter is additive and rerunnable; it does not infer dams or offspring for historical records. Configure `TEMP_TAG_MAX_DAYS=45` in the backend environment.

All new births use `services/births.py`, including daily-log create/add/edit, reproductive cycle create/update, standalone calving events, born-animal registration, and born rows in CSV imports. Count-only births now return HTTP 422. A dam must resolve uniquely through the shared tag matcher among active females of the same species at the birth farm.

Each offspring supplies `outcome` (`LIVE` or `STILLBIRTH`) and `sex` (`male` or `female`). Live offspring need either `tag` or explicit `temp: true`. Stillbirth tags are optional and produce no animal. Multiple offspring share one cycle. Saves persist the dam, birth farm, birth date, offspring links, calving outcome, interval, and dam totals in the caller's transaction.

CSV born rows require `mother_tag`; use `temp=true` for an untagged live offspring and `outcome=STILLBIRTH` for a stillbirth. Rows with the same dam and birth date append offspring to one calving. The downloaded template includes these columns. Reimporting a real tag already in use is rejected; imports do not silently deduplicate births.

Animals → To tag lists active temporary-tag animals with no active permanent identifier. Age is measured from birth date (acquisition date for older records without a birth date). Amber begins at 30 days; red begins after the configured maximum. Retagging retains the temporary identifier as inactive history.

Registered offspring cannot be removed by deleting their birth or changing it to another event type. Correct their sex through the animal register. Daily logs containing a structured birth cannot change farm or date. These guards prevent orphaned animal and stock records; historical unstructured records retain their existing representation.

Historical calves: `feat/calving` adds `scripts/backfill_calvings.py`, which infers unambiguous dams for old calves and creates their calving cycles (decision 0013). This replaces the "do not infer historical dams" rule above for that script only; `add_birth_tags.sql` still infers nothing.
