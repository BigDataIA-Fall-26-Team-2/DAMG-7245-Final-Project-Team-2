"""Exercise the real contract/Parquet/API boundary and stub S3 without network or credentials."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json

import boto3
from botocore.response import StreamingBody
from botocore.stub import Stubber
from fastapi.testclient import TestClient
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from api.dashboard import project
from api.lantern import evidence_id, read_s3_snapshot, read_snapshot
from api.main import create_app, freshness
from contracts.evidence import EvidenceRecord, Inputs, Loans, to_table


@pytest.fixture
def publication(tmp_path, evidence_records, monkeypatch):
    monkeypatch.setenv("RTL_AUTH_MODE", "local")
    monkeypatch.delenv("CLERK_ISSUER", raising=False)
    monkeypatch.delenv("CLERK_AUTHORIZED_PARTIES", raising=False)
    monkeypatch.delenv("RTL_LANTERN_SNAPSHOT_S3", raising=False)
    monkeypatch.setenv("RTL_LANTERN_SNAPSHOT_DIR", str(tmp_path))
    records = [r.model_copy(update={
        "run_id": "test-run", "checked_at": "2026-12-14T00:00:00+00:00",
        "report_url": "https://www.sec.gov/fixture-report.htm" if r.report_url else None,
        "loan_url": "https://www.sec.gov/fixture-loans.xml" if r.loan_url else None,
    }) for r in evidence_records]
    # A report-only demo number must never be promoted by the adapter.
    records[0] = EvidenceRecord(**{**records[0].model_dump(), "status": "reported", "reason_code": "REPORTED_ONLY",
                                  "computed_value": None, "difference": None, "reason": "Report only, not verified"})
    # Preserve the diagnostic pool hold independently of the rate's reconciliation.
    records[5] = EvidenceRecord(**{**records[5].model_dump(), "pool_check": "held",
                                  "denominator_amount": Decimal("234449903.54"),
                                  "denominator_basis": "end of period", "report_share_basis": "end of period",
                                  "denominator_source": "servicer report line 5",
                                  "loan_file_pool_balance": Decimal("234466608.75"),
                                  "pool_difference": Decimal("16705.21")})
    records[6] = EvidenceRecord(**{**records[6].model_dump(), "status": "no_comparable_evidence",
                                  "reason_code": "NOT_COMPARABLE", "difference": None})
    months = [dict(cik=cik, seq=seq, report_month=month, run_id="test-run")
              for cik, seq, month in sorted({(r.cik, r.seq, r.report_month) for r in records})]
    pq.write_table(to_table(records), tmp_path / "evidence.parquet")
    pq.write_table(pa.Table.from_pylist(months), tmp_path / "evidence_months.parquet")
    return tmp_path, records, months


def test_all_shared_fields_roundtrip_through_both_routes(publication):
    _, records, _ = publication
    with TestClient(create_app()) as client:
        assert len(client.get('/trusts').json()) == 2
        for record in records:
            rows = client.get(f'/trusts/{record.cik}/measures', params={'period': record.report_month}).json()['measures']
            row = next(r for r in rows if r['measure'] == record.measure)
            detail = client.get(f'/evidence/{row["evidence_id"]}').json()
            assert row == detail
            assert row['evidence_id'] == evidence_id(record)
            assert row['data_origin'] == 'lantern_parquet'
            assert row['is_verified'] == record.is_verified
            for key, value in record.model_dump(mode='json').items():
                # Parquet preserves decimal value exactly, but normalizes to 8 places.
                if isinstance(getattr(record, key), Decimal):
                    assert Decimal(row[key]) == Decimal(value)
                else:
                    assert row[key] == value
        assert {r['status'] for r in client.get('/trusts/9999999/measures').json()['measures']} == {
            'no_comparable_evidence', 'not_reconciled', 'held'}
        assert client.get('/evidence/1762278:2022-06:late_count').json()['is_verified'] is False
        assert client.get('/evidence/old-fixture:1762278:2022-07:late_share_pct').status_code == 404


@pytest.mark.parametrize('path,status', [('/trusts/unknown/measures', 404),
    ('/trusts/1762278/measures?period=2022-08', 404), ('/trusts/1762278/measures?period=2022-13', 422),
    ('/trusts/1762278/measures?period=July', 422), ('/evidence/unknown', 404)])
def test_unknown_and_invalid_filters(publication, path, status):
    with TestClient(create_app()) as client:
        assert client.get(path).status_code == status


def test_openapi_and_freshness(publication):
    snapshot = read_snapshot(publication[0])
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert freshness(snapshot, '2022-07', now).status == 'fresh'
    assert freshness(snapshot, '2022-07', now + timedelta(seconds=1)).status == 'stale'
    with TestClient(create_app()) as client:
        assert client.get('/docs').status_code == 200
        props = client.get('/openapi.json').json()['components']['schemas']['Evidence']['properties']
        assert {'cik', 'computed_value', 'rules_version', 'schema_version', 'pool_check', 'is_verified'} <= props.keys()
        health = client.get('/health').json()
        assert health['snapshot_id'] == 'lantern-test-run'
        assert health['freshness']['checked_at'] == '2026-12-14T00:00:00Z'
        assert health['freshness']['sec_confirmed_at'] is None


def test_clean_edgar_check_keeps_unchanged_evidence_fresh(publication, tmp_path, monkeypatch):
    snapshot = read_snapshot(publication[0])
    watch = tmp_path / 'watch'
    watch.mkdir()
    monkeypatch.setenv('RTL_EDGAR_WATCH_DIR', str(watch))
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    assert (now - snapshot.checked_at) == timedelta(hours=72)
    recent = now - timedelta(minutes=15)

    def confirm(value):
        (watch / 'watch.json').write_text(json.dumps({'confirmed_at': value.isoformat()}))

    confirm(recent)
    # Without the enabled marker the watcher is off and only the pipeline's check counts.
    assert freshness(snapshot, '2022-07', now).status == 'stale'
    (watch / 'enabled').touch()
    result = freshness(snapshot, '2022-07', now)
    assert result.status == 'fresh'
    assert result.checked_at == snapshot.checked_at
    assert result.sec_confirmed_at == recent
    assert freshness(snapshot, '2022-07', now + timedelta(days=1)).status == 'stale'
    # A confirmation later than the clock is not a check and is not shown.
    confirm(datetime(2027, 1, 17, tzinfo=timezone.utc))
    for when, status in [(now, 'stale'), (snapshot.checked_at + timedelta(hours=1), 'fresh')]:
        result = freshness(snapshot, '2022-07', when)
        assert result.status == status and result.sec_confirmed_at is None
    confirm(recent)
    # A new publication is waiting for the API restart, so the loaded snapshot is not the confirmed one.
    (watch / 'reload-api').touch()
    result = freshness(snapshot, '2022-07', now)
    assert result.status == 'stale' and result.sec_confirmed_at is None
    (watch / 'reload-api').unlink()
    for damaged in ['{"confirmed_at": "2026-12-19T12:00:00"}', '{"confirmed_at": null}', '{}', '[]', 'not json']:
        (watch / 'watch.json').write_text(damaged)
        result = freshness(snapshot, '2022-07', now)
        assert result.status == 'stale' and result.sec_confirmed_at is None
    (watch / 'watch.json').unlink()
    assert freshness(snapshot, '2022-07', now).status == 'stale'


@pytest.mark.parametrize('damage', ['run', 'coverage', 'duplicate_month', 'duplicate_record', 'missing_measure',
                                     'timezone', 'empty', 'invalid_contract', 'corrupt', 'missing'])
def test_bad_publication_fails_startup(publication, damage):
    path, records, months = publication
    if damage == 'run': months[0]['run_id'] = 'other-run'
    if damage == 'coverage': months.pop()
    if damage == 'duplicate_month': months.append(months[0])
    if damage == 'duplicate_record': records.append(records[0])
    if damage == 'missing_measure': records.pop()
    if damage == 'timezone': records = [r.model_copy(update={'checked_at': '2026-12-14T00:00:00'}) for r in records]
    if damage == 'empty': records = []
    if damage == 'invalid_contract': records[0] = records[0].model_copy(update={'status': 'reconciled'})
    pq.write_table(to_table(records), path / 'evidence.parquet')
    pq.write_table(pa.Table.from_pylist(months), path / 'evidence_months.parquet')
    if damage == 'corrupt': (path / 'evidence.parquet').write_bytes(b'not parquet')
    if damage == 'missing': (path / 'evidence.parquet').unlink()
    with pytest.raises((ValueError, OSError)):
        with TestClient(create_app()): pass


def test_conflicting_configuration(publication, monkeypatch):
    monkeypatch.setenv('RTL_LANTERN_SNAPSHOT_S3', 's3://bucket/prefix')
    with pytest.raises(ValueError, match='Choose either'):
        with TestClient(create_app()): pass


@pytest.mark.parametrize('uri', ['https://bucket/prefix', 's3://bucket', 's3://bucket/prefix?x=1',
                               's3://bucket/prefix#part', 's3://user@bucket/prefix'])
def test_invalid_s3_uri(uri):
    with pytest.raises(ValueError): read_s3_snapshot(uri)


def s3_client(monkeypatch):
    client = boto3.client('s3', region_name='us-east-1', aws_access_key_id='testing', aws_secret_access_key='testing')
    monkeypatch.setattr(boto3, 'client', lambda service: client)
    return client


def test_s3_loads_once_and_closes_bodies(publication, monkeypatch):
    path, _, _ = publication
    monkeypatch.delenv('RTL_LANTERN_SNAPSHOT_DIR')
    monkeypatch.setenv('RTL_LANTERN_SNAPSHOT_S3', 's3://bucket/prefix/')
    client = s3_client(monkeypatch)
    bodies = []
    first_upload = datetime(2026, 12, 14, 1, tzinfo=timezone.utc)
    last_upload = first_upload + timedelta(minutes=1)
    with Stubber(client) as stub:
        stub.add_client_error('get_object', service_error_code='NoSuchKey',
                              expected_params={'Bucket': 'bucket', 'Key': 'prefix/current.txt'})
        for name, uploaded in [('evidence.parquet', first_upload), ('evidence_months.parquet', last_upload)]:
            data = (path / name).read_bytes()
            body = StreamingBody(BytesIO(data), len(data)); bodies.append(body)
            stub.add_response('get_object', {'Body': body, 'LastModified': uploaded}, {'Bucket': 'bucket', 'Key': 'prefix/' + name})
        with TestClient(create_app()) as api:
            assert api.get('/trusts').status_code == 200
            assert api.get('/evidence/1762278:2022-07:late_count').json()['status'] == 'reconciled'
            assert api.get('/health').status_code == 200
            payload = api.get('/dashboard/trusts/1762278/measures').json()
            assert datetime.fromisoformat(payload['published_at']) == last_upload
            assert payload['freshness']['checked_at'] != payload['published_at']
            assert datetime.fromisoformat(payload['loaded_at']).utcoffset() == timedelta(0)
            assert api.get('/dashboard/trusts/1762278/measures').json()['loaded_at'] == payload['loaded_at']
        stub.assert_no_pending_responses()
    assert all(body._raw_stream.closed for body in bodies)


@pytest.mark.parametrize('error', ['AccessDenied', 'NoSuchKey'])
def test_s3_error_fails_startup_without_fixture_fallback(publication, monkeypatch, error):
    monkeypatch.delenv('RTL_LANTERN_SNAPSHOT_DIR')
    monkeypatch.setenv('RTL_LANTERN_SNAPSHOT_S3', 's3://bucket/prefix')
    client = s3_client(monkeypatch)
    with Stubber(client) as stub:
        stub.add_client_error('get_object', service_error_code='NoSuchKey',
                              expected_params={'Bucket': 'bucket', 'Key': 'prefix/current.txt'})
        stub.add_client_error('get_object', service_error_code=error,
                              expected_params={'Bucket': 'bucket', 'Key': 'prefix/evidence.parquet'})
        with pytest.raises(RuntimeError, match='Unable to load Lantern'):
            with TestClient(create_app()): pass
        stub.assert_no_pending_responses()


def test_zero_balance_late_loan_uses_pipeline_definition(publication):
    from test_evidence import E, loan_file, loan, month_row, fake_carmax

    path, _, _ = publication
    numbers = E.measure([loan_file(path, [loan(1, dq=45, bal='0.00')])])[('1', 1)]
    records = E.evaluate(month_row(), numbers, fake_carmax('1', '0.00', '0.0000', '0.00'),
                         {'run_id': 'zero-test', 'checked_at': '2026-12-14T00:00:00+00:00'})
    pq.write_table(to_table(records), path / 'evidence.parquet')
    pq.write_table(pa.Table.from_pylist([dict(cik='1', seq=1, report_month='2022-07', run_id='zero-test')]),
                   path / 'evidence_months.parquet')
    with TestClient(create_app()) as client:
        row = client.get('/evidence/1:2022-07:late_count').json()
        assert Decimal(row['computed_value']) == 1
        assert row['definition'] == records[0].definition
        assert row['is_verified'] is True
        assert row['rules_version'] == E.RULES_VERSION


def test_second_s3_object_failure_also_stops_startup(publication, monkeypatch):
    path, _, _ = publication
    monkeypatch.delenv('RTL_LANTERN_SNAPSHOT_DIR')
    monkeypatch.setenv('RTL_LANTERN_SNAPSHOT_S3', 's3://bucket/prefix')
    client = s3_client(monkeypatch)
    data = (path / 'evidence.parquet').read_bytes()
    body = StreamingBody(BytesIO(data), len(data))
    with Stubber(client) as stub:
        stub.add_client_error('get_object', service_error_code='NoSuchKey',
                              expected_params={'Bucket': 'bucket', 'Key': 'prefix/current.txt'})
        stub.add_response('get_object', {'Body': body}, {'Bucket': 'bucket', 'Key': 'prefix/evidence.parquet'})
        stub.add_client_error('get_object', service_error_code='NoSuchKey',
                              expected_params={'Bucket': 'bucket', 'Key': 'prefix/evidence_months.parquet'})
        with pytest.raises(RuntimeError):
            with TestClient(create_app()): pass
        stub.assert_no_pending_responses()
    assert body._raw_stream.closed


@pytest.mark.parametrize('folder', ['000176227822000043', '0001762278-22-000043'])
def test_preview_only_uses_configured_archive(publication, monkeypatch, tmp_path, folder):
    path, records, _ = publication
    records = [r.model_copy(update={
        'report_accession': '0001762278-22-000043',
        'report_url': 'https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/report.htm',
        'loan_url': None,
    }) for r in records]
    pq.write_table(to_table(records), path / 'evidence.parquet')
    archive = tmp_path / 'archive'
    monkeypatch.setenv('RTL_SEC_ARCHIVE_DIR', str(archive))
    monkeypatch.delenv('RTL_REPORT_CACHE_BUCKET', raising=False)
    monkeypatch.setenv('RTL_MEMO_DB', str(tmp_path / 'memo.sqlite3'))
    url = '/dashboard/evidence/lantern-test-run:1762278:2022-07:late_count/report-preview'
    with TestClient(create_app()) as client:
        # The repository has this CarMax fixture, but the API must not silently serve it.
        assert client.get(url).status_code == 404
        report = archive / '1762278' / folder / 'ex991.htm'
        report.parent.mkdir(parents=True)
        report.write_text('<html><body>Configured archive report</body></html>')
        response = client.get(url)
        assert response.status_code == 200
        assert 'Configured archive report' in response.text
        assert response.headers['content-type'].startswith('text/plain')
        assert response.headers['x-content-type-options'] == 'nosniff'
        assert response.headers['cache-control'] == 'no-store'

def test_dashboard_exposes_delinq_buckets_only_when_they_reproduce_the_calculation(publication):
    directory, records, _ = publication
    snapshot = read_snapshot(directory)
    groups = Inputs(late_groups={
        "31-60": Loans(loans=295, balance=Decimal("1200.50")),
        "61-90": Loans(loans=62, balance=Decimal("100.00")),
        "91-120": Loans(loans=21, balance=Decimal("50.00")),
    })
    record = records[0].model_copy(update={
        "measure": "late_count", "unit": "loans", "computed_value": Decimal("378"), "inputs": groups,
    })
    assert project(snapshot, record).late_groups == groups.late_groups
    assert project(snapshot, record.model_copy(update={"computed_value": Decimal("379")})).late_groups is None
    balance = record.model_copy(update={
        "measure": "late_balance", "unit": "USD", "computed_value": Decimal("1350.50"),
    })
    assert project(snapshot, balance).late_groups == groups.late_groups
