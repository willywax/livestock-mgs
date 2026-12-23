"""Read-only death diagnosis: how many death records have no linked animal. Never writes.

Run from backend: python -m scripts.diagnose_deaths
Requires an explicitly supplied DATABASE_URL (dev-ai or the test DB). Does not load .env or run startup/seeds.
"""
import asyncio
import os

from sqlalchemy import and_, exists, func, select

PATHS = """Death write paths (all call services.death_logging.validate_death):
  POST /api/daily-logs                 batch log, tags via AnimalTagPicker -> tag_match
  POST /api/daily-logs/{id}/events     single event on a log
  PUT  /api/events/{id}                edit (keeps the animal this event already killed)
  PUT  /api/daily-logs/{id}            moving a log re-validates its deaths at the new farm/date
  POST /api/animals/{id}/death         animal page "Record death"
  PUT  /api/animals/{id} status=dead   register edit, routed through the same save
Imports (animals bulk CSV, opening balances, locations, PD tests) never write deaths."""


async def diagnose(db):
    from models import DailyLog, Event, EventAnimalLink, EventType
    linked = exists().where(and_(EventAnimalLink.event_id == Event.id, EventAnimalLink.role == 'subject',
                                 EventAnimalLink.is_active.is_(True)))
    rows = (await db.execute(
        select(Event.species, linked.label('linked'), func.count(Event.id), func.coalesce(func.sum(Event.count), 0),
               func.count(Event.death_type), func.min(DailyLog.log_date), func.max(DailyLog.log_date))
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(Event.event_type == EventType.DEATH)
        .group_by(Event.species, linked).order_by(Event.species, linked))).all()
    return [dict(species=r[0].value, linked=bool(r[1]), events=r[2], head=int(r[3]), typed=r[4],
                 first=r[5], last=r[6]) for r in rows]


async def main():
    if not os.environ.get('DATABASE_URL'):
        raise SystemExit('Set DATABASE_URL explicitly to the verified target database first.')
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    from database import async_session_maker, engine
    print(PATHS, end='\n\n')
    try:
        async with async_session_maker() as db:
            rows = await diagnose(db)
            await db.rollback()
    finally:
        await engine.dispose()
    print(f"{'species':8} {'animal':9} {'events':>7} {'head':>6} {'typed':>6}  dates")
    for r in rows:
        print(f"{r['species']:8} {'linked' if r['linked'] else 'untagged':9} {r['events']:>7} {r['head']:>6} "
              f"{r['typed']:>6}  {r['first']} .. {r['last']}")
    untagged = [r for r in rows if not r['linked']]
    print(f"\nDeaths with no linked animal: {sum(r['events'] for r in untagged)} events, "
          f"{sum(r['head'] for r in untagged)} head.")
    return rows


if __name__ == '__main__':
    asyncio.run(main())
