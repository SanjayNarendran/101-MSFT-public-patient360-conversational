"""Challenge set, outpatient templates: emergency E/M levels, critical care time, observation vs inpatient, outpatient
procedure edits, outpatient diagnosis rules, clinic transcript vs note, office E/M levels and risk adjustment.
Simulated data: every patient, note and transcript is synthetic."""
from __future__ import annotations

from challenge_kit import Case, template
from org import CLINIC

T18 = template("T18-ed-levels", "Emergency department E/M level by medical decision making", "emergency", False,
               ["em_level", "mdm"])
T19 = template("T19-critical-care-time", "Critical care time in the emergency department", "emergency", True,
               ["critical_care", "time_threshold"])
T20 = template("T20-two-midnight", "Inpatient or observation under the two-midnight rule", "status", False,
               ["status", "two_midnight"])
T21 = template("T21-outpatient-edits", "Outpatient procedure-pair edits", "outpatient", False, ["ncci", "modifier"])
T22 = template("T22-outpatient-diagnosis", "Outpatient diagnosis rules: rule-outs and confirmed results", "outpatient",
               True, ["rule_out", "outpatient_uncertain"])
T23 = template("T23-clinic-transcript", "Clinic: ambient transcript vs the signed note", "profee", False,
               ["transcript_only", "family_history", "query"])
T24 = template("T24-office-em", "Office E/M level by medical decision making", "profee", False, ["em_level", "mdm"])
T25 = template("T25-risk-adjustment", "Risk adjustment specificity and support (compliance view)", "hcc", True,
               ["hcc", "historical", "meat"])

MC_OTHER, MC_UNDET = "Other (please specify)", "Clinically undetermined"


def pro(code: str, dx: list[str], modifiers: list[str] | None = None, units: int = 1, role: str = "") -> dict:
    return {"code": code, "modifiers": modifiers or [], "units": units, "dx": dx, "prov_role": role}


# ---------------------------------------------------------------------------------------------------------------------
# T18 ED levels
def t18a() -> None:
    c = Case(T18, "a", title="Ankle sprain billed at the highest ED level", setting="emergency", hospital="oakfield",
             payer="bcbsnc", age=34, sex="F", admit="2026-11-01 13:10", discharge="2026-11-01 14:45",
             summary="An uncomplicated ankle sprain with one x-ray and over-the-counter medicine is low decision "
                     "making (99283); 99285 was billed.")
    c.note("n1", "ed", "emergency physician", "2026-11-01 13:20", "2026-11-01 15:30", "ED Provider Note", """
        ED PROVIDER NOTE
        CC: R ankle injury. Rolled ankle stepping off a curb 2 h ago, able to bear weight with pain.
        Exam: lateral malleolar swelling, tender over the lateral ligaments, no bony tenderness at posterior
        malleoli, base of 5th MT or navicular. NV intact.
        MDM: Acute uncomplicated injury. Ottawa rules would allow no imaging, x-ray ordered at patient request:
        3 views R ankle, no fracture (radiology read reviewed). Ibuprofen/acetaminophen OTC, ASO brace, RICE,
        crutches PRN, sports medicine follow-up if not improving in 1 week.
        Dx: Right ankle sprain.
        """)
    c.billed(dx=[("S93401A", None)], pro=[pro("99285", ["S93401A"], role="emergency physician")])
    c.expect(pro=[pro("99283", ["S93401A"], role="emergency physician")])
    c.finding("level", "One acute uncomplicated injury, one test ordered and reviewed, and over-the-counter "
              "medicine: low decision making supports 99283, two levels below the 99285 billed.",
              code_from="99285", code_to="99283", direction="down", record="pro_claim",
              evidence=[c.q("n1", "Acute uncomplicated injury."), c.q("n1", "x-ray ordered at patient request"),
                        c.q("n1", "Ibuprofen/acetaminophen OTC")], rules=["EM-MDM-ED"], dollars="pro")
    c.set(em={"problems": "low (acute uncomplicated injury)", "data": "minimal (one test)",
              "risk": "low (over-the-counter drugs)", "mdm": "low", "supported": "99283"})
    c.truth("Right ankle sprain", True)
    c.supports("Ankle sprain", "S93401A", "coded_correctly", "Documented.")


def t18b() -> None:
    c = Case(T18, "b", title="High-risk chest pain billed one level low", setting="emergency", hospital="lakeshore",
             payer="ma-humana", age=67, sex="M", admit="2026-11-12 22:05", discharge="2026-11-13 04:30",
             summary="Chest pain with an independently interpreted ECG, serial troponins, a CT angiogram, outside "
                     "records and a documented decision about admission is high decision making (99285); 99284 was "
                     "billed.")
    c.note("n1", "ed", "emergency physician", "2026-11-12 22:15", "2026-11-13 05:10", "ED Provider Note", """
        ED PROVIDER NOTE
        67M, HTN, HLD, former smoker, 1 h of pressure-like chest pain radiating to the back, now 3/10.
        MDM: Acute chest pain with possible ACS or aortic dissection, a threat to life.
        ECG independently interpreted by me: sinus rhythm 78, no acute ST changes, unchanged from 2024.
        Ordered and reviewed: troponin x2 (6 and 9 ng/L), CBC, BMP, D-dimer; CTA chest - no dissection or PE.
        Reviewed outside cardiology note (Atrium, 3/2026): normal stress echo.
        Discussed admission for observation vs discharge; HEART score 3, shared decision with patient: discharge
        with cardiology follow-up in 72 h, return precautions.
        Dx: Chest pain, other.
        """)
    c.billed(dx=[("R0789", None), ("I10", None), ("E785", None), ("Z87891", None)],
             pro=[pro("99284", ["R0789", "I10", "E785"], role="emergency physician")])
    c.expect(pro=[pro("99285", ["R0789", "I10", "E785"], role="emergency physician")])
    c.finding("level", "An acute illness posing a threat to life, extensive data (independent ECG interpretation, "
              "three or more tests, outside records) and a decision about hospitalization make high decision "
              "making: 99285.", code_from="99284", code_to="99285", direction="up", record="pro_claim",
              evidence=[c.q("n1", "possible ACS or aortic dissection, a threat to life"),
                        c.q("n1", "ECG independently interpreted by me"),
                        c.q("n1", "Discussed admission for observation vs discharge")],
              rules=["EM-MDM-ED"], dollars="pro")
    c.set(em={"problems": "high (acute threat to life)",
              "data": "extensive (three or more unique tests, outside records, and an independent ECG interpretation "
                      "not billed separately)",
              "risk": "high (decision regarding hospitalization)", "mdm": "high", "supported": "99285"})
    c.truth("Chest pain, acute coronary syndrome and dissection excluded", True)
    c.supports("Other chest pain", "R0789", "coded_correctly", "Documented.")


