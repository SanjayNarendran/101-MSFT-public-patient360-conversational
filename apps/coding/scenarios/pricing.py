"""Prices for the reference encounters, from reference_values.json only (official figures, see extract_reference.py)."""
from __future__ import annotations

from functools import lru_cache

from casekit import AUTHORING, load_json, money


@lru_cache(None)
def ref() -> dict:
    return load_json(AUTHORING / "reference_values.json")


def weights_cn() -> dict:
    return ref()["msdrg_weights"]["CMS-1849-CN"]["drgs"]


def title(drg: str) -> str:
    return ref().get("drg_titles", {}).get(drg) or weights_cn()[drg]["title"]


def nc_drg(drg: str, ccn: str | None = None) -> dict:
    """NC Medicaid: MS-DRG v44 with NC weights x the hospital's NC base rate (the median, illustrative, when the
    hospital's rate isn't in the public file). Version ids are the registry's (nc-medicaid-drg-v44,
    nc-medicaid-base-2026-07)."""
    nc = ref()["nc_medicaid"]
    w = nc["weights"].get(drg)
    hosp = (nc.get("hospital_base_rates") or {}).get(ccn or "")
    if hosp:
        base = {"amount": hosp["amount"], "basis": "nc_medicaid", "medicaid_id": hosp["medicaid_id"],
                "effective": hosp["effective"], "version_id": hosp["version_id"]}
        how = "the hospital's NC Medicaid base rate effective 1 July 2026"
    else:
        base = {"amount": nc["base_rate"]["amount"], "basis": "illustrative"}
        how = "the NC median base rate (illustrative)"
    return {"drg": drg, "title": title(drg), "weight": w, "price": money(w * base["amount"]) if w is not None else None,
            "version_id": nc["version_id"], "weight_status": "loaded" if w is not None else "pending",
            "versions": {"pricing_nc_medicaid_weights": nc["version_id"],
                         "pricing_nc_medicaid_base": base.get("version_id")},
            "base_rate": base,
            "method": f"NC Medicaid MS-DRG v44: NC relative weight x {how}. NC Medicaid health plans pay at least "
                      f"the fee-for-service rate."}


def medicare_drg(drg: str, ccn: str, weights: str = "CMS-1849-CN", rates: str = "ipps-fy2027-cn") -> dict:
    """Medicare IPPS operating payment: (labor x wage index + nonlabor), rounded to cents, x the MS-DRG weight.
    Capital, IME, DSH and outliers are left out. `weights` is an msdrg_weights version (CMS-1849-CN, CMS-1849-FR,
    CMS-1833-FR) and `rates` a pricing_ipps version (ipps-fy2027-cn, ipps-fy2027-fr, ipps-fy2026), as in the
    registry; the wage index comes from the impact file of the same version."""
    r = ref()
    ip = r["ipps"][rates]
    wi = ip["wage_index"][ccn]
    t = ip["table_1b_full_update"] if wi <= 1 else ip["table_1a_full_update"]
    rate = money(t["labor"] * wi + t["nonlabor"])
    w = r["msdrg_weights"][weights]["drgs"][drg]["weight"]
    return {"drg": drg, "title": title(drg), "weight": w, "price": money(rate * w), "version_id": weights,
            "versions": {"msdrg_weights": weights, "pricing_ipps": rates},
            "base_rate": {"amount": rate, "basis": "medicare_ipps", "wage_index": wi, "version_id": rates},
            "method": f"Medicare {ip['fiscal_year']} IPPS operating payment: (labor share x wage index + nonlabor share) "
                      f"x MS-DRG weight. Capital, IME, DSH and outliers are left out."}


