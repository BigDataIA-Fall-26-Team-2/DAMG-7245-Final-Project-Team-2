"""Approved read-only views for Ask the Data (README 5.5 `run_guarded_sql`, 5.6 "Generated SQL").

The views are built from shared evidence records (contracts.evidence.EvidenceRecord) into a DuckDB
file that is then opened read-only, with external file access off and the configuration locked.
Each view is materialized as its own table and the internal `_evidence` table is dropped before the
file is reopened, so held and not-reconciled values are not in the read-only database at all
(PR #41 review). Even a query that got past the SQL guard could not write, read files, change
settings or reach unverified values. Each query runs under a time limit (the local stand-in for
Athena's workgroup scan limit).

Three views, approved by the team on #15:
  verified_measures  reconciled records only; value = the filing's reported value
  measure_status     every record's status and reason, with no values, so a held number cannot be
                     quoted but "why is July missing?" can be answered
  definitions        what each measure means and how it is calculated
"""
import os
import tempfile
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

import duckdb

from contracts import evidence as contract
from contracts.evidence import EvidenceRecord

MAX_ROWS = 100
QUERY_SECONDS = 5.0

# View SQL over the build-time table `_evidence` (one row per EvidenceRecord, contract Parquet
# schema), and a description of every column for the model's prompt.
VIEWS = {
    "verified_measures": {
        "description": "Verified loan-performance numbers: one row per trust, month and measure, "
                       "only where our number matched the servicer report (status reconciled).",
        "sql": "SELECT cik, trust, lender, report_month, measure, unit, reported_value AS value, report_line, "
               "rules_version, cik || ':' || report_month || ':' || measure AS evidence_id "
               "FROM _evidence WHERE status = 'reconciled'",
        "columns": {
            "cik": "SEC CIK of the trust (text); the key for a trust",
            "trust": "trust name, e.g. 'CarMax Auto Owner Trust 2019-1'",
            "lender": "lender name, e.g. 'CarMax'",
            "report_month": "collection month as text 'YYYY-MM'",
            "measure": "'late_count', 'late_balance' or 'late_share'",
            "unit": "'loans' for late_count, 'USD' for late_balance, 'percent' for late_share",
            "value": "the number, an exact decimal, as printed in the servicer report",
            "report_line": "the servicer report line the number was read from",
            "rules_version": "version of the rules that produced the number",
            "evidence_id": "ID of the evidence record behind this number (cik:report_month:measure)",
        },
    },
    "measure_status": {
        "description": "Status of every trust, month and measure, including numbers that are not "
                       "verified. Has no values: use it to explain why a number is missing.",
        "sql": "SELECT cik, trust, report_month, measure, status, reason_code, reason FROM _evidence",
        "columns": {
            "cik": "SEC CIK of the trust (text)",
            "trust": "trust name",
            "report_month": "collection month as text 'YYYY-MM'",
            "measure": "'late_count', 'late_balance' or 'late_share'",
            "status": "'reconciled' (verified), 'not_reconciled', 'no_comparable_evidence', 'held' or 'reported'",
            "reason_code": "short code for the status, e.g. EXACT, VALUE_MISMATCH, DEFINITION_UNRESOLVED",
            "reason": "the reason in words",
        },
    },
    "definitions": {
        "description": "What each measure means and how it is calculated.",
        "sql": "SELECT DISTINCT measure, unit, definition, formula, rules_version FROM _evidence",
        "columns": {
            "measure": "'late_count', 'late_balance' or 'late_share'",
            "unit": "unit of the measure",
            "definition": "the reviewed definition in words",
            "formula": "how the number is calculated from the loan file",
            "rules_version": "version of the rules the definition belongs to",
        },
    },
}


class QueryFailed(Exception):
    """The query could not run (DuckDB error or time limit). `kind` is a short label for logs."""
    def __init__(self, kind: str, detail: str):
        super().__init__(f"{kind}: {detail}")
        self.kind, self.detail = kind, detail


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool                    # more than max_rows rows existed; only max_rows are kept


def _remove(path: str) -> None:
    for p in (path, path + ".wal"):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


class SqlStore:
    def __init__(self, records: list[EvidenceRecord], query_seconds: float = QUERY_SECONDS):
        self.query_seconds = query_seconds
        fd, path = tempfile.mkstemp(suffix=".duckdb", prefix="ask_views_")
        os.close(fd)
        os.remove(path)                                   # DuckDB creates the file itself
        build = duckdb.connect(path)
        try:
            build.register("_arrow", contract.to_table(records))
            build.execute("CREATE TABLE _evidence AS SELECT * FROM _arrow")
            build.unregister("_arrow")
            for name, view in VIEWS.items():
                build.execute(f"CREATE TABLE {name} AS {view['sql']}")
            build.execute("DROP TABLE _evidence")               # only the approved views remain
        finally:
            build.close()
        self._con = duckdb.connect(path, read_only=True,
                                   config={"enable_external_access": False, "lock_configuration": True})
        self._lock = threading.Lock()
        self._finalizer = weakref.finalize(self, lambda c=self._con, p=path: (c.close(), _remove(p)))
        # column -> DuckDB type, per view, for the guard's column check
        self.schema = {name: {col: typ for col, typ, *_ in self._con.execute(f"DESCRIBE {name}").fetchall()}
                       for name in VIEWS}

    @classmethod
    def from_parquet(cls, path: Path | str, **kw) -> "SqlStore":
        return cls(contract.read_parquet(path), **kw)

    def run(self, sql: str, params: list | None = None, max_rows: int = MAX_ROWS) -> QueryResult:
        """Run SQL that already passed the guard (or trusted code's own query) under the time limit."""
        with self._lock:
            timer = threading.Timer(self.query_seconds, self._con.interrupt)
            timer.start()
            try:
                cur = self._con.execute(sql, params or [])
                columns = [d[0] for d in cur.description]
                rows = cur.fetchmany(max_rows + 1)
            except duckdb.InterruptException:
                raise QueryFailed("timeout", f"the query ran longer than {self.query_seconds:g} s") from None
            except duckdb.Error as e:
                raise QueryFailed(type(e).__name__, str(e).splitlines()[0][:300]) from None
            finally:
                timer.cancel()
        return QueryResult(columns, rows[:max_rows], len(rows) > max_rows)

    def trusts(self) -> list[tuple[str, str]]:
        """(cik, trust) pairs with any record, for the prompt."""
        return self.run("SELECT DISTINCT cik, trust FROM measure_status ORDER BY trust", max_rows=1000).rows

    def months(self) -> tuple[str | None, str | None]:
        return self.run("SELECT min(report_month), max(report_month) FROM measure_status").rows[0]

    def close(self) -> None:
        self._finalizer()
