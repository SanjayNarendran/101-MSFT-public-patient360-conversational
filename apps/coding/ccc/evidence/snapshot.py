"""Immutable copies of the evidence an engine run read (SPEC 3.5 evidence_snapshot, section 9 of the research doc).

    snap = snapshot(ev, con)     -> {"snapshot_id", "csn", "created_ts", "sha256", "path"}

The file is data/generated/snapshots/<csn>/<sha256>.json (canonical JSON of the bundle). Writing the same evidence
twice gives the same sha256 and the same file, so a rerun doesn't pile up copies; the evidence_snapshot row is upserted
by snapshot_id (`<csn>-<first 12 of the sha256>`). Every finding points at the snapshot it was made from.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from ccc import db, paths

from .bundle import canonical

SNAPSHOTS = paths.GENERATED / "snapshots"


def snapshot_path(csn: str, sha: str) -> Path:
    return SNAPSHOTS / str(csn) / f"{sha}.json"


def write_file(ev: dict) -> dict:
    """Write the snapshot file (once per content) and return its row, without touching the database."""
    text = canonical(ev)
    sha = hashlib.sha256(text.encode()).hexdigest()
    p = snapshot_path(ev["csn"], sha)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".tmp{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    rel = p.relative_to(paths.ROOT).as_posix() if p.is_relative_to(paths.ROOT) else str(p)
    return {"snapshot_id": f"{ev['csn']}-{sha[:12]}", "csn": ev["csn"], "created_ts": db.now(), "sha256": sha,
            "path": rel}


def snapshot(ev: dict, con=None) -> dict:
    """Write the file and upsert the evidence_snapshot row (keeping the first created_ts for the same content)."""
    row = write_file(ev)
    with db.use(con, write=True) as c:
        old = db.rows("SELECT created_ts FROM evidence_snapshot WHERE snapshot_id = ?", [row["snapshot_id"]], con=c)
        if old:
            row["created_ts"] = old[0]["created_ts"]
        db.upsert("evidence_snapshot", [row], key="snapshot_id", con=c)
    return row


def read(snapshot_id: str, con=None) -> dict | None:
    """The stored evidence of a snapshot, checked against its sha256 (None when the row or file is missing)."""
    import json

    rows = db.rows("SELECT * FROM evidence_snapshot WHERE snapshot_id = ?", [snapshot_id], con=con)
    if not rows:
        return None
    p = paths.ROOT / rows[0]["path"]
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != rows[0]["sha256"]:
        raise ValueError(f"snapshot {snapshot_id} doesn't match its sha256")
    return json.loads(text)
