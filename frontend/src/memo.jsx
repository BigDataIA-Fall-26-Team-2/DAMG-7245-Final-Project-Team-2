import React, { useEffect, useState } from 'react';
import { formatValue, monthLabel, names, readApi, saveDownload, statuses } from './evidence.js';
import { claimCheckTarget, emptyMemo, memoKey, moveMemo, saveDraft } from './memo-state.js';
import { CheckClaimsButton, ClaimCheckCard, checkTarget, useClaimCheck } from './claim-check.jsx';
import { citationCalculation, mergeServerMemo, reviewerComments } from './memo-helpers.js';
import { ReviewerPicker } from './reviewer-picker.jsx';

const labels = { draft: 'Draft', submitted: 'Awaiting review', returned: 'Changes requested', approved: 'Approved', withdrawn: 'Withdrawn' };

export function MemoWorkspace({ account, measures, openEvidence, initialMemo, getToken, reviewers = [], onUpdate, requestedRevision, trust, period, trusts, onUseTrust, onClaimReport, onAsk }) {
  const [memo, setMemo] = useState(() => {
    if (initialMemo) return initialMemo;
    try { return JSON.parse(localStorage.getItem(memoKey)) ?? emptyMemo; }
    catch { return emptyMemo; }
  });
  const [draft, setDraft] = useState(() => ({ title: memo.title, text: memo.text, citations: memo.citations }));
  // A reloaded copy from the server (opened from a notification) replaces the memo record and its history.
  // The draft, reviewer choices and note are separate state, so unsaved edits stay as they are.
  useEffect(() => { if (initialMemo) setMemo((current) => mergeServerMemo(current, initialMemo)); }, [initialMemo]);
  const [assigned, setAssigned] = useState(initialMemo?.reviewers ?? []);
  const [approvalRule, setApprovalRule] = useState(initialMemo?.approval_rule ?? 'all');
  const [invite, setInvite] = useState('');
  const [chosen, setChosen] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [claimCheck, runClaimCheck] = useClaimCheck(getToken, onClaimReport);
  const analyst = (account.roleId ?? account.name.toLowerCase()) === 'analyst';
  const reviewer = (account.roleId ?? account.name.toLowerCase()) === 'reviewer';
  const dirty = saveDraft(memo, draft) !== memo;
  const submitted = memo.status === 'submitted';
  const reviewable = reviewer && submitted && (!memo.id || memo.reviewers.includes(account.userId));
  const reviewerName = id => reviewers.find(item => item.id === id)?.name ?? id;
  const historical = requestedRevision && requestedRevision !== memo.revision
    ? memo.history.findLast(event => event.revision === requestedRevision) : null;
  const citations = analyst ? draft.citations : memo.citations;
  const checkText = analyst ? draft.text : memo.text;
  // A memo with figures is checked against their trust, not whatever the Trust dashboard shows now.
  const target = claimCheckTarget({ citations, trust, period, trusts });
  const otherTrust = target?.basis === 'memo' && trust && trust.trust_id !== target.trust.trust_id;
  const checkButton = <CheckClaimsButton check={claimCheck} run={runClaimCheck} text={checkText} trust={target?.trust}
    period={target?.period} basis={target && { source: target.basis, mixed: target.mixed }} citations={citations} disabled={busy} />;
  const comments = reviewerComments(memo.history);
  // Each attached figure's calculation comes from its own pinned evidence record, not from the trust that
  // happens to be selected on the dashboard (PR #81 review). Records not in the loaded measures are fetched.
  const [pinned, setPinned] = useState({});
  const citationIds = citations.map((item) => item.id).join('|');
  useEffect(() => {
    const missing = citations.map((item) => item.id)
      .filter((id) => !(measures ?? []).some((row) => row.evidence_id === id) && !(id in pinned));
    if (!missing.length) return;
    const controller = new AbortController();
    for (const id of missing) {
      readApi('/evidence/' + encodeURIComponent(id), controller.signal, getToken)
        .then((row) => setPinned((current) => ({ ...current, [id]: row })))
        .catch(() => { if (!controller.signal.aborted) setPinned((current) => ({ ...current, [id]: null })); });
    }
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [citationIds, measures, getToken]);
  const evidenceRow = (id) => (measures ?? []).find((row) => row.evidence_id === id) ?? pinned[id];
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
      const data = await readApi(memo.id ? '/memo/items/' + memo.id : '/memo', undefined, getToken, {
        action, version: memo.version, title: draft.title, text: draft.text,
        citation_ids: draft.citations.map((item) => item.id), note,
        ...(memo.id ? { reviewer_ids: action === 'invite' ? [invite] : assigned, approval_rule: approvalRule } : {}),
      });
      setMemo(data);
      onUpdate?.(data);
      setInvite('');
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
      const file = await readApi('/memo/export?version=' + memo.version + (memo.id ? '&memo_id=' + memo.id : ''), undefined, getToken, undefined, 'blob');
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
      <div className="memo-header-tools">
        <div className="memo-actions">
          <span role="status" className="badge">{labels[memo.status]} · {memo.revision ? 'Revision ' + memo.revision : 'New memo'}</span>
          <button type="button" className="secondary" onClick={downloadWord}
            disabled={busy || !getToken || memo.status !== 'approved' || dirty}>Export to Word</button>
        </div>
        {!getToken ? <span className="muted">Sign in to export an approved memo.</span>
          : memo.status !== 'approved' ? <span className="muted">Available after reviewer approval.</span>
          : dirty && <span className="muted">Export is unavailable while you have unsaved edits.</span>}
      </div>
    </header>
    <p className="muted memo-local">{getToken ? 'Drafts and review decisions are shared across signed-in workspace accounts.' : 'Local walkthrough. Drafts and review decisions are saved in this browser.'}</p>
    {error && <p role="alert">{error}</p>}
    {historical && <section className="card"><h2>Revision {historical.revision} · {historical.title}</h2>
      <p className="memo-text">{historical.text}</p>
      {historical.citations.map(item => <button className="figure" key={item.id}
        onClick={event => openEvidence(item.id, event.currentTarget)}>{names[item.measure]} · {formatValue(item.value, item.unit)}</button>)}
    </section>}
    {memo.id && memo.reviewers?.length > 0 && <p className="muted">Reviewers: {memo.reviewers.map(id =>
      reviewerName(id) + (memo.approvals.includes(id) ? ' (approved)' : '')).join(', ')} · {memo.approval_rule === 'any'
      ? 'any one approval needed' : 'all must approve'}</p>}
    <div className="memo-layout">
      <section className="card memo-editor" aria-labelledby="memo-title">
        <h2 id="memo-title">{analyst ? 'Write the memo' : 'Read the memo'}</h2>
        {analyst ? <>
          <label>Memo title<input name="title" disabled={busy || (memo.id && submitted)} value={draft.title} onChange={updateField} /></label>
          <label>Memo text<textarea name="text" disabled={busy || (memo.id && submitted)} rows={9} value={draft.text} onChange={updateField} /></label>
          {memo.id && !submitted && <fieldset><legend>Reviewers</legend>
            {!reviewers.length && <p className="muted">No reviewers yet. A reviewer appears here after their first sign-in to the workspace.</p>}
            {reviewers.length > 0 && <ReviewerPicker reviewers={reviewers} selected={assigned} excluded={[account.userId]}
              onChange={setAssigned} disabled={busy} />}
            <label>Approvals required<select value={approvalRule} onChange={event => setApprovalRule(event.target.value)}>
              <option value="any">Any one reviewer</option><option value="all">All assigned reviewers</option>
            </select></label>
          </fieldset>}
          <div className="memo-actions">
            {memo.id && submitted && <button className="secondary" disabled={busy}
              onClick={() => runAction('withdraw')}>Withdraw submission</button>}
            {checkButton}
            <button className="secondary" disabled={busy || !dirty || (memo.id && submitted)} onClick={() => runAction('save')}>Save draft</button>
            <button className="primary" disabled={busy || !draft.title.trim() || !draft.text.trim() || !citations.length ||
              (memo.id ? submitted || !assigned.length || (!dirty && memo.status === 'approved') : (!dirty && memo.status !== 'draft'))}
              onClick={() => runAction('submit')}>Submit for review</button>
          </div>
          <div role="status">
            {submitted && <p>Revision {memo.revision} submitted for review. A reviewer can now approve it or request changes.</p>}
          </div>
          {dirty && <p className="muted">Unsaved edits. Saving creates a new revision and clears the current approval or review status.</p>}
        </> : <>
          <h3>{memo.title || 'No memo saved'}</h3>
          {memo.text && <p className="memo-text">{memo.text}</p>}
          {reviewer && <div className="memo-actions">{checkButton}</div>}
        </>}
        {reviewable && <div className="memo-review">
          {memo.id && <label>Invite another reviewer<select value={invite} onChange={event => setInvite(event.target.value)}>
            <option value="">Select a reviewer</option>
            {reviewers.filter(item => item.id !== memo.owner && !memo.reviewers.includes(item.id)).map(item =>
              <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>}
          {memo.id && <button className="secondary" disabled={busy || !invite} onClick={() => runAction('invite')}>Send invite</button>}
          <label>Reviewer comment<textarea rows={3} placeholder="Write a comment for the analyst" disabled={busy} value={note} onChange={(event) => setNote(event.target.value)} /></label>
          <div className="memo-actions">
            {getToken && <button className="secondary" disabled={busy || !note.trim()} onClick={() => runAction('comment')}>Post comment</button>}
            <button className="secondary" disabled={busy || !note.trim()} onClick={() => runAction('return')}>Request changes</button>
            <button className="primary" disabled={busy || memo.approvals?.includes(account.userId)} onClick={() => runAction('approve')}>Approve revision</button>
          </div>
        </div>}
      </section>
      <section className="card memo-evidence" aria-labelledby="memo-evidence">
        <h2 id="memo-evidence">Filing evidence</h2>
        {analyst && !(memo.id && submitted) && otherTrust && <p className="muted" role="status">
          The attached figures are from {target.trust.name}. The Trust dashboard shows {trust.name}.
          {onUseTrust && <> <button type="button" className="secondary" disabled={busy}
            onClick={() => onUseTrust(target.trust.trust_id, target.period)}>Use {target.trust.name}</button></>}
        </p>}
        {analyst && !(memo.id && submitted) && <div className="memo-picker">
          <label>Choose a figure from {trust?.name ?? 'the selected trust'}<select disabled={busy} value={chosen} onChange={(event) => setChosen(event.target.value)}>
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
            {evidenceRow(item.id) === null ? <small className="citation-calc">Calculation unavailable for this figure.</small>
              : citationCalculation(evidenceRow(item.id)).map((line) => <small key={line} className="citation-calc">{line}</small>)}
          </div>
          {analyst && !(memo.id && submitted) && <button className="secondary" disabled={busy} aria-label={'Remove ' + (item.label ?? names[item.measure]) + ' for ' + monthLabel(item.period)}
            onClick={() => setDraft({ ...draft, citations: citations.filter((citation) => citation.id !== item.id) })}>Remove</button>}
        </li>)}</ul>
      </section>
    </div>
    <ClaimCheckCard check={claimCheck} currentText={checkText} currentTarget={checkTarget(target?.trust, target?.period, citations)}
      openEvidence={openEvidence} onAsk={onAsk} citations={citations} />
    {comments.length > 0 && <section className="card reviewer-comments" aria-labelledby="comments-title">
      <h2 id="comments-title">Reviewer comments</h2>
      <ol className="comment-list">{comments.map((event, index) => <li key={index} className="comment-bubble">
        <p className="comment-meta"><strong>{event.actor ? reviewerName(event.actor) : 'Reviewer'}</strong>
          <span className="muted"> · Revision {event.revision} · {event.action === 'comment' ? 'Comment' : event.action === 'return' ? 'Changes requested' : 'Approved'}</span></p>
        <p className="memo-text">{event.note}</p>
      </li>)}</ol>
    </section>}
    <section className="card" aria-labelledby="history-title">
      <h2 id="history-title">Review history</h2>
      {!memo.history.length && <p className="muted">Submissions and decisions appear here.</p>}
      <ol className="memo-history memo-review-timeline">{[...memo.history].reverse().map((event, index) => <li
        key={memo.history.length - index}
        className={event.action === 'approve' && event.status === 'approved' ? 'review-event-approved' : undefined}>
        <strong>Revision {event.revision} · {event.action === 'invite' ? 'Reviewer invited' : event.action === 'comment' ? 'Reviewer comment' : event.action === 'approve' && event.status === 'submitted' ? 'Partial approval' : labels[event.status]}</strong> <span className="muted">by {event.role === 'Reviewer' && event.actor ? reviewerName(event.actor) : event.role}</span>
        {event.note && <p>{event.note}</p>}
      </li>)}</ol>
    </section>
  </>;
}
