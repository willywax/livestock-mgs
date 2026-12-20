import { useEffect, useState } from 'react';
import { getAnimals } from './api';

export default function useTagSearch(query, filters = {}, enabled = true) {
  const [state, setState] = useState({ animals: [], loading: false, error: false });
  const parameters = JSON.stringify(filters);
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    setState({ animals: [], loading: true, error: false });
    const timer = setTimeout(() => {
      getAnimals({ ...JSON.parse(parameters), search: query })
        .then(({ data }) => { if (!cancelled) setState({ animals: data, loading: false, error: false }); })
        .catch(() => { if (!cancelled) setState({ animals: [], loading: false, error: true }); });
    }, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [query, parameters, enabled]);
  return state;
}
