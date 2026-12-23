"""Death list / record / export (GET /api/deaths*), through public routes."""
import io
import zipfile
from datetime import date

import pytest
from conftest import FARM_ID, auth, category_id, make_daily_log, make_location, make_stock, post_event
from models import (
    Animal, AnimalAcquisitionType, AnimalNote, AnimalSex, AnimalStatus, DeathCause, Event, EventType,
    FarmHealthEvent, HealthEventType, NoteType, SpeciesType,
)

pytestmark = pytest.mark.asyncio
DAY = date(2026, 3, 10)


async def animal(db, tag, *, species=SpeciesType.CATTLE, sex=AnimalSex.FEMALE, birth=None, location=FARM_ID,
                 dam_id=None, cat=None):
    row = Animal(tag_number=tag, species=species, category_id=cat or await category_id(db, species),
                 location_id=location, sex=sex, status=AnimalStatus.ACTIVE, birth_date=birth, dam_id=dam_id,
                 acquisition_type=AnimalAcquisitionType.BORN if birth else AnimalAcquisitionType.BOUGHT,
                 acquisition_date=birth or date(2024, 1, 1))
    db.add(row)
    await db.commit()
    return row


async def kill(client, db, log, beast, **extra):
    body = {**dict(event_type='death', species=beast.species.value, category_id=beast.category_id, count=1,
                   animal_tags=beast.tag_number, death_type='ACCIDENT'), **extra}
    r = await post_event(client, log, **body)
    assert r.status_code == 200, r.text
    return r.json()


async def world(client, db):
    """Three tagged deaths, one legacy untagged event of 3 head, one sheep death at another farm."""
    cause = DeathCause(name='Tick fever', is_active=True)
    db.add(cause)
    await db.commit()
    dam = await animal(db, 'DAM-1')
    calf = await animal(db, 'CALF-1', birth=date(2026, 3, 5), dam_id=dam.id, sex=AnimalSex.MALE)
    old = await animal(db, 'OLD-1', birth=date(2020, 1, 1))
    other = await animal(db, 'OTH-1')
    log = await make_daily_log(db, FARM_ID, DAY)
    april = await make_daily_log(db, FARM_ID, date(2026, 4, 2))
    await kill(client, db, log, calf, death_type='ILLNESS', sick_since='2026-03-07', cause_of_death_id=cause.id,
               attending_vet='Dr Asha')
    await kill(client, db, log, old, death_type='SUDDEN', last_seen_healthy='2026-03-09')
    await kill(client, db, april, other, death_type='PREDATOR', predator='Hyena')
    db.add(Event(daily_log_id=log, event_type=EventType.DEATH, species=SpeciesType.CATTLE,
                 category_id=calf.category_id, count=3, animal_tags=None, cause_of_death_id=cause.id))
    second = await make_location(db, 'Second')
    sheep_cat = await category_id(db, SpeciesType.SHEEP)
    await make_stock(db, second, SpeciesType.SHEEP, sheep_cat, 10)
    lamb = await animal(db, 'LAMB-1', species=SpeciesType.SHEEP, location=second, cat=sheep_cat)
    await kill(client, db, await make_daily_log(db, second, DAY), lamb, death_type='SLAUGHTER',
               slaughter_reason='Cull')
    return dict(cause=cause, dam=dam, calf=calf, old=old, other=other, lamb=lamb, second=second, log=log)


async def deaths(client, **params):
    r = await client.get('/api/deaths', params=params, headers=auth('viewer'))
    assert r.status_code == 200, r.text
    return r.json()


async def test_list_rows_and_untagged(client, db_session):
    w = await world(client, db_session)
    data = await deaths(client, page_size=200)
    assert data['total'] == 5 and data['total_head'] == 7
    calf = next(r for r in data['rows'] if r['tag'] == 'CALF-1')
    assert calf['age_group'] == '0-7d' and calf['dam_tag'] == 'DAM-1' and calf['days_sick'] == 3
    assert calf['treated'] is True and calf['treated_by'] == 'Dr Asha' and calf['cause_logged'] == 'Tick fever'
    assert calf['review_status'] == 'unreviewed' and calf['cause_confirmed'] is None
    assert calf['logging_delay_days'] is not None and calf['sex'] == 'male' and calf['farm'] == 'Test Farm'
    legacy = next(r for r in data['rows'] if r['tag'] == 'untagged')
    assert legacy['head'] == 3 and legacy['animal_id'] is None and legacy['death_type'] is None
    assert (await deaths(client, tag='untagged'))['total_head'] == 3
    assert w['calf'].id == calf['animal_id']


