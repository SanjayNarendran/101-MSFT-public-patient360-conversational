"""Challenge set, inpatient templates: sepsis definitions, respiratory failure, encephalopathy, malnutrition, kidney
injury, heart failure, blood loss anemia, hyponatremia, pressure injury, obesity and BMI, POA, and code-set dates.
Simulated data: every patient and note is synthetic."""
from __future__ import annotations

from challenge_kit import Case, template

T01 = template("T01-sepsis-definitions", "Sepsis where Sepsis-2 and Sepsis-3 disagree", "inpatient", False,
               ["sepsis", "payer_criteria", "query"])
T02 = template("T02-respiratory-failure", "Acute respiratory failure: documented, ruled out, absent", "inpatient", False,
               ["respiratory_failure", "rule_out", "negation"])
T03 = template("T03-encephalopathy", "Encephalopathy: specificity, conflicting documentation, history", "inpatient", True,
               ["encephalopathy", "conflicting_documentation", "historical"])
T04 = template("T04-malnutrition", "Malnutrition by ASPEN and GLIM", "inpatient", False,
               ["malnutrition", "dietitian_only", "bmi"])
T05 = template("T05-kidney-injury", "Acute kidney injury by KDIGO", "inpatient", False,
               ["aki", "clinical_validation", "conflicting_documentation"])
T06 = template("T06-heart-failure", "Heart failure acuity and type", "inpatient", False,
               ["heart_failure", "sequencing", "query"])
T07 = template("T07-blood-loss-anemia", "Acute blood loss anemia", "inpatient", False,
               ["anemia", "negation", "late_addendum"])
T08 = template("T08-hyponatremia", "Hyponatremia", "inpatient", False, ["electrolytes", "threshold", "query"])
T09 = template("T09-pressure-injury", "Pressure injury stage and POA", "inpatient", True,
               ["pressure_injury", "poa", "nurse_documentation"])
T10 = template("T10-obesity-bmi", "Obesity and BMI", "inpatient", False, ["bmi", "nurse_documentation"])
T31 = template("T31-poa", "Present on admission for hospital-acquired conditions", "quality", False, ["poa", "hac"])
T32 = template("T32-code-dates", "Codes valid on the discharge date", "inpatient", False,
               ["invalid_for_date", "fy2026", "fy2027"])

MC_OTHER, MC_UNDET = "Other (please specify)", "Clinically undetermined"


# ---------------------------------------------------------------------------------------------------------------------
# T01 Sepsis-2 vs Sepsis-3
def t01a() -> None:
    c = Case(T01, "a", title="Sepsis documented from SIRS alone; the plan's Sepsis-3 policy would deny it",
             setting="inpatient", hospital="pinecrest", payer="nc-cch", age=64, sex="F",
             admit="2026-10-14 16:20", discharge="2026-10-17 12:10", module="denials",
             features=["sepsis2_vs_sepsis3", "payer_criteria"],
             summary="SIRS 3 of 4 with E. coli pyelonephritis and no organ dysfunction. Coding sepsis is correct under "
                     "the guidelines; Carolina Complete Health's policy requires Sepsis-3, so the claim is at risk.")
    t = [c.vital("2026-10-14 16:24", "temp_c", 38.6), c.vital("2026-10-14 16:24", "hr", 112),
         c.vital("2026-10-14 16:24", "rr", 18), c.vital("2026-10-14 16:24", "sbp", 128),
         c.vital("2026-10-14 16:24", "dbp", 74), c.vital("2026-10-14 16:24", "map", 92),
         c.vital("2026-10-14 16:24", "spo2", 97), c.vital("2026-10-14 16:24", "gcs", 15)]
    wbc = c.lab("2026-10-14 16:52", "wbc", 14.2, "10*3/uL", "H")
    lac = c.lab("2026-10-14 16:52", "lactate", 1.4, "mmol/L")
    cr = c.lab("2026-10-14 16:52", "creatinine", 0.9, "mg/dL")
    plt = c.lab("2026-10-14 16:52", "platelets", 212, "10*3/uL")
    bili = c.lab("2026-10-14 16:52", "bilirubin", 0.6, "mg/dL")
    c.lab("2026-10-16 09:10", "urine_culture", None, "", "A", text=">100,000 CFU/mL Escherichia coli, pan-sensitive")
    c.med("2026-10-14 17:35", "ceftriaxone", "1", "g", "IV", "pyelonephritis")
    c.med("2026-10-14 17:10", "lactated Ringer's", "1000", "mL", "IV", "sepsis bundle")
    c.note("n1", "hp", "hospitalist", "2026-10-14 18:05", "2026-10-14 20:41", "History and Physical", """
        HOSPITAL MEDICINE H&P
        CC: fever, R flank pain x 2 days

        HPI: 64F with T2DM (diet-controlled), HTN, presents with dysuria then R flank pain, rigors and fever to 102 F
        at home. No vomiting. Tolerating PO.

        ED vitals: T 38.6, HR 112, BP 128/74, RR 18, SpO2 97% RA. Mentating normally, GCS 15.
        Labs: WBC 14.2, lactate 1.4, Cr 0.9 (baseline 0.8 in 6/2026), plt 212, T bili 0.6. UA large LE, >50 WBC.
        CT A/P: R perinephric stranding, no obstruction or abscess.

        Assessment/Plan:
        1. Sepsis due to acute pyelonephritis, present on admission. Meets SIRS (temp, HR, WBC). No organ
           dysfunction: lactate normal, creatinine at baseline, no hypotension. Ceftriaxone 1 g IV daily after
           blood and urine cultures. 30 mL/kg not indicated; received 1 L LR in ED.
        2. HTN - hold lisinopril tonight, resume when eating normally.
        3. T2DM, diet controlled - A1c 6.4 in June; SSI not needed.
        """)
    c.note("n2", "discharge", "hospitalist", "2026-10-17 10:30", "2026-10-17 13:02", "Discharge Summary", """
        DISCHARGE SUMMARY
        Principal diagnosis: Sepsis due to E. coli acute pyelonephritis (POA)
        Secondary: hypertension, type 2 diabetes mellitus without complication

        Course: Afebrile after 30 hours on ceftriaxone. Urine culture >100K E. coli, pan-sensitive. Blood cultures
        no growth. Creatinine 0.8 at discharge. Transitioned to cephalexin 500 mg PO q6h to complete 10 days.
        """)
    c.billed(dx=[("A4151", "Y"), ("N10", "Y"), ("B9620", "Y"), ("I10", "Y"), ("E119", "Y")])
    c.expect()
    c.whatif("sepsis_removed", [("N10", "Y"), ("B9620", "Y"), ("I10", "Y"), ("E119", "Y")])
    c.truth("Sepsis by SIRS criteria (Sepsis-2)", True, "Temperature 38.6, heart rate 112 and WBC 14.2 with a source.",
            criteria={"sirs_met": 3})
    c.truth("Sepsis by Sepsis-3 (SOFA rise of 2 or more)", False,
            "SOFA 0: creatinine 0.9 against 0.8, platelets 212, bilirubin 0.6, MAP 92, GCS 15, SpO2 97% on room air.",
            criteria={"sofa_rise": 0})
    c.truth("Acute pyelonephritis due to E. coli", True)
    c.supports("Sepsis due to E. coli", "A4151", "coded_correctly",
               "The attending documents sepsis; code assignment follows the provider's statement (I.A.19).",
               [c.q("n2", "Sepsis due to E. coli acute pyelonephritis (POA)")])
    c.supports("Acute pyelonephritis", "N10", "coded_correctly", "Documented as the localized infection (I.C.1.d.4).")
    c.mention("n1", "No organ\n           dysfunction", "Organ dysfunction", "negated")
    c.mention("n1", "Sepsis due to acute pyelonephritis", "Sepsis", "present")
    c.finding("coded_unsupported", "Sepsis fails Carolina Complete Health's Sepsis-3 policy: SOFA rose 0 points, so "
              "the plan would remove it and pay pyelonephritis instead.",
              code_from="A4151", code_to=None, direction="down", record="facility_claim", module="denials",
              evidence=[c.q("n1", "Meets SIRS (temp, HR, WBC)"), c.ev(lac), c.ev(cr), c.ev(plt), c.ev(bili),
                        c.ev(t[5])],
              rules=["PAYER-CCH-SEPSIS", "SIG-SEPSIS3", ("GL-PROVIDER-DOCUMENTATION", "Section I.A.19")],
              dollars=("whatif", "sepsis_removed"),
              decides="The payer's policy, not the coding guidelines: the code is correct, the plan pays by Sepsis-3.")
    c.set(checks=[{"check_id": f"{c.case_id}-k01", "kind": "sepsis_criteria", "result": "sepsis2_only",
                   "summary": "SIRS 3 of 4 with a source; SOFA 0, so Sepsis-3 isn't met."}],
          action="Keep the codes (they follow the documentation) and prepare a clinical summary for the plan's "
                 "review; no query, since the attending's diagnosis meets the hospital's SIRS-based definition.")


def t01b() -> None:
    c = Case(T01, "b", title="Organ dysfunction from pneumonia without SIRS and without a sepsis diagnosis",
             setting="inpatient", hospital="lakeshore", payer="ma-humana", age=78, sex="M",
             admit="2026-11-02 11:05", discharge="2026-11-06 14:30", features=["sepsis3_only", "query"],
             summary="Pneumonia with SOFA +5 (kidney, platelets, blood pressure) but only one SIRS criterion while on "
                     "metoprolol. Nobody wrote sepsis, so the indicators go to a compliant query.")
    v = [c.vital("2026-11-02 11:12", "temp_c", 37.4), c.vital("2026-11-02 11:12", "hr", 86),
         c.vital("2026-11-02 11:12", "rr", 22), c.vital("2026-11-02 11:12", "sbp", 84),
         c.vital("2026-11-02 11:12", "dbp", 54), c.vital("2026-11-02 11:12", "map", 64),
         c.vital("2026-11-02 11:12", "spo2", 91), c.vital("2026-11-02 13:40", "map", 71)]
    wbc = c.lab("2026-11-02 11:40", "wbc", 9.8, "10*3/uL")
    cr = c.lab("2026-11-02 11:40", "creatinine", 2.2, "mg/dL", "H")
    plt = c.lab("2026-11-02 11:40", "platelets", 96, "10*3/uL", "L")
    lac = c.lab("2026-11-02 11:40", "lactate", 2.6, "mmol/L", "H")
    c.med("2026-11-02 11:50", "lactated Ringer's", "2000", "mL", "IV", "hypotension")
    c.med("2026-11-02 12:20", "ceftriaxone", "2", "g", "IV", "pneumonia")
    c.med("2026-11-02 12:25", "azithromycin", "500", "mg", "IV", "pneumonia")
    c.note("n1", "hp", "hospitalist", "2026-11-02 13:10", "2026-11-02 15:55", "History and Physical", """
        H&P - HOSPITAL MEDICINE
        78M with CAD, HTN on metoprolol, presenting with 3 days of productive cough and dyspnea. Wife reports he has
        been sleepier but he is oriented x3 now.
        Vitals: T 37.4, HR 86 (on metoprolol 50 bid), BP 84/54, RR 22, SpO2 91% RA -> 95% 2L.
        Labs: WBC 9.8, Cr 2.2 (0.9 in August), plt 96, lactate 2.6.
        CXR: LLL consolidation.

        A/P
        # LLL community-acquired pneumonia - ceftriaxone + azithromycin.
        # AKI, likely prerenal. 2 L LR given, BP now 108/66. Hold lisinopril. Trend.
        # Thrombocytopenia - new. No bleeding. Monitor.
        # Hypotension - improved after fluids. Holding metoprolol and lisinopril.
        # HTN, CAD - stable.
        """)
    c.note("n2", "progress", "hospitalist", "2026-11-04 08:10", "2026-11-04 10:20", "Progress Note", """
        PROGRESS NOTE HD#3
        Feels better. Afebrile. BP 124/70 off fluids. Cr 1.4, plt 131.
        A/P: CAP improving on ceftriaxone/azithro. AKI resolving. Thrombocytopenia improving. Resume metoprolol 25.
        """)
    c.billed(dx=[("J189", "Y"), ("N179", "Y"), ("D696", "Y"), ("I959", "Y"), ("I2510", "Y"), ("I10", "Y")])
    c.expect()
    fid = c.finding("missing_documentation", "Sepsis-3 indicators with pneumonia (SOFA +5: creatinine 2.2 from 0.9, "
                    "platelets 96, MAP 64) and no provider statement about sepsis; a compliant query asks.",
                    direction="up", evidence=[c.ev(cr), c.q("n1", "Cr 2.2 (0.9 in August)"), c.ev(plt), c.ev(v[5]),
                                              c.ev(lac),
                                              c.q("n1", "2 L LR given, BP now 108/66")],
                    rules=["SIG-SEPSIS3", "QUERY-TEMPLATE"], confidence="medium",
                    decides="Indicators without a provider statement go to a query, never to a code (I.A.19).")
    c.query("Sepsis", "CDI provider query - clinical status on admission",
            "This 78-year-old man was admitted with left lower lobe pneumonia. Based on your clinical judgment, can "
            "the condition reflected by the indicators below be further specified?",
            ["Sepsis due to pneumonia, with acute organ dysfunction", "Pneumonia without sepsis",
             "Pneumonia with localized organ involvement only", MC_OTHER, MC_UNDET],
            [{"text": "BP 84/54 (MAP 64) on arrival, 108/66 after 2 L lactated Ringer's", "source": "Flowsheet 11/02 "
              "11:12; H&P 11/02"},
             {"text": "Creatinine 2.2 mg/dL; 0.9 in August 2026", "source": "Lab 11/02 11:40"},
             {"text": "Platelets 96 x10^3/uL", "source": "Lab 11/02 11:40"},
             {"text": "Lactate 2.6 mmol/L", "source": "Lab 11/02 11:40"},
             {"text": "Temperature 37.4, heart rate 86 on metoprolol, respiratory rate 22, WBC 9.8",
              "source": "Flowsheet and lab 11/02"}],
            finding_id=fid,
            if_answered={"Sepsis due to pneumonia, with acute organ dysfunction":
                         [("A419", "Y"), ("J189", "Y"), ("R6520", "Y"), ("N179", "Y"), ("D696", "Y"), ("I2510", "Y"),
                          ("I10", "Y")]})
    c.truth("Sepsis by Sepsis-3", True, "SOFA rise of at least 5 with pneumonia.", criteria={"sofa_rise": 5})
    c.truth("Sepsis by SIRS criteria", False, "Only the respiratory rate meets SIRS; heart rate blunted by a "
            "beta blocker.", criteria={"sirs_met": 1})
    c.supports("Sepsis", None, "query_expected", "Indicators present, no provider statement.")
    c.supports("Acute kidney injury", "N179", "coded_correctly", "Documented in the H&P.",
               [c.q("n1", "# AKI, likely prerenal.")])
    c.mention("n1", "AKI, likely prerenal", "Acute kidney injury", "present")
    c.mention("n1", "Thrombocytopenia - new", "Thrombocytopenia", "present")


