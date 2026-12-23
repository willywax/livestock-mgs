"""One clear result per reproductive cycle; the shared open-cycle lookup; abortion closes; bulk and
CSV closes; the cycle change log. Callers own the transaction (nothing here commits).

Result of a cycle (cycle_result):
  ABORTED      status ABORTED or calving_outcome ABORTION (date = actual_calving_date)
  CALVED       actual_calving_date set or status CALVED
  OPEN/UNKNOWN closed_result set by an explicit close (bulk screen / CSV)
  OPEN         pd_result OPEN (not pregnant / PD error)
  IN_PROGRESS  everything else
"""
import csv
import io
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, List, Optional

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from models import (AbortionStage, Animal, AnimalSex, CalvingOutcome, Location, PDResult, ReproductiveCycle,
                    ReproductiveCycleChange, ReproductiveCycleStatus, SpeciesType, User, UserRole)
from services.tag_search import tag_match

CALVED, ABORTED, OPEN, UNKNOWN, IN_PROGRESS = "CALVED", "ABORTED", "OPEN", "UNKNOWN", "IN_PROGRESS"
SET_RESULTS = (CALVED, ABORTED, OPEN, UNKNOWN)
GESTATION_DAYS = {SpeciesType.CATTLE: 283, SpeciesType.SHEEP: 150, SpeciesType.GOAT: 150}
STALE_PD_MONTHS = 10
# Days to retag a dam whose tag fell off and add her tag to the untagged abortion (To tag page).
ABORTION_RETAG_DAYS = int(os.environ.get("ABORTION_RETAG_DAYS", "30"))
SYSTEM_USER_PHONE = "system"
CALVED_OUTCOMES = (CalvingOutcome.LIVE_CALF, CalvingOutcome.STILLBIRTH,
                   CalvingOutcome.ASSISTED_LIVE, CalvingOutcome.ASSISTED_DEAD)
_TRACKED = ("status", "closed_result", "actual_calving_date", "calving_outcome", "abortion_stage",
            "calf_animal_id", "calf_sex", "birth_farm_id", "offspring", "notes")
_ENUMS = {"status": ReproductiveCycleStatus, "calving_outcome": CalvingOutcome,
          "abortion_stage": AbortionStage, "calf_sex": AnimalSex}


def invalid(message):
    raise HTTPException(422, message)


def today_eat() -> date:
    return datetime.now(timezone(timedelta(hours=3))).date()


def cycle_result(c) -> str:
    if c.status == ReproductiveCycleStatus.ABORTED or c.calving_outcome == CalvingOutcome.ABORTION:
        return ABORTED
    if c.actual_calving_date or c.status == ReproductiveCycleStatus.CALVED:
        return CALVED
    if c.closed_result in (OPEN, UNKNOWN):
        return c.closed_result
    if c.pd_result == PDResult.OPEN:
        return OPEN
    return IN_PROGRESS


def expected_date(c, species) -> Optional[date]:
    """The cycle's expected date, else PD date + gestation - months pregnant at PD."""
    if c.expected_calving_date:
        return c.expected_calving_date
    if c.pd_result == PDResult.PREGNANT and c.pd_check_date and c.pd_months_pregnant is not None:
        return c.pd_check_date + timedelta(days=GESTATION_DAYS.get(species, 283) - c.pd_months_pregnant * 30)
    return None


def is_overdue(c, species, today: date) -> bool:
    expected = expected_date(c, species)
    return cycle_result(c) == IN_PROGRESS and expected is not None and expected < today


def months_pregnant_now(c, today: date) -> Optional[float]:
    if c.pd_result != PDResult.PREGNANT or not c.pd_check_date:
        return None
    return round((c.pd_months_pregnant or 0) + (today - c.pd_check_date).days / 30.44, 1)


def _months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date(year, month, min(day.day, (nxt - timedelta(days=1)).day))


