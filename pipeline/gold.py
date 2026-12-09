"""Gold samples: prove the XML -> Parquet conversion kept every value, and keep those originals on disk.

For a few chosen trust-months (one passing month per lender plus one held CarMax month) we:
  1. re-download the original EX-102 XML into data/raw/gold/ (kept, not deleted),
  2. check its SHA-256 equals the fingerprint recorded in manifest.jsonl on first download,
  3. compare every value of every loan with the stored Parquet table using the strict, independent check in
     xmlcheck.py (exact decimals, repeated tags, words such as "NONE"; zero differences allowed).
The earlier version of this file read the XML the same way as the converter and compared numbers with a small
tolerance, so it could not see values the converter lost; it was replaced by xmlcheck.py on 8 Dec 2026.
Results go to reports/gold_check.json. Also downloads each cohort trust's Exhibit 103 (issuer explanatory notes).
"""
import hashlib
import json
import re

import pandas as pd

from . import config, discover, edgar, xmlcheck
from .rebuild import accession_from_url

GOLD = config.RAW / "gold"
GOLD_MONTHS = [("1765910", 10), ("1765880", 10), ("1763799", 10), ("1762278", 10), ("1762278", 43)]


def _manifest_hash(cik, seq):
    for line in (config.STATE / "manifest.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["cik"] == cik and r["seq"] == seq and r["kind"] == "ex102":
            return r["sha256"], r["url"]
    return None, None


def check_month(cik, seq):
    sha, url = _manifest_hash(cik, seq)
    xp = GOLD / f"{cik}_{seq:03d}_ex102.xml"
    if not xp.exists():
        _, got = edgar.download(url, xp)
    else:
        got = hashlib.sha256(xp.read_bytes()).hexdigest()
    consts = {"cik": cik, "seq": str(seq), "loan_accession": accession_from_url(url)}
    report = xmlcheck.check(xp, config.LOAN_MONTH / f"cik={cik}" / f"seq={seq:03d}.parquet", consts)
    return {"cik": cik, "seq": seq, "url": url, "sha256_manifest": sha, "sha256_redownload": got,
            "hash_matches": sha == got, "status": report["status"], "xml_loans": report["xml_loans"],
            "parquet_loans": report["parquet_rows"], "values_checked": report["values_compared"],
            "mismatches": report["differences"], "mismatches_by_column": report["differences_by_column"],
            "examples": report["examples"], "warnings": report["warnings"]}


def fetch_exhibit_103():
    """One Exhibit 103 per cohort trust (from its first loan-file filing). Kept in data/raw/<cik>/<acc>/."""
    out = []
    coh = pd.read_csv(config.STATE / "cohort.csv", dtype={"cik": str})
    for cik in coh.cik:
        plan = [r for r in discover.load_plan(cik) if r.get("loan_accession")]
        acc = plan[0]["loan_accession"]
        items = edgar.filing_index(cik, acc)["directory"]["item"]
        name = next((i["name"] for i in items if re.search(r"103", i["name"]) and not i["name"].endswith("index.html")), None)
        if not name:
            out.append({"cik": cik, "accession": acc, "file": None})
            continue
        dest = config.RAW / cik / acc / f"ex103_{name}"
        try:
            if not dest.exists():
                edgar.download(edgar.archive_url(cik, acc, name), dest)
            out.append({"cik": cik, "accession": acc, "file": str(dest.relative_to(config.ROOT))})
        except Exception as e:  # one failed download is recorded, not fatal
            out.append({"cik": cik, "accession": acc, "file": None, "error": str(e)[:200]})
    return out


def run():
    GOLD.mkdir(parents=True, exist_ok=True)
    res = {"rules_version": config.RULES_VERSION, "run_id": config.RUN_ID,
           "months": [check_month(c, s) for c, s in GOLD_MONTHS], "exhibit_103": fetch_exhibit_103()}
    (config.REPORTS / "gold_check.json").write_text(json.dumps(res, indent=1))
    return res
