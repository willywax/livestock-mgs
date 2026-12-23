import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { createPerson, getLocations, getPeople, updatePerson } from '../lib/api';
import { PERSON_ROLES, words } from '../lib/deathReviews';
import { Button } from './ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card';
import { Input } from './ui/input';

const blank = { id: null, name: '', role: 'STAFF', farm_id: '', phone: '' };
const errorText = (err) => (typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not save.');

// Settings → People (admin). People are deactivated, never deleted, so old reviews keep their names.
export default function PeopleSettings() {
  const [people, setPeople] = useState(null);
  const [farms, setFarms] = useState([]);
  const [editor, setEditor] = useState(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => { getLocations().then(({ data }) => setFarms(data)).catch(() => {}); }, []);
  useEffect(() => {
    let active = true;
    getPeople().then(({ data }) => { if (active) setPeople(data); }).catch(() => { if (active) setPeople([]); });
    return () => { active = false; };
  }, [refresh]);

  async function mutate(action, message) {
    setBusy(true);
    try { await action(); setEditor(null); setRefresh((v) => v + 1); toast.success(message); }
    catch (err) { toast.error(errorText(err)); } finally { setBusy(false); }
  }
  function save(e) {
    e.preventDefault();
    const data = { name: editor.name.trim(), role: editor.role, phone: editor.phone.trim() || null,
      farm_id: editor.farm_id ? Number(editor.farm_id) : null };
    if (!data.name) { toast.error('Enter a name.'); return; }
    mutate(() => (editor.id == null ? createPerson(data) : updatePerson(editor.id, data)), 'People updated');
  }
  const farmName = (id) => farms.find((f) => f.id === id)?.name;

  return <Card><CardHeader><CardTitle>People</CardTitle>
    <CardDescription>Staff, vets and others named on death reviews (who treated, who owns an action).</CardDescription></CardHeader>
    <CardContent className="space-y-4">
      {!people ? <p role="status">Loading people…</p> : <ul>{people.map((p) => <li key={p.id}
        className="flex flex-wrap items-center justify-between gap-3 border-b py-2 last:border-0">
        <div><p className={p.active ? 'font-medium' : 'font-medium text-muted-foreground line-through'}>{p.name}</p>
          <p className="text-sm text-muted-foreground">{words(p.role)}{p.farm_id ? ` · ${farmName(p.farm_id) || 'farm'}` : ''}{p.phone ? ` · ${p.phone}` : ''}</p></div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" disabled={busy || !!editor}
            onClick={() => setEditor({ id: p.id, name: p.name, role: p.role, farm_id: p.farm_id ?? '', phone: p.phone || '' })}>Edit</Button>
          <Button variant="outline" size="sm" disabled={busy || !!editor}
            onClick={() => mutate(() => updatePerson(p.id, { active: !p.active }), p.active ? 'Deactivated' : 'Reactivated')}>
            {p.active ? 'Deactivate' : 'Reactivate'}</Button>
        </div>
      </li>)}{!people.length && <li className="text-sm text-muted-foreground">No people yet.</li>}</ul>}
      {!editor && <Button variant="outline" disabled={busy} onClick={() => setEditor({ ...blank })}>+ Add person</Button>}
      {editor && <form onSubmit={save} className="grid gap-3 rounded-lg border p-4 md:grid-cols-2">
        <label className="text-sm">Name<Input required maxLength={255} value={editor.name} onChange={(e) => setEditor({ ...editor, name: e.target.value })} /></label>
        <label className="text-sm">Role<select value={editor.role} onChange={(e) => setEditor({ ...editor, role: e.target.value })}
          className="mt-1 block w-full rounded-md border bg-background p-2">{PERSON_ROLES.map((r) => <option key={r} value={r}>{words(r)}</option>)}</select></label>
        <label className="text-sm">Farm (optional)<select value={editor.farm_id} onChange={(e) => setEditor({ ...editor, farm_id: e.target.value })}
          className="mt-1 block w-full rounded-md border bg-background p-2"><option value="">Any farm</option>
          {farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
        <label className="text-sm">Phone (optional)<Input maxLength={50} value={editor.phone} onChange={(e) => setEditor({ ...editor, phone: e.target.value })} /></label>
        <div className="flex gap-2 md:col-span-2"><Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save person'}</Button>
          <Button type="button" variant="ghost" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button></div>
      </form>}
    </CardContent></Card>;
}
