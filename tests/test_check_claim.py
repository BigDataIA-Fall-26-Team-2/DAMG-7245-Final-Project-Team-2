"""check_claim: rules first, then the claim agent, then the Python verdict and template wording
(README 5.5, 5.6). FakeModel only. Run: pytest -q
"""
import json

import pyarrow.parquet as pq
import pytest

import agent.evaluate as evaluate
from agent.check import check_claim
from agent.evaluate import CARMAX
from agent.evidence_store import EvidenceStore
from agent.model_client import CallLog, FakeModel, ModelError, ModelUnavailable
from agent.prompts import AgentStep, ModelClaim
from conftest import CARMAX as CARMAX_TRUST, make_record
from contracts.evidence import to_table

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


# ---------- evaluate.py --live: rules first, then the model (FakeModel stands in for AnthropicModel) ----------

FAKE_KEY = "sk-ant-test-not-a-real-key"


def test_live_scoring_sends_only_the_sentences_the_rules_cannot_read(store):
    log = CallLog()
    rows = evaluate.with_model("dev", store, FakeModel([answer()]), log)   # a second model call would fail
    assert len(rows) == 20
    assert [r["id"] for r in rows if r["to_model"]] == [9]
    assert next(r for r in rows if r["id"] == 9)["verdict"] == "supported"
    assert sorted(r["id"] for r in rows if r["verdict"] != r["expected"]) == [12, 15, 18, 27, 36]
    assert sum(r["manual_review"] for r in rows) == sum(r["verdict"] == "insufficient_evidence" for r in rows)
    assert [c.event for c in log.records] == ["call"]


@pytest.fixture
def parquet(tmp_path, evidence_records):
    path = tmp_path / "evidence.parquet"
    pq.write_table(to_table(evidence_records), path)
    return str(path)


