"""Validated birth writes. Callers own the transaction; no best-effort saves."""
import os
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func, select, text

from models import (Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalIdentifierType,
                    AnimalSex, AnimalStatus, CalvingOutcome, Category, EventAnimalLink,
                    Location, ReproductiveCycle, ReproductiveCycleStatus, SpeciesType)
from services.animal_sync import _generate_temp_tag
from services.tag_search import normalize_tag, normalized_tag_sql, tag_match

TEMP_TAG_MAX_DAYS = int(os.environ.get("TEMP_TAG_MAX_DAYS", "45"))


def invalid(message):
    raise HTTPException(422, message)


async def tag_write_lock(db):
    if db.bind.dialect.name == 'postgresql':
        await db.execute(text('SELECT pg_advisory_xact_lock(736205)'))


async def check_real_tag(db, tag, exclude_id=None):
    value = normalize_tag(tag or '')
    if not value or value.startswith('TEMP') or value in {'NEW', 'UNTAGGED'} or ',' in value or len(tag) > 100:
        invalid('Enter a real offspring tag or choose Not tagged yet.')
    animals = select(Animal.id).where(normalized_tag_sql(Animal.tag_number) == value,
                                      Animal.status == AnimalStatus.ACTIVE)
    identifiers = select(AnimalIdentifier.animal_id).where(
        normalized_tag_sql(AnimalIdentifier.id_value) == value, AnimalIdentifier.is_active.is_(True))
    if exclude_id is not None:
        animals = animals.where(Animal.id != exclude_id)
        identifiers = identifiers.where(AnimalIdentifier.animal_id != exclude_id)
    if await db.scalar(animals.limit(1)) or await db.scalar(identifiers.limit(1)):
        invalid(f'Tag {tag} is already in use by an active animal or identifier.')


async def validate_birth(db, dam_tag, species, location_id, birth_date, offspring, cycle=None):
    if not dam_tag or not dam_tag.strip():
        invalid('Dam tag is required.')
    if birth_date is None:
        invalid('Birth date is required.')
    matches = await tag_match(db, dam_tag, [Animal.sex == AnimalSex.FEMALE,
        Animal.status == AnimalStatus.ACTIVE, Animal.species == species, Animal.location_id == location_id])
    if not matches:
        invalid('Dam must be female, alive, the same species and registered at the birth farm.')
    if len(matches) > 1:
        animals = (await db.execute(select(Animal).where(Animal.id.in_(matches)).order_by(Animal.id))).scalars().all()
        invalid('Dam tag matches several animals: ' + ', '.join(f'{a.tag_number} (#{a.id})' for a in animals) + '. Use a unique tag.')
    dam = (await db.execute(select(Animal).where(Animal.id == next(iter(matches))).with_for_update())).scalar_one()
    if cycle and cycle.animal_id != dam.id:
        invalid('The selected dam does not own this cycle.')
    if not offspring or not isinstance(offspring, list):
        invalid('Add each offspring. Count-only births are not allowed.')
    if len(offspring) > 50:
        invalid('A birth cannot contain more than 50 offspring.')
    existing = cycle.offspring or [] if cycle else []
    rows, seen = [], set()
    for index, raw in enumerate(offspring):
        if not isinstance(raw, dict):
            invalid(f'Offspring {index + 1}: enter tag, outcome and sex.')
        outcome = str(raw.get('outcome') or '').upper()
        if outcome not in {'LIVE', 'STILLBIRTH'}:
            invalid(f'Offspring {index + 1}: choose LIVE or STILLBIRTH.')
        sex = raw.get('sex')
        if sex not in {'male', 'female'}:
            invalid(f'Offspring {index + 1}: choose male or female.')
        temp = raw.get('temp') is True
        tag = str(raw.get('tag') or '').strip()
        old = existing[index] if index < len(existing) else {}
        animal_id = old.get('animal_id') if (temp and old.get('temp') or tag and tag == old.get('tag')) else None
        if outcome == 'LIVE':
            if not temp:
                await check_real_tag(db, tag, animal_id)
                key = normalize_tag(tag)
                if key in seen:
                    invalid(f'Offspring {index + 1}: duplicate tag {tag}.')
                seen.add(key)
            elif tag and not old.get('temp'):
                invalid(f'Offspring {index + 1}: enter a tag or select Not tagged yet, not both.')
        elif animal_id:
            invalid('A registered live offspring cannot be changed to stillbirth.')
        rows.append(dict(outcome=outcome, sex=sex, temp=temp if outcome == 'LIVE' else False,
                         tag=old.get('tag', tag) if animal_id else tag, animal_id=animal_id,
                         **({'category_id': old['category_id']} if animal_id and 'category_id' in old else {})))
    retained = {r['animal_id'] for r in rows if r['animal_id']}
    if any(r.get('animal_id') and r['animal_id'] not in retained for r in existing):
        invalid('Existing live offspring cannot be removed or retagged here. Use the animal register.')
    return dam, rows


