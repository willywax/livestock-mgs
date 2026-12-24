"""Sudden-death cluster alerts (decision 0021): trigger, no duplicates, nightly scan, acknowledge."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from conftest import FARM_ID, auth, category_id, make_daily_log, make_location, make_stock, post_event
from models import Animal, AnimalAcquisitionType, AnimalSex, AnimalStatus, MortalityAlert, SpeciesType
from services.mortality_alerts import scan_recent

pytestmark = pytest.mark.asyncio
DAY = date(2026, 3, 10)


async def animal(db, tag, species=SpeciesType.CATTLE, location=FARM_ID):
    row = Animal(tag_number=tag, species=species, category_id=await category_id(db, species), location_id=location,
                 sex=AnimalSex.FEMALE, status=AnimalStatus.ACTIVE, birth_date=date(2020, 1, 1),
                 acquisition_type=AnimalAcquisitionType.BOUGHT, acquisition_date=date(2020, 1, 1))
    db.add(row)
    await db.commit()
    return row


async def die(client, db, tag, day, death_type='SUDDEN', species=SpeciesType.CATTLE, location=FARM_ID):
    beast = await animal(db, tag, species, location)
    log = await make_daily_log(db, location, day)
    extra = {'last_seen_healthy': day.isoformat()} if death_type == 'SUDDEN' else {'predator': 'Hyena'}
    r = await post_event(client, log, event_type='death', species=species.value, category_id=beast.category_id,
                         count=1, animal_tags=tag, death_type=death_type, **extra)
    assert r.status_code == 200, r.text
    return r.json()['id']


async def alerts(db):
    return (await db.scalars(select(MortalityAlert).order_by(MortalityAlert.id)
                             .execution_options(populate_existing=True))).all()


async def test_two_sudden_deaths_within_7_days_open_one_alert(client, db_session):
    first = await die(client, db_session, 'S-1', DAY)
    assert await alerts(db_session) == []
    second = await die(client, db_session, 'S-2', DAY + timedelta(days=6))
    [alert] = await alerts(db_session)
    assert alert.status == 'OPEN' and alert.head == 2 and alert.event_ids == sorted([first, second])
    assert (alert.window_start, alert.window_end, alert.species) == (DAY, DAY + timedelta(days=6), 'cattle')


@pytest.mark.parametrize('gap', [7, 8])
async def test_no_alert_when_deaths_span_8_days(client, db_session, gap):
    await die(client, db_session, 'S-1', DAY)
    await die(client, db_session, 'S-2', DAY + timedelta(days=gap))
    assert await alerts(db_session) == []


async def test_no_alert_across_species_or_farms_or_other_types(client, db_session):
    await die(client, db_session, 'S-1', DAY)
    sheep_cat = await category_id(db_session, SpeciesType.SHEEP)
    await make_stock(db_session, FARM_ID, SpeciesType.SHEEP, sheep_cat, 10)
    await die(client, db_session, 'SH-1', DAY + timedelta(days=1), species=SpeciesType.SHEEP)
    other = await make_location(db_session, 'Other farm')
    await make_stock(db_session, other, SpeciesType.CATTLE, await category_id(db_session, SpeciesType.CATTLE), 10)
    await die(client, db_session, 'O-1', DAY + timedelta(days=1), location=other)
    await die(client, db_session, 'P-1', DAY + timedelta(days=2), death_type='PREDATOR')
    assert await alerts(db_session) == []


async def test_one_event_of_two_head_triggers(client, db_session):
    a, b = await animal(db_session, 'T-1'), await animal(db_session, 'T-2')
    log = await make_daily_log(db_session, FARM_ID, DAY)
    r = await post_event(client, log, event_type='death', species='cattle', category_id=a.category_id, count=2,
                         animal_tags='T-1, T-2', death_type='SUDDEN', last_seen_healthy=DAY.isoformat())
    assert r.status_code == 200, r.text
    [alert] = await alerts(db_session)
    assert alert.head == 2 and alert.event_ids == [r.json()['id']] and b.id


async def test_third_death_joins_open_alert_and_scan_adds_nothing(client, db_session):
    await die(client, db_session, 'S-1', DAY)
    await die(client, db_session, 'S-2', DAY + timedelta(days=2))
    third = await die(client, db_session, 'S-3', DAY + timedelta(days=7))   # within 6 days of window_end
    [alert] = await alerts(db_session)
    assert alert.head == 3 and third in alert.event_ids and alert.window_end == DAY + timedelta(days=7)
    assert await scan_recent(db_session, DAY + timedelta(days=10)) == 0
    assert len(await alerts(db_session)) == 1


async def test_nightly_scan_finds_cluster_the_save_hook_missed(client, db_session):
    await die(client, db_session, 'S-1', DAY)
    await die(client, db_session, 'S-2', DAY + timedelta(days=3))
    for row in await alerts(db_session):   # as if the deaths were saved before this release
        await db_session.delete(row)
    await db_session.commit()
    assert await scan_recent(db_session, DAY + timedelta(days=5)) == 1
    assert await scan_recent(db_session, DAY + timedelta(days=5)) == 0
    assert len(await alerts(db_session)) == 1


async def test_acknowledge_closes_and_needs_admin_and_note(client, db_session):
    await die(client, db_session, 'S-1', DAY)
    await die(client, db_session, 'S-2', DAY + timedelta(days=1))
    listed = (await client.get('/api/mortality-alerts', params={'status': 'open'}, headers=auth('viewer'))).json()
    [item] = listed
    assert item['filters'] == {'farm': [FARM_ID], 'species': ['cattle'], 'death_type': ['SUDDEN'],
                               'date_from': DAY.isoformat(), 'date_to': (DAY + timedelta(days=1)).isoformat()}
    drill = (await client.get('/api/deaths', params=item['filters'], headers=auth('viewer'))).json()
    assert drill['total_head'] == item['head'] == 2
    url = f"/api/mortality-alerts/{item['id']}/acknowledge"
    assert (await client.post(url, json={'note': 'x'}, headers=auth('data_entry'))).status_code == 403
    assert (await client.post(url, json={'note': '  '}, headers=auth('admin'))).status_code == 422
    r = await client.post(url, json={'note': 'Vet checked water trough'}, headers=auth('admin'))
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'ACKNOWLEDGED' and r.json()['acknowledged_by'] == 'admin'
    assert (await client.post(url, json={'note': 'again'}, headers=auth('admin'))).status_code == 409
    assert (await client.get('/api/mortality-alerts', params={'status': 'open'}, headers=auth('viewer'))).json() == []
    assert (await client.get('/api/mortality-alerts', params={'status': 'bad'},
                             headers=auth('viewer'))).status_code == 422


async def test_after_acknowledge_one_new_death_does_not_reopen_but_two_new_do(client, db_session):
    await die(client, db_session, 'S-1', DAY)
    await die(client, db_session, 'S-2', DAY + timedelta(days=1))
    [alert] = await alerts(db_session)
    r = await client.post(f'/api/mortality-alerts/{alert.id}/acknowledge', json={'note': 'Seen'}, headers=auth('admin'))
    assert r.status_code == 200
    await die(client, db_session, 'S-3', DAY + timedelta(days=2))
    assert len(await alerts(db_session)) == 1
    await die(client, db_session, 'S-4', DAY + timedelta(days=4))
    rows = await alerts(db_session)
    assert len(rows) == 2 and rows[1].status == 'OPEN' and rows[1].head == 2


async def test_scan_route_needs_scheduler_auth(client, db_session):
    r = await client.post('/api/internal/mortality-alerts/scan', headers=auth('admin'))
    assert r.status_code in (401, 403, 503)
