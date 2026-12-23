"""A database for the engines' tests: F1c's reference (DRG, pricing, profile), the ICD-10, HCPCS, CPT, SMM, HCC and
Elixhauser code sets from data/reference, the registry seeds and the five reference cases.

The reference part is built once into apps/coding/.pytest_cache/ccc-engines/ (rebuilt when the reference manifest or
the loaders change); prepare() then adds what changes with the code (schemas, seeds, cases) to a copy. No network.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
from pathlib import Path

from ccc import db, paths

CACHE = paths.ROOT / ".pytest_cache" / "ccc-engines"


def reference_ready() -> bool:
    from ccc.drg import testing as drg_testing

    return drg_testing.reference_ready() and (paths.REF / "icd10cm").exists() and (paths.REF / "MANIFEST.json").exists()


def _fingerprint(base: Path) -> str:
    h = hashlib.sha256(base.name.encode())
    h.update((paths.REF / "MANIFEST.json").read_bytes())
    for p in sorted((paths.ROOT / "ccc" / "refdata").glob("*.py")) + sorted((paths.ROOT / "ccc" / "refdata").glob("*.sql")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def base_db() -> Path:
    """The cached reference database (built on first use)."""
    from ccc.drg import testing as drg_testing
    from ccc.refdata import load

    base = drg_testing.build_test_db()
    path = CACHE / f"base-{_fingerprint(base)}.duckdb"
    if path.exists():
        return path
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob("base-*.duckdb*"):
        old.unlink()
    tmp = CACHE / f"building-{os.getpid()}.duckdb"
    shutil.copy(base, tmp)
    with db.connect(path=tmp) as con:
        load.load_all(con, log=lambda *a: None)
    os.replace(tmp, path)
    return path


def _build_cases_module():
    spec = importlib.util.spec_from_file_location("ccc_build_cases", paths.BUILD / "build_cases.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prepare(path: Path) -> dict:
    """Copy the reference database to `path` and add the schemas, the registry seeds and the reference cases.
    CCC_DB must point at `path` while the caller uses it."""
    from ccc import refdata, rules
    from ccc.reconcile import store

    shutil.copy(base_db(), path)
    bc = _build_cases_module()
    with db.connect(path=path) as con:
        try:
            db.apply_schemas(con)
        except db.SchemaError:
            pass  # another module's schema failing doesn't stop these tables
        bc.ensure_tables(con)
        rules.seed(con)
        cases = [bc.read_case(d) for d in bc.case_dirs()]
        loaded = bc.load(cases, con)
        bc.load_providers(con)
        seeded = store.seed_all(con)
    refdata.clear_cache()
    return {"cases": loaded["rows"], "seeded": seeded}
