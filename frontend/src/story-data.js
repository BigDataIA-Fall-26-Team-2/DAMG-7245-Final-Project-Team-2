// Facts for the home page story. The CarMax Auto Owner Trust 2019-1 numbers (June to July 2022), their
// servicer report lines and both SEC links come from the published evidence run (run 20261214T160217Z).

export const example = {
  trust: 'CarMax Auto Owner Trust 2019-1',
  sentence: 'Delinquency increased in July 2022.',
  // Each figure is matched to this line of the July 2022 servicer report (Ex. 99.1).
  measures: [
    { id: 'count', label: 'Late loan count', before: 1331, after: 1335, unit: 'count', line: '74e' },
    { id: 'balance', label: 'Late loan balance', before: 14433950.26, after: 14018770.88, unit: 'USD', line: '74e' },
    { id: 'share', label: 'Late share of pool balance', before: 5.7598, after: 5.9794, unit: 'percent', line: '74f' },
  ],
  poolBalance: { value: 234449903.54, line: '5' },
  // Lines 74e and 74f as printed in the July 2022 servicer report (report_text in the evidence run).
  filingLines: [
    { line: '74e', text: 'Total Past Due (sum a - d)', cells: ['1,335', '$ 14,018,770.88'], marked: 1 },
    { line: '74f', text: 'Delinquent Loans as a percentage of end of period Pool Balance (Ln 74e / Ln 5)', cells: ['5.9794 %'] },
  ],
  reportUrl: 'https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm',
  loanUrl: 'https://www.sec.gov/Archives/edgar/data/1762278/000176227822000041/cart20191.xml',
  revised: 'Four more loans were over 30 days late, but their balance fell by $415,179.38.',
};

export const scale = { trusts: 12, xmlGigabytes: 97.2, loanMonthRecordsMillions: 29.7, loanFileMegabytes: 160 };

export const evidenceRun = { months: 604, passed: 504 };

export const chapters = [
  {
    id: 'memo',
    kicker: 'The claim',
    title: 'An analyst writes one sentence',
    caption: 'A credit memo says delinquency increased in July 2022 for CarMax Auto Owner Trust 2019-1. It sounds simple.',
    duration: 5200,
  },
  {
    id: 'doubt',
    kicker: 'The doubt',
    title: 'The reviewer asks: which number?',
    caption: 'Delinquency can mean the late loan count, the late balance, or the late share of the pool. They do not always move together.',
    duration: 4600,
  },
  {
    id: 'filings',
    kicker: 'The source',
    title: 'The answer is in SEC filings',
    caption: 'Every month each trust files a servicer report and a loan-by-loan file with SEC EDGAR. One loan file is about 160 MB of XML.',
    duration: 5400,
  },
  {
    id: 'pipeline',
    kicker: 'The pipeline',
    title: 'Every day, the app reads the new filings',
    caption: 'The app downloads each new filing, turns the loan XML into Parquet files in S3 and checks every month against the servicer report. A month that does not match is held with a reason.',
    duration: 5800,
  },
  {
    id: 'check',
    kicker: 'The check',
    title: 'Every number shows where it came from',
    caption: 'Python counts the late loans in the loan file and matches each total to a line of the servicer report. On the Trust dashboard, click a figure to see its formula. Click an input, and the SEC filing opens at that line with the number marked.',
    duration: 9500,
  },
  {
    id: 'review',
    kicker: 'The review',
    title: 'More loans were late, but they owed less',
    caption: 'So the analyst rewrites the sentence and attaches the filing evidence. The reviewer checks it and approves the revision. Then the memo exports to Word.',
    duration: 7000,
  },
];

export function direction(measure) {
  const change = measure.after - measure.before;
  if (change > 0) return 'up';
  if (change < 0) return 'down';
  return 'flat';
}
