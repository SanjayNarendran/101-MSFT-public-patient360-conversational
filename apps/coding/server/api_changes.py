"""Change watch API (owner CW): upcoming changes from the publishers, refreshed by a background job.

    GET   /api/changes?from=&to=&family=&status=&kind=&source=&module=&q=&include_dismissed=
          items whose publication, effective or comment date falls in the range (default: six months back to twelve
          ahead) plus undated items, with counts. Each item carries family and source_name, origin (seed, template,
          check), note, proposed (dates held for review), confirmed_by and confirms (expected-event links), llm,
          readiness (four steps) with readiness_receipts (each step's basis), and deployed_on. readiness_windows is
          the same as GET /api/changes/readiness, whatever the list's filters.
    GET   /api/changes/readiness?from=&to=
          readiness summed per window over every change: the next cluster date (key: its date), the next 30 days
          (next30) and the last 6 months (in_effect), plus a custom window when from and to are given. Each window
          has key, label, from, to, scope, changes, not_ready, steps_done, steps_total, by_step and item_ids, and its
          steps done reconcile to one receipt per change (count, receipts).
    GET   /api/changes/plain?from=&to=
          the plain timeline for the Changes page, January 2025 to December 2028 by default: each change in plain
          words with its publisher, dates, status, the areas and roles it touches, its counted impact, the demo
          patients it touches, what we do and its readiness; with a summary, a glossary and when the sources were
          last checked.
    GET   /api/changes/sources
          every source: method, cadence, polling_allowed, last_checked_ts, last_status, last_error, next_check_ts,
          recent checks; the job's status.
    GET   /api/changes/{item_id}
          the item with its source, snapshot excerpt (around the quote), quote, lifecycle (every item sharing its
          lifecycle_id, in date order), impact (computed now), readiness and history.
    POST  /api/changes/check            {"source_id": "..."} checks one source now and answers with the result;
                                        without one, runs every due check in the background (202), or waits with
                                        {"wait": true}.
    POST  /api/changes/{item_id}/review {"action": "confirm" | "dismiss" | "edit", "by": "...", "effective_on": ...,
                                         "published_on": ..., "comment_close_on": ..., "note": "..."}
    PATCH /api/changes/{item_id}/readiness {"rule_drafted": true, ..., "by": "..."}
          answers with the item and readiness_windows, which the 'change' event carries too.

Changes and check results stream over /api/stream as 'change' and 'source' events.
"""
from __future__ import annotations

import asyncio
import datetime as dt

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db
from ccc.changewatch import config, impact, plain, readiness, runner, scheduler, snapshots, sources, store
from ccc.changewatch.config import READINESS_KEYS
from ccc.changewatch.dates import long_date, parse_date
from ccc.changewatch.normalize import excerpt, quote_in_text
from sse import jobs, publish, register_job, run_job, stopping

scheduler.STOP = stopping
register_job(scheduler.JOB_NAME, scheduler.job, scheduler.EVERY_SECONDS, budget_seconds=scheduler.BUDGET_SECONDS)
register_job(scheduler.READER_JOB_NAME, scheduler.reader_job, scheduler.READER_EVERY_SECONDS, run_at_start=False,
             budget_seconds=scheduler.READER_BUDGET_SECONDS)
_background: set[asyncio.Task] = set()


def _fail(message: str, status: int = 400, code: str = "bad_request") -> JSONResponse:
    return JSONResponse({"error": code, "message": message}, status_code=status)


def _csv(req: Request, key: str) -> list[str] | None:
    raw = req.query_params.get(key)
    return [v.strip() for v in raw.split(",") if v.strip()] if raw else None


class BadRequest(Exception):
    pass


def _date(value, field: str) -> dt.date | None:
    if value in (None, ""):
        return None
    d = parse_date(value)
    if d is None:
        raise BadRequest(f"{field} must be a date such as 2027-01-01.")
    return d


