import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MortalityAlertStrip } from './Dashboard';

jest.mock('react-router-dom', () => ({ Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a> }), { virtual: true });
jest.mock('../lib/api', () => ({}));
jest.mock('../context/AuthContext', () => ({ useAuth: () => ({}) }));
jest.mock('../components/DateRangePicker', () => ({ __esModule: true, default: () => null, lastDaysRange: () => ({}) }));

let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('one red alert per open cluster, linking to exactly its deaths', () => {
  const alert = { id: 4, head: 2, species: 'cattle', farm: 'Kisima', window_start: '2026-03-10', window_end: '2026-03-14',
    filters: { farm: [1], species: ['cattle'], death_type: ['SUDDEN'], date_from: '2026-03-10', date_to: '2026-03-14' } };
  act(() => root.render(<MortalityAlertStrip alerts={[alert]} />));
  const link = container.querySelector('[role="alert"]');
  expect(link.textContent).toContain('2 sudden cattle deaths at Kisima');
  expect(link.getAttribute('href')).toBe('/deaths?farm=1&species=cattle&death_type=SUDDEN&date_from=2026-03-10&date_to=2026-03-14');
});

test('nothing when there are no open alerts', () => {
  act(() => root.render(<MortalityAlertStrip alerts={[]} />));
  expect(container.innerHTML).toBe('');
});
