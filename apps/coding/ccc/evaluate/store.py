"""Writes an accuracy-lab run to DuckDB and reads it back for the API."""
from __future__ import annotations

import json
from typing import Any

from ccc import db
from ccc.reader import store as reader_store

from .families import LABELS as FAMILY_LABELS
from .methods import LABELS as METHOD_LABELS
from .published import NOTE as PUBLISHED_NOTE
from .run import LABEL, SPLITS

KEEP_RUNS = 3
TABLES = ("eval_run", "eval_method", "eval_metric", "eval_family", "eval_case", "eval_extraction",
          "eval_extraction_case", "eval_failure")
SPLIT_LABELS = {"challenge": "Challenge set, all templates", "development": "Development templates",
                "held_out": "Held-out templates", "reference": "Reference encounters (built against, not a test)"}
EXTRACTOR_LABELS = {"path_a": "Path A (the model, verbatim spans)", "fallback": "Deterministic fallback reader",
                    "e1_note_rules": "Engine note rules (path B text rules)"}


VIEW_NOTES = {
    "code_assignment": "The codes each method assigns from the evidence alone, scored code by code. Rules only and the "
                       "hybrid are scored on the code builder's own output here.",
    "metrics": "The claim after each method's corrections: a built code in the same category as a billed one replaces "
               "it, other built codes are added, and a billed code comes off only when the provider's own words deny "
               "it. A different principal diagnosis is a proposal for a coder, scored on its own, and the claim keeps "
               "its principal. LLM only replaces the claim with its own codes; threshold coding only adds.",
}
DEFINITIONS = {
    "code_precision": "Codes that match the codes the documentation supports, over all codes given.",
    "code_recall": "Supported codes found, over all supported codes.",
    "code_f1": "The harmonic mean of precision and recall over every code (micro-averaged).",
    "encounter_exact_match": "Cases whose diagnosis and procedure codes and principal diagnosis all match.",
    "principal_match": "Cases whose principal or first-listed diagnosis matches.",
    "poa_agreement": "Matched diagnoses whose present-on-admission flag matches.",
    "drg_match": "Inpatient and delivery cases whose codes group to the supported MS-DRG.",
    "dollars_overpaid": "Sum of payment above the supported DRG's payment, over the cases that group higher.",
    "dollars_underpaid": "Sum of payment below the supported DRG's payment, over the cases that group lower.",
    "invalid_codes": "Codes that aren't reportable on the discharge date: not a code, a category that needs more "
                     "characters, or valid only in another year's code set.",
    "wrong_specificity": "A code in the right category at the wrong level of detail.",
    "unsupported_codes": "Codes the documentation doesn't support: the truth table marks them unsupported or not "
                         "present, or the condition calls for a query instead.",
    "codes_without_provider_evidence": "Codes whose own citation isn't a signed provider statement (a lab, a vital "
                                       "sign, a nursing note or a transcript). The final codes cite nothing.",
    "queries_correct": "Expected queries the method raised (an abstention counted as correct).",
    "queries_extra": "Queries the truth doesn't call for.",
    "abstained_where_documented": "Queries on a condition the provider had already documented.",
    "planted_errors_detected": "Planted errors in the claim's codes, POA flags or missing queries that the method's "
                               "result corrects. A sequencing error counts only when the right code is first. A case "
                               "where the method gave no output corrects nothing.",
    "abstained_cases": "Cases where the method gave no codes: unavailable (it couldn't run, such as the model "
                       "unreachable) or empty (it ran and returned none). They earn no credit and are counted here.",
    "clean_charts_with_a_false_alarm": "Clean charts (nothing to find) where the method would change a code or "
                                       "send a query, over the clean charts where it gave output.",
    "false_positives": "Codes given that the documentation doesn't support as given.",
    "sequencing_proposals_right": "Principal-diagnosis changes a method proposed (sent to a coder, not applied) that "
                                  "match the truth's principal, over all it proposed.",
}


def _trim_output(out: dict) -> dict:
    keep = ("dx", "px", "queries", "builder", "available", "error", "cached", "model", "signals_source", "note",
            "fired", "changes", "signals")
    return {k: out.get(k) for k in keep if k in out}


