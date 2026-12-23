"""Apply past abortions to cycles (scripts/backfill_abortions.py). Caller owns the transaction.

For each daily-log ABORTION event and each Reproduction-page (reproductive_events) ABORTION with a
resolvable dam, oldest first: if the dam already has an aborted cycle on that date, skip
(idempotent); else close her newest in-progress cycle that started (service or PD date) before
the abortion as ABORTED on that date; else create an ABORTED cycle. Every change is logged in
reproductive_cycle_changes with source BACKFILL and the system user.
"""
from collections import Counter

from fastapi import HTTPException
from sqlalchemy import or_, select

from models import (DailyLog, Event, EventType, ReproductiveCycle, ReproductiveCycleStatus, ReproductiveEvent,
                    ReproductiveEventType, Animal, AnimalSex, CalvingOutcome)
from services.cycle_outcome import (IN_PROGRESS, _new_cycle, _set_aborted, cycle_result, log_change,
                                    resolve_abortion_dams, snapshot, system_user_id)

BACKFILL = "BACKFILL"


def _reason(detail: str) -> str:
    text = str(detail)
    if "several animals" in text:
        return "dam tag ambiguous"
    if "not a female" in text:
        return "tag is not a female"
    return "dam tag not registered"


async def _sources(db):
    """[(day, dam or None, stage, source_ref, skip_reason)] oldest first."""
    out = []
    events = (await db.execute(select(Event, DailyLog).join(DailyLog, DailyLog.id == Event.daily_log_id)
                               .where(Event.event_type == EventType.ABORTION)
                               .order_by(DailyLog.log_date, Event.id))).all()
    for event, log in events:
        ref = f"event:{event.id}"
        try:
            dams = await resolve_abortion_dams(db, event_id=event.id, species=event.species,
                                               mother_tag=event.mother_tag, animal_tags=event.animal_tags,
                                               location_id=log.location_id)
        except HTTPException as exc:
            out.append((log.log_date, None, None, ref, _reason(exc.detail)))
            continue
        if not dams:
            out.append((log.log_date, None, None, ref, "no dam tag (untagged abortion)"))
        for dam in dams:
            out.append((log.log_date, dam, event.abortion_stage, ref, None))
    repro = (await db.execute(select(ReproductiveEvent).where(
        ReproductiveEvent.event_type == ReproductiveEventType.ABORTION)
        .order_by(ReproductiveEvent.event_date, ReproductiveEvent.id))).scalars().all()
    for event in repro:
        dam = await db.get(Animal, event.animal_id)
        ref = f"repro_event:{event.id}"
        if dam is None:
            out.append((event.event_date, None, None, ref, "dam tag not registered"))
        elif dam.sex != AnimalSex.FEMALE:
            out.append((event.event_date, None, None, ref, "tag is not a female"))
        else:
            out.append((event.event_date, dam, event.abortion_stage, ref, None))
    out.sort(key=lambda item: (item[0], item[3]))
    return out


def _started(cycle):
    return cycle.service_date or cycle.pd_check_date


async def backfill_abortions(db) -> dict:
    user_id = await system_user_id(db)
    stats = Counter(closed=0, created=0, skipped=0)
    reasons = Counter()
    rc = ReproductiveCycle
    for day, dam, stage, ref, skip in await _sources(db):
        if skip:
            stats["skipped"] += 1
            reasons[skip] += 1
            continue
        already = await db.scalar(select(rc.id).where(
            rc.animal_id == dam.id, rc.actual_calving_date == day,
            or_(rc.status == ReproductiveCycleStatus.ABORTED, rc.calving_outcome == CalvingOutcome.ABORTION)))
        if already:
            stats["skipped"] += 1
            reasons["already recorded on that date"] += 1
            continue
        cycles = (await db.execute(select(rc).where(rc.animal_id == dam.id).order_by(rc.cycle_number.desc()))).scalars().all()
        cycle = next((c for c in cycles if cycle_result(c) == IN_PROGRESS and _started(c) and _started(c) < day), None)
        before = snapshot(cycle) if cycle is not None else None
        if cycle is None:
            cycle = await _new_cycle(db, dam.id, user_id)
            cycle.source = BACKFILL
            stats["created"] += 1
        else:
            stats["closed"] += 1
        _set_aborted(cycle, day, stage)
        await db.flush()
        log_change(db, cycle.id, dam.id, before, snapshot(cycle), user_id=user_id, source=BACKFILL,
                   source_ref=ref, note="Past abortion applied to cycles (scripts/backfill_abortions.py)")
        await db.flush()
        from services.dam_productivity import refresh_dam_summary
        await refresh_dam_summary(db, dam.id)
    return dict(stats, skipped_reasons=dict(reasons))