def t18c() -> None:
    c = Case(T18, "c", title="Pyelonephritis at a moderate ED level", setting="emergency", hospital="pinecrest",
             payer="nc-cch", age=27, sex="F", admit="2026-12-05 09:30", discharge="2026-12-05 13:15", clean=True,
             features=["clean"], summary="Moderate decision making, billed 99284. The codes match the documentation.")
    c.note("n1", "ed", "emergency physician", "2026-12-05 09:40", "2026-12-05 13:50", "ED Provider Note", """
        ED PROVIDER NOTE
        27F with dysuria, fever 38.4, L CVA tenderness. Not pregnant (hCG neg).
        MDM: Acute illness with systemic symptoms. Ordered and reviewed CBC, BMP, UA with culture. Ceftriaxone 1 g IV
        here, cephalexin prescription, return precautions.
        Dx: Acute pyelonephritis.
        """)
    c.billed(dx=[("N10", None)], pro=[pro("99284", ["N10"], role="emergency physician")])
    c.expect()
    c.set(em={"problems": "moderate", "data": "moderate (three tests)", "risk": "moderate (prescription drug)",
              "mdm": "moderate", "supported": "99284"})
    c.truth("Acute pyelonephritis", True)
    c.supports("Acute pyelonephritis", "N10", "coded_correctly", "Documented.", [c.q("n1", "Acute pyelonephritis")])


# ---------------------------------------------------------------------------------------------------------------------
# T19 Critical care time (held out)
def t19a() -> None:
    c = Case(T19, "a", title="Critical care documented, ED visit billed", setting="emergency", hospital="pinecrest",
             payer="medicare", age=72, sex="F", admit="2026-10-25 06:40", discharge="2026-10-25 09:55",
             summary="Septic shock managed in the ED with 45 minutes of critical care documented; 99285 was billed "
                     "instead of 99291.")
    c.vitals("2026-10-25 06:45", sbp=74, dbp=40, map=51, hr=128)
    c.note("n1", "ed", "emergency physician", "2026-10-25 06:50", "2026-10-25 10:40", "ED Provider Note", """
        ED PROVIDER NOTE
        72F from home with fever, confusion, BP 74/40. Lactate 5.2.
        Course: 30 mL/kg LR, cultures, cefepime + vancomycin; MAP 58 after 2 L, norepinephrine started via central
        line (separate procedure note). Admitted to ICU.
        Impression: Septic shock from urinary tract infection (UA >50 WBC, nitrite positive).
        Critical care time: 45 minutes, excluding the central line procedure and teaching time, spent at the bedside
        and on the unit managing shock and vasopressors.
        """)
    c.billed(dx=[("A419", None), ("R6521", None), ("N390", None)],
             pro=[pro("99285", ["A419", "R6521", "N390"], ["25"], role="emergency physician"),
                  pro("36556", ["R6521"], role="emergency physician")])
    c.expect(pro=[pro("99291", ["A419", "R6521", "N390"], ["25"], role="emergency physician"),
                  pro("36556", ["R6521"], role="emergency physician")])
    c.finding("level", "45 minutes of critical care, excluding the line, is documented for septic shock on "
              "vasopressors; report 99291 in place of 99285.", code_from="99285", code_to="99291", direction="up",
              record="pro_claim",
              evidence=[c.q("n1", "Critical care time: 45 minutes, excluding the central line procedure"),
                        c.q("n1", "Septic shock")], rules=["EM-CRITICAL-CARE"], dollars="pro")
    c.truth("Septic shock", True)
    c.supports("Septic shock", "R6521", "coded_correctly", "Documented.")


def t19b() -> None:
    c = Case(T19, "b", title="Critical care billed for 20 documented minutes", setting="emergency",
             hospital="lakeshore", payer="ma-uhc", age=58, sex="M", admit="2026-11-21 15:00",
             discharge="2026-11-21 18:10", features=["time_threshold"],
             summary="Twenty minutes of critical care is below the 30-minute floor for 99291; the visit is reported "
                     "with the ED E/M code its decision making supports, 99285.")
    c.note("n1", "ed", "emergency physician", "2026-11-21 15:05", "2026-11-21 18:40", "ED Provider Note", """
        ED PROVIDER NOTE
        58M with type 2 diabetes in DKA (glucose 512, pH 7.18, AG 26). Insulin infusion, fluids, potassium replacement. Admitted to
        step-down.
        MDM: Acute illness posing a threat to bodily function; insulin drip requires intensive monitoring;
        decision to admit.
        Critical care time: 20 minutes.
        """)
    c.billed(dx=[("E1110", None)], pro=[pro("99291", ["E1110"], role="emergency physician")])
    c.expect(pro=[pro("99285", ["E1110"], role="emergency physician")])
    c.finding("level", "20 minutes of critical care doesn't reach the 30 minutes 99291 requires; the high decision "
              "making supports 99285.", code_from="99291", code_to="99285", direction="down", record="pro_claim",
              evidence=[c.q("n1", "Critical care time: 20 minutes."),
                        c.q("n1", "Acute illness posing a threat to bodily function")],
              rules=["EM-CRITICAL-CARE", "EM-MDM-ED"], dollars="pro")
    c.truth("Diabetic ketoacidosis", True)
    c.supports("Type 2 diabetes with ketoacidosis without coma", "E1110", "coded_correctly", "Documented.")


