"""Every productivity write path, calendar boundaries, cache repair and transaction rollback."""
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import async_sessionmaker

from conftest import FARM_ID, auth, make_daily_log, make_stock, post_event, stock_count
from models import (Animal, AnimalSex, CalvingOutcome, Event, EventType, ReproductiveCycle,
                    ReproductiveCycleStatus, ReproductiveEvent, ReproductiveEventType)
from services.abortion_backfill import backfill_abortions
from services.calving import backfill_calvings
from services.dam_productivity import dam_productivity, refresh_dam_summary
from scripts.recompute_dam_summaries import recompute_dam_summaries
from test_family import animal, calving, live, get_family, exit_event

pytestmark = pytest.mark.asyncio
TODAY = date(2026, 12, 21)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    import services.dam_productivity as productivity
    import services.family as family
    import services.cycle_outcome as outcomes
    monkeypatch.setattr(productivity, 'today_eat', lambda: TODAY)
    monkeypatch.setattr(family, 'today_eat', lambda: TODAY)
    monkeypatch.setattr(outcomes, 'today_eat', lambda: TODAY)


async def birth(client, dam, day='2026-01-01', rows=None):
    r = await client.post('/api/births', headers=auth('admin'), json={
        'dam_tag': dam.tag_number, 'species': 'cattle', 'location_id': FARM_ID,
        'birth_date': day, 'offspring': rows or [dict(outcome='LIVE', sex='female', temp=True)]})
    assert r.status_code == 200, r.text
    return r.json()


async def stats(client, dam):
    return (await get_family(client, dam))['productivity']


async def assert_cache(db, dam, p):
    await db.refresh(dam)
    assert dam.lifetime_calvings == p['calvings']
    assert (dam.last_calving_date.isoformat() if dam.last_calving_date else None) == p['last_calving_date']


async def test_birth_twins_stillbirth_and_live_intervals(client, db_session):
    dam = await animal(db_session, 'MUM', last_calving_date=date(2020, 1, 1), lifetime_calvings=80)
    await birth(client, dam, '2025-01-01', [dict(outcome='LIVE', sex='female', temp=True),
                                         dict(outcome='LIVE', sex='male', temp=True)])
    p = await stats(client, dam)
    assert (p['calvings'], p['live_calves'], p['avg_interval_days']) == (1, 2, None)
    await assert_cache(db_session, dam, p)
    await birth(client, dam, '2026-01-01', [dict(outcome='STILLBIRTH', sex='female')])
    family = await get_family(client, dam)
    p, y = family['productivity'], family['productivity_this_year']
    assert (p['calvings'], p['stillbirths'], p['live_calves'], p['avg_interval_days']) == (2, 1, 2, 365)
    assert (y['calvings'], y['stillbirths'], y['live_calves'], y['avg_interval_days']) == (1, 1, 0, 365)
    await assert_cache(db_session, dam, p)
    cycles = (await db_session.scalars(select(ReproductiveCycle).order_by(ReproductiveCycle.cycle_number))).all()
    cycles[1].calving_interval_days = 999
    dam.lifetime_calvings, dam.last_calving_date = 90, date(2099, 1, 1)
    await db_session.commit()
    assert (await stats(client, dam)) == p  # GET never trusts or repairs stale stored values
    report = (await client.get('/api/reports/calving?date_from=2026-01-01&date_to=2026-12-21', headers=auth('viewer'))).json()
    assert report['summary']['avg_interval_days'] == 365
    history = (await client.get(f'/api/animals/{dam.id}/reproductive-history', headers=auth('viewer'))).json()
    assert history['total_calvings'] == 2 and history['avg_interval_days'] == 365


