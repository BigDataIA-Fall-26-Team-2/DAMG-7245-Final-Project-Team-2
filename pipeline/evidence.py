"""Evidence step: the 3 late-loan numbers for every trust-month, each checked against the lender's own report.

Everyday picture: a teacher counts the class again from the class list (our loan file) and writes that count next
to the number the school office printed (the servicer report). Each number gets a note: the same, different, or
nothing printed to compare with.

For every loan file of the cohort trusts (rebuild.plan(): one per trust-month), paired with its servicer report
(Ex. 99.1 of the 10-D for the same month, from the trust's plan in data/state/plan_full_<cik>.json):
  1. Measure from the converted loan file (data/curated/loan_month_v2), with exact decimals:
       late_count    loans in the pool more than 30 days past due at the end of the month
       late_balance  what those loans still owe at the end of the month
       late_share    late_balance as a percent of the pool balance printed in the report (the lender's own base)
     "In the pool" = the loan has no zero-balance code (it was not paid off, charged off or bought back). A late loan
     whose balance is $0 or below is still counted, because Santander and Ally count it (first run, Dec 10: all 118
     Santander and 5 Ally count differences were exactly these loans); it adds $0 (or a small credit) to the balance.
     This is rules-v2 (docs/validation_spec.md 2.2; evidence per lender in 2.3), with one exception: CarMax (below).
     Each month is counted again from its own file: nothing is carried over from the month before.
     Checks before any number is used (README "Audit before publishing", docs/validation_spec.md section 5):
       month gates, all 3 numbers held:  the file covers another month or several months; the file is empty or has
                                         no reporting period; a loan number repeats or is empty
       input gate, all 3 numbers held:   a loan in the pool has an empty days-late field or an empty balance, so we
                                         cannot tell whether it is late. Our value, the report value and the
                                         difference are still shown. (Santander 2020-4 leaves days-late empty for
                                         12,695 loans in July 2024; its notes do not say why.)
                                         Exception, from the lender's own notes (pipeline/lender_notes.py): AmeriCredit's
                                         Ex. 103 item 3(f)(25) says the field is empty when the car was repossessed, so
                                         an empty field on a loan marked repossessed is known, not missing: it is not
                                         counted as late (its report's delinquency table has no repossessed line) and
                                         the reason says how many such loans there were. In all 161 AmeriCredit months
                                         every empty field (2 to 318 loans a month, 19,006 in all) is on such a loan.
       rule gate, all 3 numbers held:    CarMax only: a late loan in the pool owes less than $0. CarMax's filings do
                                         not say whether its report counts such loans, and its reports fit neither
                                         choice every month (spec 2.3). Our number (counting them) is kept as a
                                         provisional value, with the number leaving them out as a labelled diagnostic.
                                         Neither is an approved answer, even when one matches the report.
     A loan with a zero-balance code has left the pool; its empty fields do not matter (Ally leaves its balance empty).
  2. Read the same numbers from the report. Each lender has named lines (the _read_* functions); the code reads only
     those lines, never "any number that happens to be close". Ally prints no total, so its 4 late groups are added.
  3. Compare and give each number a status (and a reason_code from docs/validation_spec.md):
       reconciled              equal (count: exactly; money: to the cent, or within $2 when the report prints whole
                               dollars and the amount is at least $1,000; percent: within the rounding of the printed
                               digits)                                                     EXACT / ROUNDED
       not_reconciled          both values kept, with the difference                      VALUE_MISMATCH
       held                    a check above failed: the number must not be used           PERIOD_MISMATCH /
                                                                                           AUDIT_FAILED /
                                                                                           INPUT_INCOMPLETE /
                                                                                           INPUTS_NOT_RECONCILED /
                                                                                           DEFINITION_UNRESOLVED
       no_comparable_evidence  no filing, the report has no such line, or the line means
                               something else                                              FILING_MISSING /
                                                                                           LINE_NOT_FOUND /
                                                                                           NOT_COMPARABLE
                               Also when the report says the seller bought back the pool (a buy-back line above $0
                               and an end balance of $0) while the loan file still shows a pool above $0, and the
                               numbers differ: the two describe the pool at different moments. Example: AmeriCredit
                               2019-1, Aug 2023, line 6 "Seller's Exercise of 10% Option" $127,981,001, end balance $0.
                               Both values are kept; the reason quotes the report line. A $0 pool without such a line
                               is not enough: the month stays not_reconciled or held.
     Every record's definition names its own trust's rule for when a payment counts as missed, from its prospectus
     (pipeline/lender_notes.py, data/reference/trust_late_rules.csv): the lenders differ, so "late" at one lender is
     not exactly "late" at another.
     The late share also records what it was divided by: the amount, the report line it came from, whether that is a
     start-of-month or end-of-month balance (and which one the report's own percent uses), and whether the loan
     file's own pool balance agrees with it.
  4. Save one evidence record per trust-month and number, in the shared format contracts/evidence.py (computed and
     reported value, formula, inputs, the report line and text, filing links, status, reason, rule version, run id),
     and one row per trust-month:
       held                    any number held
       failed                  any number not reconciled
       passed                  late count and late balance reconciled; the share reconciled or not comparable
       no_comparable_evidence  otherwise
  5. CarMax only: when a number is not reconciled, look for a POSSIBLE explanation group by group (31-60, 61-90,
     91-120, 121+ days) using the report's 4 group lines. It goes in `explanation` and `gap_kind`. These are
     hypotheses that fit the totals, not proven causes: the report lists no loans, so we cannot see which loans it
     counted.
       consistent with extension timing
                               1 or 2 of our late loans whose payment-extension count (paymentExtendedNumber) goes up
                               in the NEXT month's loan file add up to the gap to the cent. If the report already
                               treated their due dates as extended, it would not count them as late.
       consistent with extension timing (3 loans, weaker)
                               the same with 3 loans: 3 balances can add up to a gap by chance (see WEAK_MATCH).
       consistent with report-only $0 loans
                               the report counts more late loans with the same balance to the cent. Extra loans owing
                               $0 would fit, but different loans with the same total would look the same.
       not found               anything else.
     The status stays not_reconciled (both values kept): an explanation is not a match.

Outputs: data/curated/evidence/evidence.parquet (one row per trust-month and number),
         data/curated/evidence/evidence_months.parquet (one row per trust-month),
         data/state/evidence/runs.jsonl (one line per run, with the passed / failed / no-evidence lists).

Usage:  python -m pipeline.evidence                          # every trust-month
        python -m pipeline.evidence --cik 1762278 --seq 43   # one month again (replaces only its rows)
        python -m pipeline.evidence --cik 1762278            # one trust again
        python -m pipeline.evidence --summary                # counts per trust from the saved files
        A CIK or sequence with no loan file, or --seq without --cik, stops the run before anything is written.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from decimal import Decimal
from itertools import combinations

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from contracts import evidence as contract
from contracts.evidence import HELD, NOT_RECONCILED, RECONCILED, UNITS, EvidenceRecord
from contracts.evidence import NO_COMPARABLE_EVIDENCE as NO_EVIDENCE
from . import certs, config, discover, labels, lender_notes
from .rebuild import plan as loan_files

RULES_VERSION = "rules-v2.e8"     # docs/validation_spec.md rules-v2; e8 = eighth revision of this step's code rules
LOANS = config.CURATED / "loan_month_v2"
OUT = config.CURATED / "evidence"
EVIDENCE = OUT / "evidence.parquet"
MONTHS = OUT / "evidence_months.parquet"
RUNS = config.STATE / "evidence" / "runs.jsonl"

PASSED, FAILED = "passed", "failed"          # month status; a month can also be HELD or NO_EVIDENCE
MEASURES = ("late_count", "late_balance", "late_share")
Q8 = Decimal("0.00000001")
# Lenders whose treatment of late loans owing less than $0 is not settled (docs/validation_spec.md 2.3)
BELOW_ZERO_UNSETTLED = {"CarMax"}

LATE = "currentDelinquencyStatus > 30 and zeroBalanceCode is null"
DEFINITIONS = {
    "late_count": "Loans in the pool more than 30 days past due at the end of the collection period",
    "late_balance": "Principal still owed at the end of the collection period by the loans in late_count",
    "late_share": "late_balance as a percent of the end-of-period pool balance printed in the servicer report",
}
FORMULAS = {
    "late_count": f"count(loans where {LATE})",
    "late_balance": f"sum(coalesce(reportingPeriodActualEndBalanceAmount, 0)) over loans where {LATE}",
    "late_share": "late_balance / report end-of-period pool balance * 100",
}
GROUPS = (("31-60", 31, 60), ("61-90", 61, 90), ("91-120", 91, 120), ("121+", 121, None))

# ---------------------------------------------------------------- loan file side


def _sql_list(paths):
    return "[" + ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in paths) + "]"


def measure(paths):
    """One DuckDB pass over the given loan-month Parquet files -> {(cik, seq): numbers}. Exact decimals."""
    if not paths:
        return {}
    bal = "reportingPeriodActualEndBalanceAmount"
    dq = "currentDelinquencyStatus"
    groups = []
    for name, lo, hi in GROUPS:
        cond = f"{LATE} and {dq} >= {lo}" + (f" and {dq} <= {hi}" if hi else "")
        groups.append(f"count(*) filter (where {cond}) \"n {name}\", "
                      f"coalesce(sum({bal}) filter (where {cond}), 0) \"b {name}\"")
    left = f"{dq} > 30 and zeroBalanceCode is not null"
    repo = "lower(cast(repossessedIndicator as varchar)) = 'true'"
    q = f"""
    select cik, cast(seq as int) seq, count(*) loan_rows,
           count(*) filter (where {LATE}) late_count,
           coalesce(sum({bal}) filter (where {LATE}), 0) late_balance,
           {", ".join(groups)},
           count(*) filter (where {LATE} and coalesce({bal}, 0) <= 0) late_zero_balance_n,
           count(*) filter (where {LATE} and {bal} < 0) late_below_zero_n,
           coalesce(sum({bal}) filter (where {LATE} and {bal} < 0), 0) late_below_zero_balance,
           count(*) filter (where zeroBalanceCode is null and {bal} < 0) pool_below_zero_n,
           coalesce(sum({bal}) filter (where zeroBalanceCode is null and {bal} < 0), 0) pool_below_zero_balance,
           count(*) filter (where {left}) late_left_pool_n,
           coalesce(sum({bal}) filter (where {left}), 0) late_left_pool_balance,
           coalesce(sum({bal}) filter (where zeroBalanceCode is null), 0) pool_balance_loan_file,
           count(*) filter (where zeroBalanceCode is null and {dq} is null) empty_days_late_n,
           count(*) filter (where zeroBalanceCode is null and {dq} is null and {repo}) empty_days_late_repossessed_n,
           coalesce(sum({bal}) filter (where zeroBalanceCode is null and {dq} is null and {repo}), 0)
               empty_days_late_repossessed_balance,
           count(*) filter (where zeroBalanceCode is null and {bal} is null) empty_balance_n,
           count(*) filter (where reportingPeriodEndingDate is null) missing_period_n,
           coalesce(sum({bal}) filter (where zeroBalanceCode is null and {dq} is null), 0) empty_days_late_balance,
           count(assetNumber) - count(distinct assetNumber) duplicate_loan_ids,
           count(*) - count(assetNumber) missing_loan_ids,
           mode(reportingPeriodEndingDate) period_end,
           count(distinct reportingPeriodEndingDate) period_values
    from read_parquet({_sql_list(paths)}, hive_partitioning = false) group by all"""
    con = duckdb.connect()
    cur = con.execute(q)
    cols = [d[0] for d in cur.description]
    return {(r["cik"], r["seq"]): r for r in (dict(zip(cols, row)) for row in cur.fetchall())}


# ---------------------------------------------------------------- report side

DASHES = labels.DASHES
N = r"\{\d+\}"   # Santander / AmeriCredit line numbers, e.g. {85}


def _cnt(g):
    return rf"(?P<{g}>[\d,]+|[–—�-])"


def _amt(g):
    return rf"\(?\$?\s?(?P<{g}>[\d,]+(?:\.\d+)?|[–—�-])\)?"


def _pct(g):
    return rf"(?P<{g}>\d+\.\d+|[–—�-])\s?%"


def _num(s):
    s = s.strip()
    return Decimal(0) if s in DASHES else Decimal(s.replace(",", ""))


def _decimals(s):
    s = s.strip()
    return 0 if s in DASHES or "." not in s else len(s.split(".")[1])


def _line(m, g, lines=1, start=None, line=None):
    """One printed report number; text = the report words it came from (from group `start` if given);
    line = the report's own number for that line (e.g. 74e), if it prints one."""
    a = m.start(start) if start else m.start()
    return {"value": _num(m.group(g)), "decimals": _decimals(m.group(g)), "lines": lines,
            "text": m.string[a:m.end()][:300], "line": line}


