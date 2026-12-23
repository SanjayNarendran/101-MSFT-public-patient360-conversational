"""The encounter's timeline in the SPEC 5.2 `lanes` shape: vitals with clinical bands, labs with thresholds, medications
given, orders, notes with their spans, transcript turns, signals and, for births, the labor curve.

    lanes(ev, spans=[...], signals=[...], calendar_days=[...])

Bands and thresholds are drawing aids taken from the criteria the signals use (SIRS, SOFA, ACOG severe range); they
don't decide anything.
"""
from __future__ import annotations

import datetime as dt
import re

from .bundle import iso, ts

LABOR_MEASURES = {"cervix_cm", "station", "qbl_ml"}

VITAL_LABELS = {
    "sbp": ("Systolic", "mmHg"), "dbp": ("Diastolic", "mmHg"), "map": ("Mean arterial pressure", "mmHg"),
    "hr": ("Heart rate", "/min"), "temp_c": ("Temperature", "°C"), "rr": ("Respiratory rate", "/min"),
    "spo2": ("Oxygen saturation", "%"), "fio2": ("Inspired oxygen", "%"), "o2_lpm": ("Oxygen flow", "L/min"),
    "o2_device": ("Oxygen device", ""), "gcs": ("Glasgow Coma Scale", ""), "cam_icu": ("CAM-ICU", ""),
    "rass": ("RASS", ""), "weight_kg": ("Weight", "kg"), "bmi": ("BMI", ""), "urine_ml": ("Urine output", "mL"),
    "pain": ("Pain", "/10"), "fhr_category": ("Fetal heart rate category", ""), "mvu": ("Montevideo units", "MVU"),
    "cervix_cm": ("Cervical dilation", "cm"), "station": ("Fetal station", ""),
    "qbl_ml": ("Quantitative blood loss", "mL"),
}

LAB_LABELS = {
    "lactate": "Lactate", "wbc": "White cells", "bands": "Bands", "creatinine": "Creatinine", "bun": "BUN",
    "platelets": "Platelets", "hgb": "Hemoglobin", "hct": "Hematocrit", "bilirubin": "Bilirubin", "inr": "INR",
    "fibrinogen": "Fibrinogen", "albumin": "Albumin", "prealbumin": "Prealbumin", "bnp": "BNP", "troponin": "Troponin",
    "sodium": "Sodium", "potassium": "Potassium", "glucose": "Glucose", "pao2": "PaO2", "paco2": "PaCO2", "ph": "pH",
    "ast": "AST", "alt": "ALT", "uric_acid": "Uric acid", "protein_creatinine_ratio": "Protein to creatinine",
    "bile_acids": "Bile acids", "gbs": "Group B strep", "blood_culture": "Blood cultures",
    "sputum_culture": "Sputum culture", "urine_culture": "Urine culture", "type_screen": "Type and screen",
    "hba1c": "Hemoglobin A1c", "egfr": "eGFR", "uacr": "Urine albumin to creatinine",
}

MED_GROUPS = [
    ("newborn", r"phytonadione|hepatitis b vaccine|ophthalmic"),
    ("antibiotic", r"ceftriaxone|azithromycin|cefpodoxime|cefazolin|piperacillin|vancomycin|cephalexin|ampicillin|"
                   r"gentamicin|amoxicillin|doxycycline|levofloxacin|meropenem|clindamycin|cefepime"),
    ("fluid", r"lactated ringer|normal saline|sodium chloride|plasma-lyte|dextrose"),
    ("vasopressor", r"norepinephrine|vasopressin|phenylephrine|epinephrine infusion|dopamine|dobutamine"),
    ("antihypertensive", r"labetalol|hydralazine|nifedipine|amlodipine|losartan|lisinopril|chlorthalidone"),
    ("magnesium", r"magnesium"),
    ("uterotonic", r"oxytocin|carboprost|misoprostol|methylergonovine"),
    ("hemostatic", r"tranexamic"),
    ("blood", r"red blood cells|platelets|plasma|cryoprecipitate"),
    ("anesthesia", r"propofol|lidocaine|bupivacaine|ketamine|rocuronium|fentanyl"),
    ("analgesic", r"acetaminophen|ibuprofen|ketorolac|oxycodone|morphine|hydromorphone"),
    ("insulin", r"insulin"),
    ("anticoagulant", r"enoxaparin|heparin|apixaban|warfarin"),
    ("antiemetic", r"ondansetron|dexamethasone"),
    ("diuretic", r"furosemide|bumetanide|torsemide"),
    ("iron", r"ferrous|iron sucrose"),
]