async def test_daily_birth_and_edit_refresh_in_transaction(client, db_session):
    dam = await animal(db_session, 'DAILY')
    log = await make_daily_log(db_session, FARM_ID, date(2026, 4, 1))
    r = await post_event(client, log, event_type='birth', species='cattle', count=1, mother_tag='DAILY',
                         offspring=[dict(outcome='LIVE', sex='male', temp=True)])
    assert r.status_code == 200, r.text
    event = r.json()
    p = await stats(client, dam)
    assert (p['calvings'], p['live_calves']) == (1, 1)
    await assert_cache(db_session, dam, p)
    cycle = await db_session.scalar(select(ReproductiveCycle).where(ReproductiveCycle.animal_id == dam.id))
    rows = list(cycle.offspring) + [dict(outcome='STILLBIRTH', sex='female')]
    r = await client.put(f"/api/events/{event['id']}", headers=auth('admin'), json={'offspring': rows})
    assert r.status_code == 200, r.text
    p = await stats(client, dam)
    assert (p['calvings'], p['live_calves'], p['stillbirths']) == (1, 1, 1)
    await assert_cache(db_session, dam, p)


async def test_abortion_close_edit_undo_changes_only_abortions(client, db_session):
    dam = await animal(db_session, 'ABORT')
    await birth(client, dam, '2025-01-01')
    before = await stats(client, dam)
    log = await make_daily_log(db_session, FARM_ID, date(2026, 6, 1))
    r = await post_event(client, log, event_type='abortion', species='cattle', count=1,
                         mother_tag='ABORT', abortion_stage='mid', is_stock_event=False)
    assert r.status_code == 200, r.text
    assert await stats(client, dam) == dict(before, abortions=1)
    await assert_cache(db_session, dam, before)
    r2 = await client.put(f"/api/events/{r.json()['id']}", headers=auth('admin'), json={'abortion_stage': 'late'})
    assert r2.status_code == 200, r2.text
    assert await stats(client, dam) == dict(before, abortions=1)
    r2 = await client.delete(f"/api/events/{r.json()['id']}", headers=auth('admin'))
    assert r2.status_code == 200, r2.text
    assert await stats(client, dam) == before
    await assert_cache(db_session, dam, before)


@pytest.mark.parametrize('source', ['bulk', 'csv'])
@pytest.mark.parametrize('result', ['CALVED', 'ABORTED'])
async def test_bulk_and_csv_results(client, db_session, source, result):
    dam = await animal(db_session, 'CLOSE', lifetime_calvings=40)
    cycle = ReproductiveCycle(animal_id=dam.id, cycle_number=1, service_date=date(2025, 1, 1),
                              status=ReproductiveCycleStatus.PREGNANT)
    db_session.add(cycle)
    await db_session.commit()
    item = dict(cycle_id=cycle.id, result=result, event_date='2025-10-01')
    if source == 'csv':
        csv = f'dam_tag,result,date,calf_tag,note\nCLOSE,{result},2025-10-01,,history\n'
        r = await client.post('/api/cycle-outcomes/csv-preview', headers=auth('admin'),
                              files={'file': ('close.csv', csv, 'text/csv')})
        assert r.status_code == 200 and r.json()['matched'] == 1, r.text
        row = r.json()['rows'][0]
        item.update(cycle_id=row['cycle_id'], result=row['result'])
        assert (await stats(client, dam))['calvings'] == 0  # preview does not mutate
    r = await client.post('/api/cycle-outcomes/apply', headers=auth('admin'), json={'source': source, 'items': [item]})
    assert r.status_code == 200 and r.json()['saved'] == [cycle.id], r.text
    p = await stats(client, dam)
    assert (p['calvings'], p['abortions']) == ((1, 0) if result == 'CALVED' else (0, 1))
    await assert_cache(db_session, dam, p)


