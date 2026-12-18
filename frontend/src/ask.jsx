import React, { useEffect, useId, useRef, useState } from 'react';
import { monthLabel, readApi, statuses } from './evidence.js';
import { askMeasureLabel, columnLabel, dashboardEvidenceId, displayAskCell, plainWords, suggestedQuestion,
  visibleColumns } from './ask-format.js';
import { shortTrustName, suggestionGroups } from './ask-suggestions.js';
import { evidenceLabel } from './claim-check.jsx';
import './ask.css';

const questionLimit = 500;
export const askHistoryLimit = 8;

// Questions asked in this workspace, newest first, each with its answer. The Workspace keeps the list in
// memory, so it survives moving between pages but is never written to browser storage (a question may
// quote a memo) and is gone on sign-out or reload. Asking a question again replaces its older entry.
export function addAskHistory(history, entry, limit = askHistoryLimit) {
  return [entry, ...history.filter((item) => item.question !== entry.question)].slice(0, limit);
}

export function AskData({ getToken, openEvidence, trust, period, freshness, claimReport, askRequest, history = [],
  onHistory }) {
  const [question, setQuestion] = useState(askRequest?.question ?? '');
  const [current, setCurrent] = useState(null);       // { id, question, answer, earlier } on screen
  const [error, setError] = useState(null);           // { message, question }
  const [busy, setBusy] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const active = useRef(null);
  const box = useRef(null);
  const result = useRef(null);
  const reveal = useRef(false);
  const boxId = useId();
  const answer = current?.answer;
  const groups = suggestionGroups({ report: claimReport, trust, period });

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => { if (askRequest?.question) pick(askRequest.question); }, [askRequest]);
  useEffect(() => {
    if (!busy) return undefined;
    const started = Date.now();
    setSeconds(0);
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [busy]);
  // Bring a new or reopened answer into view when it is off screen.
  useEffect(() => {
    if (!reveal.current || !result.current) return;
    reveal.current = false;
    const top = result.current.getBoundingClientRect().top;
    if (top >= 0 && top < window.innerHeight * 0.6) return;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    result.current.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
  }, [current]);

  // Suggestions and earlier questions only fill the box; the analyst still chooses to ask (#80).
  function pick(text) {
    setQuestion(text);
    requestAnimationFrame(() => {
      const field = box.current;
      if (!field || field.disabled) return;
      field.focus();
      field.setSelectionRange(field.value.length, field.value.length);
    });
  }

  async function ask(text) {
    const asked = text.trim();
    if (active.current || !asked || !getToken) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(null);
    setCurrent(null);
    try {
      const reply = await readApi('/ask', controller.signal, getToken, { question: asked });
      if (controller.signal.aborted) return;
      const entry = { id: `${Date.now()}`, question: asked, answer: reply };
      reveal.current = true;
      setCurrent(entry);
      onHistory?.((items) => addAskHistory(items, entry));
    } catch (failure) {
      if (!controller.signal.aborted) setError({ message: failure.message, question: asked });
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function onKeyDown(event) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  function show(item) {
    setError(null);
    reveal.current = true;
    setCurrent({ ...item, earlier: true });
  }

  return <section className="ask" aria-labelledby="ask-title">
    <header className="ask-hero">
      <p className="ask-eyebrow"><span className="ask-pulse" aria-hidden="true" />AI agent · answers only from checked filing data</p>
      <h1 id="ask-title">Ask the Data</h1>
      <p className="ask-lede">Ask in plain English about a trust, a reporting month, or why a figure was held.
        Name the trust and the month in your question: the agent does not read the dashboard filters.</p>
      <AskTiming scope={answer ? 'answer' : 'trust'} checkedAt={answer?.checked_at ?? freshness?.checked_at}
        latestPeriod={answer?.latest_period ?? freshness?.latest_period} />
    </header>

    <div className="card ask-composer">
      {!getToken && <p role="status" className="ask-signin">Sign in with Clerk to ask a question.</p>}
      <form onSubmit={(event) => { event.preventDefault(); ask(question); }}>
        <div className="ask-label-row">
          <label htmlFor={boxId}>Your question</label>
          {trust && period && <span className="ask-selection">Dashboard selection:
            <strong> {shortTrustName(trust.name)}</strong> · {monthLabel(period)}</span>}
        </div>
        <textarea id={boxId} ref={box} maxLength={questionLimit} rows={3} value={question} disabled={busy || !getToken}
          placeholder="For example: What was the late share for CarMax 2019-1 in July 2022?" aria-describedby={boxId + '-hint'}
          onChange={(event) => setQuestion(event.target.value)} onKeyDown={onKeyDown} />
        <div className="ask-composer-foot">
          <p className="ask-hint" id={boxId + '-hint'}><kbd>Enter</kbd> to ask · <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line
            <span className={question.length > questionLimit - 50 ? 'ask-count near' : 'ask-count'}>{question.length}/{questionLimit}</span></p>
          <div className="ask-actions">
            {trust && period && <button type="button" className="secondary" disabled={busy || !getToken}
              onClick={() => pick(suggestedQuestion(trust.name, period))}>Use selected trust and month</button>}
            <button className="primary ask-send" disabled={!getToken || busy || !question.trim()}>Ask<span className="ask-send-arrow" aria-hidden="true">→</span></button>
          </div>
        </div>
      </form>
      {!answer && !busy && <SuggestedQuestions groups={groups} onPick={pick} />}
    </div>

    <div ref={result} className="ask-result" aria-live="polite">
      {busy && <AskProgress seconds={seconds} />}
      {answer && <AskAnswer key={current.id} answer={answer} question={current.question} earlier={current.earlier}
        openEvidence={openEvidence} onEdit={() => pick(current.question)} />}
    </div>
    {error && <div className="card ask-error" role="alert">
      <p><strong>The question could not be answered.</strong> {error.message}</p>
      <button type="button" className="secondary" disabled={busy} onClick={() => ask(error.question)}>Try again</button>
    </div>}
    {answer && <div className="card ask-related"><SuggestedQuestions groups={groups} disabled={busy} onPick={pick} related /></div>}
    <AskHistory items={history.filter((item) => item.id !== current?.id)} disabled={busy} onShow={show} onEdit={pick}
      onClear={() => onHistory?.([])} />
  </section>;
}

// Cards that fill the question box; they never run a question (#80). Under the question box before any
// answer; below the answer, as "Related questions", once one is showing.
export function SuggestedQuestions({ groups, disabled, onPick, related = false }) {
  if (!groups.length) return null;
  return <div className="ask-suggestions">
    <div className="ask-suggestions-head">
      <h2 className="ask-suggestions-title">{related ? 'Related questions' : 'Try a question'}</h2>
      <p className="muted">Select one to put it in the box. You can edit it before you ask.</p>
    </div>
    {groups.map((group) => <div className={'ask-group ' + group.source} key={group.source}>
      <h3>{group.title}</h3>
      <ul className="ask-suggestion-list">{group.questions.map((item) => <li key={item}>
        <button type="button" className="ask-suggestion" disabled={disabled} onClick={() => onPick(item)}>
          <span>{item}</span><span className="ask-suggestion-arrow" aria-hidden="true">↗</span>
        </button>
      </li>)}</ul>
    </div>)}
  </div>;
}

// The three things the server does for every question. They pulse in turn while it works; the page does
// not know which one is running, so none is shown as finished.
const progressSteps = ['Reading your question', 'Writing a database query on the checked numbers',
  'Running it and collecting the filing evidence'];

export function AskProgress({ seconds = 0 }) {
  return <div className="card ask-progress">
    <div className="ask-progress-head">
      <span className="ask-spinner" aria-hidden="true" />
      <p><strong>Working on your question…</strong></p>
      <span className="ask-elapsed" aria-hidden="true">{seconds}s</span>
    </div>
    <ol className="ask-steps">{progressSteps.map((step) => <li key={step}><span className="ask-dot" aria-hidden="true" />{step}</li>)}</ol>
  </div>;
}

// "answered" only means the query ran. It may list held or unreconciled months (measure_status),
// definitions, or a join of checked and unchecked rows, so the green badge needs proof. Columns can
// have any alias, so the checks read values, not names: the SQL reads no view but verified_measures,
// every row holds one of the answer's evidence IDs (or none does: a total whose records the server
// listed), a status column says only "reconciled", and no cell holds another status code.
// Anything else is neutral.
const unverifiedViews = /\b(measure_status|definitions)\b/i;

function unreconciledRows(answer) {
  return (answer.rows ?? []).some((row) => row.some((cell) =>
    typeof cell === 'string' && cell !== 'reconciled' && Object.hasOwn(statuses, cell)));
}

// How many rows hold one of the answer's evidence IDs, in whatever column.
function linkedRows(answer) {
  const ids = new Set(answer.evidence_ids ?? []);
  return (answer.rows ?? []).filter((row) => row.some((cell) => cell != null && ids.has(String(cell)))).length;
}

function verifiedAnswer(answer) {
  const rows = answer.rows ?? [];
  const linked = linkedRows(answer);
  const statusColumn = answer.columns?.indexOf('status') ?? -1;
  return answer.status === 'answered' && rows.length > 0 && (answer.evidence_ids ?? []).length > 0
    && typeof answer.sql === 'string' && !unverifiedViews.test(answer.sql)
    && (linked === rows.length || (linked === 0 && !answer.columns?.includes('evidence_id')))
    && (statusColumn < 0 || rows.every((row) => row[statusColumn] === 'reconciled')) && !unreconciledRows(answer);
}

const kinds = {
  verified: { label: 'Answered from verified data', badge: 'reconciled' },
  completed: { label: 'Query completed', badge: 'ask-neutral' },
  clarify: { label: 'Needs more detail', badge: 'unverified_inputs' },
};

// A limitation's badge and hint come from its reason (agent/ask.py), so a service failure is never
// shown as a gap in the data. An unknown reason gets a plain label, not the coverage one.
const coverage = { label: 'Outside what the data covers', hint: 'The agent answers about the number of late '
  + 'loans, the late balance, the late share, and why a month was held.' };
const unavailable = { label: 'Service unavailable', hint: 'This is a problem on our side, not with your '
  + 'question. Try again in a few minutes.' };
const limitations = {
  unsupported: coverage, out_of_scope: coverage, no_model: unavailable, model_error: unavailable,
  budget: { label: 'Time or token limit reached', hint: 'Try a shorter question about one trust and month.' },
  too_broad: { label: 'Narrow your question' },
  no_safe_query: { label: 'No safe query found', hint: 'Try rewording it with the trust, month and measure.' },
  refusal: { label: 'Question declined', hint: 'Ask about the published loan numbers for a trust and month.' },
  empty: { label: 'Check your question' }, input_too_long: { label: 'Check your question' },
  input_rejected: { label: 'Check your question' },
};

function limitationKind(reason) {
  const key = String(reason ?? '').startsWith('budget') ? 'budget' : reason;
  return Object.hasOwn(limitations, key) ? limitations[key] : { label: 'Could not answer' };
}

export function AskAnswer({ answer, question, earlier = false, openEvidence, onEdit }) {
  const answered = answer.status === 'answered';
  const verified = verifiedAnswer(answer);
  const kind = verified ? 'verified' : answered ? 'completed' : answer.status === 'clarify' ? 'clarify' : 'limitation';
  const limitation = kind === 'limitation' ? limitationKind(answer.reason) : null;
  const status = limitation ? { label: limitation.label, badge: 'ask-neutral' } : kinds[kind];
  const headlineId = useId();
  const rows = answered ? answer.rows ?? [] : [];
  const evidenceIds = answered ? answer.evidence_ids ?? [] : [];
  const definitions = answered ? answer.definitions ?? [] : [];
  const shown = answered ? visibleColumns(answer) : [];
  const evidenceColumn = answer.columns?.indexOf('evidence_id') ?? -1;
  const trusts = new Map(definitions.filter((item) => item.cik).map((item) => [item.cik, item.trust]));
  const label = (id) => (trusts.size > 1 && trusts.has(id.split(':')[0]) ? trusts.get(id.split(':')[0]) + ' · ' : '')
    + evidenceLabel(dashboardEvidenceId(answer.snapshot_id, id));
  const open = (id) => (event) => openEvidence(dashboardEvidenceId(answer.snapshot_id, id), event.currentTarget);
  const evidenceButton = (id) => <button type="button" className="figure" onClick={open(id)}>{label(id)}</button>;
  const headline = !answered ? answer.clarifying_question || answer.message
    : answer.answer_line || (rows.length ? `${rows.length} matching ${rows.length === 1 ? 'row' : 'rows'} below.`
      : 'Nothing in the checked data matched this question.');

  const tabs = [
    rows.length > 0 && { key: 'table', label: 'Table', body: <>
      <div className="table-scroll"><table>
        <caption>Query results</caption>
        <thead><tr>{shown.map((index) => <th scope="col" key={index}>{columnLabel(answer.columns[index])}</th>)}</tr></thead>
        <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{shown.map((index) => <td key={index}>
          {index === evidenceColumn && row[index] ? evidenceButton(String(row[index]))
            : displayAskCell(row[index], index, row, answer.columns, answer.sql)}
        </td>)}</tr>)}</tbody>
      </table></div>
      {answer.truncated && <p className="muted">Showing the first {rows.length} results.</p>}
    </> },
    evidenceIds.length > 0 && { key: 'evidence', label: `Evidence (${evidenceIds.length})`, body: <>
      <p className="muted">Each figure opens the filing line it was read from.</p>
      <ul>{evidenceIds.map((id) => <li key={id}>{evidenceButton(id)}</li>)}</ul>
    </> },
    definitions.length > 0 && { key: 'definitions', label: 'Definitions', body: <ul>
      {definitions.map((item, index) => <li key={index}>
        <strong>{item.trust ? item.trust + ' · ' : ''}{item.label ?? askMeasureLabel(item.measure)}</strong>
        {': '}<LinkedText text={plainWords(item.definition)} />
        {item.formula && <> <span className="muted">Formula: {plainWords(item.formula)}.</span></>}
      </li>)}
    </ul> },
    answered && answer.sql && { key: 'sql', label: 'SQL', body: <>
      <p className="muted">The query the agent wrote and ran.</p>
      <pre><code>{answer.sql}</code></pre>
    </> },
  ].filter(Boolean);

  return <article className={'card ask-answer ask-' + kind} aria-labelledby={headlineId}>
    <div className="ask-answer-top">
      <span className={'badge ' + status.badge}>{status.label}</span>
      {question && <p className="ask-asked"><span>You asked</span> {question}</p>}
    </div>
    <p className="ask-headline" id={headlineId}>{headline}</p>
    {earlier && <p className="muted">Asked earlier in this visit. Ask it again for the latest data.</p>}
    {verified && <p className="muted">From verified evidence only (reconciled numbers).</p>}
    {answered && (unreconciledRows(answer) ? <p className="muted">Some rows are not reconciled, so their numbers
      are not verified.</p> : linkedRows(answer) > 0 && linkedRows(answer) < rows.length && <p className="muted">Some
      rows have no verified evidence, so their numbers are not verified.</p>)}
    {evidenceIds.length > 0 && <div className="ask-sources">
      <span className="muted">Where this came from:</span>
      {evidenceIds.slice(0, 3).map((id) => <button type="button" key={id} className="ask-source" onClick={open(id)}>
        {label(id)}<span aria-hidden="true">↗</span></button>)}
      {evidenceIds.length > 3 && <span className="muted">and {evidenceIds.length - 3} more under Evidence</span>}
    </div>}
    {answer.status === 'clarify' && onEdit && <p><button type="button" className="secondary" onClick={onEdit}>Edit my question</button></p>}
    {limitation?.hint && <p className="muted">{limitation.hint}</p>}
    <AnswerTabs tabs={tabs} />
  </article>;
}

