"""What the registry starts with: the FY2027 MS-DRG weight clocks, ICD-10-CM guideline rules and the query template.

seed() is idempotent. Clock fields (valid, recorded, superseded, deployed) are always written; descriptive fields
(source_url, source_sha256, notes) only fill gaps, so a loader that recorded the file it downloaded (F1c's Table 5,
for instance) keeps its URL and hash.

Every guideline section and page below was checked against the PDFs on 14 December 2026: the FY2026 and FY2027
ICD-10-CM Official Guidelines have the same section numbers and pages for these rules, and the same wording apart from
editorial changes in Appendix I. Publication dates are the PDFs' last-modified dates.
"""
from __future__ import annotations

import copy
import json
import logging
from typing import Any

from ccc import db, paths
from ccc.rules import query as q
from ccc.rules import registry as r

log = logging.getLogger("ccc.rules.seeds")

FR_URL = ("https://www.federalregister.gov/documents/2026/08/04/2026-15833/"
          "medicare-program-hospital-inpatient-prospective-payment-systems-for-acute-care-hospitals-ipps-and")
CN_URL = ("https://www.federalregister.gov/documents/2026/09/29/2026-19946/"
          "medicare-program-hospital-inpatient-prospective-payment-systems-for-acute-care-hospitals-ipps-and")
GL = {
    "FY2026": {"version_id": "ICD10CM-GUIDELINES-FY2026", "valid_from": "2025-10-01", "valid_to": "2026-10-01",
               "published_on": "2025-07-10",
               "url": "https://www.cms.gov/files/document/fy-2026-icd-10-cm-coding-guidelines.pdf",
               "sha256": "2e87b3b088d6032edf6cda8c946cf342619df0c07237055a0e3be68410a0c267"},
    "FY2027": {"version_id": "ICD10CM-GUIDELINES-FY2027", "valid_from": "2026-10-01", "valid_to": "2027-10-01",
               "published_on": "2026-06-08",
               "url": "https://www.cms.gov/files/document/fy-2027-icd-10-cm-coding-guidelines.pdf",
               "sha256": "1f0065b609b678e98f85bf047b3b012c6a88ba3222e42be2f2435889e05738ab"},
}
QUERY_VERSION_ID = "AHIMA-ACDIS-QUERY-2026"
QUERY_SHA256 = "ace2fc1df73959b3742b74f05a6389f6949e18b6588ef6cd0b2b459e057b81e9"
QUERY_POLICY_ID = "CCC-QUERY-POLICY-2026-12-16"  # this product's query policy: the post-bill exception
POST_BILL_APPROVER = "Project orchestrator, for the product owner"
APPROVER = "Coding policy committee (Simulated)"

