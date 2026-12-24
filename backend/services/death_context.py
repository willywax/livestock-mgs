"""Derived per-death fields for the death list and the mortality analytics (decision 0021).

Bands are computed for every death-list row so that each analytics bucket can be re-opened as a death
list filter with the same head total (the MR-2 drill-down contract).

Prevention status at death (group level: there are no per-animal treatment records, decision 0019):
for each of dipping, vaccination and deworming, the farm's latest FarmHealthEvent on or before the death
date that covers the animal's species (or all species) and category (or all categories) is compared with
the farm's HealthInterval for that species and type:
  ok          the last event is within interval_days of the death
  overdue     a schedule exists and the last event is older than interval_days, or there was none
  no_schedule no HealthInterval for that farm, species and type
A death's `prevention_status` is overdue if any type is overdue, else ok if any type is ok, else no_schedule.
"""
from datetime import date
from typing import Dict, List, Optional

from sqlalchemy import select

from models import DeathReview, DeathReviewTreatment, FarmHealthEvent, HealthEventType, HealthInterval

PREVENTION_TYPES = (HealthEventType.DIPPING, HealthEventType.VACCINATION, HealthEventType.DEWORMING)
PREVENTION_STATUSES = ('overdue', 'ok', 'no_schedule')
SICK_BANDS = ('0d', '1-2d', '3-7d', '8-14d', '15d+', 'unknown')
DELAY_BANDS = ('same_day', '1d', '2-3d', '4-7d', '8d+', 'unknown')
TREATMENT_DELAY_BANDS = ('same_day', '1d', '2-3d', '4d+', 'no_treatment', 'unknown')


def sick_band(days: Optional[int]) -> str:
    if days is None or days < 0:
        return 'unknown'
    if days == 0:
        return '0d'
    if days <= 2:
        return '1-2d'
    if days <= 7:
        return '3-7d'
    if days <= 14:
        return '8-14d'
    return '15d+'


def delay_band(days: Optional[int]) -> str:
    """Days from the death date to the day it was logged. Logged on or before the death date = same day."""
    if days is None:
        return 'unknown'
    if days <= 0:
        return 'same_day'
    if days == 1:
        return '1d'
    if days <= 3:
        return '2-3d'
    if days <= 7:
        return '4-7d'
    return '8d+'


def treatment_delay_band(days: Optional[int], treated: bool) -> str:
    if not treated:
        return 'no_treatment'
    if days is None:
        return 'unknown'
    if days <= 0:
        return 'same_day'
    if days == 1:
        return '1d'
    if days <= 3:
        return '2-3d'
    return '4d+'


def _covers(event: FarmHealthEvent, species, category_id) -> bool:
    if event.species is not None and event.species.value != species:
        return False
    return not event.category_ids or category_id in event.category_ids


def prevention_for(day: date, species: str, category_id, intervals: Dict, events: List[FarmHealthEvent],
                   farm_id: int) -> Dict[str, str]:
    """{event type value: status} for one death. `events` are that farm's events, newest first."""
    out = {}
    for kind in PREVENTION_TYPES:
        interval = intervals.get((farm_id, species, kind))
        if interval is None:
            out[kind.value] = 'no_schedule'
            continue
        last = next((e for e in events if e.event_type == kind and e.event_date <= day
                     and _covers(e, species, category_id)), None)
        out[kind.value] = 'ok' if last is not None and (day - last.event_date).days <= interval else 'overdue'
    return out


def overall(statuses: Dict[str, str]) -> str:
    values = statuses.values()
    if 'overdue' in values:
        return 'overdue'
    if 'ok' in values:
        return 'ok'
    return 'no_schedule'


async def attach_context(db, rows: List[dict]) -> None:
    """Add prevention and first-treatment fields to death-list rows (after attach_reviews)."""
    farms = {row['farm_id'] for row in rows}
    intervals, by_farm = {}, {}
    if farms:
        for item in (await db.scalars(select(HealthInterval).where(HealthInterval.location_id.in_(farms)))).all():
            intervals[(item.location_id, item.species.value, item.event_type)] = item.interval_days
        latest = max(row['death_date'] for row in rows)
        for event in (await db.scalars(select(FarmHealthEvent).where(
                FarmHealthEvent.location_id.in_(farms), FarmHealthEvent.event_type.in_(PREVENTION_TYPES),
                FarmHealthEvent.event_date <= latest)
                .order_by(FarmHealthEvent.event_date.desc(), FarmHealthEvent.id.desc()))).all():
            by_farm.setdefault(event.location_id, []).append(event)
    review_ids = {row['review_id'] for row in rows if row['review_status'] == 'reviewed'}
    first_sick, first_treated = {}, {}
    if review_ids:
        first_sick = dict((await db.execute(select(DeathReview.id, DeathReview.first_sick_date)
                                            .where(DeathReview.id.in_(review_ids)))).all())
        for review_id, day in (await db.execute(
                select(DeathReviewTreatment.review_id, DeathReviewTreatment.treatment_date)
                .where(DeathReviewTreatment.review_id.in_(review_ids)))).all():
            known = first_treated.get(review_id, ...)
            if known is ...:
                first_treated[review_id] = day
            elif day is not None and (known is None or day < known):
                first_treated[review_id] = day
    for row in rows:
        statuses = prevention_for(row['death_date'], row['species'], row['category_id'], intervals,
                                  by_farm.get(row['farm_id'], []), row['farm_id'])
        row['prevention'] = statuses
        row['prevention_status'] = overall(statuses)
        row['treatment_delay_days'] = row['treatment_delay_band'] = None
        if row['review_status'] != 'reviewed':
            continue
        # Sick start: the review's first sick date, else the death's own days sick.
        start = first_sick.get(row['review_id'])
        if start is None and row['days_sick'] is not None:
            start = date.fromordinal(row['death_date'].toordinal() - row['days_sick'])
        treated = row['review_id'] in first_treated
        first = first_treated.get(row['review_id'])
        days = (first - start).days if treated and first is not None and start is not None else None
        row['treatment_delay_days'] = days
        row['treatment_delay_band'] = treatment_delay_band(days, treated)