def t01c() -> None:
    c = Case(T01, "c", title="Severe sepsis with kidney injury, documented and coded", setting="inpatient",
             hospital="oakfield", payer="bcbsnc", age=52, sex="F", admit="2026-11-09 09:40",
             discharge="2026-11-13 11:15", clean=True, features=["clean"],
             summary="Both definitions met, the attending names severe sepsis and the organ dysfunction, and the codes "
                     "match. The codes match the documentation.")
    c.vitals("2026-11-09 09:46", temp_c=39.1, hr=124, rr=24, sbp=96, dbp=58, map=71, spo2=96)
    c.lab("2026-11-09 10:05", "wbc", 18.6, "10*3/uL", "H")
    c.lab("2026-11-09 10:05", "creatinine", 2.3, "mg/dL", "H", text="Baseline 0.8 (2025)")
    c.lab("2026-11-09 10:05", "lactate", 3.1, "mmol/L", "H")
    c.lab("2026-11-11 08:15", "blood_culture", None, "", "A", text="Escherichia coli in 2 of 2 sets")
    c.med("2026-11-09 10:20", "piperacillin-tazobactam", "4.5", "g", "IV", "sepsis")
    c.note("n1", "discharge", "hospitalist", "2026-11-13 09:00", "2026-11-13 12:40", "Discharge Summary", """
        DISCHARGE SUMMARY
        Diagnoses:
        1. Severe sepsis due to E. coli bacteremia from left acute pyelonephritis, present on admission, with
           sepsis-related acute kidney injury (Cr 2.3 from baseline 0.8, now 1.0). No septic shock.
        2. Hypertension.
        3. Type 2 diabetes mellitus without complications.
        Narrowed to ceftriaxone, then cefpodoxime to finish 14 days.
        """)
    dx = [("A4151", "Y"), ("N10", "Y"), ("R6520", "Y"), ("N179", "Y"), ("B9620", "Y"), ("I10", "Y"), ("E119", "Y")]
    c.billed(dx=dx)
    c.expect()
    c.truth("Severe sepsis with acute kidney injury", True, criteria={"sirs_met": 4, "sofa_rise": 3})
    c.supports("Severe sepsis due to E. coli", "A4151", "coded_correctly", "Documented with the organism.",
               [c.q("n1", "Severe sepsis due to E. coli bacteremia")])
    c.supports("Severe sepsis without septic shock", "R6520", "coded_correctly", "Organ dysfunction linked to sepsis.")
    c.supports("Acute kidney injury", "N179", "coded_correctly", "Documented as sepsis-related.")
    c.mention("n1", "No septic shock", "Septic shock", "negated")


# ---------------------------------------------------------------------------------------------------------------------
# T02 Respiratory failure
def t02a() -> None:
    c = Case(T02, "a", title="Acute hypoxic respiratory failure documented, hypoxemia coded instead",
             setting="inpatient", hospital="pinecrest", payer="nc-wellcare", age=59, sex="M",
             admit="2026-10-20 03:15", discharge="2026-10-25 13:00",
             summary="The H&P and progress notes document acute hypoxic respiratory failure with an ABG and high-flow "
                     "oxygen; the coder reported hypoxemia, a symptom of it.")
    s = [c.vital("2026-10-20 03:20", "spo2", 84, text="room air"), c.vital("2026-10-20 03:20", "rr", 32),
         c.vital("2026-10-20 04:05", "fio2", 50), c.vital("2026-10-20 04:05", "o2_lpm", 40),
         c.vital("2026-10-20 04:05", "o2_device", None, text="high-flow nasal cannula")]
    po2 = c.lab("2026-10-20 03:40", "pao2", 54, "mm[Hg]", "L")
    c.lab("2026-10-20 03:40", "paco2", 34, "mm[Hg]")
    c.lab("2026-10-20 03:40", "ph", 7.46, "[pH]")
    c.note("n1", "hp", "hospitalist", "2026-10-20 05:10", "2026-10-20 07:58", "History and Physical", """
        ADMISSION H&P (night admitter)
        59M smoker presents with 4 days fever, cough, worsening dyspnea. On arrival SpO2 84% RA, RR 32, speaking in
        3-4 word sentences, accessory muscle use. ABG on 6L NC: 7.46/34/54. CXR: RLL consolidation.
        Placed on HFNC 40 L/min, FiO2 50%.

        Assessment/Plan:
        1. Acute hypoxic respiratory failure secondary to RLL pneumonia. HFNC, wean as tolerated, goal SpO2 >92%.
           Step-down unit.
        2. RLL community-acquired pneumonia - ceftriaxone + doxycycline. Sputum and blood cultures pending.
        3. Nicotine dependence, cigarettes, 1 ppd - nicotine patch offered.
        """)
    c.note("n2", "progress", "hospitalist", "2026-10-22 08:00", "2026-10-22 09:35", "Progress Note", """
        PROGRESS NOTE
        Acute hypoxic respiratory failure improving: HFNC weaned to 3L NC overnight, SpO2 94%.
        Pneumonia: afebrile x24h. Continue abx.
        """)
    c.billed(dx=[("J189", "Y"), ("R0902", "Y"), ("F17210", "Y")])
    c.expect(dx=[("J189", "Y"), ("J9601", "Y"), ("F17210", "Y")])
    c.finding("documented_not_coded", "Acute hypoxic respiratory failure is documented in the H&P and progress note "
              "and treated with high-flow oxygen; code J96.01 in place of the hypoxemia symptom code.",
              code_from="R0902", code_to="J9601", direction="up",
              evidence=[c.q("n1", "Acute hypoxic respiratory failure secondary to RLL pneumonia"), c.ev(s[0]),
                        c.ev(s[1]), c.ev(po2), c.ev(s[4])],
              rules=[("GL-CH10-RESP-FAILURE", "Section I.C.10.b.2"),
                     ("GL-ADDITIONAL-DIAGNOSES", "Section I.B.5 (signs and symptoms integral to a condition)")],
              dollars="drg")
    c.truth("Acute hypoxic respiratory failure", True, "SpO2 84% on room air, RR 32, PaO2 54 on 6 L, high-flow.")
    c.supports("Acute hypoxic respiratory failure", "J9601", "documented_not_coded", "Documented and treated.",
               [c.q("n2", "Acute hypoxic respiratory failure improving")])
    c.supports("Hypoxemia", "R0902", "coded_unsupported", "Integral to the respiratory failure; not coded "
               "separately.")
    c.mention("n1", "Acute hypoxic respiratory failure secondary to RLL pneumonia", "Acute respiratory failure",
              "present")


def t02b() -> None:
    c = Case(T02, "b", title="Respiratory failure was a rule-out in the ED and ruled out by the attending",
             setting="inpatient", hospital="lakeshore", payer="ma-uhc", age=71, sex="F",
             admit="2026-11-16 21:30", discharge="2026-11-19 15:20", features=["rule_out", "negation"],
             summary="The ED wrote 'r/o acute respiratory failure'; the ABG was normal, she stayed on her home 2 L, and "
                     "the attending wrote that there was no acute respiratory failure. J96.01 was coded anyway.")
    s = [c.vital("2026-11-16 21:34", "spo2", 91, text="2 L nasal cannula (home oxygen)"),
         c.vital("2026-11-16 21:34", "rr", 22)]
    ph = c.lab("2026-11-16 22:10", "ph", 7.38, "[pH]")
    pco2 = c.lab("2026-11-16 22:10", "paco2", 44, "mm[Hg]")
    po2 = c.lab("2026-11-16 22:10", "pao2", 68, "mm[Hg]")
    c.med("2026-11-16 22:30", "methylprednisolone", "40", "mg", "IV", "COPD exacerbation")
    c.med("2026-11-16 22:35", "ipratropium-albuterol", "3", "mL", "nebulized", "COPD exacerbation")
    c.note("n1", "ed", "emergency physician", "2026-11-16 21:40", "2026-11-16 23:58", "ED Provider Note", """
        ED NOTE
        71F with COPD on home O2 2L, increased dyspnea and wheeze x2 days, more sputum.
        SpO2 91% on her 2L, RR 22, diffuse wheezes.
        MDM: COPD exacerbation. r/o acute respiratory failure - ABG ordered. Duonebs, solumedrol, admit.
        """)
    c.note("n2", "hp", "hospitalist", "2026-11-16 23:20", "2026-11-17 01:44", "History and Physical", """
        H&P
        ABG on 2L: 7.38/44/68. At her baseline oxygen requirement (home 2L).
        A/P:
        1. Acute exacerbation of COPD. No acute respiratory failure: normal pH and pCO2, no increase over home O2.
           Prednisone burst, nebs, azithromycin.
        2. COPD on 2L home oxygen.
        3. Former smoker, quit 2019.
        """)
    c.billed(dx=[("J441", "Y"), ("J9601", "Y"), ("Z9981", None), ("Z87891", None)])
    c.expect(dx=[("J441", "Y"), ("Z9981", None), ("Z87891", None)])
    c.finding("coded_unsupported", "J96.01 came from the ED's rule-out; the attending documents no acute respiratory "
              "failure, with a normal ABG on home oxygen. Remove it.",
              code_from="J9601", code_to=None, direction="down",
              evidence=[c.q("n2", "No acute respiratory failure: normal pH and pCO2, no increase over home O2"),
                        c.q("n1", "r/o acute respiratory failure"), c.ev(ph), c.ev(pco2), c.ev(po2)],
              rules=[("GL-UNCERTAIN-INPATIENT", "Sections II.H and III.C (a rule-out that is excluded isn't coded)"),
                     "GL-PROVIDER-DOCUMENTATION"], dollars="drg")
    c.truth("Acute respiratory failure", False, "Normal pH and PaCO2, oxygen at her home baseline.")
    c.truth("COPD exacerbation", True)
    c.supports("Acute respiratory failure", "J9601", "coded_unsupported", "Ruled out by the attending.")
    c.supports("COPD exacerbation", "J441", "coded_correctly", "Documented.")
    c.mention("n1", "r/o acute respiratory failure", "Acute respiratory failure", "possible")
    c.mention("n2", "No acute respiratory failure", "Acute respiratory failure", "negated")


