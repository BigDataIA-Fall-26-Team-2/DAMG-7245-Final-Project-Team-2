export const memoKey = 'rtl.demo.memo.v1';

export const emptyMemo = {
  title: '', text: '', citations: [], revision: 0, status: 'draft', history: [],
};

export function saveDraft(memo, draft) {
  if (memo.title === draft.title && memo.text === draft.text &&
      JSON.stringify(memo.citations) === JSON.stringify(draft.citations)) return memo;
  return { ...memo, ...draft, revision: memo.revision + 1, status: 'draft' };
}

// The trust and month of a memo's attached figures. Evidence IDs end in cik:month:measure (any prefix,
// such as a snapshot ID, comes before them). The first figure names the memo's trust; the month is the
// latest one cited for that trust; mixed is true when another trust's figure is attached too.
export function citedTrust(citations) {
  const ids = (citations ?? []).map((item) => String(item?.id ?? '').split(':'))
    .filter((parts) => parts.length >= 3 && /^[0-9]{1,10}$/.test(parts.at(-3)) && /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(parts.at(-2)));
  if (!ids.length) return null;
  const cik = ids[0].at(-3);
  const months = ids.filter((parts) => parts.at(-3) === cik).map((parts) => parts.at(-2)).sort();
  return { cik, period: months.at(-1), mixed: ids.some((parts) => parts.at(-3) !== cik) };
}

// What Check claims runs against. A memo with attached figures is checked against their trust and month,
// even when the Trust dashboard shows another trust (after a reload, or for a reviewer opening the memo).
// A memo without figures uses the dashboard's trust and month. null when there is neither.
export function claimCheckTarget({ citations, trust, period, trusts = [] }) {
  const cited = citedTrust(citations);
  if (!cited) return trust && period ? { trust, period, basis: 'dashboard', mixed: false } : null;
  const named = trusts.find((item) => item.trust_id === cited.cik) ?? (trust?.trust_id === cited.cik ? trust : null);
  return { trust: named ?? { trust_id: cited.cik, name: 'SEC trust ' + cited.cik }, period: cited.period,
    basis: 'memo', mixed: cited.mixed };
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
