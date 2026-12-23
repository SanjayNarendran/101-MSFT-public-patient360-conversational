"""Compliant CDI queries: multiple choice, the clinical indicators with their times and values, "Other (please specify)"
and "Clinically undetermined" on every query, never a yes/no question about a new diagnosis, never a word about payment
or quality, and sent only while the stay or visit is open or before the account is final (a house rule: the AHIMA/ACDIS
brief also allows retrospective queries after billing). ccc.rules.validate_query() checks every draft against the 2026
AHIMA/ACDIS template and the house rules; a violation blocks the draft, and the check runs again when it is sent.

Each clinical option must be supported by the indicators on its own: a kidney query offers only the stages the eGFR
results support, a respiratory one the hypoxia or hypercapnia the values show, a nutrition one the severities the
weight loss and intake meet. "Not clinically supported" joins a set left with one clinical option, and "Not assessed
today" a chronic condition at a clinic visit.

Each finding that needs a query is matched to an option set: the clinical topic of the title (never the diagnosis),
the answer options a clinician could choose, and, kept out of the query the provider sees, the codes each answer would
support once the provider documents it. Codes are checked against the code set for the date before they are offered.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass
from typing import Callable

from ccc import db, refdata
from ccc.actions import indicators as ind
from ccc.actions import llm
from ccc.actions.context import Context, is_billed

log = logging.getLogger("ccc.actions")

OTHER = "Other (please specify)"
UNDETERMINED = "Clinically undetermined"
CULTURES = ("sputum_culture", "blood_culture", "urine_culture")

ORGANISMS = {
    "streptococcus pneumoniae": {"sepsis": "A403", "pneumonia": "J13"},
    "staphylococcus aureus": {"sepsis": "A4101", "pneumonia": "J15211"},
    "methicillin resistant staphylococcus aureus": {"sepsis": "A4102", "pneumonia": "J15212"},
    "escherichia coli": {"sepsis": "A4151", "pneumonia": "J155"},
    "pseudomonas aeruginosa": {"sepsis": "A4152", "pneumonia": "J151"},
    "klebsiella pneumoniae": {"sepsis": "A4159", "pneumonia": "J150"},
    "haemophilus influenzae": {"sepsis": "A413", "pneumonia": "J14"},
}
INFECTION_WORDS = [("J12", "pneumonia"), ("J13", "pneumonia"), ("J14", "pneumonia"), ("J15", "pneumonia"),
                   ("J16", "pneumonia"), ("J17", "pneumonia"), ("J18", "pneumonia"), ("N390", "urinary tract infection"),
                   ("L03", "cellulitis"), ("K65", "peritonitis")]
# Respiratory failure by what the record shows: hypoxia, hypercapnia, both (two codes), or neither named ("respiratory
# failure" NOS, J96.90; acute without a type, J96.00).
RESPIRATORY = {"hypoxia": ("Acute respiratory failure with hypoxia", ["J9601"]),
               "hypercapnia": ("Acute respiratory failure with hypercapnia", ["J9602"]),
               "both": ("Acute respiratory failure with hypoxia and hypercapnia", ["J9601", "J9602"]),
               "acute": ("Acute respiratory failure", ["J9600"]),
               "nos": ("Respiratory failure", ["J9690"])}
NOT_SUPPORTED = "Not clinically supported"
NOT_ASSESSED = "Not assessed today"


def _valid(code: str | None, on: dt.date) -> bool:
    """False only when the code set for the date says so; with no code set loaded the code is kept for the coder."""
    if not code:
        return False
    try:
        r = refdata.check("icd10cm", code, on)
    except Exception:  # noqa: BLE001
        return True
    return bool(r.get("valid")) or r.get("version_id") is None


def _evidence(findings: list[dict]) -> list[dict]:
    return [e for f in findings for e in f.get("evidence") or []]


def _tables(findings: list[dict]) -> set[tuple[str, str]]:
    out = set()
    for e in _evidence(findings):
        r = ind.parse_ref(e.get("ref"))
        out.add((r["table"] or "", r["name"] or ""))
    return out


def _has(findings: list[dict], table: str, *names: str) -> bool:
    t = _tables(findings)
    return any((table, n) in t for n in names)


def _code_to(findings: list[dict]) -> list[str]:
    return [f["code_to"] for f in findings if f.get("code_to")]


def _starts(codes: list[str], *prefixes: str) -> bool:
    return any(c.startswith(prefixes) for c in codes)


def _pron(ctx: Context) -> tuple[str, str]:
    sex = (ctx.patient.get("sex") or "").upper()
    return ("his", "he") if sex == "M" else ("her", "she") if sex == "F" else ("their", "they")


def _stay_words(ctx: Context) -> str:
    a, d = ctx.admit, ctx.discharge
    if a and d:
        return f"from {ind.md(a)} to {ind.mdy(d)}"
    if a:
        return f"since {ind.mdy(a)}"
    return ""


def _note_open(ctx: Context) -> bool:
    own = [n for n in ctx.notes.values() if n.get("this_encounter")]
    return ctx.setting == "clinic" and any(not n.get("signed_ts") for n in own)


def _poa_after_admission(findings: list[dict], ctx: Context) -> str | None:
    if not ctx.is_inpatient or not ctx.admit:
        return None
    times = [ind.parse_ref(e.get("ref"))["ts"] for e in _evidence(findings)]
    times = [t for t in times if t]
    if ctx.delivery and ctx.delivery.get("delivery_ts"):
        return "N"
    return "N" if times and min(times) > ctx.admit + dt.timedelta(hours=24) else "Y"


# --- what the indicators measure ----------------------------------------------------------------------------------------
FACT_PATTERNS = [
    ("spo2", re.compile(r"\bSpO2\s*(?:of|was|at)?\s*(\d{2,3})\s*%", re.I)),
    ("pao2", re.compile(r"\bPaO2\s*(?:of|was)?\s*(\d{2,3})", re.I)),
    ("paco2", re.compile(r"\bPaCO2\s*(?:of|was)?\s*(\d{2,3})", re.I)),
    ("ph", re.compile(r"\bpH\s*(?:of|was)?\s*(\d\.\d{1,2})")),
    ("egfr", re.compile(r"\beGFR\s*(?:of|was)?\s*(\d{1,3})", re.I)),
    ("bmi", re.compile(r"\bBMI\s*(?:of|was)?\s*(\d{2}(?:\.\d)?)", re.I)),
    ("ef", re.compile(r"\b(?:ejection fraction|LVEF|EF)\s*(?:of|was|is)?\s*(\d{2})\s*%", re.I)),
    ("sodium", re.compile(r"\bsodium\s*(?:of|was)?\s*(\d{3})", re.I)),
]
WEIGHT_LOSS = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(?:weight loss|loss of (?:body )?weight)\s*(?:in|over)\s*"
                         r"(?:the (?:past|last)\s*)?(a|one|two|three|six|twelve|\d+)?\s*(week|month|year)s?", re.I)
INTAKE = re.compile(r"intake\s+(?:under|below|less than)\s+(half|50\s*%|three quarters|75\s*%)", re.I)
CREATININE_RISE = re.compile(r"creatinine\s+(?:rose|increased|went up)\s+from\s+(\d+(?:\.\d+)?)\s+to\s+"
                             r"(\d+(?:\.\d+)?)(?:\s*mg/dL)?(?:\s+(?:within|over|in)\s+(\d+)\s*(hour|day)s?)?", re.I)
WORD_NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3, "six": 6, "twelve": 12}


def _facts(findings: list[dict], ctx: Context) -> dict:
    """The measured values behind a query: the chart rows the findings cite and the stay's own, or, for population
    findings that describe their evidence, the numbers in the description."""
    vals: dict[str, list[float]] = {}

    def put(k: str | None, v) -> None:
        try:
            if k and v is not None:
                vals.setdefault(k, []).append(float(v))
        except (TypeError, ValueError):
            pass
    texts = []
    for e in _evidence(findings):
        r = ind.parse_ref(e.get("ref"))
        if r["table"] in ("lab", "flowsheet") and r["name"]:
            m = re.search(r"-?\d+(?:\.\d+)?", str(e.get("value") or ""))
            put(r["name"], m.group(0) if m else None)
        texts.append(" ".join(str(e.get(k) or "") for k in ("label", "value", "quote")))
    for row in ctx.labs:
        put(row.get("test"), row.get("value"))
    for row in ctx.flows:
        put(row.get("measure"), row.get("value"))
    text = " ".join(texts)
    for k, rx in FACT_PATTERNS:
        for m in rx.finditer(text):
            put(k, m.group(1))
    out: dict = dict(vals)
    m = WEIGHT_LOSS.search(text)
    if m:
        n = WORD_NUMBERS.get((m.group(2) or "a").lower()) or float(m.group(2))
        unit = m.group(3).lower()
        out["weight_loss"] = (float(m.group(1)), n / 4.3 if unit == "week" else n * 12 if unit == "year" else n)
    m = INTAKE.search(text)
    if m:
        out["intake_under"] = 0.5 if m.group(1).lower() == "half" or m.group(1).startswith("50") else 0.75
    m = CREATININE_RISE.search(text)
    if m:
        hours = float(m.group(3)) * (24 if (m.group(4) or "").lower().startswith("day") else 1) if m.group(3) else None
        out["creatinine_rise"] = (float(m.group(1)), float(m.group(2)), hours)
    return out


# --- option sets -------------------------------------------------------------------------------------------------------
@dataclass
class OptionSet:
    id: str
    match: Callable[[list[dict], Context], bool]
    build: Callable[[list[dict], Context, dt.date], dict | None]


def _organism_from(findings: list[dict]) -> tuple[str | None, str]:
    """The organism a culture grew (latest result first) and the specimen, or the engines' named organism."""
    specimen, named = "Culture", None
    for f in findings:
        q = f.get("query") if isinstance(f.get("query"), dict) else {}
        if q.get("organism"):
            named = str(q["organism"]).strip()
            named = named[:1].upper() + named[1:].lower()
    found = None
    for e in sorted(_evidence(findings), key=lambda e: str(ind.parse_ref(e.get("ref"))["ts"] or ""), reverse=True):
        r = ind.parse_ref(e.get("ref"))
        if r["table"] == "lab" and r["name"] in CULTURES:
            text = re.sub(r"^(final|preliminary|prelim|result)\s*:\s*", "", ind.clean(e.get("value")), flags=re.I)
            name = text.split(",")[0].split(".")[0].strip()
            m = re.match(r"^([A-Z][a-z]+ [a-z]+)", name)
            if m and "no growth" not in text.lower() and "collected" not in text.lower():
                specimen = r["name"].split("_")[0].capitalize()
                found = m.group(1)
                break
            if specimen == "Culture":
                specimen = r["name"].split("_")[0].capitalize()
    return named or found, specimen


