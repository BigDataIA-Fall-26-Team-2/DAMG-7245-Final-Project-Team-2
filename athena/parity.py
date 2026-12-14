"""The Athena check (README 7, "Before each release"): run the late-loan SQL on a fixed fixture and compare the
answers with the hand-recorded ones, so differences between DuckDB and Athena (SQL behaviour, decimal precision,
Parquet types) are caught before a release.

Everyday picture: two calculators add up the same receipt. If both give the hand-checked total, we trust them.

Rules for a match (README stage 5): counts exactly equal; money equal to the cent. Two engines reading the same file
should agree to all 8 decimals, so a money value that is within a cent but not exactly equal still passes but is
listed as a warning. The late share is computed from the SQL's exact sums with Python Decimal (late_measures.sql
explains why) and must equal the expected value to 8 decimals.

Usage:
  python -m athena.parity duckdb                         # build the fixture, run the SQL in DuckDB, compare
  python -m athena.parity fixture --out /tmp/rtl_fixture # write the fixture files (to upload to S3)
  python -m athena.parity ddl --location s3://BUCKET/athena_check/fixture/        # print the table definitions
  python -m athena.parity athena --database rtl_check --location s3://BUCKET/athena_check/fixture/ \
         --output s3://BUCKET/athena_results/ [--workgroup primary] [--setup]
      runs the same SQL in Athena (needs boto3 and AWS access from Sai Lokesh); --setup first creates the
      database and the fixture table. Results and bytes scanned go to athena/results/.
"""
import argparse
import datetime as dt
import json
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

import pyarrow as pa

from . import fixture

HERE = Path(__file__).parent
SQL = HERE / "late_measures.sql"
EXPECTED = HERE / "expected.json"
RESULTS = HERE / "results"
FIXTURE_TABLE = "loan_month_fixture"
Q8 = Decimal("0.00000001")
CENT = Decimal("0.005")

COUNTS = ("loan_rows", "late_count", "n_31_60", "n_61_90", "n_91_120", "n_121_plus", "late_below_zero_n",
          "empty_days_late_n", "empty_balance_n")
MONEY = ("late_balance", "b_31_60", "b_61_90", "b_91_120", "b_121_plus", "pool_balance_loan_file")

# The 12 cohort trusts (data/reference/trust_late_rules.csv), for the production table's partition list.
COHORT_CIKS = ("1762278", "1796587", "1825300", "1765880", "1784564", "1829012",
               "1763799", "1785489", "1793667", "1765910", "1807634", "1830976")


def sql(table):
    return SQL.read_text(encoding="utf-8").replace("{loans}", table)


# ---------------------------------------------------------------- answers -> one shape

def normalise(rows):
    """Rows (dicts, any engine; values may be text, int, Decimal) -> {"cik-seq": {measure: int | Decimal}}."""
    out = {}
    for r in rows:
        r = {k.lower(): v for k, v in r.items()}
        key = f"{r['cik']}-{int(r['seq'])}"
        got = {k: int(r[k]) for k in COUNTS}
        got.update({k: Decimal(str(r[k])) for k in MONEY})
        pool = got["pool_balance_loan_file"]
        got["late_share_loan_file_pool"] = (got["late_balance"] / pool * 100).quantize(Q8) if pool else None
        out[key] = got
    return out


def compare(expected, got):
    """-> (problems, warnings): lists of text. Empty problems = the engine passes."""
    problems, warnings = [], []
    for key in sorted(set(expected) | set(got)):
        if key not in got:
            problems.append(f"{key}: missing from the engine's answer")
            continue
        if key not in expected:
            problems.append(f"{key}: the engine returned a trust-month that is not in the fixture")
            continue
        e, g = expected[key], got[key]
        for k in COUNTS:
            if int(e[k]) != g[k]:
                problems.append(f"{key} {k}: expected {e[k]}, got {g[k]}")
        for k in MONEY:
            diff = g[k] - Decimal(e[k])
            if abs(diff) >= CENT:
                problems.append(f"{key} {k}: expected {e[k]}, got {g[k]} (difference {diff})")
            elif diff != 0:
                warnings.append(f"{key} {k}: within a cent but not exact (difference {diff}); check decimal types")
        share = g["late_share_loan_file_pool"]
        if share is None or share != Decimal(e["late_share_loan_file_pool"]):
            problems.append(f"{key} late_share_loan_file_pool: expected {e['late_share_loan_file_pool']}, got {share}")
    return problems, warnings


def expected():
    return {k: v for k, v in json.loads(EXPECTED.read_text(encoding="utf-8")).items() if not k.startswith("_")}


# ---------------------------------------------------------------- engines

def run_duckdb(paths):
    import duckdb
    con = duckdb.connect()
    files = "[" + ", ".join("'" + Path(p).as_posix().replace("'", "''") + "'" for p in paths) + "]"
    con.execute(f"create view {FIXTURE_TABLE} as select * from read_parquet({files}, hive_partitioning = false)")
    cur = con.execute(sql(FIXTURE_TABLE))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()], {"engine": "duckdb", "version": duckdb.__version__}


def _athena_query(client, query, database, output, workgroup):
    args = {"QueryString": query, "WorkGroup": workgroup}
    if database:
        args["QueryExecutionContext"] = {"Database": database}
    if output:
        args["ResultConfiguration"] = {"OutputLocation": output}
    qid = client.start_query_execution(**args)["QueryExecutionId"]
    while True:
        ex = client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        state = ex["Status"]["State"]
        if state in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)
    if state != "SUCCEEDED":
        raise SystemExit(f"Athena query {qid} {state}: {ex['Status'].get('StateChangeReason', '')}")
    return qid, ex


