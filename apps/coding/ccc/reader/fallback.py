"""The deterministic reader: path A's span format from a term list and cue-word rules, for when the Copilot SDK
isn't available, and as the note rules the accuracy lab scores on their own.

It finds lexicon terms, then sets each one's assertion from cue words in its own sentence (NegEx-style windows that
stop at "but" and "however"), the section from the headings above it, acuity, severity and laterality from nearby
words, causes from "due to", "secondary to" and similar, the organism and lung lobe where the sentence names them,
the gestational age and fetus where the document states them, and the pregnancy episode from the note's time against
labor and delivery.
"""
from __future__ import annotations

import datetime as dt
import re

from .documents import Doc, Encounter
from .lexicon import Term, find_terms

_SECTIONS = [
    ("chief_complaint", r"(?:CC|chief complaint|reason for (?:visit|admission|consult(?:ation)?))\b"),
    ("hpi", r"(?:HPI|history of (?:the )?present illness|interval history|subjective)\b"),
    ("family", r"(?:family history|FHx?)\b"),
    ("history", r"(?:PMH|PSH|past (?:medical|surgical|obstetric) history|medical history|social history|"
                r"OB history|obstetric history|prenatal (?:course|history)|allergies|(?:home )?medications)\b"),
    ("exam", r"(?:physical exam(?:ination)?|exam|objective|vitals|vital signs|review of systems|ROS)\b"),
    ("results", r"(?:labs?|laboratory(?: data)?|results|imaging|micro(?:biology)?|data|studies)\b"),
    ("diagnoses", r"(?:principal diagnosis|primary diagnosis|secondary diagnos[ei]s|discharge diagnos[ei]s|"
                  r"final diagnos[ei]s|diagnos[ei]s|pre-?operative diagnosis|post-?operative diagnosis|indications?)\b"),
    ("assessment_plan", r"(?:assessment(?: and plan| ?/ ?plan)?|A/P|A&P|impression(?: and plan)?|plan|"
                        r"medical decision making|MDM)\b"),
    ("procedure", r"(?:procedures?(?: performed)?|operation|operative findings|findings|technique|"
                  r"description of (?:the )?procedure|estimated blood loss|EBL|QBL|complications)\b"),
    ("course", r"(?:hospital course|brief hospital course|course|delivery summary|labor course|postpartum course)\b"),
]
_SECTION_RX = [(name, re.compile(r"^[ \t]*" + rx + r"[ \t]*(?::|$|\n|-)", re.I | re.M)) for name, rx in _SECTIONS]

_SEGMENT_END = re.compile(r"(?<=[.;!?])\s+|\n[ \t]*\n|\n(?=[ \t]*(?:\d+[.)]|[-*•]|[A-Z][A-Za-z /&]{2,40}:))")
_TERMINATORS = re.compile(r"\b(?:but|however|although|though|except|aside from|apart from)\b", re.I)

_PRE_NEG = re.compile(r"\b(?:no|not|denies|denied|deny|without|negative for|free of|absence of|no evidence of|"
                      r"no signs? of|never (?:had|been)|ruled out|resolved|neither|nor)\b", re.I)
_POST_NEG = re.compile(r"^\W{0,3}(?:\w+\W+){0,3}?(?:was |were |is |has been |have been )?(?:ruled out|excluded|"
                       r"not (?:present|met|seen|supported|found)|negative|resolved|unlikely|absent)\b", re.I)
_PRE_POSSIBLE = re.compile(r"\b(?:possible|possibly|probable|probably|likely|suspected|suspect|suspicion (?:of|for)|"
                           r"concern (?:for|of)|rule out|r/o|questionable|presumed|presumptive|cannot (?:exclude|rule "
                           r"out)|can't (?:exclude|rule out)|may (?:have|be)|differential|consistent with|compatible "
                           r"with|worrisome for|suggestive of|evaluate for|versus|vs\.?)\b", re.I)
_POST_POSSIBLE = re.compile(r"^\W{0,3}(?:is |was )?(?:suspected|possible|likely|probable|not excluded|to be ruled "
                            r"out|versus|vs\.?)\b|^\s*\?", re.I)
_PRE_HISTORY = re.compile(r"\b(?:history of|hx of|h/o|prior|previous|past|remote|former|status post|s/p|in remission|"
                          r"quit|years ago)\b", re.I)
_PRE_FAMILY = re.compile(r"\b(?:family history|FHx?|mother|father|sister|brother|paternal|grandmother|grandfather|"
                         r"aunt|uncle|sibling|parents?)\b", re.I)
_DUE_TO = re.compile(r"^\s*,?\s*(?:(?:most |more )?(?:likely|probably|presumed|presumably|possibly)\s+)?"
                     r"(?:due to|secondary to|caused by|from|in the setting of|related to|attributed to)\s+"
                     r"([^.;\n,()]{2,80})", re.I)