def _organism(findings: list[dict], ctx: Context, on: dt.date) -> dict | None:
    organism, specimen = _organism_from(findings)
    present = [d["code"] for d in ctx.dx]
    conditions: list[tuple[str, str]] = []
    for prefix, word in INFECTION_WORDS:
        hit = next((c for c in present if c.startswith(prefix)), None)
        if hit and word not in [w for _, w in conditions]:
            conditions.append((hit, word))
    sepsis = next((c for c in present if c.startswith(("A40", "A41"))), None)
    if sepsis:
        conditions.append((sepsis, "sepsis"))
    words = [w for _, w in conditions] or ["infection"]
    phrase = " and ".join(words)
    cap = phrase[:1].upper() + phrase[1:]
    options: list[dict] = []
    if organism:
        codes = ORGANISMS.get(organism.lower(), {})
        replace = []
        for code, word in conditions:
            key = "sepsis" if word == "sepsis" else "pneumonia" if word == "pneumonia" else None
            new = codes.get(key) if key else None
            if new and new != code and _valid(new, on):
                replace.append({"from": code, "to": new})
        options.append({"label": f"{cap} due to {organism}", "codes": {"replace": replace}})
    options.append({"label": f"{cap} due to another organism (please specify)", "codes": {}})
    options.append({"label": f"{specimen} isolate considered a colonizer; organism unknown", "codes": {}})
    poss, subj = _pron(ctx)
    question = (f"{ctx.patient_name} was treated for {' and '.join(reversed(words)) if sepsis else phrase} "
                f"{_stay_words(ctx)}. The results below were reported during the stay. Based on your clinical "
                f"judgment, can you clarify the organism responsible for the {phrase}, if known?")
    return {"topic": "culture results", "condition": f"organism of the {phrase}", "options": options,
            "question": re.sub(r"\s+", " ", question), "new_diagnosis": False}


