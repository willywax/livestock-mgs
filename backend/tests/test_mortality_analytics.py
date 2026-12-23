"""Calendar-year mortality analytics (decision 0016): SQLite in memory, no server startup.

Fixture farm 1 starts with 50 Koo (cattle) from an opening balance dated 2024-01-01.
Tests use 2025 as "this year" and 2024 as "last year".
"""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import and_, func, select

from conftest import FARM_ID, auth, category_id, make_location
from models import (
    Animal, AnimalAcquisitionType, AnimalSex, AnimalStatus, CategoryTransition, DailyLog, Event, EventType,
    HerdOpening, OpeningBalance, SpeciesType,
)
from services.mortality_analytics import (
    bucket_ranges, default_bucket, poisson_p, same_point_last_year,
)

pytestmark = pytest.mark.asyncio
CATTLE = SpeciesType.CATTLE


async def log_id(db, location, day):
    found = (await db.execute(select(DailyLog.id).where(and_(DailyLog.location_id == location,
                                                             DailyLog.log_date == day)))).scalar_one_or_none()
    if found:
        return found
    log = DailyLog(location_id=location, log_date=day)
    db.add(log)
    await db.flush()
    return log.id


async def event(db, kind, day, count, cat=None, location=FARM_ID, **extra):
    row = Event(daily_log_id=await log_id(db, location, day), event_type=kind, species=CATTLE,
                category_id=cat, count=count, is_stock_event=True, **extra)
    db.add(row)
    await db.commit()
    return row.id


async def cats(db):
    names = ("Koo", "Mitamba", "Ndama Jike", "Achishwa Jike")
    return {name: await category_id(db, CATTLE, name) for name in names}


async def report(client, role="viewer", **params):
    response = await client.get("/api/reports/mortality", headers=auth(role),
                                params={"year": 2025, "as_of": "2025-12-31", **params})
    assert response.status_code == 200, response.text
    return response.json()


def row_for(body, cat):
    return next(r for r in body["by_category"] if r["category_id"] == cat)


# ---------- at_risk and rate ----------

async def test_at_risk_is_opening_plus_inflows_and_rate(client, db_session):
    c = await cats(db_session)
    await event(db_session, EventType.BOUGHT, date(2025, 2, 1), 5, c["Koo"])
    await event(db_session, EventType.GIFT_IN, date(2025, 3, 1), 2, c["Koo"])
    await event(db_session, EventType.BIRTH, date(2025, 3, 5), 10, c["Ndama Jike"])
    await event(db_session, EventType.DEATH, date(2025, 4, 1), 3, c["Koo"])
    await event(db_session, EventType.BOUGHT, date(2025, 8, 1), 20, c["Koo"])  # after as_of below

    body = await report(client, as_of="2025-06-30")
    koo, calves = row_for(body, c["Koo"]), row_for(body, c["Ndama Jike"])
    assert (koo["at_risk"], koo["deaths"], koo["rate_pct"]) == (57, 3, round(3 / 57 * 100, 2))
    assert (calves["at_risk"], calves["deaths"], calves["rate_pct"]) == (10, 0, 0.0)
    assert body["tiles"]["at_risk"] == 67 and body["tiles"]["deaths"] == 3
    assert body["herd_opening_source"] == "reconstructed"
    # The original fields still come out (date_from/date_to default to 1 Jan .. as_of).
    assert body["summary"]["total_deaths"] == 3
    assert body["summary"]["period"] == {"from": "2025-01-01", "to": "2025-06-30"}


async def test_death_after_category_change_counts_against_new_category(client, db_session):
    c = await cats(db_session)
    await event(db_session, EventType.BIRTH, date(2024, 6, 1), 10, c["Ndama Jike"])
    await event(db_session, EventType.CATEGORY_CHANGE, date(2025, 3, 1), 4,
                from_category_id=c["Ndama Jike"], to_category_id=c["Achishwa Jike"])
    await event(db_session, EventType.DEATH, date(2025, 4, 1), 1, c["Achishwa Jike"])

    body = await report(client)
    weaners, calves = row_for(body, c["Achishwa Jike"]), row_for(body, c["Ndama Jike"])
    assert (weaners["at_risk"], weaners["deaths"]) == (4, 1)
    assert (calves["at_risk"], calves["deaths"]) == (10, 0)
    # A category move is not a new animal for the herd total: 50 Koo + 10 calves.
    assert body["tiles"]["at_risk"] == 60
    assert body["tiles"]["rate_ytd"] == round(1 / 60 * 100, 2)


