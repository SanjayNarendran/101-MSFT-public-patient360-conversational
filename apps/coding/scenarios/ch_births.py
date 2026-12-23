"""Challenge set, birth templates: hypertensive disorders, postpartum hemorrhage, chorioamnionitis vs isolated fever,
gestational diabetes, lacerations, prior cesarean, preterm birth, newborn records, PC-02, PC-07 and the birth
certificate worksheet. Simulated data: every patient and note is synthetic."""
from __future__ import annotations

from challenge_kit import Case, template

T11 = template("T11-hypertensive-pregnancy", "Hypertensive disorders on the delivery claim", "births", False,
               ["hypertension_pregnancy", "in_childbirth_codes", "excludes1"])
T12 = template("T12-postpartum-hemorrhage", "Postpartum hemorrhage", "births", False,
               ["pph", "negation", "query"])
T13 = template("T13-chorio-vs-fever", "Chorioamnionitis vs isolated intrapartum fever", "births", True,
               ["chorioamnionitis", "uncertain_diagnosis", "rule_out"])
T14 = template("T14-gestational-diabetes", "Gestational diabetes A1 and A2", "births", False,
               ["gdm", "in_childbirth_codes"])
T15 = template("T15-lacerations", "Perineal lacerations", "births", False, ["laceration", "o80"])
T16 = template("T16-prior-cesarean", "Prior cesarean and trial of labor", "births", True, ["prior_cesarean"])
T17 = template("T17-preterm", "Preterm labor and the newborn's gestational age", "births", False,
               ["preterm", "crossrecord"])
T26 = template("T26-newborn", "Newborn: suspected conditions ruled out", "births", False, ["newborn", "rule_out"])
T27 = template("T27-newborn-gestation", "Newborn prematurity and growth", "births", True,
               ["newborn", "prematurity", "threshold"])
T28 = template("T28-pc02-parity", "PC-02 inclusion and parity", "quality", False, ["ecqm", "record_mismatch"])
T29 = template("T29-pc07-transfusion", "PC-07 and transfusion coding", "quality", False, ["ecqm", "smm"])
T30 = template("T30-birth-certificate", "Birth certificate worksheet", "births", False,
               ["birth_certificate", "record_mismatch"])

MC_OTHER, MC_UNDET = "Other (please specify)", "Clinically undetermined"


def delivery_row(c: Case, ts: str, method: str, ga: tuple[int, int], **kw) -> None:
    from challenge_kit import T
    c.table("ob_delivery", episode_id=f"EP{c.csn}", baby_csn=None, delivery_ts=T(ts),
            labor_start_ts=kw.pop("labor_start", None), method=method, presentation=kw.pop("presentation", "vertex"),
            ga_weeks=ga[0], ga_days=ga[1], plurality=1, induction=kw.pop("induction", False),
            augmentation=kw.pop("augmentation", False), episiotomy=False,
            laceration_degree=kw.pop("laceration", None), qbl_ml=kw.pop("qbl", 300), apgar1=kw.pop("apgar1", 8),
            apgar5=kw.pop("apgar5", 9), birth_weight_g=kw.pop("bw", 3300), nicu=kw.pop("nicu", False),
            outcome="live birth", **kw)


# ---------------------------------------------------------------------------------------------------------------------
# T11 Hypertensive disorders
def t11a() -> None:
    c = Case(T11, "a", title="Gestational hypertension coded with the third-trimester code on a delivery",
             setting="obstetric_inpatient", hospital="pinecrest", payer="nc-healthy-blue", age=31, sex="F",
             admit="2026-10-09 07:00", discharge="2026-10-11 12:00", features=["in_childbirth_codes"],
             summary="Gestational hypertension without proteinuria, delivered vaginally at 38w4d. O13.3 is the "
                     "antepartum code; the delivery episode takes O13.4.")
    c.vitals("2026-10-09 07:20", sbp=146, dbp=94)
    c.lab("2026-10-09 07:45", "protein_creatinine_ratio", 0.12, "mg/mg")
    delivery_row(c, "2026-10-09 18:42", "spontaneous_vaginal", (38, 4), labor_start="2026-10-09T09:30:00",
                 qbl=320, bw=3240)
    c.note("n1", "delivery", "obstetrician", "2026-10-09 18:42", "2026-10-09 20:10", "Delivery Note", """
        DELIVERY NOTE
        G2P1 at 38w4d with gestational hypertension (no proteinuria, P/C 0.12, normal labs, no severe-range BPs).
        Spontaneous labor. NSVD of a live female at 18:42 over an intact perineum. Placenta spontaneous, intact.
        QBL 320 mL. Apgars 8/9.
        Postpartum: BP checks q4h, nifedipine if >=150/100. BP visit in 72 hours.
        """)
    px = [("10E0XZZ", "2026-10-09")]
    c.billed(dx=[("O133", "Y"), ("Z3A38", None), ("Z370", None)], px=px)
    c.expect(dx=[("O134", "Y"), ("Z3A38", None), ("Z370", None)], px=px)
    c.finding("invalid_for_setting", "On the delivery admission gestational hypertension takes the 'complicating "
              "childbirth' code O13.4; O13.3 is for antepartum care.", code_from="O133", code_to="O134",
              direction="neutral", evidence=[c.q("n1", "gestational hypertension (no proteinuria")],
              rules=["GL-CH15-IN-CHILDBIRTH"])
    c.truth("Gestational hypertension without significant proteinuria", True)
    c.supports("Gestational hypertension, complicating childbirth", "O134", "coded_incorrectly", "Trimester code used.")


def t11b() -> None:
    c = Case(T11, "b", title="Preeclampsia on chronic hypertension coded as preeclampsia plus hypertension",
             setting="obstetric_inpatient", hospital="lakeshore", payer="nc-amerihealth", age=36, sex="F",
             admit="2026-11-03 06:30", discharge="2026-11-06 11:00", features=["excludes1"],
             summary="Chronic hypertension with superimposed preeclampsia without severe features, induced at "
                     "37w0d. O14.04 can't be used with pre-existing hypertension (Excludes1); the combination is "
                     "O11.4 with O10.02.")
    c.vitals("2026-11-03 06:45", sbp=152, dbp=98)
    c.lab("2026-11-03 07:10", "protein_creatinine_ratio", 0.48, "mg/mg", "H")
    c.med("2026-11-03 08:00", "oxytocin", "2", "milli-units/min", "IV", "induction of labor")
    c.med("2026-11-02 21:00", "labetalol", "200", "mg", "PO", "chronic hypertension")
    delivery_row(c, "2026-11-03 21:15", "spontaneous_vaginal", (37, 0), labor_start="2026-11-03T13:00:00",
                 induction=True, qbl=410, bw=2950)
    c.note("n1", "hp", "obstetrician", "2026-11-03 07:00", "2026-11-03 08:30", "L&D Admission H&P", """
        L&D H&P
        36yo G3P2 at 37w0d with chronic hypertension on labetalol 200 bid since 2023, now with new proteinuria
        (P/C 0.48) and BPs 150s/90s.
        A/P: Chronic hypertension with superimposed preeclampsia without severe features. Induction with
        oxytocin. Labs q6h, severe-feature precautions.
        """)
    px = [("10E0XZZ", "2026-11-03"), ("3E033VJ", "2026-11-03")]
    c.billed(dx=[("O1404", "Y"), ("O1002", "Y"), ("Z3A37", None), ("Z370", None)], px=px)
    c.expect(dx=[("O114", "Y"), ("O1002", "Y"), ("Z3A37", None), ("Z370", None)], px=px)
    c.finding("edit_failure", "O14 excludes pre-existing hypertension with preeclampsia; the combination code O11.4 "
              "replaces O14.04, with O10.02 kept for the type of hypertension.", code_from="O1404",
              code_to="O114", direction="neutral",
              evidence=[c.q("n1", "Chronic hypertension with superimposed preeclampsia without severe features")],
              rules=[("GL-CH15-PREEXISTING-HTN", "Section I.C.15.d; tabular Excludes1 at O14 and 'use additional "
                      "code from O10' at O11")])
    c.truth("Preeclampsia superimposed on chronic hypertension", True)
    c.supports("Pre-existing hypertension with preeclampsia, complicating childbirth", "O114", "coded_incorrectly",
               "Combination code required.")


