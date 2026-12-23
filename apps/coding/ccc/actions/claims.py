"""Claim work (DEMO.md, round 3): an encounter's claims as Epic has them, and the drafts made here to add a code or to
accept a suggested change. Epic is simulated.

    list_claims(pat_id=None, csn=None)  every claim of the patient or encounter: Epic's and the ones made here
    preview(body)                       a dry run: the claim it touches and the mode, the lines before and after, the
                                        changes, the repriced payment, the claim edits that ran, what is blocked and
                                        why, and the documents
    save(body, by)                      the same, kept as a draft; each finding it applies is accepted on the claim and
                                        its claim-correction action is done, linked to the claim
    document(claim_id, fmt, version)    the readable form (UB-04 or CMS-1500) or the X12 837 text
    submit(claim_id, by)                a simulated submission: the clearinghouse's 999, the payer's 277CA, then the
                                        835 come on the scheduler (tick)
    discard(claim_id, by)               drops a draft made here and puts back what saving it changed
    reset(con)                          clears the claims made here (build_actions --cases)

A body is {pat_id, csn, record: hospital | professional, add: [code_row_id], apply: [finding_id], claim_id?}. The
encounter's claim of that kind sets the mode, as billing does it:
- update: the claim hasn't gone out (drafted or pending): a new version of the same claim;
- replacement: it has gone out (sent, accepted or paid): a new claim with frequency 7 that points to the original
  (type of bill xx7 on an 837I; CLM05-3 7 and REF*F8 with the payer's claim number on an 837P);
- new: the encounter has no claim of that kind.

A draft's lines are always rebuilt from the claim it updates or replaces plus everything accepted on it so far, so
saving again adds to the same draft. The code lines (code_row_id, can_add, change_kind, supported, source_ref) are the
engines' (table code_line, written with the Patient 360 export); claims, charges and findings come from the coding
database. Payment is repriced with the engines the findings use: the MS-DRG grouper and pricing for inpatient stays,
APCs for hospital outpatient claims, the physician fee schedule (with the anesthesia formula) for professional claims.
No timing rule (a filing limit, a DRG review window) is shown: none is in the rule registry.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
from typing import Any

from ccc import db, refdata
from ccc.actions import claim_docs, clock, context, drafters, plain, store
from ccc.actions import findings as F

log = logging.getLogger("ccc.actions.claims")

FORMS = {"837I": "UB-04", "837P": "CMS-1500"}
RECORD_KIND = {"hospital": "837I", "professional": "837P"}
KIND_RECORD = {v: k for k, v in RECORD_KIND.items()}
# Where a finding's change lands: the hospital account's claim or the professional claim.
HOSPITAL_RECORDS = {"facility_claim", "psi_hac", "risk_model", "state_file"}
PRO_RECORDS = {"pro_claim", "hcc"}
CLAIM_ACTION_KINDS = ("coding_change", "replacement_claim", "void_claim", "charge_correction")
UNSENT = {"drafted", "pending", "pended", "hold", "draft"}
WAITING = {"missing_documentation", "query_open"}
STATUS_WORDS = {"needs_second_review": "Needs second review",
                "drafted": "Not sent yet", "pending": "Pending, not sent", "pended": "Pending, not sent",
                "draft": "Draft, not sent", "submitted": "Sent", "accepted": "Accepted for processing",
                "rejected": "Rejected", "paid": "Paid", "denied": "Denied", "review": "Paid, under review",
                "billed": "Sent", "discarded": "Discarded"}
# The simulated submission: each answer, its delay key and demo/real seconds when it isn't in connectors.DELAYS.
STEPS = {"999": ("clearinghouse.999", "277ca"), "277ca": ("clearinghouse.277ca", "835"), "835": ("clearinghouse.835", None)}
OWN_DELAYS = {"clearinghouse.999": (2, 600)}


class ClaimError(ValueError):
    """A request the claims API can't carry out: {error, message} with an HTTP status."""

    def __init__(self, message: str, error: str = "bad_request", status: int = 400, reasons: list[str] | None = None,
                 blockers: list[dict] | None = None):
        super().__init__(message)
        self.error, self.status, self.reasons, self.blockers = error, status, reasons or [], blockers or []

    def payload(self) -> dict:
        return {"error": self.error, "message": str(self), **({"reasons": self.reasons} if self.reasons else {}),
                **({"blockers": self.blockers} if self.blockers else {})}


def _j(x: Any) -> Any:
    if isinstance(x, str):
        try:
            return json.loads(x)
        except ValueError:
            return x
    return x


def _raw(code: str | None) -> str:
    return (code or "").replace(".", "").upper()


def _family(code: str, kind: str) -> str:
    if kind == "dx":
        return "icd10cm"
    if kind == "px":
        return "icd10pcs"
    return "cpt" if code[:1].isdigit() else "hcpcs"


def _display(code: str, kind: str) -> str:
    return refdata.dotted(code, "icd10cm") if kind == "dx" and code else code


_LABELS: dict[tuple, str | None] = {}


def _label(code: str, kind: str, on: dt.date) -> str | None:
    key = (code, kind, on)
    if key not in _LABELS:
        try:
            r = refdata.lookup(_family(code, kind), code, on)
        except Exception:  # noqa: BLE001
            r = None
        _LABELS[key] = (r or {}).get("label")
    return _LABELS[key]


def _date(x: Any) -> dt.date | None:
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


# --- the engines' code lines -------------------------------------------------------------------------------------------
class Rows:
    """The encounter's code lines (table code_line), by id, by source and by code."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.by_id = {r["code_row_id"]: r for r in rows if r.get("code_row_id")}
        self.by_source: dict[str, list[dict]] = {}
        for r in rows:
            if r.get("source_ref"):
                self.by_source.setdefault(r["source_ref"], []).append(r)

    def find(self, record: str, code: str, source: str | None = None, dos: Any = None,
             used: set[str] | None = None) -> dict | None:
        """The code line for a claim line: the one at its source with the same code, else the record's one line with
        that code (and service date, when several share the code). A source holding another code (the account's lines
        renumbered since the code lines were written) or an ambiguous code matches nothing, and a code line already
        matched to another claim line isn't matched again."""
        code, used = _raw(code), used or set()

        def same_day(r: dict) -> bool:
            return not dos or not r.get("service_date") or str(r["service_date"])[:10] == str(dos)[:10]
        same = [r for r in self.by_source.get(source or "") or [] if r.get("code_row_id") not in used]
        hit = next((r for r in same if _raw(r.get("code")) == code and same_day(r)), None)
        if hit or not code:
            return hit
        hits = [r for r in self.rows if r.get("record") == record and _raw(r.get("code")) == code
                and r.get("code_row_id") not in used]
        prefix = str(source or "").split(":", 1)[0]
        if prefix == "account_lines":
            # An account line matches only another account line's code line.
            hits = [r for r in hits if str(r.get("source_ref") or "").startswith("account_lines:")]
        elif prefix in ("account_dx", "account_px", "pro_charge"):
            hits = [r for r in hits if str(r.get("source_ref") or "").split(":", 1)[0] in (prefix, "finding")] or hits
        if dos and len(hits) > 1:
            hits = [r for r in hits if str(r.get("service_date") or "")[:10] == str(dos)[:10]]
        if len(hits) > 1:
            hits = [r for r in hits if str(r.get("source_ref") or "").startswith("finding:")] or hits
        return hits[0] if len(hits) == 1 else None

    def id_for(self, record: str, code: str, csn: str, source: str | None = None, tx: str | None = None,
               dos: Any = None, used: set[str] | None = None) -> str | None:
        r = self.find(record, code, source, dos, used)
        if r and r.get("code_row_id"):
            if used is not None:
                used.add(r["code_row_id"])
            return r["code_row_id"]
        if self.rows:
            return None  # the engines' code lines don't list it
        return f"k-{csn}-{record}-{_raw(code)}" + (f"-{tx}" if tx else "")

    def merge(self, rows: list[dict]) -> None:
        """Add another encounter's code lines (a claim whose charges span visits, such as a global maternity package)."""
        for r in rows:
            if r.get("code_row_id") and r["code_row_id"] not in self.by_id:
                self.rows.append(r)
                self.by_id[r["code_row_id"]] = r
                if r.get("source_ref"):
                    self.by_source.setdefault(r["source_ref"], []).append(r)

    def for_finding(self, fid: str) -> dict | None:
        src = self.by_source.get(f"finding:{fid}")
        if src:
            return src[0]
        return next((r for r in self.rows if fid in _ids(r.get("finding_ids") or r.get("finding_id"))), None)

    def changes_of(self, row: dict) -> list[str]:
        """The findings whose acceptance changes the claim through this line (change_kind other than none)."""
        fids, kinds = _ids(row.get("finding_ids") or row.get("finding_id")), _ids(row.get("change_kind"))
        return [f for i, f in enumerate(fids) if (kinds[i] if i < len(kinds) else (kinds[-1] if kinds else "none"))
                not in ("none", "")]


def _ids(x: Any) -> list[str]:
    if isinstance(x, (list, tuple)):
        return [str(v) for v in x if v]
    return [v.strip() for v in str(x or "").split(",") if v.strip()]


def code_rows(con, csn: str) -> Rows:
    if "code_line" not in db.tables(con):
        return Rows([])
    rows = db.rows("SELECT * FROM code_line WHERE CAST(csn AS VARCHAR) = ?", [str(csn)], con=con)
    for r in rows:
        for k in ("on_claim", "can_add", "supported"):
            if isinstance(r.get(k), str):
                r[k] = r[k].lower() in ("true", "1", "yes")
    return Rows(rows)


def _other_row(con, row_id: str) -> dict | None:
    """A code line of any encounter (to name the code of one sent to the wrong encounter)."""
    if "code_line" not in db.tables(con):
        return None
    r = db.rows("SELECT code, record, kind FROM code_line WHERE code_row_id = ?", [row_id], con=con)
    return r[0] if r else None


def parse_row_id(row_id: str) -> dict | None:
    m = re.fullmatch(r"k-(\d+)-(hospital|professional)-([A-Za-z0-9.]+?)(?:-([A-Za-z0-9-]+))?", row_id or "")
    return {"csn": m[1], "record": m[2], "code": _raw(m[3]), "tail": m[4]} if m else None


# --- the encounter and Epic's claims ------------------------------------------------------------------------------------
class Encounter:
    """What a claim of the encounter needs: the actions' context (claims, charges, notes, queries) and the engines'
    evidence bundle (pricing and edits)."""

    def __init__(self, csn: str, con):
        self.csn = str(csn)
        self.con = con
        self.ctx = context.load(self.csn, con)
        if self.ctx is None:
            raise ClaimError(f"No encounter {csn}.", "not_found", 404)
        self._ev: dict | None = None
        self.rows = code_rows(con, self.csn)
        self.service_date = self.ctx.service_date
        self.pat_id = (self.ctx.enc or {}).get("pat_id") or (self.ctx.patient or {}).get("pat_id")
        try:
            from ccc.reconcile import demo
            self.pat_id = demo.patient_of({**(self.ctx.enc or {}), "case_id": self.ctx.case_id}) or self.pat_id
        except Exception:  # noqa: BLE001 - the engines' demo layer is optional here
            pass

    @property
    def ev(self) -> dict:
        """The engines' evidence bundle, loaded when first needed (a visit with no claim never needs it)."""
        if self._ev is None:
            from ccc import evidence
            self._ev = evidence.load(self.csn, self.con)
        return self._ev

    @property
    def har(self) -> str | None:
        return self.ctx.hsp_account_id

    @property
    def inpatient(self) -> bool:
        return self.ctx.setting in ("inpatient", "obstetric_inpatient", "newborn")

    def epic_claims(self, kind: str) -> list[dict]:
        if kind == "837I":
            return [c for c in self.ctx.claims if c.get("kind") == "837I" and self.har and
                    str(c.get("hsp_account_id") or "") == str(self.har)]
        mine = set(self.ctx.charges)
        return [c for c in self.ctx.claims if c.get("kind") == "837P" and set(c.get("charge_ids") or []) & mine]

    def setting_of(self, csn: Any) -> str | None:
        """The setting of the encounter a charge was posted on (a prenatal office visit on a global maternity claim)."""
        csn = str(csn or self.csn)
        if csn == self.csn:
            return self.ctx.setting
        cache = self.__dict__.setdefault("_settings", {})
        if csn not in cache:
            r = db.rows("SELECT setting FROM encounter WHERE CAST(csn AS VARCHAR) = ?", [csn], con=self.con) \
                if "encounter" in db.tables(self.con) else []
            cache[csn] = r[0]["setting"] if r else None
        return cache[csn]

    def claim_charges(self, c: dict) -> list[dict]:
        """Every charge on a professional claim, whichever visit it was posted on (a global maternity claim carries
        the prenatal visits' charges beside the delivery), in the claim's order. Their code lines join this
        encounter's."""
        ids = [str(x) for x in c.get("charge_ids") or []]
        have = {cid: ch for cid, ch in self.ctx.charges.items() if cid in ids}
        missing = [cid for cid in ids if cid not in have]
        if missing:
            for ch in context._in(self.con, set(db.tables(self.con)), "pro_charge", "charge_id", missing):
                have[str(ch["charge_id"])] = ch
            for csn in sorted({str(ch.get("csn")) for ch in have.values()} - {self.csn}):
                self.rows.merge(code_rows(self.con, csn).rows)
        return [have[cid] for cid in ids if cid in have]


def _sent(c: dict) -> bool:
    if c.get("created_here"):
        return c.get("status") not in ("draft", "needs_second_review", "discarded")
    return bool(c.get("submitted_ts")) or (c.get("status") or "").lower() not in UNSENT


def _type_of_bill(enc: Encounter, frequency: str) -> str:
    """Type of bill: 011x for an inpatient stay, 013x for a hospital outpatient claim; x is the frequency."""
    return f"{'011' if enc.inpatient else '013'}{frequency}"


def _place_of_service(setting: str) -> str:
    return {"clinic": "11", "emergency": "23", "observation": "22", "outpatient_surgery": "22", "inpatient": "21",
            "obstetric_inpatient": "21", "newborn": "21"}.get(setting or "", "11")


def _surgical_cpt(code: str | None) -> bool:
    return bool(code) and str(code).isdigit() and 10000 <= int(code) <= 69999


def _person(enc: Encounter, prov_id: str | None) -> dict:
    name = enc.ctx.provider_name(prov_id) or ""
    parts = name.split(",")[0].split()
    return {"prov_id": prov_id, "name": name, "first": parts[0] if parts else "", "last": parts[-1] if parts else "",
            "npi": claim_docs.npi(prov_id or "provider")}


def _operating(enc: Encounter, lines: list[dict]) -> dict | None:
    """The operating physician a facility claim names when it lists a surgical procedure (ICD-10-PCS Medical and
    Surgical or Obstetrics sections, or a CPT surgery code on a line): the surgeon whose professional charge on the
    encounter is a surgery code, else the attending."""
    live = [ln for ln in lines if ln.get("change") != "removed"]
    if not any((ln["kind"] == "px" and str(ln.get("code_raw") or "")[:1] in ("0", "1")) or
               (ln["kind"] == "service" and _surgical_cpt(ln.get("code_raw"))) for ln in live):
        return None
    prov = next((ch.get("prov_id") for ch in enc.ctx.charges.values() if _surgical_cpt(ch.get("code"))), None)
    return _person(enc, prov or (enc.ctx.enc or {}).get("attending_id"))


def _parties(enc: Encounter, kind: str, prov_id: str | None, lines: list[dict] | None = None) -> dict:
    ctx = enc.ctx
    pat = ctx.patient or {}
    name = pat.get("name") or ""
    parts = name.split()
    hosp = ctx.hospital or {}
    pid = ctx.payer_id or ""
    pkind = ("medicare_advantage" if pid.startswith("ma-") else "medicare" if pid == "medicare" else
             "medicaid_managed" if pid.startswith("nc-") else str((ctx.payer or {}).get("kind") or "commercial"))
    prov_id = prov_id or (ctx.enc or {}).get("attending_id")
    hname = hosp.get("name") or hosp.get("short") or "Hospital"
    billing = f"{hosp.get('short') or hname} Physician Group" if kind == "837P" else hname
    out = {
        "patient": {"name": name, "first": parts[0] if parts else "", "last": parts[-1] if parts else "",
                    "mrn": pat.get("mrn"), "birth_date": str(pat.get("birth_date") or "")[:10] or None,
                    "sex": pat.get("sex"), "pat_id": enc.pat_id, "address": _home(enc),
                    "member_id": f"{re.sub(r'[^A-Z]', '', pid.upper())[:4]}{claim_docs._digits('member|' + str(enc.pat_id), 9)}"},
        "billing": {"name": billing, "npi": claim_docs.npi(billing), "tax_id": claim_docs.tax_id(billing),
                    "street": "100 Medical Park Dr", "city": hosp.get("city") or "Charlotte",
                    "state": hosp.get("state") or "NC", "zip": hosp.get("zip") or "28204"},
        "payer": {"id": pid, "name": payer_name(pid, enc.con) or (ctx.payer or {}).get("name") or pid, "kind": pkind},
        ("attending" if kind == "837I" else "rendering"): _person(enc, prov_id),
    }
    if kind == "837I" and lines is not None:
        out["operating"] = _operating(enc, lines)
    return out


