import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { Bars, Drill } from './MortalitySections';

jest.mock('react-router-dom', () => ({ Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a> }), { virtual: true });

let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('a bucket number links to the death list with its own filters', () => {
  act(() => root.render(<Drill bucket={{ head: 3, filters: { dam_id: 7, review_status: 'reviewed', delay_band: ['8d+'] } }} />));
  expect(container.querySelector('a').getAttribute('href')).toBe('/deaths?delay_band=8d%2B&review_status=reviewed&dam_id=7');
  expect(container.textContent).toBe('3');
});

test('bars label every value and show an empty message', () => {
  const items = [{ key: 'a', label: 'same_day', head: 2, filters: { delay_band: ['same_day'] } },
    { key: 'b', label: '1d', head: 0, filters: { delay_band: ['1d'] } }];
  act(() => root.render(<Bars items={items} />));
  expect(container.textContent).toContain('same day');
  expect(container.querySelectorAll('a')).toHaveLength(2);
  act(() => root.render(<Bars items={[{ ...items[1] }]} empty="None yet" />));
  expect(container.textContent).toBe('None yet');
});
