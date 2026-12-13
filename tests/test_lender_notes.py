"""Tests for the lender field-notes table (data/reference/lender_field_notes.csv, pipeline/lender_notes.py) and the
one rule that uses it: AmeriCredit leaves the days-late field empty on repossessed cars (Ex. 103 item 3(f)(25)), so
such a loan is known, not missing, and does not hold the month. Other lenders' notes do not say this, so an empty
days-late field still holds their month.
Run:  .conda-env/python.exe -m pytest -q tests
"""
from pipeline import config, lender_notes
from pipeline import evidence as E
from test_evidence import loan, loan_file, month_row

AMCAR = "AmeriCredit Automobile Receivables Trust 2019-1"
REPO = (("repossessedIndicator", "true"),)


def test_every_lender_has_a_days_late_note_with_its_source():
    rows = lender_notes.load()
    for lender in config.COHORT_FAMILIES:
        r = lender_notes.note(lender, "currentDelinquencyStatus")
        assert r and r["source"].startswith("Ex. 103") and r["notes_say"] and r["blank_means"], lender
    assert len({(r["lender"], r["field"]) for r in rows}) == len(rows)           # one row per lender and field


def test_only_americredit_says_an_empty_days_late_means_repossessed():
    assert lender_notes.blank_days_late_is_repossessed("AmeriCredit")["item"] == "3(f)(25)"
    assert "repossessed" in lender_notes.blank_days_late_is_repossessed("AmeriCredit")["notes_say"]
    for lender in ("Ally", "Santander Drive", "CarMax", "Unknown lender"):
        assert lender_notes.blank_days_late_is_repossessed(lender) is None


def amcar_report(count="1", balance="100", pool="1,000.00"):
    """AmeriCredit report text in the real report's layout and line numbers."""
    return (f"{{36}} End of period Aggregate Principal Balance {{36}} $ {pool} DELINQUENCY: {{118}} 31-60 days {{118}} "
            f"{count} $ {balance} 10.00 % {{119}} 61-90 days {{119}} 0 0 0.00 % {{120}} 91-120 days {{120}} 0 0 0.00 % "
            f"{{121}} Total {{121}} {count} $ {balance} 10.00 %")


def test_repossessed_blank_at_americredit_is_known(tmp_path):
    loans = [loan(1, dq=31, bal="100.00"), loan(2, bal="900.00", extra=REPO)]   # loan 2: empty days-late, repossessed
    n = E.measure([loan_file(tmp_path, loans)])[("1", 1)]
    assert (n["empty_days_late_n"], n["empty_days_late_repossessed_n"]) == (1, 1)
    rows = E.evaluate(month_row(trust=AMCAR), n, amcar_report(), {})
    assert [r.status for r in rows] == [E.RECONCILED, E.RECONCILED, E.NO_EVIDENCE]   # AmeriCredit share: not comparable
    assert E.month_status({r.measure: r.status for r in rows}) == E.PASSED
    assert "1 loan(s) in the pool (owing $900" in rows[0].reason and "item 3(f)(25)" in rows[0].reason
    assert rows[0].inputs.loans_in_pool_with_empty_days_late.loans == 1               # still recorded for audit


def test_blank_that_is_not_repossessed_still_holds_americredit(tmp_path):
    loans = [loan(1, dq=31, bal="100.00"), loan(2, bal="900.00", extra=REPO), loan(3, bal="50.00")]
    n = E.measure([loan_file(tmp_path, loans)])[("1", 1)]
    rows = E.evaluate(month_row(trust=AMCAR), n, amcar_report(pool="1,050.00"), {})
    assert rows[0].status == E.HELD and rows[0].reason_code == "INPUT_INCOMPLETE"
    assert "1 loan(s) in the pool have an empty days-late field (they owe $50" in rows[0].reason


def test_other_lenders_still_hold_a_repossessed_blank(tmp_path):
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), loan(2, bal="900.00", extra=REPO)])])[("1", 1)]
    for lender in ("Santander Drive", "Ally", "CarMax"):
        assert "1 loan(s) in the pool have an empty days-late field (they owe $900" in E._incomplete(n, lender)
    assert E._incomplete(n, "AmeriCredit") is None
