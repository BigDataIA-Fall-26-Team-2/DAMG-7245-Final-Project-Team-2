import { formatValue, monthLabel } from './evidence.js';

const measureUnits = { late_count: 'loans', late_balance: 'USD', late_share: 'percent' };

export function suggestedQuestion(trustName, period) {
  return `What was the late share for ${trustName} in ${monthLabel(period)}?`;
}

export function formatAskCell(value, column, row, columns, sql = '') {
  if (value == null) return 'Unavailable';
  // Only the approved view's value column has a row-level measure unit. Never
  // apply that unit to CIKs, dates, counts of rows, or arbitrary SQL expressions.
  if (columns[column] !== 'value') return String(value);
  if (/\bjoin\b/i.test(sql) || ['value', 'unit', 'measure', 'evidence_id'].some(
    (name) => columns.filter((column) => column === name).length > 1)) return String(value);
  const cell = (name) => row[columns.indexOf(name)];
  const measure = cell('measure') ?? String(cell('evidence_id') ?? '').split(':').at(-1);
  const evidenceMeasure = String(cell('evidence_id') ?? '').split(':').at(-1);
  const units = [cell('unit'), measureUnits[measure], measureUnits[evidenceMeasure]].filter(Boolean);
  if (new Set(units).size !== 1) return String(value);
  const unit = units[0];
  if (!['USD', 'percent', 'loans'].includes(unit)
      || !/^-?\d+(\.\d+)?$/.test(String(value))) return String(value);
  return formatValue(value, unit);
}
