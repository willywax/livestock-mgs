from datetime import date, timedelta

import pytest
from sqlalchemy import select, func

from conftest import FARM_ID, auth, category_id, make_daily_log, make_location
from models import (Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalIdentifierType,
                    AnimalSex, AnimalStatus, ReproductiveCycle, SpeciesType, Event, StockLevel)

pytestmark = pytest.mark.asyncio


async def dam(db, **extra):
    values = dict(tag_number='DAM', species=SpeciesType.CATTLE, location_id=FARM_ID,
        category_id=await category_id(db, SpeciesType.CATTLE), sex=AnimalSex.FEMALE,
        acquisition_type=AnimalAcquisitionType.BOUGHT, acquisition_date=date(2020, 1, 1))
    values.update(extra)
    animal = Animal(**values)
    db.add(animal)
    await db.commit()
    return animal


def payload(**extra):
    return dict(dam_tag='DAM', species='cattle', location_id=FARM_ID, birth_date='2026-11-01',
                offspring=[dict(outcome='LIVE', tag='CALF', sex='female')], **extra)


async def post(client, body):
    return await client.post('/api/births', json=body, headers=auth('admin'))


@pytest.mark.parametrize('failure', ['missing', 'male', 'dead', 'farm', 'species'])
async def test_invalid_dam(client, db_session, failure):
    fields = {}
    if failure == 'male': fields['sex'] = AnimalSex.MALE
    if failure == 'dead': fields['status'] = AnimalStatus.DEAD
    if failure == 'farm': fields['location_id'] = await make_location(db_session, 'Elsewhere')
    if failure == 'species': fields['species'] = SpeciesType.GOAT
    await dam(db_session, **fields)
    body = payload()
    if failure == 'missing': body['dam_tag'] = ''
    response = await post(client, body)
    assert response.status_code == 422, response.text
    assert isinstance(response.json()['detail'], str)
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 0


@pytest.mark.parametrize('species', ['cattle', 'sheep', 'goat'])
async def test_count_only_rejected(client, db_session, species):
    await dam(db_session, species=SpeciesType(species))
    body = payload(); body.update(species=species, offspring=None)
    assert (await post(client, body)).status_code == 422


async def test_tag_required_and_duplicate_active_identifier(client, db_session):
    mother = await dam(db_session)
    body = payload(); body['offspring'][0]['tag'] = ''
    assert (await post(client, body)).status_code == 422
    db_session.add(AnimalIdentifier(animal_id=mother.id, id_type=AnimalIdentifierType.OTHER, id_value='C-ALF'))
    await db_session.commit()
    assert (await post(client, payload())).status_code == 422


async def test_twins_temp_stillbirth_dam_fields_and_retag(client, db_session):
    mother = await dam(db_session)
    body = payload()
    body['offspring'] = [dict(outcome='LIVE', temp=True, sex='male'),
                         dict(outcome='LIVE', tag='CALF', sex='female'),
                         dict(outcome='STILLBIRTH', sex='female')]
    response = await post(client, body)
    assert response.status_code == 200, response.text
    rows = response.json()['offspring']
    assert rows[0]['tag'].startswith('TEMP-TES-20261101-')
    assert rows[2]['animal_id'] is None
    assert await db_session.scalar(select(func.count(Animal.id))) == 3
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 1
    await db_session.refresh(mother)
    assert mother.last_calving_date == date(2026, 11, 1)
    assert mother.lifetime_calvings == 1
    calf = await db_session.get(Animal, rows[0]['animal_id'])
    assert (calf.dam_id, calf.birth_farm_id, calf.birth_date) == (mother.id, FARM_ID, date(2026, 11, 1))
    response = await client.post(f'/api/animals/{calf.id}/replace-tag', json={'new_tag_number':'REAL'}, headers=auth('admin'))
    assert response.status_code == 200, response.text
    old = await db_session.scalar(select(AnimalIdentifier).where(AnimalIdentifier.animal_id == calf.id,
                                                                AnimalIdentifier.id_value == rows[0]['tag']))
    assert not old.is_active


async def test_daily_birth_atomic_and_idempotent(client, db_session):
    await dam(db_session)
    log_id = await make_daily_log(db_session, FARM_ID, date(2026, 11, 1))
    body = dict(event_type='birth', species='cattle', mother_tag='DAM', count=99,
                offspring=[dict(outcome='LIVE', temp=True, sex='female')])
    response = await client.post(f'/api/daily-logs/{log_id}/events', json=body, headers=auth('admin'))
    assert response.status_code == 200, response.text
    event = response.json()
    assert event['count'] == 1
    response = await client.put(f"/api/events/{event['id']}", json={'notes':'Edited'}, headers=auth('admin'))
    assert response.status_code == 200, response.text
    assert await db_session.scalar(select(func.count(Animal.id))) == 2
    invalid = dict(body, offspring=[dict(outcome='LIVE', tag='', sex='female')])
    response = await client.post(f'/api/daily-logs/{log_id}/events', json=invalid, headers=auth('admin'))
    assert response.status_code == 422


