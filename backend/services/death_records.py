"""Death list, death record and export (read-only). Decision 0019.

One row per animal a DEATH event killed, plus one "untagged" row for any head the event counted
without a linked animal (legacy count-only deaths). Each row carries `head`, so the sum of `head`
over a filter equals the mortality report's sum of `Event.count` for the same filter.
Derived filters (age group, sex, tag) and sorting run in Python over the date/farm/species/category/
type-filtered SQL result; farm-scale volumes (thousands of deaths) make this cheap.
"""
import csv
import io
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional
from xml.sax.saxutils import escape

from fastapi import HTTPException
from sqlalchemy import or_, select

from models import (
    Animal, AnimalNote, Category, DailyLog, DeathCause, Disease, Event, EventAnimalLink, EventType,
    FarmHealthEvent, Location, User,
)
from services.death_context import (
    DELAY_BANDS, PREVENTION_STATUSES, PREVENTION_TYPES, SICK_BANDS, TREATMENT_DELAY_BANDS, attach_context, delay_band, sick_band,
)
from services.herd_opening import EAT
from services.mortality_analytics import add_months

UNTAGGED = 'untagged'
AGE_GROUPS = ('0-7d', '8-30d', '1-3m', '3-7m', '7-24m', '2y+')
# awaiting = unreviewed and not pre-review; overdue = its review is past due (decision 0021).
REVIEW_STATUSES = ('unreviewed', 'reviewed', 'awaiting', 'overdue')
AGE_UNKNOWN = 'unknown'
NO_TREATER = '(none)'
PREVENTABLE = ('yes', 'likely', 'no', 'unknown')
HEALTH_WINDOW_DAYS = 30
COLUMNS = [  # (key, heading): list, CSV and Excel share this order
    ('tag', 'Tag'), ('species', 'Species'), ('category', 'Category'), ('sex', 'Sex'),
    ('age_label', 'Age at death'), ('age_group', 'Age group'), ('farm', 'Farm'), ('death_date', 'Death date'),
    ('logged_date', 'Logged date'), ('logging_delay_days', 'Logging delay (days)'), ('cause_logged', 'Logged cause'),
    ('cause_confirmed', 'Confirmed cause'), ('death_type', 'Death type'), ('days_sick', 'Days sick'),
    ('treated', 'Treated'), ('treated_by', 'Treated by'), ('dam_tag', 'Dam tag'), ('head', 'Head'),
    ('review_status', 'Review status'),
]
REVIEW_COLUMNS = [('preventable', 'Preventable'), ('reviewed_by', 'Reviewed by'), ('reviewed_at', 'Reviewed at'),
                  ('review_notes', 'Review notes')]
SORTABLE = {key for key, _ in COLUMNS} | {'age_days'}
TEXT_COLUMNS = {'tag', 'dam_tag'}


@dataclass
class DeathFilters:
    year: Optional[int] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    farm: List[int] = field(default_factory=list)
    species: List[str] = field(default_factory=list)
    category: List[int] = field(default_factory=list)
    sex: Optional[str] = None
    age_group: List[str] = field(default_factory=list)
    death_type: List[str] = field(default_factory=list)
    cause: Optional[str] = None
    cause_id: Optional[int] = None
    preventable: Optional[str] = None
    review_status: Optional[str] = None
    treated_by: Optional[str] = None
    tag: Optional[str] = None
    # Drill-down filters added for the mortality analytics (decision 0021).
    treated: Optional[str] = None             # yes | no
    treated_by_is: Optional[str] = None       # exact name, case-insensitive; '(none)' = no name
    dam_id: Optional[int] = None
    cause_logged_id: Optional[int] = None
    cause_match: Optional[str] = None         # agree | differ (reviewed deaths with a logged cause)
    days_sick_band: List[str] = field(default_factory=list)
    delay_band: List[str] = field(default_factory=list)
    treatment_delay_band: List[str] = field(default_factory=list)
    prevention: Optional[str] = None          # overdue | ok | no_schedule
    prevention_type: Optional[str] = None     # dipping | vaccination | deworming: `prevention` for that type only
    sort: str = 'death_date'
    order: str = 'desc'


