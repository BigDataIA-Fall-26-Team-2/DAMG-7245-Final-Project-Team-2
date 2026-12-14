-- Late-loan measures (rules-v2), one row per trust-month.
-- The SAME text runs in DuckDB (laptop, pytest) and in Amazon Athena (Trino engine). {loans} is the table name.
--
-- Late = the loan is in the pool (no zeroBalanceCode) and more than 30 days past due, whatever its balance
-- (docs/validation_spec.md 2.2; pipeline/evidence.py LATE).
--
-- Written to be portable on purpose:
--   * CASE WHEN inside SUM, not "count(*) filter (where ...)" (DuckDB-only style in older Athena engines);
--   * the zero for an empty sum is DECIMAL(38, 8), the type both engines give a SUM of DECIMAL(20, 8);
--   * no division: DuckDB turns DECIMAL / DECIMAL into an approximate DOUBLE, Athena keeps DECIMAL, so the late
--     share is computed afterwards in Python with exact Decimal (athena/parity.py, same as pipeline/evidence.py).
SELECT
  cik,
  CAST(seq AS INTEGER) AS seq,
  COUNT(*) AS loan_rows,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus > 30 THEN 1 ELSE 0 END) AS late_count,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus > 30
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS late_balance,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 31 AND 60 THEN 1 ELSE 0 END) AS n_31_60,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 31 AND 60
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS b_31_60,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 61 AND 90 THEN 1 ELSE 0 END) AS n_61_90,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 61 AND 90
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS b_61_90,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 91 AND 120 THEN 1 ELSE 0 END) AS n_91_120,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus BETWEEN 91 AND 120
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS b_91_120,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus >= 121 THEN 1 ELSE 0 END) AS n_121_plus,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus >= 121
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS b_121_plus,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus > 30
            AND reportingPeriodActualEndBalanceAmount < 0 THEN 1 ELSE 0 END) AS late_below_zero_n,
  COALESCE(SUM(CASE WHEN zeroBalanceCode IS NULL
                    THEN reportingPeriodActualEndBalanceAmount END), CAST(0 AS DECIMAL(38, 8))) AS pool_balance_loan_file,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND currentDelinquencyStatus IS NULL THEN 1 ELSE 0 END) AS empty_days_late_n,
  SUM(CASE WHEN zeroBalanceCode IS NULL AND reportingPeriodActualEndBalanceAmount IS NULL THEN 1 ELSE 0 END)
    AS empty_balance_n
FROM {loans}
GROUP BY cik, CAST(seq AS INTEGER)
ORDER BY cik, seq