def test_live_run_prints_the_counts_logs_the_calls_and_never_the_key(parquet, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setattr(evaluate, "AnthropicModel", lambda: FakeModel([answer()]))
    monkeypatch.setattr(evaluate, "LOG_PATH", tmp_path / "logs" / "model_calls.jsonl")
    evaluate.main(["--evidence", parquet, "--live"])
    out = capsys.readouterr().out
    assert "Rules + model, dev split: 15/20 verdicts correct (75%)" in out
    assert ("Sent to the model: 1/20\n  Model errors (never scored correct): 0\n"
            "  Clarifying questions (never scored correct): 0\n") in out
    assert "Manual review: 9/20" in out and "Model calls: 1;" in out    # 5 misses + 4 rightly insufficient
    lines = (tmp_path / "logs" / "model_calls.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["event"] == "call"
    assert FAKE_KEY not in out and FAKE_KEY not in lines[0] and TWO_VALUES not in lines[0]


def test_live_run_refuses_without_a_key(parquet, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        evaluate.main(["--evidence", parquet, "--live"])
    assert "--live needs the real model: ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_without_live_no_model_is_created(parquet, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setattr(evaluate, "AnthropicModel", lambda: pytest.fail("no model without --live"))
    evaluate.main(["--evidence", parquet])
    out = capsys.readouterr().out
    assert "Rules only, dev split: 14/20 verdicts correct (70%)" in out and FAKE_KEY not in out


# ---------- a model path that fails is a model error, never a correct verdict (Guna's #54 review) ----------

HELD_OUT_TO_MODEL = [41, 53, 59]        # the held-out sentences the rules cannot read; #53 and #59 expect
                                        # insufficient_evidence, so a failed call would otherwise score right


def no_key():
    raise ModelUnavailable("ANTHROPIC_API_KEY is not set")


@pytest.mark.parametrize("model, reason", [
    (FakeModel([ModelError("http_401", False)] * 3), "model_error: http_401"),            # bad key
    (FakeModel([ModelError("timeout", True)] * 6), "model_error: timeout"),               # timeout after one retry
    (FakeModel([FakeModel.reply(None, stop_reason="refusal")] * 3), "refusal"),
    (FakeModel([], input_tokens=100_000), "budget_input"),                                # budget stop, no call
    (no_key, "model_unavailable"),                                                         # no key at all
])
def test_a_failed_model_path_is_a_model_error_and_never_correct(store, model, reason):
    rows = evaluate.with_model("held_out", store, model, CallLog())
    failed = [r for r in rows if r["model_error"]]
    assert [r["id"] for r in failed] == HELD_OUT_TO_MODEL
    assert {r["model_error"] for r in failed} == {reason}
    for r in failed:
        assert not evaluate._correct(r)
    assert [r["verdict"] == r["expected"] for r in failed if r["id"] in (53, 59)] == [True, True]  # labels match


CLARIFY = AgentStep(action="clarify", tool_calls=[], claim=None, clarifying_question="Which measure do you mean?")


def test_a_clarifying_question_is_counted_separately_and_never_correct(store):
    rows = evaluate.with_model("held_out", store, FakeModel([FakeModel.reply(CLARIFY)] * 3), CallLog())
    asked = [r for r in rows if r["clarify"]]
    assert [r["id"] for r in asked] == HELD_OUT_TO_MODEL
    assert all(r["model_error"] is None and not evaluate._correct(r) for r in asked)
    assert [r["verdict"] == r["expected"] for r in asked if r["id"] in (53, 59)] == [True, True]  # labels match


def test_live_report_lists_clarifying_questions_and_does_not_count_them(parquet, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setattr(evaluate, "AnthropicModel", lambda: FakeModel([FakeModel.reply(CLARIFY)] * 3))
    monkeypatch.setattr(evaluate, "LOG_PATH", tmp_path / "logs" / "model_calls.jsonl")
    evaluate.main(["--evidence", parquet, "--live", "--split", "held_out"])
    out = capsys.readouterr().out
    assert "Rules + model, held_out split: 30/40" in out          # 32/40 if #53 and #59 counted as right
    assert "Clarifying questions (never scored correct): 3 [41, 53, 59]" in out
    assert "Model errors (never scored correct): 0" in out
    for i in HELD_OUT_TO_MODEL:
        assert f"CLARIFY #{i:<3}" in out


def test_live_report_prints_the_model_errors_and_their_reasons(parquet, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setattr(evaluate, "AnthropicModel", lambda: FakeModel([ModelError("http_401", False)] * 3))
    monkeypatch.setattr(evaluate, "LOG_PATH", tmp_path / "logs" / "model_calls.jsonl")
    evaluate.main(["--evidence", parquet, "--live", "--split", "held_out"])
    out = capsys.readouterr().out
    assert "Rules + model, held_out split: 30/40" in out          # 32/40 before: #53 and #59 counted as right
    assert "Model errors (never scored correct): 3 {'model_error: http_401': 3}" in out
    for i in HELD_OUT_TO_MODEL:
        assert f"MODEL ERROR #{i:<3} (model_error: http_401)" in out
    assert FAKE_KEY not in out


# ---------- whole memos (#73): sentence splitting and the memo's trust context ----------

@pytest.mark.parametrize("text, sentences", [
    ("The late share rose to 5.9794% in July 2022. Late loans fell to 1,335.",
     ["The late share rose to 5.9794% in July 2022.", "Late loans fell to 1,335."]),
    ("This memo covers CarMax 2019-1. The late balance fell.", ["This memo covers CarMax 2019-1.", "The late balance fell."]),
    ("U.S. Bank is the trustee. Dr. Smith agrees. The pool is $1.5 million.",
     ["U.S. Bank is the trustee.", "Dr. Smith agrees.", "The pool is $1.5 million."]),
    ('He said "late loans rose." Then they fell!', ['He said "late loans rose."', "Then they fell!"]),
    ("- Late loans rose.\n2. The late balance fell\n\n", ["Late loans rose.", "The late balance fell"]),
    ("Did late loans rise? Yes.", ["Did late loans rise?", "Yes."]),
    # PR #78 review: a lowercase start still begins a new sentence ...
    ("The late balance fell in July 2022. the late loan count fell in July 2022.",
     ["The late balance fell in July 2022.", "the late loan count fell in July 2022."]),
    ("The late share was 5.7598%. the late balance fell.", ["The late share was 5.7598%.", "the late balance fell."]),
    # ... but not after an abbreviation.
    ("U.S. auto loans rose. e.g. the count did.", ["U.S. auto loans rose.", "e.g. the count did."]),
    ("Late loans rose, e.g. the count did, in the U.S. market.", ["Late loans rose, e.g. the count did, in the U.S. market."]),
    ("Late loans rose in Jan. and fell after.", ["Late loans rose in Jan. and fell after."]),
    ("Servicing fees, etc. and more were paid.", ["Servicing fees, etc. and more were paid."]),
    ("Late loans rose in Sept. 2022 and Oct. 2022.", ["Late loans rose in Sept. 2022 and Oct. 2022."]),
    ("Late loans rose in Jan. The late balance fell.", ["Late loans rose in Jan.", "The late balance fell."]),
    ("Fees, etc. The late balance fell.", ["Fees, etc.", "The late balance fell."]),
    ("", []),
    ("   \n  ", []),
])
def test_split_sentences(text, sentences):
    from agent.check import split_sentences
    assert split_sentences(text) == sentences


# The 12 trusts in the evidence snapshot (s3 .../curated/evidence/, written 2026-12-14).
SNAPSHOT_TRUSTS = [
    ("1762278", "CarMax Auto Owner Trust 2019-1", "CarMax", "CarMax 2019-1"),
    ("1796587", "CarMax Auto Owner Trust 2020-1", "CarMax", "CarMax 2020-1"),
    ("1825300", "CarMax Auto Owner Trust 2020-4", "CarMax", "CarMax 2020-4"),
    ("1763799", "Ally Auto Receivables Trust 2019-1", "Ally", "Ally 2019-1"),
    ("1785489", "Ally Auto Receivables Trust 2019-3", "Ally", "Ally 2019-3"),
    ("1793667", "Ally Auto Receivables Trust 2019-4", "Ally", "Ally 2019-4"),
    ("1765880", "AmeriCredit Automobile Receivables Trust 2019-1", "AmeriCredit", "AmeriCredit 2019-1"),
    ("1784564", "AmeriCredit Automobile Receivables Trust 2019-3", "AmeriCredit", "AmeriCredit 2019-3"),
    ("1829012", "AmeriCredit Automobile Receivables Trust 2020-3", "AmeriCredit", "AmeriCredit 2020-3"),
    ("1765910", "Santander Drive Auto Receivables Trust 2019-1", "Santander", "Santander 2019-1"),
    ("1807634", "Santander Drive Auto Receivables Trust 2020-1", "Santander", "Santander 2020-1"),
    ("1830976", "Santander Drive Auto Receivables Trust 2020-4", "Santander", "Santander 2020-4"),
]


@pytest.mark.parametrize("cik, full_name, lender, short", SNAPSHOT_TRUSTS)
def test_memo_context_from_each_snapshot_trust_name(cik, full_name, lender, short):
    from agent import rules
    from agent.check import memo_context
    ctx = memo_context(cik, full_name, "2022-07")
    assert (ctx.cik, ctx.lender, ctx.trust, ctx.period) == (cik, lender, short, "2022-07")
    # The rules treat the short name, and the lender alone, as the memo's own trust ...
    assert rules.is_memo_trust(short, ctx) and rules.is_memo_trust(f"{lender}'s pool", ctx)
    claim = rules.read(f"The late balance of {short} fell in July 2022.", ctx)
    assert claim is not None and claim.cik == cik
    # ... and a different series of the same lender as another trust.
    assert not rules.is_memo_trust(f"{lender} 2018-9", ctx)


def test_memo_context_needs_a_series():
    from agent.check import memo_context
    with pytest.raises(ValueError, match="no series"):
        memo_context("1", "Example Auto Trust", "2022-07")


# ---------- named_measures (PR #78 review): sentences naming more than one measure ----------

# Lokesh's two sentences (second review): rules.py reads "amount", "owed" and "dollar" as balance words.
@pytest.mark.parametrize("sentence", [
    "The late loan count and the amount owed both fell in July 2022.",
    "The number of late loans and the late dollar amount both fell in July 2022.",
])
def test_named_measures_finds_count_and_balance_in_the_review_sentences(sentence):
    from agent.check import named_measures
    assert named_measures(sentence) == ["late_count", "late_balance"]


@pytest.mark.parametrize("sentence, measures", [
    ("The late loan count and late balance both fell in July 2022.", ["late_count", "late_balance"]),
    ("The number of late loans rose and the late share fell.", ["late_count", "late_share"]),
    ("The late balance fell while the pool balance rose.", ["late_balance", "pool_balance"]),
    ("Delinquent accounts and the delinquent amount both fell in July 2022.", ["late_count", "late_balance"]),
    ("Late loans and the late share both fell in July 2022.", ["late_count", "late_share"]),
    ("The late balance and late rate both fell in July 2022.", ["late_balance", "late_share"]),
    ("Late loans fell while the late percentage rose in July 2022.", ["late_count", "late_share"]),
    ("Late loans and their balance both fell in July 2022.", ["late_count", "late_balance"]),
    ("More loans were late but they owed less in July 2022.", ["late_count", "late_balance"]),
    ("Fewer borrowers were late and they owed less in July 2022.", ["late_count", "late_balance"]),
    ("Delinquencies and the dollars past due both fell in July 2022.", ["late_count", "late_balance"]),
    ("How many loans were late, and how much did they owe, in July 2022?", ["late_count", "late_balance"]),
    ("Late loans totalled 1,335, or $14,018,770.88, in July 2022.", ["late_count", "late_balance"]),
    # One measure, however it is worded (single-share control: "share of the pool balance").
    ("The share of the pool balance that was late increased by 0.2196 percentage points.", ["late_share"]),
    ("The late balance as a share of the pool rose.", ["late_share"]),
    ("The late share of the ending pool balance rose.", ["late_share"]),
    ("Late loans made up 5.9794% of the pool balance in July.", ["late_share"]),
    ("The late balance fell in July 2022.", ["late_balance"]),
    ("The late balance rose 3% in July 2022.", ["late_balance"]),
    ("The late balance of loans fell in July 2022.", ["late_balance"]),
    ("The amount owed on late loans fell in July 2022.", ["late_balance"]),
    ("Late loans owed $14,018,770.88 in June and July 2022.", ["late_balance"]),
    ("Loans 31 to 60 days late owed $8,500,588.72 in July.", ["late_balance"]),
    ("The late balance fell from $14,433,950.26 in June 2022 to $14,018,770.88 in July 2022.", ["late_balance"]),
    ("The late loan count fell in July 2022.", ["late_count"]),
    ("CarMax 2019-1 late loans rose to 1,335 in July 2022.", ["late_count"]),
    ("The pool balance ended July at $234,449,903.54.", ["pool_balance"]),
])
def test_named_measures(sentence, measures):
    from agent.check import named_measures
    assert named_measures(sentence) == measures


def test_no_claim_set_sentence_is_read_as_naming_two_measures():
    """Every sentence in the claim set names one measure, so none would be sent to manual review."""
    from agent.check import named_measures
    with open("validation/samples/claim_set.json") as f:
        claims = json.load(f)
    assert len(claims) == 60
    assert [c["text"] for c in claims if len(named_measures(c["text"])) > 1] == []


# Every word agent/rules.py maps to a measure, in a sentence the rules read as that measure.
RULE_PHRASES = {
    "late_count": ["The number of late loans fell in July 2022.", "The late loan count fell in July 2022.",
                   "How many loans were late fell in July 2022.", "Late loans fell in July 2022."],
    "late_balance": ["The late balance fell in July 2022.", "Late balances fell in July 2022.",
                     "Late dollars fell in July 2022.", "The late dollar figure fell in July 2022.",
                     "Late borrowers owe less in July 2022.", "The sum owed by late borrowers fell in July 2022.",
                     "The late amount fell in July 2022.", "Late loans fell to $14,018,770.88 in July 2022."],
    "late_share": ["The late share fell in July 2022.", "The late rate fell in July 2022.",
                   "The late part of the pool fell in July 2022.", "The late part of its pool fell in July 2022.",
                   "Late loans fell to 5.9794% in July 2022.", "The late percent fell in July 2022.",
                   "The late percentage fell in July 2022."],
}
# The rules.py patterns the phrases above cover. If a word is added there, this fails until a phrase is added.
RULE_PATTERNS = {
    "COUNT": r"\b(number of|count|how many|loans)\b",
    "BALANCE": r"\b(balances?|dollars?|owed?|amount)\b|\$",
    "SHARE": r"\b(share|rate)\b|\bof (?:the |its )?pool\b",
    "PERCENT": r"%|\bpercent\w*",
    "POOL": r"\bpool balance\b",
}


def test_named_measures_uses_the_rules_measure_words():
    from agent import rules
    assert {name: getattr(rules, name).pattern for name in RULE_PATTERNS} == RULE_PATTERNS, \
        "agent/rules.py measure words changed: add a phrase for each new word to RULE_PHRASES"


@pytest.mark.parametrize("measure, sentence", [(m, s) for m, ss in RULE_PHRASES.items() for s in ss])
def test_every_phrase_the_rules_map_to_a_measure_is_found_by_named_measures(measure, sentence):
    from agent import rules
    from agent.check import named_measures
    assert rules.read(sentence, CTX).measure == measure
    assert named_measures(sentence) == [measure]