def bad(message):
    raise HTTPException(status_code=422, detail=message)


def check_filters(f: DeathFilters) -> DeathFilters:
    from services.death_logging import DEATH_TYPES
    if f.year is not None and (f.date_from or f.date_to):
        bad('Use year or a date range, not both.')
    if f.year is not None:
        f.date_from, f.date_to = date(f.year, 1, 1), date(f.year, 12, 31)
    if f.date_from and f.date_to and f.date_from > f.date_to:
        bad('date_from must not be after date_to.')
    for value in f.age_group:
        if value not in AGE_GROUPS and value != AGE_UNKNOWN:
            bad(f"Unknown age group '{value}'. Use: {', '.join(AGE_GROUPS)}, {AGE_UNKNOWN}.")
    for name, allowed in (('days_sick_band', SICK_BANDS), ('delay_band', DELAY_BANDS),
                          ('treatment_delay_band', TREATMENT_DELAY_BANDS)):
        for value in getattr(f, name):
            if value not in allowed:
                bad(f"Unknown {name} '{value}'. Use: {', '.join(allowed)}.")
    if f.treated is not None and f.treated not in ('yes', 'no'):
        bad('treated must be yes or no.')
    if f.cause_match is not None and f.cause_match not in ('agree', 'differ'):
        bad('cause_match must be agree or differ.')
    if f.prevention is not None and f.prevention not in PREVENTION_STATUSES:
        bad(f"prevention must be one of {', '.join(PREVENTION_STATUSES)}.")
    if f.prevention_type is not None and f.prevention_type not in [t.value for t in PREVENTION_TYPES]:
        bad('prevention_type must be dipping, vaccination or deworming.')
    f.death_type = [value.upper() for value in f.death_type]
    for value in f.death_type:
        if value not in DEATH_TYPES and value != 'UNSPECIFIED':
            bad(f"Unknown death type '{value}'.")
    if f.preventable is not None and f.preventable not in PREVENTABLE:
        bad('preventable must be yes, likely, no or unknown.')
    if f.review_status is not None and f.review_status not in REVIEW_STATUSES:
        bad(f"review_status must be one of {', '.join(REVIEW_STATUSES)}.")
    if f.sort not in SORTABLE:
        bad(f"Cannot sort by '{f.sort}'.")
    if f.order not in ('asc', 'desc'):
        bad('order must be asc or desc.')
    return f


def age_group(birth: Optional[date], died: date) -> Optional[str]:
    if birth is None or birth > died:
        return None
    days = (died - birth).days
    if days <= 7:
        return '0-7d'
    if days <= 30:
        return '8-30d'
    for months, label in ((3, '1-3m'), (7, '3-7m'), (24, '7-24m')):
        if died < add_months(birth, months):
            return label
    return '2y+'


def age_label(days: Optional[int]) -> Optional[str]:
    if days is None:
        return None
    if days < 60:
        return f'{days} d'
    if days < 730:
        return f'{days // 30} mo'
    return f'{days // 365} y {days % 365 // 30} mo'


def eat_date(stamp: Optional[datetime]) -> Optional[date]:
    if stamp is None:
        return None
    if stamp.tzinfo is None:  # SQLite returns naive UTC
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(EAT).date()


def _base_query(f: DeathFilters):
    query = (select(Event, DailyLog.log_date, DailyLog.location_id, Location.name, Category.name_sw,
                    Category.name_en, DeathCause.name)
             .join(DailyLog, Event.daily_log_id == DailyLog.id)
             .join(Location, DailyLog.location_id == Location.id)
             .outerjoin(Category, Event.category_id == Category.id)
             .outerjoin(DeathCause, Event.cause_of_death_id == DeathCause.id)
             .where(Event.event_type == EventType.DEATH))
    if f.date_from:
        query = query.where(DailyLog.log_date >= f.date_from)
    if f.date_to:
        query = query.where(DailyLog.log_date <= f.date_to)
    if f.farm:
        query = query.where(DailyLog.location_id.in_(f.farm))
    if f.species:
        query = query.where(Event.species.in_(f.species))
    if f.category:
        query = query.where(Event.category_id.in_(f.category))
    if f.death_type:
        named = [t for t in f.death_type if t != 'UNSPECIFIED']
        clauses = [Event.death_type.in_(named)] if named else []
        if 'UNSPECIFIED' in f.death_type:
            clauses.append(Event.death_type.is_(None))
        query = query.where(or_(*clauses))
    return query


