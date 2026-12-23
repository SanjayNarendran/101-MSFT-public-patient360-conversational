"""Evidence references made readable: the clinical indicators a query lists, and the quotes and timed data an appeal
cites, each with its time, its value and where it sits in the record.

Evidence items come from findings (SPEC 5.2): {"ref": "lab:creatinine@2026-11-23T15:06:00", "kind": "indicator",
"value": "2.14 mg/dL", "label": "Creatinine"}, {"ref": "note:c1-n05", "kind": "provider_statement", "quote": ...},
{"ref": "transcript:c4-t01#turn:12", "ts": ..., "role": "patient", "quote": ...}, {"ref": "mar:packed red blood
cells@2026-12-10T08:40:00", ...}. Billing records (pro_charge, account lines) are never clinical indicators.
"""
from __future__ import annotations

import datetime as dt
import functools
import json
import re
from typing import Any

from ccc import paths
from ccc.actions import clock
from ccc.actions.context import Context

LAB_LABELS = {
    "lactate": "Lactate", "wbc": "White blood cells", "bands": "Bands", "creatinine": "Creatinine", "bun": "BUN",
    "platelets": "Platelets", "hgb": "Hemoglobin", "hct": "Hematocrit", "bilirubin": "Bilirubin", "inr": "INR",
    "fibrinogen": "Fibrinogen", "albumin": "Albumin", "prealbumin": "Prealbumin", "bnp": "BNP", "troponin": "Troponin",
    "sodium": "Sodium", "potassium": "Potassium", "glucose": "Glucose", "pao2": "PaO2", "paco2": "PaCO2", "ph": "pH",
    "ast": "AST", "alt": "ALT", "uric_acid": "Uric acid", "protein_creatinine_ratio": "Protein/creatinine ratio",
    "bile_acids": "Bile acids", "gbs": "Group B strep", "blood_culture": "Blood cultures",
    "sputum_culture": "Sputum culture", "urine_culture": "Urine culture", "type_screen": "Type and screen",
    "egfr": "eGFR", "uacr": "Urine albumin-creatinine ratio",
}
FLOW_LABELS = {
    "sbp": "Systolic pressure", "dbp": "Diastolic pressure", "map": "Mean arterial pressure", "hr": "Heart rate",
    "temp_c": "Temperature", "rr": "Respiratory rate", "spo2": "SpO2", "fio2": "FiO2", "o2_device": "Oxygen device",
    "o2_lpm": "Oxygen flow", "gcs": "Glasgow Coma Scale", "cam_icu": "CAM-ICU", "rass": "RASS", "weight_kg": "Weight",
    "bmi": "BMI", "urine_ml": "Urine output", "qbl_ml": "Quantitative blood loss", "cervix_cm": "Cervix",
    "station": "Station", "fhr_category": "Fetal heart rate category", "pain": "Pain score",
}
NOTE_KINDS = {
    "hp": "H&P", "progress": "Progress note", "consult": "Consult note", "op": "Operative note",
    "procedure": "Procedure note", "discharge": "Discharge summary", "ed": "Emergency department note",
    "clinic": "Visit note", "delivery": "Delivery summary", "anesthesia": "Anesthesia note", "nursing": "Nursing note",
    "dietitian": "Dietitian note", "addendum": "Addendum",
}
ROLE_WORDS = {"patient": "Patient", "physician": "Physician", "family": "Family member", "nurse": "Nurse",
              "provider": "Clinician", "clinician": "Clinician"}
BILLING_TABLES = {"pro_charge", "account_px", "account_dx", "account_lines", "claim", "remit", "account_drg"}
DESCRIBED = {"indicator": "Clinical indicators in the chart", "lab": "Lab results", "flowsheet": "Vital signs and "
             "flowsheets", "mar": "Medication administration record", "order": "Orders", "ob_episode": "Prenatal record",
             "ob_delivery": "Delivery record"}
MONEY = re.compile(r"\$\s?\d[\d,]*(\.\d+)?")


