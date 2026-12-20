"""Calvings: one source of truth (reproductive_cycles with actual_calving_date), the historical
backfill that fills it, dam totals, and breeding-female counts for the calving rate.

A calving is one cycle. Its calves are, in order: the cycle's `offspring` JSON; animals linked by
`birth_cycle_id` or `calf_animal_id`; then animals with the same `dam_id` born within
TWIN_WINDOW_DAYS of the calving date that no other cycle claims ("others count via dam_id").
Callers own the transaction; nothing here commits.
"""
from datetime import date
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (Animal, AnimalLocationHistory, AnimalSex, AnimalStatus, CalvingOutcome, Category,
                    DailyLog, Event, EventAnimalLink, EventType, ReproductiveCycle, ReproductiveCycleStatus,
                    ReproductiveEvent, ReproductiveEventType, SpeciesType)
from services.dam_resolution import born_on, resolve_birth_event_dams, resolve_mother_tags

TWIN_WINDOW_DAYS = 2  # same dam, birth dates this close = one calving
BACKFILL = "BACKFILL"
BREEDING_CATEGORIES = ("Koo", "Mitamba")
BREEDING_AGE_MONTHS = {SpeciesType.CATTLE: 24, SpeciesType.SHEEP: 18, SpeciesType.GOAT: 18}
_LIVE_OUTCOMES = (CalvingOutcome.LIVE_CALF, CalvingOutcome.ASSISTED_LIVE)
_DEAD_OUTCOMES = (CalvingOutcome.STILLBIRTH, CalvingOutcome.ASSISTED_DEAD)


def _calving_filter():
    rc = ReproductiveCycle
    return (rc.actual_calving_date.isnot(None),
            or_(rc.calving_outcome.is_(None), rc.calving_outcome != CalvingOutcome.ABORTION),
            rc.status != ReproductiveCycleStatus.ABORTED)


def months_before(day: date, months: int) -> date:
    total = day.year * 12 + day.month - 1 - months
    year, month = divmod(total, 12)
    last = [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month]
    return date(year, month + 1, min(day.day, last))


# ---------------------------------------------------------------- reading
async def load_calvings(db: AsyncSession, species: Optional[SpeciesType] = None) -> List[dict]:
    """Every calving (all dates), oldest first, with its calves and derived counts.

    Each dict: cycle_id, dam_id, dam_location_id, species, farm_id, calved_date, outcome (enum or None),
    interval (stored, else days since the dam's previous calving), source, calves [{animal_id,
    outcome 'LIVE'|'STILLBIRTH', sex}], born, live, stillbirths.
    """
    rc = ReproductiveCycle
    q = (select(rc.id, rc.animal_id, rc.actual_calving_date, rc.calving_outcome, rc.calving_interval_days,
                rc.calf_animal_id, rc.calf_sex, rc.offspring, rc.birth_farm_id, rc.source,
                Animal.species, Animal.location_id)
         .join(Animal, Animal.id == rc.animal_id).where(*_calving_filter()))
    if species is not None:
        q = q.where(Animal.species == species)
    cycles = (await db.execute(q.order_by(rc.actual_calving_date, rc.id))).all()
    if not cycles:
        return []
    calf_ids = select(rc.calf_animal_id).where(rc.calf_animal_id.isnot(None))
    kids = (await db.execute(
        select(Animal.id, Animal.sex, Animal.dam_id, Animal.birth_date, Animal.birth_cycle_id,
               Animal.acquisition_type, Animal.acquisition_date)
        .where(or_(Animal.dam_id.isnot(None), Animal.birth_cycle_id.isnot(None), Animal.id.in_(calf_ids)))
        .order_by(Animal.id)
    )).all()
    kid_by_id = {k.id: k for k in kids}

    # Pass 1: explicit links. An animal belongs to at most one calving.
    claimed: Dict[int, int] = {}
    calves: Dict[int, List[dict]] = {c.id: [] for c in cycles}
    for c in cycles:
        for child in c.offspring or []:
            animal_id = child.get('animal_id')
            if animal_id and animal_id in claimed:
                continue
            calves[c.id].append(dict(animal_id=animal_id, sex=child.get('sex'),
                                     outcome='LIVE' if child.get('outcome') == 'LIVE' else 'STILLBIRTH'))
            if animal_id:
                claimed[animal_id] = c.id
    for k in kids:
        if k.birth_cycle_id in calves and k.id not in claimed:
            claimed[k.id] = k.birth_cycle_id
            calves[k.birth_cycle_id].append(dict(animal_id=k.id, sex=k.sex.value, outcome='LIVE'))
    for c in cycles:
        k = kid_by_id.get(c.calf_animal_id)
        if k and k.id not in claimed:
            claimed[k.id] = c.id
            calves[c.id].append(dict(animal_id=k.id, sex=k.sex.value, outcome='LIVE'))
    # Pass 2: same dam, born within the twin window of the nearest calving.
    by_dam: Dict[int, list] = {}
    for c in cycles:
        by_dam.setdefault(c.animal_id, []).append(c)
    for k in kids:
        born = born_on(k.birth_date, k.acquisition_type, k.acquisition_date)
        if k.id in claimed or not k.dam_id or not born:
            continue
        near = [c for c in by_dam.get(k.dam_id, []) if abs((c.actual_calving_date - born).days) <= TWIN_WINDOW_DAYS]
        if near:
            c = min(near, key=lambda x: (abs((x.actual_calving_date - born).days), x.id))
            claimed[k.id] = c.id
            calves[c.id].append(dict(animal_id=k.id, sex=k.sex.value, outcome='LIVE'))

    out, previous = [], {}
    for c in cycles:
        listed = calves[c.id]
        if listed:
            live = sum(x['outcome'] == 'LIVE' for x in listed)
            born, still = len(listed), len(listed) - live
        else:  # a calving recorded without calves still means at least one birth
            born = 1
            live = int(c.calving_outcome in _LIVE_OUTCOMES)
            still = int(c.calving_outcome in _DEAD_OUTCOMES)
        prev = previous.get(c.animal_id)
        interval = c.calving_interval_days
        if interval is None and prev is not None and prev < c.actual_calving_date:
            interval = (c.actual_calving_date - prev).days
        previous[c.animal_id] = c.actual_calving_date
        out.append(dict(cycle_id=c.id, dam_id=c.animal_id, dam_location_id=c.location_id, species=c.species,
                        farm_id=c.birth_farm_id or c.location_id, calved_date=c.actual_calving_date,
                        outcome=c.calving_outcome, interval=interval, source=c.source,
                        calf_sex=c.calf_sex, calves=listed, born=born, live=live, stillbirths=still))
    return out


