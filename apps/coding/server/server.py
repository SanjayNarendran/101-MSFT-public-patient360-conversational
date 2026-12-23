"""Coding command center: the app server (Starlette + uvicorn) on http://127.0.0.1:8774.

    .venv/bin/python apps/coding/server/server.py        (CCC_PORT changes the port, CCC_JOBS=0 turns jobs off)

- Every server/api_*.py is imported and its `routes` list mounted, so each agent keeps to its own route file. A module
  that fails to import is logged and listed in /api/health; the rest of the app keeps running.
- Route modules get what they share from sse.py (publish, register_job, run_job), never from this file.
- GET / serves web/dist/index.html once the web app is built, otherwise a short page saying how to build it. The other
  files of web/dist (/assets/...) are served as they are, and a build made while the server runs shows up at once.
- CORS lets the Vite dev server (http://127.0.0.1:5179 and http://localhost:5179) call the API.
- The process keeps one shared DuckDB instance (ccc.db.serve): each request reads through a cursor of its own and
  never waits for a write; writes take turns in short transactions. Every schema.sql is applied at startup, adding
  columns a copied database lacks. When the database is missing, a build has asked for it, or a table hasn't been
  built, the request gets a 503 with a JSON body saying which and what to run.
- Background jobs registered with sse.register_job run in worker threads of their own, start with the app and stop
  with it.
"""
from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
for _p in (str(APP), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.modules.setdefault("server", sys.modules[__name__])  # one module whether run as a script or imported

import duckdb  # noqa: E402
import uvicorn  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.middleware.cors import CORSMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response  # noqa: E402
from starlette.routing import BaseRoute, Mount, Route  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402
from starlette.types import Receive, Scope, Send  # noqa: E402

import sse  # noqa: E402
from ccc import db, paths  # noqa: E402

log = logging.getLogger("ccc.server")
ORIGINS = [f"http://127.0.0.1:{paths.WEB_DEV_PORT}", f"http://localhost:{paths.WEB_DEV_PORT}"]
BUILD_HINT = ".venv/bin/python apps/coding/build/all.py"

NOT_BUILT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Coding command center</title>
<style>
  html { background: #141413; color: #e8e6dc; }
  body { font: 15px/1.5 "Fira Sans", system-ui, sans-serif; max-width: 720px; margin: 12vh auto; padding: 0 24px; }
  h1 { font: 600 2rem/1.2 "Fira Sans Condensed", "Fira Sans", system-ui, sans-serif; margin: 0 0 16px; }
  pre { font: 13px/1.6 "Fira Mono", ui-monospace, monospace; background: #1f1e1d; border: 1px solid #3d3c38;
        border-radius: 3px; padding: 12px 16px; overflow-x: auto; }
  a { color: #e8e6dc; }
</style></head>
<body>
<h1>The server is running; the web app hasn't been built yet.</h1>
<p>Build it once and reload this page:</p>
<pre>cd apps/coding/web
PATH=/opt/homebrew/opt/node@22/bin:$PATH npm install
PATH=/opt/homebrew/opt/node@22/bin:$PATH npm run build</pre>
<p>Or run the Vite dev server on port 5179 with <code>npm run dev</code> and open http://127.0.0.1:5179.</p>
<p>The API answers here: <a href="/api/health">/api/health</a>, <a href="/api/rules">/api/rules</a>.</p>
</body></html>
"""


def load_route_modules() -> list[BaseRoute]:
    """Import every server/api_*.py in name order and collect its routes; record each module's state."""
    found: list[BaseRoute] = []
    owner: dict[tuple, str] = {}
    for f in sorted(HERE.glob("api_*.py")):
        name = f.stem
        try:
            mod = importlib.import_module(name)
            mod_routes = list(getattr(mod, "routes"))
        except Exception as e:  # noqa: BLE001 - one broken module mustn't take the app down
            sse.runtime["modules"][name] = f"{type(e).__name__}: {e}"
            log.exception("route module %s failed to load", name)
            continue
        for r in mod_routes:
            key = (getattr(r, "path", None), tuple(sorted(getattr(r, "methods", None) or [])))
            if key in owner:
                log.warning("%s %s is defined by both %s and %s; the first wins", key[1], key[0], owner[key], name)
            owner.setdefault(key, name)
        found += mod_routes
        sse.runtime["modules"][name] = "ok"
    return found


async def index(_: Request) -> Response:
    page = paths.WEB_DIST / "index.html"
    if page.exists():
        return FileResponse(page, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(NOT_BUILT, headers={"Cache-Control": "no-cache"})


class DistFiles:
    """web/dist served as it is. Created on first use, since the folder may appear after the server starts."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.files: StaticFiles | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if path.startswith("/api/"):
            await JSONResponse({"error": "not_found", "message": f"No API route {path}."}, 404)(scope, receive, send)
            return
        if self.files is None and self.directory.is_dir():
            self.files = StaticFiles(directory=str(self.directory))
        if self.files is None:
            await Response("Not found. The web app hasn't been built.", 404, media_type="text/plain")(scope, receive, send)
            return
        await self.files(scope, receive, send)


async def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, db.DatabaseUnavailable)
    return JSONResponse(exc.payload(), status_code=503, headers={"Retry-After": "5" if exc.reason == "locked" else "30"})


async def not_built(_: Request, exc: Exception) -> JSONResponse:
    first = str(exc).splitlines()[0]
    return JSONResponse({"error": "not_built", "reason": "missing_table",
                         "message": f"The data behind this request hasn't been built ({first}). Run {BUILD_HINT}",
                         "detail": str(exc)}, status_code=503, headers={"Retry-After": "30"})


async def server_error(_: Request, exc: Exception) -> JSONResponse:
    # Starlette re-raises after this handler, so uvicorn logs the traceback.
    return JSONResponse({"error": "internal", "message": f"{type(exc).__name__}: {exc}"}, status_code=500)


def startup_schemas() -> dict:
    """Apply every schema.sql at startup, so a database copied from elsewhere gets the tables and columns added since."""
    path = db.current_path()
    if not path.exists():
        return {"status": "no_database", "at": db.now()}
    try:
        with db.activity("startup"):
            files = db.apply_schemas()
        return {"status": "ok", "files": len(files), "added_columns": db.schema_report.get("added_columns", []),
                "at": db.now()}
    except db.SchemaError as e:
        log.error("schemas at startup: %s", e)
        return {"status": "failed", "error": str(e), "added_columns": db.schema_report.get("added_columns", []),
                "at": db.now()}
    except db.DatabaseUnavailable as e:
        return {"status": "skipped", "reason": e.reason, "message": e.message(), "at": db.now()}


@contextlib.asynccontextmanager
async def lifespan(_: Starlette):
    # One shared DuckDB instance for this process (reads never wait for writes); schemas before any job runs.
    await asyncio.to_thread(db.serve)
    sse.runtime["schemas"] = await asyncio.to_thread(startup_schemas)
    try:
        async with sse.running():
            yield
    finally:
        await asyncio.to_thread(db.stop_serving)


def create_app() -> Starlette:
    api = load_route_modules()
    routes: list[BaseRoute] = [*api, *sse.routes, Route("/", index), Mount("/", app=DistFiles(paths.WEB_DIST))]
    sse.runtime["routes"] = len(api) + len(sse.routes)
    middleware = [Middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST", "PUT", "PATCH",
                                                                                   "DELETE", "OPTIONS"],
                             allow_headers=["content-type", "last-event-id", "x-requested-with"],
                             expose_headers=["retry-after"], max_age=600)]
    handlers = {db.DatabaseUnavailable: database_unavailable, duckdb.CatalogException: not_built, Exception: server_error}
    return Starlette(routes=routes, middleware=middleware, exception_handlers=handlers, lifespan=lifespan)


app = create_app()


def main() -> None:
    logging.basicConfig(level=os.environ.get("CCC_LOG", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    bad = {k: v for k, v in sse.runtime["modules"].items() if v != "ok"}
    for name, err in bad.items():
        print(f"route module {name} didn't load: {err}", flush=True)
    print(f"Coding command center: http://127.0.0.1:{paths.PORT} ({sse.runtime['routes']} API routes from "
          f"{len(sse.runtime['modules']) - len(bad)} modules; database {db.current_path()})", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=paths.PORT, log_level="warning", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