async def save_birth(db, *, dam_tag, species, location_id, birth_date, offspring, user_id,
                     cycle=None, event_id=None, append=False):
    await tag_write_lock(db)
    # Find the existing birth before validation so repeated saves reuse its animals.
    if cycle is None and event_id:
        cycle = await db.scalar(select(ReproductiveCycle).where(ReproductiveCycle.birth_event_id == event_id))
    dam, rows = await validate_birth(db, dam_tag, species, location_id, birth_date, offspring, cycle)
    if cycle is None:
        cycle = await db.scalar(select(ReproductiveCycle).where(
            ReproductiveCycle.animal_id == dam.id, ReproductiveCycle.actual_calving_date == birth_date,
            ReproductiveCycle.calving_outcome != CalvingOutcome.ABORTION))
        if cycle and cycle.offspring:
            if not append:
                invalid('A birth is already recorded for this dam on this date. Edit that birth to add a twin.')
            rows = list(cycle.offspring) + rows
        if cycle is None:
            cycle = await db.scalar(select(ReproductiveCycle).where(
                ReproductiveCycle.animal_id == dam.id, ReproductiveCycle.actual_calving_date.is_(None)
            ).order_by(ReproductiveCycle.cycle_number.desc()).limit(1))
        if cycle is None:
            number = await db.scalar(select(func.max(ReproductiveCycle.cycle_number)).where(ReproductiveCycle.animal_id == dam.id))
            cycle = ReproductiveCycle(animal_id=dam.id, cycle_number=(number or 0) + 1, created_by=user_id)
            db.add(cycle)
            await db.flush()
    if cycle.service_date and birth_date < cycle.service_date:
        invalid('Birth date cannot be before the service date.')
    duplicate = await db.scalar(select(ReproductiveCycle.id).where(
        ReproductiveCycle.animal_id == dam.id, ReproductiveCycle.actual_calving_date == birth_date,
        ReproductiveCycle.id != cycle.id, ReproductiveCycle.calving_outcome != CalvingOutcome.ABORTION))
    if duplicate:
        invalid('A birth already exists for this dam and date. Add twins to that birth.')
    if cycle.birth_event_id and cycle.actual_calving_date != birth_date:
        invalid('Change the date through the original daily-log birth record.')
    baseline_date = dam.last_calving_date
    location = await db.get(Location, location_id)
    if not location:
        invalid('Birth farm does not exist.')
    for row in rows:
        if row['outcome'] != 'LIVE':
            continue
        if row.get('animal_id'):
            child = await db.get(Animal, row['animal_id'])
            child.birth_date = birth_date
            child.acquisition_date = birth_date
            if child.sex.value != row['sex']:
                invalid('Correct a registered offspring sex through the animal register.')
            continue
        tag = await _generate_temp_tag(location.name, birth_date, db) if row['temp'] else row['tag']
        category_name = ('Ndama' if species == SpeciesType.CATTLE else 'Vichinda') + (' Dume' if row['sex'] == 'male' else ' Jike')
        category = await db.scalar(select(Category).where(Category.species == species, Category.name_sw == category_name))
        if category is None:
            invalid(f'Configure the {category_name} offspring category for this species.')
        animal = Animal(tag_number=tag, species=species, sex=AnimalSex(row['sex']), category_id=category.id,
                        location_id=location_id, birth_farm_id=location_id, dam_id=dam.id, mother_tag=dam.tag_number,
                        birth_cycle_id=cycle.id, birth_date=birth_date, acquisition_date=birth_date,
                        acquisition_type=AnimalAcquisitionType.BORN, is_temp_tag=row['temp'], created_by=user_id)
        db.add(animal)
        await db.flush()
        db.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.VISUAL_TAG,
                               id_value=tag, is_active=True, created_by=user_id))
        row.update(tag=tag, animal_id=animal.id, category_id=category.id)
    cycle.offspring = rows
    cycle.actual_calving_date = birth_date
    cycle.birth_farm_id = location_id
    if event_id:
        cycle.birth_event_id = event_id
    live = [r for r in rows if r['outcome'] == 'LIVE']
    cycle.calving_outcome = CalvingOutcome.LIVE_CALF if live else CalvingOutcome.STILLBIRTH
    cycle.status = ReproductiveCycleStatus.CALVED
    cycle.calf_animal_id = live[0]['animal_id'] if live else None
    cycle.calf_sex = AnimalSex(rows[0]['sex'])
    await db.flush()
    cycles = (await db.execute(select(ReproductiveCycle).where(
        ReproductiveCycle.animal_id == dam.id, ReproductiveCycle.actual_calving_date.isnot(None),
        ReproductiveCycle.calving_outcome != CalvingOutcome.ABORTION
    ).order_by(ReproductiveCycle.actual_calving_date, ReproductiveCycle.id))).scalars().all()
    previous = baseline_date if baseline_date and cycles and baseline_date < cycles[0].actual_calving_date else None
    for item in cycles:
        item.calving_interval_days = (item.actual_calving_date - previous).days if previous else None
        item.days_to_service = (item.service_date - previous).days if item.service_date and previous else None
        previous = item.actual_calving_date
    dam.last_calving_date = previous
    dam.lifetime_calvings = len(cycles)
    from services.reproduction import _sync_cycle_calving_status
    await _sync_cycle_calving_status(db, cycle)
    dam.last_calving_date = previous
    from services.transitions import _maybe_first_calving_transition
    await _maybe_first_calving_transition(db, dam.id, user_id)
    if event_id:
        for animal_id, role, tag in [(dam.id, 'mother', dam.tag_number)] + [(r['animal_id'], 'offspring', r['tag']) for r in live]:
            link = await db.scalar(select(EventAnimalLink).where(EventAnimalLink.event_id == event_id,
                EventAnimalLink.animal_id == animal_id, EventAnimalLink.role == role))
            if not link:
                db.add(EventAnimalLink(event_id=event_id, animal_id=animal_id, role=role, tag_at_link=tag, is_active=True))
    await db.flush()
    return cycle


