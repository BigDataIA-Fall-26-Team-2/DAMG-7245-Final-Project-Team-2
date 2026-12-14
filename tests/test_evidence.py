"""Tests for the evidence step (pipeline/evidence.py): the 3 late-loan numbers and their check against the report.

Report reading is tested on real servicer reports (tests/fixtures), one per lender. Counting is tested on loan files
made with the real converter (parse.py), so the columns and types are the ones the pipeline writes.
Run:  .conda-env/python.exe -m pytest -q tests
"""
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from contracts.evidence import EvidenceRecord, Loans, read_parquet, to_table
from pipeline import certs, config, evidence as E, parse

FIX = Path(__file__).parent / "fixtures"
CARMAX = "CarMax Auto Owner Trust 2019-1"
ALLY = "Ally Auto Receivables Trust 2019-1"
AMCAR = "AmeriCredit Automobile Receivables Trust 2019-1"
SDART = "Santander Drive Auto Receivables Trust 2019-1"


def report(name):
    return certs.to_text((FIX / name).read_text(encoding="utf-8", errors="ignore"))


# ---------------------------------------------------------------- reading the report, one lender each


def test_carmax_line_74():
    r = E.read_report(CARMAX, report("carmax2019-1_2022-07_ex991.htm"))
    assert r["late_count"]["value"] == 1335 and r["late_count"]["lines"] == 1
    assert r["late_balance"]["value"] == Decimal("14018770.88") and r["late_balance"]["decimals"] == 2
    assert r["late_share"]["value"] == Decimal("5.9794") and r["late_share"]["decimals"] == 4
    assert r["pool_balance"]["value"] == Decimal("234449903.54")
    assert "Total Past Due" in r["late_count"]["text"]


def test_ally_adds_its_four_late_groups():
    r = E.read_report(ALLY, report("ally2019-1_2022-07_ex991.htm"))
    assert r["late_count"]["value"] == 303 + 78 + 23 + 1 and r["late_count"]["lines"] == 4
    assert r["late_balance"]["value"] == Decimal("3076351.67") + Decimal("790177.38") + Decimal("159660.96") + Decimal("6792.63")
    assert r["late_share"]["value"] == Decimal("2.3493") + Decimal("0.6034") + Decimal("0.1219") + Decimal("0.0052")
    assert r["pool_balance"]["value"] == Decimal("130950292.55")      # the Ending column, not Original or Beginning


def test_americredit_total_and_share_marked_not_comparable():
    r = E.read_report(AMCAR, report("amcar2019-1_2022-08_ex991.htm"))
    assert r["late_count"]["value"] == 2244
    assert r["late_balance"]["value"] == Decimal("33007026") and r["late_balance"]["decimals"] == 0   # whole dollars
    assert r["late_share"]["value"] == Decimal("12.64") and "beginning-of-month" in r["late_share"]["not_comparable"]
    assert r["late_share"]["basis"] == E.BEGIN and r["pool_balance"]["basis"] == E.END
    assert r["pool_balance"]["value"] == Decimal("248372322")
    assert r["late_count"]["text"].startswith("{121} Total")


def test_santander_total_line_and_dash_means_zero():
    r = E.read_report(SDART, report("sdart2019-1_m06_ex991.htm"))
    assert r["late_count"]["value"] == 3929
    assert r["late_balance"]["value"] == Decimal("77365360.02")
    assert r["late_share"]["value"] == Decimal("8.26")
    assert r["pool_balance"]["value"] == Decimal("936839342.45")
    assert E._num("–") == 0 and E._num("�") == 0


def test_unknown_lender_reads_nothing():
    assert E.read_report("Some Other Auto Trust 2020-1", report("carmax2019-1_2022-07_ex991.htm")) == {}


# ---------------------------------------------------------------- comparison rules


def line(value, decimals=2, lines=1):
    return {"value": Decimal(value), "decimals": decimals, "lines": lines, "text": "x"}


def test_count_must_be_exact():
    assert E.compare("late_count", Decimal(1335), line("1335", 0))[0] == E.RECONCILED
    assert E.compare("late_count", Decimal(1334), line("1335", 0))[0] == E.NOT_RECONCILED


def test_money_to_the_cent():
    assert E.compare("late_balance", Decimal("14018770.88"), line("14018770.88"))[0] == E.RECONCILED
    status, reason, _, diff = E.compare("late_balance", Decimal("14018770.87"), line("14018770.88"))
    assert status == E.NOT_RECONCILED and diff == Decimal("-0.01") and "-0.01" in reason


def test_whole_dollar_report_allows_two_dollars_only_from_1000():
    assert E.compare("late_balance", Decimal("33007025.48"), line("33007026", 0))[0] == E.RECONCILED
    assert E.compare("late_balance", Decimal("33007028.01"), line("33007026", 0))[0] == E.NOT_RECONCILED
    # below $1,000 the team rule (docs/validation_spec.md 4) is exact, even on a whole-dollar line
    assert E.compare("late_balance", Decimal("998.00"), line("998", 0))[0] == E.RECONCILED
    assert E.compare("late_balance", Decimal("998.40"), line("998", 0))[0] == E.NOT_RECONCILED


