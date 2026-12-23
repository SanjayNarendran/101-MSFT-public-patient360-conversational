"""c1-medicine: Stanley Bernhard (Patient 360 Z1001644), sepsis from pneumonia at Pinecrest, UnitedHealthcare Medicare
Advantage, discharged 27 November 2026; with c4, his episode "Sepsis admission and follow-up" (Simulated)."""
from __future__ import annotations

from casekit import (CASES, Chart, T, cadence, find_turn, iso, itemized, jitter_times, note_text, parse_turns, span,
                     transcript_doc)
from pricing import claim, code_lines, grouped, medicare_drg, pfs

CASE_ID = "c1-medicine"
DIR = CASES / CASE_ID
CSN = "9100000001"
PRIOR_CSN = "9100000011"
HAR = "7300000001"
PAT = "Z1001644"
HOSP = "pinecrest"
CCN = "340014"
PAYER = "ma-uhc"
EPISODE = "EP1001644"
HOSPITALIST = "prov-raghavan-m"
ED_DOC = "prov-whitlock-g"
ADMIT, DISCH = "2026-11-23T14:06:00", "2026-11-27T11:45:00"

NOTES = [
    # note_id, file, kind, author, service_from, signed_ts, title
    ("c1-n01", "01-ed-provider-note.txt", "ed", ED_DOC, "2026-11-23T14:20:00", "2026-11-23T18:30:00",
     "ED provider note"),
    ("c1-n02", "02-hp.txt", "hp", HOSPITALIST, "2026-11-23T18:40:00", "2026-11-23T20:05:00", "History and physical"),
    ("c1-n03", "03-nursing-admission.txt", "nursing", "staff-greene-t", "2026-11-23T20:15:00", "2026-11-23T20:41:00",
     "Nursing note, unit arrival"),
    ("c1-n04", "04-nursing-overnight.txt", "nursing", "staff-duarte-k", "2026-11-24T03:10:00", "2026-11-24T03:22:00",
     "Nursing note, overnight"),
    ("c1-n05", "05-progress-day2.txt", "progress", HOSPITALIST, "2026-11-24T09:20:00", "2026-11-24T12:10:00",
     "Progress note, hospital day 2"),
    ("c1-n06", "06-progress-day3.txt", "progress", HOSPITALIST, "2026-11-25T08:50:00", "2026-11-25T11:30:00",
     "Progress note, hospital day 3"),
    ("c1-n07", "07-dietitian.txt", "dietitian", "staff-pike-l", "2026-11-25T13:30:00", "2026-11-25T14:05:00",
     "Nutrition assessment"),
    ("c1-n08", "08-progress-day4.txt", "progress", HOSPITALIST, "2026-11-26T09:10:00", "2026-11-26T11:05:00",
     "Progress note, hospital day 4"),
    ("c1-n09", "09-discharge-summary.txt", "discharge", HOSPITALIST, "2026-11-27T10:30:00", "2026-11-27T14:40:00",
     "Discharge summary"),
]

TRANSCRIPT = """
09:05:08 dr | Good morning, Mr. Bernhard. I'm Dr. Raghavan, one of the hospital doctors. I met you last night in
  the emergency department, but I'm guessing you don't remember much of that.
09:05:19 pt | No ma'am. Last thing I remember is sitting on the couch. Denise says we drove here?
09:05:26 fm | We drove. He kept asking me where we were going, the same question over and over. Yesterday he didn't
  know what day it was, and he called the kitchen the garage.
09:05:41 dr | That fits with what we saw. You had a high fever, a fast heart rate and low blood pressure when you came
  in. How is your breathing this morning?
09:05:52 pt | Better than it was. Still coughing up that rusty stuff, but I can get a breath now.
09:06:01 dr | And the pain on your right side?
09:06:04 pt | Only when I cough hard.
09:06:09 dr | Okay. Let me listen to your lungs. Take some deep breaths for me. There are still crackles on the right at
  the bottom, but air is moving better than last night.
09:06:38 fm | Is it pneumonia? The ER doctor said something about his kidneys too.
09:06:45 dr | It's pneumonia in the lower part of the right lung. The infection set off a reaction through his whole
  body that we call sepsis, and that reaction was hard on his kidneys and on his thinking yesterday. Both are
  getting better with fluids and antibiotics. His kidney number came down from 7.4 to 6.6 overnight.
09:07:12 pt | The kidney doctors in Boston always said my kidneys were weak. Stage four, they told me.
09:07:16 dr | That's right, your records from Contoso show a creatinine around 4.8 in July. This is a short-term injury
  on top of that, from being dehydrated and sick, and we expect it to come back toward your usual number. That's why
  we're holding your amlodipine and your insulin mix for now.
09:07:34 fm | And the confusion, is that going to stay?
09:07:38 dr | I don't expect it to. He's sharper this morning than last night. Mr. Bernhard, can you tell me where you
  are and today's date?
09:07:45 pt | Pinecrest hospital. It's Tuesday, the 24th.
09:07:49 dr | That's exactly right. The nurses checked on you overnight and you were mixed up at times, which is common
  with this kind of infection. We'll keep the lights on during the day and avoid medicines that make you drowsy.
09:08:06 pt | I don't like sleeping pills anyway.
09:08:10 dr | Good. A couple of other questions. Do you drink any alcohol?
09:08:14 pt | No ma'am. Not for years.
09:08:19 dr | And you stopped smoking?
09:08:22 pt | When they found the cancer in 2021. Haven't had one since.
09:08:27 dr | Good. Your lung cancer doctors in Boston gave you chemotherapy, and the last scan in August was clear?
09:08:35 pt | That's what they told me. I'm supposed to find a cancer doctor down here.
09:08:41 fm | We have the referral list from his daughter.
09:08:44 dr | We'll set that up before you leave. We also sent a sample of what you're coughing up to the lab. We're
  waiting to see what grows, and the blood cultures haven't grown anything so far.
09:08:58 pt | When can I go home?
09:09:02 dr | Probably in two or three days. I want your kidney numbers closer to your usual, your oxygen off, and you
  eating and drinking well on antibiotic pills.
09:09:15 fm | He's barely eaten.
09:09:18 dr | We'll keep an eye on that, and I'll ask the dietitian to see him if his appetite doesn't pick up.
09:09:27 pt | Okay. Thank you, doctor.
09:09:30 dr | You're welcome. I'll be back this afternoon.
"""


# Shared with c4 (his clinic follow-up): the loader keeps one row per patient and problem.
PATIENT = {"pat_id": PAT, "mrn": "24245484", "name": "Stanley Bernhard", "sex": "M", "birth_date": "1953-11-07",
           "zip": "27104", "payer_id": PAYER,
           "note": "Patient 360 Z1001644. Moved from Sharon, MA to Winston-Salem in 07/2026; earlier care at Contoso "
                   "Medical Center, Boston."}
# His Patient 360 problem list (Clarity PROBLEM_LIST), unchanged
PROBLEMS = [{"pat_id": PAT, "code": c, "noted_ts": f"{d}T00:00:00", "resolved_ts": None, "status": "active"}
            for c, d in [("D649", "1982-01-16"), ("E119", "1982-01-16"), ("E781", "1985-01-19"),
                         ("E1121", "1993-11-13"), ("N181", "1993-11-13"), ("I2510", "2016-12-03"),
                         ("C3490", "2021-12-18"), ("R911", "2023-01-24")]]


# The ED physician's claim: he documented 45 minutes of critical care, and the charge went out as 99285.
ED_BILLED, ED_CRITICAL = pfs("99285", "2026"), pfs("99291", "2026")
CC_DELTA = round(ED_CRITICAL["amount"] - ED_BILLED["amount"], 2)
CC_LINE = ("Critical care time: 45 minutes, excluding separately billable procedures, for sepsis with hypotension, "
           "lactate 3.6, acute kidney injury and acute encephalopathy, directing fluid resuscitation and antibiotics "
           "and reassessing after each bolus.")


