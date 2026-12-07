"""Read-only reproduction reports: /api/reports/{calving,reproductive-status,abortions}.

Kept separate from server.py's api_router. The paths here must never collide with the existing
/api/reports/* routes (daily, range, analytics, detailed, sales, mortality), which are left alone.
Queries use SQLAlchemy Core so they run on PostgreSQL and on the SQLite test database; the
"latest cycle per animal" lookup is a row_number() window (portable) instead of LATERAL.

Enum output: calving_outcome (plus UNKNOWN when no outcome is recorded), cycle_status, id_type and by_status keys are the enum NAMES
(LIVE_CALF, OPEN, EID ...) as in the report spec; species, sex, calf_status and abortion_stage
use the API values (cattle, female, active, early ...) like the rest of the API.
"""
from datetime import date, datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_roles
from database import get_db
from models import (
    Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalSex, AnimalStatus, CalvingOutcome, DailyLog,
    Event, EventAnimalLink, EventType, Location, ReproductiveCycle, ReproductiveCycleStatus, ReproductiveEvent,
    ReproductiveEventType, SpeciesType,
    User, UserRole,
)

reports_router = APIRouter(prefix="/api/reports", tags=["reports"])

_ANY_ROLE = (UserRole.ADMIN, UserRole.DATA_ENTRY, UserRole.VIEWER)
# A registered calf with one of these statuses does not prove a live birth (outcome falls back to UNKNOWN).
_NOT_ALIVE = (AnimalStatus.DEAD, AnimalStatus.MISSING)


class TagOut(BaseModel):
    id_type: str
    id_value: str


# ---------- shared helpers ----------
async def _tags_by_animal(db: AsyncSession, animal_ids) -> Dict[int, List[TagOut]]:
    """Active identifiers for all given animals in ONE query, grouped by animal_id."""
    ids = sorted({i for i in animal_ids if i is not None})
    if not ids:
        return {}
    result = await db.execute(
        select(AnimalIdentifier.animal_id, AnimalIdentifier.id_type, AnimalIdentifier.id_value)
        .where(AnimalIdentifier.animal_id.in_(ids), AnimalIdentifier.is_active.is_(True))
        .order_by(AnimalIdentifier.animal_id, AnimalIdentifier.id)
    )
    grouped: Dict[int, List[TagOut]] = {}
    for animal_id, id_type, id_value in result.all():
        grouped.setdefault(animal_id, []).append(TagOut(id_type=id_type.name, id_value=id_value))
    return grouped


def _check_dates(date_from: Optional[date], date_to: Optional[date]) -> None:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")


def _enum_name(member) -> Optional[str]:
    return member.name if member is not None else None


def _enum_value(member) -> Optional[str]:
    return member.value if member is not None else None


# ---------- calving ----------
class CalvingSummary(BaseModel):
    total: int
    live: int
    stillbirths: int
    assisted: int


class CalvingRow(BaseModel):
    dam_tag: str
    dam_tags: List[TagOut]
    location_name: Optional[str] = None
    species: str
    calved_date: date
    calving_outcome: str
    calving_interval_days: Optional[int] = None
    calf_tag: Optional[str] = None
    calf_tags: List[TagOut]
    calf_sex: Optional[str] = None
    calf_status: Optional[str] = None


class CalvingReport(BaseModel):
    summary: CalvingSummary
    rows: List[CalvingRow]


def _parse_species(species: Optional[str]) -> Optional[SpeciesType]:
    """Case-insensitive species query param ('Cattle', 'cattle', 'GOAT'); 422 when unknown."""
    if species is None or not species.strip():
        return None
    try:
        return SpeciesType(species.strip().lower())
    except ValueError:
        allowed = ", ".join(s.value for s in SpeciesType)
        raise HTTPException(status_code=422, detail=f"Unknown species '{species}'. Use one of: {allowed}")


# reproductive_events.calving_outcome is free text: the current API writes "live"/"stillbirth".
_STANDALONE_OUTCOMES = {"live": CalvingOutcome.LIVE_CALF, "stillbirth": CalvingOutcome.STILLBIRTH}


def _standalone_outcome(raw: Optional[str]) -> Optional[CalvingOutcome]:
    """Map a reproductive_events outcome string to CalvingOutcome (None when blank/unrecognised)."""
    key = (raw or "").strip().lower()
    if key in _STANDALONE_OUTCOMES:
        return _STANDALONE_OUTCOMES[key]
    return next((m for m in CalvingOutcome if key in (m.value, m.name.lower())), None)


