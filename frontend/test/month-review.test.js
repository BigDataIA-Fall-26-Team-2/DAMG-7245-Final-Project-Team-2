import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { monthComparison, monthIndex, priorMeasure } from '../src/month-review.js';

let server, SnapshotDetails;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ SnapshotDetails } = await server.ssrLoadModule('/src/month-review.jsx'));
});
after(async () => { await server?.close(); });

const prior = {
  trust_id: '123', period: '2025-12', measure: 'late_share_report_basis_pct',
  unit: 'percent', rules_version: 'v1', report_share_basis: 'end of period',
  status: 'reconciled', reported_value: '5.97940000',
};
const current = { ...prior, period: '2026-01', reported_value: '5.97900000' };

test('compares adjacent months across years in basis points using reported values', () => {
  const index = monthIndex([{ ...prior, trust_id: '456' }, prior, current]);
  assert.equal(priorMeasure(index, current), prior);
  assert.deepEqual(monthComparison(current, prior), { delta: '-0.040000' });
});

test('withholds changes across gaps, mixed measurement rules, and unreconciled figures', () => {
  assert.match(monthComparison(current, { ...prior, period: '2025-11' }).reason, /calendar month/);
  assert.match(monthComparison(current, { ...prior, report_share_basis: 'beginning of period' }).reason, /measurement rules/);
  assert.match(monthComparison(current, { ...prior, rules_version: 'other' }).reason, /measurement rules/);
  assert.match(monthComparison(current, { ...prior, status: 'reported' }).reason, /reconciled/);
  assert.match(monthComparison(current, { ...prior, reported_value: null }).reason, /value is missing/);
});

test('data status shows the last clean SEC check only when the API reports one', () => {
  const freshness = { latest_period: '2026-11', checked_at: '2026-12-14T16:02:17Z' };
  const render = (extra) => renderToStaticMarkup(React.createElement(SnapshotDetails, {
    payload: { freshness: { ...freshness, ...extra }, published_at: null, loaded_at: null },
  }));
  assert.doesNotMatch(render({ sec_confirmed_at: null }), /Checked against SEC/);
  assert.match(render({ sec_confirmed_at: '2026-12-18T05:15:00Z' }),
    /Checked against SEC<\/dt><dd><time datetime="2026-12-18T05:15:00Z">Dec 18, 2026, 5:15\sAM UTC/i);
});
