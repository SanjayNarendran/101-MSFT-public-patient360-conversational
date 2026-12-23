"""The demo patients of DEMO.md: their episodes, encounters, accounts, codes and findings, one shape for the command
center's API (GET /api/findings?scope=demo) and the Patient 360 export (build/export_p360.py).

Ids are the engines' own: finding_id is the engine id (f-<csn>-...), pat_id is the Patient 360 PAT_ID (Z...), the CSN and
the HAR are the encounter's and the account's. Until the re-homed cases reach the database, an encounter whose pat_id
isn't a Z... id is mapped by its CSN or case.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from ccc import db, paths

from .explain import code_name
from .util import dotted, mid_sentence

P360_BASE = os.environ.get("P360_BASE_URL", "http://127.0.0.1:5178").rstrip("/")
CCC_BASE = os.environ.get("CCC_BASE_URL", "http://127.0.0.1:8774").rstrip("/")

# Episode ids are numeric, like Clarity's EPISODE_ID; start is the first date an encounter belongs to the episode.
EPISODES = [
    {"episode_id": 91000001, "pat_id": "Z1001644", "name": "Sepsis admission and follow-up", "kind": "inpatient",
     "start": dt.date(2026, 11, 1), "parent_episode_id": None,
     "summary": "Sepsis from pneumonia with kidney injury, a four-day stay in November, then a clinic follow-up on "
                "14 December recorded by the ambient scribe."},
    {"episode_id": 91000002, "pat_id": "Z1002941", "name": "Emergency visit kept for observation", "kind": "ed_obs",
     "start": dt.date(2026, 11, 1), "parent_episode_id": None,
     "summary": "Cough, fever and low oxygen on 2 December, kept 30 hours in observation for suspected pneumonia."},
    {"episode_id": 91000003, "pat_id": "Z1003261", "name": "Outpatient knee surgery", "kind": "surgery",
     "start": dt.date(2026, 10, 1), "parent_episode_id": None,
     "summary": "A torn right medial meniscus, seen in the surgeon's office on 29 October and treated by same-day "
                "arthroscopy on 12 November."},
    {"episode_id": 91000004, "pat_id": "Z1009001", "name": "Pregnancy", "kind": "pregnancy",
     "start": dt.date(2026, 1, 1), "parent_episode_id": None,
     "summary": "A first pregnancy followed from May; preeclampsia with severe features at 37 weeks, induction, then a "
                "cesarean on 9 December for arrest of dilation."},
    {"episode_id": 91000005, "pat_id": "Z1009002", "name": "Newborn stay", "kind": "newborn",
     "start": dt.date(2026, 12, 1), "parent_episode_id": 91000004,
     "summary": "A girl born by cesarean at 37 weeks on 9 December, three days in the newborn nursery before going home "
                "with her mother."},
]
BY_EPISODE = {e["episode_id"]: e for e in EPISODES}
# Alyssa's comprehensive postpartum visit: scheduled, not yet held, so her pregnancy episode is still active
PLANNED_POSTPARTUM = 9100000062
DEMO_PATIENTS = [e["pat_id"] for e in EPISODES]
NEW_PATIENTS = ("Z1009001", "Z1009002")
# Before the re-homed cases are loaded: the case encounters by CSN, then by case.
CSN_PATIENT = {"9100000001": "Z1001644", "9100000004": "Z1001644", "9100000007": "Z1001644", "9100000011": "Z1001644",
               "9100000012": "Z1001644", "9100000002": "Z1002941", "9100000003": "Z1003261", "9100000005": "Z1009001",
               "9100000006": "Z1009002"}
CASE_PATIENT = {"c1-medicine": "Z1001644", "c4-clinic": "Z1001644", "c2-emergency": "Z1002941",
                "c3-surgery": "Z1003261", "c5-births": "Z1009001"}

KIND_LABELS = {
    "documented_not_coded": "Documented, not coded", "coded_unsupported": "Coded without support",
    "invalid_for_setting": "Wrong code for the setting", "invalid_for_date": "Code not valid on the date",
    "sequencing": "Principal diagnosis order", "poa": "Present-on-admission flag", "level": "Visit level",
    "edit_failure": "Claim edit", "missing_documentation": "Question for the physician",
    "record_mismatch": "Records disagree", "hcc_gap": "Missed risk-adjusting diagnosis", "too_vague": "Code too vague",
    "query_open": "Question for the physician", "payer_policy": "Payer policy",
    "level_review": "Visit level for coder review",
}
STATUS_LABELS = {"open": "Open", "in_progress": "In progress", "resolved": "Resolved", "dismissed": "Dismissed",
                 "accepted": "Accepted"}
OPEN = ("open", "in_progress")
EPIC_ACTIONS = {
    "coding_change": "Coding work queue item", "cdi_query": "In Basket query to the physician",
    "replacement_claim": "Claim correction through the clearinghouse",
    "void_claim": "Claim correction through the clearinghouse", "charge_correction": "Charge correction",
    "quality_fix": "Quality abstraction fix", "birth_certificate_correction": "Birth certificate worksheet fix",
    "problem_list_add": "Problem list update", "claim_hold": "Bill hold on the hospital account",
    "appeal": "Denial appeal to the payer",
}
# The action that resolves a finding comes first; a bill hold only waits for it.
ACTION_ORDER = ["coding_change", "cdi_query", "replacement_claim", "charge_correction", "quality_fix",
                "birth_certificate_correction", "problem_list_add", "void_claim", "appeal", "claim_hold"]
ENCOUNTER_LABELS = {"inpatient": "Inpatient stay", "ed": "Emergency visit", "observation": "Emergency visit kept for observation",
                    "clinic": "Clinic visit", "preop": "Pre-op visit", "surgery": "Outpatient surgery",
                    "prenatal": "Prenatal visit", "delivery": "Delivery stay", "newborn": "Newborn stay",
                    "postpartum": "Postpartum visit"}


def patient_of(enc: dict) -> str | None:
    pid = str(enc.get("pat_id") or "")
    if pid.startswith("Z1"):
        return pid
    csn = str(enc.get("csn") or "")
    if csn in CSN_PATIENT:
        return CSN_PATIENT[csn]
    if enc.get("setting") == "newborn" and enc.get("case_id") == "c5-births":
        return "Z1009002"
    return CASE_PATIENT.get(enc.get("case_id") or "")


def episode_of(enc: dict) -> int | None:
    pid = patient_of(enc)
    when = enc.get("admit_ts") or enc.get("discharge_ts")
    day = when.date() if isinstance(when, dt.datetime) else when
    for e in EPISODES:
        if e["pat_id"] == pid and (day is None or day >= e["start"]):
            return e["episode_id"]
    return None


def encounter_kind(enc: dict) -> str:
    s, t = enc.get("setting"), (enc.get("template") or "")
    if s == "inpatient":
        return "inpatient"
    if s == "observation":
        return "observation"
    if s == "emergency":
        return "ed"
    if s == "outpatient_surgery":
        return "surgery"
    if s == "obstetric_inpatient":
        return "delivery"
    if s == "newborn":
        return "newborn"
    for k in ("prenatal", "preop", "postpartum"):
        if k in t or k in str(enc.get("service_line") or "").lower():
            return k
    if patient_of(enc) == "Z1009001":
        when = enc.get("admit_ts")
        return "postpartum" if isinstance(when, dt.datetime) and when.date() > dt.date(2026, 12, 12) else "prenatal"
    if patient_of(enc) == "Z1003261":
        return "preop"
    return "clinic"


def encounters(con) -> list[dict]:
    """Every encounter of the demo patients (the coding encounters and the history beside them), with pat_id,
    episode_id and kind."""
    rows = db.rows("SELECT * FROM encounter WHERE starts_with(csn, '91000000') OR list_contains(?, pat_id) ORDER BY csn",
                   [DEMO_PATIENTS], con=con)
    out = []
    for r in rows:
        pid = patient_of(r)
        if not pid:
            continue
        ep = episode_of(r)
        out.append({**r, "demo_pat_id": pid, "episode_id": ep, "kind": encounter_kind(r)})
    return out


def _payloads(con, csns: list[str]) -> dict[str, dict]:
    if "engine_result" not in db.tables(con) or not csns:
        return {}
    out = {}
    for r in db.rows("SELECT csn, payload FROM engine_result WHERE mode = 'reproduce' AND list_contains(?, csn) "
                     "ORDER BY computed_ts", [csns], con=con):
        out[r["csn"]] = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
    return out


def _j(x):
    if isinstance(x, str):
        try:
            return json.loads(x)
        except ValueError:
            return x
    return x


def name_parts(name: str | None) -> tuple[str, str, str]:
    """(first, middle, last) from a full name, the way Epic names them: 'Alyssa N. Moretz' -> ('Alyssa', 'N', 'Moretz');
    a newborn's first name keeps the mother's ('Girl Alyssa Moretz' -> ('Girl Alyssa', '', 'Moretz'))."""
    parts = str(name or "").replace(".", "").split()
    if len(parts) < 2:
        return (parts[0] if parts else ""), "", ""
    if parts[0].lower() in ("girl", "boy", "baby"):
        return " ".join(parts[:-1]), "", parts[-1]
    return parts[0], " ".join(parts[1:-1]), parts[-1]


def _patients(con, pids: list[str]) -> dict[str, dict]:
    """The demo patients, named as Patient 360's patient table shows them (PAT_FIRST_NAME and PAT_LAST_NAME)."""
    out = {r["pat_id"]: dict(r) for r in db.rows("SELECT * FROM patient WHERE list_contains(?, pat_id)", [pids], con=con)}
    for r in out.values():
        first, _, last = name_parts(r.get("name"))
        r["name"] = f"{first} {last}".strip() or r.get("name")
    src = p360_root() / "PATIENT.parquet"
    if src.exists():
        import duckdb  # noqa: PLC0415

        for pid, mrn, name, first, last, bd, sex in duckdb.connect().execute(
                f"SELECT PAT_ID, PAT_MRN_ID, PAT_NAME, PAT_FIRST_NAME, PAT_LAST_NAME, BIRTH_DATE, SEX_C FROM "
                f"'{src}' WHERE list_contains(?, PAT_ID)", [pids]).fetchall():
            row = out.setdefault(pid, {"pat_id": pid, "birth_date": bd, "sex": {1: "F", 2: "M"}.get(sex)})
            row["mrn"] = mrn or row.get("mrn")
            row["name"] = f"{first} {last}".strip() or name or row.get("name")
    return out


