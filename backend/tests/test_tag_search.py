from datetime import date

import pytest

from conftest import FARM_ID, auth, category_id
from models import Animal, AnimalAcquisitionType, AnimalIdentifier, AnimalIdentifierType, AnimalSex, SpeciesType

pytestmark = pytest.mark.asyncio


async def cow(db, tag, sex=AnimalSex.FEMALE):
    animal = Animal(tag_number=tag, species=SpeciesType.CATTLE, sex=sex,
                    category_id=await category_id(db, SpeciesType.CATTLE), location_id=FARM_ID,
                    acquisition_type=AnimalAcquisitionType.BORN, acquisition_date=date(2020, 1, 1))
    db.add(animal)
    await db.flush()
    return animal


async def search(client, query, **params):
    response = await client.get('/api/animals', params={'search': query, **params}, headers=auth('viewer'))
    assert response.status_code == 200, response.text
    return response.json()


async def test_three_tags_one_cow_visual_and_eid(client, db_session):
    animal = await cow(db_session, 'PRIMARY')
    await cow(db_session, 'UNRELATED')
    for kind, value in [(AnimalIdentifierType.VISUAL_TAG, 'V-123'),
                        (AnimalIdentifierType.EID, '901020000131504'),
                        (AnimalIdentifierType.OTHER, 'V123')]:
        db_session.add(AnimalIdentifier(animal_id=animal.id, id_type=kind, id_value=value))
    await db_session.commit()
    for query in [' v - 123 ', '901020000131504', hex(901020000131504), format(901020000131504, '016X')]:
        page = await search(client, query, page_size=1)
        assert page['total'] == 1
        assert [row['id'] for row in page['items']] == [animal.id]
        assert page['items'][0]['matched_tag']['id_value'] in {'V-123', '901020000131504'}
        assert len(page['items'][0]['search_tags']) == 3


async def test_tiers_and_no_contains(client, db_session):
    exact = await cow(db_session, '123')
    suffix = await cow(db_session, '4123')
    prefix = await cow(db_session, '1234')
    await cow(db_session, 'X123X')
    await db_session.commit()
    assert [a['id'] for a in await search(client, '123')] == [exact.id]
    exact.tag_number = 'REMOVED'
    await db_session.commit()
    assert [a['id'] for a in await search(client, '123')] == [suffix.id]
    suffix.tag_number = 'ALSO-REMOVED'
    await db_session.commit()
    assert [a['id'] for a in await search(client, '123')] == [prefix.id]
    assert await search(client, 'NO-MATCH') == []
    assert await search(client, '23X') != []  # suffix is allowed
    assert await search(client, '23') == []  # short suffix is not
    assert await search(client, 'X12') != []  # prefix is allowed
    assert await search(client, '12', sex='male') == []
    assert await search(client, 'MOVED') != []
    assert await search(client, 'MOVE') == []  # interior-only match is forbidden
    assert await search(client, ' - ') == []
    assert await search(client, '%') == []  # LIKE metacharacters are literal


async def test_active_only_scoping_and_hex_storage(client, db_session):
    female = await cow(db_session, 'FEMALE')
    await cow(db_session, '123', AnimalSex.MALE)
    db_session.add_all([
        AnimalIdentifier(animal_id=female.id, id_type=AnimalIdentifierType.VISUAL_TAG, id_value='4123'),
        AnimalIdentifier(animal_id=female.id, id_type=AnimalIdentifierType.EID, id_value=hex(901020000131504)),
        AnimalIdentifier(animal_id=female.id, id_type=AnimalIdentifierType.OTHER, id_value='DEAD', is_active=False),
    ])
    await db_session.commit()
    assert [a['id'] for a in await search(client, '123', sex='female')] == [female.id]
    assert [a['id'] for a in await search(client, '901020000131504')] == [female.id]
    assert await search(client, 'DEAD') == []
    assert await search(client, '901020000131504', species='goat') == []


async def test_lookup_counts_animals_not_identifier_rows(client, db_session):
    animal = await cow(db_session, 'MAIN')
    for value in ['901020000131504', hex(901020000131504)]:
        db_session.add(AnimalIdentifier(animal_id=animal.id, id_type=AnimalIdentifierType.EID, id_value=value))
    await db_session.commit()
    response = await client.get('/api/animals/lookup-by-id',
                                params={'id_type': 'eid', 'id_value': '901020000131504'}, headers=auth('viewer'))
    assert response.status_code == 200, response.text
    assert response.json()['animal']['id'] == animal.id


async def test_pd_import_and_reports_resolve_visual_alias(client, db_session):
    dam = await cow(db_session, 'MOTHER')
    calf = await cow(db_session, 'CALF')
    calf.mother_tag = ' visual-42 '
    calf.birth_date = date(2026, 11, 1)
    db_session.add(AnimalIdentifier(animal_id=dam.id, id_type=AnimalIdentifierType.VISUAL_TAG, id_value='VISUAL42'))
    await db_session.commit()
    response = await client.post('/api/admin/import/pd-tests', headers=auth('admin'), files={
        'file': ('pd.csv', b'tag_number,test_date,result,months_pregnant,vet,notes\nvisual-42,2026-11-02,yes,1,,\n', 'text/csv')})
    assert response.status_code == 200, response.text
    assert response.json()['matched'] == 1
    response = await client.get(f'/api/animals/{calf.id}', headers=auth('viewer'))
    assert response.json()['mother_animal_id'] == dam.id
    from services.dam_resolution import resolve_mother_tags
    rows = await resolve_mother_tags(db_session)
    assert (calf.id, dam.id, date(2026, 11, 1)) in rows
