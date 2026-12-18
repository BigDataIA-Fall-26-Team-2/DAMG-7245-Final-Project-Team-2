import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, AskAnswer, AskTiming, AskProgress;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ({ AskAnswer, AskTiming, AskProgress } = await server.ssrLoadModule('/src/ask.jsx'));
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
  assert.match(html, /<p class="ask-headline" id="[^"]+">Which reporting month should I use\?<\/p>/);
  assert.match(html, /<span class="badge unverified_inputs">Needs more detail<\/span>/);
  assert.doesNotMatch(html, /<table|role="tab"|Evidence \(|More detail needed|From verified evidence only/);
});

test('limitation displays its message without invented results', () => {
  const html = render({ status: 'limitation', reason: 'unsupported', message: 'This measure is not supported.' });
  assert.match(html, /This measure is not supported\./);
  assert.match(html, /<span class="badge ask-neutral">Outside what the data covers<\/span>/);
  assert.doesNotMatch(html, /<table|role="tab"|Edit my question/);
});

test('answered results still display formatted values and source controls', () => {
  const html = render({ status: 'answered', message: 'Results', columns: ['value', 'unit'],
    rows: [['14433950.26000000', 'USD']], evidence_ids: ['1762278:2022-06:late_balance'],
    definitions: [], sql: 'SELECT value, unit FROM verified_measures', snapshot_id: 'run' });
  assert.match(html, /\$14,433,950\.26/);
  assert.match(html, /role="tab"[^>]*>Evidence \(1\)<\/button>/);
  assert.match(html, /role="tab"[^>]*>SQL<\/button>/);
  assert.match(html, /<p class="ask-headline" id="[^"]+">1 matching row below\.<\/p>/, 'no answer line: say how many rows');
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
  assert.match(html, /<p class="ask-headline" id="[^"]+">CarMax 2019-1: late share was 5\.9794% in July 2022\. Reconciled\.<\/p>/);
  assert.match(html, /<span class="badge reconciled">Answered from verified data<\/span>/);
  assert.doesNotMatch(html, /Result of the query below/);
  assert.match(html, /<th scope="col">Trust<\/th><th scope="col">Month<\/th><th scope="col">Late share · report basis<\/th><th scope="col">Evidence<\/th>/);
  assert.doesNotMatch(html, /<th scope="col">(Unit|unit|late_share|evidence_id)<\/th>|>percent<|5\.97940000/);
  assert.match(html, /<td>July 2022<\/td><td>5\.9794%<\/td>/);
  assert.match(html, /<button type="button" class="figure">Late share · report basis · July 2022<\/button>/);
  assert.match(html, /Where this came from:<\/span><button type="button" class="ask-source">Late share · report basis · July 2022<span aria-hidden="true">↗<\/span><\/button>/);
  assert.doesNotMatch(html, />1762278:2022-07:late_share</);
});

test('definitions name the trust, use plain words, link the filing text and sit in tabs behind the table', () => {
  const html = render(LIVE);
  assert.match(html, /<strong>CarMax 2019-1 · Late share · report basis<\/strong>: late balance as a percent of/);
  assert.match(html, /2019-1 prospectus, <a href="https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/1762278\/000119312519012345\/d123\.htm" target="_blank" rel="noreferrer">424B5 filed 2019-01-16<\/a>\)\./);
  const definitions = html.match(/id="[^"]+-panel-definitions".*?<\/ul>/)[0];
  assert.doesNotMatch(definitions, />https:\/\/www\.sec\.gov|>prospectus<|late_(balance|count|share)/);
  assert.match(html, /Formula: late balance \/ report end-of-period pool balance \* 100\./);
  assert.deepEqual([...html.matchAll(/role="tab"[^>]*>([^<]+)<\/button>/g)].map((m) => m[1]),
    ['Table', 'Evidence (1)', 'Definitions', 'SQL']);
  assert.match(html, /role="tab" id="[^"]+-tab-table"[^>]*aria-selected="true"/);
  assert.equal((html.match(/role="tabpanel"/g) ?? []).length, 4, 'every panel is in the page');
  assert.equal((html.match(/role="tabpanel"[^>]*hidden=""/g) ?? []).length, 3, 'only the table shows at first');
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

test('an answer with no rows says so and has no empty table', () => {
  const html = render({ ...LIVE, answer_line: null, rows: [], evidence_ids: [] });
  assert.match(html, /<p class="ask-headline" id="[^"]+">Nothing in the checked data matched this question\.<\/p>/);
  assert.doesNotMatch(html, /<table|-tab-table|Where this came from/);
  assert.match(html, /role="tab"[^>]*aria-selected="true"[^>]*>Definitions<\/button>/, 'the first tab left is selected');
});

test('more than three evidence figures: three as chips, the rest counted', () => {
  const ids = ['2022-04', '2022-05', '2022-06', '2022-07', '2022-08'].map((p) => `1762278:${p}:late_share`);
  const html = render({ ...LIVE, answer_line: null, rows: [], evidence_ids: ids });
  assert.equal((html.match(/class="ask-source"/g) ?? []).length, 3);
  assert.match(html, /and 2 more under Evidence/);
  assert.match(html, /role="tab"[^>]*>Evidence \(5\)<\/button>/);
});

test('the question asked is shown with the answer, and a clarification offers to edit it', () => {
  const html = renderToStaticMarkup(React.createElement(AskAnswer, { answer: { status: 'clarify',
    clarifying_question: 'Which trust?' }, question: 'What was the late share in July 2022?', openEvidence() {}, onEdit() {} }));
  assert.match(html, /<p class="ask-asked"><span>You asked<\/span> What was the late share in July 2022\?<\/p>/);
  assert.match(html, /<button type="button" class="secondary">Edit my question<\/button>/);
});

test('the waiting card lists the three steps without claiming which one is done', () => {
  const html = renderToStaticMarkup(React.createElement(AskProgress, { seconds: 7 }));
  assert.match(html, /Working on your question…/);
  assert.deepEqual([...html.matchAll(/<li><span class="ask-dot" aria-hidden="true"><\/span>([^<]+)<\/li>/g)].map((m) => m[1]),
    ['Reading your question', 'Writing a database query on the checked numbers', 'Running it and collecting the filing evidence']);
  assert.match(html, /<span class="ask-elapsed" aria-hidden="true">7s<\/span>/, 'the timer is not read out every second');
  assert.doesNotMatch(html, /done|complete|✓/i);
});
