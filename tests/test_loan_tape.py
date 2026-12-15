from contextlib import contextmanager
from csv import DictReader
from datetime import datetime, timezone
from io import StringIO
from types import SimpleNamespace

import pytest
import duckdb
from fastapi import HTTPException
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
                (CIK, "003", APRIL, "++16UF9pOR4es+RHMz8OKA==", 5, "22.00000000"),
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
                                              fewer_days_late=0, newly_observed=1, absent=1,
                                              became_late=1, caught_up=0, left_pool=1, stopped_being_late=1)
    download = client.get(url + ".csv", params={"period": "2019-04"})
    rows = {row["asset_number"]: row for row in DictReader(StringIO(download.text))}
    assert set(rows) == {"A", "++16UF9pOR4es+RHMz8OKA==", "C"}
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


def test_transition_rule_and_closed_rows_sort_behind_changes():
    prior = SimpleNamespace(cik=CIK, seq=2, loan_accession=MARCH)
    current = SimpleNamespace(cik=CIK, seq=3, loan_accession=APRIL)
    cases = [
        ('ordinary', 7, 8, None, None, 20),
        ('zero', 30, 31, None, None, 0),
        ('negative', 30, 31, None, None, -2),
        ('caught', 31, 30, None, None, 20),
        ('coded', 31, None, None, '1', 0),
        ('unknown', 31, None, None, None, 20),
    ]
    with duckdb.connect() as db:
        db.execute('''CREATE TABLE loans(cik VARCHAR, seq INTEGER, loan_accession VARCHAR, assetNumber VARCHAR,
            currentDelinquencyStatus INTEGER, zeroBalanceCode VARCHAR,
            reportingPeriodActualEndBalanceAmount DECIMAL(20,8), totalActualAmountPaid INTEGER,
            chargedoffPrincipalAmount INTEGER)''')
        rows = []
        for asset, before, after, old_code, code, balance in cases:
            rows += [(CIK, 2, MARCH, asset, before, old_code, balance, 0, 0),
                     (CIK, 3, APRIL, asset, after, code, balance, 0, 0)]
        rows += [(CIK, 2, MARCH, 'absent', 60, None, 5, 0, 0),
                 (CIK, 3, APRIL, 'new', 60, None, 5, 0, 0)]
        for i in range(65):
            rows += [(CIK, seq, acc, f'000-closed-{i}', None, '1', 0, 0, 0)
                     for seq, acc in [(2, MARCH), (3, APRIL)]]
        db.executemany('INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?)', rows)
        result = db.execute(loan_tape.tape_sql('loans', current, prior, 150))
        names = [c[0] for c in result.description]
        result = [dict(zip(names, row)) for row in result.fetchall()]
    first = result[0]
    assert (first['became_late'], first['caught_up'], first['left_pool'], first['stopped_being_late']) == (3, 1, 2, 3)
    by_id = {r['asset_number']: r for r in result}
    assert by_id['ordinary']['late_transition'] == 'No late-status change'
    assert by_id['unknown']['late_transition'] == 'Late status unavailable'
    assert all(r['movement'] == 'Closed in both months' for r in result[-65:])
    assert all(r['late_transition'] in {'Became late', 'Caught up', 'Left pool'} for r in result[:6])
    assert loan_tape.export_cell('=unsafe') == "'=unsafe"  # other text still uses formula escaping


def test_result_pagination_deadline_returns_no_partial_export_and_releases_slot(monkeypatch):
    now = [0]
    monkeypatch.setattr(loan_tape, 'monotonic', lambda: now[0])
    columns = [*loan_tape.FIELDS, 'current_rows', 'prior_rows', 'invalid_ids', 'total_rows']
    values = {**dict.fromkeys(loan_tape.FIELDS, ''), 'asset_number': 'A', 'current_rows': '2',
              'prior_rows': '0', 'invalid_ids': '0', 'total_rows': '2'}
    def page(header=False):
        rows = [{'Data': [{'VarCharValue': name} for name in columns]}] if header else []
        rows.append({'Data': [{'VarCharValue': values[name]} for name in columns]})
        return {'ResultSet': {'ResultSetMetadata': {'ColumnInfo': [{'Name': n} for n in columns]}, 'Rows': rows}}
    def pages(**kwargs):
        yield page(True)
        now[0] = 31  # Athena succeeded promptly; downloading the next result page was slow.
        yield page()
    fake = SimpleNamespace(
        start_query_execution=lambda **kw: {'QueryExecutionId': 'id'},
        get_query_execution=lambda **kw: {'QueryExecution': {'Status': {'State': 'SUCCEEDED'}}},
        get_paginator=lambda name: SimpleNamespace(paginate=pages))
    monkeypatch.setattr(loan_tape.boto3, 'client', lambda *a, **kw: fake)
    monkeypatch.setenv('RTL_ATHENA_DATABASE', 'test_database')
    monkeypatch.setenv('RTL_ATHENA_WORKGROUP', 'read-only')
    record = SimpleNamespace(cik=CIK, seq=3, loan_accession=APRIL, reason_code=None)
    state = SimpleNamespace(trusts={CIK: SimpleNamespace(periods=['2019-04'])},
                            snapshot=SimpleNamespace(snapshot_id='test', records={f'{CIK}:2019-04:late_count': record}))
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    with pytest.raises(HTTPException) as error:
        loan_tape.load_tape(request, CIK, '2019-04', csv_export=True)
    assert error.value.status_code == 504
    assert loan_tape.slots.acquire(blocking=False)
    loan_tape.slots.release()


def test_new_trust_and_missing_baseline_keep_injected_partition_filters():
    current = SimpleNamespace(cik='2117307', seq=1, loan_accession=APRIL)
    sql = loan_tape.tape_sql('loans', current, None, 60)
    assert sql.count("cik = '2117307'") == 2
    assert "cik = '2117307' AND 1 = 0" in sql
