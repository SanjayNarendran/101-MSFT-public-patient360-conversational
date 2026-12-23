"""server/sse.py: the background job registry, alone and inside the app's lifespan."""
from __future__ import annotations

import asyncio
import logging
import threading
import time

import pytest
from starlette.testclient import TestClient

import server
import sse


@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.setenv("CCC_JOBS", "1")
    return sse.Jobs()


def run_for(jobs: sse.Jobs, seconds: float) -> None:
    async def main():
        await jobs.start()
        await asyncio.sleep(seconds)
        await jobs.stop()
    asyncio.run(main())


def test_runs_happen_in_job_threads_never_on_the_event_loop(jobs):
    seen: dict[str, object] = {}

    def plain():
        seen["plain"] = threading.current_thread().name

    async def coro():
        seen["coro"] = threading.current_thread().name
        seen["loop"] = asyncio.get_running_loop()

    jobs.register("plain", plain, every_seconds=10)
    jobs.register("coro", coro, every_seconds=10)

    async def main():
        await jobs.start()
        server_loop = asyncio.get_running_loop()
        await asyncio.sleep(0.2)
        await jobs.stop()
        return server_loop

    server_loop = asyncio.run(main())
    assert seen["plain"].startswith("ccc-job") and seen["coro"].startswith("ccc-job")
    assert seen["loop"] is not server_loop


def test_a_tick_is_skipped_while_the_previous_run_is_going(jobs):
    lock, now_running, most = threading.Lock(), [0], [0]

    def slow():
        with lock:
            now_running[0] += 1
            most[0] = max(most[0], now_running[0])
        time.sleep(0.25)
        with lock:
            now_running[0] -= 1

    jobs.register("slow", slow, every_seconds=0.1)
    run_for(jobs, 0.75)
    status = jobs.get("slow").status()
    assert most[0] == 1                       # never two runs of the same job at once
    assert 2 <= status["runs"] <= 4 and status["skipped"] >= 3


def test_runs_over_budget_are_logged(jobs, caplog):
    jobs.register("heavy", lambda: time.sleep(0.15), every_seconds=10, budget_seconds=0.05)
    with caplog.at_level(logging.WARNING, logger="ccc.server"):
        run_for(jobs, 0.3)
    status = jobs.get("heavy").status()
    assert status["over_budget"] == 1 and status["budget_seconds"] == 0.05 and status["last_seconds"] >= 0.15
    assert any("job heavy took" in r.getMessage() and "over its 0.05 s budget" in r.getMessage() for r in caplog.records)


def test_a_failing_job_is_recorded_and_keeps_its_schedule(jobs):
    async def boom():
        raise RuntimeError("source unreachable")

    jobs.register("boom", boom, every_seconds=0.05)
    run_for(jobs, 0.25)
    status = jobs.get("boom").status()
    assert status["failures"] >= 2 and status["runs"] == status["failures"]
    assert status["last_ok"] is False and status["last_error"] == "RuntimeError: source unreachable"


def test_run_at_start_false_waits_a_period(jobs):
    calls: list[int] = []
    jobs.register("later", lambda: calls.append(1), every_seconds=0.3, run_at_start=False)
    run_for(jobs, 0.1)
    assert calls == []


def test_jobs_stop_cleanly(jobs):
    async def long():
        await asyncio.sleep(30)

    jobs.register("long", long, every_seconds=60)

    async def main():
        await jobs.start()
        await asyncio.sleep(0.1)
        began = time.monotonic()
        await jobs.stop(timeout=2)
        return time.monotonic() - began

    assert asyncio.run(main()) < 1
    status = jobs.get("long").status()
    assert status["last_error"] == "cancelled" and status["scheduled"] is False and status["running"] is False


def test_on_demand_runs_with_jobs_off_and_waiting_for_a_run_going(jobs, monkeypatch):
    monkeypatch.setenv("CCC_JOBS", "0")
    calls: list[int] = []

    def check():
        calls.append(1)
        time.sleep(0.2)

    jobs.register("check", check, every_seconds=1)

    async def main():
        await jobs.start()
        await asyncio.sleep(0.05)
        assert calls == []
        first, second = await asyncio.gather(jobs.run_now("check"), jobs.run_now("check"))
        await jobs.stop()
        return first, second

    first, second = asyncio.run(main())
    assert calls == [1] and first["runs"] == second["runs"] == 1 and first["last_ok"]
    with pytest.raises(KeyError):
        asyncio.run(jobs.run_now("nope"))


def test_registering_again_replaces_the_job(jobs):
    seen: list[str] = []
    jobs.register("x", lambda: seen.append("old"), every_seconds=10)

    async def main():
        await jobs.start()
        await asyncio.sleep(0.1)
        await asyncio.to_thread(jobs.register, "x", lambda: seen.append("new"), 10)  # from another thread
        await asyncio.sleep(0.1)
        await jobs.stop()

    asyncio.run(main())
    assert seen == ["old", "new"] and len(jobs.status()) == 1
    with pytest.raises(ValueError):
        jobs.register("bad", lambda: None, every_seconds=0)


def test_a_blocking_job_never_stalls_the_server(ccc_db, monkeypatch):
    monkeypatch.setenv("CCC_JOBS", "1")

    async def careless():
        time.sleep(1.0)  # blocks its own event loop, in its own thread

    sse.register_job("test-careless", careless, every_seconds=60)
    try:
        with TestClient(server.app) as c:
            time.sleep(0.2)
            assert sse.jobs.get("test-careless").running
            began = time.monotonic()
            assert c.get("/api/stream?once=1").status_code == 200   # served by the event loop
            assert c.get("/api/health").status_code == 200          # served by a request thread
            assert time.monotonic() - began < 0.5
    finally:
        sse.jobs._jobs.pop("test-careless", None)


def test_jobs_start_and_stop_with_the_app(ccc_db, monkeypatch):
    monkeypatch.setenv("CCC_JOBS", "1")
    calls: list[int] = []

    async def ping():
        calls.append(1)

    sse.register_job("test-ping", ping, every_seconds=60)
    try:
        with TestClient(server.app) as c:
            for _ in range(50):
                if calls and not sse.jobs.get("test-ping").running:
                    break
                time.sleep(0.02)
            health = c.get("/api/health").json()
            raw = {j["name"]: j for j in health["jobs"]}["test-ping"]
            job = {j["name"]: j for j in health["background"]["jobs"]}["test-ping"]
            assert raw["runs"] == 1 and raw["scheduled"] is True and health["background"]["enabled"] is True
            assert job["last_run"] and job["duration_s"] is not None and job["next_run"] > job["last_run"]
            assert job["every_s"] == 60 and job["budget_s"] == 60 and job["skipped"] == 0
        assert sse.jobs.get("test-ping").ticker is None
    finally:
        sse.jobs._jobs.pop("test-ping", None)