def _row(event, day, loc, farm, cat_sw, cat_en, cause_name, animal, dam_tag, head):
    birth = animal.birth_date if animal else None
    age_days = (day - birth).days if birth and birth <= day else None
    logged = eat_date(event.logged_at or event.created_at)
    sick = event.days_sick if event.days_sick is not None else (
        (day - event.sick_since).days if event.sick_since else None)
    delay = (logged - day).days if logged else None
    return dict(
        key=f'{event.id}-{animal.id}' if animal else f'{event.id}-u', id=event.id,
        animal_id=animal.id if animal else None, head=head,
        tag=animal.tag_number if animal else UNTAGGED, species=event.species.value,
        category_id=event.category_id, category=cat_sw or cat_en,
        sex=animal.sex.value if animal else None, age_days=age_days, age_label=age_label(age_days),
        age_group=age_group(birth, day), farm_id=loc, farm=farm, death_date=day, logged_date=logged,
        logging_delay_days=delay, delay_band=delay_band(delay), days_sick_band=sick_band(sick),
        dam_id=animal.dam_id if animal else None,
        cause_logged=cause_name or event.cause_of_death or None, cause_confirmed=None,
        cause_logged_id=event.cause_of_death_id, cause_id=event.cause_of_death_id,
        review_id=None, review_state=None, review_overdue=False,
        death_type=event.death_type, days_sick=sick, treated=bool((event.attending_vet or '').strip()),
        treated_by=event.attending_vet or None, dam_tag=dam_tag, review_status='unreviewed',
        preventable=None, reviewed_by=None, reviewed_at=None, review_notes=None,
    )


async def load_rows(db, f: DeathFilters):
    """All rows matching `f`, sorted. Callers paginate."""
    from services.tag_search import tag_match
    events = (await db.execute(_base_query(f))).all()
    ids = [e[0].id for e in events]
    links = {}
    if ids:
        for event_id, animal in (await db.execute(
                select(EventAnimalLink.event_id, Animal).join(Animal, EventAnimalLink.animal_id == Animal.id)
                .where(EventAnimalLink.event_id.in_(ids), EventAnimalLink.role == 'subject',
                       EventAnimalLink.is_active.is_(True)).order_by(Animal.tag_number))).all():
            links.setdefault(event_id, []).append(animal)
    dam_ids = {a.dam_id for group in links.values() for a in group if a.dam_id}
    dams = dict((await db.execute(select(Animal.id, Animal.tag_number).where(Animal.id.in_(dam_ids)))).all()) \
        if dam_ids else {}
    tag_ids = None
    if f.tag and f.tag.strip().lower() != UNTAGGED:
        tag_ids = set(await tag_match(db, f.tag))
    rows = []
    for event, day, loc, farm, cat_sw, cat_en, cause_name in events:
        animals = links.get(event.id, [])
        for animal in animals:
            rows.append(_row(event, day, loc, farm, cat_sw, cat_en, cause_name, animal,
                             dams.get(animal.dam_id) or animal.mother_tag or None, 1))
        remainder = (event.count or 0) - len(animals)
        if remainder > 0:
            rows.append(_row(event, day, loc, farm, cat_sw, cat_en, cause_name, None, None, remainder))
    await attach_reviews(db, rows)
    await attach_context(db, rows)
    cause = (f.cause or '').strip().lower()
    treated_by = (f.treated_by or '').strip().lower()

    def keep(row):
        if f.cause_id is not None and row['cause_id'] != f.cause_id:
            return False
        if f.sex and row['sex'] != f.sex:
            return False
        if f.age_group and (row['age_group'] or AGE_UNKNOWN) not in f.age_group:
            return False
        if cause and cause not in ((row['cause_logged'] or '').lower(), (row['cause_confirmed'] or '').lower()):
            return False
        if treated_by and treated_by not in (row['treated_by'] or '').lower():
            return False
        if f.review_status in REVIEW_STATUSES[:2] and row['review_status'] != f.review_status:
            return False
        if f.review_status == 'awaiting' and (row['review_status'] == 'reviewed' or row['review_state'] == 'pre_review'):
            return False
        if f.review_status == 'overdue' and not row['review_overdue']:
            return False
        if f.treated is not None and row['treated'] != (f.treated == 'yes'):
            return False
        if f.treated_by_is is not None:
            wanted = f.treated_by_is.strip().lower()
            name = (row['treated_by'] or '').strip().lower()
            if name != ('' if wanted == NO_TREATER else wanted):
                return False
        if f.dam_id is not None and row['dam_id'] != f.dam_id:
            return False
        if f.cause_logged_id is not None and row['cause_logged_id'] != f.cause_logged_id:
            return False
        if f.cause_match is not None:
            if row['review_status'] != 'reviewed' or row['cause_logged_id'] is None:
                return False
            if (row['cause_id'] == row['cause_logged_id']) != (f.cause_match == 'agree'):
                return False
        if f.days_sick_band and row['days_sick_band'] not in f.days_sick_band:
            return False
        if f.delay_band and row['delay_band'] not in f.delay_band:
            return False
        if f.treatment_delay_band and row['treatment_delay_band'] not in f.treatment_delay_band:
            return False
        if f.prevention is not None:
            found = row['prevention'][f.prevention_type] if f.prevention_type else row['prevention_status']
            if found != f.prevention:
                return False
        if f.preventable and (row['preventable'] or 'unknown') != f.preventable:
            return False
        if f.tag and f.tag.strip().lower() == UNTAGGED:
            return row['animal_id'] is None
        if tag_ids is not None and row['animal_id'] not in tag_ids:
            return False
        return True

    rows = [row for row in rows if keep(row)]
    present = [row for row in rows if row[f.sort] is not None]
    missing = [row for row in rows if row[f.sort] is None]
    present.sort(key=lambda row: (row[f.sort], row['death_date'], row['id'], row['key']), reverse=f.order == 'desc')
    return present + missing  # blanks last either way


