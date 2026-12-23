"""What a drafter knows about an encounter: its rows from the SPEC 3.3-3.4 tables, loaded in batches, plus facts from a
reference case's case.json that the tables don't carry (a delivery summary's recorded parity, a remit's allowed amount
and the 835's payer claim number).

    ctxs = context.load_many(["9100000001", "9100000005"], con)
    ctx = ctxs["9100000001"]
    ctx.facility_claim, ctx.pro_claims(), ctx.dx, ctx.reprice, ctx.notes["c1-n05"]

Neither the answer key nor the expected results are read anywhere in ccc.actions: no truth table, truth.json or
expected.json. Drafting works from the record and the finding rows, as the engines do; what the simulated systems answer
comes from ccc.actions.simulation.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from ccc import db, paths
from ccc.actions import clock

log = logging.getLogger("ccc.actions")

BILLED_STATUSES = {"submitted", "accepted", "paid", "denied", "billed", "adjudicated", "partial", "rejected",
                   "appealed", "replaced"}
PAYER_PREFIX = {"medicare": "MCR", "ma-uhc": "UHC", "ma-humana": "HUM", "ma-aetna": "AET", "nc-medicaid-direct": "NCMD",
                "nc-amerihealth": "ACNC", "nc-cch": "CCH", "nc-healthy-blue": "HBNC", "nc-uhc-community": "UHCC",
                "nc-wellcare": "WCNC", "bcbsnc": "BCNC", "uhc": "UHC", "aetna": "AET", "cigna": "CIG",
                "sc-medicaid": "SCMD", "bcbssc": "BCSC", "self-pay": "SP"}


def _tables(con) -> set[str]:
    return set(db.tables(con))


def _places(con, have: set[str], csns: list[str]) -> dict[str, str]:
    """{charge id: CMS place of service} from the engines' professional code lines (table code_line, which the Patient
    360 export writes), for the encounters that have them: an ED physician's line on a stay is the emergency room
    (23), which the stay's setting can't tell."""
    if "code_line" not in have or not csns or not db.rows(
            "SELECT 1 FROM information_schema.columns WHERE table_name = 'code_line' AND column_name = 'place_of_service'",
            con=con):
        return {}
    out: dict[str, str] = {}
    for r in db.rows("SELECT source_ref, place_of_service FROM code_line WHERE kind = 'service' AND place_of_service IS "
                     "NOT NULL AND starts_with(source_ref, 'pro_charge:') AND CAST(csn AS VARCHAR) IN (SELECT unnest(?)) "
                     "ORDER BY code_row_id", [sorted({str(c) for c in csns})], con=con):
        out.setdefault(r["source_ref"].split(":", 1)[1], str(r["place_of_service"]))
    return out


def _in(con, have: set[str], table: str, column: str, values: list, extra: str = "", order: str = "") -> list[dict]:
    if table not in have or not values:
        return []
    sql = f'SELECT * FROM "{table}" WHERE CAST("{column}" AS VARCHAR) IN (SELECT unnest(?)) {extra} {order}'
    return db.rows(sql, [sorted({str(v) for v in values})], con=con)


# --- reference case annotations ----------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=16)
def _case_files(case_id: str, stamp: float) -> dict:
    d = paths.CASES / case_id
    out: dict[str, Any] = {}
    for name in ("case",):
        p = d / f"{name}.json"
        out[name] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return out


def case_files(case_id: str | None) -> dict:
    """case.json of a reference case ({} for anything else)."""
    if not case_id or not (paths.CASES / case_id).is_dir():
        return {}
    d = paths.CASES / case_id
    stamp = max((p.stat().st_mtime for p in d.glob("*.json")), default=0.0)
    return _case_files(case_id, stamp)


def annotations(case_id: str | None) -> dict:
    """The case files' facts beyond the SPEC columns, keyed for lookup."""
    files = case_files(case_id)
    if not files:
        return {}
    case = files.get("case") or {}
    return {
        "case_id": case_id,
        "claims": {c["claim_id"]: c for c in case.get("claims") or []},
        "remits": {r["claim_id"]: r for r in case.get("remits") or []},
        "deliveries": {d["csn"]: d for d in case.get("ob_delivery") or []},
        "birth_certificates": {b["baby_csn"]: b for b in case.get("birth_certificate") or []},
        "encounters": {e["csn"]: e for e in case.get("encounters") or []},
    }


