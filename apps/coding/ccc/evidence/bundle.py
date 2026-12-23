"""The evidence bundle: everything recorded about one encounter, read once and handed to every engine.

    from ccc import evidence
    ev = evidence.load("9100000001")            # from the SPEC 3.3-3.4 tables (con optional)
    ev = evidence.from_rows({...})              # from rows a caller holds (the accuracy lab's challenge cases)

The bundle is a plain dict (JSON-friendly after db.jsonable). Times are naive local datetimes. Keys:

    csn, case_id, setting, template, service_line, status, chart_level, age, sex
    encounter, patient, hospital, payer, attending          rows (attending is the provider row)
    account, account_dx, account_px, account_drg            the hospital account and its coding (dx sorted by line)
    pro_charges, claims, remits, cdi_queries
    flowsheet, lab, mar, orders                             this encounter's rows, sorted by time
    prior_lab                                               the patient's results from other encounters before this one
    prior_orders                                            the patient's medication orders from other encounters before
                                                            this one (a prescription on the medication list), with the
                                                            case file's order id and Clarity row when it has them
    notes                                                   this encounter's notes with text, author and flags
    other_notes                                             signed provider notes from the patient's other encounters
    transcripts                                             with their turns read from the JSON files
    problem_list, ob_episode, ob_delivery, birth_certificate
    links                                                   mother_csn, baby_csn, episode_id
    times                                                   admit, discharge, inpatient_order, observation_order,
                                                            delivery, labor_start, service_date
    extras                                                  fields the reference case files carry beyond the tables
                                                            (ADT events, observation hours, surgery times, claim lines)

A note is provider documentation when a physician or advanced practice provider wrote it and it is signed (or an
addendum). Unsigned provider notes are flagged `pending_signature`: they can be compared with a pended charge, never
turned into a final code. Nursing, dietitian and transcript text are clinical indicators only (ICD-10-CM I.A.19, III.B).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from ccc import db, paths

PROVIDER_CREDENTIALS = {"MD", "DO", "NP", "PA", "PA-C", "CNM", "APRN", "DNP", "CRNA"}
PROVIDER_NOTE_KINDS = {"hp", "progress", "consult", "op", "procedure", "discharge", "ed", "clinic", "delivery",
                       "anesthesia", "addendum"}
INDICATOR_NOTE_KINDS = {"nursing", "dietitian"}


# --- small helpers ------------------------------------------------------------------------------------------------------
def ts(x: Any) -> dt.datetime | None:
    """A naive datetime from a datetime, date or ISO string (None stays None)."""
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x.replace(tzinfo=None) if x.tzinfo else x
    if isinstance(x, dt.date):
        return dt.datetime.combine(x, dt.time())
    s = str(x).strip()
    if len(s) == 10:
        return dt.datetime.combine(dt.date.fromisoformat(s), dt.time())
    return dt.datetime.fromisoformat(s[:19])


def day(x: Any) -> dt.date | None:
    t = ts(x)
    return t.date() if t else None


def iso(x: Any) -> str | None:
    t = ts(x)
    return t.strftime("%Y-%m-%dT%H:%M:%S") if t else None


def jload(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def age_at(birth: Any, when: Any) -> int | None:
    b, w = day(birth), day(when)
    if not b or not w:
        return None
    return w.year - b.year - ((w.month, w.day) < (b.month, b.day))


def _sorted(rows: list[dict], key: str = "ts") -> list[dict]:
    return sorted(rows, key=lambda r: (ts(r.get(key)) or dt.datetime.min))


def _norm_rows(rows: list[dict] | None, time_keys: tuple[str, ...] = ("ts",)) -> list[dict]:
    out = []
    for r in rows or []:
        r = dict(r)
        for k in time_keys:
            if k in r and r[k] is not None:
                r[k] = ts(r[k])
        out.append(r)
    return out


# Abbreviations a note heading keeps in capitals ("OR", "DO" and "PA" are left out: in a heading they're words).
HEADING_ACRONYMS = {"ED", "ER", "ICU", "PICU", "NICU", "CCU", "MICU", "SICU", "PACU", "OB", "L&D", "H&P", "CDI", "GI",
                    "ENT", "EKG", "ECG", "CT", "MRI", "RN", "MD", "NP", "CNM", "HIV", "COPD", "CKD", "AKI"}


def _title_from_text(text: str, kind: str) -> str:
    """The note's own heading ('HOSPITALIST PROGRESS NOTE' -> 'Hospitalist progress note', 'PACU AND DISCHARGE
    NURSING NOTE' -> 'PACU and discharge nursing note'), else its kind."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for ln in lines[:4]:
        if ln.isupper() and 6 <= len(ln) <= 70 and not re.search(r"\b(HEALTH|MEDICAL CENTER|HOSPITAL$)\b", ln):
            words = " ".join(w if w.strip(",;:()") in HEADING_ACRONYMS else w.lower()
                             for w in ln.replace(" - ", ", ").split(" "))
            return words[:1].upper() + words[1:]
    return {"hp": "History and physical", "progress": "Progress note", "consult": "Consultation", "op": "Operative note",
            "procedure": "Procedure note", "discharge": "Discharge summary", "ed": "Emergency department note",
            "clinic": "Office visit note", "delivery": "Delivery summary", "anesthesia": "Anesthesia note",
            "nursing": "Nursing note", "dietitian": "Nutrition assessment", "addendum": "Addendum"}.get(kind, "Note")


