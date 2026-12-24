import React from 'react';
import { Link } from 'react-router-dom';
import { deathsUrl } from '../../lib/deathLinks';
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card';

// Every number links to /deaths with the bucket's own filters (decision 0021), so the list's head matches.
export function Drill({ bucket, children }) {
  const text = children ?? bucket?.head ?? 0;
  if (!bucket?.filters) return <span>{text}</span>;
  return <Link className="underline" to={deathsUrl(bucket.filters)}>{text}</Link>;
}

const pct = (value) => (value == null ? '—' : `${value}%`);
const nice = (text) => String(text ?? '').replace(/_/g, ' ');

function Section({ title, note, children }) {
  return <Card><CardHeader className="pb-2"><CardTitle className="text-lg">{title}</CardTitle>
    {note && <p className="text-sm text-muted-foreground">{note}</p>}</CardHeader>
    <CardContent>{children}</CardContent></Card>;
}

function Tile({ label, value, sub, bucket, tone }) {
  return <div className={`rounded-lg border p-3 ${tone === 'bad' ? 'border-red-300 bg-red-50' : ''}`}>
    <p className="text-xs text-muted-foreground">{label}</p>
    <p className="mt-1 text-2xl font-semibold">{bucket ? <Drill bucket={bucket}>{value}</Drill> : value}</p>
    {sub && <p className="mt-1 text-xs text-muted-foreground">{sub}</p>}
  </div>;
}

// One series, one hue: bar length = head; label carries the value (text ink, not the bar colour).
export function Bars({ items, labelOf = (b) => nice(b.label), empty = 'No deaths.' }) {
  const max = Math.max(1, ...items.map((b) => b.head));
  if (!items.some((b) => b.head)) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return <ul className="space-y-2">{items.map((b) => <li key={String(b.key)} className="grid grid-cols-[minmax(6rem,9rem)_1fr_auto] items-center gap-2 text-sm">
    <span className="truncate" title={labelOf(b)}>{labelOf(b)}</span>
    <span className="h-3 rounded-r bg-muted" aria-hidden="true">
      <span className="block h-3 rounded-r" title={`${labelOf(b)}: ${b.head}`}
        style={{ width: `${(b.head / max) * 100}%`, minWidth: b.head ? 4 : 0, background: '#b45309' }} /></span>
    <span className="w-10 text-right tabular-nums"><Drill bucket={b} /></span>
  </li>)}</ul>;
}

function Table({ head, rows }) {
  return <div className="overflow-x-auto"><table className="w-full text-left text-sm">
    <thead><tr>{head.map((h) => <th key={h} className="whitespace-nowrap border-b p-2 font-medium">{h}</th>)}</tr></thead>
    <tbody>{rows}</tbody></table></div>;
}

export function Tiles({ tiles }) {
  const t = tiles;
  return <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
    <Tile label="Deaths (head)" value={t.deaths.head} bucket={t.deaths} />
    <Tile label="Preventable (of reviewed)" value={pct(t.preventable.pct)} bucket={t.preventable}
      sub={<>{t.preventable.parts.map((p, i) => <span key={p.key}>{i ? ' · ' : ''}{p.key} <Drill bucket={p} /></span>)} of {t.preventable.head} reviewed</>} />
    <Tile label="Sudden" value={pct(t.sudden.pct)} bucket={t.sudden} sub={`${t.sudden.head} head`} />
    <Tile label="Not yet reviewed" value={t.not_reviewed.head} bucket={t.not_reviewed} />
    <Tile label="Overdue reviews" value={t.overdue_reviews.head} bucket={t.overdue_reviews}
      tone={t.overdue_reviews.head ? 'bad' : ''} sub={`${t.overdue_reviews.reviews} reviews`} />
    <Tile label="Open prevention actions" value={<Link className="underline" to={t.open_actions.link}>{t.open_actions.count}</Link>}
      tone={t.open_actions.overdue ? 'bad' : ''} sub={`${t.open_actions.overdue} past due`} />
  </div>;
}

