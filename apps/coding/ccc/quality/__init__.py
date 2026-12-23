"""Quality and cross-record engines: eCQMs PC-02 and PC-07, a documented subset of AHRQ PSI 90, Elixhauser and CMS-HCC
V28, the birth certificate worksheet against the chart, the newborn's record against the mother's, and the problem
list against documented chronic conditions.

    pc02(ev, dx, px)              PC-02 Cesarean Birth: NTSV denominator from parity, gestational age, plurality and
                                  presentation, as recorded and as the evidence says
    pc07(ev, dx, px, year)        PC-07 Severe Obstetric Complications: CDC SMM codes not present on admission, or
                                  death; 07a and 07b. In v5 (2027) a missing POA counts as not present.
    pc08(signals)                 timely treatment of severe hypertension (optional Joint Commission measure)
    psi(ev, dx, px, grouping)     PSI 03, 06, 09, 11, 12, 13 (the subset this build evaluates, named in the result)
    elixhauser(dx, date)          comorbidities that count (present on admission)
    hcc(dx, date)                 CMS-HCC V28 categories after hierarchies, with relative factors
    birth_certificate(ev, ...)    worksheet items against the chart
    problem_list(ev, spans)       chronic conditions a provider documents that the problem list lacks
    seed(con)                     the quality rules and their versions in the registry
"""
from __future__ import annotations

import datetime as dt
import re

from ccc import db, refdata

VERSIONS = [
    {"version_id": "ECQM-2026", "family": "ecqm", "label": "Hospital eCQMs, 2026 reporting period",
     "valid_from": "2026-01-01", "valid_to": "2027-01-01", "published_on": "2025-05-01",
     "source_url": "https://ecqi.healthit.gov/eh-cah", "notes": "CMS334v7 (PC-02) and CMS1028v4 (PC-07), eCQI Resource "
                                                                 "Center, 2026 performance period."},
    {"version_id": "ECQM-2027", "family": "ecqm", "label": "Hospital eCQMs, 2027 reporting period",
     "valid_from": "2027-01-01", "valid_to": "2028-01-01", "published_on": "2026-05-01",
     "source_url": "https://ecqi.healthit.gov/ecqm/hosp-inpt/2027/cms1028v5",
     "notes": "CMS334v8 (PC-02) and CMS1028v5 (PC-07), 2027 performance period."},
    {"version_id": "NCHS-WORKSHEET", "family": "vital_records", "label": "NCHS facility worksheet, 2003 revision",
     "valid_from": "2003-01-01", "source_url": "https://www.cdc.gov/nchs/nvss/facility-worksheets-guide.htm",
     "notes": "Guide to Completing the Facility Worksheets for the Certificate of Live Birth and Report of Fetal Death "
              "(2003 revision). NC G.S. 130A-101 asks for filing within 10 days of birth."},
    {"version_id": "HOUSE-2026", "family": "house_rule", "label": "House rules 2026", "valid_from": "2026-01-01",
     "notes": "This health system's own rules, approved by its coding policy committee (Simulated)."},
    {"version_id": "AHRQ-QI-V2026", "family": "ahrq_qi", "label": "AHRQ QI v2026", "valid_from": "2025-10-01",
     "valid_to": "2026-10-01", "source_url": "https://qualityindicators.ahrq.gov/measures/psi_resources",
     "notes": "AHRQ Patient Safety Indicators technical specifications; this build evaluates a documented subset."},
    {"version_id": "AHRQ-QI-V2027", "family": "ahrq_qi", "label": "AHRQ QI v2027", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "source_url": "https://qualityindicators.ahrq.gov/measures/psi_resources",
     "notes": "AHRQ Patient Safety Indicators technical specifications for FY2027 discharges."},
]

RETIRED = ["ECQM-PC07-V5"]  # CMS1028v5 is now a version of ECQM-PC07 on the 2027 clock
RETIRED_VERSIONS = [("ECQM-PC02", "CMS334v7")]  # replaced by the CMS334v7.1 specification
NULLIPAROUS_RULE = ("Last gravidity before delivery 1, or parity 0, or no previous term and preterm births; any one is "
                    "enough")