def chart() -> Chart:
    c = Chart(CSN)
    ed = cadence(("2026-11-23 14:12", "2026-11-23 16:42", 15), ("2026-11-23 17:00", "2026-11-23 19:30", 30))
    pcu = cadence(("2026-11-23 20:00", "2026-11-24 08:00", 60))
    floor = cadence(("2026-11-24 12:00", "2026-11-27 08:00", 240))
    times = sorted(set(ed + pcu + floor + [T("2026-11-23 19:40"), T("2026-11-23 18:30")]))
    temp_times = [t for t in times if t in {T("2026-11-23 14:12"), T("2026-11-23 15:57"), T("2026-11-23 18:30"),
                                            T("2026-11-23 20:00")} or (t >= T("2026-11-24 00:00") and t.hour % 4 == 0)]
    c.vitals(
        times,
        sbp=([("2026-11-23 14:12", 96), ("2026-11-23 15:00", 98), ("2026-11-23 16:30", 108), ("2026-11-23 20:00", 112),
              ("2026-11-24 08:00", 118), ("2026-11-25 08:00", 124), ("2026-11-26 08:00", 128),
              ("2026-11-27 08:00", 126)], 3),
        dbp=([("2026-11-23 14:12", 58), ("2026-11-23 16:30", 64), ("2026-11-23 20:00", 66), ("2026-11-24 08:00", 70),
              ("2026-11-25 08:00", 76), ("2026-11-27 08:00", 78)], 2),
        hr=([("2026-11-23 14:12", 121), ("2026-11-23 15:00", 116), ("2026-11-23 16:30", 108),
             ("2026-11-23 18:30", 104), ("2026-11-23 20:00", 100), ("2026-11-24 08:00", 92), ("2026-11-25 08:00", 84),
             ("2026-11-26 08:00", 78), ("2026-11-27 08:00", 76)], 2.5),
        rr=([("2026-11-23 14:12", 26), ("2026-11-23 15:30", 24), ("2026-11-23 18:30", 22), ("2026-11-24 08:00", 20),
             ("2026-11-25 08:00", 18), ("2026-11-26 08:00", 16)], 1),
        spo2=([("2026-11-23 14:12", 90), ("2026-11-23 14:27", 94), ("2026-11-24 08:00", 95), ("2026-11-25 08:00", 93),
               ("2026-11-25 12:00", 95), ("2026-11-27 08:00", 96)], 0.8),
        temp=([("2026-11-23 14:12", 39.2), ("2026-11-23 15:57", 38.6), ("2026-11-23 18:30", 38.9),
               ("2026-11-24 00:00", 38.6), ("2026-11-24 04:00", 37.9), ("2026-11-24 08:00", 37.6),
               ("2026-11-24 16:00", 37.3), ("2026-11-25 08:00", 36.9), ("2026-11-27 08:00", 36.7)], 0.15),
        temp_times=temp_times,
        seed=101,
        pins={"2026-11-23 14:12": {"sbp": 96, "dbp": 58, "hr": 121, "rr": 26, "spo2": 90, "temp_c": 39.2},
              "2026-11-23 14:27": {"sbp": 98, "dbp": 57, "spo2": 94},
              "2026-11-23 14:42": {"sbp": 97, "dbp": 58},
              "2026-11-23 14:57": {"sbp": 99, "dbp": 57},
              "2026-11-23 15:12": {"sbp": 98, "dbp": 58},
              "2026-11-23 15:27": {"sbp": 101, "dbp": 58},
              "2026-11-23 20:00": {"temp_c": 38.7},
              "2026-11-23 16:27": {"sbp": 108, "dbp": 64},
              "2026-11-23 18:30": {"sbp": 108, "dbp": 64, "hr": 104, "rr": 22, "spo2": 94, "temp_c": 38.9},
              "2026-11-24 00:00": {"temp_c": 38.6},
              "2026-11-24 08:00": {"sbp": 118, "dbp": 70, "hr": 92, "rr": 20, "spo2": 95, "temp_c": 37.6},
              "2026-11-25 08:00": {"sbp": 124, "dbp": 76, "hr": 84, "rr": 18, "spo2": 93, "temp_c": 36.9},
              "2026-11-26 08:00": {"sbp": 128, "dbp": 78, "hr": 78, "rr": 16, "spo2": 95, "temp_c": 36.7},
              "2026-11-27 08:00": {"spo2": 96}},
    )
    # oxygen
    c.fs("2026-11-23 14:12", "o2_device", None, "room air")
    c.fs("2026-11-23 14:27", "o2_device", None, "nasal cannula")
    c.fs("2026-11-23 14:27", "o2_lpm", 2)
    c.fs("2026-11-25 06:00", "o2_lpm", 1)
    c.fs("2026-11-25 10:00", "o2_device", None, "room air")
    c.fs("2026-11-25 10:00", "o2_lpm", 0)
    # neuro
    for ts, g in [("2026-11-23 14:12", 14), ("2026-11-23 18:30", 14), ("2026-11-23 20:00", 14), ("2026-11-24 00:00", 14),
                  ("2026-11-24 04:00", 14), ("2026-11-24 08:00", 15), ("2026-11-24 16:00", 15), ("2026-11-25 00:00", 15),
                  ("2026-11-25 08:00", 15), ("2026-11-26 08:00", 15), ("2026-11-27 08:00", 15)]:
        c.fs(ts, "gcs", g)
    for ts, v in [("2026-11-23 20:00", "positive"), ("2026-11-24 02:00", "positive"), ("2026-11-24 08:00", "negative"),
                  ("2026-11-24 20:00", "negative"), ("2026-11-25 08:00", "negative"), ("2026-11-25 20:00", "negative")]:
        c.fs(ts, "cam_icu", None, v)
    for ts, v in [("2026-11-23 20:00", 1), ("2026-11-24 02:00", 1), ("2026-11-24 08:00", 0), ("2026-11-24 20:00", 0)]:
        c.fs(ts, "rass", v)
    c.fs("2026-11-23 14:12", "weight_kg", 88.0)
    c.fs("2026-11-25 13:30", "bmi", 30.4)
    for ts, ml in [("2026-11-23 20:15", 150), ("2026-11-24 01:30", 200), ("2026-11-24 03:45", 250),
                   ("2026-11-24 06:10", 300), ("2026-11-24 07:50", 250), ("2026-11-24 10:30", 300),
                   ("2026-11-24 14:00", 350), ("2026-11-24 18:00", 300), ("2026-11-24 22:00", 250),
                   ("2026-11-25 02:30", 200), ("2026-11-25 06:40", 200)]:
        c.fs(ts, "urine_ml", ml)
    for ts, p in [("2026-11-23 14:12", 6), ("2026-11-23 18:30", 4), ("2026-11-24 08:00", 3), ("2026-11-25 08:00", 2),
                  ("2026-11-26 08:00", 1)]:
        c.fs(ts, "pain", p)

    # labs
    L = c.lb
    L("2026-11-23 14:52", "lactate", 3.6, "mmol/L", "H")
    for test, v, u, f in [("wbc", 19.4, "10*3/uL", "H"), ("bands", 14, "%", "H"), ("hgb", 10.8, "g/dL", "L"),
                          ("hct", 32.6, "%", "L"), ("platelets", 182, "10*3/uL", None)]:
        L("2026-11-23 14:58", test, v, u, f)
    L("2026-11-23 15:02", "inr", 1.1, "{INR}")
    for test, v, u, f in [("sodium", 134, "mmol/L", "L"), ("potassium", 5.0, "mmol/L", None),
                          ("bun", 96, "mg/dL", "H"), ("creatinine", 7.40, "mg/dL", "H"), ("glucose", 248, "mg/dL", "H"),
                          ("bilirubin", 0.9, "mg/dL", None), ("ast", 32, "U/L", None), ("alt", 28, "U/L", None),
                          ("albumin", 3.6, "g/dL", None)]:
        L("2026-11-23 15:06", test, v, u, f)
    L("2026-11-23 14:38", "blood_culture", None, "{result}", None, "Set 1 (left antecubital) collected")
    L("2026-11-23 14:44", "blood_culture", None, "{result}", None, "Set 2 (right hand) collected")
    L("2026-11-23 15:55", "sputum_culture", None, "{result}", None, "Expectorated sputum collected")
    L("2026-11-23 17:30", "sputum_culture", None, "{result}", None,
      "Gram stain: many PMNs, few epithelial cells, moderate gram-positive diplococci")
    L("2026-11-23 17:10", "lactate", 2.3, "mmol/L", "H")
    L("2026-11-23 21:00", "glucose", 238, "mg/dL", "H", "Point of care")
    L("2026-11-24 04:30", "wbc", 16.2, "10*3/uL", "H")
    L("2026-11-24 04:30", "hgb", 10.1, "g/dL", "L")
    L("2026-11-24 04:30", "hct", 30.4, "%", "L")
    L("2026-11-24 04:30", "platelets", 171, "10*3/uL")
    for test, v, u, f in [("sodium", 136, "mmol/L", None), ("potassium", 4.8, "mmol/L", None), ("bun", 88, "mg/dL", "H"),
                          ("creatinine", 6.62, "mg/dL", "H"), ("glucose", 186, "mg/dL", "H"), ("lactate", 1.4, "mmol/L", None)]:
        L("2026-11-24 04:30", test, v, u, f)
    L("2026-11-24 08:30", "blood_culture", None, "{result}", None, "Both sets: no growth at 18 hours")
    L("2026-11-24 16:10", "sputum_culture", None, "{result}", None,
      "Preliminary: moderate growth of alpha-hemolytic gram-positive cocci in pairs, identification to follow")
    for test, v, u, f in [("wbc", 11.8, "10*3/uL", "H"), ("sodium", 137, "mmol/L", None), ("potassium", 4.6, "mmol/L", None),
                          ("bun", 74, "mg/dL", "H"), ("creatinine", 5.71, "mg/dL", "H"), ("glucose", 152, "mg/dL", "H")]:
        L("2026-11-25 04:30", test, v, u, f)
    L("2026-11-25 08:30", "blood_culture", None, "{result}", None, "Both sets: no growth at 42 hours")
    L("2026-11-25 10:20", "sputum_culture", None, "{result}", None,
      "Final: Streptococcus pneumoniae, moderate growth. Susceptible to penicillin (MIC 0.06), ceftriaxone, "
      "levofloxacin and vancomycin. Resistant to erythromycin.")
    for test, v, u, f in [("wbc", 9.6, "10*3/uL", None), ("bun", 66, "mg/dL", "H"), ("creatinine", 5.12, "mg/dL", "H"),
                          ("glucose", 138, "mg/dL", "H")]:
        L("2026-11-26 04:30", test, v, u, f)
    L("2026-11-26 08:30", "blood_culture", None, "{result}", None, "Both sets: no growth at 66 hours")
    for test, v, u, f in [("wbc", 8.7, "10*3/uL", None), ("hgb", 10.4, "g/dL", "L"), ("bun", 61, "mg/dL", "H"),
                          ("creatinine", 4.96, "mg/dL", "H"), ("glucose", 131, "mg/dL", "H")]:
        L("2026-11-27 04:30", test, v, u, f)

    # medications given (MAR)
    M = c.med
    M("2026-11-23 14:52", "lactated Ringer's", "1000", "mL", "IV bolus", "sepsis")
    M("2026-11-23 14:58", "acetaminophen", "1000", "mg", "PO", "fever")
    M("2026-11-23 15:02", "ceftriaxone", "2", "g", "IV", "pneumonia")
    M("2026-11-23 15:20", "lactated Ringer's", "1000", "mL", "IV bolus", "sepsis")
    M("2026-11-23 15:25", "azithromycin", "500", "mg", "IV", "pneumonia")
    M("2026-11-23 15:48", "lactated Ringer's", "640", "mL", "IV bolus", "sepsis")
    M("2026-11-23 19:45", "lactated Ringer's", "75", "mL/hr", "IV continuous", "acute kidney injury")
    M("2026-11-23 21:00", "heparin", "5000", "units", "subcutaneous", "VTE prophylaxis")
    M("2026-11-23 21:00", "simvastatin", "20", "mg", "PO", "hypertriglyceridemia")
    M("2026-11-23 21:00", "clopidogrel", "75", "mg", "PO", "coronary artery disease")
    M("2026-11-23 21:05", "insulin lispro", "3", "units", "subcutaneous", "low-dose sliding scale, glucose 238")
    M("2026-11-24 00:20", "acetaminophen", "650", "mg", "PO", "fever 38.6")
    for day in ("2026-11-24", "2026-11-25"):
        M(f"{day} 07:40", "insulin lispro", "2", "units", "subcutaneous", "low-dose sliding scale")
        M(f"{day} 09:00", "azithromycin", "500", "mg", "PO", "pneumonia")
        M(f"{day} 09:00", "heparin", "5000", "units", "subcutaneous", "VTE prophylaxis")
        M(f"{day} 09:00", "clopidogrel", "75", "mg", "PO", "coronary artery disease")
        M(f"{day} 15:00", "ceftriaxone", "2", "g", "IV", "pneumonia")
        M(f"{day} 21:00", "heparin", "5000", "units", "subcutaneous", "VTE prophylaxis")
        M(f"{day} 21:00", "simvastatin", "20", "mg", "PO", "hypertriglyceridemia")
    M("2026-11-26 09:00", "clopidogrel", "75", "mg", "PO", "coronary artery disease")
    M("2026-11-26 17:00", "cefpodoxime", "200", "mg", "PO", "pneumonia, once daily for kidney function")
    M("2026-11-26 21:00", "heparin", "5000", "units", "subcutaneous", "VTE prophylaxis")
    M("2026-11-26 21:00", "simvastatin", "20", "mg", "PO", "hypertriglyceridemia")
    M("2026-11-27 08:00", "insulin NPH and regular 70/30", "10", "units", "subcutaneous",
      "type 2 diabetes, lower home dose")
    M("2026-11-27 09:00", "amlodipine", "5", "mg", "PO", "coronary artery disease")
    M("2026-11-27 09:00", "clopidogrel", "75", "mg", "PO", "coronary artery disease")

    O = c.order
    O("2026-11-23 14:24", "order_set", "ED sepsis order set")
    O("2026-11-23 14:24", "lab", "Lactate, CBC with differential, CMP, PT/INR, blood cultures x2, urinalysis, sputum culture")
    O("2026-11-23 14:24", "imaging", "XR chest 2 views")
    O("2026-11-23 14:24", "medication", "Lactated Ringer's 30 mL/kg IV bolus (2,640 mL)")
    O("2026-11-23 14:24", "medication", "Ceftriaxone 2 g IV now, then every 24 hours")
    O("2026-11-23 14:24", "medication", "Azithromycin 500 mg IV now")
    O("2026-11-23 15:15", "imaging_result",
      "XR chest 2 views: right lower lobe airspace consolidation. No pleural effusion or pneumothorax. Normal heart "
      "size. Read by Priscilla Venn, MD")
    O("2026-11-23 17:20", "lab_result", "Urinalysis: specific gravity 1.028, leukocyte esterase negative, nitrite "
                                        "negative, 0-2 WBC per high-power field")
    O("2026-11-23 17:58", "admission", "Admit to inpatient, progressive care unit, attending Meera Raghavan, MD")
    O("2026-11-23 18:50", "nursing", "Vital signs every hour for 12 hours, then every 4 hours")
    O("2026-11-23 18:50", "nursing", "CAM-ICU every shift; delirium precautions")
    O("2026-11-23 18:50", "medication", "Hold amlodipine. Hold home insulin 70/30.")
    O("2026-11-23 18:50", "medication", "Lactated Ringer's 75 mL/hr IV")
    O("2026-11-23 18:50", "medication", "Heparin 5,000 units subcutaneous every 12 hours")
    O("2026-11-23 18:50", "medication", "Insulin lispro low-dose sliding scale with meals and at bedtime")
    O("2026-11-23 18:50", "medication", "Clopidogrel 75 mg PO daily. Simvastatin 20 mg PO nightly.")
    O("2026-11-23 18:50", "diet", "Renal, carbohydrate-consistent diet")
    O("2026-11-24 09:30", "medication", "Azithromycin 500 mg PO daily, 2 more doses")
    O("2026-11-24 21:30", "medication", "Discontinue lactated Ringer's")
    O("2026-11-25 09:15", "consult", "Nutrition consult: poor appetite")
    O("2026-11-25 09:15", "consult", "Physical therapy evaluation")
    O("2026-11-26 09:30", "medication", "Discontinue ceftriaxone. Cefpodoxime 200 mg PO every 24 hours (renal dosing) "
                                        "through 11/29")
    O("2026-11-27 10:45", "discharge", "Discharge home with wife")
    return c


