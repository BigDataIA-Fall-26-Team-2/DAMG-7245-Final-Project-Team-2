"""Tests for matching each month's files by the month SEC says they cover, using corrected reports, and replacing a
month's loan file while keeping the old one (pipeline/discover.py, pipeline/rebuild.py, pipeline/run.py).

The filings below are the real ones behind the mistakes found on 12 Dec 2026:
  - Ally 2019-1 filed two ABS-EE on 27 Mar 2019; by filing date alone the plan took the January file for the February
    report. SEC's reportDate tells them apart.
  - AmeriCredit 2019-3 filed its October 2023 ABS-EE on 17 Nov 2023, more than 10 days after its 10-D, so the old
    "same day or up to 10 days earlier" rule found no loan file at all.
  - Ally 2019-1 corrected its February 2019 report (10-D/A, 1 Apr 2019) with a new Ex. 99.1.
Run:  .conda-env/python.exe -m pytest -q tests
"""
import json

import pandas as pd
import pytest

from pipeline import config, discover, edgar, rebuild
from pipeline import run as R


def filings(*rows):
    return pd.DataFrame(rows, columns=["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument"])


ALLY = filings(
    ("ABS-EE", "0001477336-19-000005", "2019-01-30", "2018-12-31", "formabseeaart191.htm"),
    ("ABS-EE", "0001763799-19-000016", "2019-03-27", "2019-01-31", "formabseeaart191jan2019.htm"),
    ("ABS-EE", "0001763799-19-000017", "2019-03-27", "2019-02-28", "formabseeaart191feb2019.htm"),
    ("10-D", "0001763799-19-000019", "2019-03-27", "2019-02-28", "aart2019-1_formx10xdxfebru.htm"),
    ("ABS-EE/A", "0001763799-19-000022", "2019-03-29", "2019-01-31", "formabseeaart191jan2019absee.htm"),
    ("10-D/A", "0001763799-19-000026", "2019-04-01", "2019-02-28", "aart2019-1_formx10xdaxfebx.htm"),
    ("ABS-EE", "0001763799-19-000029", "2019-04-26", "2019-03-31", "formabseeaart191mar2019.htm"),
    ("10-D", "0001763799-19-000031", "2019-04-26", "2019-03-31", "aart2019-1_formx10xdxmarch.htm"),
)


def test_loan_file_is_the_one_sec_lists_for_the_month():
    assert discover.loan_filing_for(ALLY, "2019-02").accessionNumber == "0001763799-19-000017"     # not ...16 (Jan)
    assert discover.loan_filing_for(ALLY, "2019-03").accessionNumber == "0001763799-19-000029"


def test_a_corrected_loan_file_replaces_its_original():
    assert discover.loan_filing_for(ALLY, "2019-01").accessionNumber == "0001763799-19-000022"     # ABS-EE/A


def test_no_loan_file_for_the_month_is_none():
    assert discover.loan_filing_for(ALLY, "2019-04") is None


def test_a_loan_file_filed_weeks_after_the_report_is_still_found():
    amcar = filings(("10-D", "0001784564-23-000035", "2023-11-03", "2023-10-31", "d.htm"),
                    ("ABS-EE", "0001784564-23-000036", "2023-11-17", "2023-10-31", "a.htm"))
    assert discover.loan_filing_for(amcar, "2023-10").accessionNumber == "0001784564-23-000036"


def test_corrected_reports_for_the_month():
    assert [r.accessionNumber for r in discover.corrected_reports_for(ALLY, "2019-02")] == ["0001763799-19-000026"]
    assert discover.corrected_reports_for(ALLY, "2019-03") == []


def index(*names):
    return {"directory": {"item": [{"name": n} for n in names]}}