def is_close_candidate(c, species, today: date) -> bool:
    """In progress and past its expected date, or PD pregnant more than STALE_PD_MONTHS ago."""
    if cycle_result(c) != IN_PROGRESS:
        return False
    stale_pd = (c.pd_result == PDResult.PREGNANT and c.pd_check_date is not None
                and c.pd_check_date < _months_before(today, STALE_PD_MONTHS))
    return is_overdue(c, species, today) or stale_pd


# ---------- open cycle (shared by births and abortions) ----------

async def find_open_cycle(db, dam_id: int, on_date: Optional[date] = None):
    """The dam's newest cycle with no result yet that a birth or abortion should close.

    Excludes calved, aborted and explicitly closed (OPEN/UNKNOWN) cycles. A PD-open cycle is
    still reused: a later birth or abortion proves the PD wrong. With on_date, a cycle served
    after that date is skipped.
    """
    rc = ReproductiveCycle
    query = select(rc).where(
        rc.animal_id == dam_id, rc.actual_calving_date.is_(None), rc.closed_result.is_(None),
        rc.status != ReproductiveCycleStatus.ABORTED,
        or_(rc.calving_outcome.is_(None), rc.calving_outcome != CalvingOutcome.ABORTION))
    if on_date is not None:
        query = query.where(or_(rc.service_date.is_(None), rc.service_date <= on_date))
    return await db.scalar(query.order_by(rc.cycle_number.desc()).limit(1))


async def _new_cycle(db, dam_id: int, user_id):
    number = await db.scalar(select(func.max(ReproductiveCycle.cycle_number)).where(
        ReproductiveCycle.animal_id == dam_id))
    cycle = ReproductiveCycle(animal_id=dam_id, cycle_number=(number or 0) + 1, created_by=user_id)
    db.add(cycle)
    await db.flush()
    return cycle


# ---------- change log ----------

def snapshot(cycle) -> dict:
    out = {}
    for field in _TRACKED:
        value = getattr(cycle, field)
        if hasattr(value, "name") and field in _ENUMS:
            value = value.name
        elif isinstance(value, date):
            value = value.isoformat()
        out[field] = value
    return out


def _restore(cycle, values: dict) -> None:
    for field in _TRACKED:
        value = values.get(field)
        if value is not None and field in _ENUMS:
            value = _ENUMS[field][value]
        elif value is not None and field == "actual_calving_date":
            value = date.fromisoformat(value)
        setattr(cycle, field, value)


def log_change(db, cycle_id, animal_id, before, after, *, user_id, source, source_ref=None, note=None):
    if user_id is None:
        raise ValueError("A cycle change needs a user (use system_user_id for jobs).")
    db.add(ReproductiveCycleChange(cycle_id=cycle_id, animal_id=animal_id, changed_by=user_id,
                                   source=source, source_ref=source_ref, before=before, after=after,
                                   note=note))


async def system_user_id(db) -> int:
    """The named user for automated jobs: inactive, random password, so it can never log in."""
    from auth import get_password_hash
    user = await db.scalar(select(User).where(User.phone == SYSTEM_USER_PHONE))
    if user is None:
        user = User(phone=SYSTEM_USER_PHONE, name="System (automated jobs)", role=UserRole.VIEWER,
                    is_active=False, password_hash=get_password_hash(secrets.token_urlsafe(32)))
        db.add(user)
        await db.flush()
    return user.id


# ---------- abortions ----------

def _set_aborted(cycle, day: date, stage) -> None:
    cycle.status = ReproductiveCycleStatus.ABORTED
    cycle.calving_outcome = CalvingOutcome.ABORTION
    cycle.actual_calving_date = day
    cycle.abortion_stage = AbortionStage(stage) if stage else None
    cycle.closed_result = None