def opps_claim(apc: str, ccn: str, pct: float, version_id: str = "opps-cy2026") -> dict:
    """Medicare OPPS payment for a claim one comprehensive APC pays: the APC rate with 60 percent wage-adjusted by the
    hospital's FY IPPS wage index, times the 340B remedy ratio for a hospital on Addendum R, rounded once to cents;
    the payer pays `pct` of it. Outliers and the other adjustments are left out, as in F1c's engine."""
    o = ref()["opps"][version_id]
    a = o["apcs"][apc]
    wi = ref()["ipps"][o["wage_index_version"]]["wage_index"][ccn]
    factor = round(o["labor_share"] * wi + (1 - o["labor_share"]), 6)
    rem = o["remedy_340b"]
    remedy = rem["ratio"] if ccn in rem["ccns"] and a["si"] in rem["status_indicators"] else 1.0
    medicare = money(a["rate"] * factor * remedy)
    return {"apc": apc, "apc_title": a["title"], "si": a["si"], "rate": a["rate"], "wage_index": wi,
            "labor_share": o["labor_share"], "wage_factor": factor, "remedy_ratio": remedy,
            "medicare_amount": medicare, "pct": pct, "amount": money(medicare * pct),
            "versions": {"pricing_opps": version_id, "pricing_ipps": o["wage_index_version"]}}


def opps_si(code: str, version_id: str = "opps-cy2026") -> dict:
    return ref()["opps"][version_id]["codes"][code]


def facility_pricing(claim_id: str, payer_id: str, hospital_id: str, ccn: str, dos: str, primary_code: str, apc: str,
                     lines: list[tuple], payment: str, rule: dict) -> dict:
    """A hospital outpatient claim that one comprehensive APC pays (c2's observation claim, c3's surgery claim): the
    APC, each line's status indicator from Addendum B, and the payer's percentage of the Medicare amount. Field names
    follow F1c's price_outpatient. `lines` are (revenue code, HCPCS or None, units)."""
    from org import PAYERS  # noqa: PLC0415
    pct = PAYERS[payer_id]["pricing"]["outpatient_pct_of_medicare"]
    p = opps_claim(apc, ccn, pct)
    return {"claim_id": claim_id, "payer_id": payer_id, "hospital_id": hospital_id, "ccn": ccn, "dos": dos,
            "payment": payment,
            "primary": {"code": primary_code, "apc": apc, "apc_title": p["apc_title"], "si": p["si"],
                        "rate": p["rate"]},
            "lines": [{"revenue_code": r, "hcpcs": h, "units": u, "si": opps_si(h)["si"] if h else None,
                       "paid_as": "primary" if h == primary_code else "packaged"} for r, h, u in lines],
            "rule": rule,
            "wage_index": p["wage_index"], "labor_share": p["labor_share"], "wage_factor": p["wage_factor"],
            "remedy_ratio": p["remedy_ratio"], "medicare_amount": p["medicare_amount"], "method": "pct_medicare",
            "pct": pct, "amount": p["amount"], "illustrative": True, "versions": p["versions"],
            "notes": [f"{pct:.0%} of the Medicare OPPS amount ${p['medicare_amount']:,.2f}.",
                      f"60% of the APC payment is adjusted by the hospital's FY2026 IPPS wage index {p['wage_index']}; "
                      f"CY2026 OPPS (January 2026 addenda) rates.",
                      *([f"CMS lists this hospital in Addendum R (the 340B remedy offset), so its CY2026 payments for "
                         f"non-drug services are multiplied by {p['remedy_ratio']}."] if p["remedy_ratio"] != 1.0
                        else [])],
            "left_out": "Outlier and pass-through payments, the quality-reporting reduction and the I/OCE edits."}