async def test_calv_and_abortion_backfills_immediate_and_idempotent(client, db_session):
    dam = await animal(db_session, 'HISTORY', lifetime_calvings=99)
    await animal(db_session, 'OLD-CALF', dam_id=dam.id, birth_date=date(2024, 1, 1))
    p = await stats(client, dam)
    assert (p['live_calves'], p['calvings']) == (1, 0)
    assert (await backfill_calvings(db_session))['calvings_created'] == 1
    await db_session.commit()
    p = await stats(client, dam)
    assert (p['live_calves'], p['calvings']) == (1, 1)
    await assert_cache(db_session, dam, p)
    db_session.add(ReproductiveEvent(animal_id=dam.id, event_type=ReproductiveEventType.ABORTION,
                                     event_date=date(2025, 5, 1), recorded_by=1))
    await db_session.commit()
    assert (await backfill_abortions(db_session))['created'] == 1
    await db_session.commit()
    assert await stats(client, dam) == dict(p, abortions=1)
    assert (await backfill_calvings(db_session))['calvings_created'] == 0
    assert (await backfill_abortions(db_session))['created'] == 0
    await db_session.commit()
    assert await stats(client, dam) == dict(p, abortions=1)


async def test_set_dam_overrides_cycle_json_and_retag_keeps_identity(client, db_session):
    old = await animal(db_session, 'OLD', birth_date=date(2010, 1, 1))
    new = await animal(db_session, 'NEW-DAM', birth_date=date(2010, 1, 1), lifetime_calvings=88)
    c = await birth(client, old)
    kid_id = c['offspring'][0]['animal_id']
    r = await client.post(f'/api/animals/{kid_id}/dam', headers=auth('admin'), json={'dam_tag': new.tag_number})
    assert r.status_code == 200, r.text
    p_old, p_new = await stats(client, old), await stats(client, new)
    assert (p_old['calvings'], p_old['live_calves']) == (1, 0)
    assert (p_new['calvings'], p_new['live_calves']) == (0, 1)
    await assert_cache(db_session, old, p_old)
    await assert_cache(db_session, new, p_new)
    r = await client.post(f'/api/animals/{kid_id}/replace-tag', headers=auth('admin'), json={'new_tag_number': 'REAL-17'})
    assert r.status_code == 200, r.text
    assert await stats(client, new) == p_new
    assert (await get_family(client, new))['offspring'][0]['calves'][0]['tag_number'] == 'REAL-17'


@pytest.mark.parametrize('kind', ['sold', 'death'])
async def test_offspring_exits_edit_price_and_delete_immediate(client, db_session, kind):
    dam = await animal(db_session, 'EXIT')
    c = await birth(client, dam, '2026-01-01')
    kid = await db_session.get(Animal, c['offspring'][0]['animal_id'])
    log = await make_daily_log(db_session, FARM_ID, date(2026, 3, 1))
    await make_stock(db_session, FARM_ID, kid.species, kid.category_id, 3)
    before = await stats(client, dam)
    r = await post_event(client, log, event_type=kind, species='cattle', count=1,
                         animal_tags=kid.tag_number, category_id=kid.category_id,
                         **({'death_type': 'ACCIDENT'} if kind == 'death' else {}))
    assert r.status_code == 200, r.text
    event_id = r.json()['id']
    p = await stats(client, dam)
    assert p['live_calves'] == 1 and p['weaned'] == 0
    assert p['offspring_sold' if kind == 'sold' else 'offspring_died_before_weaning'] == 1
    if kind == 'sold':
        for total in (500000, 700000):
            r = await client.post(f'/api/events/{event_id}/sale-detail', headers=auth('admin'),
                                  json={'price_per_head': 400000, 'total_price': total})
            assert r.status_code == 200, r.text
            assert (await stats(client, dam))['offspring_sales_tzs'] == total
    r = await client.put(f'/api/events/{event_id}', headers=auth('admin'), json={'notes': 'reviewed'})
    assert r.status_code == 200, r.text
    await assert_cache(db_session, dam, await stats(client, dam))
    r = await client.delete(f'/api/events/{event_id}', headers=auth('admin'))
    assert r.status_code == 200, r.text
    assert await stats(client, dam) == before


