"""Finding rows for the population (SPEC 3.5), built from the specs the generators collect.

A spec is a dict: csn, acct, module, type, record, code_from, code_to, poa_from, poa_to, condition, op (the coding
change, for the reprice), dollars (set by population_finance), direction, confidence, quality, evidence, rules, paths,
status, created. Summaries are plain sentences; evidence on a population account points at account rows and at the
clinical indicators a chart-level engine would read (the population has no notes, so they are described, and tagged
Simulated).
"""
from __future__ import annotations

import json

from ccc.refdata import dotted

GUIDE = {"FY2026": "ICD10CM-GUIDELINES-FY2026", "FY2027": "ICD10CM-GUIDELINES-FY2027"}
CITE = {
    "GL-PROVIDER-DOCUMENTATION": "ICD-10-CM Official Guidelines I.A.19 and III.B: codes rest on the provider's statement",
    "GL-POA": "ICD-10-CM Official Guidelines, Appendix I: present on admission reporting",
    "GL-UNCERTAIN-OUTPATIENT": "ICD-10-CM Official Guidelines IV.H: uncertain diagnoses aren't coded in outpatient settings",
    "GL-UNCERTAIN-INPATIENT": "ICD-10-CM Official Guidelines II.H and III.C: uncertain diagnoses at discharge are coded",
    "GL-CH15-IN-CHILDBIRTH": "ICD-10-CM Official Guidelines I.C.15.a.3: the childbirth code on a delivery admission",
    "GL-CH15-OUTCOME-OF-DELIVERY": "ICD-10-CM Official Guidelines I.C.15.b.5: outcome of delivery on the mother's record",
    "QUERY-TEMPLATE": "AHIMA/ACDIS Guidelines for Achieving a Compliant Query Practice (2026 update)",
    "PAYER-CCH-SEPSIS": "Carolina Complete Health payment policy CC.PP.073, Sepsis Diagnosis, last review 11/2025",
    "payer-bcbsnc-drg-prepayment-review": "Blue Cross NC DRG pre-payment review from 26 November 2025",
    "payer-cigna-em-level-review": "Cigna E/M coding and accuracy policy from 1 October 2025",
    "payer-ncmedicaid-maternity-2027": "NC Medicaid bulletin of 10 July 2026: per-encounter maternity codes from 1 January 2027",
    "payer-bcbsnc-maternity-2027": "Blue Cross NC: prenatal visits billed as E/M with TH for 2027 deliveries",
    "payer-uhc-maternity-2027": "UnitedHealthcare splits 2026 and 2027 maternity care by phase",
    "payer-aetna-maternity-2027": "Aetna splits maternity billing by date of service",
    "payer-cigna-maternity-2027": "Cigna bills 2026 prenatal care by visit count (policy R55)",
}
POLICY_VERSION = {
    "PAYER-CCH-SEPSIS": ("2025-11", "CC.PP.073-2025-11"),
    "payer-cigna-em-level-review": ("2025-10", "policy-cigna-em-2025-10"),
    "payer-ncmedicaid-maternity-2027": ("2027", "policy-ncmedicaid-maternity-2027"),
    "payer-bcbsnc-maternity-2027": ("2027", "policy-bcbsnc-maternity-2027"),
    "payer-uhc-maternity-2027": ("2027", "policy-uhc-maternity-2027"),
    "payer-aetna-maternity-2027": ("2027", "policy-aetna-maternity-2027"),
    "payer-cigna-maternity-2027": ("2027", "policy-cigna-maternity-2027"),
    "QUERY-TEMPLATE": ("2026", "AHIMA-ACDIS-QUERY-2026"),
}