async def death_record(db, event_id: int, animal_id: Optional[int]):
    found = (await db.execute(_base_query(DeathFilters()).where(Event.id == event_id))).first()
    if found is None:
        raise HTTPException(status_code=404, detail='Death record not found')
    event, day, loc, farm, cat_sw, cat_en, cause_name = found
    linked = (await db.scalars(select(Animal).join(EventAnimalLink, EventAnimalLink.animal_id == Animal.id).where(
        EventAnimalLink.event_id == event_id, EventAnimalLink.role == 'subject',
        EventAnimalLink.is_active.is_(True)).order_by(Animal.tag_number))).all()
    if animal_id is not None:
        animal = next((a for a in linked if a.id == animal_id), None)
        if animal is None:
            raise HTTPException(status_code=404, detail='This animal is not part of the death record')
    else:
        animal = linked[0] if len(linked) == 1 else None
    dam = await db.get(Animal, animal.dam_id) if animal and animal.dam_id else None
    dam_tag = dam.tag_number if dam else (animal.mother_tag if animal else None)
    head = 1 if animal else max((event.count or 0) - len(linked), 0)
    row = _row(event, day, loc, farm, cat_sw, cat_en, cause_name, animal, dam_tag, head)
    await attach_reviews(db, [row])
    await attach_context(db, [row])
    disease = await db.get(Disease, event.disease_id) if event.disease_id else None
    creator = await db.get(User, event.created_by) if event.created_by else None
    since = day - timedelta(days=HEALTH_WINDOW_DAYS)
    notes = (await db.scalars(select(AnimalNote).where(
        AnimalNote.animal_id == animal.id, AnimalNote.note_date >= since, AnimalNote.note_date <= day)
        .order_by(AnimalNote.note_date.desc()))).all() if animal else []
    group = [g for g in (await db.scalars(select(FarmHealthEvent).where(
        FarmHealthEvent.location_id == loc, FarmHealthEvent.event_date >= since, FarmHealthEvent.event_date <= day,
        or_(FarmHealthEvent.species.is_(None), FarmHealthEvent.species == event.species))
        .order_by(FarmHealthEvent.event_date.desc()))).all()
        if not g.category_ids or event.category_id in g.category_ids]
    return dict(
        death={**row, 'count': event.count, 'notes': event.notes, 'cause_detail': event.cause_of_death,
               'last_seen_healthy': event.last_seen_healthy, 'sick_since': event.sick_since,
               'predator': event.predator, 'slaughter_reason': event.slaughter_reason,
               'disease': disease.name if disease else None, 'logged_at': event.logged_at,
               'daily_log_id': event.daily_log_id},
        animal=None if animal is None else dict(
            id=animal.id, tag=animal.tag_number, name=animal.name, species=animal.species.value,
            sex=animal.sex.value, birth_date=animal.birth_date, status=animal.status.value,
            category=row['category'], farm=farm, acquisition_type=animal.acquisition_type.value
            if animal.acquisition_type else None),
        other_animals=[dict(id=a.id, tag=a.tag_number) for a in linked if animal is None or a.id != animal.id],
        dam=None if not dam_tag else dict(id=dam.id if dam else None, tag=dam_tag,
                                          status=dam.status.value if dam else None),
        health_window=dict(date_from=since, date_to=day),
        animal_events=[dict(date=n.note_date, type=n.note_type.value, text=n.content) for n in notes],
        group_events=[dict(date=g.event_date, type=g.event_type.value, product=g.product_name, dosage=g.dosage,
                           head_count=g.head_count, notes=g.notes) for g in group],
        review=None if row['review_id'] is None else dict(
            id=row['review_id'], state=row['review_state'], overdue=row['review_overdue'],
            confirmed_cause=row['cause_confirmed'], preventable=row['preventable'],
            reviewed_by=row['reviewed_by'], reviewed_at=row['reviewed_at'], notes=row['review_notes']),
        history=[dict(action='logged', at=event.logged_at or event.created_at,
                      by=creator.name if creator else None)],
    )