_ORGANISM = re.compile(r"\b(?:E\. ?coli|Escherichia coli|Streptococcus pneumoniae|S\. ?pneumoniae|pneumococcal|"
                       r"Staphylococcus aureus|S\. ?aureus|(?-i:MRSA)|(?-i:MSSA)|Klebsiella(?: pneumoniae)?|"
                       r"Pseudomonas(?: aeruginosa)?|group B strep(?:tococcus)?|(?-i:GBS)|Enterococcus(?: faecalis)?|"
                       r"Proteus(?: mirabilis)?|Haemophilus influenzae|influenza [AB]|influenza|(?-i:COVID-19)|"
                       r"(?-i:RSV)|Clostridioides difficile|C\. ?diff(?:icile)?)\b", re.I)
_LOBE = re.compile(r"\b(?:right|left) (?:lower|middle|upper) lobes?\b|\b(?-i:RLL|RML|RUL|LLL|LUL)\b", re.I)
_LATERAL = re.compile(r"\b(bilateral(?:ly)?|right|left)\b", re.I)
_GA = re.compile(r"\b(\d{2})\s*(?:w|wk|wks|weeks?)\s*(?:and\s*)?(\d)\s*(?:d|days?)\b|\b(\d{2})\+(\d)\b|"
                 r"\b(\d{2})\s*(?:weeks?|wks?)(?:\s*(?:of\s+)?(?:gestation|GA))\b", re.I)
_FETUS = re.compile(r"\b(?:twin|baby|fetus)\s+([AB12])\b", re.I)
_POA = re.compile(r"present on admission|\bPOA\b|on admission|on arrival|in the (?:ED|emergency department)|"
                  r"at presentation|presented with|on presentation", re.I)
_LATER = re.compile(r"\bdeveloped\b|new[- ]onset|hospital day \d|post-?op(?:erative(?:ly)?)?\b|overnight", re.I)

LATERAL_FAMILIES = {"pneumonia", "injury", "infection", "pressure_injury", "other", "procedure"}
INFECTION_FAMILIES = {"sepsis", "pneumonia", "infection", "obstetric"}
POSTPARTUM_TERMS = {"postpartum hemorrhage", "uterine atony", "endometritis", "postpartum anemia"}
INTRAPARTUM_TERMS = {"chorioamnionitis", "intrapartum fever", "arrest of dilation", "fetal distress",
                     "second degree perineal laceration"}
OB_FAMILIES = {"hypertensive_pregnancy", "obstetric", "obstetric_hemorrhage"}


def _sections(text: str) -> list[tuple[int, str]]:
    marks = []
    for name, rx in _SECTION_RX:
        marks += [(m.start(), name) for m in rx.finditer(text)]
    return sorted(marks)


def _section_at(marks: list[tuple[int, str]], pos: int) -> str | None:
    cur = None
    for start, name in marks:
        if start > pos:
            break
        cur = name
    return cur


def _segment(text: str, start: int, end: int) -> tuple[int, int]:
    """The sentence around [start, end)."""
    s, e = 0, len(text)
    for m in _SEGMENT_END.finditer(text):
        if m.end() <= start:
            s = m.end()
        elif m.start() >= end:
            e = m.start()
            break
    return s, e


def _window_before(text: str, seg_start: int, start: int, words: int = 7) -> str:
    before = text[seg_start:start]
    cut = list(_TERMINATORS.finditer(before))
    if cut:
        before = before[cut[-1].end():]
    toks = before.split()
    return " ".join(toks[-words:])


def _ts(v: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(v)[:19]) if v else None
    except ValueError:
        return None


def _episode(term: Term, doc_ts: str | None, enc: Encounter) -> str | None:
    if term.concept in POSTPARTUM_TERMS:
        return "postpartum"
    if term.concept in INTRAPARTUM_TERMS:
        return "intrapartum"
    if term.family not in OB_FAMILIES and term.concept not in ("gestational diabetes",):
        return None
    t, delivery, labor = _ts(doc_ts), _ts(enc.delivery_ts), _ts(enc.labor_start_ts)
    if t is None or delivery is None:
        return None
    if t > delivery:
        return None
    if labor is not None and t >= labor:
        return "intrapartum"
    return "antepartum"


