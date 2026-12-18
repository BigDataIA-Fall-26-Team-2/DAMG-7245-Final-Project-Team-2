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
  assert.equal(citationSentence({ measure: 'late_balance', period: '2022-07', value: '14018770.88', unit: 'USD', status: 'reconciled' }),
    'In July 2022, loans more than 30 days late owed $14,018,770.88.');
  assert.equal(citationSentence({ measure: 'late_count', period: '2022-06', value: '1331', unit: 'loans', status: 'reconciled' }),
    'In June 2022, 1,331 loans were more than 30 days late.');
  assert.equal(citationSentence({ measure: 'late_count', period: '2022-06', value: null, unit: 'loans', status: 'reconciled' }), null);
});

import { correctionsFor, mergeServerMemo } from '../src/memo-helpers.js';

test('only a reconciled figure becomes a sentence', () => {
  const base = { measure: 'late_balance', period: '2022-07', value: '1000', unit: 'USD' };
  for (const status of ['held', 'not_reconciled', 'unverified_inputs', 'reported', undefined]) {
    assert.equal(citationSentence({ ...base, status }), null, String(status));
  }
  assert.equal(citationSentence({ ...base, status: 'reconciled' }), 'In July 2022, loans more than 30 days late owed $1,000.00.');
});

test('a correction needs the same trust, month and measure as the claim', () => {
  const claim = { evidence_ids: ['s2:1762278:2022-07:late_balance'] };
  const fig = (id, status = 'reconciled') => ({ id, measure: id.split(':')[3], period: id.split(':')[2], value: '5', unit: 'USD', status });
  assert.deepEqual(correctionsFor(claim, [fig('s2:1762278:2022-07:late_balance')]), ['In July 2022, loans more than 30 days late owed $5.00.']);
  assert.deepEqual(correctionsFor(claim, [fig('s1:1762278:2022-07:late_balance')]), []);
  assert.deepEqual(correctionsFor(claim, [fig('s2:1111111:2022-07:late_balance')]), []);
  assert.deepEqual(correctionsFor(claim, [fig('s2:1762278:2022-06:late_balance')]), []);
  assert.deepEqual(correctionsFor(claim, [fig('s2:1762278:2022-07:late_count')]), []);
  assert.deepEqual(correctionsFor(claim, [fig('s2:1762278:2022-07:late_balance', 'held')]), []);
  assert.deepEqual(correctionsFor({ evidence_ids: [] }, [fig('s2:1762278:2022-07:late_balance')]), []);
});

test('reopening the open memo shows each new comment exactly once, same revision and version', () => {
  const open = { id: 'A', version: 3, revision: 2, history: [{ role: 'Analyst', action: 'submit', note: '' }] };
  const comment = (note) => ({ role: 'Reviewer', action: 'comment', note, revision: 2 });
  const first = { ...open, history: [...open.history, comment('Name the month')] };
  let shown = mergeServerMemo(open, first);
  assert.deepEqual(reviewerComments(shown.history).map((e) => e.note), ['Name the month']);
  shown = mergeServerMemo(shown, first); // the same notification opened twice
  assert.equal(reviewerComments(shown.history).length, 1);
  const second = { ...first, history: [...first.history, comment('Attach the share')] };
  shown = mergeServerMemo(shown, second);
  assert.deepEqual(reviewerComments(shown.history).map((e) => e.note), ['Attach the share', 'Name the month']);
  assert.equal(shown.history.filter((e) => e.action === 'comment').length, 2);
  // An older copy never replaces newer work on screen; another memo always replaces it.
  assert.equal(mergeServerMemo({ ...open, version: 5 }, first).version, 5);
  assert.equal(mergeServerMemo(open, { id: 'B', version: 1, history: [] }).id, 'B');
});

test('a figure resolved by its pinned evidence ID shows its calculation under any selected trust', () => {
  const pinnedRow = { evidence_id: 'run-0:1762278:2022-07:late_count', measure: 'late_count', unit: 'loans', calculated_value: '1335', reported_value: '1335' };
  assert.deepEqual(citationCalculation(pinnedRow), ['Count of loans more than 30 days late that are still in the pool', 'Loan file 1,335 · Servicer report 1,335']);
});
