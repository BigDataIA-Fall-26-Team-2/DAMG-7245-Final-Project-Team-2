"""Validation checks for M1 (Dhruvi), run against the production code from PR #32.

1. My independent matching cases, run against pipeline.evidence.compare (the one comparison the team uses).
   Where my old helper and the pipeline disagreed, the case below records the settled answer.
2. The written definitions (validation/definitions.py) agree with the pipeline's rules-v2 rule.
3. The CarMax report-only demo emits shared contracts.evidence records, clearly labelled as not loan-verified.
Run:  python -m pytest -q tests/test_validation.py
"""
import json
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from contracts.evidence import REPORTED, UNITS, EvidenceRecord, read_parquet, to_table
from pipeline import certs, config, parse
from pipeline import evidence as E
from validation.definitions import DEFINITIONS, RULES_VERSION
from validation.demo import DIAGNOSTIC_LABEL, NOT_LOAN_VERIFIED, SAMPLE, build_records, check_delinquency_claim

D = Decimal
R, X = E.RECONCILED, E.NOT_RECONCILED
FIX = Path(__file__).parent / "fixtures"


def line(value, decimals, lines=1):
    return {"value": D(value), "decimals": decimals, "lines": lines, "text": "x"}


# ---------------------------------------------------------------- 1. matching cases against production compare

CASES = [
    # measure, ours, report, printed decimals, printed lines, expected
    ("late_count", "1335", "1335", 0, 1, R),
    ("late_count", "1334", "1335", 0, 1, X),
    ("late_balance", "8500588.72", "8500588.72", 2, 1, R),
    ("late_balance", "500000.01", "500000.00", 2, 1, X),        # one cent off
    ("late_balance", "100.004", "100.00", 2, 1, R),             # less than half a cent
    ("late_balance", "100.005", "100.00", 2, 1, X),             # settled: half a cent is already a mismatch
    ("late_balance", "1234567.40", "1234568", 0, 1, R),         # whole-dollar line, within $2
    ("late_balance", "1234570.00", "1234568", 0, 1, R),         # exactly $2: still allowed
    ("late_balance", "1234570.01", "1234568", 0, 1, X),
    ("late_balance", "1234565.99", "1234568", 0, 1, X),
    ("late_balance", "1001.50", "1000", 0, 1, R),               # $1,000 itself gets the $2 allowance
    ("late_balance", "999.40", "999", 0, 1, X),                 # below $1,000: exact, even on a whole-dollar line
    ("late_balance", "998.40", "998", 0, 1, X),                 # the case #32 first accepted
    ("late_balance", "998.00", "998", 0, 1, R),
    ("late_share", "5.97943129", "5.9794", 4, 1, R),            # CarMax July 2022
    ("late_share", "5.97945", "5.9794", 4, 1, R),               # settled: exactly half a printed digit is accepted
    ("late_share", "5.979451", "5.9794", 4, 1, X),
    ("late_share", "5.97900526", "5.9794", 4, 1, X),            # the same month on the loan file's pool: other base
    ("late_share", "8.265", "8.26", 2, 1, R),                   # Santander prints 2 decimals
    ("late_share", "3.0800", "3.0798", 4, 4, R),                # Ally: 4 rounded lines, up to 4 x 0.00005
    ("late_share", "3.08001", "3.0798", 4, 4, X),
]


@pytest.mark.parametrize("measure, ours, rep, decimals, lines, expected", CASES)
def test_matching_case_against_production_compare(measure, ours, rep, decimals, lines, expected):
    assert E.compare(measure, D(ours), line(rep, decimals, lines))[0] == expected


def test_two_dollar_allowance_is_the_spec_value():
    assert D(str(config.ROUNDED_TOL)) == 2