def _summary(items: list[dict], today: dt.date) -> dict:
    by: dict[str, dict[str, int]] = {"status": {}, "family": {}, "kind": {}}
    for it in items:
        for k in by:
            v = it.get(k) or "none"
            by[k][v] = by[k].get(v, 0) + 1
    soon = sorted((it for it in items if it.get("effective_on") and today <= it["effective_on"] <=
                   today + dt.timedelta(days=30) and it.get("status") != "dismissed"
                   and not (it.get("kind") == "expected" and it.get("status") == "confirmed")),
                  key=lambda it: it["effective_on"])
    return {"total": len(items), "needs_review": by["status"].get("needs_review", 0), "by_status": by["status"],
            "by_family": by["family"], "by_kind": by["kind"], "effective_next_30_days": len(soon),
            "next": [{"item_id": it["item_id"], "title": it["title"], "effective_on": it["effective_on"]}
                     for it in soon[:5]]}


def _windows_range(today: dt.date) -> tuple[dt.date, dt.date]:
    lo, hi = readiness.window_range(today)
    return lo, max(hi, config.horizon(today)[1])


def _readiness_windows(con, today: dt.date, date_from: dt.date | None = None, date_to: dt.date | None = None,
                       rows: list[dict] | None = None) -> list[dict]:
    """The standard readiness windows (and a custom one, with from and to), over every change, whatever the list's
    filters, so each view that shows readiness shows the same counts. rows, when given, already hold every change
    the windows can count."""
    lo, hi = _windows_range(today)
    if date_from and date_to:
        lo, hi = min(lo, date_from), max(hi, date_to)
    if rows is None:
        rows = store.list_items(con, date_from=lo, date_to=hi)
    out = readiness.windows(rows, today)
    if date_from and date_to:
        out.append(readiness.summarize(rows, "custom", f"{long_date(date_from)} to {long_date(date_to)}"
                                       if date_from != date_to else long_date(date_from), date_from, date_to, today))
    return out


def list_changes(req: Request) -> JSONResponse:
    try:
        today = config.now().date()
        lo, hi = config.horizon(today)
        date_from = _date(req.query_params.get("from"), "from") or lo
        date_to = _date(req.query_params.get("to"), "to") or hi
    except BadRequest as e:
        return _fail(str(e))
    status = _csv(req, "status")
    narrowed = any(req.query_params.get(k) for k in ("family", "status", "kind", "source", "module", "q"))
    w_lo, w_hi = _windows_range(today)
    with db.reader() as con:
        rows = store.list_items(con, date_from=date_from, date_to=date_to, family=_csv(req, "family"), status=status,
                                kind=_csv(req, "kind"), source=_csv(req, "source"), module=_csv(req, "module"),
                                q=req.query_params.get("q"), include_undated=True)
        # The list's own rows serve the windows when nothing narrows them; else the windows read every change.
        whole = not narrowed and date_from <= w_lo and date_to >= w_hi
        windows = _readiness_windows(con, today, rows=rows if whole else None)
    if not status and req.query_params.get("include_dismissed", "") not in ("1", "true", "yes"):
        rows = [r for r in rows if r.get("status") != "dismissed"]
    items = [store.item_json(r) for r in rows]
    return JSONResponse(db.jsonable({"today": today, "from": date_from, "to": date_to, "count": len(items),
                                     "summary": _summary(rows, today), "readiness_windows": windows,
                                     "items": items}))


def readiness_windows(req: Request) -> JSONResponse:
    """GET /api/changes/readiness[?from=&to=]: readiness summed per window, with each window's scope named."""
    try:
        today = config.now().date()
        date_from = _date(req.query_params.get("from"), "from")
        date_to = _date(req.query_params.get("to"), "to")
        if (date_from is None) != (date_to is None):
            raise BadRequest("Give both from and to, or neither.")
        if date_from and date_to and date_to < date_from:
            raise BadRequest("to comes before from.")
    except BadRequest as e:
        return _fail(str(e))
    with db.reader() as con:
        windows = _readiness_windows(con, today, date_from, date_to)
    return JSONResponse(db.jsonable({"today": today, "windows": windows}))


