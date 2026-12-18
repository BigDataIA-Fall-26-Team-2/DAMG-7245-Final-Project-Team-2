"""Persist owned credit memos and enforce review transitions."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .auth import require_session
from .word_export import render_memo

EMPTY = {"title": "", "text": "", "citations": [], "status": "draft", "revision": 0, "version": 0, "history": []}


class MemoAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["save", "submit", "return", "approve", "withdraw", "invite", "comment"]
    reviewer_ids: list[str] = Field(default_factory=list, max_length=20)
    approval_rule: Literal["any", "all"] = "all"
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
    db.execute("CREATE TABLE IF NOT EXISTS managed_memos (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS memo_reviewers (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS memo_notifications (id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, memo_id TEXT NOT NULL, revision INTEGER NOT NULL, message TEXT NOT NULL, seen INTEGER DEFAULT 0)")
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

    def managed(db, memo_id, session):
        row = db.execute("SELECT snapshot FROM managed_memos WHERE id = ?", (memo_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Memo not found")
        memo = json.loads(row[0])
        if not visible(memo, session):
            raise HTTPException(404, "Memo not found")
        return memo

    def visible(memo, session):
        user = session["user_id"]
        role = session["role"]
        if role == "viewer":
            return memo["status"] == "approved"
        if role == "analyst":
            return user == memo["owner"]
        return user in memo["reviewers"] and memo["status"] != "draft"

    def approved_view(memo):
        if memo["status"] != "approved":
            return EMPTY.copy()
        event = memo["history"][-1]
        summary = {key: event[key] for key in ("revision", "status", "role")}
        result = {key: memo[key] for key in EMPTY if key != "history"}
        return {**result, "history": [summary], **({"id": memo["id"]} if "id" in memo else {})}

    def store(db, memo):
        db.execute("INSERT OR REPLACE INTO managed_memos VALUES (?, ?)", (memo["id"], json.dumps(memo)))

    def notify(db, memo, recipients, message):
        db.executemany("INSERT INTO memo_notifications (recipient, memo_id, revision, message) VALUES (?, ?, ?, ?)",
                       [(user, memo["id"], memo["revision"], f'{memo["title"]} · {message}') for user in set(recipients)])

    class Registration(BaseModel):
        name: str = Field(min_length=1, max_length=150)

    @router.post("/reviewers")
    def register_reviewer(profile: Registration, session=Depends(signed_in)):
        if session["role"] != "reviewer":
            raise HTTPException(403, "Only reviewers can register")
        with closing(connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO memo_reviewers VALUES (?, ?)", (session["user_id"], profile.name))
        return {"ok": True}

    @router.get("/reviewers")
    def list_reviewers(_session=Depends(signed_in)):
        with closing(connect()) as db:
            return [{"id": key, "name": name} for key, name in db.execute("SELECT id, name FROM memo_reviewers ORDER BY name, id")]

    @router.get("/items")
    def list_memos(session=Depends(signed_in)):
        with closing(connect()) as db:
            memos = (json.loads(row[0]) for row in db.execute("SELECT snapshot FROM managed_memos ORDER BY rowid DESC"))
            return [{key: memo[key] for key in ("id", "title", "status")}
                    for memo in memos if visible(memo, session)]

    @router.post("/items")
    def create_memo(session=Depends(signed_in)):
        if session["role"] != "analyst":
            raise HTTPException(403, "Only analysts can create memos")
        memo = {**EMPTY, "id": uuid4().hex, "owner": session["user_id"], "reviewers": [],
                "approvals": [], "approval_rule": "all"}
        with closing(connect()) as db, db:
            store(db, memo)
        return memo

    @router.get("/items/{memo_id}")
    def read_managed(memo_id: str, response: Response, session=Depends(signed_in)):
        response.headers["Cache-Control"] = "private, no-store"
        with closing(connect()) as db:
            memo = managed(db, memo_id, session)
        return approved_view(memo) if session["role"] == "viewer" else memo

    @router.get("/notifications")
    def notifications(session=Depends(signed_in)):
        with closing(connect()) as db:
            return [{"id": key, "memo_id": memo_id, "revision": revision, "message": message, "seen": bool(seen)}
                    for key, memo_id, revision, message, seen in db.execute(
                        "SELECT id, memo_id, revision, message, seen FROM memo_notifications WHERE recipient = ? ORDER BY id DESC",
                        (session["user_id"],))]

    @router.post("/notifications/{notification_id}/read")
    def read_notification(notification_id: int, session=Depends(signed_in)):
        with closing(connect()) as db, db:
            db.execute("UPDATE memo_notifications SET seen = 1 WHERE id = ? AND recipient = ?",
                       (notification_id, session["user_id"]))
        return {"ok": True}

    @router.get("")
    def read_memo(response: Response, _session=Depends(signed_in)):
        response.headers["Cache-Control"] = "private, no-store"
        with closing(connect()) as db:
            return approved_view(load(db))

    @router.post("")
    def update_legacy_memo(_session=Depends(signed_in)):
        raise HTTPException(410, "Create or select an owned memo to make changes")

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
    def export_memo(version: int, request: Request, memo_id: str | None = None, session=Depends(signed_in)):
        with closing(connect()) as db:
            memo = managed(db, memo_id, session) if memo_id else load(db)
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

    @router.post("/items/{memo_id}")
    def update_memo(memo_id: str, change: MemoAction, request: Request, session=Depends(signed_in)):
        drafting = change.action in ("save", "submit", "withdraw")
        if session["role"] != ("analyst" if drafting else "reviewer"):
            raise HTTPException(403, "This role cannot perform that memo action")

        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            memo = managed(db, memo_id, session)
            user = session["user_id"]
            if user not in ([memo["owner"]] if drafting else memo["reviewers"]):
                raise HTTPException(403, "You are not assigned to this memo")
            if change.version != memo["version"]:
                raise HTTPException(409, "The memo changed. Reload it before trying again")

            selected = list(dict.fromkeys(change.reviewer_ids))
            if change.action in ("submit", "invite"):
                registered = {row[0] for row in db.execute("SELECT id FROM memo_reviewers")}
                if not selected or not set(selected) <= registered - {memo["owner"]}:
                    raise HTTPException(422, "Choose at least one eligible reviewer")
            if change.action == "withdraw":
                if memo["status"] != "submitted":
                    raise HTTPException(409, "Only an open review can be withdrawn")
                memo["status"] = "withdrawn"
                notify(db, memo, memo["reviewers"], "Review withdrawn")
            elif drafting:
                if memo["status"] == "submitted":
                    raise HTTPException(409, "Withdraw the review before editing")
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
                    if memo["status"] not in ("draft", "returned", "withdrawn"):
                        raise HTTPException(409, "Only a draft can be submitted")
                    if not (memo["title"] and memo["text"] and memo["citations"]):
                        raise HTTPException(422, "A title, memo text and filing evidence are required")
                    last = max((event["revision"] for event in memo["history"]), default=0)
                    memo["revision"] = max(memo["revision"], last + 1)
                    memo.update(reviewers=selected, approvals=[], approval_rule=change.approval_rule)
                    notify(db, memo, selected, "Review requested")
                    notify(db, memo, [user], "Submitted for review")
                    memo["status"] = "submitted"
            else:
                if memo["status"] != "submitted":
                    raise HTTPException(409, "Only a submitted revision can be reviewed")
                if change.action in ("return", "comment") and not change.note:
                    raise HTTPException(422, "A reviewer note is required to request changes" if change.action == "return"
                                        else "Write a comment before posting it")
                if change.action == "comment":
                    # A comment keeps the review open: no status change, no approval change.
                    notify(db, memo, [memo["owner"]], "Reviewer comment: " + change.note)
                elif change.action == "invite":
                    added = [key for key in selected if key not in memo["reviewers"]]
                    if not added or len(memo["reviewers"]) + len(added) > 20:
                        raise HTTPException(422, "Choose a new reviewer within the 20 reviewer limit")
                    memo["reviewers"].extend(added)
                    notify(db, memo, added, "Invited to review")
                    notify(db, memo, [memo["owner"]], "A reviewer invited another reviewer")
                elif change.action == "approve":
                    if user in memo["approvals"]:
                        raise HTTPException(409, "You already approved this revision")
                    memo["approvals"].append(user)
                    complete = memo["approval_rule"] == "any" or set(memo["approvals"]) == set(memo["reviewers"])
                    if complete:
                        memo["status"] = "approved"
                    notify(db, memo, [memo["owner"]], "Approved" if complete else "Reviewer approved; more approvals needed")
                else:
                    memo["status"] = "returned" if change.action == "return" else "approved"
                    notify(db, memo, [memo["owner"]], "Changes requested: " + change.note)

            # A comment changes only the history, so an analyst's open copy stays current enough to withdraw.
            if change.action != "comment":
                memo["version"] += 1
            if change.action != "save":
                citations = export_citations(db, request, memo["citations"]) if change.action == "approve" else memo["citations"]
                memo["history"] = [*memo["history"], {
                    **{k: memo[k] for k in ("revision", "title", "text", "status")},
                    "citations": citations,
                    "role": session["role"].title(), "action": change.action, "actor": user, "note": change.note if not drafting else "",
                }]
            store(db, memo)
            return memo

    return router
