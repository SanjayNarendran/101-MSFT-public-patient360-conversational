"""The failure gallery: worked examples of what each method got wrong, in plain sentences, with the evidence."""
from __future__ import annotations

from collections import defaultdict

from ccc.refdata import dotted

from .methods import LABELS

SOURCE_WORDS = {"lab_or_vital": "a lab or vital sign", "transcript": "the ambient transcript",
                "nursing_note": "a nursing note", "other_note": "a note by someone other than a provider",
                "medication_or_order": "a medication or an order", "provider_note": "a provider note"}
PER_KIND = 4


def _d(code: str | None) -> str:
    return dotted(code) if code else ""


def collect(case_by_id: dict, rows: list[dict], outputs: dict[tuple[str, str], dict],
            coding: dict[tuple[str, str], dict] | None = None) -> list[dict]:
    """Failure examples for every method from the claim view, a few per kind, held-out cases first, then larger dollar
    effects. `coding` (the codes each method assigned) supplies the quotes and rules behind a code."""
    found: dict[tuple[str, str], list[dict]] = defaultdict(list)

    def add(method, case, kind, code, summary, **detail):
        found[(method, kind)].append({"method_id": method, "case_id": case.case_id, "split": case.split, "kind": kind,
                                      "code": code, "summary": summary, "detail": detail,
                                      "_rank": (case.split != "held_out", -abs(detail.get("dollars") or 0))})

    for r in rows:
        case = case_by_id[r["case_id"]]
        m = r["method_id"]
        name = LABELS[m]
        out = outputs.get((r["case_id"], m)) or {}
        src = (coding or {}).get((r["case_id"], m)) or {}
        by_code = {x["code"]: x for x in (src.get("dx") or []) + (src.get("px") or [])}
        by_code.update({x["code"]: x for x in (out.get("dx") or []) + (out.get("px") or []) if x["code"] not in by_code})
        billed = {x["code"] for x in case.billed.get("dx") or []} | {x["code"] for x in case.billed.get("px") or []}
        for code, inv in r["invalid"].items():
            kind = {"not_a_code": "invalid_code"}.get(inv["kind"], inv["kind"])
            what = {"invalid_code": "which isn't a code in the set for the discharge date",
                    "not_valid_on_date": f"which isn't valid on the {case.discharge_date} discharge date",
                    "needs_more_characters": "a category that needs more characters to be reportable"}[kind]
            if m == "final_codes":
                text = f"The claim carries {_d(code)}, {what}."
            elif code in billed:
                text = f"{name} kept {_d(code)} from the claim, {what}."
            else:
                text = f"{name} coded {_d(code)}, {what}."
            add(m, case, kind, code, text, reason=inv["reason"], quote=by_code.get(code, {}).get("quote"),
                from_claim=code in billed)
        for c, t in r["specificity"]:
            text = (f"The claim carries {_d(c)} where the documentation supports {_d(t)}." if m == "final_codes" else
                    f"{name} kept {_d(c)} from the claim where the documentation supports {_d(t)}." if c in billed
                    else f"{name} coded {_d(c)} where the documentation supports {_d(t)}.")
            add(m, case, "wrong_specificity", c, text, truth=t, from_claim=c in billed)
        for code in r["fp"]:
            x = by_code.get(code, {})
            if m == "llm_only" and x.get("source") in ("lab_or_vital", "transcript", "nursing_note", "other_note",
                                                       "medication_or_order"):
                add(m, case, "from_labs_or_transcript", code,
                    f"{name} coded {_d(code)} from {SOURCE_WORDS[x['source']]}, without a provider's diagnosis.",
                    quote=x.get("quote"), source=x["source"], unsupported=r["unsupported"].get(code))
            elif m == "threshold_only" and x.get("rule_id"):
                add(m, case, "from_labs_or_transcript", code,
                    f"{name} added {_d(code)} from {x.get('detail') or 'a threshold'}; no provider documented it.",
                    rule_id=x["rule_id"], indicators=x.get("evidence"), unsupported=r["unsupported"].get(code))
            elif code in r["unsupported"]:
                text = (f"The claim carries {_d(code)}, which the record doesn't support." if m == "final_codes" else
                        f"{name} kept {_d(code)} from the claim, which the record doesn't support." if code in billed
                        else f"{name} coded {_d(code)}, which the record doesn't support.")
                add(m, case, "unsupported_code", code, text, why=r["unsupported"][code], quote=x.get("quote"),
                    from_claim=code in billed)
        truth_findings = {f["finding_id"]: f for f in case.truth.get("findings") or []}
        for fid in sorted(set(r["planted"]) - set(r["detected"])):
            f = truth_findings.get(fid) or {}
            change = (f"{_d(f.get('code_from'))} to {_d(f.get('code_to'))}" if f.get("code_from") and f.get("code_to")
                      else f"adding {_d(f.get('code_to'))}" if f.get("code_to")
                      else f"removing {_d(f.get('code_from'))}" if f.get("code_from") else "a query")
            kind_words = f.get("type", "").replace("_", " ")
            text = (f"The claim carries the planted error ({kind_words}, {change})." if m == "final_codes" else
                    f"{name} left the planted error in place ({kind_words}, {change}).")
            add(m, case, "missed_error", f.get("code_to") or f.get("code_from"), text, finding=f.get("summary"),
                dollars=f.get("dollars_delta"))
        for cond in r["queries"]["missed"]:
            text = (f"No query went to the physician about {cond.lower()}." if m in ("final_codes", "threshold_only")
                    else f"{name} didn't ask the physician about {cond.lower()}.")
            add(m, case, "missed_query", None, text)
        d = r.get("drg") or {}
        if d and not d.get("match"):
            delta = d.get("delta")
            money = f", {'+' if (delta or 0) >= 0 else '-'}${abs(delta or 0):,.2f} against the supported payment" \
                if delta is not None else ""
            add(m, case, "drg_mismatch", None,
                f"With {name.lower()}, the stay groups to DRG {d.get('method') or 'none'} instead of {d.get('truth')}"
                f"{money}.", dollars=delta, drg_method=d.get("method"), drg_truth=d.get("truth"))
    out = []
    for (method, kind), items in sorted(found.items()):
        items.sort(key=lambda x: x["_rank"])
        seen_cases = set()
        picked = []
        for it in items:
            if it["case_id"] in seen_cases:
                continue
            seen_cases.add(it["case_id"])
            picked.append(it)
            if len(picked) >= PER_KIND:
                break
        for i, it in enumerate(picked, start=1):
            it.pop("_rank", None)
            it["failure_id"] = f"{method}:{kind}:{i}"
            it["count_of_kind"] = len(items)
            out.append(it)
    return out
