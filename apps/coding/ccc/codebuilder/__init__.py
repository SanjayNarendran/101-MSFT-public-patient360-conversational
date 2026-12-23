"""Code builder: from provider-documented facts to ICD-10-CM/PCS codes valid for the date, plus professional codes.

    from ccc import codebuilder
    out = codebuilder.build_codes(encounter, spans=None, signals=None, evidence=None)
        -> {"dx": [{code, poa, line, span_ids, label, path}], "px": [{code, span_ids, px_date}],
            "queries": [{condition, indicators}], "facts": {...}, "dropped": [...]}

Facts come from path A spans (ccc.reader, E3) when they're given (with_rules=True adds the deterministic note rules'
spans beside them), otherwise from the note rules alone (facts.spans_b); every code says which path supplied it ("A",
"B", or both). Conditions the lexicon doesn't name are looked up in the Alphabetic Index (indexer.py) from
either path, provider-authored and present only. `evidence` is a bundle from
ccc.evidence.load or SPEC 3.4-shaped rows; give it whenever you can, since outcome of delivery, weeks of gestation,
the newborn's birth code, immunizations and procedures come from structured rows.

Modules: text (sentences and assertion cues), lexicon (concepts), facts (spans), icd (ICD-10-CM/PCS), profee
(E/M levels, maternity CPT 2026 and 2027), gaps (query candidates).
"""
from __future__ import annotations

from . import gaps, icd, profee
from .facts import map_spans, path_a_status, spans_a, spans_b
from .icd import Ctx, build, ctx_from_evidence

__all__ = ["Ctx", "build", "build_codes", "ctx_from_evidence", "gaps", "icd", "map_spans", "path_a_status", "profee",
           "spans_a", "spans_b"]


def build_codes(encounter: dict, spans: list[dict] | None = None, signals: list[dict] | None = None,
                evidence: dict | None = None, *, include_pending: bool = True, with_rules: bool = False,
                con=None) -> dict:
    """Codes for one encounter. encounter: {csn, setting, admit_ts, discharge_ts, age, sex, delivery_ts, ...}."""
    from ccc import evidence as ev_mod  # noqa: PLC0415

    if evidence and "times" in evidence:
        ev = evidence
    else:
        rows = dict(evidence or {})
        rows["encounter"] = {**(rows.get("encounter") or {}), **encounter}
        if encounter.get("delivery_ts") and not rows.get("ob_delivery"):
            newborn = (encounter.get("setting") or (rows["encounter"].get("setting"))) == "newborn"
            rows["ob_delivery"] = {"csn": None if newborn else encounter["csn"],
                                   "baby_csn": encounter["csn"] if newborn else None,
                                   "delivery_ts": encounter["delivery_ts"],
                                   "plurality": encounter.get("plurality") or 1, "outcome": "live_birth",
                                   "method": encounter.get("method"), "ga_weeks": encounter.get("ga_weeks")}
        ev = ev_mod.from_rows(rows)
    if spans:
        # Path A's spans, and (with_rules) the note rules' spans beside them: each code then says which path read it.
        sp = map_spans(spans, ev) + (spans_b(ev) if with_rules else [])
        paths_used = "A+B" if with_rules else "A"
    else:
        sp = spans_b(ev)
        paths_used = "B"
    if signals is None:
        from ccc import signals as sig_mod  # noqa: PLC0415

        signals = sig_mod.evaluate(ev)
    ctx = ctx_from_evidence(ev, con=con)
    out = build(ev, sp, ctx, signals, include_pending=include_pending)
    dx = [{"code": c["code"], "poa": c.get("poa"), "line": c["line"], "span_ids": c.get("span_ids") or [],
           "label": c.get("label"), "path": "+".join(c.get("paths") or [paths_used]), "concept": c.get("concept"),
           "rule_id": c.get("rule_id"), "pending": c.get("pending", False), "poa_basis": c.get("poa_basis")}
          for c in out["dx"]]
    px = [{"code": p["code"], "span_ids": p.get("span_ids") or [], "px_date": p.get("px_date"), "label": p.get("label")}
          for p in out["px"]]
    queries = gaps.query_gaps(ev, sp, signals, out["dx"])
    return {"dx": dx, "px": px, "queries": [{"condition": q["condition"], "indicators": q["indicators"],
                                             "kind": q["kind"], "rule_id": q["rule_id"]} for q in queries],
            "facts": out["facts"], "dropped": out["dropped"], "path": paths_used}
