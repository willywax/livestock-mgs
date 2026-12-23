"""Death reviews (decision 0020). Never commits; callers own the transaction.

* Every DEATH write path calls `sync_pending_reviews` after the animal links are synced: each linked
  animal gets a PENDING review due `logged_at + 3 days`; a pending review whose animal left the death
  loses that death (and is deleted when it has none left).
* Undo paths call `guard_death_removal` first: a DRAFT or SUBMITTED review blocks the undo (422).
* Reports read the cause through `cause_heads`: a SUBMITTED review's confirmed cause replaces the
  logged cause for the head it covers; everything else keeps the logged cause.
* Reviews start at REVIEWS_START_DATE (go-live, EAT date, YYYY-MM-DD). A death logged before it is
  "pre-review": it never gets an automatic review, and a review an admin opens on it never counts as
  overdue. Unset or invalid = reviews switched off (every death is pre-review), so a release without
  the setting cannot flood the dashboard with overdue reviews.
"""
import logging
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from fastapi import HTTPException
from sqlalchemy import delete as sql_delete, func, select
from sqlalchemy.orm import selectinload

from models import (
    Animal, AnimalNote, CalvingOutcome, DailyLog, DeathCause, DeathReview, DeathReviewAction, DeathReviewChange, DeathReviewFile,
    DeathReviewDeath, DeathReviewTreatment, Event, EventAnimalLink, EventType, FarmHealthEvent, HealthEventType,
    Location, NoteType, Person, ReproductiveCycle, ReproductiveCycleStatus, User,
)

REVIEW_DUE = timedelta(days=3)
START_ENV = 'REVIEWS_START_DATE'
EAT = timezone(timedelta(hours=3))  # same as services.herd_opening.EAT
logger = logging.getLogger(__name__)
_warned = set()
STATUSES = ('PENDING', 'DRAFT', 'SUBMITTED')
CHOICES = {
    'cause_source': ('OBSERVED', 'VET', 'POST_MORTEM', 'LAB'),
    'confidence': ('CONFIRMED', 'SUSPECTED', 'UNKNOWN'),
    'cause_group': ('DISEASE', 'NUTRITION', 'PREDATOR', 'BIRTH', 'ACCIDENT', 'MANAGEMENT', 'UNKNOWN'),
    'preventable': ('YES', 'LIKELY', 'NO'),
}
PERSON_ROLES = ('STAFF', 'VET', 'OTHER')
ACTION_STATUSES = ('OPEN', 'DONE', 'DROPPED')
TREATMENT_SOURCES = ('HEALTH_LOG', 'MANUAL')
FILE_KINDS = ('PHOTO', 'VET_REPORT', 'LAB')
SUBMIT_REQUIRED = (('confirmed_cause_id', 'Confirmed cause'), ('cause_group', 'Cause group'),
                   ('preventable', 'Preventable'))
REVIEW_FIELDS = ('confirmed_cause_id', 'confirmed_cause', 'cause_source', 'confidence', 'cause_group',
                 'first_sick_date', 'signs', 'signs_notes', 'bcs_before', 'weight_before', 'vet_called',
                 'treated_by_person_id', 'circumstances', 'others_sick', 'preventable', 'prevention_notes')
LOSS_OUTCOMES = (CalvingOutcome.STILLBIRTH, CalvingOutcome.ASSISTED_DEAD)
LIST_FILTERS = ('pending', 'draft', 'overdue', 'submitted')


def invalid(message, status=422):
    raise HTTPException(status_code=status, detail=message)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def aware(stamp: Optional[datetime]) -> Optional[datetime]:
    if stamp is not None and stamp.tzinfo is None:  # SQLite returns naive UTC
        return stamp.replace(tzinfo=timezone.utc)
    return stamp


def reviews_start_date() -> Optional[date]:
    """REVIEWS_START_DATE as a date, read on every call (tests and config changes need no restart)."""
    raw = (os.environ.get(START_ENV) or '').strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        if raw not in _warned:
            _warned.add(raw)
            logger.error("%s is not a YYYY-MM-DD date; death reviews are switched off", START_ENV)
        return None


def eat_day(stamp: Optional[datetime]) -> Optional[date]:
    stamp = aware(stamp)
    return stamp.astimezone(EAT).date() if stamp else None


