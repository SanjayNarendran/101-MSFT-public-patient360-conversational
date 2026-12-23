"""Fetches public figures for the hospitals in a profile and merges them into the profile, each with its source.

Every response is kept under data/reference/profile/ and listed in MANIFEST.json, so --offline rebuilds from the same
bytes. A source that refuses scripted requests (the NC State Center for Health Statistics sits behind Cloudflare) keeps
the figures already in the profile, with their retrieval date.
"""

from __future__ import annotations

import csv
import datetime as dt
import html as htmllib
import io
import json
import re
import zipfile
from pathlib import Path

from ccc.drg import fetch

from . import sources as S

TODAY = dt.date(2026, 12, 14)


def _post_json(url: str, body: dict, rel: str, *, offline: bool, version: str) -> dict:
    dest = fetch.REF / rel
    if dest.exists():
        return json.loads(dest.read_text())
    if offline:
        raise fetch.OfflineMissing(f"{rel} isn't downloaded yet; run without --offline")
    import httpx

    r = httpx.post(url, json=body, headers={"User-Agent": fetch.USER_AGENT, "Accept": "application/json"},
                   timeout=120)
    r.raise_for_status()
    data = r.json()
    fetch.save_bytes(rel, json.dumps(data, indent=1).encode(), url + "  POST " + json.dumps(body, sort_keys=True),
                     version=version)
    return data


def pdc_rows(key: str, conditions: list[dict] | None, rel: str, *, offline: bool) -> list[dict]:
    ds = S.DATASETS[key]
    body = {"limit": 1500, "offset": 0}
    if conditions:
        body["conditions"] = conditions
    data = _post_json(f"{S.PDC}/datastore/query/{ds}/0", body, rel, offline=offline,
                      version=f"CMS Provider Data Catalog {ds}")
    return data.get("results", [])


def pdc_modified(key: str, *, offline: bool) -> str | None:
    ds = S.DATASETS[key]
    try:
        meta = fetch.get_json(f"{S.PDC}/metastore/schemas/dataset/items/{ds}", f"profile/pdc-{ds}-meta.json",
                              offline=offline, version=f"CMS Provider Data Catalog {ds} metadata")
        return meta.get("modified")
    except fetch.OfflineMissing:
        return None


def medicare_inpatient(ccn: str, *, offline: bool) -> list[dict]:
    url = S.MEDICARE_INPATIENT["api"]
    rel = f"profile/medicare-inpatient-{S.MEDICARE_INPATIENT['year']}-{ccn}.json"
    full = f"{url}?filter[Rndrng_Prvdr_CCN]={ccn}&size=5000"
    dest = fetch.REF / rel
    if dest.exists():
        return json.loads(dest.read_text())
    if offline:
        raise fetch.OfflineMissing(rel)
    import httpx

    r = httpx.get(url, params={"filter[Rndrng_Prvdr_CCN]": ccn, "size": 5000},
                  headers={"User-Agent": fetch.USER_AGENT}, timeout=120)
    r.raise_for_status()
    rows = r.json()
    fetch.save_bytes(rel, json.dumps(rows, indent=1).encode(), full,
                     version=f"Medicare Inpatient Hospitals by Provider and Service {S.MEDICARE_INPATIENT['year']}")
    return rows


def impact_file(fy: str, *, offline: bool) -> dict[str, dict]:
    from ccc.drg import tables

    rel, url = S.IMPACT[fy]
    z = fetch.fetch(url, rel, version=f"{fy} IPPS impact file", offline=offline)
    return tables.parse_impact(z, "correction")


