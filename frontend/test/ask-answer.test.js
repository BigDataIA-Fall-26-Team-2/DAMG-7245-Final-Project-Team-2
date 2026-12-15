import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, AskAnswer, AskTiming;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ AskAnswer, AskTiming } = await server.ssrLoadModule('/src/ask.jsx'));
});
after(async () => { await server?.close(); });

function render(answer) {
  return renderToStaticMarkup(React.createElement(AskAnswer, {
    answer, openEvidence: () => assert.fail('render must not open evidence'),
  }));
}

test('clarification displays the question without a result table or citations', () => {
  const html = render({ status: 'clarify', message: 'More detail needed',
    clarifying_question: 'Which reporting month should I use?' });
  assert.match(html, /Which reporting month should I use\?/);
  assert.match(html, /aria-live="polite"/);
  assert.doesNotMatch(html, /<table|Filing evidence|SQL that ran|More detail needed/);
});

test('limitation displays its message without invented results', () => {
  const html = render({ status: 'limitation', reason: 'unsupported', message: 'This measure is not supported.' });
  assert.match(html, /This measure is not supported\./);
  assert.doesNotMatch(html, /<table|Filing evidence|SQL that ran/);
});

test('answered results still display formatted values and source controls', () => {
  const html = render({ status: 'answered', message: 'Results', columns: ['value', 'unit'],
    rows: [['14433950.26000000', 'USD']], evidence_ids: ['1762278:2022-06:late_balance'],
    definitions: [], sql: 'SELECT value, unit FROM verified_measures', snapshot_id: 'run' });
  assert.match(html, /\$14,433,950\.26/);
  assert.match(html, /Filing evidence/);
  assert.match(html, /SQL that ran/);
});

test('Ask timing distinguishes publication coverage from the check date', () => {
  const html = renderToStaticMarkup(React.createElement(AskTiming, {
    checkedAt: '2026-12-12T19:03:57Z', latestPeriod: '2025-10',
  }));
  assert.match(html, /October 2025/);
  assert.match(html, /Evidence checked:/);
  assert.match(html, /UTC/);
});
