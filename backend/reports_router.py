"""Read-only reproduction reports: /api/reports/{calving,reproductive-status,abortions}.

The calving report reads reproductive_cycles only (services/calving.py); historical calvings reach it
through scripts/backfill_calvings.py.

Kept separate from server.py's api_router. The paths here must never collide with the existing
/api/reports/* routes (daily, range, analytics, detailed, sales, mortality), which are left alone.
Queries use SQLAlchemy Core so they run on PostgreSQL and on the SQLite test database; the
"latest cycle per animal" lookup is a row_number() window (portable) instead of LATERAL.

Enum output: calving_outcome (plus UNKNOWN when no outcome is recorded), cycle_status, id_type and by_status keys are the enum NAMES
(LIVE_CALF, OPEN, EID ...) as in the report spec; species, sex, calf_status and abortion_stage
use the API values (cattle, female, active, early ...) like the rest of the API.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_roles
from database import get_db
from models import (
    Animal, AnimalIdentifier, AnimalSex, CalvingOutcome, DailyLog,
    Event, EventAnimalLink, EventType, Location, ReproductiveCycle, ReproductiveCycleStatus, ReproductiveEvent,
    ReproductiveEventType, SpeciesType,
    User, UserRole,
)
from services.calving import breeding_females, load_calvings, summarize
from services.dam_resolution import _females_by_tag, _pick_dam

reports_router = APIRouter(prefix="/api/reports", tags=["reports"])

_ANY_ROLE = (UserRole.ADMIN, UserRole.DATA_ENTRY, UserRole.VIEWER)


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


class CalvingSummary(BaseModel):
    calvings: int
    cows_calved: int  # distinct dams
    born: int
    live: int
    stillbirths: int
    twins: int  # calvings with two or more offspring
    avg_interval_days: Optional[float] = None


class CalfOut(BaseModel):
    animal_id: Optional[int] = None
    tag: Optional[str] = None
    tags: List[TagOut]
    sex: Optional[str] = None
    outcome: str  # LIVE | STILLBIRTH
    status: Optional[str] = None


class CalvingRow(BaseModel):
    cycle_id: int
    dam_id: int
    dam_tag: str
    dam_tags: List[TagOut]
    farm_id: Optional[int] = None
    farm_name: Optional[str] = None
    species: str
    calved_date: date
    calving_outcome: str
    calving_interval_days: Optional[int] = None
    source: Optional[str] = None
    born: int
    live: int
    stillbirths: int
    calves: List[CalfOut]


class CalvingRateRow(BaseModel):
    farm_id: Optional[int] = None
    farm_name: Optional[str] = None
    species: Optional[str] = None
    calves_born: int
    breeding_females: int
    rate: Optional[float] = None
    prev_calves_born: Optional[int] = None
    prev_breeding_females: Optional[int] = None
    prev_rate: Optional[float] = None


class CalvingRate(BaseModel):
    year: int
    as_of: date
    previous_as_of: Optional[date] = None  # null when the previous year has no calvings
    rows: List[CalvingRateRow]
    total: CalvingRateRow


class CalvingReport(BaseModel):
    date_from: date
    date_to: date
    summary: CalvingSummary
    rows: List[CalvingRow]
    rate: CalvingRate


def _rate(born: int, females: int) -> Optional[float]:
    return round(100.0 * born / females, 1) if females else None


def _same_day_last_year(day: date) -> date:
    return date(day.year - 1, day.month, 28 if (day.month, day.day) == (2, 29) else day.day)


async def _calving_rate(db, calvings, farm, species_value, as_of: date, names) -> CalvingRate:
    """Calves born 1 Jan..as_of ÷ Koo+Mitamba at breeding age on 1 Jan, by farm and species, with the same
    window a year earlier when that year has any calving."""
    year = as_of.year
    prev_as_of = _same_day_last_year(as_of)

    def in_scope(farm_id):
        return farm is None or farm_id == farm

    def born_by_key(start, end):
        out: Dict[tuple, int] = {}
        for r in calvings:
            if start <= r["calved_date"] <= end and in_scope(r["farm_id"]):
                key = (r["farm_id"], r["species"])
                out[key] = out.get(key, 0) + r["born"]
        return out

    async def females_by_key(day):
        out: Dict[tuple, int] = {}
        for _, sp, loc in await breeding_females(db, day, species_value):
            if in_scope(loc):
                out[(loc, sp)] = out.get((loc, sp), 0) + 1
        return out

    born_now = born_by_key(date(year, 1, 1), as_of)
    females_now = await females_by_key(date(year, 1, 1))
    has_prev = any(date(year - 1, 1, 1) <= r["calved_date"] <= date(year - 1, 12, 31) and in_scope(r["farm_id"])
                   for r in calvings)
    born_prev = born_by_key(date(year - 1, 1, 1), prev_as_of) if has_prev else {}
    females_prev = await females_by_key(date(year - 1, 1, 1)) if has_prev else {}
    keys = sorted(set(born_now) | set(females_now) | set(born_prev) | set(females_prev),
                  key=lambda k: (names.get(k[0]) or "", k[1].value))

    def row(farm_id, sp, bn, fn, bp, fp):
        return CalvingRateRow(
            farm_id=farm_id, farm_name=names.get(farm_id), species=sp.value if sp else None,
            calves_born=bn, breeding_females=fn, rate=_rate(bn, fn),
            prev_calves_born=bp if has_prev else None, prev_breeding_females=fp if has_prev else None,
            prev_rate=_rate(bp, fp) if has_prev else None)

    rows = [row(f, sp, born_now.get((f, sp), 0), females_now.get((f, sp), 0),
                born_prev.get((f, sp), 0), females_prev.get((f, sp), 0)) for f, sp in keys]
    total = row(None, species_value, sum(born_now.values()), sum(females_now.values()),
                sum(born_prev.values()), sum(females_prev.values()))
    return CalvingRate(year=year, as_of=as_of, previous_as_of=prev_as_of if has_prev else None,
                       rows=rows, total=total)


@reports_router.get("/calving", response_model=CalvingReport)
async def calving_report(
    farm: Optional[int] = None,
    species: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """One row per calving, from reproductive_cycles with an actual_calving_date only (abortions excluded;
    see services/calving.py for how calves attach to a calving).

    farm = the cycle's birth farm, else the dam's current location; species = the dam's.
    Dates default to 1 Jan of date_to's year (date_to defaults to today). Intervals use calvings outside
    the range. `rate` is the calendar-year calving rate of date_to's year up to date_to.
    """
    date_to = date_to or _today()
    date_from = date_from or date(date_to.year, 1, 1)
    _check_dates(date_from, date_to)
    species_value = _parse_species(species)
    calvings = await load_calvings(db, species_value)
    rows = [r for r in calvings if (farm is None or r["farm_id"] == farm) and date_from <= r["calved_date"] <= date_to]
    rows.sort(key=lambda r: (r["calved_date"], r["cycle_id"]), reverse=True)

    animal_ids = {r["dam_id"] for r in rows} | {c["animal_id"] for r in rows for c in r["calves"] if c["animal_id"]}
    animals = {}
    if animal_ids:
        animals = {a.id: a for a in (await db.execute(
            select(Animal.id, Animal.tag_number, Animal.sex, Animal.status).where(Animal.id.in_(animal_ids))
        )).all()}
    names = {loc.id: loc.name for loc in (await db.execute(select(Location.id, Location.name))).all()}
    tags = await _tags_by_animal(db, animal_ids)

    def tags_or_number(animal_id) -> List[TagOut]:
        a = animals.get(animal_id)
        if a is None:
            return []
        return tags.get(animal_id) or [TagOut(id_type="TAG_NUMBER", id_value=a.tag_number)]

    def outcome(r) -> str:
        if r["outcome"] is not None:
            return r["outcome"].name
        if r["calves"]:
            return "LIVE_CALF" if r["live"] else "STILLBIRTH"
        return "UNKNOWN"

    out = []
    for r in rows:
        dam = animals[r["dam_id"]]
        calves = []
        for c in r["calves"]:
            a = animals.get(c["animal_id"])
            calves.append(CalfOut(
                animal_id=c["animal_id"], tag=a.tag_number if a else None, tags=tags_or_number(c["animal_id"]),
                sex=c["sex"] or (_enum_value(a.sex) if a else None), outcome=c["outcome"],
                status=_enum_value(a.status) if a else None))
        out.append(CalvingRow(
            cycle_id=r["cycle_id"], dam_id=dam.id, dam_tag=dam.tag_number, dam_tags=tags_or_number(dam.id),
            farm_id=r["farm_id"], farm_name=names.get(r["farm_id"]), species=r["species"].value,
            calved_date=r["calved_date"], calving_outcome=outcome(r), calving_interval_days=r["interval"],
            source=r["source"], born=r["born"], live=r["live"], stillbirths=r["stillbirths"], calves=calves))
    rate = await _calving_rate(db, calvings, farm, species_value, min(date_to, date(date_to.year, 12, 31)), names)
    return CalvingReport(date_from=date_from, date_to=date_to, summary=CalvingSummary(**summarize(rows)),
                         rows=out, rate=rate)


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
    status_source: Optional[str] = None  # cycle | animal | None (unknown)
    last_calving_date: Optional[date] = None
    calving_interval_days: Optional[int] = None
    lifetime_calvings: Optional[int] = None
    months_pregnant: Optional[int] = None
    last_pd_date: Optional[date] = None
    expected_calving_date: Optional[date] = None


class ReproStatusReport(BaseModel):
    summary: ReproStatusSummary
    rows: List[ReproStatusRow]


# Report-only statuses: the cycle enum members plus OVERDUE (never stored, so the PG enum is unchanged).
REPORT_STATUSES = [s.name for s in ReproductiveCycleStatus] + ["OVERDUE"]
CALVED_WINDOW_DAYS = 90  # CALVED for this many days after the calving (no PD since), then OPEN
OVERDUE_GRACE_DAYS = 30  # PREGNANT past the expected calving date by more than this -> OVERDUE
REPORT_GESTATION_DAYS = {SpeciesType.CATTLE: 283, SpeciesType.SHEEP: 150, SpeciesType.GOAT: 150}


def _today() -> date:
    """Ranch-local date (UTC+03:00, as the status board uses); tests monkeypatch this."""
    return datetime.now(timezone(timedelta(hours=3))).date()


def _parse_status_list(raw: Optional[str]) -> List[str]:
    if not raw or not raw.strip():
        return []
    parsed = []
    for part in raw.split(","):
        part = part.strip().upper()
        if not part:
            continue
        if part not in REPORT_STATUSES:
            raise HTTPException(status_code=400,
                                detail=f"Invalid status '{part}'. Allowed: {', '.join(REPORT_STATUSES)}")
        parsed.append(part)
    return parsed


def _as_date(value) -> Optional[date]:
    return value.date() if isinstance(value, datetime) else value


def _effective_status(r, today: date):
    """(status name or None, source 'cycle'|'animal'|None, expected calving date) for one female.

    1. Precedence: the latest cycle (by updated_at) against the animal record, dated by
       max(last_pd_date, last_calving_date); the more recent wins, a tie keeps the cycle. A female
       with no cycle uses her animal record. Animal 'pregnant' -> PREGNANT, 'open' -> OPEN/CALVED.
    2. CALVED lasts CALVED_WINDOW_DAYS after the calving with no PD since, then reads OPEN.
    3. PREGNANT turns OVERDUE when the expected calving date (the cycle's, when the cycle is the
       source, else last_pd_date + gestation - months_pregnant * 30) is more than
       OVERDUE_GRACE_DAYS past and she has not calved since the estimated conception.
    """
    animal_value = (r.reproductive_status or "").strip().lower()
    animal_status = {"pregnant": "PREGNANT", "open": "OPEN"}.get(animal_value)
    animal_day = max([d for d in (r.last_pd_date, r.last_calving_date) if d], default=None)
    cycle_day = _as_date(r.cycle_updated_at)
    # A cycle closed as UNKNOWN (lost track) says nothing about her status: use the animal record.
    cycle_status = None if getattr(r, "cycle_closed_result", None) == "UNKNOWN" else r.cycle_status
    if cycle_status is not None and (animal_status is None or animal_day is None or (
            cycle_day is not None and cycle_day >= animal_day)):
        status, source = cycle_status.name, "cycle"
    elif animal_status is not None:
        status, source = animal_status, "animal"
    else:
        return None, None, None

    gestation = REPORT_GESTATION_DAYS.get(r.species)
    expected = None
    if source == "cycle" and r.expected_calving_date:
        expected = r.expected_calving_date
    elif r.last_pd_date and r.months_pregnant is not None and gestation:
        expected = r.last_pd_date + timedelta(days=gestation - r.months_pregnant * 30)

    if status in ("OPEN", "CALVED"):
        calved = (r.cycle_calving_date if source == "cycle" else None) or r.last_calving_date
        recent = calved is not None and (today - calved).days <= CALVED_WINDOW_DAYS and (
            r.last_pd_date is None or r.last_pd_date <= calved)
        if status == "CALVED" and calved is not None and not recent:
            status = "OPEN"
        elif status == "OPEN" and source == "animal" and recent:
            status = "CALVED"
    elif status == "PREGNANT" and expected is not None and (today - expected).days > OVERDUE_GRACE_DAYS:
        conceived = expected - timedelta(days=gestation) if gestation else None
        if r.last_calving_date is None or (conceived is not None and r.last_calving_date < conceived):
            status = "OVERDUE"
    return status, source, expected if status in ("PREGNANT", "OVERDUE") or source == "cycle" else None


@reports_router.get("/reproductive-status", response_model=ReproStatusReport)
async def reproductive_status_report(
    location_id: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    status: Optional[str] = Query(None, description="Comma-separated statuses, e.g. OPEN,PREGNANT,OVERDUE"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Every female with an effective status (see _effective_status); the status filter and
    summary.by_status use that status."""
    statuses = _parse_status_list(status)
    rc = ReproductiveCycle
    # Latest cycle per animal (updated_at DESC, falling back to created_at; id as tiebreak);
    # portable replacement for LATERAL.
    latest = (
        select(
            rc.animal_id.label("animal_id"), rc.calving_interval_days.label("calving_interval_days"),
            rc.status.label("status"), rc.expected_calving_date.label("expected_calving_date"),
            rc.actual_calving_date.label("actual_calving_date"), rc.closed_result.label("closed_result"),
            func.coalesce(rc.updated_at, rc.created_at).label("changed_at"),
            func.row_number().over(
                partition_by=rc.animal_id,
                order_by=(func.coalesce(rc.updated_at, rc.created_at).desc(), rc.id.desc()),
            ).label("rn"),
        ).subquery()
    )
    query = (
        select(
            Animal.id, Animal.tag_number, Animal.species, Animal.last_calving_date, Animal.last_pd_date,
            Animal.months_pregnant, Animal.lifetime_calvings, Animal.reproductive_status,
            Location.name.label("location_name"),
            latest.c.calving_interval_days, latest.c.status.label("cycle_status"),
            latest.c.expected_calving_date, latest.c.actual_calving_date.label("cycle_calving_date"),
            latest.c.changed_at.label("cycle_updated_at"), latest.c.closed_result.label("cycle_closed_result"),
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
    today = _today()
    records = []
    for r in (await db.execute(query)).all():
        effective, source, expected = _effective_status(r, today)
        if not statuses or effective in statuses:
            records.append((r, effective, source, expected))

    from services.dam_productivity import dam_productivity, productivity_inputs
    inputs = await productivity_inputs(db, [r.id for r, _, _, _ in records], today)
    productivity = {r.id: await dam_productivity(db, r.id, today=today, _inputs=inputs) for r, _, _, _ in records}
    tags = await _tags_by_animal(db, [r.id for r, _, _, _ in records])
    by_status = {name: 0 for name in REPORT_STATUSES}
    by_status["unknown"] = 0
    for _, effective, _, _ in records:
        by_status[effective or "unknown"] += 1
    rows = [
        ReproStatusRow(
            tag_number=r.tag_number, tags=tags.get(r.id, []), location_name=r.location_name,
            species=r.species.value, cycle_status=effective, status_source=source,
            last_calving_date=productivity[r.id].last_calving_date,
            calving_interval_days=(productivity[r.id].calving_records[-1]["interval"] if productivity[r.id].calving_records else None),
            lifetime_calvings=productivity[r.id].calvings, months_pregnant=r.months_pregnant,
            last_pd_date=r.last_pd_date, expected_calving_date=expected,
        )
        for r, effective, source, expected in records
    ]
    return ReproStatusReport(summary=ReproStatusSummary(total=len(records), by_status=by_status), rows=rows)


# ---------- abortions ----------
class AbortionSummary(BaseModel):
    total: int
    by_stage: Dict[str, int]


class AbortionRow(BaseModel):
    tag_number: Optional[str] = None  # None for a count-only daily-log entry with no animal tag
    tags: List[TagOut]
    location_name: Optional[str] = None
    species: str
    abortion_date: date
    abortion_stage: Optional[str] = None
    cycle_number: Optional[int] = None  # only for rows from reproductive_cycles
    notes: Optional[str] = None
    count: int = 1  # animals on this row; >1 only for untagged daily-log entries
    source: str  # cycle | daily_log | reproduction_event


class AbortionReport(BaseModel):
    summary: AbortionSummary
    rows: List[AbortionRow]


async def _abortion_rows_from_sources(db: AsyncSession) -> List[dict]:
    """Merge the three places an abortion is recorded into plain dicts, in this order:

    1. reproductive_cycles with status ABORTED or calving_outcome ABORTION (date = actual_calving_date,
       else the record's created_at day);
    2. daily-log ABORTION events (date = log date). The dam is the active 'mother' link, or the
       'subject' link when the event has no mother_tag (as the daily-log sync links them); without a
       link the tag text is resolved like _pick_dam. Animals the event counts beyond its resolved dams
       become one untagged row (species/location from the event and its log);
    3. Reproduction-page reproductive_events ABORTION rows (and CALVING rows with outcome abortion).
    A dam/date an earlier source already has is skipped (its stage/notes fill blanks on that row).
    """
    rows, by_key = [], {}

    def add(row) -> None:
        key = (row["dam_id"], row["date"])
        if row["dam_id"] is not None and key in by_key:
            kept = by_key[key]
            kept["stage"] = kept["stage"] or row["stage"]
            kept["notes"] = kept["notes"] or row["notes"]
            return
        if row["dam_id"] is not None:
            by_key[key] = row
        rows.append(row)

    rc = ReproductiveCycle
    for c in (await db.execute(
        select(rc.id, rc.animal_id, rc.actual_calving_date, rc.created_at, rc.abortion_stage,
               rc.cycle_number, rc.notes)
        .where(or_(rc.status == ReproductiveCycleStatus.ABORTED, rc.calving_outcome == CalvingOutcome.ABORTION))
        .order_by(rc.id)
    )).all():
        day = c.actual_calving_date or (c.created_at.date() if c.created_at else None)
        if day is None:
            continue
        add(dict(dam_id=c.animal_id, date=day, stage=c.abortion_stage, notes=c.notes, cycle_number=c.cycle_number,
                 count=1, source="cycle", order=(0, c.id)))

    abortions = select(Event.id).where(Event.event_type == EventType.ABORTION)
    events = (await db.execute(
        select(Event.id, Event.count, Event.species, Event.abortion_stage, Event.notes, Event.mother_tag,
               Event.animal_tags, DailyLog.log_date, DailyLog.location_id)
        .join(DailyLog, DailyLog.id == Event.daily_log_id)
        .where(Event.event_type == EventType.ABORTION).order_by(Event.id)
    )).all()
    link = EventAnimalLink
    linked: Dict[tuple, List[int]] = {}
    for event_id, animal_id, role in (await db.execute(
        select(link.event_id, link.animal_id, link.role)
        .where(link.event_id.in_(abortions), link.role.in_(("mother", "subject")), link.is_active.is_(True))
        .order_by(link.event_id, link.id)
    )).all():
        linked.setdefault((event_id, role), []).append(animal_id)

    def tag_text(e) -> str:
        return e.mother_tag if e.mother_tag and e.mother_tag.strip() else (e.animal_tags or "")

    tags_by_event = {e.id: [t.strip() for t in tag_text(e).split(",") if t.strip()] for e in events}
    by_tag = await _females_by_tag(db, [t for tags in tags_by_event.values() for t in tags])
    for e in events:
        role = "mother" if e.mother_tag and e.mother_tag.strip() else "subject"
        dams = linked.get((e.id, role)) or [
            _pick_dam(by_tag, t, e.species, e.location_id) for t in tags_by_event[e.id]]
        dams = [d for d in dict.fromkeys(dams) if d]
        for dam_id in dams:
            add(dict(dam_id=dam_id, date=e.log_date, stage=e.abortion_stage, notes=e.notes, cycle_number=None,
                     count=1, source="daily_log", order=(1, e.id)))
        rest = max(e.count or 0, 1) - len(dams)
        if rest > 0:  # untagged (or unresolved) animals: keep any tag text as typed
            unresolved = ", ".join(tags_by_event[e.id]) if not dams else ""
            add(dict(dam_id=None, date=e.log_date, stage=e.abortion_stage, notes=e.notes, cycle_number=None,
                     count=rest, source="daily_log", order=(1, e.id), species=e.species,
                     location_id=e.location_id, tag=unresolved or None))

    re_ = ReproductiveEvent
    for r in (await db.execute(
        select(re_.id, re_.animal_id, re_.event_date, re_.event_type, re_.calving_outcome, re_.abortion_stage,
               re_.notes)
        .where(re_.event_type.in_((ReproductiveEventType.ABORTION, ReproductiveEventType.CALVING)))
        .order_by(re_.id)
    )).all():
        if r.event_type == ReproductiveEventType.CALVING and _standalone_outcome(r.calving_outcome) != \
                CalvingOutcome.ABORTION:
            continue
        add(dict(dam_id=r.animal_id, date=r.event_date, stage=r.abortion_stage, notes=r.notes, cycle_number=None,
                 count=1, source="reproduction_event", order=(2, r.id)))
    return rows


@reports_router.get("/abortions", response_model=AbortionReport)
async def abortions_report(
    location_id: Optional[int] = None,
    species: Optional[SpeciesType] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """Abortions from cycles, daily-log ABORTION events and Reproduction-page events (see
    _abortion_rows_from_sources), newest first. Location/species filter on the dam's current record,
    or on the event and its daily log for an untagged row. summary.total counts animals."""
    _check_dates(date_from, date_to)
    rows = await _abortion_rows_from_sources(db)
    dam_ids = {r["dam_id"] for r in rows if r["dam_id"] is not None}
    animals = {}
    if dam_ids:
        animals = {a.id: a for a in (await db.execute(
            select(Animal.id, Animal.tag_number, Animal.species, Animal.location_id,
                   Location.name.label("location_name"))
            .outerjoin(Location, Location.id == Animal.location_id).where(Animal.id.in_(dam_ids))
        )).all()}
    loc_ids = {r["location_id"] for r in rows if r["dam_id"] is None and r["location_id"] is not None}
    loc_names = {}
    if loc_ids:
        loc_names = dict((await db.execute(select(Location.id, Location.name).where(Location.id.in_(loc_ids)))).all())

    for r in rows:
        dam = animals.get(r["dam_id"])
        if dam is not None:
            r.update(tag=dam.tag_number, species=dam.species, location_id=dam.location_id,
                     location_name=dam.location_name)
        elif r["dam_id"] is None:
            r["location_name"] = loc_names.get(r["location_id"])

    def keep(r) -> bool:
        return (r["dam_id"] is None or r["dam_id"] in animals) and (
            location_id is None or r["location_id"] == location_id) and (
            species is None or r["species"] == species) and (
            not date_from or r["date"] >= date_from) and (not date_to or r["date"] <= date_to)

    rows = sorted(filter(keep, rows), key=lambda r: (r["date"], -r["order"][0], r["order"][1]), reverse=True)
    tags = await _tags_by_animal(db, [r["dam_id"] for r in rows])
    by_stage: Dict[str, int] = {}
    for r in rows:
        key = _enum_value(r["stage"]) or "unknown"
        by_stage[key] = by_stage.get(key, 0) + r["count"]
    out = [
        AbortionRow(
            tag_number=r["tag"], tags=tags.get(r["dam_id"], []), location_name=r["location_name"],
            species=r["species"].value, abortion_date=r["date"], abortion_stage=_enum_value(r["stage"]),
            cycle_number=r["cycle_number"], notes=r["notes"], count=r["count"], source=r["source"],
        )
        for r in rows
    ]
    return AbortionReport(summary=AbortionSummary(total=sum(r.count for r in out), by_stage=by_stage), rows=out)
