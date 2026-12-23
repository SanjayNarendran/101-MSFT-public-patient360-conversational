"""c5-births: preeclampsia with severe features, induction, arrest of dilation, primary cesarean and postpartum
hemorrhage at Lakeshore, AmeriHealth Caritas North Carolina, labor 8-9 December 2026, with the linked newborn
(Simulated)."""
from __future__ import annotations

import datetime as dt

from casekit import (CASES, Chart, T, cadence, find_turn, iso, itemized, money, note_text, parse_turns, span, steps,
                     transcript_doc)
from org import PAYERS
from pricing import claim, code_lines, grouped, nc_drg, pfs

CASE_ID = "c5-births"
DIR = CASES / CASE_ID
CSN, BABY = "9100000005", "9100000006"
HAR, BABY_HAR = "7300000005", "7300000006"
PAT, BABY_PAT = "Z1009001", "Z1009002"
EPISODE = "EP1009001"
HOSP = "lakeshore"
CCN = "340053"
PAYER = "nc-amerihealth"
OB, LABORIST, ANES, PEDS = "prov-castellano-l", "prov-treadwell-m", "prov-fairley-o", "prov-park-n"
ARRIVE, DELIVERY, DISCH = "2026-12-08T18:42:00", "2026-12-09T10:55:00", "2026-12-12T11:45:00"
LABOR_START = "2026-12-08T21:40:00"

NOTES = [
    # note_id, csn, file, kind, author, service_from, signed_ts, title
    ("c5-n01", CSN, "01-ld-admission-hp.txt", "hp", OB, "2026-12-08T19:25:00", "2026-12-08T20:20:00",
     "Labor and delivery admission H&P"),
    ("c5-n02", CSN, "02-nursing-triage.txt", "nursing", "staff-ruiz-c", "2026-12-08T18:58:00", "2026-12-08T19:14:00",
     "Nursing note, L&D triage"),
    ("c5-n03", CSN, "03-labor-progress-2350.txt", "progress", LABORIST, "2026-12-08T23:50:00", "2026-12-09T00:05:00",
     "Labor progress note, 23:50"),
    ("c5-n04", CSN, "04-anesthesia-epidural.txt", "anesthesia", ANES, "2026-12-09T01:05:00", "2026-12-09T01:40:00",
     "Labor epidural procedure note"),
    ("c5-n05", CSN, "05-labor-progress-0405.txt", "progress", LABORIST, "2026-12-09T04:05:00", "2026-12-09T04:16:00",
     "Labor progress note, 04:05"),
    ("c5-n06", CSN, "06-labor-progress-decision.txt", "progress", OB, "2026-12-09T10:05:00", "2026-12-09T10:16:00",
     "Labor progress note, decision for cesarean"),
    ("c5-n07", CSN, "07-operative-note.txt", "op", OB, "2026-12-09T10:48:00", "2026-12-09T12:35:00", "Operative note"),
    ("c5-n08", CSN, "08-delivery-summary.txt", "delivery", OB, "2026-12-09T11:40:00", "2026-12-09T13:05:00",
     "Delivery summary"),
    ("c5-n09", CSN, "09-nursing-postpartum.txt", "nursing", "staff-ellison-b", "2026-12-10T06:45:00",
     "2026-12-10T06:52:00", "Nursing note, mother-baby unit"),
    ("c5-n10", CSN, "10-postpartum-day1.txt", "progress", OB, "2026-12-10T07:30:00", "2026-12-10T08:20:00",
     "Postpartum progress note, day 1"),
    ("c5-n11", CSN, "11-postpartum-day2.txt", "progress", OB, "2026-12-11T08:00:00", "2026-12-11T08:35:00",
     "Postpartum progress note, day 2"),
    ("c5-n12", CSN, "12-discharge-summary.txt", "discharge", OB, "2026-12-12T10:30:00", "2026-12-12T14:10:00",
     "Discharge summary"),
    ("c5-n13", BABY, "13-newborn-hp.txt", "hp", PEDS, "2026-12-09T13:30:00", "2026-12-09T14:10:00",
     "Newborn admission H&P"),
    ("c5-n14", BABY, "14-newborn-progress-day1.txt", "progress", PEDS, "2026-12-10T09:00:00", "2026-12-10T09:25:00",
     "Newborn progress note, day 1"),
    ("c5-n15", BABY, "15-newborn-progress-day2.txt", "progress", PEDS, "2026-12-11T09:10:00", "2026-12-11T09:30:00",
     "Newborn progress note, day 2"),
    ("c5-n16", BABY, "16-newborn-discharge.txt", "discharge", PEDS, "2026-12-12T10:15:00", "2026-12-12T11:20:00",
     "Newborn discharge summary"),
    ("c5-n17", CSN, "17-anesthesia-record.txt", "anesthesia", ANES, "2026-12-09T01:05:00", "2026-12-09T12:20:00",
     "Anesthesia record summary"),
]

TRIAGE = """
18:46:10 rn | Hi Alyssa, I'm Carmen, I'll be your nurse in triage. What's going on tonight?
18:46:15 pt | I've had this headache since about two this afternoon. I took Tylenol at three and it didn't touch it.
18:46:24 rn | Any spots in your vision, blurry vision, flashing lights?
18:46:28 pt | No, my eyes are fine.
18:46:31 rn | Any pain up under your ribs on the right, or in the middle of your stomach?
18:46:35 pt | No.
18:46:37 rn | Is the baby moving well?
18:46:39 pt | Kicking like crazy.
18:46:42 fm | Her blood pressure was 158 something on the machine at the pharmacy, that's why we came.
18:46:50 rn | That was the right call. Let's get you on the monitor and check it again here.
18:52:30 rn | That's 164 over 106. I'm going to have you lie on your left side and I'll recheck in a few minutes.
18:58:05 pt | Is that bad?
18:58:09 rn | It's higher than we want. If it stays up I'll call Dr. Castellano right away.
19:04:20 rn | 166 over 112 on the recheck. I'm calling her now.
19:07:41 dr | Hi Alyssa, I'm Dr. Castellano. Your blood pressure is in the severe range twice, and with the headache that
  points to preeclampsia. I want to give you a medicine through your IV to bring the pressure down now, and we'll
  send blood and urine tests.
19:08:02 pt | Is the baby okay?
19:08:05 dr | The baby's heart rate looks good on the monitor. You're 37 weeks, which is term, and with preeclampsia this
  severe the safest thing for both of you is to have the baby. We'll start the induction tonight.
19:08:20 fm | Tonight? Okay. Wow.
19:08:23 dr | You'll also get magnesium through the IV, which protects you from seizures. It can make you feel warm and
  tired.
19:08:33 pt | Okay. Whatever we need to do.
"""

ROUNDS = """
07:16:02 dr | Good morning. The nurse told me you got lightheaded when you sat up. How are you feeling now?
07:16:09 pt | Better lying down. When I sat on the edge of the bed the room went gray and my heart was pounding.
07:16:18 dr | Your heart rate is 112 lying down and your blood count this morning is 8.4. It was 11.2 when you came in.
  You lost a lot of blood at the surgery when the uterus didn't clamp down right away.
07:16:34 pt | Is that why I feel so wiped out?
07:16:37 dr | Yes, that's a big part of it. I recommend one unit of blood. It should help the dizziness and help you get up
  and care for the baby.
07:16:50 fm | Is it safe?
07:16:52 dr | Reactions are uncommon, and the blood bank has already matched a unit for her. We'll watch her closely
  during it.
07:17:03 pt | Okay, let's do it.
07:17:05 dr | Your blood pressure is up again this morning, 152 over 100, so I'm adding a blood pressure pill today. The
  magnesium comes off at about eleven.
07:17:16 pt | And then I can have the catheter out?
07:17:18 dr | After the magnesium stops, yes. How is feeding going?
07:17:22 pt | She latches really well. The lactation nurse was great.
"""

# Prenatal visits: date, gestational age, provider, BP, weight (kg), documented total time (minutes), what it addressed
PRENATAL = [
    ("2026-05-14", "7w4d", OB, 108, 68, 66.4, 45,
     "Initial prenatal visit: history and exam, dating ultrasound reviewed, prenatal labs ordered"),
    ("2026-06-11", "11w4d", OB, 110, 70, 66.9, 20, "Prenatal labs reviewed; screening options discussed"),
    ("2026-07-09", "15w4d", OB, 112, 68, 68.0, 20, "Routine visit; anatomy ultrasound ordered for 20 weeks"),
    ("2026-08-06", "19w4d", LABORIST, 106, 66, 69.8, 20, "Routine visit; fetal heart tones and growth checked"),
    ("2026-09-03", "23w4d", OB, 110, 72, 71.6, 20, "Anatomy ultrasound reviewed, normal"),
    ("2026-10-01", "27w4d", OB, 114, 70, 73.4, 25, "One-hour glucose challenge and hemoglobin ordered; Tdap discussed"),
    ("2026-10-22", "30w4d", OB, 118, 74, 75.1, 20, "Glucose challenge 118 and hemoglobin 11.6 reviewed"),
    ("2026-11-05", "32w4d", OB, 116, 76, 76.3, 20, "Routine visit; fetal movement and growth checked"),
    ("2026-11-19", "34w4d", LABORIST, 122, 78, 77.6, 20, "Routine visit; labor precautions reviewed"),
    ("2026-11-25", "35w3d", OB, 124, 80, 78.2, 20, "Group B streptococcus culture collected"),
    ("2026-12-02", "36w3d", OB, 128, 82, 78.9, 25, "Blood pressure 128/82; preeclampsia warning signs reviewed"),
]
# The CPT 2027 repricing moves the whole pregnancy, EDD included, so that labor starts on the evening of 1 January 2027.
SHIFT_DAYS = 24
NC_EM_FROM = "2026-09-01"


def prenatal_csn(visit: int) -> str:
    """Prenatal visit n (1-11) has CSN 9100000050 + n, inside the demo's range for new encounters."""
    return f"{9100000050 + visit}"


INITIAL_VISIT = """
09:42:10 dr | Hi Alyssa, I'm Dr. Castellano. Congratulations. How are you feeling?
09:42:15 pt | Thank you. Tired, and a little queasy in the mornings, but okay. This is my first, so I have a lot of
  questions.
09:42:24 dr | That's what we're here for. Your first day of your last period was March 22nd?
09:42:29 pt | Yes, I track it on my phone. My cycles are pretty regular, about every 28 days.
09:42:35 dr | Then you're 7 weeks and 4 days today, and the ultrasound this morning matches that, so your due date is
  December 27th.
09:42:45 pt | A Christmas baby, almost.
09:42:48 fm | Or a New Year's baby.
09:42:51 dr | Either way, we'll plan around it. Have you been pregnant before?
09:42:55 pt | No, never.
09:42:57 dr | Any medical problems, high blood pressure, diabetes, thyroid, asthma, anything you see a doctor for?
09:43:04 pt | No. I'm pretty healthy. I had my wisdom teeth out in 2018 and that's it.
09:43:10 dr | Any medicines?
09:43:12 pt | Just a prenatal vitamin. I started it in April when we started trying.
09:43:18 dr | Good. Any allergies to medicines?
09:43:20 pt | No.
09:43:22 dr | Does anyone in your family have high blood pressure in pregnancy, preeclampsia, or diabetes?
09:43:28 pt | My mom had preeclampsia with me. She had to be induced early, I think at 36 weeks.
09:43:35 dr | That's helpful to know. Because this is your first pregnancy and your mom had preeclampsia, I'd like you to
  start a baby aspirin, 81 milligrams a day, at 12 weeks. It lowers the chance of preeclampsia.
09:43:50 pt | Okay. Is it safe for the baby?
09:43:52 dr | Yes, at that low dose it is, and we stop it at 36 weeks. I'll remind you at your next visit.
09:43:58 dr | Do you smoke, vape, drink alcohol or use any drugs?
09:44:02 pt | No. I had a glass of wine at a wedding before I knew, in early April.
09:44:08 dr | One glass that early isn't something to worry about. Nothing from here on. What do you do for work?
09:44:14 pt | I'm a dental hygienist.
09:44:16 dr | Keep wearing your mask and shield, and you can keep working. Do you feel safe at home?
09:44:21 pt | Yes, very.
09:44:23 dr | How has your mood been? Any anxiety or feeling down?
09:44:27 pt | Mostly excited. A little nervous.
09:44:30 dr | That's normal. Tell us if it ever changes. Now let me check your blood pressure and examine you.
09:46:40 dr | Your blood pressure is 108 over 68, which is good, and your weight is 66.4 kilograms. Heart and lungs sound
  normal, and your thyroid feels normal.
09:47:05 dr | Today I'm sending the routine prenatal labs: blood type and antibody screen, blood count, rubella and
  hepatitis B immunity, HIV, syphilis, and a urine culture. At the next visit we'll talk about genetic screening options.
09:47:21 pt | Do I need to fast for any of that?
09:47:24 dr | No. The lab is down the hall. Any nausea that keeps you from keeping fluids down, bleeding, or bad cramping,
  call us right away.
09:47:34 fm | What about the morning sickness? She's been eating crackers before she gets up.
09:47:39 dr | That's a good trick. Small meals, and vitamin B6 can help. If it gets worse, we have medicines.
09:47:48 pt | Okay. And I can still run?
09:47:50 dr | Yes, keep running at the pace you're used to. Listen to your body.
09:47:56 pt | Thank you so much.
09:47:58 dr | You're welcome. We'll see you in four weeks, at about 11 and a half weeks.
"""

