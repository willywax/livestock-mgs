"""Family tab: dam, offspring by calving, productivity, siblings, and the admin Set dam write.

Calvings come from reproductive_cycles only (decision 0013); results via cycle_result (0014).
A dam is `animals.dam_id`, else `mother_tag` naming exactly one female of the same species at the
calf's farm (the same rule as routers/animals.py `_mother_animal_ids`). Decision 0015.
"""
from datetime import date, datetime, timezone
from typing import Dict, Iterable, List, Optional

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (Animal, AnimalDamChange, AnimalIdentifier, AnimalSex, AnimalStatus, Category, DailyLog,
                    DeathCause, Event, EventAnimalLink, EventType, Location, ReproductiveCycle, SaleDetail)
from schemas.animal_family import (AnimalFamilyResponse, FamilyAnimalRef, FamilyCalf, FamilyCalving,
                                   FamilyProductivity)
from services.births import TEMP_TAG_MAX_DAYS
from services.calving import months_before
from services.cycle_outcome import ABORTED, CALVED, GESTATION_DAYS, cycle_result, today_eat
from services.dam_resolution import born_on
from services.tag_search import normalize_tag, normalized_tag_sql, tag_match

WEAN_MONTHS = 7
_EXIT_EVENTS = (EventType.SOLD, EventType.GIFT_OUT, EventType.DEATH, EventType.MISSING)


def invalid(message):
    raise HTTPException(status_code=422, detail=message)


def _value(v):
    return getattr(v, "value", v)


# ---------------------------------------------------------------- dam lookup
async def _tag_dam(db: AsyncSession, animal: Animal) -> Optional[int]:
    """mother_tag -> the single female of the same species at the animal's farm, else None."""
    if not animal.mother_tag or not animal.mother_tag.strip():
        return None
    matches = await tag_match(db, animal.mother_tag, [
        Animal.sex == AnimalSex.FEMALE, Animal.species == animal.species,
        Animal.location_id == animal.location_id, Animal.id != animal.id,
    ])
    return next(iter(matches)) if len(matches) == 1 else None


async def resolve_dam_id(db: AsyncSession, animal: Animal) -> Optional[int]:
    return animal.dam_id or await _tag_dam(db, animal)


async def children_of(db: AsyncSession, dam: Animal) -> List[Animal]:
    """Animals whose dam resolves to `dam`: dam_id, a cycle offspring row, or her tag in mother_tag.

    The mother_tag candidates are prefiltered on exact normalised tag/identifier equality and then
    confirmed with the same resolver the register uses, so a suffix-only mother_tag is not found here.
    """
    cycle_ids = set()
    for rows in (await db.execute(select(ReproductiveCycle.offspring, ReproductiveCycle.calf_animal_id)
                                  .where(ReproductiveCycle.animal_id == dam.id))).all():
        cycle_ids.update(r.get("animal_id") for r in (rows.offspring or []) if r.get("animal_id"))
        if rows.calf_animal_id:
            cycle_ids.add(rows.calf_animal_id)
    tags = {normalize_tag(dam.tag_number)}
    tags.update(normalize_tag(v) for v in (await db.execute(
        select(AnimalIdentifier.id_value).where(AnimalIdentifier.animal_id == dam.id,
                                                AnimalIdentifier.is_active.is_(True)))).scalars())
    tags.discard("")
    found = (await db.execute(select(Animal).where(Animal.id != dam.id, or_(
        Animal.dam_id == dam.id,
        Animal.id.in_(cycle_ids or {-1}),
        (Animal.dam_id.is_(None)) & (Animal.species == dam.species) & normalized_tag_sql(Animal.mother_tag).in_(tags),
    )))).scalars().all()
    out = []
    for a in found:
        if a.dam_id == dam.id or a.id in cycle_ids or (a.dam_id is None and await _tag_dam(db, a) == dam.id):
            out.append(a)
    return out


# ---------------------------------------------------------------- reference data
async def _refs(db, animals: Iterable[Animal]) -> Dict[int, FamilyAnimalRef]:
    animals = list(animals)
    cats = dict((await db.execute(select(Category.id, Category.name_en)
                                  .where(Category.id.in_({a.category_id for a in animals} or {-1})))).all())
    farms = dict((await db.execute(select(Location.id, Location.name)
                                   .where(Location.id.in_({a.location_id for a in animals} or {-1})))).all())
    return {a.id: FamilyAnimalRef(
        animal_id=a.id, tag_number=a.tag_number, sex=_value(a.sex), category=cats.get(a.category_id),
        farm=farms.get(a.location_id), status=_value(a.status),
        birth_date=born_on(a.birth_date, a.acquisition_type, a.acquisition_date)) for a in animals}


