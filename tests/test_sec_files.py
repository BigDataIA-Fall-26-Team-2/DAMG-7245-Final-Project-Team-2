"""The SEC filings tab's API: every listed trust, its months from SEC, and a streamed download, without network."""
import io
import json
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import sec_files
from api.auth import require_session

CIK = "1784564"                                       # AmeriCredit Automobile Receivables Trust 2019-3
MARCH, MARCH_FIX, MARCH_REPORT = "0001784564-24-000017", "0001784564-24-000020", "0001784564-24-000015"
FEB, FEB_REPORT = "0001784564-24-000014", "0001784564-24-000013"
APRIL, APRIL_FIX = "0001784564-24-000021", "0001784564-24-000024"


def submissions(**extra):
    rows = [("10-D", FEB_REPORT, "2024-03-15", "2024-02-29"), ("ABS-EE", FEB, "2024-03-20", "2024-02-29"),
            ("10-D", MARCH_REPORT, "2024-04-15", "2024-03-31"),
            ("ABS-EE", MARCH, "2024-04-23", "2024-03-31"), ("ABS-EE/A", MARCH_FIX, "2024-05-02", "2024-03-31"),
            ("ABS-EE", APRIL, "2024-05-20", "2024-04-30"), ("ABS-EE/A", APRIL_FIX, "2024-06-03", "2024-04-30"),
            ("8-K", "0001784564-24-000019", "2024-04-30", ""), ("ABS-EE", "0001784564-19-000001", "2019-09-03", "")]
    recent = {key: [row[i] for row in rows] for i, key in enumerate(("form", "accessionNumber", "filingDate",
                                                                      "reportDate"))}
    return {"filings": {"recent": recent, **extra}}


@pytest.fixture
def sec(monkeypatch):
    calls = []
    files = {MARCH: [{"name": "exh103.xml", "size": "900"}, {"name": "exh1024000032024.xml", "size": "43333214"},
                     {"name": "abs-ee.htm", "size": "2000"}],
             MARCH_FIX: [{"name": "cover.htm", "size": "10"}],               # a correction without its own XML
             MARCH_REPORT: [{"name": "ex102-march.xml", "size": "5"}],       # an older file of the same month
             FEB: [{"name": "abs-ee.htm"}],                                  # Santander-style: no XML on the ABS-EE,
             FEB_REPORT: [{"name": "exh102feb.xml"}],                        # it is on the 10-D (HTML index: no size)
             APRIL: [{"name": "exh102apr.xml", "size": "700"}],
             APRIL_FIX: [{"name": "exh102apr-fixed.xml", "size": "800"}]}  # a correction with its own XML

    def get_bytes(url, retries=6):
        calls.append(url)
        return json.dumps(submissions()).encode()

    monkeypatch.setattr(sec_files.edgar, "get_bytes", get_bytes)
    monkeypatch.setattr(sec_files.edgar, "filing_index", lambda cik, accession: {"directory": {"item": files[accession]}})
    sec_files._cache.clear()
    yield calls, files
    sec_files._cache.clear()


def client(role="analyst"):
    app = FastAPI()
    app.include_router(sec_files.router)
    app.dependency_overrides[require_session] = lambda: {"role": role, "user_id": "u"}
    return TestClient(app)


def test_every_listed_trust_with_its_lender_deal_and_status():
    trusts = sec_files.trusts()
    assert len(trusts) == 501
    assert trusts[CIK] | {"filings": 0} == {"cik": CIK, "name": "AmeriCredit Automobile Receivables Trust 2019-3",
                                           "lender": "AmeriCredit", "deal": "2019-3", "year": 2019,
                                           "first_filed": "2019-09-03", "last_filed": "2024-04-23", "filings": 0,
                                           "status": "finished"}
    ally = [t for t in trusts.values() if t["name"].upper().startswith("ALLY")]
    # SEC writes both "ALLY" and "Ally"; the filter shows one spelling, and "2025- 1" is still deal 2025-1.
    assert {t["lender"] for t in ally} == {"Ally"}
    assert next(t for t in ally if t["name"].endswith("2025- 1"))["deal"] == "2025-1"
    assert len({t["lender"] for t in trusts.values()}) == 27


