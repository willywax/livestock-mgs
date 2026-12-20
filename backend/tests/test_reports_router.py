"""Reproduction reports (/api/reports/calving, /reproductive-status, /abortions). SQLite in-memory."""
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import FARM_ID, auth, category_id, make_daily_log, make_location, post_event
from models import (
    AbortionStage, Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalIdentifierType, AnimalSex,
    AnimalStatus, CalvingOutcome, ReproductiveCycle, ReproductiveCycleStatus as CS, ReproductiveEvent,
    ReproductiveEventType, SpeciesType, Event, EventType,
)

pytestmark = pytest.mark.asyncio
CATTLE = SpeciesType.CATTLE
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """Pin the reproductive-status report's 'today' so CALVED/OVERDUE windows are deterministic."""
    import reports_router
    monkeypatch.setattr(reports_router, "_today", lambda: TODAY)


async def animal(db, tag, sex=AnimalSex.FEMALE, species=CATTLE, loc=FARM_ID, **kw):
    cat = await category_id(db, species)
    a = Animal(tag_number=tag, species=species, category_id=cat, location_id=loc, sex=sex,
               acquisition_type=AnimalAcquisitionType.BORN, acquisition_date=date(2022, 1, 1),
               status=kw.pop("status", AnimalStatus.ACTIVE), **kw)
    db.add(a)
    await db.commit()
    return a.id


async def cycle(db, animal_id, number=1, **kw):
    c = ReproductiveCycle(animal_id=animal_id, cycle_number=number, **kw)
    db.add(c)
    await db.commit()
    return c.id


async def get(client, url, role="viewer"):
    return await client.get(url, headers=auth(role))


@pytest.mark.parametrize("path", ["/api/reports/calving", "/api/reports/reproductive-status", "/api/reports/abortions"])
async def test_requires_auth(client, path):
    assert (await client.get(path)).status_code == 403
    assert (await client.get(path, headers={"Authorization": "Bearer nope"})).status_code == 401
    for role in ("admin", "data_entry", "viewer"):
        assert (await get(client, path, role)).status_code == 200


async def test_existing_report_routes_not_shadowed(client):
    # sales needs date_from/date_to (422 without) - proves the original route still answers, not ours.
    assert (await get(client, "/api/reports/sales")).status_code == 422
    assert (await get(client, "/api/reports/mortality")).status_code in (200, 422)
    assert (await get(client, "/api/reports/daily")).status_code in (200, 422)