def _hospital_lines(enc: Encounter) -> list[dict]:
    on, har, csn = enc.service_date, enc.har, enc.csn
    out: list[dict] = []
    for d in sorted(enc.ctx.dx, key=lambda d: d.get("line") or 0):
        src = f"account_dx:{har}#{d.get('line')}"
        out.append({"kind": "dx", "seq": d.get("line"), "code": _display(d["code"], "dx"), "code_raw": d["code"],
                    "label": _label(d["code"], "dx", on), "poa": d.get("poa"), "source_ref": src,
                    "code_row_id": enc.rows.id_for("hospital", d["code"], csn, src)})
    for p in sorted(enc.ctx.px, key=lambda p: p.get("line") or 0):
        src = f"account_px:{har}#{p.get('line')}"
        out.append({"kind": "px", "seq": p.get("line"), "code": p["code"], "code_raw": p["code"],
                    "label": _label(p["code"], "px", on), "dos": str(p.get("px_date") or "")[:10] or None,
                    "source_ref": src, "code_row_id": enc.rows.id_for("hospital", p["code"], csn, src)})
    used: set[str] = set()
    for ln in sorted(enc.ev.get("account_lines") or [], key=lambda x: x.get("line") or 0):
        src = f"account_lines:{har}#{ln.get('line')}"
        code = ln.get("hcpcs") or None
        out.append({"kind": "service", "seq": ln.get("line"), "code": code, "code_raw": code,
                    "label": (_label(code, "service", on) if code else None) or ln.get("description"),
                    "revenue_code": ln.get("revenue_code"),
                    "modifiers": list(ln.get("modifiers") or []), "units": ln.get("units") or 1,
                    "charge": float(ln.get("charge") or 0), "dos": str(ln.get("service_date") or on)[:10],
                    "source_ref": src,
                    "code_row_id": enc.rows.id_for("hospital", code or str(ln.get("revenue_code") or ""), csn, src,
                                                   dos=ln.get("service_date"), used=used)})
    return out


def pro_lines(enc: Encounter, charges: list[dict]) -> list[dict]:
    """A professional claim's lines from its charges: the claim's diagnoses (A to L) and each service line with its
    pointers to them."""
    on = enc.service_date
    dx_codes: list[str] = []
    for ch in charges:
        for d in ch.get("dx") or []:
            if d not in dx_codes:
                dx_codes.append(d)
    dx_codes = dx_codes[:12]
    out: list[dict] = []
    for i, d in enumerate(dx_codes, 1):
        first = next((ch for ch in charges if d in (ch.get("dx") or [])), {})
        src = f"pro_charge:{first.get('charge_id')}#dx{(first.get('dx') or []).index(d) + 1}"
        out.append({"kind": "dx", "seq": i, "code": _display(d, "dx"), "code_raw": d, "label": _label(d, "dx", on),
                    "poa": None, "source_ref": src,
                    "code_row_id": enc.rows.id_for("professional", d, enc.csn, src)})
    for n, ch in enumerate(charges, 1):
        src = f"pro_charge:{ch['charge_id']}"
        ptr = [dx_codes.index(d) + 1 for d in (ch.get("dx") or []) if d in dx_codes][:4]
        row = next((r for r in enc.rows.by_source.get(src) or [] if r.get("kind") == "service"), None) or {}
        out.append({"kind": "service", "seq": n, "code": ch["code"], "code_raw": ch["code"],
                    "label": _label(ch["code"], "service", on), "modifiers": list(ch.get("modifiers") or []),
                    "units": ch.get("units") or 1, "charge": float(ch.get("billed_amount") or 0),
                    "dos": str(ch.get("dos") or "")[:10] or None, "pointers": ptr,
                    "pointer_codes": [_display(dx_codes[p - 1], "dx") for p in ptr], "charge_id": ch["charge_id"],
                    "prov_id": ch.get("prov_id"),
                    "place_of_service": str(row.get("place_of_service") or row.get("pos") or "") or
                    _place_of_service(enc.setting_of(ch.get("csn")) or enc.ctx.setting),
                    "minutes": ch.get("minutes") or ch.get("anesthesia_minutes") or _anesthesia_minutes(enc, ch),
                    "source_ref": src,
                    "code_row_id": enc.rows.id_for("professional", ch["code"], enc.csn, src, ch["charge_id"])})
    return out


def _is_anesthesia(code: str | None) -> bool:
    return bool(code) and str(code).isdigit() and 100 <= int(code) <= 1999


def _anesthesia_minutes(enc: Encounter, ch: dict) -> int | None:
    """An anesthesia line's time, from its code line (the engines' export carries it from the anesthesia record)."""
    if not _is_anesthesia(ch.get("code")):
        return None
    row = next((r for r in enc.rows.by_source.get(f"pro_charge:{ch.get('charge_id')}") or []
                if r.get("kind") == "service"), None) or {}
    m = row.get("anesthesia_minutes")
    return int(m) if m not in (None, "") else None


# Plain words for revenue codes billed without a HCPCS code (a hospital account's pharmacy and supply lines).
REVENUE_WORDS = {"0250": "Pharmacy", "0258": "Pharmacy, IV solutions", "0270": "Medical and surgical supplies",
                 "0272": "Sterile supplies", "0278": "Implants", "0370": "Anesthesia", "0710": "Recovery room",
                 "0720": "Labor and delivery room", "0170": "Nursery", "0171": "Nursery, newborn"}


def _line_issues(enc: Encounter, lines: list[dict]) -> list[dict]:
    """Each line as the claim lists it: what changed (nothing yet, on Epic's claim) and the issues the engines found on
    its code line (finding_ids, change_kind; none when the line agrees with the record)."""
    for ln in lines:
        row = enc.rows.by_id.get(ln.get("code_row_id") or "") or {}
        if enc.rows.rows and not row:
            ln["code_row_id"] = None  # a line the encounter's code lines don't list (a revenue code without HCPCS)
        ln.setdefault("change", None)
        ln.setdefault("note", None)
        ln.setdefault("finding_id", None)
        ln["finding_ids"] = _ids(row.get("finding_ids") or row.get("finding_id"))
        ln["change_kind"] = row.get("change_kind")
        ln["claim_ref"] = row.get("claim_ref")
        if not ln.get("label"):
            ln["label"] = row.get("label") or (None if ln.get("code") else
                                               REVENUE_WORDS.get(str(ln.get("revenue_code") or "")))
    return lines


def epic_claim(enc: Encounter, c: dict) -> dict:
    """One of Epic's claims for the encounter, with its lines."""
    kind = c.get("kind") or "837P"
    charges = enc.claim_charges(c) if kind == "837P" else []
    lines = _line_issues(enc, _hospital_lines(enc) if kind == "837I" else pro_lines(enc, charges))
    dos = sorted(str(ln.get("dos")) for ln in lines if ln["kind"] == "service" and ln.get("dos"))
    home = max(charges, key=lambda ch: float(ch.get("billed_amount") or 0)).get("csn") if charges else enc.csn
    sent = _sent(c)
    pcn, _ = context.payer_claim_number(enc.ctx, c)
    if not pcn and sent:
        pcn, _ = context.remit_claim_number(enc.ctx, c)
    if not pcn and sent:
        pcn = (exported_remits().get(c["claim_id"]) or {}).get("icn")
    rem = enc.ctx.remits.get(c["claim_id"]) or {}
    hist = _epic_history(enc, c, rem)
    svc = [ln for ln in lines if ln["kind"] == "service"]
    out = {"claim_id": c["claim_id"], "version": 1, "kind": kind, "form": FORMS[kind], "csn": str(home or enc.csn),
           "har": enc.har, "pat_id": enc.pat_id, "payer_id": c.get("payer_id") or enc.ctx.payer_id,
           "status": (c.get("status") or "").lower() or None, "sent": sent,
           "frequency": str(c.get("frequency") or "1"), "original_claim_id": c.get("original_claim_id"),
           "payer_claim_number": pcn, "original_payer_claim_number": None, "created_here": False,
           "submitted_ts": c.get("submitted_ts"), "mode": None, "base_claim_id": None,
           "statement_from": dos[0] if kind == "837P" and dos else
           str(enc.ctx.admit.date() if enc.ctx.admit else enc.service_date),
           "statement_to": dos[-1] if kind == "837P" and dos else
           str(enc.ctx.discharge.date() if enc.ctx.discharge else enc.service_date),
           "billed": round(sum(ln["charge"] for ln in svc), 2) if svc else
           float(c.get("billed") or (enc.ctx.account or {}).get("total_charges") or 0),
           "lines": lines, "changes": [], "history": hist,
           "paid": next((h.get("paid") for h in hist if h["event"] == "835"), None),
           "parties": _parties(enc, kind, charges[0].get("prov_id") if charges else None, lines)}
    out.update(_header(enc, out))
    return out


CARC = {"1": "deductible", "2": "coinsurance", "3": "copay", "16": "missing information", "45": "contractual adjustment",
        "97": "included in another service"}


_EXPORT: dict[str, dict] = {}


def _export(name: str, cols: str, key: str) -> dict[str, dict]:
    """A table the Patient 360 export writes (data/export/p360/<name>.parquet), by key, cached until the file changes.
    Empty when there's no export."""
    import duckdb

    from ccc import paths

    f = paths.DATA / "export" / "p360" / f"{name}.parquet"
    try:
        stamp = f.stat().st_mtime
    except OSError:
        return {}
    hit = _EXPORT.get(name)
    if not hit or hit["stamp"] != stamp:
        try:
            with duckdb.connect() as c:
                cur = c.execute(f"SELECT {cols} FROM read_parquet(?)", [str(f)])
                names = [d[0].lower() for d in cur.description]
                rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
        except Exception as e:  # noqa: BLE001 - the export is optional here
            log.warning("export table %s unreadable: %s", name, e)
            rows = []
        hit = _EXPORT[name] = {"stamp": stamp, "rows": {str(r[key.lower()]): r for r in rows}}
    return hit["rows"]


def exported_remits() -> dict[str, dict]:
    """The 835s the Patient 360 export shows for Epic's claims (CL_RMT_CLM_INFO), by claim id: the cases' own and the
    simulated ones it builds for claims paid without an 835 in the case."""
    return _export("CL_RMT_CLM_INFO", "CLAIM_PRINT_ID, ICN, PAYMENT_DATE, ALLOWED_AMT, CLAIM_PAID_AMT, CARC_TEXT, NOTE",
                   "CLAIM_PRINT_ID")


def payer_name(payer_id: str | None, con=None) -> str | None:
    """The payer's name as the original claim carries it: Clarity's PAYOR_NAME (CLARITY_EPM in the Patient 360
    export, matched on EXTERNAL_ID), else the payer's name in the coding DB, the column that export writes it from."""
    if not payer_id:
        return None
    epm = _export("CLARITY_EPM", "PAYOR_NAME, EXTERNAL_ID", "EXTERNAL_ID").get(str(payer_id)) or {}
    if epm.get("payor_name"):
        return epm["payor_name"]
    if con is not None:
        plain.load_payers(con)
    return plain.PAYERS.get(payer_id) or payer_id


def _home(enc: Encounter) -> dict:
    """The patient's address as Patient 360 shows it (the export's PATIENT), else a made-up street in the patient's
    ZIP code (the claim is simulated)."""
    p = _export("PATIENT", "PAT_ID, ADD_LINE_1, CITY, STATE, ZIP", "PAT_ID").get(str(enc.pat_id)) or {}
    hosp = enc.ctx.hospital or {}
    zip_ = p.get("zip") or (enc.ctx.patient or {}).get("zip") or hosp.get("zip") or "28204"
    return {"street": p.get("add_line_1") or f"{100 + int(claim_docs._digits('home|' + str(enc.pat_id), 3))} Main Street",
            "city": p.get("city") or hosp.get("city") or "Charlotte", "state": p.get("state") or hosp.get("state") or "NC",
            "zip": str(zip_)}


def _epic_history(enc: Encounter, c: dict, rem: dict) -> list[dict]:
    """What Epic's record shows of the claim: when it went out and what the 835 paid (the case's 835, else the one the
    Patient 360 export shows)."""
    payer = payer_name(c.get("payer_id") or enc.ctx.payer_id, enc.con) or "The payer"
    out = []
    sent = c.get("submitted_ts")
    if sent:
        out.append(_event(f"Sent to {payer}", "submitted", clock.ts(sent)))
    x = exported_remits().get(c["claim_id"]) if sent and not (rem and rem.get("ts")) else None
    if rem and rem.get("ts"):
        adj = [f"{CARC.get(str(a.get('code')), 'CARC ' + str(a.get('code')))} ${float(a.get('amount') or 0):,.2f}"
               for a in rem.get("carc") or [] if a.get("amount")]
        out.append(_event(f"{payer} paid ${float(rem.get('paid') or 0):,.2f}" + (f" ({'; '.join(adj)})" if adj else ""),
                          "835", clock.ts(rem["ts"]), paid=rem.get("paid")))
    elif x and x.get("payment_date") and x.get("claim_paid_amt") is not None:
        out.append(_event(f"{payer} paid ${float(x['claim_paid_amt']):,.2f}" +
                          (f" ({x['carc_text']})" if x.get("carc_text") else ""), "835", clock.ts(x["payment_date"]),
                          paid=float(x["claim_paid_amt"]), payer_claim_number=x.get("icn"), note=x.get("note")))
    elif not sent:
        out.append(_event(STATUS_WORDS.get((c.get("status") or "").lower(), "Not sent yet"), "status",
                          clock.ts(c.get("created_ts") or enc.ctx.discharge or enc.service_date)))
    return out


def _header(enc: Encounter, claim: dict) -> dict:
    """The claim-level fields: place of service (837P, the lines' own when they agree, else the first line's), or the
    type of bill and the admission (837I). A newborn's admission is type 4 with point of origin 5, born inside this
    hospital (NUBC UB-04 form locators 14 and 15)."""
    kind, freq = claim["kind"], claim.get("frequency") or "1"
    if kind == "837P":
        pos = [ln.get("place_of_service") for ln in claim.get("lines") or [] if ln["kind"] == "service"
               and ln.get("change") != "removed" and ln.get("place_of_service")]
        return {"place_of_service": pos[0] if pos else _place_of_service(enc.ctx.setting)}
    admit = enc.ctx.admit
    newborn = enc.ctx.setting == "newborn"
    return {"type_of_bill": _type_of_bill(enc, freq),
            "admission": {"date": str(admit.date()) if admit else None, "hour": f"{admit:%H%M}" if admit else None,
                          "type": "4" if newborn else "3" if enc.ctx.setting == "outpatient_surgery" else "1",
                          "source": "5" if newborn else "1", "status": "01"}}


# --- claims made here ----------------------------------------------------------------------------------------------------
def _work(con, where: str = "", params: list | None = None) -> list[dict]:
    if "claim_work" not in db.tables(con):
        return []
    rows = db.rows(f"SELECT * FROM claim_work {where} ORDER BY created_ts, claim_id, version", params or [], con=con)
    for r in rows:
        for k in ("claim", "applied", "added", "actions", "history"):
            r[k] = _j(r.get(k))
    return rows


def _here(w: dict) -> dict:
    c = dict(w.get("claim") or {})
    c.update(claim_id=w["claim_id"], version=w["version"], status=w["status"], created_here=True, mode=w.get("mode"),
             history=w.get("history") or [], submitted_ts=w.get("submitted_ts"), base_claim_id=w.get("base_claim_id"),
             applied=w.get("applied") or [], added=w.get("added") or [],
             actions=[x["action_id"] for x in w.get("actions") or []])
    if c.get("status") in ("accepted", "paid") and c.get("assigned_payer_claim_number"):
        c["payer_claim_number"] = c["assigned_payer_claim_number"]
    parties = c.get("parties") or {}
    if parties.get("payer") and payer_name(c.get("payer_id")):
        c["parties"] = {**parties, "payer": {**parties["payer"], "name": payer_name(c.get("payer_id"))}}
    return c


