"""The engines' rules on small inputs, without the database (owner E1): sentence assertions, note sections, medical
decision making, and signals from rows (Sepsis-2 against Sepsis-3, KDIGO)."""
from __future__ import annotations

import datetime as dt

import pytest

from ccc import evidence, paths, signals
from ccc.codebuilder import profee, text


def mention(s: str, word: str) -> str:
    sent = next(x for x in text.sentences(s) if word in x.text)
    i = sent.text.index(word)
    return text.assertion(sent, i, i + len(word))


@pytest.mark.parametrize("s, word, want", [
    ("ASSESSMENT\nAcute metabolic encephalopathy due to sepsis.\n", "encephalopathy", "present"),
    ("ASSESSMENT\nNo evidence of pneumonia on the film.\n", "pneumonia", "absent"),
    ("IMPRESSION\nSuspected community-acquired pneumonia.\n", "pneumonia", "possible"),
    ("ASSESSMENT\nPneumonia, ruled out.\n", "Pneumonia", "absent"),
    ("HPI\nHistory of nicotine dependence, quit in 2010.\n", "nicotine dependence", "historical"),
    ("ASSESSMENT\nNo fever, but acute kidney injury persists.\n", "acute kidney injury", "present"),
    ("FAMILY HISTORY\nMother with type 2 diabetes.\n", "diabetes", "family"),
])
def test_assertions(s, word, want):
    assert mention(s, word) == want


def test_inline_diagnosis_labels_open_a_diagnostic_section():
    note = "ED PROVIDER NOTE\n27F with dysuria and fever.\nMDM: Acute illness.\nDx: Acute pyelonephritis.\n"
    secs = {name for _, _, name in text.sections(note)}
    assert "diagnoses" in secs
    sent = next(x for x in text.sentences(note) if "pyelonephritis" in x.text)
    assert sent.section in text.DIAGNOSTIC


def test_emergency_level_from_decision_making():
    note = (paths.CASES / "c2-emergency" / "notes").glob("*ed*")
    t = next(note).read_text(encoding="utf-8")
    m = profee.mdm(t, "emergency")
    assert (m["result"], profee.level_code(m["result"], "emergency")) == ("moderate", "99284")
    assert m["risk"]["level"] == "high" and m["data"]["level"] == "moderate"


def test_discharge_day_code_follows_documented_time():
    assert profee.discharge_time("Time spent on discharge: more than 30 minutes.")["code"] == "99239"
    assert profee.discharge_time("Discharge time 25 minutes.")["code"] == "99238"
    assert profee.discharge_time("Discharged home with her mother.")["code"] == "99238"


def _rows(admit: dt.datetime, vitals: dict, labs: dict, prior: dict | None = None) -> dict:
    t = admit + dt.timedelta(minutes=10)
    return {"encounter": {"csn": "T1", "setting": "inpatient", "admit_ts": admit, "discharge_ts": admit + dt.timedelta(days=3),
                          "age": 60, "sex": "F"},
            "flowsheet": [{"csn": "T1", "ts": t, "measure": m, "value": v} for m, v in vitals.items()],
            "lab": [{"csn": "T1", "ts": t + dt.timedelta(minutes=30), "test": k, "value": v} for k, v in labs.items()],
            "prior_lab": [{"csn": "T0", "ts": admit - dt.timedelta(days=90), "test": k, "value": v}
                          for k, v in (prior or {}).items()],
            "mar": [{"csn": "T1", "ts": t + dt.timedelta(hours=1), "drug": "ceftriaxone", "dose": "2", "unit": "g",
                     "route": "IV", "order_reason": "pyelonephritis"}],
            "orders": [], "notes": []}


def test_sirs_without_organ_dysfunction_is_sepsis2_only():
    ev = _rows(dt.datetime(2026, 10, 14, 16, 20), {"temp_c": 38.6, "hr": 112, "rr": 18, "map": 92, "gcs": 15},
               {"wbc": 14.2, "creatinine": 0.9, "platelets": 212, "bilirubin": 0.6}, prior={"creatinine": 0.8})
    sig = {s["rule_id"]: s for s in signals.evaluate_all(evidence.from_rows(ev))}
    assert sig["SIG-SIRS"]["met"] and sig["SIG-SIRS"]["criteria"]["met"] == 3
    assert not sig.get("SIG-SOFA", {}).get("met")


def test_kdigo_stage_from_baseline_creatinine():
    ev = _rows(dt.datetime(2026, 11, 23, 14, 0), {"temp_c": 37.0, "hr": 80}, {"creatinine": 2.14},
               prior={"creatinine": 0.92})
    sig = {s["rule_id"]: s for s in signals.evaluate_all(evidence.from_rows(ev))}
    assert sig["SIG-KDIGO"]["met"] and "stage 2" in sig["SIG-KDIGO"]["label"]


# --- domain review: clinical criteria ---------------------------------------------------------------------------------
def _ev(setting="inpatient", **rows):
    base = {"encounter": {"csn": "R1", "setting": setting, "admit_ts": "2026-11-02T08:00:00",
                          "discharge_ts": "2026-11-06T12:00:00", "age": 60, "sex": "F"},
            "flowsheet": [], "lab": [], "mar": [], "orders": [], "notes": []}
    base.update(rows)
    return evidence.from_rows(base)


