"""Write the Patient 360 export for the demo patients (DEMO.md), owner E1.

    .venv/bin/python apps/coding/build/export_p360.py [--out DIR]

Writes one Parquet file per table to apps/coding/data/export/p360/ (flat) and manifest.json (tables, rows, columns,
id ranges, generation time, the engine run and a hash of the case data). P-DATA's loader
(scripts/33_patient360_coding.py) unions the Clarity tables into Patient 360's bronze copy and reads the derived ones.

Clarity tables (UPPER_CASE) use Epic Clarity's table and column names. Where Patient 360's bronze copy has the table,
the columns and types are the same, except PAT_ENC_CSN_ID, which is BIGINT (the CSNs 9100000001... overflow INTEGER).
PATIENT rows only for the two new patients (Z1009001, Z1009002); for the existing ones only their new encounters and data.
Masters (CLARITY_EDG, CLARITY_COMPONENT, IP_FLO_GP_DATA, ...) reuse Patient 360's ids where the code or name exists and
add rows only for the rest, in the id ranges listed in the manifest.

Derived tables (lowercase, not Epic, Simulated): p360_coding_episode, p360_coding_encounter, p360_coding_account,
p360_coding_code, p360_coding_finding, p360_coding_citation and p360_ambient_transcript. p360_coding_action is E2's
(build_actions writes it into the same folder); the manifest lists it when it's there.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

import duckdb  # noqa: E402

from ccc import db, edits, evidence, paths  # noqa: E402
from ccc.reconcile import demo, rulecite, support  # noqa: E402
from ccc.reconcile.explain import code_name, family_of  # noqa: E402
from ccc.reconcile.util import dotted, mid_sentence, money  # noqa: E402

OUT = APP / "data" / "export" / "p360"
BRONZE = demo.p360_root()
HOMES = {  # the demo patients moved to North Carolina in 2026 (F3); Simulated addresses
    "Z1001644": ("1120 Westover Drive", "Winston-Salem", "Pinecrest", "27104"),
    "Z1002941": ("2315 Sharon Lane", "Charlotte", "Mecklenburg", "28207"),
    "Z1003261": ("418 Trade Street", "Oakfield", "Mecklenburg", "28105"),
    "Z1009001": ("1907 Commonwealth Avenue", "Charlotte", "Mecklenburg", "28205"),
    "Z1009002": ("1907 Commonwealth Avenue", "Charlotte", "Mecklenburg", "28205"),
}
PCP = {"Z1001644": "prov-abernethy-c"}
MIRRORS = {"9100000011", "9100000012"}   # Patient 360 already holds these outside-lab encounters (p360_csn)
BASE = 910000000                          # this export's id range for new master and order ids
RANGES = {
    "DX_ID": [BASE, BASE + 9999], "COMPONENT_ID": [BASE, BASE + 9999], "MEDICATION_ID": [BASE, BASE + 9999],
    "ORDER_PROC_ID": [BASE, BASE + 99999], "ORDER_MED_ID": [BASE, BASE + 99999], "PROBLEM_LIST_ID": [BASE, BASE + 9999],
    "PROC_ID": [BASE, BASE + 9999], "ICD_PX_ID": [BASE, BASE + 9999], "TX_ID": [BASE, BASE + 99999],
    "IMAGE_ID": [BASE, BASE + 9999],
    "DEPARTMENT_ID": [91000001, 91000099], "PAYOR_ID": [9100001, 9100099], "DRG_ID": [91000000, 91000999],
    "EPISODE_ID": [91000001, 91000099], "FLO_MEAS_ID": ["9100001", "9100099"],
    "PAT_ENC_CSN_ID": [9100000001, 9100000099], "HSP_ACCOUNT_ID": [7300000001, 7300000099],
    "FSD_ID": "<CSN><YYYYMMDD>", "INPATIENT_DATA_ID": "IPD<CSN>", "PROV_ID": "prov-*",
    "NOTE_ID": "the case note ids (c1-n01 ...)", "DOC_INFO_ID": "the transcript ids", "CLAIM_PRINT_ID": "C<n>-837[IP]-NN",
    "PAT_ID": list(demo.NEW_PATIENTS),
}

# --- table shapes (column, DuckDB type) --------------------------------------------------------------------------------
T = {
    "PATIENT": [("PAT_ID", "VARCHAR"), ("PAT_MRN_ID", "VARCHAR"), ("PAT_NAME", "VARCHAR"), ("PAT_FIRST_NAME", "VARCHAR"),
                ("PAT_LAST_NAME", "VARCHAR"), ("BIRTH_DATE", "DATE"), ("SEX_C", "INTEGER"), ("ETHNIC_GROUP_C", "INTEGER"),
                ("MARITAL_STATUS_C", "INTEGER"), ("PAT_STATUS_C", "INTEGER"), ("DEATH_DATE", "DATE"),
                ("ADD_LINE_1", "VARCHAR"), ("CITY", "VARCHAR"), ("STATE", "VARCHAR"), ("COUNTY", "VARCHAR"),
                ("ZIP", "VARCHAR"), ("HOME_PHONE", "VARCHAR"), ("EMAIL_ADDRESS", "VARCHAR"), ("CUR_PCP_PROV_ID", "VARCHAR")],
    "PATIENT_RACE": [("PAT_ID", "VARCHAR"), ("LINE", "INTEGER"), ("PATIENT_RACE_C", "INTEGER")],
    "PAT_ENC": [("PAT_ENC_CSN_ID", "BIGINT"), ("PAT_ID", "VARCHAR"), ("CONTACT_DATE", "DATE"), ("ENC_TYPE_C", "INTEGER"),
                ("APPT_STATUS_C", "INTEGER"), ("DEPARTMENT_ID", "INTEGER"), ("VISIT_PROV_ID", "VARCHAR"),
                ("APPT_TIME", "TIMESTAMP"), ("ENC_CLOSE_TIME", "TIMESTAMP"), ("ENC_CLOSED_YN", "VARCHAR"),
                ("INPATIENT_DATA_ID", "VARCHAR")],
    "PAT_ENC_HSP": [("PAT_ENC_CSN_ID", "BIGINT"), ("PAT_ID", "VARCHAR"), ("ADT_PAT_CLASS_C", "INTEGER"),
                    ("HOSP_ADMSN_TIME", "TIMESTAMP"), ("HOSP_DISCH_TIME", "TIMESTAMP"), ("ADMIT_SOURCE_C", "INTEGER"),
                    ("DISCH_DISP_C", "INTEGER"), ("DEPARTMENT_ID", "INTEGER"), ("ADMISSION_PROV_ID", "VARCHAR"),
                    ("DISCHARGE_PROV_ID", "VARCHAR")],
    "PAT_ENC_DX": [("PAT_ENC_CSN_ID", "BIGINT"), ("LINE", "INTEGER"), ("PAT_ID", "VARCHAR"), ("CONTACT_DATE", "DATE"),
                   ("DX_ID", "INTEGER"), ("PRIMARY_DX_YN", "VARCHAR")],
    "PROBLEM_LIST": [("PROBLEM_LIST_ID", "INTEGER"), ("PAT_ID", "VARCHAR"), ("DX_ID", "INTEGER"), ("NOTED_DATE", "DATE"),
                     ("RESOLVED_DATE", "DATE"), ("PROBLEM_STATUS_C", "INTEGER"), ("DIAG_ENC_CSN_ID", "BIGINT")],
    "ORDER_PROC": [("ORDER_PROC_ID", "INTEGER"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"), ("PROC_ID", "INTEGER"),
                   ("DESCRIPTION", "VARCHAR"), ("ORDER_TYPE_C", "INTEGER"), ("ORDERING_DATE", "DATE"),
                   ("ORDER_INST", "TIMESTAMP"), ("PROC_START_TIME", "TIMESTAMP"), ("AUTHRZING_PROV_ID", "VARCHAR"),
                   ("ORDER_STATUS_C", "INTEGER")],
    "ORDER_RESULTS": [("ORDER_PROC_ID", "INTEGER"), ("LINE", "INTEGER"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"),
                      ("COMPONENT_ID", "INTEGER"), ("RESULT_TIME", "TIMESTAMP"), ("ORD_VALUE", "VARCHAR"),
                      ("ORD_NUM_VALUE", "DOUBLE"), ("REFERENCE_UNIT", "VARCHAR"), ("REFERENCE_LOW", "VARCHAR"),
                      ("REFERENCE_HIGH", "VARCHAR"), ("RESULT_FLAG_C", "INTEGER"), ("RESULT_STATUS_C", "INTEGER")],
    "ORDER_MED": [("ORDER_MED_ID", "INTEGER"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"), ("MEDICATION_ID", "INTEGER"),
                  ("DESCRIPTION", "VARCHAR"), ("ORDERING_DATE", "DATE"), ("ORDER_INST", "TIMESTAMP"), ("START_DATE", "DATE"),
                  ("END_DATE", "DATE"), ("AUTHRZING_PROV_ID", "VARCHAR"), ("ORDER_STATUS_C", "INTEGER"), ("REFILLS", "INTEGER")],
    "MAR_ADMIN_INFO": [("ORDER_MED_ID", "INTEGER"), ("LINE", "INTEGER"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"),
                       ("TAKEN_TIME", "TIMESTAMP"), ("MAR_ACTION_C", "INTEGER"), ("SIG", "VARCHAR"), ("DOSE_UNIT", "VARCHAR"),
                       ("ROUTE", "VARCHAR"), ("MAR_ADMIN_REASON", "VARCHAR")],
    "IP_FLWSHT_REC": [("FSD_ID", "VARCHAR"), ("INPATIENT_DATA_ID", "VARCHAR"), ("PAT_ID", "VARCHAR"), ("RECORD_DATE", "DATE")],
    "IP_FLWSHT_MEAS": [("FSD_ID", "VARCHAR"), ("LINE", "INTEGER"), ("FLO_MEAS_ID", "VARCHAR"), ("RECORDED_TIME", "TIMESTAMP"),
                       ("MEAS_VALUE", "VARCHAR")],
    "HNO_INFO": [("NOTE_ID", "VARCHAR"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"), ("IP_NOTE_TYPE_C", "INTEGER"),
                 ("NOTE_TYPE", "VARCHAR"), ("NOTE_TITLE", "VARCHAR"), ("CURRENT_AUTHOR_ID", "VARCHAR"),
                 ("DATE_OF_SERVIC_DTTM", "TIMESTAMP"), ("SIGNED_DTTM", "TIMESTAMP"), ("NOTE_STATUS", "VARCHAR")],
    "HNO_NOTE_TEXT": [("NOTE_ID", "VARCHAR"), ("LINE", "INTEGER"), ("NOTE_TEXT", "VARCHAR")],
    "DOC_INFORMATION": [("DOC_INFO_ID", "VARCHAR"), ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"),
                        ("DOC_DESCR", "VARCHAR"), ("DOC_RECV_TIME", "TIMESTAMP"), ("DOC_SOURCE", "VARCHAR")],
    "EPISODE": [("EPISODE_ID", "BIGINT"), ("PAT_LINK_ID", "VARCHAR"), ("NAME", "VARCHAR"), ("SUM_BLK_TYPE_ID", "INTEGER"),
                ("STATUS_C", "INTEGER"), ("START_DATE", "DATE"), ("END_DATE", "DATE")],
    "EPISODE_LINK": [("EPISODE_ID", "BIGINT"), ("LINE", "INTEGER"), ("PAT_ENC_CSN_ID", "BIGINT"), ("PAT_ID", "VARCHAR")],
    "HSP_ACCOUNT": [("HSP_ACCOUNT_ID", "BIGINT"), ("HSP_ACCOUNT_NAME", "VARCHAR"), ("PAT_ID", "VARCHAR"),
                    ("PRIM_ENC_CSN_ID", "BIGINT"), ("ACCT_BASECLS_HA_C", "INTEGER"), ("ACCT_BILLSTS_HA_C", "INTEGER"),
                    ("ADM_DATE_TIME", "TIMESTAMP"), ("DISCH_DATE_TIME", "TIMESTAMP"), ("PRIMARY_PAYOR_ID", "INTEGER"),
                    ("PRIMARY_PLAN_ID", "INTEGER"), ("TOT_CHGS", "DOUBLE"), ("FINAL_DRG_ID", "INTEGER"),
                    ("BILL_DRG_WEIGHT", "DOUBLE"), ("BILL_DRG_MDC_VAL", "VARCHAR"), ("LOC_ID", "INTEGER")],
    "HSP_ACCT_DX_LIST": [("HSP_ACCOUNT_ID", "BIGINT"), ("LINE", "INTEGER"), ("DX_ID", "INTEGER"), ("FINAL_DX_POA_C", "INTEGER")],
    "HSP_ACCT_PX_LIST": [("HSP_ACCOUNT_ID", "BIGINT"), ("LINE", "INTEGER"), ("FINAL_ICD_PX_ID", "INTEGER"),
                         ("PROC_DATE", "DATE"), ("PROC_PERF_PROV_ID", "VARCHAR")],
    "HSP_ACCT_CPT_CODES": [("HSP_ACCOUNT_ID", "BIGINT"), ("LINE", "INTEGER"), ("CPT_CODE", "VARCHAR"),
                           ("CPT_CODE_DATE", "DATE"), ("CPT_MODIFIERS", "VARCHAR"), ("CPT_QUANTITY", "INTEGER")],
    "HSP_TRANSACTIONS": [("TX_ID", "BIGINT"), ("HSP_ACCOUNT_ID", "BIGINT"), ("PAT_ENC_CSN_ID", "BIGINT"), ("TX_TYPE_HA_C", "INTEGER"),
                         ("SERVICE_DATE", "DATE"), ("TX_POST_DATE", "DATE"), ("CPT_CODE", "VARCHAR"), ("HCPCS_CODE", "VARCHAR"),
                         ("MODIFIERS", "VARCHAR"), ("QUANTITY", "INTEGER"), ("TX_AMOUNT", "DOUBLE"),
                         ("UB_REV_CODE_ID", "VARCHAR"), ("CLAIM_PRINT_ID", "VARCHAR")],
    "ARPB_TRANSACTIONS": [("TX_ID", "BIGINT"), ("PATIENT_ID", "VARCHAR"), ("ACCOUNT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"),
                          ("TX_TYPE_C", "INTEGER"), ("SERVICE_DATE", "DATE"), ("POST_DATE", "DATE"), ("CPT_CODE", "VARCHAR"),
                          ("MODIFIER_ONE", "VARCHAR"), ("MODIFIER_TWO", "VARCHAR"), ("MODIFIER_THREE", "VARCHAR"),
                          ("MODIFIER_FOUR", "VARCHAR"), ("PROCEDURE_QUANTITY", "INTEGER"), ("AMOUNT", "DOUBLE"),
                          ("PRIMARY_DX_ID", "INTEGER"), ("DX_TWO_ID", "INTEGER"), ("DX_THREE_ID", "INTEGER"),
                          ("DX_FOUR_ID", "INTEGER"), ("DX_FIVE_ID", "INTEGER"), ("DX_SIX_ID", "INTEGER"),
                          ("BILLING_PROV_ID", "VARCHAR"), ("SERV_PROVIDER_ID", "VARCHAR"), ("DEPARTMENT_ID", "INTEGER"),
                          ("ORIGINAL_PAYOR_ID", "INTEGER"), ("CLAIM_PRINT_ID", "VARCHAR"), ("CHARGE_STATUS", "VARCHAR"),
                          ("POS_TYPE_C", "VARCHAR")],
    "HSP_CLAIM_PRINT": [("CLAIM_PRINT_ID", "VARCHAR"), ("CLAIM_FORM", "VARCHAR"), ("HSP_ACCOUNT_ID", "BIGINT"),
                        ("PAT_ID", "VARCHAR"), ("PAT_ENC_CSN_ID", "BIGINT"), ("CLM_FREQ_CODE", "VARCHAR"),
                        ("ORIGINAL_CLAIM_PRINT_ID", "VARCHAR"), ("TOT_CHGS", "DOUBLE"), ("CLAIM_STATUS", "VARCHAR"),
                        ("SUBMIT_DATE", "DATE"), ("PAYOR_ID", "INTEGER"), ("TYPE_OF_BILL", "VARCHAR"),
                        ("FROM_DATE", "DATE"), ("TO_DATE", "DATE"), ("BILLING_PROV_ID", "VARCHAR"), ("NOTE", "VARCHAR"),
                        ("PAYER_CLAIM_NUMBER", "VARCHAR"), ("ACCEPTED_DATE", "DATE"), ("PAID_DATE", "DATE"),
                        ("PAID_AMT", "DOUBLE"), ("EXPECTED_PAYMENT", "DOUBLE"), ("DENIAL_REASON", "VARCHAR")],
    "CL_RMT_CLM_INFO": [("IMAGE_ID", "BIGINT"), ("CLAIM_PRINT_ID", "VARCHAR"), ("ICN", "VARCHAR"), ("PAYMENT_DATE", "DATE"),
                        ("CLAIM_CHRG_AMT", "DOUBLE"), ("ALLOWED_AMT", "DOUBLE"), ("CLAIM_PAID_AMT", "DOUBLE"),
                        ("PAT_RESP_AMT", "DOUBLE"), ("CARC_TEXT", "VARCHAR"), ("RARC_TEXT", "VARCHAR"),
                        ("DENIAL_CATEGORY", "VARCHAR"), ("NOTE", "VARCHAR")],
    "CLARITY_EPM": [("PAYOR_ID", "INTEGER"), ("PAYOR_NAME", "VARCHAR"), ("FINANCIAL_CLASS", "VARCHAR"),
                    ("FINANCIAL_CLASS_NAME", "VARCHAR"), ("EXTERNAL_ID", "VARCHAR")],
    "CLARITY_EDG": [("DX_ID", "INTEGER"), ("DX_NAME", "VARCHAR"), ("CURRENT_ICD10_LIST", "VARCHAR"), ("SNOMED_CT_CODE", "VARCHAR")],
    "CL_ICD_PX": [("ICD_PX_ID", "INTEGER"), ("ICD_PX_NAME", "VARCHAR"), ("REF_BILL_CODE", "VARCHAR")],
    "CLARITY_DRG": [("DRG_ID", "INTEGER"), ("DRG_NUMBER", "VARCHAR"), ("DRG_NAME", "VARCHAR"), ("DRG_ID_TYPE", "VARCHAR")],
    "CLARITY_SER": [("PROV_ID", "VARCHAR"), ("PROV_NAME", "VARCHAR"), ("PROV_TYPE_C", "INTEGER"), ("CLINICIAN_TITLE", "VARCHAR"),
                    ("SPECIALTY", "VARCHAR"), ("SEX", "VARCHAR"), ("NPI", "VARCHAR"), ("PRIMARY_DEPT_ID", "INTEGER"),
                    ("ACTIVE_STATUS", "VARCHAR")],
    "CLARITY_DEP": [("DEPARTMENT_ID", "INTEGER"), ("DEPARTMENT_NAME", "VARCHAR"), ("SPECIALTY", "VARCHAR"),
                    ("REV_LOC_ID", "INTEGER"), ("REV_LOC_NAME", "VARCHAR"), ("CITY", "VARCHAR"), ("STATE", "VARCHAR"),
                    ("ACTIVE_STATUS", "VARCHAR")],
    "CLARITY_COMPONENT": [("COMPONENT_ID", "INTEGER"), ("NAME", "VARCHAR"), ("EXTERNAL_NAME", "VARCHAR"),
                          ("BASE_NAME", "VARCHAR"), ("LOINC_CODE", "VARCHAR"), ("DEFAULT_UNIT", "VARCHAR")],
    "CLARITY_MEDICATION": [("MEDICATION_ID", "INTEGER"), ("NAME", "VARCHAR"), ("GENERIC_NAME", "VARCHAR"),
                           ("STRENGTH", "VARCHAR"), ("FORM", "VARCHAR"), ("THERA_CLASS", "VARCHAR"), ("PHARM_CLASS", "VARCHAR"),
                           ("RXNORM_CODE", "VARCHAR")],
    "CLARITY_EAP": [("PROC_ID", "INTEGER"), ("PROC_NAME", "VARCHAR"), ("PROC_CODE", "VARCHAR"), ("CODE_TYPE", "VARCHAR"),
                    ("PROC_CAT_NAME", "VARCHAR"), ("ORDER_TYPE_C", "INTEGER")],
    "IP_FLO_GP_DATA": [("FLO_MEAS_ID", "VARCHAR"), ("FLO_MEAS_NAME", "VARCHAR"), ("DISP_NAME", "VARCHAR"), ("UNITS", "VARCHAR"),
                       ("VAL_TYPE", "VARCHAR"), ("LOINC_CODE", "VARCHAR")],
    "ZC_DX_POA": [("DX_POA_C", "INTEGER"), ("NAME", "VARCHAR"), ("ABBR", "VARCHAR")],
    "ZC_ACCT_BASECLS_HA": [("ACCT_BASECLS_HA_C", "INTEGER"), ("NAME", "VARCHAR")],
    "ZC_ACCT_BILLSTS_HA": [("ACCT_BILLSTS_HA_C", "INTEGER"), ("NAME", "VARCHAR")],
    "ZC_MAR_RSLT": [("RESULT_C", "INTEGER"), ("NAME", "VARCHAR")],
    # derived
    "p360_coding_episode": [("episode_id", "BIGINT"), ("pat_id", "VARCHAR"), ("name", "VARCHAR"), ("kind", "VARCHAR"),
                            ("parent_episode_id", "BIGINT"), ("start_date", "DATE"), ("end_date", "DATE"),
                            ("status", "VARCHAR"), ("csns", "VARCHAR"), ("hsp_account_ids", "VARCHAR"),
                            ("open_findings", "INTEGER"), ("critical_findings", "INTEGER"), ("payment_effect", "DOUBLE"),
                            ("summary", "VARCHAR"), ("simulated", "BOOLEAN"), ("next_visit", "VARCHAR"),
                            ("next_visit_date", "DATE"), ("next_visit_csn", "BIGINT")],
    "p360_coding_encounter": [("pat_enc_csn_id", "BIGINT"), ("pat_id", "VARCHAR"), ("episode_id", "BIGINT"),
                              ("hsp_account_id", "BIGINT"), ("account_label", "VARCHAR"), ("seq", "INTEGER"),
                              ("kind", "VARCHAR"), ("label", "VARCHAR"),
                              ("setting", "VARCHAR"), ("status", "VARCHAR"),
                              ("contact_date", "DATE"), ("start_time", "TIMESTAMP"), ("end_time", "TIMESTAMP"),
                              ("open_findings", "INTEGER"), ("critical_findings", "INTEGER"), ("simulated", "BOOLEAN")],
    "p360_coding_account": [("hsp_account_id", "BIGINT"), ("claim_id", "VARCHAR"), ("pat_id", "VARCHAR"), ("episode_id", "BIGINT"),
                            ("pat_enc_csn_id", "BIGINT"), ("account_kind", "VARCHAR"), ("label", "VARCHAR"),
                            ("payer_name", "VARCHAR"), ("payer_kind", "VARCHAR"), ("drg_billed", "VARCHAR"),
                            ("drg_billed_title", "VARCHAR"), ("drg_billed_weight", "DOUBLE"), ("drg_billed_severity", "VARCHAR"),
                            ("drg_supported", "VARCHAR"), ("drg_supported_title", "VARCHAR"), ("drg_supported_weight", "DOUBLE"),
                            ("drg_supported_severity", "VARCHAR"), ("price_billed", "DOUBLE"), ("price_supported", "DOUBLE"),
                            ("payment_effect", "DOUBLE"), ("payment_note", "VARCHAR"), ("drg_provisional", "BOOLEAN"),
                            ("drg_note", "VARCHAR"), ("what_if", "VARCHAR"), ("recovery", "DOUBLE"),
                            ("recovery_note", "VARCHAR"), ("scope", "VARCHAR"), ("scope_note", "VARCHAR"),
                            ("simulated", "BOOLEAN")],
    "p360_coding_claim_event": [("claim_id", "VARCHAR"), ("seq", "INTEGER"), ("ts", "TIMESTAMP"), ("source", "VARCHAR"),
                                ("status", "VARCHAR"), ("code", "VARCHAR"), ("message", "VARCHAR"), ("simulated", "BOOLEAN")],
    "p360_coding_code": [("code_row_id", "VARCHAR"), ("pat_id", "VARCHAR"), ("episode_id", "BIGINT"),
                         ("pat_enc_csn_id", "BIGINT"), ("hsp_account_id", "BIGINT"),
                         ("claim_id", "VARCHAR"), ("record", "VARCHAR"), ("family", "VARCHAR"), ("code", "VARCHAR"),
                         ("label", "VARCHAR"), ("role", "VARCHAR"), ("line", "INTEGER"), ("poa", "VARCHAR"),
                         ("poa_supported", "VARCHAR"), ("cc_mcc", "VARCHAR"), ("hcc", "VARCHAR"), ("assigned", "BOOLEAN"),
                         ("supported", "BOOLEAN"), ("finding_id", "VARCHAR"), ("drg_role", "VARCHAR"),
                         ("drg_role_note", "VARCHAR"), ("service_date", "DATE"), ("modifiers", "VARCHAR"),
                         ("units", "INTEGER"), ("tx_id", "VARCHAR"), ("dx_pointers", "VARCHAR"), ("line_status", "VARCHAR"),
                         ("line_note", "VARCHAR"), ("kind", "VARCHAR"), ("source_ref", "VARCHAR"),
                         ("seq_supported", "INTEGER"), ("on_claim", "BOOLEAN"), ("claim_ids", "VARCHAR"),
                         ("claim_ref", "VARCHAR"), ("finding_ids", "VARCHAR"), ("change_kind", "VARCHAR"),
                         ("can_add", "BOOLEAN"), ("can_add_reason", "VARCHAR"), ("blocked_by", "VARCHAR"),
                         ("support_summary", "VARCHAR"), ("support_found_by", "VARCHAR"),
                         ("anesthesia_minutes", "INTEGER"), ("place_of_service", "VARCHAR"),
                         ("revenue_code", "VARCHAR"), ("dx_row_ids", "VARCHAR"), ("service_row_ids", "VARCHAR"),
                         ("simulated", "BOOLEAN")],
    "p360_coding_finding": [("finding_id", "VARCHAR"), ("case_finding_id", "VARCHAR"), ("pat_id", "VARCHAR"),
                            ("patient_name", "VARCHAR"), ("mrn", "VARCHAR"), ("episode_id", "BIGINT"), ("episode_label", "VARCHAR"),
                            ("pat_enc_csn_id", "BIGINT"), ("hsp_account_id", "BIGINT"), ("account_label", "VARCHAR"),
                            ("claim_id", "VARCHAR"), ("encounter_date", "DATE"), ("setting", "VARCHAR"), ("encounter_kind", "VARCHAR"),
                            ("record", "VARCHAR"), ("module", "VARCHAR"), ("kind", "VARCHAR"), ("kind_label", "VARCHAR"),
                            ("topic", "VARCHAR"), ("summary", "VARCHAR"), ("why", "VARCHAR"), ("code_coded", "VARCHAR"), ("code_coded_name", "VARCHAR"),
                            ("code_supported", "VARCHAR"), ("code_supported_name", "VARCHAR"), ("poa_coded", "VARCHAR"),
                            ("poa_supported", "VARCHAR"), ("critical", "BOOLEAN"), ("critical_reasons", "VARCHAR"),
                            ("critical_reasons_text", "VARCHAR"), ("payment_effect", "DOUBLE"), ("at_risk", "DOUBLE"),
                            ("payment_note", "VARCHAR"), ("from_drg", "VARCHAR"), ("to_drg", "VARCHAR"),
                            ("quality_effect", "VARCHAR"), ("deadline", "DATE"), ("deadline_label", "VARCHAR"),
                            ("urgency", "VARCHAR"), ("urgency_label", "VARCHAR"), ("value_coded", "VARCHAR"),
                            ("value_supported", "VARCHAR"), ("is_inpatient", "BOOLEAN"), ("recovery", "DOUBLE"),
                            ("recovery_note", "VARCHAR"), ("review_json", "VARCHAR"), ("change_kind", "VARCHAR"),
                            ("status", "VARCHAR"),
                            ("status_label", "VARCHAR"), ("is_open", "BOOLEAN"), ("epic_action", "VARCHAR"),
                            ("action_ids", "VARCHAR"), ("confidence", "VARCHAR"), ("direction", "VARCHAR"),
                            ("citations", "VARCHAR"), ("found_by", "VARCHAR"), ("appears_ts", "TIMESTAMP"),
                            ("p360_url", "VARCHAR"), ("ccc_url", "VARCHAR"), ("simulated", "BOOLEAN"),
                            ("note_says", "VARCHAR"), ("notes_searched", "VARCHAR")],
    "p360_coding_citation": [("finding_id", "VARCHAR"), ("seq", "INTEGER"), ("kind", "VARCHAR"), ("label", "VARCHAR"),
                             ("quote", "VARCHAR"), ("value", "VARCHAR"), ("detail", "VARCHAR"), ("note_id", "VARCHAR"),
                             ("span_start", "INTEGER"), ("span_end", "INTEGER"), ("transcript_id", "VARCHAR"),
                             ("turn", "INTEGER"), ("result_id", "VARCHAR"), ("result_time", "TIMESTAMP"),
                             ("rule_id", "VARCHAR"), ("rule_version", "VARCHAR"), ("rule_title", "VARCHAR"),
                             ("url", "VARCHAR"), ("library_url", "VARCHAR"), ("simulated", "BOOLEAN")],
    "p360_coding_code_citation": [("code_row_id", "VARCHAR"), ("seq", "INTEGER"), ("kind", "VARCHAR"),
                                  ("label", "VARCHAR"), ("quote", "VARCHAR"), ("value", "VARCHAR"), ("detail", "VARCHAR"),
                                  ("note_id", "VARCHAR"), ("span_start", "INTEGER"), ("span_end", "INTEGER"),
                                  ("transcript_id", "VARCHAR"), ("turn", "INTEGER"), ("result_id", "VARCHAR"),
                                  ("result_time", "TIMESTAMP"), ("rule_id", "VARCHAR"), ("rule_version", "VARCHAR"),
                                  ("rule_title", "VARCHAR"), ("url", "VARCHAR"), ("library_url", "VARCHAR"),
                                  ("simulated", "BOOLEAN")],
    "p360_ambient_transcript": [("doc_id", "VARCHAR"), ("pat_id", "VARCHAR"), ("pat_enc_csn_id", "BIGINT"), ("turn", "INTEGER"),
                                ("speaker", "VARCHAR"), ("role", "VARCHAR"), ("turn_time", "TIMESTAMP"), ("text", "VARCHAR"),
                                ("title", "VARCHAR"), ("source", "VARCHAR"), ("simulated", "BOOLEAN")],
}

FLOWSHEET = {  # our measure -> (FLO_MEAS_ID in Patient 360 or ours, name, display, unit, LOINC)
    "sbp": ("5", "BLOOD PRESSURE", "BP", "mm[Hg]", "85354-9"), "dbp": ("5", "BLOOD PRESSURE", "BP", "mm[Hg]", "85354-9"),
    "temp_c": ("6", "TEMPERATURE", "Temp", "Cel", "8310-5"), "hr": ("8", "PULSE", "Pulse", "/min", "8867-4"),
    "rr": ("9", "RESPIRATIONS", "Resp", "/min", "9279-1"), "spo2": ("10", "SPO2", "SpO2", "%", "2708-6"),
    "weight_kg": ("14", "WEIGHT", "Weight", "kg", "29463-7"), "pain": ("1570001", "PAIN SCORE 0-10", "Pain Score", "{score}", "72514-3"),
    "map": ("9100001", "MEAN ARTERIAL PRESSURE", "MAP", "mm[Hg]", "8478-0"),
    "fio2": ("9100002", "FIO2", "FiO2", "%", "3150-0"), "o2_lpm": ("9100003", "O2 FLOW RATE", "O2 Flow", "L/min", "3151-8"),
    "o2_device": ("9100004", "O2 DEVICE", "O2 Device", None, "41925-9"), "gcs": ("9100005", "GLASGOW COMA SCALE", "GCS", "{score}", "9269-2"),
    "cam_icu": ("9100006", "CAM-ICU", "CAM-ICU", None, None), "rass": ("9100007", "RASS", "RASS", "{score}", None),
    "bmi": ("9100008", "BMI", "BMI", "kg/m2", "39156-5"), "urine_ml": ("9100009", "URINE OUTPUT", "Urine Out", "mL", "9187-6"),
    "fhr_category": ("9100010", "FETAL HEART RATE CATEGORY", "FHR Category", None, None),
    "mvu": ("9100011", "MONTEVIDEO UNITS", "MVU", "MVU", None), "cervix_cm": ("9100012", "CERVICAL DILATION", "Cervix", "cm", "11979-4"),
    "station": ("9100013", "FETAL STATION", "Station", None, None), "qbl_ml": ("9100014", "QUANTITATIVE BLOOD LOSS", "QBL", "mL", None),
    "height_cm": ("11", "HEIGHT", "Height", "cm", "8302-2"),
}
LAB_LOINC = {"lactate": "2524-7", "wbc": "6690-2", "bands": "764-1", "creatinine": "2160-0", "bun": "3094-0",
             "platelets": "777-3", "hgb": "718-7", "hct": "4544-3", "bilirubin": "1975-2", "inr": "6301-6",
             "fibrinogen": "3255-7", "albumin": "1751-7", "prealbumin": "14338-8", "bnp": "30934-4", "troponin": "6598-7",
             "sodium": "2951-2", "potassium": "2823-3", "glucose": "2345-7", "pao2": "2703-7", "paco2": "2019-8",
             "ph": "2744-1", "ast": "1920-8", "alt": "1742-6", "uric_acid": "3084-1", "protein_creatinine_ratio": "2890-2",
             "egfr": "33914-3", "hba1c": "4548-4", "uacr": "9318-7", "blood_culture": "600-7", "sputum_culture": "622-1",
             "urine_culture": "630-4", "gbs": "72607-5", "type_screen": "882-1", "bile_acids": "14628-2"}
ORDER_TYPE = {"lab": 7, "lab_result": 7, "imaging": 10, "imaging_result": 10}
P360_LAB_NAMES = {"creatinine": "CREATININE", "egfr": "EGFR", "hba1c": "HEMOGLOBIN A1C", "potassium": "POTASSIUM",
                  "uacr": "MICROALBUMIN/CREATININE RATIO", "sodium": "SODIUM", "bun": "BUN", "glucose": "GLUCOSE",
                  "albumin": "ALBUMIN"}
ENC_TYPE = {"inpatient": 3, "observation": 3, "emergency": 3, "obstetric_inpatient": 3, "newborn": 3,
            "outpatient_surgery": 1003, "clinic": 101}
PAT_CLASS = {"inpatient": 1, "obstetric_inpatient": 1, "newborn": 1, "outpatient_surgery": 2, "clinic": 2,
             "emergency": 3, "observation": 4}
POA = {"Y": 1, "N": 2, "U": 3, "W": 4, "1": 5}
FIN_CLASS = {"medicare": "Medicare", "medicare_advantage": "Medicare Advantage", "medicaid": "Medicaid",
             "medicaid_plan": "Medicaid", "commercial": "Commercial", "self_pay": "Self-pay"}
NOTE_TYPE = {"hp": (4, "H&P"), "progress": (1, "Progress Notes"), "consult": (2, "Consults"), "op": (8, "Op Note"),
             "procedure": (9, "Procedures"), "discharge": (5, "Discharge Summary"), "ed": (6, "ED Provider Notes"),
             "clinic": (1, "Progress Notes"), "delivery": (10, "L&D Delivery Note"), "anesthesia": (11, "Anesthesia"),
             "nursing": (3, "Nursing Note"), "dietitian": (12, "Nutrition"), "addendum": (13, "Addendum")}


class Ids:
    """Deterministic ids: the same input gives the same id on every run."""

    def __init__(self, start: int):
        self.n, self.seen = start, {}

    def __call__(self, key) -> int:
        if key not in self.seen:
            self.seen[key] = self.n
            self.n += 1
        return self.seen[key]


def _bronze(sql: str, params: list | None = None) -> list[tuple]:
    if not BRONZE.is_dir():
        return []
    with duckdb.connect() as con:
        return con.execute(sql.replace("{B}", str(BRONZE).replace("'", "''")), params or []).fetchall()


def _date(x):
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def _ts(x):
    if isinstance(x, dt.datetime):
        return x
    try:
        return dt.datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def _j(x):
    if isinstance(x, str):
        try:
            return json.loads(x)
        except ValueError:
            return x
    return x


def build(con) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {k: [] for k in T}
    _CLAIM_CTX.clear()
    _LINE_CTX.clear()
    rulecite.clear()
    encs = [e for e in demo.encounters(con)]
    csns = [e["csn"] for e in encs]
    # --- masters reused from Patient 360 ---
    # Masters Patient 360 already has (never this export's own ranges, in case the copy holds an earlier load)
    edg = {code: (dx, name) for dx, code, name in _bronze("SELECT DX_ID, CURRENT_ICD10_LIST, DX_NAME FROM "
                                                          f"'{{B}}/CLARITY_EDG.parquet' WHERE DX_ID < {BASE}")}
    comp = {(loinc or ""): cid for cid, loinc in _bronze("SELECT COMPONENT_ID, LOINC_CODE FROM "
                                                         f"'{{B}}/CLARITY_COMPONENT.parquet' WHERE COMPONENT_ID < {BASE}")}
    meds = {name.lower(): mid for mid, name in _bronze("SELECT MEDICATION_ID, GENERIC_NAME FROM "
                                                       f"'{{B}}/CLARITY_MEDICATION.parquet' WHERE GENERIC_NAME IS NOT NULL "
                                                       f"AND MEDICATION_ID < {BASE}")}
    flo_have = {fid for (fid,) in _bronze("SELECT FLO_MEAS_ID FROM '{B}/IP_FLO_GP_DATA.parquet' WHERE NOT "
                                          "(TRY_CAST(FLO_MEAS_ID AS BIGINT) BETWEEN 9100001 AND 9100099)")}
    ser_have = {pid for (pid,) in _bronze("SELECT PROV_ID FROM '{B}/CLARITY_SER.parquet' WHERE NOT starts_with(PROV_ID, 'prov-')")}
    prob_have = {(pid, code) for pid, code in _bronze(
        "SELECT p.PAT_ID, e.CURRENT_ICD10_LIST FROM '{B}/PROBLEM_LIST.parquet' p JOIN '{B}/CLARITY_EDG.parquet' e "
        "USING (DX_ID) WHERE p.PAT_ID IN ('Z1001644','Z1002941','Z1003261')")}
    dx_new, comp_new, med_new, px_new = Ids(BASE), Ids(BASE), Ids(BASE), Ids(BASE)
    order_ids, omed_ids, tx_ids, prob_ids = Ids(BASE), Ids(BASE), Ids(BASE), Ids(BASE)
    dep_ids, payor_ids = Ids(91000001), Ids(9100001)
    on_default = dt.date(2026, 12, 1)
    refs: dict[tuple, str] = {}   # (table, csn, what, minute) -> the Clarity result id a citation names

    def dx_id(code: str, on=None) -> int:
        d = dotted(code)
        # Patient 360's own record for the code, when its name reads as the diagnosis: never one that names a death
        # the code's title doesn't (DX_ID 100050 "Death due to sepsis" for A41.9)
        hit = edg.get(d)
        if hit and not (re.search(r"\bdeath\b|\bdied\b", hit[1] or "", re.I)
                        and not re.search(r"\bdeath\b", code_name(code, on or on_default) or "", re.I)):
            return hit[0]
        new = d not in [r["CURRENT_ICD10_LIST"] for r in out["CLARITY_EDG"]]
        i = dx_new(d)
        if new:
            out["CLARITY_EDG"].append({"DX_ID": i, "DX_NAME": code_name(code, on or on_default) or d,
                                       "CURRENT_ICD10_LIST": d, "SNOMED_CT_CODE": None})
        return i

    def dept_id(hospital: dict, setting: str) -> int:
        key = (hospital.get("hospital_id"), setting)
        new = key not in dep_ids.seen
        i = dep_ids(key)
        if new:
            unit = {"inpatient": "Medicine", "observation": "Emergency Department", "emergency": "Emergency Department",
                    "outpatient_surgery": "Ambulatory Surgery", "obstetric_inpatient": "Labor and Delivery",
                    "newborn": "Newborn Nursery", "clinic": "Clinic"}.get(setting, "Clinic")
            out["CLARITY_DEP"].append({"DEPARTMENT_ID": i, "DEPARTMENT_NAME": f"{hospital.get('name') or 'Hospital'} {unit}",
                                       "SPECIALTY": unit, "REV_LOC_ID": None, "REV_LOC_NAME": hospital.get("name"),
                                       "CITY": hospital.get("city"), "STATE": hospital.get("state"), "ACTIVE_STATUS": "Active"})
        return i

    def payor_id(payer: dict) -> int | None:
        if not payer:
            return None
        key = payer.get("payer_id")
        new = key not in payor_ids.seen
        i = payor_ids(key)
        if new:
            out["CLARITY_EPM"].append({"PAYOR_ID": i, "PAYOR_NAME": payer.get("name"), "FINANCIAL_CLASS": payer.get("kind"),
                                       "FINANCIAL_CLASS_NAME": FIN_CLASS.get(payer.get("kind") or "", "Commercial"),
                                       "EXTERNAL_ID": key})
        return i

    def prov(p: dict | None) -> str | None:
        if not p or not p.get("prov_id"):
            return None
        pid = p["prov_id"]
        if pid not in ser_have and pid not in {r["PROV_ID"] for r in out["CLARITY_SER"]}:
            out["CLARITY_SER"].append({"PROV_ID": pid, "PROV_NAME": p.get("name"), "PROV_TYPE_C": 1,
                                       "CLINICIAN_TITLE": p.get("credential"), "SPECIALTY": p.get("specialty"), "SEX": None,
                                       "NPI": None, "PRIMARY_DEPT_ID": None, "ACTIVE_STATUS": "Active"})
        return pid

    bodies = {}
    for r in db.rows("SELECT csn, payload FROM engine_result WHERE mode = 'reproduce' AND list_contains(?, csn) "
                     "ORDER BY computed_ts", [csns], con=con) if "engine_result" in db.tables(con) else []:
        bodies[r["csn"]] = _j(r["payload"])
    flist = demo.findings(con)["findings"]
    by_enc_f: dict[str, list[dict]] = {}
    for f in flist:
        by_enc_f.setdefault(str(f["pat_enc_csn_id"]), []).append(f)
    seq_by_ep: dict[int, int] = {}
    for e in sorted(encs, key=lambda x: (x.get("admit_ts") or dt.datetime.min, x["csn"])):
        csn = e["csn"]
        if csn in MIRRORS or csn in _mirrors():
            continue
        ev = evidence.load(csn, con, with_other_notes=False)
        pid = e["demo_pat_id"]
        enc = ev["encounter"]
        hosp = ev.get("hospital") or {}
        setting = enc.get("setting")
        dep = dept_id(hosp, setting)
        att = prov(ev.get("attending"))
        admit, disch = _ts(enc.get("admit_ts")), _ts(enc.get("discharge_ts"))
        ipd = f"IPD{csn}"
        out["PAT_ENC"].append({"PAT_ENC_CSN_ID": int(csn), "PAT_ID": pid, "CONTACT_DATE": _date(admit),
                               "ENC_TYPE_C": ENC_TYPE.get(setting, 101), "APPT_STATUS_C": 2, "DEPARTMENT_ID": dep,
                               "VISIT_PROV_ID": att, "APPT_TIME": admit, "ENC_CLOSE_TIME": disch,
                               "ENC_CLOSED_YN": "Y" if disch else "N", "INPATIENT_DATA_ID": ipd})
        if ENC_TYPE.get(setting) in (3, 1003):
            out["PAT_ENC_HSP"].append({"PAT_ENC_CSN_ID": int(csn), "PAT_ID": pid, "ADT_PAT_CLASS_C": PAT_CLASS.get(setting, 2),
                                       "HOSP_ADMSN_TIME": admit, "HOSP_DISCH_TIME": disch,
                                       "ADMIT_SOURCE_C": 7 if setting in ("inpatient", "observation", "emergency") else 1,
                                       "DISCH_DISP_C": 1, "DEPARTMENT_ID": dep, "ADMISSION_PROV_ID": att,
                                       "DISCHARGE_PROV_ID": att})
        # Encounter diagnoses: the account's final codes, or the visit's professional charge codes.
        dxs = [r["code"] for r in ev.get("account_dx") or []] or list(dict.fromkeys(
            c for ch in ev.get("pro_charges") or [] for c in (_j(ch.get("dx")) or []) if isinstance(c, str)))
        for i, code in enumerate(dxs, 1):
            out["PAT_ENC_DX"].append({"PAT_ENC_CSN_ID": int(csn), "LINE": i, "PAT_ID": pid, "CONTACT_DATE": _date(admit),
                                      "DX_ID": dx_id(code, _date(admit)), "PRIMARY_DX_YN": "Y" if i == 1 else "N"})
        # Labs: one order per test and time, one result line
        for r in ev.get("lab") or []:
            if not r.get("ts"):
                continue
            oid = order_ids(("lab", csn, r["test"], str(r["ts"])))
            loinc = LAB_LOINC.get(r["test"])
            cid = comp.get(loinc or "-")
            if cid is None:
                new = r["test"] not in comp_new.seen
                cid = comp_new(r["test"])
                if new:
                    out["CLARITY_COMPONENT"].append({"COMPONENT_ID": cid, "NAME": r["test"].upper().replace("_", " "),
                                                     "EXTERNAL_NAME": evidence.LAB_LABELS.get(r["test"], r["test"]),
                                                     "BASE_NAME": r["test"].upper(), "LOINC_CODE": loinc,
                                                     "DEFAULT_UNIT": r.get("unit")})
            label = evidence.LAB_LABELS.get(r["test"], r["test"])
            out["ORDER_PROC"].append({"ORDER_PROC_ID": oid, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn), "PROC_ID": None,
                                      "DESCRIPTION": label.upper(), "ORDER_TYPE_C": 7, "ORDERING_DATE": _date(r["ts"]),
                                      "ORDER_INST": r["ts"], "PROC_START_TIME": r["ts"], "AUTHRZING_PROV_ID": att,
                                      "ORDER_STATUS_C": 5})
            flag = {"L": 1, "LOW": 1, "H": 2, "HIGH": 2, "A": 3, "ABNORMAL": 3, "C": 3, "CRITICAL": 3}.get(
                str(r.get("flag") or "").upper())
            refs[("lab", csn, r["test"], _minute(r["ts"]))] = f"{oid}-1"
            out["ORDER_RESULTS"].append({"ORDER_PROC_ID": oid, "LINE": 1, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn),
                                         "COMPONENT_ID": cid, "RESULT_TIME": r["ts"],
                                         "ORD_VALUE": r.get("text") if r.get("value") is None else _num(r["value"]),
                                         "ORD_NUM_VALUE": r.get("value"), "REFERENCE_UNIT": r.get("unit"),
                                         "REFERENCE_LOW": None, "REFERENCE_HIGH": None, "RESULT_FLAG_C": flag,
                                         "RESULT_STATUS_C": 2})
        # Orders (imaging, procedures, others)
        for r in ev.get("orders") or []:
            if not r.get("ts"):
                continue
            if r.get("kind") == "lab_result":
                # A result filed as text (the urinalysis): its order and one result line, as the labs above
                oid = order_ids(("order", csn, r.get("kind"), str(r["ts"]), r.get("detail")))
                test, _, value = (r.get("detail") or "").partition(":")
                key = test.strip().lower() or "result"
                new = key not in comp_new.seen
                cid = comp_new(key)
                if new:
                    out["CLARITY_COMPONENT"].append({"COMPONENT_ID": cid, "NAME": key.upper(), "EXTERNAL_NAME":
                                                     test.strip() or "Result", "BASE_NAME": key.upper(),
                                                     "LOINC_CODE": None, "DEFAULT_UNIT": None})
                refs[("order", csn, r.get("kind"), str(r["ts"]), r.get("detail"))] = str(oid)
                out["ORDER_PROC"].append({"ORDER_PROC_ID": oid, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn), "PROC_ID": None,
                                          "DESCRIPTION": key.upper(), "ORDER_TYPE_C": 7, "ORDERING_DATE": _date(r["ts"]),
                                          "ORDER_INST": r["ts"], "PROC_START_TIME": r["ts"], "AUTHRZING_PROV_ID": att,
                                          "ORDER_STATUS_C": 5})
                out["ORDER_RESULTS"].append({"ORDER_PROC_ID": oid, "LINE": 1, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn),
                                             "COMPONENT_ID": cid, "RESULT_TIME": r["ts"],
                                             "ORD_VALUE": value.strip() or r.get("detail"), "ORD_NUM_VALUE": None,
                                             "REFERENCE_UNIT": None, "REFERENCE_LOW": None, "REFERENCE_HIGH": None,
                                             "RESULT_FLAG_C": None, "RESULT_STATUS_C": 2})
                continue
            oid = order_ids(("order", csn, r.get("kind"), str(r["ts"]), r.get("detail")))
            refs.setdefault(("orders", csn, r.get("kind"), _minute(r["ts"])), str(oid))
            refs[("order", csn, r.get("kind"), str(r["ts"]), r.get("detail"))] = str(oid)
            out["ORDER_PROC"].append({"ORDER_PROC_ID": oid, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn), "PROC_ID": None,
                                      "DESCRIPTION": (r.get("detail") or r.get("kind") or "")[:250],
                                      "ORDER_TYPE_C": ORDER_TYPE.get(r.get("kind") or "", 1), "ORDERING_DATE": _date(r["ts"]),
                                      "ORDER_INST": r["ts"], "PROC_START_TIME": r["ts"], "AUTHRZING_PROV_ID": att,
                                      "ORDER_STATUS_C": 5})
        # Medications: one order per drug, one administration line per MAR row
        lines: dict[int, int] = {}
        for r in ev.get("mar") or []:
            drug = r.get("drug") or "medication"
            mid_key = drug.split()[0].lower()
            mid = meds.get(mid_key)
            if mid is None:
                new = mid_key not in med_new.seen
                mid = med_new(mid_key)
                if new:
                    out["CLARITY_MEDICATION"].append({"MEDICATION_ID": mid, "NAME": drug.upper(), "GENERIC_NAME": mid_key,
                                                      "STRENGTH": None, "FORM": None, "THERA_CLASS": None, "PHARM_CLASS": None,
                                                      "RXNORM_CODE": None})
            omid = omed_ids(("med", csn, drug))
            if omid not in lines:
                lines[omid] = 0
                out["ORDER_MED"].append({"ORDER_MED_ID": omid, "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn), "MEDICATION_ID": mid,
                                         "DESCRIPTION": drug.upper(), "ORDERING_DATE": _date(r.get("ts")),
                                         "ORDER_INST": r.get("ts"), "START_DATE": _date(r.get("ts")), "END_DATE": _date(disch),
                                         "AUTHRZING_PROV_ID": att, "ORDER_STATUS_C": 5, "REFILLS": 0})
            lines[omid] += 1
            if r.get("ts"):
                refs[("mar", csn, drug, _minute(r["ts"]))] = f"{omid}-{lines[omid]}"
            out["MAR_ADMIN_INFO"].append({"ORDER_MED_ID": omid, "LINE": lines[omid], "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn),
                                          "TAKEN_TIME": r.get("ts"), "MAR_ACTION_C": 1, "SIG": r.get("dose"),
                                          "DOSE_UNIT": r.get("unit"), "ROUTE": r.get("route"),
                                          "MAR_ADMIN_REASON": r.get("order_reason")})
        # Flowsheets: one record per encounter day, blood pressure as one row
        meas_line: dict[str, int] = {}
        fs = ev.get("flowsheet") or []
        bp = {}
        for r in fs:
            if r.get("measure") in ("sbp", "dbp") and r.get("ts"):
                bp.setdefault(r["ts"], {})[r["measure"]] = r.get("value")
        done_bp = set()
        for r in fs:
            m, t = r.get("measure"), r.get("ts")
            if not t or m not in FLOWSHEET:
                continue
            fsd = f"{csn}{t:%Y%m%d}"
            if fsd not in meas_line:
                meas_line[fsd] = 0
                out["IP_FLWSHT_REC"].append({"FSD_ID": fsd, "INPATIENT_DATA_ID": ipd, "PAT_ID": pid, "RECORD_DATE": t.date()})
            if m in ("sbp", "dbp"):
                if t in done_bp:
                    continue
                done_bp.add(t)
                v = bp.get(t) or {}
                value = f"{_num(v.get('sbp'))}/{_num(v.get('dbp'))}" if v.get("sbp") is not None and v.get("dbp") is not None \
                    else _num(r.get("value"))
            else:
                value = r.get("text") if r.get("value") is None else _num(r.get("value"))
            meas_line[fsd] += 1
            for mm in (("sbp", "dbp") if m in ("sbp", "dbp") else (m,)):
                refs[("flowsheet", csn, mm, _minute(t))] = f"{fsd}-{meas_line[fsd]}"
            out["IP_FLWSHT_MEAS"].append({"FSD_ID": fsd, "LINE": meas_line[fsd], "FLO_MEAS_ID": FLOWSHEET[m][0],
                                          "RECORDED_TIME": t, "MEAS_VALUE": None if value is None else str(value)})
        # Notes
        for n in ev.get("notes") or []:
            typ = NOTE_TYPE.get(n.get("kind") or "", (1, "Progress Notes"))
            out["HNO_INFO"].append({"NOTE_ID": n["note_id"], "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn),
                                    "IP_NOTE_TYPE_C": typ[0], "NOTE_TYPE": typ[1], "NOTE_TITLE": n.get("title"),
                                    "CURRENT_AUTHOR_ID": prov(n.get("author")) or n.get("author_id"),
                                    "DATE_OF_SERVIC_DTTM": n.get("service_from"), "SIGNED_DTTM": n.get("signed_ts"),
                                    "NOTE_STATUS": "Signed" if n.get("signed_ts") and not n.get("pending_signature")
                                    else "Incomplete"})
            out["HNO_NOTE_TEXT"].append({"NOTE_ID": n["note_id"], "LINE": 1, "NOTE_TEXT": n.get("text") or ""})
        # Transcripts as documents, with their turns
        for t in ev.get("transcripts") or []:
            out["DOC_INFORMATION"].append({"DOC_INFO_ID": t["transcript_id"], "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn),
                                           "DOC_DESCR": t.get("title") or "Recorded conversation",
                                           "DOC_RECV_TIME": t.get("ts_end") or t.get("ts_start"),
                                           "DOC_SOURCE": "Ambient documentation (Simulated)"})
            for tu in t.get("turns") or []:
                out["p360_ambient_transcript"].append({
                    "doc_id": t["transcript_id"], "pat_id": pid, "pat_enc_csn_id": int(csn), "turn": tu.get("turn"),
                    "speaker": _speaker(tu, t), "role": _role(tu), "turn_time": tu.get("ts"), "text": tu.get("text"),
                    "title": t.get("title"), "source": t.get("source") or "ambient_synthetic", "simulated": True})
        # Hospital account and its codes
        acct = ev.get("account")
        body = bodies.get(csn) or {}
        drg = body.get("drg") or {}
        payer = ev.get("payer") or {}
        pay_id = payor_id(payer)
        if acct:
            har = int(acct["hsp_account_id"])
            bdrg = (drg.get("as_billed") or {}).get("drg")
            drg_id = None
            if bdrg:
                drg_id = 91000000 + int(bdrg)
                if drg_id not in {r["DRG_ID"] for r in out["CLARITY_DRG"]}:
                    out["CLARITY_DRG"].append({"DRG_ID": drg_id, "DRG_NUMBER": bdrg,
                                               "DRG_NAME": (drg.get("as_billed") or {}).get("title_cms") or
                                               (drg.get("as_billed") or {}).get("title"), "DRG_ID_TYPE": "MS-DRG"})
            out["HSP_ACCOUNT"].append({"HSP_ACCOUNT_ID": har, "HSP_ACCOUNT_NAME": (ev.get("patient") or {}).get("name"),
                                       "PAT_ID": pid, "PRIM_ENC_CSN_ID": int(csn),
                                       "ACCT_BASECLS_HA_C": 1 if setting in ("inpatient", "obstetric_inpatient", "newborn")
                                       else (3 if setting in ("emergency", "observation") else 2),
                                       "ACCT_BILLSTS_HA_C": 3, "ADM_DATE_TIME": admit, "DISCH_DATE_TIME": disch,
                                       "PRIMARY_PAYOR_ID": pay_id, "PRIMARY_PLAN_ID": None, "TOT_CHGS": acct.get("total_charges"),
                                       "FINAL_DRG_ID": drg_id, "BILL_DRG_WEIGHT": (drg.get("as_billed") or {}).get("weight") if bdrg else None,
                                       "BILL_DRG_MDC_VAL": (drg.get("as_billed") or {}).get("mdc") if bdrg else None,
                                       "LOC_ID": None})
            for r in ev.get("account_dx") or []:
                out["HSP_ACCT_DX_LIST"].append({"HSP_ACCOUNT_ID": har, "LINE": r["line"], "DX_ID": dx_id(r["code"], _date(admit)),
                                                "FINAL_DX_POA_C": POA.get(str(r.get("poa") or ""))})
            for r in ev.get("account_px") or []:
                new = r["code"] not in px_new.seen
                pxid = px_new(r["code"])
                if new:
                    out["CL_ICD_PX"].append({"ICD_PX_ID": pxid, "ICD_PX_NAME": code_name(r["code"], _date(admit)) or r["code"],
                                             "REF_BILL_CODE": r["code"]})
                out["HSP_ACCT_PX_LIST"].append({"HSP_ACCOUNT_ID": har, "LINE": r["line"], "FINAL_ICD_PX_ID": pxid,
                                                "PROC_DATE": _date(r.get("px_date")), "PROC_PERF_PROV_ID": att})
        # Professional charges, facility lines and claims
        claims = ev.get("claims") or []
        claim_of, claim_kind = {}, {}
        for cl in claims:
            for cid in _j(cl.get("charge_ids")) or []:
                claim_of[cid] = cl["claim_id"]
                claim_kind[cid] = cl.get("kind")
        cpt_line = 0
        fac_claim = next((c["claim_id"] for c in claims if c.get("kind") == "837I"), None)
        for ln in ev.get("account_lines") or []:
            har = int(acct["hsp_account_id"]) if acct else None
            code = ln.get("hcpcs")
            mods = ln.get("modifiers") or []
            # each charge on the day of its service (account lines carry their own date)
            on_ = _date(ln.get("service_date")) or _date(admit)
            if code:
                cpt_line += 1
                out["HSP_ACCT_CPT_CODES"].append({"HSP_ACCOUNT_ID": har, "LINE": cpt_line, "CPT_CODE": code,
                                                  "CPT_CODE_DATE": on_, "CPT_MODIFIERS": ",".join(mods) or None,
                                                  "CPT_QUANTITY": ln.get("units") or 1})
            out["HSP_TRANSACTIONS"].append({
                "TX_ID": _tx(tx_ids, ("line", csn, ln.get("line"))), "HSP_ACCOUNT_ID": har, "PAT_ENC_CSN_ID": int(csn),
                "TX_TYPE_HA_C": 1, "SERVICE_DATE": on_, "TX_POST_DATE": _date(disch or admit),
                "CPT_CODE": code if code and code[:1].isdigit() else None,
                "HCPCS_CODE": code if code and not code[:1].isdigit() else None, "MODIFIERS": ",".join(mods) or None,
                "QUANTITY": ln.get("units") or 1, "TX_AMOUNT": ln.get("charge"), "UB_REV_CODE_ID": ln.get("revenue_code"),
                "CLAIM_PRINT_ID": fac_claim})
        for ch in ev.get("pro_charges") or []:
            mods = _j(ch.get("modifiers")) or []
            dx = [c for c in (_j(ch.get("dx")) or []) if isinstance(c, str)]
            dxi = [dx_id(c, _date(ch.get("dos"))) for c in dx[:6]] + [None] * 6
            fac = acct and (claim_kind.get(ch["charge_id"]) == "837I" or not ch.get("prov_id"))
            if fac:
                cpt_line += 1
                out["HSP_ACCT_CPT_CODES"].append({"HSP_ACCOUNT_ID": int(acct["hsp_account_id"]), "LINE": cpt_line,
                                                  "CPT_CODE": ch["code"], "CPT_CODE_DATE": _date(ch.get("dos")),
                                                  "CPT_MODIFIERS": ",".join(mods) or None, "CPT_QUANTITY": ch.get("units") or 1})
                out["HSP_TRANSACTIONS"].append({"TX_ID": tx_ids(("hsp", ch["charge_id"])),
                                                "HSP_ACCOUNT_ID": int(acct["hsp_account_id"]), "PAT_ENC_CSN_ID": int(csn),
                                                "TX_TYPE_HA_C": 1, "SERVICE_DATE": _date(ch.get("dos")),
                                                "TX_POST_DATE": _date(ch.get("dos")), "CPT_CODE": ch["code"] if ch["code"][:1].isdigit() else None,
                                                "HCPCS_CODE": None if ch["code"][:1].isdigit() else ch["code"],
                                                "MODIFIERS": ",".join(mods) or None, "QUANTITY": ch.get("units") or 1,
                                                "TX_AMOUNT": ch.get("billed_amount"), "UB_REV_CODE_ID": None,
                                                "CLAIM_PRINT_ID": claim_of.get(ch["charge_id"])})
                continue
            p = prov((ev.get("authors") or {}).get(ch.get("prov_id")) or {"prov_id": ch.get("prov_id")}) \
                if ch.get("prov_id") else att
            out["ARPB_TRANSACTIONS"].append({
                "TX_ID": _tx(tx_ids, ("pb", ch["charge_id"])), "PATIENT_ID": pid, "ACCOUNT_ID": f"G{pid}", "PAT_ENC_CSN_ID": int(csn),
                "TX_TYPE_C": 1, "SERVICE_DATE": _date(ch.get("dos")), "POST_DATE": _date(ch.get("dos")), "CPT_CODE": ch["code"],
                "MODIFIER_ONE": (mods + [None] * 4)[0], "MODIFIER_TWO": (mods + [None] * 4)[1],
                "MODIFIER_THREE": (mods + [None] * 4)[2], "MODIFIER_FOUR": (mods + [None] * 4)[3],
                "PROCEDURE_QUANTITY": ch.get("units") or 1, "AMOUNT": ch.get("billed_amount"),
                "PRIMARY_DX_ID": dxi[0], "DX_TWO_ID": dxi[1], "DX_THREE_ID": dxi[2], "DX_FOUR_ID": dxi[3],
                "DX_FIVE_ID": dxi[4], "DX_SIX_ID": dxi[5], "BILLING_PROV_ID": p, "SERV_PROVIDER_ID": p,
                "DEPARTMENT_ID": dep, "ORIGINAL_PAYOR_ID": pay_id, "CLAIM_PRINT_ID": claim_of.get(ch["charge_id"]),
                "CHARGE_STATUS": ch.get("status"), "POS_TYPE_C": place_of_service(ch, ev)})
        for cl in claims:
            cx = _CLAIM_CTX.setdefault(cl["claim_id"], {"claim": cl, "lines": {}, "payer": payer, "setting": setting,
                                                        "discharge": disch})
            ids_ = set(_j(cl.get("charge_ids")) or [])
            cx["lines"].update({ch["charge_id"]: ch for ch in ev.get("pro_charges") or [] if ch["charge_id"] in ids_})
            prev = next((r for r in out["HSP_CLAIM_PRINT"] if r["CLAIM_PRINT_ID"] == cl["claim_id"]), None)
            if prev is not None:
                if ENC_TYPE.get(setting) != 3:
                    continue
                out["HSP_CLAIM_PRINT"].remove(prev)
                cx.update({"setting": setting, "discharge": disch})
            out["HSP_CLAIM_PRINT"].append({
                "CLAIM_PRINT_ID": cl["claim_id"], "CLAIM_FORM": cl.get("kind"),
                "HSP_ACCOUNT_ID": int(cl["hsp_account_id"]) if cl.get("hsp_account_id") and cl.get("kind") == "837I" else None,
                "PAT_ID": pid, "PAT_ENC_CSN_ID": int(csn), "CLM_FREQ_CODE": cl.get("frequency") or "1",
                "ORIGINAL_CLAIM_PRINT_ID": cl.get("original_claim_id"), "TOT_CHGS": cl.get("billed"),
                "CLAIM_STATUS": _claim_status(cl.get("status")), "SUBMIT_DATE": _date(cl.get("submitted_ts")),
                "PAYOR_ID": pay_id, "TYPE_OF_BILL": _tob(setting) if cl.get("kind") == "837I" else None,
                "FROM_DATE": _date(admit), "TO_DATE": _date(disch), "BILLING_PROV_ID": att,
                "NOTE": "Simulated claim"})
        # Problem list rows the patient's record doesn't already carry
        if True:
            for r in ev.get("problem_list") or []:
                d = dotted(r["code"])
                if (pid, d) in prob_have or any(x["PAT_ID"] == pid and x["DX_ID"] == dx_id(r["code"]) for x in out["PROBLEM_LIST"]):
                    continue
                out["PROBLEM_LIST"].append({"PROBLEM_LIST_ID": prob_ids((pid, d)), "PAT_ID": pid, "DX_ID": dx_id(r["code"]),
                                            "NOTED_DATE": _date(r.get("noted_ts")), "RESOLVED_DATE": _date(r.get("resolved_ts")),
                                            "PROBLEM_STATUS_C": 2 if r.get("resolved_ts") else 1, "DIAG_ENC_CSN_ID": None})
        # Episode link and the derived encounter row
        ep = e.get("episode_id")
        fs_ = by_enc_f.get(csn) or []
        if ep:
            seq_by_ep[ep] = seq_by_ep.get(ep, 0) + 1
            out["EPISODE_LINK"].append({"EPISODE_ID": ep, "LINE": seq_by_ep[ep], "PAT_ENC_CSN_ID": int(csn), "PAT_ID": pid})
            out["p360_coding_encounter"].append({
                "pat_enc_csn_id": int(csn), "pat_id": pid, "episode_id": ep,
                "hsp_account_id": int(acct["hsp_account_id"]) if acct else None,
                "account_label": demo.account_label(int(acct["hsp_account_id"]) if acct else None, None, e),
                "seq": seq_by_ep[ep], "kind": e["kind"],
                "setting": "inpatient" if setting in ("inpatient", "obstetric_inpatient", "newborn") else "outpatient",
                "status": "completed",
                "label": demo.ENCOUNTER_LABELS.get(e["kind"], "Encounter"), "contact_date": _date(admit),
                "start_time": admit, "end_time": disch, "open_findings": sum(1 for f in fs_ if f["is_open"]),
                "critical_findings": sum(1 for f in fs_ if f["is_open"] and f["critical"]), "simulated": True})
            _accounts(out, e, ev, body, pid, ep, acct, claims, payer, fs_)
            _codes(out, e, ev, body, pid, ep, acct, fs_)
            _LINE_CTX[csn] = {"ev": ev, "body": body, "pid": pid, "acct": acct, "fs": fs_, "e": e}
        # The two new patients, and the existing ones with their 2026 address (they moved to North Carolina)
        if pid not in {r["PAT_ID"] for r in out["PATIENT"]}:
            out["PATIENT"].append(_patient_row(pid, ev, att))
            if pid in demo.NEW_PATIENTS:
                out["PATIENT_RACE"].append({"PAT_ID": pid, "LINE": 1, "PATIENT_RACE_C": 1})
    # Alyssa's comprehensive postpartum visit is scheduled, not yet held: a planned encounter in her pregnancy episode
    visits = demo.planned_visits(bodies)
    _planned_postpartum(out, visits, seq_by_ep)
    # Each claim's history so far (submission, 999, 277CA, 835), its remittance and what the record supports
    _claim_history(out, con)
    # Labs on the mirror encounters are Patient 360's own results: cite them by Patient 360's ids
    for mcsn, pcsn in _mirrors().items():
        try:
            mev = evidence.load(mcsn, con, with_other_notes=False)
        except Exception:  # noqa: BLE001 - a mirror missing from this database just has no ids
            continue
        theirs = _bronze("SELECT r.ORDER_PROC_ID, r.LINE, r.RESULT_TIME, c.NAME FROM '{B}/ORDER_RESULTS.parquet' r JOIN "
                         "'{B}/CLARITY_COMPONENT.parquet' c USING (COMPONENT_ID) WHERE r.PAT_ENC_CSN_ID = ?", [int(pcsn)])
        mpid = next((e["demo_pat_id"] for e in encs if e["csn"] == mcsn), None)
        for r in mev.get("lab") or []:
            if not r.get("ts"):
                continue
            want = P360_LAB_NAMES.get(r["test"], r["test"].upper())
            hit = next((x for x in theirs if x[3] == want and x[2].date() == r["ts"].date()), None)
            if hit:
                refs[("lab", mcsn, r["test"], _minute(r["ts"]))] = f"{hit[0]}-{hit[1]}"
            elif mpid:
                # Patient 360 holds the encounter but not this result: the export carries it, under Patient 360's CSN
                oid = order_ids(("lab", mcsn, r["test"], str(r["ts"])))
                loinc = LAB_LOINC.get(r["test"])
                cid = comp.get(loinc or "-")
                if cid is None:
                    new = r["test"] not in comp_new.seen
                    cid = comp_new(r["test"])
                    if new:
                        out["CLARITY_COMPONENT"].append({"COMPONENT_ID": cid, "NAME": r["test"].upper().replace("_", " "),
                                                         "EXTERNAL_NAME": evidence.LAB_LABELS.get(r["test"], r["test"]),
                                                         "BASE_NAME": r["test"].upper(), "LOINC_CODE": loinc,
                                                         "DEFAULT_UNIT": r.get("unit")})
                out["ORDER_PROC"].append({"ORDER_PROC_ID": oid, "PAT_ID": mpid, "PAT_ENC_CSN_ID": int(pcsn), "PROC_ID": None,
                                          "DESCRIPTION": evidence.LAB_LABELS.get(r["test"], r["test"]).upper(),
                                          "ORDER_TYPE_C": 7, "ORDERING_DATE": _date(r["ts"]), "ORDER_INST": r["ts"],
                                          "PROC_START_TIME": r["ts"], "AUTHRZING_PROV_ID": None, "ORDER_STATUS_C": 5})
                out["ORDER_RESULTS"].append({"ORDER_PROC_ID": oid, "LINE": 1, "PAT_ID": mpid, "PAT_ENC_CSN_ID": int(pcsn),
                                             "COMPONENT_ID": cid, "RESULT_TIME": r["ts"],
                                             "ORD_VALUE": r.get("text") if r.get("value") is None else _num(r["value"]),
                                             "ORD_NUM_VALUE": r.get("value"), "REFERENCE_UNIT": r.get("unit"),
                                             "REFERENCE_LOW": None, "REFERENCE_HIGH": None, "RESULT_FLAG_C": None,
                                             "RESULT_STATUS_C": 2})
                refs[("lab", mcsn, r["test"], _minute(r["ts"]))] = f"{oid}-1"
        for o in (evidence.case_extras(mev.get("case_id")).get("orders") or []) if mpid else []:
            cl_ = o.get("clarity") or {}
            if str(o.get("csn")) != mcsn or cl_.get("table") != "ORDER_MED" or not cl_.get("ORDER_MED_ID"):
                continue
            omid = int(cl_["ORDER_MED_ID"])
            if not any(r["ORDER_MED_ID"] == omid for r in out["ORDER_MED"]):
                generic = re.sub(r"\s+hydrochloride\b", "", (cl_.get("DESCRIPTION") or o.get("detail") or "").split(" ")[0],
                                 flags=re.I).lower()
                mid = meds.get(generic)
                if mid is None:
                    new = generic not in med_new.seen
                    mid = med_new(generic)
                    if new:
                        out["CLARITY_MEDICATION"].append({"MEDICATION_ID": mid, "NAME": cl_.get("DESCRIPTION"),
                                                          "GENERIC_NAME": generic, "STRENGTH": None, "FORM": None,
                                                          "THERA_CLASS": None, "PHARM_CLASS": None, "RXNORM_CODE": None})
                out["ORDER_MED"].append({"ORDER_MED_ID": omid, "PAT_ID": mpid,
                                         "PAT_ENC_CSN_ID": int(cl_.get("PAT_ENC_CSN_ID") or pcsn), "MEDICATION_ID": mid,
                                         "DESCRIPTION": cl_.get("DESCRIPTION"), "ORDERING_DATE": _date(cl_.get("ORDERING_DATE")),
                                         "ORDER_INST": _ts(o.get("ts")), "START_DATE": _date(cl_.get("START_DATE")),
                                         "END_DATE": _date(cl_.get("END_DATE")), "AUTHRZING_PROV_ID": cl_.get("AUTHRZING_PROV_ID"),
                                         "ORDER_STATUS_C": cl_.get("ORDER_STATUS_C"), "REFILLS": cl_.get("REFILLS")})
            refs[("orders", mcsn, "medication", _minute(_ts(o.get("ts"))))] = str(omid)
    # Every code line: its id, its place on a claim, its issues, whether it can go on a claim, and its evidence
    _enrich_lines(out, con, refs)
    _query_lines(out, bodies)
    _link_lines(out)
    # Episodes
    for epd in demo.EPISODES:
        mine = [r for r in out["p360_coding_encounter"] if r["episode_id"] == epd["episode_id"]]
        held = [r for r in mine if r.get("status") != "planned"]
        if not held:
            continue
        fs_ = [f for f in flist if f["episode_id"] == epd["episode_id"]]
        start = min(r["contact_date"] for r in held if r["contact_date"])
        end = max(_date(r["end_time"]) or r["contact_date"] for r in held)
        # An episode waiting for a planned visit (a pregnancy through its postpartum visit) is active, with no end date;
        # Epic resolves an episode that has ended (STATUS_C 1 Active, 2 Resolved)
        nv = visits.get(epd["episode_id"])
        if nv:
            end = None
        op = [f for f in fs_ if f["is_open"]]
        crit = [f for f in op if f["critical"]]
        pay = round(sum(f["payment_effect"] or 0 for f in op), 2)
        out["EPISODE"].append({"EPISODE_ID": epd["episode_id"], "PAT_LINK_ID": epd["pat_id"], "NAME": epd["name"],
                               "SUM_BLK_TYPE_ID": 2 if epd["kind"] == "pregnancy" else 1,
                               "STATUS_C": 1 if end is None else 2, "START_DATE": start, "END_DATE": end})
        out["p360_coding_episode"].append({
            "episode_id": epd["episode_id"], "pat_id": epd["pat_id"], "name": epd["name"], "kind": epd["kind"],
            "parent_episode_id": epd["parent_episode_id"], "start_date": start, "end_date": end,
            # The coding review's state, in the same words for every episode; the clinical state is Epic's
            # (EPISODE.STATUS_C and END_DATE) and next_visit
            "status": "open" if op else "reviewed",
            "csns": ",".join(str(r["pat_enc_csn_id"]) for r in mine),
            "hsp_account_ids": ",".join(str(r["hsp_account_id"]) for r in mine if r["hsp_account_id"]),
            "open_findings": len(op), "critical_findings": len(crit), "payment_effect": pay,
            "summary": epd.get("summary"),
            "simulated": True, "next_visit": (nv or {}).get("text"), "next_visit_date": (nv or {}).get("date"),
            "next_visit_csn": (nv or {}).get("csn")})
    # Findings and citations
    for f in flist:
        row = {k: f.get(k) for k, _ in T["p360_coding_finding"]}
        # Patient 360 finds a hospital finding's facility claim itself (the account's latest 837I, so a replacement
        # draft too); the export names only the physician's claim a finding is on, as it always has.
        row["claim_id"] = f.get("claim_id") if f.get("record") == "pro_claim" else None
        u, rc = f.get("urgency") or {}, f.get("recovery") or {}
        row["urgency"], row["urgency_label"] = u.get("text"), u.get("label")
        row["recovery"], row["recovery_note"] = rc.get("amount"), rc.get("text")
        row["review_json"] = json.dumps(f["review"]) if f.get("kind") == "level_review" and f.get("review") else None
        view = next((v for v in (bodies.get(str(f["pat_enc_csn_id"])) or {}).get("findings") or []
                     if v.get("finding_id") == f["finding_id"]), {"type": f.get("kind"), "record": f.get("record"),
                                                                     "code_to": f.get("code_supported")})
        row["change_kind"] = _finding_change(view)
        setting_codes = _setting_codes(next((v for v in (bodies.get(str(f["pat_enc_csn_id"])) or {}).get("findings") or []
                                             if v.get("finding_id") == f["finding_id"]), {}))
        if setting_codes:
            on_ = _date(f.get("encounter_date"))
            row["code_supported"] = ",".join(dotted(c) for c in setting_codes)
            row["code_supported_name"] = " | ".join(code_name(c, on_) or dotted(c) for c in setting_codes)
        row["critical_reasons"] = ",".join(f.get("critical_reasons") or [])
        row["critical_reasons_text"] = json.dumps(f.get("critical_reasons_text") or [])
        row["action_ids"] = ",".join(f.get("action_ids") or [])
        row["notes_searched"] = json.dumps(f["notes_searched"]) if f.get("notes_searched") else None
        row["citations"] = json.dumps(f.get("citations") or [])
        row["found_by"] = json.dumps(f.get("found_by") or {})
        row["encounter_date"] = _date(f.get("encounter_date"))
        row["deadline"] = _date(f.get("deadline"))
        row["appears_ts"] = _ts(f.get("appears_ts"))
        out["p360_coding_finding"].append(row)
        for i, c in enumerate(f.get("citations") or [], 1):
            out["p360_coding_citation"].append({
                "finding_id": f["finding_id"], "seq": i, "kind": c.get("kind"), "label": c.get("label"),
                "quote": c.get("quote"), "value": c.get("value"), "detail": c.get("detail"), "note_id": c.get("note_id"),
                "span_start": c.get("span_start"), "span_end": c.get("span_end"), "transcript_id": c.get("transcript_id"),
                "turn": c.get("turn"), "result_id": _result_id(c, f, refs),
                "result_time": _ts(c.get("time")), "rule_id": c.get("rule_id"), "rule_version": c.get("rule_version"),
                "rule_title": c.get("rule_title"), "url": c.get("url"), "library_url": c.get("href"), "simulated": True})
    # Code tables
    out["ZC_DX_POA"] = [{"DX_POA_C": 1, "NAME": "Yes", "ABBR": "Y"}, {"DX_POA_C": 2, "NAME": "No", "ABBR": "N"},
                        {"DX_POA_C": 3, "NAME": "Unknown", "ABBR": "U"},
                        {"DX_POA_C": 4, "NAME": "Clinically undetermined", "ABBR": "W"},
                        {"DX_POA_C": 5, "NAME": "Exempt from POA reporting", "ABBR": "1"}]
    out["ZC_ACCT_BASECLS_HA"] = [{"ACCT_BASECLS_HA_C": 1, "NAME": "Inpatient"}, {"ACCT_BASECLS_HA_C": 2, "NAME": "Outpatient"},
                                 {"ACCT_BASECLS_HA_C": 3, "NAME": "Emergency"}]
    out["ZC_ACCT_BILLSTS_HA"] = [{"ACCT_BILLSTS_HA_C": 1, "NAME": "Open"}, {"ACCT_BILLSTS_HA_C": 2, "NAME": "Discharged, not billed"},
                                 {"ACCT_BILLSTS_HA_C": 3, "NAME": "Billed"}, {"ACCT_BILLSTS_HA_C": 4, "NAME": "Closed"}]
    out["ZC_MAR_RSLT"] = [{"RESULT_C": 1, "NAME": "Given"}, {"RESULT_C": 2, "NAME": "Held"}, {"RESULT_C": 3, "NAME": "Refused"}]
    for m, (fid, name, disp, unit, loinc) in sorted(FLOWSHEET.items(), key=lambda x: x[1][0]):
        if fid not in flo_have and fid not in {r["FLO_MEAS_ID"] for r in out["IP_FLO_GP_DATA"]}:
            out["IP_FLO_GP_DATA"].append({"FLO_MEAS_ID": fid, "FLO_MEAS_NAME": name, "DISP_NAME": disp, "UNITS": unit,
                                          "VAL_TYPE": "Category" if unit is None else "Numeric", "LOINC_CODE": loinc})
    _verify_quotes(out)
    return out


def _accounts(out, e, ev, body, pid, ep, acct, claims, payer, fs_) -> None:
    drg = body.get("drg") or {}
    ab, rc = drg.get("as_billed") or {}, drg.get("recomputed") or {}
    rp = {}
    for r in db.rows("SELECT claim_id, record, scenario, price, drg FROM reprice WHERE csn = ? AND scenario IN "
                     "('as_billed', 'with_findings')", [e["csn"]], con=_CON[0]) if "reprice" in db.tables(_CON[0]) else []:
        rp[(r.get("claim_id") if r.get("record") == "pro_claim" else "facility", r["scenario"])] = r
    pay = {"payer_name": payer.get("name"), "payer_kind": FIN_CLASS.get(payer.get("kind") or "", payer.get("kind"))}
    if acct:
        b, s = rp.get(("facility", "as_billed")) or {}, rp.get(("facility", "with_findings")) or {}
        pb = b.get("price") if b else ab.get("price")
        ps = s.get("price") if s else rc.get("price")
        # Provisional while a question to the physician is open on the stay; what it would come to if answered
        open_q = [f for f in fs_ if f["kind"] == "missing_documentation" and f["is_open"]]
        what_if = [{"label": sc.get("label"), "drg": (sc.get("recomputed") or {}).get("drg"),
                    "title": (sc.get("recomputed") or {}).get("title"),
                    "weight": (sc.get("recomputed") or {}).get("weight"),
                    "price": (sc.get("recomputed") or {}).get("price")}
                   for sc in drg.get("scenarios") or [] if str(sc.get("id", "")).startswith("if_answered")]
        note = None
        if open_q and ab.get("drg"):
            note = ("Provisional: a question to the physician is open on this stay"
                    + (f"; {mid_sentence(what_if[0]['label'])}, it regroups to DRG {what_if[0]['drg']} "
                       f"(${what_if[0]['price']:,.2f})." if what_if and what_if[0].get("price") is not None else "."))
        out["p360_coding_account"].append({
            "hsp_account_id": int(acct["hsp_account_id"]), "claim_id": next((c["claim_id"] for c in claims if c.get("kind") == "837I"), None),
            "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "account_kind": "hospital",
            "label": f"Hospital account {acct['hsp_account_id']}", **pay,
            "drg_billed": ab.get("drg") or None, "drg_billed_title": ab.get("title") if ab.get("drg") else None,
            "drg_billed_weight": ab.get("weight") if ab.get("drg") else None,
            "drg_billed_severity": (ab.get("severity") or "none") if ab.get("drg") else None,
            "drg_supported": rc.get("drg") or None, "drg_supported_title": rc.get("title") if rc.get("drg") else None,
            "drg_supported_weight": rc.get("weight") if rc.get("drg") else None,
            "drg_supported_severity": (rc.get("severity") or "none") if rc.get("drg") else None,
            "price_billed": pb, "price_supported": ps,
            "payment_effect": round((ps or 0) - (pb or 0), 2) if pb is not None and ps is not None else None,
            "payment_note": (drg.get("notes") or [None])[0] if isinstance(drg.get("notes"), list) else drg.get("notes"),
            "drg_provisional": bool(open_q) and bool(ab.get("drg")), "drg_note": note,
            "what_if": json.dumps(what_if) if what_if else None, "recovery": None, "recovery_note": None,
            "simulated": True})
    for c in claims:
        if c.get("kind") != "837P":
            continue
        prev = next((r for r in out["p360_coding_account"] if r["claim_id"] == c["claim_id"]), None)
        if prev is not None:
            if ENC_TYPE.get(e.get("setting")) != 3:
                continue
            out["p360_coding_account"].remove(prev)
        b, s = rp.get((c["claim_id"], "as_billed")) or {}, rp.get((c["claim_id"], "with_findings")) or {}
        pb, ps = b.get("price"), s.get("price")
        rec = next(((f.get("recovery") or {}) for f in fs_ if f.get("claim_id") == c["claim_id"] and f.get("recovery")),
                   {})
        out["p360_coding_account"].append({
            "hsp_account_id": None, "claim_id": c["claim_id"], "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]),
            "account_kind": "professional", "label": f"Professional claim {c['claim_id']}", **pay,
            "drg_billed": None, "drg_billed_title": None, "drg_billed_weight": None, "drg_billed_severity": None,
            "drg_supported": None, "drg_supported_title": None, "drg_supported_weight": None, "drg_supported_severity": None,
            "price_billed": pb, "price_supported": ps,
            "payment_effect": round((ps or 0) - (pb or 0), 2) if pb is not None and ps is not None else None,
            "payment_note": "Allowed amount at the plan's percentage of the Medicare physician fee schedule (illustrative).",
            "drg_provisional": False, "drg_note": None, "what_if": None,
            "recovery": -rec["amount"] if rec.get("amount") else None, "recovery_note": rec.get("text"),
            "simulated": True})


def _codes(out, e, ev, body, pid, ep, acct, fs_) -> None:
    codes = body.get("codes") or {}
    on = _date(e.get("admit_ts"))
    inpatient = e.get("setting") in ("inpatient", "obstetric_inpatient", "newborn")
    by_code_f = {}
    for f in fs_:
        for c in (f.get("code_coded"), f.get("code_supported")):
            if c:
                by_code_f.setdefault(c.replace(".", ""), f["finding_id"])
    # A setting correction names every code it puts on the claim (R09.02 first, then the other signs)
    mine_f = {f["finding_id"] for f in fs_}
    for v in body.get("findings") or []:
        if v.get("finding_id") in mine_f:
            for c in _setting_codes(v):
                by_code_f.setdefault(c, v["finding_id"])
    final = [c for c in codes.get("final") or [] if c.get("record") in ("facility_claim", None)
             and (c.get("family") or "icd10cm") == "icd10cm"]
    if not acct and not final and codes.get("recomputed") is not None:
        # An office visit's coded diagnoses are its charges' diagnosis pointers, in the order they point
        pointed = list(dict.fromkeys(c for ch in ev.get("pro_charges") or [] for c in _j(ch.get("dx")) or []
                                     if isinstance(c, str)))
        final = [{"code": c, "line": i, "record": "pro_claim", "family": "icd10cm", "poa": None}
                 for i, c in enumerate(pointed, 1)]
    rec = [c for c in codes.get("recomputed") or [] if (c.get("family") or "icd10cm") == "icd10cm"]
    rec_codes = {c["code"]: c for c in rec}
    seen = set()
    har = int(acct["hsp_account_id"]) if acct else None
    # An office visit's diagnoses ride on its professional claim (none yet while the charges are pended)
    mine = {ch["charge_id"] for ch in ev.get("pro_charges") or []}
    pro_claim = None if acct else next((cl["claim_id"] for cl in ev.get("claims") or [] if cl.get("kind") == "837P"
                                        and mine & set(_j(cl.get("charge_ids")) or [])), None)
    for c in final:
        seen.add(c["code"])
        r = rec_codes.get(c["code"])
        row = _code_row(pid, ep, e, har, pro_claim, "hospital" if acct else "professional", c, r, on, by_code_f,
                        assigned=True, supported=r is not None, inpatient=inpatient)
        out["p360_coding_code"].append({**row, "seq_supported": (r or {}).get("line"),
                                        "_src": {"kind": "dx", "billed": c, "rec": r}})
    for c in rec:
        if c["code"] in seen:
            continue
        row = _code_row(pid, ep, e, har, pro_claim, "hospital" if acct else "professional", c, c, on, by_code_f,
                        assigned=False, supported=True, inpatient=inpatient)
        out["p360_coding_code"].append({**row, "line": None, "seq_supported": c.get("line"),
                                        "_src": {"kind": "dx", "rec": c}})
        seen.add(c["code"])
    # The physicians' claims for a stay (or for a visit the engines don't code): one row per diagnosis their charges
    # point to, in the order the claims list them
    if acct or not final:
        pointed: list[str] = []
        charges_of: dict[str, list[dict]] = {}
        for ch in sorted(ev.get("pro_charges") or [], key=lambda c: str(c.get("dos") or "")):
            if not ch.get("prov_id"):
                continue
            for c_ in _j(ch.get("dx")) or []:
                if isinstance(c_, str):
                    if c_ not in pointed:
                        pointed.append(c_)
                    charges_of.setdefault(c_, []).append(ch)
        for c_ in pointed:
            if not acct and c_ in seen:
                continue
            r = rec_codes.get(c_)
            out["p360_coding_code"].append({
                **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "hsp_account_id": None,
                "record": "professional", "family": "icd10cm", "code": dotted(c_), "label": code_name(c_, on),
                "role": "secondary", "assigned": True, "supported": True,
                "finding_id": None, "_src": {"kind": "dx", "pro_charges": charges_of[c_], "rec": r}})
    # Codes an open query's answer would put on the claim: they wait for the physician
    for v in body.get("findings") or []:
        if v.get("type") != "missing_documentation" or v.get("finding_id") not in {f["finding_id"] for f in fs_
                                                                                    if f["is_open"]}:
            continue
        qv = v.get("query") or {}
        for a in (v.get("if_answered") or (v.get("detail") or {}).get("if_answered") or {}).get("add") or []:
            code = a.get("code") if isinstance(a, dict) else a
            if not code or code in seen:
                continue
            seen.add(code)
            # A question the recording raises: the code it would replace, and the risk-adjusting category it maps to
            note = None
            gone = (qv.get("codes") or {}).get("remove") or [] if isinstance(qv.get("codes"), dict) else []
            if qv.get("kind") == "transcript" and qv.get("concept") == "tobacco_use" and gone:
                note = (f"In place of {_and([dotted(c) for c in gone])} if {'he' if ev.get('sex') == 'M' else 'she'} "
                        f"still smokes")
            h = v.get("hcc") if (v.get("hcc") or {}).get("code") == code else None
            out["p360_coding_code"].append({
                **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "hsp_account_id": har,
                "record": "hospital" if acct else "professional", "family": "icd10cm", "code": dotted(code),
                "label": code_name(code, on), "role": "secondary", "assigned": False, "supported": False,
                "poa_supported": (a.get("poa") if isinstance(a, dict) else None) if inpatient else None,
                "line_note": note, "hcc": f"HCC {h['hcc']}" if h else None,
                "finding_id": v["finding_id"], "_src": {"kind": "dx", "candidate": v}})
    # procedures (ICD-10-PCS) as billed and as supported, with their public titles
    from ccc.reconcile.payload import pcs_title  # noqa: PLC0415

    billed_px = {r["code"]: r for r in ev.get("account_px") or []}
    rpx = {p["code"]: p for p in codes.get("recomputed_px") or []}
    for code in list(dict.fromkeys(list(billed_px) + list(rpx))):
        b = billed_px.get(code)
        out["p360_coding_code"].append({
            **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "hsp_account_id": har,
            "claim_id": None, "record": "hospital", "family": "icd10pcs", "code": code,
            "label": (rpx.get(code) or {}).get("title") or pcs_title(code, on) or code_name(code, on),
            "role": "procedure", "line": (b or {}).get("line"), "service_date": _date((b or rpx.get(code) or {}).get("px_date")),
            "assigned": b is not None, "supported": code in rpx or not rpx, "finding_id": by_code_f.get(code),
            "seq_supported": (rpx.get(code) or {}).get("line"),
            "_src": {"kind": "px", "billed": b, "rpx": rpx.get(code)}})
    # professional and facility service lines, one row each: their own date, modifiers, units and diagnoses
    from ccc.codebuilder import profee  # noqa: PLC0415

    claim_of, claim_pos = {}, {}
    for cl in ev.get("claims") or []:
        for k, cid in enumerate(_j(cl.get("charge_ids")) or [], 1):
            claim_of[cid] = cl["claim_id"]
            claim_pos[cid] = k
    removed = {f["code_coded"]: f for f in fs_ if f["kind"] == "edit_failure" and f.get("code_coded")}
    leveled = {f["code_coded"]: f for f in fs_ if f["kind"] == "level"}
    reviewed = {f["code_coded"]: f for f in fs_ if f["kind"] == "level_review"}
    flagged = {}
    for chk in body.get("checks") or []:
        for ln in chk.get("lines") or []:
            if ln.get("supported") is False and ln.get("charge_id"):
                flagged[ln["charge_id"]] = (f"Flagged for review: the note supports {ln.get('computed')} "
                                            f"({ln.get('basis')})")
    pkg = next((c for c in body.get("checks") or [] if c.get("kind") == "maternity_package"), None)
    for i, ch in enumerate(ev.get("pro_charges") or [], 1):
        code = ch["code"]
        status, note = None, None
        if code in removed:
            status, note = "flagged", removed[code].get("edit_message") or "Not separately payable"
        elif code in leveled:
            status, note = "flagged", f"The note supports {leveled[code]['code_supported']}"
        elif code in reviewed:
            r_ = reviewed[code].get("review") or {}
            status, note = "review", (f"The level depends on the coder's review of the medical decision making: "
                                      f"{r_.get('if_high') or code} if high, {r_.get('if_moderate')} if moderate")
        elif ch["charge_id"] in flagged:
            status, note = "flagged", flagged[ch["charge_id"]]
        elif str(ch.get("status") or "").lower() in ("pended", "pending", "held", "drafted"):
            status = "pending"
            note = ("Pending until the postpartum visit" if code in ("59400", "59510", "59610", "59618") and pkg else
                    "Pended until the visit note is signed" if e.get("setting") == "clinic" and e["csn"] == "9100000004"
                    else "Pending with the global obstetric package" if code.endswith("F") else "Pending")
        dx = [dotted(c) for c in (_j(ch.get("dx")) or []) if isinstance(c, str)]
        out["p360_coding_code"].append({
            **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]),
            "hsp_account_id": None if ch.get("prov_id") else har, "claim_id": claim_of.get(ch["charge_id"]),
            "record": "professional" if ch.get("prov_id") else "hospital",
            "family": "cpt" if re.fullmatch(r"\d{4}[0-9FTU]", code) else "hcpcs", "code": code,
            "label": profee.WORDS.get(code), "role": "em" if code.startswith("99") else "procedure",
            "line": claim_pos.get(ch["charge_id"]),
            "assigned": True, "supported": code not in leveled and ch["charge_id"] not in flagged,
            "finding_id": by_code_f.get(code),
            "service_date": _date(ch.get("dos")), "modifiers": ",".join(_j(ch.get("modifiers")) or []) or None,
            "units": ch.get("units") or 1, "tx_id": _TX.get(("pb", ch["charge_id"])), "dx_pointers": ",".join(dx) or None,
            "line_status": status, "line_note": note, "_src": {"kind": "service", "charge": ch}})
        if code in leveled and leveled[code].get("code_supported"):
            alt = leveled[code]["code_supported"]
            out["p360_coding_code"].append({
                **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]),
                "claim_id": claim_of.get(ch["charge_id"]), "record": "professional", "family": "cpt", "code": alt,
                "label": profee.WORDS.get(alt), "role": "em", "line": None, "assigned": False, "supported": True,
                "finding_id": by_code_f.get(code), "service_date": _date(ch.get("dos")),
                "modifiers": ",".join(_j(ch.get("modifiers")) or []) or None, "units": ch.get("units") or 1,
                "dx_pointers": ",".join(dx) or None, "tx_id": _TX.get(("pb", ch["charge_id"])),
                "_src": {"kind": "service", "charge": ch, "alt": True}})
    # The hospital's itemized lines: a service line where a CPT or HCPCS code describes the charge, a revenue line
    # (its revenue code alone) where none does
    fac = next((c["claim_id"] for c in ev.get("claims") or [] if c.get("kind") == "837I"), None)
    for ln in ev.get("account_lines") or []:
        hc = ln.get("hcpcs")
        rev = str(ln.get("revenue_code") or "")
        out["p360_coding_code"].append({
            **_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "hsp_account_id": har,
            "claim_id": fac, "record": "hospital",
            "family": ("cpt" if re.fullmatch(r"\d{4}[0-9FTU]", hc) else "hcpcs") if hc else "revenue",
            "code": hc or rev, "label": (profee.WORDS.get(hc) if hc else None) or ln.get("description") or
            REV_WORDS.get(rev) or f"Revenue code {rev}",
            "role": ("em" if hc.startswith("99") else "procedure") if hc else "revenue", "line": ln.get("line"),
            "assigned": True, "supported": True if hc else None,
            "service_date": _date(ln.get("service_date")) or _date(e.get("admit_ts")),
            "modifiers": ",".join(ln.get("modifiers") or []) or None, "units": ln.get("units") or 1,
            "tx_id": _TX.get(("line", e["csn"], ln.get("line"))), "revenue_code": rev or None,
            "line_note": ln.get("basis_note"), "_src": {"kind": "service" if hc else "revenue", "acct_line": ln}})


# --- code lines: ids, claim places, issues, whether they can go on a claim, and their evidence ---------------------------
_LINE_CTX: dict[str, dict] = {}
INPATIENT = ("inpatient", "obstetric_inpatient", "newborn")
KIND_ORDER = ["replace", "remove", "resequence", "add", "poa", "modifier", "none"]
CITE_COLS = [c for c, _ in T["p360_coding_citation"] if c not in ("finding_id", "seq", "simulated")]


def _u(code) -> str:
    return str(code or "").replace(".", "").upper()


def _finding_change(v: dict) -> str:
    """What accepting a finding does to its claim: add, remove, replace, poa, resequence, modifier or none."""
    t, rec = v.get("type"), v.get("record")
    if t in ("invalid_for_setting", "level"):
        return "replace"
    if t == "edit_failure":
        return "modifier" if "modifier" in str(v.get("edit_message") or "").lower() else "remove"
    if t == "record_mismatch":
        return "replace" if rec in ("facility_claim", "pro_claim") and v.get("code_to") else "none"
    return {"documented_not_coded": "add", "sequencing": "resequence", "poa": "poa"}.get(t, "none")


def _line_role(v: dict, code: str, on_claim: bool) -> str | None:
    """The line's part in a finding, or None when the finding doesn't touch it."""
    t, cf, ct = v.get("type"), _u(v.get("code_from")), _u(v.get("code_to"))
    ch = v.get("change") or {}
    if t == "missing_documentation":
        q = v.get("query") or {}
        ans = (v.get("if_answered") or {}).get("add") or []
        qc = q.get("codes") or []
        qc = (qc.get("add") or []) + (qc.get("remove") or []) if isinstance(qc, dict) else qc
        codes = {_u(c) for c in qc} | {_u(a.get("code") if isinstance(a, dict) else a) for a in ans}
        return "none" if code in codes | ({cf} if cf else set()) else None
    if t == "invalid_for_setting" and ch.get("first_listed"):
        if code in {_u(c) for c in ch.get("remove") or []} | {cf}:
            return "remove"
        if code == _u(ch["first_listed"]):
            return "resequence" if on_claim else "add"
        return "add" if code in {_u(c) for c in ch.get("add") or []} else None
    if code not in {cf, ct} - {""}:
        return None
    if t == "edit_failure":
        return _finding_change(v)
    return {"documented_not_coded": "add", "sequencing": "resequence", "poa": "poa", "invalid_for_setting": "replace",
            "level": "replace"}.get(t) or ("replace" if t == "record_mismatch" and v.get("record") in (
                "facility_claim", "pro_claim") else "none")


def _visit_signed(ev: dict) -> bool:
    """Every provider note of the visit is signed (nursing and dietitian notes aside)."""
    return not any(n.get("pending_signature") or not n.get("signed_ts") for n in ev.get("notes") or []
                   if n.get("kind") not in ("nursing", "dietitian"))


def _lines_text(nums: list[int]) -> str:
    nums = sorted(set(nums))
    if len(nums) == 1:
        return f"Line {nums[0]}"
    return "Lines " + (", ".join(str(n) for n in nums[:-1]) + f" and {nums[-1]}")


def _claim_place(row: dict, src: dict, ev: dict, kind: str, code: str, fid: str | None) -> dict:
    """Where the line sits on a claim now: from HSP_ACCT_DX_LIST and HSP_ACCT_PX_LIST lines, a professional claim's
    service lines, or the facility claim's revenue lines."""
    claims = ev.get("claims") or []
    fac = next((c for c in claims if c.get("kind") == "837I"), None)
    claim_of, pos = {}, {}
    for cl in claims:
        for k, cid in enumerate(_j(cl.get("charge_ids")) or [], 1):
            claim_of[cid], pos[cid] = cl["claim_id"], k
    off = {"on_claim": False, "claim_ids": None, "claim_id": None, "claim_ref": None, "line": None,
           "source_ref": f"finding:{fid}" if fid else None}
    har = row.get("hsp_account_id")
    if kind == "dx" and row["record"] == "hospital":
        b = src.get("billed")
        if not (b and fac and b.get("line")):
            return off
        n = int(b["line"])
        ref = f"Diagnosis {n}" + ((" (principal)" if ev.get("setting") in INPATIENT else " (first-listed)") if n == 1
                                   else "")
        return {"on_claim": True, "claim_ids": fac["claim_id"], "claim_id": fac["claim_id"], "claim_ref": ref,
                "line": n, "source_ref": f"account_dx:{har}#{n}"}
    if kind == "dx":
        mine_ = {ch["charge_id"]: ch for ch in ev.get("pro_charges") or []}
        for cl in claims:
            mine_.update({k: v for k, v in ((_CLAIM_CTX.get(cl["claim_id"]) or {}).get("lines") or {}).items()
                          if k not in mine_})
        pointing = [ch for ch in mine_.values() if ch.get("prov_id")
                    and code in [_u(c) for c in _j(ch.get("dx")) or []]]
        on = [ch for ch in pointing if claim_of.get(ch["charge_id"])]
        src_ref = None
        if pointing:
            ch0 = pointing[0]
            src_ref = f"pro_charge:{ch0['charge_id']}#dx{[_u(c) for c in _j(ch0.get('dx')) or []].index(code) + 1}"
        if not on:
            return {**off, "source_ref": src_ref or off["source_ref"]}
        ids = list(dict.fromkeys(claim_of[ch["charge_id"]] for ch in on))
        # its place in each claim's diagnosis list (the order the service lines point to them), and those lines
        places = []
        for cid in ids:
            # the claim's diagnosis list from all of its charges, a package's other visits included
            charges = {**{ch["charge_id"]: ch for ch in ev.get("pro_charges") or []},
                       **((_CLAIM_CTX.get(cid) or {}).get("lines") or {})}
            order = list(dict.fromkeys(_u(c) for cid_ in sorted((c for c in claim_of if claim_of[c] == cid),
                                                                 key=lambda c: pos[c])
                                       for c in _j((charges.get(cid_) or {}).get("dx")) or []))
            n = order.index(code) + 1 if code in order else None
            lines_ = _lines_text([pos[ch["charge_id"]] for ch in on if claim_of[ch["charge_id"]] == cid])
            places.append((cid, n, f"Diagnosis {n}, for {lines_}" if n else lines_))
        ref = places[0][2] if len(places) == 1 else "; ".join(f"{cid}: {t}" for cid, _, t in places)
        return {"on_claim": True, "claim_ids": ",".join(ids), "claim_id": ids[0], "claim_ref": ref,
                "line": places[0][1], "source_ref": src_ref}
    if kind == "px":
        b = src.get("billed")
        if not (b and fac and b.get("line")):
            return off
        n = int(b["line"])
        return {"on_claim": True, "claim_ids": fac["claim_id"], "claim_id": fac["claim_id"], "claim_ref": f"Procedure {n}",
                "line": n, "source_ref": f"account_px:{har}#{n}"}
    ch, al = src.get("charge"), src.get("acct_line")
    if src.get("alt"):
        return off
    if ch:
        cid = claim_of.get(ch["charge_id"])
        if not cid:
            return {**off, "source_ref": f"pro_charge:{ch['charge_id']}"}
        return {"on_claim": True, "claim_ids": cid, "claim_id": cid, "claim_ref": f"Line {pos[ch['charge_id']]}",
                "line": pos[ch["charge_id"]], "source_ref": f"pro_charge:{ch['charge_id']}"}
    if al:
        if not fac:
            return {**off, "source_ref": f"account_lines:{har}#{al.get('line')}"}
        return {"on_claim": True, "claim_ids": fac["claim_id"], "claim_id": fac["claim_id"],
                "claim_ref": f"Line {al.get('line')}", "line": al.get("line"),
                "source_ref": f"account_lines:{har}#{al.get('line')}"}
    return off


