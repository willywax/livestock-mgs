"""Resolve a dam from tag text or a daily-log BIRTH event (read-only; no writes).

Shared by the reproduction reports (abortions) and the calving backfill. Moved here from
reports_router.py so services never import a router module.
"""
from datetime import date
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (Animal, AnimalAcquisitionType, AnimalSex, DailyLog, Event, EventAnimalLink,
                    EventType, SpeciesType)
from services.tag_search import tag_match


async def _females_by_tag(db: AsyncSession, tags, species_list=None) -> Dict[tuple, list]:
    """Registered females keyed by (trimmed lower-case tag, species), for the given tags."""
    wanted = {t.strip().lower() for t in tags if t and t.strip()}
    by_tag: Dict[tuple, list] = {}
    for tag in wanted:
        for species in species_list or SpeciesType:
            matches = await tag_match(db, tag, [Animal.sex == AnimalSex.FEMALE, Animal.species == species])
            rows = (await db.execute(select(Animal.id, Animal.tag_number, Animal.species, Animal.location_id)
                                    .where(Animal.id.in_(matches)).order_by(Animal.id))).all()
            by_tag[(tag, species)] = rows
    return by_tag


def _pick_dam(by_tag, tag, species, location_id, exclude_id=None) -> Optional[int]:
    """Same species; a female at `location_id` wins, else a single match (ambiguous -> None)."""
    candidates = [d for d in by_tag.get((tag.strip().lower(), species), []) if d.id != exclude_id]
    local = [d for d in candidates if d.location_id == location_id]
    match = local[0] if local else (candidates[0] if len(candidates) == 1 else None)
    return match.id if match else None


def born_on(birth_date, acquisition_type, acquisition_date) -> Optional[date]:
    """An animal's birth day: birth_date, else the acquisition date of a BORN animal."""
    if birth_date:
        return birth_date
    return acquisition_date if acquisition_type == AnimalAcquisitionType.BORN else None


async def resolve_mother_tags(db: AsyncSession, animal_ids=None) -> List[Tuple[int, int, date]]:
    """(calf_id, dam_id, birth day) for animals whose mother_tag names one registered female.

    `animal_ids` limits the calves considered (None = all).
    """
    q = (select(Animal.id, Animal.mother_tag, Animal.species, Animal.location_id, Animal.birth_date,
                Animal.acquisition_type, Animal.acquisition_date)
         .where(Animal.mother_tag.isnot(None), func.trim(Animal.mother_tag) != ""))
    calves = (await db.execute(q)).all()
    if animal_ids is not None:
        wanted = set(animal_ids)
        calves = [c for c in calves if c.id in wanted]
    by_tag = {}
    for species in {c.species for c in calves}:
        by_tag.update(await _females_by_tag(db, [c.mother_tag for c in calves if c.species == species], [species]))
    out = []
    for c in calves:
        born = born_on(c.birth_date, c.acquisition_type, c.acquisition_date)
        dam_id = _pick_dam(by_tag, c.mother_tag, c.species, c.location_id, exclude_id=c.id)
        if born and dam_id:
            out.append((c.id, dam_id, born))
    return out


async def resolve_birth_event_dams(db: AsyncSession, animal_ids) -> Dict[int, dict]:
    """For calves linked as 'offspring' to a daily-log BIRTH event: {calf_id: {dam_id, log_date, ambiguous}}.

    The dam is the event's single active 'mother' link; with no link, the event's mother_tag text
    (comma-separated) must resolve to exactly one female. dam_id is None when ambiguous or unresolved.
    """
    wanted = set(animal_ids)
    if not wanted:
        return {}
    link = EventAnimalLink
    births = [b for b in (await db.execute(
        select(link.animal_id, Event.id, Event.mother_tag, Event.species, DailyLog.log_date, DailyLog.location_id)
        .join(Event, Event.id == link.event_id).join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(link.role == "offspring", link.is_active.is_(True), Event.event_type == EventType.BIRTH)
        .order_by(link.animal_id, Event.id)
    )).all() if b.animal_id in wanted]
    event_ids = {b.id for b in births}
    mothers: Dict[int, set] = {}
    if event_ids:
        for event_id, dam_id in (await db.execute(
            select(link.event_id, link.animal_id)
            .where(link.role == "mother", link.is_active.is_(True), link.event_id.isnot(None))
        )).all():
            if event_id not in event_ids:
                continue
            mothers.setdefault(event_id, set()).add(dam_id)
    unlinked = [b for b in births if b.id not in mothers and b.mother_tag and b.mother_tag.strip()]
    by_tag = await _females_by_tag(db, [t for b in unlinked for t in b.mother_tag.split(",")])
    out: Dict[int, dict] = {}
    for b in births:
        if b.animal_id in out:  # first BIRTH event wins
            continue
        if b.id in mothers:
            dams = set(mothers[b.id])
        else:
            dams = {_pick_dam(by_tag, t, b.species, b.location_id, exclude_id=b.animal_id)
                    for t in (b.mother_tag or "").split(",") if t.strip()} - {None}
        dams.discard(b.animal_id)
        out[b.animal_id] = dict(dam_id=next(iter(dams)) if len(dams) == 1 else None,
                                log_date=b.log_date, ambiguous=len(dams) > 1)
    return out
