"""Edits as rules: procedure pairs and units (citing the public NCCI policy manual, never the licensed tables), the
multiple endoscopy payment rule, outpatient setting rules, the two-midnight status rule and payer policies.

Each entry is written into the registry by seed(); the bodies are our own short restatements with their citations.
"""
from __future__ import annotations

NCCI_MANUAL_URL = "https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits/medicare-ncci-policy-manual"

VERSIONS = [
    {"version_id": "NCCI-PM-2026", "family": "ncci", "label": "NCCI Policy Manual 2026", "valid_from": "2026-01-01",
     "valid_to": "2027-01-01", "source_url": NCCI_MANUAL_URL,
     "notes": "Medicare NCCI Policy Manual for Medicare Services, effective 1 January 2026. Cited by chapter and "
              "section; the edit tables themselves aren't downloaded."},
    {"version_id": "NCCI-PM-2027", "family": "ncci", "label": "NCCI Policy Manual 2027", "valid_from": "2027-01-01",
     "valid_to": "2028-01-01", "source_url": NCCI_MANUAL_URL,
     "notes": "Medicare NCCI Policy Manual for Medicare Services, effective 1 January 2027."},
    {"version_id": "CMS-4201-F", "family": "status_rule", "label": "CMS-4201-F (two-midnight for MA)",
     "valid_from": "2024-01-01", "published_on": "2023-04-12",
     "source_url": "https://www.federalregister.gov/documents/2023/04/12/2023-07115/",
     "notes": "CY2024 Medicare Advantage final rule (CMS-4201-F): MA plans follow 42 CFR 412.3 (two-midnight) for "
              "inpatient admission decisions, 42 CFR 422.101(b)(2)."},
    {"version_id": "CMS-PFS-MULT-ENDO", "family": "pricing_rule", "label": "PFS multiple endoscopy rule",
     "valid_from": "2026-01-01",
     "source_url": "https://www.cms.gov/medicare/payment/fee-schedules/physician/pfs-relative-value-files",
     "notes": "Relative value file indicator MULT PROC 3 with an ENDO BASE code: the highest-valued endoscopy is paid "
              "in full and each other endoscopy in the family pays its value minus the base endoscopy's."},
]