def _enrich_lines(out: dict, con, refs: dict) -> None:
    """Each code line's id, its place on a claim, its issues and what accepting them does, whether it can go on a
    claim now, and the evidence that supports it (p360_coding_code_citation)."""
    from ccc.reconcile.explain import _who  # noqa: PLC0415

    minutes = _case_claims()["minutes"]
    pat_notes: dict[str, dict] = {}
    pat_flows: dict[str, list] = {}
    pat_spans: dict[str, dict] = {}
    for csn, lc in _LINE_CTX.items():
        for n in lc["ev"].get("notes") or []:
            pat_notes.setdefault(lc["pid"], {})[n["note_id"]] = n
        pat_flows.setdefault(lc["pid"], []).extend(lc["ev"].get("flowsheet") or [])
        for r in (lc["body"].get("codes") or {}).get("recomputed") or []:
            pat_spans.setdefault(lc["pid"], {}).setdefault(r["code"], []).append((csn, r.get("span_ids") or []))
    cxs: dict[str, dict] = {}
    seen_ids: set[str] = set()
    for row in out["p360_coding_code"]:
        src = row.pop("_src", None) or {}
        csn = str(row["pat_enc_csn_id"])
        lc = _LINE_CTX.get(csn) or {}
        ev, body = lc.get("ev") or {}, lc.get("body") or {}
        code = _u(row["code"])
        kind = src.get("kind") or ("dx" if row["family"] == "icd10cm" else "px" if row["family"] == "icd10pcs"
                                   else "service")
        rid = f"k-{csn}-{row['record']}-{code}" + (f"-{row['tx_id']}" if kind in ("service", "revenue")
                                                    and row.get("tx_id") else "")
        base, n = rid, 2
        while rid in seen_ids:
            rid, n = f"{base}-{n}", n + 1
        seen_ids.add(rid)
        row["code_row_id"], row["kind"] = rid, kind
        # Anesthesia time is charge data the coding DB doesn't carry: the case's charge gives it
        row["anesthesia_minutes"] = minutes.get((src.get("charge") or {}).get("charge_id")) if kind == "service" else None
        if kind == "service" and src.get("charge") and row["record"] == "professional":
            row["place_of_service"] = place_of_service(src["charge"], ev)
        # issues on the line, the ones that change the claim first
        mine = {f["finding_id"] for f in lc.get("fs") or []}
        views = [v for v in body.get("findings") or [] if v.get("finding_id") in mine]
        rec = "facility_claim" if row["record"] == "hospital" else "pro_claim"
        place0 = _claim_place(row, src, ev, kind, code, None)
        issues = []
        for v in views:
            if v.get("record") != rec:
                continue
            if kind == "service" and v.get("charge_id") and (src.get("charge") or {}).get("charge_id") != v["charge_id"]:
                continue
            role = _line_role(v, code, place0["on_claim"])
            if role:
                issues.append((role, v))
        issues.sort(key=lambda x: KIND_ORDER.index(x[0]))
        fids = list(dict.fromkeys(v["finding_id"] for _, v in issues))
        row["finding_ids"] = ",".join(fids) or None
        row["finding_id"] = fids[0] if fids else row.get("finding_id")
        row["change_kind"] = ",".join(dict.fromkeys(r for r, _ in issues)) or None
        place = _claim_place(row, src, ev, kind, code, row["finding_id"])
        row.update(place)
        # can it go on a claim now
        row["can_add"] = row["can_add_reason"] = row["blocked_by"] = None
        if not row["on_claim"]:
            q = src.get("candidate") or next((v for _, v in issues if v.get("type") == "missing_documentation"), None)
            if q:
                qq = q.get("query") or {}
                to = qq.get("to") or {}
                who = (_who({"name": to.get("name"), "credential": to.get("credential")}) if to.get("name") else None) or \
                    _who(ev.get("attending") or {}) or "the physician"
                cond = qq.get("condition") or "the documentation"
                row["can_add"], row["blocked_by"] = False, q["finding_id"]
                row["can_add_reason"] = (f"Waits for {who}'s answer to the query about "
                                         f"{'his' if ev.get('sex') == 'M' else 'her'} {cond}" if qq.get("kind") ==
                                         "transcript" else f"Waits for {who}'s answer to the query about the {cond}")
            elif not row["supported"]:
                row["can_add"], row["can_add_reason"] = False, "The record doesn't support it"
            elif not _visit_signed(ev):
                draft = next((n for n in ev.get("notes") or [] if n.get("pending_signature")), {})
                who = _who(draft.get("author") or ev.get("attending") or {}) or "The physician"
                row["can_add"], row["can_add_reason"] = False, f"{who}'s note for this visit isn't signed yet"
            else:
                row["can_add"] = True
        # why the record supports it
        if row["supported"]:
            if csn not in cxs:
                pid = lc.get("pid")
                cxs[csn] = {
                    "csn": csn, "on": _date((ev.get("times") or {}).get("service_date") or ev["encounter"].get("discharge_ts")
                                            or ev["encounter"].get("admit_ts")),
                    "inpatient": ev.get("setting") in INPATIENT, "notes": pat_notes.get(pid, {}),
                    "enc_notes": ev.get("notes") or [], "lab": ev.get("lab") or [], "mar": ev.get("mar") or [],
                    "flowsheet": ev.get("flowsheet") or [], "orders": ev.get("orders") or [],
                    "transcripts": ev.get("transcripts") or [], "all_flowsheet": pat_flows.get(pid, []), "refs": refs,
                    "checks": body.get("checks") or [], "con": con,
                    "path_a": bool(((body.get("paths") or {}).get("A") or {}).get("available")),
                    "path_a_model": ((body.get("paths") or {}).get("A") or {}).get("model"), "minutes": minutes,
                    "patient_spans": {c: [sid for c_, sids in lst if c_ != csn for sid in sids]
                                      for c, lst in pat_spans.get(pid, {}).items()},
                    "visit_signed": _visit_signed(ev), "account_lines": ev.get("account_lines") or []}
            setting_codes = {c for v in views for c in _setting_codes(v)}
            review = next((v.get("review") for _, v in issues if v.get("type") == "level_review"), None)
            ln = {"code": code, "kind": kind, "record": row["record"], "supported": True, "family": row["family"],
                  "drg_role": row.get("drg_role"), "drg_role_note": row.get("drg_role_note"),
                  "poa": row.get("poa") or row.get("poa_supported"), "poa_supported": row.get("poa_supported"),
                  "poa_billed": row.get("poa"), "service_date": row.get("service_date"),
                  "modifiers": row.get("modifiers"), "units": row.get("units"), "label": row.get("label"),
                  "charge": src.get("charge"), "acct_line": src.get("acct_line"), "rec": src.get("rec"),
                  "px": src.get("rpx"), "review": review, "from_uncertain": code in setting_codes,
                  "pro_charges": src.get("pro_charges"), "claim_charges": [
                      ch for cl in ev.get("claims") or [] for ch in ((_CLAIM_CTX.get(cl["claim_id"]) or {})
                                                                     .get("lines") or {}).values()]
                  if src.get("pro_charges") else None}
            sup = support.support(ln, cxs[csn])
            if sup and src.get("pro_charges") and not sup["signed_record"]:
                # A physician's diagnosis the linker finds no signed statement for: not assessed, and said so
                row["supported"], sup = None, None
                row["line_note"] = "The linker finds no signed statement of it in the physicians' notes"
            if sup:
                fb = sup["found_by"]
                if row["on_claim"]:
                    fb["checks"].append(f"On claim {row['claim_id']} as {row['claim_ref']}" if "," not in
                                        (row.get("claim_ids") or "") else f"On claims {_and(row['claim_ids'].split(','))}"
                                        f", as {row['claim_ref']}")
                row["support_summary"], row["support_found_by"] = sup["summary"], json.dumps(fb, default=str)
                for i, c in enumerate(sup["citations"], 1):
                    out["p360_coding_code_citation"].append({
                        "code_row_id": rid, "seq": i, **{k: c.get(k) for k in CITE_COLS},
                        "result_time": _ts(c.get("result_time")), "simulated": True})


