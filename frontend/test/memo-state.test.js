import assert from 'node:assert/strict';
import test from 'node:test';
import { emptyMemo, moveMemo, saveDraft } from '../src/memo-state.js';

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