def _anemia(findings: list[dict], ctx: Context, on: dt.date) -> dict | None:
    poss, _ = _pron(ctx)
    obstetric = bool(ctx.delivery and ctx.setting == "obstetric_inpatient")
    poa = "N" if obstetric else _poa_after_admission(findings, ctx)
    if obstetric:
        add = [{"code": "O9081", "poa": "N"}, {"code": "D62", "poa": "N"}]
    else:
        add = [{"code": "D62", "poa": poa}]
    add = [a for a in add if _valid(a["code"], on)]
    when = ""
    if obstetric:
        method = (ctx.delivery.get("method") or "").replace("_", " ")
        kind = "cesarean delivery" if "cesarean" in method else "vaginal delivery" if method else "delivery"
        when = f"after {poss} {kind} on {ind.mdy(_d(ctx.delivery.get('delivery_ts')))}"
        topic = "hemoglobin after delivery"
    elif ctx.px:
        when = "after the procedure"
        topic = "hemoglobin after surgery"
    else:
        when = "during the stay"
        topic = "hemoglobin"
    return {"topic": topic, "condition": "acute blood loss anemia",
            "options": [{"label": "Acute blood loss anemia", "codes": {"add": add}},
                        {"label": "No separate anemia diagnosis", "codes": {}}],
            "question": f"{ctx.patient_name}'s hemoglobin changed {when}, as shown below. Based on your clinical "
                        f"judgment, can you clarify the clinical significance of these findings?",
            "new_diagnosis": True}


def _d(x) -> dt.datetime | None:
    from ccc.actions import clock
    return clock.ts(x)


CKD_STAGES = [(90, "1", "N181"), (60, "2", "N182"), (45, "3a", "N1831"), (30, "3b", "N1832"), (15, "4", "N184"),
              (0, "5", "N185")]
STAGE_WINDOW_DAYS = 365  # the eGFRs a stage rests on: the year before the query


def _egfr_values(findings: list[dict], ctx: Context) -> list[float]:
    """The eGFR results a kidney query's stages rest on: the patient's from the year before the visit or stay (a stage
    is a value that persists for more than three months, KDIGO 2012), else the latest from the two years before. A
    record without results in the chart (the population describes them) uses the values its findings cite."""
    rows = []
    for r in [*ctx.patient_labs, *ctx.labs]:
        t = _d(r.get("ts"))
        if r.get("test") == "egfr" and r.get("value") is not None and t and t.date() <= ctx.service_date:
            rows.append((t, float(r["value"])))
    recent = [v for t, v in rows if t.date() >= ctx.service_date - dt.timedelta(days=STAGE_WINDOW_DAYS)]
    if recent:
        return recent
    older = sorted(r for r in rows if r[0].date() >= ctx.service_date - dt.timedelta(days=730))
    if older:
        return [older[-1][1]]
    return list(_facts(findings, ctx).get("egfr") or [])


def _stage(egfr: float) -> tuple[str, str]:
    for floor, stage, code in CKD_STAGES:
        if egfr >= floor:
            return stage, code
    return "5", "N185"


def _ckd(findings: list[dict], ctx: Context, on: dt.date) -> dict | None:
    vals = _egfr_values(findings, ctx)
    code_to = next((c for c in _code_to(findings) if c.startswith("N18")), None)
    order = [s for _, s, _ in CKD_STAGES]
    if vals:
        # Only the stages the year's results support: eGFR 20.6 and 21 are stage 4, never 3a; a neighbouring stage
        # only when one of those results falls in it.
        stages = sorted({_stage(v)[0] for v in vals}, key=order.index)
    elif code_to:
        stages = [next((s for _, s, c in CKD_STAGES if c == code_to), "3a")]
    else:
        return None
    present = {c for ch in ctx.charges.values() for c in ch.get("dx") or []} | {d["code"] for d in ctx.dx}
    combos = []
    if "I10" in present and _valid("I129", on):
        combos.append({"from": "I10", "to": "I129"})
    if "E119" in present and _valid("E1122", on):
        combos.append({"from": "E119", "to": "E1122"})

    def opt(s: str) -> dict:
        c = next(cc for _, ss, cc in CKD_STAGES if ss == s)
        return {"label": f"Chronic kidney disease, stage {s}",
                "codes": {"add": [{"code": c, "poa": None}] if _valid(c, on) else [], "replace": combos}}

    poss, subj = _pron(ctx)
    heard = any((e.get("kind") == "transcript" or ind.parse_ref(e.get("ref"))["table"] == "transcript")
                for e in _evidence(findings))
    lead = (f"During today's visit {ctx.patient_name} described a kidney diagnosis, and the results below are in "
            f"{poss} chart." if heard else f"The results below are in {ctx.patient_name}'s chart.")
    tail = " Your note is still open." if _note_open(ctx) else ""
    when = "today" if ctx.setting == "clinic" else "during this stay"
    return {"topic": "kidney function", "condition": f"chronic kidney disease stage {stages[0]}",
            # The supported stages, then Other and Clinically undetermined (added to every query).
            "options": [opt(st) for st in stages],
            "question": f"{lead}{tail} Based on your clinical judgment, please document the kidney diagnosis, if any, "
                        f"that you assessed {when}.",
            "new_diagnosis": True}


