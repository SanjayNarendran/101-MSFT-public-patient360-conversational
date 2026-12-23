"""Write the JSON Schemas for the case files (data/cases/schema/*.schema.json).

    .venv/bin/python apps/coding/scenarios/schemas.py

The schemas follow the data contract in SPEC 3.3-3.4 (rows) and the payload shapes in SPEC 5.2 (findings, actions,
drg, records). Extra fields are allowed everywhere; the SPEC columns are required.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from casekit import CASES, dump  # noqa: E402

BASE = "https://contoso.example/coding/schema/"
TS = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$"}
TS_OR_NULL = {"anyOf": [TS, {"type": "null"}]}
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
DATE_OR_NULL = {"anyOf": [DATE, {"type": "null"}]}
STR = {"type": "string", "minLength": 1}
STR_OR_NULL = {"type": ["string", "null"]}
NUM_OR_NULL = {"type": ["number", "null"]}
NUM = {"type": "number"}
ICD10CM = {"type": "string", "pattern": r"^[A-Z][0-9][0-9A-Z]{1,5}$"}
PCS = {"type": "string", "pattern": r"^[0-9A-HJ-NP-Z]{7}$"}
CODE = {"type": "string", "pattern": r"^[0-9A-Z]{3,7}$"}
POA = {"enum": ["Y", "N", "U", "W", "1", None]}
SETTINGS = ["inpatient", "observation", "emergency", "outpatient_surgery", "clinic", "obstetric_inpatient", "newborn"]
TEMPLATES = ["sepsis", "respiratory", "heart_failure", "surgery", "emergency", "clinic", "births", "newborn", "generic"]
MEASURES = ["sbp", "dbp", "map", "hr", "temp_c", "rr", "spo2", "fio2", "o2_device", "o2_lpm", "gcs", "cam_icu", "rass",
            "weight_kg", "bmi", "urine_ml", "qbl_ml", "cervix_cm", "station", "fhr_category", "pain", "mvu"]
TESTS = ["lactate", "wbc", "bands", "creatinine", "bun", "platelets", "hgb", "hct", "bilirubin", "inr", "fibrinogen",
         "albumin", "prealbumin", "bnp", "troponin", "sodium", "potassium", "glucose", "pao2", "paco2", "ph", "ast", "alt",
         "uric_acid", "protein_creatinine_ratio", "bile_acids", "gbs", "blood_culture", "sputum_culture",
         "urine_culture", "type_screen", "egfr", "hba1c", "uacr"]
NOTE_KINDS = ["hp", "progress", "consult", "op", "procedure", "discharge", "ed", "clinic", "delivery", "anesthesia",
              "nursing", "dietitian", "addendum"]
FINDING_TYPES = ["missing_documentation", "documented_not_coded", "coded_unsupported", "too_vague", "sequencing", "poa",
                 "invalid_for_date", "invalid_for_setting", "edit_failure", "record_mismatch", "status", "level",
                 "level_review", "hcc_gap", "query_open"]
RECORDS = ["facility_claim", "pro_claim", "ecqm", "psi_hac", "risk_model", "birth_certificate", "problem_list",
           "state_file", "hcc", "registry"]
MODULES = ["inpatient", "denials", "quality", "status", "emergency", "profee", "outpatient", "hcc", "births",
           "crossrecord"]
ACTION_KINDS = ["cdi_query", "coding_change", "claim_hold", "replacement_claim", "void_claim", "appeal",
                "charge_correction", "quality_fix", "birth_certificate_correction", "problem_list_add"]
ACTION_STATES = ["drafted", "approved", "submitted", "acknowledged", "rejected", "retrying", "done", "withdrawn",
                 "reversed"]
STATUSES = ["coded_correctly", "documented_not_coded", "coded_incorrectly", "coded_unsupported", "query_expected",
            "review_expected", "unsupported", "not_present"]


def obj(required: dict, optional: dict | None = None) -> dict:
    props = {**required, **(optional or {})}
    return {"type": "object", "required": list(required), "properties": props, "additionalProperties": True}


def arr(items: dict, min_items: int = 0) -> dict:
    return {"type": "array", "items": items, "minItems": min_items}


ROWS = {
    "patient": obj({"pat_id": STR, "mrn": STR, "name": STR, "sex": {"enum": ["F", "M", "U"]}, "birth_date": DATE,
                    "zip": {"type": "string", "pattern": r"^\d{5}$"}, "payer_id": STR}),
    "encounter": obj({"csn": {"type": "string", "pattern": r"^91\d{8}$"}, "pat_id": STR, "hospital_id": STR,
                      "setting": {"enum": SETTINGS}, "template": {"enum": TEMPLATES}, "service_line": STR,
                      "admit_ts": TS, "discharge_ts": TS_OR_NULL, "attending_id": STR_OR_NULL, "payer_id": STR,
                      "hsp_account_id": STR_OR_NULL, "mother_csn": STR_OR_NULL, "episode_id": STR_OR_NULL,
                      "chart_level": {"type": "boolean"}, "case_id": STR_OR_NULL,
                      "status": {"enum": ["open", "discharged", "billed", "paid", "denied"]}}),
    "hsp_account": obj({"hsp_account_id": STR, "pat_id": STR, "hospital_id": STR, "payer_id": STR,
                        "account_class": {"enum": ["inpatient", "outpatient"]}, "admit_date": DATE,
                        "discharge_date": DATE_OR_NULL, "total_charges": {"type": "number", "minimum": 0}}),
    "account_dx": obj({"hsp_account_id": STR, "line": {"type": "integer", "minimum": 1}, "code": ICD10CM, "poa": POA,
                       "version_id": STR, "source": {"const": "final"}}),
    "account_px": obj({"hsp_account_id": STR, "line": {"type": "integer", "minimum": 1}, "code": PCS, "px_date": DATE,
                       "version_id": STR}),
    "account_line": obj({"hsp_account_id": STR, "line": {"type": "integer", "minimum": 1},
                         "revenue_code": {"type": "string", "pattern": r"^\d{4}$"}, "hcpcs": STR_OR_NULL,
                         "modifiers": {"type": "array", "items": STR}, "units": {"type": "number", "minimum": 0},
                         "charge": {"type": "number", "minimum": 0}, "service_date": DATE},
                        {"description": STR, "basis": {"type": "array", "items": {"type": "object"}},
                         "basis_note": STR_OR_NULL, "simulated": {"const": True}}),
    "account_drg": obj({"hsp_account_id": STR, "kind": {"enum": ["billed", "payer", "recomputed"]},
                        "grouper_version": STR, "drg": {"type": "string", "pattern": r"^\d{3}$"},
                        "mdc": {"type": "string", "pattern": r"^\d{2}$"}, "weight": NUM_OR_NULL, "price": NUM_OR_NULL,
                        "payer_id": STR, "computed_ts": TS}),
    "pro_charge": obj({"charge_id": STR, "csn": STR, "prov_id": STR, "dos": DATE, "code": CODE,
                       "modifiers": arr({"type": "string", "pattern": r"^[0-9A-Z]{2}$"}),
                       "units": {"type": "integer", "minimum": 1}, "dx": arr(ICD10CM, 1),
                       "billed_amount": {"type": "number", "minimum": 0}, "status": STR}),
    "claim": obj({"claim_id": STR, "kind": {"enum": ["837I", "837P"]}, "hsp_account_id": STR_OR_NULL,
                  "charge_ids": {"anyOf": [arr(STR, 1), {"type": "null"}]}, "payer_id": STR,
                  "frequency": {"enum": ["1", "7", "8"]}, "original_claim_id": STR_OR_NULL,
                  "billed": {"type": "number", "minimum": 0}, "submitted_ts": TS_OR_NULL, "status": STR}),
    "remit": obj({"claim_id": STR, "ts": TS, "paid": {"type": "number"}, "carc": {"type": "array"},
                  "rarc": {"type": "array"}, "denial_category": STR_OR_NULL, "payer_drg": STR_OR_NULL}),
    "cdi_query": obj({"query_id": STR, "hsp_account_id": STR_OR_NULL, "csn": STR, "prov_id": STR, "condition": STR,
                      "question": STR, "options": {"type": "array"}, "indicators": {"type": "array"}, "status": STR,
                      "sent_ts": TS_OR_NULL, "answered_ts": TS_OR_NULL, "answer": STR_OR_NULL}),
    "flowsheet": obj({"csn": STR, "ts": TS, "measure": {"enum": MEASURES}, "value": NUM_OR_NULL, "text": STR_OR_NULL,
                      "unit": STR_OR_NULL}),
    "lab": obj({"csn": STR, "ts": TS, "test": {"enum": TESTS}, "value": NUM_OR_NULL, "text": STR_OR_NULL, "unit": STR,
                "flag": {"enum": ["H", "L", "A", None]}}),
    "mar": obj({"csn": STR, "ts": TS, "drug": STR, "dose": STR, "unit": STR, "route": STR, "order_reason": STR_OR_NULL}),
    "orders": obj({"csn": STR, "ts": TS, "kind": STR, "detail": STR}),
    "note": obj({"note_id": STR, "csn": STR, "author_id": STR, "kind": {"enum": NOTE_KINDS}, "service_from": TS,
                 "signed_ts": TS_OR_NULL, "status": {"enum": ["signed", "unsigned", "addendum"]}, "title": STR,
                 "path": {"type": "string", "pattern": r"^notes/[\w.-]+\.txt$"}}),
    "transcript_ref": obj({"transcript_id": STR, "csn": STR, "ts_start": TS, "ts_end": TS,
                           "path": {"type": "string", "pattern": r"^transcripts/[\w.-]+\.json$"},
                           "source": {"enum": ["ambient_synthetic", "public_cc_by", "public_mit"]},
                           "attribution": STR_OR_NULL}),
    "problem_list": obj({"pat_id": STR, "code": ICD10CM, "noted_ts": TS, "resolved_ts": TS_OR_NULL, "status": STR}),
    "ob_episode": obj({"episode_id": STR, "pat_id": STR, "start_date": DATE, "edd": DATE,
                       "gravida": {"type": "integer", "minimum": 1}, "para": {"type": "integer", "minimum": 0},
                       "prior_cesareans": {"type": "integer", "minimum": 0},
                       "status": {"enum": ["open", "delivered"]}, "first_visit_date": DATE_OR_NULL,
                       "visits_2026": {"type": "integer", "minimum": 0}, "visits_2027": {"type": "integer", "minimum": 0}}),
    "ob_delivery": obj({"csn": STR, "episode_id": STR, "baby_csn": STR_OR_NULL, "delivery_ts": TS,
                        "labor_start_ts": TS_OR_NULL,
                        "method": {"enum": ["spontaneous_vaginal", "operative_vaginal", "primary_cesarean",
                                            "repeat_cesarean", "vbac"]},
                        "presentation": STR, "ga_weeks": {"type": "integer", "minimum": 20, "maximum": 44},
                        "ga_days": {"type": "integer", "minimum": 0, "maximum": 6},
                        "plurality": {"type": "integer", "minimum": 1}, "induction": {"type": "boolean"},
                        "augmentation": {"type": "boolean"}, "episiotomy": {"type": "boolean"},
                        "laceration_degree": {"type": ["integer", "null"], "minimum": 1, "maximum": 4},
                        "qbl_ml": {"type": "number", "minimum": 0}, "apgar1": {"type": "integer"},
                        "apgar5": {"type": "integer"}, "birth_weight_g": {"type": "integer"},
                        "nicu": {"type": "boolean"}, "outcome": STR}),
    "birth_certificate": obj({"baby_csn": STR, "fields": {"type": "object"}, "filed_ts": TS_OR_NULL, "due_date": DATE,
                              "status": STR}),
}

CASE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "case.schema.json",
    "title": "Reference encounter (case.json)",
    "description": "One reference encounter: patients, encounters, accounts, claims and the clinical evidence rows of "
                   "SPEC 3.3-3.4. Notes and transcripts are referenced by path. Simulated data.",
    "type": "object",
    "required": ["case_id", "schema_version", "simulated", "title", "patients", "encounters", "hsp_accounts",
                 "account_dx", "account_px", "account_drg", "pro_charges", "claims", "remits", "cdi_queries",
                 "flowsheet", "lab", "mar", "orders", "notes", "transcripts", "problem_list", "ob_episode",
                 "ob_delivery", "birth_certificate"],
    "properties": {
        "case_id": {"type": "string", "pattern": r"^c[1-5]-[a-z]+$"}, "schema_version": {"const": "1.0"},
        "simulated": {"const": True}, "tag": {"const": "Simulated"}, "title": STR,
        "patients": arr({"$ref": "#/$defs/patient"}, 1), "encounters": arr({"$ref": "#/$defs/encounter"}, 1),
        "hsp_accounts": arr({"$ref": "#/$defs/hsp_account"}), "account_dx": arr({"$ref": "#/$defs/account_dx"}),
        "account_px": arr({"$ref": "#/$defs/account_px"}), "account_drg": arr({"$ref": "#/$defs/account_drg"}),
        "account_lines": arr({"$ref": "#/$defs/account_line"}),
        "pro_charges": arr({"$ref": "#/$defs/pro_charge"}), "claims": arr({"$ref": "#/$defs/claim"}),
        "remits": arr({"$ref": "#/$defs/remit"}), "cdi_queries": arr({"$ref": "#/$defs/cdi_query"}),
        "flowsheet": arr({"$ref": "#/$defs/flowsheet"}), "lab": arr({"$ref": "#/$defs/lab"}),
        "mar": arr({"$ref": "#/$defs/mar"}), "orders": arr({"$ref": "#/$defs/orders"}),
        "notes": arr({"$ref": "#/$defs/note"}, 1), "transcripts": arr({"$ref": "#/$defs/transcript_ref"}, 1),
        "problem_list": arr({"$ref": "#/$defs/problem_list"}), "ob_episode": arr({"$ref": "#/$defs/ob_episode"}),
        "ob_delivery": arr({"$ref": "#/$defs/ob_delivery"}),
        "birth_certificate": arr({"$ref": "#/$defs/birth_certificate"}),
    },
    "additionalProperties": True,
    "$defs": ROWS,
}

TRANSCRIPT = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "transcript.schema.json",
    "title": "Ambient transcript (DAX-like)",
    "description": "A synthetic ambient conversation. Dialogue style modeled on ACI-Bench; the text is our own.",
    "type": "object",
    "required": ["format", "transcript_id", "encounter_id", "start", "end", "source", "simulated", "speakers", "turns"],
    "properties": {
        "format": {"const": "ambient_transcript/1"}, "transcript_id": STR, "encounter_id": STR, "title": STR,
        "setting": {"enum": SETTINGS}, "start": TS, "end": TS, "language": STR,
        "source": {"enum": ["ambient_synthetic", "public_cc_by", "public_mit"]}, "attribution": STR_OR_NULL,
        "simulated": {"const": True}, "consent": STR,
        "speakers": arr(obj({"id": STR, "role": {"enum": ["physician", "nurse", "patient", "family", "other"]},
                             "name": STR}), 2),
        "turns": arr(obj({"turn": {"type": "integer", "minimum": 1}, "ts": TS, "speaker": STR,
                          "role": {"enum": ["physician", "nurse", "patient", "family", "other"]}, "text": STR}), 4),
    },
    "additionalProperties": True,
}

TRUTH = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "truth.schema.json",
    "title": "Clinical truth and what the documentation supports (truth.json)",
    "description": "Read only by ccc.evaluate and tests, never by the engines. expected_status: coded_correctly, "
                   "documented_not_coded (documented, missing from the final codes), coded_incorrectly (documented, "
                   "wrong code, sequence or flag), coded_unsupported (on the claim without support), query_expected "
                   "(indicators without a provider statement), unsupported (present or suggested, no code and no query "
                   "expected), not_present (looks relevant, isn't there).",
    "type": "object", "required": ["case_id", "simulated", "encounters"],
    "properties": {
        "case_id": STR, "simulated": {"const": True},
        "encounters": arr(obj({
            "csn": STR,
            "clinical_truth": arr(obj({"condition": STR, "present": {"type": "boolean"}}), 1),
            "documentation_supports": arr(obj({"code": {"anyOf": [CODE, {"type": "null"}]}, "condition": STR,
                                               "expected_status": {"enum": STATUSES}}), 1)}), 1),
    },
    "additionalProperties": True,
}

RULE_VERSION = obj({"rule_id": STR, "version": STR, "version_id": STR, "citation": STR})
EVIDENCE = obj({"ref": STR, "kind": STR})
FINDING = obj({
    "finding_id": STR, "csn": STR, "type": {"enum": FINDING_TYPES}, "record": {"enum": RECORDS},
    "module": {"enum": MODULES}, "summary": STR, "code_from": {"anyOf": [CODE, {"type": "null"}]},
    "code_to": {"anyOf": [CODE, {"type": "null"}]}, "direction": {"enum": ["up", "down", "neutral"]},
    "dollars_delta": NUM_OR_NULL, "confidence": {"enum": ["high", "medium", "low"]},
    "evidence": arr(EVIDENCE, 1), "rule_versions": arr(RULE_VERSION, 1),
    "status": {"enum": ["open", "in_progress", "resolved", "dismissed"]}, "action_ids": arr(STR)},
    {"rule": obj({"rule_id": STR, "citation": STR, "decides": STR}), "poa_from": POA, "poa_to": POA})
EVENT = obj({"ts": TS_OR_NULL, "state": {"enum": ACTION_STATES}, "detail": {"type": "object"}})
ACTION = obj({"action_id": STR, "kind": {"enum": ACTION_KINDS}, "tier": {"enum": ["auto", "approve", "escalate"]},
              "state": {"enum": ACTION_STATES}, "target_system": STR, "summary": STR, "payload": {"type": "object"},
              "receipt": {"type": "object"}, "events": arr(EVENT, 1), "finding_ids": arr(STR),
              "expected_sequence": arr({"enum": ACTION_STATES}, 1)})
QUERY = obj({"query_id": STR, "csn": STR, "prov_id": STR, "condition": STR, "title": STR, "question": STR,
             "format": {"enum": ["multiple_choice", "yes_no", "open_ended"]}, "options": {"type": "array"},
             "indicators": arr(obj({"text": STR, "source": STR}), 1), "new_diagnosis": {"type": "boolean"},
             "status": STR})
DRG_PRICE = obj({"drg": {"type": "string", "pattern": r"^\d{3}$"}, "title": STR, "weight": NUM_OR_NULL,
                 "price": NUM_OR_NULL, "version_id": STR})
DRG = obj({"as_billed": DRG_PRICE, "recomputed": DRG_PRICE, "payer_method": STR, "provisional": {"type": "boolean"},
           "steps": arr(obj({"code": STR, "effect": STR}), 1)})
RECORD = obj({"record": {"enum": RECORDS}, "label": STR, "status": {"enum": ["agree", "differ", "review"]},
              "items": arr(obj({"field": STR, "value_record": {}, "value_evidence": {},
                                "finding_id": STR_OR_NULL}), 1)})
FACILITY_PRICING = obj({"claim_id": STR, "payer_id": STR, "ccn": STR, "dos": DATE,
                        "primary": obj({"code": STR, "apc": STR, "apc_title": STR, "si": STR, "rate": NUM}),
                        "lines": arr(obj({"revenue_code": STR, "hcpcs": STR_OR_NULL, "units": NUM,
                                          "si": STR_OR_NULL, "paid_as": {"enum": ["primary", "packaged"]}}), 1),
                        "wage_index": NUM, "wage_factor": NUM, "remedy_ratio": NUM, "medicare_amount": NUM,
                        "pct": NUM, "amount": NUM, "versions": obj({"pricing_opps": STR, "pricing_ipps": STR})})
EXPECTED = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "expected.schema.json",
    "title": "Expected outcome of the engines for one reference encounter (expected.json)",
    "description": "Findings, queries, actions, DRG and prices, and record agreement. Field names match the payload "
                   "shapes in SPEC 5.2 so engine output compares field by field. DRGs are provisional until CMS's "
                   "grouper confirms them.",
    "type": "object",
    "required": ["case_id", "schema_version", "simulated", "as_of", "headline", "provisional", "codes", "drg",
                 "findings", "queries", "actions", "records", "checks"],
    "properties": {
        "case_id": STR, "schema_version": {"const": "1.0"}, "simulated": {"const": True}, "as_of": TS,
        "headline": STR, "provisional": {"type": "object", "required": ["drg"]},
        "codes": {"type": "object"}, "drg": {"type": "object", "additionalProperties": DRG},
        "findings": arr(FINDING), "queries": arr(QUERY), "actions": arr(ACTION), "records": arr(RECORD),
        "checks": arr(obj({"check_id": STR, "module": {"enum": MODULES}, "kind": STR, "result": STR, "summary": STR})),
        "facility_pricing": FACILITY_PRICING,
    },
    "additionalProperties": True,
}

ASSERTIONS = ["present", "negated", "possible", "historical", "family", "hypothetical"]
SPAN = obj({"ref": STR, "kind": {"enum": ["note", "transcript"]}, "start": {"type": "integer", "minimum": 0},
            "end": {"type": "integer", "minimum": 1}, "quote": STR})
CH_EVIDENCE_ITEM = {"anyOf": [SPAN, obj({"ref": STR, "kind": STR})]}
CH_NOTE = obj({"note_id": STR, "csn": STR, "kind": {"enum": NOTE_KINDS}, "author_role": STR, "service_from": TS,
               "signed_ts": TS_OR_NULL, "status": {"enum": ["signed", "unsigned", "addendum"]}, "title": STR,
               "text": STR})
CH_TRANSCRIPT = obj({"transcript_id": STR, "ts_start": TS, "ts_end": TS, "source": {"const": "ambient_synthetic"},
                     "speakers": arr(obj({"id": STR, "role": STR, "name": STR}), 2),
                     "turns": arr(obj({"turn": {"type": "integer", "minimum": 1}, "ts": TS, "speaker": STR,
                                       "role": STR, "text": STR}), 1)})
CH_FINDING = {**FINDING, "properties": {**FINDING["properties"], "evidence": arr(CH_EVIDENCE_ITEM, 1)}}
CH_QUERY = obj({"query_id": STR, "csn": STR, "prov_role": STR, "condition": STR, "kind": STR, "title": STR,
                "question": STR, "format": {"enum": ["multiple_choice", "yes_no", "open_ended"]},
                "options": {"type": "array"}, "indicators": arr(obj({"text": STR, "source": STR}), 1),
                "new_diagnosis": {"type": "boolean"}, "drafted_ts": TS, "sent_ts": TS_OR_NULL,
                "final_ts": TS_OR_NULL, "status": STR, "finding_id": STR_OR_NULL})
CH_DX = arr(obj({"line": {"type": "integer", "minimum": 1}, "code": ICD10CM, "poa": POA}))
CH_PX = arr(obj({"line": {"type": "integer", "minimum": 1}, "code": PCS, "px_date": DATE}))
CH_PRO = arr(obj({"code": CODE, "modifiers": arr({"type": "string", "pattern": r"^[0-9A-Z]{2}$"}),
                  "units": {"type": "integer", "minimum": 1}, "dx": arr(ICD10CM, 1)}))
CHALLENGE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "challenge-case.schema.json",
    "title": "Frozen challenge case",
    "description": "A compact synthetic case for the accuracy lab: minimal evidence, the clinical truth, the answer the "
                   "documentation supports, the codes as coded and the expected findings, queries and DRGs. Field "
                   "names of findings follow SPEC 5.2. Simulated data.",
    "type": "object",
    "required": ["case_id", "schema_version", "simulated", "template_id", "variant", "held_out", "title", "module",
                 "setting", "csn", "hospital_id", "payer_id", "payer_kind", "patient", "admit_ts", "discharge_ts",
                 "service_date", "discharge_date", "fiscal_year", "clean", "features", "claim_state", "evidence",
                 "truth", "documentation_supports", "billed", "expected"],
    "properties": {
        "case_id": {"type": "string", "pattern": r"^ch-\d{3}$"}, "schema_version": {"const": "1.0"},
        "simulated": {"const": True}, "template_id": {"type": "string", "pattern": r"^T\d{2}-[a-z0-9-]+$"},
        "variant": {"type": "string", "pattern": "^[a-z]$"}, "held_out": {"type": "boolean"}, "title": STR,
        "module": {"enum": MODULES}, "setting": {"enum": SETTINGS},
        "csn": {"type": "string", "pattern": r"^98\d{8}$"}, "hospital_id": STR, "payer_id": STR, "payer_kind": STR,
        "patient": obj({"age": {"type": "integer", "minimum": 0}, "sex": {"enum": ["F", "M"]}}),
        "admit_ts": TS, "discharge_ts": TS, "service_date": DATE, "discharge_date": DATE,
        "fiscal_year": {"enum": ["FY2026", "FY2027"]}, "clean": {"type": "boolean"}, "features": arr(STR),
        "claim_state": {"enum": ["pre_bill", "billed"]},
        "evidence": obj({"structured": {"type": "object", "additionalProperties": arr({"type": "object"})},
                         "notes": arr(CH_NOTE, 1),
                         "transcript": {"anyOf": [CH_TRANSCRIPT, {"type": "null"}]}}),
        "truth": arr(obj({"condition": STR, "present": {"type": "boolean"}}), 1),
        "documentation_supports": arr(obj({"condition": STR, "code": {"anyOf": [CODE, {"type": "null"}]},
                                           "expected_status": {"enum": STATUSES}, "why": STR,
                                           "evidence": arr(CH_EVIDENCE_ITEM)}), 1),
        "billed": obj({"dx": CH_DX, "px": CH_PX, "pro": CH_PRO,
                       "drg": {"anyOf": [{"type": "string", "pattern": r"^\d{3}$"}, {"type": "null"}]}}),
        "expected": obj({"final_codes": CH_DX, "px": CH_PX, "pro": CH_PRO,
                         "mentions": arr(obj({"ref": STR, "kind": {"enum": ["note", "transcript"]},
                                              "start": {"type": "integer"}, "end": {"type": "integer"}, "quote": STR,
                                              "condition": STR, "assertion": {"enum": ASSERTIONS}})),
                         "findings": arr(CH_FINDING), "queries": arr(CH_QUERY),
                         "drg": {"anyOf": [DRG, {"type": "null"}]}}),
    },
    "additionalProperties": True,
}


MESSAGE_TYPES = ["999", "277CA", "835", "inbasket_opened", "inbasket_reply", "problem_list_review",
                 "hqr_submission_report", "hqr_feedback_report", "ncdave_worklist"]
SIM_RESPONSE = obj(
    {"after_s": {"type": "integer", "minimum": 0}, "ts": TS, "from": STR, "system": STR,
     "message_type": {"enum": MESSAGE_TYPES}, "status": STR, "code": STR_OR_NULL, "message": STR,
     "action_state": {"enum": ["acknowledged", "rejected", "done", None]}},
    {"answer": obj({"query_id": STR, "option": STR, "comment": STR,
                    "documented_in": obj({"author_id": STR, "kind": {"enum": ["addendum", "visit_note"]},
                                          "note_type": STR, "signed_ts": TS, "text": STR})}),
     "remit": obj({"payment_date": DATE,
                   "claims": arr(obj({"clp02": {"enum": ["1", "22"]}, "status": STR, "payer_claim_number": STR,
                                      "paid": NUM}), 1)}),
     "documented_in": obj({"author_id": STR, "kind": {"enum": ["addendum", "visit_note"]}, "note_type": STR,
                           "signed_ts": TS, "text": STR}),
     "review": obj({"decision": {"enum": ["confirmed", "declined"]}, "code": STR, "verificationStatus": STR}),
     "report": {"type": "object"}, "worksheet": {"type": "object"}, "x12_codes": {"type": "object"}})
SIM_ATTEMPT = obj({"attempt": {"type": "integer", "minimum": 1}, "sent_ts": TS, "when": {"type": "object"},
                   "responses": arr(SIM_RESPONSE, 1)})
SIMULATION = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": BASE + "simulation.schema.json",
    "title": "Scripted outside-world responses for one reference encounter (simulation.json)",
    "description": "What the providers, clearinghouse, payers, birth registrar and CMS say when the case's actions "
                   "reach them, for the actions engine's simulated connectors. Written as those systems send them; no "
                   "truth labels (truth.json is for evaluation only).",
    "type": "object",
    "required": ["case_id", "schema_version", "simulated", "about", "timing", "actions", "claims_after_correction"],
    "properties": {
        "case_id": STR, "schema_version": {"const": "1.0"}, "simulated": {"const": True}, "about": STR, "timing": STR,
        "found_at": {"type": "object", "description": "Finding id to the time it was found, for findings that came "
                                                      "after the agent run; their actions are drafted then.",
                     "additionalProperties": TS},
        "actions": arr(obj({"action_id": STR, "kind": {"enum": ACTION_KINDS}, "target_system": STR,
                            "attempts": arr(SIM_ATTEMPT, 1)}, {"subject": {"type": "object"}})),
        "claims_after_correction": arr(obj({"claim_id": STR, "released_by": STR, "after": arr(STR, 1),
                                            "sent_ts": TS, "when": {"type": "object"},
                                            "responses": arr(SIM_RESPONSE, 1)})),
    },
    "additionalProperties": False,
}


def main() -> None:
    d = CASES / "schema"
    dump(d / "case.schema.json", CASE)
    dump(d / "transcript.schema.json", TRANSCRIPT)
    dump(d / "truth.schema.json", TRUTH)
    dump(d / "expected.schema.json", EXPECTED)
    dump(d / "challenge-case.schema.json", CHALLENGE)
    dump(d / "simulation.schema.json", SIMULATION)
    print("wrote", d)


if __name__ == "__main__":
    main()