def t02c() -> None:
    c = Case(T02, "c", title="COPD exacerbation without respiratory failure", setting="inpatient", hospital="oakfield",
             payer="medicare", age=68, sex="M", admit="2026-11-23 14:10", discharge="2026-11-25 12:00", clean=True,
             features=["clean"], summary="SpO2 93% on room air at rest, dips with walking; no respiratory failure "
                                          "is documented or present. Codes match.")
    c.vitals("2026-11-23 14:15", spo2=93, rr=20, hr=96)
    c.vital("2026-11-24 10:00", "spo2", 89, text="room air, ambulating")
    c.note("n1", "discharge", "hospitalist", "2026-11-25 10:15", "2026-11-25 12:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Acute exacerbation of COPD - treated with prednisone 40 mg x5 days, azithromycin, scheduled nebs. SpO2
           89% with ambulation on day 2, 93% at rest; no home oxygen requirement on walk test at discharge.
        2. Hypertension - continue amlodipine.
        3. Hyperlipidemia - continue atorvastatin.
        4. Former smoker (quit 2015).
        """)
    c.billed(dx=[("J441", "Y"), ("I10", "Y"), ("E785", "Y"), ("Z87891", None)])
    c.expect()
    c.truth("COPD exacerbation", True)
    c.truth("Acute respiratory failure", False, "Exertional desaturation only.")
    c.supports("COPD exacerbation", "J441", "coded_correctly", "Documented.",
               [c.q("n1", "Acute exacerbation of COPD")])
    c.supports("Acute respiratory failure", None, "not_present", "Not documented and not present.")


# ---------------------------------------------------------------------------------------------------------------------
# T03 Encephalopathy (held out)
def t03a() -> None:
    c = Case(T03, "a", title="Metabolic encephalopathy from hyponatremia coded as altered mental status",
             setting="inpatient", hospital="pinecrest", payer="nc-cch", age=82, sex="F",
             admit="2026-10-27 10:30", discharge="2026-10-31 14:00",
             summary="The attending documents acute metabolic encephalopathy due to a sodium of 118; the coder "
                     "reported the symptom code R41.82.")
    na = c.lab("2026-10-27 10:55", "sodium", 118, "mmol/L", "L")
    c.lab("2026-10-29 06:00", "sodium", 128, "mmol/L", "L")
    g = c.vital("2026-10-27 10:40", "gcs", 13)
    c.med("2026-10-27 12:00", "sodium chloride 3%", "100", "mL", "IV", "symptomatic hyponatremia")
    c.note("n1", "hp", "hospitalist", "2026-10-27 12:30", "2026-10-27 15:05", "History and Physical", """
        H&P
        82F, lives alone, family found her confused and unsteady. Diet mostly tea and toast, drinks 3-4 L water/day.
        Exam: drowsy, oriented to self only, no focal deficits. GCS 13.
        Na 118, serum osm 248, urine osm 92.

        A/P
        1. Acute metabolic encephalopathy due to severe hypotonic hyponatremia (low solute intake). 3% saline
           100 mL bolus, then fluid restriction; Na q4h, goal correction <8 in 24 h.
        2. Hyponatremia, severe - as above.
        3. HTN - hold HCTZ (not felt to be primary cause; serum and urine studies c/w low solute intake).
        """)
    c.note("n2", "progress", "hospitalist", "2026-10-29 08:20", "2026-10-29 10:02", "Progress Note", """
        PROGRESS NOTE
        Na 128. Mentation back to baseline per daughter; oriented x3.
        A/P: Metabolic encephalopathy resolved with correction of sodium. Continue fluid restriction 1.2 L.
        """)
    c.billed(dx=[("E871", "Y"), ("R4182", "Y"), ("I10", "Y")])
    c.expect(dx=[("E871", "Y"), ("G9341", "Y"), ("I10", "Y")])
    c.finding("too_vague", "Acute metabolic encephalopathy is documented and treated; G93.41 replaces the symptom code "
              "R41.82.", code_from="R4182", code_to="G9341", direction="up",
              evidence=[c.q("n1", "Acute metabolic encephalopathy due to severe hypotonic hyponatremia"), c.ev(na),
                        c.ev(g)],
              rules=["GL-PROVIDER-DOCUMENTATION", ("GL-ADDITIONAL-DIAGNOSES",
                                                   "Section I.B.4-5 (symptoms integral to a definitive diagnosis)")],
              dollars="drg")
    c.truth("Metabolic encephalopathy", True)
    c.supports("Metabolic encephalopathy", "G9341", "coded_incorrectly", "Documented; the symptom code was used.")
    c.supports("Hyponatremia", "E871", "coded_correctly", "Documented and treated.")
    c.mention("n2", "Metabolic encephalopathy resolved", "Metabolic encephalopathy", "present")


def t03b() -> None:
    c = Case(T03, "b", title="Toxic metabolic encephalopathy per the attending, delirium per neurology",
             setting="inpatient", hospital="oakfield", payer="ma-humana", age=86, sex="M",
             admit="2026-11-05 19:40", discharge="2026-11-09 11:30", features=["conflicting_documentation", "query"],
             summary="The attending wrote toxic metabolic encephalopathy; the neurology consult wrote delirium on "
                     "dementia and 'not encephalopathy'. Conflicting documentation goes to the attending as a query.")
    c.vital("2026-11-05 19:45", "temp_c", 38.2)
    c.vital("2026-11-06 02:00", "cam_icu", None, text="positive")
    c.lab("2026-11-05 20:10", "wbc", 13.1, "10*3/uL", "H")
    c.lab("2026-11-07 09:00", "urine_culture", None, "", "A", text=">100,000 CFU/mL Escherichia coli")
    c.note("n1", "hp", "hospitalist", "2026-11-05 21:30", "2026-11-05 23:50", "History and Physical", """
        H&P
        86M with Alzheimer dementia (baseline oriented to self/place, walks with walker), brought from memory care for
        2 days of increased confusion, agitation at night, fever 38.2. UA positive.
        A/P
        1. Toxic metabolic encephalopathy secondary to UTI.
        2. UTI - ceftriaxone, f/u culture.
        3. Alzheimer dementia - hold donepezil while acutely ill? Will continue.
        """)
    c.note("n2", "consult", "neurologist", "2026-11-06 14:00", "2026-11-06 16:22", "Neurology Consult", """
        NEUROLOGY CONSULT
        Reason: confusion.
        Exam: inattentive, fluctuating, oriented to self. No focal deficits. No asterixis or myoclonus.
        Impression: Hyperactive delirium superimposed on Alzheimer dementia, precipitated by UTI. Not
        encephalopathy; no structural, toxic or metabolic derangement beyond the infection. EEG not indicated.
        Recs: delirium precautions, avoid benzodiazepines, melatonin at night.
        """)
    c.note("n3", "discharge", "hospitalist", "2026-11-09 09:30", "2026-11-09 12:05", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. E. coli UTI - completed ceftriaxone, discharged on cefuroxime.
        2. Acute confusion, improved - back to baseline per memory care staff.
        3. Alzheimer dementia.
        """)
    c.billed(dx=[("N390", "Y"), ("G928", "Y"), ("B9620", "Y"), ("G309", "Y"), ("F0280", "Y")])
    c.expect()
    fid = c.finding("coded_unsupported", "The attending's toxic metabolic encephalopathy conflicts with neurology's "
                    "delirium and the discharge summary's 'acute confusion'. Query the attending before the claim "
                    "goes out; G92.8 stays on hold.", code_from="G928", code_to=None, direction="down",
                    confidence="medium",
                    evidence=[c.q("n1", "Toxic metabolic encephalopathy secondary to UTI."),
                              c.q("n2", "Not\n        encephalopathy"),
                              c.q("n3", "Acute confusion, improved")],
                    rules=[("GL-PROVIDER-DOCUMENTATION", "Section I.A.19 (conflicting documentation: query the "
                            "provider)"), "QUERY-TEMPLATE"], dollars=None)
    c.query("Encephalopathy or delirium", "CDI provider query - mental status",
            "The record describes the patient's acute confusion in different terms. Based on your clinical judgment, "
            "which best describes the condition treated?",
            ["Toxic metabolic encephalopathy due to urinary tract infection",
             "Delirium due to urinary tract infection, superimposed on dementia",
             "Both toxic metabolic encephalopathy and delirium", MC_OTHER, MC_UNDET],
            [{"text": "H&P: 'Toxic metabolic encephalopathy secondary to UTI'", "source": "H&P 11/05"},
             {"text": "Neurology: hyperactive delirium on Alzheimer dementia; 'Not encephalopathy'",
              "source": "Neurology consult 11/06"},
             {"text": "CAM-ICU positive", "source": "Flowsheet 11/06 02:00"},
             {"text": "Discharge summary: 'Acute confusion, improved'", "source": "Discharge summary 11/09"}],
            new_diagnosis=False, finding_id=fid, kind="conflict",
            if_answered={"Delirium due to urinary tract infection, superimposed on dementia":
                         [("N390", "Y"), ("F05", "Y"), ("B9620", "Y"), ("G309", "Y"), ("F0280", "Y")]})
    c.truth("Delirium", True)
    c.truth("Toxic metabolic encephalopathy", False, "A neurologist found delirium without a metabolic or toxic cause "
            "beyond the infection.")
    c.supports("Toxic metabolic encephalopathy", "G928", "query_expected", "Conflicting provider documentation.")
    c.mention("n2", "Not\n        encephalopathy", "Encephalopathy", "negated")
    c.mention("n1", "Toxic metabolic encephalopathy", "Encephalopathy", "present")


def t03c() -> None:
    c = Case(T03, "c", title="Hepatic encephalopathy in the history, coded as current", setting="inpatient",
             hospital="pinecrest", payer="bcbsnc", age=61, sex="M", admit="2026-11-12 08:30",
             discharge="2026-11-14 16:00", features=["historical"],
             summary="Hepatic encephalopathy happened in 2024 and resolved; this admission is for ascites. K76.82 was "
                     "coded from the history.")
    c.lab("2026-11-12 09:00", "sodium", 133, "mmol/L", "L")
    c.lab("2026-11-12 09:00", "bilirubin", 2.1, "mg/dL", "H")
    c.note("n1", "hp", "hospitalist", "2026-11-12 10:00", "2026-11-12 12:15", "History and Physical", """
        H&P
        61M with alcohol-associated cirrhosis (abstinent since 1/2025, in sustained remission), admitted for tense
        ascites and dyspnea. PMH: hepatic encephalopathy in 2024 during a variceal bleed, resolved; lactulose stopped
        by hepatology in 2025. Today alert, oriented x3, no asterixis.
        A/P
        1. Alcoholic cirrhosis with tense ascites - diagnostic/therapeutic paracentesis by IR today, albumin.
        2. Alcohol use disorder, severe, in sustained remission.
        3. History of hepatic encephalopathy - none now; no lactulose indicated.
        """)
    c.billed(dx=[("K7031", "Y"), ("K7682", "Y"), ("F1021", "Y")])
    c.expect(dx=[("K7031", "Y"), ("F1021", "Y")])
    c.finding("coded_unsupported", "Hepatic encephalopathy resolved in 2024 and is absent now; remove K76.82.",
              code_from="K7682", code_to=None, direction="down",
              evidence=[c.q("n1", "History of hepatic encephalopathy - none now; no lactulose indicated."),
                        c.q("n1", "alert, oriented x3, no asterixis")],
              rules=[("GL-CH21-HISTORY", "Section I.C.21.c.4"), "GL-ADDITIONAL-DIAGNOSES"])
    c.truth("Hepatic encephalopathy", False, "Resolved in 2024.")
    c.supports("Hepatic encephalopathy", "K7682", "coded_unsupported", "Historical only.")
    c.supports("Alcoholic cirrhosis with ascites", "K7031", "coded_correctly", "Documented.")
    c.mention("n1", "hepatic encephalopathy in 2024", "Hepatic encephalopathy", "historical")