# --- the context -------------------------------------------------------------------------------------------------------
@dataclass
class Context:
    csn: str
    enc: dict
    case_id: str | None = None
    patient: dict = field(default_factory=dict)
    hospital: dict = field(default_factory=dict)
    payer: dict = field(default_factory=dict)
    attending: dict = field(default_factory=dict)
    account: dict | None = None
    dx: list[dict] = field(default_factory=list)
    px: list[dict] = field(default_factory=list)
    drg: dict[str, dict] = field(default_factory=dict)
    reprice: dict[str, dict] = field(default_factory=dict)
    claims: list[dict] = field(default_factory=list)
    charges: dict[str, dict] = field(default_factory=dict)
    remits: dict[str, dict] = field(default_factory=dict)
    notes: dict[str, dict] = field(default_factory=dict)
    labs: list[dict] = field(default_factory=list)
    patient_labs: list[dict] = field(default_factory=list)
    flows: list[dict] = field(default_factory=list)
    mar: list[dict] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    transcripts: dict[str, dict] = field(default_factory=dict)
    delivery: dict | None = None
    episode: dict | None = None
    birth_cert: dict | None = None
    providers: dict[str, dict] = field(default_factory=dict)
    queries: list[dict] = field(default_factory=list)
    ann: dict = field(default_factory=dict)

    # identity and dates
    @property
    def setting(self) -> str:
        return self.enc.get("setting") or ""

    @property
    def is_inpatient(self) -> bool:
        return self.setting in ("inpatient", "obstetric_inpatient", "newborn")

    @property
    def hospital_id(self) -> str | None:
        return self.enc.get("hospital_id")

    @property
    def payer_id(self) -> str | None:
        return self.enc.get("payer_id") or (self.account or {}).get("payer_id")

    @property
    def hsp_account_id(self) -> str | None:
        return self.enc.get("hsp_account_id")

    @property
    def admit(self) -> dt.datetime | None:
        return clock.ts(self.enc.get("admit_ts"))

    @property
    def discharge(self) -> dt.datetime | None:
        return clock.ts(self.enc.get("discharge_ts"))

    @property
    def service_date(self) -> dt.date:
        """Discharge date for a stay, else the visit date; today for an open stay."""
        return (self.discharge or self.admit or clock.now()).date()

    @property
    def is_newborn(self) -> bool:
        return self.setting == "newborn" or bool(self.enc.get("mother_csn"))

    # claims
    @property
    def facility_claim(self) -> dict | None:
        """The latest original facility claim of the account (837I)."""
        fac = [c for c in self.claims if c.get("kind") == "837I" and c.get("hsp_account_id") == self.hsp_account_id
               and self.hsp_account_id]
        fac.sort(key=lambda c: (c.get("frequency") != "1", str(c.get("submitted_ts") or "")))
        return fac[0] if fac else None

    def pro_claims(self) -> list[dict]:
        ids = set(self.charges)
        return [c for c in self.claims if c.get("kind") == "837P" and ids & set(c.get("charge_ids") or [])]

    def claim_for_charge(self, charge_id: str) -> dict | None:
        for c in self.pro_claims():
            if charge_id in (c.get("charge_ids") or []):
                return c
        return None

    def provider_name(self, prov_id: str | None) -> str:
        if not prov_id:
            return ""
        p = self.providers.get(prov_id) or {}
        return p.get("name") or ""

    def doctor(self, prov_id: str | None) -> str:
        """'Dr. Raghavan' for an MD or DO, the full name otherwise."""
        name = self.provider_name(prov_id)
        if not name:
            return "the attending physician"
        base, _, cred = name.partition(",")
        last = base.strip().split()[-1] if base.strip() else base
        return f"Dr. {last}" if cred.strip().upper() in ("MD", "DO") else base.strip()

    @property
    def patient_name(self) -> str:
        """'Mr. Pettiford' or 'Ms. Moretz'; a newborn is 'the newborn'."""
        if self.is_newborn:
            return "the newborn"
        name = (self.patient.get("name") or "").strip()
        if not name:
            return "the patient"
        last = name.split()[-1]
        return f"{'Mr.' if (self.patient.get('sex') or '').upper() == 'M' else 'Ms.'} {last}"


def is_billed(claim: dict | None) -> bool:
    if not claim:
        return False
    return bool(claim.get("submitted_ts")) or (claim.get("status") or "").lower() in BILLED_STATUSES


