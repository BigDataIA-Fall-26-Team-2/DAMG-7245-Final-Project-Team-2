"""POST /memo/check: advisory claim checks for memo text (#73, README 5.5 Diagram 6).

Each sentence goes through agent.check.check_claim against the dashboard's evidence snapshot. The
check only reports verdicts: it never reads or writes the memo store, and it cannot save, submit,
approve or reject a memo. A reviewer still approves memo claims (AGENTS.md rule 5).

Local demo mode (no Clerk configured, so require_session returns None) and a missing
ANTHROPIC_API_KEY both give a rules-only check that never calls the model.
"""
import os
import re
from datetime import datetime
from decimal import Decimal
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from agent.check import check_claim, memo_context, named_measures, split_sentences
from agent.evidence_store import EvidenceStore
from agent.model_client import AnthropicModel, CallLog, LOG_PATH, ModelUnavailable

from .auth import require_session
from .dashboard import dashboard_id

MAX_CHARS = 5000
MAX_SENTENCES = 30
MAX_MODEL_SENTENCES = 3            # per check; each one keeps the per-claim Budget (3 calls, 8k/1k tokens, 30 s)
MODEL_LIMIT = "model limit reached for this check"

router = APIRouter(prefix="/memo", tags=["Credit memo"])
active_check = BoundedSemaphore(1)


class MemoText(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=MAX_CHARS)
    cik: str = Field(pattern=r"^[0-9]{1,10}$")
    period: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class Context(BaseModel):
    cik: str
    trust: str
    period: str


class CheckedClaim(BaseModel):
    sentence: str
    status: Literal["checked", "clarify"]
    verdict: str
    reason: str
    source: Literal["rules", "llm", "none"]
    suggested_wording: str | None
    clarifying_question: str | None
    manual_review: bool
    evidence_ids: list[str] = Field(description="Dashboard evidence IDs, openable with GET /dashboard/evidence/{id}.")


class ClaimReport(BaseModel):
    snapshot_id: str
    checked_at: datetime
    context: Context
    mode: Literal["rules+model", "rules_only"]
    claims: list[CheckedClaim]
    not_checked: int = Field(description="Sentences sent to manual review because the per-check model limit was reached.")


def _store(state) -> EvidenceStore:
    if getattr(state, "claim_store_id", None) != state.snapshot.snapshot_id:
        state.claim_store = EvidenceStore(list(state.snapshot.records.values()))
        state.claim_store_id = state.snapshot.snapshot_id
    return state.claim_store


def _dashboard_ids(snapshot, ids: list[str]) -> list[str]:
    """Agent evidence IDs (cik:month:measure) -> the dashboard's IDs, as api/dashboard.project names them."""
    records = [snapshot.records[i] for i in ids if i in snapshot.records]
    return [dashboard_id(snapshot, r, "late_share_report_basis_pct" if r.measure == "late_share" else r.measure)
            for r in records]


# ---------- readable reasons: the checker's reason text, reworded for an analyst ----------
# Only the wording changes; agent/verdict.py decides the verdict and its evidence as before.

LABELS = {"late_count": "Loans over 30 days late", "late_balance": "Balance over 30 days late",
          "late_share": "Late share · report basis"}                      # the dashboard's labels (evidence.js)
NAMES = {"late_count": "number of late loans", "late_balance": "late balance", "late_share": "late share"}
UNIT_WORDS = {"percent": "percent", "points": "percentage points", "USD": "dollars", "loans": "loans"}
STATUS_WORDS = {"not_reconciled": "does not reconcile", "held": "is held", "unverified_inputs": "has unverified inputs",
                "no_comparable_evidence": "has no comparable evidence", "reported": "is reported only"}
DIRECTIONS = {"up": "went up", "down": "went down", "flat": "stayed the same"}
STOPS = {"model_error": "the model could not be reached", "refusal": "the model declined to answer",
         "invalid_answer": "the model gave no valid answer", "input_too_long": "the sentence is too long for the model",
         "input_rejected": "the model rejected the input"}
