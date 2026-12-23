"""Cycle results (services/cycle_outcome.py): daily-log abortion close, bulk close, CSV preview,
derived result on cycle responses. SQLite in-memory."""
from datetime import date

import pytest
from sqlalchemy import select

from conftest import FARM_ID, auth, category_id, make_daily_log, post_event
from models import (AbortionStage, Animal, AnimalAcquisitionType, AnimalSex, AnimalStatus, CalvingOutcome,
                    DailyLog, Event, EventType, PDResult, ReproductiveCycle, ReproductiveCycleChange,
                    ReproductiveCycleStatus as CS, ReproductiveEvent, ReproductiveEventType, SpeciesType, User)

pytestmark = pytest.mark.asyncio
CATTLE = SpeciesType.CATTLE


async def animal(db, tag, sex=AnimalSex.FEMALE, category="Koo", **kw):
    a = Animal(tag_number=tag, species=CATTLE, category_id=await category_id(db, CATTLE, category),
               location_id=FARM_ID, sex=sex, acquisition_type=AnimalAcquisitionType.BOUGHT,
               acquisition_date=date(2020, 1, 1), birth_date=kw.pop("birth_date", date(2018, 1, 1)),
               status=AnimalStatus.ACTIVE, **kw)
    db.add(a)
    await db.commit()
    return a


async def pregnant_cycle(db, dam, number=1, service=date(2025, 1, 10), **kw):
    c = ReproductiveCycle(animal_id=dam.id, cycle_number=number, service_date=service,
                          expected_calving_date=kw.pop("expected", date(2025, 10, 20)),
                          pd_check_date=kw.pop("pd_date", date(2025, 3, 1)), pd_result=PDResult.PREGNANT,
                          pd_months_pregnant=2, status=CS.PREGNANT, **kw)
    db.add(c)
    await db.commit()
    return c


async def fresh(db, model, id_):
    return await db.get(model, id_, populate_existing=True)


async def changes(db, cycle_id):
    return (await db.execute(select(ReproductiveCycleChange).where(
        ReproductiveCycleChange.cycle_id == cycle_id).order_by(ReproductiveCycleChange.id))).scalars().all()


async def test_daily_log_abortion_closes_open_cycle_and_delete_reverts(client, db_session):
    dam = await animal(db_session, "MUM")
    cycle = await pregnant_cycle(db_session, dam, service=date(2026, 3, 1), expected=date(2026, 12, 9))
    log = await make_daily_log(db_session, FARM_ID, date(2026, 6, 15))
    r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False,
                         abortion_stage="mid", mother_tag="MUM")
    assert r.status_code == 200 and not r.json()["sync_warnings"], r.text
    c = await fresh(db_session, ReproductiveCycle, cycle.id)
    assert (c.status, c.calving_outcome, c.actual_calving_date, c.abortion_stage) == (
        CS.ABORTED, CalvingOutcome.ABORTION, date(2026, 6, 15), AbortionStage.MID)
    [log_row] = await changes(db_session, cycle.id)
    assert (log_row.source, log_row.before["status"], log_row.after["status"]) == ("daily_log", "PREGNANT", "ABORTED")
    assert (await fresh(db_session, Animal, dam.id)).reproductive_status == "open"
    hist = await client.get(f"/api/animals/{dam.id}/reproductive-history", headers=auth("viewer"))
    assert [x["result"] for x in hist.json()["cycles"]] == ["ABORTED"]

    # Deleting the daily-log abortion puts the cycle back as it was (and logs that too).
    d = await client.delete(f"/api/events/{r.json()['id']}", headers=auth("admin"))
    assert d.status_code == 200, d.text
    c = await fresh(db_session, ReproductiveCycle, cycle.id)
    assert (c.status, c.calving_outcome, c.actual_calving_date) == (CS.PREGNANT, None, None)
    rows = await changes(db_session, cycle.id)
    assert [x.source for x in rows] == ["daily_log", "revert"]
    assert all(x.changed_by is not None for x in rows)  # the undo row carries the deleting user


