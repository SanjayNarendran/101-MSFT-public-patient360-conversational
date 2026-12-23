"""Compliant query checks: validate_query(query) -> violations, against the registry's query_template rule.

The template (rule QUERY-TEMPLATE) follows the AHIMA/ACDIS "Guidelines for Achieving a Compliant Query Practice (2026
Update)" and adds this product's house rules, marked as such in the body: every query with answer options offers both
"Other (please specify)" and "Clinically undetermined", no query is part of a retrospective addendum campaign, and no
query is sent after the claim is final. Version 2026 (from 18 August 2026) has no exception to the last rule. Version
2026.1 (from 15 December 2026) allows one: after the final bill, a query may go out when every condition holds:
    the visit's own recording contradicts or adds to its signed note (indicators cite both: transcript: and note: refs);
    it is one query, to the provider who signed that note, never part of a campaign or batch;
    it is non-leading, with the options Other and Clinically undetermined (the template's other checks);
    the claim is corrected whichever way the answer goes: up, down or unchanged.
A draft claims the exception with
    post_bill = {"reason": "record_conflict", "note_signer": <prov_id of the note's signer>,
                 "earlier_queries": <post-bill queries already sent on this record, so 0>, "correction": "either_way"}
and is addressed to.prov_id = note_signer. When a condition fails, after_final stands and post_bill_conditions says which.

The query, as the provider will receive it (keep finding ids, dollars and other internal fields outside it):
    title          the subject line the provider sees
    question       the nonleading statement
    format         multiple_choice (default when options are given), yes_no or open_ended
    options        answer options: strings or {"label": ...}
    indicators     [{"text": ..., "source": where in the record, ...}]
    condition      what the query is about (internal; checked against the title only)
    new_diagnosis  True when no provider has documented the condition yet
    poa            True for a present-on-admission question
    sent_ts        when it is sent (or drafted_ts); final_ts: when the claim or note became final (None if not yet)
    campaign       True when it is part of a retrospective addendum campaign (batch: True when sent in a batch)
    to             {"prov_id": ...}: who receives it
    post_bill      the post-bill exception's claim (version 2026.1, above)
    previous_answer, new_indicators   for a repeat query about the same condition
Each violation is {code, message, citation, field, rule_id, version}; an empty list means the query complies.
"""
from __future__ import annotations

import copy
import logging
import re
from typing import Any

from ccc import db
from ccc.rules import registry

log = logging.getLogger("ccc.rules.query")

RULE_ID = "QUERY-TEMPLATE"
BRIEF_URL = "https://bok.ahima.org/media/zc0bqdjt/2026_acdis-ahima_compliant-query-practice.pdf"
BRIEF = "AHIMA/ACDIS, Guidelines for Achieving a Compliant Query Practice (2026 Update)"
KAISER_URL = ("https://www.justice.gov/usao-ndca/pr/"
              "kaiser-permanente-affiliates-pay-556m-resolve-false-claims-act-allegations")
BRIEF_2022_URL = ("https://acdis.static.hcprostage.com/system/files/resources/"
                  "ACDIS%20AHIMA%20Guidelines%20for%20a%20Compliant%20Query%202022_addendum%202023.pdf")
BRIEF_2022_SHA256 = "21137471396b8da6fbe992d7d4c7e196b3205999afe0ba328dc0d035f0707853"

