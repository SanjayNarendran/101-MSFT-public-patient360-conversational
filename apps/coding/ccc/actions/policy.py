"""Tiers, the auto groups, veto windows and the system mode.

Tiers (SPEC 3.5):
- auto: the agent may act alone, only for a validated simple group, and never for anything that adds a diagnosis.
- approve: a person in the right role approves it.
- escalate: a physician advisor, compliance, the risk adjustment coding compliance lead (a risk-adjusting diagnosis
  worth ESCALATE_RISK_ADJUSTMENT a year or more) or a revenue integrity manager decides.

Mode (one for the whole system, set from the UI and stored in action_setting):
- approval: every action waits for a person, auto tier included; an approved action is sent at once.
- auto: auto-tier actions wait out a veto window and then go by themselves unless someone stops them; approve and
  escalate actions still need a person, and once approved they wait out their own veto window before they are sent.
Veto windows: auto 10 s, approve 15 s, escalate 20 s. At most AUTO_OPEN auto-tier windows run at once, a few seconds
apart, so the agent works through a backlog at a pace a person can follow.
"""
from __future__ import annotations

import datetime as dt
import os

MODES = ("approval", "auto")
DEFAULT_MODE = "approval"
PACES = ("demo", "real")
DEFAULT_PACE = "demo"
TIERS = ("auto", "approve", "escalate")
VETO_SECONDS = {"auto": 10, "approve": 15, "escalate": 20}
AUTO_OPEN = 3
AUTO_STAGGER = 3
ESCALATE_DOLLARS = 10_000.0
# House rule: adding a risk-adjusting diagnosis worth this much a year or more (payload.risk_adjustment.amount,
# illustrative) goes to the risk adjustment coding compliance lead: RADV audits cover every Medicare Advantage contract,
# and adding these diagnoses is the highest compliance risk in the set. Additions only (removing an unsupported HCC is
# the compliant direction). Not claim money, so it is judged apart from ESCALATE_DOLLARS.
ESCALATE_RISK_ADJUSTMENT = float(os.environ.get("CCC_ESCALATE_RISK_ADJUSTMENT") or 5_000.0)
RISK_RULE = {"rule_id": "HOUSE-RISK-ADJUSTMENT-REVIEW", "version": "2026-12", "version_id": "HOUSE-RA-REVIEW-2026-12",
             "title": "Large risk adjustment additions go to the coding compliance lead",
             "citation": "House rule: a risk-adjusting diagnosis whose yearly risk adjustment value meets the review "
                         "threshold is decided by the risk adjustment coding compliance lead (RADV audits cover every "
                         "Medicare Advantage contract)."}
SIM = "(Simulated)"

# Groups of simple, deterministic actions. Only a validated group lets the agent act alone; the record of who validated
# it, when and on what sample is shown with the action.
AUTO_GROUPS: dict[str, dict] = {
    "claim_hold_for_review": {
        "title": "Hold an unbilled facility claim while its coding is reviewed",
        "kinds": ["claim_hold"], "validated": True, "validated_on": "2026-11-18",
        "validated_by": f"Revenue integrity committee {SIM}",
        "basis": "A hold delays the claim and changes nothing on it; it is released when the review ends or after 7 days.",
    },
    "code_successor_for_date": {
        "title": "Replace a code that isn't valid on the discharge date with its one-to-one successor in the CMS "
                 "conversion table",
        "kinds": ["coding_change"], "validated": True, "validated_on": "2026-10-05",
        "validated_by": f"Coding quality committee {SIM}",
        "basis": "Same condition, new code; checked against the ICD-10-CM conversion table for the fiscal year.",
    },
    "poa_exempt_blank": {
        "title": "Blank the present-on-admission flag of a code on the CMS exempt list",
        "kinds": ["coding_change"], "validated": True, "validated_on": "2026-10-05",
        "validated_by": f"Coding quality committee {SIM}",
        "basis": "The exempt list for the fiscal year decides it; no clinical judgment is involved.",
    },
    "newborn_birth_status_digit": {
        "title": "Match the newborn's Z38 delivery digit to the mother's delivery record",
        "kinds": ["coding_change"], "validated": False,
        "basis": "Validation sample of 200 under review; a coder approves each one until it passes.",
    },
    "bundled_modifier_59": {
        "title": "Take off a line that a procedure-pair edit bundles when modifier 59 doesn't apply",
        "kinds": ["charge_correction", "replacement_claim"], "validated": False,
        "basis": "Depends on the operative note's anatomy; stays with a person.",
    },
}