async def close_aborted(db, dam, day: date, stage, *, user_id, source, source_ref=None, note=None):
    """Close the dam's open cycle as ABORTED on day (a new cycle when none is open).

    Idempotent: an existing abortion for the same dam and day is returned unchanged.
    Does not touch the animal's reproductive status: callers do (daily-log replay, or
    services.reproduction._sync_cycle_calving_status).
    """
    rc = ReproductiveCycle
    existing = await db.scalar(select(rc).where(
        rc.animal_id == dam.id, rc.actual_calving_date == day,
        or_(rc.status == ReproductiveCycleStatus.ABORTED, rc.calving_outcome == CalvingOutcome.ABORTION)))
    if existing is not None:
        from services.dam_productivity import refresh_dam_summary
        await refresh_dam_summary(db, dam.id)
        return existing
    cycle = await find_open_cycle(db, dam.id, day)
    before = snapshot(cycle) if cycle is not None else None
    if cycle is None:
        cycle = await _new_cycle(db, dam.id, user_id)
    _set_aborted(cycle, day, stage)
    await db.flush()
    log_change(db, cycle.id, dam.id, before, snapshot(cycle), user_id=user_id, source=source,
               source_ref=source_ref, note=note)
    from services.dam_productivity import refresh_dam_summary
    await refresh_dam_summary(db, dam.id)
    return cycle


async def revert_source(db, source_ref: str, *, user_id) -> List[int]:
    """Undo the cycle changes made by one source (e.g. a deleted daily-log abortion).

    A cycle edited since that change is left alone. Returns the affected animal ids.
    """
    rows = (await db.execute(select(ReproductiveCycleChange).where(
        ReproductiveCycleChange.source_ref == source_ref).order_by(ReproductiveCycleChange.id))).scalars().all()
    latest = {}
    for row in rows:
        latest[row.cycle_id] = row
    affected = []
    for cycle_id, row in latest.items():
        if row.source == "revert" or row.after is None:
            continue
        cycle = await db.get(ReproductiveCycle, cycle_id)
        if cycle is None or snapshot(cycle) != row.after:
            continue
        if row.before is None:
            await db.delete(cycle)
            after = None
        else:
            _restore(cycle, row.before)
            after = snapshot(cycle)
        log_change(db, cycle_id, row.animal_id, row.after, after, user_id=user_id, source="revert",
                   source_ref=source_ref, note="Source record changed or deleted")
        affected.append(row.animal_id)
    await db.flush()
    from services.dam_productivity import refresh_dam_summary
    for dam_id in sorted(set(affected)):
        await refresh_dam_summary(db, dam_id)
    return affected


def abortion_tags(mother_tag, animal_tags):
    """(tags, role): the mother tags, else the animal tags; ([], None) for an untagged abortion."""
    from services.animal_sync import _split_tags
    mothers = _split_tags(mother_tag)
    if mothers:
        return mothers, "mother"
    subjects = _split_tags(animal_tags)
    return (subjects, "subject") if subjects else ([], None)


async def resolve_abortion_dams(db, *, event_id, species, mother_tag, animal_tags, location_id) -> List:
    """Strict: every tag named on a daily-log abortion must be one registered female, else 422.

    An abortion with no tag at all returns [] (dam pending: retag her within ABORTION_RETAG_DAYS
    and add her tag to the event).
    """
    from services.animal_sync import _linked_animal
    tags, role = abortion_tags(mother_tag, animal_tags)
    dams = []
    for tag in tags:
        try:
            # Same lookup as the daily-log link sync (event link, exact tag preferring this farm).
            animal = await _linked_animal(db, event_id, tag, species, location_id, role)
            if animal is None:  # retagged dam: match her identifiers too
                found = await tag_match(db, tag, [Animal.species == species, Animal.sex == AnimalSex.FEMALE])
                if len(found) > 1:
                    raise ValueError(tag)
                animal = await db.get(Animal, next(iter(found))) if found else None
        except ValueError:
            invalid(f"Tag {tag} matches several animals. Use her unique tag.")
        if animal is None:
            invalid(f"Tag {tag}: no registered animal. If her tag fell off, leave the tag blank, "
                    f"retag her within {ABORTION_RETAG_DAYS} days and add the new tag to this abortion.")
        if animal.sex != AnimalSex.FEMALE:
            invalid(f"Tag {tag} is not a female; an abortion needs the dam's tag.")
        if animal.id not in {d.id for d in dams}:
            dams.append(animal)
    return dams


