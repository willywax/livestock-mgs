"""Calendar-year mortality analytics (decision 0016): at-risk, rates, series, insights.

Definitions (docs/DOMAIN.md "Mortality"):
- at_risk(farm, species, category, year) = head on 1 Jan + inflows from 1 Jan to as_of. Inflows are live
  births, BOUGHT, GIFT_IN, TRANSFER in, CATEGORY_CHANGE/WEANING into the category and register category
  transitions into it.
- A death counts against the category on its event (None = "Uncategorised").
- Totals over several categories or farms do not add up rows: category moves, and transfers between
  farms inside the filter, are not new animals for the total.
"""
import calendar
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from models import Animal, AnimalStatus, Category, DailyLog, DeathCause, Event, EventAnimalLink, EventType, Location, MortalityTarget, SpeciesType
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.herd_opening import STOCK_EVENT_COLUMNS, OpeningResult, load_herd_openings, transition_moves

ACQUISITIONS = (EventType.BIRTH, EventType.BOUGHT, EventType.GIFT_IN)
CATEGORY_MOVES = (EventType.CATEGORY_CHANGE, EventType.WEANING)
# Event types for which services.stock.event_stock_adjustments returns a positive delta for a positive count.
INFLOW_TYPES = ACQUISITIONS + CATEGORY_MOVES + (EventType.TRANSFER,)
# Outflow types add stock only with a negative count (counts are not validated, KNOWN_ISSUES K07).
NEGATIVE_INFLOW_TYPES = (EventType.SOLD, EventType.MISSING, EventType.GIFT_OUT)
UNKNOWN_CAUSE = "Unknown"
CALF_AGE_MONTHS = 7
INSIGHT_MIN_DEATHS = 5
INSIGHT_P_VALUE = 0.05
INSIGHT_LIMIT = 5
ZERO_BASELINE_EXPECTED = 0.5  # expected deaths when last year had none, so an outbreak still shows


def same_point_last_year(as_of: date) -> date:
    """Same day one year earlier; 29 Feb maps to 28 Feb."""
    try:
        return as_of.replace(year=as_of.year - 1)
    except ValueError:
        return date(as_of.year - 1, 2, 28)


def default_bucket(date_from: date, date_to: date) -> str:
    days = (date_to - date_from).days + 1
    if days <= 62:
        return "day"
    if days <= 366:
        return "week"
    return "month"


def add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def rate(deaths: int, at_risk: int) -> Optional[float]:
    return round(deaths / at_risk * 100, 2) if at_risk > 0 else None


# ---------- Poisson ----------

def poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    total, term = 0.0, math.exp(-lam)
    for i in range(k + 1):
        if i:
            term *= lam / i
        total += term
    return min(total, 1.0)


def poisson_p(observed: int, expected: float) -> Tuple[str, float]:
    """One-sided p-value in the direction of the change: ('up'|'down'|'same', p)."""
    if observed > expected:
        return "up", max(0.0, 1.0 - poisson_cdf(observed - 1, expected))
    if observed < expected:
        return "down", poisson_cdf(observed, expected)
    return "same", 1.0


# ---------- Per-event inflows ----------

def positive_deltas(event, log_location_id):
    """The positive entries of services.stock.event_stock_adjustments(event, log_location_id), without the
    general function's overhead (this runs for every event of two years per report). Kept equal to it
    by tests/test_mortality_analytics.py::test_positive_deltas_match_event_stock_adjustments."""
    if not event.is_stock_event:
        return ()
    kind = event.event_type
    if kind == EventType.BIRTH and event.offspring:
        return [(log_location_id, event.species, row['category_id'], 1)
                for row in event.offspring if row['outcome'] == 'LIVE']
    count = event.count
    if kind == EventType.TRANSFER:
        if not event.category_id:
            return ()
        out = []
        if event.from_location_id and -count > 0:
            out.append((event.from_location_id, event.species, event.category_id, -count))
        if event.to_location_id and count > 0:
            out.append((event.to_location_id, event.species, event.category_id, count))
        return out
    if kind in CATEGORY_MOVES:
        out = []
        if event.from_category_id and -count > 0:
            out.append((log_location_id, event.species, event.from_category_id, -count))
        if event.to_category_id and count > 0:
            out.append((log_location_id, event.species, event.to_category_id, count))
        return out
    if kind in ACQUISITIONS:
        return [(log_location_id, event.species, event.category_id, count)] if event.category_id and count > 0 else ()
    if kind in (EventType.DEATH, EventType.SOLD, EventType.MISSING, EventType.GIFT_OUT):
        return [(log_location_id, event.species, event.category_id, -count)] if event.category_id and -count > 0 else ()
    return ()


