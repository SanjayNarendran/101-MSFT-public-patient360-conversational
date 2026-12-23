"""Prices facility and professional claims under the versions in force (or chosen) for their dates.

    price(account, payer, ctx) -> {method, base, weight, amount, notes, versions, ...}
    price_outpatient(claim, payer, ctx) -> {method, amount, lines, primary, wage_index, notes, versions, ...}
    price_professional(charge, payer, ctx) -> {method, rvus, gpci, cf, amount, notes, versions, ...}

A weight, rate or fee that isn't loaded raises PriceLookupError, a KeyError and so a LookupError, with a plain message:
MS-DRG 998 and 999 (no weight), a DRG or code the year's table doesn't have, a date outside the loaded years.

account: {hospital_id or ccn, discharge_date, drg (or the claim codes to group: pdx, sdx, px, age, sex, ...)}.
payer:   a payer row (dict with kind and pricing JSON) or a payer_id.
ctx:     {mode: 'reprice' (default) or 'reproduce', as_of, versions: {family: version_id}, release, con, system_id}.
         release pins an IPPS release as a whole: an id from RELEASES ('ipps-fy2027-fr', 'ipps-fy2027-cn',
         'ipps-fy2026') or a set {msdrg_weights, pricing_ipps}; the weights, standardized amounts and wage index then
         come from the same document. A pin in versions of one of them alone brings the rest of its release.

Medicare IPPS pays the operating standardized amount (labor share times the hospital's wage index, plus the
nonlabor share) times the paid MS-DRG weight. Left out: outlier payments, indirect medical education, disproportionate
share and uncompensated care, capital, new-technology add-ons, and the value-based purchasing, readmissions and HAC
adjustments. Medicare OPPS pays APCs from the year's Addendum A and B (CY2025 to CY2027), 60 percent wage-adjusted with
the IPPS wage index of the same-numbered fiscal year; price_outpatient says what it leaves out. Commercial, Medicare
Advantage and Medicaid outpatient percentages are illustrative.
"""

from __future__ import annotations

import datetime as dt
import statistics
from typing import Any

from ccc import db

from . import versions as V

class PriceLookupError(KeyError):
    """A weight, rate or fee the price needs isn't loaded. A KeyError (so a LookupError) whose str() is the message."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


UNGROUPABLE = {"998": "principal diagnosis invalid as discharge diagnosis", "999": "ungroupable"}

LEFT_OUT = ("Operating payment only: outlier payments, indirect medical education, disproportionate share and "
            "uncompensated care, capital, new-technology add-ons, and the value-based purchasing, readmissions "
            "and HAC adjustments are left out.")


# --------------------------------------------------------------------------------------------- versions

def _d(x) -> dt.date:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    if not x:
        raise ValueError("a date is required (discharge_date for an account, dos for a professional charge)")
    return dt.date.fromisoformat(str(x)[:10])


def pick(family: str, on_date, ctx: dict | None = None, con=None) -> dict | None:
    """The version of a family for a date under the context's clock (repricing by default)."""
    from ccc import rules

    ctx = ctx or {}
    pinned = (ctx.get("versions") or {}).get(family)
    mode = ctx.get("mode") or "reprice"
    return rules.select_version(family, _d(on_date), as_of=ctx.get("as_of"), mode=mode, version_id=pinned,
                                system_id=ctx.get("system_id"), con=con)


def pick_or_latest(family: str, on_date, ctx: dict | None = None, con=None) -> tuple[dict | None, str | None]:
    """pick(), or the latest recorded version of the family when none is valid on the date (with a note saying so)."""
    v = pick(family, on_date, ctx, con)
    if v is not None:
        return v, None
    from ccc import rules

    every = [x for x in rules.versions(family, con=con) if x.get("valid_from")]
    if not every:
        return None, None
    latest = max(every, key=lambda x: (x["valid_from"], x["recorded_at"] or dt.datetime.min))
    if latest["valid_from"] > _d(on_date):
        return None, None
    return latest, (f"No {family} version is valid on {_d(on_date)}; {latest['label']} (valid "
                    f"{latest['valid_from']} to {latest['valid_to']}) stands in.")


RELEASE_FAMILIES = ("msdrg_weights", "pricing_ipps")
RELEASES = V.RELEASES


