"""What a visit's recording says against what its signed notes document (path B's recording check).

    recording_gaps(ev, spans) -> query candidates of kind "transcript"

A patient, a family member or the physician can state a codable fact in the visit's ambient recording that the
encounter's signed provider notes leave out or record differently. Two facts are checked:

- tobacco use: the recording has the patient smoking now (a statement, or the answer to a smoking question that gives
  a daily amount), and the signed notes say former smoker, never smoker or nothing;
- a dementia diagnosis: the recording names a clinician's dementia diagnosis, with its type, and no signed note names
  one. A dementia medicine in the recording or on the medication list supports it.

The recording is a clinical indicator and never a code (ICD-10-CM I.A.19 and I.B.14, and GL-PROVIDER-DOCUMENTATION's
house rule on ambient transcripts). Each gap becomes a compliant query (QUERY-TEMPLATE) to the physician who heard it in
the recorded visit and signed the note; the codes an answer would support wait for that answer.
"""
from __future__ import annotations

import re

from . import text as tx

NUM = (r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|a few|a couple(?: of)?|"
       r"several|half a pack|a pack(?: and a half)?|two packs)")
PER_DAY = re.compile(rf"\b{NUM}(?:\s*(?:or|to|-)\s*{NUM})?\s+(?:(?:cigarettes?|cigs?|smokes?)\s+)?(?:a|per|each|every)\s+"
                     rf"day\b", re.I)
SMOKE = re.compile(r"\b(?:smok(?:e|es|ed|ing|er)|cigarettes?|cigs?|tobacco|vap(?:e|es|ing)|nicotine)\b", re.I)
SMOKES_NOW = re.compile(r"\b(?:still|currently|these days|nowadays|every day|daily)\b[^.?!]{0,30}\b(?:smok(?:e|es|ing)|"
                        r"cigarettes?)\b|\b(?:I|he|she) smokes?\b(?![^.?!]{0,12}\b(?:anymore|any more)\b)", re.I)
NO_USE = re.compile(r"^\W*(?:no|nope|never|not anymore|not since)\b|\b(?:I|he|she|we) (?:quit|stopped|gave (?:it|them) up)\b|"
                    r"\b(?:don'?t|do not|doesn'?t|does not|haven'?t|have not|hasn'?t|has not|never|not)\s+(?:\w+\s+){0,2}"
                    r"smok", re.I)
YES = re.compile(r"^\W*(?:yes|yeah|yep|I do|he does|she does|still)\b", re.I)
CIGARETTES = re.compile(r"\bcigarettes?\b|\bcigs?\b|\bpacks?\b", re.I)

DEMENTIA = re.compile(r"\b(?:(vascular|multi-?infarct|alzheimer'?s?|lewy body|frontotemporal|mixed)\s+)?dementia\b|"
                      r"\bmajor neurocognitive disorder\b", re.I)
DEMENTIA_NEG = re.compile(r"\b(?:no|not|isn'?t|wasn'?t|without|never|ruled out|rule out|doesn'?t have|does not have)\b"
                          r"[^.?!]{0,25}$", re.I)
CLINICIAN = re.compile(r"\b(neurologist|memory clinic|geriatrician|psychiatrist|primary care doctor|doctor)\b", re.I)
WHEN = re.compile(r"\b(?:about |around |nearly )?(?:a|one|two|three|four|five|\d+) (?:years?|months?) ago\b", re.I)
DEMENTIA_MEDS = re.compile(r"\b(donepezil|aricept|memantine|namenda|rivastigmine|exelon|galantamine|razadyne)\b", re.I)
MEMORY = re.compile(r"\bmemory (?:deficit|loss|impairment|problems?)\b|\bcognitive (?:impairment|deficits?|decline)\b",
                    re.I)

TOBACCO_FORMER = re.compile(r"\bformer smoker\b|\bex-?smoker\b|\bquit smoking\b|\bhistory of (?:smoking|tobacco use)\b|"
                            r"\bformer tobacco use\b", re.I)