def claims_of(enc: Encounter, con) -> tuple[list[dict], dict[str, dict]]:
    """(every claim of the encounter at its latest version, Epic's claims by id). A claim made here as a new version of
    Epic's takes its place in the list, with the earlier versions listed."""
    epic = {c["claim_id"]: epic_claim(enc, c) for kind in ("837I", "837P") for c in enc.epic_claims(kind)}
    out = dict(epic)
    versions: dict[str, list[dict]] = {}
    ids = list(epic) or [""]
    for w in _work(con, "WHERE status <> 'discarded' AND (csn = ? OR claim_id IN (SELECT unnest(?)) OR base_claim_id IN "
                        "(SELECT unnest(?)))", [enc.csn, ids, ids]):
        versions.setdefault(w["claim_id"], []).append(_here(w))
    for cid, vs in versions.items():
        vs.sort(key=lambda c: c["version"])
        earlier = ([epic[cid]] if cid in epic else []) + vs[:-1]
        vs[-1]["version_history"] = [{"version": e["version"], "status": e.get("status"),
                                      "created_here": e.get("created_here", False)} for e in earlier]
        out[cid] = vs[-1]
    for c in out.values():
        if c.get("created_here") and c.get("original_claim_id") in out:
            out[c["original_claim_id"]]["replaced_by"] = c["claim_id"]
    return list(out.values()), epic


# --- what can go on the claim ------------------------------------------------------------------------------------------
def _record_of(f: dict) -> str | None:
    rec = f.get("record") or ""
    return "hospital" if rec in HOSPITAL_RECORDS else "professional" if rec in PRO_RECORDS else None


def _links(con) -> dict[str, dict]:
    if "claim_link" not in db.tables(con):
        return {}
    return {r["finding_id"]: r for r in db.rows("SELECT * FROM claim_link WHERE claim_status <> 'discarded'", con=con)}


def _claim_actions(con, finding_ids: list[str]) -> dict[str, list[dict]]:
    """finding_id -> the claim-correction actions on it."""
    out: dict[str, list[dict]] = {}
    if not finding_ids or "action" not in db.tables(con):
        return out
    rows = db.rows("SELECT action_id, kind, state, finding_ids FROM action WHERE kind IN (SELECT unnest(?)) AND "
                   "action_id IN (SELECT action_id FROM (SELECT action_id, unnest(json_extract_string(finding_ids, "
                   "'$[*]')) AS fid FROM action) WHERE fid IN (SELECT unnest(?)))",
                   [list(CLAIM_ACTION_KINDS), finding_ids], con=con)
    for r in rows:
        r = store._parse(r)
        for fid in r.get("finding_ids") or []:
            out.setdefault(fid, []).append(r)
    return out


def _query_doctor(enc: Encounter) -> str:
    for q in enc.ctx.queries:
        if (q.get("status") or "") not in ("answered", "closed", "withdrawn"):
            return enc.ctx.doctor(q.get("to_prov_id") or q.get("prov_id"))
    return enc.ctx.doctor((enc.ctx.enc or {}).get("attending_id"))


def _why_not(enc: Encounter, f: dict | None, fid: str, record: str, links: dict, acts: dict,
             accepted_here: set[str]) -> str | None:
    """Why a finding can't go on this claim, in plain words (None when it can)."""
    if not f:
        return "No such finding."
    if str(f.get("csn")) != enc.csn:
        return f"It belongs to another encounter ({f.get('csn')}), not this one."
    if record == "hospital" and enc.har and f.get("hsp_account_id") and str(f["hsp_account_id"]) != str(enc.har):
        return f"It belongs to another account ({f['hsp_account_id']}), not this one."
    t = f.get("type") or ""
    row = enc.rows.for_finding(fid) or {}
    if t in WAITING:
        return row.get("can_add_reason") or f"Waits for {_query_doctor(enc)}'s answer to the query."
    if t == "level_review":
        return "A coder reviews the level first; nothing on the claim changes until then."
    if t == "status":
        return "A physician advisor decides the patient status first."
    rec = _record_of(f)
    if rec is None:
        return "A record fix, not a claim change: nothing on a claim changes."
    if rec != record:
        return f"It changes the {rec} claim, not the {record} one."
    if (f.get("status") or "open") not in ("open", "in_progress") and fid not in accepted_here:
        return "It is already resolved."
    link = links.get(fid)
    if link and fid not in accepted_here:
        return f"Already accepted on draft claim {link['claim_id']}."
    for a in acts.get(fid) or []:
        if a["state"] in ("submitted", "acknowledged", "rejected", "retrying"):
            return f"This correction is already on its way to the payer ({a['state']})."
        if a["state"] == "done" and fid not in accepted_here:
            return "It is already corrected."
    if t in ("documented_not_coded", "hcc_gap"):
        if row.get("supported") is False:
            return row.get("can_add_reason") or "The record doesn't support it."
        if not drafters._signed_statement(f, enc.ctx):
            return "The note it rests on isn't signed yet."
    return None


def _unsigned(enc: Encounter) -> str | None:
    """The provider's note for the encounter, when it isn't signed yet (its charges wait for it)."""
    for n in enc.ev.get("notes") or []:
        if n.get("pending_signature"):
            return f"{enc.ctx.doctor(n.get('author_id'))}'s note for this visit isn't signed yet."
    return None


def _resolve_add(enc: Encounter, row_id: str, record: str) -> tuple[dict | None, str | None]:
    """A code line to add: ({kind: finding | charge | dx, row}, None), or (None, why it can't go on)."""
    row = enc.rows.by_id.get(row_id)
    if row is None:
        p = parse_row_id(row_id)
        if not p:
            return None, "Not a code line."
        if p["csn"] != enc.csn:
            return None, f"It belongs to another encounter ({p['csn']}), not this one."
        if enc.rows.rows:
            return None, "No such code line on this encounter."
        row = {"code_row_id": row_id, "record": p["record"], "code": p["code"], "csn": p["csn"]}
        cid = next((c for c, ch in enc.ctx.charges.items() if _raw(ch.get("code")) == p["code"] and
                    (not p["tail"] or p["tail"] == c)), None)
        f = next((x for x in F.load_open(enc.con, [enc.csn]).get(enc.csn, []) if _raw(x.get("code_to")) == p["code"]),
                 None)
        if cid and p["record"] == "professional" and not f:
            row["source_ref"] = f"pro_charge:{cid}"
        elif f:
            row["source_ref"] = f"finding:{f['finding_id']}"
    if str(row.get("csn") or enc.csn) != enc.csn:
        return None, f"It belongs to another encounter ({row.get('csn')}), not this one."
    if row.get("record") and row["record"] != record:
        return None, f"It is a {row['record']} line, not a {record} one."
    if row.get("can_add") is not False and enc.rows.changes_of(row):
        # An issue line: adding it accepts the changes its findings make.
        return {"kind": "findings", "finding_ids": enc.rows.changes_of(row), "row": row}, None
    if row.get("on_claim"):
        where = f" ({row['claim_ref']})" if row.get("claim_ref") else ""
        return None, f"Already on claim {row.get('claim_id')}{where}."
    if row.get("can_add") is False:
        return None, row.get("can_add_reason") or ("The record doesn't support it." if row.get("supported") is False
                                                   else "It can't go on a claim yet.")
    src = str(row.get("source_ref") or "")
    if src.startswith("finding:"):
        return {"kind": "finding", "finding_id": src.split(":", 1)[1], "row": row}, None
    if src.startswith("pro_charge:"):
        cid = src.split(":", 1)[1].split("#")[0]
        if cid not in enc.ctx.charges:
            return None, "Its charge isn't on this encounter."
        why = _unsigned(enc) if (enc.ctx.charges[cid].get("status") or "") in ("pended", "pending") else None
        if why:
            return None, why
        return {"kind": "charge", "charge_id": cid, "row": row}, None
    if row.get("supported") is False:
        return None, "The record doesn't support it."
    if record == "hospital" and row.get("kind", "dx") == "dx":
        return {"kind": "dx", "code": _raw(row.get("code")), "poa": row.get("poa_supported") or row.get("poa"),
                "row": row}, None
    return None, "It can't go on a claim by itself."


# --- the lines after ----------------------------------------------------------------------------------------------------
def _dx_list(lines: list[dict]) -> list[dict]:
    return [{"code": ln["code_raw"], "poa": ln.get("poa"), "line": ln["seq"]} for ln in lines
            if ln["kind"] == "dx" and ln.get("change") != "removed"]


def _charge_of(f: dict) -> str | None:
    cid = f.get("charge_id")
    for e in f.get("evidence") or []:
        r = str(e.get("ref") or "")
        if not cid and r.startswith("pro_charge:"):
            cid = r.split(":", 1)[1]
    return cid


def _service_for(f: dict, svc: list[dict]) -> dict | None:
    live = [ln for ln in svc if ln.get("change") != "removed"]
    cid = _charge_of(f)
    hit = next((ln for ln in live if cid and ln.get("charge_id") == cid), None)
    frm = _raw(f.get("code_from"))
    return hit or next((ln for ln in live if frm and _raw(ln.get("code")) == frm), None)


def _edit_note(f: dict) -> str:
    detail = f.get("detail") if isinstance(f.get("detail"), dict) else {}
    msg = f.get("edit_message") or detail.get("edit_message")
    return str(msg).rstrip(".") if msg else "the edit bundles it into another line on the same day"


def _svc_words(ln: dict) -> str:
    mods = "-".join(ln.get("modifiers") or [])
    return f"{ln.get('code')}{'-' + mods if mods else ''}"


def _is_service_change(f: dict, kind: str) -> bool:
    """A finding that changes a service line rather than the diagnoses."""
    t = f.get("type")
    if t in ("level", "modifier"):
        return True
    if t == "edit_failure":
        return True
    if t in ("invalid_for_date", "too_vague") and kind == "837P":
        return not re.fullmatch(r"[A-Z]\d{2}[A-Z0-9]*", _raw(f.get("code_from") or f.get("code_to")))
    return False


def build_after(enc: Encounter, before: list[dict], kind: str, findings: list[dict], items: list[dict]) -> tuple[
        list[dict], list[dict]]:
    """(lines after, changes): the claim's lines with the findings applied and the lines added. A removed line stays in
    the list, marked, so a view can show it struck through."""
    on, csn, record = enc.service_date, enc.csn, KIND_RECORD[kind]
    first = "principal" if kind == "837I" and enc.inpatient else "first-listed"
    svc_f = [f for f in findings if _is_service_change(f, kind)]
    dx_f = [f for f in findings if f not in svc_f]
    extra = [{"finding_id": f"add:{k}", "type": "documented_not_coded", "code_to": it["code"], "poa_to": it.get("poa"),
              "code_row_id": it["row"].get("code_row_id")} for k, it in enumerate(i for i in items if i["kind"] == "dx")]
    dx_after, ch = drafters.apply_dx(_dx_list(before), [*dx_f, *extra], on)
    changes: list[dict] = []
    svc = [dict(ln) for ln in before if ln["kind"] == "service"]
    for f in svc_f:
        t, frm, to = f.get("type"), _raw(f.get("code_from")), _raw(f.get("code_to"))
        target = _service_for(f, svc)
        if target is None:
            continue
        mods = (f.get("change") or {}).get("modifiers") if isinstance(f.get("change"), dict) else None
        if t == "edit_failure" and not to:
            target.update(change="removed", note=_edit_note(f)[:1].upper() + _edit_note(f)[1:], finding_id=f["finding_id"])
            changes.append({"kind": "remove", "finding_id": f["finding_id"], "code_row_id": target.get("code_row_id"),
                            "text": f"Remove line {target['seq']} ({_svc_words(target)}): {_edit_note(f)}"})
        elif to and frm == _raw(target.get("code")):
            target.update(code=to, code_raw=to, label=_label(to, "service", on), change="changed",
                          note=f"Was {frm}", finding_id=f["finding_id"],
                          code_row_id=enc.rows.id_for(record, to, csn, f"finding:{f['finding_id']}"))
            changes.append({"kind": "replace", "finding_id": f["finding_id"], "code_row_id": target["code_row_id"],
                            "text": f"Change line {target['seq']} from {frm} to {to}"})
        elif mods is not None:
            was = list(target.get("modifiers") or [])
            target.update(modifiers=list(mods), change="changed", finding_id=f["finding_id"],
                          note=f"Modifiers were {' '.join(was) or 'none'}")
            changes.append({"kind": "modifier", "finding_id": f["finding_id"], "code_row_id": target.get("code_row_id"),
                            "text": f"Change line {target['seq']}'s modifiers to {' '.join(mods) or 'none'}"})
    for it in [i for i in items if i["kind"] == "charge"]:
        if any(ln.get("charge_id") == it["charge_id"] for ln in svc):
            continue
        charge = enc.ctx.charges[it["charge_id"]]
        new = pro_lines(enc, [charge])[-1]
        new.update(seq=len(svc) + 1, change="added", note="Added from the encounter's charges",
                   code_row_id=it["row"].get("code_row_id") or new["code_row_id"], dx_codes=list(charge.get("dx") or []))
        svc.append(new)
        changes.append({"kind": "add", "finding_id": None, "code_row_id": new["code_row_id"],
                        "text": f"Add line {new['seq']}: {_svc_words(new)} on {new.get('dos')}"})
        for d in charge.get("dx") or []:
            if d not in [x["code"] for x in dx_after]:
                dx_after.append({"code": d, "poa": None})
    # Diagnoses after, each with its code line and what changed.
    before_dx = {ln["code_raw"]: ln for ln in before if ln["kind"] == "dx"}
    replaced = {r["to"]: r for r in ch["replace"]}
    reseq = ch.get("resequence") or {}
    after_codes = [d["code"] for d in dx_after]
    lines: list[dict] = []
    for i, d in enumerate(dx_after, 1):
        code, old = d["code"], before_dx.get(d["code"])
        ln = {"kind": "dx", "seq": i, "code": _display(code, "dx"), "code_raw": code, "label": _label(code, "dx", on),
              "poa": d.get("poa") if kind == "837I" else None, "change": None, "note": None, "finding_id": None}
        if old:
            ln.update(code_row_id=old.get("code_row_id"), source_ref=old.get("source_ref"))
            notes, fid = [], None
            if kind == "837I" and (old.get("poa") or None) != (d.get("poa") or None):
                notes.append(f"POA {old.get('poa') or 'blank'} to {d.get('poa') or 'blank'}")
                fid = next((p["finding_id"] for p in ch["poa_changes"] if p["code"] == code), None)
            if i == 1 and old["seq"] != 1:
                notes.append(f"Now the {first} diagnosis")
                fid = fid or reseq.get("finding_id")
            elif old["seq"] == 1 and i != 1:
                notes.append(f"Was the {first} diagnosis; now diagnosis {i}")
                fid = fid or reseq.get("finding_id")
            if notes:
                ln.update(change="changed", note="; ".join(notes), finding_id=fid)
        else:
            src = replaced.get(code)
            add = next((a for a in ch["add"] if a["code"] == code), None)
            fid = (src or add or {}).get("finding_id")
            via = next((x for x in extra if x["code_to"] == code), None)
            real = fid if fid and not str(fid).startswith("add:") else None
            ln["code_row_id"] = (via or {}).get("code_row_id") or enc.rows.id_for(
                record, code, csn, f"finding:{real}" if real else None)
            ln.update(change="changed" if src else "added", finding_id=real,
                      note=f"Replaces {_display(src['from'], 'dx')}" if src else "Added")
        lines.append(ln)
    for code, old in before_dx.items():
        if code in after_codes:
            continue
        rep = next((r for r in ch["replace"] if r["from"] == code), None)
        rem = next((r for r in ch["remove"] if r["code"] == code), None)
        note = "Removed"
        if rep:
            note = (f"Removed; {_display(rep['to'], 'dx')} takes its place" if rep["to"] in before_dx else
                    f"Replaced by {_display(rep['to'], 'dx')}")
        lines.append({**old, "change": "removed", "finding_id": (rep or rem or {}).get("finding_id"), "note": note})
    changes = _dx_changes(ch, kind, extra, lines, set(before_dx), first) + changes
    lines += [dict(ln) for ln in before if ln["kind"] == "px"]
    order = [ln["code_raw"] for ln in lines if ln["kind"] == "dx" and ln.get("change") != "removed"]
    first = next((ln for ln in svc if ln.get("change") != "removed"), None)
    pointed: dict[int, list[str]] = {}
    for ln in svc:
        if kind == "837P":
            codes = ln.pop("dx_codes", None) or [_raw(c) for c in ln.get("pointer_codes") or []]
            codes = [next((r["to"] for r in ch["replace"] if r["from"] == c), c) for c in codes]
            pointed[id(ln)] = [c for c in dict.fromkeys(codes) if c in order]
    if kind == "837P" and first is not None:
        # A diagnosis no remaining line points to (its line was removed, or it was added) goes on the first line.
        live_codes = {c for ln in svc if ln.get("change") != "removed" for c in pointed[id(ln)]}
        mine = pointed[id(first)]
        mine += [c for c in order if c not in live_codes and c not in mine][:max(0, 4 - len(mine))]
    for ln in svc:
        if kind == "837P":
            codes, was = pointed[id(ln)], list(ln.get("pointer_codes") or [])
            ln["pointers"] = [order.index(c) + 1 for c in codes][:4]
            ln["pointer_codes"] = [_display(c, "dx") for c in codes][:4]
            if was and ln["pointer_codes"] != was and not ln.get("change"):
                ln.update(change="changed", note="Diagnosis pointers now " + ", ".join(
                    f"{chr(64 + n)} ({c})" for n, c in zip(ln["pointers"], ln["pointer_codes"], strict=True)))
        lines.append(ln)
    return lines, changes


