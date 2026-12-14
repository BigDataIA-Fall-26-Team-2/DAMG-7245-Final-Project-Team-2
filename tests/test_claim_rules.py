"""Rules mapping and the Python verdict (README 5.7 stage 7, rules part). Run: pytest -q

Rule tests use dev-split, notebook and PR #35 review sentences only; held-out wording stays out
of the tests.
Expected values come from the CarMax certificates (validation/samples), not from the code. The
evidence is contracts.evidence records built in code (tests/conftest.py): the six CarMax numbers
reconciled, plus a second trust with reconciled, not_reconciled and held records.
"""
from decimal import Decimal

import pytest

from pydantic import ValidationError

from agent.evaluate import CARMAX, label_fields, rules_only
from agent.evidence_store import EvidenceStore
from agent.rules import read
from agent.schemas import MemoContext, StructuredClaim
from agent.verdict import decide
from conftest import CARMAX as CARMAX_TRUST, make_record
from contracts.evidence import EvidenceRecord
from validation.claims import grade, load

CTX = CARMAX


@pytest.fixture(scope="module")
def store(evidence_records):
    return EvidenceStore(evidence_records)


def verdict(sentence, store):
    claim = read(sentence, CTX)
    return decide(claim, CTX, store).verdict if claim else None


# ---------- rules: what they read ----------

def test_reads_a_level_with_month_value_and_unit():
    c = read("Late loans totalled 1,335 at the end of July 2022.", CTX)
    assert (c.measure, c.kind, c.period, c.value, c.unit) == ("late_count", "level", "2022-07", Decimal(1335), "loans")


def test_reads_a_change_with_dollar_size_and_default_months():
    c = read("The late balance fell by $415,179.83.", CTX)          # memo month July -> June to July
    assert (c.measure, c.from_period, c.to_period, c.direction, c.value, c.unit) == \
           ("late_balance", "2022-06", "2022-07", "down", Decimal("415179.83"), "USD")


def test_percentage_points_and_percent_are_different_units():
    assert read("The late share rose by 0.3 percentage points.", CTX).unit == "points"
    assert read("The late share was 5.9790% in July.", CTX).unit == "percent"


def test_more_than_30_days_is_not_a_direction_or_a_value():
    c = read("At the end of June 2022, 1,331 loans were more than 30 days late.", CTX)
    assert (c.kind, c.direction, c.value, c.period) == ("level", None, Decimal(1331), "2022-06")


def test_unnamed_measure_is_delinquency_and_month_over_month_uses_memo_months():
    c = read("Delinquencies worsened month over month.", CTX)
    assert (c.measure, c.direction, c.from_period, c.to_period) == ("delinquency", "up", "2022-06", "2022-07")


def test_notebook_hard_sentence_is_read_as_late_balance_up():
    c = read("Borrowers in the CarMax pool owe more on their overdue car loans than a month earlier.", CTX)
    assert (c.measure, c.direction, c.from_period, c.to_period) == ("late_balance", "up", "2022-06", "2022-07")


def test_other_trust_keeps_its_name_and_the_memos_trust_gets_its_cik():
    c = read("CarMax 2020-1 delinquency rose in July 2022.", CTX)
    assert (c.trust, c.cik) == ("CarMax 2020-1", None)
    c = read("CarMax 2019-1 delinquency rose in July 2022.", CTX)
    assert (c.trust, c.cik) == ("CarMax 2019-1", "1762278")
    assert read("Late balances declined month over month.", CTX).cik == "1762278"


@pytest.mark.parametrize("sentence", [
    "The trust's bonds are a good buy.",                     # advice, refused (README 5.6)
    "372 loans stopped being late in July.",                 # measure not approved yet
    "The pool balance shrank in July 2022.",
])
def test_out_of_scope_or_unapproved_maps_to_no_measure(sentence):
    assert read(sentence, CTX).measure is None


@pytest.mark.parametrize("sentence", [
    "The late share of the pool rose from 5.7598% to 5.9794%.",  # two values: left to the model
    "Borrowers owe more on their car loans than a month earlier.",  # total, not late, balance
    "Delinquency rose and then fell.",                           # two directions
    "The servicer report looks fine.",                           # no measure at all
])
def test_unclear_sentences_are_left_to_the_model(sentence):
    assert read(sentence, CTX) is None


