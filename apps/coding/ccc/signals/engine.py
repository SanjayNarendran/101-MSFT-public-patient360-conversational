"""Evaluate the clinical criteria over an encounter's structured data and indicator text.

    evaluate(evidence)          -> met signals (what the lanes draw and the reconciler reads)
    evaluate_all(evidence)      -> every criterion that applies, met or not, with the numbers behind it

`evidence` is a bundle from ccc.evidence.load, or rows in the SPEC 3.4 shapes ({"encounter", "flowsheet", "lab",
"mar", "orders", "notes", ...}) as the accuracy lab passes them. A signal:

    {signal_id, rule_id, version, version_id, ts, label, detail, met, kind, concept,
     indicators: [{ref: "lab:creatinine@2026-11-23T15:06:00", value: "2.14"}], criteria: {...}}
"""
from __future__ import annotations

import datetime as dt
import re

from .criteria import BY_RULE

ANTIHYPERTENSIVE_IV = re.compile(r"labetalol|hydralazine|nifedipine(?! extended| er\b)", re.I)


def _f(x) -> str:
    if x is None:
        return ""
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def _ref(table: str, key: str, t: dt.datetime) -> str:
    return f"{table}:{key}@{t:%Y-%m-%dT%H:%M:%S}"


def _bundle(evidence: dict) -> dict:
    if "times" in evidence and "notes" in evidence and "flowsheet" in evidence:
        return evidence
    from ccc import evidence as ev_mod  # noqa: PLC0415

    return ev_mod.from_rows(evidence)


def _sig(ev: dict, rule_id: str, ts, label: str, indicators: list[dict], met: bool = True, detail: str = "",
         criteria: dict | None = None, kind: str = "indicator") -> dict:
    c = BY_RULE[rule_id]
    return {"signal_id": f"s-{ev['csn']}-{rule_id.lower().removeprefix('sig-')}", "rule_id": rule_id,
            "version": c["version"], "version_id": c["source"], "ts": ts, "label": label, "detail": detail,
            "met": met, "kind": kind, "concept": c.get("concept"), "indicators": indicators, "criteria": criteria or {}}


def _series(ev: dict, measure: str, table: str = "flowsheet") -> list[dict]:
    key = "measure" if table == "flowsheet" else "test"
    return [r for r in ev[table] if r.get(key) == measure and (r.get("value") is not None or r.get("text"))]


def _first(rows: list[dict], pred) -> dict | None:
    return next((r for r in rows if r.get("value") is not None and pred(r["value"])), None)


def _window(ev: dict, hours: float) -> tuple[dt.datetime | None, dt.datetime | None]:
    a = ev["times"].get("admit")
    return a, (a + dt.timedelta(hours=hours)) if a else None


def _in(r: dict, lo, hi) -> bool:
    return (lo is None or r["ts"] >= lo - dt.timedelta(hours=1)) and (hi is None or r["ts"] <= hi)


# --- sepsis ---------------------------------------------------------------------------------------------------------
def sirs(ev: dict) -> dict | None:
    b = BY_RULE["SIG-SIRS"]["body"]["criteria"]
    lo, hi = _window(ev, 24)
    hits = []
    t = _first([r for r in _series(ev, "temp_c") if _in(r, lo, hi)], lambda v: v > b["temp_c_above"] or v < b["temp_c_below"])
    if t:
        hits.append(("temp_c", "flowsheet", t))
    h = _first([r for r in _series(ev, "hr") if _in(r, lo, hi)], lambda v: v > b["hr_above"])
    if h:
        hits.append(("hr", "flowsheet", h))
    rr = _first([r for r in _series(ev, "rr") if _in(r, lo, hi)], lambda v: v > b["rr_above"])
    if not rr:
        rr = _first([r for r in _series(ev, "paco2", "lab") if _in(r, lo, hi)], lambda v: v < b["paco2_below"])
        if rr:
            hits.append(("paco2", "lab", rr))
    else:
        hits.append(("rr", "flowsheet", rr))
    w = _first([r for r in _series(ev, "wbc", "lab") if _in(r, lo, hi)], lambda v: v > b["wbc_above"] or v < b["wbc_below"])
    if not w:
        w = _first([r for r in _series(ev, "bands", "lab") if _in(r, lo, hi)], lambda v: v > b["bands_above"])
        if w:
            hits.append(("bands", "lab", w))
    else:
        hits.append(("wbc", "lab", w))
    n = len(hits)
    if n < 2:
        return None
    ts = max(r["ts"] for _, _, r in hits)
    ind = [{"ref": _ref(tb, k, r["ts"]), "value": _f(r["value"])} for k, tb, r in sorted(hits, key=lambda x: x[2]["ts"])]
    return _sig(ev, "SIG-SIRS", ts, f"SIRS criteria met ({n} of 4)", ind,
                detail="; ".join(f"{SIRS_WORDS.get(k, k)} {_f(r['value'])}{' °C' if k == 'temp_c' else ''}"
                                 for k, _, r in hits),
                criteria={"met": n, "of": 4})


SIRS_WORDS = {"temp_c": "temperature", "hr": "heart rate", "rr": "respiratory rate", "paco2": "PaCO2", "wbc": "WBC",
              "bands": "bands"}


SOFA_RENAL = [(5.0, 4), (3.5, 3), (2.0, 2), (1.2, 1)]
SOFA_LIVER = [(12.0, 4), (6.0, 3), (2.0, 2), (1.2, 1)]


def _points_up(v: float, table: list[tuple[float, int]]) -> int:
    return next((p for th, p in table if v >= th), 0)