def _dx_changes(ch: dict, kind: str, extra: list[dict], lines: list[dict], before: set[str],
                first: str = "principal") -> list[dict]:
    seq = {ln["code_raw"]: ln["seq"] for ln in lines if ln["kind"] == "dx" and ln.get("change") != "removed"}
    rid = {ln["code_raw"]: ln.get("code_row_id") for ln in lines if ln["kind"] == "dx"}

    def real(fid):
        return None if str(fid or "").startswith("add:") else fid
    out = []
    for r in ch["replace"]:
        fid = real(r.get("finding_id"))
        if r["to"] in before:
            # The code that takes its place is already on the claim: a removal, and that code moves up.
            out.append({"kind": "remove", "finding_id": fid, "code_row_id": rid.get(r["from"]),
                        "text": f"Remove {_display(r['from'], 'dx')}"})
            if seq.get(r["to"]) == 1 and (ch.get("resequence") or {}).get("principal") != r["to"]:
                out.append({"kind": "resequence", "finding_id": fid, "code_row_id": rid.get(r["to"]),
                            "text": f"Make {_display(r['to'], 'dx')} the {first} diagnosis"})
            continue
        out.append({"kind": "replace", "finding_id": fid, "code_row_id": rid.get(r["to"]),
                    "text": f"Replace {_display(r['from'], 'dx')} with {_display(r['to'], 'dx')}"})
    for r in ch["remove"]:
        out.append({"kind": "remove", "finding_id": real(r.get("finding_id")), "code_row_id": rid.get(r["code"]),
                    "text": f"Remove {_display(r['code'], 'dx')}"})
    if ch.get("resequence"):
        rs = ch["resequence"]
        out.append({"kind": "resequence", "finding_id": real(rs.get("finding_id")), "code_row_id": rid.get(rs["principal"]),
                    "text": f"Make {_display(rs['principal'], 'dx')} the {first} diagnosis"})
    for p in ch["poa_changes"]:
        out.append({"kind": "poa", "finding_id": real(p.get("finding_id")), "code_row_id": rid.get(p["code"]),
                    "text": f"Change the POA on {_display(p['code'], 'dx')} from {p.get('from') or 'blank'} to "
                            f"{p.get('to') or 'blank'}"})
    for a in ch["add"]:
        poa = f", POA {a['poa']}" if kind == "837I" and a.get("poa") else ""
        out.append({"kind": "add", "finding_id": real(a.get("finding_id")), "code_row_id": rid.get(a["code"]),
                    "text": f"Add {_display(a['code'], 'dx')} as diagnosis {seq.get(a['code'], '')}{poa}"})
    return out


def _mark(before: list[dict], after: list[dict]) -> list[dict]:
    """The lines after, marked against the claim as it stands (a draft made here: only what this request changes)."""
    def key(ln: dict) -> tuple:
        return ln["kind"], ln.get("charge_id") or ln.get("source_ref") or ln.get("code_raw")
    was = {key(ln): ln for ln in before}
    out = []
    for ln in after:
        old = was.get(key(ln))
        if ln.get("change") == "removed":
            if old is not None and old.get("change") != "removed":
                out.append(ln)
            continue
        if old is None:
            out.append({**ln, "change": "changed" if ln.get("change") == "changed" else "added"})
        elif any(old.get(k) != ln.get(k) for k in ("code_raw", "poa", "modifiers", "pointers", "seq")):
            out.append({**ln, "change": "changed", "note": ln.get("note") or "Changed"})
        else:
            out.append({**ln, "change": None, "note": None})
    return out


# --- payment -------------------------------------------------------------------------------------------------------------
_PRICES: dict[str, dict] = {}


def price(enc: Encounter, kind: str, lines: list[dict], now: dt.datetime | None = None) -> dict:
    """The claim's expected payment from the engines the findings use (cached per set of lines)."""
    live = [ln for ln in lines if ln.get("change") != "removed"]
    key = hashlib.sha1(json.dumps([str(db.current_path()), enc.csn, kind, [
        (ln["kind"], ln.get("code_raw"), ln.get("poa"), ln.get("modifiers"), ln.get("units"), ln.get("dos"),
         ln.get("minutes")) for ln in live]], default=str).encode()).hexdigest()
    if len(_PRICES) > 2000:
        _PRICES.clear()
    if key not in _PRICES:
        _PRICES[key] = _price(enc, kind, live, now or clock.now())
    return _PRICES[key]


def _price(enc: Encounter, kind: str, live: list[dict], now: dt.datetime) -> dict:
    from ccc.drg import pricing
    from ccc.edits import price_pro_lines
    from ccc.reconcile import claims as cl
    from ccc.reconcile import engine as eng

    ev, con = enc.ev, enc.con
    try:
        vctx = cl.VersionContext(enc.service_date, "reproduce", eng.original_pricing_time(ev, now), {}, con=con)
        with refdata.using(con):
            if kind == "837I" and enc.inpatient:
                dx = [{"code": ln["code_raw"], "poa": ln.get("poa") or ""} for ln in live if ln["kind"] == "dx"]
                px = [{"code": ln["code_raw"]} for ln in live if ln["kind"] == "px"]
                g = cl.group(ev, dx, px, vctx)
                p = cl.price(ev, g, vctx) or {}
                if p.get("amount") is None:
                    return {"amount": None, "basis": p.get("error") or "The DRG couldn't be priced."}
                return {"amount": round(float(p["amount"]), 2), "drg": g.get("drg"), "weight": p.get("weight"),
                        "basis": f"MS-DRG {g.get('drg')} ({cl.drg_title(g.get('drg'), vctx)}), weight "
                                 f"{p.get('weight')}"}
            if kind == "837I":
                ls = [{"code": ln["code_raw"], "units": ln.get("units") or 1, "modifiers": ln.get("modifiers") or [],
                       "line": ln.get("seq")} for ln in live if ln["kind"] == "service" and ln.get("code_raw")]
                if not ls:
                    return {"amount": None, "basis": "No HCPCS lines to price."}
                p = pricing.price_outpatient({"hospital_id": ev["encounter"].get("hospital_id"),
                                              "dos": enc.service_date, "lines": ls}, ev["encounter"].get("payer_id"),
                                             {**vctx.pricing_ctx(), "con": con})
                apc = p.get("apc") or next((x.get("paid_apc") for x in p.get("lines") or [] if x.get("paid_apc")), None)
                return {"amount": round(float(p.get("amount") or 0), 2),
                        "basis": "Hospital outpatient APCs" + (f" (APC {apc})" if apc else "")}
            setting = "nonfacility" if enc.ctx.setting == "clinic" else "facility"
            ls = [{"code": ln["code_raw"], "dos": _date(ln.get("dos")) or enc.service_date,
                   "charge_id": ln.get("charge_id"), "modifiers": ln.get("modifiers") or [],
                   "units": ln.get("units") or 1, "anesthesia_minutes": ln.get("minutes")}
                  for ln in live if ln["kind"] == "service"]
            if not ls:
                return {"amount": None, "basis": "No service lines to price."}
            untimed = [x["code"] for x in ls if _is_anesthesia(x["code"]) and not x.get("anesthesia_minutes")]
            if untimed:
                return {"amount": None, "basis": f"Not priced: the anesthesia time for {', '.join(untimed)} isn't on "
                                                 f"its code line."}
            p = price_pro_lines(ls, ev["encounter"].get("payer_id"), enc.service_date, setting, con=con,
                                ctx=vctx.pricing_ctx())
            pct = p.get("pct_of_medicare")
            return {"amount": round(float(p["allowed"]), 2),
                    "basis": f"Medicare physician fee schedule {enc.service_date.year}" +
                             (f", at {round(pct * 100)}% of Medicare" if pct and pct != 1 else "") +
                             (" (illustrative)" if p.get("illustrative") else "")}
    except Exception as e:  # noqa: BLE001 - a price that can't be computed is reported, never invented
        log.warning("claim pricing failed for %s: %s", enc.csn, e)
        return {"amount": None, "basis": f"Not priced ({type(e).__name__})"}


# --- claim edits ---------------------------------------------------------------------------------------------------------
CH15_WORDS = {"missing_z37": "A delivery claim needs an outcome of delivery code (Z37)",
              "o80_not_alone": "O80 can't be reported with other obstetric codes",
              "maternal_code_on_newborn": "Maternal codes don't go on the newborn's claim"}
DRUG_ADMIN = {f"963{n:02d}" for n in range(60, 80)}


def _edit(name: str, status: str, note: str, rv=None, *rule_ids: str, checked=None, not_checked=None) -> dict:
    """One claim edit: passed, failed, partial (some codes have no edit table loaded), not_checked or not_applicable,
    what it checked and didn't, and the registry version of each rule it applies. passed is true only when every
    code was checked and passed."""
    return {"name": name, "status": status, "ran": status in ("passed", "failed", "partial"),
            "passed": True if status == "passed" else False if status == "failed" else None, "note": note,
            "checked": list(dict.fromkeys(checked or [])), "not_checked": list(dict.fromkeys(not_checked or [])),
            "rule_id": rule_ids[0] if rule_ids else None, "rules": rv.many(*rule_ids) if rv and rule_ids else []}


def _status(checked: list, unchecked: list, failures: list[str]) -> str:
    if failures:
        return "failed"
    if not checked:
        return "not_checked"
    return "partial" if unchecked else "passed"


def _unchecked_note(unchecked: list[str], why: str) -> str:
    return f" Not checked ({why}): {', '.join(dict.fromkeys(unchecked))}." if unchecked else ""


def _organ_dysfunction(on: dt.date) -> list[str]:
    """The acute organ dysfunction codes the ICD-10-CM Tabular names under R65.2 ("use additional code to identify
    specific acute organ dysfunction"), as code prefixes."""
    try:
        return [t for n in refdata.notes("R6520", on, kinds=["use_additional"]) for t in n.get("target_codes") or []]
    except Exception:  # noqa: BLE001
        return []


def _rule_ids(f: dict) -> list[str]:
    return [r["rule_id"] for r in f.get("rule_versions") or [] if isinstance(r, dict) and r.get("rule_id")]


def _principal_issues(enc: Encounter, record: str, dx: list[dict], first: str, applied: set[str]) -> tuple[
        list[str], list[str], list[str]]:
    """(problems, rule ids, finding ids): the principal or first-listed diagnosis an open finding says is wrong, and
    severe sepsis without its organ dysfunction or sequenced first (GL-CH1-SEVERE-SEPSIS)."""
    problems, ids, fids = [], [], []
    codes = [ln["code_raw"] for ln in dx]
    principal = codes[0] if codes else None
    for f in F.load_open(enc.con, [enc.csn]).get(enc.csn, []):
        if f["finding_id"] in applied or _record_of(f) != record:
            continue
        change = f.get("change") if isinstance(f.get("change"), dict) else {}
        right = _raw(f.get("code_to")) if f.get("type") == "sequencing" else _raw(change.get("first_listed") or "")
        wrong = _raw(f.get("code_from"))
        if right and principal and principal != right and (principal == wrong or right in codes):
            problems.append(f"{_display(principal, 'dx')} is the {first} diagnosis, but the record puts "
                            f"{_display(right, 'dx')} first")
            ids += _rule_ids(f)
            fids.append(f["finding_id"])
    sepsis = [c for c in codes if c.startswith("R652")]
    if sepsis:
        ids.append("GL-CH1-SEVERE-SEPSIS")
        never = (edits_rule("GL-CH1-SEVERE-SEPSIS", enc) or {}).get("never_principal") or ["R6520", "R6521"]
        if principal in never:
            problems.append(f"{_display(principal, 'dx')} can't be the {first} diagnosis: the systemic infection "
                            f"comes first")
        organs = _organ_dysfunction(enc.service_date)
        if organs and not any(c.startswith(tuple(organs)) for c in codes):
            problems.append(f"{_display(sepsis[0], 'dx')} is on the claim without a code for its acute organ "
                            f"dysfunction (the Tabular's list under R65.2: "
                            f"{', '.join(_display(o, 'dx') + ('-' if len(o) < 5 else '') for o in organs)})")
        left = sorted({c for f in F.load_open(enc.con, [enc.csn]).get(enc.csn, [])
                       if f["finding_id"] not in applied and _record_of(f) == record
                       for c in _brings(f) if organs and c.startswith(tuple(organs)) and c not in codes})
        if left:
            problems.append(f"{', '.join(_display(c, 'dx') for c in left)}, documented with the severe sepsis, "
                            f"{'isn' if len(left) == 1 else 'aren'}'t on the claim")
    return problems, ids, fids


def edits_rule(rule_id: str, enc: Encounter) -> dict | None:
    """A registry rule's body in force on the date of service."""
    from ccc import rules
    try:
        r = next((x for x in rules.rules_for("all", enc.service_date, mode="reprice", con=enc.con)
                  if x.get("rule_id") == rule_id), None) or {}
    except Exception:  # noqa: BLE001
        return None
    body = _j(r.get("body"))
    return body if isinstance(body, dict) else None