async def attach_reviews(db, rows):
    """Fill each row's review fields; a submitted confirmed cause becomes the row's cause_id."""
    from services.death_reviews import pre_review_on, reviews_by_death
    found = await reviews_by_death(db, [row['id'] for row in rows])
    for row in rows:
        review = found.get((row['id'], row['animal_id']))
        if review is None:
            # Logged before REVIEWS_START_DATE: shown as "not reviewed (pre-review)", never due.
            if pre_review_on(row['logged_date']):
                row['review_state'] = 'pre_review'
            continue
        confirmed_id = review.pop('confirmed_cause_id')
        row.update(review)
        if confirmed_id is not None:
            row['cause_id'] = confirmed_id


def _cell(key, value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def export_csv(rows) -> bytes:
    columns = COLUMNS + REVIEW_COLUMNS
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([heading for _, heading in columns])
    for row in rows:
        # A leading tab keeps spreadsheet apps from turning tags like 0012 or 1E5 into numbers.
        writer.writerow([f'\t{row[key]}' if key in TEXT_COLUMNS and row[key] else _cell(key, row[key])
                         for key, _ in columns])
    return ('\ufeff' + out.getvalue()).encode('utf-8')


def _xlsx_cell(ref, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def _col(index):
    name = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def export_xlsx(rows) -> bytes:
    """Minimal Office Open XML workbook (stdlib only). Tags are always text cells."""
    columns = COLUMNS + REVIEW_COLUMNS
    lines = ['<row r="1">' + ''.join(_xlsx_cell(f'{_col(i)}1', h) for i, (_, h) in enumerate(columns)) + '</row>']
    for r, row in enumerate(rows, start=2):
        cells = []
        for i, (key, _) in enumerate(columns):
            value = _cell(key, row[key])
            if value == '':
                continue
            cells.append(_xlsx_cell(f'{_col(i)}{r}', str(value) if key in TEXT_COLUMNS else value))
        lines.append(f'<row r="{r}">' + ''.join(cells) + '</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{"".join(lines)}</sheetData></worksheet>')
    parts = {
        '[Content_Types].xml': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>',
        '_rels/.rels': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        'xl/workbook.xml': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Deaths" sheetId="1" r:id="rId1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>',
        'xl/worksheets/sheet1.xml': sheet,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return out.getvalue()