def sofa(ev: dict, exclude_systems: set[str] | None = None) -> dict:
    """SOFA by system in the first 24 hours against a baseline; the rise drives Sepsis-3. Systems without data score
    0 and say so. exclude_systems drops systems a payer doesn't count (the lungs in pneumonia under CC.PP.073)."""
    lo, hi = _window(ev, 24)
    out: dict[str, dict] = {}
    pao2 = [r for r in _series(ev, "pao2", "lab") if _in(r, lo, hi)]
    fio2 = [r for r in _series(ev, "fio2") if _in(r, lo, hi)]
    if pao2:
        worst = None
        for r in pao2:
            f = next((x["value"] for x in reversed(fio2) if x["ts"] <= r["ts"]), 21) or 21
            pf = r["value"] / (f / 100 if f > 1 else f)
            if worst is None or pf < worst[0]:
                worst = (pf, r)
        pf, r = worst
        pts = 4 if pf < 100 else 3 if pf < 200 else 2 if pf < 300 else 1 if pf < 400 else 0
        # 3 and 4 points need respiratory support (mechanical ventilation, CPAP or BiPAP, high-flow oxygen)
        support = any(re.search(r"vent|cpap|bipap|niv|high[- ]flow|hfnc", (x.get("text") or ""), re.I)
                      for x in _series(ev, "o2_device") if _in(x, lo, hi))
        if pts >= 3 and not support:
            pts = 2
        out["respiratory"] = {"points": pts, "value": f"PaO2/FiO2 {pf:.0f}" + ("" if support or pf >= 200 else
                                                                                ", no respiratory support"),
                              "ref": _ref("lab", "pao2", r["ts"])}
    else:
        out["respiratory"] = {"points": None, "value": "no arterial blood gas"}
    plt = [r for r in _series(ev, "platelets", "lab") if _in(r, lo, hi) and r.get("value") is not None]
    if plt:
        r = min(plt, key=lambda r: r["value"])
        v = r["value"]
        out["coagulation"] = {"points": 4 if v < 20 else 3 if v < 50 else 2 if v < 100 else 1 if v < 150 else 0,
                              "value": f"platelets {_f(v)}", "ref": _ref("lab", "platelets", r["ts"])}
    bil = [r for r in _series(ev, "bilirubin", "lab") if _in(r, lo, hi) and r.get("value") is not None]
    if bil:
        r = max(bil, key=lambda r: r["value"])
        out["liver"] = {"points": _points_up(r["value"], SOFA_LIVER), "value": f"bilirubin {_f(r['value'])}",
                        "ref": _ref("lab", "bilirubin", r["ts"])}
    maps = [r for r in _series(ev, "map") if _in(r, lo, hi) and r.get("value") is not None]
    pressors = [r for r in ev["mar"] if re.search(r"norepinephrine|vasopressin|epinephrine|dopamine|phenylephrine|dobutamine",
                                                   r.get("drug") or "", re.I) and _in(r, lo, hi)
                and not re.search(r"lidocaine|bupivacaine|with epinephrine", r.get("drug") or "", re.I)
                and "epidural" not in (r.get("route") or "").lower()]
    if pressors:
        pts, r, why = _pressor_points(pressors, ev)
        out["cardiovascular"] = {"points": pts, "value": why, "ref": _ref("mar", r["drug"], r["ts"])}
    elif maps:
        r = min(maps, key=lambda r: r["value"])
        out["cardiovascular"] = {"points": 1 if r["value"] < 70 else 0,
                                 "value": f"lowest MAP {_f(round(r['value']))} mmHg, no vasopressors",
                                 "ref": _ref("flowsheet", "map", r["ts"])}
    gcs = [r for r in _series(ev, "gcs") if _in(r, lo, hi) and r.get("value") is not None]
    if gcs:
        r = min(gcs, key=lambda r: r["value"])
        v = r["value"]
        out["cns"] = {"points": 4 if v < 6 else 3 if v < 10 else 2 if v < 13 else 1 if v < 15 else 0,
                      "value": f"GCS {_f(v)}", "ref": _ref("flowsheet", "gcs", r["ts"])}
    cr = [r for r in _series(ev, "creatinine", "lab") if _in(r, lo, hi) and r.get("value") is not None]
    if cr:
        r = max(cr, key=lambda r: r["value"])
        out["renal"] = {"points": _points_up(r["value"], SOFA_RENAL), "value": f"creatinine {_f(r['value'])} mg/dL",
                        "ref": _ref("lab", "creatinine", r["ts"]), "ts": r["ts"]}
    # Urine output over the first day: under 500 mL is 3 points, under 200 mL 4 (only when charted across the day)
    uo = [r for r in _series(ev, "urine_ml") if _in(r, lo, hi) and r.get("value") is not None]
    if uo and lo and (uo[-1]["ts"] - uo[0]["ts"]) >= dt.timedelta(hours=20):
        total = sum(r["value"] for r in uo)
        up = 4 if total < 200 else 3 if total < 500 else 0
        if up > (out.get("renal") or {}).get("points", 0):
            out["renal"] = {"points": up, "value": f"urine output {_f(total)} mL in 24 hours",
                            "ref": _ref("flowsheet", "urine_ml", uo[-1]["ts"]), "ts": uo[-1]["ts"]}
    # Baseline: known prior values; a system with none is taken as 0 (no known chronic organ dysfunction).
    base: dict[str, int] = {}
    prior_cr = [r for r in ev.get("prior_lab") or [] if r.get("test") == "creatinine" and r.get("value") is not None]
    base_basis = []
    if prior_cr:
        r = prior_cr[-1]
        base["renal"] = _points_up(r["value"], SOFA_RENAL)
        base_basis.append(f"creatinine {_f(r['value'])} on {r['ts']:%m/%d/%Y}")
    total_now = sum((v.get("points") or 0) for k, v in out.items() if k not in (exclude_systems or set()))
    total_base = sum(base.get(k, 0) for k in out if k not in (exclude_systems or set()))
    times = [v.get("ts") or (dt.datetime.fromisoformat(v["ref"].split("@")[1]) if v.get("ref") else None)
             for k, v in out.items() if (v.get("points") or 0) > 0 and k not in (exclude_systems or set())]
    return {"systems": out, "baseline": {"total": total_base, "by_system": base,
                                         "basis": "; ".join(base_basis) or "no known chronic organ dysfunction"},
            "total": total_now, "rise": total_now - total_base, "excluded": sorted(exclude_systems or []),
            "ts": max((t for t in times if t), default=None)}


