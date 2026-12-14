"""Persist the shared credit memo and enforce review transitions."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .auth import require_session
from .word_export import render_memo

EMPTY = {"title": "", "text": "", "citations": [], "status": "draft", "revision": 0, "version": 0, "history": []}


class MemoAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["save", "submit", "return", "approve"]
    version: int = Field(ge=0)
    title: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=20000)
    citation_ids: list[str] = Field(default_factory=list, max_length=30)
    note: str = Field(default="", max_length=2000)


def signed_in(session=Depends(require_session)):
    if session is None:
        raise HTTPException(401, "Sign in required")
    return session


def connect():
    path = Path(os.getenv("RTL_MEMO_DB", "data/state/credit-memo.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS credit_memo (id INTEGER PRIMARY KEY CHECK (id = 1), snapshot TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS memo_evidence (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
    return db


def load(db):
    row = db.execute("SELECT snapshot FROM credit_memo WHERE id = 1").fetchone()
    return json.loads(row[0]) if row else EMPTY.copy()


def read_archived(db, key):
    row = db.execute("SELECT snapshot FROM memo_evidence WHERE id = ?", (key,)).fetchone()
    return json.loads(row[0]) if row is not None else None


def archived_evidence(key):
    if not Path(os.getenv("RTL_MEMO_DB", "data/state/credit-memo.sqlite3")).is_file():
        return None
    with closing(connect()) as db:
        return read_archived(db, key)


def memo_router():
    from .dashboard import DashboardEvidence, active_evidence

    def find(db, request, key):
        saved = read_archived(db, key)
        return DashboardEvidence.model_validate(saved) if saved is not None else active_evidence(request, key)

    def pin(db, request, record):
        for item in [record, *(find(db, request, key) for key in record.input_evidence_ids)]:
            if item is None:
                raise HTTPException(422, "A cited measure is missing a calculation input")
            db.execute("INSERT OR IGNORE INTO memo_evidence VALUES (?, ?)",
                       (item.evidence_id, item.model_dump_json()))

    router = APIRouter(prefix="/memo", tags=["Credit memo"])

    @router.get("")
    def read_memo(_session=Depends(signed_in)):
        with closing(connect()) as db:
            return load(db)

    def export_citations(db, request, citations):
        resolved = []
        for citation in citations:
            record = find(db, request, citation["id"])
            if record is None:
                raise HTTPException(409, "Cited evidence is unavailable. Load its snapshot to export this revision")
            details = record.model_dump(mode="json")
            resolved.append({**citation, **{key: details[key] for key in
                            ("trust_id", "reported_value", "denominator", "sources", "reason")}})
        return resolved

    @router.get("/export", response_class=Response)
    def export_memo(version: int, request: Request, _session=Depends(signed_in)):
        with closing(connect()) as db:
            memo = load(db)
        if memo["status"] != "approved" or memo["version"] != version:
            raise HTTPException(409, "Only the current approved revision can be exported. Reload the memo")
        approved = memo["history"][-1]
        if approved["status"] != "approved" or approved["revision"] != memo["revision"]:
            raise HTTPException(409, "The approval record does not match the current memo")
        if not approved["citations"] or "sources" not in approved["citations"][0]:
            with closing(connect()) as db:
                approved = {**approved, "citations": export_citations(db, request, approved["citations"])}
        return Response(
            render_memo(approved),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="credit-memo-r{approved["revision"]}.docx"',
                     "Cache-Control": "private, no-store"},
        )

    @router.post("")
    def update_memo(change: MemoAction, request: Request, session=Depends(signed_in)):
        drafting = change.action in ("save", "submit")
        if session["role"] != ("analyst" if drafting else "reviewer"):
            raise HTTPException(403, "This role cannot perform that memo action")

        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            memo = load(db)
            if change.version != memo["version"]:
                raise HTTPException(409, "The memo changed. Reload it before trying again")

            if drafting:
                citations = []
                for citation_id in dict.fromkeys(change.citation_ids):
                    record = find(db, request, citation_id)
                    if record is None:
                        raise HTTPException(422, "A citation does not match published evidence")
                    pin(db, request, record)
                    citations.append({"id": citation_id, "measure": record.measure, "period": record.period,
                                      "value": (str(record.calculated_value) if record.calculated_value is not None else None), "unit": record.unit, "status": record.status})
                draft = {"title": change.title, "text": change.text, "citations": citations}
                if any(memo[k] != value for k, value in draft.items()):
                    memo = {**memo, **draft, "status": "draft", "revision": memo["revision"] + 1}
                if change.action == "submit":
                    if memo["status"] != "draft":
                        raise HTTPException(409, "Only a draft can be submitted")
                    if not (memo["title"] and memo["text"] and memo["citations"]):
                        raise HTTPException(422, "A title, memo text and filing evidence are required")
                    memo["status"] = "submitted"
            else:
                if memo["status"] != "submitted":
                    raise HTTPException(409, "Only a submitted revision can be reviewed")
                if change.action == "return" and not change.note:
                    raise HTTPException(422, "A reviewer note is required to request changes")
                memo["status"] = "returned" if change.action == "return" else "approved"

            memo["version"] += 1
            if change.action != "save":
                citations = export_citations(db, request, memo["citations"]) if change.action == "approve" else memo["citations"]
                memo["history"] = [*memo["history"], {
                    **{k: memo[k] for k in ("revision", "title", "text", "status")},
                    "citations": citations,
                    "role": session["role"].title(), "note": change.note if not drafting else "",
                }]
            db.execute("INSERT INTO credit_memo VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET snapshot = excluded.snapshot",
                       (json.dumps(memo),))
            return memo

    return router
