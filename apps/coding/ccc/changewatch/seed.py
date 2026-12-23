"""The seed calendar (ccc/changewatch/seed.json) into the database: the sources registry, every seeded item, the
expected items the templates generate, the confirmations the seeded items already allow, and each item's impact.

Loading again is safe: missing items are added; seeded items a person hasn't reviewed get the seed's current text
(title, summary, affects, modules, url), while their dates and statuses stay with the checks and the reviews.
"""
from __future__ import annotations

import datetime as dt

from . import expected, impact, sources, store
from .dates import parse_date

SEED_TEXT = ("title", "summary", "affects", "modules", "url")
_FIELDS = ("source_id", "title", "kind", "published_on", "effective_on", "comment_close_on", "status", "affects",
           "modules", "summary", "quote", "url", "lifecycle_id", "impact")


def build_row(entry: dict, seed: dict) -> dict:
    """A seed entry as a cw_item row; entries that name a template take its occurrence for the id's date."""
    row: dict = {}
    if entry.get("template"):
        t = next((t for t in seed.get("templates", []) if t["id"] == entry["template"]), None)
        if t is None:
            raise ValueError(f"seed item {entry['item_id']} names unknown template {entry['template']}")
        anchor = parse_date(entry["item_id"][len(f"exp-{t['id']}-"):])
        occ = expected.occurrence_for(t, anchor) if anchor else None
        if occ is None:
            raise ValueError(f"seed item {entry['item_id']} doesn't match a date of template {t['id']}")
        row = {k: occ.get(k) for k in _FIELDS}
    for k in _FIELDS:
        if k in entry:
            row[k] = entry[k]
    for k in ("published_on", "effective_on", "comment_close_on"):
        row[k] = parse_date(row.get(k))
    if entry.get("mark") == "P" or row.get("kind") == "expected":
        row["kind"] = "expected"
    if entry.get("mark") == "U":
        row["status"] = "needs_review"
    row.setdefault("status", None)
    row["status"] = row["status"] or "detected"
    row["item_id"] = entry["item_id"]
    return row


def load(con, now: dt.datetime, seed: dict | None = None) -> dict:
    store.apply_schema(con)
    store.sync_sources(con, sources.SOURCES, now)
    seed = seed or expected.load_seed()
    inserted, refreshed = [], []
    for entry in seed.get("items", []):
        row = build_row(entry, seed)
        if row["source_id"] not in sources.BY_ID:
            raise ValueError(f"seed item {row['item_id']} names unknown source {row['source_id']}")
        old = store.get_item(con, row["item_id"])
        detail = {"row": entry.get("row"), "rows": entry.get("rows"), "mark": entry.get("mark") or None,
                  "evidence": entry.get("evidence"), "template": entry.get("template"),
                  "note": entry.get("note") or (
                      "Expected from past timing; confirmed when the publisher posts it." if row["kind"] == "expected"
                      else "Unverified in the research; a person checks it." if entry.get("mark") == "U" else None)}
        if old is None:
            store.insert_item(con, {**row, "detected_ts": now, "reviewed_by": None, "read_by": "parser",
                                    "impact": store._impact_spec(row.get("impact")),
                                    "readiness": store.default_readiness()})
            store.add_event(con, row["item_id"], now, "seeded", "seed", detail)
            inserted.append(row["item_id"])
            continue
        if not store.has_event(con, row["item_id"], "seeded"):
            store.add_event(con, row["item_id"], now, "seeded", "seed", detail)  # a check found it first
        elif store.refresh_seeded_evidence(con, row["item_id"], entry.get("evidence")):
            refreshed.append(row["item_id"])
        if old.get("reviewed_by"):
            continue
        changes = {k: row[k] for k in SEED_TEXT if row.get(k) is not None and row[k] != old.get(k)}
        if old.get("read_by") == "llm":
            changes = {k: v for k, v in changes.items() if k in ("title", "url")}
        if changes:
            store.update_item(con, row["item_id"], changes)
            store.add_event(con, row["item_id"], now, "seed_updated", "seed", {"fields": sorted(changes)})
            refreshed.append(row["item_id"])
    generated = expected.generate(con, now.date(), now, seed)
    confirmed = expected.confirm_all(con, now, seed)
    overdue = expected.mark_overdue(con, now)
    impacts = impact.refresh_all(con, now)
    return {"sources": len(sources.SOURCES), "seed_items": len(seed.get("items", [])), "inserted": len(inserted),
            "refreshed": len(set(refreshed)), "expected_generated": len(generated), "expected_confirmed": confirmed,
            "overdue": overdue, "impact": impacts, "engine_figures": impact.use_engine_figures()}


def reset(con) -> None:
    """Drop the change watch tables (snapshot files stay; the next check rewrites them)."""
    for t in ("cw_read_queue", "cw_item_event", "cw_check", "cw_state", "cw_snapshot", "cw_item", "cw_source"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