def test_quoted_words_appear_in_every_dev_sentence():
    for c in load():
        if c.split == "dev" and (claim := read(c.text, CTX)):
            assert claim.quotes_appear_in(c.text), c.id


# ---------- verdicts from rules (all four) ----------

@pytest.mark.parametrize("sentence, expected", [
    ("Late balances declined month over month.", "supported"),
    ("The late share decreased in July.", "contradicted"),
    ("Delinquencies worsened month over month.", "ambiguous"),
    ("The late balance fell in May 2022.", "insufficient_evidence"),     # month not in evidence
    ("The late balance fell by $415,179.83.", "contradicted"),           # digits swapped
    ("In June 2022, the late share was 5.9794%.", "contradicted"),       # July's number, June
])
def test_rules_verdicts(store, sentence, expected):
    assert verdict(sentence, store) == expected


def test_rules_baseline_on_dev_split(store):
    """Locks in the dev baseline: 14/20. The 6 misses are the 5 claims about measures not approved
    yet (#12, 15, 18, 27, 36) and #9, whose two values are left to the model."""
    rows = rules_only("dev", store=store)
    misses = sorted(r["id"] for r in rows if r["verdict"] != r["expected"])
    assert misses == [9, 12, 15, 18, 27, 36]
    assert not [r for r in rows if r["verdict"] == "supported" and r["expected"] != "supported"]


# ---------- the verdict: shared evidence records, verified only ----------

def claim(**kw):
    base = dict(trust="CarMax 2019-1", measure="late_count", kind="change", from_period="2022-06",
                to_period="2022-07", direction="up", source="llm")
    return StructuredClaim(**{**base, **kw})


def test_verdict_agrees_with_the_answer_key_on_every_approved_measure_label(store):
    """Cross-check only: from the same structured fields, decide() (on the evidence records) and
    validation.claims.grade (on its own built-in values) give the same verdict. This checks the
    labels and the verdict code against each other; the claim checker is scored separately."""
    checked = 0
    for c in load():
        if c.measure in ("late_count", "late_balance", "late_share", "delinquency") and c.trust == CTX.trust:
            claim = StructuredClaim(**label_fields(c), trust=c.trust, source="rules")
            assert decide(claim, CTX, store).verdict == grade(c), c.id
            checked += 1
    assert checked == 40                      # 42 approved-measure labels, 2 about other trusts


def test_verdict_lists_the_evidence_it_used(store):
    v = decide(claim(measure="late_balance", direction="down"), CTX, store)
    assert v.verdict == "supported"
    assert v.evidence_ids == ["1762278:2022-06:late_balance", "1762278:2022-07:late_balance"]
    assert "14433950.26" in v.reason and "14018770.88" in v.reason


def test_ambiguous_delinquency_cites_all_three_measures_for_both_months(store):
    v = decide(claim(measure="delinquency"), CTX, store)
    assert v.verdict == "ambiguous" and len(v.evidence_ids) == 6


@pytest.mark.parametrize("kw, reason", [
    ({"measure": None}, "approved measure"),
    ({"trust": "Santander 2019-1"}, "No evidence loaded"),
    ({"to_period": "2022-08"}, "No late_count evidence"),
    ({"direction": None}, "nothing to check"),                   # a change claim that says nothing
    ({"kind": "level", "period": "2022-07", "from_period": None, "to_period": None,
      "direction": None}, "nothing to check"),                   # a level with no value
])
def test_claims_with_nothing_checkable_are_insufficient(store, kw, reason):
    v = decide(claim(**kw), CTX, store)
    assert v.verdict == "insufficient_evidence" and reason in v.reason


def test_wrong_unit_for_the_measure_is_contradicted(store):
    v = decide(claim(value=Decimal(4), unit="USD"), CTX, store)
    assert v.verdict == "contradicted" and "not USD" in v.reason


def test_held_evidence_is_never_used_and_its_value_never_cited():
    held = make_record(CARMAX_TRUST, "2022-07", 43, "late_count", "1335", status="held",
                       reason_code="AUDIT_FAILED", reason="2 duplicate loan IDs.")
    s = EvidenceStore([make_record(CARMAX_TRUST, "2022-06", 42, "late_count", "1331"), held])
    v = decide(claim(), CTX, s)
    assert v.verdict == "insufficient_evidence" and "held" in v.reason and "1335" not in v.reason
    assert v.evidence_ids == ["1762278:2022-06:late_count", "1762278:2022-07:late_count"]


