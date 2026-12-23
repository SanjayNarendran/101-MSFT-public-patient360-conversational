"""One check of one source: fetch and parse with no database connection open, then store everything in one short
write. A check ends as ok (something changed), no_change, failed (with the error) or skipped (polling not allowed or
robots.txt says no); failures back off and never read as "no change".
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import config, snapshots, store
from .fetch import FetchError, Fetcher, HostBusy, RobotsBlocked, host_slot
from .normalize import sha256
from .parsers import PARSERS, Ctx
from .sources import BY_ID, Source

log = logging.getLogger("ccc.changewatch")
RETRY_BASE_MINUTES = 15


@dataclass
class CheckResult:
    source_id: str
    status: str
    started: dt.datetime
    finished: dt.datetime
    next_check: dt.datetime | None = None
    error: str | None = None
    http_status: int | None = None
    requests: int = 0
    seconds: float = 0.0
    items_new: list[str] = field(default_factory=list)
    items_updated: list[str] = field(default_factory=list)
    confirmed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    normalized_sha: str | None = None
    retry_after: float | None = None      # seconds the publisher asked us to wait (Retry-After)
    events: list[tuple[str, dict]] = field(default_factory=list)   # (event, data) for the SSE stream

    def summary(self) -> dict:
        return {"source_id": self.source_id, "status": self.status, "error": self.error,
                "http_status": self.http_status, "requests": self.requests, "seconds": round(self.seconds, 2),
                "items_new": self.items_new, "items_updated": self.items_updated, "confirmed": self.confirmed,
                "notes": self.notes, "next_check_ts": self.next_check.isoformat() if self.next_check else None}


def _strip(state: dict) -> dict:
    return {k: v for k, v in (state or {}).items() if not k.startswith("_")}


def _retry_at(now: dt.datetime, failures: int, cadence: int) -> dt.datetime:
    minutes = min(cadence, RETRY_BASE_MINUTES * 2 ** max(failures - 1, 0))
    return now + dt.timedelta(minutes=minutes)


def source_event(con, src: Source, result: CheckResult) -> tuple[str, dict]:
    row = store.source_row(con, src.source_id) or {}
    from ccc import db

    return "source", db.jsonable({
        "source_id": src.source_id, "name": src.name, "family": src.family, "method": src.method,
        "status": result.status, "last_checked_ts": row.get("last_checked_ts"),
        "next_check_ts": row.get("next_check_ts"), "error": result.error, "items_new": len(result.items_new),
        "items_updated": len(result.items_updated), "polling_allowed": src.polling_allowed})


def check_source(source_id: str, *, fetcher: Fetcher, access: store.Access | None = None,
                 now: dt.datetime | None = None, source: Source | None = None,
                 slot_wait: float | None = None) -> CheckResult:
    """Check one source. Only one source reads a host at a time: with slot_wait set, HostBusy is raised when the host
    stays taken that long (nothing is recorded); without it the check waits its turn."""
    src = source or BY_ID[source_id]
    access = access or store.Access()
    now = now or config.now()
    t0 = time.monotonic()
    result = CheckResult(src.source_id, "skipped", now, now)

    if not src.polling_allowed:
        result.error = src.note or "Polling isn't allowed for this source; it is followed by email."
        result.next_check = now + dt.timedelta(minutes=src.cadence_minutes)
        with access.write() as con:
            store.record_check(con, src.source_id, status="skipped", started=now, finished=now,
                               next_check=None, error=result.error)
            result.events.append(source_event(con, src, result))
        return result

    with access.read() as con:
        prev_state = store.get_state(con, src.source_id)
        last = store.last_snapshot(con, src.source_id)
    ctx = Ctx(src, fetcher, now, _strip(prev_state) or None)
    ctx.http = dict(prev_state.get("_http") or {})
    ctx.prev_text = snapshots.read_text(last["path"]) if last else None
    requests_before = fetcher.requests
    res = None
    slot = host_slot(src.url)
    if slot is not None and not slot.acquire(timeout=-1 if slot_wait is None else slot_wait):
        raise HostBusy(f"Another check is reading {urlsplit(src.url).netloc} right now.")
    try:
        res = PARSERS[src.parser](ctx)
        result.http_status = 304 if res.not_modified else (ctx.first.status if ctx.first else 200)
        if res.not_modified:
            result.status = "no_change"
    except RobotsBlocked as e:
        result.status, result.error = "skipped", str(e)
    except FetchError as e:
        result.status, result.error, result.http_status = "failed", str(e), e.status
        result.retry_after = e.retry_after
    except Exception as e:  # a parser that breaks on a changed page is a failed check, never "no change"
        log.exception("change watch parser %s failed", src.parser)
        result.status, result.error = "failed", f"The {src.parser} parser failed ({type(e).__name__}: {e})"
    finally:
        if slot is not None:
            slot.release()
    result.requests = fetcher.requests - requests_before
    finished = now + dt.timedelta(seconds=time.monotonic() - t0)
    result.finished, result.seconds = finished, time.monotonic() - t0

    with access.write() as con:
        if result.status in ("failed", "skipped") and res is None:
            failures = int(prev_state.get("_failures") or 0) + 1
            result.next_check = (_retry_at(finished, failures, src.cadence_for(now)) if result.status == "failed"
                                 else finished + dt.timedelta(minutes=src.cadence_for(now)))
            if result.retry_after:          # the publisher's Retry-After wins over our own backoff, never the reverse
                result.next_check = max(result.next_check, finished + dt.timedelta(seconds=result.retry_after))
            store.record_check(con, src.source_id, status=result.status, started=now, finished=finished,
                               next_check=result.next_check, error=result.error, http_status=result.http_status,
                               requests=result.requests, detail={"failures": failures})
            store.put_state(con, src.source_id, {**prev_state, "_failures": failures}, finished)
            result.events.append(source_event(con, src, result))
            return result

        new_state = dict(prev_state)
        if not res.not_modified:
            result.normalized_sha = sha256(res.normalized)
            raw_sha = sha256(res.raw)
            changed_text = last is None or last["normalized_sha256"] != result.normalized_sha
            if changed_text:
                store.add_snapshot(con, snapshots.write(src.source_id, now, res.raw, res.normalized))
            for c in res.items:
                outcome = store.upsert_candidate(con, src.source_id, c, now, raw_sha)
                if outcome == "new":
                    result.items_new.append(c.item_id)
                elif outcome == "updated":
                    result.items_updated.append(c.item_id)
                if outcome != "unchanged" and c.needs_reading and src.llm_allowed:
                    path = snapshots.write_item_text(src.source_id, c.item_id, c.read_text) if c.read_text else None
                    store.enqueue_read(con, c.item_id, now, "revised" if c.revised else outcome,
                                       c.read_url or c.url, path)
            new_state = {**res.state}   # keys starting with _ are kept but never count as a change
            state_changed = _strip(prev_state) != _strip(new_state)
            result.status = "ok" if (changed_text or result.items_new or result.items_updated or state_changed) \
                else "no_change"
            result.notes = list(res.notes)
        new_state["_http"] = ctx.http
        new_state["_failures"] = 0
        store.put_state(con, src.source_id, new_state, finished)
        main = ctx.http.get(src.url or "", {}) if src.trust_validators else {}
        result.next_check = finished + dt.timedelta(minutes=src.cadence_for(now))
        touched = result.items_new + result.items_updated
        if touched:
            from . import expected

            result.confirmed = expected.confirm_detected(con, touched, now)   # new items' impact starts stale
        store.record_check(con, src.source_id, status=result.status, started=now, finished=finished,
                           next_check=result.next_check, http_status=result.http_status or 200,
                           etag=main.get("etag"), last_modified=main.get("last_modified"),
                           keep_validators=src.trust_validators, items_new=len(result.items_new),
                           items_updated=len(result.items_updated), requests=result.requests,
                           normalized_sha=result.normalized_sha, detail={"notes": result.notes} if result.notes else None)
        for action, ids in (("new", result.items_new), ("updated", result.items_updated),
                            ("confirmed", result.confirmed)):
            for iid in ids:
                row = store.item_with_source(con, iid)
                if row:
                    result.events.append(("change", {"action": action, "item": store.item_json(row)}))
        result.events.append(source_event(con, src, result))
    return result


def check_many(source_ids: list[str], *, fetcher: Fetcher | None = None, access: store.Access | None = None,
               now: dt.datetime | None = None, on_result=None) -> list[CheckResult]:
    """Check sources one after another with one fetcher, so a sitemap read for one source serves the next."""
    own = fetcher is None
    fetcher = fetcher or Fetcher()
    fetcher.cache = {}
    out = []
    try:
        for sid in source_ids:
            r = check_source(sid, fetcher=fetcher, access=access, now=now)
            out.append(r)
            if on_result:
                on_result(r)
    finally:
        fetcher.cache = None
        if own:
            fetcher.close()
    return out


def due(access: store.Access | None = None, now: dt.datetime | None = None) -> list[str]:
    access = access or store.Access()
    with access.read() as con:
        ids = store.due_sources(con, now or config.now())
    return [i for i in ids if i in BY_ID]
