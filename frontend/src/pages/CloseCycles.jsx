import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { format } from 'date-fns';
import { toast } from 'sonner';
import { Button } from '../components/ui/button';
import { Card, CardContent } from '../components/ui/card';
import { Input } from '../components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../components/ui/table';
import { Skeleton } from '../components/ui/skeleton';
import { applyCycleOutcomes, getCycleCloseCandidates, getLocations, previewCycleOutcomesCsv } from '../lib/api';

// Admin: in-progress cycles past their expected date (or PD pregnant > 10 months ago) get a result.
// Backend: routers/cycle_outcomes.py, services/cycle_outcome.py. Every save is logged server-side.
const RESULTS = [['CALVED', 'Calved'], ['ABORTED', 'Aborted'], ['OPEN', 'Open (not pregnant / PD error)'], ['UNKNOWN', 'Unknown (lost track)']];
const OUTCOMES = [['LIVE_CALF', 'Live'], ['STILLBIRTH', 'Stillbirth'], ['ASSISTED_LIVE', 'Assisted — live'], ['ASSISTED_DEAD', 'Assisted — dead']];
const STAGES = [['early', 'Early'], ['mid', 'Mid'], ['late', 'Late']];
const fmt = (s) => (s ? format(new Date(`${s}T00:00:00`), 'dd MMM yyyy') : '—');
const todayIso = () => format(new Date(), 'yyyy-MM-dd');
const errorText = (err, fallback) => {
  const d = err?.response?.data?.detail;
  return typeof d === 'string' ? d : fallback;
};

function Field({ label, children }) {
  return <label className="flex flex-col gap-1 text-sm"><span className="text-muted-foreground">{label}</span>{children}</label>;
}

function Choice({ value, onChange, options, testId, width = 'w-48' }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className={width} data-testid={testId}><SelectValue /></SelectTrigger>
      <SelectContent>{options.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
    </Select>
  );
}

const emptyForm = { result: 'CALVED', date: '', outcome: 'LIVE_CALF', stage: 'none', calfTag: '', calfTemp: false, calfSex: 'female', note: '' };

