"""The actions as Epic actions, for Patient 360's Coding tab and the command center's worklist (DEMO.md).

Each action gets the name a coder, CDI specialist or biller knows it by in Epic, the hospital account (HAR), encounter
(CSN) and claim it touches, the patient, whose turn it is and its status in plain words, and the links that open its
finding in Patient 360 and in the command center. The demo shows the actions on five Patient 360 patients only
(scope=demo): the reference cases, re-homed onto those patients.

The bases of both links and the demo patients come from the environment (CCC_P360_BASE, CCC_WORKLIST_BASE,
CCC_DEMO_PATIENTS); the defaults are the local ones in DEMO.md.
"""
from __future__ import annotations

import os
from typing import Any

from ccc import db, paths
from ccc.actions import plain, policy

# The Epic action each kind of action is, in the words of the people who work it.
EPIC_ACTION = {
    "coding_change": "Coding work queue item",
    "cdi_query": "In Basket query to the physician",
    "replacement_claim": "Claim correction through the clearinghouse",
    "void_claim": "Claim correction through the clearinghouse",
    "charge_correction": "Charge correction",
    "quality_fix": "Quality abstraction fix",
    "birth_certificate_correction": "Birth certificate worksheet fix",
    "problem_list_add": "Problem list update",
    "claim_hold": "Bill hold on the hospital account",
    "appeal": "Denial appeal to the payer",
}
# What happens in Epic once the action is approved, one line each.
EPIC_STEP = {
    "coding_change": "Assign or correct the codes on the hospital account (HAR) in the coding work queue",
    "cdi_query": "Send a documentation query to the physician's In Basket",
    "replacement_claim": "Send a replacement claim (frequency 7) through the clearinghouse",
    "void_claim": "Void the claim (frequency 8) through the clearinghouse",
    "charge_correction": "Credit and rebill the charge on the account",
    "quality_fix": "Correct the abstracted data before the QRDA I file goes to CMS",
    "birth_certificate_correction": "Correct the birth certificate worksheet item with the birth registrar",
    "problem_list_add": "Add the condition to the problem list for the treating clinician to review",
    "claim_hold": "Hold the claim on the hospital account until the coding work is done",
    "appeal": "Send the appeal packet through the payer's portal",
}
# A correction to a signed document goes to its author, never as a direct edit.
ADDENDUM_STEP = ("Send an addendum request to the signed document's author through In Basket; the record is corrected "
                 "when the author signs the addendum")
REVIEW_STEP = "Review the visit level in the coding work queue; the claim changes only if the coder changes the level"
# Who carries the action out once it is approved (the approver decides first).
ACTOR = {
    "coding_change": "Coder", "cdi_query": "Physician", "replacement_claim": "Billing specialist",
    "void_claim": "Billing specialist", "charge_correction": "Charge reviewer", "quality_fix": "Quality abstractor",
    "birth_certificate_correction": "Birth registrar", "problem_list_add": "Treating physician",
    "claim_hold": "Billing specialist", "appeal": "Denials specialist",
}
STATUS = {"drafted": "Waiting for approval", "approved": "Approved", "submitted": "Sent", "retrying": "Sending again",
          "acknowledged": "Received", "rejected": "Rejected, needs a fix", "done": "Done", "withdrawn": "Withdrawn"}
RECEIVED = {
    "coding_change": "In the coding work queue", "cdi_query": "In the physician's In Basket",
    "replacement_claim": "Accepted by the clearinghouse", "void_claim": "Accepted by the clearinghouse",
    "charge_correction": "In the charge review work queue", "quality_fix": "Received by CMS",
    "birth_certificate_correction": "With the birth registrar", "problem_list_add": "On the clinician's review list",
    "claim_hold": "On hold", "appeal": "With the payer",
}
DEMO_PATIENTS = ("Z1001644", "Z1002941", "Z1003261", "Z1009001", "Z1009002")


def demo_patients() -> tuple[str, ...]:
    raw = os.environ.get("CCC_DEMO_PATIENTS")
    return tuple(p.strip() for p in raw.split(",") if p.strip()) if raw else DEMO_PATIENTS


