"""Parser for the CMS HCPCS Level II alpha-numeric quarterly file (fixed width, record layout in the zip)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from .common import zip_member

ACTION_CODES = {
    "A": "added", "B": "administrative data and long description changed", "C": "long description changed",
    "D": "discontinued", "F": "administrative data changed", "N": "no maintenance", "P": "payment changed",
    "R": "reactivated", "S": "short description changed", "T": "miscellaneous change",
}


def _date(s: str) -> str | None:
    s = s.strip()
    if len(s) == 8 and s.isdigit():
        return dt.date(int(s[:4]), int(s[4:6]), int(s[6:])).isoformat()
    return None


def parse_alpha_numeric(data: bytes) -> list[dict]:
    """One dict per procedure code or modifier. Record id 3/4 = procedure line/continuation, 7/8 = modifier.
    Dental (D) codes are skipped: their descriptors belong to the American Dental Association."""
    out: list[dict] = []
    cur: dict | None = None
    for raw in data.decode("latin-1").splitlines():
        line = raw.rstrip("\r\n").ljust(320)
        ric = line[10]
        if ric in "37":
            modifier = ric == "7"
            code = line[3:5].strip() if modifier else line[0:5].strip()
            cur = {
                "code": code,
                "modifier": modifier,
                "long_label": line[11:91].strip(),
                "short_label": line[91:119].strip(),
                "pricing": line[119:121].strip() or None,
                "coverage": line[229].strip() or None,
                "betos": line[256:259].strip() or None,
                "tos": line[260].strip() or None,
                "added": _date(line[268:276]),
                "action_effective": _date(line[276:284]),
                "terminated": _date(line[284:292]),
                "action": line[292].strip() or None,
            }
            if not code or (not modifier and code.startswith("D")):
                cur = None
                continue
            out.append(cur)
        elif ric in "48" and cur is not None:
            more = line[11:91].strip()
            if more:
                cur["long_label"] = f"{cur['long_label']} {more}".strip()
    return out


def read_alpha_numeric(zip_path: Path) -> list[dict]:
    return parse_alpha_numeric(zip_member(zip_path, r"(^|/)HCPC\d{4}_[A-Z]{3}_ANWEB[^/]*\.txt$"))
