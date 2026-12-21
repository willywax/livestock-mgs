"""Head on 1 January per farm/species/category (decision 0016).

Source, per (farm, species):
1. Opening balances dated exactly 1 Jan of the year (the year close) are taken as-is.
2. Otherwise the event snapshot at 31 Dec of the year before, plus register category transitions
   (which change stock_levels directly and write no event) up to that day.

`get_herd_opening` reads saved `herd_opening` rows, or computes them and saves them the first time
(insert-or-skip, so concurrent first requests are safe). `rebuild_herd_opening` replaces a year.
"""
from datetime import date, timedelta
from typing import Dict, Optional, Tuple

from models import (
    Animal, AnimalLocationHistory, CategoryTransition, HerdOpening, OpeningBalance, SpeciesType,
)
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.stock_snapshot import build_stock_snapshot

Key = Tuple[int, SpeciesType, int]  # (location_id, species, category_id)

SOURCE_OPENING = "opening_balance"
SOURCE_RECONSTRUCTED = "reconstructed"


def location_on(history, fallback_location_id, day):
    """Farm of an animal on `day` from its ordered move log; fallback = its current farm."""
    location = None
    for row in history:
        if row.moved_date <= day:
            location = row.to_location_id
        else:
            if location is None and row.from_location_id is not None:
                location = row.from_location_id
            break
    return location if location is not None else fallback_location_id


async def transition_moves(db: AsyncSession, date_from: Optional[date], date_to: date):
    """Register category transitions in [date_from, date_to] as (day, location, species, from_cat, to_cat)."""
    query = (select(CategoryTransition, Animal.species, Animal.location_id)
             .join(Animal, CategoryTransition.animal_id == Animal.id)
             .where(CategoryTransition.transition_date <= date_to))
    if date_from is not None:
        query = query.where(CategoryTransition.transition_date >= date_from)
    rows = (await db.execute(query.order_by(CategoryTransition.transition_date, CategoryTransition.id))).all()
    if not rows:
        return []
    animal_ids = {row[0].animal_id for row in rows}
    history = {}
    for move in (await db.execute(
            select(AnimalLocationHistory).where(AnimalLocationHistory.animal_id.in_(animal_ids))
            .order_by(AnimalLocationHistory.moved_date, AnimalLocationHistory.id))).scalars().all():
        history.setdefault(move.animal_id, []).append(move)
    return [(t.transition_date, location_on(history.get(t.animal_id, []), current, t.transition_date),
             species, t.from_category_id, t.to_category_id)
            for t, species, current in rows]


async def reconstruct_opening(db: AsyncSession, year: int) -> Dict[Key, Tuple[int, str]]:
    """Compute 1 Jan head for every farm without saving: {key: (head, source)}."""
    jan1 = date(year, 1, 1)
    closed = {}
    for row in (await db.execute(select(OpeningBalance).where(OpeningBalance.period_start == jan1))).scalars().all():
        closed.setdefault((row.location_id, row.species), {})[row.category_id] = row.count

    snapshot = await build_stock_snapshot(db, jan1 - timedelta(days=1))
    current = {key: dict(value) for key, value in snapshot.items()}
    for day, loc, species, from_cat, to_cat in await transition_moves(db, None, jan1 - timedelta(days=1)):
        for cat, delta in ((from_cat, -1), (to_cat, 1)):
            entry = current.setdefault((loc, species, cat), {"count": 0, "start": date.min})
            if day >= entry["start"]:  # an opening balance dated after the transition supersedes it
                entry["count"] += delta

    result = {}
    for (loc, species, cat), value in current.items():
        if (loc, species) not in closed:
            result[(loc, species, cat)] = (value["count"], SOURCE_RECONSTRUCTED)
    for (loc, species), categories in closed.items():
        for cat, head in categories.items():
            result[(loc, species, cat)] = (head, SOURCE_OPENING)
    return result


def _insert(db):
    if db.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert


async def _save(db, year, computed, user_id):
    insert = _insert(db)
    rows = [dict(year=year, location_id=loc, species=species, category_id=cat, head=head,
                 source=source, computed_by=user_id)
            for (loc, species, cat), (head, source) in sorted(computed.items(), key=lambda item: (item[0][0], item[0][1].value, item[0][2]))]
    for row in rows:
        await db.execute(insert(HerdOpening).values(**row).on_conflict_do_nothing(
            index_elements=[HerdOpening.year, HerdOpening.location_id, HerdOpening.species, HerdOpening.category_id]))


async def _load(db, year):
    rows = (await db.execute(select(HerdOpening).where(HerdOpening.year == year))).scalars().all()
    return {(row.location_id, row.species, row.category_id): (row.head, row.source) for row in rows}


async def get_herd_opening(db: AsyncSession, year: int, user_id: Optional[int] = None,
                           today: Optional[date] = None) -> Dict[Key, Tuple[int, str]]:
    """Saved 1 Jan rows for `year`; computed and saved on first use. A future year is never saved."""
    stored = await _load(db, year)
    if stored:
        # A year close entered after the rows were saved wins: rebuild when a farm/species now has
        # 1 Jan opening balances but its saved rows were reconstructed from events.
        closed = set((await db.execute(select(OpeningBalance.location_id, OpeningBalance.species)
                                       .where(OpeningBalance.period_start == date(year, 1, 1)).distinct())).all())
        stale = any(source != SOURCE_OPENING and (loc, species) in closed
                    for (loc, species, _cat), (_head, source) in stored.items())
        if not stale:
            return stored
        return await rebuild_herd_opening(db, year, user_id)
    computed = await reconstruct_opening(db, year)
    if computed and date(year, 1, 1) <= (today or date.today()):
        try:
            await _save(db, year, computed, user_id)
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        return await _load(db, year)
    return computed


async def rebuild_herd_opening(db: AsyncSession, year: int, user_id: Optional[int]) -> Dict[Key, Tuple[int, str]]:
    """Replace a year's saved rows with a fresh computation, in one transaction."""
    computed = await reconstruct_opening(db, year)
    try:
        await db.execute(delete(HerdOpening).where(HerdOpening.year == year))
        await _save(db, year, computed, user_id)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return await _load(db, year)
