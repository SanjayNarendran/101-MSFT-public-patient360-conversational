"""The SPEC 5.2 shape of GET /api/encounter/{csn} from a reconcile result, with the fields the web fixtures add (title,
adt, checks, queries, quality, birth_certificate, levels, pro_claim, setting_contrast, compliance, drg.family,
drg.scenarios, findings[].appears_ts, dollars_at_risk and scenario)."""
from __future__ import annotations

import datetime as dt
import re

from ccc import db, edits, evidence, refdata
from ccc.codebuilder import icd, profee
from ccc.drg import pricing

from . import claims as cl
from .util import dotted, mid_sentence, money

RECORD_ORDER = ["facility_claim", "pro_claim", "ecqm", "psi_hac", "birth_certificate", "registry", "state_file",
                "problem_list", "hcc", "risk_model"]
CPT_NOTICE = "CPT © American Medical Association. All rights reserved."


def _iso(x):
    return evidence.iso(x) if x is not None else None


def family_of(code: str) -> str:
    if re.fullmatch(r"\d{4}[0-9FTU]", code):
        return "cpt"
    if re.fullmatch(r"[A-Z]\d{4}", code) and code[0] in "GJQS" and code not in ("G9341",):
        return "hcpcs"
    if len(code) == 7 and code[0].isdigit():
        return "icd10pcs"
    return "icd10cm"


# Short titles for procedure codes, from what each code's ICD-10-PCS table row means (root operation, body part, device
# or substance); public data, unlike CPT descriptions, which stay as codes.
PCS_TITLES = {
    "0U7C7DJ": "Cervical ripening balloon (dilation of cervix with intraluminal device, temporary)",
    "0U7C7DZ": "Cervical dilator (dilation of cervix with intraluminal device)",
    "10D00Z0": "Classical cesarean (extraction of products of conception, high)",
    "10D00Z1": "Low cervical cesarean (extraction of products of conception, low)",
    "10D00Z2": "Extraperitoneal cesarean (extraction of products of conception)",
    "10E0XZZ": "Vaginal delivery (delivery of products of conception)",
    "10907ZC": "Artificial rupture of membranes (drainage of amniotic fluid)",
    "30233N1": "Red cell transfusion (nonautologous, peripheral vein)",
    "30243N1": "Red cell transfusion (nonautologous, central vein)",
    "30233R1": "Platelet transfusion (nonautologous, peripheral vein)",
    "3E033VJ": "Oxytocin infusion (other hormone into peripheral vein)",
    "3E0234Z": "Vaccine injection into muscle (serum, toxoid and vaccine)",
    "0UT90ZZ": "Hysterectomy (resection of uterus, open)",
    "5A1955Z": "Mechanical ventilation, more than 96 hours",
    "5A1945Z": "Mechanical ventilation, 24 to 96 hours",
    "5A1935Z": "Mechanical ventilation, under 24 hours",
}


def pcs_title(code: str, on) -> str | None:
    """A short title for an ICD-10-PCS code: the plain name above, else the CMS order file's short description."""
    if code in PCS_TITLES:
        return PCS_TITLES[code]
    hit = refdata.lookup("icd10pcs", code, on) or {}
    return hit.get("short_label") or hit.get("label")


def _label(code: str, family: str, on) -> str:
    if family == "cpt":
        return profee.WORDS.get(code) or (refdata.lookup("cpt", code, on) or {}).get("label") or ""
    hit = refdata.lookup(family, code, on)
    return (hit or {}).get("label") or ""


def payload(res: dict, actions: list[dict] | None = None, finding_state: dict | None = None) -> dict:
    ev = res["ev"]
    vctx = res["vctx"]
    on = vctx.service_date
    enc = ev["encounter"]
    pat = ev.get("patient") or {}
    hosp = ev.get("hospital") or {}
    payer = ev.get("payer") or {}
    att = ev.get("attending") or {}
    findings = [_finding_view(f, finding_state) for f in res["findings"]]
    by_fid = {f["finding_id"]: f for f in findings}
    spans = _spans(res, findings)
    calendar = profee.labor_days(ev) if (ev.get("ob_delivery") or {}).get("csn") == ev["csn"] else []
    lanes = evidence.lanes(ev, spans=spans, signals=res["signals"], calendar_days=calendar,
                           baseline={"creatinine": next((r["value"] for r in reversed(ev.get("prior_lab") or [])
                                                         if r.get("test") == "creatinine"), None)})
    _signing_lags(lanes, ev)
    out = {
        "csn": ev["csn"], "case_id": ev.get("case_id"), "setting": ev.get("setting"), "template": ev.get("template"),
        "patient": {"pat_id": pat.get("pat_id"), "name": pat.get("name"), "sex": pat.get("sex"), "age": ev.get("age"),
                    "mrn": pat.get("mrn")},
        "hospital": {"hospital_id": hosp.get("hospital_id"), "name": hosp.get("name"), "short": hosp.get("short")},
        "payer": {"payer_id": payer.get("payer_id"), "name": payer.get("name"), "kind": payer.get("kind")},
        "attending": {"prov_id": att.get("prov_id"), "name": att.get("name"), "specialty": att.get("specialty")},
        "admit_ts": _iso(ev["times"].get("admit")), "discharge_ts": _iso(ev["times"].get("discharge")),
        "now_ts": _iso(res.get("now")), "tags": ["Simulated"],
        "title": (evidence.case_extras(ev.get("case_id")) or {}).get("title") if ev.get("case_id") else None,
        "service_line": ev.get("service_line"), "status": ev.get("status"),
        "adt": db.jsonable((ev.get("extras") or {}).get("adt") or []),
        "lanes": lanes,
        "codes": _codes(res, by_fid, on),
        "drg": _drg(res),
        "records": _records(res, findings),
        "findings": findings,
        "actions": actions or [],
        "versions": _versions(res),
        "links": {"mother_csn": ev["links"].get("mother_csn"), "baby_csn": ev["links"].get("baby_csn"),
                  "episode_id": ev["links"].get("episode_id")},
        "checks": db.jsonable(res["checks"]),
        "queries": [_query_view(q, res) for q in res["queries"]],
        "paths": {"A": res["path_a"], "B": {"available": True,
                                            "rules": "Clinical criteria over the structured data and sentence rules "
                                                     "over the notes"}},
    }
    for k in ("observation", "surgery", "location", "visit_type", "note_status"):
        if (ev.get("extras") or {}).get(k):
            out[k] = db.jsonable(ev["extras"][k])
    loc = _location((ev.get("extras") or {}).get("location_id"))
    if loc:
        out["location"] = loc
    d = ev.get("ob_delivery") or {}
    if d.get("csn") == ev["csn"]:
        out["ob"] = db.jsonable({"episode": ev.get("ob_episode"), "delivery": {**d, "infant_sex": _infant_sex(res)}})
    m = _mdm_view(res)
    if m:
        out["mdm"] = m
    if res.get("quality"):
        q = json_copy(res["quality"])
        if q.get("pc02"):
            q["pc02"]["finding_id"] = next((f["finding_id"] for f in res["findings"] if f["record"] == "ecqm"
                                            and "pc02" in f["finding_id"]), None)
            q["pc02"].setdefault("truth", {}).setdefault("exclusions", [])
        if q.get("pc07"):
            q["pc07"].setdefault("note", "From CMS1028v5.1 (2027 deliveries) a diagnosis with no POA indicator "
                                         "counts as not present; in CMS1028v4 it doesn't qualify. W (clinically "
                                         "undetermined) never qualifies.")
        out["quality"] = q
    if res.get("birth_certificate"):
        bc = dict(res["birth_certificate"])
        bc["differences"] = [{**d, "finding_id": _bc_fid(res, d["field"])} for d in bc.get("differences") or []]
        out["birth_certificate"] = db.jsonable(bc)
    levels = _levels(res)
    if levels:
        out["levels"] = levels
    pro = _pro_claim(res)
    if pro:
        out["pro_claim"] = pro
    contrast = _setting_contrast(res)
    if contrast:
        out["setting_contrast"] = contrast
    comp = _compliance(res)
    if comp:
        out["compliance"] = comp
    if res.get("population"):
        rows = {r["scenario"]: r for r in res.get("population_reprice") or []}
        for side, scen in (("as_billed", "as_billed"), ("recomputed", "with_findings")):
            r = rows.get(scen)
            if r and r.get("drg"):
                out["drg"][side] = {**out["drg"].get(side, {}), "drg": r["drg"], "weight": r.get("weight") or 0,
                                    "price": r.get("price") or 0, "version_id": (r.get("versions") or {}).get(
                                        "msdrg_weights") if isinstance(r.get("versions"), dict) else None,
                                    "source": "population"}
        fs = [f for f in out["findings"] if f.get("source") == "population"]
        out["population"] = {"source": "Simulated population", "findings": len(fs),
                             "dollars": round(sum(f.get("dollars_delta") or 0 for f in fs), 2),
                             "note": "This encounter has no chart in the demo, so its findings and repricing are "
                                     "shown as the population's lists record them."}
    out["receipts"] = _receipts(out, res)
    out["headline"] = _headline(res, out)
    return db.jsonable(out)


# --- pieces -------------------------------------------------------------------------------------------------------------
def _location(location_id: str | None) -> dict | None:
    if not location_id:
        return None
    import json  # noqa: PLC0415

    from ccc import paths  # noqa: PLC0415

    f = paths.CASES / "providers.json"
    if not f.exists():
        return None
    data = json.loads(f.read_text(encoding="utf-8"))
    return next((x for x in data.get("locations") or [] if x.get("location_id") == location_id), None)


def _mdm_view(res: dict) -> dict | None:
    """The decision-making behind the first visit level the engines changed (or checked), element by element."""
    lv = next((x for x in (res.get("pro") or {}).get("levels") or [] if x["computed"] != x["billed"]), None) or \
        next(iter((res.get("pro") or {}).get("levels") or []), None)
    if not lv:
        return None
    m = lv["mdm"]
    return {"billed": lv["billed"], "supported": lv["computed"], "rule": m.get("rule"),
            "elements": [{"element": name.capitalize(), "level": m[name]["level"], "basis": m[name]["basis"]}
                         for name in ("problems", "data", "risk")], "charge_id": lv["charge_id"],
            "note_id": lv.get("note_id"), "critical_care": lv.get("critical_care")}


def json_copy(x):
    import json  # noqa: PLC0415

    return json.loads(json.dumps(db.jsonable(x)))


def _bc_fid(res: dict, field: str) -> str | None:
    return next((f["finding_id"] for f in res["findings"] if f["record"] == "birth_certificate"
                 and (f.get("detail") or {}).get("field") == field), None)