async def test_register_transitions_count_in_opening_and_inflows(client, db_session):
    c = await cats(db_session)
    animals = []
    for tag in ("A1", "A2"):
        animal = Animal(tag_number=tag, species=CATTLE, category_id=c["Koo"], location_id=FARM_ID,
                        sex=AnimalSex.FEMALE, acquisition_type=AnimalAcquisitionType.BORN,
                        acquisition_date=date(2022, 1, 1))
        db_session.add(animal)
        animals.append(animal)
    await db_session.flush()
    # 2024 transition is in the 2025 opening; 2025 transition is an inflow. Both write no event.
    db_session.add(CategoryTransition(animal_id=animals[0].id, from_category_id=c["Koo"],
                                      to_category_id=c["Mitamba"], transition_date=date(2024, 5, 1)))
    db_session.add(CategoryTransition(animal_id=animals[1].id, from_category_id=c["Koo"],
                                      to_category_id=c["Mitamba"], transition_date=date(2025, 5, 1)))
    await db_session.commit()

    body = await report(client)
    assert row_for(body, c["Mitamba"])["at_risk"] == 2
    assert row_for(body, c["Koo"])["at_risk"] == 49
    assert body["tiles"]["at_risk"] == 50


# ---------- transfers ----------

async def test_transfers_count_for_the_receiving_farm_not_the_herd(client, db_session):
    c = await cats(db_session)
    farm_b = await make_location(db_session, "Farm B")
    await event(db_session, EventType.TRANSFER, date(2025, 2, 1), 5, c["Koo"],
                from_location_id=FARM_ID, to_location_id=farm_b)
    await event(db_session, EventType.DEATH, date(2025, 3, 1), 1, c["Koo"], location=farm_b)

    receiving = await report(client, farm=farm_b)
    assert row_for(receiving, c["Koo"])["at_risk"] == 5
    assert receiving["tiles"]["rate_ytd"] == 20.0
    sending = await report(client, location_id=FARM_ID)
    assert row_for(sending, c["Koo"])["at_risk"] == 50
    whole = await report(client)
    assert row_for(whole, c["Koo"])["at_risk"] == 50
    assert whole["tiles"]["at_risk"] == 50


async def test_farm_and_location_id_must_agree(client, db_session):
    farm_b = await make_location(db_session, "Farm B")
    response = await client.get("/api/reports/mortality", headers=auth("viewer"),
                                params={"farm": farm_b, "location_id": FARM_ID})
    assert response.status_code == 400


# ---------- 1 Jan head ----------

async def test_year_close_opening_balance_overrides_reconstruction(client, db_session):
    c = await cats(db_session)
    await event(db_session, EventType.BOUGHT, date(2024, 6, 1), 7, c["Koo"])  # would give 57
    db_session.add(OpeningBalance(location_id=FARM_ID, species=CATTLE, category_id=c["Koo"],
                                  count=40, period_start=date(2025, 1, 1)))
    await db_session.commit()

    body = await report(client)
    assert row_for(body, c["Koo"])["at_risk"] == 40
    assert body["herd_opening_source"] == "opening_balance"


async def test_report_computes_in_memory_until_admin_rebuild(client, db_session):
    c = await cats(db_session)
    body = await report(client)
    assert body["opening_source"] == "computed (not saved)" and body["stale"] is False
    assert (await db_session.execute(select(func.count()).select_from(HerdOpening))).scalar_one() == 0
    assert (await client.get("/api/herd-opening", headers=auth("viewer"), params={"year": 2025})).json() == []

    for role in ("viewer", "data_entry"):
        assert (await client.post("/api/admin/herd-opening/2025/rebuild", headers=auth(role))).status_code == 403
    rebuilt = await client.post("/api/admin/herd-opening/2025/rebuild", headers=auth("admin"))
    assert rebuilt.status_code == 200
    assert [(r["category_id"], r["head"], r["source"], r["stale"]) for r in rebuilt.json()] == [
        (c["Koo"], 50, "reconstructed", False)]
    body = await report(client)
    assert body["opening_source"] == "saved" and row_for(body, c["Koo"])["at_risk"] == 50
    count = (await db_session.execute(select(func.count()).select_from(HerdOpening)
                                      .where(HerdOpening.year == 2025))).scalar_one()
    assert count == 1