def _simple(topic: str, condition: str, choices: list[tuple[str, list[str]]], question: str | None = None,
            poa_rule: bool = True, supported: Callable[[list[dict], Context], list[tuple[str, list[str]]] | None]
            | None = None, chronic: bool = False) -> Callable[[list[dict], Context, dt.date], dict]:
    """An option set. `supported` narrows the choices to those the indicators support (None keeps them all); a
    set left with one clinical choice also offers "Not clinically supported", and a chronic condition at a clinic
    visit "Not assessed today"."""
    def build(findings: list[dict], ctx: Context, on: dt.date) -> dict:
        poa = _poa_after_admission(findings, ctx) if poa_rule else None
        narrowed = supported(findings, ctx) if supported else None
        # The narrowed clinical choices keep the set's own non-clinical ones ("Not clinically supported").
        picked = [*narrowed, *(c for c in choices if not c[1] and c not in narrowed)] if narrowed else choices
        clinical = [c for c in picked if c[1]]
        if len(clinical) < 2 and not any(label in (NOT_SUPPORTED, "Not clinically significant")
                                         for label, _ in picked):
            picked = [*picked, (NOT_SUPPORTED, [])]
        if chronic and ctx.setting == "clinic":
            picked = [*picked, (NOT_ASSESSED, [])]
        options = []
        for label, codes in picked:
            add = [{"code": c, "poa": poa} for c in codes if _valid(c, on)]
            options.append({"label": label, "codes": {"add": add} if add else {}})
        q = question or (f"The findings below are in {ctx.patient_name}'s record {_stay_words(ctx)}. Based on your "
                         f"clinical judgment, can you clarify the diagnosis these findings represent, if any?")
        return {"topic": topic, "condition": condition, "options": options, "question": re.sub(r"\s+", " ", q).strip(),
                "new_diagnosis": True}
    return build


def _breathing(findings: list[dict], ctx: Context) -> list[tuple[str, list[str]]] | None:
    """Respiratory failure options the values support: hypoxia (SpO2 90% or less, PaO2 under 60), hypercapnia (PaCO2
    over 50 with a pH under 7.35, or no pH), both; with nothing measured, the type the engines' code names."""
    f = _facts(findings, ctx)
    spo2, pao2 = min(f.get("spo2") or [999]), min(f.get("pao2") or [999])
    paco2, ph = max(f.get("paco2") or [0]), min(f.get("ph") or [9])
    hypoxia, hypercapnia = spo2 <= 90 or pao2 < 60, paco2 > 50 and ph < 7.35 if f.get("ph") else paco2 > 50
    out: list[tuple[str, list[str]]] = []
    if not (hypoxia or hypercapnia):
        codes = _code_to(findings)
        hypoxia, hypercapnia = _starts(codes, "J9601", "J9621", "J9691"), _starts(codes, "J9602", "J9622", "J9692")
        if not (hypoxia or hypercapnia):
            return [RESPIRATORY["nos" if _starts(codes, "J969") else "acute"]] if codes else None
    if hypoxia:
        out.append(RESPIRATORY["hypoxia"])
    if hypercapnia:
        out.append(RESPIRATORY["hypercapnia"])
    if hypoxia and hypercapnia:
        out.append(RESPIRATORY["both"])
    if hypoxia:
        out.append(("Hypoxemia without respiratory failure", ["R0902"]))
    return out


def _nutrition(findings: list[dict], ctx: Context) -> list[tuple[str, list[str]]] | None:
    """Malnutrition severities the evidence supports (ASPEN and Academy weight-loss thresholds: 2% in a week, 5% in a
    month, 7.5% in three months, 10% in six, 20% in a year; intake under half of needs supports severe, under three
    quarters moderate); with neither described, the severity the engines' code names."""
    f = _facts(findings, ctx)
    sev: set[str] = set()
    if f.get("weight_loss"):
        pct, months = f["weight_loss"]
        limit = 2 if months < 0.5 else 5 if months <= 1.5 else 7.5 if months <= 4.5 else 10 if months <= 9 else 20
        if pct >= limit:
            sev.add("moderate")
        if pct > limit:
            sev.add("severe")
    if f.get("intake_under"):
        sev |= {"moderate", "severe"} if f["intake_under"] <= 0.5 else {"moderate"}
    codes = _code_to(findings)
    if not sev:
        sev = {"severe"} if _starts(codes, "E43") else {"moderate"} if _starts(codes, "E440") else \
            {"mild"} if _starts(codes, "E441") else set()
    choices = {"severe": ("Severe protein-calorie malnutrition", ["E43"]),
               "moderate": ("Moderate protein-calorie malnutrition", ["E440"]),
               "mild": ("Mild protein-calorie malnutrition", ["E441"])}
    return [choices[k] for k in ("severe", "moderate", "mild") if k in sev] or None


def _kidney_injury(findings: list[dict], ctx: Context) -> list[tuple[str, list[str]]] | None:
    """AKI by KDIGO (creatinine up 0.3 mg/dL in 48 hours or to 1.5 times baseline): when the rise meets it, prerenal
    azotemia without injury isn't offered; chronic kidney disease without an acute change only when the patient has
    it and the rise doesn't."""
    f = _facts(findings, ctx)
    kdigo = None
    if f.get("creatinine_rise"):
        a, b, hours = f["creatinine_rise"]
        kdigo = (b - a >= 0.3 and (hours is None or hours <= 48)) or b >= 1.5 * a
    else:
        vals = [float(r["value"]) for r in ctx.labs if r.get("test") == "creatinine" and r.get("value") is not None]
        if len(vals) >= 2:
            kdigo = max(vals) - vals[0] >= 0.3 or max(vals) >= 1.5 * vals[0]
    ckd = any(d["code"].startswith("N18") for d in ctx.dx)
    out = [("Acute kidney injury", ["N179"])]
    if not kdigo:
        out.append(("Prerenal azotemia without acute kidney injury", ["R392"]))
        if ckd:
            out.append(("Chronic kidney disease without an acute change", []))
    return out


