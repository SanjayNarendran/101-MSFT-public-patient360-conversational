"""Parser for the AHRQ HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM reference workbook."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .common import norm_code


def parse_reference(data: bytes) -> dict:
    """-> {"measures": [{measure, abbr, label, uses_poa}], "map": [{code, flag, measure}]}"""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    measures = []
    for r in wb["Comorbidity_Measures"].iter_rows(values_only=True):
        abbr = str(r[0] or "").strip()
        if not abbr.startswith("CMR_"):
            continue
        measures.append({"measure": abbr[4:], "abbr": abbr, "label": " ".join(str(r[1] or "").split()),
                         "uses_poa": str(r[2] or "").strip().lower() == "yes"})
    names = {m["measure"] for m in measures}
    rows = wb["DX_to_Comorb_Mapping"].iter_rows(values_only=True)
    header = None
    out = []
    for r in rows:
        if header is None:
            if r and str(r[0] or "").strip().lower().startswith("icd-10-cm diagnosis"):
                header = [str(h or "").strip() for h in r]
            continue
        code = norm_code(r[0])
        if not code:
            continue
        for i in range(3, len(header)):
            if str(r[i]).strip() in ("1", "1.0"):
                flag = header[i]
                measure = flag if flag in names else next((n for n in names if flag.startswith(n + "_")), flag)
                out.append({"code": code, "flag": flag, "measure": measure})
    wb.close()
    return {"measures": measures, "map": out}


def read_reference(path: Path) -> dict:
    """The reference workbook itself, or the one inside the tool's zip."""
    if path.suffix.lower() == ".xlsx":
        return parse_reference(path.read_bytes())
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().startswith("cmr-reference-file") and n.endswith(".xlsx"))
        return parse_reference(z.read(name))
