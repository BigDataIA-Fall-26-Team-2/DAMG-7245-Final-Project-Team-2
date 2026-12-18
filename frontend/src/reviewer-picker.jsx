import React, { useId, useState } from 'react';
import { matchReviewers } from './memo-helpers.js';

// Search the reviewer directory by name and add people one at a time. Chosen reviewers show as chips.
export function ReviewerPicker({ reviewers, selected, excluded = [], onChange, disabled }) {
  const listId = useId();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const name = (id) => reviewers.find((item) => item.id === id)?.name ?? id;
  const matches = matchReviewers(reviewers, query, [...excluded, ...selected]);

  function add(item) {
    onChange([...selected, item.id]);
    setQuery('');
    setActive(0);
  }

  function handleKey(event) {
    if (event.key === 'ArrowDown') { event.preventDefault(); setOpen(true); setActive(Math.min(active + 1, matches.length - 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(Math.max(active - 1, 0)); }
    else if (event.key === 'Enter' && open && matches[active]) { event.preventDefault(); add(matches[active]); }
    else if (event.key === 'Escape') setOpen(false);
  }

  return <div className="reviewer-picker">
    <label>Add reviewers
      <input type="search" role="combobox" aria-expanded={open && matches.length > 0} aria-controls={listId} aria-autocomplete="list"
        placeholder="Search reviewers by name" value={query} disabled={disabled}
        aria-activedescendant={open && matches[active] ? listId + '-' + active : undefined}
        onChange={(event) => { setQuery(event.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={handleKey} />
    </label>
    {open && <ul id={listId} role="listbox" className="reviewer-options" aria-label="Matching reviewers">
      {matches.map((item, index) => <li key={item.id} id={listId + '-' + index} role="option" aria-selected={index === active}
        onMouseDown={(event) => event.preventDefault()} onClick={() => add(item)}>{item.name}</li>)}
      {!matches.length && <li className="muted" aria-disabled="true">{query.trim() ? 'No reviewer matches “' + query.trim() + '”' : 'Everyone is already added'}</li>}
    </ul>}
    {selected.length > 0 && <ul className="reviewer-chips" aria-label="Assigned reviewers">
      {selected.map((id) => <li key={id}>{name(id)}
        <button type="button" disabled={disabled} aria-label={'Remove ' + name(id)}
          onClick={() => onChange(selected.filter((item) => item !== id))}>×</button></li>)}
    </ul>}
  </div>;
}
