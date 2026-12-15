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
