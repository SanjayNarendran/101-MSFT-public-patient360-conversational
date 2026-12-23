"""Snapshot files under data/changewatch/snapshots/<source_id>/ (gitignored): the raw bytes gzip'd and the normalized
text beside them, named by fetch time and normalized hash. Item excerpts for the reader live in <source_id>/items/."""
from __future__ import annotations

import datetime as dt
import gzip
from pathlib import Path

from .config import SNAPSHOTS_KEPT, snapshots_dir
from .normalize import sha256


def write(source_id: str, fetched_ts: dt.datetime, raw: bytes, normalized: str, sub: str = "") -> dict:
    """Store one snapshot; returns the cw_snapshot row (path relative to the snapshots directory). `sub` puts it in
    a subfolder (item pages go in <source_id>/items)."""
    raw_sha, norm_sha = sha256(raw), sha256(normalized)
    rel = f"{source_id}/{sub}" if sub else source_id
    folder = snapshots_dir() / rel
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{fetched_ts:%Y%m%dT%H%M%S}-{norm_sha[:12]}"
    (folder / f"{stem}.raw.gz").write_bytes(gzip.compress(raw, mtime=0))
    (folder / f"{stem}.txt").write_text(normalized, encoding="utf-8")
    if not sub:
        prune(source_id)
    return {"source_id": source_id, "fetched_ts": fetched_ts, "sha256": raw_sha, "normalized_sha256": norm_sha,
            "path": f"{rel}/{stem}.raw.gz"}


def text_path(rel: str) -> Path:
    return snapshots_dir() / rel.replace(".raw.gz", ".txt")


def read_text(rel: str | None) -> str | None:
    if not rel:
        return None
    p = text_path(rel) if rel.endswith(".raw.gz") else snapshots_dir() / rel
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def read_raw(rel: str | None) -> bytes | None:
    if not rel:
        return None
    try:
        return gzip.decompress((snapshots_dir() / rel).read_bytes())
    except OSError:
        return None


def write_item_text(source_id: str, item_id: str, text: str) -> str:
    """An excerpt for the reader (the lines a changed page added); returns its relative path."""
    folder = snapshots_dir() / source_id / "items"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{item_id}-{sha256(text)[:12]}.txt"
    (folder / name).write_text(text, encoding="utf-8")
    return f"{source_id}/items/{name}"


def prune(source_id: str, keep: int = SNAPSHOTS_KEPT) -> None:
    folder = snapshots_dir() / source_id
    stems = sorted({p.name.split(".")[0] for p in folder.glob("*.raw.gz")})
    for stem in stems[:-keep] if len(stems) > keep else []:
        for p in folder.glob(f"{stem}.*"):
            p.unlink(missing_ok=True)
