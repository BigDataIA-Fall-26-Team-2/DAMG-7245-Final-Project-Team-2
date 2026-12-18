import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { emptyMemo } from '../src/memo-state.js';

let server, MemoWorkspace;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ MemoWorkspace } = await server.ssrLoadModule('/src/memo.jsx'));
});
after(async () => { await server?.close(); });

function renderMemo(history) {
  return renderToStaticMarkup(React.createElement(MemoWorkspace, {
    account: { roleId: 'viewer', name: 'Viewer' },
    initialMemo: { ...emptyMemo, revision: 2, status: 'approved', history },
    measures: [],
  }));
}

test('only a final approval gets the approved marker and reviewer notes stack in posting order', () => {
  const html = renderMemo([
    { action: 'submit', status: 'submitted', revision: 1, role: 'Analyst' },
    { action: 'comment', status: 'submitted', revision: 1, role: 'Reviewer', note: 'First note' },
    { action: 'approve', status: 'submitted', revision: 2, role: 'Reviewer', note: 'Second note' },
    { action: 'approve', status: 'approved', revision: 2, role: 'Reviewer' },
  ]);
  assert.equal((html.match(/class="review-event-approved"/g) ?? []).length, 1);
  assert.match(html, /class="review-event-approved"><strong>Revision 2 · Approved/);
  assert.match(html, /<li><strong>Revision 2 · Partial approval/);
  const comments = html.match(/<ol class="comment-list">([\s\S]*?)<\/ol>/)?.[1];
  assert.ok(comments);
  assert.equal((comments.match(/class="comment-bubble"/g) ?? []).length, 2);
  assert.match(comments, /First note[\s\S]*Second note/);
});

test('an empty review history has no event markers or comment bubbles', () => {
  const html = renderMemo([]);
  assert.match(html, /Submissions and decisions appear here/);
  assert.doesNotMatch(html, /review-event-approved|comment-bubble/);
});
