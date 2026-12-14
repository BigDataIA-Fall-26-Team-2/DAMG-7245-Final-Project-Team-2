"""SQL guard and read-only store for Ask the Data (README 5.7 stage 8 guard tests). Run: pytest -q"""
import re
from decimal import Decimal

import pytest

from agent.sql_guard import Blocked, check_sql, run_guarded_sql
from agent.sql_store import MAX_ROWS, VIEWS, QueryFailed, SqlStore


# ---------- what is blocked ----------

@pytest.mark.parametrize("sql, why", [
    ("UPDATE verified_measures SET value = 0", "only a SELECT"),
    ("DELETE FROM verified_measures", "only a SELECT"),
    ("INSERT INTO verified_measures VALUES (1)", "only a SELECT"),
    ("DROP VIEW verified_measures", "only a SELECT"),
    ("CREATE TABLE x AS SELECT * FROM verified_measures", "only a SELECT"),
    ("SELECT value FROM verified_measures; SELECT 1", "one SQL statement"),
    ("SELECT value FROM verified_measures -- harmless\n; DROP VIEW definitions", "one SQL statement"),
    ("ATTACH 'other.db'", "only a SELECT"),
    ("COPY verified_measures TO 'out.csv'", "only a SELECT"),
    ("PRAGMA database_list", "only a SELECT"),
    ("SET enable_external_access = true", "only a SELECT"),
    ("INSTALL httpfs", "only a SELECT"),
    ("LOAD httpfs", "only a SELECT"),
    ("DESCRIBE verified_measures", "only a SELECT"),
    ("SELECT * FROM _evidence", "not an approved view"),                       # the table behind the views
    ("SELECT * FROM secrets", "not an approved view"),
    ("SELECT value FROM verified_measures UNION SELECT 1 FROM secrets", "not an approved view"),
    ("SELECT * FROM (SELECT * FROM secrets) s", "not an approved view"),
    ("SELECT * FROM information_schema.tables", "plain view name"),
    ("SELECT * FROM main.verified_measures", "plain view name"),
    ("SELECT * FROM read_parquet('/etc/passwd')", "table functions"),
    ("SELECT * FROM 'data/curated/evidence/evidence.parquet'", "not an approved view"),
    ("SELECT * FROM duckdb_tables()", "table functions"),
    ("SELECT * FROM glob('*')", "table functions"),
    ("SELECT getenv('HOME')", "getenv() is not allowed"),
    ("SELECT current_setting('threads')", "not allowed"),
    ("SELECT version()", "not allowed"),
    ("SELECT secret_column FROM verified_measures", "unknown or ambiguous column"),
    ("SELECT value INTO copy_table FROM verified_measures", "INTO is not allowed"),
    ("SELECT value FROM verified_measures WHERE cik = ?", "PLACEHOLDER is not allowed"),
    ("WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r) SELECT n FROM r", "recursive WITH"),
    ("", "empty"),
    ("SELEC value FRM verified_measures", "could not be parsed"),
    ("SELECT value FROM verified_measures WHERE " + " OR ".join(["cik = 'x'"] * 400), "longer than"),
])
def test_unsafe_or_unapproved_sql_is_blocked(sql_store, sql, why):
    with pytest.raises(Blocked, match=re.escape(why)):
        check_sql(sql, sql_store.schema)
    out = run_guarded_sql(sql, sql_store)
    assert not out.ok and out.rows == [] and why in out.blocked


# ---------- what is allowed, and the row limit ----------

def test_a_plain_select_runs_and_keeps_exact_decimals(sql_store):
    out = run_guarded_sql("SELECT report_month, value FROM verified_measures "
                          "WHERE cik = '1762278' AND measure = 'late_balance' ORDER BY report_month", sql_store)
    assert out.ok and out.columns == ["report_month", "value"]
    assert out.rows == [("2022-06", Decimal("14433950.26")), ("2022-07", Decimal("14018770.88"))]
    assert out.sql.endswith("LIMIT 100")


def test_with_join_aggregate_and_window_are_allowed(sql_store):
    sql = ("WITH m AS (SELECT report_month, value FROM verified_measures "
           "WHERE cik = '1762278' AND measure = 'late_count') "
           "SELECT report_month, value - lag(value) OVER (ORDER BY report_month) AS change FROM m "
           "ORDER BY report_month")
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and out.rows[-1] == ("2022-07", Decimal(4))
    out = run_guarded_sql("SELECT v.measure, d.definition FROM verified_measures v JOIN definitions d "
                          "ON v.measure = d.measure WHERE v.cik = '1762278' AND v.report_month = '2022-07' "
                          "ORDER BY v.measure", sql_store)
    assert out.ok and len(out.rows) == 3


