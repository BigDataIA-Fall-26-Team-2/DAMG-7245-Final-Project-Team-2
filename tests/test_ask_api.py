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
    response = client.post('/ask', json={'question': 'Show late loan counts'})
    assert response.status_code == 200 and response.json()['status'] == 'answered'
    assert response.json()['rows'] and response.json()['evidence_ids']
    assert response.json()['checked_at'] and response.json()['latest_period']
    assert 'fallback record' in caplog.text and 'input_tokens' in caplog.text
    assert 'Show late loan counts' not in caplog.text and 'test-only' not in caplog.text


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


# ---------- saved chats and follow-ups ----------

from api import ask_chats  # noqa: E402

LATE_COUNT = "SELECT value, evidence_id FROM verified_measures WHERE measure = 'late_count'"


@pytest.fixture
def chats(publication, monkeypatch, tmp_path):
    """A signed-in user whose id the test can switch, with a scratch chat database."""
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-only')
    monkeypatch.setenv('RTL_MEMO_DB', str(tmp_path / 'memo.sqlite3'))
    monkeypatch.setattr(ask_api, 'LOG_PATH', tmp_path / 'usage.jsonl')
    user = {'role': 'analyst', 'user_id': 'analyst-a'}
    app = create_app()
    app.dependency_overrides[require_session] = lambda: dict(user)
    with TestClient(app) as client:
        client.user = user
        yield client


def replies(monkeypatch, *sqls):
    model = FakeModel([FakeModel.reply(SqlAnswer(kind='sql', sql=s, clarifying_question=None)) for s in sqls])
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: model)
    return model


def test_a_first_question_starts_a_saved_chat_and_a_follow_up_sends_it_back(chats, monkeypatch):
    model = replies(monkeypatch, LATE_COUNT, LATE_COUNT)
    first = chats.post('/ask', json={'question': 'How many late loans did CarMax 2019-1 have in June 2022?'}).json()
    assert first['status'] == 'answered' and first['chat_id']
    assert model.calls[0]['messages'][0]['content'].startswith('<question>')

    follow = chats.post('/ask', json={'question': 'And in July?', 'chat_id': first['chat_id']}).json()
    assert follow['chat_id'] == first['chat_id'] and follow['status'] == 'answered'
    sent = model.calls[1]['messages'][0]['content']
    assert sent.startswith('<earlier>') and 'How many late loans did CarMax 2019-1 have in June 2022?' in sent
    assert f"<sql>{first['sql']}</sql>" in sent and sent.endswith('<question>And in July?</question>')

    listed = chats.get('/ask/chats').json()
    assert listed == [{'id': first['chat_id'], 'title': 'How many late loans did CarMax 2019-1 have in June 2022?',
                       'updated_at': listed[0]['updated_at'], 'questions': 2}]
    chat = chats.get(f"/ask/chats/{first['chat_id']}").json()
    assert [t['question'] for t in chat['turns']] == ['How many late loans did CarMax 2019-1 have in June 2022?',
                                                     'And in July?']
    assert chat['turns'][1]['answer']['rows'] == follow['rows']
    assert chat['turns'][1]['answer']['evidence_ids'] == follow['evidence_ids']


def test_only_the_owner_can_see_continue_or_delete_a_chat(chats, monkeypatch):
    model = replies(monkeypatch, LATE_COUNT)
    chat_id = chats.post('/ask', json={'question': 'Show late loans for CarMax 2019-1'}).json()['chat_id']
    chats.user['user_id'] = 'analyst-b'
    assert chats.get('/ask/chats').json() == []
    assert chats.get(f'/ask/chats/{chat_id}').status_code == 404
    assert chats.post('/ask', json={'question': 'And in July?', 'chat_id': chat_id}).status_code == 404
    assert chats.delete(f'/ask/chats/{chat_id}').status_code == 404
    assert len(model.calls) == 1                     # the other user's follow-up never reached the model
    chats.user['user_id'] = 'analyst-a'
    assert chats.delete(f'/ask/chats/{chat_id}').status_code == 204
    assert chats.get(f'/ask/chats/{chat_id}').status_code == 404 and chats.get('/ask/chats').json() == []


