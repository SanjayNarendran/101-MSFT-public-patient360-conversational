"""Run every engine on one encounter and reconcile: evidence, signals, path A and path B facts, the codes the evidence
supports under the rules in force on the date, edits, quality, every record compared with the others, findings with
the SPEC 3.5 types, and one repricing with all proposed changes applied.

    result = run(csn, con=None, as_of=None, mode="reproduce", version=None, shift_days=None, path_a="auto")

`result` holds every intermediate answer; ccc.reconcile.payload turns it into GET /api/encounter/{csn}.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re

from ccc import codebuilder, db, edits, evidence, quality, refdata, rules, signals
from ccc.codebuilder import facts as cb_facts
from ccc.codebuilder import gaps, icd, profee
from ccc.drg import pricing

from . import claims as cl
from . import explain
from .util import RuleVersions, concept_of, dotted, fid, mid_sentence, money, short_date

INPATIENT = {"inpatient", "obstetric_inpatient", "newborn"}
SEPSIS_PREFIX = ("A40", "A41", "R652")
PRO_FAMILIES_LEVEL = set(profee.CODE_FAMILY)


# --- time shifts (the same care on other dates) -------------------------------------------------------------------------
_KEEP = {"other_encounters", "prior_lab", "other_notes", "problem_list", "ob_episode", "patient", "hospital", "payer",
         "attending", "authors", "birth_certificate"}


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$")


def shift(obj, delta: dt.timedelta, top: bool = True):
    if isinstance(obj, dict):
        out = {k: (v if (top and k in _KEEP) else shift(v, delta, False)) for k, v in obj.items()}
        if top and (obj.get("ob_delivery") or {}).get("delivery_ts") and obj.get("ob_episode"):
            # The whole pregnancy moves with the delivery (EDD, LMP, prenatal visits and their notes), so the
            # gestational age at each visit and at birth stays what it was
            out["ob_episode"] = _shift_dates(obj["ob_episode"], delta)
            moved = {o["csn"] for o in obj.get("other_encounters") or [] if _prenatal_visit(o, obj)}
            out["other_encounters"] = [shift(o, delta, False) if o.get("csn") in moved else o
                                       for o in obj.get("other_encounters") or []]
            out["other_notes"] = [shift(n, delta, False) if n.get("csn") in moved else n
                                  for n in obj.get("other_notes") or []]
        return out
    if isinstance(obj, list):
        return [shift(v, delta, False) for v in obj]
    if isinstance(obj, dt.datetime):
        return obj + delta
    if isinstance(obj, dt.date):
        return obj + delta
    return obj


def _shift_dates(row: dict, delta: dt.timedelta) -> dict:
    """Shift every date in a row, ISO date strings included (the episode's LMP comes from the case file as text)."""
    out = {}
    for k, v in row.items():
        if isinstance(v, (dt.date, dt.datetime)):
            out[k] = v + delta
        elif isinstance(v, str) and _ISO_DATE.match(v):
            if len(v) == 10:
                out[k] = (dt.date.fromisoformat(v) + delta).isoformat()
            else:
                out[k] = (dt.datetime.fromisoformat(v) + delta).isoformat(timespec="seconds")
        else:
            out[k] = v
    return out


def _prenatal_visit(o: dict, ev: dict) -> bool:
    """A visit of this pregnancy: marked prenatal, or a clinic visit between the episode's start and the delivery."""
    if o.get("visit_type") == "prenatal":
        return True
    ep = ev.get("ob_episode") or {}
    birth = (ev.get("ob_delivery") or {}).get("delivery_ts")
    start = ep.get("start_date")
    t = o.get("admit_ts")
    if not (start and birth and t) or o.get("setting") != "clinic":
        return False
    start = start if isinstance(start, dt.date) else dt.date.fromisoformat(str(start)[:10])
    return start <= t.date() < birth.date()


def auto_shift_days(ev: dict, version: dict) -> int | None:
    """Days that move the care so the encounter's key date lands on the version's first day (labor start for a
    delivery, the discharge date otherwise). None when the version already covers the encounter."""
    vf = version.get("valid_from")
    if not vf:
        return None
    if isinstance(vf, str):
        vf = dt.date.fromisoformat(vf[:10])
    d = ev.get("ob_delivery") or {}
    key = d.get("labor_start_ts") if d.get("csn") == ev["csn"] and d.get("labor_start_ts") else ev["times"].get("discharge")
    key = key or ev["times"].get("admit")
    if not key or key.date() >= vf:
        return None
    vt = version.get("valid_to")
    if vt and isinstance(vt, str):
        vt = dt.date.fromisoformat(vt[:10])
    return (vf - key.date()).days


# --- the run ----------------------------------------------------------------------------------------------------------
def run(csn: str, con=None, *, as_of=None, mode: str = "reproduce", version: str | None = None,
        shift_days: int | None = None, path_a: str = "auto", now: dt.datetime | None = None) -> dict:
    now = now or db.now()
    with db.use(con) as c, refdata.using(c):
        ev = evidence.load(csn, c)
        pins, pinned = {}, None
        if version:
            pinned = rules.get_version(version, c)
            if not pinned:
                raise KeyError(f"unknown version: {version}")
            pins[pinned["family"]] = version
            if pinned["family"] in ("cpt", "pricing_pfs", "em_guideline") and shift_days is None:
                shift_days = auto_shift_days(ev, pinned)
                if pinned["family"] == "cpt":
                    pins.setdefault("pricing_pfs", None)
                    pins.pop("pricing_pfs")
        if shift_days:
            ev = shift(ev, dt.timedelta(days=int(shift_days)))
        as_of_ts = rules.as_of_ts(as_of) if as_of else (original_pricing_time(ev, now) if mode == "reproduce"
                                                         else None)
        service = ev["times"]["service_date"]
        vctx = cl.VersionContext(service, mode, as_of_ts, pins, con=c)
        rv = RuleVersions(service, mode, as_of_ts, c)
        r = _run(ev, vctx, rv, c, path_a, now)
        r.update({"mode": mode, "as_of": as_of_ts, "version": version, "shift_days": shift_days or 0,
                  "pinned": pinned, "now": now})
        return r


def original_pricing_time(ev: dict, now: dt.datetime) -> dt.datetime:
    """When the claim was first priced: the billed DRG's computation time, else the first claim's submission, else the
    discharge; reproduction reads the versions recorded and deployed by then."""
    billed = [evidence.ts(r.get("computed_ts")) for r in ev.get("account_drg") or []
              if r.get("kind") == "billed" and r.get("computed_ts")]
    if billed:
        return min(billed)
    sent = [evidence.ts(c.get("submitted_ts")) for c in ev.get("claims") or [] if c.get("submitted_ts")]
    if sent:
        return min(sent)
    return ev["times"].get("discharge") or now


def _run(ev: dict, vctx, rv: RuleVersions, con, path_a: str, now: dt.datetime) -> dict:
    sigs_all = signals.evaluate_all(ev)
    sigs = [s for s in sigs_all if s.get("met") or s.get("kind") in ("rule_out", "timeliness")]
    spans_b = cb_facts.spans_b(ev)
    spans_a = cb_facts.spans_a(ev) if path_a != "off" else []
    a_status = cb_facts.path_a_status(ev["csn"]) if path_a != "off" else {"available": False, "off": True}
    kw = vctx.refdata_kw()
    ctx = icd.ctx_from_evidence(ev, service_date=vctx.service_date, as_of=kw.get("as_of"), mode=kw.get("mode"), con=con)
    # A visit at an outside hospital (not one of the system's, no CCN here) is evidence for later encounters, not a claim
    # of ours to check.
    outside = not (ev.get("hospital") or {}).get("ccn")
    chart = bool(ev.get("chart_level")) and bool(ev["notes"]) and not outside
    pending = any(n.get("pending_signature") for n in ev["notes"]) and not any(
        n.get("provider_documentation") for n in ev["notes"])
    built_b = icd.build(ev, spans_b, ctx, sigs, include_pending=True) if chart else {"dx": [], "px": [], "dropped": [],
                                                                                      "facts": {}}
    built_a = icd.build(ev, spans_a, ctx, sigs, include_pending=True) if (chart and spans_a) else None
    rec = merge_paths(built_b, built_a)
    all_spans = spans_b + spans_a
    query_list = gaps.query_gaps(ev, all_spans, sigs, rec["dx"]) if chart else []
    billed_dx = [{"code": r["code"], "poa": r.get("poa"), "line": r["line"]} for r in ev["account_dx"]]
    billed_px = [{"code": r["code"], "px_date": r.get("px_date"), "line": r["line"]} for r in ev["account_px"]]
    inpatient = ev.get("setting") in INPATIENT
    res = {"ev": ev, "ctx": ctx, "signals": sigs, "signals_all": sigs_all, "spans_b": spans_b, "spans_a": spans_a,
           "path_a": a_status, "built_b": built_b, "built_a": built_a, "recomputed": rec, "queries": query_list,
           "billed_dx": billed_dx, "billed_px": billed_px, "chart": chart, "pending": pending, "vctx": vctx,
           "findings": [], "checks": [], "records": [], "quality": {}, "pro": {}, "scenarios": [], "rv": rv, "now": now}
    # Facility claim: group and price as billed and as the evidence supports.
    if ev.get("account") and billed_dx:
        if inpatient:
            g_b = cl.group(ev, billed_dx, billed_px, vctx)
            rec_dx = rec["dx"] if chart else billed_dx
            rec_px = rec["px"] if (chart and rec["px"]) else billed_px
            g_r = cl.group(ev, rec_dx, rec_px, vctx) if rec_dx else g_b
            res["grouping"] = {"as_billed": g_b, "recomputed": g_r}
            res["price"] = {"as_billed": cl.price(ev, g_b, vctx), "recomputed": cl.price(ev, g_r, vctx)}
            res["mce"] = {"as_billed": edits.mce(g_b), "recomputed": edits.mce(g_r)}
        res["ch15"] = edits.ch15(rec["dx"] if chart else billed_dx, ev) if inpatient else []
    if chart:
        facility_findings(res)
        query_findings(res)
        payer_policy(res)
        pro_findings(res)
        quality_findings(res)
        status_check(res)
        clinical_checks(res)
        facility_lines_check(res)
        maternity_package_check(res)
    elif con is not None:
        population_records(res, con)
    reprice_and_attribute(res)
    if chart and res.get("grouping"):
        query_scenarios(res)
    finalize(res)
    return res


# What a facility claim comes to if the physician's answer documents the condition (shown beside the query, never in
# dollars_delta). The query is multiple choice, so nothing here frames it as yes or no.
QUERY_SPANS = {"anemia": {"concept": "anemia", "qualifiers": ["acute", "blood_loss"], "text": "Acute blood loss anemia"},
               "malnutrition": {"concept": "malnutrition", "qualifiers": [], "text": "Malnutrition"},
               "hyponatremia": {"concept": "hyponatremia", "qualifiers": [], "text": "Hyponatremia"},
               "encephalopathy": {"concept": "encephalopathy", "qualifiers": ["metabolic"],
                                  "text": "Metabolic encephalopathy"},
               "aki": {"concept": "aki", "qualifiers": [], "text": "Acute kidney injury"},
               "respiratory_failure": {"concept": "respiratory_failure", "qualifiers": ["acute", "hypoxic"],
                                       "text": "Acute hypoxic respiratory failure"}}


def query_scenarios(res: dict) -> None:
    ev = res["ev"]
    vctx = res["vctx"]
    gr = res["grouping"]["recomputed"]
    pr = (res.get("price") or {}).get("recomputed") or {}
    facts = res["recomputed"]["facts"]
    when = ev["times"].get("discharge") or ev["times"].get("admit")

    def synth(concept: str, qualifiers: list[str], text: str, organism: str | None = None) -> dict:
        return {"span_id": f"hypothetical:{concept}", "note_id": None, "concept": concept, "kind": "condition",
                "assertion": "present", "provider_documentation": True, "section": "assessment",
                "qualifiers": qualifiers, "organism": organism, "csn": ev["csn"], "path": "B", "start": 0, "end": 0,
                "text": text, "due_to": [],
                "timing": {"documented_ts": when, "onset": "after_admission" if ev["times"].get("delivery") else "unknown"}}

    for f in res["findings"]:
        q = (f.get("detail") or {}).get("query") or {}
        if f["type"] != "missing_documentation" or f["csn"] != ev["csn"]:
            continue
        if q.get("kind") == "organism":
            key = q.get("organism_key")
            extra = [synth(c, [], c, key) for c in ("sepsis", "pneumonia", "uti", "pyelonephritis") if c in facts]
            documents = f"{_organism_words(key)} as the organism"
        else:
            spec = QUERY_SPANS.get(q.get("concept") or "")
            extra = [synth(spec["concept"], spec["qualifiers"], spec["text"])] if spec else []
            documents = mid_sentence(spec["text"]) if spec else q.get("condition")
        if not extra:
            continue
        built = icd.build(ev, res["spans_b"] + res["spans_a"] + extra, res["ctx"], res["signals"], include_pending=True)
        before = {c["code"] for c in res["recomputed"]["dx"]}
        after = {c["code"] for c in built["dx"]}
        add = [{"code": c["code"], "poa": c.get("poa")} for c in built["dx"] if c["code"] not in before]
        gone = sorted(before - after)
        if not add and not gone:
            continue
        g = cl.group(ev, built["dx"], res["recomputed"]["px"] or res["billed_px"], vctx)
        p = cl.price(ev, g, vctx) if g else None
        if not g or not p or p.get("amount") is None:
            continue
        delta = round(p["amount"] - (pr.get("amount") or 0), 2)
        f["detail"]["if_answered"] = {"add": add, "remove": [{"code": c} for c in gone], "drg": g["drg"],
                                      "title": g.get("drg_title"),
                                      "price": p["amount"], "weight": p.get("weight"), "delta": delta}
        if g["drg"] != gr["drg"]:
            res["scenarios"].append({"id": f"if_answered:{f['finding_id']}", "rule_id": "QUERY-TEMPLATE",
                                     "label": f"If the physician's answer documents {documents}",
                                     "note": "For planning only; the query itself carries no codes or payment.",
                                     "as_billed": _drg_view(gr, pr), "recomputed": _drg_view(g, p), "delta": delta,
                                     "moves_with": [a["code"] for a in add]})
            res["reprice"].append({"scenario": f"if_answered:{f['finding_id']}", "record": "facility_claim",
                                   "drg": g["drg"], "weight": p.get("weight"), "price": p["amount"],
                                   "versions": p.get("versions"), "method": p.get("method")})


def merge_paths(b: dict, a: dict | None) -> dict:
    """The codes the evidence supports: path B's, with path A's added where A found provider documentation B missed.
    Each code lists the paths that support it."""
    dx = [dict(c) for c in b["dx"]]
    px = [dict(p) for p in b["px"]]
    if a:
        have = {c["code"]: c for c in dx}
        for c in a["dx"]:
            if c["code"] in have:
                have[c["code"]]["paths"] = sorted(set(have[c["code"]].get("paths") or ["B"]) | {"A"})
                have[c["code"]]["span_ids"] = list(dict.fromkeys((have[c["code"]].get("span_ids") or []) +
                                                                (c.get("span_ids") or [])))
            else:
                c = dict(c, paths=["A"])
                dx.append(c)
        for i, c in enumerate(dx, start=1):
            c["line"] = c.get("line") or i
        a_codes = {c["code"] for c in a["dx"]}
        for c in dx:
            if c["code"] not in a_codes and "A" not in (c.get("paths") or []):
                c["paths"] = sorted(set(c.get("paths") or ["B"]))
    return {"dx": dx, "px": px, "dropped": b["dropped"] + ((a or {}).get("dropped") or []), "facts": b["facts"],
            "facts_a": (a or {}).get("facts") or {}}


# --- findings helpers ---------------------------------------------------------------------------------------------------
def _finding(res: dict, **kw) -> dict:
    ev = res["ev"]
    f = {"finding_id": None, "csn": ev["csn"], "hsp_account_id": (ev.get("account") or {}).get("hsp_account_id"),
         "module": None, "type": None, "record": None, "code_from": None, "code_to": None, "poa_from": None,
         "poa_to": None, "summary": "", "evidence": [], "rule_versions": [], "paths": {}, "confidence": "high",
         "direction": "neutral", "dollars_delta": None, "dollars_at_risk": None, "scenario": None, "quality": None,
         "status": "open", "appears_ts": None, "detail": {}}
    f.update(kw)
    res["findings"].append(f)
    return f


def _module_for(ev: dict) -> str:
    s = ev.get("setting")
    if s in ("obstetric_inpatient", "newborn"):
        return "births"
    if s == "inpatient":
        return "inpatient"
    if s in ("observation", "emergency", "outpatient_surgery"):
        return "outpatient"
    return "profee"


def _span_evidence(res: dict, span_ids: list[str], kind: str = "provider_statement", limit: int = 4) -> list[dict]:
    by_id = {s["span_id"]: s for s in res["spans_b"] + res["spans_a"]}
    out = []
    for sid in span_ids:
        s = by_id.get(sid)
        if not s:
            continue
        if s.get("transcript_id"):
            out.append({"ref": f"transcript:{s['transcript_id']}#turn:{s['turn']}", "kind": "transcript",
                        "transcript_id": s["transcript_id"], "turn": s["turn"], "quote": s["text"],
                        "start": s["start"], "end": s["end"], "span_id": sid})
        else:
            k = kind
            if s.get("pending_signature") and not s.get("provider_documentation"):
                k = "unsigned_draft"
            elif s.get("csn") and s["csn"] != res["ev"]["csn"]:
                k = "provider_statement_other_encounter"
            elif not s.get("provider_documentation"):
                k = "indicator"
            out.append({"ref": f"note:{s['note_id']}", "kind": k, "note_id": s["note_id"], "quote": s["text"],
                        "assertion": s.get("assertion") or "present", "start": s["start"], "end": s["end"],
                        "span_id": sid, "path": s.get("path")})
        if len(out) >= limit:
            break
    return out


# The statement that supports the specific code, sought first in the signed provider notes: "Acute metabolic
# encephalopathy due to sepsis" is G93.41 where "acute encephalopathy" alone is G93.40, and severe sepsis rests on the
# provider's sepsis with organ dysfunction.
LEAD = {"G9341": r"\bacute metabolic encephalopathy\b", "R6520": r"\bnew organ dysfunction\b|\bsevere sepsis\b"}
# A lead statement that doesn't name what links it takes in the sentence before it (the organ dysfunction belongs to
# the sepsis named just before)
LEAD_NEEDS = {"R6520": r"\bsepsis\b"}
SENTENCE_START = re.compile(r"(?:(?<!\d)\.\s+(?:\d+\.\s+)?|\n\s*(?:\n\s*)?\d+\.\s+|\n\s*\n|^)(?=[A-Z0-9])")
SENTENCE_STOP = re.compile(r"(?<!\d)\.(?=\s|$)|\n\s*\n")
NOTE_RANK = {"progress": 0, "discharge": 1, "hp": 2, "consult": 3, "op": 3, "ed": 4}
STOP = {"of", "the", "and", "with", "without", "unspecified", "other", "due", "to", "in", "or", "not", "elsewhere",
        "classified", "type", "acute", "chronic"}


def _lead_statement(res: dict, code: str) -> list[dict]:
    pat = LEAD.get(code)
    if not pat:
        return []
    notes = sorted((n for n in res["ev"]["notes"] if n.get("provider_documentation") and n.get("signed_ts")),
                   key=lambda n: (NOTE_RANK.get(n.get("kind") or "", 5), n.get("signed_ts")))
    for n in notes:
        text = n.get("text") or ""
        m = re.search(pat, text, re.I)
        if not m:
            continue
        starts = [x.end() for x in SENTENCE_START.finditer(text, 0, m.start() + 1) if x.end() <= m.start()]
        start = starts[-1] if starts else 0
        stop = SENTENCE_STOP.search(text, m.end())
        end = stop.start() + (1 if stop and text[stop.start()] == "." else 0) if stop else len(text)
        need = LEAD_NEEDS.get(code)
        if need and not re.search(need, text[start:end], re.I) and len(starts) >= 2 and \
                re.search(need, text[starts[-2]:start], re.I):
            start = starts[-2]
        quote = text[start:end]
        return [{"ref": f"note:{n['note_id']}", "kind": "provider_statement", "note_id": n["note_id"], "quote": quote,
                 "assertion": "present", "start": start, "end": end, "path": "B"}]
    return []


def _rank_spans(res: dict, span_ids: list[str], code: str) -> list[str]:
    """The spans that name the code's own words first (from a signed provider note, progress notes before the ED note),
    so the finding leads with the statement that supports the specific code."""
    by_id = {s["span_id"]: s for s in res["spans_b"] + res["spans_a"]}
    kinds = {n["note_id"]: n.get("kind") for n in res["ev"]["notes"]}
    label = (refdata.lookup("icd10cm", code, res["vctx"].service_date) or {}).get("label") or ""
    words = {w for w in re.findall(r"[a-z]+", label.lower()) if w not in STOP and len(w) > 2}

    def score(sid: str):
        s_ = by_id.get(sid) or {}
        text = (s_.get("text") or "").lower()
        hit = sum(1 for w in words if w in text)
        return (-hit, NOTE_RANK.get(kinds.get(s_.get("note_id")) or "", 5), sid)

    return sorted(span_ids, key=score)


def _indicator_evidence(inds: list[dict]) -> list[dict]:
    out = []
    for i in inds:
        ref = i.get("ref") or ""
        if ref.startswith("transcript:"):
            out.append({"ref": ref, "kind": "transcript", "quote": i.get("value"), "span_id": i.get("span_id")})
        elif ref.startswith("note:"):
            out.append({"ref": ref, "kind": "indicator", "note_id": ref.split(":", 1)[1].split("#")[0],
                        "quote": i.get("value"), "span_id": i.get("span_id"), "start": i.get("start"), "end": i.get("end")})
        else:
            out.append({"ref": ref, "kind": "indicator", "value": i.get("value")})
    return out


def _transcript_evidence(res: dict, concept: str, limit: int = 2) -> list[dict]:
    """What patients and families said that bears on the condition (indicators only; codes never come from it)."""
    sids = [s["span_id"] for s in res["spans_b"] if s.get("transcript_id") and s.get("concept") == concept
            and s.get("assertion") in ("present", None)]
    return _span_evidence(res, sids[:limit], kind="transcript")


def _decorate_evidence(res: dict) -> None:
    """Labels for indicator rows and the speaker, time and turn for transcript evidence."""
    ev = res["ev"]
    turns = {(t["transcript_id"], tu["turn"]): tu for t in ev.get("transcripts") or [] for tu in t["turns"]}
    for f in res["findings"]:
        for e in f.get("evidence") or []:
            ref = e.get("ref") or ""
            if ref.startswith("transcript:"):
                tid = ref.split(":", 1)[1].split("#")[0]
                turn = e.get("turn")
                if turn is None and "#turn:" in ref:
                    try:
                        turn = int(ref.split("#turn:")[1])
                    except ValueError:
                        turn = None
                tu = turns.get((tid, turn)) or {}
                e.update({"transcript_id": tid, "turn": turn, "ts": tu.get("ts"), "role": tu.get("role"),
                          "label": tu.get("speaker")})
            elif ":" in ref and "@" in ref and "label" not in e:
                table, rest = ref.split(":", 1)
                what = rest.split("@")[0]
                e["label"] = (evidence.VITAL_LABELS.get(what, (None,))[0] if table == "flowsheet" else
                              evidence.LAB_LABELS.get(what) if table == "lab" else what) or what.replace("_", " ")
                e.setdefault("ts", rest.split("@")[1] if "@" in rest else None)


def _signal_evidence(res: dict, concept: str) -> list[dict]:
    out = []
    for s in res["signals"]:
        if s.get("concept") == concept and s.get("met"):
            out += _indicator_evidence(s.get("indicators") or [])
    return out[:4]


def _level(code: str, vctx) -> str | None:
    v = vctx.pick("ccmcc")
    if not v:
        return None
    return db.scalar("SELECT level FROM ref_ccmcc WHERE version_id = ? AND code = ?", [v["version_id"], code],
                     con=vctx.con)


def _cc_detail(code: str, pdx: str | None, res: dict) -> dict | None:
    lvl = _level(code, res["vctx"])
    if not lvl:
        return None
    vctx = res["vctx"]
    v = vctx.pick("ccmcc")
    coll = db.scalar("SELECT collection FROM ref_cc_exclusion WHERE version_id = ? AND code = ?", [v["version_id"], code],
                     con=vctx.con)
    excluded = bool(coll and pdx and db.scalar(
        "SELECT count(*) FROM ref_cc_exclusion_pdx WHERE version_id = ? AND collection = ? AND pdx = ?",
        [v["version_id"], coll, pdx], con=vctx.con))
    table = f"{v.get('label', '').split(' ')[0]} Table {'6I' if lvl == 'MCC' else '6J'}"
    out = {"level": lvl, "pdx_excluded": excluded, "table": table if not excluded else
           f"{v.get('label', '').split(' ')[0]} Table 6K"}
    if excluded:
        out["pdx_collection"] = coll
        out["pdx"] = pdx
        out["note"] = (f"{lvl} excluded with principal {dotted(pdx)} (CC exclusion list, "
                       f"{v.get('label', '').split(' ')[0]} Table 6K)")
    return out


def _appears(res: dict, span_ids: list[str], fallback=None):
    by_id = {s["span_id"]: s for s in res["spans_b"] + res["spans_a"]}
    notes = {n["note_id"]: n for n in res["ev"]["notes"]}
    times = []
    for sid in span_ids:
        s = by_id.get(sid)
        if not s or not s.get("note_id"):
            continue
        n = notes.get(s["note_id"])
        if n:
            times.append(n.get("signed_ts") or n.get("service_from"))
    times = [t for t in times if t]
    return min(times) if times else fallback


# --- facility claim -------------------------------------------------------------------------------------------------------
def facility_findings(res: dict) -> None:
    ev = res["ev"]
    if not ev.get("account") or not res["billed_dx"]:
        return
    inpatient = ev.get("setting") in INPATIENT
    billed = res["billed_dx"]
    rec = [c for c in res["recomputed"]["dx"] if not c.get("pending")]
    if not rec:
        return
    bmap = {c["code"]: c for c in billed}
    rmap = {c["code"]: c for c in rec}
    module = _module_for(ev)
    rv = res["rv"]
    pdx_rec = rec[0]["code"]
    dropped = {d["concept"]: d for d in res["recomputed"]["dropped"]}
    used_rec: set[str] = set()
    replaced: dict[str, dict] = {}
    # 1. billed codes the evidence doesn't support as coded
    for b in billed:
        if b["code"] in rmap:
            continue
        concept = concept_of(b["code"])
        same_cat = next((r for r in rec if r["code"][:3] == b["code"][:3] and r["code"] not in bmap
                         and r["code"] not in used_rec), None)
        chk = refdata.check("icd10cm", b["code"], res["vctx"].service_date, **res["vctx"].refdata_kw())
        if not chk["valid"]:
            tgt = same_cat or next((r for r in rec if concept and r.get("concept") == concept and r["code"] not in bmap),
                                   None)
            if tgt:
                used_rec.add(tgt["code"])
            f = _finding(res, type="invalid_for_date", record="facility_claim", module=module, code_from=b["code"],
                         code_to=(tgt or {}).get("code"), poa_from=b.get("poa"), poa_to=(tgt or {}).get("poa"),
                         direction="neutral", rule_versions=rv.many("CODESET-VALID-DATE"),
                         summary=f"{dotted(b['code'])} isn't valid for a discharge on {res['vctx'].service_date:%m/%d/%Y}"
                                 f" ({chk['reason']})" + (f"; {dotted(tgt['code'])} replaces it." if tgt else "."),
                         evidence=_span_evidence(res, (tgt or {}).get("span_ids") or []))
            f["finding_id"] = fid(ev["csn"], "date", b["code"])
            replaced[b["code"]] = f
            continue
        if same_cat:
            used_rec.add(same_cat["code"])
            bl = (refdata.lookup("icd10cm", b["code"], res["vctx"].service_date) or {}).get("label") or ""
            rl = same_cat.get("label") or ""
            if b["code"].startswith("Z38"):
                f = _finding(res, type="record_mismatch", record="facility_claim", module="births",
                             code_from=b["code"], code_to=same_cat["code"], direction="neutral",
                             rule_versions=rv.many("GL-CH16-Z38"),
                             summary=f"The newborn's claim says {_z38_words(b['code'])} ({dotted(b['code'])}); the "
                                     f"delivery record says {_z38_words(same_cat['code'])}, so it is "
                                     f"{dotted(same_cat['code'])}.",
                             evidence=_delivery_evidence(ev) + _span_evidence(res, same_cat.get("span_ids") or []) +
                             _method_statement(ev))
                f["finding_id"] = fid(ev["csn"], "z38", b["code"], same_cat["code"])
            elif "childbirth" in rl.lower() and "trimester" in bl.lower():
                f = _finding(res, type="invalid_for_setting", record="facility_claim", module=module,
                             code_from=b["code"], code_to=same_cat["code"], poa_from=b.get("poa"),
                             poa_to=same_cat.get("poa"), direction="down",
                             rule_versions=rv.many("GL-CH15-IN-CHILDBIRTH"),
                             summary=f"She delivered during this admission, so the condition takes the in-childbirth "
                                     f"code {dotted(same_cat['code'])}. The billed {dotted(b['code'])} is the "
                                     f"antepartum code for the trimester.",
                             evidence=_span_evidence(res, same_cat.get("span_ids") or []) + _delivery_evidence(ev))
                f["finding_id"] = fid(ev["csn"], "ch15", b["code"], same_cat["code"])
            elif "unspecified" in bl.lower() and "unspecified" not in rl.lower():
                f = _finding(res, type="too_vague", record="facility_claim", module=module, code_from=b["code"],
                             code_to=same_cat["code"], poa_from=b.get("poa"), poa_to=same_cat.get("poa"),
                             direction="up", rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION"),
                             summary=f"The provider documents more than {dotted(b['code'])} says: "
                                     f"{dotted(same_cat['code'])} {mid_sentence(rl)}.",
                             evidence=_span_evidence(res, same_cat.get("span_ids") or []))
                f["finding_id"] = fid(ev["csn"], "vague", b["code"], same_cat["code"])
            else:
                f = _finding(res, type="coded_unsupported", record="facility_claim", module=module,
                             code_from=b["code"], code_to=same_cat["code"], poa_from=b.get("poa"),
                             poa_to=same_cat.get("poa"), direction="down",
                             rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION"),
                             summary=f"The documentation supports {dotted(same_cat['code'])}, not the billed "
                                     f"{dotted(b['code'])}.",
                             evidence=_span_evidence(res, same_cat.get("span_ids") or []))
                f["finding_id"] = fid(ev["csn"], "unsupported", b["code"], same_cat["code"])
            cc = _cc_detail(b["code"], pdx_rec, res)
            cc_to = _cc_detail(same_cat["code"], pdx_rec, res)
            if cc or cc_to:
                f["detail"]["cc_mcc"] = {"from": (cc or {}).get("level"), "to": (cc_to or {}).get("level"),
                                         "table": (cc or cc_to)["table"]}
            replaced[b["code"]] = f
            continue
        d = dropped.get(concept or "")
        if d and d["reason"] == "uncertain_outpatient":
            f = _finding(res, type="invalid_for_setting", record="facility_claim", module="outpatient",
                         code_from=b["code"], direction="down",
                         rule_versions=rv.many("GL-UNCERTAIN-OUTPATIENT", "GL-OUTPATIENT-FIRST-LISTED"),
                         evidence=_span_evidence(res, d.get("span_ids") or [], limit=6))
            f["finding_id"] = fid(ev["csn"], "setting", b["code"])
            f["detail"]["dropped"] = d
            replaced[b["code"]] = f
            continue
        sup = icd.support(res["spans_b"] + res["spans_a"], res["ctx"])
        if concept and concept in sup:
            continue  # documented somewhere by a provider; specificity differences are left to a coder
        if concept in ("outcome_of_delivery", "weeks_of_gestation", "newborn_birth", "immunization", "long_term",
                       "tobacco_former", "bmi"):
            continue
        f = _finding(res, type="coded_unsupported", record="facility_claim", module=module, code_from=b["code"],
                     poa_from=b.get("poa"), direction="down", confidence="medium",
                     rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION"),
                     summary=f"No provider documentation supports {dotted(b['code'])}.")
        f["finding_id"] = fid(ev["csn"], "unsupported", b["code"])
        replaced[b["code"]] = f
    # 2. codes the evidence supports that the claim leaves out
    setting_f = next((f for f in replaced.values() if f["type"] == "invalid_for_setting" and f["module"] == "outpatient"),
                     None)
    for r in rec:
        if r["code"] in bmap or r["code"] in used_rec:
            continue
        if setting_f is not None and not inpatient:
            setting_f["detail"].setdefault("change", {"remove": [setting_f["code_from"]], "add": []})["add"].append(
                r["code"])
            continue
        if not inpatient:
            continue
        cc = _cc_detail(r["code"], pdx_rec, res)
        f = _finding(res, type="documented_not_coded", record="facility_claim", module=module, code_to=r["code"],
                     poa_to=r.get("poa"), direction="up",
                     rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION", r.get("rule_id") or "GL-ADDITIONAL-DIAGNOSES",
                                           "GL-ADDITIONAL-DIAGNOSES", *(["GL-POA"] if r.get("poa") == "N" else [])),
                     evidence=_lead_statement(res, r["code"]) +
                     _span_evidence(res, _rank_spans(res, r.get("span_ids") or [], r["code"]), limit=4) +
                     _signal_evidence(res, r.get("concept") or "") + _transcript_evidence(res, r.get("concept") or ""),
                     paths={"A": "A" in (r.get("paths") or []), "B": "B" in (r.get("paths") or []), "final": False})
        f["finding_id"] = fid(ev["csn"], "dnc", r["code"])
        deciding = r.get("rule_id") if r.get("rule_id") not in (None, "GL-PROVIDER-DOCUMENTATION") else \
            "GL-ADDITIONAL-DIAGNOSES"
        f["detail"]["rule"] = rv.get(deciding) or rv.get("GL-ADDITIONAL-DIAGNOSES")
        if cc:
            f["detail"]["cc_mcc"] = cc
        f["summary"] = _dnc_summary(r, cc, res)
        f["appears_ts"] = _appears(res, r.get("span_ids") or [])
        if len({s.split(":")[0] for s in r.get("span_ids") or []}) < 2 and "A" not in (r.get("paths") or []):
            f["confidence"] = "medium"
    # Outpatient setting change: the new first-listed code
    if setting_f is not None:
        ch = setting_f["detail"].setdefault("change", {"remove": [setting_f["code_from"]], "add": []})
        ch["first_listed"] = pdx_rec
        setting_f["code_to"] = pdx_rec
        setting_f["evidence"] = _with_qualifier(setting_f["evidence"], ev)
        # The signs coded in its place carry their indicators (path B), the SpO2 behind hypoxemia first
        have = {e.get("ref") for e in setting_f["evidence"]}
        for code in [pdx_rec] + list(ch.get("add") or []):
            concept = (next((c for c in rec if c["code"] == code), {}) or {}).get("concept") or ""
            for e in _signal_evidence(res, concept):
                if e.get("ref") not in have:
                    setting_f["evidence"].append(e)
                    have.add(e.get("ref"))
        adds = ", ".join(dotted(c) for c in ch["add"])
        setting_f["summary"] = (f"The physicians wrote \"{_quote_of(setting_f, ev)}\". Emergency and observation claims "
                                f"don't code an uncertain diagnosis, so {dotted(setting_f['code_from'])} comes off the "
                                f"claim and its signs are coded instead, {dotted(pdx_rec)} first" +
                                (f", then {adds}." if adds else "."))
    # 3. principal or first-listed diagnosis
    if inpatient and billed[0]["code"] != pdx_rec:
        bp = billed[0]["code"]
        replaced_pdx = bp in replaced and replaced[bp]["code_to"] == pdx_rec
        if not replaced_pdx:
            f = _finding(res, type="sequencing", record="facility_claim", module=module, code_from=bp, code_to=pdx_rec,
                         direction="neutral", rule_versions=rv.many(rec[0].get("sequenced_by") or "GL-ADDITIONAL-DIAGNOSES"),
                         evidence=_span_evidence(res, (rec[0].get("span_ids") or [])[:1] +
                                                 (rmap.get(bp, {}).get("span_ids") or [])[:1]))
            f["finding_id"] = fid(ev["csn"], "seq", bp, pdx_rec)
            f["summary"] = _seq_summary(bp, pdx_rec, res)
    # 4. present-on-admission indicators
    if inpatient:
        for b in billed:
            r = rmap.get(b["code"])
            if not r or (b.get("poa") or None) == (r.get("poa") or None):
                continue
            if r.get("poa") is None and icd.poa_exempt(b["code"], res["ctx"]):
                continue
            f = _finding(res, type="poa", record="facility_claim", module="quality", code_from=b["code"],
                         code_to=b["code"], poa_from=b.get("poa"), poa_to=r.get("poa"), direction="neutral",
                         rule_versions=rv.many("GL-POA"),
                         evidence=_span_evidence(res, r.get("span_ids") or [], limit=2) +
                         _signal_evidence(res, r.get("concept") or ""))
            f["finding_id"] = fid(ev["csn"], "poa", b["code"])
            order = ev["times"].get("inpatient_order")
            f["summary"] = (f"{_concept_words(r)} developed after the inpatient order"
                            f"{' at ' + order.strftime('%H:%M on %m/%d') if order else ''}, so its present-on-admission "
                            f"flag is {r.get('poa')}." if r.get("poa") == "N" else
                            f"{_concept_words(r)} was present when the inpatient order was written, so its "
                            f"present-on-admission flag is {r.get('poa')}.")
    res["replaced"] = replaced


