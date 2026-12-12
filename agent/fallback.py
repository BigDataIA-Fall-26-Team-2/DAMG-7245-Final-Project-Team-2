"""Rules first, then the model fallback, then the Python verdict (README 5.5 Diagram 6, 5.6).

check_sentence() runs the rules. Only a sentence the rules cannot read goes to the model, which
returns a ModelClaim; code turns it into a StructuredClaim, and verdict.decide() gives the verdict
exactly as for a rules claim. When the model is unavailable, refuses, answers invalidly twice or
runs out of budget, the claim is insufficient evidence with the reason.

Within one claim's Budget: at most one retry after a temporary error (timeout, 429, 5xx,
connection) and one repair after an invalid answer, all counted toward the same 3 calls,
8,000 input / 1,000 output tokens and 30 seconds.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable

from pydantic import ValidationError

from . import prompts, rules
from .evidence_store import EvidenceStore
from .model_client import (DEFAULT_CLOCK, MIN_MAX_TOKENS, Budget, CallLog, CallRecord, Clock,
                           ModelClient, ModelError, ModelUnavailable, Reply, cost_usd)
from .prompts import ModelClaim
from .schemas import ClaimVerdict, MemoContext, StructuredClaim
from .verdict import decide

RULES_UNMAPPED = "rules_unmapped"


@dataclass
class FallbackResult:
    claim: StructuredClaim | None
    reason: str | None                 # why no claim came back; None on success
    calls: int


@dataclass
class CheckResult:
    claim: StructuredClaim | None
    verdict: ClaimVerdict
    source: str                        # "rules", "llm" or "none"
    log: CallLog = field(default_factory=CallLog)


def _to_claim(reply: Reply, sentence: str, ctx: MemoContext) -> tuple[StructuredClaim | None, str | None]:
    """The model's answer as a validated StructuredClaim, or the problem to send back for repair."""
    if reply.parsed is None:
        return None, ("the answer was cut off before it was complete" if reply.stop_reason == "max_tokens"
                      else "the answer was not valid JSON for the schema")
    fields = reply.parsed.model_dump()
    if fields["value"] is not None:
        try:
            fields["value"] = Decimal(fields["value"])
        except InvalidOperation:
            return None, "value must be a plain decimal number such as 1335 or 5.98"
    try:
        # The memo's trust gets the memo's CIK; another named trust is looked up in the evidence later.
        cik = ctx.cik if fields["trust"] in (ctx.trust, "") or rules.is_memo_trust(fields["trust"], ctx) else None
        claim = StructuredClaim(**fields, cik=cik, source="llm")
    except ValidationError as e:
        return None, "; ".join(f"{'.'.join(map(str, err['loc'])) or 'claim'}: {err['msg']}"
                               for err in e.errors(include_input=False, include_url=False))
    if not claim.quotes_appear_in(sentence):
        return None, "every quoted_words entry must be copied exactly from the sentence"
    return claim, None


