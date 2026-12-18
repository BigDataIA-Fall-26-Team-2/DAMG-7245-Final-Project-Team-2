import { monthLabel } from './evidence.js';
import { suggestedQuestion } from './ask-format.js';

// Suggested Ask the Data questions (#80), built in code; no model call. They only fill the question
// box; the analyst still chooses to run one.

export const claimReportKey = 'rtl.claimcheck.last';

// The last Claim check in this browser session. Only what the suggestions need is kept: the trust
// and month, and each sentence's verdict and evidence IDs; the memo's sentences are not stored.
export function slimClaimReport(report) {
  return report && { context: report.context, claims: report.claims.map(({ status, verdict, manual_review, evidence_ids }) =>
    ({ status, verdict, manual_review, evidence_ids })) };
}

export function storeClaimReport(report) {
  const slim = slimClaimReport(report);
  try {
    sessionStorage.setItem(claimReportKey, JSON.stringify(slim));
  } catch { /* storage unavailable: the suggestions still work for this page view */ }
  return slim;
}

export function readClaimReport() {
  try {
    return JSON.parse(sessionStorage.getItem(claimReportKey));
  } catch {
    return null;
  }
}

const measureNames = { late_count: 'number of late loans', late_balance: 'late balance', late_share: 'late share',
  late_share_report_basis_pct: 'late share', late_share_pct: 'late share' };

// "CarMax Auto Owner Trust 2019-1" -> "CarMax 2019-1", as on the Credit memo page.
export function shortTrustName(name) {
  const series = String(name ?? '').match(/\b\d{4}-\d+\b/);
  return series ? name.split(' ')[0] + ' ' + series[0] : name;
}

function joinNames(names) {
  return names.length > 1 ? names.slice(0, -1).join(', ') + ' and ' + names.at(-1) : names[0];
}

// One question about the figures a Claim check sentence was checked against, or null without evidence.
export function questionForClaim(claim, trust) {
  const byMeasure = new Map();
  for (const id of claim.evidence_ids ?? []) {
    const [period, measure] = id.split(':').slice(-2);
    if (!measureNames[measure] || !/^\d{4}-\d{2}$/.test(period)) continue;
    byMeasure.set(measureNames[measure], [...(byMeasure.get(measureNames[measure]) ?? []), period]);
  }
  if (!byMeasure.size) return null;
  const periods = [...new Set([...byMeasure.values()].flat())].sort();
  const names = joinNames([...byMeasure.keys()]);
  return periods.length > 1
    ? `How did the ${names} for ${trust} change from ${monthLabel(periods[0])} to ${monthLabel(periods.at(-1))}?`
    : `What was the ${names} for ${trust} in ${monthLabel(periods[0])}?`;
}

// Contradicted and ambiguous sentences first, then those needing review, then supported ones.
function priority(claim) {
  if (claim.verdict === 'contradicted' || claim.verdict === 'ambiguous') return 0;
  if (claim.status === 'clarify' || claim.manual_review || claim.verdict === 'insufficient_evidence') return 1;
  return 2;
}

export function suggestQuestions({ report, trust, period, limit = 4 }) {
  if (report?.claims?.length && report.context?.trust) {
    const ordered = report.claims.map((claim, index) => ({ claim, index }))
      .sort((a, b) => priority(a.claim) - priority(b.claim) || a.index - b.index);
    const questions = [...new Set(ordered.map(({ claim }) => questionForClaim(claim, report.context.trust)).filter(Boolean))];
    if (questions.length) return { source: 'claims', trust: report.context.trust, questions: questions.slice(0, limit) };
  }
  if (!trust || !period) return { source: 'examples', questions: [] };
  const name = shortTrustName(trust.name);
  const index = trust.periods?.indexOf(period) ?? -1;
  const previous = index > 0 ? trust.periods[index - 1] : null;
  return { source: 'examples', trust: name, questions: [
    suggestedQuestion(name, period),
    previous && `How did the late balance for ${name} change from ${monthLabel(previous)} to ${monthLabel(period)}?`,
    `Which months for ${name} have a late share that was held or did not reconcile, and why?`,
  ].filter(Boolean) };
}

// The suggestions as the Ask page groups them: questions from the last Claim check first, then questions
// about the trust and month selected on the dashboard. A question is shown once.
export function suggestionGroups({ report, trust, period }) {
  const claims = suggestQuestions({ report });
  const examples = suggestQuestions({ report: null, trust, period });
  const fromClaims = claims.source === 'claims' ? claims.questions : [];
  return [
    { source: 'claims', title: `From your last claim check · ${claims.trust}`, questions: fromClaims },
    { source: 'examples', title: `For ${examples.trust} · ${period ? monthLabel(period) : ''}`,
      questions: examples.questions.filter((question) => !fromClaims.includes(question)) },
  ].filter((group) => group.questions.length);
}
