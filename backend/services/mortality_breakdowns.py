"""Mortality analytics beyond the rates report (decision 0021). Read-only.

Every figure is computed from the death list's own rows (services/death_records.load_rows), and every
bucket carries `filters`: the /api/deaths query that lists exactly the deaths it counts, so that list's
`total_head` equals the bucket's `head` (tests/test_mortality_breakdowns.py checks each one).
Counts are head, as in the death list. Definitions are in docs/DOMAIN.md "Mortality analytics".

Review-level figures (reviews on time) and action counts are not deaths: their `filters` list the deaths
they cover, and `link` points to the review list.
"""
import statistics
from collections import OrderedDict
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from sqlalchemy import select

from models import DeathReview, DeathReviewAction
from services.death_context import DELAY_BANDS, PREVENTION_TYPES, SICK_BANDS, TREATMENT_DELAY_BANDS
from services.death_logging import DEATH_TYPES
from services.death_records import AGE_GROUPS, AGE_UNKNOWN, NO_TREATER, DeathFilters, load_rows
from services.death_reviews import aware
from services.herd_opening import eat_today
from services.mortality_analytics import add_months

TYPE_ORDER = ('SUDDEN', 'ILLNESS', 'PREDATOR', 'ACCIDENT', 'BIRTH_RELATED', 'SLAUGHTER', 'UNSPECIFIED')
assert set(TYPE_ORDER) - {'UNSPECIFIED'} == DEATH_TYPES
YOUNG_GROUPS = ('0-7d', '8-30d', '1-3m', '3-7m')  # died before 7 months = before weaning (DOMAIN)
PREVENTABLE_YES = ('yes', 'likely')
REVIEWS_LINK = '/death-reviews'


def pct(part, whole) -> Optional[float]:
    return round(part / whole * 100, 1) if whole else None


def head(rows) -> int:
    return sum(row['head'] for row in rows)


def base_params(f: DeathFilters) -> dict:
    """The page filters as /api/deaths params (year becomes its date range)."""
    out = {}
    if f.date_from:
        out['date_from'] = f.date_from
    if f.date_to:
        out['date_to'] = f.date_to
    if f.farm:
        out['farm'] = list(f.farm)
    if f.species:
        out['species'] = [getattr(s, 'value', s) for s in f.species]
    if f.category:
        out['category'] = list(f.category)
    return out


def _type(row) -> str:
    return row['death_type'] or 'UNSPECIFIED'


def _month_range(month: str, f: DeathFilters) -> dict:
    year, m = int(month[:4]), int(month[5:])
    start = date(year, m, 1)
    end = add_months(start, 1) - timedelta(days=1)
    if f.date_from and start < f.date_from:
        start = f.date_from
    if f.date_to and end > f.date_to:
        end = f.date_to
    return dict(date_from=start, date_to=end)