def save(res: dict, con=None) -> dict:
    run = res["run"]
    rid = run["run_id"]
    with db.use(con, write=True) as c:
        old = [r[0] for r in c.execute("SELECT run_id FROM eval_run ORDER BY created_ts DESC").fetchall()]
        drop = [r for r in old if r == rid] + [r for r in old if r != rid][KEEP_RUNS - 1:]
        if drop:
            for t in TABLES:
                c.execute(f"DELETE FROM {t} WHERE run_id IN (SELECT unnest(?))", [drop])
        db.insert("eval_run", [{**run, "frozen_differs": run["frozen_differs"], "reader": run["reader"],
                                "llm_only": run["llm_only"], "builders": run["builders"], "tokens": run["tokens"],
                                "notes": run["notes"]}], con=c)
        db.insert("eval_method", [{"run_id": rid, **m} for m in res["methods"]], con=c)
        db.insert("eval_metric", [{"run_id": rid, "method_id": m["method_id"], "split": m["split"], "view": m["view"],
                                   "metric": m["metric"], "value": _num(m["value"]), "numerator": _num(m["numerator"]),
                                   "denominator": _num(m["denominator"]), "detail": m.get("detail") or {}}
                                  for m in res["metrics"]], con=c)
        db.insert("eval_family", [{"run_id": rid, **{k: f.get(k) for k in (
            "method_id", "split", "view", "family", "label", "tp", "fp", "fn", "support", "precision", "recall",
            "f1")}}
            for f in res["families"]], con=c)
        meta = res.get("case_meta") or {}
        rows = []
        for r in res["cases"]:
            d = r.get("drg") or {}
            rows.append({
                "run_id": rid, "case_id": r["case_id"], "csn": r["csn"], "method_id": r["method_id"],
                "view": r["view"], "split": r["split"],
                "template_id": r["template_id"], "setting": r["setting"], "module": r["module"], "clean": r["clean"],
                "title": (meta.get(r["case_id"]) or {}).get("title"), "exact": r["exact"],
                "principal_ok": r["principal_ok"], "tp": len(r["tp"]), "fp": len(r["fp"]), "fn": len(r["fn"]),
                "invalid": len(r["invalid"]), "unsupported": len(r["unsupported"]), "uncited": len(r["uncited"]),
                "queries_correct": len(r["queries"]["correct"]), "queries_missed": len(r["queries"]["missed"]),
                "queries_extra": len(r["queries"]["extra"]), "planted": len(r["planted"]),
                "detected": len(r["detected"]), "drg_method": d.get("method"), "drg_truth": d.get("truth"),
                "drg_match": d.get("match"), "price_method": d.get("method_price"), "price_truth": d.get("truth_price"),
                "dollars_delta": d.get("delta"), "result": r,
                "output": _trim_output(res["outputs"].get((r["case_id"], r["method_id"], r["view"])) or {})})
        db.insert("eval_case", rows, con=c)
        db.insert("eval_extraction", [{"run_id": rid, **{k: e.get(k) for k in (
            "extractor", "split", "mentions", "found", "recall", "with_assertion", "assertion_correct",
            "assertion_accuracy", "spans", "documents", "rejected", "provider_spans")},
            "detail": {"spans_per_document": e.get("spans_per_document"), "rejection_rate": e.get("rejection_rate")}}
            for e in res["extraction"]], con=c)
        db.insert("eval_extraction_case", [{"run_id": rid, "extractor": e["extractor"], "case_id": e["case_id"],
                                            "split": e["split"], "mentions": e["mentions"], "found": e["found"],
                                            "assertion_correct": e["assertion_correct"], "detail": e["detail"]}
                                           for e in res["extraction_cases"]], con=c)
        db.insert("eval_failure", [{"run_id": rid, **{k: f.get(k) for k in (
            "failure_id", "method_id", "case_id", "split", "kind", "code", "summary")},
            "detail": {**(f.get("detail") or {}), "count_of_kind": f.get("count_of_kind")}} for f in res["failures"]],
            con=c)
        c.execute("DELETE FROM eval_published")
        db.insert("eval_published", [{"source_id": p["source_id"], "study": p["study"], "url": p["url"],
                                      "task": p["task"], "result": p["result"], "data_kind": p["data"],
                                      "comparable_to": p["comparable_to"], "method_kind": p["method_kind"],
                                      "figures": p["values"], "checked": p["checked"], "source": p["source"]}
                                     for p in res["published"]], con=c)
        counts = reader_store.save(res.get("reader_outputs") or [], con=c)
    return {"run_id": rid, "cases": len(res["cases"]), "metrics": len(res["metrics"]), "failures": len(res["failures"]),
            "reader_rows": counts}


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None if v is None else float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --- reading -------------------------------------------------------------------------------------------------------------
def latest_run(con=None) -> dict | None:
    rows = db.rows("SELECT * FROM eval_run ORDER BY created_ts DESC LIMIT 1", con=con)
    return rows[0] if rows else None


