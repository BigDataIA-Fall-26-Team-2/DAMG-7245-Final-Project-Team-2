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

export function FilingUpdates({ data, getToken, canCheck, onOpen }) {
  const [message, setMessage] = useState('');
  const [checking, setChecking] = useState(false);
  async function requestCheck() {
    setChecking(true);
    try {
      await readApi('/filings/check', undefined, getToken, {});
      setMessage('Filing check queued.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setChecking(false);
    }
  }

  return <section aria-label="EDGAR filing updates">
    <h3>EDGAR filing updates</h3>
    {data.checked_at && <p className="muted">Last check attempt {new Date(data.checked_at).toLocaleString()}</p>}
    {data.check_failed && <p role="status">An EDGAR check failed. The service will retry.</p>}
    {data.publication_pending && <p className="muted">Evidence processing pending.</p>}
    {canCheck && <button className="secondary" type="button" disabled={checking}
      onClick={requestCheck}>Check for new filings</button>}
    {message && <p role="status">{message}</p>}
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