async def test_get_never_writes(client, db_session, async_engine):
    from sqlalchemy import event as sa_event
    statements = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement.lstrip().split()[0].upper())
    c = await cats(db_session)
    await event(db_session, EventType.DEATH, date(2025, 3, 1), 1, c["Koo"])
    sa_event.listen(async_engine.sync_engine, "before_cursor_execute", record)
    try:
        await report(client)  # nothing saved yet: computed in memory
        await client.get("/api/herd-opening", headers=auth("viewer"), params={"year": 2025})
        sa_event.remove(async_engine.sync_engine, "before_cursor_execute", record)
        assert statements and not {"INSERT", "UPDATE", "DELETE"} & set(statements), statements
        await client.post("/api/admin/herd-opening/2025/rebuild", headers=auth("admin"))
        statements.clear()
        sa_event.listen(async_engine.sync_engine, "before_cursor_execute", record)
        await report(client, as_of="2025-06-30", bucket="day")  # with saved rows
        assert statements and not {"INSERT", "UPDATE", "DELETE"} & set(statements), statements
    finally:
        if sa_event.contains(async_engine.sync_engine, "before_cursor_execute", record):
            sa_event.remove(async_engine.sync_engine, "before_cursor_execute", record)


# ---------- stale ----------

async def stale_years(db):
    rows = (await db.execute(select(HerdOpening.year, HerdOpening.stale))).all()
    return sorted({year for year, stale in rows if stale})


async def rebuild(client, *years):
    for year in years:
        assert (await client.post(f"/api/admin/herd-opening/{year}/rebuild", headers=auth("admin"))).status_code == 200


async def test_editing_back_dated_event_sets_stale_and_rebuild_clears_it(client, db_session):
    from conftest import post_event
    c = await cats(db_session)
    old_log = await log_id(db_session, FARM_ID, date(2024, 9, 1))
    new_log = await log_id(db_session, FARM_ID, date(2025, 2, 1))
    await db_session.commit()
    back = (await post_event(client, old_log, event_type="bought", species="cattle", category_id=c["Koo"], count=3)).json()
    current = (await post_event(client, new_log, event_type="bought", species="cattle", category_id=c["Koo"], count=2)).json()
    await rebuild(client, 2025)
    assert await stale_years(db_session) == []

    # An edit of an event dated in 2025 does not touch the 2025 opening.
    assert (await client.put(f"/api/events/{current['id']}", json={"count": 4}, headers=auth("admin"))).status_code == 200
    assert await stale_years(db_session) == []

    assert (await client.put(f"/api/events/{back['id']}", json={"count": 5}, headers=auth("admin"))).status_code == 200
    assert await stale_years(db_session) == [2025]
    body = await report(client)
    assert body["stale"] is True and body["stale_years"] == [2025]
    assert row_for(body, c["Koo"])["at_risk"] == 50 + 3 + 4  # saved rows still used until the rebuild

    await rebuild(client, 2025)
    assert await stale_years(db_session) == []
    body = await report(client)
    assert body["stale"] is False and row_for(body, c["Koo"])["at_risk"] == 50 + 5 + 4


async def test_create_delete_and_moved_log_set_stale(client, db_session):
    from conftest import post_event
    c = await cats(db_session)
    await rebuild(client, 2024, 2025)
    old_log = await log_id(db_session, FARM_ID, date(2024, 9, 1))
    await db_session.commit()
    assert await stale_years(db_session) == [2025]  # a new 2024 log changes the 2025 head's inputs
    await rebuild(client, 2025)

    from test_events import _mk_animal
    await _mk_animal(client, "D1", c["Koo"])
    created = (await post_event(client, old_log, event_type="death", death_type="ACCIDENT", animal_tags="D1", species="cattle", category_id=c["Koo"], count=1)).json()
    assert await stale_years(db_session) == [2025]
    await rebuild(client, 2025)
    assert (await client.delete(f"/api/events/{created['id']}", headers=auth("admin"))).status_code == 200
    assert await stale_years(db_session) == [2025]
    await rebuild(client, 2025)

    # Moving a 2025 log back into 2023 affects the 2024 and 2025 openings.
    log_2025 = await log_id(db_session, FARM_ID, date(2025, 3, 1))
    await db_session.commit()
    assert await stale_years(db_session) == []
    moved = await client.put(f"/api/daily-logs/{log_2025}", json={"log_date": "2023-05-01"}, headers=auth("admin"))
    assert moved.status_code == 200, moved.text
    assert await stale_years(db_session) == [2024, 2025]