async def test_year_cutoffs_weaning_boundary_and_unknown_dates(db_session):
    dam = await animal(db_session, 'YEAR')
    kid = await animal(db_session, 'JAN31', dam_id=dam.id, birth_date=date(2026, 1, 31))
    await animal(db_session, 'DEC', dam_id=dam.id, birth_date=date(2026, 12, 1))
    await animal(db_session, 'FUTURE', dam_id=dam.id, birth_date=date(2027, 1, 1))
    assert (await dam_productivity(db_session, dam.id, today=date(2026, 8, 30))).weaned == 0
    assert (await dam_productivity(db_session, dam.id, today=date(2026, 8, 31))).weaned == 1
    await exit_event(db_session, kid, EventType.SOLD, date(2026, 9, 1), price='125')
    p = await dam_productivity(db_session, dam.id, 2026)
    assert (p.live_calves, p.weaned, p.weaned_pct, p.offspring_sold, p.offspring_sales_tzs) == (2, 1, 50, 1, 125)
    assert (await dam_productivity(db_session, dam.id, 2025)).live_calves == 0


async def test_recompute_dry_run_and_idempotency(db_session, monkeypatch, capsys):
    import database
    from scripts.recompute_dam_summaries import main
    dam = await animal(db_session, 'STALE', lifetime_calvings=10, last_calving_date=date(2099, 1, 1))
    await calving(db_session, dam, 1, date(2024, 1, 1), [])
    last = await calving(db_session, dam, 2, date(2025, 1, 1), [], interval=999)
    empty = await animal(db_session, 'EMPTY', lifetime_calvings=10, last_calving_date=date(2020, 1, 1))
    monkeypatch.setattr(database, 'async_session_maker', async_sessionmaker(db_session.bind, expire_on_commit=False))
    monkeypatch.setattr(database, 'engine', SimpleNamespace(dispose=AsyncMock()))
    assert (await main(True)) == {'checked': 2, 'changed': 2}
    assert '2 dams changed / 2 checked' in capsys.readouterr().out
    await db_session.refresh(dam)
    assert dam.lifetime_calvings == 10
    assert (await main(False))['changed'] == 2
    assert (await main(False))['changed'] == 0
    await db_session.refresh(dam)
    await db_session.refresh(empty)
    await db_session.refresh(last)
    assert (dam.lifetime_calvings, dam.last_calving_date, last.calving_interval_days) == (2, date(2025, 1, 1), 366)
    assert (empty.lifetime_calvings, empty.last_calving_date) == (0, None)
    assert (await recompute_dam_summaries(db_session))['changed'] == 0


async def test_summary_failure_rolls_back_exit_and_stock(client, db_session, monkeypatch):
    import services.dam_productivity as productivity
    dam = await animal(db_session, 'ATOMIC')
    c = await birth(client, dam)
    kid = await db_session.get(Animal, c['offspring'][0]['animal_id'])
    kid_id, cat, species = kid.id, kid.category_id, kid.species
    log = await make_daily_log(db_session, FARM_ID, date(2026, 3, 1))
    await make_stock(db_session, FARM_ID, species, cat, 3)
    monkeypatch.setattr(productivity, 'refresh_dam_summary', AsyncMock(side_effect=RuntimeError('test failure')))
    with pytest.raises(RuntimeError, match='test failure'):
        await post_event(client, log, event_type='death', death_type='ACCIDENT', species='cattle', count=1,
                         animal_tags=kid.tag_number, category_id=cat)
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(Event.id))) == 0
    assert await stock_count(db_session, FARM_ID, species, cat) == 3
    assert (await db_session.get(Animal, kid_id)).status.value == 'active'


