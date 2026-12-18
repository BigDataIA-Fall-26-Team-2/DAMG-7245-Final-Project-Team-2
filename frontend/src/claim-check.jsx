import React, { useEffect, useRef, useState } from 'react';
import { monthLabel, names, readApi } from './evidence.js';
import { questionForClaim } from './ask-suggestions.js';
import { correctionsFor } from './memo-helpers.js';

// Advisory claim check for the Credit memo page (#73). It only shows verdicts: it never saves,
// submits, approves or rejects the memo, and its results are not stored.

const verdicts = {
  supported: ['Supported', 'reconciled'],
  contradicted: ['Contradicted', 'not_reconciled'],
  ambiguous: ['Ambiguous', 'unverified_inputs'],
  insufficient_evidence: ['Insufficient evidence', 'insufficient'],
};

export function verdictBadge(claim) {
  return claim.status === 'clarify' ? ['Needs clarification', 'unverified_inputs'] : verdicts[claim.verdict] ?? [claim.verdict, ''];
}

// "1 supported · 1 contradicted · 1 needs review": insufficient evidence and manual review count as
// needs review; a clarifying question is counted on its own.
export function claimSummary(claims) {
  const counts = new Map();
  for (const claim of claims) {
    const key = claim.status === 'clarify' ? 'needs clarification'
      : claim.verdict === 'insufficient_evidence' || claim.manual_review ? 'needs review' : claim.verdict;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return ['supported', 'contradicted', 'ambiguous', 'needs review', 'needs clarification']
    .filter((key) => counts.has(key)).map((key) => counts.get(key) + ' ' + key).join(' · ');
}

// Copies text to the clipboard and nothing else: the memo is never edited.
export async function copyText(text, clipboard = globalThis.navigator?.clipboard) {
  try {
    await clipboard.writeText(text);
    return 'Copied';
  } catch {
    return 'Copy failed';
  }
}

export function CopyButton({ text }) {
  const [state, setState] = useState('');
  async function copy() {
    setState(await copyText(text));
    setTimeout(() => setState(''), 2000);
  }
  return <>
    <button type="button" className="secondary" onClick={copy}>Copy</button>
    {state && <span role="status" className="muted"> {state}</span>}
  </>;
}

export function evidenceLabel(id) {
  const [period, measure] = id.split(':').slice(-2);
  return (names[measure] ?? measure) + ' · ' + monthLabel(period);
}

// What a check ran against besides the text: the trust, the default month and the attached figures.
// If any of them changes, the earlier result is out of date (PR #87 review).
export function checkTarget(trust, period, citations = []) {
  return JSON.stringify([trust?.trust_id ?? null, period ?? null, citations.map((item) => item.id).sort()]);
}

export function useClaimCheck(getToken, onReport) {
  const [state, setState] = useState({ busy: false, error: '', report: null, text: null, basis: null, target: null });
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);

  // basis says where the trust came from: 'memo' (the attached figures) or 'dashboard' (the default).
  // target is checkTarget() taken when the button was pressed, so a reply that arrives after the
  // figures changed is still compared with what was actually checked.
  async function run(text, trust, period, basis = { source: 'dashboard', mixed: false }, target = checkTarget(trust, period)) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setState((current) => ({ ...current, busy: true, error: '' }));
    try {
      const report = await readApi('/memo/check', controller.signal, getToken, { text, cik: trust.trust_id, period });
      if (!controller.signal.aborted) {
        setState({ busy: false, error: '', report, text, basis, target });
        onReport?.(report);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setState((current) => ({ ...current, busy: false, error: failure.message }));
    } finally {
      active.current = null;
    }
  }
  return [state, run];
}

// The API's limit (api/claims.py MAX_CHARS), counted the same way: after trimming. The memo itself can be
// longer (20,000 characters); only checking is unavailable, and nothing is cut off (PR #78 review).
export const MAX_CHECK_CHARS = 5000;

