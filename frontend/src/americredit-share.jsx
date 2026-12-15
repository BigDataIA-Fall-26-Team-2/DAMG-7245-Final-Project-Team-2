import React, { useEffect, useState } from 'react';
import { formatValue, monthLabel, readApi } from './evidence.js';

const percent = (value) => value === null ? 'Unavailable' : value + '%';

export function AmeriCreditShare({ cik, period, getToken }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [opened, setOpened] = useState(false);
  useEffect(() => {
    if (!opened) return;
    const request = new AbortController();
    readApi('/trusts/' + encodeURIComponent(cik) + '/americredit-report-share?period=' +
      encodeURIComponent(period), request.signal, getToken).then(
      (data) => { if (!request.signal.aborted) setResult(data); },
      (failure) => { if (!request.signal.aborted) setError(failure.message); }
    );
    return () => request.abort();
  }, [cik, period, getToken, attempt, opened]);

  return <details className="card" onToggle={(event) => setOpened(event.currentTarget.open || opened)}>
    <summary>AmeriCredit filing calculation</summary>
    <p className="muted">{monthLabel(period)}. AmeriCredit uses the beginning pool balance and adds the rounded percentages for its three delinquency buckets.</p>
    {opened && !result && !error && <p role="status">Checking the SEC filing…</p>}
    {error && <><p role="alert">{error}</p><button type="button" className="secondary" onClick={() => {
      setError(null);
      setAttempt(attempt + 1);
    }}>Retry filing check</button></>}
    {result && <>
      <dl className="trace-values">
        <div><dt>Report basis · beginning balance</dt><dd>{percent(result.calculated_pct)}</dd></div>
        <div><dt>Our calculation · ending balance</dt><dd>
          {Number(result.ending_balance) === 0 ? 'Undefined' : formatValue(result.ending_share, 'percent')}
        </dd></div>
      </dl>
      <p><strong>{result.status === 'matched_filing' ? 'Matches the filing’s own calculation' :
        result.status === 'does_not_match' ? 'Recalculation differs from the filing' : 'Recalculation unavailable'}</strong>
        {' · '}Printed total {percent(result.reported_pct)}, line {result.reported_line}.</p>
      <p className="muted">The report-basis check uses figures inside the servicer report. The ending-balance share uses the loan-file late balance.</p>
      {Number(result.ending_balance) === 0
        ? <p>The ending-balance percentage is undefined because the ending pool balance is $0. {result.ending_reason} The report-basis calculation uses the beginning balance shown above.</p>
        : <p className="muted">Ending pool balance {formatValue(result.ending_balance, 'USD')}.</p>}
      <details>
        <summary>See the filing calculation</summary>
        <p>Beginning pool balance {formatValue(result.beginning_balance, 'USD')} on line {result.beginning_line}.</p>
        <div className="table-scroll"><table>
          <thead><tr><th scope="col">Days late</th><th scope="col">Reported balance</th><th scope="col">Printed percentage</th><th scope="col">Recalculated</th></tr></thead>
          <tbody>{result.buckets.map((bucket) => <tr key={bucket.line}>
            <th scope="row">{bucket.label} · Line {bucket.line}</th><td>{formatValue(bucket.balance, 'USD')}</td>
            <td>{percent(bucket.reported_pct)}</td><td>{percent(bucket.calculated_pct ?? null)}</td>
          </tr>)}</tbody>
        </table></div>
      </details>
      <p><a href={result.source.url} target="_blank" rel="noreferrer">Open SEC servicer report</a></p>
    </>}
  </details>;
}
