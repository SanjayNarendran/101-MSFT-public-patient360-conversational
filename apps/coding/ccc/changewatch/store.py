"""Reads and writes for the change watch tables.

Every function takes a DuckDB connection. `Access` decides where it comes from: by default a short `db.reader()` or
`db.writer()` (so the server never holds a connection across a network wait), or one connection for tests and the
live smoke run.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
from collections.abc import Iterator
from pathlib import Path

import duckdb

from ccc import db

from .config import READINESS_KEYS
from .sources import BY_ID as SOURCES_BY_ID

SCHEMA_FILE = Path(__file__).with_name("schema.sql")
DATE_FIELDS = ("published_on", "effective_on", "comment_close_on")
TRACKED = ("title", "kind", "url", "lifecycle_id") + DATE_FIELDS
ITEM_COLS = ("item_id", "source_id", "title", "kind", "published_on", "effective_on", "comment_close_on", "status",
             "affects", "modules", "summary", "quote", "url", "detected_ts", "reviewed_by", "lifecycle_id", "impact",
             "readiness", "read_by")


def apply_schema(con: duckdb.DuckDBPyConnection) -> None:
    for st in duckdb.extract_statements(SCHEMA_FILE.read_text()):
        con.execute(st)


def ready(con: duckdb.DuckDBPyConnection) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'cw_read_queue'")
                .fetchone()[0])


class Access:
    """The database the change watch uses: ccc.db's short reader()/writer() (default) or one given connection.

    The file is fixed when the Access is made, so a run that outlives a change of CCC_DB keeps writing where it
    started."""

    def __init__(self, con: duckdb.DuckDBPyConnection | None = None, path=None):
        self.con = con
        self.path = None if con is not None else (path or db.current_path())

    @contextlib.contextmanager
    def read(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if self.con is not None:
            yield self.con
        else:
            with db.reader(self.path) as c:
                yield c

    @contextlib.contextmanager
    def write(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if self.con is not None:
            yield self.con
        else:
            with db.writer(self.path) as c:
                yield c


def _rows(con, sql: str, params=None) -> list[dict]:
    return db.rows(sql, params, con=con)


def _dump(v) -> str | None:
    return None if v is None else json.dumps(db.jsonable(v))


# --- sources ------------------------------------------------------------------------------------------------------------
def sync_sources(con, sources, now: dt.datetime) -> int:
    """Insert new sources (due now) and refresh the registry fields of known ones; runtime fields stay."""
    known = {r["source_id"] for r in _rows(con, "SELECT source_id FROM cw_source")}
    for s in sources:
        r = s.row()
        if r["source_id"] in known:
            con.execute("UPDATE cw_source SET name=?, family=?, method=?, url=?, cadence_minutes=?, polling_allowed=? "
                        "WHERE source_id=?", [r["name"], r["family"], r["method"], r["url"], r["cadence_minutes"],
                                              r["polling_allowed"], r["source_id"]])
        else:
            con.execute("INSERT INTO cw_source (source_id, name, family, method, url, cadence_minutes, "
                        "polling_allowed, next_check_ts, last_status, last_error) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        [r["source_id"], r["name"], r["family"], r["method"], r["url"], r["cadence_minutes"],
                         r["polling_allowed"], now if s.polling_allowed else None,
                         None if s.polling_allowed else "skipped",
                         None if s.polling_allowed else (s.note or "Polling isn't allowed; followed by email.")])
    return len(sources)


def source_rows(con) -> list[dict]:
    return _rows(con, "SELECT * FROM cw_source ORDER BY family, source_id")


def source_row(con, source_id: str) -> dict | None:
    rows = _rows(con, "SELECT * FROM cw_source WHERE source_id = ?", [source_id])
    return rows[0] if rows else None


def due_sources(con, now: dt.datetime) -> list[str]:
    return [r["source_id"] for r in _rows(
        con, "SELECT source_id FROM cw_source WHERE polling_allowed AND (next_check_ts IS NULL OR next_check_ts <= ?) "
             "ORDER BY next_check_ts NULLS FIRST, source_id", [now])]


def record_check(con, source_id: str, *, status: str, started: dt.datetime, finished: dt.datetime,
                 next_check: dt.datetime | None, error: str | None = None, http_status: int | None = None,
                 etag: str | None = None, last_modified: str | None = None, keep_validators: bool = True,
                 items_new: int = 0, items_updated: int = 0, requests: int = 0, normalized_sha: str | None = None,
                 detail: dict | None = None) -> None:
    con.execute("UPDATE cw_source SET last_checked_ts=?, last_status=?, last_error=?, next_check_ts=?, "
                "etag = CASE WHEN ? THEN coalesce(?, etag) ELSE ? END, "
                "last_modified = CASE WHEN ? THEN coalesce(?, last_modified) ELSE ? END WHERE source_id=?",
                [finished, status, error, next_check, keep_validators, etag, etag, keep_validators, last_modified,
                 last_modified, source_id])
    con.execute("INSERT INTO cw_check VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [source_id, started, finished, status, http_status, error, items_new, items_updated, requests,
                 normalized_sha, _dump(detail or {})])


def recent_checks(con, source_id: str, limit: int = 10) -> list[dict]:
    return _rows(con, "SELECT * FROM cw_check WHERE source_id = ? ORDER BY finished_ts DESC LIMIT ?",
                 [source_id, limit])


# --- state and snapshots ------------------------------------------------------------------------------------------------
def get_state(con, source_id: str) -> dict:
    rows = _rows(con, "SELECT value FROM cw_state WHERE source_id = ?", [source_id])
    return (rows[0]["value"] or {}) if rows else {}


def put_state(con, source_id: str, value: dict, now: dt.datetime) -> None:
    con.execute("INSERT INTO cw_state VALUES (?, ?, ?) ON CONFLICT (source_id) DO UPDATE SET value = excluded.value, "
                "updated_ts = excluded.updated_ts", [source_id, _dump(value), now])


def last_snapshot(con, source_id: str) -> dict | None:
    rows = _rows(con, "SELECT * FROM cw_snapshot WHERE source_id = ? AND path NOT LIKE '%/items/%' "
                      "ORDER BY fetched_ts DESC LIMIT 1", [source_id])
    return rows[0] if rows else None


def add_snapshot(con, row: dict) -> None:
    con.execute("INSERT INTO cw_snapshot VALUES (?,?,?,?,?)",
                [row["source_id"], row["fetched_ts"], row["sha256"], row["normalized_sha256"], row["path"]])


def snapshot_by_sha(con, sha: str) -> dict | None:
    rows = _rows(con, "SELECT * FROM cw_snapshot WHERE sha256 = ? OR normalized_sha256 = ? ORDER BY fetched_ts DESC "
                      "LIMIT 1", [sha, sha])
    return rows[0] if rows else None


# --- items --------------------------------------------------------------------------------------------------------------
def get_item(con, item_id: str) -> dict | None:
    rows = _rows(con, "SELECT * FROM cw_item WHERE item_id = ?", [item_id])
    return rows[0] if rows else None


def events(con, item_id: str) -> list[dict]:
    return _rows(con, "SELECT * FROM cw_item_event WHERE item_id = ? ORDER BY ts, rowid", [item_id])


def add_event(con, item_id: str, ts: dt.datetime, event: str, actor: str | None, detail: dict | None = None) -> None:
    con.execute("INSERT INTO cw_item_event VALUES (?,?,?,?,?)", [item_id, ts, event, actor, _dump(detail or {})])


def refresh_seeded_evidence(con, item_id: str, evidence: str | None) -> bool:
    """Keep the seeded event's evidence the seed's current wording (it's shown with the item). True when it changed."""
    row = con.execute("SELECT rowid, detail FROM cw_item_event WHERE item_id = ? AND event = 'seeded' "
                      "ORDER BY ts, rowid LIMIT 1", [item_id]).fetchone()
    if row is None:
        return False
    detail = json.loads(row[1]) if isinstance(row[1], str) else dict(row[1] or {})
    if detail.get("evidence") == evidence:
        return False
    detail["evidence"] = evidence
    con.execute("UPDATE cw_item_event SET detail = ? WHERE rowid = ?", [_dump(detail), row[0]])
    return True


def has_event(con, item_id: str, event: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM cw_item_event WHERE item_id = ? AND event = ?",
                            [item_id, event]).fetchone()[0])


