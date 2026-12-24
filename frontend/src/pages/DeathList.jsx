import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { createDeathReview, exportDeaths, getCategories, getDeaths, getLocations } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { PRE_REVIEW_LABEL } from '../lib/deathReviews';
import { DRILL_KEYS, deathsSearch, recordUrl, searchToFilters } from '../lib/deathLinks';
import { DEATH_TYPES } from '../components/DeathFields';
import { Button } from '../components/ui/button';
import { Card, CardContent } from '../components/ui/card';
import { Input } from '../components/ui/input';

const SPECIES = { cattle: 'Cattle', sheep: 'Sheep', goat: 'Goats' };
const AGE_GROUPS = ['0-7d', '8-30d', '1-3m', '3-7m', '7-24m', '2y+'];
export const COLUMNS = [
  ['tag', 'Tag'], ['species', 'Species'], ['category', 'Category'], ['sex', 'Sex'], ['age_days', 'Age'],
  ['farm', 'Farm'], ['death_date', 'Died'], ['logged_date', 'Logged'], ['logging_delay_days', 'Delay (d)'],
  ['cause_logged', 'Cause logged → confirmed'], ['death_type', 'How'], ['days_sick', 'Days sick'],
  ['treated', 'Treated'], ['dam_tag', 'Dam'], ['review_status', 'Review'],
];
const label = (value) => (value || '').toLowerCase().replace('_', ' ');

function Checks({ title, options, value, onChange }) {
  return <fieldset className="text-sm"><legend className="font-medium">{title}</legend>
    <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">{options.map(([key, text]) => <label key={key} className="flex items-center gap-1">
      <input type="checkbox" checked={value.includes(String(key))}
        onChange={(e) => onChange(e.target.checked ? [...value, String(key)] : value.filter((v) => v !== String(key)))} />{text}
    </label>)}</div></fieldset>;
}

function cell(row, key) {
  if (key === 'tag') return row.animal_id ? row.tag : <span className="rounded bg-slate-100 px-2 py-0.5 text-xs">untagged</span>;
  if (key === 'species') return SPECIES[row.species] || row.species;
  if (key === 'age_days') return row.age_label || '—';
  if (key === 'cause_logged') return <>{row.cause_logged || '—'}{row.cause_confirmed ? ` → ${row.cause_confirmed}` : ''}</>;
  if (key === 'death_type') return label(row.death_type) || '—';
  if (key === 'treated') return row.treated ? `yes${row.treated_by ? ` (${row.treated_by})` : ''}` : 'no';
  if (key === 'review_status') {
    if (!row.review_id) return row.review_state === 'pre_review' ? <span className="text-muted-foreground">{PRE_REVIEW_LABEL}</span> : 'none';
    const text = row.review_overdue ? 'overdue' : row.review_state;
    return <Link to={`/death-reviews/${row.review_id}`} onClick={(e) => e.stopPropagation()}
      className={`underline ${row.review_overdue ? 'font-medium text-red-700' : ''}`}>{text}</Link>;
  }
  const value = row[key];
  return value == null || value === '' ? '—' : String(value);
}