export function AlertList({ alerts, isAdmin, onAcknowledge }) {
  if (!alerts?.length) return null;
  return <div className="space-y-2">{alerts.map((a) => <div key={a.id} role="alert"
    className="flex flex-wrap items-center gap-3 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
    <span className="font-medium">⚠ {a.head} sudden deaths ({a.species}) at {a.farm}, {a.window_start} to {a.window_end}</span>
    <Link className="underline" to={deathsUrl(a.filters)}>See deaths</Link>
    {isAdmin && onAcknowledge && <button type="button" className="rounded border border-red-400 px-2 py-1 hover:bg-red-100"
      onClick={() => onAcknowledge(a)}>Acknowledge…</button>}
  </div>)}</div>;
}

export function DeathTypeSection({ matrix }) {
  const types = matrix.total.map((b) => b.key);
  const grid = (entries, title) => <Section key={title} title={`How they died, by ${title}`}>
    <Table head={[title, 'Total', ...types.map(nice)]} rows={entries.map((e) => <tr key={String(e.key)} className="border-b last:border-0">
      <td className="whitespace-nowrap p-2 font-medium">{e.label}</td><td className="p-2"><Drill bucket={e} /></td>
      {types.map((t) => { const cell = e.by_type.find((b) => b.key === t); return <td key={t} className="p-2">{cell ? <Drill bucket={cell} /> : '·'}</td>; })}
    </tr>)} /></Section>;
  return <div className="space-y-4">
    <Section title="How they died"><Bars items={matrix.total} /></Section>
    {grid(matrix.farm, 'farm')}{grid(matrix.category, 'category')}{grid(matrix.month, 'month')}
  </div>;
}

function PreventTable({ title, entries }) {
  return <Section title={`Preventable, by ${title}`}>
    <Table head={[title, 'Reviewed', 'Yes', 'Likely', 'No', 'Preventable %']} rows={entries.map((e) => <tr key={String(e.key)} className="border-b last:border-0">
      <td className="whitespace-nowrap p-2 font-medium">{e.label}</td>
      <td className="p-2"><Drill bucket={{ ...e, head: e.reviewed }} /></td>
      {e.parts.map((p) => <td key={p.key} className="p-2"><Drill bucket={p} /></td>)}
      <td className="p-2">{pct(e.preventable_pct)}</td></tr>)} />
    {!entries.length && <p className="mt-2 text-sm text-muted-foreground">No submitted reviews yet.</p>}
  </Section>;
}

export function CausesSection({ data }) {
  const c = data.cause_agreement;
  const p = data.preventability;
  return <div className="space-y-4">
    <Section title="Logged cause vs confirmed cause" note="Reviewed deaths that had a cause logged.">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
        <Tile label="Agreement" value={pct(c.agreement_pct)} sub={`${c.compared} compared`} />
        <Tile label="Confirmed = logged" value={c.agree.head} bucket={c.agree} />
        <Tile label="Confirmed differs" value={c.differ.head} bucket={c.differ} />
      </div>
      {c.matrix.length > 0 && <div className="mt-4"><Table head={['Logged', 'Confirmed', 'Head']} rows={c.matrix.map((m) =>
        <tr key={`${m.logged_id}-${m.confirmed_id}`} className="border-b last:border-0">
          <td className="p-2">{m.logged}</td><td className={`p-2 ${m.agree ? '' : 'font-medium'}`}>{m.agree ? 'same' : m.confirmed}</td>
          <td className="p-2"><Drill bucket={m} /></td></tr>)} /></div>}
    </Section>
    <PreventTable title="cause" entries={p.cause} />
    <PreventTable title="farm" entries={p.farm} />
    <PreventTable title="category" entries={p.category} />
    <PreventTable title="treated by" entries={p.treated_by} />
  </div>;
}

export function AgeSection({ age, calfLoss }) {
  return <div className="space-y-4">
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
      <Tile label="Died before weaning (under 7 months)" value={age.young_stock.head} bucket={age.young_stock}
        sub={`${pct(age.young_stock.pct_of_deaths)} of deaths`} />
      {calfLoss && <Tile label="Calf loss to 7 months (registered calves)" value={pct(calfLoss.loss_pct)}
        sub={`${calfLoss.died_under_7m} of ${calfLoss.born} born this year`} />}
    </div>
    <Section title="Age at death"><Bars items={age.histogram} /></Section>
  </div>;
}