def release_of(version_id: str | None) -> str | None:
    """The IPPS release a weights or rates version belongs to ('CMS-1849-FR' -> 'ipps-fy2027-fr'), or None."""
    for rid, r in RELEASES.items():
        if version_id in (rid, r["msdrg_weights"], r["pricing_ipps"]):
            return rid
    return None


def release_pins(ctx: dict | None) -> tuple[dict, str | None]:
    """ctx's version pins with the IPPS release filled in, and the release they make up (None when unpinned or mixed).

    ctx['release'] (an id or a set) pins the weights and the rates together; a pin in ctx['versions'] of either one
    alone brings the other from its release. Explicit pins in ctx['versions'] win over ctx['release'].
    """
    ctx = ctx or {}
    pins = dict(ctx.get("versions") or {})
    rel = ctx.get("release")
    if rel:
        if isinstance(rel, str):
            if rel not in RELEASES:
                raise PriceLookupError(f"Unknown IPPS release {rel}; the releases are {', '.join(RELEASES)}.")
            rel = RELEASES[rel]
        for fam in RELEASE_FAMILIES:
            if rel.get(fam):
                pins.setdefault(fam, rel[fam])
    for fam in RELEASE_FAMILIES:
        rid = release_of(pins.get(fam))
        if rid:
            for other in RELEASE_FAMILIES:
                pins.setdefault(other, RELEASES[rid][other])
    ids = {release_of(pins.get(f)) for f in RELEASE_FAMILIES}
    return pins, (ids.pop() if len(ids) == 1 else None)


def _vinfo(v: dict | None) -> dict | None:
    if not v:
        return None
    return {"version_id": v["version_id"], "label": v.get("label"), "family": v.get("family"),
            "reason": (v.get("selection") or {}).get("reason")}


# --------------------------------------------------------------------------------------------- lookups

def _hospital(account: dict, con) -> dict:
    hid, ccn = account.get("hospital_id"), account.get("ccn")
    if hid:
        rows = db.rows("SELECT * FROM hospital WHERE hospital_id = ?", [hid], con=con)
    else:
        rows = db.rows("SELECT * FROM hospital WHERE ccn = ? AND campus_of IS NULL", [ccn], con=con)
    if rows:
        return rows[0]
    if ccn:
        return {"hospital_id": None, "ccn": ccn, "state": account.get("state"), "name": None}
    raise PriceLookupError(f"Unknown hospital {hid or ccn}.")


def _payer(payer: Any, con) -> dict:
    if isinstance(payer, dict):
        return payer
    rows = db.rows("SELECT * FROM payer WHERE payer_id = ?", [payer], con=con)
    if not rows:
        raise PriceLookupError(f"Unknown payer {payer}.")
    return rows[0]


def _no_wage_index(ccn: str, version_id: str) -> str:
    if len(str(ccn)) == 6 and str(ccn)[2:4] == "13":
        return (f"CCN {ccn} is a critical access hospital: Medicare pays it 101 percent of reasonable cost, not "
                f"under the IPPS or OPPS, and its costs aren't loaded.")
    return f"No wage index for CCN {ccn} in {version_id}."


def medicare_base(ccn: str, version_id: str, con=None, update_case: str = "full") -> dict:
    """Operating base for a hospital: labor share times its wage index plus the nonlabor share."""
    wi = db.rows("SELECT wage_index, out_migration, cmi FROM ref_wage_index WHERE version_id = ? AND ccn = ?",
                 [version_id, ccn], con=con)
    if not wi:
        raise PriceLookupError(_no_wage_index(ccn, version_id))
    w = wi[0]["wage_index"] + (wi[0]["out_migration"] or 0.0)
    band = "gt1" if w > 1 else "le1"
    r = db.rows("SELECT labor, nonlabor, labor_share, rate FROM ref_ipps_rate WHERE version_id = ? AND "
                "component = 'operating' AND wage_band = ? AND update_case = ?", [version_id, band, update_case],
                con=con)[0]
    base = round(r["labor"] * w + r["nonlabor"], 2)
    return {"base": base, "wage_index": round(w, 4), "labor": r["labor"], "nonlabor": r["nonlabor"],
            "labor_share": r["labor_share"], "standardized_amount": r["rate"], "band": band}