def _braced(s):
    """Santander / AmeriCredit line number: '{85} Total' -> '85'."""
    m = re.search(r"\{(\d+)\}", s)
    return m.group(1) if m else None


def _carmax_line(t, words, item=None):
    """CarMax numbers its items ('74. Delinquency Analysis ... e. Total Past Due'): -> '74e', or '5' for an item."""
    if item is None:
        m = re.search(rf"(\d+)\.\s*{words}", t, re.I)
        return m.group(1) if m else None
    head, sub = re.search(rf"(\d+)\.\s*{item}", t, re.I), re.search(rf"\b([a-z])\.\s*{words}", t, re.I)
    return head.group(1) + sub.group(1).lower() if head and sub else None


def _read_carmax(t):
    out = {}
    m = re.search(rf"Total Past Due \([^)]*\)\s*{_cnt('n')}\s*{_amt('b')}", t, re.I)
    if m:
        ln = _carmax_line(t, "Total Past Due", item="Delinquency Analysis")
        out["late_count"], out["late_balance"] = _line(m, "n", line=ln), _line(m, "b", line=ln)
    m = re.search(rf"Delinquent Loans as a percentage of end of period Pool Balance \([^)]*\)\s*{_pct('p')}", t, re.I)
    if m:
        out["late_share"] = _line(m, "p", line=_carmax_line(t, "Delinquent Loans as a percentage",
                                                            item="Delinquency Analysis"))
    m = re.search(rf"Pool Balance on the close of the last day of the related Collection Period\s*{_amt('b')}", t, re.I)
    if m:
        out["pool_balance"] = {**_line(m, "b", line=_carmax_line(t, "Pool Balance on the close of the last day of "
                                                                    "the related")), "basis": END}
    if "late_share" in out:
        out["late_share"]["basis"] = END          # "Delinquent Loans as a percentage of end of period Pool Balance"
    groups = {}
    for g, label in CARMAX_GROUPS:
        m = re.search(rf"{label} days past due\s*{_cnt('n')}\s*{_amt('b')}", t, re.I)
        if m:
            groups[g] = (_num(m.group("n")), _num(m.group("b")))
    if len(groups) == len(CARMAX_GROUPS):
        out["groups"] = groups
    return out


