// Return cell positions only when a supported filing layout identifies the source unambiguously.
const totalPastDueLine = (line) => /^\d+e$/i.test(line ?? '');
const digits = (text) => /^\d+(?:,\d{3})*$/.test(text) ? BigInt(text.replaceAll(',', '')) : null;
const count = (value) => /^(\d+)(?:\.0+)?$/.test(String(value)) ? BigInt(String(value).split('.')[0]) : null;
const cents = (text) => {
  const match = /^(-?)(\d+(?:,\d{3})*)(?:\.(\d{1,2})0*)?$/.exec(String(text).trim());
  return match ? (BigInt(match[2].replaceAll(',', '')) * 100n + BigInt((match[3] ?? '').padEnd(2, '0'))) *
    (match[1] ? -1n : 1n) : null;
};

export function verifiedFilingCells(rows, { line, kind, unit, value }) {
  if (value == null) return [];
  if (line?.startsWith('delinquency rows') && ['USD', 'loans', 'count'].includes(unit)) {
    const labels = ['31-60 days', '61-90 days', '91-120 days', '>120 days'];
    const tables = new Set(rows.filter(({ tableRows: [top, bottom] }) =>
      top?.slice(-4).join('|').toLowerCase() === 'delinquency|total|total balance|percent' &&
      bottom?.slice(-3).join('|').toLowerCase() === 'stratification|accounts|delinquent'
    ).map((row) => row.table));
    if (tables.size !== 1) return [];
    const selected = labels.map((label) => {
      const matches = rows.filter((row) => tables.has(row.table) &&
        row.cells.some(({ text }) => text.toLowerCase().replace(/\s*[-–]\s*/g, '-').replace(/^>\s*/, '>') === label));
      if (matches.length !== 1) return null;
      const row = matches[0];
      const start = row.cells.findIndex(({ text }) => text.toLowerCase().replace(/\s*[-–]\s*/g, '-').replace(/^>\s*/, '>') === label);
      const [account, balance, percent, suffix] = row.cells.slice(start + 1);
      if (!account || !balance || !percent || suffix?.text !== '%' ||
          digits(account.text) === null || !/^\d[\d,]*\.\d{2}$/.test(balance.text) || !/^\d+\.\d+$/.test(percent.text)) return null;
      const cell = unit === 'USD' ? balance : account;
      return { cell, amount: unit === 'USD' ? cents(cell.text) : digits(cell.text) };
    });
    if (selected.some((entry) => !entry || entry.amount === null)) return [];
    const target = unit === 'USD' ? cents(value) : count(value);
    return selected.reduce((total, entry) => total + entry.amount, 0n) === target
      ? selected.map(({ cell }) => cell.index) : [];
  }
  const candidates = [];
  for (const { cells, tableRows } of rows) {
    const [a, b, c, d] = cells;
    let cell;
    if (kind === 'denominator' && /^(aggregate receivables principal balance)$/i.test(a?.text) &&
        tableRows[0]?.slice(-3).join('|').toLowerCase() === 'original balance|beginning balance|ending balance' &&
        cells.length === 4) cell = d;
    if (line === '5' && /^5\.$/.test(a?.text) &&
        /pool balance on the close of the last day of the related collection period/i.test(b?.text) &&
        c?.text === '$' && cells.length === 4) cell = d;
    if (totalPastDueLine(line) && ['USD', 'loans', 'count'].includes(unit) && /^e\.\s+total past due\s*\(sum a\s*-\s*d\)$/i.test(a?.text) &&
        c?.text === '$' && cells.length === 4) cell = unit === 'USD' ? d : b;
    if (/^\d+f$/i.test(line ?? '') && unit === 'percent' && /^f\.\s+delinquent loans as a percentage of end of period pool balance/i.test(a?.text) &&
        c?.text === '%' && cells.length === 3) cell = b;
    if (cell) candidates.push(cell);
  }
  if (candidates.length !== 1) return [];
  const cell = candidates[0];
  if (unit === 'percent') {
    const normalize = (text) => /^\d+(?:\.\d+)?$/.test(text) ? text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '') : null;
    const target = normalize(String(value));
    return target !== null && normalize(cell.text) === target ? [cell.index] : [];
  }
  const target = unit === 'USD' ? cents(value) : count(value);
  return target !== null && (unit === 'USD' ? cents(cell.text) : digits(cell.text)) === target ? [cell.index] : [];
}

// Use the same verified cells as the highlight, or verify the inputs of a printed total.
export function verifiedFilingBreakdown(rows, indices, figure = {}) {
  if (indices.length === 1 && totalPastDueLine(figure.line) &&
      ['USD', 'loans', 'count'].includes(figure.unit)) {
    const totalRow = rows.find(({ cells }) => cells.some(({ index }) => index === indices[0]));
    const labels = ['31 to 60', '61 to 90', '91 to 120', '121 or more'];
    const money = figure.unit === 'USD';
    const parse = money ? cents : digits;
    const parts = labels.map((range) => {
      const matches = rows.filter(({ table, cells: [label] }) => table === totalRow?.table &&
        label?.text.toLowerCase().replace(/^[a-d]\.\s*/, '') === range + ' days past due');
      const cells = matches.length === 1 ? matches[0].cells : [];
      const cell = money && cells[2]?.text === '$' ? cells[3] : money ? null : cells[1];
      const amount = cell ? parse(cell.text) : null;
      return amount === null ? null : { label: range + ' days past due', value: cell.text.replaceAll(',', ''), amount };
    });
    const target = money ? cents(figure.value) : count(figure.value);
    if (parts.every(Boolean) && parts.reduce((sum, part) => sum + part.amount, 0n) === target) {
      return parts.map(({ label, value }) => ({ label, value }));
    }
    return [];
  }
  if (indices.length < 2) return [];
  const selected = new Set(indices);
  return rows.flatMap(({ cells }) => cells.filter(({ index }) => selected.has(index)).map(({ text }) => ({
    label: cells.find(cell => /days/i.test(cell.text))?.text,
    value: text.replaceAll(',', ''),
  }))).filter(({ label }) => label);
}
