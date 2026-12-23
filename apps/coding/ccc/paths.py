"""Every path the app uses, in one place.

    from ccc import paths
    paths.DB_PATH            # data/coding.duckdb (CCC_DB overrides it)

Environment overrides, read when this module is imported:
    CCC_DB       the DuckDB file (tests point it at a scratch file)
    CCC_SYSTEM   the health system profile in data/profiles/ (default contoso-health)
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # apps/coding
REPO = ROOT.parent.parent                              # the repository root

PKG = ROOT / "ccc"
BUILD = ROOT / "build"
SERVER = ROOT / "server"
TOOLS = ROOT / "tools"
TESTS = ROOT / "tests"
WEB = ROOT / "web"
WEB_DIST = WEB / "dist"
MEDIA = ROOT / "media"

DATA = ROOT / "data"
REF = DATA / "reference"                               # downloaded public files (gitignored)
MANIFEST = REF / "MANIFEST.json"                       # URL, SHA-256 and fetch date of every download (committed)
CASES = DATA / "cases"                                 # the five reference encounters
CHALLENGE = DATA / "challenge"                         # the frozen challenge set
PROFILES = DATA / "profiles"                           # health system profiles
CW = DATA / "changewatch"                              # change watch seed, snapshots and state
LLM_CACHE = DATA / "llm-cache"                         # model outputs keyed by input hash and model
GENERATED = DATA / "generated"                         # generated data (gitignored)
CHATS = DATA / "chats"                                 # saved chats (gitignored)

DB_PATH = Path(os.environ.get("CCC_DB") or DATA / "coding.duckdb")

DEFAULT_SYSTEM = "contoso-health"
SYSTEM_ID = os.environ.get("CCC_SYSTEM") or DEFAULT_SYSTEM
TIMEZONE = "America/New_York"                          # every naive TIMESTAMP in the database is local time here

PORT = int(os.environ.get("CCC_PORT") or 8774)
WEB_DEV_PORT = 5179


def profile_path(system_id: str | None = None) -> Path:
    """The profile JSON for a health system (default: the active one)."""
    return PROFILES / f"{system_id or SYSTEM_ID}.json"
