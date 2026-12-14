"""Tests for what the lenders' own documents say, and the rules that use it (pipeline/lender_notes.py):
- the field-notes table (data/reference/lender_field_notes.csv): AmeriCredit leaves the days-late field empty on
  repossessed cars (Ex. 103 item 3(f)(25)), so such a loan is known, not missing, and does not hold the month; other
  lenders' notes do not say this, so an empty days-late field still holds their month;
- each trust's prospectus rule for when a payment counts as missed (data/reference/trust_late_rules.csv), named in
  every evidence record;
- a report that says the seller bought back the pool (a buy-back line above $0, end balance $0) is no comparable
  evidence, not a failure; a $0 pool without that line is not enough.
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


# ---------------------------------------------------------------- each trust's prospectus rule for a missed payment

def test_every_cohort_trust_has_its_prospectus_rule():
    from pipeline import discover
    cohort = discover.select_cohort()
    for cik, trust in zip(cohort.cik, cohort.trust):
        r = lender_notes.late_rule(cik)
        assert r, trust
        assert r["trust"] in trust and r["lender"] == E.labels._lender(trust)
        assert r["url"].startswith(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/") and r["accession"]
        assert bool(r["prospectus_says"]) == (r["lender"] != "Ally"), trust           # Ally's prospectus does not say
        assert r["missed_payment"]
    assert len(lender_notes._late_rules()) == len(cohort)


def test_the_four_lenders_rules_in_their_own_words():
    says = {cik: lender_notes.late_rule(cik)["prospectus_says"] for cik in ("1765880", "1762278", "1825300", "1765910")}
    assert "at least 90% of a scheduled" in says["1765880"]                                          # AmeriCredit 2019-1
    assert "more than $50" in says["1762278"] and "may change" not in says["1762278"]                # CarMax 2019-1
    assert "may change this minimum payment requirement" in says["1825300"]                          # CarMax 2020-4
    assert "the required portion of the scheduled payment" in says["1765910"]                        # Santander 2019-1
    assert lender_notes.late_rule("1763799")["missed_payment"] == "not stated in the prospectus"     # Ally 2019-1


def test_every_record_names_its_trusts_rule(tmp_path):
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00")])])[("1", 1)]
    known = E.evaluate(month_row(cik="1765880", trust=AMCAR), n, amcar_report(), {})
    assert all("(AmeriCredit: less than 90% of a scheduled payment made by its due date; AmeriCredit Automobile "
               "Receivables Trust 2019-1 prospectus, 424B5 filed 2019-03-07, https://www.sec.gov/" in r.definition
               for r in known)
    unknown = E.evaluate(month_row(cik="1", trust=AMCAR), n, amcar_report(), {})
    assert all(r.definition.endswith("this trust's prospectus has not been read for it yet") for r in unknown)


# ---------------------------------------------------------------- the seller bought back the pool

BUYBACK = "{6} Seller’s Exercise of 10% Option {6} 127,981,001 "


def test_a_bought_back_pool_is_not_a_failure(tmp_path):
    """AmeriCredit 2019-1, Aug 2023: report line 6 shows the seller bought every remaining loan back and line 9 an end
    balance of $0, while the loan file still lists loans: no comparable evidence, both values kept, the line quoted."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), loan(2, dq=0)])])[("1", 1)]
    rows = E.evaluate(month_row(trust=AMCAR), n, BUYBACK + amcar_report(count="0", balance="0", pool="0"), {})
    assert [(r.status, r.reason_code) for r in rows] == [(E.NO_EVIDENCE, "NOT_COMPARABLE")] * 3
    assert ('pool balance is $0 (line 36); line 6 "Seller’s Exercise of 10% Option": $127,981,001, while the loan '
            "file still lists these loans") in rows[0].reason
    assert "(our number 1, the report 0)" in rows[0].reason and rows[0].difference is None
    assert 'line 6 "Seller’s Exercise of 10% Option": $127,981,001: nothing to divide by' in rows[2].reason
    assert E.month_status({r.measure: r.status for r in rows}) == E.NO_EVIDENCE


def test_a_bought_back_pool_keeps_the_missing_field_reason(tmp_path):
    """A bought-back month cannot be compared even when a loan has an empty days-late field, but that fact is kept."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00"), loan(2, bal="50.00")])])[("1", 1)]
    rows = E.evaluate(month_row(trust=AMCAR), n, BUYBACK + amcar_report(count="0", balance="0", pool="0"), {})
    assert [(r.status, r.reason_code) for r in rows[:2]] == [(E.NO_EVIDENCE, "NOT_COMPARABLE")] * 2
    assert all("; also, 1 loan(s) in the pool have an empty days-late field (they owe $50" in r.reason for r in rows[:2])


def test_a_zero_option_line_is_not_a_buy_back(tmp_path):
    """PR #44 review (Lokesh): an option line of $0 does not show a buy-back, so the mismatch stays a failure."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=31, bal="100.00")])])[("1", 1)]
    text = "{6} Seller’s Exercise of 10% Option {6} 0 " + amcar_report(count="0", balance="0", pool="0")
    rows = E.evaluate(month_row(trust=AMCAR), n, text, {})
    assert [(r.status, r.reason_code) for r in rows[:2]] == [(E.NOT_RECONCILED, "VALUE_MISMATCH")] * 2
    assert not any("Option" in r.reason or "different moments" in r.reason for r in rows)
    assert E.month_status({r.measure: r.status for r in rows}) == E.FAILED


def test_a_buy_back_line_with_an_empty_loan_file_pool_is_not_used(tmp_path):
    """The exception also needs the loan file to still show a pool above $0; here its only loan owes $0."""
    n = E.measure([loan_file(tmp_path, [loan(1, dq=45, bal="0.00")])])[("1", 1)]
    rows = E.evaluate(month_row(trust=AMCAR), n, BUYBACK + amcar_report(count="0", balance="0", pool="0"), {})
    assert rows[0].status == E.NOT_RECONCILED and "different moments" not in rows[0].reason
