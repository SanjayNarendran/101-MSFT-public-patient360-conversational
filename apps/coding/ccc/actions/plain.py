"""Plain words for the views (owner E2), worked out when an action is served: each event line leads with what
happened, with the EDI and HL7 references kept apart in `edi` (the view shows them muted); target systems and record
references in words; and how a replacement claim's payment change follows from the payer's allowed amount.

    plain.load(con, actions)                      # payers and notes the page needs, one query each
    plain.event_line(action, event)               # ("Rejected, missing Blue Cross and Blue Shield of North
                                                  #  Carolina's original claim number", "277CA A7:21 / 464 · REF*F8")
    plain.target_label("clearinghouse:837P")      # "Clearinghouse · 837P"
    plain.ref_label("note:c2-n01")                # "ED provider note, Dr. Okoro, signed 12/02 14:31"
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from ccc import db
from ccc.actions import clock
from ccc.actions import indicators as ind

TARGETS = {"epic:inbasket": "Epic In Basket", "epic:coding": "Epic coding", "epic:claims": "Epic claim edit",
           "epic:charges": "Epic charge router", "epic:problem_list": "Epic problem list",
           "cms:hqr": "CMS Hospital Quality Reporting", "ncdave:facility_worksheet": "NCDAVE birth registrar"}
NOTE_NAMES = {"ed": "ED provider note", "hp": "H&P", "progress": "Progress note", "consult": "Consult note",
              "op": "Operative note", "procedure": "Procedure note", "discharge": "Discharge summary",
              "clinic": "Visit note", "delivery": "Delivery summary", "anesthesia": "Anesthesia note",
              "nursing": "Nursing note", "dietitian": "Dietitian note", "addendum": "Addendum"}
TABLES = {"pro_charge": "Charge", "claim": "Claim", "remit": "Payment notice (835) for claim", "account_px":
          "Procedure on account", "account_dx": "Diagnosis on account", "account_lines": "Facility claim line on account",
          "account_drg": "DRG on account", "hsp_account": "Account", "encounter": "Encounter",
          "ob_delivery": "Delivery record", "ob_episode": "Prenatal record", "cdi_query": "Query", "orders": "Order",
          "problem_list": "Problem list", "birth_certificate": "Birth certificate worksheet", "ecqm": "eCQM data",
          "reprice": "Repricing for account"}
PAYERS: dict[str, str] = {}
NOTES: dict[str, dict] = {}


def load_payers(con) -> None:
    """Each payer by the name its claims carry: the payer's name in the coding DB, which the Patient 360 export writes
    as Clarity's PAYOR_NAME (CLARITY_EPM). Kept for the process."""
    if not PAYERS and "payer" in db.tables(con):
        PAYERS.update({r["payer_id"]: r["name"] for r in db.rows("SELECT payer_id, name FROM payer", con=con)
                       if r.get("name")})


def load(con, actions: Iterable[dict]) -> None:
    """The payer names and note facts a page of actions needs, one query each, kept for later pages."""
    actions = list(actions)
    load_payers(con)
    ids = sorted({ind.parse_ref(r)["name"] for a in actions for r in _refs(a) if str(r).startswith("note:")}
                 - set(NOTES) - {None})
    if ids and "note" in db.tables(con):
        prov = {}
        if "provider" in db.tables(con):
            prov = {p["prov_id"]: p.get("name") for p in db.rows("SELECT prov_id, name FROM provider", con=con)}
        for n in db.rows("SELECT note_id, kind, author_id, signed_ts, service_from FROM note WHERE note_id IN "
                         "(SELECT unnest(?))", [ids], con=con):
            NOTES[n["note_id"]] = {**n, "author": prov.get(n.get("author_id"))}


def _refs(a: dict) -> list[str]:
    out, stack = [], [a.get("payload") or {}, a.get("receipt") or {}]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if isinstance(x.get("ref"), str):
                out.append(x["ref"])
            stack += [v for v in x.values() if isinstance(v, (dict, list))]
        elif isinstance(x, list):
            stack += [v for v in x if isinstance(v, (dict, list))]
    return out


def payer_name(a: dict) -> str:
    return PAYERS.get(a.get("payer_id") or "") or "the payer"


def target_label(target: str | None) -> str:
    t = target or ""
    if t in TARGETS:
        return TARGETS[t]
    if t.startswith("clearinghouse:"):
        return f"Clearinghouse \u00b7 {t.split(':', 1)[1]}"
    if t.startswith("payer:"):
        return PAYERS.get(t.split(":", 1)[1]) or t.split(":", 1)[1]
    if t.startswith("ncdave:"):
        return "NCDAVE birth registrar"
    return t


def _doctor(name: str | None) -> str | None:
    if not name:
        return None
    last = name.split(",")[0].split()[-1]
    return f"Dr. {last}" if ", MD" in name or ", DO" in name or "MD" in name.split()[-1:] else name.split(",")[0]


def _when(x: Any) -> str:
    t = clock.ts(x)
    return f"{t:%m/%d} {t:%H:%M}" if t else ""