CHECKABLE = "It can check: {}, {} and {}.".format(*LABELS.values())
_M = r"(late_count|late_balance|late_share)"
_EVIDENCE_LINES = re.compile(_M + r" \d{4}-\d{2}: ")
_REPORTED = re.compile(_M + r" (\d{4}-\d{2}): (\S+) (\w+) is the filing's own number \(line (.*?)\), "
                       r"not verified against the loan file; not used for a verdict\.")
_UNVERIFIED = re.compile(_M + r" for (\d{4}-\d{2}) is (\w+) \(\w+\): (.*?)\.? Not used for a verdict\.")
_NO_EVIDENCE = re.compile(r"No " + _M + r" evidence for (.+) in (\d{4}-\d{2})\.")
_UNIT_RULE = re.compile(r"A (level|change) of (\w+) is in ([\w/]+), not (\w+)\.")
_WENT = re.compile(r"The " + _M + r" went (up|down|flat)")
_STOPPED = re.compile(r"the claim agent stopped: (\w+)\.")


def month(period: str) -> str:
    return datetime.strptime(period, "%Y-%m").strftime("%B %Y")


def amount(value, unit: str) -> str:
    value = Decimal(value)
    return f"${value:,.2f}" if unit == "USD" else f"{value:.4f}%" if unit == "percent" else f"{value:,.0f}"


def filing_line(lines: list[str]) -> str:
    if all(re.fullmatch(r"[0-9]+[a-z]?", line) for line in lines):
        return "filing line" + ("s " if len(lines) > 1 else " ") + " and ".join(lines)
    return "filing: " + "; ".join(lines)


def evidence_text(ids: list[str], records) -> str:
    """One sentence per measure: "Balance over 30 days late: $1 in June 2022 → $2 in July 2022. Both
    reconciled (filing line 74e)." Values are the filing's own numbers, as the verdict used them."""
    groups = {}
    for key in ids:
        if key in records:
            groups.setdefault(records[key].measure, []).append(records[key])
    out = []
    for measure, rows in groups.items():
        values = " → ".join(f"{amount(r.reported_value, r.unit)} in {month(r.report_month)}" for r in rows)
        lines = list(dict.fromkeys(r.report_line for r in rows if r.report_line))
        word = " ".join(STATUS_WORDS.get(s, s.replace("_", " ")) if s != "reconciled" else s
                        for s in dict.fromkeys(r.status for r in rows))
        status = ({1: "", 2: "Both "}.get(len(rows), "All ") + word).strip()
        status = status[0].upper() + status[1:]
        out.append(f"{LABELS.get(measure, measure)}: {values}. {status}" + (f" ({filing_line(lines)})." if lines else "."))
    return " ".join(out)


def _reword(text: str) -> str:
    text = _REPORTED.sub(lambda m: f"{LABELS[m[1]]}: {amount(m[3], m[4])} in {month(m[2])} is the filing's own number "
                                   f"({filing_line([m[5]])}), not yet verified against the loan file, so it is not "
                                   "used for a verdict.", text)
    text = _UNVERIFIED.sub(lambda m: f"{LABELS[m[1]]} for {month(m[2])} {STATUS_WORDS.get(m[3], m[3])} ({m[4]}), "
                                     "so it is not used for a verdict.", text)
    text = _NO_EVIDENCE.sub(lambda m: f"No {LABELS[m[1]]} evidence for {m[2]} in {month(m[3])}.", text)
    text = _UNIT_RULE.sub(lambda m: f"A {m[1]} of the {NAMES.get(m[2], m[2])} is measured in "
                                    f"{' or '.join(UNIT_WORDS.get(u, u) for u in m[3].split('/'))}, "
                                    f"not {UNIT_WORDS.get(m[4], m[4])}.", text)
    text = _WENT.sub(lambda m: f"The {NAMES[m[1]]} {DIRECTIONS[m[2]]}", text)
    text = _STOPPED.sub(lambda m: f"the claim agent stopped ({STOPS.get(m[1], 'it reached its cost or time limit')}).", text)
    text = text.replace("The sentence does not use an approved measure.",
                        "The sentence does not use a measure the checker can verify. " + CHECKABLE)
    return re.sub(_M, lambda m: NAMES[m[1]], text).strip()


