"""c2-emergency: Karly Lakin (Patient 360 Z1002941), emergency visit then 30 hours of observation at Lakeshore,
Humana Medicare Advantage, December 2026."""
from __future__ import annotations

from casekit import CASES, Chart, T, cadence, find_turn, money, note_text, parse_turns, span, transcript_doc
from pricing import claim, facility_pricing, grouped, medicare_drg, pfs

CASE_ID = "c2-emergency"
DIR = CASES / CASE_ID
CSN = "9100000002"
HAR = "7300000002"
PAT = "Z1002941"
HOSP = "lakeshore"
CCN = "340053"
PAYER = "ma-humana"
ED_DOC = "prov-okoro-d"
HOSPITALIST = "prov-hsu-v"
# Her last primary care visit in Massachusetts, which Patient 360 already holds (Clarity CSN 200284201): the donepezil
# renewal on her medication list comes from it.
PRIOR_CSN, PRIOR_P360_CSN = "9100000013", "200284201"
DONEPEZIL_ORDER_ID = "910013001"
ARRIVE, OBS_ORDER, DISCH = "2026-12-02T06:40:00", "2026-12-02T10:15:00", "2026-12-03T16:30:00"

NOTES = [
    ("c2-n01", "01-ed-provider-note.txt", "ed", ED_DOC, "2026-12-02T06:58:00", "2026-12-02T11:40:00", "ED provider note"),
    ("c2-n02", "02-observation-hp.txt", "hp", HOSPITALIST, "2026-12-02T10:40:00", "2026-12-02T12:15:00",
     "Observation history and physical"),
    ("c2-n03", "03-nursing-observation.txt", "nursing", "staff-castillo-r", "2026-12-02T22:05:00",
     "2026-12-02T22:19:00", "Nursing note, observation unit"),
    ("c2-n04", "04-observation-discharge.txt", "discharge", HOSPITALIST, "2026-12-03T15:30:00", "2026-12-03T17:05:00",
     "Observation discharge summary"),
]

TRANSCRIPT = """
07:00:12 dr | Good morning, Ms. Lakin, I'm Dr. Okoro, one of the emergency physicians. What brings you in this
  morning?
07:00:20 pt | This cough. Three days now, I think, and last night I ran a fever, 101 and something. I just feel wiped
  out.
07:00:31 dr | And you are?
07:00:33 fm | Melissa, her daughter. It's three days, yes. She called me at five this morning, that's how I knew it was
  bad. She never calls that early.
07:00:41 dr | Thank you for coming in with her. Ms. Lakin, are you bringing anything up when you cough?
07:00:46 pt | Yellow, thick. Sorry.
07:00:49 dr | No need to apologize, that helps me. Any chest pain?
07:00:53 pt | Only sore from all the coughing. Right here along my ribs.
07:00:59 dr | Any trouble breathing?
07:01:02 pt | When I walk out to get the mail I have to stop and catch my breath. I don't usually.
07:01:10 dr | Any confusion, more than usual?
07:01:13 fm | No, she's herself. Her memory hasn't been good since her stroke, that was back in 1992, but she knows me
  and she knew to call.
07:01:24 dr | That's helpful. Ms. Lakin, have you ever had anything like this before?
07:01:28 pt | I don't think so.
07:01:30 fm | Mom, you had pneumonia, when I was in college. About fifteen years ago. She took pills and got better at
  home.
07:01:39 pt | That's right, I did.
07:01:41 dr | What medicines does she take?
07:01:43 fm | Lisinopril, the water pill, hydrochlorothiazide, and simvastatin. I fill her pill box every Sunday. No
  allergies that we know of.
07:01:54 dr | Do you smoke, Ms. Lakin?
07:01:56 pt | Never have.
07:01:58 dr | Any swelling in your legs, any long car rides or surgery recently?
07:02:03 pt | No, nothing like that.
07:02:05 fm | She moved down here from Framingham in May. She's in an apartment ten minutes from me.
07:02:12 dr | Let me listen. Deep breath in and out through your mouth. Again. I hear some crackles at the bottom of the
  right lung. Your oxygen level is a little low at 91 percent, and you have a fever of 38.4.
07:02:35 dr | Can you remember three words for me? Apple, table, penny. I'll ask you again in a few minutes.
07:02:42 pt | Apple, table, penny.
07:02:45 fm | Is it pneumonia again?
07:02:48 dr | It might be. A chest x-ray and some blood work will tell us more, and I'm going to start antibiotics through
  the IV since it could be pneumonia. We'll also give you something for the fever.
07:03:03 pt | Will I have to stay?
07:03:06 dr | Let's see how your oxygen does when you walk. If it drops, I'd rather keep you overnight on oxygen and IV
  antibiotics than send you home.
07:03:16 fm | I'd feel better with that. She's alone at night.
07:03:20 dr | Understood. The nurse will be in to start your IV. I'll come back once the x-ray is read.
07:08:02 dr | Ms. Lakin, what were the three words I asked you to remember?
07:08:06 pt | Apple. I'm sorry, I don't remember the others.
07:08:10 fm | That's about her usual.
07:08:13 dr | Has anyone looked into her memory, a neurologist or a memory clinic?
07:08:17 fm | Yes, a neurologist near Framingham, about two years ago. He said it was vascular dementia from the stroke
  and started her on donepezil, 10 milligrams at bedtime. I left it off the list, sorry. It's in her pill box.
07:08:33 dr | That's fine, thank you. I'll be back soon.
"""


# Round 4: questions the visit recordings raise (findings from the review of 15 December; E1 builds them, E2 drafts the
# queries; these entries copy the live rows field for field).
R4_GL = {"rule_id": "GL-PROVIDER-DOCUMENTATION", "version": "FY2027", "version_id": "ICD10CM-GUIDELINES-FY2027",
         "citation": 'ICD-10-CM Official Guidelines for Coding and Reporting FY2027, Section I.A.19 (p.12), Section I.B.14 (p.15), Section III.B (p.111). https://www.cms.gov/files/document/fy-2027-icd-10-cm-coding-guidelines.pdf'}
R4_QT = {"rule_id": "QUERY-TEMPLATE", "version": "2026", "version_id": "AHIMA-ACDIS-QUERY-2026",
         "citation": 'AHIMA/ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 Update). https://bok.ahima.org/media/zc0bqdjt/2026_acdis-ahima_compliant-query-practice.pdf'}
R4_TIMING = {"kind": "retrospective_postbill", "label": "Retrospective: after the bill; the record disagrees with itself",
             "house_rule": 'House rule: queries go out during the stay or the visit, or after it and before the claim is final. After the final bill a query goes out only under the post-bill exception.'}


