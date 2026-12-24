"""Death causes, mortality thresholds, the mortality report, targets and the 1 Jan head."""
import logging
from datetime import date
from decimal import Decimal
from typing import List, Optional

from auth import require_roles
from internal_auth import require_scheduler_service_account
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, Query
from models import Category, DailyLog, DeathCause, Event, EventType, HerdOpening, Location, MortalityTarget, MortalityThreshold, SpeciesType, User, UserRole
from schemas import (
    CloseYearResult, DeathCauseCreate, DeathCauseResponse, DeathCauseUpdate, HerdOpeningRow, MortalityReportResponse,
    MortalityTargetCreate, MortalityTargetResponse, MortalityTargetUpdate, MortalityThresholdResponse,
    MortalityThresholdUpdate,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from services.common import _ANY_ROLE
from services.death_records import DeathFilters, check_filters
from services.death_reviews import cause_heads
from services.herd_opening import close_year, eat_today, rebuild_herd_opening
from services.mortality_analytics import year_analytics
from services.mortality_breakdowns import breakdowns
from services.stock_snapshot import build_stock_snapshot

router = APIRouter()
logger = logging.getLogger(__name__)

# ---------- Structured mortality ----------

async def _get_death_cause(db, cause_id):
    cause = await db.get(DeathCause, cause_id)
    if cause is None:
        raise HTTPException(status_code=404, detail="Death cause not found")
    return cause


async def _save_death_cause(db, cause):
    try:
        db.add(cause)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A death cause with this name already exists")
    await db.refresh(cause)
    return cause


@router.get("/death-causes", response_model=List[DeathCauseResponse])
async def list_death_causes(
    is_active: bool = True,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    return (await db.execute(select(DeathCause).where(DeathCause.is_active == is_active)
                            .order_by(DeathCause.sort_order, DeathCause.name))).scalars().all()


@router.post("/death-causes", response_model=DeathCauseResponse)
async def create_death_cause(
    data: DeathCauseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    return await _save_death_cause(db, DeathCause(**data.model_dump()))


@router.put("/death-causes/{cause_id}", response_model=DeathCauseResponse)
async def update_death_cause(
    cause_id: int, data: DeathCauseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    cause = await _get_death_cause(db, cause_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(cause, key, value)
    return await _save_death_cause(db, cause)


@router.delete("/death-causes/{cause_id}")
async def deactivate_death_cause(
    cause_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    cause = await _get_death_cause(db, cause_id)
    cause.is_active = False
    await db.commit()
    return {"message": "Death cause deactivated"}


@router.get("/settings/mortality-thresholds", response_model=List[MortalityThresholdResponse])
async def get_mortality_thresholds(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    return (await db.execute(select(MortalityThreshold).order_by(MortalityThreshold.species))).scalars().all()


@router.put("/settings/mortality-thresholds", response_model=List[MortalityThresholdResponse])
async def update_mortality_thresholds(
    data: List[MortalityThresholdUpdate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    if len({item.species for item in data}) != len(data):
        raise HTTPException(status_code=400, detail="Each species may appear only once")
    # Dialect-specific ON CONFLICT keeps first-time concurrent upserts atomic.
    if db.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as threshold_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as threshold_insert
    try:
        for item in sorted(data, key=lambda item: item.species.value):
            statement = threshold_insert(MortalityThreshold).values(
                species=item.species, threshold=item.threshold, updated_by=current_user.id,
            )
            await db.execute(statement.on_conflict_do_update(
                index_elements=[MortalityThreshold.species],
                set_={"threshold": item.threshold, "updated_by": current_user.id, "updated_at": func.now()},
            ))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return (await db.execute(select(MortalityThreshold).order_by(MortalityThreshold.species)
                            .execution_options(populate_existing=True))).scalars().all()


BUCKETS = ("day", "week", "month")


@router.get("/reports/mortality", response_model=MortalityReportResponse)
async def mortality_report(
    date_from: Optional[date] = None, date_to: Optional[date] = None,
    location_id: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    year: Optional[int] = None,
    as_of: Optional[date] = None,
    farm: Optional[int] = None,
    category_id: Optional[int] = None,
    bucket: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Mortality report. date_from/date_to drive the original fields (unchanged); year/as_of drive the
    calendar-year analytics added in decision 0016. `farm` is an alias of `location_id`. Never writes."""
    today = eat_today()
    if farm is not None and location_id is not None and farm != location_id:
        raise HTTPException(status_code=400, detail="farm and location_id disagree")
    location_id = location_id if location_id is not None else farm
    if bucket is not None and bucket not in BUCKETS:
        raise HTTPException(status_code=400, detail="bucket must be day, week or month")
    if year is None:
        year = as_of.year if as_of is not None else today.year
    if year > today.year or year < 2000:
        raise HTTPException(status_code=400, detail="year must be between 2000 and the current year")
    if as_of is None:
        as_of = today if year == today.year else date(year, 12, 31)
    if as_of.year != year:
        raise HTTPException(status_code=400, detail="as_of must fall inside year")
    if (date_from is None) != (date_to is None):
        raise HTTPException(status_code=400, detail="Give both date_from and date_to, or neither")
    if date_from is None:
        date_from, date_to = date(year, 1, 1), as_of
    if date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")
    analytics = await year_analytics(db, year=year, as_of=as_of, location_id=location_id, species=species,
                                     category_id=category_id, bucket=bucket)
    opening = await build_stock_snapshot(db, date_from, location_id)
    closing = await build_stock_snapshot(db, date_to, location_id)
    stocks = {}
    for snapshot, boundary in ((opening, 0), (closing, 1)):
        for (loc, sp, _category), value in snapshot.items():
            if location_id is not None and loc != location_id:
                continue
            if species is not None and species != sp:
                continue
            stocks.setdefault((loc, sp), [0, 0])[boundary] += value["count"]
    query = (select(Event, DailyLog.log_date, DailyLog.location_id, DeathCause.name, DeathCause.id)
             .join(DailyLog, Event.daily_log_id == DailyLog.id)
             .outerjoin(DeathCause, Event.cause_of_death_id == DeathCause.id)
             .where(Event.event_type == EventType.DEATH,
                    DailyLog.log_date >= date_from, DailyLog.log_date <= date_to))
    if location_id is not None:
        query = query.where(DailyLog.location_id == location_id)
    if species is not None:
        query = query.where(Event.species == species)
    events = (await db.execute(query)).all()
    deaths, causes, cause_ids = {}, {}, {}
    total = 0
    # Twelve calendar months ending in date_to's month, clipped to the range.
    end_month = (date_to.year - 1) * 12 + date_to.month - 1
    start_month = max((date_from.year - 1) * 12 + date_from.month - 1, end_month - 11)
    months = {}
    for index in range(start_month, end_month + 1):
        key = f"{index // 12 + 1:04d}-{index % 12 + 1:02d}"
        months[key] = {"month": key, "deaths": 0, "by_species": {sp.value: 0 for sp in SpeciesType}}
    # A submitted death review's confirmed cause replaces the logged cause for the head it covers.
    heads = await cause_heads(db, [(event.id, event.count, cause_id, cause) for event, _d, _l, cause, cause_id in events])
    for event, day, loc, cause, cause_id in events:
        key = (loc, event.species)
        deaths[key] = deaths.get(key, 0) + event.count
        stocks.setdefault(key, [0, 0])
        total += event.count
        for part_id, part_name, head in heads[event.id]:
            if part_name is not None:
                causes[part_name] = causes.get(part_name, 0) + head
                cause_ids[part_name] = part_id
        month = day.strftime("%Y-%m")
        if month in months:
            months[month]["deaths"] += event.count
            months[month]["by_species"][event.species.value] += event.count
    thresholds = {row.species: row.threshold for row in
                  (await db.execute(select(MortalityThreshold))).scalars().all()}
    locations = {row.id: row.name for row in (await db.execute(select(Location))).scalars().all()}

    def metrics(sp, count, bounds):
        average = Decimal(bounds[0] + bounds[1]) / 2
        rate = Decimal(count) / average * 100 if average > 0 else None
        threshold = thresholds.get(sp)
        return dict(species=sp, deaths=count, avg_stock=float(average),
                    mortality_rate_pct=round(float(rate), 2) if rate is not None else None,
                    threshold_pct=float(threshold) if threshold is not None else None,
                    is_alert=rate is not None and threshold is not None and rate > threshold)

    farms, aggregate = [], {}
    for (loc, sp), bounds in stocks.items():
        count = deaths.get((loc, sp), 0)
        if not count and not any(bounds):
            continue
        farms.append(dict(farm=locations.get(loc, "Unknown"), location_id=loc, **metrics(sp, count, bounds)))
        combined = aggregate.setdefault(sp, [0, 0, 0])
        combined[0] += bounds[0]
        combined[1] += bounds[1]
        combined[2] += count
    farms.sort(key=lambda row: (not row["is_alert"], -(row["mortality_rate_pct"] or 0), row["farm"], row["species"].value))
    return MortalityReportResponse(
        summary={"total_deaths": total, "period": {"from": date_from, "to": date_to}},
        by_species=[metrics(sp, values[2], values[:2]) for sp, values in sorted(aggregate.items(), key=lambda pair: pair[0].value)],
        by_farm=farms,
        by_cause=[dict(cause_name=name, cause_id=cause_ids.get(name), count=count, pct_of_total=round(count / total * 100, 2) if total else 0)
                  for name, count in sorted(causes.items(), key=lambda pair: (pair[0].lower() == "unknown", -pair[1], pair[0]))],
        by_month=list(months.values()), flagged=[row for row in farms if row["is_alert"]],
        **analytics,
    )


@router.get("/reports/mortality/analytics")
async def mortality_analytics(
    year: Optional[int] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
    farm: List[int] = Query(default=[]), species: List[SpeciesType] = Query(default=[]),
    category: List[int] = Query(default=[]),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Breakdowns for the Mortality page tabs (decision 0021). Same filters as /api/deaths; every bucket
    returns the /api/deaths filters that list exactly its deaths. Never writes."""
    filters = check_filters(DeathFilters(year=year, date_from=date_from, date_to=date_to, farm=farm,
                                         species=list(species), category=category))
    return await breakdowns(db, filters)


# ---------- Mortality targets (admin CRUD) ----------

async def _check_target(db, species, category_id, year, exclude_id=None):
    if category_id is not None:
        category = await db.get(Category, category_id)
        if category is None:
            raise HTTPException(status_code=404, detail="Category not found")
        if category.species != species:
            raise HTTPException(status_code=400, detail="Category belongs to another species")
    query = select(MortalityTarget).where(MortalityTarget.year == year, MortalityTarget.species == species)
    query = query.where(MortalityTarget.category_id.is_(None) if category_id is None
                        else MortalityTarget.category_id == category_id)
    clash = next((row for row in (await db.execute(query)).scalars().all() if row.id != exclude_id), None)
    if clash is not None:
        raise HTTPException(status_code=409, detail="A target for this year, species and category already exists")


@router.get("/mortality-targets", response_model=List[MortalityTargetResponse])
async def list_mortality_targets(
    year: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    query = select(MortalityTarget).order_by(MortalityTarget.year, MortalityTarget.species, MortalityTarget.category_id)
    if year is not None:
        query = query.where(MortalityTarget.year == year)
    return (await db.execute(query)).scalars().all()


@router.post("/mortality-targets", response_model=MortalityTargetResponse)
async def create_mortality_target(
    data: MortalityTargetCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    await _check_target(db, data.species, data.category_id, data.year)
    target = MortalityTarget(**data.model_dump(), updated_by=current_user.id)
    db.add(target)
    await db.commit()
    await db.refresh(target)
    return target


async def _get_target(db, target_id):
    target = await db.get(MortalityTarget, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Mortality target not found")
    return target


@router.put("/mortality-targets/{target_id}", response_model=MortalityTargetResponse)
async def update_mortality_target(
    target_id: int, data: MortalityTargetUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    target = await _get_target(db, target_id)
    changes = data.model_dump(exclude_unset=True)
    await _check_target(db, changes.get("species", target.species), changes.get("category_id", target.category_id),
                        changes.get("year", target.year), exclude_id=target.id)
    for key, value in changes.items():
        setattr(target, key, value)
    target.updated_by = current_user.id
    await db.commit()
    await db.refresh(target)
    return target


@router.delete("/mortality-targets/{target_id}")
async def delete_mortality_target(
    target_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    await db.delete(await _get_target(db, target_id))
    await db.commit()
    return {"message": "Mortality target deleted"}


# ---------- Head on 1 January ----------

@router.get("/herd-opening", response_model=List[HerdOpeningRow])
async def list_herd_opening(
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Saved 1 Jan rows for a year (empty until a report or a rebuild has computed them)."""
    return (await db.execute(select(HerdOpening).where(HerdOpening.year == year)
                             .order_by(HerdOpening.location_id, HerdOpening.species, HerdOpening.category_id))).scalars().all()


@router.post("/admin/herd-opening/{year}/rebuild", response_model=List[HerdOpeningRow])
async def rebuild_herd_opening_route(
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    if year < 2000 or year > eat_today().year:
        raise HTTPException(status_code=400, detail="year must be between 2000 and the current year")
    await rebuild_herd_opening(db, year, current_user.id)
    return await list_herd_opening(year, db, current_user)


@router.post("/internal/herd-opening/close-year", response_model=CloseYearResult)
async def close_year_job(
    db: AsyncSession = Depends(get_db),
    caller: str = Depends(require_scheduler_service_account),
):
    """Cloud Scheduler, 1 Jan 00:30 EAT (decision 0017): save the new year's 1 Jan head if not saved yet.
    The year comes from the EAT clock. Existing rows are left untouched, so retries are harmless."""
    year = eat_today().year
    status, rows = await close_year(db, year)
    logger.info("close-year job by %s: year %s %s (%s rows)", caller, year, status, rows)
    return CloseYearResult(year=year, status=status, rows=rows)
