"""Authenticated HTTP adapter for the existing guarded Ask the Data workflow."""
import logging
from dataclasses import asdict
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from agent.ask import AskResult, MAX_QUESTION_CHARS, MESSAGES, ask
from agent.model_client import AnthropicModel, CallLog

from .auth import require_session

router = APIRouter(tags=["Ask the Data"])
active_request = BoundedSemaphore(1)
log = logging.getLogger(__name__)


class Question(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)


class DashboardAnswer(AskResult):
    snapshot_id: str


@router.post("/ask", response_model=DashboardAnswer)
def ask_data(question: Question, request: Request, session=Depends(require_session)):
    if session is None:
        raise HTTPException(401, "Sign in to ask a data question")
    state = request.app.state
    if state.ask_store is None:
        return DashboardAnswer(status="limitation", reason="no_model", message=MESSAGES["no_model"],
                               snapshot_id=state.snapshot.snapshot_id)
    if not active_request.acquire(blocking=False):
        raise HTTPException(429, "Another data question is running. Try again shortly.")
    calls = CallLog()
    try:
        result = ask(question.question, state.ask_store, model=AnthropicModel, log=calls)
        return DashboardAnswer(**result.model_dump(), snapshot_id=state.snapshot.snapshot_id)
    finally:
        active_request.release()
        for call in calls.records:
            log.info("Ask the Data model usage %s", asdict(call))
