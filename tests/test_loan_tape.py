from contextlib import contextmanager
from csv import DictReader
from datetime import datetime, timezone
from io import StringIO
from types import SimpleNamespace

import duckdb
from fastapi.testclient import TestClient

from api import loan_tape, main
from api.auth import require_session
from api.lantern import Snapshot

CIK = "1763799"
MARCH = "000176379919000031"
APRIL = "000176379919000034"


def test_selected_tape_preview_and_csv_use_pinned_accessions(monkeypatch):
    records = {}
    for period, seq, accession in (("2019-03", 2, MARCH), ("2019-04", 3, APRIL)):
        record = SimpleNamespace(cik=CIK, seq=seq, loan_accession=accession, reason_code=None)
        records[f"{CIK}:{period}:late_count"] = record

    app = main.create_app()
    app.state.snapshot = Snapshot("test-snapshot", datetime.now(timezone.utc), records)
    app.state.trusts = {CIK: SimpleNamespace(periods=["2019-03", "2019-04"])}
    monkeypatch.setenv("RTL_ATHENA_DATABASE", "test_database")
    monkeypatch.setenv("RTL_ATHENA_WORKGROUP", "read-only")

    @contextmanager
    def query(sql, database, workgroup):
        assert (database, workgroup) == ("test_database", "read-only")
        with duckdb.connect() as db:
            db.execute("""CREATE TABLE loans (
                cik VARCHAR, seq VARCHAR, loan_accession VARCHAR, assetNumber VARCHAR,
                currentDelinquencyStatus INTEGER, reportingPeriodActualEndBalanceAmount DECIMAL(20,8),
                zeroBalanceCode VARCHAR, totalActualAmountPaid DECIMAL(20,8),
                chargedoffPrincipalAmount DECIMAL(20,8)
            )""")
            db.executemany("INSERT INTO loans VALUES (?, ?, ?, ?, ?, ?, NULL, 5, NULL)", [
                (CIK, "002", MARCH, "A", 20, "100.12000000"),
                (CIK, "003", APRIL, "A", 40, "90.11000000"),
                (CIK, "003", APRIL, "=B", 5, "22.00000000"),
                (CIK, "002", MARCH, "C", 90, "4.50000000"),
                (CIK, "003", MARCH, "WRONG_AMENDMENT", 99, "22.00000000"),
                ("1762278", "003", APRIL, "WRONG_TRUST", 99, "22.00000000"),
            ])
            cur = db.execute(sql.replace('"test_database"."loan_month_v2"', 'loans'))
            columns = [c[0] for c in cur.description]
            yield (dict(zip(columns, (str(v) if v is not None else None for v in row))) for row in cur.fetchall())

    monkeypatch.setattr(loan_tape, "query_rows", query)
    url = f"/dashboard/trusts/{CIK}/loan-tape"
    client = TestClient(app)
    app.dependency_overrides[require_session] = lambda: None
    assert client.get(url, params={"period": "2019-04"}).status_code == 401
    app.dependency_overrides[require_session] = lambda: {"role": "reviewer"}
    response = client.get(url, params={"period": "2019-04"})
    assert response.status_code == 200
    assert response.json()["counts"] == dict(current_rows=2, prior_rows=2, more_days_late=1,
                                              fewer_days_late=0, newly_observed=1, absent=1)
    download = client.get(url + ".csv", params={"period": "2019-04"})
    rows = {row["asset_number"]: row for row in DictReader(StringIO(download.text))}
    assert set(rows) == {"A", "'=B", "C"}
    assert rows["A"]["balance_change"] == "-10.01000000"
    assert rows["C"]["movement"] == "Absent from selected filing"
    assert download.headers["cache-control"] == "private, no-store"
    response = client.get(url, params={"period": "2019-03"})
    assert response.json()["prior_period"] is None
    assert all(row["movement"] == "Baseline unavailable" for row in response.json()["rows"])
    assert client.get(url, params={"period": "2019-06"}).status_code == 404
    monkeypatch.setattr(loan_tape, "EXPORT_LIMIT", 1)
    assert client.get(url + ".csv", params={"period": "2019-04"}).status_code == 413

    monkeypatch.setattr(loan_tape, "EXPORT_LIMIT", 100)

    @contextmanager
    def incomplete(query_text, database, workgroup):
        with query(query_text, database, workgroup) as source:
            yield iter([next(source)])

    monkeypatch.setattr(loan_tape, "query_rows", incomplete)
    assert client.get(url + ".csv", params={"period": "2019-04"}).status_code == 502
