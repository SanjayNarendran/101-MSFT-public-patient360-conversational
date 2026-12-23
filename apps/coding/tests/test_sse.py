"""server/sse.py: the SSE hub (publish, receive, reconnect with Last-Event-ID, heartbeats) and GET /api/stream."""
from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest
from starlette.testclient import TestClient

import ccc
import server
import sse


def events(text_or_lines) -> list[dict]:
    """Parse server-sent events; `retry:` lines are kept as {'retry': ...}."""
    lines = text_or_lines.splitlines() if isinstance(text_or_lines, str) else text_or_lines
    out, cur = [], {}
    for line in lines:
        if not line:
            if cur:
                out.append(cur)
            cur = {}
            continue
        key, _, value = line.partition(": ")
        cur[key] = value
    if cur:
        out.append(cur)
    return out


def next_event(lines, want: str | None = None) -> dict:
    cur: dict = {}
    for line in lines:
        if not line:
            if cur and "event" in cur and (want is None or cur["event"] == want):
                return cur
            cur = {}
            continue
        key, _, value = line.partition(": ")
        cur[key] = value
    raise AssertionError("the stream ended")


@pytest.fixture
def client(ccc_db):
    with TestClient(server.app) as c:
        yield c


def test_publish_and_receive(client):
    before = sse.hub.status()["clients"]
    with client.stream("GET", "/api/stream") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        lines = r.iter_lines()
        hello = next_event(lines)
        assert hello["event"] == "heartbeat" and json.loads(hello["data"])["replayed"] == 0
        threading.Thread(target=lambda: (time.sleep(0.05), sse.publish("action", {"id": "A-1", "state": "approved"}))).start()
        ev = next_event(lines, "action")
        assert json.loads(ev["data"]) == {"id": "A-1", "state": "approved"}
        assert ev["id"].startswith(sse.hub.boot + "-")
        ccc.publish("finding", {"finding_id": "F-1"})  # engine code publishes through ccc
        assert json.loads(next_event(lines, "finding")["data"]) == {"finding_id": "F-1"}
        assert sse.hub.status()["clients"] == before + 1
    for _ in range(50):
        if sse.hub.status()["clients"] == before:
            break
        time.sleep(0.02)
    assert sse.hub.status()["clients"] == before


def test_reconnect_with_last_event_id(client):
    first = sse.publish("change", {"n": 1})
    second = sse.publish("change", {"n": 2})
    third = sse.publish("finding", {"n": 3})
    got = events(client.get("/api/stream?once=1", headers={"Last-Event-ID": first}).text)
    assert [e["id"] for e in got if "id" in e] == [second, third]
    beat = json.loads([e for e in got if e.get("event") == "heartbeat"][-1]["data"])
    assert beat["replayed"] == 2 and beat["gap"] is False and beat["last_id"] == third
    got = events(client.get(f"/api/stream?once=1&last_event_id={second}").text)
    assert [e["id"] for e in got if "id" in e] == [third]
    assert got[0] == {"retry": "3000"}
    assert [e for e in events(client.get("/api/stream?once=1").text) if "id" in e] == []  # a new client starts now


def test_an_id_from_an_earlier_run_replays_this_run(client):
    mine = sse.publish("change", {"n": 4})
    got = events(client.get("/api/stream?once=1", headers={"Last-Event-ID": "0-99"}).text)
    assert mine in [e.get("id") for e in got]
    assert json.loads([e for e in got if e.get("event") == "heartbeat"][-1]["data"])["gap"] is True


def test_heartbeat_every_interval(client, monkeypatch):
    monkeypatch.setattr(sse, "HEARTBEAT_SECONDS", 0.1)
    began = time.monotonic()
    with client.stream("GET", "/api/stream") as r:
        lines = r.iter_lines()
        for _ in range(4):
            next_event(lines, "heartbeat")
    assert 0.25 < time.monotonic() - began < 3


