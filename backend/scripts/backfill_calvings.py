"""Backfill calving cycles from calves with a dam and a birth date (services/calving.py).

Run from backend/ after applying migrations/add_cycle_source.sql:
    python -m scripts.backfill_calvings --dry-run   # counts only, rolls back
    python -m scripts.backfill_calvings             # writes, one transaction

Uses DATABASE_URL from the environment. It runs no startup DDL or seeding. Point it at the test DB
first. Idempotent: a second run creates nothing.
"""
import argparse
import asyncio
import sys

from database import async_session_maker, engine
from services.calving import backfill_calvings

LABELS = {
    "dams_from_birth_event": "Dams inferred from daily-log BIRTH events",
    "dams_from_mother_tag": "Dams inferred from the calf's mother_tag",
    "dams_ambiguous": "Calves skipped: BIRTH event names several dams",
    "dams_rejected": "Calves skipped: matched dam not a valid mother (species/sex/age)",
    "birth_dates_filled": "Birth dates filled (BIRTH log date or BORN acquisition date)",
    "calves_linked": "Calves linked to a calving",
    "calves_linked_to_existing": "  of which joined an existing cycle (within 2 days)",
    "calvings_created": "Calving cycles created (source BACKFILL)",
    "twin_calvings_created": "  of which twins or more",
    "dams_recomputed": "Dams recomputed (intervals, lifetime_calvings, last_calving_date)",
    "calfless_birth_events_not_backfilled": "Not backfilled: BIRTH events with a dam but no calf animal",
    "standalone_calvings_not_backfilled": "Not backfilled: standalone CALVING events with no cycle",
}


async def main(dry_run: bool) -> int:
    async with async_session_maker() as db:
        try:
            stats = await backfill_calvings(db)
            if dry_run:
                await db.rollback()
            else:
                await db.commit()
        except Exception:
            await db.rollback()
            raise
    await engine.dispose()
    print("DRY RUN: nothing written" if dry_run else "Committed")
    for key, label in LABELS.items():
        print(f"{stats.get(key, 0):>8}  {label}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print counts and roll back")
    sys.exit(asyncio.run(main(parser.parse_args().dry_run)))