UNCERTAIN_WORDS = re.compile(r"\b(?:suspected|probable|possible|likely|presumed|questionable|rule out|r/o|consistent "
                             r"with|compatible with|concern for)\b", re.I)


def _with_qualifier(evidence: list[dict], ev: dict) -> list[dict]:
    """Quotes of an uncertain diagnosis keep their qualifier ("suspected community-acquired pneumonia"): a quote that
    starts after the word is widened to include it, and a second copy of the same words is dropped."""
    notes = {n["note_id"]: n for n in ev.get("notes") or []}
    out, seen = [], set()
    for e in evidence:
        e = dict(e)
        n = notes.get(e.get("note_id"))
        if n and e.get("quote") and isinstance(e.get("start"), int) and not UNCERTAIN_WORDS.search(e["quote"]):
            before = n["text"][max(0, e["start"] - 40):e["start"]]
            m = None
            for m in UNCERTAIN_WORDS.finditer(before):
                pass
            if m and not re.search(r"[.\n]", before[m.start():]):
                start = e["start"] - (len(before) - m.start())
                e.update(start=start, quote=n["text"][start:e["end"]])
                e.pop("span_id", None)  # the payload draws the widened span from its note offsets
        if n and e.get("quote") and isinstance(e.get("start"), int) and e["start"] > 0 and \
                n["text"][e["start"] - 1].isalnum() and e["quote"][:1].isalnum():
            # a quote that starts inside a word starts at the word
            start = e["start"]
            while start > 0 and n["text"][start - 1].isalnum():
                start -= 1
            e.update(start=start, quote=n["text"][start:e["end"]])
            e.pop("span_id", None)
        key = (e.get("note_id"), re.sub(r"\s+", " ", (e.get("quote") or "")).strip().lower()) if e.get("quote") else None
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(e)
    return out


