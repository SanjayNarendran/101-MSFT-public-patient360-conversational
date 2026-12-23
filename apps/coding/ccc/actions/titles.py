"""Titles for the flight strips (owner E2): one plain line of 90 characters or fewer per action, conditions named in
words, worked out when an action is served from its kind and payload (no rebuild). The full summary stays with the
action and its receipt.

    titles.load_labels(con, titles.codes_for(actions))   # one query for the code labels a page needs
    titles.title(action, hospital="Pinecrest")             # "Hold Pinecrest's facility claim until 4 coding additions ..."

Diagnosis codes become words from the ICD-10-CM tables (a short list of everyday names first, then the official label
trimmed of "unspecified" and similar tails). Procedure and visit codes stay codes: their descriptors are licensed.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable

from ccc import db
from ccc.actions import plain

LIMIT = 90

# Everyday names for diagnoses the department sees most, where the official label reads long.
SHORT = {
    "R6520": "severe sepsis", "R6521": "septic shock", "A419": "sepsis", "A403": "pneumococcal sepsis",
    "A4151": "E. coli sepsis", "J189": "pneumonia", "J13": "pneumococcal pneumonia", "J155": "E. coli pneumonia",
    "N179": "kidney failure", "R0902": "hypoxemia", "G9341": "metabolic encephalopathy",
    "G9340": "encephalopathy", "D62": "acute blood loss anemia", "O9081": "anemia after delivery",
    "O721": "postpartum hemorrhage", "O1414": "severe preeclampsia", "O1413": "severe preeclampsia",
    "O621": "uterine inertia", "E43": "severe malnutrition", "E440": "moderate malnutrition",
    "E441": "mild malnutrition", "E871": "hyponatremia", "J9601": "acute respiratory failure with hypoxia",
    "J9602": "acute respiratory failure with hypercapnia", "J9600": "acute respiratory failure",
    "J9690": "respiratory failure", "I4891": "atrial fibrillation", "N1831": "chronic kidney disease stage 3a",
    "N1832": "chronic kidney disease stage 3b", "E1122": "diabetic kidney disease", "I129": "hypertensive kidney disease",
    "I10": "hypertension", "E119": "type 2 diabetes", "E669": "obesity", "E6601": "severe obesity",
    "R509": "fever", "R051": "acute cough", "R918": "abnormal lung imaging", "R0602": "shortness of breath",
    "R4182": "altered mental status", "F05": "delirium", "I5033": "acute on chronic diastolic heart failure",
    "I5023": "acute on chronic systolic heart failure", "I5032": "chronic diastolic heart failure",
    "I5022": "chronic systolic heart failure", "J449": "COPD", "Z3800": "vaginal birth", "Z3801": "cesarean birth",
}
SETTING = {"inpatient": "inpatient", "emergency": "ED", "observation": "observation", "outpatient_surgery":
           "outpatient surgery", "outpatient": "outpatient", "clinic": "office", "obstetric_inpatient": "delivery",
           "newborn": "newborn"}
DENIALS = {"clinical_validation": "clinical validation", "medical_necessity": "medical necessity",
           "level_of_care": "level of care", "drg_downgrade": "DRG downgrade", "authorization": "authorization",
           "timely_filing": "timely filing", "coding": "coding", "duplicate": "duplicate claim"}
QUERY_TITLES = {
    "organism": "Ask {dr} which organism the culture results show",
    "blood_loss_anemia": "Ask {dr} about the hemoglobin drop{after}",
    "ckd_stage": "Ask {dr} to document the kidney diagnosis assessed {when}",
    "aki": "Ask {dr} about the creatinine rise during the stay",
    "encephalopathy": "Ask {dr} about the change in mental status",
    "respiratory_failure": "Ask {dr} about the low oxygen levels during the stay",
    "malnutrition": "Ask {dr} about the weight loss and low intake",
    "heart_failure": "Ask {dr} about the swelling and breathlessness",
    "hyponatremia": "Ask {dr} about the low sodium",
    "weight": "Ask {dr} about the body mass index",
    "documentation_conflict": "Ask {dr} to check the draft note against the {recording}",
    "tobacco_use": "Ask {dr} about tobacco use",
    "cognitive_status": "Ask {dr} about cognitive status",
}
GLOBAL_OB = re.compile(r"^59[4-6]\d\d$")
DR = re.compile(r"\bDr\. [A-Z][A-Za-z]+(?:[-'\u2019][A-Z][A-Za-z]+)*")
ICD = re.compile(r"\b[A-TV-Z]\d{2}(?:\.[0-9A-Z]{1,4})?\b")
VISITS = (("9928", "ED visit"), ("9922", "admission visit"), ("9923", "hospital visit"), ("9923", "hospital visit"),
          ("9920", "office visit"), ("9921", "office visit"), ("9924", "consult"), ("9929", "critical care visit"))
_LABELS: dict[str, str] = {}
HOSPITALS: dict[str, str] = {}


def _code(c: Any) -> str:
    return str(c.get("code") if isinstance(c, dict) else c or "").replace(".", "").upper()


def dot(code: str) -> str:
    c = _code(code)
    return f"{c[:3]}.{c[3:]}" if len(c) > 3 and c[0].isalpha() and c[1:3].isdigit() else c


def shorten(label: str) -> str:
    """An official diagnosis label as words a strip can carry."""
    s = re.sub(r"\s*\([^)]*\)", "", label or "")
    s = re.sub(r",\s*unspecified[^,]*", "", s, flags=re.I)
    s = re.sub(r"^unspecified\s+", "", s, flags=re.I)
    s = re.sub(r"\s+without\b.*$", "", s, flags=re.I)
    s = re.sub(r",\s*(initial|subsequent) encounter.*$", "", s, flags=re.I)
    s = re.sub(r",?\s*not elsewhere classified", "", s, flags=re.I)
    s = re.sub(r"\s+due to excess calories", "", s, flags=re.I)
    s = s.replace("diabetes mellitus", "diabetes").replace("Diabetes mellitus", "Diabetes")
    s = s.replace("combined systolic and diastolic", "combined")
    s = re.sub(r"\s+", " ", s).strip(" ,")
    return s[:1].lower() + s[1:] if s[1:2].islower() else s


def words(code: Any, labels: dict | None = None) -> str:
    c = _code(code)
    if c in SHORT:
        return SHORT[c]
    label = (labels or {}).get(c) or _LABELS.get(c)
    return shorten(label) if label else dot(c)


def and_list(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _conds(codes: list, labels: dict | None, room: int) -> str:
    """The conditions in words, as many as fit in `room` characters ("and 2 more" for the rest)."""
    names = list(dict.fromkeys(words(c, labels) for c in codes))
    for k in range(len(names), 0, -1):
        text = and_list(names[:k] + ([f"{len(names) - k} more"] if k < len(names) else []))
        if len(text) <= room or k == 1:
            return text
    return ""


def _possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _doctor(a: dict) -> str | None:
    m = DR.search(a.get("summary") or "")
    if m:
        return m.group(0)
    p = a.get("payload") or {}
    name = ((p.get("query") or {}).get("to") or {}).get("name") or (p.get("clinician") or {}).get("name") or ""
    last = name.split(",")[0].split()[-1] if name.strip() else ""
    return f"Dr. {last}" if last else None


def _money(a: dict) -> tuple[str, str] | None:
    """(payer, "recovers $X" or "pays $X more") as the summary states the claim's payment change."""
    s = a.get("summary") or ""
    m = re.search(r";\s*(.+?) recovers (\$[\d,]+(?:\.\d\d)?)", s)
    if m:
        return m.group(1), f"recovers {m.group(2)}"
    m = re.search(r";\s*(.+?) pays (\$[\d,]+(?:\.\d\d)?) more", s)
    return (m.group(1), f"pays {m.group(2)} more") if m else None


