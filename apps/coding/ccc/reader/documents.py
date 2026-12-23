"""The evidence path A reads: an encounter's notes and transcripts, with their authors and roles, from the five
reference cases (data/cases), the frozen challenge set (data/challenge) or the database's note and transcript tables.

Every loader returns the same `Encounter`. It carries evidence only (documents and structured rows); the codes on the
claim, the expected findings and the truth stay with ccc.evaluate.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ccc import paths

from .schema import PROVIDER_ROLES

SIGNED = ("signed", "addendum")
NOT_PROVIDER_NOTES = ("nursing", "dietitian")
STRUCTURED = ("flowsheet", "lab", "mar", "orders", "ob_delivery", "ob_episode", "problem_list", "birth_certificate")
SINGLE = ("ob_delivery", "ob_episode", "birth_certificate")


@dataclass
class Doc:
    doc_id: str
    kind: str                       # note, transcript
    note_id: str | None = None
    transcript_id: str | None = None
    note_kind: str | None = None    # hp, progress, discharge, ... (SPEC 3.4)
    title: str | None = None
    author_id: str | None = None
    author_title: str | None = None  # hospitalist, registered nurse, ...
    author_role: str | None = None   # one of schema.ROLES
    status: str | None = None
    service_from: str | None = None
    signed_ts: str | None = None
    text: str = ""                   # notes
    turns: list[dict] = field(default_factory=list)  # transcripts: {turn, ts, speaker, role, text}
    ts_start: str | None = None
    ts_end: str | None = None

    @property
    def provider_documentation(self) -> bool:
        """A signed note by a physician or advanced practice provider (I.A.19). Transcripts never are."""
        return (self.kind == "note" and (self.status or "signed") in SIGNED and self.author_role in PROVIDER_ROLES
                and (self.note_kind or "") not in NOT_PROVIDER_NOTES)

    def body(self) -> str:
        """The text a hash is taken over: the note, or every turn as '[n] role: text'."""
        if self.kind == "note":
            return self.text
        return "\n".join(f"[{t['turn']}] {t.get('role') or 'other'}: {t['text']}" for t in self.turns)

    def meta(self) -> dict:
        return {"doc_id": self.doc_id, "kind": self.kind, "note_id": self.note_id, "transcript_id": self.transcript_id,
                "note_kind": self.note_kind, "title": self.title, "author_id": self.author_id,
                "author_role": self.author_role, "author_title": self.author_title, "status": self.status,
                "service_from": self.service_from, "signed_ts": self.signed_ts, "ts_start": self.ts_start,
                "ts_end": self.ts_end, "provider_documentation": self.provider_documentation,
                "text_sha256": hashlib.sha256(self.body().encode("utf-8")).hexdigest()}


@dataclass
class Encounter:
    csn: str
    case_id: str | None
    source: str                      # reference_case, challenge, database
    setting: str
    admit_ts: str | None
    discharge_ts: str | None
    age: int | None = None
    sex: str | None = None
    age_days: list[int] | None = None
    hospital_id: str | None = None
    payer_id: str | None = None
    template: str | None = None
    delivery_ts: str | None = None
    labor_start_ts: str | None = None
    documents: list[Doc] = field(default_factory=list)
    structured: dict[str, list[dict]] = field(default_factory=dict)

    @property
    def discharge_date(self) -> str | None:
        return (self.discharge_ts or self.admit_ts or "")[:10] or None

    def doc(self, doc_id: str) -> Doc | None:
        return next((d for d in self.documents if d.doc_id == doc_id), None)

    def encounter_dict(self) -> dict:
        """The encounter fields the engines take (ccc.signals, ccc.codebuilder)."""
        return {"csn": self.csn, "case_id": self.case_id, "setting": self.setting, "template": self.template,
                "admit_ts": self.admit_ts, "discharge_ts": self.discharge_ts, "discharge_date": self.discharge_date,
                "age": self.age, "sex": self.sex, "age_days": self.age_days, "hospital_id": self.hospital_id,
                "payer_id": self.payer_id, "delivery_ts": self.delivery_ts, "labor_start_ts": self.labor_start_ts}

    def evidence_dict(self) -> dict:
        """SPEC 3.4-shaped rows for ccc.signals.evaluate and ccc.codebuilder.build_codes."""
        notes = [{"note_id": d.note_id, "csn": self.csn, "author_id": d.author_id, "author_role": d.author_role,
                  "author_title": d.author_title, "kind": d.note_kind, "service_from": d.service_from,
                  "signed_ts": d.signed_ts, "status": d.status, "title": d.title, "text": d.text,
                  "provider_documentation": d.provider_documentation}
                 for d in self.documents if d.kind == "note"]
        transcripts = [{"transcript_id": d.transcript_id, "csn": self.csn, "ts_start": d.ts_start, "ts_end": d.ts_end,
                        "turns": d.turns} for d in self.documents if d.kind == "transcript"]
        out = {"encounter": self.encounter_dict(), "notes": notes, "transcripts": transcripts}
        for k in STRUCTURED:
            out[k] = list(self.structured.get(k) or [])
        out["prior_lab"] = list(self.structured.get("prior_lab") or [])
        for k in SINGLE:  # one row per encounter: the engines take these as a dict
            out[k] = out[k][0] if out.get(k) else None
        return out


# --- roles ------------------------------------------------------------------------------------------------------------
_APP_CREDENTIALS = {"NP", "FNP", "ANP", "ACNP", "PA", "PA-C", "CNM", "CRNA", "DNP", "APRN"}
_PHYSICIAN_CREDENTIALS = {"MD", "DO", "MBBS"}


def role_for(title: str | None, credential: str | None = None) -> str:
    """A document author's or speaker's role (schema.ROLES) from a title such as 'hospitalist' or 'certified nurse
    midwife', and a credential such as 'MD' or 'RN' when known."""
    t = (title or "").strip().lower()
    c = (credential or "").strip().upper()
    if t in ("patient",):
        return "patient"
    if t in ("family", "spouse", "parent", "caregiver") or "family" in t:
        return "family"
    if "midwife" in t or "nurse practitioner" in t or "physician assistant" in t or "nurse anesthetist" in t \
            or c in _APP_CREDENTIALS:
        return "advanced_practice"
    if "nurse" in t or c in ("RN", "LPN", "LVN", "BSN"):
        return "nurse"
    if "dietitian" in t or "nutrition" in t or c in ("RD", "RDN", "LDN"):
        return "dietitian"
    if any(w in t for w in ("assistant", "technician", "scribe", "therapist", "pharmacist", "social worker",
                            "case manager", "chaplain", "coder")) or c in ("CMA", "MA", "CNA", "EMT", "RT", "PT",
                                                                          "PHARMD", "LCSW"):
        return "other"
    if c in _PHYSICIAN_CREDENTIALS or t in ("physician", "doctor", "provider") or t.endswith(("ist", "ian", "eon")) \
            or any(w in t for w in ("physician", "doctor", "hospitalist", "surgeon", "obstetrician", "laborist",
                                    "attending", "resident", "intensivist", "pediatrician")):
        return "physician"
    return "other"