async def test_calving_report(client, db_session):
    other_loc = await make_location(db_session, "Other")
    dam1 = await animal(db_session, "D1")
    dam2 = await animal(db_session, "D2")
    dam_goat = await animal(db_session, "G1", species=SpeciesType.GOAT, loc=other_loc)
    calf = await animal(db_session, "CALF1", sex=AnimalSex.MALE, status=AnimalStatus.DEAD)
    db_session.add_all([
        AnimalIdentifier(animal_id=dam1, id_type=AnimalIdentifierType.EID, id_value="EID-1"),
        AnimalIdentifier(animal_id=dam1, id_type=AnimalIdentifierType.VISUAL_TAG, id_value="OLD", is_active=False),
        AnimalIdentifier(animal_id=calf, id_type=AnimalIdentifierType.UHF_TAG, id_value="UHF-C"),
    ])
    await db_session.commit()
    day = lambda d: dict(actual_calving_date=date(2024, 1, d), status=CS.CALVED)  # noqa: E731
    await cycle(db_session, dam1, 1, calving_outcome=CalvingOutcome.LIVE_CALF, calf_animal_id=calf,
                calf_sex=AnimalSex.MALE, calving_interval_days=380, **day(10))
    await cycle(db_session, dam1, 2, calving_outcome=CalvingOutcome.STILLBIRTH, **day(20))
    await cycle(db_session, dam2, 1, calving_outcome=CalvingOutcome.ASSISTED_LIVE, **day(15))
    await cycle(db_session, dam2, 2, calving_outcome=CalvingOutcome.ASSISTED_DEAD, **day(5))
    await cycle(db_session, dam2, 3, calving_outcome=CalvingOutcome.ABORTION, **day(25))  # excluded
    await cycle(db_session, dam_goat, 1, calving_outcome=CalvingOutcome.LIVE_CALF, **day(12))
    await cycle(db_session, dam1, 3, calving_outcome=CalvingOutcome.LIVE_CALF, status=CS.PREGNANT)  # no date: excluded

    body = (await get(client, "/api/reports/calving")).json()
    assert body["summary"] == {"total": 5, "live": 3, "stillbirths": 1, "assisted": 2}
    assert [r["calved_date"] for r in body["rows"]] == [f"2024-01-{d}" for d in ("20", "15", "12", "10", "05")]
    first_live = next(r for r in body["rows"] if r["calved_date"] == "2024-01-10")
    assert first_live["dam_tag"] == "D1" and first_live["dam_tags"] == [{"id_type": "EID", "id_value": "EID-1"}]
    assert first_live["calf_tag"] == "CALF1" and first_live["calf_tags"] == [{"id_type": "UHF_TAG", "id_value": "UHF-C"}]
    assert first_live["calving_outcome"] == "LIVE_CALF" and first_live["calving_interval_days"] == 380
    assert first_live["calf_sex"] == "male" and first_live["calf_status"] == "dead"
    assert first_live["location_name"] and first_live["species"] == "cattle"

    only_goat = (await get(client, f"/api/reports/calving?location_id={other_loc}")).json()
    assert only_goat["summary"]["total"] == 1 and only_goat["rows"][0]["dam_tag"] == "G1"
    assert (await get(client, "/api/reports/calving?species=goat")).json()["summary"]["total"] == 1
    ranged = (await get(client, "/api/reports/calving?date_from=2024-01-10&date_to=2024-01-15")).json()
    assert ranged["summary"]["total"] == 3
    assert (await get(client, "/api/reports/calving?date_from=2024-02-01&date_to=2024-01-01")).status_code == 400
    assert (await get(client, "/api/reports/calving?species=dragon")).status_code == 422


async def test_calving_report_includes_calf_linked_to_dam_without_cycle(client, db_session):
    """A calf whose dam is known (animals.mother_tag) but has no reproductive_cycles row still counts."""
    dam = await animal(db_session, "DAM-X")
    # Earlier calving recorded as a cycle with a missing outcome and no stored interval.
    await cycle(db_session, dam, 1, actual_calving_date=date(2023, 3, 1), status=CS.CALVED)
    calf = await animal(db_session, "CALF-X", sex=AnimalSex.MALE, mother_tag=" dam-x ",
                        birth_date=date(2024, 3, 1))

    body = (await get(client, "/api/reports/calving?species=Cattle")).json()
    assert body["summary"] == {"total": 2, "live": 1, "stillbirths": 0, "assisted": 0}
    new, old = body["rows"]
    assert new["calved_date"] == "2024-03-01" and new["dam_tag"] == "DAM-X"
    assert new["calf_tag"] == "CALF-X" and new["calf_sex"] == "male" and new["calf_status"] == "active"
    assert new["calving_outcome"] == "LIVE_CALF" and new["calving_interval_days"] == 366
    assert new["dam_tags"] == [{"id_type": "TAG_NUMBER", "id_value": "DAM-X"}]
    assert new["calf_tags"] == [{"id_type": "TAG_NUMBER", "id_value": "CALF-X"}]
    assert old["calved_date"] == "2023-03-01" and old["calving_outcome"] == "UNKNOWN"
    assert old["calving_interval_days"] is None and old["calf_tag"] is None
    # Calf already linked to a cycle is reported once, through the cycle.
    await cycle(db_session, dam, 2, actual_calving_date=date(2024, 3, 1), calf_animal_id=calf,
                calving_outcome=CalvingOutcome.ASSISTED_LIVE, status=CS.CALVED)
    again = (await get(client, "/api/reports/calving?date_from=2024-01-01")).json()
    assert again["summary"] == {"total": 1, "live": 1, "stillbirths": 0, "assisted": 1}
    assert again["rows"][0]["calving_interval_days"] == 366  # previous calving lies outside the range


