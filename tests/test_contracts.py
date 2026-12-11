"""Tests for the shared evidence record (contracts/evidence.py): the field rules, and an exact trip through Parquet
for every status. Run:  .conda-env/python.exe -m pytest -q tests
"""
from decimal import Decimal

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from contracts import evidence as C
from contracts.evidence import EvidenceRecord, Inputs, Loans


def record(**kw):
    """A reconciled CarMax 2019-1 July 2022 late_balance record (the README example); kw changes fields."""
    base = dict(cik="1762278", trust="CarMax Auto Owner Trust 2019-1", lender="CarMax", seq=43, report_month="2022-07",
                report_date="2022-07-31", measure="late_balance", definition="d", formula="f", unit="USD",
                computed_value=Decimal("14018770.88"), inputs=Inputs(loan_rows=27731),
                reported_value=Decimal("14018770.88"), report_line="74e", report_method="one line", report_text="t",
                tolerance="to the cent", difference=Decimal("0.00"), status="reconciled", reason_code="EXACT",
                reason="matches the report", report_url="u", report_accession="a", loan_url="l", loan_accession="b",
                rules_version="rules-v2.e6")
    return EvidenceRecord(**{**base, **kw})


SHARE = dict(measure="late_share", unit="percent", computed_value=Decimal("5.97943129"),
             reported_value=Decimal("5.9794"), difference=Decimal("0.00003129"), reason_code="ROUNDED",
             denominator_amount=Decimal("234449903.54"), denominator_basis="end of period",
             report_share_basis="end of period", loan_file_pool_balance=Decimal("234466608.75"),
             pool_check="not_reconciled", pool_difference=Decimal("16705.21"),
             inputs=Inputs(late_balance=Decimal("14018770.88"), share_with_loan_file_pool=Decimal("5.97903290")))

ONE_OF_EACH = [
    record(**SHARE),
    record(measure="late_count", unit="loans", computed_value=Decimal(1332), reported_value=Decimal(1331),
           difference=Decimal(1), status="not_reconciled", reason_code="VALUE_MISMATCH", reason="differs by 1",
           explanation="possible explanation (fits the totals, not proven)", gap_kind="consistent with extension timing",
           inputs=Inputs(late_groups={"31-60": Loans(loans=836, balance=Decimal("8510399.72"))})),
    record(measure="late_share", unit="percent", reported_value=Decimal("12.64"), difference=None,
           status="no_comparable_evidence", reason_code="NOT_COMPARABLE", reason="beginning-of-month base"),
    record(status="held", reason_code="DEFINITION_UNRESOLVED", reason="CarMax below $0",
           computed_value=Decimal("480.00"), reported_value=Decimal("480.00"), difference=Decimal("0.00"),
           diagnostics=[C.Diagnostic(label="counted", computed_value=Decimal("480.00"), difference=Decimal(0),
                                     matches_report=True),
                        C.Diagnostic(label="left out", computed_value=Decimal("500.00"), difference=Decimal(20),
                                     matches_report=False)],
           inputs=Inputs(late_loans_below_zero=Loans(loans=1, balance=Decimal("-20.00")))),
    record(status="reported", reason_code="REPORTED_ONLY", reason="taken from line 74e, not recomputed",
           computed_value=None, difference=None),
]


def test_all_five_statuses_round_trip_through_parquet_exactly(tmp_path):
    assert {r.status for r in ONE_OF_EACH} == set(C.REASON_CODES)
    path = tmp_path / "e.parquet"
    pq.write_table(C.to_table(ONE_OF_EACH), path)
    back = C.read_parquet(path)
    assert back == ONE_OF_EACH
    assert back[0].computed_value == Decimal("5.97943129") and back[0].pool_difference == Decimal("16705.21")
    assert back[3].inputs.late_loans_below_zero.balance == Decimal("-20.00")
    assert back[3].diagnostics[1].computed_value == Decimal("500.00") and back[2].difference is None
    assert pq.read_schema(path).field("computed_value").type == C.DEC          # stored as a decimal, not a float


def test_parquet_columns_are_the_record_fields():
    assert C.PARQUET_SCHEMA.names == list(EvidenceRecord.model_fields)


def test_only_reconciled_is_verified():
    assert [r.is_verified for r in ONE_OF_EACH] == [True, False, False, False, False]
    held = ONE_OF_EACH[3]
    assert held.computed_value == held.reported_value and not held.is_verified   # a matching provisional value


def test_reason_code_belongs_to_its_status():
    with pytest.raises(ValidationError, match="does not belong"):
        record(status="held", reason_code="EXACT")
    with pytest.raises(ValidationError, match="does not belong"):
        record(status="reconciled", reason_code="DEFINITION_UNRESOLVED")


def test_difference_is_computed_minus_reported_or_null():
    with pytest.raises(ValidationError, match="must equal"):
        record(difference=Decimal("0.01"))
    with pytest.raises(ValidationError, match="must be null"):
        record(status="held", reason_code="PERIOD_MISMATCH", computed_value=None, difference=Decimal(0))
    with pytest.raises(ValidationError, match="must be null"):       # not comparable: no difference, even with both
        record(status="no_comparable_evidence", reason_code="NOT_COMPARABLE")
    with pytest.raises(ValidationError, match="needs both"):
        record(computed_value=None, difference=None)


def test_exact_numbers_only():
    with pytest.raises(ValidationError, match="not float"):
        record(computed_value=14018770.88)
    with pytest.raises(ValidationError, match="more than 8 decimal places"):
        record(computed_value=Decimal("1.123456789"), reported_value=Decimal("1.123456789"))
    assert record(computed_value="14018770.88").computed_value == Decimal("14018770.88")     # text is fine


def test_reported_has_no_computed_value_and_unit_follows_measure():
    with pytest.raises(ValidationError, match="must be null"):
        record(status="reported", reason_code="REPORTED_ONLY")
    with pytest.raises(ValidationError, match="measured in loans"):
        record(measure="late_count")


def test_unknown_fields_are_refused():
    with pytest.raises(ValidationError):
        record(value=Decimal(1))                       # the old name: must be computed_value now
    with pytest.raises(ValidationError):
        Inputs(late_groups_typo={})
