"""The claim agent's tool-calling loop, with FakeModel only (README 5.5 "Agentic workflow", 5.6,
5.7 stage 9). Run: pytest -q
"""
import json
from decimal import Decimal

import pytest

from agent.evaluate import CARMAX
from agent.evidence_store import EvidenceStore
from agent.loop import run_agent
from agent.model_client import Budget, CallLog, FakeModel
from agent.prompts import AgentStep, ModelClaim, ToolCall

CTX = CARMAX
TWO_VALUES = "The late share of the pool rose from 5.7598% to 5.9794%."    # dev #9: rules leave it to the model
GOOD = dict(measure="late_share", kind="change", from_period="2022-06", to_period="2022-07", direction="up",
            quoted_words=["late share", "rose"])


@pytest.fixture(scope="module")
def store(evidence_records):
    return EvidenceStore(evidence_records)


def call(tool, cik=None, measure=None, months=None, evidence_id=None):
    return ToolCall(tool=tool, cik=cik, measure=measure, months=months, evidence_id=evidence_id)


def tools(*calls):
    return FakeModel.reply(AgentStep(action="tools", tool_calls=list(calls), claim=None, clarifying_question=None))


def answer(**fields):
    base = dict(trust="CarMax 2019-1", measure=None, kind="level", period=None, from_period=None, to_period=None,
                direction=None, negated=False, value=None, unit=None, change_value="size", bound=None, quoted_words=[])
    claim = ModelClaim(**{**base, **GOOD, **fields})
    return FakeModel.reply(AgentStep(action="answer", tool_calls=[], claim=claim, clarifying_question=None))


def clarify(question):
    return FakeModel.reply(AgentStep(action="clarify", tool_calls=[], claim=None, clarifying_question=question))


DEF_SHARE = call("get_definition", cik="1762278", measure="late_share")
MEASURES_SHARE = call("get_measures", cik="1762278", measure="late_share", months=["2022-06", "2022-07"])


# ---------- tools, then an answer ----------

def test_tool_results_go_back_as_data_then_the_answer_is_accepted(store):
    fake, log = FakeModel([tools(DEF_SHARE), answer()]), CallLog()
    r = run_agent(TWO_VALUES, CTX, store, fake, log=log)
    assert r.claim.measure == "late_share" and r.tool_calls == 1 and r.calls == 2
    second = fake.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]      # ends with a user turn: no prefill
    assert json.loads(second[1]["content"])["action"] == "tools"
    assert second[2]["content"].startswith('<tool_result tool="get_definition">')
    assert "late_balance as a percent of the pool balance" in second[2]["content"]
    assert [(x.outcome, x.tools) for x in log.records] == [("tools", ["get_definition"]), ("ok", [])]


def test_several_tools_in_one_step_up_to_four_in_total(store):
    fake = FakeModel([tools(DEF_SHARE, MEASURES_SHARE), tools(DEF_SHARE, MEASURES_SHARE), answer()])
    r = run_agent(TWO_VALUES, CTX, store, fake)
    assert r.claim is not None and r.tool_calls == 4 and r.calls == 3


# ---------- limits ----------

def test_asking_for_too_many_tools_at_once_runs_none_and_stops(store):
    fake, log = FakeModel([tools(*[DEF_SHARE] * 5), answer()]), CallLog()
    r = run_agent(TWO_VALUES, CTX, store, fake, log=log)
    assert r.claim is None and r.reason == "budget_tools" and r.tool_calls == 0 and len(fake.calls) == 1
    assert [x.outcome for x in log.records] == ["too_many_tools", "budget_tools"]


def test_too_many_tools_across_steps_stops(store):
    fake = FakeModel([tools(DEF_SHARE, DEF_SHARE, DEF_SHARE), tools(DEF_SHARE, DEF_SHARE), answer()])
    r = run_agent(TWO_VALUES, CTX, store, fake)
    assert r.reason == "budget_tools" and r.tool_calls == 3 and len(fake.calls) == 2


def test_tool_steps_cannot_go_past_three_model_calls(store):
    fake = FakeModel([tools(DEF_SHARE), tools(DEF_SHARE), tools(DEF_SHARE), answer()])
    r = run_agent(TWO_VALUES, CTX, store, fake)
    assert r.reason == "budget_calls" and len(fake.calls) == 3


def test_tool_limit_comes_from_the_budget(store):
    fake = FakeModel([tools(DEF_SHARE, DEF_SHARE), answer()])
    assert run_agent(TWO_VALUES, CTX, store, fake, budget=Budget(max_tool_calls=1)).reason == "budget_tools"


# ---------- unknown tools and bad arguments ----------

def test_unknown_tool_is_refused_and_counted(store):
    fake = FakeModel([tools(call("delete_rows", cik="1762278")), answer()])
    r = run_agent(TWO_VALUES, CTX, store, fake)
    result = fake.calls[1]["messages"][-1]["content"]
    assert result.startswith('<tool_result tool="unknown">') and "unknown tool" in result
    assert "delete_rows" not in result and r.claim is not None and r.tool_calls == 1


