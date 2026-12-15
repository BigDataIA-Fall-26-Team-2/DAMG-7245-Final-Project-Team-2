from decimal import Decimal
from pathlib import Path

from pipeline.americredit import report_basis_share

FILING = Path(__file__).parent / "fixtures" / "amcar2019-1_2022-08_ex991.htm"


def test_report_basis_reproduces_the_filing_with_bucket_rounding():
    result = report_basis_share(FILING.read_text())
    assert result["beginning_balance"] == 261263576
    assert result["ending_balance"] == 248372322
    assert result["calculated_pct"] == result["reported_pct"] == Decimal("12.64")
    assert [row["calculated_pct"] for row in result["buckets"]] == list(map(Decimal, ("9.78", "2.33", "0.53")))
    assert result["status"] == "matched_filing"


def test_mismatching_filing_bucket_is_not_marked_matched():
    result = report_basis_share(FILING.read_text().replace("9.78", "9.79"))
    assert result["status"] == "does_not_match"
