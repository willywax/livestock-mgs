import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import FamilyTab, { formatAgeDays } from './FamilyTab';
import { getAnimalFamily, setAnimalDam } from '../lib/api';

jest.mock('../lib/api', () => ({ getAnimalFamily: jest.fn(), setAnimalDam: jest.fn() }));
jest.mock('react-router-dom', () => ({ Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a> }), { virtual: true });
jest.mock('sonner', () => ({ toast: { success: jest.fn(), warning: jest.fn(), error: jest.fn() } }));

const calf = (id, tag, extra = {}) => ({ outcome: 'LIVE', animal_id: id, tag_number: tag, sex: 'female', status: 'active',
  farm: 'Farm A', age_days: 300, is_temp_tag: false, temp_tag_overdue: false, note: null, offspring_count: 0, ...extra });
const family = {
  animal_id: 1, tag_number: 'COW', sex: 'female', species: 'cattle', sire: 'Not recorded', temp_tag_max_days: 45,
  dam: { animal_id: 9, tag_number: 'GRANNY', category: 'Cows', farm: 'Farm A', status: 'active' },
  productivity: { calvings: 2, live_calves: 2, weaning_base: 2, weaned: 1, weaned_pct: 50, avg_interval_days: 400,
    last_calving_date: '2026-03-01', offspring_sold: 1, offspring_sales_tzs: 850000, offspring_sold_unpriced: 0 },
  offspring: [
    { cycle_id: 3, calving_date: '2026-03-01', result: 'CALVED', calves: [calf(5, 'T1'), calf(6, 'T2', { temp_tag_overdue: true })] },
    { cycle_id: 2, calving_date: '2025-03-01', result: 'ABORTED', abortion_stage: 'late', calves: [] },
    { cycle_id: 1, calving_date: '2024-02-01', result: 'CALVED', calves: [{ outcome: 'STILLBIRTH', sex: 'male' }] },
  ],
  siblings: [{ animal_id: 7, tag_number: 'SIS', sex: 'female', birth_date: '2019-01-01', status: 'sold' }],
};

let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  getAnimalFamily.mockReset().mockResolvedValue({ data: family });
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('renders the four sections, grouped twins, abortion and stillbirth rows, every tag a link', async () => {
  await act(async () => root.render(<FamilyTab animalId={1} isAdmin={false} />));
  expect(getAnimalFamily).toHaveBeenCalledWith(1);
  const text = container.textContent;
  for (const s of ['Parents', 'Productivity', 'Offspring', 'Siblings', 'Not recorded', 'twins', 'Aborted (late)', 'Stillbirth', 'temp > 45d', '1 / 2 (50%)', 'TZS 850,000']) {
    expect(text).toContain(s);
  }
  const hrefs = [...container.querySelectorAll('a')].map((a) => a.getAttribute('href'));
  expect(hrefs).toEqual(['/animals/9', '/animals/5', '/animals/6', '/animals/7']);
  expect(text).not.toContain('Set dam');
});

test('males get no productivity or offspring; admins see Set dam', async () => {
  getAnimalFamily.mockResolvedValue({ data: { ...family, sex: 'male', productivity: null, offspring: null } });
  await act(async () => root.render(<FamilyTab animalId={1} isAdmin />));
  expect(container.textContent).not.toContain('Productivity');
  expect(container.textContent).toContain('Set dam');
  expect(setAnimalDam).not.toHaveBeenCalled();
});

test('age labels', () => {
  expect(formatAgeDays(10)).toBe('10 d');
  expect(formatAgeDays(400)).toBe('13 mo');
  expect(formatAgeDays(800)).toBe('2 yrs 2 mo');
  expect(formatAgeDays(null)).toBe('—');
});


test('compares this year with lifetime and displays zero losses and live-calf denominator', async () => {
  getAnimalFamily.mockResolvedValue({ data: { ...family, productivity_year: 2026, productivity_as_of: '2026-12-21',
    productivity_this_year: { ...family.productivity, calvings: 1, live_calves: 3, weaned: 1,
      weaned_pct: 33.3, abortions: 0, stillbirths: 2, offspring_died_before_weaning: 1,
      avg_interval_days: null, last_calving_date: null, offspring_sold: 0, offspring_sales_tzs: 0 },
    productivity: { ...family.productivity, abortions: 3, stillbirths: 4, offspring_died_before_weaning: 2 },
  } });
  await act(async () => root.render(<FamilyTab animalId={1} isAdmin={false} />));
  const table = container.querySelector('[data-testid="family-productivity"]');
  expect(table.textContent).toContain('This year (2026)');
  expect(table.textContent).toContain('Lifetime');
  const rows = Object.fromEntries([...table.querySelectorAll('tbody tr')].map((r) => {
    const cells = [...r.querySelectorAll('td')].map((c) => c.textContent);
    return [cells[0], cells.slice(1)];
  }));
  expect(rows.Calvings).toEqual(['1', '2']);
  expect(rows.Abortions).toEqual(['0', '3']);
  expect(rows.Stillbirths).toEqual(['2', '4']);
  expect(rows.Weaned).toEqual(['1 / 3 (33.3%)', '1 / 2 (50%)']);
  expect(rows['Died before weaning']).toEqual(['1', '2']);
  expect(rows['Avg interval']).toEqual(['—', '400 d']);
  expect(rows['Last calving'][0]).toBe('—');
});