class Builder:
    def __init__(self, f: DeathFilters, rows: List[dict]):
        self.f, self.rows, self.base = f, rows, base_params(f)

    def bucket(self, key, label, rows, extra, **more) -> dict:
        return dict(key=key, label=label, head=head(rows), filters={**self.base, **extra}, **more)

    @staticmethod
    def group(rows, key: Callable) -> "OrderedDict":
        groups = OrderedDict()
        for row in rows:
            groups.setdefault(key(row), []).append(row)
        return groups

    # -------------------------------------------------------------- dimensions
    def dims(self):
        """(name, key fn, label fn, filter fn) for farm, category and month."""
        return (
            ('farm', lambda r: r['farm_id'], lambda r: r['farm'], lambda k: {'farm': [k]}),
            ('category', lambda r: r['category_id'], lambda r: r['category'] or 'Uncategorised',
             lambda k: {'category': [k]} if k is not None else None),
            ('month', lambda r: r['death_date'].strftime('%Y-%m'), lambda r: r['death_date'].strftime('%Y-%m'),
             lambda k: _month_range(k, self.f)),
        )

    def by_type(self, rows, extra) -> List[dict]:
        out = []
        for kind in TYPE_ORDER:
            part = [r for r in rows if _type(r) == kind]
            if part:
                out.append(self.bucket(kind, kind.lower().replace('_', ' '), part, {**extra, 'death_type': [kind]}))
        return out

    def death_type_matrix(self) -> dict:
        out = {}
        for name, key, label, extra in self.dims():
            groups = self.group(self.rows, key)
            entries = []
            for k, part in sorted(groups.items(), key=lambda kv: (kv[0] is None, str(label(kv[1][0])))):
                ext = extra(k)
                if ext is None:  # uncategorised deaths have no category filter
                    entries.append(dict(key=None, label=label(part[0]), head=head(part), filters=None,
                                        by_type=[{**b, 'filters': None} for b in self.by_type(part, {})]))
                    continue
                entries.append({**self.bucket(k, label(part[0]), part, ext), 'by_type': self.by_type(part, ext)})
            out[name] = entries
        out['total'] = self.by_type(self.rows, {})
        return out

    # -------------------------------------------------------------- reviews
    def reviewed(self, rows=None):
        return [r for r in (self.rows if rows is None else rows) if r['review_status'] == 'reviewed']

    def preventability_entry(self, k, lbl, rows, extra) -> dict:
        reviewed = self.reviewed(rows)
        parts = {}
        for value in ('yes', 'likely', 'no'):
            part = [r for r in reviewed if r['preventable'] == value]
            parts[value] = self.bucket(value, value, part, {**extra, 'review_status': 'reviewed', 'preventable': value})
        prevent = parts['yes']['head'] + parts['likely']['head']
        return dict(key=k, label=lbl, head=head(reviewed), reviewed=head(reviewed), preventable=prevent,
                    preventable_pct=pct(prevent, head(reviewed)),
                    filters={**self.base, **extra, 'review_status': 'reviewed'}, parts=list(parts.values()))

    def preventability(self) -> dict:
        reviewed = self.reviewed()
        dims = [d for d in self.dims() if d[0] != 'month'] + [
            ('cause', lambda r: r['cause_id'], lambda r: r['cause_confirmed'] or r['cause_logged'] or 'Unknown',
             lambda k: {'cause_id': k} if k is not None else None),
            ('treated_by', lambda r: (r['treated_by'] or '').strip().lower(),
             lambda r: (r['treated_by'] or '').strip() or 'Nobody recorded',
             lambda k: {'treated_by_is': k or NO_TREATER}),
        ]
        out = {'total': self.preventability_entry('all', 'All reviewed', reviewed, {})}
        for name, key, label, extra in dims:
            entries = []
            for k, part in self.group(reviewed, key).items():
                ext = extra(k)
                if ext is None:
                    continue
                entries.append(self.preventability_entry(k, label(part[0]), part, ext))
            out[name] = sorted(entries, key=lambda e: (-(e['preventable_pct'] or 0), -e['reviewed'], str(e['label'])))
        return out

    def cause_agreement(self) -> dict:
        comparable = [r for r in self.reviewed() if r['cause_logged_id'] is not None]
        agree = [r for r in comparable if r['cause_id'] == r['cause_logged_id']]
        differ = [r for r in comparable if r['cause_id'] != r['cause_logged_id']]
        pairs = OrderedDict()
        for row in comparable:
            pairs.setdefault((row['cause_logged_id'], row['cause_logged'], row['cause_id'], row['cause_confirmed']),
                             []).append(row)
        matrix = [dict(logged_id=lid, logged=lname, confirmed_id=cid, confirmed=cname, agree=lid == cid,
                       head=head(part),
                       filters={**self.base, 'review_status': 'reviewed', 'cause_logged_id': lid, 'cause_id': cid})
                  for (lid, lname, cid, cname), part in sorted(pairs.items(), key=lambda kv: -head(kv[1]))]
        return dict(compared=head(comparable), agreement_pct=pct(head(agree), head(comparable)),
                    filters={**self.base, 'review_status': 'reviewed'},
                    agree=self.bucket('agree', 'Confirmed = logged', agree, {'cause_match': 'agree'}),
                    differ=self.bucket('differ', 'Confirmed differs', differ, {'cause_match': 'differ'}),
                    matrix=matrix)

    # -------------------------------------------------------------- age
    def age(self) -> dict:
        histogram = [self.bucket(g, g, [r for r in self.rows if (r['age_group'] or AGE_UNKNOWN) == g],
                                 {'age_group': [g]}) for g in AGE_GROUPS + (AGE_UNKNOWN,)]
        young = [r for r in self.rows if r['age_group'] in YOUNG_GROUPS]
        return dict(histogram=histogram,
                    young_stock=dict(**self.bucket('young', 'Died before weaning (under 7 months)', young,
                                                   {'age_group': list(YOUNG_GROUPS)}),
                                     pct_of_deaths=pct(head(young), head(self.rows))))

    # -------------------------------------------------------------- illness
    def illness(self) -> dict:
        sick = [r for r in self.rows if r['death_type'] == 'ILLNESS']
        ill = {'death_type': ['ILLNESS']}
        days_sick = [self.bucket(b, b, [r for r in sick if r['days_sick_band'] == b], {**ill, 'days_sick_band': [b]})
                     for b in SICK_BANDS]
        reviewed = self.reviewed(sick)
        to_treatment = [self.bucket(b, b.replace('_', ' '), [r for r in reviewed if r['treatment_delay_band'] == b],
                                    {**ill, 'review_status': 'reviewed', 'treatment_delay_band': [b]})
                        for b in TREATMENT_DELAY_BANDS]
        delays = [r['treatment_delay_days'] for r in reviewed if r['treatment_delay_days'] is not None]
        treated = [self.bucket(v, label, [r for r in sick if r['treated'] == (v == 'yes')], {**ill, 'treated': v})
                   for v, label in (('yes', 'Treated'), ('no', 'Not treated'))]
        by_person = []
        for k, part in self.group(sick, lambda r: (r['treated_by'] or '').strip().lower()).items():
            entry = self.preventability_entry(k, (part[0]['treated_by'] or '').strip() or 'Nobody recorded', part,
                                              {**ill, 'treated_by_is': k or NO_TREATER})
            sick_days = [r['days_sick'] for r in part if r['days_sick'] is not None]
            entry.update(head=head(part), filters={**self.base, **ill, 'treated_by_is': k or NO_TREATER},
                         median_days_sick=statistics.median(sick_days) if sick_days else None)
            by_person.append(entry)
        by_person.sort(key=lambda e: (-e['head'], str(e['label'])))
        return dict(total=self.bucket('illness', 'Illness deaths', sick, ill), days_sick=days_sick,
                    days_to_first_treatment=to_treatment,
                    median_days_to_first_treatment=statistics.median(delays) if delays else None,
                    treated=treated, by_treated_by=by_person)

    # -------------------------------------------------------------- prevention
    def prevention(self) -> dict:
        status = [self.bucket(s, s.replace('_', ' '), [r for r in self.rows if r['prevention_status'] == s],
                              {'prevention': s}) for s in ('overdue', 'ok', 'no_schedule')]
        by_type = []
        for kind in PREVENTION_TYPES:
            entries = [self.bucket(s, s.replace('_', ' '), [r for r in self.rows if r['prevention'][kind.value] == s],
                                   {'prevention': s, 'prevention_type': kind.value})
                       for s in ('overdue', 'ok', 'no_schedule')]
            by_type.append(dict(type=kind.value, statuses=entries))
        by_farm = []
        for k, part in self.group(self.rows, lambda r: r['farm_id']).items():
            overdue = [r for r in part if r['prevention_status'] == 'overdue']
            scheduled = [r for r in part if r['prevention_status'] != 'no_schedule']
            by_farm.append(dict(**self.bucket(k, part[0]['farm'], part, {'farm': [k]}),
                                overdue=self.bucket('overdue', 'Overdue at death', overdue,
                                                    {'farm': [k], 'prevention': 'overdue'}),
                                scheduled=head(scheduled), overdue_pct=pct(head(overdue), head(scheduled))))
        by_farm.sort(key=lambda e: (-(e['overdue_pct'] or 0), str(e['label'])))
        overdue = status[0]['head']
        scheduled = overdue + status[1]['head']
        return dict(statuses=status, overdue_pct=pct(overdue, scheduled), by_type=by_type, by_farm=by_farm)

    # -------------------------------------------------------------- dams
    def dams(self) -> List[dict]:
        out = []
        for dam_id, part in self.group([r for r in self.rows if r['dam_id']], lambda r: r['dam_id']).items():
            if head(part) >= 2:
                out.append(dict(**self.bucket(dam_id, part[0]['dam_tag'] or f'#{dam_id}', part, {'dam_id': dam_id}),
                                dam_id=dam_id, offspring=[r['tag'] for r in part]))
        return sorted(out, key=lambda e: (-e['head'], str(e['label'])))


