import json
from datetime import datetime, timedelta, timezone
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

    def times():
        state = json.loads(path.read_text())
        return state.get("confirmed_at"), state["checked_at"]

    assert filing_watch.main() == 0
    path = tmp_path / "watch.json"
    assert '"events": []' in path.read_text()
    confirmed, checked = times()
    assert confirmed == checked
    (tmp_path / "reload-api").unlink()
    assert filing_watch.main() == 0
    assert not (tmp_path / "reload-api").exists()
    confirmed, checked = times()
    assert confirmed == checked
    feed += [amendment, other]
    assert filing_watch.main() == 0
    assert not (tmp_path / "reload-api").exists()
    # A failed publication must not count as a confirmed check.
    assert times()[0] == confirmed
    assert filing_watch.main() == 0
    assert (tmp_path / "reload-api").exists()
    confirmed, checked = times()
    assert confirmed == checked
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
    app.state.snapshot = SimpleNamespace(snapshot_id="old", records={}, checked_at=datetime.now(timezone.utc))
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


def test_poll_reports_freshness_from_the_last_clean_check_only(tmp_path, monkeypatch):
    monkeypatch.setenv("RTL_EDGAR_WATCH_DIR", str(tmp_path))
    (tmp_path / "enabled").touch()
    now = datetime.now(timezone.utc)
    app = FastAPI()
    app.include_router(filings.router)
    app.state.trusts = {}
    app.state.snapshot = SimpleNamespace(snapshot_id="A", records={}, checked_at=now - timedelta(hours=30))
    app.dependency_overrides[require_session] = lambda: {"role": "viewer"}

    def poll(**state):
        filing_watch.save(tmp_path / "watch.json", {"events": [], "pending": False, "errors": [], **state})
        return client.get("/filings/updates").json()

    with TestClient(app) as client:
        assert client.get("/filings/updates").json()["freshness"] == {"status": "stale", "sec_confirmed_at": None}
        # A newer failed attempt is not a check, so 30-hour-old evidence stays stale.
        old = (now - timedelta(hours=26)).isoformat()
        failed = poll(checked_at=now.isoformat(), errors=["123: SEC timeout"], confirmed_at=old)
        assert failed["check_failed"] and failed["freshness"] == {"status": "stale", "sec_confirmed_at": old}
        recent = (now - timedelta(minutes=15)).isoformat()
        clean = poll(checked_at=recent, confirmed_at=recent)
        assert clean["snapshot_id"] == "A" and clean["freshness"] == {"status": "fresh", "sec_confirmed_at": recent}


def test_partial_scan_processes_new_filings_and_retries_without_partial_publication(tmp_path, monkeypatch):
    trusts = [str(i) for i in range(12)]
    monkeypatch.setenv("RTL_EDGAR_WATCH_DIR", str(tmp_path))
    monkeypatch.setattr(filing_watch.run, "COHORT", tmp_path)
    monkeypatch.setattr(filing_watch.run, "_cohort", lambda: SimpleNamespace(cik=SimpleNamespace(tolist=lambda: trusts)))
    path = tmp_path / "watch.json"
    filing_watch.save(path, {"seen": {cik: [] for cik in trusts}, "events": [], "pending": False})

    def scan(cik):
        if cik == "11":
            raise TimeoutError("SEC timeout")
        return submissions(("amendment", "10-D/A")) if cik == "0" else submissions()

    monkeypatch.setattr(filing_watch.edgar, "submissions", scan)
    calls = []
    results = iter([1, 0])

    def daily(args):
        calls.append(args)
        return next(results)

    monkeypatch.setattr(filing_watch.run, "main", daily)
    assert filing_watch.main() == 0
    assert calls == [["daily"]]
    state = json.loads(path.read_text())
    assert state["pending"] and "confirmed_at" not in state
    assert not (tmp_path / "reload-api").exists()
    # On retry the full daily validation succeeds despite the earlier scan failure.
    assert filing_watch.main() == 0
    assert (tmp_path / "reload-api").exists()
    state = json.loads(path.read_text())
    assert not state["pending"] and len(state["events"]) == 1
    assert state["seen"]["11"] == [] and state["errors"] == ["11: SEC timeout"]
    # The successful daily run rechecked every trust, so this cycle counts as confirmed.
    assert state["confirmed_at"] == state["checked_at"]
    confirmed = state["confirmed_at"]
    assert filing_watch.main() == 0
    assert calls == [["daily"], ["daily"]]
    # A scan with a failed trust and no daily run leaves the last confirmed check unchanged.
    assert json.loads(path.read_text())["confirmed_at"] == confirmed

def test_alerts_on_third_failed_cycle_once_and_rearms_after_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("RTL_EDGAR_WATCH_DIR", str(tmp_path))
    monkeypatch.setattr(filing_watch.run, "COHORT", tmp_path)
    monkeypatch.setattr(filing_watch.run, "_cohort", lambda: SimpleNamespace(
        cik=SimpleNamespace(tolist=lambda: ["123"]),
    ))
    path = tmp_path / "watch.json"
    filing_watch.save(path, {"seen": {"123": []}, "events": [], "pending": False})
    healthy = False

    def scan(cik):
        if not healthy:
            raise TimeoutError("SEC timeout")
        return submissions()

    monkeypatch.setattr(filing_watch.edgar, "submissions", scan)
    assert [filing_watch.main() for _ in range(4)] == [0, 0, 1, 0]
    state = json.loads(path.read_text())
    assert state["consecutive_failures"] == 4 and "confirmed_at" not in state
    healthy = True
    assert filing_watch.main() == 0
    state = json.loads(path.read_text())
    assert state["consecutive_failures"] == 0 and state["confirmed_at"] == state["checked_at"]
    healthy = False
    assert [filing_watch.main() for _ in range(3)] == [0, 0, 1]
