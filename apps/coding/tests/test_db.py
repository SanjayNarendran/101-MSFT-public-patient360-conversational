"""ccc.db: schemas, helpers, and the one-writer, many-readers connection rules."""
from __future__ import annotations

import datetime as dt
import decimal
import json
import subprocess
import sys
import threading
import time

import numpy as np
import duckdb
import pandas as pd
import pytest

from ccc import db, paths

REGISTRY_TABLES = {"version", "version_supersession", "version_deployment", "rule", "rule_version", "rule_test",
                   "build_log"}


def _holder(path, seconds: float | None = None) -> subprocess.Popen:
    """Another process holding the database's write lock (until stdin closes, or for `seconds`)."""
    wait = f"time.sleep({seconds})" if seconds else "sys.stdin.read()"
    code = (f"import duckdb, sys, time\ncon = duckdb.connect({str(path)!r})\nprint('locked', flush=True)\n{wait}\n"
            "con.close()")
    p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


def test_apply_schemas_is_idempotent(ccc_db):
    first = db.tables()
    assert REGISTRY_TABLES <= set(first)
    again = db.apply_schemas()
    assert db.apply_schemas() == again
    assert db.tables() == first


def test_schema_order(tmp_path, monkeypatch):
    for mod in ["zeta", "rules", "alpha", "alpha/sub", "profile", "drg", "refdata", "changewatch"]:
        (tmp_path / mod).mkdir(parents=True)
        name = mod.replace("/", "_")
        (tmp_path / mod / "schema.sql").write_text(f"CREATE TABLE IF NOT EXISTS t_{name} (x INTEGER);")
    monkeypatch.setattr(paths, "PKG", tmp_path)
    order = [p.relative_to(tmp_path).parent.as_posix() for p in db.schema_files()]
    assert order == ["refdata", "drg", "profile", "rules", "alpha", "alpha/sub", "changewatch", "zeta"]


def test_real_schema_files_run_in_spec_order():
    tops = [p.relative_to(paths.PKG).parts[0] for p in db.schema_files()]
    rank = {"refdata": 0, "drg": 1, "profile": 2, "rules": 3}
    assert "rules" in tops
    assert [rank.get(t, 4) for t in tops] == sorted(rank.get(t, 4) for t in tops)
    rest = [t for t in tops if t not in rank]
    assert rest == sorted(rest)


