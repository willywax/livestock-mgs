import { deathsSearch, deathsUrl, monthRange, recordUrl, searchToFilters } from './deathLinks';

test('repeats list keys and drops blanks', () => {
  expect(deathsSearch({ farm: [1, 2], species: 'cattle', cause: '', date_from: '2026-01-01' }))
    .toBe('farm=1&farm=2&species=cattle&date_from=2026-01-01');
  expect(deathsUrl({ cause_id: 4 })).toBe('/deaths?cause_id=4');
});

test('round-trips through the URL', () => {
  const filters = searchToFilters('farm=1&farm=3&death_type=SUDDEN&tag=KK-1');
  expect(filters.farm).toEqual(['1', '3']);
  expect(filters.death_type).toEqual(['SUDDEN']);
  expect(filters.tag).toBe('KK-1');
  expect(deathsSearch(filters)).toBe('farm=1&farm=3&death_type=SUDDEN&tag=KK-1');
});

test('month range is clipped to the report range', () => {
  expect(monthRange('2026-02', '2026-01-01', '2026-12-31')).toEqual({ date_from: '2026-02-01', date_to: '2026-02-28' });
  expect(monthRange('2026-12', '2026-01-01', '2026-12-23')).toEqual({ date_from: '2026-12-01', date_to: '2026-12-23' });
});

test('record link carries the animal', () => {
  expect(recordUrl({ id: 5, animal_id: 9 })).toBe('/deaths/5?animal_id=9');
  expect(recordUrl({ id: 5, animal_id: null })).toBe('/deaths/5');
});