TOBACCO_NEVER = re.compile(r"\bnever[- ]smoker\b|\bnever smoked\b|\bnon-?smoker\b|\bdenies (?:tobacco|smoking)\b|"
                           r"\bno tobacco\b", re.I)
TOBACCO_CURRENT = re.compile(r"\b(?:active|current|daily|everyday) smoker\b|\bsmokes\b|\bcigarette smoker\b|"
                             r"\bnicotine dependence\b|\btobacco (?:use|dependence)\b", re.I)
QUIT_YEAR = re.compile(r"\bquit\b[^.]{0,12}?\b((?:19|20)\d\d)\b", re.I)

# The codes a physician's answer would support, by the Alphabetic Index (checked against the code set for the date).
INDEX_PATHS = {"tobacco_use": (["Dependence", "drug NEC", "nicotine", "cigarettes"], ["Dependence", "drug NEC", "nicotine"]),
               "vascular": (["Dementia", "vascular"],), "multi-infarct": (["Dementia", "vascular"],),
               None: (["Dementia"],)}
CONDITIONS = {"tobacco_use": "tobacco use", "dementia": "cognitive status"}


def _sentences(text: str) -> list[tuple[int, int, str]]:
    """Sentences of a recorded turn, with offsets (a turn has no headings)."""
    out, pos = [], 0
    for m in re.finditer(r"(?<=[.?!])\s+", text):
        out.append((pos, m.start(), text[pos:m.start()]))
        pos = m.end()
    if pos < len(text):
        out.append((pos, len(text), text[pos:]))
    return out


def _turns(ev: dict) -> list[tuple[dict, dict, dict | None]]:
    """(transcript, turn, previous turn) for this encounter's recordings, in order."""
    out = []
    for t in ev.get("transcripts") or []:
        if t.get("csn") and str(t["csn"]) != str(ev["csn"]):
            continue
        prev = None
        for tu in t.get("turns") or []:
            out.append((t, tu, prev))
            prev = tu
    return out


def _speaker_prov(t: dict, tu: dict) -> str | None:
    sp = next((s for s in t.get("speakers") or [] if s.get("id") == tu.get("speaker_id")), {})
    return sp.get("prov_id")


def _turn_item(t: dict, tu: dict, what: str) -> dict:
    return {"ref": f"transcript:{t['transcript_id']}#turn:{tu['turn']}", "value": tu["text"], "transcript_id":
            t["transcript_id"], "turn": tu["turn"], "ts": tu.get("ts"), "role": tu.get("role"),
            "speaker": tu.get("speaker"), "says": what, "span_id": f"{t['transcript_id']}#{tu['turn']}:0-{len(tu['text'])}"}


def _tobacco_said(ev: dict) -> dict | None:
    """The first turn where the patient or a family member says the patient smokes now: a statement, or an answer to
    a clinician's smoking question that gives a daily amount or says yes."""
    for t, tu, prev in _turns(ev):
        if tu.get("role") not in ("patient", "family"):
            continue
        text = tu.get("text") or ""
        asked = bool(prev and prev.get("role") not in ("patient", "family") and SMOKE.search(prev.get("text") or "")
                     and "?" in (prev.get("text") or ""))
        for a, b, s in _sentences(text):
            if s.rstrip().endswith("?") or NO_USE.search(s):
                continue
            amount = PER_DAY.search(s)
            now = SMOKES_NOW.search(s)
            if (now and not NO_USE.search(text)) or (asked and (amount or YES.match(s)) and not NO_USE.search(text)):
                items = ([_turn_item(t, prev, "question")] if asked else []) + [_turn_item(t, tu, "statement")]
                cig = bool(CIGARETTES.search(text) or (amount and "pack" not in amount.group(0).lower()) or
                           CIGARETTES.search((prev or {}).get("text") or ""))
                return {"items": items, "amount": amount.group(0) if amount else None, "cigarettes": cig,
                        "quote": s.strip(), "ts": tu.get("ts"), "prov_id": _speaker_prov(t, prev) if asked else None,
                        "transcript_id": t["transcript_id"]}
    return None


