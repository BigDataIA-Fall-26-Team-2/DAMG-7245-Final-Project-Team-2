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
  5. answering only with values read from the views, in a fixed set of output shapes (PR #41
     review). Every selected column, in every SELECT, must be one of:
       - a view column;
       - count(*), or count / sum / avg / min / max of a column;
       - one column minus another;
       - round() of one of these, with 0 to 8 digits.
     Anything else is blocked: numbers or text written into the output, CASE, other arithmetic,
     casts, DISTINCT or FILTER inside an aggregate. Window functions (lag, lead, row_number, ...)
     are blocked everywhere, in outputs, filters and QUALIFY: a window reads other rows, which
     ORDER BY / LIMIT or a filter can drop together with their evidence IDs (PR #41 review), so a
     change between months is a self-join that selects both rows' evidence_id instead. Literals
     stay allowed in WHERE, ON, GROUP BY,
     ORDER BY and LIMIT. As a second layer, every output column must trace back (sqlglot lineage)
     to an approved view column on every path, or be count(*) over an approved view;
  6. carrying its evidence. Rows that show verified values must also show the evidence_id of
     every verified_measures row used (checked by lineage, scope by scope). An aggregate must sit
     in the final SELECT, read the approved views directly and use no HAVING, LIMIT or OFFSET;
     the evidence IDs behind it are found by re-running the query's own FROM and WHERE (code
     built from the checked tree, not model text). More than MAX_EVIDENCE_IDS records, or an
     aggregate with MAX_ROWS groups or more (the row limit may have hidden some), is "too broad"
     rather than a partial or mismatched list;
  7. limited to MAX_ROWS rows: LIMIT is added if missing and lowered if larger.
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
from sqlglot.optimizer.scope import Scope, ScopeType, traverse_scope

from .sql_store import MAX_ROWS, VIEWS, QueryFailed, SqlStore

DIALECT = "duckdb"          # local runs and tests; Athena (Trino) is a later step
MAX_SQL_CHARS = 4000
APPROVED_VIEWS = frozenset(VIEWS)
VERIFIED = "verified_measures"
MAX_EVIDENCE_IDS = 1000
TOO_BROAD = "too_broad"     # SqlOutcome.error label when an answer's evidence cannot be listed in full

QUERY_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (exp.Into, exp.Fetch, exp.Placeholder, exp.Values)
AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)
ROUND_DIGITS = 8
SHAPES = ("a view column; count(*) or count/sum/avg/min/max of a column; one column minus another; "
          "or round() of one of these")
SELF_JOIN = ("window functions such as lag() and lead() are not allowed anywhere in the query. For a "
             "change between months, join verified_measures to itself and select both rows' evidence_id, "
             "e.g. SELECT j.value - i.value AS change, i.evidence_id AS june_id, j.evidence_id AS july_id "
             "FROM verified_measures i JOIN verified_measures j ON i.cik = j.cik AND i.measure = j.measure "
             "WHERE i.report_month = '2022-06' AND j.report_month = '2022-07'")
ALLOWED_FUNCTIONS = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Median,
    exp.Round, exp.Abs, exp.Floor, exp.Ceil, exp.Coalesce, exp.Nullif, exp.Greatest, exp.Least,
    exp.Cast, exp.TryCast, exp.Case, exp.If,
    exp.Lower, exp.Upper, exp.Substring, exp.Length, exp.Concat,
)


class Blocked(Exception):
    """The SQL was not allowed to run. The message says why, in words fit to send back for repair."""


@dataclass
class GuardedSql:
    sql: str                           # what will run
    views: set[str]                    # approved views it reads
    limit_changed: bool                # LIMIT was added or lowered
    id_columns: list[int] = field(default_factory=list)   # output positions that hold evidence IDs
    evidence_sql: str | None = None    # for an aggregate of verified values: the IDs it reads


@dataclass
class SqlOutcome:
    ok: bool
    sql: str | None = None             # the SQL that ran (after the guard)
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    evidence_ids: list[str] = field(default_factory=list)  # every verified record behind the rows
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


def _bare(e: exp.Expression) -> exp.Expression:
    e = e.unalias()
    while isinstance(e, exp.Paren):
        e = e.this
    return e


def _only(node: exp.Expression, *keys: str) -> bool:
    """No argument other than `keys` is set on the node."""
    return all(k in keys for k, v in node.args.items() if v not in (None, False, []))


def _is_column(e: exp.Expression) -> bool:
    return isinstance(e, exp.Column) and isinstance(e.this, exp.Identifier)