async def test_daily_log_abortion_without_open_cycle_creates_aborted_cycle(client, db_session):
    dam = await animal(db_session, "MUM")
    log = await make_daily_log(db_session, FARM_ID, date(2026, 6, 15))
    r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False,
                         abortion_stage="early", animal_tags="MUM")
    assert r.status_code == 200, r.text
    [c] = (await db_session.execute(select(ReproductiveCycle).where(ReproductiveCycle.animal_id == dam.id))).scalars().all()
    assert (c.status, c.actual_calving_date) == (CS.ABORTED, date(2026, 6, 15))
    # Report a single abortion: the event and its cycle are the same abortion.
    rep = await client.get("/api/reports/abortions", headers=auth("viewer"))
    assert rep.status_code == 200 and rep.json()["summary"]["total"] == 1, rep.text


async def test_bulk_calved_creates_calving_and_updates_dam(client, db_session):
    dam = await animal(db_session, "OLD-COW", last_calving_date=date(2024, 1, 5))
    cycle = await pregnant_cycle(db_session, dam)
    cand = await client.get("/api/cycle-outcomes/candidates", headers=auth("admin"))
    assert cand.status_code == 200, cand.text
    [row] = cand.json()["rows"]
    assert (row["cycle_id"], row["dam_tag"], row["calf_linked"]) == (cycle.id, "OLD-COW", False)
    assert (await client.get("/api/cycle-outcomes/candidates", headers=auth("data_entry"))).status_code == 403

    r = await client.post("/api/cycle-outcomes/apply", headers=auth("admin"), json={"items": [{
        "cycle_id": cycle.id, "result": "CALVED", "event_date": "2025-10-25", "calf_temp": True,
        "calf_sex": "female", "note": "found with calf"}]})
    assert r.status_code == 200 and r.json() == {"saved": [cycle.id], "failed": []}, r.text
    c = await fresh(db_session, ReproductiveCycle, cycle.id)
    assert (c.status, c.calving_outcome, c.actual_calving_date) == (CS.CALVED, CalvingOutcome.LIVE_CALF, date(2025, 10, 25))
    calf = await db_session.get(Animal, c.calf_animal_id)
    assert (calf.dam_id, calf.birth_date, calf.is_temp_tag, calf.sex) == (dam.id, date(2025, 10, 25), True, AnimalSex.FEMALE)
    d = await fresh(db_session, Animal, dam.id)
    assert (d.last_calving_date, d.lifetime_calvings, c.calving_interval_days) == (date(2025, 10, 25), 1, None)  # a stored date is not a prior CALVED cycle
    [log_row] = await changes(db_session, cycle.id)
    assert (log_row.source, log_row.note, log_row.before["status"], log_row.after["status"]) == (
        "bulk", "found with calf", "PREGNANT", "CALVED")
    assert log_row.changed_by is not None and log_row.changed_at is not None
    # Now it has a result: no longer a candidate, and a second close is refused.
    assert (await client.get("/api/cycle-outcomes/candidates", headers=auth("admin"))).json()["rows"] == []
    again = await client.post("/api/cycle-outcomes/apply", headers=auth("admin"),
                              json={"items": [{"cycle_id": cycle.id, "result": "OPEN"}]})
    assert again.json()["failed"][0]["cycle_id"] == cycle.id
    report = await client.get("/api/reports/calving?date_from=2025-01-01&date_to=2025-12-31", headers=auth("viewer"))
    assert report.json()["summary"]["born"] == 1


async def test_bulk_links_existing_calf_and_closes_open_unknown(client, db_session):
    a = await animal(db_session, "A")
    b = await animal(db_session, "B", reproductive_status="pregnant", months_pregnant=4)
    e = await animal(db_session, "E")
    calf = await animal(db_session, "KID-1", sex=AnimalSex.MALE, category="Ndama Dume", birth_date=date(2025, 10, 1))
    ca, cb, ce = [await pregnant_cycle(db_session, x) for x in (a, b, e)]
    r = await client.post("/api/cycle-outcomes/apply", headers=auth("admin"), json={"items": [
        {"cycle_id": ca.id, "result": "CALVED", "event_date": "2025-10-01", "calf_tag": "kid-1"},
        {"cycle_id": cb.id, "result": "UNKNOWN", "note": "sold before check"},
        {"cycle_id": ce.id, "result": "ABORTED"},  # missing date: fails alone
    ]})
    assert r.status_code == 200, r.text
    assert r.json()["saved"] == [ca.id, cb.id] and r.json()["failed"][0]["cycle_id"] == ce.id
    assert (await fresh(db_session, Animal, calf.id)).dam_id == a.id
    c = await db_session.get(ReproductiveCycle, ca.id)
    assert c.calf_animal_id == calf.id and c.status == CS.CALVED
    c = await db_session.get(ReproductiveCycle, cb.id)
    assert (c.closed_result, c.status) == ("UNKNOWN", CS.OPEN)
    assert (await db_session.get(Animal, b.id)).reproductive_status == "unknown"
    assert (await db_session.get(ReproductiveCycle, ce.id)).status == CS.PREGNANT
    assert await changes(db_session, ce.id) == []