LATE_VISIT = """
09:41:05 dr | Hi Alyssa. 36 weeks and 3 days. How are you feeling?
09:41:09 pt | Big. Tired. Ready. My feet swell by the end of the day, but they're back to normal in the morning.
09:41:17 dr | Any headaches that don't go away with Tylenol?
09:41:20 pt | No headaches.
09:41:22 dr | Any spots or flashing lights in your vision, or blurry vision?
09:41:26 pt | No.
09:41:27 dr | Pain up under your ribs on the right side, or in the upper middle of your belly?
09:41:31 pt | No, just the baby kicking me in the ribs.
09:41:35 dr | Is she moving well?
09:41:37 pt | All the time, especially at night.
09:41:40 dr | Any contractions, leaking fluid or bleeding?
09:41:43 pt | Some tightening in the evenings, not painful, it goes away when I lie down.
09:41:49 dr | Those sound like practice contractions. Your blood pressure today is 128 over 82. It's been creeping up
  over the past few visits, from 110s over 70s earlier.
09:42:02 pt | Is that bad?
09:42:04 dr | It's still in the normal range, and your urine has no protein today. But your mom had preeclampsia, so I want
  you to know the warning signs. A headache that doesn't get better with Tylenol, changes in your vision, pain under
  your right ribs, sudden swelling of your face or hands, or trouble breathing. If any of those happen, come straight
  to Labor and Delivery at Lakeshore. Don't wait for an appointment.
09:42:30 pt | Okay. Labor and Delivery, not the ER.
09:42:33 dr | Right, Labor and Delivery. They'll check your blood pressure and the baby. You can stop the baby aspirin now;
  you're past 36 weeks.
09:42:42 pt | I stopped on Sunday, when I hit 36 weeks.
09:42:45 dr | Perfect. Your strep B test from last week was negative, so you won't need antibiotics in labor for that.
09:42:53 fm | What about the birth plan? She wants an epidural.
09:42:56 dr | That's fine. You can have it once you're in active labor and want it. Let me measure your belly and listen
  to the baby.
09:43:40 dr | You're measuring 36 centimeters, right on track, and the heart rate is 140. The head is down.
09:43:49 pt | Good. When will I see you again?
09:43:51 dr | Next week, and every week until you deliver. If your blood pressure is up at any visit, we'll check labs and
  may talk about delivering at 37 weeks.
09:44:02 pt | Okay. Thank you.
09:44:04 dr | You're welcome. Remember, any of those warning signs, call or come in. Day or night.
"""


def prenatal_transcripts() -> dict:
    speakers = [{"id": "dr", "role": "physician", "name": "Lauren Castellano, MD", "prov_id": OB},
                {"id": "pt", "role": "patient", "name": "Alyssa Moretz"},
                {"id": "fm", "role": "family", "name": "Partner"}]
    return {
        "c5-t03": transcript_doc("c5-t03", prenatal_csn(1), "Initial prenatal visit, 7 weeks 4 days", speakers,
                                 parse_turns(INITIAL_VISIT, "2026-05-14"), setting="clinic",
                                 consent="Patient consented to ambient recording at check-in, 05/14/2026 09:28"),
        "c5-t04": transcript_doc("c5-t04", prenatal_csn(11), "Prenatal visit, 36 weeks 3 days", speakers,
                                 parse_turns(LATE_VISIT, "2026-12-02"), setting="clinic",
                                 consent="Patient consented to ambient recording at check-in, 12/02/2026 09:27"),
    }


def prenatal() -> tuple[list[dict], list[dict], list[dict]]:
    encs, fs, labs = [], [], []
    for i, (d, ga, prov, sbp, dbp, wt, minutes, what) in enumerate(PRENATAL, 1):
        csn = prenatal_csn(i)
        encs.append({"csn": csn, "pat_id": PAT, "hospital_id": HOSP, "setting": "clinic", "template": "clinic",
                     "service_line": "Obstetrics", "admit_ts": f"{d}T09:30:00", "discharge_ts": f"{d}T10:10:00",
                     "attending_id": prov, "payer_id": PAYER, "hsp_account_id": None, "mother_csn": None,
                     "episode_id": EPISODE, "chart_level": True, "case_id": CASE_ID, "status": "billed",
                     "visit_type": "prenatal", "gestational_age": ga, "prenatal_visit_number": i,
                     "total_time_min": minutes, "addressed": what,
                     "location": "Contoso Health Medical Group OB/GYN practice, Charlotte (fictional practice name)"})
        for m, v in (("sbp", sbp), ("dbp", dbp), ("map", float(round((sbp + 2 * dbp) / 3))), ("weight_kg", wt)):
            fs.append({"csn": csn, "ts": f"{d}T09:40:00", "measure": m, "value": float(v), "text": None,
                       "unit": {"weight_kg": "kg"}.get(m, "mmHg")})
    labs.append({"csn": prenatal_csn(10), "ts": "2026-11-25T10:05:00", "test": "gbs", "value": None,
                 "text": "Group B streptococcus culture: negative (resulted 11/28/2026)", "unit": "{result}", "flag": None})
    labs.append({"csn": prenatal_csn(6), "ts": "2026-10-01T10:00:00", "test": "glucose", "value": 118.0,
                 "text": "1-hour glucose challenge, 50 g", "unit": "mg/dL", "flag": None})
    labs.append({"csn": prenatal_csn(6), "ts": "2026-10-01T10:00:00", "test": "hgb", "value": 11.6, "text": None,
                 "unit": "g/dL", "flag": None})
    return encs, fs, labs