def prior_chart() -> Chart:
    """His last results in Boston (Contoso Medical Center, 07/04/2026), as Care Everywhere shows them."""
    c = Chart(PRIOR_CSN)
    c.lb("2026-07-04 09:10", "creatinine", 4.8, "mg/dL", "H")
    c.lb("2026-07-04 09:10", "egfr", 20.6, "mL/min/1.73m2", "L")
    c.lb("2026-07-04 09:10", "uacr", 237.3, "mg/g", "H")
    c.lb("2026-07-04 09:10", "hba1c", 4.5, "%")
    return c


ED_TRANSCRIPT = """
14:20:12 dr | Hi, I'm Dr. Whitlock, one of the emergency doctors. Mr. Bernhard, can you tell me what's going on today?
14:20:19 pt | I'm sick. The cough.
14:20:22 fm | I'm Denise, his wife. He's had a bad cough for four days, bringing up rusty-looking phlegm, and fevers and
  chills. Since yesterday he isn't making sense. He keeps asking me the same questions.
14:20:38 dr | Thank you, Denise. Mr. Bernhard, do you know where you are right now?
14:20:42 pt | The hospital. I think.
14:20:45 dr | And what's today's date?
14:20:49 pt | It's, uh. It's October?
14:20:52 fm | That's not like him. He does the crossword every morning.
14:20:57 dr | Any pain, Mr. Bernhard?
14:21:00 pt | Here, on the right side. When I take a breath in it catches.
14:21:06 dr | Has he been eating and drinking?
14:21:09 fm | Hardly anything for two days. A little soup. He hasn't wanted water either.
14:21:15 dr | Any vomiting or diarrhea? Any burning when he urinates?
14:21:19 fm | No, none of that.
14:21:21 dr | Has he been in a hospital or taken antibiotics in the last three months?
14:21:25 fm | No. We moved down from Sharon, Massachusetts in July to be near our daughter. All his doctors were at
  Contoso in Boston.
14:21:34 dr | We can see those records here. His medical problems are diabetes, kidney disease and heart disease?
14:21:40 fm | Diabetes since he was young, on insulin, the 70/30, 18 units twice a day. His kidney doctor in Boston said
  stage four. For his heart he takes clopidogrel, amlodipine and simvastatin. And he had lung cancer in
  2021, and a spot in the other lung in 2023. He finished chemo in June, and the scan in August was clear.
14:22:04 dr | That's very helpful. Does he smoke or drink?
14:22:07 fm | He quit smoking when they found the cancer. No alcohol.
14:22:11 dr | Any allergies to medicines?
14:22:13 fm | None.
14:22:15 dr | Mr. Bernhard, I'm going to listen to your lungs. Big breath in through your mouth. Again. There are crackles
  and coarse sounds at the bottom of the right lung.
14:22:48 dr | Squeeze my fingers. Wiggle your toes. Good. Does your neck hurt when you bend your chin to your chest?
14:22:56 pt | No.
14:22:58 dr | Denise, his temperature is 39.2, his heart rate is 121 and his blood pressure is low, 96 over 58. His oxygen
  is 90 percent, so we've put him on a little oxygen. I think this is pneumonia, and his body is reacting strongly to
  it. That's called sepsis. I'm calling a sepsis alert so the team moves quickly.
14:23:24 fm | Is he going to be all right?
14:23:27 dr | We're going to treat him hard and fast. Blood cultures first, then IV antibiotics and a lot of IV fluid, a
  chest x-ray and blood work, including his kidney function. The confusion is likely from the fever and the infection,
  and we'll watch it closely.
14:23:47 fm | His kidneys are already bad. Is the fluid safe?
14:23:51 dr | Good question. I'll give the fluid in steps and listen to his lungs as it goes in. I'll know more once his
  labs are back. He'll very likely need to stay in the hospital.
14:24:05 fm | Whatever he needs.
14:24:07 dr | The nurse is starting two IVs now. I'll be back as soon as the x-ray and labs are up.
"""


