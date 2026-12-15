import React, { useEffect, useRef, useState } from 'react';
import { formatValue, monthLabel, readApi, saveDownload } from './evidence.js';

export function LoanTape({ cik, period, getToken }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  const path = '/trusts/' + encodeURIComponent(cik) + '/loan-tape';
  const query = '?period=' + encodeURIComponent(period);

  async function request(download) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    try {
      if (download) {
        const file = await readApi(path + '.csv' + query, controller.signal, getToken, undefined, 'blob');
        if (!controller.signal.aborted) saveDownload(file, 'loan-tape-' + cik + '-' + period + '.csv');
      } else {
        const tape = await readApi(path + query, controller.signal, getToken);
        if (!controller.signal.aborted) setData(tape);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <section className="card loan-tape" aria-labelledby="loan-tape-title">
    <h2 id="loan-tape-title">Loan-level drill-down</h2>
    <p className="muted">Inspect balances and days late for {monthLabel(period)} and see how the same loans appeared in the prior month.</p>
    <p className="muted">Late means over 30 days past due with no zero-balance code, including zero or negative balances. Caught up means still active and at most 30 days late; left pool means absent or carrying a zero-balance code. Missing days-late values are not assumed current.</p>
    <p className="muted">CSV asset IDs are unchanged. Import the CSV with Asset ID as text, rather than opening it directly, to preserve IDs and prevent spreadsheet formula interpretation.</p>
    {getToken ? <div className="export-actions">
      <button type="button" className="secondary" disabled={busy} onClick={() => request(false)}>
        {data ? 'Reload loan preview' : 'Load loan preview'}
      </button>
      <button type="button" className="secondary" disabled={busy} onClick={() => request(true)}>Download loan-tape CSV</button>
    </div> : <p className="muted">Sign in to access the loan tape.</p>}
    {busy && <p role="status">Querying the selected loan filings…</p>}
    {error && <p role="alert">{error}</p>}
    {data && <LoanTapeResults data={data} />}
  </section>;
}

export function LoanTapeResults({ data }) {
  return <>
      {data.prior_period ? <p>
        Compared with {monthLabel(data.prior_period)}. {Number(data.counts.became_late).toLocaleString()} became late;{' '}
        {Number(data.counts.stopped_being_late).toLocaleString()} stopped being late: {' '}
        {Number(data.counts.caught_up).toLocaleString()} caught up and {Number(data.counts.left_pool).toLocaleString()} left the active pool. {' '}
        {Number(data.counts.newly_observed).toLocaleString()} appeared in the selected filing only, and{' '}
        {Number(data.counts.absent).toLocaleString()} appeared in the prior filing only.
      </p> : <p>No matched prior-month filing is available. Showing the selected month’s loan values.</p>}
      {data.rows.length < data.total_rows && <p className="muted">Showing {data.rows.length} of {data.total_rows.toLocaleString()} loan rows. Download the CSV for the full comparison within the export limit.</p>}
      <div className="table-scroll loan-table"><table>
        <thead><tr>{['Asset ID', 'Late-status change', 'What changed', 'Prior days late', 'Days late', 'Prior ending balance', 'Ending balance', 'Balance change']
          .map((column) => <th scope="col" key={column}>{column}</th>)}</tr></thead>
        <tbody>{data.rows.map((row) => <tr key={row.asset_number}>
          <th scope="row">{row.asset_number}</th><td>{row.late_transition}</td><td>{row.movement}</td>
          <td>{row.prior_days_late ?? '—'}</td><td>{row.days_late ?? '—'}</td>
          <td>{formatValue(row.prior_ending_balance, 'USD')}</td><td>{formatValue(row.ending_balance, 'USD')}</td>
          <td>{formatValue(row.balance_change, 'USD')}</td>
        </tr>)}</tbody>
      </table></div>
    </>;
}
