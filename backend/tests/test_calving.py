"""Calving backfill (services/calving.py), twin grouping and the calving rate. SQLite in-memory."""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import func, select

from conftest import FARM_ID, auth, category_id, make_daily_log, make_location
from models import (Animal, AnimalAcquisitionType, AnimalLocationHistory, AnimalSex, AnimalStatus, CalvingOutcome,
                    Event, EventAnimalLink, EventType, ReproductiveCycle, ReproductiveCycleStatus as CS, SpeciesType)
from services.calving import backfill_calvings, months_before

pytestmark = pytest.mark.asyncio
CATTLE, GOAT = SpeciesType.CATTLE, SpeciesType.GOAT
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    import reports_router
    monkeypatch.setattr(reports_router, "_today", lambda: TODAY)


async def animal(db, tag, sex=AnimalSex.FEMALE, species=CATTLE, loc=FARM_ID, category="Koo", **kw):
    a = Animal(tag_number=tag, species=species, category_id=await category_id(db, species, category),
               location_id=loc, sex=sex, acquisition_type=kw.pop("acquisition_type", AnimalAcquisitionType.BORN),
               acquisition_date=kw.pop("acquisition_date", date(2020, 1, 1)),
               status=kw.pop("status", AnimalStatus.ACTIVE), **kw)
    db.add(a)
    await db.commit()
    return a


async def cycles_of(db, dam_id):
    return (await db.execute(select(ReproductiveCycle).where(ReproductiveCycle.animal_id == dam_id)
                             .order_by(ReproductiveCycle.actual_calving_date))).scalars().all()


async def run_backfill(db):
    stats = await backfill_calvings(db)
    await db.commit()
    return stats


async def report(client, query=""):
    r = await client.get(f"/api/reports/calving{query}", headers=auth("viewer"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_backfill_creates_calving_and_is_idempotent(db_session):
    dam = await animal(db_session, "DAM", birth_date=date(2018, 1, 1))
    calf = await animal(db_session, "CALF", sex=AnimalSex.MALE, category="Ndama Dume", dam_id=dam.id,
                        birth_date=date(2025, 4, 10))

    stats = await run_backfill(db_session)
    assert (stats["calvings_created"], stats["calves_linked"], stats["dams_recomputed"]) == (1, 1, 1)
    [c] = await cycles_of(db_session, dam.id)
    assert (c.actual_calving_date, c.calving_outcome, c.status, c.source) == (
        date(2025, 4, 10), CalvingOutcome.LIVE_CALF, CS.CALVED, "BACKFILL")
    assert c.calf_animal_id == calf.id and c.calf_sex == AnimalSex.MALE
    assert c.offspring == [dict(outcome="LIVE", sex="male", temp=False, tag="CALF", animal_id=calf.id)]
    await db_session.refresh(dam)
    await db_session.refresh(calf)
    assert calf.birth_cycle_id == c.id
    assert (dam.last_calving_date, dam.lifetime_calvings) == (date(2025, 4, 10), 1)

    again = await run_backfill(db_session)
    assert (again["calvings_created"], again["calves_linked"], again["dams_recomputed"]) == (0, 0, 0)
    assert len(await cycles_of(db_session, dam.id)) == 1


async def test_backfill_dry_run_writes_nothing(db_session):
    dam = await animal(db_session, "DRY")
    await animal(db_session, "DRY-CALF", dam_id=dam.id, birth_date=date(2025, 1, 1), category="Ndama Jike")
    assert (await backfill_calvings(db_session))["calvings_created"] == 1
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(ReproductiveCycle.id))) == 0


async def test_backfill_twins_are_one_calving_and_intervals_recomputed(client, db_session):
    dam = await animal(db_session, "TWINMUM")
    for tag, born in [("T1", date(2025, 3, 1)), ("T2", date(2025, 3, 3)), ("NEXT", date(2026, 3, 11))]:
        await animal(db_session, tag, dam_id=dam.id, birth_date=born, category="Ndama Jike")

    stats = await run_backfill(db_session)
    assert (stats["calvings_created"], stats["twin_calvings_created"], stats["calves_linked"]) == (2, 1, 3)
    first, second = await cycles_of(db_session, dam.id)
    assert [o["tag"] for o in first.offspring] == ["T1", "T2"] and first.actual_calving_date == date(2025, 3, 1)
    assert (first.calving_interval_days, second.calving_interval_days) == (None, 375)
    await db_session.refresh(dam)
    assert (dam.lifetime_calvings, dam.last_calving_date) == (2, date(2026, 3, 11))

    body = await report(client, "?date_from=2025-01-01&date_to=2026-12-31")
    assert body["summary"] == {"calvings": 2, "cows_calved": 1, "born": 3, "live": 3, "stillbirths": 0,
                               "twins": 1, "avg_interval_days": 375.0}


