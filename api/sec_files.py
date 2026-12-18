"""List every SEC car-loan trust's monthly loan files and stream one, as filed, to an analyst or reviewer.

The trusts are the pipeline's reference search (data/reference/trusts_auto_loan.csv: 501 trusts with loan-level
filings, searched on 2 Dec 2026). A trust's months come from SEC's list of its filings: an ABS-EE, or its correction
ABS-EE/A, holds the loan-level XML for the month its reportDate falls in (the rule pipeline.discover uses). A download
streams that XML from SEC through this server, which stores nothing, so any month of any listed trust can be fetched.
"""
import csv
import json
import re
import threading
import time
import urllib.error
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from pipeline import edgar

from .auth import require_session

router = APIRouter(prefix="/sec-files", tags=["SEC files"])

LOAN_FORMS = ("ABS-EE", "ABS-EE/A")                  # as pipeline.discover.LOAN_FORMS
REPORT_FORM = "10-D"                                 # where Santander attaches its loan file
# The same file as pipeline.config.TRUSTS_CSV. Importing that module would make the pipeline's data folders,
# which the API image cannot write.
TRUSTS_CSV = Path(__file__).resolve().parents[1] / "data" / "reference" / "trusts_auto_loan.csv"
CACHE_SECONDS = 3600
_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
# The lender is the name before the first word that describes the trust: "CarMax Auto Owner Trust 2019-1" -> CarMax.
_LENDER_END = re.compile(r"\s+(?:AUTO(?:MOBILE)?|RECEIVABLES|OWNER|TRUST|LEAS(?:E|ING)|FUNDING|SECURITIZATION|LOAN"
                         r"|PRIME|SUBPRIME|SERIES|(?:19|20)\d\d)\b.*$", re.I)
_DEAL = re.compile(r"\b((?:19|20)\d\d)-\s*([A-Z0-9]{1,3})\b", re.I)   # SEC also writes "2025- 1"
_cache = {}
_cache_lock = threading.Lock()


class SecUnavailable(HTTPException):
    def __init__(self):
        super().__init__(502, "SEC did not answer. Try again in a minute.")


def allowed(session=Depends(require_session)):
    """Analysts and reviewers. The local API without Clerk is open, like the dashboard."""
    if session is not None and session["role"] not in ("analyst", "reviewer"):
        raise HTTPException(403, "Only analysts and reviewers can download SEC files")
    return session