def _visit(code: Any) -> str:
    c = str(code or "")
    if c in ("99238", "99239"):
        return "discharge visit"
    return next((w for prefix, w in VISITS if c.startswith(prefix)), "visit")


def _payer(a: dict) -> str | None:
    """The payer as the summary names it (as on its claims), else the payload's name, without a parenthesized plan
    type."""
    m = re.search(r"denial of claim \S+ to (.+?):", a.get("summary") or "") or \
        re.search(r"^Appeal (.+?)'s? payment", a.get("summary") or "")
    name = m.group(1) if m else (a.get("payload") or {}).get("payer")
    return re.sub(r"\s*\([^)]*\)", "", name).strip() if name else None


def fit(candidates: Iterable[str | None]) -> str:
    """The first candidate that fits, else the last one cut at a word."""
    cands = [re.sub(r"\s+", " ", c).strip() for c in candidates if c]
    for c in cands:
        if len(c) <= LIMIT:
            return c
    last = cands[-1] if cands else ""
    cut = last[:LIMIT + 1].rsplit(" ", 1)[0]
    return re.sub(r"\s+(and|or|the|a|to|of|for|with|on|in|by|from)$", "", cut.rstrip(" ,;"))


def _from_summary(a: dict) -> str:
    s = re.split(r"[:;]|\. ", a.get("summary") or a.get("kind") or "")[0]
    return s.rstrip(".")