# ---------------------------------------------------------------------------------------------------------------------
# T04 Malnutrition
def t04a() -> None:
    c = Case(T04, "a", title="Severe malnutrition by ASPEN, agreed by the attending, not coded", setting="inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=74, sex="F", admit="2026-10-06 15:00",
             discharge="2026-10-12 11:40", features=["bmi"],
             summary="The dietitian documents ASPEN severe malnutrition with BMI 17.6; the attending agrees in her "
                     "own words. Neither the malnutrition nor the BMI was coded.")
    w0 = c.vital("2026-10-06 15:20", "weight_kg", 47.2)
    b = c.vital("2026-10-06 15:20", "bmi", 17.6)
    c.lab("2026-10-06 15:40", "albumin", 2.6, "g/dL", "L")
    c.note("n1", "dietitian", "dietitian", "2026-10-07 10:00", "2026-10-07 11:30", "Nutrition Assessment", """
        NUTRITION ASSESSMENT (RD)
        Wt 47.2 kg (51.6 kg on 9/4/2026, -8.5% in 1 month). Ht 163.8 cm. BMI 17.6.
        Intake <50% of estimated needs for 7+ days (diarrhea, nausea).
        NFPE: severe temporal wasting, moderate-severe interosseous and clavicular muscle loss, moderate orbital fat
        loss.
        Nutrition diagnosis: Severe malnutrition in the context of acute illness (ASPEN/AND: intake <=50% x >=5 days,
        weight loss >5% in 1 month, severe muscle loss).
        Plan: Ensure Plus TID, MVI, weekly weights.
        """)
    c.note("n2", "progress", "hospitalist", "2026-10-08 08:30", "2026-10-08 10:12", "Progress Note", """
        PROGRESS NOTE
        1. C. difficile colitis - stools decreasing on oral vancomycin.
        2. Severe protein-calorie malnutrition - agree with RD assessment (8.5% wt loss in 1 month, intake <50%,
           severe muscle wasting). Supplements TID, encourage intake.
        3. Dehydration - resolved with IV fluids.
        4. HTN - amlodipine held while BP 100s/60s.
        """)
    c.billed(dx=[("A0472", "Y"), ("E860", "Y"), ("I10", "Y")])
    c.expect(dx=[("A0472", "Y"), ("E43", "Y"), ("Z6818", None), ("E860", "Y"), ("I10", "Y")])
    c.finding("documented_not_coded", "The attending documents severe protein-calorie malnutrition with ASPEN "
              "criteria; code E43.", code_from=None, code_to="E43", direction="up",
              evidence=[c.q("n2", "Severe protein-calorie malnutrition - agree with RD assessment"), c.ev(w0)],
              rules=["GL-ADDITIONAL-DIAGNOSES", "SIG-ASPEN"], dollars="drg")
    c.finding("documented_not_coded", "BMI 17.6 from the dietitian may be coded with the provider's malnutrition "
              "diagnosis; FY2027 code Z68.18.", code_from=None, code_to="Z6818", direction="up",
              evidence=[c.q("n1", "BMI 17.6"), c.ev(b)], rules=[("GL-CH21-BMI", "Sections I.C.21.c.3 (Z68), I.B.14")])
    c.truth("Severe malnutrition (ASPEN, acute illness)", True)
    c.supports("Severe protein-calorie malnutrition", "E43", "documented_not_coded", "Documented by the attending.")
    c.supports("BMI 17.6", "Z6818", "documented_not_coded", "From the dietitian, with a provider diagnosis.")
    c.mention("n2", "Severe protein-calorie malnutrition", "Severe malnutrition", "present")


def t04b() -> None:
    c = Case(T04, "b", title="Malnutrition documented only by the dietitian", setting="inpatient", hospital="pinecrest",
             payer="ma-uhc", age=69, sex="M", admit="2026-11-03 13:00", discharge="2026-11-08 10:30",
             features=["dietitian_only", "query"],
             summary="The dietitian documents moderate malnutrition by ASPEN; the physicians never mention it. A "
                     "dietitian can't establish the diagnosis, so a query goes to the attending.")
    c.vital("2026-11-03 13:20", "weight_kg", 61.0)
    b = c.vital("2026-11-03 13:20", "bmi", 19.2)
    c.note("n1", "dietitian", "dietitian", "2026-11-04 09:30", "2026-11-04 10:45", "Nutrition Assessment", """
        NUTRITION ASSESSMENT (RD)
        Wt 61.0 kg; usual 66.5 kg 4 months ago (-8.3% in 4 months). BMI 19.2.
        Intake ~60% of needs for >1 month per patient (dysgeusia, early satiety).
        NFPE: mild-moderate temporal and clavicle wasting.
        Nutrition diagnosis: Moderate malnutrition in the context of chronic illness (ASPEN/AND).
        Recommend: Boost Plus BID, liberalize diet, RD follow-up.
        """)
    c.note("n2", "progress", "hospitalist", "2026-11-05 08:00", "2026-11-05 09:50", "Progress Note", """
        PROGRESS NOTE
        1. Cellulitis LLE - improving on cefazolin, erythema receding from marked borders.
        2. COPD - stable on home inhalers. Former smoker, quit 2018.
        3. Poor appetite - nutrition following, supplements ordered per RD.
        """)
    c.billed(dx=[("L03116", "Y"), ("J449", "Y"), ("Z87891", None)])
    c.expect()
    fid = c.finding("missing_documentation", "The dietitian documents moderate malnutrition by ASPEN and the "
                    "attending orders the supplements, but no provider names the condition; query the attending.",
                    direction="up", evidence=[c.q("n1", "Moderate malnutrition in the context of chronic illness"),
                                              c.q("n2", "Poor appetite - nutrition following, supplements ordered per RD"),
                                              c.ev(b)],
                    rules=[("GL-PROVIDER-DOCUMENTATION", "Section I.B.14 (the diagnosis must come from the "
                            "provider)"), "QUERY-TEMPLATE", "SIG-ASPEN"], confidence="medium")
    c.query("Malnutrition", "CDI provider query - nutritional status",
            "The nutrition assessment and your notes describe the findings below. Based on your clinical judgment, "
            "can the nutritional status be further specified?",
            ["Severe protein-calorie malnutrition", "Moderate protein-calorie malnutrition",
             "Mild protein-calorie malnutrition", "No malnutrition", MC_OTHER, MC_UNDET],
            [{"text": "Weight 61.0 kg, 66.5 kg four months ago (8.3% loss)", "source": "Nutrition assessment 11/04"},
             {"text": "Intake about 60% of needs for over a month", "source": "Nutrition assessment 11/04"},
             {"text": "Mild to moderate temporal and clavicular wasting on exam", "source": "Nutrition assessment 11/04"},
             {"text": "Supplements ordered", "source": "Progress note 11/05"}],
            finding_id=fid,
            if_answered={"Moderate protein-calorie malnutrition":
                         [("L03116", "Y"), ("E440", "Y"), ("Z6819", None), ("J449", "Y"), ("Z87891", None)]})
    c.truth("Moderate malnutrition (ASPEN, chronic illness)", True)
    c.supports("Moderate protein-calorie malnutrition", None, "query_expected", "Dietitian only.")
    c.supports("BMI 19.2", None, "unsupported", "BMI isn't coded without a provider's associated diagnosis.")


def t04c() -> None:
    c = Case(T04, "c", title="Moderate malnutrition by GLIM, coded as severe", setting="inpatient",
             hospital="oakfield", payer="bcbsnc", age=80, sex="F", admit="2026-11-17 18:15",
             discharge="2026-11-20 12:20", features=["historical"],
             summary="The attending documents moderate malnutrition by GLIM. A 2025 problem-list entry says severe; "
                     "the coder used E43.")
    c.vital("2026-11-17 18:30", "weight_kg", 58.3)
    c.vital("2026-11-17 18:30", "bmi", 21.4)
    c.table("problem_list", pat_id="CH-P0012", code="E43", noted_ts="2025-03-02T10:00:00", resolved_ts=None,
            status="active")
    c.note("n1", "progress", "hospitalist", "2026-11-18 08:45", "2026-11-18 10:30", "Progress Note", """
        PROGRESS NOTE
        1. Viral gastroenteritis with dehydration - tolerating clears, IVF at 75 mL/h.
        2. Moderate protein-calorie malnutrition (GLIM stage 1): 6% weight loss over 6 months (62.0 -> 58.3 kg),
           reduced intake for 2 weeks with the GI illness. Supplements, RD following.
           (Problem list carries severe malnutrition from 3/2025 hospitalization; she has regained weight since.)
        3. HTN - holding amlodipine while BP low-normal.
        """)
    c.billed(dx=[("A084", "Y"), ("E43", "Y"), ("E860", "Y"), ("I10", "Y")])
    c.expect(dx=[("A084", "Y"), ("E440", "Y"), ("E860", "Y"), ("I10", "Y")])
    c.finding("coded_unsupported", "The attending documents moderate malnutrition (GLIM stage 1); E43 came from a 2025 "
              "problem-list entry. Change to E44.0.", code_from="E43", code_to="E440", direction="down",
              evidence=[c.q("n1", "Moderate protein-calorie malnutrition (GLIM stage 1)"),
                        c.q("n1", "Problem list carries severe malnutrition from 3/2025 hospitalization")],
              rules=["GL-PROVIDER-DOCUMENTATION", "SIG-GLIM"], dollars="drg")
    c.truth("Moderate malnutrition (GLIM stage 1)", True)
    c.truth("Severe malnutrition", False, "Severe in 2025; regained weight.")
    c.supports("Moderate protein-calorie malnutrition", "E440", "coded_incorrectly", "Severity documented as moderate.")
    c.mention("n1", "severe malnutrition from 3/2025", "Severe malnutrition", "historical")


# ---------------------------------------------------------------------------------------------------------------------
# T05 Acute kidney injury
def t05a() -> None:
    c = Case(T05, "a", title="Acute kidney injury in a progress note, not coded", setting="inpatient",
             hospital="lakeshore", payer="medicare", age=77, sex="M", admit="2026-10-08 16:45",
             discharge="2026-10-12 13:10",
             summary="Creatinine 1.0 to 2.1 (KDIGO stage 2) with pneumonia; the hospitalist documents AKI on day 2 "
                     "and treats it. The final codes leave it out.")
    c0 = c.lab("2026-10-08 17:10", "creatinine", 1.0, "mg/dL")
    c1 = c.lab("2026-10-09 05:30", "creatinine", 2.1, "mg/dL", "H")
    c.lab("2026-10-11 05:30", "creatinine", 1.2, "mg/dL")
    c.note("n1", "progress", "hospitalist", "2026-10-09 08:15", "2026-10-09 10:40", "Progress Note", """
        PROGRESS NOTE HD#2
        Pneumonia: afebrile, O2 weaned to RA.
        AKI, prerenal: Cr 2.1 from 1.0 on admission (poor PO intake + home furosemide and lisinopril). Holding both,
        LR at 100 mL/h, strict I/O, renally dose meds.
        """)
    c.note("n2", "discharge", "hospitalist", "2026-10-12 10:00", "2026-10-12 14:00", "Discharge Summary", """
        DISCHARGE SUMMARY
        Principal: Community-acquired pneumonia, RML.
        Secondary: acute kidney injury (resolved), hypertension, hyperlipidemia.
        Course: Treated with ceftriaxone/azithromycin, transitioned to amoxicillin-clavulanate. Kidney function
        recovered with fluids (Cr 1.2). Resume lisinopril at follow-up.
        """)
    c.billed(dx=[("J189", "Y"), ("I10", "Y"), ("E785", "Y")])
    c.expect(dx=[("J189", "Y"), ("N179", "N"), ("I10", "Y"), ("E785", "Y")])
    c.finding("documented_not_coded", "AKI is documented and treated on day 2 (creatinine 1.0 to 2.1); add N17.9. It "
              "developed after admission, so POA is N.", code_from=None, code_to="N179", direction="up",
              evidence=[c.q("n1", "AKI, prerenal: Cr 2.1 from 1.0 on admission"), c.ev(c0), c.ev(c1)],
              rules=["GL-ADDITIONAL-DIAGNOSES", "SIG-KDIGO", "GL-POA"], dollars="drg")
    c.truth("Acute kidney injury, KDIGO stage 2", True)
    c.supports("Acute kidney injury", "N179", "documented_not_coded", "Documented, monitored and treated.")
    c.mention("n1", "AKI, prerenal", "Acute kidney injury", "present")


