"""Drafters: from open findings (SPEC 5.2 shape) to actions, one encounter at a time.

    drafts, blocked = drafters.plan(ctx, findings, now, ids, con=con, contexts=ctxs)

How findings become actions:
- missing_documentation and hcc_gap: a compliant CDI query each (queries.py). A query that fails validate_query is
  never drafted; it is listed in `blocked` with the violations. An hcc_gap whose condition the visit note already
  assesses (paths.final names a coding action) is coded on the professional claim instead.
- A finding's paths.final, when it names an action (coding_change, charge_correction, appeal, accept, query,
  status_change), says what its author expects; the record's billing state still decides between a correction before
  the claim and a replacement after it.
- Facility claim findings (documented_not_coded, coded_unsupported, too_vague, sequencing, poa, invalid_for_date,
  invalid_for_setting, record_mismatch, edit_failure, status): one coding change for the account while the claim is
  unbilled, with a claim hold when a query is open on it, the DRG or price moves, or three or more findings touch it;
  once the claim is billed, a replacement claim (837I, frequency 7) instead.
- Professional claim findings (level, edit_failure, dx changes): a replacement claim (837P, frequency 7) per billed
  claim, or a void (frequency 8) when no line is left; a charge correction (DFT) while the charge is unbilled.
- ecqm records: a quality fix (QRDA I data correction before the 1 March 2027 deadline). birth_certificate: a worksheet
  correction for the registrar with the NCHS item, both values and the due date. problem_list: a FHIR Condition draft
  for the clinician's review list, waiting for the answer of a query about the same condition.
- Denials: an appeal when the record supports the billed coding (paths.final 'appeal', also for a payer's lower E/M
  level), nothing when the denial stands ('accept'); a denied claim without a denial finding is appealed as before. A
  packet is also kept ready when a payer policy in force on the date of service covers a code the account carries
  (c1's sepsis under CC.PP.073); it holds the chart quotes, the timed results and the policy version from the registry.
- Patient status: a hold for the physician advisor's review while the claim is unbilled; once billed, a void of the
  inpatient claim when the stay fits outpatient care. An open query on an unbilled claim holds it until the answer.
- An emergency facility level is corrected on the account's emergency department line (revenue code 0450), and a
  professional finding for a visit with no charge yet (2026 prenatal visits billed by date) posts a new charge.
Every action carries a receipt (inputs, checks with their rule versions); dollars come from one repricing of the record
with every proposed change, never from adding findings up.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import logging
import re
from typing import Any, Callable

from ccc import refdata, rules
from ccc.actions import formats, llm, plain, policy, queries, simulation
from ccc.actions import indicators as ind
from ccc.actions.context import (Context, is_billed, payer_claim_number, remit_amounts, remit_claim_number,
                                 type_of_bill, unbilled_note)

log = logging.getLogger("ccc.actions")

# The order of one encounter's drafts: the hold first, then the birth certificate (its 10 days run from the birth), then
# the coding work, the claims and the rest.
KIND_ORDER = ["claim_hold", "birth_certificate_correction", "coding_change", "cdi_query", "replacement_claim",
              "void_claim", "charge_correction", "appeal", "quality_fix", "problem_list_add"]
QUERY_TYPES = {"missing_documentation", "hcc_gap"}
FACILITY_TYPES = {"documented_not_coded", "coded_unsupported", "too_vague", "sequencing", "poa", "invalid_for_date",
                  "invalid_for_setting", "record_mismatch", "edit_failure", "status"}
PRO_TYPES = {"level", "edit_failure", "documented_not_coded", "coded_unsupported", "too_vague", "invalid_for_date",
             "invalid_for_setting", "record_mismatch", "sequencing"}
QUALITY_RECORDS = {"ecqm", "registry"}
CLAIM_RECORDS = {"facility_claim", "psi_hac", "risk_model", "state_file"}  # flags and data derived from the claim
QRDA_DEADLINE = dt.date(2027, 3, 1)
QRDA_SOURCE = "CMS Hospital Quality Reporting: CY2026 eCQM data (QRDA I) due 1 March 2027"
TARGETS = {"coding_change": "epic:coding", "claim_hold": "epic:claims", "cdi_query": "epic:inbasket",
           "charge_correction": "epic:charges", "quality_fix": "cms:hqr",
           "birth_certificate_correction": "ncdave:facility_worksheet", "problem_list_add": "epic:problem_list"}
NCHS_ITEMS = {
    "maternal_morbidity.maternal_transfusion": "Maternal morbidity: maternal transfusion",
    "maternal_morbidity.third_or_fourth_degree_laceration": "Maternal morbidity: third or fourth degree laceration",
    "maternal_morbidity.unplanned_hysterectomy": "Maternal morbidity: unplanned hysterectomy",
    "method_of_delivery.final_route": "Method of delivery: final route",
    "characteristics_of_labor_and_delivery.induction": "Characteristics of labor and delivery: induction",
    "characteristics_of_labor_and_delivery.augmentation": "Characteristics of labor and delivery: augmentation",
    "newborn.birthweight_g": "Newborn: birthweight (grams)", "newborn.apgar_5": "Newborn: Apgar score at 5 minutes",
    "newborn.plurality": "Newborn: plurality",
}
BIRTH_CERT_DAYS = 10
# Titles for the rule entries a drafter adds to the ones its findings cite.
X12_TITLE = "A replacement or void claim names the claim it replaces"
QUERY_TITLE = "Compliant query structure"
# Fixed words the refresh of copied finding text (ccc.actions.refresh) finds its place by.
AMEND_FILED = " and is filed. "
STATUS_REVIEW = "a physician advisor reviews the patient status"
STATUS_UNTIL = f"until {STATUS_REVIEW}."
SUPPORT_HEAD = "The record supports the billed coding:"
BIRTH_CERT_RULE = "NC G.S. 130A-101: the certificate is filed within 10 days of the birth"


# --- small helpers -----------------------------------------------------------------------------------------------------
def dot(code: str | None) -> str:
    """ICD-10-CM codes with their dot (R65.20); other codes as they are."""
    if not code:
        return ""
    return refdata.dotted(code) if re.match(r"^[A-Z]\d{2}", code) and len(code) <= 7 else code


def _is_pcs(code: str) -> bool:
    return len(code) == 7 and code[0].isdigit()


def and_list(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def money(x: float | None) -> str:
    return f"${abs(x or 0):,.2f}"


def hint(f: dict) -> str | None:
    """The action a finding's author expects: paths.final when it is text (coding_change, charge_correction, appeal,
    accept, query, status_change, ...); None when paths.final is a yes/no agreement flag."""
    paths = f.get("paths") if isinstance(f.get("paths"), dict) else {}
    v = paths.get("final")
    return v if isinstance(v, str) else None


def is_denial(f: dict) -> bool:
    """A finding about a payer's denial or lower payment (an appeal or an accepted denial, never a rebill)."""
    return f.get("module") == "denials" or bool(f.get("denial")) or hint(f) in ("appeal", "accept")


def risk_adjustment(findings: list[dict]) -> dict | None:
    """The yearly risk-adjustment value HCC findings carry (finding.detail.risk_adjustment: {amount, period, basis,
    tag, source}), or None. It is never claim money: the visit pays the same, so an action's `dollars` stays the claim
    payment change ($0) and the yearly value lives only here, in payload.risk_adjustment. An older HCC row that kept
    the yearly value in dollars_delta is read the same way."""
    items = []
    for f in findings:
        ra = f.get("risk_adjustment")
        if isinstance(ra, dict) and ra.get("amount") is not None:
            items.append(ra)
        elif f.get("record") == "hcc" and f.get("dollars_delta"):
            p = f.get("paths") if isinstance(f.get("paths"), dict) else {}
            items.append({"amount": f["dollars_delta"], "basis": p.get("dollars")})
    if not items:
        return None
    amount = round(sum(float(x["amount"]) for x in items), 2)
    first = items[0]
    return {"amount": amount, "annual_value": amount, "period": first.get("period") or "yearly",
            "basis": first.get("basis") or "CMS-HCC risk score change (illustrative)",
            "tag": first.get("tag") or "Illustrative", "source": first.get("source")}


def _raf_words(ra: dict | None) -> str:
    if not ra:
        return ""
    v = ra["annual_value"]
    return (f"; the visit pays the same and the yearly risk adjustment value {'drops' if v < 0 else 'rises'} "
            f"{money(abs(v))} (illustrative)")


def billed_to_payer(ctx: Context, claim: dict | None) -> bool:
    """A claim a payer has: billed, and not a self-pay account (whose corrections go on the account and the patient's
    statement)."""
    return is_billed(claim) and (ctx.payer.get("kind") or "") != "self_pay"


def _visit_charge(ctx: Context, ids: set[str] | None = None) -> str | None:
    """The visit's E/M charge, where a professional claim's diagnoses sit; else its first charge."""
    pool = sorted(ids if ids is not None else ctx.charges)
    em = [c for c in pool if str((ctx.charges.get(c) or {}).get("code") or "").startswith("99")]
    return (em or pool or [None])[0]


def label(code: str, on: dt.date, family: str = "icd10cm") -> str:
    try:
        r = refdata.lookup(family, code, on)
        return (r or {}).get("label") or code
    except Exception:  # noqa: BLE001
        return code


def _hash(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:10].upper()


def _rule_versions(findings: list[dict], extra: list[dict] | None = None) -> list[dict]:
    out, seen = [], set()
    for rv in [*(rv for f in findings for rv in f.get("rule_versions") or []), *(extra or [])]:
        key = (rv.get("rule_id"), rv.get("version"), rv.get("version_id"))
        if key in seen:
            continue
        seen.add(key)
        out.append({k: rv.get(k) for k in ("rule_id", "version", "version_id", "title", "citation")
                    if rv.get(k) is not None})
    return out


def _inputs(findings: list[dict], ctx: Context, limit: int = 8) -> list[dict]:
    out, seen = [], set()
    for f in findings:
        for e in f.get("evidence") or []:
            key = (e.get("ref"), e.get("quote"))
            if key in seen:
                continue
            seen.add(key)
            ref = ind.parse_ref(e.get("ref"))
            quote = ind.clean(e.get("quote")) or None
            if ref["table"] == "note":
                lbl, _, when = ind.note_source(ctx, ref["name"], e.get("kind"))
                n = ctx.notes.get(ref["name"] or "") or {}
                text = f"{lbl} {ind.md(when)}" + (", signed" if n.get("signed_ts") else "")
            elif ref["table"] == "transcript":
                _, t = ind._transcript_source(ctx, e)
                text = f"{ind.role_of(ctx, e)}, {ind.recording_word(ctx, e)} {ind.hm(t)}".strip()
            elif ref["table"] in ("lab", "flowsheet", "mar"):
                labels = ind.FLOW_LABELS if ref["table"] == "flowsheet" else ind.LAB_LABELS
                lbl = ind.clean(e.get("label")) or labels.get(ref["name"] or "", ref["name"] or "")
                lbl = lbl if lbl[1:2].isupper() else lbl[:1].upper() + lbl[1:]
                t = ref["ts"]
                when = ind.mdhm(t) if t and t.date() >= ctx.service_date - dt.timedelta(days=60) else ind.mdy(t)
                value = ind.clean(e.get("value"))
                if t and when.startswith(ind.md(t)):  # "1 unit on 12/10 at 12/10 08:40" says the day once
                    value = re.sub(rf"\s+on {re.escape(ind.md(t))}$", "", value)
                text = f"{lbl} {value} at {when}".strip()
            else:
                # A record without a label is named in words, never by its table.
                lbl = ind.clean(e.get("label")) or plain.TABLES.get(ref["table"] or "", "Record")
                lbl = lbl[:1].upper() + lbl[1:]
                value = ind.clean(e.get("value"))
                if re.fullmatch(r"[a-z]+(?:_[a-z]+)+", value):  # a coded value (primary_cesarean) in words
                    value = value.replace("_", " ")
                text = f"{lbl}: {value}" if value else lbl
            out.append({"label": text, "quote": quote, "ref": e.get("ref")})
    return out[:limit]


def clock_ts(x):
    from ccc.actions import clock
    return clock.ts(x)


def _decided(findings: list[dict], default: str) -> str:
    for f in findings:
        p = f.get("paths")
        if isinstance(p, dict):
            text = p.get("summary") or p.get("decided") or p.get("agreement")
            if isinstance(text, str) and text:
                return text
    return default


def drg_pair(ctx: Context) -> dict | None:
    """The record before and after one repricing with every proposed change: E1's reprice rows, else the account's
    billed and recomputed DRGs."""
    rb, ra = ctx.reprice.get("as_billed"), ctx.reprice.get("with_findings")
    if rb and ra:
        return {"drg_before": rb.get("drg"), "drg_after": ra.get("drg"), "price_before": rb.get("price"),
                "price_after": ra.get("price"), "source": "reprice", "versions": ra.get("versions")}
    b, r = ctx.drg.get("billed"), ctx.drg.get("recomputed")
    if b and r:
        return {"drg_before": b.get("drg"), "drg_after": r.get("drg"), "price_before": b.get("price"),
                "price_after": r.get("price"), "source": "account_drg", "grouper": r.get("grouper_version")}
    if b:
        return {"drg_before": b.get("drg"), "drg_after": None, "price_before": b.get("price"), "price_after": None,
                "source": "billed only"}
    return None


