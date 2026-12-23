"""Rebuild stored dam summaries from live records; use --dry-run to report and roll back.

Run from backend: python -m scripts.recompute_dam_summaries --dry-run
Requires an explicitly supplied DATABASE_URL. Does not load .env or run startup/seeds.
"""
import argparse
import asyncio
import os

from sqlalchemy import select


async def recompute_dam_summaries(db):
    """Caller owns the transaction. Count dams with any changed summary/interval cache."""
    from models import Animal, AnimalSex
    from services.dam_productivity import refresh_dam_summary
    ids = (await db.scalars(select(Animal.id).where(Animal.sex == AnimalSex.FEMALE).order_by(Animal.id))).all()
    changed = 0
    for dam_id in ids:
        changed += await refresh_dam_summary(db, dam_id)
    return dict(checked=len(ids), changed=changed)


async def main(dry_run=False):
    if not os.environ.get('DATABASE_URL'):
        raise SystemExit('Set DATABASE_URL explicitly to the verified target database first.')
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    from database import async_session_maker, engine
    try:
        async with async_session_maker() as db:
            try:
                stats = await recompute_dam_summaries(db)
                if dry_run:
                    await db.rollback()
                else:
                    await db.commit()
            except Exception:
                await db.rollback()
                raise
        print(f"{'DRY RUN (rolled back)' if dry_run else 'Committed'}: "
              f"{stats['changed']} dams changed / {stats['checked']} checked")
        return stats
    finally:
        await engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dry-run', action='store_true', help='calculate changes and roll back')
    asyncio.run(main(parser.parse_args().dry_run))
