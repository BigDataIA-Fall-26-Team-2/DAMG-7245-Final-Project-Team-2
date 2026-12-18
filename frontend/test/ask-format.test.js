import assert from 'node:assert/strict';
import test from 'node:test';
import { columnLabel, dashboardEvidenceId, displayAskCell, formatAskCell, plainWords, suggestedQuestion,
  visibleColumns } from '../src/ask-format.js';

test('Ask results format money, percent and loans by each row unit', () => {
  for (const [value, unit, expected] of [
    ['14433950.26000000', 'USD', '$14,433,950.26'],
    ['5.97940000', 'percent', '5.9794%'],
    ['1335.00000000', 'loans', '1,335'],
    ['-12.34000000', 'USD', '-$12.34'],
    ['0.00000000', 'USD', '$0.00'],
  ]) assert.equal(formatAskCell(value, 0, [value, unit], ['value', 'unit']), expected);
});

test('Ask results use measure or evidence identity when unit is omitted', () => {
  assert.equal(formatAskCell('1335', 0, ['1335', 'late_count'], ['value', 'measure']), '1,335');
  assert.equal(formatAskCell('5.9794', 0, ['5.9794', '1762278:2022-07:late_share'],
    ['value', 'evidence_id']), '5.9794%');
});

test('Ask formatting preserves identifiers and untyped query outputs', () => {
  assert.equal(formatAskCell('001762278', 0, ['001762278', 'USD'], ['cik', 'unit']), '001762278');
  assert.equal(formatAskCell('14.12345678', 0, ['14.12345678'], ['value']), '14.12345678');
  assert.equal(formatAskCell('3', 0, ['3', 'USD'], ['count', 'unit']), '3');
  assert.equal(formatAskCell(null, 0, [null, 'USD'], ['value', 'unit']), 'Unavailable');
  assert.equal(formatAskCell('not numeric', 0, ['not numeric', 'USD'], ['value', 'unit']), 'not numeric');
});

test('suggested question names late share and includes the selected context', () => {
  assert.equal(suggestedQuestion('CarMax 2019-1', '2022-07'),
    'What was the late share for CarMax 2019-1 in July 2022?');
});

test('joined or ambiguous results never borrow a dollar unit for a loan count', () => {
  assert.equal(formatAskCell('1335', 0, ['1335', 'late_balance', 'late_count'],
    ['value', 'measure', 'measure']), '1335');
  assert.equal(formatAskCell('1335', 0, ['1335', 'USD'], ['value', 'unit'],
    'SELECT c.value, b.unit FROM verified_measures c JOIN verified_measures b ON c.cik=b.cik'), '1335');
  assert.equal(formatAskCell('1335', 0, ['1335', 'late_count', 'x:late_balance'],
    ['value', 'measure', 'evidence_id']), '1335');
});

test('a column named after a measure is formatted only when the row confirms its unit (#80)', () => {
  assert.equal(formatAskCell('5.97940000', 0, ['5.97940000', 'percent'], ['late_share', 'unit']), '5.9794%');
  assert.equal(formatAskCell('5.97940000', 0, ['5.97940000', '1762278:2022-07:late_share'], ['late_share', 'evidence_id']), '5.9794%');
  assert.equal(formatAskCell('5.97940000', 0, ['5.97940000'], ['late_share']), '5.97940000', 'no unit is guessed from the name');
  assert.equal(formatAskCell('1335', 0, ['1335', 'USD'], ['late_count', 'unit']), '1335', 'units that disagree stay raw');
  assert.equal(formatAskCell('3', 0, ['3', 'percent'], ['late_share_change', 'unit']), '3', 'other aliases stay raw');
});

test('columns, months, measures and statuses read in words; the unit column goes once values are formatted', () => {
  assert.equal(columnLabel('report_month'), 'Month');
  assert.equal(columnLabel('late_share'), 'Late share · report basis');
  assert.equal(columnLabel('n_months'), 'n_months');
  assert.equal(displayAskCell('2022-07', 0, ['2022-07'], ['report_month']), 'July 2022');
  assert.equal(displayAskCell('late_count', 0, ['late_count'], ['measure']), 'Loans over 30 days late');
  assert.equal(displayAskCell('not_reconciled', 0, ['not_reconciled'], ['status']), 'Does not reconcile');
  assert.equal(displayAskCell('held', 0, ['held'], ['status']), 'Held');
  assert.equal(displayAskCell('toString', 0, ['toString'], ['status']), 'toString', 'only known statuses are renamed');
  assert.equal(displayAskCell('held', 0, ['held'], ['reason']), 'held', 'other columns keep their text');
  assert.deepEqual(visibleColumns({ columns: ['value', 'unit'], rows: [['1335', 'loans']] }), [0]);
  assert.deepEqual(visibleColumns({ columns: ['value', 'unit'], rows: [['x', 'loans']] }), [0, 1], 'unformatted value keeps its unit');
  assert.deepEqual(visibleColumns({ columns: ['n', 'unit'], rows: [['3', 'USD']] }), [0, 1]);
  assert.equal(dashboardEvidenceId('run', '1762278:2022-07:late_share'), 'run:1762278:2022-07:late_share_report_basis_pct');
  assert.equal(plainWords('late_balance / report end-of-period pool balance * 100'),
    'late balance / report end-of-period pool balance * 100');
  assert.equal(plainWords('late_count and late_share of late_balance'), 'number of late loans and late share of late balance');
});
