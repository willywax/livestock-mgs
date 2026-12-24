// Builds /deaths URLs whose filters match a mortality-report aggregate exactly.
export const LIST_KEYS = ['farm', 'species', 'category', 'age_group', 'death_type',
  'days_sick_band', 'delay_band', 'treatment_delay_band'];
export const SINGLE_KEYS = ['year', 'date_from', 'date_to', 'sex', 'cause', 'cause_id', 'preventable',
  'review_status', 'treated_by', 'tag', 'sort', 'order', 'page', 'page_size',
  // Drill-down filters from the mortality analytics (decision 0021); no form fields, shown as a note.
  'treated', 'treated_by_is', 'dam_id', 'cause_logged_id', 'cause_match', 'prevention', 'prevention_type'];
export const DRILL_KEYS = ['days_sick_band', 'delay_band', 'treatment_delay_band', 'treated', 'treated_by_is',
  'dam_id', 'cause_logged_id', 'cause_match', 'prevention', 'prevention_type'];

export function deathsSearch(filters = {}) {
  const params = new URLSearchParams();
  LIST_KEYS.forEach((key) => {
    const value = filters[key];
    (Array.isArray(value) ? value : value == null || value === '' ? [] : [value])
      .forEach((item) => params.append(key, String(item)));
  });
  SINGLE_KEYS.forEach((key) => {
    if (filters[key] != null && filters[key] !== '') params.set(key, String(filters[key]));
  });
  return params.toString();
}

export const deathsUrl = (filters) => `/deaths?${deathsSearch(filters)}`;

export function searchToFilters(search) {
  const params = new URLSearchParams(search);
  const filters = {};
  LIST_KEYS.forEach((key) => { filters[key] = params.getAll(key); });
  SINGLE_KEYS.forEach((key) => { filters[key] = params.get(key) || ''; });
  return filters;
}

// Month "YYYY-MM" clipped to the report's own date range.
export function monthRange(month, dateFrom, dateTo) {
  const [year, m] = month.split('-').map(Number);
  const last = new Date(Date.UTC(year, m, 0)).getUTCDate();
  const start = `${month}-01`;
  const end = `${month}-${String(last).padStart(2, '0')}`;
  return { date_from: start < dateFrom ? dateFrom : start, date_to: end > dateTo ? dateTo : end };
}

export const recordUrl = (row) => `/deaths/${row.id}${row.animal_id ? `?animal_id=${row.animal_id}` : ''}`;