def _is_aggregate(e: exp.Expression) -> bool:
    """count(*), or count / sum / avg / min / max of one column, with no DISTINCT or FILTER."""
    if type(e) not in AGGREGATES or not _only(e, "this", "big_int"):
        return False
    return _is_column(e.this) or (isinstance(e, exp.Count) and isinstance(e.this, exp.Star))


def _allowed_output(e: exp.Expression) -> bool:
    e = _bare(e)
    if isinstance(e, exp.Round):
        d = e.args.get("decimals")
        digits_ok = d is None or (isinstance(d, exp.Literal) and d.is_int and 0 <= int(d.this) <= ROUND_DIGITS)
        return _only(e, "this", "decimals") and digits_ok and _allowed_value(_bare(e.this))
    return _allowed_value(e)


def _allowed_value(e: exp.Expression) -> bool:
    if _is_column(e) or _is_aggregate(e):
        return True
    return isinstance(e, exp.Sub) and _is_column(_bare(e.this)) and _is_column(_bare(e.expression))


def _check_output_shapes(qualified: exp.Expression) -> None:
    """Every SELECT list uses only the allowed output shapes; aggregates only in the final SELECT
    (or in a subquery that only filters)."""
    try:
        scopes = list(traverse_scope(qualified))
    except SqlglotError:
        raise Blocked("the query's structure could not be resolved") from None
    for scope in scopes:
        select = scope.expression
        if not isinstance(select, exp.Select):
            continue
        for col in select.expressions:
            if not _allowed_output(col):
                shown = _bare(col).sql(dialect=DIALECT)
                raise Blocked(f"the selected column {shown[:80]} is not allowed: each selected column must be "
                              f"{SHAPES}. Do not put numbers, text or CASE in the selected columns")
            if col.find(*AGGREGATES) and scope.scope_type not in (ScopeType.ROOT, ScopeType.SUBQUERY):
                raise Blocked("put aggregates (count, sum, avg, min, max) in the final SELECT, not in a WITH part, "
                              "a subquery in FROM or a UNION branch")


def _evidence_sql(qualified: exp.Expression) -> str | None:
    """For a final SELECT that aggregates verified values: SQL listing the evidence IDs of every row it
    reads, built from the query's own WITH, FROM, JOIN and WHERE. None when no such aggregate exists."""
    if not isinstance(qualified, exp.Select) or not any(c.find(*AGGREGATES) for c in qualified.expressions):
        return None
    from_ = qualified.args.get("from_") or qualified.args.get("from")      # the key's name differs by sqlglot version
    sources = ([from_.this] if from_ else []) + [j.this for j in qualified.args.get("joins") or []]
    if not all(isinstance(s, exp.Table) and s.name in APPROVED_VIEWS for s in sources):
        raise Blocked("an aggregate must read the approved views directly, not a WITH part or a subquery")
    verified = [s for s in sources if s.name == VERIFIED]
    if not verified:
        return None                                          # counts of statuses or definitions carry no values
    if any(qualified.args.get(k) for k in ("having", "limit", "offset")):
        raise Blocked("an aggregate of verified numbers cannot use HAVING, LIMIT or OFFSET, so that every "
                      "record behind it can be listed")
    ids = qualified.copy()
    for k in ("group", "having", "order", "limit", "offset", "qualify", "windows"):
        ids.set(k, None)
    ids.set("expressions", [exp.column("evidence_id", table=s.alias_or_name, quoted=True) for s in verified])
    ids.set("distinct", exp.Distinct())
    return ids.sql(dialect=DIALECT)


def _paths(node, path=()):
    """Every root-to-leaf path through a lineage tree."""
    path = path + (node,)
    if not node.downstream:
        yield path
    for d in node.downstream:
        yield from _paths(d, path)