def test_raw_difference_is_kept_even_when_reconciled():
    status, _, _, diff = E.compare("late_share", D("5.97943129"), line("5.9794", 4))
    assert status == R and diff == D("0.00003129")             # not rounded away to 0
    status, _, _, diff = E.compare("late_balance", D("100.004"), line("100.00", 2))
    assert status == R and diff == D("0.004")


def test_missing_report_line_is_no_evidence_not_zero():
    assert E.compare("late_balance", D("10"), None)[0] == E.NO_EVIDENCE


# ---------------------------------------------------------------- 2. definitions agree with the pipeline


def test_definitions_match_pipeline_rule():
    assert set(DEFINITIONS) == set(E.MEASURES)
    assert E.RULES_VERSION.startswith(RULES_VERSION)
    assert "> 30" in E.LATE and "zeroBalanceCode is null" in E.LATE
    for d in DEFINITIONS.values():
        assert d.days_late_threshold == 30 and d.unit == UNITS[d.name]
    for name in ("late_count", "late_balance"):
        assert "no zero-balance code" in DEFINITIONS[name].numerator and "owing $0" in DEFINITIONS[name].numerator
    assert "servicer report" in DEFINITIONS["late_share"].denominator


def test_definitions_name_the_lines_the_pipeline_reads():
    r = E.read_report("CarMax Auto Owner Trust 2019-1", certs.to_text(
        (FIX / "carmax2019-1_2022-07_ex991.htm").read_text(encoding="utf-8", errors="ignore")))
    for name, d in DEFINITIONS.items():
        assert r[name]["line"] == d.report_line
    assert r["late_balance"]["decimals"] == DEFINITIONS["late_balance"].printed_decimals
    assert r["late_share"]["decimals"] == DEFINITIONS["late_share"].printed_decimals


def loan(n, dq, bal, zb=None):
    tags = [("assetNumber", f"L{n}"), ("reportingPeriodBeginningDate", "07-01-2022"),
            ("reportingPeriodEndingDate", "07-31-2022"), ("reportingPeriodActualEndBalanceAmount", bal),
            ("currentDelinquencyStatus", str(dq))]
    return tags + ([("zeroBalanceCode", zb)] if zb else [])


def measured(tmp_path, loans):
    tmp_path.mkdir(parents=True, exist_ok=True)
    body = "".join("<assets>" + "".join(f"<{t}>{v}</{t}>" for t, v in x) + "</assets>" for x in loans)
    xml = tmp_path / "m.xml"
    xml.write_bytes(('<?xml version="1.0" encoding="UTF-8"?><assetData xmlns="http://www.sec.gov/edgar/document/'
                     f'absee/autoloan/assetdata">{body}</assetData>').encode())
    out = tmp_path / "cik=1" / "seq=001.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    parse.parse_ex102(xml, out, {"cik": "1", "seq": "1", "loan_accession": "0000000001-22-000001"})
    return E.measure([out])[("1", 1)]


def carmax_text(count, balance, share, pool):
    return (f"5. Pool Balance on the close of the last day of the related Collection Period $ {pool} (Ln1 - Ln2) "
            f"74. Delinquency Analysis e. Total Past Due (sum a - d) {count} $ {balance} f. Delinquent Loans as a "
            f"percentage of end of period Pool Balance (Ln 74e / Ln 5) {share} %")


MONTH = {"cik": "1", "seq": 1, "trust": "CarMax Auto Owner Trust 2019-1", "report_date": "2022-07-31"}


def test_abc_example_late_count_2_balance_500(tmp_path):
    # Lokesh's PR #31 example: A $500, B $0, C $0 with a zero-balance code, all 45 days late; D on time.
    n = measured(tmp_path, [loan("A", 45, "500.00"), loan("B", 45, "0.00"), loan("C", 45, "0.00", zb="1"),
                            loan("D", 0, "500.00")])
    assert (n["late_count"], n["late_balance"]) == (2, D("500.00"))
    count, balance, share = E.evaluate(MONTH, n, carmax_text("2", "500.00", "50.0000", "1,000.00"), {})
    assert (count.status, balance.status, share.status) == (R, R, R)