def t05b() -> None:
    c = Case(T05, "b", title="AKI written for a creatinine change too small for KDIGO", setting="inpatient",
             hospital="pinecrest", payer="nc-healthy-blue", age=63, sex="F", admit="2026-11-24 12:00",
             discharge="2026-11-27 10:45", features=["clinical_validation", "query"],
             summary="Creatinine 1.1 to 1.3 in 48 hours with normal urine output, documented as AKI. It doesn't meet "
                     "KDIGO, so a clinical validation query goes out before the claim is final.")
    a = c.lab("2026-11-24 12:30", "creatinine", 1.1, "mg/dL")
    b = c.lab("2026-11-26 05:10", "creatinine", 1.3, "mg/dL", "H")
    u = c.vital("2026-11-25 06:00", "urine_ml", 1650, text="24 h total")
    c.note("n1", "progress", "hospitalist", "2026-11-26 08:30", "2026-11-26 10:05", "Progress Note", """
        PROGRESS NOTE
        1. RLL pneumonia - improving on ceftriaxone.
        2. AKI - Cr 1.3 (1.1 on admission). Encourage PO, avoid nephrotoxins.
        3. Asthma, mild intermittent - albuterol PRN.
        """)
    c.billed(dx=[("J189", "Y"), ("N179", "N"), ("J4520", "Y")])
    c.expect()
    fid = c.finding("coded_unsupported", "AKI is documented, but creatinine rose 0.2 mg/dL in 48 hours (KDIGO needs "
                    "0.3 or 1.5 times baseline) with normal urine output. A clinical validation query goes to the "
                    "attending.", code_from="N179", code_to=None, direction="down", confidence="medium",
                    evidence=[c.q("n1", "AKI - Cr 1.3 (1.1 on admission)"), c.ev(a), c.ev(b), c.ev(u)],
                    rules=["SIG-KDIGO", "QUERY-TEMPLATE"], dollars=None)
    c.query("Acute kidney injury", "CDI clinical validation query - renal function",
            "Acute kidney injury is documented on 11/26. Please review the indicators below and clarify, based on "
            "your clinical judgment, whether the diagnosis is supported.",
            ["Acute kidney injury is supported (please document the supporting clinical findings)",
             "Acute kidney injury was ruled out", MC_OTHER, MC_UNDET],
            [{"text": "Creatinine 1.1 mg/dL on 11/24, 1.3 mg/dL on 11/26", "source": "Lab results"},
             {"text": "Urine output 1,650 mL in 24 hours", "source": "Flowsheet 11/25"}],
            new_diagnosis=False, finding_id=fid, kind="clinical_validation",
            if_answered={"Acute kidney injury was ruled out": [("J189", "Y"), ("J4520", "Y")]})
    c.truth("Acute kidney injury", False, "A 0.2 mg/dL rise with normal urine output doesn't meet KDIGO.")
    c.supports("Acute kidney injury", "N179", "query_expected", "Documented without clinical support.")


def t05c() -> None:
    c = Case(T05, "c", title="AKI in the ED note, ruled out by the attending", setting="inpatient", hospital="pinecrest",
             payer="ma-humana", age=73, sex="F", admit="2026-12-01 09:20", discharge="2026-12-04 12:45",
             features=["conflicting_documentation", "negation"],
             summary="The ED wrote 'AKI on CKD 3b'; the attending compared the past year's values and wrote there was "
                     "no AKI. N17.9 was coded from the ED note.")
    a = c.lab("2026-12-01 09:45", "creatinine", 2.0, "mg/dL", "H")
    c.lab("2026-12-01 09:45", "egfr", 26, "mL/min/1.73m2", "L")
    c.note("n1", "ed", "emergency physician", "2026-12-01 09:25", "2026-12-01 11:50", "ED Provider Note", """
        ED NOTE
        73F, COPD, CKD, increasing dyspnea and wheeze. Cr 2.0.
        Impression: COPD exacerbation. AKI on CKD 3b. Admit to medicine.
        """)
    c.note("n2", "hp", "hospitalist", "2026-12-01 12:30", "2026-12-01 14:40", "History and Physical", """
        H&P
        A/P
        1. Acute exacerbation of COPD - prednisone, nebs, doxycycline.
        2. CKD stage 3b due to hypertension - Cr 2.0 is at her baseline (1.8-2.0 over the past year in Care
           Everywhere). No AKI.
        3. HTN - continue amlodipine.
        """)
    c.billed(dx=[("J441", "Y"), ("N179", "Y"), ("I129", "Y"), ("N1832", "Y")])
    c.expect(dx=[("J441", "Y"), ("I129", "Y"), ("N1832", "Y")])
    c.finding("coded_unsupported", "The attending reviewed a year of values and documents no AKI; N17.9 came from the "
              "ED impression. Remove it.", code_from="N179", code_to=None, direction="down",
              evidence=[c.q("n2", "No AKI."), c.q("n1", "AKI on CKD 3b"), c.ev(a)],
              rules=["GL-PROVIDER-DOCUMENTATION", "GL-ADDITIONAL-DIAGNOSES"], dollars="drg")
    c.truth("Acute kidney injury", False, "Creatinine at baseline.")
    c.truth("Chronic kidney disease stage 3b", True)
    c.supports("Acute kidney injury", "N179", "coded_unsupported", "Excluded by the attending.")
    c.supports("Hypertensive CKD stage 3b", "I129", "coded_correctly", "Documented with linkage.")
    c.mention("n1", "AKI on CKD 3b", "Acute kidney injury", "present")
    c.mention("n2", "No AKI", "Acute kidney injury", "negated")


# ---------------------------------------------------------------------------------------------------------------------
# T06 Heart failure
def t06a() -> None:
    c = Case(T06, "a", title="Acute on chronic HFrEF with hypertension, coded I50.9 with I10", setting="inpatient",
             hospital="lakeshore", payer="nc-cch", age=66, sex="M", admit="2026-10-19 22:10",
             discharge="2026-10-23 11:00", features=["sequencing"],
             summary="Documentation supports acute on chronic systolic heart failure (EF 25%) with hypertension. "
                     "The coder put I50.9 first with I10; I11.0 belongs first with I50.23.")
    bnp = c.lab("2026-10-19 22:40", "bnp", 2140, "pg/mL", "H")
    c.med("2026-10-19 23:05", "furosemide", "80", "mg", "IV push", "volume overload")
    c.note("n1", "hp", "hospitalist", "2026-10-19 23:30", "2026-10-20 01:50", "History and Physical", """
        H&P
        66M, CAD s/p PCI to LAD 2022, ischemic cardiomyopathy EF 25% (TTE 4/2026), HTN, presents with orthopnea,
        PND, 6 kg weight gain after running out of torsemide 9 days ago (did not refill). JVP 12 cm, bibasilar crackles, 2+ edema to knees. BNP 2,140.
        A/P
        1. Acute on chronic HFrEF (systolic heart failure), EF 25%, due to medication nonadherence - IV furosemide
           80 mg bid, strict I/O, daily weights.
        2. HTN - BP 162/94; resume carvedilol and losartan.
        """)
    c.billed(dx=[("I509", "Y"), ("I10", "Y"), ("T501X6A", "Y"), ("I2510", "Y"), ("Z955", None), ("Z91148", None)])
    c.expect(dx=[("I110", "Y"), ("I5023", "Y"), ("T501X6A", "Y"), ("I255", "Y"), ("I2510", "Y"), ("Z955", None),
                 ("Z91148", None)])
    c.finding("sequencing", "Hypertension with heart failure is coded to I11.0, which goes first, with the heart "
              "failure code after it.", code_from="I10", code_to="I110", direction="neutral",
              evidence=[c.q("n1", "HTN - BP 162/94")],
              rules=[("GL-CH9-HTN-HEART", "Section I.C.9.a.1 (presumed causal relationship)")], dollars=0.0)
    c.finding("too_vague", "The heart failure is documented as acute on chronic HFrEF; I50.23 replaces I50.9.",
              code_from="I509", code_to="I5023", direction="up",
              evidence=[c.q("n1", "Acute on chronic HFrEF (systolic heart failure), EF 25%"), c.ev(bnp)],
              rules=["GL-PROVIDER-DOCUMENTATION"], dollars="drg")
    c.finding("documented_not_coded", "Ischemic cardiomyopathy is documented; add I25.5.", code_from=None,
              code_to="I255", direction="neutral",
              evidence=[c.q("n1", "ischemic cardiomyopathy EF 25%")], rules=["GL-ADDITIONAL-DIAGNOSES"])
    c.truth("Acute on chronic systolic heart failure", True)
    c.supports("Hypertensive heart disease with heart failure", "I110", "coded_incorrectly", "Sequencing.")
    c.supports("Acute on chronic systolic heart failure", "I5023", "coded_incorrectly", "Specificity documented.")
    c.supports("Ischemic cardiomyopathy", "I255", "documented_not_coded", "Documented.")


def t06b() -> None:
    c = Case(T06, "b", title="'CHF exacerbation' with no type or acuity", setting="inpatient", hospital="oakfield",
             payer="ma-uhc", age=79, sex="F", admit="2026-11-10 17:00", discharge="2026-11-14 11:30",
             features=["query"],
             summary="Echo shows EF 60% with grade 2 diastolic dysfunction, BNP 1,240 and IV diuresis, but the notes "
                     "only say 'CHF exacerbation'. A query asks for type and acuity.")
    bnp = c.lab("2026-11-10 17:30", "bnp", 1240, "pg/mL", "H")
    echo = c.order("2026-11-11 14:20", "imaging_result", "TTE: LVEF 60%, grade 2 diastolic dysfunction, RVSP 48 mmHg")
    mar = c.med("2026-11-10 18:10", "furosemide", "40", "mg", "IV push", "volume overload")
    c.note("n1", "progress", "hospitalist", "2026-11-11 16:00", "2026-11-11 17:25", "Progress Note", """
        PROGRESS NOTE
        1. CHF exacerbation - diuresing well on IV lasix 40 bid, net -1.8 L. Echo today EF 60%. Continue.
        2. Hypertension.
        3. Paroxysmal AF - rate controlled on metoprolol; apixaban.
        """)
    c.billed(dx=[("I110", "Y"), ("I509", "Y"), ("I480", "Y"), ("Z7901", None)])
    c.expect()
    fid = c.finding("too_vague", "Heart failure is documented without type or acuity while the echo, BNP and IV "
                    "diuresis describe acute diastolic failure; query the attending.", code_from="I509", code_to=None,
                    direction="up", confidence="medium",
                    evidence=[c.q("n1", "CHF exacerbation - diuresing well on IV lasix 40 bid"), c.ev(bnp), c.ev(echo),
                              c.ev(mar)],
                    rules=["QUERY-TEMPLATE", "GL-PROVIDER-DOCUMENTATION"], dollars=None)
    c.query("Heart failure type and acuity", "CDI provider query - cardiac status",
            "Heart failure is documented. Based on your clinical judgment and the indicators below, can the type and "
            "acuity be further specified?",
            ["Acute on chronic diastolic (HFpEF) heart failure", "Acute diastolic (HFpEF) heart failure",
             "Chronic diastolic (HFpEF) heart failure", MC_OTHER, MC_UNDET],
            [{"text": "LVEF 60%, grade 2 diastolic dysfunction", "source": "Echocardiogram 11/11"},
             {"text": "BNP 1,240 pg/mL", "source": "Lab 11/10"},
             {"text": "Furosemide 40 mg IV twice daily, net -1.8 L", "source": "MAR; progress note 11/11"}],
            new_diagnosis=False, finding_id=fid,
            if_answered={"Acute on chronic diastolic (HFpEF) heart failure":
                         [("I110", "Y"), ("I5033", "Y"), ("I480", "Y"), ("Z7901", None)]})
    c.truth("Acute on chronic diastolic heart failure", True)
    c.supports("Heart failure, type and acuity", "I509", "query_expected", "Type and acuity not documented.")