# --- the five reference cases -------------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def _providers() -> dict[str, dict]:
    p = paths.CASES / "providers.json"
    if not p.exists():
        return {}
    return {x["prov_id"]: x for x in json.loads(p.read_text(encoding="utf-8")).get("providers", [])}


def _age(birth_date: str | None, on: str | None) -> int | None:
    if not birth_date or not on:
        return None
    b, d = dt.date.fromisoformat(birth_date[:10]), dt.date.fromisoformat(on[:10])
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def _transcript_doc(tid: str, t: dict, *, ts_start: str | None = None, ts_end: str | None = None) -> Doc:
    speakers = {s.get("id"): s for s in t.get("speakers") or []}
    turns = []
    for x in t.get("turns") or []:
        role = x.get("role") or (speakers.get(x.get("speaker")) or {}).get("role") or "other"
        turns.append({"turn": int(x["turn"]), "ts": x.get("ts"), "speaker": x.get("speaker"),
                      "role": role if role in ("physician", "nurse", "patient", "family") else role_for(role),
                      "text": x.get("text") or ""})
    return Doc(doc_id=f"transcript:{tid}", kind="transcript", transcript_id=tid, title=t.get("title"),
               ts_start=ts_start or t.get("start") or t.get("ts_start"), ts_end=ts_end or t.get("end") or t.get("ts_end"),
               turns=turns, status="recorded")


def reference_case_ids() -> list[str]:
    return sorted(p.name for p in paths.CASES.glob("c*-*") if (p / "case.json").exists())


