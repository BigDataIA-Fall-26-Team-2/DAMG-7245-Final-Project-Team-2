"""POST /memo/check (#73): roles, local rules-only mode, verdicts with dashboard evidence IDs, limits.
FakeModel only; no paid model call. Run: pytest -q tests/test_claims_api.py
"""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from agent.check import ClaimCheck
from agent.model_client import FakeModel
from agent.prompts import AgentStep
from agent.schemas import ClaimVerdict
from api import claims as claims_api, memos
from api.auth import require_session
from api.main import create_app
from contracts.evidence import to_table
from test_evidence_api import publication

CARMAX = "1762278"
SUPPORTED = "The late balance fell in July 2022."
CONTRADICTED = "The late balance rose in July 2022."
UNREADABLE = "Borrowers look stretched this summer."
MEMO = f"{SUPPORTED} {CONTRADICTED} {UNREADABLE}"


def body(text=MEMO, cik=CARMAX, period="2022-07"):
    return {"text": text, "cik": cik, "period": period}


def no_model():
    raise AssertionError("the model must not be built")


@pytest.fixture
def app(publication, monkeypatch, tmp_path):
    folder, records, _ = publication
    # Real-looking loan-file URLs, so the dashboard evidence route can open the cited records.
    pq.write_table(to_table([r.model_copy(update={"loan_url": "https://www.sec.gov/loan"}) for r in records]),
                   folder / "evidence.parquet")
    monkeypatch.setattr(claims_api, "LOG_PATH", tmp_path / "logs" / "model_calls.jsonl")
    monkeypatch.setattr(claims_api, "AnthropicModel", no_model)
    def memo_store_untouched():
        raise AssertionError("the claim check must not open the memo store")
    monkeypatch.setattr(memos, "connect", memo_store_untouched)
    return create_app()


def signed_in(app, role):
    app.dependency_overrides[require_session] = lambda: {"role": role, "user_id": "user_" + role}


def clarify():
    return FakeModel.reply(AgentStep(action="clarify", tool_calls=[], claim=None,
                                     clarifying_question="Which measure do you mean?"))


# ---------- local demo mode: rules only, never the model ----------