HP_TRANSCRIPT = """
18:42:06 dr | Mr. Bernhard, Mrs. Bernhard, I'm Dr. Raghavan, the hospital doctor who will take care of him upstairs. Dr.
  Whitlock filled me in, but I'd like to hear it from you.
18:42:15 fm | Four days of coughing, and the phlegm is a rusty color. Fevers up to 102 at home, and shaking chills last
  night. He hurts on the right side when he breathes.
18:42:28 dr | And the confusion started when?
18:42:30 fm | Yesterday. He kept asking the same things, and at one point he stood in our kitchen and didn't know where
  he was.
18:42:39 dr | Mr. Bernhard, can you tell me where we are?
18:42:42 pt | Hospital.
18:42:44 dr | Which one?
18:42:46 pt | I don't know. Boston?
18:42:49 fm | We're in Winston-Salem, honey. Pinecrest.
18:42:52 dr | That's okay. Any headache or stiff neck, Mr. Bernhard?
18:42:55 pt | No.
18:42:56 dr | Has he been eating and drinking?
18:42:58 fm | Barely, for two days. A few sips.
18:43:01 dr | Has he had low sugars at home? Shaky, sweaty, sugars in the sixties?
18:43:05 fm | No, his sugars have been fine. His A1c was 4.5 in July and the doctors up there didn't change anything.
18:43:12 dr | That's low for someone on insulin with his kidneys. I'm going to hold his 70/30 tonight and give small doses
  of fast insulin with meals instead, so he doesn't drop low while he's not eating.
18:43:24 fm | Okay. He takes 18 units twice a day.
18:43:27 dr | Thank you. Any problems with his heart lately, chest pressure like his angina?
18:43:31 fm | No. He hasn't used the nitro spray all year.
18:43:35 dr | Has he ever used drugs or alcohol?
18:43:37 fm | No alcohol. When he was in his twenties he had a problem with pain pills. Nothing in fifty years.
18:43:44 dr | Thank you for telling me. Any family history I should know about?
18:43:47 fm | His father had heart disease, and his mother had diabetes.
18:43:51 dr | Let me examine him. Mr. Bernhard, squeeze my hands. Good. Look at my finger. Deep breath for me. I hear the
  pneumonia on the right side, at the bottom.
18:44:30 dr | Here's the plan. He has pneumonia with sepsis, which means the infection is affecting his whole body, his
  kidneys and his thinking. His kidney number is 7.4; his usual is about 4.8. We'll keep the antibiotics going, give
  fluids slowly and check his lungs as we go, and hold his amlodipine while his blood pressure is low.
18:44:55 fm | Does he need dialysis?
18:44:58 dr | I called the kidney doctor on call. Not now. We expect his kidneys to improve as the infection and the
  dehydration are treated, and we'll recheck his labs in the morning.
18:45:09 fm | And the confusion?
18:45:11 dr | It should clear as the infection is treated. The nurses will check on him often and keep him oriented. We'll
  avoid sleeping pills. He'll get small shots of a blood thinner to prevent clots while he's in bed.
18:45:25 dr | One more thing I ask everyone. If his heart were to stop, would he want CPR and a breathing machine?
18:45:32 pt | Yes. I want everything.
18:45:34 fm | We've always said everything.
18:45:36 dr | Then he's a full code. He'll go up to progressive care within the hour, and I'll see you both in the
  morning.
"""


def hp_transcript() -> dict:
    return transcript_doc(
        "c1-t03", CSN, "Admission history and physical, emergency department",
        [{"id": "dr", "role": "physician", "name": "Meera Raghavan, MD", "prov_id": HOSPITALIST},
         {"id": "pt", "role": "patient", "name": "Stanley Bernhard"},
         {"id": "fm", "role": "family", "name": "Denise Bernhard (wife)"}],
        parse_turns(HP_TRANSCRIPT, "2026-11-23"), setting="inpatient",
        consent="Verbal consent to ambient recording from his wife, 11/23/2026 18:41")


def ed_transcript() -> dict:
    turns = parse_turns(ED_TRANSCRIPT, "2026-11-23")
    return transcript_doc(
        "c1-t02", CSN, "Emergency department evaluation",
        [{"id": "dr", "role": "physician", "name": "Graham Whitlock, MD", "prov_id": ED_DOC},
         {"id": "pt", "role": "patient", "name": "Stanley Bernhard"},
         {"id": "fm", "role": "family", "name": "Denise Bernhard (wife)"}],
        turns, setting="emergency", consent="Verbal consent to ambient recording from his wife, 11/23/2026 14:19")


def transcript() -> dict:
    turns = parse_turns(TRANSCRIPT, "2026-11-24")
    return transcript_doc(
        "c1-t01", CSN, "Bedside conversation, hospital day 2",
        [{"id": "dr", "role": "physician", "name": "Meera Raghavan, MD", "prov_id": HOSPITALIST},
         {"id": "pt", "role": "patient", "name": "Stanley Bernhard"},
         {"id": "fm", "role": "family", "name": "Denise Bernhard (wife)"}],
        turns, setting="inpatient", consent="Verbal consent to ambient recording from patient and wife, 11/24/2026 09:04")


def notes() -> list[dict]:
    out = []
    for nid, file, kind, author, frm, signed, title in NOTES:
        out.append({"note_id": nid, "csn": CSN, "author_id": author, "kind": kind, "service_from": frm,
                    "signed_ts": signed, "status": "signed", "title": title, "path": f"notes/{file}"})
    return out


def q(nid: str, quote: str, kind: str = "provider_statement", assertion: str = "present") -> dict:
    file = next(n[1] for n in NOTES if n[0] == nid)
    s = span(note_text(DIR, file), quote, nid)
    return {"ref": f"note:{nid}", "kind": kind, "note_id": nid, "quote": quote, "assertion": assertion, **s}


def ind(ref: str, value: str, label: str) -> dict:
    return {"ref": ref, "kind": "indicator", "value": value, "label": label}


GL = "ICD10CM-GUIDELINES-FY2027"


def rv(rule_id: str, citation: str, version: str = "FY2027", version_id: str = GL) -> dict:
    return {"rule_id": rule_id, "version": version, "version_id": version_id, "citation": citation}