async def test_year_close_opening_balance_after_save_sets_stale(client, db_session):
    c = await cats(db_session)
    await rebuild(client, 2025)
    db_session.add(OpeningBalance(location_id=FARM_ID, species=CATTLE, category_id=c["Koo"],
                                  count=44, period_start=date(2025, 1, 1)))
    await db_session.commit()
    assert await stale_years(db_session) == [2025]
    body = await report(client)
    assert body["stale"] is True and row_for(body, c["Koo"])["at_risk"] == 50  # GET does not rebuild
    await rebuild(client, 2025)
    body = await report(client)
    assert row_for(body, c["Koo"])["at_risk"] == 44 and body["herd_opening_source"] == "opening_balance"


async def test_register_transition_before_1_jan_sets_stale(client, db_session):
    c = await cats(db_session)
    await rebuild(client, 2025)
    animal = Animal(tag_number="T1", species=CATTLE, category_id=c["Koo"], location_id=FARM_ID,
                    sex=AnimalSex.FEMALE, acquisition_type=AnimalAcquisitionType.BORN, acquisition_date=date(2022, 1, 1))
    db_session.add(animal)
    await db_session.flush()
    db_session.add(CategoryTransition(animal_id=animal.id, from_category_id=c["Koo"], to_category_id=c["Mitamba"],
                                      transition_date=date(2025, 4, 1)))
    await db_session.commit()
    assert await stale_years(db_session) == []
    db_session.add(CategoryTransition(animal_id=animal.id, from_category_id=c["Mitamba"], to_category_id=c["Koo"],
                                      transition_date=date(2024, 4, 1)))
    await db_session.commit()
    assert await stale_years(db_session) == [2025]


# ---------- close-year job ----------

async def test_close_year_job_auth_and_idempotent(client, db_session, monkeypatch):
    import internal_auth
    import routers.mortality as mortality_router
    url = "/api/internal/herd-opening/close-year"
    monkeypatch.delenv("INTERNAL_JOB_AUDIENCE", raising=False)
    monkeypatch.delenv("INTERNAL_JOB_SERVICE_ACCOUNTS", raising=False)
    assert (await client.post(url)).status_code == 503
    monkeypatch.setenv("INTERNAL_JOB_AUDIENCE", "https://backend.example")
    monkeypatch.setenv("INTERNAL_JOB_SERVICE_ACCOUNTS", "scheduler@proj.iam.gserviceaccount.com")
    assert (await client.post(url)).status_code == 401
    # A user JWT is not an OIDC token from Google.
    assert (await client.post(url, headers=auth("admin"))).status_code == 401

    def fake_verify(token, audience):
        assert audience == "https://backend.example"
        if token == "bad":
            raise ValueError("bad signature")
        return {"email": token, "email_verified": True}
    monkeypatch.setattr(internal_auth, "_verify_token", fake_verify)
    bearer = {"Authorization": "Bearer scheduler@proj.iam.gserviceaccount.com"}
    assert (await client.post(url, headers={"Authorization": "Bearer bad"})).status_code == 401
    assert (await client.post(url, headers={"Authorization": "Bearer other@proj.iam.gserviceaccount.com"})).status_code == 403

    monkeypatch.setattr(mortality_router, "eat_today", lambda: date(2025, 1, 1))
    first = await client.post(url, headers=bearer)
    assert first.status_code == 200 and first.json() == {"year": 2025, "status": "saved", "rows": 1}
    again = await client.post(url, headers=bearer)
    assert again.json() == {"year": 2025, "status": "already_saved", "rows": 1}
    assert (await report(client))["opening_source"] == "saved"


async def test_eat_today_is_ahead_of_utc_late_on_31_december(monkeypatch):
    import services.herd_opening as herd_opening
    from datetime import datetime as real_datetime

    class FakeDatetime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            utc = real_datetime(2025, 12, 31, 21, 30, tzinfo=timezone.utc)  # Cloud Scheduler 00:30 EAT
            return utc.astimezone(tz) if tz else utc
    monkeypatch.setattr(herd_opening, "datetime", FakeDatetime)
    assert herd_opening.eat_today() == date(2026, 1, 1)


# ---------- insights ----------

