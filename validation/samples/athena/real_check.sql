-- Athena check on REAL data (issue #27), using Lokesh's existing setup. Nothing to create, read-only.
-- Workgroup: rtl-loan-tape   Table: rtl_analytics.loan_month_v2   Trust: CarMax 2019-1 (CIK 1762278)
-- Same SQL as athena/late_measures.sql; the only addition is the WHERE line (the table needs a cik filter).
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
FROM rtl_analytics.loan_month_v2
WHERE cik = '1762278'
GROUP BY cik, CAST(seq AS INTEGER)
ORDER BY cik, seq;
