import React from 'react';
import { Button } from './ui/button';
import { Input } from './ui/input';

export const blankOffspring = () => ({ outcome: 'LIVE', tag: '', temp: false, sex: '' });
export const birthRows = (rows = []) => rows.map((row) => ({
  outcome: row.outcome || 'LIVE', tag: row.tag || '', sex: row.sex || '',
  temp: row.temp ?? (row.has_tag === false),
}));
export function offspringError(rows) {
  if (!rows?.length) return 'Add each offspring. Count-only births are not allowed.';
  for (const [i, row] of birthRows(rows).entries()) {
    if (!row.sex) return `Offspring ${i + 1}: choose sex.`;
    if (row.outcome === 'LIVE' && !row.temp && !row.tag.trim()) return `Offspring ${i + 1}: enter a tag or choose Not tagged yet.`;
    if (row.tag.includes(',')) return `Offspring ${i + 1}: a tag cannot contain a comma.`;
  }
  return null;
}

export default function BirthOffspringRows({ rows, onChange }) {
  const normalized = birthRows(rows);
  const change = (index, patch) => onChange(normalized.map((r, i) => i === index ? { ...r, ...patch } : r));
  return <div className="space-y-3">
    {normalized.map((row, index) => <fieldset key={index} className="rounded border p-3 space-y-2">
      <legend className="text-sm">Offspring {index + 1}</legend>
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label={`Offspring ${index + 1} outcome`} className="rounded border p-2" value={row.outcome}
          onChange={(e) => change(index, { outcome: e.target.value, temp: false })}>
          <option value="LIVE">Live</option><option value="STILLBIRTH">Stillbirth</option>
        </select>
        <select aria-label={`Offspring ${index + 1} sex`} className="rounded border p-2" value={row.sex}
          onChange={(e) => change(index, { sex: e.target.value })}>
          <option value="">Select sex</option><option value="female">Female</option><option value="male">Male</option>
        </select>
        <Input aria-label={`Offspring ${index + 1} tag`} className="w-48" disabled={row.temp}
          placeholder={row.outcome === 'STILLBIRTH' ? 'Tag (optional)' : 'Tag'} value={row.tag}
          onChange={(e) => change(index, { tag: e.target.value })} />
        {row.outcome === 'LIVE' && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={row.temp} onChange={(e) => change(index, { temp: e.target.checked, tag: '' })} />
          Not tagged yet
        </label>}
        {index > 0 && <Button type="button" variant="ghost" onClick={() => onChange(normalized.filter((_, i) => i !== index))}>Remove</Button>}
      </div>
    </fieldset>)}
    <Button type="button" variant="outline" onClick={() => onChange([...normalized, blankOffspring()])}>Add twin</Button>
  </div>;
}