def _dementia_said(ev: dict) -> dict | None:
    """The first turn where someone says a clinician diagnosed dementia, with its type and any dementia medicine."""
    for t, tu, prev in _turns(ev):
        text = tu.get("text") or ""
        for a, b, s in _sentences(text):
            m = DEMENTIA.search(s)
            if not m or s.rstrip().endswith("?") or DEMENTIA_NEG.search(s[:m.start()]):
                continue
            kind = (m.group(1) or "").lower().replace("multiinfarct", "multi-infarct") or None
            if kind and kind.startswith("alzheimer"):
                kind = "alzheimer"
            asked = bool(prev and prev.get("role") not in ("patient", "family") and "?" in (prev.get("text") or ""))
            items = ([_turn_item(t, prev, "question")] if asked else []) + [_turn_item(t, tu, "statement")]
            med = DEMENTIA_MEDS.search(text)
            who = CLINICIAN.search(text)
            when = WHEN.search(text)
            return {"items": items, "type": kind, "quote": s.strip(), "ts": tu.get("ts"),
                    "medicine": med.group(1).lower() if med else None, "clinician": who.group(1).lower() if who else None,
                    "when": when.group(0) if when else None, "cause": "the stroke" if re.search(r"\bstroke\b", s, re.I)
                    else None, "prov_id": _speaker_prov(t, prev) if asked else None,
                    "transcript_id": t["transcript_id"], "role": tu.get("role"), "speaker": tu.get("speaker")}
    return None


def _provider_notes(ev: dict) -> list[dict]:
    """This encounter's signed provider notes: the documentation codes come from."""
    return [n for n in ev.get("notes") or [] if n.get("provider_documentation") and not n.get("pending_signature")
            and (not n.get("csn") or str(n["csn"]) == str(ev["csn"]))]


def _statement(n: dict, s: tx.Sentence) -> dict:
    return {"note_id": n["note_id"], "start": s.start, "end": s.end, "text": s.text, "section": s.section,
            "author_id": n.get("author_id"), "signed_ts": n.get("signed_ts")}


def _tobacco_notes(ev: dict) -> dict:
    """What the signed notes say about tobacco: the statements (former, never or current) and the notes silent on it."""
    found, silent = [], []
    for n in _provider_notes(ev):
        hits = []
        for s in tx.sentences(n.get("text") or ""):
            for status, rx in (("former", TOBACCO_FORMER), ("never", TOBACCO_NEVER), ("current", TOBACCO_CURRENT)):
                m = rx.search(s.text)
                if not m:
                    continue
                if status == "current" and (TOBACCO_FORMER.search(s.text) or TOBACCO_NEVER.search(s.text)
                                            or re.search(r"\b(?:quit|former|never|ex-)\b", s.text, re.I)):
                    continue
                if status != "never" and tx.assertion(s, m.start(), m.end(), "status") == "absent":
                    continue
                hits.append({**_statement(n, s), "status": status})
                break
        (found if hits else silent).append(hits[0] if hits else n["note_id"])
    return {"statements": found, "silent": silent}


def _dementia_notes(ev: dict) -> dict:
    """What the signed notes say about dementia: any diagnosis, the memory statements they make instead, the medication
    lists, and the notes that name no dementia."""
    named, memory, meds, silent = [], [], [], []
    for n in _provider_notes(ev):
        sents = tx.sentences(n.get("text") or "")
        hit = None
        for s in sents:
            m = DEMENTIA.search(s.text)
            if m and tx.assertion(s, m.start(), m.end()) in ("present", "historical"):
                hit = _statement(n, s)
                break
        if hit:
            named.append(hit)
            continue
        silent.append(n["note_id"])
        mem = [s for s in sents if MEMORY.search(s.text)]
        if mem:
            pick = next((s for s in mem if s.section in tx.DIAGNOSTIC or tx.LIST_ITEM.match(s.text)), None)
            pick = pick or next((s for s in mem if s.section == "pmh"), mem[0])
            memory.append(_statement(n, pick))
        text = n.get("text") or ""
        for a, b, name in tx.sections(text):
            body = text[a:b].strip()
            if name == "medications" and body and not DEMENTIA_MEDS.search(body):
                start = a + (len(text[a:b]) - len(text[a:b].lstrip()))
                meds.append({"note_id": n["note_id"], "start": start, "end": start + len(body), "text": body,
                             "section": name, "author_id": n.get("author_id"), "signed_ts": n.get("signed_ts")})
                break
    return {"named": named, "memory": memory, "medication_lists": meds, "silent": silent}


