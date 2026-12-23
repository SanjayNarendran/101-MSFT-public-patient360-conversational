"""The messages the simulated connectors exchange, written the way the real interfaces shape them (abridged):
X12 837P/837I with 999 and 277CA answers, an HL7 v2 DFT^P03 charge transaction, a FHIR Condition for the problem list,
a QRDA I submission summary for CMS HQR and an NCDAVE registrar task. They are shown in receipts; nothing is sent
anywhere.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json

from ccc.refdata import dotted

PLACE_OF_SERVICE = {"inpatient": "21", "obstetric_inpatient": "21", "newborn": "21", "observation": "22",
                    "outpatient_surgery": "22", "emergency": "23", "clinic": "11"}


def control(*parts: str) -> str:
    return str(int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16) % 10**9).zfill(9)


def x12_837(kind: str, claim_id: str, frequency: str, billed: float, dx: list[str], lines: list[dict],
            ref_f8: str | None, setting: str, type_of_bill: str | None, when: dt.datetime, payer_id: str | None,
            payer_name: str | None = None, place_of_service: str | None = None) -> str:
    """An abridged 837P or 837I claim: the segments a replacement or void turns on (CLM05-3 and REF*F8). The payer
    (NM1*PR) is named as on the original claim, with its id. An 837P's CLM05-1 is the claim's place of service (else
    the setting's), and a line performed somewhere else carries its own in SV105."""
    st = control(claim_id, frequency, when.isoformat())[-4:]
    pos = None
    if kind == "837I":
        tob = type_of_bill or "0131"
        clm05 = f"{tob[1:3]}:A:{frequency}"
        version = "005010X223A2"
    else:
        pos = str(place_of_service or PLACE_OF_SERVICE.get(setting, "11"))
        clm05 = f"{pos}:B:{frequency}"
        version = "005010X222A1"
    seg = [f"ST*837*{st}*{version}~", f"BHT*0019*00*{claim_id}*{when:%Y%m%d}*{when:%H%M}*CH~",
           f"NM1*PR*2*{(payer_name or payer_id or 'PAYER').upper()}*****PI*{(payer_id or 'PAYER').upper()}~",
           f"CLM*{claim_id}*{billed:.2f}***{clm05}*Y*A*Y*Y~"]
    if ref_f8:
        seg.append(f"REF*F8*{ref_f8}~")
    if dx:
        first = "ABK" if kind == "837P" else "ABK"
        hi = [f"{first}:{dx[0]}"] + [f"ABF:{d}" for d in dx[1:12]]
        seg.append("HI*" + "*".join(hi) + "~")
    for i, ln in enumerate(lines, 1):
        mods = ":".join(ln.get("modifiers") or [])
        code = f"HC:{ln['code']}" + (f":{mods}" if mods else "")
        pointers = ":".join(str(dx.index(d) + 1) for d in (ln.get("dx") or [])[:4] if d in dx) or "1"
        seg.append(f"LX*{i}~")
        if kind == "837I":
            seg.append(f"SV2*{ln.get('revenue_code') or '0360'}*{code}*{float(ln.get('charge') or 0):.2f}*UN*"
                       f"{ln.get('units') or 1}~")
        else:
            seg.append(f"SV1*{code}*{float(ln.get('charge') or 0):.2f}*UN*{ln.get('units') or 1}*"
                       f"{_line_place(ln, pos)}**{pointers}~")
    seg.append(f"SE*{len(seg) + 1}*{st}~")
    return "\n".join(seg)


def _line_place(ln: dict, pos: str | None) -> str:
    """SV105: the line's place of service when it isn't the claim's."""
    mine = str(ln.get("place_of_service") or "")
    return mine if mine and mine != pos else ""


def place_x12(x12: str, pos: str, lines: list[dict]) -> str:
    """An 837P written before it carried its lines' place of service, with CLM05-1 and each SV1's SV105 set the way
    x12_837 sets them now (the i-th SV1 is the i-th line)."""
    out, i = [], 0
    for seg in x12.split("\n"):
        el = seg.rstrip("~").split("*")
        if el[0] == "CLM" and len(el) > 5 and ":B:" in el[5]:
            el[5] = pos + el[5][el[5].index(":"):]
            seg = "*".join(el) + "~"
        elif el[0] == "SV1" and len(el) >= 8:
            el[5] = _line_place(lines[i] if i < len(lines) else {}, pos)
            seg = "*".join(el) + "~"
            i += 1
        out.append(seg)
    return "\n".join(out)


def x12_999(accepted: bool, set_control: str, error: str | None = None) -> str:
    if accepted:
        return f"AK1*HC*{set_control}*005010X222A1~\nAK2*837*{set_control[-4:]}~\nIK5*A~\nAK9*A*1*1*1~"
    return (f"AK1*HC*{set_control}*005010X222A1~\nAK2*837*{set_control[-4:]}~\nIK3*CLM*1**8~\n"
            f"IK4*5*1332*7*{error or ''}~\nIK5*R*5~\nAK9*R*1*1*0~")


def x12_277ca(claim_id: str, stc: str, when: dt.datetime, payer_claim_number: str | None) -> str:
    seg = [f"ST*277*{control(claim_id, stc)[-4:]}*005010X214~", f"BHT*0085*08*{claim_id}*{when:%Y%m%d}*{when:%H%M}*TH~",
           f"TRN*2*{claim_id}~", f"STC*{stc}*{when:%Y%m%d}*WQ~"]
    if payer_claim_number:
        seg.append(f"REF*1K*{payer_claim_number}~")
    seg.append(f"SE*{len(seg) + 1}*0001~")
    return "\n".join(seg)


def hl7_dft(charge: dict, credit: dict | None, debit: dict | None, mrn: str, csn: str, when: dt.datetime) -> str:
    """HL7 v2 DFT^P03: a credit for the charge as posted and a debit for the corrected one."""
    ctl = control(charge.get("charge_id") or "", when.isoformat())
    seg = [f"MSH|^~\\&|CCC|CODING|EPIC|CHARGE_ROUTER|{when:%Y%m%d%H%M%S}||DFT^P03|{ctl}|P|2.5.1",
           f"EVN|P03|{when:%Y%m%d%H%M%S}", f"PID|1||{mrn}^^^MRN", f"PV1|1||||||||||||||||||{csn}"]
    n = 0
    for sign, line in (("-", credit), ("", debit)):
        if not line:
            continue
        n += 1
        mods = "~".join(line.get("modifiers") or [])
        seg.append(f"FT1|{n}|||{line.get('dos') or ''}||{'CR' if sign else 'CG'}|{line['code']}^^CPT|||"
                   f"{sign}{line.get('units') or 1}|||||||||||{mods}|{line.get('prov_id') or ''}|"
                   f"{sign}{float(line.get('amount') or 0):.2f}")
    return "\r".join(seg)


def hl7_dft_lines(csn: str, mrn: str, lines: list[dict], when: dt.datetime, credit: list[dict] | None = None) -> str:
    """HL7 v2 DFT^P03 with one FT1 per service line: charges posted (CG), or credited back (CR) when reversed."""
    ctl = control(csn, "lines", when.isoformat())
    seg = [f"MSH|^~\\&|CCC|CODING|EPIC|CHARGE_ROUTER|{when:%Y%m%d%H%M%S}||DFT^P03|{ctl}|P|2.5.1",
           f"EVN|P03|{when:%Y%m%d%H%M%S}", f"PID|1||{mrn}^^^MRN", f"PV1|1||||||||||||||||||{csn}"]
    rows = [("-", ln) for ln in credit or []] + [("", ln) for ln in lines]
    for n, (sign, ln) in enumerate(rows, 1):
        mods = "~".join(ln.get("modifiers") or [])
        amount = f"{sign}{float(ln['amount']):.2f}" if ln.get("amount") is not None else ""
        seg.append(f"FT1|{n}|||{ln.get('dos') or ''}||{'CR' if sign else 'CG'}|{ln['code']}^^CPT|||"
                   f"{sign}{ln.get('units') or 1}|||||||||||{mods}|{ln.get('prov_id') or ''}|{amount}")
    return "\r".join(seg)


def fhir_condition(pat_id: str, code: str, label: str, recorder: str | None, note: str, when: dt.datetime) -> dict:
    return {
        "resourceType": "Condition",
        "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                                       "code": "active"}]},
        "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                                           "code": "unconfirmed"}]},
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-category",
                                  "code": "problem-list-item"}]}],
        "code": {"coding": [{"system": "http://hl7.org/fhir/sid/icd-10-cm", "code": dotted(code), "display": label}],
                 "text": label},
        "subject": {"reference": f"Patient/{pat_id}"},
        "recordedDate": when.isoformat(),
        **({"asserter": {"display": recorder}} if recorder else {}),
        "note": [{"text": note}],
    }


def qrda_summary(mrn: str, csn: str, measures: list[str], period: str, element: str, before, after,
                 when: dt.datetime) -> dict:
    return {"document": "QRDA Category I (one patient)", "program": "Hospital IQR, eCQM", "period": period,
            "measures": measures, "patient": {"mrn": mrn}, "encounter": csn,
            "corrected_element": {"element": element, "before": before, "after": after},
            "file": f"QRDA1-{csn}-{when:%Y%m%d%H%M}.xml"}


def ncdave_task(baby_name: str, baby_csn: str, field_label: str, before, after, due: str, evidence: list[str]) -> dict:
    return {"system": "NC Database Application for Vital Events (NCDAVE)", "work_list": "Facility worksheet discrepancies",
            "record": "Certificate of live birth, facility worksheet", "child": baby_name, "encounter": baby_csn,
            "item": field_label, "worksheet_value": before, "chart_value": after, "due": due, "evidence": evidence}


def short_json(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)
