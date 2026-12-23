"""The change watch's schedule.

    job()                 one pass, decided by one short read (plan): stored impact counts recomputed when a build
                          step finished since they were counted, due sources checked (one source per host at a time),
                          overdue expected events flagged. With nothing to do it returns after that read, in
                          milliseconds. The server registers it with sse.register_job (server/api_changes.py), every
                          5 minutes; each source keeps its own cadence through next_check_ts. Each source is checked
                          in a worker thread of its own, so stopping the server stops the pass between two sources.
    reader_job()          the LLM reader for queued items, every 10 minutes; an empty queue costs one short read. The
                          model is never called inside a request.
    check_one(id)         one source now (POST /api/changes/check with a source); what it finds waits for the reader.
    run_forever()         both without the server (build_changewatch.py --watch).

CCC_CHANGEWATCH=0 turns the jobs off; under pytest they never reach the network unless CCC_NETWORK=1.
Events go out through ccc.publish: 'source' after every check, 'change' for new, updated, confirmed, reviewed and
recounted items. They reach the browsers when the server runs and go nowhere otherwise.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable

import duckdb

import ccc
from ccc import db

from . import config, expected, impact, reader, runner, seed, sources, store
from .fetch import Fetcher, HostBusy

log = logging.getLogger("ccc.changewatch")

JOB_NAME = "changewatch"
EVERY_SECONDS = 300
BUDGET_SECONDS = 120          # a pass longer than this is flagged by the server's job registry
READER_JOB_NAME = "changewatch-reader"
READER_EVERY_SECONDS = 600
READER_BUDGET_SECONDS = 300
READ_LIMIT = 8
_run_lock = threading.Lock()
_read_lock = threading.Lock()
_source_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_ready: set[str] = set()   # databases whose change watch tables and source registry this process has seen complete
STOP: Callable[[], bool] = lambda: False   # the server's shutdown signal (server/api_changes.py sets sse.stopping)


def ensure_ready(access: store.Access, now: dt.datetime) -> dict | None:
    """Create the tables and load the seed the first time; afterwards only add sources new to the registry."""
    with access.read() as con:
        ready = store.ready(con) and con.execute("SELECT count(*) FROM cw_source").fetchone()[0] > 0
        known = {r[0] for r in con.execute("SELECT source_id FROM cw_source").fetchall()} if ready else set()
    if not ready:
        with access.write() as con:
            return seed.load(con, now)
    if set(sources.BY_ID) - known:
        with access.write() as con:
            store.sync_sources(con, sources.SOURCES, now)
    return None


def plan(access: store.Access, now: dt.datetime) -> dict:
    """What a run has to do, from one short read: set-up, the sources due, whether a build finished since the stored
    impact counts were made, and expected events past their grace period."""
    key = str(access.path or id(access.con))
    try:
        with access.read() as con:
            if key not in _ready:
                if not store.ready(con) or set(sources.BY_ID) - {
                        r[0] for r in con.execute("SELECT source_id FROM cw_source").fetchall()}:
                    return {"setup": True, "due": [], "stale": False, "recount": False, "overdue": False}
                _ready.add(key)
            return {"setup": False, "due": [i for i in store.due_sources(con, now) if i in sources.BY_ID],
                    "stale": store.get_state(con, impact.STATE_KEY) != impact.signature(con),
                    "recount": bool(store.stale_impact_ids(con)),
                    "overdue": bool(expected.overdue_ids(con, now))}
    except duckdb.CatalogException:   # the database was rebuilt under us: set up again
        _ready.discard(key)
        return {"setup": True, "due": [], "stale": False, "recount": False, "overdue": False}


def _plan_ready(access: store.Access) -> dict:
    p = plan(access, config.now())
    if p["setup"]:
        ensure_ready(access, config.now())
        p = plan(access, config.now())
    return p


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def _publish_all(events, publish) -> None:
    for name, data in events:
        try:
            publish(name, data)
        except Exception:  # noqa: BLE001
            log.exception("publishing %s failed", name)


def _refresh_impact(access: store.Access) -> list[tuple[str, dict]]:
    """Recount stored impact when a build step finished since it was counted; a 'change' event for each item whose
    counts moved."""
    return _impact_events(access, impact.refresh_if_stale)


_recount_lock = threading.Lock()


def _recount(access: store.Access) -> list[tuple[str, dict]]:
    """Count the items whose impact is stale (new ones, or an input changed), outside any writer."""
    with _recount_lock:
        return _impact_events(access, impact.recount_stale)


def _impact_events(access: store.Access, fn) -> list[tuple[str, dict]]:
    try:
        ids = fn(access, config.now())
        if not ids:
            return []
        with access.read() as con:
            return [("change", {"action": "impact", "item": store.item_json(row)})
                    for row in (store.item_with_source(con, i) for i in ids) if row]
    except db.DatabaseUnavailable as e:  # a build holds the file; the next run counts
        log.info("impact counting waits: %s", e.message())
        return []


def recount_now(access: store.Access | None = None, publish=ccc.publish) -> int:
    """Count stale impacts now and publish them; the API starts this in the background after a review."""
    events = _recount(access or store.Access())
    _publish_all(events, publish)
    return len(events)


def run_due(*, access: store.Access | None = None, fetcher: Fetcher | None = None, now: dt.datetime | None = None,
            publish=ccc.publish, read: bool = True, read_limit: int = READ_LIMIT,
            source_ids: list[str] | None = None) -> dict:
    """Check every due source (or the ones given), flag overdue expected events, read queued items."""
    if access is None and not db.current_path().exists():
        return {"status": "no_database", "note": "The database hasn't been built yet."}
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy", "note": "A change watch run is already going."}
    access = access or store.Access()
    own = fetcher is None
    fetcher = fetcher or Fetcher()
    fetcher.cache = {}
    started = config.now()
    try:
        seeded = ensure_ready(access, now or started)
        figures = impact.use_engine_figures()
        impact_events = _refresh_impact(access)
        _publish_all(impact_events, publish)
        ids = source_ids if source_ids is not None else runner.due(access, now or config.now())
        results, stopped = [], None
        for sid in ids:
            try:
                with _source_locks[sid]:
                    r = runner.check_source(sid, fetcher=fetcher, access=access, now=now or config.now())
            except db.DatabaseUnavailable as e:  # a build holds the file; the rest stay due for the next run
                stopped = e.message()
                break
            _publish_all(r.events, publish)
            results.append(r)
        if stopped:
            return {"status": "stopped", "note": stopped, "checked": len(results),
                    "results": [r.summary() for r in results]}
        when = now or config.now()
        with access.write() as con:
            overdue = expected.mark_overdue(con, when)
            events = [("change", {"action": "overdue", "item": store.item_json(row)})
                      for row in (store.item_with_source(con, i) for i in overdue) if row]
        _publish_all(events, publish)
        counted = _recount(access)
        _publish_all(counted, publish)
        impact_events += counted
        read_stats = reader.read_pending(access, fetcher, now=when, limit=read_limit, publish=publish) if read else None
        by_status: dict[str, int] = {}
        for r in results:
            by_status[r.status] = by_status.get(r.status, 0) + 1
        return {"status": "done", "started": started.isoformat(), "finished": config.now().isoformat(),
                "checked": len(results), "by_status": by_status, "seeded": seeded, "overdue": overdue,
                "impact_refreshed": len(impact_events), "engine_figures": figures,
                "items_new": sum(len(r.items_new) for r in results),
                "items_updated": sum(len(r.items_updated) for r in results),
                "confirmed": [c for r in results for c in r.confirmed], "read": read_stats,
                "results": [r.summary() for r in results]}
    finally:
        fetcher.cache = None
        if own:
            fetcher.close()
        _run_lock.release()


def offline_reason() -> str | None:
    """Why the scheduled job must not reach the network now, if it mustn't."""
    if os.environ.get("CCC_CHANGEWATCH", "1") == "0":          # notes are shown to people: no setting names
        return "The change watch is turned off on this server."
    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("CCC_NETWORK") != "1":
        return "Tests don't reach the network."
    return None


