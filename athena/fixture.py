"""The fixed fixture for the Athena check: two small hand-made loan files, converted with the real converter
(pipeline/parse.py), so the columns and types are exactly the ones the pipeline writes.

Each loan is there to catch one way an engine (or a rule) could go wrong. The expected answers were worked out by
hand and are kept in athena/expected.json; tests/test_athena_parity.py checks the SQL against them.
"""
from pathlib import Path

from pipeline import parse


def loan(n, dq=None, bal=None, zb=None, end="07-31-2022"):
    tags = [("assetNumber", n), ("reportingPeriodBeginningDate", end[:3] + "01" + end[5:]),
            ("reportingPeriodEndingDate", end)]
    if bal is not None:
        tags.append(("reportingPeriodActualEndBalanceAmount", bal))
    if dq is not None:
        tags.append(("currentDelinquencyStatus", str(dq)))
    if zb is not None:
        tags.append(("zeroBalanceCode", zb))
    return tags


# Trust "1", July 2022: the day boundaries, $0 and below-$0 balances, loans that left the pool, exact decimals.
TRUST_1 = [
    loan("L01", dq=0, bal="5000.00"),             # on time
    loan("L02", dq=30, bal="2000.00"),            # 30 days: NOT more than 30
    loan("L03", dq=31, bal="1000.10"),            # 31-60 (first late day)
    loan("L04", dq=60, bal="250.25"),             # 31-60 (last day of the group)
    loan("L05", dq=61, bal="2000.20"),            # 61-90 (first day)
    loan("L06", dq=90, bal="99.99"),              # 61-90 (last day)
    loan("L07", dq=91, bal="1234.56"),            # 91-120 (first day)
    loan("L08", dq=120, bal="0.01"),              # 91-120 (last day; one cent)
    loan("L09", dq=121, bal="300.30"),            # 121+ (first day)
    loan("L10", dq=45, bal="0.00"),               # late, owes $0, still in the pool: counted, adds $0
    loan("L11", dq=50, bal="-12.34"),             # late with a credit balance: counted, adds -12.34
    loan("L12", dq=90, bal="0.00", zb="4"),       # charged off: left the pool, not counted
    loan("L13", dq=200, bal="777.77", zb="1"),    # paid off with a stale late status: not counted, not in the pool
    loan("L14", dq=33, bal="1000.12345678"),      # all 8 decimals must survive (a float would lose them)
    loan("L15", dq=0, bal="987654321.98"),        # a large amount next to small ones (float rounding)
]

# Trust "2", June 2022: empty fields. The SQL counts them; pipeline/evidence.py then holds the month.
TRUST_2 = [
    loan("M1", dq=31, bal="100.00", end="06-30-2022"),
    loan("M2", dq=0, bal="900.00", end="06-30-2022"),
    loan("M3", bal="50.00", end="06-30-2022"),    # empty days-late field
    loan("M4", dq=95, end="06-30-2022"),          # late, but an empty balance: counted, adds nothing
]

FILES = (("1", 1, TRUST_1), ("2", 1, TRUST_2))


def build(out_dir):
    """Write the fixture as flat Parquet files (no sub-folders, so one Athena table can read the folder).
    -> list of paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for cik, seq, loans in FILES:
        body = "".join("<assets>" + "".join(f"<{t}>{v}</{t}>" for t, v in x) + "</assets>" for x in loans)
        xml = out_dir / f"fixture_{cik}_{seq:03d}.xml"
        xml.write_bytes(('<?xml version="1.0" encoding="UTF-8"?><assetData xmlns="http://www.sec.gov/edgar/'
                         f'document/absee/autoloan/assetdata">{body}</assetData>').encode())
        out = out_dir / f"fixture_{cik}_{seq:03d}.parquet"
        parse.parse_ex102(xml, out, {"cik": cik, "seq": str(seq), "loan_accession": "0000000000-22-000001"})
        xml.unlink()
        paths.append(out)
    return paths
