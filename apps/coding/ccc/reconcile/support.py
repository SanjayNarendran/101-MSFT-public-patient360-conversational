"""Why the record supports a code line, and the evidence behind it.

The linker is deterministic. A diagnosis starts from the note spans the engine's note rules (and the AI reader, when its
cache is there) used to build the code; a code lexicon then adds the clinical indicators that bear on it: a result, an
administration, a vital sign, an order. A procedure or a service line links to its own record: the operative,
anesthesia or visit note of the day, and the result, administration or order behind the charge. A small curated table
covers the lines the linker can't reach, and found_by says so. Every quote is the note's own text at its span; the
export checks each one again against the note text it writes.

Transcript turns are added only as corroboration and labelled clinical indicators: codes never come from a recording.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from ccc import refdata
from ccc.evidence import LAB_LABELS, VITAL_LABELS

from . import rulecite
from .explain import _note_label, _who, code_name, library_url
from .util import dotted, mid_sentence

SPAN_ID = re.compile(r"^([\w-]+):(\d+)-(\d+)$")
NOTE_RANK = {"progress": 0, "discharge": 1, "hp": 2, "clinic": 2, "consult": 3, "op": 3, "delivery": 3,
             "anesthesia": 4, "ed": 4}
NOTE_NOUN = {"hp": "history and physical", "progress": "progress note", "discharge": "discharge summary",
             "ed": "ED provider note", "op": "operative note", "delivery": "delivery summary",
             "anesthesia": "anesthesia note", "clinic": "visit note", "consult": "consultation note"}
STOP = {"of", "the", "and", "with", "without", "unspecified", "other", "due", "to", "in", "or", "not", "elsewhere",
        "classified", "type", "acute", "chronic", "for", "on", "by", "as", "a", "an", "encounter", "use", "long", "term",
        "current", "personal", "history", "mellitus", "complications", "complication", "specified", "site", "status"}

# Sentences: a boundary is a full stop, a blank line, a numbered item, a "Label:" line or an all-capitals heading.
BOUNDARY = re.compile(r"(?<!\d)\.\s+(?:\d+\.\s+)?|\n\s*\n|\n\s*\d+\.\s+|\n(?=[A-Z][A-Za-z ,/&()'-]{0,40}:\s)|"
                      r"\n[A-Z][A-Z ,/&()'-]{2,60}\n")
STOPPER = re.compile(r"(?<!\d)\.(?=\s|$)|\n\s*\n|\n(?=\s*\d+\.\s)|\n(?=[A-Z][A-Z ,/&()'-]{2,60}\n)")
ASSESSMENT = re.compile(r"^(?:ASSESSMENT AND PLAN|ASSESSMENT/PLAN|ASSESSMENT|IMPRESSION|DISCHARGE DIAGNOS[EI]S|"
                        r"POSTOPERATIVE DIAGNOS[EI]S|DIAGNOS[EI]S)\s*$|^Assessment and plan:", re.M)

# --- the code lexicon: clinical indicators by ICD-10-CM code (undotted, matched from the start) ---------------------
# (table, what, how): lab and vital by test or measure, picked by max, min, first, last or "positive"; mar by drug;
# order by kind and detail.
DX_INDICATORS: list[tuple[str, list[tuple]]] = [
    (r"A4[01]", [("lab", "lactate", "max"), ("lab", "blood_culture", "positive"),
                 ("mar", r"ceftriaxone|cefepime|piperacillin|vancomycin|meropenem")]),
    (r"J1[2-8]", [("order", r"imaging_result", r"\bchest\b"), ("mar", r"ceftriaxone|azithromycin|cefpodoxime")]),
    (r"R652", [("lab", "lactate", "max"), ("lab", "creatinine", "max")]),
    (r"N17", [("lab", "creatinine", "max")]),
    (r"N18|E112", [("lab", "egfr", "min"), ("lab", "creatinine", "first")]),
    (r"E116", [("lab", "glucose", "max"), ("mar", r"insulin")]),
    (r"E11", [("lab", "hba1c", "last"), ("lab", "glucose", "max")]),
    (r"D63|D62|O9081", [("lab", "hgb", "min"), ("mar", r"red blood cells")]),
    (r"G934", [("vital", "cam_icu", "positive"), ("vital", "gcs", "min")]),
    (r"R0902", [("vital", "spo2", "min"), ("vital", "o2_lpm", "max")]),
    (r"R50", [("vital", "temp_c", "max")]),
    (r"R05", [("mar", r"guaifenesin|benzonatate|dextromethorphan")]),
    (r"R91", [("order", r"imaging_result", r"\bchest\b")]),
    (r"I1[0-6]", [("mar", r"lisinopril|amlodipine|hydrochlorothiazide|losartan|metoprolol|chlorthalidone")]),
    (r"I25", [("mar", r"clopidogrel|aspirin|simvastatin|atorvastatin|rosuvastatin")]),
    (r"E78", [("mar", r"simvastatin|atorvastatin|rosuvastatin|pravastatin")]),
    (r"Z794", [("mar", r"insulin"), ("order", r"medication", r"insulin")]),
    (r"Z7902", [("mar", r"clopidogrel|aspirin"), ("order", r"medication", r"clopidogrel|aspirin")]),
    (r"O1[1-6]", [("vital", "sbp", "max"), ("lab", "protein_creatinine_ratio", "max"),
                  ("mar", r"labetalol|magnesium|nifedipine|hydralazine")]),
    (r"O62", [("vital", "cervix_cm", "max"), ("mar", r"oxytocin")]),
    (r"O72", [("vital", "qbl_ml", "max"), ("mar", r"carboprost|tranexamic|misoprostol|methylergonovine")]),
    (r"Z37", [("order", r"surgery", r"cesarean|delivery")]),
    (r"Z38", [("order", r"admission", r"newborn")]),
    (r"Z23", [("mar", r"vaccine")]),
    (r"S83|M94", [("order", r"surgery", r"arthroscopy")]),
    (r"J4[34]", [("mar", r"albuterol|tiotropium|ipratropium|budesonide")]),
]

# Note statements for the diagnoses the note rules don't quote (the outcome of delivery, weeks of gestation, the
# newborn's codes), searched in the encounter's signed provider notes, the first kinds first.
DX_PATTERNS: dict[str, tuple[list[str], list[str]]] = {
    "Z370": ([r"\b(?:Female|Male), live born, single\b[^.\n]*", r"\bLive (?:female|male) infant\b[^.\n]*"],
             ["delivery", "op"]),
    "Z3A": ([r"\bGestational age at delivery \d+ weeks(?: \d days)?", r"\bat \d+ weeks \d days\b"],
            ["delivery", "hp"]),
    "Z3801": ([r"\bsingle liveborn, delivered by cesarean\b", r"\bborn at \d+ weeks[^.\n]{0,40}\bcesarean\b[^.\n]*",
               r"\bborn by cesarean\b[^.\n]*"], ["discharge", "hp", "progress"]),
    "G9340": ([r"\bAcute encephalopathy\b[^.\n]*"], ["ed", "hp", "progress"]),
    "Z3800": ([r"\bborn at \d+ weeks[^.\n]{0,40}\bvaginal\b[^.\n]*"], ["hp", "progress", "discharge"]),
    "Z23": ([r"\bHepatitis B vaccine given\b[^.\n]*", r"\bHepatitis B vaccine\b[^.\n]*"],
            ["progress", "hp", "discharge"]),
}

# Procedures (ICD-10-PCS): the note statement, then the order or administration behind it.
PX_LINKS: dict[str, dict] = {
    "10D00Z1": {"notes": [r"\b(?:Primary|Repeat) low transverse cesarean delivery\b[^.\n]*"], "kinds": ["op"],
                "orders": [(r"surgery", r"cesarean")], "what": "the low transverse cesarean delivery"},
    "0U7C7DJ": {"notes": [r"\bTranscervical balloon placed\b[^.\n]*", r"\btranscervical balloon\b"],
                "kinds": ["progress", "hp"], "orders": [(r"procedure", r"balloon placed")],
                "what": "the transcervical balloon for cervical ripening"},
    "3E033VJ": {"notes": [r"\bon oxytocin\b[^.\n]*", r"\boxytocin\b[^.\n]*"], "kinds": ["progress", "hp"],
                "mar": r"oxytocin", "what": "the oxytocin infusion"},
    "10907ZC": {"notes": [r"\bArtificial rupture of membranes\b[^.\n]*"], "kinds": ["progress"],
                "orders": [(r"procedure", r"rupture of membranes")], "what": "the artificial rupture of membranes"},
    "30233N1": {"notes": [r"\bWill transfuse\b[^.\n]*", r"\btransfus\w*\b[^.\n]*"], "kinds": ["progress"],
                "mar": r"red blood cells", "orders": [(r"transfusion", r"")], "what": "the red cell transfusion"},
    "3E0234Z": {"notes": [r"\bHepatitis B vaccine given\b[^.\n]*", r"\bHepatitis B vaccine\b[^.\n]*"],
                "kinds": ["progress", "hp"], "mar": r"vaccine", "what": "the hepatitis B vaccine"},
}

# Service lines: the evidence behind the charge, and the rule it rests on.
EM_FAMILY = {**{c: "ed" for c in ("99281", "99282", "99283", "99284", "99285")},
             **{c: "hospital_initial" for c in ("99221", "99222", "99223")},
             **{c: "hospital_subsequent" for c in ("99231", "99232", "99233")},
             **{c: "discharge" for c in ("99238", "99239")},
             **{c: "office" for c in ("99202", "99203", "99204", "99205", "99212", "99213", "99214", "99215",
                                      "G2211")},
             "99460": "newborn_initial", "99462": "newborn_subsequent"}
EM_NOTE_KIND = {"ed": ["ed"], "hospital_initial": ["hp"], "hospital_subsequent": ["progress"],
                "discharge": ["discharge"], "office": ["clinic"], "newborn_initial": ["hp"],
                "newborn_subsequent": ["progress"]}
EM_RULE = {"ed": "EM-MDM-ED", "hospital_initial": "EM-MDM-HOSPITAL", "hospital_subsequent": "EM-MDM-HOSPITAL",
           "discharge": "EM-MDM-HOSPITAL", "office": "EM-MDM-OFFICE", "newborn_initial": "EM-NEWBORN",
           "newborn_subsequent": "EM-NEWBORN"}
PROC_LINKS: dict[str, dict] = {
    "29881": {"kinds": ["op"], "notes": [r"\bpartial medial meniscectomy\b"], "orders": [(r"surgery", r"arthroscopy")],
              "rules": ["CPT-HCPCS-CODE-SET"], "what": "the partial medial meniscectomy"},
    "29877": {"kinds": ["op"], "notes": [r"\bchondroplasty\b"], "rules": ["NCCI-CH4-E6"],
              "what": "the chondroplasty, which NCCI includes in 29881 on the same knee"},
    "01400": {"kinds": ["anesthesia"], "notes": [r"\bTotal anesthesia time: \d+ minutes\b"],
              "also": [r"\bAnesthesia start \d{1,2}:\d{2}", r"\bAnesthesia end \d{1,2}:\d{2}"],
              "rules": ["ANES-BASE-TIME"], "what": "the knee surgery"},
    "01967": {"kinds": ["anesthesia"], "notes": [r"\bTotal labor analgesia time: \d+ minutes\b"],
              "also": [r"\bAnesthesia start \d{1,2}:\d{2}(?= at the bedside)",
                       r"\bAnesthesia end for labor analgesia \d{1,2}:\d{2}"],
              "rules": ["ANES-BASE-TIME"], "what": "the labor epidural"},
    "01968": {"kinds": ["anesthesia"], "notes": [r"\bTotal anesthesia time for the cesarean: \d+ minutes\b"],
              "also": [r"\bAnesthesia start \d{1,2}:\d{2}(?= in the operating room)", r"\bAnesthesia end \d{1,2}:\d{2}"],
              "rules": ["ANES-BASE-TIME"], "what": "the cesarean, through the labor epidural"},
    "59510": {"kinds": ["op"], "notes": [r"\b(?:Primary|Repeat) low transverse cesarean delivery\b[^.\n]*"],
              "orders": [(r"surgery", r"cesarean")], "rules": ["OB-GLOBAL-2026"],
              "what": "the cesarean delivery that the global package bills with the prenatal and postpartum care"},
}
# Facility charge lines: the result, administration or order behind each.
LAB_LINES = {"85025": ("wbc", "The blood count with differential"), "80048": ("creatinine", "The basic metabolic panel"),
             "83605": ("lactate", "The lactate"), "84484": ("troponin", "The troponin"), "83880": ("bnp", "The BNP"),
             "87040": ("blood_culture", "The blood culture")}
DRUG_LINES = {"J0696": (r"ceftriaxone", 250.0), "J0456": (r"azithromycin", 500.0)}
INFUSION_LINES = {"96365": "first", "96367": "sequential"}

# Curated links where the linker can't reach: (csn, code) -> evidence. Each names what it links and why.
CURATED: dict[tuple[str, str], dict] = {
    # The first prenatal visit has vitals and a recording but no note of its own; the delivery H&P records the care.
    ("9100000051", "0500F"): {"notes": [("c5-n01", r"Prenatal care with our practice since \d+ weeks, \d+ visits")],
                              "vitals": [("9100000051", "sbp", "first")], "rules": ["OB-GLOBAL-2026"],
                              "why": "the first prenatal visit has no note of its own"},
    # Its diagnosis: a first pregnancy, seen from 7 weeks with normal pressures, so normal and in the first trimester
    ("9100000051", "Z3401"): {"notes": [("c5-n01", r"Prenatal care with our practice since \d+ weeks, \d+ visits"),
                                        ("c5-n01", r"G1P0\. This is her first pregnancy")],
                              "vitals": [("9100000051", "sbp", "first")], "rules": ["GL-CH15-ROUTINE-PRENATAL"],
                              "why": "the first prenatal visit has no note of its own"},
}
# The words notes use for a code, where they differ from its title (picked over the title's own words)
KEY_WORDS = {"O621": r"arrest of dilation|arrest of labor|secondary arrest", "N179": r"acute kidney injury|\bAKI\b",
             "O1414": r"preeclampsia with severe features", "O721": r"postpartum hemorrhage|uterine atony",
             "D631": r"anemia", "E1122": r"diabetic kidney disease|kidney disease", "Z87891": r"smok|tobacco|pack",
             "Z9221": r"chemotherapy", "I69311": r"memory", "R918": r"opacity|chest x-ray", "S83231A": r"complex tear",
             "M94261": r"chondromalacia", "E1165": r"hyperglycemia|glucose", "E781": r"triglyceride|hypertriglycer"}
# What the note says for a code, in its own words, and what those words mean for the code. code (undotted) ->
# (pattern for the note's words, found in the quoted sentence; how the summary says them, {p} for the words; what they
# mean for the code where its title says more than the note: an organism, a type or a cause the note doesn't name, or
# the rule that turns the words into the code). The summary repeats the note's words as they are.
IV_H = ", and the note calls the pneumonia suspected, which an outpatient claim doesn't code (IV.H)"
CODE_SENSE: dict[str, tuple[str, str, str | None]] = {
    "A419": (r"sepsis (?:secondary to|due to|from) [^.;\n]*?pneumonia", "{p}", " and names no organism"),
    "J189": (r"(?:right lower lobe )?community-acquired pneumonia", "{p}", " and names no organism"),
    "R6520": (r"new organ dysfunction \([^)]*\)", "sepsis with {p}", " and names no septic shock"),
    "N179": (r"acute kidney injury[^.;,\n]*", "{p}", " and names no tubular, cortical or medullary necrosis"),
    "N184": (r"chronic kidney disease,? stage 4", "{p}", None),
    "E1122": (r"(?:insulin-treated )?type 2 diabetes with diabetic kidney disease", "{p}", None),
    "E1165": (r"type 2 diabetes mellitus with hyperglycemia", "{p}", None),
    "D631": (r"anemia of chronic kidney disease", "{p}", None),
    "E781": (r"hypertriglyceridemia", "{p}", None),
    "G9341": (r"acute metabolic encephalopathy[^.;,\n]*", "{p}", None),
    "G9340": (r"acute encephalopathy(?:, likely [^.;,\n]*)?", "{p}", None),
    "I2510": (r"coronary artery disease(?:, stable)?", "{p}", " and names no angina or bypass graft"),
    "R0902": (r"hypoxemia[^.;\n]*", "{p}", None),
    "Z794": (r"insulin[^.;\n]*", "lists {p} among the medicines", None),
    "Z7902": (r"clopidogrel[^.;\n]*", "lists {p} among the medicines", None),
    "Z85118": (r"(?:a )?history of stage I lung cancer(?: treated with chemotherapy)?", "{p}", None),
    "Z9221": (r"(?:a )?history of stage I lung cancer treated with chemotherapy|treated with chemotherapy", "{p}",
              None),
    "Z87891": (r"former smoker[^.;]*", "{p}", None),
    "E785": (r"hyperlipidemia", "{p}", " and names no type"),
    "I10": (r"hypertension", "{p}", " and names no cause"),
    "I69311": (r"(?:ischemic )?stroke in \d{4} with a residual memory deficit", "{p}", None),
    "R051": (r"acute cough(?: with fever)?", "{p}", IV_H),
    "R509": (r"(?:acute cough with )?fever", "{p}", IV_H),
    "R918": (r"patchy opacity at the right lung\s+base[^.;]*", "a chest x-ray with {p}", IV_H),
    "Z853": (r"breast cancer in \d{4},? treated,?\s+no recurrence", "{p}", None),
    "J439": (r"emphysema(?:, stable)?", "{p}", " and names no type"),
    "M94261": (r"grade 3 chondromalacia of the medial femoral condyle, right knee", "{p}", None),
    "S83231A": (r"(?:right knee )?complex tear of the posterior horn of the (?:right )?medial meniscus"
                r"(?: from the August injury)?", "{p}", ", under active treatment"),
    "Z8673": (r"(?:ischemic )?stroke in \d{4} without residual\s+deficits", "{p}", None),
    "Z85038": (r"colon cancer in \d{4}[^.]*", "{p}", None),
    "E119": (r"type 2 diabetes mellitus on insulin", "{p}", " and names no complication"),
    "Z09": (r"hospital follow-up for [^.;\n]*", "{p}", None),
    "Z8701": (r"hospital follow-up for sepsis due to right lower lobe pneumonia, resolved|pneumonia, resolved",
              "{p}", None),
    "O1414": (r"preeclampsia with severe features", "{p}", ", and the delivery took place in this stay"),
    "O621": (r"arrest of dilation(?:: no cervical change at \d+ cm[^.;]*)?", "{p}",
             ", an arrested active phase of labor, which O62.1 includes"),
    "O721": (r"uterine atony with postpartum hemorrhage", "{p}", None),
    "Z370": (r"female, live born, single", "the infant as {p}", None),
    "Z3A37": (r"gestational age at delivery \d+ weeks(?: \d days)?", "{p}", None),
    "Z3801": (r"(?:healthy term female infant, )?single liveborn, delivered by cesarean|term female born at[^.]*?"
              r"cesarean delivery", "{p}", None),
    "Z23": (r"hepatitis B vaccine given[^.]*", "{p}", None),
    "Z3401": (r"prenatal care with our practice since \d+ weeks", "{p}",
              " in her first pregnancy, and 7 weeks is in the first trimester"),
}
UNCERTAIN = re.compile(r"\b(?:likely|probable|probably|suspected|possible|possibly|presumed|rule out|versus)\b", re.I)

# A visit whose note isn't signed yet: the signed record that documents the same condition elsewhere for the patient.
RELATED = {"Z8701": ["J189", "J13", "A419"], "E119": ["E1122", "E1165"], "Z794": ["Z794"], "Z7902": ["Z7902"],
           "I2510": ["I2510"]}
FOLLOW_UP = r"\bDr\. \w+, his PCP, in [^.\n]*|\b[Ff]ollow[- ]?up (?:with|in|at) [^.\n]*"
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


# --- small helpers ------------------------------------------------------------------------------------------------------
def signed(n: dict) -> bool:
    return bool(n.get("signed_ts")) and not n.get("pending_signature")


def _day(x) -> dt.date | None:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def _long(d) -> str:
    d = _day(d)
    return f"{d.day} {d:%B}" if d else ""


def _num(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return f"{v:g}" if isinstance(v, float) else str(v)


def _trim(text: str, s: int, e: int) -> tuple[int, int]:
    """Whitespace, a list number and trailing punctuation off both ends; a span that starts or stops inside a word
    takes the whole word."""
    while 0 < s < len(text) and text[s - 1].isalnum() and text[s].isalnum():
        s -= 1
    while 0 < e < len(text) and text[e - 1].isalnum() and text[e].isalnum():
        e += 1
    while s < e and text[s].isspace():
        s += 1
    m = re.match(r"\d+\.\s+", text[s:e])
    if m:
        s += m.end()
    while e > s and (text[e - 1].isspace() or text[e - 1] in ",;:"):
        e -= 1
    return s, e


def sentence_span(text: str, a: int, b: int, cap: int = 280) -> tuple[int, int]:
    """The sentence around [a, b): from the last boundary before it to the next full stop, trimmed. A sentence longer
    than `cap` gives the clause around the match instead."""
    s = 0
    for m in BOUNDARY.finditer(text):
        if m.end() > a:
            break
        s = m.end()
    stop = STOPPER.search(text, b)
    e = (stop.start() + (1 if text[stop.start()] == "." else 0)) if stop else len(text)
    s, e = _trim(text, s, e)
    if e - s > cap:
        cs = max([text.rfind(x, s, a) for x in (", ", "; ", ": ")] + [-1])
        cs = s if cs < s else cs + 2
        ce = min([i for i in (text.find(x, b, e) for x in (", ", "; ")) if i != -1] + [e])
        s, e = _trim(text, cs, max(ce, b))
    return s, e


def verify(text: str, start, end, quote: str | None) -> bool:
    """The quote is the note's own text at its span, word for word."""
    return isinstance(start, int) and isinstance(end, int) and quote is not None and text[start:end] == quote


