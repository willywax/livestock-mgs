// Death review vocabulary and small calculations (decision 0020). The backend checks the same values.
export const CAUSE_SOURCES = ['OBSERVED', 'VET', 'POST_MORTEM', 'LAB'];
export const CONFIDENCE = ['CONFIRMED', 'SUSPECTED', 'UNKNOWN'];
export const CAUSE_GROUPS = ['DISEASE', 'NUTRITION', 'PREDATOR', 'BIRTH', 'ACCIDENT', 'MANAGEMENT', 'UNKNOWN'];
export const PREVENTABLE = ['YES', 'LIKELY', 'NO'];
export const ACTION_STATUSES = ['OPEN', 'DONE', 'DROPPED'];
export const FILE_KINDS = [['PHOTO', 'Photo'], ['VET_REPORT', 'Vet report'], ['LAB', 'Lab result']];
export const PERSON_ROLES = ['STAFF', 'VET', 'OTHER'];
export const SIGNS = [
  'fever', 'off_feed', 'diarrhoea', 'coughing', 'nasal_discharge', 'breathing_difficulty', 'lameness', 'bloat',
  'weight_loss', 'swelling', 'bleeding', 'nervous_signs', 'down_unable_to_rise', 'abortion',
];
export const REVIEW_TABS = [['pending', 'Pending'], ['draft', 'Draft'], ['overdue', 'Overdue'], ['submitted', 'Submitted']];
export const REQUIRED_FOR_SUBMIT = [['confirmed_cause_id', 'Confirmed cause'], ['cause_group', 'Cause group'], ['preventable', 'Preventable']];
export const FORM_FIELDS = [
  'confirmed_cause_id', 'confirmed_cause', 'cause_source', 'confidence', 'cause_group', 'first_sick_date', 'signs',
  'signs_notes', 'bcs_before', 'weight_before', 'vet_called', 'treated_by_person_id', 'circumstances', 'others_sick',
  'preventable', 'prevention_notes',
];

export const words = (value) => (value || '').toLowerCase().replaceAll('_', ' ');

// Whole days from `earlier` to `later` (ISO dates); null when either is missing.
export function daysBetween(later, earlier) {
  if (!later || !earlier) return null;
  const ms = Date.parse(`${later}T00:00:00Z`) - Date.parse(`${earlier}T00:00:00Z`);
  return Number.isNaN(ms) ? null : Math.round(ms / 86400000);
}

export function firstTreatmentDate(treatments) {
  return (treatments || []).map((t) => t.treatment_date).filter(Boolean).sort()[0] || null;
}

export function missingForSubmit(form) {
  return REQUIRED_FOR_SUBMIT.filter(([key]) => form[key] == null || form[key] === '').map(([, label]) => label);
}

// The review form from an API review: empty strings for inputs, booleans kept as 'yes'/'no'/''.
export function toForm(review) {
  const form = {};
  FORM_FIELDS.forEach((key) => {
    const value = review[key];
    if (key === 'signs') form[key] = value || [];
    else if (key === 'vet_called' || key === 'others_sick') form[key] = value == null ? '' : value ? 'yes' : 'no';
    else form[key] = value == null ? '' : String(value);
  });
  return form;
}

// The PUT body from the form; empty inputs are sent as null so a field can be cleared.
export function toPayload(form, treatments) {
  const body = {};
  FORM_FIELDS.forEach((key) => {
    const value = form[key];
    if (key === 'signs') body[key] = value;
    else if (key === 'vet_called' || key === 'others_sick') body[key] = value === '' ? null : value === 'yes';
    else if (['confirmed_cause_id', 'treated_by_person_id'].includes(key)) body[key] = value === '' ? null : Number(value);
    else if (['bcs_before', 'weight_before'].includes(key)) body[key] = value === '' ? null : Number(value);
    else body[key] = value === '' ? null : value;
  });
  body.treatments = treatments.map((t) => ({
    drug: t.drug, dose: t.dose || null, route: t.route || null, treatment_date: t.treatment_date || null,
    person_id: t.person_id === '' || t.person_id == null ? null : Number(t.person_id),
    source: t.source || 'MANUAL', source_ref: t.source_ref || null,
  }));
  return body;
}

// Death list / record label for a death with no review.
export const PRE_REVIEW_LABEL = 'not reviewed (pre-review)';

// What a review covers, for lists: "R-1, R-2" or "calf of DAM-1".
export const deathTags = (review) => review.deaths.map((d) => d.tag).join(', ');

export function reviewState(review) {
  if (review.overdue) return { text: 'Overdue', tone: 'bg-red-100 text-red-800' };
  if (review.status === 'SUBMITTED') return { text: 'Submitted', tone: 'bg-emerald-100 text-emerald-800' };
  if (review.pre_review) return { text: `${review.status === 'DRAFT' ? 'Draft' : 'Pending'} (pre-review)`, tone: 'bg-slate-100 text-slate-600' };
  if (review.status === 'DRAFT') return { text: 'Draft', tone: 'bg-amber-100 text-amber-800' };
  return { text: 'Pending', tone: 'bg-slate-100 text-slate-800' };
}