def default_readiness() -> dict:
    return {k: False for k in READINESS_KEYS}


def insert_item(con, row: dict) -> None:
    data = {k: row.get(k) for k in ITEM_COLS}
    for k in ("affects", "modules", "impact", "readiness"):
        data[k] = _dump(data[k])
    cols = ", ".join(ITEM_COLS)
    con.execute(f"INSERT INTO cw_item ({cols}) VALUES ({', '.join('?' for _ in ITEM_COLS)})",
                [data[k] for k in ITEM_COLS])


IMPACT_INPUTS = ("published_on", "effective_on", "modules")   # what the calculators read from the item itself


def update_item(con, item_id: str, fields: dict) -> None:
    """Change an item's columns. When a column its impact counts read changes, the stored impact is marked stale in
    the same write; the counting happens later, outside any writer (impact.recount_stale)."""
    if not fields:
        return
    if "impact" not in fields and any(k in fields for k in IMPACT_INPUTS):
        cur = con.execute("SELECT impact, published_on, effective_on, modules FROM cw_item WHERE item_id = ?",
                          [item_id]).fetchone()
        if cur is not None:
            imp = json.loads(cur[0]) if isinstance(cur[0], str) else cur[0]
            old = {"published_on": cur[1], "effective_on": cur[2],
                   "modules": json.loads(cur[3]) if isinstance(cur[3], str) else cur[3]}
            moved = any(k in fields and _same_type(fields[k], old[k]) != old[k] for k in IMPACT_INPUTS)
            if moved and imp and imp.get("calc") and not imp.get("stale"):
                fields = {**fields, "impact": {**imp, "stale": True}}
    sets, vals = [], []
    for k, v in fields.items():
        if k not in ITEM_COLS or k == "item_id":
            raise ValueError(f"cw_item has no column {k}")
        sets.append(f"{k} = ?")
        vals.append(_dump(v) if k in ("affects", "modules", "impact", "readiness") else v)
    con.execute(f"UPDATE cw_item SET {', '.join(sets)} WHERE item_id = ?", vals + [item_id])


