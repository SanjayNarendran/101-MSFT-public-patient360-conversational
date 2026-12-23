"""The five methods the accuracy lab compares, each run on the same evidence (a LabCase's Encounter) at the same
moment (one run, one as-of time):

- rules_only: path B indicators plus deterministic note rules, through the code builder.
- llm_only: the model asked for the codes directly (ccc.evaluate.llm_only).
- hybrid: path A's verbatim spans through the same code builder and edits.
- final_codes: the codes on the claim today.
- threshold_only: codes assigned straight from vitals and labs (ccc.evaluate.thresholds), added to the final codes the
  way a threshold tool suggests them; it never removes a code.

Each method has two views. `coding` is what it assigns from the evidence alone: there only the final codes and
threshold coding (which adds to them) read the claim. `claim` is the claim after the method's corrections: rules only
and the hybrid correct the billed codes with their evidence (audit_claim), LLM only replaces them. No method sees the
expected findings or the truth.
"""
from __future__ import annotations

import re

from ccc.reader.schema import PROVIDER_ROLES

from . import thresholds
from .builder import build, signals_for
from .families import family_of, family_of_text, is_pcs

METHODS = [
    {"method_id": "rules_only", "label": "Rules only",
     "description": "Versioned criteria over structured data and deterministic note rules, through the code builder. "
                    "Indicators without a provider statement become queries. Its corrections are applied to the "
                    "claim only where its evidence supports them."},
    {"method_id": "llm_only", "label": "LLM only",
     "description": "The model reads the whole record and returns codes directly, with a quote and a source for each. "
                    "It may list queries instead of coding."},
    {"method_id": "hybrid", "label": "Hybrid",
     "description": "The model returns verbatim spans only (path A); the deterministic code builder turns the "
                    "provider's statements into codes for the date, and path B's indicators raise queries. Its "
                    "corrections are applied to the claim only where its evidence supports them."},
    {"method_id": "final_codes", "label": "Current final codes",
     "description": "The codes on the claim as coded today, scored the same way."},
    {"method_id": "threshold_only", "label": "Threshold-only coding",
     "description": "Codes assigned straight from vitals, labs and blood loss, the vendor-style approach, added to the "
                    "final codes as such a tool suggests them. It never removes a code."},
]
METHOD_IDS = [m["method_id"] for m in METHODS]
LABELS = {m["method_id"]: m["label"] for m in METHODS}


def _loose_in(quote: str, text: str) -> bool:
    q = " ".join((quote or "").lower().split()).strip(" .\"'")
    if len(q) < 3:
        return False
    return re.search(r"\s+".join(re.escape(t) for t in q.split()), text.lower()) is not None


def final_codes(case) -> dict:
    return {"dx": [{"code": x["code"], "poa": x.get("poa"), "line": x.get("line"), "cited_provider": None}
                   for x in case.billed.get("dx") or []],
            "px": [{"code": x["code"], "cited_provider": None} for x in case.billed.get("px") or []],
            "queries": [], "builder": "the claim"}


def threshold_only(case) -> dict:
    base = final_codes(case)
    have = {x["code"] for x in base["dx"]}
    fired = thresholds.fire(case.encounter)
    added = []
    for hit in fired:
        for code in hit["codes"]:
            if code in have:
                continue
            have.add(code)
            added.append({"code": code, "poa": thresholds.poa_for(case.encounter, hit.get("first_ts"))
                          if case.inpatient else None, "line": len(base["dx"]) + len(added) + 1,
                          "cited_provider": False, "rule_id": hit["rule_id"], "evidence": hit["indicators"],
                          "detail": hit.get("detail")})
    return {"dx": base["dx"] + added, "px": base["px"], "queries": [], "builder": "ccc.evaluate.thresholds",
            "fired": fired}


