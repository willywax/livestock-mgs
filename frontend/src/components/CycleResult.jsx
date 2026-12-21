import React from 'react';
import { Link } from 'react-router-dom';
import { format } from 'date-fns';

// One clear result per cycle (backend services/cycle_outcome.py cycle_result()).
export const RESULT_STYLE = {
  CALVED: ['Calved', 'bg-green-100 text-green-700'],
  ABORTED: ['Aborted', 'bg-red-100 text-red-700'],
  OPEN: ['Open', 'bg-gray-100 text-gray-700'],
  UNKNOWN: ['Unknown', 'bg-amber-100 text-amber-800'],
  IN_PROGRESS: ['In progress', 'bg-blue-100 text-blue-700'],
};

const OUTCOME_LABEL = {
  live_calf: 'live', stillbirth: 'stillbirth', assisted_live: 'assisted, live', assisted_dead: 'assisted, dead',
};

const fmt = (s) => (s ? format(new Date(`${s}T00:00:00`), 'dd MMM yyyy') : null);

export default function CycleResult({ cycle, eventLabel = 'Calved' }) {
  const result = cycle.result || 'IN_PROGRESS';
  const [label, cls] = RESULT_STYLE[result] || RESULT_STYLE.IN_PROGRESS;
  const shown = result === 'CALVED' ? eventLabel : label;
  let detail = null;
  if (result === 'CALVED') {
    const outcome = OUTCOME_LABEL[cycle.calving_outcome];
    detail = (
      <>
        {fmt(cycle.actual_calving_date)}{outcome ? ` · ${outcome}` : ''}
        {cycle.calf_animal_id && (
          <>
            {' · '}
            <Link to={`/animals/${cycle.calf_animal_id}`} className="text-primary underline underline-offset-2"
              data-testid={`cycle-calf-${cycle.id}`}>
              {cycle.calf_tag_number || 'calf'}
            </Link>
          </>
        )}
      </>
    );
  } else if (result === 'ABORTED') {
    detail = [fmt(cycle.actual_calving_date), cycle.abortion_stage ? `${cycle.abortion_stage} stage` : null]
      .filter(Boolean).join(' · ');
  } else if (result === 'OPEN' && !cycle.closed_result && cycle.pd_check_date) {
    detail = `PD ${fmt(cycle.pd_check_date)}`;
  } else if (result === 'IN_PROGRESS' && cycle.expected_calving_date) {
    detail = `due ${fmt(cycle.expected_calving_date)}`;
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-sm" data-testid={`cycle-result-${cycle.id}`}>
      <span className={`rounded px-2 py-0.5 text-xs font-medium ${cls}`} data-result={result}>{shown}</span>
      {detail && <span className="text-muted-foreground">{detail}</span>}
      {cycle.overdue && (
        <span className="rounded px-2 py-0.5 text-xs font-medium bg-red-100 text-red-700" data-testid={`cycle-overdue-${cycle.id}`}>
          Overdue
        </span>
      )}
    </span>
  );
}