async def exits_of(db, animal_ids) -> Dict[int, dict]:
    """Latest active SOLD / GIFT_OUT / DEATH / MISSING daily-log event per animal: date, type, price, cause."""
    ids = set(animal_ids)
    if not ids:
        return {}
    rows = (await db.execute(
        select(EventAnimalLink.animal_id, Event.event_type, Event.count, DailyLog.log_date,
               SaleDetail.price_per_head, SaleDetail.total_price, DeathCause.name, Event.cause_of_death)
        .join(Event, Event.id == EventAnimalLink.event_id)
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .outerjoin(SaleDetail, SaleDetail.event_id == Event.id)
        .outerjoin(DeathCause, DeathCause.id == Event.cause_of_death_id)
        .where(EventAnimalLink.animal_id.in_(ids), EventAnimalLink.role == "subject",
               EventAnimalLink.is_active.is_(True), Event.event_type.in_(_EXIT_EVENTS))
        .order_by(DailyLog.log_date, Event.id))).all()
    out = {}
    for r in rows:  # ordered oldest first: the latest exit wins
        price = r.price_per_head
        if price is None and r.total_price is not None and r.count:
            price = r.total_price / r.count
        out[r.animal_id] = dict(type=r.event_type, date=r.log_date,
                                price=float(price) if price is not None else None,
                                cause=r.name or r.cause_of_death)
    return out


def _age_label(days: Optional[int]) -> str:
    if days is None:
        return "unknown age"
    if days < 60:
        return f"{days} d"
    months = int(days / 30.44)
    return f"{months} mo" if months < 24 else f"{months // 12} yrs {months % 12} mo".replace(" 0 mo", "")


def _exit_date(animal: Animal, exit_: Optional[dict]) -> Optional[date]:
    if exit_:
        return exit_["date"]
    return animal.status_changed_at.date() if animal.status_changed_at else None


def _note(animal: Animal, exit_: Optional[dict], age_days: Optional[int]) -> Optional[str]:
    status = animal.status
    when = _exit_date(animal, exit_)
    day = when.strftime("%d %b %Y") if when else "date unknown"
    if status == AnimalStatus.SOLD:
        if exit_ and exit_["type"] == EventType.GIFT_OUT:
            return f"Given away {day}"
        price = exit_["price"] if exit_ else None
        return f"Sold {day} · " + (f"TZS {price:,.0f}" if price is not None else "price not recorded")
    if status == AnimalStatus.DEAD:
        cause = exit_["cause"] if exit_ else None
        return f"Died at {_age_label(age_days)}" + (f" · {cause}" if cause else "")
    if status == AnimalStatus.MISSING:
        return f"Missing since {day}"
    return None


def _is_weaned(animal: Animal, born: date, exit_: Optional[dict], today: date) -> Optional[bool]:
    """None: not yet 7 months old (outside the base). Alive at 7 months, or left (sold, died...) at >= 7 months."""
    mark = months_before(born, -WEAN_MONTHS)  # born + 7 months
    if mark > today:
        return None
    if animal.status in (AnimalStatus.ACTIVE, AnimalStatus.TRANSFERRED):
        return True
    left = _exit_date(animal, exit_)
    return left is not None and left >= mark


# ---------------------------------------------------------------- payload
async def build_family(db: AsyncSession, animal: Animal, today: Optional[date] = None) -> AnimalFamilyResponse:
    today = today or today_eat()
    dam_id = await resolve_dam_id(db, animal)
    dam = await db.get(Animal, dam_id) if dam_id else None
    siblings = [a for a in await children_of(db, dam) if a.id != animal.id] if dam else []
    refs = await _refs(db, ([dam] if dam else []) + siblings)
    family = AnimalFamilyResponse(
        animal_id=animal.id, tag_number=animal.tag_number, sex=_value(animal.sex), species=_value(animal.species),
        dam=refs.get(dam.id) if dam else None,
        dam_tag_unresolved=animal.mother_tag.strip() if not dam and animal.mother_tag and animal.mother_tag.strip() else None,
        siblings=sorted((refs[s.id] for s in siblings), key=lambda r: (r.birth_date or date.max, r.tag_number)),
        temp_tag_max_days=TEMP_TAG_MAX_DAYS,
    )
    if animal.sex == AnimalSex.FEMALE:
        family.offspring, family.productivity = await _offspring(db, animal, today)
    return family