# ---------------------------------------------------------------------------------------------------------------------
# T20 Two-midnight
def t20a() -> None:
    c = Case(T20, "a", title="Inpatient NSTEMI discharged after one midnight", setting="inpatient",
             hospital="lakeshore", payer="medicare", age=74, sex="M", admit="2026-10-14 18:30",
             discharge="2026-10-15 16:00", module="status", clean=True, features=["clean", "two_midnight"],
             summary="At admission the physician expected at least two midnights (heparin for 48 hours, possible "
                     "cath); he improved and left after one. Inpatient was still right. The codes match the documentation.")
    c.lab("2026-10-14 18:50", "troponin", 214, "ng/L", "H")
    c.order("2026-10-14 19:20", "admission", "Admit to inpatient, telemetry")
    c.note("n1", "hp", "hospitalist", "2026-10-14 19:30", "2026-10-14 21:40", "History and Physical", """
        H&P
        Type 1 NSTEMI, troponin 214. Heparin infusion for 48 hours, serial troponins and ECGs, cardiology to decide
        on catheterization. I expect he will need at least two midnights of inpatient care.
        """)
    c.note("n2", "discharge", "hospitalist", "2026-10-15 14:00", "2026-10-15 16:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        NSTEMI. Hypertension and hyperlipidemia, home medicines continued. Troponin peaked at 240 and fell; cardiology reviewed and chose outpatient stress PET within 1 week
        instead of cath. Heparin stopped at 20 h. Discharged on aspirin, ticagrelor, atorvastatin, metoprolol.
        """)
    c.billed(dx=[("I214", "Y"), ("I10", "Y"), ("E785", "Y")])
    c.expect()
    c.set(status={"decision_ts": "2026-10-14T19:20:00", "expected": "two midnights or more",
                  "actual_midnights": 1, "result": "inpatient_correct"})
    c.truth("NSTEMI", True)
    c.supports("NSTEMI", "I214", "coded_correctly", "Documented.", [c.q("n2", "NSTEMI")])


def t20b() -> None:
    c = Case(T20, "b", title="Inpatient order for a one-night chest pain evaluation", setting="inpatient",
             hospital="pinecrest", payer="medicare", age=61, sex="F", admit="2026-11-06 20:10",
             discharge="2026-11-07 15:30", features=["two_midnight"],
             summary="The H&P expects one night for a stress test; the inpatient order doesn't meet the two-midnight "
                     "benchmark, and observation was the right status.")
    adm = c.order("2026-11-06 21:00", "admission", "Admit to inpatient, telemetry")
    c.note("n1", "hp", "hospitalist", "2026-11-06 21:10", "2026-11-06 23:20", "History and Physical", """
        H&P
        61F with hypertension, intermittent chest pressure for 2 days, normal ECG, troponins 4 and 5 ng/L. HEART score 3.
        Plan: telemetry overnight, stress echo in the morning; anticipate discharge tomorrow if negative.
        """)
    c.note("n2", "discharge", "hospitalist", "2026-11-07 14:00", "2026-11-07 15:50", "Discharge Summary", """
        DISCHARGE SUMMARY
        Atypical chest pain. Stress echo normal. Discharged home.
        """)
    c.billed(dx=[("R0789", "Y"), ("I10", "Y")])
    c.expect()
    c.finding("status", "When the inpatient order was written the physician expected one night ('anticipate "
              "discharge tomorrow'), so the stay doesn't meet the two-midnight benchmark; observation was the right "
              "status. Utilization review decides how to bill it.", direction="down", record="facility_claim",
              evidence=[c.q("n1", "anticipate discharge tomorrow if negative"),
                        c.ev(adm)],
              rules=["STATUS-TWO-MIDNIGHT"], dollars=None)
    c.set(status={"decision_ts": "2026-11-06T21:00:00", "expected": "one midnight", "actual_midnights": 1,
                  "result": "observation_expected"})
    c.truth("Atypical chest pain", True)
    c.supports("Other chest pain", "R0789", "coded_correctly", "Documented.")


def t20c() -> None:
    c = Case(T20, "c", title="Observation that crossed into an expected second midnight", setting="observation",
             hospital="oakfield", payer="ma-humana", age=79, sex="F", admit="2026-11-29 11:00",
             discharge="2026-12-02 13:00", features=["two_midnight"],
             summary="Observation for syncope; on day 2 the physician documented at least another 24 to 48 hours for "
                     "an EP study. At that point the expected stay crossed two midnights, so an inpatient order was "
                     "due.")
    c.order("2026-11-29 11:30", "admission", "Place in observation, telemetry")
    c.note("n1", "progress", "hospitalist", "2026-11-30 09:00", "2026-11-30 10:20", "Observation Progress Note", """
        OBSERVATION NOTE DAY 2
        Syncope with a 6-second pause on telemetry overnight after a run of AF (paroxysmal AF on apixaban):
        tachy-brady syndrome. EP consulted; EP study and possible pacemaker tomorrow.
        I expect at least another 24-48 hours of hospital care on telemetry.
        """)
    c.note("n2", "discharge", "hospitalist", "2026-12-02 10:00", "2026-12-02 13:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        Syncope due to sinus node dysfunction with pauses (EP study 12/1). Dual-chamber pacemaker scheduled as an
        outpatient on 12/8 after an apixaban hold. Home 12/2 with a wearable monitor.
        """)
    c.billed(dx=[("I495", None), ("I480", None), ("Z7901", None)])
    c.expect()
    c.finding("status", "On 11/30 the physician expected 24 to 48 more hours after a first night in observation, "
              "which crosses two midnights; an inpatient order should have followed.", direction="up",
              record="facility_claim", evidence=[c.q("n1", "I expect at least another 24-48 hours of hospital care")],
              rules=["STATUS-TWO-MIDNIGHT"], dollars=None)
    c.set(status={"decision_ts": "2026-11-30T09:00:00", "expected": "two midnights or more", "actual_midnights": 3,
                  "result": "inpatient_expected"})
    c.truth("Sick sinus syndrome with syncope", True)
    c.supports("Sick sinus syndrome", "I495", "coded_correctly", "Documented.")


