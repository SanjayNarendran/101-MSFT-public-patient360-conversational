"""Coding rules the code builder applies, written into the registry next to F1b's guideline seeds (ccc.rules.seeds).
Each restates an ICD-10-CM Official Guidelines section, a CPT E/M or maternity guideline, or a state bulletin in our own
words, with its citation. FY2026 versions are retired and FY2027 versions live, linked to the guideline version rows.
"""
from __future__ import annotations

from ccc import db

GL = {"FY2026": "ICD10CM-GUIDELINES-FY2026", "FY2027": "ICD10CM-GUIDELINES-FY2027"}
GL_URL = {"FY2026": "https://www.cms.gov/files/document/fy-2026-icd-10-cm-coding-guidelines.pdf",
          "FY2027": "https://www.cms.gov/files/document/fy-2027-icd-10-cm-coding-guidelines.pdf"}

GUIDELINES = [
    ("GL-ADDITIONAL-DIAGNOSES", "coding", "all", "Report other diagnoses that affect the stay; leave out signs integral "
     "to a coded diagnosis", ["III", "III.B", "I.B.5", "I.B.6"],
     {"report_when": ["clinical evaluation", "therapeutic treatment", "diagnostic procedures", "extended length of stay",
                      "increased nursing care or monitoring"],
      "integral_signs": "Signs and symptoms routinely associated with a disease aren't coded with it (I.B.5); those "
                        "that aren't routinely associated are coded when present (I.B.6).",
      "integral_table": {"pneumonia": ["fever", "cough", "abnormal chest imaging", "dyspnea"],
                         "preeclampsia": ["headache", "edema", "hypertension"],
                         "respiratory failure": ["hypoxemia", "dyspnea"]}}),
    ("GL-CH1-SEVERE-SEPSIS", "coding", "inpatient", "Sepsis first when present on admission; severe sepsis needs the "
     "provider's link to organ dysfunction", ["I.C.1.d.1.a", "I.C.1.d.1.b", "I.C.1.d.4"],
     {"sequence": "The systemic infection code first, then the localized infection, then R65.20 or R65.21 and the "
                  "organ dysfunction codes.",
      "severe_sepsis": "R65.2- needs the provider to associate the acute organ dysfunction with the sepsis; when the "
                       "link isn't clear, query.",
      "never_principal": ["R6520", "R6521"]}),
    ("GL-CH9-HTN-HEART", "coding", "all", "Hypertension with heart disease or chronic kidney disease is presumed linked",
     ["I.C.9.a.1", "I.C.9.a.2", "I.C.9.a.3"],
     {"heart": "I11.- with heart failure, plus the I50 code", "ckd": "I12.- with chronic kidney disease, plus the N18 code",
      "both": "I13.-", "unless": "the provider documents another cause"}),
    ("GL-CH10-RESP-FAILURE", "coding", "inpatient", "Acute respiratory failure as principal or secondary diagnosis",
     ["I.C.10.b.1", "I.C.10.b.2", "I.C.10.b.3"],
     {"principal": "When it is the reason for admission and present on admission, unless a chapter-specific rule "
                   "puts another condition first.", "hypoxemia": "integral to hypoxic respiratory failure"}),
    ("GL-CH12-PRESSURE-ULCER", "coding", "all", "Pressure ulcer site and stage, the stage from any clinician",
     ["I.C.12.a.1", "I.B.14"],
     {"stage_from": "nursing or wound care documentation once a provider documents the ulcer",
      "combination": "L89 codes carry site and stage"}),
    ("GL-CH15-PDX-DELIVERY", "coding", "births", "The principal diagnosis of a delivery admission",
     ["I.C.15.b.4"],
     {"rule": "For a cesarean delivery, the principal diagnosis is the condition responsible for the cesarean unless "
              "the admission was for a condition unrelated to it; then the condition that prompted the admission is "
              "principal.", "example": {"admitted_for": "preeclampsia with severe features",
                                        "cesarean_for": "arrest of dilation", "principal": "O1414"}}),
    ("GL-CH15-ROUTINE-PRENATAL", "coding", "births", "A routine prenatal visit without complications",
     ["I.C.15.b.1"],
     {"code": "Z34.-", "rule": "For a routine outpatient prenatal visit with no complications, a Z34 code is the "
                               "first-listed diagnosis; it isn't used with chapter 15 codes for that visit.",
      "trimester": "the trimester of the visit"}),
    ("GL-CH15-GDM", "coding", "births", "Gestational diabetes by how it is controlled", ["I.C.15.i"],
     {"codes": "O24.4-", "control": {"diet": "diet controlled", "insulin": "insulin controlled",
                                     "oral": "oral hypoglycemic drugs controlled"},
      "both": "insulin wins when both insulin and an oral drug are used", "no_z794": True}),
    ("GL-CH15-PREEXISTING-HTN", "coding", "births", "Pre-existing hypertension in pregnancy", ["I.C.15.d"],
     {"codes": "O10.-", "with_preeclampsia": "O11.- (pre-existing hypertension with pre-eclampsia)",
      "excludes": "O14 has an Excludes1 for pre-existing hypertension with pre-eclampsia"}),
    ("GL-CH16-Z38", "coding", "births", "The newborn's birth record takes Z38 as principal diagnosis",
     ["I.C.16.a.2", "I.C.21.c.16"],
     {"code": "Z38.-", "by": ["place of birth", "plurality", "vaginal or cesarean delivery"],
      "record": "newborn only, and only on the birth episode"}),
    ("GL-CH16-PREMATURITY", "coding", "births", "Prematurity and low birth weight on the newborn record",
     ["I.C.16.d"], {"codes": ["P07.-"], "weight_first": "birth weight before gestational age when both apply"}),
    ("GL-CH16-Z05", "coding", "births", "Observation of a newborn for a suspected condition ruled out",
     ["I.C.16.b"], {"code": "Z05.-", "when": "healthy newborn evaluated for a condition found not present"}),
    ("GL-CH21-BMI", "coding", "all", "BMI codes need a provider's associated diagnosis", ["I.C.21.c.3", "I.B.14"],
     {"code": "Z68.-", "from": "any clinician's record", "needs": "a provider-documented weight diagnosis",
      "adults": "20 years or older"}),
    ("GL-CH21-HISTORY", "coding", "all", "Personal history codes when the history affects current care",
     ["I.C.21.c.4"], {"examples": ["Z87.891 personal history of nicotine dependence"]}),
    ("GL-OUTPATIENT-FIRST-LISTED", "setting", "outpatient", "First-listed diagnosis for outpatient services",
     ["IV.A.2", "IV.D", "IV.G"],
     {"rule": "List first the condition chiefly responsible for the visit; for observation, the medical condition "
              "that prompted observation.", "symptoms": "codes for signs and symptoms are acceptable when no "
                                                         "diagnosis is established"}),
    ("CODESET-VALID-DATE", "coding", "all", "Codes valid on the discharge or service date", ["I.A", "I.B.1"],
     {"hipaa": "45 CFR 162.1002: the code set in effect on the discharge date (facility) or date of service",
      "headers": "a category with more characters available isn't reportable"}),
]

