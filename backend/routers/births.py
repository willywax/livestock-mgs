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
from models import Animal, AnimalIdentifier, AnimalStatus, Location, SpeciesType, UserRole
from services.births import TEMP_TAG_MAX_DAYS, save_birth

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
    return {'temp_tag_max_days': TEMP_TAG_MAX_DAYS, 'items': rows}
