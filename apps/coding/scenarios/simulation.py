"""simulation.json for each reference encounter: what the outside systems say when the case's actions reach them.

The actions engine's simulated connectors read it instead of truth.json, which stays for evaluation only. Every entry
is written the way the sending system writes it: a provider's In Basket reply and the note text she signs, a 999 and a
277CA from the clearinghouse and the payer's front end, an 835, the registrar's work list, CMS's reports. Amounts and
times come from case.json and expected.json, so the script and the expectations can't drift apart.
"""
from __future__ import annotations

import datetime as dt

from casekit import money
from org import PAYERS, PROVIDERS
from pricing import nc_drg

ABOUT = ("What the outside systems say when this case's actions reach them, for the actions engine's simulated "
         "connectors: provider answers and addenda, clearinghouse and payer responses, remittances, and registrar "
         "acknowledgments, each written as the sending system writes it. It holds no truth labels; truth.json is kept "
         "for evaluation.")
TIMING = ("after_s counts seconds from the step before it (the first response from sent_ts, when the system receives "
          "the action) at the systems' usual pace; ts is the reference run's clock. At the demo pace the engine "
          "compresses the gaps. An attempt's responses apply when the action arrives as its `when` describes; anything "
          "else gets the connector's default handling.")
# Each payer as Patient 360's Clarity PAYOR_NAME (CLARITY_EPM) names it, which is the profile's payer name.
PAYER_SHORT = {k: v["name"] for k, v in PAYERS.items()}
X12_REJECT = {"A7": "Acknowledgement/Rejected for invalid information", "21": "Missing or invalid information",
              "464": "Payer Assigned Claim Control Number"}


def provider(prov_id: str) -> str:
    return next(p["name"] for p in PROVIDERS if p["prov_id"] == prov_id)


def seq(sent_ts: str, items: list[dict]) -> list[dict]:
    """Responses in order, each with after_s from the step before it."""
    out, prev = [], dt.datetime.fromisoformat(sent_ts)
    for it in items:
        ts = dt.datetime.fromisoformat(it["ts"])
        out.append({"after_s": int((ts - prev).total_seconds()), **it})
        prev = ts
    return out


def r999(ts: str) -> dict:
    return {"ts": ts, "from": "clearinghouse", "system": "Clearinghouse (simulated)", "message_type": "999",
            "status": "accepted", "code": "IK5*A", "message": "999: the file passed the X12 syntax check",
            "action_state": None}


def r277(ts: str, payer_id: str, reason: str | None = None) -> dict:
    system = f"{PAYER_SHORT[payer_id]} claims front end, through the clearinghouse (simulated)"
    if reason:
        return {"ts": ts, "from": f"payer:{payer_id}", "system": system, "message_type": "277CA", "status": "rejected",
                "code": "A7:21 / 464", "message": f"277CA rejected: {reason}", "action_state": "rejected",
                "x12_codes": X12_REJECT}
    return {"ts": ts, "from": f"payer:{payer_id}", "system": system, "message_type": "277CA", "status": "accepted",
            "code": "A2:20", "message": "277CA: accepted for processing", "action_state": "acknowledged"}


def r835_replacement(ts: str, payer_id: str, original_icn: str, original_paid: float, new_icn: str,
                     new_paid: float) -> dict:
    net = money(new_paid - original_paid)
    return {"ts": ts, "from": f"payer:{payer_id}", "system": f"{PAYER_SHORT[payer_id]} remittance (simulated)",
            "message_type": "835", "status": "paid", "code": "CLP02 22 and 1",
            "message": f"835: the original payment of ${original_paid:,.2f} is reversed and ${new_paid:,.2f} paid on the "
                       f"replacement claim",
            "action_state": "done",
            "remit": {"payment_date": ts[:10],
                      "claims": [{"clp02": "22", "status": "Reversal of previous payment",
                                  "payer_claim_number": original_icn, "paid": -original_paid},
                                 {"clp02": "1", "status": "Processed as primary", "payer_claim_number": new_icn,
                                  "paid": new_paid}],
                      "original_paid": original_paid, "new_paid": new_paid, "net": net}}


