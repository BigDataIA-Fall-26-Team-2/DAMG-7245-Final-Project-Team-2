import { formatValue, monthLabel, names, statuses } from './evidence.js';

const measureUnits = { late_count: 'loans', late_balance: 'USD', late_share: 'percent' };
const measures = Object.keys(measureUnits);

// Plain column names for the approved views (#80). Other aliases keep their own name.
const columnNames = { trust: 'Trust', lender: 'Lender', cik: 'SEC CIK', report_month: 'Month', measure: 'Measure',
  value: 'Value', unit: 'Unit', evidence_id: 'Evidence', report_line: 'Filing line', status: 'Status',
  reason: 'Reason', reason_code: 'Reason code', rules_version: 'Rules version', definition: 'Definition',
  formula: 'Formula' };

// The dashboard's label: Ask's late_share is the dashboard's report-basis share.
export function askMeasureLabel(measure) {
  return names[measure === 'late_share' ? 'late_share_report_basis_pct' : measure] ?? measure;
}

export function columnLabel(name) {
  return columnNames[name] ?? (measures.includes(name) ? askMeasureLabel(name) : name);
}

// An Ask evidence ID (cik:month:measure) as the dashboard evidence panel names it.
export function dashboardEvidenceId(snapshotId, id) {
  return snapshotId + ':' + id.replace(/:late_share$/, ':late_share_report_basis_pct');
}

// Measure code names in definitions and formulas ("late_balance / report end-of-period pool balance
// * 100") in words.
export function plainWords(text) {
  return String(text ?? '').replace(/\blate_(count|balance|share)\b/g, (_, m) =>
    ({ count: 'number of late loans', balance: 'late balance', share: 'late share' })[m]);
}

export function suggestedQuestion(trustName, period) {
  return `What was the late share for ${trustName} in ${monthLabel(period)}?`;
}

export function formatAskCell(value, column, row, columns, sql = '') {
  if (value == null) return 'Unavailable';
  // Only the approved view's value column has a row-level measure unit. Never
  // apply that unit to CIKs, dates, counts of rows, or arbitrary SQL expressions.
  // A column named exactly after a measure ("value AS late_share") counts as the value only when the
  // row's unit or evidence ID confirms that measure's unit (#80); no unit is guessed from the name.
  const alias = measures.includes(columns[column]) ? columns[column] : null;
  if (columns[column] !== 'value' && !alias) return String(value);
  if (/\bjoin\b/i.test(sql) || ['value', 'unit', 'measure', 'evidence_id'].some(
    (name) => columns.filter((column) => column === name).length > 1)) return String(value);
  const cell = (name) => row[columns.indexOf(name)];
  if (alias && cell('unit') == null && cell('evidence_id') == null) return String(value);
  const measure = alias ?? cell('measure') ?? String(cell('evidence_id') ?? '').split(':').at(-1);
  const evidenceMeasure = String(cell('evidence_id') ?? '').split(':').at(-1);
  const units = [cell('unit'), measureUnits[measure], measureUnits[evidenceMeasure]].filter(Boolean);
  if (new Set(units).size !== 1) return String(value);
  const unit = units[0];
  if (!['USD', 'percent', 'loans'].includes(unit)
      || !/^-?\d+(\.\d+)?$/.test(String(value))) return String(value);
  return formatValue(value, unit);
}

// A cell as shown in the table: months, measures and statuses in words (as on the dashboard), values
// formatted by formatAskCell.
export function displayAskCell(value, column, row, columns, sql = '') {
  const name = columns[column];
  if (name === 'report_month' && /^\d{4}-\d{2}$/.test(String(value))) return monthLabel(String(value));
  if (name === 'measure' && measures.includes(value)) return askMeasureLabel(value);
  if (name === 'status' && Object.hasOwn(statuses, value)) return statuses[value];
  return formatAskCell(value, column, row, columns, sql);
}

// Columns to show: the unit column is left out once every value it describes is formatted with it.
export function visibleColumns({ columns, rows, sql = '' }) {
  const all = columns.map((_, index) => index);
  const unit = columns.indexOf('unit');
  if (unit < 0 || columns.lastIndexOf('unit') !== unit) return all;
  const valueColumns = all.filter((index) => columns[index] === 'value' || measures.includes(columns[index]));
  const formatted = valueColumns.length > 0 && rows.length > 0 && rows.every((row) => valueColumns.every((index) =>
    row[index] == null || formatAskCell(row[index], index, row, columns, sql) !== String(row[index])));
  return formatted ? all.filter((index) => index !== unit) : all;
}