# --- citations ----------------------------------------------------------------------------------------------------------
def _blank() -> dict:
    return {"kind": None, "label": None, "quote": None, "value": None, "detail": None, "note_id": None,
            "span_start": None, "span_end": None, "transcript_id": None, "turn": None, "result_id": None,
            "result_time": None, "rule_id": None, "rule_version": None, "rule_title": None, "url": None,
            "library_url": None}


def note_cite(n: dict, s: int, e: int, how: str) -> dict:
    text = n.get("text") or ""
    return {**_blank(), "kind": "note", "label": _note_label(n), "quote": text[s:e],
            "detail": None if signed(n) else "unsigned draft", "note_id": n["note_id"], "span_start": s,
            "span_end": e, "result_time": n.get("signed_ts") or n.get("service_from"),
            "_signed": signed(n), "_note": n, "_how": how}


def _find_note(notes: list[dict], patterns: list[str], kinds: list[str] | None = None, on: dt.date | None = None,
               author: str | None = None, signed_only: bool = True) -> tuple[dict, int, int] | None:
    """The first sentence in the provider notes that matches a pattern: the listed note kinds first, then a note of the
    same day, then the charge's own provider."""
    cands = [n for n in notes if n.get("provider_documentation") and (signed(n) or not signed_only)]
    if kinds:
        cands = [n for n in cands if n.get("kind") in kinds] or []

    def rank(n):
        k = (kinds or []).index(n.get("kind")) if kinds and n.get("kind") in kinds else 9
        same_day = 0 if on and _day(n.get("service_from") or n.get("signed_ts")) == on else 1
        mine = 0 if author and n.get("author_id") == author else 1
        return (same_day, mine, k, n.get("signed_ts") or dt.datetime.max)

    for pat in patterns:
        for n in sorted(cands, key=rank):
            m = re.search(pat, n.get("text") or "", re.I)
            if m:
                s, e = sentence_span(n["text"], m.start(), m.end())
                return n, s, e
    return None


