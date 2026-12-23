"""c4-clinic: Stanley Bernhard's (Patient 360 Z1001644) follow-up after his sepsis stay (c1), at a Contoso Health Medical
Group primary care clinic in Winston-Salem (fictional clinic name), UnitedHealthcare Medicare Advantage, Monday 14
December 2026 (Simulated)."""
from __future__ import annotations

from casekit import CASES, Chart, T, find_turn, money, note_text, parse_turns, span, transcript_doc
from c1 import PATIENT, PROBLEMS
from org import CLINIC
from pricing import pfs

CASE_ID = "c4-clinic"
DIR = CASES / CASE_ID
CSN = "9100000004"
NEPH_CSN = "9100000007"
LAB_CSN = "9100000012"
PAT = "Z1001644"
EPISODE = "EP1001644"
HOSP = "pinecrest"
PAYER = "ma-uhc"
PCP = "prov-abernethy-c"
NEPH = "prov-rahimi-f"
VISIT_START, VISIT_END = "2026-12-14T08:45:00", "2026-12-14T09:58:00"

NOTES = [
    ("c4-n01", NEPH_CSN, "01-nephrology-consult-2025.txt", "consult", NEPH, "2025-10-20T14:00:00",
     "2025-10-20T16:22:00", "signed", "Nephrology new patient consultation"),
    ("c4-n02", CSN, "02-office-visit-draft.txt", "clinic", PCP, "2026-12-14T09:20:00", None, "unsigned",
     "Office visit note (draft, pended)"),
]

TRANSCRIPT = """
09:21:04 dr | Good morning, Mr. Bernhard. How have you been since you got home from the hospital?
09:21:09 pt | Better, Dr. Abernethy. The cough is about gone and I finished those antibiotic pills on the Saturday after
  Thanksgiving.
09:21:18 dr | Good. Any fevers or chills since then?
09:21:21 pt | None. My wife checks me every night whether I like it or not.
09:21:26 dr | And your sugars on the lower insulin dose?
09:21:30 pt | Between 120 and 160 in the mornings. No lows. Denise wrote them all down, here.
09:21:37 dr | Thank you. Your A1c this morning is 4.9, up from 4.5 in July. That's safer for you; a number that low on
  insulin worried the hospital team and me.
09:21:49 pt | The doctors in Boston never said it was too low.
09:21:53 dr | With your kidneys, insulin stays in your body longer, so the same dose works harder. Let's keep the ten units
  twice a day.
09:22:01 pt | The kidney doctor up there said the same kind of thing. Dr. Rahimi.
09:22:06 dr | Your nephrologist in Boston?
09:22:08 pt | Yes. The kidney doctor in Boston said my kidneys were at stage four, and he wanted me to see somebody down
  here. I haven't heard back about the appointment.
09:22:20 dr | I'll check on that referral today. Your kidney number this morning is close to where it was before the
  hospital. We'll keep an eye on it together.
09:22:28 pt | He said no Advil or Aleve, so I don't take them.
09:22:33 dr | Good, that's important. Anything else going on?
09:22:37 pt | Well, my ankles have been swelling. About three weeks now. By the end of the day my shoes are tight and
  there's a line from my socks.
09:22:49 dr | Both ankles?
09:22:51 pt | Both. Worse in the evening, better in the morning.
09:22:56 dr | Any shortness of breath?
09:22:59 pt | Going up the stairs to my bedroom I have to stop halfway and catch my breath. That's new since maybe
  October. I used to go straight up.
09:23:10 dr | Do you get short of breath lying flat?
09:23:13 pt | I've been sleeping on two pillows the last couple of weeks. I thought it was my back.
09:23:20 dr | Any chest pain or pressure, like your angina used to feel?
09:23:23 pt | No, no chest pain. I haven't used the spray all year.
09:23:26 dr | Have you noticed your weight going up?
09:23:29 pt | My pants are a little tighter. I figured it was Denise's cooking.
09:23:34 dr | You're about six pounds up from September. Let me take a look. Can you slip your shoes off for me? I'll do
  your foot check while we're at it.
09:24:02 dr | When I press here above the ankle it leaves a dent for a few seconds. That's on both sides. Feeling on the
  bottom of your feet is fine with the monofilament, and your pulses are good.
09:24:30 dr | Take some deep breaths for me. Your lungs sound clear today, and the crackles from the pneumonia are gone.
  Your heart is regular.
09:25:05 pt | Is it my kidneys? Is that why I'm swelling?
09:25:10 dr | It could be a few things, the kidneys, the heart, the fluids you got in the hospital, or a side effect of
  the amlodipine. I don't want to guess. I'd like to check a blood test called a BNP, which looks at strain on the
  heart, and get an ultrasound of your heart, an echocardiogram.
09:25:31 pt | Okay. Is it serious?
09:25:34 dr | Most of the time it's something we can manage with medicines. If you get short of breath at rest, have
  chest pain, or the swelling goes up past your knees, I want you to call us or go to the emergency room.
09:25:50 pt | All right.
09:25:52 dr | Let's keep your medicines the same for now and cut down on salt. When we have the heart test back we may
  change things.
09:26:04 pt | No ham at Christmas, then.
09:26:07 dr | Maybe a small slice. Have you had your eye exam this year?
09:26:11 pt | Not since we moved.
09:26:13 dr | I'll put in a referral. Any refills you need?
09:26:16 pt | The insulin, I'm on my last pen.
09:26:19 dr | I'll send that in at the new dose. The lab will add the BNP to your blood from this morning, and the front
  desk will set up the echo and chase the kidney appointment. We'll call you with the results.
09:26:30 pt | Thank you, doctor.
09:26:32 dr | You're welcome. Let's see you back in three months, or sooner once we have the results.
"""