def test_percent_within_printed_rounding():
    assert E.compare("late_share", Decimal("5.97943129"), line("5.9794", 4))[0] == E.RECONCILED
    assert E.compare("late_share", Decimal("5.97956"), line("5.9794", 4))[0] == E.NOT_RECONCILED
    # Ally: 4 printed lines, each rounded to 4 decimals -> the sum may be off by up to 4 x 0.00005
    assert E.compare("late_share", Decimal("3.07995"), line("3.0798", 4, 4))[0] == E.RECONCILED
    assert E.compare("late_share", Decimal("3.08010"), line("3.0798", 4, 4))[0] == E.NOT_RECONCILED


def test_missing_or_different_line_is_no_evidence():
    assert E.compare("late_count", Decimal(5), None)[0] == E.NO_EVIDENCE
    assert E.compare("late_share", Decimal(5), {**line("5"), "not_comparable": "other base"})[:2] == (E.NO_EVIDENCE, "other base")


def test_month_status():
    R, X, N = E.RECONCILED, E.NOT_RECONCILED, E.NO_EVIDENCE
    assert E.month_status({"late_count": R, "late_balance": R, "late_share": R}) == E.PASSED
    assert E.month_status({"late_count": R, "late_balance": R, "late_share": N}) == E.PASSED
    assert E.month_status({"late_count": X, "late_balance": R, "late_share": R}) == E.FAILED
    assert E.month_status({"late_count": N, "late_balance": N, "late_share": N}) == E.NO_EVIDENCE
    assert E.month_status({"late_count": E.HELD, "late_balance": R, "late_share": X}) == E.HELD


# ---------------------------------------------------------------- counting from a loan file


def loan(n, dq=None, bal="1000.00", zb=None, end="07-31-2022", extra=()):
    tags = [("assetNumber", f"L{n}"), ("reportingPeriodBeginningDate", end[:3] + "01" + end[5:]),
            ("reportingPeriodEndingDate", end), ("reportingPeriodActualEndBalanceAmount", bal)]
    if dq is not None:
        tags.append(("currentDelinquencyStatus", str(dq)))
    if zb is not None:
        tags.append(("zeroBalanceCode", zb))
    return tags + list(extra)


def loan_file(tmp_path, loans, cik="1", seq=1):
    body = "".join("<assets>" + "".join(f"<{t}>{v}</{t}>" for t, v in x) + "</assets>" for x in loans)
    xml = tmp_path / f"m{seq}.xml"
    xml.write_bytes(('<?xml version="1.0" encoding="UTF-8"?><assetData xmlns="http://www.sec.gov/edgar/document/'
                     f'absee/autoloan/assetdata">{body}</assetData>').encode())
    out = tmp_path / f"cik={cik}" / f"seq={seq:03d}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    parse.parse_ex102(xml, out, {"cik": cik, "seq": str(seq), "loan_accession": "0000000001-22-000001"})
    return out


LOANS = [
    loan(1, dq=0, bal="5000.00"),               # on time
    loan(2, dq=30, bal="2000.00"),              # 30 days: not "more than 30"
    loan(3, dq=31, bal="1000.10"),              # late 31-60
    loan(4, dq=75, bal="2000.20"),              # late 61-90
    loan(5, dq=150, bal="300.30"),              # late 121+
    loan(6, dq=45, bal="0.00"),                 # late, owes $0, still in the pool: counted, adds $0
    loan(7, dq=50, bal="-12.34"),               # late with a credit balance: counted, adds -12.34
    loan(8, dq=90, bal="0.00", zb="4"),         # charged off (zero-balance code): not in the pool
    loan(9, dq=0, bal="700.00"),                # on time (an EMPTY days-late field holds the month: see below)
]
# The same loans without loan 7: for CarMax, a late loan below $0 holds the month (spec 2.3, tested further down),
# so the CarMax comparison tests use this file. Late: loans 3, 4, 5, 6 = 4 loans, $3,300.60; pool $11,000.60.
CM_LOANS = [x for x in LOANS if ("assetNumber", "L7") not in x]


def test_measure_counts_late_loans_in_the_pool(tmp_path):
    p = loan_file(tmp_path, LOANS)
    n = E.measure([p])[("1", 1)]
    assert n["late_count"] == 5                                     # loans 3, 4, 5, 6, 7
    assert n["late_balance"] == Decimal("3288.26")                  # 1000.10 + 2000.20 + 300.30 + 0 - 12.34
    assert (n["n 31-60"], n["n 61-90"], n["n 91-120"], n["n 121+"]) == (3, 1, 0, 1)
    assert n["late_zero_balance_n"] == 2 and n["late_left_pool_n"] == 1
    assert n["late_below_zero_n"] == 1 and n["late_below_zero_balance"] == Decimal("-12.34")
    assert n["pool_below_zero_n"] == 1 and n["pool_below_zero_balance"] == Decimal("-12.34")
    assert n["pool_balance_loan_file"] == Decimal("10988.26")       # every loan without a zero-balance code
    assert n["period_end"] == "07-31-2022" and n["loan_rows"] == 9
    assert n["empty_days_late_n"] == 0 and n["empty_balance_n"] == 0 and n["missing_period_n"] == 0
    assert n["duplicate_loan_ids"] == 0 and n["missing_loan_ids"] == 0


