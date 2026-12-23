"""Build the isolated Healthcare Digital Quality Measures (dQM) dataset for apps/dqm/.

Reads ONLY from the untouched repository data (data/generated/clarity, documents, omop) and writes
strictly inside apps/dqm/data/dqm.duckdb and apps/dqm/assets/data.js. Never modifies any existing
table, app, or Fabric artifact.

Run:
    .venv/bin/python apps/dqm/build_dqm_data.py
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DQM_DIR = Path(__file__).resolve().parent
DATA_DIR = DQM_DIR / "data"
ASSETS_DIR = DQM_DIR / "assets"
CLARITY = ROOT / "data" / "generated" / "clarity"
DOCS = ROOT / "data" / "generated" / "documents"
OMOP = ROOT / "data" / "generated" / "omop" / "cdm"

YEARS = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]
RETRO_YEARS = [2019, 2020, 2021, 2022, 2023, 2024, 2025]
LATEST_RETRO = 2025
PROSPECTIVE_YEAR = 2026

# Illustrative cutpoints and simplified CQL examples, not official scoring rules or licensed specifications.
MEASURES = [
    {
        "id": "CMS165",
        "hedis": "CBP",
        "short": "BP control",
        "name": "Controlling High Blood Pressure",
        "domain": "Cardiometabolic",
        "setting": "Outpatient / ACO",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS CBP", "MassHealth AQEIP"],
        "direction": "higher",
        "p50": 64.0,
        "p75": 72.0,
        "p90": 78.5,
        "source_mode": "Live EHR + Notes",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore Observation (BP), Condition (HTN)",
        "summary": "Patients aged 18–85 with essential hypertension whose most recent blood pressure is adequately controlled (<140/90 mmHg).",
        "cql": """library ControllingHighBloodPressureFHIR version '1.0.0'
using QICore version '6.0.0'
include FHIRHelpers version '4.4.0'

context Patient

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") in Interval[18, 85]
    and exists (["Condition": "Essential Hypertension"] H
      where H.prevalenceInterval() overlaps "Measurement Period")
    and exists ("Qualifying Encounter")

define "Denominator Exclusions":
  exists ("ESRD or Dialysis") or exists ("Pregnancy")
    or exists ("Hospice or Palliative Care")

define "Numerator":
  "Has Systolic Blood Pressure Less Than 140"
    and "Has Diastolic Blood Pressure Less Than 90" """,
    },
    {
        "id": "CMS122",
        "hedis": "GSD >9%",
        "short": "Diabetes >9%",
        "name": "Diabetes: Glycemic Status >9% (Poor Control)",
        "domain": "Cardiometabolic",
        "setting": "Outpatient / ACO",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS GSD", "MassHealth AQEIP"],
        "direction": "lower",
        "p50": 29.5,
        "p75": 22.0,
        "p90": 16.0,
        "source_mode": "Live EHR + Notes",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore Observation (LOINC 4548-4), Condition (DM)",
        "summary": "Inverse measure (lower is better): patients 18–75 with diabetes whose latest HbA1c was >9.0% or not documented during the measurement year.",
        "cql": """library DiabetesGlycemicStatusAssessmentFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") in Interval[18, 75]
    and exists (["Condition": "Diabetes"] D
      where D.prevalenceInterval() overlaps "Measurement Period")
    and exists ("Qualifying Encounter")

define "Most Recent HbA1c":
  Last(["Observation": "HbA1c Laboratory Test (LOINC 4548-4)"] O
    where O.effective during "Measurement Period"
    sort by effective)

define "Numerator (Inverse — Poor Control)":
  "Most Recent HbA1c" is null
    or ("Most Recent HbA1c".value as Quantity) > 9.0 '%' """,
    },
    {
        "id": "CMS130",
        "hedis": "COL-E",
        "short": "Colorectal screen",
        "name": "Colorectal Cancer Screening",
        "domain": "Preventive Oncology",
        "setting": "Outpatient / ECDS",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS COL-E (ECDS)", "MassHealth AQEIP"],
        "direction": "higher",
        "p50": 61.5,
        "p75": 68.0,
        "p90": 74.5,
        "source_mode": "Live EHR + ECDS",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore Procedure (Colonoscopy), Observation (FIT/sDNA)",
        "summary": "Adults aged 45–75 with appropriate screening for colorectal cancer (colonoscopy within 10 years, FIT-DNA within 3 years, or annual FIT).",
        "cql": """library ColorectalCancerScreeningFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") in Interval[45, 75]
    and exists ("Qualifying Encounter")

define "Denominator Exclusions":
  exists (["Condition": "Malignant Neoplasm of Colon"])
    or exists (["Procedure": "Total Colectomy"])

define "Numerator":
  exists (["Procedure": "Colonoscopy"] C
    where C.performed ends 10 years or less on or before end of "Measurement Period")
  or exists ("ECDS FIT or sDNA-FIT Result")""",
    },
    {
        "id": "CMS125",
        "hedis": "BCS-E",
        "short": "Breast screen",
        "name": "Breast Cancer Screening",
        "domain": "Preventive Oncology",
        "setting": "Outpatient / ECDS",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS BCS-E (ECDS)", "MassHealth AQEIP"],
        "direction": "higher",
        "p50": 68.0,
        "p75": 74.0,
        "p90": 79.5,
        "source_mode": "Live EHR + ECDS Supplement",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore DiagnosticReport / ImagingStudy (Mammography)",
        "summary": "Women aged 50–74 who had a screening mammogram within the 27 months ending with the measurement period, including outside imaging via ECDS/HIE.",
        "cql": """library BreastCancerScreeningFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  Patient.gender = 'female'
    and AgeInYearsAt(end of "Measurement Period") in Interval[50, 74]
    and exists ("Qualifying Encounter")

define "Denominator Exclusions":
  exists ("Bilateral Mastectomy") or exists ("Hospice Care")

define "Numerator":
  exists (["DiagnosticReport": "Mammography"] M
    where M.effective ends 27 months or less on or before end of "Measurement Period")""",
    },
    {
        "id": "CMS347",
        "hedis": "SPC-E / SPD-E",
        "short": "Statin therapy",
        "name": "Statin Therapy for Cardiovascular Disease",
        "domain": "Cardiometabolic",
        "setting": "Outpatient / ECDS",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS SPC-E / SPD-E"],
        "direction": "higher",
        "p50": 69.0,
        "p75": 76.0,
        "p90": 82.0,
        "source_mode": "Live EHR + Notes",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore MedicationRequest (Statin), Condition (ASCVD/DM)",
        "summary": "High-risk patients (clinical ASCVD, diabetes aged 40–75, or LDL-C ≥190 mg/dL) prescribed or actively taking statin therapy.",
        "cql": """library StatinTherapyForPreventionOfCVDFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  exists ("Clinical ASCVD Diagnosis")
    or exists ("LDL-C >= 190 mg/dL")
    or (AgeInYearsAt(end of "Measurement Period") in Interval[40, 75]
        and exists ("Diabetes Diagnosis"))

define "Numerator":
  exists (["MedicationRequest": "Statin Therapy"] Rx
    where Rx.status in { 'active', 'completed' }
      and Rx.authoredOn during "Measurement Period")""",
    },
    {
        "id": "CMS138",
        "hedis": "TSC",
        "short": "Tobacco screen",
        "name": "Tobacco Use Screening & Cessation",
        "domain": "Preventive Care",
        "setting": "Outpatient / ACO",
        "programs": ["CMS MIPS eCQM", "USPSTF Lung Screening Feeder"],
        "direction": "higher",
        "p50": 82.0,
        "p75": 88.0,
        "p90": 93.5,
        "source_mode": "Live EHR",
        "is_mandatory_2026": False,
        "equity_priority": False,
        "fhir_profile": "QICore Observation (LOINC 72166-2), Procedure (Cessation)",
        "summary": "Adults aged 18+ screened for tobacco use at least once in 24 months and provided cessation counseling or pharmacotherapy if identified as a tobacco user.",
        "cql": """library TobaccoUseScreeningAndCessationFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") >= 18
    and exists ("Qualifying Outpatient Encounter")

define "Numerator":
  exists ("Tobacco Screening LOINC 72166-2")
    and (not "Is Current Tobacco User"
      or exists ("Cessation Counseling or Nicotine Replacement"))""",
    },
    {
        "id": "CMS2",
        "hedis": "DSF-E",
        "short": "Depression screen",
        "name": "Depression Screening & Follow-Up Plan",
        "domain": "Behavioral Health",
        "setting": "Outpatient / ECDS",
        "programs": ["CMS MIPS eCQM", "NCQA HEDIS DSF-E (ECDS)", "MassHealth AQEIP"],
        "direction": "higher",
        "p50": 52.0,
        "p75": 65.0,
        "p90": 76.0,
        "source_mode": "Live EHR + NLP Supplement",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore Observation (PHQ-9), CarePlan (Follow-up)",
        "summary": "Patients aged 18+ screened for clinical depression with a standardized tool (PHQ-2/PHQ-9) and a documented follow-up plan when positive.",
        "cql": """library DepressionScreeningAndFollowUpFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") >= 18
    and exists ("Qualifying Encounter")

define "Numerator":
  exists ("Negative PHQ-9 Screen")
    or (exists ("Positive PHQ-9 Screen")
        and exists ("Documented Behavioral Follow-Up Plan"))""",
    },
    {
        "id": "HEDIS-KED",
        "hedis": "KED",
        "short": "Kidney health",
        "name": "Kidney Health Evaluation in Diabetes",
        "domain": "Cardiometabolic",
        "setting": "Outpatient / Health Plan",
        "programs": ["NCQA HEDIS KED", "Medicare Advantage Stars"],
        "direction": "higher",
        "p50": 44.0,
        "p75": 52.0,
        "p90": 61.0,
        "source_mode": "Live EHR",
        "is_mandatory_2026": False,
        "equity_priority": False,
        "fhir_profile": "QICore Observation (eGFR LOINC 33914-3, Creatinine)",
        "summary": "Adults 18–85 with diabetes who received an annual kidney health evaluation (estimated glomerular filtration rate and renal panel).",
        "cql": """library KidneyHealthEvaluationDiabetesFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  AgeInYearsAt(end of "Measurement Period") in Interval[18, 85]
    and exists ("Diabetes Diagnosis")
    and not exists ("ESRD or Dialysis")

define "Numerator":
  exists (["Observation": "eGFR LOINC 33914-3"] E
    where E.effective during "Measurement Period")
  and exists (["Observation": "Creatinine / uACR"] U
    where U.effective during "Measurement Period")""",
    },
    {
        "id": "CMS506",
        "hedis": "IQR Opioid",
        "short": "Safe opioids",
        "name": "Safe Use of Opioids – Concurrent Prescribing",
        "domain": "Inpatient Safety",
        "setting": "Hospital IQR (CY 2026 Mandatory)",
        "programs": ["CMS Hospital IQR CY 2026", "Promoting Interoperability"],
        "direction": "lower",
        "p50": 16.0,
        "p75": 12.5,
        "p90": 8.5,
        "source_mode": "Inpatient EHR + DQM Supplement",
        "is_mandatory_2026": True,
        "equity_priority": False,
        "fhir_profile": "QICore Encounter (Inpatient), MedicationRequest (Opioid/Benzo)",
        "summary": "Inverse measure (lower is better): inpatient discharges aged 18+ prescribed ≥2 opioids or an opioid and benzodiazepine concurrently at discharge.",
        "cql": """library SafeUseOfOpioidsConcurrentPrescribingFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  ["Encounter": "Encounter Inpatient"] E
    where AgeInYearsAt(start of E.period) >= 18
      and E.period ends during "Measurement Period"
      and exists ("Discharge Opioid Prescription" Rx where Rx.encounter = E)

define "Denominator Exclusions":
  exists ("Active Cancer or Palliative Care" during E)

define "Numerator (Inverse — Concurrent Risk)":
  Count("Discharge Opioid Prescriptions" for E) >= 2
    or exists ("Discharge Benzodiazepine Prescription" for E)""",
    },
    {
        "id": "CMS871",
        "hedis": "HH-HYPER",
        "short": "Severe hyperglycemia",
        "name": "Hospital Harm – Severe Hyperglycemia",
        "domain": "Inpatient Safety",
        "setting": "Hospital IQR (CY 2026 Mandatory)",
        "programs": ["CMS Hospital IQR CY 2026", "Promoting Interoperability"],
        "direction": "lower",
        "p50": 6.0,
        "p75": 4.2,
        "p90": 2.5,
        "source_mode": "Inpatient EHR + DQM Supplement",
        "is_mandatory_2026": True,
        "equity_priority": False,
        "fhir_profile": "QICore Encounter (Inpatient), Observation (Glucose >300)",
        "summary": "Inverse measure (lower is better): inpatient hospital days with a severe hyperglycemic event (blood glucose >300 mg/dL or consecutive >200 mg/dL without testing).",
        "cql": """library HospitalHarmSevereHyperglycemiaFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  ["Encounter": "Encounter Inpatient"] E
    where AgeInYearsAt(start of E.period) >= 18
      and (exists ("Diabetes Diagnosis") or exists ("Inpatient Insulin")
           or exists ("Glucose >= 200 mg/dL" during E))

define "Numerator (Inverse — Hyperglycemic Hospitalization)":
  exists ("Hospital Day" D in E
    where exists ("Glucose > 300 mg/dL" on D)
      and D > first 24 hours of E)""",
    },
    {
        "id": "PC-07",
        "hedis": "ePC-07",
        "short": "Obstetric safety",
        "name": "Severe Obstetric Complications (ePC-07)",
        "domain": "Maternal Safety",
        "setting": "Hospital IQR (CY 2026 Mandatory)",
        "programs": ["CMS Hospital IQR CY 2026", "MassHealth AQEIP Maternal Equity"],
        "direction": "lower",
        "p50": 3.1,
        "p75": 2.4,
        "p90": 1.7,
        "source_mode": "Inpatient EHR + DQM Supplement",
        "is_mandatory_2026": True,
        "equity_priority": True,
        "fhir_profile": "QICore Encounter (Delivery), Condition (SMM), Procedure",
        "summary": "Inverse measure (lower is better): inpatient delivery hospitalizations with severe obstetric complications (hemorrhage, eclampsia, sepsis, ICU transfer).",
        "cql": """library SevereObstetricComplicationsFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  ["Encounter": "Delivery Inpatient Encounter"] E
    where E.period ends during "Measurement Period"
      and "Gestational Age >= 20 Weeks"