async def test_calving_report_includes_daily_log_birth(client, db_session):
    """Births recorded only through the daily log (no cycle, no mother_tag on the calf) are reported."""
    dam = await animal(db_session, "MUM")
    cat = await category_id(db_session, CATTLE)
    log = await make_daily_log(db_session, FARM_ID, date(2026, 11, 1))
    r = await post_event(client, log, event_type="birth", species="cattle", count=1, category_id=cat,
                         mother_tag="MUM", offspring=[dict(outcome="LIVE", tag="KID-1", sex="female")])
    assert r.status_code == 200 and not r.json()["sync_warnings"], r.text

    body = (await get(client, "/api/reports/calving")).json()
    assert body["summary"]["total"] == 1 and body["summary"]["live"] == 1
    row = body["rows"][0]
    assert (row["dam_tag"], row["calf_tag"], row["calved_date"]) == ("MUM", "KID-1", "2026-11-01")
    assert row["calving_outcome"] == "LIVE_CALF"
    # The same calving also entered as a cycle on the same date is not double counted.
    # The daily-log save already created the single cycle and calf link.
    body = (await get(client, "/api/reports/calving")).json()
    assert body["summary"]["total"] == 1
    assert body["rows"][0]["calf_tag"] == "KID-1"  # the cycle had no calf: the event's calf fills it


async def test_calving_report_includes_standalone_and_unlinked_births(client, db_session):
    """Reproduction-page CALVING events, and daily-log births saved before the dam was registered."""
    cat = await category_id(db_session, CATTLE)
    log = await make_daily_log(db_session, FARM_ID, date(2026, 10, 5))
    # Legacy count-only data is still reportable, but new writes require a registered dam.
    db_session.add(Event(daily_log_id=log, event_type=EventType.BIRTH, species=CATTLE,
                         count=1, category_id=cat, mother_tag='Late-Cow', offspring_tags='LC-CALF'))
    await animal(db_session, 'LC-CALF', mother_tag='LATE-COW', birth_date=date(2026, 10, 5))
    late = await animal(db_session, "LATE-COW")
    cow = await animal(db_session, "SOLO")
    db_session.add_all([
        ReproductiveEvent(animal_id=cow, event_type=ReproductiveEventType.CALVING,
                          event_date=date(2025, 2, 1), calving_outcome="stillbirth"),
        ReproductiveEvent(animal_id=cow, event_type=ReproductiveEventType.CALVING,
                          event_date=date(2026, 2, 1), calving_outcome="live"),
        ReproductiveEvent(animal_id=late, event_type=ReproductiveEventType.CALVING,
                          event_date=date(2026, 10, 5)),  # same calving as the daily-log birth
        ReproductiveEvent(animal_id=cow, event_type=ReproductiveEventType.PD_TEST, event_date=date(2026, 5, 1)),
    ])
    await db_session.commit()

    body = (await get(client, "/api/reports/calving")).json()
    assert body["summary"] == {"total": 3, "live": 2, "stillbirths": 1, "assisted": 0}
    rows = {(r["dam_tag"], r["calved_date"]): r for r in body["rows"]}
    assert set(rows) == {("LATE-COW", "2026-10-05"), ("SOLO", "2026-02-01"), ("SOLO", "2025-02-01")}
    assert rows[("LATE-COW", "2026-10-05")]["calf_tag"] == "LC-CALF"
    assert rows[("LATE-COW", "2026-10-05")]["calving_outcome"] == "LIVE_CALF"
    solo = rows[("SOLO", "2026-02-01")]
    assert solo["calving_outcome"] == "LIVE_CALF" and solo["calving_interval_days"] == 365
    assert solo["calf_tag"] is None and rows[("SOLO", "2025-02-01")]["calving_outcome"] == "STILLBIRTH"


