import React, { useState } from 'react';
import { toast } from 'sonner';
import { recordAnimalDeath } from '../lib/api';
import DeathFields, { deathError, deathPayload } from './DeathFields';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Textarea } from './ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from './ui/dialog';

export default function AnimalDeathDialog({ animal, onSaved }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ death_date: '', cause_of_death: '', notes: '' });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const patch = (values) => setForm((old) => ({ ...old, ...values }));
  async function save(e) {
    e.preventDefault();
    const message = deathError({ ...form, animal_tags: animal.tag_number });
    if (message) { setError(message); return; }
    setSaving(true); setError('');
    try {
      await recordAnimalDeath(animal.id, { ...form, ...deathPayload(form) });
      toast.success('Death recorded'); setOpen(false); onSaved();
    } catch (err) {
      setError(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not record death. Check the fields.');
    } finally { setSaving(false); }
  }
  return <><Button variant="outline" onClick={() => setOpen(true)}>Record death</Button>
    <Dialog open={open} onOpenChange={setOpen}><DialogContent><DialogHeader><DialogTitle>Record death</DialogTitle>
      <DialogDescription>{animal.tag_number} · {animal.location_name}</DialogDescription></DialogHeader>
      <form onSubmit={save} className="space-y-4">
        <label className="block">Death date<Input type="date" required value={form.death_date} onChange={(e) => patch({ death_date: e.target.value })} /></label>
        <DeathFields value={form} onChange={patch} deathDate={form.death_date} />
        <label className="block">Logged cause<Input value={form.cause_of_death} onChange={(e) => patch({ cause_of_death: e.target.value })} /></label>
        <label className="block">Notes<Textarea value={form.notes} onChange={(e) => patch({ notes: e.target.value })} /></label>
        {error && <p role="alert" className="text-red-700">{error}</p>}
        <Button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save death'}</Button>
      </form>
    </DialogContent></Dialog></>;
}