CARMAX_GROUPS = (("31-60", "31 to 60"), ("61-90", "61 to 90"), ("91-120", "91 to 120"), ("121+", "121 or more"))
CARMAX_SOURCE = ("Rule source: CarMax Auto Owner Trust 2019-1 prospectus (424B5, 16 Jan 2019, "
                 "https://www.sec.gov/Archives/edgar/data/1762278/000119312519012796/d685855d424b5.htm): the servicer "
                 "may extend payment due dates; a loan's balance is the principal still owed.")
CARMAX_OTHER = (" Read for CarMax 2019-1 only; the same servicer (CarMax Auto Finance) runs this trust, "
                "but this trust's own prospectus has not been read yet.")
ALLY_ROWS = (r"31 - 60 days", r"61 - 90 days", r"91 - 120 days", r"> 120 days")
ALLY_LINE = "delinquency rows 31-60, 61-90, 91-120 and > 120 days"


def _read_ally(t):
    out, rows = {}, []
    for label in ALLY_ROWS:
        m = re.search(rf"(?<![\d.]){label}\s+{_cnt('n')}\s+{_amt('b')}\s+{_pct('p')}", t, re.I)
        if not m:
            rows = None
            break
        rows.append(m)
    if rows:
        text = " | ".join(m.group(0) for m in rows)
        k = len(rows)
        ln = ALLY_LINE       # Ally numbers no lines: name the 4 rows that are added
        out["late_count"] = {"value": sum(_num(m.group("n")) for m in rows), "decimals": 0, "lines": k, "text": text,
                             "line": ln}
        out["late_balance"] = {"value": sum(_num(m.group("b")) for m in rows),
                               "decimals": max(_decimals(m.group("b")) for m in rows), "lines": k, "text": text,
                               "line": ln}
        out["late_share"] = {"value": sum(_num(m.group("p")) for m in rows),
                             "decimals": max(_decimals(m.group("p")) for m in rows), "lines": k, "text": text,
                             "line": ln}
    # table row: Original | Beginning | Ending
    m = re.search(rf"Aggregate Receivables Principal Balance\s*{_amt('o')}\s*{_amt('s')}\s*{_amt('e')}", t, re.I)
    if m:
        out["pool_balance"] = {**_line(m, "e"), "basis": END, "column": "Ending"}
    if "late_share" in out:
        out["late_share"]["basis"] = END          # late balance / Ending balance reproduces Ally's percents (128/128)
    return out


def _read_santander(t):
    out = {}
    m = re.search(rf"121\s?\+ days delinquent\s*{N}\s*{_cnt('n0')}\s+{_amt('b0')}\s+{_pct('p0')}\s*(?P<tot>{N}\s*Total)\s*{N}\s*"
                  rf"{_cnt('n')}\s+{_amt('b')}\s+{_pct('p')}", t, re.I)
    if m:
        out["late_count"], out["late_balance"], out["late_share"] = (
            _line(m, g, start="tot", line=_braced(m.group("tot"))) for g in "nbp")
    m = re.search(rf"End of period aggregate Principal Balance\s*{N}\s*{_amt('b')}", t, re.I)
    if m:
        out["pool_balance"] = {**_line(m, "b", line=_braced(m.group(0))), "basis": END}
    if "late_share" in out:
        out["late_share"]["basis"] = END          # late balance / end-of-period balance reproduces it (160/160)
    return out


END, BEGIN = "end of period", "beginning of period"
AMERICREDIT_SHARE = ("AmeriCredit prints its late percentages against the beginning-of-month balance and adds the "
                     "rounded line percentages (checked on 158 of 158 report months); our share uses the "
                     "end-of-month pool balance, so the two are different measures")