def _same_type(new, old):
    """A new value as the stored one would read: dates from ISO text, lists as lists."""
    if isinstance(old, dt.date) and isinstance(new, str):
        try:
            return dt.date.fromisoformat(new[:10])
        except ValueError:
            return new
    return list(new) if isinstance(new, (list, tuple)) else new


def stale_impact_ids(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT item_id FROM cw_item WHERE status <> 'dismissed' AND "
                                      "json_extract_string(impact, '$.stale') = 'true' ORDER BY item_id").fetchall()]


def open_proposal(con, item_id: str) -> bool:
    """Whether a proposal (from a source or the model) is waiting for a person: one made since the last review."""
    return latest_proposal(con, item_id) is not None


def latest_proposal(con, item_id: str) -> dict | None:
    """The newest proposal made since the item's last review, in event order, or None."""
    proposed = None
    for event, detail in con.execute("SELECT event, detail FROM cw_item_event WHERE item_id = ? AND event IN "
                                     "('review', 'llm_read', 'source_changed') ORDER BY ts, rowid",
                                     [item_id]).fetchall():
        d = json.loads(detail) if isinstance(detail, str) else (detail or {})
        if event == "review":
            proposed = None
        elif d.get("proposed"):
            proposed = d["proposed"]
    return proposed


def _iso(v):
    return v.isoformat() if isinstance(v, dt.date) else v