def mother_chart() -> Chart:
    c = Chart(CSN)
    triage = [T(x) for x in ("2026-12-08 18:52", "2026-12-08 19:04", "2026-12-08 19:22", "2026-12-08 19:36",
                             "2026-12-08 19:46", "2026-12-08 19:56", "2026-12-08 20:06")]
    q15 = steps("2026-12-08 20:21", "2026-12-08 21:06", 15)
    labor = steps("2026-12-08 21:36", "2026-12-09 10:06", 30) + [T("2026-12-09 01:20"), T("2026-12-09 05:10"),
                                                                   T("2026-12-09 05:20")]
    oper = steps("2026-12-09 10:30", "2026-12-09 11:50", 5)
    pacu = steps("2026-12-09 11:55", "2026-12-09 13:55", 15)
    pp1 = steps("2026-12-09 14:55", "2026-12-10 10:55", 60) + [T("2026-12-10 07:00")]
    pp2 = steps("2026-12-10 12:00", "2026-12-12 08:00", 240)
    times = sorted(set(triage + q15 + labor + oper + pacu + pp1 + pp2))
    temp_times = [t for t in times if (t <= T("2026-12-09 02:15") and t.minute in (36, 52) and t.hour % 4 == 2) or
                  (T("2026-12-09 02:15") < t <= T("2026-12-09 10:06") and t.minute == 6 and t.hour % 2 == 0) or
                  t in (T("2026-12-08 18:52"), T("2026-12-09 10:30"), T("2026-12-09 11:55")) or
                  (t >= T("2026-12-09 14:55") and t.hour % 4 == 2 and t.minute == 55) or
                  (t >= T("2026-12-10 12:00") and t.minute == 0)]
    c.vitals(
        times,
        sbp=([("2026-12-08 20:06", 144), ("2026-12-08 23:00", 140), ("2026-12-09 01:30", 126), ("2026-12-09 04:00", 138),
              ("2026-12-09 09:30", 144), ("2026-12-09 10:30", 132), ("2026-12-09 11:00", 112), ("2026-12-09 11:30", 124),
              ("2026-12-09 12:30", 136), ("2026-12-09 20:00", 144), ("2026-12-10 04:00", 148), ("2026-12-10 07:00", 152),
              ("2026-12-10 16:00", 140), ("2026-12-11 08:00", 136), ("2026-12-12 08:00", 134)], 3.5),
        dbp=([("2026-12-08 20:06", 94), ("2026-12-08 23:00", 90), ("2026-12-09 01:30", 78), ("2026-12-09 04:00", 88),
              ("2026-12-09 09:30", 92), ("2026-12-09 10:30", 82), ("2026-12-09 11:00", 66), ("2026-12-09 11:30", 76),
              ("2026-12-09 12:30", 84), ("2026-12-09 20:00", 90), ("2026-12-10 07:00", 98), ("2026-12-10 16:00", 88),
              ("2026-12-11 08:00", 86), ("2026-12-12 08:00", 86)], 2.5),
        hr=([("2026-12-08 18:52", 92), ("2026-12-09 01:00", 88), ("2026-12-09 09:30", 94), ("2026-12-09 10:58", 100),
             ("2026-12-09 11:10", 118), ("2026-12-09 11:40", 108), ("2026-12-09 13:55", 106), ("2026-12-10 04:00", 108),
             ("2026-12-10 07:00", 112), ("2026-12-10 08:00", 110), ("2026-12-10 11:00", 96), ("2026-12-10 16:00", 92),
             ("2026-12-11 08:00", 88), ("2026-12-12 08:00", 84)], 2),
        rr=([("2026-12-08 18:52", 16), ("2026-12-09 11:00", 18), ("2026-12-10 12:00", 16)], 0.8),
        spo2=([("2026-12-08 18:52", 99), ("2026-12-09 12:00", 98), ("2026-12-12 08:00", 98)], 0.5),
        temp=([("2026-12-08 18:52", 36.8), ("2026-12-09 09:00", 37.4), ("2026-12-09 12:00", 36.9),
               ("2026-12-10 08:00", 37.2), ("2026-12-12 08:00", 36.8)], 0.1),
        temp_times=temp_times, seed=505,
        pins={"2026-12-08 18:52": {"sbp": 164, "dbp": 106, "hr": 92, "temp_c": 36.8, "spo2": 99, "rr": 16},
              "2026-12-08 19:04": {"sbp": 166, "dbp": 112},
              "2026-12-08 19:22": {"sbp": 162, "dbp": 108},
              "2026-12-08 19:36": {"sbp": 150, "dbp": 98, "hr": 92, "rr": 16, "spo2": 99},
              "2026-12-08 19:46": {"sbp": 146, "dbp": 96}, "2026-12-08 19:56": {"sbp": 148, "dbp": 94},
              "2026-12-08 20:06": {"sbp": 144, "dbp": 94},
              "2026-12-09 01:20": {"sbp": 118, "dbp": 72},
              "2026-12-09 05:10": {"sbp": 160, "dbp": 102}, "2026-12-09 05:20": {"sbp": 154, "dbp": 98},
              "2026-12-09 11:10": {"sbp": 104, "dbp": 62, "hr": 118},
              "2026-12-09 11:15": {"hr": 116},
              "2026-12-10 06:55": {"sbp": 150, "dbp": 98},
              "2026-12-10 07:00": {"sbp": 152, "dbp": 100, "hr": 112},
              "2026-12-11 08:00": {"sbp": 138, "dbp": 88, "hr": 88},
              "2026-12-12 08:00": {"sbp": 136, "dbp": 88, "hr": 84}},
    )
    # labor and delivery flowsheets
    for ts, cm, st in [("2026-12-08 19:50", 2, -2), ("2026-12-08 23:45", 4, -2), ("2026-12-09 00:50", 4, -1),
                       ("2026-12-09 02:15", 5, -1), ("2026-12-09 03:45", 5, -1), ("2026-12-09 05:40", 6, -1),
                       ("2026-12-09 07:50", 6, -1), ("2026-12-09 09:50", 6, -1)]:
        c.fs(ts, "cervix_cm", cm)
        c.fs(ts, "station", st)
    for t in steps("2026-12-08 18:55", "2026-12-09 10:25", 30):
        c.fs(t, "fhr_category", 1, "Category I")
    for ts, v in [("2026-12-09 04:00", 180), ("2026-12-09 05:00", 205), ("2026-12-09 06:00", 220), ("2026-12-09 07:00", 225),
                  ("2026-12-09 08:00", 230), ("2026-12-09 09:00", 235), ("2026-12-09 10:00", 240)]:
        c.fs(ts, "mvu", v)
    for t in steps("2026-12-08 20:45", "2026-12-10 10:45", 60):
        if T("2026-12-09 10:30") <= t <= T("2026-12-09 11:50"):
            continue
        v = 70 if t < T("2026-12-09 10:30") else (60 if t < T("2026-12-10 00:00") else 50)
        c.fs(t, "urine_ml", float(v + (5 if t.hour % 3 == 0 else -5 if t.hour % 3 == 1 else 0)))
    for ts, v in [("2026-12-09 10:58", 450), ("2026-12-09 11:05", 780), ("2026-12-09 11:10", 950),
                  ("2026-12-09 11:20", 1150), ("2026-12-09 11:34", 1250)]:
        c.fs(ts, "qbl_ml", v, "cumulative quantitative blood loss")
    for ts, v in [("2026-12-08 18:52", 7), ("2026-12-08 19:56", 2), ("2026-12-09 00:50", 8), ("2026-12-09 01:25", 1),
                  ("2026-12-09 13:00", 4), ("2026-12-10 07:00", 3), ("2026-12-11 08:00", 2)]:
        c.fs(ts, "pain", v)
    c.fs("2026-12-08 18:52", "weight_kg", 79.8)
    c.fs("2026-12-10 06:28", "sbp", 136, "lying")
    c.fs("2026-12-10 06:28", "dbp", 88, "lying")
    c.fs("2026-12-10 06:28", "hr", 104, "lying")
    c.fs("2026-12-10 06:30", "hr", 118, "sitting, lightheaded")
    c.fs("2026-12-10 06:30", "sbp", 128, "sitting")
    c.fs("2026-12-10 06:30", "dbp", 84, "sitting")

    L = c.lb
    for test, v, u, f in [("wbc", 11.2, "10*3/uL", "H"), ("hgb", 11.2, "g/dL", None), ("hct", 33.6, "%", None),
                          ("platelets", 148, "10*3/uL", "L"), ("creatinine", 0.78, "mg/dL", None), ("ast", 42, "U/L", "H"),
                          ("alt", 35, "U/L", None), ("bilirubin", 0.6, "mg/dL", None), ("uric_acid", 6.8, "mg/dL", "H"),
                          ("glucose", 92, "mg/dL", None), ("sodium", 136, "mmol/L", None), ("potassium", 3.9, "mmol/L", None),
                          ("albumin", 3.1, "g/dL", "L")]:
        L("2026-12-08 19:05", test, v, u, f)
    L("2026-12-08 19:15", "type_screen", None, "{result}", None, "O positive; antibody screen negative")
    L("2026-12-08 19:20", "protein_creatinine_ratio", 0.82, "mg/mg", "H")
    for test, v, u, f in [("hgb", 11.0, "g/dL", "L"), ("platelets", 141, "10*3/uL", "L"), ("ast", 44, "U/L", "H"),
                          ("alt", 36, "U/L", "H"), ("creatinine", 0.80, "mg/dL", None)]:
        L("2026-12-09 01:00", test, v, u, f)
    for test, v, u, f in [("hgb", 10.9, "g/dL", "L"), ("platelets", 139, "10*3/uL", "L"), ("ast", 41, "U/L", "H"),
                          ("alt", 34, "U/L", None), ("creatinine", 0.79, "mg/dL", None)]:
        L("2026-12-09 07:00", test, v, u, f)
    for test, v, u, f in [("hgb", 10.1, "g/dL", "L"), ("platelets", 132, "10*3/uL", "L"), ("fibrinogen", 298, "mg/dL", None),
                          ("inr", 1.0, "{INR}", None)]:
        L("2026-12-09 11:10", test, v, u, f)
    L("2026-12-09 12:40", "hgb", 9.7, "g/dL", "L")
    L("2026-12-09 12:40", "hct", 29.0, "%", "L")
    for test, v, u, f in [("hgb", 8.4, "g/dL", "L"), ("hct", 25.1, "%", "L"), ("platelets", 136, "10*3/uL", "L"),
                          ("creatinine", 0.76, "mg/dL", None), ("ast", 38, "U/L", "H"), ("alt", 33, "U/L", None)]:
        L("2026-12-10 05:10", test, v, u, f)
    L("2026-12-10 08:20", "type_screen", None, "{result}", None, "Crossmatch compatible, 1 unit issued 08:35")
    L("2026-12-10 16:00", "hgb", 9.3, "g/dL", "L")
    L("2026-12-11 05:00", "hgb", 9.1, "g/dL", "L")
    L("2026-12-12 05:00", "hgb", 9.2, "g/dL", "L")

    M = c.med
    M("2026-12-08 19:12", "labetalol", "20", "mg", "IV push", "severe-range BP 166/112 confirmed")
    M("2026-12-08 19:26", "labetalol", "40", "mg", "IV push", "BP 162/108 at 10 minutes")
    M("2026-12-08 19:30", "acetaminophen", "1000", "mg", "PO", "headache")
    M("2026-12-08 19:40", "magnesium sulfate", "4", "g", "IV over 20 minutes", "seizure prophylaxis, preeclampsia")
    M("2026-12-08 19:45", "lactated Ringer's", "50", "mL/hr", "IV continuous", "maintenance, total fluids 80 mL/hr")
    M("2026-12-08 20:00", "magnesium sulfate", "2", "g/hr", "IV continuous", "seizure prophylaxis, preeclampsia")
    for ts, rate in [("2026-12-08 20:35", 2), ("2026-12-08 21:05", 4), ("2026-12-08 21:35", 6), ("2026-12-08 22:05", 8),
                     ("2026-12-08 22:35", 10), ("2026-12-08 23:05", 12), ("2026-12-09 04:00", 14), ("2026-12-09 04:30", 16)]:
        M(ts, "oxytocin", str(rate), "mU/min", "IV continuous", "induction of labor")
    M("2026-12-09 01:10", "lidocaine 1.5% with epinephrine", "3", "mL", "epidural", "test dose")
    M("2026-12-09 01:13", "bupivacaine 0.125%", "10", "mL", "epidural", "labor analgesia")
    M("2026-12-09 01:18", "bupivacaine 0.0625% with fentanyl 2 mcg/mL", "10", "mL/hr", "epidural infusion",
      "labor analgesia")
    M("2026-12-09 10:32", "lidocaine 2% with epinephrine", "20", "mL", "epidural", "surgical anesthesia")
    M("2026-12-09 10:40", "cefazolin", "2", "g", "IV", "cesarean prophylaxis")
    M("2026-12-09 10:40", "azithromycin", "500", "mg", "IV", "cesarean prophylaxis, in labor")
    M("2026-12-09 10:58", "oxytocin", "30", "units/500 mL", "IV infusion, wide open", "uterine tone")
    M("2026-12-09 11:02", "carboprost tromethamine", "250", "mcg", "IM", "uterine atony with hemorrhage")
    M("2026-12-09 11:05", "lactated Ringer's", "1500", "mL", "IV bolus", "hemorrhage")
    M("2026-12-09 11:08", "tranexamic acid", "1", "g", "IV over 10 minutes", "postpartum hemorrhage")
    M("2026-12-09 11:12", "misoprostol", "800", "mcg", "rectal", "uterine atony")
    M("2026-12-09 11:18", "carboprost tromethamine", "250", "mcg", "IM", "uterine atony")
    M("2026-12-09 12:00", "oxytocin", "30", "units/500 mL", "IV infusion, 125 mL/hr", "postpartum uterine tone")
    for d in ("2026-12-09", "2026-12-10", "2026-12-11"):
        M(f"{d} 18:00", "acetaminophen", "1000", "mg", "PO", "post-cesarean pain")
        M(f"{d} 18:00", "ibuprofen", "600", "mg", "PO", "post-cesarean pain")
    M("2026-12-09 20:10", "oxycodone", "5", "mg", "PO", "pain 6/10")
    M("2026-12-10 08:40", "packed red blood cells", "1", "unit", "IV over 2 hours",
      "Postpartum hemorrhage, hemoglobin 8.4 with tachycardia")
    for d in ("2026-12-10", "2026-12-11", "2026-12-12"):
        M(f"{d} 09:00", "nifedipine extended release", "30", "mg", "PO", "preeclampsia, blood pressure")
        M(f"{d} 10:00", "ferrous sulfate", "325", "mg", "PO", "after postpartum hemorrhage")
    M("2026-12-10 20:00", "enoxaparin", "40", "mg", "subcutaneous", "VTE prophylaxis")
    M("2026-12-11 20:00", "enoxaparin", "40", "mg", "subcutaneous", "VTE prophylaxis")

    O = c.order
    O("2026-12-08 19:06", "lab", "CBC, CMP, uric acid, LDH, urine protein-creatinine ratio, type and screen")
    O("2026-12-08 19:06", "medication", "Labetalol IV per severe hypertension protocol")
    O("2026-12-08 19:20", "admission", "Admit to inpatient, Labor and Delivery, attending Lauren Castellano, MD")
    O("2026-12-08 19:25", "medication", "Magnesium sulfate 4 g IV load then 2 g/hr; continue 24 hours postpartum")
    O("2026-12-08 19:25", "nursing", "Foley catheter; hourly urine output, reflexes and respirations")
    O("2026-12-08 19:25", "nursing", "Blood pressure every 15 minutes until stable, then every 30 minutes in labor")
    O("2026-12-08 19:25", "procedure", "Induction of labor: transcervical balloon and oxytocin per protocol")
    O("2026-12-08 20:20", "procedure", "Transcervical balloon placed by Lauren Castellano, MD")
    O("2026-12-09 00:55", "procedure", "Labor epidural")
    O("2026-12-09 02:15", "procedure", "Artificial rupture of membranes, clear fluid")
    O("2026-12-09 03:50", "procedure", "Intrauterine pressure catheter placed")
    O("2026-12-09 10:00", "surgery", "Primary low transverse cesarean delivery; indication arrest of dilation")
    O("2026-12-09 10:00", "lab", "Crossmatch 2 units packed red blood cells")
    O("2026-12-09 11:05", "lab", "STAT CBC, fibrinogen, PT/INR")
    O("2026-12-10 08:15", "transfusion", "Transfuse 1 unit packed red blood cells over 2 hours. Reason: postpartum "
                                         "hemorrhage, hemoglobin 8.4 with tachycardia. Consent signed 08:12")
    O("2026-12-10 08:15", "medication", "Nifedipine ER 30 mg PO daily")
    O("2026-12-10 08:15", "lab", "Hemoglobin 4 hours after transfusion")
    O("2026-12-10 10:55", "medication", "Discontinue magnesium sulfate (24 hours after delivery)")
    O("2026-12-10 11:30", "nursing", "Remove Foley catheter")
    O("2026-12-12 11:00", "discharge", "Discharge home with infant")
    return c


def baby_chart() -> Chart:
    c = Chart(BABY)
    times = steps("2026-12-09 11:00", "2026-12-09 12:30", 30) + steps("2026-12-09 16:00", "2026-12-12 08:00", 480)
    for i, t in enumerate(times):
        c.fs(t, "temp_c", [36.8, 36.9, 36.8, 37.0][i % 4])
        c.fs(t, "hr", [142, 148, 138, 136][i % 4])
        c.fs(t, "rr", [48, 52, 44, 42][i % 4])
    c.fs("2026-12-09 10:55", "weight_kg", 3.18)
    c.fs("2026-12-10 08:00", "weight_kg", 3.105)
    c.fs("2026-12-11 08:00", "weight_kg", 3.012)
    c.fs("2026-12-12 08:00", "weight_kg", 2.996)
    c.fs("2026-12-10 11:00", "spo2", 98, "CCHD screen, right hand")
    c.fs("2026-12-10 11:00", "spo2", 99, "CCHD screen, foot")
    c.lb("2026-12-09 11:30", "type_screen", None, "{result}", None, "Cord blood: infant A positive, DAT negative")
    c.lb("2026-12-10 22:55", "bilirubin", 7.2, "mg/dL", None,
         "Transcutaneous at 36 hours; AAP 2022 phototherapy threshold 13.6 mg/dL for 37 weeks without neurotoxicity "
         "risk factors, 6.4 below it")
    c.med("2026-12-09 11:40", "phytonadione", "1", "mg", "IM", "newborn vitamin K prophylaxis")
    c.med("2026-12-09 11:40", "erythromycin 0.5% ophthalmic ointment", "1", "cm", "both eyes", "newborn eye prophylaxis")
    c.med("2026-12-09 15:00", "hepatitis B vaccine (recombinant)", "0.5", "mL", "IM", "newborn immunization")
    c.order("2026-12-09 11:05", "admission", "Admit newborn to mother-baby unit, attending Naomi Park, MD")
    c.order("2026-12-09 11:05", "order_set", "Routine newborn order set")
    c.order("2026-12-10 11:00", "procedure", "Newborn hearing screen: pass both ears")
    c.order("2026-12-10 11:00", "procedure", "CCHD pulse oximetry screen: pass")
    c.order("2026-12-10 11:30", "lab", "NC newborn metabolic screen collected")
    c.order("2026-12-12 10:30", "discharge", "Discharge home with mother")
    return c


def transcripts() -> dict:
    t1 = transcript_doc(
        "c5-t01", CSN, "L&D triage", [
            {"id": "rn", "role": "nurse", "name": "Carmen Ruiz, RN"},
            {"id": "dr", "role": "physician", "name": "Lauren Castellano, MD", "prov_id": OB},
            {"id": "pt", "role": "patient", "name": "Alyssa Moretz"},
            {"id": "fm", "role": "family", "name": "Partner"}],
        parse_turns(TRIAGE, "2026-12-08"), setting="obstetric_inpatient",
        consent="Verbal consent to ambient recording in triage, 12/08/2026 18:45")
    t2 = transcript_doc(
        "c5-t02", CSN, "Postpartum rounds, day 1", [
            {"id": "dr", "role": "physician", "name": "Lauren Castellano, MD", "prov_id": OB},
            {"id": "pt", "role": "patient", "name": "Alyssa Moretz"},
            {"id": "fm", "role": "family", "name": "Partner"}],
        parse_turns(ROUNDS, "2026-12-10"), setting="obstetric_inpatient",
        consent="Verbal consent to ambient recording, 12/10/2026 07:15")
    return {"c5-t01": t1, "c5-t02": t2, **prenatal_transcripts()}