def drg_weight(drg: str, version_id: str, con=None) -> dict:
    d = str(drg).zfill(3)
    r = db.rows("SELECT weight, weight_capped, title, mdc, type FROM ref_drg WHERE version_id = ? AND drg = ?",
                [version_id, d], con=con)
    if not r:
        raise PriceLookupError(f"MS-DRG {d} isn't in the {version_id} weights, so the account can't be priced.")
    if r[0]["weight"] is None or r[0]["weight_capped"] is None:
        raise PriceLookupError(f"MS-DRG {d} ({(r[0]['title'] or '').lower()}) has no relative weight in "
                               f"{version_id}; the account can't be priced until its codes group to a payable DRG.")
    return r[0]


def nc_base(ccn: str, version_id: str, con=None) -> dict:
    rows = db.rows("SELECT base_rate, dba_name FROM ref_nc_base_rate WHERE version_id = ? AND ccn = ? "
                   "ORDER BY base_rate DESC", [version_id, ccn], con=con)
    if rows:
        return {"base": rows[0]["base_rate"], "basis": "nc_medicaid", "source_name": rows[0]["dba_name"]}
    med = db.rows("SELECT medicaid_id, max(base_rate) AS r FROM ref_nc_base_rate WHERE version_id = ? "
                  "GROUP BY medicaid_id", [version_id], con=con)
    m = round(statistics.median(r["r"] for r in med), 2)
    return {"base": m, "basis": "illustrative",
            "note": f"No NC Medicaid base rate for CCN {ccn}; the median of the {len(med)} hospital rates "
                    f"(${m:,.2f}) stands in, illustrative."}


def nc_weight(drg: str, version_id: str, con=None) -> dict:
    d = str(drg).zfill(3)
    r = db.rows("SELECT weight, title FROM ref_nc_drg_weight WHERE version_id = ? AND drg = ?",
                [version_id, d], con=con)
    if not r or r[0]["weight"] is None:
        raise PriceLookupError(f"MS-DRG {d} has no NC Medicaid weight in {version_id} (NC pays psychiatric stays "
                               f"per diem, which isn't loaded), so the account can't be priced.")
    return r[0]


# --------------------------------------------------------------------------------------------- facility

def _drg_for(account: dict, discharge: dt.date) -> tuple[str, dict | None]:
    if account.get("drg"):
        return str(account["drg"]).zfill(3), None
    from . import grouper, pygrouper

    claim = {k: account[k] for k in ("pdx", "sdx", "px", "age", "sex", "discharge_status", "admit_dx", "los",
                                     "pdx_poa") if k in account}
    claim["discharge_date"] = str(discharge)
    res = grouper.group(claim) if grouper.available() else pygrouper.group_py(claim)
    return res["drg"], res


def _medicare(drg: str, h: dict, discharge: dt.date, ctx: dict, con) -> dict:
    pins, _ = release_pins(ctx)
    ctx = {**ctx, "versions": pins}
    wv = pick("msdrg_weights", discharge, ctx, con)
    rv = pick("pricing_ipps", discharge, ctx, con)
    if not wv or not rv:
        raise PriceLookupError(f"No Medicare IPPS weights or rates are loaded for a discharge on {discharge} "
                               f"(FY2026 and FY2027 are).")
    w = drg_weight(drg, wv["version_id"], con)
    b = medicare_base(h["ccn"], rv["version_id"], con)
    amount = round(b["base"] * w["weight_capped"], 2)
    rw, rr = release_of(wv["version_id"]), release_of(rv["version_id"])
    notes = [f"Base ${b['base']:,.2f} = ${b['labor']:,.2f} labor x wage index {b['wage_index']} + "
             f"${b['nonlabor']:,.2f} nonlabor ({rv['label']}); weight {w['weight_capped']} ({wv['label']}).", LEFT_OUT]
    if rw != rr:
        notes.insert(1, f"Mixed release: the weights come from {wv['version_id']} and the standardized amount and "
                        f"wage index from {rv['version_id']}, because both were pinned.")
    return {"method": "medicare_ipps", "drg": drg, "drg_title": w["title"], "weight": w["weight_capped"],
            "weight_before_cap": w["weight"], "base": b["base"], "amount": amount, "wage_index": b["wage_index"],
            "standardized_amount": b["standardized_amount"], "labor_share": b["labor_share"],
            "release": rw if rw == rr else None, "mixed_release": rw != rr,
            "versions": {"msdrg_weights": _vinfo(wv), "pricing_ipps": _vinfo(rv)}, "notes": notes}


