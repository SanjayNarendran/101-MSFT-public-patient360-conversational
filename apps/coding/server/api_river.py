"""The gap river and headlines (SPEC 5 and 5.2), read-only. Owner P0.

GET /api/river?measure=count|dollars|quality&hospital=&module=&payer=&from=&to=
    Nodes and links of the gap river: settings (inpatient, observation, emergency, outpatient_surgery, clinic, births)
    flow to evidence, documented, coded and reported, and each leak branches off at its stage (no_doc, not_coded,
    vague, unsupported, invalid, level, status, poa, mismatch). `value` is the requested measure and `values` carries
    all three; leaks carry their finding types, direction, by_setting and by_hospital breakdowns, `amount` and `count`
    with receipts by hospital, the top 10 encounters and `more`. Level and status come as two links, up and down.
    The no_doc leak also carries `if_answered`: what its open queries would add if providers confirm them
    ({amount, receipts by hospital, queries, open_queries, by_setting, conditional, note}), never part of its value,
    a gate or a total.
    Top-level `total` and `receipts` (one per leak), `encounters`, `with_findings` and `with_quality_findings`
    (encounters whose findings move a quality measure entry), a headline with parts, and `as_of`: the claims
    discharged 1 to 8 October 2026 that reproduce on CMS-1849-FR and reprice on CMS-1849-CN, with daily receipts.
GET /api/headline?module=&hospital=&payer=&from=&to=
    The headline sentence as parts ({"text"} and {"key", "value", "format", "tone", "total", "receipts"}), eyebrow,
    tags and lede for the system or a module. When open queries have a price if answered, a closing part
    (key if_answered, conditional true) says what they could add; it is never summed with missed or unsupported.

Every number with receipts equals their sum to the cent (tools/reconcile_check.py). Percent values are in percent
units. Patients and encounters are Simulated.
"""
from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db
from ccc.synth import population_views as views


def _json(payload, status: int = 200) -> JSONResponse:
    return JSONResponse(db.jsonable(payload), status_code=status)


def _error(status: int, message: str) -> JSONResponse:
    return _json({"error": {400: "bad_request", 404: "not_found"}.get(status, "error"), "message": message}, status)


def _params(req: Request) -> dict:
    return {k: v for k, v in req.query_params.items()}


def _check(p: dict) -> tuple[int, str] | None:
    m = p.get("module")
    if m and m not in views.MODULES:  # an unknown module is a resource that doesn't exist, as /api/module/{module}
        return 404, f"No module {m}; modules are {', '.join(views.MODULES)}."
    for k in ("from", "to"):
        v = p.get(k)
        if v and (len(v) < 10 or v[4] != "-" or v[7] != "-"):
            return 400, f"{k} is a date, YYYY-MM-DD."
    return None


def river(req: Request) -> JSONResponse:
    p = _params(req)
    problem = _check(p)
    if problem:
        return _error(*problem)
    if p.get("measure") and p["measure"] not in ("count", "dollars", "quality"):
        return _error(400, "measure is count, dollars or quality.")
    return _json(views.river(p))


def headline(req: Request) -> JSONResponse:
    p = _params(req)
    problem = _check(p)
    if problem:
        return _error(*problem)
    return _json(views.headline(p))


routes = [
    Route("/api/river", river, methods=["GET"]),
    Route("/api/headline", headline, methods=["GET"]),
]