def test_carmax_late_loan_below_zero_stays_held(tmp_path):
    n = measured(tmp_path, [loan("A", 45, "500.00"), loan("B", 45, "-20.00"), loan("D", 0, "520.00")])
    rows = E.evaluate(MONTH, n, carmax_text("2", "480.00", "48.0000", "1,000.00"), {})
    assert {(r.status, r.reason_code) for r in rows} == {(E.HELD, "DEFINITION_UNRESOLVED")}
    assert not any(r.is_verified for r in rows)


# ---------------------------------------------------------------- 3. the CarMax report-only demo

def sample():
    return json.loads(SAMPLE.read_text())


def test_report_only_demo_records_are_never_verified(tmp_path):
    records = build_records(sample())
    assert len(records) == 6 and all(isinstance(r, EvidenceRecord) for r in records)
    assert all(not r.is_verified for r in records)
    for r in records:
        assert r.status == REPORTED and r.reason_code == "REPORTED_ONLY"
        assert r.computed_value is None and r.difference is None and r.loan_url is None
    path = tmp_path / "report_only_demo.parquet"
    pq.write_table(to_table(records), path)
    restored = read_parquet(path)
    assert restored == records and all(not r.is_verified for r in restored)


def test_share_recalculation_kept_as_labelled_diagnostic():
    shares = {r.report_month: r for r in build_records(sample()) if r.measure == "late_share"}
    july = shares["2022-07"]
    (diag,) = july.diagnostics
    assert diag.label == DIAGNOSTIC_LABEL and "not loan-verified" in diag.label
    assert diag.computed_value == D("5.97943129") and diag.difference == D("0.00003129")   # raw difference kept
    assert diag.matches_report is True and not july.is_verified
    assert NOT_LOAN_VERIFIED in july.reason
    assert all(r.diagnostics[0].matches_report for r in shares.values())
    for r in shares.values():
        assert r.denominator_basis == E.END and r.report_share_basis == E.END and "line 5" in r.denominator_source


def test_demo_keeps_the_loan_file_pool_share_for_july():
    july = [r for r in build_records(sample()) if r.measure == "late_share" and r.report_month == "2022-07"][0]
    assert july.reported_value == D("5.9794")                                                 # report basis
    assert july.loan_file_pool_balance == D("234466608.75") and july.pool_difference == D("16705.21")
    assert july.inputs.share_with_loan_file_pool == D("5.97900526")                           # about 5.9790
    assert july.pool_check == E.HELD


def test_production_statuses_keep_their_verification_meaning(tmp_path):
    # a genuinely reconciled loan-derived record is verified; a held one is not
    n = measured(tmp_path, [loan("A", 45, "500.00"), loan("D", 0, "500.00")])
    rows = E.evaluate(MONTH, n, carmax_text("1", "500.00", "50.0000", "1,000.00"), {})
    assert all(r.status == R and r.is_verified for r in rows)
    held = E.evaluate({**MONTH, "seq": 2}, measured(tmp_path / "b", [loan("A", 45, "500.00"), loan("B", 45, "-20.00"),
                                                                     loan("D", 0, "520.00")]),
                      carmax_text("2", "480.00", "48.0000", "1,000.00"), {})
    assert all(r.status == E.HELD and not r.is_verified for r in held)


def test_shared_record_refuses_a_made_up_status():
    good = build_records(sample())[0].model_dump()
    with pytest.raises(ValidationError):
        EvidenceRecord(**{**good, "status": "verified"})


def test_carmax_delinquency_claim_is_ambiguous():
    res = check_delinquency_claim(sample())
    assert res["moves"] == {"late_count": "up", "late_balance": "down", "late_share": "up"}
    assert res["verdict"] == "ambiguous"
    assert res["late_balance_change"] == D("-415179.38")