def restated(record, **fields):
    """The record with some fields changed, validated again by the shared contract."""
    return EvidenceRecord.model_validate({**record.model_dump(), **fields})


def test_reported_number_is_shown_as_the_filings_own_and_gives_no_verdict():
    reported = restated(make_record(CARMAX_TRUST, "2022-07", 43, "late_count", "1335"), status="reported",
                        reason_code="REPORTED_ONLY", reason="taken from line 74", computed_value=None,
                        difference=None)
    s = EvidenceStore([make_record(CARMAX_TRUST, "2022-06", 42, "late_count", "1331"), reported])
    v = decide(claim(), CTX, s)
    assert v.verdict == "insufficient_evidence"
    assert "1335 loans is the filing's own number" in v.reason and "not verified" in v.reason


@pytest.mark.parametrize("status, code", [("not_reconciled", "VALUE_MISMATCH"),
                                          ("no_comparable_evidence", "NOT_COMPARABLE")])
def test_other_unverified_statuses_give_no_verdict(status, code):
    bad = restated(make_record(CARMAX_TRUST, "2022-07", 43, "late_count", "1335", computed="1336"),
                   status=status, reason_code=code, reason="differs",
                   difference=None if status == "no_comparable_evidence" else Decimal(1))
    s = EvidenceStore([make_record(CARMAX_TRUST, "2022-06", 42, "late_count", "1331"), bad])
    assert decide(claim(), CTX, s).verdict == "insufficient_evidence"


def test_another_trust_is_checked_against_its_own_evidence_by_cik(store):
    c = StructuredClaim(trust="Example 2020-1", measure="late_count", kind="level", period="2022-07",
                        value=Decimal(500), unit="loans", source="llm")
    v = decide(c, CTX, store)
    assert v.verdict == "supported" and v.evidence_ids == ["9999999:2022-07:late_count"]
    v = decide(c.model_copy(update={"measure": "late_balance", "value": Decimal(2000000), "unit": "USD"}),
               CTX, store)
    assert v.verdict == "insufficient_evidence" and "not_reconciled" in v.reason


def test_a_santander_memo_matches_santander_by_cik():
    ctx = MemoContext(cik="1111111", trust="Santander 2019-1", lender="Santander", period="2022-07")
    c = read("Santander's late share rose in July.", ctx)
    assert (c.trust, c.cik, c.measure) == ("Santander 2019-1", "1111111", "late_share")
    assert read("Santander Drive 2019-1 late loans rose in July.", ctx).cik == "1111111"
    assert read("Santander Drive 2020-3 late loans rose in July.", ctx).cik is None


def test_share_level_in_percentage_points_is_contradicted(store):
    v = decide(claim(measure="late_share", kind="level", period="2022-07", from_period=None,
                     to_period=None, direction=None, value=Decimal("5.9794"), unit="points"), CTX, store)
    assert v.verdict == "contradicted" and "not points" in v.reason


def test_the_verb_may_is_not_the_month_may():
    c = read("The late share may have fallen in July.", CTX)
    assert (c.from_period, c.to_period) == ("2022-06", "2022-07")


def test_a_sentence_naming_another_days_late_group_is_not_read_as_late_count():
    """It names loans less than 30 days late; the rules do not guess which group a number is about
    (PR #35 review: other thresholds are not the approved measure)."""
    c = read("Loans less than 30 days late are not counted; 1,335 loans were over 30 days late in July.", CTX)
    assert c.measure is None and "less than 30 days" in c.quoted_words


# ---------- PR #35 review (Guna): sentences the rules got wrong ----------
# CarMax 2019-1, July 2022 memo. True values: 1,331 -> 1,335 loans; $14,433,950.26 -> $14,018,770.88
# (a 2.876% fall); late share 5.7598% -> 5.9794%.

