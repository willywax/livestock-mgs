import AnimalTags from './AnimalTags';
import useTagSearch from '../lib/useTagSearch';
import React, { useState, useRef } from 'react';
import { Check, X } from '@phosphor-icons/react';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from './ui/command';
import { Badge } from './ui/badge';
import { Input } from './ui/input';
import { cn } from '../lib/utils';

// Comma-separated tag string <-> array. The event payload keeps the string form.
export function parseTags(value) {
  if (!value) return [];
  return value.split(',').map(function (t) { return t.trim(); }).filter(Boolean);
}

/**
 * Searchable multi-select of REGISTERED ACTIVE animals. The value is a controlled
 * comma-separated tag string, so it drops in wherever a free-text tag input was used.
 *
 * Props: locationId, species, categoryId and sex (optional server filters), value, onChange(string), placeholder, maxSelect (optional), testId,
 * status (default 'active'; pass null to list animals of every status, e.g. when editing a past event).
 */
function AnimalTagPicker({
  locationId,
  species,
  categoryId,
  sex,
  value,
  onChange,
  placeholder = 'Search animals by tag...',
  maxSelect,
  testId,
  status = 'active',
  onAnimalsPicked,
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const { animals, error: failed } = useTagSearch(query, {
    location_id: locationId, species, ...(sex ? { sex } : {}),
    ...(categoryId ? { category_id: categoryId } : {}), ...(status ? { status } : {}),
  }, Boolean(locationId && species));

  const selectedRecords = useRef(new Map());
  animals.forEach((animal) => selectedRecords.current.set(animal.tag_number, animal));
  const selected = parseTags(value);

  // Not usable yet: nothing to filter by
  if (!locationId || !species) {
    return <Input disabled value="" placeholder="Select a location and species first" data-testid={testId} />;
  }

  const items = animals;
  const atMax = Boolean(maxSelect) && selected.length >= maxSelect;

  function emit(next) {
    onChange(next.join(', '));
    // Report the full animal records for the new selection (already loaded: no extra request)
    if (onAnimalsPicked) {
      onAnimalsPicked(next.map((tag) => selectedRecords.current.get(tag)).filter(Boolean));
    }
  }

  function toggle(tag) {
    if (selected.includes(tag)) {
      emit(selected.filter(function (t) { return t !== tag; }));
    } else if (maxSelect === 1) {
      emit([tag]);
      setOpen(false);
    } else if (!atMax) {
      emit(selected.concat(tag));
    }
  }

  function removeChip(e, tag) {
    e.stopPropagation();
    emit(selected.filter(function (t) { return t !== tag; }));
  }

  function clearAll(e) {
    e.stopPropagation();
    emit([]);
  }

  return (
    <div className="space-y-1" data-testid={testId}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <div
            role="combobox"
            aria-expanded={open}
            tabIndex={0}
            onKeyDown={function (e) {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                setOpen(function (o) { return !o; });
              }
            }}
            className={cn(
              'flex min-h-10 w-full cursor-pointer flex-wrap items-center gap-1.5 rounded-md border border-input',
              'bg-background px-2 py-1.5 text-sm ring-offset-background',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'
            )}
          >
            {selected.map(function (tag) {
              return (
                <span
                  key={tag}
                  className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 font-mono text-xs font-medium"
                >
                  {tag}
                  <button
                    type="button"
                    aria-label={`Remove ${tag}`}
                    onClick={function (e) { removeChip(e, tag); }}
                    className="rounded-full hover:text-destructive"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              );
            })}
            {!atMax && (
              <span className="px-1 text-muted-foreground">
                {selected.length === 0 ? placeholder : 'Add more...'}
              </span>
            )}
            {selected.length > 0 && (
              <button
                type="button"
                aria-label="Clear all selected animals"
                onClick={clearAll}
                className="ml-auto rounded-full p-0.5 text-muted-foreground hover:text-destructive"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </PopoverTrigger>
        <PopoverContent className="w-[var(--radix-popover-trigger-width)] min-w-[18rem] p-0" align="start">
          <Command shouldFilter={false}>
            <CommandInput placeholder={placeholder} value={query} onValueChange={setQuery} />
            <CommandList>
              {items.length === 0 ? (
                <p className="px-3 py-6 text-center text-sm text-muted-foreground">
                  {failed ? 'Could not load animals. Try again.' : 'No matching animals'}
                </p>
              ) : (
                <>
                  <CommandEmpty>No matching animals</CommandEmpty>
                  {items.map(function (a) {
                    const isSelected = selected.includes(a.tag_number);
                    return (
                      <CommandItem
                        key={a.id}
                        value={String(a.id)}
                        onSelect={function () { toggle(a.tag_number); }}
                        disabled={!isSelected && atMax}
                        data-testid={`animal-option-${a.id}`}
                      >
                        <Check className={cn('mr-2 h-4 w-4', isSelected ? 'opacity-100' : 'opacity-0')} />
                        <AnimalTags animal={a} /><span className="ml-2 text-xs text-muted-foreground">{a.location_name}</span>
                        {a.is_temp_tag && (
                          <Badge
                            className="ml-2 rounded-full border-transparent bg-amber-100 px-1.5 py-0 text-[10px] font-semibold text-amber-800 shadow-none hover:bg-amber-100"
                            data-testid={`temp-badge-${a.id}`}
                          >
                            ⚠ Temp
                          </Badge>
                        )}
                        {a.name && <span className="ml-2 text-muted-foreground">{a.name}</span>}
                        {a.category_name_sw && (
                          <span className="ml-auto pl-2 text-xs text-muted-foreground">{a.category_name_sw}</span>
                        )}
                      </CommandItem>
                    );
                  })}
                </>
              )}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {selected.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {selected.length} animal{selected.length !== 1 ? 's' : ''} selected
        </p>
      )}
    </div>
  );
}

export default AnimalTagPicker;
