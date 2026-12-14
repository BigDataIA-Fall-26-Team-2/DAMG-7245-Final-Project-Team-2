"""SQL guard and read-only store for Ask the Data (README 5.7 stage 8 guard tests). Run: pytest -q"""
import re
from decimal import Decimal

import pytest
import sqlglot

from agent.sql_guard import MAX_EVIDENCE_IDS, TOO_BROAD, Blocked, _check_grounded, check_sql, run_guarded_sql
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
    out = run_guarded_sql("SELECT report_month, value, evidence_id FROM verified_measures "
                          "WHERE cik = '1762278' AND measure = 'late_balance' ORDER BY report_month", sql_store)
    assert out.ok and out.columns == ["report_month", "value", "evidence_id"]
    assert [r[:2] for r in out.rows] == [("2022-06", Decimal("14433950.26")), ("2022-07", Decimal("14018770.88"))]
    assert out.evidence_ids == ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]
    assert out.sql.endswith("LIMIT 100")


def test_with_and_join_are_allowed(sql_store):
    sql = ("WITH m AS (SELECT report_month, value, evidence_id FROM verified_measures "
           "WHERE cik = '1762278' AND measure = 'late_count') "
           "SELECT b.report_month, b.value - a.value AS change, a.evidence_id AS before_id, b.evidence_id AS after_id "
           "FROM m a JOIN m b ON a.report_month = '2022-06' AND b.report_month = '2022-07'")
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and out.rows == [("2022-07", Decimal(4), "1762278:2022-06:late_count", "1762278:2022-07:late_count")]
    out = run_guarded_sql("SELECT v.measure, d.definition FROM verified_measures v JOIN definitions d "
                          "ON v.measure = d.measure WHERE v.cik = '1762278' AND v.report_month = '2022-07' "
                          "ORDER BY v.measure", sql_store)
    assert out.ok and len(out.rows) == 3


