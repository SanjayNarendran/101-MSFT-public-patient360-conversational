"""Physician fee schedule amounts for the edits, from ccc.drg.pricing for every year (CY2025, CY2026, CY2027), plus the
relative value file's endoscopy payment indicators that the pricing rows don't carry.

ENDOSCOPY holds MULT PROC 3 and the ENDO BASE code for the endoscopy families the app meets, read once from the CMS
relative value files (RVU26A and RVU27A agree for these codes). They are indicator letters and code numbers, no fee
amounts: every dollar comes from ccc.drg.pricing's ref_pfs_rvu, ref_pfs_gpci and ref_pfs_cf, so there is one source of
fee numbers.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from ccc import db

ENDOSCOPY_FAMILIES = {
    "29870": ["29871", "29873", "29874", "29875", "29876", "29877", "29879", "29880", "29881", "29882", "29883", "29884",
              "29885", "29886", "29887"],  # knee arthroscopy
    "29805": ["29806", "29807", "29822", "29823", "29824", "29827", "29828"],  # shoulder arthroscopy
    "43235": ["43239", "43247", "43248", "43249", "43251"],  # upper GI endoscopy
    "43200": ["43202"],  # esophagoscopy
    "45378": ["45380", "45384", "45385", "45390"],  # colonoscopy
    "45330": ["45331", "45338"],  # flexible sigmoidoscopy
    "52000": ["52204", "52214", "52224", "52234", "52235", "52240"],  # cystourethroscopy
    "31231": ["31237", "31254", "31255", "31267", "31276"],  # nasal endoscopy
    "58555": ["58558", "58563"],  # hysteroscopy
}
ENDOSCOPY = {code: {"mult_proc": "3", "endo_base": base} for base, fam in ENDOSCOPY_FAMILIES.items() for code in fam}


def indicators(code: str) -> dict:
    return ENDOSCOPY.get(str(code), {})


# Anesthesia: CMS's anesthesia base units for the codes the cases bill, checked against CMS's file
# CY_2022_Anesthesia_Base_Units_110921 (https://www.cms.gov/files/zip/2022-anesthesia-base-units-cpt-code.zip, still the
# current release: CMS republishes it only when units change), and the modifiers that pay half (medical direction or
# supervision).
ANES_BASE_UNITS = {"01400": 4, "01961": 7, "01967": 5, "01968": 2}
ANES_HALF = {"QK", "QX", "QY"}
STATE_NAMES = {"NC": "North Carolina", "SC": "South Carolina"}


def anesthesia_amount(code: str, minutes, dos, state: str = "NC", modifiers=(), con=None) -> dict | None:
    """Medicare's anesthesia amount: (base units + time units, the minutes over 15 to one decimal) times the state's
    anesthesia conversion factor for the year (ref_pfs_cf, from CMS's ANES file). None for a code without base units,
    no minutes, or a year that isn't loaded."""
    base = ANES_BASE_UNITS.get(str(code))
    if base is None or not minutes:
        return None
    d = dos if isinstance(dos, dt.date) else dt.date.fromisoformat(str(dos)[:10])
    vid = f"pfs-cy{d.year}"
    with db.use(con) as c:
        cf = db.scalar("SELECT cf FROM ref_pfs_cf WHERE version_id = ? AND note = ?",
                       [vid, f"Anesthesia conversion factor for {STATE_NAMES.get(state, state)}."], con=c)
    if cf is None:
        return None
    time_units = (Decimal(int(minutes)) / 15).quantize(Decimal("0.1"), ROUND_HALF_UP)
    amount = (base + time_units) * Decimal(str(cf))
    if any(str(m) in ANES_HALF for m in modifiers or ()):
        amount /= 2
    return {"code": str(code), "amount": float(amount.quantize(Decimal("0.01"), ROUND_HALF_UP)), "base_units": base,
            "time_units": float(time_units), "cf": float(cf), "version_id": vid}


def medicare_amount(code: str, dos, state: str = "NC", facility: bool = True, con=None, ctx: dict | None = None,
                    modifier: str = "", units: int = 1) -> dict | None:
    """The Medicare fee schedule amount for a code on a date through ccc.drg.pricing. ctx is the pricing context (a
    pinned pricing_pfs version, mode and as_of), so a replay prices with the fee schedule it chose. None when the code
    or the year isn't loaded."""
    from ccc.drg import pricing  # noqa: PLC0415

    with db.use(con) as c:
        try:
            p = pricing.price_professional({"code": code, "dos": dos, "state": state, "units": units,
                                            "setting": "facility" if facility else "nonfacility",
                                            "modifiers": [modifier] if modifier else []},
                                           "medicare", {"mode": "reprice", **(ctx or {}), "con": c})
        except (LookupError, ValueError, TypeError):
            return None
    ind = indicators(code)
    return {"code": code, "amount": p["amount"],
            "version_id": ((p.get("versions") or {}).get("pricing_pfs") or {}).get("version_id"),
            "mult_proc": ind.get("mult_proc"), "endo_base": ind.get("endo_base"), "global_days": p.get("global_days")}