async def test_standalone_calving_and_abortion_refresh_family(client, db_session):
    dam = await animal(db_session, 'STANDALONE')
    url = f'/api/animals/{dam.id}/reproductive-events'
    r = await client.post(url, headers=auth('admin'), json={
        'event_type': 'calving', 'event_date': '2025-01-01',
        'offspring': [dict(outcome='LIVE', sex='male', temp=True)]})
    assert r.status_code == 200, r.text
    before = await stats(client, dam)
    assert (before['calvings'], before['live_calves']) == (1, 1)
    r = await client.post(url, headers=auth('admin'), json={
        'event_type': 'abortion', 'event_date': '2026-01-01', 'abortion_stage': 'early'})
    assert r.status_code == 200, r.text
    assert await stats(client, dam) == dict(before, abortions=1)
    await assert_cache(db_session, dam, before)


async def test_cycle_edit_and_delete_recompute_dates_without_baseline(client, db_session):
    dam = await animal(db_session, 'EDIT')
    first = await calving(db_session, dam, 1, date(2024, 1, 1), [])
    second = await calving(db_session, dam, 2, date(2025, 1, 1), [])
    await refresh_dam_summary(db_session, dam.id)
    await db_session.commit()
    r = await client.put(f'/api/reproductive-cycles/{second.id}', headers=auth('admin'), json={
        'actual_calving_date': '2025-02-01', 'offspring': [dict(outcome='STILLBIRTH', sex='male')]})
    assert r.status_code == 200, r.text
    p = await stats(client, dam)
    assert (p['calvings'], p['avg_interval_days'], p['last_calving_date']) == (2, 397, '2025-02-01')
    await assert_cache(db_session, dam, p)
    r = await client.delete(f'/api/reproductive-cycles/{first.id}', headers=auth('admin'))
    assert r.status_code == 200, r.text
    p = await stats(client, dam)
    assert (p['calvings'], p['avg_interval_days']) == (1, None)
    await assert_cache(db_session, dam, p)


async def test_log_date_change_moves_abortion_and_exit_to_correct_year(client, db_session):
    dam = await animal(db_session, 'DATES')
    c = await birth(client, dam, '2024-01-01')
    kid = await db_session.get(Animal, c['offspring'][0]['animal_id'])
    log = await make_daily_log(db_session, FARM_ID, date(2025, 12, 31))
    r = await post_event(client, log, event_type='abortion', species='cattle', count=1,
                         mother_tag=dam.tag_number, is_stock_event=False)
    assert r.status_code == 200, r.text
    r = await post_event(client, log, event_type='sold', species='cattle', count=1,
                         animal_tags=kid.tag_number, is_stock_event=False, sale_price=200)
    assert r.status_code == 200, r.text
    before = await get_family(client, dam)
    assert (before['productivity_this_year']['abortions'], before['productivity_this_year']['offspring_sold']) == (0, 0)
    r = await client.put(f'/api/daily-logs/{log}', headers=auth('admin'), json={'log_date': '2026-01-01'})
    assert r.status_code == 200, r.text
    after = await get_family(client, dam)
    assert after['productivity'] == before['productivity']
    assert (after['productivity_this_year']['abortions'], after['productivity_this_year']['offspring_sold'],
            after['productivity_this_year']['offspring_sales_tzs']) == (1, 1, 200)
    await assert_cache(db_session, dam, after['productivity'])


async def test_cache_repair_preserves_cycle_observation_order(client, db_session):
    dam = await animal(db_session, 'ORDER')
    old = await calving(db_session, dam, 1, date(2024, 1, 1), [], interval=999)
    old.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    recent = ReproductiveCycle(animal_id=dam.id, cycle_number=2,
                               status=ReproductiveCycleStatus.PREGNANT,
                               updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    db_session.add(recent)
    await db_session.commit()
    assert await refresh_dam_summary(db_session, dam.id)
    await db_session.commit()
    await db_session.refresh(old)
    assert old.updated_at.year == 2024 and old.calving_interval_days is None
    response = await client.get('/api/reports/reproductive-status', headers=auth('viewer'))
    assert response.status_code == 200, response.text
    [row] = response.json()['rows']
    assert row['cycle_status'] == 'PREGNANT'