def p360_base() -> str:
    return os.environ.get("CCC_P360_BASE", "http://127.0.0.1:5178").rstrip("/")


def worklist_base() -> str:
    return os.environ.get("CCC_WORKLIST_BASE", "http://127.0.0.1:8774").rstrip("/")


def demo_where(alias: str = "a") -> str:
    """SQL for an action on a demo patient: a reference case's, or one whose encounter belongs to a demo patient."""
    return (f"({alias}.case_id IS NOT NULL OR {alias}.csn IN (SELECT CAST(csn AS VARCHAR) FROM encounter WHERE "
            f"pat_id IN (SELECT unnest(?))))")


def patient_where(alias: str = "a") -> str:
    """SQL for an action on these patients (two parameters: the PAT_IDs, then the demo encounters mapped to them)."""
    return (f"({alias}.csn IN (SELECT CAST(csn AS VARCHAR) FROM encounter WHERE pat_id IN (SELECT unnest(?))) OR "
            f"{alias}.csn IN (SELECT unnest(?)))")


def _demo():
    """The engines' demo layer (ccc.reconcile.demo): the Patient 360 patient and episode of each demo encounter."""
    try:
        from ccc.reconcile import demo
    except Exception:  # noqa: BLE001 - without it the encounter table's own patient stands
        return None
    return demo


def demo_csns(patients: list[str]) -> list[str]:
    """The demo encounters the engines map to these patients (before the re-homed cases reach the database)."""
    d = _demo()
    mapping = getattr(d, "CSN_PATIENT", {}) if d else {}
    return sorted(c for c, p in mapping.items() if p in set(patients)) or [""]


def demo_patient(enc: dict) -> str | None:
    d = _demo()
    try:
        return d.patient_of(enc) if d else None
    except Exception:  # noqa: BLE001
        return None


def demo_episode(enc: dict) -> int | None:
    d = _demo()
    try:
        return d.episode_of(enc) if d else None
    except Exception:  # noqa: BLE001
        return None


# --- the episodes, from the engines' export for Patient 360 -----------------------------------------------------------
EXPORT = paths.DATA / "export" / "p360"
_EPISODES: dict[str, Any] = {"mtime": None, "by_finding": {}}


def episodes() -> dict[str, int]:
    """finding_id -> episode_id from p360_coding_finding (the episode is the engines', never derived here)."""
    f = EXPORT / "p360_coding_finding.parquet"
    try:
        mtime = f.stat().st_mtime
    except OSError:
        return {}
    if _EPISODES["mtime"] != mtime:
        import duckdb
        with duckdb.connect() as con:
            rows = con.execute("SELECT finding_id, episode_id FROM read_parquet(?)", [str(f)]).fetchall()
        _EPISODES.update(mtime=mtime, by_finding={str(k): v for k, v in rows if v is not None})
    return _EPISODES["by_finding"]


def episode_of(finding_ids: list[str]) -> int | None:
    eps = episodes()
    return next((eps[f] for f in finding_ids or [] if f in eps), None)