def run_edits(enc: Encounter, kind: str, lines: list[dict], claim: dict | None = None,
              applied: set[str] | None = None) -> list[dict]:
    """The claim edits this app has, on the lines after, each saying what it checked and what it couldn't:
    procedure pairs (the NCCI rules loaded: knee arthroscopy, the endoscopy families, E/M beside drug administration),
    units per day, each code valid on its date, POA on an inpatient claim, sequencing (CMS's code editor on inpatient
    claims, the obstetric record rules, severe sepsis, and any principal an open finding says is wrong), itemized
    charges on a facility claim and the original claim's reference on a replacement."""
    from ccc import edits
    from ccc.edits import pfs
    from ccc.reconcile import claims as cl
    from ccc.reconcile import engine as eng
    from ccc.reconcile.util import RuleVersions

    applied = applied or set()
    rv = RuleVersions(enc.service_date, "reprice", None, enc.con)
    live = [ln for ln in lines if ln.get("change") != "removed"]
    svc = [ln for ln in live if ln["kind"] == "service" and ln.get("code_raw")]
    dx = [ln for ln in live if ln["kind"] == "dx"]
    record = KIND_RECORD[kind]
    first = "principal" if kind == "837I" and enc.inpatient else "first-listed"
    out: list[dict] = []
    charges = [{"charge_id": ln.get("charge_id") or f"line{ln.get('seq')}", "code": ln["code_raw"],
                "modifiers": ln.get("modifiers") or [], "dos": _date(ln.get("dos")) or enc.service_date,
                "prov_id": ln.get("prov_id"), "units": ln.get("units") or 1} for ln in svc]
    with refdata.using(enc.con):
        # Procedure pairs: only the pairs these rules name are checked; other codes have no edit table loaded here.
        knee = edits.BY_RULE["NCCI-CH4-E6"]["body"]
        em_codes = set(edits.BY_RULE["NCCI-CH11-B8"]["body"].get("em") or [])
        covered, unchecked, fails, ids = [], [], [], []
        for ch in charges:
            code = ch["code"]
            info = pfs.medicare_amount(code, ch["dos"], con=enc.con) if code[:1].isdigit() else None
            if code in knee["column1"] or code in knee["column2"]:
                covered.append(code)
                ids.append("NCCI-CH4-E6")
            elif code in em_codes or code in DRUG_ADMIN:
                covered.append(code)
                ids.append("NCCI-CH11-B8")
            elif (info or {}).get("endo_base"):
                covered.append(code)
                ids.append("NCCI-CH6-ENDOSCOPY")
            else:
                unchecked.append(code)
        for p in edits.ncci(charges) if charges else []:
            fails.append(f"{p['code']} is included in {p['against']} on the same day")
            ids.append(p["rule_id"])
        by_day: dict[Any, list[dict]] = {}
        for ch in charges:
            by_day.setdefault(ch["dos"], []).append(ch)
        for day_lines in by_day.values():
            em = [ch for ch in day_lines if ch["code"] in em_codes]
            if em and any(ch["code"] in DRUG_ADMIN for ch in day_lines):
                fails += [f"{ch['code']} needs modifier 25 beside the drug administration lines" for ch in em
                          if "25" not in [str(m) for m in ch["modifiers"]]]
        st = _status(covered, unchecked, fails)
        note = ("; ".join(fails) + "." if fails else
                f"Checked {', '.join(dict.fromkeys(covered))} against the loaded pair rules: no edit fires." if covered
                else "No pair rule loaded here covers these codes.") + \
            _unchecked_note(unchecked, "no procedure-to-procedure table is loaded for them")
        out.append(_edit("NCCI procedure-to-procedure", st if charges else "not_applicable",
                         note if charges else "No service lines to check.", rv, *dict.fromkeys(ids or ["NCCI-CH4-E6"]),
                         checked=covered, not_checked=unchecked))
        # Units per day: the once-per-date services the rule lists.
        once = set(edits.BY_RULE["NCCI-UNITS-PER-DAY"]["body"]["once_per_date"])
        covered = [ch["code"] for ch in charges if ch["code"] in once]
        unchecked = [ch["code"] for ch in charges if ch["code"] not in once]
        fails = [f"{x['code']} is billed {x['units']} units on one day" for x in edits.units(charges)] if charges else []
        st = _status(covered, unchecked, fails)
        note = ("; ".join(fails) + "." if fails else
                f"{', '.join(dict.fromkeys(covered))} {'is' if len(set(covered)) == 1 else 'are'} once a day and "
                f"billed once." if covered else "None of these codes is on the once-a-day list.") + \
            _unchecked_note(unchecked, "no unit limits are loaded for them")
        out.append(_edit("MUE (units per day)", st if charges else "not_applicable",
                         note if charges else "No service lines to check.", rv, "NCCI-UNITS-PER-DAY",
                         checked=covered, not_checked=unchecked))
        # Each code valid on its date: ICD-10-CM, ICD-10-PCS and HCPCS Level II are loaded whole; CPT is a curated
        # list (AMA licence), so a CPT code outside it is checked against CMS's fee schedules for the year.
        covered, unchecked, fails = [], [], []
        for ln in live:
            code = ln.get("code_raw")
            if not code:
                continue
            on = _date(ln.get("dos")) or enc.service_date
            fam = _family(code, ln["kind"])
            try:
                chk = refdata.check(fam, code, on)
            except Exception:  # noqa: BLE001
                unchecked.append(ln.get("code"))
                continue
            if chk.get("valid"):
                covered.append(ln.get("code"))
            elif ln["kind"] == "service" and _on_fee_schedule(code, on, enc.con):
                covered.append(ln.get("code"))
            elif fam == "cpt" and " isn't in " in str(chk.get("reason")):
                unchecked.append(ln.get("code"))
            else:
                covered.append(ln.get("code"))
                fails.append(f"{ln.get('code')}: {chk.get('reason')}")
        st = _status(covered, unchecked, fails)
        out.append(_edit("Code valid on the date of service", st,
                         ("; ".join(fails) if fails else "Every code checked is valid on its date.") +
                         _unchecked_note(unchecked, "outside the curated CPT list and CMS's fee schedules loaded here"),
                         rv, "CODESET-VALID-DATE", checked=covered, not_checked=unchecked))
        inpatient = kind == "837I" and enc.inpatient
        if inpatient:
            missing = []
            for ln in dx:
                if (ln.get("poa") or "") in ("Y", "N", "U", "W", "1"):
                    continue
                r = refdata.lookup("icd10cm", ln["code_raw"], enc.service_date) or {}
                if not (r.get("extra") or {}).get("poa_exempt"):
                    missing.append(ln["code"])
            out.append(_edit("POA", "failed" if missing else "passed",
                             f"No POA indicator on {', '.join(missing)}." if missing else
                             "Every diagnosis has a POA indicator or is on the exempt list.", rv, "GL-POA",
                             checked=[ln["code"] for ln in dx]))
        else:
            out.append(_edit("POA", "not_applicable", "POA indicators go on inpatient claims only.", rv,
                             "OUTPATIENT-NO-POA"))
        # Sequencing.
        notes, ids, editor = [], [], False
        if inpatient and dx:
            vctx = cl.VersionContext(enc.service_date, "reproduce", eng.original_pricing_time(enc.ev, clock.now()), {},
                                     con=enc.con)
            g = cl.group(enc.ev, [{"code": ln["code_raw"], "poa": ln.get("poa") or ""} for ln in dx],
                         [{"code": ln["code_raw"]} for ln in live if ln["kind"] == "px"], vctx)
            notes += [f"Medicare Code Editor: {e.get('edit') or 'edit'}" + (f" ({e['code']})" if e.get("code") else "")
                      for e in edits.mce(g)]
            editor = True
        if enc.ctx.setting in ("obstetric_inpatient", "newborn") and dx:
            for e in edits.ch15([{"code": ln["code_raw"], "poa": ln.get("poa")} for ln in dx], enc.ev):
                notes.append(CH15_WORDS.get(e.get("problem"), e.get("problem") or "edit")
                             + (f" ({', '.join(e['codes'])})" if e.get("codes") else ""))
            ids += ["GL-CH15-OUTCOME-OF-DELIVERY", "GL-CH15-O80-ALONE", "GL-CH15-MATERNAL-RECORD"]
        problems, more, seq_fids = _principal_issues(enc, record, dx, first, applied)
        notes += problems
        ids += more
        if not dx:
            out.append(_edit("Sequencing", "not_applicable", "No diagnoses to sequence."))
        elif notes:
            out.append({**_edit("Sequencing", "failed", "; ".join(notes) + ".", rv, *dict.fromkeys(ids),
                                checked=[dx[0]["code"]]), "finding_ids": seq_fids})
        elif editor:
            out.append(_edit("Sequencing", "passed", f"The {first} diagnosis and the order pass CMS's code editor and "
                                                     f"the findings' sequencing checks.", rv, *dict.fromkeys(ids),
                             checked=[dx[0]["code"]]))
        else:
            editor_name = "the outpatient code editor (OCE) isn't" if kind == "837I" else \
                "no code editor for professional claims is"
            out.append(_edit("Sequencing", "partial", f"The {first} diagnosis passes the findings' sequencing checks. "
                                                      f"Not checked: {editor_name} loaded here.", rv, *dict.fromkeys(ids),
                             checked=[dx[0]["code"]]))
    if kind == "837I":
        has = [ln for ln in live if ln["kind"] == "service"]
        out.append(_edit("Itemized charges", "passed" if has else "failed",
                         f"{len(has)} charge line{'s' if len(has) != 1 else ''} with revenue codes." if has else
                         "Incomplete: no itemized charges. A facility claim needs its charge lines (revenue codes, "
                         "units and charges) before it can go out."))
    if claim and (claim.get("frequency") or "1") in ("7", "8"):
        ref = claim.get("original_payer_claim_number")
        where = "REF*F8 and FL 64" if kind == "837I" else "REF*F8 and box 22"
        out.append(_edit("Original claim reference", "passed" if ref else "failed",
                         f"The payer's claim number {ref} of {claim.get('original_claim_id')} goes in {where}." if ref
                         else f"The payer's claim number of {claim.get('original_claim_id')} isn't on file, and a "
                              f"replacement needs it ({where}); the 835 or the payer's portal gives it."))
    return out


def _on_fee_schedule(code: str, on: dt.date, con) -> bool:
    """A CPT or HCPCS code CMS prices for the year (the OPPS Addendum B or the physician fee schedule): the CPT code
    set loaded here is a subset (the full set is licensed), so a code missing from it is checked against CMS's lists."""
    from ccc.drg import pricing
    from ccc.edits import pfs

    try:
        v = pricing.pick("pricing_opps", on, None, con)
        if v and pricing.opps_code(code, v["version_id"], con):
            return True
        return bool(pfs.medicare_amount(code, on, con=con))
    except Exception:  # noqa: BLE001
        return False


# --- the request ---------------------------------------------------------------------------------------------------------
def _request(body: dict) -> dict:
    csn = str(body.get("csn") or "").strip()
    if not csn:
        raise ClaimError("csn is required.")
    add = [str(x) for x in body.get("add") or [] if x]
    apply = [str(x) for x in body.get("apply") or [] if x]
    record = str(body.get("record") or "").strip().lower()
    record = {"facility": "hospital", "facility_claim": "hospital", "837i": "hospital", "pro": "professional",
              "pro_claim": "professional", "837p": "professional"}.get(record, record)
    if not record:
        recs = {(parse_row_id(r) or {}).get("record") for r in add} - {None}
        record = recs.pop() if len(recs) == 1 else ""
    if record not in RECORD_KIND:
        raise ClaimError("record is hospital or professional.")
    if not add and not apply:
        raise ClaimError("Name at least one code line to add or one finding to apply.")
    return {"csn": csn, "record": record, "kind": RECORD_KIND[record], "add": add, "apply": apply,
            "pat_id": body.get("pat_id"), "claim_id": body.get("claim_id")}


ADJUDICATED = {"paid", "denied", "partially_paid", "adjudicated", "finalized"}
REVIEW = "needs_second_review"
REVIEW_ROLE = "Coding supervisor"
SEQ_TYPES = {"sequencing"}
REPLACE_TYPES = {"too_vague", "invalid_for_date", "invalid_for_setting", "record_mismatch", "level"}
ADD_TYPES = {"documented_not_coded", "hcc_gap"}


def _adjudicated(c: dict) -> bool:
    """The payer has decided on the claim (an 835): paid or denied. A claim it rejected or still holds hasn't been."""
    return (c.get("status") or "").lower() in ADJUDICATED or c.get("paid") is not None


def _facility_claim(enc: Encounter) -> str | None:
    cs = enc.epic_claims("837I")
    replaced = {c.get("original_claim_id") for c in cs}
    cs = [c for c in cs if c["claim_id"] not in replaced] or cs
    return cs[-1]["claim_id"] if cs else None


def _home_of(enc: Encounter, f: dict, kind: str) -> str | None:
    """Epic's claim that carries the finding's line: the account's facility claim for a hospital finding, the charge's
    professional claim (or the claim whose diagnoses hold the code) for a professional one. None: not on a claim."""
    if kind == "837I":
        return _facility_claim(enc)
    cid = _charge_of(f)
    if cid:
        c = enc.ctx.claim_for_charge(cid)
        return c["claim_id"] if c else None
    code = _raw(f.get("code_from"))
    for c in enc.epic_claims("837P") if code else []:
        charges = enc.claim_charges(c)
        if _is_service_change(f, "837P") and any(_raw(ch.get("code")) == code for ch in charges):
            return c["claim_id"]  # the claim with the service line the finding changes
        if code in {d for ch in charges for d in ch.get("dx") or []}:
            return c["claim_id"]
    return None


def _item_home(enc: Encounter, it: dict, kind: str) -> str | None:
    if it["kind"] == "charge":
        c = enc.ctx.claim_for_charge(it["charge_id"])
        return c["claim_id"] if c else None
    return _facility_claim(enc) if kind == "837I" else None


def _live(claims: list[dict], cid: str | None) -> dict | None:
    """The claim as it stands now: Epic's, or the end of the chain of drafts and replacements made here from it."""
    if cid is None:
        return None
    cur = next((c for c in claims if c["claim_id"] == cid), None)
    seen: set[str] = set()
    while cur is not None and cur["claim_id"] not in seen:
        seen.add(cur["claim_id"])
        nxt = next((c for c in claims if c.get("created_here") and c.get("original_claim_id") == cur["claim_id"]),
                   None)
        if nxt is None:
            break
        cur = nxt
    return cur


def _root(claims: list[dict], c: dict | None) -> str | None:
    """Epic's claim a claim made here descends from."""
    seen: set[str] = set()
    while c is not None and c.get("created_here") and c["claim_id"] not in seen:
        seen.add(c["claim_id"])
        up = c.get("original_claim_id") or c.get("base_claim_id")
        if not up or up == c["claim_id"]:
            break
        c = next((x for x in claims if x["claim_id"] == up), {"claim_id": up})
    return (c or {}).get("claim_id")


def _brings(f: dict) -> set[str]:
    """The codes a finding puts on the claim."""
    t, to = f.get("type") or "", _raw(f.get("code_to"))
    change = f.get("change") if isinstance(f.get("change"), dict) else {}
    out = {to} if to and (t in ADD_TYPES or t in REPLACE_TYPES) else set()
    return out | {_raw(c) for c in change.get("add") or []}


def _takes(f: dict) -> set[str]:
    """The codes a finding takes off the claim."""
    t, frm, to = f.get("type") or "", _raw(f.get("code_from")), _raw(f.get("code_to"))
    change = f.get("change") if isinstance(f.get("change"), dict) else {}
    out = {frm} if frm and t in REPLACE_TYPES | {"coded_unsupported"} and frm != to else set()
    return out | {_raw(c) for c in change.get("remove") or []}


def _short(f: dict) -> str:
    t, frm, to = f.get("type") or "", _display(_raw(f.get("code_from")), "dx"), _display(_raw(f.get("code_to")), "dx")
    if t in SEQ_TYPES:
        return f"make {to} the principal diagnosis"
    if t == "poa":
        return f"change the POA on {frm} to {f.get('poa_to') or 'blank'}"
    if t in ADD_TYPES:
        return f"add {to}"
    if frm and to:
        return f"replace {frm} with {to}"
    return (f.get("summary") or "apply the correction")[:80]


def _dependencies(enc: Encounter, base_codes: list[str], chosen: list[dict], pool: list[dict], why_not) -> tuple[
        list[dict], list[dict], list[dict]]:
    """(findings, pulled in, blocked): the corrections that have to travel with the ones chosen.
    - Making a code principal needs the code on the claim: the finding that puts it there comes too.
    - A code moving out of first place and its POA correction travel together (the same line's two issues).
    - A POA change needs its code on the claim.
    - Severe sepsis (R65.2-) is coded with its acute organ dysfunction (GL-CH1-SEVERE-SEPSIS, guideline I.C.1.d.1.b): the open
      findings that add one come too.
    A dependency that can't come (none open, or it can't go on) blocks the finding that needs it."""
    picked = {f["finding_id"]: f for f in chosen}
    pulled: list[dict] = []
    blocked: list[dict] = []
    pool = [g for g in pool if g["finding_id"] not in picked]
    organs = None
    for _ in range(6):
        codes = (set(base_codes) - {c for f in picked.values() for c in _takes(f)}) | \
            {c for f in picked.values() for c in _brings(f)}
        need: list[tuple] = []  # (finding, candidates, why pulled, why blocked[, registry rule])
        for f in list(picked.values()):
            t, frm, to = f.get("type") or "", _raw(f.get("code_from")), _raw(f.get("code_to"))
            if t in SEQ_TYPES and to and to not in codes:
                cands = [g for g in pool if to in _brings(g)]
                need.append((f, cands[:1], f"{_display(to, 'dx')} has to be on the claim before it can be the "
                                           f"principal diagnosis",
                             f"{_display(to, 'dx')} isn't on the claim and no open finding puts it there, so it can't "
                             f"be made the principal diagnosis"))
            if t in SEQ_TYPES and frm:
                cands = [g for g in pool if (g.get("type") == "poa") and _raw(g.get("code_from")) == frm]
                if cands:
                    need.append((f, cands, f"{_display(frm, 'dx')}'s move out of first place and its POA "
                                           f"correction travel together", ""))
            if t == "poa" and frm:
                cands = [g for g in pool if g.get("type") in SEQ_TYPES and _raw(g.get("code_from")) == frm]
                if cands:
                    need.append((f, cands, f"{_display(frm, 'dx')}'s POA correction and its move out of first place "
                                           f"travel together", ""))
                if frm not in codes:
                    cands = [g for g in pool if frm in _brings(g)]
                    need.append((f, cands[:1], f"{_display(frm, 'dx')} has to be on the claim for its POA to change",
                                 f"{_display(frm, 'dx')} isn't on the claim, so its POA can't change"))
            if any(c.startswith("R652") for c in _brings(f)):
                organs = organs if organs is not None else _organ_dysfunction(enc.service_date)
                if organs:
                    # Every documented acute organ dysfunction comes with it, not only the first.
                    cands = [g for g in pool if any(c.startswith(tuple(organs)) and c not in codes
                                                    for c in _brings(g))]
                    none_yet = not any(c.startswith(tuple(organs)) for c in codes)
                    if cands or none_yet:
                        need.append((f, cands, "each acute organ dysfunction documented with severe sepsis is coded "
                                               "with it (ICD-10-CM guideline I.C.1.d.1.b)",
                                     "Severe sepsis needs its acute organ dysfunction coded with it (ICD-10-CM "
                                     "guideline I.C.1.d.1.b), and no organ dysfunction code is on the claim or in an "
                                     "open finding; the provider would need to document the link" if none_yet else "",
                                     "GL-CH1-SEVERE-SEPSIS"))
        moved = False
        for f, cands, why_pull, why_block, *rule in need:
            if f["finding_id"] not in picked:
                continue
            ok = [g for g in cands if why_not(g) is None]
            if ok:
                for g in ok:
                    if g["finding_id"] in picked:
                        continue
                    picked[g["finding_id"]] = g
                    pool = [x for x in pool if x["finding_id"] != g["finding_id"]]
                    pulled.append({"finding_id": g["finding_id"], "for": f["finding_id"],
                                   "text": f"Also {_short(g)}: {why_pull}.", "rule_id": rule[0] if rule else None})
                    moved = True
            elif why_block:
                lack = "; ".join(f"{_short(g)} can't go on: {why_not(g)}" for g in cands)
                blocked.append({"finding_id": f["finding_id"], "reason": why_block + (f" ({lack})" if lack else "") + ".",
                                "rule_id": rule[0] if rule else None})
                picked.pop(f["finding_id"])
                moved = True
        if not moved:
            break
    return list(picked.values()), pulled, blocked


