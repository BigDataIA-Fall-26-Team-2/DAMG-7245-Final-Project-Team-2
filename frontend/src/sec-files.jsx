import React, { useEffect, useMemo, useState } from 'react';
import { monthLabel, readApi, saveDownload } from './evidence.js';
import { calendarRows, downloadName, fileSize, filingIndexUrl, filterTrusts, MONTH_LABELS } from './sec-files.js';

const statusLabels = { active: 'Still filing', finished: 'Finished' };

function useRead(path, getToken) {
  const [state, setState] = useState(null);
  useEffect(() => {
    if (!path) return undefined;
    const controller = new AbortController();
    setState(null);
    readApi(path, controller.signal, getToken).then(
      (data) => { if (!controller.signal.aborted) setState({ data }); },
      (error) => { if (!controller.signal.aborted) setState({ error }); },
    );
    return () => controller.abort();
  }, [path, getToken]);
  return state;
}

export function SecFiles({ getToken }) {
  const trustsRequest = useRead('/sec-files/trusts', getToken);
  const trusts = trustsRequest?.data ?? [];
  const [filters, setFilters] = useState({ lender: '', year: '', status: '', filingIn: '', query: '' });
  const [cik, setCik] = useState('');
  const shown = useMemo(() => filterTrusts(trusts, filters), [trusts, filters]);
  const lenders = useMemo(() => [...new Set(trusts.map((t) => t.lender))].sort(), [trusts]);
  const years = useMemo(() => [...new Set(trusts.map((t) => t.year).filter(Boolean))].sort(), [trusts]);
  const trust = trusts.find((t) => t.cik === cik);
  const update = (key) => (event) => setFilters((current) => ({ ...current, [key]: event.target.value }));

  return <>
    <header className="page-header">
      <div><p className="eyebrow">SEC filings</p><h1>Download any month</h1>
        <p>Pick any car-loan trust that files loan-level data with the SEC, choose a month on the calendar and download that month's loan file exactly as filed.</p></div>
    </header>
    {trustsRequest?.error && <p role="alert">{trustsRequest.error.message}</p>}
    {!trustsRequest && <p role="status">Loading trusts…</p>}
    {trustsRequest?.data && <>
      <section className="filters" aria-label="Trust filters">
        <label>Lender<select value={filters.lender} onChange={update('lender')}>
          <option value="">All lenders</option>{lenders.map((name) => <option key={name}>{name}</option>)}
        </select></label>
        <label>Deal year<select value={filters.year} onChange={update('year')}>
          <option value="">All years</option>{years.map((year) => <option key={year}>{year}</option>)}
        </select></label>
        <label>Status<select value={filters.status} onChange={update('status')}>
          <option value="">Any</option>{Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label>Filing in month<input type="month" value={filters.filingIn} onChange={update('filingIn')} /></label>
        <label>Name or SEC ID<input type="search" value={filters.query} onChange={update('query')} placeholder="CarMax 2019-1" /></label>
      </section>
      <section className="card sec-trusts" aria-labelledby="sec-trusts-title">
        <h2 id="sec-trusts-title">Trusts</h2>
        <p className="muted">{shown.length} of {trusts.length} trusts. The list comes from an SEC search on 2 December 2026.</p>
        <label className="sec-trust-list">Trust<select size={8} value={cik} onChange={(event) => setCik(event.target.value)}>
          {shown.map((t) => <option key={t.cik} value={t.cik}>
            {t.name} · {t.filings} loan filings · {statusLabels[t.status] ?? t.status}
          </option>)}
        </select></label>
      </section>
      {trust && <TrustCalendar key={trust.cik} trust={trust} getToken={getToken} />}
    </>}
  </>;
}

function TrustCalendar({ trust, getToken }) {
  const monthsRequest = useRead('/sec-files/trusts/' + encodeURIComponent(trust.cik) + '/months', getToken);
  const [filedFrom, setFiledFrom] = useState('');
  const [filedTo, setFiledTo] = useState('');
  const [period, setPeriod] = useState('');
  const rows = useMemo(() => calendarRows(monthsRequest?.data?.months ?? [], filedFrom, filedTo),
    [monthsRequest, filedFrom, filedTo]);
  const selected = rows.flatMap((row) => row.cells).find((cell) => cell.period === period && cell.filings.length);

  return <section className="card" aria-labelledby="sec-calendar-title">
    <h2 id="sec-calendar-title">{trust.name}</h2>
    {monthsRequest?.error && <p role="alert">{monthsRequest.error.message}</p>}
    {!monthsRequest && <p role="status">Reading this trust's filings from SEC…</p>}
    {monthsRequest?.data && <>
      <p className="muted">Each month is the collection month the loan file covers. Months without a loan filing are grey; a C marks a month with a corrected filing.</p>
      <div className="filters sec-filed-range">
        <label>Filed from<input type="date" value={filedFrom} onChange={(event) => setFiledFrom(event.target.value)} /></label>
        <label>Filed to<input type="date" value={filedTo} onChange={(event) => setFiledTo(event.target.value)} /></label>
      </div>
      {!rows.length && <p>SEC lists no loan filings for this trust.</p>}
      <div className="table-scroll"><table className="sec-calendar">
        <thead><tr><th scope="col">Year</th>{MONTH_LABELS.map((label) => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row.year}><th scope="row">{row.year}</th>{row.cells.map((cell) => <td key={cell.period}>
          {cell.filings.length ? <button type="button" aria-pressed={cell.period === period}
            aria-label={monthLabel(cell.period) + (cell.corrected ? ', corrected filing' : '')}
            className={'sec-month' + (cell.period === period ? ' selected' : '')} onClick={() => setPeriod(cell.period)}>
            {cell.label}{cell.corrected && <sup>C</sup>}
          </button> : <span className={'sec-month empty' + (cell.listed ? ' outside' : '')}
            title={cell.listed ? 'Filed outside the chosen dates' : 'No loan filing'}>{cell.label}</span>}
        </td>)}</tr>)}</tbody>
      </table></div>
      {selected && <MonthFiles key={selected.period} trust={trust} cell={selected} getToken={getToken} />}
    </>}
  </section>;
}

function MonthFiles({ trust, cell, getToken }) {
  return <div className="sec-month-files" aria-live="polite">
    <h3>{monthLabel(cell.period)}</h3>
    {cell.filings.map((filing) => <FilingFile key={filing.accession} trust={trust} filing={filing} getToken={getToken} />)}
  </div>;
}

function FilingFile({ trust, filing, getToken }) {
  const path = '/sec-files/trusts/' + encodeURIComponent(trust.cik) + '/filings/' + encodeURIComponent(filing.accession);
  const details = useRead(path, getToken);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const name = downloadName(trust, filing, details?.data);

  async function download() {
    setBusy(true);
    setError('');
    try {
      saveDownload(await readApi(path + '/xml', undefined, getToken, undefined, 'blob'), name);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <FilingFileCard trust={trust} filing={filing} details={details} name={name} busy={busy} error={error}
    onDownload={download} />;
}

// One filing of the month: its loan file, where SEC keeps it, and the Download button (off when name is null).
export function FilingFileCard({ trust, filing, details, name, busy, error, onDownload }) {
  const file = details?.data;
  const borrowed = file?.source_accession && file.source_accession !== filing.accession;
  return <div className="sec-filing">
    <p><strong>{filing.form.endsWith('/A') ? 'Correction' : 'Loan file'}</strong> · {filing.form} filed {filing.filed}
      {file?.file_name && <> · {file.file_name} · {fileSize(file.size_bytes)}</>}</p>
    {borrowed && <p className="muted">SEC keeps this month's loan file in the {file.source_form} filing {file.source_accession}{' '}
      (<a href={filingIndexUrl(trust.cik, file.source_accession)} target="_blank" rel="noreferrer">open it</a>).</p>}
    {file?.note && <p>{file.note}</p>}
    {details?.error && <p role="alert">{details.error.message}</p>}
    <div className="export-actions">
      <button type="button" className="primary" disabled={busy || !name} onClick={onDownload}>
        {busy ? 'Downloading from SEC…' : 'Download XML'}
      </button>
      <a href={filingIndexUrl(trust.cik, filing.accession)} target="_blank" rel="noreferrer">Open SEC filing</a>
    </div>
    {busy && <p role="status">Downloading {file?.size_bytes != null ? fileSize(file.size_bytes) : 'the file'} from SEC. Large months can take a minute.</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