def _read_americredit(t):
    out = {}
    m = re.search(rf"91-120 days\s*{N}\s*{_cnt('n0')}\s+{_amt('b0')}\s+{_pct('p0')}\s*(?P<tot>{N}\s*Total)\s*{N}\s*"
                  rf"{_cnt('n')}\s+{_amt('b')}\s+{_pct('p')}", t, re.I)
    if m:
        ln = _braced(m.group("tot"))
        out["late_count"], out["late_balance"] = _line(m, "n", start="tot", line=ln), _line(m, "b", start="tot", line=ln)
        out["late_share"] = {**_line(m, "p", start="tot", line=ln), "not_comparable": AMERICREDIT_SHARE}
    m = re.search(rf"End of period Aggregate Principal Balance\s*{N}\s*{_amt('b')}", t, re.I)
    if m:
        out["pool_balance"] = {**_line(m, "b", line=_braced(m.group(0))), "basis": END}
    if "late_share" in out:
        out["late_share"]["basis"] = BEGIN        # see AMERICREDIT_SHARE
    return out


READERS = {"CarMax": _read_carmax, "Ally": _read_ally, "Santander Drive": _read_santander,
           "AmeriCredit": _read_americredit}


def read_report(trust, text):
    reader = READERS.get(labels._lender(trust))
    return reader(text) if reader else {}


# ---------------------------------------------------------------- comparison


def _s(d):
    """Decimal -> plain text without trailing zeros or exponent."""
    if d is None:
        return None
    d = Decimal(d)
    return "0" if d == 0 else format(d.normalize(), "f")


def compare(measure_name, ours, rep):
    """-> (status, reason, tolerance text, difference). rep is the report line dict or None."""
    if rep is None:
        return NO_EVIDENCE, "the report has no line for this number", None, None
    if rep.get("not_comparable"):
        return NO_EVIDENCE, rep["not_comparable"], None, None
    diff = Decimal(ours) - rep["value"]
    if measure_name == "late_count":
        ok, tol = diff == 0, "exact"
    elif measure_name == "late_balance":
        if rep["decimals"] == 0 and rep["value"] >= 1000:
            limit = Decimal(str(config.ROUNDED_TOL)) * rep["lines"]
            ok, tol = abs(diff) <= limit, f"within ${_s(limit)} (the report prints whole dollars)"
        elif rep["decimals"] == 0:      # docs/validation_spec.md 4: below $1,000 the check must be exact
            ok, tol = abs(diff) < Decimal("0.005"), "to the cent (whole-dollar line below $1,000: no rounding allowance)"
        else:
            ok, tol = abs(diff) < Decimal("0.005"), "to the cent"
    else:
        limit = Decimal("0.5") * Decimal(10) ** -rep["decimals"] * rep["lines"]
        ok = abs(diff) <= limit
        tol = f"within {_s(limit)} points ({rep['lines']} printed line(s) rounded to {rep['decimals']} decimals)"
    if ok:
        return RECONCILED, "matches the report", tol, diff
    return NOT_RECONCILED, f"differs from the report by {_s(diff)}", tol, diff


def reason_code(status, rep, diff):
    """docs/validation_spec.md reason code for a compared number."""
    if status == RECONCILED:
        return "EXACT" if diff == 0 else "ROUNDED"
    if status == NOT_RECONCILED:
        return "VALUE_MISMATCH"
    return "LINE_NOT_FOUND" if rep is None else "NOT_COMPARABLE"


def _group(dq):
    for name, lo, hi in GROUPS:
        if dq >= lo and (hi is None or dq <= hi):
            return name
    return None


def extended_next_month(keys):
    """Late loans (LATE rule) of each given month whose payment-extension count (paymentExtendedNumber) is higher in the
    NEXT month's loan file -> {(cik, seq): {group: [(assetNumber, balance), ...]}}. A modification flag alone is not
    enough: it can mean other changes. (CarMax, all months: 10,361 late loans flagged as modified next month, 9,658 of
    them with a higher extension count.) A month with a next file but no such loan maps
    to {}; a month without a next file (e.g. the trust's last month) is left out, because it cannot be checked."""
    this, nxt, out = [], [], {}
    for cik, seq in keys:
        a = LOANS / f"cik={cik}" / f"seq={seq:03d}.parquet"
        b = LOANS / f"cik={cik}" / f"seq={seq + 1:03d}.parquet"
        if a.exists() and b.exists():
            this.append(a)
            nxt.append(b)
            out[(cik, seq)] = {}
    if not this:
        return {}
    q = f"""
    with a as (select cik, cast(seq as int) seq, assetNumber id, currentDelinquencyStatus dq,
                      coalesce(reportingPeriodActualEndBalanceAmount, 0) bal, coalesce(paymentExtendedNumber, 0) ext
               from read_parquet({_sql_list(this)}, hive_partitioning = false) where {LATE}),
         n as (select cik, cast(seq as int) - 1 seq, assetNumber id, coalesce(paymentExtendedNumber, 0) ext
               from read_parquet({_sql_list(nxt)}, hive_partitioning = false))
    select a.cik, a.seq, a.id, a.dq, a.bal from a join n using (cik, seq, id)
    where n.ext > a.ext order by a.cik, a.seq, a.dq, a.id"""
    for cik, seq, id_, dq, bal in duckdb.connect().execute(q).fetchall():
        out.setdefault((cik, seq), {}).setdefault(_group(dq), []).append((id_, Decimal(bal)))
    return out


MAX_SEARCH = 3   # name at most 3 loans per group; a larger gap is reported as "not found"
WEAK_MATCH = 3   # a match of this many loans is labelled weaker; see WEAK_TEST
WEAK_TEST = "in our test, made-up gaps (the real gap moved by up to $1,000) found a 3-loan match 4 times in 1,600 tries"
EXT, EXT_WEAK = "consistent with extension timing", "consistent with extension timing (3 loans, weaker)"
ZERO = "consistent with report-only $0 loans"


def _find(cands, k, total):
    """k loans from cands whose balances add up to total exactly, or None."""
    if k < 1 or k > MAX_SEARCH or len(cands) > 300:
        return None
    for combo in combinations(cands, k):
        if sum(b for _, b in combo) == total:
            return combo
    return None