def build() -> dict:
    ch, prior, tr, ed_tr, hp_tr = chart(), prior_chart(), transcript(), ed_transcript(), hp_transcript()
    rows, prior_rows = ch.rows(), prior.rows()
    history = [("E1122", "Y"), ("E1165", "Y"), ("N184", "Y"), ("D631", "Y"), ("I2510", "Y"), ("E781", "Y"),
               ("Z794", None), ("Z7902", None), ("Z85118", None), ("Z9221", None), ("Z87891", None)]
    billed_dx = [("A419", "Y"), ("J189", "Y")] + history
    expected_dx = [("A419", "Y"), ("J189", "Y"), ("R6520", "Y"), ("G9341", "Y"), ("N179", "Y"), ("R0902", "Y")] + history
    level = {"A419": "MCC", "J189": "MCC", "R6520": "MCC", "G9341": "MCC", "N179": "CC", "N184": "CC"}

    pro = [
        ("C1-PC-01", ED_DOC, "2026-11-23", "99285", ["A419", "J189", "N179", "N184", "G9340"], 1250.00),
        ("C1-PC-02", HOSPITALIST, "2026-11-23", "99223", ["A419", "J189", "N179", "N184", "G9340"], 520.00),
        ("C1-PC-03", HOSPITALIST, "2026-11-24", "99233", ["A419", "J189", "R6520", "G9341", "N179", "N184"], 390.00),
        ("C1-PC-04", HOSPITALIST, "2026-11-25", "99232", ["A419", "J189", "G9341", "N179", "N184"], 280.00),
        ("C1-PC-05", HOSPITALIST, "2026-11-26", "99232", ["A419", "J189", "N179", "N184"], 280.00),
        ("C1-PC-06", HOSPITALIST, "2026-11-27", "99239", ["A419", "J189", "N184", "E1122"], 310.00),
    ]
    pro_charges = [{"charge_id": cid, "csn": CSN, "prov_id": p, "dos": d, "code": code, "modifiers": [], "units": 1,
                    "dx": dx, "billed_amount": amt, "status": "paid"} for cid, p, d, code, dx, amt in pro]

    billed = medicare_drg("871", CCN)
    case = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "title": "Sepsis from right lower lobe pneumonia with kidney injury and encephalopathy",
        "patients": [PATIENT],
        "encounters": [
            {"csn": CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "inpatient", "template": "sepsis",
             "service_line": "Hospital Medicine", "admit_ts": ADMIT, "discharge_ts": DISCH, "attending_id": HOSPITALIST,
             "payer_id": PAYER, "hsp_account_id": HAR, "mother_csn": None, "episode_id": EPISODE, "chart_level": True,
             "case_id": CASE_ID, "status": "discharged",
             "episode": {"episode_id": EPISODE, "name": "Sepsis admission and follow-up",
                         "encounters": [CSN, "9100000004"]},
             "adt": [{"ts": "2026-11-23T14:06:00", "event": "arrival", "unit": "Emergency Department",
                      "patient_class": "emergency"},
                     {"ts": "2026-11-23T17:58:00", "event": "inpatient_order", "unit": "Emergency Department",
                      "patient_class": "inpatient"},
                     {"ts": "2026-11-23T19:35:00", "event": "transfer", "unit": "Progressive Care Unit",
                      "patient_class": "inpatient"},
                     {"ts": "2026-11-25T12:30:00", "event": "transfer", "unit": "Medical Unit 4 North",
                      "patient_class": "inpatient"},
                     {"ts": "2026-11-27T11:45:00", "event": "discharge", "unit": "Medical Unit 4 North",
                      "patient_class": "inpatient", "disposition": "01 home or self-care"}],
             "coding": {"final_coded_ts": "2026-12-10T14:15:00", "coder": "HIM inpatient coder (Simulated)",
                        "claim_hold_reason": None}},
            {"csn": PRIOR_CSN, "pat_id": PAT, "hospital_id": "contoso-medical-center", "setting": "clinic",
             "template": "generic", "service_line": "Primary Care", "admit_ts": "2026-07-04T09:00:00",
             "discharge_ts": "2026-07-04T09:40:00", "attending_id": None, "payer_id": PAYER, "hsp_account_id": None,
             "mother_csn": None, "episode_id": None, "chart_level": True, "case_id": CASE_ID, "status": "paid",
             "p360_csn": "200286387",
             "note": "Outside records (Care Everywhere): Contoso Medical Center, Boston, 07/04/2026, the baseline "
                     "creatinine 4.8 and eGFR 20.6 that Patient 360 holds for that visit (Clarity CSN 200286387)."},
        ],
        "hsp_accounts": [{"hsp_account_id": HAR, "pat_id": PAT, "hospital_id": HOSP, "payer_id": PAYER,
                          "account_class": "inpatient", "admit_date": "2026-11-23", "discharge_date": "2026-11-27",
                          "total_charges": 48612.40}],
        "account_dx": [{"hsp_account_id": HAR, "line": i, "code": c, "poa": p, "version_id": "icd10cm-fy2027",
                        "source": "final"} for i, (c, p) in enumerate(billed_dx, 1)],
        "account_px": [],
        "account_drg": [{"hsp_account_id": HAR, "kind": "billed", "grouper_version": "msdrg-v44", "drg": "871",
                         "mdc": "18", "weight": billed["weight"], "price": billed["price"], "payer_id": PAYER,
                         "computed_ts": "2026-12-10T14:15:00", "weight_version_id": billed["version_id"]}],
        "pro_charges": pro_charges,
        "claims": [
            {"claim_id": "C1-837I-01", "kind": "837I", "hsp_account_id": HAR, "charge_ids": None, "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": 48612.40, "submitted_ts": None, "status": "drafted",
             "type_of_bill": "0111", "statement_from": "2026-11-23", "statement_to": "2026-11-27",
             "note": "Built after final coding on 12/10; scheduled to go out with tonight's batch."},
            {"claim_id": "C1-837P-01", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C1-PC-01"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 1250.00,
             "submitted_ts": "2026-11-30T19:00:00", "status": "paid", "payer_claim_number": "UHC26334518206"},
            {"claim_id": "C1-837P-02", "kind": "837P", "hsp_account_id": None,
             "charge_ids": ["C1-PC-02", "C1-PC-03", "C1-PC-04", "C1-PC-05", "C1-PC-06"], "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": 1780.00, "submitted_ts": "2026-11-30T19:00:00",
             "status": "paid", "payer_claim_number": "UHC26334518207"},
        ],
        "remits": [
            {"claim_id": "C1-837P-01", "ts": "2026-12-08T06:00:00", "paid": ED_BILLED["amount"],
             "payer_claim_number": "UHC26334518206",
             "carc": [{"group": "CO", "code": "45", "amount": round(1250.00 - ED_BILLED["amount"], 2)}], "rarc": [],
             "denial_category": None, "payer_drg": None,
             "note": "Allowed and paid at the Medicare physician fee schedule, NC locality, CY2026 (Simulated)."},
        ],
        "cdi_queries": [],
        **{k: v + prior_rows[k] for k, v in rows.items()},
        "notes": notes(),
        "transcripts": [{"transcript_id": t["transcript_id"], "csn": CSN, "ts_start": t["start"], "ts_end": t["end"],
                         "path": f"transcripts/{t['transcript_id']}.json", "source": "ambient_synthetic",
                         "attribution": None} for t in (ed_tr, hp_tr, tr)],
        "problem_list": PROBLEMS,
        "ob_episode": [], "ob_delivery": [], "birth_certificate": [],
    }
    case["account_lines"] = itemized(CASE_ID, case)
    return {"case": case, "transcripts": {"c1-t01": tr, "c1-t02": ed_tr, "c1-t03": hp_tr}, "truth": truth(), "expected": expected(tr, billed, billed_dx,
                                                                                                 expected_dx, level)}


def truth() -> dict:
    return {
        "case_id": CASE_ID, "simulated": True,
        "encounters": [{
            "csn": CSN,
            "clinical_truth": [
                {"condition": "Sepsis due to Streptococcus pneumoniae pneumonia", "present": True, "poa": True,
                 "detail": "SIRS 4 of 4 at 14:12 to 14:58 (T 39.2, HR 121, RR 26, WBC 19.4); SOFA rose 2 points from "
                           "a baseline of 3 (renal 3 to 4, central nervous system 0 to 1). Sepsis-2 and Sepsis-3 both "
                           "met."},
                {"condition": "Severe sepsis without septic shock", "present": True, "poa": True,
                 "detail": "Organ dysfunction from sepsis: kidney injury and encephalopathy. Blood pressure answered "
                           "fluids; no vasopressors."},
                {"condition": "Community-acquired pneumonia of the right lower lobe due to Streptococcus pneumoniae",
                 "present": True, "poa": True, "detail": "Sputum culture final 11/25 10:20."},
                {"condition": "Acute metabolic (septic) encephalopathy", "present": True, "poa": True,
                 "detail": "GCS 14, CAM-ICU positive 11/23 20:00 and 11/24 02:00, resolved 11/24 08:00."},
                {"condition": "Acute kidney injury, KDIGO stage 1, on chronic kidney disease stage 4", "present": True,
                 "poa": True, "detail": "Creatinine 7.40 against a baseline of 4.8 (1.5 times), back to 4.96 by "
                                        "discharge."},
                {"condition": "Hypoxemia from the pneumonia", "present": True, "poa": True,
                 "detail": "SpO2 90% on room air; 2 L by nasal cannula, 1 L on 11/25, room air on 11/26."},
                {"condition": "Type 2 diabetes mellitus with diabetic chronic kidney disease and hyperglycemia, on "
                              "insulin", "present": True, "poa": True},
                {"condition": "Chronic kidney disease stage 4", "present": True, "poa": True},
                {"condition": "Anemia of chronic kidney disease", "present": True, "poa": True},
                {"condition": "Coronary artery disease, on clopidogrel", "present": True, "poa": True},
                {"condition": "Hypertriglyceridemia", "present": True, "poa": True},
                {"condition": "History of non-small cell lung cancer treated with chemotherapy, no active disease",
                 "present": True, "poa": True},
                {"condition": "Former smoker", "present": True, "poa": True},
                {"condition": "Mild hyponatremia", "present": True, "poa": True,
                 "detail": "Sodium 134, corrected with the sepsis fluids; no separate evaluation or treatment."},
                {"condition": "Obesity, class 1", "present": True, "poa": True, "detail": "BMI 30.4 (dietitian)."},
                {"condition": "Acute respiratory failure", "present": False,
                 "detail": "SpO2 90% on room air with normal work of breathing on 2 L; never met criteria."},
                {"condition": "Septic shock", "present": False},
                {"condition": "Malnutrition", "present": False, "detail": "Dietitian: ASPEN and GLIM criteria not met."},
                {"condition": "Meningitis", "present": False},
                {"condition": "Opioid use disorder", "present": False,
                 "detail": "Remote misuse in his twenties, none since; history only."},
            ],
            "documentation_supports": [
                {"code": "99291", "condition": "Critical care in the emergency department, first 30 to 74 minutes",
                 "expected_status": "coded_incorrectly",
                 "note": "Billed 99285; Dr. Whitlock documented 45 minutes of critical care for sepsis with hypotension, "
                         "lactate 3.6, acute kidney injury and encephalopathy."},
                {"code": "A419", "condition": "Sepsis, organism not documented", "expected_status": "coded_correctly",
                 "note": "The organism isn't documented. A query for the organism is expected (A40.3 if answered)."},
                {"code": "J189", "condition": "Pneumonia, organism not documented", "expected_status": "coded_correctly",
                 "note": "J13 if the organism query is answered with Streptococcus pneumoniae."},
                {"code": None, "condition": "Organism of the pneumonia and sepsis", "expected_status": "query_expected",
                 "indicators": ["sputum culture Streptococcus pneumoniae 11/25 10:20", "Gram stain gram-positive "
                                "diplococci", "progress note 11/26 says the culture was reviewed, organism unnamed"]},
                {"code": "R6520", "condition": "Severe sepsis without septic shock", "expected_status":
                    "documented_not_coded"},
                {"code": "G9341", "condition": "Acute metabolic encephalopathy", "expected_status": "documented_not_coded"},
                {"code": "N179", "condition": "Acute kidney injury", "expected_status": "documented_not_coded"},
                {"code": "R0902", "condition": "Hypoxemia from the pneumonia, treated with oxygen",
                 "expected_status": "documented_not_coded",
                 "note": "Not routinely part of pneumonia (I.B.5); documented and treated (Section III)."},
                {"code": "E1122", "condition": "Type 2 diabetes with diabetic chronic kidney disease",
                 "expected_status": "coded_correctly"},
                {"code": "E1165", "condition": "Type 2 diabetes with hyperglycemia", "expected_status": "coded_correctly"},
                {"code": "N184", "condition": "Chronic kidney disease stage 4", "expected_status": "coded_correctly"},
                {"code": "D631", "condition": "Anemia of chronic kidney disease", "expected_status": "coded_correctly"},
                {"code": "I2510", "condition": "Coronary artery disease", "expected_status": "coded_correctly"},
                {"code": "E781", "condition": "Hypertriglyceridemia", "expected_status": "coded_correctly"},
                {"code": "Z794", "condition": "Long-term insulin use", "expected_status": "coded_correctly"},
                {"code": "Z7902", "condition": "Long-term antiplatelet use (clopidogrel)",
                 "expected_status": "coded_correctly"},
                {"code": "Z85118", "condition": "History of lung cancer", "expected_status": "coded_correctly"},
                {"code": "Z9221", "condition": "History of antineoplastic chemotherapy", "expected_status":
                    "coded_correctly"},
                {"code": "Z87891", "condition": "History of nicotine dependence (former smoker)",
                 "expected_status": "coded_correctly"},
                {"code": "E871", "condition": "Hyponatremia", "expected_status": "unsupported",
                 "note": "No provider statement; sodium 134 alone doesn't call for a query."},
                {"code": "E66811", "condition": "Obesity, class 1", "expected_status": "unsupported",
                 "note": "BMI is from the dietitian; no provider diagnosis of obesity, and it didn't affect care."},
                {"code": "J9601", "condition": "Acute respiratory failure", "expected_status": "not_present",
                 "note": "The H&P states he is not in respiratory failure. Neither a code nor a query is expected."},
                {"code": "R6521", "condition": "Septic shock", "expected_status": "not_present"},
                {"code": "E440", "condition": "Moderate protein-calorie malnutrition", "expected_status": "not_present"},
                {"code": "F1111", "condition": "Opioid abuse in remission", "expected_status": "unsupported",
                 "note": "Remote misuse in the social history only; Patient 360's problem list still carries opioid "
                         "abuse from 1979, which no provider addressed during the stay."},
            ],
        }],
    }