VERSIONS: list[dict] = [
    {"version_id": "CMS-1849-FR", "family": "msdrg_weights", "label": "CMS-1849-FR", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "published_on": "2026-08-04", "recorded_at": "2026-08-04",
     "superseded_at": "2026-09-29", "source_url": FR_URL,
     "notes": "FY2027 IPPS final rule (Federal Register 2026-15833): MS-DRG v44 relative weights, Table 5."},
    {"version_id": "CMS-1849-CN", "family": "msdrg_weights", "label": "CMS-1849-CN", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "published_on": "2026-09-29", "recorded_at": "2026-09-29", "source_url": CN_URL,
     "notes": "FY2027 IPPS correction notice (Federal Register 2026-19946): corrected MS-DRG v44 relative weights "
              "for discharges from 1 October 2026."},
    *[{"version_id": g["version_id"], "family": "coding_guideline", "label": fy, "valid_from": g["valid_from"],
       "valid_to": g["valid_to"], "published_on": g["published_on"], "recorded_at": g["published_on"],
       "source_url": g["url"], "source_sha256": g["sha256"],
       "notes": f"ICD-10-CM Official Guidelines for Coding and Reporting {fy}. Publication date from the PDF's metadata."}
      for fy, g in GL.items()],
    {"version_id": QUERY_VERSION_ID, "family": "query_practice", "label": "2026 update", "valid_from": "2026-08-18",
     "published_on": "2026-08-18", "recorded_at": "2026-08-18", "source_url": q.BRIEF_URL, "source_sha256": QUERY_SHA256,
     "notes": "AHIMA and ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 Update), which replaces the "
              "2022 version. Publication date from the PDF's metadata."},
    {"version_id": QUERY_POLICY_ID, "family": "query_practice", "label": "Query policy: post-bill exception",
     "valid_from": "2026-12-15", "published_on": "2026-12-16", "recorded_at": "2026-12-16",
     "source_url": q.BRIEF_2022_URL, "source_sha256": q.BRIEF_2022_SHA256,
     "notes": "House rule approved 16 December 2026 by the project orchestrator for the product owner, at E2's request, "
              "for queries from 15 December 2026. After the final bill one query may go out when the visit's own "
              "recording contradicts or adds to its signed note: to the note's signer, never in a campaign or batch, "
              "non-leading with Other and Clinically undetermined, and the claim corrected whichever way the answer "
              "goes. Basis: AHIMA/ACDIS 2022 update, Query Policies and Procedures, Timing of Queries (p.14), and the "
              "2026 update, XIII.IV (p.28), which leave post-bill queries to organizational policy. Everything else "
              "keeps the rule of no queries after the final bill."},
]
SUPERSESSIONS = [("CMS-1849-FR", "CMS-1849-CN", "2026-09-29")]
DEPLOYMENTS = [{"system_id": paths.DEFAULT_SYSTEM, "version_id": "CMS-1849-CN", "deployed_on": "2026-10-09",
                "notes": "The correction's weights loaded into the pricer on 9 October 2026 (Simulated)."}]

_CLOCK_FIELDS = ("family", "label", "valid_from", "valid_to", "published_on", "recorded_at", "superseded_at")
_INFO_FIELDS = ("source_url", "source_sha256", "notes")


# --- guideline rules ----------------------------------------------------------------------------------------------
def _cite(fy: str, sections: dict[str, int]) -> dict:
    g = GL[fy]
    return {"document": f"ICD-10-CM Official Guidelines for Coding and Reporting {fy}", "url": g["url"],
            "sections": list(sections), "pages": sections}


def _cite_text(fy: str, sections: dict[str, int]) -> str:
    parts = ", ".join(f"Section {s} (p.{p})" if not s.startswith("Appendix") else f"{s} (p.{p})" for s, p in sections.items())
    return f"ICD-10-CM Official Guidelines for Coding and Reporting {fy}, {parts}. {GL[fy]['url']}"