TEMPLATE_2026: dict = {
    "source": {"title": "Guidelines for Achieving a Compliant Query Practice (2026 Update)",
               "publisher": "AHIMA and ACDIS", "url": BRIEF_URL, "published": "2026-08"},
    "formats": ["multiple_choice", "yes_no", "open_ended"],
    "options": {
        "other": {"label": "Other (please specify)", "starts_with": ["other"]},
        "undetermined": {"label": "Clinically undetermined",
                         "contains": ["clinically undetermined", "unable to determine", "clinically unable to determine",
                                      "unable to clinically determine", "cannot be clinically determined"]},
        "always_offer": ["other", "undetermined"],
        "min_clinical": 1,
        "emphasis_marks": ["**", "__", "<b>", "<strong>", "<u>", "<mark>", "<em>", "\u2192", "\u21d2", "<--", "-->", "!!"],
        "emphasis_flags": ["emphasis", "recommended", "preferred", "default", "highlight", "selected"],
    },
    "indicators": {"min": 1, "need_source": True},
    "no_payment_or_quality": {
        "words": ["reimbursement", "payment", "paid", "revenue", "dollar", "dollars", "financial", "case mix",
                  "risk adjustment", "risk score", "severity of illness", "risk of mortality", "quality measure",
                  "quality score", "star rating", "denial", "complication or comorbidity", "major complication"],
        "acronyms": ["DRG", "MS-DRG", "APR-DRG", "CC", "MCC", "CC/MCC", "HCC", "RAF", "CMI", "SOI", "PSI", "PSI-90",
                     "HAC", "PC-02", "PC-07", "SEP-1"],
        "money": True,
        "fields": ["dollars_delta", "drg", "price", "weight", "payment_impact", "quality_impact", "hcc", "raf", "impact"],
    },
    "title": {"names_no_diagnosis": True, "compliant_example": "CDI provider query - respiratory status",
              "noncompliant_example": "Query for acute hypoxic respiratory failure"},
    "timing": {"after_final": False, "addendum_campaign": False,
               "house_rule": "Queries go out during the stay or the visit, or after it and before the claim is final."},
    "repeat": {"needs_new_indicators": True},
    "checks": {
        "unknown_format": {"message": "Use a multiple-choice, yes/no or open-ended format.", "cite": "V.II"},
        "yes_no_new_diagnosis": {
            "message": "Ask about a diagnosis no provider has documented as multiple choice; a yes/no question can't "
                       "introduce a new diagnosis.", "cite": "V.II.B (p.12)"},
        "no_clinical_option": {"message": "Offer at least one clinically supported answer besides the open options.",
                               "cite": "V.II.A (p.10), XII.V.D (p.26)"},
        "missing_other": {"message": "Add an option for another explanation, such as \"Other (please specify)\".",
                          "cite": "V.II.A (p.10), XI.II (p.23), XII.V.C (p.26)"},
        "missing_undetermined": {
            "message": "Add the option \"Clinically undetermined\". This product offers it on every query; the brief "
                       "requires it on POA yes/no queries.", "cite": "House rule; brief V.II.A (p.10-11), XII.V.C (p.26)"},
        "missing_indicators": {"message": "List the clinical indicators from the record that prompted the query.",
                               "cite": "V.I.C (p.7)"},
        "indicator_without_source": {"message": "Give the location in the record for every clinical indicator.",
                                     "cite": "VIII.I (p.19), XI.II (p.23)"},
        "mentions_payment_or_quality": {
            "message": "Take out any mention of payment, DRG, risk adjustment or quality measures.",
            "cite": "V.I.B (p.7)"},
        "shows_payment_or_quality": {
            "message": "Remove the payment and quality fields; the provider never sees them.", "cite": "V.I.B (p.7)"},
        "leading_title": {"message": "Name the clinical topic in the title, never the diagnosis in question.",
                          "cite": "V.I.A (p.7), XI.II (p.23)"},
        "emphasis": {"message": "Present the options without emphasis, arrows or a preselected answer.",
                     "cite": "V.II.A (p.10), XI.II (p.23)"},
        "after_final": {"message": "Send queries during the stay or before the claim is final, never after it.",
                        "cite": "House rule; brief IX (p.21), XIII.IV (p.28)"},
        "addendum_campaign": {
            "message": "Don't send queries as a retrospective addendum campaign; query each record while it is open.",
            "cite": "House rule; brief XIII.IV (p.28); DOJ, Kaiser Permanente affiliates settlement, January 2026",
            "url": KAISER_URL},
        "repeat_without_new_indicators": {
            "message": "Repeat a query about the same condition only with new clinical indicators.",
            "cite": "IX (p.20), XI.II (p.23)"},
    },
}