def _assessment(n: dict) -> tuple[int, int] | None:
    """The first statement under the note's assessment (or impression, or discharge diagnoses)."""
    text = n.get("text") or ""
    m = ASSESSMENT.search(text)
    if not m:
        return None
    rest = re.search(r"\S", text[m.end():])
    if not rest:
        return None
    a = m.end() + rest.start()
    return sentence_span(text, a, a + 1)


def _result_id(refs: dict, table: str, csn: str, what: str, ts) -> str | None:
    t = ts if isinstance(ts, dt.datetime) else None
    return refs.get((table, str(csn), what, t.strftime("%Y-%m-%dT%H:%M"))) if t else None


def _value(v, unit) -> str:
    unit = str(unit or "").strip()
    unit = {"10*3/uL": "K/uL", "{INR}": "", "Cel": "\u00b0C"}.get(unit, unit)
    if unit in ("{result}", "{score}"):
        unit = ""
    return f"{_num(v)}{unit}" if unit == "%" else f"{_num(v)} {unit}".strip()


def lab_cite(r: dict, refs: dict) -> dict:
    value = r.get("text") if r.get("value") is None else _value(r["value"], r.get("unit"))
    return {**_blank(), "kind": "lab", "label": LAB_LABELS.get(r["test"], r["test"].replace("_", " ").capitalize()),
            "value": value, "detail": r.get("text") if r.get("value") is not None else None,
            "result_id": _result_id(refs, "lab", r["csn"], r["test"], r["ts"]), "result_time": r["ts"],
            "_what": r["test"], "_row": r}


def vital_cite(r: dict, refs: dict) -> dict:
    lab, unit = VITAL_LABELS.get(r["measure"], (r["measure"].replace("_", " ").capitalize(), ""))
    value = r.get("text") if r.get("value") is None else _value(r["value"], unit)
    return {**_blank(), "kind": "vital", "label": lab, "value": value,
            "result_id": _result_id(refs, "flowsheet", r["csn"], r["measure"], r["ts"]), "result_time": r["ts"],
            "_what": r["measure"], "_row": r}


def mar_cite(r: dict, refs: dict) -> dict:
    drug = r.get("drug") or "medication"
    dose = " ".join(str(x) for x in (r.get("dose"), r.get("unit"), r.get("route")) if x)
    return {**_blank(), "kind": "med", "label": drug[:1].upper() + drug[1:], "value": dose or None,
            "detail": r.get("order_reason"), "result_id": _result_id(refs, "mar", r["csn"], drug, r["ts"]),
            "result_time": r["ts"], "_what": drug, "_row": r}


def order_cite(r: dict, refs: dict) -> dict:
    detail = r.get("detail") or r.get("kind") or "Order"
    return {**_blank(), "kind": "order", "label": detail if len(detail) <= 90 else detail[:87].rsplit(" ", 1)[0] + "…",
            "value": None, "detail": (r.get("kind") or "").replace("_", " ") or None,
            "result_id": refs.get(("order", str(r["csn"]), r.get("kind"), str(r.get("ts")), r.get("detail"))),
            "result_time": r.get("ts"), "_what": r.get("kind"), "_row": r}


def transcript_cite(t: dict, tu: dict) -> dict:
    who = tu.get("speaker") or ""
    return {**_blank(), "kind": "transcript",
            "label": f"Clinical indicator: {t.get('title') or 'Recorded conversation'}, turn {tu.get('turn')}"
                     + (f" ({who})" if who else ""),
            "quote": tu.get("text"), "detail": "Clinical indicator only; codes never come from the recording.",
            "transcript_id": t["transcript_id"], "turn": tu.get("turn"), "result_time": tu.get("ts")}


def rule_cite(rule_id: str, on, con) -> dict | None:
    r = rulecite.version_on(rule_id, on, con)
    if not r:
        return None
    kind = ("payer_policy" if r["kind"] == "payer_policy" else "quality_measure" if r["kind"] == "quality" else
            "cms_rule" if r["kind"] == "edit" or rule_id.startswith(("NCCI", "MSDRG", "OPPS", "ANES", "CPT-HCPCS"))
            else "guideline")
    return {**_blank(), "kind": kind, "label": r["title"], "detail": r["citation"], "rule_id": rule_id,
            "rule_version": r["version"], "rule_title": r["title"], "url": r["url"],
            "library_url": library_url(rule_id)}


# --- picking the indicators ---------------------------------------------------------------------------------------------
def _pick(spec: tuple, cx: dict) -> dict | None:
    table = spec[0]
    if table == "lab":
        rows = [r for r in cx["lab"] if r.get("test") == spec[1] and r.get("ts")]
        if spec[2] == "positive":
            rows = [r for r in rows if re.search(r"positive|grew|growth|streptococc|staphylococc|E\. coli",
                                                 str(r.get("text") or ""), re.I)]
            return lab_cite(rows[0], cx["refs"]) if rows else None
        return lab_cite(_agg(rows, spec[2]), cx["refs"]) if rows else None
    if table == "vital":
        rows = [r for r in cx["flowsheet"] if r.get("measure") == spec[1] and r.get("ts")]
        if spec[2] == "positive":
            rows = [r for r in rows if re.search(r"positive", str(r.get("text") or r.get("value") or ""), re.I)]
            return vital_cite(rows[0], cx["refs"]) if rows else None
        rows = [r for r in rows if r.get("value") is not None]
        return vital_cite(_agg(rows, spec[2]), cx["refs"]) if rows else None
    if table == "mar":
        rows = sorted((r for r in cx["mar"] if r.get("ts") and re.search(spec[1], r.get("drug") or "", re.I)),
                      key=lambda r: r["ts"])
        return mar_cite(rows[0], cx["refs"]) if rows else None
    if table == "order":
        rows = sorted((r for r in cx["orders"] if r.get("ts") and re.search(spec[1], r.get("kind") or "", re.I)
                       and re.search(spec[2], r.get("detail") or "", re.I)), key=lambda r: r["ts"])
        return order_cite(rows[0], cx["refs"]) if rows else None
    return None


def _agg(rows: list[dict], how: str) -> dict:
    rows = sorted(rows, key=lambda r: r["ts"])
    if how in ("max", "min"):
        num = [r for r in rows if isinstance(r.get("value"), (int, float))]
        if num:
            return (max if how == "max" else min)(num, key=lambda r: r["value"])
    return rows[-1] if how == "last" else rows[0]


def indicators(code: str, cx: dict, limit: int = 2) -> list[dict]:
    specs = next((v for pat, v in DX_INDICATORS if re.match(pat, code)), [])
    out = []
    for spec in specs:
        c = _pick(spec, cx)
        if c and c.get("result_id") and not any(x.get("result_id") == c["result_id"] for x in out):
            out.append(c)
        if len(out) >= limit:
            break
    return out


# --- the note's own words for a code -----------------------------------------------------------------------------------
def _ws(t: str | None) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def _lower_first(t: str) -> str:
    """A note's words inside a sentence: the first letter lowered unless the first word is an abbreviation."""
    w = t.split(" ", 1)[0]
    return t if len(w) > 1 and (w.isupper() or any(ch.isdigit() for ch in w)) else t[:1].lower() + t[1:]


def _clause_at(q: str, a: int, b: int, cap: int = 130) -> str:
    """The clause around [a, b) of a quote: from the last comma, semicolon or colon before it to the next one after."""
    s0 = max([q.rfind(x, 0, a) for x in (", ", "; ", ": ")] + [-1])
    s0 = 0 if s0 < 0 else s0 + 2
    ends = [i for i in (q.find(x, b) for x in (", ", "; ", ". ")) if i != -1]
    e0 = min(ends) if ends else len(q)
    out = q[s0:e0].strip(" ,;:.")
    return out if len(out) <= cap else out[:cap].rsplit(" ", 1)[0]


def phrase(code: str, quote: str | None) -> str | None:
    """The note's own words for the code in a quoted sentence, as the note wrote them."""
    q = _ws(quote)
    if not q:
        return None
    spec = CODE_SENSE.get(code)
    m = re.search(spec[0], q, re.I) if spec else None
    if m:
        return _lower_first(m.group(0).strip(" ,;:."))
    pat = KEY_WORDS.get(code)
    m = re.search(pat, q, re.I) if pat else None
    if m:
        return _lower_first(_clause_at(q, m.start(), m.end()))
    q = re.sub(r"^[A-Z][A-Z ,/&()'-]{2,60} (?=[A-Z][a-z])", "", q)
    return _lower_first(_clause_at(q, 0, 0))


def _title(code: str, on) -> str:
    """The code's title inside the sentence's parentheses: its own parentheses become brackets."""
    t = mid_sentence(code_name(code, on) or dotted(code))
    return t.replace("(", "[").replace(")", "]")


def dx_words(code: str, quote: str | None, uncertain_ok: bool = True) -> str:
    """What the note documents, in its words, and what they mean for the code: "documents acute kidney injury on
    chronic kidney disease stage 4 and names no tubular, cortical or medullary necrosis"."""
    p_ = phrase(code, quote) or "it"
    spec = CODE_SENSE.get(code)
    wrap, means = (spec[1], spec[2]) if spec else ("{p}", None)
    if code == "G9340":
        means = (", and a physician's claim leaves out a cause the note calls likely (IV.H)"
                 if UNCERTAIN.search(p_) else " and names no type")
    if code == "R6520":
        q = _ws(quote)
        m = re.search(CODE_SENSE["R6520"][0], q, re.I)
        d = None if m else re.search(r"([^.;:]*?\bdue to sepsis)\b", q, re.I)
        if d:
            return (f"documents {_lower_first(d.group(1).strip())}, an organ dysfunction it puts down to the sepsis, "
                    f"and names no septic shock")
    said = wrap.format(p=p_)
    if means and means.startswith(" and ") and "," in p_:
        means = "," + means
    return (said if said.startswith("lists ") else f"documents {said}") + (means or "")


def applies(code: str, on) -> str:
    return f"{dotted(code)} ({_title(code, on)}) applies"


def _in_assessment(text: str, a: int) -> bool:
    m = ASSESSMENT.search(text)
    return bool(m and m.start() < a)


