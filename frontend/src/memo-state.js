export const memoKey = 'rtl.demo.memo.v1';

export const emptyMemo = {
  title: '', text: '', citations: [], revision: 0, status: 'draft', history: [],
};

export function saveDraft(memo, draft) {
  if (memo.title === draft.title && memo.text === draft.text &&
      JSON.stringify(memo.citations) === JSON.stringify(draft.citations)) return memo;
  return { ...memo, ...draft, revision: memo.revision + 1, status: 'draft' };
}

export function moveMemo(memo, role, status, note = '') {
  const canSubmit = role === 'Analyst' && status === 'submitted' && memo.status === 'draft' &&
    memo.title.trim() && memo.text.trim() && memo.citations.length;
  const canReview = role === 'Reviewer' && memo.status === 'submitted' &&
    (status === 'approved' || (status === 'returned' && note.trim()));
  if (!canSubmit && !canReview) return memo;
  const { revision, title, text, citations } = memo;
  return { ...memo, status, history: [...memo.history, {
    revision, title, text, citations, status, note: note.trim(), role,
  }] };
}