def plain_changes(req: Request) -> JSONResponse:
    """GET /api/changes/plain?from=&to=: the plain timeline for the Changes page (ccc.changewatch.plain)."""
    try:
        today = config.now().date()
        date_from = _date(req.query_params.get("from"), "from") or plain.WINDOW[0]
        date_to = _date(req.query_params.get("to"), "to") or plain.WINDOW[1]
        if date_to < date_from:
            raise BadRequest("to comes before from.")
    except BadRequest as e:
        return _fail(str(e))
    with db.reader() as con:
        out = plain.build(con, today, date_from, date_to)
        checked = plain.last_checked(con)
    job = jobs.get(scheduler.JOB_NAME)
    return JSONResponse(db.jsonable({"today": today, "from": date_from, "to": date_to,
                                     "last_checked": {**checked, "job": job.status() if job else None},
                                     "summary": out["summary"], "glossary": plain.GLOSSARY,
                                     "items": out["items"]}))


def change_sources(_: Request) -> JSONResponse:
    with db.reader() as con:
        rows = store.source_rows(con)
        checks = store._rows(con, "SELECT source_id, started_ts, finished_ts, status, http_status, error, items_new, "
                                  "items_updated, requests FROM (SELECT *, row_number() OVER (PARTITION BY source_id "
                                  "ORDER BY finished_ts DESC) AS n FROM cw_check) WHERE n <= 5 ORDER BY finished_ts DESC")
        counts = dict(con.execute("SELECT source_id, count(*) FROM cw_item GROUP BY source_id").fetchall())
    recent: dict[str, list] = {}
    for c in checks:
        recent.setdefault(c.pop("source_id"), []).append(c)
    out = []
    for r in rows:
        s = sources.BY_ID.get(r["source_id"])
        out.append({**r, "parser": s.parser if s else None, "note": s.note if s else None,
                    "trust_validators": s.trust_validators if s else None, "llm_allowed": s.llm_allowed if s else None,
                    "crawl_delay": s.crawl_delay if s else None, "items": counts.get(r["source_id"], 0),
                    "recent_checks": recent.get(r["source_id"], [])})
    by_status: dict[str, int] = {}
    for r in rows:
        k = r.get("last_status") or "not_checked"
        by_status[k] = by_status.get(k, 0) + 1
    job = jobs.get(scheduler.JOB_NAME)
    return JSONResponse(db.jsonable({"count": len(out), "by_status": by_status,
                                     "job": job.status() if job else None, "sources": out}))


def _snapshot_text(con, row: dict, history: list[dict]) -> tuple[str | None, str | None]:
    """The snapshot text that holds the item's quote: the one the LLM read, the one the check stored, or the
    source's latest. Without a quote found in it, no excerpt is shown, since a source's snapshot can cover many
    items."""
    quote = row.get("quote")
    tried: list[str] = []
    for e in reversed(history):
        d = e.get("detail") or {}
        if e["event"] == "llm_read" and d.get("snapshot_path"):
            tried.append(d["snapshot_path"])
        if e["event"] in ("detected", "updated", "revised") and d.get("snapshot_sha256"):
            snap = store.snapshot_by_sha(con, d["snapshot_sha256"])
            if snap:
                tried.append(snap["path"])
    last = store.last_snapshot(con, row["source_id"])
    if last:
        tried.append(last["path"])
    for path in tried:
        text = snapshots.read_text(path)
        if text and quote and quote_in_text(quote, text):
            return text, path
    return None, (tried[0] if tried else None)