def _quote_of(f: dict, ev: dict | None = None) -> str:
    """The provider's words for the finding. For an uncertain diagnosis the qualifier stays in the quote ("suspected
    community-acquired pneumonia"): a quote without it would misstate what was written."""
    evs = [e for e in f.get("evidence") or [] if e.get("quote")]
    hit = next((e for e in evs if UNCERTAIN_WORDS.search(e["quote"])), None)
    e = hit or (evs[0] if evs else None)
    if not e:
        return "the diagnosis"
    q = e["quote"]
    if hit is None and ev is not None and f.get("type") == "invalid_for_setting" and e.get("note_id") is not None:
        note = next((n for n in ev.get("notes") or [] if n.get("note_id") == e["note_id"]), None)
        start = e.get("start")
        if note and isinstance(start, int):
            before = note["text"][max(0, start - 40):start]
            m = None
            for m in UNCERTAIN_WORDS.finditer(before):
                pass
            if m:
                q = before[m.start():] + q
    return re.sub(r"\s+", " ", q).strip().rstrip(".") or "the diagnosis"


def _method_statement(ev: dict) -> list[dict]:
    """The newborn's own note saying how she was born."""
    for n in ev["notes"]:
        if not n.get("provider_documentation"):
            continue
        m = re.search(r"[^.\n]*\b(?:born|delivered)\b[^.\n]*\b(?:cesarean|vaginal(?:ly)?)\b[^.\n]*", n["text"], re.I)
        if m:
            return [{"ref": f"note:{n['note_id']}", "kind": "provider_statement", "note_id": n["note_id"],
                     "quote": m.group(0).strip(), "assertion": "present",
                     "start": m.start() + (len(m.group(0)) - len(m.group(0).lstrip())), "end": m.end()}]
    return []


def _z38_words(code: str) -> str:
    return "born by cesarean" if code.endswith("1") else "delivered vaginally"


def _delivery_evidence(ev: dict) -> list[dict]:
    d = ev.get("ob_delivery") or {}
    if not d:
        return []
    return [{"ref": f"ob_delivery:{d.get('csn')}", "kind": "indicator",
             "value": f"{(d.get('method') or '').replace('_', ' ')} {d['delivery_ts']:%m/%d/%Y %H:%M}"
             if d.get("delivery_ts") else (d.get("method") or "")}]


def _concept_words(c: dict) -> str:
    lab = (c.get("label") or c["code"]).split(",")[0]
    return lab[:1].upper() + lab[1:] if lab else c["code"]


def _dnc_summary(r: dict, cc: dict | None, res: dict) -> str:
    notes = sorted({s.split(":")[0] for s in r.get("span_ids") or []})
    kinds = {n["note_id"]: n for n in res["ev"]["notes"]}
    where = ", ".join(sorted({mid_sentence((kinds[n].get("title") or "note").split(",")[0]) for n in notes
                              if n in kinds}, key=str.lower))
    lab = mid_sentence(r.get("label") or "")
    head = f"The provider notes ({where}) document {lab} ({dotted(r['code'])}); the final codes leave it out."
    if not cc:
        return head
    if cc.get("pdx_excluded"):
        return head + f" It is on the {cc['level']} list but excluded with the principal diagnosis, so it doesn't count."
    return head + f" It is a{'n' if cc['level'] == 'MCC' else ''} {cc['level']}."


def _seq_summary(bp: str, rp: str, res: dict) -> str:
    if res["ev"].get("ob_delivery") and (res["ev"]["ob_delivery"] or {}).get("csn") == res["ev"]["csn"]:
        return (f"She was admitted for the condition coded {dotted(rp)}; {dotted(bp)} came later in labor. The condition "
                f"that prompted the admission is the principal diagnosis, and {dotted(bp)} becomes a secondary code.")
    return f"The condition chiefly responsible for the stay is {dotted(rp)}, not {dotted(bp)}."


# --- queries ----------------------------------------------------------------------------------------------------------
def query_findings(res: dict) -> None:
    ev = res["ev"]
    rv = res["rv"]
    clinic = ev.get("setting") == "clinic"
    for q in res["queries"]:
        if q.get("kind") == "transcript":
            transcript_query(res, q)
            continue
        if q["concept"] == "organism":
            codes = q.get("codes") or []
            billed = {c["code"]: c for c in res["billed_dx"]}
            src = next((c for c in codes if c.startswith(("A40", "A41")) and c in billed), codes[0] if codes else None)
            f = _finding(res, type="missing_documentation", record="facility_claim" if ev.get("account") else "pro_claim",
                         module=_module_for(ev), code_from=src, poa_from=(billed.get(src) or {}).get("poa"),
                         poa_to=(billed.get(src) or {}).get("poa"), direction="neutral",
                         rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION", "QUERY-TEMPLATE"),
                         evidence=_indicator_evidence(q["indicators"]))
            org = _organism_words(q.get("organism"))
            f["summary"] = (f"A culture grew {_organism_words(q.get('organism'))}; the provider reviewed it and never "
                            f"named the organism, so the {q['condition'].replace('organism of the ', '')} codes stay "
                            f"unspecified. A query asks for the organism.")
            f["finding_id"] = fid(ev["csn"], "query", "organism")
            f["detail"]["query"] = {"condition": q["condition"], "kind": "organism", "organism": org,
                                    "organism_key": q.get("organism"), "codes": codes}
            f["appears_ts"] = q.get("ts")
            continue
        record = "pro_claim" if clinic else ("facility_claim" if ev.get("account") else "pro_claim")
        f = _finding(res, type="missing_documentation", record=record, module="profee" if clinic else _module_for(ev),
                     direction="neutral", rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION", "QUERY-TEMPLATE",
                                                                q.get("rule_id")),
                     evidence=_indicator_evidence(q["indicators"]) + [
                         {"ref": f"note:{s['note_id']}", "kind": "unsigned_draft" if res["pending"] else "provider_statement",
                          "note_id": s["note_id"], "quote": s["text"], "start": s["start"], "end": s["end"],
                          "span_id": s["span_id"], "assertion": "absent"} for s in q.get("conflicting") or []])
        f["finding_id"] = fid(ev["csn"], "query", q["concept"])
        f["detail"]["query"] = {"condition": q["condition"], "kind": q["kind"], "concept": q["concept"]}
        f["summary"] = _query_summary(q, res)
        f["appears_ts"] = q.get("ts")
        if hasattr(f["appears_ts"], "isoformat") is False and isinstance(f["appears_ts"], str):
            f["appears_ts"] = dt.datetime.fromisoformat(f["appears_ts"][:19])
    # No queries for a clean chart.


TOPICS = {"tobacco_use": "tobacco use", "dementia": "dementia"}


def transcript_query(res: dict, q: dict) -> None:
    """A codable fact the visit's recording states and its signed notes leave out or record differently
    (ccc.codebuilder.recording): a compliant query to the physician who heard it, citing the recorded turns as clinical
    indicators, what the signed notes say, the medication orders that bear on it and the rules. The codes an answer would
    support (detail.if_answered) wait for that answer; nothing here changes a claim."""
    ev, rv = res["ev"], res["rv"]
    on = res["vctx"].service_date
    clinic = ev.get("setting") == "clinic"
    record = "pro_claim" if clinic or not ev.get("account") else "facility_claim"
    add, remove = list(q["codes"]["add"]), list(q["codes"]["remove"])
    note, to = q["note"], q.get("to") or {}
    evid: list[dict] = []
    for i in q["indicators"]:
        if str(i.get("ref") or "").startswith("transcript:"):
            evid.append({"ref": i["ref"], "kind": "transcript", "quote": i["value"], "transcript_id": i["transcript_id"],
                         "turn": i["turn"], "ts": i.get("ts"), "role": i.get("role"), "speaker": i.get("speaker"),
                         "relation": _relation(i.get("speaker")), "says": i.get("says"), "indicator": True})
    words = {"tobacco_use": note.get("says"), "dementia": "Memory deficit; no dementia diagnosis"}.get(q["concept"])
    for st in note.get("statements") or []:
        evid.append({"ref": f"note:{st['note_id']}", "kind": "provider_statement", "note_id": st["note_id"],
                     "quote": st["text"], "start": st["start"], "end": st["end"], "label": words,
                     "assertion": "present" if q["concept"] == "tobacco_use" else "absent", "lead": False})
    for st in note.get("medication_lists") or []:
        evid.append({"ref": f"note:{st['note_id']}", "kind": "provider_statement", "note_id": st["note_id"],
                     "quote": st["text"], "start": st["start"], "end": st["end"], "lead": False,
                     "label": f"Medication list, without {(q['orders'] or [{}])[0].get('medicine') or 'the medicine'}"})
    for o in q.get("orders") or []:
        evid.append({"ref": o["ref"], "kind": "indicator", "value": o["value"], "order_id": o.get("order_id"),
                     "order_csn": o.get("csn"), "ts": o["ts"], "label": f"{o['medicine'].capitalize()} prescription",
                     "text": (o.get("clarity") or {}).get("note"), "clarity": o.get("clarity")})
    hcc_rules, hcc = [], None
    if (ev.get("payer") or {}).get("kind") == "medicare_advantage":
        for c in add:
            try:
                h = refdata.hcc_for(c, on)
            except Exception:  # noqa: BLE001 - no HCC tables in a small test database
                h = None
            pay = [x for x in (h or {}).get("hccs") or [] if x.get("in_payment_model", True)]
            if pay:
                hcc = {"code": c, "hcc": pay[0]["hcc"], "label": pay[0].get("label"), "version_id": h["version_id"],
                       "version_label": h.get("version_label"), "payment_year": h.get("payment_year"),
                       "factor": pay[0].get("factor_community_nondual_aged")}
                try:
                    url = (refdata.version_for("hcc", on) or {}).get("source_url")
                except Exception:  # noqa: BLE001
                    url = None
                hcc_rules = [{**r, "citation": f"{r.get('citation') or ''}. {url}".lstrip(". ") if url else r.get("citation")}
                             for r in rv.many("HCC-V28")]
                evid.append({"ref": f"code_set:{h['version_id']}#{c}", "kind": "record",
                             "label": f"CMS-HCC {h['model']} mapping, payment year {h.get('payment_year')}",
                             "value": f"{dotted(c)} maps to HCC {pay[0]['hcc']} ({pay[0].get('label')})",
                             "text": f"Diagnoses from {on.year} dates of service count toward payment year "
                                     f"{h.get('payment_year')}", "url": url})
                break
    f = _finding(res, type="missing_documentation", record=record, module="profee" if clinic else _module_for(ev),
                 code_from=remove[0] if remove else None, direction="neutral", confidence="medium",
                 rule_versions=rv.many("GL-PROVIDER-DOCUMENTATION", "QUERY-TEMPLATE") + hcc_rules, evidence=evid)
    f["finding_id"] = fid(ev["csn"], "query", q["concept"])
    topic = TOPICS.get(q["concept"], q["condition"])
    f["detail"]["topic"] = "transcript"
    f["detail"]["query"] = {"condition": q["condition"], "kind": "transcript", "concept": q["concept"], "topic": topic,
                            "said": q["said"], "said_quote": q.get("said_quote"), "note_state": note.get("state"),
                            "note_says": note.get("says"), "notes_searched": note.get("searched") or [],
                            "coded": q.get("coded") or [], "codes": {"add": add, "remove": remove}, "to": to,
                            "recording": {"transcript_id": evid[0]["transcript_id"] if evid else None,
                                          "turns": [e["turn"] for e in evid if e.get("kind") == "transcript"]}}
    f["detail"]["note_says"] = note.get("says")
    f["detail"]["notes_searched"] = note.get("searched") or []
    f["detail"]["if_answered"] = {"add": [{"code": c, "poa": None} for c in add], "remove": [{"code": c} for c in remove],
                                  "note": "For planning only; the query itself carries no codes."}
    if hcc:
        f["detail"]["hcc"] = hcc
    f["summary"] = _transcript_summary(q, ev, record)
    f["detail"]["query"]["who"], f["detail"]["query"]["said_words"] = _said(q, ev)
    signed = [n.get("signed_ts") for n in ev["notes"] if n["note_id"] in set(note.get("searched") or []) |
              {st["note_id"] for st in note.get("statements") or []} and n.get("signed_ts")]
    f["appears_ts"] = max(signed) if signed else q.get("ts")