def upsert_candidate(con, source_id: str, c, now: dt.datetime, snapshot_sha: str | None = None) -> str:
    """Store a parser's candidate. Returns 'new', 'updated' or 'unchanged'.

    - A parser's None never erases a value, and an existing lifecycle_id is never replaced.
    - Seeded items keep their curated title, summary, affects and modules; their dates follow the source.
    - A quote changes only where its own source keeps it, or when a source that reads the full document brings one.
    - Dates a person set or confirmed, and dates while a proposal waits for review, aren't overwritten by any later
      poll: the item goes to needs_review with the source's dates as the proposal, until a person accepts them.
    """
    row = get_item(con, c.item_id)
    detail = {"source_id": source_id, "snapshot_sha256": snapshot_sha, "note": c.note, "fields": c.fields or None}
    if row is None:
        insert_item(con, {
            "item_id": c.item_id, "source_id": source_id, "title": c.title, "kind": c.kind,
            "published_on": c.published_on, "effective_on": c.effective_on, "comment_close_on": c.comment_close_on,
            "status": c.status or "detected", "affects": c.affects, "modules": c.modules, "summary": c.summary,
            "quote": c.quote, "url": c.url, "detected_ts": now, "reviewed_by": None, "lifecycle_id": c.lifecycle_id,
            "impact": _impact_spec(c.impact), "readiness": default_readiness(), "read_by": "parser"})
        add_event(con, c.item_id, now, "detected", source_id,
                  {**detail, **({"quote_source": source_id} if c.quote else {})})
        return "new"
    seeded = has_event(con, c.item_id, "seeded")
    changes: dict[str, list] = {}
    for f in TRACKED:
        new, old = getattr(c, f), row.get(f)
        if new is None or (f == "lifecycle_id" and old) or (f in ("title", "url") and seeded):
            continue
        if new != old:
            changes[f] = [old, new]
    text: dict = {}
    if not seeded and row.get("read_by") == "parser":
        if c.summary and c.summary != row.get("summary"):
            text["summary"] = c.summary
        for f in ("affects", "modules"):
            if getattr(c, f) and list(getattr(c, f)) != list(row.get(f) or []):
                text[f] = list(getattr(c, f))
    if c.quote and c.quote != row.get("quote") and _may_quote(con, row, source_id, seeded):
        text["quote"] = c.quote          # the source's own words; a seeded item gets them when a check first sees it
    if not changes and not text and not c.revised and not (c.status == "needs_review" and row["status"] == "detected"):
        return "unchanged"
    dates = {f: v for f, v in changes.items() if f in DATE_FIELDS}
    # A person's dates hold until a person accepts new ones, through every later poll, and so do dates waiting for
    # review; what the source says now becomes the proposal.
    held = bool(dates) and (bool(row.get("reviewed_by")) or open_proposal(con, c.item_id))
    proposal = {f: _iso(v[1]) for f, v in dates.items()} if held else None
    if held and len(dates) == len(changes) and not text and not c.revised:
        waiting = latest_proposal(con, c.item_id) or {}
        if all(waiting.get(f) == v for f, v in proposal.items()):
            return "unchanged"           # the same new dates again: the proposal already waits
    fields = {f: v[1] for f, v in changes.items() if not (held and f in DATE_FIELDS)}
    fields.update(text)
    if held or c.status == "needs_review":
        if row.get("status") != "dismissed":
            fields["status"] = "needs_review"
    if c.revised and row.get("status") == "confirmed" and not held:
        fields["status"] = "needs_review"
    if row.get("source_id") != source_id and not seeded and source_id != "seed":
        fields["source_id"] = source_id
    update_item(con, c.item_id, fields)
    if held:
        add_event(con, c.item_id, now, "source_changed", source_id,
                  {**detail, "proposed": proposal,
                   "note": "The source now gives different dates from the ones a person confirmed. They wait for "
                           "review." if row.get("reviewed_by") else
                           "The source now gives different dates while a proposal waits for review. They wait too."})
    add_event(con, c.item_id, now, "revised" if c.revised and not changes else "updated", source_id,
              {**detail, "changes": {f: v for f, v in changes.items() if not (held and f in DATE_FIELDS)} or None,
               **({"quote_source": source_id} if "quote" in text else {})})
    return "updated"


def _full_text(source_id: str | None) -> bool:
    s = SOURCES_BY_ID.get(source_id or "")
    return bool(s and s.full_text)


def quote_source(con, item_id: str) -> str | None:
    """The source whose words the item's quote is, as recorded when a check set it."""
    rows = con.execute("SELECT json_extract_string(detail, '$.quote_source') AS s FROM cw_item_event WHERE item_id = ? "
                       "AND json_extract_string(detail, '$.quote_source') IS NOT NULL ORDER BY ts DESC, rowid DESC "
                       "LIMIT 1", [item_id]).fetchall()
    return rows[0][0] if rows else None