ROLES = {
    "cdi_query": "CDI specialist", "coding_change": "Coding quality reviewer", "claim_hold": "Revenue integrity analyst",
    "replacement_claim": "Revenue integrity analyst", "void_claim": "Revenue integrity analyst",
    "appeal": "Denials specialist", "charge_correction": "Charge reviewer", "quality_fix": "Quality analyst",
    "birth_certificate_correction": "Women's services quality coordinator", "problem_list_add": "CDI specialist",
}
ESCALATION_ROLES = {"clinical": "Physician advisor", "refund": "Compliance officer",
                    "dollars": "Revenue integrity manager", "amendment": "Birth registrar supervisor",
                    "status": "Physician advisor", "confidence": "Physician advisor",
                    "risk_adjustment": "Risk adjustment coding compliance lead"}

CLINICAL_DENIALS = {"clinical_validation", "medical_necessity", "clinical", "level_of_care", "drg_downgrade"}


# A correction that raises the expected payment takes two approvers, whichever screen it starts from (the claim builder
# or the command center): the first approves it, then a coding supervisor who isn't the first approver.
SECOND_REVIEW_KINDS = {"replacement_claim", "coding_change", "charge_correction"}
SECOND_REVIEW_ROLE = "Coding supervisor"


def raises_payment(a: dict) -> float | None:
    """The expected payment rise of a claim correction, when it raises payment."""
    if a.get("kind") not in SECOND_REVIEW_KINDS:
        return None
    try:
        change = float((a.get("payload") or {}).get("expected_payment_change"))
    except (TypeError, ValueError):
        return None
    return round(change, 2) if change > 0.005 else None


def second_review(a: dict, events: list[dict]) -> dict | None:
    """{required, reason, role, first_approval: {by, ts} | None, done} for a correction that raises the expected
    payment; None for any other action."""
    rise = raises_payment(a)
    if rise is None:
        return None
    first = next(({"by": (e.get("detail") or {}).get("by"), "ts": e.get("ts"), "via": (e.get("detail") or {}).get("via"),
                   "claim_id": (e.get("detail") or {}).get("claim_id")} for e in events
                  if e.get("state") == "drafted" and (e.get("detail") or {}).get("approval") == 1), None)
    return {"required": True, "reason": f"The correction raises expected payment by ${rise:,.2f}.",
            "role": SECOND_REVIEW_ROLE, "first_approval": first,
            "done": a.get("state") not in ("drafted",) and first is not None}


def is_second_reviewer(by: str | None, role: str | None) -> bool:
    return SECOND_REVIEW_ROLE.lower() in f"{role or ''} {by or ''}".lower()


def approver_for(a: dict) -> str:
    """Who decides an action, in plain words: the role its tier names (an escalation's own role), else the usual role
    for its kind (in Approval mode a person approves auto-tier actions too)."""
    role = (a.get("receipt") or {}).get("approver_role")
    if a.get("tier") == "auto" or not role or role == "Agent":
        return ROLES.get(a.get("kind") or "", "Reviewer")
    return role


def veto_seconds(tier: str) -> int:
    return VETO_SECONDS.get(tier, VETO_SECONDS["approve"])


def veto_until(tier: str, start: dt.datetime) -> dt.datetime:
    return start + dt.timedelta(seconds=veto_seconds(tier))


def _cat(code: str | None) -> str:
    return (code or "")[:3]