INDEXES = {
    "0001763799-19-000019": index("aart2019-1_formx10xdxfebru.htm", "aart2019-1_exx99xfebruaryx.htm"),
    "0001763799-19-000026": index("aart2019-1_formx10xdaxfebx.htm", "aart2019-1_exx99xfebruaryx.htm"),
    "0001763799-19-000017": index("formabseeaart191feb2019.htm", "ex102feb2019aart20191_1.xml", "ex103aartb24.xml"),
    "0001763799-19-000031": index("aart2019-1_formx10xdxmarch.htm", "aart2019-1_exx99xmarchx2019.htm"),
    "0001763799-19-000029": index("formabseeaart191mar2019.htm", "ex102mar2019aart20191_1.xml"),
}


@pytest.fixture
def fake_sec(monkeypatch):
    def setup(f, indexes):
        monkeypatch.setattr(discover, "_filings", lambda cik: ("Ally Auto Receivables Trust 2019-1", f))
        monkeypatch.setattr(edgar, "filing_index", lambda cik, acc: indexes[acc])
    return setup


def test_plan_uses_the_corrected_report_and_the_right_month_loan_file(fake_sec):
    fake_sec(ALLY, INDEXES)
    feb, mar = discover.plan_trust("1763799")
    assert (feb["period"], feb["report_from"], feb["amended"]) == ("2019-02", "10-D/A", True)
    assert feb["tend_accession"] == "0001763799-19-000026" and feb["original_tend_accession"] == "0001763799-19-000019"
    assert feb["cert_url"].endswith("/000176379919000026/aart2019-1_exx99xfebruaryx.htm")
    assert feb["filed"] == "2019-04-01"
    assert feb["loan_accession"] == "0001763799-19-000017" and feb["loan_rule"] == "ABS-EE for the same month"
    assert feb["loan_url"].endswith("/000176379919000017/ex102feb2019aart20191_1.xml")
    assert (mar["report_from"], mar["original_tend_accession"], mar["loan_accession"]) == \
        ("10-D", None, "0001763799-19-000029")


def test_a_correction_without_a_report_keeps_the_original(fake_sec):
    fake_sec(ALLY, {**INDEXES, "0001763799-19-000026": index("aart2019-1_formx10xdaxfebx.htm")})
    feb = discover.plan_trust("1763799")[0]
    assert (feb["report_from"], feb["tend_accession"], feb["amended"]) == ("10-D", "0001763799-19-000019", True)


# One month with two corrections (PR #43 review): the later one replaces only the cover page.
TWO_FIXES = filings(("10-D", "0000000001-22-000010", "2022-08-10", "2022-07-31", "d10d.htm"),
                    ("10-D/A", "0000000001-22-000012", "2022-08-12", "2022-07-31", "d10da.htm"),
                    ("10-D/A", "0000000001-22-000014", "2022-08-14", "2022-07-31", "cover.htm"))
TWO_FIX_INDEXES = {"0000000001-22-000010": index("d10d.htm", "ex99.htm"),
                   "0000000001-22-000012": index("d10da.htm", "ex99.htm"),
                   "0000000001-22-000014": index("cover.htm")}


def test_a_later_correction_without_a_report_does_not_undo_an_earlier_one(fake_sec):
    fake_sec(TWO_FIXES, TWO_FIX_INDEXES)
    (jul,) = discover.plan_trust("1")
    assert (jul["report_from"], jul["tend_accession"], jul["original_tend_accession"], jul["filed"]) == \
        ("10-D/A", "0000000001-22-000012", "0000000001-22-000010", "2022-08-12")
    assert jul["cert_url"] == "https://www.sec.gov/Archives/edgar/data/1/000000000122000012/ex99.htm"


def test_an_unreadable_later_correction_is_an_error_not_skipped(monkeypatch):
    def index_of(cik, acc):
        if acc == "0000000001-22-000014":
            raise RuntimeError("failed after 3 tries")
        return TWO_FIX_INDEXES[acc]
    monkeypatch.setattr(discover, "_filings", lambda cik: ("Trust", TWO_FIXES))
    monkeypatch.setattr(edgar, "filing_index", index_of)
    (jul,) = discover.plan_trust("1")
    assert jul["error"].startswith("index:") and jul["cert_url"] is None