def _relation(speaker: str | None) -> str | None:
    m = re.search(r"\(([a-z ]+)\)\s*$", speaker or "")
    return m.group(1) if m else None


def _said(q: dict, ev: dict) -> tuple[str, str]:
    """Who said it in the recording ("her daughter", "Bret") and what, in plain words."""
    first = str((ev.get("patient") or {}).get("name") or "").split()[:1]
    pron = "his" if str((ev.get("patient") or {}).get("sex") or ev.get("sex")) == "M" else "her"
    stmt = next((i for i in q["indicators"] if i.get("says") == "statement"), {})
    rel = _relation(stmt.get("speaker"))
    who = f"{pron} {rel}" if stmt.get("role") == "family" and rel else (first[0] if first else "the patient")
    if q["concept"] == "dementia":
        fx = q.get("facts") or {}
        kind = {"vascular": "vascular dementia", "multi-infarct": "multi-infarct dementia",
                "alzheimer": "Alzheimer's dementia"}.get(fx.get("type") or "", "dementia")
        said = (f"a {fx['clinician']} diagnosed {kind}" if fx.get("clinician") and fx["clinician"] != "memory clinic"
                else f"she was diagnosed with {kind}") + (f" from {fx['cause']}" if fx.get("cause") else "") + \
            (f" {fx['when']}" if fx.get("when") else "") + (f" and started {fx['medicine']}" if fx.get("medicine") else "")
        return who, said
    he = "he" if pron == "his" else "she"
    return who, f"{he} {q.get('said') or 'smokes now'}"


def _transcript_summary(q: dict, ev: dict, record: str) -> str:
    """Plain words: what was said in the recorded visit, what the signed notes say, and who the question goes to."""
    first = str((ev.get("patient") or {}).get("name") or "").split()[:1]
    pron = "his" if str((ev.get("patient") or {}).get("sex") or ev.get("sex")) == "M" else "her"
    stmt = next((i for i in q["indicators"] if i.get("says") == "statement"), {})
    t0 = stmt.get("ts")
    when = f" on {t0.day} {t0:%B}" if hasattr(t0, "day") else ""
    rel = _relation(stmt.get("speaker"))
    who = f"{pron} {rel}" if stmt.get("role") == "family" and rel else (first[0] if first else "the patient")
    visit = "ED visit" if ev.get("setting") in ("observation", "emergency") else "visit"
    to = q.get("to") or {}
    doc = explain._who({"name": to.get("name"), "credential": to.get("credential")}) or "the physician"
    note = q["note"]
    if q["concept"] == "tobacco_use":
        asked = any(i.get("says") == "question" for i in q["indicators"])
        coded = ", and the claim carries " + ", ".join(dotted(c) for c in q.get("coded") or []) if q.get("coded") else ""
        return (f"In the recorded {visit}{when}, {'asked about smoking, ' if asked else ''}{who} says "
                f"\u201c{q.get('said_quote')}\u201d The signed {'visit ' if visit == 'visit' else ''}note says "
                f"{mid_sentence(note.get('says') or 'nothing about tobacco')}{coded}. Codes come only from the signed "
                f"note, so a question goes to {doc}.")
    if q["concept"] == "dementia":
        o = (q.get("orders") or [{}])[0]
        od = o.get("ts")
        rx = (f", and a {o['medicine']} prescription from {od:%B} is on {pron} medication list" if o.get("medicine")
              and hasattr(od, "month") else "")
        said = _said(q, ev)[1]
        return (f"In the recorded {visit}{when}, {who} says {said}{rx}. The signed notes record a memory deficit only, "
                f"with no dementia diagnosis. Codes come only from the signed notes, so a question goes to {doc}.")
    return f"The recording and the signed notes differ on {q['condition']}, so a compliant query goes to {doc}."


def _organism_words(key: str | None) -> str:
    return {"streptococcus_pneumoniae": "Streptococcus pneumoniae", "e_coli": "Escherichia coli",
            "mrsa": "MRSA", "mssa": "Staphylococcus aureus", "klebsiella": "Klebsiella",
            "pseudomonas": "Pseudomonas", "haemophilus": "Haemophilus influenzae",
            "group_b_strep": "group B streptococcus", "enterococcus": "Enterococcus"}.get(key or "", "an organism")


def _query_summary(q: dict, res: dict) -> str:
    c = q["concept"]
    ev = res["ev"]
    src = "the recording" if any(i["ref"].startswith("transcript:") for i in q["indicators"]) else "the record"
    pend = res["pending"]
    who = (ev.get("attending") or {}).get("name") or "the physician"
    if c == "ckd":
        return (f"{src[:1].upper() + src[1:]} and the eGFR results point to chronic kidney disease that the "
                f"{'draft' if pend else 'signed'} assessment doesn't list. Codes come only from the signed note, so a "
                f"question goes to {who}" + (" while the note is open." if pend else "."))
    if c == "heart_failure":
        return (f"The recording has swelling and breathlessness, and tests were ordered, while the "
                f"{'draft' if pend else 'signed'} note says the opposite. A question asks {who} to review the note.")
    if c == "anemia":
        drop = next((s for s in res["signals"] if s["rule_id"] == "SIG-ABLA"), {})
        cr = drop.get("criteria") or {}
        return (f"Hemoglobin fell {cr.get('drop', '')} g/dL after the blood loss" +
                (", and she received red cells" if cr.get("transfused") else "") +
                f". No provider names a diagnosis for it, so a multiple-choice query goes to {who}.")
    return f"The indicators point to {q['condition']} with no provider statement, so a compliant query goes to {who}."


# --- payer policies ----------------------------------------------------------------------------------------------------
def payer_policy(res: dict) -> None:
    ev = res["ev"]
    if ev.get("setting") not in ("inpatient",) or not ev.get("account"):
        return
    billed = res["billed_dx"]
    if not any(c["code"].startswith(SEPSIS_PREFIX) for c in billed):
        return
    vctx = res["vctx"]
    pols = edits.payer_policies(ev, vctx.service_date, con=vctx.con, as_of=vctx.as_of, mode=vctx.mode)
    pol = next((p for p in pols if (p.get("body") or {}).get("sofa_rise_min")), None)
    if not pol:
        return
    if (ev.get("age") or 0) < int((pol.get("body") or {}).get("min_age") or 0):
        return
    sources = {f for f in res["recomputed"]["facts"] if f in ("pneumonia", "uti", "pyelonephritis")}
    chk = edits.sepsis3(ev, pol, res["recomputed"]["dx"], sources)
    res["checks"].append(chk)
    # What the stay comes to if the plan removed sepsis, billed and with the documented corrections.
    def without_sepsis(dx):
        rest = [dict(c) for c in dx if not c["code"].startswith(SEPSIS_PREFIX)]
        return rest

    b_dx, r_dx = without_sepsis(billed), without_sepsis(res["recomputed"]["dx"])
    if not b_dx:
        return
    g1 = cl.group(ev, b_dx, res["billed_px"], vctx)
    g2 = cl.group(ev, r_dx, res["recomputed"]["px"] or res["billed_px"], vctx)
    p1, p2 = cl.price(ev, g1, vctx), cl.price(ev, g2, vctx)
    if not (p1 and p2) or p1.get("amount") is None or p2.get("amount") is None:
        return
    at_risk = round(p2["amount"] - p1["amount"], 2)
    movers = [s["code"] for s in (g2.get("sdx") or []) if s.get("affects_drg") in ("BOTH", "INITIAL", "FINAL")
              and s.get("severity_final") in ("MCC", "CC")]
    steps, views = _attribute_steps(res, b_dx, r_dx, g1, p1, g2, p2)
    sc = {"id": "payer_policy", "rule_id": pol["rule_id"], "label": "If the plan removes sepsis on review",
          "note": f"If the plan removed sepsis, {dotted(b_dx[0]['code'])} would become the principal diagnosis.",
          "rule": chk["rule_versions"][0], "check_id": chk["check_id"], "result": chk["result"],
          "as_billed": _drg_view(g1, p1), "recomputed": _drg_view(g2, p2), "delta": at_risk, "moves_with": movers,
          "attribution": steps,
          "attribution_note": ("Codes added one at a time from the claim without sepsis, CCs before MCCs; each finding "
                               "carries the change it makes, and the shares add up to the difference.")}
    chk["if_denied"] = {"note": sc["note"], "as_billed": sc["as_billed"], **views,
                        "with_corrections": sc["recomputed"], "difference": at_risk, "attribution": steps}
    res["scenarios"].append(sc)
    payer_name = (ev.get("payer") or {}).get("name") or "the payer"
    policy = (pol.get("body") or {}).get("policy") or pol["rule_id"]
    for st in steps:
        f = next((x for x in res["findings"] if x["finding_id"] == st["finding_id"]), None)
        if f is None or not st["dollars"]:
            continue
        f["dollars_at_risk"] = st["dollars"]
        before = (f" and to DRG {st['from_drg']} with the codes added before this one"
                  if st["from_drg"] != g1["drg"] else "")
        f["scenario"] = (f"If {payer_name} removed sepsis under {policy}, the stay would group to DRG {g1['drg']} as "
                         f"billed{before}; adding {dotted(st['code'])} moves it to DRG {st['to_drg']} "
                         f"(+{money(st['dollars'])}). With every documented code it reaches DRG {g2['drg']}, "
                         f"{money(at_risk)} above DRG {g1['drg']}.")
        f["detail"]["scenario_rule"] = chk["rule_versions"][0]
    if chk["result"] == "does_not_meet":
        code = next(c["code"] for c in billed if c["code"].startswith(SEPSIS_PREFIX))
        f = _finding(res, type="coded_unsupported", record="facility_claim", module="denials", code_from=code,
                     direction="down", confidence="medium", rule_versions=chk["rule_versions"],
                     summary=f"Sepsis is documented, but the record doesn't meet the plan's Sepsis-3 criteria: "
                             f"{chk['summary']} The claim is at risk on review.", evidence=_signal_evidence(res, "sepsis"))
        f["finding_id"] = fid(ev["csn"], "payer", pol["rule_id"])
        f["dollars_at_risk"] = round(p1["amount"] - (res["price"]["as_billed"] or {}).get("amount", 0), 2)


SEVERITY_RANK = {"CC": 1, "MCC": 2}


def _attribute_steps(res: dict, b_dx: list[dict], r_dx: list[dict], g1, p1, g2, p2) -> tuple[list[dict], dict]:
    """The at-risk difference split by finding: starting from the claim without sepsis, add each documented code
    (CCs, then MCCs, then the rest) and regroup; a finding's share is the price change its code makes. Intermediate
    groupings are returned as with_<code>_only views (the first step), for the check's if_denied block."""
    ev, vctx = res["ev"], res["vctx"]
    sev = {s["code"]: s.get("severity_final") or s.get("severity") for s in (g2.get("sdx") or [])}
    adds = [f for f in res["findings"] if f["type"] == "documented_not_coded" and f.get("code_to")
            and f["record"] == "facility_claim"]
    def rank(f):
        r = SEVERITY_RANK.get(sev.get(f["code_to"]), 0)
        return (r == 0, r)  # CCs, then MCCs, then codes that are neither

    adds.sort(key=rank)
    in_claim = {c["code"] for c in r_dx}
    cur_dx, cur_g, cur_p = [dict(c) for c in b_dx], g1, p1
    steps, views = [], {}
    for f in adds:
        code = f["code_to"]
        if code not in in_claim:
            steps.append({"finding_id": f["finding_id"], "code": code, "from_drg": cur_g["drg"], "to_drg": cur_g["drg"],
                          "dollars": 0.0, "effect": "leaves the claim with the sepsis code"})
            continue
        if sev.get(code) not in SEVERITY_RANK:
            steps.append({"finding_id": f["finding_id"], "code": code, "from_drg": cur_g["drg"], "to_drg": cur_g["drg"],
                          "dollars": 0.0, "effect": "neither CC nor MCC"})
            continue
        nxt_dx = cur_dx + [{"code": code, "poa": f.get("poa_to") or "Y"}]
        g = cl.group(ev, nxt_dx, res["recomputed"]["px"] or res["billed_px"], vctx)
        p = cl.price(ev, g, vctx)
        if not (g and p) or p.get("amount") is None:
            continue
        delta = round(p["amount"] - cur_p["amount"], 2)
        steps.append({"finding_id": f["finding_id"], "code": code, "from_drg": cur_g["drg"], "to_drg": g["drg"],
                      "dollars": delta, "effect": (f"{sev.get(code)}: {cur_g['drg']} to {g['drg']}" if g["drg"] !=
                                                   cur_g["drg"] else f"{sev.get(code)}, no change from {g['drg']}")})
        if not views and g["drg"] != g2["drg"]:
            views[f"with_{code.lower()}_only"] = _drg_view(g, p)
        cur_dx, cur_g, cur_p = nxt_dx, g, p
    # Whatever the stepwise path leaves (sequencing or other changes) goes to the last finding that moved the price
    rest = round(p2["amount"] - cur_p["amount"], 2)
    if rest and steps:
        last = next((st for st in reversed(steps) if st["dollars"]), steps[-1])
        last["dollars"] = round(last["dollars"] + rest, 2)
    order = {"leaves the claim with the sepsis code": 2, "neither CC nor MCC": 1}
    steps.sort(key=lambda st: (order.get(st["effect"], 0), 0))
    return steps, views


def _drg_view(g: dict | None, p: dict | None) -> dict:
    if not g:
        return {"drg": "", "title": "", "weight": 0, "price": 0, "version_id": ""}
    from .payload import base_rate, method_text  # noqa: PLC0415

    raw = g.get("drg_title") or (p or {}).get("drg_title") or ""
    return {"drg": g["drg"], "title": cl.sentence_case(raw), "title_cms": raw,
            "weight": (p or {}).get("weight") or 0, "price": (p or {}).get("amount") or 0,
            "version_id": cl.weight_version_id(p) or "", "mdc": g.get("mdc"), "grouper": g.get("grouper_run"),
            "grouper_version": g.get("version"), "weight_status": "loaded" if (p or {}).get("weight") else "missing",
            "base_rate": base_rate(p), "method": method_text(p, None)}