async def test_reproductive_status_report(client, db_session):
    cows = {t: await animal(db_session, t) for t in ("A", "B", "C", "D")}
    await animal(db_session, "BULL", sex=AnimalSex.MALE)
    db_session.add(AnimalIdentifier(animal_id=cows["A"], id_type=AnimalIdentifierType.BRANDING_MARK, id_value="BR"))
    await db_session.commit()
    t = lambda h: datetime(2024, 1, 1, h, tzinfo=timezone.utc)  # noqa: E731
    # A: older OPEN cycle then newer PREGNANT cycle -> latest wins
    await cycle(db_session, cows["A"], 1, status=CS.OPEN, created_at=t(1))
    await cycle(db_session, cows["A"], 2, status=CS.PREGNANT, created_at=t(2),
                expected_calving_date=date(2027, 1, 1), calving_interval_days=400)
    await cycle(db_session, cows["B"], 1, status=CS.SERVED)
    await cycle(db_session, cows["C"], 1, status=CS.CALVED)
    # D has no cycle -> unknown

    body = (await get(client, "/api/reports/reproductive-status")).json()
    assert body["summary"]["total"] == 4  # females only
    assert body["summary"]["by_status"] == {"OPEN": 0, "SERVED": 1, "PREGNANT": 1, "CALVED": 1, "ABORTED": 0, "OVERDUE": 0,
                                            "unknown": 1}
    assert [r["tag_number"] for r in body["rows"]] == ["A", "B", "C", "D"]
    a = body["rows"][0]
    assert a["cycle_status"] == "PREGNANT" and a["expected_calving_date"] == "2027-01-01"
    assert a["calving_interval_days"] == 400 and a["tags"] == [{"id_type": "BRANDING_MARK", "id_value": "BR"}]
    assert body["rows"][3]["cycle_status"] is None

    filtered = (await get(client, "/api/reports/reproductive-status?status=pregnant, SERVED")).json()
    assert [r["tag_number"] for r in filtered["rows"]] == ["A", "B"]
    assert filtered["summary"]["total"] == 2
    assert (await get(client, "/api/reports/reproductive-status?status=OPEN")).json()["rows"] == []  # A's OPEN is stale
    assert (await get(client, "/api/reports/reproductive-status?status=BOGUS")).status_code == 400



async def test_reproductive_status_filter_uses_animal_state_without_cycles(client, db_session):
    """Females with no cycle take their status from the animal record (kept by daily-log and
    Reproduction-page events), so filtering by status finds them."""
    await animal(db_session, "P", reproductive_status="pregnant", months_pregnant=4, last_pd_date=date(2026, 9, 1))
    await animal(db_session, "O", reproductive_status="open", last_pd_date=date(2026, 9, 1))
    await animal(db_session, "K2", reproductive_status="open", last_calving_date=date(2025, 1, 1),
                 last_pd_date=date(2025, 6, 1))  # PD after the calving found her open again
    await animal(db_session, "U")  # default 'unknown'
    mum = await animal(db_session, "MUM", reproductive_status="pregnant")
    await cycle(db_session, mum, 1, status=CS.SERVED)  # a cycle, when present, still wins

    body = (await get(client, "/api/reports/reproductive-status")).json()
    assert body["summary"]["by_status"] == {"OPEN": 2, "SERVED": 1, "PREGNANT": 1, "CALVED": 0, "ABORTED": 0,
                                            "OVERDUE": 0, "unknown": 1}
    status = {r["tag_number"]: (r["cycle_status"], r["status_source"]) for r in body["rows"]}
    assert status == {"P": ("PREGNANT", "animal"), "O": ("OPEN", "animal"), "K2": ("OPEN", "animal"),
                      "U": (None, None), "MUM": ("SERVED", "cycle")}
    for q, want in (("PREGNANT", ["P"]), ("OPEN", ["K2", "O"]), ("pregnant,open", ["K2", "O", "P"])):
        rows = (await get(client, f"/api/reports/reproductive-status?status={q}")).json()["rows"]
        assert [r["tag_number"] for r in rows] == want, q


