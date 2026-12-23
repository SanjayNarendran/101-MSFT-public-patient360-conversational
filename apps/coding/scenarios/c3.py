"""c3-surgery: Bret Collier (Patient 360 Z1003261), right knee arthroscopy at Oakfield (outpatient surgery), Aetna
Medicare Advantage, November 2026 (Simulated)."""
from __future__ import annotations

from casekit import CASES, Chart, T, cadence, find_turn, money, note_text, parse_turns, span, transcript_doc
from org import PAYERS
from pricing import facility_pricing, pfs, ref

CASE_ID = "c3-surgery"
DIR = CASES / CASE_ID
CSN = "9100000003"
PREOP_CSN = "9100000031"
HAR = "7300000003"
PAT = "Z1003261"
HOSP = "oakfield"
CCN = "340171"
PAYER = "ma-aetna"
SURGEON = "prov-lindqvist-g"
ANES = "prov-bhatt-r"
ARRIVE, DISCH = "2026-11-12T06:05:00", "2026-11-12T10:55:00"
PCT = PAYERS[PAYER]["pricing"]["professional_pct_of_medicare"]
# Coinsurance only balances the simulated 835 (CARC PR-2); the app models payer amounts, not the patient's share.
COINS = 0.20
PAYER_ICN = "AET26320144778"

NOTES = [
    ("c3-n05", "00-office-visit.txt", "clinic", SURGEON, "2026-10-29T14:00:00", "2026-10-29T15:10:00",
     "Office visit, MRI review and surgical decision"),
    ("c3-n01", "01-preop-hp.txt", "hp", SURGEON, "2026-11-12T06:50:00", "2026-11-12T07:02:00",
     "Preoperative history and physical"),
    ("c3-n02", "02-anesthesia.txt", "anesthesia", ANES, "2026-11-12T06:55:00", "2026-11-12T08:52:00",
     "Anesthesia record summary"),
    ("c3-n03", "03-operative-note.txt", "op", SURGEON, "2026-11-12T07:41:00", "2026-11-12T09:10:00", "Operative note"),
    ("c3-n04", "04-pacu-nursing.txt", "nursing", "staff-nguyen-a", "2026-11-12T10:50:00", "2026-11-12T11:02:00",
     "PACU and discharge nursing note"),
]

TRANSCRIPT = """
06:44:05 dr | Morning, Bret. Dr. Lindqvist. Can you tell me your full name and date of birth?
06:44:11 pt | Bret Collier, February eighteenth, 1959.
06:44:16 dr | And which knee are we working on today?
06:44:19 pt | The right one.
06:44:21 dr | Right knee. I'm going to put my initials on it. Any changes since I saw you in the office? Any cold,
  fever, cuts or scrapes on that leg?
06:44:33 pt | No, nothing. Just ready to get it done. It caught on me again going down the stairs Saturday.
06:44:41 dr | How's the breathing? Any wheezing or a chest cold lately?
06:44:45 pt | No, the lungs are behaving. I took the inhaler this morning like the nurse said.
06:44:52 dr | Good. And you stopped the naproxen last week?
06:44:55 pt | Last Thursday.
06:44:58 dr | That catching is the torn piece of meniscus flipping in and out. The plan is to trim the torn part back to
  healthy tissue. On the MRI there's also a rough patch of cartilage on the inner side of the thigh bone.
06:45:14 pt | You said you might clean that up too?
06:45:18 dr | If the loose flaps are there, I'll smooth them down with the shaver while I'm in that same part of the knee.
  It's part of the same arthroscopy, through the same two small incisions.
06:45:32 fm | How long will he be in surgery?
06:45:35 dr | About forty-five minutes once he's asleep. I'll come find you in the waiting room after.
06:45:43 pt | And I can walk on it after?
06:45:46 dr | Yes, as much as it's comfortable. Crutches for a few days for balance. No pickleball for about six weeks.
06:45:56 pt | Six weeks. My partner will have to find a sub.
06:46:01 dr | Any questions about the consent form you signed?
06:46:05 pt | No, you covered it.
"""


# Round 4: questions the visit recordings raise (findings from the review of 15 December; E1 builds them, E2 drafts the
# queries; these entries copy the live rows field for field).
R4_GL = {"rule_id": "GL-PROVIDER-DOCUMENTATION", "version": "FY2027", "version_id": "ICD10CM-GUIDELINES-FY2027",
         "citation": 'ICD-10-CM Official Guidelines for Coding and Reporting FY2027, Section I.A.19 (p.12), Section I.B.14 (p.15), Section III.B (p.111). https://www.cms.gov/files/document/fy-2027-icd-10-cm-coding-guidelines.pdf'}
R4_QT = {"rule_id": "QUERY-TEMPLATE", "version": "2026", "version_id": "AHIMA-ACDIS-QUERY-2026",
         "citation": 'AHIMA/ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 Update). https://bok.ahima.org/media/zc0bqdjt/2026_acdis-ahima_compliant-query-practice.pdf'}
R4_TIMING = {"kind": "retrospective_postbill", "label": "Retrospective: after the bill; the record disagrees with itself",
             "house_rule": 'House rule: queries go out during the stay or the visit, or after it and before the claim is final. After the final bill a query goes out only under the post-bill exception.'}

FAC_DX = ["S83231A", "M94261", "J439", "E785", "Z8673", "Z85038", "Z87891"]


