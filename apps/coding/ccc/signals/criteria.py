"""Clinical criteria as versioned data. Each criterion is a rule (kind 'signal') citing its source; its version links
to a `signal_criteria` version row for the clocks. Criteria produce indicators only: they can start a query, never a
code (ICD-10-CM I.A.19).

The numbers below restate the cited publications in our own words. Where no publication sets a number (the house
threshold for a hemoglobin drop), the criterion says so.
"""
from __future__ import annotations

SOURCES: dict[str, dict] = {
    "SIG-SIRS-1992": {
        "label": "SIRS (ACCP/SCCM 1992; SCCM/ESICM 2001)", "published_on": "1992-06-01",
        "citation": "Bone RC et al. Definitions for sepsis and organ failure and guidelines for the use of innovative "
                    "therapies in sepsis. Chest 1992;101(6):1644-55. Levy MM et al. 2001 SCCM/ESICM/ACCP/ATS/SIS "
                    "International Sepsis Definitions Conference. Crit Care Med 2003;31(4):1250-6.",
        "url": "https://doi.org/10.1378/chest.101.6.1644"},
    "SIG-SEPSIS3-2016": {
        "label": "Sepsis-3 (2016)", "published_on": "2016-02-23",
        "citation": "Singer M et al. The Third International Consensus Definitions for Sepsis and Septic Shock (Sepsis-3). "
                    "JAMA 2016;315(8):801-10. SOFA table: Vincent JL et al. Intensive Care Med 1996;22(7):707-10.",
        "url": "https://doi.org/10.1001/jama.2016.0287"},
    "SIG-KDIGO-2012": {
        "label": "KDIGO acute kidney injury (2012)", "published_on": "2012-03-01",
        "citation": "KDIGO Clinical Practice Guideline for Acute Kidney Injury. Kidney Int Suppl 2012;2(1):1-138.",
        "url": "https://kdigo.org/guidelines/acute-kidney-injury/"},
    "SIG-KDIGO-CKD-2012": {
        "label": "KDIGO chronic kidney disease (2012)", "published_on": "2013-01-01",
        "citation": "KDIGO 2012 Clinical Practice Guideline for the Evaluation and Management of Chronic Kidney Disease. "
                    "Kidney Int Suppl 2013;3(1):1-150.",
        "url": "https://kdigo.org/guidelines/ckd-evaluation-and-management/"},
    "SIG-CAMICU-2001": {
        "label": "CAM-ICU, RASS and GCS", "published_on": "2001-12-05",
        "citation": "Ely EW et al. Delirium in mechanically ventilated patients: validity and reliability of the CAM-ICU. "
                    "JAMA 2001;286(21):2703-10. Sessler CN et al. The Richmond Agitation-Sedation Scale. Am J Respir "
                    "Crit Care Med 2002;166(10):1338-44. Teasdale G, Jennett B. Lancet 1974;2(7872):81-4.",
        "url": "https://doi.org/10.1001/jama.286.21.2703"},
    "SIG-NCD-240-2": {
        "label": "Hypoxemia thresholds (CMS NCD 240.2)", "published_on": "1993-05-01",
        "citation": "CMS National Coverage Determination 240.2, Home Use of Oxygen: arterial PO2 of 55 mmHg or less, or "
                    "oxygen saturation of 88 percent or less, at rest or with exercise.",
        "url": "https://www.cms.gov/medicare-coverage-database/view/ncd.aspx?NCDId=169"},
    "SIG-RESP-2003": {
        "label": "Acute respiratory failure (physiologic definition; Berlin 2012 for P/F)", "published_on": "2003-11-01",
        "citation": "Roussos C, Koutsoukou A. Respiratory failure. Eur Respir J 2003;22(Suppl 47):3s-14s. ARDS "
                    "Definition Task Force. Acute respiratory distress syndrome: the Berlin Definition. JAMA "
                    "2012;307(23):2526-33.",
        "url": "https://doi.org/10.1183/09031936.03.00038503"},
    "SIG-ASPEN-AND-2012": {
        "label": "ASPEN/AND adult malnutrition (2012)", "published_on": "2012-05-01",
        "citation": "White JV et al. Consensus statement: Academy of Nutrition and Dietetics and American Society for "
                    "Parenteral and Enteral Nutrition: characteristics recommended for the identification and "
                    "documentation of adult malnutrition (undernutrition). JPEN 2012;36(3):275-83.",
        "url": "https://doi.org/10.1177/0148607112440285"},
    "SIG-GLIM-2019": {
        "label": "GLIM malnutrition (2019)", "published_on": "2019-02-01",
        "citation": "Cederholm T et al. GLIM criteria for the diagnosis of malnutrition: a consensus report from the "
                    "global clinical nutrition community. Clin Nutr 2019;38(1):1-9.",
        "url": "https://doi.org/10.1016/j.clnu.2018.08.002"},
    "SIG-HF-UNIVERSAL-2021": {
        "label": "Universal definition of heart failure (2021)", "published_on": "2021-03-01",
        "citation": "Bozkurt B et al. Universal Definition and Classification of Heart Failure. J Card Fail "
                    "2021;27(4):387-413.",
        "url": "https://doi.org/10.1016/j.cardfail.2021.01.022"},
    "SIG-WHO-ANEMIA-2011": {
        "label": "WHO hemoglobin thresholds (2011) and a house drop threshold", "published_on": "2011-05-01",
        "citation": "WHO. Haemoglobin concentrations for the diagnosis of anaemia and assessment of severity "
                    "(WHO/NMH/NHD/MNM/11.1), 2011. The drop of 2 g/dL or more is this system's house threshold for "
                    "starting a query; no publication sets it.",
        "url": "https://www.who.int/publications/i/item/WHO-NMH-NHD-MNM-11.1"},
    "SIG-HYPONATREMIA-2014": {
        "label": "Hyponatraemia guideline (2014)", "published_on": "2014-02-25",
        "citation": "Spasovski G et al. Clinical practice guideline on diagnosis and treatment of hyponatraemia. Eur J "
                    "Endocrinol 2014;170(3):G1-47.",
        "url": "https://doi.org/10.1530/EJE-13-1020"},
    "SIG-NPIAP-2016": {
        "label": "NPIAP pressure injury stages (2016)", "published_on": "2016-11-01",
        "citation": "Edsberg LE et al. Revised National Pressure Ulcer Advisory Panel Pressure Injury Staging System. "
                    "J Wound Ostomy Continence Nurs 2016;43(6):585-97.",
        "url": "https://doi.org/10.1097/WON.0000000000000281"},
    "SIG-WHO-BMI-2000": {
        "label": "Adult BMI classes (WHO 2000)", "published_on": "2000-01-01",
        "citation": "WHO. Obesity: preventing and managing the global epidemic. Technical Report Series 894, 2000. "
                    "ICD-10-CM I.B.14 lets the BMI come from any clinician once a provider documents the condition.",
        "url": "https://iris.who.int/handle/10665/42330"},
    "SIG-ACOG-PB222-2020": {
        "label": "ACOG Practice Bulletin 222 (2020)", "published_on": "2020-06-01",
        "citation": "ACOG Practice Bulletin No. 222, Gestational Hypertension and Preeclampsia. Obstet Gynecol "
                    "2020;135(6):e237-60.",
        "url": "https://doi.org/10.1097/AOG.0000000000003891"},
    "SIG-ACOG-CO767-2019": {
        "label": "ACOG Committee Opinion 767 (2019)", "published_on": "2019-02-01",
        "citation": "ACOG Committee Opinion No. 767, Emergent Therapy for Acute-Onset, Severe Hypertension During "
                    "Pregnancy and the Postpartum Period. Obstet Gynecol 2019;133(2):e174-80.",
        "url": "https://doi.org/10.1097/AOG.0000000000003075"},
    "SIG-PC08-CMS1321-2026": {
        "label": "PC-08 Timely Treatment of Severe Hypertension (CMS1321v1)", "published_on": "2025-05-01",
        "citation": "eCQI Resource Center, CMS1321v1 (PC-08 Timely Treatment of Severe Hypertension), 2026 reporting "
                    "period, and the Joint Commission DDSP measure FAQ for ePC-08. Combs CA et al. Society for "
                    "Maternal-Fetal Medicine Special Statement: a quality metric for evaluating timely treatment of "
                    "severe hypertension. Am J Obstet Gynecol 2022;226(2):B2-B9.",
        "url": "https://jointcommission-ddsp.atlassian.net/wiki/spaces/DCS/pages/37486802/7.+Measure+Specific+FAQs"},
    "SIG-ACOG-PPH-2017": {
        "label": "ACOG Practice Bulletin 183 (2017)", "published_on": "2017-10-01",
        "citation": "ACOG Practice Bulletin No. 183, Postpartum Hemorrhage. Obstet Gynecol 2017;130(4):e168-86 "
                    "(reVITALize definition).",
        "url": "https://doi.org/10.1097/AOG.0000000000002351"},
    "SIG-ACOG-CO712-2017": {
        "label": "ACOG Committee Opinion 712 (2017)", "published_on": "2017-08-01",
        "citation": "ACOG Committee Opinion No. 712, Intrapartum Management of Intraamniotic Infection. Obstet Gynecol "
                    "2017;130(2):e95-e101.",
        "url": "https://doi.org/10.1097/AOG.0000000000002236"},
    "SIG-ACOG-CPU-IAI-2024": {
        "label": "ACOG Clinical Practice Update, intraamniotic infection (2024)", "published_on": "2024-06-01",
        "citation": "ACOG Clinical Practice Update: Update on Criteria for Suspected Diagnosis of Intraamniotic "
                    "Infection. Obstet Gynecol 2024. Suspected when the temperature is 39.0 C or more, or 38.0-38.9 C "
                    "with one more clinical finding.",
        "url": "https://www.acog.org/clinical/clinical-guidance/clinical-practice-update"},
    "SIG-ACOG-CPG8-2024": {
        "label": "ACOG Clinical Practice Guideline 8 (2024)", "published_on": "2024-01-01",
        "citation": "ACOG Clinical Practice Guideline No. 8, First and Second Stage Labor Management. Obstet Gynecol "
                    "2024;143(1):144-62.",
        "url": "https://www.acog.org/clinical/guidance/clinical-practice-guideline/2024/01/first-and-second-stage-labor-management"},
    "SIG-ACOG-PB190-2018": {
        "label": "ACOG Practice Bulletin 190 (2018)", "published_on": "2018-02-01",
        "citation": "ACOG Practice Bulletin No. 190, Gestational Diabetes Mellitus. Obstet Gynecol 2018;131(2):e49-e64.",
        "url": "https://doi.org/10.1097/AOG.0000000000002501"},
    "SIG-ACOG-OCC1-2014": {
        "label": "ACOG/SMFM Obstetric Care Consensus 1 (2014)", "published_on": "2014-03-01",
        "citation": "ACOG/SMFM Obstetric Care Consensus No. 1, Safe Prevention of the Primary Cesarean Delivery. "
                    "Obstet Gynecol 2014;123(3):693-711.",
        "url": "https://doi.org/10.1097/01.AOG.0000444441.04111.1d"},
    "SIG-ACOG-PB198-2018": {
        "label": "ACOG Practice Bulletin 198 (2018)", "published_on": "2018-09-01",
        "citation": "ACOG Practice Bulletin No. 198, Prevention and Management of Obstetric Lacerations at Vaginal "
                    "Delivery. Obstet Gynecol 2018;132(3):e87-e102.",
        "url": "https://doi.org/10.1097/AOG.0000000000002841"},
}