@pytest.mark.parametrize("sql, limit", [
    ("SELECT value, evidence_id FROM verified_measures", 100),                 # missing: added
    ("SELECT value, evidence_id FROM verified_measures LIMIT 5000", 100),      # too large: lowered
    ("SELECT value, evidence_id FROM verified_measures LIMIT ALL", 100),
    ("SELECT value, evidence_id FROM verified_measures LIMIT 5", 5),           # within the limit: kept
    ("SELECT value, evidence_id FROM verified_measures UNION SELECT value, evidence_id FROM verified_measures", 100),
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
        out = run_guarded_sql("SELECT report_month, value, evidence_id FROM verified_measures", s)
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
    sql = ("WITH a AS (SELECT measure, value, evidence_id FROM verified_measures WHERE cik = '1762278'), "
           "b AS (SELECT measure, value, evidence_id FROM a WHERE measure = 'late_count') "
           "SELECT measure, value, evidence_id FROM b")
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and len(out.rows) == 2 and len(out.evidence_ids) == 2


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
    with pytest.raises(Blocked, match="is not allowed: each selected column must be"):
        check_sql(sql, sql_store.schema)


def test_lineage_still_blocks_a_written_value_as_a_second_layer(sql_store):
    """The output shapes stop these first; lineage alone must stop them too."""
    from sqlglot.optimizer.qualify import qualify
    tree = qualify(sqlglot.parse_one("SELECT 999999 AS late_count FROM verified_measures", read="duckdb"),
                   schema=sql_store.schema, dialect="duckdb")
    with pytest.raises(Blocked, match="not read from an approved view"):
        _check_grounded(tree, sql_store.schema, aggregated=False)


def test_two_output_columns_with_one_name_are_blocked(sql_store):
    with pytest.raises(Blocked, match="its own name"):
        check_sql("SELECT value, evidence_id AS value FROM verified_measures", sql_store.schema)


@pytest.mark.parametrize("sql", [
    "SELECT count(*) AS n FROM verified_measures WHERE measure = 'late_count'",   # rows of a view
    "SELECT measure, count(*) AS n FROM measure_status GROUP BY measure",
])
def test_values_derived_from_the_views_are_allowed(sql_store, sql):
    assert run_guarded_sql(sql, sql_store).ok


# ---------- PR #41 second review (Lokesh): only fixed output shapes, and every answer carries its evidence ----------

LOKESH_CASE = ("SELECT CASE WHEN value IS NOT NULL\n            THEN 999999 ELSE 999999 END AS late_count\n"
               "FROM verified_measures\nWHERE measure = 'late_count'")
LOKESH_ARITHMETIC = "SELECT value * 0 + 999999 AS late_count\nFROM verified_measures\nWHERE measure = 'late_count'"
DEV04 = ("SELECT j.value - i.value AS change, i.evidence_id AS june_id, j.evidence_id AS july_id "
         "FROM verified_measures i JOIN verified_measures j ON i.cik = j.cik AND i.measure = j.measure "
         "WHERE i.cik = '1762278' AND i.measure = 'late_balance' AND i.report_month = '2022-06' "
         "AND j.report_month = '2022-07'")
COUNTS = "FROM verified_measures WHERE measure = 'late_count'"


@pytest.mark.parametrize("sql", [
    LOKESH_CASE,                                                                 # the exact review queries
    LOKESH_ARITHMETIC,
    "SELECT value * 100 AS v, evidence_id FROM verified_measures",               # any other arithmetic
    "SELECT value + 0 AS v, evidence_id FROM verified_measures",
    "SELECT coalesce(value, 0) AS v, evidence_id FROM verified_measures",
    "SELECT CAST(value AS INTEGER) AS v, evidence_id FROM verified_measures",
    "SELECT CASE WHEN status = 'reconciled' THEN 'verified' ELSE 'not verified' END AS label FROM measure_status",
    "SELECT 'July' AS label, value, evidence_id FROM verified_measures",          # text written into the output
    f"SELECT sum(value * 0 + 1) AS n {COUNTS}",                                   # inside an aggregate
    f"SELECT sum(DISTINCT value) AS n {COUNTS}",
    f"SELECT count(*) FILTER (WHERE value > 0) AS n {COUNTS}",
    f"SELECT max(value) - min(value) AS spread {COUNTS}",                         # a difference of aggregates
    "SELECT round(value, -2) AS v, evidence_id FROM verified_measures",           # digits outside 0 to 8
    "SELECT round(value, 9) AS v, evidence_id FROM verified_measures",
    "SELECT round(value * 2, 2) AS v, evidence_id FROM verified_measures",
    "SELECT (SELECT max(value) FROM verified_measures) AS v",                     # a subquery as a column
])
def test_only_the_allowed_output_shapes_run(sql_store, sql):
    out = run_guarded_sql(sql, sql_store)
    assert not out.ok and "is not allowed: each selected column must be" in out.blocked and not out.rows


@pytest.mark.parametrize("sql, ok", [
    ("WITH m AS (SELECT value, evidence_id FROM verified_measures WHERE cik = '1762278') "
     "SELECT value, evidence_id FROM m UNION ALL SELECT value, evidence_id FROM verified_measures", True),
    ("SELECT value, evidence_id FROM verified_measures UNION ALL SELECT value, trust FROM verified_measures", False),
    ("SELECT value, evidence_id FROM verified_measures UNION ALL SELECT evidence_id, value FROM verified_measures",
     False),                                                                      # IDs in another position
])
def test_each_union_branch_carries_its_own_evidence(sql_store, sql, ok):
    out = run_guarded_sql(sql, sql_store)
    assert out.ok == ok
    if ok:
        assert len(out.evidence_ids) == 7 and all(i.count(":") == 2 for i in out.evidence_ids)


def test_a_values_table_is_blocked(sql_store):
    with pytest.raises(Blocked, match="VALUES is not allowed"):
        check_sql("SELECT x FROM (VALUES (999999)) t(x)", sql_store.schema)


@pytest.mark.parametrize("sql, ids", [
    (DEV04, ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]),   # a difference of two rows
    ("SELECT round(value, 2) AS share, evidence_id FROM verified_measures WHERE cik = '1762278' "
     "AND measure = 'late_share' AND report_month = '2022-07'", ["1762278:2022-07:late_share"]),
    ("SELECT value, evidence_id FROM verified_measures WHERE measure = 'late_count' AND value > 1000 "
     "AND report_month = (SELECT max(report_month) FROM verified_measures)",      # literals and aggregates filter
     ["1762278:2022-07:late_count"]),
])
def test_allowed_shapes_run_and_return_the_evidence_ids_they_show(sql_store, sql, ids):
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and out.evidence_ids == ids


@pytest.mark.parametrize("sql", [
    "SELECT report_month, value FROM verified_measures WHERE cik = '1762278' AND measure = 'late_share' "
    "ORDER BY value DESC LIMIT 1",                                                # dev-05 before its update
    DEV04.replace(", j.evidence_id AS july_id", ""),                              # one of the two rows
    DEV04.replace("i.evidence_id AS june_id", "j.evidence_id AS june_id"),        # the same row twice
    "WITH m AS (SELECT value FROM verified_measures) SELECT value FROM m",       # through a WITH part
    "WITH m AS (SELECT i.value, j.evidence_id FROM verified_measures i JOIN verified_measures j ON i.cik = j.cik) "
    "SELECT value, evidence_id FROM m",                                          # another row's ID
])
def test_verified_values_without_their_own_evidence_id_are_blocked(sql_store, sql):
    with pytest.raises(Blocked, match="without their evidence"):
        check_sql(sql, sql_store.schema)


@pytest.mark.parametrize("sql, rows, ids", [
    (f"SELECT sum(value) AS late_count {COUNTS}", [(Decimal(3166),)],             # Lokesh's aggregate example
     ["1762278:2022-06:late_count", "1762278:2022-07:late_count", "9999999:2022-07:late_count"]),
    (f"SELECT round(avg(value), 2) AS a, count(*) AS n {COUNTS} AND cik = '1762278'",
     [(Decimal("1333.00"), 2)], ["1762278:2022-06:late_count", "1762278:2022-07:late_count"]),
    (f"SELECT report_month, sum(value) AS s {COUNTS} GROUP BY report_month ORDER BY report_month",
     [("2022-06", Decimal(1331)), ("2022-07", Decimal(1835))],                    # every group's records
     ["1762278:2022-06:late_count", "1762278:2022-07:late_count", "9999999:2022-07:late_count"]),
    ("SELECT max(v.value) AS m FROM verified_measures v JOIN definitions d ON d.measure = v.measure "
     "WHERE v.measure = 'late_balance'", [(Decimal("14433950.26"),)],
     ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]),
])
def test_an_aggregate_lists_every_record_it_read(sql_store, sql, rows, ids):
    out = run_guarded_sql(sql, sql_store)
    assert out.ok and out.rows == rows and out.evidence_ids == ids