RULES = [
    {"rule_id": "ECQM-PC02", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "PC-02 Cesarean Birth: nulliparous, term, singleton, vertex", "version": "CMS334v7.1",
     "version_id": "ECQM-2026", "citation": "eCQI Resource Center, CMS334v7.1, 2026 performance period",
     "body": {"denominator": {"nulliparous": "the last gravida is 1, or the last parity is 0, or the last term and "
                                             "preterm births are both 0, each from results recorded 42 weeks or less "
                                             "before delivery", "ga_weeks_at_least": 37,
                              "singleton": "a Delivery of Singleton diagnosis"},
              "denominator_exclusions": ["abnormal presentation (assessment before delivery or diagnosis)",
                                         "genital herpes", "placenta previa", "vasa previa",
                                         "placenta accreta spectrum"],
              "numerator": "cesarean birth during the hospitalization",
              "spec": "CMS334v7.1, 'Singleton Delivery Encounters At 37 Plus Weeks Gravida 1 Parity 0, No Previous "
                      "Births'"}},
    {"rule_id": "ECQM-PC02", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "PC-02 Cesarean Birth: nulliparous, term, singleton, vertex", "version": "CMS334v8.1",
     "version_id": "ECQM-2027",
     "citation": "eCQI Resource Center, CMS334v8.1 (PC-02 Cesarean Birth), 2027 performance period, with the "
                 "September 2026 addendum",
     "body": {"denominator": "as CMS334v7.1", "denominator_exclusions": "as CMS334v7.1, whatever the mode of delivery "
                                                                        "(the addendum restored the 2026 approach)",
              "numerator": "cesarean birth during the hospitalization"}},
    {"rule_id": "ECQM-PC07", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "PC-07 Severe Obstetric Complications", "version": "CMS1028v4", "version_id": "ECQM-2026",
     "citation": "eCQI Resource Center, CMS1028v4 (PC-07 Severe Obstetric Complications), 2026 performance period",
     "body": {"denominator": "inpatient deliveries at 20 weeks or more",
              "numerator_a": "a CDC severe maternal morbidity diagnosis with POA N or U, an SMM procedure (blood "
                             "transfusion included), or death", "numerator_b": "the same without transfusion",
              "poa": "POAIsNoOrUTD: N or U only; a diagnosis with no POA indicator doesn't qualify, and W sits "
                     "with Y",
              "numerator_exclusions": "blood transfusion or hysterectomy with placenta increta or percreta and no "
                                      "other severe obstetric complication"}},
    {"rule_id": "ECQM-PC07", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "PC-07 Severe Obstetric Complications", "version": "CMS1028v5.1", "version_id": "ECQM-2027",
     "citation": "eCQI Resource Center, CMS1028v5.1 (PC-07 Severe Obstetric Complications), 2027 performance "
                 "period, with the September 2026 addendum",
     "body": {"poa": "POAIsNoOrUTD: N, U or no POA indicator; W sits with Y",
              "numerator_exclusions": "blood transfusion or hysterectomy with placenta increta, percreta or accreta "
                                      "and no other severe obstetric complication"}},
    {"rule_id": "AHRQ-ELIXHAUSER", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "AHRQ Elixhauser comorbidity flags, used to risk-adjust quality indicators", "version": "v2026.1",
     "version_id": "elixhauser-v2026.1",
     "citation": "AHRQ HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM, v2026.1 (discharges from 1 October "
                 "2025)",
     "body": {"source": "CMR reference file", "poa": "Some comorbidities count only when present on admission."}},
    {"rule_id": "AHRQ-ELIXHAUSER", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "AHRQ Elixhauser comorbidity flags, used to risk-adjust quality indicators", "version": "v2027.1",
     "version_id": "elixhauser-v2027.1",
     "citation": "AHRQ HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM, v2027.1 (discharges from 1 October "
                 "2026)",
     "body": {"source": "CMR reference file", "poa": "Some comorbidities count only when present on admission."}},
    {"rule_id": "VITAL-NC-WORKSHEET", "kind": "quality", "module": "crossrecord", "owner": "Birth registrar",
     "title": "The birth certificate worksheet must match the chart", "version": "2003-revision",
     "version_id": "NCHS-WORKSHEET",
     "citation": "NCHS Guide to Completing the Facility Worksheets for the Certificate of Live Birth (2003 revision); "
                 "North Carolina vital records law, N.C. Gen. Stat. 130A-101 (the birth certificate is filed within "
                 "10 days)",
     "body": {"items": ["maternal_transfusion", "third_or_fourth_degree_laceration", "gestational_hypertension",
                        "final_route", "trial_of_labor_attempted", "induction", "antibiotics_during_labor",
                        "epidural_or_spinal", "previous_live_births_now_living", "principal_source_of_payment"],
              "due_days_after_birth": 10}},
    {"rule_id": "XREC-PROBLEM-LIST", "kind": "quality", "module": "crossrecord", "owner": "Clinical informatics",
     "title": "The problem list carries chronic conditions documented by any treating provider", "version": "2026",
     "version_id": "HOUSE-2026", "citation": "Coding command center house rule (Simulated)",
     "body": {"chronic": ["diabetes", "hypertension", "hyperlipidemia", "chronic kidney disease", "asthma",
                          "heart failure", "nicotine dependence"],
              "add_after": "the patient's clinician confirms the problem"}},
    {"rule_id": "HCC-V28", "kind": "quality", "module": "hcc", "owner": "Risk adjustment",
     "title": "CMS-HCC V28 categories and hierarchies", "version": "PY2027", "version_id": "hcc-v28-py2027",
     "citation": "CMS-HCC model V28, payment year 2027 initial mappings and relative factors",
     "body": {"model": "V28", "segment": "community, non-dual, aged",
              "compliance": "shown only in the compliance view; queries never mention it"}},
    {"rule_id": "PSI-90-SUBSET", "kind": "quality", "module": "quality", "owner": "Quality",
     "title": "PSI 90 components this build evaluates (03, 06, 09, 11, 12, 13)", "version": "v2027",
     "version_id": "AHRQ-QI-V2027",
     "citation": "AHRQ Patient Safety Indicators v2027 technical specifications (PSI 03, 06, 09, 11, 12, 13)",
     "body": {"components": {"PSI03": "pressure injury stage 3, 4 or unstageable not present on admission",
                             "PSI06": "iatrogenic pneumothorax not present on admission",
                             "PSI09": "perioperative hemorrhage or hematoma with a procedure to treat it",
                             "PSI11": "postoperative respiratory failure after elective surgery",
                             "PSI12": "perioperative pulmonary embolism or deep vein thrombosis",
                             "PSI13": "postoperative sepsis after elective surgery"},
              "exclusions": "obstetric stays (MDC 14) and newborns are outside these components",
              "not_evaluated": ["PSI08", "PSI10", "PSI14", "PSI15"]}},
]


