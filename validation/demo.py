"""Demo: CarMax 2019-1, June-July 2022, as shared evidence records, and the 'delinquency increased' check.

Run from the repo root:  python -m validation.demo

What this demo is, and is not:
  - Late count and late balance are the report's own numbers (status `reported`). The demo does not read the loan
    file; pipeline/evidence.py does that.
  - The late share is also `reported` (line 74f). Its recalculation from the report's own lines (74e / 5 x 100),
    compared with line 74f using the production comparison (pipeline.evidence.compare), is kept as a labelled
    diagnostic. That checks the report's arithmetic only, so no demo record is ever verified (is_verified is False).
    These records are printed only, never saved to the evidence store.
"""
import json
import re
from decimal import Decimal
from pathlib import Path

from contracts.evidence import RECONCILED, REPORTED, Diagnostic, EvidenceRecord, Inputs
from pipeline.evidence import END, Q8, compare

from .definitions import DEFINITIONS, RULES_VERSION

SAMPLE = Path(__file__).parent / "samples" / "carmax_2019_1_jun_jul_2022.json"

SEQ = {"2022-06": 42, "2022-07": 43}                       # the trust's loan-file number for each month
REPORT_DATE = {"2022-06": "2022-06-30", "2022-07": "2022-07-31"}
DEMO_RULES = f"{RULES_VERSION} (demo: report arithmetic only)"
NOT_LOAN_VERIFIED = ("recomputed from the report's own lines 74e and 5, not from the loan file: this checks the "
                     "report's arithmetic and is not loan-verified evidence")
DIAGNOSTIC_LABEL = "share recomputed from report lines 74e / 5 x 100 (report arithmetic check, not loan-verified)"
POOL_SOURCE = ("servicer report (Ex. 99.1, line 5): Pool Balance on the close of the last day of the related "
               "Collection Period")

# The loan file's own pool balance, as pipeline/evidence.py found it (tests/test_evidence.py, CarMax seq 43).
# It differs from the report's line 5 by $16,705.21, so the share on the loan-file pool is about 5.9790%, not the
# report's 5.9794%. The pool check is held because one loan in the pool owes -$5.16 (CarMax, spec 2.3).
LOAN_FILE_POOL = {"2022-07": Decimal("234466608.75")}


def _accession(url):
    """https://www.sec.gov/Archives/edgar/data/<cik>/<18 digits>/... -> 0000000000-00-000000, or None."""
    m = re.search(r"/data/\d+/(\d{18})/", url or "")
    return f"{m.group(1)[:10]}-{m.group(1)[10:12]}-{m.group(1)[12:]}" if m else None


