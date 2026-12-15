import assert from 'node:assert/strict';
import test from 'node:test';
import { formatAskCell, suggestedQuestion } from '../src/ask-format.js';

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