def test_local_demo_mode_checks_with_rules_only_and_never_builds_the_model(app, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-a-real-key")     # even with a key set
    with TestClient(app) as client:
        r = client.post("/memo/check", json=body())
        assert r.status_code == 200
        report = r.json()
        assert report["mode"] == "rules_only" and report["not_checked"] == 0
        assert report["snapshot_id"] == "lantern-test-run"
        assert report["context"] == {"cik": CARMAX, "trust": "CarMax 2019-1", "period": "2022-07"}
        got = [(c["sentence"], c["verdict"], c["source"], c["manual_review"]) for c in report["claims"]]
        assert got == [(SUPPORTED, "supported", "rules", False), (CONTRADICTED, "contradicted", "rules", False),
                       (UNREADABLE, "insufficient_evidence", "none", True)]
        assert "no model is configured" in report["claims"][2]["reason"]
        assert report["claims"][1]["suggested_wording"] == \
            "The late balance fell from $14,433,950.26 in June 2022 to $14,018,770.88 in July 2022."
        # Evidence IDs are dashboard IDs that the existing evidence panel can open.
        ids = report["claims"][0]["evidence_ids"]
        assert ids == [f"lantern-test-run:{CARMAX}:2022-06:late_balance", f"lantern-test-run:{CARMAX}:2022-07:late_balance"]
        for evidence_id in ids:
            assert client.get(f"/dashboard/evidence/{evidence_id}").status_code == 200


def test_late_share_evidence_maps_to_the_report_basis_dashboard_id(app):
    with TestClient(app) as client:
        claim = client.post("/memo/check", json=body("The late share rose in July 2022.")).json()["claims"][0]
    assert claim["verdict"] == "supported"
    assert claim["evidence_ids"][-1] == f"lantern-test-run:{CARMAX}:2022-07:late_share_report_basis_pct"


# ---------- Clerk on: sign-in and roles ----------

def test_with_clerk_configured_a_signed_out_request_gets_401_and_no_check(app, monkeypatch):
    monkeypatch.setenv("RTL_AUTH_MODE", "clerk")
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example.test")
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", "http://127.0.0.1:5173")
    monkeypatch.setattr(claims_api, "check_claim", lambda *a, **k: pytest.fail("no check when signed out"))
    with TestClient(app) as client:
        r = client.post("/memo/check", json=body())
    assert r.status_code == 401 and r.json()["detail"] == "Sign in required"


def test_viewers_cannot_check_claims(app):
    signed_in(app, "viewer")
    with TestClient(app) as client:
        r = client.post("/memo/check", json=body())
    assert r.status_code == 403


@pytest.mark.parametrize("role", ["analyst", "reviewer"])
def test_analysts_and_reviewers_without_a_key_get_rules_only(app, monkeypatch, role):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    signed_in(app, role)
    with TestClient(app) as client:
        report = client.post("/memo/check", json=body()).json()
    assert report["mode"] == "rules_only"
    assert [c["verdict"] for c in report["claims"]] == ["supported", "contradicted", "insufficient_evidence"]


# ---------- signed in with a key: the model reads only what the rules cannot, at most 3 sentences ----------

def test_signed_in_with_a_key_sends_only_unreadable_sentences_to_the_model(app, monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-a-real-key")
    built = []
    monkeypatch.setattr(claims_api, "AnthropicModel", lambda: built.append(FakeModel([clarify()])) or built[-1])
    signed_in(app, "analyst")
    with TestClient(app) as client:
        report = client.post("/memo/check", json=body()).json()
    assert report["mode"] == "rules+model" and report["not_checked"] == 0
    assert len(built) == 1 and len(built[0].calls) == 1
    last = report["claims"][2]
    assert (last["status"], last["source"], last["clarifying_question"]) == ("clarify", "llm", "Which measure do you mean?")
    log = (tmp_path / "logs" / "model_calls.jsonl").read_text()
    assert len(log.splitlines()) == 1 and json.loads(log)["event"] == "call"
    assert UNREADABLE not in log and "sk-ant-test" not in log


def test_the_model_reads_at_most_three_sentences_per_check(app, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-a-real-key")
    built = []
    monkeypatch.setattr(claims_api, "AnthropicModel", lambda: built.append(FakeModel([clarify()])) or built[-1])
    signed_in(app, "reviewer")
    text = " ".join(f"Borrowers look stretched in case {n}." for n in range(1, 6))
    with TestClient(app) as client:
        report = client.post("/memo/check", json=body(text)).json()
    assert len(built) == 3 and report["not_checked"] == 2
    assert [c["status"] for c in report["claims"]] == ["clarify"] * 3 + ["checked"] * 2
    for claim in report["claims"][3:]:
        assert claim["manual_review"] and claims_api.MODEL_LIMIT in claim["reason"]


# ---------- limits and input errors ----------

@pytest.mark.parametrize("payload, status", [
    (body(""), 422),
    (body("   "), 422),
    (body("x" * (claims_api.MAX_CHARS + 1)), 422),
    (body("Late loans rose. " * (claims_api.MAX_SENTENCES + 1)), 422),
    (body(cik="123"), 404),
    (body(period="2030-01"), 404),
    (body(period="July 2022"), 422),
    ({**body(), "memo_id": "m1"}, 422),
])
def test_limits_and_bad_input(app, payload, status):
    with TestClient(app) as client:
        assert client.post("/memo/check", json=payload).status_code == status


def test_exactly_the_sentence_limit_is_allowed(app):
    with TestClient(app) as client:
        r = client.post("/memo/check", json=body("Late loans rose. " * claims_api.MAX_SENTENCES))
    assert r.status_code == 200 and len(r.json()["claims"]) == claims_api.MAX_SENTENCES


def test_a_second_check_while_one_runs_gets_429_then_the_slot_recovers(app, monkeypatch):
    entered, release = Event(), Event()

    def slow(*args, **kwargs):
        entered.set()
        assert release.wait(5), "test did not release the first check"
        return ClaimCheck(status="checked", verdict=ClaimVerdict(verdict="insufficient_evidence", reason="r"),
                          manual_review=True)

    monkeypatch.setattr(claims_api, "check_claim", slow)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/memo/check", json=body(SUPPORTED))
        try:
            assert entered.wait(5)
            busy = client.post("/memo/check", json=body(SUPPORTED))
            assert busy.status_code == 429 and busy.headers["Retry-After"] == "1"
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
        assert client.post("/memo/check", json=body(SUPPORTED)).status_code == 200


def test_an_error_does_not_leave_the_check_slot_locked(app, monkeypatch):
    real, fail = claims_api.check_claim, [True]

    def broken_once(*args, **kwargs):
        if fail.pop() if fail else False:
            raise RuntimeError("simulated failure")
        return real(*args, **kwargs)
    monkeypatch.setattr(claims_api, "check_claim", broken_once)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/memo/check", json=body(SUPPORTED)).status_code == 500
        assert client.post("/memo/check", json=body(SUPPORTED)).status_code == 200