# --- one builder per kind ----------------------------------------------------------------------------------------------
def _coding(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    labels = p.get("labels") or {}
    if a.get("reverses"):
        return [f"Restore the codes {a['reverses']} changed"]
    if p.get("review") == "visit_level":
        who = _possessive(dr) if dr else "the"
        both = f", {p.get('if_high')} or {p.get('if_moderate')}" if p.get("if_moderate") else ""
        return [f"Have a coder review {who} visit level{both}", f"Have a coder review the visit level{both}"]
    if p.get("from_query"):
        who = dr or "the provider"
        answer = str(p.get("answer") or "").strip().rstrip(".")
        return [f"Code {answer[:1].lower() + answer[1:]} from {_possessive(who)} answer" if answer else "",
                f"Code {_possessive(who)} answer to {p['from_query']}"]
    adds = [_code(x) for x in p.get("add") or []]
    rems = [_code(x) for x in p.get("remove") or []]
    reps = [(_code(r.get("from")), _code(r.get("to"))) for r in p.get("replace") or []]
    poas = p.get("poa_changes") or []
    status = p.get("status_change") or []
    facility = p.get("workqueue") != "Professional coding review"
    where = "the final codes" if facility else "the visit's codes"
    if status:
        s = status[0]
        return [f"Change the stay from {str(s.get('from') or 'inpatient').replace('_', ' ')} to "
                f"{str(s.get('to') or 'outpatient').replace('_', ' ')}"]
    if reps and all(f[:3] == "Z38" == t[:3] for f, t in reps):
        return [f"Correct the newborn's birth code to {'cesarean' if reps[0][1].endswith('1') else 'vaginal'} delivery"]
    kinds = [x for x in (adds, rems, reps, poas) if x]
    reseq = p.get("resequence")
    dx = [_code(d) for d in p.get("dx_after") or []]
    stay = "delivery" if any(c.startswith("Z37") for c in dx) else "stay"
    if reseq:
        principal = reseq.get("principal") if isinstance(reseq, dict) else (dx[0] if dx else None)
        head = f"Recode the {stay} with {words(principal, labels)} first" if principal else f"Recode the {stay}"
        tail = f" and add {_conds(adds, labels, 40)}" if adds else f" and take {_conds(rems, labels, 40)} off" \
            if rems else ""
        return [head + tail, head]
    if len(kinds) > 1:
        def flag(c: dict) -> str:
            return "arising after admission" if c.get("to") == "N" else "present on admission"
        full = [*(f"change {words(f, labels)} to {words(t, labels)}" for f, t in reps),
                *([f"add {_conds(adds, labels, 40)}"] if adds else []),
                *([f"take {_conds(rems, labels, 40)} off"] if rems else []),
                *(f"mark {words(c.get('code'), labels)} as {flag(c)}" for c in poas)]
        brief = [*(f"recode {words(f, labels)}" for f, _ in reps),
                 *([f"add {_conds(adds, labels, 30)}"] if adds else []),
                 *([f"take {_conds(rems, labels, 30)} off"] if rems else []),
                 *(f"mark {words(c.get('code'), labels)} as {flag(c)}" for c in poas)]
        cap = lambda t: t[:1].upper() + t[1:]  # noqa: E731
        return [cap(and_list(full)), cap(and_list(brief)),
                cap(f"{brief[0]} and {len(brief) - 1} more change{'s' if len(brief) > 2 else ''}"),
                f"Recode the {stay}"]
    if adds:
        every = and_list(list(dict.fromkeys(words(c, labels) for c in adds)))
        return [f"Add {every} to {where}", f"Add {every} to the codes" if facility else "",
                f"Add {_conds(adds, labels, LIMIT - 4 - len(where) - 4)} to {where}"]
    if poas:
        if len(poas) == 1:
            c = poas[0]
            arising = "arising after admission" if c.get("to") == "N" else "present on admission"
            return [f"Mark {words(c.get('code'), labels)} as {arising}"]
        return [f"Correct the admission flags on {_conds([c.get('code') for c in poas], labels, 50)}"]
    if reps:
        if len(reps) == 1:
            f, t = reps[0]
            return [f"Change {words(f, labels)} to {words(t, labels)} in {where}",
                    f"Change {words(f, labels)} to {words(t, labels)}", f"Change {dot(f)} to {dot(t)} in {where}"]
        return [f"Recode {_conds([f for f, _ in reps], labels, 50)} in {where}"]
    if rems:
        return [f"Take {_conds(rems, labels, 50)} off {where}"]
    return []


def _hold(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    if p.get("operation") == "release" or a.get("reverses"):
        return [f"Release the hold on claim {p.get('claim_id')}", "Release the claim hold"]
    whose = f"{_possessive(hosp)} facility claim" if hosp else "the facility claim"
    if p.get("hold_reason") == "status review":
        return [f"Hold {whose} for the physician advisor's status review",
                "Hold the facility claim for the physician advisor's status review"]
    summary = a.get("summary") or ""
    waits = p.get("release_when") or []
    queries = sum(1 for w in waits if w.get("until") == "answered")
    coding = len(waits) - queries
    added = re.search(r"the (\d+) coding additions?", summary)
    topic = re.search(r"the (?:open )?query on (.+?)(?: \(sent [^)]*\))? is answered", summary)
    parts = []
    if added:
        parts.append(f"{added.group(1)} coding addition{'s' if added.group(1) != '1' else ''}")
    elif coding:
        parts.append("the coding changes" if coding > 1 else "the coding change")
    if queries and parts:
        parts.append("the query" if queries == 1 else f"{queries} queries")
        until = f"{and_list(parts)} are done"
    elif queries:
        until = f"the query on {topic.group(1)} is answered" if topic else "the query is answered"
    elif parts:
        until = f"{parts[0]} {'are' if parts[0][0].isdigit() or parts[0].endswith('s') else 'is'} approved"
    elif topic:
        until = f"the open query on {topic.group(1)} is answered"
    else:
        until = "the coding review ends"
    return [f"Hold {whose} until {until}", f"Hold the facility claim until {until}",
            "Hold the facility claim until the query is answered" if queries else
            "Hold the facility claim until the coding review ends"]


def _query(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    who = dr or "the provider"
    if p.get("operation") == "retract":
        return [f"Retract query {p.get('query_id')} from {_possessive(who)} In Basket", "Retract the query"]
    internal = p.get("internal") or {}
    topic = internal.get("topic") or "the documentation"
    template = QUERY_TITLES.get(internal.get("option_set") or "")
    after = " after delivery" if "delivery" in topic else " after surgery" if "surgery" in topic else ""
    when = "today" if p.get("deliver_before") == "note signature" else "for the stay"
    recording = topic.removesuffix(" and draft note") if topic.endswith(" and draft note") else "visit recording"
    first = template.format(dr=who, after=after, when=when, recording=recording) if template else \
        f"Ask {who} about the {topic}"
    return [first, f"Ask {who} about the {topic}", f"Ask {who} a documentation question"]


def _claim(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    if a.get("reverses"):
        return [f"Restore claim {p.get('original_claim_id')} as it was before {a['reverses']}",
                f"Send claim {p.get('original_claim_id')} again"]
    money = _money(a)
    tails = [f"; {money[0]} {money[1]}", f"; the payer {money[1]}"] if money else []
    cc = p.get("charge_correction")
    setting = SETTING.get(p.get("setting") or "", "")
    if cc:
        visit = _visit(cc.get("from"))
        base = f"Bill {_possessive(dr)} {visit} at {cc.get('to')}" if dr else f"Bill the {visit} at {cc.get('to')}"
        long = f"{base} instead of {cc.get('from')}"
        return [*(long + t for t in tails), long, base]
    if p.get("removed_lines"):
        gone = and_list([r.get("code") for r in p["removed_lines"]])
        base = f"Rebill the claim without the {gone} line{'s' if len(p['removed_lines']) > 1 else ''}"
        return [*(base + t for t in tails), base]
    labels = p.get("labels") or {}
    if p.get("risk_adjustment"):
        before = {_code(d) for d in p.get("dx_before") or []}
        added = [_code(d) for d in p.get("dx_after") or p.get("dx") or [] if _code(d) not in before]
        who = f"{_possessive(dr)} visit" if dr else "the visit"
        return [f"Rebill {who} with {_conds(added, labels, 50)} added" if added else f"Rebill {who} with the "
                "corrected diagnoses"]
    ch = p.get("changes") if isinstance(p.get("changes"), dict) else {}
    phrases = []
    reps = ch.get("replace") or []
    adds = ch.get("add") or []
    if reps and adds and all(_code(r.get("to")).startswith("R") for r in reps) and \
            all(_code(x).startswith("R") for x in adds):
        phrases.append(f"{_conds([r.get('from') for r in reps], labels, 30)} replaced by its signs")
        adds = []
    else:
        phrases += [f"{words(r.get('from'), labels)} recoded as {words(r.get('to'), labels)}" for r in reps]
    phrases += [f"{words(x, labels)} added" for x in adds]
    phrases += [f"{words(x, labels)} taken off" for x in ch.get("remove") or []]
    phrases += [f"{words(x.get('code'), labels)} marked as "
                f"{'arising after admission' if x.get('to') == 'N' else 'present on admission'}"
                for x in ch.get("poa_changes") or []]
    claim = f"{setting} claim" if setting else "claim"
    if not phrases:
        return [f"Rebill the {claim} with the corrected codes"]
    one = f"Rebill the {claim} with {phrases[0]}"
    more = f"{one} and {len(phrases) - 1} more change{'s' if len(phrases) > 2 else ''}" if len(phrases) > 1 else one
    full = f"Rebill the {claim} with {and_list(phrases)}"
    short = [f"{dot(r.get('from'))} recoded as {dot(r.get('to'))}" for r in reps] + \
        [f"{dot(x)} added" for x in adds] + [f"{dot(x)} taken off" for x in ch.get("remove") or []] + \
        [f"{dot(x.get('code'))} marked as {'arising after admission' if x.get('to') == 'N' else 'present on admission'}"
         for x in ch.get("poa_changes") or []]
    compact = [f"Rebill the {claim} with {words(r.get('to'), labels)} coded" for r in reps[:1]] + \
        [f"Rebill the {claim} with {and_list(short[:2])}{' and more' if len(short) > 2 else ''}{t}"
         for t in [*tails, ""] if short]
    if len(short) > 1:
        compact += [f"Rebill the {claim} with {short[0]} and {len(short) - 1} more change"
                    f"{'s' if len(short) > 2 else ''}", f"Rebill the {claim} with {len(short)} coding changes"]
    return [*(full + t for t in tails), full, *(one + t for t in tails if len(phrases) > 1), more, one, *compact]


def _void(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    money = _money(a)
    base = "Void the inpatient claim and rebill the stay as outpatient care"
    return [*([f"{base}; {money[0]} {money[1]}", f"{base}; the payer {money[1]}"] if money else []), base]


def _charge(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    if a.get("reverses"):
        return [f"Undo the charge correction on charge {p.get('charge_id')}", "Undo the charge correction"]
    credit, debit = p.get("credit") or {}, p.get("debit") or {}
    if p.get("line") == "facility":
        return [f"Set the ED facility level to {debit.get('code')} instead of {credit.get('code')}"]
    lines = p.get("lines") or []
    if lines and not credit:
        codes = list(dict.fromkeys(ln.get("code") for ln in lines))
        mods = list(dict.fromkeys(m for ln in lines for m in ln.get("modifiers") or []))
        code = f"{codes[0]}{'-' + mods[0] if mods else ''}"
        if len(lines) > 1:
            visits = "prenatal visits" if GLOBAL_OB.match(str(p.get("instead_of") or "")) else "visits"
            return [f"Bill {len(lines)} {visits} by date as {code}" if len(codes) == 1 else
                    f"Bill {len(lines)} {visits} by date", f"Post {len(lines)} charges by date"]
        dos = str(lines[0].get("dos") or "")
        when = f" from {dos[5:7]}/{dos[8:10]}" if len(dos) >= 10 else ""
        who = f"{_possessive(dr)} " if dr else ""
        return [f"Post {who}{code} visit{when}", f"Post the {code} charge{when}"]
    who = f"{_possessive(dr)} " if dr else "the "
    if credit and not debit:
        return [f"Take {credit.get('code')} off {who}charges".replace("the charges", "the visit's charges")]
    if credit.get("code") != debit.get("code"):
        visit = _visit(credit.get("code"))
        return [f"Bill {who}{visit} at {debit.get('code')} instead of {credit.get('code')}",
                f"Bill the {visit} at {debit.get('code')}"]
    labels = p.get("labels") or {}
    summary = a.get("summary") or ""
    if credit.get("dx") is not None:
        before, after = [_code(d) for d in credit.get("dx") or []], [_code(d) for d in debit.get("dx") or []]
        added, gone = [d for d in after if d not in before], [d for d in before if d not in after]
    else:
        # The charge's diagnoses before the change aren't on the credit line; the summary names what changes.
        head = summary.split(" before the claim", 1)[0].split(";", 1)[0]
        m = re.match(r"(Add|Take|Change) (.+?) (?:to|off|on) ", head)
        named = [_code(c) for c in ICD.findall(m.group(2))] if m else []
        added = named if m and m.group(1) == "Add" else []
        gone = named if m and m.group(1) == "Take" else []
        if m and m.group(1) == "Change":
            pair = re.match(r"Change (.+?) to (.+?) on ", head)
            gone = [_code(c) for c in ICD.findall(pair.group(1))] if pair else []
            added = [_code(c) for c in ICD.findall(pair.group(2))] if pair else []
    charge = f"{who}{debit.get('code')} charge"
    if added and gone:
        return [f"Change {_conds(gone, labels, 30)} to {_conds(added, labels, 30)} on {charge}",
                f"Correct the diagnoses on {charge}"]
    if added:
        return [f"Add {_conds(added, labels, 45)} to {charge}", f"Add {_conds(added, labels, 45)} to the charge"]
    if gone:
        return [f"Take {_conds(gone, labels, 45)} off {charge}", f"Take {_conds(gone, labels, 45)} off the charge"]
    return [f"Correct {charge}"]


def _appeal(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    claim = p.get("claim_id")
    if p.get("operation") == "withdraw_appeal":
        return [f"Withdraw the appeal on claim {claim}", "Withdraw the appeal"]
    payer = _payer(a) or "the payer"
    if p.get("kept_ready"):
        pol = p.get("policy") if isinstance(p.get("policy"), dict) else {}
        m = re.search(r"validates (\w+)", str(pol.get("title") or ""))
        what = m.group(1) if m else "the claim"
        return [f"Keep an appeal packet ready in case {payer} denies {what}",
                f"Keep an appeal packet ready for claim {claim}"]
    low = re.search(r"payment of (\w+) as (\w+)", a.get("summary") or "")
    if low:
        return [f"Appeal {_possessive(payer)} payment of {low.group(1)} as {low.group(2)}",
                f"Appeal the payment of {low.group(1)} as {low.group(2)}"]
    cat = DENIALS.get(str((p.get("denial") or {}).get("category") or ""), "")
    return [f"Appeal {_possessive(payer)} {cat + ' ' if cat else ''}denial of claim {claim}",
            f"Appeal the {cat + ' ' if cat else ''}denial of claim {claim}", f"Appeal the denial of claim {claim}"]


def _quality(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    measure = str(p.get("measure") or "eCQM").split(" (")[0]
    if a.get("reverses"):
        return [f"Restore the {p.get('field') or 'data'} and resend the QRDA I file"]
    if p.get("to"):
        field = "OB history" if "OB history" in str(p.get("field") or "") else str(p.get("field") or "data")
        to = str(p["to"]).split(" (")[0]
        if p.get("request") == "addendum":
            who = plain._doctor((p.get("author") or {}).get("name")) or "the author"
            return [f"Ask {who} to correct the {field} to {to} by addendum",
                    f"Ask the author to correct the {field} to {to} by addendum"]
        return [f"Correct the {field} to {to} before the QRDA I file is built"]
    return [f"Correct the {measure} data before the QRDA I file goes to CMS"]


def _certificate(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    item = str(p.get("item") or "").split(": ", 1)[-1]
    known = bool(p.get("field")) and "in the finding" not in item
    if p.get("filed") or p.get("amendment"):
        return [f"Ask the birth registrar to amend {item} on the filed certificate" if known else "",
                "Ask the birth registrar to amend the filed birth certificate"]
    due = ""
    try:
        d = dt.date.fromisoformat(str(p.get("due_date"))[:10])
        due = f" by {d.day} {d:%B}"
    except ValueError:
        pass
    if not known:
        return [f"Send the worksheet difference to the birth registrar{due}",
                "Send the worksheet difference to the birth registrar"]
    to = p.get("to")
    verb = f"Check {item}" if to is True else f"Clear {item}" if to is False else f"Set {item} to {to}"
    return [f"{verb} on the birth certificate worksheet{due}", f"{verb}{due}"]


def _problem(a: dict, p: dict, dr: str | None, hosp: str | None) -> list[str]:
    cond = shorten(p.get("label") or "") or words(p.get("code"))
    if p.get("operation") == "entered_in_error":
        return [f"Mark the problem list entry for {cond} as entered in error", "Mark the problem list entry as "
                "entered in error"]
    return [f"Propose {cond} for {_possessive(dr)} problem list" if dr else "", f"Propose {cond} for the problem list",
            f"Propose {dot(p.get('code') or '')} for the problem list"]


BUILDERS = {"coding_change": _coding, "claim_hold": _hold, "cdi_query": _query, "replacement_claim": _claim,
            "void_claim": _void, "charge_correction": _charge, "appeal": _appeal, "quality_fix": _quality,
            "birth_certificate_correction": _certificate, "problem_list_add": _problem}


def title(a: dict, hospital: str | None = None) -> str:
    """The action's strip title: 90 characters or fewer, conditions in words."""
    p = a.get("payload") or {}
    hosp = hospital or HOSPITALS.get(a.get("hospital_id") or "")
    try:
        cands = BUILDERS.get(a.get("kind") or "", lambda *_: [])(a, p, _doctor(a), hosp)
    except Exception:  # noqa: BLE001 - a payload a builder doesn't know falls back to the summary
        cands = []
    return fit([*cands, _from_summary(a)])


# --- what a page of titles needs ---------------------------------------------------------------------------------------
def codes_for(actions: Iterable[dict]) -> set[str]:
    """The diagnosis codes the titles of these actions may name."""
    out: set[str] = set()
    for a in actions:
        p = a.get("payload") or {}
        for k in ("add", "remove", "replace", "poa_changes", "dx_after", "dx_before", "dx"):
            for x in p.get(k) or []:
                if isinstance(x, dict):
                    out.update(_code(x.get(f)) for f in ("code", "from", "to") if x.get(f))
                else:
                    out.add(_code(x))
        ch = p.get("changes") if isinstance(p.get("changes"), dict) else {}
        for v in ch.values():
            for x in v or []:
                out.update(_code(x.get(f)) for f in ("code", "from", "to") if isinstance(x, dict) and x.get(f))
        for side in ("credit", "debit"):
            out.update(_code(d) for d in ((p.get(side) or {}).get("dx") or []))
        if p.get("code"):
            out.add(_code(p["code"]))
    return {c for c in out if c and c not in SHORT}


def load_labels(con, codes: Iterable[str]) -> None:
    """Fill the label cache for these diagnosis codes with one query (the newest release that has each)."""
    need = sorted({c for c in codes if c and c not in _LABELS})
    if not need:
        return
    got: dict[str, str] = {}
    try:
        if "ref_code" in db.tables(con):
            got = {r["code"]: r["label"] or "" for r in db.rows(
                "SELECT code, arg_max(long_label, version_id) AS label FROM ref_code WHERE family = 'icd10cm' AND "
                "code IN (SELECT unnest(?)) GROUP BY code", [need], con=con)}
    except Exception:  # noqa: BLE001 - titles fall back to the codes themselves
        got = {}
    for c in need:
        _LABELS[c] = got.get(c, "")


def load_hospitals(rows: dict[str, dict]) -> None:
    HOSPITALS.update({k: (v or {}).get("short") or k for k, v in rows.items()})
