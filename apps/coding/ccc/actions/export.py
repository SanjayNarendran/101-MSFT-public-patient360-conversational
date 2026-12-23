"""p360_coding_action: the demo patients' actions for Patient 360 (DEMO.md), beside the engines' p360_coding_finding in
data/export/p360/.

One row per action on the five demo patients, in lowercase columns. The ids join Clarity as Patient 360 reads it
(pat_enc_csn_id and hsp_account_id are BIGINT), and episode_id is copied from the engines' finding rows. It is a
snapshot of the moment it was written; the live state is on the API (GET /api/actions?scope=demo).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from ccc.actions import engine, epic

NAME = "p360_coding_action"
COLUMNS = [
    ("action_id", "VARCHAR"), ("finding_id", "VARCHAR"), ("finding_ids", "VARCHAR"), ("pat_id", "VARCHAR"),
    ("episode_id", "BIGINT"), ("pat_enc_csn_id", "BIGINT"), ("hsp_account_id", "BIGINT"), ("claim_id", "VARCHAR"),
    ("kind", "VARCHAR"), ("epic_action", "VARCHAR"), ("epic_step", "VARCHAR"), ("epic_target", "VARCHAR"),
    ("title", "VARCHAR"), ("summary", "VARCHAR"), ("status", "VARCHAR"), ("status_label", "VARCHAR"),
    ("next_step", "VARCHAR"), ("who_acts", "VARCHAR"), ("approver_role", "VARCHAR"), ("tier", "VARCHAR"),
    ("dollars", "DOUBLE"), ("due_date", "DATE"), ("due_label", "VARCHAR"), ("due_days_left", "INTEGER"),
    ("depends_on", "VARCHAR"), ("query_json", "VARCHAR"), ("second_review", "VARCHAR"),
    ("drafted_ts", "TIMESTAMP"), ("submitted_ts", "TIMESTAMP"), ("updated_ts", "TIMESTAMP"),
    ("p360_url", "VARCHAR"), ("ccc_url", "VARCHAR"), ("simulated", "BOOLEAN"),
]


def _int(v) -> int | None:
    try:
        return int(str(v)) if v not in (None, "") else None
    except ValueError:
        return None


def _ts(v) -> dt.datetime | None:
    if not v:
        return None
    return v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(str(v))


def _query_json(a: dict) -> str | None:
    """The query as the provider reads it, for Patient 360 to show without the command center."""
    q = (a.get("payload") or {}).get("query") if a.get("kind") == "cdi_query" else None
    text = a.get("query_text")
    if not q and not text:
        return None
    if not q:  # a request to amend a signed document: its subject line and body
        lines = text.split("\n")
        q = {"title": lines[1].removeprefix("Subject: ") if len(lines) > 1 else None,
             "question": "\n".join(lines[3:]).strip() or None}
    return json.dumps({"title": q.get("title"), "to": q.get("to") or (a.get("payload") or {}).get("author"),
                       "question": q.get("question"),
                       "indicators": [{"text": i.get("text"), "source": i.get("source")} for i in q.get("indicators")
                                      or [] if isinstance(i, dict)],
                       "options": q.get("options") or [], "text": text})


def _second_review(a: dict) -> str | None:
    """A payment raise's two-approver review as JSON, with the words Patient 360 shows: {required, reason, role,
    first_approval, done, label}; None for other actions."""
    r = a.get("second_review")
    if not r:
        return None
    label = ("Second review done" if r.get("done") else "Needs second review" if r.get("first_approval") else
             f"Takes two approvals; a {str(r.get('role') or 'coding supervisor').lower()} approves second")
    return json.dumps({**r, "label": label})


def rows(con=None) -> list[dict]:
    # With their events, so a first approval shows (the demo's actions are few).
    items = engine.list_actions({"scope": ["demo"]}, limit=5000, order="drafted", with_events=True, con=con)["items"]
    out = []
    for a in sorted(items, key=lambda x: x["action_id"]):
        due = a.get("due") or {}
        out.append({
            "action_id": a["action_id"], "finding_id": a.get("finding_id"),
            "finding_ids": ",".join(a.get("finding_ids") or []), "pat_id": a.get("pat_id"),
            "episode_id": _int(a.get("episode_id")), "pat_enc_csn_id": _int(a.get("csn")),
            "hsp_account_id": _int(a.get("har")), "claim_id": a.get("claim_id"), "kind": a["kind"],
            "epic_action": a.get("epic_action"), "epic_step": a.get("epic_step"), "epic_target": a.get("target_label"),
            "title": a.get("title"), "summary": a.get("summary"), "status": a["state"],
            "status_label": a.get("status_label"), "next_step": a.get("next_step") or None,
            "who_acts": a.get("who_acts"), "approver_role": a.get("approver_role"), "tier": a.get("tier"),
            "dollars": a.get("dollars"), "due_date": dt.date.fromisoformat(due["date"]) if due.get("date") else None,
            "due_label": due.get("label"), "due_days_left": due.get("days_left"),
            "depends_on": ",".join(a.get("depends_on") or []) or None, "query_json": _query_json(a),
            "second_review": _second_review(a),
            "drafted_ts": _ts(a.get("drafted_ts")), "submitted_ts": _ts(a.get("submitted_ts")),
            "updated_ts": _ts(a.get("updated_ts")), "p360_url": a.get("p360_url"), "ccc_url": a.get("worklist_url"),
            "simulated": True,
        })
    return out


def write(con=None, folder: Path | None = None) -> dict:
    """Write the parquet file (replacing it in one move, so a reader never sees half a file). Returns {path, rows}."""
    import duckdb

    folder = folder or epic.EXPORT
    folder.mkdir(parents=True, exist_ok=True)
    data = rows(con)
    path = folder / f"{NAME}.parquet"
    tmp = folder / f".{NAME}.parquet.tmp"
    with duckdb.connect() as mem:
        mem.execute(f"CREATE TABLE {NAME} ({', '.join(f'{c} {t}' for c, t in COLUMNS)})")
        if data:
            mem.executemany(f"INSERT INTO {NAME} VALUES ({', '.join('?' for _ in COLUMNS)})",
                            [[r[c] for c, _ in COLUMNS] for r in data])
        mem.execute(f"COPY {NAME} TO '{tmp}' (FORMAT PARQUET)")
    tmp.replace(path)
    return {"path": str(path), "rows": len(data)}
