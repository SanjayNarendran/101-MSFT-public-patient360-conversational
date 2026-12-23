"""Checks on the model's answer: every span's text must be in the document word for word, nothing may look like a
code, and enum fields must hold allowed values. Returns the kept spans and the rejections with their reasons."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .documents import Doc, Encounter
from .schema import ACUITIES, ASSERTIONS, EPISODES, KINDS, LATERALITIES, ONSETS, SECTIONS, SEVERITIES

_QUOTES = "\"'“”‘’`"
_TURN_PREFIX = re.compile(r"^\s*\[\d+\]\s*(?:physician|nurse|patient|family|other|advanced_practice|dietitian)?\s*:\s*",
                          re.I)
_TOKEN = re.compile(r"[A-Za-z0-9.]+")


def looks_like_code(s: str | None, *, numbers: bool = False) -> bool:
    """True when the words hold something shaped like an ICD-10-CM, ICD-10-PCS or (with numbers=True) CPT code."""
    for tok in _TOKEN.findall(s or ""):
        t = tok.strip(".")
        if not t or t != t.upper():
            continue
        if re.fullmatch(r"[A-TV-Z][0-9][0-9A-Z]\.[0-9A-Z]{1,4}", t):          # E11.65, O14.14, Z3A.39
            return True
        if re.fullmatch(r"[A-TV-Z][0-9]{2}[0-9A-Z]{1,4}", t):                # N179, A419, O1414
            return True
        if re.fullmatch(r"[0-9A-HJ-NP-Z]{7}", t) and re.search(r"[0-9]", t) and re.search(r"[A-Z]", t):
            return True                                                      # 0W8NXZZ, 30233N1
        if numbers and re.fullmatch(r"[0-9]{4}[0-9FTU]", t):                # 59510, 0503F
            return True
    return False


def _ws_pattern(needle: str) -> str:
    return r"\s+".join(re.escape(t) for t in needle.split())


def locate(needle: str, hay: str, used: set[tuple[int, int]] | frozenset = frozenset()) -> tuple[int, int] | None:
    """Offsets of `needle` in `hay`: exact characters, whitespace runs matching whitespace runs. The first occurrence
    that overlaps nothing in `used` wins, then the first not used exactly, then the first."""
    candidates = []
    for n in dict.fromkeys([needle.strip(), needle.strip().strip(_QUOTES).strip()]):
        if not n:
            continue
        start = 0
        while (i := hay.find(n, start)) >= 0:
            candidates.append((i, i + len(n)))
            start = i + 1
        if not candidates and n.split():
            candidates = [(m.start(), m.end()) for m in re.finditer(_ws_pattern(n), hay)]
        if candidates:
            break
    if not candidates:
        return None
    free = [c for c in candidates if not any(c[0] < u[1] and u[0] < c[1] for u in used)]
    return next(iter(free), None) or next((c for c in candidates if c not in used), candidates[0])


def contains(words: str | None, hay: str) -> bool:
    """Loose containment for the model's supporting words (qualifiers, site, organism, causes, date text): case and
    whitespace ignored."""
    w = (words or "").strip().strip(_QUOTES).strip()
    if not w:
        return False
    return re.search(_ws_pattern(w.lower()), hay.lower()) is not None


def _enum(v: Any, allowed: tuple[str, ...]) -> tuple[str | None, bool]:
    """(value or None, whether a value was cleared)."""
    if v in (None, "", "none", "null"):
        return None, False
    v = str(v).strip().lower()
    return (v, False) if v in allowed else (None, True)


def _int(v: Any, lo: int, hi: int) -> int | None:
    try:
        i = int(v)
    except (TypeError, ValueError):
        return None
    return i if lo <= i <= hi else None


def _date(v: Any) -> str | None:
    try:
        return dt.date.fromisoformat(str(v)[:10]).isoformat() if v else None
    except ValueError:
        return None


def turn_text(doc: Doc, turn: int) -> str | None:
    t = next((x for x in doc.turns if x["turn"] == turn), None)
    return t["text"] if t else None


def check_answer(answer: Any, doc: Doc, enc: Encounter, *, path: str = "llm") -> tuple[list[dict], list[dict], int]:
    """Turn one document's answer into spans. Returns (spans, rejected, cleared_values)."""
    items = answer.get("spans") if isinstance(answer, dict) else None
    if not isinstance(items, list):
        return [], [{"text": None, "reason": "empty", "detail": "The answer had no list of spans."}], 0
    used: set[tuple[Any, ...]] = set()
    spans: list[dict] = []
    rejected: list[dict] = []
    cleared = 0
    for raw in items:
        if not isinstance(raw, dict):
            rejected.append({"text": None, "reason": "empty"})
            continue
        text = _TURN_PREFIX.sub("", str(raw.get("text") or "")) if doc.kind == "transcript" else str(raw.get("text") or "")
        concept = " ".join(str(raw.get("concept") or "").split())
        if not text.strip() or not concept:
            rejected.append({"text": text or None, "reason": "empty"})
            continue
        model_words = [concept, raw.get("site"), raw.get("organism"), *(raw.get("qualifiers") or []),
                       *(raw.get("due_to") or [])]
        if any(looks_like_code(w if isinstance(w, str) else None) for w in model_words) or \
                any(looks_like_code(w, numbers=True) for w in [concept, *(raw.get("index_terms") or [])]
                    if isinstance(w, str)):
            rejected.append({"text": text, "reason": "code_in_output", "concept": concept})
            continue
        # where the words are
        turn = None
        if doc.kind == "transcript":
            want = _int(raw.get("turn"), 1, 100000)
            order = ([want] if want is not None else []) + [t["turn"] for t in doc.turns if t["turn"] != want]
            hit = None
            for tn in order:
                pos = locate(text, turn_text(doc, tn) or "", frozenset(k[1:] for k in used if k[0] == tn))
                if pos is not None:
                    hit = (tn, pos)
                    break
            if hit is None:
                rejected.append({"text": text, "reason": "not_verbatim" if want is None or turn_text(doc, want) is None
                                 else "wrong_turn", "turn": want, "concept": concept})
                continue
            turn, (start, end) = hit
            hay = turn_text(doc, turn) or ""
            used.add((turn, start, end))
        else:
            pos = locate(text, doc.text, frozenset(k[1:] for k in used if k[0] is None))
            if pos is None:
                rejected.append({"text": text, "reason": "not_verbatim", "concept": concept})
                continue
            start, end = pos
            hay = doc.text
            used.add((None, start, end))
        source_text = hay[start:end]
        whole = doc.body() if doc.kind == "transcript" else doc.text
        span: dict[str, Any] = {"concept": concept.lower()}
        for key, allowed in (("kind", KINDS), ("assertion", ASSERTIONS), ("acuity", ACUITIES),
                             ("severity", SEVERITIES), ("laterality", LATERALITIES), ("section", SECTIONS)):
            span[key], was = _enum(raw.get(key), allowed)
            cleared += was
        span["kind"] = span["kind"] or "condition"
        span["assertion"] = span["assertion"] or "present"
        episode, was1 = _enum(raw.get("episode"), EPISODES)
        onset, was2 = _enum(raw.get("onset"), ONSETS)
        cleared += was1 + was2
        date_text = raw.get("date_text") if isinstance(raw.get("date_text"), str) and contains(raw.get("date_text"), whole) else None
        cleared += bool(raw.get("date_text")) and date_text is None
        kept_words = {}
        for key in ("site", "organism"):
            v = raw.get(key)
            kept_words[key] = " ".join(v.split()) if isinstance(v, str) and contains(v, whole) else None
            cleared += bool(v) and kept_words[key] is None
        quals = [" ".join(q.split()) for q in raw.get("qualifiers") or [] if isinstance(q, str) and contains(q, whole)]
        cleared += len([q for q in raw.get("qualifiers") or [] if q]) - len(quals)
        causes = []
        for c in raw.get("due_to") or []:
            if isinstance(c, str) and contains(c, whole):
                causes.append({"concept": " ".join(c.split()).lower(), "text": " ".join(c.split()), "span_id": None})
            elif c:
                cleared += 1
        weeks, days = _int(raw.get("ga_weeks"), 4, 45), _int(raw.get("ga_days"), 0, 6)
        if weeks is not None and not re.search(rf"\b{weeks}\b", whole):
            weeks, days = None, None
            cleared += 1
        fetus = str(raw.get("fetus")).strip().upper() if raw.get("fetus") not in (None, "", "none", "null") else None
        if fetus is not None and not re.fullmatch(r"[A-F1-6]", fetus):
            fetus = None
            cleared += 1
        speaker = None
        if doc.kind == "transcript":
            speaker = next((t.get("role") for t in doc.turns if t["turn"] == turn), None)
        span_id = f"{doc.transcript_id}#{turn}:{start}-{end}" if doc.kind == "transcript" else f"{doc.note_id}:{start}-{end}"
        turn_ts = next((t.get("ts") for t in doc.turns if t["turn"] == turn), None) if turn is not None else None
        spans.append({
            "span_id": span_id, "doc_id": doc.doc_id, "source": doc.kind, "note_id": doc.note_id,
            "transcript_id": doc.transcript_id, "turn": turn, "start": start, "end": end, "text": source_text,
            "concept": span["concept"], "kind": span["kind"], "assertion": span["assertion"],
            "timing": {"episode": episode, "onset": onset or "unknown", "date": _date(raw.get("date")),
                       "date_text": date_text, "documented_ts": turn_ts or doc.service_from or doc.ts_start},
            "acuity": span["acuity"], "severity": span["severity"], "laterality": span["laterality"],
            "site": kept_words["site"], "organism": kept_words["organism"], "due_to": causes, "qualifiers": quals,
            "index_terms": [" ".join(str(t).split()) for t in raw.get("index_terms") or [] if str(t).strip()][:8],
            "speaker_role": speaker if doc.kind == "transcript" else doc.author_role,
            "author_role": doc.author_role if doc.kind == "note" else None,
            "provider_documentation": doc.provider_documentation,
            "pregnancy": {"fetus": fetus,
                          "gestational_age": {"weeks": weeks, "days": days or 0} if weeks is not None else None},
            "section": span["section"], "path": path,
        })
    link_causes(spans)
    return spans, rejected, int(cleared)


def link_causes(spans: list[dict]) -> None:
    """Point each cause at a span of the same document that names it, when there is one."""
    by_doc: dict[str, list[dict]] = {}
    for s in spans:
        by_doc.setdefault(s["doc_id"], []).append(s)
    for s in spans:
        for c in s["due_to"]:
            if c.get("span_id"):
                continue
            want = c["concept"]
            hit = next((o for o in by_doc[s["doc_id"]] if o is not s and (o["concept"] == want or want in o["concept"]
                        or o["text"].lower() == want)), None)
            c["span_id"] = hit["span_id"] if hit else None
