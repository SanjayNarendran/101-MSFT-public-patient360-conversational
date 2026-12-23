"""Index every code the reference encounters and the challenge set use, checked against the official files.

    .venv/bin/python apps/coding/scenarios/code_index.py

Writes data/cases/code_index.json: for each ICD-10-CM and ICD-10-PCS code, whether it is valid in FY2026 and FY2027
(with its title), whether it is on the POA-exempt list, and for each CPT/HCPCS code whether the CY2026 and CY2027
physician fee schedule relative value files list it (no CPT descriptors are copied). tests/test_cases*.py check the
cases against this index, and the index against the official files whenever they are present.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from casekit import APP, CASES, dump, sha256  # noqa: E402

REF = APP / "data" / "reference"
CHALLENGE = APP / "data" / "challenge"
CM_FILES = {"FY2026": ("icd10cm/FY2026/2026-code-descriptions-tabular-order.zip", r"icd10cm_codes_2026\.txt$"),
            "FY2027": ("icd10cm/FY2027/2027-code-descriptions-tabular-order.zip", r"icd10cm_codes_2027\.txt$")}
PCS_FILES = {"FY2026": ("icd10pcs/FY2026/2026-icd-10-pcs-order-file-long-and-abbreviated-titles.zip",
                        r"icd10pcs_order_2026\.txt$"),
             "FY2027": ("icd10pcs/FY2027/2027-icd-10-pcs-order-file-long-abbreviated-titles.zip",
                        r"icd10pcs_order_2027\.txt$")}
POA_FILES = {"FY2026": ("icd10cm/FY2026/2026-poa-exempt-codes.zip", r"POAexemptCodesFY26\.txt$"),
             "FY2027": ("icd10cm/FY2027/2027-poa-exempt-codes.zip", r"POAexemptCodesFY27\.txt$")}
PFS_FILES = {"CY2026": ("pricing/rvu26a-updated-12-29-2025.zip", r"PPRRVU2026_Jan_nonQPP\.csv$"),
             "CY2027": ("pricing/rvu27a-updated-12-08-2026.zip", r"PPRRVU2027_Jan\.csv$")}


def member(rel: str, pattern: str) -> tuple[bytes, dict]:
    z = REF / rel
    with zipfile.ZipFile(z) as f:
        for info in f.infolist():
            if re.search(pattern, info.filename):
                return f.read(info), {"file": f"{rel}!{info.filename}", "sha256": sha256(z)}
    raise FileNotFoundError(f"{pattern} not in {rel}")


def cm_codes(fy: str) -> tuple[dict, dict]:
    raw, src = member(*CM_FILES[fy])
    out = {}
    for line in raw.decode("latin-1").splitlines():
        code, title = line[:8].strip(), line[8:].strip()
        if code:
            out[code] = title
    return out, src


def pcs_codes(fy: str) -> tuple[dict, dict]:
    raw, src = member(*PCS_FILES[fy])
    out = {}
    for line in raw.decode("latin-1").splitlines():
        if len(line) > 16 and line[14] == "1":
            out[line[6:13].strip()] = line[77:].strip()
    return out, src


def poa_exempt(fy: str) -> tuple[set, dict]:
    raw, src = member(*POA_FILES[fy])
    codes = set()
    for line in raw.decode("latin-1").splitlines():
        parts = line.split("\t")
        if len(parts) > 1 and re.fullmatch(r"[A-Z][0-9][0-9A-Z.]{1,6}", parts[1].strip()):
            codes.add(parts[1].strip().replace(".", ""))
    return codes, src


def pfs_codes(cy: str) -> tuple[set, dict]:
    raw, src = member(*PFS_FILES[cy])
    codes = set()
    for row in csv.reader(io.StringIO(raw.decode("latin-1"))):
        if row and re.fullmatch(r"[0-9A-Z]{5}", row[0]):
            codes.add(row[0])
    return codes, src


def collect() -> dict[str, set]:
    """Every code in the case and challenge files, by code system."""
    found: dict[str, set] = {"icd10cm": set(), "icd10pcs": set(), "cpt_hcpcs": set()}

    def add(code, field: str) -> None:
        if isinstance(code, str) and re.fullmatch(r"[0-9A-Z]{3,7}", code):
            if field == "pro_code":
                found["cpt_hcpcs"].add(code)
            elif field == "px":
                found["icd10pcs"].add(code)
            elif field == "dx":
                found["icd10cm"].add(code)
            else:
                k = "icd10pcs" if len(code) == 7 and code[0].isdigit() else (
                    "cpt_hcpcs" if re.fullmatch(r"\d{5}|\d{4}[A-Z]|G\d{4}", code) else "icd10cm")
                found[k].add(code)

    def walk(o, parent: str = "") -> None:
        if isinstance(o, dict):
            is_px = parent in ("px", "account_px") or "px_date" in o
            is_pro = parent in ("pro", "pro_charges", "lines") or "modifiers" in o
            is_dx = parent in ("problem_list", "account_dx")
            for k, v in o.items():
                if k == "code":
                    add(v, "px" if is_px else ("pro_code" if is_pro else ("dx" if is_dx else "")))
                elif k in ("code_from", "code_to", "from_code"):
                    add(v, "")
                elif k in ("dx", "codes", "adds", "codes_after_correction") and isinstance(v, list):
                    for x in v:
                        if isinstance(x, str):
                            add(x, "dx" if k != "codes" else "")
                        else:
                            walk(x, k)
                else:
                    walk(v, k)
        elif isinstance(o, list):
            for x in o:
                walk(x, parent)

    files = [p for d in sorted(CASES.glob("c[0-9]-*")) for p in (d / "case.json", d / "truth.json",
                                                                   d / "expected.json")]
    files += sorted((CHALLENGE / "cases").glob("ch-*.json"))
    for p in files:
        walk(json.loads(p.read_text(encoding="utf-8")))
    return found


def build() -> dict:
    found = collect()
    cm = {fy: cm_codes(fy) for fy in CM_FILES}
    pcs = {fy: pcs_codes(fy) for fy in PCS_FILES}
    poa = {fy: poa_exempt(fy) for fy in POA_FILES}
    pfs = {cy: pfs_codes(cy) for cy in PFS_FILES}
    out = {"note": "Generated by _authoring/code_index.py from the official files; do not edit.",
           "sources": {**{f"icd10cm_{fy}": v[1] for fy, v in cm.items()},
                       **{f"icd10pcs_{fy}": v[1] for fy, v in pcs.items()},
                       **{f"poa_exempt_{fy}": v[1] for fy, v in poa.items()},
                       **{f"pfs_{cy}": v[1] for cy, v in pfs.items()}},
           "icd10cm": {}, "icd10pcs": {}, "cpt_hcpcs": {}}
    for code in sorted(found["icd10cm"]):
        out["icd10cm"][code] = {fy: (code in cm[fy][0]) for fy in cm} | {
            "title": cm["FY2027"][0].get(code) or cm["FY2026"][0].get(code),
            "poa_exempt": {fy: code in poa[fy][0] for fy in poa}}
    for code in sorted(found["icd10pcs"]):
        out["icd10pcs"][code] = {fy: (code in pcs[fy][0]) for fy in pcs} | {
            "title": pcs["FY2027"][0].get(code) or pcs["FY2026"][0].get(code)}
    for code in sorted(found["cpt_hcpcs"]):
        out["cpt_hcpcs"][code] = {cy: code in pfs[cy][0] for cy in pfs}
    return out


def main() -> None:
    idx = build()
    dump(CASES / "code_index.json", idx)
    n = {k: len(idx[k]) for k in ("icd10cm", "icd10pcs", "cpt_hcpcs")}
    print("wrote", CASES / "code_index.json", n)


if __name__ == "__main__":
    main()
