import assert from 'node:assert/strict';
import test from 'node:test';
import { citedTrust, claimCheckTarget, emptyMemo, moveMemo, saveDraft } from '../src/memo-state.js';

test('an analyst can submit a cited revision, and only a reviewer can decide it', () => {
  const draft = saveDraft(emptyMemo, { title: 'CarMax', text: 'Late balance fell in July.', citations: [{ id: 'july' }] });
  assert.equal(moveMemo(draft, 'Viewer', 'submitted'), draft);
  const submitted = moveMemo(draft, 'Analyst', 'submitted');
  assert.equal(submitted.status, 'submitted');
  assert.equal(moveMemo(submitted, 'Analyst', 'approved'), submitted);
  assert.equal(moveMemo(submitted, 'Reviewer', 'returned'), submitted);
  const returned = moveMemo(submitted, 'Reviewer', 'returned', 'Name the measure');
  assert.equal(returned.history.at(-1).note, 'Name the measure');
  const revised = saveDraft(returned, { title: draft.title, text: 'Reported late balance fell.', citations: draft.citations });
  const approved = moveMemo(moveMemo(revised, 'Analyst', 'submitted'), 'Reviewer', 'approved');
  assert.equal(approved.revision, 2);
  assert.equal(approved.status, 'approved');
  assert.equal(saveDraft(approved, { title: approved.title, text: 'Edited', citations: approved.citations }).status, 'draft');
  assert.equal(approved.history.at(-1).text, revised.text);
});

const carmax = { trust_id: '1762278', name: 'CarMax Auto Owner Trust 2019-1', periods: ['2022-06', '2022-07'] };
const ally = { trust_id: '1763799', name: 'Ally Auto Receivables Trust 2019-1', periods: ['2022-10'] };

test('the attached figures name the memo trust and its latest cited month', () => {
  assert.deepEqual(citedTrust([{ id: '1762278:2022-06:late_balance' }, { id: '1762278:2022-07:late_share' }]),
    { cik: '1762278', period: '2022-07', mixed: false });
  assert.deepEqual(citedTrust([{ id: 'lantern-20261214T160217Z:1762278:2022-07:late_share_report_basis_pct' }]),
    { cik: '1762278', period: '2022-07', mixed: false }, 'a snapshot prefix is ignored');
  assert.deepEqual(citedTrust([{ id: '1762278:2022-06:late_count' }, { id: '1763799:2022-10:late_count' }]),
    { cik: '1762278', period: '2022-06', mixed: true }, 'the first figure names the trust; only its months count');
  assert.equal(citedTrust([]), null);
  assert.equal(citedTrust(undefined), null);
  assert.equal(citedTrust([{ id: 'july' }, { id: '1762278:2022-13:late_count' }, {}]), null, 'IDs without a trust and month are skipped');
});

test('Check claims uses the memo trust, not the dashboard trust, once figures are attached', () => {
  const cited = [{ id: '1762278:2022-07:late_share' }];
  assert.deepEqual(claimCheckTarget({ citations: cited, trust: ally, period: '2022-10', trusts: [ally, carmax] }),
    { trust: carmax, period: '2022-07', basis: 'memo', mixed: false });
  assert.deepEqual(claimCheckTarget({ citations: cited, trust: undefined, period: undefined }),
    { trust: { trust_id: '1762278', name: 'SEC trust 1762278' }, period: '2022-07', basis: 'memo', mixed: false },
    'still checkable before the trust list loads');
  assert.equal(claimCheckTarget({ citations: cited, trust: carmax, period: '2022-06' }).trust, carmax);
  assert.deepEqual(claimCheckTarget({ citations: [], trust: ally, period: '2022-10', trusts: [ally, carmax] }),
    { trust: ally, period: '2022-10', basis: 'dashboard', mixed: false }, 'a memo without figures uses the dashboard');
  assert.equal(claimCheckTarget({ citations: [], trust: ally, period: undefined }), null);
});