# Version 2026.1 (from 15 December 2026): the 2026 template plus one exception to "never after the final bill".
TEMPLATE_2026_1: dict = copy.deepcopy(TEMPLATE_2026)
TEMPLATE_2026_1["timing"] = {
    "after_final": False, "addendum_campaign": False,
    "house_rule": "Queries go out during the stay or the visit, or after it and before the claim is final. After the "
                  "final bill a query goes out only under the post-bill exception.",
}
TEMPLATE_2026_1["post_bill"] = {
    "allowed": True,
    "reason": "record_conflict",
    "conditions": [
        {"id": "record_conflict", "text": "The visit's own recording contradicts or adds to its signed note."},
        {"id": "to_signer", "text": "The query goes to the provider who signed that note."},
        {"id": "one_query", "text": "It is the only post-bill query on this record."},
        {"id": "no_campaign", "text": "It is never part of a campaign or a batch."},
        {"id": "compliant", "text": "It is non-leading, with the options Other and Clinically undetermined."},
        {"id": "either_way", "text": "The claim is corrected whichever way the answer goes: up, down or unchanged."},
    ],
    "evidence": {"recording": ["transcript"], "note": ["note"]},
    "rationale": "A visit recording that contradicts or adds to the signed note is a conflict inside the encounter's own "
                 "record, which only the note's author can settle. Leaving it unasked keeps a claim that may be wrong in "
                 "either direction. One query to that provider, outside any campaign, with the claim corrected whatever "
                 "the answer, settles the record without searching it for codes.",
    "approved": {"by": "Project orchestrator, for the product owner", "on": "2026-12-16", "requested_by": "E2 (actions)"},
    "sources": [
        {"title": "Guidelines for Achieving a Compliant Query Practice (2022 Update), with the 2023 addendum",
         "publisher": "AHIMA and ACDIS", "url": BRIEF_2022_URL, "sha256": BRIEF_2022_SHA256,
         "where": "Query Policies and Procedures: Timing of Queries (p.14)",
         "says": "Each organization defines when queries may be sent; a query placed after the bill needs a way to "
                 "rebill the encounter when reimbursement changes."},
        {"title": "Guidelines for Achieving a Compliant Query Practice (2026 Update), which supersedes the 2022 update",
         "publisher": "AHIMA and ACDIS", "url": BRIEF_URL,
         "where": "XIII.IV Query workflow and timing (p.28); V (p.7); VII Whom to Query (p.18)",
         "says": "Organizational policy decides whether post-bill queries are permitted and when; a retrospective "
                 "answer goes in an addendum to the record; conflicting documentation goes to the attending provider."},
    ],
}
TEMPLATE_2026_1["checks"] = {
    **TEMPLATE_2026["checks"],
    "after_final": {"message": "Send queries during the stay or before the claim is final; after the final bill only "
                               "under the post-bill exception.", "cite": "House rule; brief XIII.IV (p.28)"},
    "post_bill_conditions": {"message": "The post-bill exception needs every condition met. Not met here",
                             "cite": "House rule (post-bill exception, template 2026.1); brief XIII.IV (p.28)"},
}
TEMPLATES = [("2026-08-18", "2026", TEMPLATE_2026), ("2026-12-15", "2026.1", TEMPLATE_2026_1)]
POST_BILL_UNMET = {
    "record_conflict": "no indicators from both this visit's recording and its signed note",
    "to_signer": "not addressed to the provider who signed the note (post_bill.note_signer)",
    "one_query": "not the only post-bill query on this record (post_bill.earlier_queries must be 0)",
    "no_campaign": "part of a campaign or a batch",
    "compliant": "leading, or without both Other and Clinically undetermined",
    "either_way": "the claim isn't corrected whichever way the answer goes (post_bill.correction = either_way)",
}
_NOT_COMPLIANT = {"unknown_format", "yes_no_new_diagnosis", "no_clinical_option", "missing_other", "missing_undetermined",
                  "emphasis", "mentions_payment_or_quality", "shows_payment_or_quality", "leading_title"}