def _query_lines(out: dict, bodies: dict) -> None:
    """A question the recording raises can touch a code on another encounter of the same episode (Z87.891 on the
    surgery account, after the 29 October visit's recording has him smoking): that line lists the open query too."""
    for csn, body in bodies.items():
        for v in (body or {}).get("findings") or []:
            q = v.get("query") or {}
            if q.get("kind") != "transcript" or (v.get("status") or "open") not in demo.OPEN:
                continue
            gone = {str(c).replace(".", "") for c in (q.get("codes") or {}).get("remove") or []}
            if not gone:
                continue
            mine = next((r for r in out["p360_coding_code"] if str(r["pat_enc_csn_id"]) == str(csn)), None)
            if not mine:
                continue
            for r in out["p360_coding_code"]:
                if (r["pat_id"], r["episode_id"]) != (mine["pat_id"], mine["episode_id"]) or \
                        str(r["pat_enc_csn_id"]) == str(csn) or str(r["code"]).replace(".", "") not in gone:
                    continue
                fids = [x for x in (r.get("finding_ids") or "").split(",") if x]
                if v["finding_id"] not in fids:
                    r["finding_ids"] = ",".join(fids + [v["finding_id"]])
                    r["finding_id"] = r.get("finding_id") or v["finding_id"]
                    r["change_kind"] = ",".join(dict.fromkeys([x for x in (r.get("change_kind") or "").split(",") if x]
                                                              + ["none"]))