def price(account: dict, payer: Any, ctx: dict | None = None) -> dict:
    """Facility payment for one inpatient account under the payer's method."""
    ctx = dict(ctx or {})
    with db.use(ctx.get("con")) as con:
        p = _payer(payer, con)
        h = _hospital(account, con)
        discharge = _d(account.get("discharge_date") or account.get("discharge_ts"))
        drg, grouped = _drg_for(account, discharge)
        if not drg or not str(drg).strip("0 "):
            raise PriceLookupError("The account has no MS-DRG to price.")
        if drg in UNGROUPABLE:
            raise PriceLookupError(f"MS-DRG {drg} ({UNGROUPABLE[drg]}) has no relative weight; the account can't be "
                                   f"priced until its codes group to a payable DRG.")
        rule = (p.get("pricing") or {}).get("inpatient") or {}
        method = rule.get("method") or "medicare_ipps"
        out: dict
        if method == "medicare_ipps":
            out = _medicare(drg, h, discharge, ctx, con)
        elif method == "pct_medicare":
            m = _medicare(drg, h, discharge, ctx, con)
            pct = float(rule.get("pct", 1.0))
            out = {**m, "method": "pct_medicare", "pct": pct, "base": round(m["base"] * pct, 2),
                   "amount": round(m["amount"] * pct, 2), "illustrative": bool(rule.get("illustrative")),
                   "notes": [f"{pct:.0%} of the Medicare amount ${m['amount']:,.2f}.", rule.get("note") or "",
                             *m["notes"]]}
        elif method == "nc_medicaid_drg":
            if h.get("state") and h["state"] != "NC":
                raise ValueError(f"NC Medicaid pricing for a {h['state']} hospital")
            wv, wnote = pick_or_latest("pricing_nc_medicaid_weights", max(discharge, dt.date(2026, 10, 1)), ctx, con)
            bv, bnote = pick_or_latest("pricing_nc_medicaid_base", discharge, ctx, con)
            if not wv or not bv:
                raise PriceLookupError(f"No NC Medicaid weights or base rates are loaded for a discharge on "
                                       f"{discharge}.")
            w = nc_weight(drg, wv["version_id"], con)
            b = nc_base(h["ccn"], bv["version_id"], con)
            pct = float(rule.get("pct_of_ffs", 1.0))
            amount = round(b["base"] * w["weight"] * pct, 2)
            notes = [f"NC Medicaid base ${b['base']:,.2f} ({bv['label']}) x NC weight {w['weight']} for MS-DRG {drg} "
                     f"({wv['label']})."]
            if discharge < dt.date(2026, 10, 1):
                notes.append("NC's v43.1 weights aren't loaded; the v44 weights stand in for this pre-October 2026 "
                             "discharge.")
            notes += [n for n in (wnote, bnote) if n]
            if b.get("note"):
                notes.append(b["note"])
            if rule.get("note"):
                notes.append(rule["note"])
            notes.append("Outlier payments and per diem psychiatric rates are left out.")
            out = {"method": "nc_medicaid_drg", "drg": drg, "drg_title": w["title"], "weight": w["weight"],
                   "base": b["base"], "amount": amount, "pct_of_ffs": pct, "basis": b["basis"],
                   "illustrative": b["basis"] == "illustrative",
                   "versions": {"pricing_nc_medicaid_weights": _vinfo(wv), "pricing_nc_medicaid_base": _vinfo(bv)},
                   "notes": notes}
        elif method == "aprdrg_placeholder":
            m = _medicare(drg, h, discharge, ctx, con)
            pct = float(rule.get("pct", 0.85))
            out = {**m, "method": "aprdrg_placeholder", "placeholder": True, "illustrative": True, "pct": pct,
                   "base": round(m["base"] * pct, 2), "amount": round(m["amount"] * pct, 2),
                   "notes": [rule.get("note") or "APR-DRG v42 placeholder.", *m["notes"]]}
        else:
            raise ValueError(f"unknown pricing method {method}")
        out.update({"payer_id": p.get("payer_id"), "hospital_id": h.get("hospital_id"), "ccn": h.get("ccn"),
                    "discharge_date": str(discharge), "basis": out.get("basis") or rule.get("basis"),
                    "mode": ctx.get("mode") or "reprice"})
        if grouped:
            out["grouped"] = {k: grouped.get(k) for k in ("drg", "mdc", "severity", "version", "grouper")}
        out["notes"] = [n for n in out["notes"] if n]
        return out