def change_detail(req: Request) -> JSONResponse:
    iid = req.path_params["item_id"]
    now = config.now()
    with db.reader() as con:
        row = store.item_with_source(con, iid)
        if row is None:
            return _fail(f"There's no change {iid}.", 404, "not_found")
        history = store.events(con, iid)
        lifecycle = ([store.item_json(r) for r in store.list_items(con, lifecycle=row["lifecycle_id"],
                                                                     order="published")]
                     if row.get("lifecycle_id") else [])
        text, path = _snapshot_text(con, row, history)
        stored = row.get("impact") or {}
        current = (stored.get("status") and not stored.get("stale")
                   and store.get_state(con, impact.STATE_KEY) == impact.signature(con))
        fresh = stored if current else impact.compute(con, row, now)
        src = store.source_row(con, row["source_id"]) or {}
        linked = {}
        for other in filter(None, [row.get("confirmed_by"), *(row.get("confirms") or [])]):
            o = store.get_item(con, other)
            if o:
                linked[other] = {"title": o["title"], "kind": o["kind"], "status": o["status"],
                                 "published_on": o["published_on"], "effective_on": o["effective_on"]}
    s = sources.BY_ID.get(row["source_id"])
    seeded = next((e["detail"] for e in history if e["event"] == "seeded"), None)
    return JSONResponse(db.jsonable({
        **store.item_json(row),
        "impact": fresh,
        "readiness": row.get("readiness") or store.default_readiness(),
        "snapshot": {"path": path, "excerpt": excerpt(text, row.get("quote")) if text else None},
        "source": {**src, "note": s.note if s else None, "llm_allowed": s.llm_allowed if s else None},
        "lifecycle": lifecycle, "linked": linked, "evidence": (seeded or {}).get("evidence"),
        "history": history}))


async def change_check(req: Request) -> JSONResponse:
    body = {}
    if (await req.body()).strip():
        try:
            body = await req.json()
        except ValueError:
            return _fail("Send a JSON body, or none.")
    sid = body.get("source_id") or req.query_params.get("source_id")
    if sid:
        if sid not in sources.BY_ID:
            return _fail(f"There's no source {sid}.", 404, "not_found")
        result = await asyncio.to_thread(scheduler.check_one, sid)
        return JSONResponse(db.jsonable(result), status_code=409 if result.get("status") == "busy" else 200)
    due = await asyncio.to_thread(runner.due)
    if body.get("wait") or req.query_params.get("wait") in ("1", "true", "yes"):
        status = await run_job(scheduler.JOB_NAME)
        return JSONResponse(db.jsonable({"started": True, "due": due, "job": status}))
    task = asyncio.create_task(run_job(scheduler.JOB_NAME))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return JSONResponse({"started": True, "due": due, "count": len(due),
                         "message": f"Checking {len(due)} due sources; each result appears as its check finishes."},
                        status_code=202)


def _apply_review(iid: str, body: dict, now: dt.datetime) -> tuple[int, dict]:
    action = (body.get("action") or "").lower()
    if action not in ("confirm", "dismiss", "edit"):
        raise BadRequest("action must be confirm, dismiss or edit.")
    who = str(body.get("by") or "reviewer")[:80]
    dates = {f: _date(body.get(f), f) for f in store.DATE_FIELDS if f in body}
    if action == "edit" and not dates:
        raise BadRequest("An edit gives at least one of published_on, effective_on and comment_close_on.")
    with db.writer() as con:
        row = store.item_with_source(con, iid)
        if row is None:
            return 404, {"error": "not_found", "message": f"There's no change {iid}."}
        fields: dict = {"reviewed_by": who}
        applied = None
        if action == "dismiss":
            fields["status"] = "dismissed"
        else:
            fields["status"] = "confirmed"
            if action == "confirm" and not dates and row.get("proposed"):
                applied = {k: parse_date(v) for k, v in row["proposed"].items() if k in store.DATE_FIELDS}
                applied.update({k: list(v) for k, v in row["proposed"].items() if k in ("affects", "modules")})
                fields.update(applied)
            fields.update(dates)
        pub = fields.get("published_on", row.get("published_on"))
        warnings = []
        eff, cc = fields.get("effective_on", row.get("effective_on")), fields.get("comment_close_on", row.get("comment_close_on"))
        if pub and eff and eff < pub:
            warnings.append(f"The effective date {long_date(eff)} comes before publication on {long_date(pub)}.")
        if pub and cc and cc <= pub:
            warnings.append(f"Comments close on {long_date(cc)}, before publication on {long_date(pub)}.")
        store.update_item(con, iid, fields)     # new dates or scope leave the impact stale; it's counted after this
        store.add_event(con, iid, now, "review", who, {"action": action, "dates": dates or None,
                                                        "applied_proposal": applied, "note": body.get("note"),
                                                        "warnings": warnings or None})
        full = store.item_with_source(con, iid)
    item = store.item_json(full)
    publish("change", {"action": "reviewed", "item": item})
    return 200, {**item, "warnings": warnings}