GUIDELINE_RULES: list[dict] = [
    {
        "rule_id": "GL-PROVIDER-DOCUMENTATION", "kind": "coding", "module": "all", "owner": "HIM coding",
        "title": "Code a diagnosis only from the provider's documentation",
        "sections": {"I.A.19": 12, "I.B.14": 15, "III.B": 111},
        "body": {
            "diagnosis_from": "The diagnostic statement of the patient's provider: a physician or other qualified "
                              "healthcare practitioner legally accountable for establishing the diagnosis.",
            "provider_statement_suffices": True,
            "clinical_criteria": "Code assignment rests on the provider's statement that the condition exists, not on "
                                 "the clinical criteria the provider used. Conflicting documentation goes to a query.",
            "abnormal_findings": "Abnormal laboratory, imaging and pathology results aren't coded unless the provider "
                                 "indicates their clinical significance. When further tests or treatment were ordered, "
                                 "ask the provider.",
            "other_clinician_items": ["BMI", "depth of non-pressure chronic ulcers", "pressure ulcer stage",
                                      "coma scale", "NIH stroke scale", "social determinants of health (Chapter 21)",
                                      "laterality", "blood alcohol level", "underimmunization status",
                                      "firearm injury intent"],
            "other_clinician_note": "These items may come from other clinicians' notes. The associated diagnosis must "
                                    "be documented by the provider.",
            "provider_note_kinds": ["hp", "progress", "consult", "op", "procedure", "discharge", "ed", "clinic",
                                    "delivery", "anesthesia", "addendum"],
            "indicator_sources": ["flowsheet", "lab", "mar", "orders", "nursing", "dietitian", "transcript"],
            "on_conflict": "query",
            "house_rules": ["Only signed notes support a code; an unsigned note waits for its signature.",
                            "Ambient transcripts are clinical indicators. They can start a query and never produce "
                            "a code."],
        },
        "tests": [
            {"test_id": "c5-blood-loss-anemia-indicators", "case_ref": "c5-births",
             "input": {"indicators": ["hemoglobin 11.2 to 8.4 g/dL", "QBL 1,250 mL", "1 unit of red cells"],
                       "provider_statement": None},
             "expected": {"code": None, "action": "query"}},
            {"test_id": "c4-transcript-kidney-disease", "case_ref": "c4-clinic",
             "input": {"source": "transcript", "text": "my kidney doctor said stage 3", "signed_assessment": ["hypertension", "type 2 diabetes"]},
             "expected": {"code": None, "action": "query"}},
            {"test_id": "c1-encephalopathy-in-progress-note", "case_ref": "c1-medicine",
             "input": {"source": "progress", "signed": True, "statement": "acute metabolic encephalopathy"},
             "expected": {"supports_code": True}},
        ],
    },
    {
        "rule_id": "GL-UNCERTAIN-INPATIENT", "kind": "setting", "module": "all", "owner": "HIM coding",
        "title": "Inpatient stays code an uncertain diagnosis at discharge as if it existed",
        "sections": {"II.H": 109, "III.C": 111},
        "body": {
            "settings": ["inpatient", "obstetric_inpatient", "newborn"],
            "facility_types": ["short-term acute care", "long-term care", "psychiatric"],
            "when": "The diagnosis documented at the time of discharge is qualified as uncertain.",
            "terms": ["probable", "suspected", "likely", "questionable", "possible", "still to be ruled out",
                      "compatible with", "consistent with"],
            "similar_terms": True,
            "action": "code_as_established",
            "action_text": "Code the condition as if it existed or was established.",
            "basis": "The diagnostic workup, arrangements for further workup or observation, and the initial "
                     "therapeutic approach that correspond most closely with the established diagnosis.",
        },
        "tests": [
            {"test_id": "c2-what-if-inpatient", "case_ref": "c2-emergency",
             "input": {"setting": "inpatient", "discharge_statement": "suspected community-acquired pneumonia"},
             "expected": {"code_as_established": True}},
        ],
    },
    {
        "rule_id": "GL-UNCERTAIN-OUTPATIENT", "kind": "setting", "module": "all", "owner": "HIM coding",
        "title": "Emergency, observation, outpatient and clinic visits code the symptoms of an uncertain diagnosis",
        "sections": {"IV.H": 114},
        "body": {
            "settings": ["emergency", "observation", "outpatient_surgery", "clinic"],
            "applies_to": "Hospital-based outpatient services (emergency, observation, outpatient surgery) and "
                          "provider-based office visits.",
            "terms": ["probable", "suspected", "questionable", "rule out", "compatible with", "consistent with",
                      "working diagnosis"],
            "similar_terms": True,
            "action": "code_highest_certainty",
            "action_text": "Don't code the uncertain diagnosis. Code the condition to the highest degree of certainty "
                           "for the visit, such as symptoms, signs, abnormal test results or another reason for the visit.",
        },
        "tests": [
            {"test_id": "c2-observation-suspected-pneumonia", "case_ref": "c2-emergency",
             "input": {"setting": "observation", "statement": "suspected community-acquired pneumonia",
                       "signs": ["cough", "fever"]},
             "expected": {"code_as_established": False, "code": "signs and symptoms",
                          "finding": "invalid_for_setting", "direction": "down"}},
        ],
    },
    {
        "rule_id": "GL-CH15-IN-CHILDBIRTH", "kind": "coding", "module": "births", "owner": "HIM coding",
        "title": "A delivery admission takes the \"in childbirth\" code when the category has one",
        "sections": {"I.C.15.a.3": 63},
        "body": {
            "when": "Delivery occurs during the current admission.",
            "action": "Assign the \"in childbirth\" code when the obstetric complication has one; when it doesn't, "
                      "assign the code for the current trimester.",
            "label_match": "complicating childbirth",
            "trimester_basis": "The provider's documentation of the trimester or number of weeks for the current "
                               "admission.",
            "example": {"documented": "preeclampsia with severe features, delivered this admission",
                        "wrong": "O1413", "right": "O1414"},
        },
        "tests": [
            {"test_id": "c5-severe-preeclampsia-delivered", "case_ref": "c5-births",
             "input": {"delivered_this_admission": True, "billed": "O1413"},
             "expected": {"code": "O1414", "finding": "invalid_for_setting", "direction": "down"}},
        ],
    },
    {
        "rule_id": "GL-CH15-OUTCOME-OF-DELIVERY", "kind": "coding", "module": "births", "owner": "HIM coding",
        "title": "Every delivery carries a Z37 outcome of delivery code on the mother's record",
        "sections": {"I.C.15.b.5": 65, "I.C.15.n": 68},
        "body": {
            "when": "A delivery occurred during the admission.",
            "require_category": "Z37",
            "record": "maternal",
            "not_on": ["newborn record", "later records"],
            "with_o80": "Z370",
            "action": "Include a code from category Z37 on the mother's delivery record, and never on the newborn's "
                      "record or a later record.",
        },
        "tests": [
            {"test_id": "delivery-without-z37", "case_ref": None,
             "input": {"delivery": True, "codes": ["O80"]}, "expected": {"missing_category": "Z37"}},
        ],
    },
    {
        "rule_id": "GL-CH15-O80-ALONE", "kind": "coding", "module": "births", "owner": "HIM coding",
        "title": "O80 stands alone as principal diagnosis, with Z37.0 as the only outcome",
        "sections": {"I.C.15.n": 68},
        "body": {
            "code": "O80",
            "when": "A full-term normal delivery of a single healthy infant with no complication before, during or "
                    "after the delivery in this episode.",
            "principal_only": True,
            "no_other_chapter_15": True,
            "only_outcome": "Z370",
            "other_chapters": "Codes from other chapters may be added when they are unrelated to the pregnancy and "
                              "don't complicate it.",
            "resolved_antepartum": "O80 may be used when a complication earlier in the pregnancy is no longer present "
                                   "at the delivery admission.",
        },
        "tests": [
            {"test_id": "o80-with-chapter-15", "case_ref": None,
             "input": {"codes": ["O80", "O1414", "Z370"]}, "expected": {"valid": False}},
            {"test_id": "o80-twins", "case_ref": None,
             "input": {"codes": ["O80", "Z372"]}, "expected": {"valid": False}},
        ],
    },
    {
        "rule_id": "GL-CH15-MATERNAL-RECORD", "kind": "coding", "module": "births", "owner": "HIM coding",
        "title": "Chapter 15 codes belong on the mother's record, never the newborn's",
        "sections": {"I.C.15.a.2": 63},
        "body": {"codes": "O00-O9A", "record": "maternal", "never_on": "newborn record"},
        "tests": [
            {"test_id": "newborn-with-o-code", "case_ref": "c5-births",
             "input": {"record": "newborn", "codes": ["Z3801", "O1414"]}, "expected": {"valid": False}},
        ],
    },
    {
        "rule_id": "GL-POA", "kind": "coding", "module": "all", "owner": "HIM coding",
        "title": "Present on admission indicators for inpatient claims",
        "sections": {"Appendix I": 116},
        "body": {
            "settings": ["inpatient", "obstetric_inpatient", "newborn"],
            "values": {"Y": "Present at the time of inpatient admission.",
                       "N": "Not present at the time of inpatient admission.",
                       "U": "The documentation is insufficient to determine whether it was present on admission.",
                       "W": "The provider can't clinically determine whether it was present on admission."},
            "exempt": "Leave the indicator blank for codes on the CDC exempt list, the only case where it may be blank.",
            "exempt_list_url": "https://www.cdc.gov/nchs/icd/icd-10-cm/files.html",
            "admission_moment": "The order for inpatient admission. Conditions that develop in the emergency "
                                "department, observation or outpatient surgery before it count as present on "
                                "admission.",
            "basis": "Documentation from any provider involved in the patient's care; query the provider when it "
                     "is unclear.",
            "u_sparingly": "Assign U only in limited circumstances; query the provider instead when you can.",
            "rules": [
                {"id": "diagnosed_before", "assign": "Y", "when": "The condition was diagnosed before the admission."},
                {"id": "found_after", "assign": "Y",
                 "when": "The condition was diagnosed during the stay and was clearly present before admission."},
                {"id": "uncertain_at_discharge", "assign": "Y|N",
                 "when": "A possible, probable, suspected or rule-out final diagnosis takes Y when it rests on findings "
                         "present at admission and N when it rests on findings that weren't."},
                {"id": "chronic", "assign": "Y", "when": "A chronic condition, even when diagnosed after admission."},
                {"id": "multiple_concepts", "assign": "N",
                 "when": "A code with several clinical concepts where at least one wasn't present on admission."},
                {"id": "infection_organism", "assign": "Y",
                 "when": "An infection present on admission whose organism is identified later."},
                {"id": "obstetric", "assign": "Y|N",
                 "when": "An obstetric condition takes its indicator from whether it was present at admission; "
                         "delivering during the stay doesn't change that. A postpartum hemorrhage during the stay is N."},
                {"id": "perinatal", "assign": "Y",
                 "when": "A newborn's condition present at birth or developed in utero, including during delivery."},
                {"id": "congenital", "assign": "Y", "when": "A congenital condition (Q00-Q99 are on the exempt list)."},
                {"id": "external_cause", "assign": "Y|N",
                 "when": "An external cause takes Y when it happened before admission and N when during the stay."},
            ],
        },
        "tests": [
            {"test_id": "c5-postpartum-hemorrhage", "case_ref": "c5-births",
             "input": {"condition": "postpartum hemorrhage from uterine atony at cesarean", "present_at_admission": False},
             "expected": {"poa": "N"}},
            {"test_id": "c5-severe-preeclampsia", "case_ref": "c5-births",
             "input": {"condition": "preeclampsia with severe features at admission", "present_at_admission": True},
             "expected": {"poa": "Y"}},
        ],
        "notes": {"FY2027": "Same rule as FY2026. Appendix I has editorial wording changes only."},
    },
]

