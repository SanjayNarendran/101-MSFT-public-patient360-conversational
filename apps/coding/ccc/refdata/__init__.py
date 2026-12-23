"""Code sets: download, parse, load and look up ICD-10-CM/PCS, CPT, HCPCS, SMM, CMS-HCC and Elixhauser by date.

    from ccc import refdata
    refdata.is_valid("icd10cm", "O00.31", "2026-10-01")        # True (new in FY2027)
    refdata.lookup("icd10cm", "D6859", "2026-12-09")["label"]   # 'Other primary thrombophilia'
    refdata.index_lookup(["Pre-eclampsia", "severe", "complicating", "childbirth"], "2026-12-09")["code"]  # 'O1414'
    refdata.seventh_char_rule("O321XX0", "2026-12-09")["chars"]["0"]  # 'not applicable or unspecified'
    refdata.hcc_for("N18.32", "2026-12-01")["hccs"][0]["hcc"]   # '328'

Build: .venv/bin/python apps/coding/build/ref_codesets.py [--offline].
"""

from .api import (
    CPT_NOTICE,
    check,
    clear_cache,
    describe,
    elixhauser_for,
    hcc_for,
    index_lookup,
    is_valid,
    lookup,
    notes,
    seventh_char_rule,
    smm_indicator,
    using,
    version_for,
    versions,
)
from .common import dotted, norm_code

__all__ = [
    "CPT_NOTICE", "check", "clear_cache", "describe", "dotted", "elixhauser_for", "hcc_for",
    "index_lookup", "is_valid", "lookup", "norm_code", "notes", "seventh_char_rule", "smm_indicator", "using",
    "version_for", "versions",
]
