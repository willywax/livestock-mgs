import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { createDeathReview, getDeath } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card';

const label = (value) => (value || '').toLowerCase().replace('_', ' ');

function Row({ name, value }) {
  if (value == null || value === '') return null;
  return <div className="flex justify-between gap-4 border-b py-1 text-sm last:border-0"><span className="text-muted-foreground">{name}</span><span className="text-right">{value}</span></div>;
}

export default function DeathRecord() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const animalId = params.get('animal_id');
  const [record, setRecord] = useState(null);
  const [error, setError] = useState('');
  const { user } = useAuth();
  const [opening, setOpening] = useState(false);

  async function openReview() {
    setOpening(true);
    try {
      const { data } = await createDeathReview({ deaths: [{ event_id: record.death.id, animal_id: record.death.animal_id }] });
      navigate(`/death-reviews/${data.id}`);
    } catch (err) {
      toast.error(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not open a review');
    } finally { setOpening(false); }
  }

  useEffect(() => {
    let active = true;
    setRecord(null); setError('');
    getDeath(id, animalId).then(({ data }) => { if (active) setRecord(data); })
      .catch((err) => { if (active) setError(err.response?.status === 404 ? 'Death record not found.' : 'Could not load the death record.'); });
    return () => { active = false; };
  }, [id, animalId]);

  if (error) return <div role="alert" className="rounded-lg bg-red-50 p-4 text-red-800">{error} <Button variant="outline" onClick={() => navigate(-1)}>Back</Button></div>;
  if (!record) return <p role="status" className="rounded-lg border p-8">Loading death record…</p>;
  const { death, animal, dam } = record;
  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><h1 className="font-heading text-3xl font-bold">Death · {animal ? animal.tag : `untagged${death.head > 1 ? ` (${death.head} head)` : ''}`}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{death.farm} · died {death.death_date} · logged {death.logged_date || '—'}</p></div>
      <div className="flex gap-2"><Button variant="outline" onClick={() => navigate(-1)}>Back to list</Button>
        <Link className="self-center text-sm underline" to={`/daily-logs/${death.daily_log_id}`}>Open daily log</Link></div>
    </div>
    <div className="grid gap-4 lg:grid-cols-3">
      <Card><CardHeader><CardTitle>Animal</CardTitle></CardHeader><CardContent>
        {animal ? <>
          <Row name="Tag" value={<Link className="underline" to={`/animals/${animal.id}`}>{animal.tag}</Link>} />
          <Row name="Name" value={animal.name} /><Row name="Species" value={animal.species} /><Row name="Category" value={animal.category} />
          <Row name="Sex" value={animal.sex} /><Row name="Born" value={animal.birth_date} /><Row name="Age at death" value={death.age_label} />
          <Row name="Status" value={animal.status} /><Row name="Acquired" value={label(animal.acquisition_type)} />
        </> : <p className="text-sm text-muted-foreground">Untagged legacy death: no animal was linked. Category: {death.category || '—'}.</p>}
        {record.other_animals.length > 0 && <p className="mt-2 text-sm">Same event: {record.other_animals.map((a) =>
          <Link key={a.id} className="mr-2 underline" to={`/deaths/${death.id}?animal_id=${a.id}`}>{a.tag}</Link>)}</p>}
        <h3 className="mt-4 font-medium">Dam</h3>
        {dam ? <Row name="Tag" value={dam.id ? <Link className="underline" to={`/animals/${dam.id}`}>{dam.tag}</Link> : `${dam.tag} (not in register)`} />
          : <p className="text-sm text-muted-foreground">No dam recorded.</p>}
        {dam?.status && <Row name="Dam status" value={dam.status} />}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Death</CardTitle></CardHeader><CardContent>
        <Row name="How did it die?" value={label(death.death_type) || 'not recorded'} />
        <Row name="Last seen healthy" value={death.last_seen_healthy} /><Row name="Sick since" value={death.sick_since} />
        <Row name="Days sick" value={death.days_sick} /><Row name="Predator" value={death.predator} />
        <Row name="Slaughter reason" value={death.slaughter_reason} /><Row name="Logged cause" value={death.cause_logged || 'not recorded'} />
        <Row name="Cause detail" value={death.cause_detail !== death.cause_logged ? death.cause_detail : null} />
        <Row name="Disease" value={death.disease} /><Row name="Treated" value={death.treated ? `yes${death.treated_by ? ` (${death.treated_by})` : ''}` : 'no'} />
        <Row name="Logging delay" value={death.logging_delay_days != null ? `${death.logging_delay_days} days` : null} />
        <Row name="Notes" value={death.notes} />
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Review</CardTitle></CardHeader><CardContent>
        {record.review ? <>
          <Row name="Review" value={<Link className="underline" to={`/death-reviews/${record.review.id}`}>
            #{record.review.id} · {record.review.overdue ? 'overdue' : record.review.state}</Link>} />
          <Row name="Confirmed cause" value={record.review.confirmed_cause} /><Row name="Preventable" value={record.review.preventable} />
          <Row name="Reviewed by" value={record.review.reviewed_by} />
        </> : <div className="space-y-2"><p className="text-sm text-muted-foreground">{death.review_state === 'pre_review'
          ? 'Not reviewed (pre-review): logged before reviews started, so it never counts as overdue.' : 'No review for this death.'}</p>
          {user?.role === 'admin' && <Button size="sm" disabled={opening} onClick={openReview}>{opening ? 'Opening…' : 'Open a review'}</Button>}</div>}
        <h3 className="mt-4 font-medium">Change history</h3>
        <ul className="text-sm">{record.history.map((h, i) => <li key={i}>{h.action} {h.at ? new Date(h.at).toLocaleString() : ''}{h.by ? ` by ${h.by}` : ''}</li>)}</ul>
      </CardContent></Card>
    </div>
    <Card><CardHeader><CardTitle>Health, {record.health_window.date_from} to {record.health_window.date_to}</CardTitle></CardHeader><CardContent className="grid gap-6 md:grid-cols-2">
      <div><h3 className="font-medium">This animal (notes)</h3>
        {record.animal_events.length ? <ul className="mt-2 space-y-1 text-sm">{record.animal_events.map((e, i) =>
          <li key={i}><span className="text-muted-foreground">{e.date} · {e.type}</span> {e.text}</li>)}</ul>
          : <p className="mt-2 text-sm text-muted-foreground">{animal ? 'No notes in this window.' : 'No animal linked.'}</p>}</div>
      <div><h3 className="font-medium">Group treatments at {death.farm}</h3>
        {record.group_events.length ? <ul className="mt-2 space-y-1 text-sm">{record.group_events.map((e, i) =>
          <li key={i}><span className="text-muted-foreground">{e.date} · {e.type}</span> {e.product || ''}{e.dosage ? `, ${e.dosage}` : ''}{e.notes ? ` · ${e.notes}` : ''}</li>)}</ul>
          : <p className="mt-2 text-sm text-muted-foreground">No group health events in this window.</p>}</div>
    </CardContent></Card>
  </div>;
}
