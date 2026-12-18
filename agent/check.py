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
import re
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


# ---------- whole memos (#73): sentences and the memo's trust context ----------

# A sentence ends at . ! or ? (plus any closing quote or bracket) followed by space and a letter,
# digit, $ or opening quote; a lowercase start counts too (PR #78 review). "5.7598%" and "2019-1"
# never split: no space follows the dot.
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*(?=\s+[\"'(\[]?[A-Za-z0-9$])")
# Never end a sentence: "U.S.", "e.g.", "Dr.", "Inc." ...
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.){2,}|\b(?:Mr|Ms|Mrs|Dr|Inc|Co|Corp|Ltd|No|vs|approx))\.?$")
# End a sentence only when a capital letter follows: "rose in Jan. and fell" and "fees, etc. and more"
# stay whole, "rose in Jan. The balance fell." is two sentences.
_SOFT_ABBREVIATION = re.compile(r"\b(?:etc|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.$")
_SERIES = re.compile(r"\b\d{4}-\d+\b")


def split_sentences(text: str) -> list[str]:
    """Memo text -> its sentences, in order. Lines are split first (a bullet or a line break ends a
    sentence); a leading bullet mark is dropped. Abbreviations such as "U.S." or "Inc." do not end one,
    and "etc." or a month such as "Jan." ends one only before a capital letter."""
    sentences = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        start = 0
        for m in _SENTENCE_END.finditer(line):
            if m.group(0)[0] == ".":
                before, after = line[start:m.start() + 1], line[m.end():].lstrip()
                if _ABBREVIATION.search(before) or (_SOFT_ABBREVIATION.search(before) and not after[:1].isupper()):
                    continue
            sentences.append(line[start:m.end()].strip())
            start = m.end()
        if line[start:].strip():
            sentences.append(line[start:].strip())
    return sentences


# Measures a sentence names (PR #78 review). check_claim reads one measure per sentence, so a sentence
# naming two ("the late loan count and late balance both fell") must not get a verdict for one of them.
# "share of the pool balance" and "balance as a share of the pool" name only the share.
_SHARE_OF_BALANCE = re.compile(r"\b(?:share|percent(?:age)?|portion|proportion)\s+of\s+(?:the\s+)?(?:\w+\s+){0,2}balances?\b"
                               r"|\bbalances?\s+as\s+an?\s+(?:share|percent(?:age)?|portion|proportion)\b", re.I)
_NAMED_MEASURES = {
    "late_count": re.compile(r"\bnumber of\b|\bcounts?\b|\bhow many\b", re.I),
    "late_balance": re.compile(r"(?<!pool )\bbalances?\b", re.I),
    "late_share": re.compile(r"\bshare\b|\brate\b", re.I),
    "pool_balance": re.compile(r"\bpool balances?\b", re.I),
}


def named_measures(sentence: str) -> list[str]:
    """The measures a sentence names, in a fixed order. Used to send a sentence naming two or more to
    manual review; check_claim itself (and so the evaluation) does not use it."""
    text = _SHARE_OF_BALANCE.sub(" share ", sentence)
    return [measure for measure, pattern in _NAMED_MEASURES.items() if pattern.search(text)]


def memo_context(cik: str, full_name: str, period: str) -> MemoContext:
    """The memo's trust from its full SEC name: "CarMax Auto Owner Trust 2019-1" -> lender "CarMax",
    short name "CarMax 2019-1" (the form memos and agent/rules.py use)."""
    lender = full_name.split()[0]
    series = _SERIES.search(full_name)
    if not series:
        raise ValueError(f"no series such as 2019-1 in the trust name {full_name!r}")
    return MemoContext(cik=cik, trust=f"{lender} {series.group(0)}", lender=lender, period=period)
