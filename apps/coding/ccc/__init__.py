"""Coding command center: the Python package behind the app (engines, rules registry, builds).

Put apps/coding on sys.path and import it as `ccc`:

    from ccc import paths, db, rules

Events for the app: `ccc.publish(event, data)` sends a server-sent event to every open browser when the server is
running (server/sse.py registers itself here as a sink) and does nothing otherwise, so engine code can call it from a
build, a test or a notebook without knowing whether a server exists. Event names the app listens for: `action`,
`change`, `finding` (and `heartbeat`, sent by the server itself).
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

__all__ = ["publish", "add_sink", "remove_sink"]

Sink = Callable[[str, Any], Any]
_sinks: list[Sink] = []
_lock = threading.Lock()
_log = logging.getLogger("ccc")


def add_sink(fn: Sink) -> None:
    """Receive every published event as fn(event, data). Adding the same function twice has no effect."""
    with _lock:
        if fn not in _sinks:
            _sinks.append(fn)


def remove_sink(fn: Sink) -> None:
    with _lock:
        if fn in _sinks:
            _sinks.remove(fn)


def publish(event: str, data: Any = None) -> None:
    """Publish an event to the app. Thread-safe; a failing sink is logged and skipped."""
    with _lock:
        sinks = list(_sinks)
    for fn in sinks:
        try:
            fn(event, data)
        except Exception:  # noqa: BLE001
            _log.exception("event sink failed for %s", event)