def med_group(drug: str) -> str:
    for g, pat in MED_GROUPS:
        if re.search(pat, drug or "", re.I):
            return g
    return "other"


def is_births(ev: dict) -> bool:
    return ev.get("template") in ("births",) or ev.get("setting") == "obstetric_inpatient"


# Newborn ranges (a different normal from the adult SIRS cutoffs), each with its source.
NEWBORN_SOURCES = {
    "hr": "Newborn to 3 months, awake 100 to 205 per minute (American Heart Association, Pediatric Advanced Life "
          "Support Provider Manual, 2020)",
    "rr": "Infants 30 to 53 per minute (American Heart Association, Pediatric Advanced Life Support Provider Manual, "
          "2020)",
    "temp_c": "Normal 36.5 to 37.5 C (WHO, Thermal Protection of the Newborn, a practical guide, WHO/RHT/MSM/97.2, "
              "1997)",
    "spo2": "95% or more in the right hand or a foot passes (critical congenital heart disease screening, "
            "AAP-endorsed algorithm, Martin et al., Pediatrics 2020;146:e20191650)",
}


def newborn_bands(measure: str) -> list[dict]:
    src = NEWBORN_SOURCES.get(measure)
    if measure == "hr":
        return [{"from": 205, "to": None, "kind": "high", "label": "Over 205, above the newborn range", "source": src},
                {"from": None, "to": 100, "kind": "low", "label": "Under 100, below the newborn range", "source": src}]
    if measure == "rr":
        return [{"from": 53, "to": None, "kind": "high", "label": "Over 53, above the newborn range", "source": src},
                {"from": None, "to": 30, "kind": "low", "label": "Under 30, below the newborn range", "source": src}]
    if measure == "temp_c":
        return [{"from": 37.5, "to": None, "kind": "high", "label": "Over 37.5", "source": src},
                {"from": None, "to": 36.5, "kind": "low", "label": "Under 36.5", "source": src}]
    if measure == "spo2":
        return [{"from": None, "to": 95, "kind": "low", "label": "Under 95, a failed heart screen", "source": src}]
    return []


def clean_unit(u: str | None) -> str:
    """Units for display: UCUM annotations in braces ('{score}', '{ratio}') carry no unit."""
    return re.sub(r"\{[^}]*\}", "", u or "").strip()


def bands(measure: str, births: bool, newborn: bool = False) -> list[dict]:
    if newborn:
        return newborn_bands(measure)
    if measure == "sbp":
        return [{"from": 160, "to": None, "kind": "severe", "label": "Severe range, 160 or more"}] if births else \
            [{"from": None, "to": 90, "kind": "low", "label": "Under 90"}]
    if measure == "dbp":
        return [{"from": 110, "to": None, "kind": "severe", "label": "Severe range, 110 or more"}] if births else []
    if measure == "map":
        return [] if births else [{"from": None, "to": 70, "kind": "low", "label": "Under 70, a SOFA point"}]
    if measure == "hr":
        return [{"from": 110, "to": None, "kind": "high", "label": "Over 110"}] if births else \
            [{"from": 90, "to": None, "kind": "high", "label": "Over 90, a SIRS criterion"}]
    if measure == "temp_c":
        return [{"from": 38.0, "to": None, "kind": "high", "label": "38.0 or more" if births else
                 "Over 38.0, a SIRS criterion"},
                {"from": None, "to": 36.0, "kind": "low", "label": "Under 36.0"}]
    if measure == "rr":
        return [] if births else [{"from": 20, "to": None, "kind": "high", "label": "Over 20, a SIRS criterion"}]
    if measure == "spo2":
        return [{"from": None, "to": 90, "kind": "low", "label": "Under 90"}]
    if measure == "gcs":
        return [{"from": None, "to": 14.5, "kind": "low", "label": "Under 15, a SOFA point"}]
    if measure == "mvu":
        return [{"from": 200, "to": None, "kind": "adequate", "label": "200 or more, adequate contractions"}]
    return []