# --------------------------------------------------------------------------------------------- outpatient facility

OPPS_LEFT_OUT = ("Left out: outlier and pass-through payments, the rural sole community hospital and cancer hospital "
                 "adjustments, the reduction for hospitals that don't report outpatient quality data, C-APC "
                 "complexity adjustments, composite APCs and the I/OCE edits. The amount includes the patient's "
                 "coinsurance.")
# Status indicators the OPPS doesn't pay on an outpatient hospital claim, in our words.
SI_NOT_PAID = {
    "A": "paid under another fee schedule, not the OPPS",
    "B": "not paid under the OPPS on an outpatient hospital claim; the hospital bills another code",
    "C": "inpatient only; not paid on an outpatient claim",
    "D": "deleted code", "E1": "not covered by Medicare", "E2": "not covered by Medicare",
    "F": "paid at reasonable cost", "L": "paid at reasonable cost", "M": "not billed to Medicare on a hospital claim",
    "Q4": "a laboratory test, packaged or paid under the clinical laboratory fee schedule (not loaded)",
}
NOT_WAGE_ADJUSTED = {"G", "H", "K"}  # drugs, biologicals and pass-through devices
OBSERVATION_HOURS = 8


def opps_code(code: str, version_id: str, con=None) -> dict | None:
    r = db.rows("SELECT h.code, h.si, h.apc, h.rate, a.title AS apc_title FROM ref_opps_hcpcs h LEFT JOIN ref_opps_apc a "
                "ON a.version_id = h.version_id AND a.apc = h.apc WHERE h.version_id = ? AND h.code = ?",
                [version_id, code], con=con)
    return r[0] if r else None


def opps_apc(apc: str, version_id: str, con=None) -> dict | None:
    r = db.rows("SELECT apc, title, si, weight, rate FROM ref_opps_apc WHERE version_id = ? AND apc = ?",
                [version_id, apc], con=con)
    return r[0] if r else None


def opps_wage(ccn: str, year: int, ctx: dict | None = None, con=None, opps_version_id: str | None = None) -> dict:
    """The hospital's OPPS wage adjustment for a calendar year: the OPPS uses the IPPS wage index of the fiscal year
    with the same number (CY2027 uses FY2027's). Before FY2026, the earliest loaded year stands in, with a note."""
    from ccc import rules

    v = pick("pricing_ipps", dt.date(year, 1, 1), ctx, con)
    stand_in = v is None
    if stand_in:
        every = [x for x in rules.versions("pricing_ipps", con=con) if x.get("valid_from")]
        if not every:
            raise PriceLookupError("No IPPS wage index is loaded.")
        v = min(every, key=lambda x: (x["valid_from"], x["recorded_at"] or dt.datetime.min))
    wi = db.rows("SELECT wage_index, out_migration, fiscal_year FROM ref_wage_index WHERE version_id = ? AND ccn = ?",
                 [v["version_id"], ccn], con=con)
    if not wi:
        raise PriceLookupError(_no_wage_index(ccn, v["version_id"]))
    w = round(wi[0]["wage_index"] + (wi[0]["out_migration"] or 0.0), 4)
    share = db.scalar("SELECT labor_share FROM ref_opps_cf WHERE version_id = ? OR ? IS NULL LIMIT 1",
                      [opps_version_id, opps_version_id], con=con) or 0.60
    note = f"The FY{year} wage index isn't loaded; the {wi[0]['fiscal_year']} wage index stands in." if stand_in else None
    return {"wage_index": w, "labor_share": share, "factor": round(share * w + (1 - share), 6), "version": v,
            "fiscal_year": wi[0]["fiscal_year"], "note": note}


