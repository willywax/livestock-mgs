"""Death list, death record and export (read-only, every role). Decision 0019."""
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_roles
from database import get_db
from models import AnimalSex, SpeciesType, User
from services.common import _ANY_ROLE
from services.death_records import DeathFilters, check_filters, death_record, export_csv, export_xlsx, load_rows

router = APIRouter()
PAGE_SIZE, MAX_PAGE_SIZE = 50, 200


def death_filters(
    year: Optional[int] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
    farm: List[int] = Query(default=[]), species: List[SpeciesType] = Query(default=[]),
    category: List[int] = Query(default=[]), sex: Optional[AnimalSex] = None,
    age_group: List[str] = Query(default=[]), death_type: List[str] = Query(default=[]),
    cause: Optional[str] = None, cause_id: Optional[int] = None, preventable: Optional[str] = None,
    review_status: Optional[str] = None, treated_by: Optional[str] = None, tag: Optional[str] = None,
    treated: Optional[str] = None, treated_by_is: Optional[str] = None, dam_id: Optional[int] = None,
    cause_logged_id: Optional[int] = None, cause_match: Optional[str] = None,
    days_sick_band: List[str] = Query(default=[]), delay_band: List[str] = Query(default=[]),
    treatment_delay_band: List[str] = Query(default=[]), prevention: Optional[str] = None,
    prevention_type: Optional[str] = None,
    sort: str = 'death_date', order: str = 'desc',
) -> DeathFilters:
    return check_filters(DeathFilters(
        year=year, date_from=date_from, date_to=date_to, farm=farm, species=[s for s in species],
        category=category, sex=sex.value if sex else None, age_group=age_group, death_type=death_type,
        cause=cause, cause_id=cause_id, preventable=preventable, review_status=review_status,
        treated_by=treated_by, tag=tag, treated=treated, treated_by_is=treated_by_is, dam_id=dam_id,
        cause_logged_id=cause_logged_id, cause_match=cause_match, days_sick_band=days_sick_band,
        delay_band=delay_band, treatment_delay_band=treatment_delay_band, prevention=prevention,
        prevention_type=prevention_type,
        sort=sort, order=order))


@router.get('/deaths')
async def list_deaths(
    filters: DeathFilters = Depends(death_filters),
    page: int = Query(1, ge=1), page_size: int = Query(PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    rows = await load_rows(db, filters)
    start = (page - 1) * page_size
    return dict(total=len(rows), total_head=sum(row['head'] for row in rows), page=page, page_size=page_size,
                rows=rows[start:start + page_size])


@router.get('/deaths/export')
async def export_deaths(
    filters: DeathFilters = Depends(death_filters), format: str = Query('csv', pattern='^(csv|xlsx)$'),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    rows = await load_rows(db, filters)
    if format == 'xlsx':
        body, media = export_xlsx(rows), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        body, media = export_csv(rows), 'text/csv; charset=utf-8'
    return Response(body, media_type=media,
                    headers={'Content-Disposition': f'attachment; filename="deaths.{format}"'})


@router.get('/deaths/{event_id}')
async def get_death(
    event_id: int, animal_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    return await death_record(db, event_id, animal_id)