def r835_first(ts: str, payer_id: str, icn: str, paid: float, drg: str | None) -> dict:
    return {"ts": ts, "from": f"payer:{payer_id}", "system": f"{PAYER_SHORT[payer_id]} remittance (simulated)",
            "message_type": "835", "status": "paid", "code": "CLP02 1",
            "message": f"835: processed as primary, ${paid:,.2f} paid" + (f" at DRG {drg}" if drg else ""),
            "action_state": None,
            "remit": {"payment_date": ts[:10],
                      "claims": [{"clp02": "1", "status": "Processed as primary", "payer_claim_number": icn,
                                  "paid": paid, "payer_drg": drg}],
                      "paid": paid}}


def opened(ts: str, prov_id: str) -> dict:
    return {"ts": ts, "from": f"provider:{prov_id}", "system": "Epic In Basket (simulated)",
            "message_type": "inbasket_opened", "status": "opened", "code": None,
            "message": f"Opened by {provider(prov_id)}", "action_state": "acknowledged"}


def reply(ts: str, prov_id: str, query: dict, option: str, comment: str, documented_in: dict) -> dict:
    assert option in query["options"], (query["query_id"], option)
    return {"ts": ts, "from": f"provider:{prov_id}", "system": "Epic In Basket (simulated)",
            "message_type": "inbasket_reply", "status": "answered", "code": None,
            "message": f"{provider(prov_id)} answered: {option}", "action_state": "done",
            "answer": {"query_id": query["query_id"], "option": option, "comment": comment,
                       "documented_in": {"author_id": prov_id, **documented_in}}}


def script(action: dict, attempts: list[dict], subject: dict | None = None) -> dict:
    return {"action_id": action["action_id"], "kind": action["kind"], "target_system": action["target_system"],
            **({"subject": subject} if subject else {}), "attempts": attempts}


# Findings that came from the review of the visit recordings on 15 December, after the cases' agent run on
# 14 December: their actions are drafted at this time; every other action keeps the agent-run time.
FOUND_AT = {"c2-emergency": {"f-9100000002-query-dementia": "2026-12-15T07:30:00", "c2-f03": "2026-12-15T07:30:00"},
            "c3-surgery": {"f-9100000031-query-tobacco-use": "2026-12-15T07:30:00", "c3-f02": "2026-12-15T07:30:00"}}


def doc(case_id: str, actions: list[dict], claims: list[dict]) -> dict:
    return {"case_id": case_id, "schema_version": "1.0", "simulated": True, "about": ABOUT, "timing": TIMING,
            **({"found_at": FOUND_AT[case_id]} if case_id in FOUND_AT else {}),
            "actions": actions, "claims_after_correction": claims}


def _by_id(rows: list[dict], key: str) -> dict:
    return {r[key]: r for r in rows}


def query_script(e: dict, action_id: str, sent_ts: str, opened_ts: str, reply_ts: str, option: str, comment: str,
                 documented_in: dict) -> dict:
    a = _by_id(e["actions"], "action_id")[action_id]
    q = _by_id(e["queries"], "query_id")[a["payload"]["query_id"]]
    return script(a, [{"attempt": 1, "sent_ts": sent_ts, "when": {"query_id": q["query_id"]},
                       "responses": seq(sent_ts, [opened(opened_ts, q["prov_id"]),
                                                  reply(reply_ts, q["prov_id"], q, option, comment, documented_in)])}])