# ---------------------------------------------------------------------------------------------------------------------
# T21 Outpatient edits
def t21a() -> None:
    c = Case(T21, "a", title="Diagnostic EGD billed with a biopsy EGD at the same session",
             setting="outpatient_surgery", hospital="pinecrest", payer="bcbsnc", age=55, sex="M",
             admit="2026-11-10 08:00", discharge="2026-11-10 10:30", features=["ncci"],
             summary="An EGD with biopsy (43239) includes the diagnostic EGD (43235); the separate 43235 line comes "
                     "off.")
    c.note("n1", "procedure", "gastroenterologist", "2026-11-10 08:30", "2026-11-10 09:40", "Procedure Note", """
        EGD PROCEDURE NOTE
        Indication: dyspepsia, rule out H. pylori gastritis.
        Findings: patchy antral erythema. Cold forceps biopsies from antrum and body for H. pylori. Esophagus and
        duodenum normal.
        Impression: Gastritis. Biopsies pending.
        """)
    c.billed(dx=[("K2970", None)], pro=[pro("43239", ["K2970"], role="gastroenterologist"),
                                        pro("43235", ["K2970"], ["59"], role="gastroenterologist")])
    c.expect(pro=[pro("43239", ["K2970"], role="gastroenterologist")])
    c.finding("edit_failure", "43235 is the diagnostic EGD included in 43239 at the same session; remove the line "
              "(the modifier 59 doesn't apply to one continuous endoscopy).", code_from="43235", code_to=None,
              direction="down", record="pro_claim",
              evidence=[c.q("n1", "Cold forceps biopsies from antrum and body")], rules=["NCCI-CH6-ENDOSCOPY"],
              dollars=0.0)
    c.set(pricing_note="The endoscopy rule pays nothing extra for the base code billed beside its own family "
                       "member, so the correction changes no dollars; the line would deny under the edit.")
    c.truth("Gastritis", True)
    c.supports("Gastritis", "K2970", "coded_correctly", "Documented in the impression.")


def t21b() -> None:
    c = Case(T21, "b", title="Cataract surgery with the right modifier", setting="outpatient_surgery",
             hospital="oakfield", payer="ma-uhc", age=71, sex="F", admit="2026-11-17 07:30",
             discharge="2026-11-17 09:45", clean=True, features=["clean"],
             summary="Phacoemulsification with IOL, right eye, 66984-RT with H25.11. The codes match the documentation.")
    c.note("n1", "op", "ophthalmologist", "2026-11-17 07:50", "2026-11-17 08:50", "Operative Note", """
        OPERATIVE NOTE
        Procedure: Phacoemulsification with posterior chamber IOL, right eye. No complex features.
        Diagnosis: Age-related nuclear cataract, right eye.
        """)
    c.billed(dx=[("H2511", None)], pro=[pro("66984", ["H2511"], ["RT"], role="ophthalmologist")])
    c.expect()
    c.truth("Nuclear cataract, right eye", True)
    c.supports("Age-related nuclear cataract, right eye", "H2511", "coded_correctly", "Documented.",
               [c.q("n1", "Age-related nuclear cataract, right eye")])


# ---------------------------------------------------------------------------------------------------------------------
# T22 Outpatient diagnosis (held out)
def t22a() -> None:
    c = Case(T22, "a", title="Kidney stone coded after CT ruled it out", setting="emergency", hospital="lakeshore",
             payer="uhc", age=44, sex="M", admit="2026-10-21 02:10", discharge="2026-10-21 06:30",
             features=["rule_out"],
             summary="'Rule out kidney stone'; the CT showed no stone. In the outpatient setting the symptoms are "
                     "coded, not the ruled-out diagnosis.")
    c.order("2026-10-21 03:40", "imaging_result", "CT abdomen/pelvis without contrast: no urolithiasis, no "
                                                  "hydronephrosis")
    c.note("n1", "ed", "emergency physician", "2026-10-21 02:20", "2026-10-21 07:00", "ED Provider Note", """
        ED PROVIDER NOTE
        44M with 6 h of left flank pain, UA 10-20 RBC.
        MDM: r/o nephrolithiasis - CT stone protocol negative: no stone, no hydronephrosis. Pain resolved after
        ketorolac. Possible passed stone vs musculoskeletal. PCP follow-up for repeat UA.
        Dx: Left flank pain; microscopic hematuria.
        """)
    c.billed(dx=[("N200", None)], pro=[pro("99284", ["N200"], role="emergency physician")])
    c.expect(dx=[("R10A2", None), ("R3129", None)], pro=[pro("99284", ["R10A2", "R3129"],
                                                             role="emergency physician")])
    c.finding("invalid_for_setting", "The CT ruled out a stone; in the emergency department the documented flank "
              "pain (R10.A2) and microscopic hematuria (R31.29) are coded instead of N20.0.", code_from="N200",
              code_to="R10A2", direction="neutral",
              evidence=[c.q("n1", "r/o nephrolithiasis - CT stone protocol negative"),
                        c.q("n1", "Left flank pain; microscopic hematuria.")],
              rules=["GL-UNCERTAIN-OUTPATIENT"])
    c.truth("Kidney stone", False, "CT negative.")
    c.supports("Left flank pain", "R10A2", "documented_not_coded", "Symptom coded when the diagnosis is ruled out.")
    c.supports("Kidney stone", "N200", "coded_unsupported", "Ruled out.")
    c.mention("n1", "r/o nephrolithiasis", "Kidney stone", "possible")
    c.mention("n1", "Possible passed stone", "Kidney stone", "possible")


