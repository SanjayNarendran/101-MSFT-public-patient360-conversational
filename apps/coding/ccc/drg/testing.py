"""A scratch database for tests: every schema, the DRG and pricing tables, their versions and the profile.

Built from the files already in data/reference (no network) into apps/coding/.pytest_cache/f1c/, and rebuilt only
when the manifest, the loaders or the profile change.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from . import fetch

CACHE = fetch.APP / ".pytest_cache" / "f1c"


def _fingerprint() -> str:
    h = hashlib.sha256()
    here = Path(__file__).resolve().parent
    for p in sorted([*here.glob("*.py"), *here.glob("*.sql"), *(here.parent / "profile").glob("*.py"),
                     *(here.parent / "profile").glob("*.sql"), *(here.parent / "rules").glob("*.sql"),
                     fetch.APP / "data" / "profiles" / "contoso-health.json"]):
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    for e in fetch.manifest_entries():
        if e.get("owner") == fetch.OWNER:
            h.update(f"{e.get('path')}:{e.get('sha256')}".encode())
    return h.hexdigest()[:16]


def reference_ready() -> bool:
    """True when the files the DRG build reads are on disk."""
    from . import load

    try:
        load.download_all(offline=True)
        return True
    except fetch.OfflineMissing:
        return False


def build_test_db() -> Path:
    """Path of a database with the F1c reference loaded; CCC_DB must point at it while tests use it."""
    from ccc import db
    from ccc.profile import load as profile_load

    from . import load

    fp = _fingerprint()
    path = CACHE / f"ref-{fp}.duckdb"
    if path.exists():
        return path
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob("ref-*.duckdb*"):
        old.unlink()
    tmp = CACHE / f"building-{os.getpid()}.duckdb"
    if tmp.exists():
        tmp.unlink()
    saved = os.environ.get("CCC_DB")
    os.environ["CCC_DB"] = str(tmp)
    try:
        try:
            db.apply_schemas()
        except db.SchemaError:
            pass  # another module's schema failing doesn't stop these tables
        files = load.download_all(offline=True)
        with db.connect(path=tmp) as con:
            load.load_drg(con, files)
            load.load_pricing(con, files)
            load.register_versions(con, files)
            profile = profile_load.read("contoso-health")
            profile_load.load(profile, con)
        os.replace(tmp, path)
    finally:
        if saved is None:
            os.environ.pop("CCC_DB", None)
        else:
            os.environ["CCC_DB"] = saved
    return path