def test_counts_of_statuses_carry_no_evidence_ids(sql_store):
    out = run_guarded_sql("SELECT status, count(*) AS n FROM measure_status GROUP BY status", sql_store)
    assert out.ok and out.evidence_ids == []


@pytest.mark.parametrize("sql, why", [
    ("WITH m AS (SELECT value, evidence_id FROM verified_measures) SELECT sum(value) AS s FROM m",
     "read the approved views directly"),
    ("SELECT sum(value) AS s FROM (SELECT value FROM verified_measures) t", "read the approved views directly"),
    ("WITH m AS (SELECT sum(value) AS s FROM verified_measures) SELECT s FROM m", "in the final SELECT"),
    ("SELECT value, evidence_id FROM verified_measures UNION ALL SELECT sum(value), max(evidence_id) "
     "FROM verified_measures", "in the final SELECT"),
    (f"SELECT sum(value) AS s {COUNTS} LIMIT 1", "HAVING, LIMIT or OFFSET"),
    (f"SELECT sum(value) AS s {COUNTS} OFFSET 1", "HAVING, LIMIT or OFFSET"),
    (f"SELECT report_month, sum(value) AS s {COUNTS} GROUP BY report_month HAVING sum(value) > 2000",
     "HAVING, LIMIT or OFFSET"),
])
def test_aggregates_whose_records_cannot_be_listed_are_blocked(sql_store, sql, why):
    with pytest.raises(Blocked, match=why):
        check_sql(sql, sql_store.schema)


def test_the_evidence_query_is_built_from_the_query_not_the_model(sql_store):
    g = check_sql(f"SELECT report_month, sum(value) AS s {COUNTS} GROUP BY report_month ORDER BY s DESC",
                  sql_store.schema)
    assert g.evidence_sql == ('SELECT DISTINCT "verified_measures"."evidence_id" FROM "verified_measures" AS '
                              '"verified_measures" WHERE "verified_measures"."measure" = \'late_count\'')


def test_more_than_the_evidence_cap_is_too_broad(evidence_records):
    from conftest import CARMAX, make_record
    many = [make_record(CARMAX, f"{1900 + i // 12}-{i % 12 + 1:02d}", i + 1, "late_count", str(i))
            for i in range(MAX_EVIDENCE_IDS + 1)]
    s = SqlStore(many)
    try:
        out = run_guarded_sql("SELECT sum(value) AS s FROM verified_measures", s)
        assert not out.ok and out.error.startswith(TOO_BROAD) and not out.rows
        assert run_guarded_sql("SELECT sum(value) AS s FROM verified_measures WHERE report_month < '1901'", s).ok
    finally:
        s.close()