def t22b() -> None:
    c = Case(T22, "b", title="Confirmed obstructing stone coded as flank pain", setting="emergency",
             hospital="pinecrest", payer="nc-cch", age=38, sex="F", admit="2026-11-26 19:40",
             discharge="2026-11-27 00:30",
             summary="The ED physician documents a 4 mm left UVJ stone with mild hydronephrosis; only the symptom was "
                     "coded.")
    c.order("2026-11-26 21:05", "imaging_result", "CT: 4 mm obstructing stone at the left UVJ with mild left "
                                                  "hydronephrosis")
    c.note("n1", "ed", "emergency physician", "2026-11-26 19:50", "2026-11-27 01:00", "ED Provider Note", """
        ED PROVIDER NOTE
        38F with left flank pain radiating to the groin, vomiting.
        MDM: CT shows a 4 mm obstructing stone at the L UVJ with mild hydronephrosis, Cr normal, no infection.
        Dx: Left ureteral stone with mild hydronephrosis. Tamsulosin, ondansetron, oxycodone x 3 days, urology
        follow-up; strain urine.
        """)
    c.billed(dx=[("R10A2", None)], pro=[pro("99284", ["R10A2"], role="emergency physician")])
    c.expect(dx=[("N132", None)], pro=[pro("99284", ["N132"], role="emergency physician")])
    c.finding("documented_not_coded", "The physician confirms a ureteral stone with hydronephrosis; N13.2 replaces "
              "the flank pain code, which is a symptom of it.", code_from="R10A2", code_to="N132",
              direction="neutral",
              evidence=[c.q("n1", "Left ureteral stone with mild hydronephrosis")],
              rules=[("GL-OUTPATIENT-FIRST-LISTED", "Sections IV.D, IV.G")])
    c.truth("Obstructing ureteral stone with hydronephrosis", True)
    c.supports("Hydronephrosis with ureteral calculous obstruction", "N132", "documented_not_coded", "Confirmed.")


# ---------------------------------------------------------------------------------------------------------------------
# T23 Clinic transcript vs note
def clinic(c: Case) -> None:
    c.set(location={"location_id": CLINIC["location_id"], "name": CLINIC["name"], "fictional": True})


def t23a() -> None:
    c = Case(T23, "a", title="Atrial fibrillation only in the conversation", setting="clinic", hospital="pinecrest",
             payer="ma-uhc", age=76, sex="M", admit="2026-12-07 09:00", discharge="2026-12-07 09:30",
             features=["transcript_only", "query"],
             summary="The patient describes atrial fibrillation treated with apixaban by his cardiologist; the "
                     "signed note lists hypertension and hyperlipidemia. Codes come only from the signed "
                     "note, so a query asks the physician.")
    clinic(c)
    c.transcript("2026-12-07 09:02", "2026-12-07 09:24",
                 [{"id": "dr", "role": "physician", "name": "Physician"}, {"id": "pt", "role": "patient",
                                                                            "name": "Patient"}])
    c.turn("2026-12-07 09:03", "dr", "Good morning. How have you been since the summer?")
    t1 = c.turn("2026-12-07 09:04", "pt", "Pretty good. The heart doctor put me on that Eliquis back in August for "
                                          "the atrial fibrillation, after my watch kept buzzing.")
    c.turn("2026-12-07 09:05", "dr", "Any bleeding, bruising, dark stools?")
    c.turn("2026-12-07 09:05", "pt", "Some bruising on my arms, nothing else.")
    c.turn("2026-12-07 09:08", "dr", "Your pressure is good today, 128 over 76. Keep the amlodipine and the "
                                     "atorvastatin the same.")
    c.table("problem_list", pat_id=f"CH-P{c.n:04d}", code="I10", noted_ts="2019-05-01T00:00:00", resolved_ts=None,
            status="active")
    c.note("n1", "clinic", "primary care physician", "2026-12-07 09:00", "2026-12-07 12:10", "Office Visit", """
        OFFICE VISIT - FOLLOW-UP
        Meds: amlodipine 10 mg daily, atorvastatin 40 mg daily, apixaban 5 mg BID (cardiology).
        A/P:
        1. Essential hypertension - controlled, continue amlodipine.
        2. Hyperlipidemia - continue atorvastatin, lipids in 3 months.
        """)
    c.billed(dx=[("I10", None), ("E785", None)], pro=[pro("99214", ["I10", "E785"],
                                                          role="primary care physician")])
    c.expect()
    fid = c.finding("missing_documentation", "Atrial fibrillation on apixaban comes up only in the conversation and "
                    "the medication list; the assessment doesn't address it. The recording starts a query, "
                    "never a code.", direction="neutral", record="pro_claim", confidence="medium",
                    evidence=[c.tq(t1, "Eliquis back in August for the atrial fibrillation"),
                              c.q("n1", "apixaban 5 mg BID (cardiology)")],
                    rules=["GL-PROVIDER-DOCUMENTATION", "QUERY-TEMPLATE"])
    c.query("Atrial fibrillation", "Documentation clarification - current medications",
            "The visit recording and medication list include the items below. Based on your clinical judgment, "
            "please document any condition you evaluated or managed at this visit that relates to them.",
            ["Paroxysmal atrial fibrillation", "Persistent atrial fibrillation", "Not addressed at this visit",
             MC_OTHER, MC_UNDET],
            [{"text": "Patient: started on Eliquis in August for atrial fibrillation", "source": "Visit recording "
              "12/07 09:04"},
             {"text": "Apixaban 5 mg twice daily (cardiology)", "source": "Medication list 12/07"},
             {"text": "Bruising on the arms, no other bleeding", "source": "Visit recording 12/07 09:05"}],
            finding_id=fid, prov_role="primary care physician")
    c.truth("Atrial fibrillation on anticoagulation", True)
    c.supports("Atrial fibrillation", None, "query_expected", "Transcript and medication list only.")
    c.mention("turn2", "atrial fibrillation", "Atrial fibrillation", "present")