# --- PC-02 ----------------------------------------------------------------------------------------------------------------
# CMS334v7.1 (2026) and CMS334v8.1 (2027, after the September 2026 addendum), eCQI Resource Center.
#   Denominator "Singleton Delivery Encounters At 37 Plus Weeks Gravida 1 Parity 0, No Previous Births": gestational
#   age 37 weeks or more, a Delivery of Singleton diagnosis, and LastGravida = 1 or LastParity = 0 or
#   (LastHistoryPretermBirth = 0 and LastHistoryTermBirth = 0). Each Last... is the latest result recorded 42 weeks or
#   less before the time of delivery, so values written after the birth don't count.
#   Denominator exclusions: abnormal presentation (the last presentation assessed before delivery, or a diagnosis),
#   genital herpes, placenta previa, vasa previa, placenta accreta spectrum. Vertex is implicit in the first.
PC02_EXCLUSIONS = {
    # ICD-10-CM codes this build checks from the measure's value sets ("Abnormal Presentation", "Genital Herpes",
    # "Placenta Accreta Spectrum Previa or Vasa Previa")
    "abnormal presentation": ("O320", "O321", "O322", "O323", "O326", "O328", "O329", "O641", "O642", "O643", "O644",
                              "O645", "O648", "O649"),
    "genital herpes": ("A600", "A601", "A609"),
    "placenta previa": ("O44",),
    "vasa previa": ("O694",),
    "placenta accreta spectrum": ("O4321", "O4322", "O4323"),
}
NOT_VERTEX = re.compile(r"breech|transverse|oblique|face|brow|compound|shoulder|footling|frank|non.?vertex", re.I)
_GP = re.compile(r"\bG(?:ravida)?\s*(\d{1,2})\s*,?\s*P(?:ara)?\s*(?:(\d)(\d)(\d)(\d)\b|(\d{1,2})\b)"
                 r"(?:\s+Term\s+(\d+)\s+Preterm\s+(\d+))?", re.I)


def _history_in(text: str) -> list[dict]:
    """Gravida, parity and (when written) term and preterm births in a note: 'G1P0', 'G2P1001' (TPAL: term, preterm,
    abortions, living), 'Gravida 1 Para 1 Term 1 Preterm 0'."""
    out = []
    for m in _GP.finditer(text or ""):
        h = {"gravida": int(m.group(1)), "start": m.start(), "end": m.end()}
        if m.group(2) is not None:
            t, pt, living = int(m.group(2)), int(m.group(3)), int(m.group(5))
            h.update(parity=t + pt, term=t, preterm=pt, living=living)
        else:
            h["parity"] = int(m.group(6))
        if m.group(7) is not None:
            h.update(term=int(m.group(7)), preterm=int(m.group(8)))
        out.append(h)
    return out


def history_observations(ev: dict) -> list[dict]:
    """Every gravida/parity/term/preterm value the record holds, with its time and source."""
    obs = []
    ep = ev.get("ob_episode") or {}
    d = ev.get("ob_delivery") or {}
    if ep and ep.get("gravida") is not None:
        when = ep.get("first_visit_date") or ep.get("start_date")
        obs.append({"ts": _dt(when), "source": f"ob_episode:{ep.get('episode_id')}", "label": "Prenatal record",
                    **{k: ep.get(k) for k in ("gravida", "para", "term", "preterm", "living") if ep.get(k) is not None}})
    for n in ev.get("notes") or []:
        when = n.get("service_from") or n.get("signed_ts") or n.get("ts")
        for h in _history_in(n.get("text") or ""):
            obs.append({"ts": _dt(when), "source": f"note:{n['note_id']}", "note_id": n["note_id"],
                        "label": n.get("title") or n.get("kind"), "start": h["start"], "end": h["end"],
                        "gravida": h["gravida"], "para": h["parity"],
                        **{k: h[k] for k in ("term", "preterm", "living") if k in h}})
    rec = d.get("recorded_history_at_admission") or {}
    if rec:
        obs.append({"ts": _dt(rec.get("recorded_ts")), "source": "ob_delivery:recorded_history_at_admission",
                    "label": rec.get("source") or "Delivery record", **{k: rec.get(k) for k in
                                                                        ("gravida", "para", "term", "preterm", "living")
                                                                        if rec.get(k) is not None}})
    for r in ev.get("flowsheet") or []:
        key = {"gravida": "gravida", "parity": "para", "para": "para", "term_births": "term",
               "preterm_births": "preterm"}.get(str(r.get("measure") or "").lower())
        if key and r.get("value") is not None:
            obs.append({"ts": _dt(r.get("ts")), "source": f"flowsheet:{r.get('measure')}", "label": "Flowsheet",
                        key: int(float(r["value"]))})
    return [o for o in obs if o["ts"] is not None]


def _dt(x):
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x
    if isinstance(x, dt.date):
        return dt.datetime.combine(x, dt.time())
    return dt.datetime.fromisoformat(str(x)[:19])


def nulliparous(last: dict) -> bool | None:
    """CMS334's test on the last qualifying values: gravida 1, or parity 0, or no term and no preterm births."""
    if last.get("gravida") == 1 or last.get("para") == 0:
        return True
    if last.get("term") == 0 and last.get("preterm") == 0:
        return True
    if any(last.get(k) is not None for k in ("gravida", "para", "term", "preterm")):
        return False
    return None