@pytest.mark.parametrize("sql, limit", [
    ("SELECT value FROM verified_measures", 100),                 # missing: added
    ("SELECT value FROM verified_measures LIMIT 5000", 100),      # too large: lowered
    ("SELECT value FROM verified_measures LIMIT ALL", 100),
    ("SELECT value FROM verified_measures LIMIT 5", 5),           # within the limit: kept
    ("SELECT value FROM verified_measures UNION SELECT value FROM verified_measures", 100),
])
def test_row_limit_is_added_or_lowered(sql_store, sql, limit):
    g = check_sql(sql, sql_store.schema)
    assert g.sql.endswith(f"LIMIT {limit}") and g.limit_changed == (limit == 100)


def test_results_are_cut_at_the_row_limit_and_flagged(evidence_records):
    from conftest import CARMAX, make_record
    many = [make_record(CARMAX, f"{2000 + i // 12}-{i % 12 + 1:02d}", i + 1, "late_count", str(i))
            for i in range(MAX_ROWS + 20)]
    s = SqlStore(many)
    try:
        out = run_guarded_sql("SELECT report_month, value FROM verified_measures", s)
        assert out.ok and len(out.rows) == MAX_ROWS
        assert not out.truncated              # the guard's LIMIT 100 already cut it in SQL
        assert s.run("SELECT report_month FROM verified_measures").truncated   # the store's own cap
    finally:
        s.close()


# ---------- the views ----------

def test_verified_measures_has_only_reconciled_numbers(sql_store):
    out = run_guarded_sql("SELECT trust, measure FROM verified_measures WHERE cik = '9999999'", sql_store)
    assert out.rows == [("Example Auto Trust 2020-1", "late_count")]      # not the not_reconciled or held ones
    out = run_guarded_sql("SELECT measure, status FROM measure_status WHERE cik = '9999999' "
                          "ORDER BY measure", sql_store)
    assert out.rows == [("late_balance", "not_reconciled"), ("late_count", "reconciled"), ("late_share", "held")]


def test_measure_status_has_no_values_and_views_match_their_descriptions(sql_store):
    assert "value" not in sql_store.schema["measure_status"]
    assert not any("value" in c for c in sql_store.schema["measure_status"])
    for name, view in VIEWS.items():
        assert list(sql_store.schema[name]) == list(view["columns"]), name


def test_evidence_id_is_cik_month_measure(sql_store):
    out = run_guarded_sql("SELECT evidence_id FROM verified_measures WHERE cik = '1762278' "
                          "AND report_month = '2022-07' AND measure = 'late_share'", sql_store)
    assert out.rows == [("1762278:2022-07:late_share",)]


# ---------- the store is read-only even without the guard ----------

@pytest.mark.parametrize("sql", [
    "CREATE TABLE z (a INT)",
    "DELETE FROM _evidence",
    "SELECT * FROM read_csv('/etc/hosts')",
    "SET enable_external_access = true",
    "ATTACH '/tmp/other.duckdb'",
])
def test_store_refuses_writes_files_and_settings_without_the_guard(sql_store, sql):
    with pytest.raises(QueryFailed):
        sql_store.run(sql)


def test_store_stops_a_slow_query(evidence_records):
    s = SqlStore(evidence_records, query_seconds=0.2)
    try:
        with pytest.raises(QueryFailed, match="timeout"):
            s.run("SELECT count(*) FROM range(100000000000)")
    finally:
        s.close()


# ---------- PR #41 review (Lokesh): WITH names resolved by scope ----------

LOKESH_CTE = ("WITH q AS (\n  WITH _evidence AS (SELECT * FROM verified_measures)\n  SELECT * FROM _evidence\n)\n"
              "SELECT * FROM _evidence")