def chart() -> Chart:
    c = Chart(CSN)
    ed = cadence(("2026-12-02 06:46", "2026-12-02 08:46", 30), ("2026-12-02 09:30", "2026-12-02 11:30", 60))
    obs = cadence(("2026-12-02 12:00", "2026-12-03 16:00", 240))
    times = sorted(set(ed + obs + [T("2026-12-02 10:40"), T("2026-12-03 10:00")]))
    temp_times = [T(x) for x in ("2026-12-02 06:46", "2026-12-02 09:46", "2026-12-02 10:40", "2026-12-02 12:00",
                                 "2026-12-02 16:00", "2026-12-02 20:00", "2026-12-03 00:00", "2026-12-03 04:00",
                                 "2026-12-03 08:00", "2026-12-03 12:00", "2026-12-03 16:00")]
    c.vitals(
        times,
        sbp=([("2026-12-02 06:46", 148), ("2026-12-02 10:40", 138), ("2026-12-03 16:00", 132)], 4),
        dbp=([("2026-12-02 06:46", 86), ("2026-12-02 10:40", 80), ("2026-12-03 16:00", 78)], 3),
        hr=([("2026-12-02 06:46", 104), ("2026-12-02 10:40", 96), ("2026-12-02 20:00", 88), ("2026-12-03 16:00", 82)], 2),
        rr=([("2026-12-02 06:46", 22), ("2026-12-02 10:40", 20), ("2026-12-03 08:00", 18), ("2026-12-03 16:00", 16)], 1),
        spo2=([("2026-12-02 06:46", 91), ("2026-12-02 07:16", 94), ("2026-12-03 08:00", 94), ("2026-12-03 16:00", 95)], 0.7),
        temp=([("2026-12-02 06:46", 38.4), ("2026-12-02 09:46", 38.0), ("2026-12-02 10:40", 37.9),
               ("2026-12-02 20:00", 37.8), ("2026-12-03 04:00", 37.2), ("2026-12-03 16:00", 37.1)], 0.1),
        temp_times=temp_times, seed=202,
        pins={"2026-12-02 06:46": {"sbp": 148, "dbp": 86, "hr": 104, "rr": 22, "spo2": 91, "temp_c": 38.4},
              "2026-12-02 10:40": {"sbp": 138, "dbp": 80, "hr": 96, "rr": 20, "spo2": 94, "temp_c": 37.9},
              "2026-12-02 20:00": {"temp_c": 37.8},
              "2026-12-03 16:00": {"sbp": 132, "dbp": 78, "hr": 82, "spo2": 95, "temp_c": 37.1}},
    )
    c.fs("2026-12-02 06:46", "o2_device", None, "room air")
    c.fs("2026-12-02 07:10", "o2_device", None, "nasal cannula")
    c.fs("2026-12-02 07:10", "o2_lpm", 2)
    c.fs("2026-12-02 09:30", "spo2", 88, "ambulatory, room air, 40 feet")
    c.fs("2026-12-02 22:00", "spo2", 91, "ambulatory to bathroom, 2 L")
    c.fs("2026-12-03 07:30", "o2_device", None, "room air")
    c.fs("2026-12-03 07:30", "o2_lpm", 0)
    c.fs("2026-12-03 10:00", "spo2", 92, "ambulatory, room air, 200 feet")
    c.fs("2026-12-02 06:46", "pain", 3)
    c.fs("2026-12-02 06:46", "weight_kg", 80.5)
    c.fs("2026-12-02 06:46", "gcs", 15)
    L = c.lb
    for test, v, u, f in [("wbc", 12.8, "10*3/uL", "H"), ("hgb", 13.2, "g/dL", None), ("hct", 39.5, "%", None),
                          ("platelets", 244, "10*3/uL", None)]:
        L("2026-12-02 07:24", test, v, u, f)
    for test, v, u, f in [("sodium", 136, "mmol/L", None), ("potassium", 4.1, "mmol/L", None), ("bun", 18, "mg/dL", None),
                          ("creatinine", 0.94, "mg/dL", None), ("glucose", 118, "mg/dL", "H")]:
        L("2026-12-02 07:31", test, v, u, f)
    L("2026-12-02 07:22", "lactate", 1.4, "mmol/L")
    L("2026-12-02 07:40", "troponin", 6, "ng/L", None, "High-sensitivity troponin I")
    L("2026-12-02 07:44", "bnp", 88, "pg/mL")
    L("2026-12-02 07:15", "blood_culture", None, "{result}", None, "Two sets collected before antibiotics")
    L("2026-12-03 07:20", "blood_culture", None, "{result}", None, "Both sets: no growth at 24 hours")
    M = c.med
    M("2026-12-02 07:20", "acetaminophen", "650", "mg", "PO", "fever")
    M("2026-12-02 08:05", "ceftriaxone", "1", "g", "IV piggyback, 50 mL over 30 minutes: started 08:05, completed "
      "08:35 (first infusion)", "suspected pneumonia")
    M("2026-12-02 08:38", "azithromycin", "500", "mg", "IV, 250 mL over 60 minutes: started 08:38 after the "
      "ceftriaxone, completed 09:40 (sequential infusion)", "suspected pneumonia")
    M("2026-12-02 20:10", "acetaminophen", "650", "mg", "PO", "temperature and body aches")
    M("2026-12-02 21:00", "guaifenesin", "600", "mg", "PO", "cough")
    M("2026-12-02 21:00", "simvastatin", "10", "mg", "PO", "hyperlipidemia")
    M("2026-12-03 08:00", "ceftriaxone", "1", "g", "IV piggyback, 50 mL over 30 minutes: started 08:00, completed "
      "08:30", "suspected pneumonia")
    M("2026-12-03 09:00", "lisinopril", "10", "mg", "PO", "hypertension")
    M("2026-12-03 09:00", "hydrochlorothiazide", "25", "mg", "PO", "hypertension")
    M("2026-12-03 09:00", "azithromycin", "250", "mg", "PO", "suspected pneumonia")
    O = c.order
    O("2026-12-02 07:05", "lab", "CBC, BMP, lactate, high-sensitivity troponin, BNP, blood cultures x2")
    O("2026-12-02 07:05", "imaging", "XR chest 2 views")
    O("2026-12-02 07:05", "medication", "Acetaminophen 650 mg PO once")
    O("2026-12-02 07:52", "imaging_result",
      "XR chest 2 views: patchy opacity at the right lung base, which may represent early pneumonia or atelectasis. "
      "No effusion. Heart size normal. Read by Ellen Marsh, MD")
    O("2026-12-02 07:55", "medication", "Ceftriaxone 1 g IV; azithromycin 500 mg IV")
    O("2026-12-02 09:30", "nursing", "Ambulatory pulse oximetry on room air")
    O("2026-12-02 09:52", "request", "Observation placement request to hospitalist intake")
    O("2026-12-02 10:15", "observation", "Place in outpatient observation, attending Victor Hsu, MD")
    O("2026-12-02 10:50", "medication", "Ceftriaxone 1 g IV every 24 hours; azithromycin 250 mg PO daily from 12/03")
    O("2026-12-02 10:50", "nursing", "Vital signs every 4 hours; wean oxygen to SpO2 92% or higher")
    O("2026-12-03 15:30", "discharge", "Discharge home")
    return c


