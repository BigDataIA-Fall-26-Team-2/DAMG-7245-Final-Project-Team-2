"""The claim agent: a plain Python tool-calling loop (README 5.5 "Agentic workflow", 5.6).

The model returns one AgentStep per turn. For "tools", Python runs the read-only tools and sends the
results back as data; for "answer", Python checks the claim; for "clarify", the loop ends with the
question. The loop never decides a verdict: check.py passes the claim to verdict.decide().

Limits per claim (Budget): 3 model calls, 4 tool calls, 8,000 input / 1,000 output tokens, 30 s,
counting every retry and repair. One retry after a temporary error, one repair after an invalid
step. A step asking for more tools than are left is not run: the claim stops (budget_tools).

A claim is accepted only if it is a valid StructuredClaim, its quoted words appear in the sentence,
and its value is a number the sentence itself states (never one copied from a tool result).
"""
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from . import prompts, rules, tools
from .evidence_store import EvidenceStore
from .model_client import (DEFAULT_CLOCK, MIN_MAX_TOKENS, Budget, CallLog, CallRecord, Clock, ModelClient,
                           ModelError, cost_usd)
from .prompts import AgentStep, ModelClaim
from .schemas import MemoContext, StructuredClaim

RULES_UNMAPPED = "rules_unmapped"
MAX_QUESTION_CHARS = 300
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


@dataclass
class AgentResult:
    claim: StructuredClaim | None = None
    clarifying_question: str | None = None
    reason: str | None = None          # why the loop stopped without a claim or question
    calls: int = 0
    tool_calls: int = 0


def check_model_claim(mc: ModelClaim | None, sentence: str, ctx: MemoContext) -> tuple[StructuredClaim | None, str | None]:
    """The model's claim as a validated StructuredClaim, or the problem to send back for repair."""
    if mc is None:
        return None, "an answer step needs the claim field"
    fields = mc.model_dump()
    other_days = rules.unapproved_days(sentence)
    if other_days and fields["measure"] is not None:
        return None, (f"'{other_days.group(0)}' is not the approved late definition (more than 30 days past "
                      "due); use measure null")
    if fields["value"] is not None:
        try:
            fields["value"] = Decimal(fields["value"])
        except InvalidOperation:
            return None, "value must be a plain decimal number such as 1335 or 5.98"
        if not any(fields["value"] == n for n in rules.sentence_numbers(sentence)):
            return None, "value must be a number the sentence itself states, never one from a tool result"
    # The memo's trust gets the memo's CIK; another named trust is looked up in the evidence later.
    cik = ctx.cik if fields["trust"] in (ctx.trust, "") or rules.is_memo_trust(fields["trust"], ctx) else None
    try:
        claim = StructuredClaim(**fields, cik=cik, source="llm")
    except ValidationError as e:
        return None, "; ".join(f"{'.'.join(map(str, err['loc'])) or 'claim'}: {err['msg']}"
                               for err in e.errors(include_input=False, include_url=False))
    if not claim.quotes_appear_in(sentence):
        return None, "every quoted_words entry must be copied exactly from the sentence"
    return claim, None


def check_question(q: str | None) -> tuple[str | None, str | None]:
    q = (q or "").strip()
    if not q or len(q) > MAX_QUESTION_CHARS:
        return None, f"a clarify step needs one clarifying_question of at most {MAX_QUESTION_CHARS} characters"
    if re.search(r"\d", YEAR.sub("", q)):
        return None, "a clarifying question must not contain numbers (a year is allowed)"
    return q, None


