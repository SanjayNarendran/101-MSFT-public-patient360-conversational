"""Constants and directories for the change watch.

Directories are read at call time so tests and the live smoke run can point them elsewhere:
    CCC_CW_DIR        base for snapshots/ and state/ (default data/changewatch)
    CCC_CW_LLM_CACHE  LLM cache (default data/llm-cache/changewatch)
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from ccc import paths

USER_AGENT = "CodingCommandCenter/0.1 (+mailto:demo@example.com)"
ROBOTS_TOKEN = "codingcommandcenter"  # the product token robots.txt groups are matched against

FAMILIES = ("federal", "code_sets", "quality", "state", "payers", "clinical", "internal")
METHODS = ("api", "sitemap", "file", "rss", "json_index", "page", "email")
KINDS = ("final", "proposed", "correction", "bulletin", "guidance", "meeting", "expected")
STATUSES = ("detected", "needs_review", "confirmed", "dismissed")
SOURCE_STATUSES = ("ok", "no_change", "failed", "skipped")
AFFECTS = ("F", "P", "Q", "V", "Y", "C")
AFFECTS_LABELS = {"F": "facility coding", "P": "professional billing", "Q": "quality reporting",
                  "V": "vital records", "Y": "payers", "C": "documentation"}
MODULES = ("inpatient", "denials", "quality", "status", "emergency", "profee", "outpatient", "hcc", "births",
           "crossrecord")
READINESS_KEYS = ("rule_drafted", "tests_passing", "approved", "staff_told")

HORIZON_BACK_DAYS = 183     # the change watch view runs from six months back ...
HORIZON_AHEAD_DAYS = 366    # ... to twelve months ahead
BASELINE_DAYS = 60          # on a source's first check, sitemap and listing entries changed this recently become items
SNAPSHOTS_KEPT = 30         # per source; older snapshot files are pruned (their rows stay)


def cw_dir() -> Path:
    return Path(os.environ.get("CCC_CW_DIR") or paths.CW)


def snapshots_dir() -> Path:
    return cw_dir() / "snapshots"


def state_dir() -> Path:
    return cw_dir() / "state"


def seed_path() -> Path:
    return Path(__file__).with_name("seed.json")


def llm_cache_dir() -> Path:
    return Path(os.environ.get("CCC_CW_LLM_CACHE") or paths.LLM_CACHE / "changewatch")


def now() -> dt.datetime:
    """Naive America/New_York time, as everywhere in the database (CCC_NOW fixes it)."""
    from ccc import db

    return db.now()


def horizon(today: dt.date) -> tuple[dt.date, dt.date]:
    return today - dt.timedelta(days=HORIZON_BACK_DAYS), today + dt.timedelta(days=HORIZON_AHEAD_DAYS)