def _check_locked(source_id: str, fetcher: Fetcher, access: store.Access) -> runner.CheckResult:
    with _source_locks[source_id]:
        return runner.check_source(source_id, fetcher=fetcher, access=access, now=config.now())


def _overdue_events(access: store.Access) -> list[tuple[str, dict]]:
    with access.write() as con:
        ids = expected.mark_overdue(con, config.now())
        return [("change", {"action": "overdue", "item": store.item_json(row)})
                for row in (store.item_with_source(con, i) for i in ids) if row]


async def job() -> dict:
    """The registered job. One short read decides what to do; with nothing due, the counts current and nothing
    overdue it returns there, without a write. Each due source goes to a worker thread of its own, so cancelling the
    job (the server stopping) ends the pass between two sources. Reading with the model is the reader job's."""
    t0 = time.perf_counter()
    reason = offline_reason()
    if reason:
        return {"status": "skipped", "note": reason}
    if not db.current_path().exists():
        return {"status": "no_database", "note": "The database hasn't been built yet."}
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy", "note": "A change watch run is already going."}
    access = store.Access()
    fetcher: Fetcher | None = None
    cancelled = False
    checked: dict[str, int] = {}
    try:
        p = await asyncio.to_thread(_plan_ready, access)
        if not (p["due"] or p["stale"] or p["recount"] or p["overdue"]):
            return {"status": "quiet", "ms": _ms(t0)}
        recounted: list = []
        if p["stale"]:
            recounted = await asyncio.to_thread(_refresh_impact, access)
            _publish_all(recounted, ccc.publish)
        if p["overdue"]:
            _publish_all(await asyncio.to_thread(_overdue_events, access), ccc.publish)
        if p["due"]:
            fetcher = Fetcher()
            fetcher.cache = {}
        touched = p["recount"]
        for sid in p["due"]:
            if STOP():                    # shutting down: what's left stays due
                break
            r = await asyncio.to_thread(_check_locked, sid, fetcher, access)
            checked[r.status] = checked.get(r.status, 0) + 1
            touched = touched or bool(r.items_new or r.items_updated)
            _publish_all(r.events, ccc.publish)
        if touched:                       # new items, and items whose dates or scope moved, are counted now
            counted = await asyncio.to_thread(_recount, access)
            _publish_all(counted, ccc.publish)
            recounted += counted
        log.info("change watch run: %s checked, %s impacts counted", checked, len(recounted))
        return {"status": "done", "by_status": checked, "impact_refreshed": len(recounted), "ms": _ms(t0)}
    except db.DatabaseUnavailable as e:  # a build holds the file; what's left stays due for the next run
        log.info("change watch run stopped: %s", e.message())
        return {"status": "stopped", "note": e.message(), "by_status": checked, "ms": _ms(t0)}
    except asyncio.CancelledError:
        cancelled = True   # the worker thread finishes its source and then stops; it still holds the fetcher
        raise
    finally:
        if fetcher is not None:
            fetcher.cache = None
            if not cancelled:
                fetcher.close()
        _run_lock.release()


