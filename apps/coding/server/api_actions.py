"""Actions API (SPEC 5), owner E2.

GET  /api/actions?state=&tier=&kind=&hospital=&module=&csn=&payer=&case=&target=&finding=&from=&to=&q=
                  &scope=demo&patient=<PAT_ID>
                  &limit=200&offset=0&order=attention|priority|updated|drafted|dollars|board&events=1
     {items: [action...], count, total, summary {by_state, by_tier, by_kind}, mode, now, blocked}. Each item is the
     SPEC 5.2 action (action_id, kind, tier, state, target_system, summary, payload, receipt, events) with csn,
     case_id, hospital, veto_until, veto_seconds_left, waiting_on, next_step, retry_with, dollars, priority and more,
     and its Epic view (DEMO.md): epic_action, epic_step, pat_id, episode_id, har, csn, claim_id, finding_id (the main
     one of finding_ids), who_acts, status_label, verbs (what a person can do now), due {date, label}, p360_url
     (Patient 360's Coding tab at the finding) and worklist_url. scope=demo keeps the actions on the five demo
     patients (CCC_DEMO_PATIENTS); patient= keeps one patient's.
     Filters take comma-separated values; from and to (YYYY-MM-DD) bound each action's last activity. Without any
     filter or order the page is the board the agent's strips draw (order=board): half of it the decisions waiting (the
     reference cases first, then by the agent's ranking), a fifth what is in flight, the rest what landed, newest
     first, a group short of its share filled by the others; offset pages on through the board without repeats;
     total and summary still count every action.
GET  /api/actions/blocked     drafts the checks stopped (a query that fails the 2026 AHIMA/ACDIS template)
GET  /api/actions/{id}        the action with its events, connector calls, scheduled answers, findings and links
POST /api/actions/{id}/approve | withdraw | submit (or send) | retry | reverse
     Optional JSON body {"by": "...", "role": "...", "reason": "...", "fix": {...}} and Idempotency-Key header (a
     repeated key returns the first answer without acting twice). Answers {action_id, state, ts, detail, action} and,
     for reverse, `created` (the reversing action). 404 unknown action, 409 a transition the state machine or a
     dependency doesn't allow, with {error, message, state}.
GET  /api/mode                {mode: approval|auto, pace, veto_seconds, veto_windows, policy, ...}
POST /api/mode                {"mode": "auto" | "approval", "pace": "demo" | "real", "by": "..."}
POST /api/actions/tick        one scheduler pass now (the server also runs it every second as the job `actions`)

Every transition writes an action_event and goes out on /api/stream as `event: action` with
{action_id, state, ts, detail, kind, tier, csn, veto_until} (`new: true` for an action the agent just drafted);
finding status changes go out as `finding`, mode changes as `mode`.
"""
from __future__ import annotations

import asyncio
import json

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db
from ccc.actions import engine, states
from ccc.actions.lifecycle import Blocked
from sse import register_job

register_job("actions", engine.tick, 1.0)


def _json(payload, status: int = 200) -> JSONResponse:
    return JSONResponse(db.jsonable(payload), status_code=status)


def _fail(status: int, error: str, message: str, **extra) -> JSONResponse:
    return _json({"error": error, "message": message, **extra}, status)


def _csv(req: Request, key: str) -> list[str] | None:
    raw = req.query_params.get(key)
    return [v.strip() for v in raw.split(",") if v.strip()] if raw else None


async def _body(req: Request) -> dict:
    raw = await req.body()
    if not raw:
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def list_actions(req: Request) -> JSONResponse:
    q = req.query_params
    try:
        limit = min(max(int(q.get("limit") or 200), 1), 5000)
        offset = max(int(q.get("offset") or 0), 0)
    except ValueError:
        return _fail(400, "bad_request", "limit and offset are whole numbers.")
    filters = {k: _csv(req, k) for k in (*engine.FILTERS, "scope", "patient")}
    with_events = q.get("events", "1").lower() not in ("0", "false", "no")
    # Without a filter or an order the list is the board the strips draw: a share of the page per group.
    plain = not any(filters.values()) and not any(q.get(k) for k in ("from", "to", "q", "finding", "order"))
    try:
        res = await asyncio.to_thread(engine.list_actions, filters, q.get("from"), q.get("to"), q.get("q"),
                                      q.get("finding"), limit, offset, "board" if plain else q.get("order") or "attention",
                                      with_events)
    except ValueError as e:
        return _fail(400, "bad_request", f"from and to are dates such as 2026-12-14 ({e}).")
    return _json(res)


async def blocked(_: Request) -> JSONResponse:
    rows = await asyncio.to_thread(engine.blocked_drafts)
    return _json({"items": rows, "count": len(rows)})


async def get_action(req: Request) -> JSONResponse:
    a = await asyncio.to_thread(engine.get_action, req.path_params["action_id"])
    if a is None:
        return _fail(404, "not_found", f"No action {req.path_params['action_id']}.")
    return _json(a)


async def act(req: Request) -> JSONResponse:
    action_id, verb = req.path_params["action_id"], req.path_params["verb"]
    verb = "submit" if verb == "send" else verb
    if verb not in states.VERBS:
        return _fail(404, "not_found", f"No verb {verb}; use {', '.join(states.VERBS)}.")
    body = await _body(req)
    key = req.headers.get("idempotency-key") or body.get("idempotency_key")
    try:
        res = await asyncio.to_thread(engine.act, action_id, verb, body.get("by"), body.get("role"),
                                      body.get("reason"), key, body.get("fix"))
    except engine.NotFound:
        return _fail(404, "not_found", f"No action {action_id}.")
    except Blocked as e:
        return _json(e.payload(), 409)
    except states.IllegalTransition as e:
        return _json(e.payload(), 409)
    return _json(res)


async def mode(req: Request) -> JSONResponse:
    if req.method == "POST":
        body = await _body(req)
        try:
            if body.get("pace"):
                await asyncio.to_thread(engine.set_pace, body["pace"], body.get("by"))
            if body.get("mode"):
                await asyncio.to_thread(engine.set_mode, str(body["mode"]).lower(), body.get("by"))
            elif not body.get("pace"):
                return _fail(400, "bad_request", 'Send {"mode": "approval"} or {"mode": "auto"}.')
        except ValueError as e:
            return _fail(400, "bad_request", str(e))
    return _json(await asyncio.to_thread(engine.mode_info))


async def tick(_: Request) -> JSONResponse:
    return _json(await asyncio.to_thread(engine.tick))


routes = [
    Route("/api/actions", list_actions),
    Route("/api/actions/blocked", blocked),
    Route("/api/actions/tick", tick, methods=["POST"]),
    Route("/api/actions/{action_id}", get_action),
    Route("/api/actions/{action_id}/{verb}", act, methods=["POST"]),
    Route("/api/mode", mode, methods=["GET", "POST"]),
]
