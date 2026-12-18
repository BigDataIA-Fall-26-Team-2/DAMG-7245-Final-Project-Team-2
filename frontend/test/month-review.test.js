import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { currentFreshness, filingPollState } from '../src/evidence.js';
import { delinquencyTotal, monthComparison, monthIndex, priorMeasure } from '../src/month-review.js';

let server, DataStatus;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ DataStatus } = await server.ssrLoadModule('/src/month-review.jsx'));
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

// Measures for snapshot A, loaded when the last check was more than 24 hours old.
const staleA = { snapshot_id: 'A', published_at: null, loaded_at: null, freshness: {
  status: 'stale', checked_at: '2026-12-14T16:02:17Z', latest_period: '2026-11', sec_confirmed_at: '2026-12-15T10:00:00+00:00',
} };
const freshA = { ...staleA, freshness: { ...staleA.freshness, status: 'fresh' } };
const view = (payload, poll) => renderToStaticMarkup(React.createElement(DataStatus, {
  payload, freshness: currentFreshness(payload, poll),
}));

test('a clean SEC check turns an open stale dashboard current without reloading its measures', () => {
  const baseline = filingPollState({ data: null, snapshotId: null, revision: 0 }, { snapshot_id: 'A' });
  const clean = { snapshot_id: 'A', checked_at: '2026-12-16T10:15:00+00:00',
    freshness: { status: 'fresh', sec_confirmed_at: '2026-12-16T10:15:00+00:00' } };
  // The same snapshot keeps the revision, so trusts, measures, the selected month and open evidence stay loaded.
  assert.equal(filingPollState(baseline, clean).revision, baseline.revision);
  const html = view(staleA, clean);
  assert.match(html, /Current data/);
  assert.doesNotMatch(html, /Stale data/);
  const local = new Intl.DateTimeFormat(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
  }).format(new Date(clean.freshness.sec_confirmed_at));
  assert.ok(html.includes('Checked against SEC</dt><dd><time dateTime="2026-12-16T10:15:00+00:00">' + local));
  assert.match(html, /Validated<\/dt><dd><time datetime="2026-12-14T16:02:17Z">/i);
});

test('a failed check cannot make data current, and an open dashboard turns stale after 24 hours', () => {
  const failed = { snapshot_id: 'A', checked_at: '2026-12-16T10:30:00+00:00', check_failed: true,
    freshness: { status: 'stale', sec_confirmed_at: '2026-12-15T10:00:00+00:00' } };
  const html = view(staleA, failed);
  assert.match(html, /Stale data/);
  assert.doesNotMatch(html, /2026-12-16T10:30/);
  assert.match(view(freshA, failed), /Stale data/);
  assert.doesNotMatch(view(freshA, { snapshot_id: 'A', freshness: { status: 'stale', sec_confirmed_at: null } }),
    /Checked against SEC/);
});

test('a new snapshot still reloads measures, and its poll never relabels the old ones', () => {
  const baseline = filingPollState({ data: null, snapshotId: null, revision: 0 }, { snapshot_id: 'A' });
  const published = { snapshot_id: 'B', freshness: { status: 'fresh', sec_confirmed_at: '2026-12-16T10:15:00+00:00' } };
  assert.equal(filingPollState(baseline, published).revision, baseline.revision + 1);
  assert.match(view(staleA, published), /Stale data/);
  assert.equal(currentFreshness(staleA, { enabled: false, events: [] }), staleA.freshness);
  assert.equal(currentFreshness(undefined, published), undefined);
});


test('accepts a selected nonadjacent baseline and rejects same or reversed months', () => {
  const baseline = { ...prior, period: '2025-10' };
  assert.deepEqual(monthComparison(current, baseline, '2025-10'), { delta: '-0.040000' });
  assert.match(monthComparison(current, current, current.period).reason, /earlier/);
});

test('late thresholds sum only complete, selected loan-file ranges', () => {
  const row = { measure: 'late_balance', late_groups: {
    '31-60': { balance: '800.00' }, '61-90': { balance: '95.91' },
    '91-120': { balance: '100.10' }, '121+': { balance: '0.02' },
  } };
  assert.equal(delinquencyTotal(row, 60), '196.03000000');
  assert.equal(delinquencyTotal(row, 90), '100.12000000');
  delete row.late_groups['121+'];
  assert.equal(delinquencyTotal(row, 90), null);
});

test('keeps Refresh visible to the analyst and disables it when the server cannot queue a check', () => {
  assert.doesNotMatch(view(staleA), /Refresh EDGAR filings/);
  const html = renderToStaticMarkup(React.createElement(DataStatus, {
    payload: staleA, freshness: staleA.freshness, isAnalyst: true, checkAvailable: true, getToken: async () => 'test',
  }));
  assert.match(html, /Data through.*Refresh EDGAR filings/);
  assert.doesNotMatch(html, /disabled/);
  const disabled = renderToStaticMarkup(React.createElement(DataStatus, {
    payload: staleA, freshness: staleA.freshness, isAnalyst: true, checkAvailable: false,
  }));
  assert.match(disabled, /disabled=""[^>]*aria-label="Refresh EDGAR filings"/);
  assert.match(disabled, /Manual refresh is unavailable on this server/);
});


test('counts a scientific-notation zero balance as a present Ally bucket', () => {
  const row = { measure: 'late_balance', late_groups: {
    '61-90': { balance: '886642.36000000' },
    '91-120': { balance: '181591.02000000' },
    '121+': { balance: '0E-8' },
  } };
  assert.equal(delinquencyTotal(row, 60), '1068233.38000000');
  assert.equal(delinquencyTotal(row, 90), '181591.02000000');
});