@pytest.mark.parametrize("bad, message", [
    (call("get_measures", cik="1762278", measure="pool_balance", months=["2022-07"]), "needs cik, one measure"),
    (call("get_measures", cik="1762278", measure="late_count", months=["July 2022"]), "YYYY-MM"),
    (call("get_measures", cik="1762278", measure="late_count", months=None), "needs cik, one measure"),
    (call("get_evidence", evidence_id="1762278:2022-08:late_count"), "no evidence record"),
    (call("get_definition", cik="0000000", measure="late_count"), "no definition"),
])
def test_bad_tool_arguments_return_an_error_not_an_exception(store, bad, message):
    fake = FakeModel([tools(bad), answer()])
    run_agent(TWO_VALUES, CTX, store, fake)
    assert message in fake.calls[1]["messages"][-1]["content"]


# ---------- what the tools show ----------

def test_only_verified_values_are_shown_to_the_model(store):
    fake = FakeModel([tools(MEASURES_SHARE, call("get_measures", cik="9999999", measure="late_share",
                                                  months=["2022-07"]),
                            call("get_evidence", evidence_id="9999999:2022-07:late_balance")), answer()])
    run_agent(TWO_VALUES, CTX, store, fake)
    text = fake.calls[1]["messages"][-1]["content"]
    shown = [json.loads(part.split(">", 1)[1]) for part in text.split("</tool_result>") if part.strip()]
    assert [Decimal(m["value"]) for m in shown[0]["months"]] == [Decimal("5.7598"), Decimal("5.9794")]  # reconciled
    assert shown[1]["months"] == [{"month": "2022-07", "status": "held", "evidence_id": "9999999:2022-07:late_share",
                                   "unit": "percent"}]                                       # no value
    assert shown[2]["status"] == "not_reconciled" and "value" not in shown[2] and "inputs" not in shown[2]
    assert "3.1" not in text and "2000000" not in text


# ---------- numbers in the answer ----------

def test_a_number_from_a_tool_result_is_rejected(store):
    copied = answer(value="0.2196", unit="points")          # computed from tool results, not in the sentence
    fake, log = FakeModel([tools(MEASURES_SHARE), copied, answer()]), CallLog()
    r = run_agent(TWO_VALUES, CTX, store, fake, log=log)
    assert r.claim is not None and r.claim.value is None
    assert "number the sentence itself states" in fake.calls[2]["messages"][-1]["content"]
    assert [x.outcome for x in log.records] == ["tools", "invalid", "ok"]


def test_a_number_twice_gives_up(store):
    fake = FakeModel([answer(value="14018770.88", unit="USD"), answer(value="14018770.88", unit="USD")])
    assert run_agent(TWO_VALUES, CTX, store, fake).reason == "invalid_answer"


def test_a_number_the_sentence_states_is_accepted(store):
    fake = FakeModel([answer(value="5.9794", unit="percent", change_value="new_level",
                             quoted_words=["late share", "rose", "5.9794%"])])
    r = run_agent(TWO_VALUES, CTX, store, fake)
    assert r.claim.value == Decimal("5.9794")


# ---------- clarifying questions ----------

def test_a_clarifying_question_ends_the_loop(store):
    r = run_agent("Delinquency moved.", CTX, store,
                  FakeModel([clarify("Do you mean the number of late loans, their balance or the late share?")]))
    assert r.clarifying_question.startswith("Do you mean") and r.claim is None


@pytest.mark.parametrize("question, ok", [
    ("Do you mean July 2022 or June 2022?", True),           # a year is allowed
    ("Do you mean 1,335 loans?", False),                     # a number is not
    ("", False),
    ("x" * 301, False),
])
def test_numbers_are_not_allowed_in_a_clarifying_question(store, question, ok):
    fake = FakeModel([clarify(question), clarify("Which measure do you mean?")])
    r = run_agent("Delinquency moved.", CTX, store, fake)
    assert r.clarifying_question == (question if ok else "Which measure do you mean?")


# ---------- PR #35 review: the model path keeps the same rules ----------

def test_model_cannot_map_another_days_late_group_to_late_count(store):
    sentence = "Loans more than 60 days late kept climbing over the summer."   # rules leave it to the model
    late_count = answer(measure="late_count", quoted_words=["Loans"], kind="change")
    fake = FakeModel([late_count, late_count])
    r = run_agent(sentence, CTX, store, fake)
    assert r.claim is None and r.reason == "invalid_answer"
    assert "not the approved late definition" in fake.calls[1]["messages"][-1]["content"]
    fake = FakeModel([late_count, answer(measure=None, kind="level", quoted_words=["Loans"], direction=None,
                                         from_period=None, to_period=None)])
    assert run_agent(sentence, CTX, store, fake).claim.measure is None


def test_model_can_return_a_negated_claim(store):
    sentence = "Late loans, contrary to reports, did not keep rising from June to July 2022."
    fake = FakeModel([answer(measure="late_count", negated=True, quoted_words=["Late loans", "did not keep rising"])])
    r = run_agent(sentence, CTX, store, fake)
    assert r.claim.negated and r.claim.direction == "up"