def run_agent(sentence: str, ctx: MemoContext, store: EvidenceStore, model: ModelClient,
              budget: Budget = Budget(), log: CallLog | None = None, clock: Clock = DEFAULT_CLOCK) -> AgentResult:
    log = log if log is not None else CallLog()
    state = AgentResult()
    base = dict(task="claim_fallback", model=model.model, prompt_version=prompts.PROMPT_VERSION,
                input_sha256=hashlib.sha256(sentence.encode()).hexdigest(),
                context={"memo_cik": ctx.cik, "memo_period": ctx.period}, fallback_reason=RULES_UNMAPPED)

    def record(**kw):
        log.add(CallRecord(timestamp=datetime.now(timezone.utc).isoformat(), **base, **kw))

    def stop(reason):
        record(event="stop", attempt=0, input_tokens=None, output_tokens=None, cost_usd=None,
               latency_ms=None, outcome=reason, retry=False, repair=False)
        state.reason = reason
        return state

    if len(sentence) > prompts.MAX_SENTENCE_CHARS:
        return stop("input_too_long")
    if "</memo_sentence>" in sentence:
        return stop("input_rejected")

    system = prompts.system_prompt(ctx, budget.max_tool_calls)
    messages = [{"role": "user", "content": prompts.user_message(sentence)}]
    start = clock()
    used_in = used_out = 0
    retry = repair = False

    while True:
        if state.calls >= budget.max_calls:
            return stop("budget_calls")
        seconds_left = budget.seconds - (clock() - start)
        if seconds_left <= 0:
            return stop("budget_time")
        max_tokens = budget.max_output_tokens - used_out
        if max_tokens < MIN_MAX_TOKENS:
            return stop("budget_output")
        try:
            needed = model.count_tokens(system, messages, AgentStep)
        except ModelError:
            needed = len(system) + sum(len(m["content"]) for m in messages)   # counting failed: 1 token per char
        seconds_left = budget.seconds - (clock() - start)
        if seconds_left <= 0:
            return stop("budget_time")
        if used_in + needed > budget.max_input_tokens:
            return stop("budget_input")

        state.calls += 1
        t0 = clock()
        try:
            reply = model.extract(system, messages, AgentStep, max_tokens=max_tokens, timeout=seconds_left)
        except ModelError as e:
            used_in += needed                                           # charged as if billed
            record(event="call", attempt=state.calls, input_tokens=None, output_tokens=None, cost_usd=None,
                   latency_ms=round((clock() - t0) * 1000), outcome=f"error:{e.kind}", retry=retry, repair=repair)
            if e.retryable and not retry:
                retry = True
                continue
            return stop("model_error")

        latency = round((clock() - t0) * 1000)
        # Usage missing (unparseable answer): charge the counted input and the full output allowance.
        used_in += reply.input_tokens if reply.input_tokens is not None else needed
        used_out += reply.output_tokens if reply.output_tokens is not None else max_tokens
        cost = cost_usd(model.model, reply.input_tokens, reply.output_tokens)
        step = reply.parsed

        def log_call(outcome, names=()):
            record(event="call", attempt=state.calls, input_tokens=reply.input_tokens,
                   output_tokens=reply.output_tokens, cost_usd=None if cost is None else str(cost),
                   latency_ms=latency, outcome=outcome, retry=retry, repair=repair, tools=list(names))

        if reply.stop_reason == "refusal":
            log_call("refusal")
            return stop("refusal")

        problem = None
        if step is None:
            problem = ("the step was cut off before it was complete" if reply.stop_reason == "max_tokens"
                       else "the step was not valid JSON for the schema")
            log_call("truncated" if reply.stop_reason == "max_tokens" else "invalid")
        elif step.action == "tools":
            names = [c.tool for c in step.tool_calls]
            if not names:
                problem = "a tools step needs at least one tool call"
                log_call("invalid")
            elif state.tool_calls + len(names) > budget.max_tool_calls:
                log_call("too_many_tools", names)
                return stop("budget_tools")
            else:
                results = [tools.run(c, store) for c in step.tool_calls]
                state.tool_calls += len(names)
                log_call("tools", names)
                messages += [{"role": "assistant", "content": step.model_dump_json()},
                             {"role": "user", "content": prompts.tool_results_message(results)}]
                continue
        elif step.action == "clarify":
            q, problem = check_question(step.clarifying_question)
            if q:
                log_call("clarify")
                state.clarifying_question = q
                return state
            log_call("invalid")
        else:
            claim, problem = check_model_claim(step.claim, sentence, ctx)
            if claim:
                log_call("ok")
                state.claim = claim
                return state
            log_call("invalid")

        if repair:
            return stop("invalid_answer")
        repair = True
        messages += [{"role": "assistant", "content": step.model_dump_json() if step else "(no readable step)"},
                     {"role": "user", "content": prompts.rejection_message(problem)}]