# --- what a page of actions needs, one query each ---------------------------------------------------------------------
def load(con, actions: list[dict]) -> dict[str, Any]:
    """Patients by encounter, the claims the page's accounts and charges are on, and its findings' statuses."""
    csns = sorted({str(a.get("csn")) for a in actions if a.get("csn") is not None}
                  | {str((a.get("payload") or {}).get("baby_csn")) for a in actions
                     if (a.get("payload") or {}).get("baby_csn")})
    tables = db.tables(con)
    pats: dict[str, str] = {}
    eps: dict[str, int] = {}
    case_of = {str(a["csn"]): a["case_id"] for a in actions if a.get("case_id") and a.get("csn") is not None}
    if csns and "encounter" in tables:
        for r in db.rows("SELECT CAST(csn AS VARCHAR) AS csn, pat_id, setting, admit_ts, discharge_ts FROM encounter "
                         "WHERE CAST(csn AS VARCHAR) IN (SELECT unnest(?))", [csns], con=con):
            pats[r["csn"]] = r["pat_id"]
            if r["csn"] in case_of:
                # A demo encounter: the Patient 360 patient and episode are the engines' (DEMO.md).
                enc = {**r, "case_id": case_of[r["csn"]]}
                pats[r["csn"]] = demo_patient(enc) or r["pat_id"]
                ep = demo_episode(enc)
                if ep is not None:
                    eps[r["csn"]] = ep
    hars = sorted({str(a["hsp_account_id"]) for a in actions if a.get("hsp_account_id")})
    facility: dict[str, str] = {}
    pro: dict[str, str] = {}
    if "claim" in tables and hars:
        # The account's latest facility claim (a replacement after the original).
        for r in db.rows("SELECT claim_id, CAST(hsp_account_id AS VARCHAR) AS har FROM claim WHERE kind = '837I' AND "
                         "CAST(hsp_account_id AS VARCHAR) IN (SELECT unnest(?)) ORDER BY submitted_ts NULLS FIRST, "
                         "claim_id", [hars], con=con):
            facility[r["har"]] = r["claim_id"]
    # A charge correction drafted before it carried its claim: the demo's own are looked up (the claim table is large).
    charges = sorted({str((a.get("payload") or {}).get("charge_id")) for a in actions
                      if a.get("kind") == "charge_correction" and a.get("case_id")
                      and (a.get("payload") or {}).get("charge_id") and not (a.get("payload") or {}).get("claim_id")})
    if "claim" in tables and charges:
        rows = db.rows("SELECT c.claim_id, x.charge_id FROM claim c, LATERAL (SELECT unnest(CAST(json_extract_string("
                       "c.charge_ids, '$[*]') AS VARCHAR[])) AS charge_id) x WHERE c.kind = '837P' AND x.charge_id IN "
                       "(SELECT unnest(?)) ORDER BY c.submitted_ts NULLS FIRST, c.claim_id", [charges], con=con)
        for r in rows:
            pro[r["charge_id"]] = r["claim_id"]
    fids = sorted({f for a in actions for f in a.get("finding_ids") or []})
    status = {r["finding_id"]: r["status"] for r in db.rows(
        "SELECT finding_id, coalesce(status, 'open') AS status FROM finding WHERE finding_id IN (SELECT unnest(?))",
        [fids], con=con)} if fids and "finding" in tables else {}
    return {"patients": pats, "episodes": eps, "facility_claims": facility, "pro_claims": pro,
            "finding_status": status}


def claim_of(a: dict, cache: dict[str, Any]) -> str | None:
    p = a.get("payload") or {}
    if p.get("original_claim_id") or p.get("claim_id"):
        return p.get("original_claim_id") or p.get("claim_id")
    if a.get("kind") == "charge_correction" and p.get("charge_id"):
        return (cache.get("pro_claims") or {}).get(str(p["charge_id"]))
    if a.get("kind") in ("coding_change", "cdi_query", "claim_hold", "charge_correction") and a.get("hsp_account_id"):
        return (cache.get("facility_claims") or {}).get(str(a["hsp_account_id"]))
    return None


def who_acts(a: dict) -> str | None:
    """Whose turn it is: the approver while the action waits for a decision or a fix, then whoever carries it out in
    Epic or outside it (the physician answering a query, the clearinghouse with a claim); no one once it is settled."""
    st, kind, p = a.get("state"), a.get("kind") or "", a.get("payload") or {}
    if st in ("done", "withdrawn"):
        return None
    if st in ("drafted", "rejected"):
        return policy.approver_for(a)
    if kind == "cdi_query":
        return plain._doctor(((p.get("query") or {}).get("to") or {}).get("name")) or ACTOR[kind]
    if p.get("request") == "addendum":
        return plain._doctor((p.get("author") or {}).get("name")) or "The document's author"
    payer = plain.PAYERS.get(a.get("payer_id") or "") or p.get("payer") or "Payer"
    if st in ("submitted", "retrying", "acknowledged") and kind in ("replacement_claim", "void_claim"):
        return "Clearinghouse" if st != "acknowledged" else payer
    if st == "acknowledged" and kind == "appeal":
        return payer
    return ACTOR.get(kind)