# ---------- One year of data ----------

@dataclass
class YearData:
    year: int
    as_of: date
    opening: Dict[tuple, int] = field(default_factory=dict)        # (loc, sp, cat) -> head
    opening_sources: set = field(default_factory=set)
    opening_saved: bool = False
    opening_stale: bool = False
    cat_inflow: Dict[tuple, int] = field(default_factory=dict)     # (loc, sp, cat) -> head in
    farm_inflow: Dict[tuple, int] = field(default_factory=dict)    # (loc, sp) -> head new to the farm
    internal_transfers: Dict[tuple, int] = field(default_factory=dict)  # (sp, cat) -> moved between farms in scope
    deaths: List[tuple] = field(default_factory=list)              # (day, loc, sp, cat|None, count, cause)

    def deaths_until(self, day):
        return [row for row in self.deaths if row[0] <= day]


async def load_year(db: AsyncSession, year: int, as_of: date, location_id: Optional[int],
                    species: Optional[SpeciesType], opening: OpeningResult,
                    deaths_until: Optional[date] = None) -> YearData:
    """Opening, inflows up to as_of, and deaths up to `deaths_until` (default 31 Dec: last year's full
    cumulative line). Read-only."""
    data = YearData(year=year, as_of=as_of)
    jan1 = date(year, 1, 1)
    deaths_until = deaths_until or date(year, 12, 31)

    def in_scope(loc, sp):
        return (location_id is None or loc == location_id) and (species is None or sp == species)

    data.opening_saved, data.opening_stale = opening.saved, opening.stale
    for (loc, sp, cat), (head, source) in opening.rows.items():
        if in_scope(loc, sp):
            data.opening[(loc, sp, cat)] = head
            if head:
                data.opening_sources.add(source)

    # Only deaths and the event types that can add head, filtered in SQL; executed on the connection
    # (no ORM result processing). Python still applies the exact scope rules below.
    query = (select(*STOCK_EVENT_COLUMNS, DailyLog.log_date, DailyLog.location_id.label("log_location_id"),
                    DeathCause.name.label("cause_name"))
             .join(DailyLog, Event.daily_log_id == DailyLog.id)
             .outerjoin(DeathCause, Event.cause_of_death_id == DeathCause.id)
             .where(DailyLog.log_date >= jan1, DailyLog.log_date <= min(max(deaths_until, as_of), date(year, 12, 31)))
             .where(or_(and_(Event.event_type == EventType.DEATH, DailyLog.log_date <= deaths_until),
                        and_(or_(Event.event_type.in_(INFLOW_TYPES),
                                 and_(Event.event_type.in_(NEGATIVE_INFLOW_TYPES), Event.count < 0)),
                             DailyLog.log_date <= as_of)))
             .order_by(DailyLog.log_date, Event.id))
    if species is not None:
        query = query.where(Event.species == species)
    if location_id is not None:
        query = query.where(or_(DailyLog.location_id == location_id, Event.from_location_id == location_id,
                                Event.to_location_id == location_id))
    cat_inflow, farm_inflow, internal = data.cat_inflow, data.farm_inflow, data.internal_transfers
    deaths, death_rows = data.deaths, []
    death_type, transfer_type = EventType.DEATH, EventType.TRANSFER
    conn = await db.connection()
    for row in (await conn.execute(query)).all():
        kind, log_loc = row.event_type, row.log_location_id
        if kind == death_type:
            if in_scope(log_loc, row.species):
                death_rows.append(row)
            continue
        for loc, sp, cat, delta in positive_deltas(row, log_loc):
            if not in_scope(loc, sp):
                continue
            key = (loc, sp, cat)
            cat_inflow[key] = cat_inflow.get(key, 0) + delta
            if kind in ACQUISITIONS:
                farm_key = (loc, sp)
                farm_inflow[farm_key] = farm_inflow.get(farm_key, 0) + delta
            elif kind == transfer_type:
                farm_key = (loc, sp)
                farm_inflow[farm_key] = farm_inflow.get(farm_key, 0) + delta
                if row.from_location_id is not None and in_scope(row.from_location_id, sp):
                    internal[(sp, cat)] = internal.get((sp, cat), 0) + delta

    # A submitted death review's confirmed cause replaces the logged cause for the head it covers.
    from services.death_reviews import cause_heads
    heads = await cause_heads(conn, [(row.id, row.count or 0, None, row.cause_name) for row in death_rows])
    for row in death_rows:
        for _cause_id, name, head in heads[row.id]:
            deaths.append((row.log_date, row.log_location_id, row.species, row.category_id, head,
                           name or UNKNOWN_CAUSE))

    def add(bucket, key, n):
        bucket[key] = bucket.get(key, 0) + n

    for day, loc, sp, _from_cat, to_cat in await transition_moves(db, jan1, as_of):
        if in_scope(loc, sp):
            add(data.cat_inflow, (loc, sp, to_cat), 1)
    return data


