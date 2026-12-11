"""Shared test data: a small set of evidence records built in code (no data file needed).

CarMax 2019-1 June and July 2022 carry the six certificate numbers (1,331 / 1,335 loans;
$14,433,950.26 / $14,018,770.88; 5.7598% / 5.9794%), all reconciled. A second, made-up trust adds a
reconciled, a not_reconciled and a held record, so tests can check that only reconciled numbers are
served as verified.
"""
from decimal import Decimal

import pytest

from contracts.evidence import EvidenceRecord, Inputs

CARMAX = dict(cik="1762278", trust="CarMax Auto Owner Trust 2019-1", lender="CarMax")
OTHER = dict(cik="9999999", trust="Example Auto Trust 2020-1", lender="Example")
DEFS = {"late_count": ("loans", "Loans more than 30 days past due", "count(late loans)"),
        "late_balance": ("USD", "Principal owed by late loans", "sum(balance of late loans)"),
        "late_share": ("percent", "late_balance as a percent of the pool balance", "late_balance / pool * 100")}


def make_record(trust, month, seq, measure, value, status="reconciled", reason_code="EXACT", computed=None,
                reason="matches the report"):
    unit, definition, formula = DEFS[measure]
    value = Decimal(value)
    computed = value if computed is None else Decimal(computed)
    return EvidenceRecord(
        **trust, seq=seq, report_month=month, report_date=f"{month}-28", measure=measure, definition=definition,
        formula=formula, unit=unit, computed_value=computed, inputs=Inputs(), reported_value=value,
        report_line="74", report_method="one line", report_text="t", tolerance="exact",
        difference=computed - value, status=status, reason_code=reason_code, reason=reason,
        report_url="https://www.sec.gov/example", report_accession="a", loan_url="l", loan_accession="b",
        rules_version="rules-v2.e6")


@pytest.fixture(scope="session")
def evidence_records():
    r = []
    for month, seq, count, balance, share in (("2022-06", 42, "1331", "14433950.26", "5.7598"),
                                              ("2022-07", 43, "1335", "14018770.88", "5.9794")):
        r += [make_record(CARMAX, month, seq, "late_count", count),
              make_record(CARMAX, month, seq, "late_balance", balance),
              make_record(CARMAX, month, seq, "late_share", share)]
    r += [make_record(OTHER, "2022-07", 20, "late_count", "500"),
          make_record(OTHER, "2022-07", 20, "late_balance", "2000000.00", status="not_reconciled",
                      reason_code="VALUE_MISMATCH", computed="2000100.00", reason="differs by $100.00"),
          make_record(OTHER, "2022-07", 20, "late_share", "3.1000", status="held",
                      reason_code="DEFINITION_UNRESOLVED", reason="pool balance basis not settled")]
    return r


@pytest.fixture(scope="session")
def sql_store(evidence_records):
    from agent.sql_store import SqlStore
    s = SqlStore(evidence_records)
    yield s
    s.close()