def status_label(a: dict, next_step: str | None = None) -> str:
    st, kind = a.get("state") or "", a.get("kind") or ""
    if (a.get("payload") or {}).get("request") == "addendum" and st in ("submitted", "acknowledged"):
        return "Sent to the author's In Basket" if st == "submitted" else "Opened by the author"
    if st == "acknowledged":
        rec = a.get("receipt") or {}
        if kind == "cdi_query" and (rec.get("response") or {}).get("status") == "answered":
            return "Answered, waiting for the physician's signature"
        return RECEIVED.get(kind, STATUS[st])
    if st == "approved" and next_step and next_step.startswith("Waits for"):
        return "Approved, waiting"
    if st == "submitted" and kind in EPIC_ACTION:
        return {"cdi_query": "Sent to the physician's In Basket", "replacement_claim": "Sent to the clearinghouse",
                "void_claim": "Sent to the clearinghouse", "appeal": "Sent to the payer",
                "quality_fix": "Sent to CMS", "birth_certificate_correction": "Sent to the birth registrar"}.get(
            kind, STATUS[st])
    return STATUS.get(st, st)


def fields(a: dict, cache: dict[str, Any], next_step: str | None = None) -> dict:
    """The Epic view of one action (added to every served action)."""
    kind = a.get("kind") or ""
    p = a.get("payload") or {}
    csn = str(a["csn"]) if a.get("csn") is not None else None
    pat = (cache.get("patients") or {}).get(csn or "") or p.get("pat_id")
    finding = (a.get("finding_ids") or [None])[0]
    step = ADDENDUM_STEP if p.get("request") == "addendum" else REVIEW_STEP if p.get("review") else \
        EPIC_STEP.get(kind)
    return {
        "epic_action": EPIC_ACTION.get(kind, kind.replace("_", " ").capitalize()),
        "epic_step": step, "pat_id": pat, "har": a.get("hsp_account_id"), "csn": csn,
        "claim_id": claim_of(a, cache), "who_acts": who_acts(a), "status_label": status_label(a, next_step),
        "finding_id": finding,
        "episode_id": (cache.get("episodes") or {}).get(csn or "") or episode_of(a.get("finding_ids") or []),
        # What the actions have made of each finding so far: open, in_progress or resolved (store.finding_status).
        "finding_status": {f: (cache.get("finding_status") or {}).get(f) for f in a.get("finding_ids") or []},
        "p360_url": f"{p360_base()}/p/{pat}?tab=coding&e={finding}" if pat and finding else None,
        "worklist_url": f"{worklist_base()}/#/worklist?f={finding}" if finding else None,
    }


def query_text(a: dict) -> str | None:
    """What the provider reads in In Basket, as plain text: a query (question, indicators with their sources and times,
    and the options) or a request to amend a signed document. None for other actions."""
    p = a.get("payload") or {}
    if a.get("kind") == "cdi_query" and p.get("query"):
        q = p["query"]
        lines = [f"To: {(q.get('to') or {}).get('name') or 'the attending physician'}",
                 f"Subject: {q.get('title') or 'CDI provider query'}", "", q.get("question") or "", "",
                 "Clinical indicators:"]
        lines += [f"- {i.get('text')}" + (f" ({i['source']})" if i.get("source") else "")
                  for i in q.get("indicators") or [] if isinstance(i, dict)]
        lines += ["", "Options (choose one):"]
        lines += [f"( ) {o if isinstance(o, str) else o.get('label')}" for o in q.get("options") or []]
        return "\n".join(lines)
    if p.get("request") == "addendum":
        who = (p.get("author") or {}).get("name") or "the author"
        doc, _, signed = str(p.get("document") or "signed document").partition(", signed ")
        field = str(p.get("field") or "entry").replace("OB history at delivery admission", "OB history at admission")
        return "\n".join([
            f"To: {who}", f"Subject: Addendum request for your {doc}" + (f" (signed {signed})" if signed else ""), "",
            f"Your {doc} records the {field} as {p.get('from')}. The prenatal record shows {p.get('to')}.", "",
            "If you agree that the entry should change, please correct it in an addendum to the note. If it is "
            "correct as written, please reply so."])
    return None
