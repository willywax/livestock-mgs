import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import CycleResult from './CycleResult';

jest.mock('react-router-dom', () => ({
  Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a>,
}), { virtual: true });

let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

const render = (cycle) => {
  act(() => root.render(<CycleResult cycle={{ id: 1, ...cycle }} />));
  return container;
};

test.each([
  ['CALVED', 'Calved'], ['ABORTED', 'Aborted'], ['OPEN', 'Open'], ['UNKNOWN', 'Unknown'], ['IN_PROGRESS', 'In progress'],
])('renders a %s badge', (result, label) => {
  const el = render({ result });
  const badge = el.querySelector('[data-result]');
  expect(badge.getAttribute('data-result')).toBe(result);
  expect(badge.textContent).toBe(label);
});

test('calved shows the date, outcome and a calf tag link', () => {
  const el = render({ result: 'CALVED', actual_calving_date: '2025-10-25', calving_outcome: 'live_calf',
    calf_animal_id: 42, calf_tag_number: 'KID-1' });
  expect(el.textContent).toContain('25 Oct 2025');
  const link = el.querySelector('[data-testid="cycle-calf-1"]');
  expect(link.getAttribute('href')).toBe('/animals/42');
  expect(link.textContent).toBe('KID-1');
});

test('aborted shows the stage; overdue in-progress is flagged', () => {
  expect(render({ result: 'ABORTED', actual_calving_date: '2026-06-15', abortion_stage: 'mid' }).textContent)
    .toContain('mid stage');
  const el = render({ result: 'IN_PROGRESS', overdue: true, expected_calving_date: '2025-10-20' });
  expect(el.querySelector('[data-testid="cycle-overdue-1"]')).not.toBeNull();
});