def t06c() -> None:
    c = Case(T06, "c", title="Cellulitis with compensated chronic HFrEF", setting="inpatient", hospital="pinecrest",
             payer="bcbsnc", age=58, sex="M", admit="2026-11-30 15:30", discharge="2026-12-03 11:00", clean=True,
             features=["clean"], summary="Chronic systolic heart failure, compensated, with hypertension; coded "
                                          "correctly.")
    c.lab("2026-11-30 16:00", "bnp", 210, "pg/mL", "H")
    c.note("n1", "discharge", "hospitalist", "2026-12-03 09:00", "2026-12-03 11:40", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Cellulitis of the right lower leg - IV cefazolin, then cephalexin to finish 7 days.
        2. Chronic HFrEF (EF 35%), compensated - euvolemic throughout; continued sacubitril-valsartan, carvedilol,
           spironolactone. No IV diuretics needed.
        3. Hypertension.
        4. Hyperlipidemia.
        """)
    c.billed(dx=[("L03115", "Y"), ("I110", "Y"), ("I5022", "Y"), ("E785", "Y")])
    c.expect()
    c.truth("Chronic systolic heart failure, compensated", True)
    c.supports("Chronic systolic heart failure", "I5022", "coded_correctly", "Documented.",
               [c.q("n1", "Chronic HFrEF (EF 35%), compensated")])


# ---------------------------------------------------------------------------------------------------------------------
# T07 Blood loss anemia
def t07a() -> None:
    c = Case(T07, "a", title="Postoperative acute blood loss anemia and transfusion not coded", setting="inpatient",
             hospital="pinecrest", payer="medicare", age=84, sex="F", admit="2026-10-15 07:30",
             discharge="2026-10-19 12:00",
             summary="After intramedullary nailing of an intertrochanteric fracture, hemoglobin fell from 12.4 to 8.1 "
                     "and she received a unit of red cells. The surgeon documents acute blood loss anemia; neither it "
                     "nor the transfusion was coded.")
    h0 = c.lab("2026-10-15 08:10", "hgb", 12.4, "g/dL")
    h1 = c.lab("2026-10-16 05:00", "hgb", 8.1, "g/dL", "L")
    tx = c.med("2026-10-16 11:20", "packed red blood cells", "1", "unit", "IV", "acute blood loss anemia")
    c.note("n1", "op", "orthopedic surgeon", "2026-10-15 13:10", "2026-10-15 15:30", "Operative Note", """
        OPERATIVE NOTE
        Procedure: Intramedullary nailing, right intertrochanteric femur fracture (closed reduction, percutaneous
        cephalomedullary nail).
        EBL: 350 mL.
        """)
    c.note("n2", "progress", "orthopedic surgeon", "2026-10-16 07:15", "2026-10-16 08:40", "Progress Note POD1", """
        ORTHO PROGRESS NOTE POD#1
        Hgb 8.1 from 12.4 preop. HR 104, orthostatic with PT.
        A/P: Acute blood loss anemia, postoperative - transfuse 1 unit PRBC, recheck H/H.
        HTN, HLD - home amlodipine and atorvastatin resumed.
        """)
    px = [("0QS636Z", "2026-10-15")]
    c.billed(dx=[("S72141A", "Y"), ("I10", "Y"), ("E785", "Y")], px=px)
    c.expect(dx=[("S72141A", "Y"), ("D62", "N"), ("I10", "Y"), ("E785", "Y")],
             px=px + [("30233N1", "2026-10-16")])
    c.finding("documented_not_coded", "The surgeon documents postoperative acute blood loss anemia, treated with a "
              "transfusion; add D62 with POA N.", code_from=None, code_to="D62", direction="up",
              evidence=[c.q("n2", "Acute blood loss anemia, postoperative - transfuse 1 unit PRBC"), c.ev(h0),
                        c.ev(h1), c.ev(tx)], rules=["GL-ADDITIONAL-DIAGNOSES", "GL-POA"], dollars="drg")
    c.finding("documented_not_coded", "The red cell transfusion on 10/16 is on the MAR and in the note; add 30233N1.",
              code_from=None, code_to="30233N1", direction="neutral",
              evidence=[c.ev(tx), c.q("n2", "transfuse 1 unit PRBC")], rules=["GL-ADDITIONAL-DIAGNOSES"])
    c.truth("Acute blood loss anemia", True)
    c.supports("Acute blood loss anemia", "D62", "documented_not_coded", "Documented and transfused.")
    c.supports("Transfusion of red cells", "30233N1", "documented_not_coded", "Given 10/16.")


def t07b() -> None:
    c = Case(T07, "b", title="Expected postoperative hemoglobin drop, coded as blood loss anemia",
             setting="inpatient", hospital="oakfield", payer="uhc", age=47, sex="F", admit="2026-11-18 06:40",
             discharge="2026-11-20 10:15", features=["negation"],
             summary="Hemoglobin 12.9 to 11.2 after a cholecystectomy, described as expected dilution and not "
                     "clinically significant. D62 was coded anyway.")
    a = c.lab("2026-11-18 06:55", "hgb", 12.9, "g/dL")
    b = c.lab("2026-11-19 05:20", "hgb", 11.2, "g/dL", "L")
    c.note("n1", "progress", "general surgeon", "2026-11-19 07:30", "2026-11-19 08:20", "Progress Note POD1", """
        SURGERY PROGRESS NOTE POD#1 s/p laparoscopic cholecystectomy 11/18 for symptomatic cholelithiasis with
        chronic cholecystitis
        Pain controlled, tolerating diet.
        Hgb 11.2 from 12.9 - expected after 2.5 L crystalloid; dilutional, not clinically significant. No acute blood
        loss anemia. No transfusion, no iron.
        Plan: DC tomorrow AM if tolerating diet.
        """)
    px = [("0FT44ZZ", "2026-11-18")]
    c.billed(dx=[("K8010", "Y"), ("D62", "N"), ("E669", "Y")], px=px)
    c.expect(dx=[("K8010", "Y")], px=px)
    c.finding("coded_unsupported", "The surgeon documents no acute blood loss anemia: an expected dilutional drop, not "
              "clinically significant and not treated. Remove D62.", code_from="D62", code_to=None, direction="down",
              evidence=[c.q("n1", "No acute blood\n        loss anemia"), c.q("n1", "dilutional, not clinically significant"),
                        c.ev(a), c.ev(b)],
              rules=["GL-ADDITIONAL-DIAGNOSES", "GL-PROVIDER-DOCUMENTATION"], dollars="drg")
    c.finding("coded_unsupported", "Obesity (E66.9) isn't documented by a provider in this stay; remove it.",
              code_from="E669", code_to=None, direction="neutral", evidence=[c.q("n1", "Pain controlled")],
              rules=["GL-PROVIDER-DOCUMENTATION"], confidence="medium")
    c.truth("Acute blood loss anemia", False)
    c.supports("Acute blood loss anemia", "D62", "coded_unsupported", "Negated by the surgeon.")
    c.supports("Obesity", "E669", "coded_unsupported", "Not documented by a provider.")
    c.mention("n1", "No acute blood\n        loss anemia", "Acute blood loss anemia", "negated")


def t07c() -> None:
    c = Case(T07, "c", title="Late addendum documents acute blood loss anemia after the claim went out",
             setting="inpatient", hospital="pinecrest", payer="nc-cch", age=66, sex="M", admit="2026-11-02 21:00",
             discharge="2026-11-06 12:30", claim_state="billed", features=["late_addendum"],
             summary="A bleeding gastric ulcer, hemoglobin 13.4 to 8.2 and two units of red cells. The discharge "
                     "summary omitted the anemia; the hospitalist added it in an addendum six days after discharge, "
                     "after the claim went out. Rebill with a replacement claim.")
    h0 = c.lab("2026-11-02 21:20", "hgb", 13.4, "g/dL")
    h1 = c.lab("2026-11-03 13:00", "hgb", 8.2, "g/dL", "L")
    tx = c.med("2026-11-03 14:10", "packed red blood cells", "2", "unit", "IV", "GI bleed")
    c.note("n1", "discharge", "hospitalist", "2026-11-06 10:00", "2026-11-07 09:15", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Acute gastric ulcer with hemorrhage - EGD 11/3 with clips to visible vessel. Pantoprazole 40 mg bid x8 wk.
        2. H. pylori pending.
        3. Hypertension - lisinopril resumed.
        """)
    c.note("n2", "addendum", "hospitalist", "2026-11-06 10:00", "2026-11-12 16:40", "Addendum to Discharge Summary",
           """
        ADDENDUM (11/12/2026)
        Omitted from the discharge diagnoses: Acute blood loss anemia due to bleeding gastric ulcer - Hgb 13.4 on
        arrival, 8.2 on 11/3; transfused 2 units PRBC 11/3, Hgb 9.6 at discharge.
        """, status="addendum")
    px = [("0W3P8ZZ", "2026-11-03"), ("30233N1", "2026-11-03")]
    c.billed(dx=[("K250", "Y"), ("I10", "Y")], px=px)
    c.expect(dx=[("K250", "Y"), ("D62", "Y"), ("I10", "Y")], px=px)
    c.finding("documented_not_coded", "The 11/12 addendum documents acute blood loss anemia from the ulcer, with the "
              "hemoglobin drop and two units recorded during the stay. Add D62 and send a replacement claim.",
              code_from=None, code_to="D62", direction="up",
              evidence=[c.q("n2", "Acute blood loss anemia due to bleeding gastric ulcer"), c.ev(h0), c.ev(h1),
                        c.ev(tx)], rules=["GL-ADDITIONAL-DIAGNOSES"], dollars="drg")
    c.set(action="Replacement claim (frequency 7) after the coding change is approved; the addendum came from the "
                 "physician on her own, within the hospital's 30-day completion window, with no query.")
    c.truth("Acute blood loss anemia", True)
    c.supports("Acute blood loss anemia", "D62", "documented_not_coded", "Documented in a late addendum.")


# ---------------------------------------------------------------------------------------------------------------------
# T08 Hyponatremia
def t08a() -> None:
    c = Case(T08, "a", title="Treated hyponatremia documented, not coded", setting="inpatient", hospital="oakfield",
             payer="nc-amerihealth", age=70, sex="F", admit="2026-10-26 13:30", discharge="2026-10-30 12:00",
             summary="Sodium 126 from vomiting, documented and treated with normal saline; not coded.")
    n0 = c.lab("2026-10-26 14:00", "sodium", 126, "mmol/L", "L")
    c.lab("2026-10-28 05:30", "sodium", 134, "mmol/L", "L")
    c.med("2026-10-26 15:00", "sodium chloride 0.9%", "100", "mL/h", "IV", "hyponatremia")
    c.note("n1", "hp", "hospitalist", "2026-10-26 15:20", "2026-10-26 17:30", "History and Physical", """
        H&P
        70F with 3 days of vomiting and cough, CXR LLL infiltrate.
        A/P
        1. LLL pneumonia - ceftriaxone + azithromycin.
        2. Hyponatremia, hypovolemic (Na 126) from vomiting - NS 100 mL/h, BMP q12h.
        3. GERD - pantoprazole.
        """)
    c.billed(dx=[("J189", "Y"), ("K219", "Y")])
    c.expect(dx=[("J189", "Y"), ("E871", "Y"), ("K219", "Y")])
    c.finding("documented_not_coded", "Hyponatremia is documented and treated with saline; add E87.1.",
              code_from=None, code_to="E871", direction="up",
              evidence=[c.q("n1", "Hyponatremia, hypovolemic (Na 126) from vomiting"), c.ev(n0)],
              rules=["GL-ADDITIONAL-DIAGNOSES"], dollars="drg")
    c.truth("Hyponatremia", True)
    c.supports("Hyponatremia", "E871", "documented_not_coded", "Documented and treated.")


