import { verifiedFilingCells } from './filing-cells.js';
import React, { useEffect, useRef, useState } from 'react';
import { evidenceStatus, formatValue, lateShareTrendValue, measureLabel, monthLabel, readApi, reportBasisTrend } from './evidence.js';

function Badge({ row }) {
  return <span className={'badge ' + row.status}>{evidenceStatus(row)}</span>;
}

export function Trend({ periods, rows, selected, openEvidence }) {
  const [expanded, setExpanded] = useState(false);
  const differentBasis = rows.some((row) => row.report_share_basis === 'beginning of period');
  const trend = reportBasisTrend(periods, rows).map((entry) => ({
    ...entry, value: lateShareTrendValue(entry.row, differentBasis),
  }));
  const selectedIndex = trend.findIndex(({ period }) => period === selected);
  const windowStart = Math.max(0, Math.min((selectedIndex < 0 ? trend.length - 1 : selectedIndex) - 5, trend.length - 6));
  const visible = expanded ? trend : trend.slice(windowStart, windowStart + 6);
  const max = Math.max(1, ...trend.map(({ value }) => Number(value)));
  const gapReasons = visible.flatMap(({ row, value }) => value == null && row?.reason ? [row.reason] : []);
  const sharedReason = gapReasons.length > 1 && gapReasons.every((reason) => reason === gapReasons[0]) ? gapReasons[0] : null;
  const displayedCount = trend.filter(({ value }) => value != null).length;
  return (
    <section className={differentBasis ? "card trend-calculated" : "card"} aria-labelledby="trend-title">
      <h2 id="trend-title">{differentBasis ? 'Ending-balance share over time' : 'Late balance share over time'}</h2>
      {differentBasis ? <p className="trend-basis-note"><strong>Calculated ending-balance share</strong> · AmeriCredit’s filing uses the beginning balance and adds rounded bucket rates.</p>
        : <p className="muted">Reconciled share using the servicer’s reported ending pool balance.</p>}
      <p className="trend-coverage">{displayedCount} of {trend.length} reporting months {differentBasis ? 'calculated' : 'reconciled'}</p>
      {sharedReason && <p className="muted">{sharedReason}</p>}
      <div id="late-share-periods" className={'trend' + (expanded ? ' trend-expanded' : '')}
        tabIndex={expanded ? 0 : undefined} aria-label="Reporting months">
        {visible.map(({ period, row, value }) => (
          <div key={period} className={period === selected ? 'trend-row selected' : 'trend-row'}>
            <span>{monthLabel(period)}</span>
            {value != null ? <>
              <span className="bar-track" aria-hidden="true"><span className="bar" style={{ width: (Number(value) / max * 100) + '%' }} /></span>
              <button className="figure" aria-label={monthLabel(period) + ' late share ' + formatValue(value, row.unit)} onClick={(event) => openEvidence(row.evidence_id, event.currentTarget)}>{formatValue(value, row.unit)}</button>
            </> : <div className="gap">{row
              ? <><button className="figure" aria-label={monthLabel(period) + ' ' + evidenceStatus(row)} onClick={(event) => openEvidence(row.evidence_id, event.currentTarget)}>{evidenceStatus(row)}</button>
                {row.reason !== sharedReason && <p className="muted">{row.reason || 'This period has no reconciled percentage.'}</p>}</>
              : 'No filing data'}</div>}
          </div>
        ))}
        {!trend.length && <p>No reporting periods are available.</p>}
      </div>
      {trend.length > 6 && <button className="secondary trend-toggle" type="button" aria-expanded={expanded}
        aria-controls="late-share-periods" onClick={() => setExpanded(!expanded)}>
        {expanded ? 'Show fewer months' : 'Show all ' + trend.length + ' months'}
      </button>}
    </section>
  );
}

export function Measures({ rows, openEvidence }) {
  return (
    <section className="card" aria-labelledby="measures-title">
      <h2 id="measures-title">Monthly figures</h2>
      <p className="muted">Select a reported or calculated figure to see how it was checked.</p>
      {rows.length ? <div className="table-scroll"><table>
        <thead><tr><th scope="col">Measure</th><th scope="col">Reported</th><th scope="col">Calculated</th><th scope="col">Status</th></tr></thead>
        <tbody>{rows.map((row) => (
          <tr key={row.evidence_id}>
            <th scope="row">{measureLabel(row)}</th>
            {['reported', 'calculated'].map((kind) => {
              const value = formatValue(row[kind + '_value'], row.unit);
              return <td key={kind}><button className="figure" aria-label={kind + ' ' + measureLabel(row) + ' ' + value} onClick={(event) => openEvidence(row.evidence_id, event.currentTarget)}>{value}</button></td>;
            })}
            <td><Badge row={row} />{row.reason && row.status !== 'reconciled' && <p className="muted measure-reason">{row.reason}</p>}</td>
          </tr>
        ))}</tbody>
      </table></div> : <p>No figures are available for this month.</p>}
    </section>
  );
}


