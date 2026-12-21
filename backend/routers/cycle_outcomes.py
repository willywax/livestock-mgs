"""Close old reproductive cycles in bulk or from a CSV, and read a cycle's change history.

Static paths (/cycle-outcomes/...) only; /reproductive-cycles/{id}/changes is a sub-path of the
dynamic cycle route and does not clash with it. Logic lives in services/cycle_outcome.py.
"""
from typing import List, Optional

from auth import require_roles
from database import get_db
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from models import ReproductiveCycle, SpeciesType, User, UserRole
from schemas import CycleChangeResponse, CycleOutcomeApply
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.common import _ANY_ROLE
from services.cycle_outcome import apply_result, close_candidates, cycle_changes, preview_csv

router = APIRouter()
_MAX_CSV_BYTES = 2 * 1024 * 1024


@router.get("/cycle-outcomes/candidates")
async def list_close_candidates(
    farm: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    """In-progress cycles past their expected date, or PD pregnant more than 10 months ago."""
    return {"rows": await close_candidates(db, farm_id=farm, species=species)}


@router.post("/cycle-outcomes/apply")
async def apply_cycle_outcomes(
    data: CycleOutcomeApply,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    """Set each cycle's result. Each item saves or fails on its own; failures are listed."""
    saved, failed = [], []
    for item in data.items:
        try:
            async with db.begin_nested():
                cycle = await db.get(ReproductiveCycle, item.cycle_id)
                if cycle is None:
                    raise HTTPException(404, "Reproductive cycle not found")
                await apply_result(
                    db, cycle, result=item.result, day=item.event_date, outcome=item.outcome,
                    stage=item.abortion_stage, calf_tag=item.calf_tag, calf_temp=item.calf_temp,
                    calf_sex=item.calf_sex, note=item.note, user_id=current_user.id, source=data.source)
            saved.append(item.cycle_id)
        except HTTPException as exc:
            failed.append({"cycle_id": item.cycle_id, "error": exc.detail})
    await db.commit()
    return {"saved": saved, "failed": failed}


@router.post("/cycle-outcomes/csv-preview")
async def preview_cycle_outcomes_csv(
    file: UploadFile = File(...),
    farm: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    """Columns dam_tag, result, date, calf_tag, note. Matches rows; saves nothing."""
    raw = await file.read(_MAX_CSV_BYTES + 1)
    if len(raw) > _MAX_CSV_BYTES:
        raise HTTPException(413, "The file is larger than 2 MB.")
    return await preview_csv(db, raw, farm_id=farm, species=species)


@router.get("/reproductive-cycles/{cycle_id}/changes", response_model=List[CycleChangeResponse])
async def list_cycle_changes(
    cycle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    rows = await cycle_changes(db, [cycle_id])
    names = {}
    user_ids = {r.changed_by for r in rows if r.changed_by}
    if user_ids:
        names = dict((await db.execute(select(User.id, User.name).where(User.id.in_(user_ids)))).all())
    out = []
    for row in rows:
        item = CycleChangeResponse.model_validate(row)
        item.changed_by_name = names.get(row.changed_by)
        out.append(item)
    return out