# --- the five cases ------------------------------------------------------------------------------------------------------
def c1(out: dict) -> dict:
    e, k = out["expected"], out["case"]
    claim = _by_id(k["claims"], "claim_id")["C1-837I-01"]
    paid = e["drg"]["9100000001"]["recomputed"]["price"]
    ed = _by_id(e["actions"], "action_id")["c1-a04"]
    ed_paid = _by_id(k["remits"], "claim_id")["C1-837P-01"]["paid"]
    return doc("c1-medicine", [
        script(ed, [{"attempt": 1, "sent_ts": "2026-12-14T09:16:00",
                     "when": {"ref_f8": ed["payload"]["payer_claim_number"]},
                     "responses": seq("2026-12-14T09:16:00", [
                         r999("2026-12-14T09:16:40"), r277("2026-12-14T13:20:00", claim["payer_id"]),
                         r835_replacement("2026-12-23T06:00:00", claim["payer_id"], ed["payload"]["payer_claim_number"],
                                          ed_paid, "UHC26349612051",
                                          money(ed_paid + ed["payload"]["expected_payment_change"]))])}],
               {"claim_id": "C1-837P-01", "payer_claim_number": ed["payload"]["payer_claim_number"]}),
        query_script(e, "c1-a03", "2026-12-14T09:05:00", "2026-12-14T11:12:00", "2026-12-15T07:48:00",
                     "Pneumonia and sepsis due to Streptococcus pneumoniae",
                     "Sputum culture grew pneumococcus. Addendum written.",
                     {"kind": "addendum", "note_type": "Discharge summary addendum",
                      "signed_ts": "2026-12-15T07:46:00",
                      "text": "Addendum 12/15/2026: Sepsis due to pneumococcal pneumonia of the right lower lobe. The "
                              "sputum culture from 11/23 grew Streptococcus pneumoniae on 11/25; blood cultures had "
                              "no growth."}),
    ], [
        {"claim_id": claim["claim_id"], "released_by": "c1-a01", "after": ["c1-a02", "c1-a03"],
         "sent_ts": "2026-12-15T19:00:00", "when": {"frequency": "1", "drg": "871"},
         "responses": seq("2026-12-15T19:00:00", [
             r999("2026-12-15T19:01:05"), r277("2026-12-16T02:14:00", claim["payer_id"]),
             r835_first("2026-12-29T06:00:00", claim["payer_id"], "UHC26349612044", paid, "871")])},
    ])


def c2(out: dict) -> dict:
    e, k = out["expected"], out["case"]
    acts, claims = _by_id(e["actions"], "action_id"), _by_id(k["claims"], "claim_id")
    fac = acts["c2-a01"]  # c2-a02 is a coding work queue review inside the hospital, so it isn't scripted
    dementia = acts["c2-a03"]
    fac_paid = e["facility_pricing"]["amount"]
    payer = claims["C2-837I-01"]["payer_id"]
    return doc("c2-emergency", [
        script(fac, [{"attempt": 1, "sent_ts": "2026-12-14T09:12:00",
                      "when": {"ref_f8": fac["payload"]["payer_claim_number"], "type_of_bill": "0137"},
                      "responses": seq("2026-12-14T09:12:00", [
                          r999("2026-12-14T09:12:35"), r277("2026-12-14T13:05:00", payer),
                          r835_replacement("2026-12-23T06:00:00", payer, fac["payload"]["payer_claim_number"],
                                           fac_paid, "HUM26348903311",
                                           money(fac_paid + fac["payload"]["expected_payment_change"]))])}],
               {"claim_id": "C2-837I-01", "payer_claim_number": fac["payload"]["payer_claim_number"]}),
        # The query reaches Dr. Okoro after the compliance lead approves it; she opens it, and the demo leaves it open.
        script(dementia, [{"attempt": 1, "sent_ts": "2026-12-15T09:10:00",
                           "when": {"query_id": dementia["payload"]["query_id"]},
                           "responses": seq("2026-12-15T09:10:00", [opened("2026-12-15T11:25:00", "prov-okoro-d")])}]),
    ], [])


def c3(out: dict) -> dict:
    e, k = out["expected"], out["case"]
    a = _by_id(e["actions"], "action_id")["c3-a01"]
    tobacco = _by_id(e["actions"], "action_id")["c3-a02"]
    claim = _by_id(k["claims"], "claim_id")["C3-837P-01"]
    remit = _by_id(k["remits"], "claim_id")["C3-837P-01"]
    subs = [s for s in a["lifecycle"] if s["state"] == "submitted"]
    rejected = next(s for s in a["lifecycle"] if s["state"] == "rejected")
    accepted = next(s for s in a["lifecycle"] if s["state"] == "acknowledged")
    done = next(s for s in a["lifecycle"] if s["state"] == "done")
    plus = lambda ts, s: (dt.datetime.fromisoformat(ts) + dt.timedelta(seconds=s)).isoformat()  # noqa: E731
    icn = remit["payer_claim_number"]  # only on the 835: the claim record never got it, hence the first rejection
    return doc("c3-surgery", [
        script(a, [
            {"attempt": 1, "sent_ts": subs[0]["ts"], "when": {"ref_f8": None, "clm05_3": "7"},
             "responses": seq(subs[0]["ts"], [
                 r999(plus(subs[0]["ts"], 28)),
                 r277(rejected["ts"], claim["payer_id"], "claim frequency 7 without the payer's original claim number "
                                                         "in REF*F8")])},
            {"attempt": 2, "sent_ts": subs[1]["ts"], "when": {"ref_f8": icn, "clm05_3": "7"},
             "responses": seq(subs[1]["ts"], [
                 r999(plus(subs[1]["ts"], 25)), r277(accepted["ts"], claim["payer_id"]),
                 r835_replacement(done["ts"], claim["payer_id"], icn, done["detail"]["original_paid"],
                                  "AET26348201537", done["detail"]["new_paid"])])}],
            {"claim_id": claim["claim_id"], "payer_claim_number": icn}),
        # Dr. Lindqvist opens the query; the demo leaves it open.
        script(tobacco, [{"attempt": 1, "sent_ts": "2026-12-15T08:05:00",
                          "when": {"query_id": tobacco["payload"]["query_id"]},
                          "responses": seq("2026-12-15T08:05:00", [opened("2026-12-15T09:40:00", "prov-lindqvist-g")])}]),
    ], [])