OBS_TRANSCRIPT = """
10:41:05 dr | Hello, Ms. Lakin. I'm Dr. Hsu, one of the hospital doctors. The emergency doctor asked me to look after you
  while you're here. And you must be her daughter?
10:41:14 fm | Melissa. Nice to meet you.
10:41:16 dr | How are you feeling now that you've had the antibiotics and some oxygen?
10:41:20 pt | A little better. Not so out of breath sitting here.
10:41:24 dr | Good. Tell me how this started.
10:41:27 pt | The cough. Three days ago? Then the fever.
10:41:31 fm | Three days ago, yes. Yellow phlegm, and 101.4 last night. She gets winded walking to the mailbox, which isn't
  like her.
10:41:39 dr | Any chest pain, Ms. Lakin?
10:41:41 pt | Just sore from coughing.
10:41:44 dr | Coughing up any blood? Any swelling in your legs?
10:41:47 pt | No and no.
10:41:49 dr | Melissa, the emergency doctor noted her memory. How is she day to day?
10:41:54 fm | Her memory has been poor since her stroke in 1992, short-term mostly. She does well with a routine. I fill her
  pill box every Sunday and check on her every day. She moved down from Framingham in May to be near me.
10:42:09 dr | That helps a lot. Being sick and in a strange place can make memory and confusion worse for a few days, so the
  nurses will keep the lights on in the daytime, help her up, and avoid medicines that make her drowsy.
10:42:22 fm | Thank you. She did get mixed up once at my house when she had the flu.
10:42:27 dr | Has she ever smoked?
10:42:29 pt | Never.
10:42:31 dr | Any other medical problems besides blood pressure, cholesterol and the stroke?
10:42:36 fm | Breast cancer in 2004, she had surgery and she's been fine since. And they found some small spots on her lungs
  on a CT a few years ago. Her doctors in Massachusetts were watching them.
10:42:48 dr | Okay. Let me listen to your lungs. Deep breath in and out. Again. There are still some crackles at the bottom
  on the right.
10:43:20 dr | Here's where things stand. The chest x-ray shows a patchy area at the bottom of the right lung. It could be an
  early pneumonia, or part of the lung not opening fully. With the fever, cough and her white count, I'm treating it as
  pneumonia for now. She needs oxygen when she walks, so she's staying with us for IV antibiotics and oxygen.
10:43:44 fm | How long?
10:43:46 dr | I expect a day, maybe a day and a half. Once she can walk without oxygen and her fever is down, she can go home
  on antibiotic pills.
10:43:56 pt | I'd like to sleep in my own bed.
10:43:59 dr | We'll aim for that. One more question I ask everyone. If your heart stopped or you stopped breathing, would
  you want us to do CPR and use a breathing machine?
10:44:10 pt | Yes. Do everything.
10:44:12 fm | We've talked about it. She wants everything done.
10:44:15 dr | Then you're a full code. Melissa, I'll go over the medicines with you before she goes home, since you do the
  pill box.
10:44:23 fm | Please. Thank you, doctor.
"""


def obs_transcript() -> dict:
    return transcript_doc(
        "c2-t02", CSN, "Observation admission, bedside",
        [{"id": "dr", "role": "physician", "name": "Victor Hsu, MD", "prov_id": HOSPITALIST},
         {"id": "pt", "role": "patient", "name": "Karly Lakin"},
         {"id": "fm", "role": "family", "name": "Melissa Brandt (daughter)"}],
        parse_turns(OBS_TRANSCRIPT, "2026-12-02"), setting="observation",
        consent="Verbal consent to ambient recording from patient and daughter, 12/02/2026 10:40")


def transcript() -> dict:
    turns = parse_turns(TRANSCRIPT, "2026-12-02")
    return transcript_doc(
        "c2-t01", CSN, "Emergency department evaluation",
        [{"id": "dr", "role": "physician", "name": "Danielle Okoro, MD", "prov_id": ED_DOC},
         {"id": "pt", "role": "patient", "name": "Karly Lakin"},
         {"id": "fm", "role": "family", "name": "Melissa Brandt (daughter)"}],
        turns, setting="emergency", consent="Verbal consent to ambient recording, 12/02/2026 06:59")


def notes() -> list[dict]:
    return [{"note_id": nid, "csn": CSN, "author_id": a, "kind": k, "service_from": f, "signed_ts": s,
             "status": "signed", "title": t, "path": f"notes/{file}"} for nid, file, k, a, f, s, t in NOTES]


def q(nid: str, quote: str, kind: str = "provider_statement", assertion: str = "present") -> dict:
    file = next(n[1] for n in NOTES if n[0] == nid)
    return {"ref": f"note:{nid}", "kind": kind, "note_id": nid, "quote": quote, "assertion": assertion,
            **span(note_text(DIR, file), quote, nid)}


GL = "ICD10CM-GUIDELINES-FY2027"


def rv(rule_id, citation, version="FY2027", version_id=GL):
    return {"rule_id": rule_id, "version": version, "version_id": version_id, "citation": citation}


# The facility's E/M carries modifier 25 beside the infusion codes 96365 and 96367 (NCCI Policy Manual, Chapter XI.B.8).
FAC_MODIFIERS = {"99284": ["25"]}
D1, D2 = "2026-12-02", "2026-12-03"
FAC_LINES = [
    # rev, hcpcs, units, charge, service date. G0378 carries all 30 hours on the day observation began (10:15 on
    # 12/02 to 16:30 on 12/03 is 30 h 15 min, rounded to 30; Claims Processing Manual ch. 4, 290.2.2).
    ("0450", "99284", 1, 2450.00, D1), ("0762", "G0378", 30, 4200.00, D1), ("0300", "85025", 1, 96.00, D1),
    ("0300", "80048", 1, 155.00, D1), ("0300", "83605", 1, 120.00, D1), ("0300", "84484", 1, 210.00, D1),
    ("0300", "83880", 1, 260.00, D1), ("0306", "87040", 2, 380.00, D1), ("0324", "71046", 1, 480.00, D1),
    ("0636", "J0696", 4, 56.00, D1), ("0636", "J0696", 4, 56.00, D2), ("0636", "J0456", 1, 78.00, D1),
    ("0260", "96365", 1, 410.00, D1), ("0260", "96367", 1, 190.00, D1), ("0250", None, 3, 36.00, D1),
    ("0270", None, 1, 85.00, D1),
]


