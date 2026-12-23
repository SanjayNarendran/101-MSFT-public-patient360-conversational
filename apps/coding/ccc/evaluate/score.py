"""Scoring for the accuracy lab: extraction and code assignment kept apart, both directions of error counted, every
number traceable to the cases behind it.

Code assignment compares a method's codes with the codes the documentation supports (the case's expected final codes,
ICD-10-CM and ICD-10-PCS; CPT and E/M levels aren't scored here). A condition that is present but undocumented is
expected as a query, never as a code: a method that queries it is right, a method that codes it has added an
unsupported code. Dollars are facility DRG payments for inpatient and delivery stays, priced with the payer's method
from the system profile (ccc.drg.price) for both the method's DRG and the truth's, so the difference is only the DRG.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import Any

from ccc import refdata

from .cases import LabCase
from .families import LABELS as FAMILY_LABELS
from .families import families_of_text, family_of, is_cpt, is_pcs

log = logging.getLogger("ccc.evaluate.score")

UNSUPPORTED_STATUSES = ("coded_unsupported", "unsupported", "not_present", "query_expected")
PROBE_DATES = ("2025-12-01", "2026-05-01", "2026-12-01", "2027-05-01")
CODE_FINDINGS = ("documented_not_coded", "coded_unsupported", "too_vague", "invalid_for_date", "invalid_for_setting",
                 "sequencing", "poa")


# --- code validity ------------------------------------------------------------------------------------------------------
_CHECKS: dict[tuple[str, str], dict] = {}


def check_code(code: str, on_date: str) -> dict:
    """valid, kind (valid, not_a_code, needs_more_characters, not_valid_on_date) and the reason, by the code set for the
    date (ICD-10-CM or ICD-10-PCS)."""
    key = (code, on_date)
    if key in _CHECKS:
        return _CHECKS[key]
    fam = "icd10pcs" if is_pcs(code) else "icd10cm"
    try:
        chk = refdata.check(fam, code, on_date)
    except Exception as e:  # noqa: BLE001
        chk = {"valid": False, "reason": f"{type(e).__name__}: {e}"}
    if chk.get("valid"):
        out = {"valid": True, "kind": "valid", "reason": chk.get("reason"), "label": chk.get("label"),
               "version": chk.get("version_label")}
    elif chk.get("children") is not None or "header" in str(chk.get("reason")) or "7th character" in str(chk.get("reason")):
        out = {"valid": False, "kind": "needs_more_characters", "reason": chk.get("reason"), "label": chk.get("label"),
               "version": chk.get("version_label")}
    else:
        elsewhere = [d for d in PROBE_DATES if d[:7] != on_date[:7] and _valid_on(fam, code, d)]
        if elsewhere:
            out = {"valid": False, "kind": "not_valid_on_date", "version": chk.get("version_label"),
                   "reason": f"{chk.get('reason')} It is valid on {elsewhere[0]}.", "valid_on": elsewhere}
        else:
            out = {"valid": False, "kind": "not_a_code", "reason": chk.get("reason"), "version": chk.get("version_label")}
    _CHECKS[key] = out
    return out


def _valid_on(fam: str, code: str, d: str) -> bool:
    try:
        return bool(refdata.check(fam, code, d).get("valid"))
    except Exception:  # noqa: BLE001
        return False


# --- DRG and price ------------------------------------------------------------------------------------------------------
def _los(case: LabCase) -> int:
    import datetime as dt  # noqa: PLC0415

    a, d = case.encounter.admit_ts, case.encounter.discharge_ts
    if not a or not d:
        return 1
    return max((dt.date.fromisoformat(d[:10]) - dt.date.fromisoformat(a[:10])).days, 0)


def group_codes(case: LabCase, dx: list[dict], px: list[dict]) -> dict | None:
    """The MS-DRG for a code list (principal first), from CMS's grouper, or None when it can't be grouped."""
    if not case.inpatient or not dx:
        return None
    from ccc.drg import grouper  # noqa: PLC0415

    enc = case.encounter
    claim = {"age": enc.age or 0, "sex": (enc.sex or "U")[:1], "discharge_status": 1,
             "discharge_date": case.discharge_date, "los": _los(case),
             "pdx": {"code": dx[0]["code"], "poa": dx[0].get("poa") or ""},
             "sdx": [{"code": x["code"], "poa": x.get("poa") or ""} for x in dx[1:]],
             "px": [x["code"] for x in px]}
    if enc.age_days:
        claim["age_days_admit"], claim["age_days_discharge"] = enc.age_days[0], enc.age_days[1]
    try:
        r = grouper.group(claim) if grouper.available() else None
        if r is None:
            from ccc.drg import pygrouper  # noqa: PLC0415

            r = pygrouper.group_py(claim)
        return {"drg": str(r.get("drg")).zfill(3) if r.get("drg") not in (None, "") else None, "mdc": r.get("mdc"),
                "severity": r.get("severity"), "return_code": r.get("return_code")}
    except Exception as e:  # noqa: BLE001
        log.warning("grouping failed for %s: %s", case.case_id, e)
        return {"drg": None, "error": f"{type(e).__name__}: {e}"}


_PRICES: dict[tuple, dict | None] = {}


def price_drg(case: LabCase, drg: str | None, con=None) -> dict | None:
    if not drg or drg in ("000", "999", "998"):
        return None
    key = (case.hospital_id, case.payer_id, case.discharge_date, drg)
    if key not in _PRICES:
        from ccc import drg as drgmod  # noqa: PLC0415

        try:
            p = drgmod.price({"hospital_id": case.hospital_id, "discharge_date": case.discharge_date, "drg": drg},
                             case.payer_id, {"con": con} if con is not None else None)
            _PRICES[key] = {"amount": p["amount"], "weight": p.get("weight"), "method": p.get("method"),
                            "title": p.get("drg_title")}
        except Exception as e:  # noqa: BLE001
            log.warning("pricing failed for %s DRG %s: %s", case.case_id, drg, e)
            _PRICES[key] = None
    return _PRICES[key]


def truth_drg(case: LabCase, con=None) -> dict | None:
    """The supported DRG and payment, computed the way every method's are: the truth's codes grouped with CMS's
    grouper for the discharge date and priced with the current tables (ccc.drg.pricing). The DRG and price stored with
    the frozen case are kept for reference only; when pricing fails the case is unpriced, never priced from storage."""
    if not case.inpatient or not case.truth.get("final_dx"):
        return None
    stored = (case.truth.get("drg") or {}).get("recomputed") or {}
    grouped = group_codes(case, case.truth["final_dx"], case.truth.get("final_px") or [])
    drg = (grouped or {}).get("drg")
    p = price_drg(case, drg, con)
    return {"drg": drg, "price": (p or {}).get("amount"), "grouped": grouped, "stored_drg": stored.get("drg"),
            "stored_price": stored.get("price")}


# --- one case, one method ---------------------------------------------------------------------------------------------
def _families(words: str | None) -> set[str]:
    return set(families_of_text(words))


def _truth_status(case: LabCase) -> dict[str, str]:
    return {str(d.get("code")): d.get("expected_status") for d in case.truth.get("documentation_supports") or []
            if d.get("code")}


def _planted_kind(f: dict) -> str | None:
    """How a planted finding is scored against a method's result, or None when a code list can't show it."""
    t, c_from, c_to = f.get("type"), f.get("code_from"), f.get("code_to")
    if t in ("missing_documentation", "query_open"):
        return "query"
    if any(is_cpt(c) for c in (c_from, c_to) if c):
        return None
    if t == "poa" and c_to:
        return "poa"
    if t == "sequencing" and c_to:
        return "sequencing"
    if t in CODE_FINDINGS and (c_from or c_to):
        return "code"
    return None


def output_status(res: dict) -> str:
    """ok, unavailable (the method couldn't run, such as the model unreachable) or empty (it ran and gave no codes)."""
    if res.get("available") is False or res.get("error"):
        return "unavailable"
    return "ok" if (res.get("dx") or res.get("px")) else "empty"


def score_case(case: LabCase, method_id: str, res: dict, *, con=None, truth_drg: dict | None = None) -> dict:
    date = case.discharge_date or (case.encounter.admit_ts or "")[:10]
    t_dx = [x["code"] for x in case.truth["final_dx"]]
    t_px = [x["code"] for x in case.truth["final_px"]]
    m_dx = [x["code"] for x in res.get("dx") or []]
    m_px = [x["code"] for x in res.get("px") or []]
    out_status = output_status(res)
    produced = out_status == "ok"
    tset, mset = set(t_dx) | set(t_px), set(m_dx) | set(m_px)
    tp, fp, fn = mset & tset, mset - tset, tset - mset
    checks = {c: check_code(c, date) for c in mset}
    invalid = {c: checks[c] for c in mset if not checks[c]["valid"]}
    specificity = sorted({(c, t) for c in fp for t in fn if c[:3] == t[:3] and not is_pcs(c)})
    status = _truth_status(case)
    query_fams = set().union(*[_families(q.get("condition")) for q in case.truth.get("queries") or []]) \
        if case.truth.get("queries") else set()
    query_fams |= set().union(*[_families(d.get("condition")) for d in case.truth.get("documentation_supports") or []
                                if d.get("expected_status") == "query_expected"] or [set()])
    unsupported = {}
    for c in fp:
        if status.get(c) in UNSUPPORTED_STATUSES:
            unsupported[c] = f"The truth table marks {c} as {status[c].replace('_', ' ')}."
        elif family_of(c) in query_fams and family_of(c) not in {family_of(t) for t in tset}:
            unsupported[c] = "Coded where the documentation calls for a query."
    by_code = {x["code"]: x for x in (res.get("dx") or []) + (res.get("px") or [])}
    uncited = sorted(c for c, x in by_code.items() if x.get("cited_provider") is False)
    # queries and abstentions
    t_queries = [{"condition": q.get("condition"), "families": _families(q.get("condition"))}
                 for q in case.truth.get("queries") or []]
    m_queries = [{"condition": q.get("condition"), "families": ({q["family"]} if q.get("family") else set())
                  | _families(q.get("condition"))} for q in res.get("queries") or []]
    matched_t = [q for q in t_queries if any(q["families"] & m["families"] for m in m_queries)]
    extra_m = [m for m in m_queries if not any(m["families"] & q["families"] for q in t_queries)]
    truth_fams = {family_of(c) for c in tset}
    abstained_documented = [m for m in extra_m if m["families"] & truth_fams]
    # principal, POA, exact match
    principal_ok = bool(m_dx and t_dx and m_dx[0] == t_dx[0])
    t_poa = {x["code"]: x.get("poa") for x in case.truth["final_dx"]}
    poa_pairs = [(by_code[c].get("poa"), t_poa.get(c)) for c in tp if c in t_poa and t_poa.get(c) and
                 by_code.get(c, {}).get("poa")]
    exact = (set(m_dx) == set(t_dx)) and (set(m_px) == set(t_px)) and principal_ok
    proposals = [c for c in res.get("changes") or [] if c.get("change") == "sequence_proposal"]
    sequencing = {"proposed": len(proposals), "right": sum(1 for c in proposals if t_dx and c.get("to") == t_dx[0]),
                  "items": proposals}
    # planted errors: the expected findings a code list can show (diagnosis and procedure codes, POA, queries). A
    # method that produced nothing corrected nothing: its case is an abstention, and a code it "left out" by giving no
    # output at all earns no credit.
    planted, detected, seen = [], [], set()
    for f in case.truth.get("findings") or []:
        t, c_from, c_to = f.get("type"), f.get("code_from"), f.get("code_to")
        kind = _planted_kind(f)
        key = (t, c_from, c_to, f.get("poa_to"))
        if kind is None or key in seen:
            continue
        seen.add(key)
        planted.append(f.get("finding_id"))
        if not produced:
            continue
        if kind == "query":
            fam = _families(f.get("summary")) | ({family_of(c_to)} if c_to else set())
            ok = any(fam & m["families"] for m in m_queries)
        elif kind == "poa":
            x = by_code.get(c_to)
            ok = x is not None and str(x.get("poa") or "").upper() == str(f.get("poa_to") or "").upper()
        elif kind == "sequencing":
            # the corrected principal has to be first; the code it replaces may stay only as a supported secondary
            ok = bool(m_dx) and m_dx[0] == c_to and (c_from is None or c_from == c_to or c_from in tset
                                                     or c_from not in mset)
        elif c_to is None and c_from in tset:
            ok = any(family_of(c_from) in m["families"] for m in m_queries)   # too vague: a query is the fix
        else:
            ok = (c_to is None or c_to in mset) and (c_from is None or c_from == c_to or c_from not in mset)
        if ok:
            detected.append(f.get("finding_id"))
    # DRG and dollars
    drg = None
    if case.inpatient and truth_drg and truth_drg.get("drg"):
        grouped = group_codes(case, res.get("dx") or [], res.get("px") or [])
        m_drg = (grouped or {}).get("drg")
        m_price = price_drg(case, m_drg, con)
        t_price = truth_drg.get("price")
        drg = {"method": m_drg, "truth": truth_drg["drg"], "match": m_drg == truth_drg["drg"],
               "method_price": (m_price or {}).get("amount"), "truth_price": t_price,
               "delta": round((m_price or {}).get("amount", 0.0) - t_price, 2) if (m_price and t_price is not None)
               else None, "grouped": grouped, "truth_stored": truth_drg.get("stored_drg"),
               "truth_stored_price": truth_drg.get("stored_price")}
    return {
        "case_id": case.case_id, "csn": case.csn, "method_id": method_id, "split": case.split,
        "template_id": case.template_id, "setting": case.setting, "module": case.module, "clean": case.clean,
        "truth_dx": t_dx, "truth_px": t_px, "dx": m_dx, "px": m_px,
        "tp": sorted(tp), "fp": sorted(fp), "fn": sorted(fn),
        "invalid": {c: {"kind": v["kind"], "reason": v["reason"]} for c, v in invalid.items()},
        "specificity": [list(p) for p in specificity], "unsupported": unsupported, "uncited": uncited,
        "principal_ok": principal_ok, "poa_pairs": poa_pairs, "exact": exact,
        "queries": {"truth": [q["condition"] for q in t_queries], "method": [m["condition"] for m in m_queries],
                    "correct": [q["condition"] for q in matched_t],
                    "missed": [q["condition"] for q in t_queries if q not in matched_t],
                    "extra": [m["condition"] for m in extra_m],
                    "abstained_documented": [m["condition"] for m in abstained_documented]},
        "planted": planted, "detected": detected, "drg": drg, "sequencing": sequencing, "output_status": out_status,
        "builder": res.get("builder"), "available": res.get("available", True), "error": res.get("error"),
    }


# --- aggregation --------------------------------------------------------------------------------------------------------
def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"precision": p, "recall": r, "f1": f}


