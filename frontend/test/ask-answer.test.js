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

// #90 review: "answered" means the query ran, not that the figures reconcile.
const VERIFIED_BADGE = /Answered from verified data|From verified evidence only/;
const HELD = { status: 'answered', message: 'Results', snapshot_id: 'run', evidence_ids: [], definitions: [],
  columns: ['trust', 'report_month', 'measure', 'status', 'reason'],
  rows: [['CarMax Auto Owner Trust 2019-1', '2022-03', 'late_share', 'held', 'Pending review']],
  sql: "SELECT trust, report_month, measure, status, reason FROM measure_status WHERE status = 'held'" };

test('held, unreconciled and mixed results keep their statuses but get no verified badge', () => {
  const cases = {
    held: HELD,
    not_reconciled: { ...HELD, rows: [['CarMax Auto Owner Trust 2019-1', '2022-04', 'late_balance', 'not_reconciled',
      'Reported and calculated late balance differ']] },
    mixed: { ...HELD, columns: ['trust', 'report_month', 'value', 'evidence_id', 'status', 'reason'],
      rows: [['CarMax Auto Owner Trust 2019-1', '2022-02', '5.1', '1762278:2022-02:late_share', 'reconciled', null],
        ['CarMax Auto Owner Trust 2019-1', '2022-03', '5.4', '1762278:2022-03:late_share', 'held', 'Pending review']],
      evidence_ids: ['1762278:2022-02:late_share', '1762278:2022-03:late_share'] },
  };
  for (const [name, answer] of Object.entries(cases)) {
    const html = render(answer);
    assert.match(html, /<span class="badge ask-neutral">Query completed<\/span>/, name);
    assert.doesNotMatch(html, VERIFIED_BADGE, name);
    assert.match(html, /class="card ask-answer ask-completed"/, name);
    assert.match(html, /Some rows are not reconciled, so their numbers\s+are not verified\./, name);
  }
  const held = render(HELD);
  assert.match(held, /<td>Held<\/td><td>Pending review<\/td>/);
  assert.match(render(cases.not_reconciled), /<td>Does not reconcile<\/td><td>Reported and calculated late balance differ<\/td>/);
  assert.match(render(cases.mixed), /<td>Reconciled<\/td>.*<td>Held<\/td><td>Pending review<\/td>/);
});

test('definitions-only and unlinked rows are neutral; only reconciled, linked figures are verified', () => {
  const definitions = render({ ...HELD, columns: ['measure', 'definition'], rows: [['late_share',
    'late_balance as a percent of the end-of-period pool balance']], sql: 'SELECT measure, definition FROM definitions' });
  assert.match(definitions, /<span class="badge ask-neutral">Query completed<\/span>/);
  assert.doesNotMatch(definitions, /Answered from verified data|From verified evidence only|not reconciled/);
  const unlinked = render({ ...LIVE, rows: [...LIVE.rows, ['CarMax Auto Owner Trust 2019-1', '2022-08', '6.1', 'percent', null]] });
  assert.doesNotMatch(unlinked, VERIFIED_BADGE, 'a row without its evidence ID is not proof');
  const unknownStatus = render({ ...LIVE, columns: [...LIVE.columns, 'status'], rows: [[...LIVE.rows[0], 'pending']] });
  assert.doesNotMatch(unknownStatus, VERIFIED_BADGE, 'a status the app does not know is not proof');
  const reconciledStatus = render({ ...LIVE, columns: [...LIVE.columns, 'status'], rows: [[...LIVE.rows[0], 'reconciled']] });
  assert.match(reconciledStatus, /Answered from verified data/, 'a reconciled status column stays verified');
  const verified = render(LIVE);
  assert.match(verified, /class="card ask-answer ask-verified"/);
  assert.match(verified, /<span class="badge reconciled">Answered from verified data<\/span>/);
  assert.match(verified, /From verified evidence only \(reconciled numbers\)\./);
  assert.doesNotMatch(verified, /Query completed|not reconciled/);
});

// #90 review 2: Lokesh's query; the guard accepts it, and the evidence column can have any alias.
const JOINED_SQL = 'SELECT m.trust, m.reason, v.value, v.evidence_id AS source_id FROM measure_status m '
  + 'LEFT JOIN verified_measures v ON m.cik = v.cik AND m.report_month = v.report_month AND m.measure = v.measure '
  + "WHERE m.measure = 'late_balance' AND m.report_month = '2022-07'";

