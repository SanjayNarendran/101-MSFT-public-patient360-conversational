"""DuckDB access for the whole app: one writer at a time, many readers.

DuckDB lets one process write a database file, or any number of processes read it, never both at once:

- The app server calls `serve()` at startup and keeps one read-write instance for its life. In that process
  `reader()` is a cursor on it that never waits for a write (each transaction reads its own snapshot), and
  `writer()` is one short transaction at a time (CCC_WRITE_WARN, default 0.5 s: longer ones are logged and shown in
  /api/health). DuckDB runs on CCC_DB_THREADS threads (default 4) however many requests and jobs run at once.
- Builds (build/*.py and engine builds) write through `connect()`, a read-write connection that holds the file's write
  lock until it is closed. Use one per step and close it when the step ends (`with db.connect() as con:`). When the
  app server holds the file, connect() and writer() ask it to let go (`request_lease`, a small file under
  data/generated/leases) and wait up to CCC_DB_WAIT seconds (default 30); the server answers data requests with 503
  until the build is done (build/all.py holds the lease for a whole build).
- Other processes (tests, scripts) open a connection per operation. In one process DuckDB refuses read-only and
  read-write connections to the same file at the same time, so reader() and writer() coordinate through a
  process-wide gate, and a read in a process that already holds a read-write connection reads through it.

Never keep a connection open across an await, a stream or a sleep.

Helpers take an optional `con`; without one they open a short reader() or writer():
    db.df(sql, params)            pandas DataFrame
    db.rows(sql, params)          list of dicts (JSON columns parsed)
    db.scalar(sql, params)        first value of the first row
    db.insert(table, data)        append a DataFrame or a list of dicts, matching columns by name
    db.upsert(table, data, key)   insert or replace by key columns
    db.use(con, write=False)      `con` itself, or a short reader()/writer(): for functions with an optional con
    db.jsonable(obj)              dates, decimals, NaN and numpy values made safe for JSON

Times: every TIMESTAMP is naive local time in America/New_York; `db.now()` is the real current time there (CCC_NOW
overrides it, for a fixed clock in recordings).
"""
from __future__ import annotations

import atexit
import collections
import contextlib
import datetime as dt
import decimal
import hashlib
import json
import logging
import math
import os
import sys
import threading
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd

from ccc import paths

log = logging.getLogger("ccc.db")

TZ = ZoneInfo(paths.TIMEZONE)
SCHEMA_ORDER = ["refdata", "drg", "profile", "rules"]  # then every other module alphabetically
READ_WAIT = 1.0  # seconds a reader waits for a build's lock before giving up