def _may_quote(con, row: dict, source_id: str, seeded: bool) -> bool:
    """Whether a source's quote replaces the item's. A source that reads the full document outranks a listing, so the
    two never trade the quote back and forth; otherwise a quote changes only where its own source keeps it."""
    if not row.get("quote"):
        return True
    owner = quote_source(con, row["item_id"])
    if _full_text(source_id):
        return owner == source_id or not _full_text(owner)
    if seeded or _full_text(owner):
        return False
    return row.get("read_by") == "parser" and owner in (None, source_id)


def _impact_spec(spec: dict | None) -> dict:
    if not spec:
        return {"calc": None, "params": {}, "status": "not_applicable"}
    return {"calc": spec.get("calc"), "params": spec.get("params") or {}, "status": "pending", "stale": True}


# --- reader queue -------------------------------------------------------------------------------------------------------
def enqueue_read(con, item_id: str, now: dt.datetime, reason: str, read_url: str | None,
                 text_path: str | None = None) -> None:
    con.execute("INSERT INTO cw_read_queue VALUES (?,?,?,?,?,0,NULL,NULL) ON CONFLICT (item_id) DO UPDATE SET "
                "queued_ts = excluded.queued_ts, reason = excluded.reason, read_url = excluded.read_url, "
                "text_path = excluded.text_path, attempts = 0", [item_id, now, reason, read_url, text_path])


READ_RETRY_MINUTES, READ_RETRY_CAP_MINUTES = 10, 24 * 60


def read_queue(con, limit: int = 20, now: dt.datetime | None = None) -> list[dict]:
    """Queued items, fewest attempts first. With `now`, an item that failed waits 10 minutes, doubling with each
    attempt up to a day, so an unavailable model isn't started again on every run."""
    where, args = "", [limit]
    if now is not None:
        where = ("WHERE q.attempts = 0 OR q.last_attempt_ts IS NULL OR q.last_attempt_ts + to_minutes(CAST(least(? * "
                 "pow(2, q.attempts - 1), ?) AS BIGINT)) <= ? ")
        args = [READ_RETRY_MINUTES, READ_RETRY_CAP_MINUTES, now, limit]
    return _rows(con, "SELECT q.*, i.source_id, i.title, i.url FROM cw_read_queue q JOIN cw_item i USING (item_id) "
                      f"{where}ORDER BY q.attempts, q.queued_ts LIMIT ?", args)


def dequeue_read(con, item_id: str) -> None:
    con.execute("DELETE FROM cw_read_queue WHERE item_id = ?", [item_id])


def note_read_attempt(con, item_id: str, now: dt.datetime, note: str) -> None:
    con.execute("UPDATE cw_read_queue SET attempts = attempts + 1, last_attempt_ts = ?, last_note = ? "
                "WHERE item_id = ?", [now, note, item_id])


