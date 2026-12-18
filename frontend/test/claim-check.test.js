import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

// Claim check card on the Credit memo page (#73), rendered with Vite SSR; no server or model needed.
let server, mod;
before(async () => {
  server = await createServer({ configFile: false, server: { middlewareMode: true, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
  mod = await server.ssrLoadModule('/src/claim-check.jsx');
});
after(async () => { await server?.close(); });

const noOpen = () => assert.fail('render must not open evidence');
const claim = (fields) => ({ status: 'checked', source: 'rules', suggested_wording: null, clarifying_question: null,
  manual_review: false, evidence_ids: [], reason: 'reason', ...fields });
const report = (claims, fields = {}) => ({ snapshot_id: 'run-1', checked_at: '2026-12-14T00:00:00Z', mode: 'rules+model',
  not_checked: 0, context: { cik: '1762278', trust: 'CarMax 2019-1', period: '2022-07' }, claims, ...fields });

function card(check, currentText = 'memo') {
  return renderToStaticMarkup(React.createElement(mod.ClaimCheckCard, { check, currentText, openEvidence: noOpen }));
}

test('each verdict gets its label, reason, wording and evidence buttons', () => {
  const html = card({ busy: false, error: '', text: 'memo', report: report([
    claim({ sentence: 'The late balance fell in July 2022.', verdict: 'supported',
      evidence_ids: ['run-1:1762278:2022-06:late_balance', 'run-1:1762278:2022-07:late_balance'] }),
    claim({ sentence: 'The late balance rose in July 2022.', verdict: 'contradicted',
      suggested_wording: 'The late balance fell from $1 to $0.' }),
    claim({ sentence: 'Delinquencies worsened.', verdict: 'ambiguous' }),
    claim({ sentence: 'The pool balance fell.', verdict: 'insufficient_evidence', manual_review: true, source: 'none' }),
    claim({ sentence: 'Two values.', verdict: 'insufficient_evidence', status: 'clarify', source: 'llm',
      clarifying_question: 'Which measure do you mean?' }),
  ]) });
  assert.match(html, /Claim check/);
  assert.match(html, /Advice only\. The checker never changes or approves the memo/);
  assert.match(html, /Trust: CarMax 2019-1 \(selected on the Trust dashboard\)<br\/>/);
  assert.match(html, /Month: from each sentence \(July 2022 if a sentence names no month\)/);
  assert.doesNotMatch(html, /Checked against/);
  for (const [label, tone] of [['Supported', 'reconciled'], ['Contradicted', 'not_reconciled'],
    ['Ambiguous', 'unverified_inputs'], ['Needs clarification', 'unverified_inputs']]) {
    assert.match(html, new RegExp(`class="badge ${tone}">${label}<`));
  }
  assert.match(html, /class="badge insufficient">Insufficient evidence</);
  // The insufficient-evidence sentence gets a red "How to fix" line; the clarifying question does not.
  assert.equal(html.match(/class="claim-fix"/g)?.length, 1);
  assert.match(html, /Suggested wording: The late balance fell from \$1 to \$0\. <button type="button" class="secondary">Copy<\/button>/);
  assert.equal((html.match(/>Copy</g) ?? []).length, 1, 'only suggested wording gets a Copy button');
  assert.match(html, /<strong>1 supported · 1 contradicted · 1 ambiguous · 1 needs review · 1 needs clarification<\/strong>/);
  assert.match(html, /Question: Which measure do you mean\?/);
  assert.match(html, /Needs manual review\./);
  assert.match(html, /<button class="figure">Balance over 30 days late · June 2022<\/button>/);
  assert.match(html, /<button class="figure">Balance over 30 days late · July 2022<\/button>/);
  assert.doesNotMatch(html, /Rules only|Out of date|model limit/);
});

test('rules-only mode, the model limit and an edited memo are labelled', () => {
  const html = card({ busy: false, error: '', text: 'old text',
    report: report([claim({ sentence: 'S.', verdict: 'supported' })], { mode: 'rules_only', not_checked: 2 }) }, 'new text');
  assert.match(html, /Rules only: sentences the rules cannot read need manual review\./);
  assert.match(html, /2 sentences reached the model limit/);
  assert.match(html, /<strong>Out of date:<\/strong> the memo text, its attached figures, the trust or the month changed since this check\./);
});

test('loading, error and nothing-yet states', () => {
  assert.equal(card({ busy: false, error: '', report: null, text: null }), '');
  assert.match(card({ busy: true, error: '', report: null, text: null }), /role="status">Checking the memo’s claims/);
  assert.match(card({ busy: false, error: 'Another claim check is running. Try again shortly.', report: null, text: null }),
    /role="alert">Another claim check is running/);
  assert.match(card({ busy: false, error: '', text: 'memo', report: report([]) }), /No sentences to check\./);
});

test('the button needs memo text and a selected trust and month', () => {
  const button = (props) => renderToStaticMarkup(React.createElement(mod.CheckClaimsButton, {
    check: { busy: false }, run: () => assert.fail('render must not run a check'),
    text: 'The late balance fell.', trust: { trust_id: '1762278', name: 'CarMax' }, period: '2022-07', ...props }));
  assert.doesNotMatch(button({}), /disabled/);
  assert.match(button({ text: '  ' }), /disabled/);
  assert.match(button({ trust: undefined }), /disabled.*Choose a trust on the Trust dashboard/);
  assert.match(button({ check: { busy: true } }), /disabled[^>]*>Checking claims…/);
  assert.match(button({ disabled: true }), /disabled/);
});

test('evidence labels read the month and measure from the end of the ID', () => {
  assert.equal(mod.evidenceLabel('run:with:colons:1762278:2022-07:late_share_report_basis_pct'),
    'Late share · report basis · July 2022');
});

test('the summary counts verdicts and leaves out empty groups', () => {
  assert.equal(mod.claimSummary([claim({ verdict: 'supported' }), claim({ verdict: 'contradicted' }),
    claim({ verdict: 'insufficient_evidence', manual_review: true })]), '1 supported · 1 contradicted · 1 needs review');
  assert.equal(mod.claimSummary([claim({ verdict: 'supported' }), claim({ verdict: 'supported' })]), '2 supported');
  assert.equal(mod.claimSummary([]), '');
});

test('Copy writes exactly the suggested wording to the clipboard and reports failures', async () => {
  const written = [];
  assert.equal(await mod.copyText('The late share rose.', { writeText: async (text) => { written.push(text); } }), 'Copied');
  assert.deepEqual(written, ['The late share rose.']);
  assert.equal(await mod.copyText('x', { writeText: async () => { throw new Error('denied'); } }), 'Copy failed');
  assert.equal(await mod.copyText('x', undefined), 'Copy failed');
});

test('Check claims shows the 5,000-character limit and is disabled only above it', () => {
  const button = (text) => renderToStaticMarkup(React.createElement(mod.CheckClaimsButton, {
    check: { busy: false }, run: () => assert.fail('render must not run a check'),
    text, trust: { trust_id: '1762278', name: 'CarMax' }, period: '2022-07' }));
  const atLimit = button('a'.repeat(5000));
  assert.doesNotMatch(atLimit, /disabled|characters/);
  const over = button('a'.repeat(5001));
  assert.match(over, /<button type="button" class="secondary" disabled="">Check claims<\/button>/);
  assert.match(over, /Check claims works on up to 5,000 characters;\s+this memo has 5,001\. Shorten it to check it\./);
  assert.doesNotMatch(button('a'.repeat(4999)), /disabled|characters/, 'enabled again after shortening');
  assert.doesNotMatch(button('  ' + 'a'.repeat(5000) + '  \n'), /disabled/, 'surrounding spaces are not counted, as in the API');
});

test('a memo over the check limit can still be saved', async () => {
  const { MemoWorkspace } = await server.ssrLoadModule('/src/memo.jsx');
  const render = (text) => renderToStaticMarkup(React.createElement(MemoWorkspace, {
    account: { name: 'Analyst', roleId: 'analyst' }, measures: [], openEvidence: noOpen,
    trust: { trust_id: '1762278', name: 'CarMax' }, period: '2022-07',
    initialMemo: { title: 'Memo', text, citations: [], revision: 1, status: 'draft', history: [] } }));
  const saveButton = (html) => html.match(/<button[^>]*>Save draft<\/button>/)[0];
  const short = render('The late balance fell.'), long = render('a'.repeat(5001));
  assert.match(long, /Check claims works on up to 5,000 characters/);
  assert.equal(saveButton(long), saveButton(short), 'Save draft does not depend on the check limit');
  assert.match(long, new RegExp('>' + 'a'.repeat(5001) + '</textarea>'), 'the memo text is not cut off');
});

test('the card says when the trust came from the memo’s attached figures', () => {
  const checked = { busy: false, error: '', text: 'memo', report: report([claim({ sentence: 'x', verdict: 'supported' })]) };
  assert.match(card({ ...checked, basis: { source: 'memo', mixed: false } }),
    /Trust: CarMax 2019-1 \(from the memo’s attached figures\)<br\/>/);
  assert.doesNotMatch(card({ ...checked, basis: { source: 'memo', mixed: false } }), /another trust/);
  assert.match(card({ ...checked, basis: { source: 'memo', mixed: true } }),
    /Some attached figures are from another trust\. Every sentence was checked against CarMax 2019-1\./);
  assert.match(card({ ...checked, basis: { source: 'dashboard', mixed: false } }), /\(selected on the Trust dashboard\)/);
});

test('Check claims sends the trust, month, basis and what it checked against', () => {
  const calls = [];
  const trust = { trust_id: '1762278', name: 'CarMax Auto Owner Trust 2019-1' };
  const basis = { source: 'memo', mixed: false };
  const citations = [{ id: '1762278:2022-07:late_share' }, { id: '1762278:2022-06:late_balance' }];
  const tree = mod.CheckClaimsButton({ check: { busy: false }, run: (...args) => calls.push(args),
    text: 'The late balance fell.', trust, period: '2022-07', basis, citations });
  const button = React.Children.toArray(tree.props.children).find((item) => item.type === 'button');
  button.props.onClick();
  assert.deepEqual(calls, [['The late balance fell.', trust, '2022-07', basis, mod.checkTarget(trust, '2022-07', citations)]]);
  assert.equal(mod.checkTarget(trust, '2022-07', citations), mod.checkTarget(trust, '2022-07', [...citations].reverse()),
    'the order of the figures does not matter');
});

// PR #87 review: a result is current only for the text, trust, month and attached figures it checked.
test('changing only the attached figures, trust or month marks an earlier check out of date', () => {
  const carmax = { trust_id: '1762278', name: 'CarMax Auto Owner Trust 2019-1' };
  const ally = { trust_id: '1763799', name: 'Ally Auto Receivables Trust 2019-1' };
  const julyShare = { id: '1762278:2022-07:late_share' };
  const text = 'The late share rose.';
  // The target is the one taken when Check claims was pressed, so a reply that arrives after the
  // figures changed is still compared with the CarMax figures it actually checked.
  const carmaxCheck = { busy: false, error: '', text, basis: { source: 'memo', mixed: false },
    target: mod.checkTarget(carmax, '2022-07', [julyShare]), report: report([claim({ sentence: text, verdict: 'supported' })]) };
  const render = (check, currentTarget) => renderToStaticMarkup(React.createElement(mod.ClaimCheckCard,
    { check, currentText: text, currentTarget, openEvidence: noOpen }));

  assert.doesNotMatch(render(carmaxCheck, mod.checkTarget(carmax, '2022-07', [julyShare])), /Out of date/,
    'unchanged inputs stay current');
  const allyAugust = mod.checkTarget(ally, '2022-08', [{ id: '1763799:2022-08:late_share' }]);
  const changes = {
    'CarMax figure replaced by an Ally August 2022 figure': allyAugust,
    'month only': mod.checkTarget(carmax, '2022-08', [{ id: '1762278:2022-08:late_share' }]),
    'another figure for the same trust and month': mod.checkTarget(carmax, '2022-07', [{ id: '1762278:2022-07:late_balance' }]),
    'a figure added': mod.checkTarget(carmax, '2022-07', [julyShare, { id: '1762278:2022-07:late_count' }]),
  };
  for (const [change, now] of Object.entries(changes)) {
    const html = render(carmaxCheck, now);
    assert.match(html, /<strong>Out of date:<\/strong>/, change);
    assert.match(html, />Supported</, `${change}: the old verdict is still shown, marked out of date`);
  }

  // Checking again stores Ally's target with Ally's result, so the warning goes away.
  const allyCheck = { ...carmaxCheck, target: allyAugust, report: report([claim({ sentence: text, verdict: 'contradicted' })],
    { context: { cik: '1763799', trust: 'Ally 2019-1', period: '2022-08' } }) };
  const html = render(allyCheck, allyAugust);
  assert.doesNotMatch(html, /Out of date/);
  assert.match(html, /Trust: Ally 2019-1 \(from the memo’s attached figures\)/);
  assert.match(html, /Month: from each sentence \(August 2022 if a sentence names no month\)/);
  assert.match(html, />Contradicted</);
});

test('a reopened memo is checked against its own trust while the dashboard shows another', async () => {
  const { MemoWorkspace } = await server.ssrLoadModule('/src/memo.jsx');
  const carmax = { trust_id: '1762278', name: 'CarMax Auto Owner Trust 2019-1', periods: ['2022-06', '2022-07'] };
  const ally = { trust_id: '1763799', name: 'Ally Auto Receivables Trust 2019-1', periods: ['2022-10'] };
  const memo = { id: 'm1', title: 'Memo', text: 'The late share rose in July 2022.', revision: 1, status: 'draft', history: [],
    reviewers: [], approvals: [], citations: [{ id: '1762278:2022-07:late_share', measure: 'late_share', period: '2022-07',
      value: 5.9794, unit: 'percent', status: 'reconciled' }] };
  const render = (props) => renderToStaticMarkup(React.createElement(MemoWorkspace, {
    account: { name: 'Analyst', roleId: 'analyst' }, measures: [], openEvidence: noOpen, initialMemo: memo,
    getToken: async () => 'token', trusts: [ally, carmax], onUseTrust: () => {}, ...props }));
  const checkButton = (html) => html.match(/<button[^>]*>Check claims<\/button>/)[0];
  const analyst = render({ trust: ally, period: '2022-10' });
  assert.match(analyst, /The attached figures are from CarMax Auto Owner Trust 2019-1\. The Trust dashboard shows Ally Auto Receivables Trust 2019-1\./);
  assert.match(analyst, />Use CarMax Auto Owner Trust 2019-1<\/button>/);
  assert.match(analyst, /Choose a figure from Ally Auto Receivables Trust 2019-1/);
  assert.doesNotMatch(checkButton(analyst), /disabled/);
  assert.doesNotMatch(render({ trust: carmax, period: '2022-07' }), /The attached figures are from/, 'no note when they match');
  assert.doesNotMatch(checkButton(render({ trust: undefined, period: undefined })), /disabled/, 'checkable before the trust list loads');
  const reviewer = render({ trust: ally, period: '2022-10', account: { name: 'Reviewer', roleId: 'reviewer', userId: 'r1' },
    initialMemo: { ...memo, status: 'submitted', reviewers: ['r1'] } });
  assert.doesNotMatch(reviewer, /The attached figures are from|>Use /, 'a reviewer cannot attach figures, so no switch');
  assert.doesNotMatch(checkButton(reviewer), /disabled/);
});

test('Ask about this appears on sentences with evidence and carries a question about their figures (#80)', () => {
  const asked = [];
  const props = (onAsk) => ({ stale: false, openEvidence: noOpen, onAsk, report: report([
    claim({ sentence: 'The late balance fell in July 2022.', verdict: 'supported',
      evidence_ids: ['run-1:1762278:2022-06:late_balance', 'run-1:1762278:2022-07:late_balance'] }),
    claim({ sentence: 'The ending pool balance fell.', verdict: 'insufficient_evidence', manual_review: true, source: 'none' }),
  ]) });
  const html = renderToStaticMarkup(React.createElement(mod.ClaimResults, props((q) => asked.push(q))));
  assert.equal((html.match(/>Ask about this</g) ?? []).length, 1, 'only the sentence with evidence gets the button');
  assert.match(html, /title="How did the late balance for CarMax 2019-1 change from June 2022 to July 2022\?">Ask about this/);
  assert.deepEqual(asked, [], 'rendering never asks');
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(mod.ClaimResults, props(undefined))), /Ask about this/);
});

// PR #81 review: correct wording only from reconciled figures that match the claim's trust, month and measure.
test('correct wording comes only from a matching reconciled figure', () => {
  const july = 'run-1:1762278:2022-07:late_balance';
  const insufficient = claim({ sentence: 'Late balance changed.', verdict: 'insufficient_evidence', evidence_ids: [july] });
  const figure = (id, status) => ({ id, measure: id.split(':')[3], period: id.split(':')[2], value: '1000', unit: 'USD', status });
  function render(citations, claims = [insufficient]) {
    return renderToStaticMarkup(React.createElement(mod.ClaimCheckCard, {
      check: { busy: false, error: '', report: report(claims), text: 'memo' }, currentText: 'memo', openEvidence: noOpen, onAsk: () => {}, citations }));
  }
  for (const status of ['held', 'not_reconciled', 'unverified_inputs', 'reported', undefined]) {
    const html = render([figure(july, status)]);
    assert.doesNotMatch(html, /claim-wordings/, `no correction for ${status}`);
    assert.doesNotMatch(html, />Copy</, `no Copy button for ${status}`);
  }
  for (const other of ['run-1:9999999:2022-07:late_balance', 'run-1:1762278:2022-06:late_balance', 'run-1:1762278:2022-07:late_count']) {
    assert.doesNotMatch(render([figure(other, 'reconciled')]), /claim-wordings/, `no correction for unrelated ${other}`);
  }
  // A claim the checker tied to no figure gets guidance only.
  assert.doesNotMatch(render([figure(july, 'reconciled')], [{ ...insufficient, evidence_ids: [] }]), /claim-wordings/);
  // A previous snapshot may contain a different amount for the same figure.
  assert.doesNotMatch(render([figure('run-0:1762278:2022-07:late_balance', 'reconciled')]), /claim-wordings|>Copy</);
  const html = render([figure(july, 'reconciled')]);
  assert.match(html, />Ask about this</);
  assert.match(html, /In July 2022, loans more than 30 days late owed \$1,000\.00\./);
  assert.equal((html.match(/>Copy</g) ?? []).length, 1);
});
