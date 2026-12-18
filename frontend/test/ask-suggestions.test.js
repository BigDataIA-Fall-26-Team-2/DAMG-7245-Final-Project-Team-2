import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { questionForClaim, readClaimReport, shortTrustName, suggestionGroups, suggestQuestions } from '../src/ask-suggestions.js';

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
    groups: suggestionGroups({ report: REPORT }), onPick: () => assert.fail('render must not pick') }));
  assert.match(html, /<h3>From your last claim check · CarMax 2019-1<\/h3>/);
  assert.match(html, /Select one to put it in the box\. You can edit it before you ask\./);
  assert.equal((html.match(/<button type="button" class="ask-suggestion">/g) ?? []).length, 2);
  assert.doesNotMatch(html, /<form|type="submit"|class="primary/);
  assert.match(renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, {
    groups: suggestionGroups({ trust: ALLY, period: '2022-10' }), onPick() {} })), /<h3>For Ally 2019-1 · October 2022<\/h3>/);
  assert.equal(renderToStaticMarkup(React.createElement(ask.SuggestedQuestions, { groups: [], onPick() {} })), '');
});

test('suggestions are grouped: the last claim check first, then the selected trust and month, no repeats', () => {
  const groups = suggestionGroups({ report: REPORT, trust: ALLY, period: '2022-10' });
  assert.deepEqual(groups.map((group) => [group.source, group.title, group.questions.length]),
    [['claims', 'From your last claim check · CarMax 2019-1', 2], ['examples', 'For Ally 2019-1 · October 2022', 3]]);
  const carmax = { trust_id: '1762278', name: 'CarMax Auto Owner Trust 2019-1', periods: ['2022-06', '2022-07'] };
  const same = suggestionGroups({ report: REPORT, trust: carmax, period: '2022-07' });
  assert.deepEqual(same[1].questions, ['What was the late share for CarMax 2019-1 in July 2022?',
    'Which months for CarMax 2019-1 have a late share that was held or did not reconcile, and why?'],
  'the late balance June to July question is already in the claim check group');
  assert.deepEqual(suggestionGroups({ report: null }), []);
});

test('the Ask page shows the suggestions after the form and fills the box from Ask about this', () => {
  const html = renderToStaticMarkup(React.createElement(ask.AskData, { trust: ALLY, period: '2022-10', claimReport: REPORT,
    askRequest: { question: 'What was the late share for CarMax 2019-1 in July 2022?' }, openEvidence() {} }));
  assert.match(html, /<\/form><div class="ask-suggestions">/);
  assert.match(html, />What was the late share for CarMax 2019-1 in July 2022\?<\/textarea>/);
  assert.match(html, /Use selected trust and month<\/button><button class="primary ask-send" disabled="">Ask<span class="ask-send-arrow" aria-hidden="true">→<\/span><\/button>/);
  assert.match(html, /Dashboard selection:<strong> Ally 2019-1<\/strong> · October 2022/);
  assert.match(html, /<kbd>Enter<\/kbd> to ask · <kbd>Shift<\/kbd> \+ <kbd>Enter<\/kbd> for a new line/);
  assert.match(html, /<span class="ask-count">55\/500<\/span>/);
  assert.match(html, /<div class="ask-thread" aria-live="polite"><\/div>/, 'the live region is in the page before any answer');
  assert.match(html, /Sign in with Clerk to ask a question\./);
  assert.match(html, /<aside class="card ask-sidebar"[^>]*>.*New chat<\/button><h2 id="ask-chats-title">Your chats<\/h2>/);
  assert.match(html, /Sign in to see your saved chats\./);
  assert.match(html, /<label for="[^"]+">Your question<\/label>/, 'a new chat asks for a question, not a follow-up');
  assert.match(html, /Follow-ups such as “And in November\?” keep\s+the same trust and measure\./);
  assert.doesNotMatch(html, /Working on your question|Earlier in this visit|class="ask-bubble"|ask-follow-note|docked/);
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
    groups: suggestionGroups({ report: REPORT }), onPick() {}, related }));
  assert.match(render(true), /^<div class="ask-suggestions"><div class="ask-suggestions-head"><h2 class="ask-suggestions-title">Related questions<\/h2>/);
  assert.doesNotMatch(render(false), /Related questions/);
  assert.match(render(false), /<h2 class="ask-suggestions-title">Try a question<\/h2>/);
});

