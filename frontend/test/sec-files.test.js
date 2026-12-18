import assert from 'node:assert/strict';
import test from 'node:test';
import { calendarRows, downloadName, fileSize, filingIndexUrl, filterTrusts } from '../src/sec-files.js';

const trusts = [
  { cik: '1784564', name: 'AmeriCredit Automobile Receivables Trust 2019-3', lender: 'AmeriCredit', deal: '2019-3',
    year: 2019, status: 'finished', first_filed: '2019-09-03', last_filed: '2024-04-23' },
  { cik: '1762278', name: 'CarMax Auto Owner Trust 2019-1', lender: 'CarMax', deal: '2019-1', year: 2019,
    status: 'finished', first_filed: '2019-02-01', last_filed: '2023-03-15' },
  { cik: '2001234', name: 'CarMax Auto Owner Trust 2025-2', lender: 'CarMax', deal: '2025-2', year: 2025,
    status: 'active', first_filed: '2025-05-01', last_filed: '2026-11-15' },
];
const none = { lender: '', year: '', status: '', filingIn: '', query: '' };
const ciks = (filters) => filterTrusts(trusts, { ...none, ...filters }).map((t) => t.cik);

test('trust filters combine lender, deal year, status, filing month and name or SEC ID', () => {
  assert.deepEqual(ciks({}), ['1784564', '1762278', '2001234']);
  assert.deepEqual(ciks({ lender: 'CarMax' }), ['1762278', '2001234']);
  assert.deepEqual(ciks({ lender: 'CarMax', year: '2019' }), ['1762278']);
  assert.deepEqual(ciks({ status: 'active' }), ['2001234']);
  assert.deepEqual(ciks({ filingIn: '2024-04' }), ['1784564']);
  assert.deepEqual(ciks({ filingIn: '2019-02' }), ['1762278']);
  assert.deepEqual(ciks({ query: 'carmax 2025' }), ['2001234']);
  assert.deepEqual(ciks({ query: '1784564' }), ['1784564']);
});

const months = [
  { period: '2023-11', filings: [{ accession: 'a', form: 'ABS-EE', filed: '2023-12-20' }] },
  { period: '2024-03', filings: [{ accession: 'b', form: 'ABS-EE', filed: '2024-04-23' },
    { accession: 'c', form: 'ABS-EE/A', filed: '2024-05-02' }] },
];

test('the calendar has every month of every year, open only where SEC lists a loan filing', () => {
  const rows = calendarRows(months, '', '');
  assert.deepEqual(rows.map((row) => row.year), [2023, 2024]);
  assert.equal(rows[0].cells.length, 12);
  const cell = (period) => rows.flatMap((row) => row.cells).find((c) => c.period === period);
  assert.equal(cell('2023-11').filings.length, 1);
  assert.equal(cell('2023-12').listed, false);
  assert.deepEqual(cell('2024-03').filings.map((f) => f.accession), ['b', 'c']);
  assert.equal(cell('2024-03').corrected, true);
  assert.deepEqual(calendarRows([], '', ''), []);
});

test('a filed-between range keeps a listed month visible but closes it when nothing was filed inside', () => {
  const cells = calendarRows(months, '2024-04-01', '2024-04-30').flatMap((row) => row.cells);
  const november = cells.find((c) => c.period === '2023-11');
  assert.equal(november.listed, true);
  assert.equal(november.filings.length, 0);
  const march = cells.find((c) => c.period === '2024-03');
  assert.deepEqual(march.filings.map((f) => f.accession), ['b']);
  assert.equal(march.corrected, false);
});

test('file sizes, download names and the SEC filing link', () => {
  assert.equal(fileSize(43333214), '43.3 MB');
  assert.equal(fileSize(1250000000), '1.25 GB');
  assert.equal(fileSize(null), 'size not listed by SEC');
  assert.equal(downloadName(trusts[0], { period: '2024-03', form: 'ABS-EE' }), 'AmeriCredit-2019-3-2024-03.xml');
  assert.equal(downloadName(trusts[0], { period: '2024-03', form: 'ABS-EE/A' }), 'AmeriCredit-2019-3-2024-03-corrected.xml');
  assert.equal(filingIndexUrl('0001784564', '0001784564-24-000017'),
    'https://www.sec.gov/Archives/edgar/data/1784564/000178456424000017/0001784564-24-000017-index.htm');
});