def chart() -> tuple[Chart, Chart, Chart]:
    c = Chart(CSN)
    c.vitals([T("2026-12-14 09:10"), T("2026-12-14 09:40")],
             sbp=([("2026-12-14 09:10", 136)], 0), dbp=([("2026-12-14 09:10", 80)], 0), hr=([("2026-12-14 09:10", 78)], 0),
             rr=([("2026-12-14 09:10", 16)], 0), spo2=([("2026-12-14 09:10", 96)], 0), seed=404,
             pins={"2026-12-14 09:10": {"sbp": 136, "dbp": 80, "hr": 78, "rr": 16, "spo2": 96, "temp_c": 36.6},
                   "2026-12-14 09:40": {"sbp": 134, "dbp": 78, "hr": 76, "rr": 16, "spo2": 96}})
    c.fs("2026-12-14 09:10", "weight_kg", 90.0)
    c.fs("2026-12-14 09:10", "bmi", 31.1)
    c.fs("2026-12-14 09:10", "pain", 0)
    for test, v, u, f, txt in [("hba1c", 4.9, "%", None, None), ("sodium", 138, "mmol/L", None, None),
                               ("potassium", 5.1, "mmol/L", None, None), ("glucose", 128, "mg/dL", "H", None),
                               ("creatinine", 4.6, "mg/dL", "H", None),
                               ("egfr", 21, "mL/min/1.73m2", "L", None)]:
        c.lb("2026-12-14 08:52", test, v, u, f, txt)
    c.order("2026-12-14 09:30", "lab", "BNP, add on to the 08:52 specimen")
    c.order("2026-12-14 09:30", "imaging", "Transthoracic echocardiogram, outpatient")
    c.order("2026-12-14 09:30", "referral", "Ophthalmology, diabetic eye exam")
    c.order("2026-12-14 09:31", "medication", "Insulin 70/30 pens, 10 units twice daily, 90-day refill")
    c.order("2026-12-14 09:32", "referral", "Nephrology, establish care (chronic kidney disease, moved from Boston)")
    lab = Chart(LAB_CSN)
    # the 10/18/2025 results Patient 360 holds for him (Contoso Medical Center, Clarity CSN 200279871)
    for test, v, u, f, txt in [("creatinine", 3.8, "mg/dL", "H", None), ("egfr", 26.3, "mL/min/1.73m2", "L", None),
                               ("uacr", 245.4, "mg/g", "H", "Urine albumin-creatinine ratio")]:
        lab.lb("2025-10-18 09:12", test, v, u, f, txt)
    n = Chart(NEPH_CSN)
    n.vitals([T("2025-10-20 13:55")], sbp=([("2025-10-20 13:55", 134)], 0),
             dbp=([("2025-10-20 13:55", 78)], 0), hr=([("2025-10-20 13:55", 74)], 0), rr=([("2025-10-20 13:55", 16)], 0),
             spo2=([("2025-10-20 13:55", 97)], 0), seed=405)
    n.fs("2025-10-20 13:55", "weight_kg", 86.4)
    n.order("2025-10-20 14:35", "referral", "Kidney diet teaching")
    return c, n, lab


def transcript() -> dict:
    turns = parse_turns(TRANSCRIPT, "2026-12-14")
    return transcript_doc(
        "c4-t01", CSN, "Office visit, hospital follow-up and chronic care",
        [{"id": "dr", "role": "physician", "name": "Catherine Abernethy, MD", "prov_id": PCP},
         {"id": "pt", "role": "patient", "name": "Stanley Bernhard"}],
        turns, setting="clinic", consent="Patient consented to ambient recording at check-in, 12/14/2026 09:05")


def notes() -> list[dict]:
    return [{"note_id": nid, "csn": csn, "author_id": a, "kind": k, "service_from": f, "signed_ts": s, "status": st,
             "title": t, "path": f"notes/{file}"} for nid, csn, file, k, a, f, s, st, t in NOTES]