@lru_cache(maxsize=64)
def _case_file(case_id: str, mtime: float) -> dict:
    return json.loads((paths.CASES / case_id / "case.json").read_text(encoding="utf-8"))


def _with_order_ids(rows: list[dict], extras_file: dict) -> list[dict]:
    """Orders with the case file's order id and Clarity row (the table keeps neither), matched on CSN, time and text."""
    by_key = {(str(o.get("csn")), str(o.get("ts"))[:16], o.get("detail")): o for o in extras_file.get("orders") or []}
    out = []
    for r in rows:
        o = by_key.get((str(r.get("csn")), f"{r['ts']:%Y-%m-%dT%H:%M}" if isinstance(r.get("ts"), dt.datetime) else
                        str(r.get("ts"))[:16], r.get("detail"))) or {}
        out.append({**r, "order_id": o.get("order_id"), "clarity": o.get("clarity")} if o else r)
    return out


def case_extras(case_id: str | None) -> dict:
    """The reference case file (data/cases/<case_id>/case.json) when the encounter belongs to one, else {}."""
    if not case_id:
        return {}
    p = paths.CASES / case_id / "case.json"
    if not p.exists():
        return {}
    return _case_file(case_id, p.stat().st_mtime)


def read_transcript(path: str | None) -> dict:
    """The transcript JSON (ambient_transcript/1) at a path relative to apps/coding, or {} when it's missing."""
    if not path:
        return {}
    p = Path(path)
    if not p.is_absolute():
        p = paths.ROOT / p
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def is_provider(person: dict | None) -> bool:
    if not person:
        return False
    cred = str(person.get("credential") or "").upper().replace(".", "")
    role = str(person.get("role") or "").lower()
    if cred in PROVIDER_CREDENTIALS:
        return True
    return role in ("advanced_practice", "provider") or any(
        w in role for w in ("physician", "hospitalist", "surgeon", "obstetrician", "midwife", "nurse practitioner",
                            "physician assistant", "anesthesiologist", "laborist", "intensivist", "ologist",
                            "orthopedist", "pediatrician"))


