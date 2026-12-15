import React, { useEffect, useRef, useState } from 'react';
import { monthLabel, readApi } from './evidence.js';
import { formatAskCell, suggestedQuestion } from './ask-format.js';

export function AskData({ getToken, openEvidence, trust, period, freshness }) {
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);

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
    <AskTiming scope={answer ? "answer publication" : "selected trust"} checkedAt={answer?.checked_at ?? freshness?.checked_at} latestPeriod={answer?.latest_period ?? freshness?.latest_period} />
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
    {busy && <p role="status">Checking the question and running the query…</p>}
    {error && <p role="alert">{error}</p>}
    {answer && <AskAnswer answer={answer} openEvidence={openEvidence} />}
  </section>;
}

export function AskAnswer({ answer, openEvidence }) {
  return <div className="ask-answer" aria-live="polite">
      <p>{answer.clarifying_question || answer.message}</p>
      {answer.status === 'answered' && <>
        {answer.rows.length > 0 ? <div className="table-scroll"><table>
          <caption>Query results</caption>
          <thead><tr>{answer.columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead>
          <tbody>{answer.rows.map((row, index) => <tr key={index}>{row.map((value, column) => <td key={column}>
            {formatAskCell(value, column, row, answer.columns, answer.sql)}
          </td>)}</tr>)}</tbody>
        </table></div> : <p>No rows matched this question.</p>}
        {answer.truncated && <p>Showing the first {answer.rows.length} results.</p>}
        {answer.evidence_ids.length > 0 && <details><summary>Filing evidence ({answer.evidence_ids.length})</summary>
          <ul>{answer.evidence_ids.map((id) => <li key={id}><button className="figure" onClick={(event) =>
            openEvidence(answer.snapshot_id + ':' + id.replace(/:late_share$/, ':late_share_report_basis_pct'), event.currentTarget)}>{id}</button></li>)}</ul>
        </details>}
        {answer.definitions.length > 0 && <details><summary>Measure definitions</summary><ul>
          {answer.definitions.map((item, index) => <li key={index}><strong>{item.measure}</strong> {item.definition} {item.formula}</li>)}
        </ul></details>}
        {answer.sql && <details><summary>SQL that ran</summary><pre>{answer.sql}</pre></details>}
      </>}
    </div>;
}

export function AskTiming({ checkedAt, latestPeriod, scope = 'selected trust' }) {
  return <p className="muted">{checkedAt && latestPeriod
    ? `Latest reporting period for ${scope}: ${monthLabel(latestPeriod)}. Evidence checked: ${new Date(checkedAt).toLocaleString('en-US', { timeZone: 'UTC' })} UTC.`
    : 'Data timing is unavailable while the publication loads.'}</p>;
}
