import csv
from decimal import Decimal
import json
import subprocess
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from athena.compare_real import GROUPS


@pytest.mark.parametrize("case,expected", [
    ("match", "Fields compared: 15, mismatches: 0"), ("empty", "No Athena months"),
    ("duplicate", "Duplicate Athena month"), ("reverse", "Duplicate Athena month"),
    ("measure", "Duplicate evidence measure"), ("missing", "Missing loan_file_pool_balance"),
    ("null", "Missing loan_file_pool_balance"), ("cent", "MISMATCH"),
])
def test_comparison_exit_status(tmp_path, case, expected):
    row = dict(cik="1762278", seq=1, loan_rows=1, late_count=0, late_balance=0,
               late_below_zero_n=0, empty_days_late_n=0, empty_balance_n=0,
               pool_balance_loan_file="1.01" if case == "cent" else "1.00")
    row.update({field: 0 for pair in GROUPS.values() for field in pair})
    rows = [] if case == "empty" else [row]
    if case in ("duplicate", "reverse"):
        rows.insert(int(case == "reverse"), dict(row, late_count=1))
    source = tmp_path / "result.csv"
    with source.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=row)
        writer.writeheader()
        writer.writerows(rows)
    inputs = dict(loan_rows=1, late_groups={g: dict(loans=0, balance="0") for g in GROUPS},
                  late_loans_below_zero=dict(loans=0), loans_in_pool_with_empty_days_late=dict(loans=0),
                  loans_in_pool_with_empty_balance=0)
    records = [dict(cik=row["cik"], seq=1, run_id="A", measure=m, inputs=json.dumps(inputs),
                    computed_value=Decimal("0"), loan_file_pool_balance=None if case == "null" else Decimal("1.00"))
               for m in ("late_count", "late_balance", "late_share")]
    if case == "missing":
        records.pop()
    if case == "measure":
        records.append(records[0])
    evidence = tmp_path / "evidence.parquet"
    pq.write_table(pa.Table.from_pylist(records), evidence)
    result = subprocess.run([sys.executable, "-m", "athena.compare_real", source, evidence],
                            capture_output=True, text=True)
    assert result.returncode == (0 if case == "match" else 1)
    assert expected in result.stdout + result.stderr


@pytest.mark.parametrize("args,exit_code,expected", [
    (["--help"], 0, "Pipeline evidence parquet file"),
    (["athena.csv"], 2, "the following arguments are required: evidence_parquet"),
    (["athena.csv", "evidence.parquet", "extra"], 2, "unrecognized arguments: extra"),
])
def test_comparison_cli_arguments(args, exit_code, expected):
    result = subprocess.run([sys.executable, "-m", "athena.compare_real", *args],
                            capture_output=True, text=True)
    assert result.returncode == exit_code
    assert expected in result.stdout + result.stderr
    assert "Traceback" not in result.stderr
