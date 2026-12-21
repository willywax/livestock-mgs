"""Apply past daily-log and Reproduction-page abortions to cycles (services/abortion_backfill.py).

Run from backend/ after applying migrations/add_cycle_outcome.sql:
    python -m scripts.backfill_abortions            # DRY RUN (default): counts only, rolls back
    python -m scripts.backfill_abortions --apply    # writes, one transaction

Uses DATABASE_URL from the environment. It runs no startup DDL or seeding. Point it at the test or
dev DB first. Idempotent: a second run closes and creates nothing. Changes are logged with source
BACKFILL under the inactive "system" user (created on first run).
"""
import argparse
import asyncio
import sys

from database import async_session_maker, engine
from services.abortion_backfill import backfill_abortions


async def main(apply: bool) -> int:
    async with async_session_maker() as db:
        try:
            stats = await backfill_abortions(db)
            if apply:
                await db.commit()
            else:
                await db.rollback()
        except Exception:
            await db.rollback()
            raise
    await engine.dispose()
    print("Committed" if apply else "DRY RUN: nothing written (use --apply to write)")
    print(f"{stats['closed']:>8}  In-progress cycles closed as ABORTED")
    print(f"{stats['created']:>8}  ABORTED cycles created (no in-progress cycle started before the abortion)")
    print(f"{stats['skipped']:>8}  Skipped")
    for reason, count in sorted(stats["skipped_reasons"].items(), key=lambda kv: -kv[1]):
        print(f"{count:>12}  {reason}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    parser.add_argument("--dry-run", action="store_true", help="the default; accepted for clarity")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("choose --apply or --dry-run, not both")
    sys.exit(asyncio.run(main(args.apply)))
