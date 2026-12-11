"""Reconciliation gate: do the loan-level totals appear in the lender's own certificate?

For each total we report one of:
  EXACT     equal to the cent
  ROUNDED   within $1 of a whole-dollar number in the certificate (some lenders round)
  CLOSE     within CLOSE_TOL_PCT of the nearest certificate number (reported, NOT passed)
  ZERO      our total is $0 and the certificate number it is compared with is also 0 (a verified zero)
  NOT_FOUND nothing close (this includes our $0 against a non-zero certificate number: that is a mismatch)
A month PASSES only when (rule set RULES_VERSION in config):
  - the loan file's own reporting period is the month of the 10-D,
  - BOTH the beginning and the ending pool balance are EXACT/ROUNDED (two different 9-10 digit amounts),
  - and at least 2 of the other dollar totals (31-60, 61-90, 91-120 days late, charged off) are EXACT/ROUNDED.
Loan counts and zero values are reported but never count toward passing (small numbers match by chance).
Every matched number is stored with the certificate text just before it ("evidence") and how many times that
value occurs in the certificate, so a reviewer can see which line it came from.
"""
import duckdb

from . import config, labels

CORE = ["end_balance", "begin_balance", "loans_with_balance", "dq31_60", "dq61_90", "dq91_120", "dq31_60_n", "dq61_90_n",
        "dq91_120_n", "charged_off"]


NEEDED = ["reportingPeriodActualEndBalanceAmount", "reportingPeriodBeginningLoanBalanceAmount", "currentDelinquencyStatus",
          "chargedoffPrincipalAmount", "actualPrincipalCollectedAmount", "actualInterestCollectedAmount",
          "recoveredAmount", "zeroBalanceCode", "reportingPeriodEndingDate"]


def loan_totals(parquet_path):
    # Early months can lack a field entirely (e.g. no charge-offs yet, so no chargedoffPrincipalAmount column).
    # A missing column is treated as empty (NULL), which is what it means in the filing.
    con = duckdb.connect()
    have = set(con.execute(f"select * from read_parquet('{parquet_path.as_posix()}') limit 0").fetchdf().columns)
    fill = ", ".join(f"NULL::DOUBLE as {c}" for c in NEEDED if c not in have)
    src = f"(select *{', ' + fill if fill else ''} from read_parquet('{parquet_path.as_posix()}'))"
    q = f"""
    with x as (select coalesce(reportingPeriodActualEndBalanceAmount,0) eb,
                      coalesce(reportingPeriodBeginningLoanBalanceAmount,0) bb,
                      coalesce(currentDelinquencyStatus,0) dq,
                      coalesce(chargedoffPrincipalAmount,0) co,
                      coalesce(actualPrincipalCollectedAmount,0) pc,
                      coalesce(actualInterestCollectedAmount,0) ic,
                      coalesce(recoveredAmount,0) rec,
                      zeroBalanceCode is not null zb,
                      reportingPeriodEndingDate ped
               from {src})
    select count(*) rows, sum(bb::DECIMAL(18,2)) begin_balance, sum(eb::DECIMAL(18,2)) end_balance, count(*) filter (where eb>0) loans_with_balance,
      sum(pc::DECIMAL(18,2)) principal_collected, sum(ic::DECIMAL(18,2)) interest_collected, sum(co::DECIMAL(18,2)) charged_off, sum(rec::DECIMAL(18,2)) recoveries,
      sum(eb::DECIMAL(18,2)) filter (where dq between 31 and 60 and eb>0) dq31_60, count(*) filter (where dq between 31 and 60 and eb>0) dq31_60_n,
      sum(eb::DECIMAL(18,2)) filter (where dq between 61 and 90 and eb>0) dq61_90, count(*) filter (where dq between 61 and 90 and eb>0) dq61_90_n,
      sum(eb::DECIMAL(18,2)) filter (where dq between 91 and 120 and eb>0) dq91_120, count(*) filter (where dq between 91 and 120 and eb>0) dq91_120_n,
      sum(eb) filter (where dq>=61 and eb>0) dq61p,
      coalesce(sum(eb::DECIMAL(18,2)) filter (where not zb), 0) end_balance_active,
      count(*) filter (where eb>0 and not zb) loans_with_balance_active,
      count(*) filter (where not zb) loans_open,
      mode(ped) period_end, count(distinct ped) period_end_values
    from x"""
    r = con.execute(q).fetchdf().iloc[0].to_dict()
    out = {}
    for k, v in r.items():
        if k == "period_end":
            out[k] = v
        else:
            out[k] = float(v) if v is not None and v == v else 0.0
    return out


def period_matches(totals, report_date):
    """The loan file states its own reporting period (MM-DD-YYYY); it must be the 10-D's reporting month."""
    pe = totals.get("period_end")
    if not pe or not report_date:
        return None
    mm, _, yyyy = str(pe).split("-")
    return f"{yyyy}-{mm}" == str(report_date)[:7]


COUNT_ITEMS = {"loans_with_balance", "dq31_60_n", "dq61_90_n", "dq91_120_n", "rows"}


