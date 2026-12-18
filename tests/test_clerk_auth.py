import json
from io import BytesIO
import time
from types import SimpleNamespace

import jwt
from docx import Document
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from agent.ask import SqlAnswer
from agent.model_client import FakeModel
from api import ask as ask_api, auth
from api.main import create_app
from contracts.evidence import to_table
from test_evidence_api import publication
import pyarrow as pa
import pyarrow.parquet as pq


def test_hosted_auth_requires_a_verified_session(monkeypatch, tmp_path, publication):
    issuer = "https://example.clerk.accounts.dev"
    origin = "http://127.0.0.1:5173"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("RTL_AUTH_MODE", "clerk")
    monkeypatch.delenv("CLERK_ISSUER", raising=False)
    monkeypatch.delenv("CLERK_AUTHORIZED_PARTIES", raising=False)
    directory, records, months = publication
    records[:] = [r.model_copy(update={
        "report_url": f"https://www.sec.gov/Archives/edgar/data/{r.cik}/000176227822000043/report.htm",
        "loan_url": f"https://www.sec.gov/Archives/edgar/data/{r.cik}/000176227822000042/loans.xml",
    }) for r in records]
    pq.write_table(to_table(records), directory / "evidence.parquet")
    with TestClient(create_app()) as client:
        exercise_session(client, monkeypatch, tmp_path, publication, issuer, origin)