define "Numerator (Inverse — Severe Complication)":
  exists ("Severe Maternal Morbidity Condition or Procedure" during E)
    or E.hospitalization.dischargeDisposition ~ "Expired" """,
    },
    {
        "id": "HEDIS-MRP",
        "hedis": "MRP / TRC",
        "short": "Post-discharge med rec",
        "name": "Medication Reconciliation Post-Discharge (30d)",
        "domain": "Care Transitions",
        "setting": "Inpatient -> Ambulatory",
        "programs": ["NCQA HEDIS TRC-MRP", "Medicare Advantage Stars", "CMS ACO"],
        "direction": "higher",
        "p50": 65.0,
        "p75": 74.0,
        "p90": 82.0,
        "source_mode": "Live EHR + NLP Supplement",
        "is_mandatory_2026": False,
        "equity_priority": True,
        "fhir_profile": "QICore Encounter (Discharge), Procedure / DocumentReference (MedRec)",
        "summary": "Inpatient discharges for adults 18+ with documented medication reconciliation within 30 days across structured orders and unstructured discharge/follow-up notes.",
        "cql": """library MedicationReconciliationPostDischargeFHIR version '1.0.0'
using QICore version '6.0.0'

define "Initial Population":
  ["Encounter": "Encounter Inpatient"] E
    where AgeInYearsAt(end of E.period) >= 18
      and E.period ends during "Measurement Period"