async def test_csv_preview_flags_unknown_tags(client, db_session):
    dam = await animal(db_session, "0012")
    await pregnant_cycle(db_session, dam)
    idle = await animal(db_session, "IDLE")  # no cycle in progress
    csv_text = ("dam_tag,result,date,calf_tag,note\n"
                '="0012",calved,2025-10-20,,ok\n'
                "NOPE,OPEN,,,\n"
                "IDLE,UNKNOWN,,,\n"
                "0012,aborted,2025-07-01,,dup\n"
                "0012,MAYBE,,,\n")
    r = await client.post("/api/cycle-outcomes/csv-preview", headers=auth("admin"),
                          files={"file": ("close.csv", csv_text.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["matched"], body["unmatched"]) == (1, 4)
    rows = {x["row"]: x for x in body["rows"]}
    assert rows[2]["status"] == "matched" and rows[2]["dam_id"] == dam.id and rows[2]["result"] == "CALVED"
    assert "Unknown dam tag." in rows[3]["problems"]
    assert "Dam has no cycle in progress." in rows[4]["problems"] and rows[4]["dam_id"] == idle.id
    assert rows[5]["problems"] == ["Same dam as row 2."]
    assert any("Result must be" in p for p in rows[6]["problems"])
    # Nothing was saved by the preview.
    assert (await db_session.execute(select(ReproductiveCycleChange))).scalars().all() == []


async def test_cycle_response_result_for_each_state(client, db_session):
    dam = await animal(db_session, "MANY")
    rows = [
        dict(cycle_number=1, actual_calving_date=date(2023, 3, 1), calving_outcome=CalvingOutcome.LIVE_CALF, status=CS.CALVED),
        dict(cycle_number=2, actual_calving_date=date(2023, 12, 1), calving_outcome=CalvingOutcome.ABORTION,
             abortion_stage=AbortionStage.LATE, status=CS.ABORTED),
        dict(cycle_number=3, pd_check_date=date(2024, 3, 1), pd_result=PDResult.OPEN, status=CS.OPEN),
        dict(cycle_number=4, status=CS.OPEN, closed_result="UNKNOWN"),
        dict(cycle_number=5, service_date=date(2025, 1, 1), expected_calving_date=date(2025, 10, 10), status=CS.SERVED),
        dict(cycle_number=6, service_date=date(2099, 1, 1), expected_calving_date=date(2099, 10, 10), status=CS.SERVED),
    ]
    db_session.add_all(ReproductiveCycle(animal_id=dam.id, **r) for r in rows)
    await db_session.commit()
    r = await client.get(f"/api/animals/{dam.id}/reproductive-history", headers=auth("viewer"))
    got = [(c["result"], c["overdue"]) for c in r.json()["cycles"]]
    assert got == [("CALVED", False), ("ABORTED", False), ("OPEN", False), ("UNKNOWN", False),
                   ("IN_PROGRESS", True), ("IN_PROGRESS", False)]


async def test_birth_skips_cycle_closed_as_unknown(client, db_session):
    from services.cycle_outcome import find_open_cycle
    dam = await animal(db_session, "SKIP")
    closed = ReproductiveCycle(animal_id=dam.id, cycle_number=1, status=CS.OPEN, closed_result="UNKNOWN")
    db_session.add(closed)
    await db_session.commit()
    assert await find_open_cycle(db_session, dam.id) is None


async def test_abortion_with_unresolvable_dam_is_rejected_and_nothing_saved(client, db_session):
    await animal(db_session, "BULL-1", sex=AnimalSex.MALE, category="Ndama Dume")
    log = await make_daily_log(db_session, FARM_ID, date(2026, 6, 15))
    for tags, word in (({"mother_tag": "GHOST"}, "no registered animal"), ({"animal_tags": "BULL-1"}, "not a female")):
        r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False, **tags)
        assert r.status_code == 422 and word in r.json()["detail"], r.text
    # Batch create: the whole daily log is refused, not saved half-done.
    body = {"location_id": FARM_ID, "log_date": "2026-06-16", "events": [
        {"event_type": "abortion", "species": "cattle", "count": 1, "is_stock_event": False, "mother_tag": "GHOST"}]}
    r = await client.post("/api/daily-logs", json=body, headers=auth("admin"))
    assert r.status_code == 422, r.text
    assert (await db_session.execute(select(Event))).scalars().all() == []
    assert (await db_session.execute(select(DailyLog).where(DailyLog.log_date == date(2026, 6, 16)))).first() is None
    assert (await db_session.execute(select(ReproductiveCycle))).scalars().all() == []


async def test_untagged_abortion_waits_for_dam_tag_then_closes_cycle(client, db_session):
    dam = await animal(db_session, "RETAGGED")
    cycle = await pregnant_cycle(db_session, dam, service=date(2026, 3, 1), expected=date(2026, 12, 9))
    log = await make_daily_log(db_session, FARM_ID, date(2026, 12, 1))
    r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False,
                         abortion_stage="late")
    assert r.status_code == 200, r.text
    todo = (await client.get("/api/animals/to-tag", headers=auth("viewer"))).json()
    [row] = todo["pending_abortions"]
    assert row["event_id"] == r.json()["id"] and todo["abortion_retag_days"] == 30
    assert (await fresh(db_session, ReproductiveCycle, cycle.id)).status == CS.PREGNANT
    # Adding her (new) tag to the event closes the cycle in the same save.
    bad = await client.put(f"/api/events/{row['event_id']}", json={"mother_tag": "NOPE"}, headers=auth("data_entry"))
    assert bad.status_code == 422
    ok = await client.put(f"/api/events/{row['event_id']}", json={"mother_tag": "retagged"}, headers=auth("data_entry"))
    assert ok.status_code == 200, ok.text
    c = await fresh(db_session, ReproductiveCycle, cycle.id)
    assert (c.status, c.actual_calving_date, c.abortion_stage) == (CS.ABORTED, date(2026, 12, 1), AbortionStage.LATE)
    assert (await client.get("/api/animals/to-tag", headers=auth("viewer"))).json()["pending_abortions"] == []