async def test_stillbirth_alone_and_interval(client, db_session):
    mother = await dam(db_session, last_calving_date=date(2025, 11, 1))
    body = payload(); body['offspring'] = [dict(outcome='STILLBIRTH', sex='male')]
    result = await post(client, body)
    assert result.status_code == 200, result.text
    assert result.json()['calving_interval_days'] is None  # ignore unverified stored baseline
    assert await db_session.scalar(select(func.count(Animal.id))) == 1
    await db_session.refresh(mother)
    assert mother.lifetime_calvings == 1 and mother.last_calving_date == date(2026, 11, 1)


async def test_ambiguous_dam_lists_candidates(client, db_session):
    first = await dam(db_session)
    second = await dam(db_session, tag_number='OTHER')
    for animal in [first, second]:
        db_session.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.OTHER, id_value='VISUAL'))
    await db_session.commit()
    body = payload(); body['dam_tag'] = 'VISUAL'
    response = await post(client, body)
    assert response.status_code == 422
    assert 'DAM' in response.json()['detail'] and 'OTHER' in response.json()['detail']


@pytest.mark.parametrize('path', ['register', 'cycle', 'standalone', 'daily', 'import'])
async def test_no_path_bypasses_birth_validation(client, db_session, path):
    mother = await dam(db_session)
    if path == 'register':
        response = await client.post('/api/animals', headers=auth('admin'), json=dict(tag_number='NEW',
            species='cattle', category_id=mother.category_id, location_id=FARM_ID, sex='female',
            acquisition_type='born', acquisition_date='2026-11-01'))
    elif path == 'cycle':
        response = await client.post('/api/reproductive-cycles', headers=auth('admin'),
            json=dict(animal_id=mother.id, actual_calving_date='2026-11-01'))
    elif path == 'standalone':
        response = await client.post(f'/api/animals/{mother.id}/reproductive-events', headers=auth('admin'),
            json=dict(event_type='calving', event_date='2026-11-01', offspring_count=2))
    elif path == 'daily':
        response = await client.post('/api/daily-logs', headers=auth('admin'), json=dict(location_id=FARM_ID,
            log_date='2026-11-01', events=[dict(event_type='birth', species='cattle', mother_tag='DAM', count=2)]))
    else:
        content = b'tag_number,species,category,location,sex,acquisition_type,acquisition_date\nNEW,cattle,Ndama Jike,Test Farm,female,born,2026-11-01\n'
        response = await client.post('/api/animals/bulk-import', headers=auth('admin'),
            files={'file': ('birth.csv', content, 'text/csv')})
    assert response.status_code == 422, response.text
    assert isinstance(response.json()['detail'], str)
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(Animal.id))) == 1
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 0
    assert await db_session.scalar(select(func.count(Event.id))) == 0


async def test_to_tag_boundaries_and_config(client, db_session, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from routers import births
    mother = await dam(db_session)
    today = datetime.now(ZoneInfo('Africa/Nairobi')).date()
    children = []
    for age in [29, 30, 45, 46]:
        body = payload(); body['birth_date'] = (today - timedelta(days=age)).isoformat()
        body['offspring'] = [dict(outcome='LIVE', temp=True, sex='female')]
        response = await post(client, body)
        assert response.status_code == 200, response.text
        children.append(response.json()['offspring'][0]['animal_id'])
    result = (await client.get('/api/animals/to-tag', headers=auth('viewer'))).json()
    assert {r['age_days']: r['urgency'] for r in result['items']} == {29:'normal', 30:'amber', 45:'amber', 46:'red'}
    assert all(r['dam_id'] == mother.id and r['farm'] == 'Test Farm' for r in result['items'])
    monkeypatch.setattr(births, 'TEMP_TAG_MAX_DAYS', 40)
    result = (await client.get('/api/animals/to-tag', headers=auth('viewer'))).json()
    assert next(r for r in result['items'] if r['age_days'] == 45)['urgency'] == 'red'
    db_session.add(AnimalIdentifier(animal_id=children[0], id_type=AnimalIdentifierType.EID, id_value='901020000131504'))
    await db_session.commit()
    result = (await client.get('/api/animals/to-tag', headers=auth('viewer'))).json()
    assert children[0] not in [r['id'] for r in result['items']]


async def test_standalone_dam_must_match_url(client, db_session):
    first = await dam(db_session)
    await dam(db_session, tag_number='SECOND')
    response = await client.post(f'/api/animals/{first.id}/reproductive-events', headers=auth('admin'),
        json=dict(event_type='calving', event_date='2026-11-01', dam_tag='SECOND',
                  offspring=[dict(outcome='LIVE', temp=True, sex='female')]))
    assert response.status_code == 422, response.text
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(Animal.id))) == 2
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 0


async def test_csv_twins_share_one_cycle(client, db_session):
    mother = await dam(db_session)
    content = ('tag_number,species,category,location,sex,acquisition_type,acquisition_date,mother_tag,temp,outcome\n'
        'TWIN-1,cattle,Ndama Jike,Test Farm,female,born,2026-11-01,DAM,false,LIVE\n'
        ',cattle,Ndama Dume,Test Farm,male,born,2026-11-01,DAM,true,LIVE\n')
    response = await client.post('/api/animals/bulk-import', headers=auth('admin'),
        files={'file': ('twins.csv', content.encode(), 'text/csv')})
    assert response.status_code == 200, response.text
    assert response.json()['created'] == 2 and not response.json()['errors']
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 1
    assert await db_session.scalar(select(func.count(Animal.id))) == 3
    await db_session.refresh(mother)
    assert mother.lifetime_calvings == 1