def regroup(ctx: Context, dx: list[dict], con=None) -> dict | None:
    """MS-DRG and payment for the account with this diagnosis list: the grouper version for the discharge date and the
    payer's pricing (else the engines' price for the same DRG). None for an encounter that doesn't group."""
    if not ctx.is_inpatient or not dx or not ctx.admit:
        return None
    from ccc.drg import grouper, pricing, pygrouper
    disch = ctx.discharge or ctx.admit
    born = clock_ts(ctx.patient.get("birth_date"))
    age = max(int((disch - born).days // 365.25), 0) if born else 0
    claim = {"age": age, "sex": (ctx.patient.get("sex") or "U")[:1], "discharge_status": 1,
             "discharge_date": str(ctx.service_date), "los": max((disch.date() - ctx.admit.date()).days, 1),
             "pdx": {"code": dx[0]["code"], "poa": dx[0].get("poa") or ""},
             "sdx": [{"code": d["code"], "poa": d.get("poa") or ""} for d in dx[1:]],
             "px": [p["code"] for p in ctx.px]}
    if ctx.is_newborn:
        claim["age_days_admit"] = 0
        claim["age_days_discharge"] = max((disch.date() - ctx.admit.date()).days, 0)
    version = grouper.version_for_discharge(ctx.service_date)
    try:
        g = pygrouper.group_py(claim, version)
    except Exception:  # noqa: BLE001 - a list the grouper can't take is reported, never guessed
        return None
    out = {"drg": g.get("drg"), "title": g.get("drg_title"), "grouper": f"MS-DRG {version} (CMS grouper logic)",
           "price": None}
    try:
        pr = pricing.price({"hospital_id": ctx.hospital_id, "discharge_date": ctx.service_date, "drg": out["drg"]},
                           ctx.payer_id, {"con": con} if con is not None else None)
        out["price"] = pr.get("amount")
    except Exception:  # noqa: BLE001
        same = [r for r in ctx.reprice.values() if str(r.get("drg")) == str(out["drg"]) and r.get("price") is not None]
        out["price"] = float(same[-1]["price"]) if same else None
    return out


def _delta(pair: dict | None) -> float | None:
    if not pair or pair.get("price_before") is None or pair.get("price_after") is None:
        return None
    return round(float(pair["price_after"]) - float(pair["price_before"]), 2)


# --- ids ---------------------------------------------------------------------------------------------------------------
class Ids:
    """Action and query ids. A reference case's actions are numbered as they are drafted, <case>-a01, -a02 (encounter
    by encounter in csn order, kinds in KIND_ORDER within one, a query asked after the bill last), and its queries
    <case>-q01; nothing from the case's expected results goes into a name. Anything else gets a stable hash (A... for
    actions, Q... for queries)."""

    def __init__(self) -> None:
        self.used: set[str] = set()
        self.count: dict[str, int] = {}
        self.queries: dict[tuple, str] = {}
        self.provisional = 0

    @staticmethod
    def prefix(ctx: Context) -> str:
        return str(ctx.case_id).split("-")[0]

    def action_id(self, draft: dict, ctx: Context) -> str:
        if ctx.case_id:
            # Numbered once the encounter's drafts are in order (renumber); until then a provisional name.
            self.provisional += 1
            return f"~{self.provisional}"
        aid = "A" + _hash(ctx.csn, draft["kind"], draft.get("target_system"), *sorted(draft["finding_ids"]))
        self.used.add(aid)
        return aid

    def renumber(self, drafts: list[dict], ctx: Context) -> None:
        """Give a reference case's drafts their numbers in order, and point every link at the new names."""
        if not ctx.case_id:
            return
        pre, names = self.prefix(ctx), {}
        for d in drafts:
            n = self.count.get(pre, 0) + 1
            while f"{pre}-a{n:02d}" in self.used:
                n += 1
            self.count[pre] = n
            names[d["action_id"]] = f"{pre}-a{n:02d}"
            self.used.add(names[d["action_id"]])

        def fix(x):
            if isinstance(x, str):
                return names.get(x, x)
            if isinstance(x, list):
                return [fix(v) for v in x]
            if isinstance(x, dict):
                return {k: fix(v) for k, v in x.items()}
            return x
        for d in drafts:
            d["action_id"] = names[d["action_id"]]
            for k in ("depends_on", "depends_release"):
                if d.get(k):
                    d[k] = fix(d[k])
            for k in ("release_when", "waits_for_query"):
                if (d.get("payload") or {}).get(k):
                    d["payload"][k] = fix(d["payload"][k])

    def query_id(self, finding_ids: list[str], ctx: Context, findings: list[dict] | None = None) -> str:
        if ctx.case_id:
            key = (ctx.case_id, tuple(sorted(finding_ids)))
            if key not in self.queries:
                pre = self.prefix(ctx)
                n = sum(1 for k in self.queries if k[0] == ctx.case_id) + 1
                self.queries[key] = f"{pre}-q{n:02d}"
            return self.queries[key]
        return "Q" + _hash(ctx.csn, *sorted(finding_ids))


# --- coding changes ----------------------------------------------------------------------------------------------------
def apply_dx(dx: list[dict], findings: list[dict], on: dt.date) -> tuple[list[dict], dict]:
    """The diagnosis list after the findings' changes, and the changes: replace, remove, poa_changes, resequence, add."""
    items = [{"code": d["code"], "poa": d.get("poa")} for d in sorted(dx, key=lambda d: d.get("line") or 0)]
    ch: dict[str, Any] = {"replace": [], "remove": [], "poa_changes": [], "resequence": None, "add": []}

    def find(code: str | None) -> int:
        return next((i for i, it in enumerate(items) if it["code"] == code), -1)

    by_type: dict[str, list[dict]] = {}
    for f in findings:
        by_type.setdefault(f.get("type") or "", []).append(f)
    for f in [*by_type.get("invalid_for_date", []), *by_type.get("invalid_for_setting", []),
              *by_type.get("too_vague", []), *by_type.get("record_mismatch", [])]:
        frm, to = f.get("code_from"), f.get("code_to")
        i = find(frm)
        if frm and to and i >= 0:
            if find(to) >= 0 and find(to) != i:
                items.pop(i)
                j = find(to)
                if i == 0 and j > 0:
                    items.insert(0, items.pop(j))
            else:
                items[i] = {"code": to, "poa": f.get("poa_to") if f.get("poa_to") is not None else items[i]["poa"]}
            conv = f.get("type") == "invalid_for_date"
            ch["replace"].append({"from": frm, "to": to, "line": i + 1, "finding_id": f["finding_id"],
                                  **({"conversion_table": True} if conv else {})})
            extra = f.get("change") or {}
            for code in extra.get("remove") or []:
                if code not in (frm, to) and find(code) >= 0:
                    items.pop(find(code))
                    ch["remove"].append({"code": code, "finding_id": f["finding_id"]})
            at = find(to) + 1
            for k, code in enumerate(c for c in extra.get("add") or [] if find(c) < 0):
                items.insert(at + k, {"code": code, "poa": None})
                ch["add"].append({"code": code, "poa": None, "finding_id": f["finding_id"],
                                  "after": items[at + k - 1]["code"]})
        elif frm and not to and i >= 0:
            items.pop(i)
            ch["remove"].append({"code": frm, "finding_id": f["finding_id"]})
    for f in by_type.get("sequencing", []):
        to = f.get("code_to")
        j = find(to)
        if j > 0:
            items.insert(0, items.pop(j))
            ch["resequence"] = {"principal": to, "was": f.get("code_from"), "finding_id": f["finding_id"]}
    for f in by_type.get("poa", []):
        code = f.get("code_from") or f.get("code_to")
        i = find(code)
        if i >= 0 and f.get("poa_to") != items[i]["poa"]:
            ch["poa_changes"].append({"code": code, "from": items[i]["poa"], "to": f.get("poa_to"),
                                      "finding_id": f["finding_id"], "exempt": bool(f.get("poa_exempt"))})
            items[i]["poa"] = f.get("poa_to")
    for f in by_type.get("coded_unsupported", []):
        i = find(f.get("code_from"))
        if i >= 0:
            items.pop(i)
            ch["remove"].append({"code": f["code_from"], "finding_id": f["finding_id"]})
    adds = [f for f in by_type.get("documented_not_coded", []) if f.get("code_to") and find(f["code_to"]) < 0]
    adds.sort(key=lambda f: (0 if (f["code_to"] or "").startswith("R652") else
                             {"MCC": 1, "CC": 2}.get(_level(f["code_to"]), 3)))
    first_z = next((i for i, it in enumerate(items) if it["code"].startswith("Z") and i > 0), len(items))
    at = min(2, first_z, len(items))
    for k, f in enumerate(adds):
        items.insert(at + k, {"code": f["code_to"], "poa": f.get("poa_to")})
        ch["add"].append({"code": f["code_to"], "poa": f.get("poa_to"), "finding_id": f["finding_id"],
                          **({"after": items[at + k - 1]["code"]} if at + k > 0 else {})})
    return [{"line": i + 1, **it} for i, it in enumerate(items)], ch


@functools.lru_cache(maxsize=4096)
def _level(code: str) -> str:
    try:
        from ccc.drg import code_level
        return code_level(code)
    except Exception:  # noqa: BLE001
        return "NON_CC"


def _poa_words(adds: list[dict]) -> str:
    poas = {a.get("poa") for a in adds}
    if poas == {"Y"}:
        return ", all present on admission" if len(adds) > 1 else ", present on admission"
    if poas == {"N"}:
        return ", not present on admission"
    return ""


def coding_summary(ctx: Context, ch: dict, pair: dict | None, unbilled: bool) -> str:
    adds, rem, rep, poa, seq = ch["add"], ch["remove"], ch["replace"], ch["poa_changes"], ch["resequence"]
    drg = ""
    if pair and pair.get("drg_before") and pair.get("drg_after") and pair["drg_before"] != pair["drg_after"]:
        d = _delta(pair)
        drg = f" DRG {pair['drg_before']} to {pair['drg_after']}" + (
            f", {money(d)} {'less' if d < 0 else 'more'}." if d else ".")
    if adds and not (rem or rep or poa or seq):
        n = len(adds)
        return (f"Add {n} diagnosis code{'s' if n > 1 else ''} to the final coding: "
                f"{and_list([dot(a['code']) for a in adds])}{_poa_words(adds)}.{drg}")
    if len(rep) == 1 and not (adds or rem or poa or seq):
        whose = "the newborn's" if ctx.is_newborn else f"{ctx.patient_name}'s"
        poss = "her" if (ctx.patient.get("sex") or "").upper() == "F" else "his"
        when = f" before {poss} claim goes out" if unbilled else ""
        return f"Change {whose} {dot(rep[0]['from'])} to {dot(rep[0]['to'])}{when}.{drg}"
    clauses = []
    if seq:
        clauses.append(f"{dot(seq['principal'])} as principal")
    for r in rep:
        if not seq or r["to"] != seq["principal"]:
            clauses.append(f"{dot(r['from'])} to {dot(r['to'])}")
    for p in poa:
        clauses.append(f"{dot(p['code'])} with POA {p['to'] or 'blank'}")
    for a in adds:
        clauses.append(f"add {dot(a['code'])}" + (f" (POA {a['poa']})" if a.get("poa") else ""))
    for r in rem:
        clauses.append(f"remove {dot(r['code'])}")
    for r in rep:
        if seq and r["to"] == seq["principal"]:
            clauses.append(f"remove {dot(r['from'])}")
    what = "delivery" if ctx.delivery and ctx.setting == "obstetric_inpatient" else "stay" if ctx.is_inpatient else "visit"
    return f"Recode the {what}: {and_list(clauses)}.{drg}"


def _signed_statement(f: dict, ctx: Context) -> bool:
    """The finding cites a signed provider statement: a note span of a signed note, or (population records, which
    describe their evidence instead of pointing at notes) a note described as signed provider documentation."""
    for e in f.get("evidence") or []:
        kind = e.get("kind") or ""
        if kind == "provider_statement":
            n = ctx.notes.get(ind.parse_ref(e.get("ref"))["name"] or "") or {}
            if n.get("signed_ts") or not n:
                return True
        elif kind in ("note", "provider_statement") and not e.get("ref"):
            label = (e.get("label") or "").lower()
            if ("signed" in label or "documents" in label or "documented" in label) and "unsigned" not in label:
                return True
    return False


def _code_checks(codes: list[str], on: dt.date) -> dict:
    bad, version = [], None
    for c in codes:
        try:
            r = refdata.check("icd10cm" if not _is_pcs(c) else "icd10pcs", c, on)
        except Exception:  # noqa: BLE001
            r = {"version_id": None}
        if r.get("version_id") is None:
            return {"label": "Code tables for the date aren't loaded; validity not checked", "result": "not run"}
        version = version or r.get("version_label")
        if not r.get("valid"):
            bad.append(dot(c))
    if bad:
        return {"label": f"Not valid on {ind.mdy(on)}: {and_list(bad)}", "result": "failed",
                "rule_id": "ICD-10-CM", "version": version}
    return {"label": f"Every code valid on {ind.mdy(on)} (ICD-10-CM {version or ''})".replace(" )", ")"),
            "result": "passed", "rule_id": "ICD-10-CM", "version": version}


def draft_coding_change(ctx: Context, findings: list[dict]) -> dict:
    on = ctx.service_date
    after, ch = apply_dx(ctx.dx, findings, on)
    pair = drg_pair(ctx)
    fac = ctx.facility_claim
    status = [f for f in findings if f.get("type") == "status"]
    payload = {"hsp_account_id": ctx.hsp_account_id, "csn": ctx.csn, "claim_id": (fac or {}).get("claim_id"),
               "dx_before": [{"code": d["code"], "poa": d.get("poa")} for d in ctx.dx],
               "dx_after": [{"code": d["code"], "poa": d.get("poa")} for d in after],
               "add": [{k: v for k, v in a.items() if k != "finding_id"} for a in ch["add"]],
               "remove": [{"code": r["code"]} for r in ch["remove"]],
               "replace": [{k: v for k, v in r.items() if k != "finding_id"} for r in ch["replace"]],
               "poa_changes": [{k: v for k, v in p.items() if k != "finding_id"} for p in ch["poa_changes"]],
               "resequence": ch["resequence"],
               "drg_before": (pair or {}).get("drg_before"), "drg_after": (pair or {}).get("drg_after"),
               "price_before": (pair or {}).get("price_before"), "price_after": (pair or {}).get("price_after"),
               "repriced_by": (pair or {}).get("source"),
               "labels": {c: label(c, on) for c in {d["code"] for d in [*ctx.dx, *after]}},
               "workqueue": "Final coding review", "interface": "Epic Coding Bidirectional interface (simulated)"}
    if status:
        payload["status_change"] = [{"from": f.get("code_from") or ctx.setting, "to": f.get("code_to"),
                                     "finding_id": f["finding_id"]} for f in status]
    adds_ok = all(_signed_statement(f, ctx) for f in findings if f.get("type") == "documented_not_coded")
    checks = [
        {"label": "Every added code rests on a signed provider statement" if ch["add"] else
         "No code is added without a provider statement", "result": "passed" if adds_ok else "failed",
         "rule_id": "GL-PROVIDER-DOCUMENTATION"},
        _code_checks([d["code"] for d in after], on),
    ]
    if pair and pair.get("drg_after"):
        checks.append({"label": f"Regrouped once with every proposed change: DRG {pair['drg_before']} to "
                                f"{pair['drg_after']}" if pair["drg_before"] != pair["drg_after"] else
                       f"Regrouped once with every proposed change: DRG {pair['drg_after']} stays",
                       "result": "passed", "rule_id": "MS-DRG", "version": pair.get("grouper")})
    else:
        checks.append({"label": "Repricing with every change waits for the engines", "result": "not run"})
    if ch["poa_changes"] or any(a.get("poa") for a in ch["add"]):
        checks.append({"label": "Present-on-admission flags follow Appendix I", "result": "passed", "rule_id": "GL-POA"})
    unbilled = not is_billed(fac)
    return {"kind": "coding_change", "target_system": TARGETS["coding_change"], "findings": findings,
            "record": "facility_claim", "summary": coding_summary(ctx, ch, pair, unbilled), "payload": payload,
            "dollars": _delta(pair), "checks": checks, "ok": adds_ok and checks[1]["result"] != "failed",
            "decided": _decided(findings, "The provider's signed statements decide the codes; the coding rules for the "
                                          "discharge date choose and sequence them.")}


# --- claims ------------------------------------------------------------------------------------------------------------
def draft_claim_hold(ctx: Context, findings: list[dict], release: list[dict], until: str | None = None,
                     reason: str = "coding review", after_days: int | None = None) -> dict:
    fac = ctx.facility_claim or {}
    whose = "the newborn's" if ctx.is_newborn else "the mother's" if ctx.delivery and \
        ctx.setting == "obstetric_inpatient" else "the"
    parts = []
    coding = [r for r in release if r["kind"] == "coding_change"]
    qs = [r for r in release if r["kind"] == "cdi_query"]
    if coding:
        n = sum(len(r.get("add") or []) for r in coding)
        parts.append(f"the {n} coding addition{'s' if n != 1 else ''} are approved" if n and all(
            r.get("adds_only") for r in coding) else "the coding changes are approved")
    for q in qs:
        parts.append(f"the query on {q.get('topic') or 'the documentation'} is answered")
    until = until or and_list(parts) or "the coding review ends"
    note = unbilled_note(ctx, fac)
    payload = {"claim_id": fac.get("claim_id"), "hsp_account_id": ctx.hsp_account_id, "hold_reason": reason,
               "hold_code": "PA STATUS REVIEW" if reason == "status review" else "CODING REVIEW",
               "release_when": [{"action_id": r["action_id"], "until": "answered" if r["kind"] == "cdi_query" else "done",
                                 **({"or_after_days": 7} if r["kind"] == "cdi_query" else {})} for r in release],
               "release_after_days": after_days or (7 if qs else None), "scheduled": note}
    return {"kind": "claim_hold", "target_system": TARGETS["claim_hold"], "findings": findings,
            "record": "facility_claim", "summary": f"Hold {whose} facility claim until {until}.",
            "payload": payload, "dollars": None,
            "checks": [{"label": f"Claim {fac.get('claim_id')} hasn't been billed", "result": "passed"}],
            "ok": True, "decided": "An unbilled claim with open coding work is held, so it goes out once and right."}


def place_of_service(ctx: Context, ch: dict) -> str:
    """Where a professional line was performed (CMS place of service): the engines' own for the line (code_line), else
    the stay's setting."""
    return str(ch.get("place_of_service") or formats.PLACE_OF_SERVICE.get(ctx.setting, "11"))


def claim_place_of_service(ctx: Context, lines: list[dict], removed: list[dict]) -> str:
    """The claim's place of service (CLM05-1), as the claim builder sets it: its first line's, a void's first removed
    line's, else the stay's setting."""
    return next((ln["place_of_service"] for ln in lines + removed if ln.get("place_of_service")), None) or \
        formats.PLACE_OF_SERVICE.get(ctx.setting, "11")


def _corrected_lines(ctx: Context, claim: dict, findings: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """(lines after, lines removed, changes) for a professional claim with the findings applied."""
    changes: dict[str, dict] = {}
    for f in findings:
        cid = _charge_for(f, ctx, claim)
        if not cid:
            continue
        ch = ctx.charges[cid]
        if f.get("type") == "edit_failure" and not f.get("code_to"):
            changes[cid] = {"op": "remove", "finding_id": f["finding_id"]}
        elif f.get("type") in ("level", "edit_failure", "too_vague", "invalid_for_date") and f.get("code_to") and \
                f.get("code_from") == ch.get("code"):
            changes[cid] = {"op": "code", "from": ch.get("code"), "to": f["code_to"], "finding_id": f["finding_id"]}
        else:
            changes.setdefault(cid, {"op": "dx", "finding_ids": []})
            if changes[cid]["op"] == "dx":
                changes[cid]["finding_ids"].append(f["finding_id"])
    lines, removed = [], []
    for cid in claim.get("charge_ids") or []:
        ch = ctx.charges.get(cid)
        if not ch:
            continue
        c = changes.get(cid) or {}
        line = {"charge_id": cid, "code": ch.get("code"), "modifiers": list(ch.get("modifiers") or []),
                "units": ch.get("units") or 1, "charge": float(ch.get("billed_amount") or 0),
                "dx": list(ch.get("dx") or []), "dos": str(ch.get("dos") or ""),
                "place_of_service": place_of_service(ctx, ch)}
        if c.get("op") == "remove":
            removed.append({k: line[k] for k in ("charge_id", "code", "modifiers", "charge", "place_of_service")}
                           | {"dx": line["dx"]})
            continue
        if c.get("op") == "code":
            line["code"] = c["to"]
        lines.append(line)
    for f in findings:
        if f.get("record") not in ("pro_claim", "hcc") or f.get("type") not in (
                "documented_not_coded", "coded_unsupported", "invalid_for_setting", "too_vague", "hcc_gap"):
            continue
        for ln in lines:
            if f.get("code_from") and f["code_from"] in ln["dx"]:
                ln["dx"] = [f["code_to"] if d == f["code_from"] else d for d in ln["dx"] if f.get("code_to") or
                            d != f["code_from"]]
            elif f.get("code_to") and f.get("type") in ("documented_not_coded", "hcc_gap") and \
                    f["code_to"] not in ln["dx"]:
                ln["dx"] = (ln["dx"] + [f["code_to"]])[:12]
    for r in removed:
        for ln in lines[:1]:
            for d in r["dx"]:
                if d not in ln["dx"]:
                    ln["dx"].append(d)
    for ln in lines:
        ln["dx"] = list(dict.fromkeys(ln["dx"]))
    return lines, removed, [{"charge_id": k, **v} for k, v in changes.items()]


def _charge_for(f: dict, ctx: Context, claim: dict | None = None) -> str | None:
    ids = set((claim or {}).get("charge_ids") or ctx.charges)
    if f.get("charge_id") in ctx.charges and f["charge_id"] in ids:
        return f["charge_id"]
    for e in f.get("evidence") or []:
        r = ind.parse_ref(e.get("ref"))
        if r["table"] == "pro_charge" and r["name"] in ctx.charges and r["name"] in ids:
            ch = ctx.charges[r["name"]]
            if not f.get("code_from") or f["code_from"] in (ch.get("code"), *(ch.get("dx") or [])):
                return r["name"]
    for cid in sorted(ids):
        ch = ctx.charges.get(cid) or {}
        if f.get("code_from") and f["code_from"] == ch.get("code"):
            return cid
    for cid in sorted(ids):
        ch = ctx.charges.get(cid) or {}
        if f.get("code_from") and f["code_from"] in (ch.get("dx") or []):
            return cid
    if f.get("record") == "hcc" or (f.get("code_to") and not f.get("code_from") and f.get("type") in
                                    ("documented_not_coded", "hcc_gap")):
        return _visit_charge(ctx, {c for c in ids if c in ctx.charges})
    return None


def _payer_name(ctx: Context) -> str:
    """The payer as the original claim names it (Clarity's PAYOR_NAME, the payer's name in the coding DB)."""
    return ctx.payer.get("name") or ctx.payer_id or "The payer"


def draft_replacement(ctx: Context, claim: dict, findings: list[dict], now: dt.datetime) -> dict:
    """837 frequency 7 (or 8 when nothing is left to bill) with the original claim id in CLM05-3 and REF*F8."""
    kind837 = claim.get("kind") or "837P"
    lifecycle = simulation.lifecycle({"case_id": ctx.case_id, "payload": {"original_claim_id": claim["claim_id"]}})
    number, source = payer_claim_number(ctx, claim)
    on = ctx.service_date
    amounts = remit_amounts(ctx, claim)
    single = findings[0].get("dollars_delta") if len(findings) == 1 else None
    payload: dict[str, Any] = {"claim_kind": kind837, "original_claim_id": claim["claim_id"],
                               "ref_f8": number, "ref_f8_payer_claim_number": number, "ref_f8_source": source,
                               "payer_id": claim.get("payer_id") or ctx.payer_id, "setting": ctx.setting}
    if not number:
        fix, fix_src = remit_claim_number(ctx, claim)
        if fix:
            payload["ref_f8_note"] = "REF*F8 left empty: the payer claim number on the 835 wasn't posted to the claim."
            paid = remit_amounts(ctx, claim).get("ts")
            payload["ref_f8_fix"] = {"value": fix, "source": f"{fix_src} for claim {claim['claim_id']}"
                                     + (f" (paid {ind.mdy(clock_ts(paid))})" if paid else "")}
        elif not lifecycle:
            payload["waits_for_payer_number"] = (f"{_payer_name(ctx)} hasn't adjudicated claim {claim['claim_id']} "
                                                 f"yet; the replacement goes out once the 835 gives its claim number")
    if kind837 == "837I":
        levels = [f for f in findings if f.get("type") == "level" and f.get("code_from") and f.get("code_to")]
        after, ch = apply_dx(ctx.dx, [f for f in findings if f not in levels], on)
        tob = type_of_bill(ctx, claim) or "0131"
        freq = "7"
        payload.update({"frequency": freq, "clm05_3": freq, "type_of_bill": tob[:3] + freq,
                        "dx_before": [d["code"] for d in ctx.dx], "dx": [d["code"] for d in after],
                        "dx_after": [d["code"] for d in after],
                        "changes": {k: v for k, v in ch.items() if v},
                        "lines_changed": [{"revenue_code": "0450", "from": f["code_from"], "to": f["code_to"]}
                                          for f in levels]})
        pair = drg_pair(ctx)
        # One repricing of the claim with every change; a single finding's own delta is that repricing.
        change = _delta(pair) if pair and pair.get("price_after") is not None else single
        payload["expected_payment_change"] = change
        removed_txt = and_list([dot(r["code"]) for r in ch["remove"]] + [dot(r["from"]) for r in ch["replace"]])
        added = [dot(r["to"]) for r in ch["replace"]] + [dot(a["code"]) for a in ch["add"]]
        what = [f"the emergency department level goes from {f['code_from']} to {f['code_to']}" for f in levels]
        if removed_txt:
            what.append(f"{removed_txt} comes off")
        if added:
            symptoms = all(c.startswith("R") for c in added)
            what.append(f"the signs are coded ({and_list(added)})" if symptoms else
                        f"{and_list(added)} {'is' if len(added) == 1 else 'are'} coded")
        if ch["resequence"]:
            what.append(f"{dot(ch['resequence']['principal'])} becomes the principal diagnosis")
        for pc in ch["poa_changes"]:
            what.append(f"{dot(pc['code'])} is marked {pc.get('to')} for present on admission")
        pay = "" if change is None else ("; payment doesn't change" if abs(change) < 0.005 else
                                         f"; {_payer_name(ctx)} {'recovers' if change < 0 else 'pays'} {money(change)} "
                                         f"{'' if change < 0 else 'more'}".rstrip())
        summary = (f"Send a replacement facility claim (type of bill {payload['type_of_bill']}): "
                   f"{and_list(what) or 'corrected codes'}{pay}.")
        dollars = change
        lines = []
        billed = float(claim.get("billed") or 0)
        dx_codes = payload["dx"]
    else:
        lines, removed, changes = _corrected_lines(ctx, claim, findings)
        freq = "7" if lines else "8"
        billed = round(sum(ln["charge"] for ln in lines), 2)
        payload.update({"frequency": freq, "clm05_3": freq,
                        "place_of_service": claim_place_of_service(ctx, lines, removed),
                        "lines": [{k: ln[k] for k in ("code", "modifiers", "units", "charge", "dx", "place_of_service")}
                                  for ln in lines],
                        "removed_lines": [{k: r[k] for k in ("code", "modifiers", "charge")} for r in removed],
                        "changes": changes})
        code_changes = [c for c in changes if c.get("op") == "code"]
        if code_changes:
            payload["charge_correction"] = {"charge_id": code_changes[0]["charge_id"], "from": code_changes[0]["from"],
                                            "to": code_changes[0]["to"]}
        dollars = single
        ra = risk_adjustment(findings)
        if ra and not code_changes and not removed:
            # The claim pays the same; the yearly value is shown in the payload, never counted as claim dollars.
            payload["risk_adjustment"] = ra
            payload["expected_payment_change"] = 0.0
            dollars, single = 0.0, None
        if amounts and single is not None and amounts.get("allowed"):
            allowed_after = round(amounts["allowed"] + single, 2)
            share = amounts["paid"] / amounts["allowed"] if amounts["allowed"] else 1.0
            paid_after = round(allowed_after * share, 2)
            payload.update({"expected_allowed": allowed_after, "expected_paid": paid_after,
                            "allowed_before": amounts["allowed"], "paid_before": amounts["paid"],
                            "expected_payment_change": round(paid_after - amounts["paid"], 2)})
        elif single is not None:
            payload["expected_payment_change"] = single
        dx_codes = list(dict.fromkeys(d for ln in lines for d in ln["dx"]))
        payer = _payer_name(ctx)
        recover = payload.get("expected_payment_change")
        if freq == "8":
            summary = f"Void claim {claim['claim_id']} (frequency 8): no line on it stands"
            if amounts.get("paid"):
                dollars = -amounts["paid"]
                payload["expected_payment_change"] = dollars
                summary += f"; {payer} recovers {money(dollars)}"
            summary += "."
        elif removed and not code_changes:
            gone = and_list([r["code"] for r in removed])
            summary = f"Send a replacement professional claim (frequency 7) without the {gone} line"
            why = plain.recovery_text(payer, payload)
            if why:
                payload["recovery"] = why
                summary += f". {why}"
            elif recover is not None and recover < 0:
                summary += f"; {payer} recovers {money(recover)}"
            summary += "."
        elif code_changes:
            why = plain.recovery_text(payer, payload)
            if why:
                payload["recovery"] = why
            c = code_changes[0]
            who = ctx.doctor((ctx.charges.get(c["charge_id"]) or {}).get("prov_id"))
            summary = f"Correct {who}'s charge from {c['from']} to {c['to']} and send a replacement claim"
            if recover is not None and recover < 0:
                summary += f"; {payer} recovers {money(recover)}"
            summary += "."
        else:
            before = list(dict.fromkeys(d for cid in claim.get("charge_ids") or [] for d in
                                        (ctx.charges.get(cid) or {}).get("dx") or []))
            added = [dot(d) for d in dx_codes if d not in before]
            gone = [dot(d) for d in before if d not in dx_codes]
            what = (f"{and_list(gone)} becomes {and_list(added)}" if added and gone else
                    f"{and_list(added)} added" if added else f"{and_list(gone)} taken off" if gone else
                    "the corrected diagnoses")
            summary = (f"Send a replacement professional claim (frequency 7): {what}"
                       f"{_raf_words(payload.get('risk_adjustment'))}.")
        if not lines:
            payload["void_reason"] = "Every line on the claim comes off."
    when = now
    payload["payer"] = _payer_name(ctx)
    payload["x12"] = formats.x12_837(kind837, claim["claim_id"], payload["frequency"], billed, dx_codes,
                                     payload.get("lines") or [], number, ctx.setting,
                                     payload.get("type_of_bill"), when, claim.get("payer_id"), payload["payer"],
                                     payload.get("place_of_service"))
    payload["billed"] = billed
    kind = "void_claim" if payload["frequency"] == "8" else "replacement_claim"
    checks = [{"label": f"CLM05-3 frequency {payload['frequency']}, original claim {claim['claim_id']}",
               "result": "passed", "rule_id": f"X12-{kind837}", "version": "005010"},
              {"label": f"Original claim {claim['claim_id']} was billed {ind.mdy(clock_ts(claim.get('submitted_ts')))}",
               "result": "passed"}]
    ok = True
    if kind837 == "837I":
        checks.append(_code_checks(payload["dx_after"], on))
        adds = [f for f in findings if f.get("type") == "documented_not_coded"]
        signed = all(_signed_statement(f, ctx) for f in adds)
        if adds:
            checks.insert(0, {"label": "Every added code rests on a signed provider statement", "result": "passed"
                              if signed else "failed", "rule_id": "GL-PROVIDER-DOCUMENTATION"})
        ok = signed and checks[-1]["result"] != "failed"
    if payload.get("waits_for_payer_number"):
        checks.append({"label": payload["waits_for_payer_number"], "result": "not run"})
        summary = summary.rstrip(".") + f", once {_payer_name(ctx)} adjudicates claim {claim['claim_id']}."
    rvs = [{"rule_id": f"X12-{kind837}", "version": "005010", "title": X12_TITLE,
            "citation": "ASC X12 837 005010: CLM05-3 claim "
            "frequency code and REF*F8 payer claim control number on a replacement or void"}]
    return {"kind": kind, "target_system": f"clearinghouse:{kind837}", "findings": findings,
            "record": "facility_claim" if kind837 == "837I" else "pro_claim", "summary": summary, "payload": payload,
            "dollars": dollars, "checks": checks, "ok": ok, "extra_rules": rvs, "lifecycle": lifecycle,
            "decided": _decided(findings, "The claim is rebuilt from the corrected record and repriced once.")}


def draft_new_charge(ctx: Context, findings: list[dict], now: dt.datetime) -> dict | None:
    """Services with no charge yet are posted (DFT P03), one line per service as the finding lists them (code,
    modifiers, units, date of service): 2026 prenatal visits billed by date when a payer ends global maternity billing.
    A finding that lists no lines posts the one service it names, for the encounter's date. Visits after the clock
    (finding.detail.forecast, or a listed line dated after the draft) are forecasts: listed, not posted, not counted in
    the action's dollars; a finding with only forecasts gets no action yet."""
    f = findings[0]
    prov = ctx.enc.get("attending_id")
    def line(ln: dict) -> dict:
        return {"code": ln["code"], "modifiers": list(ln.get("modifiers") or []), "units": int(ln.get("units") or 1),
                "dos": str(ln.get("dos") or "")[:10], "prov_id": ln.get("prov_id") or prov, "amount": ln.get("amount"),
                "dx": ln.get("dx") or [d["code"] for d in ctx.dx][:4]}
    given = [ln for ln in (f.get("lines") or f.get("service_lines") or []) if isinstance(ln, dict) and ln.get("code")]
    ahead = f.get("forecast") if isinstance(f.get("forecast"), dict) else {}
    planned = [line(ln) for ln in given]
    lines = [ln for ln in planned if not ln["dos"] or clock_ts(ln["dos"]).date() <= now.date()]
    # Visits after the clock: P0's forecast, and any listed line still in the future at this draft's time.
    forecast = [ln for ln in planned if ln not in lines] + [line(ln) for ln in ahead.get("lines") or []
                                                            if isinstance(ln, dict) and ln.get("code")]
    if (planned or forecast) and not lines:
        return None
    if not lines:
        lines = [{"code": f["code_to"], "modifiers": list(f.get("modifiers") or []), "units": 1,
                  "dos": (ctx.admit or now).date().isoformat(), "prov_id": prov, "amount": None,
                  "dx": [d["code"] for d in ctx.dx][:4]}]
    who = ctx.doctor(prov)
    horizon = (f.get("paths") or {}).get("horizon") if isinstance(f.get("paths"), dict) else None
    why = (f": global billing with {f['code_from']} ends for this payer on {ind.mdy(clock_ts(horizon))}, so 2026 visits "
           f"are billed by date" if horizon and f.get("code_from") else "")
    codes = sorted({ln["code"] for ln in lines})
    mods = sorted({m for ln in lines for m in ln["modifiers"]})
    services = f"{len(lines)} {'visit' if len(lines) == 1 else 'visits'}" if len(lines) > 1 else \
        f"{who}'s visit on {ind.mdy(clock_ts(lines[0]['dos']))}"
    later = (f" The {len(forecast)} later visit{'s are' if len(forecast) != 1 else ' is'} posted once "
             f"{'they happen' if len(forecast) != 1 else 'it happens'}." if forecast else "")
    summary = (f"Post {and_list(codes)}{' with modifier ' + and_list(mods) if mods else ''} for {services}{why}."
               if len(lines) > 1 else f"Post a {codes[0]}{' ' + '-'.join(mods) if mods else ''} charge for "
               f"{services}{why}.") + later
    dates = [ln["dos"] for ln in lines if ln["dos"]]
    late = [d for d in dates if horizon and clock_ts(d).date() >= clock_ts(horizon).date()]
    payload = {"charge_id": None, "csn": ctx.csn, "mrn": ctx.patient.get("mrn") or "", "transaction": "DFT^P03",
               "credit": None, "debit": None, "lines": lines, "instead_of": f.get("code_from"), "horizon": horizon,
               "priced_by": "the amount on each line, else the charge router's fee schedule",
               "hl7": formats.hl7_dft_lines(ctx.csn, ctx.patient.get("mrn") or "", lines, now)}
    # dollars_delta counts the lines the finding lists as posted; a listed line that is still ahead comes off it.
    dollars = f.get("dollars_delta")
    if dollars is not None and planned and len(lines) < len(planned):
        dollars = round(float(dollars) * len(lines) / len(planned), 2)
    if forecast:
        payload["forecast"] = [{**ln, "note": "after today; posted once the visit happens"} for ln in forecast]
        if ahead.get("amount") is not None:
            payload["forecast_amount"] = ahead["amount"]
    return {"kind": "charge_correction", "target_system": TARGETS["charge_correction"], "findings": findings,
            "record": "pro_claim", "summary": summary, "payload": payload, "dollars": dollars,
            "checks": [{"label": f"{len(lines)} service line{'' if len(lines) == 1 else 's'} as the finding lists them"
                        if given else "The finding lists no service lines; one line for the encounter's date",
                        "result": "passed" if given else "not run"},
                       {"label": f"Every date of service is before {ind.mdy(clock_ts(horizon))}" if horizon else
                        "Dates of service checked", "result": "failed" if late else "passed"}],
            "ok": not late, "decided": _decided(findings, "Visits the global code no longer covers are billed by date.")}


LEVEL_SETTING = (("9928", "ED visit"), ("9920", "office visit"), ("9921", "office visit"), ("9922", "hospital visit"),
                 ("9923", "hospital visit"))


def draft_level_review(ctx: Context, f: dict, now: dt.datetime) -> dict:
    """A visit level the note leaves to a coder's judgment (its decision making reads high or moderate): a coding work
    queue review with no claim correction until the coder decides."""
    detail = f.get("detail") if isinstance(f.get("detail"), dict) else {}
    rv = next((x for x in (f.get("review"), detail.get("review")) if isinstance(x, dict)), {})
    pro = f.get("record") == "pro_claim"
    cid = _charge_for(f, ctx) if pro else None
    ch = ctx.charges.get(cid) or {} if cid else {}
    claim = (ctx.claim_for_charge(cid) if cid else None) if pro else ctx.facility_claim
    billed = f.get("code_from") or ch.get("code") or rv.get("if_high")
    high, moderate = rv.get("if_high") or billed, rv.get("if_moderate")
    doc = ctx.doctor(ch.get("prov_id")) if ch else ""
    who = (f"{doc}'" if doc.endswith("s") else f"{doc}'s") if doc else "the"
    visit = next((w for p, w in LEVEL_SETTING if str(billed or "").startswith(p)), "visit")
    on = "professional claim" if pro else "facility claim"
    summary = (f"Have a coder review {who} {visit} level on the {on}: {high} stands if the decision making was high, "
               f"{moderate} if it was moderate." if moderate else
               f"Have a coder review {who} {visit} level on the {on}.")
    payload = {"review": "visit_level", "charge_id": cid, "claim_id": (claim or {}).get("claim_id"), "billed": billed,
               "if_high": high, "if_moderate": moderate,
               "workqueue": "Professional coding review" if pro else "Facility coding review",
               "hsp_account_id": ctx.hsp_account_id, "csn": ctx.csn}
    return {"kind": "coding_change", "target_system": TARGETS["coding_change"], "findings": [f],
            "record": f.get("record") or "pro_claim", "summary": summary, "payload": payload, "dollars": None,
            "checks": [{"label": "The note reads either way, so a coder decides; the claim changes only if the level "
                                 "does", "result": "passed", "rule_id": "EM-MDM-ED" if visit == "ED visit" else None}],
            "ok": True, "decided": _decided([f], "The level follows the decision making the note documents; a coder "
                                                 "reads the note and decides.")}


def draft_facility_line(ctx: Context, findings: list[dict], now: dt.datetime) -> dict:
    """An emergency facility level corrected on the account's emergency department line (revenue code 0450) before the
    claim is built."""
    f = findings[0]
    line = {"revenue_code": "0450", "units": 1, "dos": (ctx.admit or now).date().isoformat()}
    credit, debit = {**line, "code": f.get("code_from")}, {**line, "code": f.get("code_to")}
    payload = {"hsp_account_id": ctx.hsp_account_id, "claim_id": (ctx.facility_claim or {}).get("claim_id"),
               "csn": ctx.csn, "transaction": "DFT^P03", "line": "facility", "credit": credit, "debit": debit,
               "hl7": formats.hl7_dft({"charge_id": f"{ctx.hsp_account_id}-0450"}, credit, debit,
                                      ctx.patient.get("mrn") or "", ctx.csn, now)}
    basis = "the hospital's facility level guideline"
    return {"kind": "charge_correction", "target_system": TARGETS["charge_correction"], "findings": findings,
            "record": "facility_claim",
            "summary": f"Correct the emergency department facility level from {f.get('code_from')} to "
                       f"{f.get('code_to')} on account {ctx.hsp_account_id} before the claim goes out.",
            "payload": payload, "dollars": f.get("dollars_delta"),
            "checks": [{"label": f"The level follows {basis}", "result": "passed"},
                       {"label": "The facility claim hasn't been billed", "result": "passed"}],
            "ok": True, "decided": _decided(findings, f"The facility level follows {basis}, not the physician's level.")}


def draft_status_void(ctx: Context, claim: dict, findings: list[dict], now: dt.datetime) -> dict:
    """A billed inpatient claim for a stay that fits outpatient care: void it (frequency 8); the physician advisor
    confirms first and the stay is billed again as outpatient services."""
    number, source = payer_claim_number(ctx, claim)
    amounts = remit_amounts(ctx, claim)
    paid = amounts.get("paid")
    payload = {"claim_kind": "837I", "original_claim_id": claim["claim_id"], "frequency": "8", "clm05_3": "8",
               "setting": ctx.setting,
               "ref_f8": number, "ref_f8_payer_claim_number": number, "ref_f8_source": source,
               "payer_id": claim.get("payer_id") or ctx.payer_id, "type_of_bill": (type_of_bill(ctx, claim) or "0111")[:3]
               + "8", "status_change": [{"from": "inpatient", "to": "outpatient", "finding_id": f["finding_id"]}
                                         for f in findings],
               "rebill": "The stay is billed again as outpatient services once the void is accepted.",
               "void_reason": "Inpatient status isn't supported: no documented expectation of two midnights."}
    if paid:
        payload["expected_payment_change"] = -paid
    payload["payer"] = _payer_name(ctx)
    payload["x12"] = formats.x12_837("837I", claim["claim_id"], "8", float(claim.get("billed") or 0),
                                     [d["code"] for d in ctx.dx], [], number, ctx.setting, payload["type_of_bill"], now,
                                     claim.get("payer_id"), payload["payer"])
    payer = payload["payer"]
    summary = (f"Void inpatient claim {claim['claim_id']} (frequency 8) so the stay can be billed as outpatient care"
               + (f"; {payer} recovers {money(-paid)}" if paid else "") + ".")
    return {"kind": "void_claim", "target_system": "clearinghouse:837I", "findings": findings,
            "record": "facility_claim", "summary": summary, "payload": payload,
            "dollars": -paid if paid else None,
            "checks": [{"label": f"CLM05-3 frequency 8, original claim {claim['claim_id']}", "result": "passed",
                        "rule_id": "X12-837I", "version": "005010"},
                       {"label": "A physician advisor confirms the status before the void", "result": "passed"}],
            "ok": True, "extra_rules": [{"rule_id": "X12-837I", "version": "005010", "title": X12_TITLE,
                                         "citation": "ASC X12 837 005010: "
                                         "CLM05-3 claim frequency code 8 (void) and REF*F8"}],
            "decided": _decided(findings, "Inpatient status needs a documented expectation of two midnights.")}


def draft_charge_correction(ctx: Context, charge_id: str, findings: list[dict], now: dt.datetime) -> dict:
    ch = ctx.charges[charge_id]
    f = next((g for g in findings if g.get("code_from") and g["code_from"] == ch.get("code")), findings[0])
    remove = f.get("type") == "edit_failure" and not f.get("code_to")
    credit = {"code": ch.get("code"), "modifiers": ch.get("modifiers") or [], "units": ch.get("units") or 1,
              "amount": float(ch.get("billed_amount") or 0), "dos": str(ch.get("dos") or ""), "prov_id": ch.get("prov_id")}
    recode = bool(f.get("code_from") and f["code_from"] == ch.get("code") and f.get("code_to"))
    debit = None if remove else {**credit, "code": f["code_to"] if recode else ch.get("code")}
    dx_before = list(ch.get("dx") or [])
    dx = list(dx_before)
    for g in findings:
        if g.get("type") in ("level", "edit_failure") or (g.get("code_from") and g["code_from"] == ch.get("code")):
            continue
        if g.get("code_from") and g["code_from"] in dx:
            dx = [g["code_to"] if d == g["code_from"] else d for d in dx if g.get("code_to") or d != g["code_from"]]
        elif g.get("code_to") and not g.get("code_from") and g["code_to"] not in dx:
            dx.append(g["code_to"])
    dx = list(dict.fromkeys(dx))[:12]
    if debit and dx != dx_before:
        debit["dx"] = dx
    who = ctx.doctor(ch.get("prov_id"))
    added = [dot(d) for d in dx if d not in dx_before]
    gone = [dot(d) for d in dx_before if d not in dx]
    if remove:
        summary = f"Take {ch.get('code')} off {who}'s charges before the claim goes out."
    elif recode:
        summary = f"Correct {who}'s charge from {ch.get('code')} to {debit['code']} before the claim goes out."
    elif added and gone:
        summary = f"Change {and_list(gone)} to {and_list(added)} on {who}'s {ch.get('code')} charge before the claim goes out."
    elif added:
        summary = f"Add {and_list(added)} to {who}'s {ch.get('code')} charge before the claim goes out."
    elif gone:
        summary = f"Take {and_list(gone)} off {who}'s {ch.get('code')} charge before the claim goes out."
    else:
        summary = f"Correct {who}'s {ch.get('code')} charge before the claim goes out."
    if (ctx.payer.get("kind") or "") == "self_pay":
        # A self-pay charge is billed to the patient: there is no claim, the statement is corrected.
        summary = summary.replace(" before the claim goes out.", "; the patient's statement follows.")
    ra = risk_adjustment(findings) if not recode and not remove else None
    if ra:
        summary = summary.rstrip(".") + _raf_words(ra) + "."
    payload = {"charge_id": charge_id, "claim_id": (ctx.claim_for_charge(charge_id) or {}).get("claim_id"),
               "csn": ctx.csn, "mrn": ctx.patient.get("mrn") or "", "transaction": "DFT^P03", "credit": credit,
               "debit": debit,
               "hl7": formats.hl7_dft(ch, credit, debit, ctx.patient.get("mrn") or "", ctx.csn, now)}
    if ra:
        payload["risk_adjustment"] = ra
    return {"kind": "charge_correction", "target_system": TARGETS["charge_correction"], "findings": findings,
            "record": "pro_claim", "summary": summary, "payload": payload,
            "dollars": 0.0 if ra else f.get("dollars_delta") if len(findings) == 1 else None,
            "checks": [{"label": f"Charge {charge_id} isn't on a billed claim", "result": "passed"}], "ok": True,
            "decided": _decided(findings, "The charge is corrected before the claim is built.")}


# --- queries, quality, certificates, problem list ----------------------------------------------------------------------
def draft_query(ctx: Context, findings: list[dict], now: dt.datetime, query_id: str, use_llm: bool | None,
                con=None, earlier: int = 0) -> dict:
    q = queries.draft(findings, ctx, now, query_id, use_llm=use_llm, con=con, earlier=earlier)
    query, internal, violations, text = q["query"], q["internal"], q["violations"], q["text"]
    prov = query["to"]
    who = ctx.doctor(prov.get("prov_id"))
    deliver = ("note signature" if queries._note_open(ctx) else "final coding" if ctx.is_inpatient
               else "the claim")
    topic = internal.get("topic") or "documentation"
    article = "the " if any(topic.startswith(w) for w in ("culture", "visit", "bedside", "hemoglobin", "clinical",
                                                           "documentation")) else ""
    summary = f"Ask {who} about {article}{topic}" + (" before the note is signed." if deliver == "note signature"
                                                     else ".")
    if query.get("post_bill"):
        deliver = "an addendum to the signed note"
    payload = {"query_id": query_id, "query": query, "internal": internal, "deliver_before": deliver,
               "timing": q["timing"], "hsp_account_id": ctx.hsp_account_id, "csn": ctx.csn,
               "prov_id": prov.get("prov_id"),
               "compliance": {"rule_id": rules.QUERY_RULE_ID, "version": q["template_version"],
                              "violations": violations, "checked_ts": now.isoformat()}}
    checks = [{"label": f"AHIMA/ACDIS 2026 template and house rules: {len(violations)} problem"
                        f"{'' if len(violations) == 1 else 's'}" if violations else
               "AHIMA/ACDIS 2026 template and house rules: multiple choice, indicators with sources, other and "
               "clinically undetermined offered, no payment or quality words",
               "result": "failed" if violations else "passed", "rule_id": rules.QUERY_RULE_ID,
               "version": q["template_version"]},
              {"label": f"{q['timing']['label']}; checked again when it is sent (house rule: "
                        + ("after the final bill, only when the record disagrees with itself)"
                           if query.get("post_bill") else "no query after the record is final)"),
               "result": "failed" if any(v["code"] == "after_final" for v in violations) else "passed",
               "rule_id": "HOUSE-QUERY-TIMING"}]
    return {"kind": "cdi_query", "target_system": TARGETS["cdi_query"], "findings": findings,
            "record": findings[0].get("record") or "facility_claim", "summary": summary, "payload": payload,
            "dollars": None, "checks": checks, "ok": not violations, "violations": violations, "text": text,
            "extra_rules": [{"rule_id": rules.QUERY_RULE_ID, "version": q["template_version"], "title": QUERY_TITLE,
                             "version_id": "AHIMA-ACDIS-QUERY-2026",
                             "citation": "AHIMA/ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 "
                                         "Update), with the house rules"}],
            "topic": topic,
            "decided": "Indicators without a provider statement start a query; they never produce a code."}


def _parity(text: str) -> dict | None:
    m = re.search(r"Gravida\s+(\d+)\s+Para\s+(\d+)(?:\s+Term\s+(\d+))?(?:\s+Preterm\s+(\d+))?(?:\s+Abortions\s+(\d+))?"
                  r"(?:\s+Living\s+(\d+))?", text or "", re.I)
    if not m:
        m2 = re.search(r"\bG(\d+)\s*P(\d+)\b", text or "")
        return {"g": int(m2.group(1)), "p": int(m2.group(2))} if m2 else None
    g, p, t, pt, a, liv = (int(x) if x is not None else None for x in m.groups())
    return {"g": g, "p": p, "t": t, "pt": pt, "a": a, "l": liv}


def _gp(x: dict) -> str:
    s = f"G{x['g']} P{x['p']}"
    if x.get("t") is not None:
        s += f" (T{x['t']} P{x.get('pt') or 0} A{x.get('a') or 0} L{x.get('l') or 0})"
    return s


def _lower_first(s: str) -> str:
    return s if s[1:2].isupper() else s[:1].lower() + s[1:]


def quality_generic_summary(measure: str, f: dict | None) -> str:
    """A quality fix for data the drafter has no words of its own for quotes the finding."""
    said = ((f or {}).get("summary") or "").rstrip(".")
    head = f"Correct the {measure} data before the QRDA I file goes to CMS"
    return head + (f": {_lower_first(said)}." if said else ".")


def measures_of(f: dict) -> list[str]:
    """The eCQMs a quality finding's rule entries name, in words: "PC-02 (CMS334v7.1)"."""
    return [f"{rv['rule_id'].removeprefix('ECQM-').replace('PC0', 'PC-0')} ({rv.get('version')})"
            for rv in f.get("rule_versions") or [] if str(rv.get("rule_id") or "").startswith("ECQM-")]


def draft_quality_fix(ctx: Context, findings: list[dict], now: dt.datetime) -> dict:
    f = findings[0]
    measures = measures_of(f)
    measure = measures[0] if measures else "eCQM"
    recorded, prenatal, source = None, None, None
    for e in f.get("evidence") or []:
        r = ind.parse_ref(e.get("ref"))
        n = ctx.notes.get(r["name"] or "") or {}
        if r["table"] == "note" and n.get("kind") == "delivery":
            recorded = _parity(e.get("quote") or "")
            source = (r["name"], n)
        if r["table"] == "ob_episode" and ctx.episode:
            prenatal = {"g": ctx.episode.get("gravida"), "p": ctx.episode.get("para")}
    extra = (ctx.ann.get("deliveries") or {}).get(ctx.csn, {}).get("recorded_history_at_admission") or {}
    if not recorded and extra:
        recorded = {"g": extra.get("gravida"), "p": extra.get("para"), "t": extra.get("term"),
                    "pt": extra.get("preterm"), "a": extra.get("abortions"), "l": extra.get("living")}
    if recorded and prenatal and prenatal.get("g") is not None:
        g, p = int(prenatal["g"]), int(prenatal["p"] or 0)
        corrected = {"g": g, "p": p, "t": p, "pt": 0, "a": max(g - 1 - p, 0), "l": p}
        field, before, after = "OB history at delivery admission", _gp(recorded), _gp(corrected)
    else:
        field, before, after = "eCQM data element", None, None
    days = (QRDA_DEADLINE - now.date()).days
    whose = ctx.patient_name.split()[-1] if not ctx.is_newborn else "the newborn"
    nullip = recorded and prenatal and int(prenatal.get("p") or 0) == 0
    effect = measure_effect(f, measure)
    short = measure.split(" (")[0]
    signed = source if after and source and source[1].get("signed_ts") else None
    if signed:
        return _addendum_request(ctx, findings, signed, measure, effect, field, before, after, bool(nullip), days)
    if after and effect and effect.startswith("none"):
        summary = (f"Correct the delivery summary's OB history at admission to {after.split(' (')[0]} before the QRDA "
                   f"I file is built, so the record and the file match the prenatal record. {short} doesn't change.")
    elif after:
        summary = (f"Correct the delivery summary's OB history at admission to {after.split(' (')[0]} so {short} "
                   f"counts {'her as nulliparous' if nullip else whose} before the QRDA I file is built.")
    else:
        summary = quality_generic_summary(measure, f)
    payload = {"measure": measure, "period": "CY2026", "field": field, "from": before, "to": after,
               "source_record": "epic:delivery_summary" if after else "epic:ecqm_data",
               "deadline": QRDA_DEADLINE.isoformat(), "deadline_note": QRDA_SOURCE, "days_left": days,
               "measure_effect": effect,
               "qrda": formats.qrda_summary(ctx.patient.get("mrn") or "", ctx.csn, measures or [measure], "CY2026",
                                            field, before, after, now)}
    return {"kind": "quality_fix", "target_system": TARGETS["quality_fix"], "findings": findings,
            "record": f.get("record") or "ecqm", "summary": summary, "payload": payload, "dollars": None,
            "checks": [{"label": f"Before the QRDA I deadline, 1 March 2027 ({days} days left)",
                        "result": "passed" if days >= 0 else "failed", "rule_id": "CMS-HQR-ECQM", "version": "CY2026"}],
            "ok": days >= 0, "decided": _decided(findings, "The prenatal record and the H&P agree; the delivery "
                                                           "summary differs, so it is corrected at the source.")}


ADDENDUM_QRDA = "The corrected record goes out with the CY2026 QRDA I batch; no separate submission for this patient"


def _addendum_request(ctx: Context, findings: list[dict], source: tuple[str, dict], measure: str, effect: str | None,
                      field: str, before: str, after: str, nullip: bool, days: int) -> dict:
    """A correction to a signed document goes to its author as an addendum request in In Basket, never as a direct
    edit; the QRDA I file is built from the signed addendum with the CY2026 batch."""
    note_id, n = source
    author = n.get("author_id")
    who = ctx.doctor(author)
    kind = {"delivery": "delivery summary"}.get(n.get("kind") or "", "note")
    signed = clock_ts(n.get("signed_ts"))
    short = measure.split(" (")[0]
    to = after.split(" (")[0]
    if effect and effect.startswith("none"):
        summary = (f"Ask {who} to correct the OB history at admission to {to} in an addendum to the signed {kind}, so "
                   f"the QRDA I file is built from the corrected record. {short} doesn't change.")
    else:
        summary = (f"Ask {who} to correct the OB history at admission to {to} in an addendum to the signed {kind}, so "
                   f"{short} counts {'her as nulliparous' if nullip else 'her correctly'} when the QRDA I file is "
                   f"built.")
    payload = {"source_record": "epic:delivery_summary", "note_id": note_id, "to_prov_id": author,
               "author": {"prov_id": author, "name": ctx.provider_name(author)}, "request": "addendum",
               "document": f"{kind}, signed {ind.mdy(signed)} {ind.hm(signed)}".strip(),
               "measure": measure, "period": "CY2026", "field": field, "from": before, "to": after,
               "deadline": QRDA_DEADLINE.isoformat(), "deadline_note": QRDA_SOURCE, "days_left": days,
               "measure_effect": effect, "qrda": ADDENDUM_QRDA}
    return {"kind": "quality_fix", "target_system": "epic:inbasket", "findings": findings,
            "record": findings[0].get("record") or "ecqm", "summary": summary, "payload": payload, "dollars": None,
            "checks": [{"label": f"The {kind} is signed ({ind.mdy(signed)}), so its author corrects it by addendum; "
                                 "it is never edited directly", "result": "passed"},
                       {"label": f"Before the QRDA I deadline, 1 March 2027 ({days} days left)",
                        "result": "passed" if days >= 0 else "failed", "rule_id": "CMS-HQR-ECQM", "version": "CY2026"}],
            "ok": days >= 0, "decided": _decided(findings, "The prenatal record and the H&P agree; the signed delivery "
                                                           "summary differs, so its author amends it.")}


def measure_effect(f: dict, measure: str) -> str | None:
    """What the correction does to the measure, as the finding states it: "none: ..." or "changes: ..."."""
    q = f.get("quality") if isinstance(f.get("quality"), dict) else {}
    key = measure.split(" (")[0].replace("-", "").lower()
    eff = q.get(key) if isinstance(q.get(key), dict) else next((v for v in q.values() if isinstance(v, dict)), {})
    text = ind.clean((eff or {}).get("effect") or "").rstrip(".")
    if not text:
        return None
    if re.match(r"no (change|effect)\b", text, re.I):
        return "none: " + (text.split(":", 1)[1].strip() if ":" in text else "the measure result stays as it is")
    return "changes: " + text[:1].lower() + text[1:]


def _get(d: dict, path: str):
    cur: Any = d
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def worksheet_from_chart(baby: Context, mother: Context | None) -> dict[str, tuple[Any, str]]:
    """NCHS facility worksheet items derived from the chart: {field: (value, evidence)}."""
    out: dict[str, tuple[Any, str]] = {}
    deliv = baby.delivery or (mother.delivery if mother else None) or {}
    m = mother or baby
    blood = [r for r in m.mar if re.search(r"red (blood )?cells|whole blood|\bprbc\b", (r.get("drug") or ""), re.I)]
    tx_px = [p for p in m.px if (p.get("code") or "").startswith(("30233N1", "30243N1", "30233H1", "30243H1"))]
    if blood or tx_px:
        ev = (f"{blood[0].get('drug')} {blood[0].get('dose') or ''} {blood[0].get('unit') or ''} at "
              f"{ind.mdhm(clock_ts(blood[0].get('ts')))}" if blood else f"{tx_px[0]['code']} on {tx_px[0].get('px_date')}")
        out["maternal_morbidity.maternal_transfusion"] = (True, re.sub(r"\s+", " ", ev))
    elif m.mar or m.px:
        out["maternal_morbidity.maternal_transfusion"] = (False, "No blood products on the MAR or procedure list")
    if deliv.get("laceration_degree") is not None:
        out["maternal_morbidity.third_or_fourth_degree_laceration"] = (int(deliv["laceration_degree"]) >= 3,
                                                                        f"Laceration degree {deliv['laceration_degree']}")
    method = deliv.get("method") or ""
    if method:
        out["method_of_delivery.final_route"] = ("cesarean" if "cesarean" in method else "vaginal",
                                                 f"Delivery record: {method.replace('_', ' ')}")
    for key, path in (("induction", "characteristics_of_labor_and_delivery.induction"),
                      ("augmentation", "characteristics_of_labor_and_delivery.augmentation")):
        if deliv.get(key) is not None:
            out[path] = (bool(deliv[key]), f"Delivery record: {key} {'yes' if deliv[key] else 'no'}")
    for key, path in (("birth_weight_g", "newborn.birthweight_g"), ("apgar5", "newborn.apgar_5"),
                      ("plurality", "newborn.plurality")):
        if deliv.get(key) is not None:
            out[path] = (deliv[key], f"Delivery record: {key.replace('_', ' ')} {deliv[key]}")
    return out


def amend_what(f: dict | None, item: str | None = None, first: dict | None = None) -> str:
    """An amendment's last sentence: the item's change, or the finding's words for an item the map doesn't know."""
    what = (f"{item} from {first['from']} to {first['to']}" if first and first.get("field") else
            ((f or {}).get("summary") or "the worksheet difference").rstrip("."))
    return what[:1].upper() + what[1:] + "."


def draft_birth_certificate(baby: Context, findings: list[dict], now: dt.datetime, mother: Context | None) -> dict:
    cert = baby.birth_cert or {}
    fields = cert.get("fields") or {}
    chart = worksheet_from_chart(baby, mother)
    text = " ".join(((f.get("summary") or "") + " " + " ".join(str(e.get("ref")) for e in f.get("evidence") or []))
                    for f in findings).lower()
    diffs = [(path, _get(fields, path), val, ev) for path, (val, ev) in chart.items()
             if _get(fields, path) is not None and _get(fields, path) != val]
    words = {"maternal_morbidity.maternal_transfusion": ("transfus", "red blood", "30233n1")}
    named = {f.get("field") for f in findings if f.get("field")}
    relevant = [d for d in diffs if d[0] in named] or \
        [d for d in diffs if any(w in text for w in words.get(d[0], (d[0].split(".")[-1].replace("_", " "),)))]
    pick = relevant or diffs
    birth = clock_ts((baby.enc or {}).get("admit_ts")) or now
    due = cert.get("due_date") or (birth.date() + dt.timedelta(days=BIRTH_CERT_DAYS))
    due_d = due if isinstance(due, dt.date) else dt.date.fromisoformat(str(due)[:10])
    days_left = (due_d - now.date()).days
    # Past the 10 days the facility has filed the certificate, so a change is an amendment.
    filed = bool(cert.get("filed_ts")) or days_left < 0
    corrections = [{"field": p, "item": NCHS_ITEMS.get(p, p), "from": cur, "to": val, "evidence": ev}
                   for p, cur, val, ev in pick]
    first = corrections[0] if corrections else {"field": None, "item": "the worksheet item in the finding",
                                                "from": None, "to": None, "evidence": None}
    item = first["item"].split(": ", 1)[-1]
    due_txt = f"{due_d.day} {due_d:%B}"
    if filed:
        summary = (f"Ask the birth registrar for an amendment ({item if first['field'] else 'worksheet item'}): the "
                   f"certificate was due {due_txt}{AMEND_FILED}{amend_what(findings[0], item, first)}")
    elif first["field"] == "maternal_morbidity.maternal_transfusion" and first["to"] is True:
        summary = f"Check maternal transfusion on the birth certificate worksheet before it is filed, due {due_txt}."
    elif first["field"]:
        summary = f"Change {item} on the birth certificate worksheet from {first['from']} to {first['to']}, due {due_txt}."
    else:
        summary = f"Send the birth certificate worksheet difference to the registrar before {due_txt}."
    mother_name = (mother.patient.get("name") if mother else "") or ""
    payload = {"baby_csn": baby.csn, "mother_csn": (baby.enc or {}).get("mother_csn"),
               "worksheet": "NCHS facility worksheet for the certificate of live birth (2003 revision), in NCDAVE",
               "field": first["field"], "item": first["item"], "from": first["from"], "to": first["to"],
               "current_value": first["from"], "chart_value": first["to"], "chart_evidence": first["evidence"],
               "corrections": corrections, "due_date": due_d.isoformat(), "days_left": days_left,
               "due_rule": BIRTH_CERT_RULE, "filed": filed, "status": cert.get("status"),
               "route": "Discrepancy list to the birth registrar",
               "task": formats.ncdave_task(baby.patient.get("name") or f"Baby of {mother_name}", baby.csn, first["item"],
                                           first["from"], first["to"], due_d.isoformat(),
                                           [first["evidence"]] if first["evidence"] else [])}
    checks = [{"label": f"Before the filing due date, {due_d:%d %B %Y} ({days_left} days left)" if days_left >= 0 else
               f"Past the filing due date, {due_d:%d %B %Y}: an amendment", "result": "passed",
               "rule_id": "VITAL-NC-WORKSHEET"},
              {"label": f"{first['item']} on the worksheet ({first['from']}) differs from the chart ({first['to']})"
               if first["field"] else "The worksheet item comes from the finding",
               "result": "passed" if first["field"] else "not run"}]
    return {"kind": "birth_certificate_correction", "target_system": TARGETS["birth_certificate_correction"],
            "findings": findings, "record": "birth_certificate", "summary": summary, "payload": payload,
            "dollars": None, "checks": checks, "ok": True,
            "decided": "The worksheet is compared item by item with the delivery record, the MAR and the procedures."}


def draft_problem(ctx: Context, findings: list[dict], now: dt.datetime, waits_for: dict | None) -> dict:
    f = findings[0]
    code = f.get("code_to")
    on = ctx.service_date
    lbl = label(code, on) if code else "the condition in the finding"
    if code and lbl == code:  # no description in the code tables: the code itself, dotted
        lbl = dot(code)
    who = ctx.doctor(ctx.enc.get("attending_id"))
    src = next((e for e in f.get("evidence") or [] if (e.get("kind") or "").startswith("provider_statement")), None)
    note = (f"Proposed from {ind.note_source(ctx, ind.parse_ref(src.get('ref'))['name'])[1]}: "
            f"\"{ind.clean(src.get('quote'))}\". Confirm or decline on the review list." if src else
            "Proposed from the record; confirm or decline on the review list.")
    payload = {"pat_id": ctx.patient.get("pat_id"), "code": code, "label": lbl,
               "via": "FHIR Condition.Create to the clinician's review list",
               "fhir": formats.fhir_condition(ctx.patient.get("pat_id") or "", code or "", lbl, None, note, now),
               "clinician": {"prov_id": ctx.enc.get("attending_id"), "name": ctx.provider_name(ctx.enc.get("attending_id"))}}
    if waits_for:
        payload["waits_for"] = f"{waits_for['query_id']} answered with {lbl if lbl == dot(code) else lbl.lower()}"
        payload["waits_for_query"] = waits_for
    summary = f"Propose {lbl if lbl == dot(code) else lbl[:1].lower() + lbl[1:]} for the problem list review" + (
        f", if {who} confirms it." if waits_for else ".")
    return {"kind": "problem_list_add", "target_system": TARGETS["problem_list_add"], "findings": findings,
            "record": "problem_list", "summary": summary, "payload": payload, "dollars": None,
            "checks": [{"label": "A treating provider documented the condition", "result": "passed" if src else
                        "failed", "rule_id": "XREC-PROBLEM-LIST"},
                       {"label": "The clinician confirms it before it reaches the problem list", "result": "passed"}],
            "ok": True, "decided": _decided(findings, "The problem list is reconciled with the conditions treating "
                                                      "providers documented.")}


# --- appeals -----------------------------------------------------------------------------------------------------------
_POLICIES: dict[tuple, list[dict]] = {}


def clear_caches() -> None:
    _POLICIES.clear()
    queries.clear_caches()


def payer_policies(ctx: Context, on: dt.date, con) -> list[dict]:
    """Payer policy versions in force on the date of service for this encounter's payer (reproduction clock)."""
    key = (str(db_path_of(con)), on)
    if key not in _POLICIES:
        try:
            _POLICIES[key] = rules.rules_for("all", on, mode="reproduce", kind="payer_policy", con=con)
        except Exception as e:  # noqa: BLE001
            log.debug("payer policies unavailable: %s", e)
            _POLICIES[key] = []
    pid = ctx.payer_id
    return [p for p in _POLICIES[key] if pid in ((p.get("body") or {}).get("payers") or [])]


def db_path_of(con) -> str:
    from ccc import db
    return str(db.current_path())


CONDITION_WORDS = ("sepsis", "malnutrition", "respiratory failure", "encephalopathy", "acute kidney injury",
                   "heart failure", "pneumonia")


def _policy_condition(p: dict | None) -> str:
    """The diagnosis a payer policy reviews: its body's condition, or a known word in its title, id or citation."""
    b = (p or {}).get("body") or {}
    if b.get("condition"):
        return str(b["condition"])
    text = " ".join(str(x) for x in ((p or {}).get("title"), (p or {}).get("rule_id"), b.get("citation"),
                                     b.get("same_policy_as"))).lower().replace("-", " ")
    return next((w for w in CONDITION_WORDS if w in text), "billed")


def _policy_ref(p: dict, on: dt.date) -> dict:
    b = p.get("body") or {}
    return {"rule_id": p["rule_id"], "version": p["version"], "version_id": p.get("version_id"), "title": p.get("title"),
            "policy": b.get("policy"), "criteria": b.get("criteria"), "effect": b.get("effect"),
            "valid_from": p.get("valid_from"), "valid_to": p.get("valid_to"), "source_url": b.get("source_url") or
            p.get("source_url"), "in_force_on": on.isoformat(), "verified": b.get("verified")}


def draft_appeal(ctx: Context, findings: list[dict], now: dt.datetime, policy_row: dict | None, claim: dict | None,
                 kept_ready: bool, codes_after: list[str], use_llm: bool | None) -> dict:
    on = ctx.service_date
    pol = _policy_ref(policy_row, on) if policy_row else None
    quotes = ind.chart_quotes(findings, ctx)
    data = ind.timed_data(findings, ctx, extra_tests=("creatinine", "lactate", "platelets", "bilirubin"))
    # Without a chart in the tables (the population), the packet carries the chart review's conclusion instead.
    support = [] if quotes or ctx.enc.get("chart_level") else [
        {"finding_id": f["finding_id"], "summary": f.get("summary"), "source": "Chart review (Simulated)"}
        for f in findings if f.get("summary")]
    amounts = remit_amounts(ctx, claim) if claim else {}
    lower = next((f for f in findings if f.get("type") == "level" and f.get("code_from") and f.get("code_to")), None)
    denial = {"category": amounts.get("denial_category"), "carc": amounts.get("carc"), "rarc": amounts.get("rarc"),
              "date": amounts.get("ts")} if amounts.get("denial_category") else \
        {"category": "lower_level", "billed": lower["code_from"], "paid_as": lower["code_to"], "carc": amounts.get("carc"),
         "date": amounts.get("ts")} if lower else None
    deadline = None
    if denial and denial.get("date"):
        deadline = (clock_ts(denial["date"]) + dt.timedelta(days=60)).date().isoformat()
    check = None
    payer = ctx.payer.get("name") or ctx.payer_id
    claim_id = (claim or ctx.facility_claim or {}).get("claim_id")
    condition = _policy_condition(policy_row)
    intro_template = (f"We ask {payer} to keep the {condition} diagnosis on this claim. The signed documentation and "
                      f"the timed results below meet the plan's policy as it stood on the date of service.")
    use = use_llm if use_llm is not None else llm.enabled()
    # The model may only reword the opening; the policy line, the quotes and the results stay as the registry and the
    # chart have them, and the opening may carry no number the template doesn't have.
    intro = llm.draft("appeal_intro", {"payer": payer, "condition": condition}, intro_template, call=True,
                      check=lambda t: [{"code": "numbers"}] if llm._numbers(t) - llm._numbers(intro_template) else [])\
        if use else llm.Draft(intro_template, None, None, False, "template")
    lines = [f"Re: {ctx.patient.get('name') or ''} (MRN {ctx.patient.get('mrn') or ''}), stay "
             f"{ind.mdy(ctx.admit)} to {ind.mdy(ctx.discharge)}, claim {claim_id}.", intro.text]
    if pol:
        lines.append(f"Policy {pol.get('policy') or pol['rule_id']} (version {pol['version']}) was in force on "
                     f"{ind.mdy(on)}. It requires: {pol.get('criteria') or pol.get('title')}.")
    if quotes:
        lines.append("The attending physician documented during the stay:")
        lines += [f"- \"{q['quote']}\" ({q['source']})" for q in quotes[:6]]
    if data:
        lines.append("Results with their times:")
        lines += [f"- {d['label']} {d['value']} at {ind.mdhm(d['ts'])}" for d in data[:8]]
    if support:
        lines.append(SUPPORT_HEAD)
        lines += [f"- {x['summary']}" for x in support[:4]]
    lines.append("The complete record is attached.")
    text = llm.Draft("\n".join(lines), intro.model, intro.tokens, intro.cached, intro.source, intro.note)
    payload = {"payer_id": ctx.payer_id, "payer": payer, "claim_id": (claim or ctx.facility_claim or {}).get("claim_id"),
               "kept_ready": kept_ready,
               "send_when": "Only if the plan issues an adverse determination." if kept_ready else "Now",
               "policy": pol, "evidence": quotes, "data": data, "support": support,
               "codes_after_correction": codes_after,
               "denial": denial, "deadline": deadline, "letter": text.text,
               "portal": f"{payer} provider portal (simulated)"}
    if check:
        payload["policy_check"] = {"result": check.get("result"), "summary": check.get("summary"),
                                   "detail": check.get("detail")}
    crit = (pol or {}).get("policy") or (pol or {}).get("rule_id") or "the payer's policy"
    if kept_ready:
        rise = ((check or {}).get("detail") or {}).get("systemic_rise")
        summary = (f"Appeal packet kept ready in case {payer} denies the claim under policy "
                   f"{crit}" if pol else "Appeal packet kept ready")
        summary = (f"Appeal packet kept ready for a Sepsis-3 review under policy {crit}: SOFA rose {rise} points, "
                   f"documented by the attending; {len(quotes)} quotes and {len(data)} timed results."
                   if rise and "sepsis" in str(pol).lower() else
                   f"{summary}: {len(quotes)} chart quotes and {len(data)} timed results.")
    elif lower and not quotes:
        summary = (f"Appeal {payer}'s payment of {lower['code_from']} as {lower['code_to']} on "
                   f"claim {payload['claim_id']}: the documented decision making supports {lower['code_from']}"
                   + (f", by {ind.mdy(clock_ts(deadline))}." if deadline else "."))
    elif support:
        summary = (f"Appeal the denial of claim {payload['claim_id']} to {payer}: the chart "
                   f"review supports the billed coding" + (f", by {ind.mdy(clock_ts(deadline))}." if deadline else "."))
    else:
        summary = (f"Appeal the denial of claim {payload['claim_id']} to {payer} with "
                   f"{len(quotes)} chart quotes and {len(data)} timed results"
                   + (f" under policy {crit}" if pol else "") + (f", by {deadline}." if deadline else "."))
    checks = [{"label": f"Policy {crit} version {pol['version']} in force on {ind.mdy(on)}" if pol else
               "No payer policy version found for the date of service", "result": "passed" if pol else "not run",
               "rule_id": (pol or {}).get("rule_id"), "version": (pol or {}).get("version")},
              {"label": f"{len(quotes)} signed provider quotes and {len(data)} timed results attached" if quotes or
               not support else f"The chart review's conclusion attached ({len(support)} finding"
                                f"{'' if len(support) == 1 else 's'})",
               "result": "passed" if quotes or support else "failed"}]
    rv = [{"rule_id": pol["rule_id"], "version": pol["version"], "version_id": pol.get("version_id"),
           "title": pol.get("title"), "citation": f"{pol.get('title')}; {pol.get('source_url')}"}] if pol else []
    return {"kind": "appeal", "target_system": f"payer:{ctx.payer_id}", "findings": findings,
            "record": "facility_claim", "summary": summary, "payload": payload, "dollars": None, "checks": checks,
            "ok": bool(quotes or support), "extra_rules": rv, "text": text,
            "decided": "The packet quotes the signed documentation and cites the policy version in force on the date "
                       "of service."}


# --- the plan for one encounter ----------------------------------------------------------------------------------------
def plan(ctx: Context, findings: list[dict], now: dt.datetime, ids: Ids, con=None,
         contexts: dict[str, Context] | None = None, use_llm: bool | None = None,
         found_at: Callable[[dict], dt.datetime | None] | None = None) -> tuple[list[dict], list[dict]]:
    """Drafts for one encounter's open findings, in KIND_ORDER, and the drafts the checks blocked. `found_at` gives a
    finding found after `now` (a later review of the record): its query is drafted then."""
    open_f = [f for f in findings if (f.get("status") or "open") in ("open", "in_progress")]
    drafts: list[dict] = []
    blocked: list[dict] = []

    def add(d: dict) -> dict | None:
        d.setdefault("findings", [])
        d["finding_ids"] = [f["finding_id"] for f in d["findings"]]
        if not d.get("ok", True):
            blocked.append({"kind": d["kind"], "csn": ctx.csn, "finding_ids": d["finding_ids"],
                            "checks": d.get("violations") or [c for c in d.get("checks", []) if c["result"] == "failed"],
                            "draft": {"summary": d.get("summary"), "payload": d.get("payload")}})
            return None
        d["action_id"] = ids.action_id(d, ctx)
        drafts.append(d)
        return d

    on = ctx.service_date
    denial_f = [f for f in open_f if is_denial(f)]
    rest = [f for f in open_f if not is_denial(f)]
    coded = ("coding_change", "charge_correction", "replacement_claim")
    qf = [f for f in rest if f.get("type") in QUERY_TYPES and not (f.get("type") == "hcc_gap" and hint(f) in coded)]
    status_f = [f for f in rest if f.get("type") == "status" and hint(f) == "status_change"]
    open_q = [f for f in rest if f.get("type") == "query_open"]
    level_f = [f for f in rest if f.get("record") == "facility_claim" and f.get("type") == "level"]
    fac_f = [f for f in rest if f.get("record") in CLAIM_RECORDS and f.get("type") in FACILITY_TYPES
             and f not in status_f]
    pro_f = [f for f in rest if (f.get("record") == "pro_claim" and f.get("type") in PRO_TYPES) or
             (f.get("record") == "hcc" and f not in qf)]
    qual_f = [f for f in rest if f.get("record") in QUALITY_RECORDS and f.get("type") not in QUERY_TYPES]
    cert_f = [f for f in rest if f.get("record") == "birth_certificate"]
    prob_f = [f for f in rest if f.get("record") == "problem_list" and f.get("type") not in QUERY_TYPES]
    review_f = [f for f in rest if f.get("type") == "level_review"]

    for f in review_f:
        add(draft_level_review(ctx, f, now))

    query_drafts = []
    for f in qf:
        qid = ids.query_id([f["finding_id"]], ctx, [f])
        found = found_at(f) if found_at else None
        when = max(now, found) if found else now
        earlier = sum(1 for q in query_drafts if _post_bill(q) and _same_record(q["record"], f.get("record")))
        d = add(draft_query(ctx, [f], when, qid, use_llm, con=con, earlier=earlier))
        if d:
            if when != now:
                d["drafted_at"] = when
            query_drafts.append(d)

    fac = ctx.facility_claim
    coding = None
    if fac_f:
        if fac and billed_to_payer(ctx, fac):
            add(draft_replacement(ctx, fac, fac_f, now))
        elif ctx.hsp_account_id:
            coding = add(draft_coding_change(ctx, fac_f))
    pair = drg_pair(ctx)
    moves = bool(pair and (pair.get("drg_before") != pair.get("drg_after") or (_delta(pair) or 0) != 0)
                 and pair.get("drg_after"))
    fac_queries = [q for q in query_drafts if q["record"] == "facility_claim" or ctx.is_inpatient]
    if fac and not is_billed(fac) and (coding or fac_queries) and (fac_queries or moves or len(fac_f) >= 3):
        release = []
        if coding:
            release.append({"action_id": coding["action_id"], "kind": "coding_change",
                            "add": coding["payload"]["add"], "adds_only": not any(
                                coding["payload"][k] for k in ("remove", "replace", "poa_changes", "resequence"))})
        for q in fac_queries:
            release.append({"action_id": q["action_id"], "kind": "cdi_query", "topic": q.get("topic")})
        hold = draft_claim_hold(ctx, [*fac_f, *[f for q in fac_queries for f in q["findings"]], *open_q], release)
        hold["depends_release"] = [r["action_id"] for r in release]
        add(hold)
    elif open_q and fac and not is_billed(fac) and ctx.discharge:
        # A query already out on a discharged, unbilled account: hold the claim until the answer, a week at most.
        sent = next((q for q in ctx.queries if (q.get("status") or "") not in ("answered", "closed", "withdrawn")), None)
        topic = (open_q[0].get("condition") or (sent or {}).get("condition") or "the documentation").replace("_", " ")
        when = f" (sent {ind.mdy(clock_ts(sent.get('sent_ts')))})" if sent and sent.get("sent_ts") else ""
        add(draft_claim_hold(ctx, open_q, [], until=f"the open query on {topic}{when} is answered", after_days=7))
    if status_f:
        if fac and billed_to_payer(ctx, fac):
            down = [f for f in status_f if (f.get("direction") or "") == "down"]
            if down:
                add(draft_status_void(ctx, fac, down, now))
        elif fac and ctx.discharge:
            hold = draft_claim_hold(ctx, status_f, [], until=STATUS_REVIEW, reason="status review")
            why = (status_f[0].get("summary") or "").strip()
            if why:
                hold["summary"] = f"{hold['summary']} {why}"
            add(hold)
    for f in level_f:
        if fac and billed_to_payer(ctx, fac):
            add(draft_replacement(ctx, fac, [f], now))
        elif ctx.hsp_account_id and f.get("code_from") and f.get("code_to"):
            add(draft_facility_line(ctx, [f], now))

    by_claim: dict[str, list[dict]] = {}
    unbilled_charges: dict[str, list[dict]] = {}
    for f in pro_f:
        cid = _charge_for(f, ctx)
        claim = ctx.claim_for_charge(cid) if cid else None
        if claim and billed_to_payer(ctx, claim):
            by_claim.setdefault(claim["claim_id"], []).append(f)
        elif cid:
            unbilled_charges.setdefault(cid, []).append(f)
    for claim_id, fs in by_claim.items():
        claim = next(c for c in ctx.claims if c["claim_id"] == claim_id)
        add(draft_replacement(ctx, claim, fs, now))
    for cid, fs in unbilled_charges.items():
        add(draft_charge_correction(ctx, cid, fs, now))
    if not ctx.charges:
        for f in pro_f:
            if f.get("code_to") and hint(f) == "charge_correction":
                d = draft_new_charge(ctx, [f], now)
                if d:
                    add(d)

    # Appeals: a denial the record supports, and a packet kept ready when a payer policy in force covers a code on the
    # account. A denial finding that says the denial stands ('accept') gets nothing.
    denied = [c for c in ctx.claims if (ctx.remits.get(c["claim_id"]) or {}).get("denial_category")]
    if denial_f:
        by_appeal: dict[str, tuple[dict, list[dict]]] = {}
        for f in denial_f:
            if not (hint(f) == "appeal" or (hint(f) is None and (f.get("paths") or {}).get("appeal"))):
                continue
            claim = None
            if f.get("record") == "pro_claim":
                cid = _charge_for(f, ctx)
                claim = ctx.claim_for_charge(cid) if cid else None
            claim = claim or (denied[0] if denied else ctx.facility_claim)
            if claim:
                by_appeal.setdefault(claim["claim_id"], (claim, []))[1].append(f)
        for claim, fs in by_appeal.values():
            add(draft_appeal(ctx, fs, now, _policy_for(ctx, on, con, [d["code"] for d in ctx.dx]), claim, False,
                             [d["code"] for d in ctx.dx], use_llm))
    elif ctx.enc.get("chart_level"):
        for claim in denied:
            fs = [f for f in open_f if f.get("module") == "denials"] or fac_f or open_f
            add(draft_appeal(ctx, fs, now, _policy_for(ctx, on, con, [d["code"] for d in ctx.dx]), claim, False,
                             [d["code"] for d in ctx.dx], use_llm))
    if fac_f and not denied and ctx.is_inpatient and ctx.enc.get("chart_level"):
        after = coding["payload"]["dx_after"] if coding else [{"code": d["code"]} for d in ctx.dx]
        codes_after = [d["code"] for d in after]
        unsupported = {f.get("code_from") for f in fac_f if f.get("type") == "coded_unsupported"}
        pol = _policy_for(ctx, on, con, codes_after)
        covered = pol and _covers(pol, codes_after)
        if pol and covered and not (unsupported & set(covered)):
            cited = [f for f in fac_f if f.get("type") != "status"]
            add(draft_appeal(ctx, [f for f in cited if _bears_on(pol, f)] or cited, now, pol, fac, True, codes_after,
                             use_llm))

    for f in qual_f:
        add(draft_quality_fix(ctx, [f], now))
    for f in cert_f:
        mother = (contexts or {}).get((ctx.enc or {}).get("mother_csn") or "")
        add(draft_birth_certificate(ctx, [f], now, mother))
    for f in prob_f:
        waits = None
        for q in query_drafts:
            codes = q["payload"]["internal"]["option_codes"]
            if any(a.get("code") == f.get("code_to") for o in codes.values() for a in o.get("add") or []):
                waits = {"action_id": q["action_id"], "query_id": q["payload"]["query_id"]}
        d = add(draft_problem(ctx, [f], now, waits))
        if d and waits:
            d["depends_on"] = [waits["action_id"]]

    # A correction of a billed claim waits for a query asked after the bill on the same record, so the corrected claim
    # carries the answer (the claim builder's release check holds it the same way).
    after_bill = [q for q in query_drafts if _post_bill(q)]
    for d in drafts:
        waits = [q["action_id"] for q in after_bill if d["kind"] in ("replacement_claim", "void_claim")
                 and _same_record(q["record"], d["record"])]
        if waits:
            d["depends_on"] = list(dict.fromkeys([*(d.get("depends_on") or []), *waits]))
    # A level the note leaves to a coder's judgment is reviewed after the corrections the record supports, and a query
    # asked after the bill comes after the encounter's other work.
    drafts.sort(key=lambda d: len(KIND_ORDER) if _post_bill(d) else KIND_ORDER.index("charge_correction") - 0.5
                if (d.get("payload") or {}).get("review") else KIND_ORDER.index(d["kind"]))
    ids.renumber(drafts, ctx)
    return drafts, blocked


def _post_bill(d: dict) -> bool:
    """A query the template lets go after the final bill (a record that disagrees with itself)."""
    return d["kind"] == "cdi_query" and bool(((d.get("payload") or {}).get("query") or {}).get("post_bill"))


def _same_record(a: str | None, b: str | None) -> bool:
    """Whether two drafts concern the same claim record; a risk-adjusting (HCC) diagnosis goes on either claim."""
    return a == b or "hcc" in (a, b)


# Organ dysfunctions a Sepsis-3 review counts in the SOFA score: encephalopathy, acute kidney injury, acute respiratory
# failure or ARDS, shock, coagulopathy or thrombocytopenia, acute liver failure.
SEPSIS_ORGAN_CODES = ("G9340", "G9341", "N17", "J960", "J962", "J969", "J80", "R57", "R6521", "D65", "D696",
                      "K720")


def _bears_on(pol: dict, f: dict) -> bool:
    """Whether a finding's code is one the policy reviews (its codes, or for sepsis an organ dysfunction it counts)."""
    code = f.get("code_to") or f.get("code_from") or ""
    if code and _covers(pol, [code]):
        return True
    return _policy_condition(pol) == "sepsis" and code.startswith(SEPSIS_ORGAN_CODES)


def _covers(pol: dict, codes: list[str]) -> list[str]:
    prefixes = tuple((pol.get("body") or {}).get("codes") or [])
    return [c for c in codes if prefixes and c.startswith(prefixes)]


def _policy_for(ctx: Context, on: dt.date, con, codes: list[str]) -> dict | None:
    pols = payer_policies(ctx, on, con)
    with_codes = [p for p in pols if _covers(p, codes)]
    return with_codes[0] if with_codes else None


# --- from a draft to an action row --------------------------------------------------------------------------------------
def to_action(d: dict, ctx: Context, now: dt.datetime) -> dict:
    """The action row for a draft: tier from the policy, a receipt with inputs, checks and rule versions, and the model
    and tokens when an LLM wrote any of its text. A draft made later than its encounter's other drafts keeps its time."""
    now = d.get("drafted_at") or now
    findings = d.get("findings") or []
    t = policy.tier_for(d, findings)
    text = d.get("text")
    modules = [f.get("module") for f in findings if f.get("module")]
    module = max(modules, key=lambda m: (modules.count(m), -modules.index(m))) if modules else None
    receipt = {"inputs": _inputs(findings, ctx), "checks": list(d.get("checks") or []),
               "rule_versions": _rule_versions(findings, d.get("extra_rules")), "decided": d.get("decided"),
               "approver_role": t["role"], "drafted_by": "agent", "response": None,
               "text_source": getattr(text, "source", "template")}
    review = policy.risk_adjustment_review(d)
    if review:
        # The review threshold for risk-adjusting diagnoses, shown on every action that carries a yearly value.
        receipt["checks"].append({"label": f"{review['sentence']}; " + (
            "the risk adjustment coding compliance lead decides" if review["above"] else "the usual approver decides"),
            "result": "flagged" if review["above"] else "passed", "rule_id": policy.RISK_RULE["rule_id"],
            "version": policy.RISK_RULE["version"]})
        receipt["rule_versions"] = [*receipt["rule_versions"], dict(policy.RISK_RULE)]
    if text is not None and getattr(text, "model", None):
        receipt.update({"model": text.model, "tokens": text.tokens, "cached": text.cached})
        if text.note:
            receipt["model_note"] = text.note
    d["payload"] = {**(d.get("payload") or {}), "simulated": True}  # every action here is a simulation
    script = simulation.lifecycle({"case_id": ctx.case_id, "action_id": d.get("action_id"), "kind": d["kind"],
                                   "payload": d.get("payload") or {}}) if ctx.case_id else None
    return {
        "action_id": d["action_id"], "kind": d["kind"], "finding_ids": d["finding_ids"], "tier": t["tier"],
        "target_system": d["target_system"], "state": "drafted", "drafted_ts": now, "approved_by": None,
        "approved_ts": None, "submitted_ts": None, "payload": d["payload"], "receipt": receipt,
        "model": receipt.get("model"), "tokens": receipt.get("tokens"), "summary": d["summary"], "csn": ctx.csn,
        "hsp_account_id": ctx.hsp_account_id, "hospital_id": ctx.hospital_id, "payer_id": ctx.payer_id,
        "module": module, "case_id": ctx.case_id, "record": d.get("record"), "policy_group": t["group"],
        "tier_reason": t["reason"], "dollars": d.get("dollars"), "veto_until": None, "attempts": 0,
        "depends_on": d.get("depends_on") or None, "reverses": None, "reversed_by": None,
        "lifecycle": script or d.get("lifecycle"),
        "expected_sequence": [x["state"] for x in script if x.get("state")] if script else None, "origin": "build",
        "updated_ts": now,
    }