def load_many(csns: list[str], con) -> dict[str, Context]:
    """Contexts for many encounters with one query per table."""
    have = _tables(con)
    encs = _in(con, have, "encounter", "csn", csns)
    if not encs:
        return {}
    by = {e["csn"]: Context(csn=e["csn"], enc=e, case_id=e.get("case_id")) for e in encs}
    accounts = {a["hsp_account_id"]: a for a in _in(con, have, "hsp_account", "hsp_account_id",
                                                     [e["hsp_account_id"] for e in encs if e.get("hsp_account_id")])}
    har_ids = list(accounts)
    pats = {p["pat_id"]: p for p in _in(con, have, "patient", "pat_id", [e["pat_id"] for e in encs])}
    hosp = {h["hospital_id"]: h for h in _in(con, have, "hospital", "hospital_id", [e["hospital_id"] for e in encs])}
    payer_ids = [e.get("payer_id") for e in encs if e.get("payer_id")] + [a.get("payer_id") for a in accounts.values()]
    payers = {p["payer_id"]: p for p in _in(con, have, "payer", "payer_id", payer_ids)}
    dx = _group(_in(con, have, "account_dx", "hsp_account_id", har_ids, order="ORDER BY line"), "hsp_account_id")
    px = _group(_in(con, have, "account_px", "hsp_account_id", har_ids, order="ORDER BY line"), "hsp_account_id")
    drg = _group(_in(con, have, "account_drg", "hsp_account_id", har_ids, order="ORDER BY computed_ts"), "hsp_account_id")
    rep = _group(_in(con, have, "reprice", "hsp_account_id", har_ids, order="ORDER BY computed_ts"), "hsp_account_id")
    charges = _group(_in(con, have, "pro_charge", "csn", csns), "csn")
    places = _places(con, have, csns)
    for rows in charges.values():
        for c in rows:
            if places.get(c["charge_id"]) and not c.get("place_of_service"):
                c["place_of_service"] = places[c["charge_id"]]
    charge_ids = [c["charge_id"] for rows in charges.values() for c in rows]
    claims: list[dict] = []
    if "claim" in have:
        # Professional claims are found through their charges with a semi-join on the unnested charge ids, which stays
        # fast on millions of claims (a list_has_any on every row doesn't).
        seen: set[str] = set()
        for c in db.rows("SELECT * FROM claim WHERE CAST(hsp_account_id AS VARCHAR) IN (SELECT unnest(?)) UNION ALL "
                         "SELECT * FROM claim WHERE claim_id IN (SELECT claim_id FROM (SELECT claim_id, "
                         "unnest(json_extract_string(charge_ids, '$[*]')) AS cid FROM claim WHERE charge_ids IS NOT NULL) "
                         "WHERE cid IN (SELECT unnest(?)))", [har_ids or [""], charge_ids or [""]], con=con):
            if c["claim_id"] not in seen:
                seen.add(c["claim_id"])
                claims.append(c)
    claims_by_har: dict[str, list[int]] = {}
    claims_by_charge: dict[str, list[int]] = {}
    for i, c in enumerate(claims):
        if c.get("hsp_account_id"):
            claims_by_har.setdefault(c["hsp_account_id"], []).append(i)
        for cid in c.get("charge_ids") or []:
            claims_by_charge.setdefault(cid, []).append(i)
    remits = _group(_in(con, have, "remit", "claim_id", [c["claim_id"] for c in claims], order="ORDER BY ts"), "claim_id")
    notes = _group(_in(con, have, "note", "csn", csns), "csn")
    # Every note of the patient, from any encounter: a consult months earlier can be evidence too.
    pat_of = {e["csn"]: e.get("pat_id") for e in encs}
    # A chart-level patient's notes keep their text (a query quotes whole sentences from them); others don't need it.
    chart_pats = sorted({str(e.get("pat_id")) for e in encs if e.get("chart_level")})
    by_pat: dict[str, list[dict]] = {}
    for csn_, rows_ in notes.items():
        keep = str(pat_of.get(csn_)) in chart_pats
        for n in rows_:
            by_pat.setdefault(str(pat_of.get(csn_)), []).append(n if keep else {k: v for k, v in n.items()
                                                                                if k != "text"})
    if "note" in have:
        pat_ids = sorted({str(e["pat_id"]) for e in encs if e.get("pat_id")})
        for n in db.rows("SELECT n.* EXCLUDE (text), CASE WHEN CAST(e.pat_id AS VARCHAR) IN (SELECT unnest(?)) THEN "
                         "n.text END AS text, e.pat_id FROM note n JOIN encounter e USING (csn) "
                         "WHERE CAST(e.pat_id AS VARCHAR) IN (SELECT unnest(?)) AND NOT (CAST(n.csn AS VARCHAR) IN "
                         "(SELECT unnest(?)))", [chart_pats or [""], pat_ids or [""], sorted(csns)], con=con):
            if n.get("text") is None:
                n.pop("text", None)
            by_pat.setdefault(str(n.pop("pat_id")), []).append(n)
    chart = [e["csn"] for e in encs if e.get("chart_level")]
    labs = _group(_in(con, have, "lab", "csn", chart, order="ORDER BY ts"), "csn")
    # The chart-level patients' results from every encounter (a baseline creatinine from a spring lab draw).
    pat_labs: dict[str, list[dict]] = {}
    chart_pats = sorted({str(e["pat_id"]) for e in encs if e.get("chart_level") and e.get("pat_id")})
    if chart_pats and "lab" in have:
        for r in db.rows("SELECT l.*, e.pat_id FROM lab l JOIN encounter e USING (csn) WHERE CAST(e.pat_id AS VARCHAR) "
                         "IN (SELECT unnest(?)) ORDER BY l.ts", [chart_pats], con=con):
            pat_labs.setdefault(str(r.pop("pat_id")), []).append(r)
    flows = _group(_in(con, have, "flowsheet", "csn", chart, order="ORDER BY ts"), "csn")
    mar = _group(_in(con, have, "mar", "csn", chart, order="ORDER BY ts"), "csn")
    orders = _group(_in(con, have, "orders", "csn", chart, order="ORDER BY ts"), "csn")
    trs = _group(_in(con, have, "transcript", "csn", csns), "csn")
    mothers = [e["mother_csn"] for e in encs if e.get("mother_csn")]
    deliveries = {d["csn"]: d for d in _in(con, have, "ob_delivery", "csn", csns + mothers)}
    deliveries_by_baby = {d["baby_csn"]: d for d in deliveries.values() if d.get("baby_csn")}
    episodes = {x["episode_id"]: x for x in _in(con, have, "ob_episode", "episode_id",
                                                [e["episode_id"] for e in encs if e.get("episode_id")])}
    certs = {b["baby_csn"]: b for b in _in(con, have, "birth_certificate", "baby_csn", csns)}
    queries = _group(_in(con, have, "cdi_query", "csn", csns), "csn")
    prov_ids = {e.get("attending_id") for e in encs} | {n.get("author_id") for rows in by_pat.values() for n in rows} | \
               {c.get("prov_id") for rows in charges.values() for c in rows}
    providers = {p["prov_id"]: p for p in _in(con, have, "provider", "prov_id", [p for p in prov_ids if p])}

    ann_cache: dict[str, dict] = {}
    for csn, ctx in by.items():
        e = ctx.enc
        har = e.get("hsp_account_id")
        ctx.patient = pats.get(e.get("pat_id"), {})
        ctx.hospital = hosp.get(e.get("hospital_id"), {"hospital_id": e.get("hospital_id")})
        ctx.account = accounts.get(har)
        pid = e.get("payer_id") or (ctx.account or {}).get("payer_id")
        ctx.payer = payers.get(pid, {"payer_id": pid, "name": pid})
        ctx.dx = sorted(dx.get(har, []), key=lambda r: r.get("line") or 0)
        ctx.px = sorted(px.get(har, []), key=lambda r: r.get("line") or 0)
        ctx.drg = {r["kind"]: r for r in drg.get(har, [])}
        ctx.reprice = {r["scenario"]: r for r in rep.get(har, [])}
        ctx.charges = {c["charge_id"]: c for c in charges.get(csn, [])}
        mine = set(claims_by_har.get(har, []) if har else []) | {i for cid in ctx.charges
                                                                 for i in claims_by_charge.get(cid, [])}
        ctx.claims = [claims[i] for i in sorted(mine)]
        ctx.remits = {c["claim_id"]: remits[c["claim_id"]][-1] for c in ctx.claims if remits.get(c["claim_id"])}
        ctx.providers = providers
        ctx.attending = providers.get(e.get("attending_id"), {"prov_id": e.get("attending_id")})
        ctx.notes = {n["note_id"]: {**n, "author": (providers.get(n.get("author_id")) or {}).get("name"),
                                    "this_encounter": n.get("csn") == csn}
                     for n in by_pat.get(str(e.get("pat_id")), [])}
        ctx.labs, ctx.flows, ctx.mar, ctx.orders = labs.get(csn, []), flows.get(csn, []), mar.get(csn, []), orders.get(csn, [])
        ctx.patient_labs = pat_labs.get(str(e.get("pat_id")), [])
        ctx.transcripts = {t["transcript_id"]: t for t in trs.get(csn, [])}
        ctx.delivery = deliveries.get(csn) or deliveries_by_baby.get(csn)
        ctx.episode = episodes.get(e.get("episode_id"))
        ctx.birth_cert = certs.get(csn)
        ctx.queries = queries.get(csn, [])
        if ctx.case_id:
            if ctx.case_id not in ann_cache:
                ann_cache[ctx.case_id] = annotations(ctx.case_id)
            ctx.ann = ann_cache[ctx.case_id]
    return by


