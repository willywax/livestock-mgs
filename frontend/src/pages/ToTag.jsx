import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getToTag, replaceAnimalTag } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';

export default function ToTag() {
  const [data, setData] = useState(null);
  const [tags, setTags] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(null);
  const { isDataEntry } = useAuth();
  const load = () => getToTag().then(({ data }) => setData(data)).catch(() => setError('Could not load animals to tag.'));
  useEffect(() => { load(); }, []);
  const save = async (animal) => {
    setBusy(animal.id); setError('');
    try { await replaceAnimalTag(animal.id, tags[animal.id]); await load(); }
    catch (err) { setError(err.response?.data?.detail || 'Could not replace tag.'); }
    finally { setBusy(null); }
  };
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
  </div>;
}