def test_loan_file_attached_to_the_10d_is_used_first(fake_sec):
    f = filings(("10-D", "0001", "2019-03-15", "2019-02-28", "d.htm"), ("ABS-EE", "0002", "2019-03-15", "2019-02-28", "a"))
    fake_sec(f, {"0001": index("d.htm", "dex991.htm", "dex102.xml")})
    row = discover.plan_trust("1")[0]
    assert (row["loan_accession"], row["loan_rule"]) == ("0001", "attached to the 10-D")


def test_month_without_a_loan_file_says_so(fake_sec):
    f = filings(("10-D", "0001", "2019-03-15", "2019-02-28", "d.htm"))
    fake_sec(f, {"0001": index("d.htm", "dex991.htm")})
    row = discover.plan_trust("1")[0]
    assert row["loan_url"] is None and row["loan_rule"] == "SEC lists no loan file for this month"


@pytest.mark.parametrize("broken", ["0001763799-19-000017", "0001763799-19-000026"])   # the ABS-EE, the 10-D/A
def test_an_index_sec_cannot_serve_now_is_an_error_not_a_missing_file(monkeypatch, broken):
    """13 Dec 2026: SEC answered 502/504 for some indexes during a replan; the month must not lose its files."""
    def index_of(cik, acc):
        if acc == broken:
            raise RuntimeError("failed after 3 tries")
        return INDEXES[acc]
    monkeypatch.setattr(discover, "_filings", lambda cik: ("Ally Auto Receivables Trust 2019-1", ALLY))
    monkeypatch.setattr(edgar, "filing_index", index_of)
    feb, mar = discover.plan_trust("1763799")
    assert feb["error"].startswith("index:") and feb["loan_url"] is None and "loan_rule" not in feb
    assert mar.get("error") is None and mar["loan_accession"] == "0001763799-19-000029"