def ref_label(ref: str | None) -> str | None:
    """A record reference in words: what it is, whose, and when."""
    if not ref:
        return None
    r = ind.parse_ref(ref)
    table, name = r["table"], r["name"]
    if table == "note":
        n = NOTES.get(name or "") or {}
        kind = NOTE_NAMES.get(n.get("kind") or "", "Note")
        who = _doctor(n.get("author"))
        if n and not n.get("signed_ts"):
            return f"Draft {kind.lower()}{', ' + who if who else ''}, not yet signed"
        when = _when(n.get("signed_ts"))
        return f"{kind}{', ' + who if who else ''}{', signed ' + when if when else ''}"
    if table == "transcript":
        word = "Recording"
        return f"{word}, turn {r['turn']}" if r.get("turn") is not None else word
    if table in ("lab", "flowsheet"):
        labels = ind.LAB_LABELS if table == "lab" else ind.FLOW_LABELS
        what = labels.get(name or "", (name or "").replace("_", " "))
        what = what if what[1:2].isupper() else what[:1].upper() + what[1:]
        return f"{what}{' result' if table == 'lab' else ''}, {_when(r['ts'])}".rstrip(", ")
    if table == "mar":
        return f"Given {name}, {_when(r['ts'])}".rstrip(", ")
    if table == "orders":
        return f"{(name or 'order').capitalize()} order, {_when(r['ts'])}".rstrip(", ")
    if table in TABLES:
        part = r.get("part") or ""
        line = f", line {part}" if part.isdigit() else ""
        return f"{TABLES[table]} {name or ''}".strip() + line
    return f"{(table or 'record').replace('_', ' ').capitalize()} {name or ''}".strip()


def label_refs(obj: Any) -> Any:
    """A copy of a payload or receipt with a ref_label beside every ref."""
    if isinstance(obj, dict):
        out = {k: label_refs(v) for k, v in obj.items()}
        if isinstance(obj.get("ref"), str) and "ref_label" not in obj:
            out["ref_label"] = ref_label(obj["ref"])
        return out
    if isinstance(obj, list):
        return [label_refs(v) for v in obj]
    return obj


# --- event lines -------------------------------------------------------------------------------------------------------
def _money(v: Any) -> str:
    try:
        return f"${abs(float(v)):,.2f}"
    except (TypeError, ValueError):
        return ""


def note_name(where: str | None) -> str:
    """'Office visit note for 12/14/2026, signed after the answers' -> 'the office visit note for 12/14/2026'."""
    w = re.split(r",\s*signed\b", str(where or "the note"))[0].strip()
    if re.match(r"(the|an?|her|his|their)\b", w, re.I):
        return w[:1].lower() + w[1:]
    return "the " + w[:1].lower() + w[1:]


def _who(a: dict, d: dict) -> str:
    name = d.get("answered_by") or (((a.get("payload") or {}).get("query") or {}).get("to") or {}).get("name")
    return _doctor(name) or "The provider"


CREDENTIALED = re.compile(r"\b[A-Z][a-z]+ (?:[A-Z]\. )?([A-Z][A-Za-z'-]+), (?:MD|DO)\b")


def _strip_codes(msg: str) -> str:
    m = re.sub(r"^(999|277CA|835|HL7 ACK \w+|DFT\^P03)\b[:;,]?\s*", "", msg.strip())
    m = CREDENTIALED.sub(lambda x: f"Dr. {x.group(1)}", m)
    return m[:1].upper() + m[1:] if m else m