def build() -> dict:
    ch, tr, obs_tr = chart(), transcript(), obs_transcript()
    prior = Chart(PRIOR_CSN)
    prior.order("2026-04-08 10:25", "medication", "Donepezil 10 mg tablet, take 1 tablet by mouth at bedtime. "
                "Dispense 90, 3 refills. Outpatient prescription, renewal.")
    prior_rows = prior.rows()
    prior_rows["orders"][0].update({
        "order_id": DONEPEZIL_ORDER_ID,
        "clarity": {"table": "ORDER_MED", "ORDER_MED_ID": DONEPEZIL_ORDER_ID, "PAT_ENC_CSN_ID": PRIOR_P360_CSN,
                    "DESCRIPTION": "DONEPEZIL HYDROCHLORIDE 10 MG ORAL TABLET", "ORDERING_DATE": "2026-04-08",
                    "START_DATE": "2026-04-08", "END_DATE": None, "AUTHRZING_PROV_ID": "1001235",
                    "ORDER_STATUS_C": 2, "REFILLS": 3,
                    "note": "Renewed by her primary care physician (Houston Schiller, Contoso Central Hospital); "
                            "started by an outside neurologist in 2024."}})
    total = money(sum(l[3] for l in FAC_LINES))
    billed_dx = [("J189", None), ("R0902", None), ("I10", None), ("E785", None), ("I69311", None), ("Z853", None)]
    expected_dx = [("R0902", None), ("R509", None), ("R051", None), ("R918", None), ("I10", None), ("E785", None),
                   ("I69311", None), ("Z853", None)]
    ed_bill = pfs("99285", "2026")
    ed_right = pfs("99284", "2026")
    delta_pro = money(ed_right["amount"] - ed_bill["amount"])
    # The hospital's claim: comprehensive observation APC 8011 pays it, before and after the diagnosis correction.
    obs = facility_pricing(
        "C2-837I-01", PAYER, HOSP, CCN, "2026-12-02", "99284", "8011", [(r, h, u) for r, h, u, *_ in FAC_LINES],
        "observation",
        {"version_id": "opps-cy2026",
         "citation": "CY2026 OPPS final rule (CMS-1834-FC), comprehensive observation services (C-APC 8011); January "
                     "2026 Addenda A and B; the rule's Addendum R",
         "decides": "A claim with 8 or more units of G0378, an emergency visit on the same day or the day before, and "
                    "no status T procedure is paid once through C-APC 8011; every other line is packaged."})
    # The inpatient contrast under the registry's clocks: repriced today (correction notice weights and rates), the
    # final rule's weights pinned with today's rates, and reproduced as of 5 October 2026, before the correction
    # notice was deployed here on 9 October.
    what_if = medicare_drg("195", CCN, weights="CMS-1849-CN", rates="ipps-fy2027-cn")
    what_if_fr = medicare_drg("195", CCN, weights="CMS-1849-FR", rates="ipps-fy2027-cn")
    what_if_oct5 = medicare_drg("195", CCN, weights="CMS-1849-FR", rates="ipps-fy2027-fr")

    def priced(label: str, scenario: str, p: dict) -> dict:
        return {"scenario": scenario, "label": label, "price": p["price"], "weight": p["weight"],
                "base": p["base_rate"]["amount"], "wage_index": p["base_rate"]["wage_index"], "versions": p["versions"]}
    inpatient_dx = [("J189", "Y"), ("R0902", "Y"), ("I10", "Y"), ("E785", "Y"), ("I69311", None), ("Z853", None)]
    grouper = grouped({"c2_if_inpatient": (claim(age=73, sex="F", discharge_date="2026-12-03", los=1,
                                                 dx=inpatient_dx), "195")})
    case = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "title": "Emergency visit and 30 hours of observation for suspected pneumonia",
        "patients": [{"pat_id": PAT, "mrn": "34516427", "name": "Karly Lakin", "sex": "F",
                      "birth_date": "1953-09-07", "zip": "28207", "payer_id": PAYER,
                      "note": "Patient 360 Z1002941. Moved from Framingham, MA to Charlotte in 05/2026 to be near her "
                              "daughter; earlier care at Contoso hospitals in Massachusetts."}],
        "encounters": [{
            "csn": CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "observation", "template": "emergency",
            "service_line": "Emergency Medicine", "admit_ts": ARRIVE, "discharge_ts": DISCH, "attending_id": HOSPITALIST,
            "payer_id": PAYER, "hsp_account_id": HAR, "mother_csn": None, "episode_id": None, "chart_level": True,
            "case_id": CASE_ID, "status": "paid",
            "adt": [{"ts": ARRIVE, "event": "arrival", "unit": "Emergency Department", "patient_class": "emergency"},
                    {"ts": OBS_ORDER, "event": "observation_order", "unit": "Emergency Department",
                     "patient_class": "observation"},
                    {"ts": "2026-12-02T11:20:00", "event": "transfer", "unit": "Observation Unit",
                     "patient_class": "observation"},
                    {"ts": DISCH, "event": "discharge", "unit": "Observation Unit", "patient_class": "observation",
                     "disposition": "01 home or self-care"}],
            "observation": {"start_ts": OBS_ORDER, "end_ts": DISCH, "hours": 30.25, "billed_units": 30,
                            "midnights": 1}}, {
            "csn": PRIOR_CSN, "pat_id": PAT, "hospital_id": "contoso-central-hospital", "setting": "clinic",
            "template": "generic", "service_line": "Primary Care", "admit_ts": "2026-04-08T10:00:00",
            "discharge_ts": "2026-04-08T10:40:00", "attending_id": None, "payer_id": PAYER, "hsp_account_id": None,
            "mother_csn": None, "episode_id": None, "chart_level": True, "case_id": CASE_ID, "status": "paid",
            "p360_csn": PRIOR_P360_CSN,
            "note": "Outside record (Care Everywhere): her last primary care visit at Contoso Central Hospital, "
                    "Worcester, 04/08/2026 (Clarity CSN 200284201), where her home medicines were renewed."}],
        "hsp_accounts": [{"hsp_account_id": HAR, "pat_id": PAT, "hospital_id": HOSP, "payer_id": PAYER,
                          "account_class": "outpatient", "admit_date": "2026-12-02", "discharge_date": "2026-12-03",
                          "total_charges": total}],
        "account_dx": [{"hsp_account_id": HAR, "line": i, "code": c, "poa": p, "version_id": "icd10cm-fy2027",
                        "source": "final"} for i, (c, p) in enumerate(billed_dx, 1)],
        "account_px": [],
        "account_drg": [],
        "account_lines": [{"hsp_account_id": HAR, "line": i, "revenue_code": r, "hcpcs": h,
                           "modifiers": FAC_MODIFIERS.get(h or "", []), "units": u, "charge": amt,
                           "service_date": d}
                          for i, (r, h, u, amt, d) in enumerate(FAC_LINES, 1)],
        "pro_charges": [
            {"charge_id": "C2-PC-01", "csn": CSN, "prov_id": ED_DOC, "dos": "2026-12-02", "code": "99285",
             "modifiers": [], "units": 1, "dx": ["R0902", "R509", "R051", "I69311"], "billed_amount": 1180.00,
             "status": "paid"},
            {"charge_id": "C2-PC-02", "csn": CSN, "prov_id": HOSPITALIST, "dos": "2026-12-02", "code": "99222",
             "modifiers": [], "units": 1, "dx": ["R0902", "R509", "R051", "I69311"], "billed_amount": 410.00,
             "status": "paid"},
            {"charge_id": "C2-PC-03", "csn": CSN, "prov_id": HOSPITALIST, "dos": "2026-12-03", "code": "99238",
             "modifiers": [], "units": 1, "dx": ["R0902", "R051", "I69311"], "billed_amount": 240.00, "status": "paid"},
        ],
        "claims": [
            {"claim_id": "C2-837I-01", "kind": "837I", "hsp_account_id": HAR, "charge_ids": None, "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": total, "submitted_ts": "2026-12-07T19:00:00",
             "status": "paid", "type_of_bill": "0131", "payer_claim_number": "HUM26341887120",
             "statement_from": "2026-12-02", "statement_to": "2026-12-03"},
            {"claim_id": "C2-837P-01", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C2-PC-01"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 1180.00,
             "submitted_ts": "2026-12-05T19:00:00", "status": "paid", "payer_claim_number": "HUM26339904415"},
            {"claim_id": "C2-837P-02", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C2-PC-02", "C2-PC-03"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 650.00,
             "submitted_ts": "2026-12-05T19:00:00", "status": "paid", "payer_claim_number": "HUM26339904416"},
        ],
        "remits": [
            {"claim_id": "C2-837P-01", "ts": "2026-12-10T06:00:00", "paid": ed_bill["amount"],
             "payer_claim_number": "HUM26339904415",
             "carc": [{"group": "CO", "code": "45", "amount": money(1180.00 - ed_bill["amount"])}], "rarc": [],
             "denial_category": None, "payer_drg": None,
             "note": "Allowed and paid at the Medicare physician fee schedule, NC locality, CY2026 (Simulated)."},
        ],
        "cdi_queries": [],
        **{k: v + prior_rows[k] for k, v in ch.rows().items()},
        "notes": notes(),
        "transcripts": [{"transcript_id": t["transcript_id"], "csn": CSN, "ts_start": t["start"], "ts_end": t["end"],
                         "path": f"transcripts/{t['transcript_id']}.json", "source": "ambient_synthetic",
                         "attribution": None} for t in (tr, obs_tr)],
        "problem_list": [
            # Her Patient 360 problem list (Clarity PROBLEM_LIST), unchanged
            {"pat_id": PAT, "code": c, "noted_ts": f"{d}T00:00:00", "resolved_ts": None, "status": "active"}
            for c, d in [("I10", "1971-11-01"), ("E669", "1981-12-28"), ("O039", "1990-10-01"),
                         ("I639", "1992-06-15"), ("R269", "1992-07-01"), ("R200", "1992-07-01"),
                         ("R4189", "1992-07-01"), ("I619", "1992-07-02"), ("C50919", "2004-08-25"),
                         ("J329", "2006-12-15"), ("E785", "2016-07-11"), ("R918", "2021-02-26")]],
        "ob_episode": [], "ob_delivery": [], "birth_certificate": [],
    }

    ev_setting = [q("c2-n01", "Suspected community-acquired pneumonia"),
                  q("c2-n04", "Suspected community-acquired pneumonia, right base, improving"),
                  q("c2-n02", "Hypoxemia with exertion, fever and cough from suspected community-acquired pneumonia"),
                  q("c2-n04", "Hypoxemia with exertion, resolved"),
                  {"ref": "orders:imaging_result@2026-12-02T07:52:00", "kind": "indicator",
                   "value": "patchy opacity at the right lung base, which may represent early pneumonia or atelectasis",
                   "label": "Chest x-ray"},
                  find_turn(tr, "It might be.")]
    ev_level = [q("c2-n01", "Differential includes community-acquired pneumonia and viral bronchitis."),
                q("c2-n01", "Chest x-ray per the radiology report"),
                q("c2-n01", "Request for observation placed through the hospitalist intake line at 09:52."),
                q("c2-n01", "Ceftriaxone 1 g IV and azithromycin 500 mg IV for suspected community-acquired\npneumonia")]
    mdm = {"problems": {"level": "moderate or high",
                        "basis": "Moderate as one acute illness with systemic symptoms (fever, cough); high if the "
                                 "exertional hypoxemia to 88%, with oxygen started, is judged an illness that threatens "
                                 "bodily function in the near term without treatment."},
           "data": {"level": "moderate", "basis": "Category 1 met with 7 unique tests ordered and reviewed (CBC, "
                                                  "BMP, lactate, troponin, BNP, blood cultures, chest x-ray) and her "
                                                  "daughter as an independent historian. No independent "
                                                  "interpretation documented (the x-ray is cited from the radiology "
                                                  "report) and no discussion of management with another physician "
                                                  "documented."},
           "risk": {"level": "high", "basis": "Decision regarding hospitalization (observation); IV antibiotics."},
           "result": "moderate or high",
           "rule": "Two of the three elements must meet or exceed a level. Risk is high and data moderate, so the "
                   "problem's level decides between 99285 and 99284."}
    findings = [
        {"finding_id": "c2-f01", "csn": CSN, "hsp_account_id": HAR, "module": "outpatient",
         "type": "invalid_for_setting", "record": "facility_claim", "code_from": "J189", "code_to": "R0902",
         "poa_from": None, "poa_to": None,
         "summary": "The physicians wrote \"suspected community-acquired pneumonia\" at every step. Emergency and "
                    "observation claims don't code an uncertain diagnosis, so J18.9 comes off the claim and its signs "
                    "are coded instead, R09.02 first, then fever, acute cough and the abnormal chest x-ray.",
         "evidence": ev_setting,
         "rule": {"rule_id": "GL-UNCERTAIN-OUTPATIENT", "citation": "ICD-10-CM Official Guidelines FY2027, Sections "
                  "IV.H, IV.A.2 and IV.G", "decides": "Code the condition to the highest degree of certainty; the "
                                                    "medical condition that prompted observation is listed first."},
         "rule_versions": [rv("GL-UNCERTAIN-OUTPATIENT", "Section IV.H"),
                           rv("GL-OUTPATIENT-FIRST-LISTED", "Sections IV.A.2, IV.G")],
         "change": {"remove": ["J189"], "add": ["R509", "R051", "R918"], "first_listed": "R0902"},
         "confidence": "high", "direction": "down", "dollars_delta": 0.0,
         "dollars_note": f"The hospital's claim prices at ${obs['amount']:,.2f} from APC 8011; the comprehensive "
                         "observation APC doesn't depend on the diagnosis, so the payment doesn't change; the claim "
                         "still has to be corrected.",
         "quality": None, "status": "open", "action_ids": ["c2-a01"]},
        {"finding_id": "c2-f02", "csn": CSN, "hsp_account_id": None, "module": "emergency", "type": "level_review",
         "record": "pro_claim", "code_from": "99285", "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "The emergency physician billed level 5 (99285). The decision for observation is a decision about "
                    "hospitalization, so risk is high, and the data are moderate. The level turns on the problem. As "
                    "an acute illness with systemic symptoms it is moderate, which gives 99284; if her exertional "
                    "hypoxemia to 88%, with oxygen started, is judged a threat to bodily function, it is high and 99285 "
                    "stands. A coder reviews it before anything changes.",
         "evidence": ev_level, "mdm": mdm,
         "rule": {"rule_id": "EM-MDM-ED", "citation": "CPT 2026 Evaluation and Management Services Guidelines, "
                  "emergency department services and the table of medical decision making (AMA); CMS adopts the "
                  "same levels", "decides": "The level follows medical decision making when two of three elements "
                                            "meet it."},
         "rule_versions": [{"rule_id": "EM-MDM-ED", "version": "CPT2026", "version_id": "CPT-2026",
                            "citation": "CPT 2026 E/M guidelines, emergency department services"}],
         "confidence": "low", "direction": "neutral", "dollars_delta": None, "critical": False,
         "detail": {"review": {"if_high": "99285", "if_moderate": "99284"}},
         "dollars_note": "No dollars are claimed while the level is under review. The fee schedule amounts for both "
                         "levels (Medicare physician fee schedule, NC locality, CY2026, as the reference for the "
                         "Medicare Advantage contract) are in pro_pricing.",
         "quality": None, "status": "open", "action_ids": ["c2-a02"]},
    ]
    t_ask = find_turn(tr, "Has anyone looked into her memory, a neurologist or a memory clinic?")
    t_said = find_turn(tr, "Yes, a neurologist near Framingham, about two years ago. He said it was vascular dementia from "
                           "the stroke and started her on donepezil, 10 milligrams at bedtime. I left it off the list, "
                           "sorry. It's in her pill box.")
    t_ask.update({"speaker": "Danielle Okoro, MD", "relation": None, "says": "question", "indicator": True,
                  "label": "Danielle Okoro, MD"})
    t_said.update({"speaker": "Melissa Brandt (daughter)", "relation": "daughter", "says": "statement",
                   "indicator": True, "label": "Melissa Brandt (daughter)"})
    donepezil = {"ref": "orders:medication@2026-04-08T10:25:00", "kind": "indicator",
                 "value": "Donepezil 10 mg tablet, take 1 tablet by mouth at bedtime. Dispense 90, 3 refills. "
                          "Outpatient prescription, renewal.", "order_id": DONEPEZIL_ORDER_ID, "order_csn": PRIOR_CSN,
                 "ts": "2026-04-08T10:25:00", "label": "Donepezil prescription"}
    findings.append({
        "finding_id": "c2-f03", "csn": CSN, "hsp_account_id": HAR, "module": "outpatient",
        "type": "missing_documentation", "record": "facility_claim", "code_from": None, "code_to": None,
        "poa_from": None, "poa_to": None, "topic": "transcript",
        "summary": "In the recorded ED visit on 2 December, her daughter says a neurologist diagnosed vascular dementia "
                   "from the stroke about two years ago and started donepezil, and a donepezil prescription from April "
                   "is on her medication list. The signed notes record a memory deficit only, with no dementia "
                   "diagnosis. Codes come only from the signed notes, so a question goes to Dr. Okoro.",
        "evidence": [t_ask, t_said,
                     q("c2-n01", "Ischemic stroke in 1992 with a residual memory deficit.", assertion="absent"),
                     q("c2-n02", "Memory deficit after her 1992 ischemic stroke.", assertion="absent"),
                     q("c2-n04", "Memory deficit after ischemic stroke in 1992", assertion="absent"),
                     q("c2-n01", "Lisinopril 10 mg daily. Hydrochlorothiazide 25 mg daily. Simvastatin 10 mg daily. "
                                 "Acetaminophen as needed."),
                     donepezil],
        "note_says": "A memory deficit only; no dementia diagnosis", "notes_searched": ["c2-n01", "c2-n02", "c2-n04"],
        "query": {"condition": "cognitive status", "kind": "transcript", "concept": "dementia", "topic": "dementia",
                  "said": "vascular dementia, diagnosed by a neurologist, on donepezil",
                  "said_quote": "He said it was vascular dementia from the stroke and started her on donepezil, 10 "
                                "milligrams at bedtime.",
                  "note_state": "silent", "note_says": "A memory deficit only; no dementia diagnosis",
                  "notes_searched": ["c2-n01", "c2-n02", "c2-n04"], "coded": ["I69311"],
                  "codes": {"add": ["F0150"], "remove": []},
                  "to": {"prov_id": "prov-okoro-d", "name": "Danielle Okoro, MD", "credential": "MD",
                         "why": "heard it in the recorded visit and signed the note"},
                  "recording": {"transcript_id": "c2-t01", "turns": [36, 37]}, "who": "her daughter",
                  "said_words": "a neurologist diagnosed vascular dementia from the stroke about two years ago and "
                                "started donepezil"},
        "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": R4_GL["citation"],
                 "decides": "Code a diagnosis only from the provider's documentation"},
        "rule_versions": [R4_GL, R4_QT,
                          {"rule_id": "HCC-V28", "version": "PY2027", "version_id": "hcc-v28-py2027",
                           "citation": "CMS-HCC model V28, payment year 2027 initial mappings and relative factors."}],
        "hcc": {"code": "F0150", "hcc": "127", "label": "Dementia, Mild or Unspecified", "version_id": "hcc-v28-py2027",
                "payment_year": 2027, "factor": 0.341},
        "critical": True, "critical_reasons": ["missed_hcc"],
        "if_answered": {"add": [{"code": "F0150", "poa": None}], "remove": [],
                        "note": "For planning only; the query itself carries no codes."},
        "confidence": "medium", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
        "action_ids": ["c2-a03"]})
    dementia_query = {
        "query_id": "c2-q01", "csn": CSN, "hsp_account_id": HAR, "prov_id": "prov-okoro-d",
        "condition": "dementia", "format": "multiple_choice", "new_diagnosis": True, "poa": False,
        "title": "CDI provider query - cognitive status",
        "question": "The findings below are in Ms. Lakin's record from 12/02 to 12/03/2026. Based on your clinical "
                    "judgment, can you clarify the diagnosis these findings represent, if any? Please document your "
                    "answer in a dated addendum to the signed note.",
        "options": ["Vascular dementia", "Memory deficit without dementia", "Other (please specify)",
                    "Clinically undetermined"],
        "indicators": [
            {"text": "Order 04/08/2026: Donepezil 10 mg tablet, take 1 tablet by mouth at bedtime. Dispense 90, 3 "
                     "refills. Outpatient prescription, renewal.", "source": "Orders, 04/08/2026",
             "ref": "orders:medication@2026-04-08T10:25:00"},
            {"text": "Family member at 07:08 in the ED recording: \"Yes, a neurologist near Framingham, about two "
                     "years ago. He said it was vascular dementia from the stroke and started her on donepezil, 10 "
                     "milligrams at bedtime. I left it off the list, sorry. It's in her pill box.\"",
             "source": "Recording: Emergency department evaluation, 12/02/2026 07:08", "ref": t_said["ref"]},
            {"text": "Emergency department note 12/02: \"Ischemic stroke in 1992 with a residual memory deficit.\"",
             "source": "Emergency department note, Danielle Okoro, MD, signed 12/02/2026 11:40", "ref": "note:c2-n01"},
            {"text": "Emergency department note 12/02: \"Lisinopril 10 mg daily. Hydrochlorothiazide 25 mg daily. "
                     "Simvastatin 10 mg daily. Acetaminophen as needed.\"",
             "source": "Emergency department note, Danielle Okoro, MD, signed 12/02/2026 11:40", "ref": "note:c2-n01"},
            {"text": "H&P 12/02: \"Memory deficit after her 1992 ischemic stroke.\"",
             "source": "H&P, Victor Hsu, MD, signed 12/02/2026 12:15", "ref": "note:c2-n02"},
            {"text": "Discharge summary 12/03: \"Memory deficit after ischemic stroke in 1992\"",
             "source": "Discharge summary, Victor Hsu, MD, signed 12/03/2026 17:05", "ref": "note:c2-n04"},
        ],
        "to": {"prov_id": "prov-okoro-d", "name": "Danielle Okoro, MD"},
        "post_bill": {"reason": "record_conflict", "note_signer": "prov-okoro-d", "earlier_queries": 0,
                      "correction": "either_way"},
        "timing": R4_TIMING, "campaign": False,
        "sent_ts": None, "drafted_ts": "2026-12-15T07:30:00", "final_ts": "2026-12-07T19:00:00", "status": "drafted",
        "answer": None, "awaiting_answer": True, "expected_answer_truth": "Vascular dementia",
        "if_answered": {"Vascular dementia": {"adds": ["F0150"]}},
    }
    actions = [
        {"action_id": "c2-a01", "kind": "replacement_claim", "tier": "approve", "state": "drafted",
         "target_system": "clearinghouse:837I",
         "summary": "Send a replacement facility claim (type of bill 0137) with J18.9 removed and the signs coded.",
         "finding_ids": ["c2-f01"], "depends_on": ["c2-a03"],
         "payload": {"original_claim_id": "C2-837I-01", "frequency": "7", "type_of_bill": "0137",
                     "payer_claim_number": "HUM26341887120",
                     "dx": [c for c, _ in expected_dx], "lines_changed": [], "expected_payment_change": 0.0},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c2-a02", "kind": "coding_change", "tier": "approve", "state": "drafted",
         "target_system": "epic:coding", "dollars": None,
         "summary": "Have a coder review Dr. Okoro's ED visit level on the professional claim: 99285 stands if the "
                    "decision making was high, 99284 if it was moderate.",
         "finding_ids": ["c2-f02"],
         "payload": {"review": "visit_level", "charge_id": "C2-PC-01", "claim_id": "C2-837P-01", "billed": "99285",
                     "if_high": "99285", "if_moderate": "99284", "workqueue": "Professional coding review"},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged", "done"],
         "events": [{"ts": "2026-12-14T09:00:00", "state": "drafted", "detail": {}}]},
        {"action_id": "c2-a03", "kind": "cdi_query", "tier": "escalate", "state": "drafted",
         "target_system": "epic:inbasket", "approver_role": "Risk adjustment coding compliance lead",
         "tier_reason": "A query after the bill that can add a risk-adjusting diagnosis goes to the risk adjustment "
                        "coding compliance lead before it is sent.",
         "summary": "Ask Dr. Okoro about cognitive status.", "finding_ids": ["c2-f03"],
         "payload": {"query_id": "c2-q01", "deliver_before": "an addendum to the signed note", "timing": R4_TIMING,
                     "compliance": {"rule_id": "QUERY-TEMPLATE", "version": "2026.1"}},
         "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
         "events": [{"ts": "2026-12-15T07:30:00", "state": "drafted", "detail": {}}]},
    ]
    records = [
        {"record": "facility_claim", "label": "Facility claim (837I, type of bill 0131)", "status": "differ",
         "items": [{"field": "first-listed dx", "value_record": "J189", "value_evidence": "R0902", "finding_id": "c2-f01"},
                   {"field": "dx", "value_record": "absent", "value_evidence": "R509, R051, R918",
                    "finding_id": "c2-f01"}]},
        {"record": "pro_claim", "label": "Emergency physician claim", "status": "review",
         "items": [{"field": "level", "value_record": "99285",
                    "value_evidence": "99285 if the decision making was high, 99284 if moderate",
                    "finding_id": "c2-f02"},
                   {"field": "dx", "value_record": "R0902, R509, R051, I69311",
                    "value_evidence": "R0902, R509, R051, I69311", "finding_id": None}]},
        {"record": "pro_claim", "label": "Hospitalist observation claims", "status": "agree",
         "items": [{"field": "codes", "value_record": "99222, 99238", "value_evidence": "99222, 99238",
                    "finding_id": None}]},
    ]
    checks = [
        {"check_id": "c2-k01", "module": "status", "kind": "two_midnight", "result": "observation_correct",
         "summary": "At the 10:15 decision the hospitalist expected less than two midnights of care, and she went home "
                    "after one, so observation was the right status.",
         "rule_versions": [{"rule_id": "STATUS-TWO-MIDNIGHT", "version": "2024", "version_id": "CMS-4201-F",
                            "citation": "42 CFR 412.3(d)(1), applied to Medicare Advantage by 42 CFR 422.101(b)(2) "
                                        "(CMS-4201-F, effective 1 January 2024)"}],
         "detail": {"decision_ts": OBS_ORDER, "expected": "less than two midnights",
                    "documented": q("c2-n02", "I expect she will need less than two midnights of hospital care"),
                    "actual_midnights": 1, "hours": 30.25}},
        {"check_id": "c2-k02", "module": "profee", "kind": "em_level", "result": "supported",
         "summary": "The hospitalist's 99222 and 99238 match the documentation.",
         "detail": {"99222": "moderate decision making on the observation day", "99238": "discharge day, 30 minutes or "
                                                                                          "less"}},
        {"check_id": "c2-k03", "module": "outpatient", "kind": "facility_lines", "result": "supported",
         "summary": "The facility's 99284 carries modifier 25 beside the infusion codes, and the MAR records each "
                    "infusion's start, stop and order, ceftriaxone 08:05 to 08:35 first (96365), then azithromycin "
                    "08:38 to 09:40 (96367).",
         "detail": {"lines": {"99284": ["25"], "96365": "ceftriaxone, 30 minutes", "96367": "azithromycin, 62 minutes, "
                                                                                          "after the ceftriaxone"},
                    "citation": "NCCI Policy Manual for Medicare Services, Chapter XI, Section B.8: an E/M service "
                                "reported with drug administration needs modifier 25 when it is significant and "
                                "separately identifiable",
                    "mar": ["mar:ceftriaxone@2026-12-02T08:05:00", "mar:azithromycin@2026-12-02T08:38:00"]}},
    ]
    setting_contrast = {
        "words": "Suspected community-acquired pneumonia",
        "as_coded_here": {"setting": "observation",
                          "rule_versions": [rv("GL-UNCERTAIN-OUTPATIENT", "Section IV.H")],
                          "codes": [c for c, _ in expected_dx],
                          "payment": f"Comprehensive observation APC 8011, ${obs['amount']:,.2f} under the CY2026 "
                                     f"OPPS; the diagnosis doesn't change it.",
                          "apc": "8011", "price": obs["amount"], "versions": obs["versions"]},
        "if_inpatient": {"setting": "inpatient",
                         "rule_versions": [rv("GL-UNCERTAIN-INPATIENT", "Sections II.H and III.C")],
                         "codes": [c for c, _ in inpatient_dx], "poa": {c: p for c, p in inpatient_dx},
                         "drg": "195", "title": what_if["title"], "weight": what_if["weight"],
                         "price": what_if["price"], "version_id": what_if["version_id"],
                         "versions": what_if["versions"], "base_rate": what_if["base_rate"],
                         "prices": [
                             priced("Repriced under the versions in force today, the correction notice weights "
                                    "(CMS-1849-CN) and rates (ipps-fy2027-cn, wage index 0.9765)", "reprice", what_if),
                             priced("The final rule's weights (CMS-1849-FR) with today's rates (ipps-fy2027-cn)",
                                    "version:CMS-1849-FR", what_if_fr),
                             priced("Reproduced as of 5 October 2026, before the correction notice was deployed on "
                                    "9 October, with the final rule weights (CMS-1849-FR) and rates "
                                    "(ipps-fy2027-fr, wage index 0.9761)", "as_of:2026-10-05", what_if_oct5)],
                         "provisional": not grouper["confirmed"],
                         "payer_method": what_if["method"],
                         "note": "Coded as if it existed at an inpatient discharge. The stay crossed one midnight and "
                                 "the physician expected fewer than two, so an inpatient order wouldn't have met the "
                                 "two-midnight benchmark."},
    }
    expected = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "as_of": "2026-12-14T09:00:00",
        "headline": "Suspected pneumonia is coded as pneumonia on the observation claim, where only its signs may "
                    "be, and a coder reviews the emergency visit's level 5.",
        "provisional": {"drg": not grouper["confirmed"],
                        "reason": "The observation claim has no DRG. CMS's MS-DRG v44 grouper confirmed the inpatient "
                                  "contrast DRG on 14 December 2026." if grouper["confirmed"] else
                        "The inpatient contrast DRG is grouped by hand from MS-DRG v44."},
        "grouper": grouper,
        "dollars_attribution": "Each claim is repriced once with its corrections.",
        "codes": {CSN: {"as_billed": [{"line": i, "code": c, "poa": p, "cc_mcc": None}
                                      for i, (c, p) in enumerate(billed_dx, 1)],
                        "expected": [{"line": i, "code": c, "poa": p, "cc_mcc": None}
                                     for i, (c, p) in enumerate(expected_dx, 1)]}},
        "drg": {},
        "pro_pricing": {"C2-PC-01": {"as_billed": ed_bill, "if_high": ed_bill, "if_moderate": ed_right,
                                     "delta": None,
                                     "note": f"Under review; 99284 would allow ${-delta_pro:,.2f} less than 99285."}},
        "findings": findings, "queries": [dementia_query], "actions": actions, "records": records, "checks": checks,
        "setting_contrast": setting_contrast,
        "signals": [{"signal_id": "c2-s01", "rule_id": "SIG-HYPOXEMIA", "label": "SpO2 88% on room air with walking",
                     "ts": "2026-12-02T09:30:00",
                     "indicators": [{"ref": "flowsheet:spo2@2026-12-02T09:30:00", "value": "88"}]},
                    {"signal_id": "c2-s02", "rule_id": "SIG-SIRS", "label": "SIRS criteria met (4 of 4)",
                     "ts": "2026-12-02T07:24:00",
                     "indicators": [{"ref": "flowsheet:temp_c@2026-12-02T06:46:00", "value": "38.4"},
                                    {"ref": "flowsheet:hr@2026-12-02T06:46:00", "value": "104"},
                                    {"ref": "flowsheet:rr@2026-12-02T06:46:00", "value": "22"},
                                    {"ref": "lab:wbc@2026-12-02T07:24:00", "value": "12.8"}],
                     "note": "Temperature 38.4, heart rate 104, respiratory rate 22 and WBC 12.8 meet all four SIRS "
                             "criteria with a suspected infection, which is Sepsis-2's screen. There is no organ "
                             "dysfunction (lactate 1.4, creatinine 0.94, normal mental status), so Sepsis-3 isn't met, "
                             "and no provider wrote sepsis; the signal stays an indicator with no code and no query."}],
        "reprice": {"scenario": "with_findings", "facility_claim_id": "C2-837I-01", "facility_apc": "8011",
                    "facility_before": obs["amount"], "facility_after": obs["amount"], "facility_delta": 0.0,
                    "professional_delta": None},
        "facility_pricing": obs,
    }
    truth = {
        "case_id": CASE_ID, "simulated": True,
        "encounters": [{
            "csn": CSN,
            "clinical_truth": [
                {"condition": "Community-acquired pneumonia, right base, organism unknown", "present": True,
                 "detail": "Most likely bacterial; never confirmed during the visit."},
                {"condition": "Hypoxemia with exertion", "present": True},
                {"condition": "Essential hypertension", "present": True},
                {"condition": "Hyperlipidemia", "present": True},
                {"condition": "Memory deficit after an ischemic stroke in 1992", "present": True,
                 "detail": "Recalls 1 of 3 words; her daughter manages her medicines."},
                {"condition": "Vascular dementia after the 1992 stroke, on donepezil 10 mg at bedtime", "present": True,
                 "detail": "Diagnosed by a neurologist about 2024, per her daughter in the ED recording; donepezil is "
                           "on her medication list. The signed notes say memory deficit only."},
                {"condition": "Breast cancer in 2004, treated, no recurrence", "present": False},
                {"condition": "Multiple small pulmonary nodules (CT 2021)", "present": True},
                {"condition": "Sepsis", "present": False,
                 "detail": "SIRS 4 of 4 (Sepsis-2's screen) without organ dysfunction, so Sepsis-3 isn't met."},
                {"condition": "Heart failure", "present": False, "detail": "BNP 88, no edema."},
            ],
            "documentation_supports": [
                {"code": "J189", "condition": "Suspected community-acquired pneumonia",
                 "expected_status": "coded_unsupported",
                 "note": "Documented only as suspected; not codable in observation."},
                {"code": "R0902", "condition": "Hypoxemia", "expected_status": "coded_correctly",
                 "note": "Should be listed first."},
                {"code": "R509", "condition": "Fever", "expected_status": "documented_not_coded"},
                {"code": "R051", "condition": "Acute cough", "expected_status": "documented_not_coded"},
                {"code": "R918", "condition": "Abnormal chest x-ray finding", "expected_status": "documented_not_coded"},
                {"code": "I10", "condition": "Hypertension", "expected_status": "coded_correctly"},
                {"code": "E785", "condition": "Hyperlipidemia", "expected_status": "coded_correctly"},
                {"code": "F0150", "condition": "Vascular dementia", "expected_status": "query_expected",
                 "note": "In the recording and the medication list only; a question to the physicians, whose signed "
                         "notes say memory deficit."},
                {"code": "I69311", "condition": "Memory deficit following cerebral infarction",
                 "expected_status": "coded_correctly",
                 "note": "Documented by both physicians and shaped the discharge plan."},
                {"code": "Z853", "condition": "Personal history of breast cancer", "expected_status": "coded_correctly"},
                {"code": "Z8701", "condition": "History of pneumonia", "expected_status": "unsupported",
                 "note": "Mentioned 15 years ago; optional history code, not expected."},
                {"code": "J329", "condition": "Chronic sinusitis", "expected_status": "unsupported",
                 "note": "Listed in the history, not addressed during the visit."},
                {"code": "A419", "condition": "Sepsis", "expected_status": "not_present"},
                {"code": "99285", "condition": "Emergency visit level", "expected_status": "review_expected",
                 "note": "Billed 99285. High decision making if the exertional hypoxemia with oxygen started is "
                         "judged a threat to bodily function; moderate (99284) if it is judged an acute illness with "
                         "systemic symptoms. Risk is high and data moderate either way."},
            ],
        }],
    }
    return {"case": case, "transcripts": {"c2-t01": tr, "c2-t02": obs_tr}, "truth": truth, "expected": expected}