def thresholds(test: str, ev: dict, baseline: dict | None = None) -> list[dict]:
    births = is_births(ev)
    if test == "lactate":
        return [{"value": 2, "label": "2.0"}, {"value": 4, "label": "4.0"}]
    if test == "creatinine":
        out = [{"value": 1.2, "label": "1.2, a SOFA point"}, {"value": 2.0, "label": "2.0, two SOFA points"}]
        base = (baseline or {}).get("creatinine")
        if base:
            out.append({"value": round(base * 1.5, 2), "label": f"1.5 times the baseline {base:g}"})
        return out
    if test == "wbc":
        return [{"value": 12, "label": "12"}, {"value": 4, "label": "4"}]
    if test == "platelets":
        return [{"value": 100, "label": "100"}] if births else [{"value": 150, "label": "150"}]
    if test == "bilirubin":
        return [{"value": 1.2, "label": "1.2"}]
    if test == "hgb":
        return [{"value": 10, "label": "10"}] if births else [{"value": 8, "label": "8"}]
    if test == "egfr":
        return [{"value": 60, "label": "60"}]
    if test == "uacr":
        return [{"value": 30, "label": "30"}]
    if test == "bnp":
        return [{"value": 100, "label": "100"}]
    if test == "sodium":
        return [{"value": 135, "label": "135"}]
    if test in ("ast", "alt") and births:
        return [{"value": 70, "label": "70, twice normal"}]
    if test == "protein_creatinine_ratio":
        return [{"value": 0.3, "label": "0.3"}]
    return []


def lanes(ev: dict, spans: list[dict] | None = None, signals: list[dict] | None = None,
          calendar_days: list[dict] | None = None, baseline: dict | None = None) -> dict:
    """SPEC 5.2 lanes. `spans` are path A and B spans (E3's span shape) with finding_ids attached; `signals` are
    ccc.signals output; `calendar_days` the labor days for births."""
    births = is_births(ev)
    vitals: dict[str, dict] = {}
    for r in ev["flowsheet"]:
        m = r["measure"]
        if m in LABOR_MEASURES:
            continue
        label, unit = VITAL_LABELS.get(m, (m.replace("_", " ").capitalize(), r.get("unit") or ""))
        s = vitals.setdefault(m, {"measure": m, "label": label, "unit": clean_unit(unit or r.get("unit")), "points": [],
                                  "bands": bands(m, births, ev.get("setting") == "newborn")})
        p = {"ts": iso(r["ts"]), "value": r.get("value")}
        if r.get("text"):
            p["text"] = r["text"]
        if p["value"] is None and m == "cam_icu":
            p["value"] = 1 if (r.get("text") or "").lower().startswith("pos") else 0
        if p["value"] is None and m == "o2_device":
            p["value"] = 0 if "room" in (r.get("text") or "").lower() else 1
        s["points"].append(p)
    labs: dict[str, dict] = {}
    current_tests = {r["test"] for r in ev["lab"]}
    admit = ev["times"].get("admit")
    for r in ev["prior_lab"]:
        if r["test"] not in current_tests or not admit or r["ts"] < admit - dt.timedelta(days=400):
            continue
        s = labs.setdefault(r["test"], {"test": r["test"], "label": LAB_LABELS.get(r["test"], r["test"]),
                                        "unit": clean_unit(r.get("unit")), "points": [],
                                        "thresholds": thresholds(r["test"], ev, baseline)})
        s["points"].append({"ts": iso(r["ts"]), "value": r.get("value"), "flag": r.get("flag"),
                            "text": "before this stay", "prior": True, "csn": r.get("csn")})
    for r in ev["lab"]:
        t = r["test"]
        s = labs.setdefault(t, {"test": t, "label": LAB_LABELS.get(t, t), "unit": clean_unit(r.get("unit")), "points": [],
                                "thresholds": thresholds(t, ev, baseline)})
        p = {"ts": iso(r["ts"]), "value": r.get("value"), "flag": r.get("flag")}
        if r.get("text"):
            p["text"] = r["text"]
        s["points"].append(p)
    meds = [{"ts": iso(r["ts"]), "drug": r["drug"], "dose": r.get("dose"), "unit": r.get("unit"),
             "route": r.get("route"), "group": med_group(r["drug"]), "reason": r.get("order_reason")}
            for r in ev["mar"]]
    orders = [{"ts": iso(r["ts"]), "kind": r.get("kind"), "detail": r.get("detail")} for r in ev["orders"]]

    by_note: dict[str, list[dict]] = {}
    by_turn: dict[tuple[str, int], list[dict]] = {}
    for sp in spans or []:
        if sp.get("note_id"):
            by_note.setdefault(sp["note_id"], []).append(sp)
        elif sp.get("transcript_id"):
            by_turn.setdefault((sp["transcript_id"], int(sp.get("turn") or 0)), []).append(sp)

    def span_view(sp: dict) -> dict:
        v = {"span_id": sp["span_id"], "start": sp["start"], "end": sp["end"], "text": sp["text"],
             "assertion": sp.get("assertion") or "present", "finding_ids": list(sp.get("finding_ids") or [])}
        for k in ("kind", "code", "concept", "path"):
            if sp.get(k) is not None:
                v[k] = sp[k]
        return v

    notes = []
    cited_other = {sp.get("note_id") for sp in spans or [] if sp.get("finding_ids")}
    for n in ev["notes"] + [n for n in ev.get("other_notes") or [] if n["note_id"] in cited_other]:
        a = n.get("author") or {}
        entry = {"note_id": n["note_id"], "kind": n.get("kind"), "author": a.get("name") or n.get("author_id") or "",
                 "author_role": a.get("role") or "", "service_from": iso(n.get("service_from")),
                 "signed_ts": iso(n.get("signed_ts")), "title": n.get("title") or "", "text": n["text"],
                 "spans": [span_view(s) for s in sorted(by_note.get(n["note_id"], []), key=lambda s: (s["start"], s["end"]))],
                 "status": n.get("status"), "csn": n.get("csn"),
                 "provider_documentation": n.get("provider_documentation")}
        if n.get("csn") != ev["csn"]:
            entry["other_encounter"] = True
        notes.append(entry)
    transcripts = []
    for t in ev["transcripts"]:
        turns = []
        for tu in t["turns"]:
            sps = sorted(by_turn.get((t["transcript_id"], tu["turn"]), []), key=lambda s: s["start"])
            turns.append({"ts": iso(tu["ts"]), "speaker": tu["speaker"], "role": tu.get("role"), "text": tu["text"],
                          "span_ids": [s["span_id"] for s in sps], "turn": tu["turn"],
                          "spans": [span_view(s) for s in sps]})
        transcripts.append({"transcript_id": t["transcript_id"], "ts_start": iso(t["ts_start"]),
                            "ts_end": iso(t["ts_end"]), "title": t.get("title"), "speakers": t.get("speakers") or [],
                            "source": t.get("source"), "attribution": t.get("attribution"), "turns": turns})
    sigs = [{"signal_id": s["signal_id"], "ts": iso(s.get("ts")), "rule_id": s["rule_id"], "version": s.get("version"),
             "label": s["label"], "detail": s.get("detail") or "", "indicators": s.get("indicators") or [],
             "met": s.get("met", True), "kind": s.get("kind")}
            for s in signals or []]
    return {"vitals": list(vitals.values()), "labs": list(labs.values()), "meds": meds, "orders": orders,
            "notes": notes, "transcripts": transcripts, "signals": sigs,
            "labor": labor(ev, calendar_days) if births else None}


