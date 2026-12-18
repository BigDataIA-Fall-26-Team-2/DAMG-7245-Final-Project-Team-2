import assert from 'node:assert/strict';
import test from 'node:test';
import { evidenceAmount, loanFileBreakdown, findTrusts, formatValue, lateShareTrendValue, measuresCsv, reportBasisTrend } from '../src/evidence.js';

test('formats CarMax values at the precision used by the evidence API', () => {
  assert.equal(formatValue('14018770.88', 'USD'), '$14,018,770.88');
  assert.equal(formatValue('5.9790', 'percent'), '5.9790%');
  assert.equal(formatValue(null, 'USD'), 'Unavailable');
});

test('trend preserves gaps and never substitutes the loan-file basis', () => {
  const row = { period: '2022-07', measure: 'late_share_report_basis_pct' };
  const loanBasis = { period: '2022-06', measure: 'late_share_pct' };
  assert.deepEqual(reportBasisTrend(['2022-06', '2022-07'], [row, loanBasis]), [
    { period: '2022-06', row: undefined },
    { period: '2022-07', row },
  ]);
});

test('CSV preserves exact values, denominator provenance and evidence identifiers', () => {
  const csv = measuresCsv([{
    trust_id: '1762278', period: '2022-07', measure: 'late_share_pct', unit: 'percent',
    reported_value: '5.9794', calculated_value: '5.9790', status: 'unverified_inputs',
    denominator: { basis: 'loan_file_ending_balance', value: '234466608.75', reconciliation_status: 'not_reconciled' },
    evidence_id: 'carmax:1762278:2022-07:late_share_pct',
  }]);
  assert.match(csv, /"5.9794","5.9790","unverified_inputs"/);
  assert.match(csv, /"loan_file_ending_balance","234466608.75","not_reconciled","carmax:1762278:2022-07:late_share_pct"/);
});

test('trust suggestions match partial names and SEC IDs, with or without extra spaces', () => {
  const carmax = { name: 'CarMax Auto Owner Trust 2019-1', trust_id: '1762278' };
  const other = { name: 'Example Auto Trust', trust_id: '12345' };
  assert.deepEqual(findTrusts([carmax, other], '  car 2019 '), [carmax]);
  assert.deepEqual(findTrusts([carmax, other], '6227'), [carmax]);
  assert.deepEqual(findTrusts([carmax, other], 'unknown'), []);
});

test('AmeriCredit trend keeps the ending-balance calculation and leaves a zero-balance gap', () => {
  const row = { report_share_basis: 'beginning of period', status: 'no_comparable_evidence',
    calculated_value: '16.78162646', reported_value: '15.82', denominator: { value: '136934564' } };
  assert.equal(lateShareTrendValue(row, true), '16.78162646');
  assert.equal(lateShareTrendValue(row, false), null);
  assert.equal(lateShareTrendValue({ ...row, denominator: { value: '0' } }, true), null);
  assert.equal(lateShareTrendValue({ ...row, status: 'held' }, true), null);
  assert.equal(lateShareTrendValue({ ...row, status: 'reconciled' }, false), '16.78162646');
});

test('formats loan counts and dollar balances and selects the matching bucket field', () => {
  const late_groups = { '31-60': { loans: 295, balance: '54132.50' } };
  assert.equal(evidenceAmount('378', 'loans'), '378 loans');
  assert.equal(evidenceAmount('378', 'USD'), '$378.00');
  assert.equal(loanFileBreakdown({ measure: 'late_count', late_groups })[0].value, 295);
  assert.equal(loanFileBreakdown({ measure: 'late_balance', late_groups })[0].value, '54132.50');
  assert.deepEqual(loanFileBreakdown({ measure: 'late_count' }), []);
});
