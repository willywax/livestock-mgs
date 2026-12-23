import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { getDeathReviewSummary, getDeathReviews } from '../lib/api';
import { REVIEW_TABS, deathTags, reviewState } from '../lib/deathReviews';
import { cn } from '../lib/utils';

const when = (stamp) => (stamp ? new Date(stamp).toLocaleDateString() : '—');

export default function DeathReviews() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const tab = params.get('status') || 'pending';
  const [rows, setRows] = useState(null);
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => { getDeathReviewSummary().then(({ data }) => setSummary(data)).catch(() => {}); }, []);
  useEffect(() => {
    let active = true;
    setRows(null); setError('');
    getDeathReviews({ status: tab }).then(({ data }) => { if (active) setRows(data); })
      .catch(() => { if (active) setError('Could not load reviews.'); });
    return () => { active = false; };
  }, [tab]);

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><h1 className="font-heading text-3xl font-bold">Death reviews</h1>
        <p className="mt-1 text-sm text-muted-foreground">Every death gets a review, due 3 days after it was logged. Start a group review from Death records.</p></div>
      <Link to="/deaths" className="text-sm underline">Death records</Link>
    </div>
    <div role="tablist" className="flex flex-wrap gap-2">
      {REVIEW_TABS.map(([key, text]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        onClick={() => setParams({ status: key })}
        className={cn('rounded-md border px-3 py-1.5 text-sm', tab === key ? 'border-primary bg-primary/10 text-primary' : 'hover:bg-muted',
          key === 'overdue' && summary?.overdue ? 'text-red-700' : '')}>
        {text}{summary ? ` (${summary[key]})` : ''}
      </button>)}
    </div>
    {error ? <p role="alert" className="rounded-lg bg-red-50 p-4 text-red-800">{error}</p>
      : !rows ? <p role="status" className="rounded-lg border p-8">Loading reviews…</p>
      : <div className="overflow-x-auto rounded-lg border"><table className="w-full text-left text-sm">
        <thead><tr>{['Review', 'Covers', 'Died', 'Due', 'State', 'Confirmed cause', 'Preventable'].map((h) =>
          <th key={h} className="border-b p-2 font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r) => {
          const state = reviewState(r);
          return <tr key={r.id} className="cursor-pointer border-b last:border-0 hover:bg-muted/50" onClick={() => navigate(`/death-reviews/${r.id}`)}>
            <td className="p-2"><Link to={`/death-reviews/${r.id}`} onClick={(e) => e.stopPropagation()} className="underline">#{r.id}</Link>{r.is_group ? ' · group' : ''}</td>
            <td className="p-2">{deathTags(r)}</td>
            <td className="whitespace-nowrap p-2">{r.death_date || '—'}</td>
            <td className="whitespace-nowrap p-2">{when(r.due_at)}</td>
            <td className="p-2"><span className={cn('rounded px-2 py-0.5 text-xs font-medium', state.tone)}>{state.text}</span></td>
            <td className="p-2">{r.confirmed_cause_name || '—'}</td>
            <td className="p-2">{r.preventable ? r.preventable.toLowerCase() : '—'}</td>
          </tr>;
        })}{!rows.length && <tr><td colSpan={7} className="p-6 text-center text-muted-foreground">No reviews here.</td></tr>}</tbody>
      </table></div>}
  </div>;
}