def _pressor_points(pressors: list[dict], ev: dict) -> tuple[int, dict, str]:
    """SOFA cardiovascular points by agent and dose (mcg/kg/min), as Table 1 of the Sepsis-3 SOFA score (and payer
    policies such as CC.PP.073) states: dopamine 5 or less or any dobutamine 2; dopamine over 5, epinephrine or
    norepinephrine 0.1 or less 3; dopamine over 15, epinephrine or norepinephrine over 0.1 4. A dose in mcg/min is
    converted with the charted weight; an agent the table doesn't list, or a dose that can't be read, counts 3."""
    wt = next((r["value"] for r in reversed(_series(ev, "weight_kg")) if r.get("value")), None)
    best = (0, pressors[0], "")
    for r in pressors:
        drug = (r.get("drug") or "").lower()
        unit = (r.get("unit") or "").lower()
        try:
            dose = float(str(r.get("dose") or "").split()[0])
        except ValueError:
            dose = None
        if dose is not None and "mcg/min" in unit and "kg" not in unit and wt:
            dose = dose / wt
        elif dose is not None and "mcg/kg/min" not in unit:
            dose = None
        if "dobutamine" in drug:
            pts = 2
        elif "dopamine" in drug:
            pts = 4 if dose is not None and dose > 15 else 3 if dose is None or dose > 5 else 2
        elif "epinephrine" in drug:  # norepinephrine included
            pts = 4 if dose is not None and dose > 0.1 else 3
        else:
            pts = 3
        why = f"{r['drug']}" + (f" {dose:.2f} mcg/kg/min" if dose is not None else "")
        if pts > best[0]:
            best = (pts, r, why)
    return best


def infection_suspected(ev: dict) -> bool:
    """Sepsis-3 needs suspected infection: cultures drawn, or an antibiotic given for treatment (not prophylaxis)."""
    if any(r.get("test", "").endswith("_culture") for r in ev["lab"]):
        return True
    return any(re.search(r"ceftriaxone|azithromycin|piperacillin|vancomycin|cefepime|meropenem|levofloxacin|ampicillin|"
                         r"gentamicin|doxycycline|amoxicillin", r.get("drug") or "", re.I)
               and not re.search(r"prophylaxis", r.get("order_reason") or "", re.I) for r in ev["mar"])


def sofa_signal(ev: dict) -> dict | None:
    if not infection_suspected(ev):
        return None
    s = sofa(ev)
    if s["rise"] < BY_RULE["SIG-SOFA"]["body"]["rise_min"]:
        return None
    ind = [{"ref": v["ref"], "value": f"{v['value'].split(' ')[-2] if 'mg/dL' in v['value'] else v['value'].split(' ')[-1]}"
                                      f" ({k if k != 'cns' else 'CNS'} {v['points']})"}
           for k, v in s["systems"].items() if (v.get("points") or 0) > 0 and v.get("ref")]
    return _sig(ev, "SIG-SOFA", s["ts"], f"SOFA rise of {s['rise']} from baseline", ind,
                detail=", ".join(f"{'CNS' if k == 'cns' else k} {v['points']}" for k, v in s["systems"].items()
                                 if (v.get("points") or 0) > 0),
                criteria={"rise": s["rise"], "baseline": s["baseline"]["total"], "total": s["total"]})


def lactate(ev: dict) -> dict | None:
    r = _first(_series(ev, "lactate", "lab"), lambda v: v > BY_RULE["SIG-LACTATE"]["body"]["above"])
    if not r:
        return None
    return _sig(ev, "SIG-LACTATE", r["ts"], "Lactate 4 or more" if r["value"] >= 4 else "Lactate above 2",
                [{"ref": _ref("lab", "lactate", r["ts"]), "value": _f(r["value"])}], criteria={"value": r["value"]})


# --- kidneys ------------------------------------------------------------------------------------------------------------
def kdigo(ev: dict) -> dict | None:
    cr = [r for r in _series(ev, "creatinine", "lab") if r.get("value") is not None]
    if not cr:
        return None
    admit = ev["times"].get("admit")
    prior = [r for r in ev.get("prior_lab") or [] if r.get("test") == "creatinine" and r.get("value") is not None
             and (admit is None or r["ts"] >= admit - dt.timedelta(days=365))]
    # KDIGO 2.1.1-2.1.2: AKI is a rise (0.3 mg/dL within 48 hours, or 1.5 times a baseline); a creatinine that only
    # falls during the stay isn't AKI, so a baseline taken from the stay must come before the peak it is compared with
    if prior:
        base = min(prior, key=lambda r: r["value"])
        peak = max(cr, key=lambda r: r["value"])
        basis = "prior"
    else:
        best = None
        for j, b2 in enumerate(cr):
            earlier = [a for a in cr[:j] if a["ts"] < b2["ts"]]
            if not earlier:
                continue
            a = min(earlier, key=lambda r: r["value"])
            if a["value"] and (best is None or b2["value"] / a["value"] > best[2]):
                best = (a, b2, b2["value"] / a["value"])
        if best is None:
            return None
        base, peak, _ = best
        basis = "lowest earlier in stay"
    ratio = peak["value"] / base["value"] if base["value"] else 0
    rise48 = any(b["value"] - a["value"] >= 0.3 and dt.timedelta(0) < b["ts"] - a["ts"] <= dt.timedelta(hours=48)
                 for a in cr for b in cr)
    if ratio < 1.5 and not rise48:
        return None
    stage = 3 if ratio >= 3 or peak["value"] >= 4.0 else 2 if ratio >= 2 else 1
    ind = [{"ref": _ref("lab", "creatinine", peak["ts"]), "value": _f(peak["value"])},
           {"ref": _ref("lab", "creatinine", base["ts"]), "value": f"{_f(base['value'])} baseline"}]
    return _sig(ev, "SIG-KDIGO", peak["ts"] if basis == "prior" else peak["ts"], f"Acute kidney injury, KDIGO stage {stage}",
                ind, detail=f"creatinine {_f(peak['value'])} against {_f(base['value'])} ({ratio:.1f} times)",
                criteria={"stage": stage, "ratio": round(ratio, 2), "baseline_basis": basis})


def ckd_egfr(ev: dict) -> dict | None:
    rows = sorted([r for r in (ev.get("prior_lab") or []) + ev["lab"] if r.get("test") == "egfr" and r.get("value") is not None],
                  key=lambda r: r["ts"])
    low = [r for r in rows if r["value"] < 60]
    if len(low) < 2 or (low[-1]["ts"] - low[0]["ts"]).days < 90:
        return None
    if any(r["value"] >= 60 for r in rows if low[0]["ts"] <= r["ts"] <= low[-1]["ts"]):
        return None
    worst = min(low, key=lambda r: r["value"])["value"]
    cat = "G3a" if worst >= 45 else "G3b" if worst >= 30 else "G4" if worst >= 15 else "G5"
    return _sig(ev, "SIG-CKD-EGFR", low[-1]["ts"], "eGFR below 60 for more than 3 months",
                [{"ref": _ref("lab", "egfr", r["ts"]), "value": _f(r["value"])} for r in (low[0], low[-1])],
                detail=f"eGFR {_f(low[0]['value'])} to {_f(low[-1]['value'])} over {(low[-1]['ts'] - low[0]['ts']).days} days, "
                       f"category {cat}", criteria={"category": cat})