export function CheckClaimsButton({ check, run, text, trust, period, basis, citations = [], disabled }) {
  const length = text.trim().length;
  const tooLong = length > MAX_CHECK_CHARS;
  return <>
    <button type="button" className="secondary" disabled={disabled || check.busy || !length || tooLong || !trust || !period}
      onClick={() => run(text, trust, period, basis, checkTarget(trust, period, citations))}>{check.busy ? 'Checking claims…' : 'Check claims'}</button>
    {!trust && <span className="muted">Choose a trust on the Trust dashboard to check claims.</span>}
    {tooLong && <span className="muted" role="status">Check claims works on up to {MAX_CHECK_CHARS.toLocaleString('en-US')} characters;
      this memo has {length.toLocaleString('en-US')}. Shorten it to check it.</span>}
  </>;
}

// currentTarget is checkTarget() for the memo as it is now; leave it out to compare the text only.
export function ClaimCheckCard({ check, currentText, currentTarget, openEvidence, onAsk, citations = [] }) {
  if (!check.busy && !check.error && !check.report) return null;
  const { report } = check;
  const stale = currentText !== check.text || (currentTarget !== undefined && currentTarget !== check.target);
  return <section className="card claim-check" aria-labelledby="claim-check-title">
    <h2 id="claim-check-title">Claim check</h2>
    <p className="muted">Advice only. The checker never changes or approves the memo. A reviewer approves memo claims.</p>
    {check.busy && <p role="status">Checking the memo’s claims against the filing evidence…</p>}
    {check.error && <p role="alert">{check.error}</p>}
    {report && <ClaimResults report={report} basis={check.basis} stale={stale} openEvidence={openEvidence} onAsk={onAsk} citations={citations} />}
  </section>;
}

export function ClaimResults({ report, basis, stale, openEvidence, onAsk, citations = [] }) {
  return <div aria-live="polite">
    {report.claims.length > 0 && <p><strong>{claimSummary(report.claims)}</strong></p>}
    <p>Trust: {report.context.trust} ({basis?.source === 'memo' ? 'from the memo’s attached figures' : 'selected on the Trust dashboard'})<br />
      Month: from each sentence ({monthLabel(report.context.period)} if a sentence names no month)</p>
    {basis?.mixed && <p className="muted">Some attached figures are from another trust. Every sentence was checked against {report.context.trust}.</p>}
    {stale && <p role="status"><strong>Out of date:</strong> the memo text, its attached figures, the trust or the month changed since this check. Check again to update the verdicts.</p>}
    {report.mode === 'rules_only' && <p className="muted">Rules only: sentences the rules cannot read need manual review.</p>}
    {report.not_checked > 0 && <p className="muted">{report.not_checked} sentence{report.not_checked === 1 ? '' : 's'} reached the model limit for one check and need manual review.</p>}
    {!report.claims.length && <p>No sentences to check.</p>}
    <ol className="memo-history">{report.claims.map((claim, index) => {
      const [label, tone] = verdictBadge(claim);
      const question = onAsk && questionForClaim(claim, report.context.trust);
      const wordings = correctionsFor(claim, citations);
      return <li key={index}>
        <p><q>{claim.sentence}</q> <span className={'badge ' + tone}>{label}</span></p>
        <p className="muted">{claim.reason}</p>
        {claim.clarifying_question && <p>Question: {claim.clarifying_question}</p>}
        {claim.suggested_wording && <p>Suggested wording: {claim.suggested_wording} <CopyButton text={claim.suggested_wording} /></p>}
        {claim.verdict === 'insufficient_evidence' && claim.status !== 'clarify' && !claim.suggested_wording && <>
          <p className="claim-fix">How to fix: name a month and a figure that this trust has checked evidence for, or attach that figure and reword the sentence to match it.</p>
          {wordings.length > 0 && <div className="claim-wordings"><p>Correct wording from matching reconciled evidence:</p>
            <ul>{wordings.map((text) => <li key={text}>{text} <CopyButton text={text} /></li>)}</ul></div>}
        </>}
        {claim.manual_review && <p className="muted">Needs manual review.</p>}
        {claim.evidence_ids.length > 0 && <ul className="citation-list">{claim.evidence_ids.map((id) => <li key={id}>
          <button className="figure" onClick={(event) => openEvidence(id, event.currentTarget)}>{evidenceLabel(id)}</button>
        </li>)}</ul>}
        {question && <p><button type="button" className="secondary" title={question}
          onClick={() => onAsk(question)}>Ask about this</button></p>}
      </li>;
    })}</ol>
  </div>;
}