def build_records(sample: dict) -> list[EvidenceRecord]:
    records = []
    for period, m in sample["months"].items():
        count = Decimal(m["late_count_line74"])
        bal, pool = Decimal(m["late_balance_line74"]), Decimal(m["pool_balance_line5"])
        common = dict(cik=str(sample["trust_id"]), trust=sample["trust_name"], lender="CarMax", seq=SEQ[period],
                      report_month=period, report_date=REPORT_DATE.get(period), report_url=m["filing_url"],
                      report_accession=_accession(m["filing_url"]), loan_url=None, loan_accession=None,
                      rules_version=DEMO_RULES, report_text=None, tolerance=None)
        for name, value in (("late_count", count), ("late_balance", bal)):
            d = DEFINITIONS[name]
            records.append(EvidenceRecord(
                **common, measure=name, definition=d.numerator, formula=f"taken from report line {d.report_line}",
                unit=d.unit, computed_value=None, inputs=Inputs(), reported_value=value, report_line=d.report_line,
                report_method="one line", difference=None, status=REPORTED, reason_code="REPORTED_ONLY",
                reason=f"the report's own number (line {d.report_line}); this demo does not read the loan file"))

        d = DEFINITIONS["late_share"]
        share = (bal / pool * 100).quantize(Q8)
        rep = {"value": Decimal(m["late_share_line74f"]), "decimals": d.printed_decimals, "lines": 1,
               "text": "line 74f", "line": d.report_line}
        status, reason, tol, diff = compare("late_share", share, rep)
        lf_pool = LOAN_FILE_POOL.get(period)
        records.append(EvidenceRecord(
            **common, measure="late_share", definition=f"late_balance / {d.denominator} x 100",
            formula=f"taken from report line {d.report_line}", unit=d.unit,
            computed_value=None, reported_value=rep["value"], report_line=d.report_line, report_method="one line",
            difference=None, status=REPORTED, reason_code="REPORTED_ONLY",
            reason=(f"the report's own number (line {d.report_line}); the diagnostic {NOT_LOAN_VERIFIED} and "
                    f"{'matches' if status == RECONCILED else 'does not match'} the printed line ({tol})"),
            diagnostics=[Diagnostic(label=DIAGNOSTIC_LABEL, computed_value=share, difference=diff,
                                    matches_report=status == RECONCILED)],
            inputs=Inputs(late_balance=bal, report_pool_balance=pool, loan_file_pool_balance=lf_pool,
                          share_with_loan_file_pool=(bal / lf_pool * 100).quantize(Q8) if lf_pool else None),
            denominator_amount=pool, denominator_source=POOL_SOURCE, denominator_basis=END, report_share_basis=END,
            loan_file_pool_balance=lf_pool, pool_check="held" if lf_pool else None,
            pool_difference=lf_pool - pool if lf_pool else None))
    return records


def direction(before, after):
    return "up" if after > before else "down" if after < before else "flat"


def check_delinquency_claim(sample: dict, claimed: str = "up") -> dict:
    """'Delinquency increased' names no measure. Compare all three."""
    j, l = sample["months"]["2022-06"], sample["months"]["2022-07"]
    moves = {
        "late_count": direction(int(j["late_count_line74"]), int(l["late_count_line74"])),
        "late_balance": direction(Decimal(j["late_balance_line74"]), Decimal(l["late_balance_line74"])),
        "late_share": direction(Decimal(j["late_share_line74f"]), Decimal(l["late_share_line74f"])),
    }
    if len(set(moves.values())) > 1:
        verdict = "ambiguous"
    else:
        verdict = "supported" if claimed in moves.values() else "contradicted"
    change = Decimal(l["late_balance_line74"]) - Decimal(j["late_balance_line74"])
    return {"moves": moves, "verdict": verdict, "late_balance_change": change}


def main():
    sample = json.loads(SAMPLE.read_text())
    print(f"\n{sample['trust_name']}: evidence records (report arithmetic only, not loan-verified)\n")
    print(f"{'Month':8} {'Measure':13} {'Reported':>16} {'Recomputed*':>12}  {'Status':9} Verified")
    for r in build_records(sample):
        diag = r.diagnostics[0] if r.diagnostics else None
        comp = f"{diag.computed_value:.4f}" if diag else "-"
        print(f"{r.report_month:8} {r.measure:13} {str(r.reported_value):>16} {comp:>12}  {r.status:9} {r.is_verified}")
    print("* diagnostic only: recomputed from report lines 74e / 5, not from the loan file")
    for period, lf in LOAN_FILE_POOL.items():
        m = sample["months"][period]
        print(f"\n{period} share on the loan file's own pool: "
              f"{Decimal(m['late_balance_line74']) / lf * 100:.4f}% (report basis: {m['late_share_line74f']}%)")

    res = check_delinquency_claim(sample)
    print('\nClaim: "CarMax delinquency increased in July 2022."')
    for k, v in res["moves"].items():
        print(f"  {k:13} {v}")
    print(f"  Verdict: {res['verdict'].upper()}")
    print(f"  Suggested wording: four more loans were over 30 days late, "
          f"but their balance fell by ${-res['late_balance_change']:,}.\n")


if __name__ == "__main__":
    main()