def exercise_session(client, monkeypatch, tmp_path, publication, issuer, origin):
    assert client.get("/trusts").status_code == 503
    monkeypatch.setenv("CLERK_ISSUER", issuer)
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", origin)
    assert client.get("/trusts").status_code == 401
    assert client.get("/health").status_code == 200

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(auth, "signing_keys", lambda _: SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=private_key.public_key())
    ))
    now = int(time.time())

    def session(**overrides):
        claims = dict(iss=issuer, azp=origin, sub="user_1", sid="sess_1", iat=now, nbf=now, exp=now + 60)
        token = jwt.encode({**claims, **overrides}, private_key, algorithm="RS256")
        return {"Authorization": f"Bearer {token}"}

    for role in ("analyst", "reviewer", "viewer"):
        assert client.get("/session", headers=session(rtl_role=role)).json() == {"role": role}
    assert client.get("/session", headers=session()).json() == {"role": "viewer"}
    for unassigned in (None, ""):
        assert client.get("/session", headers=session(rtl_role=unassigned)).json() == {"role": "viewer"}
    assert client.get("/session", headers=session(rtl_role="admin")).status_code == 403
    assert client.get("/trusts", headers=session()).status_code == 200
    assert client.post("/filings/check", headers=session()).status_code == 403
    assert client.get("/trusts", headers=session(azp="https://another.example")).status_code == 401
    assert client.get("/trusts", headers=session(exp=now - 60)).status_code == 401
    assert client.get("/trusts", headers=session(iss="https://another.example")).status_code == 401

    monkeypatch.setenv("RTL_MEMO_DB", str(tmp_path / "memo.sqlite3"))
    analyst = session(rtl_role="analyst", sub="analyst")
    other_analyst = session(rtl_role="analyst", sub="other-analyst")
    reviewer = session(rtl_role="reviewer", sub="reviewer")
    other_reviewer = session(rtl_role="reviewer", sub="other-reviewer")
    viewer = session(rtl_role="viewer", sub="viewer")

    def change(headers, action, version, **fields):
        if action == "submit":
            fields.setdefault("reviewer_ids", ["reviewer"])
        return client.post(memo_path, headers=headers, json={"action": action, "version": version, **fields})

    for endpoint in ("/memo", "/memo/export?version=0"):
        assert client.get(endpoint, headers=session()).status_code == client.get(endpoint, headers=viewer).status_code
    assert client.post("/ask", json={"question": "Late balances?"}).status_code == 401
    assert client.post("/ask", headers=session(), json={"question": "Late balances?"}).json()["reason"] == "no_model"
    assert client.post("/ask", headers=viewer, json={"question": "Late balances?"}).json()["reason"] == "no_model"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    query = "SELECT value, evidence_id FROM verified_measures WHERE cik = '1762278' AND measure = 'late_balance'"
    model = FakeModel([FakeModel.reply(SqlAnswer(kind="sql", sql=query, clarifying_question=None))
                       for _ in range(3)])
    usage_path = tmp_path / "logs" / "model_calls.jsonl"
    monkeypatch.setattr(ask_api, "LOG_PATH", usage_path)
    monkeypatch.setattr(ask_api, "AnthropicModel", lambda: model)
    with TestClient(create_app()) as ask_client:
        for headers in (analyst, reviewer, viewer):
            response = ask_client.post("/ask", headers=headers, json={"question": "Show CarMax late balances"})
            answer = response.json()
            assert response.status_code == 200 and answer["status"] == "answered"
            assert answer["snapshot_id"] == "lantern-test-run"
            assert answer["rows"] and answer["evidence_ids"]
            assert answer["sql"] == query + " LIMIT 100"
        assert len(model.calls) == 3
    usage = usage_path.read_text()
    calls = [json.loads(line) for line in usage.splitlines()]
    assert len(calls) == 3 and all(call["event"] == "call" for call in calls)
    assert all(call["input_tokens"] == 1000 and call["output_tokens"] == 100 for call in calls)
    assert all("cost_usd" in call and call["outcome"] == "ok" for call in calls)
    assert "Show CarMax late balances" not in usage and "test-only" not in usage
    assert analyst["Authorization"] not in usage and viewer["Authorization"] not in usage
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert client.get("/memo").status_code == 401
    assert client.get("/memo/export?version=0").status_code == 401
    assert client.get("/memo/export?version=0", headers=viewer).status_code == 409
    assert client.get("/memo", headers=viewer).json()["status"] == "draft"
    assert client.post("/memo", headers=analyst, json={"action": "submit", "version": 0}).status_code == 410
    assert client.post("/memo/reviewers", headers=reviewer, json={"name": "Reviewer"}).status_code == 200
    assert client.post("/memo/reviewers", headers=other_reviewer, json={"name": "Other reviewer"}).status_code == 200
    memo_id = client.post("/memo/items", headers=analyst).json()["id"]
    memo_path = f"/memo/items/{memo_id}"
    export = f"/memo/export?memo_id={memo_id}&version="
    for identity in (session(), viewer, reviewer, other_reviewer, other_analyst):
        assert client.get(memo_path, headers=identity).status_code == 404
    assert change(other_analyst, "save", 0).status_code == 404
    for action in ("save", "submit", "return", "approve"):
        assert change(viewer, action, 0).status_code == 403
        assert change(session(), action, 0).status_code == 403
    assert change(reviewer, "submit", 0).status_code == 403
    assert change(analyst, "approve", 0).status_code == 403
    assert change(analyst, "submit", 0, title="CarMax", text="Insurance", citation_ids=["fake"]).status_code == 422

    trust = client.get("/dashboard/trusts", headers=analyst).json()[0]["trust_id"]
    rows = client.get(f"/dashboard/trusts/{trust}/measures", headers=analyst).json()["measures"]
    cited = next(row for row in rows if row["measure"] == "late_share_report_basis_pct" and row["sources"])
    draft = {"title": "CarMax", "text": "July review", "citation_ids": [cited["evidence_id"]]}
    first = change(analyst, "submit", 0, **draft)
    assert first.status_code == 200
    assert first.json()["status"] == "submitted"
    assert first.json()["revision"] == 1
    assert client.get(memo_path, headers=viewer).status_code == 404
    assert client.get(memo_path, headers=reviewer).status_code == 200
    assert change(other_reviewer, "approve", 1).status_code == 404
    assert change(other_reviewer, "invite", 1, reviewer_ids=["other-reviewer"]).status_code == 404
    assert client.get(export + "1", headers=reviewer).status_code == 409
    assert change(reviewer, "return", 1).status_code == 422
    returned = change(reviewer, "return", 1, note="Specify the basis").json()
    assert returned["status"] == "returned"
    assert returned["history"][-1]["note"] == "Specify the basis"
    assert client.get(export + "2", headers=reviewer).status_code == 409
    draft["text"] = "July review with cited basis"
    assert change(analyst, "submit", 1, **draft).status_code == 409
    assert change(analyst, "submit", 2, **draft).json()["revision"] == 2
    directory, records, months = publication
    next_records = [r.model_copy(update={"run_id": "next-run"}) for r in records]
    pq.write_table(to_table(next_records), directory / "evidence.parquet")
    pq.write_table(pa.Table.from_pylist([{**row, "run_id": "next-run"} for row in months]), directory / "evidence_months.parquet")

    with TestClient(create_app()) as fresh_client:
        assert fresh_client.get("/health").json()["snapshot_id"] == "lantern-next-run"
        old_path = "/dashboard/evidence/" + cited["evidence_id"]
        assert fresh_client.get(old_path, headers=reviewer).json() == cited
        for input_id in cited["input_evidence_ids"]:
            assert fresh_client.get("/dashboard/evidence/" + input_id, headers=reviewer).status_code == 200
        approval = fresh_client.post(memo_path, headers=reviewer, json={"action": "approve", "version": 3})
        assert approval.status_code == 200
        approved = fresh_client.get(memo_path, headers=viewer).json()
        assert approved["status"] == "approved"
        assert approved["text"] == draft["text"]
        assert approved["id"] == memo_id
        assert approved["history"] == [{"revision": 2, "role": "Reviewer", "status": "approved"}]
        assert "owner" not in approved and "reviewers" not in approved
        assert approved["citations"][0]["id"] == draft["citation_ids"][0]
        response = fresh_client.get(export + "4", headers=viewer)
        assert response.status_code == 200
        assert response.headers["content-disposition"] == 'attachment; filename="credit-memo-r2.docx"'
        assert response.headers["cache-control"] == "private, no-store"
        word = Document(BytesIO(response.content))
        assert draft["text"] in {paragraph.text for paragraph in word.paragraphs}
        assert "July review" not in {paragraph.text for paragraph in word.paragraphs}
        assert "Approved revision 2" in {paragraph.text for paragraph in word.paragraphs}
        assert any("Calculated" in paragraph.text and "Reported" in paragraph.text for paragraph in word.paragraphs)
        links = [link.url for paragraph in word.paragraphs for link in paragraph.hyperlinks]
        assert links == [src["url"] for src in cited["sources"]]
        assert fresh_client.get(export + "3", headers=reviewer).status_code == 409

    draft["text"] = "New revision"
    edited = change(analyst, "save", 4, **draft).json()
    assert edited["status"] == "draft"
    assert edited["revision"] == 3
    for identity in (viewer, reviewer, other_analyst, other_reviewer):
        assert client.get(memo_path, headers=identity).status_code == 404
    assert edited["history"][-1]["status"] == "approved"
    assert client.get(export + "4", headers=reviewer).status_code == 404