def category_at_risk(data: YearData) -> Dict[tuple, int]:
    """(sp, cat) -> at risk across the farms in scope."""
    result = {}
    for (loc, sp, cat), head in data.opening.items():
        result[(sp, cat)] = result.get((sp, cat), 0) + head
    for (loc, sp, cat), n in data.cat_inflow.items():
        result[(sp, cat)] = result.get((sp, cat), 0) + n
    for key, n in data.internal_transfers.items():
        result[key] = result.get(key, 0) - n
    return result


def farm_at_risk(data: YearData) -> Dict[tuple, int]:
    """(loc, sp) -> at risk on that farm (category moves are not new animals)."""
    result = {}
    for (loc, sp, _cat), head in data.opening.items():
        result[(loc, sp)] = result.get((loc, sp), 0) + head
    for key, n in data.farm_inflow.items():
        result[key] = result.get(key, 0) + n
    return result


def total_at_risk(data: YearData, category_id: Optional[int]) -> int:
    if category_id is not None:
        return sum(n for (sp, cat), n in category_at_risk(data).items() if cat == category_id)
    internal = sum(data.internal_transfers.values())
    return sum(farm_at_risk(data).values()) - internal


def death_counts(rows, key_fn):
    result = {}
    for row in rows:
        key = key_fn(row)
        result[key] = result.get(key, 0) + row[4]
    return result


# ---------- Buckets ----------

def bucket_ranges(date_from: date, date_to: date, bucket: str):
    ranges, start = [], date_from
    while start <= date_to:
        if bucket == "day":
            end = start
        elif bucket == "week":
            end = start + timedelta(days=6 - start.weekday())  # weeks end on Sunday
        else:
            end = date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
        end = min(end, date_to)
        label = (start.isoformat() if bucket == "day" else
                 f"{start.isocalendar()[0]}-W{start.isocalendar()[1]:02d}" if bucket == "week" else
                 start.strftime("%Y-%m"))
        ranges.append((start, end, label))
        start = end + timedelta(days=1)
    return ranges


def cat_key(category_id):
    return "none" if category_id is None else str(category_id)


# ---------- Report ----------

