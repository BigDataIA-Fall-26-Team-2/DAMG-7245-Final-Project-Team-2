"""Tests for the daily run (pipeline/run.py step_daily) and for the download step on a new machine.

Nothing here asks SEC or converts a file: SEC's list of filings, the plans, the downloads, the conversion
(pipeline.rebuild.run) and the evidence step (pipeline.evidence.run) are replaced, and every folder is a temporary one.
Run:  .conda-env/python.exe -m pytest -q tests/test_daily.py
"""
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from pipeline import config, discover, edgar, evidence, ingest, rebuild
from pipeline import run as R

A, B = "1762278", "1763799"
EVIDENCE = {"run_id": "r", "months": 3, "passed months": 2, "failed months": 1, "held months": 0,
            "no_comparable_evidence months": 0, "failed": ["x"]}


def acc(cik, n):
    return f"{int(cik):010d}-22-{n:06d}"


def url(cik, a, name):
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{a.replace('-', '')}/{name}"


def sec_list(accessions):
    """A trust's list of filings as discover._filings returns it; the 8-K is not a report or loan filing."""
    rows = [("10-D", a, "2022-08-15", "2022-07-31", "d.htm") for a in accessions]
    return pd.DataFrame(rows + [("8-K", "0000000000-22-999999", "2022-08-01", "", "k.htm")],
                        columns=["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument"])


def plan(cik, accessions):
    """One month per 10-D, each with a report and a loan file in that filing."""
    return [{"cik": cik, "trust": "Trust", "seq": i + 1, "period": f"2022-{i + 1:02d}", "tend_accession": a,
             "cert_url": url(cik, a, "ex99.htm"), "loan_url": url(cik, a, "ex102.xml")} for i, a in enumerate(accessions)]


@pytest.fixture
def day(tmp_path, monkeypatch):
    """Two trusts with one month each, already downloaded and planned (like our laptop), and a fake SEC."""
    for name in ("STATE", "RAW", "CURATED"):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(config, name, tmp_path / name)
    monkeypatch.setattr(ingest, "MANIFEST", tmp_path / "STATE" / "manifest.jsonl")
    monkeypatch.setattr(R, "_cohort", lambda: pd.DataFrame({"cik": [A, B]}))
    sec = {A: [acc(A, 1)], B: [acc(B, 1)]}
    s = SimpleNamespace(sec=sec, planned=[], broken=set(), unreadable=set(), sec_down=set(), evidence=[], rebuilds=[],
                        checks={"status_counts": {}})
    for cik, accs in sec.items():
        discover.save_plan(cik, plan(cik, accs))
        cert = config.RAW / cik / accs[0] / "ex991.htm"
        cert.parent.mkdir(parents=True)
        cert.write_text("report")
        ingest._manifest({"cik": cik, "seq": 1, "kind": "ex102", "url": url(cik, accs[0], "ex102.xml"), "bytes": 1,
                          "sha256": "s"})

    def filings(cik):
        if cik in s.sec_down:
            raise RuntimeError("failed after 6 tries")
        return "Trust", sec_list(sec[cik])

    def plan_trust(cik):
        s.planned.append(cik)
        rows = plan(cik, sec[cik])
        return [dict(r, cert_url=None, loan_url=None, error="index: 504") if cik in s.unreadable and r["seq"] == len(rows)
                else r for r in rows]

    def download(u, dest):
        if u in s.broken:
            raise RuntimeError("download failed after 5 tries")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("report")
        return 6, "sha-report"

    def fetch(m, lay, expect_sha=True):
        if m["url"] in s.broken:
            raise RuntimeError("download failed after 5 tries")
        return {"bytes": 10, "sha256": "sha-" + m["loan_accession"]}

    monkeypatch.setattr(discover, "_filings", filings)
    monkeypatch.setattr(discover, "plan_trust", plan_trust)
    monkeypatch.setattr(edgar, "download", download)
    monkeypatch.setattr(rebuild, "fetch", fetch)
    monkeypatch.setattr(rebuild, "run", lambda: s.rebuilds.append(1) or s.checks)
    monkeypatch.setattr(evidence, "run", lambda *a, **k: s.evidence.append((a, k)) or EVIDENCE)
    return s


def runs():
    return [json.loads(x) for x in (config.STATE / "daily" / "runs.jsonl").read_text().splitlines()]


def loan_lines():
    return [r for r in map(json.loads, (config.STATE / "manifest.jsonl").read_text().splitlines()) if r["kind"] == "ex102"]


