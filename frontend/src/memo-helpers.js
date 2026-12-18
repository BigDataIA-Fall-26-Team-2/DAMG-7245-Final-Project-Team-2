import { formatValue, monthLabel } from './evidence.js';

// Reviewers an analyst can still add: matching the search, not the analyst, not already chosen.
export function matchReviewers(reviewers, query, excluded = []) {
  const text = query.trim().toLowerCase();
  return reviewers.filter((item) => !excluded.includes(item.id)
    && (!text || item.name.toLowerCase().includes(text) || item.id.toLowerCase() === text));
}

const steps = {
  late_count: 'Count of loans more than 30 days late that are still in the pool',
  late_balance: 'Sum of the ending balances of loans more than 30 days late that are still in the pool',
  late_share_report_basis_pct: 'Late balance ÷ ending pool balance × 100',
  late_share_pct: 'Late balance ÷ loan-file pool balance × 100',
  pool_balance: 'Sum of the ending balances of loans still in the pool',
};

// How an attached figure was calculated, in words and with its inputs, from its dashboard row.
export function citationCalculation(row) {
  if (!row) return [];
  const lines = [steps[row.measure] ?? row.calculation].filter(Boolean);
  if (row.denominator?.value != null) {
    lines.push('Ending pool balance ' + formatValue(row.denominator.value, 'USD') + ' (servicer report)');
  } else {
    const inputs = [];
    if (row.calculated_value != null) inputs.push('Loan file ' + formatValue(row.calculated_value, row.unit));
    if (row.reported_value != null) inputs.push('Servicer report ' + formatValue(row.reported_value, row.unit));
    if (inputs.length) lines.push(inputs.join(' · '));
  }
  return lines;
}

// Notes reviewers left on the memo, newest first: comments, requested changes and approvals with a note.
export function reviewerComments(history) {
  return history.filter((event) => event.role === 'Reviewer' && event.note).reverse();
}

// A ready-to-copy sentence for an attached figure, stated exactly as the evidence shows it.
// Used as the correct wording when a memo sentence has insufficient evidence.
const sentences = {
  late_count: (v) => v + ' loans were more than 30 days late.',
  late_balance: (v) => 'loans more than 30 days late owed ' + v + '.',
  late_share_report_basis_pct: (v) => 'loans more than 30 days late were ' + v + ' of the ending pool balance.',
  late_share_pct: (v) => 'loans more than 30 days late were ' + v + ' of the loan-file pool balance.',
  pool_balance: (v) => 'the ending pool balance was ' + v + '.',
};
export function citationSentence(citation) {
  const sentence = sentences[citation.measure];
  if (!sentence || citation.value == null || !citation.period) return null;
  return 'In ' + monthLabel(citation.period) + ', ' + sentence(formatValue(citation.value, citation.unit));
}
