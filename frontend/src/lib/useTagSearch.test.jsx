import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { getAnimals } from './api';
import useTagSearch from './useTagSearch';
import AnimalTags from '../components/AnimalTags';

jest.mock('./api', () => ({ getAnimals: jest.fn() }));
let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.clearAllMocks();
  container = document.createElement('div');
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); jest.useRealTimers(); });

function Results({ query }) {
  const { animals } = useTagSearch(query, { sex: 'female', species: 'cattle' });
  return animals.map((animal) => <AnimalTags key={animal.id} animal={animal} />);
}

test('debounces 300ms, passes eligibility to server, and preserves its matching tag', async () => {
  getAnimals.mockResolvedValue({ data: [{ id: 1, tag_number: 'MAIN', search_tags: ['VISUAL', 'EID'],
    matched_tag: { id_type: 'VISUAL_TAG', id_value: 'VISUAL' } }] });
  act(() => root.render(<Results query="VIS" />));
  act(() => jest.advanceTimersByTime(299));
  expect(getAnimals).not.toHaveBeenCalled();
  await act(async () => jest.advanceTimersByTime(1));
  expect(getAnimals).toHaveBeenCalledWith({ search: 'VIS', sex: 'female', species: 'cattle' });
  expect(container.textContent).toBe('MAINVISUALEID');
  expect(container.querySelector('mark').textContent).toBe('VISUAL');
});

test('ignores stale responses and keeps no matches empty', async () => {
  let oldResponse;
  getAnimals.mockImplementationOnce(() => new Promise((resolve) => { oldResponse = resolve; }))
    .mockResolvedValueOnce({ data: [] });
  act(() => root.render(<Results query="OLD" />));
  await act(async () => jest.advanceTimersByTime(300));
  act(() => root.render(<Results query="MISSING" />));
  await act(async () => jest.advanceTimersByTime(300));
  await act(async () => oldResponse({ data: [{ id: 1, tag_number: 'OLD' }] }));
  expect(container.textContent).toBe('');
});