def several_measures(sentence: str, measures: list[str]) -> CheckedClaim:
    """A sentence naming more than one measure gets no verdict: one measure's evidence cannot support
    the whole sentence (PR #78 review). The writer is asked to split it; the model is not called."""
    names = [LABELS.get(m, "Ending pool balance") for m in measures]
    listed = ", ".join(names[:-1]) + " and " + names[-1]
    return CheckedClaim(sentence=sentence, status="checked", verdict="insufficient_evidence", source="none",
                        reason=f"This sentence makes claims about more than one measure ({listed}). Split it into "
                               "one sentence per measure so each can be checked.",
                        suggested_wording=None, clarifying_question=None, manual_review=True, evidence_ids=[])


def readable_reason(reason: str, evidence_ids: list[str], records) -> str:
    """The verdict's reason with plain measure names, months, dollars and percents. When the verdict
    lists its verified evidence (cik:month:measure lines), that part is rebuilt from the records."""
    lines = _EVIDENCE_LINES.search(reason)
    if lines and not _REPORTED.match(reason, lines.start()):
        note = _reword(reason[:lines.start()])
        return (note + " " + evidence_text(evidence_ids, records)).strip()
    return _reword(reason)


@router.post("/check", response_model=ClaimReport)
def check_memo(body: MemoText, request: Request, session=Depends(require_session)):
    if session is not None and session["role"] not in ("analyst", "reviewer"):
        raise HTTPException(403, "Only analysts and reviewers can check memo claims")
    state = request.app.state
    trust = state.trusts.get(body.cik)
    if trust is None:
        raise HTTPException(404, "Unknown trust")
    if body.period not in trust.periods:
        raise HTTPException(404, "No evidence for that reporting period")
    sentences = split_sentences(body.text)
    if len(sentences) > MAX_SENTENCES:
        raise HTTPException(422, f"Check at most {MAX_SENTENCES} sentences at a time; this memo has {len(sentences)}.")
    ctx = memo_context(body.cik, trust.name, body.period)
    live = session is not None and bool(os.getenv("ANTHROPIC_API_KEY"))
    if not active_check.acquire(blocking=False):
        raise HTTPException(429, "Another claim check is running. Try again shortly.", headers={"Retry-After": "1"})
    try:
        store, log, used, skipped = _store(state), CallLog(path=LOG_PATH), 0, 0

        def model():                   # built only for a sentence the rules cannot read
            nonlocal used, skipped
            if used >= MAX_MODEL_SENTENCES:
                skipped += 1
                raise ModelUnavailable(MODEL_LIMIT)
            used += 1
            return AnthropicModel()

        claims = []
        for sentence in sentences:
            measures = named_measures(sentence)
            if len(measures) > 1:
                claims.append(several_measures(sentence, measures))
                continue
            r = check_claim(sentence, ctx, store, model=model if live else None, log=log)
            claims.append(CheckedClaim(
                sentence=sentence, status=r.status, verdict=r.verdict.verdict,
                reason=readable_reason(r.verdict.reason, r.verdict.evidence_ids, state.snapshot.records),
                source=r.source, suggested_wording=r.suggested_wording, clarifying_question=r.clarifying_question,
                manual_review=r.manual_review, evidence_ids=_dashboard_ids(state.snapshot, r.verdict.evidence_ids)))
    finally:
        active_check.release()
    return ClaimReport(snapshot_id=state.snapshot.snapshot_id, checked_at=state.snapshot.checked_at,
                       context=Context(cik=ctx.cik, trust=ctx.trust, period=ctx.period),
                       mode="rules+model" if live else "rules_only", claims=claims, not_checked=skipped)
