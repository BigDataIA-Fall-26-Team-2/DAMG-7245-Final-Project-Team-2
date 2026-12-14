"""The SQL guard behind `run_guarded_sql` (README 5.5 tools table, 5.6 "Generated SQL", 5.7 stage 8).

Model-written SQL runs only if sqlglot shows that it is:
  1. one statement, and a query (SELECT, or UNION / INTERSECT / EXCEPT of SELECTs), with no
     SELECT INTO, FETCH, parameters or recursive WITH anywhere inside;
  2. reading only approved views, by plain name: no database prefix, no file paths, no table
     functions such as read_parquet() or duckdb_tables(). Every name is resolved in its own SQL
     scope (sqlglot traverse_scope), so a WITH part only counts where it is visible: a nested WITH
     named like an internal table cannot authorize that table (PR #41 review). WITH names may not
     start with "_" or reuse an approved view name;
  3. using only columns of those views (checked with sqlglot's qualify against the view schema);
  4. calling only allowlisted functions;
  5. answering only with values read from the views: every output column must trace back (sqlglot
     lineage) to an approved view column on every path, or be count(*) over an approved view. A
     column the query writes itself, such as SELECT 999999 AS late_count, is blocked (PR #41 review);
  6. limited to MAX_ROWS rows: LIMIT is added if missing and lowered if larger.
The SQL that runs is the checked tree written back out by sqlglot, not the model's text. The store
is read-only with external access off, so the guard is not the only protection.
"""
import logging
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.lineage import lineage
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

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


def _base_views(tree: exp.Expression) -> set[str]:
    """The approved views a query reads, resolving every table name in its own scope. A name counts
    as a WITH part only in a scope where that WITH part is visible; anything else is a base table and
    must be an approved view. A table the scopes do not account for is refused, never assumed safe."""
    try:
        scopes = list(traverse_scope(tree))
    except SqlglotError:
        raise Blocked("the query's table references could not be resolved") from None
    base, cte_refs = {}, set()
    for scope in scopes:
        for table in scope.tables:
            source = scope.sources.get(table.alias_or_name)
            if isinstance(source, Scope):
                cte_refs.add(id(table))
            elif source is table:
                base[id(table)] = table
    views = set()
    for table in tree.find_all(exp.Table):
        if id(table) in cte_refs:
            continue
        if id(table) not in base or table.name not in APPROVED_VIEWS:
            raise Blocked(f"'{table.name}' is not an approved view; use only {', '.join(sorted(APPROVED_VIEWS))}")
        views.add(table.name)
    return views


def _counts_view_rows(leaf) -> bool:
    """count(*) over an approved view: a number of evidence rows, with no column to trace."""
    counts = any(isinstance(c.this, exp.Star) for c in leaf.expression.find_all(exp.Count))
    return counts and any(t.name in APPROVED_VIEWS for t in leaf.source.find_all(exp.Table))


def _check_grounded(qualified: exp.Expression, schema: dict) -> None:
    """Every output column must be read from the approved views on every path of its lineage."""
    names = qualified.named_selects
    if len(set(names)) != len(names):
        raise Blocked("each output column needs its own name")
    for name in names:
        try:
            node = lineage(name, qualified, schema=schema, dialect=DIALECT)
        except Exception:                       # any construct lineage cannot follow is refused
            raise Blocked(f"the column '{name}' could not be traced to the approved views") from None
        for leaf in (n for n in node.walk() if not n.downstream):
            from_view = isinstance(leaf.source, exp.Table) and leaf.source.name in APPROVED_VIEWS
            if not (from_view or _counts_view_rows(leaf)):
                raise Blocked(f"the column '{name}' is not read from an approved view: every value in the "
                              "answer must come from the evidence, not be written into the query")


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

    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise Blocked("table functions and file paths are not allowed; read only the approved views")
        if table.args.get("db") or table.args.get("catalog"):
            raise Blocked(f"use the plain view name, not {table.sql(dialect=DIALECT)}")
    for cte in tree.find_all(exp.CTE):
        name = cte.alias_or_name
        if name.startswith("_") or name in APPROVED_VIEWS:
            raise Blocked(f"the WITH name '{name}' is not allowed: it must not start with '_' "
                          "or reuse an approved view name")
    views = _base_views(tree)

    for func in tree.find_all(exp.Func):
        if isinstance(func, (exp.Connector, exp.Binary, exp.Unary)):   # AND, OR, = ... are operators, not calls
            continue
        if not isinstance(func, ALLOWED_FUNCTIONS):
            name = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
            raise Blocked(f"the function {name}() is not allowed")

    try:
        qualified = qualify(tree.copy(), schema=schema, dialect=DIALECT, validate_qualify_columns=True)
    except SqlglotError as e:
        raise Blocked(f"unknown or ambiguous column: {str(e).split('. Line')[0]}") from None
    _check_grounded(qualified, schema)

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