# What explain.annotate adds to each finding (critical and why, its citations and how it was found).
EXPLAIN_KEYS = ("critical", "critical_reasons", "critical_reasons_text", "why", "citations", "found_by", "urgency",
                "recovery", "review", "value_from", "value_to")


def _finding_view(f: dict, state: dict | None) -> dict:
    d = f.get("detail") or {}
    st = (state or {}).get(f["finding_id"]) or {}
    view = {k: f.get(k) for k in ("finding_id", "csn", "hsp_account_id", "type", "record", "module", "summary",
                                  "code_from", "code_to", "poa_from", "poa_to", "direction", "dollars_delta",
                                  "dollars_at_risk", "scenario", "confidence", "evidence", "rule_versions", "quality",
                                  "paths", "appears_ts")}
    view["status"] = st.get("status") or f.get("status") or "open"
    if f.get("source") == "population":
        view["source"] = "population"
        view["record_source"] = ("A simulated population record. The finding is stored, without a chart to "
                                 "recompute it from.")
    view["action_ids"] = st.get("action_ids") or []
    rule = d.get("rule") or (f["rule_versions"][0] if f.get("rule_versions") else None)
    if rule:
        view["rule"] = {"rule_id": rule.get("rule_id"), "citation": rule.get("citation"),
                        "decides": rule.get("title") or ""}
    for k in ("cc_mcc", "change", "pricing", "dollars_note", "due", "mdm", "claim_id", "charge_id", "query",
              "if_answered", "field", "at_risk_scenario", "edit_message", "topic", "hcc", "note_says", "notes_searched"):
        if d.get(k) is not None:
            view[k] = d[k]
    for k in EXPLAIN_KEYS:
        v = f.get(k) if f.get(k) is not None else d.get(k)
        if v is not None:
            view[k] = v
    return db.jsonable(view)


def _spans(res: dict, findings: list[dict]) -> list[dict]:
    """Spans to draw: those that support a code or a finding, plus path A's, each with the findings that cite it."""
    pool = {s["span_id"]: s for s in res["spans_b"] + res["spans_a"]}
    wanted: dict[str, dict] = {}
    cited: dict[str, set] = {}
    for f in findings:
        for e in f.get("evidence") or []:
            sid = e.get("span_id")
            if sid:
                cited.setdefault(sid, set()).add(f["finding_id"])
            elif e.get("note_id") and e.get("start") is not None and e.get("end") is not None:
                sid = f"{e['note_id']}:{e['start']}-{e['end']}"
                cited.setdefault(sid, set()).add(f["finding_id"])
                if sid not in pool:
                    note = next((n for n in res["ev"]["notes"] + (res["ev"].get("other_notes") or [])
                                 if n["note_id"] == e["note_id"]), None)
                    if note and note["text"][e["start"]:e["end"]]:
                        pool[sid] = {"span_id": sid, "note_id": e["note_id"], "start": e["start"], "end": e["end"],
                                     "text": note["text"][e["start"]:e["end"]], "assertion": e.get("assertion") or "present",
                                     "kind": e.get("kind"), "path": "B", "csn": note.get("csn")}
    code_of = {}
    lists = [res["recomputed"]["dx"], res["built_b"]["dx"], (res.get("built_a") or {}).get("dx") or []]
    for dx in lists:
        for c in dx:
            for sid in c.get("span_ids") or []:
                code_of.setdefault(sid, c["code"])
                if sid not in pool:
                    # A code read outside the text rules' spans (the medication list behind Z79.84): drawn from its
                    # note offsets so the view can highlight what the code cites
                    made = _span_from_id(res["ev"], sid, c)
                    if made:
                        pool[sid] = made
    for sid in set(cited) | set(code_of):
        s = pool.get(sid)
        if not s:
            continue
        v = dict(s)
        v["finding_ids"] = sorted(cited.get(sid, set()))
        if sid in code_of:
            v["code"] = code_of[sid]
        wanted[sid] = v
    for s in res["spans_a"]:
        if s["span_id"] not in wanted and s.get("provider_documentation"):
            wanted[s["span_id"]] = {**s, "finding_ids": sorted(cited.get(s["span_id"], set()))}
    return list(wanted.values())


SPAN_ID = re.compile(r"^(?P<doc>.+?)(?:#(?P<turn>\d+))?:(?P<start>\d+)-(?P<end>\d+)$")


def _span_from_id(ev: dict, sid: str, code: dict) -> dict | None:
    """A note or transcript span rebuilt from its id ("<note_id>:<start>-<end>", "<transcript_id>#<turn>:<s>-<e>")."""
    m = SPAN_ID.match(sid or "")
    if not m:
        return None
    a, b = int(m.group("start")), int(m.group("end"))
    if m.group("turn") is None:
        note = next((n for n in ev["notes"] + (ev.get("other_notes") or []) if n["note_id"] == m.group("doc")), None)
        if not note or not note["text"][a:b]:
            return None
        return {"span_id": sid, "note_id": note["note_id"], "start": a, "end": b, "text": note["text"][a:b],
                "assertion": "present", "kind": "medication" if code.get("how") == "medication_list" else "condition",
                "concept": code.get("concept"), "path": "B", "csn": note.get("csn")}
    t = next((x for x in ev.get("transcripts") or [] if x["transcript_id"] == m.group("doc")), None)
    turn = next((tu for tu in (t or {}).get("turns") or [] if int(tu.get("turn") or 0) == int(m.group("turn"))), None)
    if not turn or not (turn.get("text") or "")[a:b]:
        return None
    return {"span_id": sid, "transcript_id": t["transcript_id"], "turn": int(m.group("turn")), "start": a, "end": b,
            "text": turn["text"][a:b], "assertion": "present", "concept": code.get("concept"), "path": "B"}


def _codes(res: dict, by_fid: dict, on) -> dict:
    ev = res["ev"]
    g = (res.get("grouping") or {}).get("as_billed") or {}
    sev = {s["code"]: s.get("severity_final") for s in g.get("sdx") or []}
    rec_by = {c["code"]: c for c in res["recomputed"]["dx"]}
    final = []
    status_of = {}
    for f in res["findings"]:
        if f["code_from"] and f["type"] in ("invalid_for_setting", "invalid_for_date", "edit_failure", "level",
                                            "record_mismatch", "too_vague"):
            status_of[f["code_from"]] = "invalid"
        elif f["code_from"] and f["type"] == "coded_unsupported":
            status_of[f["code_from"]] = "unsupported"
    for c in res["billed_dx"]:
        r = rec_by.get(c["code"]) or {}
        sids = r.get("span_ids") or []
        final.append({"code": c["code"], "label": _label(c["code"], "icd10cm", on), "poa": c.get("poa"), "line": c["line"],
                      "cc_mcc": _ccm(sev.get(c["code"]), c["code"], res) if g else None, "family": "icd10cm",
                      **(_cc_excluded(c["code"], (res["billed_dx"] or [{}])[0].get("code"), res) if g and c["line"] > 1
                         else {}),
                      "record": "facility_claim",
                      "appears_ts": _iso(_first_time(res, sids)), "span_ids": sids,
                      "status": status_of.get(c["code"], "coded")})
    for p in res["billed_px"]:
        final.append({"code": p["code"], "label": _label(p["code"], "icd10pcs", on), "title": pcs_title(p["code"], on),
                      "poa": None, "line": 100 + p["line"],
                      "cc_mcc": None, "family": "icd10pcs", "record": "facility_claim",
                      "appears_ts": _iso(dt.datetime.combine(p["px_date"], dt.time()) if isinstance(p.get("px_date"),
                                                                                                 dt.date) else None),
                      "span_ids": [], "status": "coded", "px_date": _iso(p.get("px_date")),
                      "done_ts": _iso(_px_time(res, p["code"]))})
    changes = (res.get("pro") or {}).get("changes") or {}
    for i, ch in enumerate(ev.get("pro_charges") or [], start=1):
        if not (ev.get("setting") in ("clinic", "emergency", "observation", "outpatient_surgery") or ch["charge_id"] in changes):
            continue
        fam = family_of(ch["code"])
        st = "invalid" if ch["charge_id"] in changes else "coded"
        final.append({"code": ch["code"], "label": _label(ch["code"], fam, ch.get("dos") or on), "poa": None,
                      "line": 200 + i, "cc_mcc": None, "family": fam, "record": "pro_claim",
                      "appears_ts": _iso(_pro_time(ev, ch)), "span_ids": [], "status": st,
                      "charge_id": ch["charge_id"], "dos": _iso(ch.get("dos")), "modifiers": ch.get("modifiers") or [],
                      "prov_id": ch.get("prov_id"), "prov": _prov_name(res, ch.get("prov_id"))})
    path_a = [{"code": c["code"], "label": c.get("label"), "span_ids": c.get("span_ids") or [], "assertion": "present"}
              for c in ((res.get("built_a") or {}).get("dx") or [])]
    path_b = [{"indicator": (s.get("concept") or s["rule_id"].replace("SIG-", "").lower()), "label": s["label"],
               "signal_ids": [s["signal_id"]], "rule_id": s["rule_id"], "met": s.get("met", True)}
              for s in res["signals"]]
    path_b += [{"indicator": c.get("concept"), "label": c.get("label"), "signal_ids": [], "code": c["code"],
                "span_ids": c.get("span_ids") or [], "source": "text_rules"} for c in res["built_b"]["dx"]]
    suggested = []
    for f in res["findings"]:
        t = f["type"]
        rec_line = (rec_by.get(f["code_to"] or "") or {}).get("line")
        base = {"finding_id": f["finding_id"], "appears_ts": _iso(f.get("appears_ts")), "record": f["record"]}
        if t == "documented_not_coded":
            ccd = (f.get("detail") or {}).get("cc_mcc") or {}
            suggested.append({**base, "code": f["code_to"], "label": _label(f["code_to"], "icd10cm", on), "action": "add",
                              "from_code": None, "family": "icd10cm", "poa_to": f["poa_to"],
                              "cc_mcc": ccd.get("level"), "line": rec_line,
                              **({"cc_mcc_excluded": True, "cc_mcc_note": ccd.get("note")} if ccd.get("pdx_excluded")
                                 else {})})
        elif t == "invalid_for_setting" and (f.get("detail") or {}).get("change"):
            ch = f["detail"]["change"]
            for code in ch.get("remove") or []:
                suggested.append({**base, "code": code, "label": _label(code, "icd10cm", on), "action": "remove",
                                  "from_code": code, "family": "icd10cm", "reason": t})
            for code in [ch.get("first_listed")] + (ch.get("add") or []):
                if code and code not in {s["code"] for s in suggested if s["finding_id"] == f["finding_id"]}:
                    suggested.append({**base, "code": code, "label": _label(code, "icd10cm", on),
                                      "action": "sequence" if code == ch.get("first_listed") else "add",
                                      "from_code": None, "family": "icd10cm", "line": rec_line,
                                      "reason": "first-listed" if code == ch.get("first_listed") else t})
        elif t in ("invalid_for_setting", "invalid_for_date", "too_vague", "coded_unsupported", "record_mismatch",
                   "level") and f["code_from"] and f["code_to"]:
            fam = "cpt" if t == "level" else "icd10cm"
            suggested.append({**base, "code": f["code_to"], "label": _label(f["code_to"], fam, on), "action": "replace",
                              "from_code": f["code_from"], "family": fam, "poa_from": f["poa_from"],
                              "poa_to": f["poa_to"], "line": rec_line,
                              "cc_mcc": ((f.get("detail") or {}).get("cc_mcc") or {}).get("to")})
        elif t in ("coded_unsupported", "edit_failure") and f["code_from"]:
            fam = "cpt" if t == "edit_failure" else "icd10cm"
            suggested.append({**base, "code": f["code_from"], "label": _label(f["code_from"], fam, on),
                              "action": "remove", "from_code": f["code_from"], "family": fam, "reason": t})
        elif t == "poa":
            suggested.append({**base, "code": f["code_from"], "label": _label(f["code_from"], "icd10cm", on),
                              "action": "poa", "from_code": f["code_from"], "family": "icd10cm",
                              "poa_from": f["poa_from"], "poa_to": f["poa_to"]})
        elif t == "sequencing":
            suggested.append({**base, "code": f["code_to"], "label": _label(f["code_to"], "icd10cm", on),
                              "action": "sequence", "from_code": f["code_from"], "family": "icd10cm",
                              "reason": "principal diagnosis"})
    recomputed = [{"code": c["code"], "label": c.get("label"), "poa": c.get("poa"), "line": c["line"],
                   "span_ids": c.get("span_ids") or [], "paths": c.get("paths") or ["B"],
                   "pending": c.get("pending", False), "rule_id": c.get("rule_id")}
                  for c in res["recomputed"]["dx"]]
    _drg_roles(final, res, "as_billed")
    _drg_roles(recomputed, res, "recomputed")
    _drg_roles(suggested, res, "recomputed")
    return db.jsonable({"final": final, "path_a": path_a, "path_b": path_b, "suggested": suggested,
                        "recomputed": recomputed,
                        "recomputed_px": [{"code": p["code"], "label": p.get("label"), "title": pcs_title(p["code"], on),
                                           "px_date": p.get("px_date"), "line": p.get("line")}
                                          for p in res["recomputed"]["px"]]})