def _ref_table(indicator: Any) -> str | None:
    ref = indicator.get("ref") if isinstance(indicator, dict) else None
    if isinstance(ref, dict):
        return ref.get("table")
    return str(ref).partition(":")[0] if ref else None


def post_bill_unmet(query: dict, body: dict, codes: set[str], fmt: str) -> list[str] | None:
    """For a query sent after the final bill: None when the template has no exception or the query doesn't claim it,
    [] when every condition of the exception holds, else the conditions not met."""
    rule = body.get("post_bill") or {}
    claim = query.get("post_bill")
    if not rule.get("allowed") or not claim:
        return None
    claim = claim if isinstance(claim, dict) else {"reason": str(claim)}
    unmet = []
    tables = {_ref_table(i) for i in query.get("indicators") or []}
    ev = rule["evidence"]
    if claim.get("reason") != rule["reason"] or not (tables & set(ev["recording"]) and tables & set(ev["note"])):
        unmet.append("record_conflict")
    to = query.get("to")
    to = to.get("prov_id") if isinstance(to, dict) else query.get("prov_id")
    if not claim.get("note_signer") or str(to) != str(claim["note_signer"]):
        unmet.append("to_signer")
    if claim.get("earlier_queries") != 0:
        unmet.append("one_query")
    if (query.get("campaign") or query.get("addendum_campaign") or query.get("batch")
            or int(query.get("batch_size") or 1) > 1):
        unmet.append("no_campaign")
    if fmt == "open_ended" or codes & _NOT_COMPLIANT:
        unmet.append("compliant")
    if claim.get("correction") != "either_way":
        unmet.append("either_way")
    return unmet


_OPTION_KEYS = ("label", "text", "value")


def _label(opt: Any) -> str:
    if isinstance(opt, dict):
        return str(next((opt[k] for k in _OPTION_KEYS if opt.get(k)), ""))
    return str(opt or "")