def month_row(cik="1", seq=1, trust=CARMAX, report_date="2022-07-31"):
    return {"cik": cik, "seq": seq, "trust": trust, "report_date": report_date, "tend_accession": "A", "cert_url": "u",
            "loan_url": "l", "loan_accession": "B"}


def fake_carmax(count, balance, share, pool, groups=None):
    """CarMax report text in the real report's layout and numbering (item 5, item 74 a-f)."""
    g = ""
    if groups:
        g = " ".join(f"{x}. {lab} days past due {n} $ {b}" for x, lab, (n, b) in
                     zip("abcd", ("31 to 60", "61 to 90", "91 to 120", "121 or more"), groups)) + " "
    return (f"5. Pool Balance on the close of the last day of the related Collection Period $ {pool} (Ln1 - Ln2) "
            f"74. Delinquency Analysis {g}e. Total Past Due (sum a - d) {count} $ {balance} f. Delinquent Loans as a "
            f"percentage of end of period Pool Balance (Ln 74e / Ln 5) {share} %")


CM_REPORT = ("4", "3,300.60", "30.0038", "11,000.60")     # what a CarMax report would print for CM_LOANS


def test_evaluate_all_three_reconciled_with_inputs(tmp_path):
    n = E.measure([loan_file(tmp_path, CM_LOANS)])[("1", 1)]
    rows = E.evaluate(month_row(), n, fake_carmax(*CM_REPORT), {"run_id": "t"})
    assert [r.status for r in rows] == [E.RECONCILED] * 3
    assert all(isinstance(r, EvidenceRecord) and r.is_verified for r in rows)
    share = rows[2]
    assert share.computed_value == Decimal("30.00381797")                 # 3300.60 / 11000.60 * 100
    assert share.inputs.report_pool_balance == Decimal("11000.60") and share.inputs.late_balance == Decimal("3300.60")
    assert rows[0].inputs.late_groups["31-60"] == Loans(loans=2, balance=Decimal("1000.10"))
    assert all(r.run_id == "t" and r.report_url == "u" and r.rules_version == E.RULES_VERSION for r in rows)
    assert [r.reason_code for r in rows] == ["EXACT", "EXACT", "ROUNDED"]   # share: within the printed rounding
    assert [r.report_line for r in rows] == ["74e", "74e", "74f"]            # from the report's own numbering
    assert rows[0].difference == 0 and rows[0].diagnostics == []


def test_evaluate_other_month_is_held(tmp_path):
    n = E.measure([loan_file(tmp_path, LOANS)])[("1", 1)]
    rows = E.evaluate(month_row(report_date="2022-08-31"), n, fake_carmax("5", "3,288.26", "29.9252", "10,988.26"), {})
    assert {(r.status, r.reason_code) for r in rows} == {(E.HELD, "PERIOD_MISMATCH")}
    assert "the loan file is for 2022-07, the report is for 2022-08" in rows[0].reason
    assert all(r.computed_value is None for r in rows)                    # a failed gate: no totals are used


def test_an_empty_pool_alone_is_not_a_buy_back(tmp_path):
    """PR #44 review (Lokesh): a report pool of $0 without a buy-back line does not show that the two files describe
    different moments. A loan 45 days late owing $0 is still in the pool, so the loan file has 1 late loan and the
    report 0: a real mismatch, and the month fails. Only the share has nothing to divide by."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=45, bal="0.00")])])[("1", 1)]
    rows = E.evaluate(month_row(), n, fake_carmax("0", "0.00", "0.0000", "0.00"), {})
    assert [(r.status, r.reason_code) for r in rows] == [
        (E.NOT_RECONCILED, "VALUE_MISMATCH"), (E.RECONCILED, "EXACT"), (E.NO_EVIDENCE, "NOT_COMPARABLE")]
    assert (rows[0].computed_value, rows[0].reported_value, rows[0].difference) == (Decimal(1), Decimal(0), Decimal(1))
    assert not any("different moments" in r.reason for r in rows)
    assert rows[2].reason == "the report's end-of-period pool balance is $0 (line 5): nothing to divide by"
    assert E.month_status({r.measure: r.status for r in rows}) == E.FAILED


def test_an_empty_pool_alone_keeps_a_hold(tmp_path):
    """PR #44 review (Lokesh): with a $0 report pool and no buy-back line, a loan with an empty days-late field still
    holds the month, and the hold reason is kept."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=45, bal="100.00"), loan(2, bal="100.00")])])[("1", 1)]
    rows = E.evaluate(month_row(), n, fake_carmax("0", "0.00", "0.0000", "0.00"), {})
    assert [(r.status, r.reason_code) for r in rows[:2]] == [(E.HELD, "INPUT_INCOMPLETE")] * 2
    assert all("1 loan(s) in the pool have an empty days-late field (they owe $100" in r.reason for r in rows[:2])
    assert E.month_status({r.measure: r.status for r in rows}) == E.HELD