def _span(doc: Doc, enc: Encounter, hay: str, start: int, end: int, term: Term, *, section: str | None,
          family_section: bool, turn: dict | None, ga: tuple[int, int] | None) -> dict:
    seg_s, seg_e = _segment(hay, start, end)
    before = _window_before(hay, seg_s, start)
    after = hay[end:seg_e]
    matched = hay[start:end]
    low_matched = matched.lower()
    if family_section or (_PRE_FAMILY.search(before) and not (enc.setting == "obstetric_inpatient"
                                                               and "mother" in before.lower())):
        assertion = "family"
    elif _PRE_NEG.search(before) or _POST_NEG.search(after):
        assertion = "absent"
    elif _PRE_POSSIBLE.search(before) or _POST_POSSIBLE.search(after):
        assertion = "possible"
    elif _PRE_HISTORY.search(before) and term.kind != "procedure":
        assertion = "historical"
    else:
        assertion = "present"
    near = (" ".join(before.split()[-3:]) + " " + low_matched).lower()
    acuity = ("acute_on_chronic" if "acute on chronic" in near else "subacute" if "subacute" in near else
              "acute" if re.search(r"\bacute\b", near) else "chronic" if re.search(r"\bchronic\b", near) else None)
    severity = next((w for w in ("severe", "moderate", "mild") if re.search(rf"\b{w}\b", near)), None)
    laterality = None
    site = None
    if term.family in LATERAL_FAMILIES or term.kind == "procedure":
        lat = _LATERAL.search(hay[max(seg_s, start - 30):min(seg_e, end + 30)])
        if lat:
            w = lat.group(1).lower()
            laterality = "bilateral" if w.startswith("bilateral") else w
    if term.family == "pneumonia":
        lobe = _LOBE.search(hay[seg_s:seg_e])
        if lobe:
            site = lobe.group(0)
            laterality = laterality or ("right" if site.upper().startswith(("R", "RIGHT")) else "left")
    organism = None
    if term.family in INFECTION_FAMILIES:
        org = _ORGANISM.search(hay[seg_s:seg_e])
        organism = org.group(0) if org else None
    causes = []
    m = _DUE_TO.match(hay[end:seg_e])
    if m:
        words = m.group(1).strip()
        words = re.split(r"\s+(?:and|with|without|which|that)\s+", words)[0].strip()
        inner = find_terms(words)
        causes.append({"concept": inner[0][2].concept if inner else words.lower(), "text": words, "span_id": None})
    doc_ts = (turn or {}).get("ts") or doc.service_from or doc.ts_start
    seg_text = hay[seg_s:seg_e]
    onset = ("present_on_admission" if _POA.search(seg_text) or doc.note_kind in ("ed", "hp")
             or section in ("chief_complaint", "hpi") else
             "after_admission" if _LATER.search(seg_text) else "unknown")
    fetus = _FETUS.search(seg_text)
    pregnancy_ga = None
    if ga and (term.family in OB_FAMILIES or term.concept in ("gestational diabetes", "cesarean delivery",
                                                              "vaginal delivery")):
        pregnancy_ga = {"weeks": ga[0], "days": ga[1]}
    if turn is not None:
        span_id = f"{doc.transcript_id}#{turn['turn']}:{start}-{end}"
    else:
        span_id = f"{doc.note_id}:{start}-{end}"
    quals = [w for w in ("type 2", "type 1", "with severe features", "hypoxic", "hypercapnic", "metabolic", "toxic",
                         "diastolic", "systolic", "community-acquired", "stage 3a", "stage 3b", "stage 4")
             if w in low_matched]
    return {
        "span_id": span_id, "doc_id": doc.doc_id, "source": doc.kind, "note_id": doc.note_id,
        "transcript_id": doc.transcript_id, "turn": turn["turn"] if turn else None, "start": start, "end": end,
        "text": matched, "concept": term.concept, "kind": term.kind, "assertion": assertion,
        "timing": {"episode": _episode(term, doc_ts, enc), "onset": onset, "date": None, "date_text": None,
                   "documented_ts": doc_ts},
        "acuity": acuity, "severity": severity, "laterality": laterality, "site": site, "organism": organism,
        "due_to": causes, "qualifiers": quals, "index_terms": list(term.index),
        "speaker_role": (turn or {}).get("role") if turn else doc.author_role,
        "author_role": doc.author_role if doc.kind == "note" else None,
        "provider_documentation": doc.provider_documentation,
        "pregnancy": {"fetus": fetus.group(1).upper() if fetus else None, "gestational_age": pregnancy_ga},
        "section": "history" if section == "family" else section, "path": "fallback", "family": term.family,
    }


def _ga(text: str) -> tuple[int, int] | None:
    m = _GA.search(text)
    if not m:
        return None
    g = m.groups()
    weeks, days = (g[0], g[1]) if g[0] else (g[2], g[3]) if g[2] else (g[4], None)
    w = int(weeks)
    return (w, int(days or 0)) if 4 <= w <= 45 else None


def extract_doc(doc: Doc, enc: Encounter) -> list[dict]:
    spans = []
    if doc.kind == "note":
        marks = _sections(doc.text)
        ga = _ga(doc.text) if enc.setting in ("obstetric_inpatient",) or enc.delivery_ts else None
        for start, end, term in find_terms(doc.text):
            section = _section_at(marks, start)
            spans.append(_span(doc, enc, doc.text, start, end, term, section=section,
                               family_section=section == "family", turn=None, ga=ga))
    else:
        ga = _ga(doc.body()) if enc.delivery_ts else None
        for turn in doc.turns:
            for start, end, term in find_terms(turn["text"]):
                spans.append(_span(doc, enc, turn["text"], start, end, term, section=None, family_section=False,
                                   turn=turn, ga=ga))
    from .verify import link_causes  # noqa: PLC0415

    link_causes(spans)
    return spans


def extract(enc: Encounter) -> list[dict]:
    """Spans for every document of the encounter."""
    return [s for d in enc.documents for s in extract_doc(d, enc)]
