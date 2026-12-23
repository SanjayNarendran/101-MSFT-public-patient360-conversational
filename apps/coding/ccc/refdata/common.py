"""Paths, code formatting and date helpers shared by the code-set modules."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

PKG = Path(__file__).resolve().parent
APP = PKG.parents[1]

try:  # F1b's paths module
    from ccc import paths as _paths

    REF = Path(_paths.REF)
    MANIFEST = Path(getattr(_paths, "MANIFEST", REF / "MANIFEST.json"))
except Exception:  # pragma: no cover - only before the platform module exists
    REF = APP / "data" / "reference"
    MANIFEST = REF / "MANIFEST.json"


def db_path() -> Path:
    """The DuckDB file, read at call time so tests can point CCC_DB elsewhere."""
    import os

    env = os.environ.get("CCC_DB")
    if env:
        return Path(env)
    try:
        from ccc import paths

        return Path(paths.DB_PATH)
    except Exception:  # pragma: no cover
        return APP / "data" / "coding.duckdb"


CPT_CURATED = PKG / "demo_labels.json"
USER_AGENT = "CodingCommandCenter/0.1 (+mailto:demo@example.com)"

FAMILIES = ("icd10cm", "icd10pcs", "cpt", "hcpcs", "smm", "hcc", "elixhauser")

_FAMILY_ALIASES = {
    "icd10cm": "icd10cm", "icd-10-cm": "icd10cm", "cm": "icd10cm",
    "icd10pcs": "icd10pcs", "icd-10-pcs": "icd10pcs", "pcs": "icd10pcs",
    "cpt": "cpt", "hcpcs": "hcpcs", "smm": "smm", "hcc": "hcc", "elixhauser": "elixhauser",
}


def family_key(family: str) -> str:
    key = _FAMILY_ALIASES.get(str(family).strip().lower())
    if key is None:
        raise ValueError(f"unknown code family {family!r}")
    return key


def norm_code(code: str | None) -> str:
    """Codes are stored without dots or spaces, in upper case ('o14.14' -> 'O1414')."""
    if code is None:
        return ""
    return re.sub(r"[\s.]", "", str(code)).upper()


def dotted(code: str, family: str = "icd10cm") -> str:
    """ICD-10-CM codes get their dot back after the third character; other families show as stored."""
    code = norm_code(code)
    if family == "icd10cm" and len(code) > 3 and "-" not in code:
        return f"{code[:3]}.{code[3:]}"
    return code


def to_date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return dt.date.fromisoformat(value.strip()[:10])
    raise TypeError(f"not a date: {value!r}")


def zip_member(zip_path: Path, pattern: str) -> bytes:
    """The bytes of the first member (shortest name) whose path matches the regex, searching nested zips too."""
    import io
    import zipfile

    rx = re.compile(pattern, re.I)
    with zipfile.ZipFile(zip_path) as z:
        names = sorted((n for n in z.namelist() if rx.search(n) and not n.endswith("/")), key=len)
        if names:
            return z.read(names[0])
        for inner in (n for n in z.namelist() if n.lower().endswith(".zip")):
            try:
                return zip_member(io.BytesIO(z.read(inner)), pattern)  # type: ignore[arg-type]
            except FileNotFoundError:
                continue
    raise FileNotFoundError(f"no member matching {pattern!r} in {zip_path}")


def zip_names(zip_path: Path) -> list[str]:
    import zipfile

    with zipfile.ZipFile(zip_path) as z:
        return z.namelist()


def text(data: bytes) -> str:
    """CMS text files are mostly ASCII; a few carry Windows-1252 characters."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def to_timestamp(value) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        return dt.datetime.fromisoformat(value.strip()).replace(tzinfo=None)
    raise TypeError(f"not a timestamp: {value!r}")