def read_with_model(sentence: str, ctx: MemoContext, model: ModelClient, budget: Budget = Budget(),
                    log: CallLog | None = None, clock: Clock = DEFAULT_CLOCK) -> FallbackResult:
    log = log if log is not None else CallLog()
    start = clock()
    calls = used_in = used_out = 0
    retry = repair = False
    problem = None
    base = dict(task="claim_fallback", model=model.model, prompt_version=prompts.PROMPT_VERSION,
                input_sha256=hashlib.sha256(sentence.encode()).hexdigest(),
                context={"memo_cik": ctx.cik, "memo_period": ctx.period},
                fallback_reason=RULES_UNMAPPED)

    def record(**kw):
        log.add(CallRecord(timestamp=datetime.now(timezone.utc).isoformat(), **base, **kw))

    def stop(reason):
        record(event="stop", attempt=0, input_tokens=None, output_tokens=None, cost_usd=None,
               latency_ms=None, outcome=reason, retry=False, repair=False)
        return FallbackResult(claim=None, reason=reason, calls=calls)

    if len(sentence) > prompts.MAX_SENTENCE_CHARS:
        return stop("input_too_long")
    if "</memo_sentence>" in sentence:
        return stop("input_rejected")
    system = prompts.system_prompt(ctx)

    while True:
        if calls >= budget.max_calls:
            return stop("budget_calls")
        seconds_left = budget.seconds - (clock() - start)
        if seconds_left <= 0:
            return stop("budget_time")
        max_tokens = budget.max_output_tokens - used_out
        if max_tokens < MIN_MAX_TOKENS:
            return stop("budget_output")
        messages = [{"role": "user", "content": prompts.user_message(sentence, problem)}]
        try:
            needed = model.count_tokens(system, messages, ModelClaim)
        except ModelError:
            needed = len(system) + len(messages[0]["content"])   # counting failed: assume 1 token per char
        if used_in + needed > budget.max_input_tokens:
            return stop("budget_input")

        calls += 1
        t0 = clock()
        try:
            reply = model.extract(system, messages, ModelClaim, max_tokens=max_tokens, timeout=seconds_left)
        except ModelError as e:
            used_in += needed                                     # charged as if billed
            record(event="call", attempt=calls, input_tokens=None, output_tokens=None, cost_usd=None,
                   latency_ms=round((clock() - t0) * 1000), outcome=f"error:{e.kind}",
                   retry=retry, repair=repair)
            if e.retryable and not retry:
                retry = True
                continue
            return stop("model_error")

        # Usage missing (unparseable answer): charge the counted input and the full output allowance.
        in_tok = reply.input_tokens if reply.input_tokens is not None else needed
        out_tok = reply.output_tokens if reply.output_tokens is not None else max_tokens
        used_in, used_out = used_in + in_tok, used_out + out_tok
        claim, problem = (None, None) if reply.stop_reason == "refusal" else _to_claim(reply, sentence, ctx)
        outcome = ("refusal" if reply.stop_reason == "refusal" else "ok" if claim
                   else "truncated" if reply.stop_reason == "max_tokens" else "invalid")
        cost = cost_usd(model.model, reply.input_tokens, reply.output_tokens)
        record(event="call", attempt=calls, input_tokens=reply.input_tokens,
               output_tokens=reply.output_tokens, cost_usd=None if cost is None else str(cost),
               latency_ms=round((clock() - t0) * 1000), outcome=outcome, retry=retry, repair=repair)
        if outcome == "refusal":
            return stop("refusal")
        if claim:
            return FallbackResult(claim=claim, reason=None, calls=calls)
        if repair:
            return stop("invalid_answer")
        repair = True


def check_sentence(sentence: str, ctx: MemoContext, store: EvidenceStore,
                   model: ModelClient | Callable[[], ModelClient] | None = None,
                   budget: Budget = Budget(), log: CallLog | None = None,
                   clock: Clock = DEFAULT_CLOCK) -> CheckResult:
    """`model` may be a client, or a zero-argument factory such as AnthropicModel, which is then
    created only when the rules cannot read the sentence (so the SDK is never imported otherwise)."""
    log = log if log is not None else CallLog()
    claim = rules.read(sentence, ctx)
    if claim is not None:
        return CheckResult(claim, decide(claim, ctx, store), "rules", log)

    def insufficient(reason):
        return CheckResult(None, ClaimVerdict(verdict="insufficient_evidence", reason=reason), "none", log)

    if model is None:
        return insufficient("The rules could not read the sentence and no model is configured.")
    if isinstance(model, type) or not hasattr(model, "extract"):     # a class or factory: build it now
        try:
            model = model()
        except ModelUnavailable as e:
            return insufficient(f"The rules could not read the sentence; model unavailable ({e}).")
    result = read_with_model(sentence, ctx, model, budget, log, clock)
    if result.claim is None:
        return insufficient(f"The rules could not read the sentence; the model fallback stopped: {result.reason}.")
    return CheckResult(result.claim, decide(result.claim, ctx, store), "llm", log)
