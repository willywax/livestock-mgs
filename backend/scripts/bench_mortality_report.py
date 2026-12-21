"""Time the mortality report service on generated data (decision 0016).

Builds, in a THROWAWAY database: 5 farms, 5,000 registered animals (location history, category
transitions), 3 years (2023-2025) of daily logs with births, deaths, purchases, sales, transfers and
category changes, then times `year_analytics` for a few filter combinations and prints ms per call.

    python -m scripts.bench_mortality_report                      # SQLite in memory
    python -m scripts.bench_mortality_report --url postgresql+asyncpg://postgres@127.0.0.1:5434/bench

Refuses any URL that is not SQLite in memory or a loopback host. It creates tables with create_all
and writes data, so never point it at a real database. Does not use DATABASE_URL.
"""
import argparse
import asyncio
import os
import random
import statistics
import sys
import time
from datetime import date, timedelta

os.environ.setdefault("JWT_SECRET", "bench-only")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")  # database.py builds an engine at import

from sqlalchemy import insert, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from database import Base  # noqa: E402
from models import (  # noqa: E402
    Animal, AnimalAcquisitionType, AnimalLocationHistory, AnimalSex, AnimalStatus, Category, CategoryTransition,
    DailyLog, DeathCause, Event, EventType, Location, OpeningBalance, SpeciesType,
)
from seed_data import get_seed_categories  # noqa: E402
from services.herd_opening import rebuild_herd_opening  # noqa: E402
from services.mortality_analytics import year_analytics  # noqa: E402

FARMS, ANIMALS, START, END = 5, 5000, date(2023, 1, 1), date(2025, 12, 31)


def safe_url(url):
    if url.startswith("sqlite") and ":memory:" in url:
        return True
    return "@127.0.0.1:" in url or "@localhost:" in url


async def build(engine, seed=7):
    rng = random.Random(seed)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        db.add_all(get_seed_categories())
        db.add_all([Location(name=f"Farm {i + 1}") for i in range(FARMS)])
        db.add_all([DeathCause(name=n) for n in ("Disease", "Predator", "Accident", "Unknown")])
        await db.commit()
        farms = (await db.execute(select(Location.id))).scalars().all()
        cats = {}
        for c in (await db.execute(select(Category))).scalars().all():
            cats.setdefault(c.species, []).append(c.id)
        causes = (await db.execute(select(DeathCause.id))).scalars().all()

        balances = [dict(location_id=f, species=sp, category_id=cid, count=rng.randint(20, 200), period_start=START)
                    for f in farms for sp, ids in cats.items() for cid in ids]
        await db.execute(insert(OpeningBalance), balances)

        logs, day = [], START
        while day <= END:
            logs.extend(dict(location_id=f, log_date=day, has_events=True) for f in farms)
            day += timedelta(days=1)
        await db.execute(insert(DailyLog), logs)
        log_rows = (await db.execute(select(DailyLog.id, DailyLog.location_id))).all()

        events = []
        for log_id, farm in log_rows:
            for _ in range(rng.randint(3, 9)):
                sp = rng.choice(list(cats))
                kind = rng.choices([EventType.DEATH, EventType.BIRTH, EventType.BOUGHT, EventType.SOLD,
                                    EventType.TRANSFER, EventType.CATEGORY_CHANGE, EventType.GIFT_IN],
                                   weights=[3, 4, 1, 2, 1, 1, 0.3])[0]
                row = dict(daily_log_id=log_id, event_type=kind, species=sp, count=rng.randint(1, 4),
                           is_stock_event=True, category_id=rng.choice(cats[sp]))
                if kind == EventType.DEATH:
                    row["cause_of_death_id"] = rng.choice(causes + [None])
                elif kind == EventType.TRANSFER:
                    row.update(from_location_id=farm, to_location_id=rng.choice([f for f in farms if f != farm]))
                elif kind == EventType.CATEGORY_CHANGE:
                    row.update(category_id=None, from_category_id=rng.choice(cats[sp]), to_category_id=rng.choice(cats[sp]))
                events.append(row)
        for i in range(0, len(events), 5000):
            await db.execute(insert(Event), events[i:i + 5000])

        animals = []
        for i in range(ANIMALS):
            sp = rng.choice(list(cats))
            born = START - timedelta(days=400) + timedelta(days=rng.randint(0, 1460))
            dead = rng.random() < 0.08
            animals.append(dict(tag_number=f"B{i:05d}", species=sp, category_id=rng.choice(cats[sp]),
                                location_id=rng.choice(farms), sex=rng.choice(list(AnimalSex)),
                                acquisition_type=AnimalAcquisitionType.BORN, acquisition_date=born, birth_date=born,
                                status=AnimalStatus.DEAD if dead else AnimalStatus.ACTIVE, is_temp_tag=False))
        await db.execute(insert(Animal), animals)
        animal_rows = (await db.execute(select(Animal.id, Animal.species, Animal.location_id, Animal.birth_date))).all()
        history, transitions = [], []
        for animal_id, sp, farm, born in animal_rows:
            history.append(dict(animal_id=animal_id, from_location_id=None, to_location_id=farm, moved_date=born))
            if rng.random() < 0.3:
                history.append(dict(animal_id=animal_id, from_location_id=farm, to_location_id=rng.choice(farms),
                                    moved_date=born + timedelta(days=rng.randint(30, 500))))
            if rng.random() < 0.4:
                transitions.append(dict(animal_id=animal_id, from_category_id=rng.choice(cats[sp]),
                                        to_category_id=rng.choice(cats[sp]),
                                        transition_date=min(END, born + timedelta(days=rng.randint(200, 600)))))
        await db.execute(insert(AnimalLocationHistory), history)
        await db.execute(insert(CategoryTransition), transitions)
        await db.commit()
        return dict(logs=len(logs), events=len(events), animals=ANIMALS, transitions=len(transitions),
                    moves=len(history), farms=farms, koo=(await db.execute(select(Category.id).where(
                        Category.species == SpeciesType.CATTLE, Category.name_sw == "Koo"))).scalar_one())


