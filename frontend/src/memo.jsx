import React, { useState } from 'react';
import { formatValue, monthLabel, names, readApi, saveDownload, statuses } from './evidence.js';
import { emptyMemo, memoKey, moveMemo, saveDraft } from './memo-state.js';

const labels = { draft: 'Draft', submitted: 'Awaiting review', returned: 'Changes requested', approved: 'Approved' };

export function MemoWorkspace({ account, measures, openEvidence, initialMemo, getToken }) {
  const [memo, setMemo] = useState(() => {
    if (initialMemo) return initialMemo;
    try { return JSON.parse(localStorage.getItem(memoKey)) ?? emptyMemo; }
    catch { return emptyMemo; }
  });
  const [draft, setDraft] = useState(() => ({ title: memo.title, text: memo.text, citations: memo.citations }));
  const [chosen, setChosen] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const analyst = (account.roleId ?? account.name.toLowerCase()) === 'analyst';
  const reviewer = (account.roleId ?? account.name.toLowerCase()) === 'reviewer';
  const dirty = saveDraft(memo, draft) !== memo;
  const reviewable = reviewer && memo.status === 'submitted';
  const citations = analyst ? draft.citations : memo.citations;
  const available = (measures ?? []).filter((row) => !citations.some((item) => item.id === row.evidence_id));

  function persist(next) {
    try {
      localStorage.setItem(memoKey, JSON.stringify(next));
      setMemo(next);
      setError('');
      return true;
    } catch {
      setError('This browser could not save the memo. Check local storage and try again.');
      return false;
    }
  }

  async function runAction(action) {
    if (busy) return;
    if (!getToken) {
      const edited = saveDraft(memo, draft);
      if (action === 'save') persist(edited);
      if (action === 'submit') persist(moveMemo(edited, 'Analyst', 'submitted'));
      if (action === 'return' || action === 'approve') {
        if (persist(moveMemo(memo, 'Reviewer', action === 'return' ? 'returned' : 'approved', note))) setNote('');
      }
      return;
    }
    setBusy(true);
    setError('');
    try {
      const data = await readApi('/memo', undefined, getToken, {
        action, version: memo.version, title: draft.title, text: draft.text,
        citation_ids: draft.citations.map((item) => item.id), note,
      });
      setMemo(data);
      setDraft({ title: data.title, text: data.text, citations: data.citations });
      setNote('');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function downloadWord() {
    setBusy(true);
    setError('');
    try {
      const file = await readApi('/memo/export?version=' + memo.version, undefined, getToken, undefined, 'blob');
      saveDownload(file, 'credit-memo-r' + memo.revision + '.docx');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  function updateField(event) {
    const { name, value } = event.target;
    setDraft({ ...draft, [name]: value });
  }

  function addCitation() {
    const row = available.find((item) => item.evidence_id === chosen);
    if (!row) return;
    setDraft({ ...draft, citations: [...citations, {
      id: row.evidence_id,
      measure: row.measure,
      period: row.period,
      value: row.calculated_value,
      unit: row.unit,
      status: row.status,
    }] });
    setChosen('');
  }

  return <>
    <header className="page-header">
      <div><h1>Credit memo</h1><p>Attach filing evidence, then hand the memo to a reviewer.</p></div>
      <span role="status" className="badge">{labels[memo.status]} · {memo.revision ? 'Revision ' + memo.revision : 'New memo'}</span>
    </header>
    <p className="muted memo-local">{getToken ? 'Drafts and review decisions are shared across signed-in workspace accounts.' : 'Local walkthrough. Drafts and review decisions are saved in this browser.'}</p>
    {error && <p role="alert">{error}</p>}
    {getToken && memo.status === 'approved' && !dirty && <p>
      <button type="button" className="primary" disabled={busy} onClick={downloadWord}>Download approved Word memo</button>
    </p>}
    <div className="memo-layout">
      <section className="card memo-editor" aria-labelledby="memo-title">
        <h2 id="memo-title">{analyst ? 'Write the memo' : 'Read the memo'}</h2>
        {analyst ? <>
          <label>Memo title<input name="title" disabled={busy} value={draft.title} onChange={updateField} /></label>
          <label>Memo text<textarea name="text" disabled={busy} rows={9} value={draft.text} onChange={updateField} /></label>
          <div className="memo-actions">
            <button className="secondary" disabled={busy || !dirty} onClick={() => runAction('save')}>Save draft</button>
            <button className="primary" disabled={busy || !draft.title.trim() || !draft.text.trim() || !citations.length ||
              (!dirty && memo.status !== 'draft')}
              onClick={() => runAction('submit')}>Submit for review</button>
          </div>
          {dirty && <p className="muted">Unsaved edits. Saving creates a new revision and clears the current approval or review status.</p>}
        </> : <>
          <h3>{memo.title || 'No memo saved'}</h3>
          {memo.text && <p className="memo-text">{memo.text}</p>}
        </>}
        {reviewable && <div className="memo-review">
          <label>Reviewer note<textarea rows={3} disabled={busy} value={note} onChange={(event) => setNote(event.target.value)} /></label>
          <div className="memo-actions">
            <button className="secondary" disabled={busy || !note.trim()} onClick={() => runAction('return')}>Request changes</button>
            <button className="primary" disabled={busy} onClick={() => runAction('approve')}>Approve revision</button>
          </div>
        </div>}
      </section>
      <section className="card memo-evidence" aria-labelledby="memo-evidence">
        <h2 id="memo-evidence">Filing evidence</h2>
        {analyst && <div className="memo-picker">
          <label>Choose a figure from the selected trust<select disabled={busy} value={chosen} onChange={(event) => setChosen(event.target.value)}>
            <option value="">{available.length ? 'Select a figure' : 'No additional figures available'}</option>
            {available.map((row) => <option key={row.evidence_id} value={row.evidence_id}>
              {monthLabel(row.period)} · {names[row.measure]}
            </option>)}
          </select></label>
          <button className="secondary" disabled={busy || !available.some((item) => item.evidence_id === chosen)} onClick={addCitation}>Attach evidence</button>
        </div>}
        {!citations.length && <p className="muted">No figures attached yet.</p>}
        <ul className="citation-list">{citations.map((item) => <li key={item.id}>
          <div>
            <button className="figure" onClick={(event) => openEvidence(item.id, event.currentTarget)}>{item.label ?? names[item.measure]} · {item.amount ?? formatValue(item.value, item.unit)}</button>
            <small>{monthLabel(item.period)} · {statuses[item.status]}</small>
          </div>
          {analyst && <button className="secondary" disabled={busy} aria-label={'Remove ' + (item.label ?? names[item.measure]) + ' for ' + monthLabel(item.period)}
            onClick={() => setDraft({ ...draft, citations: citations.filter((citation) => citation.id !== item.id) })}>Remove</button>}
        </li>)}</ul>
      </section>
    </div>
    <section className="card" aria-labelledby="history-title">
      <h2 id="history-title">Review history</h2>
      {!memo.history.length && <p className="muted">Submissions and decisions appear here.</p>}
      <ol className="memo-history">{[...memo.history].reverse().map((event, index) => <li key={memo.history.length - index}>
        <strong>Revision {event.revision} · {labels[event.status]}</strong> <span className="muted">by {event.role}</span>
        {event.note && <p>{event.note}</p>}
      </li>)}</ol>
    </section>
  </>;
}
