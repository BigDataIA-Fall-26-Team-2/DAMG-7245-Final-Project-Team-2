import { formatValue, monthLabel } from './evidence.js';

const measureUnits = { late_count: 'loans', late_balance: 'USD', late_share: 'percent' };

export function suggestedQuestion(trustName, period) {
  return `What was the late share for ${trustName} in ${monthLabel(period)}?`;
}

export function formatAskCell(value, column, row, columns) {
  if (value == null) return 'Unavailable';
  // Only the approved view's value column has a row-level measure unit. Never
  // apply that unit to CIKs, dates, counts of rows, or arbitrary SQL expressions.
  if (columns[column] !== 'value') return String(value);
  const cell = (name) => row[columns.indexOf(name)];
  const measure = cell('measure') ?? String(cell('evidence_id') ?? '').split(':').at(-1);
  const unit = cell('unit') ?? measureUnits[measure];
  if (!['USD', 'percent', 'loans'].includes(unit)
      || !/^-?\d+(\.\d+)?$/.test(String(value))) return String(value);
  return formatValue(value, unit);
}
