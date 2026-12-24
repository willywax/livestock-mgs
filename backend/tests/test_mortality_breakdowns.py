"""Mortality analytics (GET /api/reports/mortality/analytics, decision 0021) through public routes.

Each metric is checked on one fixture world, and every bucket's `filters` must list deaths in /api/deaths
whose total_head equals the bucket's head (the MR-2 drill-down contract)."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from conftest import FARM_ID, auth, category_id, make_daily_log, post_event
from models import (
    Animal, AnimalAcquisitionType, AnimalSex, AnimalStatus, DeathCause, DeathReview, Event, EventType,
    FarmHealthEvent, HealthEventType, HealthInterval, SpeciesType,
)

pytestmark = pytest.mark.asyncio
DAY = date(2026, 3, 10)
URL = '/api/reports/mortality/analytics'


async def animal(db, tag, birth, dam_id=None):
    row = Animal(tag_number=tag, species=SpeciesType.CATTLE, category_id=await category_id(db, SpeciesType.CATTLE),
                 location_id=FARM_ID, sex=AnimalSex.FEMALE, status=AnimalStatus.ACTIVE, birth_date=birth,
                 dam_id=dam_id, acquisition_type=AnimalAcquisitionType.BORN, acquisition_date=birth)
    db.add(row)
    await db.commit()
    return row


async def kill(client, log, beast, **extra):
    body = {**dict(event_type='death', species='cattle', category_id=beast.category_id, count=1,
                   animal_tags=beast.tag_number, death_type='ACCIDENT'), **extra}
    r = await post_event(client, log, **body)
    assert r.status_code == 200, r.text
    return r.json()['id']


async def review_id(client, event_id):
    rows = (await client.get('/api/deaths', params={'page_size': 200}, headers=auth('viewer'))).json()['rows']
    return next(r['review_id'] for r in rows if r['id'] == event_id)


async def submit(client, event_id, **body):
    rid = await review_id(client, event_id)
    r = await client.put(f'/api/death-reviews/{rid}', json={'cause_group': 'DISEASE', **body}, headers=auth('admin'))
    assert r.status_code == 200, r.text
    r = await client.post(f'/api/death-reviews/{rid}/submit', headers=auth('admin'))
    assert r.status_code == 200, r.text
    return rid


async def world(client, db):
    tick, pneu = DeathCause(name='Tick fever', is_active=True), DeathCause(name='Pneumonia', is_active=True)
    db.add_all([tick, pneu])
    db.add(HealthInterval(location_id=FARM_ID, species=SpeciesType.CATTLE, event_type=HealthEventType.DIPPING,
                          interval_days=14))
    for day in (date(2026, 2, 1), date(2026, 3, 12)):
        db.add(FarmHealthEvent(location_id=FARM_ID, event_type=HealthEventType.DIPPING, event_date=day,
                               species=SpeciesType.CATTLE, product_name='Dip'))
    await db.commit()
    dam = await animal(db, 'DAM-1', date(2018, 1, 1))
    calf1 = await animal(db, 'CALF-1', date(2026, 3, 5), dam.id)      # 5 days old: 0-7d
    calf2 = await animal(db, 'CALF-2', date(2026, 1, 1), dam.id)      # 2 months: 1-3m
    cow3, cow4, cow5 = [await animal(db, t, date(2020, 1, 1)) for t in ('COW-3', 'COW-4', 'COW-5')]
    log = await make_daily_log(db, FARM_ID, DAY)
    later = await make_daily_log(db, FARM_ID, date(2026, 3, 14))
    april = await make_daily_log(db, FARM_ID, date(2026, 4, 2))
    e1 = await kill(client, log, calf1, death_type='ILLNESS', sick_since='2026-03-07', cause_of_death_id=tick.id,
                    attending_vet='Dr Asha')
    e2 = await kill(client, log, calf2, death_type='ILLNESS', sick_since='2026-03-09', cause_of_death_id=tick.id)
    e3 = await kill(client, log, cow3, death_type='SUDDEN', last_seen_healthy='2026-03-09')
    e4 = await kill(client, later, cow4, death_type='SUDDEN', last_seen_healthy='2026-03-13')
    e5 = await kill(client, april, cow5, death_type='PREDATOR', predator='Hyena')
    db.add(Event(daily_log_id=log, event_type=EventType.DEATH, species=SpeciesType.CATTLE,
                 category_id=calf1.category_id, count=3, cause_of_death_id=tick.id))   # legacy, untagged
    await db.commit()
    r1 = await submit(client, e1, confirmed_cause_id=tick.id, preventable='YES', first_sick_date='2026-03-07',
                      treatments=[{'drug': 'Oxytet', 'treatment_date': '2026-03-08'}])
    r2 = await submit(client, e2, confirmed_cause_id=pneu.id, preventable='NO')
    # Review 2 submitted late; review 5 overdue; one overdue open action on review 1.
    now = datetime.now(timezone.utc)
    await db.execute(update(DeathReview).where(DeathReview.id == r2).values(due_at=now - timedelta(days=1)))
    await db.execute(update(DeathReview).where(DeathReview.id == await review_id(client, e5))
                     .values(due_at=now - timedelta(days=1)))
    await db.commit()
    r = await client.post(f'/api/death-reviews/{r1}/actions', headers=auth('admin'),
                          json={'action': 'Dip weekly', 'due_date': '2026-04-01'})
    assert r.status_code == 200, r.text
    return dict(tick=tick, pneu=pneu, dam=dam, events=(e1, e2, e3, e4, e5))


async def analytics(client, **params):
    params = params if 'date_from' in params else {'year': 2026, **params}
    r = await client.get(URL, params=params, headers=auth('viewer'))
    assert r.status_code == 200, r.text
    return r.json()


def buckets(node, path='$'):
    """Every dict with filters and head in the response."""
    if isinstance(node, dict):
        if node.get('filters') is not None and 'head' in node:
            yield path, node
        for key, value in node.items():
            yield from buckets(value, f'{path}.{key}')
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from buckets(value, f'{path}[{i}]')


async def test_every_bucket_drills_down_to_the_same_head(client, db_session):
    await world(client, db_session)
    data = await analytics(client)
    seen = 0
    for path, node in buckets(data):
        r = await client.get('/api/deaths', params={**node['filters'], 'page_size': 1}, headers=auth('viewer'))
        assert r.status_code == 200, (path, r.text)
        assert r.json()['total_head'] == node['head'], (path, node['filters'])
        seen += 1
    assert seen > 60


async def test_tiles(client, db_session):
    await world(client, db_session)
    tiles = (await analytics(client))['tiles']
    assert tiles['deaths']['head'] == 8
    assert tiles['preventable']['head'] == 2 and tiles['preventable']['preventable'] == 1
    assert tiles['preventable']['pct'] == 50.0
    assert tiles['sudden']['head'] == 2 and tiles['sudden']['pct'] == 25.0
    assert tiles['not_reviewed']['head'] == 6          # 3 pending tagged + 3 untagged head
    assert tiles['overdue_reviews']['head'] == 1 and tiles['overdue_reviews']['reviews'] == 1
    assert tiles['open_actions']['count'] == 1 and tiles['open_actions']['overdue'] == 1


async def test_death_type_matrix(client, db_session):
    await world(client, db_session)
    matrix = (await analytics(client))['death_type']
    total = {b['key']: b['head'] for b in matrix['total']}
    assert total == {'SUDDEN': 2, 'ILLNESS': 2, 'PREDATOR': 1, 'UNSPECIFIED': 3}
    months = {m['key']: {b['key']: b['head'] for b in m['by_type']} for m in matrix['month']}
    assert months['2026-03'] == {'SUDDEN': 2, 'ILLNESS': 2, 'UNSPECIFIED': 3} and months['2026-04'] == {'PREDATOR': 1}
    assert matrix['month'][0]['filters']['date_from'] == '2026-03-01'
    assert [f['head'] for f in matrix['farm']] == [8] and len(matrix['category']) == 1


async def test_preventability(client, db_session):
    w = await world(client, db_session)
    p = (await analytics(client))['preventability']
    assert p['total']['reviewed'] == 2 and p['total']['preventable_pct'] == 50.0
    people = {e['label']: e['preventable_pct'] for e in p['treated_by']}
    assert people == {'Dr Asha': 100.0, 'Nobody recorded': 0.0}
    causes = {e['key']: e['preventable_pct'] for e in p['cause']}
    assert causes == {w['tick'].id: 100.0, w['pneu'].id: 0.0}
    assert p['farm'][0]['reviewed'] == 2


async def test_likely_counts_as_preventable(client, db_session):
    w = await world(client, db_session)
    rid = await review_id(client, w['events'][2])
    await submit(client, w['events'][2], confirmed_cause_id=w['tick'].id, preventable='LIKELY')
    tiles = (await analytics(client))['tiles']
    assert rid and tiles['preventable']['preventable'] == 2 and tiles['preventable']['pct'] == round(2 / 3 * 100, 1)


async def test_cause_agreement(client, db_session):
    w = await world(client, db_session)
    c = (await analytics(client))['cause_agreement']
    assert c['compared'] == 2 and c['agreement_pct'] == 50.0
    assert c['agree']['head'] == 1 and c['differ']['head'] == 1
    pairs = {(m['logged'], m['confirmed']): m['head'] for m in c['matrix']}
    assert pairs == {('Tick fever', 'Tick fever'): 1, ('Tick fever', 'Pneumonia'): 1}
    assert w['pneu'].id in {m['confirmed_id'] for m in c['matrix']}


async def test_age_histogram_and_young_stock(client, db_session):
    await world(client, db_session)
    age = (await analytics(client))['age']
    hist = {b['key']: b['head'] for b in age['histogram']}
    assert hist == {'0-7d': 1, '8-30d': 0, '1-3m': 1, '3-7m': 0, '7-24m': 0, '2y+': 3, 'unknown': 3}
    assert age['young_stock']['head'] == 2 and age['young_stock']['pct_of_deaths'] == 25.0


async def test_illness_and_treatment(client, db_session):
    await world(client, db_session)
    ill = (await analytics(client))['illness']
    assert ill['total']['head'] == 2
    sick = {b['key']: b['head'] for b in ill['days_sick']}
    assert sick['3-7d'] == 1 and sick['1-2d'] == 1 and sum(sick.values()) == 2
    first = {b['key']: b['head'] for b in ill['days_to_first_treatment']}
    assert first['1d'] == 1 and first['no_treatment'] == 1 and ill['median_days_to_first_treatment'] == 1
    assert {b['key']: b['head'] for b in ill['treated']} == {'yes': 1, 'no': 1}
    people = {e['label']: (e['head'], e['preventable_pct'], e['median_days_sick']) for e in ill['by_treated_by']}
    assert people == {'Dr Asha': (1, 100.0, 3), 'Nobody recorded': (1, 0.0, 1)}


async def test_prevention_at_death(client, db_session):
    await world(client, db_session)
    prev = (await analytics(client))['prevention']
    status = {b['key']: b['head'] for b in prev['statuses']}
    # Dipped 1 Feb and 12 Mar, every 14 days: only the 14 Mar death was within its interval.
    assert status == {'overdue': 7, 'ok': 1, 'no_schedule': 0}
    assert prev['overdue_pct'] == 87.5 and prev['by_farm'][0]['overdue']['head'] == 7
    types = {t['type']: {b['key']: b['head'] for b in t['statuses']} for t in prev['by_type']}
    assert types['vaccination'] == {'overdue': 0, 'ok': 0, 'no_schedule': 8}
    assert types['dipping']['ok'] == 1


async def test_dams_with_two_offspring_deaths(client, db_session):
    w = await world(client, db_session)
    dams = (await analytics(client))['dams']
    assert [(d['dam_id'], d['label'], d['head'], sorted(d['offspring'])) for d in dams] == [
        (w['dam'].id, 'DAM-1', 2, ['CALF-1', 'CALF-2'])]


async def test_discipline(client, db_session):
    await world(client, db_session)
    d = (await analytics(client))['discipline']
    assert sum(b['head'] for b in d['logging_delay']['bands']) == 8
    assert d['reviews']['submitted'] == 2 and d['reviews']['on_time'] == 1 and d['reviews']['on_time_pct'] == 50.0
    assert d['actions'] == {'open': 1, 'overdue': 1, 'link': '/death-reviews', 'review_ids': d['actions']['review_ids']}


async def test_filters_apply_and_echo(client, db_session):
    await world(client, db_session)
    data = await analytics(client, date_from='2026-04-01', date_to='2026-04-30')
    assert data['total_head'] == 1 and data['filters'] == {'date_from': '2026-04-01', 'date_to': '2026-04-30'}
    sheep = await analytics(client, species='sheep')
    assert sheep['total_head'] == 0 and sheep['filters']['species'] == ['sheep']
    other = await analytics(client, farm=999)
    assert other['total_head'] == 0
    assert (await client.get(URL, params={'year': 2026, 'date_from': '2026-01-01'},
                             headers=auth('viewer'))).status_code == 422
