import { daysBetween, firstTreatmentDate, missingForSubmit, reviewState, toForm, toPayload } from './deathReviews';

test('daysBetween counts whole days and tolerates blanks', () => {
  expect(daysBetween('2026-03-10', '2026-03-06')).toBe(4);
  expect(daysBetween('2026-03-01', '2026-02-27')).toBe(2);
  expect(daysBetween(null, '2026-03-06')).toBeNull();
  expect(daysBetween('2026-03-10', '')).toBeNull();
});

test('first treatment is the earliest dated row', () => {
  expect(firstTreatmentDate([{ treatment_date: '2026-03-08' }, { treatment_date: null }, { treatment_date: '2026-03-07' }]))
    .toBe('2026-03-07');
  expect(firstTreatmentDate([])).toBeNull();
});

test('submit needs confirmed cause, cause group and preventable', () => {
  expect(missingForSubmit({ confirmed_cause_id: '', cause_group: 'DISEASE', preventable: '' }))
    .toEqual(['Confirmed cause', 'Preventable']);
  expect(missingForSubmit({ confirmed_cause_id: '3', cause_group: 'DISEASE', preventable: 'NO' })).toEqual([]);
});

test('form round-trip keeps types the API expects', () => {
  const form = toForm({ confirmed_cause_id: 3, vet_called: false, others_sick: null, bcs_before: 2.5, signs: null });
  expect(form).toMatchObject({ confirmed_cause_id: '3', vet_called: 'no', others_sick: '', bcs_before: '2.5', signs: [] });
  const body = toPayload({ ...form, preventable: 'YES' }, [{ drug: 'Oxytet', person_id: '2', treatment_date: '' }]);
  expect(body).toMatchObject({ confirmed_cause_id: 3, vet_called: false, others_sick: null, bcs_before: 2.5,
    preventable: 'YES', cause_group: null });
  expect(body.treatments).toEqual([{ drug: 'Oxytet', dose: null, route: null, treatment_date: null, person_id: 2,
    source: 'MANUAL', source_ref: null }]);
});

test('overdue wins over the stored status', () => {
  expect(reviewState({ status: 'DRAFT', overdue: true }).text).toBe('Overdue');
  expect(reviewState({ status: 'SUBMITTED', overdue: false }).text).toBe('Submitted');
  expect(reviewState({ status: 'PENDING', overdue: false }).text).toBe('Pending');
  expect(reviewState({ status: 'DRAFT', overdue: false, pre_review: true }).text).toBe('Draft (pre-review)');
  expect(reviewState({ status: 'SUBMITTED', overdue: false, pre_review: true }).text).toBe('Submitted');
});