@pytest.mark.parametrize('params,tags', [
    ({'year': 2026}, {'CALF-1', 'OLD-1', 'OTH-1', 'LAMB-1', 'untagged'}),
    ({'date_from': '2026-04-01', 'date_to': '2026-04-30'}, {'OTH-1'}),
    ({'species': 'sheep'}, {'LAMB-1'}),
    ({'species': ['sheep', 'cattle'], 'death_type': 'PREDATOR'}, {'OTH-1'}),
    ({'sex': 'male'}, {'CALF-1'}),
    ({'age_group': ['0-7d', '2y+']}, {'CALF-1', 'OLD-1'}),
    ({'death_type': ['SUDDEN', 'ILLNESS']}, {'CALF-1', 'OLD-1'}),
    ({'death_type': 'unspecified'}, {'untagged'}),
    ({'cause': 'tick fever'}, {'CALF-1', 'untagged'}),
    ({'treated_by': 'asha'}, {'CALF-1'}),
    ({'review_status': 'unreviewed', 'species': 'sheep'}, {'LAMB-1'}),
    ({'review_status': 'reviewed'}, set()),
    ({'preventable': 'yes'}, set()),
    ({'preventable': 'unknown', 'tag': 'OLD-1'}, {'OLD-1'}),
    ({'tag': 'calf-1'}, {'CALF-1'}),
])
async def test_each_filter(client, db_session, params, tags):
    await world(client, db_session)
    assert {r['tag'] for r in (await deaths(client, **params))['rows']} == tags


async def test_farm_category_and_cause_id_filters(client, db_session):
    w = await world(client, db_session)
    assert {r['tag'] for r in (await deaths(client, farm=w['second']))['rows']} == {'LAMB-1'}
    both = await deaths(client, farm=[FARM_ID, w['second']])
    assert both['total'] == 5
    assert {r['tag'] for r in (await deaths(client, category=w['lamb'].category_id))['rows']} == {'LAMB-1'}
    assert (await deaths(client, cause_id=w['cause'].id))['total_head'] == 4


async def test_validation_sort_and_pages(client, db_session):
    await world(client, db_session)
    for bad in ({'age_group': '9y'}, {'death_type': 'X'}, {'sort': 'nope'}, {'year': 2026, 'date_from': '2026-01-01'},
                {'page_size': 201}, {'preventable': 'maybe'}):
        assert (await client.get('/api/deaths', params=bad, headers=auth('viewer'))).status_code == 422
    first = await deaths(client, page_size=2, sort='tag', order='asc')
    second = await deaths(client, page_size=2, page=2, sort='tag', order='asc')
    assert [r['tag'] for r in first['rows'] + second['rows']] == ['CALF-1', 'LAMB-1', 'OLD-1', 'OTH-1']
    assert first['total'] == 5 and first['page_size'] == 2
    assert (await deaths(client))['page_size'] == 50
    assert (await client.get('/api/deaths')).status_code in (401, 403)


async def test_drill_down_matches_report(client, db_session):
    w = await world(client, db_session)
    span = dict(date_from='2026-01-01', date_to='2026-12-31')
    report = (await client.get('/api/reports/mortality', params=span, headers=auth('viewer'))).json()
    assert (await deaths(client, **span))['total_head'] == report['summary']['total_deaths'] == 7
    for row in report['by_species']:
        assert (await deaths(client, **span, species=row['species']))['total_head'] == row['deaths']
    for row in report['by_farm']:
        got = await deaths(client, **span, farm=row['location_id'], species=row['species'])
        assert got['total_head'] == row['deaths']
    for row in report['by_cause']:
        assert row['cause_id'] == w['cause'].id
        assert (await deaths(client, **span, cause_id=row['cause_id']))['total_head'] == row['count']
    for month in report['by_month']:
        start = date.fromisoformat(month['month'] + '-01')
        end = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        got = await deaths(client, date_from=start.isoformat(), date_to=(end.fromordinal(end.toordinal() - 1)).isoformat())
        assert got['total_head'] == month['deaths']


