// Animal page Family tab: Parents / Productivity / Offspring / Siblings (backend: decision 0015).
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { getAnimalFamily, setAnimalDam } from '../lib/api';
import { Button } from './ui/button';
import { Card, CardContent } from './ui/card';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { Skeleton } from './ui/skeleton';
import { Textarea } from './ui/textarea';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './ui/table';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';

const fmtDate = (s) => {
  if (!s) return '—';
  const [y, m, d] = s.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
};
const tzs = (n) => `TZS ${Math.round(n).toLocaleString('en-US')}`;

export function formatAgeDays(days) {
  if (days === null || days === undefined) return '—';
  if (days < 60) return `${days} d`;
  const months = Math.floor(days / 30.44);
  if (months < 24) return `${months} mo`;
  const rest = months % 12;
  return `${Math.floor(months / 12)} yrs${rest ? ` ${rest} mo` : ''}`;
}

function TagLink({ id, tag }) {
  if (!id) return <span>{tag || '—'}</span>;
  return <Link to={`/animals/${id}`} className="font-mono text-primary underline underline-offset-2">{tag}</Link>;
}

function Section({ title, children, action }) {
  return (
    <Card>
      <CardContent className="p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-heading text-lg font-semibold">{title}</h3>
          {action}
        </div>
        {children}
      </CardContent>
    </Card>
  );
}