# Tables the platform owns (no module of their own). Every build step's run is logged here.
PLATFORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS build_log (
    run_id      VARCHAR,
    step        VARCHAR,
    started_ts  TIMESTAMP,
    finished_ts TIMESTAMP,
    seconds     DOUBLE,
    status      VARCHAR,   -- ok, failed, skipped
    detail      VARCHAR
);
"""


class DatabaseUnavailable(RuntimeError):
    """The database can't be used right now. reason: `missing` (not built yet), `locked` (a build is writing) or `busy`
    (another write in this process held the writer longer than the caller would wait)."""

    def __init__(self, reason: str, path: Path, detail: str = ""):
        self.reason, self.path, self.detail = reason, Path(path), detail
        super().__init__(self.message())

    def message(self) -> str:
        if self.reason == "missing":
            return f"The database {self.path.name} hasn't been built. Run .venv/bin/python apps/coding/build/all.py"
        if self.reason == "busy":
            return f"The database {self.path.name} is busy with another write. Try again in a moment."
        return f"The database {self.path.name} is being written by a build. Try again in a few seconds."

    def payload(self) -> dict:
        return {"error": "database_unavailable", "reason": self.reason, "message": self.message(),
                "path": str(self.path), "detail": self.detail}


def current_path() -> Path:
    """The database file: CCC_DB when set (read at call time, so tests can point it elsewhere), else paths.DB_PATH."""
    return Path(os.environ.get("CCC_DB") or paths.DB_PATH)


def now() -> dt.datetime:
    """The real current time as a naive America/New_York datetime (CCC_NOW, an ISO timestamp, fixes it)."""
    fixed = os.environ.get("CCC_NOW")
    if fixed:
        return dt.datetime.fromisoformat(fixed).replace(tzinfo=None)
    return dt.datetime.now(TZ).replace(tzinfo=None, microsecond=0)


# --- connections ------------------------------------------------------------------------------------------------------
class _Gate:
    """Shared and exclusive sections for one process; a waiting writer blocks new readers."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer: int | None = None
        self._depth = 0
        self._waiting = 0
        self._local = threading.local()

    @contextlib.contextmanager
    def shared(self) -> Iterator[None]:
        me = threading.get_ident()
        with self._cond:
            # A thread that already reads (or writes) goes straight in: waiting behind a queued writer would deadlock.
            if self._writer != me and not getattr(self._local, "reads", 0):
                while self._writer is not None or self._waiting:
                    self._cond.wait()
            self._readers += 1
        self._local.reads = getattr(self._local, "reads", 0) + 1
        try:
            yield
        finally:
            self._local.reads -= 1
            with self._cond:
                self._readers -= 1
                self._cond.notify_all()

    @contextlib.contextmanager
    def exclusive(self) -> Iterator[None]:
        me = threading.get_ident()
        if getattr(self._local, "reads", 0) and self._writer != me:
            raise RuntimeError("db.writer() was opened inside db.reader(); close the reader first")
        with self._cond:
            if self._writer != me:
                self._waiting += 1
                try:
                    while self._writer is not None or self._readers:
                        self._cond.wait()
                finally:
                    self._waiting -= 1
                self._writer = me
            self._depth += 1
        try:
            yield
        finally:
            with self._cond:
                self._depth -= 1
                if not self._depth:
                    self._writer = None
                self._cond.notify_all()


_gate = _Gate()


class _Busy(Exception):
    """One attempt to open the file failed because someone else holds it."""


def _open_once(path: Path, read_only: bool) -> duckdb.DuckDBPyConnection:
    try:
        con = duckdb.connect(str(path), read_only=read_only)
    except duckdb.ConnectionException as e:
        # This process already has the file open with the other mode.
        if "different configuration" not in str(e):
            raise
        if read_only:
            con = duckdb.connect(str(path), read_only=False)  # we are the writer: read through our own instance
        else:
            raise _Busy(str(e)) from e
    except duckdb.IOException as e:
        if "lock" not in str(e).lower():
            raise
        raise _Busy(str(e)) from e
    try:
        con.execute(f"SET TimeZone = '{paths.TIMEZONE}'")
    except duckdb.Error:  # pragma: no cover - the ICU extension is part of the Python wheel
        pass
    return con


def _attempts(wait: float) -> Iterator[None]:
    """Yields once per attempt with a growing pause, for `wait` seconds in all."""
    deadline = time.monotonic() + max(wait, 0)
    pause = 0.02
    while True:
        yield
        if time.monotonic() >= deadline:
            return
        time.sleep(min(pause, max(deadline - time.monotonic(), 0.001)))
        pause = min(pause * 2, 0.5)


# --- leases: a build asks the app server to let go of the file -------------------------------------------------------
LEASE_TTL = 60.0  # seconds a lease stays good without a refresh (build/all.py refreshes it every 15 s)
_leases_held: set[str] = set()