def _case_ids(con) -> dict[tuple, str]:
    """F3's case finding ids (c1-f01 ...) by (csn, type, record, code_from, code_to), for reference."""
    out = {}
    for d in sorted(paths.CASES.glob("c*/expected.json")) if paths.CASES.exists() else []:
        try:
            exp = json.loads(d.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for f in exp.get("findings") or []:
            out[(str(f.get("csn")), f.get("type"), f.get("record"), f.get("code_from"), f.get("code_to"))] = \
                f.get("finding_id")
    del con
    return out


def findings(con, actions: list[dict] | None = None) -> dict:
    """The demo patients' findings, one row each, in the shape both apps read."""
    encs = encounters(con)
    by_csn = {e["csn"]: e for e in encs}
    csns = list(by_csn)
    pats = _patients(con, sorted({e["demo_pat_id"] for e in encs}))
    bodies = _payloads(con, csns)
    rows = db.rows("SELECT * FROM finding WHERE list_contains(?, csn) AND coalesce(source, 'engines') = 'engines' "
                   "ORDER BY csn, finding_id", [csns], con=con) if "finding" in db.tables(con) else []
    if actions is None:
        actions = demo_actions(con, csns)
    by_f: dict[str, list[dict]] = {}
    for a in actions:
        for fid in a.get("finding_ids") or []:
            by_f.setdefault(fid, []).append(a)
    case_ids = _case_ids(con)
    links = _claim_links(con)
    claim_of = _claims_of(con, encs)
    spans = episode_spans(encs)
    visits = planned_visits(bodies)
    # Record rows that cite a finding (the birth certificate worksheet's items): what the record says against the chart
    rec_items = {it["finding_id"]: it for b in bodies.values() for rec in b.get("records") or []
                 for it in rec.get("items") or [] if it.get("finding_id")}
    out = []
    for r in rows:
        enc = by_csn.get(r["csn"]) or {}
        d = _j(r.get("detail")) or {}
        body = bodies.get(d.get("run_csn") or r["csn"]) or bodies.get(r["csn"]) or {}
        view = next((f for f in body.get("findings") or [] if f.get("finding_id") == r["finding_id"]), {})
        pid = enc.get("demo_pat_id")
        p = pats.get(pid) or {}
        ep = enc.get("episode_id")
        when = enc.get("admit_ts")
        on = when.date() if isinstance(when, dt.datetime) else when
        acts = sorted(by_f.get(r["finding_id"]) or [], key=lambda a: (ACTION_ORDER.index(a.get("kind"))
                                                                       if a.get("kind") in ACTION_ORDER else 99,
                                                                       a.get("action_id") or ""))
        status = r.get("status") or "open"
        status_label = None
        link = links.get(r["finding_id"])
        if link:
            # Accepted onto a claim the command center drafted (E2's claim_link): the work moves to the claim
            v = link.get("version")
            claim = f"{link['claim_id']}" + (f" v{v}" if v is not None and str(v) not in ("", "1") else "")
            cs = str(link.get("claim_status") or "draft")
            status = "accepted"
            status_label = f"Accepted, on draft claim {claim}" if cs == "draft" else f"Accepted, on claim {claim} ({cs})"
        dr = (body.get("drg") or {})
        facility = r.get("record") == "facility_claim" and (dr.get("as_billed") or {}).get("drg")
        cf, ct = r.get("code_from"), r.get("code_to")
        q = _j(r.get("quality")) or {}
        topic, v_from, v_to = _topic(r, d, enc, on, rec_items.get(r["finding_id"]), status in OPEN,
                                     STATUS_LABELS.get(status))
        out.append({
            "finding_id": r["finding_id"],
            "case_finding_id": case_ids.get((r["csn"], r.get("type"), r.get("record"), cf, ct)),
            "pat_id": pid, "patient_name": p.get("name"), "mrn": p.get("mrn"),
            "episode_id": ep, "episode_label": (BY_EPISODE.get(ep) or {}).get("name"),
            "pat_enc_csn_id": int(r["csn"]), "hsp_account_id": _int(r.get("hsp_account_id")),
            "account_label": account_label(_int(r.get("hsp_account_id")), r.get("record"), enc, d.get("claim_id")),
            "claim_id": _finding_claim(r, d, claim_of),
            "claim_link": ({"claim_id": link["claim_id"], "version": link.get("version"), "mode": link.get("mode"),
                            "status": link.get("claim_status") or "draft"} if link else None),
            "episode_start": spans[ep][0].isoformat() if ep in spans else None,
            # an episode still waiting for a planned visit is active: no end date yet
            "episode_end": spans[ep][1].isoformat() if ep in spans and ep not in visits else None,
            "episode_next_visit": (visits.get(ep) or {}).get("text"),
            # A question the recording raises: what the signed notes say, and the signed notes silent on it
            "note_says": d.get("note_says"), "notes_searched": d.get("notes_searched") or None,
            "encounter_date": on.isoformat() if on else None,
            "setting": enc.get("setting"), "encounter_kind": enc.get("kind"),
            "record": r.get("record"), "module": r.get("module"), "kind": r.get("type"),
            "kind_label": kind_label(r),
            "summary": r.get("summary"), "why": d.get("why") or view.get("why"),
            "code_coded": _display(cf, r), "code_coded_name": code_name(cf, on, {"type": r.get("type"),
                                                                                  "record": r.get("record")}) if cf else None,
            "code_supported": _display(ct, r), "code_supported_name": code_name(ct, on, {"type": r.get("type"),
                                                                                          "record": r.get("record")}) if ct else None,
            "poa_coded": r.get("poa_from"), "poa_supported": r.get("poa_to"),
            "critical": bool(d.get("critical")), "critical_reasons": d.get("critical_reasons") or [],
            "critical_reasons_text": d.get("critical_reasons_text") or [],
            "payment_effect": r.get("dollars_delta"), "at_risk": r.get("dollars_at_risk"),
            "payment_note": d.get("dollars_note") or (view.get("dollars_note") if view else None),
            "recovery": d.get("recovery"),
            # The DRG move belongs to the one finding that carries the account's payment change
            "from_drg": (dr.get("as_billed") or {}).get("drg") if facility and r.get("dollars_delta") else None,
            "to_drg": (dr.get("recomputed") or {}).get("drg") if facility and r.get("dollars_delta") else None,
            "urgency": d.get("urgency"), "is_inpatient": enc.get("setting") in ("inpatient", "obstetric_inpatient",
                                                                                "newborn"),
            "topic": topic, "value_coded": d.get("value_from") or v_from, "value_supported": d.get("value_to") or v_to,
            "review": d.get("review"), "edit_message": d.get("edit_message"),
            "quality_effect": _quality_text(q), "quality": q or None,
            "deadline": str(d.get("due"))[:10] if d.get("due") else None,
            "deadline_label": (d.get("due_label") or "Due") if d.get("due") else None,
            "status": status,
            "status_label": status_label or STATUS_LABELS.get(status, status.replace("_", " ").capitalize()),
            "is_open": status in OPEN,
            "epic_action": (acts[0].get("epic_action") or EPIC_ACTIONS.get(acts[0].get("kind") or "")) if acts else None,
            "action_ids": [a["action_id"] for a in acts], "confidence": r.get("confidence"),
            "direction": r.get("direction"), "citations": d.get("citations") or [], "found_by": d.get("found_by"),
            "appears_ts": _iso(r.get("appears_ts")),
            "p360_url": f"{P360_BASE}/p/{pid}?tab=coding&e={r['finding_id']}",
            "ccc_url": f"{CCC_BASE}/#/worklist?f={r['finding_id']}", "simulated": True,
        })
    return {"findings": out, "checked": {"encounters": len([e for e in encs if e.get("episode_id")]),
                                         "patients": len({e["demo_pat_id"] for e in encs})},
            "as_of": db.now().isoformat(timespec="seconds")}


RECORD_MISMATCH = {"facility_claim": "Code doesn't match the record", "pro_claim": "Code doesn't match the record",
                   "birth_certificate": "Birth certificate disagrees with the chart",
                   "problem_list": "Problem list disagrees with the notes",
                   "ecqm": "Quality record disagrees with the chart"}


NO_HAR = "Billed by the physician group on a professional claim; no hospital account"


def account_label(har: int | None, record: str | None, enc: dict, claim_id: str | None = None) -> str:
    """The account a finding sits on, in words: office visits have no hospital account (HAR) in Epic, and a physician's
    professional claim is billed apart from the hospital's account."""
    if har:
        return f"Hospital account {har}"
    if enc.get("hsp_account_id") and record == "pro_claim":
        return (f"Physician's professional claim {claim_id or ''}".rstrip() +
                f", billed apart from hospital account {enc['hsp_account_id']}")
    if enc.get("setting") == "clinic" or record == "pro_claim":
        return NO_HAR
    return "No account"


def kind_label(r: dict) -> str:
    t, rec = r.get("type") or "", r.get("record") or ""
    if t == "record_mismatch" and rec in RECORD_MISMATCH:
        return RECORD_MISMATCH[rec]
    if t == "invalid_for_setting" and "-ch15-" in str(r.get("finding_id")):
        return "Wrong code for a delivery admission"
    return KIND_LABELS.get(t, t.replace("_", " ").capitalize())


def demo_actions(con, csns: list[str]) -> list[dict]:
    try:
        from ccc.actions import engine as actions  # noqa: PLC0415
    except ImportError:
        return []
    out, seen = [], set()
    for c in csns:
        try:
            acts = actions.for_encounter(c, con)
        except Exception:  # noqa: BLE001 - the action tables may not exist in a reference-only database
            acts = []
        for a in acts:
            if a["action_id"] not in seen:
                seen.add(a["action_id"])
                out.append(a)
    return out


def _display(code: str | None, r: dict) -> str | None:
    if not code:
        return None
    from .explain import family_of  # noqa: PLC0415

    return dotted(code) if family_of(code, {"type": r.get("type"), "record": r.get("record")}) == "icd10cm" else code


QUERY_TOPIC = {"organism": "culture organism"}


def _topic(r: dict, d: dict, enc: dict, on, item: dict | None, is_open: bool, status_label: str | None) -> tuple:
    """For a finding no code line carries (a query, the problem list, the birth certificate, the delivery summary): its
    short "what", and the value in the record against what the evidence supports. (None, None, None) otherwise."""
    t, rec = r.get("type"), r.get("record")
    cf, ct = r.get("code_from"), r.get("code_to")
    if t == "missing_documentation" and (d.get("query") or {}).get("kind") == "transcript":
        # The recording against the signed notes: what the notes (and the claim) say, and what was said in the visit
        qd = d["query"]
        coded = ", ".join(dotted(c) for c in qd.get("coded") or [])
        return (f"Query: {qd.get('topic') or qd.get('condition')}",
                f"{qd.get('note_says')}" + (f" ({coded})" if coded else ""),
                f"The recording: {qd.get('said')} (answer pending)" if is_open else (status_label or "Answered"))
    if t == "missing_documentation":
        qd = d.get("query") or {}
        what = QUERY_TOPIC.get(qd.get("kind")) or qd.get("condition") or "documentation"
        if enc.get("setting") == "obstetric_inpatient":
            what = what.replace("after blood loss", "after delivery")
        coded = (f"Organism not named ({', '.join(dotted(c) for c in qd.get('codes') or [cf] if c)})"
                 if qd.get("kind") == "organism" else
                 "The draft note contradicts the recording" if qd.get("kind") == "conflict" else "Not documented")
        return f"Query: {what}", coded, "Answer pending" if is_open else (status_label or "Answered")
    if rec == "problem_list" and ct:
        label = code_name(ct, on) or dotted(ct)
        m = re.search(r"\bstage (\w+)", label, re.I)
        return (f"Problem list: {mid_sentence(label.split(',')[0])}",
                f"{dotted(cf)} on the problem list" if cf else "Not on the problem list",
                f"Stage {m.group(1)} ({dotted(ct)}) documented" if m else f"{dotted(ct)} documented")
    if rec == "birth_certificate":
        field = str(d.get("field") or (item or {}).get("field") or "item").split(".")[-1].replace("_", " ")
        worksheet = (item or {}).get("value_record")
        chart = (item or {}).get("value_evidence")
        return (f"Birth certificate: {field}", f"{field[:1].upper()}{field[1:]}: {worksheet}" if worksheet else None,
                (f"Yes, {chart}" if worksheet == "unchecked" else chart) if chart else None)
    if rec == "ecqm" and t == "record_mismatch":
        return "Delivery summary: parity" if "parity" in r["finding_id"] else "Quality record", None, None
    return None, None, None


def episode_spans(encs: list[dict]) -> dict[int, tuple[dt.date, dt.date]]:
    """Each episode's span: from the start of its first encounter to the end of its last (p360_coding_episode's
    start_date and end_date). A pregnancy starts at the first prenatal visit; while its postpartum visit is still
    planned the episode is active and has no end date (planned_visits)."""
    out: dict[int, tuple[dt.date, dt.date]] = {}
    for e in encs:
        ep = e.get("episode_id")
        a = _day(e.get("admit_ts"))
        if not ep or not a:
            continue
        b = _day(e.get("discharge_ts")) or a
        lo, hi = out.get(ep, (a, b))
        out[ep] = (min(lo, a), max(hi, b))
    return out


def planned_visits(bodies: dict) -> dict[int, dict]:
    """The visit an active episode still waits for, by episode. A pregnancy episode stays active through postpartum
    care, and Epic resolves it after the postpartum visit. Alyssa's comprehensive postpartum visit is planned for about
    six weeks after the birth, the date her global package waits for (the delivery's maternity package check)."""
    body = bodies.get("9100000005")
    if not body:
        return {}
    when = dt.date(2027, 1, 20)
    pkg = next((c for c in body.get("checks") or [] if c.get("kind") == "maternity_package"), None)
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(((pkg or {}).get("detail") or {}).get("bill_after") or ""))
    if m:
        when = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    return {91000004: {"csn": PLANNED_POSTPARTUM, "date": when, "label": ENCOUNTER_LABELS["postpartum"],
                       "text": f"{ENCOUNTER_LABELS['postpartum']} planned {when.day} {when:%b %Y}"}}


