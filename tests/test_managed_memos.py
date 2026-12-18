import json
from contextlib import closing
from io import BytesIO

import pyarrow.parquet as pq
from docx import Document
from fastapi import Request
from fastapi.testclient import TestClient

from api.auth import require_session
from api.main import create_app
from api.memos import EMPTY, connect
from contracts.evidence import to_table
from test_evidence_api import publication


def test_managed_review_lifecycle(publication, monkeypatch, tmp_path):
    monkeypatch.setenv("RTL_MEMO_DB", str(tmp_path / "memo.sqlite"))
    directory, records, _ = publication
    records = [record.model_copy(update={
        "report_url": f"https://www.sec.gov/Archives/edgar/data/{record.cik}/000176227822000043/report.htm",
        "loan_url": f"https://www.sec.gov/Archives/edgar/data/{record.cik}/000176227822000042/loans.xml",
    }) for record in records]
    pq.write_table(to_table(records), directory / "evidence.parquet")
    app = create_app()
    roles = {"owner": "analyst", "a": "reviewer", "b": "reviewer", "c": "reviewer", "viewer": "viewer"}

    def session(request: Request):
        user = request.headers["X-Test-User"]
        return {"user_id": user, "role": roles[user]}

    app.dependency_overrides[require_session] = session

    with TestClient(app) as client:
        def headers(user):
            return {"X-Test-User": user}

        def post(user, path, **body):
            return client.post(path, headers=headers(user), json=body)

        def get(user, path):
            return client.get(path, headers=headers(user))

        with closing(connect()) as db, db:
            legacy = {**EMPTY, "title": "Legacy draft", "text": "Unapproved legacy content"}
            db.execute("INSERT INTO credit_memo VALUES (1, ?)", (json.dumps(legacy),))
        for user in ("owner", "a", "viewer"):
            assert get(user, "/memo").json() == EMPTY
            assert post(user, "/memo", action="save", version=0).status_code == 410
        for user in ("a", "b", "c"):
            assert post(user, "/memo/reviewers", name=f"Reviewer {user}").status_code == 200
        assert len(get("owner", "/memo/reviewers").json()) == 3
        trust = get("owner", "/dashboard/trusts").json()[0]["trust_id"]
        rows = get("owner", f"/dashboard/trusts/{trust}/measures").json()["measures"]
        evidence = next(row for row in rows if row["sources"])
        first = post("owner", "/memo/items").json()
        path = f'/memo/items/{first["id"]}'
        draft = dict(title="First memo", text="Monthly review", citation_ids=[evidence["evidence_id"]])

        def change(user, action, memo, **body):
            response = post(user, path, action=action, version=memo["version"], **body)
            assert response.status_code == 200, response.text
            return response.json()

        submitted = change("owner", "submit", first, **draft, reviewer_ids=["a", "b"], approval_rule="all")
        assert get("c", path).status_code == 404
        assert post("c", path, action="approve", version=submitted["version"]).status_code == 404
        invited = change("a", "invite", submitted, reviewer_ids=["c"])
        assert any("Invited" in row["message"] for row in get("c", "/memo/notifications").json())
        partial = change("a", "approve", invited)
        assert partial["status"] == "submitted"
        assert post("a", path, action="approve", version=partial["version"]).status_code == 409
        export = f'/memo/export?memo_id={first["id"]}&version='
        assert get("owner", export + str(partial["version"])).status_code == 409
        partial = change("b", "approve", partial)
        assert partial["status"] == "submitted"
        approved = change("c", "approve", partial)
        assert approved["status"] == "approved"
        file = get("owner", export + str(approved["version"]))
        assert file.status_code == 200
        doc = Document(BytesIO(file.content))
        assert any("First memo" in text.text for text in doc.paragraphs)
        assert any(rel.is_external and "sec.gov" in rel.target_ref for rel in doc.part.rels.values())

        second = post("owner", "/memo/items").json()
        path = f'/memo/items/{second["id"]}'
        draft["title"] = "Second memo"
        submitted = change("owner", "submit", second, **draft, reviewer_ids=["a"], approval_rule="any")
        withdrawn = change("owner", "withdraw", submitted)
        assert withdrawn["status"] == "withdrawn"
        assert post("a", path, action="approve", version=withdrawn["version"]).status_code == 409
        again = change("owner", "submit", withdrawn, **draft, reviewer_ids=["a", "b"], approval_rule="any")
        returned = change("b", "return", again, note="Check the denominator")
        assert returned["status"] == "returned"
        final = change("owner", "submit", returned, **draft, reviewer_ids=["a", "b"], approval_rule="any")
        assert final["revision"] > again["revision"]
        assert change("a", "approve", final)["status"] == "approved"
        inbox = get("owner", "/memo/notifications").json()
        note = next(row for row in inbox if "Check the denominator" in row["message"])
        read_path = f'/memo/notifications/{note["id"]}/read'
        post("a", read_path)
        assert not next(row for row in get("owner", "/memo/notifications").json() if row["id"] == note["id"])["seen"]
        post("owner", read_path)
        assert next(row for row in get("owner", "/memo/notifications").json() if row["id"] == note["id"])["seen"]
        assert len(get("owner", "/memo/items").json()) == 2
        assert len(get("viewer", "/memo/items").json()) == 2
        with closing(connect()) as db, db:
            legacy = approved
            db.execute("UPDATE credit_memo SET snapshot = ? WHERE id = 1", (json.dumps(legacy),))
        public_legacy = get("viewer", "/memo").json()
        assert public_legacy["title"] == "First memo"
        assert len(public_legacy["history"]) == 1
        assert get("viewer", f'/memo/export?version={legacy["version"]}').status_code == 200