def _statement_in(n: dict, code: str, rec: dict) -> tuple[int, int] | None:
    """Where a note states the code: in its assessment first, then anywhere; the engine's own span in it first, then
    the note's words for the code."""
    text = n.get("text") or ""
    cands: list[tuple[int, int, int]] = []
    for sid in rec.get("span_ids") or []:
        m = SPAN_ID.match(sid)
        if m and m.group(1) == n["note_id"]:
            a, b = int(m.group(2)), int(m.group(3))
            if 0 <= a < b <= len(text):
                a, b = _trim(text, a, b)
                cands.append((0, *(sentence_span(text, a, b) if b - a < 40 else (a, b))))
    pats = [CODE_SENSE[code][0]] if code in CODE_SENSE else []
    pats += [KEY_WORDS[code]] if code in KEY_WORDS else []
    pats += next((v[0] for k, v in DX_PATTERNS.items() if code.startswith(k)), [])
    for k, pat in enumerate(pats, 1):
        for m in re.finditer(pat, text, re.I):
            cands.append((k, *sentence_span(text, m.start(), m.end())))
    if not cands:
        return None
    sense = CODE_SENSE.get(code, (None,))[0]
    best = min(cands, key=lambda c: (0 if sense and re.search(sense, _ws(text[c[1]:c[2]]), re.I) else 1,
                                     0 if _in_assessment(text, c[1]) else 1, c[0], c[1]))
    return best[1], best[2]


def _pro_quotes(ln: dict, cx: dict) -> list[dict]:
    """A physician's claim diagnosis rests on that physician's signed note of the date of service; failing that, on
    the signed note another physician wrote that day (an anesthesiologist bills the surgeon's diagnosis)."""
    code, rec = ln["code"], ln.get("rec") or {}
    out: list[dict] = []
    charges = sorted(ln.get("pro_charges") or [], key=lambda c: str(c.get("dos") or ""))
    provider_notes = [n for n in cx["enc_notes"] if n.get("provider_documentation") and signed(n)]
    for mine_only in (True, False):
        for ch in charges:
            dos = _day(ch.get("dos"))
            cands = [n for n in provider_notes if (n.get("author_id") == ch.get("prov_id")) == mine_only]
            prefer = PREFER_KINDS.get(code) or []
            cands.sort(key=lambda n: (0 if _day(n.get("service_from") or n.get("signed_ts")) == dos else 1,
                                      prefer.index(n.get("kind")) if n.get("kind") in prefer else len(prefer),
                                      NOTE_RANK.get(n.get("kind") or "", 5)))
            for n in cands:
                if n["note_id"] in {q["note_id"] for q in out}:
                    continue
                hit = _statement_in(n, code, rec)
                if hit:
                    out.append(note_cite(n, hit[0], hit[1], "rules"))
                    break
            if len(out) >= 2:
                return out
        if out:
            return out
    return out


def _literal_first(code: str, quotes: list[dict], cx: dict) -> list[dict]:
    """Lead with a signed statement in the note's words for the code, when the quotes so far don't have them."""
    spec = CODE_SENSE.get(code)
    if not spec or any(q.get("_signed") and re.search(spec[0], _ws(q["quote"]), re.I) for q in quotes):
        return quotes
    hit = _find_note(cx["enc_notes"], [spec[0]], PREFER_KINDS.get(code))
    if not hit:
        return quotes
    c = note_cite(hit[0], hit[1], hit[2], "rules")
    return [c] + [q for q in quotes if q["note_id"] != c["note_id"]][:1]


# The note kinds that state a code best, first (the operative note's postoperative diagnosis for a tear it treated)
PREFER_KINDS = {"S83231A": ["op", "hp"], "M94261": ["op"], "O721": ["op", "delivery"], "Z370": ["delivery"],
                "Z3A37": ["delivery"]}


# --- the record rows behind a charge ---------------------------------------------------------------------------------------
def _at(x) -> dt.datetime | None:
    if isinstance(x, dt.datetime):
        return x
    try:
        return dt.datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def basis_rows(ln: dict, cx: dict) -> list[tuple[str, dict]]:
    """The record rows an itemized charge lists in its basis: (table, row), in the basis order."""
    out = []
    for b in (ln.get("acct_line") or {}).get("basis") or []:
        t = _at(b.get("ts"))
        if b.get("table") == "lab":
            r = next((x for x in cx["lab"] if _at(x.get("ts")) == t and x.get("test") == b.get("test")), None)
        elif b.get("table") == "mar":
            r = next((x for x in cx["mar"] if _at(x.get("ts")) == t and x.get("drug") == b.get("drug")), None)
        elif b.get("table") == "orders":
            r = next((x for x in cx["orders"] if _at(x.get("ts")) == t and x.get("kind") == b.get("kind")
                      and x.get("detail") == b.get("detail")), None)
        elif b.get("table") == "flowsheet":
            r = next((x for x in cx["flowsheet"] if _at(x.get("ts")) == t and x.get("measure") == b.get("measure")), None)
        elif b.get("table") == "notes":
            n = cx["notes"].get(b.get("note_id"))
            i = (n or {}).get("text", "").find(b.get("quote") or "\0")
            r = {"note": n, "start": i, "end": i + len(b.get("quote") or "")} if n and i >= 0 else None
        else:
            r = None
        if r is not None:
            out.append((b["table"], r))
    return out


def _cite_row(table: str, r: dict, cx: dict) -> dict | None:
    if table == "lab":
        return lab_cite(r, cx["refs"])
    if table == "mar":
        return mar_cite(r, cx["refs"])
    if table == "orders":
        return order_cite(r, cx["refs"])
    if table == "flowsheet":
        return vital_cite(r, cx["refs"])
    if table == "notes":
        return note_cite(r["note"], r["start"], r["end"], "rules")
    return None


def _lab_draw(code: str, units: int, cx: dict) -> tuple[list[dict], dict | None]:
    """The results behind a laboratory line that has no basis of its own: the panel's draw (the results reported
    together) and the order behind it, or the single test's results."""
    from .charges import PANELS, SINGLE_TESTS  # noqa: PLC0415

    cbc = {"wbc", "hgb", "hct", "platelets", "bands"}
    held = next((p[3] for p in PANELS if p[0] == code), None)
    named = {"85025": r"\bCBC\b", "85027": r"\bCBC\b", "80048": r"\bBMP\b|basic metabolic",
             "80053": r"\bCMP\b|comprehensive metabolic"}.get(code)
    if code in ("85025", "85027"):
        held = cbc
    labs = sorted((r for r in cx["lab"] if r.get("ts")), key=lambda r: r["ts"])
    if held:
        for t in sorted({r["ts"] for r in labs}):
            rows = [r for r in labs if r["ts"] == t and r["test"] in held]
            if len(rows) >= 2:
                return rows, _order_for(t, named, cx)
        return [], None
    test = next((k for k, v in SINGLE_TESTS.items() if v[0] == code), None) or \
        {"87040": "blood_culture", "83605": "lactate"}.get(code)
    rows = [r for r in labs if r["test"] == test][:max(1, units)]
    if code == "87040":
        rows = [r for r in labs if r["test"] == test and re.search(r"collect", r.get("text") or "", re.I)][:max(1, units)]
    words = {"lactate": r"lactate", "troponin": r"troponin", "bnp": r"\bBNP\b", "blood_culture": r"blood culture"}
    return rows, (_order_for(rows[0]["ts"], words.get(test), cx) if rows else None)


def _order_for(t: dt.datetime, named: str | None, cx: dict) -> dict | None:
    """The lab order behind a draw: the latest placed in the three hours before it (or just after, when the draw came
    first) that names the test or panel."""
    if not named:
        return None
    cands = [o for o in cx["orders"] if o.get("kind") == "lab" and o.get("ts")
             and t - dt.timedelta(hours=3) <= o["ts"] <= t + dt.timedelta(minutes=15)
             and re.search(named, o.get("detail") or "", re.I)]
    return max(cands, key=lambda o: o["ts"]) if cands else None


# --- the line kinds ------------------------------------------------------------------------------------------------------
def _words(code: str, on) -> set[str]:
    label = code_name(code, on) or ""
    return {w for w in re.findall(r"[a-z]+", label.lower()) if w not in STOP and len(w) > 2}


def _span_quotes(code: str, span_ids: list[str], cx: dict, limit: int = 2) -> list[dict]:
    """The engine's note spans for the code, best first: signed provider statements, the engine's lead statement, the
    code's own words, then note kind; at most one per note, each widened to its sentence when it is a fragment."""
    from .engine import LEAD  # noqa: PLC0415

    words = _words(code, cx["on"])
    lead = LEAD.get(code)
    cands = []
    for sid in span_ids:
        m = SPAN_ID.match(sid)
        n = cx["notes"].get(m.group(1)) if m else None
        if not n or not n.get("text"):
            continue
        s, e = int(m.group(2)), int(m.group(3))
        if not (0 <= s < e <= len(n["text"])):
            continue
        s, e = _trim(n["text"], s, e)
        if e - s < 40:
            s, e = sentence_span(n["text"], s, e)
        quote = n["text"][s:e].lower()
        # the words notes use for the code decide when it has them; its title's words otherwise
        hits = (1 if re.search(KEY_WORDS[code], quote, re.I) else 0) if code in KEY_WORDS else \
            sum(1 for w in words if w in quote)
        sense = 1 if code in CODE_SENSE and re.search(CODE_SENSE[code][0], _ws(n["text"][s:e]), re.I) else 0
        when = n.get("service_from") or n.get("signed_ts") or dt.datetime.max
        order = when.timestamp() if isinstance(when, dt.datetime) and when != dt.datetime.max else 9e12
        cands.append(((0 if signed(n) and n.get("provider_documentation") else 1,
                       0 if lead and re.search(lead, quote, re.I) else 1, -sense,
                       0 if _in_assessment(n["text"], s) else 1, -hits,
                       0 if n.get("csn") == cx["csn"] else 1, -order if cx.get("csn") is None else order),
                      n, s, e))
    out, used = [], set()
    for _, n, s, e in sorted(cands, key=lambda x: x[0]):
        if n["note_id"] in used:
            continue
        used.add(n["note_id"])
        out.append(note_cite(n, s, e, "rules"))
        if len(out) >= limit:
            break
    return out


def _transcript(code: str, cx: dict) -> dict | None:
    """One recorded turn that bears on the condition, as corroboration only: what the patient or family said first,
    a statement before a question."""
    pat = TRANSCRIPT_WORDS.get(code[:3]) or TRANSCRIPT_WORDS.get(code)
    if not pat:
        return None
    hits = [(t, tu) for t in cx["transcripts"] for tu in t.get("turns") or []
            if re.search(pat, tu.get("text") or "", re.I)]
    hits.sort(key=lambda x: (0 if x[1].get("role") in ("patient", "family", "caregiver") else 1,
                             1 if (x[1].get("text") or "").rstrip().endswith("?") else 0,
                             x[1].get("ts") or dt.datetime.max))
    return transcript_cite(*hits[0]) if hits else None


TRANSCRIPT_WORDS = {"G93": r"didn't know what day|kept asking me|confused|confusion", "R05": r"\bcough",
                    "R50": r"\bfever|chills", "R09": r"short of breath|winded|catch my breath|out of breath",
                    "O72": r"\bbleeding\b|\blost (?:a lot of )?blood\b|\bhemorrhag",
                    "S83": r"\bknee\b.*\b(lock|catch)"}


def _lead(code: str, cx: dict) -> list[dict]:
    """The engine's own lead statement for the codes that have one (the provider's words that support the specific
    code, as the finding cites them)."""
    from .engine import LEAD, _lead_statement  # noqa: PLC0415

    if code not in LEAD:
        return []
    out = []
    for e in _lead_statement({"ev": {"notes": cx["enc_notes"]}}, code):
        n = cx["notes"].get(e["note_id"])
        if n and verify(n.get("text") or "", e["start"], e["end"], e["quote"]):
            out.append(note_cite(n, e["start"], e["end"], "rules"))
    return out


