"""Central configuration for the Read-the-Loans pipeline.

Local folders mirror the S3 layout we would use in the cloud:
  data/raw/<cik>/<accession>/...        (bronze: as-filed documents + hashes)
  data/curated/loan_month/cik=<cik>/    (silver: one Parquet file per trust-month)
  data/curated/*.parquet                (gold: certificates, reconciliation, metrics)
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
CURATED = DATA / "curated"
LOAN_MONTH = CURATED / "loan_month"
STATE = DATA / "state"
REPORTS = ROOT / "reports"
TRUSTS_CSV = DATA / "reference" / "trusts_auto_loan.csv"   # every car-loan trust with ABS-EE filings (discover.py)

# SEC fair-access rules: declare a User-Agent and stay under 10 requests/second.
# On the server, RTL_SEC_USER_AGENT names the team's real contact (set in deploy/pipeline.env, not in git).
USER_AGENT = os.getenv("RTL_SEC_USER_AGENT", "").strip() or "ReadTheLoans-course-project research@example.com"
MAX_REQUESTS_PER_SECOND = 8

# Disk guard: stop downloading when free space on the data drive falls below this (RTL_MIN_FREE_DISK_GB).
MIN_FREE_DISK_GB = float(os.getenv("RTL_MIN_FREE_DISK_GB", "15"))

# Delete loan-level XML after it is converted to Parquet (its SHA-256 is kept in the manifest,
# so the exact file can be re-fetched and verified). Needed because the laptop has limited disk.
DELETE_XML_AFTER_PARSE = True
# ...except when the month is held back by the check: then the XML is kept for investigation.
KEEP_XML_IF_HELD = True

# Version of the checking / extraction rules. Bump it whenever reconcile.py or certs.py rules change:
# every stored result carries the version it was made with, and older results are recomputed from the
# local files on the next run (no stale answers survive a rule change).
RULES_VERSION = "2026-12-11.r7-verified-zero"


def code_hash():
    """Fingerprint of the pipeline source, stored with every result."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted((ROOT / "pipeline").glob("*.py")):
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


import datetime as _dt  # noqa: E402
RUN_ID = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

# Cohort: lender families verified by hand on 2 Dec 2026, and how many finished trusts to take from each.
COHORT_FAMILIES = {
    "Santander Drive": r"(?i)^santander drive auto receivables trust",
    "AmeriCredit": r"(?i)^americredit automobile receivables trust",
    "Ally": r"(?i)^ally auto receivables trust",
    "CarMax": r"(?i)^carmax auto owner trust",
}
TRUSTS_PER_FAMILY = 3
COHORT_FIRST_YEARS = ("2019", "2020")  # finished deals with full, recent histories

# A trust is "finished" if it stopped filing loan-level data before this date.
FINISHED_BEFORE = "2026-06-01"

# What each lender's own field notes (Ex. 103) say about the fields our numbers use (pipeline/lender_notes.py).
LENDER_NOTES = DATA / "reference" / "lender_field_notes.csv"
# What each trust's prospectus (424B5) says about when a payment counts as missed, word for word (lender_notes.py).
LATE_RULES = DATA / "reference" / "trust_late_rules.csv"

# Reconciliation tolerances
EXACT_TOL = 0.005      # dollars: equal to the cent
ROUNDED_TOL = 2.0      # dollars: certificate prints whole dollars; observed gaps up to $1.22 (AmeriCredit 2023-1)
CLOSE_TOL_PCT = 0.5    # percent: close but not equal -> reported, not passed

for p in (RAW, LOAN_MONTH, STATE, REPORTS):
    p.mkdir(parents=True, exist_ok=True)
