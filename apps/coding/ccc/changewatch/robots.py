"""robots.txt as RFC 9309 reads it: groups by user agent, `*` and `$` in paths, the longest matching rule wins and
Allow wins a tie. Python's urllib.robotparser doesn't handle wildcards, and cms.gov's `Disallow: /*?` needs them.

Rules written before any User-agent line belong to no group and are ignored (ftp.cdc.gov's lone `Disallow: /`),
while a Crawl-delay or Content-Signal there is kept as a site-wide hint (providernewsroom.com puts its delay there).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)   # (allow, pattern)
    crawl_delay: float | None = None
    signals: dict[str, str] = field(default_factory=dict)


@dataclass
class Robots:
    groups: list[_Group] = field(default_factory=list)
    global_delay: float | None = None
    global_signals: dict[str, str] = field(default_factory=dict)
    status: str = "ok"          # ok, missing (4xx: everything allowed), denied (401/403: nothing allowed)
    code: int | None = None     # the HTTP status robots.txt answered with, when it wasn't 200

    def _groups_for(self, token: str) -> list[_Group]:
        token = token.lower()
        mine = [g for g in self.groups if any(a.split("/")[0].strip() == token for a in g.agents)]
        return mine or [g for g in self.groups if "*" in g.agents]

    def allowed(self, url: str, token: str) -> bool:
        if self.status == "denied":
            return False
        if self.status == "missing":
            return True
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best: tuple[int, bool] | None = None
        for g in self._groups_for(token):
            for allow, pattern in g.rules:
                if not pattern:
                    continue
                if _compile(pattern).match(path):
                    key = (len(pattern), allow)
                    if best is None or key > best:
                        best = key
        return True if best is None else best[1]

    def crawl_delay(self, token: str) -> float | None:
        delays = [g.crawl_delay for g in self._groups_for(token) if g.crawl_delay is not None]
        if self.global_delay is not None:
            delays.append(self.global_delay)
        return max(delays) if delays else None

    def signals(self, token: str) -> dict[str, str]:
        out = dict(self.global_signals)
        for g in self._groups_for(token):
            out.update(g.signals)
        return out


_CACHE: dict[str, re.Pattern] = {}


def _compile(pattern: str) -> re.Pattern:
    rx = _CACHE.get(pattern)
    if rx is None:
        anchored = pattern.endswith("$")
        body = re.escape(pattern[:-1] if anchored else pattern).replace(r"\*", ".*")
        rx = _CACHE[pattern] = re.compile(body + ("$" if anchored else ""))
    return rx


def _signals(value: str) -> dict[str, str]:
    out = {}
    for part in value.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip().lower()
    return out


def parse(text: str) -> Robots:
    robots = Robots()
    current: _Group | None = None
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if current is None or not last_was_agent:
                current = _Group()
                robots.groups.append(current)
            current.agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if key in ("allow", "disallow"):
            if current is not None:
                current.rules.append((key == "allow", value))
        elif key == "crawl-delay":
            try:
                delay = float(value)
            except ValueError:
                continue
            if current is None:
                robots.global_delay = delay
            else:
                current.crawl_delay = delay
        elif key == "content-signal":
            if current is None:
                robots.global_signals.update(_signals(value))
            else:
                current.signals.update(_signals(value))
    return robots


def allow_all() -> Robots:
    return Robots(status="missing")


def deny_all(code: int | None = None) -> Robots:
    return Robots(status="denied", code=code)