def explain_groups(rep_groups, numbers, extended):
    """Explain a CarMax gap group by group. -> (text, gap_kind). See step 5 in the module docstring.
    extended: this month's extended_next_month() entry, or None when there is no next month's file to look in."""
    parts, kinds = [], set()
    for name, _, _ in GROUPS:
        rn, rb = rep_groups[name]
        on, ob = Decimal(numbers[f"n {name}"]), Decimal(numbers[f"b {name}"])
        dn, db = on - rn, ob - rb
        if dn == 0 and abs(db) < Decimal("0.005"):
            continue
        label = f"{name} days late (ours {_s(on)} loans ${_s(ob)}, report {_s(rn)} loans ${_s(rb)})"
        found = zero_extra = None
        if abs(db) < Decimal("0.005") and dn < 0:
            found, zero_extra = (), -dn
        elif db > 0:
            for j in range(1, MAX_SEARCH + 1):
                hit = _find((extended or {}).get(name, []), j, db)
                if hit and j - dn >= 0:
                    found, zero_extra = hit, j - dn
                    break
        if found is None:
            kinds.add("not found")
            note = ""
            if extended is None:
                note = " (no next month's loan file, so extensions cannot be checked)"
            elif db > 0 and dn > MAX_SEARCH:
                note = f" ({_s(dn)} loans; we name at most {MAX_SEARCH} per group)"
            parts.append(f"{label}: cause not found{note}")
            continue
        why = []
        if found:
            weak = len(found) >= WEAK_MATCH
            kinds.add(EXT_WEAK if weak else EXT)
            why.append(f"{len(found)} of our late loans ({', '.join(i for i, _ in found)}; together "
                       f"${_s(sum(b for _, b in found))}) have a higher payment-extension count in the next month's "
                       "loan file and add up to the gap to the cent; if the report already treated their due dates as "
                       "extended, it would not count them as late. The loan file does not say when the extension was "
                       "granted, so this is not proven"
                       + (f" (3 loans: weaker, because 3 balances can add up to a gap by chance; {WEAK_TEST})"
                          if weak else ""))
        if zero_extra:
            kinds.add(ZERO)
            why.append(f"the report counts {zero_extra} more late loan(s) than we do with the same balance to the cent; "
                       f"{zero_extra} extra loan(s) owing $0 would fit, but different loans with the same total would "
                       "look the same, so this is not proven")
        parts.append(f"{label}: possible explanation (fits the totals, not proven): " + "; and ".join(why))
    return "; ".join(parts), " + ".join(sorted(kinds)) or None


def month_status(statuses):
    s = dict(statuses)
    if HELD in s.values():
        return HELD
    if NOT_RECONCILED in s.values():
        return FAILED
    if s["late_count"] == RECONCILED and s["late_balance"] == RECONCILED and s["late_share"] in (RECONCILED, NO_EVIDENCE):
        return PASSED
    return NO_EVIDENCE


def _period(period_end):
    """Loan file reporting period 'MM-DD-YYYY' -> 'YYYY-MM'."""
    if not period_end:
        return None
    mm, _, yyyy = str(period_end).split("-")
    return f"{yyyy}-{mm}"


POOL_ENDED = re.compile(r"\{(\d+)\}\s*([^{}]*?(?:Option|Optional Purchase|Clean[- ]?up|Redemption)[^{}]*?)\s*\{\1\}"
                        r"\s*\$?\s*([\d,]+(?:\.\d+)?)", re.I)


def _buyback(report_text):
    """The report's own line saying the pool was ended (the seller's buy-back or clean-up call), with an amount above
    $0, as (line, words, amount), or None. AmeriCredit: {6} "Seller's Exercise of 10% Option"."""
    for m in POOL_ENDED.finditer(report_text or ""):
        if Decimal(m.group(3).replace(",", "")) > 0:
            return m.group(1), m.group(2).strip(), m.group(3)
    return None


def _empty_pool(pool, report_text):
    """Why the report's pool is empty, in its own words: the $0 end balance, and the buy-back line if it prints one."""
    words = "the report's end-of-period pool balance is $0" + (f" (line {pool['line']})" if pool.get("line") else "")
    b = _buyback(report_text)
    return f'{words}; line {b[0]} "{b[1]}": ${b[2]}' if b else words


def _gate(numbers, report_text, report_month):
    """Month-level checks, in the order of docs/validation_spec.md 5.1 -> (status, reason_code, reason) or None."""
    if numbers is None:
        return NO_EVIDENCE, "FILING_MISSING", "no converted loan file for this month"
    if report_text is None:
        return NO_EVIDENCE, "FILING_MISSING", "no servicer report on disk for this month"
    if numbers["loan_rows"] == 0 or numbers["period_end"] is None:
        return HELD, "AUDIT_FAILED", "the loan file has no loans or no reporting period"
    if numbers["period_values"] != 1 or numbers["missing_period_n"]:
        return HELD, "PERIOD_MISMATCH", (f"the loan file states {numbers['period_values']} reporting periods and "
                                         f"{numbers['missing_period_n']} loans have none; one file must cover one month")
    if _period(numbers["period_end"]) != report_month:
        return HELD, "PERIOD_MISMATCH", (f"the loan file is for {_period(numbers['period_end'])}, the report is for "
                                         f"{report_month} (the two filings are not the same month)")
    if numbers["duplicate_loan_ids"] or numbers["missing_loan_ids"]:
        return HELD, "AUDIT_FAILED", (f"the loan file has {numbers['duplicate_loan_ids']} repeated and "
                                      f"{numbers['missing_loan_ids']} empty loan numbers, so a loan could be counted twice")
    return None


def _repossessed_blanks(numbers, lender):
    """(loans, balance, note) for in-pool loans with an empty days-late field that the lender's own notes explain as
    repossessed cars, or None when the notes say nothing about it (see lender_notes.blank_days_late_is_repossessed)."""
    note = lender_notes.blank_days_late_is_repossessed(lender)
    if not note or not numbers["empty_days_late_repossessed_n"]:
        return None
    return numbers["empty_days_late_repossessed_n"], Decimal(numbers["empty_days_late_repossessed_balance"]), note


def _incomplete(numbers, lender=None):
    """Input check (docs/validation_spec.md 5.2): loans in the pool whose late status cannot be known -> reason or None.
    An empty days-late field that the lender's notes explain (repossessed car) is known, so it does not count here."""
    bits = []
    unknown_n, unknown_bal = numbers["empty_days_late_n"], Decimal(numbers["empty_days_late_balance"])
    known = _repossessed_blanks(numbers, lender)
    if known:
        unknown_n, unknown_bal = unknown_n - known[0], unknown_bal - known[1]
    if unknown_n:
        bits.append(f"{unknown_n} loan(s) in the pool have an empty days-late field (they owe ${_s(unknown_bal)})")
    if numbers["empty_balance_n"]:
        bits.append(f"{numbers['empty_balance_n']} loan(s) in the pool have an empty balance")
    if not bits:
        return None
    return " and ".join(bits) + ", so we cannot tell whether they are late"


