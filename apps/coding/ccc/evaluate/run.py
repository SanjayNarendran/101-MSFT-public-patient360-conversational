"""One accuracy-lab run: path A and the LLM-only baseline (cache first), the five methods on every case, the
scores, the failure gallery, and the rows for DuckDB (ccc/evaluate/schema.sql)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
from collections.abc import Callable

from ccc import db, refdata
from ccc import reader as rd
from ccc.reader import fallback

from . import builder, cases, gallery, llm_only, methods, published, score

log = logging.getLogger("ccc.evaluate")

LABEL = "Synthetic challenge set: detection of planted errors"
SPLITS = ("challenge", "development", "held_out", "reference")
# coding: the codes a method assigns from the evidence alone (code assignment). claim: the claim after its corrections
# (encounter outcomes: exact match, DRG, dollars, planted errors). They differ only for rules only and the hybrid.
VIEWS = ("coding", "claim")


def _split_rows(rows: list[dict], split: str) -> list[dict]:
    if split == "challenge":
        return [r for r in rows if r["split"] in ("development", "held_out")]
    return [r for r in rows if r["split"] == split]


def _evidence_sha(case) -> str:
    return hashlib.sha256(json.dumps(case.encounter.evidence_dict(), sort_keys=True, default=str).encode()).hexdigest()


def _e1_spans(case) -> list[dict] | None:
    """E1's own note-rule spans, when ccc.codebuilder exposes them, for the extraction table."""
    try:
        from ccc import evidence  # noqa: PLC0415
        from ccc.codebuilder import facts  # noqa: PLC0415

        rows = case.encounter.evidence_dict()
        rows["encounter"] = {**rows["encounter"], **case.encounter.encounter_dict()}
        spans = facts.spans_b(evidence.from_rows(rows), include_other=False)
    except Exception as e:  # noqa: BLE001
        log.info("E1's note-rule spans aren't available for %s: %s", case.case_id, e)
        return None
    out = []
    for s in spans or []:
        if s.get("doc_id") is None and s.get("note_id"):
            s = {**s, "doc_id": f"note:{s['note_id']}"}
        if s.get("doc_id") is None or s.get("start") is None or s.get("end") is None:
            continue
        out.append({**s, "span_id": s.get("span_id") or f"{s['doc_id']}:{s['start']}-{s['end']}",
                    "assertion": s.get("assertion") or "present"})
    return out