async def _offspring(db, dam: Animal, today: date):
    cycles = [c for c in (await db.execute(select(ReproductiveCycle).where(ReproductiveCycle.animal_id == dam.id)
                                           .order_by(ReproductiveCycle.cycle_number))).scalars().all()
              if cycle_result(c) in (CALVED, ABORTED)]
    children = {a.id: a for a in await children_of(db, dam)}
    exits = await exits_of(db, children)
    counts = await _own_offspring_counts(db, [a.id for a in children.values() if a.sex == AnimalSex.FEMALE])
    farms = dict((await db.execute(select(Location.id, Location.name)
                                   .where(Location.id.in_({a.location_id for a in children.values()} or {-1})))).all())
    stats = dict(live=0, base=0, weaned=0, sold=0, sales=0.0, unpriced=0)

    def calf_row(outcome, a: Optional[Animal], sex=None, tag=None, temp=False, fallback_born=None):
        if a is None:
            return FamilyCalf(outcome=outcome, sex=sex, tag_number=tag or None, is_temp_tag=temp)
        exit_ = exits.get(a.id)
        born = born_on(a.birth_date, a.acquisition_type, a.acquisition_date) or fallback_born
        end = today if a.status in (AnimalStatus.ACTIVE, AnimalStatus.TRANSFERRED) else (_exit_date(a, exit_) or today)
        age = (end - born).days if born and end >= born else None
        temp_age = (today - born).days if born else None
        if outcome == "LIVE":
            weaned = _is_weaned(a, born, exit_, today) if born else None
            if weaned is not None:
                stats["base"] += 1
                stats["weaned"] += int(weaned)
            if a.status == AnimalStatus.SOLD and not (exit_ and exit_["type"] == EventType.GIFT_OUT):
                stats["sold"] += 1
                if exit_ and exit_["price"] is not None:
                    stats["sales"] += exit_["price"]
                else:
                    stats["unpriced"] += 1
        return FamilyCalf(
            outcome=outcome, animal_id=a.id, tag_number=a.tag_number, is_temp_tag=bool(a.is_temp_tag),
            temp_tag_overdue=bool(a.is_temp_tag and temp_age is not None and temp_age > TEMP_TAG_MAX_DAYS),
            sex=_value(a.sex), status=_value(a.status), farm=farms.get(a.location_id), birth_date=born,
            age_days=age, exit_date=_exit_date(a, exit_) if a.status not in (AnimalStatus.ACTIVE,) else None,
            sale_price=exit_["price"] if exit_ and a.status == AnimalStatus.SOLD else None,
            death_cause=exit_["cause"] if exit_ and a.status == AnimalStatus.DEAD else None,
            note=_note(a, exit_, age), offspring_count=counts.get(a.id) if a.sex == AnimalSex.FEMALE else None)

    groups, seen = [], set()
    calvings, intervals = 0, []
    for c in cycles:
        result = cycle_result(c)
        group = FamilyCalving(cycle_id=c.id, cycle_number=c.cycle_number, calving_date=c.actual_calving_date, result=result,
                              abortion_stage=_value(c.abortion_stage))
        if result == CALVED:
            calvings += 1
            if c.calving_interval_days is not None:
                intervals.append(c.calving_interval_days)
            rows = c.offspring or ([dict(outcome="LIVE", animal_id=c.calf_animal_id)] if c.calf_animal_id else [])
            for r in rows:
                a = children.get(r.get("animal_id"))
                if a:
                    seen.add(a.id)
                outcome = "LIVE" if r.get("outcome") == "LIVE" else "STILLBIRTH"
                stats["live"] += int(outcome == "LIVE")
                group.calves.append(calf_row(outcome, a, sex=r.get("sex"), tag=r.get("tag"),
                                             temp=bool(r.get("temp")), fallback_born=c.actual_calving_date))
        groups.append(group)
    for a in sorted((a for a in children.values() if a.id not in seen), key=lambda a: a.id):
        groups.append(FamilyCalving(calving_date=born_on(a.birth_date, a.acquisition_type, a.acquisition_date),
                                    result="NO_RECORD", calves=[calf_row("LIVE", a)]))
    groups.sort(key=lambda g: (g.calving_date or date.min, g.cycle_number or 0), reverse=True)
    last = max((c.actual_calving_date for c in cycles if cycle_result(c) == CALVED and c.actual_calving_date),
               default=None)
    productivity = FamilyProductivity(
        calvings=calvings, live_calves=stats["live"], weaning_base=stats["base"], weaned=stats["weaned"],
        weaned_pct=round(100 * stats["weaned"] / stats["base"], 1) if stats["base"] else None,
        avg_interval_days=round(sum(intervals) / len(intervals), 1) if intervals else None,
        last_calving_date=last, offspring_sold=stats["sold"], offspring_sales_tzs=round(stats["sales"], 2),
        offspring_sold_unpriced=stats["unpriced"])
    return groups, productivity