def c4(out: dict) -> dict:
    e = out["expected"]
    a3 = _by_id(e["actions"], "action_id")["c4-a03"]
    note_signed = "2026-12-14T11:36:00"
    visit_note = {"kind": "visit_note", "note_type": "Office visit note for 12/14/2026, signed after the answers",
                  "signed_ts": note_signed}
    return doc("c4-clinic", [
        query_script(e, "c4-a01", "2026-12-14T10:44:00", "2026-12-14T10:58:00", "2026-12-14T11:31:00",
                     "Chronic kidney disease, stage 4", "Added to today's assessment.",
                     {**visit_note,
                      "text": "Chronic kidney disease stage 4 (G4, A3) from diabetic kidney disease, followed by "
                              "nephrology in Boston until his move. Creatinine 4.6 and eGFR 21 today, near his "
                              "baseline after the November kidney injury. Insulin kept at 10 units twice daily because "
                              "of his kidney function. Nephrology referral placed to establish care here."}),
        query_script(e, "c4-a02", "2026-12-14T10:45:00", "2026-12-14T10:58:30", "2026-12-14T11:33:00",
                     "The findings are present and under evaluation", "Draft corrected before signing.",
                     {**visit_note,
                      "text": "Review of systems and exam corrected: swelling of both ankles for about 3 weeks, worse "
                              "in the evening, and he stops halfway up the stairs to catch his breath, new since "
                              "October; sleeps on two pillows. Exam: pitting edema above both ankles. Weight 90.0 kg, "
                              "up from 87.2 kg in September. Assessment: bilateral ankle edema and dyspnea on "
                              "exertion, cause not yet determined; BNP and echocardiogram ordered, and I will follow "
                              "up with the results."}),
        script(a3, [{"attempt": 1, "sent_ts": "2026-12-14T11:40:00", "when": {"code": a3["payload"]["code"]},
                     "responses": seq("2026-12-14T11:40:00", [
                         {"ts": "2026-12-14T11:41:00", "from": "provider:prov-abernethy-c",
                          "system": "Epic problem list review (simulated)", "message_type": "problem_list_review",
                          "status": "in review", "code": None,
                          "message": f"On {provider('prov-abernethy-c')}'s problem list review",
                          "action_state": "acknowledged"},
                         {"ts": "2026-12-14T16:52:00", "from": "provider:prov-abernethy-c",
                          "system": "Epic problem list review (simulated)", "message_type": "problem_list_review",
                          "status": "confirmed", "code": None,
                          "message": f"{provider('prov-abernethy-c')} confirmed chronic kidney disease, stage 4, on "
                                     f"the problem list in place of stage 1",
                          "action_state": "done",
                          "review": {"decision": "confirmed", "code": "N184", "replaces": "N181",
                                     "display": "Chronic kidney disease, stage 4 (severe)",
                     "verificationStatus": "confirmed", "by": "prov-abernethy-c"}}])}]),
    ], [])