def _px_time(res: dict, code: str):
    return next((p.get("done_ts") for p in res["recomputed"]["px"] if p["code"] == code), None)


def _prov_name(res: dict, prov_id: str | None) -> str | None:
    if not prov_id:
        return None
    a = (res["ev"].get("authors") or {}).get(prov_id) or {}
    if a.get("name"):
        return a["name"]
    try:
        return db.scalar("SELECT name FROM provider WHERE prov_id = ?", [prov_id], con=res["vctx"].con)
    except Exception:  # noqa: BLE001
        return None


def _drg_roles(entries: list[dict], res: dict, side: str) -> None:
    """Each diagnosis's part in the DRG: the principal (inpatient) or first-listed (outpatient) never counts as a CC or
    MCC; a secondary is a CC, an MCC, excluded with the principal (and why), or neither. Outpatient claims have no
    POA indicator and no CC/MCC."""
    inpatient = res["ev"].get("setting") in ("inpatient", "obstetric_inpatient", "newborn")
    g = (res.get("grouping") or {}).get(side) or {}
    sev = {x["code"]: x.get("severity_final") for x in g.get("sdx") or []}
    pdx = (g.get("pdx") or {}).get("code")
    for c in entries:
        if (c.get("family") or "icd10cm") != "icd10cm" or c.get("record") == "pro_claim" or not c.get("code"):
            continue
        first = c.get("line") == 1 or (pdx and c["code"] == pdx)
        if not inpatient:
            c["drg_role"] = "first_listed" if c.get("line") == 1 else "secondary"
            c["cc_mcc"], c["drg_role_note"] = None, None
            continue
        if first:
            c["drg_role"], c["cc_mcc"], c["drg_role_note"] = "principal", None, None
            continue
        level = c.get("cc_mcc") if "cc_mcc" in c else (_ccm(sev.get(c["code"]), c["code"], res) if g else None)
        ex = c if c.get("cc_mcc_excluded") else (_cc_excluded(c["code"], pdx, res) if g and level in ("CC", "MCC")
                                                 else {})
        if ex.get("cc_mcc_excluded"):
            c.update({"cc_mcc": level, "cc_mcc_excluded": True, "drg_role": "excluded",
                      "drg_role_note": ex.get("cc_mcc_note") or f"{level} excluded with the principal diagnosis"})
        else:
            c["cc_mcc"] = level
            c["drg_role"] = {"MCC": "mcc", "CC": "cc"}.get(level or "", "secondary")
            c["drg_role_note"] = None


def _ccm(sev: str | None, code: str, res: dict) -> str | None:
    if sev in ("MCC", "CC"):
        return sev
    lvl = db.scalar("SELECT level FROM ref_ccmcc WHERE version_id = ? AND code = ?",
                    [(res["vctx"].pick("ccmcc") or {}).get("version_id"), code], con=res["vctx"].con)
    return lvl


def _cc_excluded(code: str, pdx: str | None, res: dict) -> dict:
    """A secondary code whose CC or MCC the principal cancels (the CC exclusion list), so the view can say why a code
    marked MCC makes no DRG step."""
    from .engine import _cc_detail  # noqa: PLC0415

    try:
        d = _cc_detail(code, pdx, res)
    except Exception:  # noqa: BLE001
        return {}
    if d and d.get("pdx_excluded"):
        return {"cc_mcc_excluded": True, "cc_mcc_note": d.get("note")}
    return {}


def _first_time(res: dict, span_ids: list[str]):
    notes = {n["note_id"]: n for n in res["ev"]["notes"]}
    ts = []
    for sid in span_ids:
        n = notes.get(sid.split(":")[0])
        if n:
            ts.append(n.get("signed_ts") or n.get("service_from"))
    ts = [t for t in ts if t]
    return min(ts) if ts else None


def _pro_time(ev: dict, ch: dict):
    own = [n for n in ev["notes"] if n.get("author_id") == ch.get("prov_id")]
    if own:
        return own[0].get("signed_ts") or own[0].get("service_from")
    return dt.datetime.combine(ch["dos"], dt.time(12)) if ch.get("dos") else None


def _drg_view(g: dict | None, p: dict | None) -> dict:
    if not g:
        return {"drg": "", "title": "", "weight": 0, "price": 0, "version_id": ""}
    raw = g.get("drg_title") or (p or {}).get("drg_title") or ""
    return {"drg": g["drg"], "title": cl.sentence_case(raw), "title_cms": raw,
            "weight": (p or {}).get("weight") or 0, "price": (p or {}).get("amount") or 0,
            "version_id": cl.weight_version_id(p) or "", "mdc": g.get("mdc"), "severity": g.get("severity"),
            "grouper": g.get("grouper_run"), "grouper_version": g.get("version")}


def _drg(res: dict) -> dict:
    ev = res["ev"]
    gb, gr = (res.get("grouping") or {}).get("as_billed"), (res.get("grouping") or {}).get("recomputed")
    pb, pr = (res.get("price") or {}).get("as_billed"), (res.get("price") or {}).get("recomputed")
    if not gb:
        out = {"as_billed": {"drg": "", "title": "No DRG: this claim is paid outside the inpatient DRG system",
                             "weight": 0, "price": 0, "version_id": ""},
               "recomputed": {"drg": "", "title": "No DRG", "weight": 0, "price": 0, "version_id": ""},
               "payer_method": _outpatient_method(ev), "steps": [], "applies": False}
        op = (res.get("price") or {}).get("outpatient")
        if op:
            out["outpatient"] = {side: _apc_view(op.get(side)) for side in ("as_billed", "recomputed")}
            out["outpatient"]["delta"] = round((op["recomputed"].get("amount") or 0) - (op["as_billed"].get("amount") or 0), 2)
        return db.jsonable(out)
    method = (pb or {}).get("method")
    notes = (pb or {}).get("notes") or []
    out = {"as_billed": _drg_view(gb, pb), "recomputed": _drg_view(gr, pr), "payer_method": _method_text(pb, ev),
           "steps": _steps(res), "applies": True, "grouper_version": f"MS-DRG {gb.get('version')}",
           "grouper": gb.get("grouper_run"), "method": method, "notes": notes,
           "base_rate": base_rate(pb, res["vctx"].con),
           "delta": round(((pr or {}).get("amount") or 0) - ((pb or {}).get("amount") or 0), 2),
           "recorded": [{k: r.get(k) for k in ("kind", "drg", "weight", "price", "grouper_version", "computed_ts")}
                        for r in ev.get("account_drg") or [] if r.get("kind") == "billed"],
           "mce": res.get("mce") or {}, "ch15": res.get("ch15") or []}
    out["family"] = _dedupe_family(_drg_family(gb, res) + _drg_family(gr, res))
    out["moves_with"] = [f["code_to"] or f["code_from"] for f in res["findings"]
                         if f["record"] == "facility_claim" and (f.get("dollars_delta") or 0) != 0]
    if res["scenarios"]:
        out["scenarios"] = [{**sc, "family": _dedupe_family(_drg_family({"drg": sc["as_billed"]["drg"]}, res) +
                                                            _drg_family({"drg": sc["recomputed"]["drg"]}, res))}
                            for sc in res["scenarios"]]
    return db.jsonable(out)


def base_rate(p: dict | None, con=None) -> dict | None:
    """The base the price was built on: amount, basis, and for NC Medicaid the hospital's Medicaid id and the rate's
    effective date; for Medicare the wage index."""
    if not p or p.get("base") is None:
        return None
    out = {"amount": p.get("base"), "basis": p.get("basis")}
    if p.get("wage_index") is not None:
        out["wage_index"] = p["wage_index"]
    bv = ((p.get("versions") or {}).get("pricing_nc_medicaid_base") or {}).get("version_id")
    if bv:
        try:
            row = db.rows("SELECT medicaid_id FROM ref_nc_base_rate WHERE version_id = ? AND ccn = ? LIMIT 1",
                          [bv, p.get("ccn")], con=con)
            v = db.rows("SELECT valid_from FROM version WHERE version_id = ?", [bv], con=con)
        except Exception:  # noqa: BLE001 - the extras are optional
            row, v = [], []
        if row:
            out["medicaid_id"] = row[0]["medicaid_id"]
        if v:
            out["effective"] = v[0]["valid_from"]
    return db.jsonable(out)