async def test_record_includes_health_window(client, db_session):
    w = await world(client, db_session)
    calf = w['calf']
    db_session.add_all([
        AnimalNote(animal_id=calf.id, note_date=date(2026, 3, 8), note_type=NoteType.HEALTH, content='Off feed'),
        AnimalNote(animal_id=calf.id, note_date=date(2026, 1, 1), note_type=NoteType.HEALTH, content='Too old'),
        FarmHealthEvent(location_id=FARM_ID, event_type=HealthEventType.DIPPING, event_date=date(2026, 3, 1),
                        species=SpeciesType.CATTLE, product_name='Dip'),
        FarmHealthEvent(location_id=FARM_ID, event_type=HealthEventType.DIPPING, event_date=date(2026, 1, 5),
                        species=SpeciesType.CATTLE, product_name='Old dip'),
        FarmHealthEvent(location_id=w['second'], event_type=HealthEventType.DIPPING, event_date=date(2026, 3, 1),
                        species=SpeciesType.CATTLE, product_name='Other farm'),
    ])
    await db_session.commit()
    row = next(r for r in (await deaths(client))['rows'] if r['tag'] == 'CALF-1')
    r = await client.get(f"/api/deaths/{row['id']}", params={'animal_id': row['animal_id']}, headers=auth('viewer'))
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec['animal']['tag'] == 'CALF-1' and rec['dam']['tag'] == 'DAM-1'
    assert rec['death']['death_type'] == 'ILLNESS' and rec['death']['sick_since'] == '2026-03-07'
    assert [e['text'] for e in rec['animal_events']] == ['Off feed']
    assert [e['product'] for e in rec['group_events']] == ['Dip']
    # Every new death gets a pending review (decision 0020); nothing is confirmed yet.
    assert rec['review']['state'] == 'pending' and rec['review']['confirmed_cause'] is None
    assert rec['history'][0]['action'] == 'logged' and rec['history'][0]['by'] == 'admin'
    legacy = next(r for r in (await deaths(client))['rows'] if r['tag'] == 'untagged')
    rec = (await client.get(f"/api/deaths/{legacy['id']}", headers=auth('viewer'))).json()
    assert rec['animal'] is None and rec['death']['tag'] == 'untagged' and rec['death']['head'] == 3
    assert rec['review'] is None  # legacy deaths get no automatic review
    assert (await client.get('/api/deaths/999999', headers=auth('viewer'))).status_code == 404
    assert (await client.get(f"/api/deaths/{row['id']}", params={'animal_id': w['old'].id},
                             headers=auth('viewer'))).status_code == 404


async def test_export_csv_and_xlsx(client, db_session):
    await world(client, db_session)
    r = await client.get('/api/deaths/export', params={'format': 'csv', 'species': 'cattle'}, headers=auth('viewer'))
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    text = r.content.decode('utf-8-sig')
    header = text.splitlines()[0]
    assert 'Tag' in header and 'Review status' in header and 'Preventable' in header and 'Confirmed cause' in header
    assert len(text.strip().splitlines()) == 5 and '\tCALF-1' in text
    r = await client.get('/api/deaths/export', params={'format': 'xlsx'}, headers=auth('viewer'))
    assert r.status_code == 200
    sheet = zipfile.ZipFile(io.BytesIO(r.content)).read('xl/worksheets/sheet1.xml').decode()
    assert '<t xml:space="preserve">CALF-1</t>' in sheet and 'Review status' in sheet
    assert (await client.get('/api/deaths/export', params={'format': 'pdf'}, headers=auth('viewer'))).status_code == 422


async def test_category_rows_match_year_analytics(client, db_session):
    await world(client, db_session)
    report = (await client.get('/api/reports/mortality', params={'year': 2026, 'as_of': '2026-12-23'},
                               headers=auth('viewer'))).json()
    rows = [r for r in report['by_category'] if r['category_id'] is not None and r['deaths']]
    assert rows
    for row in rows:
        got = await deaths(client, date_from='2026-01-01', date_to='2026-12-23', species=row['species'],
                           category=row['category_id'])
        assert got['total_head'] == row['deaths']
    assert (await deaths(client, year=2026))['total_head'] == report['tiles']['deaths']