test('the Ask page styles live in ask.css, scoped to .ask, with a reduced-motion fallback', async () => {
  const { readFileSync } = await import('node:fs');
  const css = readFileSync(new URL('../src/ask.css', import.meta.url), 'utf8');
  const source = readFileSync(new URL('../src/ask.jsx', import.meta.url), 'utf8');
  assert.match(source, /import '\.\/ask\.css';/);
  const rules = css.replace(/\/\*[\s\S]*?\*\//g, '').match(/[^{}@]+\{[^{}]*\}/g)
    .map((rule) => rule.split('{')[0].trim()).filter((selector) => !/^(from|to|\d+%)/.test(selector));
  assert.ok(rules.length > 50 && rules.every((selector) => selector.split(',').every((part) => /(^|\s)\.ask(\s|$)/.test(part.trim()))),
    'every rule is scoped to .ask');
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)\{\s*\.ask,\.ask \*,\.ask \*::before,\.ask \*::after\{animation:none !important;transition:none !important\}/);
  const styles = readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8');
  assert.doesNotMatch(styles, /\.ask-(card|form|answer|suggestions)/, 'no leftover Ask rules in styles.css');
});

test('saved chats come from the server, never from browser storage', async () => {
  const { readFileSync } = await import('node:fs');
  const source = readFileSync(new URL('../src/ask.jsx', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /sessionStorage|localStorage|indexedDB/, 'a question may quote a memo: keep it on the server only');
  assert.match(source, /chatRequest\('\/ask\/chats'/);
  assert.match(source, /chat \? \{ question: asked, chat_id: chat \}/, 'a follow-up names its chat so the server sends the earlier turns');
  assert.doesNotMatch(source, /addAskHistory|AskHistory/);
});

test('an answer reopened from the list says it is from earlier', () => {
  const html = renderToStaticMarkup(React.createElement(ask.AskAnswer, { answer: { status: 'clarify',
    clarifying_question: 'Which trust?' }, question: 'Late share?', earlier: true, openEvidence() {} }));
  assert.match(html, /Saved answer from when it was asked\. Ask it again for the latest data\./);
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(ask.AskAnswer, { answer: { status: 'clarify',
    clarifying_question: 'Which trust?' }, openEvidence() {} })), /Saved answer/);
});

test('the chat list shows each saved chat with its size and day, marks the open one, and offers delete', () => {
  const chats = [{ id: 'a1', title: 'How many loans were over 30 days late for Ally 2019-1 in October 2022?',
    updated_at: '2026-12-18T15:40:00+00:00', questions: 2 },
  { id: 'b2', title: 'Late share for CarMax 2019-1 in July 2022', updated_at: '2026-12-17T10:00:00+00:00', questions: 1 }];
  const render = (props) => renderToStaticMarkup(React.createElement(ask.ChatList, { chats, current: 'a1',
    onNew() {}, onOpen() {}, onDelete() {}, ...props }));
  const html = render();
  assert.match(html, /<li class="current"><button type="button" class="ask-chat-open" aria-current="true">/);
  assert.match(html, /<span class="ask-chat-meta">2 questions · Dec 18<\/span>/);
  assert.match(html, /<span class="ask-chat-meta">1 question · Dec 17<\/span>/);
  assert.match(html, /aria-label="Delete chat: Late share for CarMax 2019-1 in July 2022"/);
  assert.equal((html.match(/class="ask-chat-delete"/g) ?? []).length, 2);
  assert.doesNotMatch(html, /<form|type="submit"/);
  assert.match(render({ chats: [] }), /No saved chats yet\. Your questions are kept here, visible only to you\./);
  assert.match(render({ chats: null }), /Loading…/);
  assert.match(render({ error: 'API returned HTTP 500.' }), /Saved chats could not load\. API returned HTTP 500\./);
  assert.match(render({ disabled: true }), /<button type="button" class="primary ask-new-chat" disabled="">/);
});