export default function CloseCycles() {
  const [locations, setLocations] = useState([]);
  const [farm, setFarm] = useState('all');
  const [species, setSpecies] = useState('all');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState(new Set());
  const [form, setForm] = useState(emptyForm);
  const [saving, setSaving] = useState(false);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);

  const params = useMemo(() => ({
    farm: farm === 'all' ? undefined : Number(farm),
    species: species === 'all' ? undefined : species,
  }), [farm, species]);

  useEffect(() => {
    getLocations().then((res) => setLocations(res.data.filter((l) => l.is_active)))
      .catch(() => toast.error('Failed to load farms'));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getCycleCloseCandidates(params);
      setRows(res.data.rows);
      setSelected(new Set());
    } catch (err) {
      toast.error(errorText(err, 'Failed to load cycles'));
    } finally {
      setLoading(false);
    }
  }, [params]);

  useEffect(() => { load(); }, [load]);

  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const toggle = (id) => setSelected((s) => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const allChecked = rows.length > 0 && selected.size === rows.length;
  const single = selected.size === 1;
  const needsDate = form.result === 'CALVED' || form.result === 'ABORTED';

  const report = (data, label) => {
    if (data.saved.length) toast.success(`${data.saved.length} ${label} saved`);
    if (data.failed.length) {
      toast.error(`${data.failed.length} not saved: ${data.failed.slice(0, 3).map((f) => `#${f.cycle_id} ${f.error}`).join('; ')}`);
    }
  };

  const applySelected = async () => {
    if (needsDate && !form.date) { toast.error('Enter the date'); return; }
    const items = [...selected].map((cycleId) => ({
      cycle_id: cycleId,
      result: form.result,
      event_date: needsDate ? form.date : null,
      outcome: form.result === 'CALVED' ? form.outcome : null,
      abortion_stage: form.result === 'ABORTED' && form.stage !== 'none' ? form.stage : null,
      calf_tag: single && form.result === 'CALVED' && !form.calfTemp && form.calfTag.trim() ? form.calfTag.trim() : null,
      calf_temp: single && form.result === 'CALVED' && form.calfTemp,
      calf_sex: single && form.result === 'CALVED' && (form.calfTemp || form.calfTag.trim()) ? form.calfSex : null,
      note: form.note.trim() || null,
    }));
    setSaving(true);
    try {
      const res = await applyCycleOutcomes({ source: 'bulk', items });
      report(res.data, 'cycle(s)');
      setForm(emptyForm);
      await load();
    } catch (err) {
      toast.error(errorText(err, 'Failed to save'));
    } finally {
      setSaving(false);
    }
  };

  const runPreview = async () => {
    if (!file) { toast.error('Choose a CSV file'); return; }
    const data = new FormData();
    data.append('file', file);
    try {
      const res = await previewCycleOutcomesCsv(data, params);
      setPreview(res.data);
    } catch (err) {
      toast.error(errorText(err, 'Could not read the CSV'));
    }
  };

  const saveCsv = async () => {
    const items = preview.rows.filter((r) => r.status === 'matched').map((r) => ({
      cycle_id: r.cycle_id, result: r.result, event_date: r.date || null,
      outcome: r.result === 'CALVED' ? r.outcome : null, abortion_stage: r.abortion_stage || null,
      calf_tag: r.calf_tag || null, calf_temp: !!r.calf_temp, calf_sex: r.calf_sex || null, note: r.note || null,
    }));
    if (!items.length) return;
    setSaving(true);
    try {
      const res = await applyCycleOutcomes({ source: 'csv', items });
      report(res.data, 'row(s)');
      setPreview(null);
      setFile(null);
      await load();
    } catch (err) {
      toast.error(errorText(err, 'Failed to save'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6" data-testid="close-cycles-page">
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-heading text-3xl font-bold text-primary">Close old cycles</h1>
          <p className="text-sm text-muted-foreground">
            Cycles still in progress whose expected date has passed, or confirmed pregnant more than 10 months ago.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Choice value={farm} onChange={setFarm} testId="close-farm" width="w-40"
            options={[['all', 'All farms'], ...locations.map((l) => [String(l.id), l.name])]} />
          <Choice value={species} onChange={setSpecies} testId="close-species" width="w-36"
            options={[['all', 'All species'], ['cattle', 'Cattle'], ['sheep', 'Sheep'], ['goat', 'Goats']]} />
        </div>
      </div>

      <Card>
        <CardContent className="p-4 space-y-3">
          <h2 className="font-heading text-xl font-semibold">Cycles to close ({rows.length})</h2>
          {loading ? <Skeleton className="h-32" /> : rows.length === 0 ? (
            <p className="text-sm text-muted-foreground">Nothing to close for these filters.</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>
                      <input type="checkbox" aria-label="Select all" checked={allChecked}
                        onChange={() => setSelected(allChecked ? new Set() : new Set(rows.map((r) => r.cycle_id)))} />
                    </TableHead>
                    <TableHead>Dam tag</TableHead><TableHead>Farm</TableHead><TableHead>Species</TableHead>
                    <TableHead>PD date</TableHead><TableHead className="text-right">Months pregnant</TableHead>
                    <TableHead>Expected</TableHead><TableHead className="text-right">Days overdue</TableHead>
                    <TableHead>Calf linked</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r) => (
                    <TableRow key={r.cycle_id} data-testid={`close-row-${r.cycle_id}`}>
                      <TableCell>
                        <input type="checkbox" aria-label={`Select ${r.dam_tag}`} checked={selected.has(r.cycle_id)}
                          onChange={() => toggle(r.cycle_id)} />
                      </TableCell>
                      <TableCell className="font-medium">
                        <Link to={`/animals/${r.dam_id}`} className="text-primary underline underline-offset-2">{r.dam_tag}</Link>
                        {r.dam_status && r.dam_status !== 'active' && (
                          <span className="ml-2 text-xs text-muted-foreground">({r.dam_status})</span>
                        )}
                      </TableCell>
                      <TableCell>{r.farm_name || '—'}</TableCell>
                      <TableCell className="capitalize">{r.species}</TableCell>
                      <TableCell>{fmt(r.pd_check_date)}</TableCell>
                      <TableCell className="text-right">{r.months_pregnant ?? '—'}</TableCell>
                      <TableCell>{fmt(r.expected_date)}</TableCell>
                      <TableCell className="text-right">{r.days_overdue ?? '—'}</TableCell>
                      <TableCell>
                        {r.calf_linked ? 'Yes' : r.possible_calves.length
                          ? <span title="Registered with this dam, born after conception">Possible: {r.possible_calves.map((k) => k.tag).join(', ')}</span>
                          : 'No'}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      {selected.size > 0 && (
        <Card data-testid="close-form">
          <CardContent className="p-4 space-y-4">
            <h2 className="font-heading text-xl font-semibold">Set result for {selected.size} cycle(s)</h2>
            <div className="flex flex-wrap items-end gap-4">
              <Field label="Result"><Choice value={form.result} onChange={set('result')} options={RESULTS} testId="close-result" width="w-64" /></Field>
              {needsDate && (
                <Field label="Date">
                  <Input type="date" max={todayIso()} value={form.date} onChange={(e) => set('date')(e.target.value)} className="w-44" />
                </Field>
              )}
              {form.result === 'CALVED' && (
                <Field label="Outcome"><Choice value={form.outcome} onChange={set('outcome')} options={OUTCOMES} width="w-44" /></Field>
              )}
              {form.result === 'ABORTED' && (
                <Field label="Stage"><Choice value={form.stage} onChange={set('stage')} options={[['none', 'Not known'], ...STAGES]} width="w-36" /></Field>
              )}
            </div>
            {form.result === 'CALVED' && (single ? (
              <div className="flex flex-wrap items-end gap-4">
                <Field label="Calf tag (optional)">
                  <Input value={form.calfTag} disabled={form.calfTemp} onChange={(e) => set('calfTag')(e.target.value)}
                    placeholder="Existing or new tag" className="w-48" />
                </Field>
                <label className="flex items-center gap-2 text-sm pb-2">
                  <input type="checkbox" checked={form.calfTemp} onChange={(e) => set('calfTemp')(e.target.checked)} />
                  Not tagged yet (temp tag)
                </label>
                {(form.calfTemp || form.calfTag.trim()) && (
                  <Field label="Calf sex (for a new calf)">
                    <Choice value={form.calfSex} onChange={set('calfSex')} options={[['female', 'Female'], ['male', 'Male']]} width="w-32" />
                  </Field>
                )}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">Select one cycle to link or register a calf.</p>
            ))}
            <Field label="Note">
              <Input value={form.note} onChange={(e) => set('note')(e.target.value)} placeholder="Why this result" />
            </Field>
            <div className="flex gap-2">
              <Button onClick={applySelected} disabled={saving} data-testid="close-apply">Save result</Button>
              <Button variant="outline" onClick={() => setSelected(new Set())} disabled={saving}>Clear selection</Button>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="p-4 space-y-3">
          <h2 className="font-heading text-xl font-semibold">Upload CSV</h2>
          <p className="text-sm text-muted-foreground">
            Columns: <code>dam_tag, result, date, calf_tag, note</code>, optional <code>outcome, abortion_stage, calf_sex, calf_temp</code>.
            Result is CALVED, ABORTED, OPEN or UNKNOWN; date (YYYY-MM-DD) is needed for CALVED and ABORTED.
            Outcome LIVE_CALF (default), STILLBIRTH, ASSISTED_LIVE or ASSISTED_DEAD; abortion_stage early, mid or late.
            A calf_tag not yet registered needs calf_sex; calf_temp = yes registers a temp-tag calf (calf_tag blank, calf_sex needed).
            The farm and species filters above also apply to the file.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Input type="file" accept=".csv,text/csv" className="w-72"
              onChange={(e) => { setFile(e.target.files?.[0] || null); setPreview(null); }} />
            <Button variant="outline" onClick={runPreview} disabled={!file}>Preview</Button>
          </div>
          {preview && (
            <div className="space-y-3" data-testid="csv-preview">
              <p className="text-sm">
                <span className="font-medium text-green-700">{preview.matched} matched</span>
                {' · '}
                <span className="font-medium text-red-700">{preview.unmatched} unmatched</span> (unmatched rows are not saved)
              </p>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Row</TableHead><TableHead>Dam tag</TableHead><TableHead>Result</TableHead>
                      <TableHead>Date</TableHead><TableHead>Outcome / stage</TableHead><TableHead>Calf</TableHead>
                      <TableHead>Note</TableHead><TableHead>Status</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {preview.rows.map((r) => (
                      <TableRow key={r.row} className={r.status === 'matched' ? '' : 'bg-red-50'}>
                        <TableCell>{r.row}</TableCell>
                        <TableCell>{r.dam_id ? <Link to={`/animals/${r.dam_id}`} className="text-primary underline underline-offset-2">{r.dam_tag}</Link> : r.dam_tag || '—'}</TableCell>
                        <TableCell>{r.result || '—'}</TableCell>
                        <TableCell>{r.date || '—'}</TableCell>
                        <TableCell>{r.result === 'CALVED' ? r.outcome : r.abortion_stage || '—'}</TableCell>
                        <TableCell>
                          {r.calf_temp ? `temp tag${r.calf_sex ? `, ${r.calf_sex}` : ''}`
                            : r.calf_tag ? `${r.calf_tag}${r.new_calf ? ` (new${r.calf_sex ? `, ${r.calf_sex}` : ''})` : ''}` : '—'}
                        </TableCell>
                        <TableCell className="max-w-xs truncate">{r.note || '—'}</TableCell>
                        <TableCell>{r.status === 'matched' ? 'Matched' : r.problems.join(' ')}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Button onClick={saveCsv} disabled={saving || !preview.matched} data-testid="csv-save">
                Save {preview.matched} matched row(s)
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