def event_line(a: dict, e: dict) -> tuple[str, str | None]:
    """(what happened in plain words, the EDI or HL7 references or None)."""
    d = e.get("detail") or {}
    st = e.get("state") or ""
    p = a.get("payload") or {}
    kind = a.get("kind") or ""
    payer = payer_name(a)
    mt = d.get("message_type") or d.get("transaction")
    code = d.get("code") or d.get("stc")
    claim = kind in ("replacement_claim", "void_claim")
    if claim and mt == "999":
        ok = str(d.get("status") or "accepted") == "accepted" or str(d.get("ack_999") or "").startswith("IK5*A")
        return ("Accepted by the clearinghouse" if ok else "Rejected by the clearinghouse's format check",
                f"999 {code or d.get('ack_999') or ''}".strip())
    if claim and mt == "277CA":
        stc = d.get("stc") or code
        if st == "rejected":
            renumbered = "current number" in str(d.get("reason") or "")
            return (f"Rejected, {payer} has renumbered the original claim" if renumbered else
                    f"Rejected, missing {payer}'s original claim number", f"277CA {stc} \u00b7 REF*F8")
        return f"Accepted by {payer} for processing", f"277CA {stc}"
    if claim and mt == "835":
        before, after = d.get("original_paid"), d.get("new_paid")
        edi = f"835 {d.get('code') or ('CLP02 22' if p.get('frequency') == '8' else 'CLP02 22 and 1')}"
        if p.get("frequency") == "8":
            return (f"{payer} reversed its payment{' of ' + _money(before) if before is not None else ''}", edi)
        if before is not None and after is not None:
            return f"{payer} paid the corrected claim, {_money(after)} in place of {_money(before)}", edi
        return f"{payer} paid the corrected claim", edi
    if claim and st == "submitted" and d.get("transaction") in ("837P", "837I"):
        ref = d.get("ref_f8")  # as sent: an event keeps no empty values, so a missing one went out empty
        what = "the void" if p.get("frequency") == "8" else "the corrected claim"
        edi = f"{d['transaction']} frequency {d.get('clm05_3') or p.get('frequency')} \u00b7 REF*F8 {ref or 'empty'}"
        if d.get("ack_999"):  # the clearinghouse's 999 came with the send
            return (f"Sent {what}; accepted by the clearinghouse",
                    f"{edi} \u00b7 999 {str(d['ack_999']).split(' ')[0]}")
        return f"Sent {what} to the clearinghouse", edi
    if st == "retrying":
        value = d.get("ref_f8")
        if value:
            return (f"Sent again with {payer}'s original claim number {value} from its payment notice",
                    f"REF*F8 {value} \u00b7 835 CLP07")
        fix = d.get("fix")
        return (fix if isinstance(fix, str) and fix else "Sent again"), None
    if kind == "cdi_query" and d.get("answer") is not None and "authenticated" in d:
        who, note = _who(a, d), note_name(d.get("documented_in"))
        if d.get("authenticated") is False:
            return f"{who} answered \u201c{d['answer']}\u201d; it is coded once {note} is signed", None
        return f"{who} signed the answer in {note}, so it can be coded", None
    if d.get("ack"):
        msg = _strip_codes(str(d.get("message") or d.get("reason") or ""))
        return (msg or {"AA": "Accepted by Epic", "AE": "Epic couldn't file it yet", "AR": "Refused by Epic"}.get(
            d["ack"], "Answered by Epic")), f"HL7 ACK {d['ack']}"
    if st == "submitted" and d.get("transaction") == "DFT^P03":
        return "Sent the charge correction to Epic", "DFT^P03"
    if st == "submitted" and d.get("interface") and kind == "coding_change":
        return f"Sent to the {str(d.get('workqueue') or 'coding').lower()} workqueue", "HL7 v2 Coding Bidirectional"
    msg = d.get("message") or d.get("reason") or d.get("waiting")
    hold = re.match(r"Bill hold (.+?) placed on (.+)$", str(msg or ""))
    if hold:
        return f"Bill hold placed on {hold.group(2)}", f"Hold code {hold.group(1)}"
    if msg:
        return _strip_codes(str(msg)), (f"{mt} {code}".strip() if mt in ("999", "277CA", "835") else None)
    by = d.get("by")
    words = {"drafted": "Drafted by the agent", "approved": f"Approved{' by ' + by if by else ''}",
             "submitted": f"Sent to {target_label(a.get('target_system'))}", "acknowledged":
             f"Acknowledged by {target_label(a.get('target_system'))}", "done": "Done", "withdrawn": "Withdrawn",
             "rejected": "Rejected", "reversed": "Reversed by a later action"}
    return words.get(st, st.capitalize()), None


# --- a replacement claim's payment change ------------------------------------------------------------------------------
def recovery(a: dict) -> str | None:
    """How a replacement claim's payment change follows from the payer's allowed amount and the share it paid."""
    if a.get("kind") != "replacement_claim":
        return None
    p = a.get("payload") or {}
    return p.get("recovery") or recovery_text(payer_name(a), p)


def recovery_text(payer: str, p: dict) -> str | None:
    """"Blue Cross and Blue Shield of North Carolina paid 80% of the $227.65 it allowed on the 29877 line, so it
    recovers $182.12": the payer's paid share of what it allowed (payer amounts only), the payer named as on its
    claims."""
    before, after = p.get("allowed_before"), p.get("expected_allowed")
    paid, change = p.get("paid_before"), p.get("expected_payment_change")
    if None in (before, after, paid, change) or not before or not change:
        return None
    share = float(paid) / float(before)
    allowed = abs(float(before) - float(after))
    verb = f"recovers {_money(change)}" if float(change) < 0 else f"pays {_money(change)} more"
    removed = p.get("removed_lines") or []
    if removed:
        line = and_codes([r.get("code") for r in removed])
        return (f"{payer} paid {share:.0%} of the {_money(allowed)} it allowed on the {line} line"
                f"{'s' if len(removed) > 1 else ''}, so it {verb}")
    cc = p.get("charge_correction") or {}
    if cc:
        return (f"The allowed amount {'drops' if float(after) < float(before) else 'rises'} {_money(allowed)} with "
                f"{cc.get('to')} in place of {cc.get('from')}, and {payer} paid {share:.0%} of the allowed amount, "
                f"so it {verb}")
    return (f"The allowed amount {'drops' if float(after) < float(before) else 'rises'} {_money(allowed)}, and "
            f"{payer} paid {share:.0%} of the allowed amount, so it {verb}")


def and_codes(codes: list) -> str:
    codes = [str(c) for c in codes if c]
    return codes[0] if len(codes) == 1 else ", ".join(codes[:-1]) + " and " + codes[-1] if codes else "removed"
