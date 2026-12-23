import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { toast } from 'sonner';
import {
  addReviewAction, deleteDeathReview, deleteReviewFile, getDeathReview, getPeople, getTreatmentPrefill,
  listDeathCauses, saveDeathReview, submitDeathReview, updateReviewAction, uploadReviewFile,
} from '../lib/api';
import {
  ACTION_STATUSES, CAUSE_GROUPS, CAUSE_SOURCES, CONFIDENCE, FILE_KINDS, PREVENTABLE, SIGNS, daysBetween,
  deathTags, firstTreatmentDate, missingForSubmit, reviewState, toForm, toPayload, words,
} from '../lib/deathReviews';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card';
import { Input } from '../components/ui/input';
import { Textarea } from '../components/ui/textarea';
import { cn } from '../lib/utils';

const errorText = (err, fallback) => (typeof err.response?.data?.detail === 'string' ? err.response.data.detail : fallback);
const blankTreatment = { drug: '', dose: '', route: '', treatment_date: '', person_id: '', source: 'MANUAL', source_ref: '' };

function Choice({ label, value, options, onChange, disabled, render = words }) {
  return <label className="text-sm">{label}
    <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} className="mt-1 block w-full rounded-md border bg-background p-2">
      <option value="">—</option>{options.map((o) => <option key={o} value={o}>{render(o)}</option>)}
    </select></label>;
}

function YesNo({ label, value, onChange, disabled }) {
  return <Choice label={label} value={value} options={['yes', 'no']} onChange={onChange} disabled={disabled} />;
}

function Section({ title, children, note }) {
  return <Card><CardHeader><CardTitle>{title}</CardTitle>{note && <p className="text-sm text-muted-foreground">{note}</p>}</CardHeader>
    <CardContent className="grid gap-4 md:grid-cols-2">{children}</CardContent></Card>;
}

function deathLink(d) {
  if (d.kind !== 'death') return d.dam_id ? `/animals/${d.dam_id}` : null;
  return d.event_id ? `/deaths/${d.event_id}${d.animal_id ? `?animal_id=${d.animal_id}` : ''}` : null;
}