def chart() -> Chart:
    c = Chart(CSN)
    pre = [T("2026-11-12 06:12")]
    intra = cadence(("2026-11-12 07:25", "2026-11-12 08:30", 5))
    pacu = cadence(("2026-11-12 08:34", "2026-11-12 09:34", 15), ("2026-11-12 10:00", "2026-11-12 10:45", 45))
    times = sorted(set(pre + intra + pacu))
    c.vitals(times,
             sbp=([("2026-11-12 06:12", 132), ("2026-11-12 07:35", 112), ("2026-11-12 08:30", 118),
                   ("2026-11-12 08:34", 128), ("2026-11-12 10:45", 126)], 3),
             dbp=([("2026-11-12 06:12", 84), ("2026-11-12 07:35", 68), ("2026-11-12 08:34", 78),
                   ("2026-11-12 10:45", 80)], 2),
             hr=([("2026-11-12 06:12", 72), ("2026-11-12 07:35", 64), ("2026-11-12 08:34", 78),
                  ("2026-11-12 10:45", 74)], 2),
             rr=([("2026-11-12 06:12", 14), ("2026-11-12 07:35", 12), ("2026-11-12 08:34", 16),
                  ("2026-11-12 10:45", 14)], 1),
             spo2=([("2026-11-12 06:12", 95), ("2026-11-12 07:35", 99), ("2026-11-12 08:34", 99),
                    ("2026-11-12 09:00", 96), ("2026-11-12 10:45", 96)], 0.6),
             temp=([("2026-11-12 06:12", 36.7), ("2026-11-12 08:34", 36.3), ("2026-11-12 10:45", 36.6)], 0.1),
             temp_times=[T("2026-11-12 06:12"), T("2026-11-12 08:34"), T("2026-11-12 10:00")], seed=303,
             pins={"2026-11-12 06:12": {"sbp": 132, "dbp": 84, "hr": 72, "spo2": 95}})
    c.fs("2026-11-12 06:12", "weight_kg", 94.0)
    c.fs("2026-11-12 06:12", "bmi", 28.1)
    c.fs("2026-11-12 06:12", "pain", 3)
    c.fs("2026-11-12 08:45", "pain", 5)
    c.fs("2026-11-12 09:30", "pain", 2)
    c.fs("2026-11-12 10:15", "urine_ml", 300)
    c.fs("2026-11-12 08:34", "o2_device", None, "face mask")
    c.fs("2026-11-12 08:55", "o2_device", None, "room air")
    M = c.med
    M("2026-11-12 07:25", "propofol", "200", "mg", "IV", "induction")
    M("2026-11-12 07:25", "fentanyl", "100", "mcg", "IV", "analgesia")
    M("2026-11-12 07:31", "cefazolin", "2", "g", "IV", "surgical prophylaxis")
    M("2026-11-12 07:35", "dexamethasone", "4", "mg", "IV", "nausea prophylaxis")
    M("2026-11-12 08:10", "ondansetron", "4", "mg", "IV", "nausea prophylaxis")
    M("2026-11-12 08:15", "ketorolac", "15", "mg", "IV", "postoperative pain (age-adjusted dose)")
    M("2026-11-12 08:20", "bupivacaine 0.5%", "20", "mL", "intra-articular", "postoperative pain")
    M("2026-11-12 08:50", "oxycodone", "5", "mg", "PO", "pain 5/10")
    O = c.order
    O("2026-11-12 06:10", "surgery", "Right knee arthroscopy, partial medial meniscectomy, possible chondroplasty")
    O("2026-11-12 06:10", "medication", "Cefazolin 2 g IV within 60 minutes before incision")
    O("2026-11-12 08:40", "nursing", "PACU phase I then phase II; discharge when criteria met")
    O("2026-11-12 10:40", "discharge", "Discharge home; weight bearing as tolerated; follow up in 10 to 14 days")
    return c


OFFICE_TRANSCRIPT = """
14:05:10 dr | Hi Bret, good to see you again. How has the knee been since the injection?
14:05:15 pt | Good for about three weeks, then right back to where it was. It catches, and this week it almost gave out on
  me going down the stairs.
14:05:25 dr | Where does it hurt?
14:05:27 pt | Right here, on the inside. And it swells up after I walk.
14:05:32 dr | You finished the six weeks of therapy?
14:05:35 pt | Every session. I still do the exercises.
14:05:38 dr | Good. I have your MRI up here. I read the report and looked at the pictures myself. See this dark line at the
  back of the inner meniscus? That's a complex tear, going in two directions, and this flap is what catches. Over here on
  the end of the thigh bone there's a patch about a centimeter and a half where the cartilage is worn thin.
14:06:05 pt | So it's not going to heal on its own.
14:06:08 dr | A tear like this, in that part of the meniscus, doesn't heal, and you've given therapy and the injection a
  fair try. The options are more therapy, another injection, or an arthroscopy to trim the torn piece.
14:06:22 pt | I want to get back to walking and pickleball. Let's do the scope.
14:06:26 dr | Okay. Through two small incisions I'll trim the torn part of the meniscus back to healthy tissue. If that
  worn cartilage has loose flaps, I'll smooth them down at the same time, in the same part of the knee.
14:06:41 pt | How long is the recovery?
14:06:43 dr | You'll walk the same day, crutches for a few days for balance. Most people are back to their walks in two to
  three weeks, and pickleball in about six.
14:06:55 dr | Because of your emphysema and the stroke you had in 2005, I want the anesthesia team to see you before
  surgery. How's your breathing lately?
14:07:04 pt | Fine. I use the inhaler morning and night. I walk two miles most days.
14:07:09 dr | Keep using it, and take it the morning of surgery. Stop the naproxen a week before, and use Tylenol instead.
14:07:17 pt | Got it.
14:07:19 dr | Let me examine the knee. Straighten it for me. Now bend. I'm going to rotate it. Any pain?
14:07:30 pt | That's it, right there. That click.
14:07:33 dr | That's the flap. The ligaments are stable. We'll schedule you at Oakfield; the first opening is November
  12th.
14:07:42 pt | That works. Thanks, doc.
14:07:45 dr | One more thing for the anesthesia team. Are you smoking at all these days?
14:07:50 pt | I'm down to three or four a day, I know. My wife is after me to quit for good.
14:07:58 dr | Stopping before surgery helps your lungs under anesthesia and helps the knee heal. Even a couple of weeks
  makes a difference.
14:08:08 pt | I'll give it a try.
"""