def link_dx(ln: dict, cx: dict) -> dict:
    code = ln["code"]
    rec = ln.get("rec") or {}
    quotes = _pro_quotes(ln, cx) if ln.get("pro_charges") else []
    if not quotes:
        quotes = _lead(code, cx)
        quotes += [q for q in _span_quotes(code, rec.get("span_ids") or [], cx)
                   if not quotes or q["note_id"] != quotes[0]["note_id"]][:2 - len(quotes)]
        quotes = _literal_first(code, quotes, cx)
    if ln.get("pro_charges") and any(UNCERTAIN.search(_ws(q["quote"])) for q in quotes[:1]):
        ln["from_uncertain"] = True
    how = "rules"
    if not any(q["_signed"] for q in quotes):
        pats = next(((p, k) for key, (p, k) in DX_PATTERNS.items() if code.startswith(key)), None)
        if pats:
            hit = _find_note(cx["enc_notes"], pats[0], pats[1])
            if hit:
                quotes.insert(0, note_cite(hit[0], hit[1], hit[2], "rules"))
    if not any(q["_signed"] for q in quotes):
        # This visit's note isn't signed: the patient's signed record that documents the same condition
        prior = _prior_signed(code, cx)
        if prior:
            quotes.append(prior)
    cur = _curated(ln, cx)
    if cur:
        quotes = cur["notes"] + quotes
        how = "curated"
    inds = indicators(code, cx) + ((cur or {}).get("indicators") or [])
    tr = _transcript(code, cx)
    paths = set(rec.get("paths") or [])
    return {"quotes": quotes, "indicators": inds, "transcript": tr,
            "rules": list(dict.fromkeys(((cur or {}).get("rules") or []) + dx_rules(ln, cx))),
            "how": how if how == "curated" else ("ai_reader+rules" if "A" in paths and cx.get("path_a") else "rules"),
            "curated_why": (cur or {}).get("why")}


def _prior_signed(code: str, cx: dict) -> dict | None:
    """A signed statement of the same condition from the patient's other encounters (the engine's own spans there)."""
    for c in [code] + RELATED.get(code, []):
        spans = cx["patient_spans"].get(c) or []
        got = _span_quotes(c, spans, {**cx, "csn": None}, limit=1)
        if got and got[0]["_signed"]:
            got[0]["_how"], got[0]["_code"] = "rules", c
            return got[0]
    if code == "Z09":
        hit = _find_note([n for n in cx["notes"].values() if n.get("csn") != cx["csn"]], [FOLLOW_UP],
                         ["discharge"])
        if hit:
            c = note_cite(hit[0], hit[1], hit[2], "rules")
            c["_code"] = "follow-up"
            return c
    return None


def _curated(ln: dict, cx: dict) -> dict | None:
    cur = CURATED.get((cx["csn"], ln["code"]))
    if not cur:
        return None
    notes, inds = [], []
    for nid, pat in cur.get("notes") or []:
        n = cx["notes"].get(nid)
        m = re.search(pat, (n or {}).get("text") or "")
        if n and m:
            s, e = sentence_span(n["text"], m.start(), m.end())
            notes.append(note_cite(n, s, e, "curated"))
    for csn, measure, how in cur.get("vitals") or []:
        rows = [r for r in cx["all_flowsheet"] if str(r.get("csn")) == csn and r.get("measure") == measure
                and r.get("ts")]
        if rows:
            inds.append(vital_cite(_agg(rows, how), cx["refs"]))
    return {"notes": notes, "indicators": inds, "rules": cur.get("rules") or [], "why": cur.get("why")}


def dx_rules(ln: dict, cx: dict) -> list[str]:
    code, rec = ln["code"], ln.get("rec") or {}
    role = ln.get("drg_role") or ""
    # A physician's claim in a hospital stay follows the outpatient guidelines (Section IV), not the hospital's
    pro = bool(ln.get("pro_charges"))
    out = [rec.get("rule_id")] if rec.get("rule_id") and not pro else []
    if cx["inpatient"] and not pro:
        if role == "principal" and code.startswith("O"):
            out.append("GL-CH15-PDX-DELIVERY")
        if role not in ("principal",):
            out.append("GL-ADDITIONAL-DIAGNOSES")
        if role in ("cc", "mcc", "excluded"):
            out.append("MSDRG-CC-MCC")
    else:
        out.append("GL-OUTPATIENT-FIRST-LISTED")
        if ln.get("from_uncertain"):
            out.append("GL-UNCERTAIN-OUTPATIENT")
    if code.startswith("Z37"):
        out.append("GL-CH15-OUTCOME-OF-DELIVERY")
    return list(dict.fromkeys(r for r in out if r)) or ["GL-PROVIDER-DOCUMENTATION"]


def link_px(ln: dict, cx: dict) -> dict:
    code = ln["code"]
    spec = PX_LINKS.get(code) or {}
    quotes, inds = [], []
    hit = _find_note(cx["enc_notes"], spec.get("notes") or [], spec.get("kinds"))
    if hit:
        quotes.append(note_cite(hit[0], hit[1], hit[2], "rules"))
    if spec.get("mar"):
        c = _pick(("mar", spec["mar"]), cx)
        if c:
            inds.append(c)
    for kind, pat in spec.get("orders") or []:
        c = _pick(("order", kind, pat), cx)
        if c:
            inds.append(c)
    return {"quotes": quotes, "indicators": inds[:2], "transcript": None, "rules": ["GL-PCS-PROCEDURES"],
            "how": "rules", "what": spec.get("what")}


def link_service(ln: dict, cx: dict) -> dict:
    code = ln["code"]
    ch = ln.get("charge") or {}
    al = ln.get("acct_line") or {}
    dos = _day(ch.get("dos") or ln.get("service_date"))
    fam = EM_FAMILY.get(code)
    quotes, inds, rules, what = [], [], [], None
    cur = _curated(ln, cx)
    if cur:
        return {"quotes": cur["notes"], "indicators": cur["indicators"], "transcript": None, "rules": cur["rules"],
                "how": "curated", "curated_why": cur.get("why")}
    basis = basis_rows(ln, cx)
    if fam and ln.get("record") == "hospital" and fam == "ed":
        # The hospital's own ED level, beside the physician's
        n = _em_note(["ed"], dos, None, cx)
        if n:
            span = _assessment(n)
            if span:
                quotes.append(note_cite(n, span[0], span[1], "rules"))
        inds = [c for c in (_cite_row(t, r, cx) for t, r in basis if t != "notes") if c][:4]
        rules = (["CPT-HCPCS-CODE-SET"] if cx["inpatient"] else
                 ["OPPS-FACILITY-ED-LEVEL"] + (["NCCI-CH11-B8"] if "25" in (ln.get("modifiers") or "") else []))
    elif fam:
        n = _em_note(EM_NOTE_KIND[fam], dos, ch.get("prov_id"), cx)
        if n:
            span = None
            if fam == "discharge":
                t = profee_discharge_time(n.get("text") or "")
                if t.get("quote"):
                    span = sentence_span(n["text"], t["start"], t["end"])
            span = span or _assessment(n)
            if span:
                quotes.append(note_cite(n, span[0], span[1], "rules"))
            if not signed(n):
                # The note is a draft: the orders placed at the visit are the signed record of its work
                inds = [order_cite(r, cx["refs"]) for r in sorted((r for r in cx["orders"] if r.get("ts")),
                                                                    key=lambda r: r["ts"])[:2]]
        rules = [EM_RULE[fam]]
    elif code in ("99291", "99292"):
        # Critical care by the time the physician states, and what made the illness critical
        n = _em_note(["ed"], dos, ch.get("prov_id"), cx)
        cc = profee_critical_care(n.get("text") or "") if n else None
        if cc:
            quotes.append(note_cite(n, cc["start"], cc["end"], "rules"))
            m = re.search(r"\bLactate \d+(?:\.\d+)? mmol/L\.", n["text"])
            if m:
                quotes.append(note_cite(n, m.start(), m.end(), "rules"))
        ed = [r for r in cx["flowsheet"] if r.get("measure") == "sbp" and isinstance(r.get("value"), (int, float))
              and r.get("ts") and _day(r["ts"]) == dos]
        if ed:
            inds.append(vital_cite(min(ed, key=lambda r: (r["value"], r["ts"])), cx["refs"]))
        bolus = sorted((r for r in cx["mar"] if r.get("ts") and _day(r["ts"]) == dos
                        and re.search(r"bolus", r.get("route") or "", re.I)), key=lambda r: r["ts"])
        if bolus:
            inds.append(mar_cite(bolus[0], cx["refs"]))
        rules, what = ["EM-CRITICAL-CARE"], (cc or {}).get("quote")
    elif code in PROC_LINKS:
        spec = PROC_LINKS[code]
        hit = _find_note(cx["enc_notes"], spec["notes"], spec["kinds"])
        if hit:
            quotes.append(note_cite(hit[0], hit[1], hit[2], "rules"))
            for pat in spec.get("also") or []:
                m = re.search(pat, hit[0].get("text") or "")
                if m and len(quotes) < 3:
                    a, b = _trim(hit[0]["text"], m.start(), m.end())
                    quotes.append(note_cite(hit[0], a, b, "rules"))
        for kind, pat in spec.get("orders") or []:
            c = _pick(("order", kind, pat), cx)
            if c:
                inds.append(c)
        rules, what = spec["rules"], spec["what"]
    elif code == "G0378":
        n = next((x for x in cx["enc_notes"] if signed(x) and re.search(OBS_TIMES, x.get("text") or "")), None)
        if n:
            m = re.search(OBS_TIMES, n["text"])
            a, b = _trim(n["text"], m.start(), m.end())
            quotes.append(note_cite(n, a, b, "rules"))
        for kind in (r"^observation$", r"^discharge$"):
            c = _pick(("order", kind, r""), cx)
            if c:
                inds.append(c)
        late = _care_after_discharge_order(cx)
        if late:
            inds.append(vital_cite(late, cx["refs"]))
        rules = ["OPPS-OBSERVATION-HOURS"]
    elif basis:
        # An itemized charge: the record rows it was built from
        for t, r in basis:
            c = _cite_row(t, r, cx)
            if c and not any(c.get("result_id") and c.get("result_id") == x.get("result_id") for x in inds):
                (quotes if t == "notes" else inds).append(c)
        inds = inds[:6]
        rules = ["CPT-HCPCS-CODE-SET"]
    elif code in LAB_LINES:
        rows, order = _lab_draw(code, int(ln.get("units") or 1), cx)
        inds = ([order_cite(order, cx["refs"])] if order else []) + [lab_cite(r, cx["refs"]) for r in rows]
        rules = ["CPT-HCPCS-CODE-SET"]
    elif code == "71046":
        for kind in (r"^imaging$", r"imaging_result"):
            c = _pick(("order", kind, r"\bchest\b"), cx)
            if c:
                inds.append(c)
        rules = ["CPT-HCPCS-CODE-SET"]
    elif code in DRUG_LINES:
        rows = _iv_doses(DRUG_LINES[code][0], cx, iv_only=code == "J0456")
        rows = [r for r in rows if not dos or _day(r["ts"]) == dos] or rows
        inds = [mar_cite(r, cx["refs"]) for r in rows[:2]]
        rules = ["CPT-HCPCS-CODE-SET"]
    elif code in INFUSION_LINES:
        iv = sorted((r for r in cx["mar"] if r.get("ts") and re.search(r"\bIV\b", r.get("route") or "")
                     and not re.search(r"bolus|ringer|saline", f"{r.get('drug')} {r.get('route')}", re.I)
                     and (not dos or _day(r["ts"]) == dos)), key=lambda r: r["ts"])
        pick = iv[:1] if INFUSION_LINES[code] == "first" else [r for r in iv if r.get("drug") != (iv[0]["drug"] if iv
                                                                                                   else None)][:1]
        inds = [mar_cite(r, cx["refs"]) for r in pick]
        rules = ["CPT-HCPCS-CODE-SET"]
    else:
        rules = ["CPT-HCPCS-CODE-SET"]
    return {"quotes": quotes, "indicators": inds, "transcript": None, "rules": rules, "how": "rules", "what": what,
            "family": fam, "basis": bool(basis)}