def last_before_delivery(obs: list[dict], delivery: dt.datetime) -> dict:
    """LastGravida, LastParity, LastHistoryTermBirth and LastHistoryPretermBirth: the latest result of each recorded
    42 weeks or less before delivery."""
    lo = delivery - dt.timedelta(weeks=42)
    out: dict = {}
    for k in ("gravida", "para", "term", "preterm"):
        q = [o for o in obs if o.get(k) is not None and lo <= o["ts"] <= delivery]
        if q:
            o = max(q, key=lambda x: x["ts"])
            out[k] = o[k]
            out.setdefault("sources", {})[k] = {"source": o["source"], "ts": o["ts"], "label": o.get("label")}
    return out


def recorded_parity(ev: dict) -> dict | None:
    """Parity as the delivery record states it ('Gravida 1 Para 1' in the delivery summary's OB history)."""
    for n in ev["notes"]:
        if n.get("kind") != "delivery":
            continue
        m = re.search(r"Gravida\s+(\d+)\s+Para\s+(\d+)", n["text"])
        if m:
            return {"gravida": int(m.group(1)), "para": int(m.group(2)), "note_id": n["note_id"], "start": m.start(),
                    "end": m.end(), "quote": n["text"][m.start():n["text"].find("\n", m.end()) if "\n" in
                                                       n["text"][m.end():] else len(n["text"])].strip()}
    return None


def pc02_exclusions(ev: dict, dx: list[dict] | None) -> list[dict]:
    d = ev.get("ob_delivery") or {}
    out = []
    pres = d.get("presentation") or ""
    if pres and (NOT_VERTEX.search(pres) or pres.lower() not in ("vertex", "cephalic", "occiput anterior",
                                                                  "occiput posterior", "occiput transverse")):
        out.append({"exclusion": "abnormal presentation", "source": "ob_delivery.presentation", "value": pres})
    for c in dx or []:
        code = c["code"].replace(".", "")
        for name, prefixes in PC02_EXCLUSIONS.items():
            if code.startswith(prefixes):
                out.append({"exclusion": name, "source": "diagnosis", "value": code})
    return out


def pc02(ev: dict, dx: list[dict] | None = None) -> dict | None:
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("delivery_ts"):
        return None
    delivery = _dt(d["delivery_ts"])
    obs = history_observations(ev)
    last = last_before_delivery(obs, delivery)
    ep = ev.get("ob_episode") or {}
    rec = recorded_parity(ev)
    held = d.get("recorded_history_at_admission") or {}
    if not held and rec:
        held = {"gravida": rec["gravida"], "para": rec["para"]}
    ces = "cesarean" in (d.get("method") or "") and d.get("method") != "vbac"
    excl = pc02_exclusions(ev, dx)

    def judge(values: dict) -> dict:
        nulli = nulliparous(values)
        term = (d.get("ga_weeks") or 0) >= 37
        single = int(d.get("plurality") or 1) == 1
        live = (d.get("outcome") or "live_birth").startswith("live")
        den = bool(nulli) and term and single and live
        return {"nulliparous": nulli, "term": term, "singleton": single, "vertex": not any(
                    e["exclusion"] == "abnormal presentation" for e in excl), "live_birth": live,
                "denominator": den and not excl, "excluded": bool(den and excl), "numerator": den and not excl and ces}

    truth = judge(last)
    recorded = judge(held) if held else dict(truth)
    year = delivery.year
    out = {"measure": "PC-02 Cesarean Birth", "version": "CMS334v7.1" if year < 2027 else "CMS334v8.1",
           "period": f"CY{year}", "nulliparous_rule": NULLIPAROUS_RULE, "truth": truth,
           "as_recorded": recorded, "parity_prenatal": ep.get("para") if ep else last.get("para"),
           "parity_recorded": held.get("para") if held else (rec or {}).get("para"),
           "gravida_recorded": held.get("gravida") if held else (rec or {}).get("gravida"),
           "recorded_source": rec, "last_before_delivery": {k: last.get(k) for k in ("gravida", "para", "term", "preterm")},
           "last_sources": last.get("sources") or {}, "exclusions": excl,
           "rule": "Nulliparous when the last gravida recorded before delivery is 1, the last parity is 0, or the last "
                   "term and preterm births are both 0."}
    out["truth"]["exclusions"] = [e["exclusion"] for e in excl]
    out["mismatch"] = (rec is not None and out["parity_prenatal"] is not None
                       and rec["para"] != out["parity_prenatal"])
    out["moves_measure"] = (truth["denominator"], truth["numerator"]) != (recorded["denominator"], recorded["numerator"])
    out["effect"] = "changes" if out["moves_measure"] else "none"
    if out["mismatch"]:
        g = held.get("gravida") if held else rec.get("gravida")
        out["as_recorded"]["reason"] = (
            f"Gravidity {g} qualifies her as nulliparous whatever the delivery summary's parity says"
            if g == 1 and recorded["nulliparous"] else f"Delivery summary OB history at admission: para {rec['para']}")
        out["after_fix"] = {"denominator": truth["denominator"], "numerator": truth["numerator"]}
        out["record_fix"] = (f"The delivery summary's G{rec['gravida']} P{rec['para']} is corrected to "
                             f"G{rec['gravida']} P{out['parity_prenatal']} so the record matches the prenatal record.")
    return out