async def _own_offspring_counts(db, female_ids) -> Dict[int, int]:
    """Live offspring per female: LIVE rows in her calved cycles plus dam_id children outside them."""
    ids = set(female_ids)
    if not ids:
        return {}
    counts = {i: 0 for i in ids}
    in_cycles: Dict[int, set] = {i: set() for i in ids}
    for c in (await db.execute(select(ReproductiveCycle).where(ReproductiveCycle.animal_id.in_(ids)))).scalars():
        if cycle_result(c) != CALVED:
            continue
        for r in c.offspring or ([dict(outcome="LIVE", animal_id=c.calf_animal_id)] if c.calf_animal_id else []):
            if r.get("outcome") == "LIVE":
                counts[c.animal_id] += 1
                if r.get("animal_id"):
                    in_cycles[c.animal_id].add(r["animal_id"])
    for child_id, dam_id in (await db.execute(select(Animal.id, Animal.dam_id).where(Animal.dam_id.in_(ids)))).all():
        if child_id not in in_cycles[dam_id]:
            counts[dam_id] += 1
    return counts


# ---------------------------------------------------------------- Set dam
async def set_dam(db: AsyncSession, animal: Animal, dam_tag: str, *, user_id: int, note: Optional[str] = None):
    """Validate and write animals.dam_id + mother_tag and one audit row (caller commits). Returns age_checked."""
    species = _value(animal.species)
    matches = await tag_match(db, dam_tag, [Animal.sex == AnimalSex.FEMALE, Animal.species == animal.species,
                                            Animal.id != animal.id])
    if not matches:
        others = await tag_match(db, dam_tag, [Animal.id != animal.id])
        if others:
            other = await db.get(Animal, next(iter(others)))
            if other.sex != AnimalSex.FEMALE:
                invalid(f"{other.tag_number} is male; a dam must be female.")
            invalid(f"{other.tag_number} is {_value(other.species)}; the dam must be {species}.")
        invalid(f"No female {species} matches tag '{dam_tag.strip()}'.")
    if len(matches) > 1:
        tags = ", ".join(sorted(m["id_value"] for m in matches.values())[:5])
        invalid(f"Tag '{dam_tag.strip()}' matches {len(matches)} females ({tags}). Enter the full tag.")
    dam = await db.get(Animal, next(iter(matches)))
    if animal.dam_id == dam.id:
        invalid(f"{dam.tag_number} is already recorded as the dam.")
    # No loops: the new dam may not descend from this animal.
    cursor, hops = dam, 0
    while cursor is not None and cursor.dam_id and hops < 50:
        if cursor.dam_id == animal.id:
            invalid(f"{dam.tag_number} is a descendant of {animal.tag_number}.")
        cursor, hops = await db.get(Animal, cursor.dam_id), hops + 1
    calf_born = born_on(animal.birth_date, animal.acquisition_type, animal.acquisition_date)
    dam_born = born_on(dam.birth_date, dam.acquisition_type, dam.acquisition_date)
    age_checked = bool(calf_born and dam_born)
    if age_checked:
        gestation = GESTATION_DAYS.get(animal.species, 283)
        if (calf_born - dam_born).days < gestation:
            invalid(f"{dam.tag_number} (born {dam_born:%d %b %Y}) must be at least {gestation} days older than "
                    f"{animal.tag_number} (born {calf_born:%d %b %Y}).")
    db.add(AnimalDamChange(
        animal_id=animal.id, old_dam_id=animal.dam_id, new_dam_id=dam.id, old_mother_tag=animal.mother_tag,
        new_mother_tag=dam.tag_number, age_checked=age_checked, note=(note or "").strip() or None,
        changed_by=user_id, changed_at=datetime.now(timezone.utc)))
    animal.dam_id = dam.id
    animal.mother_tag = dam.tag_number
    await db.flush()
    return dam, age_checked