def _dementia_orders(ev: dict) -> list[dict]:
    """Dementia medicines on the patient's medication orders: this visit's and earlier ones (a prescription renewed
    at another visit is on the medication list)."""
    out = []
    for r in (ev.get("prior_orders") or []) + (ev.get("orders") or []):
        m = DEMENTIA_MEDS.search(str(r.get("detail") or ""))
        if m and r.get("ts") and r.get("kind") == "medication":
            out.append({"ref": f"orders:medication@{r['ts']:%Y-%m-%dT%H:%M:%S}", "value": r.get("detail"),
                        "order_id": r.get("order_id"), "csn": r.get("csn"), "ts": r["ts"], "medicine": m.group(1).lower(),
                        "clarity": r.get("clarity")})
    for r in ev.get("mar") or []:
        m = DEMENTIA_MEDS.search(str(r.get("drug") or ""))
        if m and r.get("ts"):
            out.append({"ref": f"mar:{r['drug']}@{r['ts']:%Y-%m-%dT%H:%M:%S}", "value": r.get("drug"), "ts": r["ts"],
                        "medicine": m.group(1).lower()})
    return out


def _codes(paths_: tuple, on) -> list[str]:
    from ccc import refdata  # noqa: PLC0415

    for p in paths_:
        try:
            node = refdata.index_lookup(p, on)
        except Exception:  # noqa: BLE001 - no code set loaded: no codes to offer
            return []
        code = (node or {}).get("code")
        if code and not node.get("needs_more") and refdata.is_valid("icd10cm", code, on):
            return [code]
    return []


def _excluded(code: str, have: set[str], on) -> list[str]:
    """Codes on the claims that the new code's Excludes1 note rules out (Z87.891 against F17.210)."""
    from ccc import refdata  # noqa: PLC0415

    try:
        notes = refdata.notes(code, on, kinds=["excludes1"])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for n in notes:
        for c in re.findall(r"\(([A-Z]\d{2}(?:\.[0-9A-Z-]{1,4})?)\)", n.get("text") or ""):
            c0 = c.replace(".", "").rstrip("-")
            out += [h for h in have if h == c0 or (c.endswith("-") and h.startswith(c0))]
    return sorted(set(out))


def _billed(ev: dict) -> set[str]:
    codes = {str(r["code"]) for r in ev.get("account_dx") or []}
    for ch in ev.get("pro_charges") or []:
        if str(ch.get("csn") or ev["csn"]) == str(ev["csn"]):
            codes |= {c for c in ch.get("dx") or [] if isinstance(c, str)}
    return codes


def _recipient(ev: dict, said: dict, statements: list[dict]) -> dict:
    """Who answers: the physician who heard it in the recorded visit and signed one of its notes, else the author of
    the note that says otherwise, else the attending."""
    notes = _provider_notes(ev)
    signers = {n.get("author_id") for n in notes}
    authors = ev.get("authors") or {}
    pid, why = None, None
    if said.get("prov_id") in signers:
        pid = said["prov_id"]
        why = "heard it in the recorded visit and signed the note"
    elif statements and statements[0].get("author_id"):
        pid, why = statements[0]["author_id"], "signed the note that records it differently"
    else:
        pid, why = (ev.get("attending") or {}).get("prov_id"), "is the attending physician"
    a = authors.get(pid) or (ev.get("attending") if (ev.get("attending") or {}).get("prov_id") == pid else {}) or {}
    return {"prov_id": pid, "name": a.get("name"), "credential": a.get("credential"), "why": why}