async def test_backfill_joins_existing_cycle_that_holds_one_calf(client, db_session):
    """A cycle already holding one calf keeps it; the twin links to that cycle and counts via dam_id."""
    dam = await animal(db_session, "HELD")
    first = await animal(db_session, "HELD-1", dam_id=dam.id, birth_date=date(2026, 5, 1), category="Ndama Jike")
    db_session.add(ReproductiveCycle(animal_id=dam.id, cycle_number=1, actual_calving_date=date(2026, 5, 1),
                                     calving_outcome=CalvingOutcome.LIVE_CALF, status=CS.CALVED,
                                     calf_animal_id=first.id))
    twin = await animal(db_session, "HELD-2", dam_id=dam.id, birth_date=date(2026, 5, 2), category="Ndama Jike")

    stats = await run_backfill(db_session)
    assert (stats["calvings_created"], stats["calves_linked_to_existing"]) == (0, 1)
    [c] = await cycles_of(db_session, dam.id)
    await db_session.refresh(twin)
    assert c.calf_animal_id == first.id and twin.birth_cycle_id == c.id and c.source is None
    [row] = (await report(client))["rows"]
    assert sorted(x["tag"] for x in row["calves"]) == ["HELD-1", "HELD-2"] and row["born"] == 2


async def test_twin_counted_via_dam_id_before_backfill(client, db_session):
    """Report-side rule: a calf with dam_id born within 2 days of a calving belongs to it."""
    dam = await animal(db_session, "PRE")
    db_session.add(ReproductiveCycle(animal_id=dam.id, cycle_number=1, actual_calving_date=date(2026, 6, 10),
                                     calving_outcome=CalvingOutcome.LIVE_CALF, status=CS.CALVED))
    await animal(db_session, "PRE-1", dam_id=dam.id, birth_date=date(2026, 6, 10), category="Ndama Jike")
    await animal(db_session, "PRE-2", dam_id=dam.id, birth_date=date(2026, 6, 12), category="Ndama Jike")
    await animal(db_session, "PRE-LATE", dam_id=dam.id, birth_date=date(2026, 6, 13), category="Ndama Jike")
    [row] = (await report(client))["rows"]
    assert sorted(x["tag"] for x in row["calves"]) == ["PRE-1", "PRE-2"]
    assert (row["born"], row["live"]) == (2, 2)


async def test_backfill_infers_dam_from_birth_event_and_fills_birth_date(db_session):
    dam = await animal(db_session, "EVMUM")
    calf = await animal(db_session, "EVCALF", category="Ndama Dume", sex=AnimalSex.MALE,
                        acquisition_date=date(2026, 7, 1))  # BORN: acquisition date is the birth day
    log = await make_daily_log(db_session, FARM_ID, date(2026, 7, 1))
    event = Event(daily_log_id=log, event_type=EventType.BIRTH, species=CATTLE, count=1,
                  category_id=calf.category_id)
    db_session.add(event)
    await db_session.flush()
    db_session.add_all([EventAnimalLink(event_id=event.id, animal_id=dam.id, role="mother", is_active=True),
                        EventAnimalLink(event_id=event.id, animal_id=calf.id, role="offspring", is_active=True)])
    await db_session.commit()

    stats = await run_backfill(db_session)
    assert (stats["dams_from_birth_event"], stats["birth_dates_filled"], stats["calvings_created"]) == (1, 1, 1)
    await db_session.refresh(calf)
    assert (calf.dam_id, calf.birth_date) == (dam.id, date(2026, 7, 1))


async def test_backfill_skips_ambiguous_and_invalid_dams(db_session):
    north, south = await make_location(db_session, "North"), await make_location(db_session, "South")
    await animal(db_session, "TWINTAG", loc=north)
    await animal(db_session, "TWINTAG", loc=south)
    await animal(db_session, "ORPHAN", mother_tag="TWINTAG", birth_date=date(2025, 1, 1), category="Ndama Jike")
    young = await animal(db_session, "YOUNGMUM", birth_date=date(2025, 6, 1))
    await animal(db_session, "IMPOSSIBLE", mother_tag="YOUNGMUM", birth_date=date(2025, 5, 1), category="Ndama Jike")

    stats = await run_backfill(db_session)
    assert stats["dams_from_mother_tag"] == 0 and stats["dams_rejected"] == 1 and stats["calvings_created"] == 0
    assert await cycles_of(db_session, young.id) == []