def pre_review_on(day: Optional[date]) -> bool:
    """True when a death logged (or a birth loss dated) on `day` is before reviews started."""
    start = reviews_start_date()
    return start is None or day is None or day < start


def is_overdue(review: DeathReview, now: Optional[datetime] = None, pre_review: bool = False) -> bool:
    return not pre_review and review.status != 'SUBMITTED' and (now or utc_now()) > aware(review.due_at)


async def pre_review_by_review(db, review_ids: Iterable[int]) -> Dict[int, bool]:
    """review id -> True when every death it covers is pre-review (it then never counts as overdue)."""
    review_ids = list(set(review_ids))
    if not review_ids:
        return {}
    rows = (await db.execute(
        select(DeathReviewDeath.review_id, DeathReviewDeath.event_id, Event.logged_at, Event.created_at,
               DeathReviewDeath.cycle_id, ReproductiveCycle.actual_calving_date)
        .outerjoin(Event, Event.id == DeathReviewDeath.event_id)
        .outerjoin(ReproductiveCycle, ReproductiveCycle.id == DeathReviewDeath.cycle_id)
        .where(DeathReviewDeath.review_id.in_(review_ids)))).all()
    out = {rid: True for rid in review_ids}
    for rid, event_id, logged_at, created_at, cycle_id, calved in rows:
        day = eat_day(logged_at or created_at) if event_id is not None else calved if cycle_id is not None else None
        if not pre_review_on(day):
            out[rid] = False
    return out


def _plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _log(db, review_id, user_id, action, reason=None, before=None, after=None):
    db.add(DeathReviewChange(review_id=review_id, changed_by=user_id, action=action, reason=reason,
                             before=before, after=after))


# ---------------------------------------------------------------------------- death write paths

async def _subject_ids(db, event_id) -> set:
    return set((await db.scalars(select(EventAnimalLink.animal_id).where(
        EventAnimalLink.event_id == event_id, EventAnimalLink.role == 'subject',
        EventAnimalLink.is_active.is_(True)))).all())


async def _links_for_event(db, event_id) -> List[DeathReviewDeath]:
    return list((await db.scalars(select(DeathReviewDeath).options(selectinload(DeathReviewDeath.review))
                                  .where(DeathReviewDeath.event_id == event_id))).all())


async def guard_death_removal(db, event_id: int, keep_animal_ids: Optional[Iterable[int]] = None) -> None:
    """Block an undo that would take a death away from a DRAFT or SUBMITTED review.

    keep_animal_ids=None means the whole death goes (delete, or the event stops being a death)."""
    keep = None if keep_animal_ids is None else set(keep_animal_ids)
    for link in await _links_for_event(db, event_id):
        leaving = keep is None or (link.animal_id is not None and link.animal_id not in keep)
        if leaving and link.review.status != 'PENDING':
            invalid('This death has a review in progress or submitted. Delete the review first, '
                    'then undo the death.', 409)


async def _delete_review_rows(db, review_id: int) -> None:
    """Delete a review and its children with plain SQL (no lazy loads; works without FK cascades)."""
    await db.flush()
    for model in (DeathReviewDeath, DeathReviewTreatment, DeathReviewAction, DeathReviewFile):
        await db.execute(sql_delete(model).where(model.review_id == review_id))
    await db.execute(sql_delete(DeathReview).where(DeathReview.id == review_id))
    for obj in [o for o in db.identity_map.values() if not isinstance(o, DeathReviewChange) and (
                getattr(o, 'review_id', None) == review_id or (isinstance(o, DeathReview) and o.id == review_id))]:
        db.expunge(obj)


async def _drop_link(db, link: DeathReviewDeath) -> None:
    review_id = link.review_id
    others = await db.scalar(select(func.count(DeathReviewDeath.id)).where(
        DeathReviewDeath.review_id == review_id, DeathReviewDeath.id != link.id))
    if others:
        await db.execute(sql_delete(DeathReviewDeath).where(DeathReviewDeath.id == link.id))
        db.expunge(link)
    else:
        await _delete_review_rows(db, review_id)


