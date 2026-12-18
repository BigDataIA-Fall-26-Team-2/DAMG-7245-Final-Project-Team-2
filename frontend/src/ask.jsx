import React, { useEffect, useRef, useState } from 'react';
import { monthLabel, readApi } from './evidence.js';
import { askMeasureLabel, columnLabel, dashboardEvidenceId, displayAskCell, plainWords, suggestedQuestion,
  visibleColumns } from './ask-format.js';
import { suggestQuestions } from './ask-suggestions.js';
import { evidenceLabel } from './claim-check.jsx';

export function AskData({ getToken, openEvidence, trust, period, freshness, claimReport, askRequest }) {
  const [question, setQuestion] = useState(askRequest?.question ?? '');
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => { if (askRequest?.question) setQuestion(askRequest.question); }, [askRequest]);
  const suggestions = suggestQuestions({ report: claimReport, trust, period });

  async function submit(event) {
    event.preventDefault();
    if (active.current || !question.trim() || !getToken) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    setAnswer(null);
    try {
      const result = await readApi('/ask', controller.signal, getToken, { question: question.trim() });
      if (!controller.signal.aborted) setAnswer(result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <section className="card ask-card" aria-labelledby="ask-title">
    <h1 id="ask-title">Ask the Data</h1>
    <p className="muted">Ask about a trust, a reporting month, or why a figure was held. Include the trust and period in each question.</p>
    <AskTiming scope={answer ? "answer" : "trust"} checkedAt={answer?.checked_at ?? freshness?.checked_at} latestPeriod={answer?.latest_period ?? freshness?.latest_period} />
    {!getToken && <p role="status">Sign in with Clerk to ask a question.</p>}
    <form className="ask-form" onSubmit={submit}>
      <label>Your question<textarea maxLength={500} rows={3} value={question} disabled={busy || !getToken}
        onChange={(event) => setQuestion(event.target.value)} /></label>
      <div className="ask-actions">
        <button className="primary" disabled={!getToken || busy || !question.trim()}>Run question</button>
        {trust && period && <button type="button" className="secondary" disabled={busy || !getToken}
          onClick={() => setQuestion(suggestedQuestion(trust.name, period))}>Use selected trust and month</button>}
      </div>
    </form>
    {!answer && <SuggestedQuestions suggestions={suggestions} disabled={busy} onPick={setQuestion} />}
    {busy && <p role="status">Checking the question and running the query…</p>}
    {error && <p role="alert">{error}</p>}
    {answer && <AskAnswer answer={answer} openEvidence={openEvidence} />}
    {answer && <SuggestedQuestions suggestions={suggestions} disabled={busy} onPick={setQuestion} related />}
  </section>;
}

// Buttons that fill the question box; they never run a question (#80). Under the question box before
// any answer; below the answer, as "Related questions", once one is showing.
export function SuggestedQuestions({ suggestions, disabled, onPick, related = false }) {
  if (!suggestions.questions.length) return null;
  return <div className="ask-suggestions">
    {related && <h2 className="ask-suggestions-title">Related questions</h2>}
    <p className="muted">{suggestions.source === 'claims'
      ? `Suggested from your last claim check (${suggestions.trust}). Select one to edit it, then run it.`
      : 'Example questions. Select one to edit it, then run it.'}</p>
    <div className="ask-actions">{suggestions.questions.map((item) => <button type="button" className="secondary" key={item}
      disabled={disabled} onClick={() => onPick(item)}>{item}</button>)}</div>
  </div>;
}

export function AskAnswer({ answer, openEvidence }) {
  const shown = answer.status === 'answered' ? visibleColumns(answer) : [];
  const evidenceColumn = answer.columns?.indexOf('evidence_id') ?? -1;
  const trusts = new Map((answer.definitions ?? []).filter((item) => item.cik).map((item) => [item.cik, item.trust]));
  const label = (id) => (trusts.size > 1 && trusts.has(id.split(':')[0]) ? trusts.get(id.split(':')[0]) + ' · ' : '')
    + evidenceLabel(dashboardEvidenceId(answer.snapshot_id, id));
  const evidenceButton = (id) => <button className="figure" onClick={(event) =>
    openEvidence(dashboardEvidenceId(answer.snapshot_id, id), event.currentTarget)}>{label(id)}</button>;
  return <div className="ask-answer" aria-live="polite">
      {answer.status === 'answered'
        ? <>{answer.answer_line && <p><strong>{answer.answer_line}</strong></p>}
          <p className="muted">From verified evidence only (reconciled numbers).</p></>
        : <p>{answer.clarifying_question || answer.message}</p>}
      {answer.status === 'answered' && <>
        {answer.rows.length > 0 ? <div className="table-scroll"><table>
          <caption>Query results</caption>
          <thead><tr>{shown.map((index) => <th scope="col" key={index}>{columnLabel(answer.columns[index])}</th>)}</tr></thead>
          <tbody>{answer.rows.map((row, rowIndex) => <tr key={rowIndex}>{shown.map((index) => <td key={index}>
            {index === evidenceColumn && row[index] ? evidenceButton(String(row[index]))
              : displayAskCell(row[index], index, row, answer.columns, answer.sql)}
          </td>)}</tr>)}</tbody>
        </table></div> : <p>No rows matched this question.</p>}
        {answer.truncated && <p>Showing the first {answer.rows.length} results.</p>}
        {answer.evidence_ids.length > 0 && <details><summary>Filing evidence ({answer.evidence_ids.length})</summary>
          <ul>{answer.evidence_ids.map((id) => <li key={id}>{evidenceButton(id)}</li>)}</ul>
        </details>}
        {answer.definitions.length > 0 && <details><summary>Measure definitions</summary><ul>
          {answer.definitions.map((item, index) => <li key={index}>
            <strong>{item.trust ? item.trust + ' · ' : ''}{item.label ?? askMeasureLabel(item.measure)}</strong>
            {': '}<LinkedText text={plainWords(item.definition)} />
            {item.formula && <> <span className="muted">Formula: {plainWords(item.formula)}.</span></>}
          </li>)}
        </ul></details>}
        {answer.sql && <details><summary>SQL that ran</summary><pre>{answer.sql}</pre></details>}
      </>}
    </div>;
}

// SEC links inside a definition: "424B5 filed 2019-01-18, https://www.sec.gov/..." becomes the link
// "424B5 filed 2019-01-18" (the URL is not repeated). A bare SEC URL becomes the link "filing".
const filedLink = /(\b[0-9A-Z][0-9A-Z/-]{1,9} filed \d{4}-\d{2}-\d{2}),?\s+(https:\/\/(?:www\.)?sec\.gov\/[^\s),;]+)/;
const secLink = /(https:\/\/(?:www\.)?sec\.gov\/[^\s),;]+)/;
const link = (key, href, label) => <a key={key} href={href} target="_blank" rel="noreferrer">{label}</a>;
export function LinkedText({ text }) {
  const parts = String(text ?? '').split(filedLink);           // text, label, url, text, label, url, ...
  return <>{parts.flatMap((part, index) => index % 3 === 1 ? [link(index, parts[index + 1], part)]
    : index % 3 === 2 ? []
    : part.split(secLink).map((piece, j) => j % 2 === 1 ? link(index + '-' + j, piece, 'filing') : piece))}</>;
}

const checkedDate = (checkedAt) => new Date(checkedAt).toLocaleDateString('en-US',
  { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' });

export function AskTiming({ checkedAt, latestPeriod, scope = 'trust' }) {
  return <p className="muted">{checkedAt && latestPeriod
    ? `${scope === 'answer' ? 'Latest month in the data' : 'Latest month for the selected trust'}: ${monthLabel(latestPeriod)} · Evidence last checked ${checkedDate(checkedAt)}`
    : 'Data timing is unavailable while the publication loads.'}</p>;
}