async def calf_loss(db, year, as_of, location_id, species):
    jan1 = date(year, 1, 1)
    query = (select(Animal.id, Animal.birth_date, Animal.birth_farm_id, Animal.location_id, Animal.status,
                    Animal.status_changed_at)
             .where(Animal.birth_date >= jan1, Animal.birth_date <= as_of))
    if species is not None:
        query = query.where(Animal.species == species)
    calves = [a for a in (await db.execute(query)).all()
              if location_id is None or (a.birth_farm_id or a.location_id) == location_id]
    dead = [a for a in calves if a.status == AnimalStatus.DEAD]
    death_dates = {}
    if dead:
        rows = (await db.execute(
            select(EventAnimalLink.animal_id, DailyLog.log_date)
            .join(Event, EventAnimalLink.event_id == Event.id)
            .join(DailyLog, Event.daily_log_id == DailyLog.id)
            .where(EventAnimalLink.animal_id.in_([a.id for a in dead]), EventAnimalLink.is_active.is_(True),
                   Event.event_type == EventType.DEATH))).all()
        for animal_id, day in rows:
            if animal_id not in death_dates or day < death_dates[animal_id]:
                death_dates[animal_id] = day
    died = 0
    for animal in dead:
        day = death_dates.get(animal.id) or (animal.status_changed_at.date() if animal.status_changed_at else None)
        if day is not None and day <= as_of and day < add_months(animal.birth_date, CALF_AGE_MONTHS):
            died += 1
    return {"born": len(calves), "died_under_7m": died, "loss_pct": rate(died, len(calves)), "source": "register"}


def build_insights(this: YearData, last: YearData, names: dict, farm_names: dict, category_id: Optional[int]):
    """Rule-based sentences: category and farm rate vs the same point last year (Poisson, one-sided)."""
    candidates = []

    def consider(label, deaths, at_risk, ly_deaths, ly_at_risk):
        if deaths < INSIGHT_MIN_DEATHS or at_risk <= 0 or ly_at_risk <= 0:
            return
        ly_rate = ly_deaths / ly_at_risk
        expected = ly_rate * at_risk if ly_deaths > 0 else ZERO_BASELINE_EXPECTED
        direction, p = poisson_p(deaths, expected)
        if direction == "same" or p >= INSIGHT_P_VALUE:
            return
        word = "up from" if direction == "up" else "down from"
        text = (f"{label}: {deaths} deaths so far, {deaths / at_risk * 100:.1f}% of {at_risk} at risk, "
                f"{word} {ly_rate * 100:.1f}% at this point last year (p={p:.3f}).")
        candidates.append((direction == "up", deaths / expected, text))

    this_deaths, last_deaths = this.deaths_until(this.as_of), last.deaths_until(last.as_of)
    by_cat = death_counts(this_deaths, lambda r: (r[2], r[3]))
    ly_by_cat = death_counts(last_deaths, lambda r: (r[2], r[3]))
    at_risk, ly_at_risk = category_at_risk(this), category_at_risk(last)
    for key in sorted(set(by_cat) | set(at_risk), key=lambda k: (k[0].value, -1 if k[1] is None else k[1])):
        if category_id is not None and key[1] != category_id:
            continue
        consider(f"{names.get(key[1], 'Uncategorised')} ({key[0].value})", by_cat.get(key, 0),
                 at_risk.get(key, 0), ly_by_cat.get(key, 0), ly_at_risk.get(key, 0))
    if category_id is None:
        by_farm = death_counts(this_deaths, lambda r: (r[1], r[2]))
        ly_by_farm = death_counts(last_deaths, lambda r: (r[1], r[2]))
        farm_risk, ly_farm_risk = farm_at_risk(this), farm_at_risk(last)
        for key in sorted(set(by_farm) | set(farm_risk), key=lambda k: (k[0], k[1].value)):
            consider(f"{farm_names.get(key[0], 'Unknown farm')} {key[1].value}", by_farm.get(key, 0),
                     farm_risk.get(key, 0), ly_by_farm.get(key, 0), ly_farm_risk.get(key, 0))
    # Worst first: rises by size of the rise, then falls.
    candidates.sort(key=lambda c: (not c[0], -c[1] if c[0] else c[1]))
    return [text for _up, _ratio, text in candidates[:INSIGHT_LIMIT]]