async def sync_pending_reviews(db, event: Event, user_id: Optional[int] = None) -> None:
    """Make the event's PENDING reviews match its linked animals. Call after the links are synced."""
    links = await _links_for_event(db, event.id)
    if event.event_type != EventType.DEATH:
        for link in links:
            if link.review.status != 'PENDING':
                invalid('This death has a review in progress or submitted. Delete the review first.', 409)
            await _drop_link(db, link)
        return
    subjects = await _subject_ids(db, event.id)
    for link in links:
        if link.animal_id is not None and link.animal_id not in subjects:
            if link.review.status != 'PENDING':
                invalid('This death has a review in progress or submitted. Delete the review first.', 409)
            await _drop_link(db, link)
    have = {link.animal_id for link in links}
    missing = sorted(subjects - have)
    if not missing:
        return
    stamps = (await db.execute(select(Event.logged_at, Event.created_at).where(Event.id == event.id))).one()
    logged = aware(stamps[0] or stamps[1]) or utc_now()
    if pre_review_on(eat_day(logged)):
        return  # logged before reviews started (or reviews are off): no automatic review
    for animal_id in missing:
        review = DeathReview(status='PENDING', due_at=logged + REVIEW_DUE, created_by=user_id, locked=False)
        review.deaths.append(DeathReviewDeath(event_id=event.id, animal_id=animal_id))
        db.add(review)
        await db.flush()
        _log(db, review.id, user_id, 'CREATED', after={'auto': True, 'event_id': event.id, 'animal_id': animal_id})


async def release_event_reviews(db, event_id: int) -> None:
    """Before an event is deleted: block on DRAFT/SUBMITTED reviews, remove its pending ones."""
    await guard_death_removal(db, event_id)
    for link in await _links_for_event(db, event_id):
        await _drop_link(db, link)


# ---------------------------------------------------------------------------- manual and group reviews

async def _check_death(db, event_id: int, animal_id: Optional[int]) -> Event:
    event = await db.get(Event, event_id)
    if event is None or event.event_type != EventType.DEATH:
        invalid(f'Death {event_id} not found.', 404)
    subjects = await _subject_ids(db, event_id)
    if animal_id is not None and animal_id not in subjects:
        invalid(f'Animal {animal_id} is not part of death {event_id}.')
    if animal_id is None and (event.count or 0) - len(subjects) <= 0:
        invalid(f'Death {event_id} has no untagged head to review.')
    return event


async def _check_cycle(db, cycle_id: int) -> ReproductiveCycle:
    cycle = await db.get(ReproductiveCycle, cycle_id)
    if cycle is None:
        invalid(f'Cycle {cycle_id} not found.', 404)
    if cycle.status != ReproductiveCycleStatus.ABORTED and cycle.calving_outcome not in LOSS_OUTCOMES:
        invalid('Only a stillbirth or abortion can be reviewed from a breeding cycle.')
    return cycle


async def create_review(db, user, deaths: List[dict], cycle_id: Optional[int] = None) -> DeathReview:
    """Open a review by hand: one or more deaths (a group review) or one birth loss (cycle).

    Deaths that already have a PENDING review are moved into the new one; the old reviews go."""
    if bool(deaths) == (cycle_id is not None):
        invalid('Choose deaths or one stillbirth/abortion, not both.')
    keys = [(item['event_id'], item.get('animal_id')) for item in deaths]
    if len(set(keys)) != len(keys):
        invalid('Each death can be chosen once.')
    absorbed, seen = [], set(keys)
    new_links = []
    if cycle_id is not None:
        await _check_cycle(db, cycle_id)
        existing = await db.scalar(select(DeathReviewDeath).where(DeathReviewDeath.cycle_id == cycle_id))
        if existing:
            invalid('This stillbirth or abortion already has a review.', 409)
        new_links.append(DeathReviewDeath(cycle_id=cycle_id))
    for key in keys:
        await _check_death(db, *key)
        found = await db.scalar(select(DeathReviewDeath).options(selectinload(DeathReviewDeath.review)).where(
            DeathReviewDeath.event_id == key[0],
            DeathReviewDeath.animal_id.is_(None) if key[1] is None else DeathReviewDeath.animal_id == key[1]))
        if found is not None:
            if found.review.status != 'PENDING':
                invalid('A chosen death already has a review in progress or submitted.', 409)
            absorbed.append(found.review)
        new_links.append(DeathReviewDeath(event_id=key[0], animal_id=key[1]))
    due = min((aware(r.due_at) for r in absorbed), default=utc_now() + REVIEW_DUE)
    for old_id in sorted({r.id for r in absorbed}):
        covered = {(e, a) for e, a in (await db.execute(select(DeathReviewDeath.event_id, DeathReviewDeath.animal_id)
                                                         .where(DeathReviewDeath.review_id == old_id))).all()}
        if not covered <= seen:  # never leave a death without its pending review
            invalid('A chosen death shares its pending review with a death you did not choose.', 409)
        _log(db, old_id, user.id, 'DELETED', reason='Merged into a group review')
        await _delete_review_rows(db, old_id)
    review = DeathReview(status='PENDING', due_at=due, created_by=user.id, locked=False)
    review.deaths.extend(new_links)
    db.add(review)
    await db.flush()
    _log(db, review.id, user.id, 'CREATED', after={'deaths': [dict(event_id=d.event_id, animal_id=d.animal_id,
                                                                    cycle_id=d.cycle_id) for d in new_links]})
    return review


