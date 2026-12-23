"""Server runtime shared by every route module: the SSE hub and the background job registry.

Route modules import from here, never from server.py (server.py imports them):

    from sse import publish, register_job, run_job

publish(event, data) -> event id
    Thread-safe; call it from a route, a job, any thread. Engine code in ccc/ calls ccc.publish(event, data), which
    lands here while the server runs and does nothing otherwise. Event names: action, change, finding (and heartbeat,
    which the stream sends itself).

GET /api/stream
    Server-sent events. Each event carries an id "<boot>-<seq>". A client that reconnects with Last-Event-ID (the
    browser's EventSource does it by itself; ?last_event_id= works too) first gets what it missed from the last 1,000
    events; a client of an earlier server run gets everything since this one started, and the first heartbeat says
    gap: true when events may have been lost, so the client can reload its state. A heartbeat event goes out on
    connecting and every 15 seconds. ?once=1 sends the missed events and one heartbeat, then closes (for curl and tests).

register_job(name, coroutine_factory, every_seconds, run_at_start=True, budget_seconds=None)
    Runs coroutine_factory() every every_seconds while the server runs, always in a worker thread of its own (a
    coroutine function gets a fresh event loop in that thread), never on the server's event loop. A job never overlaps
    itself: a tick that comes while its previous run is still going is skipped and counted. A run longer than
    budget_seconds (default every_seconds) is logged as a warning and counted. Jobs start with the app and stop with
    it; a failing run is logged and kept in the job's status, and /api/health shows each job's last run, duration and
    next run. The same name registered again replaces the earlier job. CCC_JOBS=0 keeps jobs from starting on their
    own (the tests set it); `await run_job(name)` runs one now (or waits for the run already going) and returns its
    status. A long job can check stopping() to end early when the server shuts down.
"""
from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import contextlib
import datetime as dt
import inspect
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from starlette.requests import Request
from starlette.responses import StreamingResponse
from starlette.routing import Route

import ccc
from ccc import db

log = logging.getLogger("ccc.server")

HEARTBEAT_SECONDS = 15.0
RETRY_MS = 3000
BUFFER = 1000
QUEUE_MAX = 1000

# What the server knows about itself, filled by server.py; read by /api/health.
runtime: dict[str, Any] = {"started": db.now(), "modules": {}, "routes": 0}


# --- SSE hub ----------------------------------------------------------------------------------------------------------
@dataclass
class Event:
    seq: int
    id: str
    event: str
    data: Any
    ts: str
    text: str = ""


class _Subscriber:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.queue: asyncio.Queue[Event] = asyncio.Queue(QUEUE_MAX)
        self.dropped = False


class Hub:
    def __init__(self) -> None:
        self.boot = f"{int(time.time()):x}"
        self._lock = threading.Lock()
        self._seq = 0
        self._buffer: collections.deque[Event] = collections.deque(maxlen=BUFFER)
        self._subs: set[_Subscriber] = set()

    def publish(self, event: str, data: Any = None) -> str:
        """Send an event to every open stream and keep it for reconnecting clients. Returns the event id."""
        payload = json.dumps(db.jsonable(data), separators=(",", ":"))
        with self._lock:
            self._seq += 1
            ev = Event(self._seq, f"{self.boot}-{self._seq}", str(event), data, db.now().isoformat())
            ev.text = f"id: {ev.id}\nevent: {ev.event}\ndata: {payload}\n\n"
            self._buffer.append(ev)
            # Hand the event to every subscriber while still holding the lock, so each stream gets events in sequence
            # order (the order replay uses) even when several threads publish at once. Handing over never blocks.
            closed = [sub for sub in self._subs if not self._deliver(sub, ev)]
            for sub in closed:
                self._subs.discard(sub)
        return ev.id

    @staticmethod
    def _deliver(sub: _Subscriber, ev: Event) -> bool:
        """Queue the event on the subscriber's event loop; False when that loop has closed."""
        def put() -> None:
            if sub.dropped:
                return
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull:
                sub.dropped = True  # the stream closes; the client reconnects with Last-Event-ID and catches up

        try:
            sub.loop.call_soon_threadsafe(put)
        except RuntimeError:
            return False
        return True

    def subscribe(self, last_event_id: str | None) -> tuple[_Subscriber, list[Event], bool]:
        """A new subscriber, the events it missed and whether some may be lost. Call from the event loop."""
        sub = _Subscriber(asyncio.get_running_loop())
        with self._lock:
            missed, gap = self._missed(last_event_id)
            self._subs.add(sub)
        return sub, missed, gap

    def _missed(self, last_event_id: str | None) -> tuple[list[Event], bool]:
        if not last_event_id:
            return [], False
        boot, _, seq = last_event_id.strip().partition("-")
        if boot != self.boot or not seq.isdigit():
            return list(self._buffer), True
        n = int(seq)
        first = self._buffer[0].seq if self._buffer else self._seq + 1
        return [e for e in self._buffer if e.seq > n], n < first - 1

    def unsubscribe(self, sub: _Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)

    def heartbeat(self, **extra: Any) -> str:
        data = {"ts": db.now().isoformat(), "last_id": self.last_id(), **extra}
        return f"event: heartbeat\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"

    def last_id(self) -> str | None:
        with self._lock:
            return self._buffer[-1].id if self._buffer else None

    def status(self) -> dict:
        with self._lock:
            return {"clients": len(self._subs), "published": self._seq, "buffered": len(self._buffer),
                    "last_id": self._buffer[-1].id if self._buffer else None, "boot": self.boot}


