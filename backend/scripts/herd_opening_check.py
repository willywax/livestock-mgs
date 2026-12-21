"""Print the rebuilt head on 1 January against current stock balances, for checking (decision 0016).

Run from backend/:
    python -m scripts.herd_opening_check --year 2026

Read-only: it saves nothing (the session is rolled back) and runs no startup DDL or seeding.
Uses DATABASE_URL from the environment. It does not need the herd_opening table.

Columns per farm / species / category:
  jan1      head on 1 Jan as the mortality report computes it (services/herd_opening.py)
  src       O = 1 Jan opening balances (year close), R = rebuilt from events and register transitions
  net       net stock change from 1 Jan to today (events + register category transitions)
  expected  jan1 + net
  stock     current stock_levels.current_count
  diff      stock - expected (non-zero = the two disagree; see the notes printed at the end)
"""
import argparse
import asyncio
import sys
from datetime import date

from database import async_session_maker, engine
from models import Category, DailyLog, Event, Location, OpeningBalance, StockLevel
from sqlalchemy import select

from services.herd_opening import SOURCE_OPENING, reconstruct_opening, transition_moves
from services.stock import event_stock_adjustments


async def collect(db, year):
    jan1, today = date(year, 1, 1), date.today()
    opening = await reconstruct_opening(db, year)
    net = {}
    events = (await db.execute(select(Event, DailyLog.log_date, DailyLog.location_id)
                               .join(DailyLog, Event.daily_log_id == DailyLog.id)
                               .where(DailyLog.log_date >= jan1, DailyLog.log_date <= today))).all()
    for event, _day, log_loc in events:
        for loc, species, cat, delta in event_stock_adjustments(event, log_loc):
            net[(loc, species, cat)] = net.get((loc, species, cat), 0) + delta
    for _day, loc, species, from_cat, to_cat in await transition_moves(db, jan1, today):
        net[(loc, species, from_cat)] = net.get((loc, species, from_cat), 0) - 1
        net[(loc, species, to_cat)] = net.get((loc, species, to_cat), 0) + 1
    stock = {(r.location_id, r.species, r.category_id): r.current_count
             for r in (await db.execute(select(StockLevel))).scalars().all()}
    later_openings = (await db.execute(select(OpeningBalance).where(OpeningBalance.period_start > jan1))).scalars().all()
    farms = {r.id: r.name for r in (await db.execute(select(Location))).scalars().all()}
    categories = {r.id: r.name_sw for r in (await db.execute(select(Category))).scalars().all()}
    return opening, net, stock, later_openings, farms, categories


async def main(year: int) -> int:
    async with async_session_maker() as db:
        try:
            opening, net, stock, later, farms, categories = await collect(db, year)
        finally:
            await db.rollback()
    await engine.dispose()

    keys = sorted(set(opening) | set(net) | set(stock),
                  key=lambda k: (farms.get(k[0], ""), k[1].value, categories.get(k[2], "")))
    header = f"{'farm':<22} {'species':<7} {'category':<16} {'jan1':>6} src {'net':>6} {'expected':>8} {'stock':>6} {'diff':>6}"
    print(f"Head on 1 Jan {year} vs current balances (today {date.today()})")
    print(header)
    print("-" * len(header))
    totals = [0, 0, 0, 0]
    mismatches = 0
    for key in keys:
        head, source = opening.get(key, (0, ""))
        change = net.get(key, 0)
        current = stock.get(key, 0)
        expected = head + change
        if not (head or change or current):
            continue
        diff = current - expected
        mismatches += diff != 0
        totals = [totals[0] + head, totals[1] + change, totals[2] + expected, totals[3] + current]
        src = "O" if source == SOURCE_OPENING else "R" if source else "-"
        print(f"{farms.get(key[0], key[0])!s:<22.22} {key[1].value:<7} {categories.get(key[2], key[2])!s:<16.16} "
              f"{head:>6} {src:^3} {change:>6} {expected:>8} {current:>6} {diff:>6}")
    print("-" * len(header))
    print(f"{'TOTAL':<47} {totals[0]:>6}     {totals[1]:>6} {totals[2]:>8} {totals[3]:>6} {totals[3] - totals[2]:>6}")
    print(f"\n{mismatches} row(s) where current stock differs from 1 Jan + net change.")
    if later:
        print(f"Note: {len(later)} opening balance row(s) are dated after 1 Jan {year}; reports reset to them, "
              "so rows they cover can differ here by design.")
    print("Other causes of a difference: stock_levels edited outside events, or events dated after today.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--year", type=int, default=date.today().year)
    sys.exit(asyncio.run(main(parser.parse_args().year)))
