import React, { useState } from 'react';
import { FilingCheckButton } from './filing-updates.jsx';
import { formatValue, monthLabel, names, statuses } from './evidence.js';
import { monthComparison, monthIndex, previousMonth, priorMeasure } from './month-review.js';

function displayChange(delta, unit) {
  const value = Number(delta);
  const sign = value === 0 ? '' : value > 0 ? '+' : '−';
  return sign + (unit === 'percent'
    ? new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 }).format(Math.abs(value)) + ' bp'
    : formatValue(Math.abs(value), unit));
}

export function MonthReview({ period, periods, rows, openEvidence }) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState(period);
  const earlier = periods.filter((month) => month < to);
  const adjacent = previousMonth(to);
  const baseline = earlier.includes(from) ? from : earlier.at(-1) ?? adjacent;
  const monthControl = (label, value, choices, onChange) =>
    <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>
      {choices.map((month) => <option key={month} value={month}>{monthLabel(month)}</option>)}
    </select>;
  const index = monthIndex(rows);
  const current = rows.filter((row) => row.period === to);
  const share = current.find((row) => row.measure === 'late_share_report_basis_pct');
  const balance = current.find((row) => row.measure === 'late_balance');
  const shareChange = share && monthComparison(share, priorMeasure(index, share, baseline), baseline);
  const balanceChange = balance && monthComparison(balance, priorMeasure(index, balance, baseline), baseline);
  const shareDelta = shareChange?.delta;
  const balanceDelta = balanceChange?.delta;
  const poolBefore = share && priorMeasure(index, share, baseline)?.denominator?.value;
  const poolAfter = share?.denominator?.value;
  const explainPool = Number(shareDelta) > 0 && Number(balanceDelta) < 0 && poolBefore != null && poolAfter != null
    && Number(poolAfter) < Number(poolBefore) && share?.report_share_basis === 'end of period';
  let summary = 'A change in late share is unavailable for these months.';
  if (shareDelta != null) {
    summary = Number(shareDelta) === 0
      ? 'The reported late balance share was unchanged.'
      : 'The reported late balance share ' + (Number(shareDelta) > 0 ? 'rose ' : 'fell ') +
        displayChange(String(Math.abs(Number(shareDelta))), 'percent').replace(/^\+/, '') + ' from ' + monthLabel(baseline) + ' to ' + monthLabel(to) + '.';
  }

  return <section className="card month-review" aria-labelledby="month-review-title">
    <h2 id="month-review-title">What changed this month</h2>
    <p className="month-review-summary">{summary}</p>
    {explainPool && <p className="muted">The late balance fell, but the ending pool shrank from {formatValue(poolBefore, 'USD')} to {formatValue(poolAfter, 'USD')}. A smaller pool can raise the late share even when fewer dollars are late.</p>}
    <div className="table-scroll"><table>
      <thead><tr><th scope="col">Reported measure</th><th scope="col">{earlier.length ? monthControl('Compare from month', baseline, earlier, setFrom) : monthLabel(baseline)}</th>
        <th scope="col">{monthControl('Compare to month', to, periods, setTo)}</th><th scope="col">Change</th></tr></thead>
      <tbody>{current.map((row) => {
        const prior = priorMeasure(index, row, baseline);
        const comparison = monthComparison(row, prior, baseline);
        function cell(record) {
          if (!record) return 'Unavailable';
          return <><button className="figure" aria-label={monthLabel(record.period) + ' ' + names[record.measure] + ' evidence'}
            onClick={(event) => openEvidence(record.evidence_id, event.currentTarget)}>{formatValue(record.reported_value, record.unit)}</button>
            {record.status !== 'reconciled' && <small className="muted month-review-status">{statuses[record.status]}</small>}</>;
        }
        return <tr key={row.evidence_id}><th scope="row">{names[row.measure]}</th><td>{cell(prior)}</td><td>{cell(row)}</td>
          <td>{comparison.delta != null ? <strong>{displayChange(comparison.delta, row.unit)}</strong>
            : <span className="muted">{comparison.reason}</span>}</td></tr>;
      })}</tbody>
    </table></div>
    <p className="muted">One basis point (bp) is 0.01 percentage points.</p>
  </section>;
}

export function DataStatus({ payload, freshness, getToken, isAnalyst, checkAvailable }) {
  return <div className="dashboard-data-status">
    <span className={'freshness ' + freshness.status}>
      {{ snapshot: 'Saved notebook snapshot', stale: 'Stale data', fresh: 'Current data' }[freshness.status]}
    </span>
    <SnapshotDetails payload={payload} freshness={freshness} getToken={getToken} isAnalyst={isAnalyst} checkAvailable={checkAvailable} />
  </div>;
}

function SnapshotDetails({ payload, freshness, getToken, isAnalyst, checkAvailable }) {
  function timestamp(iso) {
    if (!iso) return 'Unavailable';
    const date = new Date(iso);
    const label = new Intl.DateTimeFormat(undefined, {
      year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
    }).format(date);
    return <time dateTime={iso}>{label}</time>;
  }
  return <details className="data-status">
    <summary className="secondary">Data status</summary>
    <div className="data-status-panel">
      <div className="data-status-heading">
        <p>Data through <strong>{monthLabel(freshness.latest_period)}</strong></p>
        {isAnalyst && <FilingCheckButton getToken={getToken} available={checkAvailable} />}
      </div>
      <dl>
        <div><dt>Evidence uploaded</dt><dd>{timestamp(payload.published_at)}</dd></div>
        <div><dt>Validated</dt><dd>{timestamp(freshness.checked_at)}</dd></div>
        {freshness.sec_confirmed_at &&
          <div><dt>Checked against SEC</dt><dd>{timestamp(freshness.sec_confirmed_at)}</dd></div>}
        <div><dt>Loaded by API</dt><dd>{timestamp(payload.loaded_at)}</dd></div>
      </dl>
    </div>
  </details>;
}