def test_empty_pool_with_matching_numbers_is_still_reconciled(tmp_path):
    n = E.measure([loan_file(tmp_path, [loan(1, dq=0, bal="0.00", zb="1")])])[("1", 1)]   # every loan has left
    rows = E.evaluate(month_row(), n, fake_carmax("0", "0.00", "0.0000", "0.00"), {})
    assert [r.status for r in rows[:2]] == [E.RECONCILED, E.RECONCILED]


def test_evaluate_without_report_or_loan_file(tmp_path):
    n = E.measure([loan_file(tmp_path, LOANS)])[("1", 1)]
    assert {(r.status, r.reason_code) for r in E.evaluate(month_row(), n, None, {})} == {(E.NO_EVIDENCE, "FILING_MISSING")}
    assert {r.status for r in E.evaluate(month_row(), None, "text", {})} == {E.NO_EVIDENCE}


def test_merge_replaces_only_the_rerun_month(tmp_path):
    path = tmp_path / "m.parquet"
    first = [{"cik": "1", "trust": "t", "seq": s, "report_month": "2022-07", "status": "failed", "late_count": "x",
              "late_balance": "x", "late_share": "x", "reason": "r", "run_id": "1"} for s in (1, 2)]
    E._write(E._merge(first, path, E.MONTH_SCHEMA, None), path)
    again = [{**first[1], "status": "passed", "run_id": "2"}]
    E._write(E._merge(again, path, E.MONTH_SCHEMA, {("1", 2)}), path)
    rows = pq.read_table(path).to_pylist()
    assert [(r["seq"], r["status"], r["run_id"]) for r in rows] == [(1, "failed", "1"), (2, "passed", "2")]


# ---------------------------------------------------------------- the README example, on the real data

REAL = [config.CURATED / "loan_month_v2" / "cik=1762278" / f"seq={s:03d}.parquet" for s in (42, 43)]


@pytest.mark.skipif(not all(p.exists() for p in REAL), reason="needs the converted CarMax 2019-1 loan files")
def test_carmax_june_july_2022_match_line_74():
    months = E.months_to_check({("1762278", 42), ("1762278", 43)})
    nums = E.measure(REAL)
    got = {}
    for m in months:
        text = certs.to_text((config.RAW / m["cik"] / m["tend_accession"] / "ex991.htm").read_text(encoding="utf-8", errors="ignore"))
        rows = E.evaluate(m, nums[(m["cik"], m["seq"])], text, {})
        assert [r.status for r in rows] == [E.RECONCILED] * 3
        got[m["report_date"][:7]] = [r.computed_value for r in rows]
        if m["seq"] == 43:          # Lokesh's PR #32 example: the share divides by the REPORT's pool (line 5)
            share = rows[2]
            assert share.computed_value.quantize(Decimal("0.0001")) == Decimal("5.9794")
            assert share.denominator_amount == Decimal("234449903.54") and share.denominator_basis == E.END
            assert share.report_share_basis == E.END and "Pool Balance on the close" in share.denominator_source
            assert share.loan_file_pool_balance == Decimal("234466608.75")
            assert share.pool_difference == Decimal("16705.21")
            # 1 loan in the pool owes -$5.16 (not late): the 3 numbers stand, only the pool comparison is held (spec 2.3)
            assert share.inputs.pool_loans_below_zero == Loans(loans=1, balance=Decimal("-5.16"))
            assert share.pool_check == E.HELD and share.inputs.late_loans_below_zero.loans == 0
            assert str(share.inputs.share_with_loan_file_pool).startswith("5.9790")
            assert [r.report_line for r in rows] == ["74e", "74e", "74f"] and "line 5" in share.denominator_source
    assert got["2022-06"][:2] == [1331, Decimal("14433950.26")]
    assert got["2022-07"][:2] == [1335, Decimal("14018770.88")]
    assert got["2022-06"][1] - got["2022-07"][1] == Decimal("415179.38")     # the README's ambiguous July sentence


# ---------------------------------------------------------------- CarMax: explaining a gap group by group


def test_carmax_reads_its_four_late_groups():
    r = E.read_report(CARMAX, report("carmax2019-1_2022-07_ex991.htm"))
    assert r["groups"] == {"31-60": (835, Decimal("8500588.72")), "61-90": (403, Decimal("4497311.55")),
                           "91-120": (97, Decimal("1020870.61")), "121+": (0, Decimal("0.00"))}


def test_extended_next_month_needs_a_higher_extension_count(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "LOANS", tmp_path)
    loan_file(tmp_path, [loan(3, dq=31, bal="1000.10"), loan(4, dq=75, bal="2000.20"), loan(1, dq=0),
                         loan(5, dq=40, bal="500.00", extra=[("paymentExtendedNumber", "1")])], seq=1)
    loan_file(tmp_path, [loan(3, dq=10, bal="990.00", end="08-31-2022",          # extensions: none -> 1
                              extra=[("reportingPeriodModificationIndicator", "true"), ("paymentExtendedNumber", "1")]),
                         loan(4, dq=105, bal="2000.20", end="08-31-2022",         # modified, but no extension
                              extra=[("reportingPeriodModificationIndicator", "true")]),
                         loan(5, dq=70, bal="500.00", end="08-31-2022",           # extensions: 1 -> 1
                              extra=[("paymentExtendedNumber", "1")]),
                         loan(1, dq=0, end="08-31-2022", extra=[("paymentExtendedNumber", "1")])], seq=2)
    got = E.extended_next_month([("1", 1), ("1", 2)])
    assert got == {("1", 1): {"31-60": [("L3", Decimal("1000.10"))]}}     # loan 1 was not late; month 2 has no next file