def q(nid: str, quote: str, kind: str = "provider_statement") -> dict:
    file = next(n[2] for n in NOTES if n[0] == nid)
    return {"ref": f"note:{nid}", "kind": kind, "note_id": nid, "quote": quote, "assertion": "present",
            **span(note_text(DIR, file), quote, nid)}


def raf(hccs: list[str]) -> dict:
    """CMS-HCC V28 (payment year 2027, initial) community, non-dual, aged relative factors for a man aged 70-74
    (V28_CE_Relative_Factors.csv in CMS's PY2027 initial model software)."""
    f = {"M70_74": 0.396, "HCC37": 0.166, "HCC38": 0.166, "HCC327": 0.514}
    parts = {"M70_74": f["M70_74"], **{h: f[h] for h in hccs}}
    return {"factors": parts, "raw_score": round(sum(parts.values()), 3)}


def build() -> dict:
    (ch, neph, lab), tr = chart(), transcript()
    em = pfs("99214", "2026", setting="nonfacility")
    g2211 = pfs("G2211", "2026", setting="nonfacility")
    rows, nrows, lrows = ch.rows(), neph.rows(), lab.rows()
    drafted = ["Z09", "Z8701", "E119", "Z794", "I2510", "Z7902"]
    case = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "title": "Follow-up after his sepsis stay: kidney disease and new swelling in the recording, not in the draft "
                 "assessment",
        "patients": [PATIENT],
        "location": CLINIC,
        "encounters": [
            {"csn": CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "clinic", "template": "clinic",
             "service_line": "Primary Care", "admit_ts": VISIT_START, "discharge_ts": VISIT_END, "attending_id": PCP,
             "payer_id": PAYER, "hsp_account_id": None, "mother_csn": None, "episode_id": EPISODE, "chart_level": True,
             "case_id": CASE_ID, "status": "open", "location_id": CLINIC["location_id"], "visit_type": "in_person",
             "note_status": {"pended_ts": "2026-12-14T10:31:00", "signed_ts": None}},
            {"csn": NEPH_CSN, "pat_id": PAT, "hospital_id": "contoso-medical-center", "setting": "clinic",
             "template": "clinic", "service_line": "Nephrology", "admit_ts": "2025-10-20T13:05:00",
             "discharge_ts": "2025-10-20T14:40:00", "attending_id": NEPH, "payer_id": PAYER, "hsp_account_id": None,
             "mother_csn": None, "episode_id": None, "chart_level": True, "case_id": CASE_ID, "status": "paid",
             "visit_type": "in_person",
             "note": "Outside record (Care Everywhere): nephrology consultation at Contoso Medical Center, Boston, "
                     "using the 10/18/2025 results Patient 360 holds for him."},
            {"csn": LAB_CSN, "pat_id": PAT, "hospital_id": "contoso-medical-center", "setting": "clinic",
             "template": "generic", "service_line": "Primary Care", "admit_ts": "2025-10-18T09:00:00",
             "discharge_ts": "2025-10-18T09:40:00", "attending_id": None, "payer_id": PAYER, "hsp_account_id": None,
             "mother_csn": None, "episode_id": None, "chart_level": True, "case_id": CASE_ID, "status": "paid",
             "p360_csn": "200279871",
             "note": "Outside records (Care Everywhere): Contoso Medical Center, Boston, 10/18/2025, the creatinine, "
                     "eGFR and urine albumin-creatinine ratio Patient 360 holds for that visit (Clarity CSN "
                     "200279871)."},
        ],
        "hsp_accounts": [], "account_dx": [], "account_px": [], "account_drg": [],
        "pro_charges": [
            {"charge_id": "C4-PC-01", "csn": CSN, "prov_id": PCP, "dos": "2026-12-14", "code": "99214", "modifiers": [],
             "units": 1, "dx": drafted, "billed_amount": 245.00, "status": "pended", "place_of_service": "11"},
            {"charge_id": "C4-PC-02", "csn": CSN, "prov_id": PCP, "dos": "2026-12-14", "code": "G2211", "modifiers": [],
             "units": 1, "dx": drafted, "billed_amount": 35.00, "status": "pended", "place_of_service": "11"},
            {"charge_id": "C4-PC-03", "csn": NEPH_CSN, "prov_id": NEPH, "dos": "2025-10-20", "code": "99204",
             "modifiers": [], "units": 1, "dx": ["E1122", "N184", "Z794"], "billed_amount": 390.00, "status": "paid",
             "place_of_service": "11"},
        ],
        "claims": [
            {"claim_id": "C4-837P-00", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C4-PC-03"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 390.00,
             "submitted_ts": "2025-10-22T19:00:00", "status": "paid", "payer_claim_number": "UHC25295331904"},
        ],
        "remits": [], "cdi_queries": [],
        **{k: rows[k] + nrows[k] + lrows[k] for k in rows},
        "notes": notes(),
        "transcripts": [{"transcript_id": "c4-t01", "csn": CSN, "ts_start": tr["start"], "ts_end": tr["end"],
                         "path": "transcripts/c4-t01.json", "source": "ambient_synthetic", "attribution": None}],
        "problem_list": PROBLEMS,
        "ob_episode": [], "ob_delivery": [], "birth_certificate": [],
    }

    t_ckd = find_turn(tr, "The kidney doctor in Boston said my kidneys were at stage four")
    t_ins = find_turn(tr, "With your kidneys, insulin stays in your body longer")
    t_edema = find_turn(tr, "my ankles have been swelling. About three weeks now.")
    t_doe = find_turn(tr, "Going up the stairs to my bedroom I have to stop halfway")
    t_ortho = find_turn(tr, "I've been sleeping on two pillows the last couple of weeks.")
    t_exam = find_turn(tr, "When I press here above the ankle it leaves a dent for a few seconds.")
    t_plan = find_turn(tr, "I'd like to check a blood test called a BNP")
    dc_summary = {"ref": "note:c1-n09", "kind": "provider_statement_other_encounter", "csn": "9100000001",
                  "case_id": "c1-medicine", "value": "Chronic kidney disease stage 4",
                  "label": "Discharge diagnoses, Pinecrest discharge summary 11/27/2026 (Meera Raghavan, MD)"}
    ev_ckd = [t_ckd, t_ins,
              {"ref": "lab:egfr@2026-12-14T08:52:00", "kind": "indicator", "value": "21 mL/min/1.73m2", "label": "eGFR"},
              {"ref": "lab:egfr@2026-07-04T09:10:00", "kind": "indicator", "value": "20.6 mL/min/1.73m2",
               "label": "eGFR", "csn": "9100000011", "case_id": "c1-medicine"},
              {"ref": "lab:egfr@2025-10-18T09:12:00", "kind": "indicator", "value": "26.3 mL/min/1.73m2",
               "label": "eGFR"},
              {"ref": "lab:uacr@2025-10-18T09:12:00", "kind": "indicator", "value": "245.4 mg/g", "label": "Urine ACR"},
              q("c4-n01", "Chronic kidney disease stage 4 (G4, A3), from diabetic kidney disease",
                kind="provider_statement_other_encounter"),
              dc_summary,
              q("c4-n02", "Sodium 138, potassium 5.1, glucose 128, creatinine 4.6,\neGFR 21.", kind="unsigned_draft")]
    ev_sym = [t_edema, t_doe, t_ortho, t_exam, t_plan,
              q("c4-n02", "Cardiovascular: Negative for chest pain, palpitations and leg swelling.", kind="unsigned_draft"),
              q("c4-n02", "Respiratory: Negative for shortness of breath and cough.", kind="unsigned_draft"),
              q("c4-n02", "Extremities: No edema.", kind="unsigned_draft"),
              {"ref": "flowsheet:weight_kg@2026-12-14T09:10:00", "kind": "indicator", "value": "90.0 kg",
               "label": "Weight (87.2 kg on 09/08/2026)"},
              {"ref": "orders:lab@2026-12-14T09:30:00", "kind": "indicator", "value": "BNP add-on ordered",
               "label": "Order"},
              {"ref": "orders:imaging@2026-12-14T09:30:00", "kind": "indicator", "value": "Echocardiogram ordered",
               "label": "Order"}]
    q1 = {
        "query_id": "c4-q01", "csn": CSN, "hsp_account_id": None, "prov_id": PCP,
        "condition": "chronic kidney disease stage 4", "format": "multiple_choice", "new_diagnosis": False,
        "title": "CDI provider query - kidney function",
        "question": "During today's visit Mr. Bernhard described a kidney diagnosis from his nephrologist, and the "
                    "results below are in his chart. Your note is still open. Based on your clinical judgment, please "
                    "document the kidney diagnosis, if any, that you assessed today.",
        "options": ["Chronic kidney disease, stage 4", "Other (please specify)", "Clinically undetermined"],
        "indicators": [
            {"text": "Patient at 09:22: his nephrologist in Boston said his kidneys were at stage four",
             "source": "Visit recording, 12/14/2026 09:22", "ref": t_ckd["ref"]},
            {"text": "Physician at 09:21: with his kidneys, insulin stays in his body longer; insulin kept at 10 units "
                     "twice daily", "source": "Visit recording, 12/14/2026 09:21", "ref": t_ins["ref"]},
            {"text": "Creatinine 4.6 mg/dL, eGFR 21 mL/min/1.73 m2 drawn this morning", "source": "Lab, 12/14/2026 08:52",
             "ref": "lab:egfr@2026-12-14T08:52:00"},
            {"text": "Creatinine 4.8 mg/dL, eGFR 20.6 mL/min/1.73 m2", "source": "Contoso Medical Center labs, 07/04/2026",
             "ref": "lab:egfr@2026-07-04T09:10:00"},
            {"text": "Creatinine 3.8 mg/dL, eGFR 26.3 mL/min/1.73 m2, urine albumin-creatinine ratio 245.4 mg/g",
             "source": "Contoso Medical Center labs, 10/18/2025", "ref": "lab:egfr@2025-10-18T09:12:00"},
            {"text": "Nephrology consultation 10/20/2025: chronic kidney disease stage 4 (G4, A3) from diabetic kidney "
                     "disease", "source": "Nephrology consult note, Faisal Rahimi, MD", "ref": "note:c4-n01"},
            {"text": "Discharge diagnoses 11/27/2026: chronic kidney disease stage 4",
             "source": "Pinecrest discharge summary, Meera Raghavan, MD", "ref": "note:c1-n09"},
        ],
        "sent_ts": None, "drafted_ts": "2026-12-14T10:40:00", "final_ts": None, "status": "drafted", "answer": None,
        "expected_answer_truth": "Chronic kidney disease, stage 4",
    }
    q2 = {
        "query_id": "c4-q02", "csn": CSN, "hsp_account_id": None, "prov_id": PCP,
        "condition": "bilateral leg swelling and exertional breathlessness", "format": "multiple_choice",
        "new_diagnosis": False, "title": "CDI provider query - visit recording and draft note",
        "question": "Today's visit recording and the draft note differ on the findings below. Your note is still open. "
                    "Based on your clinical judgment, please review the draft and document your assessment of these "
                    "findings.",
        "options": ["The findings are present and under evaluation",
                    "The findings are present and not clinically significant today",
                    "The draft note is correct as written", "Other (please specify)", "Clinically undetermined"],
        "indicators": [
            {"text": "Draft note (not signed), review of systems: negative for leg swelling and for shortness of breath; "
                     "exam: \"Extremities: No edema.\"", "source": "Visit note for 12/14/2026, not yet signed",
             "ref": "note:c4-n02"},
            {"text": "Ankle swelling for about three weeks, both sides, worse in the evening",
             "source": "Visit recording, 12/14/2026 09:22", "ref": t_edema["ref"]},
            {"text": "Stops halfway up the stairs to catch his breath, new since about October",
             "source": "Visit recording, 12/14/2026 09:22", "ref": t_doe["ref"]},
            {"text": "Sleeping on two pillows for the last couple of weeks", "source": "Visit recording, 09:23",
             "ref": t_ortho["ref"]},
            {"text": "Pressing above the ankle leaves a dent on both sides", "source": "Visit recording, 09:24",
             "ref": t_exam["ref"]},
            {"text": "Weight 90.0 kg today, 87.2 kg on 09/08/2026", "source": "Vital signs",
             "ref": "flowsheet:weight_kg@2026-12-14T09:10:00"},
            {"text": "BNP and echocardiogram ordered at 09:30", "source": "Orders", "ref": "orders:lab@2026-12-14T09:30:00"},
        ],
        "sent_ts": None, "drafted_ts": "2026-12-14T10:40:00", "final_ts": None, "status": "drafted", "answer": None,
        "expected_answer_truth": "The findings are present and under evaluation",
        "if_answered": {"The findings are present and under evaluation": {
            "adds": ["R600", "R0609"],
            "note": "Localized edema and exertional dyspnea are coded from the signed note while the BNP and "
                    "echocardiogram are pending (Section IV.D); heart failure isn't coded until it is diagnosed."}},
    }
    findings = [
        {"finding_id": "c4-f01", "csn": CSN, "hsp_account_id": None, "module": "profee", "type": "missing_documentation",
         "record": "pro_claim", "code_from": None, "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "In the recording he describes stage 4 kidney disease from his nephrologist, and Dr. Abernethy "
                    "keeps his insulin dose low because of his kidneys. His eGFR was 26.3 in October 2025 and is 21 "
                    "today, and his discharge summary of 11/27 lists chronic kidney disease stage 4. The draft "
                    "assessment doesn't mention his kidneys. Codes come only from the signed note, so a question goes "
                    "to Dr. Abernethy while her note is open.",
         "evidence": ev_ckd,
         "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": "ICD-10-CM Official Guidelines FY2027, Sections "
                  "I.A.19, IV.J and IV.I; AHIMA/ACDIS compliant query practice, 2026 update",
                  "decides": "Transcripts and labs are indicators. A code needs the treating provider's signed "
                             "documentation of this visit."},
         "rule_versions": [{"rule_id": "GL-PROVIDER-DOCUMENTATION", "version": "FY2027",
                            "version_id": "ICD10CM-GUIDELINES-FY2027", "citation": "Sections I.A.19, I.B.14, III.B"},
                           {"rule_id": "QUERY-TEMPLATE", "version": "2026", "version_id": "AHIMA-ACDIS-QUERY-2026",
                            "citation": "AHIMA/ACDIS Guidelines for Achieving a Compliant Query Practice (2026 Update)"}],
         "confidence": "high", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "action_ids": ["c4-a01", "c4-a03"]},
        {"finding_id": "c4-f02", "csn": CSN, "hsp_account_id": None, "module": "profee", "type": "missing_documentation",
         "record": "pro_claim", "code_from": None, "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "The recording has new ankle swelling, breathlessness on stairs and two-pillow sleeping, and the "
                    "physician found pitting edema and ordered a BNP and an echocardiogram. The draft note says no leg "
                    "swelling, no shortness of breath and no edema, and the assessment doesn't mention them. A "
                    "multiple-choice question asks her to review the draft before she signs it.",
         "evidence": ev_sym,
         "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": "ICD-10-CM Official Guidelines FY2027, Section "
                  "I.A.19 (conflicting documentation goes to the provider)", "decides": "Conflicting documentation is "
                                                                                       "clarified by the provider."},
         "rule_versions": [{"rule_id": "GL-PROVIDER-DOCUMENTATION", "version": "FY2027",
                            "version_id": "ICD10CM-GUIDELINES-FY2027", "citation": "Section I.A.19"}],
         "confidence": "high", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "action_ids": ["c4-a02"]},
        {"finding_id": "c4-f03", "csn": CSN, "hsp_account_id": None, "module": "crossrecord", "type": "record_mismatch",
         "record": "problem_list", "code_from": "N181", "code_to": "N184", "poa_from": None, "poa_to": None,
         "summary": "His problem list still carries chronic kidney disease stage 1 from 1993. Nephrology documented "
                    "stage 4 in October 2025 and so did his November discharge summary. Updating the stage waits for "
                    "Dr. Abernethy's answer.",
         "evidence": [q("c4-n01", "Chronic kidney disease stage 4 (G4, A3)", kind="provider_statement_other_encounter"),
                      dc_summary,
                      {"ref": "problem_list:N181", "kind": "record", "value": "N18.1, noted 11/13/1993",
                       "label": "Problem list"}],
         "rule": {"rule_id": "XREC-PROBLEM-LIST", "citation": "House rule: the problem list carries chronic conditions "
                  "documented by any treating provider, confirmed by the patient's clinician",
                  "decides": "A clinician confirms the problem before it is added."},
         "rule_versions": [{"rule_id": "XREC-PROBLEM-LIST", "version": "2026", "version_id": "HOUSE-2026",
                            "citation": "Coding command center house rule"}],
         "confidence": "medium", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "action_ids": ["c4-a03"]},
    ]
    actions = [
        {"action_id": "c4-a01", "kind": "cdi_query", "tier": "approve", "state": "drafted",
         "target_system": "epic:inbasket", "summary": "Ask Dr. Abernethy, before she signs today's note, which kidney "
                                                      "diagnosis she assessed, if any.",
         "finding_ids": ["c4-f01"], "payload": {"query_id": "c4-q01", "deliver_before": "note signature"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
         "events": [{"ts": "2026-12-14T10:40:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c4-a02", "kind": "cdi_query", "tier": "approve", "state": "drafted",
         "target_system": "epic:inbasket", "summary": "Ask Dr. Abernethy to review the draft against the recording for "
                                                      "the swelling and breathlessness.",
         "finding_ids": ["c4-f02"], "payload": {"query_id": "c4-q02", "deliver_before": "note signature"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
         "events": [{"ts": "2026-12-14T10:40:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c4-a03", "kind": "problem_list_add", "tier": "approve", "state": "drafted",
         "target_system": "epic:problem_list",
         "summary": "Propose chronic kidney disease stage 4 for the problem list review in place of stage 1, if "
                    "Dr. Abernethy confirms it.",
         "finding_ids": ["c4-f03"],
         "payload": {"code": "N184", "replaces": "N181", "via": "FHIR Condition.Create to the clinician's review list",
                     "waits_for": "c4-q01 answered with stage 4"},
         "receipt": {}, "expected_sequence": ["drafted"],
         "events": [{"ts": "2026-12-14T10:40:00", "state": "drafted", "detail": {"blocked_by": "c4-q01"}}]},
    ]
    before, after = raf(["HCC38"]), raf(["HCC37", "HCC327"])
    compliance = {
        "view": "compliance only",
        "statement": "This section is for the compliance view. The question to the physician never shows it, and no "
                     "code comes from the recording.",
        "model": "CMS-HCC V28, payment year 2027, initial ICD-10 mappings and relative factors "
                 "(community, non-dual, aged)",
        "source": "CMS 2027 initial model software and ICD-10-CM mappings (Python, CMS_HCC_v28)",
        "as_drafted": {"codes": drafted, "hccs": ["HCC38"], **before},
        "if_stage_4_documented": {"codes": ["Z09", "Z8701", "E1122", "N184", "Z794", "I2510", "Z7902"],
                                  "hccs": ["HCC37", "HCC327"], **after,
                                  "coding_note": "Diabetes and kidney disease are linked by the \"with\" convention "
                                                 "(I.A.15), and E11.22 tells the coder to add N18.4 for the stage."},
        "raw_score_change": round(after["raw_score"] - before["raw_score"], 3),
        "raw_score_change_scope": "This visit's diagnoses alone",
        "patient_level_py2027": {
            "change": 0.0,
            "reason": "His Pinecrest inpatient claim for 11/23 to 11/27/2026 already reports E11.22 and N18.4, and "
                      "inpatient claims count for risk adjustment, so his 2026 diagnoses map to HCC37 and HCC327 "
                      "whatever this visit says. The question is asked so that today's note describes the kidney "
                      "disease that shaped today's insulin decision."},
        "prior_capture": "The nephrology visit of 10/20/2025 reported N18.4, which counted for payment year 2026. For "
                         "payment year 2027 the November 2026 inpatient stay reports it.",
        "rules_2027": "Diagnoses from audio-only visits and from chart reviews not linked to a visit no longer count "
                      "(CY2027 Rate Announcement). This visit is in person and the question goes out the same day, "
                      "before the note is signed.",
        "safeguards": ["The query offers the one stage his eGFRs of the past 12 months support (20.6 and 21), with "
                       "\"Other\" and \"Clinically undetermined\".",
                       "The query text has no payment, risk score or code language.",
                       "No addendum is requested after signature."],
        "normalization_note": "Raw relative factors only; CMS's normalization and coding-pattern adjustment are applied "
                              "to the plan's scores, not computed here.",
        "heart_failure": "Not documented and not queried as a diagnosis; no score is computed for it.",
    }
    em_check = {
        "check_id": "c4-k01", "module": "profee", "kind": "em_level", "result": "supported",
        "summary": "99214 is supported by moderate decision making (two chronic illnesses, with the low A1c a side "
                   "effect of his insulin; results reviewed and tests ordered; prescription drug management). G2211 "
                   "rests on his longitudinal care, with Dr. Abernethy as the continuing focal point for his chronic "
                   "conditions.",
        "detail": {"problems": "moderate: type 2 diabetes on insulin with a low A1c (a side effect of treatment) and "
                               "stable coronary artery disease",
                   "data": "moderate: 4 unique tests (A1c reviewed; the BMP reviewed once, with its potassium, "
                           "creatinine and eGFR inside the one panel; BNP and echocardiogram ordered)",
                   "risk": "moderate: prescription drug management (insulin dose kept at 10 units twice daily)",
                   "result": "moderate", "billed": ["99214", "G2211"],
                   "g2211_basis": "Longitudinal care of his chronic conditions by the same physician since 09/2026, "
                                  "not the complexity of this visit",
                   "pricing_reference": {"99214": em, "G2211": g2211,
                                         "total": money(em["amount"] + g2211["amount"])}},
        "rule_versions": [{"rule_id": "EM-MDM-OFFICE", "version": "CPT2026", "version_id": "CPT-2026",
                           "citation": "CPT 2026 E/M guidelines, office or other outpatient services; G2211 per the "
                                       "CY2026 physician fee schedule"}]}
    drafted_lines = [{"line": i, "code": c} for i, c in enumerate(drafted, 1)]
    expected = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "as_of": "2026-12-14T10:40:00",
        "headline": "Two questions go to the physician before she signs today's note, and the visit level of 99214 "
                    "stands.",
        "provisional": {"drg": False, "reason": "Clinic visit; no DRG."},
        "dollars_attribution": "No dollars are attached to clinic documentation questions.",
        "codes": {CSN: {"as_billed": drafted_lines,
                        "expected": drafted_lines,
                        "note": "The pended charge's codes match the draft: the hospital follow-up for the resolved "
                                "pneumonia (Z09 with Z87.01, I.C.21.c.8), diabetes on insulin and coronary artery "
                                "disease on clopidogrel. The final codes wait for the answers; the recording leads to "
                                "questions, never to codes.",
                        "pending_query": ["c4-q01", "c4-q02"],
                        "if_answered_as_expected": {
                            "codes": [{"line": i, "code": c} for i, c in enumerate(
                                ["Z09", "Z8701", "E1122", "N184", "Z794", "I2510", "Z7902", "R600", "R0609"], 1)],
                            "sequencing": "Z09 comes first with Z87.01 after it (I.C.21.c.8); E11.22 comes before "
                                          "N18.4, which its use-additional note adds for the stage; Z79.4 records his "
                                          "insulin (I.C.4.a.3); R60.0 and R06.09 come from the corrected note."}}},
        "drg": {},
        "findings": findings, "queries": [q1, q2], "actions": actions,
        "records": [
            {"record": "pro_claim", "label": "Pended professional charge", "status": "differ",
             "items": [{"field": "dx", "value_record": "Z09, Z8701, E119, Z794, I2510, Z7902",
                        "value_evidence": "kidney disease in the recording, labs and discharge summary, not in the draft",
                        "finding_id": "c4-f01"}]},
            {"record": "problem_list", "label": "Problem list", "status": "differ",
             "items": [{"field": "problems", "value_record": "N181 (stage 1, noted 1993)",
                        "value_evidence": "N184 documented by nephrology 10/20/2025 and at discharge 11/27/2026",
                        "finding_id": "c4-f03"}]}],
        "checks": [em_check],
        "compliance": compliance,
        "signals": [{"signal_id": "c4-s01", "rule_id": "SIG-CKD-EGFR", "label": "eGFR below 60 for more than 3 months",
                     "ts": "2026-12-14T08:52:00",
                     "indicators": [{"ref": "lab:egfr@2025-10-18T09:12:00", "value": "26.3"},
                                    {"ref": "lab:egfr@2026-07-04T09:10:00", "value": "20.6"},
                                    {"ref": "lab:egfr@2026-12-14T08:52:00", "value": "21"}]}],
    }
    truth = {
        "case_id": CASE_ID, "simulated": True,
        "encounters": [{
            "csn": CSN,
            "clinical_truth": [
                {"condition": "Chronic kidney disease stage 4 (G4, A3) from diabetic kidney disease", "present": True,
                 "detail": "eGFR 15 to 26 over the past year, 26.3 in 10/2025 and 21 today; albuminuria 245 mg/g; "
                           "diagnosed by nephrology."},
                {"condition": "Type 2 diabetes mellitus with diabetic chronic kidney disease, on insulin", "present": True,
                 "detail": "A1c 4.5% in July on full-dose insulin; 4.9% today on the lower dose."},
                {"condition": "Coronary artery disease, stable", "present": True},
                {"condition": "Heart failure with preserved ejection fraction, new", "present": True,
                 "detail": "Not yet diagnosed at this visit; ankle edema, exertional dyspnea and orthopnea. The BNP and "
                           "echocardiogram ordered today would show it."},
                {"condition": "Right lower lobe pneumonia with sepsis, resolved", "present": False,
                 "detail": "Treated 11/23 to 11/29/2026; follow-up chest x-ray planned for January."},
                {"condition": "Anemia of chronic kidney disease", "present": True,
                 "detail": "Hemoglobin 10.4 at discharge; not addressed at this visit."},
                {"condition": "Hypertriglyceridemia", "present": True},
                {"condition": "Non-small cell lung cancer, treated, no active disease on PET-CT 08/2026",
                 "present": False},
            ],
            "documentation_supports": [
                {"code": "Z09", "condition": "Follow-up after completed treatment of pneumonia",
                 "expected_status": "coded_correctly"},
                {"code": "Z8701", "condition": "Personal history of pneumonia", "expected_status": "coded_correctly"},
                {"code": "E119", "condition": "Type 2 diabetes", "expected_status": "coded_correctly",
                 "note": "Becomes E11.22 if chronic kidney disease is documented."},
                {"code": "Z794", "condition": "Long-term use of insulin", "expected_status": "coded_correctly"},
                {"code": "I2510", "condition": "Coronary artery disease", "expected_status": "coded_correctly"},
                {"code": "Z7902", "condition": "Long-term use of antiplatelet drugs (clopidogrel)",
                 "expected_status": "coded_correctly"},
                {"code": "N184", "condition": "Chronic kidney disease stage 4", "expected_status": "query_expected",
                 "note": "Recording, labs and other encounters only; no statement in this visit's documentation."},
                {"code": "R600", "condition": "Bilateral ankle edema", "expected_status": "query_expected",
                 "note": "Recording and exam finding; the draft contradicts it."},
                {"code": "R0609", "condition": "Exertional dyspnea", "expected_status": "query_expected"},
                {"code": "I5030", "condition": "Heart failure", "expected_status": "unsupported",
                 "note": "Clinically present but undiagnosed; neither a code nor a diagnostic query is expected."},
                {"code": "99214", "condition": "Visit level", "expected_status": "coded_correctly"},
            ],
        }],
    }
    return {"case": case, "transcripts": {"c4-t01": tr}, "truth": truth, "expected": expected}