export default function DeathList() {
  const location = useLocation();
  const navigate = useNavigate();
  const filters = searchToFilters(location.search);
  const search = deathsSearch(filters);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [farms, setFarms] = useState([]);
  const [categories, setCategories] = useState([]);
  const [draft, setDraft] = useState(filters);
  const [exporting, setExporting] = useState('');
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [selected, setSelected] = useState({});
  const [grouping, setGrouping] = useState(false);
  const picked = Object.values(selected);
  // A row can join a new review when it has none or only a pending one (the backend merges it).
  const selectable = (row) => !row.review_id || row.review_state === 'pending';
  const toggle = (row) => setSelected((old) => {
    const next = { ...old };
    if (next[row.key]) delete next[row.key]; else next[row.key] = row;
    return next;
  });

  async function startGroupReview() {
    setGrouping(true);
    try {
      const { data: review } = await createDeathReview({ deaths: picked.map((r) => ({ event_id: r.id, animal_id: r.animal_id })) });
      toast.success(`Review #${review.id} covers ${picked.length} deaths`);
      navigate(`/death-reviews/${review.id}`);
    } catch (err) {
      toast.error(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not start the review');
    } finally { setGrouping(false); }
  }

  useEffect(() => { getLocations().then(({ data: rows }) => setFarms(rows)).catch(() => {}); }, []);
  useEffect(() => {
    Promise.all(Object.keys(SPECIES).map((sp) => getCategories(sp).then(({ data: rows }) => rows.map((c) => ({ ...c, species: sp })))))
      .then((lists) => setCategories(lists.flat())).catch(() => {});
  }, []);
  useEffect(() => {
    let active = true;
    setError(''); setData(null); setDraft(searchToFilters(location.search));
    getDeaths(search).then(({ data: body }) => { if (active) setData(body); })
      .catch((err) => { if (active) setError(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not load deaths.'); });
    return () => { active = false; };
  }, [search, location.search]);

  const go = (next) => navigate(`/deaths?${deathsSearch(next)}`);
  const apply = (e) => { e.preventDefault(); go({ ...draft, page: '' }); };
  const set = (patch) => setDraft((old) => ({ ...old, ...patch }));
  const sortBy = (key) => go({ ...filters, sort: key, order: filters.sort === key && filters.order === 'asc' ? 'desc' : 'asc', page: '' });
  const page = Number(filters.page || 1);
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  async function download(format) {
    setExporting(format);
    try {
      const { data: blob } = await exportDeaths(deathsSearch({ ...filters, page: '', page_size: '' }), format);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url; link.download = `deaths.${format}`; link.click();
      URL.revokeObjectURL(url);
    } catch { toast.error('Export failed'); } finally { setExporting(''); }
  }

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><h1 className="font-heading text-3xl font-bold">Death records</h1>
        <p className="mt-1 text-sm text-muted-foreground">One row per animal; legacy count-only deaths show as untagged with their head count.</p></div>
      <div className="flex gap-2"><Link to="/reports/mortality" className="self-center text-sm underline">Mortality dashboard</Link>
        <Button variant="outline" disabled={!!exporting} onClick={() => download('csv')}>{exporting === 'csv' ? 'Exporting…' : 'Export CSV'}</Button>
        <Button variant="outline" disabled={!!exporting} onClick={() => download('xlsx')}>{exporting === 'xlsx' ? 'Exporting…' : 'Export Excel'}</Button></div>
    </div>
    <Card><CardContent className="pt-6"><form onSubmit={apply} className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      <label className="text-sm">From<Input type="date" value={draft.date_from} onChange={(e) => set({ date_from: e.target.value, year: '' })} /></label>
      <label className="text-sm">To<Input type="date" value={draft.date_to} onChange={(e) => set({ date_to: e.target.value, year: '' })} /></label>
      <label className="text-sm">Year<Input type="number" min="2000" value={draft.year} onChange={(e) => set({ year: e.target.value, date_from: '', date_to: '' })} /></label>
      <label className="text-sm">Tag<Input value={draft.tag} placeholder="Tag, EID or 'untagged'" onChange={(e) => set({ tag: e.target.value })} /></label>
      <Checks title="Farm" options={farms.map((f) => [f.id, f.name])} value={draft.farm} onChange={(farm) => set({ farm })} />
      <Checks title="Species" options={Object.entries(SPECIES)} value={draft.species} onChange={(species) => set({ species })} />
      <Checks title="How did it die?" options={[...DEATH_TYPES.map((t) => [t, label(t)]), ['UNSPECIFIED', 'not recorded']]}
        value={draft.death_type} onChange={(death_type) => set({ death_type })} />
      <Checks title="Age at death" options={AGE_GROUPS.map((g) => [g, g])} value={draft.age_group} onChange={(age_group) => set({ age_group })} />
      <label className="text-sm">Category<select multiple value={draft.category} className="mt-1 block h-24 w-full rounded-md border bg-background p-1"
        onChange={(e) => set({ category: [...e.target.selectedOptions].map((o) => o.value) })}>
        {categories.filter((c) => !draft.species.length || draft.species.includes(c.species)).map((c) =>
          <option key={c.id} value={c.id}>{SPECIES[c.species]} · {c.name_sw}</option>)}</select></label>
      <label className="text-sm">Sex<select value={draft.sex} onChange={(e) => set({ sex: e.target.value })} className="mt-1 block w-full rounded-md border bg-background p-2">
        <option value="">Any</option><option value="female">Female</option><option value="male">Male</option></select></label>
      <label className="text-sm">Cause (logged or confirmed)<Input value={draft.cause} onChange={(e) => set({ cause: e.target.value, cause_id: '' })} /></label>
      <label className="text-sm">Treated by<Input value={draft.treated_by} onChange={(e) => set({ treated_by: e.target.value })} /></label>
      <label className="text-sm">Review status<select value={draft.review_status} onChange={(e) => set({ review_status: e.target.value })} className="mt-1 block w-full rounded-md border bg-background p-2">
        <option value="">Any</option><option value="unreviewed">Not reviewed</option><option value="awaiting">Not reviewed (excl. pre-review)</option>
        <option value="overdue">Review overdue</option><option value="reviewed">Reviewed</option></select></label>
      <label className="text-sm">Preventable<select value={draft.preventable} onChange={(e) => set({ preventable: e.target.value })} className="mt-1 block w-full rounded-md border bg-background p-2">
        <option value="">Any</option><option value="yes">Yes</option><option value="likely">Likely</option><option value="no">No</option><option value="unknown">Unknown</option></select></label>
      <div className="flex items-end gap-2 xl:col-span-2"><Button type="submit">Apply filters</Button>
        <Button type="button" variant="outline" onClick={() => navigate('/deaths')}>Clear</Button>
        {filters.cause_id && <span className="text-xs text-muted-foreground">Filtered by one structured cause from the dashboard.</span>}
        {DRILL_KEYS.some((key) => [].concat(filters[key] || []).length) && <span className="text-xs text-muted-foreground">
          Also filtered from the mortality page: {DRILL_KEYS.filter((key) => [].concat(filters[key] || []).length)
            .map((key) => `${key.replace(/_/g, ' ')} = ${[].concat(filters[key]).join(', ')}`).join('; ')}. Clear to remove.</span>}</div>
    </form></CardContent></Card>
    {error ? <p role="alert" className="rounded-lg bg-red-50 p-4 text-red-800">{error}</p> : !data ? <p role="status" className="rounded-lg border p-8">Loading deaths…</p> : <>
      <div className="flex flex-wrap items-center gap-3"><p className="text-sm text-muted-foreground">{data.total} rows · {data.total_head} head</p>
        {isAdmin && <><Button size="sm" disabled={!picked.length || grouping} onClick={startGroupReview}>
          {grouping ? 'Starting…' : `Start group review${picked.length ? ` (${picked.length})` : ''}`}</Button>
          {picked.length > 0 && <button type="button" className="text-sm underline" onClick={() => setSelected({})}>Clear selection</button>}
          <span className="text-xs text-muted-foreground">Tick deaths with no review yet (or a pending one) to review them together.</span></>}</div>
      <div className="overflow-x-auto rounded-lg border"><table className="w-full text-left text-sm">
        <thead><tr>{isAdmin && <th className="border-b p-2"><span className="sr-only">Select</span></th>}{COLUMNS.map(([key, heading]) => <th key={key} className="border-b p-2 font-medium">
          <button type="button" className="whitespace-nowrap" onClick={() => sortBy(key)}>{heading}{filters.sort === key ? (filters.order === 'asc' ? ' ▲' : ' ▼') : ''}</button></th>)}</tr></thead>
        <tbody>{data.rows.map((row) => <tr key={row.key} className="cursor-pointer border-b last:border-0 hover:bg-muted/50" onClick={() => navigate(recordUrl(row))}>
          {isAdmin && <td className="p-2" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Select ${row.tag}`}
            disabled={!selectable(row)} checked={!!selected[row.key]} onChange={() => toggle(row)} /></td>}
          {COLUMNS.map(([key]) => <td key={key} className="whitespace-nowrap p-2">{key === 'tag'
            ? <Link to={recordUrl(row)} onClick={(e) => e.stopPropagation()} className="underline">{cell(row, key)}{row.head > 1 ? ` ×${row.head}` : ''}</Link>
            : cell(row, key)}</td>)}
        </tr>)}{!data.rows.length && <tr><td colSpan={COLUMNS.length + (isAdmin ? 1 : 0)} className="p-6 text-center text-muted-foreground">No deaths match these filters.</td></tr>}</tbody>
      </table></div>
      <div className="flex items-center gap-3 text-sm"><Button variant="outline" disabled={page <= 1} onClick={() => go({ ...filters, page: page - 1 })}>Previous</Button>
        <span>Page {page} of {pages}</span>
        <Button variant="outline" disabled={page >= pages} onClick={() => go({ ...filters, page: page + 1 })}>Next</Button></div>
    </>}
  </div>;
}