def _link_lines(out: dict) -> None:
    """Which professional service lines point to each diagnosis row (service_row_ids), and the diagnosis rows each
    service line points to (dx_row_ids). A claim lists each diagnosis once: when a package claim carries another
    visit's line (0500F on the global obstetric claim), that line points to the delivery's own row, and a second row
    for the same code on the same claims goes."""
    rows = out["p360_coding_code"]
    pro = [r for r in rows if r["kind"] == "dx" and r["record"] == "professional"]
    claims_of = {r["code_row_id"]: set(filter(None, (r.get("claim_ids") or "").split(","))) for r in pro}
    drop = set()
    for a in pro:
        for b in pro:
            if a is b or b["code_row_id"] in drop or _u(a["code"]) != _u(b["code"]) or \
                    a["pat_enc_csn_id"] == b["pat_enc_csn_id"]:
                continue
            ca, cb = claims_of[a["code_row_id"]], claims_of[b["code_row_id"]]
            if ca and ca <= cb and (ca < cb or a["pat_enc_csn_id"] > b["pat_enc_csn_id"]):
                drop.add(a["code_row_id"])
                break
    if drop:
        out["p360_coding_code"] = rows = [r for r in rows if r["code_row_id"] not in drop]
        out["p360_coding_code_citation"] = [c for c in out["p360_coding_code_citation"] if c["code_row_id"] not in drop]
        pro = [r for r in pro if r["code_row_id"] not in drop]
    by_claim = {(cid, _u(r["code"])): r for r in pro for cid in claims_of[r["code_row_id"]]}
    by_csn = {(r["pat_enc_csn_id"], _u(r["code"])): r for r in pro}
    for r in rows:
        if r["kind"] != "service" or r["record"] != "professional" or not r.get("dx_pointers"):
            continue
        ids = []
        for c in r["dx_pointers"].split(","):
            d = by_claim.get((r.get("claim_id"), _u(c))) or by_csn.get((r["pat_enc_csn_id"], _u(c)))
            if d:
                ids.append(d["code_row_id"])
                d["service_row_ids"] = ",".join(filter(None, [d.get("service_row_ids"), r["code_row_id"]]))
        r["dx_row_ids"] = ",".join(ids) or None


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _verify_quotes(out: dict) -> None:
    """Every note quote, in both citation tables, is the note's own text at its span. The same words spaced another
    way take the note's exact text; anything else fails the build."""
    from ccc.reconcile.explain import snap  # noqa: PLC0415

    texts = {r["NOTE_ID"]: r["NOTE_TEXT"] for r in out["HNO_NOTE_TEXT"]}
    bad = []
    for table, key in (("p360_coding_citation", "finding_id"), ("p360_coding_code_citation", "code_row_id")):
        for c in out[table]:
            if c.get("kind") != "note" or not c.get("note_id"):
                continue
            t = texts.get(c["note_id"])
            q = c.get("quote")
            if t is None or not q:
                bad.append(f"{table} {c[key]} #{c['seq']}: note {c['note_id']} isn't in HNO_NOTE_TEXT or has no quote")
                continue
            s_, e_ = c.get("span_start"), c.get("span_end")
            if not isinstance(s_, int) or not isinstance(e_, int):
                s_, e_ = snap(t, None, None, q)
            if support.verify(t, s_, e_, q):
                c["span_start"], c["span_end"] = s_, e_
                continue
            if isinstance(s_, int) and isinstance(e_, int) and _norm(t[s_:e_]) == _norm(q):
                c["span_start"], c["span_end"], c["quote"] = s_, e_, t[s_:e_]
                continue
            bad.append(f"{table} {c[key]} #{c['seq']}: {c['note_id']} [{s_}, {e_}) reads {t[s_:e_]!r}, quote {q!r}"
                       if isinstance(s_, int) and isinstance(e_, int) else f"{table} {c[key]} #{c['seq']}: "
                       f"{c['note_id']} has no span for {q!r}")
    if bad:
        raise ValueError("Quotes that don't match their signed note word for word:\n  " + "\n  ".join(bad))


