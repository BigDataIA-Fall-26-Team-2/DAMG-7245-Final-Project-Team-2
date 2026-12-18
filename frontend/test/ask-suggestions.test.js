import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { questionForClaim, readClaimReport, shortTrustName, suggestQuestions } from '../src/ask-suggestions.js';

// Suggested questions for Ask the Data (#80): built in code, never run automatically.
const ids = (...pairs) => pairs.map(([period, measure]) => `run:1762278:${period}:${measure}`);
const claim = (verdict, evidence, fields = {}) => ({ status: 'checked', verdict, manual_review: verdict === 'insufficient_evidence',
  evidence_ids: evidence, sentence: 's', ...fields });
// The 3-sentence CarMax 2019-1 memo, as the Claim check returns it.
const REPORT = { context: { cik: '1762278', trust: 'CarMax 2019-1', period: '2022-07' }, claims: [
  claim('supported', ids(['2022-06', 'late_balance'], ['2022-07', 'late_balance'])),
  claim('contradicted', ids(['2022-06', 'late_share_report_basis_pct'], ['2022-07', 'late_share_report_basis_pct'])),
  claim('insufficient_evidence', []),
] };
const ALLY = { trust_id: '1763799', name: 'Ally Auto Receivables Trust 2019-1', periods: ['2022-09', '2022-10'] };

test('questions come from the last claim check, contradicted sentences first', () => {
  assert.deepEqual(suggestQuestions({ report: REPORT, trust: ALLY, period: '2022-10' }), { source: 'claims', trust: 'CarMax 2019-1',
    questions: ['How did the late share for CarMax 2019-1 change from June 2022 to July 2022?',
      'How did the late balance for CarMax 2019-1 change from June 2022 to July 2022?'] });
});

test('one question per sentence: a level, several measures, no evidence, and the limit', () => {
  assert.equal(questionForClaim(claim('supported', ids(['2022-07', 'late_share_report_basis_pct'])), 'CarMax 2019-1'),
    'What was the late share for CarMax 2019-1 in July 2022?');
  assert.equal(questionForClaim(claim('ambiguous', ids(['2022-06', 'late_count'], ['2022-07', 'late_count'],
    ['2022-06', 'late_balance'], ['2022-07', 'late_balance'])), 'CarMax 2019-1'),
  'How did the number of late loans and late balance for CarMax 2019-1 change from June 2022 to July 2022?');
  assert.equal(questionForClaim(claim('insufficient_evidence', []), 'CarMax 2019-1'), null);
  const many = { ...REPORT, claims: ['2022-01', '2022-02', '2022-03', '2022-04', '2022-05'].map((p) =>
    claim('supported', ids([p, 'late_count']))) };
  assert.equal(suggestQuestions({ report: many }).questions.length, 4);
});

test('without a claim check, general examples for the selected trust and month', () => {
  assert.deepEqual(suggestQuestions({ report: null, trust: ALLY, period: '2022-10' }), { source: 'examples', trust: 'Ally 2019-1',
    questions: ['What was the late share for Ally 2019-1 in October 2022?',
      'How did the late balance for Ally 2019-1 change from September 2022 to October 2022?',
      'Which months for Ally 2019-1 have a late share that was held or did not reconcile, and why?'] });
  assert.deepEqual(suggestQuestions({ report: { context: REPORT.context, claims: [claim('insufficient_evidence', [])] },
    trust: ALLY, period: '2022-09' }).questions.length, 2, 'a report with no checkable figures falls back to examples');
  assert.deepEqual(suggestQuestions({ report: null }), { source: 'examples', questions: [] });
  assert.equal(shortTrustName('CarMax Auto Owner Trust 2019-1'), 'CarMax 2019-1');
});

test('reading the last report never throws without session storage', () => {
  assert.equal(readClaimReport(), null);
});

let server, ask;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  ask = await server.ssrLoadModule('/src/ask.jsx');
});
after(async () => { await server?.close(); });

test('suggestions render as plain buttons outside the form, so they cannot submit a question', () => {
  const html = renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, {
    suggestions: suggestQuestions({ report: REPORT }), onPick: () => assert.fail('render must not pick') }));
  assert.match(html, /Suggested from your last claim check \(CarMax 2019-1\)\. Select one to edit it, then run it\./);
  assert.equal((html.match(/<button type="button" class="secondary">/g) ?? []).length, 2);
  assert.doesNotMatch(html, /<form|type="submit"/);
  assert.match(renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, {
    suggestions: suggestQuestions({ trust: ALLY, period: '2022-10' }), onPick() {} })), /Example questions\./);
  assert.equal(renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, {
    suggestions: { source: 'examples', questions: [] }, onPick() {} })), '');
});

test('the Ask page shows the suggestions after the form and fills the box from Ask about this', () => {
  const html = renderToStaticMarkup(React.createElement(ask.AskData, { trust: ALLY, period: '2022-10', claimReport: REPORT,
    askRequest: { question: 'What was the late share for CarMax 2019-1 in July 2022?' }, openEvidence() {} }));
  assert.match(html, /<\/form><div class="ask-suggestions">/);
  assert.match(html, />What was the late share for CarMax 2019-1 in July 2022\?<\/textarea>/);
  assert.match(html, /Run question<\/button><button type="button" class="secondary" disabled="">Use selected trust and month<\/button>/);
  assert.doesNotMatch(html, /Checking the question/);
});

test('the stored claim report keeps verdicts and evidence but not the memo sentences', async () => {
  const { slimClaimReport } = await import('../src/ask-suggestions.js');
  const slim = slimClaimReport({ ...REPORT, mode: 'rules_only', claims: REPORT.claims.map((c) => ({ ...c,
    sentence: 'The late balance fell in July 2022.', reason: 'r', suggested_wording: 'w' })) });
  assert.doesNotMatch(JSON.stringify(slim), /late balance fell|"reason"|suggested_wording|"sentence"/);
  assert.deepEqual(suggestQuestions({ report: slim }).questions, suggestQuestions({ report: REPORT }).questions);
  assert.equal(slimClaimReport(null), null);
});

test('below an answer the suggestions get a "Related questions" heading; under the question box they do not', () => {
  const render = (related) => renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, {
    suggestions: suggestQuestions({ report: REPORT }), onPick() {}, related }));
  assert.match(render(true), /^<div class="ask-suggestions"><h2 class="ask-suggestions-title">Related questions<\/h2>/);
  assert.doesNotMatch(render(false), /Related questions/);
});

test('suggestion buttons keep the secondary style with smaller, normal-weight text', async () => {
  const { readFileSync } = await import('node:fs');
  const css = readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8');
  assert.match(css, /\.ask-suggestions \.secondary\{font-size:\.82rem;font-weight:400;padding:6px 10px;text-align:left\}/);
  const html = renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, { suggestions: suggestQuestions({ report: REPORT }), onPick() {} }));
  assert.doesNotMatch(html, /class="primary"/, 'never styled like Run question');
});