def parse_ref(ref: str | None) -> dict:
    """'lab:creatinine@2026-11-23T15:06:00' -> {table: lab, name: creatinine, ts}; 'transcript:c4-t01#turn:12' ->
    {table: transcript, name: c4-t01, turn: 12}; 'note:c1-n05' -> {table: note, name: c1-n05}."""
    out: dict[str, Any] = {"table": None, "name": None, "ts": None, "turn": None, "part": None}
    if not ref:
        return out
    table, _, rest = str(ref).partition(":")
    out["table"] = table
    rest, _, frag = rest.partition("#")
    name, _, at = rest.partition("@")
    out["name"] = name or None
    if at:
        try:
            out["ts"] = clock.ts(at)
        except ValueError:
            out["ts"] = None
    if frag.startswith("turn:"):
        try:
            out["turn"] = int(frag.split(":", 1)[1])
        except ValueError:
            pass
    elif frag:
        out["part"] = frag
    return out


def hm(t: dt.datetime | None) -> str:
    return f"{t:%H:%M}" if t else ""


def md(t: dt.datetime | dt.date | None) -> str:
    return f"{t:%m/%d}" if t else ""


def mdy(t: dt.datetime | dt.date | None) -> str:
    return f"{t:%m/%d/%Y}" if t else ""


def mdhm(t: dt.datetime | None) -> str:
    return f"{t:%m/%d %H:%M}" if t else ""


def clean(text: Any) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return MONEY.sub("", s).strip()


def _num(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:,.0f}" if f.is_integer() and abs(f) >= 1000 else (f"{f:g}" if abs(f) < 1000 else f"{f:,.1f}")


def _lab_value(row: dict) -> str:
    if row.get("value") is not None:
        unit = row.get("unit") or ""
        return f"{_num(row['value'])} {unit}".strip()
    return clean(row.get("text"))


def _flow_value(row: dict) -> str:
    if row.get("value") is not None:
        unit = row.get("unit") or ""
        return f"{_num(row['value'])} {'' if unit in ('/min', 'bpm', 'beats/min') else unit}".strip()
    return clean(row.get("text"))


def _lab_rows(ctx: Context, test: str) -> list[dict]:
    return [r for r in ctx.labs if r.get("test") == test]


def _any_lab(ctx: Context, test: str, t: dt.datetime | None) -> dict | None:
    """A result of the patient's from any encounter (a baseline months earlier), for its value and unit."""
    return _near([r for r in ctx.patient_labs if r.get("test") == test], t)


def _near(rows: list[dict], t: dt.datetime | None) -> dict | None:
    if not t:
        return None
    for r in rows:
        if clock.ts(r.get("ts")) == t:
            return r
    return None


def note_source(ctx: Context, note_id: str | None, kind: str | None = None) -> tuple[str, str, dt.datetime | None]:
    """(label, source text, signed time) of a note."""
    n = ctx.notes.get(note_id or "") or {}
    label = NOTE_KINDS.get(n.get("kind") or "", "Note")
    signed = clock.ts(n.get("signed_ts"))
    when = signed or clock.ts(n.get("service_from"))
    author = n.get("author")
    if kind == "unsigned_draft" or (n and not signed):
        return f"Draft {label.lower()} (not signed)", f"{label} for {mdy(when)}, not yet signed", when
    src = f"{label}, {author}" if author else label
    if signed:
        src += f", signed {mdy(signed)} {hm(signed)}"
    return label, src, when


def _stay(ctx: Context) -> str:
    a, d = ctx.admit, ctx.discharge
    if a and d and a.date() != d.date():
        return f"during the stay {md(a)} to {mdy(d)}"
    if a:
        return f"on {mdy(a)}"
    return ""


# What a recording is called, from words in its own title ("Emergency department evaluation" is the ED recording).
RECORDING_WORDS = (("emergency department", "ED recording"), ("triage", "triage recording"),
                   ("preoperative", "pre-op recording"), ("pre-op", "pre-op recording"),
                   ("bedside", "bedside recording"), ("rounds", "bedside recording"), ("visit", "visit recording"))


