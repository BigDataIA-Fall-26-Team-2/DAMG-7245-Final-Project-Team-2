"""Demo: CarMax June-July 2022 evidence records and the 'delinquency increased' check.

Run from the repo root:  python -m validation.demo
"""
import json
from decimal import Decimal
from pathlib import Path

from .definitions import DEFINITIONS
from .evidence import EvidenceRecord
from .matching import compare

SAMPLE = Path(__file__).parent / "samples" / "carmax_2019_1_jun_jul_2022.json"


def build_records(sample: dict) -> list[EvidenceRecord]:
    """Recompute the late share from the certificate's own inputs and check it
    against the printed line 74f. Count and balance are taken as reported until
    the loan-file run (measures.sql) is wired in."""
    records = []
    for period, m in sample["months"].items():
        bal, pool = Decimal(m["late_balance_line74"]), Decimal(m["pool_balance_line5"])
        share = bal / pool * 100
        status, reason, diff = compare("percent", share, Decimal(m["late_share_line74f"]),
                                       printed_decimals=DEFINITIONS["late_share"].printed_decimals)
        common = dict(trust_id=sample["trust_id"], trust_name=sample["trust_name"],
                      period=period, filing_url=m["filing_url"])
        records += [
            EvidenceRecord(**common, measure="late_count", unit="count",
                           computed_value=None, reported_value=Decimal(m["late_count_line74"]),
                           difference=None, formula="reported line 74",
                           inputs={}, report_line="74a-e",
                           status="reported",
                           reason="Reported value; loan-file count added when measures.sql runs on Parquet."),
            EvidenceRecord(**common, measure="late_balance", unit="USD",
                           computed_value=None, reported_value=bal, difference=None,
                           formula="reported line 74", inputs={}, report_line="74a-e",
                           status="reported",
                           reason="Reported value; loan-file balance added when measures.sql runs on Parquet."),
            EvidenceRecord(**common, measure="late_share", unit="percent",
                           computed_value=share, reported_value=Decimal(m["late_share_line74f"]),
                           difference=diff, formula="late_balance / pool_balance x 100",
                           inputs={"late_balance": bal, "pool_balance": pool},
                           report_line="74f", status=status, reason=reason),
        ]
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
    print(f"\n{sample['trust_name']}: evidence records\n")
    print(f"{'Month':8} {'Measure':13} {'Reported':>16} {'Recomputed':>12}  Status")
    for r in build_records(sample):
        comp = f"{r.computed_value:.4f}" if r.computed_value is not None else "-"
        print(f"{r.period:8} {r.measure:13} {str(r.reported_value):>16} {comp:>12}  {r.status}")

    res = check_delinquency_claim(sample)
    print('\nClaim: "CarMax delinquency increased in July 2022."')
    for k, v in res["moves"].items():
        print(f"  {k:13} {v}")
    print(f"  Verdict: {res['verdict'].upper()}")
    print(f"  Suggested wording: four more loans were over 30 days late, "
          f"but their balance fell by ${-res['late_balance_change']:,}.\n")


if __name__ == "__main__":
    main()