def summarize(rows: List[dict]) -> dict:
    intervals = [r['interval'] for r in rows if r['interval'] is not None]
    return dict(
        calvings=len(rows), cows_calved=len({r['dam_id'] for r in rows}),
        born=sum(r['born'] for r in rows), live=sum(r['live'] for r in rows),
        stillbirths=sum(r['stillbirths'] for r in rows), twins=sum(r['born'] >= 2 for r in rows),
        avg_interval_days=round(sum(intervals) / len(intervals), 1) if intervals else None,
    )


async def breeding_females(db: AsyncSession, day: date, species: Optional[SpeciesType] = None) -> List[tuple]:
    """(animal_id, species, location_id) of Koo/Mitamba females alive on `day` at breeding age.

    Category is the current one. Location is the last move on or before `day` (animal_location_history),
    else the current location. Alive on `day`: ACTIVE now, or left (sold/dead/...) after `day`; a non-active
    animal with no status_changed_at is not counted. Unknown birth date: Koo count, Mitamba do not.
    """
    q = (select(Animal.id, Animal.species, Animal.location_id, Animal.birth_date, Animal.acquisition_date,
                Animal.status, Animal.status_changed_at, Category.name_sw)
         .join(Category, Category.id == Animal.category_id)
         .where(Animal.sex == AnimalSex.FEMALE, Category.name_sw.in_(BREEDING_CATEGORIES)))
    if species is not None:
        q = q.where(Animal.species == species)
    out = []
    candidates = []
    for a in (await db.execute(q)).all():
        if a.acquisition_date and a.acquisition_date > day:
            continue
        if a.status != AnimalStatus.ACTIVE and not (a.status_changed_at and a.status_changed_at.date() > day):
            continue
        if a.birth_date is None:
            if a.name_sw != "Koo":
                continue
        elif a.birth_date > months_before(day, BREEDING_AGE_MONTHS[a.species]):
            continue
        candidates.append(a)
    moves: Dict[int, list] = {}
    wanted = {a.id for a in candidates}
    if candidates:
        for m in (await db.execute(
            select(AnimalLocationHistory.animal_id, AnimalLocationHistory.from_location_id,
                   AnimalLocationHistory.to_location_id, AnimalLocationHistory.moved_date)
            .order_by(AnimalLocationHistory.moved_date, AnimalLocationHistory.id)
        )).all():
            if m.animal_id in wanted:
                moves.setdefault(m.animal_id, []).append(m)
    for a in candidates:
        history = moves.get(a.id, [])
        before = [m for m in history if m.moved_date <= day]
        if before:
            location = before[-1].to_location_id
        elif history and history[0].from_location_id:
            location = history[0].from_location_id
        else:
            location = a.location_id
        out.append((a.id, a.species, location))
    return out