def medicare_opps(claim: dict, h: dict, ctx: dict, con) -> dict:
    """Medicare's OPPS payment for one outpatient claim (see price_outpatient)."""
    dos = _d(claim.get("dos") or claim.get("service_date") or claim.get("admit_ts")
             or min((ln.get("dos") for ln in claim.get("lines") or [] if ln.get("dos")), default=None))
    v = pick("pricing_opps", dos, ctx, con)
    if not v:
        raise PriceLookupError(f"No OPPS rates are loaded for a service on {dos} (CY2025 to CY2027 are).")
    wage = opps_wage(h["ccn"], dos.year, ctx, con, v["version_id"])
    rem = db.rows("SELECT ratio, si_list FROM ref_opps_remedy WHERE version_id = ? AND ccn = ?",
                  [v["version_id"], h["ccn"]], con=con)
    remedy = {"ratio": rem[0]["ratio"], "si": set(rem[0]["si_list"].split(","))} if rem else None
    lines = []
    for i, ln in enumerate(claim.get("lines") or [], 1):
        code = str(ln.get("code") or "").strip().upper()
        units = max(int(ln.get("units") or 1), 1)
        r = opps_code(code, v["version_id"], con) if code else None
        lines.append({"line": ln.get("line") or i, "code": code, "units": units, "si": r["si"] if r else None,
                      "apc": r["apc"] if r else None, "apc_title": r["apc_title"] if r else None,
                      "rate": r["rate"] if r else None, "status": None, "paid": 0.0, "paid_apc": None, "note": None})
    if not lines:
        raise PriceLookupError("The outpatient claim has no lines to price.")

    def pay(ln: dict, rate: float, units: float = 1.0, status: str = "paid", note: str | None = None,
            apc: str | None = None) -> None:
        factor = 1.0 if ln["si"] in NOT_WAGE_ADJUSTED else wage["factor"]
        if remedy and ln["si"] in remedy["si"]:
            factor *= remedy["ratio"]
        ln["paid"] = round(ln["paid"] + rate * units * factor, 2)
        ln["paid_apc"] = apc or ln["apc"]
        if ln["status"] != "paid":
            ln["status"] = status
        if note and not ln["note"]:
            ln["note"] = note

    found = [ln for ln in lines if ln["si"]]
    j1 = [ln for ln in found if ln["si"] == "J1"]
    hours = sum(ln["units"] for ln in found if ln["code"] == "G0378")
    visits = [ln for ln in found if ln["si"] == "J2" and ln["code"] != "G0378"]
    has_t = any(ln["si"] == "T" for ln in found)
    primary, mode = None, "separate"
    if j1:
        primary, mode = max(j1, key=lambda ln: (ln["rate"] or 0.0, ln["code"])), "comprehensive"
        pay(primary, primary["rate"] or 0.0, note=f"comprehensive APC {primary['apc']}: one payment for the claim")
    elif hours >= OBSERVATION_HOURS and visits and not has_t:
        apc = opps_apc("8011", v["version_id"], con)
        if apc:
            visit = max(visits, key=lambda ln: (ln["rate"] or 0.0, ln["code"]))
            primary, mode = {**visit, "apc": "8011", "apc_title": apc["title"], "rate": apc["rate"]}, "observation"
            pay(visit, apc["rate"], apc="8011", note=f"{hours} hours of observation with a visit: comprehensive "
                                                     f"observation APC 8011 pays the claim")
    if mode == "separate":
        t_units = sorted(((ln["rate"] or 0.0, k, ln) for ln in found if ln["si"] == "T"
                          for k in range(ln["units"])), key=lambda x: -x[0])
        for n, (rate, _, ln) in enumerate(t_units):
            pay(ln, rate if n == 0 else rate * 0.5, status="paid" if n == 0 else "discounted",
                note=None if n == 0 else "multiple procedure discount: 50 percent after the highest-paying T procedure")
        stv = any(ln["si"] in ("S", "T", "V", "J2") for ln in found)
        for ln in found:
            si = ln["si"]
            if si in ("S", "V", "J2", "X", "R", "U", "P", "G", "K", "H", "Q3") and ln["rate"]:
                pay(ln, ln["rate"], ln["units"])
            elif si == "Q1" and not stv and ln["rate"]:
                pay(ln, ln["rate"], ln["units"], note="paid: no S, T or V service on the claim to package it into")
            elif si == "Q2" and not has_t and ln["rate"]:
                pay(ln, ln["rate"], ln["units"], note="paid: no T procedure on the claim to package it into")
    for ln in lines:
        if ln["status"]:
            continue
        if not ln["si"]:
            ln["status"], ln["note"] = "not_found", "code isn't in the loaded OPPS rows (only the codes the app uses)"
        elif ln["si"] in SI_NOT_PAID:
            ln["status"], ln["note"] = "not_paid", SI_NOT_PAID[ln["si"]]
        elif mode != "separate":
            ln["status"], ln["note"] = "packaged", f"packaged into APC {primary['apc']}"
        elif ln["si"] in ("N", "Q1", "Q2"):
            ln["status"], ln["note"] = "packaged", "packaged: paid within the claim's other services"
        else:
            ln["status"], ln["note"] = "not_paid", f"status indicator {ln['si']} isn't priced here"
    amount = round(sum(ln["paid"] for ln in lines), 2)
    head = {"comprehensive": f"Comprehensive APC {primary['apc'] if primary else ''} ({primary['apc_title'] if primary else ''})"
                             " pays the claim; the other lines are packaged.",
            "observation": "Comprehensive observation APC 8011 pays the claim; the other lines are packaged.",
            "separate": "Each separately paid line pays its APC."}[mode]
    notes = [f"{head} {wage['labor_share']:.0%} of each APC payment is adjusted by the hospital's "
             f"{wage['fiscal_year']} IPPS wage index {wage['wage_index']}; {v['label']} rates.", OPPS_LEFT_OUT]
    if remedy:
        notes.insert(1, f"CMS lists this hospital in Addendum R (the 340B remedy offset), so its {v['label'][:6]} "
                        f"payments for non-drug services are multiplied by {remedy['ratio']}.")
    if wage["note"]:
        notes.insert(1, wage["note"])
    return {"method": "medicare_opps", "amount": amount, "payment": mode, "dos": str(dos),
            "primary": {k: primary[k] for k in ("code", "apc", "apc_title", "si", "rate")} if primary else None,
            "lines": lines, "wage_index": wage["wage_index"], "wage_factor": wage["factor"],
            "labor_share": wage["labor_share"], "remedy_ratio": remedy["ratio"] if remedy else None,
            "versions": {"pricing_opps": _vinfo(v), "pricing_ipps": _vinfo(wage["version"])}, "notes": notes}