def _day(x) -> dt.date | None:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def _claims_of(con, encs: list[dict]) -> dict[str, str]:
    """Each demo hospital account's facility claim, the original as Epic holds it."""
    hars = sorted({str(e["hsp_account_id"]) for e in encs if e.get("hsp_account_id")})
    rows = db.rows("SELECT claim_id, hsp_account_id FROM claim WHERE kind = '837I' AND list_contains(?, hsp_account_id) "
                   "AND original_claim_id IS NULL ORDER BY claim_id", [hars], con=con) \
        if hars and "claim" in db.tables(con) else []
    out: dict[str, str] = {}
    for r in rows:
        out.setdefault(str(r["hsp_account_id"]), r["claim_id"])
    return out


def _finding_claim(r: dict, d: dict, claim_of: dict[str, str]) -> str | None:
    """The claim the finding's line is on: the account's facility claim for a hospital claim finding, the charge's
    professional claim for a physician's (pended charges have none yet). A question for the physician, or a fix to
    another record (the birth certificate, the problem list, a quality record), touches no claim."""
    if r.get("type") == "missing_documentation" or r.get("record") not in ("facility_claim", "pro_claim"):
        return None
    if r["record"] == "facility_claim":
        return claim_of.get(str(r.get("hsp_account_id") or "")) or d.get("claim_id")
    return d.get("claim_id")