# rule_id -> criterion. `version` is the label of the rule version; `source` the version row its clocks come from.
CRITERIA: list[dict] = [
    {"rule_id": "SIG-SIRS", "module": "inpatient", "title": "SIRS criteria (Sepsis-2)", "version": "1992",
     "source": "SIG-SIRS-1992", "concept": "sepsis",
     "body": {"criteria": {"temp_c_above": 38.0, "temp_c_below": 36.0, "hr_above": 90, "rr_above": 20,
                           "paco2_below": 32, "wbc_above": 12.0, "wbc_below": 4.0, "bands_above": 10},
              "min_met": 2, "window_hours": 24,
              "meaning": "Two or more of temperature, heart rate, respiratory rate or white count outside the limits."}},
    {"rule_id": "SIG-SOFA", "module": "inpatient", "title": "SOFA rise from baseline (Sepsis-3)", "version": "2016",
     "source": "SIG-SEPSIS3-2016", "concept": "sepsis",
     "body": {"rise_min": 2, "window_hours": 24, "baseline": "known prior values, else 0 for each system",
              "systems": {"respiratory": "PaO2/FiO2 <400 1, <300 2, <200 with respiratory support 3, <100 with "
                                         "respiratory support 4 (without support, 2 at most)",
                          "coagulation": "platelets <150 1, <100 2, <50 3, <20 4",
                          "liver": "bilirubin 1.2-1.9 1, 2.0-5.9 2, 6.0-11.9 3, 12 or more 4",
                          "cardiovascular": "MAP <70 1; dopamine 5 or less or any dobutamine 2; dopamine over 5, "
                                            "epinephrine or norepinephrine 0.1 or less 3; dopamine over 15, epinephrine "
                                            "or norepinephrine over 0.1 4 (mcg/kg/min)",
                          "cns": "GCS 13-14 1, 10-12 2, 6-9 3, under 6 4",
                          "renal": "creatinine 1.2-1.9 1, 2.0-3.4 2, 3.5-4.9 3, 5.0 or more 4; urine <500 mL/d 3, "
                                   "<200 mL/d 4"}}},
    {"rule_id": "SIG-SEPSIS3", "module": "inpatient", "title": "Sepsis-3: infection with a SOFA rise of 2 or more",
     "version": "2016", "source": "SIG-SEPSIS3-2016", "concept": "sepsis",
     "body": {"requires": ["suspected or confirmed infection (cultures and antibiotics)", "SOFA rise of 2 or more"]}},
    {"rule_id": "SIG-LACTATE", "module": "inpatient", "title": "Lactate above 2 mmol/L", "version": "2016",
     "source": "SIG-SEPSIS3-2016", "concept": "sepsis", "body": {"above": 2.0, "high": 4.0}},
    {"rule_id": "SIG-KDIGO", "module": "inpatient", "title": "KDIGO acute kidney injury and its stage", "version": "2012",
     "source": "SIG-KDIGO-2012", "concept": "aki",
     "body": {"rise_48h_mg_dl": 0.3, "ratio_7d": 1.5, "stages": {"1": "1.5-1.9 times baseline or a rise of 0.3",
                                                                   "2": "2.0-2.9 times baseline",
                                                                   "3": "3 times baseline, creatinine 4.0 or more, or dialysis"},
              "baseline": "lowest known value in the year before the stay, else the lowest in the stay"}},
    {"rule_id": "SIG-CKD-EGFR", "module": "hcc", "title": "eGFR below 60 for more than 3 months", "version": "2012",
     "source": "SIG-KDIGO-CKD-2012", "concept": "ckd",
     "body": {"egfr_below": 60, "min_days_apart": 90, "categories": {"G3a": "45-59", "G3b": "30-44", "G4": "15-29",
                                                                       "G5": "under 15"}}},
    {"rule_id": "SIG-ENCEPHALOPATHY", "module": "inpatient", "title": "Acute change in mental status", "version": "2001",
     "source": "SIG-CAMICU-2001", "concept": "encephalopathy",
     "body": {"gcs_below": 15, "cam_icu": "positive", "rass_not": 0,
              "nursing_words": ["confused", "disoriented", "not making sense", "CAM-ICU positive"]}},
    {"rule_id": "SIG-HYPOXEMIA", "module": "inpatient", "title": "Oxygen saturation of 88 percent or less on room air",
     "version": "1993", "source": "SIG-NCD-240-2", "concept": "hypoxemia",
     "body": {"spo2_at_most": 88, "pao2_at_most": 55, "on": "room air, at rest or with exertion"}},
    {"rule_id": "SIG-RESP-FAILURE", "module": "inpatient", "title": "Acute respiratory failure indicators",
     "version": "2003", "source": "SIG-RESP-2003", "concept": "respiratory_failure",
     "body": {"pao2_below": 60, "spo2_below_on_room_air": 91, "pf_ratio_below": 300, "paco2_above": 50,
              "ph_below": 7.35, "rr_above": 28, "support": ["high-flow nasal cannula", "BiPAP", "CPAP", "ventilator"]}},
    {"rule_id": "SIG-ASPEN", "module": "inpatient", "title": "ASPEN/AND malnutrition characteristics", "version": "2012",
     "source": "SIG-ASPEN-AND-2012", "concept": "malnutrition",
     "body": {"min_characteristics": 2,
              "acute_illness_moderate": {"intake": "under 75% of needs for more than 7 days",
                                         "weight_loss": "1-2% in 1 week, 5% in 1 month, 7.5% in 3 months",
                                         "fat_loss": "mild", "muscle_loss": "mild", "fluid": "mild"},
              "acute_illness_severe": {"intake": "50% or less of needs for 5 days or more",
                                       "weight_loss": "over 2% in 1 week, over 5% in 1 month, over 7.5% in 3 months",
                                       "fat_loss": "moderate", "muscle_loss": "moderate", "grip": "reduced"}}},
    {"rule_id": "SIG-GLIM", "module": "inpatient", "title": "GLIM malnutrition criteria", "version": "2019",
     "source": "SIG-GLIM-2019", "concept": "malnutrition",
     "body": {"needs": "one phenotypic and one etiologic criterion",
              "phenotypic": {"weight_loss": "over 5% in 6 months or over 10% beyond 6 months",
                             "low_bmi": "under 20 (under 70 years) or under 22 (70 or older)",
                             "muscle_mass": "reduced"},
              "etiologic": {"intake": "50% or less for over 1 week, or any reduction for over 2 weeks",
                            "inflammation": "acute disease or injury, or chronic disease"}}},
    {"rule_id": "SIG-HEART-FAILURE", "module": "inpatient", "title": "Heart failure indicators", "version": "2021",
     "source": "SIG-HF-UNIVERSAL-2021", "concept": "heart_failure",
     "body": {"bnp_at_least_inpatient": 100, "bnp_at_least_ambulatory": 35, "ef_reduced_at_most": 40,
              "ef_mildly_reduced": "41-49", "ef_preserved_at_least": 50,
              "signs": ["edema", "orthopnea", "dyspnea on exertion", "weight gain", "IV diuretic"]}},
    {"rule_id": "SIG-ABLA", "module": "inpatient", "title": "Hemoglobin drop with blood loss or transfusion",
     "version": "2011", "source": "SIG-WHO-ANEMIA-2011", "concept": "anemia",
     "body": {"drop_at_least_g_dl": 2.0, "house_threshold": True, "or_transfusion": True,
              "thresholds_g_dl": {"women": 12.0, "men": 13.0, "pregnancy": 11.0}}},
    {"rule_id": "SIG-HYPONATREMIA", "module": "inpatient", "title": "Serum sodium below 135", "version": "2014",
     "source": "SIG-HYPONATREMIA-2014", "concept": "hyponatremia",
     "body": {"mild": "130-134", "moderate": "125-129", "profound": "under 125", "query_below": 130}},
    {"rule_id": "SIG-PRESSURE-INJURY", "module": "quality", "title": "Pressure injury documented with a stage",
     "version": "2016", "source": "SIG-NPIAP-2016", "concept": "pressure_injury",
     "body": {"stages": ["1", "2", "3", "4", "unstageable", "deep tissue"], "source": "nursing or wound care notes"}},
    {"rule_id": "SIG-BMI", "module": "inpatient", "title": "Body mass index class", "version": "2000",
     "source": "SIG-WHO-BMI-2000", "concept": "obesity",
     "body": {"underweight_below": 18.5, "obesity_class_1": "30.0-34.9", "obesity_class_2": "35.0-39.9",
              "obesity_class_3": "40 or more"}},
    {"rule_id": "SIG-SEVERE-HTN", "module": "births", "title": "Severe-range blood pressure confirmed within 15 minutes",
     "version": "2020", "source": "SIG-ACOG-PB222-2020", "concept": "preeclampsia",
     "body": {"sbp_at_least": 160, "dbp_at_least": 110, "confirm_within_minutes": 15}},
    {"rule_id": "SIG-SEVERE-HTN-TREATMENT", "module": "births",
     "title": "Severe hypertension treated within 60 minutes of the first severe reading (PC-08)", "version": "2026",
     "source": "SIG-PC08-CMS1321-2026", "concept": "preeclampsia",
     "body": {"treat_within_minutes": 60, "clock": "from the first severe-range reading (SBP 160 or more, or DBP 110 or "
                                                   "more)", "episode_minutes": 60,
              "persistent": "the last recheck within 15 minutes is still severe, or there is none, or any reading "
                            "from 16 to 60 minutes is severe, or there is none",
              "first_line": ["labetalol IV", "hydralazine IV", "nifedipine immediate release by mouth"],
              "not_counted": "magnesium sulfate (seizure prophylaxis, not an antihypertensive)",
              "clinical_aim": "ACOG Committee Opinion 767: treat within 30 to 60 minutes of confirmation"}},
    {"rule_id": "SIG-PREECLAMPSIA-SEVERE", "module": "births", "title": "Preeclampsia with severe features (ACOG)",
     "version": "2020", "source": "SIG-ACOG-PB222-2020", "concept": "preeclampsia",
     "body": {"severe_features": ["SBP 160 or DBP 110 confirmed", "platelets under 100", "AST or ALT twice normal",
                                  "creatinine over 1.1 or doubled", "pulmonary edema",
                                  "new headache not relieved by medication", "visual disturbances"],
              "proteinuria": {"protein_creatinine_ratio_at_least": 0.3}}},
    {"rule_id": "SIG-GEST-HTN", "module": "births", "title": "Gestational hypertension (ACOG)", "version": "2020",
     "source": "SIG-ACOG-PB222-2020", "concept": "gestational_htn",
     "body": {"sbp_at_least": 140, "dbp_at_least": 90, "apart_hours": 4, "after_weeks": 20, "without": "proteinuria"}},
    {"rule_id": "SIG-HELLP", "module": "births", "title": "HELLP syndrome criteria", "version": "2020",
     "source": "SIG-ACOG-PB222-2020", "concept": "preeclampsia",
     "body": {"platelets_below": 100, "transaminases": "AST or ALT more than twice the laboratory's upper limit",
              "transaminase_uln_default": 40, "ldh_at_least": 600, "bilirubin_at_least": 1.2,
              "hemolysis": "LDH 600 IU/L or more, or bilirubin 1.2 mg/dL or more",
              "context": "a hypertensive disorder of pregnancy (pressures 140/90 or more)"}},
    {"rule_id": "SIG-PPH", "module": "births", "title": "Postpartum hemorrhage (reVITALize)", "version": "2017",
     "source": "SIG-ACOG-PPH-2017", "concept": "pph",
     "body": {"cumulative_ml_at_least": 1000, "or": "blood loss with signs or symptoms of hypovolemia",
              "within_hours_of_birth": 24, "hypovolemia_hr_above": 110, "hypovolemia_sbp_below": 90}},
    {"rule_id": "SIG-CHORIO", "module": "births", "title": "Intraamniotic infection against isolated maternal fever",
     "version": "2024", "source": "SIG-ACOG-CPU-IAI-2024", "concept": "chorioamnionitis",
     "body": {"fever_alone": "39.0 C or more", "fever_with_one_more": "38.0-38.9 C",
              "plus_one_of": ["maternal white count over 15,000", "fetal heart rate baseline over 160",
                              "purulent fluid from the cervical os"],
              "isolated_fever": "38.0-38.9 C without another finding"}},
    {"rule_id": "SIG-GDM", "module": "births", "title": "Gestational diabetes, A1 against A2", "version": "2018",
     "source": "SIG-ACOG-PB190-2018", "concept": "gdm",
     "body": {"A1GDM": "managed with nutrition and exercise", "A2GDM": "needs medication (insulin, metformin or glyburide)",
              "one_hour_screen_at_least": 140}},
    {"rule_id": "SIG-ARREST-DILATION", "module": "births", "title": "Arrest of dilation in the active phase",
     "version": "2024", "source": "SIG-ACOG-CPG8-2024", "concept": "arrest_dilation",
     "body": {"cervix_at_least_cm": 6, "membranes": "ruptured (the window starts at rupture)",
              "no_change_hours_adequate": 4, "no_change_hours_inadequate": 6, "adequate_mvu": 200,
              "inadequate_branch": "6 hours or more of inadequate contractions with oxytocin"}},
    {"rule_id": "SIG-PROLONGED-LABOR", "module": "births", "title": "Prolonged second stage", "version": "2014",
     "source": "SIG-ACOG-OCC1-2014", "concept": "arrest_descent",
     "body": {"second_stage_hours_nullipara": 3, "second_stage_hours_multipara": 2, "plus_hours_with_epidural": 1}},
    {"rule_id": "SIG-LACERATION", "module": "births", "title": "Third- or fourth-degree perineal laceration",
     "version": "2018", "source": "SIG-ACOG-PB198-2018", "concept": "laceration", "body": {"degree_at_least": 3}},
]
BY_RULE = {c["rule_id"]: c for c in CRITERIA}
