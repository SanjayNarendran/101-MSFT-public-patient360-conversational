"""GET /api/health: whether the server and its data are ready, when the data was built, how fresh it is, table sizes,
and `paths`: every API route mounted right now as {method, path, module}, with path parameters as {name}
(for example GET /api/rules/{rule_id}). The web client checks it to skip views whose routes aren't built yet.
`background` gives each job's last run, duration, next run, skipped ticks and runs over budget; `database.access`
how this process reaches the database (the shared instance, writer timings, any build's lease); `schemas` what the
startup schema pass did.

Always answers 200 while the server runs; `status` says how the data stands:
    ok            the database opens and has tables
    no_database   data/coding.duckdb hasn't been built (run build/all.py)
    busy          a build holds the database's lock; data routes answer 503 until it finishes
    not_built     the database exists and has no tables yet
    degraded      the data is there and a route module failed to load (see `modules`)
"""
from __future__ import annotations

import datetime as dt
import json
import os

import duckdb
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.applications import Starlette
from starlette.routing import BaseRoute, Mount, Route

import sse
from ccc import db, paths

FRESHNESS_SQL = {
    "encounters": "SELECT min(admit_ts) AS first_admit, max(admit_ts) AS last_admit, max(discharge_ts) AS last_discharge, "
                  "count(*) AS count FROM encounter",
    "changewatch": "SELECT max(last_checked_ts) AS last_checked, count(*) AS sources, "
                   "count(*) FILTER (WHERE last_status = 'failed') AS failing FROM cw_source",
    "rules": "SELECT max(recorded_at) AS last_recorded, count(*) AS versions FROM version",
}


def _mtime(p) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(os.path.getmtime(p), db.TZ).replace(tzinfo=None, microsecond=0)
    except OSError:
        return None


def reference_freshness() -> dict:
    """Downloads listed in data/reference/MANIFEST.json: how many, and the oldest and newest fetch."""
    if not paths.MANIFEST.exists():
        return {"files": 0, "manifest": False}
    try:
        doc = json.loads(paths.MANIFEST.read_text())
    except ValueError:
        return {"files": 0, "manifest": True, "error": "MANIFEST.json isn't valid JSON"}
    entries = doc.get("files", []) if isinstance(doc, dict) and "files" in doc else (
        list(doc.values()) if isinstance(doc, dict) else doc)
    fetched = sorted(str(e.get("fetched_at")) for e in entries if isinstance(e, dict) and e.get("fetched_at"))
    return {"files": len(entries), "manifest": True, "oldest_fetch": fetched[0] if fetched else None,
            "newest_fetch": fetched[-1] if fetched else None}


def api_paths(app: Starlette) -> list[dict]:
    """Every API route the app has mounted: {method, path, module}, sorted by path. HEAD (added for GET) is left out."""
    def walk(routes: list[BaseRoute], prefix: str = "") -> list[dict]:
        out = []
        for r in routes:
            if isinstance(r, Mount):
                out += walk(r.routes, prefix + r.path)
            elif isinstance(r, Route) and (prefix + r.path).startswith("/api/"):
                module = getattr(r.endpoint, "__module__", None)
                out += [{"method": m, "path": prefix + r.path, "module": module}
                        for m in sorted(r.methods or []) if m != "HEAD"]
        return out
    return sorted(walk(list(app.routes)), key=lambda x: (x["path"], x["method"]))


def background() -> dict:
    """Each background job: when it last ran, how long it took, when it runs next, and what it skipped or overran."""
    out = []
    for j in sse.jobs.status():
        out.append({"name": j["name"], "every_s": j["every_seconds"], "budget_s": j["budget_seconds"],
                    "last_run": j["last_started"], "duration_s": j["last_seconds"], "max_duration_s": j["max_seconds"],
                    "next_run": j["next_run"], "running": j["running"], "scheduled": j["scheduled"], "runs": j["runs"],
                    "skipped": j["skipped"], "over_budget": j["over_budget"], "failures": j["failures"],
                    "last_ok": j["last_ok"], "last_error": j["last_error"]})
    return {"enabled": sse.jobs.enabled(), "jobs": out}


def table_counts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables "
                                       "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' ORDER BY 1").fetchall()]
    return {n: con.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}


def snapshot(app: Starlette | None = None) -> dict:
    path = db.current_path()
    exists = path.exists()
    out: dict = {
        "status": "ok",
        "now": db.now(),
        "server": {"started": sse.runtime["started"], "pid": os.getpid(), "port": paths.PORT,
                   "routes": sse.runtime["routes"], "system": paths.SYSTEM_ID},
        "database": {"path": str(path.relative_to(paths.REPO)) if path.is_relative_to(paths.REPO) else str(path),
                     "exists": exists, "bytes": path.stat().st_size if exists else 0, "modified": _mtime(path),
                     "access": db.serving()},
        "build": {"built_at": None, "steps": []},
        "freshness": {"reference": reference_freshness()},
        "tables": {},
        "modules": dict(sse.runtime["modules"]),
        "jobs": sse.jobs.status(),
        "background": background(),
        "schemas": sse.runtime.get("schemas"),
        "stream": sse.hub.status(),
        "web": {"built": (paths.WEB_DIST / "index.html").exists(), "modified": _mtime(paths.WEB_DIST / "index.html")},
        "paths": api_paths(app) if app is not None else [],
    }
    if not exists:
        out["status"], out["message"] = "no_database", db.DatabaseUnavailable("missing", path).message()
        return out
    try:
        with db.reader(wait=0.3) as con:
            out["tables"] = table_counts(con)
            if "build_log" in out["tables"]:
                steps = db.rows("SELECT step, status, seconds, finished_ts FROM build_log QUALIFY row_number() OVER "
                                "(PARTITION BY step ORDER BY finished_ts DESC) = 1 ORDER BY finished_ts", con=con)
                out["build"]["steps"] = steps
                ok = [s["finished_ts"] for s in steps if s["status"] == "ok" and s["finished_ts"]]
                out["build"]["built_at"] = max(ok) if ok else None
            for key, sql in FRESHNESS_SQL.items():
                try:
                    out["freshness"][key] = db.rows(sql, con=con)[0]
                except duckdb.CatalogException:
                    out["freshness"][key] = None
    except db.DatabaseUnavailable as e:
        out["status"], out["message"] = "busy", e.message()
        return out
    out["build"]["built_at"] = out["build"]["built_at"] or out["database"]["modified"]
    if not out["tables"]:
        out["status"], out["message"] = "not_built", "The database has no tables yet. Run .venv/bin/python apps/coding/build/all.py"
    elif any(v != "ok" for v in out["modules"].values()):
        out["status"] = "degraded"
        out["message"] = "Some route modules failed to load: " + ", ".join(k for k, v in out["modules"].items() if v != "ok")
    return out


def health(request: Request) -> JSONResponse:
    return JSONResponse(db.jsonable(snapshot(request.app)), headers={"Cache-Control": "no-store"})


routes = [Route("/api/health", health)]