def note_flags(note: dict, author: dict | None) -> dict:
    """provider_documentation (signed provider note), pending_signature (unsigned provider note), indicator (others)."""
    signed = (note.get("status") in ("signed", "addendum")) and bool(note.get("signed_ts") or note.get("status") == "addendum")
    provider = is_provider(author) and note.get("kind") not in INDICATOR_NOTE_KINDS
    if isinstance(note.get("provider_documentation"), bool):
        # A caller that read the record already decided (E3's reader sets it from the author and the signature).
        given = note["provider_documentation"]
        if given:
            return {"provider_documentation": True, "pending_signature": False, "indicator_only": False}
        if not provider:
            return {"provider_documentation": False, "pending_signature": False, "indicator_only": True}
    return {"provider_documentation": bool(provider and signed),
            "pending_signature": bool(provider and not signed),
            "indicator_only": not provider}


# --- the loader ---------------------------------------------------------------------------------------------------------
def load(csn: str, con=None, *, with_other_notes: bool = True) -> dict:
    """The evidence bundle for one encounter from the database. Raises KeyError when the csn isn't there."""
    with db.use(con) as c:
        enc = db.rows("SELECT * FROM encounter WHERE csn = ?", [csn], con=c)
        if not enc:
            raise KeyError(f"no encounter {csn}")
        enc = enc[0]
        have = set(db.tables(c))

        def rows(table: str, sql: str, params: list) -> list[dict]:
            return db.rows(sql, params, con=c) if table in have else []

        pat = (rows("patient", "SELECT * FROM patient WHERE pat_id = ?", [enc["pat_id"]]) or [{}])[0]
        hosp = (rows("hospital", "SELECT * FROM hospital WHERE hospital_id = ?", [enc["hospital_id"]]) or
                [{"hospital_id": enc["hospital_id"]}])[0]
        payer = (rows("payer", "SELECT * FROM payer WHERE payer_id = ?", [enc["payer_id"]]) or
                 [{"payer_id": enc["payer_id"]}])[0]
        acct_id = enc.get("hsp_account_id")
        account = (rows("hsp_account", "SELECT * FROM hsp_account WHERE hsp_account_id = ?", [acct_id]) or [None])[0] \
            if acct_id else None
        account_dx = rows("account_dx", "SELECT * FROM account_dx WHERE hsp_account_id = ? ORDER BY line", [acct_id]) \
            if acct_id else []
        account_px = rows("account_px", "SELECT * FROM account_px WHERE hsp_account_id = ? ORDER BY line", [acct_id]) \
            if acct_id else []
        account_drg = rows("account_drg", "SELECT * FROM account_drg WHERE hsp_account_id = ? ORDER BY computed_ts",
                           [acct_id]) if acct_id else []
        charges = rows("pro_charge", "SELECT * FROM pro_charge WHERE csn = ? ORDER BY dos, charge_id", [csn])
        charge_ids = [ch["charge_id"] for ch in charges]
        claims = []
        if "claim" in have:
            claims = db.rows("SELECT * FROM claim WHERE (hsp_account_id IS NOT NULL AND hsp_account_id = ?) OR "
                             "list_has_any(from_json(coalesce(CAST(charge_ids AS VARCHAR), '[]'), '[\"VARCHAR\"]'), ?) "
                             "ORDER BY claim_id", [acct_id, charge_ids or ["-"]], con=c)
        remits = rows("remit", "SELECT * FROM remit WHERE list_contains(?, claim_id) ORDER BY ts",
                      [[cl["claim_id"] for cl in claims] or ["-"]])
        queries = rows("cdi_query", "SELECT * FROM cdi_query WHERE csn = ? ORDER BY sent_ts", [csn])
        flowsheet = rows("flowsheet", "SELECT * FROM flowsheet WHERE csn = ? ORDER BY ts, measure", [csn])
        lab = rows("lab", "SELECT * FROM lab WHERE csn = ? ORDER BY ts, test", [csn])
        mar = rows("mar", "SELECT * FROM mar WHERE csn = ? ORDER BY ts", [csn])
        orders = rows("orders", "SELECT * FROM orders WHERE csn = ? ORDER BY ts", [csn])
        others = rows("encounter", "SELECT csn, admit_ts, discharge_ts, setting FROM encounter WHERE pat_id = ? AND csn <> ?",
                      [enc["pat_id"], csn])
        other_csns = [o["csn"] for o in others]
        prior_lab = rows("lab", "SELECT * FROM lab WHERE list_contains(?, csn) AND ts < ? ORDER BY ts",
                         [other_csns or ["-"], enc["admit_ts"]]) if other_csns else []
        prior_orders = rows("orders", "SELECT * FROM orders WHERE list_contains(?, csn) AND ts < ? AND kind = 'medication' "
                                      "ORDER BY ts", [other_csns or ["-"], enc["admit_ts"]]) if other_csns else []
        notes = rows("note", "SELECT * FROM note WHERE csn = ? ORDER BY service_from, note_id", [csn])
        other_notes = rows("note", "SELECT * FROM note WHERE list_contains(?, csn) AND service_from < ? "
                                   "ORDER BY service_from", [other_csns or ["-"], enc["admit_ts"]]) \
            if (other_csns and with_other_notes) else []
        transcripts = rows("transcript", "SELECT * FROM transcript WHERE csn = ? ORDER BY ts_start", [csn])
        problems = rows("problem_list", "SELECT * FROM problem_list WHERE pat_id = ? ORDER BY noted_ts", [enc["pat_id"]])
        episode = (rows("ob_episode", "SELECT * FROM ob_episode WHERE episode_id = ?", [enc.get("episode_id")]) or [None])[0] \
            if enc.get("episode_id") else None
        delivery = (rows("ob_delivery", "SELECT * FROM ob_delivery WHERE csn = ? OR baby_csn = ?", [csn, csn]) or [None])[0]
        baby_csn = delivery.get("baby_csn") if delivery and delivery.get("csn") == csn else None
        cert = (rows("birth_certificate", "SELECT * FROM birth_certificate WHERE baby_csn = ? OR baby_csn = ?",
                     [csn, baby_csn or "-"]) or [None])[0]
        authors = {r["prov_id"]: r for r in rows(
            "provider", "SELECT * FROM provider WHERE list_contains(?, prov_id)",
            [sorted({n["author_id"] for n in notes + other_notes if n.get("author_id")} |
                    {ch["prov_id"] for ch in charges if ch.get("prov_id")} | {enc.get("attending_id") or "-"})])}
        baby = None
        if baby_csn:
            baby = (rows("encounter", "SELECT * FROM encounter WHERE csn = ?", [baby_csn]) or [None])[0]
        mother = None
        if enc.get("mother_csn"):
            mother = (rows("encounter", "SELECT * FROM encounter WHERE csn = ?", [enc["mother_csn"]]) or [None])[0]
    return assemble({
        "encounter": enc, "patient": pat, "hospital": hosp, "payer": payer, "account": account,
        "account_dx": account_dx, "account_px": account_px, "account_drg": account_drg, "pro_charges": charges,
        "claims": claims, "remits": remits, "cdi_queries": queries, "flowsheet": flowsheet, "lab": lab, "mar": mar,
        "orders": orders, "prior_lab": prior_lab, "prior_orders": prior_orders, "notes": notes,
        "other_notes": other_notes, "transcripts": transcripts, "problem_list": problems, "ob_episode": episode, "ob_delivery": delivery,
        "birth_certificate": cert, "authors": authors, "baby_encounter": baby, "mother_encounter": mother,
        "other_encounters": others,
    })


