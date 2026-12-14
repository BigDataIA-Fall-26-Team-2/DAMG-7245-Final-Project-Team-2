"""check_claim: rules first, then the claim agent, then the Python verdict and template wording
(README 5.5, 5.6). FakeModel only. Run: pytest -q
"""
import pytest

from agent.check import check_claim
from agent.evaluate import CARMAX
from agent.evidence_store import EvidenceStore
from agent.model_client import FakeModel
from agent.prompts import AgentStep, ModelClaim
from conftest import CARMAX as CARMAX_TRUST, make_record

CTX = CARMAX
TWO_VALUES = "The late share of the pool rose from 5.7598% to 5.9794%."


@pytest.fixture(scope="module")
def store(evidence_records):
    return EvidenceStore(evidence_records)


def answer(**fields):
    base = dict(trust="CarMax 2019-1", measure="late_share", kind="change", period=None, from_period="2022-06",
                to_period="2022-07", direction="up", negated=False, value=None, unit=None, change_value="size", bound=None,
                quoted_words=["late share", "rose"])
    return FakeModel.reply(AgentStep(action="answer", tool_calls=[], claim=ModelClaim(**{**base, **fields}),
                                     clarifying_question=None))


# ---------- rules path ----------

def test_rules_path_needs_no_model_and_a_supported_claim_needs_no_rewrite(store):
    fake = FakeModel([])
    r = check_claim("Late balances declined month over month.", CTX, store, model=fake)
    assert (r.status, r.source, r.verdict.verdict, r.suggested_wording, r.manual_review) == \
           ("checked", "rules", "supported", None, False)
    assert fake.calls == [] and r.log.records == []


def test_ambiguous_delinquency_gets_the_template_wording(store):
    r = check_claim("Delinquencies worsened month over month.", CTX, store)
    assert r.verdict.verdict == "ambiguous" and not r.manual_review
    assert r.suggested_wording == (
        "From June 2022 to July 2022, 4 more loans were over 30 days late (1,331 to 1,335), but their balance "
        "fell by $415,179.38 (from $14,433,950.26 to $14,018,770.88), and the late share rose by 0.2196 "
        "percentage points (from 5.7598% to 5.9794%).")


@pytest.mark.parametrize("sentence, wording", [
    ("The late share decreased in July.",
     "The late share rose from 5.7598% in June 2022 to 5.9794% in July 2022."),
    ("In June 2022, the late share was 5.9794%.",
     "The late share was 5.7598% in June 2022."),
    ("The late balance fell by $415,179.83.",
     "The late balance fell from $14,433,950.26 in June 2022 to $14,018,770.88 in July 2022."),
    ("Late loans fell to 1,335 in July 2022.",
     "The number of loans more than 30 days late rose from 1,331 in June 2022 to 1,335 in July 2022."),
])
def test_contradicted_claims_get_the_measured_fact(store, sentence, wording):
    r = check_claim(sentence, CTX, store)
    assert r.verdict.verdict == "contradicted" and r.suggested_wording == wording


def test_no_wording_without_verified_values():
    held = make_record(CARMAX_TRUST, "2022-07", 43, "late_share", "5.9794", status="held",
                       reason_code="DEFINITION_UNRESOLVED", reason="basis not settled")
    s = EvidenceStore([make_record(CARMAX_TRUST, "2022-06", 42, "late_share", "5.7598"), held])
    r = check_claim("The late share decreased in July.", CTX, s)
    assert r.verdict.verdict == "insufficient_evidence" and r.suggested_wording is None and r.manual_review


def test_insufficient_evidence_is_labelled_for_manual_review(store):
    r = check_claim("The late balance fell in May 2022.", CTX, store)
    assert (r.verdict.verdict, r.suggested_wording, r.manual_review) == ("insufficient_evidence", None, True)


# ---------- model path ----------

def test_model_claim_gets_the_python_verdict_and_wording(store):
    r = check_claim(TWO_VALUES, CTX, store, model=FakeModel([answer(direction="down")]))
    assert (r.source, r.verdict.verdict) == ("llm", "contradicted")
    assert r.suggested_wording == "The late share rose from 5.7598% in June 2022 to 5.9794% in July 2022."


def test_clarifying_question_means_no_verdict_yet(store):
    step = AgentStep(action="clarify", tool_calls=[], claim=None, clarifying_question="Which measure do you mean?")
    r = check_claim(TWO_VALUES, CTX, store, model=FakeModel([FakeModel.reply(step)]))
    assert (r.status, r.clarifying_question, r.claim, r.manual_review) == \
           ("clarify", "Which measure do you mean?", None, False)
    assert "clarifying question" in r.verdict.reason


def test_no_model_or_a_stopped_agent_means_manual_review(store):
    r = check_claim(TWO_VALUES, CTX, store)
    assert r.manual_review and r.source == "none" and "no model" in r.verdict.reason
    r = check_claim(TWO_VALUES, CTX, store, model=FakeModel([answer(quoted_words=["x"]), answer(quoted_words=["x"])]))
    assert r.manual_review and "invalid_answer" in r.verdict.reason and r.suggested_wording is None


# ---------- PR #35 review (Lokesh), end to end ----------

@pytest.mark.parametrize("sentence", [
    "The number of late loans did not increase in July 2022.",
    "The late balance did not fall in July 2022.",
    "Loans more than 60 days late totalled 1,335 in July 2022.",
    "Loans more than 90 days late rose in July 2022.",
    "Loans less than 30 days late fell in July 2022.",
])
def test_review_sentences_are_never_supported(store, sentence):
    assert check_claim(sentence, CTX, store).verdict.verdict != "supported"


def test_a_contradicted_negation_gets_the_measured_fact(store):
    r = check_claim("The number of late loans did not increase in July 2022.", CTX, store)
    assert r.verdict.verdict == "contradicted"
    assert r.suggested_wording == ("The number of loans more than 30 days late rose from 1,331 in June 2022 "
                                   "to 1,335 in July 2022.")


def test_positive_controls_end_to_end(store):
    assert check_claim("The number of late loans increased in July 2022.", CTX, store).verdict.verdict == "supported"
    assert check_claim("The late balance fell in July 2022.", CTX, store).verdict.verdict == "supported"
    assert check_claim("Loans more than 30 days late totalled 1,335 in July 2022.", CTX, store).verdict.verdict \
        == "supported"