def _claim_links(con) -> dict[str, dict]:
    """Findings accepted onto a claim the command center drafted: the latest link of each, discarded drafts left out."""
    if "claim_link" not in db.tables(con):
        return {}
    rows = db.rows("SELECT * FROM claim_link WHERE claim_status IS NULL OR claim_status <> 'discarded'", con=con)
    out: dict[str, dict] = {}
    for r in sorted(rows, key=lambda x: str(x.get("ts") or "")):
        out[r["finding_id"]] = r
    return out


def _quality_text(q: dict) -> str | None:
    """One sentence: 'Adds the Elixhauser comorbidity flag for other neurological disorders; adds G93.41 in the NC
    discharge data.'"""
    if not q:
        return None
    parts = []
    for k, v in q.items():
        s = v if isinstance(v, str) else (v.get("effect") or v.get("text")) if isinstance(v, dict) else None
        if not s:
            continue
        s = str(s).rstrip(".")
        if k == "elixhauser":
            s = re.sub(r"^adds the (.+) comorbidity flag$", r"adds the Elixhauser comorbidity flag for \1", s)
        parts.append(s)
    if not parts:
        return None
    return "; ".join([parts[0][:1].upper() + parts[0][1:]] + [mid_sentence(x) for x in parts[1:]]) + "."


def _int(x) -> int | None:
    try:
        return int(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _iso(x) -> str | None:
    return x.isoformat(timespec="seconds") if isinstance(x, (dt.datetime, dt.date)) else (str(x) if x else None)


def p360_root() -> Path:
    return paths.ROOT.parent.parent / "data" / "generated" / "p360" / "bronze" / "clarity"
