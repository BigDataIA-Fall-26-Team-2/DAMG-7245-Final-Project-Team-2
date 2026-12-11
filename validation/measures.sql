-- Late measures for one trust-month, from the loan_month table.
-- Same SQL runs in DuckDB (laptop, tests) and Athena (cloud).
-- Late = ending balance > 0 and days past due > 30. Missing values are counted, not zeroed.
SELECT
    COUNT(*) FILTER (WHERE end_balance > 0 AND days_past_due > 30)                   AS late_count,
    COALESCE(SUM(end_balance) FILTER (WHERE end_balance > 0 AND days_past_due > 30), 0) AS late_balance,
    SUM(end_balance)                                                                  AS pool_balance,
    COUNT(*) FILTER (WHERE end_balance > 0 AND days_past_due IS NULL)                 AS owing_missing_days,
    COUNT(*) FILTER (WHERE end_balance IS NULL)                                       AS missing_balance,
    COUNT(*) - COUNT(DISTINCT asset_number)                                           AS duplicate_ids,
    COUNT(*)                                                                          AS loans
FROM loan_month
WHERE trust_id = $trust_id AND period = $period