# --- professional claims -------------------------------------------------------------------------------------------------
def pro_findings(res: dict) -> None:
    ev = res["ev"]
    rv = res["rv"]
    charges = ev.get("pro_charges") or []
    if not charges:
        return
    changes: dict[str, list[dict]] = {}
    levels = []
    hospital: dict[str, list[dict]] = {}
    for ch in charges:
        fam = profee.family_for(ch["code"])
        if not fam:
            continue
        note = _provider_note(ev, ch)
        if not note:
            continue
        if fam in profee.HOSPITAL_FAMILIES or fam == "discharge":
            hospital.setdefault(_claim_of(ev, ch["charge_id"]), []).append(_hospital_line(ch, note, fam))
            continue
        setting = "emergency" if fam == "emergency" else "office"
        cc = profee.critical_care(note["text"]) if fam == "emergency" and note.get("signed_ts") and \
            not note.get("pending_signature") else None
        if cc and ch["code"] != cc["code"]:
            # Critical care time the physician states (30 minutes or more) is reported as critical care in place of
            # the emergency visit level
            f = _finding(res, type="level", record="pro_claim", module="profee", hsp_account_id=None,
                         code_from=ch["code"], code_to=cc["code"], direction="up", confidence="high",
                         rule_versions=rv.many("EM-CRITICAL-CARE"), evidence=_critical_care_evidence(ev, note, cc, ch))
            f["finding_id"] = fid(ev["csn"], "level", ch["charge_id"])
            f["summary"] = _critical_care_summary(ev, note, cc, ch)
            f["detail"].update({"critical_care": {k: cc[k] for k in ("code", "minutes", "add_on", "quote")},
                                "charge_id": ch["charge_id"]})
            f["appears_ts"] = note.get("signed_ts") or note.get("service_from")
            changes.setdefault(ch["charge_id"], []).append({"replace": cc["code"], "finding": f})
            # the visit's decision making stays on view beside the time that replaces it
            levels.append({"charge_id": ch["charge_id"], "billed": ch["code"], "computed": cc["code"],
                           "mdm": {**profee.mdm(note["text"], setting), "rule": "EM-CRITICAL-CARE"},
                           "critical_care": {k: cc[k] for k in ("code", "minutes", "quote", "start", "end")},
                           "note_id": note["note_id"], "family": fam, "prov_id": ch.get("prov_id"), "pending": False})
            continue
        visit_orders = [o for o in ev.get("orders") or [] if setting == "office" and o.get("ts") and ch.get("dos")
                        and o["ts"].date() == ch["dos"]]
        m = profee.mdm(note["text"], setting, new_patient=fam == "office_new", orders=visit_orders)
        code = profee.level_code(m["result"], fam)
        levels.append({"charge_id": ch["charge_id"], "billed": ch["code"], "computed": code, "mdm": m,
                       "note_id": note["note_id"], "family": fam, "prov_id": ch.get("prov_id"),
                       "pending": bool(note.get("pending_signature") and not note.get("provider_documentation"))})
        alt = m.get("alternative") or {}
        if code and code != ch["code"] and alt.get("result") and profee.level_code(alt["result"], fam) == ch["code"]:
            # Debatable: the billed level holds if the problem counts as high. A coder reviews it; no correction or
            # recovery is asserted.
            f = _finding(res, type="level_review", record="pro_claim", module="emergency" if fam == "emergency" else
                         "profee", hsp_account_id=None, code_from=ch["code"], direction="neutral", confidence="low",
                         rule_versions=rv.many("EM-MDM-ED" if fam == "emergency" else "EM-MDM-OFFICE"),
                         evidence=_mdm_evidence(note, m))
            f["finding_id"] = fid(ev["csn"], "level", ch["charge_id"])
            f["summary"] = (f"The visit level {ch['code']} needs a coder's review: risk is {m['risk']['level']} "
                            f"({m['risk']['basis']}) and data {m['data']['level']}; the problem is "
                            f"{m['problems']['level']} as {m['problems']['basis']}, or high as {alt['basis']}. "
                            f"High supports {ch['code']}; moderate supports {code}.")
            claim = _claim_of(ev, ch["charge_id"])
            f["detail"].update({"mdm": m, "charge_id": ch["charge_id"], "review": {"if_high": ch["code"],
                                                                                   "if_moderate": code}})
            if claim != "pended":
                f["detail"]["claim_id"] = claim
            f["appears_ts"] = note.get("signed_ts") or note.get("service_from")
            continue
        if code and code != ch["code"]:
            down = profee.LEVELS.index(profee.CODE_LEVEL[code]) < profee.LEVELS.index(profee.CODE_LEVEL[ch["code"]])
            f = _finding(res, type="level", record="pro_claim", module="emergency" if fam == "emergency" else "profee",
                         hsp_account_id=None, code_from=ch["code"], code_to=code, direction="down" if down else "up",
                         confidence="medium", rule_versions=rv.many("EM-MDM-ED" if fam == "emergency" else "EM-MDM-OFFICE"),
                         evidence=_mdm_evidence(note, m))
            f["finding_id"] = fid(ev["csn"], "level", ch["charge_id"])
            f["summary"] = (f"The visit was billed at {profee.CODE_LEVEL[ch['code']]} decision making ({ch['code']}); the "
                            f"note supports {m['result']} ({code}): problems {m['problems']['level']}, data "
                            f"{m['data']['level']}, risk {m['risk']['level']}. Two of the three decide.")
            f["detail"].update({"mdm": m, "charge_id": ch["charge_id"]})
            f["appears_ts"] = note.get("signed_ts") or note.get("service_from")
            changes.setdefault(ch["charge_id"], []).append({"replace": code, "finding": f})
        elif code:
            addon = [c["code"] for c in charges if c.get("code") == "G2211" and c.get("dos") == ch.get("dos")]
            sh = m.get("short") or {}
            prob = sh.get("problems") or ""
            prob = prob[:1].lower() + prob[1:] if prob[:2].istitle() else prob
            summary = (f"{ch['code']} is supported by {m['result']} decision making ({prob}; {sh.get('data')}; "
                       f"{sh.get('risk')})." if sh else
                       f"{ch['code']} is supported by {m['result']} decision making.")
            g2211 = _g2211_basis(ev, fam, note) if addon else None
            if addon:
                summary += " " + g2211["sentence"]
            res["checks"].append({"check_id": f"k-{ev['csn']}-em-{ch['charge_id'].lower()}", "module": "profee",
                                  "kind": "em_level", "result": "supported" if not g2211 or g2211["ok"] else "review",
                                  "summary": summary,
                                  "detail": {"problems": f"{m['problems']['level']}: {m['problems']['basis']}",
                                             "data": f"{m['data']['level']}: {m['data']['basis']}",
                                             "risk": f"{m['risk']['level']}: {m['risk']['basis']}",
                                             "result": m["result"], "billed": [ch["code"]] + addon,
                                             **({"g2211_basis": g2211["basis"]} if g2211 else {}),
                                             "pricing_reference": _pricing_reference([ch["code"]] + addon, ch, ev,
                                                                                     res["vctx"].con,
                                                                                     res["vctx"].pricing_ctx())},
                                  "rule_versions": rv.many("EM-MDM-ED" if fam == "emergency" else "EM-MDM-OFFICE")})
    for e in edits.ncci(charges) + edits.units(charges):
        f = _finding(res, type="edit_failure", record="pro_claim", module="profee", hsp_account_id=None,
                     code_from=e["code"], direction="down", rule_versions=rv.many(e["rule_id"]),
                     evidence=_procedure_evidence(ev, e))
        f["finding_id"] = fid(ev["csn"], "edit", e["rule_id"], e.get("charge_id"))
        mods = "-".join(e.get("modifiers") or [])
        f["summary"] = (f"The chondroplasty was performed and documented, and it is included in {e['against']} on the "
                        f"same knee, so {e['code']}{('-' + mods) if mods else ''} isn't separately payable"
                        + (" (modifier 59 doesn't apply to the same knee)" if e.get("modifier_ignored") else "")
                        + " and the line comes off.") if e["rule_id"] == "NCCI-CH4-E6" else \
            (f"{_edit_message(e)}, so " + ("the line comes off." if e.get("action") == "remove" else
                                           "its units go to 1." if e.get("action") == "reduce to 1" else
                                           "the line is corrected."))
        f["detail"].update({"edit": e, "charge_id": e.get("charge_id"), "edit_message": _edit_message(e)})
        f["appears_ts"] = next((n.get("signed_ts") for n in ev["notes"] if n.get("kind") == "op"), None)
        changes.setdefault(e.get("charge_id"), []).append({"remove": True, "finding": f})
    for claim_id, lines in hospital.items():
        res["checks"].append(_hospital_check(res, claim_id, lines))
    res["pro"] = {"levels": levels, "changes": changes}


def _edit_message(e: dict) -> str:
    """The edit in one line, for the finding's rule rail."""
    if e["rule_id"] == "NCCI-CH4-E6":
        return f"Included in {e['against']}; not separately payable"
    if e["rule_id"] == "NCCI-CH6-ENDOSCOPY":
        return f"{e['code']} isn't reported with {e['against']}, which includes it"
    if e["rule_id"] == "NCCI-UNITS-PER-DAY":
        return f"{e['code']} is reported once per date of service"
    return f"{e['code']} fails edit {e['rule_id']}"


def _g2211_basis(ev: dict, fam: str, note: dict) -> dict:
    """G2211 rests on the relationship (CMS CY2024 PFS final rule): the practitioner is the continuing focal point for
    all needed care or ongoing care of a single serious or complex condition, not on how complex this visit was."""
    att = (ev.get("attending") or {}).get("name") or ""
    last = att.split(",")[0].split()[-1] if att else ""
    who = f"Dr. {last}" if last else "The physician"
    pron = "her" if (ev.get("patient") or {}).get("sex") == "F" else "his" if (ev.get("patient") or {}).get("sex") == "M"         else "the patient's"
    follow = bool(re.search(r"\bfollow-?up\b|established patient|chronic care", note.get("text") or "", re.I))
    prior = any(o.get("attending_id") == ev["encounter"].get("attending_id") for o in ev.get("other_encounters") or [])
    ok = fam == "office_established" and (follow or prior)
    if ok:
        return {"ok": True, "basis": f"Longitudinal care of {pron} chronic conditions by the same physician, not the "
                                     f"complexity of this visit",
                "sentence": f"G2211 rests on {pron} longitudinal care, with {who} as the continuing focal point for {pron} "
                            f"chronic conditions."}
    return {"ok": False, "basis": "The record doesn't show a continuing relationship for this visit",
            "sentence": "G2211 needs a continuing relationship with the patient, which the record doesn't show."}


def _pricing_reference(codes: list[str], ch: dict, ev: dict, con, ctx: dict | None = None) -> dict:
    setting = "facility" if ev.get("setting") in ("emergency", "observation", "inpatient") else "nonfacility"
    out, total = {}, 0.0
    for code in codes:
        try:
            p = pricing.price_professional({"code": code, "dos": ch.get("dos"), "setting": setting,
                                            "modifiers": ch.get("modifiers") or [], "units": ch.get("units") or 1},
                                           "medicare", {**(ctx or {}), "con": con})
        except Exception:  # noqa: BLE001
            continue
        vid = ((p.get("versions") or {}).get("pricing_pfs") or {}).get("version_id")
        out[code] = db.jsonable({"code": code, "year": f"CY{ch['dos'].year}" if ch.get("dos") else None,
                                 "setting": p.get("setting"), "units": p.get("units"), "amount": p.get("amount"),
                                 "rvu": p.get("rvus"), "gpci": p.get("gpci"), "conversion_factor": p.get("cf"),
                                 "version_id": vid})
        total += p.get("amount") or 0
    if out:
        out["total"] = round(total, 2)
    return out


def _claim_of(ev: dict, charge_id: str) -> str:
    return next((c["claim_id"] for c in ev.get("claims") or [] if charge_id in (c.get("charge_ids") or [])), "pended")


def _hospital_line(ch: dict, note: dict, fam: str) -> dict:
    if fam == "discharge":
        t = profee.discharge_time(note["text"])
        ok = t["code"] == ch["code"] or (ch["code"] == "99238" and t["code"] == "99239")
        # The day's code is set by the time the note states; say only what it states
        stated = ("states no time" if t["minutes"] is None else "states more than 30 minutes" if t["minutes"] == ">30"
                  else f"states {t['minutes']} minutes")
        why = (f"discharge day: the note {stated}, which reports as {t['code']}" if ok else
               f"discharge day billed as {profee.DISCHARGE_CODES[ch['code']]}, and the note {stated}")
        return {"charge_id": ch["charge_id"], "code": ch["code"], "dos": ch.get("dos"), "supported": ok,
                "computed": t["code"], "basis": why, "note_id": note["note_id"], "time": t}
    setting = "hospital_initial" if fam == "hospital_initial" else "hospital_subsequent"
    m = profee.mdm(note["text"], setting)
    code = profee.level_code(m["result"], fam)
    ok = profee.LEVELS.index(m["result"]) >= profee.LEVELS.index(profee.CODE_LEVEL[ch["code"]]) or code == ch["code"]
    day = "on the observation day" if fam == "hospital_initial" else f"on {short_date(ch.get('dos'))}"
    return {"charge_id": ch["charge_id"], "code": ch["code"], "dos": ch.get("dos"), "supported": ok, "computed": code,
            "basis": f"{m['result']} decision making {day}" if fam == "hospital_initial" and "observation" in
            note["text"].lower()[:600] else f"{m['result']} decision making {day if fam != 'hospital_initial' else 'on the first hospital day'}",
            "note_id": note["note_id"], "mdm": m}


def _hospital_check(res: dict, claim_id: str, lines: list[dict]) -> dict:
    """Hospital care levels. A level the note doesn't reach goes to a coder as a review item, not a finding: the
    decision-making reader is calibrated on emergency and office notes."""
    ev = res["ev"]
    ch0 = next(c for c in ev["pro_charges"] if c["charge_id"] == lines[0]["charge_id"])
    who = next((p.get("name") for p in [ev.get("attending") or {}] if p.get("prov_id") == ch0.get("prov_id")), None) \
        or (db.scalar("SELECT name FROM provider WHERE prov_id = ?", [ch0.get("prov_id")], con=res["vctx"].con)
            if res["vctx"].con is not None else None) or "the physician"
    codes = [ln["code"] for ln in lines]
    short = ", ".join(dict.fromkeys(codes))
    if " and " not in short and len(set(codes)) == 2:
        short = " and ".join(dict.fromkeys(codes))
    review = [ln for ln in lines if not ln["supported"]]
    if not review:
        summary = f"{who}'s {short} {'matches' if len(set(codes)) == 1 else 'match'} the documentation."
        result = "supported"
    else:
        result = "review"
        summary = "; ".join(f"{ln['code']} on {short_date(ln['dos'])}: the note supports {ln['basis'].split(' on ')[0]}"
                            f" ({ln['computed']})" for ln in review) + \
            ". A coder reviews these lines; the rest match the documentation."
    detail = {}
    for ln in lines:
        detail.setdefault(ln["code"], ln["basis"])
    return {"check_id": f"k-{ev['csn']}-em-{claim_id.lower()}", "module": "profee", "kind": "em_level",
            "result": result, "summary": summary, "detail": db.jsonable(detail),
            "lines": db.jsonable([{k: ln.get(k) for k in ("charge_id", "code", "dos", "supported", "computed", "basis",
                                                           "note_id")} for ln in lines]),
            "rule_versions": res["rv"].many("EM-MDM-HOSPITAL")}


NOTE_KINDS = {"emergency": ("ed",), "hospital_initial": ("hp", "consult"), "hospital_subsequent": ("progress",),
              "discharge": ("discharge",)}


def _provider_note(ev: dict, ch: dict) -> dict | None:
    """The billing provider's note for the charge: the kind that documents that service, on its date when one is."""
    kinds = NOTE_KINDS.get(profee.family_for(ch["code"]) or "", ("clinic", "consult", "hp", "progress"))
    cand = [n for n in ev["notes"] if n.get("author_id") == ch.get("prov_id") and n.get("kind") in kinds]
    dos = ch.get("dos")

    def day(n):
        t = n.get("service_from") or n.get("signed_ts")
        return t.date() if hasattr(t, "date") else None

    same = [n for n in cand if dos and day(n) == dos]
    return (same or cand or [None])[0]


def _mdm_evidence(note: dict, m: dict) -> list[dict]:
    out = []
    for pat in (r"Differential includes[^.]+\.", r"(?:per the radiology report|radiology report)[^.]*",
                r"Request for observation[^.]+\.", r"(?:IV|intravenous)[^.]{0,80}(?:pneumonia|infection)",
                r"Discussed with[^.]+\.", r"\b(?:Continue|Start|Hold)\b[^.\n]+"):
        mm = re.search(pat, note["text"], re.I)
        if mm:
            out.append({"ref": f"note:{note['note_id']}", "kind": "provider_statement", "note_id": note["note_id"],
                        "quote": mm.group(0).strip(), "start": mm.start(), "end": mm.end(), "assertion": "present"})
    return out[:4]