def nums(**groups):
    out = {}
    for name in ("31-60", "61-90", "91-120", "121+"):
        n, b = groups.get(name.replace("-", "_").replace("+", "p"), (0, "0"))
        out[f"n {name}"], out[f"b {name}"] = n, Decimal(b)
    return out


ZERO = {"31-60": (0, Decimal(0)), "61-90": (0, Decimal(0)), "91-120": (0, Decimal(0)), "121+": (0, Decimal(0))}


def test_explain_extension_timing_names_the_loan():
    rep = {**ZERO, "31-60": (835, Decimal("8500000.00"))}
    text, kind = E.explain_groups(rep, nums(**{"31_60": (836, "8510399.72")}),
                                  {"31-60": [("A", Decimal("5.00")), ("iz1", Decimal("10399.72"))]})
    assert kind == E.EXT and "iz1" in text and "$10399.72" in text and "A," not in text
    assert "possible explanation (fits the totals, not proven)" in text


def test_explain_report_only_zero_balance_loans():
    rep = {**ZERO, "61-90": (390, Decimal("4000000.00"))}
    text, kind = E.explain_groups(rep, nums(**{"61_90": (388, "4000000.00")}), {})
    assert kind == E.ZERO and "2 more late loan(s) than we do with the same balance" in text and "not proven" in text


def test_explain_both_in_one_group():
    # report: 3 more loans than ours but $2,370.69 less -> our 1 extended loan + 3 report-only $0 loans
    rep = {**ZERO, "31-60": (102, Decimal("1000.00"))}
    text, kind = E.explain_groups(rep, nums(**{"31_60": (100, "3370.69")}), {"31-60": [("X", Decimal("2370.69"))]})
    assert kind == f"{E.EXT} + {E.ZERO}" and "X" in text and "3 more late loan(s)" in text


def test_explain_not_found_says_why():
    rep = {**ZERO, "31-60": (10, Decimal("100.00"))}
    _, kind = E.explain_groups(rep, nums(**{"31_60": (11, "150.00")}), {"31-60": [("Y", Decimal("49.99"))]})
    assert kind == "not found"
    text, _ = E.explain_groups(rep, nums(**{"31_60": (11, "150.00")}), None)
    assert "no next month's loan file" in text
    text, _ = E.explain_groups(rep, nums(**{"31_60": (15, "150.00")}), {})
    assert "we name at most 3 per group" in text


def test_evaluate_puts_explanation_only_on_numbers_that_differ(tmp_path):
    n = E.measure([loan_file(tmp_path, CM_LOANS)])[("1", 1)]
    # the report counts one more 61-90 day loan that owes $0; balances and share still match
    text = fake_carmax("5", "3,300.60", "30.0038", "11,000.60",
                       groups=[("2", "1,000.10"), ("2", "2,000.20"), ("0", "0.00"), ("1", "300.30")])
    rows = {r.measure: r for r in E.evaluate(month_row(), n, text, {}, extended={})}
    assert rows["late_count"].status == E.NOT_RECONCILED
    assert rows["late_count"].gap_kind == E.ZERO and "CarMax Auto Owner Trust 2019-1 prospectus" in rows["late_count"].explanation
    assert rows["late_balance"].status == E.RECONCILED and rows["late_balance"].explanation is None


SEQ44 = [config.CURATED / "loan_month_v2" / "cik=1762278" / f"seq={s:03d}.parquet" for s in (44, 45)]


@pytest.mark.skipif(not all(p.exists() for p in SEQ44), reason="needs the converted CarMax 2019-1 loan files")
def test_carmax_august_2022_gap_is_one_extended_loan():
    m = E.months_to_check({("1762278", 44)})[0]
    text = certs.to_text((config.RAW / m["cik"] / m["tend_accession"] / "ex991.htm").read_text(encoding="utf-8", errors="ignore"))
    rows = E.evaluate(m, E.measure(SEQ44[:1])[("1762278", 44)], text, {}, E.extended_next_month([("1762278", 44)]).get(("1762278", 44)))
    count = rows[0]
    assert count.status == E.NOT_RECONCILED and count.difference == 1
    assert count.gap_kind == E.EXT and "iz1YHx6+ZCKPBJgOnY5Flw==" in count.explanation


# ---------------------------------------------------------------- PR #32 review (Lokesh, Dec 11): checks before use


def lokesh_report(count="1", balance="100.00", share="10.0000", pool="1,000.00"):
    return fake_carmax(count, balance, share, pool)