def _cardiac(findings: list[dict], ctx: Context) -> list[tuple[str, list[str]]] | None:
    """Heart failure types the ejection fraction supports: preserved (50% or more) diastolic, reduced (40% or less)
    systolic, both in between; with no EF, every type."""
    ef = (_facts(findings, ctx).get("ef") or [None])[-1]
    if ef is None:
        return None
    dia = [("Acute on chronic diastolic (preserved ejection fraction) heart failure", ["I5033"]),
           ("Chronic diastolic heart failure without an acute change", ["I5032"])]
    sys_ = [("Acute on chronic systolic (reduced ejection fraction) heart failure", ["I5023"]),
            ("Chronic systolic heart failure without an acute change", ["I5022"])]
    return dia if ef >= 50 else sys_ if ef <= 40 else [dia[0], sys_[0]]


def _body_mass(findings: list[dict], ctx: Context) -> list[tuple[str, list[str]]] | None:
    bmi = max(_facts(findings, ctx).get("bmi") or [0]) or None
    if bmi is None:
        return None
    if bmi >= 40:
        return [("Severe obesity", ["E6601"]), ("Obesity", ["E669"]), ("Not clinically significant", [])]
    if bmi >= 30:
        return [("Obesity", ["E669"]), ("Not clinically significant", [])]
    if bmi >= 25:
        return [("Overweight", ["E663"]), ("Not clinically significant", [])]
    return None


TOBACCO = ("F17", "Z720", "Z87891")
DEMENTIA = ("F01", "F02", "F03")


def _answer_codes(findings: list[dict]) -> dict:
    """What the engines say an answer would do to the codes (a finding's if_answered: add, remove), when they say."""
    for f in findings:
        said = f.get("if_answered") or (f.get("detail") or {}).get("if_answered")
        if isinstance(said, dict) and (said.get("add") or said.get("remove")):
            return {k: list(said[k]) for k in ("add", "remove") if said.get(k)}
    return {}


def _codes_named(findings: list[dict]) -> list[str]:
    """The codes a finding is about: its code_to, and what an answer would add or take off."""
    said = _answer_codes(findings)
    return _code_to(findings) + [str(c.get("code") or "").replace(".", "") for k in ("add", "remove")
                                 for c in said.get(k) or []]


def _visit_words(ctx: Context) -> str:
    """'on 10/29/2026' for a visit, the stay's dates for a stay."""
    if ctx.setting == "clinic" or not ctx.discharge:
        when = ctx.admit or ctx.discharge
        return f"on {ind.mdy(when)}" if when else ""
    return _stay_words(ctx)


def _tobacco(findings: list[dict], ctx: Context, on: dt.date) -> dict:
    """Tobacco use where the encounter's record disagrees with itself (its recording against its signed note): the
    physician says which is right. A current smoker is indexed to nicotine dependence (ICD-10-CM Index, Smoker)."""
    his, _ = _pron(ctx)
    said = _answer_codes(findings) or {"add": [{"code": "F17210"}], "remove": [{"code": "Z87891"}]}
    heard = next((e for e in _evidence(findings) if ind.parse_ref(e.get("ref"))["table"] == "transcript"), None)
    question = (f"The {ind.recording_word(ctx, heard)} and the signed note of {ctx.patient_name}'s visit "
                f"{_visit_words(ctx)} "
                f"describe {his} tobacco use differently; the findings are below. Based on your clinical judgment, can "
                f"you clarify {his} tobacco use at that visit?")
    return {"topic": "tobacco use", "condition": "nicotine dependence",
            "options": [{"label": "Current cigarette smoking", "codes": said},
                        {"label": "Former smoker, not smoking now", "codes": {}}],
            "question": re.sub(r"\s+", " ", question).strip(), "new_diagnosis": True}


def _cognition(findings: list[dict], ctx: Context, on: dt.date) -> dict:
    """A dementia the record points to (the recording, a medication for it) that no signed note diagnoses: whether it
    is clinically valid and of which type, with a memory deficit alone as an answer."""
    said = _answer_codes(findings) or {"add": [{"code": c} for c in _code_to(findings) if c.startswith(DEMENTIA)]}
    question = (f"The findings below are in {ctx.patient_name}'s record {_stay_words(ctx) or _visit_words(ctx)}. Based "
                f"on your clinical judgment, can you clarify the diagnosis these findings represent, if any?")
    return {"topic": "cognitive status", "condition": "dementia",
            "options": [{"label": "Vascular dementia", "codes": said if said.get("add") else {}},
                        {"label": "Memory deficit without dementia", "codes": {}}],
            "question": re.sub(r"\s+", " ", question).strip(), "new_diagnosis": True}


def _conflict(findings: list[dict], ctx: Context, on: dt.date) -> dict:
    word = ind.recording_word(ctx, next((e for e in _evidence(findings)
                                         if ind.parse_ref(e.get("ref"))["table"] == "transcript"), None))
    open_note = " Your note is still open." if _note_open(ctx) else ""
    return {"topic": f"{word} and draft note", "condition": "findings in the recording missing from the draft note",
            "options": [{"label": "The findings are present and under evaluation", "codes": {}},
                        {"label": "The findings are present and not clinically significant today", "codes": {}},
                        {"label": "The draft note is correct as written", "codes": {}}],
            "question": f"Today's {word} and the draft note differ on the findings below.{open_note} Based on your "
                        f"clinical judgment, please review the draft and document your assessment of these findings.",
            "new_diagnosis": False}


def _generic(findings: list[dict], ctx: Context, on: dt.date) -> dict | None:
    codes = [c for c in _code_to(findings) if _valid(c, on)]
    if not codes:
        return None
    labels = []
    for c in codes:
        try:
            labels.append((refdata.lookup("icd10cm", c, on) or {}).get("label") or c)
        except Exception:  # noqa: BLE001
            labels.append(c)
    return _simple("clinical findings", labels[0].lower(),
                   [(labels[0], [codes[0]]), (NOT_SUPPORTED, [])], chronic=True)(findings, ctx, on)


