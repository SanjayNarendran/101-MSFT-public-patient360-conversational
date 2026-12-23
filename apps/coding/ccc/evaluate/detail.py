"""The per-case view of the accuracy lab: what each method did on one case and why, next to the truth and path A's
spans."""
from __future__ import annotations

import json

from ccc import paths, refdata
from ccc import reader as rd

from . import cases, store
from .families import LABELS as FAMILY_LABELS
from .families import family_of
from .methods import LABELS


def find_case(case_id: str):
    """The LabCase for a challenge or reference case id, or None."""
    if case_id.startswith("ch-"):
        if "/" in case_id or not (paths.CHALLENGE / "cases" / f"{case_id}.json").exists():
            return None
        return next(iter(cases.challenge(case_id=case_id)), None)
    return next((c for c in cases.reference() if c.case_id == case_id or c.case_id.split(":")[0] == case_id), None)


def _d(code: str | None) -> str:
    return refdata.dotted(code) if code else ""


def why(method_id: str, r: dict, out: dict) -> list[str]:
    """Plain sentences on what the method did on this case."""
    name = LABELS[method_id]
    s = []
    n_truth = len(r["truth_dx"]) + len(r["truth_px"])
    s.append(f"{name} gave {len(r['dx']) + len(r['px'])} codes; {len(r['tp'])} of the {n_truth} supported codes "
             f"match.")
    if r["fn"]:
        s.append("Missed " + ", ".join(_d(c) for c in r["fn"]) + ".")
    if r["fp"]:
        s.append("Added " + ", ".join(_d(c) for c in r["fp"]) + ", which the documentation doesn't support as coded.")
    for c, v in r["invalid"].items():
        s.append(f"{_d(c)} is invalid: {v['reason']}")
    for c, t in r["specificity"]:
        s.append(f"{_d(c)} is the wrong level of detail; the record supports {_d(t)}.")
    for c, reason in r["unsupported"].items():
        s.append(f"{_d(c)} has no provider documentation behind it. {reason}")
    if r["queries"]["correct"]:
        s.append("Asked the physician about " + ", ".join(q.lower() for q in r["queries"]["correct"])
                 + ", as the truth expects.")
    if r["queries"]["missed"]:
        s.append("Didn't ask about " + ", ".join(q.lower() for q in r["queries"]["missed"]) + ".")
    if r["queries"]["extra"]:
        s.append("Asked about " + ", ".join(q.lower() for q in r["queries"]["extra"])
                 + ", which the truth doesn't call for.")
    d = r.get("drg")
    if d:
        if d["match"]:
            s.append(f"The codes group to DRG {d['truth']}, the supported DRG.")
        else:
            money = f" ({'+' if (d.get('delta') or 0) >= 0 else '-'}${abs(d.get('delta') or 0):,.2f})" \
                if d.get("delta") is not None else ""
            s.append(f"The codes group to DRG {d.get('method') or 'none'} instead of {d['truth']}{money}.")
    if out.get("builder"):
        s.append(f"Built by {out['builder']}.")
    return s


def detail(case_id: str, con=None) -> dict | None:
    run, rows = store.case_rows(case_id, con)
    if run is None or not rows:
        return None
    case = find_case(case_id)
    out_a = rd.load_output(rows[0]["csn"]) or {}
    methods: dict[str, dict] = {}
    for r in rows:
        res, out = r["result"], r["output"] or {}
        for x in (out.get("dx") or []) + (out.get("px") or []):
            x["display"] = _d(x["code"])
            x["status"] = "match" if x["code"] in res["tp"] else "unsupported" if x["code"] in res["unsupported"] \
                else "invalid" if x["code"] in res["invalid"] else "extra"
            x["family"] = family_of(x["code"])
        view = r.get("view") or "claim"
        entry = methods.setdefault(r["method_id"], {"label": LABELS[r["method_id"]]})
        entry[view] = {"output": out, "result": res, "why": why(r["method_id"], res, out)}
    order = list(LABELS)
    payload = {
        "label": store.LABEL, "tags": ["Simulated"],
        "run": {k: run[k] for k in ("run_id", "created_ts", "as_of", "model", "frozen_ok")},
        "case": None, "truth": None, "billed": None,
        "methods": {k: methods[k] for k in order if k in methods},
        "path_a": {"path": out_a.get("path"), "model": out_a.get("model"), "created_ts": out_a.get("created_ts"),
                   "counts": out_a.get("counts"), "tokens": out_a.get("tokens"),
                   "documents": [{k: d.get(k) for k in ("doc_id", "kind", "note_kind", "title", "author_role",
                                                        "provider_documentation", "path", "cached", "cache_created_ts",
                                                        "model", "tokens", "latency_ms", "spans_offered",
                                                        "spans_kept", "rejected", "error")}
                                 for d in out_a.get("documents") or []],
                   "spans": out_a.get("spans") or []},
        "extraction": {e["extractor"]: e for e in store.extraction_rows(case_id, run["run_id"], con)},
    }
    if case is not None:
        payload["case"] = {"case_id": case.case_id, "csn": case.csn, "title": case.title, "split": case.split,
                           "set": case.set, "setting": case.setting, "module": case.module,
                           "template_id": case.template_id, "features": case.features, "clean": case.clean,
                           "held_out": case.held_out, "discharge_date": case.discharge_date,
                           "hospital_id": case.hospital_id, "payer_id": case.payer_id}
        t = case.truth
        payload["truth"] = {
            "final_dx": [{**x, "display": _d(x["code"]), "family": FAMILY_LABELS.get(family_of(x["code"]))}
                         for x in t["final_dx"]],
            "final_px": [{**x, "display": _d(x["code"])} for x in t["final_px"]],
            "queries": t["queries"],
            "documentation_supports": [{k: d.get(k) for k in ("condition", "code", "expected_status", "why")}
                                       for d in t["documentation_supports"]],
            "findings": t["findings"], "drg": t["drg"], "mentions": t["mentions"],
            "drg_priced_now": next(({"drg": d["truth"], "price": d.get("truth_price")} for r in rows
                                    for d in [r["result"].get("drg")] if d), None),
            "drg_note": "The stored DRG and price are the frozen case's historical labels; the lab regroups the "
                        "truth's codes and prices them with the current tables (drg_priced_now), as it does for "
                        "every method."}
        payload["billed"] = {"dx": [{**x, "display": _d(x["code"])} for x in case.billed.get("dx") or []],
                             "px": [{**x, "display": _d(x["code"])} for x in case.billed.get("px") or []],
                             "drg": case.billed.get("drg")}
        payload["evidence"] = {"documents": [{"doc_id": d.doc_id, "kind": d.kind, "note_kind": d.note_kind,
                                              "title": d.title, "author_role": d.author_role,
                                              "author_title": d.author_title,
                                              "provider_documentation": d.provider_documentation,
                                              "service_from": d.service_from, "text": d.text if d.kind == "note" else None,
                                              "turns": d.turns if d.kind == "transcript" else None}
                                             for d in case.encounter.documents]}
    return json.loads(store.dumps(payload))
