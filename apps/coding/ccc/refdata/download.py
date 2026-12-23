"""Polite, idempotent downloads of the code-set files, recorded in data/reference/MANIFEST.json.

One request at a time, an honest user agent, robots.txt respected. A file already on disk is kept (pass refresh=True
to fetch it again). Several build agents write the manifest, so every write takes the shared lock
(data/reference/.MANIFEST.lock), re-reads the file and merges one entry by path; entries other agents wrote are kept.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import email.utils
import fcntl
import hashlib
import json
import os
import re
import time
import urllib.robotparser
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import sources
from .common import MANIFEST, REF, USER_AGENT

OWNER = "F1a"
PAUSE_SECONDS = 1.0


class OfflineMissing(FileNotFoundError):
    """A file isn't on disk and offline mode forbids downloading it."""


@dataclass
class Result:
    family: str
    folder: str
    kind: str
    path: str
    status: str          # cached, downloaded, missing, failed, skipped
    detail: str = ""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --- manifest -------------------------------------------------------------------------------------------------

def _manifest_path(ref: Path) -> Path:
    return MANIFEST if ref == REF else ref / "MANIFEST.json"


@contextlib.contextmanager
def _lock(ref: Path):
    ref.mkdir(parents=True, exist_ok=True)
    with open(ref / ".MANIFEST.lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _read(path: Path):
    if not path.exists():
        return {"files": []}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {"files": []}


def manifest_entries(ref: Path = REF) -> list[dict]:
    doc = _read(_manifest_path(ref))
    if isinstance(doc, dict) and isinstance(doc.get("files"), list):
        return list(doc["files"])
    if isinstance(doc, list):
        return list(doc)
    if isinstance(doc, dict):
        return [dict(v, path=v.get("path", k)) for k, v in doc.items() if isinstance(v, dict)]
    return []


def manifest_entry(rel_path: str, ref: Path = REF) -> dict | None:
    return next((e for e in manifest_entries(ref) if e.get("path") == rel_path), None)


def record(rel_path: str, url: str, *, version: str, family: str, ref: Path = REF,
           last_modified: str | None = None, note: str | None = None, fetched_at: str | None = None) -> dict:
    """Merge one file's entry (keyed by its path under data/reference) into the manifest."""
    path = ref / rel_path
    entry = {
        "path": rel_path,
        "url": url,
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "fetched_at": fetched_at or dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": version,
        "family": family,
        "owner": OWNER,
    }
    if last_modified:
        entry["last_modified"] = last_modified
    if note:
        entry["note"] = note
    mpath = _manifest_path(ref)
    with _lock(ref):
        doc = _read(mpath)
        if isinstance(doc, list):
            doc = {"files": doc}
        if not isinstance(doc, dict):
            doc = {"files": []}
        if not isinstance(doc.get("files"), list):
            # A keyed-by-path manifest: keep its shape.
            old = doc.get(rel_path) or {}
            if old.get("sha256") == entry["sha256"]:
                entry["fetched_at"] = old.get("fetched_at", entry["fetched_at"])
                entry.setdefault("last_modified", old.get("last_modified"))
            doc[rel_path] = {k: v for k, v in entry.items() if k != "path" and v is not None}
        else:
            files = doc["files"]
            for i, old in enumerate(files):
                if old.get("path") == rel_path:
                    if old.get("sha256") == entry["sha256"]:
                        entry["fetched_at"] = old.get("fetched_at", entry["fetched_at"])
                        if not entry.get("last_modified") and old.get("last_modified"):
                            entry["last_modified"] = old["last_modified"]
                    files[i] = entry
                    break
            else:
                files.append(entry)
            files.sort(key=lambda e: e.get("path", ""))
        tmp = mpath.with_name(mpath.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        os.replace(tmp, mpath)
    return entry


# --- polite HTTP ----------------------------------------------------------------------------------------------

class Fetcher:
    """One request at a time with a pause between requests, and robots.txt checked per host."""

    def __init__(self, pause: float = PAUSE_SECONDS, log=print):
        import httpx

        self._client = httpx.Client(headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
                                    follow_redirects=True, timeout=httpx.Timeout(300.0, connect=30.0))
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last = 0.0
        self.pause = pause
        self.log = log

    def close(self):
        self._client.close()

    def _wait(self):
        gap = time.monotonic() - self._last
        if gap < self.pause:
            time.sleep(self.pause - gap)
        self._last = time.monotonic()

    def allowed(self, url: str) -> bool:
        if "?" in url:  # cms.gov disallows every query string; none of our URLs needs one
            return False
        host = urlsplit(url).netloc
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._wait()
                r = self._client.get(f"https://{host}/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
                self._robots[host] = rp
            except Exception:
                self._robots[host] = None   # unreadable robots.txt: proceed, as crawlers conventionally do
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def get_to(self, url: str, dest: Path, *, attempts: int = 3) -> str | None:
        """Stream url into dest (atomically). Returns the Last-Modified header."""
        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        err: Exception | None = None
        for attempt in range(attempts):
            try:
                self._wait()
                with self._client.stream("GET", url) as r:
                    r.raise_for_status()
                    with open(part, "wb") as f:
                        for chunk in r.iter_bytes(1 << 16):
                            f.write(chunk)
                    last_modified = r.headers.get("last-modified")
                _check(part, url)
                os.replace(part, dest)
                return last_modified
            except PermissionError:
                raise
            except Exception as e:  # throttling or a dropped connection: back off and retry
                err = e
                time.sleep(3 * (attempt + 1))
        if part.exists():
            part.unlink()
        raise RuntimeError(f"download failed for {url}: {err}")


def _check(path: Path, url: str) -> None:
    size = path.stat().st_size
    if size < 64:
        raise IOError(f"{url} returned {size} bytes")
    low = url.lower()
    if low.endswith(".zip") and not zipfile.is_zipfile(path):
        raise IOError(f"{url} didn't return a zip file")
    if low.endswith(".xlsx") and not zipfile.is_zipfile(path):
        raise IOError(f"{url} didn't return an Excel file")
    if low.endswith(".pdf"):
        with open(path, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise IOError(f"{url} didn't return a PDF")


def _http_date(value: str | None) -> str | None:
    """'Thu, 14 May 2026 13:53:18 GMT' -> '2026-05-14' (America/New_York calendar date)."""
    if not value:
        return None
    try:
        ts = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    try:
        from zoneinfo import ZoneInfo

        ts = ts.astimezone(ZoneInfo("America/New_York"))
    except Exception:  # pragma: no cover
        pass
    return ts.date().isoformat()


# --- the catalog ----------------------------------------------------------------------------------------------

def rel_path(release: sources.Release, f: sources.RefFile, folder: str | None = None) -> str:
    return f"{release.family}/{folder or release.folder}/{f.name}"


def smm_folder(ref: Path = REF) -> str | None:
    """The newest saved copy of the CDC page (folders are named by the page's DC.date)."""
    base = ref / "smm"
    if not base.is_dir():
        return None
    dated = sorted(p.parent.name for p in base.glob("*/icd.html"))
    return dated[-1] if dated else None


def _page_date(html: str) -> str | None:
    m = re.search(r'name="DC\.date"\s+content="(\d{4}-\d{2}-\d{2})', html)
    if m:
        return m.group(1)
    m = re.search(r'property="cdc:last_updated"\s+content="([^"]+)"', html)
    if m:
        try:
            return dt.datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()
        except ValueError:
            return None
    return None


def _fetch_smm(fetcher: Fetcher, release: sources.Release, ref: Path, refresh: bool, offline: bool) -> Result:
    f = release.files[0]
    have = smm_folder(ref)
    if have and not refresh:
        rel = f"smm/{have}/icd.html"
        if manifest_entry(rel, ref) is None:
            record(rel, f.url, version=have, family="smm", ref=ref)
        return Result("smm", have, f.kind, rel, "cached")
    if offline:
        return Result("smm", have or "", f.kind, "", "missing", "offline and no saved copy")
    staging = ref / "smm" / "_incoming.html"
    last_modified = fetcher.get_to(f.url, staging)
    text = staging.read_text(encoding="utf-8", errors="replace")
    if "Severe Maternal Morbidity" not in text and "severe maternal morbidity" not in text.lower():
        staging.unlink()
        raise IOError("the CDC page didn't contain the severe maternal morbidity table")
    folder = _page_date(text) or dt.date.today().isoformat()
    dest = ref / "smm" / folder / "icd.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging, dest)
    rel = f"smm/{folder}/icd.html"
    record(rel, f.url, version=folder, family="smm", ref=ref, last_modified=last_modified,
           note="page date from its DC.date meta tag")
    return Result("smm", folder, f.kind, rel, "downloaded")


def fetch_release(fetcher: Fetcher | None, release: sources.Release, *, ref: Path = REF, refresh: bool = False,
                  offline: bool = False, log=print) -> list[Result]:
    if release.family == "smm":
        try:
            return [_fetch_smm(fetcher, release, ref, refresh, offline)]
        except Exception as e:
            return [Result("smm", "", "page", "", "failed", str(e))]
    out: list[Result] = []
    for f in release.files:
        rel = rel_path(release, f)
        dest = ref / rel
        if dest.is_file() and dest.stat().st_size > 0 and not refresh:
            if manifest_entry(rel, ref) is None:
                record(rel, f.url, version=release.folder, family=release.family, ref=ref)
            out.append(Result(release.family, release.folder, f.kind, rel, "cached"))
            continue
        if offline or fetcher is None:
            out.append(Result(release.family, release.folder, f.kind, rel, "missing", "offline"))
            continue
        try:
            last_modified = fetcher.get_to(f.url, dest)
            record(rel, f.url, version=release.folder, family=release.family, ref=ref,
                   last_modified=last_modified)
            log(f"  fetched {rel} ({dest.stat().st_size:,} bytes)")
            out.append(Result(release.family, release.folder, f.kind, rel, "downloaded"))
        except Exception as e:
            log(f"  FAILED  {rel}: {e}")
            out.append(Result(release.family, release.folder, f.kind, rel, "failed", str(e)))
    return out


def fetch_all(*, families: list[str] | None = None, ref: Path = REF, refresh: bool = False, offline: bool = False,
              log=print) -> list[Result]:
    fetcher = None if offline else Fetcher(log=log)
    results: list[Result] = []
    try:
        for release in sources.ALL:
            if families and release.family not in families:
                continue
            results.extend(fetch_release(fetcher, release, ref=ref, refresh=refresh, offline=offline, log=log))
    finally:
        if fetcher is not None:
            fetcher.close()
    return results


def last_modified_date(rel: str, ref: Path = REF) -> str | None:
    e = manifest_entry(rel, ref)
    return _http_date(e.get("last_modified")) if e else None