# --- brain, lungs ---------------------------------------------------------------------------------------------------------
def encephalopathy(ev: dict) -> dict | None:
    hits = []
    g = _first(_series(ev, "gcs"), lambda v: v < 15)
    if g:
        hits.append((g["ts"], {"ref": _ref("flowsheet", "gcs", g["ts"]), "value": _f(g["value"])}))
    cam = next((r for r in _series(ev, "cam_icu") if (r.get("text") or "").lower().startswith("pos") or r.get("value") == 1),
               None)
    if cam:
        hits.append((cam["ts"], {"ref": _ref("flowsheet", "cam_icu", cam["ts"]), "value": "positive"}))
    rass = _first(_series(ev, "rass"), lambda v: v != 0)
    if rass and not any(re.search(r"propofol|dexmedetomidine|midazolam|lorazepam", r.get("drug") or "", re.I)
                        for r in ev["mar"] if abs((r["ts"] - rass["ts"]).total_seconds()) < 6 * 3600):
        hits.append((rass["ts"], {"ref": _ref("flowsheet", "rass", rass["ts"]), "value": _f(rass["value"])}))
    if not hits:
        return None
    hits.sort(key=lambda h: h[0])
    ts = hits[1][0] if len(hits) > 1 else hits[0][0]
    return _sig(ev, "SIG-ENCEPHALOPATHY", ts, "Acute change in mental status", [h[1] for h in hits],
                criteria={"indicators": len(hits)})


def _on_room_air(ev: dict, t: dt.datetime) -> bool:
    dev = [r for r in _series(ev, "o2_device") if r["ts"] <= t]
    if not dev:
        return True
    last = dev[-1]
    return "room" in (last.get("text") or "").lower() or last.get("value") == 0


def hypoxemia(ev: dict) -> dict | None:
    lim = BY_RULE["SIG-HYPOXEMIA"]["body"]["spo2_at_most"]
    for r in _series(ev, "spo2"):
        if r.get("value") is not None and r["value"] <= lim and (_on_room_air(ev, r["ts"]) or "room air" in (r.get("text") or "").lower()):
            how = " with walking" if re.search(r"walk|ambul|exert", r.get("text") or "", re.I) else ""
            return _sig(ev, "SIG-HYPOXEMIA", r["ts"], f"SpO2 {_f(r['value'])}% on room air{how}",
                        [{"ref": _ref("flowsheet", "spo2", r["ts"]), "value": _f(r["value"])}])
    p = _first(_series(ev, "pao2", "lab"), lambda v: v <= BY_RULE["SIG-HYPOXEMIA"]["body"]["pao2_at_most"])
    if p:
        return _sig(ev, "SIG-HYPOXEMIA", p["ts"], f"PaO2 {_f(p['value'])} mmHg",
                    [{"ref": _ref("lab", "pao2", p["ts"]), "value": _f(p["value"])}])
    return None


def resp_failure(ev: dict) -> dict | None:
    b = BY_RULE["SIG-RESP-FAILURE"]["body"]
    ind = []
    p = _first(_series(ev, "pao2", "lab"), lambda v: v < b["pao2_below"])
    if p:
        ind.append({"ref": _ref("lab", "pao2", p["ts"]), "value": _f(p["value"])})
    s = next((r for r in _series(ev, "spo2") if r.get("value") is not None and r["value"] < b["spo2_below_on_room_air"]
              and _on_room_air(ev, r["ts"])), None)
    if s:
        ind.append({"ref": _ref("flowsheet", "spo2", s["ts"]), "value": _f(s["value"])})
    rr = _first(_series(ev, "rr"), lambda v: v > b["rr_above"])
    if rr:
        ind.append({"ref": _ref("flowsheet", "rr", rr["ts"]), "value": _f(rr["value"])})
    sup = next((r for r in _series(ev, "o2_device") if re.search(r"high-?flow|bipap|cpap|ventilat|non-?rebreather",
                                                                    r.get("text") or "", re.I)), None)
    if sup:
        ind.append({"ref": _ref("flowsheet", "o2_device", sup["ts"]), "value": sup.get("text")})
    pc = _first(_series(ev, "paco2", "lab"), lambda v: v > b["paco2_above"])
    ph = _first(_series(ev, "ph", "lab"), lambda v: v < b["ph_below"])
    if pc and ph:
        ind.append({"ref": _ref("lab", "paco2", pc["ts"]), "value": _f(pc["value"])})
    gas = bool(p or s or (pc and ph))
    work = bool(rr or sup)
    if not (gas and work):
        return None
    ts = max(dt.datetime.fromisoformat(i["ref"].split("@")[1]) for i in ind)
    return _sig(ev, "SIG-RESP-FAILURE", ts, "Hypoxemia with increased work of breathing or support", ind)


# --- nutrition, sodium, weight, skin ----------------------------------------------------------------------------------
def malnutrition(ev: dict) -> list[dict]:
    out = []
    for n in ev["notes"]:
        if n.get("kind") != "dietitian":
            continue
        t = n["text"]
        neg = re.search(r"does not meet (?:the )?criteria for malnutrition|no phenotypic criterion met|"
                        r"not meet criteria for malnutrition", t, re.I)
        pos = re.search(r"meets (?:ASPEN(?:/AND)?|AND/ASPEN)? ?criteria for (severe|moderate|mild)? ?(?:acute |chronic )?"
                        r"(?:illness[- ]related )?malnutrition", t, re.I)
        ref = f"note:{n['note_id']}"
        if pos and not neg:
            sev = (pos.group(1) or "").lower() or "moderate"
            out.append(_sig(ev, "SIG-ASPEN", n.get("signed_ts") or n.get("service_from"),
                            f"Dietitian: ASPEN/AND criteria for {sev} malnutrition met",
                            [{"ref": ref, "value": pos.group(0)}], criteria={"severity": sev}))
        glim = re.search(r"GLIM[^.]{0,80}\b(met|meets)\b", t, re.I)
        if glim and not re.search(r"no phenotypic criterion met", t, re.I):
            out.append(_sig(ev, "SIG-GLIM", n.get("signed_ts") or n.get("service_from"), "Dietitian: GLIM criteria met",
                            [{"ref": ref, "value": glim.group(0)}]))
    return out