def write_code_lines(con, rows: list[dict]) -> int:
    """The code lines as the command center's server reads them (table code_line, one row per line, with csn)."""
    cols = T["p360_coding_code"] + [("csn", "VARCHAR")]
    con.execute("CREATE OR REPLACE TABLE code_line (" + ", ".join(f'"{c}" {t}' for c, t in cols) + ")")
    if rows:
        con.executemany(f"INSERT INTO code_line VALUES ({', '.join('?' * len(cols))})",
                        [[r.get(c) for c, _ in T["p360_coding_code"]] + [str(r["pat_enc_csn_id"])] for r in rows])
    return len(rows)


# --- claims: history, remittances and what the record supports ----------------------------------------------------------
_CLAIM_CTX: dict[str, dict] = {}
CARC_WORDS = {"1": "deductible", "2": "coinsurance", "3": "copay", "16": "missing information",
              "45": "contractual adjustment", "97": "included in another service"}
GLOBAL_OB = {"59400", "59510", "59610", "59618"}


def _case_claims() -> dict:
    """What the case files say about claims that the database doesn't hold: the payer's claim numbers and notes, the 835
    payments, the anesthesia minutes and each case's clock (expected.json as_of)."""
    d: dict = {"claims": {}, "remits": {}, "minutes": {}, "as_of": {}}
    for f in sorted(paths.CASES.glob("c*/case.json")) if paths.CASES.exists() else []:
        case = json.loads(f.read_text(encoding="utf-8"))
        exp = f.parent / "expected.json"
        as_of = json.loads(exp.read_text(encoding="utf-8")).get("as_of") if exp.exists() else None
        for cl in case.get("claims") or []:
            d["claims"][cl["claim_id"]] = cl
            d["as_of"][cl["claim_id"]] = _ts(as_of)
        for r in case.get("remits") or []:
            d["remits"].setdefault(r["claim_id"], r)
        for ch in case.get("pro_charges") or []:
            if ch.get("anesthesia_minutes"):
                d["minutes"][ch["charge_id"]] = ch["anesthesia_minutes"]
    return d