# --- listing for the API and the events ---------------------------------------------------------------------------------
def list_items(con, *, date_from: dt.date | None = None, date_to: dt.date | None = None,
               family: list[str] | None = None, status: list[str] | None = None, kind: list[str] | None = None,
               source: list[str] | None = None, module: list[str] | None = None, q: str | None = None,
               ids: list[str] | None = None, limit: int = 2000, include_undated: bool = False,
               lifecycle: str | None = None, order: str = "timeline") -> list[dict]:
    """Items with their source's family and name, filtered; order 'timeline' sorts by effective date (else
    publication), 'published' by publication date, the way a lifecycle reads."""
    where, params = [], []
    undated = (" OR (i.published_on IS NULL AND i.effective_on IS NULL AND i.comment_close_on IS NULL)"
               if include_undated else "")
    if date_from and date_to:
        where.append("(i.published_on BETWEEN ? AND ? OR i.effective_on BETWEEN ? AND ? "
                     f"OR i.comment_close_on BETWEEN ? AND ?{undated})")
        params += [date_from, date_to] * 3
    elif date_from:
        where.append("greatest(coalesce(i.published_on, DATE '1900-01-01'), coalesce(i.effective_on, DATE '1900-01-01'),"
                     " coalesce(i.comment_close_on, DATE '1900-01-01')) >= ?")
        params.append(date_from)
    elif date_to:
        where.append("least(coalesce(i.published_on, DATE '9999-12-31'), coalesce(i.effective_on, DATE '9999-12-31'),"
                     " coalesce(i.comment_close_on, DATE '9999-12-31')) <= ?")
        params.append(date_to)
    for col, values in (("s.family", family), ("i.status", status), ("i.kind", kind), ("i.source_id", source),
                        ("i.item_id", ids)):
        if values:
            where.append(f"list_contains(?, {col})")
            params.append(list(values))
    if module:
        where.append("list_has_any(from_json(i.modules, '[\"VARCHAR\"]'), ?)")
        params.append(list(module))
    if q:
        where.append("(i.title ILIKE ? OR i.summary ILIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    if lifecycle:
        where.append("i.lifecycle_id = ?")
        params.append(lifecycle)
    sort = ("coalesce(i.published_on, i.effective_on, i.comment_close_on), i.effective_on" if order == "published"
            else "coalesce(i.effective_on, i.published_on, i.comment_close_on)")
    sql = ("SELECT i.*, s.family, s.name AS source_name, s.method AS source_method FROM cw_item i "
           "LEFT JOIN cw_source s USING (source_id)" + (" WHERE " + " AND ".join(where) if where else "")
           + f" ORDER BY {sort}, i.item_id LIMIT ?")
    rows = _rows(con, sql, params + [limit])
    return enrich(con, rows)


def enrich(con, rows: list[dict]) -> list[dict]:
    """Add what the history knows: origin, the latest note, LLM proposals, expected-event links, cache use."""
    if not rows:
        return rows
    ev = _rows(con, "SELECT item_id, ts, event, actor, detail FROM cw_item_event WHERE list_contains(?, item_id) "
                    "ORDER BY ts, rowid", [[r["item_id"] for r in rows]])
    by: dict[str, list] = {}
    for e in ev:
        by.setdefault(e["item_id"], []).append(e)
    for r in rows:
        history = by.get(r["item_id"], [])
        r["origin"] = ("template" if any(e["event"] == "expected_generated" for e in history) else
                       "seed" if any(e["event"] == "seeded" for e in history) else "check")
        notes = [e["detail"].get("note") for e in history if isinstance(e["detail"], dict) and e["detail"].get("note")]
        r["note"] = notes[-1] if notes else None
        proposed = None
        for e in history:                    # in event order: a review settles what was proposed before it
            d = e["detail"] if isinstance(e["detail"], dict) else {}
            if e["event"] == "review":
                proposed = None
            elif e["event"] in ("llm_read", "source_changed") and d.get("proposed"):
                proposed = d["proposed"]
        r["proposed"] = proposed if r.get("status") == "needs_review" else None
        r["confirmed_by"] = next((e["detail"].get("item_id") for e in reversed(history)
                                  if e["event"] == "confirmed_by"), None)
        r["confirms"] = [e["detail"].get("item_id") for e in history if e["event"] == "confirms"]
        llm = [e for e in history if e["event"] in ("llm_read", "llm_rejected", "llm_skipped")]
        r["llm"] = ({"event": llm[-1]["event"], "ts": llm[-1]["ts"], "cached": llm[-1]["detail"].get("cached"),
                     "model": llm[-1]["detail"].get("model"), "confidence": llm[-1]["detail"].get("confidence")}
                    if llm else None)
    from . import readiness  # noqa: PLC0415 - readiness reads the registry, which this module doesn't need

    readiness.derive(con, rows, by)
    return rows


def item_json(row: dict) -> dict:
    """An item as the API and the stream send it."""
    keys = ITEM_COLS + ("family", "source_name", "source_method", "origin", "note", "proposed", "confirmed_by",
                        "confirms", "llm", "readiness_receipts", "deployed_on")
    return db.jsonable({k: row.get(k) for k in keys if k in row})


def item_with_source(con, item_id: str) -> dict | None:
    rows = list_items(con, ids=[item_id], limit=1)
    return rows[0] if rows else None