OPTION_SETS: list[OptionSet] = [
    OptionSet("tobacco_use", lambda fs, ctx: _starts(_codes_named(fs), *TOBACCO), _tobacco),
    OptionSet("cognitive_status", lambda fs, ctx: _starts(_codes_named(fs), *DEMENTIA), _cognition),
    OptionSet("organism", lambda fs, ctx: any(_has(fs, "lab", c) for c in CULTURES)
              or "organism" in " ".join((f.get("summary") or "").lower() for f in fs), _organism),
    OptionSet("blood_loss_anemia", lambda fs, ctx: _starts(_code_to(fs), "D62", "O9081")
              or (_has(fs, "lab", "hgb", "hct") and (any(t == "mar" for t, _ in _tables(fs))
                                                    or _has(fs, "flowsheet", "qbl_ml"))), _anemia),
    OptionSet("ckd_stage", lambda fs, ctx: _starts(_code_to(fs), "N18") or _has(fs, "lab", "egfr"), _ckd),
    OptionSet("aki", lambda fs, ctx: _starts(_code_to(fs), "N17") or (_has(fs, "lab", "creatinine")
                                                                      and not _code_to(fs)),
              _simple("kidney function", "acute kidney injury",
                      [("Acute kidney injury", ["N179"]), ("Prerenal azotemia without acute kidney injury", ["R392"])],
                      supported=_kidney_injury)),
    OptionSet("encephalopathy", lambda fs, ctx: _starts(_code_to(fs), "G934", "G92")
              or _has(fs, "flowsheet", "gcs", "cam_icu", "rass"),
              _simple("mental status", "encephalopathy",
                      [("Acute metabolic encephalopathy", ["G9341"]),
                       ("Delirium due to a known physiological condition", ["F05"]),
                       ("Altered mental status without a more specific diagnosis", ["R4182"])])),
    OptionSet("respiratory_failure", lambda fs, ctx: _starts(_code_to(fs), "J96")
              or _has(fs, "lab", "pao2", "paco2") or _has(fs, "flowsheet", "spo2", "fio2", "o2_lpm"),
              _simple("respiratory status", "acute respiratory failure",
                      [RESPIRATORY["hypoxia"], RESPIRATORY["hypercapnia"], RESPIRATORY["both"],
                       ("Hypoxemia without respiratory failure", ["R0902"])], supported=_breathing)),
    OptionSet("malnutrition", lambda fs, ctx: _starts(_code_to(fs), "E43", "E44", "E46")
              or _has(fs, "lab", "albumin", "prealbumin"),
              _simple("nutrition status", "malnutrition",
                      [("Severe protein-calorie malnutrition", ["E43"]),
                       ("Moderate protein-calorie malnutrition", ["E440"]),
                       ("Mild protein-calorie malnutrition", ["E441"]), (NOT_SUPPORTED, [])], supported=_nutrition)),
    OptionSet("heart_failure", lambda fs, ctx: _starts(_code_to(fs), "I50") or _has(fs, "lab", "bnp"),
              _simple("cardiac function", "heart failure",
                      [("Acute on chronic diastolic (preserved ejection fraction) heart failure", ["I5033"]),
                       ("Acute on chronic systolic (reduced ejection fraction) heart failure", ["I5023"]),
                       ("Chronic diastolic heart failure without an acute change", ["I5032"]),
                       (NOT_SUPPORTED, [])], supported=_cardiac, chronic=True)),
    OptionSet("hyponatremia", lambda fs, ctx: _starts(_code_to(fs), "E871") or _has(fs, "lab", "sodium"),
              _simple("sodium level", "hyponatremia",
                      [("Hyponatremia", ["E871"]), ("Not clinically significant", [])])),
    OptionSet("weight", lambda fs, ctx: _starts(_code_to(fs), "E66", "Z68") or _has(fs, "flowsheet", "bmi"),
              _simple("body mass index", "obesity",
                      [("Obesity", ["E669"]), ("Overweight", ["E663"]), ("Not clinically significant", [])],
                      poa_rule=False, supported=_body_mass, chronic=True)),
    OptionSet("documentation_conflict", lambda fs, ctx: any(e.get("kind") == "unsigned_draft" for e in _evidence(fs))
              and any(ind.parse_ref(e.get("ref"))["table"] == "transcript" for e in _evidence(fs)), _conflict),
    OptionSet("generic", lambda fs, ctx: True, _generic),
]


HINTS = {"organism": "organism", "culture": "organism", "blood loss": "blood_loss_anemia",
         "anemia": "blood_loss_anemia", "hemoglobin": "blood_loss_anemia",
         "ckd": "ckd_stage", "kidney disease": "ckd_stage", "aki": "aki", "acute kidney": "aki",
         "encephalopathy": "encephalopathy", "respiratory": "respiratory_failure", "malnutrition": "malnutrition",
         "heart failure": "heart_failure", "sodium": "hyponatremia", "obesity": "weight",
         "tobacco": "tobacco_use", "smok": "tobacco_use", "nicotine": "tobacco_use", "dementia": "cognitive_status",
         "cognitive": "cognitive_status", "conflict": "documentation_conflict", "recording": "documentation_conflict",
         "draft": "documentation_conflict"}


CONCEPTS = {"ckd": "ckd_stage", "anemia": "blood_loss_anemia", "blood_loss_anemia": "blood_loss_anemia", "aki": "aki",
            "encephalopathy": "encephalopathy", "respiratory_failure": "respiratory_failure",
            "malnutrition": "malnutrition", "heart_failure": "heart_failure", "hyponatremia": "hyponatremia",
            "obesity": "weight", "organism": "organism", "tobacco": "tobacco_use", "tobacco_use": "tobacco_use",
            "smoking": "tobacco_use", "dementia": "cognitive_status", "cognition": "cognitive_status"}


def _hinted(findings: list[dict]) -> OptionSet | None:
    """The option set the engines name in a finding's query hint ({condition, kind}), if any."""
    by_id = {s.id: s for s in OPTION_SETS}
    for f in findings:
        q = f.get("query") if isinstance(f.get("query"), dict) else {}
        kind = str(q.get("kind") or "").lower()
        if kind in by_id:
            return by_id[kind]
        concept = str(q.get("concept") or "").lower()
        if kind != "conflict" and CONCEPTS.get(concept) in by_id:
            return by_id[CONCEPTS[concept]]
        text = f"{kind} {q.get('condition') or ''} {f.get('condition') or ''}".lower().replace("_", " ")
        for word, sid in HINTS.items():
            if word in text:
                return by_id[sid]
    return None