def price_outpatient(claim: dict, payer: Any, ctx: dict | None = None) -> dict:
    """Facility payment for one outpatient claim (emergency, observation, outpatient surgery, clinic) from APCs.

    claim: {hospital_id or ccn, dos (the claim's first service date; service_date works too),
            lines: [{code, units, modifiers}]}.
    Medicare pays APCs. A J1 procedure makes the claim a comprehensive APC: the highest-paying J1 line pays once and
    everything else is packaged. Without one, 8 or more hours of observation (G0378) with an emergency, critical care
    or clinic visit and no T procedure pays comprehensive observation APC 8011. Otherwise T procedures pay their APCs,
    the highest in full and the rest at half; S, V, X and visit lines pay their APCs; Q1 lines are packaged when the
    claim has an S, T or V service and Q2 lines when it has a T procedure; N lines are always packaged. 60 percent of
    each APC payment (not drugs or devices) is adjusted by the hospital's wage index.
    Other payers pay their percentage of the Medicare amount (pricing.outpatient in the payer row).
    """
    ctx = dict(ctx or {})
    with db.use(ctx.get("con")) as con:
        p = _payer(payer, con)
        h = _hospital(claim, con)
        rule = (p.get("pricing") or {}).get("outpatient") or {"method": "medicare_opps"}
        m = medicare_opps(claim, h, ctx, con)
        if rule.get("method") == "pct_medicare":
            pct = float(rule.get("pct", 1.0))
            m = {**m, "method": "pct_medicare", "pct": pct, "medicare_amount": m["amount"],
                 "amount": round(m["amount"] * pct, 2), "illustrative": bool(rule.get("illustrative")),
                 "notes": [f"{pct:.0%} of the Medicare OPPS amount ${m['amount']:,.2f}.", rule.get("note") or "",
                           *m["notes"]]}
        elif rule.get("method") != "medicare_opps":
            raise ValueError(f"unknown outpatient pricing method {rule.get('method')}")
        m["notes"] = [n for n in m["notes"] if n]
        m.update({"payer_id": p.get("payer_id"), "hospital_id": h.get("hospital_id"), "ccn": h.get("ccn"),
                  "basis": rule.get("basis"), "mode": ctx.get("mode") or "reprice",
                  "copyright": "CPT © American Medical Association. All rights reserved."})
        return m


# --------------------------------------------------------------------------------------------- professional