@pytest.mark.parametrize("sentence, expected", [
    # 1. a number after "to"/"at" is the level reached; "more than" is a floor
    ("Late loans rose to 1,335 in July 2022.", "supported"),
    ("The late balance fell to $14,018,770.88 in July 2022.", "supported"),
    ("Late loans ended up at 1,335 in July 2022.", "supported"),
    ("More than 1,300 loans were late in July 2022.", "supported"),
    # 2. million / thousand scale the number
    ("The late balance was $14.0 million in July 2022.", "supported"),
    # 3. a % with "late balance" is a % change of the balance (it fell 2.88%)
    ("The late balance rose 3% in July.", "contradicted"),
    # 4. day ranges, "30+" and years are not values
    ("Loans 31-60 days late rose in July.", "insufficient_evidence"),    # one bucket: not approved
    ("Loans 30+ days past due rose in July.", "supported"),              # assumption: 30+ = late
    ("Late loans rose in Jun 2022.", "insufficient_evidence"),           # May -> June: no May evidence
    # 5. "since June" in a July memo is June -> July
    ("Late loans have risen since June.", "supported"),
    # 7. compared at the decimals the sentence uses
    ("Late loans made up 5.98% of the pool in July 2022.", "supported"),
    ("Late loans made up 5.9791% of the pool in July 2022.", "contradicted"),
])
def test_review_sentences(store, sentence, expected):
    assert verdict(sentence, store) == expected


@pytest.mark.parametrize("sentence, expected", [
    ("Late loans fell to 1,335 in July 2022.", "contradicted"),           # level right, direction wrong
    ("Late loans rose to 1,300 in July 2022.", "contradicted"),           # direction right, level wrong
    ("Late loans rose to 1,335 in August 2022.", "insufficient_evidence"),  # no August evidence
])
def test_level_reached_checks_both_level_and_direction(store, sentence, expected):
    assert verdict(sentence, store) == expected


def test_rose_to_is_a_new_level_and_ended_up_at_without_direction_is_a_level():
    c = read("Late loans rose to 1,335 in July 2022.", CTX)
    assert (c.kind, c.direction, c.change_value, c.value, c.from_period, c.to_period) == \
           ("change", "up", "new_level", Decimal(1335), "2022-06", "2022-07")
    c = read("Late loans ended up at 1,335 in July 2022.", CTX)
    assert (c.kind, c.direction, c.period, c.value) == ("level", None, "2022-07", Decimal(1335))


def test_more_than_is_a_floor_not_a_direction():
    c = read("More than 1,300 loans were late in July 2022.", CTX)
    assert (c.measure, c.kind, c.direction, c.bound, c.value) == ("late_count", "level", None, "above", Decimal(1300))


def test_million_scales_the_value_and_keeps_its_precision(store):
    c = read("The late balance was $14.0 million in July 2022.", CTX)
    assert (c.value, c.unit) == (Decimal("14000000"), "USD")
    assert verdict("The late balance was $14.1 million in July 2022.", store) == "contradicted"


def test_percent_with_late_balance_is_a_change_of_the_balance(store):
    c = read("The late balance rose 3% in July.", CTX)
    assert (c.measure, c.kind, c.unit, c.value) == ("late_balance", "change", "percent", Decimal(3))
    assert verdict("The late balance fell 2.88% in July.", store) == "supported"


def test_day_ranges_and_years_are_not_values():
    assert read("Loans 31-60 days late rose in July.", CTX).measure is None
    c = read("Loans 30+ days past due rose in July.", CTX)
    assert (c.measure, c.value, c.from_period, c.to_period) == ("late_count", None, "2022-06", "2022-07")
    c = read("Late loans rose in Jun 2022.", CTX)
    assert (c.value, c.from_period, c.to_period) == (None, "2022-05", "2022-06")


def test_only_a_year_after_in_of_during_for_is_stripped(store):
    c = read("Late loans rose to 2000 in July 2022.", CTX)
    assert (c.value, c.unit, c.change_value, c.to_period) == (Decimal(2000), "loans", "new_level", "2022-07")
    assert verdict("Late loans rose to 2000 in July 2022.", store) == "contradicted"   # true: 1,335
    assert read("Late loans rose to 2000", CTX).value == Decimal(2000)
    c = read("Late loans rose in 2022.", CTX)
    assert (c.value, c.direction) == (None, "up")


def test_since_a_month_runs_to_the_memo_month():
    c = read("Late loans have risen since June.", CTX)
    assert (c.from_period, c.to_period, c.direction) == ("2022-06", "2022-07", "up")
    assert read("Late loans have risen since July.", CTX) is None        # no range in a July memo


def test_month_after_the_memo_month_is_last_year(store):
    jan = MemoContext(cik="1762278", trust="CarMax 2019-1", lender="CarMax", period="2023-01")
    c = read("Late loans rose from December to January.", jan)
    assert (c.from_period, c.to_period) == ("2022-12", "2023-01")
    assert decide(c, jan, store).verdict == "insufficient_evidence"     # no evidence for those months