RULES: list[dict] = [
    {"rule_id": "NCCI-CH4-E6", "kind": "edit", "module": "profee", "owner": "Professional coding",
     "title": "Chondroplasty is included in an arthroscopy of the same knee and isn't separately payable",
     "version": "2026", "version_id": "NCCI-PM-2026",
     "citation": "Medicare NCCI Policy Manual, Chapter IV (Surgery: Musculoskeletal System, CPT 20000-29999), "
                 "Section E (Arthroscopy), paragraph 6, effective 1 January 2026",
     "body": {"column1": ["29866", "29867", "29868", "29870", "29871", "29873", "29874", "29875", "29876", "29879",
                          "29880", "29881", "29882", "29883", "29884", "29885", "29886", "29887", "29888", "29889"],
              "column2": ["29877"],
              "same": "knee (the same RT or LT on both lines)",
              "modifier_bypass": "only for a different knee; 59, XS or XU on the same knee don't apply",
              "statement": "Meniscectomy codes 29880 and 29881 include chondroplasty in any compartment of the same "
                           "knee, and 29877 isn't reported with another knee arthroscopy of the same knee.",
              "action": "remove the column 2 line"}},
    {"rule_id": "NCCI-CH6-ENDOSCOPY", "kind": "edit", "module": "profee", "owner": "Professional coding",
     "title": "A diagnostic endoscopy isn't reported with a surgical endoscopy of the same family",
     "version": "2026", "version_id": "NCCI-PM-2026",
     "citation": "Medicare NCCI Policy Manual, Chapter VI (Digestive System, CPT 40000-49999), endoscopic services; "
                 "Chapter I general correct coding policy, effective 1 January 2026",
     "body": {"rule": "the base (diagnostic) endoscopy named in the relative value file's ENDO BASE column is included "
                      "in a surgical endoscopy of its family on the same date", "action": "remove the base line"}},
    {"rule_id": "NCCI-CH11-B8", "kind": "edit", "module": "outpatient", "owner": "Revenue integrity",
     "title": "An E/M service reported with drug administration carries modifier 25",
     "version": "2026", "version_id": "NCCI-PM-2026",
     "citation": "NCCI Policy Manual for Medicare Services, Chapter XI, Section B.8: an E/M service reported with "
                 "drug administration needs modifier 25 when it is significant and separately identifiable",
     "body": {"em": ["99281", "99282", "99283", "99284", "99285", "G0380", "G0381", "G0382", "G0383", "G0384"],
              "drug_administration": "96360-96379", "modifier": "25",
              "statement": "The E/M line beside an infusion or injection line on the same date takes modifier 25 when "
                           "the visit is significant and separately identifiable; the MAR's start and stop times and "
                           "their order decide the initial (96365) and sequential (96367) codes.",
              "action": "add modifier 25 to the E/M line"}},
    {"rule_id": "NCCI-UNITS-PER-DAY", "kind": "edit", "module": "profee", "owner": "Professional coding",
     "title": "Once-per-date services billed with more than one unit",
     "version": "2026", "version_id": "NCCI-PM-2026",
     "citation": "Medicare NCCI Policy Manual, Chapter I, Section V (medically unlikely edits), effective "
                 "1 January 2026; CPT 2027 maternity guidelines (labor management once per calendar date)",
     "body": {"once_per_date": ["99281", "99282", "99283", "99284", "99285", "99202", "99203", "99204", "99205",
                                "99211", "99212", "99213", "99214", "99215", "99221", "99222", "99223", "99231",
                                "99232", "99233", "99238", "99239", "59080", "59081", "59082", "59083"],
              "action": "reduce to one unit"}},
    {"rule_id": "PRICING-MULTI-ENDOSCOPY", "kind": "pricing", "module": "profee", "owner": "Revenue integrity",
     "title": "Multiple endoscopies in one family pay the highest in full and the others minus the base",
     "version": "2026", "version_id": "CMS-PFS-MULT-ENDO",
     "citation": "CMS physician fee schedule relative value file, MULT PROC indicator 3 and ENDO BASE column",
     "body": {"indicator": "3", "pay": "highest-valued endoscopy in full; each other in the family at its value minus "
                                        "the base endoscopy's value; nothing for the base itself"}},
    {"rule_id": "OUTPATIENT-NO-POA", "kind": "setting", "module": "outpatient", "owner": "HIM coding",
     "title": "Outpatient claims carry no present-on-admission indicators", "version": "FY2027",
     "version_id": "ICD10CM-GUIDELINES-FY2027",
     "citation": "ICD-10-CM Official Guidelines FY2027, Appendix I (POA applies to inpatient admissions)",
     "body": {"settings": ["emergency", "observation", "outpatient_surgery", "clinic"], "action": "no POA indicator"}},
    {"rule_id": "STATUS-TWO-MIDNIGHT", "kind": "setting", "module": "status", "owner": "Utilization management",
     "title": "Inpatient admission when the physician expects care across two midnights", "version": "2024",
     "version_id": "CMS-4201-F",
     "citation": "42 CFR 412.3(d)(1), applied to Medicare Advantage by 42 CFR 422.101(b)(2) (CMS-4201-F, effective "
                 "1 January 2024)",
     "body": {"benchmark": "a reasonable expectation at the time of the decision of medically necessary care across "
                           "two midnights", "observation_fits": "expected stay under two midnights",
              "applies_to": ["medicare", "medicare_advantage"]}},
]
BY_RULE = {r["rule_id"]: r for r in RULES}

# CC.PP.073 lives once in the payer-policy seed (ccc/profile/payer_list.py, rule PAYER-CCH-SEPSIS). E1 read the PDF and
# adds what it checked; the copy both seeds once held is removed from the registry.
POLICY_CHECKED = {"CC.PP.073-2025-11": {
    "source_sha256": "d3789d71fa258434937edad7e1dae003bd27d824b5d9ce9061577de281154fdd",
    "notes": "Payment Policy: Sepsis Diagnosis, CC.PP.073, posted 26 February 2026 with Last Review Date 11/2025 as "
             "printed. Read from the plan's PDF on 14 December 2026."}}
RETIRED = {"rules": ["payer-cch-sepsis-cc-pp-073"], "versions": ["policy-cch-cc-pp-073-2026-02"]}