async def test_change_log_requires_a_user(db_session):
    from services.cycle_outcome import log_change
    with pytest.raises(ValueError):
        log_change(db_session, 1, 1, None, {}, user_id=None, source="bulk")


async def test_csv_optional_columns_stillbirth_and_temp_calf(client, db_session):
    still = await animal(db_session, "STILL")
    temp = await animal(db_session, "TEMPMUM")
    bad = await animal(db_session, "BADROW")
    c_still, c_temp, _ = [await pregnant_cycle(db_session, x) for x in (still, temp, bad)]
    csv_text = ("dam_tag,result,date,calf_tag,note,outcome,abortion_stage,calf_sex,calf_temp\n"
                "STILL,CALVED,2025-10-21,,,stillbirth,,,\n"
                "TEMPMUM,CALVED,2025-10-22,,,,,male,yes\n"
                "BADROW,CALVED,2025-10-23,,,twins,,,maybe\n")
    r = await client.post("/api/cycle-outcomes/csv-preview", headers=auth("admin"),
                          files={"file": ("c.csv", csv_text.encode(), "text/csv")})
    body = r.json()
    assert (body["matched"], body["unmatched"]) == (2, 1), body
    rows = {x["dam_tag"]: x for x in body["rows"]}
    assert (rows["STILL"]["outcome"], rows["TEMPMUM"]["outcome"]) == ("STILLBIRTH", "LIVE_CALF")
    assert (rows["TEMPMUM"]["calf_temp"], rows["TEMPMUM"]["calf_sex"]) == (True, "male")
    assert len(rows["BADROW"]["problems"]) == 2  # bad outcome, bad calf_temp
    items = [dict(cycle_id=x["cycle_id"], result=x["result"], event_date=x["date"], outcome=x["outcome"],
                  calf_temp=x["calf_temp"], calf_sex=x["calf_sex"]) for x in body["rows"] if x["status"] == "matched"]
    saved = await client.post("/api/cycle-outcomes/apply", headers=auth("admin"), json={"source": "csv", "items": items})
    assert saved.json()["failed"] == [], saved.text
    assert (await fresh(db_session, ReproductiveCycle, c_still.id)).calving_outcome == CalvingOutcome.STILLBIRTH
    c = await fresh(db_session, ReproductiveCycle, c_temp.id)
    calf = await db_session.get(Animal, c.calf_animal_id)
    assert (calf.is_temp_tag, calf.sex, calf.dam_id) == (True, AnimalSex.MALE, temp.id)