def _calving_rows_from_sources(cycles, birth_links, offspring_by_event, standalone, tagged_calves):
    """Merge the four places a calving is recorded into one list of plain dicts.

    1. reproductive_cycles with an actual_calving_date (abortions excluded, missing outcome kept);
    2. daily-log BIRTH events: the dam is the 'mother' link (or, when the event has none, its
       mother_tag resolved to a registered female); the event's 'offspring' links are the calves;
    3. standalone reproductive_events CALVING rows (Reproduction page), which carry no calf;
    4. calves whose animals.mother_tag resolves to a dam (birth_date, else BORN acquisition_date).
    Sources are taken in that order. A calf is reported once. A later source is skipped for a
    dam/date an earlier source already covers, but its calf fills a calf-less row of that dam/date.
    """
    rows, covered, seen_calves, calfless = [], set(), set(), {}

    def add(row) -> None:
        rows.append(row)
        if row["calf_id"] is None:
            calfless.setdefault((row["dam_id"], row["calved_date"]), row)
        else:
            seen_calves.add(row["calf_id"])

    for c in cycles:
        add(dict(dam_id=c.animal_id, calved_date=c.actual_calving_date, outcome=c.calving_outcome,
                 interval=c.calving_interval_days, calf_id=c.calf_animal_id, calf_sex=c.calf_sex,
                 order=(0, c.id)))
    covered |= {(r["dam_id"], r["calved_date"]) for r in rows}
    log_days = set()
    for event_id, dam_id, log_date in birth_links:
        calves = [cid for cid in offspring_by_event.get(event_id, []) if cid not in seen_calves]
        if (dam_id, log_date) in covered:  # a cycle already has this calving: lend it the calf if it has none
            if calves and (dam_id, log_date) in calfless:
                calfless.pop((dam_id, log_date))["calf_id"] = calves[0]
                seen_calves.add(calves[0])
            continue
        log_days.add((dam_id, log_date))
        for calf_id in calves or [None]:
            add(dict(dam_id=dam_id, calved_date=log_date, outcome=None, interval=None, calf_id=calf_id,
                     calf_sex=None, order=(1, event_id)))
    covered |= log_days
    for event_id, dam_id, event_date, outcome in standalone:
        if (dam_id, event_date) in covered:
            continue
        covered.add((dam_id, event_date))
        add(dict(dam_id=dam_id, calved_date=event_date, outcome=outcome, interval=None, calf_id=None,
                 calf_sex=None, order=(2, event_id)))
    for calf_id, dam_id, born in tagged_calves:
        if calf_id in seen_calves:
            continue
        if (dam_id, born) in calfless:  # same calving recorded without a calf: attach this one
            calfless.pop((dam_id, born))["calf_id"] = calf_id
            seen_calves.add(calf_id)
        elif (dam_id, born) not in covered:
            add(dict(dam_id=dam_id, calved_date=born, outcome=None, interval=None, calf_id=calf_id,
                     calf_sex=None, order=(3, calf_id)))
    return rows


async def _females_by_tag(db: AsyncSession, tags) -> Dict[tuple, list]:
    """Registered females keyed by (trimmed lower-case tag, species), for the given tags."""
    wanted = {t.strip().lower() for t in tags if t and t.strip()}
    if not wanted:
        return {}
    by_tag: Dict[tuple, list] = {}
    for d in (await db.execute(
        select(Animal.id, Animal.tag_number, Animal.species, Animal.location_id)
        .where(func.lower(func.trim(Animal.tag_number)).in_(wanted), Animal.sex == AnimalSex.FEMALE)
        .order_by(Animal.id)
    )).all():
        by_tag.setdefault((d.tag_number.strip().lower(), d.species), []).append(d)
    return by_tag


def _pick_dam(by_tag, tag, species, location_id, exclude_id=None) -> Optional[int]:
    """Same species; a female at `location_id` wins, else a single match (ambiguous -> None)."""
    candidates = [d for d in by_tag.get((tag.strip().lower(), species), []) if d.id != exclude_id]
    local = [d for d in candidates if d.location_id == location_id]
    match = local[0] if local else (candidates[0] if len(candidates) == 1 else None)
    return match.id if match else None


