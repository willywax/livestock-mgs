"""One death validator for individual, batch and register writes. Never commits."""
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select
from models import Animal, AnimalStatus, DailyLog, Event, EventAnimalLink, EventType, UserRole
from schemas import EventCreate
from schemas.death_logging import DeathFields
from services.animal_sync import _split_tags, _sync_animals_from_event
from services.herd_opening import eat_today
from services.mortality import _validate_death_cause
from services.stock import apply_event_to_stock, check_stock_availability

DEATH_TYPES = {'SUDDEN', 'ILLNESS', 'PREDATOR', 'ACCIDENT', 'BIRTH_RELATED', 'SLAUGHTER'}
DEATH_FIELDS = tuple(DeathFields.model_fields)


def invalid(message):
    raise HTTPException(status_code=422, detail=message)


async def validate_death(db, data, location_id, death_date, *, existing_id=None, used=None):
    from services.tag_search import tag_match
    if data.event_type != EventType.DEATH:
        return []
    if death_date is None:
        invalid('Death date is required.')
    if death_date > eat_today():
        invalid('Death date cannot be in the future.')
    tags = _split_tags(data.animal_tags)
    if not tags:
        invalid('Select an animal tag. Count-only deaths are not allowed.')
    if data.death_type not in DEATH_TYPES:
        invalid('Select how the animal died.')
    if data.death_type == 'SUDDEN' and not data.last_seen_healthy:
        invalid('Last seen healthy is required for a sudden death.')
    if data.last_seen_healthy and data.last_seen_healthy > death_date:
        invalid('Last seen healthy cannot be after the death date.')
    if data.death_type == 'ILLNESS' and not data.sick_since:
        invalid('Sick since is required for an illness death.')
    if data.sick_since and data.sick_since > death_date:
        invalid('Sick since cannot be after the death date.')
    if data.death_type == 'SLAUGHTER' and not (data.slaughter_reason or '').strip():
        invalid('A slaughter reason is required.')
    animals = []
    linked_ids = set((await db.scalars(select(EventAnimalLink.animal_id).where(
        EventAnimalLink.event_id == existing_id, EventAnimalLink.role == 'subject',
        EventAnimalLink.is_active.is_(True)))).all()) if existing_id else set()
    for tag in tags:
        matches = await tag_match(db, tag, [Animal.location_id == location_id, Animal.species == data.species])
        if len(matches) != 1:
            invalid(f'Tag {tag}: select one registered animal in this farm and species.')
        animal = (await db.scalars(select(Animal).where(Animal.id == next(iter(matches)))
                  .with_for_update().execution_options(populate_existing=True))).one()
        # An edit may keep the animal already killed by this same event.
        if animal.status != AnimalStatus.ACTIVE and not (animal.status == AnimalStatus.DEAD and animal.id in linked_ids):
            invalid(f'Tag {tag}: animal must be alive.')
        if animal.id in {a.id for a in animals} or (used is not None and animal.id in used):
            invalid(f'Tag {tag}: animal is already included in this death batch.')
        if data.category_id != animal.category_id:
            invalid(f'Tag {tag}: category must match the animal.')
        animals.append(animal)
    if data.count != len(animals):
        invalid('Death count must equal the number of selected animals.')
    try:
        await _validate_death_cause(db, data.event_type, data.cause_of_death_id,
            existing_id=(await db.get(Event, existing_id)).cause_of_death_id if existing_id else None)
    except HTTPException as exc:
        invalid(exc.detail)
    data.animal_tags = ', '.join(a.tag_number for a in animals)
    data.is_stock_event = True
    if used is not None:
        used.update(a.id for a in animals)
    return animals


def death_values(data):
    return {name: getattr(data, name, None) for name in DEATH_FIELDS}


async def death_response(db, event):
    values = death_values(event)
    values['logged_at'] = event.logged_at
    if event.event_type == EventType.DEATH:
        linked = await db.scalar(select(EventAnimalLink.id).where(
            EventAnimalLink.event_id == event.id, EventAnimalLink.role == 'subject',
            EventAnimalLink.is_active.is_(True)).limit(1))
        values['animal_label'] = event.animal_tags if linked else 'untagged'
    return values


async def save_animal_death(db, animal, data, user):
    payload = EventCreate(event_type=EventType.DEATH, species=animal.species,
        category_id=animal.category_id, count=1, animal_tags=animal.tag_number,
        cause_of_death=data.cause_of_death, cause_of_death_id=data.cause_of_death_id,
        notes=data.notes, **death_values(data))
    await validate_death(db, payload, animal.location_id, data.death_date)
    log = await db.scalar(select(DailyLog).where(DailyLog.location_id == animal.location_id,
                                                DailyLog.log_date == data.death_date))
    if log and log.is_locked and user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail='This daily log is locked.')
    if log is None:
        log = DailyLog(location_id=animal.location_id, log_date=data.death_date, created_by=user.id)
        db.add(log)
        await db.flush()
    allowed, message = await check_stock_availability(db, animal.location_id, payload, user.role == UserRole.ADMIN)
    if not allowed:
        invalid(message)
    event = Event(daily_log_id=log.id, created_by=user.id, logged_at=datetime.now(timezone.utc), **payload.model_dump())
    db.add(event)
    await db.flush()
    await apply_event_to_stock(db, log.location_id, payload)
    await _sync_animals_from_event(db, event, log, user, transactional=True)
    from services.death_reviews import sync_pending_reviews
    await sync_pending_reviews(db, event, user.id)
    from services.mortality_alerts import check_sudden_clusters
    await check_sudden_clusters(db, event)
    log.has_events = True
    return event
