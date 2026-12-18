import React, { useEffect, useId, useRef, useState } from 'react';
import { monthLabel, readApi, statuses } from './evidence.js';
import { askMeasureLabel, columnLabel, dashboardEvidenceId, displayAskCell, plainWords, suggestedQuestion,
  visibleColumns } from './ask-format.js';
import { shortTrustName, suggestionGroups } from './ask-suggestions.js';
import { evidenceLabel } from './claim-check.jsx';
import './ask.css';

const questionLimit = 500;

// Saved chats live on the server, only for the signed-in user (api/ask_chats.py). Nothing is written to
// browser storage, because a question may quote a memo (#80).
async function chatRequest(path, signal, getToken, method = 'GET') {
  const token = await getToken();
  if (!token) throw new Error('Your session expired. Sign in again.');
  const response = await fetch('/api' + path, { method, signal, headers: { Authorization: 'Bearer ' + token } });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'API returned HTTP ' + response.status + '.');
  }
  return response.status === 204 ? null : response.json();
}

const chatDay = (iso) => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

export function AskData({ getToken, openEvidence, trust, period, freshness, claimReport, askRequest, chatId = null,
  onChat }) {
  const [question, setQuestion] = useState(askRequest?.question ?? '');
  const [chat, setChat] = useState(chatId);           // the open saved chat, or null for a new one
  const [turns, setTurns] = useState([]);             // [{ id, question, answer, saved }] oldest first
  const [chats, setChats] = useState(null);           // the user's saved chats, newest first
  const [listError, setListError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState(null);       // the question being answered
  const [error, setError] = useState(null);           // { message, question }
  const [seconds, setSeconds] = useState(0);
  const active = useRef(null);
  const box = useRef(null);
  const last = useRef(null);
  const reveal = useRef(false);
  const boxId = useId();
  const busy = pending !== null;
  const lastAnswer = turns.at(-1)?.answer;
  const groups = suggestionGroups({ report: claimReport, trust, period });

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => { if (getToken) refreshChats(); }, [getToken]);
  useEffect(() => { if (chatId && getToken && !askRequest?.question) openChat(chatId); }, []);
  useEffect(() => { if (askRequest?.question) { startNew(); pick(askRequest.question); } }, [askRequest]);
  useEffect(() => { onChat?.(chat); }, [chat]);
  useEffect(() => {
    if (!busy) return undefined;
    const started = Date.now();
    setSeconds(0);
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [busy]);
  // Bring the newest question and its answer into view.
  useEffect(() => {
    if (!reveal.current || !last.current) return;
    reveal.current = false;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    last.current.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
  }, [turns, pending]);

  async function refreshChats() {
    try {
      setChats(await chatRequest('/ask/chats', undefined, getToken));
      setListError(null);
    } catch (failure) {
      setListError(failure.message);
    }
  }

  function startNew() {
    if (busy) return;
    setChat(null);
    setTurns([]);
    setError(null);
  }

  async function openChat(id) {
    if (busy) return;
    setLoading(true);
    setError(null);
    try {
      const saved = await chatRequest(`/ask/chats/${encodeURIComponent(id)}`, undefined, getToken);
      setChat(saved.id);
      setTurns(saved.turns.map((turn, index) => ({ id: `${saved.id}-${index}`, question: turn.question,
        answer: turn.answer, saved: true })));
      reveal.current = true;
    } catch (failure) {
      setChat(null);
      setTurns([]);
      setError({ message: failure.message });
      refreshChats();
    } finally {
      setLoading(false);
    }
  }

  async function removeChat(item) {
    if (busy || !window.confirm(`Delete the chat "${item.title}"? This cannot be undone.`)) return;
    try {
      await chatRequest(`/ask/chats/${encodeURIComponent(item.id)}`, undefined, getToken, 'DELETE');
      if (item.id === chat) startNew();
    } catch (failure) {
      setError({ message: failure.message });
    }
    refreshChats();
  }

  // Suggestions only fill the box; the analyst still chooses to ask (#80).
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
    reveal.current = true;
    setPending(asked);
    setError(null);
    setQuestion('');
    try {
      const reply = await readApi('/ask', controller.signal, getToken, chat ? { question: asked, chat_id: chat }
        : { question: asked });
      if (controller.signal.aborted) return;
      if (reply.chat_id) setChat(reply.chat_id);
      setTurns((items) => [...items, { id: `${Date.now()}`, question: asked, answer: reply }]);
      reveal.current = true;
      refreshChats();
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError({ message: failure.message, question: asked });
        setQuestion((current) => current || asked);
      }
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(null);
    }
  }

  function onKeyDown(event) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  const empty = !turns.length && !busy && !loading;
  return <section className="ask" aria-labelledby="ask-title">
    <header className="ask-hero">
      <p className="ask-eyebrow"><span className="ask-pulse" aria-hidden="true" />AI agent · answers only from checked filing data</p>
      <h1 id="ask-title">Ask the Data</h1>
      <p className="ask-lede">Ask in plain English about a trust, a reporting month, or why a figure was held.
        Name the trust and the month in your first question. Follow-ups such as “And in November?” keep
        the same trust and measure.</p>
      <AskTiming scope={lastAnswer ? 'answer' : 'trust'} checkedAt={lastAnswer?.checked_at ?? freshness?.checked_at}
        latestPeriod={lastAnswer?.latest_period ?? freshness?.latest_period} />
    </header>

    <div className="ask-layout">
      <ChatList chats={chats} error={listError} current={chat} signedIn={Boolean(getToken)}
        disabled={busy || loading || !getToken}
        onNew={startNew} onOpen={openChat} onDelete={removeChat} />

      <div className="ask-main">
        <div className="ask-thread" aria-live="polite">
          {loading && <p className="card ask-loading" role="status">Opening the chat…</p>}
          {turns.map((turn, index) => <div className="ask-turn" key={turn.id}
            ref={index === turns.length - 1 && !busy ? last : undefined}>
            <p className="ask-bubble"><span className="ask-visually-hidden">You asked: </span>{turn.question}</p>
            <AskAnswer answer={turn.answer} earlier={turn.saved} openEvidence={openEvidence}
              onEdit={() => pick(turn.question)} />
          </div>)}
          {busy && <div className="ask-turn" ref={last}>
            <p className="ask-bubble"><span className="ask-visually-hidden">You asked: </span>{pending}</p>
            <AskProgress seconds={seconds} />
          </div>}
          {error && <div className="card ask-error" role="alert">
            <p><strong>The question could not be answered.</strong> {error.message}</p>
            {error.question && <button type="button" className="secondary" disabled={busy}
              onClick={() => ask(error.question)}>Try again</button>}
          </div>}
        </div>

        <div className={'card ask-composer' + (turns.length || busy ? ' docked' : '')}>
          {!getToken && <p role="status" className="ask-signin">Sign in with Clerk to ask a question.</p>}
          <form onSubmit={(event) => { event.preventDefault(); ask(question); }}>
            <div className="ask-label-row">
              <label htmlFor={boxId}>{turns.length || busy ? 'Ask a follow-up' : 'Your question'}</label>
              {trust && period && <span className="ask-selection">Dashboard selection:
                <strong> {shortTrustName(trust.name)}</strong> · {monthLabel(period)}</span>}
            </div>
            <textarea id={boxId} ref={box} maxLength={questionLimit} rows={turns.length || busy ? 2 : 3} value={question}
              disabled={busy || loading || !getToken} aria-describedby={boxId + '-hint'}
              placeholder={turns.length || busy ? 'For example: And in November?'
                : 'For example: What was the late share for CarMax 2019-1 in July 2022?'}
              onChange={(event) => setQuestion(event.target.value)} onKeyDown={onKeyDown} />
            <div className="ask-composer-foot">
              <p className="ask-hint" id={boxId + '-hint'}><kbd>Enter</kbd> to ask · <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line
                <span className={question.length > questionLimit - 50 ? 'ask-count near' : 'ask-count'}>{question.length}/{questionLimit}</span></p>
              <div className="ask-actions">
                {trust && period && <button type="button" className="secondary" disabled={busy || !getToken}
                  onClick={() => pick(suggestedQuestion(trust.name, period))}>Use selected trust and month</button>}
                <button className="primary ask-send" disabled={!getToken || busy || loading || !question.trim()}>Ask<span className="ask-send-arrow" aria-hidden="true">→</span></button>
              </div>
            </div>
          </form>
          {turns.length > 0 && <p className="ask-follow-note">Follow-ups use this chat's last three questions, so you
            can leave out the trust or measure. Use New chat for a different topic.</p>}
          {empty && <SuggestedQuestions groups={groups} onPick={pick} />}
        </div>
      </div>
    </div>
  </section>;
}