def confirm(key: str, claim: dict) -> dict | None:
    """Group a claim with CMS's MS-DRG grouper through ccc.drg.grouper when it can run, and keep the result in
    grouper_results.json so the cases rebuild the same way on a computer without Java."""
    import json  # noqa: PLC0415
    import sys  # noqa: PLC0415
    path = AUTHORING / "grouper_results.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    try:
        sys.path.insert(0, str(AUTHORING.parent.parent.parent))
        from ccc.drg import grouper  # noqa: PLC0415
        if not grouper.available():
            raise RuntimeError("grouper not built")
        r = grouper.group(claim, use_cache=False)
        out = {"drg": r["drg"], "mdc": r["mdc"], "version": r["version"], "grouper": r["grouper"],
               "return_code": r["return_code"], "severity": r["severity"],
               "sdx": [{"code": x["code"], "severity": x["severity_final"], "affects_drg": x["affects_drg"]}
                       for x in r.get("sdx", [])],
               "mce_edits": (r.get("mce") or {}).get("code_edits") or [], "claim": claim}
        if cache.get(key) != out:
            cache[key] = out
            path.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n")
        return out
    except Exception:  # noqa: BLE001 - fall back to the last recorded run
        return cache.get(key)


def claim(age: int, sex: str, discharge_date: str, los: int, dx: list, px: list | tuple = (), **extra) -> dict:
    """A grouper claim from (code, poa) pairs; the first pair is the principal diagnosis."""
    poa = lambda p: p or ""  # noqa: E731
    return dict(age=age, sex=sex, discharge_status=1, discharge_date=discharge_date, los=los,
                pdx={"code": dx[0][0], "poa": poa(dx[0][1])},
                sdx=[{"code": c, "poa": poa(p)} for c, p in dx[1:]], px=list(px), **extra)


def grouped(runs: dict[str, tuple[dict, str]]) -> dict:
    """Run each claim through CMS's grouper and compare the DRG with the one worked out by hand.

    runs: {key: (claim, expected_drg)}. Returns the expected.json "grouper" block; `confirmed` is true only when
    every run matched."""
    out, ok = {}, True
    for key, (c, want) in runs.items():
        r = confirm(key, c)
        if r is None:
            ok = False
            out[key] = {"expected_drg": want, "drg": None, "status": "not_run"}
            continue
        match = r["drg"] == want
        ok = ok and match
        out[key] = {"expected_drg": want, "drg": r["drg"], "status": "match" if match else "differs",
                    "severity": r["severity"], "sdx": r["sdx"], "mce_edits": r["mce_edits"]}
    return {"engine": "CMS MS-DRG grouper and Medicare Code Editor v44 (Java), run through ccc.drg.grouper",
            "run_on": "2026-12-14", "confirmed": ok, "runs": out}


def code_lines(dx: list, level: dict, run: dict | None = None) -> list[dict]:
    """Coded diagnosis lines. cc_mcc is the code's level as a secondary diagnosis (null on the principal line);
    grouper_severity is what CMS's grouper did with it on this claim (for example MCC_EXCLUDED)."""
    sev = {x["code"]: x["severity"] for x in (run or {}).get("sdx", [])}
    out = []
    for i, (c, p) in enumerate(dx, 1):
        row = {"line": i, "code": c, "poa": p, "cc_mcc": None if i == 1 else level.get(c)}
        if i > 1 and sev.get(c) not in (None, "NEITHER"):
            row["grouper_severity"] = sev[c]
        out.append(row)
    return out


def pfs(code: str, year: str, setting: str = "facility", units: int = 1) -> dict:
    """Medicare physician fee schedule amount for the NC locality, non-APM conversion factor."""
    p = ref()["pfs"][f"CY{year}"]
    rvu = p["rvu"][code]
    g = p["gpci"]
    pe = rvu["pe_fac"] if setting == "facility" else rvu["pe_nonfac"]
    total = rvu["work"] * g["work"] + pe * g["pe"] + rvu["mp"] * g["mp"]
    amount = money(total * p["conversion_factor"]) * units
    return {"code": code, "year": f"CY{year}", "setting": setting, "units": units, "amount": money(amount),
            "rvu": {"work": rvu["work"], "pe": pe, "mp": rvu["mp"]}, "gpci": g,
            "conversion_factor": p["conversion_factor"], "version_id": p["version_id"]}
