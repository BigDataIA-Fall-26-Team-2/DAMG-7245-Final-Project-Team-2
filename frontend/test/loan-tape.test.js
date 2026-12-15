import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
let server, LoanTapeResults;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ LoanTapeResults } = await server.ssrLoadModule('/src/loan-tape.jsx'));
});
after(async () => { await server?.close(); });

test('summary distinguishes becoming late, catching up and leaving the pool', () => {
  const html = renderToStaticMarkup(React.createElement(LoanTapeResults, { data: {
    prior_period: '2022-06', total_rows: 0, rows: [],
    counts: { became_late: 376, stopped_being_late: 372, caught_up: 290, left_pool: 82,
      newly_observed: 0, absent: 82, more_days_late: 6767, fewer_days_late: 1470 },
  } }));
  const text = html.replace(/<[^>]*>/g, '');
  assert.match(text, /376 became late/);
  assert.match(text, /372 stopped being late/);
  assert.match(text, /290 caught up and 82 left the active pool/);
  assert.doesNotMatch(text, /6,767|1,470/);
});

test('missing baseline does not present transitions as observed zero changes', () => {
  const html = renderToStaticMarkup(React.createElement(LoanTapeResults, { data: {
    prior_period: null, total_rows: 0, rows: [], counts: {},
  } }));
  assert.match(html, /No matched prior-month filing/);
  assert.doesNotMatch(html, /became late|stopped being late/);
});