@pytest.mark.parametrize("kw", [
    {"kind": "level", "from_period": None, "to_period": None, "direction": None,
     "value": Decimal(1335), "unit": "loans"},                          # a level with no period
    {"from_period": None, "to_period": None},                          # a change with no months
    {"to_period": None},
    {"from_period": "2022-07", "to_period": "2022-06"},                # months in the wrong order
])
def test_claims_without_months_fail_validation(kw):
    with pytest.raises(ValidationError):
        claim(**kw)


def test_decide_never_raises_on_a_claim_without_months(store):
    """model_construct skips validation, as a careless caller might; decide still must not raise."""
    for kw in ({"kind": "level", "period": None, "value": Decimal(1335), "unit": "loans"},
               {"kind": "change", "from_period": None, "to_period": None, "direction": "up"}):
        bad = StructuredClaim.model_construct(trust="CarMax 2019-1", measure="late_count",
                                              source="llm", **kw)
        assert decide(bad, CTX, store).verdict == "insufficient_evidence"


# ---------- PR #35 review (Lokesh): negation and days-late thresholds ----------
# CarMax July 2022: late count rose (1,331 -> 1,335), late balance fell, late share rose.

@pytest.mark.parametrize("sentence, expected", [
    ("The number of late loans did not increase in July 2022.", "contradicted"),   # the exact review sentences
    ("The late balance did not fall in July 2022.", "contradicted"),
    ("The number of late loans increased in July 2022.", "supported"),            # positive controls
    ("The late balance fell in July 2022.", "supported"),
    ("The late balance didn't rise in July 2022.", "supported"),                  # variants
    ("There was no increase in late loans in July 2022.", "contradicted"),
    ("The late share has not fallen since June.", "supported"),
    ("The number of late loans did not decrease in July 2022.", "supported"),
    ("Delinquency did not improve in July 2022.", "ambiguous"),                   # the three measures disagree
])
def test_negated_direction_is_checked_not_dropped(store, sentence, expected):
    assert verdict(sentence, store) == expected


def test_negation_is_read_as_not_that_direction():
    c = read("The number of late loans did not increase in July 2022.", CTX)
    assert (c.measure, c.direction, c.negated, c.value) == ("late_count", "up", True, None)
    assert "not" in c.quoted_words and "increase" in c.quoted_words


@pytest.mark.parametrize("sentence", [
    "Late loans did not rise by 4 in July 2022.",            # a negated change with a size
    "The late share was not 5.98% in July 2022.",            # a negated level
    "Late loans rose but not by much in July 2022.",          # a "not" the rules cannot place
])
def test_negation_the_rules_cannot_place_goes_to_the_model(sentence):
    assert read(sentence, CTX) is None


@pytest.mark.parametrize("sentence", [
    "Loans more than 60 days late totalled 1,335 in July 2022.",     # the exact review sentence
    "Loans more than 90 days late rose in July 2022.",
    "Loans over 90 days past due fell in July 2022.",
    "Loans less than 30 days late fell in July 2022.",
    "Loans 60 days late rose in July 2022.",
    "Loans 61-90 days late totalled 300 in July 2022.",
    "Loans at least 60 days late rose in July 2022.",
])
def test_other_days_late_groups_are_not_the_approved_measure(store, sentence):
    c = read(sentence, CTX)
    assert c.measure is None
    assert decide(c, CTX, store).verdict == "insufficient_evidence"


@pytest.mark.parametrize("sentence", [
    "Loans more than 30 days late totalled 1,335 in July 2022.",     # the positive control
    "Loans over 30 days late rose in July 2022.",
    "Loans 30+ days past due rose in July.",
    "Loans 31+ days past due rose in July 2022.",
    "Loans at least 31 days late rose in July 2022.",
])
def test_the_approved_threshold_is_still_late_count(store, sentence):
    assert read(sentence, CTX).measure == "late_count" and verdict(sentence, store) == "supported"


def test_a_negated_claim_needs_a_direction_and_no_value():
    with pytest.raises(ValidationError):
        claim(negated=True, value=Decimal(4), unit="loans")
    with pytest.raises(ValidationError):
        claim(negated=True, direction=None)
