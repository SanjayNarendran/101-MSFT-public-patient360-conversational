"""Reading and writing actions in DuckDB: the action and action_event rows, settings, scheduled answers, connector calls,
blocked drafts, the cdi_query log, and the status of the findings behind each action.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from ccc import db
from ccc.actions import policy, states

log = logging.getLogger("ccc.actions")

ACTION_COLS = ["action_id", "kind", "finding_ids", "tier", "target_system", "state", "drafted_ts", "approved_by",
               "approved_ts", "submitted_ts", "payload", "receipt", "model", "tokens", "summary", "csn",
               "hsp_account_id", "hospital_id", "payer_id", "module", "case_id", "record", "policy_group",
               "tier_reason", "dollars", "veto_until", "attempts", "depends_on", "reverses", "reversed_by",
               "lifecycle", "expected_sequence", "origin", "updated_ts", "priority"]
JSON_COLS = {"finding_ids", "payload", "receipt", "depends_on", "lifecycle", "expected_sequence"}
TRANSIENT = ("_events", "_agent", "findings", "checks", "ok", "violations", "text", "extra_rules", "topic",
             "depends_release", "decided", "finding_types", "retry_with")


def _parse(r: dict) -> dict:
    for k in JSON_COLS:
        v = r.get(k)
        if isinstance(v, str):
            try:
                r[k] = json.loads(v)
            except ValueError:
                pass
    return r


def get(con, action_id: str, with_events: bool = True) -> dict | None:
    rows = db.rows("SELECT * FROM action WHERE action_id = ?", [action_id], con=con)
    if not rows:
        return None
    a = _parse(rows[0])
    if with_events:
        a["_events"] = events(con, [action_id]).get(action_id, [])
    return a


def get_many(con, action_ids: list[str]) -> dict[str, dict]:
    """Actions with their events, two queries for any number of them."""
    ids = sorted(set(action_ids))
    if not ids:
        return {}
    out = {r["action_id"]: _parse(r) for r in db.rows("SELECT * FROM action WHERE action_id IN (SELECT unnest(?))",
                                                       [ids], con=con)}
    evs = events(con, list(out))
    for aid, a in out.items():
        a["_events"] = evs.get(aid, [])
    return out


def events(con, action_ids: list[str]) -> dict[str, list[dict]]:
    if not action_ids:
        return {}
    out: dict[str, list[dict]] = {}
    for e in db.rows("SELECT * FROM action_event WHERE action_id IN (SELECT unnest(?)) ORDER BY seq",
                     [list(action_ids)], con=con):
        out.setdefault(e["action_id"], []).append(e)
    return out


def max_seq(con) -> int:
    return int(db.scalar("SELECT coalesce(max(seq), 0) FROM action_event", con=con) or 0)


def call(con, key: str) -> dict | None:
    rows = db.rows("SELECT * FROM connector_call WHERE idempotency_key = ?", [key], con=con)
    return rows[0] if rows else None


def get_setting(con, key: str, default: Any = None) -> Any:
    try:
        rows = db.rows("SELECT value FROM action_setting WHERE key = ? ORDER BY updated_ts DESC LIMIT 1", [key], con=con)
    except Exception:  # noqa: BLE001 - the table may not exist before the first build
        return default
    if not rows:
        return default
    return rows[0]["value"]  # db.rows parses JSON columns


def setting_row(con, key: str) -> dict | None:
    rows = db.rows("SELECT * FROM action_setting WHERE key = ? ORDER BY updated_ts DESC LIMIT 1", [key], con=con)
    return rows[0] if rows else None


def set_setting(con, key: str, value: Any, by: str | None, now: dt.datetime) -> None:
    con.execute("DELETE FROM action_setting WHERE key = ?", [key])
    db.insert("action_setting", [{"key": key, "value": json.dumps(value), "updated_ts": now, "updated_by": by}], con=con)


def mode(con) -> str:
    m = get_setting(con, "mode", policy.DEFAULT_MODE)
    return m if m in policy.MODES else policy.DEFAULT_MODE


def pace(con) -> str:
    p = get_setting(con, "pace", policy.DEFAULT_PACE)
    return p if p in policy.PACES else policy.DEFAULT_PACE


def row_of(a: dict) -> dict:
    out = {}
    for c in ACTION_COLS:
        v = a.get(c)
        if c in JSON_COLS and v is not None and not isinstance(v, str):
            v = json.dumps(db.jsonable(v))
        out[c] = v
    return out


def save(con, m, now: dt.datetime) -> None:
    """Write what a Machine collected: actions, events, scheduled answers, calls, the query log, finding statuses."""
    touched = [m.actions[i] for i in sorted(m.touched) if i in m.actions]
    if touched:
        db.upsert("action", [row_of(a) for a in touched], key="action_id", con=con)
    if m.events:
        db.insert("action_event", [{**e, "detail": json.dumps(db.jsonable(e["detail"]))} for e in m.events], con=con)
    if m.due:
        db.insert("action_due", [{**r, "detail": json.dumps(db.jsonable(r["detail"]))} for r in m.due
                                 if r["due_key"] not in m.due_done] +
                  [{**r, "detail": json.dumps(db.jsonable(r["detail"])), "done_ts": m.due_done[r["due_key"]][0],
                    "outcome": m.due_done[r["due_key"]][1]} for r in m.due if r["due_key"] in m.due_done], con=con)
    fresh = {r["due_key"] for r in m.due}
    for key, (ts, outcome) in m.due_done.items():
        if key not in fresh:
            con.execute("UPDATE action_due SET done_ts = ?, outcome = ? WHERE due_key = ? AND done_ts IS NULL",
                        [ts, outcome, key])
    if m.calls:
        db.insert("connector_call", [{**c, "request": json.dumps(db.jsonable(c["request"])),
                                      "response": json.dumps(db.jsonable(c["response"]))} for c in m.calls], con=con)
    for key in m.replays:
        con.execute("UPDATE connector_call SET replays = coalesce(replays, 0) + 1 WHERE idempotency_key = ?", [key])
    if m.query_rows:
        write_queries(con, list(m.query_rows.values()))
    if m.finding_ids:
        for fid, status in sync_findings(con, sorted(m.finding_ids)).items():
            m.published.append(("finding", {"finding_id": fid, "status": status, "ts": now.isoformat()}))


def write_queries(con, rows: list[dict]) -> None:
    if "cdi_query" not in db.tables(con):
        return
    cols = {r[0] for r in con.execute("DESCRIBE cdi_query").fetchall()}
    clean = [{k: (json.dumps(db.jsonable(v)) if isinstance(v, (dict, list)) else v) for k, v in r.items() if k in cols}
             for r in rows]
    # A status-only row (a retraction) updates the status alone, so rows are written in groups of the same columns.
    groups: dict[tuple, list[dict]] = {}
    for r in clean:
        groups.setdefault(tuple(sorted(r)), []).append(r)
    for g in groups.values():
        db.upsert("cdi_query", g, key="query_id", con=con)


def finding_status(linked: list[dict]) -> str:
    """A finding's status from the actions that act on it (holds and packets kept ready don't settle anything). An
    action that was reversed and the completed reversal that undid it cancel out: the finding is open again."""
    acting = [a for a in linked if a["kind"] != "claim_hold" and not ((a.get("payload") or {}).get("kept_ready"))]
    undone = {a["action_id"] for a in acting if a["state"] == "reversed"}
    acting = [a for a in acting if a["action_id"] not in undone and not (a.get("reverses") in undone
                                                                          and a["state"] == "done")]
    if not acting:
        return "open"
    st = [a["state"] for a in acting]
    if all(s in ("withdrawn", "reversed") for s in st):
        return "open"
    if any(s == "done" for s in st) and all(s in states.SETTLED for s in st):
        return "resolved"
    if any(s in ("approved", "submitted", "acknowledged", "rejected", "retrying", "done") for s in st):
        return "in_progress"
    return "open"


def sync_findings(con, finding_ids: list[str]) -> dict[str, str]:
    """Set finding.status from the actions on each finding; returns the findings whose status changed."""
    have = set(db.tables(con))
    if "finding" not in have or not finding_ids:
        return {}
    cur = {r["finding_id"]: r["status"] for r in db.rows(
        "SELECT finding_id, status FROM finding WHERE finding_id IN (SELECT unnest(?))", [finding_ids], con=con)}
    if not cur:
        return {}
    acts = db.rows("SELECT action_id, kind, state, finding_ids, payload, reverses FROM action WHERE action_id IN "
                   "(SELECT action_id FROM (SELECT action_id, unnest(json_extract_string(finding_ids, '$[*]')) AS fid "
                   "FROM action) WHERE fid IN (SELECT unnest(?)))", [list(cur)], con=con)
    linked: dict[str, list[dict]] = {}
    for a in acts:
        a = _parse(a)
        for fid in a.get("finding_ids") or []:
            linked.setdefault(fid, []).append(a)
    changed = {}
    for fid, old in cur.items():
        if old == "dismissed":
            continue
        new = finding_status(linked.get(fid, []))
        if new != old:
            changed[fid] = new
    if changed:
        ids, sts = list(changed), [changed[i] for i in changed]
        con.execute("UPDATE finding SET status = s.status FROM (SELECT unnest(?) AS fid, unnest(?) AS status) s "
                    "WHERE finding.finding_id = s.fid", [ids, sts])
    return changed


def due_rows(con, now: dt.datetime, limit: int = 200) -> list[dict]:
    rows = db.rows("SELECT * FROM action_due WHERE done_ts IS NULL AND due_ts <= ? ORDER BY due_ts, created_ts "
                   "LIMIT ?", [now, limit], con=con)
    for r in rows:
        if isinstance(r.get("detail"), str):
            r["detail"] = json.loads(r["detail"])
    return rows


def block(con, rows: list[dict], now: dt.datetime) -> int:
    if not rows:
        return 0
    out = []
    for r in rows:
        bid = f"B-{r.get('csn')}-{r.get('kind')}-{'-'.join(r.get('finding_ids') or [])}"[:120]
        out.append({"block_id": bid, "kind": r.get("kind"), "csn": r.get("csn"),
                    "finding_ids": json.dumps(r.get("finding_ids") or []),
                    "checks": json.dumps(db.jsonable(r.get("checks") or [])),
                    "draft": json.dumps(db.jsonable(r.get("draft") or {})), "ts": now})
    db.upsert("action_blocked", out, key="block_id", con=con)
    return len(out)
