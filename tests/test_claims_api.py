"""POST /memo/check (#73): roles, local rules-only mode, verdicts with dashboard evidence IDs, limits.
FakeModel only; no paid model call. Run: pytest -q tests/test_claims_api.py
"""
import json
import re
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


@pytest.fixture
def complete_app(app, publication, evidence_records):
    """CarMax 2019-1 June and July 2022 with all six records reconciled (the shared fixture marks June's
    late count as reported only): the balance fell, the count rose (PR #78 review)."""
    folder, records, _ = publication
    records = [evidence_records[0].model_copy(update={"run_id": r.run_id, "checked_at": r.checked_at})
               if i == 0 else r for i, r in enumerate(records)]
    pq.write_table(to_table([r.model_copy(update={"loan_url": "https://www.sec.gov/loan"}) for r in records]),
                   folder / "evidence.parquet")
    return create_app()


def results(client, text):
    return [(c["sentence"], c["verdict"], [i.split(":", 1)[1] for i in c["evidence_ids"]])
            for c in client.post("/memo/check", json=body(text)).json()["claims"]]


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
        assert report["claims"][0]["reason"] == ("Balance over 30 days late: $14,433,950.26 in June 2022 → "
                                                 "$14,018,770.88 in July 2022. Both reconciled (filing line 74).")
        assert report["claims"][1]["reason"].startswith("The late balance went down, not up. Balance over 30 days late:")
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


@pytest.mark.parametrize("length, status", [(claims_api.MAX_CHARS, 200), (claims_api.MAX_CHARS + 1, 422)])
def test_the_character_limit_on_a_single_sentence(app, length, status):
    with TestClient(app) as client:      # one sentence, so the 30-sentence cap plays no part
        assert client.post("/memo/check", json=body("a" * length)).status_code == status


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


# ---------- readable reasons (wording only; agent/verdict.py decides as before) ----------

CODE_NAMES = re.compile(r"late_(count|balance|share)|\b\d{4}-\d{2}\b|\b(USD|reconciled \(|not_reconciled|budget_\w+)\b")


def reasons(client, text, cik=CARMAX, period="2022-07"):
    return [(c["verdict"], c["reason"]) for c in client.post("/memo/check", json=body(text, cik, period)).json()["claims"]]


def test_reasons_use_plain_labels_months_and_amounts(app):
    with TestClient(app) as client:
        got = reasons(client, "The late share was 5.9794% in July 2022. The ending pool balance fell in July 2022. "
                              "Late loans rose in July 2022. The late share rose by 3% in July 2022.")
    assert got == [
        ("supported", "Late share · report basis: 5.9794% in July 2022. Reconciled (filing line 74)."),
        ("insufficient_evidence", "The sentence does not use a measure the checker can verify. It can check: "
                                  "Loans over 30 days late, Balance over 30 days late and Late share · report basis."),
        ("insufficient_evidence", "Loans over 30 days late: 1,331 in June 2022 is the filing's own number (filing line 74), "
                                  "not yet verified against the loan file, so it is not used for a verdict."),
        ("ambiguous", "A % change in a share may be relative or in percentage points. Late share · report basis: "
                      "5.7598% in June 2022 → 5.9794% in July 2022. Both reconciled (filing line 74)."),
    ]


def test_unverified_and_missing_evidence_read_plainly(app):
    with TestClient(app) as client:
        got = reasons(client, "The late balance was $2,000,000.00 in July 2022. The late share was 3.1% in July 2022. "
                              "Late loans totalled 500 in July 2022. The late balance fell in July 2022.",
                      cik="9999999")
    assert got == [
        ("insufficient_evidence", "Balance over 30 days late for July 2022 does not reconcile (differs by $100.00), "
                                  "so it is not used for a verdict."),
        ("insufficient_evidence", "Late share · report basis for July 2022 is held (pool balance basis not settled), "
                                  "so it is not used for a verdict."),
        ("insufficient_evidence", "Loans over 30 days late for July 2022 has no comparable evidence (matches the report), "
                                  "so it is not used for a verdict."),
        ("insufficient_evidence", "No Balance over 30 days late evidence for Example Auto Trust 2020-1 in June 2022."),
    ]
    assert not any(CODE_NAMES.search(reason) for _, reason in got)