async def save_daily_birth(db, event, log, user_id, data=None):
    source = data or event
    cycle = await save_birth(db, dam_tag=source.mother_tag, species=source.species,
        location_id=log.location_id, birth_date=log.log_date, offspring=source.offspring,
        user_id=user_id, event_id=event.id)
    dam = await db.get(Animal, cycle.animal_id)
    event.mother_tag = dam.tag_number
    event.offspring = cycle.offspring
    event.offspring_tags = ', '.join(r['tag'] for r in cycle.offspring if r['outcome'] == 'LIVE')
    event.count = sum(r['outcome'] == 'LIVE' for r in cycle.offspring)
    event.is_stock_event = event.count > 0
    if data is not None:
        data.count, data.offspring, data.is_stock_event = event.count, event.offspring, event.is_stock_event
    return cycle


async def retag_temporary(db, animal, new_tag, user_id):
    await tag_write_lock(db)
    await check_real_tag(db, new_tag, animal.id)
    old_tag = animal.tag_number
    identifiers = (await db.execute(select(AnimalIdentifier).where(
        AnimalIdentifier.animal_id == animal.id, AnimalIdentifier.id_value == old_tag))).scalars().all()
    if not identifiers:
        db.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.VISUAL_TAG,
                               id_value=old_tag, is_active=False, created_by=user_id))
    for identifier in identifiers:
        identifier.is_active = False
    real = await db.scalar(select(AnimalIdentifier).where(AnimalIdentifier.animal_id == animal.id,
        AnimalIdentifier.id_type == AnimalIdentifierType.VISUAL_TAG, AnimalIdentifier.id_value == new_tag))
    if real:
        real.is_active = True
    else:
        db.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.VISUAL_TAG,
                               id_value=new_tag, is_active=True, created_by=user_id))
    animal.tag_number = new_tag
    animal.is_temp_tag = False