def _fold(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def builtin(on_date: Any = None) -> tuple[dict, str]:
    """The built-in template body in force on a date (the registry's copy when there is no database)."""
    d = registry.to_date(on_date) or db.now().date()
    body, version = TEMPLATES[0][2], TEMPLATES[0][1]
    for start, v, b in TEMPLATES:
        if d >= registry.to_date(start):
            body, version = b, v
    return body, version


def template(on_date: Any = None, con: Any = None) -> tuple[dict, str]:
    """The query_template body in force on `on_date` (default today) and its version; the built-in body for that date
    when the registry has none or the database isn't available."""
    try:
        found = registry.rules_for("all", on_date or db.now().date(), mode="reprice", kind="query_template", con=con)
        if found:
            return found[0]["body"], found[0]["version"]
    except Exception as e:  # noqa: BLE001 - the checks must run without a database too
        log.debug("query template from registry unavailable: %s", e)
    return builtin(on_date)


def validate_query(query: dict, template_body: dict | None = None, on_date: Any = None, con: Any = None) -> list[dict]:
    """The ways `query` breaks the query template; [] when it complies. See the module docstring for the fields."""
    if template_body is not None:
        body, version = template_body, "given"
    else:
        body, version = template(on_date or query.get("sent_ts") or query.get("drafted_ts"), con=con)
    checks = body["checks"]
    out: list[dict] = []

    def hit(code: str, field: str, detail: str | None = None) -> None:
        c = checks[code]
        msg = c["message"] + (f" ({detail})" if detail else "")
        cite = c["cite"] if c["cite"].startswith("House rule") else f"{BRIEF} {c['cite']}"
        out.append({"code": code, "message": msg, "citation": cite, "url": c.get("url") or body["source"]["url"],
                    "field": field, "rule_id": RULE_ID, "version": version})

    options = list(query.get("options") or [])
    labels = [_label(o) for o in options]
    fmt = query.get("format") or ("multiple_choice" if options else "open_ended")
    opt = body["options"]
    if fmt not in body["formats"]:
        hit("unknown_format", "format", str(fmt))

    if fmt == "yes_no" and query.get("new_diagnosis"):
        hit("yes_no_new_diagnosis", "format")

    def is_other(lbl: str) -> bool:
        return any(_fold(lbl).startswith(w) for w in opt["other"]["starts_with"])

    def is_undetermined(lbl: str) -> bool:
        return any(w in _fold(lbl) for w in opt["undetermined"]["contains"])

    if fmt != "open_ended":
        clinical = [lbl for lbl in labels if lbl.strip() and not is_other(lbl) and not is_undetermined(lbl)]
        if fmt == "multiple_choice" and len(clinical) < opt["min_clinical"]:
            hit("no_clinical_option", "options")
        if "other" in opt["always_offer"] and not any(is_other(lbl) for lbl in labels):
            hit("missing_other", "options")
        if ("undetermined" in opt["always_offer"] or (fmt == "yes_no" and query.get("poa"))) and not any(
                is_undetermined(lbl) for lbl in labels):
            hit("missing_undetermined", "options")
        marks = [m for m in opt["emphasis_marks"] if any(m in lbl for lbl in labels)]
        flagged = [o for o in options if isinstance(o, dict) and any(o.get(f) for f in opt["emphasis_flags"])]
        if marks or flagged:
            hit("emphasis", "options", ", ".join(marks + [f"flag on \"{_label(o)}\"" for o in flagged]))
    else:
        clinical = []

    indicators = list(query.get("indicators") or [])
    rules_ind = body["indicators"]
    if len(indicators) < rules_ind["min"]:
        hit("missing_indicators", "indicators")
    elif rules_ind["need_source"]:
        missing = [i for i, ind in enumerate(indicators) if not (isinstance(ind, dict) and str(ind.get("source") or "").strip())]
        if missing:
            hit("indicator_without_source", "indicators", f"{len(missing)} of {len(indicators)} without a source")

    npq = body["no_payment_or_quality"]
    authored = " \n ".join([str(query.get("title") or ""), str(query.get("question") or ""), str(query.get("text") or "")]
                           + labels)
    indicator_text = " \n ".join(str(i.get("text") if isinstance(i, dict) else i) for i in indicators)
    found = [w for w in npq["words"] if re.search(rf"\b{re.escape(w)}\b", authored, re.I)]
    found += [a for a in npq["acronyms"] if re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", authored)]
    if npq.get("money") and re.search(r"\$\s?\d", authored + indicator_text):
        found.append("$ amount")
    if found:
        hit("mentions_payment_or_quality", "question", ", ".join(dict.fromkeys(found)))
    shown = [f for f in npq["fields"] if query.get(f) not in (None, "", [], {})]
    if shown:
        hit("shows_payment_or_quality", "fields", ", ".join(shown))

    title = _fold(str(query.get("title") or ""))
    if title and body["title"]["names_no_diagnosis"]:
        named = [t for t in [str(query.get("condition") or "")] + clinical if len(_fold(t)) >= 4 and _fold(t) in title]
        if named:
            hit("leading_title", "title", named[0])

    sent = registry.to_ts(query.get("sent_ts") or query.get("drafted_ts"))
    final = registry.to_ts(query.get("final_ts"))
    if not body["timing"]["after_final"] and sent and final and sent >= final:
        unmet = post_bill_unmet(query, body, {v["code"] for v in out}, fmt)
        if unmet != []:  # the general rule stands unless the exception's every condition holds
            hit("after_final", "sent_ts")
            if unmet:
                hit("post_bill_conditions", "post_bill", "; ".join(f"{k}: {POST_BILL_UNMET[k]}" for k in unmet))
    if not body["timing"]["addendum_campaign"] and (query.get("campaign") or query.get("addendum_campaign")):
        hit("addendum_campaign", "campaign")

    if body["repeat"]["needs_new_indicators"] and query.get("previous_answer") and not query.get("new_indicators"):
        hit("repeat_without_new_indicators", "previous_answer")
    return out
