import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { DeathReviewStrip } from './Dashboard';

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

test('shows counts to everyone and the overdue banner to admins only', () => {
  const summary = { due: 2, overdue: 3, pending: 4, draft: 1, submitted: 5 };
  act(() => root.render(<DeathReviewStrip summary={summary} isAdmin />));
  const banner = container.querySelector('[role="alert"]');
  expect(banner.textContent).toContain('3 death reviews are overdue');
  expect(banner.getAttribute('href')).toBe('/death-reviews?status=overdue');
  expect(container.textContent).toContain('Reviews due 2');
  act(() => root.render(<DeathReviewStrip summary={summary} isAdmin={false} />));
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.textContent).toContain('Overdue 3');
});

test('no banner when nothing is overdue, nothing before the summary loads', () => {
  act(() => root.render(<DeathReviewStrip summary={null} isAdmin />));
  expect(container.innerHTML).toBe('');
  act(() => root.render(<DeathReviewStrip summary={{ due: 1, overdue: 0 }} isAdmin />));
  expect(container.querySelector('[role="alert"]')).toBeNull();
});
