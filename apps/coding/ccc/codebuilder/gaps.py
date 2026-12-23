"""Gaps between indicators and documentation: what a compliant query should ask about.

A met signal whose condition no provider documents becomes a query candidate (missing_documentation), never a code.
A culture that names an organism the provider never named becomes a query for the organism. A codable fact the visit's
recording states and its signed notes leave out or record differently (tobacco use, a dementia diagnosis) becomes a
query too (ccc.codebuilder.recording). Thresholds that are too weak to justify asking (sodium 134, a BMI in the obesity
class 1 range with no effect on care) stay indicators.
"""
from __future__ import annotations

import re

from . import lexicon as lx
from . import recording

QUERY_CONCEPTS = {
    "aki": "acute kidney injury", "encephalopathy": "acute change in mental status", "sepsis": "sepsis",
    "respiratory_failure": "respiratory status", "malnutrition": "nutritional status", "anemia": "hemoglobin after blood loss",
    "hyponatremia": "sodium level", "heart_failure": "leg swelling and breathlessness", "pressure_injury": "skin injury",
    "ckd": "kidney function", "pph": "blood loss after birth", "preeclampsia": "blood pressure in pregnancy",
    "arrest_dilation": "labor progress", "chorioamnionitis": "intrapartum fever", "gdm": "glucose in pregnancy",
    "laceration": "perineal laceration", "obesity": "weight",
}
SKIP_RULES = {"SIG-LACTATE", "SIG-SIRS", "SIG-SEVERE-HTN-TREATMENT", "SIG-HELLP", "SIG-BMI"}


RELATED = {"heart_failure": {"edema", "dyspnea", "orthopnea"}, "ckd": set(), "anemia": set()}


def _documented(concept: str, spans: list[dict], csn: str) -> tuple[bool, bool, list[dict]]:
    """(documented present, documented absent, conflicting statements) by a provider for this encounter. For heart
    failure, a provider note that denies the swelling or breathlessness the indicators show is a conflict too."""
    pres, absent, conflict = False, False, []
    related = RELATED.get(concept, set())
    for s in spans:
        if s.get("indicator"):
            continue
        if s.get("concept") in related and (s.get("assertion") or "present") == "absent" and \
                (s.get("provider_documentation") or s.get("pending_signature")) and (not s.get("csn") or s["csn"] == csn):
            conflict.append(s)
            continue
        if s.get("concept") != concept:
            continue
        if s.get("csn") and s["csn"] != csn:
            continue
        if not (s.get("provider_documentation") or s.get("pending_signature")):
            continue
        a = s.get("assertion") or "present"
        if a in ("present", "possible"):
            pres = True
        elif a == "absent":
            absent = True
            conflict.append(s)
    return pres, absent, conflict


def query_gaps(ev: dict, spans: list[dict], signals: list[dict], dx: list[dict]) -> list[dict]:
    out = []
    csn = ev["csn"]
    seen = set()
    for sig in signals:
        if not sig.get("met") or sig["rule_id"] in SKIP_RULES:
            continue
        concept = sig.get("concept")
        if concept not in QUERY_CONCEPTS or concept in seen:
            continue
        if sig["rule_id"] == "SIG-HYPONATREMIA" and not (sig.get("criteria") or {}).get("query"):
            continue
        if sig["rule_id"] in ("SIG-SOFA", "SIG-SEPSIS3") and any(c.get("concept") == "sepsis" for c in dx):
            continue
        documented, ruled_out, conflict = _documented(concept, spans, csn)
        if documented and not conflict:
            continue
        if concept == "sepsis" and ruled_out:
            continue
        indicators = list(sig.get("indicators") or [])
        others = [s for s in spans if (s.get("concept") == concept or s.get("concept") in RELATED.get(concept, set()))
                  and s.get("indicator") and (s.get("assertion") or "present") == "present"]
        for s in others[:6]:
            ref = (f"transcript:{s['transcript_id']}#turn:{s['turn']}" if s.get("transcript_id") else
                   f"note:{s['note_id']}")
            indicators.append({"ref": ref, "value": s["text"], "span_id": s["span_id"]})
        kind = "conflict" if conflict else "missing"
        if kind == "missing" and ruled_out and not others:
            continue
        seen.add(concept)
        out.append({"condition": QUERY_CONCEPTS[concept], "concept": concept, "rule_id": sig["rule_id"],
                    "signal_id": sig["signal_id"], "ts": sig.get("ts"), "indicators": indicators, "kind": kind,
                    "conflicting": [{"note_id": s["note_id"], "start": s["start"], "end": s["end"], "text": s["text"],
                                     "span_id": s["span_id"]} for s in conflict]})
    out += organism_gaps(ev, spans, dx)
    out += recording.recording_gaps(ev, spans)
    return out


def organism_gaps(ev: dict, spans: list[dict], dx: list[dict]) -> list[dict]:
    """A culture names an organism; the coded infection says 'unspecified organism' and no provider names it."""
    cultures = [r for r in ev["lab"] if (r.get("test") or "").endswith("_culture") and r.get("text")]
    grown = [(r, lx.organism_in(r["text"])) for r in cultures]
    grown = [(r, o) for r, o in grown if o]
    if not grown:
        return []
    unspecified = [c for c in dx if c.get("concept") in ("sepsis", "pneumonia") and
                   re.search(r"unspecified organism", c.get("label") or "", re.I)]
    if not unspecified:
        return []
    named = any(s.get("organism") for s in spans if s.get("provider_documentation") and s.get("concept") in
                ("sepsis", "pneumonia"))
    if named:
        return []
    ind = []
    for r in cultures:
        ind.append({"ref": f"lab:{r['test']}@{r['ts']:%Y-%m-%dT%H:%M:%S}", "value": r["text"]})
    reviewed = []
    for n in ev["notes"]:
        if not n.get("provider_documentation"):
            continue
        for m in re.finditer(r"[^.\n]*\b(?:sputum|blood|urine) culture (?:was )?reviewed[^.\n]*", n["text"], re.I):
            reviewed.append({"ref": f"note:{n['note_id']}", "value": m.group(0).strip(), "note_id": n["note_id"],
                             "start": m.start(), "end": m.end()})
    concepts = sorted({c["concept"] for c in unspecified})
    cond = "organism of the " + " and ".join("pneumonia" if c == "pneumonia" else "sepsis" for c in
                                             sorted(concepts, key=lambda c: 0 if c == "pneumonia" else 1))
    return [{"condition": cond, "concept": "organism", "rule_id": "GL-PROVIDER-DOCUMENTATION", "signal_id": None,
             "ts": max(r["ts"] for r, _ in grown), "indicators": ind + reviewed, "kind": "organism",
             "organism": grown[-1][1], "codes": [c["code"] for c in unspecified], "conflicting": []}]
