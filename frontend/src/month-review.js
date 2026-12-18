export function previousMonth(period) {
  const [year, month] = period.split('-').map(Number);
  return month === 1 ? (year - 1) + '-12' : year + '-' + String(month - 1).padStart(2, '0');
}

function scaled(value) {
  const parts = /^(-?)(\d+)(?:\.(\d{1,8}))?$/.exec(String(value));
  if (!parts) return null;
  const magnitude = BigInt(parts[2] + (parts[3] ?? '').padEnd(8, '0'));
  return parts[1] ? -magnitude : magnitude;
}

function change(current, prior, places) {
  const now = scaled(current);
  const before = scaled(prior);
  if (now === null || before === null) return null;
  // Record percentages are percentage points. Moving the decimal two places yields basis points.
  const delta = now - before;
  const negative = delta < 0n;
  const amount = String(negative ? -delta : delta).padStart(places + 1, '0');
  return (negative ? '-' : '') + amount.slice(0, -places) + '.' + amount.slice(-places);
}

export function monthComparison(current, prior) {
  if (!prior || prior.period !== previousMonth(current.period)) return { reason: 'Prior calendar month unavailable.' };
  if (current.trust_id !== prior.trust_id || current.measure !== prior.measure || current.unit !== prior.unit ||
      current.rules_version !== prior.rules_version ||
      (current.unit === 'percent' && (!current.report_share_basis || current.report_share_basis !== prior.report_share_basis))) {
    return { reason: 'The two months use different or undocumented measurement rules.' };
  }
  if (current.status !== 'reconciled' || prior.status !== 'reconciled') {
    return { reason: 'A reconciled figure is required in both months.' };
  }
  const delta = change(current.reported_value, prior.reported_value, current.unit === 'percent' ? 6 : 8);
  return delta === null ? { reason: 'A reported value is missing.' } : { delta };
}

export function monthIndex(rows) {
  return new Map(rows.map((row) => [row.trust_id + ':' + row.period + ':' + row.measure, row]));
}

export function priorMeasure(index, row) {
  return index.get(row.trust_id + ':' + previousMonth(row.period) + ':' + row.measure);
}