def _denominator(rep, numbers, lender):
    """What the late share is divided by, and whether the loan file's own pool balance agrees with it.
    The share divides by the REPORT's pool, so loans below $0 in the loan file do not change it; but for a lender
    whose below-$0 rule is not settled they do change the loan-file pool, so that comparison is held (spec 2.3)."""
    pool, share = rep.get("pool_balance"), rep.get("late_share")
    out = {"denominator_amount": None, "denominator_source": None, "denominator_basis": None,
           "report_share_basis": share.get("basis") if share else None, "loan_file_pool_balance": None,
           "pool_check": None, "pool_difference": None}
    if pool:
        out.update(denominator_amount=pool["value"], denominator_basis=pool.get("basis"),
                   denominator_source=f"servicer report (Ex. 99.1"
                                      + (f", line {pool['line']}" if pool.get("line") else "") + f"): {pool['text']}"
                                      + (f" [{pool['column']} column]" if pool.get("column") else ""))
    if numbers is not None:
        out["loan_file_pool_balance"] = Decimal(numbers["pool_balance_loan_file"])
        if pool:
            st, _, _, diff = compare("late_balance", out["loan_file_pool_balance"], pool)
            if lender in BELOW_ZERO_UNSETTLED and numbers["pool_below_zero_n"]:
                st = HELD
            out["pool_check"], out["pool_difference"] = st, diff
    return out


def _fit(k, value, rep):
    """How a value compares with the report line, in words, using the same tolerance as compare()."""
    st, reason, _, _ = compare(k, value, rep)
    return "would match the report" if st == RECONCILED else reason.replace("differs", "would differ", 1)


def _diagnostic(label, k, value, rep):
    """A labelled calculation under another reading of an unsettled rule (contracts.evidence.Diagnostic)."""
    if value is None or rep is None:
        return {"label": label, "computed_value": value, "difference": None, "matches_report": None}
    st, _, _, diff = compare(k, value, rep)
    return {"label": label, "computed_value": value, "difference": diff, "matches_report": st == RECONCILED}


INCLUDED = "late loans below $0 counted (rules-v2 rule; provisional, not approved for this lender)"
EXCLUDED = "late loans below $0 left out (diagnostic only, not approved)"