def test_review_example_a_missing_days_late_holds_all_three(tmp_path):
    # L1 $100, 31 days late; L2 $900, days late missing. The report says 1 late loan, $100, 10.0000% of $1,000.
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), loan(2, bal="900.00")])])[("1", 1)]
    rows = E.evaluate(month_row(), n, lokesh_report(), {})
    assert [r.status for r in rows] == [E.HELD] * 3
    assert [r.reason_code for r in rows] == ["INPUT_INCOMPLETE", "INPUT_INCOMPLETE", "INPUTS_NOT_RECONCILED"]
    assert E.month_status({r.measure: r.status for r in rows}) == E.HELD
    assert "1 loan(s) in the pool have an empty days-late field (they owe $900" in rows[0].reason
    assert "if none of them is late, our number would match the report" in rows[0].reason
    assert rows[0].computed_value == 1 and rows[0].reported_value == 1 and rows[0].difference == 0   # values still shown
    assert rows[0].inputs.loans_in_pool_with_empty_days_late.loans == 1
    assert not any(r.is_verified for r in rows)


def test_review_example_b_two_reporting_periods_hold_the_month(tmp_path):
    loans = [loan(1, dq=31, bal="100.00"), loan(2, dq=0, bal="900.00"), loan(3, dq=0, bal="0.00", end="06-30-2022")]
    n = E.measure([loan_file(tmp_path, loans)])[("1", 1)]
    assert n["period_values"] == 2 and n["period_end"] == "07-31-2022"          # July is still the most common
    rows = E.evaluate(month_row(), n, lokesh_report(), {})
    assert {(r.status, r.reason_code) for r in rows} == {(E.HELD, "PERIOD_MISMATCH")}
    assert "states 2 reporting periods" in rows[0].reason


def test_empty_balance_in_the_pool_holds_but_not_after_the_loan_left(tmp_path):
    no_balance = [("assetNumber", "L2"), ("reportingPeriodBeginningDate", "07-01-2022"),
                  ("reportingPeriodEndingDate", "07-31-2022"), ("currentDelinquencyStatus", "0")]
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), no_balance])])[("1", 1)]
    rows = E.evaluate(month_row(), n, lokesh_report(pool="100.00", share="100.0000"), {})
    assert rows[0].status == E.HELD and "1 loan(s) in the pool have an empty balance" in rows[0].reason
    # Ally leaves the balance empty on loans that have left the pool (zero-balance code): that is not missing data
    left = no_balance + [("zeroBalanceCode", "1")]
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), left], seq=2)])[("1", 2)]
    assert n["empty_balance_n"] == 0
    rows = E.evaluate(month_row(seq=2), n, lokesh_report(pool="100.00", share="100.0000"), {})
    assert [r.status for r in rows] == [E.RECONCILED] * 3


def test_repeated_loan_number_holds_the_month(tmp_path):
    n = E.measure([loan_file(tmp_path, LOANS + [loan(3, dq=31, bal="1000.10")])])[("1", 1)]
    assert n["duplicate_loan_ids"] == 1
    rows = E.evaluate(month_row(), n, fake_carmax("6", "4,288.36", "39.0254", "10,988.26"), {})
    assert {(r.status, r.reason_code) for r in rows} == {(E.HELD, "AUDIT_FAILED")}
    assert "1 repeated and 0 empty loan numbers" in rows[0].reason
    assert rows[0].inputs.repeated_loan_numbers == 1


def test_same_total_different_loans_is_only_a_possible_explanation():
    # Lokesh's counterexample: ours 1 late loan owing $100; the report 2 different late loans owing $40 + $60.
    rep = {**ZERO, "31-60": (2, Decimal("100.00"))}
    text, kind = E.explain_groups(rep, nums(**{"31_60": (1, "100.00")}), {})
    assert kind == E.ZERO and kind.startswith("consistent with")
    assert "possible explanation (fits the totals, not proven)" in text
    assert "different loans with the same total would look the same" in text
    assert "loan(s) that owe $0" not in text                       # the old, definite wording


def test_three_loan_match_is_marked_as_weaker():
    rep = {**ZERO, "61-90": (10, Decimal("100.00"))}
    cands = {"61-90": [("A", Decimal("1.00")), ("B", Decimal("2.00")), ("C", Decimal("4.00"))]}
    text, kind = E.explain_groups(rep, nums(**{"61_90": (13, "107.00")}), cands)    # only A + B + C = 7.00
    assert kind == E.EXT_WEAK and "3 loans: weaker" in text and "A, B, C" in text
    text, kind = E.explain_groups(rep, nums(**{"61_90": (11, "104.00")}), cands)    # C alone = 4.00
    assert kind == E.EXT and "weaker" not in text


def test_share_records_what_it_divides_by(tmp_path):
    n = E.measure([loan_file(tmp_path, CM_LOANS)])[("1", 1)]
    count, _, share = E.evaluate(month_row(), n, fake_carmax(*CM_REPORT), {})
    assert share.denominator_amount == Decimal("11000.60") and share.denominator_basis == E.END
    assert share.report_share_basis == E.END and share.denominator_source.startswith("servicer report (Ex. 99.1")
    assert share.loan_file_pool_balance == Decimal("11000.60")
    assert share.pool_check == E.RECONCILED and share.pool_difference == 0
    assert all(getattr(count, c) is None for c in E.DENOMINATOR_COLUMNS)       # only the share has a denominator


# ---------------------------------------------------------------- rules-v2 (Dec 11): late-loan rule and CarMax below $0