@pytest.mark.parametrize("sql, why", [
    (LOKESH_CTE, "WITH name '_evidence' is not allowed"),                       # the exact review query
    ("WITH q AS (WITH secrets AS (SELECT * FROM verified_measures) SELECT * FROM secrets) SELECT * FROM secrets",
     "'secrets' is not an approved view"),                                      # same shape, legal name
    ("SELECT * FROM (WITH t AS (SELECT value FROM verified_measures) SELECT value FROM t) s, t",
     "'t' is not an approved view"),                                            # WITH part out of scope
    ("WITH a AS (SELECT * FROM (WITH hidden AS (SELECT 1 AS x) SELECT x FROM hidden) z) SELECT * FROM hidden",
     "'hidden' is not an approved view"),                                       # deeper nesting
    ("WITH verified_measures AS (SELECT * FROM measure_status) SELECT * FROM verified_measures",
     "must not start with '_' or reuse an approved view name"),                 # shadows an approved view
    ("WITH measure_status AS (SELECT value FROM verified_measures) SELECT value FROM measure_status",
     "reuse an approved view name"),
    ("WITH _x AS (SELECT value FROM verified_measures) SELECT value FROM _x", "must not start with '_'"),
])
def test_with_names_are_resolved_in_their_own_scope(sql_store, sql, why):
    with pytest.raises(Blocked, match=re.escape(why)):
        check_sql(sql, sql_store.schema)
    assert not run_guarded_sql(sql, sql_store).ok


def test_visible_with_parts_are_still_allowed(sql_store):
    sql = ("WITH a AS (SELECT measure, value FROM verified_measures WHERE cik = '1762278'), "
           "b AS (SELECT measure, value FROM a WHERE measure = 'late_count') SELECT measure, value FROM b")
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and len(out.rows) == 2


def test_unverified_values_cannot_be_reached_through_the_guard(sql_store):
    """Held (3.1000) and not-reconciled ($2,000,000.00) values must never come back."""
    attempts = [LOKESH_CTE.replace("_evidence", "e"), "SELECT * FROM verified_measures",
                "SELECT * FROM measure_status", "SELECT * FROM _evidence",
                "WITH e AS (SELECT * FROM verified_measures) SELECT * FROM e"]
    for sql in attempts:
        out = run_guarded_sql(sql, sql_store)
        values = {v for row in out.rows for v in row}
        assert Decimal("3.1") not in values and Decimal("2000000") not in values, sql


def test_the_internal_table_is_gone_from_the_read_only_database(sql_store):
    """Second layer: even SQL that skipped the guard cannot read _evidence; it no longer exists."""
    with pytest.raises(QueryFailed, match="_evidence"):
        sql_store.run("SELECT * FROM _evidence")
    names = {r[0] for r in sql_store.run("SELECT table_name FROM information_schema.tables").rows}
    assert names == set(VIEWS)


# ---------- PR #41 review (Lokesh): every answer value read from the views ----------

@pytest.mark.parametrize("sql", [
    "SELECT 999999 AS late_count",                                              # the exact review queries
    "SELECT 999999 AS late_count FROM verified_measures",
    "WITH c AS (SELECT 999999 AS x FROM verified_measures) SELECT x FROM c",     # hidden in a WITH part
    "SELECT value FROM verified_measures UNION ALL SELECT 999999",               # one branch made up
    "SELECT '2022-07' AS report_month, value FROM verified_measures",           # a text constant
    "SELECT * FROM (SELECT 999999 AS late_count FROM verified_measures) s",      # in a subquery
])
def test_values_written_into_the_query_are_blocked(sql_store, sql):
    with pytest.raises(Blocked, match="not read from an approved view"):
        check_sql(sql, sql_store.schema)


def test_two_output_columns_with_one_name_are_blocked(sql_store):
    with pytest.raises(Blocked, match="its own name"):
        check_sql("SELECT value, 999 AS value FROM verified_measures", sql_store.schema)


@pytest.mark.parametrize("sql", [
    "SELECT count(*) AS n FROM verified_measures WHERE measure = 'late_count'",   # rows of a view
    "SELECT max(value) - min(value) AS spread FROM verified_measures WHERE measure = 'late_count'",
    "SELECT value * 100 AS v FROM verified_measures",                            # arithmetic on a value
    "SELECT measure, count(*) AS n FROM measure_status GROUP BY measure",
    "SELECT CASE WHEN status = 'reconciled' THEN 'verified' ELSE 'not verified' END AS label FROM measure_status",
])
def test_values_derived_from_the_views_are_allowed(sql_store, sql):
    assert run_guarded_sql(sql, sql_store).ok