def evaluate(month, numbers, report_text, stamp, extended=None):
    """Evidence records (contracts.evidence.EvidenceRecord) for one trust-month. month: plan row + loan file info;
    numbers: measure() output or None; extended: this month's part of extended_next_month() (used only to explain a
    CarMax gap)."""
    lender = labels._lender(month.get("trust"))
    base = {"cik": month["cik"], "trust": month.get("trust"), "lender": lender,
            "seq": month["seq"], "report_month": (month.get("report_date") or "")[:7] or None,
            "report_date": month.get("report_date"), "amended": bool(month.get("amended")),
            "report_url": month.get("cert_url"), "report_accession": month.get("tend_accession"),
            "loan_url": month.get("loan_url"), "loan_accession": month.get("loan_accession"),
            "rules_version": RULES_VERSION, **stamp}
    gate = _gate(numbers, report_text, base["report_month"])
    incomplete = _incomplete(numbers, lender) if numbers is not None and gate is None else None
    known_blanks = _repossessed_blanks(numbers, lender) if numbers is not None and gate is None else None
    rep = read_report(month.get("trust"), report_text) if report_text is not None else {}
    pool = rep.get("pool_balance")
    missed = lender_notes.late_rule_words(month["cik"])
    # spec 2.3: the report's pool is $0 because the report says the seller bought it back, while the loan file still
    # shows a pool above $0. A $0 pool alone is not enough: then a mismatch stays a mismatch and a hold stays a hold.
    bought_back = (numbers is not None and gate is None and pool is not None and pool["value"] == 0
                   and Decimal(numbers["pool_balance_loan_file"]) > 0 and _buyback(report_text) is not None)
    ours = {}
    if numbers is not None and gate is None:          # a failed gate: no totals are used (validation spec 5.1)
        ours["late_count"] = Decimal(numbers["late_count"])
        ours["late_balance"] = Decimal(numbers["late_balance"])
        if pool and pool["value"] > 0:
            ours["late_share"] = (ours["late_balance"] / pool["value"] * 100).quantize(Q8)
    # spec 2.3: a CarMax late loan below $0 leaves the late-loan rule unsettled for this month
    unsettled = None
    if ours and lender in BELOW_ZERO_UNSETTLED and numbers["late_below_zero_n"]:
        n0, b0 = numbers["late_below_zero_n"], Decimal(numbers["late_below_zero_balance"])
        left_out = {"late_count": ours["late_count"] - n0, "late_balance": ours["late_balance"] - b0}
        if "late_share" in ours:
            left_out["late_share"] = (left_out["late_balance"] / pool["value"] * 100).quantize(Q8)
        unsettled = (f"{n0} late loan(s) in the pool owe less than $0 (together -${_s(-b0)}); CarMax's filings do not "
                     "say whether its report counts such loans, and its reports fit neither choice every month, so "
                     "this number is held until the team settles the rule (docs/validation_spec.md 2.3)", left_out)
    groups = {}
    if numbers is not None:
        groups = {name: {"loans": numbers[f"n {name}"], "balance": numbers[f"b {name}"]} for name, _, _ in GROUPS}
    rows = []
    for k in MEASURES:
        r = rep.get(k)
        inputs = {"late_groups": groups} if k != "late_share" and groups else {}
        if numbers is not None:
            inputs.update(loan_rows=numbers["loan_rows"], loan_file_period_end=numbers["period_end"],
                          late_loans_owing_zero_or_less=numbers["late_zero_balance_n"],
                          late_loans_below_zero={"loans": numbers["late_below_zero_n"],
                                                 "balance": numbers["late_below_zero_balance"]},
                          pool_loans_below_zero={"loans": numbers["pool_below_zero_n"],
                                                 "balance": numbers["pool_below_zero_balance"]},
                          late_status_but_zero_balance_code_not_counted={
                              "loans": numbers["late_left_pool_n"], "balance": numbers["late_left_pool_balance"]},
                          loans_in_pool_with_empty_days_late={
                              "loans": numbers["empty_days_late_n"], "balance": numbers["empty_days_late_balance"]},
                          loans_in_pool_with_empty_balance=numbers["empty_balance_n"])
            if numbers["duplicate_loan_ids"] or numbers["missing_loan_ids"]:
                inputs["repeated_loan_numbers"] = numbers["duplicate_loan_ids"]
                inputs["empty_loan_numbers"] = numbers["missing_loan_ids"]
            if numbers["period_values"] != 1 or numbers["missing_period_n"]:
                inputs["loan_file_period_values"] = numbers["period_values"]
                inputs["loans_without_period"] = numbers["missing_period_n"]
        denominator = {}
        if k == "late_share":
            denominator = _denominator(rep, numbers if gate is None else None, lender)
            inputs.update(late_balance=ours.get("late_balance"),     # kept here too for readers of `inputs`
                          report_pool_balance=pool["value"] if pool else None,
                          report_pool_balance_text=pool["text"] if pool else None,
                          loan_file_pool_balance=denominator["loan_file_pool_balance"])
            if gate is None and numbers is not None and numbers["pool_balance_loan_file"]:
                inputs["share_with_loan_file_pool"] = (
                    Decimal(numbers["late_balance"]) / Decimal(numbers["pool_balance_loan_file"]) * 100).quantize(Q8)
        diagnostics = []
        if gate:
            status, code, reason = gate
            tol = diff = None
        elif k not in ours:
            tol = diff = None
            if pool:
                status, code, reason = NO_EVIDENCE, "NOT_COMPARABLE", f"{_empty_pool(pool, report_text)}: nothing to divide by"
            else:
                status, code, reason = NO_EVIDENCE, "LINE_NOT_FOUND", "the report prints no pool balance to divide by"
        else:
            status, reason, tol, diff = compare(k, ours[k], r)
            code = reason_code(status, r, diff)
            blanks = ""
            if known_blanks and k != "late_share":
                n_rep, b_rep, note = known_blanks
                blanks = (f"; {n_rep} loan(s) in the pool (owing ${_s(b_rep)}) have an empty days-late field and are "
                          f"marked repossessed: {lender}'s own notes ({note['source'].split(' in ')[0]}, item "
                          f"{note['item']}) say the field is empty when the car was repossessed, so they are known and "
                          "not counted as late")
            if status == NOT_RECONCILED and bought_back:
                status, code, tol, diff = NO_EVIDENCE, "NOT_COMPARABLE", None, None
                reason = (f"{_empty_pool(pool, report_text)}, while the loan file still lists these loans as in the "
                          f"pool: the two describe the pool at different moments, so they cannot be compared "
                          f"(our number {_s(ours[k])}, the report {_s(r['value'])})"
                          + (f"; also, {incomplete}" if incomplete else ""))
            reason += blanks
            if incomplete and status != NO_EVIDENCE:  # spec 5.2 / 5.3: held, but our value, report value and difference stay
                was = "our number would match the report" if status == RECONCILED else f"our number {reason}"
                status = HELD
                code = "INPUTS_NOT_RECONCILED" if k == "late_share" else "INPUT_INCOMPLETE"
                reason = (f"{incomplete}; if none of them is late, {was}" if k != "late_share" else
                          f"held because late_balance is held ({incomplete}); {was}")
            elif unsettled and status != NO_EVIDENCE:  # spec 2.3: provisional value, both readings shown, held
                why, left_out = unsettled
                status, code = HELD, "DEFINITION_UNRESOLVED"
                reason = (f"{why}. Counting them (provisional): {_s(ours[k])}, {_fit(k, ours[k], r)}; leaving them "
                          f"out (diagnostic): {_s(left_out[k])}, {_fit(k, left_out[k], r)}. Neither is an approved "
                          "answer")
                diagnostics = [_diagnostic(INCLUDED, k, ours[k], r), _diagnostic(EXCLUDED, k, left_out[k], r)]
        rows.append({**base, "measure": k, "definition": f"{DEFINITIONS[k]}. {missed}", "formula": FORMULAS[k],
                     "unit": UNITS[k],
                     "computed_value": ours.get(k), "inputs": inputs,
                     "reported_value": r["value"] if r else None, "report_line": r.get("line") if r else None,
                     "report_method": None if not r else ("one line" if r["lines"] == 1 else f"sum of {r['lines']} lines"),
                     "report_text": r["text"] if r else None,
                     "tolerance": tol, "difference": diff, "status": status, "reason_code": code, "reason": reason,
                     "explanation": None, "gap_kind": None, "diagnostics": diagnostics,
                     **{c: denominator.get(c) for c in DENOMINATOR_COLUMNS}})
    if rep.get("groups") and numbers is not None and gate is None and any(r["status"] == NOT_RECONCILED for r in rows):
        text, kind = explain_groups(rep["groups"], numbers, extended)
        source = CARMAX_SOURCE if str(month["cik"]) == "1762278" else CARMAX_SOURCE + CARMAX_OTHER
        for r in rows:
            if r["status"] == NOT_RECONCILED:
                r["explanation"], r["gap_kind"] = f"{text}. {source}", kind
    return [EvidenceRecord(**r) for r in rows]


DENOMINATOR_COLUMNS = ("denominator_amount", "denominator_source", "denominator_basis", "report_share_basis",
                       "loan_file_pool_balance", "pool_check", "pool_difference")


# ---------------------------------------------------------------- storage

SCHEMA = contract.PARQUET_SCHEMA         # one row = one contracts.evidence.EvidenceRecord (to_row / from_row)
MONTH_SCHEMA = pa.schema([
    ("cik", pa.string()), ("trust", pa.string()), ("seq", pa.int32()), ("report_month", pa.string()),
    ("status", pa.string()), ("late_count", pa.string()), ("late_balance", pa.string()), ("late_share", pa.string()),
    ("reason", pa.string()), ("gap_kind", pa.string()), ("explanation", pa.string()), ("run_id", pa.string()),
])