# ---------------------------------------------------------------- writing
async def recompute_dams(db: AsyncSession, dam_ids: Iterable[int]) -> None:
    """Intervals, days_to_service, lifetime_calvings and last_calving_date from the dam's calvings
    (same rules as services/births.py save_birth). last_calving_date never moves backwards."""
    for dam_id in sorted(set(dam_ids)):
        dam = await db.get(Animal, dam_id)
        cycles = (await db.execute(
            select(ReproductiveCycle).where(ReproductiveCycle.animal_id == dam_id, *_calving_filter())
            .order_by(ReproductiveCycle.actual_calving_date, ReproductiveCycle.id))).scalars().all()
        if dam is None or not cycles:
            continue
        baseline = dam.last_calving_date
        previous = baseline if baseline and baseline < cycles[0].actual_calving_date else None
        for item in cycles:
            item.calving_interval_days = (item.actual_calving_date - previous).days if previous else None
            item.days_to_service = (item.service_date - previous).days if item.service_date and previous else None
            previous = item.actual_calving_date
        dam.lifetime_calvings = len(cycles)
        dam.last_calving_date = max(d for d in (baseline, previous) if d)
    await db.flush()


def _cluster(calves: List[tuple]) -> List[List[tuple]]:
    """Split (born, animal) pairs, sorted by date, into calvings: within TWIN_WINDOW_DAYS of the first."""
    groups: List[List[tuple]] = []
    for item in calves:
        if groups and (item[0] - groups[-1][0][0]).days <= TWIN_WINDOW_DAYS:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


async def backfill_calvings(db: AsyncSession) -> dict:
    """Create a CALVED cycle for every calf with a dam and a birth date that no cycle links.

    1. Dams: a calf with no dam_id gets one from its daily-log BIRTH event ('mother' link, else the
       event's mother_tag), else from its own mother_tag; ambiguous matches are skipped. A missing
       birth_date is filled from the BIRTH event's log date or a BORN acquisition date.
    2. Calves of one dam born within TWIN_WINDOW_DAYS are one calving. A dam cycle already within that
       window gets the calves (birth_cycle_id; calf_animal_id only if empty); otherwise a new cycle with
       source BACKFILL, outcome LIVE_CALF, actual_calving_date = first birth date.
    3. Dams touched get recompute_dams().
    Idempotent: a second run finds every calf linked. The caller commits or rolls back (dry run).
    """
    stats = dict(dams_from_birth_event=0, dams_from_mother_tag=0, dams_ambiguous=0, dams_rejected=0,
                 birth_dates_filled=0, calves_linked=0, calves_linked_to_existing=0, calvings_created=0,
                 twin_calvings_created=0, dams_recomputed=0)

    # ---- 1. infer dams and birth dates
    orphans = (await db.execute(select(Animal).where(Animal.dam_id.is_(None)))).scalars().all()
    by_id = {a.id: a for a in orphans}
    from_event = await resolve_birth_event_dams(db, by_id)
    from_tag = {calf_id: dam_id for calf_id, dam_id, _ in await resolve_mother_tags(
        db, [i for i in by_id if not (from_event.get(i) or {}).get('dam_id')])}
    dam_ids = sorted({e['dam_id'] for e in from_event.values() if e['dam_id']} | set(from_tag.values()))
    dams = {i: await db.get(Animal, i) for i in dam_ids}
    for calf in orphans:
        event = from_event.get(calf.id) or {}
        dam_id, how = (event.get('dam_id'), 'dams_from_birth_event') if event.get('dam_id') else (
            from_tag.get(calf.id), 'dams_from_mother_tag')
        if not dam_id:
            stats['dams_ambiguous'] += bool(event.get('ambiguous'))
            continue
        born = born_on(calf.birth_date, calf.acquisition_type, calf.acquisition_date) or event.get('log_date')
        dam = dams.get(dam_id)
        dam_born = dam and born_on(dam.birth_date, dam.acquisition_type, None)
        if dam is None or dam.species != calf.species or dam.sex != AnimalSex.FEMALE or (
                born and dam_born and dam_born >= born):
            stats['dams_rejected'] += 1
            continue
        calf.dam_id = dam_id
        stats[how] += 1
        if calf.birth_date is None and born:
            calf.birth_date = born
            stats['birth_dates_filled'] += 1
    await db.flush()

    # ---- 2. calves with dam + birth date and no cycle link
    rc = ReproductiveCycle
    linked = {i for i, in (await db.execute(select(rc.calf_animal_id).where(rc.calf_animal_id.isnot(None)))).all()}
    for offspring, in (await db.execute(select(rc.offspring).where(rc.offspring.isnot(None)))).all():
        linked |= {o.get('animal_id') for o in offspring or [] if o.get('animal_id')}
    calves = (await db.execute(select(Animal).where(
        Animal.dam_id.isnot(None), Animal.birth_date.isnot(None), Animal.birth_cycle_id.is_(None))
        .order_by(Animal.dam_id, Animal.birth_date, Animal.id))).scalars().all()
    pending: Dict[int, List[tuple]] = {}
    for calf in calves:
        if calf.id not in linked and calf.dam_id != calf.id:
            pending.setdefault(calf.dam_id, []).append((calf.birth_date, calf.id, calf))
    touched = set()
    for dam_id, items in pending.items():
        existing = (await db.execute(select(rc).where(rc.animal_id == dam_id, *_calving_filter())
                                     .order_by(rc.actual_calving_date, rc.id))).scalars().all()
        for group in _cluster(sorted(items, key=lambda x: (x[0], x[1]))):
            group_calves = [c for _, _, c in group]
            first = group_calves[0]
            near = [c for c in existing if any(abs((c.actual_calving_date - b).days) <= TWIN_WINDOW_DAYS
                                               for b, _, _ in group)]
            if near:
                cycle = min(near, key=lambda c: (abs((c.actual_calving_date - first.birth_date).days), c.id))
                stats['calves_linked_to_existing'] += len(group_calves)
                if cycle.calf_animal_id is None:
                    cycle.calf_animal_id = first.id
                    cycle.calf_sex = cycle.calf_sex or first.sex
            else:
                number = await db.scalar(select(func.max(rc.cycle_number)).where(rc.animal_id == dam_id))
                cycle = rc(animal_id=dam_id, cycle_number=(number or 0) + 1, actual_calving_date=first.birth_date,
                           calving_outcome=CalvingOutcome.LIVE_CALF, status=ReproductiveCycleStatus.CALVED,
                           calf_animal_id=first.id, calf_sex=first.sex, birth_farm_id=first.birth_farm_id,
                           source=BACKFILL,
                           offspring=[dict(outcome='LIVE', sex=c.sex.value, temp=bool(c.is_temp_tag),
                                           tag=c.tag_number, animal_id=c.id) for c in group_calves])
                db.add(cycle)
                await db.flush()
                existing.append(cycle)
                stats['calvings_created'] += 1
                stats['twin_calvings_created'] += len(group_calves) > 1
            for c in group_calves:
                c.birth_cycle_id = cycle.id
            stats['calves_linked'] += len(group_calves)
            touched.add(dam_id)
    await db.flush()

    # ---- 3. dam totals
    await recompute_dams(db, touched)
    stats['dams_recomputed'] = len(touched)
    stats.update(await calfless_sources_without_cycle(db))
    return stats


