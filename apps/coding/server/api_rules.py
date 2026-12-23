"""Rules and versions API (SPEC 5), read-only.

GET /api/rules?module=&kind=&status=&from=&to=&on=&mode=
    Every rule (module filter includes module 'all') with its versions and their clocks; bodies are left out. from/to
    keep versions whose validity overlaps [from, to). Each version says whether it is the one in force on `on`
    (default today) under `mode` (reproduce, the default, or reprice).
GET /api/rules/impact?rule_id=&version=     or   ?version_id=
    What the registered impact calculator says a rule version (or a version) would change; `available` is false until
    an engine registers one. Totals come with `receipts` (tools/reconcile_check.py).
GET /api/rules/{rule_id}
    The rule with every version: both clocks, local dates, body and tests.
GET /api/rules/{rule_id}/diff?a=&b=
    Body and clock changes from version a to version b (default: the two latest).
GET /api/versions?family=&from=&to=&system=
    Versions of code sets and rules with both clocks and the system's local approval and deployment.
GET /api/versions/select?family=&date=&as_of=&mode=&version=&system=
    The version select_version picks, with how it was chosen.
"""
from __future__ import annotations

import datetime as dt

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db, paths, rules


def _json(payload, status: int = 200) -> JSONResponse:
    return JSONResponse(db.jsonable(payload), status_code=status)


def _error(status: int, message: str) -> JSONResponse:
    return _json({"error": {400: "bad_request", 404: "not_found"}.get(status, "error"), "message": message}, status)


def _date(req: Request, name: str) -> dt.date | None:
    value = req.query_params.get(name)
    return rules.to_date(value) if value else None


def _overlaps(v: dict, start: dt.date | None, end: dt.date | None) -> bool:
    if start and v.get("valid_to") and v["valid_to"] <= start:
        return False
    if end and v.get("valid_from") and v["valid_from"] >= end:
        return False
    return True


def list_rules(req: Request) -> JSONResponse:
    q = req.query_params
    try:
        start, end, on = _date(req, "from"), _date(req, "to"), _date(req, "on") or db.now().date()
    except ValueError as e:
        return _error(400, f"Dates are YYYY-MM-DD ({e}).")
    mode = q.get("mode") or "reproduce"
    if mode not in rules.MODES:
        return _error(400, f"mode is reproduce or reprice, not {mode}.")
    module, kind, status = q.get("module") or None, q.get("kind") or None, q.get("status") or None
    with db.reader() as con:
        found = rules.list_rules(module=module, kind=kind, system_id=q.get("system"), con=con)
        in_force = {(r["rule_id"], r["version"]) for r in rules.rules_for(module or "all", on, mode=mode, kind=kind,
                                                                          system_id=q.get("system"), con=con)}
    out = []
    for rule in found:
        vs = [v for v in rule["versions"] if _overlaps(v, start, end) and (not status or v["status"] == status)]
        if not vs:
            continue
        for v in vs:
            v["in_force"] = (rule["rule_id"], v["version"]) in in_force
        out.append({**rule, "versions": vs})
    return _json({"rules": out, "count": len(out), "on": on, "mode": mode})


def get_rule(req: Request) -> JSONResponse:
    rule_id = req.path_params["rule_id"]
    with db.reader() as con:
        h = rules.history(rule_id, system_id=req.query_params.get("system"), con=con)
    if not h:
        return _error(404, f"No rule {rule_id}.")
    return _json(h)


def diff_rule(req: Request) -> JSONResponse:
    rule_id = req.path_params["rule_id"]
    a, b = req.query_params.get("a"), req.query_params.get("b")
    with db.reader() as con:
        h = rules.history(rule_id, con=con)
        if not h:
            return _error(404, f"No rule {rule_id}.")
        names = [v["version"] for v in h["versions"]]
        if not a or not b:
            if len(names) < 2:
                return _error(400, f"{rule_id} has {len(names)} version; a diff needs two.")
            a, b = a or names[-2], b or names[-1]
        try:
            return _json(rules.diff(rule_id, a, b, con=con))
        except KeyError as e:
            return _error(404, str(e).strip("'\""))


def rule_impact(req: Request) -> JSONResponse:
    q = req.query_params
    if not q.get("rule_id") and not q.get("version_id"):
        return _error(400, "Give rule_id (and version) or version_id.")
    try:
        return _json(rules.impact(rule_id=q.get("rule_id"), version=q.get("version"), version_id=q.get("version_id"),
                                  system_id=q.get("system")))
    except KeyError as e:
        return _error(404, str(e).strip("'\""))


def list_versions(req: Request) -> JSONResponse:
    q = req.query_params
    try:
        start, end = _date(req, "from"), _date(req, "to")
    except ValueError as e:
        return _error(400, f"Dates are YYYY-MM-DD ({e}).")
    with db.reader() as con:
        vs = rules.versions(q.get("family") or None, system_id=q.get("system"), con=con)
    vs = [v for v in vs if _overlaps(v, start, end)]
    families: dict[str, int] = {}
    for v in vs:
        families[v["family"]] = families.get(v["family"], 0) + 1
    return _json({"versions": vs, "count": len(vs), "families": families, "system": q.get("system") or paths.SYSTEM_ID})


def select(req: Request) -> JSONResponse:
    q = req.query_params
    if not q.get("family") or not q.get("date"):
        return _error(400, "Give family and date (YYYY-MM-DD), and optionally as_of, mode and version.")
    try:
        with db.reader() as con:
            v = rules.select_version(q["family"], q["date"], as_of=q.get("as_of") or None,
                                     mode=q.get("mode") or "reproduce", version_id=q.get("version") or None,
                                     system_id=q.get("system") or None, con=con)
    except KeyError as e:
        return _error(404, str(e).strip("'\""))
    except ValueError as e:
        return _error(400, str(e))
    if v is None:
        return _error(404, f"No {q['family']} version applies to {q['date']} under these clocks.")
    return _json(v)


routes = [
    Route("/api/rules", list_rules),
    Route("/api/rules/impact", rule_impact),
    Route("/api/rules/{rule_id}", get_rule),
    Route("/api/rules/{rule_id}/diff", diff_rule),
    Route("/api/versions", list_versions),
    Route("/api/versions/select", select),
]