async def close_daily_abortion(db, event, day, dams, *, user_id) -> None:
    """Close each dam's open cycle for a daily-log abortion, in the caller's transaction."""
    for dam in dams:
        await close_aborted(db, dam, day, event.abortion_stage, user_id=user_id,
                            source="daily_log", source_ref=f"event:{event.id}")


# ---------- bulk close ----------

async def _dam_status_after_close(db, dam, cycle, result: str) -> None:
    """OPEN/UNKNOWN: a pregnant dam whose latest cycle this is is no longer pregnant."""
    latest = await db.scalar(select(func.max(ReproductiveCycle.cycle_number)).where(
        ReproductiveCycle.animal_id == dam.id))
    if latest == cycle.cycle_number and (dam.reproductive_status or "").lower() == "pregnant":
        dam.reproductive_status = "open" if result == OPEN else "unknown"
        dam.months_pregnant = None


async def _find_calf(db, calf_tag: str, species):
    matches = await tag_match(db, calf_tag, [Animal.species == species])
    if len(matches) > 1:
        invalid(f"Calf tag {calf_tag} matches several animals. Use a unique tag.")
    return await db.get(Animal, next(iter(matches))) if matches else None


async def _calve(db, cycle, dam, day, outcome, calf_tag, calf_temp, calf_sex, user_id):
    from services.births import save_birth
    from services.reproduction import _sync_cycle_calving_status
    from services.transitions import _maybe_first_calving_transition

    outcome = CalvingOutcome[outcome] if isinstance(outcome, str) else (outcome or CalvingOutcome.LIVE_CALF)
    if outcome not in CALVED_OUTCOMES:
        invalid("Choose a calving outcome: live, stillbirth or assisted.")
    if cycle.service_date and day < cycle.service_date:
        invalid("Calving date cannot be before the service date.")
    calf = await _find_calf(db, calf_tag, dam.species) if calf_tag and not calf_temp else None
    if (calf_tag or calf_temp) and calf is None:
        # A new calf: register it through the birth helper (same rules as any birth).
        if calf_sex not in ("male", "female"):
            invalid("Choose the calf's sex to register a new calf.")
        if outcome not in (CalvingOutcome.LIVE_CALF, CalvingOutcome.ASSISTED_LIVE):
            invalid("A registered calf needs a live outcome.")
        await save_birth(db, dam_tag=dam.tag_number, species=dam.species, location_id=dam.location_id,
                         birth_date=day, offspring=[dict(outcome="LIVE", sex=calf_sex, temp=bool(calf_temp),
                                                         tag="" if calf_temp else calf_tag)],
                         user_id=user_id, cycle=cycle)
        cycle.calving_outcome = outcome
        return
    if calf is not None:
        if calf.id == dam.id:
            invalid("The calf cannot be the dam.")
        if calf.birth_cycle_id and calf.birth_cycle_id != cycle.id:
            invalid(f"Calf {calf.tag_number} already belongs to another calving.")
        if calf.dam_id and calf.dam_id != dam.id:
            invalid(f"Calf {calf.tag_number} has another dam.")
        calf.dam_id, calf.birth_cycle_id = dam.id, cycle.id
        calf.birth_date = calf.birth_date or day
        calf.mother_tag = calf.mother_tag or dam.tag_number
        cycle.calf_animal_id, cycle.calf_sex = calf.id, calf.sex
        cycle.offspring = [dict(outcome="LIVE", sex=calf.sex.value if calf.sex else None, temp=False,
                                tag=calf.tag_number, animal_id=calf.id)]
    cycle.status = ReproductiveCycleStatus.CALVED
    cycle.calving_outcome = outcome
    cycle.actual_calving_date = day
    cycle.birth_farm_id = cycle.birth_farm_id or dam.location_id
    cycle.closed_result = None
    await db.flush()
    await _sync_cycle_calving_status(db, cycle)
    await _maybe_first_calving_transition(db, dam.id, user_id)