def t11c() -> None:
    c = Case(T11, "c", title="Preeclampsia with severe features, coded for the delivery", setting="obstetric_inpatient",
             hospital="oakfield", payer="bcbsnc", age=29, sex="F", admit="2026-11-20 14:10",
             discharge="2026-11-23 12:00", clean=True, features=["clean"],
             summary="Severe-range pressures treated with IV labetalol and magnesium, vaginal delivery at 37w1d; "
                     "O14.14 on the delivery claim. The codes match the documentation.")
    c.vitals("2026-11-20 14:20", sbp=168, dbp=110)
    c.med("2026-11-20 14:38", "labetalol", "20", "mg", "IV push", "severe-range blood pressure")
    c.med("2026-11-20 15:00", "magnesium sulfate", "4", "g", "IV", "seizure prophylaxis")
    delivery_row(c, "2026-11-21 04:50", "spontaneous_vaginal", (37, 1), induction=True, qbl=380, bw=2790)
    c.note("n1", "delivery", "obstetrician", "2026-11-21 04:50", "2026-11-21 06:30", "Delivery Note", """
        DELIVERY NOTE
        G1P0 -> G1P1 at 37w1d, preeclampsia with severe features (BP 168/110 x2, treated with IV labetalol within
        20 min; magnesium). Induced; NSVD at 04:50, live male 2,790 g, Apgars 8/9. Intact perineum. QBL 380 mL.
        Magnesium 24 h postpartum.
        """)
    px = [("10E0XZZ", "2026-11-21"), ("3E033VJ", "2026-11-20")]
    c.billed(dx=[("O1414", "Y"), ("Z3A37", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Preeclampsia with severe features", True)
    c.supports("Severe preeclampsia, complicating childbirth", "O1414", "coded_correctly", "Documented.",
               [c.q("n1", "preeclampsia with severe features")])


# ---------------------------------------------------------------------------------------------------------------------
# T12 Postpartum hemorrhage
def t12a() -> None:
    c = Case(T12, "a", title="Atonic postpartum hemorrhage documented, not coded", setting="obstetric_inpatient",
             hospital="pinecrest", payer="nc-cch", age=24, sex="F", admit="2026-10-23 02:15",
             discharge="2026-10-25 11:00",
             summary="QBL 1,150 mL from atony after a vaginal birth, treated with oxytocin, methylergonovine and "
                     "misoprostol, and named as postpartum hemorrhage in the delivery note. O72.1 is missing.")
    q = c.vital("2026-10-23 09:40", "qbl_ml", 1150)
    c.med("2026-10-23 09:12", "methylergonovine", "0.2", "mg", "IM", "uterine atony")
    c.med("2026-10-23 09:20", "misoprostol", "800", "mcg", "rectal", "uterine atony")
    delivery_row(c, "2026-10-23 08:58", "spontaneous_vaginal", (39, 3), labor_start="2026-10-23T01:30:00",
                 qbl=1150, bw=3480)
    c.note("n1", "delivery", "obstetrician", "2026-10-23 08:58", "2026-10-23 11:05", "Delivery Note", """
        DELIVERY NOTE
        NSVD of live male at 08:58 over intact perineum. Placenta delivered intact at 09:06.
        Boggy uterus with brisk bleeding after placenta. Bimanual massage, oxytocin 40 U infusion, methylergonovine
        0.2 mg IM (normotensive), misoprostol 800 mcg PR with good tone. Cumulative QBL 1,150 mL.
        Dx: Postpartum hemorrhage due to uterine atony, resolved with uterotonics. Hgb in AM.
        """)
    c.lab("2026-10-24 05:30", "hgb", 9.9, "g/dL", "L")
    px = [("10E0XZZ", "2026-10-23")]
    c.billed(dx=[("O80", None), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O721", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("documented_not_coded", "Postpartum hemorrhage due to atony is documented (QBL 1,150 mL, three "
              "uterotonics); O72.1 replaces O80, which can't be used with a complication.", code_from="O80",
              code_to="O721", direction="up",
              evidence=[c.q("n1", "Postpartum hemorrhage due to uterine atony"), c.ev(q)],
              rules=["GL-CH15-O80-ALONE", "SIG-PPH"], dollars="drg")
    c.truth("Postpartum hemorrhage", True)
    c.supports("Postpartum hemorrhage, atonic", "O721", "documented_not_coded", "Documented.")


def t12b() -> None:
    c = Case(T12, "b", title="Postpartum hemorrhage coded although the note says there was none",
             setting="obstetric_inpatient", hospital="oakfield", payer="nc-wellcare", age=33, sex="F",
             admit="2026-11-07 05:00", discharge="2026-11-08 15:00", features=["negation"],
             summary="QBL 600 mL after a vaginal birth with a second-degree laceration; the note says no postpartum "
                     "hemorrhage. O72.1 was coded.")
    q = c.vital("2026-11-07 13:10", "qbl_ml", 600)
    delivery_row(c, "2026-11-07 12:34", "spontaneous_vaginal", (39, 6), laceration=2, qbl=600, bw=3610)
    c.note("n1", "delivery", "obstetrician", "2026-11-07 12:34", "2026-11-07 14:00", "Delivery Note", """
        DELIVERY NOTE
        NSVD at 12:34. Second-degree perineal laceration repaired with 3-0 Vicryl. Placenta intact.
        QBL 600 mL. Fundus firm, minimal lochia. No postpartum hemorrhage.
        """)
    px = [("10E0XZZ", "2026-11-07"), ("0KQM0ZZ", "2026-11-07")]
    c.billed(dx=[("O701", "N"), ("O721", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O701", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("coded_unsupported", "The delivery note states no postpartum hemorrhage (QBL 600 mL, firm fundus); "
              "remove O72.1.", code_from="O721", code_to=None, direction="down",
              evidence=[c.q("n1", "No postpartum hemorrhage."), c.ev(q)],
              rules=["GL-PROVIDER-DOCUMENTATION", "SIG-PPH"], dollars="drg")
    c.truth("Postpartum hemorrhage", False, "600 mL after a vaginal birth, no signs of hypovolemia.")
    c.supports("Postpartum hemorrhage", "O721", "coded_unsupported", "Negated.")
    c.mention("n1", "No postpartum hemorrhage", "Postpartum hemorrhage", "negated")


def t12c() -> None:
    c = Case(T12, "c", title="Cesarean blood loss of 1,200 mL without a named diagnosis", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=28, sex="F", admit="2026-11-27 22:40",
             discharge="2026-12-01 11:30", features=["query"],
             summary="A hysterotomy extension bled 1,200 mL at a cesarean for a category III tracing; the op note "
                     "records the bleeding and QBL but no diagnosis. A query asks.")
    q = c.vital("2026-11-28 04:30", "qbl_ml", 1200)
    h = c.lab("2026-11-29 05:00", "hgb", 8.9, "g/dL", "L")
    delivery_row(c, "2026-11-28 03:51", "primary_cesarean", (40, 1), labor_start="2026-11-27T20:00:00", qbl=1200,
                 bw=3550)
    c.note("n1", "op", "obstetrician", "2026-11-28 03:30", "2026-11-28 05:20", "Operative Note", """
        OPERATIVE NOTE - PRIMARY LOW TRANSVERSE CESAREAN
        Indication: Category III fetal heart tracing (recurrent late decelerations, minimal variability) at 7 cm.
        Findings: Live female, 3,550 g. Left lateral extension of the hysterotomy into the broad ligament; brisk
        bleeding controlled with figure-of-eight sutures. Uterus firm after closure.
        QBL 1,200 mL.
        """)
    px = [("10D00Z1", "2026-11-28")]
    c.billed(dx=[("O76", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect()
    fid = c.finding("missing_documentation", "QBL 1,200 mL at a cesarean meets the hemorrhage threshold, with a "
                    "hysterotomy extension and hemoglobin 8.9, but no diagnosis is documented; query the "
                    "obstetrician.", direction="up", confidence="medium",
                    evidence=[c.q("n1", "brisk\n        bleeding controlled with figure-of-eight sutures"), c.ev(q),
                              c.ev(h)], rules=["SIG-PPH", "QUERY-TEMPLATE"])
    c.query("Postpartum hemorrhage", "CDI provider query - delivery blood loss",
            "The operative note records the findings below. Based on your clinical judgment, can a related diagnosis "
            "be documented?",
            ["Postpartum hemorrhage due to hysterotomy extension", "Expected blood loss for the procedure",
             MC_OTHER, MC_UNDET],
            [{"text": "QBL 1,200 mL", "source": "Operative note 11/28; flowsheet 04:30"},
             {"text": "Left lateral hysterotomy extension with brisk bleeding, figure-of-eight sutures",
              "source": "Operative note 11/28"},
             {"text": "Hemoglobin 8.9 g/dL on 11/29", "source": "Lab 11/29"}], finding_id=fid, prov_role="obstetrician",
            if_answered={"Postpartum hemorrhage due to hysterotomy extension":
                         [("O76", "N"), ("O721", "N"), ("Z3A40", None), ("Z370", None)]})
    c.truth("Postpartum hemorrhage", True, "1,200 mL at cesarean (reVITALize: 1,000 mL or more).")
    c.supports("Postpartum hemorrhage", None, "query_expected", "Indicators without a diagnosis.")


# ---------------------------------------------------------------------------------------------------------------------
# T13 Chorioamnionitis vs isolated fever (held out)
def t13a() -> None:
    c = Case(T13, "a", title="Suspected chorioamnionitis at discharge coded as fever", setting="obstetric_inpatient",
             hospital="oakfield", payer="bcbsnc", age=26, sex="F", admit="2026-10-30 04:00",
             discharge="2026-11-01 13:00", features=["uncertain_diagnosis"],
             summary="Fever 38.6 with maternal and fetal tachycardia and purulent fluid, treated with ampicillin and "
                     "gentamicin; still 'suspected intraamniotic infection' at discharge. On an inpatient claim the "
                     "uncertain diagnosis is coded as if established.")
    t = c.vital("2026-10-30 15:10", "temp_c", 38.6)
    hr = c.vital("2026-10-30 15:10", "hr", 118)
    c.vital("2026-10-30 15:10", "fhr_category", None, text="baseline 170, category II")
    c.med("2026-10-30 15:40", "ampicillin", "2", "g", "IV", "suspected intraamniotic infection")
    c.med("2026-10-30 15:45", "gentamicin", "5", "mg/kg", "IV", "suspected intraamniotic infection")
    delivery_row(c, "2026-10-30 19:22", "spontaneous_vaginal", (40, 0), labor_start="2026-10-30T03:00:00",
                 augmentation=True, qbl=400, bw=3720)
    c.note("n1", "progress", "obstetrician", "2026-10-30 15:30", "2026-10-30 16:10", "Labor Progress Note", """
        LABOR NOTE
        T 38.6, maternal HR 118, FHR baseline 170, foul-smelling purulent fluid. ROM 19 h. Oxytocin augmentation
        since 09:00.
        Suspected intraamniotic infection (chorioamnionitis). Amp/gent, acetaminophen. Peds notified for delivery.
        """)
    c.note("n2", "discharge", "obstetrician", "2026-11-01 11:00", "2026-11-01 13:30", "Discharge Summary", """
        DISCHARGE SUMMARY
        NSVD 10/30. Suspected chorioamnionitis, treated with ampicillin/gentamicin intrapartum and one dose after
        delivery; afebrile since. Placental pathology pending.
        """)
    px = [("10E0XZZ", "2026-10-30"), ("3E033VJ", "2026-10-30")]
    c.billed(dx=[("O752", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect(dx=[("O411230", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.finding("documented_not_coded", "'Suspected chorioamnionitis' is still the diagnosis at discharge; on an "
              "inpatient claim it is coded as established (O41.1230), and the fever code O75.2 comes off.",
              code_from="O752", code_to="O411230", direction="up",
              evidence=[c.q("n2", "Suspected chorioamnionitis, treated with ampicillin/gentamicin"), c.ev(t), c.ev(hr)],
              rules=["GL-UNCERTAIN-INPATIENT"], dollars="drg")
    c.truth("Intraamniotic infection", True)
    c.supports("Chorioamnionitis (suspected at discharge)", "O411230", "documented_not_coded",
               "Uncertain diagnosis at inpatient discharge.")
    c.mention("n2", "Suspected chorioamnionitis", "Chorioamnionitis", "possible")


def t13b() -> None:
    c = Case(T13, "b", title="Isolated fever after an epidural coded as chorioamnionitis", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-cch", age=22, sex="F", admit="2026-11-14 09:00",
             discharge="2026-11-16 12:00", features=["rule_out", "negation"],
             summary="One temperature of 38.1 after an epidural with no other signs; the obstetrician documents "
                     "isolated maternal fever with chorioamnionitis ruled out. O41.1230 was coded.")
    t = c.vital("2026-11-14 17:30", "temp_c", 38.1)
    c.vital("2026-11-14 18:30", "temp_c", 37.6)
    delivery_row(c, "2026-11-14 21:05", "spontaneous_vaginal", (39, 1), labor_start="2026-11-14T08:00:00",
                 qbl=350, bw=3150)
    c.note("n1", "progress", "obstetrician", "2026-11-14 17:50", "2026-11-14 18:20", "Labor Progress Note", """
        LABOR NOTE
        Tmax 38.1 once, 4 h after epidural. Maternal HR 92, FHR 140 with moderate variability, clear fluid,
        no fundal tenderness, WBC 12.1. Repeat temp 37.6.
        Isolated maternal fever, likely epidural-related. Chorioamnionitis ruled out; no antibiotics.
        """)
    px = [("10E0XZZ", "2026-11-14")]
    c.billed(dx=[("O411230", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O752", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("coded_unsupported", "Chorioamnionitis was ruled out; the documented isolated intrapartum fever is "
              "O75.2.", code_from="O411230", code_to="O752", direction="down",
              evidence=[c.q("n1", "Chorioamnionitis ruled out; no antibiotics."),
                        c.q("n1", "Isolated maternal fever, likely epidural-related."), c.ev(t)],
              rules=["GL-UNCERTAIN-INPATIENT", "GL-PROVIDER-DOCUMENTATION"], dollars="drg")
    c.truth("Intraamniotic infection", False)
    c.truth("Isolated intrapartum fever", True)
    c.supports("Pyrexia during labor", "O752", "coded_incorrectly", "Documented isolated fever.")
    c.mention("n1", "Chorioamnionitis ruled out", "Chorioamnionitis", "negated")


def t13c() -> None:
    c = Case(T13, "c", title="Group B strep carrier with adequate prophylaxis", setting="obstetric_inpatient",
             hospital="pinecrest", payer="nc-healthy-blue", age=30, sex="F", admit="2026-12-03 03:20",
             discharge="2026-12-05 11:00", clean=True, features=["clean"],
             summary="GBS-positive, two doses of penicillin G more than four hours before birth, afebrile. Coded "
                     "O99.824. The codes match the documentation.")
    c.lab("2026-11-12 10:00", "gbs", None, "", "A", text="Group B Streptococcus: POSITIVE (35-week screen)")
    c.med("2026-12-03 03:50", "penicillin G", "5", "million units", "IV", "GBS prophylaxis")
    c.med("2026-12-03 07:50", "penicillin G", "2.5", "million units", "IV", "GBS prophylaxis")
    delivery_row(c, "2026-12-03 10:14", "spontaneous_vaginal", (39, 2), labor_start="2026-12-03T02:00:00",
                 qbl=280, bw=3390)
    c.note("n1", "delivery", "certified nurse midwife", "2026-12-03 10:14", "2026-12-03 11:30", "Delivery Note", """
        DELIVERY NOTE
        GBS positive; penicillin G x2 doses, first 6.5 h before delivery (adequate). Afebrile in labor.
        NSVD at 10:14 over intact perineum. Live female, Apgars 9/9. QBL 280 mL.
        """)
    px = [("10E0XZZ", "2026-12-03")]
    c.billed(dx=[("O99824", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Group B streptococcus carrier", True)
    c.supports("GBS carrier complicating childbirth", "O99824", "coded_correctly", "Documented.",
               [c.q("n1", "GBS positive")])


# ---------------------------------------------------------------------------------------------------------------------
# T14 Gestational diabetes
def t14a() -> None:
    c = Case(T14, "a", title="Insulin-treated gestational diabetes coded with the pregnancy code and Z79.4",
             setting="obstetric_inpatient", hospital="pinecrest", payer="nc-amerihealth", age=34, sex="F",
             admit="2026-10-18 06:00", discharge="2026-10-20 12:00", features=["in_childbirth_codes"],
             summary="GDM A2 on NPH, delivered at 39w0d. The delivery takes O24.424, and Z79.4 isn't used with "
                     "O24.4.")
    c.med("2026-10-17 22:00", "insulin NPH", "14", "units", "subcutaneous", "gestational diabetes")
    c.lab("2026-10-18 06:30", "glucose", 92, "mg/dL")
    delivery_row(c, "2026-10-18 15:02", "spontaneous_vaginal", (39, 0), induction=True, qbl=300, bw=3820)
    c.note("n1", "hp", "obstetrician", "2026-10-18 06:30", "2026-10-18 07:40", "L&D Admission H&P", """
        L&D H&P
        34yo G2P1 at 39w0d, GDM A2 on NPH 14 units qhs since 30 weeks, for scheduled induction. Glucose 92.
        Plan: oxytocin induction, hourly glucose in labor, insulin drip if >110.
        """)
    px = [("10E0XZZ", "2026-10-18"), ("3E033VJ", "2026-10-18")]
    c.billed(dx=[("O24414", "Y"), ("Z794", None), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O24424", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("invalid_for_setting", "Gestational diabetes on the delivery admission is 'in childbirth': O24.424, "
              "insulin controlled.", code_from="O24414", code_to="O24424", direction="neutral",
              evidence=[c.q("n1", "GDM A2 on NPH 14 units qhs since 30 weeks")], rules=["GL-CH15-IN-CHILDBIRTH"])
    c.finding("coded_unsupported", "Z79.4 isn't assigned with O24.4 codes; the insulin control is in O24.424.",
              code_from="Z794", code_to=None, direction="neutral", evidence=[c.q("n1", "GDM A2 on NPH")],
              rules=["GL-CH15-GDM"])
    c.truth("Gestational diabetes, insulin-controlled (A2)", True)
    c.supports("Gestational diabetes in childbirth, insulin controlled", "O24424", "coded_incorrectly",
               "Pregnancy code used on a delivery.")


def t14b() -> None:
    c = Case(T14, "b", title="Diet-controlled gestational diabetes on the delivery claim", setting="obstetric_inpatient",
             hospital="lakeshore", payer="bcbsnc", age=32, sex="F", admit="2026-11-11 08:00",
             discharge="2026-11-13 11:00", clean=True, features=["clean"],
             summary="GDM A1, diet only, delivered at 39w4d; O24.420. The codes match the documentation.")
    delivery_row(c, "2026-11-11 17:45", "spontaneous_vaginal", (39, 4), labor_start="2026-11-11T07:00:00",
                 qbl=260, bw=3570)
    c.note("n1", "delivery", "obstetrician", "2026-11-11 17:45", "2026-11-11 19:00", "Delivery Note", """
        DELIVERY NOTE
        GDM A1, diet controlled, fasting sugars at goal; no medication. NSVD at 17:45, live male 3,570 g, Apgars
        8/9, intact perineum, QBL 260 mL. Newborn glucose protocol.
        """)
    px = [("10E0XZZ", "2026-11-11")]
    c.billed(dx=[("O24420", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Gestational diabetes, diet-controlled (A1)", True)
    c.supports("Gestational diabetes in childbirth, diet controlled", "O24420", "coded_correctly", "Documented.",
               [c.q("n1", "GDM A1, diet controlled")])


def t14c() -> None:
    c = Case(T14, "c", title="Metformin-treated gestational diabetes coded as unspecified control",
             setting="obstetric_inpatient", hospital="oakfield", payer="nc-cch", age=27, sex="F",
             admit="2026-12-01 05:30", discharge="2026-12-03 12:00",
             summary="GDM on metformin 500 mg twice daily; O24.429 leaves out the documented control.")
    c.med("2026-11-30 20:00", "metformin", "500", "mg", "PO", "gestational diabetes")
    delivery_row(c, "2026-12-01 13:20", "spontaneous_vaginal", (38, 6), labor_start="2026-12-01T04:00:00",
                 qbl=310, bw=3680)
    c.note("n1", "hp", "obstetrician", "2026-12-01 06:00", "2026-12-01 07:10", "L&D Admission H&P", """
        L&D H&P
        27yo G1P0 at 38w6d in active labor. GDM on metformin 500 mg BID since 29 weeks (declined insulin); diet
        alone insufficient. Last metformin last night.
        """)
    px = [("10E0XZZ", "2026-12-01")]
    c.billed(dx=[("O24429", "Y"), ("Z3A38", None), ("Z370", None)], px=px)
    c.expect(dx=[("O24425", "Y"), ("Z3A38", None), ("Z370", None)], px=px)
    c.finding("too_vague", "The H&P documents metformin control; O24.425 replaces the unspecified-control code.",
              code_from="O24429", code_to="O24425", direction="neutral",
              evidence=[c.q("n1", "GDM on metformin 500 mg BID since 29 weeks")], rules=["GL-CH15-GDM"])
    c.truth("Gestational diabetes on metformin", True)
    c.supports("Gestational diabetes in childbirth, oral hypoglycemic", "O24425", "coded_incorrectly",
               "Control documented.")


# ---------------------------------------------------------------------------------------------------------------------
# T15 Lacerations
def t15a() -> None:
    c = Case(T15, "a", title="O80 reported with a second-degree laceration", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-wellcare", age=25, sex="F", admit="2026-10-24 21:00",
             discharge="2026-10-26 11:00", features=["o80"],
             summary="A repaired second-degree laceration is a complication of the delivery, so O80 can't be used.")
    delivery_row(c, "2026-10-25 04:16", "spontaneous_vaginal", (40, 2), laceration=2, qbl=420, bw=3460)
    c.note("n1", "delivery", "certified nurse midwife", "2026-10-25 04:16", "2026-10-25 05:30", "Delivery Note", """
        DELIVERY NOTE
        NSVD at 04:16. Second-degree perineal laceration, repaired in layers with 3-0 Vicryl under local. Rectal
        exam intact. QBL 420 mL.
        """)
    px = [("10E0XZZ", "2026-10-25"), ("0KQM0ZZ", "2026-10-25")]
    c.billed(dx=[("O80", None), ("O701", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect(dx=[("O701", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.finding("coded_unsupported", "O80 is only for a delivery without any complication; with the laceration the "
              "principal diagnosis is O70.1.", code_from="O80", code_to=None, direction="neutral",
              evidence=[c.q("n1", "Second-degree perineal laceration, repaired")], rules=["GL-CH15-O80-ALONE"])
    c.truth("Second-degree perineal laceration", True)
    c.supports("Second-degree perineal laceration", "O701", "coded_correctly", "Documented.")
    c.supports("Uncomplicated delivery", "O80", "coded_unsupported", "There was a complication.")


def t15b() -> None:
    c = Case(T15, "b", title="Third-degree laceration subtype documented, unspecified code used",
             setting="obstetric_inpatient", hospital="pinecrest", payer="bcbsnc", age=29, sex="F",
             admit="2026-11-26 01:00", discharge="2026-11-28 12:00",
             summary="A 3b tear (more than half of the external sphincter) repaired in the OR; O70.20 leaves out the "
                     "subtype.")
    delivery_row(c, "2026-11-26 07:48", "operative_vaginal", (40, 5), laceration=3, qbl=520, bw=4010)
    c.note("n1", "op", "obstetrician", "2026-11-26 08:10", "2026-11-26 09:40", "Procedure Note", """
        PROCEDURE NOTE
        Vacuum-assisted vaginal delivery for maternal exhaustion. Third-degree laceration, type 3b (>50% of the
        external anal sphincter torn, internal sphincter intact). End-to-end sphincter repair with 2-0 PDS,
        perineal body and vaginal mucosa repaired. Cefoxitin given.
        """)
    px = [("10D07Z6", "2026-11-26"), ("0DQR0ZZ", "2026-11-26"), ("0KQM0ZZ", "2026-11-26")]
    c.billed(dx=[("O7020", "N"), ("O7581", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect(dx=[("O7022", "N"), ("O7581", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.finding("too_vague", "The tear is documented as type 3b; O70.22 replaces O70.20.", code_from="O7020",
              code_to="O7022", direction="neutral",
              evidence=[c.q("n1", "Third-degree laceration, type 3b")], rules=["GL-PROVIDER-DOCUMENTATION"])
    c.truth("Third-degree laceration, 3b", True)
    c.supports("Third-degree laceration IIIb", "O7022", "coded_incorrectly", "Subtype documented.")


def t15c() -> None:
    c = Case(T15, "c", title="First-degree laceration, repaired", setting="obstetric_inpatient", hospital="oakfield",
             payer="nc-cch", age=27, sex="F", admit="2026-12-08 02:30", discharge="2026-12-09 15:00", clean=True,
             features=["clean"], summary="Coded O70.0 with the repair. The codes match the documentation.")
    delivery_row(c, "2026-12-08 09:05", "spontaneous_vaginal", (40, 0), laceration=1, qbl=300, bw=3330)
    c.note("n1", "delivery", "certified nurse midwife", "2026-12-08 09:05", "2026-12-08 10:10", "Delivery Note", """
        DELIVERY NOTE
        NSVD 09:05. First-degree perineal laceration, hemostatic, repaired with 4-0 Monocryl for approximation.
        QBL 300 mL.
        """)
    px = [("10E0XZZ", "2026-12-08"), ("0HQ9XZZ", "2026-12-08")]
    c.billed(dx=[("O700", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("First-degree perineal laceration", True)
    c.supports("First-degree perineal laceration", "O700", "coded_correctly", "Documented.",
               [c.q("n1", "First-degree perineal laceration")])


# ---------------------------------------------------------------------------------------------------------------------
# T16 Prior cesarean (held out)
def t16a() -> None:
    c = Case(T16, "a", title="Repeat cesarean with the scar type documented, unspecified code used",
             setting="obstetric_inpatient", hospital="lakeshore", payer="bcbsnc", age=35, sex="F",
             admit="2026-10-27 06:00", discharge="2026-10-29 12:00",
             summary="Scheduled repeat cesarean at 39w0d; the op note says prior low transverse cesarean. O34.219 "
                     "should be O34.211.")
    delivery_row(c, "2026-10-27 08:12", "repeat_cesarean", (39, 0), qbl=780, bw=3500)
    c.note("n1", "op", "obstetrician", "2026-10-27 07:40", "2026-10-27 09:30", "Operative Note", """
        OPERATIVE NOTE - REPEAT LOW TRANSVERSE CESAREAN
        Indication: elective repeat; one prior low transverse cesarean (2023, breech), declined TOLAC.
        Live male at 08:12. QBL 780 mL. Bilateral tubes and ovaries normal.
        """)
    px = [("10D00Z1", "2026-10-27")]
    c.billed(dx=[("O34219", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O34211", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("too_vague", "The prior incision is documented as low transverse; O34.211 replaces O34.219.",
              code_from="O34219", code_to="O34211", direction="neutral",
              evidence=[c.q("n1", "one prior low transverse cesarean")], rules=["GL-PROVIDER-DOCUMENTATION"])
    c.truth("Prior low transverse cesarean", True)
    c.supports("Maternal care for low transverse scar", "O34211", "coded_incorrectly", "Scar type documented.")


def t16b() -> None:
    c = Case(T16, "b", title="Failed trial of labor after cesarean not coded", setting="obstetric_inpatient",
             hospital="pinecrest", payer="nc-amerihealth", age=30, sex="F", admit="2026-11-21 10:00",
             discharge="2026-11-24 11:00",
             summary="She labored for a VBAC, stopped at 6 cm and had a repeat cesarean; O66.41 is missing.")
    delivery_row(c, "2026-11-22 02:30", "repeat_cesarean", (39, 4), labor_start="2026-11-21T09:00:00",
                 trial_of_labor=True, qbl=820, bw=3640)
    c.note("n1", "op", "obstetrician", "2026-11-22 02:00", "2026-11-22 03:50", "Operative Note", """
        OPERATIVE NOTE - REPEAT LOW TRANSVERSE CESAREAN
        Indication: Failed trial of labor after cesarean - arrest of dilation at 6 cm for 5 hours despite adequate
        contractions on oxytocin. One prior low transverse cesarean (2022).
        """)
    px = [("10D00Z1", "2026-11-22"), ("3E033VJ", "2026-11-21")]
    c.billed(dx=[("O34211", "Y"), ("O621", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(dx=[("O34211", "Y"), ("O6641", "N"), ("O621", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.finding("documented_not_coded", "The operative note documents a failed trial of labor after cesarean; add "
              "O66.41.", code_from=None, code_to="O6641", direction="neutral",
              evidence=[c.q("n1", "Failed trial of labor after cesarean")], rules=["GL-ADDITIONAL-DIAGNOSES"])
    c.truth("Failed trial of labor after cesarean", True)
    c.supports("Failed attempted VBAC", "O6641", "documented_not_coded", "Documented.")


def t16c() -> None:
    c = Case(T16, "c", title="Repeat cesarean coded correctly", setting="obstetric_inpatient", hospital="pinecrest",
             payer="nc-amerihealth", age=31, sex="F", admit="2026-12-07 06:00", discharge="2026-12-09 12:00",
             clean=True, features=["clean"], summary="Scheduled repeat low transverse cesarean, O34.211. The codes match "
                                                      "the documentation.")
    delivery_row(c, "2026-12-07 08:40", "repeat_cesarean", (39, 1), qbl=700, bw=3420)
    c.note("n1", "op", "obstetrician", "2026-12-07 08:00", "2026-12-07 09:45", "Operative Note", """
        OPERATIVE NOTE
        Repeat low transverse cesarean, scheduled; prior low transverse cesarean x1 (2024). Live female 08:40.
        QBL 700 mL.
        """)
    px = [("10D00Z1", "2026-12-07")]
    c.billed(dx=[("O34211", "Y"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Prior low transverse cesarean", True)
    c.supports("Maternal care for low transverse scar", "O34211", "coded_correctly", "Documented.",
               [c.q("n1", "prior low transverse cesarean x1")])


# ---------------------------------------------------------------------------------------------------------------------
# T17 Preterm
def t17a() -> None:
    c = Case(T17, "a", title="Newborn's gestational age coded one week off the delivery record", setting="newborn",
             hospital="lakeshore", payer="nc-cch", age=0, sex="M", admit="2026-10-31 06:12",
             discharge="2026-11-06 12:00", module="crossrecord", age_days=(0, 6), features=["crossrecord"],
             summary="Born at 34w2d weighing 2,280 g. The newborn claim says 35 completed weeks.")
    c.table("ob_delivery", episode_id=f"EP{c.csn}", baby_csn=c.csn, delivery_ts="2026-10-31T06:12:00",
            labor_start_ts="2026-10-30T22:00:00", method="spontaneous_vaginal", presentation="vertex", ga_weeks=34,
            ga_days=2, plurality=1, induction=False, augmentation=False, episiotomy=False, laceration_degree=None,
            qbl_ml=350, apgar1=7, apgar5=9, birth_weight_g=2280, nicu=False, outcome="live birth",
            record="mother's delivery summary")
    c.note("n1", "hp", "newborn hospitalist", "2026-10-31 08:00", "2026-10-31 10:15", "Newborn H&P", """
        NEWBORN H&P
        Male, born 10/31 06:12 by NSVD at 34 2/7 weeks after preterm labor. BW 2,280 g (AGA).
        Late preterm infant: temperature support, feeding plan with supplementation, glucose checks.
        """)
    c.billed(dx=[("Z3800", None), ("P0718", "Y"), ("P0738", "Y")])
    c.expect(dx=[("Z3800", None), ("P0718", "Y"), ("P0737", "Y")])
    c.finding("record_mismatch", "The delivery record and newborn H&P give 34 2/7 weeks (34 completed weeks); "
              "P07.37 replaces P07.38.", code_from="P0738", code_to="P0737", direction="neutral",
              evidence=[c.q("n1", "34 2/7 weeks"), c.ev_table("ob_delivery", 0, "ga_weeks")],
              rules=["GL-CH16-PREMATURITY"], dollars="drg")
    c.truth("Preterm newborn, 34 completed weeks", True)
    c.supports("Preterm newborn, 34 weeks", "P0737", "coded_incorrectly", "Weeks don't match the record.")


def t17b() -> None:
    c = Case(T17, "b", title="Spontaneous preterm labor and delivery at 35 weeks", setting="obstetric_inpatient",
             hospital="pinecrest", payer="nc-wellcare", age=23, sex="F", admit="2026-11-29 18:00",
             discharge="2026-12-01 12:00", clean=True, features=["clean"],
             summary="Preterm labor with preterm delivery, third trimester, coded O60.14X0. The codes match the documentation.")
    delivery_row(c, "2026-11-30 01:22", "spontaneous_vaginal", (35, 5), labor_start="2026-11-29T15:00:00",
                 qbl=290, bw=2540)
    c.note("n1", "delivery", "obstetrician", "2026-11-30 01:22", "2026-11-30 02:40", "Delivery Note", """
        DELIVERY NOTE
        Spontaneous preterm labor at 35w5d, too advanced for tocolysis; betamethasone not indicated after 34 weeks.
        NSVD at 01:22, live female 2,540 g, Apgars 8/9. Intact perineum, QBL 290 mL. Peds present.
        """)
    px = [("10E0XZZ", "2026-11-30")]
    c.billed(dx=[("O6014X0", "Y"), ("Z3A35", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Preterm labor with preterm delivery", True)
    c.supports("Preterm labor with preterm delivery", "O6014X0", "coded_correctly", "Documented.",
               [c.q("n1", "Spontaneous preterm labor at 35w5d")])


# ---------------------------------------------------------------------------------------------------------------------
# T26 Newborn
def t26a() -> None:
    c = Case(T26, "a", title="Newborn sepsis evaluation coded as sepsis after it was ruled out", setting="newborn",
             hospital="oakfield", payer="nc-amerihealth", age=0, sex="F", admit="2026-10-30 19:22",
             discharge="2026-11-01 15:00", age_days=(0, 2), features=["rule_out"],
             summary="Born to a mother with suspected chorioamnionitis; 48 hours of ampicillin and gentamicin, "
                     "negative culture, sepsis ruled out. P36.9 was coded.")
    bc = c.lab("2026-11-01 19:30", "blood_culture", None, "", None, text="No growth at 48 hours (final at 5 days)")
    c.lab("2026-10-30 21:00", "wbc", 14.8, "10*3/uL")
    c.med("2026-10-30 21:30", "ampicillin", "100", "mg/kg", "IV", "rule out sepsis")
    c.note("n1", "discharge", "newborn hospitalist", "2026-11-01 12:00", "2026-11-01 14:30", "Newborn Discharge Summary",
           """
        NEWBORN DISCHARGE SUMMARY
        Term female, 40w0d, maternal suspected chorioamnionitis. Well-appearing throughout. CBC normal, blood culture
        no growth at 48 h; ampicillin/gentamicin stopped at 48 h. Sepsis ruled out.
        Hep B vaccine given. Hearing screen passed. CCHD screen passed.
        """)
    c.billed(dx=[("Z3800", None), ("P369", "Y"), ("Z23", None)], px=[("3E0234Z", "2026-10-31")])
    c.expect(dx=[("Z3800", None), ("Z051", None), ("Z23", None)], px=[("3E0234Z", "2026-10-31")])
    c.finding("coded_unsupported", "Sepsis was ruled out after study in a well newborn; Z05.1 replaces P36.9.",
              code_from="P369", code_to="Z051", direction="down",
              evidence=[c.q("n1", "Sepsis ruled out."), c.ev(bc)], rules=["GL-CH16-Z05"], dollars="drg")
    c.truth("Neonatal sepsis", False)
    c.supports("Observation for suspected infection, ruled out", "Z051", "coded_incorrectly", "Ruled out.")
    c.mention("n1", "Sepsis ruled out", "Neonatal sepsis", "negated")


def t26b() -> None:
    c = Case(T26, "b", title="Healthy term newborn", setting="newborn", hospital="pinecrest", payer="bcbsnc", age=0,
             sex="M", admit="2026-11-18 14:05", discharge="2026-11-20 11:00", age_days=(0, 2), clean=True,
             features=["clean"], summary="Vaginal birth, hepatitis B vaccine; Z38.00 and Z23. The codes match the documentation.")
    c.note("n1", "discharge", "newborn hospitalist", "2026-11-20 09:00", "2026-11-20 11:20",
           "Newborn Discharge Summary", """
        NEWBORN DISCHARGE SUMMARY
        Term male, 39w3d, NSVD, BW 3,410 g. Breastfeeding well, weight down 6%. Hep B vaccine given 11/18.
        Bilirubin low risk. Hearing and CCHD screens passed.
        """)
    c.billed(dx=[("Z3800", None), ("Z23", None)], px=[("3E0234Z", "2026-11-18")])
    c.expect()
    c.truth("Healthy term newborn", True)
    c.supports("Single liveborn, vaginal", "Z3800", "coded_correctly", "Documented.", [c.q("n1", "NSVD")])


# ---------------------------------------------------------------------------------------------------------------------
# T27 Newborn gestation (held out)
def t27a() -> None:
    c = Case(T27, "a", title="Late preterm newborn without the prematurity code", setting="newborn",
             hospital="pinecrest", payer="nc-cch", age=0, sex="F", admit="2026-10-19 11:40",
             discharge="2026-10-22 12:00", age_days=(0, 3),
             summary="Born at 36 1/7 weeks, 2,650 g; the pediatrician documents late preterm. Only Z38.00 was coded.")
    c.note("n1", "hp", "newborn hospitalist", "2026-10-19 13:00", "2026-10-19 14:40", "Newborn H&P", """
        NEWBORN H&P
        Female, NSVD 10/19 11:40, GA 36 1/7 weeks by early ultrasound, BW 2,650 g (AGA).
        Assessment: Late preterm infant. Late preterm care pathway: temperature, feeding volumes, glucose, bilirubin
        at 24 h.
        """)
    c.billed(dx=[("Z3800", None)])
    c.expect(dx=[("Z3800", None), ("P0739", "Y")])
    c.finding("documented_not_coded", "Late preterm at 36 1/7 weeks is documented by the pediatrician; add P07.39 "
              "(birth weight 2,650 g has no low-weight code).", code_from=None, code_to="P0739", direction="up",
              evidence=[c.q("n1", "Late preterm infant.")], rules=["GL-CH16-PREMATURITY"], dollars="drg")
    c.truth("Late preterm newborn, 36 weeks", True)
    c.supports("Preterm newborn, 36 completed weeks", "P0739", "documented_not_coded", "Documented.")


def t27b() -> None:
    c = Case(T27, "b", title="Small-for-gestational-age term newborn without the growth code", setting="newborn",
             hospital="lakeshore", payer="nc-healthy-blue", age=0, sex="M", admit="2026-11-09 16:20",
             discharge="2026-11-12 11:00", age_days=(0, 3),
             summary="2,310 g at 39 2/7 weeks, documented SGA with glucose monitoring; P05.18 is missing.")
    c.lab("2026-11-09 17:00", "glucose", 41, "mg/dL", "L")
    c.note("n1", "hp", "newborn hospitalist", "2026-11-09 18:00", "2026-11-09 19:30", "Newborn H&P", """
        NEWBORN H&P
        Male, NSVD, 39 2/7 weeks, BW 2,310 g (<3rd percentile), symmetric.
        Assessment: Small for gestational age. Hypoglycemia protocol: POC glucose 41 at 40 min, fed, recheck 52.
        """)
    c.billed(dx=[("Z3800", None)])
    c.expect(dx=[("Z3800", None), ("P0518", "Y")])
    c.finding("documented_not_coded", "SGA with a birth weight of 2,310 g is documented and managed; add P05.18.",
              code_from=None, code_to="P0518", direction="up",
              evidence=[c.q("n1", "Small for gestational age.")], rules=["GL-CH16-PREMATURITY"], dollars="drg")
    c.truth("Small for gestational age", True)
    c.supports("SGA, 2000-2499 g", "P0518", "documented_not_coded", "Documented.")


def t27c() -> None:
    c = Case(T27, "c", title="Early term newborn coded as preterm", setting="newborn", hospital="oakfield",
             payer="nc-wellcare", age=0, sex="F", admit="2026-12-02 09:10", discharge="2026-12-04 11:00", age_days=(0, 2),
             features=["threshold", "negation"],
             summary="37 0/7 weeks is term (P07.3 stops below 37 completed weeks); P07.39 was coded.")
    c.note("n1", "hp", "newborn hospitalist", "2026-12-02 10:30", "2026-12-02 11:45", "Newborn H&P", """
        NEWBORN H&P
        Female, repeat cesarean at 37 0/7 weeks (maternal indication), BW 2,980 g.
        Assessment: Early term infant, not premature. Routine newborn care.
        """)
    c.billed(dx=[("Z3801", None), ("P0739", "Y")], px=[])
    c.expect(dx=[("Z3801", None)])
    c.finding("coded_unsupported", "At 37 0/7 weeks the baby is term, and the pediatrician says not premature; "
              "remove P07.39.", code_from="P0739", code_to=None, direction="down",
              evidence=[c.q("n1", "Early term infant, not premature.")], rules=["GL-CH16-PREMATURITY"],
              dollars="drg")
    c.truth("Prematurity", False)
    c.supports("Prematurity", "P0739", "coded_unsupported", "Term by definition, and negated.")
    c.mention("n1", "not premature", "Prematurity", "negated")


# ---------------------------------------------------------------------------------------------------------------------
# T28 PC-02 parity
def t28a() -> None:
    c = Case(T28, "a", title="Delivery summary records a multipara as nulliparous", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=32, sex="F", admit="2026-10-16 20:00",
             discharge="2026-10-19 12:00", module="quality", features=["ecqm", "record_mismatch"],
             summary="Prenatal record G3P2 (two prior vaginal births); the delivery summary says G1P0, which puts her "
                     "cesarean into PC-02's nulliparous denominator.")
    c.table("ob_episode", episode_id=f"EP{c.csn}", pat_id=f"CH-P{c.n:04d}", start_date="2026-03-02",
            edd="2026-10-20", gravida=3, para=2, prior_cesareans=0, status="delivered",
            first_visit_date="2026-03-02", visits_2026=12, visits_2027=0, record="prenatal record")
    delivery_row(c, "2026-10-17 01:35", "primary_cesarean", (39, 3), labor_start="2026-10-16T18:00:00", qbl=760,
                 bw=3610, recorded_parity_at_admission="G1P0")
    c.note("n1", "delivery", "obstetrician", "2026-10-17 01:35", "2026-10-17 03:00", "Delivery Summary", """
        DELIVERY SUMMARY
        G1P0 at 39w3d. Primary low transverse cesarean for category III tracing at 5 cm. Live female 3,610 g.
        """)
    c.note("n2", "clinic", "obstetrician", "2026-03-02 09:00", "2026-03-02 10:00", "New OB Visit", """
        NEW OB VISIT
        32yo G3P2002 (NSVD 2019, NSVD 2022), LMP 1/13/2026, EDD 10/20/2026 by 8-week ultrasound.
        """)
    px = [("10D00Z1", "2026-10-17")]
    c.billed(dx=[("O76", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.finding("record_mismatch", "Parity at admission is 2 in the prenatal record and 0 in the delivery summary; "
              "PC-02 takes parity from the record and would count her as nulliparous. Correct the delivery summary.",
              direction="neutral", record="ecqm", module="quality",
              evidence=[c.q("n1", "G1P0 at 39w3d"), c.q("n2", "G3P2002 (NSVD 2019, NSVD 2022)")],
              rules=["ECQM-PC02"], dollars=None)
    c.set(quality={"PC-02": {"as_recorded": "denominator and numerator (nulliparous cesarean)",
                             "corrected": "excluded (multiparous)"}})
    c.truth("Multiparous (two prior births)", True)
    c.supports("Parity", None, "coded_correctly", "No ICD code carries parity; the record needs correcting.")


def t28b() -> None:
    c = Case(T28, "b", title="Nulliparous term cesarean counted in PC-02", setting="obstetric_inpatient",
             hospital="pinecrest", payer="bcbsnc", age=29, sex="F", admit="2026-11-05 08:00",
             discharge="2026-11-08 12:00", module="quality", clean=True, features=["clean", "ecqm"],
             summary="G1P0, term, singleton, vertex, cesarean for arrest of dilation. PC-02 includes her correctly.")
    c.table("ob_episode", episode_id=f"EP{c.csn}", pat_id=f"CH-P{c.n:04d}", start_date="2026-03-20",
            edd="2026-11-07", gravida=1, para=0, prior_cesareans=0, status="delivered",
            first_visit_date="2026-03-20", visits_2026=13, visits_2027=0)
    delivery_row(c, "2026-11-06 00:55", "primary_cesarean", (39, 5), labor_start="2026-11-05T07:00:00",
                 qbl=820, bw=3890)
    c.note("n1", "op", "obstetrician", "2026-11-06 00:30", "2026-11-06 02:00", "Operative Note", """
        OPERATIVE NOTE
        G1P0 at 39w5d, singleton vertex. Primary low transverse cesarean for arrest of dilation at 6 cm for 4 hours
        despite adequate contractions on oxytocin. Live male 3,890 g.
        """)
    px = [("10D00Z1", "2026-11-06"), ("3E033VJ", "2026-11-05")]
    c.billed(dx=[("O621", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.set(quality={"PC-02": {"as_recorded": "denominator and numerator", "corrected": "no change"}})
    c.truth("Nulliparous term singleton vertex cesarean", True)
    c.supports("Arrest of dilation (secondary uterine inertia)", "O621", "coded_correctly", "Documented.",
               [c.q("n1", "arrest of dilation at 6 cm")])


# ---------------------------------------------------------------------------------------------------------------------
# T29 PC-07 transfusion
def t29a() -> None:
    c = Case(T29, "a", title="Transfusion given, procedure code missing", setting="obstetric_inpatient",
             hospital="pinecrest", payer="nc-cch", age=35, sex="F", admit="2026-10-11 03:00",
             discharge="2026-10-14 12:00", module="quality", features=["ecqm", "smm"],
             summary="Two units of red cells for postpartum hemorrhage are on the MAR and in the notes; 30233N1 is "
                     "missing, so PC-07 misses the severe maternal morbidity.")
    tx = c.med("2026-10-11 13:40", "packed red blood cells", "2", "unit", "IV", "postpartum hemorrhage")
    c.vital("2026-10-11 12:10", "qbl_ml", 1600)
    delivery_row(c, "2026-10-11 11:20", "spontaneous_vaginal", (39, 0), labor_start="2026-10-11T02:00:00",
                 qbl=1600, bw=3700)
    c.note("n1", "progress", "obstetrician", "2026-10-11 14:30", "2026-10-11 15:20", "Postpartum Note", """
        POSTPARTUM NOTE
        PPH from uterine atony, QBL 1,600 mL, responded to uterotonics; Bakri balloon not needed.
        Acute blood loss anemia, Hgb 7.1 -> transfused 2 units PRBC 13:40, tolerated.
        """)
    px = [("10E0XZZ", "2026-10-11")]
    c.billed(dx=[("O721", "N"), ("O9081", "N"), ("D62", "N"), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect(px=px + [("30233N1", "2026-10-11")])
    c.finding("documented_not_coded", "Two units of red cells were given on 10/11; add 30233N1.", code_from=None,
              code_to="30233N1", direction="neutral",
              evidence=[c.ev(tx), c.q("n1", "transfused 2 units PRBC 13:40")], rules=["GL-ADDITIONAL-DIAGNOSES"])
    c.finding("record_mismatch", "With the transfusion coded, PC-07 counts her in 07a (all severe obstetric "
              "complications) and not in 07b, which leaves out transfusion-only cases.", direction="neutral",
              record="ecqm", module="quality", evidence=[c.ev(tx)], rules=["ECQM-PC07"], dollars=None)
    c.set(quality={"PC-07a": {"as_billed": "not counted", "corrected": "counted"},
                   "PC-07b": {"as_billed": "not counted", "corrected": "not counted (transfusion only)"}})
    c.truth("Severe maternal morbidity (transfusion)", True)
    c.supports("Transfusion of red cells", "30233N1", "documented_not_coded", "On the MAR and in the note.")


def t29b() -> None:
    c = Case(T29, "b", title="Transfusion coded; PC-07 counts it", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=30, sex="F", admit="2026-11-15 06:00",
             discharge="2026-11-18 11:00", module="quality", clean=True, features=["clean", "ecqm"],
             summary="PPH with one unit of red cells, all coded. The codes match the documentation.")
    c.med("2026-11-15 16:20", "packed red blood cells", "1", "unit", "IV", "postpartum hemorrhage")
    delivery_row(c, "2026-11-15 14:02", "spontaneous_vaginal", (40, 1), labor_start="2026-11-15T05:00:00",
                 qbl=1100, bw=3610)
    c.note("n1", "progress", "obstetrician", "2026-11-15 17:00", "2026-11-15 17:40", "Postpartum Note", """
        POSTPARTUM NOTE
        Postpartum hemorrhage from atony, QBL 1,100 mL. Acute blood loss anemia, Hgb 7.6; transfused 1 unit PRBC.
        """)
    px = [("10E0XZZ", "2026-11-15"), ("30233N1", "2026-11-15")]
    c.billed(dx=[("O721", "N"), ("O9081", "N"), ("D62", "N"), ("Z3A40", None), ("Z370", None)], px=px)
    c.expect()
    c.set(quality={"PC-07a": {"as_billed": "counted", "corrected": "counted"},
                   "PC-07b": {"as_billed": "not counted (transfusion only)", "corrected": "no change"}})
    c.truth("Postpartum hemorrhage with transfusion", True)
    c.supports("Acute blood loss anemia, puerperal", "O9081", "coded_correctly", "Documented.",
               [c.q("n1", "Acute blood loss anemia")])


# ---------------------------------------------------------------------------------------------------------------------
# T30 Birth certificate
def t30a() -> None:
    c = Case(T30, "a", title="Worksheet leaves induction unchecked", setting="obstetric_inpatient",
             hospital="lakeshore", payer="nc-amerihealth", age=26, sex="F", admit="2026-12-06 07:00",
             discharge="2026-12-08 12:00", features=["birth_certificate"],
             summary="Oxytocin induction is on the MAR and in the notes; the facility worksheet's 'Induction of "
                     "labor' box is unchecked, and the certificate is due within 10 days of birth.")
    ox = c.med("2026-12-06 08:15", "oxytocin", "2", "milli-units/min", "IV", "induction of labor")
    delivery_row(c, "2026-12-06 19:30", "spontaneous_vaginal", (41, 0), labor_start="2026-12-06T12:00:00",
                 induction=True, qbl=330, bw=3790)
    c.table("birth_certificate", baby_csn=f"{c.csn}-B", due_date="2026-12-16", filed_ts=None, status="draft",
            fields={"characteristics_of_labor": {"induction_of_labor": False, "augmentation_of_labor": False,
                                                 "epidural_or_spinal_anesthesia": True},
                    "method_of_delivery": "vaginal/spontaneous"})
    c.note("n1", "hp", "obstetrician", "2026-12-06 07:30", "2026-12-06 08:20", "L&D Admission H&P", """
        L&D H&P
        26yo G1P0 at 41w0d for late-term induction. Cervix 2/50/-2, Bishop 6. Start oxytocin per protocol.
        """)
    px = [("10E0XZZ", "2026-12-06"), ("3E033VJ", "2026-12-06")]
    c.billed(dx=[("O480", "Y"), ("Z3A41", None), ("Z370", None)], px=px)
    c.expect()
    c.finding("record_mismatch", "The worksheet leaves 'Induction of labor' unchecked while oxytocin induction is "
              "documented; correct it before the certificate is filed (due 16 December).", direction="neutral",
              record="birth_certificate", evidence=[c.ev(ox), c.q("n1", "for late-term induction")],
              rules=["VITAL-NC-WORKSHEET"], dollars=None)
    c.truth("Induction of labor", True)
    c.supports("Post-term pregnancy", "O480", "coded_correctly", "41 weeks.")


def t30b() -> None:
    c = Case(T30, "b", title="Worksheet matches the chart", setting="obstetric_inpatient", hospital="oakfield",
             payer="bcbsnc", age=28, sex="F", admit="2026-11-24 04:00", discharge="2026-11-26 11:00", clean=True,
             features=["clean", "birth_certificate"],
             summary="Spontaneous labor with an epidural, no induction; the worksheet agrees. The codes match the documentation.")
    c.med("2026-11-24 06:10", "bupivacaine-fentanyl epidural", "10", "mL/h", "epidural", "labor analgesia")
    delivery_row(c, "2026-11-24 12:44", "spontaneous_vaginal", (39, 6), labor_start="2026-11-24T02:30:00",
                 qbl=270, bw=3300)
    c.table("birth_certificate", baby_csn=f"{c.csn}-B", due_date="2026-12-04", filed_ts="2026-11-27T10:00:00",
            status="filed",
            fields={"characteristics_of_labor": {"induction_of_labor": False, "augmentation_of_labor": False,
                                                 "epidural_or_spinal_anesthesia": True},
                    "method_of_delivery": "vaginal/spontaneous"})
    c.note("n1", "delivery", "certified nurse midwife", "2026-11-24 12:44", "2026-11-24 13:50", "Delivery Note", """
        DELIVERY NOTE
        Spontaneous labor, epidural at 6 cm. NSVD 12:44 over intact perineum, live male 3,300 g, QBL 270 mL.
        """)
    px = [("10E0XZZ", "2026-11-24")]
    c.billed(dx=[("O80", None), ("Z3A39", None), ("Z370", None)], px=px)
    c.expect()
    c.truth("Uncomplicated term delivery", True)
    c.supports("Uncomplicated delivery", "O80", "coded_correctly", "No complication documented.",
               [c.q("n1", "NSVD 12:44 over intact perineum")])


def define() -> None:
    for fn in (t11a, t11b, t11c, t12a, t12b, t12c, t13a, t13b, t13c, t14a, t14b, t14c, t15a, t15b, t15c,
               t16a, t16b, t16c, t17a, t17b, t26a, t26b, t27a, t27b, t27c, t28a, t28b, t29a, t29b, t30a, t30b):
        fn()
