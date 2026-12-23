"""Parsers for CMS-HCC risk adjustment files: the ICD-10-CM mapping (CSV in the mappings zip) and, from CMS's
Python model software, HCC labels, relative factors and hierarchies."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

from .common import norm_code, text, zip_member

# Mapping column headers -> model keys.
_MODEL_COLUMNS = {
    "cms-hcc esrd model category v21": "ESRD_V21",
    "cms-hcc esrd model category v24": "ESRD_V24",
    "cms-hcc model category v22": "V22",
    "cms-hcc model category v24": "V24",
    "cms-hcc model category v28": "V28",
    "rxhcc model category v08": "RXHCC_V08",
}


def parse_mapping(data: bytes) -> tuple[list[dict], dict]:
    """-> (rows of {code, model, hcc, payment_year_flag}, header info)."""
    rows = list(csv.reader(io.StringIO(text(data))))
    head = next(i for i, r in enumerate(rows) if r and r[0].replace("\n", " ").strip().lower() == "diagnosis code")
    header = [h.replace("\n", " ").strip() for h in rows[head]]
    title_lines = [r[0] for r in rows[:head] if r and r[0].strip()]
    cat_cols: dict[str, int] = {}
    flag_cols: dict[str, int] = {}
    flag_year = None
    for i, h in enumerate(header):
        low = h.lower()
        m = re.match(r"(.*?) for (\d{4}) payment year$", low)
        if m and m.group(1) in _MODEL_COLUMNS:
            flag_cols[_MODEL_COLUMNS[m.group(1)]] = i
            flag_year = m.group(2)
        elif low in _MODEL_COLUMNS:
            cat_cols[_MODEL_COLUMNS[low]] = i
    out = []
    for r in rows[head + 1:]:
        if not r or not r[0].strip():
            continue
        code = norm_code(r[0])
        for model, ci in cat_cols.items():
            hcc = r[ci].strip() if ci < len(r) else ""
            if not hcc:
                continue
            fi = flag_cols.get(model)
            flag = r[fi].strip().lower() if fi is not None and fi < len(r) else ""
            out.append({"code": code, "model": model, "hcc": hcc,
                        "payment_year_flag": True if flag == "yes" else (False if flag == "no" else None)})
    return out, {"title": title_lines, "flag_year": flag_year, "header": header}


def read_mapping(zip_path: Path) -> tuple[list[dict], dict]:
    return parse_mapping(zip_member(zip_path, r"mappings\.csv$"))


def _csv_rows(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text(data))))


def read_software_v28(zip_path: Path) -> dict:
    """Labels, factors and hierarchies for V28 from CMS's Python model software (a zip of per-model zips)."""
    with zipfile.ZipFile(zip_path) as outer:
        inner_name = next((n for n in outer.namelist() if re.match(r"CMS_HCC_v28_.*\.zip$", n)), None)
        if inner_name is None:
            return {"labels": [], "hierarchies": []}
        inner = zipfile.ZipFile(io.BytesIO(outer.read(inner_name)))
    names = inner.namelist()

    def member(suffix: str) -> bytes | None:
        n = next((x for x in names if x.endswith(suffix)), None)
        return inner.read(n) if n else None

    labels = []
    factors = member("V28_CE_Relative_Factors.csv")
    if factors:
        rows = _csv_rows(factors)
        hdr = [h.strip() for h in rows[0]]
        for r in rows[1:]:
            if not r or not r[0].strip().upper().startswith("HCC"):
                continue
            var = r[0].strip().upper()
            vals = {hdr[i]: (float(r[i]) if r[i].strip() else None) for i in range(2, min(len(hdr), len(r)))}
            labels.append({"model": "V28", "hcc": var[3:], "label": r[1].strip(),
                           "factor_community_nondual_aged": vals.get("COMMUNITY_NA"), "factors": vals})
    hierarchies = []
    hier = member("V28_HCC_Hierarchies.csv")
    if hier:
        for r in _csv_rows(hier)[1:]:
            if r and r[0].strip():
                hierarchies.append({"model": "V28", "hcc": r[0].strip().upper().removeprefix("HCC"),
                                    "drops": [x.strip().upper().removeprefix("HCC") for x in r[1:] if x.strip()]})
    return {"labels": labels, "hierarchies": hierarchies, "package": inner_name}
