import assert from 'node:assert/strict';
import { test } from 'node:test';
import { citationCalculation, matchReviewers, reviewerComments } from '../src/memo-helpers.js';
import { splitNotification } from '../src/inbox-format.js';

const reviewers = [{ id: 'u1', name: 'Priya Shah' }, { id: 'u2', name: 'Sam Lee' }, { id: 'u3', name: 'Lee Park' }];

test('reviewer search matches names, skips the analyst and people already added', () => {
  assert.deepEqual(matchReviewers(reviewers, 'lee').map((r) => r.id), ['u2', 'u3']);
  assert.deepEqual(matchReviewers(reviewers, ' LEE ', ['u2']).map((r) => r.id), ['u3']);
  assert.deepEqual(matchReviewers(reviewers, '').map((r) => r.id), ['u1', 'u2', 'u3']);
  assert.deepEqual(matchReviewers(reviewers, 'nobody'), []);
});

test('a count or balance shows both inputs; a share shows its pool balance', () => {
  assert.deepEqual(citationCalculation({ measure: 'late_count', unit: 'loans', calculated_value: '1335', reported_value: '1335' }), [
    'Count of loans more than 30 days late that are still in the pool', 'Loan file 1,335 · Servicer report 1,335']);
  assert.deepEqual(citationCalculation({ measure: 'late_share_report_basis_pct', unit: 'percent', denominator: { value: '234449903.54' } }), [
    'Late balance ÷ ending pool balance × 100', 'Ending pool balance $234,449,903.54 (servicer report)']);
  assert.deepEqual(citationCalculation(undefined), []);
});

test('reviewer comments are reviewer notes only, newest first', () => {
  const history = [
    { role: 'Analyst', action: 'submit', note: '' },
    { role: 'Reviewer', action: 'comment', note: 'First' },
    { role: 'Reviewer', action: 'approve', note: '' },
    { role: 'Reviewer', action: 'return', note: 'Second' },
  ];
  assert.deepEqual(reviewerComments(history).map((e) => e.note), ['Second', 'First']);
});

test('a notification splits into the memo title and what happened', () => {
  assert.deepEqual(splitNotification('Q3 memo · Reviewer comment: name the month · please'),
    { title: 'Q3 memo', event: 'Reviewer comment: name the month · please' });
  assert.deepEqual(splitNotification(' · Approved'), { title: 'Untitled memo', event: 'Approved' });
  assert.deepEqual(splitNotification('Approved'), { title: 'Credit memo', event: 'Approved' });
});

import { citationSentence } from '../src/memo-helpers.js';

test('an attached figure becomes a sentence with its month and exact value', () => {
  assert.equal(citationSentence({ measure: 'late_balance', period: '2022-07', value: '14018770.88', unit: 'USD' }),
    'In July 2022, loans more than 30 days late owed $14,018,770.88.');
  assert.equal(citationSentence({ measure: 'late_count', period: '2022-06', value: '1331', unit: 'loans' }),
    'In June 2022, 1,331 loans were more than 30 days late.');
  assert.equal(citationSentence({ measure: 'late_count', period: '2022-06', value: null, unit: 'loans' }), null);
});