async def test_insight_needs_five_deaths(client, db_session):
    c = await cats(db_session)
    await event(db_session, EventType.DEATH, date(2024, 3, 1), 1, c["Koo"])  # last year: 1 of 50
    for day in range(1, 5):
        await event(db_session, EventType.DEATH, date(2025, 3, day), 1, c["Koo"])
    assert (await report(client, as_of="2025-06-30"))["insights"] == []

    await event(db_session, EventType.DEATH, date(2025, 3, 5), 1, c["Koo"])
    insights = (await report(client, as_of="2025-06-30"))["insights"]
    assert insights, "5 deaths vs ~1 expected is significant"
    assert insights[0].startswith("Koo (cattle): 5 deaths so far")
    assert "up from 2.0% at this point last year" in insights[0]
    assert len(insights) <= 5


async def test_no_insight_when_change_is_not_significant(client, db_session):
    c = await cats(db_session)
    for day in range(1, 5):
        await event(db_session, EventType.DEATH, date(2024, 3, day), 1, c["Koo"])  # last year: 4 of 50
    for day in range(1, 6):
        await event(db_session, EventType.DEATH, date(2025, 3, day), 1, c["Koo"])
    assert (await report(client, as_of="2025-06-30"))["insights"] == []


async def test_poisson_p_values():
    direction, p = poisson_p(5, 0.98)
    assert direction == "up" and p < 0.01
    direction, p = poisson_p(5, 3.68)
    assert direction == "up" and p > 0.05
    direction, p = poisson_p(5, 15)
    assert direction == "down" and p < 0.01
    assert poisson_p(3, 3.0) == ("same", 1.0)


# ---------- series, cumulative, tiles, calf loss ----------

async def test_series_zero_filled_daily_with_7_day_average(client, db_session):
    c = await cats(db_session)
    await event(db_session, EventType.DEATH, date(2025, 1, 3), 2, c["Koo"])
    await event(db_session, EventType.DEATH, date(2025, 1, 10), 1)  # no category
    body = await report(client, as_of="2025-01-10")
    assert body["bucket"] == "day" and len(body["series"]) == 10
    keys = {entry["key"] for entry in body["categories"]}
    assert keys == {str(c["Koo"]), "none"}
    assert all(set(point["by_category"]) == keys for point in body["series"])
    assert body["series"][2]["by_category"][str(c["Koo"])] == 2
    assert body["series"][6]["avg_7d"] == round(2 / 7, 2)
    assert body["series"][9]["by_category"]["none"] == 1
    assert body["cumulative"][9] == {"day_of_year": 10, "this_year": 3, "last_year": 0}
    assert body["cumulative"][10]["this_year"] is None
    assert body["tiles"]["projected_full_year"] == round(3 / 10 * 365, 1)
    matrix = body["cause_matrix"][0]
    assert matrix["cause_name"] == "Unknown" and matrix["total"] == 3


async def test_bucket_defaults_and_validation(client):
    assert default_bucket(date(2025, 1, 1), date(2025, 3, 3)) == "day"
    assert default_bucket(date(2025, 1, 1), date(2025, 3, 4)) == "week"
    assert default_bucket(date(2024, 1, 1), date(2025, 3, 4)) == "month"
    weeks = bucket_ranges(date(2025, 1, 1), date(2025, 1, 31), "week")
    assert weeks[0][:2] == (date(2025, 1, 1), date(2025, 1, 5))  # cut to the year, ends Sunday
    assert (await report(client, bucket="month"))["series"][0]["label"] == "2025-01"
    for params in ({"bucket": "year"}, {"as_of": "2024-05-01"}, {"year": 2999},
                   {"date_from": "2025-01-01"}):
        response = await client.get("/api/reports/mortality", headers=auth("viewer"),
                                    params={"year": 2025, **params})
        assert response.status_code == 400, params


async def test_same_point_last_year_leap_day():
    assert same_point_last_year(date(2024, 2, 29)) == date(2023, 2, 28)
    assert same_point_last_year(date(2025, 6, 30)) == date(2024, 6, 30)