async def test_abortion_backfill_is_idempotent(db_session):
    from services.abortion_backfill import backfill_abortions
    open_dam = await animal(db_session, "OPENCYC")
    late = await animal(db_session, "LATECYC")
    solo = await animal(db_session, "SOLO")
    c_open = await pregnant_cycle(db_session, open_dam, service=date(2025, 1, 10))
    c_late = await pregnant_cycle(db_session, late, service=date(2025, 9, 1))  # started after the abortion
    log = await make_daily_log(db_session, FARM_ID, date(2025, 6, 1))
    # Past events saved before strict closes existed (written directly, as the old code did).
    db_session.add_all([
        Event(daily_log_id=log, event_type=EventType.ABORTION, species=CATTLE, count=1, is_stock_event=False,
              mother_tag="OPENCYC", abortion_stage=AbortionStage.MID),
        Event(daily_log_id=log, event_type=EventType.ABORTION, species=CATTLE, count=1, is_stock_event=False,
              animal_tags="LATECYC"),
        Event(daily_log_id=log, event_type=EventType.ABORTION, species=CATTLE, count=2, is_stock_event=False),
        Event(daily_log_id=log, event_type=EventType.ABORTION, species=CATTLE, count=1, is_stock_event=False,
              mother_tag="WHO"),
        ReproductiveEvent(animal_id=solo.id, event_type=ReproductiveEventType.ABORTION, event_date=date(2025, 7, 1)),
        ReproductiveEvent(animal_id=open_dam.id, event_type=ReproductiveEventType.ABORTION, event_date=date(2025, 6, 1)),
    ])
    await db_session.commit()
    first = await backfill_abortions(db_session)
    await db_session.commit()
    assert (first["closed"], first["created"], first["skipped"]) == (1, 2, 3), first
    assert first["skipped_reasons"] == {"no dam tag (untagged abortion)": 1, "dam tag not registered": 1,
                                        "already recorded on that date": 1}
    c = await fresh(db_session, ReproductiveCycle, c_open.id)
    assert (c.status, c.actual_calving_date, c.abortion_stage) == (CS.ABORTED, date(2025, 6, 1), AbortionStage.MID)
    assert (await fresh(db_session, ReproductiveCycle, c_late.id)).status == CS.PREGNANT
    created = (await db_session.execute(select(ReproductiveCycle).where(
        ReproductiveCycle.source == "BACKFILL"))).scalars().all()
    assert sorted(x.animal_id for x in created) == sorted([late.id, solo.id])
    logs = (await db_session.execute(select(ReproductiveCycleChange))).scalars().all()
    system = await db_session.scalar(select(User).where(User.phone == "system"))
    assert system.is_active is False and {x.changed_by for x in logs} == {system.id}
    assert {x.source for x in logs} == {"BACKFILL"}

    second = await backfill_abortions(db_session)
    await db_session.commit()
    assert (second["closed"], second["created"]) == (0, 0) and second["skipped"] == 6
    assert len((await db_session.execute(select(ReproductiveCycleChange))).scalars().all()) == len(logs)
