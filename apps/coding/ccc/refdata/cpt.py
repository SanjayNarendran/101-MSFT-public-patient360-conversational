"""The curated CPT table (demo_labels.json): the CPT codes the app uses, with our own short labels.

CPT descriptors are licensed by the AMA, so only codes, our labels and dates are stored. Each CPT year becomes a
version (cpt-2025, cpt-2026, cpt-2027) holding the codes valid in that calendar year.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from .common import CPT_CURATED

COPYRIGHT = "CPT © American Medical Association. All rights reserved."


def load_curated(path: Path = CPT_CURATED) -> dict:
    data = json.loads(path.read_text())
    seen = set()
    for c in data["codes"]:
        key = (c["family"], c["code"])
        if key in seen:
            raise ValueError(f"duplicate curated code {key}")
        seen.add(key)
        if not c.get("label"):
            raise ValueError(f"curated code {c['code']} has no label")
        for f in ("valid_from", "valid_to"):
            if c.get(f):
                dt.date.fromisoformat(c[f])
    data["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return data


def _overlaps(c: dict, start: dt.date, end: dt.date) -> bool:
    vf = dt.date.fromisoformat(c["valid_from"]) if c.get("valid_from") else None
    vt = dt.date.fromisoformat(c["valid_to"]) if c.get("valid_to") else None
    return (vf is None or vf < end) and (vt is None or vt > start)


def versions(data: dict) -> list[dict]:
    out = []
    for year, y in sorted(data["cpt_years"].items()):
        out.append({
            "version_id": f"cpt-{year}", "family": "cpt", "label": f"CY{year}",
            "valid_from": y["valid_from"], "valid_to": y["valid_to"], "published_on": y.get("published_on"),
            "source_url": y.get("source_url"), "source_sha256": data["sha256"],
            "notes": (f"CPT {year} codes the app uses, from ccc/refdata/demo_labels.json: our own short labels, "
                      f"no AMA descriptors. Publication date from the AMA's release announcement. {COPYRIGHT}"),
        })
    return out


def code_rows(data: dict) -> list[dict]:
    """ref_code rows for the CPT codes, one per CPT year in which each code is valid."""
    rows = []
    for v in versions(data):
        start, end = dt.date.fromisoformat(v["valid_from"]), dt.date.fromisoformat(v["valid_to"])
        for c in data["codes"]:
            if c["family"] != "cpt" or not _overlaps(c, start, end):
                continue
            extra = {k: c[k] for k in ("group", "kind", "change_2027", "successors", "successor_note", "global_days",
                                       "note", "valid_from", "valid_to") if c.get(k) not in (None, [], "")}
            extra["label_source"] = "own"
            rows.append({"family": "cpt", "code": c["code"], "version_id": v["version_id"],
                         "short_label": c["label"], "long_label": None,
                         "billable": c.get("kind") != "modifier", "chapter": c.get("section"), "extra": extra})
    return rows


def hcpcs_app_labels(data: dict) -> dict[str, dict]:
    """Our labels for the HCPCS Level II codes the app uses (their validity comes from the CMS files)."""
    return {c["code"]: {"app_label": c["label"], **({"app_note": c["note"]} if c.get("note") else {})}
            for c in data["codes"] if c["family"] == "hcpcs"}