def aggregate(rows: list[dict]) -> dict:
    """Metrics over a set of case results for one method: each value with its numerator and denominator."""
    n = len(rows)
    tp = sum(len(r["tp"]) for r in rows)
    fp = sum(len(r["fp"]) for r in rows)
    fn = sum(len(r["fn"]) for r in rows)
    codes_total = sum(len(r["dx"]) + len(r["px"]) for r in rows)
    m: dict[str, dict] = {}

    def put(name, value, num=None, den=None, **detail):
        m[name] = {"value": value, "numerator": num, "denominator": den, **({"detail": detail} if detail else {})}

    prf = _prf(tp, fp, fn)
    put("code_precision", prf["precision"], tp, tp + fp)
    put("code_recall", prf["recall"], tp, tp + fn)
    put("code_f1", prf["f1"], tp, None, tp=tp, fp=fp, fn=fn)
    put("false_positives", fp, fp, codes_total)
    put("missed_codes", fn, fn, tp + fn)
    ex = sum(r["exact"] for r in rows)
    put("encounter_exact_match", ex / n if n else None, ex, n)
    pr = sum(r["principal_ok"] for r in rows)
    put("principal_match", pr / n if n else None, pr, n)
    poa = [p for r in rows for p in r["poa_pairs"]]
    agree = sum(1 for a, b in poa if str(a).upper() == str(b).upper())
    put("poa_agreement", agree / len(poa) if poa else None, agree, len(poa))
    inv = Counter(v["kind"] for r in rows for v in r["invalid"].values())
    ninv = sum(inv.values())
    put("invalid_codes", ninv, ninv, codes_total, by_kind=dict(inv))
    spec = sum(len(r["specificity"]) for r in rows)
    put("wrong_specificity", spec, spec, codes_total)
    uns = sum(len(r["unsupported"]) for r in rows)
    put("unsupported_codes", uns, uns, codes_total)
    unc = sum(len(r["uncited"]) for r in rows)
    put("codes_without_provider_evidence", unc, unc, codes_total)
    tq = sum(len(r["queries"]["truth"]) for r in rows)
    cq = sum(len(r["queries"]["correct"]) for r in rows)
    put("queries_correct", cq / tq if tq else None, cq, tq)
    eq = sum(len(r["queries"]["extra"]) for r in rows)
    put("queries_extra", eq, eq, sum(len(r["queries"]["method"]) for r in rows))
    ab = sum(len(r["queries"]["abstained_documented"]) for r in rows)
    put("abstained_where_documented", ab, ab, sum(len(r["queries"]["method"]) for r in rows))
    pl = sum(len(r["planted"]) for r in rows)
    de = sum(len(r["detected"]) for r in rows)
    put("planted_errors_detected", de / pl if pl else None, de, pl)
    unavailable = sum(1 for r in rows if r.get("output_status") == "unavailable")
    empty = sum(1 for r in rows if r.get("output_status") == "empty")
    put("abstained_cases", (unavailable + empty) / n if n else None, unavailable + empty, n, unavailable=unavailable,
        empty=empty)
    clean = [r for r in rows if r["clean"] and r.get("output_status", "ok") == "ok"]
    alarms = sum(1 for r in clean if r["fp"] or r["fn"] or r["queries"]["extra"])
    put("clean_charts_with_a_false_alarm", alarms / len(clean) if clean else None, alarms, len(clean),
        abstained=sum(1 for r in rows if r["clean"]) - len(clean))
    sp = sum((r.get("sequencing") or {}).get("proposed", 0) for r in rows)
    sr = sum((r.get("sequencing") or {}).get("right", 0) for r in rows)
    put("sequencing_proposals_right", sr / sp if sp else None, sr, sp)
    drgs = [r["drg"] for r in rows if r["drg"]]
    dm = sum(1 for d in drgs if d["match"])
    put("drg_match", dm / len(drgs) if drgs else None, dm, len(drgs))
    deltas = [d["delta"] for d in drgs if d.get("delta") is not None]
    over = round(sum(x for x in deltas if x > 0), 2)
    under = round(-sum(x for x in deltas if x < 0), 2)
    put("dollars_overpaid", over, over, None, cases=sum(1 for x in deltas if x > 0))
    put("dollars_underpaid", under, under, None, cases=sum(1 for x in deltas if x < 0))
    put("dollars_net", round(over - under, 2), None, None)
    put("dollars_absolute", round(over + under, 2), None, None)
    unpriced = sum(1 for d in drgs if d.get("delta") is None)
    put("drg_unpriced", unpriced, unpriced, len(drgs))
    put("cases", n, n, None)
    return m