def _critical_care_evidence(ev: dict, note: dict, cc: dict, ch: dict) -> list[dict]:
    """The physician's statement of critical care time, then what made the illness critical in the record: the
    lactate the note reports, the lowest blood pressure in the department, the fluid boluses, and the admitting
    physician's word on the hypotension."""
    out = [{"ref": f"note:{note['note_id']}", "kind": "provider_statement", "note_id": note["note_id"],
            "quote": cc["quote"], "start": cc["start"], "end": cc["end"], "assertion": "present"}]
    mm = re.search(r"\bLactate \d+(?:\.\d+)? mmol/L\.", note["text"])
    if mm:
        out.append({"ref": f"note:{note['note_id']}", "kind": "provider_statement", "note_id": note["note_id"],
                    "quote": mm.group(0), "start": mm.start(), "end": mm.end(), "assertion": "present"})
    t0 = note.get("service_from") or ev["encounter"].get("admit_ts")
    until = (ev.get("times") or {}).get("inpatient_order") or ev["encounter"].get("discharge_ts")
    window = [r for r in ev.get("flowsheet") or [] if r.get("ts") and (not until or r["ts"] <= until)]
    sbp = [r for r in window if r.get("measure") == "sbp" and isinstance(r.get("value"), (int, float))]
    if sbp:
        low = min(sbp, key=lambda r: (r["value"], r["ts"]))
        same = {r["measure"]: r.get("value") for r in window if r["ts"] == low["ts"]}
        val = f"{low['value']:g}" + (f"/{same['dbp']:g}" if isinstance(same.get("dbp"), (int, float)) else "") + \
            (f", MAP {same['map']:g}" if isinstance(same.get("map"), (int, float)) else "")
        out.append({"ref": f"flowsheet:sbp@{low['ts']:%Y-%m-%dT%H:%M:%S}", "kind": "indicator", "value": val,
                    "label": "Lowest blood pressure in the emergency department"})
    boluses = sorted((r for r in ev.get("mar") or [] if r.get("ts") and re.search(r"bolus", r.get("route") or "", re.I)
                      and (not until or r["ts"] <= until)), key=lambda r: r["ts"])
    if boluses:
        vols = [f"{float(r['dose']):,.0f} {r.get('unit') or ''}".strip() for r in boluses]
        out.append({"ref": f"mar:{boluses[0]['drug']}@{boluses[0]['ts']:%Y-%m-%dT%H:%M:%S}", "kind": "indicator",
                    "value": vols[0] + (", then " + " and ".join(v.replace(" mL", "") for v in vols[1:]) + " mL"
                                        if len(vols) > 1 else ""),
                    "label": f"Fluid boluses from {boluses[0]['ts']:%H:%M}"})
    for n in ev.get("notes") or []:
        if n["note_id"] == note["note_id"] or n.get("kind") not in ("hp", "progress") or not n.get("signed_ts"):
            continue
        mm = re.search(r"\bHypotension responded to [^.,;\n]*?\d+ mL/kg", n.get("text") or "")
        if mm:
            out.append({"ref": f"note:{n['note_id']}", "kind": "provider_statement", "note_id": n["note_id"],
                        "quote": mm.group(0), "start": mm.start(), "end": mm.end(), "assertion": "present"})
            break
    out.append({"ref": f"pro_charge:{ch['charge_id']}", "kind": "record",
                "value": f"{ch['code']} on the ED physician's claim", "label": "Professional claim"})
    return out


def _critical_care_summary(ev: dict, note: dict, cc: dict, ch: dict) -> str:
    from .explain import _who  # noqa: PLC0415

    who = _who((ev.get("authors") or {}).get(ch.get("prov_id")) or note.get("author") or {}) or "The ED physician"
    why = re.search(r"minutes(?:, excluding separately billable procedures)?, (for (?:[^.]|\.(?=\d))*?)"
                    r"(?:, directing\b|\.(?:\s|$)|$)", cc["quote"])
    add = cc.get("add_on")
    return (f"{who} documented {cc['minutes']} minutes of critical care in the emergency department"
            + (f" {why.group(1)}" if why else "") + f". The charge went out as an emergency visit, {ch['code']}. "
            f"Critical care of 30 to 74 minutes is reported as 99291 in its place"
            + (f", with 99292 for each further 30 minutes ({add['units']})" if add else "") + ".")


def _procedure_evidence(ev: dict, e: dict) -> list[dict]:
    out = []
    op = next((n for n in ev["notes"] if n.get("kind") == "op"), None)
    if op:
        for pat in (r"Right knee arthroscopy with[^.]+\.|Left knee arthroscopy with[^.]+\.|arthroscopy with[^.]+\.",
                    r"The chondroplasty was performed in[^.]+\.", r"same compartment[^.]*\."):
            mm = re.search(pat, op["text"], re.I | re.S)
            if mm:
                out.append({"ref": f"note:{op['note_id']}", "kind": "provider_statement", "note_id": op["note_id"],
                            "quote": mm.group(0).strip(), "start": mm.start(), "end": mm.end(), "assertion": "present"})
    out.append({"ref": f"pro_charge:{e.get('charge_id')}", "kind": "record",
                "value": f"{e['code']}{('-' + '-'.join(e['modifiers'])) if e.get('modifiers') else ''}"})
    return out


# --- quality and cross-record -------------------------------------------------------------------------------------------
def quality_findings(res: dict) -> None:
    ev = res["ev"]
    rv = res["rv"]
    dx = res["recomputed"]["dx"] or res["billed_dx"]
    px = res["recomputed"]["px"] or res["billed_px"]
    q = res["quality"]
    on = res["vctx"].service_date
    if ev.get("setting") in INPATIENT and dx:
        q["elixhauser"] = {"as_billed": quality.elixhauser(res["billed_dx"], on), "recomputed": quality.elixhauser(dx, on)}
        q["psi"] = quality.psi(ev, dx, px, (res.get("grouping") or {}).get("recomputed"))
    if (ev.get("payer") or {}).get("kind") in ("medicare_advantage",):
        q["hcc"] = {"as_coded": quality.hcc(res["billed_dx"] or _charge_dx(ev), on)}
    p2 = quality.pc02(ev, dx)
    if p2:
        q["pc02"] = p2
        if p2.get("mismatch"):
            rec = p2["recorded_source"]
            f = _finding(res, type="record_mismatch", record="ecqm", module="quality", direction="neutral",
                         rule_versions=rv.many("ECQM-PC02"),
                         evidence=[{"ref": f"note:{rec['note_id']}", "kind": "provider_statement",
                                    "note_id": rec["note_id"], "quote": rec["quote"], "start": rec["start"],
                                    "end": rec["end"], "assertion": "present"}] + _parity_evidence(ev))
            f["finding_id"] = fid(ev["csn"], "pc02", "parity")
            t, r = p2["truth"], p2["as_recorded"]
            g = p2.get("gravida_recorded")
            f["detail"]["value_from"] = f"G{g}P{p2['parity_recorded']} (delivery summary at admission)"
            f["detail"]["value_to"] = f"G{g}P{p2['parity_prenatal']} (prenatal record and H&P)"
            if p2.get("moves_measure"):
                f["summary"] = (f"The delivery summary records para {p2['parity_recorded']}, counting this birth; the "
                                f"prenatal record says para {p2['parity_prenatal']}. PC-02 counts her only as "
                                f"nulliparous, so the summary has to be corrected before the eCQM file is built.")
            else:
                # CMS334v7.1: gravidity 1, parity 0, or no previous term and preterm births makes her nulliparous
                f["summary"] = (f"The delivery summary's OB history at admission says G{g} P{p2['parity_recorded']}, "
                                f"counting this birth; the prenatal record and the H&P say G{g} "
                                f"P{p2['parity_prenatal']}. PC-02 still counts her as nulliparous because her gravidity "
                                f"is {g}, so the measure doesn't change. The summary is corrected so the record and "
                                f"the eCQM file match the prenatal record.")
            enters = [w for w, k in (("denominator", "denominator"), ("numerator", "numerator")) if t[k] and not r[k]]
            effect = (f"She enters the {' and the '.join(enters)}; the hospital's NTSV cesarean rate changes once the "
                      f"summary is corrected." if enters else
                      f"No change, since gravidity {g} already places her in the denominator"
                      + (" and the cesarean in the numerator." if t["numerator"] else ".")
                      if g == 1 and t["denominator"] else "Her place in the measure doesn't change.")
            f["quality"] = {"pc02": {"truth": {k: t[k] for k in ("denominator", "numerator")},
                                     "as_recorded": {**{k: r[k] for k in ("denominator", "numerator")},
                                                     **({"basis": f"gravidity {g}"} if g == 1 else {})},
                                     "effect": effect}}
            f["detail"]["rule"] = {
                "rule_id": "ECQM-PC02",
                "citation": f"{p2['version']} (PC-02 Cesarean Birth), {p2['period'][2:]} reporting period; "
                            f"nulliparous: last gravidity before delivery 1, or parity 0, or no previous term and "
                            f"preterm births",
                "decides": ("Any one of the three places her in the denominator; with gravidity 1, the recorded parity "
                            "doesn't move her out." if g == 1 else
                            "Parity before this delivery decides whether she is in the denominator.")}
            f["appears_ts"] = next((n.get("signed_ts") for n in ev["notes"] if n["note_id"] == rec["note_id"]), None)
    p7 = quality.pc07(ev, dx, px)
    if p7:
        q["pc07"] = p7
        q["pc07"]["poa_checks"] = [{"code": f["code_from"], "billed": f["poa_from"], "expected": f["poa_to"],
                                    "finding_id": f["finding_id"]} for f in res["findings"] if f["type"] == "poa"]
    p8 = quality.pc08(res["signals"])
    if p8:
        q["pc08"] = p8
    # Birth certificate (filed for the baby, read against the mother's chart)
    d = ev.get("ob_delivery") or {}
    if d.get("csn") == ev["csn"] and ev.get("birth_certificate"):
        bc = quality.birth_certificate(ev, d.get("baby_csn"), ev["birth_certificate"], dx, px)
        res["birth_certificate"] = bc
        baby_acct = (ev.get("baby_encounter") or {}).get("hsp_account_id")
        for diff in (bc or {}).get("differences") or []:
            item = diff["field"].split(".")[-1].replace("_", " ")
            f = _finding(res, csn=d.get("baby_csn"), hsp_account_id=baby_acct, type="record_mismatch",
                         record="birth_certificate", module="crossrecord", direction="neutral",
                         rule_versions=rv.many("VITAL-NC-WORKSHEET"),
                         evidence=([{"ref": diff["ref"], "kind": "indicator", "value": diff.get("shown")}]
                                   if diff.get("ref") else []) + _transfusion_px(res))
            f["finding_id"] = fid(d.get("baby_csn"), "bc", item)
            due = bc.get("due_date")
            f["summary"] = (f"The birth certificate worksheet leaves {item} "
                            f"{'unchecked' if diff['worksheet'] is False else 'as ' + str(diff['worksheet'])}, while "
                            f"the chart shows {diff.get('shown') or diff['evidence']}." +
                            (f" The worksheet is due in NCDAVE by {_long(due)}." if due else ""))
            f["detail"]["due"] = due
            f["detail"]["field"] = diff["field"]
            f["appears_ts"] = _ts_from_ref(diff.get("ref"))
    # Problem list against documented chronic conditions
    def code_for(span):
        built = res["built_b"]["dx"] + [c for c in res["recomputed"]["dx"]]
        hit = next((c for c in built if c.get("concept") == span["concept"]), None)
        if hit:
            return hit["code"]
        one = icd.build(ev, [{**span, "csn": ev["csn"]}], icd.ctx_from_evidence(ev, service_date=res["vctx"].service_date,
                                                                               con=res["vctx"].con), [],
                        include_pending=True)
        return next((c["code"] for c in one["dx"] if c.get("concept") == span["concept"]), None)

    for gap in quality.problem_list(ev, res["spans_b"], code_for):
        sp = gap["span"]
        f = _finding(res, type="record_mismatch", record="problem_list", module="crossrecord", code_to=gap["code"],
                     code_from=gap.get("from"), direction="neutral", confidence="medium", hsp_account_id=None,
                     rule_versions=rv.many("XREC-PROBLEM-LIST"),
                     evidence=_span_evidence(res, [sp["span_id"]], kind="provider_statement"))
        f["finding_id"] = fid(ev["csn"], "problems", gap["code"])
        when = sp.get("timing", {}).get("documented_ts")
        said = (f"A provider documented {mid_sentence(sp['text'].split('(')[0].strip().rstrip(','))} "
                f"{('on ' + when.strftime('%m/%d/%Y')) if hasattr(when, 'strftime') else ''}").rstrip()
        if gap.get("from"):
            f["summary"] = (f"The problem list carries {dotted(gap['from'])}, while {said[:1].lower() + said[1:]}, which is "
                            f"{dotted(gap['code'])}. Correcting the list waits for the patient's clinician.")
        else:
            f["summary"] = (f"{said}; the problem list doesn't carry it. Adding it waits for the patient's "
                            f"clinician.")


def _long(d) -> str:
    if isinstance(d, str):
        d = dt.date.fromisoformat(d[:10])
    return f"{d.day} {d:%B}" if d else ""


def _ts_from_ref(ref: str | None):
    if ref and "@" in ref:
        try:
            return dt.datetime.fromisoformat(ref.split("@")[1][:19])
        except ValueError:
            return None
    return None


def _transfusion_px(res: dict) -> list[dict]:
    out = []
    for p in res["billed_px"]:
        if p["code"].startswith("30233"):
            out.append({"ref": f"account_px:{res['ev']['account']['hsp_account_id']}#{p['line']}", "kind": "indicator",
                        "value": f"{p['code']} on {p['px_date']:%m/%d/%Y}" if hasattr(p.get("px_date"), "strftime")
                        else p["code"]})
    return out


def _parity_evidence(ev: dict) -> list[dict]:
    out = []
    for n in ev["notes"]:
        if n.get("kind") == "hp" and n.get("provider_documentation"):
            m = re.search(r"G\d+P\d+\.[^.\n]*\.?", n["text"])
            if m:
                out.append({"ref": f"note:{n['note_id']}", "kind": "provider_statement", "note_id": n["note_id"],
                            "quote": m.group(0), "start": m.start(), "end": m.end(), "assertion": "present"})
                break
    ep = ev.get("ob_episode") or {}
    if ep:
        out.append({"ref": f"ob_episode:{ep.get('episode_id')}", "kind": "indicator",
                    "value": f"gravida {ep.get('gravida')}, para {ep.get('para')}"})
    return out


def _charge_dx(ev: dict) -> list[dict]:
    out = []
    for ch in ev.get("pro_charges") or []:
        for c in ch.get("dx") or []:
            if not any(x["code"] == c for x in out):
                out.append({"code": c, "poa": None})
    return out


DELIVERY_CPT = {"59400", "59409", "59410", "59510", "59514", "59515", "59610", "59612", "59614", "59618", "59620",
                "59622", "59431", "59432", "59502", "59503"}
GLOBAL_OB = {"59400", "59510", "59610", "59618"}
FAC_EM = re.compile(r"^9928[1-5]$|^G038[0-4]$")
DRUG_ADMIN = {f"963{n:02d}" for n in range(60, 80)}
INFUSION_TIMES = re.compile(r"started (\d{1,2}:\d{2}).{0,60}?completed (\d{1,2}:\d{2})", re.I)


def facility_lines_check(res: dict) -> None:
    """NCCI-CH11-B8: the hospital's E/M line beside drug administration lines carries modifier 25, and the MAR's start
    and stop times support the initial and sequential infusion codes."""
    ev = res["ev"]
    if ev.get("setting") not in ("emergency", "observation") or not ev.get("account_lines"):
        return
    lines = ev["account_lines"]
    em = [ln for ln in lines if FAC_EM.match(ln.get("hcpcs") or "")]
    adm = [ln for ln in lines if (ln.get("hcpcs") or "") in DRUG_ADMIN]
    if not em or not adm:
        return
    day = ev["times"]["admit"].date() if ev["times"].get("admit") else None
    inf = []
    for r in ev["mar"]:
        m = INFUSION_TIMES.search(r.get("route") or "")
        if m and (day is None or r["ts"].date() == day):
            a, b = (dt.datetime.combine(r["ts"].date(), dt.time.fromisoformat(x.zfill(5))) for x in m.groups())
            inf.append({"drug": r["drug"], "start": a, "stop": b, "minutes": round((b - a).total_seconds() / 60),
                        "ref": f"mar:{r['drug']}@{r['ts']:%Y-%m-%dT%H:%M:%S}"})
    inf.sort(key=lambda x: x["start"])
    codes = sorted(ln["hcpcs"] for ln in adm)
    detail_lines = {ln["hcpcs"]: [str(x) for x in ln.get("modifiers") or []] for ln in em}
    for i, x in enumerate(inf[:len(codes)]):
        detail_lines[codes[i]] = (f"{x['drug']}, {x['minutes']} minutes" +
                                  (f", after the {inf[i - 1]['drug']}" if i else ""))
    has25 = all("25" in [str(m) for m in ln.get("modifiers") or []] for ln in em)
    em_code = em[0]["hcpcs"]
    order = ", then ".join(f"{x['drug']} {x['start']:%H:%M} to {x['stop']:%H:%M}" +
                           (f" first ({codes[i]})" if i == 0 and i < len(codes) else f" ({codes[i]})" if i < len(codes)
                            else "") for i, x in enumerate(inf))
    rv = res["rv"].many("NCCI-CH11-B8")
    cit = (rv[0].get("citation") if rv else None) or ("NCCI Policy Manual for Medicare Services, Chapter XI, Section B.8")
    if has25:
        summary = (f"The facility's {em_code} carries modifier 25 beside the infusion codes"
                   + (f", and the MAR records each infusion's start, stop and order, {order}." if inf else "."))
        result = "supported"
    else:
        summary = (f"The facility's {em_code} sits beside {', '.join(codes)} without modifier 25; the visit is "
                   f"separately identifiable, so the line takes modifier 25 before the claim goes out.")
        result = "review"
        f = _finding(res, type="edit_failure", record="facility_claim", module="outpatient", code_from=em_code,
                     code_to=em_code, direction="neutral", confidence="high", rule_versions=rv, summary=summary,
                     evidence=[{"ref": x["ref"], "kind": "indicator", "value": f"{x['drug']} {x['start']:%H:%M} to "
                                                                              f"{x['stop']:%H:%M}"} for x in inf])
        f["finding_id"] = fid(ev["csn"], "mod25", em_code)
        f["detail"].update({"change": {"add_modifier": "25", "line": em[0].get("line")}})
    res["checks"].append({"check_id": f"k-{ev['csn']}-facility-lines", "module": "outpatient", "kind": "facility_lines",
                          "result": result, "summary": summary,
                          "detail": {"lines": detail_lines, "citation": cit, "mar": [x["ref"] for x in inf]},
                          "rule_versions": rv})


