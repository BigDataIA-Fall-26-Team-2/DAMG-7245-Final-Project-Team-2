"""Find trusts and build a month-by-month plan of which files to fetch.

Three steps, each narrowing the last:
  1. find_trusts(): every car-loan trust that has filed loan-level data (ABS-EE) with the SEC. The saved answer is
     the reference list config.TRUSTS_CSV (501 trusts, searched on 2 Dec 2026); a new search goes to a separate
     file, and a person decides whether it replaces the reference list.
  2. select_cohort(): the trusts we process, picked from that list by fixed rules in config.
  3. plan_trust(): for each picked trust, which filing holds each month's documents.

For each monthly 10-D we need two documents for the SAME month:
  - EX-99.1 servicer certificate (inside the 10-D; from its correction, the 10-D/A, when that has one)
  - EX-102 loan-level XML (inside the 10-D for Santander; otherwise the ABS-EE that SEC lists for that month)
SEC's list of a trust's filings (submissions) says which month each filing covers (reportDate). Files are matched by
that month, never by filing date alone: in a trust's first month two ABS-EE are often filed on the same day, and the
monthly ABS-EE can arrive weeks after the 10-D.
"""
import datetime as dt
import json
import re
from urllib.parse import quote

import pandas as pd

from . import config, edgar

SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"      # SEC full-text search
# Words that must appear somewhere in the ABS-EE filing. Not yet checked against SEC's full list of ABS-EE filers.
SEARCH_WORDS = '"receivables" OR "auto" OR "automobile"'
FIRST_ABS_EE = dt.date(2016, 11, 1)                          # loan-level filing (Regulation AB II) began Nov 2016
TRUST_COLUMNS = ["cik", "trust", "first_abs_ee", "last_abs_ee", "abs_ee_filings", "status"]
_VEHICLE = re.compile(r"\b(auto|automobile|vehicle|motorcycle|carmax)\b", re.I)
_LEASE = re.compile(r"\bleas(e|ing)\b", re.I)


def is_auto_loan_trust(name):
    """Car-loan trust, judged by its SEC name: a trust, with a vehicle word, and not a lease trust.

    Leases are left out because their loan files follow a different SEC layout. Lender companies (LLCs) that file
    alongside the trust are left out because they are not trusts."""
    return bool(re.search(r"\btrust\b", name, re.I) and _VEHICLE.search(name) and not _LEASE.search(name))


def _months(start, end):
    """(first day, last day) of each calendar month from start's month up to the day before end."""
    d = start.replace(day=1)
    while d < end:
        nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield d, min(nxt, end) - dt.timedelta(days=1)
        d = nxt


def find_trusts(start=FIRST_ABS_EE, end=None):
    """Every car-loan trust that filed loan-level data (ABS-EE) from start up to the day before end.

    SEC full-text search returns at most 10,000 results per search, so we search one month at a time, 100 results
    per page. A failed request, or a month whose results cannot all be paged through, stops the run with an error:
    a gap in SEC's answers must never quietly drop a trust from the list."""
    end = end or dt.date.today()
    seen = {}
    for lo, hi in _months(start, end):
        done = 0
        while True:
            r = edgar.get_json(f"{SEARCH_URL}?q={quote(SEARCH_WORDS)}&forms=ABS-EE&dateRange=custom"
                               f"&startdt={lo}&enddt={hi}&from={done}")
            total, hits = r["hits"]["total"], r["hits"]["hits"]
            if total.get("relation", "eq") != "eq":
                raise RuntimeError(f"{lo:%Y-%m}: more ABS-EE results than one search can page through")
            for h in hits:
                s = h["_source"]
                for cik, name in zip(s.get("ciks", []), s.get("display_names", [])):
                    if not is_auto_loan_trust(name):
                        continue
                    t = seen.setdefault(cik, {"cik": cik, "trust": name, "first_abs_ee": s["file_date"],
                                              "last_abs_ee": s["file_date"], "abs_ee_filings": 0})
                    t["first_abs_ee"] = min(t["first_abs_ee"], s["file_date"])
                    t["last_abs_ee"] = max(t["last_abs_ee"], s["file_date"])
                    t["abs_ee_filings"] += 1
            done += len(hits)
            if done >= total["value"]:
                break
            if not hits:
                raise RuntimeError(f"{lo:%Y-%m}: SEC stopped after {done} of {total['value']} results")
    t = pd.DataFrame(list(seen.values()), columns=TRUST_COLUMNS[:-1])
    t["status"] = ["finished" if last < config.FINISHED_BEFORE else "active" for last in t.last_abs_ee]
    return t.sort_values("cik", ignore_index=True)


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
    flagged; if a 10-D/A correction exists for the period the row is flagged (amended) and plan_trust uses the
    newest correction that has a certificate of its own (corrected_reports_for)."""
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


LOAN_FORMS = ("ABS-EE", "ABS-EE/A")


def _covers(f, period):
    """Filings whose SEC reportDate falls in this month ('YYYY-MM')."""
    return f.reportDate.astype(str).str[:7] == str(period)


def loan_filing_for(f, period):
    """The loan-level filing SEC lists as covering this month: an ABS-EE, or its correction ABS-EE/A, whose
    reportDate falls in the month -> that filing's row, or None when SEC lists none.

    The filing date cannot tell which month a file covers. In a trust's first month two ABS-EE are often filed on the
    same day: one for the pool before the trust started, one for the first month (Ally 2019-1, 27 Mar 2019:
    0001763799-19-000016 is January, 0001763799-19-000017 is February). And a monthly ABS-EE can arrive more than 10
    days after its 10-D (AmeriCredit 2019-3 and 2020-3, October 2023). If several cover the month, the last filed is
    used, so a correction (filed later) replaces its original."""
    ee = f[f.form.isin(LOAN_FORMS) & _covers(f, period)]
    return ee.sort_values(["filingDate", "form", "accessionNumber"]).iloc[-1] if len(ee) else None


def corrected_reports_for(f, period):
    """Every 10-D/A (corrected monthly report) that SEC lists for this month, newest first; empty if none.
    plan_trust uses the newest one that has a report of its own: a later 10-D/A that only replaces, say, the cover
    page does not undo an earlier correction's report."""
    a = f[(f.form == "10-D/A") & _covers(f, period)]
    return [r for _, r in a.sort_values(["filingDate", "accessionNumber"], ascending=False).iterrows()]