async def _resolve_tagged_calves(db: AsyncSession):
    """(calf_id, dam_id, birth date) for calves whose mother_tag names a registered female."""
    calves = (await db.execute(
        select(Animal.id, Animal.mother_tag, Animal.species, Animal.location_id, Animal.birth_date,
               Animal.acquisition_type, Animal.acquisition_date)
        .where(Animal.mother_tag.isnot(None), func.trim(Animal.mother_tag) != "")
    )).all()
    by_tag = await _females_by_tag(db, [c.mother_tag for c in calves])
    out = []
    for c in calves:
        born = c.birth_date or (c.acquisition_date if c.acquisition_type == AnimalAcquisitionType.BORN else None)
        dam_id = _pick_dam(by_tag, c.mother_tag, c.species, c.location_id, exclude_id=c.id)
        if born and dam_id:
            out.append((c.id, dam_id, born))
    return out


async def _resolve_unlinked_births(db: AsyncSession, births):
    """(event_id, dam_id, log_date) for BIRTH events with a mother_tag but no active 'mother' link.

    Covers births saved before the dam was registered, or whose link sync was skipped. The text is
    split on commas like the daily-log sync does; each tag resolves as in _pick_dam.
    """
    link = EventAnimalLink
    linked = select(link.event_id).where(link.role == "mother", link.is_active.is_(True),
                                         link.event_id.isnot(None))
    events = (await db.execute(
        select(Event.id, Event.mother_tag, Event.species, DailyLog.log_date, DailyLog.location_id)
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(Event.id.in_(births), Event.mother_tag.isnot(None), func.trim(Event.mother_tag) != "",
               Event.id.not_in(linked))
        .order_by(Event.id)
    )).all()
    tags_by_event = {e.id: [t for t in e.mother_tag.split(",") if t.strip()] for e in events}
    by_tag = await _females_by_tag(db, [t for tags in tags_by_event.values() for t in tags])
    out = []
    for e in events:
        for dam_id in dict.fromkeys(_pick_dam(by_tag, t, e.species, e.location_id) for t in tags_by_event[e.id]):
            if dam_id:
                out.append((e.id, dam_id, e.log_date))
    return out


def _fill_intervals(rows) -> None:
    """calving_interval_days from the dam's previous distinct calving date when not stored."""
    days_by_dam: Dict[int, List[date]] = {}
    for r in rows:
        days_by_dam.setdefault(r["dam_id"], []).append(r["calved_date"])
    for r in rows:
        if r["interval"] is None:
            earlier = [d for d in days_by_dam[r["dam_id"]] if d < r["calved_date"]]
            r["interval"] = (r["calved_date"] - max(earlier)).days if earlier else None


