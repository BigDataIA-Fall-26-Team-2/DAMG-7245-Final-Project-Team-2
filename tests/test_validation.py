"""Rule tests for M1 (validation spec, README 5.7 stages 3 and 5). Run: pytest -q"""
import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from validation.definitions import DEFINITIONS
from validation.evidence import EvidenceRecord
from validation.matching import compare
from validation.measures import compute
from validation.demo import SAMPLE, build_records, check_delinquency_claim

D = Decimal

# ---------- matching rule ----------

def test_count_exact():
    assert compare("count", 1335, 1335)[0] == "reconciled"
    assert compare("count", 1334, 1335)[0] == "not_reconciled"

def test_money_to_the_cent():
    assert compare("USD", D("8500588.72"), D("8500588.72"))[0] == "reconciled"
    assert compare("USD", D("500000.01"), D("500000.00"))[0] == "not_reconciled"

def test_whole_dollar_two_dollar_rule():
    assert compare("USD", D("1234567.40"), D("1234568"), printed_whole_dollars=True)[0] == "reconciled"
    assert compare("USD", D("1234565.99"), D("1234568"), printed_whole_dollars=True)[0] == "not_reconciled"
    assert compare("USD", D("998.60"), D("999"), printed_whole_dollars=True)[0] == "not_reconciled"  # below $1,000

def test_share_at_printed_precision():
    assert compare("percent", D("5.979431285"), D("5.9794"))[0] == "reconciled"
    assert compare("percent", D("5.9790"), D("5.9794"))[0] == "not_reconciled"

def test_missing_values_never_zero():
    assert compare("USD", None, D("10"))[0] == "held"
    assert compare("USD", D("10"), None)[0] == "no_comparable_evidence"

# ---------- definitions and evidence contract ----------

def test_three_definitions():
    assert set(DEFINITIONS) == {"late_count", "late_balance", "late_share"}
    assert all(d.days_late_threshold == 30 for d in DEFINITIONS.values())

def test_evidence_record_rejects_bad_status():
    with pytest.raises(ValidationError):
        EvidenceRecord(trust_id="1", trust_name="x", period="2022-07", measure="late_share",
                       unit="percent", computed_value=None, reported_value=None, difference=None,
                       formula="", inputs={}, report_line="74f", filing_url="", status="verified",
                       reason="")

# ---------- CarMax sample (hand-recorded expected values) ----------

def test_carmax_shares_reconcile_from_certificate_inputs():
    recs = [r for r in build_records(json.loads(SAMPLE.read_text())) if r.measure == "late_share"]
    assert [r.status for r in recs] == ["reconciled", "reconciled"]

def test_carmax_delinquency_claim_is_ambiguous():
    res = check_delinquency_claim(json.loads(SAMPLE.read_text()))
    assert res["moves"] == {"late_count": "up", "late_balance": "down", "late_share": "up"}
    assert res["verdict"] == "ambiguous"
    assert res["late_balance_change"] == D("-415179.38")

# ---------- measure SQL and hold rules on small synthetic loan files ----------

def _con(rows):
    con = duckdb.connect()
    con.execute("CREATE TABLE loan_month (trust_id VARCHAR, period VARCHAR, asset_number VARCHAR, "
                "end_balance DECIMAL(18,2), days_past_due INTEGER)")
    if rows:
        con.executemany("INSERT INTO loan_month VALUES ('T','2022-07',?,?,?)", rows)
    return con

def test_sql_bucket_edges_and_paid_off_loans():
    # 30 days is not late; 31 is; a paid-off loan (balance 0) never counts
    r = compute(_con([("a", "100.00", 30), ("b", "200.00", 31), ("c", "300.00", 121), ("d", "0", 90)]), "T", "2022-07")
    assert r["late_count"] == 2 and r["late_balance"] == D("500.00") and r["pool_balance"] == D("600.00")

def test_sql_holds_duplicate_ids():
    assert compute(_con([("a", "1", 0), ("a", "1", 0)]), "T", "2022-07")["held"]

def test_sql_holds_owing_loan_missing_days():
    r = compute(_con([("a", "100.00", None)]), "T", "2022-07")
    assert r["held"] and "days past due" in r["reason"]

def test_sql_paid_off_loan_missing_days_is_fine():
    assert not compute(_con([("a", "0", None), ("b", "50.00", 0)]), "T", "2022-07")["held"]

def test_sql_holds_empty_file():
    assert compute(_con([]), "T", "2022-07")["held"]