def _certificate(items):
    cert = _pick(items, r"ex.?99|exx99|ex99", exclude=r"index")
    return cert if cert and cert.lower().endswith((".htm", ".html", ".txt")) else None


def plan_trust(cik, need_loan_files=True, months=None):
    """Return a list of monthly rows: seq, 10-D accession/date, certificate URL, loan-file URL.

    months: optional set of 1-based month numbers to keep (e.g. {6, 'last'}) to save requests.
    """
    name, f = _filings(cik)
    tend = monthly_reports(f)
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
            # the report: the 10-D's certificate, or its correction's when SEC lists a 10-D/A with one for this month
            tend_acc, filed, cert = r.accessionNumber, r.filingDate, _certificate(items)
            report_from, original = "10-D", None
            for fix in corrected_reports_for(f, r.period) if r.amended else []:     # newest first
                fixed_cert = _certificate(edgar.filing_index(cik, fix.accessionNumber)["directory"]["item"])
                if fixed_cert:                 # a 10-D/A without a report of its own is skipped, not used to undo
                    original, tend_acc, filed, cert, report_from = r.accessionNumber, fix.accessionNumber, \
                        fix.filingDate, fixed_cert, "10-D/A"
                    break
            # the loan file: attached to the 10-D itself (Santander), else the ABS-EE that SEC lists for the same month
            loan_acc, loan = r.accessionNumber, _pick(items, r"\.xml$", exclude=r"103")
            loan_rule = "attached to the 10-D" if loan else None
            if need_loan_files and not loan:
                ee = loan_filing_for(f, r.period)
                if ee is not None:
                    loan_acc = ee.accessionNumber
                    loan = _pick(edgar.filing_index(cik, loan_acc)["directory"]["item"], r"\.xml$", exclude=r"103")
                    loan_rule = f"{ee.form} for the same month" if loan else None
                if not loan:
                    loan_rule = "SEC lists no loan file for this month"
        except Exception as e:  # SEC sometimes fails for one index (HTTP 502/504): record it; run.py replan keeps
            rows.append({"cik": str(cik), "trust": name, "seq": seq, "n_reports": n,   # the month's old plan row
                         "tend_accession": r.accessionNumber, "filed": r.filingDate, "report_date": r.reportDate,
                         "cert_url": None, "loan_accession": None, "loan_url": None, "error": f"index: {e}", **meta})
            continue
        rows.append({
            "cik": str(cik), "trust": name, "seq": seq, "n_reports": n,
            "tend_accession": tend_acc, "filed": filed, "report_date": r.reportDate,
            "cert_url": edgar.archive_url(cik, tend_acc, cert) if cert else None,
            "loan_accession": loan_acc if loan else None,
            "loan_url": edgar.archive_url(cik, loan_acc, loan) if (need_loan_files and loan) else None,
            "report_from": report_from, "original_tend_accession": original, "loan_rule": loan_rule,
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