def test_a_broken_schema_holds_back_nothing_else(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    for mod, sql in [("aaa", "CREATE TABLE oops (;"), ("bbb", "CREATE TABLE IF NOT EXISTS fine (x INTEGER);"),
                     ("ccc", "CREATE TABLE plain (x INTEGER);")]:
        (pkg / mod).mkdir(parents=True)
        (pkg / mod / "schema.sql").write_text(sql)
    monkeypatch.setattr(paths, "PKG", pkg)
    monkeypatch.setenv("CCC_DB", str(tmp_path / "x.duckdb"))
    with pytest.raises(db.SchemaError, match="aaa"):
        db.apply_schemas()
    assert {"fine", "plain", "build_log"} <= set(db.tables())
    (pkg / "aaa" / "schema.sql").write_text("CREATE TABLE IF NOT EXISTS mended (x INTEGER);")
    db.apply_schemas()  # "plain" has no IF NOT EXISTS: it already exists, which is tolerated
    assert "mended" in db.tables()


def test_insert_upsert_and_queries(ccc_db):
    with db.writer() as con:
        con.execute("CREATE TABLE t (id VARCHAR, n INTEGER, d DATE, j JSON, note VARCHAR DEFAULT 'x')")
    assert db.insert("t", [{"id": "a", "n": 1, "d": "2026-10-01", "j": {"k": [1, 2]}}, {"id": "b", "n": 2}]) == 2
    assert db.insert("t", []) == 0
    assert db.rows("SELECT * FROM t WHERE id = 'a'") == [
        {"id": "a", "n": 1, "d": dt.date(2026, 10, 1), "j": {"k": [1, 2]}, "note": "x"}]
    assert db.rows("SELECT j FROM t WHERE id = 'a'", parse_json=False) == [{"j": '{"k": [1, 2]}'}]

    db.upsert("t", [{"id": "a", "n": 5}, {"id": "c", "n": 7}, {"id": "c", "n": 8}], key="id")
    got = {r["id"]: r for r in db.rows("SELECT * FROM t")}
    assert got["a"]["n"] == 5 and got["a"]["d"] == dt.date(2026, 10, 1)  # columns not given keep their values
    assert got["c"]["n"] == 8 and got["c"]["note"] == "x"                 # last duplicate wins; defaults on insert
    db.upsert("t", pd.DataFrame([{"id": "b", "n": 9}]), key=["id"])
    assert db.scalar("SELECT n FROM t WHERE id = ?", ["b"]) == 9
    assert db.scalar("SELECT count(*) FROM t") == 3
    assert list(db.df("SELECT id FROM t ORDER BY id")["id"]) == ["a", "b", "c"]
    with pytest.raises(ValueError):
        db.upsert("t", [{"n": 1}], key="id")


def test_upsert_matches_null_keys(ccc_db):
    with db.writer() as con:
        con.execute("CREATE TABLE k (a VARCHAR, b VARCHAR, v INTEGER)")
    db.upsert("k", [{"a": "x", "b": None, "v": 1}], key=["a", "b"])
    db.upsert("k", [{"a": "x", "b": None, "v": 2}], key=["a", "b"])
    assert db.rows("SELECT * FROM k") == [{"a": "x", "b": None, "v": 2}]


def test_reader_when_the_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_DB", str(tmp_path / "none.duckdb"))
    with pytest.raises(db.DatabaseUnavailable) as e:
        with db.reader():
            pass
    assert e.value.reason == "missing"
    assert "build/all.py" in e.value.payload()["message"]


def test_locked_by_a_build_in_another_process(ccc_db):
    p = _holder(ccc_db)
    try:
        with pytest.raises(db.DatabaseUnavailable) as e:
            with db.reader(wait=0.2):
                pass
        assert e.value.reason == "locked" and "Conflicting lock" in e.value.detail
        with pytest.raises(db.DatabaseUnavailable):
            with db.writer(wait=0.2):
                pass
    finally:
        p.stdin.close()
        p.wait(10)
    with db.reader() as con:
        assert con.execute("SELECT 1").fetchone() == (1,)


def test_reader_waits_out_a_short_lock(ccc_db):
    p = _holder(ccc_db, seconds=0.5)
    began = time.monotonic()
    with db.reader(wait=10) as con:
        assert con.execute("SELECT 1").fetchone() == (1,)
    assert time.monotonic() - began >= 0.2
    p.wait(10)


def test_reads_go_through_this_process_writer(ccc_db):
    con = db.connect()
    try:
        con.execute("CREATE TABLE w (x INTEGER)")
        con.execute("INSERT INTO w VALUES (1)")
        assert db.scalar("SELECT count(*) FROM w") == 1  # a build calling db.scalar() mid-step
    finally:
        con.close()


def test_writer_waits_for_readers_in_this_process(ccc_db):
    events: list[str] = []

    def read():
        with db.reader():
            events.append("read")
            time.sleep(0.3)
            events.append("read done")

    t = threading.Thread(target=read)
    t.start()
    time.sleep(0.1)
    with db.writer() as con:
        con.execute("CREATE TABLE after_read (x INTEGER)")
        events.append("write")
    t.join()
    assert events == ["read", "read done", "write"]


def test_writer_rolls_back_on_error(ccc_db):
    with pytest.raises(RuntimeError):
        with db.writer() as con:
            con.execute("CREATE TABLE half (x INTEGER)")
            raise RuntimeError("stop")
    assert "half" not in db.tables()


def test_writer_inside_a_reader_is_refused(ccc_db):
    with db.reader():
        with pytest.raises(RuntimeError, match="inside db.reader"):
            with db.writer():
                pass


def test_jsonable():
    out = db.jsonable({"d": dt.date(2026, 1, 2), "t": dt.datetime(2026, 1, 2, 3, 4), "dec": decimal.Decimal("1.50"),
                       "nan": float("nan"), "np": np.int64(3), "npf": np.float64(2.5), "nat": pd.NaT, "s": {1},
                       "td": dt.timedelta(minutes=1), "nested": [{"x": np.nan}]})
    assert out == {"d": "2026-01-02", "t": "2026-01-02T03:04:00", "dec": 1.5, "nan": None, "np": 3, "npf": 2.5,
                   "nat": None, "s": [1], "td": 60.0, "nested": [{"x": None}]}
    json.dumps(out)


def test_now_can_be_fixed(monkeypatch):
    monkeypatch.setenv("CCC_NOW", "2026-10-05T08:00:00")
    assert db.now() == dt.datetime(2026, 10, 5, 8)
    monkeypatch.delenv("CCC_NOW")
    assert db.now().tzinfo is None


def test_nested_reads_do_not_wait_behind_a_queued_writer(ccc_db):
    done: list[str] = []

    def write():
        with db.writer() as con:
            con.execute("CREATE TABLE queued (x INTEGER)")
        done.append("write")

    with db.reader():
        t = threading.Thread(target=write)
        t.start()
        time.sleep(0.1)  # the writer is now queued behind this reader
        assert db.scalar("SELECT 1") == 1  # a helper without con opens a nested reader in this thread
        done.append("nested read")
    t.join(5)
    assert done == ["nested read", "write"]


# --- the app server's shared instance ---------------------------------------------------------------------------------
@pytest.fixture
def served(ccc_db):
    db.serve(threads=2)
    yield ccc_db
    db.stop_serving()


def test_serving_reads_never_wait_for_a_write(served):
    with db.writer() as con:
        con.execute("CREATE TABLE w (x INTEGER)")
    entered, release = threading.Event(), threading.Event()

    def slow_write():
        with db.writer() as con:
            con.execute("INSERT INTO w VALUES (1)")
            entered.set()
            release.wait(5)

    t = threading.Thread(target=slow_write)
    t.start()
    entered.wait(5)
    began = time.monotonic()
    assert db.scalar("SELECT count(*) FROM w") == 0  # its own snapshot: the open write isn't visible yet
    assert time.monotonic() - began < 0.3
    release.set()
    t.join(5)
    assert db.scalar("SELECT count(*) FROM w") == 1


def test_serving_writes_take_turns_and_nested_writers_join(served):
    with db.writer() as con:
        con.execute("CREATE TABLE turns (who VARCHAR)")
    order: list[str] = []

    def write(who: str, hold: float):
        with db.writer() as con:
            order.append(f"{who} in")
            con.execute("INSERT INTO turns VALUES (?)", [who])
            time.sleep(hold)
            order.append(f"{who} out")

    a = threading.Thread(target=write, args=("a", 0.3))
    a.start()
    time.sleep(0.1)
    write("b", 0)
    a.join()
    assert order == ["a in", "a out", "b in", "b out"]
    with db.writer() as con:
        con.execute("INSERT INTO turns VALUES ('outer')")
        db.insert("turns", [{"who": "nested"}])  # joins the open transaction instead of waiting for it
        assert db.scalar("SELECT count(*) FROM turns", con=con) == 4
    assert db.scalar("SELECT count(*) FROM turns") == 4


def test_serving_a_writer_that_waits_too_long_is_busy(served):
    entered, release = threading.Event(), threading.Event()

    def hold():
        with db.writer():
            entered.set()
            release.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    entered.wait(5)
    try:
        with pytest.raises(db.DatabaseUnavailable) as e:
            with db.writer(wait=0.1):
                pass
        assert e.value.reason == "busy" and "busy with another write" in e.value.message()
    finally:
        release.set()
        t.join(5)


def test_slow_writes_are_logged_and_counted_per_activity(served, monkeypatch, caplog):
    monkeypatch.setattr(db, "WRITE_WARN", 0.05)
    with caplog.at_level("WARNING", logger="ccc.db"), db.activity("job:test"):
        with db.writer() as con:
            con.execute("CREATE TABLE slow (x INTEGER)")
            time.sleep(0.1)
    status = db.serving()
    assert status["mode"] == "shared" and status["slow_writes"] == 1 and status["threads"] == 2
    assert status["writers"]["job:test"]["count"] == 1 and status["writers"]["job:test"]["max_s"] >= 0.1
    assert any("job:test held the database writer" in r.getMessage() for r in caplog.records)
    assert db.scalar("SELECT current_setting('threads')") == 2


def test_serving_never_creates_a_missing_database(tmp_path, monkeypatch):
    path = tmp_path / "none.duckdb"
    monkeypatch.setenv("CCC_DB", str(path))
    db.serve()
    try:
        for opener in (db.reader, db.writer):
            with pytest.raises(db.DatabaseUnavailable) as e:
                with opener():
                    pass
            assert e.value.reason == "missing"
        assert not path.exists()
    finally:
        db.stop_serving()


def test_leases(ccc_db, monkeypatch):
    lp = db.lease_path(ccc_db)
    assert db.read_lease(ccc_db) is None
    db.request_lease(ccc_db, reason="test")
    assert lp.exists() and db.read_lease(ccc_db) is None  # this process's own lease doesn't count for itself
    db.release_lease(ccc_db)
    assert not lp.exists()
    lp.parent.mkdir(parents=True, exist_ok=True)
    lp.write_text(json.dumps({"pid": 999999, "ts": time.time()}))  # a process that has ended
    assert db.read_lease(ccc_db) is None
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        lp.write_text(json.dumps({"pid": parent.pid, "ts": time.time(), "reason": "build"}))
        assert db.read_lease(ccc_db)["reason"] == "build"
        lp.write_text(json.dumps({"pid": parent.pid, "ts": time.time() - db.LEASE_TTL - 1}))  # not refreshed
        assert db.read_lease(ccc_db) is None
    finally:
        parent.kill()
        parent.wait()
        lp.unlink(missing_ok=True)


def test_apply_schemas_adds_columns_a_database_lacks(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    (pkg / "mod").mkdir(parents=True)
    (pkg / "mod" / "schema.sql").write_text(
        "CREATE TABLE IF NOT EXISTS thing (id VARCHAR, label VARCHAR, priority DOUBLE, kind VARCHAR DEFAULT 'plain');\n"
        "CREATE OR REPLACE VIEW thing_view AS SELECT id, priority FROM thing;\n")
    path = tmp_path / "old.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE thing (id VARCHAR)")  # built before label, priority and kind were added
    con.execute("INSERT INTO thing VALUES ('a')")
    con.close()
    monkeypatch.setattr(paths, "PKG", pkg)
    monkeypatch.setenv("CCC_DB", str(path))
    db.apply_schemas()
    assert db.schema_report["added_columns"] == ["thing.label", "thing.priority", "thing.kind"]
    assert db.rows("SELECT * FROM thing") == [{"id": "a", "label": None, "priority": None, "kind": "plain"}]
    assert "thing_view" in db.tables()
    db.apply_schemas()
    assert db.schema_report["added_columns"] == []