def from_reference(case_id: str, root: Path | None = None) -> list[Encounter]:
    """The encounters of one reference case that have notes or transcripts, with their structured rows."""
    d = (root or paths.CASES) / case_id
    case = json.loads((d / "case.json").read_text(encoding="utf-8"))
    provs = _providers()
    pats = {p["pat_id"]: p for p in case.get("patients", [])}
    out = []
    for e in case.get("encounters", []):
        csn = e["csn"]
        docs: list[Doc] = []
        for n in case.get("notes", []):
            if n["csn"] != csn:
                continue
            prov = provs.get(n.get("author_id") or "") or {}
            text = (d / n["path"]).read_text(encoding="utf-8") if n.get("path") else n.get("text") or ""
            docs.append(Doc(doc_id=f"note:{n['note_id']}", kind="note", note_id=n["note_id"], note_kind=n.get("kind"),
                            title=n.get("title"), author_id=n.get("author_id"), author_title=prov.get("role"),
                            author_role=role_for(prov.get("role"), prov.get("credential")), status=n.get("status"),
                            service_from=n.get("service_from"), signed_ts=n.get("signed_ts"), text=text))
        for t in case.get("transcripts", []):
            if t["csn"] != csn or not t.get("path"):
                continue
            body = json.loads((d / t["path"]).read_text(encoding="utf-8"))
            docs.append(_transcript_doc(t["transcript_id"], body, ts_start=t.get("ts_start"), ts_end=t.get("ts_end")))
        if not docs:
            continue
        structured = {k: [r for r in case.get(k, []) if r.get("csn") == csn] for k in
                      ("flowsheet", "lab", "mar", "orders", "ob_delivery")}
        structured["ob_episode"] = [r for r in case.get("ob_episode", []) if r.get("episode_id") == e.get("episode_id")]
        structured["problem_list"] = [r for r in case.get("problem_list", []) if r.get("pat_id") == e.get("pat_id")]
        structured["birth_certificate"] = [r for r in case.get("birth_certificate", []) if r.get("baby_csn") == csn]
        same_patient = {x["csn"] for x in case.get("encounters", []) if x.get("pat_id") == e.get("pat_id")}
        structured["prior_lab"] = [r for r in case.get("lab", []) if r.get("csn") != csn and r.get("csn") in same_patient
                                   and str(r.get("ts") or "") < str(e.get("admit_ts") or "")]
        deliveries = structured["ob_delivery"] or [r for r in case.get("ob_delivery", []) if r.get("baby_csn") == csn]
        pat = pats.get(e.get("pat_id")) or {}
        out.append(Encounter(
            csn=csn, case_id=case_id, source="reference_case", setting=e["setting"], admit_ts=e.get("admit_ts"),
            discharge_ts=e.get("discharge_ts"), age=_age(pat.get("birth_date"), e.get("admit_ts")), sex=pat.get("sex"),
            hospital_id=e.get("hospital_id"), payer_id=e.get("payer_id"), template=e.get("template"),
            delivery_ts=deliveries[0].get("delivery_ts") if deliveries else None,
            labor_start_ts=deliveries[0].get("labor_start_ts") if deliveries else None,
            documents=docs, structured=structured))
    return out


def reference_encounters(root: Path | None = None) -> list[Encounter]:
    return [e for cid in reference_case_ids() for e in from_reference(cid, root)]


# --- the frozen challenge set -------------------------------------------------------------------------------------------
def from_challenge(case: dict) -> Encounter:
    """One challenge case's evidence (its `evidence` block and the encounter fields), without its answers."""
    ev = case.get("evidence") or {}
    docs: list[Doc] = []
    for n in ev.get("notes") or []:
        title = n.get("author_role")
        docs.append(Doc(doc_id=f"note:{n['note_id']}", kind="note", note_id=n["note_id"], note_kind=n.get("kind"),
                        title=n.get("title"), author_id=n.get("author_id"), author_title=title,
                        author_role=role_for(title, n.get("credential")), status=n.get("status"),
                        service_from=n.get("service_from"), signed_ts=n.get("signed_ts"), text=n.get("text") or ""))
    t = ev.get("transcript")
    for tr in ([t] if isinstance(t, dict) else (t or [])):
        docs.append(_transcript_doc(tr["transcript_id"], tr))
    structured = {k: list(v or []) for k, v in (ev.get("structured") or {}).items()}
    deliveries = structured.get("ob_delivery") or []
    pat = case.get("patient") or {}
    return Encounter(
        csn=case["csn"], case_id=case["case_id"], source="challenge", setting=case["setting"],
        admit_ts=case.get("admit_ts"), discharge_ts=case.get("discharge_ts"), age=pat.get("age"), sex=pat.get("sex"),
        age_days=pat.get("age_days"), hospital_id=case.get("hospital_id"), payer_id=case.get("payer_id"),
        template=None, delivery_ts=deliveries[0].get("delivery_ts") if deliveries else None,
        labor_start_ts=deliveries[0].get("labor_start_ts") if deliveries else None, documents=docs,
        structured=structured)