# Quality measures a code's flag or presence moves (CMS HAC categories, AHRQ PSIs, PC-07, risk models).
MEASURES = {
    "L89153": ["HAC 04 pressure ulcer stage 3 or 4", "PSI 03 pressure ulcer"],
    "L89154": ["HAC 04 pressure ulcer stage 3 or 4", "PSI 03 pressure ulcer"],
    "L89152": ["PSI 03 pressure ulcer"],
    "S72001A": ["HAC 05 falls and trauma", "PSI 08 in-hospital fall with hip fracture"],
    "S0990XA": ["HAC 05 falls and trauma"],
    "T83511A": ["HAC 07 catheter-associated urinary tract infection"],
    "T80211A": ["HAC 06 vascular catheter-associated infection"],
    "J95811": ["PSI 06 iatrogenic pneumothorax"],
    "I2699": ["PSI 12 perioperative pulmonary embolism or deep vein thrombosis"],
    "I82401": ["PSI 12 perioperative pulmonary embolism or deep vein thrombosis"],
    "A419": ["PSI 13 postoperative sepsis"], "R6520": ["PSI 13 postoperative sepsis"],
    "J9601": ["PSI 11 postoperative respiratory failure"], "J9602": ["PSI 11 postoperative respiratory failure"],
    "N179": ["PSI 10 postoperative acute kidney injury"], "N170": ["PSI 10 postoperative acute kidney injury"],
    "E1010": ["HAC 08 manifestations of poor glycemic control"],
    "O721": ["PC-07 severe obstetric complications"], "D62": ["PC-07 severe obstetric complications"],
    "F05": ["Mortality risk model"], "G9341": ["Mortality risk model"], "E871": ["Mortality risk model"],
    "J690": ["Mortality risk model"], "I214": ["Mortality risk model"],
}


def label(code: str | None) -> str:
    return dotted(code, "icd10cm") if code and code[0].isalpha() else (code or "")


# A finding cites a rule by its registry id (ccc.rules), with the registry's title beside it, or by a public name
# where the registry has none (the grouper, a hospital's own guideline, a coverage determination, an OIG audit).
RULE_TITLES: dict[str, str] = {}
PUBLIC_TITLES = {
    "MS-DRG": "CMS MS-DRG grouper for the discharge date",
    "ED facility level guideline": "The hospital's emergency facility levels under CMS's 11 principles",
    "NCD 210.3": "Medicare coverage of colorectal cancer screening by risk",
    "OIG A-05-24-00010": "High-risk diagnosis codes in Medicare Advantage that OIG audits",
}
EM_MDM = {"office": ("EM-MDM-OFFICE", "office or other outpatient visit levels"),
          "ed": ("EM-MDM-ED", "emergency department visit levels"),
          "hospital": ("EM-MDM-HOSPITAL", "hospital inpatient and observation care levels")}
PC02_VERSION = {2025: "CMS334v6", 2026: "CMS334v7.1", 2027: "CMS334v8.1"}   # eCQI, by performance period


def load_titles(con) -> None:
    """Read the registry's rule titles, once per build."""
    try:
        RULE_TITLES.update({r: t for r, t in con.execute("SELECT rule_id, title FROM rule").fetchall() if t})
    except Exception:  # noqa: BLE001 - a database without the registry cites rules without titles
        pass


def cite(rule_id: str, version: str | None = None, version_id: str | None = None,
         citation: str | None = None) -> dict:
    out = {"rule_id": rule_id, "version": version, "version_id": version_id,
           "citation": citation or CITE.get(rule_id, rule_id)}
    title = RULE_TITLES.get(rule_id) or PUBLIC_TITLES.get(rule_id)
    if title:
        out["title"] = title
    return out


def rule(rule_id: str, fy: str | None = None, version: str | None = None, version_id: str | None = None) -> dict:
    if rule_id.startswith("GL-") and fy:
        version, version_id = fy, GUIDE[fy]
    elif rule_id in POLICY_VERSION:
        version, version_id = POLICY_VERSION[rule_id]
    return cite(rule_id, version, version_id)


def code_set(version_id: str) -> dict:
    return cite("CODESET-VALID-DATE", version_id.split("-", 1)[-1].upper(), version_id,
                "ICD-10-CM code set valid on the discharge date (CDC NCHS and CMS)")


