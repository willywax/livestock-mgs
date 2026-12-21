import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getToTag, replaceAnimalTag, updateEvent } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';

export default function ToTag() {
  const [data, setData] = useState(null);
  const [tags, setTags] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(null);
  const [damTags, setDamTags] = useState({});
  const { isDataEntry } = useAuth();
  const load = () => getToTag().then(({ data }) => setData(data)).catch(() => setError('Could not load animals to tag.'));
  useEffect(() => { load(); }, []);
  const save = async (animal) => {
    setBusy(animal.id); setError('');
    try { await replaceAnimalTag(animal.id, tags[animal.id]); await load(); }
    catch (err) { setError(err.response?.data?.detail || 'Could not replace tag.'); }
    finally { setBusy(null); }
  };
  // Adding the dam's tag to an untagged abortion closes her open cycle (backend, same save).
  const saveDam = async (row) => {
    setBusy(`a${row.event_id}`); setError('');
    try { await updateEvent(row.event_id, { mother_tag: damTags[row.event_id].trim() }); await load(); }
    catch (err) { setError(err.response?.data?.detail || 'Could not add the dam tag.'); }
    finally { setBusy(null); }
  };
  const pending = data?.pending_abortions || [];
  return <div className="space-y-4">
    <h1 className="text-2xl font-bold">To tag</h1>
    {data && <p className="text-sm text-muted-foreground">Animals with only temporary identification. Tag by {data.temp_tag_max_days} days old.</p>}
    {error && <p role="alert" className="text-destructive">{error}</p>}
    {!data ? <p>Loading...</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm">
      <thead><tr><th className="p-3">Temporary tag</th><th>Age (days)</th><th>Farm</th><th>Dam</th>{isDataEntry && <th>Real tag</th>}</tr></thead>
      <tbody>{data.items.map((animal) => <tr key={animal.id} className={animal.urgency === 'red' ? 'bg-red-50 text-red-900' : animal.urgency === 'amber' ? 'bg-amber-50 text-amber-900' : ''}>
        <td className="p-3"><Link className="underline" to={`/animals/${animal.id}`}>{animal.tag_number}</Link></td>
        <td>{animal.age_days}</td><td>{animal.farm}</td><td>{animal.dam_tag || 'Unknown'}</td>
        {isDataEntry && <td><div className="flex gap-2 py-2"><Input aria-label={`Real tag for ${animal.tag_number}`} value={tags[animal.id] || ''}
          onChange={(e) => setTags({ ...tags, [animal.id]: e.target.value })} />
          <Button disabled={busy !== null || !tags[animal.id]?.trim()} onClick={() => save(animal)}>Save tag</Button></div></td>}
      </tr>)}</tbody>
    </table>{!data.items.length && <p className="p-3">No animals need tags.</p>}</div>}
    {data && pending.length > 0 && <section className="space-y-2" data-testid="pending-abortions">
      <h2 className="text-xl font-semibold">Abortions waiting for the dam's tag ({pending.length})</h2>
      <p className="text-sm text-muted-foreground">
        Recorded without a dam tag (tag fell off). Retag her within {data.abortion_retag_days} days (replace her tag on her animal page),
        then add the tag here: that closes her pregnancy as aborted.
      </p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr><th className="p-3">Date</th><th>Farm</th><th>Species</th><th>Count</th><th>Stage</th><th>Days left</th>{isDataEntry && <th>Dam tag</th>}</tr></thead>
        <tbody>{pending.map((row) => <tr key={row.event_id} className={row.urgency === 'red' ? 'bg-red-50 text-red-900' : row.urgency === 'amber' ? 'bg-amber-50 text-amber-900' : ''}>
          <td className="p-3">{row.log_date}</td><td>{row.farm}</td><td className="capitalize">{row.species}</td><td>{row.count}</td>
          <td className="capitalize">{row.abortion_stage || '—'}</td>
          <td>{row.days_left >= 0 ? row.days_left : `${-row.days_left} overdue`}</td>
          {isDataEntry && <td><div className="flex gap-2 py-2"><Input aria-label={`Dam tag for abortion ${row.event_id}`} value={damTags[row.event_id] || ''}
            onChange={(e) => setDamTags({ ...damTags, [row.event_id]: e.target.value })} />
            <Button disabled={busy !== null || !damTags[row.event_id]?.trim()} onClick={() => saveDam(row)}>Add dam</Button></div></td>}
        </tr>)}</tbody>
      </table></div>
    </section>}
  </div>;
}
