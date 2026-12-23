import React, { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import DeathFields, { DEATH_TYPES } from './DeathFields';
import { blankEvent, eventFromApi, eventToCreatePayload, eventToUpdatePayload, validateEvent } from './EventForm';

jest.mock('../lib/api', () => ({ searchAnimals: jest.fn() }));
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

function Form() {
  const [value, setValue] = useState({});
  return <DeathFields value={value} onChange={(patch) => setValue((v) => ({ ...v, ...patch }))} />;
}

const radio = (box, name) => box.querySelector(`input[type="radio"][value="${name}"]`);
const field = (box, text) => [...box.querySelectorAll('label')].find((l) => l.textContent.startsWith(text))?.querySelector('input:not([type="radio"])');

test('radio choices show the relevant field and clear the previous choice', () => {
  const box = document.createElement('div');
  document.body.appendChild(box);
  const root = createRoot(box);
  act(() => root.render(<Form />));
  act(() => radio(box, 'SUDDEN').click());
  const seen = field(box, 'Last seen healthy');
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(seen, '2026-01-01');
    seen.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(field(box, 'Last seen healthy').value).toBe('2026-01-01');
  act(() => radio(box, 'ILLNESS').click());
  expect(field(box, 'Last seen healthy')).toBeUndefined();
  expect(field(box, 'Sick since')).toBeTruthy();
  act(() => radio(box, 'PREDATOR').click());
  expect(field(box, 'Predator (optional)')).toBeTruthy();
  act(() => radio(box, 'SLAUGHTER').click());
  expect(field(box, 'Slaughter reason')).toBeTruthy();
  act(() => radio(box, 'SUDDEN').click());
  expect(field(box, 'Last seen healthy').value).toBe('');
  act(() => root.unmount());
  box.remove();
});

test.each(DEATH_TYPES)('%s survives create and edit round trips', (type) => {
  const event = { ...blankEvent(), event_type: 'death', death_type: type, animal_tags: 'A1',
    category_id: '1', last_seen_healthy: '2026-01-01', sick_since: '2026-01-01', slaughter_reason: 'Cull' };
  expect(validateEvent(event)).toBeNull();
  const payload = eventToCreatePayload(event);
  expect(payload.death_type).toBe(type);
  expect(eventToUpdatePayload(eventFromApi(payload))).toMatchObject({ death_type: type, animal_tags: 'A1' });
  expect(payload).not.toHaveProperty('logged_at');
});

test('death validation requires a tag and the conditional fields', () => {
  const event = { ...blankEvent(), event_type: 'death', category_id: '1', death_type: 'ACCIDENT' };
  expect(validateEvent(event)).toContain('tag');
  expect(validateEvent({ ...event, animal_tags: 'A', death_type: 'ILLNESS' })).toContain('Sick since');
  expect(validateEvent({ ...event, animal_tags: 'A', death_type: 'SLAUGHTER' })).toContain('reason');
});
