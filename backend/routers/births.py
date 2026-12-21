"""Birth entry and the temporary-tag work queue."""
from datetime import date
from typing import Optional, List
from zoneinfo import ZoneInfo
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from auth import require_roles
from database import get_db
from models import Animal, AnimalIdentifier, AnimalStatus, DailyLog, Event, EventType, Location, SpeciesType, UserRole
from services.births import TEMP_TAG_MAX_DAYS, save_birth
from services.cycle_outcome import ABORTION_RETAG_DAYS
from sqlalchemy import func, or_
from datetime import timedelta

router = APIRouter()


class BirthCreate(BaseModel):
    dam_tag: Optional[str] = None
    species: SpeciesType
    location_id: int
    birth_date: date
    offspring: Optional[List[dict]] = None


@router.post('/births')
async def create_birth(data: BirthCreate, db=Depends(get_db),
                       user=Depends(require_roles(UserRole.ADMIN, UserRole.DATA_ENTRY))):
    cycle = await save_birth(db, **data.model_dump(), user_id=user.id)
    await db.commit()
    return {'cycle_id': cycle.id, 'dam_id': cycle.animal_id, 'offspring': cycle.offspring,
            'calving_interval_days': cycle.calving_interval_days}


@router.get('/animals/to-tag')
async def to_tag(db=Depends(get_db), user=Depends(require_roles(UserRole.ADMIN, UserRole.DATA_ENTRY, UserRole.VIEWER))):
    # A real active identifier removes the animal from this queue even if its primary is still TEMP.
    real_identifier = select(AnimalIdentifier.id).where(
        AnimalIdentifier.animal_id == Animal.id, AnimalIdentifier.is_active.is_(True),
        ~AnimalIdentifier.id_value.ilike('TEMP-%')).exists()
    animals = (await db.execute(select(Animal).where(Animal.status == AnimalStatus.ACTIVE,
        Animal.is_temp_tag.is_(True), ~real_identifier).order_by(Animal.birth_date, Animal.id))).scalars().all()
    locations = dict((await db.execute(select(Location.id, Location.name))).all())
    dams = {a.id: a.tag_number for a in (await db.execute(select(Animal).where(
        Animal.id.in_({a.dam_id for a in animals if a.dam_id})))).scalars().all()}
    today = datetime.now(ZoneInfo('Africa/Nairobi')).date()
    rows = []
    for animal in animals:
        born = animal.birth_date or animal.acquisition_date
        age = (today - born).days
        rows.append(dict(id=animal.id, tag_number=animal.tag_number, species=animal.species,
            age_days=age, farm=locations.get(animal.location_id), dam_id=animal.dam_id,
            dam_tag=dams.get(animal.dam_id) or animal.mother_tag,
            urgency='red' if age > TEMP_TAG_MAX_DAYS else 'amber' if age >= 30 else 'normal'))
    # Daily-log abortions with no dam tag (her tag fell off): retag her and add the tag to the event
    # within ABORTION_RETAG_DAYS; adding it closes her cycle. Listed for a year, red when overdue.
    blank = lambda col: or_(col.is_(None), func.trim(col) == '')  # noqa: E731
    pending = (await db.execute(select(Event, DailyLog).join(DailyLog, DailyLog.id == Event.daily_log_id).where(
        Event.event_type == EventType.ABORTION, blank(Event.mother_tag), blank(Event.animal_tags),
        DailyLog.log_date >= today - timedelta(days=365)).order_by(DailyLog.log_date, Event.id))).all()
    abortions = []
    for event, log in pending:
        days = (today - log.log_date).days
        abortions.append(dict(event_id=event.id, log_id=log.id, log_date=log.log_date, species=event.species,
            farm=locations.get(log.location_id), count=event.count, abortion_stage=event.abortion_stage,
            days_since=days, days_left=ABORTION_RETAG_DAYS - days, is_locked=bool(log.is_locked),
            urgency='red' if days > ABORTION_RETAG_DAYS else 'amber' if days >= ABORTION_RETAG_DAYS - 7 else 'normal'))
    return {'temp_tag_max_days': TEMP_TAG_MAX_DAYS, 'items': rows,
            'abortion_retag_days': ABORTION_RETAG_DAYS, 'pending_abortions': abortions}
