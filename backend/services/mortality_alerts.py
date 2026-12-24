"""Sudden-death cluster alerts (decision 0021).

Rule: SUDDEN deaths on the same farm and species adding up to CLUSTER_HEAD or more head with death dates
inside one 7-day window (first and last death at most CLUSTER_SPAN_DAYS = 6 days apart, so 7 days apart is
already "2 in 8 days" and does not trigger) open a `mortality_alerts` row. Head is counted, so one event of
2 head triggers on its own.

No duplicates: a death belongs to at most one alert. A new sudden death within the span of an OPEN alert's
window joins that alert. After an alert is acknowledged, its deaths never start another one; a new alert
needs CLUSTER_HEAD head of deaths that are in no alert.

Runs inside the death's own transaction (every DEATH write path, next to sync_pending_reviews) and nightly
(`scan_recent`, from the Cloud Scheduler route), which also catches back-dated or edited deaths.
Known limit: two saves committed at the same instant on one farm can each open an alert (no row lock);
the nightly scan does not merge them (KNOWN_ISSUES).
"""
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import select

from models import DailyLog, Event, EventType, Location, MortalityAlert, SpeciesType, User

KIND = 'SUDDEN_CLUSTER'
STATUSES = ('OPEN', 'ACKNOWLEDGED')
CLUSTER_HEAD = 2
CLUSTER_SPAN_DAYS = 6
LOOKBACK_DAYS = 30


async def _sudden_deaths(db, location_id: int, species: str, start: date, end: date):
    rows = (await db.execute(
        select(Event.id, Event.count, DailyLog.log_date)
        .join(DailyLog, Event.daily_log_id == DailyLog.id)
        .where(Event.event_type == EventType.DEATH, Event.death_type == 'SUDDEN',
               Event.species == SpeciesType(species), DailyLog.location_id == location_id,
               DailyLog.log_date >= start, DailyLog.log_date <= end)
        .order_by(DailyLog.log_date, Event.id))).all()
    return [(event_id, count or 0, day) for event_id, count, day in rows if (count or 0) > 0]


def _add(alert: MortalityAlert, event_id: int, head: int, day: date) -> None:
    alert.event_ids = sorted(set(alert.event_ids or []) | {event_id})  # new list so JSON change is saved
    alert.head = (alert.head or 0) + head
    alert.window_start = min(alert.window_start, day)
    alert.window_end = max(alert.window_end, day)


async def scan_farm(db, location_id: int, species: str, start: date, end: date) -> List[MortalityAlert]:
    """Find clusters among sudden deaths dated start..end; return alerts created or extended."""
    deaths = await _sudden_deaths(db, location_id, species, start - timedelta(days=CLUSTER_SPAN_DAYS),
                                  end + timedelta(days=CLUSTER_SPAN_DAYS))
    if not deaths:
        return []
    alerts = (await db.scalars(select(MortalityAlert).where(
        MortalityAlert.kind == KIND, MortalityAlert.location_id == location_id,
        MortalityAlert.species == species))).all()
    covered = {event_id for alert in alerts for event_id in (alert.event_ids or [])}
    changed = []
    free = [d for d in deaths if d[0] not in covered]
    # 1. Join open alerts whose window is within the span.
    rest = []
    for event_id, head, day in free:
        target = next((a for a in alerts if a.status == 'OPEN'
                       and (day - a.window_end).days <= CLUSTER_SPAN_DAYS
                       and (a.window_start - day).days <= CLUSTER_SPAN_DAYS), None)
        if target is None:
            rest.append((event_id, head, day))
            continue
        _add(target, event_id, head, day)
        if target not in changed:
            changed.append(target)
    # 2. New clusters among deaths in no alert: earliest window of CLUSTER_HEAD head or more.
    i = 0
    while i < len(rest):
        window = [d for d in rest[i:] if (d[2] - rest[i][2]).days <= CLUSTER_SPAN_DAYS]
        if sum(d[1] for d in window) < CLUSTER_HEAD:
            i += 1
            continue
        alert = MortalityAlert(kind=KIND, location_id=location_id, species=species, status='OPEN',
                               window_start=window[0][2], window_end=window[-1][2],
                               event_ids=sorted(d[0] for d in window), head=sum(d[1] for d in window))
        db.add(alert)
        alerts.append(alert)
        changed.append(alert)
        rest = rest[:i] + rest[i + len(window):]
        # Later deaths within the span of this new open alert join it.
        while i < len(rest) and (rest[i][2] - alert.window_end).days <= CLUSTER_SPAN_DAYS:
            _add(alert, *rest.pop(i))
    if changed:
        await db.flush()
    return changed