def _remit_allowed(r: dict, cl: dict) -> float | None:
    if r.get("allowed") is not None:
        return round(float(r["allowed"]), 2)
    co = sum(float(x["amount"]) for x in r.get("carc") or [] if x.get("group") == "CO")
    return round(float(cl.get("billed") or 0) - co, 2) if cl.get("billed") is not None else None


def _claim_history(out: dict, con) -> None:
    """HSP_CLAIM_PRINT's payer number, acceptance, payment, expected payment and status; one CL_RMT_CLM_INFO row per 835
    payment (the case's, or one built from the claim when the case says it's paid); and p360_coding_claim_event, what has
    happened so far. Responses that come only when a demo action runs (the replacement claims) stay out: the command
    center streams those live."""
    data = _case_claims()
    lags, rates = {}, {}
    for cid, r in data["remits"].items():
        cl = data["claims"].get(cid) or {}
        sub, paid_ts, allowed = _ts(cl.get("submitted_ts")), _ts(r.get("ts")), _remit_allowed(r, cl)
        if sub and paid_ts:
            lags.setdefault(cl.get("payer_id"), (paid_ts.date() - sub.date()).days)
        if allowed:
            rates.setdefault(cl.get("payer_id"), float(r.get("paid") or 0) / allowed)
    rmt_ids = Ids(BASE)
    bill_after = next((r["CONTACT_DATE"] for r in out["PAT_ENC"] if r["PAT_ENC_CSN_ID"] == PLANNED_POSTPARTUM), None)
    for row in out["HSP_CLAIM_PRINT"]:
        cid = row["CLAIM_PRINT_ID"]
        cx = _CLAIM_CTX.get(cid) or {}
        cl = {**(cx.get("claim") or {}), **(data["claims"].get(cid) or {})}
        billed_allowed, supported = _claim_amounts(cid, cl, cx, out["p360_coding_account"], data["minutes"], con)
        remit = _remit(cid, cl, cx, billed_allowed, data, lags, rates, rmt_ids)
        events = _claim_events(cid, cl, cx, remit, data)
        last = events[-1] if events else {}
        status = ("accepted" if last.get("source") == "Payer 277CA" else "submitted") \
            if last.get("status") in ("accepted", "submitted") else (last.get("status") or _claim_status(cl.get("status")))
        row.update({"PAYER_CLAIM_NUMBER": cl.get("payer_claim_number") or (remit or {}).get("ICN"),
                    "ACCEPTED_DATE": next((_date(e["ts"]) for e in events if e["source"] == "Payer 277CA"
                                           and e["status"] == "accepted"), None),
                    "PAID_DATE": (remit or {}).get("PAYMENT_DATE"), "PAID_AMT": (remit or {}).get("CLAIM_PAID_AMT"),
                    "EXPECTED_PAYMENT": supported, "DENIAL_REASON": None, "CLAIM_STATUS": status,
                    "NOTE": f"Simulated claim. {cl['note']}" if cl.get("note") else "Simulated claim"})
        if remit:
            out["CL_RMT_CLM_INFO"].append({k: v for k, v in remit.items() if not k.startswith("_")})
        out["p360_coding_claim_event"].extend(events)
        for a in out["p360_coding_account"]:
            if a["claim_id"] != cid:
                continue
            if a["account_kind"] == "professional" and a.get("price_billed") is None and billed_allowed is not None:
                a.update({"price_billed": billed_allowed, "price_supported": supported,
                          "payment_effect": round((supported or 0) - billed_allowed, 2)})
            codes = [ch["code"] for ch in (cx.get("lines") or {}).values()]
            if GLOBAL_OB & set(codes):
                a["scope"], a["scope_note"] = "episode", _package_note(codes, cl, bill_after)
            else:
                a["scope"], a["scope_note"] = "encounter", None
    for a in out["p360_coding_account"]:
        a.setdefault("scope", "encounter")
        a.setdefault("scope_note", None)


