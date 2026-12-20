import React from 'react';

export default function AnimalTags({ animal }) {
  const matched = animal.matched_tag?.id_value;
  const others = [...new Set(animal.search_tags || [])].filter(
    (tag) => tag !== animal.tag_number && tag !== matched
  );
  return <span className="inline-flex flex-wrap items-center gap-1">
    <span className="font-mono font-medium">{animal.tag_number}</span>
    {matched && matched !== animal.tag_number && <mark className="rounded bg-yellow-100 px-1 text-yellow-900">{matched}</mark>}
    {others.map((tag) => <span key={tag} className="rounded bg-muted px-1 text-xs text-muted-foreground">{tag}</span>)}
  </span>;
}