async def check_sudden_clusters(db, event: Event) -> None:
    """Hook for every DEATH write path, inside its transaction. No-op unless the death is SUDDEN."""
    if event.event_type != EventType.DEATH or event.death_type != 'SUDDEN':
        return
    log = await db.get(DailyLog, event.daily_log_id)
    if log is None:
        return
    await scan_farm(db, log.location_id, event.species.value, log.log_date, log.log_date)


async def scan_recent(db, today: date) -> int:
    """Nightly: every farm and species with a sudden death in the last LOOKBACK_DAYS. Returns alerts touched."""
    start = today - timedelta(days=LOOKBACK_DAYS)
    pairs = (await db.execute(
        select(DailyLog.location_id, Event.species).join(DailyLog, Event.daily_log_id == DailyLog.id)
        .where(Event.event_type == EventType.DEATH, Event.death_type == 'SUDDEN',
               DailyLog.log_date >= start, DailyLog.log_date <= today).distinct())).all()
    touched = 0
    for location_id, species in sorted(pairs, key=lambda p: (p[0], p[1].value)):
        touched += len(await scan_farm(db, location_id, species.value, start, today))
    await db.commit()
    return touched


def _aware(stamp: Optional[datetime]) -> Optional[datetime]:
    return stamp.replace(tzinfo=timezone.utc) if stamp is not None and stamp.tzinfo is None else stamp


async def serialize(db, alerts: List[MortalityAlert]) -> List[dict]:
    farms = dict((await db.execute(select(Location.id, Location.name))).all())
    users = {a.acknowledged_by for a in alerts if a.acknowledged_by}
    names = dict((await db.execute(select(User.id, User.name).where(User.id.in_(users)))).all()) if users else {}
    return [dict(
        id=a.id, kind=a.kind, status=a.status, location_id=a.location_id, farm=farms.get(a.location_id),
        species=a.species, window_start=a.window_start, window_end=a.window_end, head=a.head,
        event_ids=a.event_ids or [], created_at=_aware(a.created_at), acknowledged_at=_aware(a.acknowledged_at),
        acknowledged_by=names.get(a.acknowledged_by), note=a.note,
        # Drill-down: the death list for exactly this farm, species, type and window.
        filters=dict(farm=[a.location_id], species=[a.species], death_type=['SUDDEN'],
                     date_from=a.window_start, date_to=a.window_end),
    ) for a in alerts]


async def list_alerts(db, status: Optional[str]) -> List[dict]:
    query = select(MortalityAlert).order_by(MortalityAlert.window_end.desc(), MortalityAlert.id.desc())
    if status is not None:
        status = status.upper()
        if status not in STATUSES:
            raise HTTPException(status_code=422, detail='status must be open or acknowledged')
        query = query.where(MortalityAlert.status == status)
    return await serialize(db, (await db.scalars(query)).all())


async def acknowledge(db, alert_id: int, note: str, user) -> dict:
    alert = await db.get(MortalityAlert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail='Mortality alert not found')
    if alert.status != 'OPEN':
        raise HTTPException(status_code=409, detail='This alert is already acknowledged')
    note = (note or '').strip()
    if not note:
        raise HTTPException(status_code=422, detail='A note is required to acknowledge an alert')
    alert.status = 'ACKNOWLEDGED'
    alert.note = note
    alert.acknowledged_by = user.id
    alert.acknowledged_at = datetime.now(timezone.utc)
    await db.commit()
    return (await serialize(db, [alert]))[0]