# --- PC-07 ----------------------------------------------------------------------------------------------------------------
# CMS1028v4 (2026) and CMS1028v5.1 (2027), eCQI Resource Center. POAIsNoOrUTD: the POA indicator is in "Present on
# Admission is No or Unable To Determine" (N, U); v5.1 adds "or ... is null". W belongs with Y ("Present On Admission or
# Clinically Undetermined"), so it never qualifies. Numerator exclusions: transfusion or hysterectomy with placenta
# increta or percreta (v5.1 adds accreta) and no other severe obstetric complication (no SMM diagnosis with POA No/UTD,
# no cardiac conversion, tracheostomy or ventilation, no death).
PAS_BY_VERSION = {"CMS1028v4": ("O4322", "O4323"), "CMS1028v5.1": ("O4321", "O4322", "O4323")}


def poa_qualifies(poa, v5: bool) -> bool:
    p = (str(poa).strip().upper() if poa is not None else "")
    if p in ("N", "U"):
        return True
    return v5 and p == ""


def pc07(ev: dict, dx: list[dict], px: list[dict], year: int | None = None) -> dict | None:
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("delivery_ts"):
        return None
    year = year or d["delivery_ts"].year
    v5 = year >= 2027
    version = "CMS1028v5.1" if v5 else "CMS1028v4"
    on = d["delivery_ts"].date()
    smm_dx, smm_px, skipped = [], [], []
    for c in dx:
        hit = refdata.smm_indicator(c["code"], family="icd10cm", on_date=on)
        if not hit:
            continue
        poa = c.get("poa")
        if poa_qualifies(poa, v5):
            smm_dx.append({"code": c["code"], "indicator": hit["indicator"], "poa": poa})
        else:
            skipped.append({"code": c["code"], "indicator": hit["indicator"], "poa": poa})
    for p in px:
        hit = refdata.smm_indicator(p["code"], family="icd10pcs", on_date=on)
        if hit:
            smm_px.append({"code": p["code"], "indicator": hit["indicator"], "indicator_id": hit["indicator_id"],
                           "transfusion": hit["indicator_id"] == "blood_transfusion",
                           "hysterectomy": hit["indicator_id"] == "hysterectomy"})
    died = ev["encounter"].get("status") == "expired"
    other_px = [p for p in smm_px if not p["transfusion"] and not p["hysterectomy"]]
    pas = [c["code"] for c in dx if c["code"].replace(".", "").startswith(PAS_BY_VERSION[version])]
    excluded = bool(pas and any(p["transfusion"] or p["hysterectomy"] for p in smm_px)
                    and not smm_dx and not other_px and not died)
    a_raw = bool(smm_dx or smm_px or died)
    b_raw = bool(smm_dx or [p for p in smm_px if not p["transfusion"]] or died)
    a, b = a_raw and not excluded, b_raw and not excluded
    tx = next((r for r in ev["mar"] if "red blood cells" in (r.get("drug") or "").lower()), None)
    return {"measure": "PC-07 Severe Obstetric Complications", "version": version,
            "period": f"CY{year}", "denominator": (d.get("ga_weeks") or 0) >= 20,
            "pc07a": {"numerator": a, "basis": (f"Blood transfusion during the delivery encounter "
                                                f"({tx['ts']:%m/%d %H:%M})" if tx and smm_px else
                                                "; ".join(x["indicator"] for x in smm_dx + smm_px) or "none")},
            "pc07b": {"numerator": b, "basis": "Transfusion is the only severe obstetric complication"
                      if a_raw and not b_raw else ("; ".join(x["indicator"] for x in smm_dx) or "none")},
            "smm_diagnoses_not_poa": smm_dx, "smm_diagnoses_not_counted": skipped,
            "smm_procedures": [p["code"] for p in smm_px],
            "numerator_exclusion": ({"applies": True, "placenta": pas,
                                     "reason": "Transfusion or hysterectomy with a placenta accreta spectrum diagnosis "
                                               "and no other severe obstetric complication"} if excluded else
                                    {"applies": False, "placenta": pas}),
            "missing_poa_rule": ("a diagnosis with no POA indicator counts as not present (v5.1)" if v5 else
                                 "a diagnosis with no POA indicator doesn't qualify (v4)"),
            "poa_predicate": "N, U or missing" if v5 else "N or U"}


def pc08(signals: list[dict]) -> dict | None:
    """PC-08 (CMS1321): the first severe episode, timed from the first severe reading. Confirmation is context."""
    s = next((x for x in signals if x["rule_id"] == "SIG-SEVERE-HTN-TREATMENT"), None)
    sev = next((x for x in signals if x["rule_id"] == "SIG-SEVERE-HTN"), None)
    if not s:
        return None
    c = s.get("criteria") or {}
    single = ((sev or s).get("criteria") or {}).get("unconfirmed_single_readings") or []
    t0, conf, tx = c.get("first_severe"), c.get("confirmed"), c.get("first_treatment")
    hm = (lambda t: f"{t:%H:%M}" if hasattr(t, "strftime") else str(t or "")[11:16])
    clock = (f"From the first severe-range reading ({hm(t0)}), which the {hm(conf)} reading confirmed within 15 minutes"
             if conf and t0 and (conf - t0) <= dt.timedelta(minutes=15) else
             f"From the first severe-range reading ({hm(t0)})" if t0 else None)
    return {"measure": "PC-08 Timely treatment of severe hypertension (Joint Commission, optional)",
            "version": "CMS1321v1", "first_severe": t0, "confirmed": conf,
            "persistent": c.get("persistent"), "persistence": c.get("persistence"),
            "first_treatment": tx, "minutes_from_first_severe": c.get("minutes_from_first_severe"),
            "clock": clock,
            "clock_stop": (f"The first first-line antihypertensive dose ({hm(tx)}); the measure is met within 60 minutes"
                           if tx else "No first-line antihypertensive dose within 60 minutes"),
            "episode_doses": c.get("episode_doses") or [], "met": bool(s.get("met")),
            "in_population": bool(c.get("persistent")),
            "single_unconfirmed_reading": ({"ts": single[0]["ts"], "recheck": f"{single[0]['recheck_ts']} "
                                                                            f"{single[0]['recheck']}",
                                            "treatment_required": False} if single else None)}


