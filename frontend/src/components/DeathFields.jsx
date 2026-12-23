import React from 'react';
import { Input } from './ui/input';

export const DEATH_TYPES = ['SUDDEN', 'ILLNESS', 'PREDATOR', 'ACCIDENT', 'BIRTH_RELATED', 'SLAUGHTER'];
export const DEATH_FIELDS = ['death_type', 'last_seen_healthy', 'sick_since', 'predator', 'slaughter_reason'];
export const deathPayload = (event) => Object.fromEntries(DEATH_FIELDS.map((key) => [key, event[key] || null]));

export function deathError(event) {
  if (!event.animal_tags?.trim()) return 'Select an animal tag. Count-only deaths are not allowed.';
  if (!DEATH_TYPES.includes(event.death_type)) return 'Select how the animal died.';
  if (event.death_type === 'SUDDEN' && !event.last_seen_healthy) return 'Last seen healthy is required.';
  if (event.death_type === 'ILLNESS' && !event.sick_since) return 'Sick since is required.';
  if (event.death_type === 'SLAUGHTER' && !event.slaughter_reason?.trim()) return 'A slaughter reason is required.';
  return null;
}

export default function DeathFields({ value, onChange, deathDate, name = 'death-type' }) {
  const extra = { SUDDEN: ['last_seen_healthy', 'Last seen healthy', 'date'],
    ILLNESS: ['sick_since', 'Sick since', 'date'], PREDATOR: ['predator', 'Predator (optional)', 'text'],
    SLAUGHTER: ['slaughter_reason', 'Slaughter reason', 'text'] }[value.death_type];
  return <fieldset className="space-y-3 md:col-span-3">
    <legend className="font-medium">How did it die?</legend>
    <div className="flex flex-wrap gap-4">{DEATH_TYPES.map((type) => <label key={type} className="flex items-center gap-2">
      <input type="radio" name={name} value={type} checked={value.death_type === type}
        onChange={() => onChange({ death_type: type, last_seen_healthy: '', sick_since: '', predator: '', slaughter_reason: '' })} />
      {type.toLowerCase().replace('_', ' ')}
    </label>)}</div>
    {extra && <label className="block space-y-1">{extra[1]}<Input type={extra[2]} max={extra[2] === 'date' ? deathDate : undefined}
      required={value.death_type !== 'PREDATOR'} value={value[extra[0]] || ''}
      onChange={(e) => onChange({ [extra[0]]: e.target.value })} /></label>}
  </fieldset>;
}