async def test_reproductive_status_calved_from_daily_log_birth(client, db_session):
    await animal(db_session, "MUM", reproductive_status="pregnant", months_pregnant=8,
                 last_pd_date=date(2026, 3, 1))
    cat = await category_id(db_session, CATTLE)
    log = await make_daily_log(db_session, FARM_ID, date(2026, 11, 1))
    r = await post_event(client, log, event_type="birth", species="cattle", count=1, category_id=cat,
                         mother_tag="MUM", offspring=[dict(outcome="LIVE", tag="KID-1", sex="female")])
    assert r.status_code == 200 and not r.json()["sync_warnings"], r.text
    rows = (await get(client, "/api/reports/reproductive-status?status=CALVED")).json()["rows"]
    assert [(r["tag_number"], r["last_calving_date"]) for r in rows] == [("MUM", "2026-11-01")]
    assert (await get(client, "/api/reports/reproductive-status?status=PREGNANT")).json()["rows"] == []


def at(d):
    return datetime(d.year, d.month, d.day, 9, tzinfo=timezone.utc)


async def statuses(client, query=""):
    body = (await get(client, f"/api/reports/reproductive-status{query}")).json()
    return {r["tag_number"]: (r["cycle_status"], r["status_source"]) for r in body["rows"]}, body


async def test_reproductive_status_most_recent_source_wins(client, db_session):
    # Cycle older than the animal record's latest date -> animal wins (calved since the PREGNANT cycle).
    a = await animal(db_session, "OLDCYC", reproductive_status="open", last_calving_date=date(2026, 11, 1))
    await cycle(db_session, a, 1, status=CS.PREGNANT, expected_calving_date=date(2026, 11, 5),
                created_at=at(date(2026, 1, 1)), updated_at=at(date(2026, 1, 1)))
    # Cycle updated after the animal's last PD -> cycle wins.
    b = await animal(db_session, "NEWCYC", reproductive_status="pregnant", months_pregnant=3,
                     last_pd_date=date(2026, 6, 1))
    await cycle(db_session, b, 1, status=CS.SERVED, created_at=at(date(2026, 1, 1)), updated_at=at(date(2026, 12, 1)))
    # Same day -> the cycle keeps precedence.
    c = await animal(db_session, "TIE", reproductive_status="open", last_pd_date=date(2026, 12, 1))
    await cycle(db_session, c, 1, status=CS.ABORTED, updated_at=at(date(2026, 12, 1)))
    # Latest cycle is chosen by updated_at, not created_at.
    d = await animal(db_session, "TWO")
    await cycle(db_session, d, 1, status=CS.SERVED, created_at=at(date(2026, 1, 1)), updated_at=at(date(2026, 12, 2)))
    await cycle(db_session, d, 2, status=CS.OPEN, created_at=at(date(2026, 2, 1)), updated_at=at(date(2026, 2, 1)))

    rows, _ = await statuses(client)
    assert rows == {"OLDCYC": ("CALVED", "animal"), "NEWCYC": ("SERVED", "cycle"), "TIE": ("ABORTED", "cycle"),
                    "TWO": ("SERVED", "cycle")}