def test_reviewer_comment_keeps_review_open(publication, monkeypatch, tmp_path):
    monkeypatch.setenv("RTL_MEMO_DB", str(tmp_path / "memo.sqlite"))
    app = create_app()
    roles = {"owner": "analyst", "a": "reviewer", "c": "reviewer"}

    def session(request: Request):
        user = request.headers["X-Test-User"]
        return {"user_id": user, "role": roles[user]}

    app.dependency_overrides[require_session] = session

    with TestClient(app) as client:
        def post(user, path, **body):
            return client.post(path, headers={"X-Test-User": user}, json=body)

        for user in ("a", "c"):
            assert post(user, "/memo/reviewers", name=f"Reviewer {user}").status_code == 200
        trust = client.get("/dashboard/trusts", headers={"X-Test-User": "owner"}).json()[0]["trust_id"]
        rows = client.get(f"/dashboard/trusts/{trust}/measures", headers={"X-Test-User": "owner"}).json()["measures"]
        memo = post("owner", "/memo/items").json()
        path = f'/memo/items/{memo["id"]}'
        submitted = post("owner", path, action="submit", version=memo["version"], title="Memo", text="Text",
                         citation_ids=[rows[0]["evidence_id"]], reviewer_ids=["a"], approval_rule="any").json()

        assert post("a", path, action="comment", version=submitted["version"], note="").status_code == 422
        assert post("c", path, action="comment", version=submitted["version"], note="Hi").status_code == 404
        assert post("owner", path, action="comment", version=submitted["version"], note="Hi").status_code == 403
        commented = post("a", path, action="comment", version=submitted["version"], note="Name the month").json()
        assert commented["status"] == "submitted"
        assert commented["approvals"] == []
        assert commented["version"] == submitted["version"]
        assert commented["history"][-1]["action"] == "comment"
        assert commented["history"][-1]["note"] == "Name the month"
        inbox = client.get("/memo/notifications", headers={"X-Test-User": "owner"}).json()
        assert any("Reviewer comment: Name the month" in row["message"] for row in inbox)
        # The analyst's copy is still current, so withdrawing works without a reload.
        withdrawn = post("owner", path, action="withdraw", version=submitted["version"])
        assert withdrawn.status_code == 200, withdrawn.text
        assert post("a", path, action="comment", version=withdrawn.json()["version"], note="Late").status_code == 409
