"""Find trusts and build a month-by-month plan of which files to fetch.

For each monthly 10-D we need two documents:
  - EX-102 loan-level XML (sometimes inside the 10-D, usually in a separate ABS-EE filed the same day)
  - EX-99.1 servicer certificate (inside the 10-D)
"""
import json
import re

import pandas as pd

from . import config, edgar


def load_trusts():
    t = pd.read_csv(config.TRUSTS_CSV, dtype={"cik": str})
    t["cik"] = t["cik"].str.lstrip("0")
    return t


def select_cohort():
    t = load_trusts()
    t = t[(t.status == "finished") & t.first_abs_ee.str[:4].isin(config.COHORT_FIRST_YEARS) & (t.abs_ee_filings >= 36)]
    picks = []
    for fam, pat in config.COHORT_FAMILIES.items():
        f = t[t.trust.str.contains(pat, regex=True)].sort_values("first_abs_ee")
        f = f.assign(family=fam)
        # spread picks across the period instead of taking the first three
        if len(f) > config.TRUSTS_PER_FAMILY:
            idx = [round(i * (len(f) - 1) / (config.TRUSTS_PER_FAMILY - 1)) for i in range(config.TRUSTS_PER_FAMILY)]
            f = f.iloc[sorted(set(idx))]
        picks.append(f)
    return pd.concat(picks)[["cik", "trust", "family", "first_abs_ee", "last_abs_ee", "abs_ee_filings"]]


def _filings(cik):
    """All filings of a trust. 'recent' holds the latest ~1,000; older ones are in extra pages listed under 'files'."""
    s = edgar.submissions(cik)
    cols = ("form", "accessionNumber", "filingDate", "reportDate", "primaryDocument")
    parts = [pd.DataFrame({k: s["filings"]["recent"][k] for k in cols})]
    for f in s["filings"].get("files", []):
        older = edgar.get_json(f"https://data.sec.gov/submissions/{f['name']}")
        parts.append(pd.DataFrame({k: older[k] for k in cols}))
    return s.get("name", ""), pd.concat(parts, ignore_index=True)


def monthly_reports(f):
    """One row per reporting month, numbered by calendar age (not by filing position).

    seq = months since the trust's first reporting period + 1, so a missing month leaves a hole instead of
    shifting every later month. If two 10-Ds cover the same period, the later filing is used and the row is
    flagged; if a 10-D/A amendment exists for the period it is flagged for review (the original is still used,
    because amendments often add a single exhibit rather than restating the certificate)."""
    t = f[f.form == "10-D"].copy()
    t["period"] = pd.to_datetime(t.reportDate).dt.to_period("M")
    t = t.sort_values(["period", "filingDate"])
    dup = t.groupby("period").accessionNumber.transform("size") - 1
    t = t.assign(duplicates=dup).drop_duplicates("period", keep="last")
    first = t.period.min()
    t["seq"] = t.period.map(lambda p: (p - first).n + 1)
    amended = set(pd.to_datetime(f[f.form == "10-D/A"].reportDate).dt.to_period("M"))
    t["amended"] = t.period.isin(amended)
    t["gap_before"] = t.seq.diff().fillna(1).astype(int) - 1
    return t.sort_values("seq").reset_index(drop=True)


def _pick(items, pattern, exclude=None):
    for i in items:
        n = i["name"]
        if re.search(pattern, n, re.I) and not (exclude and re.search(exclude, n, re.I)):
            return n
    return None


def plan_trust(cik, need_loan_files=True, months=None):
    """Return a list of monthly rows: seq, 10-D accession/date, certificate URL, loan-file URL.

    months: optional set of 1-based month numbers to keep (e.g. {6, 'last'}) to save requests.
    """
    name, f = _filings(cik)
    tend = monthly_reports(f)
    absee = f[f.form == "ABS-EE"].sort_values("filingDate")
    rows = []
    n = int(tend.seq.max())
    for _, r in tend.iterrows():
        seq = int(r.seq)
        if months is not None and not (seq in months or ("last" in months and seq == n)):
            continue
        meta = {"period": str(r.period), "duplicates": int(r.duplicates), "amended": bool(r.amended),
                "gap_before": int(r.gap_before)}
        try:
            items = edgar.filing_index(cik, r.accessionNumber)["directory"]["item"]
        except Exception as e:  # SEC sometimes returns 504 for one index; record and move on
            rows.append({"cik": str(cik), "trust": name, "seq": seq, "n_reports": n, "tend_accession": r.accessionNumber,
                         "filed": r.filingDate, "report_date": r.reportDate, "cert_url": None, "loan_accession": None,
                         "loan_url": None, "error": f"index: {e}", **meta})
            continue
        cert = _pick(items, r"ex.?99|exx99|ex99", exclude=r"index")
        if cert and not cert.lower().endswith((".htm", ".html", ".txt")):
            cert = None
        loan_acc, loan = r.accessionNumber, _pick(items, r"\.xml$", exclude=r"103")
        if need_loan_files and not loan:
            # same-day (or closest earlier, within 10 days) ABS-EE filing
            cand = absee[(absee.filingDate <= r.filingDate)]
            cand = cand[pd.to_datetime(r.filingDate) - pd.to_datetime(cand.filingDate) <= pd.Timedelta(days=10)]
            if len(cand):
                loan_acc = cand.iloc[-1].accessionNumber
                try:
                    loan = _pick(edgar.filing_index(cik, loan_acc)["directory"]["item"], r"\.xml$", exclude=r"103")
                except Exception:
                    loan = None
        rows.append({
            "cik": str(cik), "trust": name, "seq": seq, "n_reports": n,
            "tend_accession": r.accessionNumber, "filed": r.filingDate, "report_date": r.reportDate,
            "cert_url": edgar.archive_url(cik, r.accessionNumber, cert) if cert else None,
            "loan_accession": loan_acc if loan else None,
            "loan_url": edgar.archive_url(cik, loan_acc, loan) if (need_loan_files and loan) else None,
            **meta,
        })
    return rows


def save_plan(cik, rows, tag="full"):
    p = config.STATE / f"plan_{tag}_{cik}.json"
    p.write_text(json.dumps(rows, indent=1))
    return p


def load_plan(cik, tag="full"):
    p = config.STATE / f"plan_{tag}_{cik}.json"
    return json.loads(p.read_text()) if p.exists() else None