def challenge_cases(root: Path | None = None) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(((root or paths.CHALLENGE) / "cases").glob("ch-*.json"))]


# --- the database ---------------------------------------------------------------------------------------------------
def _iso(v: Any) -> str | None:
    if v is None:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def from_db(csn: str, con) -> Encounter | None:
    """An encounter's notes and transcripts from the note, transcript and provider tables."""
    from ccc import db  # noqa: PLC0415

    enc = db.rows("SELECT * FROM encounter WHERE csn = ?", [csn], con=con)
    if not enc:
        return None
    e = enc[0]
    pat = (db.rows("SELECT * FROM patient WHERE pat_id = ?", [e.get("pat_id")], con=con) or [{}])[0]
    provs = {p["prov_id"]: p for p in db.rows(
        "SELECT * FROM provider WHERE prov_id IN (SELECT author_id FROM note WHERE csn = ?)", [csn], con=con)}
    docs: list[Doc] = []
    for n in db.rows("SELECT * FROM note WHERE csn = ? ORDER BY service_from, note_id", [csn], con=con):
        prov = provs.get(n.get("author_id")) or {}
        title = prov.get("role") or prov.get("specialty")
        if not title:
            title = {"nursing": "registered nurse", "dietitian": "dietitian"}.get(n.get("kind") or "", "physician")
        docs.append(Doc(doc_id=f"note:{n['note_id']}", kind="note", note_id=n["note_id"], note_kind=n.get("kind"),
                        title=n.get("title"), author_id=n.get("author_id"), author_title=title,
                        author_role=role_for(title, prov.get("credential")), status=n.get("status"),
                        service_from=_iso(n.get("service_from")), signed_ts=_iso(n.get("signed_ts")),
                        text=n.get("text") or ""))
    for t in db.rows("SELECT * FROM transcript WHERE csn = ? ORDER BY ts_start", [csn], con=con):
        p = Path(t["path"]) if t.get("path") else None
        if p is not None and not p.is_absolute():
            p = next((c for c in (paths.ROOT / p, paths.DATA / p, paths.CASES / p) if c.exists()), None)
        if p is None or not p.exists():
            continue
        docs.append(_transcript_doc(t["transcript_id"], json.loads(p.read_text(encoding="utf-8")),
                                    ts_start=_iso(t.get("ts_start")), ts_end=_iso(t.get("ts_end"))))
    structured = {}
    for k in ("flowsheet", "lab", "mar", "orders", "ob_delivery"):
        try:
            structured[k] = [{kk: _iso(vv) if isinstance(vv, (dt.date, dt.datetime)) else vv for kk, vv in r.items()}
                             for r in db.rows(f"SELECT * FROM {k} WHERE csn = ? ORDER BY ts" if k != "ob_delivery"
                                              else f"SELECT * FROM {k} WHERE csn = ?", [csn], con=con)]
        except Exception:  # noqa: BLE001 - a table the population doesn't fill yet
            structured[k] = []
    deliveries = structured.get("ob_delivery") or []
    return Encounter(
        csn=csn, case_id=e.get("case_id"), source="database", setting=e.get("setting") or "inpatient",
        admit_ts=_iso(e.get("admit_ts")), discharge_ts=_iso(e.get("discharge_ts")),
        age=_age(_iso(pat.get("birth_date")), _iso(e.get("admit_ts"))), sex=pat.get("sex"),
        hospital_id=e.get("hospital_id"), payer_id=e.get("payer_id"), template=e.get("template"),
        delivery_ts=_iso(deliveries[0].get("delivery_ts")) if deliveries else None,
        labor_start_ts=_iso(deliveries[0].get("labor_start_ts")) if deliveries else None,
        documents=docs, structured=structured)