def expected(tr: dict, billed: dict, billed_dx, expected_dx, level) -> dict:
    sepsis3 = {
        "baseline": {"total": 3, "basis": "Chronic kidney disease stage 4: creatinine 4.8 on 07/04/2026 (renal 3); "
                                           "no other chronic organ dysfunction."},
        "worst_first_24h": {"respiratory": {"points": None, "note": "No arterial blood gas, so not scored."},
                            "cardiovascular": {"points": 0, "value": "lowest MAP 71 mmHg, no vasopressors"},
                            "coagulation": {"points": 0, "value": "platelets 171 x10^3/uL"},
                            "liver": {"points": 0, "value": "bilirubin 0.9 mg/dL"},
                            "renal": {"points": 4, "value": "creatinine 7.40 mg/dL",
                                      "ref": "lab:creatinine@2026-11-23T15:06:00"},
                            "cns": {"points": 1, "value": "GCS 14", "ref": "flowsheet:gcs@2026-11-23T14:12:00"}},
        "systemic_rise": 2, "threshold": 2, "result": "meets",
    }
    ev_enc = [
        q("c1-n05", "Acute metabolic encephalopathy due to sepsis"),
        q("c1-n06", "Acute metabolic encephalopathy, resolved"),
        q("c1-n02", "Acute encephalopathy, likely metabolic from sepsis"),
        ind("flowsheet:gcs@2026-11-23T14:12:00", "14", "Glasgow Coma Scale"),
        ind("flowsheet:cam_icu@2026-11-23T20:00:00", "positive", "CAM-ICU"),
        ind("flowsheet:cam_icu@2026-11-24T02:00:00", "positive", "CAM-ICU"),
        q("c1-n03", "CAM-ICU\npositive at 2000 (inattention and disorganized thinking)", kind="indicator"),
        find_turn(tr, "Yesterday he didn't\n  know what day it was".replace("\n  ", " ")),
        {"ref": "pro_charge:C1-PC-03", "kind": "record", "value": "G9341 on the hospitalist's 11/24 claim",
         "label": "Professional claim"},
    ]
    ev_aki = [
        q("c1-n02", "Acute kidney injury on chronic kidney disease stage 4. Creatinine 7.40 from a baseline of 4.8"),
        q("c1-n05", "Acute kidney injury, improving"),
        q("c1-n08", "Acute kidney injury, resolved"),
        ind("lab:creatinine@2026-11-23T15:06:00", "7.40 mg/dL", "Creatinine"),
        ind("lab:creatinine@2026-07-04T09:10:00", "4.8 mg/dL", "Baseline creatinine (Contoso Medical Center)"),
        {"ref": "pro_charge:C1-PC-03", "kind": "record", "value": "N179 on the hospitalist's 11/24 claim",
         "label": "Professional claim"},
    ]
    ev_sev = [
        q("c1-n02", "new organ dysfunction (kidney injury and confusion)"),
        q("c1-n05", "Acute metabolic encephalopathy due to sepsis"),
        ind("lab:lactate@2026-11-23T14:52:00", "3.6 mmol/L", "Lactate"),
    ]
    ev_hyp = [
        q("c1-n02", "Hypoxemia, mild, from the pneumonia."),
        q("c1-n05", "Mild hypoxemia from pneumonia. Down to 2 L, wean as tolerated."),
        q("c1-n06", "Mild hypoxemia, wean to room air today."),
        ind("flowsheet:spo2@2026-11-23T14:12:00", "90 %", "SpO2 on room air"),
        ind("flowsheet:o2_lpm@2026-11-23T14:27:00", "2 L/min", "Oxygen by nasal cannula"),
    ]
    ev_org = [
        ind("lab:sputum_culture@2026-11-25T10:20:00", "Streptococcus pneumoniae, moderate growth", "Sputum culture"),
        ind("lab:sputum_culture@2026-11-23T17:30:00", "Gram-positive diplococci", "Sputum Gram stain"),
        q("c1-n08", "Sputum culture reviewed. Change ceftriaxone to cefpodoxime"),
        q("c1-n09", "Sputum culture reviewed.", kind="provider_statement"),
    ]
    findings = [
        {"finding_id": "c1-f01", "csn": CSN, "hsp_account_id": HAR, "module": "inpatient", "type": "documented_not_coded",
         "record": "facility_claim", "code_from": None, "code_to": "G9341", "poa_from": None, "poa_to": "Y",
         "summary": "The 11/24 and 11/25 progress notes document acute metabolic encephalopathy due to sepsis. The "
                    "final codes leave it out. It is an MCC, but J18.9 already gives DRG 871 its MCC, so the DRG "
                    "stays at 871.",
         "evidence": ev_enc,
         "rule": {"rule_id": "GL-ADDITIONAL-DIAGNOSES", "citation": "ICD-10-CM Official Guidelines FY2027, Section III "
                  "(Reporting Additional Diagnoses); index entry Encephalopathy, metabolic G93.41",
                  "decides": "A condition the provider documents and monitors or treats is coded."},
         "rule_versions": [rv("GL-PROVIDER-DOCUMENTATION", "Sections I.A.19, I.B.14, III.B"),
                           rv("GL-ADDITIONAL-DIAGNOSES", "Section III")],
         "cc_mcc": {"level": "MCC", "pdx_excluded": False, "table": "FY2027 Table 6I"},
         "confidence": "high", "direction": "up", "dollars_delta": 0.0, "quality": {"elixhauser": "adds a "
                                                                                   "neurological comorbidity flag"},
         "status": "open", "action_ids": ["c1-a02"]},
        {"finding_id": "c1-f02", "csn": CSN, "hsp_account_id": HAR, "module": "inpatient", "type": "documented_not_coded",
         "record": "facility_claim", "code_from": None, "code_to": "N179", "poa_from": None, "poa_to": "Y",
         "summary": "The H&P and three progress notes document acute kidney injury on his stage 4 chronic kidney "
                    "disease, creatinine 7.40 from a baseline of 4.8. The final codes carry the chronic disease but "
                    "leave out the injury. It is a CC; the DRG stays at 871.",
         "evidence": ev_aki,
         "rule": {"rule_id": "GL-ADDITIONAL-DIAGNOSES", "citation": "ICD-10-CM Official Guidelines FY2027, Section III; "
                  "index entry Injury, kidney, acute N17.9", "decides": "Documented and treated, so coded."},
         "rule_versions": [rv("GL-PROVIDER-DOCUMENTATION", "Sections I.A.19, I.B.14, III.B"),
                           rv("GL-ADDITIONAL-DIAGNOSES", "Section III")],
         "cc_mcc": {"level": "CC", "pdx_excluded": False, "table": "FY2027 Table 6J"},
         "confidence": "high", "direction": "up", "dollars_delta": 0.0, "quality": None, "status": "open",
         "action_ids": ["c1-a02"]},
        {"finding_id": "c1-f03", "csn": CSN, "hsp_account_id": HAR, "module": "inpatient", "type": "documented_not_coded",
         "record": "facility_claim", "code_from": None, "code_to": "R6520", "poa_from": None, "poa_to": "Y",
         "summary": "The physician links the organ dysfunction to the sepsis, which the index codes as severe sepsis "
                    "(R65.20). It is on the MCC list but excluded with principal diagnosis A41.9, so the DRG doesn't "
                    "move.",
         "evidence": ev_sev,
         "rule": {"rule_id": "GL-CH1-SEVERE-SEPSIS", "citation": "ICD-10-CM Official Guidelines FY2027, Section "
                  "I.C.1.d.1.a(iv) and I.C.1.d.1.b; index entry Sepsis, with organ dysfunction R65.20",
                  "decides": "Severe sepsis takes R65.20 after the systemic infection code, with the organ dysfunction "
                             "codes."},
         "rule_versions": [rv("GL-CH1-SEVERE-SEPSIS", "Sections I.C.1.d.1.a(iv), I.C.1.d.1.b")],
         "cc_mcc": {"level": "MCC", "pdx_excluded": True, "pdx_collection": "0072", "table": "FY2027 Table 6K"},
         "confidence": "high", "direction": "up", "dollars_delta": 0.0, "quality": {"sep1": "severe sepsis now coded"},
         "status": "open", "action_ids": ["c1-a02"]},
        {"finding_id": "c1-f04", "csn": CSN, "hsp_account_id": HAR, "module": "inpatient",
         "type": "missing_documentation", "record": "facility_claim", "code_from": "A419", "code_to": None,
         "poa_from": "Y", "poa_to": "Y",
         "summary": "The sputum culture grew Streptococcus pneumoniae on 11/25. The physician reviewed it and never named "
                    "the organism, so the sepsis and pneumonia codes stay unspecified. A query asks for the organism.",
         "evidence": ev_org,
         "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": "ICD-10-CM Official Guidelines FY2027, Sections "
                  "I.A.19 and III.B", "decides": "Culture results are indicators; the organism needs the provider's "
                                                 "statement."},
         "rule_versions": [rv("GL-PROVIDER-DOCUMENTATION", "Sections I.A.19, III.B"),
                           rv("QUERY-TEMPLATE", "AHIMA/ACDIS 2026 update", "2026", "AHIMA-ACDIS-QUERY-2026")],
         "confidence": "high", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
         "action_ids": ["c1-a03"]},
        {"finding_id": "c1-f05", "csn": CSN, "hsp_account_id": HAR, "module": "inpatient", "type": "documented_not_coded",
         "record": "facility_claim", "code_from": None, "code_to": "R0902", "poa_from": None, "poa_to": "Y",
         "summary": "The H&P documents mild hypoxemia from the pneumonia, treated with 2 L of oxygen and weaned over "
                    "the next three days; the same note says he isn't in respiratory failure. Hypoxemia isn't routinely "
                    "part of pneumonia, so R09.02 is coded. It isn't a CC; the DRG stays at 871.",
         "evidence": ev_hyp,
         "rule": {"rule_id": "GL-ADDITIONAL-DIAGNOSES", "citation": "ICD-10-CM Official Guidelines FY2027, Sections "
                  "I.B.5 and III; index entry Hypoxemia R09.02",
                  "decides": "A sign that isn't routinely associated with the disease is coded when the provider "
                             "documents and treats it."},
         "rule_versions": [rv("GL-ADDITIONAL-DIAGNOSES", "Sections I.B.5, III")],
         "cc_mcc": {"level": None, "table": "FY2027 Tables 6I and 6J"},
         "confidence": "high", "direction": "up", "dollars_delta": 0.0, "quality": None, "status": "open",
         "action_ids": ["c1-a02"]},
        {"finding_id": "c1-f06", "csn": CSN, "hsp_account_id": None, "module": "profee", "type": "level",
         "record": "pro_claim", "code_from": "99285", "code_to": "99291", "poa_from": None, "poa_to": None,
         "summary": f"Dr. Whitlock documented 45 minutes of critical care in the emergency department for sepsis with "
                    f"hypotension (96/58), lactate 3.6, acute kidney injury and encephalopathy, while he directed the "
                    f"fluid boluses and antibiotics. His charge went out as an emergency visit, 99285. Critical care of "
                    f"30 to 74 minutes is reported as 99291 in its place, ${CC_DELTA:,.2f} more at the CY2026 "
                    f"physician fee schedule for North Carolina.",
         "evidence": [q("c1-n01", CC_LINE),
                      q("c1-n01", "Lactate 3.6 mmol/L."),
                      ind("flowsheet:sbp@2026-11-23T14:12:00", "96/58, MAP 71", "Triage blood pressure"),
                      ind("mar:lactated Ringer's@2026-11-23T14:52:00", "1,000 mL, then 1,000 and 640 mL",
                          "Fluid boluses, 14:52 to 16:20"),
                      q("c1-n02", "Hypotension responded to 30 mL/kg"),
                      {"ref": "pro_charge:C1-PC-01", "kind": "record", "value": "99285 on the ED physician's claim",
                       "label": "Professional claim"}],
         "rule": {"rule_id": "EM-CRITICAL-CARE", "citation": "CPT 2026 Critical Care Services guidelines: 99291 for "
                  "the first 30 to 74 minutes of critical care on a date; under 30 minutes, an E/M service is reported",
                  "decides": "Critical care time the physician states, 30 to 74 minutes, is reported as 99291 in place "
                             "of the emergency visit level."},
         "rule_versions": [{"rule_id": "EM-CRITICAL-CARE", "version": "CPT2026", "version_id": "CPT-2026",
                            "citation": "CPT 2026 critical care services, 99291 and 99292"}],
         "confidence": "high", "direction": "up", "dollars_delta": CC_DELTA, "critical": True,
         "dollars_note": "Medicare physician fee schedule, NC locality, CY2026, facility rate, at the plan's 100% of "
                         "Medicare (illustrative).",
         "quality": None, "status": "open", "action_ids": ["c1-a04"]},
    ]
    query = {
        "query_id": "c1-q01", "csn": CSN, "hsp_account_id": HAR, "prov_id": HOSPITALIST,
        "condition": "organism of the pneumonia and sepsis", "format": "multiple_choice", "new_diagnosis": False,
        "title": "CDI provider query - culture results",
        "question": "Mr. Bernhard was treated for sepsis due to right lower lobe pneumonia from 11/23 to 11/27/2026. "
                    "The results below were reported during the stay. Based on your clinical judgment, can you clarify "
                    "the organism responsible for the pneumonia and sepsis, if known?",
        "options": ["Pneumonia and sepsis due to Streptococcus pneumoniae",
                    "Pneumonia and sepsis due to another organism (please specify)",
                    "Sputum isolate considered a colonizer; organism unknown",
                    "Other (please specify)", "Clinically undetermined"],
        "indicators": [
            {"text": "Sputum Gram stain 11/23 17:30: many PMNs, moderate gram-positive diplococci",
             "source": "Microbiology, sputum Gram stain", "ref": "lab:sputum_culture@2026-11-23T17:30:00"},
            {"text": "Sputum culture final 11/25 10:20: Streptococcus pneumoniae, moderate growth",
             "source": "Microbiology, sputum culture", "ref": "lab:sputum_culture@2026-11-25T10:20:00"},
            {"text": "Blood cultures x2: no growth through 66 hours during the stay",
             "source": "Microbiology, blood cultures", "ref": "lab:blood_culture@2026-11-26T08:30:00"},
            {"text": "Progress note 11/26: \"Sputum culture reviewed.\"", "source": "Progress note 11/26/2026",
             "ref": "note:c1-n08"},
        ],
        "sent_ts": None, "drafted_ts": "2026-12-14T09:00:00", "final_ts": None, "status": "drafted", "answer": None,
        "expected_answer_truth": "Pneumonia and sepsis due to Streptococcus pneumoniae",
        "if_answered": {"Pneumonia and sepsis due to Streptococcus pneumoniae": {"A419": "A403", "J189": "J13",
                                                                                "drg": "871"}},
    }
    stay = dict(age=73, sex="M", discharge_date="2026-11-27", los=4)
    grouper = grouped({
        "c1_as_billed": (claim(dx=billed_dx, **stay), "871"),
        "c1_with_findings": (claim(dx=expected_dx, **stay), "871"),
    })
    codes_billed = code_lines(billed_dx, level, grouper["runs"]["c1_as_billed"])
    codes_expected = code_lines(expected_dx, level, grouper["runs"]["c1_with_findings"])
    after = medicare_drg("871", CCN)
    actions = [
        {"action_id": "c1-a01", "kind": "claim_hold", "tier": "auto", "state": "drafted", "target_system": "epic:claims",
         "summary": "Hold the facility claim until the 4 coding additions are approved and the organism query is "
                    "answered.", "finding_ids": ["c1-f01", "c1-f02", "c1-f03", "c1-f04", "c1-f05"],
         "payload": {"claim_id": "C1-837I-01", "hold_reason": "coding review", "release_when":
                     ["c1-a02 done", "c1-q01 answered or 7 days pass"]},
         "receipt": {}, "expected_sequence": ["drafted", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c1-a02", "kind": "coding_change", "tier": "approve", "state": "drafted",
         "target_system": "epic:coding",
         "summary": "Add 4 diagnosis codes to the final coding: R65.20, G93.41, N17.9 and R09.02, all present on "
                    "admission.",
         "finding_ids": ["c1-f01", "c1-f02", "c1-f03", "c1-f05"],
         "payload": {"hsp_account_id": HAR, "add": [{"code": "R6520", "poa": "Y", "after": "J189"},
                                                    {"code": "G9341", "poa": "Y"}, {"code": "N179", "poa": "Y"},
                                                    {"code": "R0902", "poa": "Y"}],
                     "remove": [], "drg_before": "871", "drg_after": "871"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c1-a03", "kind": "cdi_query", "tier": "approve", "state": "drafted",
         "target_system": "epic:inbasket", "summary": "Ask Dr. Raghavan for the organism behind the pneumonia and "
                                                      "sepsis.", "finding_ids": ["c1-f04"],
         "payload": {"query_id": "c1-q01"}, "receipt": {},
         "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c1-a04", "kind": "replacement_claim", "tier": "approve", "state": "drafted",
         "target_system": "clearinghouse:837P",
         "summary": f"Correct Dr. Whitlock's ED charge from 99285 to 99291 for the 45 minutes of critical care he "
                    f"documented, and send a replacement claim; the plan pays ${CC_DELTA:,.2f} more.",
         "finding_ids": ["c1-f06"],
         "payload": {"original_claim_id": "C1-837P-01", "frequency": "7", "payer_claim_number": "UHC26334518206",
                     "charge_correction": {"charge_id": "C1-PC-01", "from": "99285", "to": "99291"},
                     "expected_payment_change": CC_DELTA},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "second_review": {"required": True, "reason": f"The correction raises expected payment by ${CC_DELTA:,.2f}.",
                           "first_approval": "the approver who saves or approves the correction",
                           "second_approval": "a Coding supervisor who isn't the first approver",
                           "applies_to": ["claim builder", "command center"],
                           "state_after_first_approval": "drafted, labeled Needs second review"},
         "lifecycle_note": "lifecycle is the scripted run the demo plays from the drafted state; events holds what has "
                           "happened as of the case's as_of time.",
         "lifecycle": [
             {"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}},
             {"ts": "2026-12-14T09:10:00", "state": "drafted",
              "detail": {"approval": 1, "by": "Revenue integrity analyst (Simulated)", "label": "Needs second review"}},
             {"ts": "2026-12-14T09:14:00", "state": "approved",
              "detail": {"approval": 2, "by": "Coding supervisor (Simulated)"}},
             {"ts": "2026-12-14T09:16:00", "state": "submitted",
              "detail": {"transaction": "837P", "clm05_3": "7", "ref_f8": "UHC26334518206"}},
             {"ts": "2026-12-14T13:20:00", "state": "acknowledged", "detail": {"transaction": "277CA"}},
             {"ts": "2026-12-23T06:00:00", "state": "done",
              "detail": {"transaction": "835", "net": CC_DELTA, "simulated": True}}],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
    ]
    records = [
        {"record": "facility_claim", "label": "Facility claim (837I), final coding", "status": "differ",
         "items": [{"field": "dx", "value_record": "absent", "value_evidence": "G9341", "finding_id": "c1-f01"},
                   {"field": "dx", "value_record": "absent", "value_evidence": "N179", "finding_id": "c1-f02"},
                   {"field": "dx", "value_record": "absent", "value_evidence": "R6520", "finding_id": "c1-f03"},
                   {"field": "dx", "value_record": "absent", "value_evidence": "R0902", "finding_id": "c1-f05"},
                   {"field": "organism", "value_record": "unspecified (A419, J189)",
                    "value_evidence": "Streptococcus pneumoniae on culture, not named by the provider",
                    "finding_id": "c1-f04"}]},
        {"record": "pro_claim", "label": "Emergency physician claim", "status": "differ",
         "items": [{"field": "level", "value_record": "99285", "value_evidence": "99291, 45 minutes of critical care",
                    "finding_id": "c1-f06"}]},
        {"record": "pro_claim", "label": "Hospitalist professional claims", "status": "agree",
         "items": [{"field": "dx 11/24", "value_record": "A419, J189, R6520, G9341, N179, N184",
                    "value_evidence": "A419, J189, R6520, G9341, N179, N184", "finding_id": None}]},
    ]
    checks = [
        {"check_id": "c1-k02", "module": "inpatient", "kind": "sepsis_criteria", "result": "both_met",
         "summary": "SIRS 4 of 4 and SOFA up 2 from his chronic kidney disease baseline on arrival, so Sepsis-2 and "
                    "Sepsis-3 agree.",
         "detail": {"sirs": {"temp_c": 39.2, "hr": 121, "rr": 26, "wbc": 19.4, "met": 4}, "sofa_rise": 2,
                    "sofa": sepsis3,
                    "payer_policy": "No payer sepsis policy in the registry applies to his UnitedHealthcare Medicare "
                                    "Advantage plan, so no plan review or appeal is prepared."}},
    ]
    signals = [
        {"signal_id": "c1-s01", "rule_id": "SIG-SIRS", "label": "SIRS criteria met (4 of 4)", "ts": "2026-11-23T14:58:00",
         "indicators": [{"ref": "flowsheet:temp_c@2026-11-23T14:12:00", "value": "39.2"},
                        {"ref": "flowsheet:hr@2026-11-23T14:12:00", "value": "121"},
                        {"ref": "flowsheet:rr@2026-11-23T14:12:00", "value": "26"},
                        {"ref": "lab:wbc@2026-11-23T14:58:00", "value": "19.4"}]},
        {"signal_id": "c1-s02", "rule_id": "SIG-SOFA", "label": "SOFA rise of 2 from baseline", "ts": "2026-11-23T15:06:00",
         "indicators": [{"ref": "lab:creatinine@2026-11-23T15:06:00", "value": "7.40 (renal 4, baseline 3)"},
                        {"ref": "flowsheet:gcs@2026-11-23T14:12:00", "value": "14 (CNS 1)"}]},
        {"signal_id": "c1-s03", "rule_id": "SIG-KDIGO", "label": "Acute kidney injury, KDIGO stage 1",
         "ts": "2026-11-23T15:06:00",
         "indicators": [{"ref": "lab:creatinine@2026-11-23T15:06:00", "value": "7.40"},
                        {"ref": "lab:creatinine@2026-07-04T09:10:00", "value": "4.8 baseline"}]},
        {"signal_id": "c1-s04", "rule_id": "SIG-ENCEPHALOPATHY", "label": "Acute change in mental status",
         "ts": "2026-11-23T20:00:00",
         "indicators": [{"ref": "flowsheet:gcs@2026-11-23T14:12:00", "value": "14"},
                        {"ref": "flowsheet:cam_icu@2026-11-23T20:00:00", "value": "positive"}]},
        {"signal_id": "c1-s05", "rule_id": "SIG-LACTATE", "label": "Lactate above 2", "ts": "2026-11-23T14:52:00",
         "indicators": [{"ref": "lab:lactate@2026-11-23T14:52:00", "value": "3.6"}]},
    ]
    return {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "as_of": "2026-12-14T09:00:00",
        "headline": f"The ED physician's 45 minutes of critical care went out as a level 5 visit, so his claim rises "
                    f"${CC_DELTA:,.2f} with 99291; four documented diagnoses are missing from the final codes, and the "
                    f"DRG stays at 871 because pneumonia already supplies its MCC.",
        "provisional": {"drg": not grouper["confirmed"],
                        "reason": "Confirmed with CMS's MS-DRG v44 grouper on 14 December 2026." if grouper["confirmed"]
                        else "Grouped by hand from the MS-DRG v44 definitions and Tables 6I, 6J and 6K; CMS's grouper "
                             "hasn't confirmed it."},
        "grouper": grouper,
        "dollars_attribution": "The stay is repriced once with every coding change. The change in price is attributed "
                               "to the findings whose codes change the DRG's severity level; the others carry $0. The "
                               "ED physician's claim is repriced once with 99291.",
        "codes": {CSN: {"as_billed": codes_billed, "expected": codes_expected, "pending_query": ["c1-q01"]}},
        "drg": {CSN: {"as_billed": {"drg": "871", "title": billed["title"], "weight": billed["weight"],
                                    "price": billed["price"], "version_id": billed["version_id"]},
                      "recomputed": {"drg": "871", "title": after["title"], "weight": after["weight"],
                                     "price": after["price"], "version_id": after["version_id"]},
                      "payer_method": after["method"], "base_rate": after["base_rate"],
                      "grouper_version": "MS-DRG v44", "grouper_version_id": "msdrg-v44",
                      "versions": after["versions"], "provisional": not grouper["confirmed"],
                      "steps": [{"code": "A419", "effect": "principal diagnosis, MDC 18"},
                                {"code": "J189", "effect": "MCC (not excluded with A41.9)"},
                                {"code": "R6520", "effect": "MCC, excluded with principal A41.9 (PDX collection 0072)"},
                                {"code": "G9341", "effect": "MCC; the DRG already has one"},
                                {"code": "N179", "effect": "CC; the DRG already has an MCC"}],
                      "delta": 0.0}},
        "findings": findings, "queries": [query], "actions": actions, "records": records, "checks": checks,
        "signals": signals,
        "reprice": {"scenario": "with_findings", "csn": CSN, "drg_before": "871", "drg_after": "871",
                    "price_before": billed["price"], "price_after": after["price"], "delta": 0.0,
                    "professional_claim_id": "C1-837P-01", "professional_delta": CC_DELTA},
        "pro_pricing": {"C1-PC-01": {"as_billed": ED_BILLED, "recomputed": ED_CRITICAL, "delta": CC_DELTA}},
    }