def hyponatremia(ev: dict) -> dict | None:
    rows = [r for r in _series(ev, "sodium", "lab") if r.get("value") is not None and r["value"] < 135]
    if not rows:
        return None
    low = min(rows, key=lambda r: r["value"])
    v = low["value"]
    sev = "profound" if v < 125 else "moderate" if v < 130 else "mild"
    return _sig(ev, "SIG-HYPONATREMIA", low["ts"], f"Sodium {_f(v)}, {sev} hyponatremia range",
                [{"ref": _ref("lab", "sodium", low["ts"]), "value": _f(v)}], criteria={"severity": sev,
                                                                                    "query": v < 130})


def bmi(ev: dict) -> dict | None:
    rows = [r for r in _series(ev, "bmi") if r.get("value")]
    if not rows or (ev.get("age") or 0) < 20:
        return None
    r = rows[0]
    v = r["value"]
    if v >= 40:
        cls = "obesity class 3 range"
    elif v >= 35:
        cls = "obesity class 2 range"
    elif v >= 30:
        cls = "obesity class 1 range"
    elif v < 18.5:
        cls = "underweight range"
    else:
        return None
    return _sig(ev, "SIG-BMI", r["ts"], f"BMI {_f(v)}, {cls}", [{"ref": _ref("flowsheet", "bmi", r["ts"]), "value": _f(v)}],
                criteria={"class": cls})


def pressure_injury(ev: dict) -> dict | None:
    for n in ev["notes"]:
        if n.get("kind") not in ("nursing",):
            continue
        m = re.search(r"pressure (?:injury|ulcer)[^.]{0,60}?stage\s*(1|2|3|4|unstageable|deep tissue)", n["text"], re.I)
        if m:
            return _sig(ev, "SIG-PRESSURE-INJURY", n.get("signed_ts") or n.get("service_from"),
                        f"Nursing documents a stage {m.group(1)} pressure injury",
                        [{"ref": f"note:{n['note_id']}", "value": m.group(0)}], criteria={"stage": m.group(1)})
    return None


def heart_failure(ev: dict) -> dict | None:
    ind = []
    amb = ev.get("setting") in ("clinic", "emergency")
    lim = BY_RULE["SIG-HEART-FAILURE"]["body"]["bnp_at_least_ambulatory" if amb else "bnp_at_least_inpatient"]
    b = _first(_series(ev, "bnp", "lab"), lambda v: v >= lim)
    if b:
        ind.append({"ref": _ref("lab", "bnp", b["ts"]), "value": _f(b["value"])})
    diur = next((r for r in ev["mar"] if re.search(r"furosemide|bumetanide|torsemide", r.get("drug") or "", re.I)
                 and "iv" in (r.get("route") or "").lower()), None)
    if diur:
        ind.append({"ref": _ref("mar", diur["drug"], diur["ts"]), "value": f"{diur.get('dose')} {diur.get('unit')} IV"})
    w = [r for r in _series(ev, "weight_kg") if r.get("value")]
    if len(w) >= 2 and w[-1]["value"] - w[0]["value"] >= 2:
        ind.append({"ref": _ref("flowsheet", "weight_kg", w[-1]["ts"]), "value": f"{_f(w[-1]['value'])} kg"})
    for t in ev.get("transcripts") or []:
        for tu in t["turns"]:
            if re.search(r"ankles? (?:have been )?swell|two pillows|stop halfway|leaves a dent", tu["text"], re.I):
                ind.append({"ref": f"transcript:{t['transcript_id']}#turn:{tu['turn']}", "value": tu["text"][:80]})
    ordered = [o for o in ev["orders"] if re.search(r"\bBNP\b|echocardiogram", o.get("detail") or "", re.I)]
    for o in ordered:
        ind.append({"ref": _ref("orders", o["kind"], o["ts"]), "value": o["detail"]})
    signs = [i for i in ind if not i["ref"].startswith("orders:")]
    if len(signs) < 2:
        return None
    ts = max(dt.datetime.fromisoformat(i["ref"].split("@")[1]) if "@" in i["ref"] else ev["times"]["admit"]
             for i in ind)
    return _sig(ev, "SIG-HEART-FAILURE", ts, "Signs of fluid overload or heart failure", ind,
                criteria={"signs": len(signs)})


def abla(ev: dict) -> dict | None:
    hb = [r for r in _series(ev, "hgb", "lab") if r.get("value") is not None]
    if len(hb) < 2:
        return None
    first = hb[0]
    nadir = min(hb, key=lambda r: r["value"])
    drop = round(first["value"] - nadir["value"], 1)
    rbc = next((r for r in ev["mar"] if "red blood cells" in (r.get("drug") or "").lower()), None)
    if drop < BY_RULE["SIG-ABLA"]["body"]["drop_at_least_g_dl"] and not rbc:
        return None
    ind = [{"ref": _ref("lab", "hgb", first["ts"]), "value": _f(first["value"])},
           {"ref": _ref("lab", "hgb", nadir["ts"]), "value": _f(nadir["value"])}]
    if rbc:
        ind.append({"ref": _ref("mar", rbc["drug"], rbc["ts"]), "value": f"{rbc.get('dose')} {rbc.get('unit')}"})
    return _sig(ev, "SIG-ABLA", nadir["ts"], f"Hemoglobin drop of {_f(drop)} g/dL" + (" with transfusion" if rbc else ""),
                ind, criteria={"drop": drop, "transfused": bool(rbc), "nadir": nadir["value"]})


# --- births ---------------------------------------------------------------------------------------------------------------
def _bp_pairs(ev: dict) -> list[tuple[dt.datetime, float | None, float | None]]:
    sbp = {r["ts"]: r["value"] for r in _series(ev, "sbp")}
    dbp = {r["ts"]: r["value"] for r in _series(ev, "dbp")}
    return sorted((t, sbp.get(t), dbp.get(t)) for t in set(sbp) | set(dbp))