async def apply_result(db, cycle, *, result, day=None, outcome=None, stage=None, calf_tag=None,
                       calf_temp=False, calf_sex=None, note=None, user_id, source, source_ref=None):
    """Set one in-progress cycle's result and log it. Raises HTTPException(422) when invalid."""
    from services.reproduction import _sync_cycle_calving_status

    if result not in SET_RESULTS:
        invalid("Result must be CALVED, ABORTED, OPEN or UNKNOWN.")
    if cycle_result(cycle) != IN_PROGRESS:
        invalid(f"Cycle {cycle.id} already has a result ({cycle_result(cycle)}).")
    if result in (CALVED, ABORTED) and day is None:
        invalid("A date is required for CALVED and ABORTED.")
    if day is not None and day > today_eat():
        invalid("The date cannot be in the future.")
    if result not in (CALVED,) and (calf_tag or calf_temp):
        invalid("A calf can only be linked to a CALVED result.")
    dam = await db.get(Animal, cycle.animal_id)
    before = snapshot(cycle)
    if result == CALVED:
        await _calve(db, cycle, dam, day, outcome, (calf_tag or "").strip(), calf_temp, calf_sex, user_id)
    elif result == ABORTED:
        if cycle.service_date and day < cycle.service_date:
            invalid("Abortion date cannot be before the service date.")
        _set_aborted(cycle, day, stage)
        await db.flush()
        await _sync_cycle_calving_status(db, cycle)
    else:
        cycle.status = ReproductiveCycleStatus.OPEN
        cycle.closed_result = result
        await _dam_status_after_close(db, dam, cycle, result)
    if note:
        cycle.notes = f"{cycle.notes}\n{note}" if cycle.notes else note
    await db.flush()
    log_change(db, cycle.id, dam.id, before, snapshot(cycle), user_id=user_id, source=source,
               source_ref=source_ref, note=note)
    await db.flush()
    from services.dam_productivity import refresh_dam_summary
    await refresh_dam_summary(db, dam.id)
    return cycle


async def close_candidates(db, *, farm_id=None, species=None, today=None) -> List[dict]:
    """In-progress cycles past their expected date or PD pregnant > STALE_PD_MONTHS ago."""
    today = today or today_eat()
    rc = ReproductiveCycle
    query = (select(rc, Animal).join(Animal, Animal.id == rc.animal_id)
             .where(rc.actual_calving_date.is_(None), rc.closed_result.is_(None),
                    rc.status.notin_([ReproductiveCycleStatus.CALVED, ReproductiveCycleStatus.ABORTED])))
    if farm_id is not None:
        query = query.where(Animal.location_id == farm_id)
    if species is not None:
        query = query.where(Animal.species == species)
    pairs = [(c, a) for c, a in (await db.execute(query)).all() if is_close_candidate(c, a.species, today)]
    if not pairs:
        return []
    farms = dict((await db.execute(select(Location.id, Location.name))).all())
    # Possible calves: registered with this dam and born after the estimated conception.
    kids = (await db.execute(select(Animal.id, Animal.tag_number, Animal.dam_id, Animal.birth_date, Animal.birth_cycle_id)
                             .where(Animal.dam_id.isnot(None), Animal.birth_date.isnot(None)))).all()
    by_dam = {}
    for kid in kids:
        by_dam.setdefault(kid.dam_id, []).append(kid)
    rows = []
    for c, a in pairs:
        expected = expected_date(c, a.species)
        gestation = GESTATION_DAYS.get(a.species, 283)
        conceived = c.service_date or (expected - timedelta(days=gestation) if expected else None)
        possible = [k for k in by_dam.get(a.id, []) if conceived and k.birth_date >= conceived
                    and k.birth_cycle_id in (None, c.id)]
        rows.append(dict(
            cycle_id=c.id, cycle_number=c.cycle_number, dam_id=a.id, dam_tag=a.tag_number,
            dam_status=a.status.value if a.status else None, species=a.species.value,
            farm_id=a.location_id, farm_name=farms.get(a.location_id), cycle_status=c.status.name,
            service_date=c.service_date, pd_check_date=c.pd_check_date, pd_result=c.pd_result.name if c.pd_result else None,
            months_pregnant=months_pregnant_now(c, today), expected_date=expected,
            days_overdue=(today - expected).days if expected and expected < today else None,
            calf_linked=bool(c.calf_animal_id or c.offspring),
            possible_calves=[dict(id=k.id, tag=k.tag_number, birth_date=k.birth_date) for k in possible],
        ))
    rows.sort(key=lambda r: (r["expected_date"] or date.max, r["dam_tag"]))
    return rows


