"""Local DuckDB chat history store for apps/rcm/ (folders: Default, Quick chats)."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import duckdb

RCM_DIR = Path(__file__).resolve().parents[1]
CHAT_DIR = RCM_DIR / "data" / "chats"
DB_PATH = CHAT_DIR / "history.duckdb"
_LOCK = threading.Lock()


def _conn():
    CHAT_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    con.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id VARCHAR PRIMARY KEY,
            folder VARCHAR NOT NULL,
            title VARCHAR NOT NULL,
            session_id VARCHAR,
            created_at DOUBLE,
            updated_at DOUBLE
        );
        CREATE TABLE IF NOT EXISTS turns (
            id VARCHAR PRIMARY KEY,
            chat_id VARCHAR NOT NULL,
            seq INTEGER NOT NULL,
            question VARCHAR NOT NULL,
            context VARCHAR,
            answer_md VARCHAR,
            figures_json VARCHAR,
            steps_json VARCHAR,
            model VARCHAR,
            created_at DOUBLE
        );
    """)
    return con


def list_chats() -> dict:
    with _LOCK:
        con = _conn()
        try:
            rows = con.execute("""
                SELECT c.id, c.folder, c.title, c.session_id, c.updated_at, COUNT(t.id)::INT AS turn_count
                FROM chats c
                LEFT JOIN turns t ON c.id = t.chat_id
                GROUP BY 1, 2, 3, 4, 5
                ORDER BY c.updated_at DESC
            """).fetchall()
            return {
                "chats": [
                    {"id": r[0], "folder": r[1], "title": r[2], "session_id": r[3], "updated_at": r[4], "turn_count": r[5]}
                    for r in rows
                ]
            }
        finally:
            con.close()


def get_chat(chat_id: str) -> dict | None:
    with _LOCK:
        con = _conn()
        try:
            c = con.execute("SELECT id, folder, title, session_id, updated_at FROM chats WHERE id = ?", [chat_id]).fetchone()
            if not c:
                return None
            turns = con.execute("""
                SELECT id, seq, question, context, answer_md, figures_json, steps_json, model, created_at
                FROM turns WHERE chat_id = ? ORDER BY seq ASC
            """, [chat_id]).fetchall()
            return {
                "id": c[0], "folder": c[1], "title": c[2], "session_id": c[3], "updated_at": c[4],
                "turns": [
                    {
                        "id": t[0], "seq": t[1], "question": t[2], "context": t[3],
                        "answer_md": t[4], "figures": json.loads(t[5] or "[]"),
                        "steps": json.loads(t[6] or "[]"), "model": t[7], "created_at": t[8],
                    }
                    for t in turns
                ],
            }
        finally:
            con.close()


def save_turn(chat_id: str, folder: str, title: str, session_id: str | None, turn: dict) -> dict:
    now = time.time()
    with _LOCK:
        con = _conn()
        try:
            exists = con.execute("SELECT 1 FROM chats WHERE id = ?", [chat_id]).fetchone()
            if not exists:
                con.execute(
                    "INSERT INTO chats (id, folder, title, session_id, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    [chat_id, folder or "Default", (title or "New chat")[:120], session_id, now, now],
                )
            else:
                con.execute(
                    "UPDATE chats SET session_id = COALESCE(?, session_id), updated_at = ? WHERE id = ?",
                    [session_id, now, chat_id],
                )
            seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM turns WHERE chat_id = ?", [chat_id]).fetchone()[0]
            tid = turn.get("id") or uuid.uuid4().hex
            con.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    tid, chat_id, int(seq), turn.get("question", ""), turn.get("context", ""),
                    turn.get("answer_md", ""), json.dumps(turn.get("figures") or []),
                    json.dumps(turn.get("steps") or []), turn.get("model", ""), now,
                ],
            )
            return {"ok": True, "chat_id": chat_id, "turn_id": tid}
        finally:
            con.close()


def delete_chat(chat_id: str) -> dict:
    with _LOCK:
        con = _conn()
        try:
            con.execute("DELETE FROM turns WHERE chat_id = ?", [chat_id])
            con.execute("DELETE FROM chats WHERE id = ?", [chat_id])
            return {"ok": True}
        finally:
            con.close()
