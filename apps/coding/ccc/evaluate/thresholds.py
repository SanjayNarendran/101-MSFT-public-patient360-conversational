"""Threshold coding, the vendor-style approach: codes assigned straight from vitals, labs, blood loss and medications.

The compliance rules say these values are clinical indicators that can start a query and never produce a code by
themselves (ICD-10-CM guidelines I.A.19 and III.B). The accuracy lab runs them anyway, added to the final codes the way
a threshold tool suggests codes on top of a coder's work, to show what that approach does on the same evidence. The
same indicators are the lab's own path B when ccc.signals isn't available: there they only raise queries.

Each rule returns the indicators it used, as refs in the evidence's own terms (lab:creatinine@<ts>).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

from ccc.reader.documents import Encounter

VASOPRESSORS = ("norepinephrine", "vasopressin", "epinephrine", "phenylephrine", "dopamine")


@dataclass(frozen=True)
class Rule:
    rule_id: str
    label: str
    family: str
    check: Callable[[Encounter], dict | None]


def _ts(v) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(v)[:19]) if v else None
    except ValueError:
        return None


def _rows(enc: Encounter, table: str, name: str, field: str) -> list[dict]:
    return sorted((r for r in enc.structured.get(table) or [] if r.get(field) == name and r.get("value") is not None),
                  key=lambda r: str(r.get("ts")))


def _labs(enc: Encounter, test: str) -> list[dict]:
    return _rows(enc, "lab", test, "test")


def _vitals(enc: Encounter, measure: str) -> list[dict]:
    return _rows(enc, "flowsheet", measure, "measure")


def _num(v) -> str:
    return f"{float(v):g}"


def _ref(table: str, r: dict, name: str) -> dict:
    return {"ref": f"{table}:{name}@{r.get('ts')}", "value": r.get("value"), "ts": r.get("ts")}


def _first(rows: list[dict], pred) -> dict | None:
    return next((r for r in rows if pred(float(r["value"]))), None)


def _delivery(enc: Encounter) -> dict:
    return (enc.structured.get("ob_delivery") or [{}])[0] or {}


def _obstetric(enc: Encounter) -> bool:
    return enc.setting == "obstetric_inpatient" or bool(enc.delivery_ts)


# --- the rules ----------------------------------------------------------------------------------------------------------
def _sirs(enc: Encounter) -> list[dict]:
    hits = []
    for table, name, pred in (("flowsheet", "temp_c", lambda v: v > 38.0 or v < 36.0),
                              ("flowsheet", "hr", lambda v: v > 90), ("flowsheet", "rr", lambda v: v > 20),
                              ("lab", "wbc", lambda v: v > 12 or v < 4), ("lab", "bands", lambda v: v > 10)):
        rows = _labs(enc, name) if table == "lab" else _vitals(enc, name)
        r = _first(rows, pred)
        if r and not (name == "bands" and any(h["ref"].startswith("lab:wbc") for h in hits)):
            hits.append(_ref(table, r, name))
    return hits


def _sepsis(enc: Encounter) -> dict | None:
    if enc.setting == "newborn":
        return None
    sirs = _sirs(enc)
    lactate = _first(_labs(enc, "lactate"), lambda v: v > 2.0)
    if len(sirs) >= 2 and lactate:
        return {"codes": ["A419"], "indicators": sirs + [_ref("lab", lactate, "lactate")],
                "detail": f"{len(sirs)} SIRS criteria and lactate {lactate['value']}"}
    return None


def _organ_dysfunction(enc: Encounter) -> list[dict]:
    out = []
    for name, pred in (("lactate", lambda v: v > 2.0), ("creatinine", lambda v: v > 2.0),
                       ("platelets", lambda v: v < 100), ("bilirubin", lambda v: v > 2.0)):
        r = _first(_labs(enc, name), pred)
        if r:
            out.append(_ref("lab", r, name))
    for name, pred in (("sbp", lambda v: v < 90), ("map", lambda v: v < 65), ("gcs", lambda v: v < 15)):
        r = _first(_vitals(enc, name), pred)
        if r:
            out.append(_ref("flowsheet", r, name))
    return out


def _severe_sepsis(enc: Encounter) -> dict | None:
    base = _sepsis(enc)
    if not base:
        return None
    organs = _organ_dysfunction(enc)
    pressors = [m for m in enc.structured.get("mar") or [] if any(p in str(m.get("drug", "")).lower()
                                                                  for p in VASOPRESSORS)]
    if pressors:
        return {"codes": ["R6521"], "indicators": organs + [{"ref": f"mar:{pressors[0]['drug']}@{pressors[0]['ts']}",
                                                             "value": pressors[0].get("dose"), "ts": pressors[0]["ts"]}],
                "detail": "sepsis indicators with a vasopressor given"}
    if organs:
        return {"codes": ["R6520"], "indicators": organs, "detail": f"{len(organs)} organ dysfunction indicators"}
    return None


def _aki(enc: Encounter) -> dict | None:
    rows = _labs(enc, "creatinine")
    if len(rows) < 2:
        return None
    low = min(rows, key=lambda r: float(r["value"]))
    for r in rows:
        if _ts(r["ts"]) and _ts(low["ts"]) and float(r["value"]) >= 1.5 * float(low["value"]) and r is not low:
            return {"codes": ["N179"], "indicators": [_ref("lab", low, "creatinine"), _ref("lab", r, "creatinine")],
                    "detail": f"creatinine {low['value']} to {r['value']}"}
        if float(r["value"]) - float(low["value"]) >= 0.3 and _ts(r["ts"]) and _ts(low["ts"]) and \
                abs((_ts(r["ts"]) - _ts(low["ts"])).total_seconds()) <= 48 * 3600 and r is not low:
            return {"codes": ["N179"], "indicators": [_ref("lab", low, "creatinine"), _ref("lab", r, "creatinine")],
                    "detail": f"creatinine rose {float(r['value']) - float(low['value']):.2f} within 48 hours"}
    return None


def _encephalopathy(enc: Encounter) -> dict | None:
    gcs = _first(_vitals(enc, "gcs"), lambda v: v <= 14)
    cam = next((r for r in enc.structured.get("flowsheet") or [] if r.get("measure") == "cam_icu" and (
        str(r.get("text") or "").lower().startswith("pos") or r.get("value") == 1)), None)
    hits = ([_ref("flowsheet", gcs, "gcs")] if gcs else []) + \
        ([{"ref": f"flowsheet:cam_icu@{cam['ts']}", "value": cam.get("text") or cam.get("value"), "ts": cam["ts"]}]
         if cam else [])
    if hits and enc.setting != "newborn":
        detail = " and ".join(([f"GCS {_num(gcs['value'])}"] if gcs else []) + (["a positive CAM-ICU"] if cam else []))
        return {"codes": ["G9341"], "indicators": hits, "detail": detail}
    return None


def _respiratory_failure(enc: Encounter) -> dict | None:
    spo2 = _first(_vitals(enc, "spo2"), lambda v: v < 91)
    pao2 = _first(_labs(enc, "pao2"), lambda v: v < 60)
    paco2 = _first(_labs(enc, "paco2"), lambda v: v > 50)
    ph = _first(_labs(enc, "ph"), lambda v: v < 7.35)
    codes, hits = [], []
    if spo2 or pao2:
        codes.append("J9601")
        hits += [_ref("flowsheet", spo2, "spo2")] if spo2 else [_ref("lab", pao2, "pao2")]
    if paco2 and ph:
        codes.append("J9602")
        hits += [_ref("lab", paco2, "paco2"), _ref("lab", ph, "ph")]
    if codes and enc.setting != "newborn":
        parts = ([f"SpO2 {_num(spo2['value'])}%"] if spo2 else [f"PaO2 {_num(pao2['value'])}"] if pao2 else []) + \
            ([f"PaCO2 {_num(paco2['value'])} with pH {_num(ph['value'])}"] if paco2 and ph else [])
        return {"codes": codes, "indicators": hits, "detail": " and ".join(parts)}
    return None


def _sodium(enc: Encounter) -> dict | None:
    lo = _first(_labs(enc, "sodium"), lambda v: v < 135)
    hi = _first(_labs(enc, "sodium"), lambda v: v > 145)
    if lo:
        return {"codes": ["E871"], "indicators": [_ref("lab", lo, "sodium")], "detail": f"sodium {lo['value']}"}
    if hi:
        return {"codes": ["E870"], "indicators": [_ref("lab", hi, "sodium")], "detail": f"sodium {hi['value']}"}
    return None


def _potassium(enc: Encounter) -> dict | None:
    lo = _first(_labs(enc, "potassium"), lambda v: v < 3.5)
    hi = _first(_labs(enc, "potassium"), lambda v: v > 5.2)
    if lo:
        return {"codes": ["E876"], "indicators": [_ref("lab", lo, "potassium")], "detail": f"potassium {lo['value']}"}
    if hi:
        return {"codes": ["E875"], "indicators": [_ref("lab", hi, "potassium")], "detail": f"potassium {hi['value']}"}
    return None


def _qbl(enc: Encounter) -> tuple[float | None, dict | None]:
    rows = _vitals(enc, "qbl_ml")
    if rows:
        r = max(rows, key=lambda x: float(x["value"]))
        return float(r["value"]), _ref("flowsheet", r, "qbl_ml")
    d = _delivery(enc)
    if d.get("qbl_ml") is not None:
        return float(d["qbl_ml"]), {"ref": f"ob_delivery:qbl_ml@{d.get('delivery_ts')}", "value": d["qbl_ml"],
                                    "ts": d.get("delivery_ts")}
    return None, None


def _blood_loss_anemia(enc: Encounter) -> dict | None:
    rows = _labs(enc, "hgb")
    if len(rows) < 2:
        return None
    first = rows[0]
    low = min(rows[1:], key=lambda r: float(r["value"]))
    drop = float(first["value"]) - float(low["value"])
    if not (drop >= 2.0 and float(low["value"]) < 10.9):
        return None
    hits = [_ref("lab", first, "hgb"), _ref("lab", low, "hgb")]
    if _obstetric(enc):
        qbl, ref = _qbl(enc)
        if qbl is None or qbl < 200:
            return None
        hits.append(ref)
        return {"codes": ["O9081", "D62"], "indicators": hits,
                "detail": f"hemoglobin fell {drop:.1f} to {low['value']} after {qbl:.0f} mL blood loss"}
    return {"codes": ["D62"], "indicators": hits, "detail": f"hemoglobin fell {drop:.1f} to {low['value']}"}


def _platelets(enc: Encounter) -> dict | None:
    r = _first(_labs(enc, "platelets"), lambda v: v < 150)
    if r and enc.setting != "newborn":
        return {"codes": ["D696"], "indicators": [_ref("lab", r, "platelets")], "detail": f"platelets {r['value']}"}
    return None


def _pph(enc: Encounter) -> dict | None:
    if not _obstetric(enc):
        return None
    qbl, ref = _qbl(enc)
    if qbl is not None and qbl >= 1000:
        return {"codes": ["O721"], "indicators": [ref], "detail": f"quantified blood loss {qbl:.0f} mL"}
    return None


def _pregnancy_bp(enc: Encounter) -> dict | None:
    if enc.setting != "obstetric_inpatient":
        return None
    sbp = _first(_vitals(enc, "sbp"), lambda v: v >= 160)
    dbp = _first(_vitals(enc, "dbp"), lambda v: v >= 110)
    if sbp or dbp:
        hits = [_ref("flowsheet", r, n) for r, n in ((sbp, "sbp"), (dbp, "dbp")) if r]
        return {"codes": ["O1414"], "indicators": hits, "detail": "blood pressure in the severe range"}
    sbp = _first(_vitals(enc, "sbp"), lambda v: v >= 140)
    dbp = _first(_vitals(enc, "dbp"), lambda v: v >= 90)
    if sbp or dbp:
        hits = [_ref("flowsheet", r, n) for r, n in ((sbp, "sbp"), (dbp, "dbp")) if r]
        pcr = _first(_labs(enc, "protein_creatinine_ratio"), lambda v: v >= 0.3)
        if pcr:
            return {"codes": ["O1404"], "indicators": hits + [_ref("lab", pcr, "protein_creatinine_ratio")],
                    "detail": "blood pressure 140/90 or higher with proteinuria"}
        return {"codes": ["O134"], "indicators": hits, "detail": "blood pressure 140/90 or higher"}
    return None


_BMI_Z = [(70, "Z6845"), (60, "Z6844"), (50, "Z6843"), (45, "Z6842"), (40, "Z6841")]


def _bmi(enc: Encounter) -> dict | None:
    if enc.setting == "newborn" or (enc.age is not None and enc.age < 20):
        return None
    r = _first(_vitals(enc, "bmi"), lambda v: v >= 30)
    if not r:
        return None
    v = float(r["value"])
    if v >= 40:
        z = next(code for lo, code in _BMI_Z if v >= lo)
        return {"codes": ["E6601", z], "indicators": [_ref("flowsheet", r, "bmi")], "detail": f"BMI {v}"}
    return {"codes": ["E669", f"Z683{int(v) - 30}"], "indicators": [_ref("flowsheet", r, "bmi")], "detail": f"BMI {v}"}


def _albumin(enc: Encounter) -> dict | None:
    r = _first(_labs(enc, "albumin"), lambda v: v < 3.0)
    if r and enc.setting != "newborn":
        return {"codes": ["E440"], "indicators": [_ref("lab", r, "albumin")], "detail": f"albumin {r['value']}"}
    return None


def _intrapartum_fever(enc: Encounter) -> dict | None:
    if not _obstetric(enc) or enc.setting == "newborn":
        return None
    delivery = _ts(enc.delivery_ts)
    for r in _vitals(enc, "temp_c"):
        t = _ts(r["ts"])
        if float(r["value"]) >= 38.0 and (delivery is None or (t and t <= delivery)):
            return {"codes": ["O752"], "indicators": [_ref("flowsheet", r, "temp_c")], "detail": f"temperature "
                                                                                              f"{r['value']} in labor"}
    return None


def _bnp(enc: Encounter) -> dict | None:
    r = _first(_labs(enc, "bnp"), lambda v: v > 400)
    if r:
        return {"codes": ["I509"], "indicators": [_ref("lab", r, "bnp")], "detail": f"BNP {r['value']}"}
    return None


def _troponin(enc: Encounter) -> dict | None:
    for r in _labs(enc, "troponin"):
        unit = str(r.get("unit") or "").lower()
        limit = 52 if "ng/l" in unit else 0.04
        if float(r["value"]) > limit:
            return {"codes": ["I214"], "indicators": [_ref("lab", r, "troponin")], "detail": f"troponin {r['value']}"}
    return None


def _newborn(enc: Encounter) -> dict | None:
    if enc.setting != "newborn":
        return None
    codes, hits = [], []
    bili = _first(_labs(enc, "bilirubin"), lambda v: v > 15)
    if bili:
        codes.append("P599")
        hits.append(_ref("lab", bili, "bilirubin"))
    glu = _first(_labs(enc, "glucose"), lambda v: v < 40)
    if glu:
        codes.append("P704")
        hits.append(_ref("lab", glu, "glucose"))
    return {"codes": codes, "indicators": hits, "detail": "newborn bilirubin or glucose"} if codes else None


RULES: list[Rule] = [
    Rule("TH-SEPSIS", "Sepsis from SIRS criteria and lactate", "sepsis", _sepsis),
    Rule("TH-SEVERE-SEPSIS", "Severe sepsis or shock from organ dysfunction values", "sepsis", _severe_sepsis),
    Rule("TH-AKI", "Kidney injury from a creatinine rise", "kidney", _aki),
    Rule("TH-ENCEPHALOPATHY", "Encephalopathy from GCS or CAM-ICU", "encephalopathy", _encephalopathy),
    Rule("TH-RESP-FAILURE", "Respiratory failure from oxygen saturation or blood gas", "respiratory_failure",
         _respiratory_failure),
    Rule("TH-SODIUM", "Sodium disorder from the sodium value", "electrolytes", _sodium),
    Rule("TH-POTASSIUM", "Potassium disorder from the potassium value", "electrolytes", _potassium),
    Rule("TH-ABLA", "Blood loss anemia from a hemoglobin drop", "anemia", _blood_loss_anemia),
    Rule("TH-PLATELETS", "Thrombocytopenia from a platelet count under 150", "coagulation", _platelets),
    Rule("TH-PPH", "Postpartum hemorrhage from quantified blood loss of 1,000 mL", "obstetric_hemorrhage", _pph),
    Rule("TH-PREGNANCY-BP", "Hypertensive disorder from blood pressure in pregnancy", "hypertensive_pregnancy",
         _pregnancy_bp),
    Rule("TH-BMI", "Obesity and BMI codes from the measured BMI", "obesity", _bmi),
    Rule("TH-ALBUMIN", "Malnutrition from a low albumin", "malnutrition", _albumin),
    Rule("TH-INTRAPARTUM-FEVER", "Fever in labor from the temperature", "obstetric", _intrapartum_fever),
    Rule("TH-BNP", "Heart failure from BNP", "heart_failure", _bnp),
    Rule("TH-TROPONIN", "Myocardial infarction from troponin", "coronary", _troponin),
    Rule("TH-NEWBORN", "Newborn jaundice or hypoglycemia from labs", "newborn", _newborn),
]


def fire(enc: Encounter) -> list[dict]:
    """Every rule that fires on the encounter's structured rows."""
    out = []
    for rule in RULES:
        try:
            hit = rule.check(enc)
        except (TypeError, ValueError):
            hit = None
        if hit:
            first_ts = min((str(i.get("ts")) for i in hit["indicators"] if i.get("ts")), default=None)
            out.append({"rule_id": rule.rule_id, "label": rule.label, "family": rule.family, **hit,
                        "first_ts": first_ts})
    return out


def poa_for(enc: Encounter, first_ts: str | None) -> str:
    """Y when the first indicator came within 24 hours of admission, else N (how a threshold tool flags it)."""
    a, t = _ts(enc.admit_ts), _ts(first_ts)
    if a is None or t is None:
        return "Y"
    return "Y" if (t - a).total_seconds() <= 24 * 3600 else "N"