// The user's saved chats, newest first. Opening one shows its questions and saved answers.
export function ChatList({ chats, error, current, signedIn = true, disabled, onNew, onOpen, onDelete }) {
  return <aside className="card ask-sidebar" aria-labelledby="ask-chats-title">
    <button type="button" className="primary ask-new-chat" disabled={disabled} onClick={onNew}>
      <span aria-hidden="true">+</span> New chat</button>
    <h2 id="ask-chats-title">Your chats</h2>
    {!signedIn ? <p className="muted ask-chats-note">Sign in to see your saved chats.</p>
      : error ? <p className="muted ask-chats-note">Saved chats could not load. {error}</p>
      : chats === null ? <p className="muted ask-chats-note">Loading…</p>
      : !chats.length ? <p className="muted ask-chats-note">No saved chats yet. Your questions are kept here, visible only to you.</p>
      : <ul className="ask-chat-list">{chats.map((item) => <li key={item.id} className={item.id === current ? 'current' : undefined}>
        <button type="button" className="ask-chat-open" disabled={disabled} aria-current={item.id === current ? 'true' : undefined}
          onClick={() => onOpen(item.id)}>
          <span className="ask-chat-title">{item.title}</span>
          <span className="ask-chat-meta">{item.questions} {item.questions === 1 ? 'question' : 'questions'} · {chatDay(item.updated_at)}</span>
        </button>
        <button type="button" className="ask-chat-delete" disabled={disabled} aria-label={`Delete chat: ${item.title}`}
          title="Delete chat" onClick={() => onDelete(item)}>×</button>
      </li>)}</ul>}
  </aside>;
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
  greeting: { label: 'Hello' }, thanks: { label: 'Hello' },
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
    {earlier && <p className="muted">Saved answer from when it was asked. Ask it again for the latest data.</p>}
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