def office_transcript() -> dict:
    return transcript_doc(
        "c3-t02", PREOP_CSN, "Office visit, MRI review and surgical decision",
        [{"id": "dr", "role": "physician", "name": "Gregory Lindqvist, MD", "prov_id": SURGEON},
         {"id": "pt", "role": "patient", "name": "Bret Collier"}],
        parse_turns(OFFICE_TRANSCRIPT, "2026-10-29"), setting="clinic",
        consent="Patient consented to ambient recording at check-in, 10/29/2026 13:52")


def office_chart() -> Chart:
    c = Chart(PREOP_CSN)
    c.vitals([T("2026-10-29 13:55")], sbp=([("2026-10-29 13:55", 134)], 0), dbp=([("2026-10-29 13:55", 82)], 0),
             hr=([("2026-10-29 13:55", 74)], 0), rr=([("2026-10-29 13:55", 14)], 0),
             spo2=([("2026-10-29 13:55", 95)], 0), seed=331)
    c.fs("2026-10-29 13:55", "weight_kg", 94.0)
    c.fs("2026-10-29 13:55", "bmi", 28.1)
    c.fs("2026-10-29 13:55", "pain", 4)
    c.order("2026-10-29 14:20", "surgery", "Right knee arthroscopy, partial medial meniscectomy, possible chondroplasty, "
            "Oakfield outpatient surgery, 11/12/2026")
    c.order("2026-10-29 14:20", "referral", "Preanesthesia evaluation (emphysema, prior stroke)")
    return c


def transcript() -> dict:
    turns = parse_turns(TRANSCRIPT, "2026-11-12")
    return transcript_doc(
        "c3-t01", CSN, "Preoperative holding area conversation",
        [{"id": "dr", "role": "physician", "name": "Gregory Lindqvist, MD", "prov_id": SURGEON},
         {"id": "pt", "role": "patient", "name": "Bret Collier"},
         {"id": "fm", "role": "family", "name": "Wife"}],
        turns, setting="outpatient_surgery", consent="Verbal consent to ambient recording, 11/12/2026 06:43")


def notes() -> list[dict]:
    return [{"note_id": nid, "csn": PREOP_CSN if nid == "c3-n05" else CSN, "author_id": a, "kind": k,
             "service_from": f, "signed_ts": s,
             "status": "signed", "title": t, "path": f"notes/{file}"} for nid, file, k, a, f, s, t in NOTES]


def q(nid: str, quote: str, kind: str = "provider_statement") -> dict:
    file = next(n[1] for n in NOTES if n[0] == nid)
    return {"ref": f"note:{nid}", "kind": kind, "note_id": nid, "quote": quote, "assertion": "present",
            **span(note_text(DIR, file), quote, nid)}


def endoscopy_family(codes: list[str], year: str = "2026") -> dict:
    """Medicare's endoscopy rule (multiple procedure indicator 3): the highest-valued code in full plus, for each other
    code in the family, its value minus the base code's value."""
    amounts = {c: pfs(c, year)["amount"] for c in codes}
    base = ref()["pfs"][f"CY{year}"]["rvu"][codes[0]]["endo_base"]
    base_amt = pfs(base, year)["amount"]
    ordered = sorted(codes, key=lambda c: -amounts[c])
    total = amounts[ordered[0]] + sum(max(amounts[c] - base_amt, 0) for c in ordered[1:])
    return {"codes": codes, "amounts": amounts, "base": base, "base_amount": base_amt, "highest": ordered[0],
            "medicare_total": money(total)}