def _check_grounded(qualified: exp.Expression, schema: dict, aggregated: bool) -> list[int]:
    """Every output column must be read from the approved views on every path of its lineage. Unless the
    verified values are aggregated (their IDs then come from _evidence_sql), every verified_measures row
    whose value is shown must also have its evidence_id shown, as a plain column along the same path of
    WITH parts and aliases. Returns the output positions that hold evidence IDs."""
    names = qualified.named_selects
    if len(set(names)) != len(names):
        raise Blocked("each output column needs its own name")
    shown, provided, id_columns = set(), set(), []
    for i, name in enumerate(names):
        try:
            node = lineage(name, qualified, schema=schema, dialect=DIALECT)
        except Exception:                       # any construct lineage cannot follow is refused
            raise Blocked(f"the column '{name}' could not be traced to the approved views") from None
        paths = list(_paths(node))
        for path in paths:
            leaf = path[-1]
            from_view = isinstance(leaf.source, exp.Table) and leaf.source.name in APPROVED_VIEWS
            if not (from_view or _counts_view_rows(leaf)):
                raise Blocked(f"the column '{name}' is not read from an approved view: every value in the "
                              "answer must come from the evidence, not be written into the query")
            if not (isinstance(leaf.source, exp.Table) and leaf.source.name == VERIFIED):
                continue
            # which row: the alias at each step, e.g. ("m", "verified_measures") for a WITH part m
            row, column = tuple(n.name.rsplit(".", 1)[0] for n in path[1:]), leaf.name.rsplit(".", 1)[-1].strip('"')
            if column == "value":
                shown.add(row)
            elif (column == "evidence_id" and len(paths) == 1
                  and all(isinstance(_bare(n.expression), exp.Column) for n in path[:-1])):
                provided.add(row)
                id_columns.append(i)
    if not aggregated and not shown <= provided:
        raise Blocked("the answer shows verified values without their evidence: also select the evidence_id "
                      "of every verified_measures row whose value it shows (e.g. i.evidence_id AS june_id, "
                      "j.evidence_id AS july_id)")
    return id_columns


def _branches(query: exp.Expression) -> list[exp.Select]:
    if isinstance(query, exp.SetOperation):
        return _branches(query.this) + _branches(query.expression)
    return [query]


def _check_branches(qualified: exp.Expression, schema: dict, aggregated: bool) -> list[int]:
    """_check_grounded on each UNION / INTERSECT / EXCEPT branch by itself (with the query's WITH parts), so
    one branch's evidence_id cannot stand in for another branch's row. Every branch must hold its
    evidence IDs in the same output positions, since a returned row does not say which branch it came from."""
    if not isinstance(qualified, exp.SetOperation):
        return _check_grounded(qualified, schema, aggregated)
    with_ = qualified.args.get("with_") or qualified.args.get("with")     # the key's name differs by sqlglot version
    positions = set()
    for branch in _branches(qualified):
        alone = branch.copy()
        if with_ is not None:
            alone.set("with_" if "with_" in qualified.args else "with", with_.copy())
        positions.add(tuple(_check_grounded(alone, schema, aggregated)))
    if len(positions) != 1:
        raise Blocked("in a UNION, every branch must select its evidence_id columns in the same positions")
    return list(positions.pop())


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
        if isinstance(node, (exp.Window, exp.Lag, exp.Lead)):      # outputs, filters and QUALIFY alike
            raise Blocked(SELF_JOIN)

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
    _check_output_shapes(qualified)
    evidence_sql = _evidence_sql(qualified)
    id_columns = _check_branches(qualified, schema, aggregated=evidence_sql is not None)

    limit = tree.args.get("limit")
    n = limit.expression if limit is not None else None
    changed = not (isinstance(n, exp.Literal) and n.is_int and 0 <= int(n.this) <= MAX_ROWS)
    if changed:
        tree = tree.limit(MAX_ROWS)
    return GuardedSql(sql=tree.sql(dialect=DIALECT), views=views, limit_changed=changed,
                      id_columns=id_columns, evidence_sql=evidence_sql)


def run_guarded_sql(sql: str, store: SqlStore) -> SqlOutcome:
    """The agent's run_guarded_sql tool: guard, run on the read-only store, then collect the evidence IDs
    behind the rows (from their evidence_id columns, or for an aggregate from its own FROM and WHERE)."""
    try:
        guarded = check_sql(sql, store.schema)
    except Blocked as e:
        return SqlOutcome(ok=False, blocked=str(e))
    too_broad = SqlOutcome(ok=False, sql=guarded.sql, error=f"{TOO_BROAD}: more than {MAX_EVIDENCE_IDS} records "
                                                            f"or {MAX_ROWS} groups behind the answer")
    try:
        result = store.run(guarded.sql)
        ids = [row[i] for row in result.rows for i in guarded.id_columns]
        if guarded.evidence_sql:
            if len(result.rows) >= MAX_ROWS:       # LIMIT may have cut groups whose records would still be listed
                return too_broad
            found = store.run(guarded.evidence_sql, max_rows=MAX_EVIDENCE_IDS)
            if found.truncated:
                return too_broad
            ids += sorted({v for row in found.rows for v in row if v is not None})
    except QueryFailed as e:
        return SqlOutcome(ok=False, sql=guarded.sql, error=str(e))
    ids = list(dict.fromkeys(i for i in ids if i is not None))
    if len(ids) > MAX_EVIDENCE_IDS:
        return too_broad
    return SqlOutcome(ok=True, sql=guarded.sql, columns=result.columns, rows=result.rows,
                      truncated=result.truncated, evidence_ids=ids)
