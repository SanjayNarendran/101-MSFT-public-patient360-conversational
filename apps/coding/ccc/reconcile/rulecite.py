"""A registry rule as a citation: the version whose release covers a date, with its title, source and link.

Code lines and findings cite rules the same way: rule_id and the registry's version, never a version the registry
doesn't hold.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from ccc import db

URL = re.compile(r"https?://\S+[^\s.,;)]")
_CACHE: dict[tuple, dict | None] = {}


def _day(x) -> dt.date | None:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def version_on(rule_id: str, on, con=None) -> dict | None:
    """The rule version in force on the date: the one whose release (the registry's version row) covers it, else the
    latest live version. None when the registry doesn't hold the rule."""
    d = _day(on)
    key = (rule_id, d)
    if key in _CACHE:
        return _CACHE[key]
    with db.use(con) as c:
        rows = db.rows("SELECT r.rule_id, r.kind, r.title, r.citation AS rule_citation, v.version, v.version_id, "
                       "v.status, v.body FROM rule r JOIN rule_version v USING (rule_id) WHERE r.rule_id = ?",
                       [rule_id], con=c) if "rule_version" in db.tables(c) else []
        rel = {}
        if rows and "version" in db.tables(c):
            for r in db.rows("SELECT version_id, valid_from, valid_to, source_url FROM version WHERE list_contains(?, "
                             "version_id)", [[x["version_id"] for x in rows if x["version_id"]]], con=c):
                rel[r["version_id"]] = r
    if not rows:
        _CACHE[key] = None
        return None

    def covers(r) -> bool:
        v = rel.get(r["version_id"]) or {}
        lo, hi = _day(v.get("valid_from")), _day(v.get("valid_to"))
        return d is not None and (lo is None or lo <= d) and (hi is None or d < hi)

    live = [r for r in rows if r["status"] in ("live", "approved", "deployed")] or rows
    pick = next((r for r in live if covers(r)), None) or next((r for r in rows if covers(r)), None) or \
        sorted(live, key=lambda r: (_day((rel.get(r["version_id"]) or {}).get("valid_from")) or dt.date.min))[-1]
    body = pick["body"]
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = {}
    cit = (body or {}).get("citation")
    text = (cit.get("text") if isinstance(cit, dict) else cit) or pick["rule_citation"] or ""
    m = URL.search(text)
    out = {"rule_id": rule_id, "kind": pick["kind"], "title": pick["title"], "version": pick["version"],
           "version_id": pick["version_id"], "citation": re.sub(r"\s*https?://\S+", "", text).strip() or None,
           "url": m.group(0) if m else (rel.get(pick["version_id"]) or {}).get("source_url"),
           "sections": cit.get("sections") if isinstance(cit, dict) else None}
    _CACHE[key] = out
    return out


def clear() -> None:
    _CACHE.clear()