def maternity_package_check(res: dict) -> None:
    """A 2026 global obstetric package waits for the postpartum visit: the claim goes out after it, with the F codes
    the payer asks for (0500F for the first prenatal visit, 0503F for the postpartum visit), and a Z37 code on the
    delivery charge (I.C.15.b.5)."""
    ev = res["ev"]
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("delivery_ts"):
        return
    glob = next((ch for ch in ev.get("pro_charges") or [] if ch.get("code") in GLOBAL_OB), None)
    if not glob:
        return
    claim = next((c for c in ev.get("claims") or [] if glob["charge_id"] in (c.get("charge_ids") or [])), None)
    status = (claim or {}).get("status") or glob.get("status") or ""
    charges = list(ev.get("pro_charges") or [])
    ids = [x for x in (claim or {}).get("charge_ids") or [] if x not in {ch["charge_id"] for ch in charges}]
    if ids and res["vctx"].con is not None:
        # The package claim carries charges from other visits (0500F on the first prenatal visit)
        try:
            charges += db.rows("SELECT * FROM pro_charge WHERE list_contains(?, charge_id)", [ids], con=res["vctx"].con)
        except Exception:  # noqa: BLE001
            pass
    f_codes = {ch["code"]: ch for ch in charges if str(ch.get("code") or "").endswith("F")}
    first = f_codes.get("0500F")
    birth = d["delivery_ts"].date()
    pp = birth + dt.timedelta(days=42)
    z37 = any(str(c).startswith("Z37") for c in glob.get("dx") or [])
    pay = (ev.get("payer") or {}).get("name") or "the plan"
    pending = status in ("pending", "hold", "held") or (claim or {}).get("submitted_ts") in (None, "")
    parts = [f"The OB group's global {'cesarean ' if glob['code'] in ('59510', '59618') else ''}package "
             f"({glob['code']}) " + ("waits for the postpartum visit." if pending else "was billed.")]
    fd = first.get("dos") if first else None
    if isinstance(fd, str):
        fd = dt.date.fromisoformat(fd[:10])
    tail = (f", and the practice settles with {pay} how to bill a {birth.year} package whose postpartum care falls in "
            f"{pp.year}." if pp.year > birth.year else ".")
    if first:
        parts.append((f"0500F for the {fd.month}/{fd.day}/{fd.year} first prenatal visit is captured, 0503F comes with "
                      f"the postpartum visit" if fd else "0500F is captured, 0503F comes with the postpartum visit")
                     + tail)
    else:
        parts.append("0500F for the first prenatal visit isn't on the claim yet, and 0503F comes with the postpartum "
                     "visit" + tail)
    parts.append("Z37.0 is on the delivery charge." if z37 else "The delivery charge still needs its Z37 code.")
    res["checks"].append({
        "check_id": f"k-{ev['csn']}-maternity-package", "module": "profee", "kind": "maternity_package",
        "result": "pending" if pending else ("supported" if z37 else "review"), "summary": " ".join(parts),
        "detail": {"charge_ids": [glob["charge_id"]] + [ch["charge_id"] for ch in f_codes.values()],
                   "claim_id": (claim or {}).get("claim_id"),
                   "bill_after": f"the comprehensive postpartum visit, about {pp.month}/{pp.day}/{pp.year}",
                   "f_codes": {"0500F": f"captured, {fd:%m/%d/%Y}" if fd else "missing",
                               "0503F": "at the postpartum visit"}},
        "rule_versions": res["rv"].many("GL-CH15-OUTCOME-OF-DELIVERY")})


def status_check(res: dict) -> None:
    chk = edits.two_midnight(res["ev"])
    if chk:
        res["checks"].append(chk)
        if chk["result"].startswith("review"):
            f = _finding(res, type="status", record="facility_claim", module="status", direction="neutral",
                         confidence="medium", rule_versions=res["rv"].many("STATUS-TWO-MIDNIGHT"),
                         summary="The patient status doesn't match the documented expectation against the "
                                 "two-midnight benchmark; utilization review should look at it.")
            f["finding_id"] = fid(res["ev"]["csn"], "status")


def clinical_checks(res: dict) -> None:
    """Checks that pass or fail without a coding change: sepsis definitions side by side, the Medicare Code Editor and
    Chapter 15 edits on a delivery, uterotonic safety with hypertension, and the outpatient facility claim's lines."""
    ev = res["ev"]
    csn = ev["csn"]
    dx_all = res["billed_dx"] + res["recomputed"]["dx"]
    if ev.get("setting") == "inpatient" and any(c["code"].startswith(SEPSIS_PREFIX) for c in dx_all):
        sirs = next((s for s in res["signals_all"] if s["rule_id"] == "SIG-SIRS"), None)
        sofa = next((s for s in res["signals_all"] if s["rule_id"] == "SIG-SOFA"), None)
        s_met = bool(sirs and sirs.get("met"))
        f_met = bool(sofa and sofa.get("met"))
        result = {(True, True): "both_met", (True, False): "sepsis2_only", (False, True): "sepsis3_only",
                  (False, False): "neither"}[(s_met, f_met)]
        n = (sirs or {}).get("criteria", {}).get("met")
        rise = (sofa or {}).get("criteria", {}).get("rise")
        words = {"both_met": "so Sepsis-2 and Sepsis-3 agree.",
                 "sepsis2_only": "so only the older Sepsis-2 definition is met; plans that use Sepsis-3 may deny it.",
                 "sepsis3_only": "so Sepsis-3 is met without SIRS.",
                 "neither": "so neither definition is met in the record."}[result]
        vals = {}
        for i in (sirs or {}).get("indicators") or []:
            k = (i.get("ref") or "").split(":")[1].split("@")[0] if ":" in (i.get("ref") or "") else None
            if k:
                try:
                    vals[k] = float(str(i.get("value")).split()[0])
                except ValueError:
                    vals[k] = i.get("value")
        res["checks"].append({
            "check_id": f"k-{csn}-sepsis-criteria", "module": "inpatient", "kind": "sepsis_criteria", "result": result,
            "summary": f"SIRS {n if n is not None else 0} of 4 and SOFA {'+' + str(rise) if rise is not None else 'no rise'}"
                       f" on arrival, {words}",
            "detail": {"sirs": {**vals, "met": n}, "sofa_rise": rise},
            "rule_versions": res["rv"].many("SIG-SIRS", "SIG-SOFA")})
    d = ev.get("ob_delivery") or {}
    if d.get("csn") == csn and d.get("delivery_ts") and res.get("grouping"):
        edits_r = (res.get("mce") or {}).get("recomputed") or []
        ch15 = res.get("ch15") or []
        baby_codes = _baby_codes(res)
        on_baby = [c for c in baby_codes if c[:1] == "O" or c.startswith("Z37")]
        z37 = next((c["code"] for c in res["recomputed"]["dx"] if c["code"].startswith("Z37")), None)
        age = ev.get("age")
        if not edits_r and not ch15 and not on_baby:
            summary = (f"The delivery procedure has an outcome of delivery code ({dotted(z37)}), maternal age {age} is "
                       f"within 9 to 64, and no Chapter 15 code is on the newborn's record." if z37 else
                       "No Medicare Code Editor or Chapter 15 edit fires on the corrected codes.")
            result = "passes"
        else:
            parts = [f"{e.get('edit') or e.get('rule_id') or 'edit'}" for e in edits_r] + \
                    [e["rule_id"] for e in ch15] + ([f"maternal codes on the newborn's record ({', '.join(on_baby)})"]
                                                    if on_baby else [])
            summary = "Edits fire: " + "; ".join(parts) + "."
            result = "fails"
        # I.C.15.b.5: a Z37 code goes on every record of the delivery, the delivering clinician's claim included
        pro_missing = [ch for ch in ev.get("pro_charges") or [] if ch.get("code") in DELIVERY_CPT
                       and not any(str(c).startswith("Z37") for c in ch.get("dx") or [])]
        for ch in pro_missing:
            f = _finding(res, type="documented_not_coded", record="pro_claim", module="births", hsp_account_id=None,
                         code_to=z37 or "Z370", direction="neutral", confidence="high",
                         rule_versions=res["rv"].many("GL-CH15-OUTCOME-OF-DELIVERY"))
            f["finding_id"] = fid(csn, "pro-z37", ch["charge_id"])
            f["summary"] = (f"The delivery charge {ch['code']} ({ch['charge_id']}) has no outcome-of-delivery code. "
                            f"I.C.15.b.5 puts a Z37 code on every record of a delivery, so {dotted(z37 or 'Z370')} is "
                            f"added to the obstetrician's claim.")
            f["detail"].update({"charge_id": ch["charge_id"], "change": {"add_dx": z37 or "Z370"}})
        if pro_missing:
            result = "fails"
            summary += (f" The obstetrician's delivery charge lacks the outcome-of-delivery code "
                        f"({', '.join(ch['charge_id'] for ch in pro_missing)}).")
        res["checks"].append({"check_id": f"k-{csn}-mce", "module": "births", "kind": "mce", "result": result,
                              "summary": summary, "detail": {"mce": edits_r, "chapter15": ch15, "newborn_codes": baby_codes,
                                                             "pro_missing_z37": [ch["charge_id"] for ch in pro_missing]},
                              "rule_versions": res["rv"].many("GL-CH15-OUTCOME-OF-DELIVERY", "GL-CH15-MATERNAL-RECORD")})
        htn = any(c["code"][:3] in ("O10", "O11", "O13", "O14", "O15", "O16") for c in dx_all)
        # The MAR names the drug in `drug`; a row marked held, refused or not given isn't an administration
        given = [m for m in ev["mar"] if re.search(r"methylergonovine|methergine", m.get("drug") or "", re.I)
                 and quality.given(m)]
        said = None
        for n in ev["notes"]:
            m = re.search(r"[^.\n]*\b(?:methylergonovine|methergine)\b[^.\n]*", n["text"], re.I)
            if m:
                said = {"note_id": n["note_id"], "kind": n.get("kind"), "quote": m.group(0).strip(), "start": m.start(),
                        "end": m.end()}
                break
        pph = any(c["code"].startswith("O72") for c in dx_all) or any(
            s["rule_id"] == "SIG-PPH" and s.get("met") for s in res["signals_all"])
        if htn and (pph or given or said):
            if given:
                result = "contraindicated"
                summary = (f"Methylergonovine was given at {given[0]['ts']:%H:%M on %m/%d} despite a hypertensive "
                           f"disorder of pregnancy; pharmacy and the obstetric lead review it.")
            else:
                result = "appropriate"
                where = {"op": "the operative note", "delivery": "the delivery note"}.get((said or {}).get("kind"),
                                                                                         "the notes")
                summary = (f"Methylergonovine was withheld because of preeclampsia, as {where} says." if said else
                           "Methylergonovine wasn't given, which fits the hypertensive disorder of pregnancy.")
            res["checks"].append({"check_id": f"k-{csn}-methylergonovine", "module": "births", "kind": "methylergonovine",
                                  "result": result, "summary": summary,
                                  "detail": {"given": db.jsonable(given), "documented": said},
                                  "rule_versions": res["rv"].many("SIG-PPH")})
    if ev.get("setting") == "outpatient_surgery" and ev.get("account_lines"):
        surg = [ln for ln in ev["account_lines"] if (ln.get("hcpcs") or "").isdigit() and 10000 <= int(ln["hcpcs"]) <= 69999]
        if surg:
            pseudo = [{"charge_id": f"line-{ln['line']}", "code": ln["hcpcs"], "modifiers": ln.get("modifiers") or [],
                       "dos": ev["times"]["service_date"], "units": ln.get("units") or 1} for ln in surg]
            hits = edits.ncci(pseudo) + edits.units(pseudo)
            changes = (res.get("pro") or {}).get("changes") or {}
            pro_left = sorted({ch["code"] for ch in ev.get("pro_charges") or [] if ch["code"].isdigit()
                               and 10000 <= int(ch["code"]) <= 69999 and not any(x.get("remove") for x in
                                                                                  changes.get(ch["charge_id"]) or [])})
            fac = sorted({ln["hcpcs"] for ln in surg})
            shown = ", ".join(f"{ln['hcpcs']}{'-' + '-'.join(ln.get('modifiers')) if ln.get('modifiers') else ''}"
                              for ln in surg)
            if not hits and fac == pro_left:
                result = "supported"
                summary = (f"The hospital's claim reports {shown} alone, which matches the operative note." if len(surg) == 1
                           else f"The hospital's claim reports {shown}, which matches the operative note.")
            else:
                result = "review"
                summary = (f"The hospital's claim reports {shown}; " +
                           ("the same bundling edit applies to it." if hits else
                            f"the surgeon's corrected claim has {', '.join(pro_left)}."))
            res["checks"].append({"check_id": f"k-{csn}-facility-claim", "module": "outpatient", "kind": "facility_claim",
                                  "result": result, "summary": summary,
                                  "detail": {"lines": db.jsonable(surg), "edits": db.jsonable(hits)},
                                  "rule_versions": res["rv"].many("NCCI-CH4-E6") if hits else []})


def _baby_codes(res: dict) -> list[str]:
    ev = res["ev"]
    acct = (ev.get("baby_encounter") or {}).get("hsp_account_id")
    if not acct or res["vctx"].con is None:
        return []
    try:
        return [r["code"] for r in db.rows("SELECT code FROM account_dx WHERE hsp_account_id = ? ORDER BY line", [acct],
                                           con=res["vctx"].con)]
    except Exception:  # noqa: BLE001 - evidence without a database (challenge cases)
        return []


# --- population encounters: the stored records, so a list and its drilldown agree ---------------------------------------
def population_records(res: dict, con) -> None:
    """An encounter without a chart (the hospital-wide population, P0) shows the findings and repricing P0 stored for
    it, marked as population records; the engines don't recompute what they can't read."""
    ev = res["ev"]
    have = set(db.tables(con))
    if "finding" in have:
        for r in db.rows("SELECT * FROM finding WHERE csn = ? AND coalesce(source, '') <> 'engines' ORDER BY finding_id",
                         [ev["csn"]], con=con):
            f = {k: r.get(k) for k in ("finding_id", "csn", "hsp_account_id", "module", "type", "record", "code_from",
                                       "code_to", "poa_from", "poa_to", "summary", "confidence", "direction",
                                       "dollars_delta", "dollars_at_risk", "scenario", "status", "appears_ts")}
            for k in ("evidence", "rule_versions", "paths", "quality", "detail"):
                v = r.get(k)
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except ValueError:
                        v = None
                f[k] = v
            f["evidence"] = f["evidence"] or []
            f["rule_versions"] = f["rule_versions"] or []
            f["paths"] = f["paths"] or {}
            f["detail"] = {**(f["detail"] or {}), "source": r.get("source") or "population"}
            f["source"] = r.get("source") or "population"
            f["appears_ts"] = f["appears_ts"] or r.get("created_ts")
            res["findings"].append(f)
    if "reprice" in have and (ev.get("account") or {}).get("hsp_account_id"):
        res["population_reprice"] = db.rows(
            "SELECT * FROM reprice WHERE hsp_account_id = ? AND scenario IN ('as_billed', 'with_findings') "
            "ORDER BY scenario", [ev["account"]["hsp_account_id"]], con=con)
    res["population"] = bool(res["findings"] or res.get("population_reprice"))