def adds_diagnosis(draft: dict) -> bool:
    """True when the action would put a diagnosis on a record that isn't there yet (in any form)."""
    kind, p = draft.get("kind"), draft.get("payload") or {}
    if kind == "problem_list_add":
        return True
    if kind == "coding_change":
        if p.get("add"):
            return True
        return any(_cat(r.get("from")) != _cat(r.get("to")) for r in p.get("replace") or [])
    if kind in ("replacement_claim", "charge_correction"):
        if float((p.get("risk_adjustment") or {}).get("amount") or 0) > 0:
            return True  # a risk-adjusting diagnosis is added
        before = {_cat(d["code"] if isinstance(d, dict) else d) for d in p.get("dx_before") or []}
        after = {_cat(d["code"] if isinstance(d, dict) else d) for d in p.get("dx_after") or []}
        if kind == "charge_correction" and p.get("credit") and p.get("debit"):
            before = {_cat(d) for d in (p["credit"].get("dx") or [])}
            after = {_cat(d) for d in (p["debit"].get("dx") or [])}
        return bool(before and after - before)
    return False


def risk_adjustment_review(draft: dict) -> dict | None:
    """The review threshold applied to a risk-adjusting diagnosis: {above, amount, sentence}, or None when the action
    carries no yearly risk adjustment value. Judged on payload.risk_adjustment.amount, never on `dollars`."""
    ra = (draft.get("payload") or {}).get("risk_adjustment") or {}
    amount = ra.get("amount", ra.get("annual_value"))
    if amount is None:
        return None
    v = float(amount)
    above = v >= ESCALATE_RISK_ADJUSTMENT
    tag = str(ra.get("tag") or "illustrative").lower()
    where = "above" if v > ESCALATE_RISK_ADJUSTMENT else "at" if above else "below"
    sentence = (f"Yearly risk adjustment value of ${abs(v):,.0f} ({tag}) is {where} the "
                f"${ESCALATE_RISK_ADJUSTMENT:,.0f} review threshold")
    if v < 0:
        sentence = f"Yearly risk adjustment value drops ${abs(v):,.0f} ({tag}); a removal isn't held for that review"
    return {"above": above, "amount": v, "threshold": ESCALATE_RISK_ADJUSTMENT, "sentence": sentence}


def simple_group(draft: dict) -> str | None:
    """The auto group the draft belongs to, validated or not; None when it is none of them."""
    kind, p = draft.get("kind"), draft.get("payload") or {}
    types = set(draft.get("finding_types") or [])
    if kind == "claim_hold" and p.get("hold_reason") == "coding review" and not p.get("operation"):
        return "claim_hold_for_review"
    if kind == "coding_change":
        reps, poas = p.get("replace") or [], p.get("poa_changes") or []
        if p.get("add") or p.get("remove") or p.get("resequence"):
            return None
        if reps and not poas and types <= {"invalid_for_date"} and all(r.get("conversion_table") for r in reps):
            return "code_successor_for_date"
        if poas and not reps and all(c.get("exempt") and c.get("to") in (None, "", "1") for c in poas):
            return "poa_exempt_blank"
        if len(reps) == 1 and not poas and all(_cat(r.get("from")) == "Z38" == _cat(r.get("to")) for r in reps):
            return "newborn_birth_status_digit"
    if kind in ("charge_correction", "replacement_claim") and types == {"edit_failure"}:
        return "bundled_modifier_59"
    return None


def escalation(draft: dict, findings: list[dict]) -> tuple[str, str] | None:
    """(reason key, sentence) when the draft goes to someone above the usual approver, else None."""
    kind, p = draft.get("kind"), draft.get("payload") or {}
    review = risk_adjustment_review(draft)
    if review and review["above"]:
        return "risk_adjustment", (f"{review['sentence']}; the risk adjustment coding compliance lead decides "
                                   f"risk-adjusting diagnoses that size.")
    if kind == "cdi_query" and (p.get("query") or {}).get("post_bill") and _risk_adjusting(findings):
        return "risk_adjustment", ("A query after the bill that can add a risk-adjusting diagnosis goes to the risk "
                                   "adjustment coding compliance lead before it is sent.")
    if any((f.get("confidence") or "") == "low" for f in findings):
        return "confidence", "A finding behind it has low confidence."
    if kind == "void_claim":
        return "refund", "Voiding a paid claim creates a refund obligation."
    if any(f.get("type") == "status" for f in findings):
        return "status", "Patient status changes go to the physician advisor."
    if kind in ("coding_change", "replacement_claim"):
        for f in findings:
            documented = any((e.get("kind") or "").startswith("provider_statement") for e in f.get("evidence") or [])
            if f.get("type") == "coded_unsupported" and (documented or f.get("module") == "denials"):
                return "clinical", ("It takes off a diagnosis the provider documented, on clinical grounds; a physician "
                                    "advisor reviews it.")
    if kind == "appeal" and ((p.get("denial") or {}).get("category") in CLINICAL_DENIALS):
        return "clinical", "A clinical denial is appealed with a physician advisor's review."
    if kind == "birth_certificate_correction" and p.get("filed"):
        return "amendment", "The certificate is already registered, so the change is an amendment."
    dollars = draft.get("dollars")
    if dollars is not None and abs(dollars) >= ESCALATE_DOLLARS:
        return "dollars", (f"The change is ${abs(dollars):,.0f}; a revenue integrity manager decides changes of "
                           f"${ESCALATE_DOLLARS:,.0f} or more.")
    return None


