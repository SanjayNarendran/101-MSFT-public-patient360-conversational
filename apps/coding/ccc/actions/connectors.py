"""Simulated connectors, one per target system. They answer the way the real systems do: an acknowledgment, a
rejection with the system's own codes, a later answer (a 277CA, a provider's reply, an 835), and a stored answer for
a repeated idempotency key. Nothing leaves this machine.

    connector = connectors.for_target("clearinghouse:837P")
    outcomes = connector.submit(action, attempt, now, env)        # what the system says when it receives the action
    outcomes = connector.step(action, step, detail, now, env)     # an answer it owes later (scheduled in action_due)

Each Outcome may move the action (state), describes the event (detail), gives the receipt's response
{system, status, code, message, ts} and schedules further steps (next). Delays follow the pace setting: 'demo' answers in
seconds, 'real' at the systems' usual speed (hours for an In Basket answer, days for an 835).

Targets:
    epic:coding                 Epic coding workqueue (Coding Bidirectional interface)
    epic:claims                 Epic claim edit: bill hold on the account
    epic:charges                Epic charge router (incoming DFT^P03)
    epic:inbasket               Epic In Basket CDI query; the simulated provider answers from ccc.actions.simulation,
                                and the answer is coded only once the note that documents it is signed
    epic:problem_list           FHIR Condition.Create to the clinician's review list
    clearinghouse:837P|837I     837 with 999 and 277CA answers, then the 835
    payer:<payer_id>            the payer's provider portal (appeals)
    cms:hqr                     CMS Hospital Quality Reporting (QRDA I)
    ncdave:facility_worksheet   NCDAVE birth registrar task

A reference case's simulation.json scripts what these systems say to its actions (ccc.actions.simulation.responses):
the connector replays each response at its scripted gap (compressed at the demo pace) in the system's own words, and
keeps its own logic for what a response means (a rejection's proposed fix, an answer's codes, an 835's amounts).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from ccc.actions import formats, simulation

QRDA_DEADLINE = dt.date(2027, 3, 1)

# (demo seconds, real seconds) per step
DELAYS = {
    "epic:coding.ack": (2, 60), "epic:coding.done": (6, 2 * 3600),
    "epic:claims.ack": (1, 30),
    "epic:charges.ack": (2, 60), "epic:charges.done": (5, 15 * 60),
    "epic:inbasket.ack": (3, 2 * 3600), "epic:inbasket.answer": (9, 26 * 3600),
    "epic:inbasket.authenticate": (3, 40 * 60),
    "epic:problem_list.ack": (2, 60), "epic:problem_list.done": (10, 3 * 86400),
    "clearinghouse.277ca": (5, 4 * 3600), "clearinghouse.835": (12, 9 * 86400),
    "payer.ack": (3, 3600), "payer.decision": (20, 30 * 86400),
    "cms:hqr.ack": (4, 20 * 60), "cms:hqr.done": (8, 2 * 3600),
    "ncdave.ack": (3, 3 * 3600), "ncdave.done": (10, 22 * 3600),
}


@dataclass
class Outcome:
    state: str | None
    detail: dict = field(default_factory=dict)
    response: dict | None = None
    next: list[dict] = field(default_factory=list)
    effects: list[dict] = field(default_factory=list)


@dataclass
class Env:
    """What a connector may ask about: the pace, the clock, and lookups the engine provides."""
    pace: str = "demo"
    context: Callable[[str], Any] = lambda csn: None
    action: Callable[[str], dict | None] = lambda action_id: None

    def pace_for(self, a: dict | None) -> str:
        """The pace an action's answers come at: the pace in force when it was sent (the build's actions keep the
        real clock after the presenter switches to the demo pace), else the system's."""
        p = ((a or {}).get("receipt") or {}).get("pace")
        return p if p in ("demo", "real") else self.pace

    def delay(self, key: str, a: dict | None = None) -> float:
        """Seconds until the target system's next answer. At the demo pace it is fixed, so a presenter can count on
        it; at the real pace each action gets its own (0.35 to 1.95 times the typical delay), as people and payers do."""
        demo, real = DELAYS.get(key, (3, 600))
        if self.pace_for(a) != "real":
            return float(demo)
        if not a:
            return float(real)
        u = int(hashlib.sha1(f"{a.get('action_id')}|{key}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        return float(round(real * (0.35 + 1.6 * u)))


# Epic refuses an interface update now and then while the account is open in someone's session (HL7 ACK AE). Outside
# the five reference cases, this share of first submissions to the coding and charge interfaces meets one; sending it
# again once the account is free is safe.
RECORD_LOCK_PER_MILLE = 30


def record_locked(a: dict) -> bool:
    if a.get("case_id") or int(a.get("attempts") or 1) != 1:
        return False
    return int(hashlib.sha1(f"{a['action_id']}|lock".encode()).hexdigest()[:6], 16) % 1000 < RECORD_LOCK_PER_MILLE


def lock_rejection(system: str, a: dict, now: dt.datetime) -> "Outcome":
    p = a.get("payload") or {}
    acct = p.get("hsp_account_id") or p.get("csn") or a.get("csn")
    msg = f"Account {acct} was open in another user's session; the update wasn't filed"
    return Outcome("rejected", {"ack": "AE", "reason": msg,
                                "proposed_fix": {"field": "resend", "value": None, "safe": True,
                                                 "source": "the account is free again"}},
                   response(system, "rejected", msg, now, code="AE"))


def _id(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:10].upper()


def response(system: str, status: str, message: str, now: dt.datetime, code: str | None = None, **extra) -> dict:
    return {"system": system, "status": status, "code": code, "message": message, "ts": now.isoformat(), **extra}


def applied_on_receipt(system: str, received: str, msg: str, status: str, now: dt.datetime, detail: dict | None = None,
                       effects: list[dict] | None = None) -> list[Outcome]:
    """A reversal the target system applies as soon as it has it: acknowledged, then done, in one step."""
    return [Outcome("acknowledged", {"message": received}, response(system, "received", received, now)),
            Outcome("done", {"message": msg, **(detail or {})}, response(system, status, msg, now), effects=effects or [])]


def scripted_detail(r: dict) -> dict:
    """A scripted response as an event's detail: the system's words and whatever it carries."""
    d = {"message": r.get("message"), "status": r.get("status"), "message_type": r.get("message_type"),
         "from": r.get("from"), "scripted": True}
    if r.get("code"):
        d["code"] = r["code"]
    for k in ("x12_codes", "report", "worksheet", "review", "remit", "documented_in"):
        if r.get(k) is not None:
            d[k] = r[k]
    return d


def scripted_response(r: dict, now: dt.datetime, system: str | None = None) -> dict:
    return response(r.get("system") or system or "Target system (simulated)", r.get("status") or "", r.get(
        "message") or "", now, code=r.get("code"), message_type=r.get("message_type"), **{"from": r.get("from")})


class Connector:
    name = "Target system (simulated)"
    key = "target"

    def submit(self, a: dict, attempt: int, now: dt.datetime, env: Env) -> list[Outcome]:
        msg = f"Received by {self.name}"
        sent = Outcome("submitted", {"by": "agent" if a.get("_agent") else None, "attempt": attempt},
                       response(self.name, "received", msg, now, message_id=_id(a["action_id"], attempt)),
                       [{"step": "ack", "after": env.delay(f"{self.key}.ack", a)}])
        self.start_script(a, attempt, env, sent)
        return [sent]

    # --- a reference case's scripted responses ------------------------------------------------------------------------
    def start_script(self, a: dict, attempt: int, env: Env, sent: Outcome) -> bool:
        """When the case's simulation.json scripts this attempt, its first response replaces the default next step."""
        rs = simulation.responses(a, attempt)
        if not rs:
            return False
        sent.detail = {**sent.detail, "scripted": True}
        sent.next = [{"step": "scripted", "index": 0, "after": simulation.scale(rs[0].get("after_s"),
                                                                                env.pace_for(a))}]
        return True

    def replay(self, a: dict, detail: dict, now: dt.datetime, env: Env) -> list[Outcome]:
        """Scripted response number `index` of the current attempt, then the next one at its gap."""
        rs = simulation.responses(a, int(a.get("attempts") or 1)) or []
        i = int(detail.get("index") or 0)
        if i >= len(rs):
            return []
        outs = self.scripted(a, rs[i], now, env) or [Outcome(None, scripted_detail(rs[i]),
                                                             scripted_response(rs[i], now, self.name))]
        if i + 1 < len(rs):
            outs[-1].next = [*outs[-1].next, {"step": "scripted", "index": i + 1, "after": simulation.scale(
                rs[i + 1].get("after_s"), env.pace_for(a))}]
        return outs

    def scripted(self, a: dict, r: dict, now: dt.datetime, env: Env) -> list[Outcome]:
        """One scripted response: the state it brings, in the system's own words. Connectors add what it means."""
        return [Outcome(r.get("action_state"), scripted_detail(r), scripted_response(r, now, self.name))]

    def step(self, a: dict, step: str, detail: dict, now: dt.datetime, env: Env) -> list[Outcome]:
        if step == "ack":
            return [Outcome("acknowledged", {"message": "Acknowledged"},
                            response(self.name, "acknowledged", "Acknowledged", now),
                            [{"step": "done", "after": env.delay(f"{self.key}.done", a)}])]
        if step == "done":
            return [Outcome("done", {"message": "Completed"}, response(self.name, "completed", "Completed", now))]
        return []


# --- Epic ---------------------------------------------------------------------------------------------------------------
class EpicCoding(Connector):
    name = "Epic coding workqueue (simulated)"
    key = "epic:coding"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        ctx = env.context(a.get("csn") or "")
        fac = getattr(ctx, "facility_claim", None) if ctx else None
        sent = Outcome("submitted", {"interface": "Coding Bidirectional (HL7 v2, simulated)", "workqueue": p.get(
            "workqueue") or "Final coding review", "attempt": attempt, "message_id": _id(a["action_id"], attempt)},
            response(self.name, "sent", f"Filed to the {p.get('workqueue') or 'final coding review'} workqueue for "
                                        f"account {p.get('hsp_account_id')}", now))
        from ccc.actions.context import is_billed
        if fac and is_billed(fac) and fac.get("claim_id") == p.get("claim_id") and not p.get("review"):
            return [sent, Outcome("rejected", {"ack": "AR", "reason": "The account is billed; corrections go on a "
                                                                      "replacement claim."},
                                  response(self.name, "rejected", "Account already billed; send a replacement claim",
                                           now, code="AR"))]
        sent.next = [{"step": "ack", "after": env.delay("epic:coding.ack", a)}]
        return [sent]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        if step == "ack":
            if record_locked(a):
                return [lock_rejection(self.name, a, now)]
            return [Outcome("acknowledged", {"ack": "AA", "message": "A coder opened the account"},
                            response(self.name, "acknowledged", "HL7 ACK AA; on the coder's worklist", now, code="AA"),
                            [{"step": "done", "after": env.delay("epic:coding.done", a)}])]
        if step == "done":
            drg = p.get("drg_after")
            msg = "The coder filed the codes" + (f"; the account regroups to DRG {drg}" if drg else "")
            return [Outcome("done", {"message": msg, "drg_after": drg, "dx_after": p.get("dx_after")},
                            response(self.name, "completed", msg, now))]
        return []


class EpicClaimHold(Connector):
    name = "Epic claim edit, bill hold (simulated)"
    key = "epic:claims"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        if p.get("operation") == "release":
            return [Outcome("submitted", {"hold_code": p.get("hold_code"), "operation": "release"},
                            response(self.name, "sent", f"Release of hold {p.get('hold_code')} requested", now),
                            [{"step": "ack", "after": env.delay("epic:claims.ack", a)}])]
        return [Outcome("submitted", {"hold_code": p.get("hold_code"), "claim_id": p.get("claim_id")},
                        response(self.name, "sent", f"Hold {p.get('hold_code')} requested on claim {p.get('claim_id')}",
                                 now),
                        [{"step": "ack", "after": env.delay("epic:claims.ack", a)}])]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        if step == "ack":
            if p.get("operation") == "release":
                msg = f"Hold released on claim {p.get('claim_id')}; it goes out in the next batch"
                return [Outcome("acknowledged", {"message": msg}, response(self.name, "released", msg, now),
                                [{"step": "done", "after": 1.0}])]
            msg = (f"Bill hold {p.get('hold_code')} placed on account {p.get('hsp_account_id')}; tonight's batch "
                   f"skips claim {p.get('claim_id')}")
            return [Outcome("acknowledged", {"message": msg, "held": True}, response(self.name, "held", msg, now))]
        if step == "release":
            msg = detail.get("message") or f"Hold released; claim {p.get('claim_id')} goes out in the next batch"
            return [Outcome("done", {"message": msg, "released_by": detail.get("released_by"), "held": False},
                            response(self.name, "released", msg, now))]
        if step == "done":
            return [Outcome("done", {"message": "Released"}, response(self.name, "released", "Released", now))]
        return []


class EpicCharges(Connector):
    name = "Epic charge router (simulated)"
    key = "epic:charges"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        what = (f"charge {p['charge_id']}" if p.get("charge_id") else "the emergency department line on account "
                f"{p.get('hsp_account_id')}" if p.get("line") == "facility" else "a new charge")
        return [Outcome("submitted", {"transaction": "DFT^P03", "charge_id": p.get("charge_id"), "attempt": attempt},
                        response(self.name, "sent", f"DFT^P03 for {what}", now, message_id=_id(a["action_id"], attempt)),
                        [{"step": "ack", "after": env.delay("epic:charges.ack", a)}])]

    def step(self, a, step, detail, now, env):
        if step == "ack":
            if record_locked(a):
                return [lock_rejection(self.name, a, now)]
            return [Outcome("acknowledged", {"ack": "AA"}, response(self.name, "acknowledged", "HL7 ACK AA", now, "AA"),
                            [{"step": "done", "after": env.delay("epic:charges.done", a)}])]
        if step == "done":
            msg = "The charge router posted the credit and the corrected charge"
            return [Outcome("done", {"message": msg}, response(self.name, "posted", msg, now))]
        return []


class EpicProblemList(Connector):
    name = "Epic problem list, FHIR Condition (simulated)"
    key = "epic:problem_list"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        if p.get("operation") == "entered_in_error":
            cid = p.get("condition_id") or "the Condition"
            msg = f"{cid} update sent: verificationStatus entered-in-error"
            return [Outcome("submitted", {"fhir": "Condition.Update", "id": cid},
                            response(self.name, "200 OK", msg, now, code="200", id=cid),
                            [{"step": "done", "after": env.delay("epic:problem_list.ack", a)}])]
        cid = f"Condition/{_id(a['action_id'], attempt).lower()}"
        who = (p.get("clinician") or {}).get("name") or "the clinician"
        sent = Outcome("submitted", {"fhir": "Condition.Create", "id": cid},
                       response(self.name, "201 Created", f"{cid} created as unconfirmed, on {who}'s review list", now,
                                code="201", id=cid),
                       [{"step": "ack", "after": env.delay("epic:problem_list.ack", a)}])
        self.start_script(a, attempt, env, sent)
        return [sent]

    def scripted(self, a, r, now, env):
        review = r.get("review") or {}
        if not review.get("decision"):
            return super().scripted(a, r, now, env)
        d = {**scripted_detail(r), "basis": simulation.SCRIPTED}
        if review["decision"] == "confirmed":
            d["verificationStatus"] = review.get("verificationStatus") or "confirmed"
            return [Outcome("done", d, scripted_response(r, now, self.name))]
        d["declined"] = True
        return [Outcome("rejected", d, scripted_response(r, now, self.name))]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        who = (p.get("clinician") or {}).get("name") or "The clinician"
        if step == "ack":
            msg = f"On {who}'s problem list review"
            return [Outcome("acknowledged", {"message": msg}, response(self.name, "in review", msg, now),
                            [{"step": "done", "after": env.delay("epic:problem_list.done", a)}])]
        if step == "done":
            if p.get("operation") == "entered_in_error":
                return applied_on_receipt(self.name, "Update received", f"The entry for {p.get('label')} is marked "
                                          f"entered in error", "updated", now, {"verificationStatus": "entered-in-error"})
            confirmed = detail.get("confirmed")
            basis = "the answer to the query it waited for" if confirmed is not None else None
            if confirmed is None:
                confirmed, basis = simulation.problem_decision(a)
            if confirmed is False:
                msg = f"{who} declined it on the review list"
                return [Outcome("rejected", {"message": msg, "declined": True, "basis": basis},
                                response(self.name, "declined", msg, now, code="declined"))]
            msg = f"{who} confirmed it; the problem list shows {p.get('label')}"
            return [Outcome("done", {"message": msg, "verificationStatus": "confirmed", "basis": basis},
                            response(self.name, "confirmed", msg, now))]
        return []


# --- the simulated provider ---------------------------------------------------------------------------------------------
# Answers come from ccc.actions.simulation: a reference case's simulation.json, else a generator seeded by the action
# id. Nothing here reads truth.json, the truth table or expected.json.


class EpicInBasket(Connector):
    name = "Epic In Basket, CDI query (simulated)"
    key = "epic:inbasket"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        q = p.get("query") or {}
        who = (q.get("to") or {}).get("name") or "the provider"
        mid = _id(a["action_id"], attempt)
        if p.get("request") == "addendum":
            # A correction to a signed document goes to its author, who amends it by addendum.
            who = (p.get("author") or {}).get("name") or "the author"
            msg = f"Addendum request for the {p.get('document') or 'signed document'} in {who}'s In Basket"
            sent = Outcome("submitted", {"interface": "In Basket message (addendum request)", "message_id": mid,
                                         "to": who, "note_id": p.get("note_id"), "transaction": "In Basket message"},
                           response(self.name, "delivered", msg, now, message_id=mid),
                           [{"step": "ack", "after": env.delay("epic:inbasket.ack", a)}])
            self.start_script(a, attempt, env, sent)
            return [sent]
        if p.get("operation") == "retract":
            msg = f"Retraction of query {p.get('query_id')} sent to {who}'s In Basket"
            return [Outcome("submitted", {"operation": "retract", "message_id": mid, "query_id": p.get("query_id")},
                            response(self.name, "delivered", msg, now, message_id=mid),
                            [{"step": "retract", "after": env.delay("epic:inbasket.ack", a)}])]
        sent = Outcome("submitted", {"interface": "In Basket CDI query (Coding Incoming Query and Response)",
                                     "message_id": mid, "to": who, "query_id": p.get("query_id")},
                       response(self.name, "delivered", f"Query {p.get('query_id')} in {who}'s In Basket", now,
                                message_id=mid),
                       [{"step": "ack", "after": env.delay("epic:inbasket.ack", a)}],
                       [{"type": "query_sent", "query_id": p.get("query_id"), "ts": now.isoformat()}])
        self.start_script(a, attempt, env, sent)
        return [sent]

    @staticmethod
    def _who(a: dict) -> str:
        p = a.get("payload") or {}
        return ((p.get("query") or {}).get("to") or p.get("author") or {}).get("name") or "The provider"

    def _default_note(self, a: dict) -> str:
        p = a.get("payload") or {}
        if p.get("deliver_before") == "note signature":
            return "the visit note"
        timing = (p.get("timing") or {}).get("kind") or ""
        return "an addendum to the discharge summary" if timing.startswith("retrospective") else \
            "an addendum to the progress note"

    def answered(self, a: dict, option: str, basis: str, now: dt.datetime, env: Env, documented: dict | None = None,
                 comment: str | None = None, r: dict | None = None) -> list[Outcome]:
        """The provider's reply. It is coded only once the note that documents it is signed (authenticated in the
        permanent record): at once when the note was signed before the reply, else when it is."""
        p = a.get("payload") or {}
        who = self._who(a)
        doc = documented or {}
        where = doc.get("note_type") or self._default_note(a)
        detail = {"answer": option, "answered_by": who, "documented_in": where, "basis": basis}
        if comment:
            detail["comment"] = comment
        if doc.get("text"):
            detail["documentation"] = doc["text"]
        resp = scripted_response(r, now, self.name) if r else response(self.name, "answered",
                                                                       f"{who} answered: {option}", now, answer=option)
        signed, sent = _ts(doc.get("signed_ts")), _ts((r or {}).get("ts"))
        if r and signed and sent:
            wait = (signed - sent).total_seconds()
            after = simulation.scale(wait, env.pace_for(a)) if wait > 0 else 0.0
        else:
            after = env.delay("epic:inbasket.authenticate", a)
        if after <= 0:
            detail.update({"authenticated": True, "signed_ts": doc.get("signed_ts")})
            return [Outcome("done", detail, resp, effects=[self._answered_effect(a, option, now, now, where)])]
        detail.update({"authenticated": False, "message": f"{_dr(who)} answered \u201c{option}\u201d; it is coded once "
                                                          f"{_note(where)} is signed"})
        return [Outcome(None, detail, resp, [{"step": "authenticated", "after": after, "answer": option,
                                              "documented_in": where, "answered_ts": now.isoformat(),
                                              "query_id": p.get("query_id")}])]

    @staticmethod
    def _answered_effect(a: dict, option: str, answered: dt.datetime, now: dt.datetime, where: str) -> dict:
        p = a.get("payload") or {}
        return {"type": "query_answered", "query_id": p.get("query_id"), "answer": option,
                "codes": (p.get("internal") or {}).get("option_codes", {}).get(option) or {},
                "ts": now.isoformat(), "answered_ts": answered.isoformat(), "authenticated_ts": now.isoformat(),
                "documented_in": where}

    def scripted(self, a, r, now, env):
        if r.get("message_type") == "inbasket_reply" and r.get("answer"):
            ans = r["answer"]
            options = [str(o) for o in ((a.get("payload") or {}).get("query") or {}).get("options") or []]
            option = simulation.closest(str(ans.get("option") or ""), options)
            return self.answered(a, option, simulation.SCRIPTED, now, env, ans.get("documented_in"),
                                 ans.get("comment"), r)
        return super().scripted(a, r, now, env)

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        who = self._who(a)
        if step == "ack":
            msg = f"Opened by {who}"
            nxt = "addendum" if p.get("request") == "addendum" else "answer"
            return [Outcome("acknowledged", {"message": msg}, response(self.name, "opened", msg, now),
                            [{"step": nxt, "after": env.delay("epic:inbasket.answer", a)}])]
        if step == "addendum":
            msg = f"{who} signed an addendum to the {p.get('document') or 'document'}"
            return [Outcome("done", {"message": msg, "documented_in": {"kind": "addendum", "note_id": p.get("note_id"),
                                                                        "signed_ts": now.isoformat()}},
                            response(self.name, "addendum signed", msg, now))]
        if step == "retract":
            orig = env.action(a.get("reverses") or "") or {}
            if orig.get("state") == "done":
                msg = (f"Query {p.get('query_id')} closed on the CDI worklist; {who}'s answer was already in the record "
                       f"and stays there")
                return applied_on_receipt(self.name, "Retraction received", msg, "closed", now, {"answered_before": True})
            msg = f"Query {p.get('query_id')} retracted from {who}'s In Basket before an answer"
            return applied_on_receipt(self.name, "Retraction received", msg, "retracted", now,
                                      effects=[{"type": "query_retracted", "query_id": p.get("query_id"),
                                                "ts": now.isoformat()}])
        if step == "answer":
            option, basis = simulation.query_answer(a)
            return self.answered(a, option, basis, now, env)
        if step == "authenticated":
            option, where = detail.get("answer"), detail.get("documented_in") or self._default_note(a)
            msg = f"{_dr(who)} signed the answer in {_note(where)}, so it can be coded"
            answered = _ts(detail.get("answered_ts")) or now
            return [Outcome("done", {"answer": option, "authenticated": True, "documented_in": where, "message": msg},
                            response(self.name, "signed", msg, now),
                            effects=[self._answered_effect(a, option, answered, now, where)])]
        return []


def _dr(name: str) -> str:
    """'Catherine Abernethy, MD' -> 'Dr. Abernethy'; other names as they are."""
    from ccc.actions import plain
    return plain._doctor(name) or name


def _note(where: str | None) -> str:
    from ccc.actions import plain
    return plain.note_name(where)


def _ts(x: Any) -> dt.datetime | None:
    if not x:
        return None
    if isinstance(x, dt.datetime):
        return x
    try:
        return dt.datetime.fromisoformat(str(x))
    except ValueError:
        return None


# --- clearinghouse ------------------------------------------------------------------------------------------------------
# Corrected claims come back from the payer's front end now and then. Outside the five reference cases, this share of
# first submissions is rejected because the payer had already adjusted the original claim and given it a new claim
# number; the 835 for that adjustment carries the number, so the fix is safe.
FRONT_END_REJECT_PER_MILLE = 60


def _front_end_reject(a: dict) -> bool:
    if a.get("case_id") or int(a.get("attempts") or 1) != 1 or not (a.get("payload") or {}).get("ref_f8"):
        return False
    return int(hashlib.sha1(f"{a['action_id']}|277ca".encode()).hexdigest()[:6], 16) % 1000 < FRONT_END_REJECT_PER_MILLE


def _adjusted_number(old: str, action_id: str) -> str:
    """The claim number the payer gave the original claim when it adjusted it: the same prefix, new digits."""
    digits = int(hashlib.sha1(f"{old}|{action_id}|adjusted".encode()).hexdigest()[:8], 16) % 10**6
    head = old[:-6] if len(old) > 6 and old[-6:].isdigit() else old
    return f"{head}{digits:06d}"


class Clearinghouse(Connector):
    name = "Clearinghouse (simulated)"
    key = "clearinghouse"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        kind = p.get("claim_kind") or (a.get("target_system") or "").split(":")[-1] or "837P"
        st = formats.control(a["action_id"], str(attempt))
        detail = {"transaction": kind, "clm05_3": p.get("frequency"), "ref_f8": p.get("ref_f8"), "attempt": attempt}
        sent = Outcome("submitted", {**detail, "ack_999": "IK5*A (accepted)", "x12_999": formats.x12_999(True, st)},
                       response(self.name, "accepted", f"{kind} frequency {p.get('frequency')} sent; 999 accepted the "
                                                       f"file", now, code="999 A"),
                       [{"step": "277ca", "after": env.delay("clearinghouse.277ca", a)}])
        if self.start_script(a, attempt, env, sent):
            # The scripted 999 comes on its own, a few seconds after the file.
            sent.detail = {**detail, "scripted": True}
            sent.response = response(self.name, "sent", f"{kind} frequency {p.get('frequency')} sent", now)
        return [sent]

    def scripted(self, a, r, now, env):
        mt, extra = r.get("message_type"), {"scripted": True}
        if r.get("x12_codes"):
            extra["x12_codes"] = r["x12_codes"]
        if mt == "999":
            ok = (r.get("status") or "").lower() == "accepted"
            st = formats.control(a["action_id"], str(a.get("attempts") or 1))
            d = {**scripted_detail(r), "ack_999": f"{r.get('code') or ''} ({r.get('status')})".strip(),
                 "x12_999": formats.x12_999(ok, st)}
            return [Outcome(r.get("action_state"), d, scripted_response(r, now, self.name))]
        if mt == "277CA" and r.get("action_state") == "rejected":
            out = self._rejection(a, now, extra)
        elif mt == "277CA":
            out = self._accept(a, now, extra)
        elif mt == "835":
            rem = r.get("remit") or {}
            paid = [c for c in rem.get("claims") or [] if str(c.get("clp02")) == "1"]
            extra.update({k: rem[k] for k in ("original_paid", "new_paid", "net", "payment_date") if k in rem})
            if paid and paid[0].get("payer_claim_number"):
                extra["new_payer_claim_number"] = paid[0]["payer_claim_number"]
            extra["remit_claims"] = rem.get("claims")
            out = self._remit(a, now, extra)
        else:
            return super().scripted(a, r, now, env)
        out.detail = {**out.detail, "message": r.get("message"), "status": r.get("status"), "code": r.get("code"),
                      "message_type": mt, "from": r.get("from")}
        out.response = scripted_response(r, now, self.name)
        return [out]

    def _superseded(self, a, now) -> Outcome:
        p = a.get("payload") or {}
        old = p.get("ref_f8") or ""
        new = _adjusted_number(old, a["action_id"])
        d = {"transaction": "277CA", "stc": "A7:21 / 464",
             "reason": f"REF*F8 {old} isn't the claim's current number: the payer adjusted claim "
                       f"{p.get('original_claim_id')} and numbered it {new}",
             "x12_codes": {"A7": "Acknowledgement/Rejected for invalid information",
                           "21": "Missing or invalid information", "464": "Payer Assigned Claim Control Number"},
             "proposed_fix": {"field": "REF*F8", "value": new, "source": "835 for the payer's adjustment (CLP07)",
                              "safe": True}}
        d["x12_277"] = formats.x12_277ca(p.get("original_claim_id") or "", "A7:21:464", now, old)
        return Outcome("rejected", d, response(self.name, "rejected", d["reason"], now, code="A7:21/464"))

    def _rejection(self, a, now, detail_extra: dict | None = None) -> Outcome:
        p = a.get("payload") or {}
        fix = p.get("ref_f8_fix") or {}
        d = {"transaction": "277CA", "stc": "A7:21 / 464",
             "reason": f"Claim frequency {p.get('frequency')} without the payer's original claim number in REF*F8",
             "x12_codes": {"A7": "Acknowledgement/Rejected for invalid information",
                           "21": "Missing or invalid information", "464": "Payer Assigned Claim Control Number"},
             **(detail_extra or {})}
        if fix.get("value"):
            d["proposed_fix"] = {"field": "REF*F8", "value": fix["value"], "source": fix.get("source"),
                                 "safe": True}
        d["x12_277"] = formats.x12_277ca(p.get("original_claim_id") or "", "A7:21:464", now, None)
        return Outcome("rejected", d, response(self.name, "rejected", d["reason"], now, code="A7:21/464"))

    def _accept(self, a, now, detail_extra: dict | None = None) -> Outcome:
        p = a.get("payload") or {}
        d = {"transaction": "277CA", "stc": "A2:20", "reason": "Accepted for processing", **(detail_extra or {})}
        d["x12_277"] = formats.x12_277ca(p.get("original_claim_id") or "", "A2:20", now, p.get("ref_f8"))
        return Outcome("acknowledged", d, response(self.name, "accepted", "277CA A2:20, accepted for processing", now,
                                                   code="A2:20"))

    def _remit(self, a, now, detail_extra: dict | None = None) -> Outcome:
        p = a.get("payload") or {}
        extra = {k: v for k, v in (detail_extra or {}).items() if "patient" not in k}
        before = extra.pop("original_paid", p.get("paid_before"))
        after = extra.pop("new_paid", p.get("expected_paid"))
        net = extra.pop("net", None)
        # Payer amounts only: patient responsibility isn't modeled.
        d = {"transaction": "835", "reversal_of": p.get("ref_f8"), "simulated": True,
             **({"original_paid": before, "new_paid": after,
                 "net": net if net is not None else round(after - before, 2)}
                if before is not None and after is not None else {"net": p.get("expected_payment_change")}),
             **extra}
        if p.get("ref_f8") and p.get("frequency") == "7" and not d.get("new_payer_claim_number"):
            # The payer numbers the replacement claim it processed (CLP07).
            d["new_payer_claim_number"] = _adjusted_number(p["ref_f8"], f"{a['action_id']}|835")
        if p.get("frequency") == "8":
            d["message"] = "The payer reversed the original payment"
        msg = (f"835: the original payment is reversed and ${after:,.2f} paid on the replacement" if after is not None
               and before is not None else "835 received")
        return Outcome("done", d, response(self.name, "paid", msg, now, code="835"))

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        if step == "277ca":
            if p.get("frequency") in ("7", "8") and not p.get("ref_f8"):
                return [self._rejection(a, now)]
            if _front_end_reject(a):
                return [self._superseded(a, now)]
            out = self._accept(a, now)
            out.next = [{"step": "835", "after": env.delay("clearinghouse.835", a)}]
            return [out]
        if step == "835":
            return [self._remit(a, now)]
        return []


# --- payer portal, CMS HQR, NCDAVE --------------------------------------------------------------------------------------
class PayerPortal(Connector):
    name = "Payer provider portal (simulated)"
    key = "payer"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        if p.get("operation") == "withdraw_appeal":
            ref = p.get("appeal_confirmation") or "the appeal"
            msg = f"Request to withdraw {ref} received"
            return [Outcome("submitted", {"portal": p.get("portal"), "withdraws": ref},
                            response(f"{p.get('payer') or 'Payer'} portal (simulated)", "received", msg, now),
                            [{"step": "decision", "after": env.delay("payer.ack", a)}])]
        conf = f"APL-{_id(a['action_id'], attempt)[:8]}"
        n = len(p.get("evidence") or []) + len(p.get("data") or [])
        return [Outcome("submitted", {"portal": p.get("portal"), "confirmation": conf, "attachments": n},
                        response(f"{p.get('payer') or 'Payer'} portal (simulated)", "received",
                                 f"Appeal received, confirmation {conf}", now, code=conf),
                        [{"step": "ack", "after": env.delay("payer.ack", a)}])]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        system = f"{p.get('payer') or 'Payer'} portal (simulated)"
        if step == "ack":
            due = (now + dt.timedelta(days=30)).date()
            msg = f"Appeal logged; decision due by {due:%m/%d/%Y}"
            return [Outcome("acknowledged", {"message": msg, "decision_due": due.isoformat()},
                            response(system, "in review", msg, now),
                            [{"step": "decision", "after": env.delay("payer.decision", a)}])]
        if step == "decision":
            if p.get("operation") == "withdraw_appeal":
                msg = f"{p.get('appeal_confirmation') or 'The appeal'} withdrawn; the denial stands as issued"
                return applied_on_receipt(system, "Withdrawal received", msg, "withdrawn", now,
                                          {"decision": "withdrawn"})
            decision, basis = simulation.appeal_decision(a, p.get("overturn_rate"))
            msg = "Denial upheld" if decision == "upheld" else "Denial overturned; the claim is reprocessed as billed"
            return [Outcome("done", {"decision": decision, "message": msg, "basis": basis},
                            response(system, "decided", msg, now, decision=decision))]
        return []


class CmsHqr(Connector):
    name = "CMS Hospital Quality Reporting (simulated)"
    key = "cms:hqr"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        batch = f"HQR-{_id(a['action_id'], attempt)[:8]}"
        sent = Outcome("submitted", {"file": (p["qrda"] if isinstance(p.get("qrda"), dict) else {}).get("file"),
                                     "batch_id": batch,
                                     "source_fix": p.get("source_record")},
                       response(self.name, "received", f"QRDA I file received, batch {batch}", now, code=batch))
        if now.date() > QRDA_DEADLINE:
            return [sent, Outcome("rejected", {"reason": "The CY2026 submission window closed on 1 March 2027"},
                                  response(self.name, "rejected", "Submission window closed", now, code="closed"))]
        sent.next = [{"step": "ack", "after": env.delay("cms:hqr.ack", a)}]
        self.start_script(a, attempt, env, sent)
        return [sent]

    def scripted(self, a, r, now, env):
        p = a.get("payload") or {}
        d = {**scripted_detail(r), "measure": p.get("measure"), "deadline": p.get("deadline")}
        if p.get("measure_effect"):
            d["measure_effect"] = p["measure_effect"]
        return [Outcome(r.get("action_state"), d, scripted_response(r, now, self.name))]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        if step == "ack":
            msg = "Submission Detail Report: file accepted, no errors"
            return [Outcome("acknowledged", {"message": msg, "errors": 0}, response(self.name, "accepted", msg, now),
                            [{"step": "done", "after": env.delay("cms:hqr.done", a)}])]
        if step == "done":
            # The feedback report says the file is processed; whether a measure result changes is the payload's
            # measure_effect, worked out when the fix was drafted, never claimed here.
            msg = (f"eCQM feedback report: the corrected QRDA I file is processed for {p.get('measure') or 'the measure'}"
                   f", before the 1 March 2027 deadline")
            d = {"message": msg, "measure": p.get("measure"), "deadline": p.get("deadline")}
            if p.get("measure_effect"):
                d["measure_effect"] = p["measure_effect"]
            return [Outcome("done", d, response(self.name, "processed", msg, now))]
        return []


class Ncdave(Connector):
    name = "NCDAVE birth registrar (simulated)"
    key = "ncdave"

    def submit(self, a, attempt, now, env):
        p = a.get("payload") or {}
        task = f"NCDAVE-{_id(a['action_id'], attempt)[:8]}"
        sent = Outcome("submitted", {"task_id": task, "work_list": "Facility worksheet discrepancies",
                                     "item": p.get("item"), "due": p.get("due_date")},
                       response(self.name, "queued", f"Task {task} on the birth registrar's work list", now, code=task),
                       [{"step": "ack", "after": env.delay("ncdave.ack", a)}])
        self.start_script(a, attempt, env, sent)
        return [sent]

    def scripted(self, a, r, now, env):
        d = scripted_detail(r)
        ws = r.get("worksheet") or {}
        if ws:
            d.update({"field": ws.get("field"), "value": ws.get("value"), "due_date": ws.get("due_date"),
                      "filed": ws.get("filed")})
        return [Outcome(r.get("action_state"), d, scripted_response(r, now, self.name))]

    def step(self, a, step, detail, now, env):
        p = a.get("payload") or {}
        if step == "ack":
            msg = "The birth registrar opened the worksheet"
            out = Outcome("acknowledged", {"message": msg}, response(self.name, "in progress", msg, now))
            if p.get("filed"):
                return [out, Outcome("rejected", {"reason": "The certificate is registered; the change needs an "
                                                             "amendment with the affidavit"},
                                     response(self.name, "rejected", "Already registered; amendment needed", now,
                                              code="amendment"))]
            out.next = [{"step": "done", "after": env.delay("ncdave.done", a)}]
            return [out]
        if step == "done":
            item = (p.get("item") or "the item").split(": ", 1)[-1]
            msg = f"Worksheet corrected in NCDAVE ({item}: {p.get('to')}); ready to file by {p.get('due_date')}"
            return [Outcome("done", {"message": msg, "field": p.get("field"), "value": p.get("to")},
                            response(self.name, "corrected", msg, now))]
        return []


_BY_PREFIX: list[tuple[str, Connector]] = [
    ("epic:coding", EpicCoding()), ("epic:claims", EpicClaimHold()), ("epic:charges", EpicCharges()),
    ("epic:inbasket", EpicInBasket()), ("epic:problem_list", EpicProblemList()),
    ("clearinghouse:", Clearinghouse()), ("payer:", PayerPortal()), ("cms:hqr", CmsHqr()), ("ncdave:", Ncdave()),
]


def for_target(target: str | None) -> Connector:
    for prefix, c in _BY_PREFIX:
        if (target or "").startswith(prefix):
            return c
    return Connector()


def catalog() -> list[dict]:
    return [{"target": prefix.rstrip(":"), "name": c.name} for prefix, c in _BY_PREFIX]


def dumps(obj: Any) -> str:
    return json.dumps(obj, default=str, sort_keys=True)
