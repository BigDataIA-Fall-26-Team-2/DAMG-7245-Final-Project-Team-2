from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import filings
from api.auth import require_session
from pipeline import filing_watch


def submissions(*rows):
    return {"filings": {"recent": {
        "accessionNumber": [accession for accession, _ in rows],
        "form": [form for _, form in rows],
    }}}


def test_baseline_delta_and_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("RTL_EDGAR_WATCH_DIR", str(tmp_path))
    cohort = tmp_path / "cohort.csv"
    cohort.touch()
    monkeypatch.setattr(filing_watch.run, "COHORT", cohort)
    monkeypatch.setattr(filing_watch.run, "_cohort", lambda: SimpleNamespace(cik=SimpleNamespace(tolist=lambda: ["123"])))
    baseline = ("0000000123-26-000001", "10-D")
    amendment = ("0000000123-26-000002", "10-D/A")
    other = ("0000000123-26-000003", "8-K")
    feed = [baseline]
    monkeypatch.setattr(filing_watch.edgar, "submissions", lambda cik: submissions(*feed))
    results = iter([0, 1, 0])
    monkeypatch.setattr(filing_watch.run, "main", lambda args: next(results))

    assert filing_watch.main() == 0
    path = tmp_path / "watch.json"
    assert '"events": []' in path.read_text()
    (tmp_path / "reload-api").unlink()
    assert filing_watch.main() == 0
    assert not (tmp_path / "reload-api").exists()
    feed += [amendment, other]
    assert filing_watch.main() == 1
    assert not (tmp_path / "reload-api").exists()
    assert filing_watch.main() == 0
    assert (tmp_path / "reload-api").exists()
    assert path.read_text().count('"form": "10-D/A"') == 1
    assert "8-K" not in path.read_text()


def test_readiness_uses_active_snapshot_and_only_analyst_can_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("RTL_EDGAR_WATCH_DIR", str(tmp_path))
    (tmp_path / "enabled").touch()
    event = {"trust_id": "123", "accession": "new", "form": "10-D", "detected_at": "2026-12-17"}
    filing_watch.save(tmp_path / "watch.json", {
        "events": [event], "checked_at": "2026-12-17", "pending": True, "errors": [],
    })

    app = FastAPI()
    app.include_router(filings.router)
    app.state.trusts = {"123": SimpleNamespace(name="Example Trust")}
    app.state.snapshot = SimpleNamespace(snapshot_id="old", records={})
    app.dependency_overrides[require_session] = lambda: {"role": "viewer"}
    with TestClient(app) as client:
        assert client.get("/filings/updates").json()["events"][0]["period"] is None
        assert client.post("/filings/check").status_code == 403
        app.state.snapshot.records["evidence"] = SimpleNamespace(
            cik="123", report_accession="new", loan_accession=None, report_month="2026-11",
        )
        assert client.get("/filings/updates").json()["events"][0]["period"] == "2026-11"
        app.dependency_overrides[require_session] = lambda: {"role": "analyst"}
        assert client.post("/filings/check").status_code == 202
        assert client.post("/filings/check").status_code == 202
        assert (tmp_path / "check-requested").is_file()