def _risk_adjusting(findings: list[dict]) -> bool:
    """Whether the findings are about a risk-adjusting (HCC) diagnosis."""
    return any(f.get("risk_adjustment") or f.get("record") == "hcc" or f.get("type") == "hcc_gap"
               or "hcc" in " ".join(str(r) for r in f.get("critical_reasons") or []).lower() for f in findings)


def tier_for(draft: dict, findings: list[dict]) -> dict:
    """{tier, reason, group, role, validated} for a draft built from these findings."""
    group = simple_group(draft)
    info = AUTO_GROUPS.get(group or "", {})
    # A hold changes nothing on the claim, so the findings' confidence doesn't matter to it; a hold for a status review
    # still goes to the physician advisor, who decides the status.
    status_hold = (draft.get("payload") or {}).get("hold_reason") == "status review"
    # A level review proposes no change: the finding is uncertain by nature, and a coder decides.
    review = bool((draft.get("payload") or {}).get("review"))
    esc = None if (draft.get("kind") == "claim_hold" and not status_hold) or review else escalation(draft, findings)
    if esc:
        key, why = esc
        return {"tier": "escalate", "reason": why, "group": group, "role": ESCALATION_ROLES[key],
                "validated": bool(info.get("validated"))}
    if raises_payment(draft) is not None:
        return {"tier": "approve", "reason": f"It raises the expected payment, so two people approve it, the second a "
                                             f"{SECOND_REVIEW_ROLE.lower()}.", "group": group,
                "role": ROLES.get(draft.get("kind") or "", "Reviewer"), "validated": bool(info.get("validated"))}
    if group and info.get("validated") and not adds_diagnosis(draft):
        return {"tier": "auto", "reason": f"Validated group: {info['title']}.", "group": group,
                "role": "Agent", "validated": True}
    if group and not info.get("validated"):
        why = f"Its group ({info['title'].lower()}) isn't validated yet."
    elif adds_diagnosis(draft):
        why = "It adds a diagnosis, which the agent never does alone."
    elif draft.get("kind") == "cdi_query":
        why = "Queries go out under a CDI specialist's name."
    else:
        why = "A person approves this kind of action."
    return {"tier": "approve", "reason": why, "group": group, "role": ROLES.get(draft.get("kind") or "", "Reviewer"),
            "validated": bool(info.get("validated"))}


def describe() -> dict:
    """The policy as data, for GET /api/mode."""
    return {"tiers": {"auto": "The agent acts alone after the veto window, only for a validated simple group and never "
                              "when the action adds a diagnosis.",
                      "approve": "A person in the right role approves it.",
                      "escalate": "A physician advisor, compliance, the risk adjustment coding compliance "
                                  "lead or a revenue integrity manager decides."},
            "veto_seconds": dict(VETO_SECONDS), "auto_open": AUTO_OPEN, "escalate_dollars": ESCALATE_DOLLARS,
            "escalate_risk_adjustment": ESCALATE_RISK_ADJUSTMENT,
            "auto_groups": [{"group": k, **v} for k, v in AUTO_GROUPS.items()], "roles": dict(ROLES),
            "escalation_roles": dict(ESCALATION_ROLES)}
