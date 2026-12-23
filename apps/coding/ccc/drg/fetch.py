"""Downloads of public reference files, recorded in data/reference/MANIFEST.json.

Several build agents write the manifest, so every write takes a lock, re-reads the file and merges one entry.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parents[2]

try:  # F1b's paths module, when it exists
    from ccc import paths as _paths  # type: ignore

    REF = Path(getattr(_paths, "REF", APP / "data" / "reference"))
except Exception:  # pragma: no cover - used before the platform module lands
    REF = APP / "data" / "reference"

MANIFEST = REF / "MANIFEST.json"
USER_AGENT = (
    "CodingCommandCenter/0.1 (+https://github.com/SanjayNarendran/"
    "101-MSFT-public-patient360-conversational)"
)
OWNER = "F1c"


class OfflineMissing(FileNotFoundError):
    """A file the build needs isn't on disk and --offline forbids the download."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@contextlib.contextmanager
def _manifest_lock():
    REF.mkdir(parents=True, exist_ok=True)
    lock = REF / ".MANIFEST.lock"
    with open(lock, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _read_manifest() -> object:
    if not MANIFEST.exists():
        return {"files": []}
    try:
        return json.loads(MANIFEST.read_text())
    except json.JSONDecodeError:
        return {"files": []}


def _entries(doc: object) -> list[dict]:
    """The manifest's list of file entries, whatever shape another agent gave it."""
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict):
        if isinstance(doc.get("files"), list):
            return doc["files"]
        if all(isinstance(v, dict) for v in doc.values()):
            return [dict(v, path=v.get("path", k)) for k, v in doc.items()]
    return []


def manifest_entries() -> list[dict]:
    return list(_entries(_read_manifest()))


def manifest_entry(rel_path: str) -> dict | None:
    for e in manifest_entries():
        if e.get("path") == rel_path:
            return e
    return None


def record(rel_path: str, url: str, *, version: str | None = None, note: str | None = None,
           last_modified: str | None = None, fetched_at: str | None = None) -> dict:
    """Merge one file's entry into the manifest (keyed by its path under data/reference)."""
    path = REF / rel_path
    entry = {
        "path": rel_path,
        "url": url,
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "fetched_at": fetched_at or dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": version,
        "owner": OWNER,
    }
    if last_modified:
        entry["last_modified"] = last_modified
    if note:
        entry["note"] = note
    with _manifest_lock():
        doc = _read_manifest()
        if isinstance(doc, dict) and not isinstance(doc.get("files"), list) and doc and all(
                isinstance(v, dict) for v in doc.values()):
            old = doc.get(rel_path) or {}
            if old.get("sha256") == entry["sha256"]:
                entry["fetched_at"] = old.get("fetched_at", entry["fetched_at"])
            doc[rel_path] = {k: v for k, v in entry.items() if k != "path"}
        else:
            if isinstance(doc, list):
                doc = {"files": doc}
            if not isinstance(doc, dict):
                doc = {"files": []}
            files = doc.setdefault("files", [])
            for i, old in enumerate(files):
                if old.get("path") == rel_path:
                    if old.get("sha256") == entry["sha256"]:
                        entry["fetched_at"] = old.get("fetched_at", entry["fetched_at"])
                    files[i] = entry
                    break
            else:
                files.append(entry)
            files.sort(key=lambda e: e.get("path", ""))
        tmp = MANIFEST.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        os.replace(tmp, MANIFEST)
    return entry


def fetch(url: str, rel_path: str, *, version: str | None = None, offline: bool = False,
          note: str | None = None, refresh: bool = False, min_bytes: int = 64,
          headers: dict | None = None, timeout: float = 180.0, expect_zip: bool | None = None) -> Path:
    """Return the local copy of url at data/reference/rel_path, downloading it when it's missing."""
    dest = REF / rel_path
    if dest.exists() and dest.stat().st_size >= min_bytes and not refresh:
        if manifest_entry(rel_path) is None:
            record(rel_path, url, version=version, note=note)
        return dest
    if offline:
        raise OfflineMissing(f"{rel_path} isn't downloaded yet; run the build without --offline")
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    hdrs.update(headers or {})
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            with httpx.stream("GET", url, headers=hdrs, follow_redirects=True, timeout=timeout) as r:
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        f.write(chunk)
                last_modified = r.headers.get("last-modified")
            if part.stat().st_size < min_bytes:
                raise IOError(f"{url} returned {part.stat().st_size} bytes")
            if expect_zip or (expect_zip is None and rel_path.lower().endswith(".zip")):
                if not zipfile.is_zipfile(part):
                    raise IOError(f"{url} didn't return a zip file")
            os.replace(part, dest)
            record(rel_path, url, version=version, note=note, last_modified=last_modified)
            return dest
        except Exception as e:  # network hiccups and throttling
            last_err = e
            time.sleep(2 * (attempt + 1))
    if part.exists():
        part.unlink()
    raise RuntimeError(f"download failed for {url}: {last_err}")


def save_bytes(rel_path: str, data: bytes, url: str, *, version: str | None = None,
               note: str | None = None) -> Path:
    """Store a response fetched some other way (an API page, a browser download) and record it."""
    dest = REF / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    record(rel_path, url, version=version, note=note)
    return dest


def get_json(url: str, rel_path: str, *, version: str | None = None, offline: bool = False,
             params: dict | None = None, note: str | None = None, refresh: bool = False):
    """GET a JSON API response once, keep it under data/reference and return it parsed."""
    dest = REF / rel_path
    if dest.exists() and not refresh:
        if manifest_entry(rel_path) is None:
            record(rel_path, url, version=version, note=note)
        return json.loads(dest.read_text())
    if offline:
        raise OfflineMissing(f"{rel_path} isn't downloaded yet; run the build without --offline")
    import httpx

    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = httpx.get(url, params=params, headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                          follow_redirects=True, timeout=120)
            r.raise_for_status()
            data = r.json()
            full = str(r.url)
            save_bytes(rel_path, json.dumps(data, indent=1).encode(), full, version=version, note=note)
            return data
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed for {url}: {last_err}")


def unzip(zip_path: Path, dest_dir: Path | None = None) -> Path:
    """Extract a zip next to itself (once) and return the folder."""
    dest_dir = dest_dir or zip_path.with_suffix("")
    stamp = dest_dir / ".unzipped"
    if stamp.exists() and stamp.read_text().strip() == sha256_file(zip_path):
        return dest_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = (dest_dir / info.filename).resolve()
            if not str(target).startswith(str(dest_dir.resolve())):
                continue
            z.extract(info, dest_dir)
    stamp.write_text(sha256_file(zip_path))
    return dest_dir
