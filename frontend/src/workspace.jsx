import React, { useId, useState } from 'react';
import { findTrusts } from './evidence.js';

const accounts = {
  analyst: { name: 'Analyst', role: 'Credit analyst' },
  reviewer: { name: 'Reviewer', role: 'Memo reviewer' },
  viewer: { name: 'Viewer', role: 'Read-only stakeholder' },
};

export function readAccount() {
  const username = sessionStorage.getItem('rtl.demo.account');
  return Object.hasOwn(accounts, username) ? accounts[username] : null;
}

export function SignIn({ onSignIn }) {
  const [error, setError] = useState(false);
  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const username = form.get('username').trim().toLowerCase();
    if (!Object.hasOwn(accounts, username) || form.get('password') !== username) {
      setError(true);
      return;
    }
    sessionStorage.setItem('rtl.demo.account', username);
    onSignIn(accounts[username]);
  }

  return <section className="sign-in">
    <form className="card" onSubmit={submit}>
      <a className="text-link" href="#home">← Back to Read the Loans</a>
      <h1>Sign in</h1>
      <p className="muted">Use <strong>analyst</strong>, <strong>reviewer</strong>, or <strong>viewer</strong>. The demo password is the same as the username.</p>
      <label>Username<input name="username" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
      {error && <p role="alert">The username or password is incorrect.</p>}
      <button className="primary">Sign in</button>
      <small className="muted">Local demo accounts preview roles. The API remains open locally.</small>
    </form>
  </section>;
}


export function AccountMenu({ account, onNavigate, signOut }) {
  const menuId = useId();
  function navigate(event, page) {
    event.currentTarget.closest('[popover]').hidePopover();
    onNavigate(page);
  }
  return <div className="account-menu">
    <button type="button" className="account-button" popoverTarget={menuId} aria-label={account.name + ' account'}>
      <span className="avatar" aria-hidden="true">{account.name[0]}</span>
      <span>{account.name}<small>{account.role}</small></span>
      <span aria-hidden="true">⌄</span>
    </button>
    <div id={menuId} className="account-options" popover="auto">
      <button type="button" onClick={(event) => navigate(event, 'profile')}>Profile</button>
      <button type="button" onClick={(event) => navigate(event, 'settings')}>Settings</button>
      <button type="button" onClick={signOut}>Sign out</button>
    </div>
  </div>;
}

export function AccountPage({ page, account, theme, onTheme, onBack }) {
  return <section className="card settings" aria-labelledby="account-title">
    <h1 id="account-title">{page === 'profile' ? 'Profile' : 'Settings'}</h1>
    {page === 'profile' ? <dl className="values"><div><dt>Account</dt><dd>{account.name}</dd></div>
      <div><dt>Role</dt><dd>{account.role}</dd></div></dl> :
      <label>Appearance<select value={theme} onChange={(event) => onTheme(event.target.value)}>
        <option value="light">Light</option><option value="dark">Dark</option>
      </select></label>}
    <button type="button" className="secondary" onClick={onBack}>Back to dashboard</button>
  </section>;
}

export function TrustPicker({ trusts, trust, onSelect }) {
  const listId = useId();
  const [query, setQuery] = useState(null);
  const [active, setActive] = useState(-1);
  const matches = findTrusts(trusts, query ?? '');
  const open = query !== null;

  function close() {
    setQuery(null);
    setActive(-1);
  }

  function select(item) {
    onSelect(item.trust_id);
    close();
  }

  function handleKey(event) {
    if (event.key === 'Escape' && open) {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!open) setQuery('');
      if (!matches.length) return;
      const next = event.key === 'ArrowDown' ? Math.min(active + 1, matches.length - 1)
        : active < 0 ? matches.length - 1 : Math.max(0, active - 1);
      setActive(next);
      document.getElementById(listId + '-' + next)?.scrollIntoView({ block: 'nearest' });
    } else if (event.key === 'Enter' && open && matches.length) {
      event.preventDefault();
      select(matches[Math.max(0, active)]);
    }
  }

  return <div className="trust-picker">
    <label>Trust<input type="text" role="combobox" aria-autocomplete="list" aria-expanded={open}
      aria-controls={open ? listId : undefined}
      aria-activedescendant={open && active >= 0 ? listId + '-' + active : undefined}
      value={query ?? trust.name} placeholder="Search by name or SEC trust ID"
      onClick={() => { if (!open) setQuery(''); }}
      onChange={(event) => { setQuery(event.target.value); setActive(-1); }}
      onKeyDown={handleKey} onBlur={close}
      onFocus={(event) => event.currentTarget.select()} /></label>
    {open && <div className="trust-suggestions">
      <ul id={listId} role="listbox" aria-label="Trust suggestions">
        {matches.map((item, index) => <li key={item.trust_id} id={listId + '-' + index}
          role="option" aria-selected={index === active}
          onMouseDown={(event) => event.preventDefault()} onClick={() => select(item)}>
          <strong>{item.name}</strong><small>SEC ID {item.trust_id}</small>
        </li>)}
      </ul>
      {!matches.length && <p role="status">No matching trusts</p>}
    </div>}
  </div>;
}