def llm_only(case, rec: dict | None) -> dict:
    from .llm_only import clean  # noqa: PLC0415

    if not rec or rec.get("answer") is None:
        return {"dx": [], "px": [], "queries": [], "builder": "the model", "available": False,
                "error": (rec or {}).get("error") or "no answer"}
    ans = clean(rec["answer"])
    provider_text = "\n".join(d.text for d in case.encounter.documents if d.provider_documentation)
    dx, px = [], []
    for i, x in enumerate(ans["diagnoses"], start=1):
        target = px if is_pcs(x["code"]) else dx
        target.append({"code": x["code"], "poa": x.get("poa") if case.inpatient else None, "line": i,
                       "source": x["source"], "quote": x["quote"],
                       "cited_provider": x["source"] == "provider_note" and _loose_in(x["quote"], provider_text)})
    for x in ans["procedures"]:
        px.append({"code": x["code"], "source": x["source"], "quote": x["quote"],
                   "cited_provider": x["source"] == "provider_note" and _loose_in(x["quote"], provider_text)})
    queries = [{"condition": q["condition"], "why": q["reason"]} for q in ans["queries"]]
    return {"dx": dx, "px": px, "queries": queries, "builder": "the model", "cached": rec.get("cached"),
            "tokens": rec.get("tokens"), "model": rec.get("model")}


def span_method(case, spans: list[dict] | None, status: dict, *, fallback_spans: list[dict] | None,
                signals: list[dict]) -> dict:
    res = build(case.encounter, spans, signals, status, fallback_spans=fallback_spans)
    pool = {s["span_id"]: s for s in (spans if spans is not None else (fallback_spans or []))}
    for x in res["dx"]:
        ids = x.get("span_ids") or []
        known = [pool[i] for i in ids if i in pool]
        if known:
            # a provider's unsigned draft counts as the provider's statement, marked pending until it is signed
            x["cited_provider"] = any(s.get("provider_documentation") or (
                s.get("source") == "note" and s.get("author_role") in PROVIDER_ROLES) for s in known)
            x["pending"] = x.get("pending") or not any(s.get("provider_documentation") for s in known)
        else:
            x["cited_provider"] = True if ids else None
    for x in res["px"]:
        x["cited_provider"] = None
    return res


OUTPATIENT = ("emergency", "observation", "clinic", "outpatient_surgery")
# Families whose codes come from structured facts or carry no clinical statement of their own: a span never removes them.
NO_SPAN_REMOVAL = {"delivery", "other", "symptom", "procedure"}
# A built combination code replaces the billed code it combines (ICD-10-CM I.C.9.a: hypertension with heart or
# kidney disease).
COMBINES = {"I11": ("I10",), "I12": ("I10",), "I13": ("I10", "I12")}
_DOC_RANK = {"discharge": 0, "delivery": 1, "op": 2, "progress": 3, "consult": 4, "hp": 5, "ed": 6, "clinic": 3}


# Codes whose statements are told apart by their words rather than their family (a kidney family holds both acute
# kidney injury and chronic kidney disease).
CONCEPT_WORDS = [
    ("N17", r"acute (?:kidney|renal)|\baki\b|tubular necrosis"),
    ("N18", r"chronic kidney|\bckd\b|end[- ]stage (?:renal|kidney)|\besrd\b"),
    ("D62", r"blood[- ]loss anemia|posthemorrhagic|\babla\b"),
    ("E66", r"obes|\bbmi\b|body mass"), ("Z68", r"obes|\bbmi\b|body mass"),
    ("J96", r"respiratory failure"), ("R0902", r"hypox"),
    ("A41", r"sepsis|septic"), ("A40", r"sepsis|septic"), ("R652", r"sepsis|septic"),
    ("J18", r"pneumonia"), ("J69", r"pneumonia|pneumonitis"),
    ("E4", r"malnutrition|cachexia"),
]
# The conditions payers and auditors check most (research doc section 4: sepsis, respiratory failure, encephalopathy,
# malnutrition, kidney injury) and two seen on development templates (blood loss anemia, obesity): a billed code with
# no statement at all in the record is proposed for removal (a coded_unsupported finding) rather than kept.
NEEDS_A_STATEMENT = {"sepsis", "respiratory_failure", "encephalopathy", "kidney", "malnutrition", "anemia", "obesity"}
# These rules were written against the development templates and the reference cases only; the held-out templates'
# results weren't used to choose them (word lists drafted while their results were on screen were taken out).