async def test_calf_loss_from_register(client, db_session):
    c = await cats(db_session)

    def calf(tag, born, status=AnimalStatus.ACTIVE, changed=None):
        return Animal(tag_number=tag, species=CATTLE, category_id=c["Ndama Jike"], location_id=FARM_ID,
                      sex=AnimalSex.FEMALE, acquisition_type=AnimalAcquisitionType.BORN,
                      acquisition_date=born, birth_date=born, status=status, status_changed_at=changed)
    db_session.add_all([
        calf("C1", date(2025, 1, 10), AnimalStatus.DEAD, datetime(2025, 3, 1, tzinfo=timezone.utc)),
        calf("C2", date(2025, 1, 10), AnimalStatus.DEAD, datetime(2025, 9, 1, tzinfo=timezone.utc)),  # 7m+
        calf("C3", date(2025, 2, 10)),
        calf("C4", date(2024, 12, 1), AnimalStatus.DEAD, datetime(2025, 1, 5, tzinfo=timezone.utc)),  # last year
    ])
    await db_session.commit()
    assert (await report(client))["calf_loss"] == {"born": 3, "died_under_7m": 1, "loss_pct": 33.33,
                                                   "source": "register"}


# ---------- targets ----------

async def test_targets_crud_permissions_and_use(client, db_session):
    c = await cats(db_session)
    body = {"year": 2025, "species": "cattle", "target_pct": 3}
    for role in ("viewer", "data_entry"):
        assert (await client.post("/api/mortality-targets", headers=auth(role), json=body)).status_code == 403
    species_wide = await client.post("/api/mortality-targets", headers=auth("admin"), json=body)
    assert species_wide.status_code == 200, species_wide.text
    assert (await client.post("/api/mortality-targets", headers=auth("admin"), json=body)).status_code == 409
    koo = await client.post("/api/mortality-targets", headers=auth("admin"),
                            json={**body, "category_id": c["Koo"], "target_pct": 2.5})
    assert koo.status_code == 200
    sheep_cat = await category_id(db_session, SpeciesType.SHEEP, "Koo")
    wrong = await client.post("/api/mortality-targets", headers=auth("admin"),
                              json={**body, "category_id": sheep_cat})
    assert wrong.status_code == 400

    await event(db_session, EventType.BIRTH, date(2025, 3, 5), 10, c["Ndama Jike"])
    report_body = await report(client, species="cattle")
    assert row_for(report_body, c["Koo"])["target_pct"] == 2.5
    assert row_for(report_body, c["Ndama Jike"])["target_pct"] == 3.0  # falls back to species-wide
    assert report_body["tiles"]["target"] == 3.0
    assert (await report(client))["tiles"]["target"] is None  # no species filter

    target_id = koo.json()["id"]
    assert (await client.put(f"/api/mortality-targets/{target_id}", headers=auth("viewer"),
                             json={"target_pct": 1})).status_code == 403
    updated = await client.put(f"/api/mortality-targets/{target_id}", headers=auth("admin"), json={"target_pct": 1.5})
    assert updated.status_code == 200 and float(updated.json()["target_pct"]) == 1.5
    clash = await client.put(f"/api/mortality-targets/{target_id}", headers=auth("admin"), json={"category_id": None})
    assert clash.status_code == 409
    listed = await client.get("/api/mortality-targets", headers=auth("viewer"), params={"year": 2025})
    assert len(listed.json()) == 2
    assert (await client.delete(f"/api/mortality-targets/{target_id}", headers=auth("data_entry"))).status_code == 403
    assert (await client.delete(f"/api/mortality-targets/{target_id}", headers=auth("admin"))).status_code == 200
    assert (await client.delete(f"/api/mortality-targets/{target_id}", headers=auth("admin"))).status_code == 404


async def test_second_first_save_is_skipped_not_an_error(db_session):
    """Stands in for two concurrent saves (job retry + rebuild): the loser's insert is skipped (ON CONFLICT DO NOTHING)."""
    from services.herd_opening import _save, reconstruct_opening
    computed = await reconstruct_opening(db_session, 2025)
    await _save(db_session, 2025, computed, None)
    await _save(db_session, 2025, {key: (999, src) for key, (_head, src) in computed.items()}, None)
    await db_session.commit()
    rows = (await db_session.execute(select(HerdOpening).where(HerdOpening.year == 2025))).scalars().all()
    assert [r.head for r in rows] == [50]


async def test_negative_sale_counts_as_inflow_like_stock(client, db_session):
    """A SOLD event with a negative count adds stock (counts are not validated, K07), so it adds at risk."""
    c = await cats(db_session)
    await event(db_session, EventType.SOLD, date(2025, 3, 1), -2, c["Koo"])
    await event(db_session, EventType.SOLD, date(2025, 3, 2), 3, c["Koo"])
    assert row_for(await report(client), c["Koo"])["at_risk"] == 52