# --- PSI subset -----------------------------------------------------------------------------------------------------------
PSI_CODES = {
    "PSI03": (r"^L89\d{2}[34]$|^L89\d{2}[6]$", "pressure injury stage 3, 4 or unstageable"),
    "PSI06": (r"^J95811$", "iatrogenic pneumothorax"),
    "PSI09": (r"^(D7801|D7821|E89810|I97410|I97418|I9742|K91840|L7621|L7622|M96811|N99821|N99820)$",
              "perioperative hemorrhage or hematoma"),
    "PSI11": (r"^(J9600|J9601|J9602|J9690|J9691|J9692|J9582\d)$", "postoperative respiratory failure"),
    "PSI12": (r"^(I26\d+|I824\d+)$", "perioperative pulmonary embolism or deep vein thrombosis"),
    "PSI13": (r"^(A40\d|A41\d+|R6520|R6521|T8144)$", "postoperative sepsis"),
}


def psi(ev: dict, dx: list[dict], px: list[dict], grouping: dict | None) -> dict:
    mdc = (grouping or {}).get("mdc")
    surgical = (grouping or {}).get("med_surg") == "SURGICAL"
    if ev.get("setting") not in ("inpatient", "obstetric_inpatient", "newborn"):
        return {"evaluated": False, "reason": "PSIs apply to inpatient discharges."}
    if mdc in ("14", "15") or ev.get("setting") in ("obstetric_inpatient", "newborn"):
        return {"evaluated": False, "reason": "Obstetric and newborn stays are outside the PSI 90 components.",
                "components": {}}
    comps = {}
    for k, (pat, label) in PSI_CODES.items():
        needs_surgery = k in ("PSI09", "PSI11", "PSI12", "PSI13")
        hits = [c["code"] for c in dx[1:] if re.match(pat, c["code"]) and c.get("poa") in ("N", "U")]
        flagged = bool(hits) and (surgical or not needs_surgery)
        comps[k] = {"label": label, "flagged": flagged, "codes": hits,
                    "population": "surgical discharges" if needs_surgery else "medical and surgical discharges"}
    return {"evaluated": True, "version": "v2027", "components": comps,
            "flagged": [k for k, v in comps.items() if v["flagged"]],
            "not_evaluated": ["PSI08", "PSI10", "PSI14", "PSI15"]}


# --- Elixhauser and HCC ---------------------------------------------------------------------------------------------------
def elixhauser(dx: list[dict], on_date) -> dict:
    found = {}
    for c in dx:
        hit = refdata.elixhauser_for(c["code"], on_date)
        for m in (hit or {}).get("comorbidities") or []:
            if m.get("uses_poa") and c.get("poa") not in ("Y", "W", None, ""):
                continue
            found.setdefault(m["measure"], {"measure": m["measure"], "abbr": m.get("abbr"), "label": m.get("label"),
                                            "codes": []})["codes"].append(c["code"])
    return {"count": len(found), "comorbidities": sorted(found.values(), key=lambda x: x["measure"]),
            "version_id": (refdata.version_for("elixhauser", on_date) or {}).get("version_id")}


def hcc(dx: list[dict], on_date) -> dict:
    cats: dict[str, dict] = {}
    for c in dx:
        hit = refdata.hcc_for(c["code"], on_date)
        for h in (hit or {}).get("hccs") or []:
            if not h.get("in_payment_model", True):
                continue
            cats.setdefault(h["hcc"], {**h, "codes": []})["codes"].append(c["code"])
    dropped = set()
    for h in cats.values():
        dropped |= set(h.get("drops") or [])
    kept = {k: v for k, v in cats.items() if k not in dropped}
    score = round(sum((v.get("factor_community_nondual_aged") or 0) for v in kept.values()), 3)
    v = refdata.version_for("hcc", on_date) or {}
    return {"model": "V28", "version_id": v.get("version_id"), "hccs": sorted(kept), "dropped_by_hierarchy": sorted(
        k for k in cats if k in dropped), "factors": {f"HCC{k}": v.get("factor_community_nondual_aged") for k, v in
                                                       sorted(kept.items())}, "raw_score": score,
            "disease_factor_subtotal": score,
            "note": "A disease-factor subtotal, the relative factors of the community, non-dual, aged segment added "
                    "up. Demographic factors, interactions and CMS's normalization are left out, so it isn't a risk "
                    "score."}


# --- birth certificate ----------------------------------------------------------------------------------------------------
# NCHS, Guide to Completing the Facility Worksheets (2003 revision):
#   item 9 (previous live births now living): live-born children still living, not counting this infant; parity counts
#   pregnancies, not living children.
#   item 26 (antibiotics received by the mother during labor): systemic antibacterials between the onset of labor and
#   delivery; antibiotics given solely for surgery such as a cesarean aren't reported.
#   item 28 (maternal transfusion): whole blood or packed red blood cells; plasma, platelets and cryoprecipitate aren't.
ANTIBACTERIAL = re.compile(r"cefazolin|ampicillin|penicillin|gentamicin|azithromycin|clindamycin|vancomycin|"
                           r"erythromycin|ceftriaxone|cefotaxime|cefoxitin|metronidazole|piperacillin", re.I)
