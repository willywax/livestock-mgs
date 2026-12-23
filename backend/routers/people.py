"""People named on death reviews (staff, vets, others). Read: any role. Write: admin. Decision 0020."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_roles
from database import get_db
from models import Location, Person, User, UserRole
from schemas.death_reviews import PersonCreate, PersonUpdate
from services.common import _ANY_ROLE
from services.death_reviews import PERSON_ROLES

router = APIRouter()


def _out(p: Person) -> dict:
    return dict(id=p.id, name=p.name, role=p.role, farm_id=p.farm_id, phone=p.phone, active=p.active)


async def _check(db, values: dict) -> None:
    if 'name' in values and not (values['name'] or '').strip():
        raise HTTPException(status_code=422, detail='Name is required.')
    if values.get('role') is not None and values['role'] not in PERSON_ROLES:
        raise HTTPException(status_code=422, detail='Role must be STAFF, VET or OTHER.')
    if values.get('farm_id') is not None and await db.get(Location, values['farm_id']) is None:
        raise HTTPException(status_code=422, detail='Farm not found.')


@router.get('/people')
async def list_people(
    active: Optional[bool] = None, db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    query = select(Person).order_by(Person.active.desc(), Person.name)
    if active is not None:
        query = query.where(Person.active.is_(active))
    return [_out(p) for p in (await db.scalars(query)).all()]


@router.post('/people')
async def create_person(
    data: PersonCreate, db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    values = data.model_dump()
    await _check(db, values)
    values['name'] = values['name'].strip()
    person = Person(**values)
    db.add(person)
    await db.commit()
    return _out(person)


@router.put('/people/{person_id}')
async def update_person(
    person_id: int, data: PersonUpdate, db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    """People are deactivated (active=false), never deleted, so old reviews keep their names."""
    person = await db.get(Person, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail='Person not found')
    values = data.model_dump(exclude_unset=True)
    await _check(db, values)
    for name, value in values.items():
        if name in ('role', 'active', 'name') and value is None:
            continue
        setattr(person, name, value.strip() if name == 'name' else value)
    await db.commit()
    return _out(person)
