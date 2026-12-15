# Athena SQL and the Athena check

Owner: Dhruvi (Athena SQL and Glue table definitions; Sai Lokesh provides the AWS access).

| File | What it is |
| --- | --- |
| `late_measures.sql` | The late-loan numbers (rules-v2) per trust-month: late count, late balance, the 4 day groups, the loan-file pool and the empty-field counts. The same text runs in DuckDB and in Athena. |
| `fixture.py` | The fixed fixture: 2 small loan files made with the real converter (`pipeline/parse.py`). Each loan tests one trap: day 30 vs 31, group edges, $0 and below-$0 balances, loans that left the pool, all 8 decimals, a very large amount, empty fields. |
| `expected.json` | The answers, worked out by hand. |
| `parity.py` | Runs the SQL in DuckDB or Athena, compares the results with `expected.json`, and prints the Glue table definitions. |

## Why the SQL looks the way it does

- It uses `SUM(CASE WHEN ...)` rather than DuckDB's `count(*) filter (...)`, so it runs in both engines.
- There is no division in SQL. DuckDB turns `DECIMAL / DECIMAL` into an approximate `DOUBLE`, while Athena keeps `DECIMAL`. So the late share is computed in Python with exact `Decimal`, the same way `pipeline/evidence.py` does it.
- The Glue tables are written by code from `pipeline/parse.py`'s schema. That way the money columns are always `decimal(20,8)` and never `double`, and they cannot drift from what the converter writes. There is no crawler.

## Matching rules (README stage 5)

- Counts must be exactly equal.
- Money must be equal to the cent.
- The share must equal the expected value to 8 decimals.
- Two engines that read the same file should agree to every decimal. A money value that is within a cent but not exact still passes, but it is listed as a warning.

## How to run

```bash
python -m athena.parity duckdb                                   # on the laptop, no AWS
python -m pytest -q tests/test_athena_parity.py                  # also checks it equals pipeline/evidence.py
```

**Before a release (needs AWS access from Sai Lokesh, plus `pip install boto3`):**

```bash
python -m athena.parity fixture --out /tmp/rtl_fixture
aws s3 cp /tmp/rtl_fixture s3://BUCKET/athena_check/fixture/ --recursive
python -m athena.parity athena --setup --database rtl_check \
  --location s3://BUCKET/athena_check/fixture/ --output s3://BUCKET/athena_results/
```

The result, the Athena engine version and the bytes scanned are saved to `athena/results/athena.json`. Bytes scanned also feeds the cost tracking (workplan B5).

**The real loan table:**

```bash
python -m athena.parity ddl --location s3://BUCKET/athena_check/fixture/ \
  --production-location s3://BUCKET/final-project/curated/loan_month_v2/
```

This prints `loan_month_v2`, partitioned by `cik`, with injected partition projection. Every query must filter `cik` by explicit values. Run both printed statements separately in Athena: CREATE handles new tables; ALTER upgrades existing enum-projection tables, so new trust IDs need no DDL edit.

## Dashboard loan tape

Set `RTL_ATHENA_DATABASE` to the Glue database hosting `loan_month_v2` and
`RTL_ATHENA_WORKGROUP` to a workgroup in the same AWS Region. Create the table
with `athena.parity ddl` using the project S3 loan-month prefix. Use a workgroup
with an enforced private result location, encryption, a bytes-scanned limit and
short result retention. The service role needs query start/status/results/stop
permissions for that workgroup, Glue table read access, S3 read access to the
loan data and read/write access to the results prefix.

The API selects only the requested trust and the exact loan accessions pinned
by the dashboard publication for the selected and previous calendar months.
A missing prior month produces a current-only tape. If a listed file has no
rows or asset IDs are missing or duplicated, the comparison reports an error
rather than inventing transitions. The preview returns 60 rows plus totals;
CSV exports stop above 150,000 rows. The CSV also includes payment, charge-off
and zero-balance fields from the filing. Import the asset ID column as text
when opening the CSV in a spreadsheet to retain any leading zeros.


The transition summary uses `days_late > 30 AND zero_balance_code IS NULL`, without excluding zero or negative balances. Became-late includes newly observed late loans; stopped-being-late is caught-up plus left-pool. Caught-up requires an active current row at most 30 days late; left-pool requires a previously late loan now absent or with a zero-balance code. Unknown active delinquency values remain unavailable. Closed-in-both-months rows sort with unchanged rows, behind transitions. Raw day changes remain in the detailed movement column.

CSV asset IDs are preserved exactly, including leading `+`, `=`, and zeros. Import the CSV through a spreadsheet's text import flow and explicitly set `asset_number` to Text; direct opening can interpret IDs as formulas. Other exported text retains formula escaping.

The 30-second query deadline includes result pagination and row consumption. It is checked before and after each result page and for every row; individual AWS operations retain bounded connection/read timeouts and retries, so an in-flight operation may finish after the deadline before the error is returned. A timeout returns HTTP 504, discards the incomplete export, and releases the request slot.