def by_family(rows: list[dict]) -> dict[str, dict]:
    acc: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        for c in r["tp"]:
            acc[family_of(c)]["tp"] += 1
        for c in r["fp"]:
            acc[family_of(c)]["fp"] += 1
        for c in r["fn"]:
            acc[family_of(c)]["fn"] += 1
    out = {}
    for fam, c in acc.items():
        out[fam] = {"family": fam, "label": FAMILY_LABELS.get(fam, fam), "tp": c["tp"], "fp": c["fp"], "fn": c["fn"],
                    "support": c["tp"] + c["fn"], **_prf(c["tp"], c["fp"], c["fn"])}
    return dict(sorted(out.items(), key=lambda kv: (-kv[1]["support"], kv[0])))


# --- extraction ----------------------------------------------------------------------------------------------------------
def _overlap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


def norm_assertion(a: str | None) -> str | None:
    from ccc.reader.schema import TRUTH_ASSERTION  # noqa: PLC0415

    return TRUTH_ASSERTION.get(a or "", a) if a else None


def score_extraction(case: LabCase, spans: list[dict], *, docs: set[str] | None = None) -> dict:
    """How many of the case's annotated mentions the spans find, and with the right assertion. `docs` limits the
    mentions to documents the extractor read (path A documents that fell back are scored with the fallback)."""
    found, right, total, with_assertion, detail = 0, 0, 0, 0, []
    for m in case.truth.get("mentions") or []:
        if docs is not None and m["doc_id"] not in docs:
            continue
        total += 1
        want = (m["start"], m["end"])
        hits = [s for s in spans if s["doc_id"] == m["doc_id"] and (m["turn"] is None or s.get("turn") == m["turn"])
                and _overlap((s["start"], s["end"]), want) >= 0.5 * min(s["end"] - s["start"], want[1] - want[0])
                and _overlap((s["start"], s["end"]), want) > 0]
        ok = bool(hits)
        found += ok
        a = norm_assertion(m.get("assertion"))
        a_ok = None
        if a and ok:
            with_assertion += 1
            a_ok = any(s["assertion"] == a for s in hits)
            right += bool(a_ok)
        detail.append({"doc_id": m["doc_id"], "turn": m["turn"], "start": m["start"], "end": m["end"],
                       "quote": m.get("quote"), "condition": m.get("condition"), "assertion": a, "found": ok,
                       "assertion_ok": a_ok, "span_ids": [s["span_id"] for s in hits][:4],
                       "span_assertions": sorted({s["assertion"] for s in hits})})
    return {"mentions": total, "found": found, "with_assertion": with_assertion, "assertion_correct": right,
            "detail": detail}


def aggregate_extraction(items: list[dict], spans: int, docs: int, rejected: int, provider_spans: int) -> dict:
    total = sum(i["mentions"] for i in items)
    found = sum(i["found"] for i in items)
    wa = sum(i["with_assertion"] for i in items)
    ok = sum(i["assertion_correct"] for i in items)
    return {"mentions": total, "found": found, "recall": found / total if total else None,
            "with_assertion": wa, "assertion_correct": ok, "assertion_accuracy": ok / wa if wa else None,
            "spans": spans, "documents": docs, "spans_per_document": spans / docs if docs else None,
            "rejected": rejected, "rejection_rate": rejected / (spans + rejected) if spans + rejected else None,
            "provider_spans": provider_spans}


def jsonable_case(row: dict) -> dict[str, Any]:
    out = dict(row)
    out["specificity"] = [list(p) for p in row["specificity"]]
    return out
