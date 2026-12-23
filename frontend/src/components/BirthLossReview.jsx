import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { createDeathReview, getDeathReviews } from '../lib/api';
import { reviewState } from '../lib/deathReviews';
import { Button } from './ui/button';

export const LOSS_OUTCOMES = ['stillbirth', 'assisted_dead', 'abortion'];
export const isBirthLoss = (cycle) => LOSS_OUTCOMES.includes(cycle.calving_outcome) || cycle.status === 'aborted';

// Stillbirths and abortions get no automatic review (decision 0020); an admin can open one here.
export default function BirthLossReview({ cycleId, isAdmin }) {
  const navigate = useNavigate();
  const [review, setReview] = useState(undefined);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getDeathReviews({ cycle_id: cycleId }).then(({ data }) => { if (active) setReview(data[0] || null); })
      .catch(() => { if (active) setReview(null); });
    return () => { active = false; };
  }, [cycleId]);

  async function open() {
    setBusy(true);
    try {
      const { data } = await createDeathReview({ cycle_id: cycleId });
      navigate(`/death-reviews/${data.id}`);
    } catch (err) {
      toast.error(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Could not open a review');
    } finally { setBusy(false); }
  }

  if (review === undefined) return null;
  if (review) {
    return <p className="text-sm" data-testid={`loss-review-${cycleId}`}>Loss review:{' '}
      <Link className="underline" to={`/death-reviews/${review.id}`}>#{review.id} · {reviewState(review).text.toLowerCase()}</Link></p>;
  }
  return isAdmin ? <Button size="sm" variant="outline" disabled={busy} onClick={open} data-testid={`open-loss-review-${cycleId}`}>
    {busy ? 'Opening…' : 'Review this loss'}</Button> : null;
}