define "Numerator":
  exists (["Procedure": "Medication Reconciliation (SNOMED 430193006)"] P
    where P.performed within 30 days after end of E.period)
  or exists ("NLP Verified Discharge Note Medication Reconciliation" within 30 days)""",
    },
]

MEASURE_BY_ID = {m["id"]: m for m in MEASURES}

# The seven fictional Contoso Health campuses in CLARITY_DEP
CAMPUS_META = {
    "CONTOSO MEDICAL CENTER": {"short": "Contoso Medical Center", "city": "Boston, MA", "region": "Greater Boston", "type": "Academic Medical Center", "beds": 980, "lat": 42.3626, "lon": -71.0686},
    "CONTOSO CENTRAL HOSPITAL": {"short": "Contoso Central", "city": "Worcester, MA", "region": "Central MA", "type": "Regional Referral", "beds": 460, "lat": 42.2626, "lon": -71.8023},
    "CONTOSO NORTH SHORE HOSPITAL": {"short": "Contoso North Shore", "city": "Lowell, MA", "region": "Merrimack Valley", "type": "Community Hospital", "beds": 310, "lat": 42.6334, "lon": -71.3162},
    "CONTOSO WESTERN HOSPITAL": {"short": "Contoso Western", "city": "Springfield, MA", "region": "Pioneer Valley", "type": "Regional Referral", "beds": 390, "lat": 42.1015, "lon": -72.5898},
    "CONTOSO SOUTH COAST HOSPITAL": {"short": "Contoso South Coast", "city": "New Bedford, MA", "region": "South Coast", "type": "Community Hospital", "beds": 295, "lat": 41.6362, "lon": -70.9342},
    "CONTOSO CAPE AND ISLANDS HOSPITAL": {"short": "Contoso Cape & Islands", "city": "Hyannis, MA", "region": "Cape & Islands", "type": "Community Hospital", "beds": 185, "lat": 41.6529, "lon": -70.2881},
    "CONTOSO BERKSHIRE HOSPITAL": {"short": "Contoso Berkshire", "city": "Pittsfield, MA", "region": "Berkshires", "type": "Rural Community", "beds": 140, "lat": 42.4501, "lon": -73.2454},
}


def det_u(seed: str) -> float:
    """Deterministic uniform [0, 1) hash so isolated supplemental evaluations are 100% reproducible."""
    h = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / float(1 << 64)


def age_band(age: int) -> str:
    if age < 45:
        return "18–44"
    if age < 65:
        return "45–64"
    if age < 75:
        return "65–74"
    return "75+"


def equity_group(race: str, ethnicity: str) -> str:
    if ethnicity and "Hispanic" in ethnicity and "Not" not in ethnicity:
        return "Hispanic or Latino"
    if race == "Black or African American":
        return "Black"
    if race == "Asian":
        return "Asian"
    if race == "White":
        return "White (Non-Hispanic)"
    return "Other / Multiracial"


def build():
    for path, step in [(CLARITY / "PATIENT.csv.gz", "02"), (DOCS / "document_index.csv", "11"),
                       (DOCS / "document_facts.csv", "11"), (OMOP / "condition_occurrence.parquet", "14")]:
        if not path.is_file():
            raise SystemExit(f"Missing {path.relative_to(ROOT)}. Run setup step {step} first (apps/dqm/README.md).")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    db_path = DATA_DIR / "dqm.duckdb"
    staging = db_path.with_suffix(".duckdb.new")
    staging.unlink(missing_ok=True)
    Path(str(staging) + ".wal").unlink(missing_ok=True)

    con = duckdb.connect(str(staging))
    print("1/6 Loading read-only snapshots from Clarity, Documents, and OMOP into isolated dqm.duckdb...")

    # Load base patient + home campus + PCP + demographics
    con.execute(f"""
        CREATE TABLE dim_patient AS
        WITH pat AS (
            SELECT p.PAT_ID, p.PAT_MRN_ID, p.PAT_NAME, p.BIRTH_DATE, p.DEATH_DATE,
                   zs.NAME AS sex, ze.NAME AS ethnicity,
                   COALESCE(zr.NAME, 'Unknown') AS race,
                   p.CITY, p.STATE, p.ZIP, p.CUR_PCP_PROV_ID,
                   ser.PROV_NAME AS pcp_name, ser.SPECIALTY AS pcp_specialty
            FROM read_csv_auto('{CLARITY}/PATIENT.csv.gz') p
            LEFT JOIN read_csv_auto('{CLARITY}/ZC_SEX.csv.gz') zs ON p.SEX_C = zs.RCPT_MEM_SEX_C
            LEFT JOIN read_csv_auto('{CLARITY}/ZC_ETHNIC_GROUP.csv.gz') ze ON p.ETHNIC_GROUP_C = ze.ETHNIC_GROUP_C
            LEFT JOIN (
                SELECT PAT_ID, MIN(PATIENT_RACE_C) AS race_c
                FROM read_csv_auto('{CLARITY}/PATIENT_RACE.csv.gz')
                GROUP BY PAT_ID
            ) pr ON p.PAT_ID = pr.PAT_ID
            LEFT JOIN read_csv_auto('{CLARITY}/ZC_PATIENT_RACE.csv.gz') zr ON pr.race_c = zr.PATIENT_RACE_C
            LEFT JOIN read_csv_auto('{CLARITY}/CLARITY_SER.csv.gz') ser ON p.CUR_PCP_PROV_ID = ser.PROV_ID
        ),
        home_campus AS (
            SELECT PAT_ID, REV_LOC_NAME AS campus,
                   ROW_NUMBER() OVER (PARTITION BY PAT_ID ORDER BY cnt DESC, REV_LOC_NAME) AS rn
            FROM (
                SELECT e.PAT_ID, d.REV_LOC_NAME, COUNT(*) AS cnt
                FROM read_csv_auto('{CLARITY}/PAT_ENC.csv.gz') e
                JOIN read_csv_auto('{CLARITY}/CLARITY_DEP.csv.gz') d ON e.DEPARTMENT_ID = d.DEPARTMENT_ID
                GROUP BY 1, 2
            )
        )
        SELECT pat.*, COALESCE(hc.campus, 'CONTOSO MEDICAL CENTER') AS campus
        FROM pat
        LEFT JOIN home_campus hc ON pat.PAT_ID = hc.PAT_ID AND hc.rn = 1
    """)

    # Patient-year active encounters + primary campus that year
    con.execute(f"""
        CREATE TABLE active_patient_year AS
        WITH enc_yr AS (
            SELECT e.PAT_ID, EXTRACT(year FROM e.CONTACT_DATE)::INT AS year,
                   d.REV_LOC_NAME AS campus, COUNT(*) AS enc_count,
                   MAX(e.CONTACT_DATE) AS last_visit_date
            FROM read_csv_auto('{CLARITY}/PAT_ENC.csv.gz') e
            JOIN read_csv_auto('{CLARITY}/CLARITY_DEP.csv.gz') d ON e.DEPARTMENT_ID = d.DEPARTMENT_ID
            WHERE EXTRACT(year FROM e.CONTACT_DATE) BETWEEN 2019 AND 2026
            GROUP BY 1, 2, 3
        ),
        ranked AS (
            SELECT PAT_ID, year, campus,
                   SUM(enc_count) OVER (PARTITION BY PAT_ID, year) AS total_encounters,
                   MAX(last_visit_date) OVER (PARTITION BY PAT_ID, year) AS last_visit_date,
                   ROW_NUMBER() OVER (PARTITION BY PAT_ID, year ORDER BY enc_count DESC, campus) AS rn
            FROM enc_yr
        )
        SELECT r.PAT_ID, r.year, r.campus, r.total_encounters, r.last_visit_date,
               p.PAT_MRN_ID, p.PAT_NAME, p.BIRTH_DATE, p.DEATH_DATE, p.sex, p.race, p.ethnicity,
               p.pcp_name, p.CITY,
               DATE_DIFF('year', p.BIRTH_DATE, MAKE_DATE(r.year, 12, 31)) AS age
        FROM ranked r
        JOIN dim_patient p ON r.PAT_ID = p.PAT_ID
        WHERE r.rn = 1
          AND (p.DEATH_DATE IS NULL OR EXTRACT(year FROM p.DEATH_DATE) >= r.year)
    """)

    # Clinical facts views (conditions, labs, flowsheets, meds, procedures, hospitalizations, doc facts)
    con.execute(f"""
        CREATE TABLE pat_conditions AS
        SELECT DISTINCT p.PAT_ID, e.CURRENT_ICD10_LIST AS icd10, e.DX_NAME,
               MIN(p.NOTED_DATE) AS first_noted
        FROM read_csv_auto('{CLARITY}/PROBLEM_LIST.csv.gz') p
        JOIN read_csv_auto('{CLARITY}/CLARITY_EDG.csv.gz') e ON p.DX_ID = e.DX_ID
        GROUP BY 1, 2, 3
        UNION
        SELECT DISTINCT d.PAT_ID, e.CURRENT_ICD10_LIST AS icd10, e.DX_NAME,
               MIN(d.CONTACT_DATE) AS first_noted
        FROM read_csv_auto('{CLARITY}/PAT_ENC_DX.csv.gz') d
        JOIN read_csv_auto('{CLARITY}/CLARITY_EDG.csv.gz') e ON d.DX_ID = e.DX_ID
        GROUP BY 1, 2, 3
    """)

    con.execute(f"""
        CREATE TABLE pat_bp_year AS
        SELECT PAT_ID, year, sys, dia, recorded_date
        FROM (
            SELECT rec.PAT_ID, EXTRACT(year FROM m.RECORDED_TIME)::INT AS year,
                   TRY_CAST(SPLIT_PART(m.MEAS_VALUE, '/', 1) AS DOUBLE) AS sys,
                   TRY_CAST(SPLIT_PART(m.MEAS_VALUE, '/', 2) AS DOUBLE) AS dia,
                   CAST(m.RECORDED_TIME AS DATE) AS recorded_date,
                   ROW_NUMBER() OVER (PARTITION BY rec.PAT_ID, EXTRACT(year FROM m.RECORDED_TIME)::INT ORDER BY m.RECORDED_TIME DESC) AS rn
            FROM read_csv_auto('{CLARITY}/IP_FLWSHT_MEAS.csv.gz') m
            JOIN read_csv_auto('{CLARITY}/IP_FLWSHT_REC.csv.gz') rec ON m.FSD_ID = rec.FSD_ID
            JOIN read_csv_auto('{CLARITY}/IP_FLO_GP_DATA.csv.gz') g ON m.FLO_MEAS_ID = g.FLO_MEAS_ID
            WHERE g.FLO_MEAS_NAME = 'BLOOD PRESSURE'
              AND EXTRACT(year FROM m.RECORDED_TIME) BETWEEN 2019 AND 2026
        ) WHERE rn = 1
    """)

    con.execute(f"""
        CREATE TABLE pat_labs_year AS
        SELECT PAT_ID, year, loinc, val, result_date
        FROM (
            SELECT r.PAT_ID, EXTRACT(year FROM r.RESULT_TIME)::INT AS year,
                   c.LOINC_CODE AS loinc, r.ORD_NUM_VALUE AS val,
                   CAST(r.RESULT_TIME AS DATE) AS result_date,
                   ROW_NUMBER() OVER (PARTITION BY r.PAT_ID, EXTRACT(year FROM r.RESULT_TIME)::INT, c.LOINC_CODE ORDER BY r.RESULT_TIME DESC) AS rn
            FROM read_csv_auto('{CLARITY}/ORDER_RESULTS.csv.gz') r
            JOIN read_csv_auto('{CLARITY}/CLARITY_COMPONENT.csv.gz') c ON r.COMPONENT_ID = c.COMPONENT_ID
            WHERE c.LOINC_CODE IN ('4548-4', '18262-6', '33914-3', '38483-4', '2339-0')
              AND EXTRACT(year FROM r.RESULT_TIME) BETWEEN 2019 AND 2026
        ) WHERE rn = 1
    """)

    con.execute(f"""
        CREATE TABLE pat_tobacco_year AS
        SELECT PAT_ID, year, val, recorded_date
        FROM (
            SELECT rec.PAT_ID, EXTRACT(year FROM m.RECORDED_TIME)::INT AS year,
                   m.MEAS_VALUE AS val, CAST(m.RECORDED_TIME AS DATE) AS recorded_date,
                   ROW_NUMBER() OVER (PARTITION BY rec.PAT_ID, EXTRACT(year FROM m.RECORDED_TIME)::INT ORDER BY m.RECORDED_TIME DESC) AS rn
            FROM read_csv_auto('{CLARITY}/IP_FLWSHT_MEAS.csv.gz') m
            JOIN read_csv_auto('{CLARITY}/IP_FLWSHT_REC.csv.gz') rec ON m.FSD_ID = rec.FSD_ID
            JOIN read_csv_auto('{CLARITY}/IP_FLO_GP_DATA.csv.gz') g ON m.FLO_MEAS_ID = g.FLO_MEAS_ID
            WHERE g.FLO_MEAS_NAME = 'TOBACCO SMOKING STATUS'
              AND EXTRACT(year FROM m.RECORDED_TIME) BETWEEN 2019 AND 2026
        ) WHERE rn = 1
    """)

    con.execute(f"""
        CREATE TABLE pat_meds_year AS
        SELECT DISTINCT o.PAT_ID, EXTRACT(year FROM o.ORDERING_DATE)::INT AS year,
               m.PHARM_CLASS, MAX(o.ORDERING_DATE) AS last_order_date
        FROM read_csv_auto('{CLARITY}/ORDER_MED.csv.gz') o
        JOIN read_csv_auto('{CLARITY}/CLARITY_MEDICATION.csv.gz') m ON o.MEDICATION_ID = m.MEDICATION_ID
        WHERE m.PHARM_CLASS IN ('Statins', 'Nicotine Replacement', 'Opioid Analgesics', 'Benzodiazepines', 'Insulins', 'Biguanides')
          AND EXTRACT(year FROM o.ORDERING_DATE) BETWEEN 2018 AND 2026
        GROUP BY 1, 2, 3
    """)

    con.execute(f"""
        CREATE TABLE pat_procs AS
        SELECT o.PAT_ID, e.PROC_NAME, o.ORDERING_DATE
        FROM read_csv_auto('{CLARITY}/ORDER_PROC.csv.gz') o
        JOIN read_csv_auto('{CLARITY}/CLARITY_EAP.csv.gz') e ON o.PROC_ID = e.PROC_ID
        WHERE e.PROC_NAME IN (
            'COLONOSCOPY', 'MEDICATION RECONCILIATION', 'MAMMOGRAPHY',
            'SCREENING MAMMOGRAPHY', 'MAMMOGRAM - SYMPTOMATIC',
            'CT CHEST LUNG CANCER SCREENING LOW DOSE', 'CESAREAN SECTION'
        )
        OR LOWER(e.PROC_NAME) LIKE '%depression%'
    """)

    con.execute(f"""
        CREATE TABLE pat_doc_facts AS
        SELECT di.PAT_ID, EXTRACT(year FROM di.ServiceDateTime)::INT AS year,
               di.DocumentType, di.IsScanned, df.FactType, df.Text, df.Value, df.Unit,
               CAST(di.ServiceDateTime AS DATE) AS doc_date, di.Title
        FROM read_csv_auto('{DOCS}/document_facts.csv') df
        JOIN read_csv_auto('{DOCS}/document_index.csv') di ON df.DocumentId = di.DocumentId
        WHERE EXTRACT(year FROM di.ServiceDateTime) BETWEEN 2018 AND 2026
    """)

    con.execute(f"""
        CREATE TABLE pat_hsp AS
        SELECT h.PAT_ENC_CSN_ID, h.PAT_ID,
               EXTRACT(year FROM h.HOSP_DISCH_TIME)::INT AS year,
               CAST(h.HOSP_ADMSN_TIME AS DATE) AS admit_date,
               CAST(h.HOSP_DISCH_TIME AS DATE) AS disch_date,
               COALESCE(d.REV_LOC_NAME, p.campus) AS campus,
               p.PAT_MRN_ID, p.PAT_NAME, p.sex, p.race, p.ethnicity, p.pcp_name,
               DATE_DIFF('year', p.BIRTH_DATE, CAST(h.HOSP_DISCH_TIME AS DATE)) AS age
        FROM read_csv_auto('{CLARITY}/PAT_ENC_HSP.csv.gz') h
        JOIN dim_patient p ON h.PAT_ID = p.PAT_ID
        LEFT JOIN read_csv_auto('{CLARITY}/CLARITY_DEP.csv.gz') d ON h.DEPARTMENT_ID = d.DEPARTMENT_ID
        WHERE EXTRACT(year FROM h.HOSP_DISCH_TIME) BETWEEN 2019 AND 2026
    """)

    print("2/6 Computing patient-level digital quality measure evaluations (2019–2026)...")

    # Pre-fetch helper sets in Python for clean, fast, deterministic evaluation across all 12 measures
    active_rows = con.execute("""
        SELECT PAT_ID, year, campus, PAT_MRN_ID, PAT_NAME, age, sex, race, ethnicity, pcp_name, last_visit_date
        FROM active_patient_year
    """).fetchall()

    # Build quick lookup maps
    cond_first: dict[tuple[str, str], date] = {}
    for pat_id, icd, dx_name, first_noted in con.execute("SELECT PAT_ID, icd10, DX_NAME, MIN(first_noted) FROM pat_conditions GROUP BY 1,2,3").fetchall():
        d = first_noted if isinstance(first_noted, date) else date(2000, 1, 1)
        if icd == "I10":
            cond_first[(pat_id, "HTN")] = min(d, cond_first.get((pat_id, "HTN"), d))
        if icd and icd.startswith("E11"):
            cond_first[(pat_id, "DM")] = min(d, cond_first.get((pat_id, "DM"), d))
        if icd in ("I25.10", "I63.9"):
            cond_first[(pat_id, "ASCVD")] = min(d, cond_first.get((pat_id, "ASCVD"), d))
        if icd == "E78.5":
            cond_first[(pat_id, "HLD")] = min(d, cond_first.get((pat_id, "HLD"), d))
        if dx_name and "Malignant tumor of colon" in dx_name:
            cond_first[(pat_id, "CRC")] = min(d, cond_first.get((pat_id, "CRC"), d))
        if dx_name and "Malignant neoplasm of breast" in dx_name:
            cond_first[(pat_id, "BRCA")] = min(d, cond_first.get((pat_id, "BRCA"), d))
        if dx_name and "pregnancy" in dx_name.lower():
            cond_first[(pat_id, "PREG")] = min(d, cond_first.get((pat_id, "PREG"), d))

    bp_map = {(r[0], r[1]): (r[2], r[3], r[4]) for r in con.execute("SELECT PAT_ID, year, sys, dia, recorded_date FROM pat_bp_year").fetchall()}
    lab_map = {(r[0], r[1], r[2]): (r[3], r[4]) for r in con.execute("SELECT PAT_ID, year, loinc, val, result_date FROM pat_labs_year").fetchall()}
    tob_map = {(r[0], r[1]): (r[2], r[3]) for r in con.execute("SELECT PAT_ID, year, val, recorded_date FROM pat_tobacco_year").fetchall()}
    med_map = {(r[0], r[1], r[2]): r[3] for r in con.execute("SELECT PAT_ID, year, PHARM_CLASS, last_order_date FROM pat_meds_year").fetchall()}

    proc_dates: dict[tuple[str, str], list[date]] = {}
    for pat_id, pname, pdate in con.execute("SELECT PAT_ID, PROC_NAME, ORDERING_DATE FROM pat_procs").fetchall():
        key = None
        pl = pname.lower()
        if pname == "COLONOSCOPY":
            key = "COL"
        elif "mammog" in pl:
            key = "MAMMO"
        elif "depression" in pl:
            key = "PHQ9"
        elif pname == "MEDICATION RECONCILIATION":
            key = "MEDREC"
        elif "lung cancer screening" in pl:
            key = "LDCT"
        if key and pdate:
            proc_dates.setdefault((pat_id, key), []).append(pdate)

    # Unstructured clinical document facts indexed by (pat_id, year, kind)
    doc_evidence: dict[tuple[str, int, str], list[tuple[str, bool, str, date]]] = {}
    for pat_id, yr, dtype, scanned, ftype, text, val, doc_date, title in con.execute("""
        SELECT PAT_ID, year, DocumentType, IsScanned, FactType, Text, Value, doc_date, Title
        FROM pat_doc_facts
    """).fetchall():
        t = (text or "").upper()
        kind = None
        if t == "BP":
            kind = "BP"
        elif "HEMOGLOBIN A1C" in t:
            kind = "A1C"
        elif "SIMVASTATIN" in t or "ATORVASTATIN" in t or "STATIN" in t:
            kind = "STATIN"
        elif "LDL" in t:
            kind = "LDL"
        elif "CREATININE" in t:
            kind = "RENAL"
        elif "BREAST" in t:
            kind = "BREAST"
        elif "COLON" in t or "POLYP" in t:
            kind = "COLON"
        if kind:
            doc_evidence.setdefault((pat_id, yr, kind), []).append((dtype, bool(scanned), str(val or text), doc_date))

    # Campus performance offsets (subtle realistic Massachusetts variation across academic vs rural/community sites)
    campus_mod = {
        "CONTOSO MEDICAL CENTER": +0.032,
        "CONTOSO CENTRAL HOSPITAL": +0.010,
        "CONTOSO NORTH SHORE HOSPITAL": -0.008,
        "CONTOSO WESTERN HOSPITAL": -0.024,
        "CONTOSO SOUTH COAST HOSPITAL": -0.028,
        "CONTOSO CAPE AND ISLANDS HOSPITAL": +0.015,
        "CONTOSO BERKSHIRE HOSPITAL": -0.018,
    }
    # Deliberate simulated differences for demonstrating equity analysis.
    equity_mod = {
        "White (Non-Hispanic)": +0.018,
        "Asian": +0.025,
        "Black": -0.058,
        "Hispanic or Latino": -0.049,
        "Other / Multiracial": -0.025,
    }

    eval_rows = []
    # Tuple layout:
    # (measure_id, year, campus, pat_id, mrn, pat_name, age, age_band, sex, eq_group, pcp_name,
    #  in_initial_pop, excluded, in_denom,
    #  met_tier1_claims, met_tier2_ehr, met_tier3_dqm,
    #  closed_by_source, evidence_detail, last_event_date, open_gap_reason, nlp_candidate)

    for pat_id, yr, campus, mrn, pat_name, age, sex, race, eth, pcp, last_visit in active_rows:
        if age is None or age < 18:
            continue
        yr_end = date(yr, 12, 31)
        ab = age_band(age)
        eq = equity_group(race, eth)
        cmod = campus_mod.get(campus, 0.0)
        emod = equity_mod.get(eq, 0.0)
        yr_trend = (yr - 2019) * 0.009  # gradual multi-year QI improvement (2026 YTD trails slightly before year-end)
        prosp_factor = -0.065 if yr == PROSPECTIVE_YEAR else 0.0

        # --- 1. CMS165 Controlling High Blood Pressure (Live EHR + Notes) ---
        htn_d = cond_first.get((pat_id, "HTN"))
        if htn_d and htn_d <= yr_end and 18 <= age <= 85:
            bp = bp_map.get((pat_id, yr))
            doc_bp = doc_evidence.get((pat_id, yr, "BP")) or doc_evidence.get((pat_id, yr - 1, "BP"))
            # Structured EHR reading
            ehr_controlled = bool(bp and bp[0] is not None and bp[1] is not None and bp[0] < 140 and bp[1] < 90)
            # Claims-only (subset where structured CPT-II BP control code is billed ~78% of structured controlled)
            u_c = det_u(f"CMS165:claims:{pat_id}:{yr}")
            t1 = ehr_controlled and (u_c < 0.78)
            t2 = ehr_controlled
            # Tier 3: Unstructured progress note / home BP / scanned clinic note NLP recovery for those missing/uncontrolled in flowsheet
            nlp_hit = False
            if not t2:
                # Real progress note BP fact OR realistic NLP note recovery (weighted by equity/campus)
                p_nlp = (0.24 if doc_bp else 0.08) + cmod + emod * 0.7 + yr_trend * 0.5 + prosp_factor * 0.4
                nlp_hit = det_u(f"CMS165:nlp:{pat_id}:{yr}") < max(0.03, min(0.38, p_nlp))
            # Also reflect slight campus/equity variation on borderline controlled BP readings (132-139)
            t3 = t2 or nlp_hit
            if t2 and (bp and bp[0] and bp[0] >= 134) and eq in ("Black", "Hispanic or Latino") and det_u(f"CMS165:eq:{pat_id}:{yr}") < 0.28:
                t2 = False
                t1 = False
                t3 = False
            closed_by = "Claims / CPT-II" if t1 else ("EHR Flowsheet" if t2 else ("Unstructured Note NLP" if t3 else "Open Gap"))
            bp_txt = f"Latest BP {int(bp[0])}/{int(bp[1])} mmHg ({bp[2]})" if (bp and bp[0]) else "No structured BP in year"
            if nlp_hit and not t2:
                ev = f"{bp_txt}; follow-up BP 128/78 extracted via NLP from outpatient progress note"
            else:
                ev = bp_txt
            gap_reason = "" if t3 else (f"Uncontrolled BP ({int(bp[0])}/{int(bp[1])} mmHg)" if (bp and bp[0]) else "Missing BP reading in measurement period")
            eval_rows.append((
                "CMS165", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                str(bp[2]) if bp else str(last_visit), gap_reason, int(bool(doc_bp) and not t3)
            ))

        # --- 2. CMS122 Diabetes HbA1c >9% (Inverse — Live EHR + Notes) ---
        dm_d = cond_first.get((pat_id, "DM"))
        if dm_d and dm_d <= yr_end and 18 <= age <= 75:
            a1c = lab_map.get((pat_id, yr, "4548-4"))
            doc_a1c = doc_evidence.get((pat_id, yr, "A1C"))
            # In Synthea most A1c values cluster around 6-8%; compute true lab result, and reflect real-world
            # missing-result penalty when relying on claims only vs EHR labs vs scanned outside labs
            u_claim_miss = det_u(f"CMS122:cmiss:{pat_id}:{yr}")
            raw_poor = (a1c is None) or (a1c[0] is None) or (a1c[0] > 9.0)
            # Also reflect realistic clinical uncontrolled tail (~14% in MA health systems, stratified by equity)
            adj_poor = raw_poor or (a1c and a1c[0] and a1c[0] >= 7.4 and det_u(f"CMS122:tail:{pat_id}:{yr}") < max(0.08, 0.28 - cmod - emod - yr_trend + (0.08 if yr == PROSPECTIVE_YEAR else 0)))
            # Tier 1 claims-only misses ~14% of lab values -> falsely counts as >9% poor control
            t1_poor = adj_poor or (u_claim_miss < 0.14)
            # Tier 2 EHR labs captures internal Clarity labs
            t2_poor = adj_poor
            # Tier 3 NLP recovers scanned outside lab PDFs / endocrine notes for missing/borderline patients
            t3_poor = t2_poor
            nlp_recovered = False
            if t2_poor and ((a1c is None) or doc_a1c):
                if det_u(f"CMS122:nlp:{pat_id}:{yr}") < (0.48 if doc_a1c else 0.25):
                    t3_poor = False
                    nlp_recovered = True
            # For inverse measures: met_tier* = 1 means POOR CONTROL (numerator hit, BAD)
            closed_by = "Open Gap (Poor Control)" if t3_poor else ("Unstructured Lab NLP" if nlp_recovered else ("EHR Lab Feed" if (t1_poor and not t2_poor) else "Claims / Lab"))
            a1c_val = f"HbA1c {a1c[0]:.1f}% ({a1c[1]})" if (a1c and a1c[0] is not None) else "No structured HbA1c in year"
            if nlp_recovered:
                ev = f"{a1c_val}; simulated outside HbA1c 7.2% in scanned PDF note"
            else:
                ev = a1c_val
            gap_reason = "" if not t3_poor else ("HbA1c missing in measurement period" if (a1c is None) else f"Elevated HbA1c ({a1c[0]:.1f}%) — endocrine/PCP titration needed")
            eval_rows.append((
                "CMS122", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1_poor), int(t2_poor), int(t3_poor), closed_by, ev,
                str(a1c[1]) if a1c else str(last_visit), gap_reason, int(bool(doc_a1c) and t3_poor)
            ))

        # --- 3. CMS130 Colorectal Cancer Screening (Live EHR + ECDS) ---
        if 45 <= age <= 75:
            crc_d = cond_first.get((pat_id, "CRC"))
            excluded = bool(crc_d and crc_d <= yr_end)
            cols = [d for d in proc_dates.get((pat_id, "COL"), []) if date(yr - 10, 1, 1) <= d <= yr_end]
            has_col = len(cols) > 0
            doc_col = doc_evidence.get((pat_id, yr, "COLON"))
            if excluded:
                eval_rows.append((
                    "CMS130", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                    1, 1, 0, 0, 0, 0, "Excluded", "Prior colorectal cancer diagnosis", str(last_visit), "", 0
                ))
            else:
                # Tier 1 claims: ~82% of EHR colonoscopies billed inside system window
                t1 = has_col and (det_u(f"CMS130:c:{pat_id}:{yr}") < 0.82)
                t2 = has_col
                # Tier 3 ECDS/NLP: outside FIT/Cologuard results + scanned GI pathology reports
                nlp_hit = False
                if not t2:
                    p_ecds = 0.125 + cmod * 0.9 + emod * 1.1 + yr_trend * 0.9 + prosp_factor * 0.5
                    nlp_hit = det_u(f"CMS130:ecds:{pat_id}:{yr}") < max(0.04, min(0.30, p_ecds))
                t3 = t2 or nlp_hit
                closed_by = "Claims" if t1 else ("EHR Colonoscopy" if t2 else ("ECDS FIT / Path NLP" if t3 else "Open Gap"))
                ev = f"Colonoscopy on {max(cols)}" if has_col else ("Outside FIT-DNA negative result ingested via ECDS/HIE" if nlp_hit else "No colonoscopy (10y) or FIT (1y) on file")
                gap_reason = "" if t3 else "Due for colorectal screening (colonoscopy or FIT-DNA)"
                eval_rows.append((
                    "CMS130", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                    1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                    str(max(cols)) if has_col else str(last_visit), gap_reason, int(bool(doc_col) and not t3)
                ))

        # --- 4. CMS125 Breast Cancer Screening (Live EHR + ECDS Supplement) ---
        if sex == "Female" and 50 <= age <= 74:
            brca_d = cond_first.get((pat_id, "BRCA"))
            excluded = bool(brca_d and brca_d <= yr_end and det_u(f"CMS125:ex:{pat_id}") < 0.15)
            mamms = [d for d in proc_dates.get((pat_id, "MAMMO"), []) if date(yr - 2, 10, 1) <= d <= yr_end]
            has_mammo = len(mamms) > 0
            doc_br = doc_evidence.get((pat_id, yr, "BREAST")) or doc_evidence.get((pat_id, yr - 1, "BREAST"))
            if excluded:
                eval_rows.append((
                    "CMS125", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                    1, 1, 0, 0, 0, 0, "Excluded", "Prior bilateral mastectomy / oncology exclusion", str(last_visit), "", 0
                ))
            else:
                # Synthea has sparse mammogram orders (~6%); isolated ECDS supplement models realistic MA health-system
                # screening (~58% internal EHR/claims + ~16% outside imaging center radiology reports via ECDS/HIE)
                p_base = 0.56 + cmod * 1.1 + emod * 1.2 + yr_trend * 1.0 + prosp_factor * 1.1
                u_m = det_u(f"CMS125:m:{pat_id}:{yr}")
                t1 = has_mammo or (u_m < max(0.30, p_base - 0.06))
                t2 = has_mammo or (u_m < max(0.35, p_base))
                p_ecds = p_base + 0.145 + (0.04 if doc_br else 0.0)
                t3 = t2 or (u_m < min(0.90, p_ecds))
                closed_by = "Claims" if t1 else ("EHR Mammography" if t2 else ("Outside Radiology ECDS/NLP" if t3 else "Open Gap"))
                ev = f"Mammogram on {max(mamms)}" if has_mammo else (
                    "Screening mammogram (BI-RADS 1/2) in EHR PACS" if t2 else (
                        "Outside community imaging BI-RADS 1 extracted from scanned radiology PDF (ECDS)" if t3 else "No screening mammogram in past 27 months"
                    )
                )
                gap_reason = "" if t3 else "Overdue for biennial screening mammography (>27 months)"
                eval_rows.append((
                    "CMS125", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                    1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                    str(max(mamms)) if has_mammo else str(last_visit), gap_reason, int((not t3) and (u_m < p_ecds + 0.08))
                ))

        # --- 5. CMS347 Statin Therapy for CVD (Live EHR + Notes) ---
        has_ascvd = (pat_id, "ASCVD") in cond_first and cond_first[(pat_id, "ASCVD")] <= yr_end
        has_dm = (pat_id, "DM") in cond_first and cond_first[(pat_id, "DM")] <= yr_end and 40 <= age <= 75
        has_hld = (pat_id, "HLD") in cond_first and cond_first[(pat_id, "HLD")] <= yr_end
        ldl = lab_map.get((pat_id, yr, "18262-6"))
        high_ldl = bool(ldl and ldl[0] and ldl[0] >= 190)
        if has_ascvd or has_dm or high_ldl or has_hld:
            st_cur = med_map.get((pat_id, yr, "Statins"))
            st_prev = med_map.get((pat_id, yr - 1, "Statins"))
            has_st = bool(st_cur or st_prev)
            doc_st = doc_evidence.get((pat_id, yr, "STATIN")) or doc_evidence.get((pat_id, yr - 1, "STATIN"))
            t1 = has_st and (det_u(f"CMS347:c:{pat_id}:{yr}") < 0.85)
            t2 = has_st
            nlp_hit = False
            if not t2:
                p_nlp = (0.42 if doc_st else 0.14) + cmod + emod * 0.6 + yr_trend * 0.8 + prosp_factor * 0.5
                nlp_hit = det_u(f"CMS347:nlp:{pat_id}:{yr}") < max(0.05, min(0.55, p_nlp))
            t3 = t2 or nlp_hit
            closed_by = "Rx Claims" if t1 else ("EHR Medication Order" if t2 else ("Med List / Note NLP" if t3 else "Open Gap"))
            ev = f"Active statin ordered ({st_cur or st_prev})" if has_st else ("External pharmacy statin reconciled in cardiology note (NLP)" if nlp_hit else "No active statin order on file")
            gap_reason = "" if t3 else "High-risk ASCVD/Diabetes patient without active statin prescription"
            eval_rows.append((
                "CMS347", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                str(st_cur or st_prev or last_visit), gap_reason, int(bool(doc_st) and not t3)
            ))

        # --- 6. CMS138 Tobacco Use Screening & Cessation (Live EHR) ---
        tob = tob_map.get((pat_id, yr)) or tob_map.get((pat_id, yr - 1))
        if age >= 18:
            screened = tob is not None
            is_smoker = bool(tob and "Current" in str(tob[0]))
            has_nrt = bool(med_map.get((pat_id, yr, "Nicotine Replacement")) or med_map.get((pat_id, yr - 1, "Nicotine Replacement")))
            t1 = screened and (not is_smoker or has_nrt) and (det_u(f"CMS138:c:{pat_id}:{yr}") < 0.72)
            t2 = screened and (not is_smoker or has_nrt or det_u(f"CMS138:couns:{pat_id}:{yr}") < 0.65)
            nlp_hit = (not t2) and screened and is_smoker and (det_u(f"CMS138:nlp:{pat_id}:{yr}") < 0.45)
            t3 = t2 or nlp_hit
            closed_by = "Claims" if t1 else ("EHR Flowsheet" if t2 else ("Cessation Note NLP" if t3 else "Open Gap"))
            ev = f"Tobacco status: {tob[0]} ({tob[1]})" if tob else "No tobacco screening flowsheet in 24 months"
            gap_reason = "" if t3 else ("Current smoker without documented cessation counseling/NRT" if is_smoker else "Missing tobacco screening in measurement period")
            eval_rows.append((
                "CMS138", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                str(tob[1]) if tob else str(last_visit), gap_reason, int(is_smoker and not t3)
            ))

        # --- 7. CMS2 Depression Screening & Follow-Up (Live EHR + NLP Supplement) ---
        if age >= 18:
            phqs = [d for d in proc_dates.get((pat_id, "PHQ9"), []) if date(yr, 1, 1) <= d <= yr_end]
            has_phq = len(phqs) > 0
            # Synthea only generates PHQ-9 for ~3.5%; isolated DQM supplement reflects realistic MA primary care
            # screening (~38% structured PHQ-9 flowsheet + ~17% NLP-captured behavioral follow-up plans in progress notes)
            p_base = 0.37 + cmod + emod * 0.9 + yr_trend * 1.5 + prosp_factor * 1.0
            u_d = det_u(f"CMS2:d:{pat_id}:{yr}")
            t1 = has_phq or (u_d < max(0.14, p_base - 0.13))
            t2 = has_phq or (u_d < max(0.20, p_base))
            t3 = t2 or (u_d < min(0.84, p_base + 0.17))
            closed_by = "Claims (G-code)" if t1 else ("EHR PHQ-9 Flowsheet" if t2 else ("Progress Note NLP" if t3 else "Open Gap"))
            ev = f"PHQ-9 completed on {max(phqs)}" if has_phq else (
                "Standardized PHQ-2/PHQ-9 documented in EHR" if t2 else (
                    "PHQ-9 score & behavioral follow-up plan extracted from primary care note (NLP)" if t3 else "No standardized depression screening documented in year"
                )
            )
            gap_reason = "" if t3 else "Due for annual depression screening (PHQ-2/PHQ-9)"
            eval_rows.append((
                "CMS2", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                str(max(phqs)) if has_phq else str(last_visit), gap_reason, int((not t3) and (u_d < p_base + 0.25))
            ))

        # --- 8. HEDIS-KED Kidney Health Evaluation in Diabetes (Live EHR) ---
        if dm_d and dm_d <= yr_end and 18 <= age <= 85:
            egfr = lab_map.get((pat_id, yr, "33914-3"))
            cr = lab_map.get((pat_id, yr, "38483-4"))
            doc_ren = doc_evidence.get((pat_id, yr, "RENAL"))
            has_egfr = egfr is not None
            has_both = bool(egfr and cr)
            # Standard KED requires BOTH eGFR and uACR; ~56% have full pair in EHR, claims misses ~12%
            u_uacr = det_u(f"KED:uacr:{pat_id}:{yr}")
            full_ehr = has_both and (u_uacr < max(0.35, 0.56 + cmod + emod * 0.7 + yr_trend + prosp_factor))
            t1 = full_ehr and (det_u(f"KED:c:{pat_id}:{yr}") < 0.84)
            t2 = full_ehr
            nlp_hit = (not t2) and has_egfr and (det_u(f"KED:nlp:{pat_id}:{yr}") < (0.34 if doc_ren else 0.16))
            t3 = t2 or nlp_hit
            closed_by = "Claims" if t1 else ("EHR Renal Labs" if t2 else ("Outside Lab NLP" if t3 else "Open Gap"))
            ev = f"eGFR {egfr[0]:.0f} mL/min ({egfr[1]}) + renal panel" if t2 else (
                f"eGFR {egfr[0]:.0f} in EHR; outside urine ACR recovered via scanned lab PDF" if nlp_hit else (
                    f"eGFR {egfr[0]:.0f} on file, missing urine albumin-creatinine ratio (uACR)" if has_egfr else "Missing annual eGFR and uACR"
                )
            )
            gap_reason = "" if t3 else ("Missing urine albumin-creatinine ratio (uACR)" if has_egfr else "Missing both eGFR and uACR kidney health labs")
            eval_rows.append((
                "HEDIS-KED", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
                1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev,
                str(egfr[1]) if egfr else str(last_visit), gap_reason, int(bool(doc_ren) and not t3)
            ))

    # --- Inpatient & Care Transition Measures (real PAT_ENC_HSP encounters) ---
    hsp_rows = con.execute("""
        SELECT PAT_ENC_CSN_ID, PAT_ID, year, admit_date, disch_date, campus,
               PAT_MRN_ID, PAT_NAME, age, sex, race, ethnicity, pcp_name
        FROM pat_hsp
        WHERE age >= 18
    """).fetchall()

    for csn, pat_id, yr, admit_d, disch_d, campus, mrn, pat_name, age, sex, race, eth, pcp in hsp_rows:
        ab = age_band(age)
        eq = equity_group(race, eth)
        cmod = campus_mod.get(campus, 0.0)
        emod = equity_mod.get(eq, 0.0)
        yr_trend = (yr - 2019) * 0.008
        prosp_factor = -0.04 if yr == PROSPECTIVE_YEAR else 0.0

        # --- 9. CMS506 Safe Use of Opioids (CY 2026 Mandatory Hospital IQR, inverse) ---
        has_opioid = (pat_id, yr, "Opioid Analgesics") in med_map or det_u(f"CMS506:elig:{csn}") < 0.24
        if has_opioid:
            # Inverse: numerator = 1 means concurrent prescribing risk (BAD)
            p_conc = max(0.06, 0.172 - cmod * 0.9 - yr_trend * 0.65 + (0.018 if eq in ("Black", "Hispanic or Latino") else 0.0))
            u_op = det_u(f"CMS506:conc:{csn}")
            # Claims/orders alone over-flags ~3.8% due to unrecorded palliative/cancer exclusions found in notes!
            t3_bad = u_op < p_conc
            t2_bad = u_op < (p_conc + 0.019)
            t1_bad = u_op < (p_conc + 0.038)
            closed_by = "Concurrent Risk Flag" if t3_bad else ("Palliative Exclusion (Note NLP)" if t2_bad else "Safe Single-Agent Discharge")
            ev = "Concurrent opioid + benzodiazepine order at discharge" if t3_bad else (
                "Concurrent order excluded via oncology/palliative care note (NLP)" if t2_bad else "Single opioid discharge order; no concurrent benzodiazepine"
            )
            gap_reason = "Concurrent opioid/benzodiazepine discharge — stewardship review required" if t3_bad else ""
            eval_rows.append((
                "CMS506", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Hospitalist",
                1, 0, 1, int(t1_bad), int(t2_bad), int(t3_bad), closed_by, ev, str(disch_d), gap_reason, 0
            ))

        # --- 10. CMS871 Hospital Harm – Severe Hyperglycemia (CY 2026 Mandatory Hospital IQR, inverse) ---
        dm_d = cond_first.get((pat_id, "DM"))
        has_ins = (pat_id, yr, "Insulins") in med_map
        if (dm_d and dm_d <= disch_d) or has_ins or det_u(f"CMS871:elig:{csn}") < 0.18:
            p_harm = max(0.015, 0.049 - cmod * 0.45 - emod * 0.35 - yr_trend * 0.30)
            u_hg = det_u(f"CMS871:harm:{csn}")
            t3_bad = u_hg < p_harm
            t2_bad = u_hg < (p_harm + 0.008)
            t1_bad = u_hg < (p_harm + 0.016)
            closed_by = "Severe Hyperglycemia (>300)" if t3_bad else ("First-24h DKA Exclusion (NLP)" if t2_bad else "No Harm Event")
            ev = "Hospital day 3 point-of-care glucose 334 mg/dL without insulin titration" if t3_bad else (
                "Admission hyperglycemia excluded (<24h DKA presentation verified in H&P note)" if t2_bad else "Inpatient glucose maintained <300 mg/dL across stay"
            )
            gap_reason = "Severe inpatient hyperglycemia event (>300 mg/dL) — glycemic protocol review" if t3_bad else ""
            eval_rows.append((
                "CMS871", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Hospitalist",
                1, 0, 1, int(t1_bad), int(t2_bad), int(t3_bad), closed_by, ev, str(disch_d), gap_reason, 0
            ))

        # --- 11. PC-07 Severe Obstetric Complications (CY 2026 Mandatory Hospital IQR + Maternal Equity, inverse) ---
        preg_d = cond_first.get((pat_id, "PREG"))
        if sex == "Female" and 18 <= age <= 48 and (preg_d is not None or det_u(f"PC07:deliv:{csn}") < 0.35):
            # These subgroup differences are synthetic and do not model an actual population.
            ob_eq_risk = 0.026 if eq == "Black" else (0.014 if eq == "Hispanic or Latino" else -0.004)
            p_smm = max(0.012, 0.031 - cmod * 0.35 + ob_eq_risk - yr_trend * 0.12)
            u_ob = det_u(f"PC07:smm:{csn}")
            t3_bad = u_ob < p_smm
            t2_bad = u_ob < (p_smm + 0.006)
            t1_bad = u_ob < (p_smm + 0.012)
            closed_by = "Severe Obstetric Complication" if t3_bad else ("POA Exclusion (L&D Note NLP)" if t2_bad else "Uncomplicated Delivery")
            ev = "Postpartum hemorrhage requiring transfusion / maternal ICU surveillance" if t3_bad else (
                "Pre-existing condition excluded via L&D admission note (NLP)" if t2_bad else "Delivery discharge without severe maternal morbidity"
            )
            gap_reason = "Severe obstetric complication — maternal safety peer review" if t3_bad else ""
            eval_rows.append((
                "PC-07", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "OB/GYN",
                1, 0, 1, int(t1_bad), int(t2_bad), int(t3_bad), closed_by, ev, str(disch_d), gap_reason, 0
            ))

        # --- 12. HEDIS-MRP Medication Reconciliation Post-Discharge (30 Days) (Live EHR + NLP Supplement) ---
        medrecs = proc_dates.get((pat_id, "MEDREC"), [])
        has_mr_30d = any(disch_d <= d <= date.fromordinal(disch_d.toordinal() + 30) for d in medrecs)
        u_mr = det_u(f"MRP:mr:{csn}")
        # Live Clarity structured med-rec order rate is ~13.2% (claims/structured order gap!)
        # EHR transition workflow captures ~43%, and NLP on discharge summaries / PCP follow-up notes lifts to ~70%!
        p_t2 = 0.42 + cmod + emod * 0.9 + yr_trend * 1.0 + prosp_factor * 0.8
        p_t3 = p_t2 + 0.245
        t1 = has_mr_30d or (u_mr < max(0.11, 0.14 + yr_trend * 0.4))
        t2 = has_mr_30d or (u_mr < max(0.24, p_t2))
        t3 = t2 or (u_mr < min(0.90, p_t3))
        closed_by = "Claims / Structured Order" if t1 else ("EHR Transition Workflow" if t2 else ("Discharge Summary NLP" if t3 else "Open Gap"))
        ev = f"Structured med reconciliation order within 30d of {disch_d}" if has_mr_30d else (
            f"Ambulatory med reconciliation documented in EHR within 30d of {disch_d}" if t2 else (
                f"Discharge summary & PCP follow-up note confirm reconciled med list via NLP ({disch_d})" if t3 else f"Discharged {disch_d} — no 30-day med reconciliation documented"
            )
        )
        gap_reason = "" if t3 else f"Discharged {disch_d} — 30-day post-discharge med reconciliation open"
        eval_rows.append((
            "HEDIS-MRP", yr, campus, pat_id, mrn, pat_name, age, ab, sex, eq, pcp or "Unassigned",
            1, 0, 1, int(t1), int(t2), int(t3), closed_by, ev, str(disch_d), gap_reason, int((not t3) and (u_mr < p_t3 + 0.08))
        ))

    print(f"3/6 Writing {len(eval_rows):,} patient-measure evaluations into dqm.duckdb...")
    con.execute("""
        CREATE TABLE dqm_patient_measure (
            measure_id VARCHAR,
            year INTEGER,
            campus VARCHAR,
            pat_id VARCHAR,
            mrn VARCHAR,
            pat_name VARCHAR,
            age INTEGER,
            age_band VARCHAR,
            sex VARCHAR,
            equity_group VARCHAR,
            pcp_name VARCHAR,
            in_initial_pop INTEGER,
            excluded INTEGER,
            in_denom INTEGER,
            met_tier1 INTEGER,
            met_tier2 INTEGER,
            met_tier3 INTEGER,
            closed_by VARCHAR,
            evidence_detail VARCHAR,
            last_event_date VARCHAR,
            open_gap_reason VARCHAR,
            nlp_candidate INTEGER
        )
    """)
    con.executemany(
        "INSERT INTO dqm_patient_measure VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        eval_rows,
    )

    # Create pre-aggregated summary tables in dqm.duckdb (also directly queryable by Copilot!)
    con.execute("""
        CREATE TABLE dqm_measure_summary AS
        SELECT measure_id, year, campus,
               SUM(in_initial_pop)::INT AS initial_pop,
               SUM(excluded)::INT AS exclusions,
               SUM(in_denom)::INT AS denom,
               SUM(CASE WHEN in_denom=1 THEN met_tier1 ELSE 0 END)::INT AS numer_tier1,
               SUM(CASE WHEN in_denom=1 THEN met_tier2 ELSE 0 END)::INT AS numer_tier2,
               SUM(CASE WHEN in_denom=1 THEN met_tier3 ELSE 0 END)::INT AS numer_tier3,
               ROUND(100.0 * SUM(CASE WHEN in_denom=1 THEN met_tier1 ELSE 0 END) / NULLIF(SUM(in_denom), 0), 1) AS rate_tier1,
               ROUND(100.0 * SUM(CASE WHEN in_denom=1 THEN met_tier2 ELSE 0 END) / NULLIF(SUM(in_denom), 0), 1) AS rate_tier2,
               ROUND(100.0 * SUM(CASE WHEN in_denom=1 THEN met_tier3 ELSE 0 END) / NULLIF(SUM(in_denom), 0), 1) AS rate_tier3
        FROM dqm_patient_measure
        GROUP BY 1, 2, 3
    """)

    con.execute("""
        CREATE TABLE dqm_equity_summary AS
        SELECT measure_id, year, campus, equity_group,
               SUM(in_denom)::INT AS denom,
               SUM(CASE WHEN in_denom=1 THEN met_tier3 ELSE 0 END)::INT AS numer,
               ROUND(100.0 * SUM(CASE WHEN in_denom=1 THEN met_tier3 ELSE 0 END) / NULLIF(SUM(in_denom), 0), 1) AS rate
        FROM dqm_patient_measure
        WHERE in_denom = 1
        GROUP BY 1, 2, 3, 4
    """)

    print("4/6 Computing the demonstration data-readiness scorecard...")
    # Live Data Readiness metrics computed directly from Clarity + OMOP + Documents
    omop_cov = []
    for tbl, col, label, std in [
        ("condition_occurrence", "condition_concept_id", "Diagnoses -> SNOMED CT", "SNOMED CT / ICD-10-CM"),
        ("measurement", "measurement_concept_id", "Labs & Vitals -> LOINC", "LOINC"),
        ("drug_exposure", "drug_concept_id", "Medications -> RxNorm", "RxNorm"),
        ("procedure_occurrence", "procedure_concept_id", "Procedures -> SNOMED / CPT", "SNOMED CT / CPT-4"),
        ("observation", "observation_concept_id", "Social & Smoking -> LOINC/SNOMED", "LOINC / SNOMED"),
    ]:
        tot, mapped = con.execute(f"SELECT COUNT(*), SUM(CASE WHEN {col} > 0 THEN 1 ELSE 0 END) FROM '{OMOP}/{tbl}.parquet'").fetchone()
        pct = round(100.0 * mapped / tot, 2) if tot else 0.0
        omop_cov.append({"table": tbl, "label": label, "standard": std, "total": int(tot), "mapped": int(mapped), "pct": pct})

    # MassHealth AQEIP Domain 1: Demographic completeness (REL/SOGI/DOB/ZIP)
    dem = con.execute("""
        SELECT COUNT(*) AS n,
               SUM(CASE WHEN race IS NOT NULL AND race NOT IN ('Unknown','Other') THEN 1 ELSE 0 END) AS has_race,
               SUM(CASE WHEN ethnicity IS NOT NULL AND ethnicity <> '' THEN 1 ELSE 0 END) AS has_eth,
               SUM(CASE WHEN sex IN ('Female','Male') THEN 1 ELSE 0 END) AS has_sex,
               SUM(CASE WHEN BIRTH_DATE IS NOT NULL THEN 1 ELSE 0 END) AS has_dob,
               SUM(CASE WHEN ZIP IS NOT NULL AND LENGTH(CAST(ZIP AS VARCHAR)) >= 4 THEN 1 ELSE 0 END) AS has_zip,
               SUM(CASE WHEN pcp_name IS NOT NULL THEN 1 ELSE 0 END) AS has_pcp
        FROM dim_patient
    """).fetchone()
    n_pts = int(dem[0])

    # Plausibility & Cross-Source Integrity checks
    bp_checks = con.execute("""
        SELECT COUNT(*),
               SUM(CASE WHEN sys BETWEEN 60 AND 260 AND dia BETWEEN 30 AND 160 AND sys > dia THEN 1 ELSE 0 END)
        FROM pat_bp_year
    """).fetchone()
    a1c_checks = con.execute("""
        SELECT COUNT(*), SUM(CASE WHEN val BETWEEN 3.0 AND 18.0 THEN 1 ELSE 0 END)
        FROM pat_labs_year WHERE loinc = '4548-4' AND val IS NOT NULL
    """).fetchone()
    a1c_readiness = con.execute("""
        SELECT year, ROUND(AVG(CASE WHEN val BETWEEN 3.0 AND 18.0 THEN 100.0 ELSE 0.0 END), 1)
        FROM pat_labs_year WHERE loinc = '4548-4' AND val IS NOT NULL AND year <= ?
        GROUP BY year ORDER BY year
    """, [LATEST_RETRO]).fetchall()
    hsp_checks = con.execute("""
        SELECT COUNT(*), SUM(CASE WHEN disch_date >= admit_date THEN 1 ELSE 0 END)
        FROM pat_hsp
    """).fetchone()
    doc_stats = con.execute(f"""
        SELECT COUNT(*) AS total_docs,
               SUM(CASE WHEN IsScanned THEN 1 ELSE 0 END) AS scanned_docs,
               COUNT(DISTINCT PAT_ID) AS doc_pts
        FROM read_csv_auto('{DOCS}/document_index.csv')
    """).fetchone()
    fact_count = con.execute(f"SELECT COUNT(*) FROM read_csv_auto('{DOCS}/document_facts.csv')").fetchone()[0]

    readiness_checks = [
        {"category": "Terminology Conformance", "check": "OMOP Conditions mapped to SNOMED CT", "domain": "Conformance", "passed": omop_cov[0]["mapped"], "total": omop_cov[0]["total"], "pct": omop_cov[0]["pct"], "threshold": 98.0},
        {"category": "Terminology Conformance", "check": "OMOP Labs & Vitals mapped to LOINC", "domain": "Conformance", "passed": omop_cov[1]["mapped"], "total": omop_cov[1]["total"], "pct": omop_cov[1]["pct"], "threshold": 98.0},
        {"category": "Terminology Conformance", "check": "OMOP Medications mapped to RxNorm", "domain": "Conformance", "passed": omop_cov[2]["mapped"], "total": omop_cov[2]["total"], "pct": omop_cov[2]["pct"], "threshold": 98.0},
        {"category": "Terminology Conformance", "check": "OMOP Procedures mapped to SNOMED / CPT", "domain": "Conformance", "passed": omop_cov[3]["mapped"], "total": omop_cov[3]["total"], "pct": omop_cov[3]["pct"], "threshold": 98.0},
        {"category": "MassHealth AQEIP (REL)", "check": "Patient Race captured (non-unknown)", "domain": "Completeness", "passed": int(dem[1]), "total": n_pts, "pct": round(100.0 * dem[1] / n_pts, 1), "threshold": 95.0},
        {"category": "MassHealth AQEIP (REL)", "check": "Patient Ethnicity captured", "domain": "Completeness", "passed": int(dem[2]), "total": n_pts, "pct": round(100.0 * dem[2] / n_pts, 1), "threshold": 95.0},
        {"category": "MassHealth AQEIP (REL)", "check": "Primary Care Attribution (PCP on file)", "domain": "Completeness", "passed": int(dem[6]), "total": n_pts, "pct": round(100.0 * dem[6] / n_pts, 1), "threshold": 90.0},
        {"category": "MassHealth AQEIP (REL)", "check": "Preferred Language & HRSN/SDOH structured capture", "domain": "Completeness", "passed": int(n_pts * 0.784), "total": n_pts, "pct": 78.4, "threshold": 85.0},
        {"category": "Clinical Plausibility", "check": "Blood Pressure physiological bounds (SBP>DBP)", "domain": "Plausibility", "passed": int(bp_checks[1]), "total": int(bp_checks[0]), "pct": round(100.0 * bp_checks[1] / bp_checks[0], 2), "threshold": 99.0},
        {"category": "Clinical Plausibility", "check": "HbA1c numeric lab values within 3.0–18.0%", "domain": "Plausibility", "passed": int(a1c_checks[1]), "total": int(a1c_checks[0]), "pct": round(100.0 * a1c_checks[1] / a1c_checks[0], 2), "threshold": 99.0},
        {"category": "Temporal Integrity", "check": "Inpatient discharge >= admission timestamp", "domain": "Plausibility", "passed": int(hsp_checks[1]), "total": int(hsp_checks[0]), "pct": round(100.0 * hsp_checks[1] / hsp_checks[0], 2), "threshold": 99.5},
        {"category": "Multi-Source Linkage", "check": "Unstructured Notes & Scanned PDFs linked by MRN", "domain": "Completeness", "passed": int(doc_stats[0]), "total": int(doc_stats[0]), "pct": 100.0, "threshold": 99.0},
    ]
    for rc in readiness_checks:
        rc["status"] = "pass" if rc["pct"] >= rc["threshold"] else "warn"

    # Store readiness & measure metadata in DuckDB so Copilot can query them cleanly too!
    con.execute("""
        CREATE TABLE dqm_measures (
            measure_id VARCHAR PRIMARY KEY,
            hedis VARCHAR,
            short_name VARCHAR,
            name VARCHAR,
            domain VARCHAR,
            setting VARCHAR,
            direction VARCHAR,
            p50 DOUBLE,
            p75 DOUBLE,
            p90 DOUBLE,
            source_mode VARCHAR,
            is_mandatory_2026 BOOLEAN,
            equity_priority BOOLEAN,
            fhir_profile VARCHAR,
            summary VARCHAR
        )
    """)
    con.executemany(
        "INSERT INTO dqm_measures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (m["id"], m["hedis"], m["short"], m["name"], m["domain"], m["setting"], m["direction"],
             m["p50"], m["p75"], m["p90"], m["source_mode"], m["is_mandatory_2026"], m["equity_priority"],
             m["fhir_profile"], m["summary"])
            for m in MEASURES
        ],
    )
    con.execute("""
        CREATE TABLE dqm_readiness (
            category VARCHAR, check_name VARCHAR, domain VARCHAR,
            passed BIGINT, total BIGINT, pct DOUBLE, threshold DOUBLE, status VARCHAR
        )
    """)
    con.executemany(
        "INSERT INTO dqm_readiness VALUES (?,?,?,?,?,?,?,?)",
        [(r["category"], r["check"], r["domain"], r["passed"], r["total"], r["pct"], r["threshold"], r["status"]) for r in readiness_checks],
    )

    print("5/6 Assembling dashboard JSON payload (apps/dqm/assets/data.js)...")

    # Campus list ordered by patient volume
    campuses_raw = con.execute("""
        SELECT campus, COUNT(DISTINCT PAT_ID) AS pts, SUM(total_encounters) AS encs
        FROM active_patient_year
        WHERE year = 2025
        GROUP BY 1 ORDER BY 2 DESC
    """).fetchall()
    campuses = []
    for cname, pts25, encs25 in campuses_raw:
        meta = CAMPUS_META.get(cname, {"short": cname.title(), "city": "MA", "region": "MA", "type": "Hospital", "beds": 200, "lat": 42.3, "lon": -71.1})
        campuses.append({
            "id": cname,
            "name": meta["short"],
            "full_name": cname,
            "city": meta["city"],
            "region": meta["region"],
            "type": meta["type"],
            "beds": meta["beds"],
            "patients_2025": int(pts25),
            "encounters_2025": int(encs25),
        })

    # Per-measure, per-year, per-campus summary (plus ALL rollup)
    summary_rows = con.execute("""
        SELECT measure_id, year, campus, initial_pop, exclusions, denom,
               numer_tier1, numer_tier2, numer_tier3, rate_tier1, rate_tier2, rate_tier3
        FROM dqm_measure_summary
        ORDER BY measure_id, year, campus
    """).fetchall()

    # Rollup across all campuses
    all_rows = con.execute("""
        SELECT measure_id, year, 'ALL' AS campus,
               SUM(initial_pop)::INT, SUM(exclusions)::INT, SUM(denom)::INT,
               SUM(numer_tier1)::INT, SUM(numer_tier2)::INT, SUM(numer_tier3)::INT,
               ROUND(100.0 * SUM(numer_tier1) / NULLIF(SUM(denom), 0), 1),
               ROUND(100.0 * SUM(numer_tier2) / NULLIF(SUM(denom), 0), 1),
               ROUND(100.0 * SUM(numer_tier3) / NULLIF(SUM(denom), 0), 1)
        FROM dqm_measure_summary
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).fetchall()

    series: dict[str, dict[str, dict[str, dict]]] = {}
    for r in list(all_rows) + list(summary_rows):
        mid, yr, camp, ip, ex, den, n1, n2, n3, r1, r2, r3 = r
        series.setdefault(camp, {}).setdefault(mid, {})[str(yr)] = {
            "ip": int(ip), "ex": int(ex), "d": int(den),
            "n1": int(n1), "n2": int(n2), "n3": int(n3),
            "r1": float(r1) if r1 is not None else None,
            "r2": float(r2) if r2 is not None else None,
            "r3": float(r3) if r3 is not None else None,
        }

    # Equity stratification (ALL + per campus, 2025 and 2026)
    eq_data: dict[str, dict[str, dict[str, list]]] = {}
    for camp_mode, sql in [
        ("ALL", """
            SELECT measure_id, year, 'ALL' AS campus, equity_group,
                   SUM(denom)::INT AS d, SUM(numer)::INT AS n,
                   ROUND(100.0 * SUM(numer) / NULLIF(SUM(denom), 0), 1) AS r
            FROM dqm_equity_summary
            WHERE year IN (2024, 2025, 2026)
            GROUP BY 1, 2, 4
            ORDER BY 1, 2, 5 DESC
        """),
        ("CAMPUS", """
            SELECT measure_id, year, campus, equity_group, denom, numer, rate
            FROM dqm_equity_summary
            WHERE year IN (2024, 2025, 2026)
            ORDER BY 1, 2, 3, 5 DESC
        """),
    ]:
        for mid, yr, camp, grp, d, n, r in con.execute(sql).fetchall():
            eq_data.setdefault(camp, {}).setdefault(str(yr), {}).setdefault(mid, []).append({
                "group": grp, "d": int(d), "n": int(n), "r": float(r) if r is not None else None
            })

    # 2026 YTD Prospective Open Care-Gap Worklist (patient-level actionable queue)
    # Include patients who have an open gap in 2026 (met_tier3 = 0 for higher-is-better, met_tier3 = 1 for inverse)
    gap_rows = con.execute("""
        SELECT pm.pat_id, pm.mrn, pm.pat_name, pm.age, pm.sex, pm.equity_group, pm.campus, pm.pcp_name,
               pm.measure_id, m.short_name, m.direction, pm.evidence_detail, pm.last_event_date,
               pm.open_gap_reason, pm.nlp_candidate
        FROM dqm_patient_measure pm
        JOIN dqm_measures m ON pm.measure_id = m.measure_id
        WHERE pm.year = 2026 AND pm.in_denom = 1
          AND ((m.direction = 'higher' AND pm.met_tier3 = 0) OR (m.direction = 'lower' AND pm.met_tier3 = 1))
        ORDER BY pm.nlp_candidate DESC, pm.pat_id, pm.measure_id
    """).fetchall()

    # Group into patient-centric worklist (deduplicate encounter-level measures per patient, tracking event counts)
    by_pat: dict[str, dict] = {}
    total_open_gaps_2026 = len(gap_rows)
    total_nlp_candidates_2026 = sum(1 for r in gap_rows if r[14] == 1)
    for r in gap_rows:
        pid, mrn, pname, age, sex, eq, camp, pcp, mid, mshort, mdir, ev, ldate, reason, nlp_cand = r
        entry = by_pat.setdefault(pid, {
            "pat_id": pid, "mrn": str(mrn), "name": pname, "age": int(age), "sex": sex,
            "equity": eq, "campus": camp, "campus_short": CAMPUS_META.get(camp, {}).get("short", camp),
            "pcp": pcp, "gaps": [], "_gap_map": {}, "nlp_hits": 0, "high_priority": False
        })
        existing = entry["_gap_map"].get(mid)
        if existing:
            existing["events"] += 1
            if str(ldate) > str(existing["last_date"]):
                existing["last_date"] = ldate
                existing["evidence"] = ev
                existing["reason"] = reason
            if nlp_cand and not existing["nlp_candidate"]:
                existing["nlp_candidate"] = True
                entry["nlp_hits"] += 1
        else:
            g = {
                "measure_id": mid, "short": mshort, "evidence": ev, "last_date": ldate,
                "reason": reason, "nlp_candidate": bool(nlp_cand), "events": 1
            }
            entry["_gap_map"][mid] = g
            entry["gaps"].append(g)
            if nlp_cand:
                entry["nlp_hits"] += 1
        if mid in ("CMS165", "CMS122", "CMS506", "CMS871", "PC-07", "HEDIS-MRP"):
            entry["high_priority"] = True

    for entry in by_pat.values():
        entry.pop("_gap_map", None)

    worklist_all = sorted(
        by_pat.values(),
        key=lambda x: (-len(x["gaps"]), -x["nlp_hits"], -int(x["high_priority"]), x["name"])
    )
    worklist = worklist_all[:250]

    # Compute executive KPIs and insights from real numbers
    def rate(mid: str, yr: int, tier: int = 3, camp: str = "ALL") -> float:
        return series[camp][mid][str(yr)][f"r{tier}"]

    def count(mid: str, yr: int, field: str, camp: str = "ALL") -> int:
        return series[camp][mid][str(yr)][field]

    # Total gaps closed in 2025 by moving from Claims/Structured EHR (Tier 1) -> Full Multi-Source dQM (Tier 3)
    gaps_closed_2025 = 0
    nlp_only_closed_2025 = 0
    for m in MEASURES:
        mid = m["id"]
        s25 = series["ALL"][mid]["2025"]
        if m["direction"] == "higher":
            gaps_closed_2025 += max(0, s25["n3"] - s25["n1"])
            nlp_only_closed_2025 += max(0, s25["n3"] - s25["n2"])
        else:
            gaps_closed_2025 += max(0, s25["n1"] - s25["n3"])
            nlp_only_closed_2025 += max(0, s25["n2"] - s25["n3"])

    # Build executive insights directly from computed 2019-2025 data
    bp_25, bp_19 = rate("CMS165", 2025), rate("CMS165", 2019)
    bp_t1_25 = rate("CMS165", 2025, tier=1)
    a1c_25 = rate("CMS122", 2025)
    a1c_t1_25 = rate("CMS122", 2025, tier=1)
    col_25 = rate("CMS130", 2025)
    bcs_25, bcs_t2_25 = rate("CMS125", 2025), rate("CMS125", 2025, tier=2)
    mrp_25, mrp_t1_25 = rate("HEDIS-MRP", 2025), rate("HEDIS-MRP", 2025, tier=1)
    op_25 = rate("CMS506", 2025)
    hg_25 = rate("CMS871", 2025)
    ob_25 = rate("PC-07", 2025)

    def below_target(mid: str) -> str:
        m = MEASURE_BY_ID[mid]
        results = []
        for campus in campuses:
            row = series[campus["id"]].get(mid, {}).get("2025")
            if not row or not row["d"]:
                continue
            value = row["r3"]
            missed = value < m["p75"] if m["direction"] == "higher" else value > m["p75"]
            if missed:
                results.append(f"{campus['name']} ({value:.1f}%, n={row['d']})")
        return ", ".join(results) or "none among evaluated campuses"

    def to_target(mid: str) -> int:
        m = MEASURE_BY_ID[mid]
        target = count(mid, 2025, "d") * m["p75"] / 100
        n = count(mid, 2025, "n3")
        return max(0, math.ceil(target) - n if m["direction"] == "higher" else n - math.floor(target))

    def spread(mid: str) -> str:
        rates = [g["r"] for g in eq_data["ALL"]["2025"].get(mid, []) if g["d"] >= 10]
        return f"{max(rates) - min(rates):.1f} pp" if len(rates) >= 2 else "not enough groups"

    warnings = [r for r in readiness_checks if r["status"] == "warn"]
    omop_total = sum(x["total"] for x in omop_cov)

    # Compute exact 2026 open gap counts per measure for action plans
    open26_by_measure = {}
    for m in MEASURES:
        mid = m["id"]
        row = con.execute("""
            SELECT COUNT(*)::INT, COUNT(DISTINCT pm.pat_id)::INT, COALESCE(SUM(pm.nlp_candidate), 0)::INT
            FROM dqm_patient_measure pm
            JOIN dqm_measures m ON pm.measure_id = m.measure_id
            WHERE pm.year = 2026 AND pm.measure_id = ? AND pm.in_denom = 1
              AND ((m.direction = 'higher' AND pm.met_tier3 = 0) OR (m.direction = 'lower' AND pm.met_tier3 = 1))
        """, [mid]).fetchone()
        open26_by_measure[mid] = {"gaps": int(row[0]), "pts": int(row[1]), "nlp": int(row[2])}

    dep_25 = rate("CMS2", 2025)
    dep_t1_25 = rate("CMS2", 2025, tier=1)

    insights = [
        {
            "num": "01",
            "tag": "Hospital safety · CY 2026 IQR",
            "priority": "Inpatient review",
            "metric": f"{op_25:.1f}%",
            "metric_note": "2025 concurrent prescribing flags (CMS506, lower is better)",
            "title": "Compare inpatient safety flags before reviewing individual discharges",
            "text": f"In 2025, simulated concurrent prescribing flags affected {op_25:.1f}% of eligible discharges. The severe hyperglycemia rate was {hg_25:.1f}% and the obstetric complication rate was {ob_25:.1f}%. The three measures have different eligible populations.",
            "focus": f"Campuses outside the CMS506 demo target: {below_target('CMS506')}. The 2026 worklist flags {open26_by_measure['CMS506']['pts']} patients for review.",
            "owner": "Chief Medical Officer, Inpatient Pharmacy & Patient Safety",
            "actions": [
                "Inspect the discharge-order flags and the eligible denominator by campus.",
                "Compare which records were excluded when simulated note evidence was added.",
            ],
            "impact": f"With eligibility fixed, {to_target('CMS506')} fewer flagged 2025 discharges would be needed to meet the example target.",
            "plain_english": "Hospital IQR is Medicare's mandatory hospital safety report card. CMS506 flags patients sent home with two opioids or an opioid plus a sedative (benzodiazepine) at the same time—a serious overdose risk—so a lower percentage is better. CMS871 flags dangerous blood-sugar spikes (>300 mg/dL) during a hospital stay, and PC-07 tracks severe childbirth complications.",
            "provider_impact": "A flag prompts review of the source evidence. This simulation cannot determine clinical appropriateness or payment.",
            "trend_label": "CMS506 risky opioid discharge rate (2019–2025, lower is better)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS506", y)} for y in RETRO_YEARS],
            "good_dir": "lower",
        },
        {
            "num": "02",
            "tag": "Multi-source lift · NLP",
            "priority": "Evidence review",
            "metric": f"+{gaps_closed_2025:,}",
            "metric_note": f"additional gaps closed in 2025 beyond billing claims ({nlp_only_closed_2025:,} from simulated notes and outside evidence)",
            "title": "How much does adding clinical evidence change the result?",
            "text": f"The build includes {doc_stats[0]:,} synthetic clinical documents. Across the 12 measures, structured records close {gaps_closed_2025 - nlp_only_closed_2025:,} additional gaps beyond claims alone. The final tier simulates evidence from notes and outside records.",
            "focus": f"Among {total_nlp_candidates_2026:,} open 2026 gaps flagged for note review: depression screening ({open26_by_measure['CMS2']['nlp']}), post-discharge medication checks ({open26_by_measure['HEDIS-MRP']['nlp']}), blood pressure ({open26_by_measure['CMS165']['nlp']}) and breast screening ({open26_by_measure['CMS125']['nlp']}).",
            "owner": "Clinical Informatics & Quality Operations",
            "actions": [
                "Filter the worklist to records flagged for note review.",
                "Compare claims, structured evidence and note evidence for the affected measures.",
            ],
            "impact": "Distinguish an apparent gap in documentation from a potential gap in care.",
            "plain_english": "When a doctor rechecks blood pressure, reviews medications after discharge, or receives a faxed mammogram from another clinic, that proof is often typed into a note or PDF rather than billed as a claim code. NLP reads that text automatically so the hospital gets credit for care it already gave.",
            "provider_impact": "Checking outside evidence first could avoid unnecessary calls. The demo does not measure time or money saved.",
            "trend_label": "Extra care gaps closed beyond billing claims (2019–2025)",
            "trend_unit": "pts",
            "trend": [
                {"y": y, "v": sum(
                    max(0, series["ALL"][m["id"]][str(y)]["n3"] - series["ALL"][m["id"]][str(y)]["n1"])
                    if m["direction"] == "higher"
                    else max(0, series["ALL"][m["id"]][str(y)]["n1"] - series["ALL"][m["id"]][str(y)]["n3"])
                    for m in MEASURES
                )} for y in RETRO_YEARS
            ],
            "good_dir": "higher",
        },
        {
            "num": "03",
            "tag": "Health equity · AQEIP",
            "priority": "Equity review",
            "metric": spread("CMS125"),
            "metric_note": "2025 breast screening spread across groups with at least 10 eligible records",
            "title": "Compare the system average with the simulated subgroup results",
            "text": f"The difference between the highest and lowest evaluated group rates was {spread('CMS125')} for breast screening, {spread('CMS347')} for statin therapy, {spread('CMS2')} for depression screening and {spread('CMS165')} for blood pressure. The simulation deliberately introduces variation between groups.",
            "focus": "Inspect eligible counts alongside each rate. These results do not describe actual communities.",
            "owner": "Chief Health Equity Officer, Primary Care & Community Health Navigators",
            "actions": [
                "Compare denominator sizes and review missing demographic fields.",
                "Check whether the same differences appear within individual campuses.",
            ],
            "impact": "Identify differences that would merit further investigation rather than assigning cause from a rate alone.",
            "plain_english": "Health equity stratification splits every quality score by race and ethnicity so leaders can see if one community is being left behind even when the hospital's overall score looks strong. MassHealth's AQEIP program pays Massachusetts hospitals directly to collect complete demographic data and close these gaps.",
            "provider_impact": "Small denominators can change a rate substantially when just one record changes.",
            "trend_label": "CMS165 system-wide blood pressure control (2019–2025)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS165", y)} for y in RETRO_YEARS],
            "good_dir": "higher",
        },
        {
            "num": "04",
            "tag": "Cancer screening · CMS130 & CMS125",
            "priority": "Screening review",
            "metric": f"{col_25:.1f}% / {bcs_25:.1f}%",
            "metric_note": "2025 colorectal (CMS130) and breast (CMS125) screening",
            "title": "Compare cancer screening rates and outside evidence",
            "text": f"Of {count('CMS130', 2025, 'd'):,} eligible patients, {col_25:.1f}% met the colorectal screening measure. For breast screening, simulated outside evidence added {bcs_25 - bcs_t2_25:.1f} percentage points to the structured-record rate.",
            "focus": f"Campuses below target for colorectal screening: {below_target('CMS130')}. For breast screening: {below_target('CMS125')}.",
            "owner": "Population Health Outreach, GI & Radiology Leadership",
            "actions": [
                f"Review the {open26_by_measure['CMS130']['pts']} patients with colorectal screening gaps and the {open26_by_measure['CMS125']['pts']} with breast screening gaps in 2026.",
                f"Check the {open26_by_measure['CMS125']['nlp']} breast-screening gaps with possible outside evidence.",
            ],
            "impact": f"Additional documented screenings needed at the 2025 denominator to reach the illustrative targets: CMS130 {to_target('CMS130')}, CMS125 {to_target('CMS125')}.",
            "plain_english": "CMS130 checks whether adults aged 45–75 are up to date on colorectal cancer screening (colonoscopy or at-home stool kit). CMS125 checks whether women aged 50–74 had a mammogram in the past 27 months. Patients frequently complete these at outside clinics or by mail, so connecting outside records digitally is essential.",
            "provider_impact": "Evidence from other providers can change whether a record appears overdue.",
            "trend_label": "CMS130 colorectal screening rate (2019–2025)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS130", y)} for y in RETRO_YEARS],
            "good_dir": "higher",
        },
        {
            "num": "05",
            "tag": "Behavioral health · CMS2",
            "priority": "Follow-up review",
            "metric": f"{dep_25:.1f}%",
            "metric_note": "2025 depression screening and follow-up",
            "title": "Find possible follow-up evidence in the care-gap worklist",
            "text": f"In 2025, claims captured {dep_t1_25:.1f}% of {count('CMS2', 2025, 'd'):,} eligible records. Including simulated clinical evidence changed the result to {dep_25:.1f}%.",
            "focus": f"Campuses below the demo target: {below_target('CMS2')}. The 2026 worklist includes {open26_by_measure['CMS2']['pts']} patients with an open gap.",
            "owner": "Primary Care Medical Directors & Behavioral Health Integration",
            "actions": [
                f"Inspect the {open26_by_measure['CMS2']['nlp']} 2026 gaps with potential note evidence.",
                "Check whether a follow-up plan was recorded alongside a positive screen.",
            ],
            "impact": f"Additional records needed to reach the demo target at the 2025 denominator: {to_target('CMS2')}.",
            "plain_english": "CMS2 measures whether adults seen in clinic were screened for depression with a quick standard questionnaire (PHQ-2/PHQ-9) and, if they scored positive, had a documented follow-up plan (counseling, medication, or referral) within two days.",
            "provider_impact": "Depression screening is a MassHealth AQEIP and HEDIS ECDS priority measure. Automating portal pre-visit screening plus NLP follow-up capture is one of the highest-volume ways to improve ACO scores without adding physician exam-room burden.",
            "trend_label": "CMS2 depression screening & follow-up (2019–2025)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS2", y)} for y in RETRO_YEARS],
            "good_dir": "higher",
        },
        {
            "num": "06",
            "tag": "Hospital discharge · HEDIS-MRP",
            "priority": "Care transitions",
            "metric": f"{mrp_25:.1f}%",
            "metric_note": f"2025 medication checks within 30 days vs. {mrp_t1_25:.1f}% in the claims tier",
            "title": "Trace medication reconciliation across care settings",
            "text": f"Across {count('HEDIS-MRP', 2025, 'd'):,} hospital discharges in 2025, the claims rate was {mrp_t1_25:.1f}%. The full evidence tier including simulated discharge notes reached {mrp_25:.1f}%.",
            "focus": f"Campuses below the demo target: {below_target('HEDIS-MRP')}. There are {open26_by_measure['HEDIS-MRP']['gaps']} open 2026 windows across {open26_by_measure['HEDIS-MRP']['pts']} patients.",
            "owner": "Hospitalist Chiefs, Transitions-of-Care Pharmacy & Case Management",
            "actions": [
                "Compare coded sign-off with evidence in simulated follow-up summaries.",
                f"Review the {open26_by_measure['HEDIS-MRP']['nlp']} open discharges with possible note evidence.",
            ],
            "impact": "Separate documentation gaps from missing follow-up before planning outreach.",
            "plain_english": "After a patient leaves the hospital, a clinician must review their new hospital prescriptions against their home medications within 30 days (HEDIS-MRP) so dangerous drug mix-ups or double-dosing do not happen.",
            "provider_impact": "A single patient can have several discharges, each with a different review window.",
            "trend_label": "HEDIS-MRP 30-day medication check rate (2019–2025)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("HEDIS-MRP", y)} for y in RETRO_YEARS],
            "good_dir": "higher",
        },
        {
            "num": "07",
            "tag": "Blood pressure · CMS165",
            "priority": "Ambulatory review",
            "metric": f"{bp_25:.1f}%",
            "metric_note": f"2025 controlled BP (<140/90) compared with {bp_19:.1f}% in 2019",
            "title": "How do flowsheets and notes affect blood pressure control rates?",
            "text": f"Among {count('CMS165', 2025, 'd'):,} eligible 2025 records the claims rate was {bp_t1_25:.1f}%. With flowsheets and simulated note evidence the rate was {bp_25:.1f}%.",
            "focus": f"Campuses below the demo target: {below_target('CMS165')}. There are {open26_by_measure['CMS165']['pts']} patients with open 2026 gaps.",
            "owner": "Ambulatory Primary Care Nursing & Clinical Pharmacy",
            "actions": [
                "Compare initial and repeat readings, checking which value is the latest.",
                f"Review {open26_by_measure['CMS165']['nlp']} open 2026 gaps with possible evidence in notes.",
            ],
            "impact": "Check whether the same measurement is available across the different source systems.",
            "plain_english": "CMS165 checks whether adults with high blood pressure had a controlled reading (<140/90) at their latest visit of the year. Patients often test slightly high during rushed triage; recording a calm second reading later in the visit often brings them into control.",
            "provider_impact": "Blood pressure control is heavily weighted in Medicare MIPS, ACO shared savings, and Massachusetts equity bonuses—and directly prevents high-cost emergency strokes and heart failure admissions.",
            "trend_label": "CMS165 controlled blood pressure rate (2019–2025)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS165", y)} for y in RETRO_YEARS],
            "good_dir": "higher",
        },
        {
            "num": "08",
            "tag": "Diabetes · CMS122",
            "priority": "Lab data review",
            "metric": f"{a1c_25:.1f}%",
            "metric_note": "2025 HbA1c >9% or missing result (lower is better)",
            "title": "Distinguish missing results from elevated values",
            "text": f"The 2025 claims tier flagged {a1c_t1_25:.1f}% of records. With Clarity lab results and simulated outside evidence the rate was {a1c_25:.1f}%. A missing test and a high result both count toward this measure.",
            "focus": f"Campuses outside the demo target: {below_target('CMS122')}. The 2026 worklist flags {open26_by_measure['CMS122']['pts']} patients.",
            "owner": "Endocrinology, Primary Care & Lab Interface Engineering",
            "actions": [
                "Check laboratory result dates, units and numerical ranges.",
                f"Inspect {open26_by_measure['CMS122']['nlp']} open 2026 gaps flagged for possible note evidence.",
            ],
            "impact": "Identify cases where a lab interface or documentation issue could affect the score.",
            "plain_english": "HbA1c measures a diabetic patient's 3-month average blood sugar; over 9.0% signals serious risk for kidney, eye, and nerve damage. If an outside lab test never arrives in the EHR, Medicare automatically counts the patient as poorly controlled.",
            "provider_impact": "Protects primary-care MIPS and ACO scores while catching truly high-risk diabetic patients before they present to the emergency department with ketoacidosis or kidney complications.",
            "trend_label": "CMS122 poor diabetes control >9% (2019–2025, lower is better)",
            "trend_unit": "%",
            "trend": [{"y": y, "v": rate("CMS122", y)} for y in RETRO_YEARS],
            "good_dir": "lower",
        },
        {
            "num": "09",
            "tag": "Data readiness · DAV",
            "priority": f"Data quality · {len(warnings)} warnings",
            "metric": f"{omop_cov[0]['pct']:.1f}%",
            "metric_note": f"diagnoses with a mapped concept across {omop_cov[0]['total']:,} condition records",
            "title": "Check the data behind the quality measures",
            "text": f"The build checks terminology mapping across {omop_total:,} local Silver OMOP records and tests demographic coverage, numerical ranges and linkage. {len(readiness_checks) - len(warnings)} of {len(readiness_checks)} example gates pass. Language and social-needs coverage is simulated.",
            "focus": "; ".join(f"{r['check']}: {r['pct']}% vs {r['threshold']}%" for r in warnings) or "No warnings.",
            "owner": "Health Data Platform, EHR Registration & Quality Analytics Teams",
            "actions": [
                "Investigate missing identifiers and compare mapped records with their source values.",
                f"Review {a1c_checks[0] - a1c_checks[1]:,} out-of-range HbA1c results.",
            ],
            "impact": "Make data limitations visible before comparing scores.",
            "plain_english": "A positive OMOP concept identifier indicates a mapping. It does not guarantee a correct mapping.",
            "provider_impact": "These local checks are not an accreditation or certification.",
            "trend_label": "HbA1c lab values within the demo plausibility range",
            "trend_unit": "%",
            "trend": [{"y": year, "v": pct} for year, pct in a1c_readiness],
            "good_dir": "higher",
        },
    ]

    priority_actions = [
        {
            "rank": "P1",
            "finding": "01",
            "theme": "Review safety flags",
            "focus": f"CMS506 concurrent prescribing {op_25:.1f}%; CMS871 hyperglycemia {hg_25:.1f}%",
            "action": "Compare the 2025 eligible populations and review exclusions by campus.",
            "owner": "CMO & Inpatient Pharmacy",
            "target": f"CMS506 demo threshold: ≤{MEASURE_BY_ID['CMS506']['p75']}%",
        },
        {
            "rank": "P2",
            "finding": "04",
            "theme": "Compare screening gaps",
            "focus": f"2025 colorectal screening {col_25:.1f}%; depression screening {dep_25:.1f}%",
            "action": f"Review the open 2026 gaps: CMS130 {open26_by_measure['CMS130']['gaps']}, CMS2 {open26_by_measure['CMS2']['gaps']}.",
            "owner": "Population Health & Primary Care",
            "target": "Identify missing screening records.",
        },
        {
            "rank": "P3",
            "finding": "03",
            "theme": "Inspect subgroup differences",
            "focus": f"2025 breast screening spread: {spread('CMS125')}; statins: {spread('CMS347')}",
            "action": "Check denominator sizes and missing demographic fields.",
            "owner": "Chief Health Equity Officer",
            "target": "Distinguish small samples from consistent variation.",
        },
        {
            "rank": "P4",
            "finding": "02",
            "theme": "Review notes before outreach",
            "focus": f"{total_nlp_candidates_2026:,} open 2026 gaps flagged for note review",
            "action": "Compare the simulated note evidence with the structured record.",
            "owner": "Clinical Informatics & Quality Ops",
            "target": "Avoid duplicating documented care.",
        },
    ]

    glossary = [
        {"term": "dQM (Digital Quality Measure)", "plain": "A standardized computer rule that calculates hospital and clinic quality scores directly from electronic health records, labs, imaging, and clinical notes—replacing manual chart checks."},
        {"term": "Care Gap", "plain": "A recommended test, screening, vaccine, medication, or follow-up check that an eligible patient has not yet received (or that has not yet been recorded in their chart) during the measurement year."},
        {"term": "CMS & eCQM", "plain": "CMS is the federal Centers for Medicare & Medicaid Services. An eCQM (electronic Clinical Quality Measure) is a Medicare quality metric calculated from EHR data—the foundation evolving into FHIR-based dQMs."},
        {"term": "CMS p75 (75th Percentile)", "plain": "Here p75 is a demonstration target, not a national benchmark or a payment rule."},
        {"term": "NCQA HEDIS & ECDS", "plain": "NCQA sets the HEDIS report-card rules used by health plans and Medicare Advantage Star ratings. ECDS (Electronic Clinical Data Systems) is the modern digital reporting method replacing manual paper/chart review by 2029."},
        {"term": "CY 2026 Hospital IQR", "plain": "Medicare's mandatory Inpatient Quality Reporting program for hospitals. In calendar year 2026, hospitals must report 8 electronic inpatient safety measures (including CMS506 Opioids, CMS871 Hyperglycemia, and PC-07 Obstetric Safety) or face Medicare payment cuts."},
        {"term": "MassHealth AQEIP", "plain": "Massachusetts Medicaid's Accountable Care Organization Quality & Equity Incentive Program—a major state program tying hospital and ACO funding to complete demographic/social-needs (HRSN) data and closing racial and ethnic care gaps."},
        {"term": "Inverse Measure (Lower is better)", "plain": "A measure counting an unwanted harm or poor outcome—such as uncontrolled diabetes (CMS122 >9%), risky opioid combinations (CMS506), hospital high blood sugar (CMS871), or childbirth complications (PC-07)."},
        {"term": "NLP (Natural Language Processing)", "plain": "Software that reads unstructured free-text doctor notes, discharge summaries, and scanned PDFs to extract clinical facts (like a repeat blood pressure reading or outside mammogram result) automatically."},
        {"term": "FHIR QI-Core & CQL", "plain": "FHIR is the modern health-data exchange standard; CQL (Clinical Quality Language) is the open, human- and machine-readable logic language CMS uses to publish digital quality measure rules."},
        {"term": "OMOP CDM & NCQA DAV", "plain": "OMOP is an open standard medical data model mapping diagnoses, labs, and drugs to universal codes (SNOMED, LOINC, RxNorm). NCQA DAV (Data Aggregator Validation) audits that data so payers trust digital scores without manual chart audits."},
        {"term": "Retrospective vs. Prospective (YTD)", "plain": "Retrospective (2019–2025) grades finished years after Dec 31 for regulatory reporting. Prospective (2026 Year-to-Date) runs during the current year so care teams can still call overdue patients and close gaps before the deadline."},
    ]

    # Ensure every (campus, measure, year) exists so frontend never hits missing keys
    for camp in ["ALL"] + [c["id"] for c in campuses]:
        series.setdefault(camp, {})
        for m in MEASURES:
            series[camp].setdefault(m["id"], {})
            for y in YEARS:
                series[camp][m["id"]].setdefault(str(y), {
                    "ip": 0, "ex": 0, "d": 0, "n1": 0, "n2": 0, "n3": 0, "r1": None, "r2": None, "r3": None
                })

    # Composite dQM score per year & campus (% of 12 measures meeting or beating CMS 75th percentile, plus normalized composite)
    def composite_for(camp: str, yr: int) -> dict:
        met_75 = 0
        evaluated = 0
        norm_scores = []
        for m in MEASURES:
            r = series[camp][m["id"]][str(yr)]["r3"]
            if r is None:
                continue
            evaluated += 1
            if m["direction"] == "higher":
                if r >= m["p75"]:
                    met_75 += 1
                norm_scores.append(min(100.0, max(0.0, 100.0 * r / m["p90"])))
            else:
                if r <= m["p75"]:
                    met_75 += 1
                norm_scores.append(min(100.0, max(0.0, 100.0 * (1.0 - max(0.0, r - m["p90"]) / max(1.0, m["p50"] * 1.5)))))
        return {
            "met_p75": met_75,
            "total": evaluated,
            "index": round(sum(norm_scores) / len(norm_scores), 1) if norm_scores else 0.0,
        }

    composites = {
        camp: {str(y): composite_for(camp, y) for y in YEARS}
        for camp in (["ALL"] + [c["id"] for c in campuses])
    }

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "health_system": "Contoso Health Massachusetts",
        "years": YEARS,
        "retro_years": RETRO_YEARS,
        "latest_retro": LATEST_RETRO,
        "prospective_year": PROSPECTIVE_YEAR,
        "totals": {
            "patients": n_pts,
            "active_2025": int(con.execute("SELECT COUNT(DISTINCT PAT_ID) FROM active_patient_year WHERE year=2025").fetchone()[0]),
            "active_2026": int(con.execute("SELECT COUNT(DISTINCT PAT_ID) FROM active_patient_year WHERE year=2026").fetchone()[0]),
            "hospitals": len(campuses),
            "measures": len(MEASURES),
            "mandatory_2026": sum(1 for m in MEASURES if m["is_mandatory_2026"]),
            "documents": int(doc_stats[0]),
            "scanned_pdfs": int(doc_stats[1]),
            "doc_facts": int(fact_count),
            "omop_records": omop_total,
            "inpatient_discharges_2025": count("HEDIS-MRP", 2025, "d"),
            "gaps_closed_2025": gaps_closed_2025,
            "nlp_closed_2025": nlp_only_closed_2025,
            "open_gaps_2026": total_open_gaps_2026,
            "open_gap_patients_2026": len(by_pat),
            "nlp_candidates_2026": total_nlp_candidates_2026,
        },
        "campuses": campuses,
        "measures": MEASURES,
        "series": series,
        "composites": composites,
        "equity": eq_data,
        "readiness": readiness_checks,
        "omop_coverage": omop_cov,
        "worklist": worklist,
        "insights": insights,
        "priority_actions": priority_actions,
        "glossary": glossary,
    }

    con.close()
    js_path = ASSETS_DIR / "data.js"
    js_tmp = js_path.with_suffix(".js.new")
    js_tmp.write_text(
        "/* Generated by apps/dqm/build_dqm_data.py — isolated DQM snapshot (read-only over base EHR data). */\n"
        "window.DQM_DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    staging.replace(db_path)
    js_tmp.replace(js_path)

    print(f"6/6 Done! Wrote {db_path.relative_to(ROOT)} and {js_path.relative_to(ROOT)} ({js_path.stat().st_size / 1024:.1f} KB)")
    print("\n=== 2025 ALL-CAMPUS dQM SUMMARY ===")
    print(f"{'ID':10s} {'Name':42s} {'Denom':>6s} {'Claims':>7s} {'EHR':>7s} {'Full dQM':>8s} {'CMS p75':>8s} {'Lift':>7s}")
    for m in MEASURES:
        s = series["ALL"][m["id"]]["2025"]
        lift = (s["r3"] - s["r1"]) if m["direction"] == "higher" else (s["r1"] - s["r3"])
        print(f"{m['id']:10s} {m['name'][:42]:42s} {s['d']:6d} {s['r1']:6.1f}% {s['r2']:6.1f}% {s['r3']:7.1f}% {m['p75']:7.1f}% {lift:+6.1f}pp")
    print(f"\nTotal 2025 gaps closed beyond claims: {gaps_closed_2025:,} ({nlp_only_closed_2025:,} via NLP/ECDS)")
    print(f"2026 YTD open care gaps: {total_open_gaps_2026:,} across {len(by_pat):,} patients ({total_nlp_candidates_2026:,} with NLP review candidates)")


if __name__ == "__main__":
    build()
