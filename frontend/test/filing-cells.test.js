import test from 'node:test';
import assert from 'node:assert/strict';
import { verifiedFilingCells } from '../src/filing-cells.js';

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