def _claim_amounts(cid: str, cl: dict, cx: dict, accts: list[dict], minutes: dict, con) -> tuple:
    """(allowed as billed, allowed as the record supports): the account's reprice when the engine priced the claim,
    otherwise the professional lines priced as billed (anesthesia by its base and time units)."""
    acc = next((a for a in accts if a["claim_id"] == cid and a.get("price_billed") is not None), None)
    if acc:
        return acc["price_billed"], acc["price_supported"]
    lines = sorted((cx.get("lines") or {}).values(), key=lambda ch: (str(ch.get("dos")), ch["charge_id"]))
    if cl.get("kind") != "837P" or not lines:
        return None, None
    priced = edits.price_pro_lines([{"code": ch["code"], "dos": ch.get("dos"), "charge_id": ch["charge_id"],
                                     "modifiers": _j(ch.get("modifiers")) or [], "units": ch.get("units") or 1,
                                     "anesthesia_minutes": minutes.get(ch["charge_id"])} for ch in lines],
                                   cl.get("payer_id"), lines[-1].get("dos"),
                                   "nonfacility" if cx.get("setting") == "clinic" else "facility", con=con)
    a = priced.get("allowed")
    return a, a


def _remit(cid: str, cl: dict, cx: dict, billed_allowed, data: dict, lags: dict, rates: dict, ids: "Ids") -> dict | None:
    r = data["remits"].get(cid)
    billed = round(float(cl.get("billed") or 0), 2)
    who = (cx.get("payer") or {}).get("name") or "The plan"
    if r:
        carc, allowed, paid = r.get("carc") or [], _remit_allowed(r, cl), round(float(r.get("paid") or 0), 2)
        ts, icn = _ts(r.get("ts")), r.get("payer_claim_number") or cl.get("payer_claim_number")
        note, rarc, cat = r.get("note"), r.get("rarc") or [], r.get("denial_category")
    elif (cl.get("status") or "").lower() == "paid" and billed_allowed:
        # Paid in the case without its 835: built from the claim at the payer's pace and share on its own 835s
        rate = rates.get(cl.get("payer_id"), 0.8)
        allowed = round(float(billed_allowed), 2)
        paid = round(allowed * rate, 2)
        pr_ = round(allowed - paid, 2)
        carc = [{"group": "CO", "code": "45", "amount": round(billed - allowed, 2)}] + \
            ([{"group": "PR", "code": "2", "amount": pr_}] if pr_ else [])
        ts = _remit_ts(_ts(cl.get("submitted_ts")), lags.get(cl.get("payer_id"), 14), data["as_of"].get(cid))
        icn, rarc, cat = cl.get("payer_claim_number"), [], None
        note = "Simulated remittance built from the claim: " + (
            f"{who} paid the full allowed amount." if not pr_ else
            f"{who} paid {rate:.0%} of the allowed amount, and the patient owes the coinsurance.")
    else:
        return None
    pr = round(sum(float(x["amount"]) for x in carc if x.get("group") == "PR"), 2)
    return {"IMAGE_ID": ids(cid), "CLAIM_PRINT_ID": cid, "ICN": icn, "PAYMENT_DATE": _date(ts), "CLAIM_CHRG_AMT": billed,
            "ALLOWED_AMT": allowed, "CLAIM_PAID_AMT": paid, "PAT_RESP_AMT": pr,
            "CARC_TEXT": "; ".join(f"{x['group']}-{x['code']} {CARC_WORDS.get(str(x['code']), 'adjustment')} "
                                   f"{money(float(x['amount']))}" for x in carc) or None,
            "RARC_TEXT": "; ".join(str(x) for x in rarc) or None, "DENIAL_CATEGORY": cat, "NOTE": note, "_ts": ts}


def _remit_ts(sub, lag: int, as_of):
    """The 835 date: the payer's usual days after submission, on a weekday, never after the case's clock."""
    if not sub:
        return None
    d = sub.date() + dt.timedelta(days=lag)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    if as_of and d > as_of.date():
        d = as_of.date()
    return dt.datetime.combine(d, dt.time(6, 0))