# Lokesh's #32 example (Dec 11). A, B and C are each 45 days late; D is on time so the pool is $1,000.
ABC = [loan("A", dq=45, bal="500.00"),             # owes $500, no zero-balance code: counted
       loan("B", dq=45, bal="0.00"),               # owes $0, no zero-balance code: still in the pool, counted
       loan("C", dq=45, bal="0.00", zb="1"),       # owes $0 and has a zero-balance code: left the pool
       loan("D", dq=0, bal="500.00")]


def test_lokesh_abc_example_counts_a_and_b(tmp_path):
    n = E.measure([loan_file(tmp_path, ABC)])[("1", 1)]
    assert (n["late_count"], n["late_balance"]) == (2, Decimal("500.00"))
    count, balance, share = E.evaluate(month_row(), n, fake_carmax("2", "500.00", "50.0000", "1,000.00"), {})
    assert (count.measure, count.computed_value, count.reported_value, count.difference, count.status) == (
        "late_count", 2, 2, 0, "reconciled")
    assert balance.computed_value == Decimal("500.00") and share.computed_value == Decimal("50")
    assert count.schema_version == "evidence-record-v1" and count.rules_version == E.RULES_VERSION


# Lokesh's CarMax example (Dec 11): A owes $500, B owes -$20, both 45 days late; D on time so the pool is $1,000.
AB = [loan("A", dq=45, bal="500.00"), loan("B", dq=45, bal="-20.00"), loan("D", dq=0, bal="520.00")]


def fake_ally(rows, ending):
    """Ally prints 4 late rows (loans, balance, percent) and no total; the pool is the Ending column."""
    body = " ".join(f"{lab} {n} {b} {p} %" for lab, (n, b, p) in
                    zip(("31 - 60 days", "61 - 90 days", "91 - 120 days", "> 120 days"), rows))
    return f"Delinquent Receivables {body} Aggregate Receivables Principal Balance 2,000.00 1,500.00 {ending}"


NONE = ("0", "0.00", "0.0000")


def test_carmax_late_loan_below_zero_holds_all_three_even_when_it_would_match(tmp_path):
    n = E.measure([loan_file(tmp_path, AB)])[("1", 1)]
    # the report prints exactly what counting B gives: 2 loans, $480, 48% of $1,000. Still not proof.
    rows = E.evaluate(month_row(), n, fake_carmax("2", "480.00", "48.0000", "1,000.00"), {})
    assert [(r.status, r.reason_code) for r in rows] == [(E.HELD, "DEFINITION_UNRESOLVED")] * 3
    assert E.month_status({r.measure: r.status for r in rows}) == E.HELD and not any(r.is_verified for r in rows)
    count, balance, share = rows
    assert (count.computed_value, balance.computed_value, share.computed_value) == (2, Decimal("480.00"), Decimal("48"))
    assert count.difference == 0 and balance.difference == 0          # provisional values kept for audit
    got = {r.measure: [(d.label, d.computed_value, d.matches_report) for d in r.diagnostics] for r in rows}
    assert got == {"late_count": [(E.INCLUDED, 2, True), (E.EXCLUDED, 1, False)],
                   "late_balance": [(E.INCLUDED, Decimal("480.00"), True), (E.EXCLUDED, Decimal("500.00"), False)],
                   "late_share": [(E.INCLUDED, Decimal("48"), True), (E.EXCLUDED, Decimal("50"), False)]}
    assert "1 late loan(s) in the pool owe less than $0 (together -$20)" in count.reason
    assert "Counting them (provisional): 2, would match the report; leaving them out (diagnostic): 1, would differ" \
           in count.reason and "Neither is an approved answer" in count.reason
    assert count.inputs.late_loans_below_zero == Loans(loans=1, balance=Decimal("-20.00"))
    assert share.pool_check == E.HELD                                  # the loan-file pool includes B too


def test_carmax_hold_stays_when_leaving_them_out_matches(tmp_path):
    n = E.measure([loan_file(tmp_path, AB)])[("1", 1)]
    rows = E.evaluate(month_row(), n, fake_carmax("1", "500.00", "50.0000", "1,000.00"), {})
    assert {r.status for r in rows} == {E.HELD}
    assert [[d.matches_report for d in r.diagnostics] for r in rows] == [[False, True]] * 3
    assert rows[0].difference == 1                                     # counting B: 2 against the report's 1


def test_ally_late_loan_below_zero_is_counted_not_held(tmp_path):
    n = E.measure([loan_file(tmp_path, AB)])[("1", 1)]
    text = fake_ally([("2", "480.00", "48.0000"), NONE, NONE, NONE], "1,000.00")
    rows = E.evaluate(month_row(trust=ALLY), n, text, {})
    assert [r.status for r in rows] == [E.RECONCILED] * 3              # Ally's reports fit this rule (spec 2.3)
    assert all(r.diagnostics == [] for r in rows) and rows[2].pool_check == E.RECONCILED