def t23b() -> None:
    c = Case(T23, "b", title="Transcript and note agree", setting="clinic", hospital="pinecrest", payer="bcbsnc",
             age=52, sex="F", admit="2026-11-30 14:00", discharge="2026-11-30 14:25", clean=True,
             features=["clean"], summary="Hypothyroidism follow-up; the conversation and the note match.")
    clinic(c)
    c.transcript("2026-11-30 14:01", "2026-11-30 14:18",
                 [{"id": "dr", "role": "physician", "name": "Physician"}, {"id": "pt", "role": "patient",
                                                                            "name": "Patient"}])
    c.turn("2026-11-30 14:02", "dr", "Your TSH came back at 2.1, right where we want it.")
    c.turn("2026-11-30 14:03", "pt", "Good. I've been taking the levothyroxine every morning before coffee.")
    c.turn("2026-11-30 14:05", "dr", "Then we'll keep 88 micrograms and recheck in a year.")
    c.note("n1", "clinic", "primary care physician", "2026-11-30 14:00", "2026-11-30 16:40", "Office Visit", """
        OFFICE VISIT
        A/P: Hypothyroidism - TSH 2.1 on levothyroxine 88 mcg, continue; refill x 1 year. Recheck TSH in 12 months.
        """)
    c.billed(dx=[("E039", None)], pro=[pro("99213", ["E039"], role="primary care physician")])
    c.expect()
    c.set(em={"problems": "low (one stable chronic illness)", "data": "minimal", "risk": "moderate (prescription "
              "drug management)", "mdm": "low", "supported": "99213"})
    c.truth("Hypothyroidism", True)
    c.supports("Hypothyroidism", "E039", "coded_correctly", "Documented.", [c.q("n1", "Hypothyroidism")])


def t23c() -> None:
    c = Case(T23, "c", title="Family history of diabetes written as the patient's diagnosis", setting="clinic",
             hospital="pinecrest", payer="ma-humana", age=63, sex="F", admit="2026-12-09 10:00",
             discharge="2026-12-09 10:30", features=["family_history", "negation", "conflicting_documentation",
                                                     "query"],
             summary="The patient says she doesn't have diabetes and her mother and sister do; her A1c is 5.4 and "
                     "she takes no diabetes medicine. The signed assessment lists type 2 diabetes. A query asks the "
                     "physician to clarify before the claim goes out.")
    clinic(c)
    c.transcript("2026-12-09 10:01", "2026-12-09 10:22",
                 [{"id": "dr", "role": "physician", "name": "Physician"}, {"id": "pt", "role": "patient",
                                                                            "name": "Patient"}])
    c.turn("2026-12-09 10:04", "dr", "Any history of diabetes?")
    t2 = c.turn("2026-12-09 10:04", "pt", "No, I don't have sugar diabetes. My mama had it and my sister has it, so "
                                          "I watch what I eat.")
    c.turn("2026-12-09 10:06", "dr", "Your A1c today is 5.4, which is normal.")
    a1c = c.lab("2026-12-09 09:40", "hba1c", 5.4, "%")
    c.note("n1", "clinic", "primary care physician", "2026-12-09 10:00", "2026-12-09 13:05", "Office Visit", """
        OFFICE VISIT
        A1c 5.4% today.
        A/P:
        1. Type 2 diabetes mellitus without complication - diet controlled, A1c at goal.
        2. Hypertension - losartan 50 mg.
        """)
    c.billed(dx=[("E119", None), ("I10", None)], pro=[pro("99214", ["E119", "I10"], role="primary care physician")])
    c.expect()
    fid = c.finding("coded_unsupported", "The assessment's type 2 diabetes conflicts with the visit: the patient "
                    "denies diabetes and names her mother and sister, the A1c is 5.4 and no diabetes medicine is "
                    "listed. Hold E11.9 and query the physician.", code_from="E119", code_to=None, direction="down",
                    record="pro_claim", confidence="medium",
                    evidence=[c.tq(t2, "I don't have sugar diabetes. My mama had it and my sister has it"),
                              c.q("n1", "Type 2 diabetes mellitus without complication"), c.ev(a1c)],
                    rules=[("GL-PROVIDER-DOCUMENTATION", "Section I.A.19 (conflicting documentation: query the "
                            "provider)"), "QUERY-TEMPLATE"], dollars=None)
    c.query("Diabetes status", "Documentation clarification - endocrine history",
            "The visit recording, lab results and the assessment describe the items below differently. Based on your "
            "clinical judgment, please clarify.",
            ["Type 2 diabetes mellitus", "Family history of diabetes mellitus, no diabetes", "Prediabetes",
             MC_OTHER, MC_UNDET],
            [{"text": "Patient: 'I don't have sugar diabetes. My mama had it and my sister has it'",
              "source": "Visit recording 12/09 10:04"},
             {"text": "Hemoglobin A1c 5.4%", "source": "Lab 12/09"},
             {"text": "Assessment: type 2 diabetes mellitus without complication, diet controlled",
              "source": "Office visit note 12/09"}],
            new_diagnosis=False, finding_id=fid, kind="conflict", prov_role="primary care physician")
    c.truth("Type 2 diabetes", False)
    c.truth("Family history of diabetes", True)
    c.supports("Type 2 diabetes", "E119", "query_expected", "The note conflicts with the visit.")
    c.mention("turn2", "I don't have sugar diabetes", "Diabetes", "negated")
    c.mention("turn2", "My mama had it and my sister has it", "Diabetes", "family")


# ---------------------------------------------------------------------------------------------------------------------
# T24 Office E/M
def t24a() -> None:
    c = Case(T24, "a", title="Moderate decision making billed as 99215", setting="clinic", hospital="pinecrest",
             payer="ma-uhc", age=69, sex="M", admit="2026-11-04 08:30", discharge="2026-11-04 09:00",
             summary="Two stable chronic illnesses and a mildly worse third, two labs reviewed and a prescription "
                     "change: moderate decision making (99214), billed 99215.")
    clinic(c)
    c.note("n1", "clinic", "primary care physician", "2026-11-04 08:30", "2026-11-04 11:20", "Office Visit", """
        OFFICE VISIT
        A/P:
        1. Hypertension, stable - continue lisinopril 20 mg.
        2. Hyperlipidemia, stable - LDL 82 (reviewed), continue atorvastatin.
        3. GERD with mild worsening - increase omeprazole to 40 mg daily, diet measures; CMP reviewed, normal.
        Total time not documented.
        """)
    c.billed(dx=[("K219", None), ("I10", None), ("E785", None)],
             pro=[pro("99215", ["K219", "I10", "E785"], role="primary care physician")])
    c.expect(pro=[pro("99214", ["K219", "I10", "E785"], role="primary care physician")])
    c.finding("level", "Chronic illnesses with mild worsening, limited data and prescription drug management are "
              "moderate decision making: 99214, one level below the 99215 billed.", code_from="99215",
              code_to="99214", direction="down", record="pro_claim",
              evidence=[c.q("n1", "GERD with mild worsening - increase omeprazole to 40 mg daily"),
                        c.q("n1", "Total time not documented.")], rules=["EM-MDM-OFFICE"], dollars="pro")
    c.set(em={"problems": "moderate", "data": "limited", "risk": "moderate", "mdm": "moderate", "supported": "99214"})
    c.truth("GERD, hypertension, hyperlipidemia", True)
    c.supports("GERD", "K219", "coded_correctly", "Documented.")


