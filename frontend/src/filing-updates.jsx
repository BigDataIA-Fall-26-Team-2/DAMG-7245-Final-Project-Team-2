import React, { useEffect, useState } from 'react';
import { filingPollState, monthLabel, readApi } from './evidence.js';

export function useFilingUpdates(getToken) {
  const [state, setState] = useState({ data: null, snapshotId: null, revision: 0 });
  useEffect(() => {
    if (!getToken) return;
    const controller = new AbortController();
    const refresh = () => readApi('/filings/updates', controller.signal, getToken)
      .then(next => { if (!controller.signal.aborted) setState(previous => filingPollState(previous, next)); })
      .catch(() => {}); // Keep the last result during the API restart following publication.
    refresh();
    const timer = setInterval(refresh, 60000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [getToken]);
  return state;
}

export function FilingCheckButton({ getToken, available }) {
  const [message, setMessage] = useState('');
  const [checking, setChecking] = useState(false);
  async function requestCheck() {
    setChecking(true);
    try {
      await readApi('/filings/check', undefined, getToken, {});
      setMessage('Filing check queued. Data status will update after the check.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setChecking(false);
    }
  }

  return <div className="filing-check">
    <button className="secondary" type="button" disabled={!available || checking} aria-describedby={available ? undefined : 'filing-check-unavailable'}
      aria-label="Refresh EDGAR filings" onClick={requestCheck}>{checking ? 'Queuing…' : 'Refresh'}</button>
    {!available && <small id="filing-check-unavailable">Manual refresh is unavailable on this server.</small>}
    {available && message && <span role="status">{message}</span>}
  </div>;
}

export function FilingUpdates({ data, onOpen }) {
  return <section aria-label="EDGAR filing updates">
    <h3>EDGAR filing updates</h3>
    {data.checked_at && <p className="muted">Last check attempt {new Date(data.checked_at).toLocaleString()}</p>}
    {data.check_failed && <p role="status">An EDGAR check failed. The service will retry.</p>}
    {data.publication_pending && <p className="muted">Evidence processing pending.</p>}
    {!data.events.length && <p>No new filings detected.</p>}
    {data.events.slice(0, 10).map(item => <div key={item.trust_id + ':' + item.accession}>
      <button className="secondary" type="button" onClick={(event) => {
        event.currentTarget.closest('details')?.removeAttribute('open');
        onOpen(item);
      }}>
        {item.period ? 'Updated evidence ready' : 'New EDGAR filing detected'} · {item.trust_name} · {item.form}
        {item.period ? ' · ' + monthLabel(item.period) : ' · Evidence pending'}
      </button>
      {item.filing_url && <a href={item.filing_url} target="_blank" rel="noreferrer">Open SEC filing</a>}
    </div>)}
  </section>;
}
