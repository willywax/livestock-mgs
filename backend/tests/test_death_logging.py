"""Death logging contract, through public routes and existing projections."""
from datetime import date, datetime, timedelta, timezone
import pytest
from sqlalchemy import select, func
from conftest import FARM_ID, auth, category_id, make_daily_log, make_location, post_event, stock_count
from models import Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalIdentifierType, AnimalSex, AnimalStatus, Event, EventAnimalLink, EventType, SpeciesType
from services.herd_opening import eat_today

pytestmark = pytest.mark.asyncio
DAY = date(2026, 1, 2)


async def setup(db, species=SpeciesType.CATTLE, status=AnimalStatus.ACTIVE, location=FARM_ID, tag='DEATH-001'):
    cat = await category_id(db, species)
    animal = Animal(tag_number=tag, species=species, category_id=cat, location_id=location,
        sex=AnimalSex.FEMALE, status=status, acquisition_type=AnimalAcquisitionType.BOUGHT,
        acquisition_date=date(2024, 1, 1))
    db.add(animal)
    await db.commit()
    log = await make_daily_log(db, FARM_ID, DAY)
    return animal, log, dict(event_type='death', species=species.value, category_id=cat,
                            count=1, animal_tags=tag, death_type='ACCIDENT', cause_of_death='Logged detail')


@pytest.mark.parametrize('kind,extra', [
    ('SUDDEN', {'last_seen_healthy': '2026-01-01'}), ('ILLNESS', {'sick_since': '2026-01-02'}),
    ('PREDATOR', {'predator': 'Hyena'}), ('ACCIDENT', {}), ('BIRTH_RELATED', {}),
    ('SLAUGHTER', {'slaughter_reason': 'Planned cull'})])
async def test_types_roundtrip_sync_and_cause(client, db_session, kind, extra):
    animal, log, body = await setup(db_session)
    before = datetime.now(timezone.utc)
    r = await post_event(client, log, **{**body, 'death_type': kind, 'logged_at': '1900-01-01T00:00:00Z', **extra})
    assert r.status_code == 200, r.text
    result = r.json()
    assert result['death_type'] == kind
    stamp = datetime.fromisoformat(result['logged_at'].replace('Z', '+00:00'))
    assert stamp.replace(tzinfo=timezone.utc) >= before
    assert all(result[k] == v for k, v in extra.items())
    assert await stock_count(db_session, FARM_ID, animal.species, animal.category_id) == 49
    detail = (await client.get(f'/api/animals/{animal.id}', headers=auth('viewer'))).json()
    assert detail['status'] == 'dead' and detail['death_cause'] == 'Logged detail'
    listed = (await client.get('/api/animals?status=dead', headers=auth('viewer'))).json()
    assert listed[0]['death_cause'] == 'Logged detail'
    events = (await client.get(f'/api/daily-logs/{log}', headers=auth('viewer'))).json()['events']
    assert events[0]['animal_label'] == animal.tag_number
    assert events[0]['death_type'] == kind


@pytest.mark.parametrize('changes', [
    {'death_type': None}, {'death_type': 'INVALID'}, {'death_type': 'SUDDEN'},
    {'death_type': 'ILLNESS'}, {'death_type': 'ILLNESS', 'sick_since': '2026-01-03'},
    {'death_type': 'SLAUGHTER'}, {'death_type': 'SLAUGHTER', 'slaughter_reason': '  '},
    {'death_type': 'SUDDEN', 'last_seen_healthy': '2026-01-03'},
    {'animal_tags': ''}, {'animal_tags': 'UNKNOWN'}, {'count': 2}, {'count': 0},
])
async def test_invalid_death_is_plain_422_and_no_stock_change(client, db_session, changes):
    animal, log, body = await setup(db_session)
    r = await post_event(client, log, **{**body, **changes})
    assert r.status_code == 422 and isinstance(r.json()['detail'], str), r.text
    assert await db_session.scalar(select(func.count(Event.id))) == 0
    assert await stock_count(db_session, FARM_ID, animal.species, animal.category_id) == 50


