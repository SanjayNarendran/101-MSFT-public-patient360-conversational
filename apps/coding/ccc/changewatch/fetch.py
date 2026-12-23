"""HTTP for the change watch: one honest user agent with a contact address, robots.txt obeyed, a pause between
requests to the same host (the larger of our minimum and the site's Crawl-delay), conditional requests where the
publisher's validators can be trusted, timeouts, and retries with exponential backoff for network errors, 429 and 5xx.

Hosts are shared across the process: every Fetcher on the real clock goes through one HostGate (one request at a time
per host, spaced by the host's delay), and host_slot lets one source at a time read a host, whoever runs the check.

A failure raises FetchError; a path robots.txt disallows raises RobotsBlocked. The runner records the first as
'failed' and the second as 'skipped', and neither ever reads as "no change".
"""
from __future__ import annotations

import datetime as dt
import email.utils
import json
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from . import robots as robots_mod
from .config import ROBOTS_TOKEN, USER_AGENT

RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchError(Exception):
    def __init__(self, message: str, *, url: str | None = None, status: int | None = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.url, self.status = url, status
        self.retry_after = retry_after    # seconds the server asked us to wait; the next check honours it


class RobotsBlocked(FetchError):
    """robots.txt disallows this URL for our user agent."""


class HostBusy(RuntimeError):
    """Another source is reading this host right now."""


class HostGate:
    """One request at a time per host, when the last one went out, and how long a host asked us to stay away
    (Retry-After), for every Fetcher that shares the gate."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self.last: dict[str, float] = {}
        self.until: dict[str, float] = {}

    def lock(self, host: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())


GATE = HostGate()
_SLOTS: dict[str, threading.Lock] = {}
_SLOTS_GUARD = threading.Lock()


def host_slot(url: str | None) -> threading.Lock | None:
    """The lock a source holds while it reads its host, so two sources never read one host at once."""
    host = urlsplit(url).netloc if url else ""
    if not host:
        return None
    with _SLOTS_GUARD:
        return _SLOTS.setdefault(host, threading.Lock())


@dataclass
class Response:
    url: str
    status: int
    headers: dict[str, str]
    content: bytes = b""
    method: str = "GET"
    elapsed: float = 0.0
    from_cache: bool = False

    @property
    def not_modified(self) -> bool:
        return self.status == 304

    @property
    def text(self) -> str:
        from .normalize import decode

        return decode(self.content, self.headers.get("content-type"))

    def json(self) -> object:
        return json.loads(self.content.decode("utf-8", errors="replace"))

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")


@dataclass
class Fetcher:
    transport: httpx.BaseTransport | None = None
    user_agent: str = USER_AGENT
    min_delay: float = 1.0
    retries: int = 3
    backoff: float = 1.5
    max_retry_after: float = 60.0
    timeout: float = 30.0
    max_bytes: int = 60_000_000
    respect_robots: bool = True
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    requests: int = 0
    cache: dict | None = None                     # per-run cache of plain GETs, shared between sources
    gate: HostGate | None = None                  # None: the process's gate on the real clock, a private one otherwise
    _robots: dict[str, robots_mod.Robots] = field(default_factory=dict)
    _client: httpx.Client | None = None

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = GATE if self.clock is time.monotonic else HostGate()

    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                transport=self.transport, follow_redirects=True,
                headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
                timeout=httpx.Timeout(self.timeout, connect=10.0))
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- robots.txt ---------------------------------------------------------------------------------------------------
    def robots_for(self, url: str) -> robots_mod.Robots:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        rb = self._robots.get(origin)
        if rb is not None:
            return rb
        try:
            r = self._send("GET", origin + "/robots.txt", {}, None, retries=self.retries, crawl_delay=None)
        except FetchError as e:   # including 429s that outlast the retries: then nothing is fetched at all
            raise FetchError(f"robots.txt at {parts.netloc} could not be read ({e}), so nothing was fetched",
                             url=url, status=e.status, retry_after=e.retry_after) from e
        if r.status == 200:
            rb = robots_mod.parse(r.text)
        elif r.status in (401, 403):
            rb = robots_mod.deny_all(r.status)
        elif 400 <= r.status < 500:
            rb = robots_mod.allow_all()
        else:
            raise FetchError(f"robots.txt at {parts.netloc} answered HTTP {r.status}, so nothing was fetched",
                             url=url, status=r.status)
        self._robots[origin] = rb
        return rb

    def crawl_delay(self, url: str) -> float | None:
        return self.robots_for(url).crawl_delay(ROBOTS_TOKEN) if self.respect_robots else None

    def content_signals(self, url: str) -> dict[str, str]:
        return self.robots_for(url).signals(ROBOTS_TOKEN) if self.respect_robots else {}

    # --- requests -----------------------------------------------------------------------------------------------------
    def get(self, url: str, *, etag: str | None = None, last_modified: str | None = None,
            headers: dict | None = None, timeout: float | None = None, allow: Iterable[int] = (),
            crawl_delay: float | None = None) -> Response:
        return self.request("GET", url, etag=etag, last_modified=last_modified, headers=headers, timeout=timeout,
                            allow=allow, crawl_delay=crawl_delay)

    def head(self, url: str, **kw) -> Response:
        return self.request("HEAD", url, **kw)

    def request(self, method: str, url: str, *, etag: str | None = None, last_modified: str | None = None,
                headers: dict | None = None, timeout: float | None = None, allow: Iterable[int] = (),
                crawl_delay: float | None = None) -> Response:
        conditional = bool(etag or last_modified)
        key = (method, url)
        if self.cache is not None and not conditional and key in self.cache:
            cached = self.cache[key]
            return Response(cached.url, cached.status, cached.headers, cached.content, method, 0.0, True)
        delay = crawl_delay
        if self.respect_robots:
            rb = self.robots_for(url)
            if not rb.allowed(url, ROBOTS_TOKEN):
                host, path = urlsplit(url).netloc, urlsplit(url).path or "/"
                if rb.status == "denied":
                    raise RobotsBlocked(f"robots.txt at {host} answered HTTP {rb.code}, so automated checks stay off "
                                        f"the site", url=url, status=rb.code)
                raise RobotsBlocked(f"robots.txt at {host} disallows {path} for our user agent", url=url)
            site = rb.crawl_delay(ROBOTS_TOKEN)
            delay = max(d for d in (delay, site, 0.0) if d is not None)
        h = dict(headers or {})
        if etag:
            h["If-None-Match"] = etag
        if last_modified:
            h["If-Modified-Since"] = last_modified
        r = self._send(method, url, h, timeout, retries=self.retries, crawl_delay=delay, allow=set(allow))
        if self.cache is not None and not conditional and r.status == 200:
            self.cache[key] = r
        return r

    def _throttle(self, host: str, delay: float | None) -> None:
        """Called with the host's gate lock held."""
        wait = max(self.min_delay, delay or 0.0)
        last = self.gate.last.get(host)
        if last is not None:
            remaining = last + wait - self.clock()
            if remaining > 0:
                self.sleep(remaining)
        self.gate.last[host] = self.clock()

    def _send(self, method: str, url: str, headers: dict, timeout: float | None, *, retries: int,
              crawl_delay: float | None, allow: set[int] | None = None) -> Response:
        host = urlsplit(url).netloc
        allow = allow or set()
        last_error = ""
        for attempt in range(retries + 1):
            resp = None
            away = self.gate.until.get(host, 0.0) - self.clock()
            if away > 0:      # this host asked for a pause (Retry-After) that hasn't ended: don't knock
                raise FetchError(f"{host} asked for a pause; nothing is fetched there for another {away:.0f} s",
                                 url=url, status=429, retry_after=away)
            with self.gate.lock(host):
                self._throttle(host, crawl_delay)
                self.requests += 1
                started = self.clock()
                try:
                    with self.client().stream(method, url, headers=headers,
                                              timeout=httpx.Timeout(timeout or self.timeout, connect=10.0)) as r:
                        content = b""
                        if method != "HEAD":
                            chunks, size = [], 0
                            for chunk in r.iter_bytes():
                                size += len(chunk)
                                if size > self.max_bytes:
                                    raise FetchError(f"{url} is larger than {self.max_bytes // 1_000_000} MB",
                                                     url=url)
                                chunks.append(chunk)
                            content = b"".join(chunks)
                        resp = Response(str(r.url), r.status_code, {k.lower(): v for k, v in r.headers.items()},
                                        content, method, self.clock() - started)
                except httpx.TimeoutException as e:
                    last_error = f"timed out after {timeout or self.timeout:.0f} s ({type(e).__name__})"
                except httpx.TransportError as e:
                    last_error = f"network error ({type(e).__name__}: {e})"
                finally:
                    self.gate.last[host] = self.clock()   # the pause counts from when the response ended
            if resp is not None:
                if resp.status in RETRY_STATUSES:
                    ra = self.retry_after(resp)
                    last_error = f"HTTP {resp.status}"
                    if ra is not None and ra > self.max_retry_after:      # longer than a run waits: defer the check
                        self.gate.until[host] = self.clock() + ra
                        raise FetchError(f"HTTP {resp.status} from {url}; the server asks for {ra:.0f} s before "
                                         f"the next request", url=url, status=resp.status, retry_after=ra)
                    if attempt < retries:
                        self.sleep(ra if ra is not None else self.backoff * (2 ** attempt))
                        continue
                    if resp.status == 429:          # still rate limited: the host gets a pause before anything else
                        self.gate.until[host] = self.clock() + (ra if ra is not None else self.max_retry_after)
                    raise FetchError(f"HTTP {resp.status} from {url} after {retries + 1} attempts", url=url,
                                     status=resp.status, retry_after=ra)
                if resp.status == 304 or 200 <= resp.status < 300 or resp.status in allow:
                    return resp
                if url.endswith("/robots.txt"):
                    return resp
                raise FetchError(f"HTTP {resp.status} from {url}", url=url, status=resp.status)
            if attempt < retries:
                self.sleep(self.backoff * (2 ** attempt))
        raise FetchError(f"{url}: {last_error} after {retries + 1} attempts", url=url)

    def retry_after(self, resp: Response) -> float | None:
        """Seconds the response's Retry-After asks for (a number or an HTTP date), or None."""
        ra = (resp.headers.get("retry-after") or "").strip()
        if not ra:
            return None
        if ra.isdigit():
            return float(ra)
        try:
            when = email.utils.parsedate_to_datetime(ra)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        return max((when - dt.datetime.now(dt.timezone.utc)).total_seconds(), 0.0)