export function IllnessSection({ illness }) {
  return <div className="space-y-4">
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Tile label="Illness deaths" value={illness.total.head} bucket={illness.total} />
      {illness.treated.map((b) => <Tile key={b.key} label={b.label} value={b.head} bucket={b} />)}
      <Tile label="Median days sick → first treatment" value={illness.median_days_to_first_treatment ?? '—'} sub="Reviewed deaths with treatments" />
    </div>
    <Section title="Days sick before death"><Bars items={illness.days_sick} /></Section>
    <Section title="Days from first sick to first treatment" note="From submitted reviews (first sick date and treatment dates).">
      <Bars items={illness.days_to_first_treatment} empty="No reviewed illness deaths yet." /></Section>
    <Section title="Outcomes by who treated">
      <Table head={['Treated by', 'Deaths', 'Reviewed', 'Preventable %', 'Median days sick']} rows={illness.by_treated_by.map((e) =>
        <tr key={String(e.key)} className="border-b last:border-0"><td className="p-2 font-medium">{e.label}</td>
          <td className="p-2"><Drill bucket={e} /></td><td className="p-2">{e.reviewed}</td>
          <td className="p-2">{pct(e.preventable_pct)}</td><td className="p-2">{e.median_days_sick ?? '—'}</td></tr>)} />
    </Section>
  </div>;
}

export function PreventionSection({ prevention }) {
  return <div className="space-y-4">
    <p className="text-sm text-muted-foreground">Was the animal's group dipped, vaccinated and dewormed within the farm's schedule
      (Farm health → intervals) before it died? Group records only; there are no per-animal treatments.</p>
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Tile label="Overdue at death" value={pct(prevention.overdue_pct)} sub="of deaths with a schedule" />
      {prevention.statuses.map((b) => <Tile key={b.key} label={nice(b.label)} value={b.head} bucket={b} />)}
    </div>
    <Section title="By treatment type">
      <Table head={['Type', 'Overdue', 'OK', 'No schedule']} rows={prevention.by_type.map((t) =>
        <tr key={t.type} className="border-b last:border-0"><td className="p-2 font-medium capitalize">{t.type}</td>
          {t.statuses.map((b) => <td key={b.key} className="p-2"><Drill bucket={b} /></td>)}</tr>)} />
    </Section>
    <Section title="Overdue at death, by farm">
      <Table head={['Farm', 'Deaths', 'With schedule', 'Overdue', 'Overdue %']} rows={prevention.by_farm.map((f) =>
        <tr key={f.key} className="border-b last:border-0"><td className="p-2 font-medium">{f.label}</td>
          <td className="p-2"><Drill bucket={f} /></td><td className="p-2">{f.scheduled}</td>
          <td className="p-2"><Drill bucket={f.overdue} /></td><td className="p-2">{pct(f.overdue_pct)}</td></tr>)} />
    </Section>
  </div>;
}

export function DamsSection({ dams }) {
  return <Section title="Dams with 2 or more offspring deaths">
    {dams.length ? <Table head={['Dam', 'Offspring deaths', 'Offspring']} rows={dams.map((d) =>
      <tr key={d.dam_id} className="border-b last:border-0"><td className="p-2 font-medium"><Link className="underline" to={`/animals/${d.dam_id}`}>{d.label}</Link></td>
        <td className="p-2"><Drill bucket={d} /></td><td className="p-2">{d.offspring.join(', ')}</td></tr>)} />
      : <p className="text-sm text-muted-foreground">No dam has lost two or more offspring in this period.</p>}
  </Section>;
}

export function DisciplineSection({ discipline }) {
  const d = discipline;
  return <div className="space-y-4">
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Tile label="Median logging delay (days)" value={d.logging_delay.median_days ?? '—'} />
      <Tile label="Logged the same day" value={pct(d.logging_delay.same_day_pct)} />
      <Tile label="Reviews on time" value={pct(d.reviews.on_time_pct)} sub={<>{d.reviews.on_time} of <Drill bucket={{ filters: d.reviews.filters }}>{d.reviews.submitted}</Drill> submitted</>} />
      <Tile label="Actions open / past due" value={<Link className="underline" to={d.actions.link}>{d.actions.open} / {d.actions.overdue}</Link>}
        tone={d.actions.overdue ? 'bad' : ''} />
    </div>
    <Section title="Days from death to logging"><Bars items={d.logging_delay.bands} /></Section>
  </div>;
}
