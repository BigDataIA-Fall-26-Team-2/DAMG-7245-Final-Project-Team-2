"""Tests for the Athena check (athena/): the late-loan SQL gives the hand-recorded answers on the fixed fixture,
agrees with the pipeline's own count (pipeline/evidence.py measure), stays portable to Athena, and the comparison
catches real differences.
Run:  python -m pytest -q tests/test_athena_parity.py
"""
from decimal import Decimal

import pytest

from athena import fixture, parity as P
from pipeline import evidence as E


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return fixture.build(tmp_path_factory.mktemp("fixture"))


def test_duckdb_gives_the_hand_recorded_answers(files):
    rows, _ = P.run_duckdb(files)
    problems, warnings = P.compare(P.expected(), P.normalise(rows))
    assert problems == [] and warnings == []


def test_same_numbers_as_the_pipeline(files):
    """The portable SQL and pipeline/evidence.py's measure() count the same loans the same way."""
    ours = P.normalise(P.run_duckdb(files)[0])
    theirs = E.measure(files)
    pairs = {"late_count": "late_count", "late_balance": "late_balance", "late_below_zero_n": "late_below_zero_n",
             "pool_balance_loan_file": "pool_balance_loan_file", "empty_days_late_n": "empty_days_late_n",
             "empty_balance_n": "empty_balance_n", "loan_rows": "loan_rows"}
    for name, lo, hi in E.GROUPS:
        tag = name.replace("-", "_").replace("+", "_plus")
        pairs[f"n_{tag}"], pairs[f"b_{tag}"] = f"n {name}", f"b {name}"
    assert len(theirs) == 2
    for (cik, seq), n in theirs.items():
        got = ours[f"{cik}-{seq}"]
        for mine, pipe in pairs.items():
            assert Decimal(got[mine]) == Decimal(n[pipe]), (cik, mine)


def test_sql_is_portable_to_athena():
    sqlglot = pytest.importorskip("sqlglot")   # CI installs it once PR #42 is merged
    text = P.sql("rtl_check.loan_month_fixture")
    sqlglot.parse_one(text, read="trino")                      # Athena's engine is Trino
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    low = code.lower()
    for duckdb_only in ("filter (", "read_parquet", "::", "group by all"):
        assert duckdb_only not in low, duckdb_only
    assert "/" not in code               # no division in SQL: the share is done in Decimal


def test_text_answers_like_athenas_give_the_same_result(files):
    """Athena returns every value as text; the comparison must not depend on the engine's types."""
    rows = [{k: str(v) for k, v in r.items()} for r in P.run_duckdb(files)[0]]
    assert P.compare(P.expected(), P.normalise(rows)) == ([], [])


def test_comparison_catches_real_differences():
    exp = P.expected()
    good = {k: {m: (int(v) if m in P.COUNTS else Decimal(v)) for m, v in d.items()} for k, d in exp.items()}
    for k in good:
        good[k]["late_share_loan_file_pool"] = Decimal(exp[k]["late_share_loan_file_pool"])
    assert P.compare(exp, good) == ([], [])

    one_cent = {k: dict(v) for k, v in good.items()}
    one_cent["1-1"]["late_balance"] += Decimal("0.01")
    assert any("late_balance" in p for p in P.compare(exp, one_cent)[0])

    float_noise = {k: dict(v) for k, v in good.items()}
    float_noise["1-1"]["b_31_60"] += Decimal("0.00000001")      # what a float engine might do
    problems, warnings = P.compare(exp, float_noise)
    assert problems == [] and any("not exact" in w for w in warnings)

    count = {k: dict(v) for k, v in good.items()}
    count["2-1"]["late_count"] = 3
    assert P.compare(exp, count)[0] == ["2-1 late_count: expected 2, got 3"]

    assert P.compare(exp, {"1-1": good["1-1"]})[0] == ["2-1: missing from the engine's answer"]


def test_table_definitions_use_the_converters_exact_types():
    ddl = P.fixture_ddl("rtl_check", "s3://bucket/athena_check/fixture/")
    assert "`reportingPeriodActualEndBalanceAmount` decimal(20,8)" in ddl      # exact money, never double
    assert "`currentDelinquencyStatus` bigint" in ddl and "`zeroBalanceCode` string" in ddl
    assert "`modificationTypeCode` array<string>" in ddl and "`cik` string" in ddl
    assert "double" not in ddl and "float" not in ddl
    prod = P.production_ddl("rtl_check", "s3://bucket/curated/loan_month_v2")
    assert "PARTITIONED BY (`cik` string)" in prod and "\n  `cik` string" not in prod   # cik only as the partition
    assert "'storage.location.template' = 's3://bucket/curated/loan_month_v2/cik=${cik}/'" in prod
    assert "projection.cik.values" not in prod and prod.count(",") > 70
    assert prod.count("'projection.cik.type' = 'injected'") == 2
    assert "ALTER TABLE rtl_check.loan_month_v2 SET TBLPROPERTIES" in prod