def from_rows(d: dict) -> dict:
    """A bundle from rows a caller holds: {"encounter": {...}, "flowsheet": [...], "lab": [...], "mar": [...],
    "orders": [...], "notes": [...], ...} in the SPEC 3.3-3.4 shapes. Missing pieces are empty. A note may carry
    `author_role` or `provider_documentation` instead of an author row."""
    enc = dict(d.get("encounter") or {})
    if not enc.get("csn"):
        raise ValueError("the encounter needs a csn")
    authors = dict(d.get("authors") or {})
    notes = []
    for n in d.get("notes") or []:
        n = dict(n)
        if not n.get("author_id") and n.get("author_role"):
            n["author_id"] = f"role:{n['author_role']}"
        if n.get("author_id") and n["author_id"] not in authors:
            role = n.get("author_role") or ""
            authors[n["author_id"]] = {"prov_id": n["author_id"], "name": n.get("author") or role, "role": role,
                                       "credential": n.get("author_credential") or ""}
        notes.append(n)
    pat = dict(d.get("patient") or {})
    if "sex" not in pat and enc.get("sex"):
        pat["sex"] = enc["sex"]
    bundle = {k: d.get(k) for k in ("hospital", "payer", "account", "account_dx", "account_px", "account_drg",
                                    "pro_charges", "claims", "remits", "cdi_queries", "flowsheet", "lab", "mar",
                                    "orders", "prior_lab", "prior_orders", "other_notes", "transcripts", "problem_list",
                                    "ob_episode", "ob_delivery", "birth_certificate", "baby_encounter",
                                    "mother_encounter", "other_encounters")}
    bundle.update({"encounter": enc, "patient": pat, "notes": notes, "authors": authors})
    if enc.get("age") is not None:
        bundle["age_override"] = enc["age"]
    return assemble(bundle)