def grouper(version_id: str) -> dict:
    return cite("MS-DRG", version_id.replace("msdrg-", ""), version_id, "CMS MS-DRG grouper by discharge date")


def em_mdm(kind: str, year: int) -> dict:
    """The CPT E/M rule for the visit's kind (office, ed or hospital) in the year of the date of service."""
    rule_id, what = EM_MDM[kind]
    return cite(rule_id, f"CPT{year}", f"CPT-{year}", f"CPT {year} E/M guidelines, {what} by medical decision making")


def pc02(year: int) -> dict:
    return cite("ECQM-PC02", PC02_VERSION.get(year, f"CMS334 ({year})"), f"ECQM-{year}", "PC-02 Cesarean Birth (CMS334)")


def ncci_knee(year: int) -> dict:
    return cite("NCCI-CH4-E6", str(year), f"NCCI-PM-{year}",
                "NCCI Policy Manual, chapter IV (musculoskeletal), arthroscopy of the same knee")


def two_midnight(citation: str) -> dict:
    return cite("STATUS-TWO-MIDNIGHT", "2024", "CMS-4201-F", citation)


def hcc_v28(d) -> dict:
    """CMS-HCC V28 for the payment year a visit's diagnoses feed: the year after the date of service."""
    py = d.year + 1
    return cite("HCC-V28", f"PY{py}", f"hcc-v28-py{py}", "CMS-HCC V28 mappings")


def quality_for(codes: list[str], extra: list[str] | None = None, elix: dict | None = None) -> dict:
    """Measures the codes move. elix maps a code to its Elixhauser comorbidity's AHRQ label."""
    measures: list[str] = []
    for c in codes:
        for m in MEASURES.get(c or "", []):
            if m not in measures:
                measures.append(m)
        if elix and c in elix:
            m = f"{elix[c]} (Elixhauser)"
            if m not in measures:
                measures.append(m)
    for m in extra or []:
        if m not in measures:
            measures.append(m)
    return {"points": len(measures), "measures": measures}


def rows(specs: list[dict], ids: list[str]) -> list[dict]:
    out = []
    for fid, s in zip(ids, specs):
        d = s.get("dollars")
        direction = s.get("direction") or ("up" if (d or 0) > 0 else "down" if (d or 0) < 0 else "neutral")
        out.append({
            "finding_id": fid, "csn": s["csn"], "hsp_account_id": s.get("acct"), "module": s["module"],
            "type": s["type"], "record": s["record"], "code_from": s.get("code_from"), "code_to": s.get("code_to"),
            "poa_from": s.get("poa_from"), "poa_to": s.get("poa_to"), "summary": s["summary"],
            "evidence": json.dumps(s.get("evidence") or []), "rule_versions": json.dumps(s.get("rules") or []),
            "paths": json.dumps(s.get("paths") or {}), "confidence": s.get("confidence") or "medium",
            "direction": direction, "dollars_delta": None if d is None else round(float(d), 2),
            "quality": json.dumps(s.get("quality") or {"points": 0, "measures": []}),
            "status": s.get("status") or "open", "created_ts": s.get("created"),
            # E1's nullable extras (ccc/reconcile/schema.sql): who wrote it, the condition and the scenario.
            "source": "population", "scenario": s.get("scenario"), "dollars_at_risk": s.get("at_risk"),
            "detail": json.dumps({"condition": s.get("condition"), "denial": s.get("denial"),
                                  "episode_id": s.get("episode"), "tag": "Simulated",
                                  **({"modifiers": s["modifiers"]} if s.get("modifiers") is not None else {}),
                                  **({"planted": s["planted"]} if s.get("planted") else {}),
                                  **({"lines": s["lines"]} if s.get("lines") is not None else {}),
                                  **({"if_answered": s["if_answered"]} if s.get("if_answered") is not None else {}),
                                  **({"risk_adjustment": s["risk_adjustment"]} if s.get("risk_adjustment") else {}),
                                  **({"forecast": s["forecast"]} if s.get("forecast") else {})}),
        })
    return out