def method_text(p: dict | None, ev: dict | None) -> str:
    return _method_text(p, ev or {})


def _apc_view(p: dict | None) -> dict:
    if not p:
        return {}
    return {"amount": p.get("amount"), "method": p.get("method"), "pct": p.get("pct"),
            "medicare_amount": p.get("medicare_amount", p.get("amount")), "apc": p.get("apc"),
            "lines": [{k: ln.get(k) for k in ("line", "code", "units", "si", "apc", "apc_title", "paid_apc", "payment",
                                               "status") if k in ln} for ln in p.get("lines") or []],
            "notes": p.get("notes") or [], "versions": p.get("versions"), "error": p.get("error")}


def _dedupe_family(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        if r["drg"] not in seen:
            seen.add(r["drg"])
            out.append(r)
    return sorted(out, key=lambda r: r["drg"])


def _method_text(p: dict | None, ev: dict) -> str:
    if not p:
        return ""
    m = p.get("method")
    if m == "nc_medicaid_drg":
        return ("NC Medicaid MS-DRG v44: NC relative weight x the hospital's NC Medicaid base rate. NC Medicaid health "
                "plans pay at least the fee-for-service rate.")
    if m == "medicare_ipps":
        return ("Medicare IPPS operating payment: (labor share x wage index + nonlabor share) x MS-DRG weight. Capital, "
                "IME, DSH and outliers are left out.")
    if m == "pct_medicare":
        return f"{(p.get('pct') or 1):.0%} of the Medicare IPPS operating payment (illustrative contract rate, Simulated)."
    if m == "aprdrg_placeholder":
        return "SC Medicaid pays APR-DRG v42, which is licensed; a labeled placeholder prices the MS-DRG instead."
    return m or ""


def _outpatient_method(ev: dict) -> str:
    s = ev.get("setting")
    if s == "observation":
        return ("The outpatient claim is priced from APCs. Eight hours or more of observation with an emergency visit "
                "pays the comprehensive observation APC 8011 at the plan's rate, and the diagnosis codes don't change "
                "the payment.")
    if s == "outpatient_surgery":
        return ("For outpatient surgery the hospital's claim pays the procedure's APC (a comprehensive APC packages the "
                "rest), and the surgeon's claim pays the plan's professional rate (illustrative for commercial plans).")
    return "The professional claim is priced from the physician fee schedule for the date of service, at the plan's rate."


def _drg_family(g: dict | None, res: dict) -> list[dict]:
    if not g or not g.get("drg"):
        return []
    vctx = res["vctx"]
    try:
        n = int(g["drg"])
    except ValueError:
        return []
    out = []
    for k in range(n - 2, n + 3):
        d = f"{k:03d}"
        title = cl.drg_title(d, vctx)
        if not title:
            continue
        stem = re.sub(r"\s+(with MCC|with CC|without CC/MCC|without MCC|with CC/MCC)$", "", title, flags=re.I)
        base_t = re.sub(r"\s+(with MCC|with CC|without CC/MCC|without MCC|with CC/MCC)$", "", cl.drg_title(g["drg"], vctx),
                        flags=re.I)
        if stem != base_t:
            continue
        p = cl.price(res["ev"], {"drg": d}, vctx)
        if p and p.get("amount") is not None:
            out.append({"drg": d, "title": cl.sentence_case(title), "title_cms": title, "weight": p.get("weight"),
                        "price": p.get("amount")})
    return out


def _steps(res: dict) -> list[dict]:
    gb, gr = (res.get("grouping") or {}).get("as_billed") or {}, (res.get("grouping") or {}).get("recomputed") or {}
    steps = []
    pdx = (gr.get("pdx") or {}).get("code")
    if pdx:
        steps.append({"code": pdx, "effect": f"principal diagnosis, MDC {gr.get('mdc')}"})
    fam = sorted(r["drg"] for r in _drg_family(gr, res))
    span = f" (DRGs {fam[0]}-{fam[-1]})" if len(fam) > 1 else ""
    for p in gr.get("px") or []:
        if p.get("affects_drg") in ("BOTH", "INITIAL", "FINAL"):
            stem = re.sub(r"\s+(with|without) (MCC|CC|CC/MCC)$", "", gr.get("drg_title") or "").lower()
            steps.append({"code": p["code"], "title": pcs_title(p["code"], res["vctx"].service_date),
                          "effect": f"{stem}{span}" if stem else "operating room procedure"})
    before = {s["code"]: s for s in gb.get("sdx") or []}
    old_pdx = (gb.get("pdx") or {}).get("code")
    if old_pdx and old_pdx != pdx:
        before[old_pdx] = {"severity_final": "NEITHER", "was_principal": True}
    after = {s["code"]: s for s in gr.get("sdx") or []}
    for code, s in before.items():
        if code not in after and code != pdx and s.get("severity_final") in ("MCC", "CC"):
            rep = next((f["code_to"] for f in res["findings"] if f["code_from"] == code and f["code_to"]), None)
            steps.append({"code": code, "effect": f"{s['severity_final']} removed" +
                          (f" (replaced by {dotted(rep)})" if rep else "")})
    has_mcc = any(s.get("severity_final") == "MCC" for s in after.values())
    for code, s in after.items():
        sev = s.get("severity_final")
        lvl = _ccm(None, code, res)
        if sev == "MCC":
            first_mcc = next((c for c, x in after.items() if x.get("severity_final") == "MCC"), None)
            effect = "MCC" + (f" (not excluded with {dotted(pdx)})" if code == first_mcc else "; the DRG already has one")
        elif sev == "CC":
            effect = "CC" + ("; the DRG already has an MCC" if has_mcc else "")
        elif sev in ("MCC_EXCLUDED", "CC_EXCLUDED"):
            coll = db.scalar("SELECT collection FROM ref_cc_exclusion WHERE version_id = ? AND code = ?",
                             [(res["vctx"].pick("ccmcc") or {}).get("version_id"), code], con=res["vctx"].con)
            effect = f"{sev.split('_')[0]}, excluded with principal {dotted(pdx)}" + (f" (PDX collection {coll})" if coll else "")
        elif lvl:
            effect = f"{lvl}, doesn't count here"
        else:
            if code not in before or (before.get(code) or {}).get("was_principal"):
                effect = "neither CC nor MCC" + ("; principal on the bill" if (before.get(code) or {}).get(
                    "was_principal") else "")
            else:
                continue
        steps.append({"code": code, "effect": effect})
    return steps


# Query concepts in words for the records' rows (the other concepts read fine with '_' as a space).
CONCEPT_WORDS = {"ckd": "chronic kidney disease", "aki": "acute kidney injury", "pph": "postpartum hemorrhage",
                 "gdm": "gestational diabetes", "gestational_htn": "gestational hypertension", "bmi": "BMI"}


def _records(res: dict, findings: list[dict]) -> list[dict]:
    ev = res["ev"]
    recs = []
    own = [f for f in findings if f["csn"] == ev["csn"] or f["record"] == "birth_certificate"]

    def items(record, fs):
        out = []
        for f in fs:
            if f["record"] != record:
                continue
            t = f["type"]
            if t == "documented_not_coded":
                out.append({"field": "dx", "value_record": "absent", "value_evidence": f["code_to"],
                            "finding_id": f["finding_id"]})
            elif t == "sequencing":
                out.append({"field": "principal dx", "value_record": f["code_from"], "value_evidence": f["code_to"],
                            "finding_id": f["finding_id"]})
            elif t == "poa":
                out.append({"field": f"POA {f['code_from']}", "value_record": f["poa_from"], "value_evidence": f["poa_to"],
                            "finding_id": f["finding_id"]})
            elif t == "missing_documentation":
                q = (f.get("query") or {})
                if q.get("kind") == "transcript":
                    coded = ", ".join(dotted(c) for c in q.get("coded") or [])
                    out.append({"field": q.get("topic") or q.get("condition"),
                                "value_record": f"{q.get('note_says')}" + (f" ({coded})" if coded else ""),
                                "value_evidence": f"the recording: {q.get('said')}; query pending",
                                "finding_id": f["finding_id"]})
                elif q.get("kind") == "organism":
                    codes = ", ".join(q.get("codes") or [f["code_from"] or ""])
                    out.append({"field": "organism", "value_record": f"unspecified ({codes})",
                                "value_evidence": f"{q.get('organism') or 'an organism'} on culture, not named by the "
                                                  f"provider; query pending", "finding_id": f["finding_id"]})
                else:
                    c = q.get("concept") or "query"
                    out.append({"field": CONCEPT_WORDS.get(c) or c.replace("_", " "),
                                "value_record": f["code_from"] or "absent", "value_evidence": "query pending",
                                "finding_id": f["finding_id"]})
            elif t == "level":
                out.append({"field": "level", "value_record": f["code_from"], "value_evidence": f["code_to"],
                            "finding_id": f["finding_id"]})
            elif t == "level_review":
                r = (f.get("detail") or {}).get("review") or f.get("review") or {}
                out.append({"field": "level", "value_record": f["code_from"],
                            "value_evidence": f"{r.get('if_high')} if the decision making was high, "
                                              f"{r.get('if_moderate')} if moderate", "finding_id": f["finding_id"],
                            "review": True})
            elif t == "edit_failure":
                out.append({"field": f"line {f['code_from']}", "value_record": f["code_from"],
                            "value_evidence": "removed by the edit", "finding_id": f["finding_id"]})
            elif t == "invalid_for_setting" and f.get("change"):
                out.append({"field": "first-listed dx", "value_record": f["code_from"],
                            "value_evidence": f["change"].get("first_listed"), "finding_id": f["finding_id"]})
                if f["change"].get("add"):
                    out.append({"field": "dx", "value_record": "absent", "value_evidence": ", ".join(f["change"]["add"]),
                                "finding_id": f["finding_id"]})
            else:
                out.append({"field": "dx" if record == "facility_claim" else record, "value_record": f["code_from"] or "",
                            "value_evidence": f["code_to"] or f["summary"][:80], "finding_id": f["finding_id"]})
        return out

    if ev.get("account"):
        it = items("facility_claim", own)
        label = "Facility claim (837I)" + (", newborn" if ev.get("setting") == "newborn" else "")
        recs.append({"record": "facility_claim", "label": label, "status": "differ" if it else "agree",
                     "items": it or [{"field": "dx", "value_record": ", ".join(c["code"] for c in res["billed_dx"]),
                                      "value_evidence": ", ".join(c["code"] for c in res["recomputed"]["dx"]) or
                                      "no chart evidence", "finding_id": ""}]})
    for c in ev.get("claims") or []:
        if c.get("kind") != "837P":
            continue
        ids = c.get("charge_ids") or []
        lines = [ch for ch in ev.get("pro_charges") or [] if ch["charge_id"] in ids]
        if not lines:
            continue
        fs = [f for f in own if f["record"] == "pro_claim" and ((f.get("claim_id") in (c["claim_id"], None)) and
                                                                 (f.get("detail") or {}) is not None)]
        fs = [f for f in fs if f.get("claim_id") == c["claim_id"] or f["type"] == "missing_documentation"]
        it = items("pro_claim", fs)
        dxs = list(dict.fromkeys(d for ch in lines for d in ch.get("dx") or []))
        dx_row = {"field": "dx", "value_record": ", ".join(dxs), "value_evidence": ", ".join(dxs), "finding_id": ""}
        # Only a coder's review is open (no difference asserted): the claim is under review, its diagnoses agree
        flags = [i.pop("review", False) for i in it]
        review = bool(it) and all(flags)
        recs.append({"record": "pro_claim", "label": f"Professional claim {c['claim_id']}",
                     "status": "review" if review else "differ" if it else "agree",
                     "items": it + [dx_row] if review else it or [
                         {"field": "codes", "value_record": ", ".join(ch["code"] for ch in lines),
                          "value_evidence": ", ".join(ch["code"] for ch in lines), "finding_id": ""},
                         {**dx_row, "value_record": ", ".join(sorted(dxs)), "value_evidence": ", ".join(sorted(dxs))}]})
    pend = [ch for ch in ev.get("pro_charges") or [] if not any(ch["charge_id"] in (c.get("charge_ids") or [])
                                                                for c in ev.get("claims") or [])]
    if pend:
        it = items("pro_claim", [f for f in own if f["record"] == "pro_claim" and f["type"] == "missing_documentation"])
        recs.append({"record": "pro_claim", "label": "Pended professional charge", "status": "differ" if it else "agree",
                     "items": it or [{"field": "dx", "value_record": ", ".join(sorted({d for ch in pend for d in ch["dx"]})),
                                      "value_evidence": "matches the draft", "finding_id": ""}]})
    q = res.get("quality") or {}
    if q.get("pc02"):
        it = items("ecqm", own)
        recs.append({"record": "ecqm", "label": f"PC-02 Cesarean Birth ({q['pc02']['version']})",
                     "status": "differ" if it else "agree",
                     "items": [{**i, "field": "parity", "value_record": f"{q['pc02']['parity_recorded']} (delivery summary)",
                                "value_evidence": f"{q['pc02']['parity_prenatal']} before this birth"} for i in it] or
                     [{"field": "denominator", "value_record": str(q["pc02"]["as_recorded"]["denominator"]),
                       "value_evidence": str(q["pc02"]["truth"]["denominator"]), "finding_id": ""}]})
    if q.get("pc07"):
        p7 = q["pc07"]
        recs.append({"record": "ecqm", "label": f"PC-07 Severe Obstetric Complications ({p7['version']})", "status": "agree",
                     "items": [{"field": "07a", "value_record": "numerator" if p7["pc07a"]["numerator"] else "not in numerator",
                                "value_evidence": "numerator" if p7["pc07a"]["numerator"] else "not in numerator",
                                "finding_id": ""},
                               {"field": "07b", "value_record": "numerator" if p7["pc07b"]["numerator"] else "not in numerator",
                                "value_evidence": "numerator" if p7["pc07b"]["numerator"] else "not in numerator",
                                "finding_id": ""}]})
    bc = res.get("birth_certificate")
    if bc:
        it = [{"field": d["field"].split(".")[-1].replace("_", " "), "value_record": "unchecked" if d["worksheet"] is False
               else str(d["worksheet"]), "value_evidence": d.get("shown") or str(d["evidence"]),
               "finding_id": _bc_fid(res, d["field"]) or ""}
              for d in bc.get("differences") or []]
        recs.append({"record": "birth_certificate", "label": "NC birth certificate worksheet",
                     "status": "differ" if it else "agree", "items": it or [
                         {"field": "worksheet", "value_record": "matches", "value_evidence": "chart", "finding_id": ""}]})
    pl = [f for f in own if f["record"] == "problem_list"]
    if pl:
        recs.append({"record": "problem_list", "label": "Problem list", "status": "differ",
                     "items": [{"field": "problems", "value_record": ", ".join(r["code"] for r in ev.get("problem_list") or []),
                                "value_evidence": f"{f['code_to']} documented by a provider", "finding_id": f["finding_id"]}
                               for f in pl]})
    if ev.get("account") and ev.get("setting") in ("inpatient", "obstetric_inpatient") and ev["hospital"].get("state") == "NC":
        fac = next((r for r in recs if r["record"] == "facility_claim"), None)
        if fac:
            recs.append({"record": "state_file", "label": "NC discharge data", "status": fac["status"],
                         "items": [{"field": "dx", "value_record": ", ".join(c["code"] for c in res["billed_dx"]),
                                    "value_evidence": ", ".join(c["code"] for c in res["recomputed"]["dx"]),
                                    "finding_id": next((i["finding_id"] for i in fac["items"] if i["finding_id"]), "")}]})
    recs.sort(key=lambda r: RECORD_ORDER.index(r["record"]) if r["record"] in RECORD_ORDER else 99)
    return recs


def _versions(res: dict) -> dict:
    vctx = res["vctx"]
    ev = res["ev"]
    fams = ["icd10cm"]
    if ev.get("setting") in ("inpatient", "obstetric_inpatient", "newborn"):
        fams += ["icd10pcs", "msdrg", "ccmcc", "mce"]
        p = (res.get("price") or {}).get("as_billed") or {}
        fams += list((p.get("versions") or {}).keys())
    if ev.get("pro_charges"):
        fams += ["cpt", "hcpcs", "pricing_pfs"]
    fams += ["coding_guideline"]
    if any(f["type"] in ("edit_failure",) for f in res["findings"]):
        fams += ["ncci"]
    sel = vctx.selected(list(dict.fromkeys(fams)))
    for pol in {(x["rule_versions"][0]["rule_id"], x["rule_versions"][0]["version_id"]) for x in res["checks"]
                if x.get("kind") == "payer_policy" and x.get("rule_versions")}:
        v = db.rows("SELECT * FROM version WHERE version_id = ?", [pol[1]], con=vctx.con)
        if v:
            v = v[0]
            sel.append({"family": "payer_policy", "version_id": v["version_id"], "label": v.get("label"),
                        "valid_from": v.get("valid_from"), "valid_to": v.get("valid_to"),
                        "recorded_at": v.get("recorded_at"), "deployed_on": v.get("deployed_on")})
    for vid in sorted({s.get("version_id") for s in res["signals"] if s.get("version_id")}):
        v = db.rows("SELECT * FROM version WHERE version_id = ?", [vid], con=vctx.con)
        if v:
            v = v[0]
            sel.append({"family": "signal_criteria", "version_id": vid, "label": v.get("label"),
                        "valid_from": v.get("valid_from"), "valid_to": v.get("valid_to"),
                        "recorded_at": v.get("recorded_at"), "deployed_on": v.get("deployed_on")})
    return db.jsonable({"mode": res.get("mode"), "as_of": res.get("as_of"), "service_date": vctx.service_date,
                        "pinned": res.get("version"), "shift_days": res.get("shift_days") or 0, "selected": sel})


def _query_view(q: dict, res: dict) -> dict:
    fid = next((f["finding_id"] for f in res["findings"] if f["type"] == "missing_documentation" and
                ((f.get("detail") or {}).get("query") or {}).get("condition") == q["condition"]), None)
    return db.jsonable({"finding_id": fid, "condition": q["condition"], "concept": q["concept"], "kind": q["kind"],
                        "indicators": q["indicators"], "rule_id": q.get("rule_id"), "ts": q.get("ts"),
                        "prov_id": (q.get("to") or {}).get("prov_id") or (res["ev"].get("attending") or {}).get("prov_id"),
                        "format": "multiple_choice", "status": "candidate"})


def _levels(res: dict) -> list[dict]:
    out = []
    ev = res["ev"]
    for lv in (res.get("pro") or {}).get("levels") or []:
        fam = lv["family"]
        codes = list(profee.FAMILIES[fam].values())
        setting = "facility" if fam == "emergency" else "nonfacility"
        ch = next(c for c in ev["pro_charges"] if c["charge_id"] == lv["charge_id"])
        rungs = []
        for c in codes:
            try:
                amt = pricing.price_professional({"code": c, "dos": ch["dos"], "setting": setting,
                                                  "modifiers": ch.get("modifiers") or []},
                                                 ev["encounter"].get("payer_id"), res["vctx"].pricing_ctx())["amount"]
            except Exception:  # noqa: BLE001
                amt = None
            rungs.append({"code": c, "label": profee.WORDS.get(c, ""), "amount": amt})
        f = next((x for x in res["findings"] if x["type"] == "level" and (x.get("detail") or {}).get("charge_id")
                  == lv["charge_id"]), None)
        amt = {r["code"]: r["amount"] for r in rungs}
        if all(r["amount"] is None for r in rungs):
            continue
        pfs = _pfs_version(ch["dos"], res)
        item = {"id": lv["charge_id"], "record": "pro_claim",
                "label": f"{_prov_name(res, lv.get('prov_id')) or 'The physician'}'s visit level", "rungs": rungs,
                "billed": lv["billed"], "recomputed": lv["computed"],
                "delta": round((amt.get(lv["computed"]) or 0) - (amt.get(lv["billed"]) or 0), 2),
                "finding_id": f["finding_id"] if f else None, "mdm": lv["mdm"], "pending": lv["pending"],
                "version_id": pfs, "check_id": next((c["check_id"] for c in res["checks"] if c["kind"] == "em_level"
                                                     and lv["billed"] in str(c.get("summary"))), None),
                "note": f"The {_pfs_words(pfs)} for the date of service, North Carolina, "
                        f"{'facility' if setting == 'facility' else 'office'} rates at the plan's percentage"}
        addon = next((c for c in ev["pro_charges"] if c.get("code") == "G2211" and c.get("dos") == ch.get("dos")), None)
        if addon:
            try:
                a_amt = pricing.price_professional({"code": "G2211", "dos": ch["dos"], "setting": setting},
                                                   ev["encounter"].get("payer_id"), res["vctx"].pricing_ctx())["amount"]
            except Exception:  # noqa: BLE001
                a_amt = None
            item["addon"] = {"code": "G2211", "label": "Visit complexity add-on", "amount": a_amt}
        out.append(item)
    for pc in res.get("pro_claims") or []:
        if not pc.get("touched") or not pc.get("before") or not pc.get("after"):
            continue
        if any(o["id"] == pc["claim_id"] for o in out):
            continue
        b, a = pc["before"], pc["after"]
        if [ln["code"] for ln in b["lines"]] == [ln["code"] for ln in a["lines"]]:
            continue
        out.append({"id": pc["claim_id"], "record": "pro_claim", "label": "The surgeon's claim, allowed amount"
                    if res["ev"].get("setting") == "outpatient_surgery" else "The claim's allowed amount", "kind": "pair",
                    "lines": {ln["code"]: ln.get("medicare_full", ln.get("medicare")) for ln in b["lines"]},
                    "version_id": (b["lines"][0].get("version_id") if b["lines"] else None),
                    "rungs": [{"code": "+".join(ln["code"] for ln in b["lines"]), "label": "As billed",
                               "amount": b["allowed"]},
                              {"code": "+".join(ln["code"] for ln in a["lines"]), "label": "With the edit applied",
                               "amount": a["allowed"]}],
                    "note": _pair_note(res, b),
                    "billed": "+".join(ln["code"] for ln in b["lines"]),
                    "recomputed": "+".join(ln["code"] for ln in a["lines"]), "delta": pc.get("delta"),
                    "finding_id": next((x["finding_id"] for x in res["findings"] if (x.get("detail") or {}).get("claim_id")
                                        == pc["claim_id"]), None), "notes": b.get("notes")})
    return db.jsonable(out)


def _pair_note(res: dict, priced: dict) -> str:
    pid = res["ev"]["encounter"].get("payer_id")
    pay = res["ev"].get("payer") or {}
    pct = priced.get("pct_of_medicare")
    ver = priced["lines"][0].get("version_id") if priced.get("lines") else None
    return (f"{pay.get('name') or pid} modeled at {round((pct or 1) * 100)}% of the {_pfs_words(ver)} with "
            f"the endoscopy rule (illustrative)")


def _pfs_words(version_id: str | None) -> str:
    """'pfs-cy2026' -> 'CY2026 physician fee schedule': the version in words for a sentence (its id stays in
    version_id)."""
    m = re.search(r"cy(\d{4})", version_id or "")
    return f"CY{m.group(1)} physician fee schedule" if m else "physician fee schedule"


def _pfs_version(dos, res: dict) -> str | None:
    try:
        from ccc import rules  # noqa: PLC0415

        v = rules.select_version("pricing_pfs", dos, con=res["vctx"].con)
        return (v or {}).get("version_id")
    except Exception:  # noqa: BLE001
        return None


def _transition_view(ev: dict, d: dict, lines: list[dict], move_days: int, em_from: dt.date | None,
                     shift_days: int) -> dict:
    """How the 2027 claim treats the pregnancy: due date and gestational age after the shift, which visits stay on
    2026 codes, new against established, and whether labor days were separate services.

    move_days is what still has to be added to this record's dates (0 in a replay, whose record was already moved);
    shift_days is the whole shift, reported as it is."""
    ep = ev.get("ob_episode") or {}
    edd = ep.get("edd")
    edd = edd if isinstance(edd, dt.date) or edd is None else dt.date.fromisoformat(str(edd)[:10])
    edd27 = (edd + dt.timedelta(days=move_days)) if edd else None
    start = profee.labor_start(ev) or d.get("delivery_ts")
    labor27 = (start + dt.timedelta(days=move_days)).date() if start else None
    birth27 = (d["delivery_ts"] + dt.timedelta(days=move_days)).date() if d.get("delivery_ts") else None
    pkg = next((ln for ln in lines if ln["code"] in ("59425", "59426")), None)
    visits = [ln for ln in lines if "TH" in (ln.get("modifiers") or []) and not ln.get("forecast")]
    cut = em_from or dt.date(2027, 1, 1)
    new_pt = [ln for ln in visits if "new patient" in (ln.get("what") or "")]
    first_seen = min((v for v in [ln["date"] for ln in visits] + ((pkg or {}).get("visits") or [])), default=None)
    out = {"shift_days": shift_days,
           "shift_basis": (f"Care moved {shift_days} days so labor starts on {labor27.day} {labor27:%B %Y}"
                           + (f" and the delivery falls on {birth27.day} {birth27:%B %Y}" if birth27 and birth27 != labor27
                              else "") + "." if shift_days and labor27 else None),
           "edd": edd27, "gestational_age_at_delivery": (f"{d.get('ga_weeks')}w{d.get('ga_days') or 0}d"
                                                         if d.get("ga_weeks") is not None else None),
           "transition": (f"{len((pkg or {}).get('visits') or [])} visits fall before {cut.day} {cut:%B %Y} and stay "
                          f"under the 2026 rules ({pkg['code']}); {len(visits)} visits from "
                          f"{dt.date.fromisoformat(visits[0]['date']):%-m/%-d} are E/M visits with TH."
                          if pkg and visits else None),
           "patient_status": ("Established at every E/M visit, since the group's obstetricians saw her from "
                              f"{dt.date.fromisoformat(first_seen):%-m/%-d/%Y}, within 3 years (CPT new versus "
                              f"established patient rule)." if visits and not new_pt and first_seen else
                              "New patient at the first E/M visit (no visit with the group in 3 years)." if new_pt
                              else None),
           "not_continuous": ("The physicians saw her at intervals overnight rather than in continuous attendance, so "
                              "each calendar date is its own labor service." if not profee.continuous_attendance(ev)
                              else "Continuous attendance across midnight is one labor service on the first date.")}
    return out


def _infant_sex(res: dict) -> str | None:
    baby = res["ev"].get("baby_encounter") or {}
    if baby.get("sex"):
        return baby["sex"]
    if baby.get("pat_id") and res["vctx"].con is not None:
        try:
            return db.scalar("SELECT sex FROM patient WHERE pat_id = ?", [baby["pat_id"]], con=res["vctx"].con)
        except Exception:  # noqa: BLE001
            return None
    return None


NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


def _n(k: int) -> str:
    return NUMBER_WORDS.get(k, str(k))


def _headline(res: dict, out: dict) -> dict:
    """The encounter's headline, one sentence with its numbers and no colon reveal. `parts` mirror the text for the view:
    plain strings, and {value, format, tone, receipts} for each number."""
    ev = res["ev"]
    d = out.get("drg") or {}
    fs = [f for f in out.get("findings") or [] if (f.get("csn") or ev["csn"]) == ev["csn"]]
    ab, rc = d.get("as_billed") or {}, d.get("recomputed") or {}
    moves = bool(ab.get("drg")) and ab.get("drg") != rc.get("drg")
    rec = ["as_billed", "recomputed"]
    # One encounter's amounts are read to the cent, so every number in a sentence carries cents.
    usd = (lambda v, tone="blue", fmt="usd_cents", receipts=None: {"value": round(abs(v), 2), "format": fmt,
                                                                  "tone": tone,
                                                                  **({"receipts": receipts} if receipts else {})})
    parts: list = []
    when: dict = {}
    pc = out.get("pro_claim") or {}
    levels = out.get("levels") or []
    lv = next((x for x in levels if x.get("billed") != x.get("recomputed")), None)
    tmpl = ev.get("template")
    if tmpl == "births" and (out.get("versions") or {}).get("mode") == "reprice" and pc.get("difference") and \
            pc.get("year") == "CY2027":
        day = ev["ob_delivery"]["delivery_ts"]
        parts = [f"Under CPT 2027 the same care, delivered on {day.day} {day:%B}, bills {len(pc.get('lines') or [])} "
                 f"services worth ", usd(pc["total"]), f" against {money(pc['compare']['total'])} under CY2026, ",
                 usd(pc["difference"]), " more." if pc["difference"] > 0 else " less."]
    elif tmpl == "births" and moves:
        delta = (rc.get("price") or 0) - (ab.get("price") or 0)
        outside = len({r["record"] for r in out.get("records") or [] if r.get("status") != "agree"
                       and r.get("record") != "facility_claim"})
        parts = [f"The delivery recodes from DRG {ab['drg']} to {rc['drg']}, ",
                 usd(delta, "accent" if delta < 0 else "blue", receipts=rec), " less" if delta < 0 else " more"]
        parts.append(f", and {_n(outside)} record{'s' if outside != 1 else ''} outside the claim need"
                     f"{'' if outside != 1 else 's'} corrections before their deadlines." if outside else ".")
    elif tmpl == "newborn" and any(f.get("code_from") and f.get("code_to") for f in fs):
        f = next(f for f in fs if f.get("code_from") and f.get("code_to"))
        parts = [f"The newborn claim carries {dotted(f['code_from'])} where the record supports "
                 f"{dotted(f['code_to'])}, and DRG {ab.get('drg') or rc.get('drg')} "
                 + (f"moves to {rc['drg']}." if moves else "stays.")]
    elif ab.get("drg") and not moves and any(f["type"] == "documented_not_coded" for f in fs):
        missed = sum(1 for f in fs if f["type"] == "documented_not_coded")
        mcc = next((s for s in (res.get("grouping") or {}).get("as_billed", {}).get("sdx") or []
                    if s.get("severity_final") == "MCC" and s.get("affects_drg") in ("BOTH", "INITIAL", "FINAL")), None)
        why = ""
        if mcc:
            word = mid_sentence((_label(mcc["code"], "icd10cm", res["vctx"].service_date) or "").split(",")[0])
            why = f" because {word or dotted(mcc['code'])} already supplies its MCC"
        parts = [f"{_n(missed).capitalize()} documented diagnos{'is is' if missed == 1 else 'es are'} missing from the "
                 f"final codes, and the DRG stays at {ab['drg']}{why}"]
        sc = next((s for s in d.get("scenarios") or [] if not str(s.get("id", "")).startswith("if_answered")), None)
        if sc and sc.get("delta"):
            parts += ["; ", usd(sc["delta"]), f" depends on {'it' if missed == 1 else 'them'} "
                                              f"{mid_sentence(sc.get('label') or 'on review')}."]
        else:
            parts.append(".")
    elif tmpl == "emergency" and lv:
        setting_f = next((f for f in fs if f["type"] == "invalid_for_setting"), None)
        down = (lv.get("delta") or 0) < 0
        head = ""
        if setting_f:
            quote = next((e.get("quote") for e in setting_f.get("evidence") or [] if e.get("quote")
                          and re.search(r"suspected|probable|possible|likely", e["quote"], re.I)), None)
            what = re.sub(r"\s+", " ", quote or "the diagnosis").strip().rstrip(".")
            what = re.sub(r"\b(?:community-acquired )", "", what, flags=re.I)
            plain = re.sub(r"^(?:suspected|probable|possible|likely)\s+", "", what, flags=re.I)
            head = (f"{what[:1].upper() + what[1:]} is coded as {plain} on the observation claim, where only its signs "
                    f"may be, and ")
        parts = [head + f"the emergency visit comes {'down' if down else 'up'} one level, ",
                 usd(lv.get("delta") or 0, "accent" if down else "blue", "usd_cents", rec), " less." if down else " more."]
    elif lv and lv.get("kind") == "pair":
        kept = set(str(lv.get("recomputed") or "").split("+"))
        off = [c for c in str(lv.get("billed") or "").split("+") if c not in kept]
        parts = [f"Removing the bundled {', '.join(off)} lowers the surgeon's allowed amount by ",
                 usd(lv.get("delta") or 0, "accent", "usd_cents", rec), "."]
        when = {"replacement_claim": ", and a replacement claim goes out."}
    elif moves:
        delta = (rc.get("price") or 0) - (ab.get("price") or 0)
        n_ch = sum(1 for f in fs if f.get("dollars_delta") is not None)
        parts = [f"One reprice with {_n(n_ch)} change{'s' if n_ch != 1 else ''} moves DRG {ab['drg']} to DRG {rc['drg']}, ",
                 usd(delta, "accent" if delta < 0 else "blue", receipts=rec), " less." if delta < 0 else " more."]
    elif lv:
        down = (lv.get("delta") or 0) < 0
        parts = [f"{lv.get('label') or 'The visit level'} moves from {lv['billed']} to {lv['recomputed']}, ",
                 usd(lv.get("delta") or 0, "accent" if down else "blue", "usd_cents", rec), " less." if down else " more."]
    elif tmpl == "clinic" and out.get("queries"):
        n = len(out["queries"])
        pend = bool((ev.get("encounter") or {}).get("note_status") or res.get("pending"))
        stand = next((x for x in levels), None)
        parts = [f"{_n(n).capitalize()} question{'s go' if n != 1 else ' goes'} to the physician "
                 + ("before she signs today's note" if pend and (ev.get("patient") or {}).get("sex") == "F" else
                    "before the note is signed" if pend else "before the claim goes out")
                 + (f", and the visit level of {stand['billed']} stands." if stand and stand.get("billed") ==
                    stand.get("recomputed") else ".")]
    elif any(f["type"] == "documented_not_coded" for f in fs):
        missed = sum(1 for f in fs if f["type"] == "documented_not_coded")
        parts = [f"The claim leaves out {_n(missed)} diagnos{'is' if missed == 1 else 'es'} the notes document."]
    elif fs:
        parts = [f"{_n(len(fs)).capitalize()} finding{'s' if len(fs) != 1 else ''} on this stay, each with its receipts."]
    else:
        parts = ["The claim and the evidence agree on this stay."]
    h = {"text": _headline_text(parts), "parts": parts}
    if when:
        h["when_action"] = when
    return finish_headline({"headline": h, "actions": out.get("actions") or []})["headline"]


def _headline_text(parts: list) -> str:
    return "".join(p if isinstance(p, str) else (("+" if p.get("format") == "signed_usd" and p["value"] > 0 else "")
                                                 + money(p["value"])) for p in parts)


def finish_headline(body: dict) -> dict:
    """Add the clause an action brings ("and a replacement claim goes out") once the actions are known."""
    h = body.get("headline") or {}
    kinds = {a.get("kind") for a in body.get("actions") or []}
    for kind, clause in (h.get("when_action") or {}).items():
        if kind in kinds and h["parts"] and h["parts"][-1] == ".":
            h["parts"] = h["parts"][:-1] + [clause]
            h["text"] = _headline_text(h["parts"])
            h["when_action"] = {k: v for k, v in h["when_action"].items() if k != kind}
    return body


def _lag(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if m else f"{h} h"


def _signing_lags(lanes: dict, ev: dict) -> None:
    """Operative and anesthesia notes: how long after the procedure ended they were signed, in one phrasing."""
    surgery = ((ev.get("extras") or {}).get("surgery") or {})
    end_s = surgery.get("procedure_end")
    d = ev.get("ob_delivery") or {}
    for n in lanes.get("notes") or []:
        if n.get("kind") not in ("op", "anesthesia") or not n.get("signed_ts"):
            continue
        end = end_s
        if not end and n.get("kind") == "anesthesia" and d.get("epidural_ts") and \
                str(n.get("service_from") or "")[:16] == str(evidence.iso(d["epidural_ts"]) or "")[:16]:
            end = d["epidural_ts"]  # the labor epidural: the procedure ends with its placement
        if not end:
            continue
        a = end if isinstance(end, dt.datetime) else dt.datetime.fromisoformat(str(end)[:19])
        b = dt.datetime.fromisoformat(str(n["signed_ts"])[:19])
        if b < a:
            continue
        mins = round((b - a).total_seconds() / 60)
        n["signing"] = {"from": "procedure_end", "from_ts": a.isoformat(timespec="seconds"), "minutes": mins,
                        "text": f"signed {_lag(mins)} after the procedure ended"}


def _md(d) -> str:
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def _em_visits_from(res: dict) -> dt.date | None:
    """The date from which the payer wants prenatal visits of a 2027 delivery billed as E/M with TH (NC Medicaid and
    Blue Cross NC: 1 September 2026); None leaves the CPT date, 1 January 2027."""
    ev = res["ev"]
    d = ev.get("ob_delivery") or {}
    try:
        pols = edits.payer_policies(ev, d["delivery_ts"].date(), con=res["vctx"].con, mode="reprice")
    except Exception:  # noqa: BLE001
        return None
    for p in pols:
        body = p.get("body") or {}
        if any(k.startswith("prenatal_visits") for k in body) and p.get("valid_from"):
            vf = p["valid_from"]
            return vf if isinstance(vf, dt.date) else dt.date.fromisoformat(str(vf)[:10])
    return None


def _pro_claim(res: dict) -> dict | None:
    """Maternity: the delivering group's claim under the rules for its date, and the same care under the other year."""
    ev = res["ev"]
    d = ev.get("ob_delivery") or {}
    if d.get("csn") != ev["csn"] or not d.get("delivery_ts"):
        return None
    year = d["delivery_ts"].year
    pid = ev["encounter"].get("payer_id")
    con = res["vctx"].con
    prenatal = [{"date": o["admit_ts"].date().isoformat(), "csn": o["csn"], "new_patient": o.get("new_patient"),
                 "em_code": o.get("em_code"), "minutes": o.get("minutes") or o.get("total_time_min")}
                for o in ev.get("other_encounters") or []
                if o.get("setting") == "clinic" and o.get("admit_ts") and o["admit_ts"] < d["delivery_ts"]]
    em_from = _em_visits_from(res)

    def priced(lines):
        tot = 0.0
        out = []
        for ln in lines:
            # Office-based care (prenatal packages and visits, outpatient postpartum visits) takes the nonfacility rate
            setting = ln.get("setting") or ("nonfacility" if "TH" in (ln.get("modifiers") or []) else "facility")
            try:
                amt = pricing.price_professional({"code": ln["code"], "dos": ln["date"], "setting": setting,
                                                  "modifiers": ln.get("modifiers") or [], "units": ln.get("units") or 1},
                                                 pid, res["vctx"].pricing_ctx())["amount"]
            except Exception:  # noqa: BLE001
                amt = None
            out.append({**ln, "amount": amt})
            tot += amt or 0
        return out, round(tot, 2)

    cur, cur_total = priced(profee.maternity_lines(ev, year, prenatal=prenatal, em_from=em_from))
    moved = res.get("shift_days") or 0
    other_year = 2027 if year < 2027 else 2026
    if other_year == 2027:
        shift_days = (dt.date(2027, 1, 1) - (d.get("labor_start_ts") or d["delivery_ts"]).date()).days
        alt_lines = profee.maternity_lines(ev, 2027, shift_days, prenatal, em_from)
    else:
        # A replay moved the care into 2027: compare with the claim as it was billed on the real dates.
        shift_days = -moved
        alt_lines = profee.maternity_lines(ev, 2026, shift_days, prenatal, em_from)
    alt, alt_total = priced(alt_lines)
    t26, t27 = (cur_total, alt_total) if year < 2027 else (alt_total, cur_total)
    assumption = None
    days = moved if (year >= 2027 and moved) else shift_days if other_year == 2027 else 0
    if days:
        ep = ev.get("ob_episode") or {}
        edd = ep.get("edd")
        edd = edd if isinstance(edd, dt.date) or edd is None else dt.date.fromisoformat(str(edd)[:10])
        if edd is not None and year >= 2027 and moved:
            edd_was, edd_now = edd - dt.timedelta(days=moved), edd
        elif edd is not None:
            edd_was, edd_now = edd, edd + dt.timedelta(days=days)
        else:
            edd_was = edd_now = None
        ga = (f" and she still delivers at {d.get('ga_weeks')}w{d.get('ga_days') or 0}d"
              if d.get("ga_weeks") is not None else "")
        assumption = (f"The due date ({_md(edd_was)} becomes {_md(edd_now)}), the prenatal visits and the stay all "
                      f"moved {days} days, so labor starts on 1 January 2027{ga}."
                      if edd_was else
                      f"The whole pregnancy moved {days} days, prenatal visits included, so labor starts on "
                      f"1 January 2027{ga}.")
    # As billed in 2026 the record still has to move; a 2027 replay's record was already moved by `moved` days
    move_now = shift_days if other_year == 2027 else 0
    shifted = shift_days if other_year == 2027 else (moved if year >= 2027 else 0)
    lines27 = alt_lines if other_year == 2027 else profee.maternity_lines(ev, 2027, prenatal=prenatal, em_from=em_from)
    pkg = next((c for c in res["checks"] if c["kind"] == "maternity_package"), None)
    glob = next((ch for ch in ev.get("pro_charges") or [] if ch.get("code") in ("59400", "59510", "59610", "59618")), None)
    claim = next((c for c in ev.get("claims") or [] if glob and glob["charge_id"] in (c.get("charge_ids") or [])), None)
    trans27 = _transition_view(ev, d, lines27, move_now, em_from, shifted)
    return db.jsonable({
        "label": "The obstetric group's claims" if year >= 2027 else "The obstetric group's claim",
        "status": (claim or {}).get("status") or (glob or {}).get("status"),
        "package": ({"status": pkg["result"], "bill_after": pkg["detail"].get("bill_after"),
                     "f_codes": pkg["detail"].get("f_codes"), "summary": pkg["summary"]} if pkg else None),
        "transition_2027": trans27,
        "year": f"CY{year}", "delivery_date": d["delivery_ts"].date(),
        "lines": cur, "total": cur_total, "version_id": f"cpt-{year}", "cpt_notice": CPT_NOTICE,
        "calendar_days": profee.labor_days(ev), "assumption": assumption if year >= 2027 else None,
        "compare": {"year": f"CY{other_year}", "shift_days": shift_days, "lines": alt, "total": alt_total,
                    "calendar_days": profee.labor_days(ev, shift_days) if other_year == 2027 else [],
                    "assumption": assumption if other_year == 2027 else None},
        "difference": round(t27 - t26, 2),
        "pct_of_medicare": ((pricing._payer(pid, con).get("pricing") or {}).get("professional") or {}).get("pct"),
        "sources": [{"rule_id": r["rule_id"], "citation": r.get("citation"), "version_id": r.get("version_id")}
                    for r in res["rv"].many("CPT2027-LABOR", "NCMEDICAID-MATERNITY-2027")] +
                   [{"version_id": x, "citation": "Medicare physician fee schedule relative value file"}
                    for x in (_pfs_version(dt.date(2026, 6, 1), res), _pfs_version(dt.date(2027, 6, 1), res)) if x],
        "note": "Professional rates at the plan's percentage of the Medicare physician fee schedule for North Carolina "
                "(illustrative); CY2026 rates for 2026 dates, CY2027 rates for 2027 dates."})


def _setting_contrast(res: dict) -> dict | None:
    """How the same words would code at an inpatient discharge, for an outpatient stay that dropped an uncertain
    diagnosis (GL-UNCERTAIN-INPATIENT against GL-UNCERTAIN-OUTPATIENT)."""
    ev = res["ev"]
    if ev.get("setting") not in ("observation", "emergency") or not any(
            d["reason"] == "uncertain_outpatient" for d in res["recomputed"]["dropped"]):
        return None
    vctx = res["vctx"]
    ctx = icd.ctx_from_evidence(ev, service_date=vctx.service_date, con=vctx.con)
    ctx.setting = "inpatient"
    ctx.inpatient_order = ev["times"].get("observation_order") or ev["times"]["admit"]
    built = icd.build(ev, res["spans_b"], ctx, res["signals"], include_pending=True)
    g = cl.group(ev, built["dx"], [], vctx)
    p = cl.price(ev, g, vctx)
    words = next((d for d in res["recomputed"]["dropped"] if d["reason"] == "uncertain_outpatient"), {})
    quote = next((s["text"] for s in res["spans_b"] if s["span_id"] in set(words.get("span_ids") or [])
                  and s.get("section") in ("impression", "discharge_diagnoses", "assessment_plan")), "")
    return db.jsonable({
        "words": re.sub(r"\s+", " ", quote).strip(),
        "as_coded_here": {"setting": ev.get("setting"), "rule_versions": res["rv"].many("GL-UNCERTAIN-OUTPATIENT"),
                          "codes": [c["code"] for c in res["recomputed"]["dx"]],
                          "price": (((res.get("price") or {}).get("outpatient") or {}).get("recomputed") or {}).get("amount"),
                          "apc": next((ln.get("paid_apc") for ln in ((((res.get("price") or {}).get("outpatient") or {})
                                                                      .get("recomputed") or {}).get("lines") or [])
                                       if ln.get("paid_apc")), None),
                          "payment": "Comprehensive observation APC; the diagnosis doesn't change it."},
        "if_inpatient": {"setting": "inpatient", "rule_versions": res["rv"].many("GL-UNCERTAIN-INPATIENT"),
                         "codes": [c["code"] for c in built["dx"]], "poa": {c["code"]: c.get("poa") for c in built["dx"]},
                         "drg": (g or {}).get("drg"), "title": cl.sentence_case((g or {}).get("drg_title")),
                         "weight": (p or {}).get("weight"), "price": (p or {}).get("amount"),
                         "version_id": cl.weight_version_id(p), "payer_method": _method_text(p, ev),
                         "provisional": (g or {}).get("grouper_run") != "cms_java",
                         "note": "Coded as if it existed at an inpatient discharge."}})


def _compliance(res: dict) -> dict | None:
    """Risk adjustment effect of an open question, for the compliance view only (never shown in the query)."""
    ev = res["ev"]
    if (ev.get("payer") or {}).get("kind") != "medicare_advantage" or ev.get("setting") != "clinic":
        return None
    ckd_q = next((q for q in res["queries"] if q["concept"] == "ckd"), None)
    from ccc import quality  # noqa: PLC0415

    vctx = res["vctx"]
    drafted = [c for c in res["recomputed"]["dx"]]
    out = {"view": "compliance only",
           "statement": "This section is for the compliance view. The question to the physician never shows it, and no "
                        "code comes from the recording.",
           "model": "CMS-HCC V28, relative factors (community, non-dual, aged)",
           "source": "CMS's ICD-10-CM mappings for CMS-HCC V28 and the relative factors in its V28 model software",
           "normalization_note": "Raw relative factors only; CMS's normalization and coding-pattern adjustment apply to "
                                 "the plan's scores and aren't computed here.",
           "heart_failure": "Not documented and not queried as a diagnosis; no score is computed for it."
           if any(q["concept"] == "heart_failure" for q in res["queries"]) else None,
           "rules_2027": "For payment year 2027 (CY2027 Rate Announcement), a diagnosis found only on an unlinked "
                         "chart review record doesn't count, except for enrollees who moved to a plan under a "
                         "different parent organization and for PACE organizations; an audio-only visit's diagnosis "
                         "is set aside only when no other eligible record line carries it. This visit is in person.",
           "score_label": "Disease-factor subtotal (the HCCs' relative factors added up, without the demographic "
                          "factors, interactions or normalization that make a risk score)",
           "as_drafted": {"codes": [c["code"] for c in drafted], **quality.hcc(drafted, vctx.service_date)}}
    if ckd_q:
        sig = next((s for s in res["signals"] if s["rule_id"] == "SIG-CKD-EGFR"), {})
        stage = {"G3a": "3a", "G3b": "3b", "G4": "4", "G5": "5"}.get((sig.get("criteria") or {}).get("category"), "3a")
        synth = {"span_id": "hypothetical:ckd", "note_id": None, "concept": "ckd", "kind": "condition",
                 "assertion": "present", "provider_documentation": True, "section": "assessment", "stage": stage,
                 "qualifiers": [], "csn": ev["csn"], "path": "B", "start": 0, "end": 0, "text": f"CKD stage {stage}",
                 "timing": {"documented_ts": ev["times"]["admit"]}}
        ctx = icd.ctx_from_evidence(ev, service_date=vctx.service_date, con=vctx.con)
        built = icd.build(ev, res["spans_b"] + [synth], ctx, [], include_pending=True)
        if_doc = quality.hcc(built["dx"], vctx.service_date)
        out[f"if_stage_{stage}_documented"] = {"codes": [c["code"] for c in built["dx"]], **if_doc,
                                               "coding_note": "Diabetes and kidney disease are linked by the \"with\" "
                                                              "convention (I.A.15), and hypertension with kidney "
                                                              "disease is I12.9 (I.C.9.a.2)."}
        out["raw_score_change"] = round(if_doc["raw_score"] - out["as_drafted"]["raw_score"], 3)
        out["disease_factor_change"] = out["raw_score_change"]
        prior = []
        for o in ev.get("other_encounters") or []:
            for n in ev.get("other_notes") or []:
                if n.get("csn") == o.get("csn"):
                    prior.append((o, n))
        prior_dx = [d for ch in ev.get("prior_charges") or [] for d in ch.get("dx") or []]
        if prior:
            o, n = prior[-1]
            when = o.get("admit_ts")
            out["prior_capture"] = (f"A signed visit on {when:%m/%d/%Y} documented chronic kidney disease"
                                    + (f" ({', '.join(sorted(set(prior_dx)))})" if prior_dx else "") +
                                    "; risk adjustment needs a face-to-face visit in each calendar year that documents "
                                    "it.") if hasattr(when, "strftime") else None
        out["safeguards"] = ["The question offers \"Not clinically supported\", \"Other\" and \"Clinically undetermined\".",
                             "The question has no payment, risk score or code language.",
                             "No addendum is requested after signature."]
    return db.jsonable(out)


def _population_receipts(out: dict, res: dict) -> list[dict]:
    rows = {r["scenario"]: r for r in res.get("population_reprice") or []}
    fs = [f for f in out["findings"] if f.get("source") == "population" and f.get("dollars_delta")]
    rec = []
    if "as_billed" in rows and "with_findings" in rows:
        b, w = rows["as_billed"], rows["with_findings"]
        rec = [{"id": "as_billed", "amount": b.get("price") or 0, "label": f"DRG {b.get('drg')} as billed"},
               {"id": "recomputed", "amount": w.get("price") or 0, "label": f"DRG {w.get('drg')} with every change"}]
    return rec + [{"id": f["finding_id"], "amount": f["dollars_delta"], "label": f["summary"][:80]} for f in fs]


def _receipts(out: dict, res: dict) -> list[dict]:
    if res.get("population"):
        return _population_receipts(out, res)
    d = out["drg"]
    if d.get("applies"):
        rec = [{"id": "as_billed", "amount": d["as_billed"]["price"], "label": f"DRG {d['as_billed']['drg']} as billed"},
               {"id": "recomputed", "amount": d["recomputed"]["price"],
                "label": f"DRG {d['recomputed']['drg']} with every change"}]
    else:
        pc = next((p for p in res.get("pro_claims") or [] if p.get("touched")), None)
        if pc and pc.get("before") and pc.get("after"):
            rec = [{"id": "as_billed", "amount": pc["before"]["allowed"], "label": f"{pc['claim_id']} as billed"},
                   {"id": "recomputed", "amount": pc["after"]["allowed"], "label": f"{pc['claim_id']} with every change"}]
        else:
            rec = [{"id": "as_billed", "amount": 0, "label": "No priced change"},
                   {"id": "recomputed", "amount": 0, "label": "No priced change"}]
    for f in out["findings"]:
        if f.get("dollars_delta"):
            rec.append({"id": f["finding_id"], "amount": f["dollars_delta"], "label": f["summary"][:80]})
    return rec
