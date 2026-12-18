import { findTrusts } from './evidence.js';

export const MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// "Filing in month" uses the trust's first and last loan-file filing dates from the SEC trust search.
export function filterTrusts(trusts, { lender, year, status, filingIn, query }) {
  const kept = trusts.filter((trust) => (!lender || trust.lender === lender)
    && (!year || trust.year === Number(year))
    && (!status || trust.status === status)
    && (!filingIn || (trust.first_filed.slice(0, 7) <= filingIn && filingIn <= trust.last_filed.slice(0, 7))));
  return findTrusts(kept.map((trust) => ({ ...trust, trust_id: trust.cik })), query);
}

// One row per year with twelve months. A month opens when SEC lists a loan filing for it and, when a
// "filed between" range is set, one of its filings was filed inside the range.
export function calendarRows(months, filedFrom, filedTo) {
  if (!months.length) return [];
  const byPeriod = new Map(months.map((month) => [month.period, month]));
  const rows = [];
  for (let year = Number(months[0].period.slice(0, 4)); year <= Number(months.at(-1).period.slice(0, 4)); year += 1) {
    rows.push({ year, cells: MONTH_LABELS.map((label, index) => {
      const period = year + '-' + String(index + 1).padStart(2, '0');
      const listed = byPeriod.get(period);
      const filings = listed?.filings.filter((filing) => (!filedFrom || filing.filed >= filedFrom)
        && (!filedTo || filing.filed <= filedTo)) ?? [];
      return { period, label, listed: Boolean(listed), filings, corrected: filings.some((f) => f.form.endsWith('/A')) };
    }) });
  }
  return rows;
}

export function fileSize(bytes) {
  if (bytes == null) return 'size not listed by SEC';
  return bytes >= 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : (bytes / 1e6).toFixed(1) + ' MB';
}

// The name the Download button saves under, or null when nothing may be saved: no loan file, or a correction whose
// XML is not its own (another file of the same month is not the correction, so it is never named "corrected").
export function downloadName(trust, filing, file) {
  const corrected = filing.form.endsWith('/A');
  if (!file?.file_name || (corrected && file.source_accession !== filing.accession)) return null;
  const label = [trust.lender, trust.deal ?? trust.cik, filing.period, corrected ? 'corrected' : ''].filter(Boolean).join(' ');
  return label.replace(/[^A-Za-z0-9.-]+/g, '-') + '.xml';
}

export function filingIndexUrl(cik, accession) {
  return 'https://www.sec.gov/Archives/edgar/data/' + Number(cik) + '/' + accession.replaceAll('-', '') + '/'
    + accession + '-index.htm';
}
