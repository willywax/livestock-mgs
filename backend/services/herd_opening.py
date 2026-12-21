"""Head on 1 January per farm/species/category (decision 0016).

Source, per (farm, species):
1. Opening balances dated exactly 1 Jan of the year (the year close) are taken as-is.
2. Otherwise the event snapshot at 31 Dec of the year before, plus register category transitions
   (which change stock_levels directly and write no event) up to that day.

Writes happen only in `rebuild_herd_opening` (admin route) and `close_year` (scheduled job).
`load_herd_opening` (reports) never writes: with no saved rows it computes in memory.

`_mark_stale` (a before_flush listener on every Session) sets `stale = true`, in the same flush and so
the same transaction, on saved years whose 1 Jan head may have changed: any Event, DailyLog,
OpeningBalance or CategoryTransition added, changed or deleted with a date before that 1 Jan (an
opening balance dated exactly 1 Jan also counts). Bulk update()/delete() statements bypass it.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from models import (
    Animal, AnimalLocationHistory, CategoryTransition, DailyLog, Event, EventType, HerdOpening, OpeningBalance, SpeciesType,
)
from sqlalchemy import delete, event as sa_event, inspect as sa_inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


Key = Tuple[int, SpeciesType, int]  # (location_id, species, category_id)

# Only the Event columns event_stock_adjustments reads. Rows (not ORM objects) keep a 3-year
# history fast: building ~60k Event instances took over a second (scripts/bench_mortality_report.py).
STOCK_EVENT_COLUMNS = (
    Event.id, Event.event_type, Event.species, Event.category_id, Event.count, Event.is_stock_event,
    Event.offspring, Event.from_location_id, Event.to_location_id, Event.from_category_id, Event.to_category_id,
)


_MOVE_TYPES = frozenset((EventType.CATEGORY_CHANGE, EventType.WEANING))
_IN_TYPES = frozenset((EventType.BIRTH, EventType.GIFT_IN, EventType.BOUGHT))
_OUT_TYPES = frozenset((EventType.DEATH, EventType.SOLD, EventType.MISSING, EventType.GIFT_OUT))
# Event types for which event_stock_adjustments can return anything.
STOCK_TYPES = tuple(_MOVE_TYPES | _IN_TYPES | _OUT_TYPES | {EventType.TRANSFER})


def stock_deltas(event, log_location_id):
    """Same list as services.stock.event_stock_adjustments(event, log_location_id), zero deltas included,
    without its per-call overhead (it runs for every event of the whole history in a 1 Jan rebuild).
    tests/test_mortality_analytics.py::test_stock_deltas_match_event_stock_adjustments keeps them equal."""
    if not event.is_stock_event:
        return ()
    kind = event.event_type
    if kind == EventType.BIRTH and event.offspring:
        return [(log_location_id, event.species, row['category_id'], 1)
                for row in event.offspring if row['outcome'] == 'LIVE']
    if kind == EventType.TRANSFER:
        out = []
        if event.from_location_id and event.category_id:
            out.append((event.from_location_id, event.species, event.category_id, -event.count))
        if event.to_location_id and event.category_id:
            out.append((event.to_location_id, event.species, event.category_id, event.count))
        return out
    if kind in _MOVE_TYPES:
        out = []
        if event.from_category_id:
            out.append((log_location_id, event.species, event.from_category_id, -event.count))
        if event.to_category_id:
            out.append((log_location_id, event.species, event.to_category_id, event.count))
        return out
    if kind in _IN_TYPES:
        return [(log_location_id, event.species, event.category_id, event.count)] if event.category_id else ()
    if kind in _OUT_TYPES:
        return [(log_location_id, event.species, event.category_id, -event.count)] if event.category_id else ()
    return ()


async def snapshots_at(db: AsyncSession, cutoffs, with_transitions: bool = False) -> Dict[date, dict]:
    """Stock snapshot at each cutoff date in ONE chronological pass over history.

    Without transitions, each result equals services.stock_snapshot.build_stock_snapshot(db, cutoff) for
    all farms (tests/test_mortality_analytics.py checks it). An opening balance resets its key on its
    date, before that day's events, which is the same as the snapshot skipping events dated before the
    latest opening. With transitions, register category transitions are applied the same way.
    """
    cutoffs = sorted(set(cutoffs))
    if not cutoffs:
        return {}
    last = cutoffs[-1]
    items = []  # (day, order, tiebreak, kind, payload); order: openings, then events, then transitions
    for row in (await db.execute(
            select(OpeningBalance.location_id, OpeningBalance.species, OpeningBalance.category_id,
                   OpeningBalance.count, OpeningBalance.period_start)
            .where(OpeningBalance.period_start <= last))).all():
        items.append((row.period_start, 0, 0, "opening", row))
    # Only events that can change stock (stock_deltas returns nothing for the rest); executed on the
    # connection to skip ORM result processing.
    for row in (await (await db.connection()).execute(
            select(*STOCK_EVENT_COLUMNS, DailyLog.log_date, DailyLog.location_id.label("log_location_id"))
            .join(DailyLog, Event.daily_log_id == DailyLog.id)
            .where(DailyLog.log_date <= last, Event.is_stock_event.is_(True), Event.event_type.in_(STOCK_TYPES)))).all():
        items.append((row.log_date, 1, row.id, "event", row))
    if with_transitions:
        for index, move in enumerate(await transition_moves(db, None, last)):
            items.append((move[0], 2, index, "transition", move))
    items.sort(key=lambda item: item[:3])

    current, result, pending = {}, {}, list(cutoffs)

    def capture_until(day):
        while pending and (day is None or day > pending[0]):
            result[pending.pop(0)] = {key: dict(value) for key, value in current.items()}

    def apply(key, day, delta):
        entry = current.setdefault(key, {"count": 0, "start": date.min})
        if day >= entry["start"]:
            entry["count"] += delta

    for day, _order, _tie, kind, payload in items:
        capture_until(day)
        if kind == "opening":
            current[(payload.location_id, payload.species, payload.category_id)] = {
                "count": payload.count, "start": payload.period_start}
        elif kind == "event":
            for loc, species, cat, delta in stock_deltas(payload, payload.log_location_id):
                apply((loc, species, cat), day, delta)
        else:
            _day, loc, species, from_cat, to_cat = payload
            apply((loc, species, from_cat), day, -1)
            apply((loc, species, to_cat), day, 1)
    capture_until(None)
    return result

SOURCE_OPENING = "opening_balance"
SOURCE_RECONSTRUCTED = "reconstructed"
EAT = timezone(timedelta(hours=3))  # East Africa Time, no daylight saving


def eat_today() -> date:
    """Today on the ranch. Cloud Run runs in UTC, which is still the previous day from 21:00."""
    return datetime.now(EAT).date()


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
    query = (select(CategoryTransition.animal_id, CategoryTransition.transition_date,
                    CategoryTransition.from_category_id, CategoryTransition.to_category_id,
                    Animal.species, Animal.location_id)
             .join(Animal, CategoryTransition.animal_id == Animal.id)
             .where(CategoryTransition.transition_date <= date_to))
    if date_from is not None:
        query = query.where(CategoryTransition.transition_date >= date_from)
    rows = (await db.execute(query.order_by(CategoryTransition.transition_date, CategoryTransition.id))).all()
    if not rows:
        return []
    animal_ids = {row.animal_id for row in rows}
    history = {}
    for move in (await db.execute(
            select(AnimalLocationHistory.animal_id, AnimalLocationHistory.moved_date,
                   AnimalLocationHistory.from_location_id, AnimalLocationHistory.to_location_id)
            .where(AnimalLocationHistory.animal_id.in_(animal_ids))
            .order_by(AnimalLocationHistory.moved_date, AnimalLocationHistory.id))).all():
        history.setdefault(move.animal_id, []).append(move)
    return [(t.transition_date, location_on(history.get(t.animal_id, []), t.location_id, t.transition_date),
             t.species, t.from_category_id, t.to_category_id)
            for t in rows]


async def reconstruct_openings(db: AsyncSession, years) -> Dict[int, Dict[Key, Tuple[int, str]]]:
    """Compute 1 Jan head for every farm, for several years in one pass, without saving."""
    years = sorted(set(years))
    if not years:
        return {}
    jan1s = [date(year, 1, 1) for year in years]
    closed = {}
    for row in (await db.execute(select(OpeningBalance.location_id, OpeningBalance.species, OpeningBalance.category_id,
                                        OpeningBalance.count, OpeningBalance.period_start)
                                 .where(OpeningBalance.period_start.in_(jan1s)))).all():
        closed.setdefault(row.period_start.year, {}).setdefault((row.location_id, row.species), {})[row.category_id] = row.count
    snapshots = await snapshots_at(db, [jan1 - timedelta(days=1) for jan1 in jan1s], with_transitions=True)
    results = {}
    for year, jan1 in zip(years, jan1s):
        year_closed = closed.get(year, {})
        result = {}
        for (loc, species, cat), value in snapshots[jan1 - timedelta(days=1)].items():
            if (loc, species) not in year_closed:
                result[(loc, species, cat)] = (value["count"], SOURCE_RECONSTRUCTED)
        for (loc, species), categories in year_closed.items():
            for cat, head in categories.items():
                result[(loc, species, cat)] = (head, SOURCE_OPENING)
        results[year] = result
    return results


async def reconstruct_opening(db: AsyncSession, year: int) -> Dict[Key, Tuple[int, str]]:
    """Compute 1 Jan head for every farm without saving: {key: (head, source)}."""
    return (await reconstruct_openings(db, [year]))[year]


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
    return ({(row.location_id, row.species, row.category_id): (row.head, row.source) for row in rows},
            any(bool(row.stale) for row in rows))


@dataclass
class OpeningResult:
    rows: Dict[Key, Tuple[int, str]]
    saved: bool
    stale: bool


async def load_herd_openings(db: AsyncSession, years) -> Dict[int, OpeningResult]:
    """Saved 1 Jan rows per year, else computed in memory (unsaved years in one pass). Never writes."""
    results, missing = {}, []
    for year in sorted(set(years)):
        stored, stale = await _load(db, year)
        if stored:
            results[year] = OpeningResult(stored, True, stale)
        else:
            missing.append(year)
    for year, rows in (await reconstruct_openings(db, missing)).items():
        results[year] = OpeningResult(rows, False, False)
    return results


async def load_herd_opening(db: AsyncSession, year: int) -> OpeningResult:
    """Saved 1 Jan rows for `year`, else computed in memory. Never writes."""
    return (await load_herd_openings(db, [year]))[year]


async def rebuild_herd_opening(db: AsyncSession, year: int, user_id: Optional[int]) -> Dict[Key, Tuple[int, str]]:
    """Replace a year's saved rows with a fresh computation (stale cleared), in one transaction."""
    computed = await reconstruct_opening(db, year)
    try:
        await db.execute(delete(HerdOpening).where(HerdOpening.year == year))
        await _save(db, year, computed, user_id)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return (await _load(db, year))[0]