def schs_births(*, offline: bool) -> dict | None:
    """NC births by hospital, 2024 provisional. Returns {FACILITY NAME: births, '__total__': n} or None if blocked."""
    rel = "profile/schs-cy2024-births-by-hospital.html"
    dest = fetch.REF / rel
    text = None
    if dest.exists():
        text = dest.read_text(encoding="utf-8", errors="replace")
    elif not offline:
        import httpx

        try:
            r = httpx.get(S.SCHS_BIRTHS_2024, headers={"User-Agent": fetch.USER_AGENT}, timeout=60,
                          follow_redirects=True)
            if r.status_code == 200 and "rowheader" in r.text:
                text = r.text
                fetch.save_bytes(rel, r.content, S.SCHS_BIRTHS_2024, version="NC SCHS 2024 provisional births")
        except Exception:
            text = None
    if not text:
        return None
    out = {}
    for m in re.finditer(r'<th[^>]*rowheader[^>]*>(.*?)</th>\s*<td[^>]*>\s*([\d,]+)\s*</td>', text, re.S):
        name = htmllib.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
        out[name.upper()] = int(m.group(2).replace(",", ""))
    return out or None


def geocode(address: str, *, offline: bool) -> tuple[float, float] | None:
    key = re.sub(r"[^a-z0-9]+", "-", address.lower()).strip("-")[:80]
    rel = f"profile/geocode-{key}.json"
    params = {"address": address, "benchmark": "Public_AR_Current", "format": "json"}
    try:
        data = fetch.get_json(S.CENSUS_GEOCODER, rel, offline=offline, params=params,
                              version="US Census geocoder (Public_AR_Current)")
    except Exception:
        return None
    matches = (data.get("result") or {}).get("addressMatches") or []
    if not matches:
        return None
    c = matches[0]["coordinates"]
    return round(float(c["y"]), 5), round(float(c["x"]), 5)


