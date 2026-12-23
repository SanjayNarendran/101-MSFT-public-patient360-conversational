"""Expected events: recurring publications seeded as kind 'expected' from their usual timing, then confirmed (and
their dates updated) when a detected item matches them.

A template in seed.json has an id, a title pattern, a source, a list of yearly `points` ({published, effective,
comment_close_days}) and a `match` rule ({source_ids, kinds, title_regex, url_regex, on, window_days}). Occurrences
whose expected publication falls from two weeks ago to a year ahead become items `exp-<template>-<anchor date>`,
where the anchor is the expected effective date, or the publication date when there is none.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from functools import lru_cache
from pathlib import Path

from . import config, store
from .dates import MONTH_NAMES, first_monday, long_date, parse_date, quarter_of

GRACE_DAYS = 30      # an expected publication this late without a detection goes to a person
LOOKBACK_DAYS = 14   # occurrences whose publication was due this recently are still generated


def load_seed(path: Path | None = None) -> dict:
    p = path or config.seed_path()
    return _load(str(p), p.stat().st_mtime)


@lru_cache(maxsize=4)
def _load(path: str, _mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _point_date(spec: str | None, year: int) -> dt.date | None:
    """'04-10' in this year, '01-01+1' in the next, 'first-monday-04' the first Monday of April."""
    if not spec:
        return None
    m = re.fullmatch(r"first-monday-(\d{2})(\+1)?", spec)
    if m:
        return first_monday(year + (1 if m[2] else 0), int(m[1]))
    m = re.fullmatch(r"(\d{2})-(\d{2})(\+1)?", spec)
    if not m:
        raise ValueError(f"bad template date {spec!r}")
    return dt.date(year + (1 if m[3] else 0), int(m[1]), int(m[2]))


def _occurrence(template: dict, point: dict, year: int) -> dict:
    published = _point_date(point["published"], year)
    effective = _point_date(point.get("effective"), year)
    anchor = effective or published
    fy = anchor.year + (1 if anchor.month >= 10 else 0)
    values = {"year": published.year, "next": published.year + 1, "cy": anchor.year, "fy": fy, "msdrg": fy - 1983,
              "month": MONTH_NAMES[anchor.month - 1], "q": quarter_of(anchor), "effective": anchor.isoformat(),
              "eff_long": long_date(effective), "pub_long": long_date(published),
              "pub_month": MONTH_NAMES[published.month - 1], **point.get("vars", {})}
    comments = (published + dt.timedelta(days=int(point["comment_close_days"]))
                if point.get("comment_close_days") else None)
    return {
        "item_id": f"exp-{template['id']}-{anchor.isoformat()}", "template": template["id"], "anchor": anchor,
        "source_id": template["source_id"], "title": template["title"].format(**values), "kind": "expected",
        "published_on": published, "effective_on": effective, "comment_close_on": comments,
        "status": "detected", "affects": template["affects"], "modules": template["modules"],
        "summary": template["summary"].format(**values), "quote": None, "url": template.get("url"),
        "lifecycle_id": template["lifecycle"].format(**values) if template.get("lifecycle") else None,
        "impact": _fmt(template.get("impact"), values), "read_by": "parser"}


def occurrences(template: dict, today: dt.date) -> list[dict]:
    """Expected items for one template: publications due from two weeks ago to a year ahead."""
    start = today - dt.timedelta(days=LOOKBACK_DAYS)
    end = today + dt.timedelta(days=config.HORIZON_AHEAD_DAYS)
    out = []
    for year in range(today.year - 1, today.year + 3):
        for point in template["points"]:
            occ = _occurrence(template, point, year)
            if start <= occ["published_on"] <= end:
                out.append(occ)
    return out


def occurrence_for(template: dict, anchor: dt.date) -> dict | None:
    """The occurrence of a template whose anchor date is `anchor`, whatever the window."""
    for year in range(anchor.year - 2, anchor.year + 2):
        for point in template["points"]:
            occ = _occurrence(template, point, year)
            if occ["anchor"] == anchor:
                return occ
    return None


def _fmt(obj, values: dict):
    if isinstance(obj, str):
        return obj.format(**values)
    if isinstance(obj, dict):
        return {k: _fmt(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fmt(v, values) for v in obj]
    return obj


def generate(con, today: dt.date, now: dt.datetime, seed: dict | None = None) -> list[str]:
    """Insert expected items for every template occurrence not already present (seeded rows win)."""
    seed = seed or load_seed()
    covered = {c for it in seed.get("items", []) for c in it.get("covers", [])}
    created = []
    for t in seed.get("templates", []):
        for occ in occurrences(t, today):
            if occ["item_id"] in covered or store.get_item(con, occ["item_id"]) is not None:
                continue
            impact = occ.pop("impact")
            occ.pop("template")
            occ.pop("anchor")
            store.insert_item(con, {**occ, "detected_ts": now, "reviewed_by": None,
                                    "impact": store._impact_spec(impact), "readiness": store.default_readiness()})
            store.add_event(con, occ["item_id"], now, "expected_generated", "template",
                            {"template": t["id"], "note": "Expected from past timing; confirmed when the publisher "
                                                          "posts it."})
            created.append(occ["item_id"])
    return created


# --- matching -----------------------------------------------------------------------------------------------------------
def matcher_for(item_id: str, seed: dict) -> dict | None:
    for it in seed.get("items", []):
        if it.get("item_id") == item_id:
            if it.get("match"):
                return it["match"]
            if it.get("template"):
                t = next((t for t in seed.get("templates", []) if t["id"] == it["template"]), None)
                return t["match"] if t else None
            return None
    best = None
    for t in seed.get("templates", []):
        prefix = f"exp-{t['id']}-"
        if item_id.startswith(prefix) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", item_id[len(prefix):]):
            if best is None or len(t["id"]) > len(best["id"]):
                best = t
    return best["match"] if best else None


def group_for(item_id: str, seed: dict) -> str:
    """Expected items of one template compete for a detected item; different templates are confirmed together."""
    for it in seed.get("items", []):
        if it.get("item_id") == item_id:
            return it.get("template") or item_id
    for t in seed.get("templates", []):
        if item_id.startswith(f"exp-{t['id']}-"):
            return t["id"]
    return item_id


def matches(rule: dict, expected: dict, detected: dict) -> int | None:
    """Days between the expected and detected dates when the detected item satisfies the rule, else None."""
    if detected.get("kind") == "expected" or detected.get("status") == "dismissed":
        return None
    if rule.get("source_ids") and detected.get("source_id") not in rule["source_ids"]:
        return None
    if rule.get("kinds") and detected.get("kind") not in rule["kinds"]:
        return None
    if rule.get("title_regex") and not re.search(rule["title_regex"], detected.get("title") or "", re.I):
        return None
    if rule.get("url_regex") and not re.search(rule["url_regex"], detected.get("url") or "", re.I):
        return None
    on = rule.get("on", "published")
    a = parse_date(expected.get(f"{on}_on")) or parse_date(expected.get("published_on"))
    b = parse_date(detected.get(f"{on}_on"))
    if a is None or b is None:
        return None
    gap = abs((b - a).days)
    return gap if gap <= int(rule.get("window_days", 30)) else None


def open_expected(con) -> list[dict]:
    return store._rows(con, "SELECT * FROM cw_item WHERE kind = 'expected' AND status IN ('detected', 'needs_review')")


def confirm(con, expected_row: dict, detected_row: dict, now: dt.datetime) -> None:
    fields: dict = {"status": "confirmed"}
    changes = {}
    for f in store.DATE_FIELDS:
        new = detected_row.get(f)
        if new is not None and new != expected_row.get(f):
            fields[f] = new
            changes[f] = [expected_row.get(f), new]
    store.update_item(con, expected_row["item_id"], fields)
    store.add_event(con, expected_row["item_id"], now, "confirmed_by", "changewatch",
                    {"item_id": detected_row["item_id"], "changes": changes or None,
                     "note": f"Confirmed by {detected_row.get('title')}, published "
                             f"{long_date(parse_date(detected_row.get('published_on')))}."})
    store.add_event(con, detected_row["item_id"], now, "confirms", "changewatch", {"item_id": expected_row["item_id"]})
    if not detected_row.get("lifecycle_id") and expected_row.get("lifecycle_id"):
        store.update_item(con, detected_row["item_id"], {"lifecycle_id": expected_row["lifecycle_id"]})


def confirm_detected(con, item_ids: list[str], now: dt.datetime, seed: dict | None = None) -> list[str]:
    """Confirm open expected items that these detected items satisfy; returns the expected ids confirmed."""
    seed = seed or load_seed()
    pending = open_expected(con)
    if not pending:
        return []
    confirmed: list[str] = []
    for iid in item_ids:
        detected = store.get_item(con, iid)
        if not detected:
            continue
        best: dict[str, tuple[int, dict]] = {}
        for exp in pending:
            if exp["item_id"] in confirmed:
                continue
            rule = matcher_for(exp["item_id"], seed)
            gap = matches(rule, exp, detected) if rule else None
            if gap is None:
                continue
            group = group_for(exp["item_id"], seed)
            if group not in best or gap < best[group][0]:
                best[group] = (gap, exp)
        for _, exp in best.values():
            confirm(con, exp, detected, now)
            confirmed.append(exp["item_id"])
    return confirmed


def confirm_all(con, now: dt.datetime, seed: dict | None = None) -> list[str]:
    ids = [r["item_id"] for r in store._rows(con, "SELECT item_id FROM cw_item WHERE kind <> 'expected' "
                                                  "ORDER BY published_on NULLS LAST")]
    return confirm_detected(con, ids, now, seed)


def overdue_ids(con, now: dt.datetime) -> list[str]:
    """Expected publications well past due with no detection and not yet flagged (a read)."""
    cutoff = now.date() - dt.timedelta(days=GRACE_DAYS)
    return [r[0] for r in con.execute("SELECT item_id FROM cw_item WHERE kind = 'expected' AND status = 'detected' "
                                      "AND published_on < ? ORDER BY item_id", [cutoff]).fetchall()]


def mark_overdue(con, now: dt.datetime) -> list[str]:
    """Expected publications well past due with no detection go to a person, once."""
    out = []
    for iid in overdue_ids(con, now):
        published = store.get_item(con, iid)["published_on"]
        store.update_item(con, iid, {"status": "needs_review"})
        store.add_event(con, iid, now, "overdue", "changewatch",
                        {"note": f"Expected by {long_date(parse_date(published))} and not detected yet. A "
                                 f"person checks the publisher."})
        out.append(iid)
    return out
