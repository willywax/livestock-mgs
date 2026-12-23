"""Family tab (services/family.py, routers/animal_family.py). SQLite in-memory, no network."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from conftest import FARM_ID, auth, category_id, make_daily_log
from models import (Animal, AnimalAcquisitionType, AnimalDamChange, AnimalSex, AnimalStatus, CalvingOutcome,
                    DeathCause, Event, EventAnimalLink, EventType, ReproductiveCycle,
                    ReproductiveCycleStatus as CS, SaleDetail, SpeciesType)
import services.family as family

pytestmark = pytest.mark.asyncio
CATTLE, GOAT = SpeciesType.CATTLE, SpeciesType.GOAT
TODAY = date(2026, 12, 21)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(family, "today_eat", lambda: TODAY)


async def animal(db, tag, sex=AnimalSex.FEMALE, species=CATTLE, category="Koo", **kw):
    a = Animal(tag_number=tag, species=species, category_id=await category_id(db, species, category),
               location_id=kw.pop("location_id", FARM_ID), sex=sex,
               acquisition_type=kw.pop("acquisition_type", AnimalAcquisitionType.BORN),
               acquisition_date=kw.pop("acquisition_date", date(2018, 1, 1)),
               status=kw.pop("status", AnimalStatus.ACTIVE), **kw)
    db.add(a)
    await db.commit()
    return a


async def calving(db, dam, number, day, rows, outcome=CalvingOutcome.LIVE_CALF, interval=None):
    for row in rows:
        if row.get("animal_id"):
            (await db.get(Animal, row["animal_id"])).dam_id = dam.id
    c = ReproductiveCycle(animal_id=dam.id, cycle_number=number, actual_calving_date=day, status=CS.CALVED,
                          calving_outcome=outcome, offspring=rows, calving_interval_days=interval)
    db.add(c)
    await db.commit()
    return c


def live(a):
    return dict(outcome="LIVE", sex=a.sex.value, temp=False, tag=a.tag_number, animal_id=a.id)


async def exit_event(db, a, event_type, day, price=None, cause=None):
    log_id = await make_daily_log(db, FARM_ID, day)
    kw = {}
    if cause:
        dc = DeathCause(name=cause)
        db.add(dc)
        await db.flush()
        kw["cause_of_death_id"] = dc.id
    e = Event(daily_log_id=log_id, event_type=event_type, species=a.species, count=1, animal_tags=a.tag_number, **kw)
    db.add(e)
    await db.flush()
    db.add(EventAnimalLink(event_id=e.id, animal_id=a.id, role="subject", tag_at_link=a.tag_number))
    if price is not None:
        db.add(SaleDetail(event_id=e.id, price_per_head=Decimal(price)))
    await db.commit()


async def get_family(client, a, role="viewer"):
    r = await client.get(f"/api/animals/{a.id}/family", headers=auth(role))
    assert r.status_code == 200, r.text
    return r.json()


async def test_offspring_rows_stillbirth_twins_abortion_newest_first(client, db_session):
    dam = await animal(db_session, "DAM", birth_date=date(2016, 1, 1))
    t1 = await animal(db_session, "T1", category="Ndama Jike", birth_date=date(2026, 3, 1), dam_id=None)
    t2 = await animal(db_session, "T2", sex=AnimalSex.MALE, category="Ndama Dume", birth_date=date(2026, 3, 1))
    await calving(db_session, dam, 1, date(2024, 2, 1),
                  [dict(outcome="STILLBIRTH", sex="male", temp=False, tag="", animal_id=None)],
                  outcome=CalvingOutcome.STILLBIRTH)
    db_session.add(ReproductiveCycle(animal_id=dam.id, cycle_number=2, actual_calving_date=date(2025, 3, 1),
                                     status=CS.ABORTED, calving_outcome=CalvingOutcome.ABORTION))
    await calving(db_session, dam, 3, date(2026, 3, 1), [live(t1), live(t2)], interval=760)

    body = await get_family(client, dam)
    groups = body["offspring"]
    assert [g["result"] for g in groups] == ["CALVED", "ABORTED", "CALVED"]
    twins, aborted, still = groups
    assert [c["tag_number"] for c in twins["calves"]] == ["T1", "T2"]
    assert aborted["calves"] == [] and aborted["calving_date"] == "2025-03-01"
    assert still["calves"] == [dict(still["calves"][0], outcome="STILLBIRTH", animal_id=None, sex="male")]
    p = body["productivity"]
    assert (p["calvings"], p["live_calves"], p["last_calving_date"], p["avg_interval_days"]) == (
        2, 2, "2026-03-01", 759.0)
    assert body["sire"] == "Not recorded"


async def test_weaned_pct_and_sale_totals(client, db_session):
    dam = await animal(db_session, "COW", birth_date=date(2014, 1, 1))
    alive = await animal(db_session, "ALIVE", category="Ndama Jike", birth_date=date(2025, 1, 1))
    early_death = await animal(db_session, "DIED", category="Ndama Jike", birth_date=date(2025, 1, 1),
                               status=AnimalStatus.DEAD)
    sold_young = await animal(db_session, "SOLDY", sex=AnimalSex.MALE, category="Ndama Dume",
                              birth_date=date(2024, 1, 1), status=AnimalStatus.SOLD)
    sold_old = await animal(db_session, "SOLDO", sex=AnimalSex.MALE, category="Ndama Dume",
                            birth_date=date(2023, 1, 1), status=AnimalStatus.SOLD)
    too_young = await animal(db_session, "BABY", category="Ndama Jike", birth_date=date(2026, 10, 1))
    for i, calf in enumerate([sold_old, sold_young, alive, early_death, too_young], start=1):
        await calving(db_session, dam, i, calf.birth_date if i != 4 else date(2025, 1, 2), [live(calf)])
    await exit_event(db_session, early_death, EventType.DEATH, date(2025, 3, 1), cause="Pneumonia")
    await exit_event(db_session, sold_young, EventType.SOLD, date(2024, 5, 1), price="300000")
    await exit_event(db_session, sold_old, EventType.SOLD, date(2024, 2, 1), price="850000")

    body = await get_family(client, dam)
    p = body["productivity"]
    # All five live calves form the denominator; ALIVE and SOLDO reached seven months.
    assert (p["weaning_base"], p["weaned"], p["weaned_pct"]) == (5, 2, 40.0)
    assert (p["offspring_sold"], p["offspring_sales_tzs"], p["offspring_sold_unpriced"]) == (2, 1150000.0, 0)
    rows = {c["tag_number"]: c for g in body["offspring"] for c in g["calves"]}
    assert rows["SOLDO"]["note"] == "Sold 01 Feb 2024 · TZS 850,000"
    assert rows["DIED"]["note"] == "Died at 59 d · Pneumonia"
    assert rows["DIED"]["death_cause"] == "Pneumonia"


async def test_temp_tag_flag_own_offspring_and_siblings(client, db_session):
    dam = await animal(db_session, "MUM", birth_date=date(2015, 1, 1))
    daughter = await animal(db_session, "GIRL", birth_date=date(2020, 1, 1), dam_id=dam.id)
    temp = await animal(db_session, "TMP-1", category="Ndama Jike", birth_date=date(2026, 10, 1),
                        dam_id=dam.id, is_temp_tag=True)
    by_tag = await animal(db_session, "TAGKID", sex=AnimalSex.MALE, category="Ndama Dume",
                          birth_date=date(2024, 6, 1), mother_tag="mum")
    gc = await animal(db_session, "GRAND", category="Ndama Jike", birth_date=date(2025, 1, 1))
    await calving(db_session, daughter, 1, date(2025, 1, 1), [live(gc)])

    body = await get_family(client, dam)
    rows = {c["tag_number"]: c for g in body["offspring"] for c in g["calves"]}
    assert set(rows) == {"GIRL", "TMP-1", "TAGKID"}
    assert all(g["result"] == "NO_RECORD" for g in body["offspring"])
    assert rows["TMP-1"]["temp_tag_overdue"] is True and rows["GIRL"]["offspring_count"] == 1
    assert rows["TAGKID"]["offspring_count"] is None

    kid = await get_family(client, by_tag)
    assert kid["dam"]["tag_number"] == "MUM" and kid["offspring"] is None
    assert [s["tag_number"] for s in kid["siblings"]] == ["GIRL", "TMP-1"]
    assert (await get_family(client, temp))["dam"]["animal_id"] == dam.id


async def set_dam(client, a, tag, role="admin"):
    return await client.post(f"/api/animals/{a.id}/dam", json={"dam_tag": tag, "note": "vet record"},
                             headers=auth(role))


async def test_set_dam_validation(client, db_session):
    calf = await animal(db_session, "CALF", category="Ndama Jike", birth_date=date(2025, 1, 1))
    await animal(db_session, "BULL", sex=AnimalSex.MALE, category="Dume Mbegu", birth_date=date(2015, 1, 1))
    await animal(db_session, "NANNY", species=GOAT, birth_date=date(2015, 1, 1))
    await animal(db_session, "HEIFER", birth_date=date(2024, 6, 1))
    await animal(db_session, "AB-1", birth_date=date(2015, 1, 1))
    await animal(db_session, "AB-2", birth_date=date(2015, 1, 1))

    assert (await set_dam(client, calf, "x", role="data_entry")).status_code == 403
    for tag, text in [("BULL", "is male"), ("NANNY", "must be cattle"), ("NOPE", "No female cattle"),
                      ("HEIFER", "at least 283 days older"), ("AB", "matches 2 females"), ("CALF", "No female")]:
        r = await set_dam(client, calf, tag)
        assert r.status_code == 422 and text in r.json()["detail"], (tag, r.text)
    assert (await db_session.execute(select(AnimalDamChange))).scalars().all() == []


async def test_set_dam_writes_dam_and_audit(client, db_session):
    old = await animal(db_session, "OLD", birth_date=date(2012, 1, 1))
    new = await animal(db_session, "NEW", birth_date=date(2016, 1, 1))
    calf = await animal(db_session, "C1", category="Ndama Jike", birth_date=date(2025, 1, 1), dam_id=old.id,
                        mother_tag="OLD")
    unknown = await animal(db_session, "BOUGHT", acquisition_type=AnimalAcquisitionType.BOUGHT)

    r = await set_dam(client, calf, "new")
    assert r.status_code == 200, r.text
    assert r.json()["age_checked"] is True and r.json()["family"]["dam"]["tag_number"] == "NEW"
    await db_session.refresh(calf)
    assert (calf.dam_id, calf.mother_tag) == (new.id, "NEW")
    [row] = (await db_session.execute(select(AnimalDamChange))).scalars().all()
    assert (row.animal_id, row.old_dam_id, row.new_dam_id, row.old_mother_tag, row.new_mother_tag,
            row.age_checked, row.note, row.changed_by) == (calf.id, old.id, new.id, "OLD", "NEW", True, "vet record", 1)
    assert (await set_dam(client, calf, "NEW")).status_code == 422  # already the dam

    # Unknown birth date: allowed, recorded as unchecked.
    r = await set_dam(client, unknown, "OLD")
    assert r.status_code == 200 and r.json()["age_checked"] is False and "not checked" in r.json()["message"]
    # No loops: BOUGHT (now OLD's calf, no birth date so no age check) cannot become OLD's dam.
    r = await set_dam(client, old, "BOUGHT")
    assert r.status_code == 422 and "descendant" in r.json()["detail"]