async def _review_facts(db, review_ids):
    if not review_ids:
        return [], []
    reviews = (await db.scalars(select(DeathReview).where(DeathReview.id.in_(review_ids)))).all()
    actions = (await db.scalars(select(DeathReviewAction).where(DeathReviewAction.review_id.in_(review_ids)))).all()
    return reviews, actions


async def breakdowns(db, f: DeathFilters, today: Optional[date] = None) -> Dict:
    rows = await load_rows(db, f)
    b = Builder(f, rows)
    today = today or eat_today()
    all_ids = {r['review_id'] for r in rows if r['review_id']}
    reviews, actions = await _review_facts(db, all_ids)
    open_actions = [a for a in actions if a.status == 'OPEN']
    overdue_actions = [a for a in open_actions if a.due_date is not None and a.due_date < today]
    submitted = [r for r in reviews if r.status == 'SUBMITTED']
    on_time = [r for r in submitted if r.submitted_at is not None and aware(r.submitted_at) <= aware(r.due_at)]

    total = head(rows)
    reviewed = b.reviewed()
    preventable = [r for r in reviewed if r['preventable'] in PREVENTABLE_YES]
    sudden = [r for r in rows if r['death_type'] == 'SUDDEN']
    awaiting = [r for r in rows if r['review_status'] != 'reviewed' and r['review_state'] != 'pre_review']
    overdue = [r for r in rows if r['review_overdue']]
    delays = [r['logging_delay_days'] for r in rows if r['logging_delay_days'] is not None]
    known_delay = [r for r in rows if r['delay_band'] != 'unknown']
    same_day = [r for r in known_delay if r['delay_band'] == 'same_day']
    action_ids = sorted({a.review_id for a in open_actions})

    tiles = dict(
        deaths=b.bucket('deaths', 'Deaths', rows, {}),
        preventable=dict(**b.bucket('preventable', 'Preventable (of reviewed)', reviewed, {'review_status': 'reviewed'}),
                         preventable=head(preventable), pct=pct(head(preventable), head(reviewed)),
                         parts=[b.bucket(v, v, [r for r in reviewed if r['preventable'] == v],
                                         {'review_status': 'reviewed', 'preventable': v}) for v in PREVENTABLE_YES]),
        sudden=dict(**b.bucket('sudden', 'Sudden deaths', sudden, {'death_type': ['SUDDEN']}), pct=pct(head(sudden), total)),
        not_reviewed=b.bucket('not_reviewed', 'Not yet reviewed', awaiting, {'review_status': 'awaiting'}),
        overdue_reviews=dict(**b.bucket('overdue_reviews', 'Overdue reviews', overdue, {'review_status': 'overdue'}),
                             reviews=len({r['review_id'] for r in overdue})),
        open_actions=dict(key='open_actions', label='Open prevention actions', count=len(open_actions),
                          overdue=len(overdue_actions), link=REVIEWS_LINK, review_ids=action_ids, filters=None),
    )
    discipline = dict(
        logging_delay=dict(
            median_days=statistics.median(delays) if delays else None,
            same_day_pct=pct(head(same_day), head(known_delay)),
            bands=[b.bucket(x, x.replace('_', ' '), [r for r in rows if r['delay_band'] == x], {'delay_band': [x]})
                   for x in DELAY_BANDS]),
        reviews=dict(submitted=len(submitted), on_time=len(on_time), on_time_pct=pct(len(on_time), len(submitted)),
                     filters={**b.base, 'review_status': 'reviewed'}, link=REVIEWS_LINK),
        actions=dict(open=len(open_actions), overdue=len(overdue_actions), link=REVIEWS_LINK, review_ids=action_ids),
    )
    return dict(
        filters=b.base, total_head=total, tiles=tiles, death_type=b.death_type_matrix(),
        preventability=b.preventability(), cause_agreement=b.cause_agreement(), age=b.age(),
        illness=b.illness(), prevention=b.prevention(), dams=b.dams(), discipline=discipline,
    )