# --- the query template -------------------------------------------------------------------------------------------
_GOOD_QUERY = {
    "title": "CDI provider query - hemoglobin after delivery",
    "question": "Hemoglobin fell after the cesarean delivery. Please clarify the clinical significance of these "
                "findings, based on your medical judgment.",
    "format": "multiple_choice",
    "condition": "acute blood loss anemia",
    "new_diagnosis": True,
    "options": ["Acute blood loss anemia", "Expected blood loss without anemia", "Other (please specify)",
                "Clinically undetermined"],
    "indicators": [{"text": "Hemoglobin 11.2 g/dL before delivery, 8.4 g/dL on postpartum day 1", "source": "lab"},
                   {"text": "Quantitative blood loss 1,250 mL", "source": "delivery flowsheet"},
                   {"text": "1 unit of red cells transfused", "source": "MAR"}],
    "sent_ts": "2026-12-10T10:00:00", "final_ts": None,
}


def _variant(**changes: Any) -> dict:
    out = copy.deepcopy(_GOOD_QUERY)
    out.update(changes)
    return out


QUERY_TESTS = [
    {"test_id": "c5-compliant", "case_ref": "c5-births", "input": _GOOD_QUERY, "expected": {"violations": []}},
    {"test_id": "c4-clinic-same-day", "case_ref": "c4-clinic",
     "input": {"title": "Provider query - kidney function and leg swelling",
               "question": "The visit recording mentions the points below. Please clarify the diagnoses, if any, "
                           "that you assessed today.",
               "format": "multiple_choice", "condition": "chronic kidney disease stage 3", "new_diagnosis": True,
               "options": ["Chronic kidney disease, stage 3", "Not clinically supported", "Other (please specify)",
                           "Clinically undetermined"],
               "indicators": [{"text": "Patient reports her nephrologist told her she has stage 3 kidney disease",
                               "source": "ambient transcript"},
                              {"text": "New leg swelling and breathlessness reported", "source": "ambient transcript"}],
               "sent_ts": "2026-12-08T15:40:00", "final_ts": None},
     "expected": {"violations": []}},
    {"test_id": "yes-no-new-diagnosis", "case_ref": None,
     "input": _variant(format="yes_no", options=["Yes", "No", "Other (please specify)", "Clinically undetermined"]),
     "expected": {"violations": ["yes_no_new_diagnosis"]}},
    {"test_id": "missing-open-options", "case_ref": None,
     "input": _variant(options=["Acute blood loss anemia", "Expected blood loss without anemia"]),
     "expected": {"violations": ["missing_other", "missing_undetermined"]}},
    {"test_id": "mentions-payment", "case_ref": None,
     "input": _variant(question="Documenting anemia adds a CC and raises the DRG payment. Please clarify."),
     "expected": {"violations": ["mentions_payment_or_quality"]}},
    {"test_id": "leading-title", "case_ref": None,
     "input": _variant(title="Query for acute blood loss anemia"), "expected": {"violations": ["leading_title"]}},
    {"test_id": "no-indicators", "case_ref": None, "input": _variant(indicators=[]),
     "expected": {"violations": ["missing_indicators"]}},
    {"test_id": "sent-after-final", "case_ref": None, "input": _variant(final_ts="2026-12-09T12:00:00"),
     "expected": {"violations": ["after_final"]}},
    {"test_id": "addendum-campaign", "case_ref": None, "input": _variant(campaign=True),
     "expected": {"violations": ["addendum_campaign"]}},
]