def test_publish_is_thread_safe():
    start = sse.hub.status()["published"]
    ids: list[str] = []

    def burst():
        for i in range(200):
            ids.append(sse.publish("finding", {"i": i}))

    threads = [threading.Thread(target=burst) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 1600
    assert sse.hub.status()["published"] - start == 1600


def test_delivery_across_threads_and_slow_clients(monkeypatch):
    async def main():
        sub, missed, gap = sse.hub.subscribe(None)
        try:
            assert (missed, gap) == ([], False)
            threading.Thread(target=lambda: sse.publish("action", {"x": 1})).start()
            ev = await asyncio.wait_for(sub.queue.get(), 2)
            assert (ev.event, ev.data) == ("action", {"x": 1})
        finally:
            sse.hub.unsubscribe(sub)

        monkeypatch.setattr(sse, "QUEUE_MAX", 2)
        slow, _, _ = sse.hub.subscribe(None)
        try:
            for i in range(4):
                sse.publish("change", {"i": i})
            await asyncio.sleep(0.05)
            assert slow.dropped  # its stream closes; the browser reconnects with Last-Event-ID
        finally:
            sse.hub.unsubscribe(slow)

    asyncio.run(main())


def test_concurrent_publishers_are_delivered_in_sequence_order(monkeypatch):
    monkeypatch.setattr(sse, "QUEUE_MAX", 5000)  # room for the whole burst: this test is about order, not slow clients

    async def main():
        sub, _, _ = sse.hub.subscribe(None)
        first = sse.hub.status()["published"] + 1
        barrier = threading.Barrier(8)

        def burst(n: int):
            barrier.wait()
            for i in range(300):
                sse.publish("finding", {"t": n, "i": i})

        threads = [threading.Thread(target=burst, args=(n,)) for n in range(8)]
        try:
            for t in threads:
                t.start()
            for t in threads:
                await asyncio.to_thread(t.join)  # the subscriber's loop keeps running meanwhile
            got = []
            while len(got) < 2400:
                got.append((await asyncio.wait_for(sub.queue.get(), 5)).seq)
        finally:
            sse.hub.unsubscribe(sub)
        return first, got

    first, got = asyncio.run(main())
    assert got == sorted(got) and len(set(got)) == 2400   # the order the sequence numbers were given
    replay = [e.seq for e in sse.hub._missed(f"{sse.hub.boot}-{first - 1}")[0]]  # the buffer keeps the last 1,000
    assert replay and replay == got[-len(replay):]         # the same order a reconnecting client replays


def test_a_publisher_that_stalls_mid_dispatch_is_not_overtaken(monkeypatch):
    """Publisher A stalls while handing its event over; B publishes meanwhile. Dispatching outside the hub's lock
    delivered [B, A] while replay said [A, B]; now B can't take a sequence number until A's event is handed over."""
    original = sse.Hub.__dict__["_deliver"].__func__
    b_done, state = threading.Event(), {"stalled": False}

    def stalling(sub, ev):
        if not state["stalled"] and threading.current_thread().name == "A":
            state["stalled"] = True
            b_done.wait(0.3)
        return original(sub, ev)

    monkeypatch.setattr(sse.Hub, "_deliver", staticmethod(stalling))

    async def main():
        sub, _, _ = sse.hub.subscribe(None)

        def b():
            time.sleep(0.05)
            sse.publish("action", {"who": "B"})
            b_done.set()

        threads = [threading.Thread(target=lambda: sse.publish("action", {"who": "A"}), name="A"),
                   threading.Thread(target=b, name="B")]
        try:
            for t in threads:
                t.start()
            for t in threads:
                await asyncio.to_thread(t.join)
            return [await asyncio.wait_for(sub.queue.get(), 2) for _ in range(2)]
        finally:
            sse.hub.unsubscribe(sub)

    got = asyncio.run(main())
    assert [e.data["who"] for e in got] == ["A", "B"] and got[0].seq < got[1].seq