# ---------- CSV ----------

CSV_COLUMNS = ("dam_tag", "result", "date", "calf_tag", "note", "outcome", "abortion_stage", "calf_sex", "calf_temp")
_OUTCOME_NAMES = {o.name for o in CALVED_OUTCOMES}
_STAGES = {s.value for s in AbortionStage}
_YES, _NO = {"yes", "y", "true", "1"}, {"", "no", "n", "false", "0"}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")


def _parse_day(text: str) -> Optional[date]:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean_tag(text: str) -> str:
    # Excel exports tags as ="0012" to keep leading zeros.
    match = re.fullmatch(r'="(.*)"', text.strip())
    return (match.group(1) if match else text).strip()


async def preview_csv(db, raw: bytes, *, farm_id=None, species=None) -> dict:
    """Match each CSV row to a dam and her in-progress cycle and check every value; nothing is saved.

    Required columns dam_tag, result; optional date, calf_tag, note, outcome (default LIVE_CALF),
    abortion_stage, calf_sex, calf_temp (yes = register a temp-tag calf when calf_tag is blank).
    A calf_tag that is not registered is accepted only with calf_sex (the calf is then registered).
    """
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        invalid("The file must be UTF-8 CSV.")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in ("dam_tag", "result") if c not in headers]
    if missing:
        invalid("Missing column(s): " + ", ".join(missing) + ". Expected: " + ", ".join(CSV_COLUMNS) + ".")
    reader.fieldnames = headers
    today = today_eat()
    rows, seen_cycles = [], {}
    for number, raw_row in enumerate(reader, start=2):
        if len(rows) >= 2000:
            invalid("At most 2000 rows per file.")
        get = lambda key: (raw_row.get(key) or "").strip()  # noqa: E731
        values = {key: get(key) for key in CSV_COLUMNS}
        if not any(values.values()):
            continue
        dam_tag, calf_tag = _clean_tag(values["dam_tag"]), _clean_tag(values["calf_tag"])
        result = values["result"].upper().replace(" ", "_")
        problems = []
        row = dict(row=number, dam_tag=dam_tag, result=result, date=values["date"], calf_tag=calf_tag,
                   note=values["note"], outcome=None, abortion_stage=None, calf_sex=None, calf_temp=False,
                   dam_id=None, cycle_id=None, calf_id=None, new_calf=False, problems=problems)
        if result not in SET_RESULTS:
            problems.append("Result must be CALVED, ABORTED, OPEN or UNKNOWN.")
        day = _parse_day(values["date"]) if values["date"] else None
        if values["date"] and day is None:
            problems.append("Date not understood; use YYYY-MM-DD.")
        elif day is None and result in (CALVED, ABORTED):
            problems.append("A date is required for CALVED and ABORTED.")
        elif day is not None and day > today:
            problems.append("Date is in the future.")
        row["date"] = day.isoformat() if day else values["date"]

        outcome = values["outcome"].upper().replace(" ", "_")
        if outcome and outcome not in _OUTCOME_NAMES:
            problems.append("Outcome must be LIVE_CALF, STILLBIRTH, ASSISTED_LIVE or ASSISTED_DEAD.")
        elif outcome and result != CALVED:
            problems.append("An outcome is only used with CALVED.")
        row["outcome"] = (outcome or "LIVE_CALF") if result == CALVED else (outcome or None)
        stage = values["abortion_stage"].lower()
        if stage and stage not in _STAGES:
            problems.append("abortion_stage must be early, mid or late.")
        elif stage and result != ABORTED:
            problems.append("An abortion stage is only used with ABORTED.")
        row["abortion_stage"] = stage or None
        sex = values["calf_sex"].lower()
        if sex and sex not in ("male", "female"):
            problems.append("calf_sex must be male or female.")
        row["calf_sex"] = sex or None
        temp = values["calf_temp"].lower()
        if temp not in _YES | _NO:
            problems.append("calf_temp must be yes or no.")
        row["calf_temp"] = temp in _YES
        wants_calf = bool(calf_tag) or row["calf_temp"]
        if wants_calf and result != CALVED:
            problems.append("A calf is only used with CALVED.")
        if row["calf_temp"] and calf_tag:
            problems.append("Use calf_temp only when calf_tag is blank.")
        if wants_calf and result == CALVED and row["outcome"] not in ("LIVE_CALF", "ASSISTED_LIVE"):
            problems.append("A calf tag or temp calf needs a live outcome.")
        if row["calf_temp"] and not row["calf_sex"]:
            problems.append("calf_sex is required for a temp-tag calf.")

        dam = None
        if not dam_tag:
            problems.append("Dam tag is empty.")
        else:
            filters = [Animal.sex == AnimalSex.FEMALE]
            if farm_id is not None:
                filters.append(Animal.location_id == farm_id)
            if species is not None:
                filters.append(Animal.species == species)
            matches = await tag_match(db, dam_tag, filters)
            if not matches:
                problems.append("Unknown dam tag" + (" for this farm/species." if farm_id or species else "."))
            elif len(matches) > 1:
                problems.append("Dam tag matches several animals.")
            else:
                dam = await db.get(Animal, next(iter(matches)))
                row["dam_id"], row["dam_tag"] = dam.id, dam.tag_number
                cycle = await find_open_cycle(db, dam.id)
                if cycle is None or cycle_result(cycle) != IN_PROGRESS:
                    problems.append("Dam has no cycle in progress.")
                elif cycle.id in seen_cycles:
                    problems.append(f"Same dam as row {seen_cycles[cycle.id]}.")
                else:
                    seen_cycles[cycle.id] = number
                    row["cycle_id"] = cycle.id
                    if day and cycle.service_date and day < cycle.service_date:
                        problems.append("Date is before the service date.")
        if dam is not None and calf_tag and result == CALVED:
            try:
                calf = await _find_calf(db, calf_tag, dam.species)
            except HTTPException as exc:
                problems.append(exc.detail)
                calf = False
            if calf:
                row["calf_id"] = calf.id
            elif calf is None and row["calf_sex"]:
                row["new_calf"] = True
            elif calf is None:
                problems.append("Calf tag not registered: add calf_sex to register it, or leave it blank.")
        row["status"] = "unmatched" if problems else "matched"
        rows.append(row)
    matched = sum(r["status"] == "matched" for r in rows)
    return dict(rows=rows, matched=matched, unmatched=len(rows) - matched)


async def cycle_changes(db, cycle_ids: Iterable[int]) -> List[ReproductiveCycleChange]:
    ids = list(cycle_ids)
    if not ids:
        return []
    return (await db.execute(select(ReproductiveCycleChange).where(
        ReproductiveCycleChange.cycle_id.in_(ids)).order_by(ReproductiveCycleChange.id))).scalars().all()