def _pph_threshold() -> int | None:
    from ccc.signals.criteria import BY_RULE  # noqa: PLC0415

    v = ((BY_RULE.get("SIG-PPH") or {}).get("body") or {}).get("cumulative_ml_at_least")
    return int(v) if v is not None else None


def labor(ev: dict, calendar_days: list[dict] | None = None) -> dict | None:
    d = ev.get("ob_delivery")
    if not d or d.get("csn") != ev["csn"]:
        return None
    fs = ev["flowsheet"]
    return {
        "cervix": [{"ts": iso(r["ts"]), "cm": r["value"]} for r in fs if r["measure"] == "cervix_cm" and r["value"] is not None],
        "station": [{"ts": iso(r["ts"]), "value": r["value"]} for r in fs if r["measure"] == "station" and r["value"] is not None],
        "qbl": [{"ts": iso(r["ts"]), "ml": r["value"]} for r in fs if r["measure"] == "qbl_ml" and r["value"] is not None],
        "delivery_ts": iso(d.get("delivery_ts")), "labor_start_ts": iso(d.get("labor_start_ts")),
        "induction_start_ts": iso(d.get("induction_start_ts")), "rom_ts": iso(d.get("rom_ts")),
        "epidural_ts": iso(d.get("epidural_ts")), "cesarean_decision_ts": iso(d.get("cesarean_decision_ts")),
        "incision_ts": iso(d.get("incision_ts")), "method": d.get("method"), "baby_csn": d.get("baby_csn"),
        "fhr": [{"ts": iso(r["ts"]), "category": int(r["value"])} for r in fs
                if r["measure"] == "fhr_category" and r["value"] is not None],
        "mvu": [{"ts": iso(r["ts"]), "value": r["value"]} for r in fs if r["measure"] == "mvu" and r["value"] is not None],
        # The postpartum hemorrhage line the QBL lane draws: SIG-PPH's cumulative threshold (reVITALize, ACOG PB 183)
        "qbl_threshold_ml": _pph_threshold(),
        "calendar_days": calendar_days or [],
        "calendar_days_note": ("Under the 2026 rules these days sit inside the global package; the 2027 codes are shown "
                               "for comparison.") if calendar_days and ts(d.get("delivery_ts")) and
        ts(d["delivery_ts"]).year < 2027 else None,
    }