def run_athena(database, location, output, workgroup="primary", setup=False, region=None):
    import boto3
    client = boto3.client("athena", region_name=region)
    if setup:
        _athena_query(client, f"CREATE DATABASE IF NOT EXISTS {database}", None, output, workgroup)
        _athena_query(client, f"DROP TABLE IF EXISTS {database}.{FIXTURE_TABLE}", database, output, workgroup)
        _athena_query(client, fixture_ddl(database, location), database, output, workgroup)
    qid, ex = _athena_query(client, sql(f"{database}.{FIXTURE_TABLE}"), database, output, workgroup)
    rows, header = [], None
    for page in client.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        for r in page["ResultSet"]["Rows"]:
            values = [c.get("VarCharValue") for c in r["Data"]]
            if header is None:
                header = values
                continue
            rows.append(dict(zip(header, values)))
    stats = ex.get("Statistics", {})
    return rows, {"engine": "athena", "query_id": qid, "workgroup": workgroup,
                  "engine_version": ex.get("EngineVersion", {}).get("EffectiveEngineVersion"),
                  "bytes_scanned": stats.get("DataScannedInBytes"), "run_ms": stats.get("TotalExecutionTimeInMillis")}


# ---------------------------------------------------------------- Glue table definitions (explicit, no crawler)

def _hive_type(t):
    if pa.types.is_decimal(t):
        return f"decimal({t.precision},{t.scale})"
    if pa.types.is_int64(t):
        return "bigint"
    if pa.types.is_list(t):
        return f"array<{_hive_type(t.value_type)}>"
    if pa.types.is_string(t):
        return "string"
    raise ValueError(f"no Athena type for {t}")


def _columns(skip=()):
    from pipeline import parse
    sch = parse.schema({"cik": "", "seq": "", "loan_accession": ""})       # exactly the columns the converter writes
    return ",\n".join(f"  `{f.name}` {_hive_type(f.type)}" for f in sch if f.name not in skip)


def fixture_ddl(database, location):
    """The fixture table: every column the converter writes, one flat folder, not partitioned."""
    return (f"CREATE EXTERNAL TABLE IF NOT EXISTS {database}.{FIXTURE_TABLE} (\n{_columns()}\n)\n"
            f"STORED AS PARQUET\nLOCATION '{location}'")


def production_ddl(database, location):
    """The real loan table (data/curated/loan_month_v2 in S3, folders cik=<cik>/seq=NNN.parquet). cik is the
    partition, so a query for one trust reads only its folder; partition projection lists the 12 cohort trusts,
    so no crawler or MSCK REPAIR is needed. Add a CIK here when a trust is added."""
    location = location.rstrip("/") + "/"
    return (f"CREATE EXTERNAL TABLE IF NOT EXISTS {database}.loan_month_v2 (\n{_columns(skip=('cik',))}\n)\n"
            f"PARTITIONED BY (`cik` string)\nSTORED AS PARQUET\nLOCATION '{location}'\nTBLPROPERTIES (\n"
            f"  'projection.enabled' = 'true',\n  'projection.cik.type' = 'enum',\n"
            f"  'projection.cik.values' = '{','.join(COHORT_CIKS)}',\n"
            f"  'storage.location.template' = '{location}cik=${{cik}}/'\n)")


# ---------------------------------------------------------------- run

def check(rows, info):
    problems, warnings = compare(expected(), normalise(rows))
    rec = {**info, "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "status": "PASS" if not problems else "FAIL", "problems": problems, "warnings": warnings,
           "trust_months": len(rows)}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{info['engine']}.json").write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("duckdb")
    f = sub.add_parser("fixture")
    f.add_argument("--out", required=True)
    d = sub.add_parser("ddl")
    d.add_argument("--database", default="rtl_check")
    d.add_argument("--location", required=True, help="S3 folder of the fixture files")
    d.add_argument("--production-location", help="S3 folder of loan_month_v2 (prints that table too)")
    a = sub.add_parser("athena")
    a.add_argument("--database", default="rtl_check")
    a.add_argument("--location", required=True)
    a.add_argument("--output", help="S3 folder for Athena's result files (not needed if the workgroup sets one)")
    a.add_argument("--workgroup", default="primary")
    a.add_argument("--region")
    a.add_argument("--setup", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "fixture":
        for p in fixture.build(args.out):
            print(p)
        return 0
    if args.cmd == "ddl":
        print(fixture_ddl(args.database, args.location) + ";\n")
        if args.production_location:
            print(production_ddl(args.database, args.production_location) + ";")
        return 0
    if args.cmd == "duckdb":
        with tempfile.TemporaryDirectory() as tmp:
            rows, info = run_duckdb(fixture.build(tmp))
    else:
        rows, info = run_athena(args.database, args.location, args.output, args.workgroup, args.setup, args.region)
    rec = check(rows, info)
    print(f"{info['engine']}: {rec['status']} ({rec['trust_months']} trust-months)")
    for line in rec["problems"]:
        print("  PROBLEM", line)
    for line in rec["warnings"]:
        print("  warning", line)
    if info.get("bytes_scanned") is not None:
        print(f"  bytes scanned: {info['bytes_scanned']}")
    return 0 if rec["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