def test_a_clarifying_question_and_a_limitation_are_saved_too(chats, monkeypatch):
    model = FakeModel([FakeModel.reply(SqlAnswer(kind='clarify', sql=None,
                                                 clarifying_question='Which measure do you mean?')),
                       FakeModel.reply(SqlAnswer(kind='sql', sql=LATE_COUNT, clarifying_question=None))])
    monkeypatch.setattr(ask_api, 'AnthropicModel', lambda: model)
    chat_id = chats.post('/ask', json={'question': 'Show CarMax delinquency'}).json()['chat_id']
    assert chats.post('/ask', json={'question': 'Should I buy it?', 'chat_id': chat_id}).json()['reason'] == 'out_of_scope'
    assert chats.post('/ask', json={'question': 'late count', 'chat_id': chat_id}).json()['status'] == 'answered'
    sent = model.calls[1]['messages'][0]['content']
    assert '<clarify>Which measure do you mean?</clarify>' in sent and 'Should I buy it?' not in sent
    statuses = [t['answer']['status'] for t in chats.get(f'/ask/chats/{chat_id}').json()['turns']]
    assert statuses == ['clarify', 'limitation', 'answered']


def test_a_full_chat_asks_for_a_new_one_before_any_model_call(chats, monkeypatch):
    monkeypatch.setattr(ask_chats, 'MAX_TURNS', 2)
    model = replies(monkeypatch, LATE_COUNT, LATE_COUNT, LATE_COUNT)
    chat_id = chats.post('/ask', json={'question': 'Show late loans'}).json()['chat_id']
    chats.post('/ask', json={'question': 'And in July?', 'chat_id': chat_id})
    full = chats.post('/ask', json={'question': 'And in June?', 'chat_id': chat_id})
    assert full.status_code == 409 and 'new chat' in full.json()['detail'] and len(model.calls) == 2


def test_only_the_newest_chats_are_kept(chats, monkeypatch):
    monkeypatch.setattr(ask_chats, 'MAX_CHATS', 2)
    replies(monkeypatch, LATE_COUNT, LATE_COUNT, LATE_COUNT)
    ids = [chats.post('/ask', json={'question': f'Show late loans {i}'}).json()['chat_id'] for i in range(3)]
    assert [c['id'] for c in chats.get('/ask/chats').json()] == [ids[2], ids[1]]
    assert chats.get(f'/ask/chats/{ids[0]}').status_code == 404


def test_a_session_without_a_user_id_saves_nothing(client, monkeypatch):
    replies(monkeypatch, LATE_COUNT)
    assert client.post('/ask', json={'question': 'Show late loans'}).json()['chat_id'] is None
    assert client.get('/ask/chats').json() == []
    assert client.post('/ask', json={'question': 'And in July?', 'chat_id': 'abc'}).status_code == 404


LATE_SHARE = ("SELECT value, evidence_id FROM verified_measures WHERE cik = '1762278' "
              "AND measure = 'late_share' AND report_month = '2022-07'")


def test_a_saved_answer_still_opens_its_evidence_after_the_next_publication(chats, monkeypatch):
    from decimal import Decimal
    from api.lantern import Snapshot
    replies(monkeypatch, LATE_COUNT, LATE_SHARE)
    first = chats.post('/ask', json={'question': 'Show late loans'}).json()
    chat_id = first['chat_id']
    chats.post('/ask', json={'question': 'And the late share for CarMax in July?', 'chat_id': chat_id})
    old = chats.app.state.snapshot
    count = '1762278:2022-07:late_count'
    assert count in first['evidence_ids'] and first['snapshot_id'] == old.snapshot_id
    saved_url = f'/dashboard/evidence/{old.snapshot_id}:{count}'
    before = chats.get(saved_url)
    assert before.status_code == 200 and Decimal(before.json()['calculated_value']) == Decimal('1335')

    # The next publication revises the same trust, month and measure.
    revised = old.records[count].model_copy(update={'computed_value': Decimal('1400'),
                                                    'reported_value': Decimal('1400'), 'run_id': 'next-run'})
    chats.app.state.snapshot = Snapshot('lantern-next-run', old.checked_at, {**old.records, count: revised})

    turns = chats.get(f'/ask/chats/{chat_id}').json()['turns']
    assert turns[0]['answer']['snapshot_id'] == old.snapshot_id and count in turns[0]['answer']['evidence_ids']
    after = chats.get(saved_url)
    assert after.status_code == 200 and after.json() == before.json()
    assert after.json()['evidence_id'].startswith(old.snapshot_id + ':')
    assert after.json()['sources'] and after.json()['sources'] == before.json()['sources']
    fresh = chats.get(f'/dashboard/evidence/lantern-next-run:{count}')
    assert fresh.status_code == 200 and Decimal(fresh.json()['calculated_value']) == Decimal('1400')
    # The late share drawer also reads its late balance input; both still open from the old publication.
    share = chats.get(f'/dashboard/evidence/{old.snapshot_id}:1762278:2022-07:late_share_report_basis_pct')
    assert share.status_code == 200 and share.json()['input_evidence_ids']
    for key in share.json()['input_evidence_ids']:
        assert key.startswith(old.snapshot_id + ':') and chats.get(f'/dashboard/evidence/{key}').status_code == 200


