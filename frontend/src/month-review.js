export function previousMonth(period) {
  const [year, month] = period.split('-').map(Number);
  return month === 1 ? (year - 1) + '-12' : year + '-' + String(month - 1).padStart(2, '0');
}

function scaled(value) {
  const parts = /^(-?)(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,2}))?$/i.exec(String(value));
  if (!parts) return null;
  const fraction = parts[3] ?? '';
  const shift = 8 + Number(parts[4] ?? 0) - fraction.length;
  const magnitude = BigInt(parts[2] + fraction);
  const scale = 10n ** BigInt(Math.abs(shift));
  if (shift < 0 && magnitude % scale !== 0n) return null;
  const integer = shift >= 0 ? magnitude * scale : magnitude / scale;
  return parts[1] ? -integer : integer;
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

export function monthComparison(current, prior, comparisonPeriod = previousMonth(current.period)) {
  if (!prior || prior.period !== comparisonPeriod) return {
    reason: comparisonPeriod === previousMonth(current.period) ? 'Prior calendar month unavailable.' : 'Comparison figure unavailable.',
  };
  if (prior.period >= current.period) return { reason: 'Select an earlier comparison month.' };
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

export function priorMeasure(index, row, period = previousMonth(row.period)) {
  return index.get(row.trust_id + ':' + period + ':' + row.measure);
}


export function delinquencyTotal(row, threshold) {
  const groups = threshold === 60 ? ['61-90', '91-120', '121+'] : ['91-120', '121+'];
  const field = row.measure === 'late_balance' ? 'balance' : 'loans';
  const amounts = groups.map((group) => scaled(row.late_groups?.[group]?.[field]));
  if (amounts.includes(null)) return null;
  const total = amounts.reduce((sum, amount) => sum + amount, 0n);
  const magnitude = String(total < 0n ? -total : total).padStart(9, '0');
  return (total < 0n ? '-' : '') + magnitude.slice(0, -8) + '.' + magnitude.slice(-8);
}