// Tabs over the answer's details. Every panel is in the page; the ones not selected are hidden.
function AnswerTabs({ tabs }) {
  const id = useId();
  const [selected, setSelected] = useState(tabs[0]?.key);
  const buttons = useRef({});
  if (!tabs.length) return null;
  const current = tabs.some((tab) => tab.key === selected) ? selected : tabs[0].key;
  function onKeyDown(event) {
    const index = tabs.findIndex((tab) => tab.key === current);
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    setSelected(tab.key);
    buttons.current[tab.key]?.focus();
  }
  return <div className="ask-tabs">
    <div className="ask-tablist" role="tablist" aria-label="Answer details" onKeyDown={onKeyDown}>
      {tabs.map((tab) => <button key={tab.key} type="button" role="tab" id={`${id}-tab-${tab.key}`}
        ref={(element) => { buttons.current[tab.key] = element; }} aria-selected={tab.key === current}
        aria-controls={`${id}-panel-${tab.key}`} tabIndex={tab.key === current ? 0 : -1}
        onClick={() => setSelected(tab.key)}>{tab.label}</button>)}
    </div>
    {tabs.map((tab) => <div key={tab.key} className="ask-panel" role="tabpanel" id={`${id}-panel-${tab.key}`}
      aria-labelledby={`${id}-tab-${tab.key}`} tabIndex={0} hidden={tab.key !== current}>{tab.body}</div>)}
  </div>;
}

export function AskHistory({ items, disabled, onShow, onEdit, onClear }) {
  if (!items.length) return null;
  return <section className="card ask-history" aria-labelledby="ask-history-title">
    <div className="ask-history-head">
      <h2 id="ask-history-title">Earlier in this visit</h2>
      <button type="button" className="ask-text-button" disabled={disabled} onClick={onClear}>Clear list</button>
    </div>
    <ul>{items.map((item) => <li key={item.id}>
      <span className={'ask-history-dot ' + item.answer.status} aria-hidden="true" />
      <div className="ask-history-text">
        <p>{item.question}</p>
        {item.answer.answer_line && <p className="muted">{item.answer.answer_line}</p>}
      </div>
      <div className="ask-history-actions">
        <button type="button" className="secondary" disabled={disabled} onClick={() => onShow(item)}>Show answer</button>
        <button type="button" className="secondary" disabled={disabled} onClick={() => onEdit(item.question)}>Edit and ask again</button>
      </div>
    </li>)}</ul>
  </section>;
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
