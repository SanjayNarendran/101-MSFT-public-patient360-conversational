"""Module insight pages and the encounter list (SPEC 5 and 5.2), read-only. Owner P0.

GET /api/module/{module}?hospital=&payer=&from=&to=
    One module's page: headline parts, KPIs (each with its period, a comparison with the published figure and its
    source, or the Simulated tag; totals with receipts), the weekly trend, drivers by hospital, service line, payer
    and condition, worklist counts by status and action, the top encounters with links, and the planted patterns the
    page points to. Modules: inpatient, denials, quality, status, emergency, profee, outpatient, hcc, births,
    crossrecord.
GET /api/encounters?hospital=&module=&payer=&from=&to=&setting=&type=&direction=&status=&case=1&q=&sort=&limit=&offset=
    Encounters with their open finding counts and dollars. setting takes births for deliveries, newborns and prenatal
    visits together; type, module and direction keep encounters with such a finding; case=1 keeps the chart-level
    reference encounters; q matches a CSN prefix or a case id; sort is dollars (default), findings, date or csn;
    limit up to 500. The reference encounters come first. GET /api/encounter/{csn} (one encounter) is E1's
    (server/api_encounters.py).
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


def module(req: Request) -> JSONResponse:
    name = req.path_params["module"]
    if name not in views.MODULES:
        return _error(404, f"No module {name}. Modules: {', '.join(views.MODULES)}.")
    return _json(views.module_page(name, dict(req.query_params)))


def encounters(req: Request) -> JSONResponse:
    p = dict(req.query_params)
    if p.get("module") and p["module"] not in views.MODULES:
        return _error(400, f"module is one of {', '.join(views.MODULES)}.")
    try:
        int(p.get("limit") or 50), int(p.get("offset") or 0)
    except ValueError:
        return _error(400, "limit and offset are whole numbers.")
    return _json(views.encounters(p))


routes = [
    Route("/api/module/{module}", module, methods=["GET"]),
    Route("/api/encounters", encounters, methods=["GET"]),
]
