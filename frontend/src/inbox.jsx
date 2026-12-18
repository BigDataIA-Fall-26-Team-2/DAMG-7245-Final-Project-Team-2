import React, { useEffect, useState } from 'react';
import { readApi } from './evidence.js';
import { FilingUpdates } from './filing-updates.jsx';
import { splitNotification } from './inbox-format.js';

export function MemoNotifications({ account, getToken, onOpen, filings, onOpenFiling }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    const refresh = () => readApi('/memo/notifications', undefined, getToken)
      .then(rows => { if (active) { setItems(rows); setError(''); } })
      .catch(failure => { if (active) setError(failure.message); });
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => { active = false; clearInterval(timer); };
  }, [getToken]);
  useEffect(() => {
    if (account.roleId === 'reviewer') {
      readApi('/memo/reviewers', undefined, getToken, { name: account.name })
        .catch(failure => setError(failure.message));
    }
  }, [account.roleId, account.name, getToken]);
  const unread = items.filter(item => !item.seen).length;

  async function open(event, item) {
    const details = event.currentTarget.closest('details');
    try {
      await readApi(`/memo/notifications/${item.id}/read`, undefined, getToken, {});
      setItems(current => current.map(row => row.id === item.id ? { ...row, seen: true } : row));
    } catch (failure) { setError(failure.message); }
    details?.removeAttribute('open');
    onOpen(item);
  }

  return <details className="memo-notifications">
    <summary aria-label={`Inbox, ${unread} unread memos${filings?.events.length ? ', EDGAR updates available' : ''}`}>
      {filings?.events.length ? 'Inbox · EDGAR' : 'Inbox'} {unread > 0 && <span className="memo-unread" aria-hidden="true">{unread}</span>}
    </summary>
    <div className="card memo-inbox">
      <div className="inbox-head"><strong>Notifications</strong>{unread > 0 && <span className="muted">{unread} unread</span>}</div>
      {error && <p role="alert">{error}</p>}
      {!items.length && !filings?.enabled && !error && <p className="muted inbox-empty">No notifications yet.</p>}
      {items.length > 0 && <ul className="inbox-list" aria-label="Memo notifications">{items.map(item => {
        const { title, event } = splitNotification(item.message);
        return <li key={item.id}>
          <button type="button" className={'inbox-item' + (item.seen ? '' : ' unread')} onClick={(click) => open(click, item)}>
            <span className="inbox-dot" aria-hidden="true" />
            <span className="inbox-text">
              <strong>{title}</strong>
              <span>{event}</span>
              <small>{item.seen ? '' : 'Unread · '}Revision {item.revision}</small>
            </span>
          </button>
        </li>;
      })}</ul>}
      {filings?.enabled && <FilingUpdates data={filings} getToken={getToken}
        canCheck={account.roleId === 'analyst'} onOpen={onOpenFiling} />}
    </div>
  </details>;
}
