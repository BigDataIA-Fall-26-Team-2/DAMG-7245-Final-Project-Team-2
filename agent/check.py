"""check_claim: one memo sentence -> structured claim -> Python verdict -> suggested wording
(README 5.5 Diagram 6, 5.6).

1. Rules first (agent/rules.py). A sentence they read never reaches the model.
2. Otherwise, if a model is configured, the claim agent (agent/loop.py): read-only tools, then a
   validated claim or a clarifying question. No model, or a loop that stops, means insufficient
   evidence, labelled for manual review.
3. A clarifying question ends the check until the analyst answers (no verdict is given).
4. verdict.decide() gives the verdict; wording.suggest() fills in fixed-template wording from
   verified values for an ambiguous or contradicted claim.
"""
from dataclasses import dataclass, field
from typing import Callable, Literal

from . import rules
from .evidence_store import EvidenceStore
from .loop import run_agent
from .model_client import DEFAULT_CLOCK, Budget, CallLog, Clock, ModelClient, ModelUnavailable
from .schemas import ClaimVerdict, MemoContext, StructuredClaim
from .verdict import decide
from .wording import suggest


@dataclass
class ClaimCheck:
    status: Literal["checked", "clarify"]
    verdict: ClaimVerdict
    claim: StructuredClaim | None = None
    source: Literal["rules", "llm", "none"] = "none"
    suggested_wording: str | None = None
    clarifying_question: str | None = None
    manual_review: bool = False        # the tool could not check it: a person must (README 5.6 "Approval")
    log: CallLog = field(default_factory=CallLog)
    model_stop: str | None = None      # why the model gave no claim or question: model_unavailable, model_error,
                                       # refusal, budget_*, invalid_answer (agent/loop.py stop reasons)


def _unchecked(reason: str, log: CallLog, model_stop: str | None = None) -> ClaimCheck:
    return ClaimCheck(status="checked", verdict=ClaimVerdict(verdict="insufficient_evidence", reason=reason),
                      manual_review=True, log=log, model_stop=model_stop)


def _checked(claim: StructuredClaim, source, ctx, store, log) -> ClaimCheck:
    v = decide(claim, ctx, store)
    return ClaimCheck(status="checked", verdict=v, claim=claim, source=source,
                      suggested_wording=suggest(claim, v, store),
                      manual_review=v.verdict == "insufficient_evidence", log=log)


def check_claim(sentence: str, ctx: MemoContext, store: EvidenceStore,
                model: ModelClient | Callable[[], ModelClient] | None = None,
                budget: Budget = Budget(), log: CallLog | None = None, clock: Clock = DEFAULT_CLOCK) -> ClaimCheck:
    """`model` may be a client, or a zero-argument factory such as AnthropicModel, which is then
    created only when the rules cannot read the sentence (so the SDK is never imported otherwise)."""
    log = log if log is not None else CallLog()
    claim = rules.read(sentence, ctx)
    if claim is not None:
        return _checked(claim, "rules", ctx, store, log)
    if model is None:
        return _unchecked("The rules could not read the sentence and no model is configured.", log)
    if isinstance(model, type) or not hasattr(model, "extract"):     # a class or factory: build it now
        try:
            model = model()
        except ModelUnavailable as e:
            return _unchecked(f"The rules could not read the sentence; model unavailable ({e}).", log,
                              "model_unavailable")
    result = run_agent(sentence, ctx, store, model, budget, log, clock)
    if result.clarifying_question:
        return ClaimCheck(status="clarify", clarifying_question=result.clarifying_question, source="llm", log=log,
                          verdict=ClaimVerdict(verdict="insufficient_evidence",
                                               reason="Waiting for the analyst to answer a clarifying question."))
    if result.claim is None:
        return _unchecked(f"The rules could not read the sentence; the claim agent stopped: {result.reason}.", log,
                          result.reason)
    return _checked(result.claim, "llm", ctx, store, log)
