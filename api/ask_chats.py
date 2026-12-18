"""Saved Ask the Data chats: each signed-in user's own questions and the answers they got.

Stored in the same SQLite file as credit memos (RTL_MEMO_DB), because a question may quote memo text
and that file already holds memo text on the server; nothing is kept in the browser (#80). Only the
owner can list, open or delete a chat. A follow-up sends the chat's earlier questions and the SQL
that answered them back to the agent (agent.ask.Turn), never the rows.
"""
import json
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException

from agent.ask import Turn

from .memos import connect as memo_connect

MAX_CHATS = 50          # per user; the oldest chats beyond this are removed
MAX_TURNS = 30          # per chat; after that the page asks for a new chat
TITLE_CHARS = 80


def connect():
    db = memo_connect()
    db.execute("CREATE TABLE IF NOT EXISTS ask_chats (id TEXT PRIMARY KEY, owner TEXT NOT NULL, "
               "title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS ask_turns (chat_id TEXT NOT NULL, position INTEGER NOT NULL, "
               "question TEXT NOT NULL, answer TEXT NOT NULL, asked_at TEXT NOT NULL, "
               "PRIMARY KEY (chat_id, position))")
    return db


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _owned(db, owner: str, chat_id: str):
    row = db.execute("SELECT id, title, created_at, updated_at FROM ask_chats WHERE id = ? AND owner = ?",
                     (chat_id, owner)).fetchone()
    if row is None:
        raise HTTPException(404, "Chat not found")
    return row


def _turns(db, chat_id: str):
    return db.execute("SELECT position, question, answer, asked_at FROM ask_turns WHERE chat_id = ? "
                      "ORDER BY position", (chat_id,)).fetchall()


def history(owner: str, chat_id: str) -> list[Turn]:
    """The chat's earlier questions with the SQL or clarifying question that answered each. 404 when the
    chat is not this user's; 409 when the chat is full."""
    with closing(connect()) as db:
        _owned(db, owner, chat_id)
        turns = _turns(db, chat_id)
    if len(turns) >= MAX_TURNS:
        raise HTTPException(409, f"This chat has {MAX_TURNS} questions. Start a new chat.")
    out = []
    for _, question, answer, _ in turns:
        a = json.loads(answer)
        out.append(Turn(question=question, sql=a.get("sql") if a.get("status") == "answered" else None,
                        clarifying_question=a.get("clarifying_question") if a.get("status") == "clarify" else None))
    return out


def save(owner: str, chat_id: str | None, question: str, answer: dict, evidence=()) -> str:
    """Add one question and its answer, and keep the evidence records it cites (memo_evidence, as memos
    do) so its links still open after the next publication. No chat id starts a new chat. A follow-up
    whose chat was deleted while the question ran is not saved: 404, checked in the same write
    transaction as the insert, so a delete cannot slip in between."""
    now = _now()
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if chat_id is not None and not db.execute("SELECT 1 FROM ask_chats WHERE id = ? AND owner = ?",
                                                  (chat_id, owner)).fetchone():
            raise HTTPException(404, "Chat not found")
        if chat_id is None:
            chat_id = uuid4().hex
            title = " ".join(question.split())[:TITLE_CHARS] or "New chat"
            db.execute("INSERT INTO ask_chats VALUES (?, ?, ?, ?, ?)", (chat_id, owner, title, now, now))
        position = db.execute("SELECT coalesce(max(position), -1) + 1 FROM ask_turns WHERE chat_id = ?",
                              (chat_id,)).fetchone()[0]
        db.execute("INSERT INTO ask_turns VALUES (?, ?, ?, ?, ?)",
                   (chat_id, position, question, json.dumps(answer, default=str), now))
        db.execute("UPDATE ask_chats SET updated_at = ? WHERE id = ?", (now, chat_id))
        db.executemany("INSERT OR IGNORE INTO memo_evidence VALUES (?, ?)", evidence)
        old = [r[0] for r in db.execute("SELECT id FROM ask_chats WHERE owner = ? ORDER BY updated_at DESC, rowid DESC "
                                        "LIMIT -1 OFFSET ?", (owner, MAX_CHATS))]
        for key in old:
            db.execute("DELETE FROM ask_turns WHERE chat_id = ?", (key,))
            db.execute("DELETE FROM ask_chats WHERE id = ?", (key,))
    return chat_id


def list_chats(owner: str) -> list[dict]:
    with closing(connect()) as db:
        rows = db.execute("SELECT c.id, c.title, c.updated_at, count(t.position) FROM ask_chats c "
                          "LEFT JOIN ask_turns t ON t.chat_id = c.id WHERE c.owner = ? GROUP BY c.id "
                          "ORDER BY c.updated_at DESC, c.rowid DESC", (owner,)).fetchall()
    return [{"id": i, "title": title, "updated_at": updated, "questions": n} for i, title, updated, n in rows]


def get_chat(owner: str, chat_id: str) -> dict:
    with closing(connect()) as db:
        key, title, created, updated = _owned(db, owner, chat_id)
        turns = _turns(db, chat_id)
    return {"id": key, "title": title, "created_at": created, "updated_at": updated,
            "turns": [{"question": q, "answer": json.loads(a), "asked_at": at} for _, q, a, at in turns]}


def delete_chat(owner: str, chat_id: str) -> None:
    with closing(connect()) as db, db:
        _owned(db, owner, chat_id)
        db.execute("DELETE FROM ask_turns WHERE chat_id = ?", (chat_id,))
        db.execute("DELETE FROM ask_chats WHERE id = ?", (chat_id,))