function reportUrl(source) {
  if (!source) return undefined;
  const url = new URL(source.url);
  return url.protocol === 'https:' && ['www.sec.gov', 'sec.gov', 'data.sec.gov'].includes(url.hostname)
    ? url.href : undefined;
}

function FilingFrame({ source, figure, getToken }) {
  const [archived, setArchived] = useState(null);
  const [verified, setVerified] = useState(false);
  const url = reportUrl(source);
  const isReport = source.kind === 'servicer_report';
  useEffect(() => {
    if (!isReport) return;
    const controller = new AbortController();
    readApi('/evidence/' + encodeURIComponent(figure.id) + '/report-preview', controller.signal, getToken, undefined, 'text')
      .then((html) => {
        if (controller.signal.aborted) return;
        const doc = new DOMParser().parseFromString(html, 'text/html');
        doc.querySelectorAll('base, meta[http-equiv], script, iframe, object, embed').forEach((node) => node.remove());
        const policy = doc.createElement('meta');
        policy.httpEquiv = 'Content-Security-Policy';
        policy.content = "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'";
        const style = doc.createElement('style');
        style.textContent = '.source-figure{background:#ffe782!important;outline:3px solid #9b5300;outline-offset:-2px}.source-figure *{color:#181200!important;font-weight:bold!important}';
        doc.head.prepend(policy, style);
        const cells = [];
        const tables = new Map();
        const rows = [...doc.querySelectorAll('tr')].map((row) => {
          const table = row.closest('table');
          const textCells = [...row.cells].map((cell) => ({
            index: cells.push(cell) - 1, text: cell.textContent.replace(/\s+/g, ' ').trim(),
          })).filter(({ text }) => text);
          if (!tables.has(table)) tables.set(table, []);
          const tableRows = tables.get(table);
          if (textCells.length) tableRows.push(textCells.map(({ text }) => text));
          return { table, tableRows, cells: textCells };
        });
        const highlights = verifiedFilingCells(rows, {
          line: source.line, kind: figure.kind, unit: figure.unit, value: figure.value,
        });
        highlights.forEach((index) => cells[index].classList.add('source-figure'));
        setVerified(highlights.length > 0);
        setArchived('<!doctype html>' + doc.documentElement.outerHTML);
      })
      .catch(() => { if (!controller.signal.aborted) setArchived(false); });
    return () => controller.abort();
  }, [isReport, figure, getToken, source.line]);

  const frame = useRef(null);
  function focusSource() {
    if (!archived) return;
    const cell = frame.current?.contentDocument?.querySelector('.source-figure');
    cell?.scrollIntoView({ block: 'center', inline: 'center' });
  }

  return <section className="trace-preview" aria-label="Filing preview">
    <div className="trace-preview-head"><strong>{formatValue(figure.value, figure.unit)} in {source.kind === 'loan_file' ? 'loan-level filing' : 'SEC servicer report'}</strong>
      {url && <a href={url} target="_blank" rel="noreferrer">Open original</a>}</div>
    {source.line && <p className="muted">{source.line.startsWith('line ') ? source.line : 'Line ' + source.line}</p>}
    {archived && !verified && <p className="muted">The full filing is available. Cell highlighting is not available for this report layout yet.</p>}
    {isReport && archived === null ? <p role="status">Loading filing…</p> : archived
      ? <iframe ref={frame} sandbox="allow-same-origin" onLoad={focusSource} title="Archived SEC filing" srcDoc={archived} />
      : <p className="muted">{isReport ? 'The filing preview is unavailable right now. Use Open original to view the full report on SEC EDGAR.' :
          'Use Open original to view the loan-level XML on SEC EDGAR.'}</p>}
  </section>;
}