OTHER = [
    {"rule_id": "EM-MDM-ED", "kind": "coding", "module": "emergency", "owner": "Professional coding",
     "title": "Emergency department visit level from medical decision making", "versions": [
         ("CPT2026", "CPT-2026"), ("CPT2027", "CPT-2027")],
     "citation": "CPT 2026 Evaluation and Management Services Guidelines, emergency department services and the table "
                 "of medical decision making (AMA); CMS adopts the same levels",
     "body": {"codes": {"straightforward": "99282", "low": "99283", "moderate": "99284", "high": "99285"},
              "elements": ["number and complexity of problems", "amount and complexity of data",
                           "risk of complications of patient management"],
              "rule": "two of the three elements decide the level"}},
    {"rule_id": "EM-MDM-OFFICE", "kind": "coding", "module": "profee", "owner": "Professional coding",
     "title": "Office visit level from medical decision making", "versions": [("CPT2026", "CPT-2026"),
                                                                               ("CPT2027", "CPT-2027")],
     "citation": "CPT 2026 E/M guidelines, office or other outpatient services; G2211 per the CY2026 physician fee "
                 "schedule",
     "body": {"new": {"straightforward": "99202", "low": "99203", "moderate": "99204", "high": "99205"},
              "established": {"straightforward": "99212", "low": "99213", "moderate": "99214", "high": "99215"},
              "rule": "two of the three elements decide the level", "add_on": "G2211 for longitudinal care"}},
    {"rule_id": "EM-MDM-HOSPITAL", "kind": "coding", "module": "profee", "owner": "Professional coding",
     "title": "Hospital inpatient and observation care levels, and discharge day management by time",
     "versions": [("CPT2026", "CPT-2026"), ("CPT2027", "CPT-2027")],
     "citation": "CPT 2026 E/M guidelines, hospital inpatient and observation care services (99221-99223, "
                 "99231-99233 by medical decision making; 99238-99239 by time on the discharge date)",
     "body": {"initial": {"straightforward or low": "99221", "moderate": "99222", "high": "99223"},
              "subsequent": {"straightforward or low": "99231", "moderate": "99232", "high": "99233"},
              "discharge": {"99238": "30 minutes or less", "99239": "more than 30 minutes, documented"},
              "rule": "two of the three elements decide the level; a level the note doesn't reach goes to coder review"}},
    {"rule_id": "EM-CRITICAL-CARE", "kind": "coding", "module": "profee", "owner": "Professional coding",
     "title": "Critical care time", "versions": [("CPT2026", "CPT-2026"), ("CPT2027", "CPT-2027")],
     "citation": "CPT 2026 critical care services guidelines (99291 for the first 30-74 minutes)",
     "body": {"first": {"code": "99291", "minutes": "30-74"}, "each_additional": {"code": "99292", "minutes": 30},
              "under_30": "report an E/M level instead"}},
    {"rule_id": "CPT2027-LABOR", "kind": "coding", "module": "births", "owner": "Women's services billing",
     "title": "CPT 2027 maternity: labor once per calendar date, delivery and visits on their own",
     "versions": [("2027", "CPT-2027")],
     "citation": "AMA, FAQs: CPT 2027 coding for labor management (5 Nov 2026) and FAQs: CPT 2027 coding for "
                 "maternity care spanning the transition date (5 Nov 2026), https://www.ama-assn.org/"
                 "practice-management/cpt/faqs-cpt-2027-coding-maternity-care-spanning-transition-date",
     "body": {"labor_codes": {"first_day": ["59080 straightforward", "59081 complex"],
                              "later_day": ["59082 straightforward", "59083 complex"]},
              "per": "calendar date", "complex": "the patient's conditions need added management that date",
              "delivery": {"primary_cesarean": "59502", "repeat_cesarean": "59503"},
              "visits": "prenatal and postpartum visits as E/M (modifier TH where the payer asks)",
              "transition": "A delivery in 2026 is reported with its 2026 global code (59400 or 59510, for example) "
                            "even when the postpartum care falls in 2027; postpartum services on or after 1 January "
                            "2027 may be reported as E/M visits with modifier TH. Prenatal visits in 2026 stay on the "
                            "2026 codes (59425 for 4 to 6 visits, 59426 for 7 or more, E/M visits for 1 to 3); "
                            "prenatal visits in 2027 are E/M visits. The payer's own transition policy also applies."}},
    {"rule_id": "NCMEDICAID-MATERNITY-2027", "kind": "payer_policy", "module": "births",
     "owner": "Women's services billing", "title": "NC Medicaid moves to the CPT 2027 maternity codes",
     "versions": [("2027", "policy-ncmedicaid-maternity-2027")],
     "citation": "NC Medicaid bulletin of 10 July 2026, Transition to American Medical Association Maternity Current "
                 "Procedural Terminology 2027 Code Changes Effective Jan. 1, 2027 (NC Medicaid Direct and NC Medicaid "
                 "Managed Care), https://medicaid.ncdhhs.gov/blog/2026/07/10/transition-american-medical-association-"
                 "maternity-current-procedural-terminology-2027-code-changes",
     "body": {"payers": ["nc-medicaid-direct", "nc-amerihealth", "nc-cch", "nc-healthy-blue", "nc-uhc-community",
                         "nc-wellcare"], "global_codes_end": "2027-01-01",
              "removed_codes": "Every current maternity code, the global codes included, leaves the fee schedule on "
                               "1 January 2027.",
              "before_2027": "Pregnancies that end with a postpartum visit before 1 January 2027 may be billed with "
                             "the current codes, the global codes, 59425 and 59426 included; plans may not require "
                             "E/M codes in place of the bundled codes for dates of service before 1 January 2027.",
              "prenatal_visits_2027_deliveries": "From 1 September 2026, E/M visits (99202-99215) with modifier TH "
                                                 "are encouraged for the first prenatal visit and for prenatal visits "
                                                 "when the delivery or the postpartum visit is expected after 1 "
                                                 "January 2027, with the weeks of gestation coded.",
              "not_addressed": "How to bill the delivery of a pregnancy whose postpartum visit falls after 1 January "
                               "2027.",
              "same_policy_as": "payer-ncmedicaid-maternity-2027"},
     "precedence": 5},
    # What each code line on a claim rests on, besides the guideline sections above: the CC/MCC lists, the procedure
    # code set, and the CPT and HCPCS services (each tied to the release the registry already holds).
    {"rule_id": "MSDRG-CC-MCC", "kind": "coding", "module": "inpatient", "owner": "HIM coding",
     "title": "A secondary diagnosis on the CC or MCC list may raise the DRG's severity unless the principal "
              "diagnosis excludes it",
     "versions": [("FY2027", "ccmcc-v44")],
     "citation": "CMS FY 2027 IPPS/LTCH PPS final rule, Table 6I (complete MCC list), Table 6J (complete CC list) and "
                 "Table 6K (complete list of CC exclusions), MS-DRG v44. "
                 "https://www.cms.gov/files/zip/fy2027-ipps-fr-tables-6a-6k.zip",
     "body": {"lists": {"mcc": "Table 6I", "cc": "Table 6J", "exclusions": "Table 6K"},
              "rule": "A CC or MCC that the principal diagnosis excludes doesn't count toward severity."}},
    {"rule_id": "GL-PCS-PROCEDURES", "kind": "coding", "module": "inpatient", "owner": "HIM coding",
     "title": "Code each procedure from its ICD-10-PCS table: section, body system, root operation, body part, "
              "approach, device and qualifier",
     "versions": [("FY2027", "icd10pcs-fy2027")],
     "citation": "ICD-10-PCS Official Guidelines for Coding and Reporting FY2027: conventions (A), Medical and "
                 "Surgical section guidelines (B) and Obstetrics section guidelines (C1, procedures on the products "
                 "of conception code to the Obstetrics section)",
     "body": {"sections": {"0": "Medical and Surgical", "1": "Obstetrics", "3": "Administration"},
              "obstetrics": "Procedures on the products of conception code to the Obstetrics section (C1)."}},
    {"rule_id": "CPT-HCPCS-CODE-SET", "kind": "coding", "module": "outpatient", "owner": "Charge integrity",
     "title": "Report the CPT or HCPCS code that describes the documented service, valid on the date of service",
     "versions": [("CY2026", "cpt-2026")],
     "citation": "AMA CPT 2026 code set (select the code that identifies the service performed) and the CMS HCPCS "
                 "Level II October 2026 file; drug units follow the dose in the code's descriptor",
     "body": {"units": "A drug code's units are the dose given divided by the dose in its descriptor."}},
    {"rule_id": "ANES-BASE-TIME", "kind": "coding", "module": "profee", "owner": "Professional coding",
     "title": "Anesthesia pays base units plus time units, the minutes divided by 15, times the anesthesia conversion "
              "factor",
     "versions": [("CY2026", "pfs-cy2026")],
     "citation": "Medicare Claims Processing Manual (Pub. 100-04), Chapter 12, Section 50 (anesthesiologist "
                 "services: base units, anesthesia time, modifier AA); CY2026 anesthesia conversion factors by "
                 "locality (ANES2026)",
     "body": {"base_units": {"01400": 4, "01967": 5, "01968": 2}, "time_unit_minutes": 15,
              "personally_performed": "AA"}},
    {"rule_id": "OB-GLOBAL-2026", "kind": "coding", "module": "births", "owner": "Women's services billing",
     "title": "The global obstetric package bills routine prenatal visits, the delivery and routine postpartum care "
              "as one service",
     "versions": [("CPT2026", "CPT-2026")],
     "citation": "CPT 2026 Maternity Care and Delivery guidelines (global obstetric codes 59400, 59510, 59610, 59618) "
                 "and the Category II code 0500F for the initial prenatal care visit",
     "body": {"global_codes": ["59400", "59510", "59610", "59618"], "initial_visit": "0500F"}},
    {"rule_id": "EM-NEWBORN", "kind": "coding", "module": "profee", "owner": "Professional coding",
     "title": "Normal newborn care: the first day, each later day, and the discharge day",
     "versions": [("CPT2026", "CPT-2026")],
     "citation": "CPT 2026 E/M guidelines, newborn care services (99460 the first day, 99462 each later day) and "
                 "hospital discharge day management (99238, 99239)",
     "body": {"first_day": "99460", "later_day": "99462", "discharge": ["99238", "99239"]}},
    {"rule_id": "OPPS-FACILITY-ED-LEVEL", "kind": "coding", "module": "outpatient", "owner": "Charge integrity",
     "title": "The hospital reports its emergency visit level under its own facility guidelines",
     "versions": [("CY2026", "opps-cy2026")],
     "citation": "Medicare Claims Processing Manual (Pub. 100-04), Chapter 4, Section 160 (clinic and emergency "
                 "visits under the OPPS: each hospital's own guidelines for visit levels); CY2026 OPPS",
     "body": {"codes": ["99281", "99282", "99283", "99284", "99285"]}},
    {"rule_id": "OPPS-OBSERVATION-HOURS", "kind": "coding", "module": "outpatient", "owner": "Charge integrity",
     "title": "Observation is reported in hours with G0378, from the start of observation care under the "
              "physician's order to its end",
     "versions": [("CY2026", "opps-cy2026")],
     "citation": "Medicare Claims Processing Manual (Pub. 100-04), Chapter 4, Section 290.2.2 (reporting hours of "
                 "observation, HCPCS G0378 per hour); CY2026 OPPS comprehensive observation APC 8011",
     "body": {"code": "G0378", "unit": "hour",
              "start": "the clock time in the record when observation care began under the physician's order",
              "end": "when observation care is complete: it may include follow-up care after the discharge order, "
                     "but not time spent waiting for a ride home",
              "carve_out": "time for a separately billed procedure that has active monitoring (a colonoscopy, "
                           "chemotherapy) comes out of the hours",
              "rounding": "to the nearest hour",
              "date": "observation that spans midnight is one line, dated the day observation began"}},
]