def _gpci(state: str, version_id: str, con) -> dict:
    r = db.rows("SELECT * FROM ref_pfs_gpci WHERE version_id = ? AND state = ? ORDER BY locality LIMIT 1",
                [version_id, state], con=con)
    if not r:
        raise PriceLookupError(f"No GPCI for {state} in {version_id}.")
    return r[0]


def medicare_pfs(code: str, modifier: str, dos: dt.date, state: str, facility: bool, ctx: dict, con) -> dict:
    v = pick("pricing_pfs", dos, ctx, con)
    if not v:
        raise PriceLookupError(f"No physician fee schedule is loaded for a service on {dos} (CY2025 to CY2027 are).")
    mod = modifier if modifier in ("26", "TC", "53") else ""
    rows = db.rows("SELECT * FROM ref_pfs_rvu WHERE version_id = ? AND code = ? AND modifier = ?",
                   [v["version_id"], code, mod], con=con)
    if not rows:
        raise PriceLookupError(f"Code {code}{('-' + mod) if mod else ''} isn't in the {v['label']} rows (only the "
                               f"codes the app uses are loaded).")
    r = rows[0]
    g = _gpci(state, v["version_id"], con)
    cf = db.scalar("SELECT cf FROM ref_pfs_cf WHERE version_id = ? AND kind = 'physician'", [v["version_id"]],
                   con=con)
    pe = r["pe_fac"] if facility else r["pe_nonfac"]
    work, pe_, mp = (r["work_rvu"] or 0.0), (pe or 0.0), (r["mp_rvu"] or 0.0)
    adjusted = work * g["work_gpci"] + pe_ * g["pe_gpci"] + mp * g["mp_gpci"]
    amount = round(adjusted * cf, 2)
    return {"method": "medicare_pfs", "code": code, "modifier": mod or None, "status": r["status"],
            "global_days": r["global_days"], "rvus": {"work": work, "pe": pe_, "mp": mp},
            "gpci": {"work": g["work_gpci"], "pe": g["pe_gpci"], "mp": g["mp_gpci"], "locality": g["name"]},
            "cf": cf, "setting": "facility" if facility else "nonfacility", "amount": amount,
            "versions": {"pricing_pfs": _vinfo(v)},
            "notes": [f"(work {work} x {g['work_gpci']} + PE {pe_} x {g['pe_gpci']} + MP {mp} x {g['mp_gpci']}) x "
                      f"${cf} ({v['label']}).",
                      "Multiple-procedure, assistant and bilateral reductions aren't applied."]}


def price_professional(charge: dict, payer: Any, ctx: dict | None = None) -> dict:
    """Professional payment for one charge line: {code, modifiers, units, dos, setting ('facility'), state}.

    dos is the date of service (service_date works too); setting defaults to 'facility', state to NC.
    """
    ctx = dict(ctx or {})
    with db.use(ctx.get("con")) as con:
        p = _payer(payer, con)
        code = str(charge["code"]).strip()
        mods = charge.get("modifiers") or []
        if isinstance(mods, str):
            mods = [m for m in mods.replace(",", " ").split() if m]
        mod = next((m for m in mods if m in ("26", "TC", "53")), "")
        units = int(charge.get("units") or 1)
        dos = _d(charge.get("dos") or charge.get("service_date"))
        state = charge.get("state") or "NC"
        facility = (charge.get("setting") or "facility") != "nonfacility"
        rule = (p.get("pricing") or {}).get("professional") or {"method": "medicare_pfs"}
        m = medicare_pfs(code, mod, dos, state, facility, ctx, con)
        m["amount"] = round(m["amount"] * units, 2)
        m["units"] = units
        if rule.get("method") == "pct_medicare":
            pct = float(rule.get("pct", 1.0))
            m = {**m, "method": "pct_medicare", "pct": pct, "medicare_amount": m["amount"],
                 "amount": round(m["amount"] * pct, 2), "illustrative": bool(rule.get("illustrative")),
                 "notes": [f"{pct:.0%} of the Medicare fee schedule amount.", rule.get("note") or "", *m["notes"]]}
        m["notes"] = [n for n in m["notes"] if n]
        m.update({"payer_id": p.get("payer_id"), "dos": str(dos), "state": state,
                  "copyright": "CPT © American Medical Association. All rights reserved."})
        return m
