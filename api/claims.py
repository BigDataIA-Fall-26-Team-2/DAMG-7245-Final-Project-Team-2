"""POST /memo/check: advisory claim checks for memo text (#73, README 5.5 Diagram 6).

Each sentence goes through agent.check.check_claim against the dashboard's evidence snapshot. The
check only reports verdicts: it never reads or writes the memo store, and it cannot save, submit,
approve or reject a memo. A reviewer still approves memo claims (AGENTS.md rule 5).

Local demo mode (no Clerk configured, so require_session returns None) and a missing
ANTHROPIC_API_KEY both give a rules-only check that never calls the model.
"""
import os
from datetime import datetime
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from agent.check import check_claim, memo_context, split_sentences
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
            r = check_claim(sentence, ctx, store, model=model if live else None, log=log)
            claims.append(CheckedClaim(
                sentence=sentence, status=r.status, verdict=r.verdict.verdict, reason=r.verdict.reason,
                source=r.source, suggested_wording=r.suggested_wording, clarifying_question=r.clarifying_question,
                manual_review=r.manual_review, evidence_ids=_dashboard_ids(state.snapshot, r.verdict.evidence_ids)))
    finally:
        active_check.release()
    return ClaimReport(snapshot_id=state.snapshot.snapshot_id, checked_at=state.snapshot.checked_at,
                       context=Context(cik=ctx.cik, trust=ctx.trust, period=ctx.period),
                       mode="rules+model" if live else "rules_only", claims=claims, not_checked=skipped)