OBS_TIMES = r"Observation start: [^\n]*?Discharge: \d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}"


def profee_discharge_time(text: str) -> dict:
    from ccc.codebuilder import profee  # noqa: PLC0415

    return profee.discharge_time(text)


def profee_critical_care(text: str) -> dict | None:
    from ccc.codebuilder import profee  # noqa: PLC0415

    return profee.critical_care(text)


def _obs_window(cx: dict) -> tuple[dt.datetime, dt.datetime] | None:
    """When observation began and ended, from the signed discharge summary's own times."""
    n = next((x for x in cx["enc_notes"] if signed(x) and re.search(OBS_TIMES, x.get("text") or "")), None)
    if not n:
        return None
    m = re.findall(r"(\d{1,2})/(\d{1,2})/(\d{4}) (\d{1,2}):(\d{2})", re.search(OBS_TIMES, n["text"]).group(0))
    if len(m) < 2:
        return None
    a, b = (dt.datetime(int(y), int(mo), int(d), int(h), int(mi)) for mo, d, y, h, mi in m[:2])
    return a, b


def _care_after_discharge_order(cx: dict) -> dict | None:
    """The last vital signs charted after the discharge order and before the discharge: care that counts toward the
    observation hours."""
    order = next((o for o in sorted(cx["orders"], key=lambda o: o.get("ts") or dt.datetime.min)
                  if o.get("kind") == "discharge" and o.get("ts")), None)
    win = _obs_window(cx)
    if not order or not win:
        return None
    rows = [r for r in cx["flowsheet"] if r.get("ts") and order["ts"] < r["ts"] <= win[1]
            and r.get("measure") in ("spo2", "sbp", "hr", "temp_c")]
    return max(rows, key=lambda r: (r["ts"], r.get("measure") == "spo2")) if rows else None


def _em_note(kinds: list[str], dos: dt.date | None, prov: str | None, cx: dict) -> dict | None:
    cands = [n for n in cx["enc_notes"] if n.get("kind") in kinds]

    def rank(n):
        d = _day(n.get("service_from") or n.get("signed_ts"))
        return (0 if dos and d == dos else 1, 0 if prov and n.get("author_id") == prov else 1,
                abs((d - dos).days) if d and dos else 99)

    return sorted(cands, key=rank)[0] if cands else None


def _iv_doses(drug: str, cx: dict, iv_only: bool) -> list[dict]:
    return sorted((r for r in cx["mar"] if r.get("ts") and re.search(drug, r.get("drug") or "", re.I)
                   and (not iv_only or re.search(r"\bIV\b", r.get("route") or ""))), key=lambda r: r["ts"])


# --- one line -----------------------------------------------------------------------------------------------------------
def support(ln: dict, cx: dict) -> dict | None:
    """The line's citations (record first, then rules, then a recorded turn), its one-sentence summary and how it was
    found. None for a line the record doesn't support."""
    if not ln.get("supported"):
        return None
    kind = ln["kind"]
    got = link_dx(ln, cx) if kind == "dx" else link_px(ln, cx) if kind == "px" else link_service(ln, cx)
    on = ln.get("service_date") or cx["on"]
    rules = [r for r in (rule_cite(rid, on, cx["con"]) for rid in dict.fromkeys(got["rules"])) if r]
    record = [c for c in got["quotes"] + got["indicators"] if c]
    cites = [c for c in record if c["kind"] == "note"] + [c for c in record if c["kind"] != "note"] + rules
    if got.get("transcript"):
        cites.append(got["transcript"])
    summary = summarize(ln, got, cx)
    fb = found_by(ln, got, rules, cx)
    return {"citations": [{k: v for k, v in c.items() if not k.startswith("_")} for c in cites],
            "summary": summary, "found_by": fb,
            "signed_record": any((c["kind"] == "note" and c.get("_signed")) or (c["kind"] in ("lab", "vital", "med",
                                                                                              "order")
                                                                                 and c.get("result_id"))
                                 for c in record)}


# --- the sentence and how it was found ----------------------------------------------------------------------------------
def _clause(c: dict) -> str:
    """An indicator in a clause: 'the creatinine was 7.4 mg/dL on 23 November'."""
    when = _long(c.get("result_time"))
    if c["kind"] == "lab":
        if c.get("value") and re.match(r"[-\d.]", str(c["value"])):
            return f"the {mid_sentence(c['label'])} was {c['value']} on {when}"
        return f"the {mid_sentence(c['label'])} result was filed on {when}"
    if c["kind"] == "vital":
        label = {"Systolic": "systolic blood pressure", "Diastolic": "diastolic blood pressure"}.get(c["label"],
                                                                                                    c["label"])
        return f"the {mid_sentence(label)} was {c['value']} on {when}"
    if c["kind"] == "med":
        plural = re.search(r"cells$|s$", c["label"].strip()) and not re.search(r"ss$|sulfate$", c["label"])
        return f"{mid_sentence(c['label'])} {'were' if plural else 'was'} given on {when}"
    if c["kind"] == "order":
        row = c.get("_row") or {}
        detail = row.get("detail") or c["label"]
        if row.get("kind") == "imaging_result" and ":" in detail:
            test, finding = detail.split(":", 1)
            test = "chest x-ray" if re.match(r"XR chest", test, re.I) else test.strip().lower()
            finding = re.split(r"(?<!\d)\.\s", finding.strip(), maxsplit=1)[0].rstrip(".")
            return f"the {test} of {when} showed {mid_sentence(finding)}"
        first = re.split(r";|, attending\b", detail, maxsplit=1)[0].strip()
        if len(first) > 80:
            first = first[:80].rsplit(",", 1)[0]
        return f"the order \u201c{first}\u201d was placed on {when}"
    return ""


def _name(code: str, on) -> str:
    """The code's name inside a sentence, without a trailing "unspecified"."""
    return re.sub(r", unspecified$", "", mid_sentence(code_name(code, on) or dotted(code)))


def _when(n: dict) -> str:
    """A note's date in a sentence: the day it covers, or the day it was signed."""
    return _long(n.get("service_from") or n.get("signed_ts"))


def summarize(ln: dict, got: dict, cx: dict) -> str:
    code, kind = ln["code"], ln["kind"]
    lead = next((c for c in got["quotes"] if c.get("kind") == "note"), None)
    ind = next((c for c in got["indicators"] if c), None)
    n = (lead or {}).get("_note") or {}
    noun = NOTE_NOUN.get(n.get("kind") or "", "note")
    when = _when(n)
    who = _who(n.get("author") or {}) or "The provider"
    if got.get("how") == "curated" and kind == "service" and code == "0500F":
        v = ind or {}
        return (f"The first prenatal visit was on {_long(v.get('result_time') or ln.get('service_date'))}, and "
                f"{who}'s signed {noun} of {when} records the prenatal care that followed.")
    if kind == "dx":
        return _dx_summary(ln, got, cx)
    if kind == "px":
        what = got.get("what") or mid_sentence((ln.get("label") or dotted(code)).split(" (")[0])
        if lead:
            s = f"The signed {noun} of {when} records {what}"
        elif ind:
            s = f"The record has {what}"
        else:
            return f"The record has {what}."
        if ind and ind["kind"] != "order":
            s += f"; {_clause(ind)}"
        return s + "."
    # service lines
    basis = _em_basis(ln, cx)
    if got.get("family") and lead and ln.get("record") == "hospital":
        if cx["inpatient"]:
            return (f"The signed {noun} of {when} documents the emergency visit that led to the admission; the "
                    f"hospital levels it under its own guidelines, and the stay's DRG pays for it.")
        mod = ", and modifier 25 sets it apart from the infusions billed the same day" if "25" in (
            ln.get("modifiers") or "") else ""
        return (f"The signed {noun} of {when} documents the emergency visit, which the hospital levels under its own "
                f"guidelines{mod}.")
    if got.get("family") == "discharge" and lead:
        t = profee_discharge_time(n.get("text") or "")
        if t["minutes"] is None:
            return (f"The signed {noun} of {when} documents the discharge and states no time spent on it, so the day "
                    f"reports as 99238, 30 minutes or less.")
        said = "more than 30 minutes" if t["minutes"] == ">30" else f"{t['minutes']} minutes"
        return f"The signed {noun} of {when} states {said} on the discharge, so the day reports as {t['code']}."
    if got.get("family") and lead:
        rv = ln.get("review")
        if rv:
            return (f"The signed {noun} of {when} documents the visit; its level depends on the coder's review of the "
                    f"decision making ({rv.get('if_high')} if high, {rv.get('if_moderate')} if moderate).")
        if basis and not lead.get("_signed"):
            return f"The visit's draft note supports {basis}; the line waits for the note to be signed."
        if basis and got["family"] in ("hospital_initial", "hospital_subsequent"):
            return f"The signed {noun} of {when} supports {code}: the note rules read {basis}."
        if basis:
            return f"The signed {noun} of {when} supports {basis}."
        day = {"newborn_initial": "the first day of normal newborn care",
               "newborn_subsequent": "that day's normal newborn care"}.get(got["family"], "the visit")
        if not cx.get("visit_signed", True):
            return f"The visit's draft note documents {day}; the line waits for the note to be signed."
        return f"The signed {noun} of {when} documents {day}."
    if code in ("99291", "99292") and lead:
        m = re.search(r"Critical care time: (\d+) minutes(?:, excluding separately billable procedures)?, "
                      r"(for (?:[^.]|\.(?=\d))*?)(?:, directing\b|\.(?:\s|$)|$)", lead["quote"])
        if m:
            return (f"{who}'s signed {noun} of {when} states {m.group(1)} minutes of critical care {m.group(2)}, so "
                    f"the visit reports as 99291, critical care for the first 30 to 74 minutes.")
        return f"{who}'s signed {noun} of {when} states the critical care time."
    if code in ("01400", "01967", "01968") and lead:
        txt = " ".join(c["quote"] for c in got["quotes"])
        start = re.search(r"Anesthesia start (\d{1,2}:\d{2})", txt)
        end = re.search(r"Anesthesia end (?:for labor analgesia )?(\d{1,2}:\d{2})", txt)
        total = re.search(r"(\d+) minutes", lead["quote"])
        span = f" from {start.group(1)} to {end.group(1)}" if start and end else ""
        return (f"{who}'s signed {noun} of {when} documents anesthesia{span}, "
                f"{total.group(1) + ' minutes' if total else 'its time'} in all, for {got.get('what') or 'the case'}.")
    if code == "G0378":
        return _observation_summary(ln, cx) or "The record documents the observation stay."
    if got.get("what") and lead:
        return f"The signed {noun} of {when} documents {got['what']}."
    if got.get("basis"):
        return _basis_summary(ln, got, cx)
    code_lab = LAB_LINES.get(code)
    if code_lab and got["indicators"]:
        return _lab_summary(ln, [c for c in got["indicators"] if c and c["kind"] == "lab"],
                            next((c for c in got["indicators"] if c and c["kind"] == "order"), None))
    if code == "71046" and ind:
        t = got["indicators"][-1].get("result_time")
        return (f"The two-view chest x-ray was read at {t:%H:%M} on {_long(t)}." if isinstance(t, dt.datetime)
                else "The two-view chest x-ray is on record.")
    if code in DRUG_LINES and ind:
        drug, per = DRUG_LINES[code]
        rows = [c["_row"] for c in got["indicators"] if c.get("_row")]
        mg = sum(_mg(r) or 0 for r in rows)
        units = int(ln.get("units") or 1)
        drug_ = rows[0]["drug"][:1].upper() + rows[0]["drug"][1:]
        each = mg / len(rows) if rows else 0
        dose = f"{_num(each / 1000)} g" if each >= 1000 else f"{_num(each)} mg"
        doses = f"{NUMBER_WORDS.get(len(rows), len(rows))} doses of {dose}" if len(rows) > 1 else f"one dose of {dose}"
        day = f" on {_long(rows[0]['ts'])}" if len({_day(r['ts']) for r in rows}) == 1 else ""
        if mg and round(mg / per) == units:
            return (f"{drug_} was given in {doses}{day}, which is {NUMBER_WORDS.get(units, units)} "
                    f"{'units' if units > 1 else 'unit'} of {_num(per)} mg.")
        return f"{drug_} was given in {doses}{day}."
    if code in INFUSION_LINES and ind:
        r = ind["_row"]
        if INFUSION_LINES[code] == "first":
            return f"The {r['drug']} infusion at {r['ts']:%H:%M} on {_long(r['ts'])} is the visit's first infusion."
        return (f"{r['drug'][:1].upper() + r['drug'][1:]} followed at {r['ts']:%H:%M} as an infusion of a second "
                f"drug.")
    if lead:
        return f"The signed {noun} of {when} documents the service."
    return "The record documents the service."