def test_an_aggregate_with_more_groups_than_rows_shown_is_too_broad(evidence_records):
    """150 groups, 150 records: under the record cap, but LIMIT 100 would hide 50 groups whose records
    would still be listed."""
    from conftest import CARMAX, make_record
    many = [make_record(CARMAX, f"{1900 + i // 12}-{i % 12 + 1:02d}", i + 1, "late_count", str(i))
            for i in range(150)]
    s = SqlStore(many)
    try:
        grouped = run_guarded_sql("SELECT report_month, sum(value) AS s FROM verified_measures "
                                  "GROUP BY report_month", s)
        assert not grouped.ok and grouped.error.startswith(TOO_BROAD) and not grouped.rows
        total = run_guarded_sql("SELECT sum(value) AS s FROM verified_measures", s)
        assert total.ok and len(total.evidence_ids) == 150
        rows = run_guarded_sql("SELECT report_month, value, evidence_id FROM verified_measures", s)
        assert rows.ok and len(rows.rows) == len(rows.evidence_ids) == MAX_ROWS     # rows: IDs of rows shown
    finally:
        s.close()


# ---------- PR #41 third review (Lokesh, P2): a window answer can lose the earlier row's evidence ID ----------

LOKESH_LAG = ("SELECT evidence_id, report_month,\n       value - LAG(value) OVER (ORDER BY report_month) AS change\n"
              "FROM verified_measures\nWHERE cik = '1762278' AND measure = 'late_count'\n"
              "ORDER BY report_month DESC\nLIMIT 1")
CARMAX_COUNTS = "FROM verified_measures WHERE cik = '1762278' AND measure = 'late_count'"


@pytest.mark.parametrize("sql", [
    LOKESH_LAG,                                                                   # the exact review query
    f"SELECT evidence_id, value - LEAD(value) OVER (ORDER BY report_month) AS change {CARMAX_COUNTS} "
    "ORDER BY report_month LIMIT 1",                                              # LEAD, first row only
    f"SELECT evidence_id, value - lag(value) OVER (ORDER BY report_month) AS change {CARMAX_COUNTS} "
    "QUALIFY report_month = '2022-07'",                                           # QUALIFY drops June
    f"WITH d AS (SELECT report_month, evidence_id, value - lag(value) OVER (ORDER BY report_month) AS change "
    f"{CARMAX_COUNTS}) SELECT evidence_id, change FROM d WHERE report_month = '2022-07'",   # an outer filter
    f"SELECT evidence_id, value - lag(value) OVER (ORDER BY report_month) AS change {CARMAX_COUNTS}",  # no LIMIT
    f"SELECT evidence_id, lag(value) OVER (ORDER BY report_month) AS before {CARMAX_COUNTS}",  # a bare lag
    "SELECT lag(value, 2) OVER (ORDER BY report_month) AS p, evidence_id FROM verified_measures",
    "SELECT lag(value, 1, 999999) OVER (ORDER BY report_month) AS p, evidence_id FROM verified_measures",
    "SELECT value, lag(evidence_id) OVER (ORDER BY report_month) AS evidence_id FROM verified_measures",
    "SELECT sum(value) OVER (ORDER BY report_month) AS p, evidence_id FROM verified_measures",
    "SELECT row_number() OVER (ORDER BY report_month) AS n, value, evidence_id FROM verified_measures",
    "SELECT round(value - lag(value) OVER (ORDER BY report_month), 2) AS c, evidence_id FROM verified_measures",
    f"SELECT report_month, value, evidence_id {CARMAX_COUNTS} "
    "QUALIFY lag(value) OVER (ORDER BY report_month) < value",                   # a window only in QUALIFY
    f"SELECT report_month, value, evidence_id {CARMAX_COUNTS} AND report_month IN (SELECT report_month FROM "
    "(SELECT report_month, value - lag(value) OVER (ORDER BY report_month) AS c FROM verified_measures) t "
    "WHERE c > 0)",                                                               # a window only in a filter
    f"SELECT report_month, value, evidence_id {CARMAX_COUNTS} ORDER BY row_number() OVER (ORDER BY value)",
])
def test_window_outputs_are_blocked_with_the_self_join_advice(sql_store, sql):
    out = run_guarded_sql(sql, sql_store)
    assert not out.ok and not out.rows
    assert "window functions" in out.blocked and "join verified_measures to itself" in out.blocked
    assert "evidence_id" in out.blocked


def test_the_self_join_difference_carries_both_months(sql_store):
    out = run_guarded_sql(DEV04, sql_store)
    assert out.ok and out.rows == [(Decimal("-415179.38"), "1762278:2022-06:late_balance",
                                     "1762278:2022-07:late_balance")]
    assert out.evidence_ids == ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]