def test_first_run_plans_every_trust_then_only_a_trust_with_a_new_filing(day):
    first = R.step_daily()
    assert first["ok"] and day.planned == [A, B] and first["plan_changes"] == 0
    assert (first["reports_downloaded"], first["loan_files_downloaded"]) == (0, 0)
    assert json.loads((config.STATE / "daily" / "seen_filings.json").read_text()) == {A: [acc(A, 1)], B: [acc(B, 1)]}

    second = R.step_daily()                                  # nothing new on SEC: no plan, no download
    assert second["ok"] and day.planned == [A, B] and second["trusts_planned_again"] == []
    assert (second["reports_downloaded"], second["loan_files_downloaded"]) == (0, 0)

    day.sec[B].append(acc(B, 2))                             # B files its next month
    third = R.step_daily()
    assert third["ok"] and day.planned == [A, B, B] and third["trusts_planned_again"] == [B]
    assert (third["filings_not_seen_before"], third["plan_changes"]) == (1, 2)       # the month's report and loan file
    assert (third["reports_downloaded"], third["loan_files_downloaded"]) == (1, 1)
    assert (config.RAW / B / acc(B, 2) / "ex991.htm").exists()
    assert [(r["cik"], r["seq"]) for r in loan_lines()] == [(A, 1), (B, 1), (B, 2)]
    assert len(runs()) == 3


def test_evidence_is_checked_again_for_every_month_each_run(day):
    rec = R.step_daily()
    assert day.evidence == [((), {})]                        # no month selection: one run_id for every row
    assert rec["evidence"] == {"months": 3, "passed months": 2, "failed months": 1, "held months": 0,
                               "no_comparable_evidence months": 0}
    assert rec["ok"]                                         # a month that does not match its report is a result


def test_a_month_sec_could_not_show_is_planned_again_on_the_next_run(day):
    day.sec[A].append(acc(A, 2))
    day.unreadable.add(A)
    first = R.step_daily()
    assert not first["ok"] and any(p.startswith(f"{A}: SEC could not show months [2]") for p in first["problems"])
    assert A not in json.loads((config.STATE / "daily" / "seen_filings.json").read_text())
    assert first["loan_files_downloaded"] == 0              # the unreadable month has no files to download yet

    day.unreadable.clear()
    second = R.step_daily()
    assert second["ok"] and second["trusts_planned_again"] == [A] and second["loan_files_downloaded"] == 1


def test_a_failed_download_is_reported_the_rest_go_on_and_the_next_run_tries_again(day):
    day.sec[A].append(acc(A, 2))
    day.sec[B].append(acc(B, 2))
    day.broken.add(url(A, acc(A, 2), "ex102.xml"))
    first = R.step_daily()
    assert not first["ok"] and (first["reports_downloaded"], first["loan_files_downloaded"]) == (2, 1)
    assert first["problems"] == [f"{A} seq 002: loan file not downloaded (download failed after 5 tries)"]
    assert [(r["cik"], r["seq"]) for r in loan_lines()] == [(A, 1), (B, 1), (B, 2)]

    day.broken.clear()                                       # SEC lists nothing new, but the file is still missing
    second = R.step_daily()
    assert second["ok"] and second["trusts_planned_again"] == [] and second["loan_files_downloaded"] == 1
    assert [(r["cik"], r["seq"]) for r in loan_lines()] == [(A, 1), (B, 1), (B, 2), (A, 2)]


def test_sec_list_not_readable_for_one_trust_does_not_stop_the_others(day):
    R.step_daily()
    day.sec_down.add(A)
    day.sec[B].append(acc(B, 2))
    rec = R.step_daily()
    assert not rec["ok"] and rec["trusts_planned_again"] == [B] and rec["loan_files_downloaded"] == 1
    assert rec["problems"] == [f"{A}: SEC's list of filings could not be read now (failed after 6 tries)"]


def test_sec_down_for_every_trust_keeps_the_last_results_and_their_check_time(day):
    R.step_daily()
    report = config.RAW / A / acc(A, 1) / "ex991.htm"
    report.unlink()                                          # a missing file that a normal run would download again
    day.sec_down.update({A, B})
    rec = R.step_daily()
    assert not rec["ok"] and len(day.rebuilds) == 1 and len(day.evidence) == 1      # no convert, no new check time
    assert "reports_downloaded" not in rec and not report.exists()
    assert len(rec["problems"]) == 3 and rec["problems"][-1].startswith("SEC could not be reached for any trust")


def test_a_loan_file_that_fails_its_check_is_a_problem(day):
    day.checks = {"status_counts": {"PASS": 1, "FAIL": 1}}
    rec = R.step_daily()
    assert not rec["ok"] and rec["loan_file_checks"] == {"PASS": 1, "FAIL": 1}
    assert rec["problems"][0].startswith("loan files not converted or not passing the check: {'FAIL': 1}")


def test_a_new_machine_without_a_manifest_downloads_instead_of_crashing(day):
    (config.STATE / "manifest.jsonl").unlink()
    assert rebuild.plan() == []
    reports, loans, failed = R.step_refresh()
    assert (reports, loans, failed) == (0, 2, [])            # both reports are on disk already; both loan files are new
    assert [(r["cik"], r["seq"]) for r in loan_lines()] == [(A, 1), (B, 1)]