hub = Hub()
ccc.add_sink(hub.publish)


def publish(event: str, data: Any = None) -> str:
    """Send an event to every open browser (see the module docstring). Thread-safe."""
    return hub.publish(event, data)


async def stream(request: Request) -> StreamingResponse:
    last = request.headers.get("last-event-id") or request.query_params.get("last_event_id")
    once = request.query_params.get("once", "").lower() in ("1", "true", "yes")
    sub, missed, gap = hub.subscribe(last)

    async def events():
        loop = asyncio.get_running_loop()
        try:
            yield f"retry: {RETRY_MS}\n\n"
            for ev in missed:
                yield ev.text
            yield hub.heartbeat(replayed=len(missed), gap=gap)
            if once:
                return
            beat = loop.time() + HEARTBEAT_SECONDS
            while not sub.dropped:
                wait = beat - loop.time()
                if wait <= 0:
                    yield hub.heartbeat()
                    beat = loop.time() + HEARTBEAT_SECONDS
                    continue
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), wait)
                except asyncio.TimeoutError:
                    continue
                yield ev.text
        finally:
            hub.unsubscribe(sub)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --- background jobs --------------------------------------------------------------------------------------------------
JOB_THREADS = 8


@dataclass
class Job:
    name: str
    factory: Callable[[], Any]
    every_seconds: float
    run_at_start: bool = True
    budget_seconds: float | None = None
    runs: int = 0
    failures: int = 0
    skipped: int = 0
    over_budget: int = 0
    running: bool = False
    last_started: Any = None
    last_finished: Any = None
    last_seconds: float | None = None
    max_seconds: float | None = None
    last_ok: bool | None = None
    last_error: str | None = None
    next_run: Any = None
    ticker: asyncio.Task | None = field(default=None, repr=False)
    done: threading.Event = field(default_factory=threading.Event, repr=False)
    cancel: Callable[[], None] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.budget_seconds = float(self.budget_seconds or self.every_seconds)
        self.done.set()

    def status(self) -> dict:
        keys = ("name", "every_seconds", "budget_seconds", "run_at_start", "runs", "failures", "skipped",
                "over_budget", "running", "last_started", "last_finished", "last_seconds", "max_seconds", "last_ok",
                "last_error", "next_run")
        return {k: getattr(self, k) for k in keys} | {"scheduled": bool(self.ticker and not self.ticker.done())}