# ---------------------------------------------------------------------------- editing

def _snapshot(review: DeathReview) -> dict:
    data = {name: _plain(getattr(review, name)) for name in REVIEW_FIELDS}
    data['treatments'] = [_treatment_dict(t) for t in review.treatments]
    return data


def _treatment_dict(t: DeathReviewTreatment) -> dict:
    return dict(drug=t.drug, dose=t.dose, route=t.route, treatment_date=_plain(t.treatment_date),
                person_id=t.person_id, source=t.source, source_ref=t.source_ref)


async def _check_values(db, values: dict) -> None:
    for name, allowed in CHOICES.items():
        if values.get(name) is not None and values[name] not in allowed:
            invalid(f"{name} must be one of {', '.join(allowed)}.")
    if values.get('confirmed_cause_id') is not None and await db.get(DeathCause, values['confirmed_cause_id']) is None:
        invalid('Confirmed cause not found.')
    if values.get('treated_by_person_id') is not None and await db.get(Person, values['treated_by_person_id']) is None:
        invalid('Treated by: person not found.')
    bcs = values.get('bcs_before')
    if bcs is not None and not (1 <= float(bcs) <= 5):
        invalid('BCS before must be between 1 and 5.')
    if values.get('weight_before') is not None and float(values['weight_before']) <= 0:
        invalid('Weight before must be more than 0.')
    if values.get('signs') is not None and not (isinstance(values['signs'], list)
                                                and all(isinstance(s, str) for s in values['signs'])):
        invalid('Signs must be a list of checklist items.')
    for t in values.get('treatments') or []:
        if not (t.get('drug') or '').strip():
            invalid('Each treatment needs a drug.')
        if t.get('source', 'MANUAL') not in TREATMENT_SOURCES:
            invalid('Treatment source must be HEALTH_LOG or MANUAL.')
        if t.get('person_id') is not None and await db.get(Person, t['person_id']) is None:
            invalid('Treatment: person not found.')


def _missing_for_submit(review) -> List[str]:
    return [label for name, label in SUBMIT_REQUIRED if getattr(review, name) in (None, '')]


async def update_review(db, review: DeathReview, values: dict, user, reason: Optional[str]) -> DeathReview:
    """Save the form (a draft any time). A locked review needs a reason; the change is logged."""
    reason = (reason or '').strip() or None
    if review.locked and not reason:
        invalid('This review is submitted. Give a reason for the change.')
    await _check_values(db, values)
    if review.locked:  # check before changing anything
        missing = [label for name, label in SUBMIT_REQUIRED
                   if (values[name] if name in values else getattr(review, name)) in (None, '')]
        if missing:
            invalid(f"A submitted review must keep: {', '.join(missing)}.")
    before = _snapshot(review)
    for name in REVIEW_FIELDS:
        if name in values:
            setattr(review, name, values[name])
    if 'treatments' in values:
        review.treatments.clear()
        await db.flush()
        for t in values['treatments'] or []:
            review.treatments.append(DeathReviewTreatment(
                drug=t['drug'].strip(), dose=t.get('dose'), route=t.get('route'),
                treatment_date=t.get('treatment_date'), person_id=t.get('person_id'),
                source=t.get('source') or 'MANUAL', source_ref=t.get('source_ref')))
    if not review.locked and review.status == 'PENDING':
        review.status = 'DRAFT'
    await db.flush()
    after = _snapshot(review)
    changed = [key for key in after if before.get(key) != after.get(key)]
    if review.locked and changed:
        _log(db, review.id, user.id, 'EDITED', reason=reason,
             before={k: before[k] for k in changed}, after={k: after[k] for k in changed})
    return review