def _write(table, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    pq.write_table(table, part, compression="zstd")
    os.replace(part, path)


def _merge(rows, path, schema, keys):
    """Replace the rows of the given (cik, seq) months in an existing file, keep every other month."""
    new = pa.Table.from_pylist(rows, schema=schema)
    if path.exists() and keys is not None:
        old = pq.read_table(path).to_pylist()
        new = pa.Table.from_pylist([r for r in old if (r["cik"], r["seq"]) not in keys] + rows, schema=schema)
    return new.sort_by([("cik", "ascending"), ("seq", "ascending")])


# ---------------------------------------------------------------- run


def _scope(only):
    """None means every month. Anything else is exactly these (cik, seq) months, and each must have a loan file.
    So an empty or mistyped selection stops the run here, before anything is written: it can never turn into a full
    rerun (PR #32 review)."""
    if only is None:
        return None
    only = set(only)
    if not only:
        raise SystemExit("no months selected; nothing written (leave out --cik for every month)")
    missing = only - {(f["cik"], f["seq"]) for f in loan_files()}
    if missing:
        raise SystemExit("no loan file for " + ", ".join(f"CIK {c} seq {s}" for c, s in sorted(missing))
                         + "; nothing written")
    return only


def months_to_check(only=None):
    """Loan files (manifest) joined with their report (plan rows), in a stable order. only=None: every month."""
    plans, out = {}, []
    for f in loan_files():
        if only is not None and (f["cik"], f["seq"]) not in only:
            continue
        if f["cik"] not in plans:
            plans[f["cik"]] = {r["seq"]: r for r in (discover.load_plan(f["cik"]) or [])}
        p = plans[f["cik"]].get(f["seq"], {})
        out.append({**p, "cik": f["cik"], "seq": f["seq"], "loan_url": f["url"], "loan_accession": f["loan_accession"]})
    return out


def run(only=None):
    t0 = time.time()
    only = _scope(only)
    if only is not None and EVIDENCE.exists() and not pq.read_schema(EVIDENCE).equals(SCHEMA, check_metadata=False):
        raise SystemExit(f"{EVIDENCE} was saved in an older layout; run every month once first "
                         "(python -m pipeline.evidence), so old and new rows are not mixed")
    months = months_to_check(only)
    stamp = {"rules_version": RULES_VERSION, "code_hash": config.code_hash(), "run_id": config.RUN_ID,
             "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    paths = {(m["cik"], m["seq"]): LOANS / f"cik={m['cik']}" / f"seq={m['seq']:03d}.parquet" for m in months}
    numbers = measure([p for p in paths.values() if p.exists()])
    extended = extended_next_month([(m["cik"], m["seq"]) for m in months if labels._lender(m.get("trust")) == "CarMax"])
    rows, mrows = [], []
    for m in months:
        cert = config.RAW / m["cik"] / str(m.get("tend_accession")) / "ex991.htm"
        text = certs.to_text(cert.read_text(encoding="utf-8", errors="ignore")) if cert.exists() else None
        ev = evaluate(m, numbers.get((m["cik"], m["seq"])), text, stamp, extended.get((m["cik"], m["seq"])))
        rows += [contract.to_row(r) for r in ev]
        st = {r.measure: r.status for r in ev}
        status = month_status(st)
        why = [f"{r.measure}: {r.reason}" for r in ev if r.status != RECONCILED]
        mrows.append({"cik": m["cik"], "trust": m.get("trust"), "seq": m["seq"], "report_month": ev[0].report_month,
                      "status": status, **st, "reason": "; ".join(why) or "all 3 numbers match the report",
                      "gap_kind": next((r.gap_kind for r in ev if r.gap_kind), None),
                      "explanation": next((r.explanation for r in ev if r.explanation), None),
                      "run_id": config.RUN_ID})
    _write(_merge(rows, EVIDENCE, SCHEMA, only), EVIDENCE)          # only=None: a full run replaces the files
    _write(_merge(mrows, MONTHS, MONTH_SCHEMA, only), MONTHS)
    by = {s: [f"{r['cik']}-{r['seq']:03d}" for r in mrows if r["status"] == s] for s in (PASSED, FAILED, HELD, NO_EVIDENCE)}
    rec = {"run_id": config.RUN_ID, "rules_version": RULES_VERSION, "schema_version": contract.SCHEMA_VERSION,
           "code_hash": stamp["code_hash"],
           "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "seconds": round(time.time() - t0, 1), "months": len(mrows), "only": sorted(f"{c}-{s}" for c, s in only or []),
           **{f"{s} months": len(v) for s, v in by.items()}, "failed": by[FAILED], "held": by[HELD],
           NO_EVIDENCE: by[NO_EVIDENCE]}
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    with open(RUNS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def summary():
    con = duckdb.connect()
    m = MONTHS.as_posix()
    e = EVIDENCE.as_posix()
    print(con.execute(f"""
      select trust, count(*) n_months, count(*) filter (where status='passed') passed,
             count(*) filter (where status='failed') failed, count(*) filter (where status='held') held,
             count(*) filter (where status='{NO_EVIDENCE}') no_evidence
      from read_parquet('{m}') group by trust order by trust""").fetchdf().to_string(index=False))
    print()
    print(con.execute(f"""
      select lender, measure, status, count(*) n from read_parquet('{e}')
      group by all order by lender, measure, status""").fetchdf().to_string(index=False))
    print()
    print(con.execute(f"""
      select trust, gap_kind, count(*) failed_months from read_parquet('{m}')
      where status = 'failed' group by all order by trust, gap_kind""").fetchdf().to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cik")
    ap.add_argument("--seq", type=int, nargs="+")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args(argv)
    if a.summary:
        summary()
        return
    if a.seq and a.cik is None:
        ap.error("--seq needs --cik (which trust?); nothing written")
    only = None                                       # no --cik: every month
    if a.cik is not None:                             # --cik "" is a selection too, not a full run
        trust = {(m["cik"], m["seq"]) for m in loan_files() if m["cik"] == a.cik}
        if not trust:
            ap.error(f"no loan files for CIK {a.cik!r}; nothing written")
        only = {(a.cik, s) for s in a.seq} if a.seq else trust
    rec = run(only)
    print(json.dumps({k: v for k, v in rec.items() if k not in ("failed", "held", NO_EVIDENCE)}, indent=1))
    for s in ("failed", "held", NO_EVIDENCE):
        if rec[s]:
            print(f"{s}: {', '.join(rec[s][:40])}{' ...' if len(rec[s]) > 40 else ''}")


if __name__ == "__main__":
    sys.exit(main())