async def test_reproductive_status_overdue(client, db_session):
    # Animal record: PD 2026-01-01 at 2 months -> expected 2026-01-01 + 283 - 60 days = 2026-08-12 (>30 days past).
    await animal(db_session, "LATE", reproductive_status="pregnant", months_pregnant=2, last_pd_date=date(2026, 1, 1))
    # Sheep/goat use 150 days: PD 2026-05-01 at 1 month -> 2026-08-29 -> overdue.
    await animal(db_session, "EWE", species=SpeciesType.SHEEP, reproductive_status="pregnant", months_pregnant=1,
                 last_pd_date=date(2026, 5, 1))
    # 2026-11-08 + 30 = 2026-12-08: exactly 30 days past is not yet overdue.
    await animal(db_session, "EDGE", reproductive_status="pregnant", months_pregnant=0,
                 last_pd_date=date(2026, 11, 8) - timedelta(days=283))
    # No months_pregnant -> no expected date -> stays PREGNANT.
    await animal(db_session, "NOMONTHS", reproductive_status="pregnant", last_pd_date=date(2025, 1, 1))
    # Cycle source uses the cycle's expected date.
    cyc = await animal(db_session, "CYC")
    await cycle(db_session, cyc, 1, status=CS.PREGNANT, expected_calving_date=date(2026, 10, 1))
    soon = await animal(db_session, "CYCSOON")
    await cycle(db_session, soon, 1, status=CS.PREGNANT, expected_calving_date=date(2026, 11, 20))
    # Calved since the estimated conception (cycle newer than the animal record) -> not overdue.
    done = await animal(db_session, "CALVEDSINCE", last_calving_date=date(2026, 9, 5), reproductive_status="open")
    await cycle(db_session, done, 1, status=CS.PREGNANT, expected_calving_date=date(2026, 9, 1),
                updated_at=at(date(2026, 12, 1)))

    rows, body = await statuses(client)
    assert {t: s for t, (s, _) in rows.items()} == {
        "LATE": "OVERDUE", "EWE": "OVERDUE", "EDGE": "PREGNANT", "NOMONTHS": "PREGNANT", "CYC": "OVERDUE",
        "CYCSOON": "PREGNANT", "CALVEDSINCE": "PREGNANT"}
    assert body["summary"]["by_status"]["OVERDUE"] == 3 and body["summary"]["by_status"]["PREGNANT"] == 4
    late = next(r for r in body["rows"] if r["tag_number"] == "LATE")
    assert late["expected_calving_date"] == "2026-08-12"
    only, body = await statuses(client, "?status=overdue")
    assert set(only) == {"LATE", "EWE", "CYC"} and body["summary"]["total"] == 3
    assert set((await statuses(client, "?status=PREGNANT"))[0]) == {"EDGE", "NOMONTHS", "CYCSOON", "CALVEDSINCE"}


async def test_reproductive_status_calved_window(client, db_session):
    window = 90
    await animal(db_session, "DAY90", reproductive_status="open", last_calving_date=TODAY - timedelta(days=window))
    await animal(db_session, "DAY91", reproductive_status="open", last_calving_date=TODAY - timedelta(days=window + 1))
    await animal(db_session, "PDAFTER", reproductive_status="open", last_calving_date=TODAY - timedelta(days=10),
                 last_pd_date=TODAY - timedelta(days=2))
    old = await animal(db_session, "CYCOLD")
    await cycle(db_session, old, 1, status=CS.CALVED, actual_calving_date=date(2026, 6, 1))
    new = await animal(db_session, "CYCNEW")
    await cycle(db_session, new, 1, status=CS.CALVED, actual_calving_date=date(2026, 11, 1))

    rows, _ = await statuses(client)
    assert rows == {"DAY90": ("CALVED", "animal"), "DAY91": ("OPEN", "animal"), "PDAFTER": ("OPEN", "animal"),
                    "CYCOLD": ("OPEN", "cycle"), "CYCNEW": ("CALVED", "cycle")}
    import reports_router
    assert reports_router.CALVED_WINDOW_DAYS == window


async def test_abortions_report(client, db_session):
    cow = await animal(db_session, "AB1")
    cow2 = await animal(db_session, "AB2", species=SpeciesType.SHEEP)
    db_session.add(AnimalIdentifier(animal_id=cow, id_type=AnimalIdentifierType.EID, id_value="E9"))
    await db_session.commit()
    await cycle(db_session, cow, 1, status=CS.ABORTED, abortion_stage=AbortionStage.EARLY, notes="n1",
                created_at=datetime(2024, 3, 1, 12, tzinfo=timezone.utc))
    await cycle(db_session, cow, 2, status=CS.ABORTED, abortion_stage=AbortionStage.LATE,
                created_at=datetime(2024, 5, 1, 12, tzinfo=timezone.utc))
    await cycle(db_session, cow2, 1, status=CS.ABORTED, created_at=datetime(2024, 4, 1, 12, tzinfo=timezone.utc))
    await cycle(db_session, cow, 3, status=CS.PREGNANT)  # not aborted

    body = (await get(client, "/api/reports/abortions")).json()
    assert body["summary"] == {"total": 3, "by_stage": {"late": 1, "early": 1, "unknown": 1}}
    assert [r["cycle_number"] for r in body["rows"]] == [2, 1, 1]  # newest first
    assert body["rows"][1]["tags"] == [] and body["rows"][2]["tags"] == [{"id_type": "EID", "id_value": "E9"}]
    assert body["rows"][2]["notes"] == "n1" and body["rows"][2]["abortion_stage"] == "early"
    ranged = (await get(client, "/api/reports/abortions?date_from=2024-04-01&date_to=2024-04-30")).json()
    assert ranged["summary"]["total"] == 1 and ranged["rows"][0]["species"] == "sheep"
    assert (await get(client, "/api/reports/abortions?species=cattle")).json()["summary"]["total"] == 2