async def submit_review(db, review: DeathReview, user) -> DeathReview:
    if review.status == 'SUBMITTED':
        invalid('This review is already submitted.', 409)
    missing = _missing_for_submit(review)
    if missing:
        invalid(f"Fill in before submitting: {', '.join(missing)}.")
    review.status, review.locked = 'SUBMITTED', True
    review.submitted_at, review.submitted_by = utc_now(), user.id
    await db.flush()
    _log(db, review.id, user.id, 'SUBMITTED', after=_snapshot(review))
    return review


async def delete_review(db, review: DeathReview, user, reason: Optional[str]) -> List[str]:
    """Delete a review (it frees its deaths for an undo). Returns GCS paths to remove after commit."""
    reason = (reason or '').strip() or None
    if review.status != 'PENDING' and not reason:
        invalid('Give a reason for deleting this review.')
    before = _snapshot(review)
    before.update(status=review.status, deaths=[dict(event_id=d.event_id, animal_id=d.animal_id,
                                                     cycle_id=d.cycle_id) for d in review.deaths])
    paths = [f.gcs_path for f in review.files]
    _log(db, review.id, user.id, 'DELETED', reason=reason, before=before)
    await _delete_review_rows(db, review.id)
    return paths


async def add_action(db, review: DeathReview, values: dict, user) -> DeathReviewAction:
    if not (values.get('action') or '').strip():
        invalid('Describe the action.')
    if values.get('owner_person_id') is not None and await db.get(Person, values['owner_person_id']) is None:
        invalid('Action owner not found.')
    action = DeathReviewAction(review_id=review.id, action=values['action'].strip(),
                               owner_person_id=values.get('owner_person_id'), due_date=values.get('due_date'),
                               status='OPEN')
    db.add(action)
    await db.flush()
    _log(db, review.id, user.id, 'ACTION', after=dict(id=action.id, action=action.action, status='OPEN'))
    return action


async def update_action(db, review: DeathReview, action: DeathReviewAction, values: dict, user):
    """Actions stay trackable after submit (closing one is the point), so no reason is needed."""
    status = values.get('status')
    if status is not None and status not in ACTION_STATUSES:
        invalid('Action status must be OPEN, DONE or DROPPED.')
    if values.get('owner_person_id') is not None and await db.get(Person, values['owner_person_id']) is None:
        invalid('Action owner not found.')
    if 'action' in values and not (values['action'] or '').strip():
        invalid('Describe the action.')
    before = dict(action=action.action, owner_person_id=action.owner_person_id,
                  due_date=_plain(action.due_date), status=action.status)
    for name in ('action', 'owner_person_id', 'due_date', 'status'):
        if name in values:
            setattr(action, name, values[name].strip() if name == 'action' else values[name])
    if status is not None and status != before['status']:
        action.closed_at = None if status == 'OPEN' else utc_now()
    await db.flush()
    after = dict(action=action.action, owner_person_id=action.owner_person_id,
                 due_date=_plain(action.due_date), status=action.status)
    if after != before:
        _log(db, review.id, user.id, 'ACTION', before={'id': action.id, **before}, after={'id': action.id, **after})
    return action


# ---------------------------------------------------------------------------- reading

async def load_review(db, review_id: int) -> DeathReview:
    review = await db.scalar(select(DeathReview).options(
        selectinload(DeathReview.deaths), selectinload(DeathReview.treatments),
        selectinload(DeathReview.actions), selectinload(DeathReview.files))
        .where(DeathReview.id == review_id).execution_options(populate_existing=True))
    if review is None:
        invalid('Review not found.', 404)
    return review