def _no_effect(f: dict, claim_id: str | None, lines: list[dict], first: str) -> str:
    """Why a finding changes nothing on the claim."""
    t, frm, to = f.get("type") or "", _raw(f.get("code_from")), _raw(f.get("code_to"))
    dx = [ln for ln in lines if ln["kind"] == "dx" and ln.get("change") != "removed"]
    codes = [ln["code_raw"] for ln in dx]
    on = f"claim {claim_id}" if claim_id else "the claim"
    if t in SEQ_TYPES and to:
        return (f"{_display(to, 'dx')} is already the {first} diagnosis on {on}." if codes[:1] == [to] else
                f"{_display(to, 'dx')} isn't on {on}.")
    if t == "poa" and frm:
        ln = next((x for x in dx if x["code_raw"] == frm), None)
        return f"{_display(frm, 'dx')} isn't on {on}." if ln is None else \
            f"{_display(frm, 'dx')} already has POA {ln.get('poa') or 'blank'} on {on}."
    if t in ADD_TYPES and to:
        return f"{_display(to, 'dx')} is already on {on}."
    if frm:
        return f"{_display(frm, 'dx') if re.fullmatch(r'[A-Z][0-9A-Z]+', frm) else frm} isn't on {on}."
    return f"It changes nothing on {on}."


def _paid_rate(enc: Encounter, claims: list[dict], current: dict | None) -> float | None:
    """The share of the allowed amount the payer pays (the rest is the patient's), from what it paid on the claim
    being replaced, else on the encounter's other claims; None when there's nothing paid to go by."""
    for c in ([current] if current else []) + [c for c in claims if c is not current]:
        if not c or c.get("created_here") or c.get("paid") is None or c.get("payer_id") != enc.ctx.payer_id:
            continue
        p = price(enc, c["kind"], c["lines"])
        if p.get("amount"):
            return round(float(c["paid"]) / float(p["amount"]), 4)
    return None


def _new_claim_id(enc: Encounter, kind: str, con) -> str:
    taken = {c["claim_id"] for c in enc.ctx.claims} | {w["claim_id"] for w in _work(con)}
    if "claim" in db.tables(con):
        taken |= {r["claim_id"] for r in db.rows("SELECT claim_id FROM claim", con=con)}
    pre = f"C{str(enc.ctx.case_id).split('-')[0][1:]}" if enc.ctx.case_id else f"N{enc.csn}"
    n = 1
    while f"{pre}-{kind}-{n:02d}" in taken:
        n += 1
    return f"{pre}-{kind}-{n:02d}"


def _replacement_id(orig: str, con) -> str:
    taken = {w["claim_id"] for w in _work(con)}
    n = 1
    while f"{orig}-R{n}" in taken:
        n += 1
    return f"{orig}-R{n}"


MODE_HELP = {
    "update": "The claim hasn't gone to the payer, so it is corrected in place and goes out once, corrected.",
    "replacement": "A replacement claim (frequency 7, with the payer's claim number of the original) corrects a "
                   "claim the payer has adjudicated; the payer reverses the original and processes the replacement. "
                   "It isn't a resubmission: a claim the payer rejected never entered adjudication and is corrected "
                   "and sent again as an original. Nor is it a payment dispute: a correctly coded claim paid wrongly "
                   "goes to the payer as a reconsideration or appeal.",
    "new": "No claim carries these lines yet, so a new original claim (frequency 1) is drafted.",
}


def plan(body: dict, con, now: dt.datetime | None = None) -> dict:
    """The preview, with what save keeps (applied findings and added lines, cumulative over the draft)."""
    now = now or clock.now()
    req = _request(body)
    plain.load(con, [])
    enc = Encounter(req["csn"], con)
    if req.get("pat_id") and enc.pat_id and str(req["pat_id"]) != str(enc.pat_id):
        raise ClaimError(f"Encounter {enc.csn} belongs to {enc.pat_id}, not {req['pat_id']}.", "conflict", 409)
    kind, record = req["kind"], req["record"]
    first = "principal" if kind == "837I" and enc.inpatient else "first-listed"
    claims, epic = claims_of(enc, con)
    blocked: list[dict] = []

    def block(fid: str | None, why: str, row: dict | None = None, f: dict | None = None) -> None:
        if row is None and fid:
            own = _raw((f or {}).get("code_to") or (f or {}).get("code_from"))
            row = next((r for r in enc.rows.rows if fid in _ids(r.get("finding_ids") or r.get("finding_id"))
                        and _raw(r.get("code")) == own), None) or enc.rows.for_finding(fid)
        row = row or {}
        code = row.get("code") or _raw((f or {}).get("code_to") or (f or {}).get("code_from")) or None
        if code and not row.get("code"):
            code = _display(code, "dx" if re.fullmatch(r"[A-Z]\d{2}[A-Z0-9]*", code) else "service")
        blocked.append({"code_row_id": row.get("code_row_id"), "finding_id": fid, "code": code, "reason": why})

    items: list[dict] = []
    for rid in req["add"]:
        it, why = _resolve_add(enc, rid, record)
        if why:
            row = enc.rows.by_id.get(rid) or _other_row(con, rid) or {"code_row_id": rid}
            block(row.get("blocked_by"), why, {**row, "code_row_id": rid,
                                               "code": row.get("code") or (parse_row_id(rid) or {}).get("code")})
        else:
            items.append(it)
    # A code line that stands for a finding (or carries issues) is those findings, applied.
    via: dict[str, dict] = {}
    for it in items:
        for fid in [it["finding_id"]] if it["kind"] == "finding" else it.get("finding_ids") or []:
            via.setdefault(fid, it)
    fids = list(dict.fromkeys(req["apply"] + list(via)))
    items = [it for it in items if it["kind"] not in ("finding", "findings")]
    found = F.load_by_ids(con, fids)
    links, acts = _links(con), _claim_actions(con, fids)

    # The claim: the one named, else the one that carries the selected lines (each finding belongs to one claim).
    homes = {fid: _home_of(enc, found[fid], kind) for fid in fids if fid in found}
    item_homes = [(it, _item_home(enc, it, kind)) for it in items]
    if req.get("claim_id"):
        current = next((c for c in claims if c["claim_id"] == req["claim_id"] and c["kind"] == kind), None)
        if current is None:
            raise ClaimError(f"No {kind} claim {req['claim_id']} on encounter {enc.csn}.", "not_found", 404)
        current = _live(claims, current["claim_id"])
    else:
        votes = [h for h in list(homes.values()) + [h for _, h in item_homes] if h]
        current = _live(claims, max(set(votes), key=votes.count)) if votes else None
        if current is None and items and kind == "837P":
            # A charge of its own goes on an unsent claim of the same provider on this encounter, else a new claim.
            prov = {enc.ctx.charges[it["charge_id"]].get("prov_id") for it in items if it["kind"] == "charge"}
            current = next((c for c in claims if c["kind"] == kind and not _sent(c) and
                            {ln.get("prov_id") for ln in c["lines"]} & prov), None)
    target_root = _root(claims, current) if current else None
    cid = (current or {}).get("claim_id")
    draft = current if current and current.get("created_here") and current.get("status") in ("draft", REVIEW) \
        else None
    rejected = bool(current) and (current.get("status") or "").lower() == "rejected"
    mode = (draft or {}).get("mode") or ("new" if current is None else
                                         "update" if rejected or not _sent(current) else "replacement")
    accepted_here = set((draft or {}).get("applied") or [])
    wait = None
    if mode == "replacement" and not draft and not _adjudicated(current):
        payer = payer_name(current.get("payer_id"), con) or "the payer"
        wait = (f"{cid} is with {payer} and hasn't been adjudicated yet; a replacement can only follow the payer's "
                f"decision on it (its 835).")

    def why_not(f: dict) -> str | None:
        fid = f["finding_id"]
        if fid in accepted_here:
            return f"Already on draft claim {draft['claim_id']}."
        why = _why_not(enc, f, fid, record, links, acts, accepted_here)
        if why:
            return why
        home = _home_of(enc, f, kind)
        if home and target_root and home != target_root:
            where = (enc.rows.for_finding(fid) or {}).get("claim_ref")
            return f"It is on claim {home}{f' ({where})' if where else ''}, not {cid}."
        return None

    findings = []
    for fid in fids:
        f = found.get(fid)
        why = wait or (why_not(f) if f else "No such finding.")
        if why:
            block(fid, why, (via.get(fid) or {}).get("row"), f)
        else:
            findings.append(f)
    for it, home in item_homes:
        if wait or (home and target_root and home != target_root):
            block(None, wait or f"It is on claim {home}, not {cid}.", it["row"])
            items.remove(it)

    # The claim the draft is built on: Epic's claim it updates or replaces, or none for a new claim.
    if draft:
        base = epic.get(draft.get("base_claim_id") or "")
        if base is None and draft.get("base_claim_id"):
            base = next((_here(w) for w in reversed(_work(con, "WHERE claim_id = ? AND status <> 'discarded'",
                                                          [draft["base_claim_id"]]))), None)
        prior = list(F.load_by_ids(con, draft.get("applied") or []).values())
        prior_items = [x for x in (_resolve_add(enc, r, record)[0] for r in draft.get("added") or []) if x]
        known_rows = {x["row"].get("code_row_id") for x in prior_items}
        for it in [it for it in items if it["row"].get("code_row_id") in known_rows]:
            block(None, f"Already on draft claim {draft['claim_id']}.", it["row"])
        items = [it for it in items if it["row"].get("code_row_id") not in known_rows]
        before = [{**ln, "change": None, "note": None, "finding_id": None} for ln in current["lines"]
                  if ln.get("change") != "removed"]
    else:
        base, prior, prior_items = current, [], []
        before = [dict(ln) for ln in (current or {}).get("lines") or []]
    base_lines = [{**ln, "change": None, "note": None, "finding_id": None} for ln in (base or {}).get("lines") or []
                  if ln.get("change") != "removed"]

    # Corrections that have to travel together come in, or block what needs them.
    pool = [g for g in F.load_open(con, [enc.csn]).get(enc.csn, []) if _record_of(g) == record and
            g["finding_id"] not in {f["finding_id"] for f in prior + findings}]
    known_dx = [ln["code_raw"] for ln in before if ln["kind"] == "dx"]
    findings, pulled, dep_blocked = _dependencies(enc, known_dx, findings, pool, why_not)
    for b in dep_blocked:
        block(b["finding_id"], b["reason"], (via.get(b["finding_id"]) or {}).get("row"), found.get(b["finding_id"]))

    # Build the lines after; a finding or line that changes nothing on the claim is blocked, plainly.
    for _ in range(3):
        known = {f["finding_id"] for f in prior}
        findings_all = prior + [f for f in findings if f["finding_id"] not in known]
        items_all = prior_items + [it for it in items if it["row"].get("code_row_id") not in
                                   {x["row"].get("code_row_id") for x in prior_items}]
        after, changes = build_after(enc, base_lines, kind, findings_all, items_all)
        touched = {c.get("finding_id") for c in changes} | {ln.get("finding_id") for ln in after if ln.get("change")}
        touched_rows = {c.get("code_row_id") for c in changes}
        idle = [f for f in findings if f["finding_id"] not in touched]
        idle_items = [it for it in items if it["row"].get("code_row_id") not in touched_rows]
        if not idle and not idle_items:
            break
        for f in idle:
            block(f["finding_id"], _no_effect(f, cid, after, first), (via.get(f["finding_id"]) or {}).get("row"), f)
        for it in idle_items:
            block(None, f"{it['row'].get('code') or 'It'} is already on {f'claim {cid}' if cid else 'the claim'}.",
                  it["row"])
        findings = [f for f in findings if f not in idle]
        items = [it for it in items if it not in idle_items]
    applied = {f["finding_id"] for f in findings_all}
    for ln in after:
        # The issues this claim settles aren't open on its lines any more.
        fl, kinds = ln.get("finding_ids") or [], _ids(ln.get("change_kind"))
        keep = [i for i, f in enumerate(fl) if f not in applied]
        if len(keep) != len(fl):
            ln.update(finding_ids=[fl[i] for i in keep],
                      change_kind=",".join(kinds[i] for i in keep if i < len(kinds)) or None)
    lines_after = _mark(before, after) if draft else after
    fresh = {f["finding_id"] for f in findings} | {it["row"].get("code_row_id") for it in items}
    for c in changes:
        c["new"] = c.get("finding_id") in fresh or c.get("code_row_id") in fresh
    new_changes = [c for c in changes if c["new"]]

    pay_before = price(enc, kind, before, now) if before else {"amount": 0.0, "basis": "No claim yet."}
    pay_after = price(enc, kind, after, now)
    pay_base = price(enc, kind, base_lines, now) if base_lines else {"amount": 0.0}
    effect = [f["dollars_delta"] for f in findings if f.get("dollars_delta") is not None and
              f["finding_id"] not in accepted_here]
    delta = (round(pay_after["amount"] - pay_before["amount"], 2) if pay_after.get("amount") is not None and
             pay_before.get("amount") is not None else None)
    payment = {"before": pay_before.get("amount"), "after": pay_after.get("amount"), "delta": delta,
               "basis_before": pay_before.get("basis"), "basis": pay_after.get("basis"),
               "findings_effect": round(sum(effect), 2) if effect else None}
    payment["agrees"] = (abs(delta - payment["findings_effect"]) < 0.01 if delta is not None and
                         payment["findings_effect"] is not None else None)
    raises = mode in ("update", "replacement") and pay_after.get("amount") is not None and \
        pay_base.get("amount") is not None and pay_after["amount"] > pay_base["amount"] + 0.005
    review = {"required": raises, "role": REVIEW_ROLE,
              "reason": f"The correction raises the expected payment from ${pay_base['amount']:,.2f} to "
                        f"${pay_after['amount']:,.2f}, so a {REVIEW_ROLE.lower()} reviews it before it goes out."
              if raises else None, "approved_by": None, "approved_ts": None}
    if draft:
        claim_id, version, freq = draft["claim_id"], draft["version"], draft.get("frequency") or "1"
        orig, orig_pcn, base_id = draft.get("original_claim_id"), draft.get("original_payer_claim_number"), \
            draft.get("base_claim_id")
    elif mode == "new":
        claim_id, version, freq, orig, orig_pcn, base_id = _new_claim_id(enc, kind, con), 1, "1", None, None, None
    elif mode == "replacement":
        claim_id, version, freq = _replacement_id(current["claim_id"], con), 1, "7"
        orig, orig_pcn, base_id = current["claim_id"], current.get("payer_claim_number"), current["claim_id"]
    else:
        claim_id, freq, base_id = current["claim_id"], current.get("frequency") or "1", current["claim_id"]
        version = max([current.get("version") or 1] + [w["version"] for w in _work(con, "WHERE claim_id = ?",
                                                                                     [claim_id])]) + 1
        orig, orig_pcn = current.get("original_claim_id"), current.get("original_payer_claim_number")
    svc = [ln for ln in after if ln["kind"] == "service" and ln.get("change") != "removed"]
    claim = {"claim_id": claim_id, "version": version, "kind": kind, "form": FORMS[kind], "csn": enc.csn,
             "har": enc.har, "pat_id": enc.pat_id, "payer_id": enc.ctx.payer_id, "status": "draft", "sent": False,
             "frequency": freq, "original_claim_id": orig, "original_payer_claim_number": orig_pcn,
             "created_here": True, "mode": mode, "base_claim_id": base_id,
             "statement_from": (current or {}).get("statement_from") or str(enc.ctx.admit.date() if enc.ctx.admit
                                                                            else enc.service_date),
             "statement_to": (current or {}).get("statement_to") or str(enc.ctx.discharge.date() if enc.ctx.discharge
                                                                        else enc.service_date),
             "billed": round(sum(float(ln.get("charge") or 0) for ln in svc), 2) if svc else
             float((current or {}).get("billed") or 0),
             "lines": lines_after, "changes": changes, "review": review,
             "payment": {"expected": pay_after.get("amount"), "basis": pay_after.get("basis"),
                         "paid_rate": _paid_rate(enc, claims, current)},
             "original": {"claim_id": current["claim_id"], "allowed": pay_before.get("amount"),
                          "paid": current.get("paid")} if mode == "replacement" and current else None,
             "parties": _parties(enc, kind, svc[0].get("prov_id") if svc else None, after)}
    claim.update(_header(enc, claim))
    target = None
    if current is not None:
        target = {k: current.get(k) for k in ("claim_id", "version", "status", "form", "kind", "frequency",
                                              "original_claim_id", "payer_claim_number", "created_here")}
        target["status_label"] = STATUS_WORDS.get(target.get("status") or "", target.get("status"))
    status = (current or {}).get("status") or "sent"
    tob = claim.get("type_of_bill")
    words = {"update": f"Correct claim {cid} (rejected) and send it again" if rejected else
             f"Add to claim {cid} (not sent yet)",
             "replacement": f"Replacement claim ({tob if kind == '837I' else 'frequency 7'}) for {cid} ({status})",
             "new": "Create a claim"}
    if draft:
        words = {m: f"Add to draft {'replacement' if m == 'replacement' else 'claim'} {cid}" for m in words}
    claim["edits"] = run_edits(enc, kind, after, claim, applied)
    ok = bool(new_changes)
    reason = None
    if not ok:
        reason = wait or (f"Nothing in the selection changes {f'claim {cid}' if cid else 'a claim'}." +
                          (" " + " ".join(dict.fromkeys(b["reason"] for b in blocked)) if blocked else ""))
    doc = {**claim, "status_label": "Draft, not sent"}
    return {"mode": mode, "mode_label": words[mode], "mode_help": MODE_HELP[mode], "target": target, "claim": claim,
            "lines_before": before, "lines_after": lines_after, "changes": changes, "pulled_in": pulled,
            "payment": payment, "second_review": {k: review[k] for k in ("required", "role", "reason")},
            "edits": claim["edits"], "blocked": blocked, "ok": ok, "reason": reason, "timing": [],
            "document": {"html": claim_docs.html(doc), "x12": claim_docs.x12(doc, now),
                         "complete": claim_docs.complete(doc)}, "simulated": True,
            "_applied": [f["finding_id"] for f in findings_all], "_new": [f["finding_id"] for f in findings],
            "_added": [it["row"].get("code_row_id") for it in items_all], "_draft": draft}