async def main(url, repeats):
    if not safe_url(url):
        print("Refusing: only SQLite in memory or a loopback host is allowed", file=sys.stderr)
        return 2
    kwargs = dict(connect_args={"check_same_thread": False}, poolclass=StaticPool) if url.startswith("sqlite") else {}
    engine = create_async_engine(url, **kwargs)
    started = time.perf_counter()
    info = await build(engine)
    print(f"Built in {time.perf_counter() - started:.1f}s: {info['farms'].__len__()} farms, {info['animals']} animals, "
          f"{info['logs']} daily logs, {info['events']} events, {info['transitions']} transitions, {info['moves']} moves")
    cases = [
        ("whole herd, year 2025 to 31 Dec (week buckets)", dict(location_id=None, species=None, category_id=None,
                                                               as_of=date(2025, 12, 31), bucket=None)),
        ("one farm, cattle", dict(location_id=info["farms"][0], species=SpeciesType.CATTLE, category_id=None,
                                  as_of=date(2025, 12, 31), bucket=None)),
        ("whole herd, daily to 28 Feb", dict(location_id=None, species=None, category_id=None,
                                            as_of=date(2025, 2, 28), bucket=None)),
        ("cattle Koo, month buckets", dict(location_id=None, species=SpeciesType.CATTLE, category_id=info["koo"],
                                           as_of=date(2025, 12, 31), bucket="month")),
    ]
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    worst = {}
    for phase in ("computed (not saved)", "saved"):
        if phase == "saved":  # what the close-year job and the admin rebuild leave behind
            async with maker() as db:
                for year in (2024, 2025):
                    await rebuild_herd_opening(db, year, None)
        print(f"\n1 Jan head {phase}")
        print(f"{'case':<50} {'median ms':>10} {'max ms':>8} {'CPU ms':>8}")
        worst[phase] = 0.0
        for label, params in cases:
            timings, cpu = [], []
            for _ in range(repeats):
                async with maker() as db:
                    t0, c0 = time.perf_counter(), time.process_time()
                    await year_analytics(db, year=2025, **params)
                    timings.append((time.perf_counter() - t0) * 1000)
                    cpu.append((time.process_time() - c0) * 1000)
            worst[phase] = max(worst[phase], max(timings))
            # Wall time is what a user waits; CPU time (median) is steadier on a busy machine.
            print(f"{label:<50} {statistics.median(timings):>10.0f} {max(timings):>8.0f} {statistics.median(cpu):>8.0f}")
    await engine.dispose()
    for phase, ms in worst.items():
        print(f"Slowest call, {phase}: {ms:.0f} ms ({'over' if ms > 1000 else 'under'} the 1 s budget)")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="sqlite+aiosqlite:///:memory:")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.url, args.repeats)))