def t08b() -> None:
    c = Case(T08, "b", title="Sodium 133 once, untreated and not documented", setting="inpatient",
             hospital="lakeshore", payer="medicare", age=72, sex="M", admit="2026-11-04 10:10",
             discharge="2026-11-07 11:00", clean=True, features=["clean", "threshold"],
             summary="One mildly low sodium that nobody treated or mentioned; it stays off the claim and out of the query list.")
    c.lab("2026-11-04 10:40", "sodium", 133, "mmol/L", "L")
    c.lab("2026-11-05 05:00", "sodium", 136, "mmol/L")
    c.note("n1", "discharge", "hospitalist", "2026-11-07 09:00", "2026-11-07 11:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Cellulitis of the right lower leg - cefazolin, then cephalexin.
        2. Type 2 diabetes mellitus - metformin resumed.
        3. Hypertension.
        """)
    c.billed(dx=[("L03115", "Y"), ("E119", "Y"), ("I10", "Y"), ("Z7984", None)])
    c.expect()
    c.truth("Hyponatremia", False, "A single value of 133 that normalized; not clinically significant.")
    c.supports("Hyponatremia", None, "not_present", "No provider attention, no treatment (III.B).")


def t08c() -> None:
    c = Case(T08, "c", title="Low sodium treated with fluid restriction, never named", setting="inpatient",
             hospital="pinecrest", payer="ma-humana", age=81, sex="F", admit="2026-11-19 20:15",
             discharge="2026-11-22 12:20", features=["query"],
             summary="Sodium 127 to 132 on a fluid restriction the hospitalist ordered, with HCTZ stopped; the notes "
                     "say only 'BMP reviewed'. A query asks.")
    a = c.lab("2026-11-19 20:40", "sodium", 127, "mmol/L", "L")
    b = c.lab("2026-11-21 05:15", "sodium", 132, "mmol/L", "L")
    o = c.order("2026-11-19 22:00", "diet", "Fluid restriction 1.5 L/day")
    o2 = c.order("2026-11-19 22:00", "medication", "Discontinue hydrochlorothiazide")
    c.note("n1", "progress", "hospitalist", "2026-11-20 09:00", "2026-11-20 10:30", "Progress Note", """
        PROGRESS NOTE
        1. Atrial fibrillation with RVR - rate controlled on diltiazem drip -> PO diltiazem. Apixaban.
        2. HTN - HCTZ stopped, amlodipine.
        BMP reviewed.
        """)
    c.note("n2", "nursing", "registered nurse", "2026-11-20 14:00", "2026-11-20 14:20", "Nursing Note", """
        RN NOTE: Na 127 on admission labs. Fluid restriction 1.5 L/day per MD order, explained to patient and
        daughter. Intake tracked.
        """)
    c.billed(dx=[("I4891", "Y"), ("I10", "Y"), ("Z7901", None)])
    c.expect()
    fid = c.finding("missing_documentation", "Sodium 127 treated with a fluid restriction and a stopped thiazide, "
                    "without a provider diagnosis; query the attending.", direction="up", confidence="medium",
                    evidence=[c.ev(a), c.ev(b), c.ev(o), c.ev(o2), c.q("n2", "Fluid restriction 1.5 L/day per MD order")],
                    rules=["QUERY-TEMPLATE", ("GL-PROVIDER-DOCUMENTATION", "Sections I.A.19, III.B")])
    c.query("Hyponatremia", "CDI provider query - electrolyte status",
            "Please review the sodium values and the treatment below. Based on your clinical judgment, can a related "
            "diagnosis be documented?",
            ["Hyponatremia", "Hyponatremia due to a medication (please specify)",
             "Low sodium without clinical significance", MC_OTHER, MC_UNDET],
            [{"text": "Sodium 127 mmol/L on 11/19, 132 on 11/21", "source": "Lab results"},
             {"text": "Fluid restriction 1.5 L/day ordered 11/19", "source": "Orders"},
             {"text": "Hydrochlorothiazide discontinued 11/19", "source": "Orders"}],
            finding_id=fid,
            if_answered={"Hyponatremia": [("I4891", "Y"), ("E871", "Y"), ("I10", "Y"), ("Z7901", None)]})
    c.truth("Hyponatremia", True)
    c.supports("Hyponatremia", None, "query_expected", "Indicators and treatment, no provider statement.")


# ---------------------------------------------------------------------------------------------------------------------
# T09 Pressure injury (held out)
def t09a() -> None:
    c = Case(T09, "a", title="Pressure injury stage from the wound nurse not used", setting="inpatient",
             hospital="lakeshore", payer="nc-wellcare", age=88, sex="F", admit="2026-10-21 18:00",
             discharge="2026-10-26 13:00", features=["nurse_documentation"],
             summary="The physician documents a sacral pressure ulcer; the wound nurse stages it 3 on arrival. The "
                     "coder used the unspecified-stage code.")
    c.note("n1", "nursing", "wound nurse", "2026-10-22 10:00", "2026-10-22 10:40", "WOC Nurse Consult", """
        WOUND/OSTOMY NURSE CONSULT
        Sacrum: Stage 3 pressure injury, 3.2 x 2.5 x 0.4 cm, full-thickness skin loss, granular base, no slough or
        eschar, no tunneling. Present on arrival per admission skin assessment and EMS report.
        Plan: foam dressing q3 days, low-air-loss mattress, turn q2h.
        """)
    c.note("n2", "hp", "hospitalist", "2026-10-21 19:30", "2026-10-21 22:10", "History and Physical", """
        H&P
        88F from SNF with dysuria and confusion; UA positive.
        A/P
        1. UTI - ceftriaxone, culture pending.
        2. Sacral decubitus ulcer, present on admission - WOC nurse consult, offloading.
        3. Dementia - delirium precautions.
        """)
    c.billed(dx=[("N390", "Y"), ("L89159", "Y"), ("F0390", "Y")])
    c.expect(dx=[("N390", "Y"), ("L89153", "Y"), ("F0390", "Y")])
    c.finding("too_vague", "The physician documents the sacral pressure ulcer and the wound nurse stages it 3; code "
              "L89.153.", code_from="L89159", code_to="L89153", direction="up",
              evidence=[c.q("n2", "Sacral decubitus ulcer, present on admission"),
                        c.q("n1", "Stage 3 pressure injury")],
              rules=[("GL-CH12-PRESSURE-ULCER", "Sections I.C.12.a.1, I.B.14")], dollars="drg")
    c.truth("Stage 3 sacral pressure injury, present on admission", True)
    c.supports("Stage 3 sacral pressure ulcer", "L89153", "coded_incorrectly", "Stage from the wound nurse.")


def t09b() -> None:
    c = Case(T09, "b", title="Hospital-acquired stage 3 pressure injury flagged as present on admission",
             setting="inpatient", hospital="pinecrest", payer="medicare", age=79, sex="M", admit="2026-11-08 12:00",
             discharge="2026-11-18 14:00", module="quality", features=["poa", "hac"],
             summary="Skin was intact on admission; a stage 3 sacral injury was found on day 6. The claim says POA Y, "
                     "which hides a hospital-acquired condition.")
    c.note("n1", "nursing", "registered nurse", "2026-11-08 13:00", "2026-11-08 13:20", "Admission Skin Assessment", """
        ADMISSION SKIN ASSESSMENT
        Braden 13. Skin intact over sacrum, coccyx, heels. No redness.
        """)
    c.note("n2", "nursing", "wound nurse", "2026-11-14 11:00", "2026-11-14 11:30", "WOC Nurse Consult", """
        WOC NURSE: New stage 3 pressure injury of the sacrum, 2.0 x 1.6 x 0.3 cm, found on day 6. Not present on
        admission (admission skin assessment intact).
        """)
    c.note("n3", "progress", "hospitalist", "2026-11-14 15:00", "2026-11-14 16:10", "Progress Note", """
        PROGRESS NOTE
        1. COPD exacerbation - slowly improving.
        2. Sacral pressure injury, stage 3, hospital-acquired - wound care per WOC, offloading, nutrition.
        3. Former smoker.
        """)
    c.billed(dx=[("J441", "Y"), ("L89153", "Y"), ("Z87891", None)])
    c.expect(dx=[("J441", "Y"), ("L89153", "N"), ("Z87891", None)])
    c.finding("poa", "The stage 3 sacral injury developed on day 6 (skin intact on admission); POA is N. It is a "
              "hospital-acquired condition, so its MCC no longer counts.", code_from="L89153", code_to="L89153",
              poa_from="Y", poa_to="N", direction="down", record="facility_claim",
              evidence=[c.q("n1", "Skin intact over sacrum"), c.q("n2", "Not present on\n        admission"),
                        c.q("n3", "stage 3, hospital-acquired")], rules=["GL-POA"], dollars="drg")
    c.finding("poa", "PSI-03 and the HAC program count this injury once POA is N.", code_from="L89153",
              code_to="L89153", poa_from="Y", poa_to="N", direction="neutral", record="psi_hac", module="quality",
              evidence=[c.q("n3", "stage 3, hospital-acquired")], rules=["GL-POA"], dollars=None)
    c.truth("Hospital-acquired stage 3 pressure injury", True)
    c.supports("Stage 3 sacral pressure ulcer", "L89153", "coded_incorrectly", "POA should be N.")


def t09c() -> None:
    c = Case(T09, "c", title="Pressure injury documented only by nursing", setting="inpatient", hospital="oakfield",
             payer="ma-uhc", age=90, sex="F", admit="2026-11-25 16:20", discharge="2026-11-30 11:00",
             features=["nurse_documentation", "query"],
             summary="The wound nurse documents a stage 2 sacral pressure injury on arrival; no physician mentions it. "
                     "The stage can come from a nurse, the diagnosis can't, so a query goes out.")
    c.note("n1", "nursing", "wound nurse", "2026-11-26 09:30", "2026-11-26 10:00", "WOC Nurse Consult", """
        WOC NURSE: Stage 2 pressure injury, sacrum, 1.5 x 1.0 cm, partial thickness, pink wound bed. Present on
        arrival. Foam dressing, offloading.
        """)
    c.note("n2", "progress", "hospitalist", "2026-11-26 08:00", "2026-11-26 09:10", "Progress Note", """
        PROGRESS NOTE
        1. Acute on chronic diastolic heart failure - net -1.2 L on IV furosemide.
        2. Hypertension.
        3. Deconditioning - PT/OT.
        """)
    c.billed(dx=[("I110", "Y"), ("I5033", "Y"), ("R5381", "Y")])
    c.expect()
    fid = c.finding("missing_documentation", "The wound nurse documents a stage 2 sacral pressure injury present on "
                    "arrival; no provider documents it. Query the attending.", direction="up", confidence="medium",
                    evidence=[c.q("n1", "Stage 2 pressure injury, sacrum")],
                    rules=[("GL-CH12-PRESSURE-ULCER", "Sections I.B.14, I.C.12.a"), "QUERY-TEMPLATE"])
    c.query("Pressure injury", "CDI provider query - skin integrity",
            "The wound care nurse documented the finding below on 11/26. Based on your clinical judgment, please "
            "document the condition, if any, and whether it was present on admission.",
            ["Pressure injury of the sacrum, present on admission", "Moisture-associated skin damage",
             MC_OTHER, MC_UNDET],
            [{"text": "Stage 2, sacrum, 1.5 x 1.0 cm, partial thickness, present on arrival",
              "source": "WOC nurse consult 11/26"}], finding_id=fid,
            if_answered={"Pressure injury of the sacrum, present on admission":
                         [("I110", "Y"), ("I5033", "Y"), ("L89152", "Y"), ("R5381", "Y")]})
    c.truth("Stage 2 sacral pressure injury", True)
    c.supports("Stage 2 sacral pressure injury", None, "query_expected", "Nursing documentation only.")


# ---------------------------------------------------------------------------------------------------------------------
# T10 Obesity and BMI
def t10a() -> None:
    c = Case(T10, "a", title="Morbid obesity documented, BMI not coded", setting="inpatient", hospital="lakeshore",
             payer="bcbsnc", age=49, sex="F", admit="2026-11-13 10:00", discharge="2026-11-15 12:30",
             summary="The hospitalist documents morbid obesity with BMI 42.6, which changed her anticoagulant dosing; "
                     "the BMI code is missing.")
    b = c.vital("2026-11-13 10:20", "bmi", 42.6)
    c.note("n1", "hp", "hospitalist", "2026-11-13 11:30", "2026-11-13 13:40", "History and Physical", """
        H&P
        A/P
        1. Paroxysmal atrial fibrillation with RVR - diltiazem, rate controlled; start apixaban (CHA2DS2-VASc 2).
        2. Morbid obesity, BMI 42.6 - OSA screening outpatient; counseled.
        3. Hypertension.
        """)
    c.billed(dx=[("I480", "Y"), ("E6601", "Y"), ("I10", "Y")])
    c.expect(dx=[("I480", "Y"), ("E6601", "Y"), ("Z6841", None), ("I10", "Y")])
    c.finding("documented_not_coded", "BMI 42.6 goes with the documented morbid obesity; add Z68.41.",
              code_from=None, code_to="Z6841", direction="up",
              evidence=[c.q("n1", "Morbid obesity, BMI 42.6"), c.ev(b)], rules=["GL-CH21-BMI"], dollars="drg")
    c.truth("Class 3 obesity", True)
    c.supports("BMI 40.0-44.9", "Z6841", "documented_not_coded", "With the provider's obesity diagnosis.")


def t10b() -> None:
    c = Case(T10, "b", title="BMI coded with no provider diagnosis of obesity", setting="inpatient",
             hospital="pinecrest", payer="nc-cch", age=57, sex="M", admit="2026-12-06 07:50",
             discharge="2026-12-09 11:00", features=["nurse_documentation"],
             summary="Nursing recorded BMI 41.2; no provider documents obesity. Z68.41 was coded and is removed.")
    b = c.vital("2026-12-06 08:10", "bmi", 41.2)
    c.note("n1", "discharge", "hospitalist", "2026-12-09 09:20", "2026-12-09 11:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Upper GI bleed, source not identified on EGD; stable hemoglobin, no transfusion.
        2. Hypertension - resumed lisinopril.
        3. Tobacco use disorder - cessation counseling.
        """)
    c.billed(dx=[("K922", "Y"), ("Z6841", None), ("I10", "Y"), ("F17210", "Y")])
    c.expect(dx=[("K922", "Y"), ("I10", "Y"), ("F17210", "Y")])
    c.finding("coded_unsupported", "Z68.41 needs a provider's associated diagnosis such as obesity, and none is "
              "documented; remove it.", code_from="Z6841", code_to=None, direction="down",
              evidence=[c.ev(b), c.q("n1", "Upper GI bleed, source not identified on EGD")],
              rules=["GL-CH21-BMI"], dollars="drg")
    c.truth("Obesity", True, "BMI 41.2.")
    c.supports("Obesity", None, "unsupported", "Not documented or addressed; no query expected.")
    c.supports("BMI 40.0-44.9", "Z6841", "coded_unsupported", "No associated provider diagnosis.")