async def calfless_sources_without_cycle(db: AsyncSession) -> dict:
    """Historical calvings the backfill cannot turn into cycles (no calf animal): daily-log BIRTH events
    with a 'mother' link but no 'offspring' link, and standalone CALVING events, with no dam calving within
    TWIN_WINDOW_DAYS. They are no longer in the calving report; counted so the dry run shows the gap."""
    rc = ReproductiveCycle
    days: Dict[int, List[date]] = {}
    for dam_id, day in (await db.execute(select(rc.animal_id, rc.actual_calving_date).where(*_calving_filter()))).all():
        days.setdefault(dam_id, []).append(day)

    def covered(dam_id, day):
        return any(abs((d - day).days) <= TWIN_WINDOW_DAYS for d in days.get(dam_id, []))

    link = EventAnimalLink
    with_offspring = select(link.event_id).where(link.role == "offspring", link.is_active.is_(True),
                                                 link.event_id.isnot(None))
    events = (await db.execute(
        select(link.animal_id, DailyLog.log_date).join(Event, Event.id == link.event_id)
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(Event.event_type == EventType.BIRTH, link.role == "mother", link.is_active.is_(True),
               Event.id.not_in(with_offspring)))).all()
    standalone = (await db.execute(
        select(ReproductiveEvent.animal_id, ReproductiveEvent.event_date, ReproductiveEvent.calving_outcome)
        .where(ReproductiveEvent.event_type == ReproductiveEventType.CALVING))).all()
    return dict(
        calfless_birth_events_not_backfilled=sum(not covered(d, day) for d, day in events),
        standalone_calvings_not_backfilled=sum(
            not covered(d, day) for d, day, outcome in standalone if (outcome or '').lower() != 'abortion'),
    )
