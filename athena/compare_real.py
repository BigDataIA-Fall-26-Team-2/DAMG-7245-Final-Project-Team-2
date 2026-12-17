"""Compare an Athena result CSV (athena/late_measures.sql on loan_month_v2) with the pipeline's evidence.parquet.

    python -m athena.compare_real validation/samples/athena/athena_carmax_2019_1.csv path/to/evidence.parquet

Every month in the CSV is compared field by field with the loan-file values the pipeline stored:
loan rows, late count, late balance, the 4 day groups (loans and balance), late loans below $0,
empty days-late and empty balance counts, and the loan-file pool balance. Exact equality, no tolerance.
"""
import csv
import json
import sys
from decimal import Decimal

import pyarrow.parquet as pq

GROUPS = {"31-60": ("n_31_60", "b_31_60"), "61-90": ("n_61_90", "b_61_90"),
          "91-120": ("n_91_120", "b_91_120"), "121+": ("n_121_plus", "b_121_plus")}


def compare(csv_path, evidence_path):
    athena = {(r["cik"], int(r["seq"])): r for r in csv.DictReader(open(csv_path, newline=""))}
    ciks = {cik for cik, _ in athena}
    pipe = {}
    for r in pq.read_table(evidence_path).to_pylist():
        if r["cik"] in ciks:
            pipe.setdefault((r["cik"], r["seq"]), {})[r["measure"]] = r
    out = {"months_athena": len(athena), "months_pipeline": len(pipe),
           "same_months": set(athena) == set(pipe), "fields": 0, "mismatches": []}

    def check(key, name, a, b):
        out["fields"] += 1
        if not a == b:
            out["mismatches"].append({"cik": key[0], "seq": key[1], "field": name, "athena": str(a), "pipeline": str(b)})

    for key in sorted(set(athena) & set(pipe)):
        a, p = athena[key], pipe[key]
        inp = json.loads(p["late_count"]["inputs"])
        check(key, "loan_rows", int(a["loan_rows"]), inp["loan_rows"])
        check(key, "late_count", Decimal(a["late_count"]), p["late_count"]["computed_value"])
        check(key, "late_balance", Decimal(a["late_balance"]), p["late_balance"]["computed_value"])
        for g, (n, b) in GROUPS.items():
            check(key, f"loans {g}", int(a[n]), inp["late_groups"][g]["loans"])
            check(key, f"balance {g}", Decimal(a[b]), Decimal(inp["late_groups"][g]["balance"]))
        check(key, "late_below_zero", int(a["late_below_zero_n"]), inp["late_loans_below_zero"]["loans"])
        check(key, "empty_days_late", int(a["empty_days_late_n"]), inp["loans_in_pool_with_empty_days_late"]["loans"])
        check(key, "empty_balance", int(a["empty_balance_n"]), inp["loans_in_pool_with_empty_balance"])
        pool = p.get("late_share", {}).get("loan_file_pool_balance")
        if pool is not None:
            check(key, "pool_balance", Decimal(a["pool_balance_loan_file"]), pool)
    out["run_id"] = sorted({m["run_id"] for v in pipe.values() for m in v.values()})
    return out


if __name__ == "__main__":
    res = compare(sys.argv[1], sys.argv[2])
    print(f"Months: Athena {res['months_athena']}, pipeline {res['months_pipeline']}, same months: {res['same_months']}")
    print(f"Evidence run: {', '.join(res['run_id'])}")
    print(f"Fields compared: {res['fields']}, mismatches: {len(res['mismatches'])}")
    for m in res["mismatches"][:20]:
        print("  MISMATCH", m)
    sys.exit(0 if res["same_months"] and not res["mismatches"] else 1)