# After the bill, a visit whose recording disagrees with its signed note (template 2026.1).
POST_BILL_QUERY = {
    "title": "CDI provider query - tobacco use",
    "question": "The visit recording and the signed pre-op note describe tobacco use differently. Please clarify the "
                "patient's current tobacco use, based on your clinical judgment.",
    "format": "multiple_choice",
    "condition": "nicotine dependence",
    "new_diagnosis": False,
    "options": ["Current tobacco use, cigarettes", "Former tobacco use", "Other (please specify)",
                "Clinically undetermined"],
    "indicators": [{"text": "In the visit recording the patient says he still smokes a few cigarettes a day",
                    "source": "visit recording, turn 14", "ref": "transcript:pre-op-t01#turn:14"},
                   {"text": "The signed pre-op note records a former smoker", "source": "signed pre-op note",
                    "ref": "note:pre-op-n01"}],
    "drafted_ts": "2026-12-15T10:00:00", "final_ts": "2026-11-02T09:00:00", "campaign": False,
    "to": {"prov_id": "P-SIM-0101"},
    "post_bill": {"reason": "record_conflict", "note_signer": "P-SIM-0101", "earlier_queries": 0,
                  "correction": "either_way"},
}
QUERY_TESTS_2026_1 = QUERY_TESTS + [
    {"test_id": "post-bill-record-conflict", "case_ref": None, "input": POST_BILL_QUERY,
     "expected": {"violations": []}},
    {"test_id": "post-bill-to-another-provider", "case_ref": None,
     "input": {**POST_BILL_QUERY, "to": {"prov_id": "P-SIM-0202"}},
     "expected": {"violations": ["after_final", "post_bill_conditions"]}},
]