export default function DeathReview() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [review, setReview] = useState(null);
  const [form, setForm] = useState(null);
  const [treatments, setTreatments] = useState([]);
  const [prefilled, setPrefilled] = useState(null);
  const [people, setPeople] = useState([]);
  const [causes, setCauses] = useState([]);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [newAction, setNewAction] = useState({ action: '', owner_person_id: '', due_date: '' });
  const [upload, setUpload] = useState({ kind: 'PHOTO', caption: '', file: null });

  function load(data) {
    setReview(data);
    setForm(toForm(data));
    setTreatments(data.treatments.map((t) => ({ ...blankTreatment, ...t, person_id: t.person_id ?? '' })));
  }

  useEffect(() => {
    let active = true;
    setError('');
    getDeathReview(id).then(({ data }) => { if (active) load(data); })
      .catch((err) => { if (active) setError(err.response?.status === 404 ? 'Review not found.' : 'Could not load the review.'); });
    getPeople().then(({ data }) => { if (active) setPeople(data); }).catch(() => {});
    Promise.all([listDeathCauses(), listDeathCauses({ is_active: false })])
      .then(([on, off]) => { if (active) setCauses([...on.data, ...off.data]); }).catch(() => {});
    return () => { active = false; };
  }, [id]);

  // Prefill treatments from the farm health log once, for an unlocked review that has none saved.
  useEffect(() => {
    if (!review || !isAdmin || review.locked || review.treatments.length || prefilled) return;
    getTreatmentPrefill(review.id).then(({ data }) => {
      setPrefilled(data);
      if (data.treatments.length) setTreatments(data.treatments.map((t) => ({ ...blankTreatment, ...t, person_id: '' })));
    }).catch(() => setPrefilled({ treatments: [], health_notes: [] }));
  }, [review, isAdmin, prefilled]);

  if (error) return <div role="alert" className="rounded-lg bg-red-50 p-4 text-red-800">{error} <Button variant="outline" onClick={() => navigate('/death-reviews')}>Back</Button></div>;
  if (!review || !form) return <p role="status" className="rounded-lg border p-8">Loading review…</p>;

  const editable = isAdmin;
  const set = (patch) => setForm((old) => ({ ...old, ...patch }));
  const setTreatment = (i, patch) => setTreatments((rows) => rows.map((row, j) => (j === i ? { ...row, ...patch } : row)));
  const state = reviewState(review);
  const firstDeath = review.death_date;
  const daysSick = daysBetween(firstDeath, form.first_sick_date);
  const daysToTreatment = daysBetween(firstTreatmentDate(treatments), form.first_sick_date);
  const missing = missingForSubmit(form);
  const activePeople = people.filter((p) => p.active || [form.treated_by_person_id, ...treatments.map((t) => String(t.person_id))].includes(String(p.id)));

  async function run(label, action, done) {
    setBusy(label);
    try {
      const { data } = await action();
      if (data?.id) load(data);
      if (done) done(data);
    } catch (err) { toast.error(errorText(err, 'Could not save.')); } finally { setBusy(''); }
  }

  const save = () => {
    if (review.locked && !reason.trim()) { toast.error('Give a reason for changing a submitted review.'); return; }
    if (treatments.some((t) => !t.drug.trim())) { toast.error('Each treatment needs a drug, or remove the row.'); return; }
    run('save', () => saveDeathReview(review.id, { ...toPayload(form, treatments), reason: review.locked ? reason : undefined }),
      () => { setReason(''); toast.success(review.locked ? 'Change saved and logged' : 'Draft saved'); });
  };
  const submit = () => {
    if (missing.length) { toast.error(`Fill in before submitting: ${missing.join(', ')}`); return; }
    run('submit', async () => {
      await saveDeathReview(review.id, toPayload(form, treatments));
      return submitDeathReview(review.id);
    }, () => toast.success('Review submitted and locked'));
  };
  const remove = () => {
    const why = review.status === 'PENDING' ? '' : window.prompt('Why delete this review? Its deaths can then be undone.');
    if (why === null || (review.status !== 'PENDING' && !why.trim())) return;
    if (review.status === 'PENDING' && !window.confirm('Delete this pending review?')) return;
    run('delete', () => deleteDeathReview(review.id, why), () => { toast.success('Review deleted'); navigate('/death-reviews'); });
  };
  const addAction = (e) => {
    e.preventDefault();
    if (!newAction.action.trim()) return;
    run('action', () => addReviewAction(review.id, {
      action: newAction.action, due_date: newAction.due_date || null,
      owner_person_id: newAction.owner_person_id ? Number(newAction.owner_person_id) : null,
    }), () => setNewAction({ action: '', owner_person_id: '', due_date: '' }));
  };
  const sendFile = (e) => {
    e.preventDefault();
    if (!upload.file) return;
    const body = new FormData();
    body.append('file', upload.file); body.append('kind', upload.kind);
    if (upload.caption) body.append('caption', upload.caption);
    run('file', () => uploadReviewFile(review.id, body), () => { setUpload({ kind: 'PHOTO', caption: '', file: null }); e.target.reset(); });
  };

  const disabled = !editable || !!busy;
  return <div className="space-y-6">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="font-heading text-3xl font-bold">Death review #{review.id}{review.is_group ? ' · group' : ''}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{deathTags(review)} · due {new Date(review.due_at).toLocaleString()}
          {' '}<span className={cn('rounded px-2 py-0.5 text-xs font-medium', state.tone)}>{state.text}</span>
          {review.locked && ' · locked'}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => navigate('/death-reviews')}>All reviews</Button>
        {editable && <Button variant="outline" disabled={!!busy} onClick={remove}>Delete review</Button>}
      </div>
    </div>
    {!isAdmin && <p className="rounded-lg bg-slate-50 p-3 text-sm">Only an admin can edit reviews.</p>}

    <Card><CardHeader><CardTitle>Covers</CardTitle></CardHeader><CardContent>
      <table className="w-full text-left text-sm"><thead><tr>{['Animal', 'Died', 'Farm', 'How', 'Logged cause', 'Days sick'].map((h) =>
        <th key={h} className="border-b p-1 font-medium">{h}</th>)}</tr></thead>
        <tbody>{review.deaths.map((d, i) => {
          const to = deathLink(d);
          return <tr key={i} className="border-b last:border-0">
            <td className="p-1">{to ? <Link className="underline" to={to}>{d.tag}</Link> : d.tag}{d.removed ? ' (record removed)' : ''}</td>
            <td className="p-1">{d.death_date || '—'}</td><td className="p-1">{d.farm || '—'}</td>
            <td className="p-1">{words(d.kind === 'death' ? d.death_type : d.kind) || '—'}</td>
            <td className="p-1">{d.cause_logged || '—'}</td>
            <td className="p-1">{daysBetween(d.death_date, form.first_sick_date) ?? '—'}</td>
          </tr>;
        })}</tbody></table>
    </CardContent></Card>

    <Section title="Cause">
      <label className="text-sm">Confirmed cause
        <select value={form.confirmed_cause_id} disabled={disabled} onChange={(e) => set({ confirmed_cause_id: e.target.value })}
          className="mt-1 block w-full rounded-md border bg-background p-2">
          <option value="">—</option>{causes.map((c) => <option key={c.id} value={c.id}>{c.name}{c.is_active === false ? ' (inactive)' : ''}</option>)}
        </select></label>
      <label className="text-sm">Cause detail<Input value={form.confirmed_cause} disabled={disabled} onChange={(e) => set({ confirmed_cause: e.target.value })} /></label>
      <Choice label="Cause group" value={form.cause_group} options={CAUSE_GROUPS} disabled={disabled} onChange={(v) => set({ cause_group: v })} />
      <Choice label="How the cause was found" value={form.cause_source} options={CAUSE_SOURCES} disabled={disabled} onChange={(v) => set({ cause_source: v })} />
      <Choice label="Confidence" value={form.confidence} options={CONFIDENCE} disabled={disabled} onChange={(v) => set({ confidence: v })} />
    </Section>

    <Section title="Illness" note={daysSick != null ? `Days sick: ${daysSick}` : 'Set the first sick date to compute days sick.'}>
      <label className="text-sm">First sick date<Input type="date" value={form.first_sick_date} disabled={disabled} max={firstDeath || undefined}
        onChange={(e) => set({ first_sick_date: e.target.value })} /></label>
      <label className="text-sm">BCS before (1–5)<Input type="number" step="0.5" min="1" max="5" value={form.bcs_before} disabled={disabled}
        onChange={(e) => set({ bcs_before: e.target.value })} /></label>
      <label className="text-sm">Weight before (kg)<Input type="number" step="0.1" min="0" value={form.weight_before} disabled={disabled}
        onChange={(e) => set({ weight_before: e.target.value })} /></label>
      <fieldset className="text-sm md:col-span-2"><legend className="font-medium">Signs</legend>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">{SIGNS.map((s) => <label key={s} className="flex items-center gap-1">
          <input type="checkbox" disabled={disabled} checked={form.signs.includes(s)}
            onChange={(e) => set({ signs: e.target.checked ? [...form.signs, s] : form.signs.filter((x) => x !== s) })} />{words(s)}
        </label>)}</div></fieldset>
      <label className="text-sm md:col-span-2">Notes on signs<Textarea value={form.signs_notes} disabled={disabled} onChange={(e) => set({ signs_notes: e.target.value })} /></label>
    </Section>

    <Card><CardHeader><CardTitle>Treatment</CardTitle>
      <p className="text-sm text-muted-foreground">{daysToTreatment != null ? `Days from first sick to first treatment: ${daysToTreatment}. ` : ''}
        {prefilled?.treatments.length && !review.treatments.length ? 'Prefilled from the farm health log; edit before saving.' : ''}</p></CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 md:grid-cols-3">
          <YesNo label="Vet called" value={form.vet_called} disabled={disabled} onChange={(v) => set({ vet_called: v })} />
          <label className="text-sm">Treated by<select value={form.treated_by_person_id} disabled={disabled}
            onChange={(e) => set({ treated_by_person_id: e.target.value })} className="mt-1 block w-full rounded-md border bg-background p-2">
            <option value="">—</option>{activePeople.map((p) => <option key={p.id} value={p.id}>{p.name} ({words(p.role)})</option>)}</select></label>
        </div>
        <div className="overflow-x-auto"><table className="w-full text-left text-sm">
          <thead><tr>{['Drug', 'Dose', 'Route', 'Date', 'Given by', 'Source', ''].map((h) => <th key={h} className="border-b p-1 font-medium">{h}</th>)}</tr></thead>
          <tbody>{treatments.map((t, i) => <tr key={i} className="border-b last:border-0">
            <td className="p-1"><Input aria-label="Drug" value={t.drug} disabled={disabled} onChange={(e) => setTreatment(i, { drug: e.target.value })} /></td>
            <td className="p-1"><Input aria-label="Dose" value={t.dose || ''} disabled={disabled} onChange={(e) => setTreatment(i, { dose: e.target.value })} /></td>
            <td className="p-1"><Input aria-label="Route" value={t.route || ''} placeholder="IM, oral…" disabled={disabled} onChange={(e) => setTreatment(i, { route: e.target.value })} /></td>
            <td className="p-1"><Input aria-label="Date" type="date" value={t.treatment_date || ''} disabled={disabled} onChange={(e) => setTreatment(i, { treatment_date: e.target.value })} /></td>
            <td className="p-1"><select aria-label="Given by" value={t.person_id} disabled={disabled} onChange={(e) => setTreatment(i, { person_id: e.target.value })}
              className="block w-full rounded-md border bg-background p-2"><option value="">—</option>
              {activePeople.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></td>
            <td className="p-1 text-xs">{t.source === 'HEALTH_LOG' ? 'health log' : 'manual'}</td>
            <td className="p-1">{editable && <Button type="button" variant="outline" size="sm" disabled={!!busy}
              onClick={() => setTreatments((rows) => rows.filter((_, j) => j !== i))}>Remove</Button>}</td>
          </tr>)}{!treatments.length && <tr><td colSpan={7} className="p-3 text-muted-foreground">No treatments recorded.</td></tr>}</tbody>
        </table></div>
        {editable && <Button type="button" variant="outline" disabled={!!busy} onClick={() => setTreatments((rows) => [...rows, { ...blankTreatment }])}>Add treatment</Button>}
        {prefilled?.health_notes.length > 0 && <div><h3 className="text-sm font-medium">Health notes for reference</h3>
          <ul className="text-sm">{prefilled.health_notes.map((n, i) => <li key={i}><span className="text-muted-foreground">{n.date} · {n.tag}</span> {n.text}</li>)}</ul></div>}
      </CardContent></Card>

    <Section title="Circumstances">
      <label className="text-sm md:col-span-2">What happened<Textarea value={form.circumstances} disabled={disabled} onChange={(e) => set({ circumstances: e.target.value })} /></label>
      <YesNo label="Others sick in the group" value={form.others_sick} disabled={disabled} onChange={(v) => set({ others_sick: v })} />
    </Section>

    <Card><CardHeader><CardTitle>Prevention</CardTitle></CardHeader><CardContent className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Choice label="Preventable" value={form.preventable} options={PREVENTABLE} disabled={disabled} onChange={(v) => set({ preventable: v })} />
        <label className="text-sm md:col-span-2">Prevention notes<Textarea value={form.prevention_notes} disabled={disabled} onChange={(e) => set({ prevention_notes: e.target.value })} /></label>
      </div>
      <h3 className="font-medium">Actions</h3>
      <table className="w-full text-left text-sm"><thead><tr>{['Action', 'Owner', 'Due', 'Status', 'Closed'].map((h) => <th key={h} className="border-b p-1 font-medium">{h}</th>)}</tr></thead>
        <tbody>{review.actions.map((a) => <tr key={a.id} className="border-b last:border-0">
          <td className="p-1">{a.action}</td><td className="p-1">{a.owner_name || '—'}</td><td className="p-1">{a.due_date || '—'}</td>
          <td className="p-1">{editable ? <select aria-label="Action status" value={a.status} disabled={!!busy}
            onChange={(e) => run('action', () => updateReviewAction(review.id, a.id, { status: e.target.value }))}
            className="rounded-md border bg-background p-1">{ACTION_STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}</select> : words(a.status)}</td>
          <td className="p-1">{a.closed_at ? new Date(a.closed_at).toLocaleDateString() : '—'}</td>
        </tr>)}{!review.actions.length && <tr><td colSpan={5} className="p-3 text-muted-foreground">No actions yet.</td></tr>}</tbody></table>
      {editable && <form onSubmit={addAction} className="grid gap-2 md:grid-cols-4">
        <Input aria-label="New action" placeholder="Action, e.g. re-dip paddock 3" value={newAction.action} onChange={(e) => setNewAction({ ...newAction, action: e.target.value })} className="md:col-span-2" />
        <select aria-label="Owner" value={newAction.owner_person_id} onChange={(e) => setNewAction({ ...newAction, owner_person_id: e.target.value })}
          className="rounded-md border bg-background p-2"><option value="">Owner…</option>
          {people.filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <div className="flex gap-2"><Input aria-label="Action due date" type="date" value={newAction.due_date} onChange={(e) => setNewAction({ ...newAction, due_date: e.target.value })} />
          <Button type="submit" disabled={!!busy || !newAction.action.trim()}>Add</Button></div>
      </form>}
      <p className="text-xs text-muted-foreground">Actions can be added and closed after the review is submitted.</p>
    </CardContent></Card>

    <Card><CardHeader><CardTitle>Evidence</CardTitle></CardHeader><CardContent className="space-y-3">
      <ul className="space-y-1 text-sm">{review.files.map((f) => <li key={f.id} className="flex items-center gap-3">
        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs">{FILE_KINDS.find(([k]) => k === f.kind)?.[1] || f.kind}</span>
        {f.url ? <a className="underline" href={f.url} target="_blank" rel="noreferrer">{f.caption || 'Open file'}</a> : <span>{f.caption || 'File'} (link unavailable)</span>}
        {editable && <Button variant="outline" size="sm" disabled={!!busy} onClick={() => window.confirm('Delete this file?')
          && run('file', () => deleteReviewFile(review.id, f.id))}>Delete</Button>}
      </li>)}{!review.files.length && <li className="text-muted-foreground">No photos or reports yet.</li>}</ul>
      {editable && <form onSubmit={sendFile} className="grid gap-2 md:grid-cols-4">
        <select aria-label="File kind" value={upload.kind} onChange={(e) => setUpload({ ...upload, kind: e.target.value })} className="rounded-md border bg-background p-2">
          {FILE_KINDS.map(([k, text]) => <option key={k} value={k}>{text}</option>)}</select>
        <Input aria-label="Caption" placeholder="Caption" value={upload.caption} onChange={(e) => setUpload({ ...upload, caption: e.target.value })} />
        <Input aria-label="File" type="file" accept="image/jpeg,image/png,image/webp,application/pdf" onChange={(e) => setUpload({ ...upload, file: e.target.files[0] || null })} />
        <Button type="submit" disabled={!!busy || !upload.file}>{busy === 'file' ? 'Uploading…' : 'Upload'}</Button>
      </form>}
    </CardContent></Card>

    {editable && <Card><CardContent className="flex flex-wrap items-end gap-3 pt-6">
      {review.locked && <label className="min-w-[18rem] flex-1 text-sm">Reason for change (required, logged)
        <Input value={reason} onChange={(e) => setReason(e.target.value)} /></label>}
      <Button variant="outline" disabled={!!busy} onClick={save}>{busy === 'save' ? 'Saving…' : review.locked ? 'Save change' : 'Save draft'}</Button>
      {!review.locked && <Button disabled={!!busy} onClick={submit}>{busy === 'submit' ? 'Submitting…' : 'Submit and lock'}</Button>}
      {!review.locked && missing.length > 0 && <span className="text-xs text-muted-foreground">Submit needs: {missing.join(', ')}</span>}
      {review.locked && <span className="text-xs text-muted-foreground">Submitted {new Date(review.submitted_at).toLocaleString()}{review.submitted_by_name ? ` by ${review.submitted_by_name}` : ''}</span>}
    </CardContent></Card>}

    <Card><CardHeader><CardTitle>Change history</CardTitle></CardHeader><CardContent>
      <ul className="space-y-1 text-sm">{review.changes.map((c) => <li key={c.id}>
        <span className="text-muted-foreground">{new Date(c.changed_at).toLocaleString()}{c.changed_by ? ` · ${c.changed_by}` : ''}</span>
        {' '}{words(c.action)}{c.reason ? `: ${c.reason}` : ''}
        {c.action === 'EDITED' && c.after && <span className="text-muted-foreground"> ({Object.keys(c.after).map(words).join(', ')})</span>}
      </li>)}</ul>
    </CardContent></Card>
  </div>;
}