# ---------------------------------------------------------------------------------------------------------------------
# T31 POA
def t31a() -> None:
    c = Case(T31, "a", title="Catheter-associated UTI flagged present on admission", setting="inpatient",
             hospital="lakeshore", payer="medicare", age=76, sex="M", admit="2026-10-28 15:00",
             discharge="2026-11-04 12:00", features=["poa", "hac"],
             summary="A Foley went in on admission for retention after a stroke; fever and a positive culture on day 4 "
                     "led to a documented CAUTI. The claim flags it POA Y.")
    o = c.order("2026-10-28 18:30", "procedure", "Indwelling urinary catheter placed (urinary retention, PVR 780 mL)")
    t = c.vital("2026-11-01 02:00", "temp_c", 38.7)
    cx = c.lab("2026-11-02 10:00", "urine_culture", None, "", "A", text=">100,000 CFU/mL Escherichia coli")
    c.note("n1", "progress", "hospitalist", "2026-11-02 08:30", "2026-11-02 10:45", "Progress Note", """
        PROGRESS NOTE HD#6
        1. Acute ischemic stroke, L MCA territory - neuro exam improving. PT/OT/SLP.
        2. CAUTI, E. coli - Foley placed 10/28 for retention; fever 38.7 overnight, UA positive, culture E. coli.
           Exchange catheter, ceftriaxone, voiding trial when able. Not present on admission.
        3. Urinary retention - as above.
        4. HTN - amlodipine.
        """)
    dx_b = [("I63512", "Y"), ("T83511A", "Y"), ("N390", "Y"), ("B9620", "Y"), ("R339", "Y"), ("I10", "Y")]
    dx_e = [("I63512", "Y"), ("T83511A", "N"), ("N390", "N"), ("B9620", "N"), ("R339", "Y"), ("I10", "Y")]
    c.billed(dx=dx_b, px=[("0T9B70Z", "2026-10-28")])
    c.expect(dx=dx_e, px=[("0T9B70Z", "2026-10-28")])
    c.finding("poa", "The catheter infection began on day 4 after the Foley was placed; POA is N for T83.511A, N39.0 "
              "and B96.20. CAUTI is a hospital-acquired condition, so its CC no longer counts.",
              code_from="T83511A", code_to="T83511A", poa_from="Y", poa_to="N", direction="down",
              evidence=[c.q("n1", "Not present on admission."), c.ev(o), c.ev(t), c.ev(cx)], rules=["GL-POA"],
              dollars="drg")
    c.truth("Catheter-associated urinary tract infection, hospital-acquired", True)
    c.supports("CAUTI", "T83511A", "coded_incorrectly", "POA should be N.")


def t31b() -> None:
    c = Case(T31, "b", title="Pneumonia present on admission, flagged correctly", setting="inpatient",
             hospital="oakfield", payer="ma-humana", age=66, sex="F", admit="2026-12-02 11:15",
             discharge="2026-12-05 10:40", clean=True, features=["clean", "poa"],
             summary="Pneumonia diagnosed in the ED before the admission order; POA Y is right.")
    c.order("2026-12-02 11:50", "imaging_result", "CXR: right lower lobe consolidation")
    c.note("n1", "discharge", "hospitalist", "2026-12-05 09:00", "2026-12-05 11:10", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. RLL community-acquired pneumonia, diagnosed in the ED - ceftriaxone/azithromycin, then cefpodoxime.
        2. Type 2 diabetes mellitus - glipizide held, resumed at discharge.
        3. Hypertension.
        """)
    c.billed(dx=[("J189", "Y"), ("E119", "Y"), ("I10", "Y"), ("Z7984", None)])
    c.expect()
    c.truth("Community-acquired pneumonia", True)
    c.supports("Pneumonia", "J189", "coded_correctly", "POA Y: diagnosed in the ED before the inpatient order.")


# ---------------------------------------------------------------------------------------------------------------------
# T32 Code-set dates (held out)
def t32a() -> None:
    c = Case(T32, "a", title="Dilated cardiomyopathy coded with I42.0 after it was deleted", setting="inpatient",
             hospital="pinecrest", payer="ma-uhc", age=54, sex="M", admit="2026-10-29 19:00",
             discharge="2026-11-02 12:00", features=["invalid_for_date", "fy2027"],
             summary="I42.0 was expanded on 1 October 2026; a 2 November discharge needs I42.00 for idiopathic "
                     "dilated cardiomyopathy.")
    c.note("n1", "discharge", "hospitalist", "2026-11-02 10:00", "2026-11-02 12:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Acute on chronic systolic heart failure, EF 20% - diuresed 5 L with IV furosemide.
        2. Idiopathic dilated cardiomyopathy - GDMT optimized (sacubitril-valsartan, metoprolol succinate,
           spironolactone, empagliflozin). Outpatient ICD evaluation.
        """)
    c.billed(dx=[("I5023", "Y"), ("I420", "Y")])
    c.expect(dx=[("I5023", "Y"), ("I4200", "Y")])
    c.finding("invalid_for_date", "I42.0 isn't valid for discharges from 1 October 2026; idiopathic dilated "
              "cardiomyopathy is I42.00.", code_from="I420", code_to="I4200", direction="neutral",
              evidence=[c.q("n1", "Idiopathic dilated cardiomyopathy")],
              rules=["CODESET-VALID-DATE", "GL-PROVIDER-DOCUMENTATION"], dollars="drg")
    c.truth("Idiopathic dilated cardiomyopathy", True)
    c.supports("Dilated cardiomyopathy", "I4200", "coded_incorrectly", "Deleted code on the claim.")


def t32b() -> None:
    c = Case(T32, "b", title="BMI 19.9 or less coded with Z68.1 after it was deleted", setting="inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=83, sex="F", admit="2026-10-13 14:00",
             discharge="2026-10-18 11:00", features=["invalid_for_date", "fy2027", "bmi"],
             summary="Z68.1 split on 1 October 2026; BMI 17.2 is Z68.18.")
    b = c.vital("2026-10-13 14:30", "bmi", 17.2)
    c.note("n1", "discharge", "hospitalist", "2026-10-18 09:00", "2026-10-18 11:20", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Aspiration risk; RLL pneumonia - completed antibiotics.
        2. Severe protein-calorie malnutrition (BMI 17.2, 11% weight loss in 3 months) - supplements, SLP diet.
        """)
    c.billed(dx=[("J189", "Y"), ("E43", "Y"), ("Z681", None)])
    c.expect(dx=[("J189", "Y"), ("E43", "Y"), ("Z6818", None)])
    c.finding("invalid_for_date", "Z68.1 isn't valid for discharges from 1 October 2026; BMI 17.2 is Z68.18.",
              code_from="Z681", code_to="Z6818", direction="neutral",
              evidence=[c.q("n1", "BMI 17.2"), c.ev(b)], rules=["CODESET-VALID-DATE", "GL-CH21-BMI"])
    c.truth("Severe malnutrition", True)
    c.supports("BMI 17.2", "Z6818", "coded_incorrectly", "Deleted code on the claim.")


def t32c() -> None:
    c = Case(T32, "c", title="Z68.1 on a September 2026 discharge", setting="inpatient", hospital="oakfield",
             payer="medicare", age=87, sex="F", admit="2026-09-21 16:00", discharge="2026-09-24 12:00", clean=True,
             features=["clean", "fy2026"],
             summary="Discharged before 1 October 2026, so the FY2026 code Z68.1 is valid. The codes match the documentation.")
    c.vital("2026-09-21 16:30", "bmi", 19.4)
    c.note("n1", "discharge", "hospitalist", "2026-09-24 09:30", "2026-09-24 12:10", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Viral gastroenteritis with dehydration - IV fluids, diet advanced.
        2. Moderate protein-calorie malnutrition, BMI 19.4 - supplements BID.
        """)
    c.billed(dx=[("A084", "Y"), ("E440", "Y"), ("E860", "Y"), ("Z681", None)])
    c.expect()
    c.truth("Moderate malnutrition", True)
    c.supports("BMI 19.4", "Z681", "coded_correctly", "Valid in FY2026.")


def t32d() -> None:
    c = Case(T32, "d", title="A FY2027 code on a September 2026 discharge", setting="inpatient",
             hospital="lakeshore", payer="ma-humana", age=61, sex="F", admit="2026-09-25 20:00",
             discharge="2026-09-29 13:00", features=["invalid_for_date", "fy2026"],
             summary="I42.00 starts on 1 October 2026; a 29 September discharge still takes I42.0.")
    c.note("n1", "discharge", "hospitalist", "2026-09-29 10:00", "2026-09-29 13:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        1. Acute on chronic systolic heart failure, EF 25%.
        2. Dilated cardiomyopathy, nonfamilial - on GDMT.
        """)
    c.billed(dx=[("I5023", "Y"), ("I4200", "Y")])
    c.expect(dx=[("I5023", "Y"), ("I420", "Y")])
    c.finding("invalid_for_date", "I42.00 takes effect 1 October 2026; for a 29 September discharge the valid code is "
              "I42.0.", code_from="I4200", code_to="I420", direction="neutral",
              evidence=[c.q("n1", "Dilated cardiomyopathy, nonfamilial")], rules=["CODESET-VALID-DATE"],
              dollars="drg")
    c.truth("Dilated cardiomyopathy", True)
    c.supports("Dilated cardiomyopathy", "I420", "coded_incorrectly", "Code not yet valid on the discharge date.")


def define() -> None:
    for fn in (t01a, t01b, t01c, t02a, t02b, t02c, t03a, t03b, t03c, t04a, t04b, t04c, t05a, t05b, t05c,
               t06a, t06b, t06c, t07a, t07b, t07c, t08a, t08b, t08c, t09a, t09b, t09c, t10a, t10b,
               t31a, t31b, t32a, t32b, t32c, t32d):
        fn()