def assemble(b: dict) -> dict:
    """Normalize a raw bundle: parse times, attach note text flags and authors, read transcripts, derive times."""
    enc = dict(b["encounter"])
    for k in ("admit_ts", "discharge_ts"):
        enc[k] = ts(enc.get(k))
    case_id = enc.get("case_id")
    extras_file = case_extras(case_id)
    enc_extra = next((e for e in extras_file.get("encounters") or [] if e.get("csn") == enc["csn"]), {})
    extras = {k: v for k, v in enc_extra.items() if k not in enc}
    authors = b.get("authors") or {}
    note_titles = {n["note_id"]: n.get("title") for n in extras_file.get("notes") or []}

    def prep_note(n: dict) -> dict:
        n = dict(n)
        n["service_from"], n["signed_ts"] = ts(n.get("service_from")), ts(n.get("signed_ts"))
        author = authors.get(n.get("author_id")) or {}
        n["author"] = author
        flags = note_flags(n, author) if author else {
            "provider_documentation": bool(n.get("provider_documentation")),
            "pending_signature": False, "indicator_only": not n.get("provider_documentation")}
        if n.get("provider_documentation") is not None and not author:
            flags["provider_documentation"] = bool(n["provider_documentation"])
        n.update(flags)
        n["text"] = n.get("text") or ""
        n["title"] = n.get("title") or note_titles.get(n.get("note_id")) or _title_from_text(n["text"], n.get("kind"))
        return n

    notes = [prep_note(n) for n in b.get("notes") or []]
    notes.sort(key=lambda n: (n["service_from"] or dt.datetime.min, n["note_id"]))
    other_notes = [prep_note(n) for n in b.get("other_notes") or []]
    other_notes = [n for n in other_notes if n["provider_documentation"]]

    transcripts = []
    for t in b.get("transcripts") or []:
        t = dict(t)
        doc = t.get("doc") or read_transcript(t.get("path"))
        t["ts_start"], t["ts_end"] = ts(t.get("ts_start") or doc.get("start")), ts(t.get("ts_end") or doc.get("end"))
        speakers = {s.get("id"): s for s in doc.get("speakers") or []}
        t["title"] = t.get("title") or doc.get("title") or "Recorded conversation"
        t["speakers"] = list(speakers.values())
        t["turns"] = [{"turn": int(tu.get("turn") or i + 1), "ts": ts(tu.get("ts")), "speaker_id": tu.get("speaker"),
                       "speaker": (speakers.get(tu.get("speaker")) or {}).get("name") or tu.get("speaker"),
                       "role": tu.get("role") or (speakers.get(tu.get("speaker")) or {}).get("role"),
                       "text": tu.get("text") or ""}
                      for i, tu in enumerate(t.get("turns") or doc.get("turns") or [])]
        transcripts.append(t)

    pat = dict(b.get("patient") or {})
    delivery = dict(b["ob_delivery"]) if b.get("ob_delivery") else None
    if delivery:
        for k in ("delivery_ts", "labor_start_ts", "induction_start_ts", "rom_ts", "epidural_ts", "cesarean_decision_ts",
                  "incision_ts"):
            if k in delivery:
                delivery[k] = ts(delivery.get(k))
        dx_extra = next((r for r in extras_file.get("ob_delivery") or [] if r.get("csn") == delivery.get("csn")), {})
        for k, v in dx_extra.items():
            if delivery.get(k) is None and v is not None:
                delivery[k] = ts(v) if k.endswith("_ts") else v
    cert = dict(b["birth_certificate"]) if b.get("birth_certificate") else None
    if cert:
        cert["fields"] = jload(cert.get("fields")) or {}

    flowsheet = _norm_rows(b.get("flowsheet"))
    lab = _norm_rows(b.get("lab"))
    mar = _norm_rows(b.get("mar"))
    orders = _norm_rows(b.get("orders"))
    charges = []
    for ch in b.get("pro_charges") or []:
        ch = dict(ch)
        ch["modifiers"] = jload(ch.get("modifiers")) or []
        ch["dx"] = jload(ch.get("dx")) or []
        ch["dos"] = day(ch.get("dos"))
        charges.append(ch)
    claims = []
    claim_extra = {r["claim_id"]: r for r in extras_file.get("claims") or []}
    for cl in b.get("claims") or []:
        cl = dict(cl)
        cl["charge_ids"] = jload(cl.get("charge_ids"))
        for k, v in (claim_extra.get(cl.get("claim_id")) or {}).items():
            cl.setdefault(k, v)
        claims.append(cl)
    remits = []
    remit_extra = {r["claim_id"]: r for r in extras_file.get("remits") or []}
    for r in b.get("remits") or []:
        r = dict(r)
        r["carc"], r["rarc"] = jload(r.get("carc")), jload(r.get("rarc"))
        for k, v in (remit_extra.get(r.get("claim_id")) or {}).items():
            r.setdefault(k, v)
        remits.append(r)

    times = derive_times(enc, orders, delivery, extras)
    age = b.get("age_override")
    if age is None:
        age = age_at(pat.get("birth_date"), enc.get("admit_ts"))
    account = dict(b["account"]) if b.get("account") else None
    baby, mother = b.get("baby_encounter"), b.get("mother_encounter")
    links = {"mother_csn": enc.get("mother_csn") or (mother or {}).get("csn"),
             "baby_csn": (baby or {}).get("csn") or ((delivery or {}).get("baby_csn")
                                                    if (delivery or {}).get("csn") == enc["csn"] else None),
             "episode_id": enc.get("episode_id")}
    account_lines = [r for r in extras_file.get("account_lines") or []
                     if account and r.get("hsp_account_id") == account.get("hsp_account_id")]
    return {
        "csn": enc["csn"], "case_id": case_id, "setting": enc.get("setting"), "template": enc.get("template"),
        "service_line": enc.get("service_line"), "status": enc.get("status"), "chart_level": enc.get("chart_level"),
        "age": age, "sex": (pat.get("sex") or enc.get("sex") or "U"),
        "encounter": enc, "patient": pat, "hospital": b.get("hospital") or {}, "payer": b.get("payer") or {},
        "attending": authors.get(enc.get("attending_id")) or {"prov_id": enc.get("attending_id")},
        "account": account, "account_dx": [dict(r) for r in b.get("account_dx") or []],
        "account_px": [dict(r) for r in b.get("account_px") or []],
        "account_drg": [dict(r) for r in b.get("account_drg") or []], "account_lines": account_lines,
        "pro_charges": charges, "claims": claims, "remits": remits,
        "cdi_queries": [dict(q) for q in b.get("cdi_queries") or []],
        "flowsheet": flowsheet, "lab": lab, "mar": mar, "orders": orders, "prior_lab": _norm_rows(b.get("prior_lab")),
        "prior_orders": _with_order_ids(_norm_rows(b.get("prior_orders")), extras_file),
        "notes": notes, "other_notes": other_notes, "transcripts": transcripts,
        "problem_list": [dict(r) for r in b.get("problem_list") or []],
        "ob_episode": _with_case_extras(b.get("ob_episode"), extras_file.get("ob_episode"), "episode_id"),
        "ob_delivery": delivery,
        "birth_certificate": cert, "links": links, "times": times, "extras": extras,
        "baby_encounter": baby, "mother_encounter": mother,
        # The case file's visit details the encounter table doesn't hold (a prenatal visit's documented total time)
        "other_encounters": [_with_case_extras(o, extras_file.get("encounters"), "csn") for o in
                             b.get("other_encounters") or []],
        "authors": authors,
    }