def test_a_chat_deleted_while_its_follow_up_runs_is_not_brought_back(chats, monkeypatch):
    replies(monkeypatch, LATE_COUNT)
    chat_id = chats.post('/ask', json={'question': 'Show late loans for CarMax 2019-1'}).json()['chat_id']
    entered, release = Event(), Event()

    def paused_ask(*args, **kwargs):                 # runs after the follow-up loaded its history
        entered.set()
        assert release.wait(5), 'test did not release the follow-up'
        return AskResult(status='limitation', reason='unsupported', message='Unsupported question')

    monkeypatch.setattr(ask_api, 'ask', paused_ask)
    with ThreadPoolExecutor(max_workers=1) as pool:
        follow = pool.submit(chats.post, '/ask', json={'question': 'And in August?', 'chat_id': chat_id})
        try:
            assert entered.wait(5)
            assert chats.delete(f'/ask/chats/{chat_id}').status_code == 204
        finally:
            release.set()
        response = follow.result(timeout=5)
    assert response.status_code == 404 and response.json()['detail'] == 'Chat not found'
    assert chats.get(f'/ask/chats/{chat_id}').status_code == 404
    assert chats.get('/ask/chats').json() == []
    # Control: a question without a chat id still starts a new chat.
    fresh = chats.post('/ask', json={'question': 'Show late loans'})
    assert fresh.status_code == 200 and [c['id'] for c in chats.get('/ask/chats').json()] == [fresh.json()['chat_id']]


HOW_MANY = "How many loans were late for CarMax 2019-1 in July 2022?"
JULY_COUNT = ("SELECT value, evidence_id FROM verified_measures WHERE cik = '1762278' "
              "AND report_month = '2022-07' AND measure = 'late_count'")


@pytest.mark.parametrize('wrong', [
    "SELECT value, evidence_id FROM verified_measures WHERE evidence_id = '1762278:2022-07:late_share'",
    "SELECT COUNT(*) AS late_loans FROM verified_measures WHERE cik = '1762278' AND report_month = '2022-07' "
    "AND measure = 'late_count'",
])
def test_how_many_loans_over_http_is_repaired_to_the_reported_count(client, monkeypatch, wrong):
    from decimal import Decimal
    model = replies(monkeypatch, wrong, JULY_COUNT)
    body = client.post('/ask', json={'question': HOW_MANY}).json()
    assert body['status'] == 'answered' and len(model.calls) == 2
    assert [Decimal(str(row[0])) for row in body['rows']] == [Decimal('1335')]
    assert body['evidence_ids'] == ['1762278:2022-07:late_count'] and '1,335' in body['answer_line']
    model = replies(monkeypatch, wrong, wrong)
    body = client.post('/ask', json={'question': HOW_MANY}).json()
    assert body['status'] == 'limitation' and body['reason'] == 'no_safe_query'
    assert body['rows'] == [] and body['answer_line'] is None and len(model.calls) == 2


COUNTED_ROWS = ("SELECT COUNT(*) AS late_loans FROM verified_measures WHERE cik = '1762278' "
                "AND report_month = '2022-07' AND measure = 'late_count'")


@pytest.mark.parametrize('question', ["How many loans were late for CarMax 2019-1 in July 2022?",
                                      "What was the late loan count for CarMax 2019-1 in July 2022?",
                                      "What was the late count for CarMax in July 2022?"])
def test_every_loan_count_wording_over_http_reads_the_reported_count(client, monkeypatch, question):
    from decimal import Decimal
    model = replies(monkeypatch, COUNTED_ROWS, JULY_COUNT)
    body = client.post('/ask', json={'question': question}).json()
    assert body['status'] == 'answered' and len(model.calls) == 2
    assert [Decimal(str(row[0])) for row in body['rows']] == [Decimal('1335')] and '1,335' in body['answer_line']
    model = replies(monkeypatch, COUNTED_ROWS, COUNTED_ROWS)
    body = client.post('/ask', json={'question': question}).json()
    assert body['status'] == 'limitation' and body['reason'] == 'no_safe_query'
    assert body['rows'] == [] and body['answer_line'] is None and len(model.calls) == 2


def test_counting_trusts_over_http_needs_no_repair(client, monkeypatch):
    model = replies(monkeypatch, "SELECT COUNT(*) AS trusts FROM verified_measures "
                                 "WHERE measure = 'late_count' AND report_month = '2022-07'")
    body = client.post('/ask', json={'question': 'How many trusts have a verified late count for July 2022?'}).json()
    assert body['status'] == 'answered' and len(model.calls) == 1