def build() -> dict:
    ch, tr, off, off_tr = chart(), transcript(), office_chart(), office_transcript()
    em = pfs("99214", "2026", setting="nonfacility")
    rows, orows = ch.rows(), off.rows()
    billed = endoscopy_family(["29881", "29877"])
    fixed = {"codes": ["29881"], "medicare_total": pfs("29881", "2026")["amount"]}
    allowed_b = money(billed["medicare_total"] * PCT)
    allowed_f = money(fixed["medicare_total"] * PCT)
    paid_b, pr_b = money(allowed_b * (1 - COINS)), money(allowed_b * COINS)
    paid_f = money(allowed_f * paid_b / allowed_b)
    delta = money(allowed_f - allowed_b)
    fac_lines = [("0360", "29881", "RT", 1, 8950.00), ("0370", None, None, 1, 1850.00), ("0710", None, None, 1, 1200.00),
                 ("0250", None, None, 1, 310.00), ("0272", None, None, 1, 640.00)]
    fac_total = money(sum(x[4] for x in fac_lines))
    # The hospital's claim: 29881 is a J1 procedure, so comprehensive APC 5113 pays it; the bundling edit is on the
    # surgeon's claim only, so the hospital's payment doesn't change.
    fac_price = facility_pricing(
        "C3-837I-01", PAYER, HOSP, CCN, "2026-11-12", "29881", "5113", [(r, h, u) for r, h, _m, u, _amt in fac_lines],
        "comprehensive",
        {"version_id": "opps-cy2026",
         "citation": "CY2026 OPPS final rule (CMS-1834-FC), comprehensive APCs; January 2026 Addenda A and B (29881: "
                     "status J1, APC 5113); the rule's Addendum R",
         "decides": "A claim with a status J1 procedure is paid once through that procedure's comprehensive APC; "
                    "every other line is packaged."})
    case = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "title": "Right knee arthroscopy with partial medial meniscectomy, chondroplasty billed separately",
        "patients": [{"pat_id": PAT, "mrn": "37050507", "name": "Bret Collier", "sex": "M",
                      "birth_date": "1959-02-18", "zip": "28105", "payer_id": PAYER,
                      "note": "Patient 360 Z1003261. Moved from North Andover, MA to Oakfield in 08/2026; earlier care "
                              "at Contoso hospitals in Massachusetts."}],
        "encounters": [{
            "csn": PREOP_CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "clinic", "template": "clinic",
            "service_line": "Orthopaedics", "admit_ts": "2026-10-29T13:45:00", "discharge_ts": "2026-10-29T14:30:00",
            "attending_id": SURGEON, "payer_id": PAYER, "hsp_account_id": None, "mother_csn": None,
            "episode_id": None, "chart_level": True, "case_id": CASE_ID, "status": "paid", "visit_type": "in_person",
            "location": "Contoso Health Oakfield Orthopedics, Contoso Health Medical Group (fictional practice name)"}, {
            "csn": CSN, "pat_id": PAT, "hospital_id": HOSP, "setting": "outpatient_surgery", "template": "surgery",
            "service_line": "Orthopaedics", "admit_ts": ARRIVE, "discharge_ts": DISCH, "attending_id": SURGEON,
            "payer_id": PAYER, "hsp_account_id": HAR, "mother_csn": None, "episode_id": None, "chart_level": True,
            "case_id": CASE_ID, "status": "paid",
            "surgery": {"in_room": "2026-11-12T07:28:00", "anesthesia_start": "2026-11-12T07:25:00",
                        "timeout": "2026-11-12T07:39:00", "incision": "2026-11-12T07:41:00",
                        "procedure_end": "2026-11-12T08:22:00", "out_of_room": "2026-11-12T08:31:00",
                        "anesthesia_end": "2026-11-12T08:35:00", "laterality": "right", "implants": []}}],
        "hsp_accounts": [{"hsp_account_id": HAR, "pat_id": PAT, "hospital_id": HOSP, "payer_id": PAYER,
                          "account_class": "outpatient", "admit_date": "2026-11-12", "discharge_date": "2026-11-12",
                          "total_charges": fac_total}],
        "account_dx": [{"hsp_account_id": HAR, "line": i, "code": c, "poa": None, "version_id": "icd10cm-fy2027",
                        "source": "final"} for i, c in enumerate(FAC_DX, 1)],
        "account_px": [],
        "account_drg": [],
        "account_lines": [{"hsp_account_id": HAR, "line": i, "revenue_code": r, "hcpcs": h, "modifiers": [m] if m else [],
                           "units": u, "charge": amt, "service_date": "2026-11-12"}
                          for i, (r, h, m, u, amt) in enumerate(fac_lines, 1)],
        "pro_charges": [
            {"charge_id": "C3-PC-04", "csn": PREOP_CSN, "prov_id": SURGEON, "dos": "2026-10-29", "code": "99214",
             "modifiers": [], "units": 1, "dx": ["S83231A", "J439", "Z8673", "Z87891"], "billed_amount": 285.00,
             "status": "paid",
             "place_of_service": "11"},
            {"charge_id": "C3-PC-01", "csn": CSN, "prov_id": SURGEON, "dos": "2026-11-12", "code": "29881",
             "modifiers": ["RT"], "units": 1, "dx": ["S83231A"], "billed_amount": 4850.00, "status": "paid"},
            {"charge_id": "C3-PC-02", "csn": CSN, "prov_id": SURGEON, "dos": "2026-11-12", "code": "29877",
             "modifiers": ["59", "RT"], "units": 1, "dx": ["M94261"], "billed_amount": 3920.00, "status": "paid"},
            {"charge_id": "C3-PC-03", "csn": CSN, "prov_id": ANES, "dos": "2026-11-12", "code": "01400",
             "modifiers": ["AA"], "units": 1, "dx": ["S83231A", "M94261", "J439", "Z8673"], "billed_amount": 1260.00,
             "status": "paid", "anesthesia_minutes": 70},
        ],
        "claims": [
            {"claim_id": "C3-837P-00", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C3-PC-04"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 285.00,
             "submitted_ts": "2026-10-30T19:00:00", "status": "paid", "payer_claim_number": "AET26303118652"},
            {"claim_id": "C3-837I-01", "kind": "837I", "hsp_account_id": HAR, "charge_ids": None, "payer_id": PAYER,
             "frequency": "1", "original_claim_id": None, "billed": fac_total, "submitted_ts": "2026-11-16T19:00:00",
             "status": "paid", "type_of_bill": "0131", "payer_claim_number": "AET26320144701"},
            {"claim_id": "C3-837P-01", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C3-PC-01", "C3-PC-02"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 8770.00,
             "submitted_ts": "2026-11-16T19:00:00", "status": "paid", "payer_claim_number": None,
             "note": "The payer claim number on the 835 (AET26320144778) was never posted to this claim."},
            {"claim_id": "C3-837P-02", "kind": "837P", "hsp_account_id": None, "charge_ids": ["C3-PC-03"],
             "payer_id": PAYER, "frequency": "1", "original_claim_id": None, "billed": 1260.00,
             "submitted_ts": "2026-11-16T19:00:00", "status": "paid", "payer_claim_number": "AET26320144779"},
        ],
        "remits": [
            {"claim_id": "C3-837P-01", "ts": "2026-11-30T06:00:00", "paid": paid_b,
             "carc": [{"group": "CO", "code": "45", "amount": money(8770.00 - allowed_b)},
                      {"group": "PR", "code": "2", "amount": pr_b}],
             "rarc": [], "denial_category": None, "payer_drg": None, "payer_claim_number": PAYER_ICN,
             "allowed": allowed_b,
             "lines": [{"code": "29877", "modifiers": ["59", "RT"], "allowed": money(billed["amounts"]["29877"] * PCT)},
                       {"code": "29881", "modifiers": ["RT"],
                        "allowed": money((billed["amounts"]["29881"] - billed["base_amount"]) * PCT)}],
             "note": "Both lines paid under the contract (Simulated); modifier 59 bypassed the procedure-pair edit."},
        ],
        "cdi_queries": [],
        **{k: rows[k] + orows[k] for k in rows},
        "notes": notes(),
        "transcripts": [{"transcript_id": t["transcript_id"], "csn": t["encounter_id"], "ts_start": t["start"],
                         "ts_end": t["end"], "path": f"transcripts/{t['transcript_id']}.json",
                         "source": "ambient_synthetic", "attribution": None} for t in (off_tr, tr)],
        "problem_list": [
            # His Patient 360 problem list (Clarity PROBLEM_LIST), unchanged
            {"pat_id": PAT, "code": c, "noted_ts": f"{d}T00:00:00",
             "resolved_ts": f"{r}T00:00:00" if r else None, "status": "resolved" if r else "active"}
            for c, d, r in [("J439", "1993-05-05", None), ("G8929", "1995-05-27", None), ("G43719", "1996-04-10", None),
                            ("K011", "1996-11-23", None), ("R7303", "1997-05-14", None), ("D649", "1999-05-26", None),
                            ("T50901A", "2000-01-11", None), ("I639", "2005-02-16", None), ("E785", "2012-08-08", None),
                            ("R918", "2022-01-05", None), ("K635", "2024-02-15", None),
                            ("C189", "2024-02-23", "2025-05-18"), ("S62109A", "2025-05-16", "2025-08-14")]],
        "ob_episode": [], "ob_delivery": [], "birth_certificate": [],
    }

    ev = [q("c3-n03", "Right knee arthroscopy with partial medial meniscectomy and chondroplasty of the medial femoral "
                      "condyle."),
          q("c3-n03", "The chondroplasty was performed in the medial compartment, the same compartment as the\nmeniscectomy."),
          find_turn(tr, "It's part of the same arthroscopy, through the same two small incisions."),
          {"ref": "pro_charge:C3-PC-02", "kind": "record", "value": "29877-59-RT", "label": "Professional claim line 2"},
          {"ref": "account_lines:7300000003#1", "kind": "record", "value": "29881-RT only",
           "label": "Facility claim, same operation"}]
    replacement_payload = {
        "original_claim_id": "C3-837P-01", "frequency": "7", "clm05_3": "7",
        "lines": [{"code": "29881", "modifiers": ["RT"], "units": 1, "charge": 4850.00, "dx": ["S83231A", "M94261"]}],
        "removed_lines": [{"code": "29877", "modifiers": ["59", "RT"], "charge": 3920.00}],
        "ref_f8_payer_claim_number": None,
        "expected_allowed": allowed_f, "expected_paid": paid_f,
    }
    findings = [
        {"finding_id": "c3-f01", "csn": CSN, "hsp_account_id": None, "module": "profee", "type": "edit_failure",
         "record": "pro_claim", "code_from": "29877", "code_to": None, "poa_from": None, "poa_to": None,
         "summary": "The surgeon's claim billed chondroplasty (29877-59) beside the meniscectomy (29881) on the same "
                    "knee. 29881 already includes chondroplasty in any compartment, and the operative note puts both in "
                    "the medial compartment, so modifier 59 doesn't apply and the line comes off.",
         "evidence": ev,
         "rule": {"rule_id": "NCCI-CH4-E6", "citation": "Medicare NCCI Policy Manual, Chapter IV (Surgery: "
                  "Musculoskeletal System, CPT codes 20000-29999), Section E (Arthroscopy), paragraph 6, revision "
                  "1/1/2026", "decides": "CPT 29877 is not reported with other knee arthroscopy codes (29866-29889); "
                                         "29880 and 29881 include chondroplasty of any compartment."},
         "rule_versions": [{"rule_id": "NCCI-CH4-E6", "version": "2026", "version_id": "NCCI-PM-2026",
                            "citation": "Medicare NCCI Policy Manual, effective 1 January 2026, Chapter IV, E.6"}],
         "confidence": "high", "direction": "down", "dollars_delta": delta,
         "dollars_note": f"Aetna Medicare Advantage modeled at {int(PCT * 100)}% of the CY2026 Medicare physician fee "
                         f"schedule (NC locality) with Medicare's endoscopy rule; illustrative.",
         "pricing": {"as_billed": {**billed, "allowed": allowed_b, "paid": paid_b},
                     "corrected": {**fixed, "allowed": allowed_f, "paid": paid_f},
                     "pct_of_medicare": PCT,
                     "paid_basis": f"The corrected payment keeps the original remit's ratio of paid to allowed "
                                   f"(${paid_b:,.2f} of ${allowed_b:,.2f})."},
         "quality": None, "status": "open", "action_ids": ["c3-a01"]},
    ]
    t_ask = find_turn(off_tr, "One more thing for the anesthesia team. Are you smoking at all these days?")
    t_said = find_turn(off_tr, "I'm down to three or four a day, I know. My wife is after me to quit for good.")
    t_ask.update({"speaker": "Gregory Lindqvist, MD", "relation": None, "says": "question", "indicator": True,
                  "label": "Gregory Lindqvist, MD"})
    t_said.update({"speaker": "Bret Collier", "relation": None, "says": "statement", "indicator": True,
                   "label": "Bret Collier"})
    findings.append({
        "finding_id": "c3-f02", "csn": PREOP_CSN, "hsp_account_id": None, "module": "profee",
        "type": "missing_documentation", "record": "pro_claim", "code_from": "Z87891", "code_to": None,
        "poa_from": None, "poa_to": None, "topic": "transcript",
        "summary": "In the recorded visit on 29 October, asked about smoking, Bret says \u201cI'm down to three or four "
                   "a day, I know.\u201d The signed visit note says former smoker, quit in 2005, and the claim carries "
                   "Z87.891. Codes come only from the signed note, so a question goes to Dr. Lindqvist.",
        "evidence": [t_ask, t_said, q("c3-n05", "Former smoker, about 35 pack-years, quit\nin 2005."),
                     {"ref": "pro_charge:C3-PC-04", "kind": "record", "value": "Z87.891 on the 99214 line",
                      "label": "Professional claim C3-837P-00"}],
        "note_says": "Former smoker, quit in 2005", "notes_searched": [],
        "query": {"condition": "tobacco use", "kind": "transcript", "concept": "tobacco_use", "topic": "tobacco use",
                  "said": "smokes three or four a day", "said_quote": "I'm down to three or four a day, I know.",
                  "note_state": "conflict", "note_says": "Former smoker, quit in 2005", "notes_searched": [],
                  "coded": ["Z87891"], "codes": {"add": ["F17210"], "remove": ["Z87891"]},
                  "to": {"prov_id": "prov-lindqvist-g", "name": "Gregory Lindqvist, MD", "credential": "MD",
                         "why": "heard it in the recorded visit and signed the note"},
                  "recording": {"transcript_id": "c3-t02", "turns": [22, 23]}, "who": "Bret",
                  "said_words": "he smokes three or four a day"},
        "critical_reasons": [],
        "rule": {"rule_id": "GL-PROVIDER-DOCUMENTATION", "citation": R4_GL["citation"],
                 "decides": "Code a diagnosis only from the provider's documentation"},
        "rule_versions": [R4_GL, R4_QT],
        "critical": False,
        "if_answered": {"add": [{"code": "F17210", "poa": None}], "remove": [{"code": "Z87891"}],
                        "note": "For planning only; the query itself carries no codes."},
        "confidence": "medium", "direction": "neutral", "dollars_delta": None, "quality": None, "status": "open",
        "action_ids": ["c3-a02"]})
    tobacco_query = {
        "query_id": "c3-q01", "csn": PREOP_CSN, "hsp_account_id": None, "prov_id": SURGEON,
        "condition": "nicotine dependence", "format": "multiple_choice", "new_diagnosis": True, "poa": False,
        "title": "CDI provider query - tobacco use",
        "question": "The visit recording and the signed note of Mr. Collier's visit on 10/29/2026 describe his tobacco "
                    "use differently; the findings are below. Based on your clinical judgment, can you clarify his "
                    "tobacco use at that visit? Please document your answer in a dated addendum to the signed note.",
        "options": ["Current cigarette smoking", "Former smoker, not smoking now", "Other (please specify)",
                    "Clinically undetermined"],
        "indicators": [
            {"text": "Patient at 14:07 in the visit recording: \"I'm down to three or four a day, I know. My wife is "
                     "after me to quit for good.\"",
             "source": "Recording: Office visit, MRI review and surgical decision, 10/29/2026 14:07",
             "ref": t_said["ref"]},
            {"text": "Visit note 10/29: \"Former smoker, about 35 pack-years, quit in 2005.\"",
             "source": "Visit note, Gregory Lindqvist, MD, signed 10/29/2026 15:10", "ref": "note:c3-n05"},
        ],
        "to": {"prov_id": SURGEON, "name": "Gregory Lindqvist, MD"},
        "post_bill": {"reason": "record_conflict", "note_signer": SURGEON, "earlier_queries": 0,
                      "correction": "either_way"},
        "timing": R4_TIMING, "campaign": False,
        "sent_ts": None, "drafted_ts": "2026-12-15T07:30:00", "final_ts": "2026-10-29T15:10:00", "status": "drafted",
        "answer": None, "awaiting_answer": True, "expected_answer_truth": "Current cigarette smoking",
        "if_answered": {"Current cigarette smoking": {"adds": ["F17210"], "removes": ["Z87891"]}},
    }
    t0 = "2026-12-14T09:00:00"
    actions = [{
        "action_id": "c3-a01", "kind": "replacement_claim", "tier": "approve", "state": "drafted",
        "target_system": "clearinghouse:837P",
        "summary": f"Send a replacement professional claim (frequency 7) without the 29877 line; Aetna Medicare "
                   f"Advantage recovers ${paid_b - paid_f:,.2f}.",
        "finding_ids": ["c3-f01"], "payload": replacement_payload, "receipt": {},
        "expected_sequence": ["drafted", "approved", "submitted", "rejected", "retrying", "submitted", "acknowledged",
                              "done"],
        "lifecycle_note": "lifecycle is the scripted run the demo plays from the drafted state; events holds what has "
                          "happened as of the case's as_of time.",
        "lifecycle": [
            {"ts": t0, "offset_s": 0, "state": "drafted",
             "detail": {"note": "REF*F8 left empty, because the payer claim number from the 835 wasn't posted to the "
                                "claim."}},
            {"ts": "2026-12-14T09:04:10", "offset_s": 250, "state": "approved",
             "detail": {"by": "Revenue integrity analyst (Simulated)"}},
            {"ts": "2026-12-14T09:04:12", "offset_s": 252, "state": "submitted",
             "detail": {"transaction": "837P", "clm05_3": "7", "ref_f8": None}},
            {"ts": "2026-12-14T09:06:40", "offset_s": 400, "state": "rejected",
             "detail": {"transaction": "277CA", "stc": "A7:21 / 464",
                        "reason": "Claim frequency 7 without the payer's original claim number in REF*F8",
                        "x12_codes": {"A7": "Acknowledgement/Rejected for invalid information", "21": "Missing or "
                                      "invalid information", "464": "Payer Assigned Claim Control Number"}}},
            {"ts": "2026-12-14T09:07:05", "offset_s": 425, "state": "retrying",
             "detail": {"fix": "REF*F8 filled with the payer claim number from the 835 (CLP07)", "ref_f8": PAYER_ICN}},
            {"ts": "2026-12-14T09:07:06", "offset_s": 426, "state": "submitted",
             "detail": {"transaction": "837P", "clm05_3": "7", "ref_f8": PAYER_ICN}},
            {"ts": "2026-12-14T09:09:30", "offset_s": 570, "state": "acknowledged",
             "detail": {"transaction": "277CA", "stc": "A2:20", "reason": "Accepted for processing"}},
            {"ts": "2026-12-21T06:00:00", "offset_s": None, "state": "done",
             "detail": {"transaction": "835", "reversal_of": PAYER_ICN, "original_paid": paid_b, "new_paid": paid_f,
                        "net": money(paid_f - paid_b), "simulated": True}},
        ],
    }]
    actions[0]["events"] = [dict(actions[0]["lifecycle"][0])]
    actions.append({
        "action_id": "c3-a02", "kind": "cdi_query", "tier": "approve", "state": "drafted",
        "target_system": "epic:inbasket", "approver_role": "CDI specialist",
        "tier_reason": "Queries go out under a CDI specialist's name.",
        "summary": "Ask Dr. Lindqvist about tobacco use.", "finding_ids": ["c3-f02"],
        "payload": {"query_id": "c3-q01", "deliver_before": "an addendum to the signed note", "timing": R4_TIMING,
                    "compliance": {"rule_id": "QUERY-TEMPLATE", "version": "2026.1"}},
        "receipt": {}, "expected_sequence": ["drafted", "approved", "submitted", "acknowledged"],
        "events": [{"ts": "2026-12-15T07:30:00", "state": "drafted", "detail": {}}]})
    records = [
        {"record": "pro_claim", "label": "Surgeon's claim (837P)", "status": "differ",
         "items": [{"field": "line 2", "value_record": "29877-59-RT", "value_evidence": "bundled into 29881",
                    "finding_id": "c3-f01"}]},
        {"record": "facility_claim", "label": "Hospital outpatient claim (837I, type of bill 0131)", "status": "agree",
         "items": [{"field": "procedure", "value_record": "29881-RT", "value_evidence": "29881-RT", "finding_id": None}]},
    ]
    expected = {
        "case_id": CASE_ID, "schema_version": "1.0", "simulated": True, "as_of": t0,
        "headline": f"One unbundled line on the surgeon's claim comes off, ${-delta:,.2f} less, and the replacement "
                    f"claim goes through on its second try.",
        "provisional": {"drg": False, "reason": "Outpatient surgery; no DRG."},
        "dollars_attribution": "The claim is repriced once without the bundled line.",
        "codes": {CSN: {"as_billed": [{"line": 1, "code": "29881", "modifiers": ["RT"], "family": "cpt"},
                                      {"line": 2, "code": "29877", "modifiers": ["59", "RT"], "family": "cpt"}],
                        "expected": [{"line": 1, "code": "29881", "modifiers": ["RT"], "family": "cpt"}],
                        "dx_expected": FAC_DX},
                  PREOP_CSN: {"as_billed": [{"line": 1, "code": "99214", "modifiers": [], "family": "cpt"}],
                              "expected": [{"line": 1, "code": "99214", "modifiers": [], "family": "cpt"}],
                              "dx_expected": ["S83231A", "J439", "Z8673", "Z87891"]}},
        "drg": {},
        "findings": findings, "queries": [tobacco_query], "actions": actions, "records": records,
        "checks": [{"check_id": "c3-k01", "module": "outpatient", "kind": "facility_claim", "result": "supported",
                    "summary": "The hospital's claim reports 29881-RT alone, which matches the operative note."},
                   {"check_id": "c3-k02", "module": "profee", "kind": "em_level", "result": "supported",
                    "csn": PREOP_CSN,
                    "summary": "The office visit's 99214 is supported by moderate decision making (an acute "
                               "complicated injury, the MRI with the surgeon's own review of the images, and a decision "
                               "for elective major surgery with his emphysema and prior stroke as risk factors). It was "
                               "14 days before surgery, outside the global period, so it needs no modifier 57.",
                    "detail": {"problems": "moderate: acute complicated injury, with multiple treatment options",
                               "data": "moderate: independent interpretation of the MRI images, which another "
                                       "physician reported",
                               "risk": "high: decision regarding elective major surgery with identified patient risk "
                                       "factors",
                               "result": "moderate", "billed": ["99214"],
                               "pricing_reference": {"99214": em}},
                    "rule_versions": [{"rule_id": "EM-MDM-OFFICE", "version": "CPT2026", "version_id": "CPT-2026",
                                       "citation": "CPT 2026 E/M guidelines, office or other outpatient services"}]}],
        "reprice": {"scenario": "with_findings", "claim_id": "C3-837P-01", "allowed_before": allowed_b,
                    "allowed_after": allowed_f, "delta": delta, "facility_claim_id": "C3-837I-01",
                    "facility_apc": "5113", "facility_before": fac_price["amount"],
                    "facility_after": fac_price["amount"], "facility_delta": 0.0},
        "facility_pricing": fac_price,
        "cpt_notice": "CPT © American Medical Association. All rights reserved.",
    }
    truth = {
        "case_id": CASE_ID, "simulated": True,
        "encounters": [{
            "csn": CSN,
            "clinical_truth": [
                {"condition": "Complex tear of the posterior horn of the right medial meniscus, traumatic", "present": True},
                {"condition": "Grade 3 chondromalacia of the right medial femoral condyle", "present": True},
                {"condition": "Grade 1 chondromalacia of the patella", "present": True,
                 "detail": "Seen at arthroscopy, not treated."},
                {"condition": "Emphysema, stable on an inhaled steroid and long-acting bronchodilator", "present": True},
                {"condition": "Ischemic stroke in 2005 without residual deficits", "present": False},
                {"condition": "Colon cancer in 2024, resected, no recurrence", "present": False},
                {"condition": "Hyperlipidemia", "present": True},
                {"condition": "Smokes 3 to 4 cigarettes a day, about 35 pack-years", "present": True,
                 "detail": "He told Dr. Lindqvist on 10/29 that he is down to three or four a day; the signed notes "
                           "say former smoker, quit in 2005."},
            ],
            "procedures_truth": [
                {"procedure": "Arthroscopic partial medial meniscectomy, right knee", "code": "29881",
                 "modifiers": ["RT"]},
                {"procedure": "Chondroplasty of the medial femoral condyle, same compartment", "code": None,
                 "detail": "Included in 29881; not separately reportable."},
            ],
            "documentation_supports": [
                {"code": "29881", "condition": "Meniscectomy with chondroplasty", "expected_status": "coded_correctly"},
                {"code": "29877", "condition": "Chondroplasty, same knee", "expected_status": "coded_unsupported",
                 "note": "Bundled by NCCI Policy Manual Chapter IV, E.6."},
                {"code": "S83231A", "condition": "Complex tear of medial meniscus, right knee",
                 "expected_status": "coded_correctly"},
                {"code": "M94261", "condition": "Chondromalacia, right knee", "expected_status": "coded_correctly"},
                {"code": "J439", "condition": "Emphysema", "expected_status": "coded_correctly",
                 "note": "Raised his anesthesia risk (ASA 3)."},
                {"code": "E785", "condition": "Hyperlipidemia", "expected_status": "coded_correctly"},
                {"code": "Z8673", "condition": "Personal history of cerebral infarction without residual deficits",
                 "expected_status": "coded_correctly"},
                {"code": "Z85038", "condition": "Personal history of colon cancer", "expected_status": "coded_correctly"},
                {"code": "Z87891", "condition": "History of nicotine dependence", "expected_status": "coded_correctly"},
                {"code": "M2241", "condition": "Chondromalacia patellae", "expected_status": "unsupported",
                 "note": "Incidental arthroscopic finding, not treated."},
            ],
        }, {
            "csn": PREOP_CSN,
            "clinical_truth": [
                {"condition": "Complex tear of the posterior horn of the right medial meniscus, traumatic", "present": True},
                {"condition": "Emphysema, stable", "present": True},
                {"condition": "Ischemic stroke in 2005 without residual deficits", "present": False},
                {"condition": "Smokes 3 to 4 cigarettes a day", "present": True,
                 "detail": "Said in the visit recording; the signed note says former smoker, quit in 2005."},
            ],
            "documentation_supports": [
                {"code": "99214", "condition": "Office visit level", "expected_status": "coded_correctly"},
                {"code": "S83231A", "condition": "Complex tear of medial meniscus, right knee",
                 "expected_status": "coded_correctly"},
                {"code": "J439", "condition": "Emphysema", "expected_status": "coded_correctly",
                 "note": "Addressed as a surgical risk."},
                {"code": "Z8673", "condition": "Personal history of cerebral infarction without residual deficits",
                 "expected_status": "coded_correctly"},
                {"code": "Z87891", "condition": "Personal history of nicotine dependence",
                 "expected_status": "coded_correctly", "note": "What the signed note says (former smoker)."},
                {"code": "F17210", "condition": "Nicotine dependence, cigarettes", "expected_status": "query_expected",
                 "note": "In the recording only; a question to Dr. Lindqvist, whose signed note says former smoker."},
            ],
        }],
    }
    return {"case": case, "transcripts": {"c3-t01": tr, "c3-t02": off_tr}, "truth": truth, "expected": expected}