def preview(body: dict, con=None, now: dt.datetime | None = None) -> dict:
    with db.use(con) as c:
        out = plan(body, c, now)
    return db.jsonable({k: v for k, v in out.items() if not k.startswith("_")})


# --- save, submit, discard ------------------------------------------------------------------------------------------------
def _event(text: str, event: str, ts: dt.datetime, **extra) -> dict:
    return {"ts": ts.isoformat(), "event": event, "text": text, **{k: v for k, v in extra.items() if v is not None}}


def save(body: dict, by: str | None = None, now: dt.datetime | None = None) -> dict:
    """Keep the preview as a draft claim; accept its findings on it and finish their claim-correction actions."""
    from ccc.actions import engine

    by = by or "Coding analyst (Simulated)"
    with engine.session(now) as (con, m, now):
        p = plan(body, con, now)
        if not p["ok"]:
            raise ClaimError(p.get("reason") or "Nothing in the request changes the claim.", "blocked", 409,
                             reasons=[b["reason"] for b in p["blocked"]])
        claim, draft = p["claim"], p["_draft"]
        claim["saved_by"] = by
        status = REVIEW if (claim.get("review") or {}).get("required") else "draft"
        prior = _row(con, draft["claim_id"], draft["version"]) if draft else None
        history = list((prior or {}).get("history") or [])
        new_changes = [c for c in p["changes"] if c.get("new")]
        verb = {"update": f"Version {claim['version']} of claim {claim['claim_id']}",
                "replacement": f"Replacement for {claim['original_claim_id']}", "new": "New claim"}[p["mode"]]
        history.append(_event(f"{'Draft updated' if draft else 'Draft saved'}: {verb}"
                              + (f"; {'; '.join(c['text'] for c in new_changes)}" if new_changes else ""),
                              "saved", now, by=by))
        for x in p.get("pulled_in") or []:
            history.append(_event(x["text"], "pulled_in", now, finding_id=x["finding_id"], rule_id=x.get("rule_id")))
        if status == REVIEW:
            history.append(_event(f"Needs second review: {claim['review']['reason']}", "review", now))
        # The findings this save accepts, and the claim-correction actions it finishes.
        snaps = list((prior or {}).get("actions") or [])
        accepted = []
        links = _links(con)
        # The words the findings list uses for a finding on a draft made here (ccc.reconcile.demo).
        on_draft = f"Accepted, on draft claim {claim['claim_id']}" + (f" v{claim['version']}" if claim["version"] != 1
                                                                       else "")
        for fid in p["_new"]:
            if fid in (draft or {}).get("applied", []):
                continue
            con.execute("DELETE FROM claim_link WHERE finding_id = ? AND claim_id = ?", [fid, claim["claim_id"]])
            db.insert("claim_link", [{"finding_id": fid, "claim_id": claim["claim_id"], "version": claim["version"],
                                      "mode": p["mode"], "claim_status": "draft", "action_id": None, "ts": now}],
                      con=con)
            links[fid] = {"claim_id": claim["claim_id"]}
            accepted.append({"finding_id": fid, "action_id": None, "status_label": on_draft})
        for acts in _claim_actions(con, [a["finding_id"] for a in accepted]).values():
            for a0 in acts:
                a = m.get(a0["action_id"])
                if not a or a["state"] not in ("drafted", "approved"):
                    continue
                others = [f for f in a.get("finding_ids") or [] if _claim_changing(con, f)]
                if any(f not in links for f in others):
                    continue  # its other findings aren't on a claim yet
                snaps.append({"action_id": a["action_id"], "state": a["state"], "approved_by": a.get("approved_by"),
                              "approved_ts": a.get("approved_ts"), "submitted_ts": a.get("submitted_ts"),
                              "updated_ts": a.get("updated_ts"), "veto_until": a.get("veto_until"),
                              "seq_from": m.seq + 1})
                note = {"claim_id": claim["claim_id"], "version": claim["version"], "via": "claim builder"}
                if status == REVIEW and a["state"] == "drafted":
                    # Saving is the first of the two approvals a payment rise takes; the action waits, labelled
                    # Needs second review, until a coding supervisor approves the claim.
                    snaps[-1]["awaiting_review"] = True
                    m.note(a, now, {"approval": 1, "by": by, "label": "Needs second review",
                                    "message": f"Accepted on draft claim {claim['claim_id']}; "
                                               f"{claim['review']['reason']}", **note}, "person")
                else:
                    _finish(m, a, now, by, claim, on_draft)
                for x in accepted:
                    if x["finding_id"] in (a.get("finding_ids") or []):
                        x["action_id"] = a["action_id"]
                con.execute("UPDATE claim_link SET action_id = ? WHERE claim_id = ? AND finding_id IN (SELECT unnest(?))",
                            [a["action_id"], claim["claim_id"], a.get("finding_ids") or []])
        row = {"claim_id": claim["claim_id"], "version": claim["version"], "kind": claim["kind"], "mode": p["mode"],
               "status": status, "csn": claim["csn"], "hsp_account_id": claim.get("har"), "pat_id": claim.get("pat_id"),
               "base_claim_id": claim.get("base_claim_id"), "claim": json.dumps(db.jsonable(claim)),
               "applied": json.dumps(p["_applied"]), "added": json.dumps(p["_added"]),
               "actions": json.dumps(db.jsonable(snaps)), "history": json.dumps(db.jsonable(history)),
               "next_step": None, "next_due_ts": None, "created_ts": (prior or {}).get("created_ts") or now,
               "updated_ts": now, "submitted_ts": None}
        db.upsert("claim_work", [row], key=["claim_id", "version"], con=con)
        m.published.append(("claim", {"claim_id": claim["claim_id"], "version": claim["version"], "status": status,
                                      "csn": claim["csn"], "ts": now.isoformat()}))
        out = {"claim": None, "mode": p["mode"], "accepted": accepted, "blocked": p["blocked"],
               "pulled_in": p.get("pulled_in") or []}
        key = (claim["claim_id"], claim["version"])
    with db.use(None) as con:
        out["claim"] = _find(con, *key)
    return db.jsonable(out)


def _finish(m, a: dict, now: dt.datetime, by: str, claim: dict, on_draft: str, extra: dict | None = None) -> None:
    """A claim-correction action finished by the claim builder: its correction is on the draft claim."""
    note = {"claim_id": claim["claim_id"], "version": claim["version"], "via": "claim builder"}
    if a["state"] == "drafted":
        m.move(a, "approved", now, {"by": by, "message": "Accepted in the claim builder", **note, **(extra or {})},
               "person")
    m.move(a, "submitted", now, {"message": f"Put on draft claim {claim['claim_id']}", **note}, "person")
    m.move(a, "acknowledged", now, {"message": f"On draft claim {claim['claim_id']}, version {claim['version']}",
                                    **note}, "person")
    m.move(a, "done", now, {"message": on_draft, **note}, "person")


def _claim_changing(con, fid: str) -> bool:
    f = F.load_by_ids(con, [fid]).get(fid) or {}
    return _record_of(f) is not None and (f.get("type") or "") not in WAITING | {"level_review", "status"}


def _row(con, claim_id: str, version: int | None = None) -> dict | None:
    ws = _work(con, "WHERE claim_id = ? AND status <> 'discarded'", [claim_id])
    if version is not None:
        ws = [w for w in ws if w["version"] == int(version)]
    return ws[-1] if ws else None


HOLDING = ("approved", "submitted", "acknowledged", "retrying")


def _holds(con, enc: Encounter, claim_ids: set[str]) -> list[dict]:
    """Bill holds on the claim that are placed or being placed (a claim_hold action not yet released)."""
    if "action" not in db.tables(con):
        return []
    out = []
    for r in db.rows("SELECT action_id, state, payload FROM action WHERE kind = 'claim_hold' AND CAST(csn AS VARCHAR) "
                     "= ? AND state IN (SELECT unnest(?))", [enc.csn, list(HOLDING)], con=con):
        pl = _j(r.get("payload")) or {}
        if pl.get("operation") == "release" or (pl.get("claim_id") and pl["claim_id"] not in claim_ids):
            continue
        out.append({**r, "payload": pl})
    return out


WAIT_WORDS = {"cdi_query": "the query is answered", "coding_change": "the coding change is filed",
              "charge_correction": "the charge correction is filed", "replacement_claim": "the replacement claim is in",
              "birth_certificate_correction": "the birth certificate correction is filed"}


def readiness(con, w: dict) -> tuple[list[dict], list[dict]]:
    """(what stops it, the edits run now): what release checks on a claim made here, fresh at the moment it goes: the
    second review, bill holds, open queries, unsigned notes and every claim edit run again. Each blocker is a plain
    sentence (text, no internal ids) with what it refers to beside it (kind, finding_id, action_id, edit)."""
    c = w.get("claim") or {}
    enc = Encounter(w["csn"], con)
    kind = c.get("kind") or w.get("kind")
    record = KIND_RECORD[kind]
    out: list[dict] = []
    review = c.get("review") or {}
    if w["status"] == REVIEW or (review.get("required") and not review.get("approved_by")):
        why = review.get("reason") or "a correction raises the payment."
        out.append({"kind": "second_review",
                    "text": f"Needs second review: {why} A {REVIEW_ROLE.lower()} approves it first."})
    ids = {w["claim_id"], c.get("base_claim_id"), c.get("original_claim_id")} - {None}
    for h in _holds(con, enc, ids):
        waits = [x.get("action_id") for x in (h["payload"].get("release_when") or [])]
        kinds = {r["action_id"]: r["kind"] for r in db.rows(
            "SELECT action_id, kind FROM action WHERE action_id IN (SELECT unnest(?))", [waits or [""]], con=con)}
        words = list(dict.fromkeys(WAIT_WORDS.get(kinds.get(x) or "", "the work it waits for is done") for x in waits))
        out.append({"kind": "bill_hold", "action_id": h["action_id"], "waits_for": waits,
                    "text": f"A bill hold is on claim {h['payload'].get('claim_id') or w['claim_id']}" +
                            (f"; it releases once {' and '.join(words)}." if words else ".")})
    for f in F.load_open(con, [enc.csn]).get(enc.csn, []):
        if (f.get("type") or "") in WAITING and _record_of(f) == record:
            why = (enc.rows.for_finding(f["finding_id"]) or {}).get("can_add_reason") or ""
            out.append({"kind": "query", "finding_id": f["finding_id"],
                        "text": f"{why.rstrip('.')}; the claim goes once it is answered." if why.startswith("Waits for")
                        else f"The query to {_query_doctor(enc)} is open; the claim goes once it is answered."})
    unsigned = _unsigned(enc)
    if unsigned:
        out.append({"kind": "unsigned_note", "text": f"{unsigned.rstrip('.')}; the claim goes once it is signed."})
    edits = run_edits(enc, kind, c.get("lines") or [], c, set(w.get("applied") or []))
    for e in edits:
        if e["status"] == "failed":
            out.append({"kind": "edit", "edit": e["name"], "finding_ids": e.get("finding_ids") or [],
                        "text": e["note"] if e["note"].startswith(claim_docs.INCOMPLETE) else
                        f"{e['name']}: {e['note']}"})
    return out, edits


def submit(claim_id: str, by: str | None = None, now: dt.datetime | None = None) -> dict:
    """Send a draft made here (simulated) after checking it again at release; the 999, 277CA and 835 follow on the
    scheduler."""
    from ccc.actions import engine

    by = by or "Billing specialist (Simulated)"
    with engine.session(now) as (con, m, now):
        w = _row(con, claim_id)
        if not w:
            raise ClaimError(f"No claim {claim_id} made here.", "not_found", 404)
        if w["status"] not in ("draft", REVIEW):
            raise ClaimError(f"Claim {claim_id} is {w['status']}; only a draft can be sent.", "conflict", 409)
        blockers, fresh = readiness(con, w)
        if blockers:
            reasons = [b["text"] for b in blockers]
            raise ClaimError(f"Claim {claim_id} can't go out yet: " + " ".join(reasons), "not_ready", 409,
                             reasons=reasons, blockers=blockers)
        env = engine.env_for(con)
        due = now + dt.timedelta(seconds=_delay(env, "clearinghouse.999", w))
        claim = {**(w.get("claim") or {}), "edits": fresh}
        hist = list(w.get("history") or []) + [_event(f"Checked again at release and sent to the clearinghouse by {by}",
                                                       "submitted", now, by=by)]
        con.execute("UPDATE claim_work SET status = 'submitted', submitted_ts = ?, next_step = '999', next_due_ts = ?, "
                    "history = ?, claim = ?, updated_ts = ? WHERE claim_id = ? AND version = ?",
                    [now, due, json.dumps(db.jsonable(hist)), json.dumps(db.jsonable(claim)), now, w["claim_id"],
                     w["version"]])
        if "claim_link" in db.tables(con):
            con.execute("UPDATE claim_link SET claim_status = 'submitted' WHERE claim_id = ? AND version = ?",
                        [w["claim_id"], w["version"]])
        m.published.append(("claim", {"claim_id": w["claim_id"], "version": w["version"], "status": "submitted",
                                      "csn": w["csn"], "ts": now.isoformat()}))
    with db.use(None) as con:
        return db.jsonable({"claim": _find(con, w["claim_id"], w["version"])})