def classify(value, cert_numbers, money=True):
    best = min(cert_numbers, key=lambda x: abs(x - value)) if cert_numbers else None
    if best is None:
        return "NOT_FOUND", None
    d = abs(best - value)
    if abs(value) < config.EXACT_TOL:
        # A zero is only a ZERO when the number it is compared with is zero too (PR #30 review: our $0 against a
        # certificate line of $5,940,159.20 used to come back as ZERO and count as matched downstream).
        return ("ZERO", best) if d < config.EXACT_TOL else ("NOT_FOUND", best)
    if d < config.EXACT_TOL:
        return "EXACT", best
    # ROUNDED is only for dollar amounts (some lenders print whole dollars); loan counts must match exactly.
    if money and best == int(best) and d <= config.ROUNDED_TOL and value >= 1000:
        return "ROUNDED", best
    if d / abs(value) * 100 <= config.CLOSE_TOL_PCT:
        return "CLOSE", best
    return "NOT_FOUND", best


# Second definition, tried only when the first fails: some lenders (seen at Ally) keep a balance in the loan
# file on loans that left the pool this month (zeroBalanceCode set: repurchased / charged off), while their
# certificate excludes them. Which definition matched is recorded on the item, never hidden.
ALT = {"end_balance": [("end_balance_active", "excludes loans with a zero-balance code this month")],
       "loans_with_balance": [("loans_with_balance_active", "excludes loans with a zero-balance code this month"),
                              ("loans_open", "every loan without a zero-balance code (incl. zero/credit balances)")]}


MONEY_ITEMS = ["dq31_60", "dq61_90", "dq91_120", "charged_off"]


def _evidence(spans, text, value):
    hits = [sp for sp in spans if abs(sp[0] - value) < 1e-9]
    if not hits or text is None:
        return None, len(hits)
    _, a, b = hits[0]
    return text[max(0, a - 110):b + 15].strip(), len(hits)


def _check(k, v, totals, candidates, money):
    """Grade v against candidate certificate numbers; try labelled alternative definitions if the first fails."""
    status, best = classify(v, candidates, money=money)
    row = {"loan_file": v, "certificate_nearest": best, "status": status, "definition": "all loans"}
    if status not in ("EXACT", "ROUNDED"):
        for alt_key, note in ALT.get(k, []):
            if alt_key not in totals or totals[alt_key] == v:
                continue
            s2, b2 = classify(totals[alt_key], candidates, money=money)
            if s2 in ("EXACT", "ROUNDED"):
                row.update(loan_file=totals[alt_key], certificate_nearest=b2, status=s2, definition=note,
                           loan_file_all_loans=v)
                break
    return row


def reconcile(totals, cert_numbers, text=None, period_ok=None, trust=None):
    """cert_numbers: list of (value, start, end) from certs.number_spans (or plain floats, without evidence).

    trust: trust name. For lenders with labeled rules (labels.py) every dollar total is compared ONLY with the
    number on its named certificate line ("label" method); search anywhere in the document is kept as information
    but cannot pass a month. Other lenders fall back to search ("search" method) and are marked unconfirmed."""
    spans = [c if isinstance(c, tuple) else (c, -1, -1) for c in cert_numbers]
    values = [v for v, _, _ in spans]
    labeled_lender = text is not None and labels.has_rules(trust)
    out = []
    for k in CORE:
        v = totals.get(k, 0.0)
        money = k not in COUNT_ITEMS
        if labeled_lender and k in labels.RULES[labels._lender(trust)]:
            lab_v, lab_txt = labels.read(trust, k, text)
            search_best = classify(v, values, money=money)[1]
            if lab_v is None:
                row = {"loan_file": v, "certificate_nearest": None, "status": "LABEL_MISSING", "definition": "all loans"}
            else:
                row = _check(k, v, totals, [lab_v], money)
                if row["status"] == "NOT_FOUND" and lab_v != 0 and abs(row["loan_file"] - lab_v) / max(abs(lab_v), 1) * 100 <= config.CLOSE_TOL_PCT:
                    row["status"] = "CLOSE"
                if v == 0 and lab_v == 0:
                    row["status"] = "ZERO"
            row.update(item=k, method="label", evidence=lab_txt, search_nearest=search_best)
            note = labels.NOTES.get((labels._lender(trust), k))
            if note:
                row["note"] = note
        else:
            row = _check(k, v, totals, values, money)
            row.update(item=k, method="search")
            if row["certificate_nearest"] is not None and row["status"] != "NOT_FOUND":
                row["evidence"], row["occurrences"] = _evidence(spans, text, row["certificate_nearest"])
        out.append({"item": row.pop("item"), **row})
    ok = {r["item"] for r in out if r["status"] in ("EXACT", "ROUNDED")}
    money_ok = [k for k in MONEY_ITEMS if k in ok]
    zero_items = {r["item"] for r in out if r["status"] == "ZERO"}
    if period_ok is False:
        passed, reason = False, "loan file reporting period is not the 10-D month"
    elif "end_balance" not in ok:
        passed, reason = False, "end balance does not match the certificate"
    elif "begin_balance" not in ok:
        passed, reason = False, "beginning balance does not match the certificate"
    elif len(money_ok) < 2:
        passed, reason = False, f"only {len(money_ok)} of 4 other dollar totals matched"
    else:
        passed, reason = True, "pass" if labeled_lender else "pass (search mode: lender has no labeled rules yet)"
    return passed, reason, out, zero_items