def test_replan_keeps_the_old_row_of_a_month_sec_could_not_serve(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE", tmp_path)
    monkeypatch.setattr(R, "_cohort", lambda: pd.DataFrame({"cik": ["1763799"]}))
    old = [{"seq": 1, "period": "2019-02", "cert_url": "r1", "loan_url": JAN},
           {"seq": 2, "period": "2019-03", "cert_url": "r2", "loan_url": "l2"}]
    discover.save_plan("1763799", old)
    monkeypatch.setattr(discover, "plan_trust", lambda cik: [
        {"seq": 1, "period": "2019-02", "cert_url": None, "loan_url": None, "error": "index: 504"},
        {"seq": 2, "period": "2019-03", "cert_url": "r2", "loan_url": "l2b", "loan_rule": "ABS-EE for the same month"}])
    out = R.step_replan()
    assert discover.load_plan("1763799")[0] == old[0]                               # kept, not emptied
    assert list(zip(out.seq, out.what)) == [(2, "loan file")]
    assert json.loads(next((tmp_path / "plans_before_replan").glob("*/plan_full_1763799.json")).read_text()) == old


HTML_INDEX = ('<a href="/Archives/edgar/data/1383094/000095013119001417/d746391dex991.htm">'
              '<a href="/Archives/edgar/data/1383094/000095013119001417/sdart191ex102.xml">'
              '<a href="/cgi-bin/browse-edgar?CIK=0001765910&amp;action=getcompany">')


def test_html_index_lists_files_under_the_depositors_folder(monkeypatch):
    """Santander 2019-1's 10-D (CIK 1765910) links its files under the depositor's folder, CIK 1383094."""
    def get_bytes(url, retries=6):
        if url.endswith("index.json"):
            raise RuntimeError("504")
        return HTML_INDEX.encode()
    monkeypatch.setattr(edgar, "get_bytes", get_bytes)
    got = edgar.filing_index("1765910", "0000950131-19-001417")
    assert [i["name"] for i in got["directory"]["item"]] == ["d746391dex991.htm", "sdart191ex102.xml"]


def test_html_index_with_no_files_is_an_error(monkeypatch):
    monkeypatch.setattr(edgar, "get_bytes", lambda url, retries=6: (_ for _ in ()).throw(RuntimeError("504"))
                        if url.endswith("index.json") else b"<html>busy</html>")
    with pytest.raises(RuntimeError, match="lists no files"):
        edgar.filing_index("1765910", "0000950131-19-001417")


# ---------------------------------------------------------------- replacing a month's loan file, keeping history


def manifest(tmp_path, monkeypatch, *lines):
    monkeypatch.setattr(config, "STATE", tmp_path)
    (tmp_path / "manifest.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


JAN = "https://www.sec.gov/Archives/edgar/data/1763799/000176379919000016/ex102jan2019aart20191_1.xml"
FEB = "https://www.sec.gov/Archives/edgar/data/1763799/000176379919000017/ex102feb2019aart20191_1.xml"


def ex102(url, sha="s", **extra):
    return {"cik": "1763799", "seq": 1, "kind": "ex102", "url": url, "bytes": 1, "sha256": sha, **extra}


def test_manifest_line_that_replaces_wins_and_keeps_history(tmp_path, monkeypatch):
    manifest(tmp_path, monkeypatch, ex102(JAN), ex102(FEB, "t", replaces=JAN))
    (m,) = rebuild.plan()
    assert (m["url"], m["sha256"], m["replaces"], m["loan_accession"]) == (FEB, "t", JAN, "0001763799-19-000017")
    assert rebuild.store_path(m).name == "seq=001.0001763799-19-000017.xml.zst"   # the original keeps seq=001.xml.zst
    assert rebuild.store_path({"cik": "1763799", "seq": 1}).name == "seq=001.xml.zst"


@pytest.mark.parametrize("second", [ex102(FEB), ex102(FEB, replaces="https://other")])
def test_manifest_duplicate_without_a_matching_replaces_still_stops(tmp_path, monkeypatch, second):
    manifest(tmp_path, monkeypatch, ex102(JAN), second)
    with pytest.raises(ValueError, match="twice"):
        rebuild.plan()


def test_a_replaced_month_is_converted_again():
    old_log = [{"cik": "1763799", "seq": 1, "status": "PASS"}, {"cik": "1763799", "seq": 2, "status": "PASS"}]
    done = rebuild._done(old_log)
    assert done({"cik": "1763799", "seq": 2, "loan_accession": "x"})                           # untouched month
    replaced = {"cik": "1763799", "seq": 1, "loan_accession": "0001763799-19-000017", "replaces": JAN}
    assert not done(replaced)
    assert rebuild._done(old_log + [{"cik": "1763799", "seq": 1, "status": "PASS",
                                     "loan_accession": "0001763799-19-000017"}])(replaced)


def test_replan_lists_months_whose_files_change():
    old = [{"seq": 1, "period": "2019-02", "cert_url": "r10d", "loan_url": JAN}, {"seq": 2, "cert_url": "r", "loan_url": "l"}]
    new = [{"seq": 1, "period": "2019-02", "cert_url": "r10da", "loan_url": FEB, "report_from": "10-D/A",
            "loan_rule": "ABS-EE for the same month"}, {"seq": 2, "cert_url": "r", "loan_url": "l"},
           {"seq": 3, "period": "2019-04", "cert_url": "r3", "loan_url": "l3", "loan_rule": "ABS-EE for the same month"}]
    got = {(c["seq"], c["what"]): (c["old"], c["new"], c["why"]) for c in R.plan_changes("1763799", old, new)}
    assert got == {(1, "report"): ("r10d", "r10da", "10-D/A"), (1, "loan file"): (JAN, FEB, "ABS-EE for the same month"),
                   (3, "report"): (None, "r3", None), (3, "loan file"): (None, "l3", "ABS-EE for the same month")}