@pytest.mark.parametrize("raw, readable", [
    ("The rules could not read the sentence; the claim agent stopped: budget_calls.",
     "The rules could not read the sentence; the claim agent stopped (it reached its cost or time limit)."),
    ("The rules could not read the sentence; the claim agent stopped: invalid_answer.",
     "The rules could not read the sentence; the claim agent stopped (the model gave no valid answer)."),
    ("A level of late_share is in percent, not USD. ", "A level of the late share is measured in percent, not dollars."),
    ("A change of late_count is in loans/percent, not points. ",
     "A change of the number of late loans is measured in loans or percent, not percentage points."),
    ("All three late-loan measures went up. ", "All three late-loan measures went up."),
    ("Waiting for the analyst to answer a clarifying question.", "Waiting for the analyst to answer a clarifying question."),
])
def test_other_reasons_are_reworded_without_code_names(raw, readable):
    assert claims_api.readable_reason(raw, [], {}) == readable
    assert not CODE_NAMES.search(readable)


# ---------- PR #78 review (Lokesh) ----------

COUNT_ROSE = ["1762278:2022-06:late_count", "1762278:2022-07:late_count"]
BALANCE_FELL = ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]


def test_a_lowercase_second_sentence_is_checked_on_its_own(complete_app):
    with TestClient(complete_app) as client:
        got = results(client, "The late balance fell in July 2022. the late loan count fell in July 2022.")
    assert got == [("The late balance fell in July 2022.", "supported", BALANCE_FELL),
                   ("the late loan count fell in July 2022.", "contradicted", COUNT_ROSE)]


def test_a_sentence_naming_two_measures_gets_no_verdict_and_the_split_version_gets_two(complete_app, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-a-real-key")
    signed_in(complete_app, "analyst")          # signed in with a key: the model would be allowed, but is not needed
    with TestClient(complete_app) as client:
        both = client.post("/memo/check", json=body("The late loan count and late balance both fell in July 2022.")).json()
        split = results(client, "The late loan count fell in July 2022. The late balance fell in July 2022.")
        control = results(client, "The late balance fell in July 2022.")
        share = results(client, "The share of the pool balance that was late increased by 0.2196 percentage points.")
    claim = both["claims"][0]
    assert (claim["verdict"], claim["manual_review"], claim["source"], claim["evidence_ids"]) == \
        ("insufficient_evidence", True, "none", [])
    assert claim["reason"] == ("This sentence makes claims about more than one measure (Loans over 30 days late and "
                               "Balance over 30 days late). Split it into one sentence per measure so each can be checked.")
    assert split == [("The late loan count fell in July 2022.", "contradicted", COUNT_ROSE),
                     ("The late balance fell in July 2022.", "supported", BALANCE_FELL)]
    assert control == [("The late balance fell in July 2022.", "supported", BALANCE_FELL)]
    assert share[0][1] == "supported"


SPLIT_GUIDANCE = ("This sentence makes claims about more than one measure (Loans over 30 days late and "
                  "Balance over 30 days late). Split it into one sentence per measure so each can be checked.")


@pytest.mark.parametrize("sentence", [
    "The late loan count and the amount owed both fell in July 2022.",
    "The number of late loans and the late dollar amount both fell in July 2022.",
])
def test_count_and_balance_named_with_amount_owed_or_dollar_words_get_no_verdict(complete_app, monkeypatch, sentence):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-a-real-key")
    monkeypatch.setattr(claims_api, "AnthropicModel", lambda: pytest.fail("the model must not be called"))
    signed_in(complete_app, "analyst")          # the model would be allowed here, so not calling it is the guard's doing
    with TestClient(complete_app) as client:
        r = client.post("/memo/check", json=body(sentence))
    assert r.status_code == 200
    (claim,) = r.json()["claims"]
    assert (claim["sentence"], claim["verdict"], claim["manual_review"], claim["source"], claim["evidence_ids"]) == \
        (sentence, "insufficient_evidence", True, "none", [])
    assert claim["reason"] == SPLIT_GUIDANCE


def test_split_count_and_balance_sentences_each_get_their_own_verdict(complete_app):
    with TestClient(complete_app) as client:
        got = results(client, "The late loan count fell in July 2022. The late balance fell in July 2022.")
    assert got == [("The late loan count fell in July 2022.", "contradicted", COUNT_ROSE),
                   ("The late balance fell in July 2022.", "supported", BALANCE_FELL)]
