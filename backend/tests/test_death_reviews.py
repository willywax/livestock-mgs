"""Death reviews (decision 0020) through public routes: auto-create on every death path, due date,
overdue, submit/lock/reason, undo guard, group reviews, actions, birth-loss reviews, reports."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from conftest import FARM_ID, auth, category_id, make_daily_log, post_event
from models import (
    AbortionStage, Animal, AnimalAcquisitionType, AnimalNote, AnimalSex, AnimalStatus, CalvingOutcome, DeathCause,
    DeathReview, DeathReviewChange, DeathReviewDeath, FarmHealthEvent, HealthEventType, NoteType, PDResult,
    ReproductiveCycle, ReproductiveCycleStatus as CS, SpeciesType,
)

pytestmark = pytest.mark.asyncio
DAY = date(2026, 3, 10)
FULL = dict(confirmed_cause_id=None, cause_group='DISEASE', preventable='LIKELY')


async def animal(db, tag, status=AnimalStatus.ACTIVE):
    row = Animal(tag_number=tag, species=SpeciesType.CATTLE, category_id=await category_id(db, SpeciesType.CATTLE),
                 location_id=FARM_ID, sex=AnimalSex.FEMALE, status=status, birth_date=date(2022, 1, 1),
                 acquisition_type=AnimalAcquisitionType.BOUGHT, acquisition_date=date(2022, 1, 1))
    db.add(row)
    await db.commit()
    return row


def death(beast, **extra):
    return {**dict(event_type='death', species='cattle', category_id=beast.category_id, count=1,
                   animal_tags=beast.tag_number, death_type='ACCIDENT'), **extra}


async def cause(db, name='Tick fever'):
    row = DeathCause(name=name, is_active=True)
    db.add(row)
    await db.commit()
    return row


async def reviews(db):
    return (await db.execute(select(DeathReview).order_by(DeathReview.id)
                             .execution_options(populate_existing=True))).scalars().all()


async def review_for(client, event_id, animal_id=None, role='viewer'):
    rows = (await client.get('/api/deaths', params={'page_size': 200}, headers=auth(role))).json()['rows']
    return next(r for r in rows if r['id'] == event_id and r['animal_id'] == animal_id)


async def logged_review(client, db, tag='R-1', day=DAY):
    beast = await animal(db, tag)
    log = await make_daily_log(db, FARM_ID, day)
    r = await post_event(client, log, **death(beast))
    assert r.status_code == 200, r.text
    row = await review_for(client, r.json()['id'], beast.id)
    return beast, log, r.json(), row['review_id']


async def save(client, review_id, role='admin', **body):
    return await client.put(f'/api/death-reviews/{review_id}', json=body, headers=auth(role))


# ------------------------------------------------------------------ auto-create on each death path

async def test_single_event_creates_pending_review_due_logged_plus_3_days(client, db_session):
    beast, _, event, review_id = await logged_review(client, db_session)
    detail = (await client.get(f'/api/death-reviews/{review_id}', headers=auth('viewer'))).json()
    assert detail['status'] == 'PENDING' and not detail['locked'] and not detail['overdue']
    logged = datetime.fromisoformat(event['logged_at'].replace('Z', '+00:00')).replace(tzinfo=timezone.utc)
    due = datetime.fromisoformat(detail['due_at'].replace('Z', '+00:00'))
    assert due == logged + timedelta(days=3)
    assert [(d['event_id'], d['animal_id'], d['tag']) for d in detail['deaths']] == [(event['id'], beast.id, 'R-1')]


async def test_batch_log_creates_one_review_per_animal(client, db_session):
    a, b = await animal(db_session, 'B-1'), await animal(db_session, 'B-2')
    body = death(a, count=2, animal_tags='B-1, B-2')
    r = await client.post('/api/daily-logs', headers=auth('admin'),
                          json=dict(location_id=FARM_ID, log_date=DAY.isoformat(), events=[body]))
    assert r.status_code == 200, r.text
    links = (await db_session.execute(select(DeathReviewDeath.animal_id))).scalars().all()
    assert sorted(links) == sorted([a.id, b.id]) and len(await reviews(db_session)) == 2


@pytest.mark.parametrize('method', ['post', 'put'])
async def test_register_paths_create_review(client, db_session, method):
    beast = await animal(db_session, 'REG-1')
    url = f'/api/animals/{beast.id}' + ('/death' if method == 'post' else '')
    data = dict(death_date=DAY.isoformat(), death_type='ACCIDENT', **({'status': 'dead'} if method == 'put' else {}))
    r = await getattr(client, method)(url, headers=auth('admin'), json=data)
    assert r.status_code == 200, r.text
    [review] = await reviews(db_session)
    assert review.status == 'PENDING'
    [link] = (await db_session.execute(select(DeathReviewDeath))).scalars().all()
    assert link.animal_id == beast.id


async def test_edit_adding_and_removing_animals_syncs_pending(client, db_session):
    a, b = await animal(db_session, 'E-1'), await animal(db_session, 'E-2')
    log = await make_daily_log(db_session, FARM_ID, DAY)
    event = (await post_event(client, log, **death(a))).json()
    r = await client.put(f"/api/events/{event['id']}", headers=auth('admin'), json={'animal_tags': 'E-1, E-2', 'count': 2})
    assert r.status_code == 200, r.text
    ids = lambda: db_session.execute(select(DeathReviewDeath.animal_id).execution_options(populate_existing=True))
    assert sorted((await ids()).scalars().all()) == sorted([a.id, b.id])
    r = await client.put(f"/api/events/{event['id']}", headers=auth('admin'), json={'animal_tags': 'E-2', 'count': 1})
    assert r.status_code == 200, r.text
    assert (await ids()).scalars().all() == [b.id]
    assert len(await reviews(db_session)) == 1


async def test_abortion_and_stillbirth_get_no_auto_review(client, db_session):
    dam = await animal(db_session, 'MUM')
    db_session.add(ReproductiveCycle(animal_id=dam.id, cycle_number=1, service_date=date(2026, 1, 1),
                                     pd_result=PDResult.PREGNANT, status=CS.PREGNANT))
    await db_session.commit()
    log = await make_daily_log(db_session, FARM_ID, DAY)
    r = await post_event(client, log, event_type='abortion', species='cattle', count=1, is_stock_event=False,
                         abortion_stage='mid', mother_tag='MUM')
    assert r.status_code == 200, r.text
    assert await reviews(db_session) == []


# ------------------------------------------------------------------ overdue, summary, list

async def test_overdue_flag_summary_and_list(client, db_session):
    _, _, _, review_id = await logged_review(client, db_session)
    summary = (await client.get('/api/death-reviews/summary', headers=auth('viewer'))).json()
    assert (summary['pending'], summary['due'], summary['overdue']) == (1, 1, 0)
    await db_session.execute(update(DeathReview).values(due_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
    await db_session.commit()
    summary = (await client.get('/api/death-reviews/summary', headers=auth('viewer'))).json()
    assert (summary['due'], summary['overdue']) == (0, 1)
    overdue = (await client.get('/api/death-reviews', params={'status': 'overdue'}, headers=auth('viewer'))).json()
    assert [r['id'] for r in overdue] == [review_id] and overdue[0]['overdue']
    assert (await review_for(client, overdue[0]['deaths'][0]['event_id'], overdue[0]['deaths'][0]['animal_id']))[
        'review_overdue']
    c = await cause(db_session)
    assert (await save(client, review_id, **{**FULL, 'confirmed_cause_id': c.id})).status_code == 200
    assert (await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))).status_code == 200
    assert (await client.get('/api/death-reviews/summary', headers=auth('viewer'))).json()['overdue'] == 0
    assert (await client.get('/api/death-reviews', params={'status': 'bogus'}, headers=auth('viewer'))).status_code == 422


# ------------------------------------------------------------------ submit, lock, reason

async def test_submit_requires_fields_then_locks_and_edits_need_reason(client, db_session):
    _, _, event, review_id = await logged_review(client, db_session)
    c = await cause(db_session)
    r = await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))
    assert r.status_code == 422
    assert all(label in r.json()['detail'] for label in ('Confirmed cause', 'Cause group', 'Preventable'))
    r = await save(client, review_id, cause_group='DISEASE', first_sick_date='2026-03-06', signs=['fever'])
    assert r.status_code == 200 and r.json()['status'] == 'DRAFT' and r.json()['days_sick'] == 4
    assert (await save(client, review_id, cause_group='WEATHER')).status_code == 422
    r = await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))
    assert r.status_code == 422 and 'Cause group' not in r.json()['detail']
    await save(client, review_id, confirmed_cause_id=c.id, preventable='YES')
    r = await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))
    assert r.status_code == 200, r.text
    assert (r.json()['status'], r.json()['locked'], r.json()['submitted_by']) == ('SUBMITTED', True, 1)
    assert (await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))).status_code == 409

    r = await save(client, review_id, preventable='NO')
    assert r.status_code == 422 and 'reason' in r.json()['detail']
    r = await save(client, review_id, preventable=None, reason='Wrong')
    assert r.status_code == 422  # a submitted review keeps its required fields
    r = await save(client, review_id, preventable='NO', reason='Vet report arrived')
    assert r.status_code == 200 and r.json()['preventable'] == 'NO'
    edit = [c for c in r.json()['changes'] if c['action'] == 'EDITED']
    assert len(edit) == 1 and edit[0]['reason'] == 'Vet report arrived'
    assert (edit[0]['before'], edit[0]['after']) == ({'preventable': 'YES'}, {'preventable': 'NO'})
    assert [c['action'] for c in r.json()['changes']] == ['CREATED', 'SUBMITTED', 'EDITED']
    row = await review_for(client, event['id'], event_animal(r))
    assert (row['review_status'], row['cause_confirmed'], row['preventable']) == ('reviewed', 'Tick fever', 'no')


def event_animal(response):
    return response.json()['deaths'][0]['animal_id']


async def test_only_admin_writes(client, db_session):
    _, _, _, review_id = await logged_review(client, db_session)
    for role in ('viewer', 'data_entry'):
        assert (await save(client, review_id, role=role, cause_group='DISEASE')).status_code == 403
        assert (await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth(role))).status_code == 403
        assert (await client.delete(f'/api/death-reviews/{review_id}', headers=auth(role))).status_code == 403
        assert (await client.post('/api/people', json={'name': 'X'}, headers=auth(role))).status_code == 403
    assert (await client.get(f'/api/death-reviews/{review_id}', headers=auth('viewer'))).status_code == 200
    assert (await client.get('/api/death-reviews')).status_code in (401, 403)


# ------------------------------------------------------------------ undo guard

async def test_undo_removes_pending_but_draft_blocks_until_deleted(client, db_session):
    _, _, event, review_id = await logged_review(client, db_session)
    other, log2, event2, pending_id = await logged_review(client, db_session, 'R-2', date(2026, 3, 11))
    assert (await client.delete(f"/api/events/{event2['id']}", headers=auth('admin'))).status_code == 200
    assert [r.id for r in await reviews(db_session)] == [review_id]

    await save(client, review_id, cause_group='DISEASE')
    r = await client.delete(f"/api/events/{event['id']}", headers=auth('admin'))
    assert r.status_code == 409 and 'Delete the review first' in r.json()['detail']
    r = await client.put(f"/api/events/{event['id']}", headers=auth('admin'), json={'event_type': 'missing'})
    assert r.status_code == 409
    assert (await client.delete(f'/api/death-reviews/{review_id}', headers=auth('admin'))).status_code == 422
    r = await client.delete(f'/api/death-reviews/{review_id}', params={'reason': 'Logged in error'}, headers=auth('admin'))
    assert r.status_code == 200
    assert (await client.delete(f"/api/events/{event['id']}", headers=auth('admin'))).status_code == 200
    deleted = (await db_session.execute(select(DeathReviewChange).where(
        DeathReviewChange.review_id == review_id, DeathReviewChange.action == 'DELETED'))).scalars().all()
    assert len(deleted) == 1 and deleted[0].reason == 'Logged in error' and deleted[0].before['status'] == 'DRAFT'


# ------------------------------------------------------------------ group reviews

async def test_group_review_merges_pending_and_marks_all_deaths(client, db_session):
    a, b = await animal(db_session, 'G-1'), await animal(db_session, 'G-2')
    log = await make_daily_log(db_session, FARM_ID, DAY)
    e1 = (await post_event(client, log, **death(a))).json()
    e2 = (await post_event(client, log, **death(b))).json()
    old = await reviews(db_session)
    earliest = min(r.due_at for r in old)
    body = {'deaths': [{'event_id': e1['id'], 'animal_id': a.id}, {'event_id': e2['id'], 'animal_id': b.id}]}
    r = await client.post('/api/death-reviews', json=body, headers=auth('admin'))
    assert r.status_code == 200, r.text
    group = r.json()
    assert group['is_group'] and len(group['deaths']) == 2
    assert datetime.fromisoformat(group['due_at']).replace(tzinfo=None) == earliest.replace(tzinfo=None)
    assert [x.id for x in await reviews(db_session)] == [group['id']]
    c = await cause(db_session)
    await save(client, group['id'], **{**FULL, 'confirmed_cause_id': c.id})
    assert (await client.post(f"/api/death-reviews/{group['id']}/submit", headers=auth('admin'))).status_code == 200
    for event, beast in ((e1, a), (e2, b)):
        row = await review_for(client, event['id'], beast.id)
        assert (row['review_id'], row['review_status']) == (group['id'], 'reviewed')
    listed = (await client.get('/api/deaths', params={'review_status': 'reviewed'}, headers=auth('viewer'))).json()
    assert listed['total'] == 2
    # A death already in a non-pending review cannot join another one.
    r = await client.post('/api/death-reviews', json={'deaths': body['deaths'][:1]}, headers=auth('admin'))
    assert r.status_code == 409
    r = await client.post('/api/death-reviews', json={'deaths': [body['deaths'][0]] * 2}, headers=auth('admin'))
    assert r.status_code == 422


# ------------------------------------------------------------------ actions, treatments

async def test_actions_tracked_after_submit(client, db_session):
    _, _, _, review_id = await logged_review(client, db_session)
    c = await cause(db_session)
    person = (await client.post('/api/people', json={'name': 'Juma', 'role': 'STAFF', 'farm_id': FARM_ID},
                                headers=auth('admin'))).json()
    r = await client.post(f'/api/death-reviews/{review_id}/actions', headers=auth('admin'),
                          json={'action': 'Spray paddock', 'owner_person_id': person['id'], 'due_date': '2026-03-20'})
    assert r.status_code == 200, r.text
    [action] = r.json()['actions']
    assert (action['status'], action['owner_name'], action['closed_at']) == ('OPEN', 'Juma', None)
    await save(client, review_id, **{**FULL, 'confirmed_cause_id': c.id})
    await client.post(f'/api/death-reviews/{review_id}/submit', headers=auth('admin'))
    url = f"/api/death-reviews/{review_id}/actions/{action['id']}"
    r = await client.put(url, json={'status': 'DONE'}, headers=auth('admin'))
    assert r.status_code == 200 and r.json()['actions'][0]['status'] == 'DONE' and r.json()['actions'][0]['closed_at']
    r = await client.put(url, json={'status': 'OPEN'}, headers=auth('admin'))
    assert r.json()['actions'][0]['closed_at'] is None
    assert (await client.put(url, json={'status': 'LATER'}, headers=auth('admin'))).status_code == 422
    assert [c['action'] for c in r.json()['changes']].count('ACTION') == 3


async def test_treatment_prefill_and_days_to_treatment(client, db_session):
    beast, _, _, review_id = await logged_review(client, db_session)
    db_session.add(FarmHealthEvent(location_id=FARM_ID, event_type=HealthEventType.DEWORMING, event_date=date(2026, 3, 8),
                                   species=SpeciesType.CATTLE, product_name='Albendazole', dosage='10 ml'))
    db_session.add(FarmHealthEvent(location_id=FARM_ID, event_type=HealthEventType.DIPPING, event_date=date(2026, 1, 1),
                                   species=SpeciesType.CATTLE, product_name='Too early'))
    db_session.add(AnimalNote(animal_id=beast.id, note_date=date(2026, 3, 7), note_type=NoteType.HEALTH, content='Off feed'))
    await db_session.commit()
    await save(client, review_id, first_sick_date='2026-03-06')
    pre = (await client.get(f'/api/death-reviews/{review_id}/treatment-prefill', headers=auth('admin'))).json()
    assert [(t['drug'], t['dose'], t['source']) for t in pre['treatments']] == [('Albendazole', '10 ml', 'HEALTH_LOG')]
    assert pre['health_notes'][0]['text'] == 'Off feed'
    treatment = {k: pre['treatments'][0][k] for k in ('drug', 'dose', 'treatment_date', 'source', 'source_ref')}
    r = await save(client, review_id, treatments=[treatment, {'drug': 'Oxytet', 'treatment_date': '2026-03-07'}])
    assert r.status_code == 200, r.text
    assert r.json()['days_sick_to_treatment'] == 1
    assert sorted(t['source'] for t in r.json()['treatments']) == ['HEALTH_LOG', 'MANUAL']
    assert (await save(client, review_id, treatments=[{'drug': ' '}])).status_code == 422


# ------------------------------------------------------------------ birth-loss reviews (manual only)

async def test_manual_stillbirth_review_from_cycle(client, db_session):
    dam = await animal(db_session, 'DAM-S')
    still = ReproductiveCycle(animal_id=dam.id, cycle_number=1, status=CS.CALVED, actual_calving_date=DAY,
                              calving_outcome=CalvingOutcome.STILLBIRTH)
    live = ReproductiveCycle(animal_id=dam.id, cycle_number=2, status=CS.CALVED, actual_calving_date=DAY,
                             calving_outcome=CalvingOutcome.LIVE_CALF)
    aborted = ReproductiveCycle(animal_id=dam.id, cycle_number=3, status=CS.ABORTED, actual_calving_date=DAY,
                                calving_outcome=CalvingOutcome.ABORTION, abortion_stage=AbortionStage.MID)
    db_session.add_all([still, live, aborted])
    await db_session.commit()
    r = await client.post('/api/death-reviews', json={'cycle_id': still.id}, headers=auth('admin'))
    assert r.status_code == 200, r.text
    item = r.json()['deaths'][0]
    assert (item['kind'], item['cycle_id'], item['tag'], item['dam_id']) == ('stillbirth', still.id, 'calf of DAM-S', dam.id)
    assert (await client.post('/api/death-reviews', json={'cycle_id': still.id}, headers=auth('admin'))).status_code == 409
    assert (await client.post('/api/death-reviews', json={'cycle_id': live.id}, headers=auth('admin'))).status_code == 422
    r = await client.post('/api/death-reviews', json={'cycle_id': aborted.id}, headers=auth('admin'))
    assert r.json()['deaths'][0]['kind'] == 'abortion'
    found = (await client.get('/api/death-reviews', params={'cycle_id': still.id}, headers=auth('viewer'))).json()
    assert len(found) == 1 and found[0]['deaths'][0]['cycle_id'] == still.id
    assert (await client.post('/api/death-reviews', json={}, headers=auth('admin'))).status_code == 422


# ------------------------------------------------------------------ reports use the confirmed cause

async def test_reports_use_confirmed_cause_and_drill_down_still_matches(client, db_session):
    logged, confirmed = await cause(db_session, 'Unknown illness'), await cause(db_session, 'Anthrax')
    a, b = await animal(db_session, 'C-1'), await animal(db_session, 'C-2')
    log = await make_daily_log(db_session, FARM_ID, DAY)
    event = (await post_event(client, log, **death(a, count=2, animal_tags='C-1, C-2',
                                                     cause_of_death_id=logged.id))).json()
    row = await review_for(client, event['id'], a.id)
    await save(client, row['review_id'], **{**FULL, 'confirmed_cause_id': confirmed.id})
    span = dict(date_from='2026-01-01', date_to='2026-12-31')
    before = (await client.get('/api/reports/mortality', params=span, headers=auth('viewer'))).json()['by_cause']
    assert [(c['cause_name'], c['count']) for c in before] == [('Unknown illness', 2)]  # drafts do not count
    await client.post(f"/api/death-reviews/{row['review_id']}/submit", headers=auth('admin'))
    report = (await client.get('/api/reports/mortality', params=span, headers=auth('viewer'))).json()
    assert sorted((c['cause_name'], c['count']) for c in report['by_cause']) == [('Anthrax', 1), ('Unknown illness', 1)]
    assert report['summary']['total_deaths'] == 2
    for c in report['by_cause']:
        listed = (await client.get('/api/deaths', params={**span, 'cause_id': c['cause_id']}, headers=auth('viewer'))).json()
        assert listed['total_head'] == c['count']
    year = (await client.get('/api/reports/mortality', params={'year': 2026, 'as_of': '2026-12-23'},
                             headers=auth('viewer'))).json()
    matrix = {m['cause_name']: m['total'] for m in year['cause_matrix']}
    assert matrix == {'Anthrax': 1, 'Unknown illness': 1}


# ------------------------------------------------------------------ people

async def test_people_crud_and_deactivate(client, db_session):
    r = await client.post('/api/people', json={'name': ' Dr Asha ', 'role': 'VET', 'phone': '255700'}, headers=auth('admin'))
    assert r.status_code == 200 and r.json()['name'] == 'Dr Asha'
    pid = r.json()['id']
    assert (await client.post('/api/people', json={'name': 'X', 'role': 'BOSS'}, headers=auth('admin'))).status_code == 422
    assert (await client.post('/api/people', json={'name': 'X', 'farm_id': 999}, headers=auth('admin'))).status_code == 422
    r = await client.put(f'/api/people/{pid}', json={'active': False}, headers=auth('admin'))
    assert r.status_code == 200 and r.json()['active'] is False
    assert (await client.get('/api/people', params={'active': True}, headers=auth('viewer'))).json() == []
    assert len((await client.get('/api/people', headers=auth('viewer'))).json()) == 1
    assert (await client.put('/api/people/999', json={'active': True}, headers=auth('admin'))).status_code == 404
    assert await db_session.scalar(select(func.count()).select_from(DeathReview)) == 0


# ------------------------------------------------------------------ REVIEWS_START_DATE (go-live)

async def test_deaths_logged_before_go_live_are_pre_review(client, db_session, monkeypatch):
    from services.herd_opening import eat_today
    monkeypatch.setenv('REVIEWS_START_DATE', (eat_today() + timedelta(days=1)).isoformat())
    a, b = await animal(db_session, 'OLD-1'), await animal(db_session, 'OLD-2')
    log = await make_daily_log(db_session, FARM_ID, DAY)
    event = (await post_event(client, log, **death(a))).json()
    assert await reviews(db_session) == []
    row = await review_for(client, event['id'], a.id)
    assert (row['review_id'], row['review_state'], row['review_status']) == (None, 'pre_review', 'unreviewed')
    record = (await client.get(f"/api/deaths/{event['id']}", headers=auth('viewer'))).json()
    assert record['review'] is None and record['death']['review_state'] == 'pre_review'
    # Editing an old death later (e.g. fixing its tags) still creates no review.
    r = await client.put(f"/api/events/{event['id']}", headers=auth('admin'), json={'animal_tags': 'OLD-1, OLD-2', 'count': 2})
    assert r.status_code == 200, r.text
    assert await reviews(db_session) == []
    # An admin may still open one by hand; it never counts as overdue.
    opened = (await client.post('/api/death-reviews', json={'deaths': [{'event_id': event['id'], 'animal_id': b.id}]},
                                headers=auth('admin'))).json()
    await db_session.execute(update(DeathReview).values(due_at=datetime.now(timezone.utc) - timedelta(days=30)))
    await db_session.commit()
    detail = (await client.get(f"/api/death-reviews/{opened['id']}", headers=auth('viewer'))).json()
    assert detail['pre_review'] and not detail['overdue']
    summary = (await client.get('/api/death-reviews/summary', headers=auth('viewer'))).json()
    assert (summary['pending'], summary['due'], summary['overdue']) == (1, 0, 0)
    assert (await client.get('/api/death-reviews', params={'status': 'overdue'}, headers=auth('viewer'))).json() == []
    assert not (await review_for(client, event['id'], b.id))['review_overdue']

    # From go-live on, new deaths get their review as usual.
    monkeypatch.setenv('REVIEWS_START_DATE', eat_today().isoformat())
    c = await animal(db_session, 'NEW-1')
    new = (await post_event(client, await make_daily_log(db_session, FARM_ID, date(2026, 3, 11)), **death(c))).json()
    row = await review_for(client, new['id'], c.id)
    assert row['review_id'] and row['review_state'] == 'pending'
    assert (await client.get(f"/api/death-reviews/{row['review_id']}", headers=auth('viewer'))).json()['pre_review'] is False


@pytest.mark.parametrize('value', [None, '', '23/12/2026'])
async def test_reviews_off_without_a_valid_start_date(client, db_session, monkeypatch, value):
    if value is None:
        monkeypatch.delenv('REVIEWS_START_DATE', raising=False)
    else:
        monkeypatch.setenv('REVIEWS_START_DATE', value)
    beast = await animal(db_session, 'OFF-1')
    event = (await post_event(client, await make_daily_log(db_session, FARM_ID, DAY), **death(beast))).json()
    assert await reviews(db_session) == []
    assert (await review_for(client, event['id'], beast.id))['review_state'] == 'pre_review'