def test_missing_auth_configuration_fails_closed(publication, monkeypatch):
    for name in ('RTL_AUTH_MODE', 'CLERK_ISSUER', 'CLERK_AUTHORIZED_PARTIES'):
        monkeypatch.delenv(name, raising=False)
    with TestClient(create_app()) as client:
        for path in ('/trusts', '/trusts/1762278/measures', '/evidence/1762278:2022-07:late_count',
                     '/dashboard/trusts', '/dashboard/trusts/1762278/measures',
                     '/dashboard/evidence/unknown', '/dashboard/evidence/unknown/report-preview',
                     '/session', '/memo', '/memo/export?version=0'):
            assert client.get(path).status_code == 503, path
        assert client.get('/health').status_code == 200
        monkeypatch.setenv('CLERK_ISSUER', 'https://example.clerk.accounts.dev')
        monkeypatch.setenv('CLERK_AUTHORIZED_PARTIES', 'https://app.example')
        assert client.get('/trusts').status_code == 401


def test_local_access_requires_explicit_mode_and_no_partial_clerk_settings(publication, monkeypatch):
    with TestClient(create_app()) as client:
        assert client.get('/trusts').status_code == 200
        assert client.get('/dashboard/trusts').status_code == 200
        assert client.get('/memo').status_code == 401
        monkeypatch.setenv('CLERK_ISSUER', 'https://example.clerk.accounts.dev')
        assert client.get('/trusts').status_code == 503
        monkeypatch.delenv('CLERK_ISSUER')
        monkeypatch.setenv('CLERK_AUTHORIZED_PARTIES', 'https://app.example')
        assert client.get('/trusts').status_code == 503