def notes() -> list[dict]:
    return [{"note_id": nid, "csn": csn, "author_id": a, "kind": k, "service_from": f, "signed_ts": s,
             "status": "signed", "title": t, "path": f"notes/{file}"} for nid, csn, file, k, a, f, s, t in NOTES]


def q(nid: str, quote: str, kind: str = "provider_statement", assertion: str = "present") -> dict:
    file = next(n[2] for n in NOTES if n[0] == nid)
    return {"ref": f"note:{nid}", "kind": kind, "note_id": nid, "quote": quote, "assertion": assertion,
            **span(note_text(DIR, file), quote, nid)}


def ind(ref: str, value: str, label: str) -> dict:
    return {"ref": ref, "kind": "indicator", "value": value, "label": label}


GL = "ICD10CM-GUIDELINES-FY2027"


def rv(rule_id, citation, version="FY2027", version_id=GL):
    return {"rule_id": rule_id, "version": version, "version_id": version_id, "citation": citation}


def shifted(day: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=SHIFT_DAYS)).isoformat()


def em_by_time(minutes: int) -> tuple[str, int]:
    """Established office visit by total time on the date (CPT 2026): 99212 10, 99213 20, 99214 30, 99215 40 minutes."""
    for code, floor in (("99215", 40), ("99214", 30), ("99213", 20), ("99212", 10)):
        if minutes >= floor:
            return code, floor
    raise ValueError(minutes)


def pro_comparison() -> dict:
    """The obstetric group's professional services: the actual 2026 global package, pending until the postpartum visit,
    and the same care repriced as if the whole pregnancy came 24 days later (labor from the evening of 1 January 2027,
    cesarean on 2 January at 37w3d)."""
    pct = PAYERS[PAYER]["pricing"]["professional_pct_of_medicare"]
    pay = lambda x, n=1: money(x["amount"] * n * pct)  # noqa: E731
    px = lambda x: {"amount": pay(x), "version_id": x["version_id"]}  # noqa: E731
    glob = pfs("59510", "2026")
    labor1, labor2, delivery = pfs("59081", "2027"), pfs("59083", "2027"), pfs("59502", "2027")
    pp1, pp2, dc = pfs("99232", "2027"), pfs("99232", "2027"), pfs("99238", "2027")
    pp_bp, pp_visit = pfs("99213", "2027", "nonfacility"), pfs("99214", "2027", "nonfacility")
    visits = [(shifted(d), ga, minutes, what) for d, ga, _p, _s, _d, _w, minutes, what in PRENATAL]
    before = [v for v in visits if v[0] < NC_EM_FROM]
    after = [v for v in visits if v[0] >= NC_EM_FROM]
    ante_code = "59426" if len(before) >= 7 else "59425"
    ante = pfs(ante_code, "2026", "nonfacility")
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    lines_2027 = [{"date": before[-1][0], "code": ante_code, "modifiers": [], "units": 1,
                   "what": f"Antepartum care only for the {len(before)} visits before 1 September 2026 "
                           f"({', '.join(md(v[0]) for v in before)}), under the 2026 rules",
                   "rule": "NC Medicaid moves prenatal visits to E/M with TH from 1 September 2026 for deliveries in "
                           "2027; visits before that date stay under the 2026 rules (59425 for 4 to 6 visits, 59426 "
                           "for 7 or more, E/M for 3 or fewer; AMA transition FAQ)",
                   **px(ante)}]
    for d, ga, minutes, what in after:
        code, floor = em_by_time(minutes)
        lines_2027.append({
            "date": d, "code": code, "modifiers": ["TH"], "units": 1, "patient_status": "established",
            "what": f"Prenatal visit at {ga} as an E/M visit with TH",
            "level_basis": f"Total time {minutes} minutes on the visit date ({code} needs {floor}); {what[0].lower()}"
                           f"{what[1:]}",
            **px(pfs(code, "2026", "nonfacility"))})
    lines_2027 += [
        {"date": "2027-01-01", "code": "59081", "modifiers": [], "units": 1,
         "what": "Initial day of labor management, complex", **px(labor1)},
        {"date": "2027-01-02", "code": "59083", "modifiers": [], "units": 1,
         "what": "Later day of labor management, complex", **px(labor2)},
        {"date": "2027-01-02", "code": "59502", "modifiers": [], "units": 1,
         "what": "Primary cesarean delivery; includes postpartum care on the delivery date", **px(delivery)},
        {"date": "2027-01-03", "code": "99232", "modifiers": [], "units": 1, "what": "Postpartum hospital day 1",
         **px(pp1)},
        {"date": "2027-01-04", "code": "99232", "modifiers": [], "units": 1, "what": "Postpartum hospital day 2",
         **px(pp2)},
        {"date": "2027-01-05", "code": "99238", "modifiers": [], "units": 1, "what": "Hospital discharge day",
         **px(dc)},
        {"date": "2027-01-08", "code": "99213", "modifiers": ["TH"], "units": 1, "forecast": True,
         "patient_status": "established", "what": "Blood pressure check 3 days after discharge",
         "level_basis": "Forecast: low decision making for a blood pressure check on a stable nifedipine dose",
         **px(pp_bp)},
        {"date": "2027-02-13", "code": "99214", "modifiers": ["TH"], "units": 1, "forecast": True,
         "patient_status": "established", "what": "Comprehensive postpartum visit, 6 weeks after delivery",
         "level_basis": "Forecast: moderate decision making (preeclampsia on nifedipine with prescription drug "
                        "management, follow-up of the anemia, contraception and mood screening)",
         **px(pp_visit)},
    ]
    total_2027 = money(sum(l["amount"] for l in lines_2027))
    alt_59426 = pfs("59426", "2026", "nonfacility")
    return {
        "actual_2026": {
            "delivery_date": "2026-12-09", "claim": "837P, Contoso Health Medical Group OB/GYN (Simulated)",
            "status": "pending",
            "lines": [{"date": "2026-12-09", "code": "59510", "modifiers": [], "units": 1,
                       "what": "Global cesarean package: prenatal care, cesarean delivery and postpartum care",
                       "status": "pending until the postpartum visit", **px(glob)}],
            "total": pay(glob), "pricing": dict(glob, pct_of_medicare=pct),
            "package": {
                "status": "pending",
                "bill_after": "the comprehensive postpartum visit, about 6 weeks after delivery (1/20/2027)",
                "f_codes": [{"code": "0500F", "date": "2026-05-14", "status": "captured",
                             "what": "Initial prenatal care visit", "charge_id": "C5-PC-08"},
                            {"code": "0503F", "date": None, "status": "due at the postpartum visit",
                             "what": "Postpartum care visit"}],
                "crossover": "Postpartum care falls in 2027, after global codes leave NC Medicaid's fee schedule on "
                             "1 January 2027. The practice settles with AmeriHealth how the plan takes a package that "
                             "began in 2026; CMS lets payers accept the 2026 codes through 31 December 2027 for "
                             "episodes begun in 2026.",
                "rules": ["NC Medicaid billing guide v37, section 3.16 (the global obstetric claim carries 0500F with "
                          "the date of the first prenatal visit)",
                          "NC Medicaid F-code FAQ (bill the global package after postpartum care, with 0503F)",
                          "ICD-10-CM Official Guidelines FY2027, Section I.C.15.b.5 (Z37.0 on the maternal delivery "
                          "record)"]},
            "calendar_days": [
                {"date": "2026-12-08", "labor": True, "note": "Admitted 19:20, labor from 21:40"},
                {"date": "2026-12-09", "labor": True, "delivery": "10:55", "note": "Cesarean for arrest of dilation"}],
        },
        "repriced_2027": {
            "delivery_date": "2027-01-02", "labor_start": "2027-01-01T21:40:00", "edd": shifted("2026-12-27"),
            "gestational_age_at_delivery": "37w3d",
            "assumption": f"The whole pregnancy shifted by {SHIFT_DAYS} days, EDD included (12/27/2026 becomes "
                          f"1/20/2027), so labor starts on the evening of 1 January 2027, the cesarean is on 2 January "
                          f"2027 at 37w3d, and the prenatal visits move with it.",
            "transition": f"{len(before)} visits fall before 1 September 2026 and stay under the 2026 rules "
                          f"({ante_code}); {len(after)} visits from {md(after[0][0])} are E/M visits with TH.",
            "patient_status": "Established at every E/M visit, since the group's obstetricians saw her from 6/7/2026, "
                              "within 3 years (CPT new versus established patient rule).",
            "follow_up_basis": "The discharge summary's plan moves with the stay, with the blood pressure check 3 days "
                               "after discharge (12/15/2026 becomes 1/8/2027) and the comprehensive postpartum visit 6 "
                               "weeks after delivery (1/2/2027 plus 42 days is 2/13/2027).",
            "pricing": "Each line priced on its own and rounded to the cent, as a claim is.",
            "lines": lines_2027, "total": total_2027,
            "calendar_days": [
                {"date": "2027-01-01", "level": "complex", "code_2027": "59081",
                 "reason": "Preeclampsia with severe features: severe-range pressures treated with IV labetalol and a "
                           "magnesium infusion, so her conditions needed added management during labor"},
                {"date": "2027-01-02", "level": "complex", "code_2027": "59083",
                 "reason": "Magnesium continued for preeclampsia, and arrest of dilation led to the cesarean"}],
            "not_continuous": "The physicians saw her at intervals overnight rather than in continuous attendance, so "
                              "each calendar date is its own labor service.",
            "alternative_antepartum": {"code": "59426", "units": 1, **px(alt_59426),
                                       "rule": "CPT's transition FAQ: 7 or more prenatal visits in 2026 may be reported "
                                               "with 59426 at the end of 2026, if the payer allows"},
            "not_billed": ["No E/M on the delivery date, because 59502 includes postpartum care that day",
                           "59623 (no uterine tamponade was placed)", "59433/59434 (no third- or fourth-degree repair)"],
        },
        "difference": money(total_2027 - pay(glob)),
        "pct_of_medicare": pct,
        "pricing_note": f"The plan's professional rates are modeled at {pct:.0%} of the Medicare physician fee schedule "
                        "(NC locality, non-APM conversion factor), as the profile sets them; NC Medicaid publishes its "
                        "own fee schedule, so the amounts are illustrative. CY2026 rates for 2026 dates, CY2027 rates "
                        "for 2027 dates.",
        "sources": [{"rule_id": "CPT2027-LABOR", "citation": "AMA, FAQs: CPT 2027 coding for labor management (5 Nov "
                     "2026) and for maternity care spanning the transition date"},
                    {"rule_id": "NCMEDICAID-MATERNITY-2027", "citation": "NC Medicaid bulletin, 10 July 2026, transition "
                     "to the AMA maternity CPT 2027 code changes"}],
        "cpt_notice": "CPT © American Medical Association. All rights reserved.",
    }