def first_line_antihypertensive(row: dict) -> bool:
    """PC-08's first-line drugs: IV labetalol, IV hydralazine, oral immediate-release nifedipine. Magnesium sulfate
    isn't an antihypertensive, and an extended-release tablet or oral labetalol doesn't count."""
    drug = (row.get("drug") or "").lower()
    route = (row.get("route") or "").lower()
    st = str(row.get("status") or row.get("action") or "").lower()
    if st and any(w in st for w in ("not given", "held", "refused", "cancel", "discontinued", "missed")):
        return False
    if "labetalol" in drug or "hydralazine" in drug:
        return route.startswith("iv")
    if "nifedipine" in drug:
        return route.startswith(("po", "oral")) and not re.search(r"extended|\bER\b|\bXL\b|\bSR\b|\bCR\b", drug, re.I)
    return False


def severe_htn(ev: dict) -> list[dict]:
    """Severe-range pressure confirmed within 15 minutes (ACOG), and PC-08's first episode: persistence by the Joint
    Commission's recheck rules and treatment timed from the first severe reading (CMS1321)."""
    b = BY_RULE["SIG-SEVERE-HTN"]["body"]
    tb = BY_RULE["SIG-SEVERE-HTN-TREATMENT"]["body"]
    pairs = _bp_pairs(ev)

    def severe(s_, d_):
        return (s_ or 0) >= b["sbp_at_least"] or (d_ or 0) >= b["dbp_at_least"]

    sev = [(t, s_, d_) for t, s_, d_ in pairs if severe(s_, d_)]
    out = []
    confirmed = None
    for i, (t, s_, d_) in enumerate(sev):
        nxt = next(((t2, s2, d2) for t2, s2, d2 in sev[i + 1:] if dt.timedelta(0) < t2 - t <= dt.timedelta(minutes=15)), None)
        if nxt:
            confirmed = ((t, s_, d_), nxt)
            break
    if confirmed:
        (t1, s1, d1), (t2, s2, d2) = confirmed
        out.append(_sig(ev, "SIG-SEVERE-HTN", t2, "Severe-range blood pressure confirmed within 15 minutes",
                        [{"ref": _ref("flowsheet", "sbp", t1), "value": f"{_f(s1)}/{_f(d1)}"},
                         {"ref": _ref("flowsheet", "sbp", t2), "value": f"{_f(s2)}/{_f(d2)}"}],
                        criteria={"first_severe": t1, "confirmed": t2}))
    if sev:
        # CMS1321 (Joint Commission FAQ, SMFM 2022): the episode starts at the first severe reading. It is persistent
        # unless the last recheck within 15 minutes is below the severe range and every reading from 16 to 60 minutes
        # is too; no recheck within 15 minutes, or none from 16 to 60 minutes, leaves it persistent.
        t0, s0, d0 = sev[0]
        hour = dt.timedelta(minutes=tb["episode_minutes"])
        early = [(t, s_, d_) for t, s_, d_ in pairs if dt.timedelta(0) < t - t0 <= dt.timedelta(minutes=15)]
        late = [(t, s_, d_) for t, s_, d_ in pairs if dt.timedelta(minutes=15) < t - t0 <= hour]
        if not early:
            persistent, why = True, "no recheck within 15 minutes"
        elif severe(early[-1][1], early[-1][2]):
            persistent, why = True, f"still severe at {early[-1][0]:%H:%M}"
        elif any(severe(x[1], x[2]) for x in late):
            hit = next(x for x in late if severe(x[1], x[2]))
            persistent, why = True, f"severe again at {hit[0]:%H:%M}, within the hour"
        elif not late:
            persistent, why = True, "no reading from 16 to 60 minutes"
        else:
            persistent, why = False, "rechecks within the hour stayed below the severe range"
        doses = [r for r in ev["mar"] if first_line_antihypertensive(r) and r["ts"] >= t0]
        tx = doses[0] if doses else None
        mins = round((tx["ts"] - t0).total_seconds() / 60) if tx else None
        conf_mins = round((tx["ts"] - confirmed[1][0]).total_seconds() / 60) if tx and confirmed else None
        met = (persistent and tx is not None and mins <= tb["treat_within_minutes"]) if persistent else None
        in_hour = [r for r in doses if r["ts"] - t0 <= hour]
        label = (f"Treated {mins} minutes after the first severe reading" if tx and persistent else
                 "No first-line antihypertensive within 60 minutes of the first severe reading" if persistent else
                 "Not a persistent episode: rechecks within the hour stayed below the severe range")
        out.append(_sig(ev, "SIG-SEVERE-HTN-TREATMENT", tx["ts"] if tx else t0, label,
                        [{"ref": _ref("flowsheet", "sbp", t0), "value": f"{_f(s0)}/{_f(d0)}"}] +
                        [{"ref": _ref("mar", r["drug"], r["ts"]), "value": f"{r['drug']} {r.get('dose')} {r.get('unit')}"}
                         for r in in_hour or ([tx] if tx else [])],
                        met=met, kind="timeliness",
                        criteria={"first_severe": t0, "confirmed": confirmed[1][0] if confirmed else None,
                                  "persistent": persistent, "persistence": why,
                                  "first_treatment": tx["ts"] if tx else None,
                                  "minutes_from_first_severe": mins, "minutes_from_confirmation": conf_mins,
                                  "episode_doses": [{"ts": r["ts"], "drug": r["drug"], "dose": r.get("dose"),
                                                     "unit": r.get("unit")} for r in in_hour]}))
        # Later single severe readings that a recheck within 15 minutes brought below the severe range: no treatment
        # is required. Readings inside the first episode's hour belong to that episode.
        single = []
        for t, s_, d_ in sev:
            if t - t0 <= hour:
                continue
            recheck = next(((t2, s2, d2) for t2, s2, d2 in pairs if dt.timedelta(0) < t2 - t <= dt.timedelta(minutes=15)),
                           None)
            treated = any(t <= r["ts"] <= t + hour for r in ev["mar"] if first_line_antihypertensive(r))
            if recheck and not severe(recheck[1], recheck[2]) and not treated:
                single.append({"ts": t, "value": f"{_f(s_)}/{_f(d_)}", "recheck_ts": recheck[0],
                               "recheck": f"{_f(recheck[1])}/{_f(recheck[2])}"})
        if out:
            out[0]["criteria"]["unconfirmed_single_readings"] = single
    return out