def test_months_before():
    assert months_before(date(2026, 1, 1), 24) == date(2024, 1, 1)
    assert months_before(date(2026, 1, 1), 18) == date(2024, 7, 1)
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)


async def test_calving_rate(client, db_session):
    other = await make_location(db_session, "Other")
    changed = lambda d: datetime(d.year, d.month, d.day, tzinfo=timezone.utc)  # noqa: E731
    cow = await animal(db_session, "COW", birth_date=date(2018, 1, 1))  # counts both years
    await animal(db_session, "YOUNG-HEIFER", category="Mitamba", birth_date=date(2024, 6, 1))  # 19 months: no
    await animal(db_session, "OLD-HEIFER", category="Mitamba", birth_date=date(2023, 12, 1))  # 25 months: 2026 only
    await animal(db_session, "SOLD", status=AnimalStatus.SOLD, status_changed_at=changed(date(2025, 12, 15)))  # 2025 only
    await animal(db_session, "DIED", status=AnimalStatus.DEAD, status_changed_at=changed(date(2026, 3, 1)))  # both
    await animal(db_session, "BOUGHT", acquisition_type=AnimalAcquisitionType.BOUGHT,
                 acquisition_date=date(2026, 2, 1))  # not here on 1 Jan 2026
    await animal(db_session, "BULL", sex=AnimalSex.MALE)
    await animal(db_session, "NODOB-HEIFER", category="Mitamba")  # unknown age heifer: no
    await animal(db_session, "DOE", species=GOAT, category="Mitamba", birth_date=date(2024, 7, 1))  # exactly 18m
    moved = await animal(db_session, "MOVED", birth_date=date(2018, 1, 1), loc=other)  # at FARM on 1 Jan 2026
    db_session.add(AnimalLocationHistory(animal_id=moved.id, from_location_id=FARM_ID, to_location_id=other,
                                         moved_date=date(2026, 6, 1)))
    # 2026: twins + single = 3 calves; 2025: one calf before 8 Dec, one after.
    for n, (day, born) in enumerate([(date(2026, 2, 1), 2), (date(2026, 9, 1), 1),
                                     (date(2025, 5, 1), 1), (date(2025, 12, 20), 1)], start=1):
        c = ReproductiveCycle(animal_id=cow.id, cycle_number=n, actual_calving_date=day, status=CS.CALVED,
                              calving_outcome=CalvingOutcome.LIVE_CALF, birth_farm_id=FARM_ID,
                              offspring=[dict(outcome="LIVE", sex="female", temp=True, tag=f"K{n}{i}", animal_id=None)
                                         for i in range(born)])
        db_session.add(c)
    await db_session.commit()

    rate = (await report(client))["rate"]
    assert (rate["year"], rate["as_of"], rate["previous_as_of"]) == (2026, "2026-12-08", "2025-12-08")
    rows = {(r["farm_name"], r["species"]): r for r in rate["rows"]}
    cattle = rows[("Test Farm", "cattle")]
    # 1 Jan 2026: COW, OLD-HEIFER, DIED, MOVED = 4; 1 Jan 2025: COW, SOLD, DIED, MOVED = 4
    assert (cattle["calves_born"], cattle["breeding_females"], cattle["rate"]) == (3, 4, 75.0)
    assert (cattle["prev_calves_born"], cattle["prev_breeding_females"], cattle["prev_rate"]) == (1, 4, 25.0)
    goat = rows[("Test Farm", "goat")]
    assert (goat["calves_born"], goat["breeding_females"], goat["rate"], goat["prev_breeding_females"]) == (0, 1, 0.0, 0)
    assert (rate["total"]["calves_born"], rate["total"]["breeding_females"]) == (3, 5)

    last_year = (await report(client, "?date_from=2025-01-01&date_to=2025-12-31"))["rate"]
    assert (last_year["year"], last_year["previous_as_of"]) == (2025, None)  # 2024 has no calvings
    assert last_year["total"]["calves_born"] == 2 and last_year["total"]["prev_rate"] is None
    farm_only = (await report(client, f"?farm={other}"))["rate"]
    assert farm_only["total"]["breeding_females"] == 0 and farm_only["total"]["rate"] is None