class Jobs:
    """The background jobs: each run in a worker thread, one run of a job at a time, ticks skipped while it runs."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._stopping = threading.Event()

    @staticmethod
    def enabled() -> bool:
        return os.environ.get("CCC_JOBS", "1") != "0"

    def register(self, name: str, coroutine_factory: Callable[[], Any], every_seconds: float,
                 run_at_start: bool = True, budget_seconds: float | None = None) -> Job:
        if every_seconds <= 0:
            raise ValueError("every_seconds must be positive")
        job = Job(name, coroutine_factory, float(every_seconds), run_at_start, budget_seconds)
        with self._lock:
            old = self._jobs.get(name)
            self._jobs[name] = job
            loop = self._loop
        if loop is not None and loop.is_running() and self.enabled():
            def swap() -> None:
                if old is not None and old.ticker is not None:
                    old.ticker.cancel()
                self._schedule(job)
            loop.call_soon_threadsafe(swap)
        return job

    def get(self, name: str) -> Job | None:
        return self._jobs.get(name)

    def stopping(self) -> bool:
        return self._stopping.is_set()

    def _executor(self) -> concurrent.futures.ThreadPoolExecutor:
        if self._pool is None:
            self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=JOB_THREADS, thread_name_prefix="ccc-job")
        return self._pool

    def _schedule(self, job: Job) -> None:
        job.ticker = self._loop.create_task(self._ticks(job), name=f"job:{job.name}")

    async def start(self) -> None:
        """Called on app startup: schedule every registered job (unless CCC_JOBS=0)."""
        self._loop = asyncio.get_running_loop()
        self._stopping.clear()
        if not self.enabled():
            log.info("background jobs are off (CCC_JOBS=0)")
            return
        for job in list(self._jobs.values()):
            self._schedule(job)

    async def _ticks(self, job: Job) -> None:
        """Ticks at fixed times (start, start + every, ...). A tick that finds the job still running is skipped."""
        loop = asyncio.get_running_loop()
        due = loop.time() + (0.0 if job.run_at_start else job.every_seconds)
        while True:
            job.next_run = db.now() + dt.timedelta(seconds=max(due - loop.time(), 0.0))
            await asyncio.sleep(max(due - loop.time(), 0.0))
            if job.running:
                job.skipped += 1
            else:
                self._submit(job)
            due += job.every_seconds
            late = loop.time() - due
            if late > 0:  # the loop fell behind; go to the next tick still ahead
                missed = int(late // job.every_seconds) + 1
                job.skipped += missed
                due += missed * job.every_seconds

    def _submit(self, job: Job) -> concurrent.futures.Future:
        job.running = True
        job.done.clear()
        try:
            return self._executor().submit(self._execute, job)
        except RuntimeError:  # the executor is shutting down
            job.running = False
            job.done.set()
            raise

    def _execute(self, job: Job) -> None:
        """One run, in a job thread."""
        began = time.monotonic()
        job.last_started = db.now()
        try:
            with db.activity(f"job:{job.name}"):
                if inspect.iscoroutinefunction(job.factory):
                    self._run_coroutine(job, job.factory())
                else:
                    result = job.factory()
                    if inspect.isawaitable(result):
                        self._run_coroutine(job, result)
            job.last_ok, job.last_error = True, None
        except asyncio.CancelledError:
            job.last_ok, job.last_error = False, "cancelled"
        except Exception as e:  # noqa: BLE001 - a job's failure must not stop the others
            job.failures += 1
            job.last_ok, job.last_error = False, f"{type(e).__name__}: {e}"
            log.exception("job %s failed", job.name)
        finally:
            seconds = time.monotonic() - began
            job.runs += 1
            job.last_seconds = round(seconds, 3)
            job.max_seconds = round(max(job.max_seconds or 0.0, seconds), 3)
            job.last_finished = db.now()
            if seconds > job.budget_seconds:
                job.over_budget += 1
                log.warning("job %s took %.2f s, over its %.2f s budget", job.name, seconds, job.budget_seconds)
            job.running = False
            job.done.set()

    def _run_coroutine(self, job: Job, coro: Any) -> None:
        """Run a coroutine job on an event loop of its own, in this job thread."""
        loop = asyncio.new_event_loop()
        try:
            task = loop.create_task(coro)

            def cancel() -> None:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(task.cancel)

            job.cancel = cancel
            if self._stopping.is_set():
                task.cancel()
            loop.run_until_complete(task)
        finally:
            job.cancel = None
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.run_until_complete(loop.shutdown_default_executor())
            finally:
                loop.close()

    async def run_now(self, name: str) -> dict:
        """Run a job now and wait for it; when a run is already going, wait for that one instead."""
        job = self._jobs.get(name)
        if job is None:
            raise KeyError(f"no job named {name}")
        if job.running:
            while job.running:
                await asyncio.sleep(0.05)
            return job.status()
        await asyncio.wrap_future(self._submit(job))
        return job.status()

    async def stop(self, timeout: float = 5.0) -> None:
        """Called on app shutdown: stop the ticks, cancel coroutine jobs and wait for running jobs to finish."""
        self._stopping.set()
        tickers = [j.ticker for j in self._jobs.values() if j.ticker is not None]
        for t in tickers:
            t.cancel()
        if tickers:
            await asyncio.gather(*tickers, return_exceptions=True)
        running = [j for j in self._jobs.values() if j.running]
        for j in running:
            if j.cancel is not None:
                j.cancel()
        deadline = time.monotonic() + timeout
        while any(j.running for j in running) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        late = [j.name for j in running if j.running]
        if late:
            log.warning("jobs still running at shutdown: %s", ", ".join(late))
        for j in self._jobs.values():
            j.ticker, j.next_run = None, None
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        self._loop = None

    def status(self) -> list[dict]:
        return [j.status() for j in sorted(self._jobs.values(), key=lambda j: j.name)]


jobs = Jobs()


def register_job(name: str, coroutine_factory: Callable[[], Any], every_seconds: float,
                 run_at_start: bool = True, budget_seconds: float | None = None) -> Job:
    """Run coroutine_factory() every every_seconds while the server runs (see the module docstring)."""
    return jobs.register(name, coroutine_factory, every_seconds, run_at_start, budget_seconds)


async def run_job(name: str) -> dict:
    """Run a registered job now (or wait for the run already going) and return its status."""
    return await jobs.run_now(name)


def stopping() -> bool:
    """True once the server has begun shutting down; a long job can end early."""
    return jobs.stopping()


@contextlib.asynccontextmanager
async def running():
    """Jobs for the lifetime of the app: `async with sse.running(): yield` in the lifespan."""
    await jobs.start()
    try:
        yield
    finally:
        await jobs.stop()


routes = [Route("/api/stream", stream)]
