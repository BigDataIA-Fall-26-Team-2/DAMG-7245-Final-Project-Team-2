"""HTTP response and busy/recovery cases; signed role enforcement is in test_clerk_auth."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from agent.ask import AskResult, SqlAnswer
from agent.model_client import FakeModel
from api import ask as ask_api
from api.auth import require_session
from api.main import create_app
from test_evidence_api import publication


@pytest.fixture
def client(publication, monkeypatch, tmp_path):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-only')
    monkeypatch.setattr(ask_api, 'LOG_PATH', tmp_path / 'usage.jsonl')
    app = create_app()
    # Only response/concurrency behavior is isolated here; real signed viewer access is tested separately.
    app.dependency_overrides[require_session] = lambda: {'role': 'viewer'}
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize('kind,status,question', [
    ('clarify', 'clarify', 'Which reporting month should I use?'),
    ('unsupported', 'limitation', None),
])
def test_agent_non_answer_is_preserved_by_http(client, monkeypatch, kind, status, question):
    model = FakeModel([FakeModel.reply(SqlAnswer(kind=kind, sql=None, clarifying_question=question))])
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: model)
    response = client.post('/ask', json={'question': 'Show late balances'})
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == status and body['message']
    assert body['snapshot_id'] == 'lantern-test-run'
    assert body['clarifying_question'] == question
    assert body['sql'] is None and body['rows'] == [] and body['evidence_ids'] == []
    if status == 'limitation':
        assert body['reason'] == 'unsupported'
    assert len(model.calls) == 1


def test_concurrent_question_is_rejected_then_slot_recovers(client, monkeypatch):
    entered, release = Event(), Event()
    calls = []

    def blocking_ask(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert release.wait(5), 'test did not release the first request'
        return AskResult(status='limitation', reason='unsupported', message='Unsupported question')

    monkeypatch.setattr(ask_api, 'ask', blocking_ask)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, '/ask', json={'question': 'First question'})
        try:
            assert entered.wait(5)
            busy = client.post('/ask', json={'question': 'Second question'})
            assert busy.status_code == 429 and busy.headers['Retry-After'] == '1'
            assert 'Try again' in busy.json()['detail']
            assert len(calls) == 1  # rejected requests cannot incur model calls
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
    assert client.post('/ask', json={'question': 'Retry question'}).status_code == 200
    assert len(calls) == 2


def test_exception_does_not_leave_query_slot_locked(client, monkeypatch):
    def failed(*args, **kwargs):
        raise RuntimeError('simulated query failure')
    monkeypatch.setattr(ask_api, 'ask', failed)
    assert client.post('/ask', json={'question': 'Show late balances'}).status_code == 500
    monkeypatch.setattr(ask_api, 'ask', lambda *a, **k: AskResult(
        status='limitation', reason='unsupported', message='Unsupported question'))
    assert client.post('/ask', json={'question': 'Try another question'}).status_code == 200


def test_log_disk_failure_keeps_answer_and_emits_sanitized_usage(client, monkeypatch, tmp_path, caplog):
    blocker = tmp_path / 'not-a-directory'
    blocker.write_text('occupied')
    monkeypatch.setattr(ask_api, 'LOG_PATH', blocker / 'usage.jsonl')
    model = FakeModel([FakeModel.reply(SqlAnswer(kind='sql',
        sql="SELECT value, evidence_id FROM verified_measures WHERE measure = 'late_count'",
        clarifying_question=None))])
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: model)
    response = client.post('/ask', json={'question': 'Show late balances'})
    assert response.status_code == 200 and response.json()['status'] == 'answered'
    assert response.json()['rows'] and response.json()['evidence_ids']
    assert response.json()['checked_at'] and response.json()['latest_period']
    assert 'fallback record' in caplog.text and 'input_tokens' in caplog.text
    assert 'Show late balances' not in caplog.text and 'test-only' not in caplog.text


def test_missing_sdk_returns_limitation_not_server_error(client, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'anthropic', None)
    response = client.post('/ask', json={'question': 'Show late balances'})
    assert response.status_code == 200
    assert response.json()['reason'] == 'no_model'


# ---------- #80: plain answer line and one definition per trust in the answer ----------

LATE_SHARE_JULY = ("SELECT trust, report_month, measure, value, unit, evidence_id FROM verified_measures "
                   "WHERE cik = '1762278' AND report_month = '2022-07' AND measure = 'late_share'")


def sql_reply(sql):
    return FakeModel([FakeModel.reply(SqlAnswer(kind='sql', sql=sql, clarifying_question=None))])


def test_a_single_value_answer_gets_a_plain_line_and_only_its_trusts_definition(client, monkeypatch):
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: sql_reply(LATE_SHARE_JULY))
    body = client.post('/ask', json={'question': 'What was the late share for CarMax 2019-1 in July 2022?'}).json()
    assert body['status'] == 'answered' and body['evidence_ids'] == ['1762278:2022-07:late_share']
    assert body['answer_line'] == 'CarMax 2019-1: late share was 5.9794% in July 2022. Reconciled.'
    assert [(d['trust'], d['measure'], d['label']) for d in body['definitions']] == \
        [('CarMax 2019-1', 'late_share', 'Late share · report basis')]


def test_several_rows_get_no_answer_line(client, monkeypatch):
    sql = LATE_SHARE_JULY.replace("report_month = '2022-07'", "report_month IN ('2022-06', '2022-07')")
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: sql_reply(sql))
    body = client.post('/ask', json={'question': 'Late share for CarMax 2019-1 in June and July 2022?'}).json()
    assert len(body['rows']) == 2 and body['answer_line'] is None
    assert [d['trust'] for d in body['definitions']] == ['CarMax 2019-1']


def test_definitions_follow_the_trusts_in_the_answer_not_every_trust_with_the_measure(evidence_records):
    carmax, other = evidence_records[5], evidence_records[8]          # July 2022 late share of each trust
    other = other.model_copy(update={"definition": "Example's own wording of the late share"})
    records = {f"{r.cik}:{r.report_month}:{r.measure}": r for r in (carmax, other)}
    got = ask_api.trust_definitions(records, ['1762278:2022-07:late_share'])
    assert [(d['trust'], d['definition']) for d in got] == [('CarMax 2019-1', carmax.definition)]
    both = ask_api.trust_definitions(records, ['1762278:2022-07:late_share', '9999999:2022-07:late_share'])
    assert [d['trust'] for d in both] == ['CarMax 2019-1', 'Example 2020-1']


def test_the_answer_line_only_states_a_value_the_row_shows(evidence_records):
    r = evidence_records[5]
    records = {'1762278:2022-07:late_share': r}
    one = dict(status='answered', message='m', evidence_ids=['1762278:2022-07:late_share'])
    assert ask_api.answer_line(AskResult(**one, sql='SELECT value FROM verified_measures', columns=['value'], rows=[['5.97940000']]), records) == \
        'CarMax 2019-1: late share was 5.9794% in July 2022. Reconciled.'
    # count(*) over one record: the row shows 1, not the record's value, so no sentence.
    assert ask_api.answer_line(AskResult(**one, columns=['n'], rows=[[1]]), records) is None
    assert ask_api.answer_line(AskResult(**{**one, 'status': 'clarify'}), records) is None


@pytest.mark.parametrize('projection', [
    'pool_row_count, evidence_id',
    'pool_row_count AS value, evidence_id',
    'MAX(value) AS value',
    'value, value AS other, evidence_id',
    'value, pool_row_count AS value, evidence_id',
])
def test_equal_numbers_do_not_prove_a_single_filing_value(evidence_records, projection):
    record = evidence_records[5]
    key = '1762278:2022-07:late_share'
    columns = [part.split()[-1] for part in projection.split(',')]
    row = [key if name == 'evidence_id' else str(record.reported_value) for name in columns]
    result = AskResult(status='answered', message='m', evidence_ids=[key], columns=columns,
                       rows=[row], sql=f'SELECT {projection} FROM verified_measures')
    assert ask_api.answer_line(result, {key: record}) is None


def test_single_row_aggregate_is_not_a_filing_answer(client, monkeypatch):
    sql = LATE_SHARE_JULY.replace('trust, report_month, measure, value, unit, evidence_id', 'MAX(value) AS value')
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: sql_reply(sql))
    body = client.post('/ask', json={'question': 'Maximum late share for CarMax 2019-1 in July 2022?'}).json()
    assert body['status'] == 'answered' and len(body['evidence_ids']) == 1
    assert body['answer_line'] is None


def test_answer_checks_only_the_projected_value(evidence_records):
    record = evidence_records[5]
    key = '1762278:2022-07:late_share'
    result = AskResult(status='answered', message='m', evidence_ids=[key],
                       columns=['pool_row_count', 'value', 'evidence_id'],
                       rows=[[str(record.reported_value), '0', key]],
                       sql='SELECT pool_row_count, value, evidence_id FROM verified_measures')
    assert ask_api.answer_line(result, {key: record}) is None
