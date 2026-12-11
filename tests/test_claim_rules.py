"""Rules mapping and the Python verdict (README 5.7 stage 7, rules part). Run: pytest -q

Rule tests use dev-split, notebook and PR #35 review sentences only; held-out wording stays out
of the tests.
Expected values come from the CarMax certificates (validation/samples), not from the code.
"""
from decimal import Decimal

import pytest

from agent.evaluate import CARMAX, rules_only
from agent.evidence_store import EvidenceStore
from agent.rules import read
from pydantic import ValidationError

from agent.schemas import MemoContext, StructuredClaim
from agent.verdict import decide
from validation.claims import grade, load

CTX = CARMAX


@pytest.fixture(scope="module")
def store():
    return EvidenceStore.from_carmax_sample()


def verdict(sentence, store):
    claim = read(sentence, CTX)
    return decide(claim, CTX, store).verdict if claim else None


# ---------- rules: what they read ----------

def test_reads_a_level_with_month_value_and_unit():
    c = read("Late loans totalled 1,335 at the end of July 2022.", CTX)
    assert (c.measure, c.kind, c.period, c.value, c.unit) == ("late_count", "level", "2022-07", Decimal(1335), "count")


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


def test_other_trust_keeps_its_name():
    assert read("CarMax 2020-1 delinquency rose in July 2022.", CTX).trust == "CarMax 2020-1"
    assert read("CarMax 2019-1 delinquency rose in July 2022.", CTX).trust == "CarMax 2019-1"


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


# ---------- verdict wrapper: guards around grade() ----------

def claim(**kw):
    base = dict(trust="CarMax 2019-1", measure="late_count", kind="change", from_period="2022-06",
                to_period="2022-07", direction="up", source="llm")
    return StructuredClaim(**{**base, **kw})


def test_wrapper_agrees_with_the_answer_key_on_every_approved_measure_label(store):
    """Same structured fields in, same verdict out as validation.claims.grade (the answer key)."""
    checked = 0
    for c in load():
        if c.measure in ("late_count", "late_balance", "late_share", "delinquency") and c.trust == CTX.trust:
            fields = c.model_dump(include={"trust", "measure", "kind", "period", "from_period",
                                           "to_period", "direction", "value", "unit"})
            assert decide(StructuredClaim(**fields, source="rules"), CTX, store).verdict == grade(c), c.id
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


def test_held_evidence_is_never_used(store):
    held = store.get_evidence("1762278:2022-07:late_count").model_copy(
        update={"status": "held", "reason": "2 duplicate loan IDs."})
    others = [store.get_evidence("1762278:2022-06:late_count")]
    v = decide(claim(), CTX, EvidenceStore(others + [held]))
    assert v.verdict == "insufficient_evidence" and "held" in v.reason


def test_evidence_that_differs_from_the_graders_values_is_not_checked(store):
    """The guard while grade() reads its own LEVELS: never grade against a number we did not serve."""
    changed = store.get_evidence("1762278:2022-07:late_count").model_copy(
        update={"reported_value": Decimal(1330)})
    others = [store.get_evidence("1762278:2022-06:late_count")]
    v = decide(claim(), CTX, EvidenceStore(others + [changed]))
    assert v.verdict == "insufficient_evidence" and "differs" in v.reason


def test_share_level_in_percentage_points_is_contradicted(store):
    v = decide(claim(measure="late_share", kind="level", period="2022-07", from_period=None,
                     to_period=None, direction=None, value=Decimal("5.9794"), unit="points"), CTX, store)
    assert v.verdict == "contradicted" and "not points" in v.reason


def test_the_verb_may_is_not_the_month_may():
    c = read("The late share may have fallen in July.", CTX)
    assert (c.from_period, c.to_period) == ("2022-06", "2022-07")


def test_less_than_30_days_is_not_a_direction():
    c = read("Loans less than 30 days late are not counted; 1,335 loans were over 30 days late in July.", CTX)
    assert (c.kind, c.direction, c.value) == ("level", None, Decimal(1335))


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
    assert (c.value, c.unit, c.change_value, c.to_period) == (Decimal(2000), "count", "new_level", "2022-07")
    assert verdict("Late loans rose to 2000 in July 2022.", store) == "contradicted"   # true: 1,335
    assert read("Late loans rose to 2000", CTX).value == Decimal(2000)
    c = read("Late loans rose in 2022.", CTX)
    assert (c.value, c.direction) == (None, "up")


def test_since_a_month_runs_to_the_memo_month():
    c = read("Late loans have risen since June.", CTX)
    assert (c.from_period, c.to_period, c.direction) == ("2022-06", "2022-07", "up")
    assert read("Late loans have risen since July.", CTX) is None        # no range in a July memo


def test_month_after_the_memo_month_is_last_year(store):
    jan = MemoContext(trust_id="1762278", trust="CarMax 2019-1", period="2023-01")
    c = read("Late loans rose from December to January.", jan)
    assert (c.from_period, c.to_period) == ("2022-12", "2023-01")
    assert decide(c, jan, store).verdict == "insufficient_evidence"     # no evidence for those months


@pytest.mark.parametrize("kw", [
    {"kind": "level", "from_period": None, "to_period": None, "direction": None,
     "value": Decimal(1335), "unit": "count"},                          # a level with no period
    {"from_period": None, "to_period": None},                          # a change with no months
    {"to_period": None},
    {"from_period": "2022-07", "to_period": "2022-06"},                # months in the wrong order
])
def test_claims_without_months_fail_validation(kw):
    with pytest.raises(ValidationError):
        claim(**kw)


def test_decide_never_raises_on_a_claim_without_months(store):
    """model_construct skips validation, as a careless caller might; decide still must not raise."""
    for kw in ({"kind": "level", "period": None, "value": Decimal(1335), "unit": "count"},
               {"kind": "change", "from_period": None, "to_period": None, "direction": "up"}):
        bad = StructuredClaim.model_construct(trust="CarMax 2019-1", measure="late_count",
                                              source="llm", **kw)
        assert decide(bad, CTX, store).verdict == "insufficient_evidence"