def pick_set(findings: list[dict], ctx: Context) -> OptionSet:
    hinted = _hinted(findings)
    if hinted and hinted.id != "generic":
        return hinted
    for s in OPTION_SETS:
        try:
            if s.match(findings, ctx):
                return s
        except Exception:  # noqa: BLE001
            log.exception("option set %s failed to match", s.id)
    return OPTION_SETS[-1]


def final_ts(ctx: Context) -> dt.datetime | None:
    """When the record became final: a billed facility claim, a signed visit note, else None (still open)."""
    from ccc.actions import clock
    fac = ctx.facility_claim
    if fac and is_billed(fac):
        return clock.ts(fac.get("submitted_ts")) or ctx.discharge
    if ctx.setting == "clinic":
        own = [n for n in ctx.notes.values() if n.get("this_encounter")]
        if own and all(n.get("signed_ts") for n in own):
            return max(clock.ts(n["signed_ts"]) for n in own)
        pro = [c for c in ctx.pro_claims() if is_billed(c)]
        if pro:
            return min(clock.ts(c.get("submitted_ts")) or ctx.discharge for c in pro)
    return None


HOUSE_RULE = ("House rule: a query goes out while the stay or visit is open or before the claim is final; after the "
              "final bill only under the post-bill exception, for a record that disagrees with itself. AHIMA/ACDIS "
              "leave post-bill queries to the organization's policy (2026 update XIII.IV, p.28; 2022 update, Timing of "
              "Queries, p.14).")
# A retrospective answer goes in an addendum to the record (AHIMA/ACDIS 2026 update V, p.7).
ADDENDUM = "Please document your answer in a dated addendum to the signed note."


def conflict_signer(indicators: list[dict], ctx: Context, prov: str | None) -> str | None:
    """For a query whose indicators set turns of the encounter's own recording against its own signed note (a record
    that disagrees with itself): who signed that note, the provider asked when there are several; else None."""
    refs = [ind.parse_ref(i.get("ref")) for i in indicators]
    if not any(r["table"] == "transcript" and r["name"] in ctx.transcripts for r in refs):
        return None
    signed = [n for n in (ctx.notes.get(r["name"] or "") or {} for r in refs if r["table"] == "note")
              if n.get("this_encounter") and n.get("signed_ts") and n.get("author_id")]
    if not signed:
        return None
    if prov in {n["author_id"] for n in signed}:
        return prov
    return max(signed, key=lambda n: str(n["signed_ts"]))["author_id"]


def post_bill_sent(ctx: Context, final: dt.datetime | None) -> int:
    """The queries already sent on this record after its final bill."""
    from ccc.actions import clock
    if final is None:
        return 0
    return sum(1 for q in ctx.queries if (clock.ts(q.get("sent_ts")) or dt.datetime.min) >= final)


def timing(ctx: Context, now: dt.datetime, conflict: bool = False, house_rule: str | None = None) -> dict:
    """When in the encounter's life the query goes out: concurrent (stay or note still open) or retrospective
    (after discharge, before or after final coding, before the bill), with the house rule that stops at the bill;
    `conflict` marks a query after the bill on a record that disagrees with itself."""
    fin = final_ts(ctx)
    if fin is not None:
        kind, label = "retrospective_postbill", "Retrospective: after the bill" + (
            "; the record disagrees with itself" if conflict else "")
    elif ctx.setting == "clinic":
        kind, label = ("concurrent", "Concurrent: the visit note is still open") if _note_open(ctx) else \
            ("retrospective_prebill", "Retrospective: after the visit note is signed, before the bill")
    elif ctx.discharge is None or ctx.discharge > now:
        kind, label = "concurrent", "Concurrent: during the stay"
    elif ctx.dx:
        kind, label = "retrospective_prebill", "Retrospective: after discharge, after coding, before the bill"
    else:
        kind, label = "retrospective_prebill", "Retrospective: after discharge, before final coding and the bill"
    rule = house_rule or HOUSE_RULE
    if not rule.lower().startswith("house rule"):
        rule = f"House rule: {rule[:1].lower()}{rule[1:]}"  # the template's own words, named as the house rule
    return {"kind": kind, "label": label, "house_rule": rule}


def provider_for(findings: list[dict], ctx: Context) -> str | None:
    """Who answers: the provider the engines name (the finding's query.to), else the provider whose signed statement
    the finding cites most, else the attending."""
    for f in findings:
        to = (f.get("query") or {}).get("to") if isinstance(f.get("query"), dict) else None
        if isinstance(to, dict) and to.get("prov_id"):
            return str(to["prov_id"])
    counts: dict[str, int] = {}
    for e in _evidence(findings):
        r = ind.parse_ref(e.get("ref"))
        if r["table"] == "note":
            n = ctx.notes.get(r["name"] or "") or {}
            if n.get("this_encounter") and n.get("author_id") and n.get("kind") not in ("nursing", "dietitian"):
                counts[n["author_id"]] = counts.get(n["author_id"], 0) + 1
    if ctx.enc.get("attending_id"):
        counts[ctx.enc["attending_id"]] = counts.get(ctx.enc["attending_id"], 0) + 1
    return max(counts, key=counts.get) if counts else None


_TEMPLATES: dict[tuple, tuple[dict, str]] = {}


def template_for(on: dt.date, con=None) -> tuple[dict, str]:
    """The query template in force on a date and its version, cached per database file and date."""
    from ccc import rules

    key = (str(db.current_path()), on)
    if key not in _TEMPLATES:
        _TEMPLATES[key] = rules.query_template(on_date=on, con=con)
    return _TEMPLATES[key]


def clear_caches() -> None:
    _TEMPLATES.clear()