async def test_abortions_report_includes_daily_log_and_standalone(client, db_session):
    """Abortions recorded in the daily log (tagged, untagged count-only, dam registered later) and on
    the Reproduction page are reported, dated by the abortion day; duplicates of a cycle are not."""
    other_loc = await make_location(db_session, "Other")
    mum = await animal(db_session, "MUM")
    log = await make_daily_log(db_session, FARM_ID, date(2026, 11, 2))
    r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False,
                         abortion_stage="mid", mother_tag="MUM", notes="seen by vet")
    assert r.status_code == 200 and not r.json()["sync_warnings"], r.text
    herd_log = await make_daily_log(db_session, other_loc, date(2026, 11, 3))
    r = await post_event(client, herd_log, event_type="abortion", species="goat", count=2, is_stock_event=False,
                         abortion_stage="early")  # aggregate: no animal tags at all
    assert r.status_code == 200, r.text
    r = await post_event(client, log, event_type="abortion", species="cattle", count=1, is_stock_event=False,
                         animal_tags="later-cow")  # dam not registered yet: no link
    assert r.status_code == 200, r.text
    later = await animal(db_session, "LATER-COW")
    solo = await animal(db_session, "SOLO", species=SpeciesType.SHEEP)
    db_session.add_all([
        ReproductiveEvent(animal_id=solo, event_type=ReproductiveEventType.ABORTION, event_date=date(2026, 9, 1),
                          abortion_stage=AbortionStage.LATE),
        ReproductiveEvent(animal_id=mum, event_type=ReproductiveEventType.ABORTION,
                          event_date=date(2026, 11, 2)),  # same abortion as the daily-log event
    ])
    await db_session.commit()
    # A cycle whose outcome is ABORTION counts even when its status was not set to ABORTED.
    await cycle(db_session, later, 1, status=CS.CALVED, actual_calving_date=date(2026, 6, 1),
                calving_outcome=CalvingOutcome.ABORTION)

    body = (await get(client, "/api/reports/abortions")).json()
    assert body["summary"] == {"total": 6, "by_stage": {"mid": 1, "early": 2, "late": 1, "unknown": 2}}
    rows = {(r["tag_number"], r["abortion_date"]): r for r in body["rows"]}
    assert set(rows) == {("MUM", "2026-11-02"), (None, "2026-11-03"), ("LATER-COW", "2026-11-02"),
                         ("SOLO", "2026-09-01"), ("LATER-COW", "2026-06-01")}
    assert [r["abortion_date"] for r in body["rows"]][:2] == ["2026-11-03", "2026-11-02"]  # newest first
    assert rows[("MUM", "2026-11-02")]["notes"] == "seen by vet"
    assert rows[("MUM", "2026-11-02")]["abortion_stage"] == "mid" and rows[("MUM", "2026-11-02")]["count"] == 1
    herd = rows[(None, "2026-11-03")]
    assert (herd["count"], herd["species"], herd["location_name"]) == (2, "goat", "Other")
    assert rows[("LATER-COW", "2026-06-01")]["cycle_number"] == 1
    assert rows[("SOLO", "2026-09-01")]["cycle_number"] is None
    assert (await get(client, "/api/reports/abortions?species=goat")).json()["summary"]["total"] == 2
    assert (await get(client, f"/api/reports/abortions?location_id={other_loc}")).json()["summary"]["total"] == 2
    ranged = (await get(client, "/api/reports/abortions?date_from=2026-11-01&date_to=2026-11-02")).json()
    assert ranged["summary"]["total"] == 2