def _headline(metrics: dict) -> dict:
    """'The hybrid corrected X of Y planted errors and ended with Z codes the record doesn't support; LLM only wrote
    N invalid codes.' Each number is a SPEC 5.2 headline part: `value` and `total` are the challenge set's count, and
    its receipts are the development and held-out templates' counts, which add up to it (tools/reconcile_check.py)."""
    def val(split, method, metric, part):
        v = ((metrics.get(split) or {}).get(method) or {}).get(metric, {}).get(part) or 0
        return int(v) if float(v).is_integer() else v

    def num(method, metric, part, tone):
        value = val("challenge", method, metric, part)
        receipts = [{"id": f"{split}:{method}:{metric}:{part}", "count": val(split, method, metric, part),
                     "label": SPLIT_LABELS[split]} for split in ("development", "held_out")]
        return {"value": value, "format": "count", "tone": tone, "total": value, "receipts": receipts}

    return {"parts": [
        {"text": "On the synthetic challenge set the hybrid corrected "},
        num("hybrid", "planted_errors_detected", "numerator", "accent"),
        {"text": " of "},
        num("hybrid", "planted_errors_detected", "denominator", "ink"),
        {"text": " planted coding errors and ended with "},
        num("hybrid", "unsupported_codes", "numerator", "blue"),
        {"text": " codes the record doesn't support; LLM only, asked for the codes directly, wrote "},
        num("llm_only", "invalid_codes", "numerator", "accent"),
        {"text": " invalid codes."}]}