CPT_VERSIONS = [
    {"version_id": "CPT-2026", "family": "em_guideline", "label": "CPT 2026 E/M and maternity guidelines",
     "valid_from": "2026-01-01", "valid_to": "2027-01-01", "published_on": "2025-09-11",
     "notes": "The guidelines in the CPT 2026 code set (AMA), cited by name only."},
    {"version_id": "CPT-2027", "family": "em_guideline", "label": "CPT 2027 E/M and maternity guidelines",
     "valid_from": "2027-01-01", "valid_to": "2028-01-01", "published_on": "2026-09-09",
     "source_url": "https://www.ama-assn.org/practice-management/cpt/cpt-2027-maternity-care-services-code-changes",
     "notes": "The guidelines in the CPT 2027 code set (AMA), cited by name only."},
]


def _cite(fy: str, sections: list[str]) -> str:
    return f"ICD-10-CM Official Guidelines for Coding and Reporting {fy}, Sections {', '.join(sections)}. {GL_URL[fy]}"


def seed(con=None) -> dict:
    from ccc import rules  # noqa: PLC0415

    n = {"rules": 0, "versions": 0}
    with db.use(con, write=True) as c:
        for v in CPT_VERSIONS:
            cur = rules.get_version(v["version_id"], c)
            if cur and cur["family"] != v["family"]:
                continue
            rules.add_version(v["version_id"], con=c, **{k: v[k] for k in v if k != "version_id"})
            n["versions"] += 1
        for rid, kind, module, title, sections, body in GUIDELINES:
            rules.add_rule(rid, kind, module, title, "HIM coding", _cite("FY2027", sections), con=c)
            for fy, status in (("FY2026", "retired"), ("FY2027", "live")):
                rules.add_rule_version(rid, fy, GL[fy], {**body, "citation": {"text": _cite(fy, sections),
                                                                               "sections": sections}},
                                       status=status, change_note="Same rule in both years." if fy == "FY2027" else
                                       "First version in the registry.", approved_by="Coding policy committee (Simulated)",
                                       con=c)
            n["rules"] += 1
        for r in OTHER:
            rules.add_rule(r["rule_id"], r["kind"], r["module"], r["title"], r["owner"], r["citation"], con=c)
            last = len(r["versions"]) - 1
            for i, (ver, vid) in enumerate(r["versions"]):
                if not rules.get_version(vid, c):
                    continue
                rules.add_rule_version(r["rule_id"], ver, vid, {**r["body"], "citation": r["citation"]},
                                       status="live", precedence=r.get("precedence", 0),
                                       change_note="First version in the registry." if i == 0 else
                                       "Same rule for the next code set year." if i == last else None,
                                       approved_by="Coding policy committee (Simulated)", con=c)
            n["rules"] += 1
    return n
