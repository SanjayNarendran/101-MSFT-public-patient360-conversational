"""System profile API (SPEC 5 and 5.2), read-only. Owner F1c.

GET /api/profile
    {"system": {system_id, name, short, about, states, timezone, regions [{region_id, name, state, hospitals}],
                public, valid_from, refreshed},
     "hospitals": [{hospital_id, ccn, name, short, city, state, address, zip, lat, lon, region, region_id, type, beds,
                    has_ld, nicu_level, trauma, emergency, campus_of, joined_on, services, public}],
     "payers": [{payer_id, name, short, kind, state, grouper, parent, pricing}],
     "service_lines": [...], "profiles": [{profile_id, name, active}], "source": "database" | "profile_file"}

    Hospital ids are short slugs (pinecrest, lakeshore, oakfield). Hospitals and payers come from the hospital and
    payer tables; while the database is missing, locked by a build or without this system's rows, they come from
    data/profiles/<system>.json, the file those tables are loaded from, and `database` says why. A hospital's
    `region` is the region's name and `region_id` its id. Every public figure keeps its value, source, url and as_of,
    and gains `date` (as_of) and `label`; a figure whose value is a breakdown (Medicare discharges by DRG) gives the
    total as `value` and the breakdown as `detail`. service_lines are the encounter table's values for this system,
    most used first, or the profile's list until encounters are built. system.timezone is the IANA zone the web shows
    clocks in (the profile's `timezone`, default America/New_York); the database's timestamps stay America/New_York.
"""
from __future__ import annotations

import duckdb
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db, paths
from ccc import profile as prof
from ccc.profile import load as profile_load

TYPES = {"Acute Care Hospitals": "Acute care", "Critical Access Hospitals": "Critical access"}


def _figure(key: str, fig):
    if not isinstance(fig, dict) or "value" not in fig:
        return fig
    out = {**fig, "label": fig.get("label") or prof.label(key),
           "date": fig.get("date") or fig.get("as_of") or fig.get("retrieved")}
    if isinstance(fig["value"], dict):
        out["detail"] = fig["value"]
        out["value"] = fig["value"].get("discharges_listed")
    return out


def _hospital(r: dict, regions: dict[str, dict]) -> dict:
    pub = r.get("public") or {}
    kind = (pub.get("hospital_type") or {}).get("value")
    return {
        "hospital_id": r["hospital_id"], "ccn": r.get("ccn"), "name": r.get("name"), "short": r.get("short"),
        "city": r.get("city"), "state": r.get("state"), "address": r.get("address"), "zip": r.get("zip"),
        "lat": r.get("lat"), "lon": r.get("lon"),
        "region": (regions.get(r.get("region")) or {}).get("name") or r.get("region"), "region_id": r.get("region"),
        "type": "Campus" if r.get("campus_of") else TYPES.get(kind, kind),
        "beds": r.get("beds"), "has_ld": r.get("has_ld"), "nicu_level": r.get("nicu_level"), "trauma": r.get("trauma"),
        "emergency": r.get("emergency"), "campus_of": r.get("campus_of"), "joined_on": r.get("joined_on"),
        "services": r.get("services") or {}, "public": {k: _figure(k, f) for k, f in pub.items()},
    }


def _payer(r: dict) -> dict:
    return {k: r.get(k) for k in ("payer_id", "name", "short", "kind", "state", "grouper", "parent", "pricing")}


def _service_lines(con, sid: str) -> list[str]:
    try:
        return [r["service_line"] for r in db.rows(
            "SELECT service_line, count(*) AS n FROM encounter WHERE service_line IS NOT NULL AND hospital_id IN "
            "(SELECT hospital_id FROM hospital WHERE system_id = ?) GROUP BY 1 ORDER BY n DESC, 1", [sid], con=con)]
    except duckdb.Error:
        return []


def _from_database(sid: str) -> tuple[list[dict], list[dict], list[str], dict | None]:
    """Hospital and payer rows plus service lines, or empty lists and the reason the file has to stand in."""
    try:
        with db.reader() as con:
            have = set(db.tables(con))
            if not {"hospital", "payer"} <= have:
                return [], [], [], {"reason": "not_built", "message": "The hospital and payer tables aren't built; "
                                    "run build/build_reference.py --parts profile."}
            hosp = db.rows("SELECT * FROM hospital WHERE system_id = ?", [sid], con=con)
            if not hosp:
                return [], [], [], {"reason": "not_loaded", "message": f"The database has no hospitals for {sid}; "
                                    f"run build/ref_profile.py."}
            pay = db.rows("SELECT * FROM payer WHERE system_id = ?", [sid], con=con)
            lines = _service_lines(con, sid) if "encounter" in have else []
            return hosp, pay, lines, None
    except db.DatabaseUnavailable as e:
        return [], [], [], {"reason": e.reason, "message": e.message()}


def payload(system_id: str | None = None) -> dict:
    sid = system_id or paths.SYSTEM_ID
    p = prof.get(sid)
    hosp, pay, lines, why = _from_database(sid)
    if why:
        hosp, pay = profile_load.hospital_rows(p), profile_load.payer_rows(p)
    order = {h["hospital_id"]: i for i, h in enumerate(p["hospitals"])}
    hosp.sort(key=lambda r: (order.get(r["hospital_id"], len(order)), r["hospital_id"]))
    porder = {x["payer_id"]: i for i, x in enumerate(p["payers"])}
    pay.sort(key=lambda r: (porder.get(r["payer_id"], len(porder)), r["payer_id"]))
    regions = {r["id"]: r for r in p.get("regions") or []}
    hospitals = [_hospital(r, regions) for r in hosp]
    out = {
        "system": {
            "system_id": sid, "name": p["name"], "short": p.get("short"), "about": p.get("about"),
            "states": p.get("states") or sorted({h["state"] for h in hospitals if h.get("state")}),
            "timezone": prof.timezone(profile=p),
            "regions": [{"region_id": r["id"], "name": r["name"], "state": r.get("state"),
                         "hospitals": sum(1 for h in hospitals if h["region_id"] == r["id"])} for r in regions.values()],
            "public": {k: _figure(k, f) for k, f in (p.get("public") or {}).items()},
            "valid_from": p.get("valid_from"), "refreshed": p.get("refreshed"),
        },
        "hospitals": hospitals,
        "payers": [_payer(r) for r in pay],
        "service_lines": lines or list(p.get("service_lines") or []),
        "profiles": [{**x, "active": x["profile_id"] == sid} for x in prof.available()],
        "source": "profile_file" if why else "database",
    }
    if why:
        out["database"] = why
    return out


def get_profile(_: Request) -> JSONResponse:
    sid = paths.SYSTEM_ID
    if not paths.profile_path(sid).exists():
        return JSONResponse({"error": "not_found", "message": f"No profile data/profiles/{sid}.json (CCC_SYSTEM)."},
                            status_code=404)
    return JSONResponse(db.jsonable(payload(sid)))


routes = [Route("/api/profile", get_profile, methods=["GET"])]