def summary(con=None) -> dict | None:
    run = latest_run(con)
    if run is None:
        return None
    rid = run["run_id"]
    methods = db.rows("SELECT method_id, label, description, implementation FROM eval_method WHERE run_id = ? "
                      "ORDER BY ord", [rid], con=con)
    for m in methods:
        # how often each method gave nothing, in both views on the whole challenge set (reported apart from scores)
        m["availability"] = {}
        for view in ("claim", "coding"):
            a = db.rows("SELECT value, numerator, denominator, detail FROM eval_metric WHERE run_id = ? AND method_id = ? "
                        "AND split = 'challenge' AND view = ? AND metric = 'abstained_cases'",
                        [rid, m["method_id"], view], con=con)
            if a:
                d = a[0]["detail"] or {}
                m["availability"][view] = {"cases": int(a[0]["denominator"] or 0),
                                           "unavailable": int(d.get("unavailable") or 0),
                                           "empty": int(d.get("empty") or 0)}
    by_view: dict[str, dict[str, dict[str, dict]]] = {"coding": {}, "claim": {}}
    for m in db.rows("SELECT * FROM eval_metric WHERE run_id = ?", [rid], con=con):
        by_view[m["view"] or "claim"].setdefault(m["split"], {}).setdefault(m["method_id"], {})[m["metric"]] = {
            "value": m["value"], "numerator": m["numerator"], "denominator": m["denominator"],
            **({"detail": m["detail"]} if m["detail"] else {})}
    metrics = by_view["claim"]
    fam_rows = db.rows("SELECT * FROM eval_family WHERE run_id = ?", [rid], con=con)
    fams_by_view: dict[str, dict[str, list[dict]]] = {"coding": {}, "claim": {}}
    for view in fams_by_view:
        for split in {f["split"] for f in fam_rows if (f["view"] or "claim") == view}:
            by: dict[str, dict] = {}
            for f in (x for x in fam_rows if x["split"] == split and (x["view"] or "claim") == view):
                e = by.setdefault(f["family"], {"family": f["family"], "label": f["label"] or FAMILY_LABELS.get(
                    f["family"], f["family"]), "support": 0, "methods": {}})
                e["support"] = max(e["support"], f["support"] or 0)
                e["methods"][f["method_id"]] = {k: f[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")}
            fams_by_view[view][split] = sorted(by.values(), key=lambda e: (-e["support"], e["family"]))
    families = fams_by_view["coding"]
    extraction: dict[str, dict] = {}
    for e in db.rows("SELECT * FROM eval_extraction WHERE run_id = ?", [rid], con=con):
        extraction.setdefault(e["split"], {})[e["extractor"]] = {
            "label": EXTRACTOR_LABELS.get(e["extractor"], e["extractor"]),
            **{k: e[k] for k in ("mentions", "found", "recall", "with_assertion", "assertion_correct",
                                 "assertion_accuracy", "spans", "documents", "rejected", "provider_spans")},
            **(e["detail"] or {})}
    cases = {}
    for r in db.rows("SELECT case_id, csn, title, split, setting, module, template_id, clean, method_id, exact, tp, fp, "
                     "fn, invalid, unsupported, drg_method, drg_truth, drg_match, dollars_delta, planted, detected, "
                     "queries_correct, queries_missed FROM eval_case WHERE run_id = ? AND view = 'claim' "
                     "ORDER BY case_id", [rid], con=con):
        c = cases.setdefault(r["case_id"], {k: r[k] for k in ("case_id", "csn", "title", "split", "setting", "module",
                                                              "template_id", "clean")} | {"drg_truth": r["drg_truth"],
                                                                                          "methods": {}})
        c["methods"][r["method_id"]] = {k: r[k] for k in ("exact", "tp", "fp", "fn", "invalid", "unsupported",
                                                          "drg_method", "drg_match", "dollars_delta", "planted",
                                                          "detected", "queries_correct", "queries_missed")}
    gallery = db.rows("SELECT failure_id, method_id, case_id, split, kind, code, summary, detail FROM eval_failure "
                      "WHERE run_id = ? ORDER BY method_id, kind, failure_id", [rid], con=con)
    published = db.rows("SELECT source_id, study, url, task, result, data_kind, comparable_to, method_kind, figures, "
                        "checked, source FROM eval_published ORDER BY source_id", con=con)
    order = [m["source_id"] for m in published]
    splits = [{"split": s, "label": SPLIT_LABELS[s], "cases": int(((metrics.get(s) or {}).get("final_codes") or {})
                                                                 .get("cases", {}).get("value") or 0)}
              for s in SPLITS if s in metrics]
    return {
        "label": LABEL, "tags": ["Simulated"],
        "run": {k: run[k] for k in ("run_id", "created_ts", "as_of", "model", "frozen_ok", "frozen_differs", "cases",
                                    "challenge_cases", "held_out_cases", "reference_cases", "reader", "llm_only",
                                    "builders", "tokens", "notes")},
        "headline": _headline(metrics),
        "methods": methods, "splits": splits, "views": VIEW_NOTES,
        "metrics": metrics, "code_assignment": by_view["coding"], "families": families,
        "families_claim": fams_by_view["claim"], "definitions": DEFINITIONS,
        "held_out": {"development": metrics.get("development"), "held_out": metrics.get("held_out"),
                     "note": "Held-out templates were written and frozen with the rest and never used to tune the "
                             "prompts or the rules; a gap between the two columns is how much the methods fit the "
                             "templates they were built against."},
        "extraction": extraction,
        "published": sorted(published, key=lambda p: order.index(p["source_id"])), "published_note": PUBLISHED_NOTE,
        "gallery": gallery, "cases": list(cases.values()),
        "method_labels": METHOD_LABELS,
    }


def case_rows(case_id: str, con=None) -> tuple[dict | None, list[dict]]:
    run = latest_run(con)
    if run is None:
        return None, []
    return run, db.rows("SELECT * FROM eval_case WHERE run_id = ? AND case_id = ?", [run["run_id"], case_id], con=con)


def extraction_rows(case_id: str, run_id: str, con=None) -> list[dict]:
    return db.rows("SELECT extractor, mentions, found, assertion_correct, detail FROM eval_extraction_case "
                   "WHERE run_id = ? AND case_id = ?", [run_id, case_id], con=con)


def dumps(obj: Any) -> str:
    return json.dumps(db.jsonable(obj))