async def change_review(req: Request) -> JSONResponse:
    try:
        body = await req.json()
    except ValueError:
        return _fail("Send a JSON body with an action.")
    try:
        status, payload = await asyncio.to_thread(_apply_review, req.path_params["item_id"], body or {}, config.now())
    except BadRequest as e:
        return _fail(str(e))
    if status == 200 and (payload.get("impact") or {}).get("stale"):
        task = asyncio.create_task(asyncio.to_thread(scheduler.recount_now))   # outside the request and its writer
        _background.add(task)
        task.add_done_callback(_background.discard)
    return JSONResponse(db.jsonable(payload), status_code=status)


def _apply_readiness(iid: str, body: dict, now: dt.datetime) -> tuple[int, dict]:
    who = str(body.pop("by", None) or "reviewer")[:80]
    unknown = [k for k in body if k not in READINESS_KEYS]
    if unknown:
        raise BadRequest(f"Readiness has no {', '.join(unknown)}; use {', '.join(READINESS_KEYS)}.")
    if not body or any(not isinstance(v, bool) for v in body.values()):
        raise BadRequest("Send one or more readiness steps with true or false.")
    with db.writer() as con:
        row = store.get_item(con, iid)
        if row is None:
            return 404, {"error": "not_found", "message": f"There's no change {iid}."}
        readiness = {**store.default_readiness(), **(row.get("readiness") or {})}
        changed = {k: [readiness[k], v] for k, v in body.items() if readiness[k] != v}
        readiness.update(body)
        store.update_item(con, iid, {"readiness": readiness})
        if changed:
            store.add_event(con, iid, now, "readiness", who, {"changes": changed})
        full = store.item_with_source(con, iid)
        windows = _readiness_windows(con, now.date())
    item = store.item_json(full)
    if changed:
        publish("change", {"action": "readiness", "item": item, "readiness_windows": db.jsonable(windows)})
    return 200, {**item, "readiness_windows": windows}


async def change_readiness(req: Request) -> JSONResponse:
    try:
        body = await req.json()
    except ValueError:
        return _fail("Send a JSON body such as {\"rule_drafted\": true}.")
    if not isinstance(body, dict):
        return _fail("Send a JSON object.")
    try:
        status, payload = await asyncio.to_thread(_apply_readiness, req.path_params["item_id"], dict(body),
                                                  config.now())
    except BadRequest as e:
        return _fail(str(e))
    return JSONResponse(db.jsonable(payload), status_code=status)


routes = [
    Route("/api/changes", list_changes, methods=["GET"]),
    Route("/api/changes/sources", change_sources, methods=["GET"]),
    Route("/api/changes/check", change_check, methods=["POST"]),
    Route("/api/changes/readiness", readiness_windows, methods=["GET"]),
    Route("/api/changes/plain", plain_changes, methods=["GET"]),
    Route("/api/changes/{item_id}", change_detail, methods=["GET"]),
    Route("/api/changes/{item_id}/review", change_review, methods=["POST"]),
    Route("/api/changes/{item_id}/readiness", change_readiness, methods=["PATCH"]),
]
