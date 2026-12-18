import test from 'node:test';
import assert from 'node:assert/strict';
import { verifiedFilingBreakdown, verifiedFilingCells } from '../src/filing-cells.js';

function filing(tableRows, table = 0, start = 0) {
  let index = start;
  return tableRows.map((row) => ({
    table, tableRows, cells: row.map((text) => ({ text, index: index++ })),
  }));
}

const ally = [
  ['Delinquency', 'Total', 'Total Balance', 'Percent'],
  ['Stratification', 'Accounts', 'Delinquent'],
  ['31 - 60 days', '310', '5,495,343.75', '0.5616', '%'],
  ['61 - 90 days', '55', '991,933.41', '0.1014', '%'],
  ['91 - 120 days', '13', '254,698.19', '0.0260', '%'],
  ['> 120 days', '0', '0.00', '0.0000', '%'],
];
const figure = { line: 'delinquency rows 31-60, 61-90, 91-120 and > 120 days', unit: 'USD', value: '6741975.35000000' };

test('highlights precisely four Ally balance cells only when they sum to the cited value', () => {
  assert.deepEqual(verifiedFilingCells(filing(ally), figure), [9, 14, 19, 24]);
  assert.deepEqual(verifiedFilingCells(filing(ally), { ...figure, value: '6741975.36' }), []);
  assert.deepEqual(verifiedFilingCells(filing([...ally, ally[2]]), figure), []);
  assert.deepEqual(verifiedFilingCells([...filing(ally), ...filing(ally, 1, 100)], figure), []);
});

test('uses the ending balance column and does not highlight a repeated amount in the beginning column', () => {
  const rows = filing([
    ['Original Balance', 'Beginning Balance', 'Ending Balance'],
    ['Aggregate Receivables Principal Balance', '1,100.00', '978.00', '978.00'],
    ['Aggregate Amount Financed', '1,100.00', '978.00', '978.00'],
  ]);
  assert.deepEqual(verifiedFilingCells(rows, { kind: 'denominator', unit: 'USD', value: '978.00000000' }), [6]);
  assert.deepEqual(verifiedFilingCells(rows, { kind: 'denominator', unit: 'USD', value: '1100.00' }), []);
  assert.deepEqual(verifiedFilingCells(filing([['Unrelated', '978.00']]), { unit: 'USD', value: '978.00' }), []);
});

test('describes verified 378-loan report total using the exact highlighted bucket counts', () => {
  const rows = filing(ally);
  const count = { ...figure, unit: 'loans', value: '378' };
  assert.deepEqual(verifiedFilingBreakdown(rows, verifiedFilingCells(rows, count)), [
    { label: '31 - 60 days', value: '310' },
    { label: '61 - 90 days', value: '55' },
    { label: '91 - 120 days', value: '13' },
    { label: '> 120 days', value: '0' },
  ]);
  assert.deepEqual(verifiedFilingBreakdown(rows, verifiedFilingCells(rows, { ...count, value: '379' })), []);
});

for (const line of ['74e', '71e']) {
  test(`checks CarMax line ${line} against its four delinquency rows`, () => {
    const rows = filing([
      ['a. 31 to 60 days past due', '295', '$', '300.00'],
      ['b. 61 to 90 days past due', '62', '$', '60.00'],
      ['c. 91 to 120 days past due', '21', '$', '18.00'],
      ['d. 121 or more days past due', '0', '$', '0.00'],
      ['e. Total Past Due (sum a - d)', '378', '$', '378.00'],
    ]);
    const total = { line, unit: 'loans', value: '378' };
    assert.deepEqual(verifiedFilingBreakdown(rows, verifiedFilingCells(rows, total), total).map(({ value }) => value),
      ['295', '62', '21', '0']);
    rows[0].cells[1].text = '294';
    assert.deepEqual(verifiedFilingBreakdown(rows, verifiedFilingCells(rows, total), total), []);
  });
}
test('verifies a CarMax reported percentage only on a matching labelled row', () => {
  const rows = filing([['f. Delinquent Loans as a percentage of end of period Pool Balance', '5.9794', '%']]);
  assert.deepEqual(verifiedFilingCells(rows, { line: '71f', unit: 'percent', value: '5.97940000' }), [1]);
  assert.deepEqual(verifiedFilingCells(rows, { line: '71f', unit: 'percent', value: '5.9795' }), []);
});