async def _death_items(db, links: List[DeathReviewDeath]) -> Dict[int, dict]:
    """link id -> what the review covers (tag, date, farm, logged cause)."""
    event_ids = {link.event_id for link in links if link.event_id}
    events = {}
    if event_ids:
        for event, day, loc, farm, cause in (await db.execute(
                select(Event, DailyLog.log_date, DailyLog.location_id, Location.name, DeathCause.name)
                .join(DailyLog, Event.daily_log_id == DailyLog.id).join(Location, DailyLog.location_id == Location.id)
                .outerjoin(DeathCause, Event.cause_of_death_id == DeathCause.id)
                .where(Event.id.in_(event_ids)))).all():
            events[event.id] = (event, day, loc, farm, cause)
    animal_ids = {link.animal_id for link in links if link.animal_id}
    animals = {a.id: a for a in (await db.scalars(select(Animal).where(Animal.id.in_(animal_ids)))).all()} \
        if animal_ids else {}
    cycle_ids = {link.cycle_id for link in links if link.cycle_id}
    cycles = {c.id: c for c in (await db.scalars(select(ReproductiveCycle).where(
        ReproductiveCycle.id.in_(cycle_ids)))).all()} if cycle_ids else {}
    dam_ids = {c.animal_id for c in cycles.values()}
    dams = {a.id: a for a in (await db.scalars(select(Animal).where(Animal.id.in_(dam_ids)))).all()} \
        if dam_ids else {}
    items = {}
    for link in links:
        if link.cycle_id is not None:
            cycle = cycles.get(link.cycle_id)
            dam = dams.get(cycle.animal_id) if cycle else None
            items[link.id] = dict(
                kind='abortion' if cycle and cycle.status == ReproductiveCycleStatus.ABORTED else 'stillbirth',
                cycle_id=link.cycle_id, event_id=None, animal_id=None, removed=cycle is None,
                tag=f'calf of {dam.tag_number}' if dam else 'birth loss', dam_id=dam.id if dam else None,
                death_date=cycle.actual_calving_date if cycle else None, farm_id=dam.location_id if dam else None, farm=None,
                species=dam.species.value if dam else None, category_id=None, cause_logged=None,
                cause_logged_id=None, death_type=None, sick_since=None)
            continue
        found = events.get(link.event_id)
        animal = animals.get(link.animal_id)
        event, day, loc, farm, cause = found if found else (None, None, None, None, None)
        items[link.id] = dict(
            kind='death', event_id=link.event_id, animal_id=link.animal_id, cycle_id=None, removed=found is None,
            tag=animal.tag_number if animal else 'untagged', dam_id=None, death_date=day, farm_id=loc, farm=farm,
            species=event.species.value if event else None, category_id=event.category_id if event else None,
            cause_logged=(cause or event.cause_of_death) if event else None,
            cause_logged_id=event.cause_of_death_id if event else None,
            death_type=event.death_type if event else None, sick_since=event.sick_since if event else None)
    return items