RED_CELLS = re.compile(r"red blood cells|\bPRBC\b|whole blood", re.I)
RBC_PCS_SUBSTANCE = ("H", "N", "P")  # ICD-10-PCS 302 sixth character: whole blood, red blood cells, frozen red cells
NOT_GIVEN = ("not given", "held", "refused", "canceled", "cancelled", "discontinued", "missed", "omitted")


def given(row: dict) -> bool:
    """A MAR row that records an administration (rows marked held, refused or not given don't)."""
    st = str(row.get("status") or row.get("action") or "").strip().lower()
    return not st or not any(w in st for w in NOT_GIVEN)


def surgical_prophylaxis(row: dict, d: dict) -> bool:
    """An antibiotic given for the cesarean itself: its order reason says so, or it was given after the decision to
    operate (and before the incision or delivery)."""
    if re.search(r"prophyla|surgical|pre-?incision|pre-?op", str(row.get("order_reason") or ""), re.I):
        return True
    decided = d.get("cesarean_decision_ts")
    return bool(decided and "cesarean" in (d.get("method") or "") and row["ts"] >= decided)


def labor_antibiotics(mother: dict) -> list[dict]:
    d = mother.get("ob_delivery") or {}
    birth, onset = d.get("delivery_ts"), d.get("labor_start_ts")
    if not birth or not onset:
        return []
    return [r for r in mother["mar"] if ANTIBACTERIAL.search(r.get("drug") or "") and given(r)
            and re.search(r"\bIV\b|intraven|\bIM\b|intramusc", str(r.get("route") or ""), re.I)
            and onset <= r["ts"] <= birth and not surgical_prophylaxis(r, d)]


def red_cell_transfusion(mother: dict, px: list[dict]) -> tuple[dict | None, bool]:
    rbc = next((r for r in mother["mar"] if RED_CELLS.search(r.get("drug") or "") and given(r)), None)
    coded = any(p["code"].startswith("302") and len(p["code"]) == 7 and p["code"][5] in RBC_PCS_SUBSTANCE for p in px)
    return rbc, coded


def previous_living(ep: dict) -> int | None:
    """Previous live births now living from the prenatal record: 0 when she has no earlier birth, the TPAL 'living'
    count when recorded, otherwise unknown (parity alone can't tell)."""
    if not ep:
        return None
    if ep.get("living") is not None:
        return int(ep["living"])
    if ep.get("para") == 0 or ep.get("gravida") == 1:
        return 0
    return None


def birth_certificate(mother: dict, baby_csn: str | None, cert: dict | None, dx: list[dict], px: list[dict]) -> dict | None:
    if not cert:
        return None
    f = cert.get("fields") or {}
    d = mother.get("ob_delivery") or {}
    ep = mother.get("ob_episode") or {}
    rbc, rbc_coded = red_cell_transfusion(mother, px)
    epidural = any(re.search(r"epidural|spinal|intrathecal", r.get("route") or "", re.I) and given(r)
                   for r in mother["mar"])
    abx = labor_antibiotics(mother)
    prophylaxis = [r for r in mother["mar"] if ANTIBACTERIAL.search(r.get("drug") or "") and given(r)
                   and surgical_prophylaxis(r, d) and d.get("delivery_ts") and r["ts"] <= d["delivery_ts"]]
    abx_note = None
    if prophylaxis and not abx:
        names = sorted({r["drug"].split()[0].lower() for r in prophylaxis})
        when = sorted({f"{r['ts']:%H:%M}" for r in prophylaxis})
        abx_note = (f"{' and '.join(names).capitalize()} at {', '.join(when)} {'were' if len(names) > 1 else 'was'} "
                    f"cesarean prophylaxis, which the NCHS facility worksheet guide (item 26) leaves out of antibiotics "
                    f"received during labor")
    payer_kind = (mother.get("payer") or {}).get("kind") or ""
    evidence = {
        ("maternal_morbidity", "maternal_transfusion"): (bool(rbc) or rbc_coded,
                                                         f"mar:{rbc['drug']}@{rbc['ts']:%Y-%m-%dT%H:%M:%S}" if rbc else None,
                                                         f"1 unit on {rbc['ts']:%m/%d}" if rbc else None),
        ("maternal_morbidity", "third_or_fourth_degree_laceration"): ((d.get("laceration_degree") or 0) >= 3, None, None),
        ("risk_factors", "gestational_hypertension"): (any(c["code"][:3] in ("O13", "O14", "O11") for c in dx), None, None),
        ("method_of_delivery", "final_route"): ("cesarean" if "cesarean" in (d.get("method") or "") else "vaginal", None,
                                                None),
        ("method_of_delivery", "trial_of_labor_attempted"): (bool(d.get("labor_start_ts")) and "cesarean" in
                                                             (d.get("method") or ""), None, None),
        ("characteristics_of_labor_and_delivery", "induction"): (bool(d.get("induction")), None, None),
        ("characteristics_of_labor_and_delivery", "antibiotics_during_labor"): (
            bool(abx), f"mar:{abx[0]['drug']}@{abx[0]['ts']:%Y-%m-%dT%H:%M:%S}" if abx else None, None),
        ("characteristics_of_labor_and_delivery", "epidural_or_spinal"): (epidural, None, None),
        ("mother", "previous_live_births_now_living"): (previous_living(ep), None, None),
        ("mother", "principal_source_of_payment"): ("Medicaid" if "medicaid" in payer_kind else
                                                    "Private insurance" if payer_kind == "commercial" else
                                                    "Medicare" if "medicare" in payer_kind else "Self-pay", None, None),
    }
    diffs, agrees = [], []
    for (grp, item), (val, ref, shown) in evidence.items():
        if val is None:
            continue
        recorded = (f.get(grp) or {}).get(item)
        if recorded is None:
            continue
        row = {"field": f"{grp}.{item}"}
        if recorded == val:
            agrees.append({**row, "value": val, **({"note": abx_note} if item == "antibiotics_during_labor" and abx_note
                                                     else {})})
        else:
            diffs.append({**row, "worksheet": recorded, "evidence": val, "ref": ref, "shown": shown})
    return {"baby_csn": baby_csn or cert.get("baby_csn"), "due_date": cert.get("due_date"), "status": cert.get("status"),
            "filed_ts": cert.get("filed_ts"), "differences": diffs, "agreements": agrees}