def _dx_summary(ln: dict, got: dict, cx: dict) -> str:
    """What the note documents, in its own words, then what that means for the code: "Dr. Whitlock's signed ED provider
    note of 23 November documents sepsis secondary to right lower lobe community-acquired pneumonia and names no
    organism, so A41.9 (sepsis, unspecified organism) applies; the lactate was 3.6 mmol/L on 23 November"."""
    code, on = ln["code"], cx["on"]
    sig = next((c for c in got["quotes"] if c.get("kind") == "note" and c.get("_signed")), None)
    draft = next((c for c in got["quotes"] if c.get("kind") == "note" and not c.get("_signed")), None)
    ind = next((c for c in got["indicators"] if c), None)

    def by(c):
        nn = c["_note"]
        return (_who(nn.get("author") or {}) or "The provider", NOTE_NOUN.get(nn.get("kind") or "", "note"),
                _when(nn))

    if sig and (sig["_note"].get("csn") == cx["csn"] or not draft):
        w, noun, when = by(sig)
        other = sig.get("_code") or code
        said = dx_words(other, sig["quote"]) if other not in (code, "follow-up") else dx_words(code, sig["quote"])
        s = f"{w}'s signed {noun} of {when} {said}, so {applies(code, on)}"
    elif sig and draft:
        dw = _who(draft["_note"].get("author") or {}) or "The provider"
        w, noun, when = by(sig)
        other = sig.get("_code") or code
        tail = (f"{w} asked for this follow-up visit in the signed {noun} of {when}" if other == "follow-up" else
                f"{w}'s signed {noun} of {when} {_said_plainly(other, sig['quote'])}")
        s = f"{dw}'s draft note for this visit {dx_words(code, draft['quote'])}, so {applies(code, on)}, and {tail}"
    elif draft:
        dw = _who(draft["_note"].get("author") or {}) or "The provider"
        s = f"{dw}'s draft note for this visit {dx_words(code, draft['quote'])}, so {applies(code, on)}"
    else:
        s = f"The record supports {dotted(code)} ({_title(code, on)})"
    said = " ".join(c["quote"] for c in (sig, draft) if c)
    if ind and not _repeats(_clause(ind), said):
        s += f"; {_clause(ind)}"
    s += _package_line(ln)
    if not cx.get("visit_signed", True):
        s += "; it can go on the claim once the visit note is signed"
    return s + "."


def _dx_list(ch: dict) -> list[str]:
    dx = ch.get("dx")
    if isinstance(dx, str):
        try:
            dx = json.loads(dx)
        except ValueError:
            dx = [dx]
    return [str(d) for d in dx or []]


def _package_facts(ln: dict) -> tuple[dict, dict] | None:
    """A routine prenatal code on a global package claim: the visit line it points to, and the delivery line that
    carries the pregnancy's complications."""
    if not ln["code"].startswith("Z34"):
        return None
    mine = [ch for ch in ln.get("pro_charges") or [] if ch.get("dos")]
    ids = {c["charge_id"] for c in mine}
    others = [ch for ch in ln.get("claim_charges") or [] if ch.get("charge_id") not in ids
              and any(d.startswith("O") for d in _dx_list(ch))]
    return (mine[0], others[0]) if mine and others else None


def _package_line(ln: dict) -> str:
    """On a global claim the routine prenatal code points only to its own visit's line, when no complication was
    present; the delivery line carries the complications (I.C.15.b.1 applies to each visit)."""
    got = _package_facts(ln)
    if not got:
        return ""
    v, deliv = got
    on = _day(v["dos"])
    return (f"; on the global claim it points only to the {on.day} {on:%B} first-visit line ({v['code']}), when no "
            f"complication was present, and the delivery line ({deliv['code']}) carries the pregnancy's complications")


def _repeats(clause: str, quote: str) -> bool:
    """An indicator that says again what the quote already says (the chest x-ray the note reports)."""
    words = re.findall(r"[a-z]{4,}", clause.lower())
    q = _ws(quote).lower()
    return len(words) >= 4 and sum(1 for w in words if w in q) / len(words) >= 0.7


def _said_plainly(code: str, quote: str) -> str:
    """The note's words for a related code, without the reading of the code's title."""
    spec = CODE_SENSE.get(code)
    said = (spec[1] if spec else "{p}").format(p=phrase(code, quote) or "it")
    return said if said.startswith("lists ") else f"documents {said}"


def _hhmm(t) -> str:
    t = _at(t) if not isinstance(t, dt.datetime) else t
    return f"{t:%H:%M}" if t else ""


def _and(xs: list[str]) -> str:
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + f" and {xs[-1]}" if xs else ""


def _lab_values(rows: list[dict]) -> str:
    out = []
    for r in rows:
        label = mid_sentence(LAB_LABELS.get(r["test"], r["test"].replace("_", " ")))
        if r.get("value") is not None:
            out.append(f"{label} {_value(r['value'], r.get('unit'))}")
        elif r.get("text"):
            out.append(_ws(r["text"]).rstrip("."))
    return _and(out)


PROPER = ("Gram", "ABO", "Rh", "NC", "BNP", "BUN", "ALT", "AST", "INR", "CBC", "CMP", "BMP")


def _lab_summary(ln: dict, labs: list[dict], order: dict | None) -> str:
    """A laboratory line in a sentence: what resulted, when, with its values, and the order behind it."""
    what = re.sub(r", (?:per|each) [^,]*$", "", (ln.get("label") or (LAB_LINES.get(ln["code"]) or (None, "The test"))[1])
                  .rstrip("."))
    what = what[:1].upper() + what[1:]
    low = what if what.split(" ")[0] in PROPER else what[:1].lower() + what[1:]
    rows = [c["_row"] for c in labs if c.get("_row")]
    if not rows:
        return f"{what} is on record."
    o = order.get("_row") if order else None
    times = sorted({r["ts"] for r in rows})

    def asked(t=None) -> str:
        if not o:
            return ""
        return f", as ordered at {_hhmm(o['ts'])}" + (f" on {_long(o['ts'])}" if _day(o["ts"]) != _day(t or times[0])
                                                      else "")

    if all(r.get("value") is None for r in rows):
        rs = sorted(rows, key=lambda r: r["ts"])
        if len(rs) == 1:
            return (f"The {low} result at {_hhmm(rs[0]['ts'])} on {_long(rs[0]['ts'])} reads "
                    f"\u201c{_ws(rs[0].get('text') or '').rstrip('.')}\u201d{asked()}.")
        said = _and([f"\u201c{_ws(r.get('text') or '').rstrip('.')}\u201d at {_hhmm(r['ts'])}" for r in rs])
        return f"The {low} results read {said} on {_long(times[0])}{asked()}."
    if len(times) > 1 and len({r["test"] for r in rows}) == 1:
        rs = sorted(rows, key=lambda r: r["ts"])
        # the order goes with the draw it was for, the first after it
        after = next((r for r in rs if o and r["ts"] >= o["ts"]), None)
        each = _and([f"{_value(r['value'], r.get('unit'))} at {_hhmm(r['ts'])}"
                     + (f" (ordered at {_hhmm(o['ts'])})" if r is after and r is not rs[0] else "") for r in rs])
        head = asked() if after is rs[0] else ""
        return f"{what} resulted {NUMBER_WORDS.get(len(times), len(times))} times on {_long(times[0])}{head}: {each}."
    t = times[0]
    one = len(rows) == 1 and mid_sentence(LAB_LABELS.get(rows[0]["test"], "")) == mid_sentence(what)
    vals = _value(rows[0]["value"], rows[0].get("unit")) if one else _lab_values(rows)
    return f"{what} resulted at {_hhmm(t)} on {_long(t)}{asked()}: {vals}."


def _dose(r: dict) -> str:
    bits = [str(r.get("dose") or "").strip(), str(r.get("unit") or "").strip(), str(r.get("route") or "").strip()]
    return " ".join(b for b in bits if b)


def _basis_summary(ln: dict, got: dict, cx: dict) -> str:
    """An itemized charge in a sentence, from the record rows it lists."""
    rows = basis_rows(ln, cx)
    code = ln["code"]
    on = _day(ln.get("service_date"))
    labs = [r for t, r in rows if t == "lab"]
    mars = [r for t, r in rows if t == "mar"]
    orders = [r for t, r in rows if t == "orders"]
    note = (ln.get("acct_line") or {}).get("basis_note")
    if code in ("P9016", "36430") and mars:
        r = mars[0]
        o = next((x for x in orders if x.get("kind") == "transfusion"), None)
        under = f" under the transfusion order of {_hhmm(o['ts'])}" if o else ""
        if code == "36430":
            return f"The transfusion of {_dose(r)} began at {_hhmm(r['ts'])} on {_long(r['ts'])}{under}."
        xm = next((x for x in labs if re.search(r"crossmatch", x.get("text") or "", re.I)), None)
        return (f"The MAR records {r['drug']} {_dose(r)} at {_hhmm(r['ts'])} on {_long(r['ts'])}{under}"
                + (f", after the crossmatch at {_hhmm(xm['ts'])}" if xm else "") + "; one unit of red cells.")
    if code in ("90744", "90471") and mars:
        r = mars[0]
        if code == "90471":
            return f"Giving the {r['drug']} at {_hhmm(r['ts'])} on {_long(r['ts'])} is one vaccine administration."
        return f"The MAR records the {r['drug']}, {_dose(r)}, at {_hhmm(r['ts'])} on {_long(r['ts'])}; one dose."
    if mars:
        from .charges import DRUG_CODES  # noqa: PLC0415

        spec = next((d for d in DRUG_CODES if d[1] == code), None)
        doses, last = [], None
        for r in sorted(mars, key=lambda r: r["ts"]):
            day = "" if _day(r["ts"]) == on else f" on {_long(r['ts'])}"
            same = last is not None and last["drug"] == r["drug"]
            if same and _dose(r) == _dose(last):
                dose = ""
            elif same and r.get("route") == last.get("route"):
                dose = " ".join(str(x) for x in (r.get("dose"), r.get("unit")) if x)
            else:
                dose = _dose(r)
            doses.append(f"{'' if same else r['drug'] + ' '}{dose + ' ' if dose else ''}at {_hhmm(r['ts'])}{day}")
            last = r
        stops = [r for t, r in rows if t == "orders" and re.search(r"^Discontinue", r.get("detail") or "")]
        stop = f", stopped by the order at {_hhmm(stops[0]['ts'])} on {_long(stops[0]['ts'])}" if stops else ""
        units = int(ln.get("units") or 1)
        if spec and code == "J7120":
            amount = f"{units} bag{'s' if units > 1 else ''} of up to 1,000 mL on {_long(on)}"
        elif spec:
            per = ("1,000 units" if (spec[2], spec[3]) == (1000.0, "units") else "up to 10 units" if code == "J2590"
                   else f"{_num(spec[2])} {spec[3]}")
            amount = f"{units} unit{'s' if units > 1 else ''} of {per} on {_long(on)}"
            if note and (len(mars) > 1 or any(_rate_unit(r) for r in mars)):
                given = re.sub(r"(\d[\d,]*)\.\d+(?= mg\b)", r"\1", note.replace(" given", ""))
                amount += f", {given} that day"
        else:
            amount = f"{units} dose{'s' if units > 1 else ''} on {_long(on)}"
        return f"The MAR records {_and(doses)}{stop}; that is {amount}."
    if labs:
        order = next((x for x in orders if x.get("kind") == "lab"), None)
        return _lab_summary(ln, [lab_cite(r, cx["refs"]) for r in labs],
                            order_cite(order, cx["refs"]) if order else None)
    if orders:
        o = orders[-1]
        if o.get("kind") == "lab_result":
            return f"{(ln.get('label') or 'The test').rstrip('.')} resulted at {_hhmm(o['ts'])} on {_long(o['ts'])}: " \
                   f"{mid_sentence(o['detail'].split(':', 1)[-1].strip().rstrip('.'))}."
        if code == "71046":
            return f"The two-view chest x-ray was read at {_hhmm(o['ts'])} on {_long(o['ts'])}."
        return f"The record has \u201c{o['detail']}\u201d at {_hhmm(o['ts'])} on {_long(o['ts'])}."
    return "The record documents the service."