def t24b() -> None:
    c = Case(T24, "b", title="COPD flare managed at the office, billed 99213", setting="clinic", hospital="pinecrest",
             payer="nc-cch", age=57, sex="F", admit="2026-11-19 15:00", discharge="2026-11-19 15:30",
             summary="A chronic illness with exacerbation and a new prednisone prescription with an x-ray ordered is "
                     "moderate decision making (99214); 99213 was billed.")
    clinic(c)
    c.note("n1", "clinic", "primary care physician", "2026-11-19 15:00", "2026-11-19 17:45", "Office Visit", """
        OFFICE VISIT
        A/P: COPD with acute exacerbation - more dyspnea and sputum x4 days, SpO2 93%. Prednisone 40 mg x5 days,
        doxycycline 100 mg BID x5 days, increase to budesonide-formoterol 160 BID. CXR ordered today. Recheck in
        1 week, ED precautions.
        """)
    c.billed(dx=[("J441", None)], pro=[pro("99213", ["J441"], role="primary care physician")])
    c.expect(pro=[pro("99214", ["J441"], role="primary care physician")])
    c.finding("level", "A chronic illness with exacerbation and prescription drug management are moderate "
              "decision making: 99214.", code_from="99213", code_to="99214", direction="up", record="pro_claim",
              evidence=[c.q("n1", "COPD with acute exacerbation"),
                        c.q("n1", "Prednisone 40 mg x5 days")], rules=["EM-MDM-OFFICE"], dollars="pro")
    c.set(em={"problems": "moderate (chronic illness with exacerbation)", "data": "minimal",
              "risk": "moderate (prescription drug management)", "mdm": "moderate", "supported": "99214"})
    c.truth("COPD exacerbation", True)
    c.supports("COPD with exacerbation", "J441", "coded_correctly", "Documented.")


def t24c() -> None:
    c = Case(T24, "c", title="Stable hypertension visit at 99213", setting="clinic", hospital="pinecrest",
             payer="ma-humana", age=70, sex="M", admit="2026-12-01 10:30", discharge="2026-12-01 10:50", clean=True,
             features=["clean"], summary="One stable chronic illness with a refill: low decision making, billed "
                                          "99213. The codes match the documentation.")
    clinic(c)
    c.note("n1", "clinic", "primary care physician", "2026-12-01 10:30", "2026-12-01 12:15", "Office Visit", """
        OFFICE VISIT
        A/P: Essential hypertension, at goal (BP 124/78). Continue amlodipine 5 mg, refilled x 90 days.
        """)
    c.billed(dx=[("I10", None)], pro=[pro("99213", ["I10"], role="primary care physician")])
    c.expect()
    c.set(em={"problems": "low", "data": "minimal", "risk": "moderate", "mdm": "low", "supported": "99213"})
    c.truth("Hypertension", True)
    c.supports("Essential hypertension", "I10", "coded_correctly", "Documented.",
               [c.q("n1", "Essential hypertension, at goal")])


# ---------------------------------------------------------------------------------------------------------------------
# T25 Risk adjustment (held out, compliance view)
def t25a() -> None:
    c = Case(T25, "a", title="Diabetic kidney disease documented, coded as diabetes without complication",
             setting="clinic", hospital="pinecrest", payer="ma-uhc", age=72, sex="F", admit="2026-11-13 13:30",
             discharge="2026-11-13 14:00", module="hcc", features=["hcc"],
             summary="The note documents type 2 diabetes with diabetic CKD stage 3a, evaluated and treated; E11.9 "
                     "leaves out both.")
    clinic(c)
    eg = c.lab("2026-11-06 08:00", "egfr", 52, "mL/min/1.73m2", "L")
    ua = c.lab("2026-11-06 08:00", "uacr", 120, "mg/g", "H")
    c.note("n1", "clinic", "primary care physician", "2026-11-13 13:30", "2026-11-13 16:00", "Office Visit", """
        OFFICE VISIT
        A/P:
        1. Type 2 diabetes with diabetic chronic kidney disease, stage 3a - eGFR 52, UACR 120 (reviewed). A1c 7.1.
           Continue metformin 1000 BID (dose OK at this eGFR), start empagliflozin 10 mg for renal protection.
           Recheck BMP/UACR in 3 months.
        2. Hypertension - losartan 100 mg.
        """)
    c.billed(dx=[("E119", None), ("I10", None), ("Z7984", None)],
             pro=[pro("99214", ["E119", "I10", "Z7984"], role="primary care physician")])
    c.expect(dx=[("E1122", None), ("N1831", None), ("I129", None), ("Z7984", None)],
             pro=[pro("99214", ["E1122", "N1831", "I129", "Z7984"], role="primary care physician")])
    c.finding("too_vague", "Diabetic CKD stage 3a is documented and managed; E11.22 with N18.31 replaces E11.9.",
              code_from="E119", code_to="E1122", direction="up", record="hcc", module="hcc",
              evidence=[c.q("n1", "Type 2 diabetes with diabetic chronic kidney disease, stage 3a"), c.ev(eg),
                        c.ev(ua)], rules=["GL-PROVIDER-DOCUMENTATION", "HCC-V28"], dollars=None)
    c.finding("too_vague", "With CKD, hypertension is coded I12.9 (presumed link) with N18.31.", code_from="I10",
              code_to="I129", direction="neutral", record="pro_claim", module="hcc",
              evidence=[c.q("n1", "Hypertension - losartan 100 mg.")],
              rules=[("GL-CH9-HTN-HEART", "Section I.C.9.a.2 (hypertensive chronic kidney disease)")], dollars=None)
    c.set(hcc={"model": "CMS-HCC V28", "version_id": "hcc-v28-py2027", "view": "compliance",
               "as_billed": [{"hcc": "38", "factor": 0.166}],
               "corrected": [{"hcc": "37", "factor": 0.166}, {"hcc": "329", "factor": 0.127}],
               "raf_delta": 0.127,
               "note": "Shown only in the compliance view; the coding change rests on the documentation, not on the "
                       "score."})
    c.truth("Type 2 diabetes with CKD stage 3a", True)
    c.supports("Type 2 diabetes with diabetic CKD", "E1122", "coded_incorrectly", "Documented with MEAT.")
    c.supports("CKD stage 3a", "N1831", "documented_not_coded", "Documented.")