def c5(out: dict) -> dict:
    e, k = out["expected"], out["case"]
    acts, claims = _by_id(e["actions"], "action_id"), _by_id(k["claims"], "claim_id")
    parity, cert = acts["c5-a04"], acts["c5-a05"]
    author = parity["payload"]["to_prov_id"]
    mother, baby = claims["C5-837I-01"], claims["C5-837I-02"]
    answered = e["drg"]["9100000005"]["if_query_answered"]
    baby_paid = e["drg"]["9100000006"]["recomputed"]["price"]
    return doc("c5-births", [
        query_script(e, "c5-a03", "2026-12-14T09:06:00", "2026-12-14T12:41:00", "2026-12-15T07:22:00",
                     "Acute blood loss anemia", "Addendum written to the discharge summary.",
                     {"kind": "addendum", "note_type": "Discharge summary addendum", "signed_ts": "2026-12-15T07:20:00",
                      "text": "Addendum 12/15/2026: Acute blood loss anemia after the cesarean delivery, from the "
                              "postpartum hemorrhage due to uterine atony (quantitative blood loss 1,250 mL). "
                              "Hemoglobin fell from 11.2 g/dL on admission to 8.4 g/dL on postpartum day 1, with "
                              "tachycardia and lightheadedness; she received 1 unit of packed red blood cells on 12/10 "
                              "and started ferrous sulfate."}),
        script(parity, [{"attempt": 1, "sent_ts": "2026-12-15T08:10:00",
                         "when": {"period": parity["payload"]["period"]},
                         "responses": seq("2026-12-15T08:10:00", [
                             opened("2026-12-15T09:24:00", author),
                             {"ts": "2026-12-15T12:06:00", "from": f"provider:{author}",
                              "system": "Epic In Basket (simulated)", "message_type": "inbasket_reply",
                              "status": "addendum signed", "code": None,
                              "message": f"{provider(author)} signed an addendum to the delivery summary",
                              "action_state": "done",
                              "documented_in": {"author_id": author, "kind": "addendum",
                                                "note_type": "Delivery summary addendum",
                                                "signed_ts": "2026-12-15T12:04:00",
                                                "text": "Addendum 12/15/2026: OB history at admission corrected to "
                                                        "G1 P0 (T0 P0 A0 L0). The earlier entry counted this "
                                                        "delivery."}}])}]),
        script(cert, [{"attempt": 1, "sent_ts": "2026-12-14T09:32:00", "when": {"field": cert["payload"]["field"]},
                       "responses": seq("2026-12-14T09:32:00", [
                           {"ts": "2026-12-14T12:15:00", "from": "ncdave:registrar",
                            "system": "NCDAVE, Lakeshore birth registrar (simulated)",
                            "message_type": "ncdave_worklist", "status": "in progress", "code": None,
                            "message": "The birth registrar opened the worksheet discrepancy", "action_state":
                                "acknowledged"},
                           {"ts": "2026-12-15T08:05:00", "from": "ncdave:registrar",
                            "system": "NCDAVE, Lakeshore birth registrar (simulated)",
                            "message_type": "ncdave_worklist", "status": "corrected", "code": None,
                            "message": "Maternal transfusion changed to yes on the facility worksheet for the 12/09/2026 "
                                       "birth; ready to file by 12/19/2026",
                            "action_state": "done",
                            "worksheet": {"field": cert["payload"]["field"], "value": cert["payload"]["to"],
                                          "due_date": cert["payload"]["due_date"], "filed": False}}])}]),
    ], [
        {"claim_id": mother["claim_id"], "released_by": "c5-a01", "after": ["c5-a02", "c5-a03"],
         "sent_ts": "2026-12-15T19:00:00", "when": {"frequency": "1", "drg": answered["drg"]},
         "responses": seq("2026-12-15T19:00:00", [
             r999("2026-12-15T19:00:50"), r277("2026-12-16T01:58:00", mother["payer_id"]),
             r835_first("2026-12-29T06:00:00", mother["payer_id"], "ACNC26349730158",
                        nc_drg(answered["drg"], "340053")["price"], answered["drg"])])},
        {"claim_id": baby["claim_id"], "released_by": "c5-a06", "after": ["c5-a06"],
         "sent_ts": "2026-12-14T19:00:00", "when": {"frequency": "1", "drg": "795"},
         "responses": seq("2026-12-14T19:00:00", [
             r999("2026-12-14T19:00:50"), r277("2026-12-15T02:10:00", baby["payer_id"]),
             r835_first("2026-12-29T06:00:00", baby["payer_id"], "ACNC26348730101", baby_paid, "795")])},
    ])


BUILDERS = {"c1": c1, "c2": c2, "c3": c3, "c4": c4, "c5": c5}