@reports_router.get("/calving", response_model=CalvingReport)
async def calving_report(
    location_id: Optional[int] = None,
    species: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Calvings from cycles, daily-log BIRTH events, standalone CALVING events and dam-linked calves
    (see _calving_rows_from_sources).

    Location/species filter on the dam's current record. All of a dam's calvings are loaded before the
    date filter so a missing interval can be derived from a calving outside the requested range.
    A missing outcome reads LIVE_CALF when the calf is registered and not dead/missing, else UNKNOWN.
    """
    _check_dates(date_from, date_to)
    species_value = _parse_species(species)
    rc = ReproductiveCycle
    cycles = (await db.execute(
        select(rc.id, rc.animal_id, rc.actual_calving_date, rc.calving_outcome, rc.calving_interval_days,
               rc.calf_sex, rc.calf_animal_id)
        .where(rc.actual_calving_date.isnot(None),
               or_(rc.calving_outcome.is_(None), rc.calving_outcome != CalvingOutcome.ABORTION))
    )).all()
    births = (select(Event.id).join(DailyLog, DailyLog.id == Event.daily_log_id)
              .where(Event.event_type == EventType.BIRTH))
    link = EventAnimalLink
    birth_links = (await db.execute(
        select(link.event_id, link.animal_id, DailyLog.log_date)
        .join(Event, Event.id == link.event_id).join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(link.event_id.in_(births), link.role == "mother", link.is_active.is_(True))
        .order_by(link.event_id, link.animal_id)
    )).all()
    birth_links = sorted([tuple(r) for r in birth_links] + await _resolve_unlinked_births(db, births))
    standalone = []
    for event_id, dam_id, event_date, raw in (await db.execute(
        select(ReproductiveEvent.id, ReproductiveEvent.animal_id, ReproductiveEvent.event_date,
               ReproductiveEvent.calving_outcome)
        .where(ReproductiveEvent.event_type == ReproductiveEventType.CALVING)
        .order_by(ReproductiveEvent.id)
    )).all():
        outcome = _standalone_outcome(raw)
        if outcome != CalvingOutcome.ABORTION:
            standalone.append((event_id, dam_id, event_date, outcome))
    offspring_by_event: Dict[int, List[int]] = {}
    for event_id, calf_id in (await db.execute(
        select(link.event_id, link.animal_id)
        .where(link.event_id.in_(births), link.role == "offspring", link.is_active.is_(True))
        .order_by(link.event_id, link.id)
    )).all():
        offspring_by_event.setdefault(event_id, []).append(calf_id)
    tagged_calves = await _resolve_tagged_calves(db)

    rows = _calving_rows_from_sources(cycles, birth_links, offspring_by_event, standalone, tagged_calves)
    _fill_intervals(rows)

    animal_ids = {r["dam_id"] for r in rows} | {r["calf_id"] for r in rows if r["calf_id"]}
    animals = {}
    if animal_ids:
        animals = {a.id: a for a in (await db.execute(
            select(Animal.id, Animal.tag_number, Animal.species, Animal.sex, Animal.status,
                   Animal.location_id, Location.name.label("location_name"))
            .outerjoin(Location, Location.id == Animal.location_id).where(Animal.id.in_(animal_ids))
        )).all()}

    def keep(r) -> bool:
        dam = animals.get(r["dam_id"])
        return bool(dam) and (location_id is None or dam.location_id == location_id) and (
            species_value is None or dam.species == species_value) and (
            not date_from or r["calved_date"] >= date_from) and (not date_to or r["calved_date"] <= date_to)

    rows = sorted(filter(keep, rows), key=lambda r: (r["calved_date"], -r["order"][0], r["order"][1]),
                  reverse=True)

    def outcome(r) -> str:
        if r["outcome"] is not None:
            return r["outcome"].name
        calf = animals.get(r["calf_id"])
        return "LIVE_CALF" if calf and calf.status not in _NOT_ALIVE else "UNKNOWN"

    tags = await _tags_by_animal(db, animal_ids)

    def tags_or_number(animal_id) -> List[TagOut]:
        a = animals.get(animal_id)
        if a is None:
            return []
        return tags.get(animal_id) or [TagOut(id_type="TAG_NUMBER", id_value=a.tag_number)]

    out = []
    for r in rows:
        dam, calf = animals[r["dam_id"]], animals.get(r["calf_id"])
        out.append(CalvingRow(
            dam_tag=dam.tag_number, dam_tags=tags_or_number(dam.id),
            location_name=dam.location_name, species=dam.species.value,
            calved_date=r["calved_date"], calving_outcome=outcome(r), calving_interval_days=r["interval"],
            calf_tag=calf.tag_number if calf else None, calf_tags=tags_or_number(r["calf_id"]),
            calf_sex=_enum_value(r["calf_sex"] or (calf.sex if calf else None)),
            calf_status=_enum_value(calf.status) if calf else None,
        ))
    outcomes = [r.calving_outcome for r in out]
    summary = CalvingSummary(
        total=len(out),
        live=sum(o in ("LIVE_CALF", "ASSISTED_LIVE") for o in outcomes),
        stillbirths=sum(o == "STILLBIRTH" for o in outcomes),
        assisted=sum(o in ("ASSISTED_LIVE", "ASSISTED_DEAD") for o in outcomes),
    )
    return CalvingReport(summary=summary, rows=out)


# ---------- reproductive status ----------
class ReproStatusSummary(BaseModel):
    total: int
    by_status: Dict[str, int]


class ReproStatusRow(BaseModel):
    tag_number: str
    tags: List[TagOut]
    location_name: Optional[str] = None
    species: str
    cycle_status: Optional[str] = None
    last_calving_date: Optional[date] = None
    calving_interval_days: Optional[int] = None
    lifetime_calvings: Optional[int] = None
    months_pregnant: Optional[int] = None
    last_pd_date: Optional[date] = None
    expected_calving_date: Optional[date] = None


class ReproStatusReport(BaseModel):
    summary: ReproStatusSummary
    rows: List[ReproStatusRow]


def _parse_status_list(raw: Optional[str]) -> List[ReproductiveCycleStatus]:
    if not raw or not raw.strip():
        return []
    parsed = []
    for part in raw.split(","):
        part = part.strip().upper()
        if not part:
            continue
        try:
            parsed.append(ReproductiveCycleStatus[part])
        except KeyError:
            allowed = ", ".join(s.name for s in ReproductiveCycleStatus)
            raise HTTPException(status_code=400, detail=f"Invalid status '{part}'. Allowed: {allowed}")
    return parsed


@reports_router.get("/reproductive-status", response_model=ReproStatusReport)
async def reproductive_status_report(
    location_id: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    status: Optional[str] = Query(None, description="Comma-separated cycle statuses, e.g. OPEN,PREGNANT"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    statuses = _parse_status_list(status)
    rc = ReproductiveCycle
    # Latest cycle per animal (created_at DESC, id as tiebreak); portable replacement for LATERAL.
    latest = (
        select(
            rc.animal_id.label("animal_id"), rc.calving_interval_days.label("calving_interval_days"),
            rc.status.label("status"), rc.expected_calving_date.label("expected_calving_date"),
            func.row_number().over(
                partition_by=rc.animal_id, order_by=(rc.created_at.desc(), rc.id.desc())
            ).label("rn"),
        ).subquery()
    )
    query = (
        select(
            Animal.id, Animal.tag_number, Animal.species, Animal.last_calving_date, Animal.last_pd_date,
            Animal.months_pregnant, Animal.lifetime_calvings, Location.name.label("location_name"),
            latest.c.calving_interval_days, latest.c.status.label("cycle_status"),
            latest.c.expected_calving_date,
        )
        .select_from(Animal)
        .outerjoin(latest, and_(latest.c.animal_id == Animal.id, latest.c.rn == 1))
        .outerjoin(Location, Location.id == Animal.location_id)
        .where(Animal.sex == AnimalSex.FEMALE)
        .order_by(Animal.tag_number)
    )
    if location_id is not None:
        query = query.where(Animal.location_id == location_id)
    if species is not None:
        query = query.where(Animal.species == species)
    if statuses:
        query = query.where(latest.c.status.in_(statuses))
    records = (await db.execute(query)).all()

    tags = await _tags_by_animal(db, [r.id for r in records])
    by_status = {s.name: 0 for s in ReproductiveCycleStatus}
    by_status["unknown"] = 0
    for r in records:
        by_status[r.cycle_status.name if r.cycle_status is not None else "unknown"] += 1
    rows = [
        ReproStatusRow(
            tag_number=r.tag_number, tags=tags.get(r.id, []), location_name=r.location_name,
            species=r.species.value, cycle_status=_enum_name(r.cycle_status),
            last_calving_date=r.last_calving_date, calving_interval_days=r.calving_interval_days,
            lifetime_calvings=r.lifetime_calvings, months_pregnant=r.months_pregnant,
            last_pd_date=r.last_pd_date, expected_calving_date=r.expected_calving_date,
        )
        for r in records
    ]
    return ReproStatusReport(summary=ReproStatusSummary(total=len(records), by_status=by_status), rows=rows)


# ---------- abortions ----------
class AbortionSummary(BaseModel):
    total: int
    by_stage: Dict[str, int]


class AbortionRow(BaseModel):
    tag_number: str
    tags: List[TagOut]
    location_name: Optional[str] = None
    species: str
    abortion_date: Optional[datetime] = None
    abortion_stage: Optional[str] = None
    cycle_number: int
    notes: Optional[str] = None


class AbortionReport(BaseModel):
    summary: AbortionSummary
    rows: List[AbortionRow]


@reports_router.get("/abortions", response_model=AbortionReport)
async def abortions_report(
    location_id: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    _check_dates(date_from, date_to)
    rc = ReproductiveCycle
    query = (
        select(
            rc.created_at.label("abortion_date"), rc.abortion_stage, rc.cycle_number, rc.notes,
            Animal.id, Animal.tag_number, Animal.species, Location.name.label("location_name"),
        )
        .select_from(rc)
        .join(Animal, Animal.id == rc.animal_id)
        .outerjoin(Location, Location.id == Animal.location_id)
        .where(rc.status == ReproductiveCycleStatus.ABORTED)
        .order_by(rc.created_at.desc(), rc.id.desc())
    )
    if location_id is not None:
        query = query.where(Animal.location_id == location_id)
    if species is not None:
        query = query.where(Animal.species == species)
    if date_from:
        query = query.where(func.date(rc.created_at) >= date_from)
    if date_to:
        query = query.where(func.date(rc.created_at) <= date_to)
    records = (await db.execute(query)).all()

    tags = await _tags_by_animal(db, [r.id for r in records])
    by_stage: Dict[str, int] = {}
    for r in records:
        key = _enum_value(r.abortion_stage) or "unknown"
        by_stage[key] = by_stage.get(key, 0) + 1
    rows = [
        AbortionRow(
            tag_number=r.tag_number, tags=tags.get(r.id, []), location_name=r.location_name,
            species=r.species.value, abortion_date=r.abortion_date,
            abortion_stage=_enum_value(r.abortion_stage), cycle_number=r.cycle_number, notes=r.notes,
        )
        for r in records
    ]
    return AbortionReport(summary=AbortionSummary(total=len(records), by_stage=by_stage), rows=rows)