def t25b() -> None:
    c = Case(T25, "b", title="Breast cancer treated in 2019 coded as current", setting="clinic", hospital="pinecrest",
             payer="ma-humana", age=68, sex="F", admit="2026-10-28 09:00", discharge="2026-10-28 09:30",
             module="hcc", features=["historical", "hcc"],
             summary="Lumpectomy and radiation in 2019, anastrozole finished in 2024, no evidence of disease. "
                     "C50.911 was coded; the history code applies.")
    clinic(c)
    c.note("n1", "clinic", "primary care physician", "2026-10-28 09:00", "2026-10-28 11:30", "Annual Wellness Visit", """
        ANNUAL WELLNESS VISIT
        PMH: Right breast cancer (stage I, ER+), lumpectomy + radiation 2019, completed 5 years of anastrozole in
        2024. Oncology visit 9/2026: no evidence of disease; annual mammogram due 3/2027.
        A/P: History of right breast cancer, in remission, no current treatment - survivorship care per oncology.
        """)
    c.billed(dx=[("Z0000", None), ("C50911", None)], pro=[pro("G0439", ["Z0000", "C50911"],
                                                              role="primary care physician")])
    c.expect(dx=[("Z0000", None), ("Z853", None), ("Z923", None)],
             pro=[pro("G0439", ["Z0000", "Z853", "Z923"], role="primary care physician")])
    c.finding("coded_unsupported", "The cancer was excised and treated, with no current treatment or evidence of "
              "disease; Z85.3 (and Z92.3 for the radiation) replaces C50.911.", code_from="C50911", code_to="Z853",
              direction="down", record="hcc", module="hcc",
              evidence=[c.q("n1", "History of right breast cancer, in remission, no current treatment")],
              rules=[("GL-CH21-HISTORY", "Sections I.C.2.d, I.C.21.c.4"), "HCC-V28"], dollars=None)
    c.set(hcc={"model": "CMS-HCC V28", "version_id": "hcc-v28-py2027", "view": "compliance",
               "as_billed": [{"hcc": "23", "factor": 0.186}], "corrected": [], "raf_delta": -0.186})
    c.truth("Active breast cancer", False)
    c.truth("History of breast cancer", True)
    c.supports("Personal history of breast cancer", "Z853", "coded_incorrectly", "Historical.")
    c.mention("n1", "Right breast cancer (stage I, ER+), lumpectomy + radiation 2019", "Breast cancer", "historical")


def t25c() -> None:
    c = Case(T25, "c", title="Depression from the problem list, not addressed at the visit", setting="clinic",
             hospital="pinecrest", payer="ma-uhc", age=66, sex="M", admit="2026-12-02 14:00",
             discharge="2026-12-02 14:20", module="hcc", features=["hcc", "meat"],
             summary="Major depression is on the problem list from 2021; this knee-pain visit doesn't evaluate, "
                     "assess or treat it. F33.2 was coded from the problem list.")
    clinic(c)
    c.table("problem_list", pat_id=f"CH-P{c.n:04d}", code="F332", noted_ts="2021-02-11T00:00:00", resolved_ts=None,
            status="active")
    c.note("n1", "clinic", "primary care physician", "2026-12-02 14:00", "2026-12-02 15:10", "Office Visit", """
        OFFICE VISIT
        CC: R knee pain x3 weeks after gardening, no injury.
        A/P: Primary osteoarthritis, right knee - x-ray shows medial joint space narrowing. Topical diclofenac, PT
        referral, recheck 6 weeks.
        """)
    c.billed(dx=[("M1711", None), ("F332", None)], pro=[pro("99213", ["M1711", "F332"],
                                                            role="primary care physician")])
    c.expect(dx=[("M1711", None)], pro=[pro("99213", ["M1711"], role="primary care physician")])
    c.finding("coded_unsupported", "Depression isn't monitored, evaluated, assessed or treated in this visit's note; "
              "a problem-list entry alone doesn't support F33.2.", code_from="F332", code_to=None, direction="down",
              record="hcc", module="hcc", evidence=[c.q("n1", "Primary osteoarthritis, right knee")],
              rules=[("GL-OUTPATIENT-FIRST-LISTED", "Section IV.J (code conditions that affect the care at the "
                      "encounter)"), "HCC-V28"], dollars=None)
    c.set(hcc={"model": "CMS-HCC V28", "version_id": "hcc-v28-py2027", "view": "compliance",
               "as_billed": [{"hcc": "155", "factor": 0.299}], "corrected": [], "raf_delta": -0.299})
    c.truth("Major depressive disorder", True, "On the problem list; not addressed at this visit.")
    c.supports("Major depressive disorder", "F332", "coded_unsupported", "No MEAT in this encounter.")


def define() -> None:
    for fn in (t18a, t18b, t18c, t19a, t19b, t20a, t20b, t20c, t21a, t21b, t22a, t22b, t23a, t23b, t23c,
               t24a, t24b, t24c, t25a, t25b, t25c):
        fn()