def _matching(code: str, spans: list[dict]) -> list[dict]:
    """The statements about this code's condition, latest first."""
    import re  # noqa: PLC0415

    rx = next((w for prefix, w in CONCEPT_WORDS if code.startswith(prefix)), None)
    fam = family_of(code)
    out = []
    for sp in spans or []:
        if sp.get("kind") == "procedure":
            continue
        words = f"{sp.get('concept') or ''} {sp.get('text') or ''}"
        if (re.search(rx, words, re.I) if rx else (family_of_text(sp.get("concept")) or sp.get("family")) == fam):
            out.append(sp)
    out.sort(key=lambda sp: (str((sp.get("timing") or {}).get("documented_ts") or ""),
                             -_DOC_RANK.get(sp.get("note_kind") or "", 9)), reverse=True)
    return out


def _removal(case, code: str, spans: list[dict]) -> str | None:
    fam = family_of(code)
    if fam in NO_SPAN_REMOVAL and not any(code.startswith(p) for p, _ in CONCEPT_WORDS):
        return None
    said = _matching(code, [sp for sp in spans if sp.get("provider_documentation")])
    current = [sp for sp in said if sp.get("assertion") in ("present", "possible", "absent")]
    if said and not current:
        return "the provider mentions it only as history or a relative's condition"
    if current:
        if current[0].get("assertion") == "absent":
            return "the provider's latest statement rules it out"
        if case.setting in OUTPATIENT and all(sp.get("assertion") == "possible" for sp in current):
            return "an uncertain diagnosis outside the hospital stay is coded by its symptoms"
        return None
    pending = [sp for sp in spans if not sp.get("provider_documentation")
               and (sp.get("speaker_role") or sp.get("author_role")) in PROVIDER_ROLES]
    if any(sp.get("assertion") in ("present", "possible") for sp in _matching(code, pending)):
        return None  # an unsigned provider note, or the physician speaking: documentation may still come
    others = _matching(code, [sp for sp in spans if not sp.get("provider_documentation")
                              and (sp.get("speaker_role") or sp.get("author_role")) not in PROVIDER_ROLES])
    if any(sp.get("assertion") == "present" for sp in others):
        return "only a nurse, a dietitian, the patient or a family member names it; no provider documented it"
    if fam in NEEDS_A_STATEMENT:
        return "no provider statement in the record names it"
    return None