async def year_analytics(db: AsyncSession, *, year: int, as_of: date, location_id: Optional[int],
                         species: Optional[SpeciesType], category_id: Optional[int], bucket: Optional[str]) -> dict:
    """All calendar-year fields of the mortality report. Never writes."""
    jan1 = date(year, 1, 1)
    ly_as_of = same_point_last_year(as_of)
    openings = await load_herd_openings(db, [year - 1, year])
    this = await load_year(db, year, as_of, location_id, species, openings[year], deaths_until=as_of)
    last = await load_year(db, year - 1, ly_as_of, location_id, species, openings[year - 1])

    categories = {c.id: c for c in (await db.execute(select(Category))).scalars().all()}
    names = {cid: c.name_sw for cid, c in categories.items()}
    farm_names = {row.id: row.name for row in (await db.execute(select(Location))).scalars().all()}
    targets = {(t.species, t.category_id): float(t.target_pct) for t in
               (await db.execute(select(MortalityTarget).where(MortalityTarget.year == year))).scalars().all()}

    deaths_ytd = this.deaths_until(as_of)
    if category_id is not None:
        deaths_ytd_f = [r for r in deaths_ytd if r[3] == category_id]
    else:
        deaths_ytd_f = deaths_ytd

    # by_category
    at_risk, ly_at_risk = category_at_risk(this), category_at_risk(last)
    by_cat = death_counts(deaths_ytd, lambda r: (r[2], r[3]))
    ly_by_cat = death_counts(last.deaths_until(ly_as_of), lambda r: (r[2], r[3]))
    causes = {}
    for row in deaths_ytd:
        per = causes.setdefault((row[2], row[3]), {})
        per[row[5]] = per.get(row[5], 0) + row[4]
    keys = [k for k in set(at_risk) | set(by_cat) if at_risk.get(k, 0) > 0 or by_cat.get(k, 0) > 0]
    if category_id is not None:
        keys = [k for k in keys if k[1] == category_id]

    def sort_key(k):
        cat = categories.get(k[1])
        return (k[0].value, cat.sort_order if cat else 999, k[1] if k[1] is not None else 10 ** 9)
    keys.sort(key=sort_key)

    def target_for(sp, cat):
        return targets.get((sp, cat), targets.get((sp, None)))

    category_keys, by_category = [], []
    for sp, cat in keys:
        name = names.get(cat, "Uncategorised")
        category_keys.append(dict(key=cat_key(cat), species=sp, category_id=cat, category_name=name))
        cause_counts = causes.get((sp, cat), {})
        top = (sorted(cause_counts.items(), key=lambda kv: (kv[0] == UNKNOWN_CAUSE, -kv[1], kv[0]))[0][0]
               if cause_counts else None)
        by_category.append(dict(
            key=cat_key(cat), species=sp, category_id=cat, category_name=name,
            at_risk=at_risk.get((sp, cat), 0), deaths=by_cat.get((sp, cat), 0),
            rate_pct=rate(by_cat.get((sp, cat), 0), at_risk.get((sp, cat), 0)),
            last_year_rate_pct=rate(ly_by_cat.get((sp, cat), 0), ly_at_risk.get((sp, cat), 0)),
            target_pct=target_for(sp, cat), top_cause=top))
    zero = {entry["key"]: 0 for entry in category_keys}

    # series
    bucket = bucket or default_bucket(jan1, as_of)
    daily = {}
    for row in deaths_ytd_f:
        daily[row[0]] = daily.get(row[0], 0) + row[4]
    ranges = bucket_ranges(jan1, as_of, bucket)
    bucket_counts = [dict(zero) for _ in ranges]
    index_of = {}
    for index, (start, end, _label) in enumerate(ranges):
        for offset in range((end - start).days + 1):
            index_of[start + timedelta(days=offset)] = index
    for row in deaths_ytd_f:
        index = index_of.get(row[0])
        if index is not None:
            counts = bucket_counts[index]
            key = cat_key(row[3])
            counts[key] = counts.get(key, 0) + row[4]
    series = [dict(start=start, end=end, label=label, deaths=sum(counts.values()), by_category=counts)
              for (start, end, label), counts in zip(ranges, bucket_counts)]
    if bucket == "day":
        for index, point in enumerate(series):
            window = series[max(0, index - 6):index + 1]
            point["avg_7d"] = round(sum(p["deaths"] for p in window) / len(window), 2)

    # cause x category
    matrix = {}
    for row in deaths_ytd_f:
        cell = matrix.setdefault(row[5], dict(zero))
        cell[cat_key(row[3])] = cell.get(cat_key(row[3]), 0) + row[4]
    cause_matrix = [dict(cause_name=name, by_category=cells, total=sum(cells.values()))
                    for name, cells in sorted(matrix.items(), key=lambda kv: (kv[0] == UNKNOWN_CAUSE, -sum(kv[1].values()), kv[0]))]

    # cumulative by day of year
    def cumulative(rows, until):
        per_day, running, out = {}, 0, []
        for row in rows:
            if category_id is None or row[3] == category_id:
                doy = row[0].toordinal() - date(row[0].year, 1, 1).toordinal() + 1
                per_day[doy] = per_day.get(doy, 0) + row[4]
        for doy in range(1, until + 1):
            running += per_day.get(doy, 0)
            out.append(running)
        return out
    this_line = cumulative(deaths_ytd, as_of.timetuple().tm_yday)
    last_line = cumulative(last.deaths, date(year - 1, 12, 31).timetuple().tm_yday)
    length = max(len(last_line), date(year, 12, 31).timetuple().tm_yday)
    cumulative_points = [dict(day_of_year=doy,
                              this_year=this_line[doy - 1] if doy <= len(this_line) else None,
                              last_year=last_line[doy - 1] if doy <= len(last_line) else None)
                         for doy in range(1, length + 1)]

    # tiles
    total_deaths = sum(r[4] for r in deaths_ytd_f)
    risk_now = total_at_risk(this, category_id)
    ly_deaths = sum(r[4] for r in last.deaths_until(ly_as_of) if category_id is None or r[3] == category_id)
    risk_ly = total_at_risk(last, category_id)
    elapsed = (as_of - jan1).days + 1
    days_in_year = 366 if calendar.isleap(year) else 365
    projected = round(total_deaths / elapsed * days_in_year, 1) if elapsed > 0 else None
    tile_target = None
    if species is not None:
        tile_target = target_for(species, category_id) if category_id is not None else targets.get((species, None))
    tiles = dict(deaths=total_deaths, at_risk=risk_now, rate_ytd=rate(total_deaths, risk_now),
                 rate_last_year_same_point=rate(ly_deaths, risk_ly), projected_full_year=projected,
                 projected_rate_pct=round(projected / risk_now * 100, 2) if projected is not None and risk_now > 0 else None,
                 target=tile_target)

    sources = this.opening_sources
    source = "mixed" if len(sources) > 1 else next(iter(sources)) if sources else "none"  # opening_balance | reconstructed

    return dict(
        year=year, as_of=as_of, last_year_as_of=ly_as_of, bucket=bucket, herd_opening_source=source,
        opening_source="saved" if this.opening_saved else "computed (not saved)",
        stale=this.opening_stale or last.opening_stale,
        stale_years=[d.year for d in (last, this) if d.opening_stale],
        categories=category_keys, series=series, by_category=by_category, cause_matrix=cause_matrix,
        cumulative=cumulative_points, tiles=tiles,
        calf_loss=await calf_loss(db, year, as_of, location_id, species),
        insights=build_insights(this, last, names, farm_names, category_id),
    )