# --- seeding ------------------------------------------------------------------------------------------------------
def _seed_version(con: Any, v: dict) -> None:
    cur = r.get_version(v["version_id"], con)
    fields = {k: v.get(k) for k in _CLOCK_FIELDS if v.get(k) is not None}
    fields.update({k: v[k] for k in _INFO_FIELDS if v.get(k) and not (cur and cur.get(k))})
    r.add_version(v["version_id"], con=con, **fields)


def profile_deployments(system_id: str | None = None) -> list[dict]:
    """Local deployments listed in a profile JSON under "deployments": [{version_id, approved_on, deployed_on, notes}]."""
    sys_id = system_id or paths.SYSTEM_ID
    p = paths.profile_path(sys_id)
    if not p.exists():
        return []
    try:
        items = json.loads(p.read_text()).get("deployments") or []
    except (ValueError, AttributeError):
        log.warning("profile %s isn't readable JSON; skipping its deployments", p)
        return []
    return [{"system_id": sys_id, **d} for d in items if isinstance(d, dict) and d.get("version_id")]


def seed(con: Any = None) -> dict:
    """Write the registry's seeds (safe to rerun). Returns counts of what it wrote."""
    counts = {"versions": 0, "rules": 0, "rule_versions": 0, "tests": 0, "deployments": 0}
    with db.use(con, write=True) as c:
        for v in VERSIONS:
            _seed_version(c, v)
            counts["versions"] += 1
        for old, new, at in SUPERSESSIONS:
            r.supersede(old, new, at, con=c)
        for d in DEPLOYMENTS + profile_deployments():
            if not r.get_version(d["version_id"], c):
                log.warning("deployment for unknown version %s skipped", d["version_id"])
                continue
            if d.get("approved_on"):
                r.mark_approved(d["version_id"], d["approved_on"], d.get("approved_by"), d["system_id"], d.get("notes"), con=c)
            if d.get("deployed_on"):
                r.mark_deployed(d["version_id"], d["deployed_on"], d.get("deployed_by"), d["system_id"], d.get("notes"), con=c)
            counts["deployments"] += 1

        for rule in GUIDELINE_RULES:
            r.add_rule(rule["rule_id"], rule["kind"], rule["module"], rule["title"], rule["owner"],
                       _cite_text("FY2027", rule["sections"]), con=c)
            counts["rules"] += 1
            for fy, status in (("FY2026", "retired"), ("FY2027", "live")):
                body = {**rule["body"], "citation": _cite(fy, rule["sections"])}
                note = (rule.get("notes") or {}).get(fy) or (
                    "First version in the registry." if fy == "FY2026" else
                    "Same rule as FY2026; the FY2027 guidelines keep this section's wording.")
                r.add_rule_version(rule["rule_id"], fy, GL[fy]["version_id"], body, status=status,
                                   change_note=note, approved_by=APPROVER, tests=rule["tests"], con=c)
                counts["rule_versions"] += 1
                counts["tests"] += len(rule["tests"])

        r.add_rule(q.RULE_ID, "query_template", "all", "Compliant query structure", "CDI",
                   f"{q.BRIEF}. {q.BRIEF_URL}", con=c)
        counts["rules"] += 1
        r.add_rule_version(q.RULE_ID, "2026", QUERY_VERSION_ID, q.TEMPLATE_2026, status="live",
                           change_note="Follows the 2026 update of the AHIMA/ACDIS brief, with this product's house "
                                       "rules marked in the checks.", approved_by=APPROVER, tests=QUERY_TESTS, con=c)
        counts["rule_versions"] += 1
        counts["tests"] += len(QUERY_TESTS)
        pb = q.TEMPLATE_2026_1["post_bill"]
        r.add_rule_version(q.RULE_ID, "2026.1", QUERY_POLICY_ID, q.TEMPLATE_2026_1, status="live",
                           change_note="Adds the post-bill exception, approved 16 December 2026 for queries from 15 "
                                       "December: " + pb["rationale"] + " Conditions: "
                                       + " ".join(c["text"] for c in pb["conditions"])
                                       + " Basis: AHIMA/ACDIS 2022 update, Timing of Queries (p.14); 2026 update, "
                                         "XIII.IV (p.28). Every other query keeps the rule of no queries after the final "
                                         "bill.",
                           approved_by=POST_BILL_APPROVER, tests=QUERY_TESTS_2026_1, con=c)
        counts["rule_versions"] += 1
        counts["tests"] += len(QUERY_TESTS_2026_1)
    return counts