def _claim_events(cid: str, cl: dict, cx: dict, remit: dict | None, data: dict) -> list[dict]:
    who = (cx.get("payer") or {}).get("name") or "The plan"
    kind = cl.get("kind") or "837"
    st, note = (cl.get("status") or "").lower(), cl.get("note") or ""
    sub, as_of = _ts(cl.get("submitted_ts")), data["as_of"].get(cid)
    ev: list[tuple] = []
    if st == "drafted":
        m = re.search(r"\bon (\d{1,2})/(\d{1,2})\b", note)
        when = dt.datetime((as_of or dt.datetime(2026, 12, 14)).year, int(m.group(1)), int(m.group(2)), 16) if m else \
            (as_of - dt.timedelta(hours=1) if as_of else None)
        ev.append((when, "Epic", "drafted", None, "Claim built after final coding; " +
                   ("set to go out with tonight's batch." if "tonight" in note else "not yet sent.")))
    elif st == "pending":
        codes = sorted({ch["code"] for ch in (cx.get("lines") or {}).values()})
        glob = [c for c in codes if c in GLOBAL_OB]
        msg = (f"The global package ({_and(glob + [c for c in codes if c not in glob])}) is held until the postpartum "
               f"visit, then billed once for the prenatal care, the delivery and the postpartum care." if glob else
               "Held in Epic; not yet sent.")
        ev.append((cx.get("discharge") or as_of, "Epic", "pending", None, msg))
    if sub:
        ev.append((sub, "Epic", "submitted", kind, f"Sent to the clearinghouse as an {kind}."))
        ev.append((sub + dt.timedelta(seconds=30), "Clearinghouse 999", "accepted", "IK5*A",
                   "The clearinghouse accepted the file; it passed the X12 syntax check."))
        ack = sub + dt.timedelta(minutes=2, seconds=30)
        if not as_of or ack <= as_of:
            icn = cl.get("payer_claim_number") or (remit or {}).get("ICN")
            ev.append((ack, "Payer 277CA", "accepted", "A2:20",
                       f"{who} accepted the claim for processing" + (f" as claim {icn}." if icn else ".")))
    if remit and remit.get("_ts"):
        pr = remit["PAT_RESP_AMT"]
        ev.append((remit["_ts"], "Payer 835", "paid", "CLP02 1",
                   f"{who} paid {money(remit['CLAIM_PAID_AMT'])} of the {money(remit['ALLOWED_AMT'])} allowed" +
                   (f"; the patient owes {money(pr)} coinsurance." if pr else ".")))
    return [{"claim_id": cid, "seq": i, "ts": ts, "source": src, "status": stt, "code": code, "message": msg,
             "simulated": True} for i, (ts, src, stt, code, msg) in enumerate(ev, 1)]


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _package_note(codes: list[str], cl: dict, bill_after) -> str:
    """The global maternity package: billed once for the whole pregnancy after the postpartum visit, and what the AMA's
    CPT 2027 transition guidance and the payer's bulletin say about a 2026 delivery whose postpartum visit is in 2027."""
    from ccc.codebuilder import rules as cb_rules  # noqa: PLC0415

    nc = next((r for r in cb_rules.OTHER if r["rule_id"] == "NCMEDICAID-MATERNITY-2027"), {})
    glob = [c for c in codes if c in GLOBAL_OB]
    rest = [c for c in codes if c not in GLOBAL_OB]
    when = f" (about {bill_after.day} {bill_after:%B %Y})" if bill_after else ""
    spans = bool(bill_after and bill_after.year >= 2027)
    s = (f"A global obstetric package: {_and(glob)}" + (f", with {_and(rest)} from the first prenatal visit" if rest
                                                         else "") +
         f", billed once after the postpartum visit{when} for the prenatal care, the delivery and the postpartum care, "
         f"and pending until then.")
    if spans:
        s += (" The AMA's transition guidance reports a 2026 delivery with its 2026 global code even when the "
              "postpartum care falls in 2027, and lets postpartum visits from 1 January 2027 be reported as E/M visits "
              "with modifier TH (rule CPT2027-LABOR).")
    if cl.get("payer_id") in ((nc.get("body") or {}).get("payers") or []):
        s += (" NC Medicaid allows the global codes for pregnancies whose postpartum visit comes before 1 January 2027, "
              "removes them from its fee schedule on that date, and from 1 September 2026 encourages E/M visits with "
              "modifier TH for prenatal care when the delivery or the postpartum visit is expected after it (rule "
              "NCMEDICAID-MATERNITY-2027).")
        if spans:
            s += (" The bulletin doesn't say how to bill the delivery when the postpartum visit falls in 2027, so the "
                  "practice settles this package with the plan.")
    return s


PLANNED_POSTPARTUM = demo.PLANNED_POSTPARTUM


def _planned_postpartum(out: dict, visits: dict, seq_by_ep: dict) -> None:
    mom = next((r for r in out["PAT_ENC"] if r["PAT_ENC_CSN_ID"] == 9100000005), None)
    nv = visits.get(91000004)
    if mom is None or not nv or any(r["PAT_ENC_CSN_ID"] == PLANNED_POSTPARTUM for r in out["PAT_ENC"]):
        return
    when = nv["date"]
    clinic = next((r for r in out["PAT_ENC"] if r["PAT_ID"] == "Z1009001" and r["ENC_TYPE_C"] == 101), None)
    start = dt.datetime.combine(when, dt.time(9, 30))
    out["PAT_ENC"].append({"PAT_ENC_CSN_ID": PLANNED_POSTPARTUM, "PAT_ID": "Z1009001", "CONTACT_DATE": when,
                           "ENC_TYPE_C": 101, "APPT_STATUS_C": 1, "DEPARTMENT_ID": (clinic or mom)["DEPARTMENT_ID"],
                           "VISIT_PROV_ID": (clinic or mom)["VISIT_PROV_ID"], "APPT_TIME": start, "ENC_CLOSE_TIME": None,
                           "ENC_CLOSED_YN": "N", "INPATIENT_DATA_ID": None})
    seq_by_ep[91000004] = seq_by_ep.get(91000004, 0) + 1
    out["EPISODE_LINK"].append({"EPISODE_ID": 91000004, "LINE": seq_by_ep[91000004], "PAT_ENC_CSN_ID": PLANNED_POSTPARTUM,
                                "PAT_ID": "Z1009001"})
    out["p360_coding_encounter"].append({
        "pat_enc_csn_id": PLANNED_POSTPARTUM, "pat_id": "Z1009001", "episode_id": 91000004, "hsp_account_id": None,
        "account_label": "Part of the global obstetric package (59510) on the physician group's claim; no hospital "
                         "account", "seq": seq_by_ep[91000004], "kind": "postpartum", "label": "Postpartum visit",
        "setting": "outpatient", "status": "planned", "contact_date": when, "start_time": start, "end_time": None,
        "open_findings": 0, "critical_findings": 0, "simulated": True})


def _setting_codes(v: dict) -> list[str]:
    """The codes a setting correction puts on the claim: the first-listed sign, then the others it adds."""
    ch = (v or {}).get("change") or {}
    if v.get("type") != "invalid_for_setting" or not ch.get("first_listed") or not ch.get("add"):
        return []
    return [str(c).replace(".", "") for c in [ch["first_listed"]] + list(ch["add"])]


REV_WORDS = {"0110": "Room and board, private", "0120": "Room and board, semi-private",
             "0122": "Room and board, obstetrics", "0171": "Newborn nursery, level I",
             "0206": "Intermediate intensive care", "0250": "Pharmacy", "0258": "IV solutions",
             "0260": "IV therapy", "0270": "Medical and surgical supplies", "0272": "Sterile supplies",
             "0300": "Laboratory", "0301": "Chemistry", "0302": "Immunology", "0305": "Hematology",
             "0306": "Microbiology", "0324": "Chest x-ray", "0360": "Operating room", "0370": "Anesthesia",
             "0390": "Blood processing and storage", "0391": "Blood administration", "0410": "Respiratory services",
             "0450": "Emergency room", "0470": "Audiology", "0636": "Drugs that need detailed coding",
             "0710": "Recovery room", "0720": "Labor and delivery", "0762": "Observation room",
             "0771": "Vaccine administration"}
POS_WORDS = {"11": "office", "21": "inpatient hospital", "22": "on-campus outpatient hospital",
             "23": "emergency room, hospital"}


def place_of_service(ch: dict, ev: dict) -> str:
    """The CMS place of service of a professional line: the charge's own, else the ED physician's emergency room (23),
    an inpatient stay (21), an observation stay or hospital outpatient surgery (22), or the office (11)."""
    if ch.get("place_of_service"):
        return str(ch["place_of_service"])
    from ccc.codebuilder import profee  # noqa: PLC0415

    setting = ev.get("setting")
    notes = [n for n in ev.get("notes") or [] if n.get("author_id") == ch.get("prov_id")]
    ed_doc = any(n.get("kind") == "ed" for n in notes)
    if profee.family_for(ch["code"]) == "emergency" or (ch["code"] in ("99291", "99292") and ed_doc):
        return "23"
    if setting in INPATIENT:
        return "21"
    if setting in ("observation", "emergency", "outpatient_surgery"):
        return "22"
    return "11"


def _blank_line() -> dict:
    return {c: None for c, _ in T["p360_coding_code"]} | {"simulated": True}


def _code_row(pid, ep, e, har, claim, record, c, r, on, by_code_f, assigned, supported, inpatient=True) -> dict:
    code = c["code"]
    fam = family_of(code)
    first = c.get("line") == 1
    # The code's part in the DRG as the record supports it; a code the record doesn't support keeps its part as billed
    src = r if (r and r.get("drg_role")) else c
    role = src.get("drg_role") or (("principal" if inpatient else "first_listed") if first else "secondary")
    return {**_blank_line(), "pat_id": pid, "episode_id": ep, "pat_enc_csn_id": int(e["csn"]), "hsp_account_id": har,
            "claim_id": claim, "record": record, "family": fam, "code": dotted(code) if fam == "icd10cm" else code,
            "label": c.get("label") or code_name(code, on),
            "role": ("principal" if inpatient else "first_listed") if first else "secondary",
            "line": c.get("line"), "poa": c.get("poa") if assigned and inpatient else None,
            "poa_supported": (r or {}).get("poa") if inpatient else None,
            "cc_mcc": None if not inpatient or role in ("principal", "first_listed") else
            (src.get("cc_mcc") or c.get("cc_mcc") or (r or {}).get("cc_mcc")),
            "drg_role": role, "drg_role_note": src.get("drg_role_note"),
            "assigned": assigned, "supported": supported, "finding_id": by_code_f.get(code)}


_TX: dict = {}


def _tx(ids: "Ids", key: tuple) -> int:
    _TX[key] = str(ids(key))
    return int(_TX[key])


def _result_id(c: dict, f: dict, refs: dict) -> str | None:
    """The Clarity id of a cited result: <ORDER_PROC_ID>-<LINE> for a lab, <FSD_ID>-<LINE> for a vital,
    <ORDER_MED_ID>-<LINE> for a medication and <ORDER_PROC_ID> for an order."""
    m = re.match(r"^(lab|flowsheet|mar|orders):([^@]+)@(.+)$", c.get("result_ref") or "")
    if not m:
        return None
    table, what, when = m.groups()
    t = _ts(when)
    if not t:
        return None
    hit = refs.get((table, str(f["pat_enc_csn_id"]), what, _minute(t)))
    if hit is None:  # cited from another encounter of the patient (a newborn's finding citing the mother's MAR)
        hit = next((v for k, v in refs.items() if len(k) == 4 and k[0] == table and k[3] == _minute(t)
                    and (k[2] == what or str(k[2]).lower().startswith(what.lower()))), None)
    return hit


def _minute(t) -> str:
    t = _ts(t) if not isinstance(t, dt.datetime) else t
    return t.strftime("%Y-%m-%dT%H:%M") if t else ""


def _patient_row(pid: str, ev: dict, att: str | None) -> dict:
    p = ev.get("patient") or {}
    base = {}
    rows = _bronze("SELECT * FROM '{B}/PATIENT.parquet' WHERE PAT_ID = ?", [pid])
    if rows:
        cols = [c for c, _ in T["PATIENT"]]
        base = dict(zip(cols, rows[0][:len(cols)]))
    first_, middle, last_ = demo.name_parts(p.get("name"))
    first, last = (first_ or base.get("PAT_FIRST_NAME") or ""), (last_ or base.get("PAT_LAST_NAME") or "")
    line, city, county, zip_ = HOMES.get(pid, (None, None, None, None))
    return {**{c: None for c, _ in T["PATIENT"]}, **base,
            "PAT_ID": pid, "PAT_MRN_ID": base.get("PAT_MRN_ID") or p.get("mrn"),
            "PAT_NAME": base.get("PAT_NAME") or f"{last.upper()},{(first + ' ' + middle).strip().upper()}",
            "PAT_FIRST_NAME": base.get("PAT_FIRST_NAME") or first,
            "PAT_LAST_NAME": base.get("PAT_LAST_NAME") or last,
            "BIRTH_DATE": base.get("BIRTH_DATE") or _date(p.get("birth_date")),
            "SEX_C": base.get("SEX_C") or {"F": 1, "M": 2}.get(p.get("sex"), 3),
            "ETHNIC_GROUP_C": base.get("ETHNIC_GROUP_C") or 2,
            "MARITAL_STATUS_C": base.get("MARITAL_STATUS_C") or (1 if pid == "Z1009002" else 2), "PAT_STATUS_C": 1,
            "ADD_LINE_1": line or base.get("ADD_LINE_1"), "CITY": city or base.get("CITY"), "STATE": "NC",
            "COUNTY": county or base.get("COUNTY"), "ZIP": zip_ or p.get("zip") or base.get("ZIP"),
            "CUR_PCP_PROV_ID": PCP.get(pid) or base.get("CUR_PCP_PROV_ID") or att}


def _claim_status(s: str | None) -> str:
    s = (s or "").lower()
    return {"pending": "drafted", "draft": "drafted", "drafted": "drafted", "hold": "held", "held": "held",
            "submitted": "submitted", "accepted": "accepted", "acknowledged": "accepted", "rejected": "rejected",
            "paid": "paid", "denied": "denied"}.get(s, s or "submitted")


def _tob(setting: str | None) -> str:
    return {"inpatient": "0111", "obstetric_inpatient": "0111", "newborn": "0111", "observation": "0131",
            "emergency": "0131", "outpatient_surgery": "0131"}.get(setting or "", "0131")


def _speaker(tu: dict, t: dict) -> str | None:
    name = tu.get("speaker") or ""
    sp = next((s for s in t.get("speakers") or [] if s.get("id") == tu.get("speaker_id")), {})
    cred = str(sp.get("credential") or "").upper()
    if cred in ("MD", "DO") or re.search(r",\s*(MD|DO)\b", name):
        last = name.split(",")[0].split()[-1] if name else ""
        return f"Dr. {last}" if last else name
    return name.split(",")[0] if name else None


def _role(tu: dict) -> str:
    r = str(tu.get("role") or "").lower()
    if r in ("patient",):
        return "patient"
    if r in ("family", "spouse", "daughter", "son", "wife", "husband", "partner", "mother", "father", "caregiver"):
        return "family"
    if "nurse" in r or r in ("rn", "lpn"):
        return "nurse"
    return "clinician"


def _num(v):
    if v is None:
        return None
    return str(int(v)) if float(v).is_integer() else str(v)


_CON: list = [None]


def write(tables: dict[str, list[dict]], out_dir: Path, con) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    mem = duckdb.connect()
    manifest = {"generated_ts": db.now().isoformat(timespec="seconds"), "format": "parquet", "folder": str(out_dir),
                "simulated": True, "tables": {}, "id_ranges": RANGES,
                "engine_run": str(db.scalar("SELECT max(computed_ts) FROM engine_result", con=con)
                                  if "engine_result" in db.tables(con) else None),
                "case_data_sha256": _case_hash(), "owner": "build/export_p360.py",
                "notes": ["Clarity tables follow Patient 360's bronze columns where the table exists there; "
                          "PAT_ENC_CSN_ID is BIGINT.",
                          "HNO_NOTE_TEXT holds each note's full text in LINE 1, so citation spans index NOTE_TEXT.",
                          "CLAIM_PRINT_ID on ARPB_TRANSACTIONS and HSP_TRANSACTIONS links a charge to its current claim "
                          "(ours, not Epic's).",
                          "Derived tables (p360_*) are the platform's output, not Epic, and Simulated."]}
    for name, cols in T.items():
        rows = tables.get(name) or []
        cdef = ", ".join(f'"{c}" {t}' for c, t in cols)
        mem.execute(f'CREATE OR REPLACE TABLE "{name}" ({cdef})')
        if rows:
            mem.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" * len(cols))})',
                            [[r.get(c) for c, _ in cols] for r in rows])
        path = out_dir / f"{name}.parquet"
        mem.execute(f"COPY \"{name}\" TO '{path}' (FORMAT PARQUET)")
        manifest["tables"][name] = {"file": path.name, "rows": len(rows), "columns": [{"name": c, "type": t} for c, t in cols],
                                    "kind": "derived" if name.startswith("p360_") else "clarity"}
    action = out_dir / "p360_coding_action.parquet"
    if action.exists():
        n = mem.execute(f"SELECT count(*) FROM '{action}'").fetchone()[0]
        cols = [{"name": c, "type": t} for c, t, *_ in mem.execute(f"DESCRIBE SELECT * FROM '{action}'").fetchall()]
        manifest["tables"]["p360_coding_action"] = {"file": action.name, "rows": n, "columns": cols, "kind": "derived",
                                                     "owner": "E2 (build_actions)"}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8")
    return manifest


def _mirrors() -> dict[str, str]:
    """Encounters that mirror one Patient 360 already holds (case.json p360_csn): CSN -> Patient 360's CSN."""
    out = {}
    for f in sorted(paths.CASES.glob("c*/case.json")) if paths.CASES.exists() else []:
        try:
            case = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for e in case.get("encounters") or []:
            if e.get("p360_csn") and e.get("csn"):
                out[str(e["csn"])] = str(e["p360_csn"])
    return out


def _case_hash() -> str:
    h = hashlib.sha256()
    for p in sorted(paths.CASES.glob("c*/**/*")) if paths.CASES.exists() else []:
        if p.is_file() and p.suffix in (".json", ".txt"):
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    if not BRONZE.is_dir():
        print("Standalone coding export. Rerun after step 24 to link the Patient 360 records.")
    with db.connect(wait=300) as con:
        _CON[0] = con
        tables = build(con)
        tables.pop("_ids", None)
        m = write(tables, Path(a.out), con)
        n_lines = write_code_lines(con, tables["p360_coding_code"])
    print(f"  code_line (coding DB)        {n_lines:6d}")
    for name, t in m["tables"].items():
        print(f"  {name:28} {t['rows']:6d}")
    print(f"export: {sum(t['rows'] for t in m['tables'].values())} rows in {len(m['tables'])} tables -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