async def _names(db, model, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict((await db.execute(select(model.id, model.name).where(model.id.in_(ids)))).all())


async def serialize_reviews(db, reviews: List[DeathReview], now: Optional[datetime] = None) -> List[dict]:
    now = now or utc_now()
    links = [link for r in reviews for link in r.deaths]
    items = await _death_items(db, links)
    causes = await _names(db, DeathCause, [r.confirmed_cause_id for r in reviews])
    users = await _names(db, User, [r.submitted_by for r in reviews])
    pre = await pre_review_by_review(db, [r.id for r in reviews])
    out = []
    for r in reviews:
        deaths = [items[link.id] for link in r.deaths]
        dates = [d['death_date'] for d in deaths if d['death_date']]
        out.append(dict(
            id=r.id, status=r.status, locked=r.locked, pre_review=pre.get(r.id, True),
            overdue=is_overdue(r, now, pre.get(r.id, True)), due_at=aware(r.due_at),
            submitted_at=aware(r.submitted_at), submitted_by=r.submitted_by, submitted_by_name=users.get(r.submitted_by),
            confirmed_cause_id=r.confirmed_cause_id, confirmed_cause_name=causes.get(r.confirmed_cause_id),
            is_group=len(deaths) > 1, deaths=deaths, death_date=min(dates) if dates else None,
            **{name: _plain(getattr(r, name)) for name in REVIEW_FIELDS if name != 'confirmed_cause_id'}))
    return out


def _days(later: Optional[date], earlier: Optional[date]) -> Optional[int]:
    return (later - earlier).days if later and earlier else None


async def review_detail(db, review: DeathReview) -> dict:
    data = (await serialize_reviews(db, [review]))[0]
    people = await _names(db, Person, [t.person_id for t in review.treatments] +
                          [a.owner_person_id for a in review.actions] + [review.treated_by_person_id])
    first_treatment = min((t.treatment_date for t in review.treatments if t.treatment_date), default=None)
    for death in data['deaths']:
        death['days_sick'] = _days(death['death_date'], review.first_sick_date)
    changes = (await db.scalars(select(DeathReviewChange).where(DeathReviewChange.review_id == review.id)
                                .order_by(DeathReviewChange.changed_at, DeathReviewChange.id))).all()
    users = await _names(db, User, [c.changed_by for c in changes])
    data.update(
        treated_by_name=people.get(review.treated_by_person_id),
        days_sick=_days(data['death_date'], review.first_sick_date),
        days_sick_to_treatment=_days(first_treatment, review.first_sick_date),
        treatments=[dict(id=t.id, **_treatment_dict(t), person_name=people.get(t.person_id)) for t in review.treatments],
        actions=[dict(id=a.id, action=a.action, owner_person_id=a.owner_person_id,
                      owner_name=people.get(a.owner_person_id), due_date=a.due_date, status=a.status,
                      closed_at=aware(a.closed_at)) for a in review.actions],
        files=[dict(id=f.id, kind=f.kind, caption=f.caption, content_type=f.content_type,
                    uploaded_at=aware(f.uploaded_at)) for f in review.files],
        changes=[dict(id=c.id, action=c.action, reason=c.reason, before=c.before, after=c.after,
                      changed_at=aware(c.changed_at), changed_by=users.get(c.changed_by)) for c in changes],
    )
    return data


async def list_reviews(db, status: Optional[str] = None) -> List[dict]:
    if status is not None and status not in LIST_FILTERS:
        invalid(f"status must be one of {', '.join(LIST_FILTERS)}.")
    query = select(DeathReview).options(selectinload(DeathReview.deaths)).order_by(DeathReview.due_at, DeathReview.id)
    if status in ('pending', 'draft', 'submitted'):
        query = query.where(DeathReview.status == status.upper())
    elif status == 'overdue':
        query = query.where(DeathReview.status != 'SUBMITTED')
    rows = await serialize_reviews(db, list((await db.scalars(query)).all()))
    return [row for row in rows if row['overdue']] if status == 'overdue' else rows


async def review_summary(db) -> dict:
    """Counts by status; `due` and `overdue` leave out pre-review reviews (they are never due)."""
    now = utc_now()
    counts = dict(pending=0, draft=0, submitted=0, overdue=0, due=0)
    rows = (await db.execute(select(DeathReview.id, DeathReview.status, DeathReview.due_at))).all()
    pre = await pre_review_by_review(db, [rid for rid, status, _ in rows if status != 'SUBMITTED'])
    for rid, status, due_at in rows:
        counts[status.lower()] += 1
        if status != 'SUBMITTED' and not pre.get(rid, True):
            if now > aware(due_at):
                counts['overdue'] += 1
            else:
                counts['due'] += 1
    return counts


async def treatment_prefill(db, review: DeathReview) -> dict:
    """Suggested treatments from the farm health log, plus the animal's health notes (reference only).

    No per-animal treatment records exist (decision 0019); group treatments at the farm that cover the
    animal's species and category between first sick (or 30 days before) and the death are offered."""
    items = await _death_items(db, list(review.deaths))
    suggestions, notes, seen = [], [], set()
    for item in items.values():
        day = item['death_date']
        if day is None or item['farm_id'] is None:
            continue
        since = review.first_sick_date or item['sick_since'] or day - timedelta(days=30)
        query = select(FarmHealthEvent).where(
            FarmHealthEvent.location_id == item['farm_id'], FarmHealthEvent.event_date >= since,
            FarmHealthEvent.event_date <= day, FarmHealthEvent.event_type != HealthEventType.LOG)
        for g in (await db.scalars(query.order_by(FarmHealthEvent.event_date))).all():
            if g.species is not None and item['species'] and g.species.value != item['species']:
                continue
            if g.category_ids and item['category_id'] not in g.category_ids:
                continue
            if not g.product_name or g.id in seen:
                continue
            seen.add(g.id)
            suggestions.append(dict(drug=g.product_name, dose=g.dosage, route=None, treatment_date=g.event_date,
                                    person_id=None, source='HEALTH_LOG', source_ref=f'farm_health_event:{g.id}',
                                    kind=g.event_type.value))
        if item['animal_id']:
            for n in (await db.scalars(select(AnimalNote).where(
                    AnimalNote.animal_id == item['animal_id'], AnimalNote.note_type == NoteType.HEALTH,
                    AnimalNote.note_date >= since, AnimalNote.note_date <= day)
                    .order_by(AnimalNote.note_date))).all():
                notes.append(dict(tag=item['tag'], date=n.note_date, text=n.content))
    return dict(treatments=suggestions, health_notes=notes)


# ---------------------------------------------------------------------------- death list and reports

async def reviews_by_death(db, event_ids: Iterable[int]) -> Dict[tuple, dict]:
    """(event_id, animal_id or None) -> review fields the death list shows."""
    event_ids = list(set(event_ids))
    if not event_ids:
        return {}
    rows = (await db.execute(
        select(DeathReviewDeath.event_id, DeathReviewDeath.animal_id, DeathReview, DeathCause.name, User.name)
        .join(DeathReview, DeathReview.id == DeathReviewDeath.review_id)
        .outerjoin(DeathCause, DeathCause.id == DeathReview.confirmed_cause_id)
        .outerjoin(User, User.id == DeathReview.submitted_by)
        .where(DeathReviewDeath.event_id.in_(event_ids)))).all()
    now = utc_now()
    pre = await pre_review_by_review(db, [row[2].id for row in rows])
    out = {}
    for event_id, animal_id, review, cause, submitter in rows:
        submitted = review.status == 'SUBMITTED'
        out[(event_id, animal_id)] = dict(
            review_id=review.id, review_state=review.status.lower(),
            review_overdue=is_overdue(review, now, pre.get(review.id, True)),
            review_status='reviewed' if submitted else 'unreviewed',
            confirmed_cause_id=review.confirmed_cause_id if submitted else None,
            cause_confirmed=cause if submitted else None,
            preventable=review.preventable.lower() if submitted and review.preventable else None,
            reviewed_by=submitter if submitted else None,
            reviewed_at=aware(review.submitted_at) if submitted else None,
            review_notes=review.prevention_notes if submitted else None)
    return out


async def cause_overrides(conn, event_ids: Iterable[int]) -> Dict[int, Dict[Optional[int], tuple]]:
    """event_id -> {animal_id or None: (cause_id, cause_name)} from SUBMITTED reviews with a confirmed cause.

    `conn` is an AsyncSession or AsyncConnection."""
    event_ids = list(set(event_ids))
    if not event_ids:
        return {}
    rows = (await conn.execute(
        select(DeathReviewDeath.event_id, DeathReviewDeath.animal_id, DeathCause.id, DeathCause.name)
        .join(DeathReview, DeathReview.id == DeathReviewDeath.review_id)
        .join(DeathCause, DeathCause.id == DeathReview.confirmed_cause_id)
        .where(DeathReviewDeath.event_id.in_(event_ids), DeathReview.status == 'SUBMITTED'))).all()
    out = {}
    for event_id, animal_id, cause_id, name in rows:
        out.setdefault(event_id, {})[animal_id] = (cause_id, name)
    return out


async def cause_heads(conn, events: List[tuple]) -> Dict[int, List[tuple]]:
    """events: (event_id, count, logged_cause_id, logged_cause_name).

    Returns event_id -> [(cause_id, cause_name, head)] summing to count: each reviewed animal is one
    head under its confirmed cause, a reviewed untagged remainder moves all of its head, the rest keeps
    the logged cause. The death list (one row per animal + remainder) splits the same way."""
    overrides = await cause_overrides(conn, [e[0] for e in events])
    remainder_ids = [eid for eid, o in overrides.items() if None in o]
    linked = dict((await conn.execute(
        select(EventAnimalLink.event_id, func.count(EventAnimalLink.id))
        .where(EventAnimalLink.event_id.in_(remainder_ids), EventAnimalLink.role == 'subject',
               EventAnimalLink.is_active.is_(True)).group_by(EventAnimalLink.event_id))).all()) if remainder_ids else {}
    out = {}
    for event_id, count, cause_id, cause_name in events:
        found = overrides.get(event_id)
        if not found:
            out[event_id] = [(cause_id, cause_name, count or 0)]
            continue
        parts, moved = {}, 0
        for animal_id, (cid, name) in found.items():
            head = 1 if animal_id is not None else max((count or 0) - linked.get(event_id, 0), 0)
            moved += head
            parts[(cid, name)] = parts.get((cid, name), 0) + head
        left = (count or 0) - moved
        if left > 0:
            parts[(cause_id, cause_name)] = parts.get((cause_id, cause_name), 0) + left
        out[event_id] = [(cid, name, head) for (cid, name), head in parts.items() if head]
    return out