def _lab(test, ts, value, text=None):
    return {"csn": "R1", "ts": ts, "test": test, "value": value, "text": text}


def test_kdigo_needs_a_rise_not_a_fall():
    from ccc.signals import engine as se

    falling = _ev(lab=[_lab("creatinine", "2026-11-02T09:00:00", 2.1), _lab("creatinine", "2026-11-04T09:00:00", 1.0)])
    assert se.kdigo(falling) is None
    rising = _ev(lab=[_lab("creatinine", "2026-11-02T09:00:00", 1.0), _lab("creatinine", "2026-11-03T09:00:00", 1.6)])
    assert se.kdigo(rising)["criteria"]["stage"] == 1


def test_sofa_respiratory_support_and_pressor_dose():
    from ccc.signals import engine as se

    labs = [_lab("pao2", "2026-11-02T09:00:00", 60)]
    fs = [{"csn": "R1", "ts": "2026-11-02T08:30:00", "measure": "fio2", "value": 40}]
    s = se.sofa(_ev(lab=labs, flowsheet=fs))  # P/F 150 without support: 2 points at most
    assert s["systems"]["respiratory"]["points"] == 2
    fs2 = fs + [{"csn": "R1", "ts": "2026-11-02T08:30:00", "measure": "o2_device", "text": "BiPAP"}]
    assert se.sofa(_ev(lab=labs, flowsheet=fs2))["systems"]["respiratory"]["points"] == 3
    mar = [{"csn": "R1", "ts": "2026-11-02T10:00:00", "drug": "norepinephrine", "dose": "0.2", "unit": "mcg/kg/min",
            "route": "IV continuous"}]
    assert se.sofa(_ev(mar=mar))["systems"]["cardiovascular"]["points"] == 4
    mar[0]["dose"] = "0.05"
    assert se.sofa(_ev(mar=mar))["systems"]["cardiovascular"]["points"] == 3


def test_hellp_needs_hemolysis_and_twice_the_upper_limit():
    from ccc.signals import engine as se

    bp = [{"csn": "R1", "ts": "2026-11-02T09:00:00", "measure": m, "value": v} for m, v in (("sbp", 158), ("dbp", 104))]
    labs = [_lab("platelets", "2026-11-02T10:00:00", 88), _lab("ast", "2026-11-02T10:00:00", 95)]
    ev = _ev(setting="obstetric_inpatient", flowsheet=bp, lab=labs)
    assert se.hellp(ev)["met"] is False  # no hemolysis
    ev = _ev(setting="obstetric_inpatient", flowsheet=bp, lab=labs + [_lab("ldh", "2026-11-02T10:00:00", 720)])
    assert se.hellp(ev)["met"] is True
    labs2 = [_lab("platelets", "2026-11-02T10:00:00", 88), _lab("ast", "2026-11-02T10:00:00", 95, "ref 10-50"),
             _lab("ldh", "2026-11-02T10:00:00", 720)]
    assert se.hellp(_ev(setting="obstetric_inpatient", flowsheet=bp, lab=labs2))["met"] is False  # 95 < 2 x 50


def test_fever_of_39_alone_is_suspected_intraamniotic_infection():
    from ccc.signals import engine as se

    d = {"csn": "R1", "delivery_ts": "2026-11-03T06:00:00"}
    fs = [{"csn": "R1", "ts": "2026-11-03T02:00:00", "measure": "temp_c", "value": 39.1}]
    s = se.chorio(_ev(setting="obstetric_inpatient", flowsheet=fs, ob_delivery=d))
    assert s["kind"] == "indicator" and "suspected" in s["label"]
    fs = [{"csn": "R1", "ts": "2026-11-03T02:00:00", "measure": "temp_c", "value": 38.3}]
    assert se.chorio(_ev(setting="obstetric_inpatient", flowsheet=fs, ob_delivery=d))["kind"] == "isolated_fever"


def test_arrest_of_dilation_needs_ruptured_membranes_and_oxytocin():
    from ccc.signals import engine as se

    cx = [{"csn": "R1", "ts": f"2026-11-03T0{h}:00:00", "measure": "cervix_cm", "value": 6} for h in (1, 8)]
    d = {"csn": "R1", "delivery_ts": "2026-11-03T10:00:00"}
    assert se.arrest_dilation(_ev(setting="obstetric_inpatient", flowsheet=cx, ob_delivery=d)) is None  # intact
    d["rom_ts"] = "2026-11-03T01:30:00"
    assert se.arrest_dilation(_ev(setting="obstetric_inpatient", flowsheet=cx, ob_delivery=d)) is None  # no oxytocin
    mar = [{"csn": "R1", "ts": "2026-11-03T01:00:00", "drug": "oxytocin", "dose": "4", "route": "IV continuous"}]
    s = se.arrest_dilation(_ev(setting="obstetric_inpatient", flowsheet=cx, ob_delivery=d, mar=mar))
    assert s and s["criteria"]["hours"] >= 6