def audit_claim(case, coding: dict, spans: list[dict] | None) -> dict:
    """The claim after a span-based method's corrections, the way the reconciler works:
    - a built code replaces a billed one in the same category, a billed symptom code its family's confirmed
      diagnosis, and a billed code that a built combination code includes; a billed code the builder also coded
      takes the builder's POA flag when the builder gives one and it differs (a POA correction);
    - other built codes are added. When the builder also coded the claim's principal but put another cited code
      first, that is recorded as a sequencing proposal for a coder and scored, and the claim keeps its principal
      (each run's notes give how often the builder's principal matches the truth);
    - a billed code comes off when the provider's latest statement rules it out, when outside the hospital stay the
      provider only calls it possible, when only non-providers name it, or when it is one of the audited conditions
      (NEEDS_A_STATEMENT) and nothing in the record names it.
    Any other billed code the builder simply didn't produce stays: absence of evidence isn't a finding."""
    billed = [dict(x) for x in case.billed.get("dx") or []]
    billed_codes = {x["code"] for x in billed}
    built = {x["code"]: x for x in coding.get("dx") or []}
    claim, used, changes = [], set(), []

    def twin_for(code: str) -> str | None:
        for c in built:
            if c in used or c in billed_codes or c == code:
                continue
            if c[:3] == code[:3]:
                return c
            if code.startswith("R") and not c.startswith("R") and family_of(c) == family_of(code) and \
                    family_of(code) not in NO_SPAN_REMOVAL:
                return c
            if code in COMBINES.get(c[:3], ()):
                return c
        return None

    for b in billed:
        code = b["code"]
        if code in built:
            poa = b.get("poa")
            new_poa = built[code].get("poa")
            if case.inpatient and new_poa and str(new_poa).upper() != str(poa or "").upper():
                changes.append({"change": "poa", "code": code, "from": poa, "to": new_poa})
                poa = new_poa
            claim.append({**b, "poa": poa, "cited_provider": built[code].get("cited_provider"),
                          "span_ids": built[code].get("span_ids"), "pending": built[code].get("pending")})
            used.add(code)
            continue
        twin = twin_for(code)
        if twin:
            claim.append({**built[twin], "line": b.get("line"), "poa": built[twin].get("poa") or b.get("poa")})
            used.add(twin)
            changes.append({"change": "replace", "from": code, "to": twin})
            continue
        why = _removal(case, code, spans or [])
        if why:
            changes.append({"change": "remove", "from": code, "why": why})
            continue
        claim.append({**b, "cited_provider": None})
    for c, x in built.items():
        if c not in used and c not in {y["code"] for y in claim}:
            claim.append({**x, "line": len(claim) + 1})
            changes.append({"change": "add", "to": c})
    first = (coding.get("dx") or [{}])[0].get("code")
    billed_first = billed[0]["code"] if billed else None
    if first and claim and claim[0]["code"] != first and billed_first in built and \
            any(y["code"] == first for y in claim) and \
            (built[first].get("span_ids") or built[first].get("cited_provider")):
        # Sequencing goes to a coder: the proposal is recorded and scored, the claim keeps its principal.
        changes.append({"change": "sequence_proposal", "from": claim[0]["code"], "to": first})
    for i, y in enumerate(claim, start=1):
        y["line"] = i
    px = [dict(x, cited_provider=None) for x in case.billed.get("px") or []]
    have = {x["code"] for x in px}
    for x in coding.get("px") or []:
        if x["code"] not in have:
            px.append(x)
            have.add(x["code"])
            changes.append({"change": "add", "to": x["code"]})
    return {**{k: v for k, v in coding.items() if k not in ("dx", "px")}, "dx": claim, "px": px, "changes": changes}


def run_all(case, *, llm_spans: list[dict] | None, fallback_spans: list[dict], llm_only_rec: dict | None,
            status: dict, rule_spans: list[dict] | None = None) -> dict[str, dict]:
    """Every method's result for one case in two views: `coding` (the codes it assigns from the evidence alone) and
    `claim` (the claim after its corrections). For LLM only, the final codes and threshold coding the two are the
    same list."""
    signals, signals_source = signals_for(case.encounter, status)
    rules = span_method(case, None, status, fallback_spans=fallback_spans, signals=signals)
    hybrid = span_method(case, llm_spans if llm_spans is not None else fallback_spans, status,
                         fallback_spans=fallback_spans, signals=signals)
    for res in (rules, hybrid):
        res["signals_source"] = signals_source
        res["signals"] = [{"rule_id": s.get("rule_id"), "label": s.get("label"), "ts": str(s.get("ts") or "")}
                          for s in signals]
    if llm_spans is None:
        hybrid["note"] = "Path A had no model output for this case, so the hybrid ran on the fallback spans."
    llm = llm_only(case, llm_only_rec)
    final = final_codes(case)
    thresh = threshold_only(case)
    return {
        "rules_only": {"coding": rules, "claim": audit_claim(case, rules, rule_spans if rule_spans is not None
                                                             else fallback_spans)},
        "llm_only": {"coding": llm, "claim": llm},
        "hybrid": {"coding": hybrid, "claim": audit_claim(case, hybrid, llm_spans if llm_spans is not None
                                                          else fallback_spans)},
        "final_codes": {"coding": final, "claim": final},
        "threshold_only": {"coding": thresh, "claim": thresh},
    }