def _queued(access: store.Access) -> int:
    with access.read() as con:
        return len(store.read_queue(con, 1, config.now()))


async def reader_job() -> dict:
    """The registered reader: queued items go to the model here, in the background, a few per run. A run with nothing
    to read costs one short read; items the model couldn't read wait longer each time."""
    t0 = time.perf_counter()
    reason = offline_reason()
    if reason:
        return {"status": "skipped", "note": reason}
    if not db.current_path().exists():
        return {"status": "no_database", "note": "The database hasn't been built yet."}
    if not _read_lock.acquire(blocking=False):
        return {"status": "busy", "note": "The reader is already going."}
    access = store.Access()
    fetcher: Fetcher | None = None
    cancelled = False
    try:
        if not await asyncio.to_thread(_queued, access):
            return {"status": "quiet", "ms": _ms(t0)}
        fetcher = Fetcher()
        read = await asyncio.to_thread(reader.read_pending, access, fetcher, limit=READ_LIMIT, publish=ccc.publish,
                                       should_stop=STOP)
        return {"status": "done", "read": read, "ms": _ms(t0)}
    except db.DatabaseUnavailable as e:
        return {"status": "stopped", "note": e.message(), "ms": _ms(t0)}
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        if fetcher is not None and not cancelled:
            fetcher.close()
        _read_lock.release()


def check_one(source_id: str, *, access: store.Access | None = None, fetcher: Fetcher | None = None,
              now: dt.datetime | None = None, publish=ccc.publish, wait: float = 120.0) -> dict:
    """Check one source now, whatever its schedule. What it finds is queued for the reader job, never read here."""
    if source_id not in sources.BY_ID:
        raise KeyError(source_id)
    access = access or store.Access()
    when = now or config.now()
    ensure_ready(access, when)
    lock = _source_locks[source_id]
    if not lock.acquire(timeout=wait):
        return {"source_id": source_id, "status": "busy", "error": "This source is being checked right now."}
    own = fetcher is None
    fetcher = fetcher or Fetcher()
    try:
        r = runner.check_source(source_id, fetcher=fetcher, access=access, now=when, slot_wait=wait)
        _publish_all(r.events, publish)
        return r.summary()
    except HostBusy as e:
        return {"source_id": source_id, "status": "busy", "error": str(e)}
    finally:
        lock.release()
        if own:
            fetcher.close()


async def run_forever(every_seconds: float = EVERY_SECONDS, stop: asyncio.Event | None = None) -> None:
    """The schedule without the server: the job every `every_seconds` and the reader after it, until `stop` is set."""
    stop = stop or asyncio.Event()
    while not stop.is_set():
        for run in (job, reader_job):
            try:
                await run()
            except Exception:  # noqa: BLE001 - the loop keeps going; the run's error is logged
                log.exception("change watch %s failed", run.__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=every_seconds)
        except asyncio.TimeoutError:
            pass