def run_lab(con=None, *, refresh: bool = False, use_llm: bool = True, include_reference: bool = True,
            concurrency: int = 4, now: dt.datetime | None = None,
            progress: Callable[[str], None] | None = None, llm_factory=None) -> dict:
    """Everything for one run, as a dict ready for store.save()."""
    say = progress or (lambda m: None)
    now = now or db.now()
    run_id = f"eval-{now:%Y%m%d-%H%M%S}"
    frozen = cases.verify_frozen()
    if frozen:
        say(f"The challenge set differs from FROZEN.md: {', '.join(frozen[:5])}")
    lab = cases.load(include_reference)
    say(f"{len(lab)} cases ({sum(c.set == 'challenge' for c in lab)} challenge, "
        f"{sum(c.split == 'held_out' for c in lab)} held out, {sum(c.set == 'reference' for c in lab)} reference)")
    model = rd.model()

    # path A for every encounter with documents (the reference cases' other encounters too, for the engines)
    encounters = {c.csn: c.encounter for c in lab}
    for e in rd.reference_encounters():
        encounters.setdefault(e.csn, e)
    say(f"Path A over {len(encounters)} encounters")
    outs = rd.read(list(encounters.values()), refresh=refresh, use_llm=use_llm, concurrency=concurrency, now=now,
                   llm_factory=llm_factory, progress=say)
    reader_by_csn = {o["csn"]: o for o in outs}
    say("LLM-only baseline")
    llm_recs = llm_only.run([c.encounter for c in lab], model=model, refresh=refresh, use_llm=use_llm,
                            concurrency=concurrency, llm_factory=llm_factory, progress=say)
    status = builder.e1_status()
    say("Builders: " + json.dumps(builder.describe_status(status)))

    rows, outputs, extraction_cases, truth_drgs = [], {}, [], []
    with refdata.using(con) if con is not None else _null():
        for case in lab:
            out = reader_by_csn.get(case.csn) or {}
            llm_docs = {d["doc_id"] for d in out.get("documents", []) if d["path"] == "llm"}
            llm_spans = [s for s in out.get("spans", []) if s.get("path") == "llm"] if llm_docs else None
            fb_spans = fallback.extract(case.encounter)
            e1_spans = _e1_spans(case) if status.get("codebuilder") else None
            res = methods.run_all(case, llm_spans=llm_spans, fallback_spans=fb_spans,
                                  llm_only_rec=llm_recs.get(case.csn), status=status, rule_spans=e1_spans)
            truth_drg = score.truth_drg(case, con)
            if truth_drg:
                truth_drgs.append((case.case_id, truth_drg))
            sha = _evidence_sha(case)
            for mid in methods.METHOD_IDS:
                for view in VIEWS:
                    row = score.score_case(case, mid, res[mid][view], con=con, truth_drg=truth_drg)
                    row["evidence_sha256"] = sha
                    row["view"] = view
                    rows.append(row)
                    outputs[(case.case_id, mid, view)] = res[mid][view]
            for name, spans, docs in (("path_a", llm_spans or [], llm_docs),
                                      ("fallback", fb_spans, None), ("e1_note_rules", e1_spans, None)):
                if spans is None or (name == "path_a" and not llm_docs):
                    continue
                ex = score.score_extraction(case, spans, docs=docs)
                extraction_cases.append({"extractor": name, "case_id": case.case_id, "split": case.split, **ex,
                                         "spans": len(spans),
                                         "provider_spans": sum(1 for s in spans if s.get("provider_documentation")),
                                         "rejected": (out.get("counts") or {}).get("rejected", 0)
                                         if name == "path_a" else 0,
                                         "documents": len(docs) if docs is not None else len(case.encounter.documents)})

    metrics, families, extraction = [], [], []
    for split in SPLITS:
        srows = _split_rows(rows, split)
        if not srows:
            continue
        for mid in methods.METHOD_IDS:
            for view in VIEWS:
                mrows = [r for r in srows if r["method_id"] == mid and r["view"] == view]
                for name, v in score.aggregate(mrows).items():
                    metrics.append({"method_id": mid, "split": split, "view": view, "metric": name, **v})
                for v in score.by_family(mrows).values():
                    families.append({"method_id": mid, "split": split, "view": view, **v})
        for name in ("path_a", "fallback", "e1_note_rules"):
            items = [e for e in extraction_cases if e["extractor"] == name and
                     (e["split"] in ("development", "held_out") if split == "challenge" else e["split"] == split)]
            if not items:
                continue
            agg = score.aggregate_extraction(items, spans=sum(i["spans"] for i in items),
                                             docs=sum(i["documents"] for i in items),
                                             rejected=sum(i["rejected"] for i in items),
                                             provider_spans=sum(i["provider_spans"] for i in items))
            extraction.append({"extractor": name, "split": split, **agg})
    case_by_id = {c.case_id: c for c in lab}
    failures = gallery.collect(case_by_id, [r for r in rows if r["view"] == "claim"],
                               {(k[0], k[1]): v for k, v in outputs.items() if k[2] == "claim"},
                               coding={(k[0], k[1]): v for k, v in outputs.items() if k[2] == "coding"})

    path_a_docs = [d for o in outs for d in o["documents"]]
    tokens = {
        "path_a": {"calls": sum(1 for d in path_a_docs if d["path"] == "llm"),
                   "new_calls": sum(1 for d in path_a_docs if d["path"] == "llm" and not d["cached"]),
                   "input": sum(d["tokens"]["input"] for d in path_a_docs if d["path"] == "llm"),
                   "output": sum(d["tokens"]["output"] for d in path_a_docs if d["path"] == "llm"),
                   "cache_read": sum(d["tokens"].get("cache_read", 0) for d in path_a_docs if d["path"] == "llm")},
        "llm_only": {"calls": sum(1 for r in llm_recs.values() if r.get("answer") is not None),
                     "new_calls": sum(1 for r in llm_recs.values() if r.get("answer") is not None and not r.get("cached")),
                     "input": sum((r.get("tokens") or {}).get("input", 0) for r in llm_recs.values()),
                     "output": sum((r.get("tokens") or {}).get("output", 0) for r in llm_recs.values()),
                     "cache_read": sum((r.get("tokens") or {}).get("cache_read", 0) for r in llm_recs.values())},
        "note": "Tokens each answer took when it was made (recorded in data/llm-cache); answers read from the cache "
                "cost nothing in this run.",
    }
    tokens["total"] = {k: tokens["path_a"][k] + tokens["llm_only"][k]
                       for k in ("calls", "new_calls", "input", "output", "cache_read")}
    reader_summary = {
        "encounters": len(outs), "documents": len(path_a_docs),
        "llm_documents": sum(1 for d in path_a_docs if d["path"] == "llm"),
        "fallback_documents": sum(1 for d in path_a_docs if d["path"] == "fallback"),
        "cached_documents": sum(1 for d in path_a_docs if d.get("cached")),
        "spans": sum(o["counts"]["spans"] for o in outs), "rejected": sum(o["counts"]["rejected"] for o in outs),
        "rejected_by_reason": _sum_dicts(o["counts"]["rejected_by_reason"] for o in outs),
        "cleared_values": sum(o["counts"].get("cleared_values", 0) for o in outs),
        "llm_status": sorted({str(o.get("llm_status")) for o in outs if o.get("llm_status")}),
        "model": model, "prompt_version": rd.PROMPT_VERSION}
    llm_summary = {"answers": sum(1 for r in llm_recs.values() if r.get("answer") is not None),
                   "cached": sum(1 for r in llm_recs.values() if r.get("cached")),
                   "errors": {k: r["error"] for k, r in llm_recs.items() if r.get("error")},
                   "model": model, "prompt_version": llm_only.PROMPT_VERSION}
    implementations = {
        "rules_only": f"{builder.describe_status(status)['codebuilder']} with spans=None"
                      + ("" if status.get("codebuilder") else " over the deterministic fallback reader's spans"),
        "llm_only": f"{model} through the GitHub Copilot SDK (ccc.evaluate.llm_only)",
        "hybrid": f"Path A ({model}) spans, then {builder.describe_status(status)['codebuilder']}",
        "final_codes": "The claim's codes",
        "threshold_only": "ccc.evaluate.thresholds added to the claim's codes",
    }
    notes = ["The claim view's correction rules (ccc.evaluate.methods.audit_claim) were written against the development "
             "templates and the reference cases. Held-out results were on screen while they were drafted, and the "
             "word lists written then were taken out; the prompts, the threshold rules and the fallback reader's "
             "terms were written before any results."]
    def dev_principal(mid: str) -> str:
        v = next((m["value"] for m in metrics if m["split"] == "development" and m["view"] == "coding"
                  and m["method_id"] == mid and m["metric"] == "principal_match"), None)
        return f"{v:.0%}" if v is not None else "n/a"

    notes.append("Sequencing proposals aren't applied to the claim view: a different principal diagnosis goes to a "
                 "coder, so it is scored as a proposal (sequencing_proposals_right). On the development templates the "
                 f"engine's principal diagnosis matches the truth in {dev_principal('hybrid')} of cases with path A and "
                 f"{dev_principal('rules_only')} with its note rules, against {dev_principal('final_codes')} for the "
                 "final codes.")
    regrouped = [cid for cid, t in truth_drgs if t.get("stored_drg") and t["drg"] != t["stored_drg"]]
    unpriced = [cid for cid, t in truth_drgs if t.get("price") is None]
    notes.append("Frozen version ids are historical labels; all dollars priced with the current tables: the truth's "
                 "codes and each method's codes are grouped with CMS's grouper for the discharge date and priced by "
                 "ccc.drg.pricing with the versions the registry selects for the case's dates. The DRGs and prices "
                 "stored in the frozen cases aren't used for any dollar figure."
                 + (f" Regrouping the truth's codes gave a different DRG from the stored one for "
                    f"{', '.join(regrouped)}." if regrouped else
                    f" Regrouping the truth's codes gave the stored DRG for all {len(truth_drgs)} stays.")
                 + (f" {len(unpriced)} stays couldn't be priced and are left out of the dollars: "
                    f"{', '.join(unpriced)}." if unpriced else ""))
    if not status.get("codebuilder"):
        notes.append("E1's code builder wasn't available when this ran, so rules only and the hybrid were scored with "
                     "the lab's own simple builder (" + "; ".join(status.get("detail") or []) + ").")
    if not status.get("signals"):
        notes.append("E1's signals weren't available, so path B's indicators came from the lab's threshold rules.")
    if reader_summary["fallback_documents"]:
        notes.append(f"{reader_summary['fallback_documents']} documents were read by the deterministic fallback "
                     "because the model couldn't be reached.")
    if frozen:
        notes.append("The challenge set differs from its frozen manifest; these numbers aren't comparable.")
    return {
        "run": {"run_id": run_id, "created_ts": db.now(), "as_of": now, "label": LABEL, "frozen_ok": not frozen,
                "frozen_differs": frozen, "cases": len(lab), "challenge_cases": sum(c.set == "challenge" for c in lab),
                "held_out_cases": sum(c.split == "held_out" for c in lab),
                "reference_cases": sum(c.set == "reference" for c in lab), "model": model,
                "reader": reader_summary, "llm_only": llm_summary, "builders": builder.describe_status(status),
                "tokens": tokens, "notes": notes},
        "methods": [{**m, "ord": i, "implementation": implementations[m["method_id"]]}
                    for i, m in enumerate(methods.METHODS)],
        "metrics": metrics, "families": families, "extraction": extraction, "extraction_cases": extraction_cases,
        "cases": rows, "outputs": outputs, "failures": failures, "published": published.rows(),
        "case_meta": {c.case_id: {"title": c.title} for c in lab},
        "reader_outputs": outs,
    }


def _sum_dicts(items) -> dict:
    out: dict = {}
    for d in items:
        for k, v in (d or {}).items():
            out[k] = out.get(k, 0) + v
    return out


class _null:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False