test('a join of checked and unchecked rows is neutral whatever the evidence column is called', () => {
  for (const alias of ['source_id', 'filing_id']) {
    const joined = { status: 'answered', message: 'Results', snapshot_id: 'run', definitions: [],
      sql: JOINED_SQL.replace('source_id', alias), columns: ['trust', 'reason', 'value', alias],
      rows: [['CarMax Auto Owner Trust 2019-1', 'matches the report', '14018770.88', '1762278:2022-07:late_balance'],
        ['Example Auto Trust 2020-1', 'differs by $100.00', null, null]],
      evidence_ids: ['1762278:2022-07:late_balance'] };
    const html = render(joined);
    assert.match(html, /<span class="badge ask-neutral">Query completed<\/span>/, alias);
    assert.doesNotMatch(html, VERIFIED_BADGE, alias);
    assert.match(html, /<td>CarMax Auto Owner Trust 2019-1<\/td><td>matches the report<\/td><td>14018770\.88<\/td>/, alias);
    assert.match(html, /<td>Example Auto Trust 2020-1<\/td><td>differs by \$100\.00<\/td>/, alias);
    assert.match(html, /Some\s+rows have no verified evidence, so their numbers are not verified\./, alias);

    // Row coverage alone also stops it, even when the SQL names no other view.
    const onlyVerified = `SELECT trust, value, evidence_id AS ${alias} FROM verified_measures`;
    assert.doesNotMatch(render({ ...joined, sql: onlyVerified }), VERIFIED_BADGE, alias);

    // Positive control: every row holds a confirmed ID under the alias.
    const linked = render({ ...joined, sql: onlyVerified, columns: ['trust', 'value', alias],
      rows: [['CarMax Auto Owner Trust 2019-1', '14018770.88', '1762278:2022-07:late_balance'],
        ['CarMax Auto Owner Trust 2019-1', '14433950.26', '1762278:2022-06:late_balance']],
      evidence_ids: ['1762278:2022-07:late_balance', '1762278:2022-06:late_balance'] });
    assert.match(linked, /<span class="badge reconciled">Answered from verified data<\/span>/, alias);
    assert.match(linked, /From verified evidence only \(reconciled numbers\)\./, alias);
  }
});

test('a total is verified only when its query reads verified_measures alone', () => {
  const total = { status: 'answered', message: 'Results', snapshot_id: 'run', definitions: [],
    columns: ['total_late_balance'], rows: [['28452721.14']],
    evidence_ids: ['1762278:2022-06:late_balance', '1762278:2022-07:late_balance'],
    sql: "SELECT SUM(value) AS total_late_balance FROM verified_measures WHERE measure = 'late_balance'" };
  assert.match(render(total), /Answered from verified data/);
  const joined = render({ ...total, sql: 'SELECT SUM(v.value) AS total_late_balance FROM measure_status m '
    + 'LEFT JOIN verified_measures v ON m.cik = v.cik' });
  assert.match(joined, /Query completed/);
  assert.doesNotMatch(joined, VERIFIED_BADGE);
  assert.doesNotMatch(render({ ...total, sql: undefined }), VERIFIED_BADGE, 'no SQL, no proof');
});

test('a limitation is labelled by its reason, keeps the API message, and shows no results', () => {
  const expected = {
    no_model: 'Service unavailable', model_error: 'Service unavailable',
    budget_time: 'Time or token limit reached', budget_input: 'Time or token limit reached',
    too_broad: 'Narrow your question', unsupported: 'Outside what the data covers',
    out_of_scope: 'Outside what the data covers', refusal: 'Question declined', no_safe_query: 'No safe query found',
    input_too_long: 'Check your question', something_new: 'Could not answer', undefined: 'Could not answer',
  };
  for (const [reason, label] of Object.entries(expected)) {
    const message = `API message for ${reason}.`;
    const html = render({ status: 'limitation', reason: reason === 'undefined' ? undefined : reason, message,
      columns: ['value'], rows: [['1']], evidence_ids: ['1762278:2022-07:late_share'] });
    assert.match(html, new RegExp(`<span class="badge ask-neutral">${label}</span>`), reason);
    assert.match(html, new RegExp(`<p class="ask-headline" id="[^"]+">${message.replace('.', '\\.')}</p>`), reason);
    assert.doesNotMatch(html, /<table|role="tab"|Where this came from/, reason);
    assert.doesNotMatch(html, VERIFIED_BADGE, reason);
    if (['no_model', 'model_error'].includes(reason)) {
      assert.doesNotMatch(html, /Outside what the data covers|The agent answers about/, 'a service failure is not a data gap');
      assert.match(html, /a problem on our side, not with your\s+question/);
    }
  }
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