def test_only_analysts_and_reviewers(sec):
    assert client("viewer").get("/sec-files/trusts").status_code == 403
    assert client("viewer").get(f"/sec-files/trusts/{CIK}/filings/{MARCH}/xml").status_code == 403
    for role in ("analyst", "reviewer"):
        assert len(client(role).get("/sec-files/trusts").json()) == 501


def test_months_from_sec_grouped_by_the_month_each_loan_file_covers(sec):
    calls, _ = sec
    with client() as api:
        body = api.get(f"/sec-files/trusts/000{CIK}/months").json()
        assert body["name"] == "AmeriCredit Automobile Receivables Trust 2019-3"
        assert [m["period"] for m in body["months"]] == ["2024-02", "2024-03", "2024-04"]
        assert [(f["form"], f["filed"]) for f in body["months"][1]["filings"]] == [
            ("ABS-EE", "2024-04-23"), ("ABS-EE/A", "2024-05-02")]
        api.get(f"/sec-files/trusts/{CIK}/months")
        assert len(calls) == 1                         # the calendar and its clicks reuse one SEC answer
        assert api.get("/sec-files/trusts/123/months").status_code == 404


def test_older_submission_pages_are_read_too(sec, monkeypatch):
    older = {key: [value] for key, value in
             (("form", "ABS-EE"), ("accessionNumber", "0001784564-19-000002"), ("filingDate", "2019-10-01"),
              ("reportDate", "2019-08-31"))}

    def get_bytes(url, retries=6):
        return json.dumps(older if url.endswith("page-2.json") else
                          submissions(files=[{"name": "CIK0001784564-page-2.json"}])).encode()

    monkeypatch.setattr(sec_files.edgar, "get_bytes", get_bytes)
    months = client().get(f"/sec-files/trusts/{CIK}/months").json()["months"]
    assert [m["period"] for m in months] == ["2019-08", "2024-02", "2024-03", "2024-04"]


def test_the_month_file_is_the_xml_that_is_not_exhibit_103(sec):
    with client() as api:
        march = api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH}").json()
        assert march["file_name"] == "exh1024000032024.xml" and march["size_bytes"] == 43333214
        assert march["url"] == ("https://www.sec.gov/Archives/edgar/data/1784564/000178456424000017/"
                                "exh1024000032024.xml")
        assert (march["source_accession"], march["source_form"], march["note"]) == (MARCH, "ABS-EE", None)
        for bad in ("0001784564-24-000019", "0000000000-00-000000", "not-an-accession"):
            assert api.get(f"/sec-files/trusts/{CIK}/filings/{bad}").status_code == 404


def test_an_original_without_xml_uses_the_month_10d_and_names_it(sec):
    """Santander attaches the loan file to the month's 10-D: the original ABS-EE uses it and says where it came from."""
    with client() as api:
        feb = api.get(f"/sec-files/trusts/{CIK}/filings/{FEB}").json()
        assert (feb["file_name"], feb["size_bytes"], feb["source_accession"], feb["source_form"]) == (
            "exh102feb.xml", None, FEB_REPORT, "10-D")
        assert feb["url"] == "https://www.sec.gov/Archives/edgar/data/1784564/000178456424000013/exh102feb.xml"


def test_a_correction_without_its_own_xml_is_unavailable_not_an_older_file(sec, monkeypatch):
    monkeypatch.setattr(sec_files.edgar, "open_file", lambda url, timeout=60: pytest.fail(f"must not stream {url}"))
    with client() as api:
        fix = api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH_FIX}").json()
        assert fix["note"].startswith("Corrected XML unavailable")
        assert fix["file_name"] is fix["url"] is fix["source_accession"] is None       # not March's 10-D XML
        download = api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH_FIX}/xml")
        assert download.status_code == 404 and download.json()["detail"].startswith("Corrected XML unavailable")
        assert "content-disposition" not in download.headers
        # The original filing of the month is still there, with its own file.
        assert api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH}").json()["file_name"] == "exh1024000032024.xml"


