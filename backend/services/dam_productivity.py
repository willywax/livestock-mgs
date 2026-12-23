"""Live dam productivity and transactional caches. No commits, no historical guesses from caches.

Registered offspring belong to animals.dam_id, even when an old cycle still names them.
Year selects birth cohorts for live/weaned calves, result dates for cycles, and event dates
for sales/deaths. Intervals end in the selected period and may start in the previous year.
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from sqlalchemy import select, update

from models import (Animal, AnimalSex, AnimalStatus, CalvingOutcome, DailyLog, DeathCause,
                    Event, EventAnimalLink, EventType, ReproductiveCycle, SaleDetail)
from schemas.animal_family import FamilyProductivity
from services.cycle_outcome import ABORTED, CALVED, cycle_result, today_eat
from services.dam_resolution import born_on

WEAN_MONTHS = 7
EXIT_EVENTS = (EventType.SOLD, EventType.GIFT_OUT, EventType.DEATH, EventType.MISSING)


def weaning_date(born):
    index = born.year * 12 + born.month - 1 + WEAN_MONTHS
    year, month = divmod(index, 12)
    return date(year, month + 1, min(born.day, monthrange(year, month + 1)[1]))


async def exits_of(db, animal_ids, today=None):
    """Latest active exit per animal as of today. Explicit sale total overrides per-head price."""
    if not animal_ids:
        return {}
    rows = (await db.execute(
        select(EventAnimalLink.animal_id, Event.event_type, Event.count, DailyLog.log_date,
               SaleDetail.price_per_head, SaleDetail.total_price, Event.sale_price,
               DeathCause.name, Event.cause_of_death)
        .join(Event, Event.id == EventAnimalLink.event_id)
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .outerjoin(SaleDetail, SaleDetail.event_id == Event.id)
        .outerjoin(DeathCause, DeathCause.id == Event.cause_of_death_id)
        .where(EventAnimalLink.animal_id.in_(animal_ids), EventAnimalLink.role == 'subject',
               EventAnimalLink.is_active.is_(True), Event.event_type.in_(EXIT_EVENTS),
               DailyLog.log_date <= (today or today_eat()))
        .order_by(DailyLog.log_date, Event.id))).all()
    out = {}
    for r in rows:
        price = r.price_per_head
        if r.total_price is not None and r.count:
            price = r.total_price / r.count
        elif price is None and r.sale_price is not None and r.count:
            price = r.sale_price / r.count
        out[r.animal_id] = dict(type=r.event_type, date=r.log_date, price=price,
                                cause=r.name or r.cause_of_death)
    return out


async def productivity_inputs(db, dam_ids, today=None):
    """Batch loader for reports: four queries regardless of the number of dams."""
    ids = set(dam_ids)
    dams = {a.id: a for a in (await db.scalars(select(Animal).where(Animal.id.in_(ids)))).all()}
    cycles, children = {i: [] for i in ids}, {i: [] for i in ids}
    for c in (await db.scalars(select(ReproductiveCycle).where(ReproductiveCycle.animal_id.in_(ids)))).all():
        cycles[c.animal_id].append(c)
    kids = (await db.scalars(select(Animal).where(Animal.dam_id.in_(ids)))).all()
    for a in kids:
        children[a.dam_id].append(a)
    return dams, cycles, children, await exits_of(db, [a.id for a in kids], today)


async def dam_productivity(db, dam_id, year=None, *, today=None, _inputs=None):
    """One live calculation for Family, reproductive history and calving reports.

    Anonymous LIVE/stillbirth cycle rows remain evidence of births. Registered calves are
    counted once through dam_id; neither tag text nor stale cycle JSON overrides Set dam.
    Calved cycles without a recorded date count in lifetime totals but not a calendar year.
    """
    today = today or today_eat()
    end = min(today, date(year, 12, 31)) if year else today
    start = date(year, 1, 1) if year else date.min

    def in_period(day):
        return start <= day <= end if day else year is None

    dams, by_dam, by_parent, exits = _inputs or await productivity_inputs(db, [dam_id], today)
    dam = dams.get(dam_id)
    cycles = sorted(by_dam.get(dam_id, []), key=lambda c: (c.actual_calving_date or date.min, c.id))
    children = by_parent.get(dam_id, [])
    calved = [c for c in cycles if cycle_result(c) == CALVED
              and (not c.actual_calving_date or c.actual_calving_date <= end)]
    children_by_id = {a.id: a for a in children}
    rows = {c.id: [] for c in calved}
    claimed = set()
    # Explicit cycle links first; a corrected dam_id always takes precedence.
    for c in calved:
        for r in c.offspring or []:
            aid = r.get('animal_id')
            if aid:
                if aid not in children_by_id or aid in claimed:
                    continue
                claimed.add(aid)
            rows[c.id].append(dict(animal_id=aid, sex=r.get('sex'),
                                   outcome='LIVE' if r.get('outcome') == 'LIVE' else 'STILLBIRTH'))
    for a in children:
        if a.id in claimed:
            continue
        born = born_on(a.birth_date, a.acquisition_type, a.acquisition_date)
        linked = next((c for c in calved if c.id == a.birth_cycle_id or c.calf_animal_id == a.id), None)
        near = [c for c in calved if born and c.actual_calving_date
                and abs((c.actual_calving_date - born).days) <= 2]
        linked = linked or (min(near, key=lambda c: (abs((c.actual_calving_date - born).days), c.id)) if near else None)
        if linked:
            rows[linked.id].append(dict(animal_id=a.id, sex=a.sex.value, outcome='LIVE'))
            claimed.add(a.id)

    records, previous = [], None
    anonymous_live = 0
    for c in calved:
        listed = rows[c.id]
        # A calving with no recorded offspring implies one birth from its outcome. Do not
        # recreate a registered calf that Set dam moved away from this cycle's owner.
        if not listed and not c.offspring and not c.calf_animal_id:
            if c.calving_outcome in (CalvingOutcome.LIVE_CALF, CalvingOutcome.ASSISTED_LIVE):
                listed = [dict(animal_id=None, sex=None, outcome='LIVE')]
            elif c.calving_outcome in (CalvingOutcome.STILLBIRTH, CalvingOutcome.ASSISTED_DEAD):
                listed = [dict(animal_id=None, sex=None, outcome='STILLBIRTH')]
        interval = (c.actual_calving_date - previous).days if previous and c.actual_calving_date else None
        if c.actual_calving_date:
            previous = c.actual_calving_date
        if not in_period(c.actual_calving_date):
            continue
        anonymous_live += sum(r['outcome'] == 'LIVE' and not r['animal_id'] for r in listed)
        records.append(dict(cycle_id=c.id, dam_id=dam_id, dam_location_id=dam.location_id,
                            species=dam.species, farm_id=c.birth_farm_id or dam.location_id,
                            calved_date=c.actual_calving_date, outcome=c.calving_outcome,
                            interval=interval, source=c.source, calf_sex=c.calf_sex, calves=listed,
                            born=len(listed) if listed else int(not c.offspring and not c.calf_animal_id),
                            live=sum(r['outcome'] == 'LIVE' for r in listed),
                            stillbirths=sum(r['outcome'] == 'STILLBIRTH' for r in listed)))

    live, weaned, sold, unpriced, died = anonymous_live, 0, 0, 0, 0
    sales = Decimal('0')
    for a in children:
        born = born_on(a.birth_date, a.acquisition_type, a.acquisition_date)
        in_cohort = in_period(born)
        live += int(in_cohort)
        exit_ = exits.get(a.id)
        # Historical status without an event has no known sale price. A future exit is
        # excluded; the animal was still alive at the period end.
        left = exit_['date'] if exit_ else (a.status_changed_at.date() if a.status_changed_at else None)
        kind = exit_['type'] if exit_ else {
            AnimalStatus.SOLD: EventType.SOLD, AnimalStatus.DEAD: EventType.DEATH,
            AnimalStatus.MISSING: EventType.MISSING}.get(a.status)
        mark = weaning_date(born) if born else None
        alive = a.status in (AnimalStatus.ACTIVE, AnimalStatus.TRANSFERRED) and not exit_
        if in_cohort and mark and mark <= end and (alive or (left and left >= mark)):
            weaned += 1
        if kind == EventType.SOLD and in_period(left):
            sold += 1
            price = exit_['price'] if exit_ else None
            if price is None:
                unpriced += 1
            else:
                sales += Decimal(str(price))
        if kind == EventType.DEATH and left and in_period(left) and born and born <= left < mark:
            died += 1
    intervals = [r['interval'] for r in records if r['interval'] is not None]
    return FamilyProductivity(
        calvings=len(records), abortions=sum(cycle_result(c) == ABORTED and in_period(c.actual_calving_date) for c in cycles),
        stillbirths=sum(r['stillbirths'] for r in records), live_calves=live, weaning_base=live, weaned=weaned,
        weaned_pct=round(100 * weaned / live, 1) if live else None,
        avg_interval_days=round(sum(intervals) / len(intervals), 1) if intervals else None,
        last_calving_date=max((r['calved_date'] for r in records if r['calved_date']), default=None),
        offspring_sold=sold, offspring_sales_tzs=round(sales, 2), offspring_sold_unpriced=unpriced,
        offspring_died_before_weaning=died, calving_records=records)


async def refresh_dam_summary(db, dam_id):
    """Repair stored dam columns and cycle intervals in the caller's transaction; return changed.

    Zero cycles resets the counter/date. Aborted cycles never supply interval baselines.
    The schema has no dam interval column: interval caches live on reproductive_cycles.
    """
    await db.flush()
    dam = await db.scalar(select(Animal).where(Animal.id == dam_id).with_for_update())
    if dam is None or dam.sex != AnimalSex.FEMALE:
        return False
    inputs = await productivity_inputs(db, [dam_id])
    p = await dam_productivity(db, dam_id, _inputs=inputs)
    changed = (dam.lifetime_calvings, dam.last_calving_date) != (p.calvings, p.last_calving_date)
    dam.lifetime_calvings, dam.last_calving_date = p.calvings, p.last_calving_date
    intervals = {r['cycle_id']: r['interval'] for r in p.calving_records}
    dates = sorted(r['calved_date'] for r in p.calving_records if r['calved_date'])
    for c in inputs[1].get(dam_id, []):
        previous = max((d for d in dates if c.service_date and d < c.service_date), default=None)
        service_days = (c.service_date - previous).days if previous else None
        interval = intervals.get(c.id)
        if (c.calving_interval_days, c.days_to_service) != (interval, service_days):
            changed = True
            # Status reports order observations by updated_at. A derived cache repair
            # must not promote an old calving over a newer reproductive observation.
            await db.execute(update(ReproductiveCycle).where(ReproductiveCycle.id == c.id).values(
                calving_interval_days=interval, days_to_service=service_days, updated_at=c.updated_at))
    await db.flush()
    return changed


async def refresh_related_dams(db, animals):
    ids = {a.dam_id for a in animals if a.dam_id}
    ids.update(a.id for a in animals if a.sex == AnimalSex.FEMALE)
    for dam_id in sorted(ids):
        await refresh_dam_summary(db, dam_id)


async def refresh_event_dams(db, event_id):
    animals = (await db.scalars(select(Animal).join(EventAnimalLink, EventAnimalLink.animal_id == Animal.id)
                               .where(EventAnimalLink.event_id == event_id))).unique().all()
    await refresh_related_dams(db, animals)
