import assert from 'node:assert/strict';
import test from 'node:test';
import { currentResponse } from '../src/evidence.js';

test('a same-month amendment invalidates evidence and the measures that mount the loan preview', () => {
  for (const path of ['/trusts/1762278/measures', '/evidence/1762278%3A2022-07%3Alate_balance']) {
    const original = { path, revision: 'A', data: { balance: 100 } };
    assert.equal(currentResponse(original, path, 'A').data.balance, 100);
    assert.equal(currentResponse(original, path, 'B'), null);
    const corrected = { path, revision: 'B', data: { balance: 95 } };
    assert.equal(currentResponse(corrected, path, 'B').data.balance, 95);
    assert.equal(currentResponse({ path, revision: 'A', error: 'stale' }, path, 'B'), null);
  }
});