def _rate_unit(r: dict) -> bool:
    return bool(re.search(r"/(?:hr|min)\b", str(r.get("unit") or "")))


def _observation_summary(ln: dict, cx: dict) -> str | None:
    """Observation hours from the documented start to the end of care (Claims Processing Manual ch. 4, 290.2.2)."""
    win = _obs_window(cx)
    if not win:
        return None
    a, b = win
    mins = int((b - a).total_seconds() // 60)
    hours = int(mins / 60 + 0.5)
    units = int(ln.get("units") or 0)
    order = next((o for o in sorted(cx["orders"], key=lambda o: o.get("ts") or dt.datetime.min)
                  if o.get("kind") == "discharge" and o.get("ts")), None)
    late = _care_after_discharge_order(cx)
    s = (f"The signed discharge summary records observation from {a:%H:%M} on {_long(a)} to the discharge at "
         f"{b:%H:%M} on {_long(b)}")
    if late and order:
        s += f", with vital signs at {late['ts']:%H:%M} after the {order['ts']:%H:%M} discharge order"
    s += (f"; {mins // 60} hours {mins % 60} minutes rounds to {hours}"
          + (f", the {units} hours billed" if units == hours else f", against the {units} hours billed")
          + f", on one line dated {_long(a)}, the day observation began.")
    return s


def _mg(r: dict) -> float | None:
    try:
        v = float(str(r.get("dose")).replace(",", ""))
    except (TypeError, ValueError):
        return None
    u = str(r.get("unit") or "").lower()
    return v * 1000 if u == "g" else v if u == "mg" else None


def _em_basis(ln: dict, cx: dict) -> str | None:
    """The engine's decision-making basis for this charge: a per-line basis, or the visit check's own words."""
    ch = ln.get("charge") or {}
    for chk in cx["checks"]:
        if chk.get("kind") != "em_level":
            continue
        for x in chk.get("lines") or []:
            if x.get("charge_id") == ch.get("charge_id") and x.get("supported") is not False:
                return re.sub(r" on \d{1,2}/\d{1,2}$", "", x.get("basis") or "") or None
        m = re.match(rf"{re.escape(ln['code'])} is supported by (.+?)\.(?:\s|$)", chk.get("summary") or "")
        if m:
            return m.group(1)
        if ln["code"] == "G2211":
            g = re.search(r"G2211 rests on (.+?)(?<!\bDr)(?<!\bMr)(?<!\bMs)\.(?:\s|$)", chk.get("summary") or "")
            if g:
                return f"the add-on for {g.group(1)}"
    return None


def found_by(ln: dict, got: dict, rules: list[dict], cx: dict) -> dict:
    path = got.get("how") or "rules"
    on = ln.get("service_date") or cx["on"]
    quotes = [c for c in got["quotes"] if c and c.get("kind") == "note"]
    matched = []
    for c in quotes:
        n = c["_note"]
        where = f"the {NOTE_NOUN.get(n.get('kind') or '', 'note')} of {_when(n)}"
        matched.append(("Curated link to " if c.get("_how") == "curated" else
                        "Statement in " if ln["kind"] != "dx" else "Note rule match in ") + where +
                       ("" if c.get("_signed") else " (draft, not yet signed)"))
    for c in got["indicators"]:
        if c:
            matched.append(f"{c['label']} ({ {'lab': 'result', 'vital': 'flowsheet', 'med': 'administration', 'order': 'order'}.get(c['kind'], c['kind'])})")
    checks = []
    if quotes:
        checks.append("Every quote matches its note word for word" + (
            ", and the notes are signed" if all(c.get("_signed") for c in quotes) else
            "; the visit's own note is a draft, not yet signed"))
    fam = ln.get("family") or ("icd10cm" if ln["kind"] == "dx" else "icd10pcs" if ln["kind"] == "px" else None)
    if fam in ("icd10cm", "icd10pcs", "cpt", "hcpcs"):
        try:
            hit = refdata.lookup(fam, ln["code"], _day(on), con=cx["con"])
        except Exception:  # noqa: BLE001 - a family the reference data doesn't carry for that year
            hit = None
        if hit:
            checks.append(f"{dotted(ln['code']) if fam == 'icd10cm' else ln['code']} is valid on {_long(on)} "
                          f"{_day(on).year} ({hit.get('version_label') or hit.get('version_id')})")
        elif fam == "cpt" and _day(on) and _day(on).year == 2026:
            from .charges import addendum_b_codes  # noqa: PLC0415

            try:
                listed = ln["code"] in addendum_b_codes()
            except Exception:  # noqa: BLE001 - the reference file isn't downloaded
                listed = False
            if listed:
                checks.append(f"{ln['code']} is listed in CMS's CY2026 OPPS Addendum B (October 2026)")
    if ln["kind"] == "dx" and cx["inpatient"] and ln.get("record") == "hospital" and ln.get("poa_supported"):
        # what the record supports, and what the claim says when it differs
        ps, pb = ln["poa_supported"], ln.get("poa_billed")
        checks.append(f"Present on admission as the record supports it: {ps}"
                      + (f" (the claim says {pb})" if pb and pb != ps else ""))
    if ln["kind"] == "service" and ln["code"] == "G0378":
        checks += _observation_checks(ln, cx)
    role = ln.get("drg_role")
    if role in ("cc", "mcc"):
        checks.append(f"{role.upper()} on the FY2027 list")
    elif role == "excluded" and ln.get("drg_role_note"):
        checks.append(ln["drg_role_note"])
    basis = _em_basis(ln, cx) if ln["kind"] == "service" else None
    if basis:
        draft = any(not c.get("_signed") for c in quotes)
        if got.get("family") == "discharge":
            checks.append(f"Time from the {'draft' if draft else 'signed'} note: {basis}")
        elif draft:
            checks.append(f"Decision making from the draft note, pending signature: {basis}")
        else:
            checks.append(f"Decision making from the signed note: {basis}")
    if ln.get("pro_charges"):
        checks.append("A physician's claim follows the outpatient guidelines (Section IV) in every setting")
    pkg = _package_facts(ln) if ln["kind"] == "dx" else None
    if pkg:
        on_ = _day(pkg[0]["dos"])
        checks.append(f"Points only to the {on_.day} {on_:%B} first-visit line ({pkg[0]['code']}); the delivery line "
                      f"({pkg[1]['code']}) carries the chapter 15 codes, and I.C.15.b.1 applies to each visit")
    text = {"rules": ("The note rules found the provider's statement in the record, and the code lexicon linked the "
                      "results, administrations and orders that bear on it." if ln["kind"] == "dx" else
                      "The charge lists the record rows it was built from (simulated itemized charges), and the "
                      "linker cites each one: the result, the administration or the order." if got.get("basis") else
                      "The charge rules linked the line to the record behind it: the note of the day, the result, "
                      "the administration or the order."),
            "ai_reader+rules": "The AI reader and the note rules both found the provider's statement; the code "
                               "lexicon linked the clinical indicators.",
            "curated": f"Linked by hand in the curated evidence table, because {got.get('curated_why') or 'the linker finds no statement for this line'}."}[path]
    model = prompt = None
    if path == "ai_reader+rules":
        model = cx.get("path_a_model")
        try:
            from ccc.reader import PROMPT_VERSION  # noqa: PLC0415

            prompt = PROMPT_VERSION
        except Exception:  # noqa: BLE001
            prompt = None
    return {"path": path, "model": model, "prompt_version": prompt,
            "rules": [{"rule_id": r["rule_id"], "version": r["rule_version"], "title": r["rule_title"],
                       "url": r["url"], "library_url": r["library_url"]} for r in rules],
            "checks": checks, "matched": matched, "text": text}


def _observation_checks(ln: dict, cx: dict) -> list[str]:
    """Observation hours under the Claims Processing Manual, ch. 4, 290.2.2: from the documented start to the end of
    care, rounded to the nearest hour, without the time of a separately billed procedure that has active monitoring,
    on one line dated the day observation began."""
    win = _obs_window(cx)
    if not win:
        return []
    a, b = win
    mins = int((b - a).total_seconds() // 60)
    hours = int(mins / 60 + 0.5)
    out = [f"Observation from {a:%H:%M} on {_long(a)} to {b:%H:%M} on {_long(b)}: {mins // 60} hours {mins % 60} "
           f"minutes, which rounds to {hours}" + (", as billed" if hours == int(ln.get("units") or 0) else
                                                  f", against {ln.get('units')} billed")]
    order = next((o for o in sorted(cx["orders"], key=lambda o: o.get("ts") or dt.datetime.min)
                  if o.get("kind") == "discharge" and o.get("ts")), None)
    late = _care_after_discharge_order(cx)
    if order and late:
        out.append(f"Care continued after the {order['ts']:%H:%M} discharge order: vital signs at {late['ts']:%H:%M}")
    # Time for a separately billed procedure that has active monitoring comes out of the hours: here, the infusions
    billed = {_day(x.get("service_date")) for x in cx.get("account_lines") or []
              if re.fullmatch(r"963[67]\d", str(x.get("hcpcs") or ""))}
    ends = []
    for r in cx["mar"]:
        m = re.search(r"completed (\d{1,2}):(\d{2})", r.get("route") or "")
        if m and r.get("ts") and r["ts"].date() in billed:
            ends.append(dt.datetime.combine(r["ts"].date(), dt.time(int(m.group(1)), int(m.group(2)))))
    if ends and max(ends) <= a:
        out.append(f"No time to carve out: the infusions billed for {_long(max(ends))} ended at {max(ends):%H:%M}, "
                   f"before observation began")
    elif ends:
        out.append("Infusion time billed during observation comes out of the hours")
    out.append(f"One line dated {_long(a)}, the day observation began")
    return out