def _fig(value, source: str, url: str | None, as_of: str, retrieved: str | None = None, **extra) -> dict:
    out = {"value": value, "source": source, "url": url, "as_of": as_of, "retrieved": retrieved or str(TODAY)}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def refresh(profile: dict, *, offline: bool = False) -> tuple[dict, list[str]]:
    """Fill each hospital's public figures from the sources. Returns the profile and notes on what changed."""
    notes: list[str] = []
    hospitals = profile["hospitals"]
    ccns = sorted({h["ccn"] for h in hospitals if h.get("ccn")})
    states = sorted({h.get("state") for h in hospitals if h.get("state")} | set(profile.get("states") or []))
    cond = [{"property": "facility_id", "value": ccns, "operator": "in"}]
    general = {r["facility_id"]: r for r in pdc_rows("hospital_general", cond, "profile/pdc-hospital-general.json",
                                                      offline=offline)}
    maternal: dict[str, dict] = {}
    for r in pdc_rows("maternal_hospital", cond, "profile/pdc-maternal-hospital.json", offline=offline):
        maternal.setdefault(r["facility_id"], {})[r["measure_id"]] = r
    state_rows = pdc_rows("maternal_state", [{"property": "state", "value": states, "operator": "in"}],
                          "profile/pdc-maternal-state.json", offline=offline)
    national_rows = pdc_rows("maternal_national", None, "profile/pdc-maternal-national.json", offline=offline)
    hbf = pdc_rows("birthing_friendly_map", [{"property": "state", "value": states, "operator": "in"}],
                   "profile/pdc-birthing-friendly-map.json", offline=offline)
    mod_general = pdc_modified("hospital_general", offline=offline) or "2026-10-26"
    mod_maternal = pdc_modified("maternal_hospital", offline=offline) or "2026-10-29"
    births = schs_births(offline=offline)
    impact = {}
    for fy in ("FY2026", "FY2027"):
        try:
            impact[fy] = impact_file(fy, offline=offline)
        except Exception as e:  # noqa: BLE001 - a missing impact file leaves beds as recorded
            notes.append(f"{fy} impact file unavailable: {e}")

    cc_src = f"CMS Care Compare, Maternal Health (dataset {S.DATASETS['maternal_hospital']})"
    for h in hospitals:
        ccn = h.get("ccn")
        pub = h.setdefault("public", {})
        g = general.get(ccn) if not h.get("campus_of") else None
        if g:
            h["name"] = h.get("name") or g["facility_name"].title()
            h["cms_name"] = g["facility_name"]
            h["city"] = g["citytown"].title()
            h["state"] = g["state"]
            h["address"] = g["address"].title()
            h["zip"] = g["zip_code"]
            h["county"] = (g.get("countyparish") or "").title()
            h.setdefault("services", {})["emergency"] = g["emergency_services"] == "Yes"
            pub["hospital_type"] = _fig(g["hospital_type"], "CMS Hospital General Information", S.CARE_COMPARE,
                                        mod_general)
            pub["ownership"] = _fig(g["hospital_ownership"], "CMS Hospital General Information", S.CARE_COMPARE,
                                    mod_general)
            stars = g.get("hospital_overall_rating")
            pub["overall_star_rating"] = _fig(int(stars) if stars and stars.isdigit() else None,
                                              "CMS Care Compare overall hospital star rating", S.CARE_COMPARE,
                                              mod_general, note=None if stars and stars.isdigit() else stars)
            bf = g.get("meets_criteria_for_birthing_friendly_designation")
            pub["birthing_friendly"] = _fig(bf == "Y", "CMS Birthing-Friendly designation (Hospital General "
                                            "Information)", S.CARE_COMPARE, mod_general)
        m = maternal.get(ccn) if not h.get("campus_of") else None
        if m:
            for mid, key in (("PC_02", "pc02_2025"), ("PC_07a", "pc07a_2025"), ("PC_07b", "pc07b_2025")):
                r = m.get(mid)
                if not r:
                    continue
                val = _num(r["score"])
                pub[key] = _fig(val, cc_src, S.CARE_COMPARE, mod_maternal,
                                unit="percent" if mid == "PC_02" else "per 10,000 delivery hospitalizations",
                                denominator=int(r["sample"]) if r["sample"].isdigit() else None,
                                category=r["category"] if r["category"] != "Not Applicable" else None,
                                period=f"{r['start_date']} to {r['end_date']}",
                                footnote=r["footnote"] or None,
                                note=None if val is not None else r["score"])
            sm = m.get("SM_7")
            if sm:
                pub["maternal_structural_measure"] = _fig(sm["score"], cc_src, S.CARE_COMPARE, mod_maternal)
            r = m.get("PC_07a")
            if r and r["sample"].isdigit():
                pub["deliveries_2025"] = _fig(int(r["sample"]), cc_src + ", PC-07 denominator", S.CARE_COMPARE,
                                              mod_maternal, unit="delivery hospitalizations",
                                              period=f"{r['start_date']} to {r['end_date']}")
        # Births (NC State Center for Health Statistics).
        if births is not None and h.get("state") == "NC":
            key = (h.get("schs_name") or h.get("cms_name") or h["name"]).upper()
            if key in births:
                old = (pub.get("births_2024") or {}).get("value")
                pub["births_2024"] = _fig(births[key], "NC State Center for Health Statistics, 2024 provisional "
                                          "births occurring in NC hospitals", S.SCHS_BIRTHS_2024, "2024 provisional")
                if old is not None and old != births[key]:
                    notes.append(f"{h['hospital_id']}: births changed {old} -> {births[key]}")
        elif births is None and pub.get("births_2024"):
            pub["births_2024"]["refetch"] = ("The State Center for Health Statistics blocks scripted requests "
                                             "(Cloudflare); value kept from the recorded retrieval.")
        # Coordinates.
        if h.get("lat") is None or h.get("lon") is None:
            hit = None
            for b in hbf:
                if b.get("zip", "")[:5] == (h.get("zip") or "")[:5] and _same_street(b.get("addr", ""),
                                                                                    h.get("address", "")):
                    hit = (float(b["lat"]), float(b["lon"]))
                    h["geo_source"] = "CMS Birthing-Friendly hospitals with geocoded addresses (hbf-map)"
                    break
            if not hit and h.get("address"):
                hit = geocode(f"{h['address']}, {h['city']}, {h['state']} {h.get('zip', '')}", offline=offline)
                if hit:
                    h["geo_source"] = "US Census geocoder (Public_AR_Current)"
            if hit:
                h["lat"], h["lon"] = hit
        # Beds and IPPS figures (cost reports via the impact file).
        imp = (impact.get("FY2027") or {}).get(ccn) if not h.get("campus_of") else None
        if imp:
            if imp.get("beds"):
                h["beds"] = int(imp["beds"])
                h["beds_source"] = "FY2027 IPPS impact file (total beds from the hospital's cost report)"
            pub["wage_index_fy2027"] = _fig(imp["wage_index"], "FY2027 IPPS impact file, correction notice (wage "
                                            "index with reclassification, floors, out-migration and the cap)",
                                            S.IMPACT["FY2027"][1], "2026-09-29")
            if imp.get("cmi"):
                pub["medicare_cmi"] = _fig(imp["cmi"], f"FY2027 IPPS impact file ({imp['cmi_label']}: FY2025 "
                                           "Medicare discharges grouped with the version's weights)",
                                           S.IMPACT["FY2027"][1], "2026-09-29")
            if imp.get("bills"):
                pub["medicare_ipps_cases_fy2025"] = _fig(int(imp["bills"]), "FY2027 IPPS impact file (bills from "
                                                         "the FY2025 MedPAR)", S.IMPACT["FY2027"][1], "2026-09-29")
        # Medicare inpatient discharges by DRG.
        if ccn and not h.get("campus_of"):
            try:
                rows = medicare_inpatient(ccn, offline=offline)
            except Exception as e:  # noqa: BLE001
                rows = None
                notes.append(f"{h['hospital_id']}: Medicare inpatient data unavailable ({e})")
            if rows is not None:
                drgs = {r["DRG_Cd"]: int(r["Tot_Dschrgs"]) for r in rows}
                pub["medicare_inpatient_2024"] = _fig(
                    {"discharges_listed": sum(drgs.values()), "drgs": dict(sorted(drgs.items()))},
                    "CMS Medicare Inpatient Hospitals by Provider and Service (fee-for-service discharges; DRGs "
                    "with fewer than 11 discharges are suppressed)", S.MEDICARE_INPATIENT["page"],
                    f"CY{S.MEDICARE_INPATIENT['year']}")
    # System-level comparisons.
    comp = profile.setdefault("public", {})
    nat = {r["measure_id"]: r for r in national_rows}
    for mid, key in (("PC_02_N_RATE", "pc02_national_2025"), ("PC_07a", "pc07a_national_2025"),
                     ("PC_07b", "pc07b_national_2025")):
        if mid in nat:
            comp[key] = _fig(_num(nat[mid]["score"]), f"CMS Care Compare, Maternal Health - National "
                             f"({S.DATASETS['maternal_national']})", S.CARE_COMPARE, mod_maternal,
                             period=f"{nat[mid]['start_date']} to {nat[mid]['end_date']}")
    for r in state_rows:
        if r["measure_id"] in ("PC_02_S_RATE", "PC_07a", "PC_07b"):
            key = {"PC_02_S_RATE": "pc02", "PC_07a": "pc07a", "PC_07b": "pc07b"}[r["measure_id"]]
            comp[f"{key}_{r['state'].lower()}_2025"] = _fig(
                _num(r["score"]), f"CMS Care Compare, Maternal Health - State ({S.DATASETS['maternal_state']})",
                S.CARE_COMPARE, mod_maternal, period=f"{r['start_date']} to {r['end_date']}")
    if births and "__TOTAL__" not in births:
        total = max(births.values())
        comp["nc_births_2024"] = _fig(total, "NC State Center for Health Statistics, 2024 provisional births "
                                      "occurring in NC hospitals (all hospitals)", S.SCHS_BIRTHS_2024,
                                      "2024 provisional")
    profile["refreshed"] = str(TODAY)
    return profile, notes


def _same_street(a: str, b: str) -> bool:
    def norm(s):
        s = s.lower()
        s = re.sub(r"\b(box|po box|suite|ste)\b.*$", "", s)
        for full, abbr in (("street", "st"), ("avenue", "ave"), ("drive", "dr"), ("road", "rd"), ("parkway", "pkwy"),
                           ("boulevard", "blvd"), ("lane", "ln"), ("highway", "hwy"), ("north", "n"), ("south", "s"),
                           ("east", "e"), ("west", "w")):
            s = re.sub(rf"\b{full}\b", abbr, s)
        return re.sub(r"[^a-z0-9]", "", s)

    na, nb = norm(a), norm(b)
    return bool(na) and bool(nb) and (na == nb or na[:12] == nb[:12])