def test_carmax_pool_loan_below_zero_that_is_not_late_holds_only_the_pool_check(tmp_path):
    loans = [loan("A", dq=45, bal="500.00"), loan("E", dq=0, bal="-20.00"), loan("D", dq=0, bal="520.00")]
    n = E.measure([loan_file(tmp_path, loans)])[("1", 1)]
    rows = E.evaluate(month_row(), n, fake_carmax("1", "500.00", "50.0000", "1,000.00"), {})
    assert [r.status for r in rows] == [E.RECONCILED] * 3              # the share divides by the REPORT's pool
    assert rows[2].pool_check == E.HELD and rows[2].inputs.pool_loans_below_zero.loans == 1


def test_evidence_records_round_trip_through_parquet(tmp_path):
    recs = []
    recs += E.evaluate(month_row(), E.measure([loan_file(tmp_path, CM_LOANS, seq=1)])[("1", 1)],
                       fake_carmax(*CM_REPORT), {})                                          # reconciled
    recs += E.evaluate(month_row(seq=2), E.measure([loan_file(tmp_path, CM_LOANS, seq=2)])[("1", 2)],
                       fake_carmax("5", "3,400.60", "30.9128", "11,000.60"), {})             # not_reconciled
    recs += E.evaluate(month_row(seq=3), E.measure([loan_file(tmp_path, AB, seq=3)])[("1", 3)],
                       fake_carmax("2", "480.00", "48.0000", "1,000.00"), {})                # held, with diagnostics
    recs += E.evaluate(month_row(seq=4), None, None, {})                                     # no files at all
    assert {r.status for r in recs} == {E.RECONCILED, E.NOT_RECONCILED, E.NO_EVIDENCE, E.HELD}
    path = tmp_path / "e.parquet"
    pq.write_table(to_table(recs), path)
    back = read_parquet(path)
    assert back == recs
    assert back[2].computed_value == Decimal("30.00381797") and back[8].diagnostics[1].computed_value == Decimal("50")


def test_rerun_of_some_months_refuses_a_file_in_the_old_layout(tmp_path, monkeypatch):
    old = tmp_path / "evidence.parquet"
    pq.write_table(pa.table({"cik": ["1"], "value": [1]}), old)
    monkeypatch.setattr(E, "EVIDENCE", old)
    monkeypatch.setattr(E, "loan_files", lambda: FILES)
    with pytest.raises(SystemExit, match="older layout"):
        E.run({("1", 1)})


FILES = [{"cik": "1", "seq": 1}, {"cik": "1", "seq": 2}]          # the loan files the manifest lists


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """Both evidence files and the run log, as an earlier run left them. Returns their bytes."""
    recs = E.evaluate(month_row(), E.measure([loan_file(tmp_path, CM_LOANS, seq=1)])[("1", 1)],
                      fake_carmax(*CM_REPORT), {})
    paths = {"EVIDENCE": tmp_path / "evidence.parquet", "MONTHS": tmp_path / "evidence_months.parquet",
             "RUNS": tmp_path / "runs.jsonl"}
    pq.write_table(to_table(recs), paths["EVIDENCE"])
    pq.write_table(pa.Table.from_pylist([{"cik": "1", "trust": month_row()["trust"], "seq": 1, "report_month": "2022-07",
                                          "status": E.PASSED, "run_id": "earlier"}], schema=E.MONTH_SCHEMA),
                   paths["MONTHS"])
    paths["RUNS"].write_text('{"run_id": "earlier"}\n', encoding="utf-8")
    for name, path in paths.items():
        monkeypatch.setattr(E, name, path)
    monkeypatch.setattr(E, "loan_files", lambda: FILES)
    return {path: path.read_bytes() for path in paths.values()}


@pytest.mark.parametrize("argv, message", [
    (["--cik", "9999999999"], "no loan files for CIK '9999999999'"),     # unknown trust
    (["--cik", ""], "no loan files for CIK ''"),                         # e.g. an empty shell variable
    (["--cik", "1", "--seq", "999"], "no loan file for CIK 1 seq 999"),  # unknown month
    (["--cik", "1", "--seq", "1", "999"], "no loan file for CIK 1 seq 999"),
    (["--seq", "1"], "--seq needs --cik"),                               # a month with no trust
])
def test_scoped_rerun_that_matches_nothing_changes_nothing(saved, capsys, argv, message):
    """PR #32 review: a mistyped --cik or --seq stops the run before writing; it never becomes a full rerun."""
    with pytest.raises(SystemExit) as stop:
        E.main(argv)
    assert message in capsys.readouterr().err + str(stop.value.code)
    assert {path: path.read_bytes() for path in saved} == saved


@pytest.mark.parametrize("only", [set(), {("1", 999)}, {("2", 1)}])
def test_run_with_a_selection_that_matches_nothing_writes_nothing(saved, only):
    with pytest.raises(SystemExit, match="nothing written"):
        E.run(only)
    assert {path: path.read_bytes() for path in saved} == saved


def test_cli_tells_a_full_run_from_a_selection(monkeypatch):
    monkeypatch.setattr(E, "loan_files", lambda: FILES)
    seen = []
    monkeypatch.setattr(E, "run", lambda only=None: seen.append(only) or {"failed": [], "held": [], E.NO_EVIDENCE: []})
    for argv in ([], ["--cik", "1"], ["--cik", "1", "--seq", "2"]):
        E.main(argv)
    assert seen == [None, {("1", 1), ("1", 2)}, {("1", 2)}]