function SetDamDialog({ open, onClose, animalId, onSaved }) {
  const [tag, setTag] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (open) { setTag(''); setNote(''); } }, [open]);
  const save = async () => {
    setSaving(true);
    try {
      const { data } = await setAnimalDam(animalId, { dam_tag: tag.trim(), note: note.trim() || null });
      if (data.age_checked) toast.success(data.message); else toast.warning(data.message);
      onSaved(data.family);
      onClose();
    } catch (err) {
      const d = err?.response?.data?.detail;
      toast.error(typeof d === 'string' ? d : 'Failed to set dam');
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Set dam</DialogTitle>
          <DialogDescription>
            Enter the dam's tag. She must be a female of the same species and at least one gestation older.
            The change is logged.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="set-dam-tag">Dam tag</Label>
            <Input id="set-dam-tag" value={tag} onChange={(e) => setTag(e.target.value)} autoFocus />
          </div>
          <div className="space-y-1">
            <Label htmlFor="set-dam-note">Reason (optional)</Label>
            <Textarea id="set-dam-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button onClick={save} disabled={saving || !tag.trim()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Parents({ family, isAdmin, onSetDam }) {
  const dam = family.dam;
  return (
    <Section
      title="Parents"
      action={isAdmin && <Button size="sm" variant="outline" onClick={onSetDam}>Set dam</Button>}
    >
      <dl className="grid grid-cols-[5rem_1fr] gap-y-2 text-sm">
        <dt className="text-muted-foreground">Dam</dt>
        <dd data-testid="family-dam">
          {dam ? (
            <span className="flex flex-wrap gap-x-3 gap-y-1">
              <TagLink id={dam.animal_id} tag={dam.tag_number} />
              <span>{dam.category || '—'}</span>
              <span>{dam.farm || '—'}</span>
              <span className="capitalize">{dam.status}</span>
            </span>
          ) : family.dam_tag_unresolved ? (
            <span>{family.dam_tag_unresolved} <span className="text-muted-foreground">(not matched to one registered female)</span></span>
          ) : <span className="text-muted-foreground">Not recorded</span>}
        </dd>
        <dt className="text-muted-foreground">Sire</dt>
        <dd className="text-muted-foreground">{family.sire}</dd>
      </dl>
    </Section>
  );
}

function Productivity({ p, thisYear, asOf, year }) {
  const rows = [
    ['Calvings', (v) => v.calvings],
    ['Live calves', (v) => v.live_calves],
    ['Stillbirths', (v) => v.stillbirths ?? 0],
    ['Abortions', (v) => v.abortions ?? 0],
    ['Weaned', (v) => v.live_calves ? `${v.weaned} / ${v.live_calves} (${v.weaned_pct}%)` : '—'],
    ['Died before weaning', (v) => v.offspring_died_before_weaning ?? 0],
    ['Avg interval', (v) => v.avg_interval_days != null ? `${Math.round(v.avg_interval_days)} d` : '—'],
    ['Last calving', (v) => fmtDate(v.last_calving_date)],
    ['Offspring sold', (v) => `${v.offspring_sold} · ${tzs(v.offspring_sales_tzs)}`],
  ];
  return (
    <Section title="Productivity">
      <Table data-testid="family-productivity">
        <TableHeader><TableRow>
          <TableHead>Measure</TableHead>
          <TableHead>This year{year ? ` (${year})` : ''}</TableHead>
          <TableHead>Lifetime</TableHead>
        </TableRow></TableHeader>
        <TableBody>{rows.map(([label, value]) => (
          <TableRow key={label}>
            <TableCell>{label}</TableCell>
            <TableCell>{thisYear ? value(thisYear) : '—'}</TableCell>
            <TableCell>{value(p)}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table>
      <p className="mt-2 text-xs text-muted-foreground">
        This year: 1 Jan{asOf ? `–${fmtDate(asOf)}` : '–today'}. Live calves are births in the period;
        weaned means alive at 7 months or sold after reaching 7 months, as a percentage of all live calves.
        Sales and deaths use the date they happened. Intervals can start in a previous year.
      </p>
      {(p.offspring_sold_unpriced > 0 || thisYear?.offspring_sold_unpriced > 0) && (
        <p className="mt-1 text-xs text-muted-foreground">
          Sold without a recorded price: this year {thisYear?.offspring_sold_unpriced ?? 0}; lifetime {p.offspring_sold_unpriced}.
        </p>
      )}
    </Section>
  );
}

const RESULT_LABEL = { ABORTED: 'Aborted', NO_RECORD: 'No calving record' };

function Offspring({ groups, tempMaxDays }) {
  if (!groups.length) return <Section title="Offspring"><p className="text-sm text-muted-foreground">No calvings recorded</p></Section>;
  return (
    <Section title="Offspring">
      <Table data-testid="family-offspring">
        <TableHeader>
          <TableRow>
            <TableHead>Date</TableHead><TableHead>Tag</TableHead><TableHead>Sex</TableHead><TableHead>Status</TableHead>
            <TableHead>Farm</TableHead><TableHead>Age</TableHead><TableHead>Note</TableHead><TableHead>Own offspring</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {groups.map((g, gi) => {
            const key = g.cycle_id || `x${gi}`;
            const twins = g.calves.length > 1;
            if (!g.calves.length) {
              return (
                <TableRow key={key} className="bg-amber-50/50">
                  <TableCell className="whitespace-nowrap">{fmtDate(g.calving_date)}</TableCell>
                  <TableCell colSpan={7} className="text-amber-800">
                    {RESULT_LABEL[g.result] || g.result}{g.abortion_stage ? ` (${g.abortion_stage})` : ''}
                  </TableCell>
                </TableRow>
              );
            }
            return g.calves.map((c, ci) => (
              <TableRow key={`${key}-${ci}`} className={twins && ci > 0 ? 'border-t-0' : ''}>
                <TableCell className="whitespace-nowrap">
                  {ci === 0 ? fmtDate(g.calving_date) : ''}
                  {ci === 0 && twins && <span className="ml-2 rounded bg-purple-100 px-1.5 text-xs text-purple-700">{g.calves.length === 2 ? 'twins' : `×${g.calves.length}`}</span>}
                  {ci === 0 && g.result === 'NO_RECORD' && <span className="ml-2 text-xs text-muted-foreground" title="Dam is linked but no calving cycle exists">no calving record</span>}
                </TableCell>
                <TableCell>
                  {c.outcome === 'STILLBIRTH' ? <span className="text-red-700">Stillbirth</span> : <TagLink id={c.animal_id} tag={c.tag_number} />}
                  {c.temp_tag_overdue && (
                    <span className="ml-2 rounded bg-red-100 px-1.5 text-xs text-red-700" title={`Temporary tag older than ${tempMaxDays} days`}>temp &gt; {tempMaxDays}d</span>
                  )}
                </TableCell>
                <TableCell className="capitalize">{c.sex || '—'}</TableCell>
                <TableCell className="capitalize">{c.outcome === 'STILLBIRTH' ? '—' : c.status || '—'}</TableCell>
                <TableCell>{c.farm || '—'}</TableCell>
                <TableCell className="whitespace-nowrap">{formatAgeDays(c.age_days)}</TableCell>
                <TableCell className="text-sm">{c.note || ''}</TableCell>
                <TableCell>{c.offspring_count ?? ''}</TableCell>
              </TableRow>
            ));
          })}
        </TableBody>
      </Table>
    </Section>
  );
}

function Siblings({ siblings }) {
  return (
    <Section title="Siblings">
      {siblings.length === 0 ? <p className="text-sm text-muted-foreground">No siblings recorded</p> : (
        <Table data-testid="family-siblings">
          <TableHeader><TableRow><TableHead>Tag</TableHead><TableHead>Sex</TableHead><TableHead>Born</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
          <TableBody>
            {siblings.map((s) => (
              <TableRow key={s.animal_id}>
                <TableCell><TagLink id={s.animal_id} tag={s.tag_number} /></TableCell>
                <TableCell className="capitalize">{s.sex || '—'}</TableCell>
                <TableCell>{fmtDate(s.birth_date)}</TableCell>
                <TableCell className="capitalize">{s.status || '—'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Section>
  );
}

export default function FamilyTab({ animalId, isAdmin, onDamChanged }) {
  const [family, setFamily] = useState(null);
  const [loading, setLoading] = useState(true);
  const [dialog, setDialog] = useState(false);
  const load = useCallback(() => {
    setLoading(true);
    return getAnimalFamily(animalId).then((r) => setFamily(r.data))
      .catch(() => toast.error('Failed to load family'))
      .finally(() => setLoading(false));
  }, [animalId]);
  useEffect(() => { load(); }, [load]);

  if (loading && !family) return <Skeleton className="h-48" />;
  if (!family) return <p className="text-sm text-muted-foreground">Family unavailable</p>;
  const female = family.sex === 'female';
  return (
    <div className="space-y-4" data-testid="family-tab">
      <Parents family={family} isAdmin={isAdmin} onSetDam={() => setDialog(true)} />
      {female && family.productivity && <Productivity p={family.productivity} thisYear={family.productivity_this_year} asOf={family.productivity_as_of} year={family.productivity_year} />}
      {female && <Offspring groups={family.offspring || []} tempMaxDays={family.temp_tag_max_days} />}
      {(family.dam || family.siblings.length > 0) && <Siblings siblings={family.siblings} />}
      <SetDamDialog
        open={dialog} onClose={() => setDialog(false)} animalId={animalId}
        onSaved={(f) => { setFamily(f); if (onDamChanged) onDamChanged(); }}
      />
    </div>
  );
}
