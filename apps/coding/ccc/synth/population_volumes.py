"""How many encounters of each kind each hospital gets, and why: real public volumes times stated factors.

    plan(profile, providers, titles) -> {"hospitals": [HospitalPlan...], "families": {...}}

- Inpatient discharges (adults and children, deliveries included, newborns excluded): the hospital's Medicare IPPS
  cases for FY2025 (profile, from the FY2027 IPPS impact file) times its all-payer factor, the ratio of total to
  Title XVIII discharges on its 2024 cost report (population_sources.COST_REPORT_2024). A campus without its own CCN
  takes its parent's figure times its share of the CCN's births; a hospital without a cost report row takes the median
  factor of the system's hospitals in its state; a critical access hospital without Medicare IPPS cases takes its cost
  report total.
- Births: NC hospitals use the profile's 2024 births (NC State Center for Health Statistics), SC hospitals the
  profile's 2025 delivery hospitalizations (CMS Care Compare). One delivery account and one newborn account per birth.
- Non-delivery inpatient stays follow the hospital's Medicare discharges by DRG (CMS, CY2024), mapped to the
  condition families in population_library; DRGs no family covers keep their volume, spread over the covered ones.
  Hospitals without a public DRG list borrow a pooled mix (stated per hospital).
- Emergency visits are 3.89 per inpatient discharge (illustrative assumption), of which 14.75% are admitted
  (HCUP 2023) and 2.5% placed in observation (NHAMCS 2022); observation stays 0.147 per discharge (MedPAC 2026);
  outpatient surgery 0.40 per discharge (HCUP NASS 2024 over HCUP 2023 stays); clinic visits 20.3 per primary care
  physician a day (Weidner 2018) on 220 clinic days a year (assumption) for the roster's primary care physicians.
- Open stays on the build date are the inpatient census: discharges a day times the cost report's average length of
  stay (total days over total discharges).
"""
from __future__ import annotations

import datetime as dt
import statistics
from collections import defaultdict

from ccc.synth import population_library as lib
from ccc.synth import population_sources as S

WINDOW_START = dt.date(2025, 10, 1)
WINDOW_END = dt.date(2026, 12, 14)            # inclusive: the build date
WINDOW_DAYS = (WINDOW_END - WINDOW_START).days + 1   # 440
SCALE = WINDOW_DAYS / 365.0
NOW = dt.datetime(2026, 12, 14, 16, 0)        # the population's "now": the build date, a fixed clock
PSEUDO_COUNT = 20.0                           # weight of the system's pooled severity mix in each hospital's mix
MAX_CENSUS_STAY = 8.0                         # days; a critical access hospital's cost report days include swing beds

# Hospitals with no public Medicare DRG list borrow a pooled mix: community hospitals pool the system's smaller
# hospitals, a surgical hospital the orthopaedic and surgical families (assumption, Simulated).
COMMUNITY = ["pinecrest", "lakeshore", "oakfield"]
SURGICAL_FAMILIES = ["joint_replacement", "spinal_fusion", "back", "hip_fracture_fix", "lap_chole", "bowel_resection",
                     "fracture_other", "complication"]


def _fig(h: dict, key: str):
    f = (h.get("public") or {}).get(key)
    return f.get("value") if isinstance(f, dict) else None


def _severity(title: str | None) -> str:
    t = (title or "").upper()
    if "WITHOUT CC/MCC" in t:
        return "none"
    if "WITHOUT MCC" in t:
        return "nomcc"
    if "WITH CC/MCC" in t:
        return "ccmcc"
    if "WITH MCC" in t:
        return "mcc"
    if "WITH CC" in t:
        return "cc"
    return "any"


def family_of() -> dict[str, str]:
    out = {}
    for c in lib.INPATIENT:
        for d in c["drgs"]:
            out.setdefault(d, c["key"])
    return out