async def close_year(db: AsyncSession, year: int) -> Tuple[str, int]:
    """Scheduled 1 Jan job: save `year`'s rows if none exist. Returns (status, row count).

    status: "saved", "already_saved" (left untouched, so retries are harmless) or "nothing_to_save".
    """
    stored, _stale = await _load(db, year)
    if stored:
        return "already_saved", len(stored)
    computed = await reconstruct_opening(db, year)
    if not computed:
        return "nothing_to_save", 0
    try:
        await _save(db, year, computed, None)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return "saved", len((await _load(db, year))[0])


# ---------- Stale marking ----------

def _history_values(obj, attr):
    """Current and previous values of an attribute (previous only when it changed in this flush)."""
    history = sa_inspect(obj).attrs[attr].history
    values = list(history.added or ()) + list(history.deleted or ()) + list(history.unchanged or ())
    current = getattr(obj, attr, None)
    return [v for v in values + [current] if v is not None]


def _log_date(session, log_id):
    if log_id is None:
        return None
    with session.no_autoflush:
        log = session.get(DailyLog, log_id)
    return log.log_date if log is not None else None


def _first_stale_year(session, obj):
    """Earliest saved year whose 1 Jan head this object can change, or None."""
    if isinstance(obj, Event):
        days = [_log_date(session, log_id) for log_id in _history_values(obj, "daily_log_id")]
        if obj.daily_log is not None and "daily_log" in sa_inspect(obj).dict:
            days.append(obj.daily_log.log_date)
        days = [d for d in days if d is not None]
        return min(d.year for d in days) + 1 if days else None
    if isinstance(obj, DailyLog):
        days = _history_values(obj, "log_date")
        return min(d.year for d in days) + 1 if days else None
    if isinstance(obj, OpeningBalance):
        days = _history_values(obj, "period_start")
        # An opening balance dated 1 Jan Y is year Y's head (the year close).
        return min(d.year if (d.month, d.day) == (1, 1) else d.year + 1 for d in days) if days else None
    if isinstance(obj, CategoryTransition):
        days = _history_values(obj, "transition_date")
        return min(d.year for d in days) + 1 if days else None
    return None


@sa_event.listens_for(Session, "before_flush")
def _mark_stale(session, _flush_context, _instances):
    years = []
    for obj in list(session.new) + list(session.deleted):
        years.append(_first_stale_year(session, obj))
    for obj in session.dirty:
        if session.is_modified(obj, include_collections=False):
            years.append(_first_stale_year(session, obj))
    years = [y for y in years if y is not None]
    if not years:
        return
    # Core statement on the flush's own connection: no autoflush, same transaction as the change.
    session.connection().execute(
        update(HerdOpening.__table__)
        .where(HerdOpening.__table__.c.year >= min(years))
        .where((HerdOpening.__table__.c.stale.is_(None)) | (HerdOpening.__table__.c.stale.is_(False)))
        .values(stale=True))
