"""Run measures.sql in DuckDB and apply the hold rules before any number is used."""
from decimal import Decimal
from pathlib import Path
import duckdb

SQL = (Path(__file__).parent / "measures.sql").read_text()


def compute(con: duckdb.DuckDBPyConnection, trust_id: str, period: str) -> dict:
    row = con.execute(SQL, {"trust_id": trust_id, "period": period}).fetchone()
    cols = ["late_count", "late_balance", "pool_balance", "owing_missing_days",
            "missing_balance", "duplicate_ids", "loans"]
    r = dict(zip(cols, row))

    # Hold rules: never publish a number built on bad input.
    if r["loans"] == 0:
        return {"held": True, "reason": "Empty loan file."}
    if r["duplicate_ids"]:
        return {"held": True, "reason": f"{r['duplicate_ids']} duplicate loan IDs."}
    if r["missing_balance"]:
        return {"held": True, "reason": f"{r['missing_balance']} loans missing ending balance."}
    if r["owing_missing_days"]:
        return {"held": True, "reason": f"{r['owing_missing_days']} owing loans missing days past due."}

    late_balance = Decimal(str(r["late_balance"])).quantize(Decimal("0.01"))
    pool = Decimal(str(r["pool_balance"])).quantize(Decimal("0.01"))
    return {
        "held": False,
        "late_count": int(r["late_count"]),
        "late_balance": late_balance,
        "pool_balance": pool,
        "late_share": (late_balance / pool * 100) if pool else None,
    }
