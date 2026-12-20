import React, { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import BirthOffspringRows, { blankOffspring, offspringError } from './BirthOffspringRows';

test('twins keep separate outcomes and explicit temporary-tag choices', async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  let current;
  function Form() {
    const [rows, setRows] = useState([blankOffspring()]);
    current = rows;
    return <BirthOffspringRows rows={rows} onChange={setRows} />;
  }
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    await act(async () => root.render(<Form />));
    await act(async () => [...container.querySelectorAll('button')].find(b => b.textContent === 'Add twin').click());
    expect(current).toHaveLength(2);
    await act(async () => container.querySelector('input[type="checkbox"]').click());
    expect(current[0].temp).toBe(true);
    expect(current[1].temp).toBe(false);
    await act(async () => {
      const outcome = container.querySelector('[aria-label="Offspring 2 outcome"]');
      outcome.value = 'STILLBIRTH';
      outcome.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(current[1].outcome).toBe('STILLBIRTH');
    expect(container.querySelectorAll('input[type="checkbox"]')).toHaveLength(1);
    expect(offspringError([{ outcome: 'LIVE', sex: 'female', tag: '', temp: false }])).toMatch(/enter a tag/);
    expect(offspringError([{ outcome: 'STILLBIRTH', sex: 'female', tag: '' }])).toBeNull();
  } finally {
    act(() => root.unmount());
    container.remove();
  }
});