@lru_cache
def trusts():
    with open(TRUSTS_CSV, newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    found, spellings = {}, {}
    for row in rows:
        name = re.sub(r"\s*\(CIK \d+\)\s*$", "", row["trust"]).strip()
        lender = _LENDER_END.sub("", name).strip()
        spellings.setdefault(lender.lower(), []).append(lender)
        deal = _DEAL.search(name)
        cik = str(int(row["cik"]))
        found[cik] = {"cik": cik, "name": name, "lender": lender.lower(),
                      "deal": f"{deal[1]}-{deal[2].upper()}" if deal else None, "year": int(deal[1]) if deal else None,
                      "first_filed": row["first_abs_ee"], "last_filed": row["last_abs_ee"],
                      "filings": int(row["abs_ee_filings"]), "status": row["status"]}
    # SEC spells one lender several ways ("ALLY", "Ally"): show its most common mixed-case spelling.
    names = {key: max(sorted(set(found_names)), key=lambda s: (s != s.upper(), found_names.count(s)))
             for key, found_names in spellings.items()}
    for trust in found.values():
        trust["lender"] = names[trust["lender"]]
    return found


def _trust(cik):
    trust = trusts().get(cik.lstrip("0"))
    if trust is None:
        raise HTTPException(404, "Unknown trust")
    return trust


def _sec_json(url):
    try:
        return json.loads(edgar.get_bytes(url, retries=2))
    except (RuntimeError, urllib.error.URLError, ValueError) as exc:
        raise SecUnavailable() from exc


def _sec_filings(cik):
    """The trust's loan filings and monthly reports from SEC, kept for an hour so a calendar and its clicks share one
    answer: ({accession: filing}, {month: [10-D accessions, oldest first]})."""
    with _cache_lock:
        hit = _cache.get(cik)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    first = _sec_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    pages = [first["filings"]["recent"]] + [_sec_json(f"https://data.sec.gov/submissions/{page['name']}")
                                            for page in first["filings"].get("files", [])]
    loans, reports = {}, {}
    for page in pages:
        for form, accession, filed, period in zip(page["form"], page["accessionNumber"], page["filingDate"],
                                                  page["reportDate"], strict=True):
            if not period:
                continue
            if form in LOAN_FORMS:
                loans[accession] = {"accession": accession, "form": form, "filed": filed, "period": period[:7]}
            elif form == REPORT_FORM:
                reports.setdefault(period[:7], []).append((filed, accession))
    answer = loans, {month: [a for _, a in sorted(rows)] for month, rows in reports.items()}
    with _cache_lock:
        _cache[cik] = (time.monotonic(), answer)
    return answer


def _filing(cik, accession):
    trust = _trust(cik)
    if not _ACCESSION.fullmatch(accession):
        raise HTTPException(404, "Unknown filing")
    loans, reports = _sec_filings(trust["cik"])
    filing = loans.get(accession)
    if filing is None:
        raise HTTPException(404, "This trust has no loan filing with that accession number")
    return trust, filing, reports


def _loan_file(cik, filing, reports):
    """The XML inside the filing, chosen as pipeline.discover does (an .xml that is not the EX-103 exhibit), or None.
    Santander attaches its XML to the month's 10-D instead, so an original ABS-EE without one uses that 10-D's, and
    says so in source_accession. A correction counts only with its own XML: another file of the same month is not the
    correction (as discover skips a 10-D/A without a report of its own)."""
    places = [filing["accession"]]
    if filing["form"] == "ABS-EE":
        places += reversed(reports.get(filing["period"], []))
    for accession in places:
        try:
            items = edgar.filing_index(cik, accession)["directory"]["item"]
        except (RuntimeError, urllib.error.URLError, ValueError, KeyError) as exc:
            raise SecUnavailable() from exc
        for item in items:
            if item["name"].lower().endswith(".xml") and "103" not in item["name"]:
                size = str(item.get("size", ""))
                return {"file_name": item["name"], "size_bytes": int(size) if size.isdigit() else None,
                        "url": edgar.archive_url(cik, accession, item["name"]), "source_accession": accession,
                        "source_form": filing["form"] if accession == filing["accession"] else REPORT_FORM}
    return None


def _no_file(filing):
    if filing["form"].endswith("/A"):
        return ("Corrected XML unavailable: SEC lists no loan file inside this correction. "
                "The original filing for this month can still be downloaded.")
    return "SEC lists no loan file for this filing."


@router.get("/trusts")
def list_trusts(_session=Depends(allowed)):
    return sorted(trusts().values(), key=lambda t: t["name"].lower())


@router.get("/trusts/{cik}/months")
def list_months(cik: str, _session=Depends(allowed)):
    trust = _trust(cik)
    loans, _ = _sec_filings(trust["cik"])
    months = {}
    for filing in sorted(loans.values(), key=lambda f: (f["filed"], f["accession"])):
        months.setdefault(filing["period"], []).append(filing)
    return {"cik": trust["cik"], "name": trust["name"],
            "months": [{"period": period, "filings": months[period]} for period in sorted(months)]}


@router.get("/trusts/{cik}/filings/{accession}")
def describe_filing(cik: str, accession: str, _session=Depends(allowed)):
    trust, filing, reports = _filing(cik, accession)
    file = _loan_file(trust["cik"], filing, reports)
    return {**filing, **(file or dict.fromkeys(("file_name", "size_bytes", "url", "source_accession", "source_form"))),
            "note": None if file else _no_file(filing)}


@router.get("/trusts/{cik}/filings/{accession}/xml")
def download_filing(cik: str, accession: str, _session=Depends(allowed)):
    trust, filing, reports = _filing(cik, accession)
    file = _loan_file(trust["cik"], filing, reports)
    if file is None:
        raise HTTPException(404, _no_file(filing))
    try:
        response = edgar.open_file(file["url"])
    except (OSError, urllib.error.URLError) as exc:
        raise SecUnavailable() from exc

    def chunks():
        with response:
            while chunk := response.read(1 << 20):
                yield chunk

    label = f"{trust['lender']} {trust['deal'] or trust['cik']} {filing['period']}"
    if filing["form"].endswith("/A"):
        label += " corrected"
    headers = {"Content-Disposition": f'attachment; filename="{re.sub(r"[^A-Za-z0-9.-]+", "-", label)}.xml"'}
    if response.headers.get("Content-Length", "").isdigit():
        headers["Content-Length"] = response.headers["Content-Length"]
    return StreamingResponse(chunks(), media_type="application/xml", headers=headers)