export function EvidencePanel({ request, close, getToken }) {
  const dialog = useRef(null);
  const detail = request?.data;
  const [numerator, setNumerator] = useState(null);
  const [preview, setPreview] = useState(null);
  const numeratorId = detail?.denominator ? detail.input_evidence_ids.find((id) => id.endsWith(':late_balance')) : null;

  useEffect(() => { dialog.current.showModal(); }, []);
  useEffect(() => {
    if (!numeratorId) return;
    const controller = new AbortController();
    readApi('/evidence/' + encodeURIComponent(numeratorId), controller.signal, getToken)
      .then((data) => { if (!controller.signal.aborted) setNumerator({ id: numeratorId, data }); })
      .catch(() => { if (!controller.signal.aborted) setNumerator({ id: numeratorId, data: null }); });
    return () => controller.abort();
  }, [numeratorId, getToken]);

  const numeratorRecord = numerator?.id === numeratorId ? numerator.data : undefined;
  const preferredSource = (record, kind) => record?.sources.find((source) => source.kind === kind);
  const result = detail ? formatValue(detail.calculated_value, detail.unit) : '';
  const baseFigure = detail && { id: detail.evidence_id, value: detail.reported_value, unit: detail.unit };

  function show(source, figure, input) {
    if (source) setPreview({ source, figure, input });
  }

  return <dialog ref={dialog} className="evidence evidence-with-source" aria-labelledby="evidence-title" onClose={close}>
    <div className="drawer-head">
      <div><h2 id="evidence-title">{detail ? measureLabel(detail) : 'Figure details'}</h2>
        {detail && <p className="muted">{monthLabel(detail.period)}</p>}</div>
      <button type="button" className="close" aria-label="Close evidence" onClick={() => dialog.current.close()}>×</button>
    </div>
    {!request && <p role="status">Loading evidence…</p>}
    {request?.error && <p role="alert">{request.error.message}</p>}
    {detail && <div className="trace-layout">
      <section aria-label="Figure and inputs">
        <p className="trace-result">{result}</p>
        {detail.status !== 'reconciled' && detail.reported_value != null && <p className="muted">Reported {formatValue(detail.reported_value, detail.unit)}</p>}
        {detail.status !== 'reconciled' && <><Badge row={detail} /><p className="muted">{detail.reason}</p></>}
        {detail.denominator ? <div className="trace-inputs">
          <div><span>Late loan balance</span>
            <button type="button" className="figure trace-figure" aria-pressed={preview?.input === 'numerator'} disabled={!numeratorRecord} onClick={() => {
              const matched = numeratorRecord.status === 'reconciled';
              show(preferredSource(numeratorRecord, matched ? 'servicer_report' : 'loan_file'), {
                id: numeratorRecord.evidence_id, value: matched ? numeratorRecord.reported_value : numeratorRecord.calculated_value, unit: 'USD',
              }, 'numerator');
            }}>{numeratorRecord ? formatValue(numeratorRecord.calculated_value, 'USD') : numeratorRecord === null ? 'Unavailable' : 'Loading…'}</button>
            {numeratorRecord?.status === 'reconciled' && <small>Loan-file sum matched to the report</small>}
            {reportUrl(preferredSource(numeratorRecord, 'loan_file')) && <a className="trace-origin" target="_blank" rel="noreferrer"
              href={reportUrl(preferredSource(numeratorRecord, 'loan_file'))}>Loan-level XML</a>}
          </div>
          <span className="trace-operator" aria-label="divided by">÷</span>
          <div><span>Ending pool balance</span>
            <button type="button" className="figure trace-figure" aria-pressed={preview?.input === 'denominator'} disabled={!detail.denominator.source} onClick={() => show(detail.denominator.source, {
              ...baseFigure, value: detail.denominator.value, unit: 'USD', kind: 'denominator',
            }, 'denominator')}>{formatValue(detail.denominator.value, 'USD')}</button>
          </div>
          <span className="trace-operator">× 100</span>
        </div> : <div className="trace-inputs">
          <button type="button" className="figure trace-figure" aria-pressed={preview?.input === 'reported'} disabled={!preferredSource(detail, 'servicer_report')}
            onClick={() => show(preferredSource(detail, 'servicer_report'), baseFigure, 'reported')}>Reported figure</button>
          {reportUrl(preferredSource(detail, 'loan_file')) && <a className="trace-origin" target="_blank" rel="noreferrer"
            href={reportUrl(preferredSource(detail, 'loan_file'))}>Loan-level XML</a>}
        </div>}
      </section>
      {preview ? <FilingFrame key={preview.input + ':' + preview.source.url + ':' + preview.figure.id} {...preview} getToken={getToken} />
        : <div className="trace-preview trace-placeholder">Click one of the input amounts to open its filing here.</div>}
    </div>}
  </dialog>;
}