@functools.lru_cache(maxsize=64)
def _transcript_file(path: str) -> dict:
    try:
        return json.loads((paths.ROOT / path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _turns(path: str) -> dict[int, dict]:
    return {int(t["turn"]): t for t in _transcript_file(path).get("turns") or [] if t.get("turn") is not None}


def transcript_title(ctx: Context, item: Any = None) -> str | None:
    """The title the recording carries ("Emergency department evaluation"), for an evidence item or transcript id."""
    tid = parse_ref(item.get("ref"))["name"] if isinstance(item, dict) else item
    tr = ctx.transcripts.get(tid or "") or {}
    return (_transcript_file(str(tr["path"])).get("title") if tr.get("path") else None) or tr.get("title")


def recording_word(ctx: Context, item: Any = None) -> str:
    """What the recording an evidence item (or transcript id) points at is called, from its own title; without one,
    from the encounter: the visit recording at a clinic, else the bedside recording."""
    title = (transcript_title(ctx, item) or "").lower() if item is not None else ""
    word = next((w for key, w in RECORDING_WORDS if key in title), None)
    return word or ("visit recording" if ctx.setting == "clinic" else "bedside recording")


def turn(ctx: Context, item: dict) -> dict:
    """The transcript turn an evidence item points at (its time and the speaker's role), from the transcript file."""
    ref = parse_ref(item.get("ref"))
    tr = ctx.transcripts.get(ref["name"] or "") or {}
    if ref["turn"] is None or not tr.get("path"):
        return {}
    return _turns(str(tr["path"])).get(ref["turn"], {})


def _transcript_source(ctx: Context, item: dict) -> tuple[str, dt.datetime | None]:
    ref = parse_ref(item.get("ref"))
    t = clock.ts(item.get("ts")) or clock.ts(turn(ctx, item).get("ts")) or \
        clock.ts((ctx.transcripts.get(ref["name"] or "") or {}).get("ts_start"))
    title = transcript_title(ctx, item)
    word = f"Recording: {title}" if title else recording_word(ctx, item).capitalize()
    return (f"{word}, {mdy(t)} {hm(t)}" if t else word), t


def role_of(ctx: Context, item: dict) -> str:
    role = (item.get("role") or turn(ctx, item).get("role") or "").lower()
    return ROLE_WORDS.get(role, "Speaker")


ABBREVIATIONS = {"dr", "mr", "mrs", "ms", "st", "vs", "no", "approx", "e.g", "i.e", "fig", "pt"}
QUESTION = re.compile(r"\?[\"')\]]*$")
# Plans, instructions and return precautions say what to do, not what was found: not clinical indicators.
INSTRUCTION = re.compile(
    r"^(?:if|when|once|whenever) you\b|^(?:call|come back|return|go to|make sure|try to|remember to|please)\b|"
    r"^(?:it|this|that) (?:should|will|would|can) help\b|^(?:i|we) (?:recommend|want you|would like|will|'ll|'d like)\b|"
    r"^(?:i'd|we'd|i'll|we'll|let's|let us)\b|^(?:good morning|good afternoon|hello|hi)\b", re.I)
HEADING = re.compile(r"^[A-Z0-9][A-Z0-9 &/,'()-]+:?$")
LABELLED = re.compile(r"^[A-Z][A-Za-z /&'()-]{1,40}:\s")
LISTED = re.compile(r"^(?:\d+[.)]|[-*\u2022])\s+")


def split_sentences(text: str) -> list[str]:
    """Sentences, split after ., ! or ? (and a closing quote) unless the word before is an abbreviation."""
    out, start = [], 0
    for m in re.finditer(r"[.!?][\"')\]]?(?=\s|$)", text):
        word = re.search(r"([A-Za-z.]+)[.!?][\"')\]]?$", text[start:m.end()])
        if word and word.group(1).lower().rstrip(".") in ABBREVIATIONS:
            continue
        piece = text[start:m.end()].strip()
        if piece:
            out.append(piece)
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def units(text: str) -> list[str]:
    """A note or a recording turn as sentences: wrapped lines are joined, a heading is dropped, a 'Label: value' line
    or a list item stands on its own."""
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            out.extend(split_sentences(re.sub(r"\s+", " ", " ".join(buf))))
            buf.clear()
    for para in re.split(r"\n\s*\n", text or ""):
        for raw in para.splitlines():
            ln = raw.strip()
            if not ln:
                continue
            if HEADING.match(ln) and not re.search(r"[a-z]", ln):
                flush()
                continue
            if LABELLED.match(ln) or LISTED.match(ln):
                flush()
                ln = LISTED.sub("", ln)
            buf.append(ln)
            if LABELLED.match(ln) and ln.endswith((".", "!", "?")):
                flush()
        flush()
    return out


def _fold(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def cover(text: str, quote: str, start: int | None = None) -> str | None:
    """The whole sentences of `text` that a quote comes from, so a quote cut mid-sentence reads in full; `start` (the
    quote's offset) picks the right one when the words recur. None when the quote isn't in the text."""
    if start is not None and 0 <= start < len(text or ""):
        a, b = text.rfind("\n\n", 0, start), text.find("\n\n", start)
        hit = _cover(text[a + 2 if a >= 0 else 0:b if b >= 0 else len(text)], quote)
        if hit:
            return hit
    return _cover(text, quote)


def _cover(text: str, quote: str) -> str | None:
    us = units(text)
    q = _fold(quote).strip(" .\"'")
    if not us or not q:
        return None
    joined, spans, pos = "", [], 0
    for u in us:
        spans.append((pos, pos + len(u)))
        joined += u + " "
        pos += len(u) + 1
    low = joined.lower()
    i = low.find(q)
    if i < 0:
        i, q = low.find(q[:40]), q[:40]
    if i < 0:
        return None
    j = i + len(q)
    first = next(k for k, (a, b) in enumerate(spans) if i < b + 1)
    last = next((k for k, (a, b) in enumerate(spans) if j <= b + 1), len(spans) - 1)
    return " ".join(us[first:last + 1])


def indicator_text(sentences: str) -> str | None:
    """The sentences that state findings: questions, plans, instructions and greetings dropped. None if nothing is
    left."""
    keep = [s for s in split_sentences(sentences) if not QUESTION.search(s) and not INSTRUCTION.match(s)]
    return clean(" ".join(keep)) or None


def note_text(ctx: Context, note_id: str | None) -> str:
    return str((ctx.notes.get(note_id or "") or {}).get("text") or "")


def turn_text(ctx: Context, item: dict) -> str:
    return str(turn(ctx, item).get("text") or "")


def _full_quote(ctx: Context, e: dict, table: str, name: str | None) -> str | None:
    """A cited quote as the whole sentences it comes from, findings only (None when it states none)."""
    quote = clean(e.get("quote"))
    if not quote:
        return None
    src = note_text(ctx, name) if table == "note" else turn_text(ctx, e)
    start = e.get("start") if isinstance(e.get("start"), int) else None
    whole = cover(src, quote, start) if src else None
    return indicator_text(whole or quote)


WEIGHTS = {"lab": 5, "flowsheet": 4, "note": 5, "draft": 5, "nursing": 3, "physician": 4, "patient": 3,
           "transcript": 2, "mar": 3, "orders": 2, "described": 4, "episode": 3}


def indicators(findings: list[dict], ctx: Context, limit: int = 8, extra: list[dict] | None = None) -> list[dict]:
    """The clinical indicators for a query: one line per lab test or measure (its values in time order, with what the
    chart says about each), medication given, provider statement or recorded finding in whole sentences, each with its
    time and its source in the record. `extra` adds the record's decisive evidence the findings don't cite
    (decisive()). Questions, plans and return precautions aren't indicators. Over the limit, the least decisive lines
    go first, so both sides of a conflict stay."""
    out: list[dict] = []
    seen: set[str] = set()
    quotes: dict[str, dict] = {}
    labs: dict[str, list[tuple[dt.datetime | None, str, dict]]] = {}
    flows: dict[str, list[tuple[dt.datetime | None, str, dict]]] = {}
    orders: dict[Any, list[tuple[str, dict]]] = {}
    for e in [*(e for f in findings for e in f.get("evidence") or []), *(extra or [])]:
        ref = parse_ref(e.get("ref"))
        table = ref["table"]
        if table in BILLING_TABLES or e.get("kind") == "record":
            continue
        key = f"{e.get('ref')}|{e.get('quote') or ''}|{e.get('value') or ''}"
        if key in seen:
            continue
        seen.add(key)
        if table == "lab":
            row = _near(_lab_rows(ctx, ref["name"]), ref["ts"]) or _any_lab(ctx, ref["name"], ref["ts"])
            value = clean(e.get("value"))
            if row and (not value or re.fullmatch(r"[\d.,]+", value)):
                value = _lab_value(row)
            if re.search(r"\bcollected\b", value, re.I) and not re.search(r"growth|result|positive|negative",
                                                                             value, re.I):
                continue  # a specimen collection time, not a result
            if any(t == ref["ts"] for t, _, _ in labs.get(ref["name"], [])):
                continue
            labs.setdefault(ref["name"], []).append((ref["ts"], value, e))
        elif table == "flowsheet":
            if any(t == ref["ts"] for t, _, _ in flows.get(ref["name"], [])):
                continue
            row = _near([r for r in ctx.flows if r.get("measure") == ref["name"]], ref["ts"])
            value = _flow_value(row) if row else clean(e.get("value"))
            note = clean((row or {}).get("text")) if row and row.get("value") is not None else ""
            flows.setdefault(ref["name"], []).append((ref["ts"], f"{value} {note}".strip(), e))
        elif table == "mar":
            t = ref["ts"]
            row = _near([r for r in ctx.mar if (r.get("drug") or "").lower() == (ref["name"] or "").lower()], t)
            dose = clean(e.get("value")) or (f"{row.get('dose') or ''} {row.get('unit') or ''}".strip() if row else "")
            drug = (ref["name"] or "medication").strip()
            out.append({"text": f"{drug[:1].upper()}{drug[1:]} {dose} given {mdhm(t)}".replace("  ", " ").strip(),
                        "source": "Medication administration record", "ref": e.get("ref"), "ts": t,
                        "value": dose, "weight": WEIGHTS["mar"]})
        elif table in ("note", "transcript"):
            if table == "transcript" and str(e.get("says") or "").lower() == "question":
                continue  # the clinician's question; the answer to it is the clinical indicator
            text = _full_quote(ctx, e, table, ref["name"])
            if not text:
                continue
            base = e.get("ref") or ""
            group = quotes.setdefault(base, {"e": e, "texts": []})
            if any(text in t for t in group["texts"]):
                continue
            group["texts"] = [t for t in group["texts"] if t not in text] + [text]
        elif table == "orders":
            orders.setdefault(ref["ts"], []).append((clean(e.get("value")), e))
        elif table in ("ob_episode", "ob_delivery"):
            label = clean(e.get("label") or ("Prenatal record" if table == "ob_episode" else "Delivery record"))
            out.append({"text": f"{label}: {clean(e.get('value'))}", "source": label, "ref": e.get("ref"),
                        "ts": None, "value": clean(e.get("value")), "weight": WEIGHTS["episode"]})
        elif not table and e.get("label") and (e.get("kind") or "indicator") in DESCRIBED:
            # Population evidence is described rather than pointed at (no chart rows): the stay dates time it.
            text = clean(e["label"])
            if not re.search(r"\d", text):
                continue
            when = _stay(ctx)
            out.append({"text": f"{text}{', ' + when if when else ''}", "source": DESCRIBED[e.get("kind") or
                                                                                              "indicator"],
                        "ref": None, "ts": ctx.discharge or ctx.admit, "value": text, "weight": WEIGHTS["described"]})
    for base, group in quotes.items():
        e = group["e"]
        ref = parse_ref(base)
        for text in group["texts"]:
            if ref["table"] == "note":
                label, src, when = note_source(ctx, ref["name"], e.get("kind"))
                recent = when is not None and when.date() >= ctx.service_date - dt.timedelta(days=60)
                kind = (ctx.notes.get(ref["name"] or "") or {}).get("kind")
                w = WEIGHTS["draft"] if label.startswith("Draft") else WEIGHTS["nursing"] if kind in (
                    "nursing", "dietitian") else WEIGHTS["note"]
                out.append({"text": f"{label} {md(when) if recent else mdy(when)}: \"{text}\"", "source": src,
                            "ref": base, "ts": when, "value": text, "weight": w})
            else:
                src, t = _transcript_source(ctx, e)
                who = role_of(ctx, e)
                out.append({"text": f"{who} at {hm(t)} in the {recording_word(ctx, e)}: \"{text}\"", "source": src,
                            "ref": base, "ts": t, "value": text,
                            "weight": WEIGHTS["physician"] if who in ("Physician", "Clinician") else
                            WEIGHTS["patient"] if who == "Patient" else WEIGHTS["transcript"]})
    for t, items in orders.items():
        vals = list(dict.fromkeys(v for v, _ in items if v))
        # An order from before the encounter (a prescription months earlier) carries its year.
        recent = t is not None and t.date() >= ctx.service_date - dt.timedelta(days=60)
        out.append({"text": f"Order{'s' if len(vals) > 1 else ''} {mdhm(t) if recent else mdy(t)}: {'; '.join(vals)}",
                    "source": "Orders" if recent or t is None else f"Orders, {mdy(t)}",
                    "ref": items[-1][1].get("ref"), "ts": t, "value": "; ".join(vals), "weight": WEIGHTS["orders"]})
    for test, pts in labs.items():
        rows = _lab_rows(ctx, test)
        matched = [_near(rows, t) for t, _, _ in pts]
        if len(pts) > 1 and all(m is not None and m.get("value") is not None for m in matched):
            # Numeric results of this stay: one line with the values between the first and last cited result.
            first, last = min(clock.ts(m["ts"]) for m in matched), max(clock.ts(m["ts"]) for m in matched)
            series = [r for r in rows if r.get("value") is not None and first <= clock.ts(r["ts"]) <= last]
            series = series if len(series) <= 5 else [series[0], *series[1:-1][-3:], series[-1]]
            vals = ", ".join(f"{_lab_value(r)} ({mdhm(clock.ts(r['ts']))})" for r in series)
            out.append({"text": f"{LAB_LABELS.get(test, test)} {vals}", "source": "Lab results", "ts": last,
                        "ref": pts[-1][2].get("ref"), "value": ", ".join(_lab_value(r) for r in series),
                        "weight": WEIGHTS["lab"]})
            continue
        for t, value, e in sorted(pts, key=lambda p: p[0] or dt.datetime.min):
            lbl = clean(e.get("label")) or LAB_LABELS.get(test, test)
            recent = t is not None and t.date() >= ctx.service_date - dt.timedelta(days=60)
            this_stay = t is not None and ctx.admit is not None and t >= ctx.admit - dt.timedelta(hours=12)
            out.append({"text": f"{lbl} {mdhm(t) if recent else mdy(t)}: {value}".strip(),
                        "source": "Lab results" if this_stay or t is None else f"Lab results, {mdy(t)}",
                        "ref": e.get("ref"), "ts": t, "value": value, "weight": WEIGHTS["lab"]})
    for measure, pts in flows.items():
        label = FLOW_LABELS.get(measure) or clean(pts[0][2].get("label")) or measure
        pts = sorted(pts, key=lambda p: p[0] or dt.datetime.min)
        vals = "; ".join(f"{v} ({mdhm(t)})" for t, v, _ in pts)
        out.append({"text": f"{label}: {vals}", "source": "Vital signs and flowsheets", "ref": pts[-1][2].get("ref"),
                    "ts": max((t for t, _, _ in pts if t), default=None), "value": vals,
                    "weight": WEIGHTS["flowsheet"]})
    out.sort(key=lambda i: (i["ts"] is None, i["ts"] or dt.datetime.min))
    while len(out) > limit:
        # Too many lines: drop the least decisive; among equals, the earliest line of the source with the most.
        groups: dict[str, list[int]] = {}
        for k, i in enumerate(out):
            groups.setdefault(str(i.get("source")), []).append(k)
        low = min(i["weight"] for i in out)
        cands = [k for k, i in enumerate(out) if i["weight"] == low]
        out.pop(max(cands, key=lambda k: (len(groups[str(out[k].get("source"))]), -k)))
    for i in out:
        i.pop("weight", None)
    return out


# --- the record's decisive evidence ------------------------------------------------------------------------------------
def _lab_item(r: dict) -> dict:
    return {"ref": f"lab:{r['test']}@{clock.ts(r['ts']).isoformat()}", "kind": "indicator", "value": _lab_value(r),
            "label": LAB_LABELS.get(r["test"], r["test"])}


def _flow_item(r: dict) -> dict:
    return {"ref": f"flowsheet:{r['measure']}@{clock.ts(r['ts']).isoformat()}", "kind": "indicator",
            "value": _flow_value(r), "label": FLOW_LABELS.get(r["measure"], r["measure"])}


def statement(ctx: Context, pattern: str, kinds: tuple[str, ...], after: dt.datetime | None = None,
              prefer: str | None = None, this_encounter: bool = True, latest: bool = False) -> dict | None:
    """A signed provider sentence matching `pattern` from notes of these kinds (a preferred match first, then the
    earliest, or the latest), as an evidence item."""
    cands = []
    for nid, n in ctx.notes.items():
        signed = clock.ts(n.get("signed_ts"))
        if not n.get("text") or not signed or (kinds and n.get("kind") not in kinds):
            continue
        if (this_encounter and not n.get("this_encounter")) or (after and signed < after):
            continue
        for u in units(n["text"]):
            text = indicator_text(u)
            if text and re.search(pattern, text, re.I):
                score = 1 if prefer and re.search(prefer, text, re.I) else 0
                cands.append((-score, -signed.timestamp() if latest else signed.timestamp(), len(cands), nid, text))
    if not cands:
        return None
    *_, nid, text = min(cands)
    return {"ref": f"note:{nid}", "kind": "provider_statement", "quote": text}


def _provider_seen(ctx: Context, after: dt.datetime) -> dt.datetime | None:
    """When a provider first evaluated the patient after a time: a bedside or visit recording, or a signed note."""
    times = [clock.ts(t.get("ts_start")) for t in ctx.transcripts.values()]
    times += [clock.ts(n.get("signed_ts")) for n in ctx.notes.values() if n.get("this_encounter") and n.get("kind")
              not in ("nursing", "dietitian")]
    times = [t for t in times if t and t >= after]
    return min(times) if times else None


def _blood_loss(ctx: Context) -> list[dict]:
    hgb = sorted((r for r in ctx.labs if r.get("test") == "hgb" and r.get("value") is not None),
                 key=lambda r: clock.ts(r["ts"]))
    if not hgb:
        return []
    low = min(hgb, key=lambda r: float(r["value"]))
    low_t = clock.ts(low["ts"])
    out = [_lab_item(hgb[0]), _lab_item(low)]
    # The bleeding as the surgeon or delivering provider described it, with the measured blood loss.
    bleed = statement(ctx, r"hemorrhage|blood loss|bleeding", ("op", "delivery", "procedure"),
                      prefer=r"hemorrhage.*\d|\d.*hemorrhage")
    qbl = [r for r in ctx.flows if r.get("measure") == "qbl_ml" and r.get("value") is not None]
    if bleed:
        out.append(bleed)
    if qbl and not (bleed and re.search(r"\d", bleed["quote"]) and re.search(r"blood loss", bleed["quote"], re.I)):
        out.append(_flow_item(max(qbl, key=lambda r: float(r["value"]))))
    # Heart rates around the low result: those charted with the position or symptoms, and the one the provider had at
    # the bedside.
    seen = _provider_seen(ctx, low_t)
    end = seen or low_t + dt.timedelta(hours=4)
    hr = [r for r in ctx.flows if r.get("measure") == "hr" and r.get("value") is not None and
          low_t - dt.timedelta(hours=1) <= clock.ts(r["ts"]) <= end]
    marked = [r for r in hr if clean(r.get("text"))]
    pick = marked[:3]
    if hr:
        last = max(hr, key=lambda r: clock.ts(r["ts"])) if seen else max(hr, key=lambda r: float(r["value"]))
        if last not in pick:
            pick.append(last)
    out += [_flow_item(r) for r in pick]
    # The provider's own reading of the result.
    said = statement(ctx, r"hemoglobin|\bhgb\b|blood count", ("progress", "hp", "consult", "discharge"), after=low_t,
                     prefer=r"hemorrhage|bleed|blood loss|tachycardi|lightheaded|dizz|symptom")
    if said:
        out.append(said)
    return out


def _kidney(ctx: Context) -> list[dict]:
    since = ctx.service_date - dt.timedelta(days=730)
    rows = {}
    for r in [*ctx.patient_labs, *ctx.labs]:
        t = clock.ts(r.get("ts"))
        if r.get("test") in ("egfr", "uacr") and r.get("value") is not None and t and since <= t.date() <= \
                ctx.service_date:
            rows[(r["test"], t)] = r
    from ccc.actions.queries import STAGE_WINDOW_DAYS, _stage
    egfr = [r for (test, _), r in sorted(rows.items(), key=lambda x: x[0][1]) if test == "egfr"]
    uacr = [r for (test, _), r in sorted(rows.items(), key=lambda x: x[0][1]) if test == "uacr"]
    # The year's results, which the stages rest on (each stage they reach shown), after the latest earlier one.
    start = ctx.service_date - dt.timedelta(days=STAGE_WINDOW_DAYS)
    recent = [r for r in egfr if clock.ts(r["ts"]).date() >= start]
    older = [r for r in egfr if clock.ts(r["ts"]).date() < start]
    shown = recent if len(recent) <= 3 else [recent[0], recent[len(recent) // 2], recent[-1]]
    for r in recent:
        if _stage(float(r["value"]))[0] not in {_stage(float(x["value"]))[0] for x in shown}:
            shown.append(r)
    shown = older[-1:] + sorted(shown, key=lambda r: clock.ts(r["ts"]))
    out = [_lab_item(r) for r in shown]
    if uacr:
        out.append(_lab_item(uacr[-1]))
    said = statement(ctx, r"chronic kidney disease|\bCKD\b", ("consult", "progress", "clinic", "hp", "discharge"),
                     prefer=r"stage\s*\d|\bG\d", this_encounter=False, latest=True)
    if said:
        out.append(said)
    return out


def decisive(option_set: str, findings: list[dict], ctx: Context) -> list[dict]:
    """The record's evidence that decides a query beyond what the findings cite, so a provider sees the facts both
    ways, each at its own time: for a hemoglobin drop the bleeding and the measured blood loss, the heart rates
    charted lying and sitting and the one the provider had at the bedside, and the provider's reading of the result;
    for kidney disease every eGFR over two years, the urine albumin and the latest statement about the kidneys.
    Chart-level encounters only (the population describes its evidence)."""
    if not (ctx.labs or ctx.flows or ctx.notes):
        return []
    if option_set == "blood_loss_anemia":
        return _blood_loss(ctx)
    if option_set == "ckd_stage":
        return _kidney(ctx)
    return []


def note_span(ctx: Context, note_id: str | None, quote: str, start: Any = None, end: Any = None) -> dict | None:
    """{start, end} of a quote in its note, checked against the note's text: the finding's offsets when the text there
    is the quote, else where the quote is found, else None (the quote is cited from the note without a span). With no
    note text at hand the finding's offsets stand."""
    text = note_text(ctx, note_id)
    if not text:
        return {"start": start, "end": end} if isinstance(start, int) and isinstance(end, int) else None
    if isinstance(start, int) and isinstance(end, int) and _fold(text[start:end]) == _fold(quote):
        return {"start": start, "end": end}
    m = re.search(r"\s+".join(re.escape(w) for w in quote.split()), text)
    return {"start": m.start(), "end": m.end()} if m else None


def chart_quotes(findings: list[dict], ctx: Context) -> list[dict]:
    """Signed provider statements behind the findings, for an appeal packet: quote, note, author, signed time."""
    out, seen = [], set()
    for f in findings:
        for e in f.get("evidence") or []:
            ref = parse_ref(e.get("ref"))
            if not ref["table"] and e.get("kind") in ("note", "provider_statement") and e.get("label"):
                quote = clean(e["label"])
                if quote not in seen:
                    seen.add(quote)
                    out.append({"quote": quote, "note_id": None, "note": "Provider documentation",
                                "source": "Provider documentation (Simulated)", "ts": ctx.discharge, "span": None,
                                "ref": None})
                continue
            if ref["table"] != "note" or not (e.get("kind") or "").startswith("provider_statement"):
                continue
            quote = clean(e.get("quote"))
            if not quote or quote in seen:
                continue
            seen.add(quote)
            label, src, when = note_source(ctx, ref["name"])
            span = note_span(ctx, ref["name"], quote, e.get("start"), e.get("end"))
            out.append({"quote": quote, "note_id": ref["name"], "note": label, "source": src, "ts": when,
                        "span": span, "span_id": f"{ref['name']}:{span['start']}-{span['end']}" if span else None,
                        "ref": e.get("ref")})
    out.sort(key=lambda q: q["ts"] or dt.datetime.min)
    return out


def timed_data(findings: list[dict], ctx: Context, extra_tests: tuple[str, ...] = ()) -> list[dict]:
    """Structured data with times behind the findings (labs, vitals, medications), for an appeal packet."""
    out, seen = [], set()
    for f in findings:
        for e in f.get("evidence") or []:
            ref = parse_ref(e.get("ref"))
            if ref["table"] not in ("lab", "flowsheet", "mar") or e.get("ref") in seen:
                continue
            seen.add(e.get("ref"))
            labels = LAB_LABELS if ref["table"] == "lab" else FLOW_LABELS if ref["table"] == "flowsheet" else {}
            out.append({"label": clean(e.get("label")) or labels.get(ref["name"], ref["name"]),
                        "value": clean(e.get("value")), "ts": ref["ts"], "ref": e.get("ref"), "table": ref["table"]})
    for test in extra_tests:
        for r in _lab_rows(ctx, test)[:1]:
            ref = f"lab:{test}@{clock.ts(r['ts']).isoformat()}"
            if ref not in seen:
                seen.add(ref)
                out.append({"label": LAB_LABELS.get(test, test), "value": _lab_value(r), "ts": clock.ts(r["ts"]),
                            "ref": ref, "table": "lab"})
    out.sort(key=lambda d: d["ts"] or dt.datetime.min)
    return out