def build() -> dict:
    mc, bc, trs = mother_chart(), baby_chart(), transcripts()
    pencs, pfs_rows, plabs = prenatal()
    mrows, brows = mc.rows(), bc.rows()
    billed_dx = [("O621", "Y"), ("O1413", "Y"), ("Z370", None), ("Z3A37", None)]
    expected_dx = [("O1414", "Y"), ("O621", "N"), ("O721", "N"), ("Z370", None), ("Z3A37", None)]
    # Principal procedure first, then the others in the order they were done (balloon 20:20, oxytocin 20:35).
    px = [("10D00Z1", "2026-12-09"), ("0U7C7DJ", "2026-12-08"), ("3E033VJ", "2026-12-08"), ("10907ZC", "2026-12-09"),
          ("30233N1", "2026-12-10")]
    baby_px = [("3E0234Z", "2026-12-09")]
    level = {"O1413": "MCC", "O721": "CC", "D62": "CC"}
    billed, fixed, after_query = nc_drg("786", CCN), nc_drg("788", CCN), nc_drg("787", CCN)
    newborn = nc_drg("795", CCN)
    delta = money(fixed["price"] - billed["price"])
    stay = dict(age=27, sex="F", discharge_date="2026-12-12", los=4, px=[c for c, _ in px])
    nb = dict(age=0, sex="F", discharge_date="2026-12-12", los=3, age_days_admit=0, age_days_discharge=3,
              px=[c for c, _ in baby_px])
    query_dx = expected_dx[:3] + [("O9081", "N"), ("D62", "N")] + expected_dx[3:]
    grouper = grouped({
        "c5_as_billed": (claim(dx=billed_dx, **stay), "786"),
        "c5_with_findings": (claim(dx=expected_dx, **stay), "788"),
        "c5_if_query_answered": (claim(dx=query_dx, **stay), "787"),
        "c5_newborn_as_billed": (claim(dx=[("Z3800", None), ("Z23", None)], **nb), "795"),
        "c5_newborn_with_findings": (claim(dx=[("Z3801", None), ("Z23", None)], **nb), "795"),
    })
    birth_fields = {
        "mother": {"date_first_prenatal_visit": "2026-05-14", "total_prenatal_visits": 11, "height_in": 65,
                   "prepregnancy_weight_lb": 148, "delivery_weight_lb": 176, "wic": True,
                   "previous_live_births_now_living": 0, "previous_live_births_now_dead": 0,
                   "other_pregnancy_outcomes": 0, "cigarettes_any_trimester": False,
                   "principal_source_of_payment": "Medicaid"},
        "risk_factors": {"prepregnancy_diabetes": False, "gestational_diabetes": False,
                         "prepregnancy_hypertension": False, "gestational_hypertension": True, "eclampsia": False,
                         "previous_preterm_birth": False, "infertility_treatment": False, "previous_cesarean": False,
                         "previous_cesarean_count": 0},
        "infections_present_or_treated": {"none": True},
        "obstetric_procedures": {"cervical_cerclage": False, "tocolysis": False, "external_cephalic_version": "none"},
        "onset_of_labor": {"premature_rupture_12h_or_more": False, "precipitous": False, "prolonged_20h_or_more": False},
        "characteristics_of_labor_and_delivery": {"induction": True, "augmentation": False, "non_vertex": False,
                                                   "steroids_for_fetal_lung": False, "antibiotics_during_labor": False,
                                                   "clinical_chorioamnionitis": False, "moderate_heavy_meconium": False,
                                                   "fetal_intolerance_of_labor": False, "epidural_or_spinal": True},
        "method_of_delivery": {"forceps_attempted": False, "vacuum_attempted": False, "fetal_presentation": "cephalic",
                               "final_route": "cesarean", "trial_of_labor_attempted": True},
        "maternal_morbidity": {"maternal_transfusion": False, "third_or_fourth_degree_laceration": False,
                               "ruptured_uterus": False, "unplanned_hysterectomy": False, "icu_admission": False,
                               "unplanned_or_procedure_after_delivery": False},
        "newborn": {"birthweight_g": 3180, "obstetric_estimate_weeks": 37, "apgar_1": 8, "apgar_5": 9, "plurality": 1,
                    "abnormal_conditions": {"none": True}, "congenital_anomalies": {"none": True},
                    "transferred_within_24h": False, "living_at_report": True, "breastfed_at_discharge": True},
        "attendant": {"name": "Lauren Castellano, MD", "title": "MD"},
    }
    case = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "title": "Preeclampsia with severe features, induction, primary cesarean and postpartum hemorrhage, with the "
                 "newborn",
        "patients": [
            {"pat_id": PAT, "mrn": "88551098", "name": "Alyssa N. Moretz", "sex": "F", "birth_date": "1999-04-03",
             "zip": "28205", "payer_id": PAYER},
            {"pat_id": BABY_PAT, "mrn": "88551099", "name": "Girl Alyssa Moretz", "sex": "F", "birth_date": "2026-12-09",
             "zip": "28205", "payer_id": PAYER}],
        "encounters": [
            {"csn": CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "obstetric_inpatient", "template": "births",
             "service_line": "Women's Services", "admit_ts": ARRIVE, "discharge_ts": DISCH, "attending_id": OB,
             "payer_id": PAYER, "hsp_account_id": HAR, "mother_csn": None, "episode_id": EPISODE, "chart_level": True,
             "case_id": CASE_ID, "status": "discharged",
             "adt": [{"ts": ARRIVE, "event": "arrival", "unit": "L&D triage", "patient_class": "outpatient"},
                     {"ts": "2026-12-08T19:20:00", "event": "inpatient_order", "unit": "Labor and Delivery",
                      "patient_class": "inpatient"},
                     {"ts": "2026-12-09T10:30:00", "event": "transfer", "unit": "Obstetric OR",
                      "patient_class": "inpatient"},
                     {"ts": "2026-12-09T11:55:00", "event": "transfer", "unit": "Obstetric PACU",
                      "patient_class": "inpatient"},
                     {"ts": "2026-12-09T14:00:00", "event": "transfer", "unit": "Mother-Baby Unit",
                      "patient_class": "inpatient"},
                     {"ts": DISCH, "event": "discharge", "unit": "Mother-Baby Unit", "patient_class": "inpatient",
                      "disposition": "01 home or self-care"}],
             "coding": {"final_coded_ts": "2026-12-14T08:20:00", "coder": "HIM inpatient coder (Simulated)"}},
            {"csn": BABY, "pat_id": BABY_PAT, "hospital_id": HOSP, "setting": "newborn", "template": "newborn",
             "service_line": "Newborn", "admit_ts": DELIVERY, "discharge_ts": DISCH, "attending_id": PEDS,
             "payer_id": PAYER, "hsp_account_id": BABY_HAR, "mother_csn": CSN, "episode_id": EPISODE,
             "chart_level": True, "case_id": CASE_ID, "status": "discharged",
             "coding": {"final_coded_ts": "2026-12-13T15:05:00", "coder": "HIM coder (Simulated)"}},
            *pencs],
        "hsp_accounts": [
            {"hsp_account_id": HAR, "pat_id": PAT, "hospital_id": HOSP, "payer_id": PAYER, "account_class": "inpatient",
             "admit_date": "2026-12-08", "discharge_date": "2026-12-12", "total_charges": 36480.00},
            {"hsp_account_id": BABY_HAR, "pat_id": BABY_PAT, "hospital_id": HOSP, "payer_id": PAYER,
             "account_class": "inpatient", "admit_date": "2026-12-09", "discharge_date": "2026-12-12",
             "total_charges": 4120.00}],
        "account_dx": [{"hsp_account_id": HAR, "line": i, "code": c, "poa": p, "version_id": "icd10cm-fy2027",
                        "source": "final"} for i, (c, p) in enumerate(billed_dx, 1)] +
                      [{"hsp_account_id": BABY_HAR, "line": i, "code": c, "poa": None, "version_id": "icd10cm-fy2027",
                        "source": "final"} for i, c in enumerate(["Z3800", "Z23"], 1)],
        "account_px": [{"hsp_account_id": HAR, "line": i, "code": c, "px_date": d, "version_id": "icd10pcs-fy2027"}
                       for i, (c, d) in enumerate(px, 1)] +
                      [{"hsp_account_id": BABY_HAR, "line": i, "code": c, "px_date": d, "version_id": "icd10pcs-fy2027"}
                       for i, (c, d) in enumerate(baby_px, 1)],
        "account_drg": [
            {"hsp_account_id": HAR, "kind": "billed", "grouper_version": "msdrg-v44", "drg": "786", "mdc": "14",
             "weight": billed["weight"], "price": billed["price"], "payer_id": PAYER,
             "computed_ts": "2026-12-14T08:20:00", "weight_version_id": billed["version_id"]},
            {"hsp_account_id": BABY_HAR, "kind": "billed", "grouper_version": "msdrg-v44", "drg": "795", "mdc": "15",
             "weight": newborn["weight"], "price": newborn["price"], "payer_id": PAYER,
             "computed_ts": "2026-12-13T15:05:00", "weight_version_id": newborn["version_id"]}],
        "pro_charges": [
            {"charge_id": "C5-PC-01", "csn": CSN, "prov_id": OB, "dos": "2026-12-09", "code": "59510", "modifiers": [],
             "units": 1, "dx": ["O1414", "O621", "O721", "Z370", "Z3A37"], "billed_amount": 5800.00, "status": "pending",
             "note": "Global cesarean package held by the OB group's billing office until the postpartum visit, as NC "
                     "Medicaid's F-code FAQ asks; 0500F is captured and 0503F follows at the postpartum visit."},
            {"charge_id": "C5-PC-08", "csn": prenatal_csn(1), "prov_id": OB, "dos": "2026-05-14", "code": "0500F",
             "modifiers": [], "units": 1, "dx": ["Z3401"], "billed_amount": 0.00, "status": "pending",
             "note": "Initial prenatal care visit (Category II), captured for the global claim (NC Medicaid billing "
                     "guide v37, section 3.16)."},
            {"charge_id": "C5-PC-02", "csn": CSN, "prov_id": ANES, "dos": "2026-12-09", "code": "01967",
             "modifiers": ["AA"], "units": 1, "dx": ["O1414", "Z3A37"], "billed_amount": 1650.00, "status": "submitted",
             "anesthesia_minutes": 565, "note": "Neuraxial labor analgesia 01:05 to 10:30."},
            {"charge_id": "C5-PC-03", "csn": CSN, "prov_id": ANES, "dos": "2026-12-09", "code": "01968",
             "modifiers": ["AA"], "units": 1, "dx": ["O621", "O1414", "Z3A37"], "billed_amount": 700.00,
             "status": "submitted", "anesthesia_minutes": 82, "note": "Add-on for cesarean after labor epidural."},
            {"charge_id": "C5-PC-04", "csn": BABY, "prov_id": PEDS, "dos": "2026-12-09", "code": "99460", "modifiers": [],
             "units": 1, "dx": ["Z3801"], "billed_amount": 310.00, "status": "submitted"},
            {"charge_id": "C5-PC-05", "csn": BABY, "prov_id": PEDS, "dos": "2026-12-10", "code": "99462", "modifiers": [],
             "units": 1, "dx": ["Z3801"], "billed_amount": 150.00, "status": "submitted"},
            {"charge_id": "C5-PC-06", "csn": BABY, "prov_id": PEDS, "dos": "2026-12-11", "code": "99462", "modifiers": [],
             "units": 1, "dx": ["Z3801"], "billed_amount": 150.00, "status": "submitted"},
            {"charge_id": "C5-PC-07", "csn": BABY, "prov_id": PEDS, "dos": "2026-12-12", "code": "99238", "modifiers": [],
             "units": 1, "dx": ["Z3801"], "billed_amount": 240.00, "status": "submitted"}],
        "claims": [
            {"claim_id": "C5-837I-01", "kind": "837I", "hsp_account_id": HAR, "charge_ids": None, "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": 36480.00, "submitted_ts": None, "status": "drafted",
             "type_of_bill": "0111", "statement_from": "2026-12-08", "statement_to": "2026-12-12",
             "note": "Final coded this morning; scheduled for tonight's batch."},
            {"claim_id": "C5-837I-02", "kind": "837I", "hsp_account_id": BABY_HAR, "charge_ids": None, "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": 4120.00, "submitted_ts": None, "status": "drafted",
             "type_of_bill": "0111", "statement_from": "2026-12-09", "statement_to": "2026-12-12"},
            {"claim_id": "C5-837P-01", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C5-PC-01", "C5-PC-08"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 5800.00,
             "submitted_ts": None, "status": "pending",
             "note": "Held until postpartum care is complete (about 1/20/2027); the plan's answer on billing a package "
                     "that crosses into 2027 decides the codes."},
            {"claim_id": "C5-837P-02", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C5-PC-02", "C5-PC-03"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 2350.00,
             "submitted_ts": "2026-12-11T19:00:00", "status": "submitted"},
            {"claim_id": "C5-837P-03", "kind": "837P", "hsp_account_id": None,
             "charge_ids": ["C5-PC-04", "C5-PC-05", "C5-PC-06", "C5-PC-07"], "payer_id": PAYER, "frequency": "1",
             "original_claim_id": None, "billed": 850.00, "submitted_ts": "2026-12-12T19:00:00", "status": "submitted"}],
        "remits": [], "cdi_queries": [],
        "flowsheet": mrows["flowsheet"] + brows["flowsheet"] + pfs_rows,
        "lab": mrows["lab"] + brows["lab"] + plabs,
        "mar": mrows["mar"] + brows["mar"],
        "orders": mrows["orders"] + brows["orders"],
        "notes": notes(),
        "transcripts": [{"transcript_id": tid, "csn": d["encounter_id"], "ts_start": d["start"], "ts_end": d["end"],
                         "path": f"transcripts/{tid}.json", "source": "ambient_synthetic", "attribution": None}
                        for tid, d in trs.items()],
        "problem_list": [],
        "ob_episode": [{"episode_id": EPISODE, "pat_id": PAT, "start_date": "2026-05-14", "edd": "2026-12-27",
                        "gravida": 1, "para": 0, "prior_cesareans": 0, "status": "delivered",
                        "first_visit_date": "2026-05-14", "visits_2026": 11, "visits_2027": 0,
                        "lmp": "2026-03-22", "dating": "LMP confirmed by 7-week ultrasound",
                        "blood_type": "O positive", "gbs": "negative"}],
        "ob_delivery": [{"csn": CSN, "episode_id": EPISODE, "baby_csn": BABY, "delivery_ts": DELIVERY,
                         "labor_start_ts": LABOR_START, "method": "primary_cesarean", "presentation": "vertex",
                         "ga_weeks": 37, "ga_days": 3, "plurality": 1, "induction": True, "augmentation": False,
                         "episiotomy": False, "laceration_degree": None, "qbl_ml": 1250, "apgar1": 8, "apgar5": 9,
                         "birth_weight_g": 3180, "nicu": False, "outcome": "live_birth",
                         "induction_start_ts": "2026-12-08T20:20:00", "rom_ts": "2026-12-09T02:15:00",
                         "rom_type": "artificial", "epidural_ts": "2026-12-09T01:05:00",
                         "cesarean_decision_ts": "2026-12-09T10:00:00", "incision_ts": "2026-12-09T10:48:00",
                         "indication": "arrest of dilation", "trial_of_labor": True,
                         "recorded_history_at_admission": {"gravida": 1, "para": 1, "term": 1, "preterm": 0,
                                                           "abortions": 0, "living": 1,
                                                           "recorded_ts": "2026-12-09T11:40:00",
                                                           "source": "delivery summary, OB history at delivery admission"}}],
        "birth_certificate": [{"baby_csn": BABY, "fields": birth_fields, "filed_ts": None, "due_date": "2026-12-19",
                               "status": "draft", "worksheet": "NCHS facility worksheet (2003 revision) in NCDAVE",
                               "prepared_by": "Birth registrar, Lakeshore (Simulated)",
                               "prepared_ts": "2026-12-11T15:30:00"}],
    }

    t1, t2 = trs["c5-t01"], trs["c5-t02"]
    findings = [
        {"finding_id": "c5-f01", "csn": CSN, "hsp_account_id": HAR, "module": "births", "type": "invalid_for_setting",
         "record": "facility_claim", "code_from": "O1413", "code_to": "O1414", "poa_from": "Y", "poa_to": "Y",
         "summary": "She delivered during this admission, so preeclampsia with severe features takes the in-childbirth "
                    "code O14.14. The billed O14.13 is the antepartum third-trimester code and an MCC; O14.14 is "
                    "neither a CC nor an MCC, so the DRG comes down from 786.",
         "evidence": [q("c5-n01", "preeclampsia with severe features"),
                      q("c5-n12", "1. Preeclampsia with severe features"),
                      q("c5-n08", "Date and time: 12/09/2026 10:55."),
                      ind("ob_delivery:9100000005", "cesarean 12/09/2026 10:55", "Delivery during this admission")],
         "rule": {"rule_id": "GL-CH15-IN-CHILDBIRTH", "citation": "ICD-10-CM Official Guidelines FY2027, Section "
                  "I.C.15.a.3", "decides": "Whenever delivery occurs during the admission and the complication has an "
                                           "in-childbirth code, the in-childbirth code is assigned."},
         "rule_versions": [rv("GL-CH15-IN-CHILDBIRTH", "Section I.C.15.a.3 (p.63)")],
         "cc_mcc": {"from": "MCC", "to": None, "table": "FY2027 Tables 6I and 6J"},
         "confidence": "high", "direction": "down", "dollars_delta": delta, "quality": None, "status": "open",
         "action_ids": ["c5-a01", "c5-a02"]},
        {"finding_id": "c5-f02", "csn": CSN, "hsp_account_id": HAR, "module": "births", "type": "sequencing",
         "record": "facility_claim", "code_from": "O621", "code_to": "O1414", "poa_from": None, "poa_to": None,
         "summary": "She was admitted for preeclampsia with severe features; the arrest of dilation that led to the "
                    "cesarean came later in labor. The condition that prompted the admission is the principal diagnosis, "
                    "and the arrest of dilation becomes a secondary code.",
         "evidence": [q("c5-n01", "Admit to Labor and Delivery for delivery at 37 weeks per ACOG guidance for preeclampsia "
                                  "with severe features."),
                      q("c5-n06", "Arrest of dilation: no cervical change at 6 cm for\nmore than 4 hours")],
         "rule": {"rule_id": "GL-CH15-PDX-DELIVERY", "citation": "ICD-10-CM Official Guidelines FY2027, Section "
                  "I.C.15.b.4", "decides": "When the reason for admission is unrelated to the condition that led to the "
                                           "cesarean, the condition related to the reason for admission is principal."},
         "rule_versions": [rv("GL-CH15-PDX-DELIVERY", "Section I.C.15.b.4 (p.65)")],
         "confidence": "high", "direction": "neutral", "dollars_delta": 0.0,
         "dollars_note": "With O14.14 as principal, O72.1 is no longer a CC (PDX collection 1402), so the corrected DRG "
                         "is 788.",
         "quality": None, "status": "open", "action_ids": ["c5-a02"]},
        {"finding_id": "c5-f03", "csn": CSN, "hsp_account_id": HAR, "module": "quality", "type": "poa",
         "record": "facility_claim", "code_from": "O621", "code_to": "O621", "poa_from": "Y", "poa_to": "N",
         "summary": "Arrest of dilation developed in labor, hours after the inpatient order at 19:20 on 12/08, so its "
                    "present-on-admission flag is N.",
         "evidence": [q("c5-n06", "Arrest of dilation: no cervical change at 6 cm for\nmore than 4 hours"),
                      ind("flowsheet:cervix_cm@2026-12-09T09:50:00", "6 cm since 05:40", "Cervix")],
         "rule": {"rule_id": "GL-POA", "citation": "ICD-10-CM Official Guidelines FY2027, Appendix I",
                  "decides": "A condition not present when the inpatient order is written is N."},
         "rule_versions": [rv("GL-POA", "Appendix I (p.116)")],
         "confidence": "high", "direction": "neutral", "dollars_delta": 0.0,
         "quality": {"pc07": "No effect, since arrest of dilation is neither a severe obstetric complication nor a risk "
                             "variable."},
         "status": "open", "action_ids": ["c5-a02"]},
        {"finding_id": "c5-f04", "csn": CSN, "hsp_account_id": HAR, "module": "births", "type": "documented_not_coded",
         "record": "facility_claim", "code_from": None, "code_to": "O721", "poa_from": None, "poa_to": "N",
         "summary": "The operative note documents uterine atony with postpartum hemorrhage, quantitative blood loss "
                    "1,250 mL. The final codes leave it out. O72.1 is on the CC list, but with O14.14 as principal it "
                    "doesn't count as a CC, so it doesn't move the DRG.",
         "evidence": [q("c5-n07", "Uterine atony with postpartum hemorrhage, quantitative blood loss 1,250 mL"),
                      q("c5-n07", "2. Uterine atony with postpartum hemorrhage."),
                      q("c5-n10", "postpartum hemorrhage from uterine atony (QBL 1,250 mL)"),
                      ind("flowsheet:qbl_ml@2026-12-09T11:34:00", "1,250 mL", "Quantitative blood loss")],
         "rule": {"rule_id": "GL-ADDITIONAL-DIAGNOSES", "citation": "ICD-10-CM Official Guidelines FY2027, Sections III "
                  "and I.C.15.b.4; index entry Delivery, complicated by, hemorrhage, postpartum NEC (atonic) O72.1",
                  "decides": "A complication of the delivery is coded as an additional diagnosis."},
         "rule_versions": [rv("GL-ADDITIONAL-DIAGNOSES", "Section III"),
                           rv("GL-POA", "Appendix I (p.116)")],
         "cc_mcc": {"level": "CC", "pdx_excluded": True, "pdx_collection": "1402", "table": "FY2027 Table 6K"},
         "confidence": "high", "direction": "up", "dollars_delta": 0.0,
         "quality": {"state_file": "Adds the hemorrhage to the NC discharge data"},
         "status": "open", "action_ids": ["c5-a02"]},
        {"finding_id": "c5-f05", "csn": CSN, "hsp_account_id": HAR, "module": "births", "type": "missing_documentation",
         "record": "facility_claim", "code_from": None, "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "Hemoglobin fell from 11.2 to 8.4 after a 1,250 mL hemorrhage, with tachycardia and lightheadedness, "
                    "and she received 1 unit of red cells and iron. No provider names a diagnosis for it, so a "
                    "multiple-choice query goes to Dr. Castellano.",
         "evidence": [ind("lab:hgb@2026-12-08T19:05:00", "11.2 g/dL", "Hemoglobin on admission"),
                      ind("lab:hgb@2026-12-10T05:10:00", "8.4 g/dL", "Hemoglobin, postpartum day 1"),
                      ind("mar:packed red blood cells@2026-12-10T08:40:00", "1 unit", "Transfusion"),
                      q("c5-n10", "Hemoglobin 8.4 after the hemorrhage, with tachycardia to 112-118 and lightheadedness "
                                  "on sitting."),
                      q("c5-n09", "reported feeling lightheaded", kind="indicator"),
                      find_turn(t2, "Your heart rate is 112 lying down and your blood count this morning is 8.4.")],
         "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": "ICD-10-CM Official Guidelines FY2027, Sections "
                  "I.A.19 and III.B", "decides": "Lab values and transfusion are indicators; the diagnosis needs the "
                                                 "provider's statement."},
         "rule_versions": [rv("GL-PROVIDER-DOCUMENTATION", "Sections I.A.19, III.B"),
                           rv("QUERY-TEMPLATE", "AHIMA/ACDIS 2026 update", "2026", "AHIMA-ACDIS-QUERY-2026")],
         "confidence": "high", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "action_ids": ["c5-a03"]},
        {"finding_id": "c5-f06", "csn": CSN, "hsp_account_id": HAR, "module": "quality", "type": "record_mismatch",
         "record": "ecqm", "code_from": None, "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "The delivery summary's OB history at admission says G1 P1, counting this birth; the prenatal record "
                    "and the H&P say G1 P0. PC-02 still counts her as nulliparous because her gravidity is 1, so the "
                    "measure doesn't change. The summary is corrected so the record and the eCQM file match the "
                    "prenatal record.",
         "evidence": [q("c5-n08", "Gravida 1   Para 1   Term 1   Preterm 0   Abortions 0   Living 1"),
                      q("c5-n01", "G1P0. This is her first pregnancy."),
                      ind(f"ob_episode:{EPISODE}", "gravida 1, para 0", "Prenatal record")],
         "rule": {"rule_id": "ECQM-PC02", "citation": "CMS334v7.1 (PC-02 Cesarean Birth), 2026 reporting period; "
                  "nulliparous: last gravidity before delivery 1, or parity 0, or no previous term and preterm births",
                  "decides": "Any one of the three places her in the denominator; with gravidity 1, the recorded "
                             "parity doesn't move her out."},
         "rule_versions": [{"rule_id": "ECQM-PC02", "version": "CMS334v7.1", "version_id": "ECQM-2026",
                            "citation": "eCQI Resource Center, CMS334v7.1, 2026 performance period"}],
         "confidence": "high", "direction": "neutral", "dollars_delta": None,
         "quality": {"pc02": {"truth": {"denominator": True, "numerator": True},
                              "as_recorded": {"denominator": True, "numerator": True, "basis": "gravidity 1"},
                              "effect": "No change, since gravidity 1 already places her in the denominator and "
                                        "the cesarean in the numerator."}},
         "status": "open", "action_ids": ["c5-a04"]},
        {"finding_id": "c5-f07", "csn": BABY, "hsp_account_id": BABY_HAR, "module": "crossrecord",
         "type": "record_mismatch", "record": "birth_certificate", "code_from": None, "code_to": None,
         "poa_from": None, "poa_to": None,
         "summary": "The birth certificate worksheet leaves maternal transfusion unchecked, while the mother received "
                    "1 unit of red cells on 12/10 and the claim carries 30233N1. The worksheet is due in NCDAVE by "
                    "19 December.",
         "evidence": [ind("mar:packed red blood cells@2026-12-10T08:40:00", "1 unit", "Transfusion"),
                      ind("account_px:7300000005#5", "30233N1 on 12/10/2026", "Procedure code"),
                      q("c5-n12", "she received 1 unit of packed red blood cells")],
         "rule": {"rule_id": "VITAL-NC-WORKSHEET", "citation": "NCHS Guide to Completing the Facility Worksheets for the "
                  "Certificate of Live Birth (maternal morbidity: maternal transfusion); NC G.S. 130A-101, filing "
                  "within 10 days", "decides": "Any transfusion of whole blood or red cells associated with labor and "
                                               "delivery is checked."},
         "rule_versions": [{"rule_id": "VITAL-NC-WORKSHEET", "version": "2003-revision", "version_id": "NCHS-WORKSHEET",
                            "citation": "NCHS facility worksheet, 2003 revision"}],
         "confidence": "high", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "due": "2026-12-19", "action_ids": ["c5-a05"]},
        {"finding_id": "c5-f08", "csn": BABY, "hsp_account_id": BABY_HAR, "module": "births", "type": "record_mismatch",
         "record": "facility_claim", "code_from": "Z3800", "code_to": "Z3801", "poa_from": None, "poa_to": None,
         "summary": "The newborn's claim says she was delivered vaginally (Z38.00); she was born by cesarean, so it is "
                    "Z38.01. DRG 795 doesn't change.",
         "evidence": [q("c5-n16", "Healthy term female infant, single liveborn, delivered by cesarean."),
                      ind("ob_delivery:9100000005", "primary_cesarean", "Mother's delivery method"),
                      {"ref": "pro_charge:C5-PC-04", "kind": "record", "value": "Z38.01 on the pediatrician's claim",
                       "label": "Professional claim"}],
         "rule": {"rule_id": "GL-CH16-Z38", "citation": "ICD-10-CM Official Guidelines FY2027, Sections I.C.16.a.2 "
                  "and I.C.21.c.16 (Z38 only as the principal diagnosis of the birth record)",
                  "decides": "The Z38 code records the place and method of birth."},
         "rule_versions": [rv("GL-CH16-Z38", "Sections I.C.16.a.2, I.C.21.c.16")],
         "confidence": "high", "direction": "neutral", "dollars_delta": 0.0, "quality": None, "status": "open",
         "action_ids": ["c5-a06"]},
    ]
    query = {
        "query_id": "c5-q01", "csn": CSN, "hsp_account_id": HAR, "prov_id": OB,
        "condition": "acute blood loss anemia", "format": "multiple_choice", "new_diagnosis": True,
        "title": "CDI provider query - hemoglobin after delivery",
        "question": "Ms. Moretz's hemoglobin changed after her cesarean delivery on 12/09/2026, as shown below. Based on "
                    "your clinical judgment, can you clarify the clinical significance of these findings?",
        "options": ["Acute blood loss anemia", "No separate anemia diagnosis", "Other (please specify)",
                    "Clinically undetermined"],
        "indicators": [
            {"text": "Hemoglobin 11.2 g/dL on admission (12/08 19:05), 9.7 g/dL in PACU (12/09 12:40), 8.4 g/dL on "
                     "postpartum day 1 (12/10 05:10)", "source": "Lab", "ref": "lab:hgb@2026-12-10T05:10:00"},
            {"text": "Operative note: uterine atony with postpartum hemorrhage at cesarean, quantitative blood loss "
                     "1,250 mL", "source": "Operative note 12/09/2026", "ref": "note:c5-n07"},
            {"text": "Heart rate 104 lying, then 118 sitting with lightheadedness (12/10 06:28 to 06:30); 112 at rest at "
                     "07:00", "source": "Vital signs and nursing note", "ref": "flowsheet:hr@2026-12-10T07:00:00"},
            {"text": "1 unit of packed red blood cells transfused 12/10 08:40; ferrous sulfate started",
             "source": "Medication administration record", "ref": "mar:packed red blood cells@2026-12-10T08:40:00"},
        ],
        "sent_ts": None, "drafted_ts": "2026-12-14T09:00:00", "final_ts": None, "status": "drafted", "answer": None,
        "expected_answer_truth": "Acute blood loss anemia",
        "if_answered": {"Acute blood loss anemia": {"add": [{"code": "O9081", "poa": "N"}, {"code": "D62", "poa": "N"}],
                                                    "drg": "787"}},
    }
    actions = [
        {"action_id": "c5-a01", "kind": "claim_hold", "tier": "auto", "state": "drafted", "target_system": "epic:claims",
         "summary": "Hold the mother's facility claim until the coding changes are approved.",
         "finding_ids": ["c5-f01", "c5-f02", "c5-f03", "c5-f04", "c5-f05"],
         "payload": {"claim_id": "C5-837I-01", "hold_reason": "coding review"}, "receipt": {},
         "expected_sequence": ["drafted", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c5-a02", "kind": "coding_change", "tier": "approve", "state": "drafted",
         "target_system": "epic:coding",
         "summary": f"Recode the delivery: O14.14 as principal, O62.1 second with POA N, add O72.1 (POA N), remove "
                    f"O14.13. DRG 786 to 788, ${-delta:,.2f} less.",
         "finding_ids": ["c5-f01", "c5-f02", "c5-f03", "c5-f04"],
         "payload": {"hsp_account_id": HAR, "dx_before": [{"code": c, "poa": p} for c, p in billed_dx],
                     "dx_after": [{"code": c, "poa": p} for c, p in expected_dx], "drg_before": "786", "drg_after": "788"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c5-a03", "kind": "cdi_query", "tier": "approve", "state": "drafted",
         "target_system": "epic:inbasket", "summary": "Ask Dr. Castellano about the clinical significance of the "
                                                      "hemoglobin drop after delivery.",
         "finding_ids": ["c5-f05"], "payload": {"query_id": "c5-q01"}, "receipt": {},
         "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c5-a04", "kind": "quality_fix", "tier": "approve", "state": "drafted",
         "target_system": "epic:inbasket",
         "summary": "Ask Dr. Castellano to correct the OB history at admission to G1 P0 in an addendum to the signed "
                    "delivery summary, so the QRDA I file is built from the corrected record. PC-02 doesn't change.",
         "finding_ids": ["c5-f06"],
         "payload": {"source_record": "epic:delivery_summary", "note_id": "c5-n08", "to_prov_id": OB,
                     "request": "addendum", "period": "CY2026",
                     "field": "OB history at delivery admission", "from": "G1 P1 (T1 P0 A0 L1)",
                     "to": "G1 P0 (T0 P0 A0 L0)", "measure": "PC-02 (CMS334v7.1)",
                     "measure_effect": "none, since gravidity 1 already places her in the denominator",
                     "qrda": "The corrected record goes out with the CY2026 QRDA I batch; no separate submission "
                             "for this patient",
                     "deadline": "2027-03-01",
                     "deadline_note": "CY2026 eCQM QRDA I submission deadline"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "lifecycle_note": "lifecycle is the scripted run the demo plays from the drafted state; events holds what has "
                           "happened as of the case's as_of time.",
         "lifecycle": [
             {"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}},
             {"ts": "2026-12-15T08:08:00", "state": "approved", "detail": {"by": "Quality analyst (Simulated)"}},
             {"ts": "2026-12-15T08:10:00", "state": "submitted",
              "detail": {"transaction": "In Basket message", "to": OB, "note_id": "c5-n08"}},
             {"ts": "2026-12-15T09:24:00", "state": "acknowledged", "detail": {"message_type": "inbasket_opened"}},
             {"ts": "2026-12-15T12:06:00", "state": "done",
              "detail": {"message_type": "inbasket_reply", "documented_in": "Delivery summary addendum, signed "
                                                                            "12/15/2026 12:04"}}],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c5-a05", "kind": "birth_certificate_correction", "tier": "approve", "state": "drafted",
         "target_system": "ncdave:facility_worksheet",
         "summary": "Check maternal transfusion on the birth certificate worksheet before it is filed, due 19 December.",
         "finding_ids": ["c5-f07"],
         "payload": {"baby_csn": BABY, "field": "maternal_morbidity.maternal_transfusion", "from": False, "to": True,
                     "due_date": "2026-12-19", "route": "Discrepancy list to the birth registrar"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c5-a06", "kind": "coding_change", "tier": "approve", "state": "drafted",
         "target_system": "epic:coding", "summary": "Change the newborn's Z38.00 to Z38.01 before her claim goes out.",
         "finding_ids": ["c5-f08"],
         "payload": {"hsp_account_id": BABY_HAR, "replace": {"from": "Z3800", "to": "Z3801", "line": 1},
                     "drg_before": "795", "drg_after": "795"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
    ]
    quality = {
        "pc02": {"measure": "PC-02 Cesarean Birth", "version": "CMS334v7.1", "period": "CY2026",
                 "nulliparous_rule": "Last gravidity before delivery 1, or parity 0, or no previous term and preterm "
                                     "births; any one is enough",
                 "truth": {"nulliparous": True, "term": True, "singleton": True, "vertex": True, "live_birth": True,
                           "exclusions": [], "denominator": True, "numerator": True},
                 "as_recorded": {"denominator": True, "numerator": True,
                                 "reason": "Gravidity 1 qualifies her as nulliparous whatever the delivery summary's "
                                           "parity says"},
                 "after_fix": {"denominator": True, "numerator": True}, "effect": "none",
                 "record_fix": "The delivery summary's G1 P1 is corrected to G1 P0 so the record matches the prenatal "
                               "record.", "finding_id": "c5-f06"},
        "pc07": {"measure": "PC-07 Severe Obstetric Complications", "version": "CMS1028v4", "period": "CY2026",
                 "denominator": True,
                 "pc07a": {"numerator": True, "basis": "Blood transfusion during the delivery encounter (12/10 08:40)"},
                 "pc07b": {"numerator": False, "basis": "Transfusion is the only severe obstetric complication"},
                 "smm_diagnoses_not_poa": [], "smm_procedures": ["30233N1"],
                 "risk_variables_poa": [{"variable": "Severe Pre-eclampsia", "code": "O1414", "poa": "Y",
                                         "note": "Present before and after the correction (O14.13 and O14.14 are both "
                                                 "severe preeclampsia)"}],
                 "first_results_before_delivery": {"heart_rate": 92, "systolic_bp": 164, "hematocrit": 33.6,
                                                   "wbc": 11.2},
                 "poa_checks": [{"code": "O621", "billed": "Y", "expected": "N", "finding_id": "c5-f03"},
                                {"code": "O721", "billed": None, "expected": "N", "finding_id": "c5-f04"}],
                 "note": "Hemorrhage itself isn't on the severe maternal morbidity list; the anemia query doesn't "
                         "change PC-07."},
        "pc08": {"measure": "PC-08 Timely treatment of severe hypertension (Joint Commission, optional)",
                 "first_severe": "2026-12-08T18:52:00", "confirmed": "2026-12-08T19:04:00",
                 "first_treatment": "2026-12-08T19:12:00", "minutes_from_first_severe": 20,
                 "clock": "From the first severe-range reading (18:52), which the 19:04 reading confirmed within 15 "
                          "minutes", "met": True,
                 "single_unconfirmed_reading": {"ts": "2026-12-09T05:10:00", "recheck": "2026-12-09T05:20:00 154/98",
                                                "treatment_required": False}},
    }
    birth_certificate = {
        "baby_csn": BABY, "due_date": "2026-12-19", "status": "draft",
        "differences": [{"field": "maternal_morbidity.maternal_transfusion", "worksheet": False, "evidence": True,
                         "finding_id": "c5-f07"}],
        "agreements": [{"field": "method_of_delivery.final_route", "value": "cesarean"},
                       {"field": "method_of_delivery.trial_of_labor_attempted", "value": True},
                       {"field": "risk_factors.gestational_hypertension", "value": True},
                       {"field": "characteristics_of_labor_and_delivery.induction", "value": True},
                       {"field": "characteristics_of_labor_and_delivery.antibiotics_during_labor", "value": False,
                        "note": "Cefazolin and azithromycin at 10:40 were cesarean prophylaxis, which the NCHS facility "
                                "worksheet guide (item 26) leaves out of antibiotics received during labor"},
                       {"field": "characteristics_of_labor_and_delivery.epidural_or_spinal", "value": True},
                       {"field": "mother.previous_live_births_now_living", "value": 0},
                       {"field": "mother.principal_source_of_payment", "value": "Medicaid"}],
    }
    records = [
        {"record": "facility_claim", "label": "Mother's facility claim (837I)", "status": "differ",
         "items": [{"field": "principal dx", "value_record": "O621", "value_evidence": "O1414", "finding_id": "c5-f02"},
                   {"field": "dx", "value_record": "O1413", "value_evidence": "O1414", "finding_id": "c5-f01"},
                   {"field": "POA O621", "value_record": "Y", "value_evidence": "N", "finding_id": "c5-f03"},
                   {"field": "dx", "value_record": "absent", "value_evidence": "O721", "finding_id": "c5-f04"},
                   {"field": "anemia", "value_record": "absent", "value_evidence": "query pending", "finding_id": "c5-f05"}]},
        {"record": "pro_claim", "label": "OB group's global claim (59510), pending", "status": "agree",
         "items": [{"field": "dx", "value_record": "O1414, O621, O721, Z370, Z3A37",
                    "value_evidence": "O1414, O621, O721, Z370, Z3A37", "finding_id": None},
                   {"field": "status", "value_record": "held until the postpartum visit",
                    "value_evidence": "held until the postpartum visit", "finding_id": None}]},
        {"record": "facility_claim", "label": "Newborn's facility claim (837I)", "status": "differ",
         "items": [{"field": "principal dx", "value_record": "Z3800", "value_evidence": "Z3801", "finding_id": "c5-f08"}]},
        {"record": "pro_claim", "label": "Pediatrician's newborn claim", "status": "agree",
         "items": [{"field": "dx", "value_record": "Z3801", "value_evidence": "Z3801", "finding_id": None}]},
        {"record": "ecqm", "label": "PC-02 Cesarean Birth (CMS334v7.1)", "status": "differ",
         "items": [{"field": "parity", "value_record": "1 (delivery summary)", "value_evidence": "0 before this birth",
                    "finding_id": "c5-f06"},
                   {"field": "denominator", "value_record": "in (gravidity 1)", "value_evidence": "in",
                    "finding_id": None}]},
        {"record": "ecqm", "label": "PC-07 Severe Obstetric Complications (CMS1028v4)", "status": "agree",
         "items": [{"field": "07a", "value_record": "numerator", "value_evidence": "numerator", "finding_id": None},
                   {"field": "07b", "value_record": "not in numerator", "value_evidence": "not in numerator",
                    "finding_id": None}]},
        {"record": "birth_certificate", "label": "NC birth certificate worksheet", "status": "differ",
         "items": [{"field": "maternal transfusion", "value_record": "unchecked", "value_evidence": "1 unit on 12/10",
                    "finding_id": "c5-f07"}]},
        {"record": "state_file", "label": "NC discharge data", "status": "differ",
         "items": [{"field": "dx", "value_record": "O621, O1413", "value_evidence": "O1414, O621, O721",
                    "finding_id": "c5-f01"}]},
    ]
    labor = {
        "cervix": [{"ts": r["ts"], "cm": r["value"]} for r in mrows["flowsheet"] if r["measure"] == "cervix_cm"],
        "station": [{"ts": r["ts"], "value": r["value"]} for r in mrows["flowsheet"] if r["measure"] == "station"],
        "qbl": [{"ts": r["ts"], "ml": r["value"]} for r in mrows["flowsheet"] if r["measure"] == "qbl_ml"],
        "delivery_ts": DELIVERY, "labor_start_ts": LABOR_START,
        "calendar_days": [{"date": "2026-12-08", "level": "complex", "code_2027": "59081",
                           "reason": "Initial labor day: preeclampsia with severe features needed IV labetalol and "
                                     "magnesium"},
                          {"date": "2026-12-09", "level": "complex", "code_2027": "59083",
                           "reason": "Later labor day: magnesium continued; arrest of dilation"}],
        "calendar_days_note": "Under the 2026 rules these two days sit inside the global package; the 2027 codes are "
                              "shown for comparison."}
    expected = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "as_of": "2026-12-14T09:00:00",
        "headline": f"The delivery recodes from DRG 786 to 788, ${-delta:,.2f} less, and three records outside the "
                    f"claim need corrections before their deadlines.",
        "provisional": {"drg": not grouper["confirmed"],
                        "reason": "Confirmed with CMS's MS-DRG v44 grouper on 14 December 2026." if grouper["confirmed"]
                        else "Grouped by hand from the MS-DRG v44 definitions and Tables 6I, 6J and 6K; CMS's grouper "
                             "hasn't confirmed it."},
        "grouper": grouper,
        "dollars_attribution": "The stay is repriced once with every coding change. The change in price is attributed "
                               "to the findings whose codes change the DRG's severity level (here, removing the MCC "
                               "O14.13); the others carry $0.",
        "codes": {CSN: {"as_billed": code_lines(billed_dx, level, grouper["runs"]["c5_as_billed"]),
                        "expected": code_lines(expected_dx, level, grouper["runs"]["c5_with_findings"]),
                        "px": [{"line": i, "code": c, "px_date": d} for i, (c, d) in enumerate(px, 1)],
                        "pending_query": ["c5-q01"]},
                  BABY: {"as_billed": [{"line": 1, "code": "Z3800", "poa": None}, {"line": 2, "code": "Z23", "poa": None}],
                         "expected": [{"line": 1, "code": "Z3801", "poa": None}, {"line": 2, "code": "Z23", "poa": None}],
                         "px": [{"line": i, "code": c, "px_date": d} for i, (c, d) in enumerate(baby_px, 1)]}},
        "drg": {
            CSN: {"as_billed": {"drg": "786", "title": billed["title"], "weight": billed["weight"],
                                "price": billed["price"], "version_id": billed["version_id"]},
                  "recomputed": {"drg": "788", "title": fixed["title"], "weight": fixed["weight"],
                                 "price": fixed["price"], "version_id": fixed["version_id"]},
                  "payer_method": fixed["method"], "base_rate": fixed["base_rate"], "grouper_version": "MS-DRG v44",
                  "grouper_version_id": "msdrg-v44", "versions": fixed["versions"],
                  "provisional": not grouper["confirmed"], "delta": delta,
                  "steps": [{"code": "10D00Z1", "effect": "cesarean without sterilization: DRGs 786-788"},
                            {"code": "O1413", "effect": "MCC removed (replaced by O14.14)"},
                            {"code": "O1414", "effect": "principal diagnosis; neither CC nor MCC"},
                            {"code": "O621", "effect": "neither CC nor MCC"},
                            {"code": "O721", "effect": "CC, excluded with principal O14.14 (PDX collection 1402)"}],
                  "if_query_answered": {"answer": "Acute blood loss anemia", "adds": ["O9081", "D62"],
                                        "drg": "787", "title": after_query["title"], "weight": after_query["weight"],
                                        "price": after_query["price"],
                                        "label": "If the physician's answer documents acute blood loss anemia",
                                        "note": "Internal only; never shown to the provider."}},
            BABY: {"as_billed": {"drg": "795", "title": newborn["title"], "weight": newborn["weight"],
                                 "price": newborn["price"], "version_id": newborn["version_id"]},
                   "recomputed": {"drg": "795", "title": newborn["title"], "weight": newborn["weight"],
                                  "price": newborn["price"], "version_id": newborn["version_id"]},
                   "payer_method": newborn["method"], "base_rate": newborn["base_rate"],
                   "grouper_version": "MS-DRG v44", "grouper_version_id": "msdrg-v44",
                   "versions": newborn["versions"], "provisional": not grouper["confirmed"], "delta": 0.0,
                   "steps": [{"code": "Z3801", "effect": "principal diagnosis, normal newborn"}]}},
        "findings": findings, "queries": [query], "actions": actions, "records": records,
        "quality": quality, "birth_certificate": birth_certificate,
        "pro_claim_2026_vs_2027": pro_comparison(),
        "labor": labor,
        "links": {"mother_csn": CSN, "baby_csn": BABY, "episode_id": EPISODE},
        "checks": [{"check_id": "c5-k01", "module": "births", "kind": "mce", "result": "passes",
                    "summary": "The delivery procedure has an outcome of delivery code (Z37.0), maternal age 27 is "
                               "within 9 to 64, and no Chapter 15 code is on the newborn's record."},
                   {"check_id": "c5-k02", "module": "births", "kind": "methylergonovine",
                    "result": "appropriate", "summary": "Methylergonovine was withheld because of preeclampsia, as "
                                                        "the operative note says."},
                   {"check_id": "c5-k03", "module": "profee", "kind": "maternity_package", "result": "pending",
                    "summary": "The OB group's global cesarean package (59510) waits for the postpartum visit. 0500F "
                               "for the 5/14/2026 first prenatal visit is captured, 0503F comes with the postpartum "
                               "visit, and the practice settles with AmeriHealth Caritas North Carolina how to bill a "
                               "2026 package whose postpartum care falls in 2027. Z37.0 is on the delivery charge.",
                    "detail": {"charge_ids": ["C5-PC-01", "C5-PC-08"], "claim_id": "C5-837P-01",
                               "bill_after": "the comprehensive postpartum visit, about 1/20/2027",
                               "f_codes": {"0500F": "captured, 05/14/2026", "0503F": "at the postpartum visit"},
                               "citations": ["NC Medicaid billing guide v37, section 3.16",
                                             "NC Medicaid F-code FAQ (bill the global package after postpartum "
                                             "care)"]},
                    "rule_versions": [rv("GL-CH15-OUTCOME-OF-DELIVERY", "Section I.C.15.b.5")]}],
        "signals": [
            {"signal_id": "c5-s01", "rule_id": "SIG-SEVERE-HTN", "label": "Severe-range blood pressure confirmed within "
             "15 minutes", "ts": "2026-12-08T19:04:00",
             "indicators": [{"ref": "flowsheet:sbp@2026-12-08T18:52:00", "value": "164/106"},
                            {"ref": "flowsheet:sbp@2026-12-08T19:04:00", "value": "166/112"}]},
            {"signal_id": "c5-s02", "rule_id": "SIG-PPH", "label": "Quantitative blood loss of 1,000 mL or more at "
             "cesarean", "ts": "2026-12-09T11:20:00",
             "indicators": [{"ref": "flowsheet:qbl_ml@2026-12-09T11:34:00", "value": "1250"}]},
            {"signal_id": "c5-s03", "rule_id": "SIG-ABLA", "label": "Hemoglobin drop of 2.8 g/dL with transfusion",
             "ts": "2026-12-10T05:10:00",
             "indicators": [{"ref": "lab:hgb@2026-12-08T19:05:00", "value": "11.2"},
                            {"ref": "lab:hgb@2026-12-10T05:10:00", "value": "8.4"},
                            {"ref": "mar:packed red blood cells@2026-12-10T08:40:00", "value": "1 unit"}]},
            {"signal_id": "c5-s04", "rule_id": "SIG-ARREST-DILATION", "label": "No cervical change at 6 cm for 4 hours "
             "10 minutes with adequate contractions", "ts": "2026-12-09T09:50:00",
             "indicators": [{"ref": "flowsheet:cervix_cm@2026-12-09T05:40:00", "value": "6"},
                            {"ref": "flowsheet:cervix_cm@2026-12-09T09:50:00", "value": "6"},
                            {"ref": "flowsheet:mvu@2026-12-09T06:00:00", "value": "220"}]},
            {"signal_id": "c5-s05", "rule_id": "SIG-HELLP", "label": "HELLP criteria not met", "ts": "2026-12-09T07:00:00",
             "indicators": [{"ref": "lab:platelets@2026-12-09T07:00:00", "value": "139"},
                            {"ref": "lab:ast@2026-12-09T01:00:00", "value": "44"}]}],
        "reprice": {"scenario": "with_findings", "csn": CSN, "drg_before": "786", "drg_after": "788",
                    "price_before": billed["price"], "price_after": fixed["price"], "delta": delta},
    }
    truth = {
        "case_id": CASE_ID, "simulated": True,
        "encounters": [
            {"csn": CSN,
             "clinical_truth": [
                 {"condition": "Preeclampsia with severe features, present on admission, delivered", "present": True},
                 {"condition": "Arrest of dilation in the active phase of labor", "present": True, "poa": False},
                 {"condition": "Postpartum hemorrhage from uterine atony, 1,250 mL", "present": True, "poa": False},
                 {"condition": "Acute blood loss anemia", "present": True, "poa": False,
                  "detail": "Hemoglobin 11.2 to 8.4 with tachycardia and lightheadedness, transfused 1 unit."},
                 {"condition": "Term pregnancy at 37 weeks, single live birth by primary cesarean", "present": True},
                 {"condition": "Nulliparous before this delivery (G1P0)", "present": True},
                 {"condition": "HELLP syndrome", "present": False, "detail": "Platelets 132-148, AST 38-44."},
                 {"condition": "Eclampsia", "present": False, "detail": "No seizure activity."},
                 {"condition": "Coagulopathy", "present": False, "detail": "Fibrinogen 298, INR 1.0."},
                 {"condition": "Chronic hypertension", "present": False},
                 {"condition": "Chorioamnionitis", "present": False, "detail": "T max 37.4 C."}],
             "documentation_supports": [
                 {"code": "O1414", "condition": "Severe preeclampsia complicating childbirth",
                  "expected_status": "coded_incorrectly", "note": "Billed as O14.13 and not as principal."},
                 {"code": "O621", "condition": "Arrest of dilation", "expected_status": "coded_incorrectly",
                  "note": "Billed as principal with POA Y; secondary with POA N."},
                 {"code": "O721", "condition": "Postpartum hemorrhage, atony", "expected_status": "documented_not_coded"},
                 {"code": "D62", "condition": "Acute blood loss anemia", "expected_status": "query_expected",
                  "note": "With O90.81 if the answer is acute blood loss anemia."},
                 {"code": "Z370", "condition": "Single live birth", "expected_status": "coded_correctly"},
                 {"code": "Z3A37", "condition": "37 weeks of gestation", "expected_status": "coded_correctly"},
                 {"code": "10D00Z1", "condition": "Low cervical cesarean", "expected_status": "coded_correctly"},
                 {"code": "30233N1", "condition": "Red cell transfusion", "expected_status": "coded_correctly"},
                 {"code": "3E033VJ", "condition": "Oxytocin induction", "expected_status": "coded_correctly",
                  "note": "Oxytocin started at 20:35, before labor began at 21:40, so it is induction; the later rate "
                          "increases continue the induction, and the oxytocin after delivery is for uterine tone and "
                          "isn't coded."},
                 {"code": "10907ZC", "condition": "Artificial rupture of membranes", "expected_status": "coded_correctly",
                  "note": "Documented as performed in the 04:05 labor note: artificial rupture of membranes at 02:15."},
                 {"code": "0U7C7DJ", "condition": "Transcervical balloon for cervical ripening, placed 12/08 20:20",
                  "expected_status": "coded_correctly"},
                 {"code": "O1424", "condition": "HELLP syndrome", "expected_status": "not_present",
                  "note": "\"no HELLP syndrome\" in the H&P"},
                 {"code": "O151", "condition": "Eclampsia complicating labor", "expected_status": "not_present"},
                 {"code": "O1002", "condition": "Pre-existing hypertension", "expected_status": "not_present"},
                 {"code": "O411230", "condition": "Chorioamnionitis", "expected_status": "not_present"}]},
            {"csn": BABY,
             "clinical_truth": [
                 {"condition": "Healthy term female, single liveborn, born in hospital by cesarean", "present": True},
                 {"condition": "Exposure to maternal magnesium sulfate without effect", "present": True,
                  "detail": "Not coded: codes P00-P04 need an effect on the newborn, and the pediatrician found none."},
                 {"condition": "Newborn affected by maternal hypertensive disorder", "present": False},
                 {"condition": "Neonatal jaundice needing treatment", "present": False}],
             "documentation_supports": [
                 {"code": "Z3801", "condition": "Single liveborn, cesarean", "expected_status": "coded_incorrectly",
                  "note": "Billed Z38.00."},
                 {"code": "Z23", "condition": "Encounter for immunization", "expected_status": "coded_correctly"},
                 {"code": "3E0234Z", "condition": "Hepatitis B vaccine, intramuscular, 12/09 15:00",
                  "expected_status": "coded_correctly"},
                 {"code": "P000", "condition": "Newborn affected by maternal hypertensive disorders",
                  "expected_status": "not_present"},
                 {"code": "P034", "condition": "Newborn affected by cesarean delivery", "expected_status": "not_present"}]},
        ],
        "records_truth": {"pc02_denominator": True, "pc02_numerator": True, "pc07a": True, "pc07b": False,
                          "birth_certificate_maternal_transfusion": True,
                          "birth_certificate_antibiotics_during_labor": False},
    }
    case["account_lines"] = itemized(CASE_ID, case)
    return {"case": case, "transcripts": trs, "truth": truth, "expected": expected}
