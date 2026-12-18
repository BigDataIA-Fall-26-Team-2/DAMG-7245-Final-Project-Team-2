"""Authenticated HTTP adapter for the existing guarded Ask the Data workflow, with saved chats."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from threading import BoundedSemaphore

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from agent.sql_guard import DIALECT
from agent.ask import AskResult, MAX_QUESTION_CHARS, MESSAGES, ask
from agent.check import memo_context
from agent.model_client import AnthropicModel, CallLog, LOG_PATH

from . import ask_chats
from .auth import require_session
from .dashboard import snapshot_evidence
from .claims import LABELS, NAMES, STATUS_WORDS, amount, month

router = APIRouter(tags=["Ask the Data"])
active_request = BoundedSemaphore(1)


class Question(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    chat_id: str | None = Field(default=None, max_length=64)   # a follow-up in this saved chat


class DashboardAnswer(AskResult):
    snapshot_id: str
    checked_at: datetime
    latest_period: str
    answer_line: str | None = None      # one plain sentence for a single-value answer, written by code (#80)


class ChatAnswer(DashboardAnswer):
    chat_id: str | None = None          # the saved chat this question now belongs to


class ChatSummary(BaseModel):
    id: str
    title: str
    updated_at: str
    questions: int


class ChatTurn(BaseModel):
    question: str
    answer: dict
    asked_at: str


class Chat(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    turns: list[ChatTurn]


def signed_in(session=Depends(require_session)):
    if session is None:
        raise HTTPException(401, "Sign in to ask a data question")
    return session


def short_name(record) -> str:
    """"CarMax Auto Owner Trust 2019-1" -> "CarMax 2019-1", as on the Credit memo page."""
    try:
        return memo_context(record.cik, record.trust, record.report_month).trust
    except ValueError:
        return record.trust or record.cik


def trust_definitions(records, evidence_ids: list[str]) -> list[dict[str, str]]:
    """One definition per trust and measure behind the answer (#80). The agent's definitions list every
    trust's text for a measure, because the definitions view has one row per trust's wording; the
    evidence IDs say which trusts the answer is actually about."""
    out = {}
    for key in evidence_ids:
        r = records.get(key)
        if r is not None:
            out.setdefault((r.cik, r.measure), {
                "cik": r.cik, "trust": short_name(r), "measure": r.measure, "label": LABELS.get(r.measure, r.measure),
                "unit": r.unit, "definition": r.definition, "formula": r.formula, "rules_version": r.rules_version})
    return list(out.values())


def _direct_value_index(result: AskResult) -> int | None:
    # Only summarize a direct projection. An aggregate or unrelated column can
    # be named "value" and equal the filing amount by coincidence.
    if not result.sql or result.truncated:
        return None
    try:
        query = sqlglot.parse_one(result.sql, read=DIALECT)
    except SqlglotError:
        return None
    if not isinstance(query, exp.Select) or query.args.get("joins") or query.args.get("group"):
        return None
    source = query.args.get("from_")
    if not source or not isinstance(source.this, exp.Table) or source.this.name.lower() != "verified_measures":
        return None
    fields = [item.unalias() for item in query.expressions]
    if not all(isinstance(field, exp.Column) and not field.is_star for field in fields):
        return None
    names = [field.name.lower() for field in fields]
    row = result.rows[0]
    if (names.count("value") != 1 or names != [name.lower() for name in result.columns]
            or len(row) != len(names)):
        return None
    return names.index("value")


def answer_line(result: AskResult, records) -> str | None:
    """"CarMax 2019-1: late share was 5.9794% in July 2022. Reconciled." Only for one row backed by one
    evidence record whose value the row shows, so the sentence states exactly what the table shows."""
    if result.status != "answered" or len(result.rows) != 1 or len(result.evidence_ids) != 1:
        return None
    r = records.get(result.evidence_ids[0])
    if r is None or r.reported_value is None:
        return None

    index = _direct_value_index(result)
    if index is None:
        return None
    try:
        if Decimal(str(result.rows[0][index])) != r.reported_value:
            return None
    except InvalidOperation:
        return None
    status = "Reconciled" if r.status == "reconciled" else STATUS_WORDS.get(r.status, r.status).capitalize()
    return (f"{short_name(r)}: {NAMES.get(r.measure, r.measure)} was {amount(r.reported_value, r.unit)} "
            f"in {month(r.report_month)}. {status}.")


def cited_evidence(snapshot, answer) -> list[tuple[str, str]]:
    """The dashboard records a saved answer links to, and the inputs their drawer reads (a late share
    reads its late balance), as (evidence id, record JSON). A saved chat keeps them, as memos do, so its
    links still open the original numbers after the next publication replaces this snapshot."""
    if answer.status != "answered":
        return []
    keys = [f"{snapshot.snapshot_id}:{re.sub(r':late_share$', ':late_share_report_basis_pct', key)}"
            for key in answer.evidence_ids]
    kept = {}
    while keys:
        key = keys.pop()
        if key in kept:
            continue
        record = snapshot_evidence(snapshot, key)
        if record is None:
            continue
        kept[key] = record.model_dump_json()
        keys.extend(record.input_evidence_ids)
    return list(kept.items())


@router.post("/ask", response_model=ChatAnswer)
def ask_data(question: Question, request: Request, session=Depends(signed_in)):
    owner = session.get("user_id")
    earlier = []
    if question.chat_id is not None:
        if owner is None:
            raise HTTPException(404, "Chat not found")
        earlier = ask_chats.history(owner, question.chat_id)       # 404 if not theirs, 409 if full
    state = request.app.state
    snapshot = state.snapshot          # one publication for the whole answer, even if a refresh lands meanwhile
    timing = dict(snapshot_id=snapshot.snapshot_id, checked_at=snapshot.checked_at,
                  latest_period=max(p for t in state.trusts.values() for p in t.periods))
    if state.ask_store is None:
        answer = DashboardAnswer(status="limitation", reason="no_model", message=MESSAGES["no_model"], **timing)
    else:
        if not active_request.acquire(blocking=False):
            raise HTTPException(429, "Another data question is running. Try again shortly.",
                                headers={"Retry-After": "1"})
        calls = CallLog(path=LOG_PATH)
        try:
            result = ask(question.question, state.ask_store, model=AnthropicModel, log=calls, history=earlier)
            records = snapshot.records
            fields = result.model_dump()
            if result.evidence_ids:
                fields["definitions"] = trust_definitions(records, result.evidence_ids) or result.definitions
            answer = DashboardAnswer(**fields, **timing, answer_line=answer_line(result, records))
        finally:
            active_request.release()
    chat_id = None
    if owner is not None:
        chat_id = ask_chats.save(owner, question.chat_id, question.question, answer.model_dump(mode="json"),
                                 evidence=cited_evidence(snapshot, answer))
    return ChatAnswer(**answer.model_dump(), chat_id=chat_id)


@router.get("/ask/chats", response_model=list[ChatSummary])
def list_chats(session=Depends(signed_in)):
    return ask_chats.list_chats(session["user_id"]) if session.get("user_id") else []


@router.get("/ask/chats/{chat_id}", response_model=Chat)
def get_chat(chat_id: str, session=Depends(signed_in)):
    if not session.get("user_id"):
        raise HTTPException(404, "Chat not found")
    return ask_chats.get_chat(session["user_id"], chat_id)


@router.delete("/ask/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str, session=Depends(signed_in)):
    if not session.get("user_id"):
        raise HTTPException(404, "Chat not found")
    ask_chats.delete_chat(session["user_id"], chat_id)
    return Response(status_code=204)