def recording_gaps(ev: dict, spans: list[dict] | None = None) -> list[dict]:
    """Query candidates where the recording states a codable fact the signed notes leave out or record differently."""
    del spans  # the check reads the documents themselves; the spans are path B's and path A's concept mentions
    on = (ev.get("times") or {}).get("service_date")
    if not _provider_notes(ev):
        return []
    have = _billed(ev)
    out = []
    smoke = _tobacco_said(ev)
    if smoke:
        notes = _tobacco_notes(ev)
        current = [s for s in notes["statements"] if s["status"] == "current"]
        if not current:
            says = _tobacco_words(notes["statements"])
            add = _codes(INDEX_PATHS["tobacco_use"][0 if smoke["cigarettes"] else 1:], on)
            remove = sorted({c for a in add for c in _excluded(a, have, on)})
            out.append({"condition": CONDITIONS["tobacco_use"], "concept": "tobacco_use", "kind": "transcript",
                        "rule_id": "GL-PROVIDER-DOCUMENTATION", "signal_id": None, "ts": smoke["ts"],
                        "indicators": smoke["items"], "orders": [],
                        "said": f"smokes {smoke['amount']}" if smoke["amount"] else "smokes now",
                        "said_quote": smoke["quote"],
                        "note": {"state": "conflict" if notes["statements"] else "silent", "says": says,
                                 "statements": notes["statements"], "searched": notes["silent"]},
                        "codes": {"add": add, "remove": remove}, "coded": sorted(remove),
                        "to": _recipient(ev, smoke, notes["statements"]), "conflicting": [
                            {"note_id": s["note_id"], "start": s["start"], "end": s["end"], "text": s["text"],
                             "span_id": f"{s['note_id']}:{s['start']}-{s['end']}"} for s in notes["statements"]]})
    dem = _dementia_said(ev)
    if dem:
        notes = _dementia_notes(ev)
        if not notes["named"]:
            orders = _dementia_orders(ev)
            add = _codes(INDEX_PATHS.get(dem["type"]) or INDEX_PATHS[None], on) if dem["type"] in (
                "vascular", "multi-infarct", None) else []
            memory = sorted({c for c in have if c.startswith(("I69", "R41"))})
            to = _recipient(ev, dem, notes["memory"])
            says = ("A memory deficit only; no dementia diagnosis" if notes["memory"] else "No dementia diagnosis")
            out.append({"condition": CONDITIONS["dementia"], "concept": "dementia", "kind": "transcript",
                        "rule_id": "GL-PROVIDER-DOCUMENTATION", "signal_id": None, "ts": dem["ts"],
                        "indicators": dem["items"] + [{"ref": o["ref"], "value": o["value"], "order_id": o.get("order_id"),
                                                       "ts": o["ts"], "csn": o.get("csn")} for o in orders],
                        "orders": orders, "said": _dementia_words(dem), "said_quote": dem["quote"],
                        "facts": {k: dem.get(k) for k in ("type", "clinician", "cause", "when", "medicine")},
                        "note": {"state": "silent", "says": says, "statements": notes["memory"],
                                 # the medication list the physician who heard it signed, without the medicine
                                 "medication_lists": [m for m in notes["medication_lists"]
                                                      if m.get("author_id") == to["prov_id"]],
                                 "searched": notes["silent"]},
                        "codes": {"add": add, "remove": []}, "coded": memory, "to": to, "conflicting": []})
    return out


def _tobacco_words(statements: list[dict]) -> str:
    if not statements:
        return "Nothing about tobacco use"
    s = statements[0]
    if s["status"] == "never":
        return "Never smoker"
    y = QUIT_YEAR.search(s["text"])
    return f"Former smoker, quit in {y.group(1)}" if y else "Former smoker"


def _dementia_words(d: dict) -> str:
    kind = {"vascular": "vascular dementia", "multi-infarct": "multi-infarct dementia", "alzheimer": "Alzheimer's dementia",
            None: "dementia"}.get(d["type"], f"{d['type']} dementia")
    out = kind + (f", diagnosed by a {d['clinician']}" if d.get("clinician") and d["clinician"] != "memory clinic" else "")
    return out + (f", on {d['medicine']}" if d.get("medicine") else "")