def draft(findings: list[dict], ctx: Context, now: dt.datetime, query_id: str, use_llm: bool | None = None,
          con=None, earlier: int = 0) -> dict:
    """A query draft: {query (what the provider sees), internal (codes per answer, topic, set), violations, text}."""
    from ccc import rules

    on = ctx.service_date
    s = pick_set(findings, ctx)
    built = s.build(findings, ctx, on) if s.build else None
    if built is None and s.id != "generic":
        s, built = OPTION_SETS[-1], _generic(findings, ctx, on)
    inds = ind.indicators(findings, ctx, extra=ind.decisive(s.id, findings, ctx))
    prov = provider_for(findings, ctx)
    options = [o["label"] for o in (built or {}).get("options", [])] + [OTHER, UNDETERMINED]
    fin = final_ts(ctx)
    # After the final bill, the query template's exception: a record that disagrees with itself, asked of the provider
    # who signed the note, once, with the claim corrected whichever way the answer goes. `earlier` counts the queries
    # this pass already drafted after the bill on the same record.
    signer = conflict_signer(inds, ctx, prov) if fin is not None else None
    prov = signer or prov
    query = {
        "query_id": query_id,
        "title": f"CDI provider query - {(built or {}).get('topic', 'clinical findings')}",
        "question": (built or {}).get("question") or "",
        "format": "multiple_choice",
        "options": options,
        "indicators": [{"text": i["text"], "source": i["source"], "ref": i.get("ref"),
                        "ts": i["ts"].isoformat() if isinstance(i.get("ts"), dt.datetime) else i.get("ts")}
                       for i in inds],
        "condition": (built or {}).get("condition") or "",
        "new_diagnosis": bool((built or {}).get("new_diagnosis", True)),
        "poa": False,
        # A draft has no sent time: the check runs against the time it is drafted, and again when it is sent.
        "drafted_ts": now.isoformat(),
        "final_ts": fin.isoformat() if fin else None,
        "campaign": False,
        "to": {"prov_id": prov, "name": ctx.provider_name(prov)},
    }
    if signer:
        query["post_bill"] = {"reason": "record_conflict", "note_signer": signer,
                              "earlier_queries": post_bill_sent(ctx, fin) + earlier, "correction": "either_way"}
    text = llm.Draft(query["question"], None, None, False, "template", None)
    if built and (use_llm if use_llm is not None else llm.enabled()):
        facts = {"kind": "cdi_query_question", "topic": built["topic"], "patient": ctx.patient_name,
                 "indicators": [i["text"] for i in query["indicators"]], "options": options,
                 "template": query["question"]}

        def check(candidate: str) -> list[dict]:
            return rules.validate_query({**query, "question": candidate})

        text = llm.draft("cdi_query_question", facts, query["question"], check=check, call=True)
        query["question"] = text.text
    if signer:
        query["question"] = f"{query['question']} {ADDENDUM}"
    body, version = template_for(now.date(), con)
    violations = [{**v, "version": version} for v in [*rules.validate_query(query, template_body=body),
                                                      *unsupported_options(query)]] if built else [
        {"code": "no_clinical_option", "message": "No clinically supported answer could be built from the finding.",
         "citation": "AHIMA/ACDIS 2026 V.II.A", "field": "options", "rule_id": rules.QUERY_RULE_ID, "version": version}]
    return {"query": query, "timing": timing(ctx, now, bool(signer), (body.get("timing") or {}).get("house_rule")),
            "internal": {"option_set": s.id, "topic": (built or {}).get("topic"),
                         "option_codes": {o["label"]: o.get("codes") or {} for o in (built or {}).get("options", [])},
                         "never_shown": "The codes each answer would support stay out of the provider's query."},
            "violations": violations, "template_version": version, "text": text}


# --- every clinical option rests on the indicators the query cites (AHIMA/ACDIS 2026 V.II.A) --------------------------
STAGE_OPTION = re.compile(r"chronic kidney disease,? stage (1|2|3a|3b|4|5)\b", re.I)
EGFR_IN_WORDS = re.compile(r"\beGFR(?: of| was| is)?\s+(\d+(?:\.\d+)?)(?![\d/:])", re.I)


def _cited_egfrs(query: dict) -> list[tuple[dt.datetime | None, float]]:
    """(time, value) of each eGFR result the query's indicators cite: a lab result's value follows its time ("eGFR
    12/14 08:52: 21 mL/min/1.73m2"); a described result names it after the word ("eGFR 48 and 50" gives 48)."""
    out = []
    for i in query.get("indicators") or []:
        if not isinstance(i, dict):
            continue
        ref = ind.parse_ref(i.get("ref"))
        text = str(i.get("text") or "")
        if ref["table"] == "lab" and ref["name"] == "egfr":
            m = re.match(r"\s*(\d+(?:\.\d+)?)", text.rsplit(": ", 1)[-1])
            if m:
                out.append((ref["ts"] or _d(i.get("ts")), float(m[1])))
        elif not ref["table"]:
            out += [(_d(i.get("ts")), float(v)) for v in EGFR_IN_WORDS.findall(text)]
    return out


def unsupported_options(query: dict) -> list[dict]:
    """The clinical options the query's own indicators don't support, as violations in validate_query's shape: a chronic
    kidney disease stage needs a cited eGFR in that stage's range from the year before the query (a stage persists;
    an older value shows the trend but supports no stage). Checked when a query is drafted and again when it is sent."""
    when = _d(query.get("sent_ts") or query.get("drafted_ts"))
    since = (when.date() - dt.timedelta(days=STAGE_WINDOW_DAYS)) if when else None
    egfrs = _cited_egfrs(query)
    out = []
    for o in query.get("options") or []:
        label = o.get("label") if isinstance(o, dict) else str(o)
        m = STAGE_OPTION.search(label or "")
        if not m:
            continue
        backing = [v for t, v in egfrs if _stage(v)[0] == m[1] and (not since or not t or t.date() >= since)]
        if not backing:
            out.append({"code": "unsupported_option", "field": "options",
                        "message": f"\u201c{label}\u201d isn't supported by an eGFR the query cites from the year "
                                   f"before it. Offer only the options the indicators support.",
                        "citation": "AHIMA/ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 Update) "
                                    "V.II.A", "rule_id": "QUERY-TEMPLATE"})
    return out