def preeclampsia_severe(ev: dict) -> dict | None:
    if not ev.get("ob_delivery") and ev.get("setting") != "obstetric_inpatient":
        return None
    sev = severe_htn(ev)
    ind, feats = [], []
    if sev:
        ind += sev[0]["indicators"]
        feats.append("severe-range pressures confirmed")
    pcr = _first(_series(ev, "protein_creatinine_ratio", "lab"), lambda v: v >= 0.3)
    if pcr:
        ind.append({"ref": _ref("lab", "protein_creatinine_ratio", pcr["ts"]), "value": _f(pcr["value"])})
    plt = _first(_series(ev, "platelets", "lab"), lambda v: v < 100)
    if plt:
        ind.append({"ref": _ref("lab", "platelets", plt["ts"]), "value": _f(plt["value"])})
        feats.append("platelets under 100")
    lft = _first(_series(ev, "ast", "lab") + _series(ev, "alt", "lab"), lambda v: v >= 70)
    if lft:
        feats.append("transaminases twice normal")
    cr = _first(_series(ev, "creatinine", "lab"), lambda v: v > 1.1)
    if cr:
        feats.append("creatinine over 1.1")
    if not feats or not (pcr or feats):
        return None
    ts = max(dt.datetime.fromisoformat(i["ref"].split("@")[1]) for i in ind) if ind else None
    return _sig(ev, "SIG-PREECLAMPSIA-SEVERE", ts, "Preeclampsia with severe features by ACOG criteria", ind,
                criteria={"severe_features": feats, "proteinuria": bool(pcr)})


def gest_htn(ev: dict) -> dict | None:
    if ev.get("setting") != "obstetric_inpatient" or preeclampsia_severe(ev):
        return None
    pairs = [(t, s, d) for t, s, d in _bp_pairs(ev) if (s or 0) >= 140 or (d or 0) >= 90]
    for i, (t, s, d) in enumerate(pairs):
        later = next(((t2, s2, d2) for t2, s2, d2 in pairs[i + 1:] if t2 - t >= dt.timedelta(hours=4)), None)
        if later:
            return _sig(ev, "SIG-GEST-HTN", later[0], "Blood pressure 140/90 or more twice, 4 hours apart",
                        [{"ref": _ref("flowsheet", "sbp", t), "value": f"{_f(s)}/{_f(d)}"},
                         {"ref": _ref("flowsheet", "sbp", later[0]), "value": f"{_f(later[1])}/{_f(later[2])}"}])
    return None


def hellp(ev: dict) -> dict | None:
    if ev.get("setting") != "obstetric_inpatient":
        return None
    plt = [r for r in _series(ev, "platelets", "lab") if r.get("value") is not None]
    ast = [r for r in _series(ev, "ast", "lab") + _series(ev, "alt", "lab") if r.get("value") is not None]
    if not plt or not ast:
        return None
    low = min(plt, key=lambda r: r["value"])
    b = BY_RULE["SIG-HELLP"]["body"]

    def uln(r):
        m = re.search(r"(?:ref(?:erence)?|normal)[^0-9]{0,12}\d+(?:\.\d+)?\s*[-–]\s*(\d+(?:\.\d+)?)", r.get("text") or "", re.I)
        return float(m.group(1)) if m else float(b["transaminase_uln_default"])

    high = max(ast, key=lambda r: r["value"] / uln(r))
    ldh = [r for r in _series(ev, "ldh", "lab") if r.get("value") is not None]
    bili = [r for r in _series(ev, "bilirubin", "lab") if r.get("value") is not None]
    hemolysis = next((r for r in ldh if r["value"] >= b["ldh_at_least"]), None) or \
        next((r for r in bili if r["value"] >= b["bilirubin_at_least"]), None)
    hyper = any(((s_ or 0) >= 140 or (d_ or 0) >= 90) for _, s_, d_ in _bp_pairs(ev))
    met = (low["value"] < b["platelets_below"] and high["value"] > 2 * uln(high) and hemolysis is not None and hyper)
    ind = [{"ref": _ref("lab", "platelets", low["ts"]), "value": _f(low["value"])},
           {"ref": _ref("lab", high["test"], high["ts"]), "value": f"{_f(high['value'])} (upper limit {_f(uln(high))})"}]
    if hemolysis:
        ind.append({"ref": _ref("lab", hemolysis["test"], hemolysis["ts"]), "value": _f(hemolysis["value"])})
    return _sig(ev, "SIG-HELLP", max(low["ts"], high["ts"]), "HELLP criteria met" if met else "HELLP criteria not met",
                ind, met=met, kind="indicator" if met else "rule_out",
                criteria={"platelets": low["value"], "transaminase_times_uln": round(high["value"] / uln(high), 2),
                          "hemolysis": hemolysis is not None, "hypertension": hyper})


def pph(ev: dict) -> dict | None:
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("delivery_ts"):
        return None
    birth = d["delivery_ts"]
    q = [r for r in _series(ev, "qbl_ml") if r.get("value") is not None and birth <= r["ts"] <= birth + dt.timedelta(hours=24)]
    lim = BY_RULE["SIG-PPH"]["body"]["cumulative_ml_at_least"]
    hit = next((r for r in q if r["value"] >= lim), None)
    if hit:
        last = q[-1]
        how = "at cesarean" if "cesarean" in (d.get("method") or "") else "after birth"
        return _sig(ev, "SIG-PPH", hit["ts"], f"Quantitative blood loss of 1,000 mL or more {how}",
                    [{"ref": _ref("flowsheet", "qbl_ml", last["ts"]), "value": _f(last["value"])}],
                    criteria={"qbl_ml": last["value"]})
    if q:
        hr = _first([r for r in _series(ev, "hr") if birth <= r["ts"] <= birth + dt.timedelta(hours=24)], lambda v: v > 110)
        if hr:
            return _sig(ev, "SIG-PPH", hr["ts"], "Blood loss with tachycardia within 24 hours of birth",
                        [{"ref": _ref("flowsheet", "qbl_ml", q[-1]["ts"]), "value": _f(q[-1]["value"])},
                         {"ref": _ref("flowsheet", "hr", hr["ts"]), "value": _f(hr["value"])}])
    return None