@pytest.mark.parametrize('species', list(SpeciesType))
async def test_no_tag_rejected_every_species(client, db_session, species):
    _, log, body = await setup(db_session, species)
    r = await post_event(client, log, **{**body, 'animal_tags': None})
    assert r.status_code == 422


@pytest.mark.parametrize('status', [AnimalStatus.DEAD, AnimalStatus.SOLD, AnimalStatus.MISSING])
async def test_ineligible_status(client, db_session, status):
    _, log, body = await setup(db_session, status=status)
    assert (await post_event(client, log, **body)).status_code == 422


async def test_wrong_farm_species_future_and_alias(client, db_session):
    animal, log, body = await setup(db_session)
    other = await make_location(db_session, 'Other')
    other_log = await make_daily_log(db_session, other, DAY)
    assert (await post_event(client, other_log, **body)).status_code == 422
    assert (await post_event(client, log, **{**body, 'species': 'goat'})).status_code == 422
    future = await make_daily_log(db_session, FARM_ID, eat_today() + timedelta(days=1))
    assert (await post_event(client, future, **body)).status_code == 422
    db_session.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.EID,
                                   id_value='000000000000123', is_active=True))
    await db_session.commit()
    response = await post_event(client, log, **{**body, 'animal_tags': '000000000000123'})
    assert response.status_code == 200, response.text
    assert response.json()['animal_tags'] == animal.tag_number


async def test_batch_duplicates_rejected_and_valid_batch(client, db_session):
    animal, _, body = await setup(db_session)
    url = '/api/daily-logs'
    batch = dict(location_id=FARM_ID, log_date='2026-01-03', events=[body, body])
    r = await client.post(url, headers=auth('admin'), json=batch)
    assert r.status_code == 422
    await db_session.rollback()
    batch['events'] = [body]
    r = await client.post(url, headers=auth('admin'), json=batch)
    assert r.status_code == 200, r.text
    assert r.json()['events'][0]['logged_at']


async def test_edit_preserves_timestamp_and_rejects_invalid_date(client, db_session):
    _, log, body = await setup(db_session)
    created = (await post_event(client, log, **body)).json()
    eid = created['id']
    edited = await client.put(f'/api/events/{eid}', headers=auth('admin'), json={'notes': 'Verified'})
    assert edited.status_code == 200, edited.text
    assert edited.json()['logged_at'] == created['logged_at']
    assert (await client.put(f'/api/events/{eid}', headers=auth('admin'), json={'animal_tags': ''})).status_code == 422
    future = (eat_today() + timedelta(days=1)).isoformat()
    assert (await client.put(f'/api/daily-logs/{log}', headers=auth('admin'), json={'log_date': future})).status_code == 422
    assert (await post_event(client, log, **body)).status_code == 422


async def test_legacy_untagged_readable(client, db_session):
    _, log, body = await setup(db_session)
    legacy = Event(daily_log_id=log, event_type=EventType.DEATH, species=SpeciesType.CATTLE,
                   category_id=body['category_id'], count=3, animal_tags='UNRESOLVED', cause_of_death='Old cause')
    db_session.add(legacy)
    await db_session.commit()
    for url in (f'/api/daily-logs/{log}', '/api/daily-logs'):
        r = await client.get(url, headers=auth('viewer'))
        assert r.status_code == 200
        row = (r.json()[0] if isinstance(r.json(), list) else r.json())['events'][0]
        assert row['animal_label'] == 'untagged' and row['death_type'] is None


@pytest.mark.parametrize('method', ['post', 'put'])
async def test_register_paths_require_details_and_show_cause(client, db_session, method):
    animal, _, _ = await setup(db_session)
    url = f'/api/animals/{animal.id}' + ('/death' if method == 'post' else '')
    call = getattr(client, method)
    data = {'status': 'dead'} if method == 'put' else {}
    r = await call(url, headers=auth('admin'), json=data)
    assert r.status_code == 422
    data.update(death_date=DAY.isoformat(), death_type='SLAUGHTER', slaughter_reason='Cull', cause_of_death='Injury')
    r = await call(url, headers=auth('admin'), json=data)
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'dead' and r.json()['death_cause'] == 'Injury'
    assert await db_session.scalar(select(func.count(EventAnimalLink.id))) == 1
