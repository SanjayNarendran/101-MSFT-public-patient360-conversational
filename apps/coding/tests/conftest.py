"""Shared test setup for apps/coding (owner F1b; other agents may add fixtures here).

- Puts apps/coding (for `ccc`) and apps/coding/server (for `sse`, `api_*`, `server`) on sys.path.
- Tests marked @pytest.mark.network are skipped unless CCC_NETWORK=1 or --network is given.
- Background jobs stay off in tests (CCC_JOBS=0), so a TestClient never starts the change watch.
- pytest's scratch directories go under apps/coding/.pytest_cache/tmp (gitignored) rather than the system temp dir.
- Fixture `ccc_db`: a fresh database file with every schema applied, with CCC_DB pointing at it for the test.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent
for p in (APP, APP / "server"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

os.environ.setdefault("CCC_JOBS", "0")
_TEMP = APP / ".pytest_cache" / "tmp"
_TEMP.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(_TEMP))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--network", action="store_true", default=False, help="run tests that need the internet")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "network: needs the internet; skipped unless CCC_NETWORK=1 or --network")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--network") or os.environ.get("CCC_NETWORK") == "1":
        return
    skip = pytest.mark.skip(reason="needs the internet (set CCC_NETWORK=1 or pass --network)")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def ccc_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A new database with every schema applied; CCC_DB points at it for the duration of the test."""
    from ccc import db

    path = tmp_path / "coding.duckdb"
    monkeypatch.setenv("CCC_DB", str(path))
    db.apply_schemas()
    return path