def approve(claim_id: str, reviewer: str | None = None, role: str | None = None,
            now: dt.datetime | None = None) -> dict:
    """The second review of a correction that raises the expected payment: another person, in the reviewer role,
    approves the draft before it can go out; the claim-correction actions waiting on it are finished."""
    from ccc.actions import engine

    reviewer = (reviewer or f"{REVIEW_ROLE} (Simulated)").strip()
    role = (role or REVIEW_ROLE).strip()
    with engine.session(now) as (con, m, now):
        w = _row(con, claim_id)
        if not w:
            raise ClaimError(f"No claim {claim_id} made here.", "not_found", 404)
        if w["status"] != REVIEW:
            raise ClaimError(f"Claim {claim_id} is {w['status']}; only a claim waiting for second review is approved "
                             f"here.", "conflict", 409)
        c = dict(w.get("claim") or {})
        if reviewer == c.get("saved_by") or role.lower() != REVIEW_ROLE.lower():
            raise ClaimError(f"A second review is done by a {REVIEW_ROLE.lower()} other than the person who saved the "
                             f"draft ({c.get('saved_by')}).", "conflict", 409)
        c["review"] = {**(c.get("review") or {}), "approved_by": reviewer, "approved_role": role,
                       "approved_ts": now.isoformat()}
        hist = list(w.get("history") or []) + [_event(f"Second review approved by {reviewer} ({role})", "approved", now,
                                                      by=reviewer)]
        on_draft = f"Accepted, on draft claim {w['claim_id']}" + (f" v{w['version']}" if w["version"] != 1 else "")
        for snap in w.get("actions") or []:
            act = m.get(snap["action_id"])
            if snap.get("awaiting_review") and act and act["state"] == "drafted":
                _finish(m, act, now, reviewer, {**c, "claim_id": w["claim_id"], "version": w["version"]}, on_draft,
                        {"approval": 2, "role": role, "first_approval_by": c.get("saved_by")})
        con.execute("UPDATE claim_work SET status = 'draft', claim = ?, history = ?, updated_ts = ? WHERE claim_id = ? "
                    "AND version = ?", [json.dumps(db.jsonable(c)), json.dumps(db.jsonable(hist)), now, w["claim_id"],
                                        w["version"]])
        m.published.append(("claim", {"claim_id": claim_id, "version": w["version"], "status": "draft",
                                      "approved_by": reviewer, "csn": w["csn"], "ts": now.isoformat()}))
    with db.use(None) as con:
        return db.jsonable({"claim": _find(con, w["claim_id"], w["version"])})


def _delay(env, key: str, w: dict) -> float:
    if key in OWN_DELAYS:
        demo, real = OWN_DELAYS[key]
        return float(demo if env.pace != "real" else real)
    return env.delay(key, {"action_id": f"{w['claim_id']}v{w['version']}"})


def discard(claim_id: str, by: str | None = None, now: dt.datetime | None = None) -> dict:
    """Drop a draft made here. The actions it finished go back to where they were (their claim-builder events are
    removed: nothing left the hospital), and its findings are no longer accepted."""
    now = now or clock.now()
    by = by or "Coding analyst (Simulated)"
    restored, published = [], []
    with db.writer() as con:
        w = _row(con, claim_id)
        if not w:
            raise ClaimError(f"No claim {claim_id} made here.", "not_found", 404)
        if w["status"] not in ("draft", REVIEW):
            raise ClaimError(f"Claim {claim_id} is {w['status']}; only a draft can be discarded.", "conflict", 409)
        for s in reversed(w.get("actions") or []):
            con.execute("DELETE FROM action_event WHERE action_id = ? AND seq >= ?", [s["action_id"], s["seq_from"]])
            con.execute("UPDATE action SET state = ?, approved_by = ?, approved_ts = ?, submitted_ts = ?, updated_ts = ?, "
                        "veto_until = ? WHERE action_id = ?",
                        [s["state"], s.get("approved_by"), s.get("approved_ts"), s.get("submitted_ts"),
                         s.get("updated_ts"), s.get("veto_until"), s["action_id"]])
            restored.append({"action_id": s["action_id"], "state": s["state"]})
            published.append(("action", {"action_id": s["action_id"], "state": s["state"], "ts": now.isoformat(),
                                         "detail": {"message": f"Back to {s['state']}: draft claim {claim_id} "
                                                               f"discarded"}}))
        hist = list(w.get("history") or []) + [_event(f"Draft discarded by {by}", "discarded", now, by=by)]
        con.execute("UPDATE claim_work SET status = 'discarded', history = ?, updated_ts = ? WHERE claim_id = ? AND "
                    "version = ?", [json.dumps(db.jsonable(hist)), now, w["claim_id"], w["version"]])
        if "claim_link" in db.tables(con):
            con.execute("UPDATE claim_link SET claim_status = 'discarded' WHERE claim_id = ? AND version = ?",
                        [w["claim_id"], w["version"]])
        for fid, st in store.sync_findings(con, list(w.get("applied") or [])).items():
            published.append(("finding", {"finding_id": fid, "status": st, "ts": now.isoformat()}))
        findings = w.get("applied") or []
    from ccc.actions import engine
    engine.publish_all(published + [("claim", {"claim_id": claim_id, "version": w["version"], "status": "discarded",
                                               "ts": now.isoformat()})])
    return db.jsonable({"claim_id": claim_id, "version": w["version"], "discarded": True,
                        "restored": [{**r, "finding_ids": findings} for r in restored]})


def tick(now: dt.datetime | None = None, limit: int = 20) -> dict:
    """The scheduler's pass over claims in flight: the clearinghouse's 999, the payer's 277CA, then the 835."""
    from ccc.actions import engine

    now = now or clock.now()
    try:
        with db.use(None) as con:
            if "claim_work" not in db.tables(con):
                return {"due": 0}
            due = db.rows("SELECT claim_id, version FROM claim_work WHERE next_due_ts IS NOT NULL AND next_due_ts <= ? "
                          "ORDER BY next_due_ts LIMIT ?", [now, limit], con=con)
    except db.DatabaseUnavailable:
        return {"due": 0, "idle": "database busy"}
    if not due:
        return {"due": 0}
    published = []
    with db.writer() as con:
        env = engine.env_for(con)
        for d in due:
            w = _row(con, d["claim_id"], d["version"])
            if not w or not w.get("next_step"):
                continue
            published += _step(con, env, w, now)
    engine.publish_all(published)
    return {"due": len(due)}


def _step(con, env, w: dict, now: dt.datetime) -> list:
    c = w.get("claim") or {}
    payer = payer_name(c.get("payer_id"), con) or "The payer"
    step, hist = w["next_step"], list(w.get("history") or [])
    status, nxt, pcn = w["status"], None, c.get("assigned_payer_claim_number")
    if step == "999":
        hist.append(_event("Accepted by the clearinghouse", "999", now, edi="999 IK5*A"))
        nxt = "277ca"
    elif step == "277ca":
        if c.get("frequency") in ("7", "8") and not c.get("original_payer_claim_number"):
            status = "rejected"
            hist.append(_event(f"Rejected, missing {payer}'s original claim number", "277CA", now,
                               edi="277CA A7:21 / 464 · REF*F8"))
        else:
            status = "accepted"
            pre = re.sub(r"\d+$", "", c.get("original_payer_claim_number") or "") or \
                re.sub(r"[^A-Z]", "", (c.get("payer_id") or "PCN").upper())[:4]
            pcn = f"{pre}{claim_docs._digits('pcn|' + w['claim_id'] + str(w['version']), 11)}"
            hist.append(_event(f"Accepted by {payer} for processing", "277CA", now, edi="277CA A2:20",
                               payer_claim_number=pcn))
            nxt = "835"
    elif step == "835":
        status = "paid"
        allowed = claim_docs.expected_payment(c)
        rate = (c.get("payment") or {}).get("paid_rate") or 1.0
        amt = round(allowed * rate, 2) if allowed is not None else None
        text = f"{payer} paid ${amt:,.2f}" + (f" of the ${allowed:,.2f} allowed" if amt != allowed else "") \
            if amt is not None else f"{payer} processed the claim"
        orig = c.get("original") or {}
        net = None
        if orig.get("paid") is not None and amt is not None:
            net = round(amt - float(orig["paid"]), 2)
            text += (f", and takes back the ${float(orig['paid']):,.2f} paid on {orig['claim_id']}: " +
                     (f"${-net:,.2f} recovered" if net < 0 else f"${net:,.2f} more paid" if net > 0 else
                      "no change in payment"))
        edi = "835 CLP02 1" if not orig else f"835 CLP02 22 reverses {orig.get('claim_id')}; CLP02 1 pays the replacement"
        hist.append(_event(text, "835", now, edi=edi, paid=amt, allowed=allowed, net=net))
    c["assigned_payer_claim_number"] = pcn
    due = now + dt.timedelta(seconds=_delay(env, STEPS[nxt][0], w)) if nxt else None
    con.execute("UPDATE claim_work SET status = ?, next_step = ?, next_due_ts = ?, history = ?, claim = ?, updated_ts = ? "
                "WHERE claim_id = ? AND version = ?",
                [status, nxt, due, json.dumps(db.jsonable(hist)), json.dumps(db.jsonable(c)), now, w["claim_id"],
                 w["version"]])
    if "claim_link" in db.tables(con):
        con.execute("UPDATE claim_link SET claim_status = ? WHERE claim_id = ? AND version = ?",
                    [status, w["claim_id"], w["version"]])
    return [("claim", {"claim_id": w["claim_id"], "version": w["version"], "status": status, "step": step,
                       "csn": w["csn"], "ts": now.isoformat()})]


def reset(con) -> int:
    """Clear the claims made here and their links (build_actions --cases)."""
    n = 0
    if "claim_work" in db.tables(con):
        n = int(db.scalar("SELECT count(*) FROM claim_work", con=con) or 0)
        con.execute("DELETE FROM claim_work")
    if "claim_link" in db.tables(con):
        con.execute("DELETE FROM claim_link")
    _PRICES.clear()
    return n


# --- reading ------------------------------------------------------------------------------------------------------------
def _decorate(c: dict) -> dict:
    c = dict(c)
    c["form"] = FORMS.get(c.get("kind") or "", c.get("form"))
    c["status_label"] = STATUS_WORDS.get(c.get("status") or "", (c.get("status") or "").capitalize())
    c["frequency_label"] = claim_docs.FREQUENCY.get(c.get("frequency") or "1", "")
    c["payer"] = payer_name(c.get("payer_id")) or c.get("payer_id")
    v = f"&version={c['version']}" if (c.get("version") or 1) > 1 else ""
    base = f"/api/claims/{c['claim_id']}/document"
    c["documents"] = {"html": f"{base}?format=html{v}", "x12": f"{base}?format=x12{v}"}
    c["complete"] = claim_docs.complete(c)
    c.setdefault("actions", [])
    c.setdefault("replaced_by", None)
    c["simulated"] = True
    c.pop("parties", None)
    c.pop("assigned_payer_claim_number", None)
    return c


def _encounter_claims(con, csn: str, now: dt.datetime) -> list[dict]:
    enc = Encounter(csn, con)
    claims, _ = claims_of(enc, con)
    out = []
    for c in claims:
        if c.get("created_here"):
            pay = c.get("payment") or {}
        else:
            p = price(enc, c["kind"], c["lines"], now)
            pay = {"expected": p.get("amount"), "basis": p.get("basis")}
        pay["paid"] = c.get("paid") if not c.get("created_here") else next(
            (h.get("paid") for h in c.get("history") or [] if h.get("event") == "835"), None)
        out.append(_decorate({**c, "payment": pay}))
    return out


def _csns_for(con, pat_id: str) -> list[str]:
    csns = [str(r["csn"]) for r in db.rows("SELECT CAST(csn AS VARCHAR) AS csn FROM encounter WHERE pat_id = ? "
                                           "ORDER BY admit_ts", [pat_id], con=con)] if "encounter" in db.tables(con) \
        else []
    try:
        from ccc.reconcile import demo
        csns += [c for c, p in demo.CSN_PATIENT.items() if p == pat_id and c not in csns]
    except Exception:  # noqa: BLE001
        pass
    return csns


def list_claims(pat_id: str | None = None, csn: str | None = None, con=None, now: dt.datetime | None = None) -> dict:
    if not pat_id and not csn:
        raise ClaimError("Give pat or csn.")
    now = now or clock.now()
    with db.use(con) as c:
        plain.load(c, [])
        csns = [str(csn)] if csn else _csns_for(c, str(pat_id))
        by_id: dict[tuple, dict] = {}
        for x in csns:
            try:
                found = _encounter_claims(c, x, now)
            except ClaimError:
                continue
            for k in found:
                # A claim whose charges span visits (a global maternity claim) is listed once, whole.
                by_id.setdefault((k["claim_id"], k.get("version")), k)
    return db.jsonable({"pat_id": pat_id, "csn": csn, "claims": list(by_id.values()), "simulated": True})


def _find(con, claim_id: str, version: int | None = None, now: dt.datetime | None = None) -> dict | None:
    """One claim, Epic's or made here, at the version asked for (else the latest), decorated."""
    now = now or clock.now()
    plain.load(con, [])
    w = _row(con, claim_id, version)
    if w:
        enc_claims = _encounter_claims(con, w["csn"], now)
        hit = next((c for c in enc_claims if c["claim_id"] == claim_id and c["version"] == w["version"]), None)
        return hit or _decorate(_here(w))
    csn = _csn_of_claim(con, claim_id)
    if not csn:
        return None
    return next((c for c in _encounter_claims(con, csn, now) if c["claim_id"] == claim_id
                 or (c.get("version_history") and c["claim_id"] == claim_id)), None)


def _csn_of_claim(con, claim_id: str) -> str | None:
    if "claim" not in db.tables(con):
        return None
    c = next(iter(db.rows("SELECT * FROM claim WHERE claim_id = ?", [claim_id], con=con)), None)
    if not c:
        return None
    if c.get("kind") == "837I" and c.get("hsp_account_id"):
        r = db.rows("SELECT CAST(csn AS VARCHAR) AS csn FROM encounter WHERE CAST(hsp_account_id AS VARCHAR) = ? "
                    "ORDER BY admit_ts LIMIT 1", [str(c["hsp_account_id"])], con=con)
        return r[0]["csn"] if r else None
    ids = _j(c.get("charge_ids")) or []
    r = db.rows("SELECT CAST(csn AS VARCHAR) AS csn FROM pro_charge WHERE charge_id IN (SELECT unnest(?)) LIMIT 1",
                [ids or [""]], con=con)
    return r[0]["csn"] if r else None


def get_claim(claim_id: str, version: int | None = None, con=None) -> dict | None:
    with db.use(con) as c:
        out = _find(c, claim_id, version)
    return db.jsonable(out) if out else None


def document(claim_id: str, fmt: str = "html", version: int | None = None, con=None) -> str:
    """The claim as its readable form (html) or as X12 837 text (x12)."""
    if fmt not in ("html", "x12"):
        raise ClaimError("format is html or x12.")
    with db.use(con) as c:
        plain.load(c, [])
        w = _row(c, claim_id, version)
        if w:
            claim = _here(w)
            claim["status_label"] = STATUS_WORDS.get(claim.get("status") or "", claim.get("status"))
        else:
            csn = _csn_of_claim(c, claim_id)
            if not csn:
                raise ClaimError(f"No claim {claim_id}.", "not_found", 404)
            enc = Encounter(csn, c)
            _, epic = claims_of(enc, c)
            claim = epic.get(claim_id)
            if not claim:
                raise ClaimError(f"No claim {claim_id}.", "not_found", 404)
            p = price(enc, claim["kind"], claim["lines"])
            claim["payment"] = {"expected": p.get("amount"), "basis": p.get("basis")}
            claim["status_label"] = STATUS_WORDS.get(claim.get("status") or "", claim.get("status"))
            claim["original_payer_claim_number"] = None
    return claim_docs.html(claim) if fmt == "html" else claim_docs.x12(claim, clock.now())