def plan(profile: dict, providers: list[dict], titles: dict[str, str]) -> dict:
    """Annual and window volumes per hospital and setting, and each hospital's condition and severity mix."""
    hospitals = profile["hospitals"]
    by_id = {h["hospital_id"]: h for h in hospitals}
    fam_of = family_of()

    # All-payer factors from the cost reports.
    factors = {}
    for h in hospitals:
        cr = S.COST_REPORT_2024.get(h["ccn"])
        if cr and cr[3]:
            factors[h["hospital_id"]] = cr[2] / cr[3]
    state_median = {st: statistics.median([f for hid, f in factors.items() if by_id[hid]["state"] == st])
                    for st in {h["state"] for h in hospitals} if any(by_id[x]["state"] == st for x in factors)}

    # Births and the campus split.
    def births(h):
        if not (h.get("services") or {}).get("labor_delivery"):
            return 0.0
        b = _fig(h, "births_2024") if h["state"] == "NC" else None
        return float(b if b is not None else (_fig(h, "deliveries_2025") or 0))

    children = defaultdict(list)
    for h in hospitals:
        if h.get("campus_of"):
            children[h["campus_of"]].append(h["hospital_id"])

    def campus_share(h):
        parent = by_id[h["campus_of"]]
        group = [parent] + [by_id[c] for c in children[h["campus_of"]]]
        total = sum(births(x) for x in group)
        return births(h) / total if total else 0.0

    pcp_by_h = defaultdict(int)
    for p in providers:
        if p.get("role") == "primary care physician":
            pcp_by_h[p["hospital_id"]] += 1

    plans = []
    for h in hospitals:
        hid = h["hospital_id"]
        basis: dict = {"sources": []}
        if h.get("campus_of"):
            parent = by_id[h["campus_of"]]
            share = campus_share(h)
            pf = factors[parent["hospital_id"]]
            annual = pf * float(_fig(parent, "medicare_ipps_cases_fy2025")) * share
            basis.update(method="campus share of its CCN", parent=parent["hospital_id"], factor=round(pf, 4),
                         share=round(share, 4), medicare_cases=_fig(parent, "medicare_ipps_cases_fy2025"))
        else:
            cases = _fig(h, "medicare_ipps_cases_fy2025")
            cr = S.COST_REPORT_2024.get(h["ccn"])
            share = 1.0 - sum(campus_share(by_id[c]) for c in children[hid])
            if cases and hid in factors:
                annual = factors[hid] * float(cases) * share
                basis.update(method="Medicare IPPS cases x cost report all-payer factor", factor=round(factors[hid], 4),
                             medicare_cases=cases, own_share=round(share, 4))
            elif cases:
                f = state_median[h["state"]]
                annual = f * float(cases)
                basis.update(method=f"Medicare IPPS cases x median {h['state']} factor (no cost report row)",
                             factor=round(f, 4), medicare_cases=cases)
            elif cr:
                annual = float(cr[2])
                basis.update(method="cost report total discharges (no Medicare IPPS cases)", total=cr[2])
            else:
                annual = 0.0
                basis.update(method="no public volume")
        basis["sources"] += ["cost_report_2024", "profile:medicare_ipps_cases_fy2025"]

        b = births(h)
        b_basis = ("Contoso scenario (Simulated)" if profile["system_id"] == "contoso-health"
                   else "profile:births_2024" if h["state"] == "NC" else "profile:deliveries_2025")
        cr = S.COST_REPORT_2024.get(h["ccn"])
        alos = (cr[5] / cr[2]) if cr and cr[2] else None
        if alos is None and h.get("campus_of"):
            pc = S.COST_REPORT_2024.get(by_id[h["campus_of"]]["ccn"])
            alos = pc[5] / pc[2]
        if alos is None:
            alos = statistics.median(v[5] / v[2] for v in S.COST_REPORT_2024.values())
        ed = bool((h.get("services") or {}).get("emergency"))
        ed_annual = annual * S.ED_VISITS_PER_DISCHARGE if ed else 0.0
        plans.append({
            "hospital_id": hid, "state": h["state"], "ccn": h["ccn"], "inpatient_annual": annual, "births_annual": b,
            "nondelivery_annual": max(annual - b, 0.0), "alos": alos,
            "emergency_annual": ed_annual * (1 - S.ED_ADMITTED_SHARE - S.ED_OBSERVATION_SHARE),
            "ed_visits_annual": ed_annual,
            "observation_annual": annual * S.OBSERVATION_PER_DISCHARGE,
            "outpatient_surgery_annual": annual * S.OUTPATIENT_SURGERY_PER_DISCHARGE,
            "clinic_annual": pcp_by_h[hid] * S.PCP_ENCOUNTERS_PER_DAY * S.PCP_CLINIC_DAYS_PER_YEAR,
            "pcps": pcp_by_h[hid],
            "open_stays": annual / 365.0 * min(alos, MAX_CENSUS_STAY),
            "basis": {"inpatient": basis, "births": b_basis,
                      "emergency": f"{S.ED_VISITS_PER_DISCHARGE} ED visits per discharge (illustrative) x (1 - "
                                   f"{S.ED_ADMITTED_SHARE} admitted (hcup_2023) - {S.ED_OBSERVATION_SHARE} observation "
                                   "(nhamcs_2022))" if ed else "no emergency department",
                      "observation": f"{S.OBSERVATION_PER_DISCHARGE} per discharge (medpac_2026)",
                      "outpatient_surgery": f"{S.OUTPATIENT_SURGERY_PER_DISCHARGE} per discharge (hcup_nass / hcup_2023)",
                      "clinic": f"{pcp_by_h[hid]} primary care physicians x {S.PCP_ENCOUNTERS_PER_DAY} a day "
                                f"(weidner_2018) x {S.PCP_CLINIC_DAYS_PER_YEAR} days (assumption)",
                      "open_stays": f"discharges a day x average stay {min(alos, MAX_CENSUS_STAY):.2f} days (cost_report_2024, "
                                    f"capped at {MAX_CENSUS_STAY:g})"},
        })

    # Condition mix from each hospital's Medicare DRG list.
    drg_lists = {h["hospital_id"]: ((_fig(h, "medicare_inpatient_2024") or {}).get("drgs") or {}) for h in hospitals}
    pooled_sev: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for hid, drgs in drg_lists.items():
        for d, n in drgs.items():
            fam = fam_of.get(d)
            if fam:
                pooled_sev[fam][d] += n

    def mix(drgs: dict[str, float]) -> tuple[dict, dict, float]:
        fam_n: dict[str, float] = defaultdict(float)
        covered = 0.0
        total = float(sum(drgs.values()))
        for d, n in drgs.items():
            fam = fam_of.get(d)
            if fam:
                fam_n[fam] += n
                covered += n
        shares = {f: n / covered for f, n in fam_n.items()} if covered else {}
        sev = {}
        for fam in shares:
            counts: dict[str, float] = defaultdict(float)
            own = {d: n for d, n in drgs.items() if fam_of.get(d) == fam}
            pool = pooled_sev[fam]
            ptot = sum(pool.values()) or 1.0
            for d, n in own.items():
                counts[d] += n
            for d, n in pool.items():
                counts[d] += PSEUDO_COUNT * n / ptot
            tot = sum(counts.values())
            sev[fam] = {d: n / tot for d, n in counts.items()}
        return shares, sev, (covered / total if total else 0.0)

    pooled_community: dict[str, float] = defaultdict(float)
    for hid in COMMUNITY:
        for d, n in drg_lists.get(hid, {}).items():
            pooled_community[d] += n
    families = {}
    for p in plans:
        hid = p["hospital_id"]
        drgs = drg_lists.get(hid) or {}
        note = "Simulated DRG mix" if profile["system_id"] == "contoso-health" else "own Medicare DRG list (CMS, CY2024)"
        if not drgs:
            if hid == "medical-park":
                drgs = {d: n for d, n in pooled_community.items() if fam_of.get(d) in SURGICAL_FAMILIES}
                for fam_key in SURGICAL_FAMILIES:   # the community pool lists few surgical DRGs; add the system's
                    for d, n in pooled_sev[fam_key].items():
                        drgs[d] = drgs.get(d, 0) + n
                note = "no public DRG list: the system's surgical and orthopaedic families (assumption)"
            else:
                drgs = dict(pooled_community)
                note = "no public DRG list: pooled mix of the system's community hospitals (assumption)"
        shares, sev, covered = mix(drgs)
        families[hid] = {"shares": shares, "severity": sev, "covered": round(covered, 4), "note": note,
                         "drg_severity": {d: _severity(titles.get(d)) for fam in sev for d in sev[fam]},
                         "drg_expired": {d: "EXPIRED" in (titles.get(d) or "").upper() for fam in sev for d in sev[fam]}}
        p["basis"]["mix"] = {"note": note, "covered_share": round(covered, 4)}
    return {"hospitals": plans, "families": families}


def window_count(annual: float) -> int:
    return int(round(annual * SCALE))
