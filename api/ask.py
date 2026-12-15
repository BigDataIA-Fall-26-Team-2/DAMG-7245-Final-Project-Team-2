"""Authenticated HTTP adapter for the existing guarded Ask the Data workflow."""
from datetime import datetime
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from agent.ask import AskResult, MAX_QUESTION_CHARS, MESSAGES, ask
from agent.model_client import AnthropicModel, CallLog, LOG_PATH

from .auth import require_session

router = APIRouter(tags=["Ask the Data"])
active_request = BoundedSemaphore(1)


class Question(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)


class DashboardAnswer(AskResult):
    snapshot_id: str
    checked_at: datetime
    latest_period: str


@router.post("/ask", response_model=DashboardAnswer)
def ask_data(question: Question, request: Request, session=Depends(require_session)):
    if session is None:
        raise HTTPException(401, "Sign in to ask a data question")
    state = request.app.state
    timing = dict(snapshot_id=state.snapshot.snapshot_id, checked_at=state.snapshot.checked_at,
                  latest_period=max(p for t in state.trusts.values() for p in t.periods))
    if state.ask_store is None:
        return DashboardAnswer(status="limitation", reason="no_model", message=MESSAGES["no_model"],
                               **timing)
    if not active_request.acquire(blocking=False):
        raise HTTPException(429, "Another data question is running. Try again shortly.",
                            headers={"Retry-After": "1"})
    calls = CallLog(path=LOG_PATH)
    try:
        result = ask(question.question, state.ask_store, model=AnthropicModel, log=calls)
        return DashboardAnswer(**result.model_dump(), **timing)
    finally:
        active_request.release()