# --- one repricing per claim, and who carries the difference -------------------------------------------------------------
def reprice_and_attribute(res: dict) -> None:
    ev = res["ev"]
    res["reprice"] = []
    pb, pr = (res.get("price") or {}).get("as_billed"), (res.get("price") or {}).get("recomputed")
    gb, gr = (res.get("grouping") or {}).get("as_billed"), (res.get("grouping") or {}).get("recomputed")
    if pb and pr and pb.get("amount") is not None and pr.get("amount") is not None:
        delta = round(pr["amount"] - pb["amount"], 2)
        res["facility_delta"] = delta
        drivers = _drivers(res, gb, gr)
        fac = [f for f in res["findings"] if f["record"] == "facility_claim" and f["csn"] == ev["csn"]
               and f["type"] not in ("missing_documentation",) and f.get("source") != "population"]
        for f in fac:
            f["dollars_delta"] = 0.0
        if delta and drivers:
            share = round(delta / len(drivers), 2)
            for i, f in enumerate(drivers):
                f["dollars_delta"] = share if i < len(drivers) - 1 else round(delta - share * (len(drivers) - 1), 2)
        elif delta and fac:
            fac[0]["dollars_delta"] = delta
        res["reprice"] += [
            {"scenario": "as_billed", "record": "facility_claim", "drg": gb["drg"], "weight": pb.get("weight"),
             "price": pb["amount"], "versions": pb.get("versions"), "method": pb.get("method")},
            {"scenario": "with_findings", "record": "facility_claim", "drg": gr["drg"], "weight": pr.get("weight"),
             "price": pr["amount"], "versions": pr.get("versions"), "method": pr.get("method")}]
    elif ev.get("account") and ev.get("setting") not in INPATIENT:
        op = outpatient_prices(res)
        note = _outpatient_note(ev, op)
        for f in res["findings"]:
            if f.get("source") == "population":
                continue
            if f["record"] == "facility_claim" and f["csn"] == ev["csn"] and f["type"] != "missing_documentation":
                f["dollars_delta"] = round(((op or {}).get("recomputed", {}).get("amount") or 0) -
                                           ((op or {}).get("as_billed", {}).get("amount") or 0), 2) if op else 0.0
                f["detail"]["dollars_note"] = note
        if op:
            for side, scen in (("as_billed", "as_billed"), ("recomputed", "with_findings")):
                p = op[side]
                res["reprice"].append({"scenario": scen, "record": "facility_claim", "drg": None,
                                       "weight": None, "price": p.get("amount"), "method": p.get("method"),
                                       "versions": {k: (v.get("version_id") if isinstance(v, dict) else v)
                                                    for k, v in (p.get("versions") or {}).items()}})
    for sc in res["scenarios"]:
        res["reprice"] += [
            {"scenario": f"if_denied:{sc['rule_id']}", "record": "facility_claim", "drg": sc["as_billed"]["drg"],
             "weight": sc["as_billed"]["weight"], "price": sc["as_billed"]["price"], "versions": None},
            {"scenario": f"if_denied_with_findings:{sc['rule_id']}", "record": "facility_claim",
             "drg": sc["recomputed"]["drg"], "weight": sc["recomputed"]["weight"], "price": sc["recomputed"]["price"],
             "versions": None}]
    pro_reprice(res)


def _drivers(res: dict, gb: dict | None, gr: dict | None) -> list[dict]:
    """Findings whose codes change the DRG's family or severity level: a removed code that was a CC or MCC counting
    toward the billed DRG, an added code that counts toward the new one, or a principal diagnosis change that moves
    the base DRG."""
    if not gb or not gr:
        return []
    before = {s["code"]: s for s in gb.get("sdx") or []}
    after = {s["code"]: s for s in gr.get("sdx") or []}

    def counts(s):
        return s and s.get("severity_final") in ("MCC", "CC") and s.get("affects_drg") not in ("NONE", None)

    out = []
    for f in res["findings"]:
        if f["record"] != "facility_claim" or f["csn"] != res["ev"]["csn"]:
            continue
        hit = False
        if f["code_from"] and counts(before.get(f["code_from"])) and f["code_from"] not in after:
            hit = True
        if f["code_to"] and counts(after.get(f["code_to"])) and f["code_to"] not in before:
            hit = True
        if f["type"] == "sequencing" and gb.get("base_drg") != gr.get("base_drg"):
            hit = True
        if hit:
            out.append(f)
    return out


def outpatient_prices(res: dict) -> dict | None:
    """The hospital's outpatient claim priced from APCs (ccc.drg.pricing.price_outpatient) as billed and with the
    findings applied. Diagnosis changes don't move an APC payment; removed or replaced procedure lines would."""
    ev = res["ev"]
    lines = [ln for ln in ev.get("account_lines") or [] if ln.get("hcpcs")]
    if not lines:
        return None
    vctx = res["vctx"]
    removed = {f["code_from"] for f in res["findings"] if f["record"] == "facility_claim" and f["csn"] == ev["csn"]
               and f["type"] in ("edit_failure",) and f.get("code_from")}
    claim = {"hospital_id": ev["encounter"].get("hospital_id"), "dos": vctx.service_date}
    as_billed = [{"code": ln["hcpcs"], "units": ln.get("units") or 1, "modifiers": ln.get("modifiers") or [],
                  "line": ln.get("line")} for ln in lines]
    corrected = [ln for ln in as_billed if ln["code"] not in removed]
    out = {}
    for side, ls in (("as_billed", as_billed), ("recomputed", corrected)):
        try:
            out[side] = pricing.price_outpatient({**claim, "lines": ls}, ev["encounter"].get("payer_id"),
                                                 {**vctx.pricing_ctx(), "con": vctx.con})
        except Exception as e:  # noqa: BLE001 - a price we can't compute is reported, never invented
            out[side] = {"error": f"{type(e).__name__}: {e}", "amount": None}
    res.setdefault("price", {})["outpatient"] = out
    return out


def _outpatient_note(ev: dict, op: dict | None = None) -> str:
    s = ev.get("setting")
    paid = ((op or {}).get("as_billed") or {})
    apc = paid.get("apc") or next((ln.get("paid_apc") for ln in paid.get("lines") or [] if ln.get("paid_apc")), None)
    amount = paid.get("amount")
    head = (f"The hospital's claim prices at ${amount:,.2f} from APC {apc}" if amount is not None and apc else
            f"The hospital's claim prices at ${amount:,.2f} from its APCs" if amount is not None else "")
    if s == "observation":
        tail = ("the comprehensive observation APC doesn't depend on the diagnosis, so the payment doesn't change; the "
                "claim still has to be corrected.")
    else:
        tail = "outpatient facility payment comes from the procedures, so the diagnosis change doesn't move it."
    return f"{head}; {tail}" if head else tail[:1].upper() + tail[1:]


def pro_reprice(res: dict) -> None:
    ev = res["ev"]
    changes = (res.get("pro") or {}).get("changes") or {}
    claims_ = [c for c in ev.get("claims") or [] if c.get("kind") == "837P"]
    res["pro_claims"] = []
    for c in claims_:
        ids = c.get("charge_ids") or []
        lines = [ch for ch in ev["pro_charges"] if ch["charge_id"] in ids]
        if not lines:
            continue
        touched = any(ch["charge_id"] in changes for ch in lines)
        setting = "nonfacility" if ev.get("setting") == "clinic" else "facility"
        dos = lines[0].get("dos")
        before = edits.price_pro_lines([{"code": ch["code"], "dos": ch.get("dos"), "charge_id": ch["charge_id"],
                                         "modifiers": ch.get("modifiers")} for ch in lines],
                                       c.get("payer_id") or ev["encounter"].get("payer_id"), dos, setting,
                                       con=res["vctx"].con, ctx=res["vctx"].pricing_ctx()) if touched else None
        after_lines = []
        for ch in lines:
            chg = changes.get(ch["charge_id"]) or []
            if any(x.get("remove") for x in chg):
                continue
            code = next((x["replace"] for x in chg if x.get("replace")), ch["code"])
            after_lines.append({"code": code, "dos": ch.get("dos"), "charge_id": ch["charge_id"],
                                "modifiers": [m for m in ch.get("modifiers") or [] if m not in ("59", "XS")]})
        after = edits.price_pro_lines(after_lines, c.get("payer_id") or ev["encounter"].get("payer_id"), dos, setting,
                                      con=res["vctx"].con, ctx=res["vctx"].pricing_ctx()) if touched else None
        entry = {"claim_id": c["claim_id"], "charge_ids": ids, "touched": touched, "before": before, "after": after}
        if touched and before and after:
            delta = round(after["allowed"] - before["allowed"], 2)
            entry["delta"] = delta
            fs = [x["finding"] for ch in lines for x in changes.get(ch["charge_id"]) or []]
            fs = list({id(f): f for f in fs}.values())
            for i, f in enumerate(fs):
                share = round(delta / len(fs), 2)
                f["dollars_delta"] = share if i < len(fs) - 1 else round(delta - share * (len(fs) - 1), 2)
                f["detail"]["claim_id"] = c["claim_id"]
                f["detail"]["pricing"] = {"as_billed": _pro_view(before), "corrected": _pro_view(after),
                                          "pct_of_medicare": before["pct_of_medicare"]}
            pl = (pricing._payer(c.get("payer_id") or ev["encounter"].get("payer_id"), res["vctx"].con)
                  .get("pricing") or {}).get("professional") or {}
            note = re.sub(r"\(illustrative\): ", "(illustrative), since ", pl.get("note") or "") or \
                "Priced with the payer's professional method."
            for f in fs:
                f["detail"]["dollars_note"] = note
            # What the payer takes back: its share of the allowed reduction, at the rate it paid this claim (the
            # patient's share isn't modelled)
            paid = next((r.get("paid") for r in ev.get("remits") or [] if r.get("claim_id") == c["claim_id"]
                         and r.get("paid")), None)
            if paid and before.get("allowed") and delta < 0:
                rate = paid / before["allowed"]
                back = round(abs(delta) * rate, 2)
                payer = (ev.get("payer") or {}).get("name") or "The payer"
                for f in fs:
                    f["detail"]["recovery"] = {
                        "amount": back, "paid_rate": round(rate, 4),
                        "text": f"{payer} paid {rate:.0%} of the allowed amount, so it recovers {money(back)}."}
            res["reprice"] += [
                {"scenario": "as_billed", "record": "pro_claim", "claim_id": c["claim_id"], "price": before["allowed"],
                 "versions": {"pricing_pfs": before["lines"][0].get("version_id")} if before["lines"] else None},
                {"scenario": "with_findings", "record": "pro_claim", "claim_id": c["claim_id"], "price": after["allowed"],
                 "versions": {"pricing_pfs": after["lines"][0].get("version_id")} if after["lines"] else None}]
        res["pro_claims"].append(entry)


def _pro_view(p: dict) -> dict:
    return {"codes": [ln["code"] for ln in p["lines"]], "amounts": {ln["code"]: ln.get("medicare_full", ln["medicare"])
                                                                    for ln in p["lines"]},
            "medicare_total": p["medicare_total"], "allowed": p["allowed"],
            **({"base": p["lines"][0].get("endo_base"), "base_amount": p["lines"][0].get("endo_base_amount")}
               if any(ln.get("endo_base_amount") for ln in p["lines"]) else {})}


# --- wrap up -------------------------------------------------------------------------------------------------------------
SECTION = re.compile(r"Section [IVX]+(?:\.[A-Za-z0-9]+)+|Appendix [IVX]+|Chapter [IVX]+(?:, Section [A-Z](?:\.\d+)?"
                     r"(?:, paragraph \d+)?)?|Section [A-Z](?:\.\d+)+|Table \d+[A-Z]?|Section \d+(?:\.\d+)+")
REF_TS = re.compile(r"^(lab|flowsheet|mar|orders):(.+?)@(\d{4}-\d{2}-\d{2}T[\d:]+)$")


def _receipt_rules(rvs: list[dict]) -> list[dict]:
    """Each rule cited once per version, with its registry title and the section its citation names."""
    out, seen = [], set()
    for r in rvs:
        key = (r.get("rule_id"), r.get("version"))
        if key in seen:
            continue
        seen.add(key)
        m = SECTION.search(r.get("citation") or "")
        out.append({**r, **({"section": m.group(0)} if m and not r.get("section") else {})})
    return out


def _dated(e: dict) -> dict:
    """A structured row cited as evidence carries its date (an eGFR from last October isn't today's)."""
    m = REF_TS.match(str(e.get("ref") or ""))
    if not m or e.get("ts"):
        return e
    t = dt.datetime.fromisoformat(m.group(3))
    out = {**e, "ts": t.isoformat(timespec="seconds"), "date": f"{t.day} {t:%b %Y}"}
    if m.group(1) == "lab" and e.get("value") is not None and not e.get("text"):
        from ccc.evidence import LAB_LABELS  # noqa: PLC0415

        out["text"] = f"{LAB_LABELS.get(m.group(2), m.group(2))} {e['value']} on {t.day} {t:%b %Y}"
    return out


def finalize(res: dict) -> None:
    ev = res["ev"]
    seen = set()
    out = []
    for f in res["findings"]:
        if f["finding_id"] in seen:
            continue
        seen.add(f["finding_id"])
        if f.get("source") == "population":
            out.append(f)
            continue
        f["paths"] = f.get("paths") or {}
        a_codes = {c["code"] for c in (res.get("built_a") or {}).get("dx") or []}
        b_codes = {c["code"] for c in res["built_b"]["dx"]}
        if f.get("code_to") and f["record"] == "facility_claim" and f["code_to"] != f.get("code_from"):
            f["paths"].setdefault("A", f["code_to"] in a_codes)
            f["paths"].setdefault("B", f["code_to"] in b_codes or not b_codes)
        elif f.get("code_from") and f["record"] == "facility_claim" and f["type"] != "poa":
            f["paths"].setdefault("A", bool(a_codes) and f["code_from"] not in a_codes)
        f["paths"].setdefault("A", bool(res["spans_a"]) and any(e.get("path") == "A" for e in f["evidence"]))
        f["paths"].setdefault("B", True)
        f["paths"].setdefault("final", f.get("code_from") is not None)
        if f["paths"].get("A") is False and res["spans_a"] and f["type"] == "documented_not_coded":
            f["confidence"] = "medium" if f["confidence"] == "high" else "low"
        if f.get("appears_ts") is None:
            f["appears_ts"] = _appears(res, [e.get("span_id") for e in f["evidence"] if e.get("span_id")],
                                       ev["times"].get("discharge"))
        if f["type"] == "missing_documentation":
            f["dollars_delta"] = None
        if f.get("dollars_at_risk") is not None:
            f["detail"]["at_risk_scenario"] = "payer_policy"
        f["rule_versions"] = _receipt_rules(f.get("rule_versions") or [])
        f["evidence"] = [_dated(e) for e in f.get("evidence") or []]
        _finding_effects(res, f)
        out.append(f)
    res["findings"] = out
    _decorate_evidence(res)
    explain.annotate(res)


def _finding_effects(res: dict, f: dict) -> None:
    """Why a facility change moves no money, and what it does to the quality records beside the claim."""
    ev = res["ev"]
    d = f["detail"]
    gr = (res.get("grouping") or {}).get("recomputed") or {}
    pdx = (gr.get("pdx") or {}).get("code")
    if f["record"] == "facility_claim" and f["csn"] == ev["csn"] and f.get("dollars_delta") == 0 and gr:
        cc = d.get("cc_mcc") or {}
        code = f.get("code_to") or f.get("code_from")
        if cc.get("pdx_excluded"):
            d.setdefault("dollars_note", f"With {dotted(pdx)} as principal, {dotted(code)} is excluded as "
                                         f"{'an' if cc.get('level') == 'MCC' else 'a'} {cc.get('level')} (CMS's CC "
                                         f"exclusion list), so it doesn't move the DRG ({gr.get('drg')}).")
        elif cc.get("level") and gr.get("severity") == "MCC":
            d.setdefault("dollars_note", f"DRG {gr.get('drg')} already has an MCC, so {dotted(code)} doesn't move it.")
        elif f["type"] in ("sequencing", "poa", "record_mismatch"):
            d.setdefault("dollars_note", f"The DRG stays {gr.get('drg')}; the change is about what the claim says.")
    q = dict(f.get("quality") or {})
    on = res["vctx"].service_date
    if f["type"] == "documented_not_coded" and f.get("code_to"):
        try:
            hit = quality.elixhauser([{"code": f["code_to"], "poa": f.get("poa_to")}], on)
        except Exception:  # noqa: BLE001
            hit = {}
        if hit.get("comorbidities"):
            q.setdefault("elixhauser", "adds the " + mid_sentence(hit["comorbidities"][0]["label"]) + " comorbidity flag")
    if f["record"] == "facility_claim" and f["csn"] == ev["csn"] and ev.get("setting") in INPATIENT and \
            (ev.get("hospital") or {}).get("state") == "NC" and f.get("code_to") and f["type"] in (
                "documented_not_coded", "invalid_for_setting", "too_vague", "record_mismatch"):
        q.setdefault("state_file", f"{'Adds' if f['type'] == 'documented_not_coded' else 'Corrects'} "
                                   f"{dotted(f['code_to'])} in the NC discharge data")
    if f["type"] == "poa" and (ev.get("ob_delivery") or {}).get("csn") == ev["csn"]:
        try:
            smm = refdata.smm_indicator(f["code_from"], family="icd10cm", on_date=on)
        except Exception:  # noqa: BLE001
            smm = None
        if not smm:
            q.setdefault("pc07", f"No effect, since {dotted(f['code_from'])} isn't a severe obstetric complication.")
    if q:
        f["quality"] = q