async def test_check_script_collect_matches_stock(db_session):
    from scripts.herd_opening_check import collect
    c = await cats(db_session)
    await event(db_session, EventType.DEATH, date(2025, 4, 1), 2, c["Koo"])
    opening, net, stock, later, _farms, _cats = await collect(db_session, 2025)
    key = (FARM_ID, CATTLE, c["Koo"])
    assert opening[key] == (50, "reconstructed")
    assert net[key] == -2
    assert stock[key] == 50  # the fixture's stock_levels row is not moved by a raw Event insert
    assert later == []


async def test_snapshots_at_matches_build_stock_snapshot(db_session):
    """The column-based snapshot used for the 1 Jan rebuild must agree with the shared one."""
    from services.herd_opening import snapshots_at
    from services.stock_snapshot import build_stock_snapshot
    c = await cats(db_session)
    farm_b = await make_location(db_session, "Farm B")
    await event(db_session, EventType.BIRTH, date(2024, 2, 1), 6, c["Ndama Jike"])
    await event(db_session, EventType.BIRTH, date(2024, 2, 2), 0, offspring=[
        {"category_id": c["Ndama Jike"], "outcome": "LIVE"}, {"category_id": c["Ndama Jike"], "outcome": "STILLBIRTH"}])
    await event(db_session, EventType.TRANSFER, date(2024, 3, 1), 4, c["Koo"], from_location_id=FARM_ID, to_location_id=farm_b)
    await event(db_session, EventType.CATEGORY_CHANGE, date(2024, 4, 1), 2,
                from_category_id=c["Ndama Jike"], to_category_id=c["Achishwa Jike"])
    await event(db_session, EventType.DEATH, date(2024, 5, 1), 1, c["Koo"], location=farm_b)
    await event(db_session, EventType.SOLD, date(2025, 5, 1), 3, c["Koo"])
    db_session.add(OpeningBalance(location_id=farm_b, species=CATTLE, category_id=c["Mitamba"], count=9,
                                  period_start=date(2024, 6, 1)))
    await db_session.commit()
    days = (date(2023, 12, 31), date(2024, 3, 1), date(2024, 5, 31), date(2024, 6, 1), date(2024, 12, 31), date(2025, 12, 31))
    together = await snapshots_at(db_session, days)
    for day in days:
        expected = await build_stock_snapshot(db_session, day)
        assert together[day] == expected, day
        assert (await snapshots_at(db_session, [day]))[day] == expected, day


async def test_positive_deltas_match_event_stock_adjustments():
    """The report's fast helpers must equal the shared stock helper: positive_deltas its positive part,
    stock_deltas all of it (zero deltas included), and STOCK_TYPES must cover every type it handles."""
    import itertools
    from types import SimpleNamespace
    from services.herd_opening import STOCK_TYPES, stock_deltas
    from services.mortality_analytics import INFLOW_TYPES, NEGATIVE_INFLOW_TYPES, positive_deltas
    from services.stock import event_stock_adjustments
    offspring_options = (None, [], [{"category_id": 7, "outcome": "LIVE"}, {"category_id": 8, "outcome": "STILLBIRTH"},
                                    {"category_id": 7, "outcome": "LIVE"}])
    checked = 0
    for kind, stock, count, cat, from_loc, to_loc, from_cat, to_cat, offspring in itertools.product(
            list(EventType), (True, False, None), (3, 0, -2), (5, None), (2, None), (4, None), (6, None), (9, None),
            offspring_options):
        row = SimpleNamespace(event_type=kind, is_stock_event=stock, count=count, category_id=cat, species=CATTLE,
                              from_location_id=from_loc, to_location_id=to_loc, from_category_id=from_cat,
                              to_category_id=to_cat, offspring=offspring)
        full = event_stock_adjustments(row, 1)
        assert list(stock_deltas(row, 1)) == full, row
        assert list(positive_deltas(row, 1)) == [adj for adj in full if adj[3] > 0], row
        if full:
            assert kind in STOCK_TYPES and row.is_stock_event, row
        if any(adj[3] > 0 for adj in full) and kind != EventType.DEATH:
            # load_year fetches exactly these rows besides deaths
            assert kind in INFLOW_TYPES or (kind in NEGATIVE_INFLOW_TYPES and count < 0), row
        checked += 1
    assert checked > 10000
