import assert from 'node:assert/strict';
import test from 'node:test';
import { monthComparison, monthIndex, priorMeasure } from '../src/month-review.js';

const prior = {
  trust_id: '123', period: '2025-12', measure: 'late_share_report_basis_pct',
  unit: 'percent', rules_version: 'v1', report_share_basis: 'end of period',
  status: 'reconciled', reported_value: '5.97940000',
};
const current = { ...prior, period: '2026-01', reported_value: '5.97900000' };

test('compares adjacent months across years in basis points using reported values', () => {
  const index = monthIndex([{ ...prior, trust_id: '456' }, prior, current]);
  assert.equal(priorMeasure(index, current), prior);
  assert.deepEqual(monthComparison(current, prior), { delta: '-0.040000' });
});

test('withholds changes across gaps, mixed measurement rules, and unreconciled figures', () => {
  assert.match(monthComparison(current, { ...prior, period: '2025-11' }).reason, /calendar month/);
  assert.match(monthComparison(current, { ...prior, report_share_basis: 'beginning of period' }).reason, /measurement rules/);
  assert.match(monthComparison(current, { ...prior, rules_version: 'other' }).reason, /measurement rules/);
  assert.match(monthComparison(current, { ...prior, status: 'reported' }).reason, /reconciled/);
  assert.match(monthComparison(current, { ...prior, reported_value: null }).reason, /value is missing/);
});
