"""Code assignment for the rules-only and hybrid methods.

When E1's engines are importable the lab calls them: `ccc.signals.evaluate(evidence)` for path B and
`ccc.codebuilder.build_codes(encounter, spans, signals, evidence)`, with spans=None for rules only (E1's own
deterministic note rules) and path A's spans for the hybrid. Otherwise it scores its own simple builder and says so in
every result (`builder`). The simple builder walks the official ICD-10-CM Alphabetic Index (ccc.refdata.index_lookup)
with each span's index terms, keeps codes valid on the discharge date, takes the principal diagnosis from the
discharge summary's or the first provider note's assessment, and raises queries where indicators or non-provider
words have no provider statement behind them.
"""
from __future__ import annotations

import importlib
import logging
from typing import Any

from ccc import refdata
from ccc.reader.documents import Encounter

from . import thresholds
from .families import family_of, family_of_text, is_pcs

log = logging.getLogger("ccc.evaluate.builder")

LAB_BUILDER = "lab baseline builder (ccc.evaluate.builder)"
E1_BUILDER = "ccc.codebuilder.build_codes (E1)"


def e1_status() -> dict:
    """Whether E1's code builder and signals can be called, and why not."""
    out = {"codebuilder": False, "signals": False, "detail": []}
    try:
        cb = importlib.import_module("ccc.codebuilder")
        out["codebuilder"] = callable(getattr(cb, "build_codes", None))
        if not out["codebuilder"]:
            out["detail"].append("ccc.codebuilder has no build_codes yet")
    except Exception as e:  # noqa: BLE001
        out["detail"].append(f"ccc.codebuilder didn't import ({type(e).__name__}: {e})")
    try:
        sg = importlib.import_module("ccc.signals")
        out["signals"] = callable(getattr(sg, "evaluate", None))
        if not out["signals"]:
            out["detail"].append("ccc.signals has no evaluate yet")
    except Exception as e:  # noqa: BLE001
        out["detail"].append(f"ccc.signals didn't import ({type(e).__name__}: {e})")
    return out


def signals_for(enc: Encounter, status: dict) -> tuple[list[dict], str]:
    """Path B indicators: E1's signals when available, else the lab's threshold indicators."""
    if status.get("signals"):
        try:
            sg = importlib.import_module("ccc.signals")
            return list(sg.evaluate(enc.evidence_dict()) or []), "ccc.signals.evaluate (E1)"
        except Exception as e:  # noqa: BLE001
            log.warning("ccc.signals.evaluate failed for %s: %s", enc.csn, e)
    sigs = []
    for hit in thresholds.fire(enc):
        sigs.append({"signal_id": f"{enc.csn}:{hit['rule_id']}", "rule_id": hit["rule_id"], "version": "lab",
                     "ts": hit.get("first_ts"), "label": hit["label"], "detail": hit.get("detail"),
                     "indicators": hit["indicators"], "family": hit["family"]})
    return sigs, "lab threshold indicators (ccc.evaluate.thresholds)"