def chorio(ev: dict) -> dict | None:
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"]:
        return None
    temps = [r for r in _series(ev, "temp_c") if r.get("value") is not None and (not d.get("delivery_ts") or r["ts"] <= d["delivery_ts"])]
    top = next((r for r in temps if r["value"] >= 39.0), None)
    if top:
        # 39.0 C or more on its own is suspected intraamniotic infection (ACOG Clinical Practice Update, 2024)
        return _sig(ev, "SIG-CHORIO", top["ts"], "Intrapartum fever of 39.0 C or more: suspected intraamniotic infection",
                    [{"ref": _ref("flowsheet", "temp_c", top["ts"]), "value": _f(top["value"])}],
                    criteria={"fever_c": top["value"], "rule": "39.0 C or more alone"})
    hi = next((r for r in temps if r["value"] >= 38.0), None)
    if not hi:
        return None
    extra = []
    w = _first(_series(ev, "wbc", "lab"), lambda v: v > 15)
    if w:
        extra.append({"ref": _ref("lab", "wbc", w["ts"]), "value": _f(w["value"])})
    fhr = _first([r for r in _series(ev, "hr_fetal") + _series(ev, "fhr_baseline")], lambda v: v > 160)
    if fhr:
        extra.append({"ref": _ref("flowsheet", fhr["measure"], fhr["ts"]), "value": _f(fhr["value"])})
    if extra:
        return _sig(ev, "SIG-CHORIO", hi["ts"], "Intrapartum fever with another clinical finding: suspected "
                                                "intraamniotic infection",
                    [{"ref": _ref("flowsheet", "temp_c", hi["ts"]), "value": _f(hi["value"])}] + extra,
                    criteria={"fever_c": hi["value"], "rule": "38.0-38.9 C with one more finding"})
    return _sig(ev, "SIG-CHORIO", hi["ts"], "Isolated maternal fever", [{"ref": _ref("flowsheet", "temp_c", hi["ts"]),
                                                                          "value": _f(hi["value"])}], kind="isolated_fever")


def gdm(ev: dict) -> dict | None:
    if ev.get("setting") != "obstetric_inpatient":
        return None
    meds = [r for r in ev["mar"] if re.search(r"insulin|metformin|glyburide", r.get("drug") or "", re.I)]
    mention = any(re.search(r"gestational diabetes|\bGDM\b", n["text"], re.I) and not re.search(
        r"no gestational diabetes", n["text"], re.I) for n in ev["notes"] if n.get("provider_documentation"))
    if not mention and not meds:
        return None
    cls = "A2GDM" if meds else "A1GDM"
    ind = [{"ref": _ref("mar", m["drug"], m["ts"]), "value": m["drug"]} for m in meds[:2]]
    return _sig(ev, "SIG-GDM", (meds[0]["ts"] if meds else ev["times"]["admit"]),
                f"Gestational diabetes, {cls[:2]} (medication {'given' if meds else 'not given'})", ind,
                criteria={"class": cls})


def arrest_dilation(ev: dict) -> dict | None:
    cx = [r for r in _series(ev, "cervix_cm") if r.get("value") is not None]
    b = BY_RULE["SIG-ARREST-DILATION"]["body"]
    d = ev.get("ob_delivery") or {}
    for i, r in enumerate(cx):
        if r["value"] < b["cervix_at_least_cm"]:
            continue
        same = [x for x in cx[i:] if x["value"] == r["value"]]
        if len(same) < 2:
            continue
        rom = d.get("rom_ts")
        if rom is None or rom >= same[-1]["ts"]:
            continue  # arrest is defined with ruptured membranes
        start = max(r["ts"], rom)
        span = same[-1]["ts"] - start
        mvu = [m for m in _series(ev, "mvu") if start <= m["ts"] <= same[-1]["ts"] and m.get("value") is not None]
        adequate = bool(mvu) and min(m["value"] for m in mvu) >= b["adequate_mvu"]
        need = b["no_change_hours_adequate"] if adequate else b["no_change_hours_inadequate"]
        oxytocin = any(re.search(r"oxytocin|pitocin", m.get("drug") or "", re.I) and m["ts"] <= same[-1]["ts"]
                       for m in ev["mar"])
        if not adequate and not oxytocin:
            continue  # 6 hours of inadequate contractions counts only with oxytocin
        if span >= dt.timedelta(hours=need):
            h, m = divmod(int(span.total_seconds() // 60), 60)
            ind = [{"ref": _ref("flowsheet", "cervix_cm", r["ts"]), "value": _f(r["value"])},
                   {"ref": _ref("flowsheet", "cervix_cm", same[-1]["ts"]), "value": _f(same[-1]["value"])}]
            if mvu:
                ind.append({"ref": _ref("flowsheet", "mvu", mvu[0]["ts"]), "value": _f(mvu[0]["value"])})
            return _sig(ev, "SIG-ARREST-DILATION", same[-1]["ts"],
                        f"No cervical change at {_f(r['value'])} cm for {h} hours {m} minutes with "
                        f"{'adequate' if adequate else 'inadequate'} contractions", ind,
                        criteria={"hours": round(span.total_seconds() / 3600, 2), "adequate": adequate})
    return None


def laceration(ev: dict) -> dict | None:
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("laceration_degree"):
        return None
    deg = int(d["laceration_degree"])
    if deg < 3:
        return None
    return _sig(ev, "SIG-LACERATION", d.get("delivery_ts"), f"Perineal laceration, degree {deg}",
                [{"ref": f"ob_delivery:{ev['csn']}", "value": f"degree {deg}"}], criteria={"degree": deg})


def evaluate_all(evidence: dict) -> list[dict]:
    ev = _bundle(evidence)
    out: list[dict] = []
    newborn = ev.get("setting") == "newborn"
    if not newborn:
        for fn in (sirs, sofa_signal, lactate, kdigo, ckd_egfr, encephalopathy, hypoxemia, resp_failure, hyponatremia, bmi,
                   pressure_injury, heart_failure, abla):
            s = fn(ev)
            if s:
                out.append(s)
        out += malnutrition(ev)
        if ev.get("setting") == "obstetric_inpatient" or (ev.get("ob_delivery") or {}).get("csn") == ev["csn"]:
            out += severe_htn(ev)
            for fn in (preeclampsia_severe, gest_htn, hellp, pph, chorio, gdm, arrest_dilation, laceration):
                s = fn(ev)
                if s:
                    out.append(s)
    for s in out:
        if isinstance(s.get("ts"), str):
            s["ts"] = dt.datetime.fromisoformat(s["ts"][:19])
    out.sort(key=lambda s: (s.get("ts") or dt.datetime.max, s["rule_id"]))
    return out


def evaluate(evidence: dict) -> list[dict]:
    """The criteria that are met, plus explicit rule-outs a reviewer needs (HELLP not met)."""
    return [s for s in evaluate_all(evidence) if s.get("met") or s.get("kind") in ("rule_out", "timeliness")]