def test_no_xml_anywhere(sec):
    _, files = sec
    files[MARCH][:] = files[MARCH_REPORT][:] = [{"name": "cover.htm"}]
    with client() as api:
        assert api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH}").json()["note"] == "SEC lists no loan file for this filing."
        assert api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH}/xml").status_code == 404


def test_download_streams_the_file_with_a_readable_name(sec, monkeypatch):
    opened = []

    class Response(io.BytesIO):
        headers = {"Content-Length": "11"}

    def open_file(url, timeout=60):
        opened.append(url)
        return Response(b"<xml>a</xml>"[:11])

    monkeypatch.setattr(sec_files.edgar, "open_file", open_file)
    with client("reviewer") as api:
        response = api.get(f"/sec-files/trusts/{CIK}/filings/{MARCH}/xml")
        assert response.status_code == 200 and response.content == b"<xml>a</xml"
        assert response.headers["content-disposition"] == 'attachment; filename="AmeriCredit-2019-3-2024-03.xml"'
        assert response.headers["content-length"] == "11"
        assert opened == ["https://www.sec.gov/Archives/edgar/data/1784564/000178456424000017/exh1024000032024.xml"]
        # A correction with its own XML: its accession, its bytes, its link and the corrected name.
        fix = api.get(f"/sec-files/trusts/{CIK}/filings/{APRIL_FIX}").json()
        assert (fix["file_name"], fix["size_bytes"], fix["source_accession"], fix["source_form"]) == (
            "exh102apr-fixed.xml", 800, APRIL_FIX, "ABS-EE/A")
        fixed = api.get(f"/sec-files/trusts/{CIK}/filings/{APRIL_FIX}/xml")
        assert fixed.content == b"<xml>a</xml"
        assert fixed.headers["content-disposition"] == 'attachment; filename="AmeriCredit-2019-3-2024-04-corrected.xml"'
        assert opened[-1] == fix["url"] == ("https://www.sec.gov/Archives/edgar/data/1784564/000178456424000024/"
                                            "exh102apr-fixed.xml")


def test_sec_failures_are_502_not_500(sec, monkeypatch):
    def down(*args, **kwargs):
        raise RuntimeError("failed after 2 tries")

    monkeypatch.setattr(sec_files.edgar, "get_bytes", down)
    assert client().get(f"/sec-files/trusts/{CIK}/months").status_code == 502
    monkeypatch.setattr(sec_files.edgar, "get_bytes", lambda url, retries=6: json.dumps(submissions()).encode())
    monkeypatch.setattr(sec_files.edgar, "filing_index", down)
    assert client().get(f"/sec-files/trusts/{CIK}/filings/{MARCH}").status_code == 502
    monkeypatch.setattr(sec_files.edgar, "filing_index",
                        lambda cik, accession: {"directory": {"item": [{"name": "a.xml"}]}})
    monkeypatch.setattr(sec_files.edgar, "open_file", lambda url, timeout=60: (_ for _ in ()).throw(OSError("reset")))
    assert client().get(f"/sec-files/trusts/{CIK}/filings/{MARCH}/xml").status_code == 502


def test_import_does_not_make_pipeline_folders():
    """The API image cannot write /app/data, so loading the trust list must not import pipeline.config."""
    code = """
import sys
from pathlib import Path
from unittest.mock import patch

with patch.object(Path, "mkdir", side_effect=PermissionError("immutable API image")):
    from pipeline import edgar                 # the indirect way in: edgar must not load pipeline.config either
    from api import sec_files
    assert len(sec_files.trusts()) == 501

assert "pipeline.config" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], check=True)
