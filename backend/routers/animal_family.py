"""Animal Family tab (decision 0015): GET family for any role; admin-only Set dam with an audit row."""
from auth import require_roles
from database import get_db
from fastapi import APIRouter, Depends
from models import User, UserRole
from schemas.animal_family import AnimalFamilyResponse, SetDamRequest, SetDamResponse
from sqlalchemy.ext.asyncio import AsyncSession

from services.common import _ANY_ROLE, _require_animal
from services.family import build_family, set_dam

router = APIRouter()


@router.get("/animals/{animal_id}/family", response_model=AnimalFamilyResponse)
async def get_animal_family(
    animal_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    return await build_family(db, await _require_animal(db, animal_id))


@router.post("/animals/{animal_id}/dam", response_model=SetDamResponse)
async def set_animal_dam(
    animal_id: int,
    data: SetDamRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    animal = await _require_animal(db, animal_id)
    dam, age_checked = await set_dam(db, animal, data.dam_tag, user_id=current_user.id, note=data.note)
    await db.commit()
    message = f"Dam set to {dam.tag_number}."
    if not age_checked:
        message += " Ages not checked: a birth date is unknown."
    return SetDamResponse(family=await build_family(db, animal), age_checked=age_checked, message=message)
