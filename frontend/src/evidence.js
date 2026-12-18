export const names = {
  pool_balance: 'Ending pool balance',
  late_count: 'Loans over 30 days late',
  late_balance: 'Balance over 30 days late',
  late_share_pct: 'Late share · loan-file basis',
  late_share_report_basis_pct: 'Late share · report basis',
};

export const statuses = {
  reconciled: 'Reconciled',
  not_reconciled: 'Does not reconcile',
  unverified_inputs: 'Unverified inputs',
  held: 'Held',
  no_comparable_evidence: 'No comparable evidence',
  reported: 'Reported only',
};

export function measureLabel(row) {
  return row.measure === 'late_share_report_basis_pct' && row.report_share_basis === 'beginning of period'
    ? 'Late share · ending balance' : names[row.measure];
}

export function evidenceStatus(row) {
  if (row.status === 'no_comparable_evidence' && row.measure === 'late_share_report_basis_pct' &&
      row.report_share_basis === 'beginning of period') {
    if (row.denominator?.value != null && Number(row.denominator.value) === 0) return 'Undefined · ending balance is $0';
    return 'Different balance basis';
  }
  return statuses[row.status] ?? row.status;
}

export function lateShareTrendValue(row, useEndingBalance) {
  if (!row) return null;
  if (useEndingBalance) {
    const basisMismatch = row.report_share_basis === 'beginning of period' && row.status === 'no_comparable_evidence';
    return basisMismatch && Number(row.denominator?.value) > 0 ? row.calculated_value ?? null : null;
  }
  return row.status === 'reconciled' ? row.calculated_value ?? null : null;
}

export function monthLabel(period) {
  return new Intl.DateTimeFormat('en-US', {
    month: 'long', year: 'numeric', timeZone: 'UTC',
  }).format(new Date(period + '-01T00:00:00Z'));
}

export function formatValue(value, unit) {
  if (value == null) return 'Unavailable';
  if (unit === 'percent') return Number(value).toFixed(4) + '%';
  return new Intl.NumberFormat('en-US', unit === 'USD'
    ? { style: 'currency', currency: 'USD' }
    : { maximumFractionDigits: 0 }).format(value);
}

export function reportBasisTrend(periods, measures) {
  const byPeriod = new Map(measures
    .filter((row) => row.measure === 'late_share_report_basis_pct')
    .map((row) => [row.period, row]));
  return periods.map((period) => ({ period, row: byPeriod.get(period) }));
}

export async function readApi(path, signal, getToken, body, responseType = "json") {
  const token = getToken ? await getToken() : null;
  if (getToken && !token) throw new Error('Your session expired. Sign in again.');
  const headers = token ? { Authorization: 'Bearer ' + token } : {};
  const options = { signal, headers };
  if (body) {
    headers['Content-Type'] = 'application/json';
    options.method = 'POST';
    options.body = JSON.stringify(body);
  }
  const response = await fetch('/api' + (/^\/(trusts|evidence)(?:\/|$)/.test(path) ? '/dashboard' : '') + path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'API returned HTTP ' + response.status + '.');
  }
  if (responseType === "blob") return response.blob();
  if (responseType === "text") return response.text();
  return response.json();
}

export function measuresCsv(rows) {
  const headers = ['trust_id', 'period', 'measure', 'unit', 'reported_value', 'calculated_value',
    'status', 'denominator_basis', 'denominator_value', 'denominator_status', 'evidence_id', 'reason_code', 'reason'];
  const records = rows.map((row) => [
    row.trust_id, row.period, row.measure, row.unit, row.reported_value, row.calculated_value,
    row.status, row.denominator?.basis, row.denominator?.value, row.denominator?.reconciliation_status,
    row.evidence_id, row.reason_code, row.reason,
  ]);
  return [headers, ...records].map((record) => record.map((value) => {
    const text = String(value ?? '');
    const safe = /^[\s]*[=+@-]/.test(text) && !/^-\d+(\.\d+)?$/.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  }).join(',')).join('\r\n') + '\r\n';
}

export function downloadMeasures(trustId, period, rows) {
  saveDownload(new Blob([measuresCsv(rows)], { type: 'text/csv;charset=utf-8' }),
    'read-the-loans-' + trustId + '-' + period + '.csv');
}

export function saveDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function findTrusts(trusts, query) {
  const terms = query.trim().toLowerCase().split(/\s+/);
  return trusts.filter((trust) => {
    const searchable = (trust.name + ' ' + trust.trust_id).toLowerCase();
    return terms.every((term) => searchable.includes(term));
  });
}

// Corrections keep the same trust, month and evidence URL. Hide the previous
// response while the new snapshot loads, unmounting its dependent previews.
export function currentResponse(request, path, revision) {
  return request && request.path === path && request.revision === revision ? request : null;
}


export function filingPollState(previous, data) {
  const snapshotId = data.snapshot_id;
  const changed = previous.snapshotId && snapshotId && previous.snapshotId !== snapshotId;
  return {
    data,
    snapshotId: snapshotId || previous.snapshotId,
    revision: previous.revision + (changed ? 1 : 0),
  };
}

// A clean EDGAR check changes freshness without a new snapshot. Take the poll's
// status only when it describes the snapshot whose measures are on screen.
export function currentFreshness(payload, poll) {
  if (!payload) return undefined;
  if (!poll?.freshness || poll.snapshot_id !== payload.snapshot_id) return payload.freshness;
  return { ...payload.freshness, ...poll.freshness };
}

export function evidenceAmount(value, unit) {
  const number = formatValue(value, unit);
  return value != null && (unit === 'loans' || unit === 'count') ? number + ' loans' : number;
}

export function loanFileBreakdown(record) {
  if (!record?.late_groups || !['late_count', 'late_balance'].includes(record.measure)) return [];
  return Object.entries(record.late_groups).map(([range, group]) => ({
    label: range + ' days past due',
    value: record.measure === 'late_count' ? group.loans : group.balance,
  }));
}