def lease_path(path: str | Path | None = None) -> Path:
    """Where the lease for a database file lives (under data/generated/leases, which git ignores)."""
    p = (Path(path) if path else current_path()).resolve()
    return paths.GENERATED / "leases" / (hashlib.sha1(str(p).encode()).hexdigest()[:16] + ".json")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_lease(path: str | Path | None = None) -> dict | None:
    """The live lease on a database file: another process that asked the app server to let go of it. None when there
    is none, it is this process's own, its process has ended, or it hasn't been refreshed for LEASE_TTL seconds."""
    try:
        lease = json.loads(lease_path(path).read_text())
        pid, ts = int(lease["pid"]), float(lease["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pid == os.getpid() or not _pid_alive(pid) or time.time() - ts > LEASE_TTL:
        return None
    return lease


def request_lease(path: str | Path | None = None, reason: str | None = None) -> None:
    """Ask a running app server to let go of the database: write (or refresh) the lease with this process's id.

    connect() and writer() do it themselves when another process holds the file; build/all.py holds one for a whole
    build. The lease ends with release_lease(), when this process exits, or LEASE_TTL seconds after its last refresh.
    """
    lp = lease_path(path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    tmp = lp.with_name(f"{lp.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"pid": os.getpid(), "ts": time.time(), "at": now().isoformat(),
                               "reason": reason or " ".join(Path(a).name for a in sys.argv[:2]) or "python"}))
    os.replace(tmp, lp)
    if str(lp) not in _leases_held:
        _leases_held.add(str(lp))
        atexit.register(_drop_lease, lp)


def _drop_lease(lp: Path) -> None:
    """Remove a lease file if this process wrote it."""
    try:
        if int(json.loads(lp.read_text()).get("pid", -1)) == os.getpid():
            lp.unlink()
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    _leases_held.discard(str(lp))


def release_lease(path: str | Path | None = None) -> None:
    """Remove this process's lease, so a server that let go of the database opens it again."""
    _drop_lease(lease_path(path))


# --- the app server's shared instance ---------------------------------------------------------------------------------
WRITE_WARN = float(os.environ.get("CCC_WRITE_WARN") or 0.5)  # a write transaction held longer is logged
WATCH_EVERY = 0.25
_local = threading.local()
_shared: _Shared | None = None


@contextlib.contextmanager
def activity(name: str) -> Iterator[None]:
    """Name what this thread is doing (a job, a step) for the writer log and /api/health."""
    prev = getattr(_local, "activity", None)
    _local.activity = name
    try:
        yield
    finally:
        _local.activity = prev


def current_activity() -> str:
    return getattr(_local, "activity", None) or threading.current_thread().name


class _Shared:
    """One read-write instance for the whole server process. Every read gets its own cursor and never waits for a
    write (DuckDB gives each transaction its snapshot); writes take turns, one short transaction at a time. When a
    build asks for the file (a lease), the instance closes until the build is done."""

    def __init__(self, path: Path, threads: int):
        self.path, self.key, self.threads = path, path.resolve(), threads
        self.root: duckdb.DuckDBPyConnection | None = None
        self.cond = threading.Condition()
        self.active: dict[int, tuple[duckdb.DuckDBPyConnection, str, float]] = {}
        self.write_lock = threading.Lock()
        self.state = "closed"  # closed (opens on first use), open, released (a build has it)
        self.lease: dict | None = None
        self.reopened_at = 0.0
        self.stop = threading.Event()
        self.stats = {"opens": 0, "releases": 0, "reads": 0, "writes": 0, "slow_writes": 0, "write_wait_max_s": 0.0}
        self.writes: collections.deque[tuple[float, str]] = collections.deque(maxlen=500)
        self.writers: dict[str, dict] = {}
        self.watcher = threading.Thread(target=self._watch, name="ccc-db-watch", daemon=True)

    def _open(self) -> None:  # with self.cond held
        if not self.path.exists():
            raise DatabaseUnavailable("missing", self.path)
        try:
            con = duckdb.connect(str(self.path))
        except duckdb.IOException as e:
            if "lock" not in str(e).lower():
                raise
            raise DatabaseUnavailable("locked", self.path, str(e)) from e
        except duckdb.ConnectionException as e:  # opened elsewhere in this process with other settings
            raise DatabaseUnavailable("locked", self.path, str(e)) from e
        with contextlib.suppress(duckdb.Error):
            con.execute(f"SET GLOBAL TimeZone = '{paths.TIMEZONE}'")
        con.execute(f"SET threads = {int(self.threads)}")
        self.root, self.state = con, "open"
        self.stats["opens"] += 1

    def cursor(self, who: str, track: bool = True) -> duckdb.DuckDBPyConnection:
        with self.cond:
            if self.state == "released":
                raise DatabaseUnavailable("locked", self.path, self._lease_note())
            if self.root is None:
                self._open()
            cur = self.root.cursor()
            if track:
                self.active[id(cur)] = (cur, who, time.monotonic())
            return cur

    def done(self, cur: duckdb.DuckDBPyConnection) -> None:
        with contextlib.suppress(duckdb.Error):
            cur.close()
        with self.cond:
            self.active.pop(id(cur), None)
            self.cond.notify_all()

    @contextlib.contextmanager
    def read(self) -> Iterator[duckdb.DuckDBPyConnection]:
        cur = self.cursor(current_activity())
        self.stats["reads"] += 1
        try:
            yield cur
        finally:
            self.done(cur)

    @contextlib.contextmanager
    def write(self, wait: float, transaction: bool) -> Iterator[duckdb.DuckDBPyConnection]:
        held = getattr(_local, "write_cursor", None)
        if held is not None and getattr(_local, "write_key", None) == self.key:
            yield held  # a nested writer joins the transaction this thread already has open
            return
        who = current_activity()
        began = time.monotonic()
        if not self.write_lock.acquire(timeout=max(wait, 0.0)):
            raise DatabaseUnavailable("busy", self.path, f"another write in this process took longer than {wait:g} s")
        waited = time.monotonic() - began
        try:
            cur = self.cursor(who)
            t0 = time.monotonic()
            _local.write_cursor, _local.write_key = cur, self.key
            try:
                if transaction:
                    cur.begin()
                try:
                    yield cur
                except BaseException:
                    if transaction:
                        with contextlib.suppress(duckdb.Error):
                            cur.rollback()
                    raise
                if transaction:
                    cur.commit()
            finally:
                _local.write_cursor = _local.write_key = None
                self.done(cur)
                self._record_write(who, time.monotonic() - t0, waited)
        finally:
            self.write_lock.release()

    def _record_write(self, who: str, seconds: float, waited: float) -> None:
        self.stats["writes"] += 1
        self.stats["write_wait_max_s"] = round(max(self.stats["write_wait_max_s"], waited), 3)
        self.writes.append((seconds, who))
        w = self.writers.setdefault(who, {"count": 0, "seconds": 0.0, "max_s": 0.0})
        w["count"] += 1
        w["seconds"] = round(w["seconds"] + seconds, 3)
        w["max_s"] = round(max(w["max_s"], seconds), 3)
        if seconds > WRITE_WARN:
            self.stats["slow_writes"] += 1
            log.warning("%s held the database writer for %.2f s (more than %.1f s)", who, seconds, WRITE_WARN)

    def _lease_note(self) -> str:
        lease = self.lease or {}
        return (f"A build (pid {lease.get('pid')}, {lease.get('reason')}) asked for the database at {lease.get('at')}; "
                "the server opens it again when the build is done.")

    def release(self, lease: dict, drain: float = 10.0) -> None:
        """Let a build have the file: refuse new work, let running work finish (interrupting it after `drain` s), close."""
        with self.cond:
            self.state, self.lease = "released", lease
            deadline = time.monotonic() + drain
            while self.active and time.monotonic() < deadline:
                self.cond.wait(0.05)
            for cur, who, _ in list(self.active.values()):
                log.warning("interrupting %s to let a build have the database", who)
                with contextlib.suppress(Exception):
                    cur.interrupt()
            deadline = time.monotonic() + 5.0
            while self.active and time.monotonic() < deadline:
                self.cond.wait(0.05)
            if self.root is not None:
                with contextlib.suppress(duckdb.Error):
                    self.root.close()
                self.root = None
            self.stats["releases"] += 1
        log.info("let go of %s for pid %s (%s)", self.path.name, lease.get("pid"), lease.get("reason"))

    def reopen(self) -> None:
        with self.cond:
            self.state, self.lease, self.reopened_at = "closed", None, time.time()
        log.info("%s opens again on the next request", self.path.name)

    def _watch(self) -> None:
        while not self.stop.wait(WATCH_EVERY):
            try:
                lease = read_lease(self.path)
                if self.state != "released":
                    if lease and float(lease["ts"]) > self.reopened_at:
                        self.release(lease)
                elif lease is None:
                    self.reopen()
            except Exception:  # noqa: BLE001 - the watcher must keep running
                log.exception("database watcher")

    def close(self, drain: float = 5.0) -> None:
        self.stop.set()
        with self.cond:
            deadline = time.monotonic() + drain
            while self.active and time.monotonic() < deadline:
                self.cond.wait(0.05)
            if self.root is not None:
                with contextlib.suppress(duckdb.Error):
                    self.root.close()
                self.root = None
            self.state = "closed"

    def status(self) -> dict:
        with self.cond:
            busy = [{"who": who, "seconds": round(time.monotonic() - since, 2)} for _, who, since in self.active.values()]
        times = sorted(t for t, _ in self.writes)
        return {"mode": "shared", "state": self.state, "threads": self.threads, "in_flight": busy, "lease": self.lease,
                **self.stats, "write_p95_s": round(times[int(0.95 * (len(times) - 1))], 3) if times else None,
                "write_max_s": round(times[-1], 3) if times else None, "write_warn_s": WRITE_WARN,
                "writers": dict(self.writers)}


def serve(path: str | Path | None = None, threads: int | None = None) -> None:
    """Switch this process to one shared read-write instance of the database (the app server does it at startup).

    reader() and writer() for that file then use cursors on it: reads never wait for writes, writes take turns.
    DuckDB runs on `threads` threads (CCC_DB_THREADS, default 4) whatever the number of requests. The instance opens on
    first use and lets go of the file whenever a build asks for it (see request_lease)."""
    global _shared
    stop_serving()
    n = threads or int(os.environ.get("CCC_DB_THREADS") or min(4, os.cpu_count() or 4))
    _shared = _Shared(Path(path) if path else current_path(), n)
    _shared.watcher.start()


def stop_serving() -> None:
    """Close the shared instance (checkpointing it) and go back to one connection per operation."""
    global _shared
    s, _shared = _shared, None
    if s is not None:
        s.close()


def serving() -> dict:
    """How this process reaches the database, for /api/health."""
    s = _shared
    return s.status() if s is not None else {"mode": "per_operation"}


def _served(p: Path) -> _Shared | None:
    s = _shared
    return s if s is not None and p.resolve() == s.key else None


def connect(read_only: bool = False, path: str | Path | None = None, wait: float | None = None) -> duckdb.DuckDBPyConnection:
    """A connection you own and close. Read-write by default (the build writer); it waits `wait` seconds for the lock.

    When the app server holds the file, connect() asks it to let go (a lease) and waits. In the server process itself
    it returns a cursor on the shared instance. Raises DatabaseUnavailable('missing') when a read-only connection is
    asked for and the file doesn't exist, and DatabaseUnavailable('locked') when the lock stays taken longer than `wait`.
    """
    p = Path(path) if path else current_path()
    if read_only and not p.exists():
        raise DatabaseUnavailable("missing", p)
    s = _served(p)
    if s is not None:
        return s.cursor(current_activity(), track=False)
    if not read_only:
        p.parent.mkdir(parents=True, exist_ok=True)
    if wait is None:
        wait = READ_WAIT if read_only else float(os.environ.get("CCC_DB_WAIT") or 30)
    last, asked = "", False
    for _ in _attempts(wait):
        try:
            return _open_once(p, read_only)
        except _Busy as e:
            last = str(e)
            if not read_only and not asked:
                request_lease(p)
                asked = True
    raise DatabaseUnavailable("locked", p, last)


@contextlib.contextmanager
def reader(path: str | Path | None = None, wait: float = READ_WAIT) -> Iterator[duckdb.DuckDBPyConnection]:
    """A read-only connection for one request or one short read, closed on exit (a cursor on the server's instance)."""
    p = Path(path) if path else current_path()
    s = _served(p)
    if s is not None:
        with s.read() as cur:
            yield cur
        return
    if not p.exists():
        raise DatabaseUnavailable("missing", p)
    last = ""
    for _ in _attempts(wait):
        with _gate.shared():
            try:
                con = _open_once(p, read_only=True)
            except _Busy as e:
                last = str(e)
                continue
            try:
                yield con
            finally:
                con.close()
            return
    raise DatabaseUnavailable("locked", p, last)


@contextlib.contextmanager
def writer(path: str | Path | None = None, wait: float | None = None,
           transaction: bool = True) -> Iterator[duckdb.DuckDBPyConnection]:
    """A short read-write connection, inside a transaction unless transaction=False; committed and closed on exit.

    In the server process writes take turns on the shared instance: keep them short (CCC_WRITE_WARN, default 0.5 s,
    logs longer ones). A writer opened inside another writer in the same thread joins its transaction."""
    p = Path(path) if path else current_path()
    if wait is None:
        wait = float(os.environ.get("CCC_DB_WAIT") or 30)
    s = _served(p)
    if s is not None:
        with s.write(wait, transaction) as cur:
            yield cur
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    last, asked = "", False
    for _ in _attempts(wait):
        with _gate.exclusive():
            try:
                con = _open_once(p, read_only=False)
            except _Busy as e:
                last = str(e)
                if not asked:
                    request_lease(p)
                    asked = True
                continue
            try:
                if transaction:
                    con.begin()
                try:
                    yield con
                except BaseException:
                    if transaction:
                        with contextlib.suppress(duckdb.Error):
                            con.rollback()
                    raise
                if transaction:
                    con.commit()
            finally:
                con.close()
            return
    raise DatabaseUnavailable("locked", p, last)


@contextlib.contextmanager
def use(con: duckdb.DuckDBPyConnection | None = None, write: bool = False,
        transaction: bool = True) -> Iterator[duckdb.DuckDBPyConnection]:
    """`con` itself when given; otherwise a short writer() (write=True) or reader(), closed on exit.

    Lets a function take an optional connection: `with db.use(con, write=True) as c: ...`.
    """
    if con is not None:
        yield con
    elif write:
        with writer(transaction=transaction) as w:
            yield w
    else:
        with reader() as r:
            yield r


# --- schemas ----------------------------------------------------------------------------------------------------------
def schema_files() -> list[Path]:
    """Every ccc/**/schema.sql in the order they run: refdata, drg, profile, rules, then the rest alphabetically."""
    found = [p for p in paths.PKG.rglob("schema.sql") if "__pycache__" not in p.parts]

    def order(p: Path) -> tuple:
        rel = p.relative_to(paths.PKG).parts
        top = rel[0] if len(rel) > 1 else ""
        rank = SCHEMA_ORDER.index(top) if top in SCHEMA_ORDER else len(SCHEMA_ORDER)
        return (rank, "/".join(rel))

    return sorted(found, key=order)


def _run_script(con: duckdb.DuckDBPyConnection, sql: str, origin: str) -> None:
    for st in duckdb.extract_statements(sql):
        try:
            con.execute(st)
        except duckdb.CatalogException as e:
            # A CREATE without IF NOT EXISTS, or an ALTER that already ran: the object is there, which is the goal.
            if "already exists" not in str(e):
                raise
            log.warning("%s: %s", origin, str(e).splitlines()[0])


class SchemaError(RuntimeError):
    """One or more schema files failed; the others were applied."""


# What the last apply_schemas() did in this process: files applied, columns added, failures (for /api/health).
schema_report: dict = {}


def _declared_columns(scripts: list[tuple[str, str]]) -> dict[str, list[tuple[str, str, str | None]]]:
    """Every table the schema files declare, with its columns (name, type, default), read from an in-memory catalog
    built by running all the files there."""
    mem = duckdb.connect(":memory:")
    try:
        for _, sql in scripts:
            try:
                statements = duckdb.extract_statements(sql)
            except duckdb.Error:
                continue  # a file that doesn't parse is reported when it is applied
            for st in statements:
                with contextlib.suppress(duckdb.Error):
                    mem.execute(st)
        tables = {r[0] for r in mem.execute("SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main'").fetchall()}
        cols = mem.execute("SELECT table_name, column_name, data_type, column_default FROM duckdb_columns() "
                           "WHERE schema_name = 'main' ORDER BY table_name, column_index").fetchall()
    finally:
        mem.close()
    out: dict[str, list[tuple[str, str, str | None]]] = {}
    for table, column, typ, default in cols:
        if table in tables:
            out.setdefault(table, []).append((column, typ, default))
    return out


def _add_missing_columns(con: duckdb.DuckDBPyConnection, declared: dict) -> tuple[list[str], list[str]]:
    """ALTER the existing tables that lack a declared column (a database built before the column was added)."""
    have: dict[str, set[str]] = {}
    for table, column in con.execute("SELECT table_name, column_name FROM duckdb_columns() WHERE schema_name = 'main' "
                                     "AND database_name = current_database()").fetchall():
        have.setdefault(table.lower(), set()).add(column.lower())
    added, failed = [], []
    for table, columns in declared.items():
        existing = have.get(table.lower())
        if existing is None:
            continue
        for column, typ, default in columns:
            if column.lower() in existing:
                continue
            ddl = f"ALTER TABLE {_quote(table)} ADD COLUMN IF NOT EXISTS {_quote(column)} {typ}"
            ddl += f" DEFAULT {default}" if default is not None else ""
            try:
                con.execute(ddl)
                added.append(f"{table}.{column}")
            except duckdb.Error as e:
                failed.append(f"{table}.{column}: {str(e).splitlines()[0]}")
    return added, failed


def apply_schemas(con: duckdb.DuckDBPyConnection | None = None) -> list[str]:
    """Create every table (platform tables, then each module's schema.sql). Safe to run any number of times.

    Tables that already exist get any column their schema file declares and they lack, so a database built before a
    column was added keeps working (the server runs this at startup). Each file is applied on its own, so a broken file
    doesn't hold back the others; failures are raised together at the end as SchemaError. Returns the files applied,
    relative to apps/coding; schema_report holds the columns added.
    """
    applied, failed = [], []
    files = [(f.relative_to(paths.ROOT).as_posix() if f.is_relative_to(paths.ROOT) else str(f), f) for f in schema_files()]
    scripts = [("ccc/db.py", PLATFORM_SCHEMA)] + [(rel, f.read_text()) for rel, f in files]
    with use(con, write=True, transaction=False) as c:
        added, column_failures = _add_missing_columns(c, _declared_columns(scripts))
        for rel, sql in scripts:
            try:
                _run_script(c, sql, rel)
                applied.append(rel)
            except duckdb.Error as e:
                failed.append(f"{rel}: {str(e).splitlines()[0]}")
    schema_report.clear()
    schema_report.update({"files": len(applied), "added_columns": added, "failed": failed + column_failures,
                          "at": now()})
    if added:
        log.info("added columns the database lacked: %s", ", ".join(added))
    if failed:
        raise SchemaError("schema files failed: " + "; ".join(failed))
    return applied


def tables(con: duckdb.DuckDBPyConnection | None = None) -> list[str]:
    """Names of the base tables and views in the main schema."""
    with use(con, write=False) as c:
        return [r[0] for r in c.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name").fetchall()]


# --- queries ----------------------------------------------------------------------------------------------------------
def df(sql: str, params: Sequence | Mapping | None = None, con: duckdb.DuckDBPyConnection | None = None) -> pd.DataFrame:
    """Run a query and return a DataFrame (JSON columns stay text)."""
    with use(con, write=False) as c:
        return c.execute(sql, params).df() if params is not None else c.execute(sql).df()


def rows(sql: str, params: Sequence | Mapping | None = None, con: duckdb.DuckDBPyConnection | None = None,
         parse_json: bool = True) -> list[dict]:
    """Run a query and return a list of dicts; JSON columns come back parsed unless parse_json=False."""
    with use(con, write=False) as c:
        cur = c.execute(sql, params) if params is not None else c.execute(sql)
        names = [d[0] for d in cur.description]
        json_cols = {i for i, d in enumerate(cur.description) if parse_json and str(d[1]) == "JSON"}
        out = []
        for r in cur.fetchall():
            if json_cols:
                r = tuple(json.loads(v) if i in json_cols and isinstance(v, str) else v for i, v in enumerate(r))
            out.append(dict(zip(names, r)))
        return out


def scalar(sql: str, params: Sequence | Mapping | None = None, con: duckdb.DuckDBPyConnection | None = None) -> Any:
    """The first value of the first row, or None."""
    with use(con, write=False) as c:
        r = (c.execute(sql, params) if params is not None else c.execute(sql)).fetchone()
        return r[0] if r else None


def _frame(data: pd.DataFrame | Iterable[Mapping]) -> pd.DataFrame:
    if isinstance(data, pd.DataFrame):
        frame = data.copy()
    else:
        frame = pd.DataFrame([dict(r) for r in data])
    for col in frame.columns:
        if frame[col].dtype == object:
            frame[col] = frame[col].map(lambda v: json.dumps(jsonable(v)) if isinstance(v, (dict, list, tuple)) else v)
    return frame


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def insert(table: str, data: pd.DataFrame | Iterable[Mapping], con: duckdb.DuckDBPyConnection | None = None) -> int:
    """Append rows, matching columns by name (missing columns get their default or NULL). Dicts and lists become JSON."""
    frame = _frame(data)
    if frame.empty:
        return 0
    name = f"_ccc_in_{uuid.uuid4().hex[:8]}"
    with use(con, write=True) as c:
        c.register(name, frame)
        try:
            c.execute(f"INSERT INTO {_quote(table)} BY NAME SELECT * FROM {name}")
        finally:
            c.unregister(name)
    return len(frame)


def upsert(table: str, data: pd.DataFrame | Iterable[Mapping], key: str | Sequence[str],
           con: duckdb.DuckDBPyConnection | None = None) -> int:
    """Insert rows, replacing the columns given for rows whose key columns match (the last duplicate in data wins).

    Columns of the table that aren't in `data` keep their values on update and get their default on insert. Needs no
    primary key; NULL keys match NULL keys.
    """
    keys = [key] if isinstance(key, str) else list(key)
    frame = _frame(data)
    if frame.empty:
        return 0
    missing = [k for k in keys if k not in frame.columns]
    if missing:
        raise ValueError(f"upsert into {table}: data has no key column {missing}")
    frame = frame.drop_duplicates(subset=keys, keep="last")
    name = f"_ccc_up_{uuid.uuid4().hex[:8]}"
    on = " AND ".join(f"t.{_quote(k)} IS NOT DISTINCT FROM s.{_quote(k)}" for k in keys)
    sets = ", ".join(f"{_quote(c)} = s.{_quote(c)}" for c in frame.columns if c not in keys)
    matched = f"WHEN MATCHED THEN UPDATE SET {sets}" if sets else "WHEN MATCHED THEN DO NOTHING"
    with use(con, write=True) as c:
        c.register(name, frame)
        try:
            c.execute(f"MERGE INTO {_quote(table)} AS t USING {name} AS s ON ({on}) {matched} "
                      f"WHEN NOT MATCHED THEN INSERT BY NAME")
        finally:
            c.unregister(name)
    return len(frame)


# --- JSON -------------------------------------------------------------------------------------------------------------
def jsonable(obj: Any) -> Any:
    """A copy of obj that json.dumps accepts: ISO dates and times, floats for decimals, None for NaN, NaT and inf."""
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Mapping):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, pd.DataFrame):
        return [jsonable(r) for r in obj.to_dict(orient="records")]
    if obj is pd.NaT:
        return None
    if isinstance(obj, (dt.datetime, dt.date, dt.time)):
        return obj.isoformat()
    if isinstance(obj, dt.timedelta):
        return obj.total_seconds()
    if isinstance(obj, decimal.Decimal):
        return float(obj) if obj.is_finite() else None
    if isinstance(obj, (uuid.UUID, Path)):
        return str(obj)
    if isinstance(obj, bytes):
        return obj.hex()
    if hasattr(obj, "item") and callable(obj.item):  # numpy scalars
        return jsonable(obj.item())
    if hasattr(obj, "tolist") and callable(obj.tolist):  # numpy arrays
        return jsonable(obj.tolist())
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return str(obj)


def dumps(obj: Any, **kw: Any) -> str:
    """json.dumps after jsonable()."""
    return json.dumps(jsonable(obj), **kw)