def _norm_dx(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for i, x in enumerate(items or [], start=1):
        code = str(x.get("code") or "").replace(".", "").upper()
        if not code or code in seen:
            continue
        seen.add(code)
        out.append({"code": code, "poa": x.get("poa"), "line": x.get("line") or i,
                    "span_ids": list(x.get("span_ids") or []), "path": x.get("path"), "label": x.get("label"),
                    "concept": x.get("concept"), "rule_id": x.get("rule_id"), "pending": bool(x.get("pending"))})
    return out


def run_e1(enc: Encounter, spans: list[dict] | None, signals: list[dict]) -> dict:
    cb = importlib.import_module("ccc.codebuilder")
    res = cb.build_codes(enc.encounter_dict(), spans, signals=signals, evidence=enc.evidence_dict()) or {}
    dx = sorted(_norm_dx(res.get("dx") or []), key=lambda x: x["line"])
    px = [{"code": str(p.get("code") or "").replace(".", "").upper(), "span_ids": list(p.get("span_ids") or [])}
          for p in res.get("px") or [] if p.get("code")]
    queries = [{"condition": q.get("condition") or q.get("title") or "", "family": family_of_text(
        q.get("condition") or q.get("title") or ""), "indicators": q.get("indicators") or []}
        for q in res.get("queries") or []]
    return {"dx": dx, "px": px, "queries": queries, "builder": E1_BUILDER}


# --- the lab's simple builder -------------------------------------------------------------------------------------------
def _walk(terms: list[str], on_date: str) -> dict | None:
    """The index entry for the longest prefix of the terms that the index has, with a code."""
    terms = [t for t in terms if t and t.strip()]
    for k in range(len(terms), 0, -1):
        try:
            hit = refdata.index_lookup(terms[:k], on_date)
        except Exception:  # noqa: BLE001
            hit = None
        if hit and hit.get("code"):
            return {**hit, "used_terms": terms[:k]}
    return None


def _code_for(span: dict, on_date: str) -> tuple[str | None, str]:
    terms = list(span.get("index_terms") or [])
    if not terms:
        return None, "no index terms"
    hit = _walk(terms, on_date)
    if not hit:
        return None, "not in the index"
    code = hit["code"]
    chk = refdata.check("icd10cm", code, on_date)
    if chk["valid"]:
        return code, "index"
    kids = chk.get("children") or []
    unspecified = [k for k in kids if "unspecified" in (k.get("label") or "").lower()]
    if len(unspecified) == 1:
        return unspecified[0]["code"], "index, unspecified child"
    return None, chk["reason"]


def _principal_key(span: dict, enc: Encounter) -> tuple:
    doc = enc.doc(span["doc_id"])
    kind = (doc.note_kind if doc else "") or ""
    rank_doc = {"discharge": 0, "delivery": 1, "op": 2, "hp": 3, "ed": 4, "progress": 5, "clinic": 3, "consult": 4}
    rank_sec = {"diagnoses": 0, "assessment_plan": 1, "chief_complaint": 2, "hpi": 3}
    return (rank_doc.get(kind, 6), rank_sec.get(span.get("section") or "", 5), span["start"])


def lab_build(enc: Encounter, spans: list[dict], signals: list[dict]) -> dict:
    date = enc.discharge_date or (enc.admit_ts or "")[:10]
    inpatient = enc.setting in ("inpatient", "obstetric_inpatient", "newborn")
    provider = [s for s in spans if s.get("provider_documentation") and s.get("kind") != "procedure"]
    candidates = [s for s in provider if s["assertion"] == "present" or (s["assertion"] == "possible" and inpatient)]
    if not inpatient:
        # outpatient rule: code the confirmed conditions, and symptoms only when nothing confirmed explains them
        candidates = [s for s in candidates if s["assertion"] == "present"]
    built: dict[str, dict] = {}
    for s in sorted(candidates, key=lambda s: _principal_key(s, enc)):
        code, how = _code_for(s, date)
        if not code:
            continue
        b = built.setdefault(code, {"code": code, "span_ids": [], "how": how, "first": s,
                                    "poa": "N" if (s.get("timing") or {}).get("onset") == "after_admission" else "Y"})
        b["span_ids"].append(s["span_id"])
    # keep the most specific code of a category
    codes = list(built)
    for c in codes:
        if any(o != c and o.startswith(c) for o in codes):
            built.pop(c, None)
    if not inpatient:
        families_with_dx = {family_of(c) for c in built if not c.startswith("R")}
        for c in [c for c in built if c.startswith("R")]:
            if family_of_text(built[c]["first"].get("concept")) in families_with_dx:
                built.pop(c)
    dx = sorted(built.values(), key=lambda b: _principal_key(b["first"], enc))
    sepsis = next((b for b in dx if family_of(b["code"]) == "sepsis" and b["code"][0] == "A"), None)
    if sepsis and inpatient and sepsis["poa"] == "Y":
        dx.remove(sepsis)
        dx.insert(0, sepsis)
    out_dx = [{"code": b["code"], "poa": b["poa"] if inpatient else None, "line": i, "span_ids": b["span_ids"],
               "path": "A" if b["first"].get("path") == "llm" else "B", "how": b["how"]}
              for i, b in enumerate(dx, start=1)]
    # queries: indicators or non-provider words without a provider statement, and conflicting statements
    fam_present = {family_of_text(s["concept"]) or family_of(b["code"])
                   for b in dx for s in [b["first"]]} | {family_of(b["code"]) for b in dx}
    fam_absent_provider = {family_of_text(s["concept"]) for s in provider if s["assertion"] == "absent"}
    queries, asked = [], set()
    for sig in signals:
        fam = sig.get("family") or family_of_text(sig.get("label"))
        if fam and fam not in fam_present and fam not in fam_absent_provider and fam not in asked:
            asked.add(fam)
            queries.append({"condition": sig.get("label") or fam, "family": fam, "indicators": sig.get("indicators") or [],
                            "why": "indicators without a provider statement"})
    for s in spans:
        if s.get("provider_documentation") or s["assertion"] != "present" or s.get("kind") == "procedure":
            continue
        fam = family_of_text(s["concept"])
        if fam and fam not in fam_present and fam not in asked and fam not in ("symptom",):
            asked.add(fam)
            queries.append({"condition": s["concept"], "family": fam, "indicators": [{"ref": s["span_id"],
                                                                                      "value": s["text"]}],
                            "why": f"stated by a {s.get('speaker_role') or 'non-provider'}, not by a provider"})
    for fam in sorted(f for f in fam_absent_provider & fam_present if f and f not in asked):
        asked.add(fam)
        queries.append({"condition": fam.replace("_", " "), "family": fam, "indicators": [],
                        "why": "provider notes both state and deny it"})
    return {"dx": out_dx, "px": [], "queries": queries, "builder": LAB_BUILDER}


def build(enc: Encounter, spans: list[dict] | None, signals: list[dict], status: dict, *,
          fallback_spans: list[dict] | None = None) -> dict:
    """The codes a span-based method assigns. spans=None asks for rules only: E1's own note rules when available,
    else the lab builder over `fallback_spans` (the reader's deterministic extractor)."""
    if status.get("codebuilder"):
        try:
            return run_e1(enc, spans, signals)
        except Exception as e:  # noqa: BLE001 - one failing case mustn't stop the lab; it's reported
            log.warning("ccc.codebuilder.build_codes failed for %s: %s", enc.csn, e)
            res = lab_build(enc, spans if spans is not None else (fallback_spans or []), signals)
            res["builder"] = f"{LAB_BUILDER}, after E1's builder failed ({type(e).__name__}: {e})"
            return res
    return lab_build(enc, spans if spans is not None else (fallback_spans or []), signals)


def is_procedure(code: str) -> bool:
    return is_pcs(code)


def describe_status(status: dict) -> dict[str, Any]:
    return {"codebuilder": E1_BUILDER if status.get("codebuilder") else LAB_BUILDER,
            "signals": "ccc.signals.evaluate (E1)" if status.get("signals") else
            "lab threshold indicators (ccc.evaluate.thresholds)", "detail": status.get("detail") or []}
