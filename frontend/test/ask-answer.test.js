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
  assert.match(html, /Latest month for the selected trust: October 2025 · Evidence last checked December 12, 2026/);
  const answer = renderToStaticMarkup(React.createElement(AskTiming, {
    checkedAt: '2026-12-14T16:08:20Z', latestPeriod: '2025-10', scope: 'answer' }));
  assert.match(answer, /Latest month in the data: October 2025 · Evidence last checked December 14, 2026/);
  assert.doesNotMatch(html + answer, /publication|UTC|PM|\d+\/\d+\/\d+/);
});

// #80: the live CarMax 2019-1 July 2022 late share answer, as the API now returns it.
const CARMAX_DEFINITION = "late_balance as a percent of the end-of-period pool balance printed in the servicer report. "
  + "When a payment counts as missed is the lender's own rule (CarMax: a scheduled payment not made by its due date; "
  + "CarMax Auto Owner Trust 2019-1 prospectus, 424B5 filed 2019-01-16, https://www.sec.gov/Archives/edgar/data/1762278/000119312519012345/d123.htm).";
const LIVE = { status: 'answered', message: 'Result of the query below, run on verified evidence (reconciled numbers only).',
  columns: ['trust', 'report_month', 'late_share', 'unit', 'evidence_id'],
  rows: [['CarMax Auto Owner Trust 2019-1', '2022-07', '5.97940000', 'percent', '1762278:2022-07:late_share']],
  evidence_ids: ['1762278:2022-07:late_share'], snapshot_id: 'lantern-run', truncated: false,
  answer_line: 'CarMax 2019-1: late share was 5.9794% in July 2022. Reconciled.',
  definitions: [{ cik: '1762278', trust: 'CarMax 2019-1', measure: 'late_share', label: 'Late share · report basis',
    definition: CARMAX_DEFINITION, formula: 'late_balance / report end-of-period pool balance * 100' }],
  sql: "SELECT trust, report_month, value AS late_share, unit, evidence_id FROM verified_measures WHERE cik = '1762278'" };

test('a single-value answer reads plainly: answer line, labels, formatted value, no unit column', () => {
  const html = render(LIVE);
  assert.match(html, /<strong>CarMax 2019-1: late share was 5\.9794% in July 2022\. Reconciled\.<\/strong>/);
  assert.doesNotMatch(html, /Result of the query below/);
  assert.match(html, /<th scope="col">Trust<\/th><th scope="col">Month<\/th><th scope="col">Late share · report basis<\/th><th scope="col">Evidence<\/th>/);
  assert.doesNotMatch(html, /<th scope="col">(Unit|unit|late_share|evidence_id)<\/th>|>percent<|5\.97940000/);
  assert.match(html, /<td>July 2022<\/td><td>5\.9794%<\/td>/);
  assert.match(html, /<button class="figure">Late share · report basis · July 2022<\/button>/);
  assert.doesNotMatch(html, />1762278:2022-07:late_share</);
});

test('definitions name the trust, use plain words, link the filing text and stay collapsed with the SQL', () => {
  const html = render(LIVE);
  assert.match(html, /<strong>CarMax 2019-1 · Late share · report basis<\/strong>: late balance as a percent of/);
  assert.match(html, /2019-1 prospectus, <a href="https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/1762278\/000119312519012345\/d123\.htm" target="_blank" rel="noreferrer">424B5 filed 2019-01-16<\/a>\)\./);
  const definitions = html.match(/<summary>Measure definitions<\/summary>.*?<\/details>/)[0];
  assert.doesNotMatch(definitions, />https:\/\/www\.sec\.gov|>prospectus<|late_(balance|count|share)/);
  assert.match(html, /Formula: late balance \/ report end-of-period pool balance \* 100\./);
  assert.doesNotMatch(html, /<details open/);
  assert.equal((html.match(/<details>/g) ?? []).length, 3);
});

test('evidence buttons name the trust when an answer covers more than one', () => {
  const html = render({ ...LIVE, answer_line: null, rows: [], evidence_ids: ['1762278:2022-07:late_share', '9999999:2022-07:late_share'],
    definitions: [...LIVE.definitions, { ...LIVE.definitions[0], cik: '9999999', trust: 'Example 2020-1' }] });
  assert.match(html, />CarMax 2019-1 · Late share · report basis · July 2022</);
  assert.match(html, />Example 2020-1 · Late share · report basis · July 2022</);
});


test('a bare SEC link in a definition becomes a short "filing" link; other text is untouched', () => {
  const html = render({ ...LIVE, definitions: [{ ...LIVE.definitions[0],
    definition: 'See https://www.sec.gov/Archives/x.htm for details; http://example.com stays text.' }] });
  assert.match(html, /See <a href="https:\/\/www\.sec\.gov\/Archives\/x\.htm" target="_blank" rel="noreferrer">filing<\/a> for details; http:\/\/example\.com stays text\./);
});
