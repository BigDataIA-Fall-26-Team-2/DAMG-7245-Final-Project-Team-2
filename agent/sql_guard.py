"""The SQL guard behind `run_guarded_sql` (README 5.5 tools table, 5.6 "Generated SQL", 5.7 stage 8).

Model-written SQL runs only if sqlglot shows that it is:
  1. one statement, and a query (SELECT, or UNION / INTERSECT / EXCEPT of SELECTs), with no
     SELECT INTO, FETCH, parameters or recursive WITH anywhere inside;
  2. reading only approved views (or WITH parts defined in the same query), by plain name: no
     database prefix, no file paths, no table functions such as read_parquet() or duckdb_tables();
  3. using only columns of those views (checked with sqlglot's qualify against the view schema);
  4. calling only allowlisted functions;
  5. limited to MAX_ROWS rows: LIMIT is added if missing and lowered if larger.
The SQL that runs is the checked tree written back out by sqlglot, not the model's text. The store
is read-only with external access off, so the guard is not the only protection.
"""
import logging
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify

from .sql_store import MAX_ROWS, VIEWS, QueryFailed, SqlStore

DIALECT = "duckdb"          # local runs and tests; Athena (Trino) is a later step
MAX_SQL_CHARS = 4000
APPROVED_VIEWS = frozenset(VIEWS)

QUERY_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (exp.Into, exp.Fetch, exp.Placeholder)
ALLOWED_FUNCTIONS = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Median,
    exp.Round, exp.Abs, exp.Floor, exp.Ceil, exp.Coalesce, exp.Nullif, exp.Greatest, exp.Least,
    exp.Cast, exp.TryCast, exp.Case, exp.If,
    exp.Lower, exp.Upper, exp.Substring, exp.Length, exp.Concat,
    exp.Lag, exp.Lead, exp.RowNumber, exp.Rank, exp.DenseRank, exp.FirstValue, exp.LastValue,
)


class Blocked(Exception):
    """The SQL was not allowed to run. The message says why, in words fit to send back for repair."""


@dataclass
class GuardedSql:
    sql: str                           # what will run
    views: set[str]                    # approved views it reads
    limit_changed: bool                # LIMIT was added or lowered


@dataclass
class SqlOutcome:
    ok: bool
    sql: str | None = None             # the SQL that ran (after the guard)
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    blocked: str | None = None         # why the guard refused it
    error: str | None = None           # why it failed to run (short label: detail)


def check_sql(sql: str, schema: dict[str, dict[str, str]]) -> GuardedSql:
    """Raise Blocked unless `sql` passes every rule; return the SQL to run."""
    if not sql or not sql.strip():
        raise Blocked("the SQL is empty")
    if len(sql) > MAX_SQL_CHARS:
        raise Blocked(f"the SQL is longer than {MAX_SQL_CHARS} characters")
    logging.getLogger("sqlglot").setLevel(logging.ERROR)      # unparsable commands are refused below anyway
    try:
        trees = [t for t in sqlglot.parse(sql, read=DIALECT) if t is not None]
    except SqlglotError:
        raise Blocked("the SQL could not be parsed") from None
    if len(trees) != 1:
        raise Blocked("only one SQL statement is allowed")
    tree = trees[0]
    if not isinstance(tree, QUERY_TYPES):
        raise Blocked(f"only a SELECT query is allowed, not {type(tree).__name__.upper()}")

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise Blocked(f"{type(node).__name__.upper()} is not allowed in a query")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise Blocked("recursive WITH is not allowed")

    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    views = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise Blocked("table functions and file paths are not allowed; read only the approved views")
        if table.args.get("db") or table.args.get("catalog"):
            raise Blocked(f"use the plain view name, not {table.sql(dialect=DIALECT)}")
        if table.name in APPROVED_VIEWS:
            views.add(table.name)
        elif table.name not in cte_names:
            raise Blocked(f"'{table.name}' is not an approved view; use only {', '.join(sorted(APPROVED_VIEWS))}")

    for func in tree.find_all(exp.Func):
        if isinstance(func, (exp.Connector, exp.Binary, exp.Unary)):   # AND, OR, = ... are operators, not calls
            continue
        if not isinstance(func, ALLOWED_FUNCTIONS):
            name = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
            raise Blocked(f"the function {name}() is not allowed")

    try:
        qualify(tree.copy(), schema=schema, dialect=DIALECT, validate_qualify_columns=True)
    except SqlglotError as e:
        raise Blocked(f"unknown or ambiguous column: {str(e).split('. Line')[0]}") from None

    limit = tree.args.get("limit")
    n = limit.expression if limit is not None else None
    changed = not (isinstance(n, exp.Literal) and n.is_int and 0 <= int(n.this) <= MAX_ROWS)
    if changed:
        tree = tree.limit(MAX_ROWS)
    return GuardedSql(sql=tree.sql(dialect=DIALECT), views=views, limit_changed=changed)


def run_guarded_sql(sql: str, store: SqlStore) -> SqlOutcome:
    """The agent's run_guarded_sql tool: guard, then run on the read-only store."""
    try:
        guarded = check_sql(sql, store.schema)
    except Blocked as e:
        return SqlOutcome(ok=False, blocked=str(e))
    try:
        result = store.run(guarded.sql)
    except QueryFailed as e:
        return SqlOutcome(ok=False, sql=guarded.sql, error=str(e))
    return SqlOutcome(ok=True, sql=guarded.sql, columns=result.columns, rows=result.rows,
                      truncated=result.truncated)