def load(csn: str, con) -> Context | None:
    return load_many([csn], con).get(csn)


def _group(rows: list[dict], key: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(str(r.get(key)), []).append(r)
    return out


# --- facts about claims ------------------------------------------------------------------------------------------------
def icn(payer_id: str | None, claim_id: str, submitted: Any = None) -> str:
    """The payer's claim control number for an adjudicated claim the tables don't carry one for (deterministic)."""
    pfx = PAYER_PREFIX.get(payer_id or "", "PCN")
    when = clock.ts(submitted) or dt.datetime(2026, 1, 1)
    digits = int(hashlib.sha256(claim_id.encode()).hexdigest()[:10], 16) % 10**6
    return f"{pfx}{when:%y}{when.timetuple().tm_yday:03d}{digits:06d}"


def payer_claim_number(ctx: Context, claim: dict | None) -> tuple[str | None, str]:
    """(number, where it came from): the payer's claim number as posted to the claim record, which is what goes in
    REF*F8. (None, reason) when it isn't posted; the claim's 835 may still carry it (remit_claim_number), which is what
    a rejected replacement is fixed with."""
    if not claim:
        return None, "no claim"
    if claim.get("payer_claim_number"):
        return claim["payer_claim_number"], "claim"
    if "payer_claim_number" in claim:
        return None, "not posted to the claim"
    extra = (ctx.ann.get("claims") or {}).get(claim["claim_id"]) or {}
    if extra.get("payer_claim_number"):
        return extra["payer_claim_number"], "claim record (case file)"
    if (claim.get("status") or "").lower() in ("paid", "denied", "adjudicated", "partial", "accepted", "billed"):
        return icn(claim.get("payer_id"), claim["claim_id"], claim.get("submitted_ts")), "payer acknowledgment"
    return None, "not assigned"


def remit_claim_number(ctx: Context, claim: dict | None) -> tuple[str | None, str]:
    """The payer claim number on the claim's 835 (CLP07): the remit row, the case file's 835, or the payer's number."""
    if not claim:
        return None, "no claim"
    rem = ctx.remits.get(claim["claim_id"]) or {}
    if rem.get("payer_claim_number"):
        return rem["payer_claim_number"], "835 CLP07"
    extra = (ctx.ann.get("remits") or {}).get(claim["claim_id"]) or {}
    if extra.get("payer_claim_number"):
        return extra["payer_claim_number"], "835 CLP07"
    num, src = payer_claim_number(ctx, claim)
    return num, ("835 CLP07" if num and rem else src)


def remit_amounts(ctx: Context, claim: dict | None) -> dict:
    """Billed, allowed and paid of a claim's latest 835 (allowed = billed less contractual adjustments). Patient
    responsibility isn't modeled."""
    if not claim:
        return {}
    rem = ctx.remits.get(claim["claim_id"])
    if not rem:
        return {}
    carc = rem.get("carc") or []
    co = sum(float(a.get("amount") or 0) for a in carc if a.get("group") == "CO")
    billed = float(claim.get("billed") or 0)
    allowed = round(billed - co, 2) if billed else None
    extra = (ctx.ann.get("remits") or {}).get(claim["claim_id"]) or {}
    return {"billed": billed, "allowed": extra.get("allowed", allowed), "paid": float(rem.get("paid") or 0),
            "ts": rem.get("ts"), "denial_category": rem.get("denial_category"),
            "carc": carc, "rarc": rem.get("rarc") or []}


def type_of_bill(ctx: Context, claim: dict | None) -> str | None:
    if not claim:
        return None
    if claim.get("type_of_bill"):
        return claim["type_of_bill"]
    extra = (ctx.ann.get("claims") or {}).get(claim["claim_id"]) or {}
    if extra.get("type_of_bill"):
        return extra["type_of_bill"]
    if claim.get("kind") != "837I":
        return None
    return "0111" if ctx.is_inpatient else "0131"


def unbilled_note(ctx: Context, claim: dict | None) -> str | None:
    extra = (ctx.ann.get("claims") or {}).get((claim or {}).get("claim_id")) or {}
    return extra.get("note")
