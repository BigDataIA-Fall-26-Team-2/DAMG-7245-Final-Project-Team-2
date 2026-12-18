import assert from 'node:assert/strict';
import test from 'node:test';
import { currentResponse, filingPollState } from '../src/evidence.js';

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

test('the first watcher response sets a baseline without refreshing dashboard requests', () => {
  const initial = { data: null, snapshotId: null, revision: 0 };
  const first = filingPollState(initial, { snapshot_id: 'A' });
  assert.equal(first.snapshotId, 'A');
  assert.equal(first.revision, initial.revision);
  assert.equal(filingPollState(first, { snapshot_id: 'A' }).revision, 0);
  const unavailable = filingPollState(first, { enabled: false });
  assert.equal(unavailable.snapshotId, 'A');
  assert.equal(unavailable.revision, 0);
  const changed = filingPollState(unavailable, { snapshot_id: 'B' });
  assert.equal(changed.revision, 1);
  assert.equal(filingPollState(changed, { snapshot_id: 'B' }).revision, 1);
});