# --- problem list -----------------------------------------------------------------------------------------------------------
CHRONIC_CONCEPTS = {"diabetes_t2", "diabetes_t1", "hypertension", "hyperlipidemia", "ckd", "asthma", "heart_failure",
                    "tobacco_current"}


def problem_list(ev: dict, spans: list[dict], codes_for_concept) -> list[dict]:
    """Chronic conditions a provider documented (this encounter or an earlier signed note) whose category the active
    problem list doesn't carry. Only the patient's latest encounter is checked, so one gap gives one finding."""
    others = ev.get("other_encounters") or []
    admit = ev["times"].get("admit")
    if any(o.get("admit_ts") and admit and o["admit_ts"] > admit for o in others):
        return []
    from ccc.reconcile.util import concept_of  # noqa: PLC0415

    active_codes = [r["code"] for r in ev.get("problem_list") or [] if (r.get("status") or "active") == "active"
                    and not r.get("resolved_ts")]
    active = {c[:3] for c in active_codes} | {concept_of(c) for c in active_codes if concept_of(c)}
    out = []
    seen = set()
    for s in spans:
        if not s.get("provider_documentation") or s.get("concept") not in CHRONIC_CONCEPTS:
            continue
        if (s.get("assertion") or "present") != "present" or s.get("section") not in (
                "assessment", "assessment_plan", "impression", "diagnoses", "discharge_diagnoses"):
            continue
        if s["concept"] in active:
            # A chronic kidney disease stage the list carries differently (N18.1 listed, stage 4 documented)
            if s["concept"] == "ckd":
                code = codes_for_concept(s)
                listed = [c for c in active_codes if c[:3] == "N18"]
                if code and code.startswith("N18") and listed and code not in listed and code[:3] not in seen:
                    seen.add(code[:3])
                    out.append({"code": code, "from": listed[0], "concept": s["concept"], "span": s,
                                "other_encounter": s.get("csn") != ev["csn"]})
            continue
        code = codes_for_concept(s)
        if not code or code[:3] in active or code[:3] in seen:
            continue
        seen.add(code[:3])
        out.append({"code": code, "concept": s["concept"], "span": s, "other_encounter": s.get("csn") != ev["csn"]})
    return out


def seed(con=None) -> dict:
    from ccc import rules  # noqa: PLC0415

    n = {"versions": 0, "rules": 0}
    with db.use(con, write=True) as c:
        for v in VERSIONS:
            cur = rules.get_version(v["version_id"], c)
            if cur and cur["family"] != v["family"]:
                continue
            fields = {k: v.get(k) for k in ("family", "label", "valid_from", "valid_to", "published_on") if v.get(k)}
            for k in ("source_url", "notes"):
                if v.get(k) and not (cur and cur.get(k)):
                    fields[k] = v[k]
            rules.add_version(v["version_id"], con=c, **fields)
            n["versions"] += 1
        have = set(db.tables(c))
        for rid in RETIRED:
            for t in ("rule_test", "rule_version", "rule"):
                if t in have:
                    c.execute(f"DELETE FROM {t} WHERE rule_id = ?", [rid])
        for rid, ver in RETIRED_VERSIONS:
            for t in ("rule_test", "rule_version"):
                if t in have and "version" in {x["column_name"] for x in db.rows(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = ?", [t], con=c)}:
                    c.execute(f"DELETE FROM {t} WHERE rule_id = ? AND version = ?", [rid, ver])
        seen = set()
        for r in RULES:
            if r["rule_id"] not in seen:
                rules.add_rule(r["rule_id"], r["kind"], r["module"], r["title"], r["owner"], r["citation"], con=c)
                seen.add(r["rule_id"])
            rules.add_rule_version(r["rule_id"], r["version"], r["version_id"], {**r["body"], "citation": r["citation"]},
                                   status="live", change_note="Measure specification for this reporting period.",
                                   approved_by="Quality committee (Simulated)", con=c)
            n["rules"] += 1
    return n


def due_in_days(cert: dict | None, now: dt.datetime) -> int | None:
    if not cert or not cert.get("due_date"):
        return None
    due = cert["due_date"] if isinstance(cert["due_date"], dt.date) else dt.date.fromisoformat(str(cert["due_date"])[:10])
    return (due - now.date()).days