def _with_case_extras(row: dict | None, case_rows: list[dict] | None, key: str) -> dict | None:
    """A row with the case file's fields the table doesn't have (an episode's LMP, dating, blood type, GBS)."""
    if not row:
        return None
    extra = next((r for r in case_rows or [] if r.get(key) == row.get(key)), {})
    return {**{k: v for k, v in extra.items() if k not in row}, **dict(row)}


def derive_times(enc: dict, orders: list[dict], delivery: dict | None, extras: dict) -> dict:
    """Admission, the inpatient and observation orders, delivery and labor start, and the service date that picks the
    code sets (discharge date, or the visit date while the encounter is open)."""
    inpatient_order = observation_order = None
    for o in orders:
        detail = (o.get("detail") or "").lower()
        if o.get("kind") == "admission" and ("inpatient" in detail or "admit" in detail) and inpatient_order is None:
            inpatient_order = o["ts"]
        if o.get("kind") == "observation" and observation_order is None:
            observation_order = o["ts"]
    for ev in extras.get("adt") or []:
        if ev.get("event") == "inpatient_order" and inpatient_order is None:
            inpatient_order = ts(ev.get("ts"))
        if ev.get("event") == "observation_order" and observation_order is None:
            observation_order = ts(ev.get("ts"))
    if inpatient_order is None and enc.get("setting") in ("inpatient", "obstetric_inpatient"):
        inpatient_order = enc.get("admit_ts")
    if inpatient_order is None and enc.get("setting") == "newborn":
        inpatient_order = enc.get("admit_ts")
    discharge = enc.get("discharge_ts")
    service = (discharge or enc.get("admit_ts") or dt.datetime.now()).date()
    return {"admit": enc.get("admit_ts"), "discharge": discharge, "inpatient_order": inpatient_order,
            "observation_order": observation_order, "service_date": service,
            "delivery": (delivery or {}).get("delivery_ts") if (delivery or {}).get("csn") == enc.get("csn") else None,
            "birth": (delivery or {}).get("delivery_ts") if (delivery or {}).get("baby_csn") == enc.get("csn") else None,
            "labor_start": (delivery or {}).get("labor_start_ts") if (delivery or {}).get("csn") == enc.get("csn") else None}


def fingerprint(ev: dict) -> str:
    """sha256 of the bundle's canonical JSON (what the snapshot stores)."""
    import hashlib
    return hashlib.sha256(canonical(ev).encode()).hexdigest()


def canonical(ev: dict) -> str:
    keep = {k: v for k, v in ev.items() if k not in ("authors",)}
    return json.dumps(db.jsonable(keep), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
