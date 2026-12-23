"""The lifecycle machine: transitions applied to action dicts in memory, with the events, scheduled answers, connector
calls and side effects they produce. The runtime engine (engine.py) loads actions from DuckDB, runs the machine inside
one writer transaction and saves what it collected; the build (build_actions.py) runs the same machine on a virtual clock
to leave plausible starting states with real receipts.

    m = Machine(env)
    m.add(action)                                  # a new action (drafted)
    m.approve(a, now, by="...")                    # and the other verbs: withdraw, submit, retry, reverse
    m.step_due(row, now)                           # an answer a target system owed
    m.events, m.due, m.calls, m.touched, m.created, m.query_rows, m.finding_ids
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from typing import Any, Callable

from ccc.actions import connectors, formats, plain, policy, states, titles
from ccc.actions.connectors import Env, Outcome
from ccc.actions.states import IllegalTransition


class Blocked(IllegalTransition):
    """The verb is allowed in this state, but something the action waits for isn't there yet."""

    def __init__(self, message: str, code: str = "blocked", state: str | None = None, verb: str | None = None):
        super().__init__(message, code, state, None, verb)


def payload_hash(a: dict) -> str:
    p = {k: v for k, v in (a.get("payload") or {}).items() if k not in ("x12", "hl7")}
    return hashlib.sha256(json.dumps(p, sort_keys=True, default=str).encode()).hexdigest()


def idempotency_key(a: dict, attempt: int) -> str:
    return f"{a['action_id']}:{attempt}:{payload_hash(a)[:12]}"


def _iso(t: dt.datetime | None) -> str | None:
    return t.isoformat() if t else None


# What "done" means for each kind of action another one waits for.
WAIT_WORDS = {"cdi_query": "answered", "claim_hold": "released", "coding_change": "filed", "charge_correction":
              "posted", "replacement_claim": "processed", "void_claim": "processed", "appeal": "decided",
              "quality_fix": "processed", "birth_certificate_correction": "corrected",
              "problem_list_add": "confirmed"}


def wait_text(dep_id: str, dep: dict | None) -> str:
    """The waiting sentence: the action it waits for, what that action is, and what done means for its kind (a query
    is answered, a hold released, a coding change filed)."""
    dep = dep or {}
    kind = dep.get("kind") or ""
    p = dep.get("payload") if isinstance(dep.get("payload"), dict) else {}
    if kind == "cdi_query":
        qid = (p or {}).get("query_id")
        return f"Waits for {dep_id}{f' ({qid})' if qid else ''}, the query, to be answered"
    if kind == "coding_change":
        return f"Waits for {dep_id}, the coding change it builds on, to be filed"
    words = kind.replace("_", " ") if kind else "the action"
    return f"Waits for {dep_id}, the {words}, to be {WAIT_WORDS.get(kind, 'done')}"


def _when(x: Any) -> dt.datetime | None:
    if isinstance(x, dt.datetime):
        return x
    try:
        return dt.datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


class Machine:
    def __init__(self, env: Env, loader: Callable[[str], dict | None] | None = None,
                 call_lookup: Callable[[str], dict | None] | None = None,
                 followup: Callable[[dict, dict, dt.datetime], dict | None] | None = None,
                 reversal: Callable[[dict, dt.datetime, str | None], dict] | None = None,
                 seq: int = 0, related: Callable[[str, str], list[str]] | None = None,
                 loader_many: Callable[[list[str]], dict[str, dict]] | None = None):
        self.env = env
        self.loader_many = loader_many
        self.settled: list[str] = []
        if env is not None:
            env.action = self.get
        self.related = related
        self.loader = loader
        self.call_lookup = call_lookup or (lambda key: None)
        self.followup = followup
        self.reversal = reversal
        self.seq = seq
        self.actions: dict[str, dict] = {}
        self.events: list[dict] = []
        self.due: list[dict] = []
        self.due_done: dict[str, tuple[dt.datetime, str]] = {}
        self.calls: list[dict] = []
        self.replays: list[str] = []
        self.touched: set[str] = set()
        self.created: set[str] = set()
        self.query_rows: dict[str, dict] = {}
        self.finding_ids: set[str] = set()
        self.published: list[tuple[str, dict]] = []

    # --- bookkeeping ------------------------------------------------------------------------------------------------
    def preload(self, action_ids: list[str]) -> None:
        """Load these actions (and their events) in one go."""
        missing = sorted({i for i in action_ids if i and i not in self.actions})
        if missing and self.loader_many:
            self.actions.update(self.loader_many(missing))

    def get(self, action_id: str | None) -> dict | None:
        if not action_id:
            return None
        if action_id not in self.actions and self.loader:
            a = self.loader(action_id)
            if a:
                self.actions[action_id] = a
        return self.actions.get(action_id)

    def add(self, a: dict, now: dt.datetime, detail: dict | None = None, actor: str = "agent") -> dict:
        a = copy.deepcopy(a)
        a.setdefault("state", "drafted")
        a.setdefault("attempts", 0)
        a.setdefault("receipt", {})
        a["drafted_ts"] = a.get("drafted_ts") or now
        a["updated_ts"] = now
        self.actions[a["action_id"]] = a
        self.created.add(a["action_id"])
        self.touched.add(a["action_id"])
        self._event(a, now, a["state"], {"by": actor, **(detail or {})}, actor, new=True)
        return a

    def _event(self, a: dict, now: dt.datetime, state: str, detail: dict, actor: str, new: bool = False) -> dict:
        self.seq += 1
        ev = {"action_id": a["action_id"], "ts": now, "state": state, "detail": {k: v for k, v in detail.items()
                                                                                    if v is not None},
              "seq": self.seq, "actor": actor}
        self.events.append(ev)
        self.touched.add(a["action_id"])
        self.finding_ids.update(a.get("finding_ids") or [])
        msg = {"action_id": a["action_id"], "state": state, "ts": _iso(now), "detail": ev["detail"],
               "kind": a.get("kind"), "tier": a.get("tier"), "csn": a.get("csn"),
               "veto_until": _iso(a.get("veto_until")) if isinstance(a.get("veto_until"), dt.datetime)
               else a.get("veto_until")}
        if new:
            msg["new"] = True
            msg["summary"] = a.get("summary")
            msg["title"] = titles.title(a)
            msg["approver_role"] = policy.approver_for(a)
        self.published.append(("action", msg))
        return ev

    def move(self, a: dict, to: str, now: dt.datetime, detail: dict | None = None, actor: str = "agent",
             response: dict | None = None) -> dict:
        states.check(a["state"], to)
        detail = dict(detail or {})
        was, a["state"] = a["state"], to
        a["updated_ts"] = now
        if to == "approved":
            a["approved_ts"] = now
            a["approved_by"] = detail.get("by")
        if to == "submitted":
            a["submitted_ts"] = a.get("submitted_ts") or now
        if to in ("submitted", "withdrawn", "rejected", "done", "reversed", "acknowledged"):
            a["veto_until"] = None
        if response:
            rec = dict(a.get("receipt") or {})
            rec["response"] = response
            rec["responses"] = [*(rec.get("responses") or []), response][-12:]
            a["receipt"] = rec
            detail["response"] = response
        ev = self._event(a, now, to, detail, actor)
        if to in states.SETTLED:
            self.settled.append(a["action_id"])
        if to in ("withdrawn", "reversed") and a.get("kind") == "cdi_query" and was != "done":
            self.orphans(a, now, to)
        if to == "done" and a.get("reverses"):
            orig = self.get(a["reverses"])
            if orig and states.allowed(orig["state"], "reversed"):
                self.move(orig, "reversed", now, {"by": "agent", "reversed_by": a["action_id"],
                                                  "message": f"Reversed by {a['action_id']}"}, "agent")
        return ev

    def note(self, a: dict, now: dt.datetime, detail: dict, actor: str = "agent") -> dict:
        a["updated_ts"] = now
        return self._event(a, now, a["state"], detail, actor)

    def schedule(self, a: dict, step: dict, now: dt.datetime) -> dict:
        attempt = int(a.get("attempts") or 0)
        name = step["step"]
        key = f"{a['action_id']}:{attempt}:{name}" + (f":{step['index']}" if step.get("index") is not None else "")
        row = {"due_key": key, "action_id": a["action_id"], "attempt": attempt, "step": name,
               "due_ts": now + dt.timedelta(seconds=float(step.get("after") or 0)),
               "detail": {k: v for k, v in step.items() if k != "after"}, "created_ts": now, "done_ts": None,
               "outcome": None}
        self.due.append(row)
        return row

    def apply(self, a: dict, o: Outcome, now: dt.datetime, actor: str) -> None:
        if o.state and o.state != a["state"]:
            if states.allowed(a["state"], o.state):
                self.move(a, o.state, now, o.detail, actor, o.response)
            else:
                self.note(a, now, {**o.detail, "ignored": f"{o.state} arrived while the action was {a['state']}"},
                          actor)
                return
        elif o.state == a["state"] or o.state is None:
            if o.response:
                rec = dict(a.get("receipt") or {})
                rec["response"] = o.response
                a["receipt"] = rec
            self.note(a, now, {**o.detail, **({"response": o.response} if o.response else {})}, actor)
        for n in o.next:
            self.schedule(a, n, now)
        for e in o.effects:
            self.effect(a, e, now)

    # --- verbs ------------------------------------------------------------------------------------------------------
    def approve(self, a: dict, now: dt.datetime, by: str, role: str | None = None, mode: str = "approval",
                auto_submit: bool = True) -> None:
        states.check_verb("approve", a["state"])
        review = policy.second_review(a, self.events_for(a))
        extra: dict = {}
        if review:
            first = review["first_approval"]
            if first is None:
                # The first of two approvals: the action stays drafted until a coding supervisor approves it too.
                self.note(a, now, {"approval": 1, "by": by, "role": role or policy.ROLES.get(a.get("kind") or ""),
                                   "label": "Needs second review",
                                   "message": f"Approved by {by}. {review['reason']} A "
                                              f"{policy.SECOND_REVIEW_ROLE.lower()} reviews it before it goes out."},
                          "person")
                return
            via = next((e.get("detail") or {} for e in reversed(self.events_for(a)) if e.get("state") == "drafted"
                        and (e.get("detail") or {}).get("approval") == 1), {})
            if via.get("via") == "claim builder":
                raise states.IllegalTransition(
                    f"This correction is on draft claim {via.get('claim_id')}; a {policy.SECOND_REVIEW_ROLE.lower()} "
                    f"approves that claim in Patient 360's claim builder.", "second_review", a["state"], "approved",
                    "approve")
            if by == first["by"] or not policy.is_second_reviewer(by, role):
                raise states.IllegalTransition(
                    f"{review['reason']} The second approval comes from a {policy.SECOND_REVIEW_ROLE.lower()} other "
                    f"than {first['by']}: send by and role (\"{policy.SECOND_REVIEW_ROLE}\").", "second_review",
                    a["state"], "approved", "approve")
            role = role or policy.SECOND_REVIEW_ROLE
            extra = {"approval": 2, "first_approval_by": first["by"]}
        role = role or (policy.ESCALATION_ROLES.get("clinical") if a.get("tier") == "escalate" else
                        policy.ROLES.get(a.get("kind") or "", "Reviewer"))
        self.move(a, "approved", now, {"by": by, "role": role, "tier": a.get("tier"), **extra}, "person")
        if mode == "auto":
            a["veto_until"] = policy.veto_until(a.get("tier") or "approve", now)
            self.note(a, now, {"veto_until": _iso(a["veto_until"]), "veto_seconds": policy.veto_seconds(a.get("tier")
                                                                                                         or "approve"),
                               "message": f"Sends at {a['veto_until']:%H:%M:%S} unless someone withdraws it"}, "agent")
            return
        if auto_submit:
            why = self.blocked(a, now)
            if why:
                if not self.too_late(a, now, why):
                    self.note(a, now, {"waiting": why}, "agent")
                return
            self.submit(a, now, by=by)

    def too_late(self, a: dict, now: dt.datetime, why: str | None) -> bool:
        """A query whose record became final before it could go out is withdrawn: the house rule allows no query
        after the claim or note is final. True when it withdrew the action."""
        if a.get("kind") != "cdi_query" or not why or "after_final" not in why or a["state"] not in \
                states.BEFORE_SUBMISSION:
            return False
        final = self.query_final(a)
        self.move(a, "withdrawn", now, {"by": "agent", "reason": f"The record became final at {final}. House rule: no "
                                                                 f"query goes out after that (the AHIMA/ACDIS brief "
                                                                 f"allows retrospective queries; this department stops "
                                                                 f"at the final bill)", "check": "after_final"},
                  "agent")
        return True

    def query_final(self, a: dict) -> str | None:
        """When the query's record became final, looked up again now (a claim billed or a note signed since the
        draft), else as drafted."""
        q = (a.get("payload") or {}).get("query") or {}
        ctx = None
        try:
            ctx = self.env.context(a.get("csn") or "") if self.env and a.get("csn") else None
        except Exception:  # noqa: BLE001 - the drafted value stands
            ctx = None
        if ctx:
            from ccc.actions import queries
            fin = queries.final_ts(ctx)
            return fin.isoformat() if fin else None
        return q.get("final_ts")

    def withdraw(self, a: dict, now: dt.datetime, by: str, reason: str | None = None) -> None:
        states.check_verb("withdraw", a["state"])
        self.move(a, "withdrawn", now, {"by": by, "reason": reason or "Withdrawn before it was sent"},
                  "person" if by != "agent" else "agent")

    def blocked(self, a: dict, now: dt.datetime | None = None) -> str | None:
        """Why the action can't be sent yet, or None."""
        p = a.get("payload") or {}
        for dep in a.get("depends_on") or []:
            d = self.get(dep)
            if d and d["state"] not in states.SETTLED:
                return wait_text(dep, d)
        if a.get("kind") == "appeal" and p.get("kept_ready") and not p.get("denial"):
            return "Kept ready: it is sent only if the plan issues an adverse determination"
        if a.get("kind") in ("replacement_claim", "void_claim") and p.get("waits_for_payer_number") and \
                not p.get("ref_f8"):
            return p["waits_for_payer_number"]
        if a.get("kind") == "cdi_query" and p.get("operation") != "retract":
            from ccc import rules
            q = dict(p.get("query") or {})
            q["sent_ts"] = now.isoformat() if now else None
            q["final_ts"] = self.query_final(a)
            from ccc.actions import queries
            problems = [*rules.validate_query(q), *queries.unsupported_options(q)]
            if problems:
                return "The query fails the compliance check: " + "; ".join(v["code"] for v in problems)
        return None

    def submit(self, a: dict, now: dt.datetime, by: str | None = None, agent: bool = False,
               detail: dict | None = None) -> None:
        if a["state"] not in ("approved", "drafted", "retrying"):
            states.check_verb("submit", a["state"])
        why = self.blocked(a, now)
        if why:
            raise Blocked(why, "blocked", a["state"], "submit")
        attempt = int(a.get("attempts") or 0) + 1
        key = idempotency_key(a, attempt)
        # A key the target system has already answered (a resend after a crash or a double submit) gets the stored
        # answer back instead of a second call.
        stored = self.call_lookup(key) or next((c for c in self.calls if c["idempotency_key"] == key), None)
        a["attempts"] = attempt
        # The answers to this submission come at the pace in force now, even if the system's pace changes later.
        a["receipt"] = {**(a.get("receipt") or {}), "pace": getattr(self.env, "pace", None) or "demo"}
        if a.get("kind") == "cdi_query":
            q = dict((a.get("payload") or {}).get("query") or {})
            q["sent_ts"] = now.isoformat()
            a["payload"] = {**a["payload"], "query": q}
        conn = connectors.for_target(a.get("target_system"))
        if stored:
            self.replays.append(key)
            outcomes = [Outcome(**o) for o in (stored.get("response") or {}).get("outcomes") or []]
        else:
            a["_agent"] = agent
            outcomes = conn.submit(a, attempt, now, self.env)
            a.pop("_agent", None)
            self.calls.append({"idempotency_key": key, "action_id": a["action_id"], "target_system": a.get(
                "target_system"), "attempt": attempt, "ts": now,
                "request": {"payload_sha256": payload_hash(a), "by": by or ("agent" if agent else None)},
                "response": {"outcomes": [o.__dict__ for o in outcomes]}, "replays": 0})
        for i, o in enumerate(outcomes):
            if i == 0 and o.state == "submitted":
                o.detail = {**o.detail, "by": by or ("agent" if agent else None), "idempotency_key": key,
                            **(detail or {})}
            self.apply(a, o, now, conn.name)

    def retry(self, a: dict, now: dt.datetime, by: str, fix: dict | None = None) -> None:
        states.check_verb("retry", a["state"])
        last = last_rejection(self.events_for(a))
        # The fix is the agent's own, from the rejection it answers (a payer claim number found on the 835); a
        # case's script only says how the outside systems respond to what arrives.
        fix = fix or ((last or {}).get("detail") or {}).get("proposed_fix")
        detail: dict[str, Any] = {"by": by}
        p = dict(a.get("payload") or {})
        if fix and fix.get("field") == "REF*F8" and fix.get("value"):
            p["ref_f8"] = p["ref_f8_payer_claim_number"] = fix["value"]
            p["ref_f8_source"] = fix.get("source") or "835 CLP07"
            if p.get("x12"):
                p["x12"] = _with_ref_f8(p["x12"], fix["value"])
            detail.setdefault("fix", f"REF*F8 set to {fix['value']} from the {fix.get('source') or '835 (CLP07)'}"
                              if "adjustment" in str(fix.get("source") or "") else
                              "REF*F8 filled with the payer claim number from the 835 (CLP07)")
            detail["ref_f8"] = fix["value"]
        elif fix and fix.get("field") == "resend":
            detail.setdefault("fix", "Sent again once the account was free")
        elif fix:
            detail["fix"] = fix
        else:
            detail["fix"] = "Sent again as it was"
        a["payload"] = p
        self.move(a, "retrying", now, detail, "person" if by != "agent" else "agent")
        self.submit(a, now, by=by, agent=by == "agent")

    def reverse(self, a: dict, now: dt.datetime, by: str, reason: str | None = None) -> dict:
        states.check_verb("reverse", a["state"])
        if a.get("reversed_by"):
            r = self.get(a["reversed_by"])
            if r and r["state"] not in ("withdrawn",):
                raise Blocked(f"{a['reversed_by']} already reverses this action.", "already_reversing", a["state"],
                              "reverse")
        if not self.reversal:
            raise Blocked("Reversal isn't available here.", "no_reversal", a["state"], "reverse")
        new = self.reversal({**a, "_events": self.events_for(a)}, now, reason)
        if a.get("priority") is not None:
            new.setdefault("priority", a["priority"])
        k = 1
        while self.get(f"{a['action_id']}-r{k}"):
            k += 1
        new["action_id"] = f"{a['action_id']}-r{k}"
        new = self.add(new, now, {"reverses": a["action_id"], "by": by, "reason": reason}, "agent")
        a["reversed_by"] = new["action_id"]
        self.note(a, now, {"by": by, "reversal": new["action_id"], "message": f"Reversal {new['action_id']} drafted; "
                           f"this action is reversed when it is done"}, "person" if by != "agent" else "agent")
        return new

    def events_for(self, a: dict) -> list[dict]:
        hist = a.get("_events") or []
        return [*hist, *[e for e in self.events if e["action_id"] == a["action_id"]]]

    # --- scheduled answers and side effects -------------------------------------------------------------------------
    def step_due(self, row: dict, now: dt.datetime) -> None:
        a = self.get(row["action_id"])
        key = row["due_key"]
        if not a:
            self.due_done[key] = (now, "missing")
            return
        if a["state"] in states.FINAL or (row["step"] not in ("release",) and int(row.get("attempt") or 0) !=
                                         int(a.get("attempts") or 0)):
            self.due_done[key] = (now, "skipped")
            return
        conn = connectors.for_target(a.get("target_system"))
        detail = row.get("detail") or {}
        if isinstance(detail, str):
            detail = json.loads(detail)
        if row["step"] == "scripted":
            outcomes = conn.replay(a, detail, now, self.env)
        else:
            outcomes = conn.step(a, row["step"], detail, now, self.env)
        for o in outcomes:
            self.apply(a, o, now, conn.name)
        self.due_done[key] = (now, "applied" if outcomes else "nothing")

    def effect(self, a: dict, e: dict, now: dt.datetime) -> None:
        kind = e.get("type")
        p = a.get("payload") or {}
        q = p.get("query") or {}
        if kind == "query_sent":
            self.query_rows[e["query_id"]] = {
                "query_id": e["query_id"], "hsp_account_id": p.get("hsp_account_id"), "csn": a.get("csn"),
                "prov_id": p.get("prov_id"), "condition": q.get("condition"), "question": q.get("question"),
                "options": q.get("options"), "indicators": q.get("indicators"), "status": "sent",
                "sent_ts": now, "answered_ts": None, "answer": None}
        elif kind == "query_answered":
            row = self.query_rows.get(e["query_id"]) or {
                "query_id": e["query_id"], "hsp_account_id": p.get("hsp_account_id"), "csn": a.get("csn"),
                "prov_id": p.get("prov_id"), "condition": q.get("condition"), "question": q.get("question"),
                "options": q.get("options"), "indicators": q.get("indicators"),
                "sent_ts": a.get("submitted_ts")}
            # Logged as answered once the answer is authenticated (signed into the record), with the time it came.
            row.update({"status": "answered", "answered_ts": _when(e.get("answered_ts")) or now,
                        "answer": e.get("answer")})
            self.query_rows[e["query_id"]] = row
            codes = e.get("codes") or {}
            if (codes.get("add") or codes.get("replace")) and self.followup:
                draft = self.followup(a, {**e, "base": self.coding_base(a)}, now)
                if draft and a.get("priority") is not None:
                    draft.setdefault("priority", a["priority"])
                if draft and not self.get(draft["action_id"]):
                    new = self.add(draft, now, {"from_answer": e["query_id"], "answer": e.get("answer")}, "agent")
                    self.hold_for(a, new, now)
            self.unblock(a, e, now)
        elif kind == "query_retracted":
            row = self.query_rows.get(e["query_id"]) or {"query_id": e["query_id"]}
            row["status"] = "retracted"
            self.query_rows[e["query_id"]] = row

    def coding_base(self, a: dict) -> dict | None:
        """The latest coding change on the query's account that still stands (not withdrawn or reversed, not a
        reversal): what an answer's codes are merged into."""
        if self.related:
            for aid in self.related("coding", a["action_id"]):
                self.get(aid)
        acct, csn = a.get("hsp_account_id"), a.get("csn")
        own = f"{a['action_id']}-f"
        cands = [x for x in self.actions.values() if x.get("kind") == "coding_change" and not x.get("reverses")
                 and x["state"] not in ("withdrawn", "reversed") and not x["action_id"].startswith(own)
                 and ((acct and x.get("hsp_account_id") == acct) or (not acct and x.get("csn") == csn))]
        return max(cands, key=lambda x: (str(x.get("drafted_ts") or ""), x["action_id"]), default=None)

    def _around(self, relation: str, action_id: str) -> list[dict]:
        """Actions related to action_id: 'holds' (claim holds released by it) or 'dependents' (waiting for it)."""
        if self.related:
            for aid in self.related(relation, action_id):
                self.get(aid)
        if relation == "holds":
            return [h for h in self.actions.values() if h.get("kind") == "claim_hold" and any(
                w.get("action_id") == action_id for w in (h.get("payload") or {}).get("release_when") or [])]
        return [x for x in self.actions.values() if action_id in (x.get("depends_on") or [])]

    def hold_for(self, a: dict, new: dict, now: dt.datetime) -> None:
        """A claim hold waiting for query `a` also waits for the coding change its answer produced."""
        for h in self._around("holds", a["action_id"]):
            if h["state"] in states.SETTLED:
                continue
            waits = (h.get("payload") or {}).get("release_when") or []
            if any(w.get("action_id") == a["action_id"] for w in waits) and \
                    not any(w.get("action_id") == new["action_id"] for w in waits):
                h["payload"] = {**h["payload"], "release_when": [*waits, {"action_id": new["action_id"],
                                                                          "until": "done"}]}
                self.note(h, now, {"message": f"Also waits for {new['action_id']}, the coding of the answer",
                                   "waits_for": new["action_id"]}, "agent")

    def unblock(self, a: dict, e: dict, now: dt.datetime) -> None:
        """Actions waiting for this query's answer: unblocked when the answer supports them, withdrawn otherwise."""
        for dep in list(self.waiting_on(a["action_id"])):
            codes = e.get("codes") or {}
            wanted = (dep.get("payload") or {}).get("code")
            supports = any(x.get("code") == wanted for x in codes.get("add") or [])
            if dep["state"] not in states.BEFORE_SUBMISSION:
                continue
            if supports:
                self.note(dep, now, {"unblocked_by": a["action_id"], "answer": e.get("answer"),
                                     "message": f"{e.get('answer')}: no longer waiting"}, "agent")
                if dep["state"] == "approved" and not dep.get("veto_until") and not self.blocked(dep, now):
                    self.submit(dep, now, agent=True, detail={"message": "No longer waiting; sent"})
            else:
                self.move(dep, "withdrawn", now, {"by": "agent", "reason": f"The answer to {e['query_id']} was "
                                                  f"\"{e.get('answer')}\", so nothing is added"}, "agent")

    def waiting_on(self, action_id: str) -> list[dict]:
        return self._around("dependents", action_id)

    def settle(self, now: dt.datetime) -> int:
        """Release the holds whose work has all settled (after the transitions and their effects, so a coding change
        drafted from an answer is waited for too). Returns how many were released."""
        n, seen = 0, set()
        while self.settled:
            aid = self.settled.pop(0)
            for h in self._around("holds", aid):
                p = h.get("payload") or {}
                if h["action_id"] in seen or h["state"] != "acknowledged" or p.get("operation") == "release":
                    continue
                waits = [w.get("action_id") for w in p.get("release_when") or []]
                if waits and all((self.get(w) or {}).get("state", "done") in states.SETTLED for w in waits):
                    seen.add(h["action_id"])
                    self.step_due({"due_key": f"{h['action_id']}:release:{now.isoformat()}",
                                   "action_id": h["action_id"], "attempt": h.get("attempts"), "step": "release",
                                   "detail": {"message": f"Released after {_and(waits)} finished; claim "
                                                         f"{p.get('claim_id')} goes out in the next batch",
                                              "released_by": waits}}, now)
                    n += 1
        return n

    def orphans(self, q: dict, now: dt.datetime, how: str) -> None:
        """A query withdrawn or retracted before its answer leaves nothing for its dependents to wait for."""
        qid = (q.get("payload") or {}).get("query_id") or q["action_id"]
        for dep in list(self.waiting_on(q["action_id"])):
            if dep["state"] in states.BEFORE_SUBMISSION:
                self.move(dep, "withdrawn", now, {"by": "agent", "reason": f"Query {qid} was {how} before an answer, "
                                                                           f"so nothing is added"}, "agent")


def last_rejection(events: list[dict]) -> dict | None:
    """The event that rejected the action, with the target system's answer and any proposed fix; not a later note
    recorded while it stayed rejected (an automatic retry's veto window, for one), which carries neither."""
    for e in reversed(events or []):
        d = e.get("detail") or {}
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except ValueError:
                d = {}
        if e.get("state") == "rejected" and (d.get("proposed_fix") or d.get("response")):
            return {**e, "detail": d}
    return None


def _and(items: list[str]) -> str:
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else "the review"


def _with_ref_f8(x12: str, value: str) -> str:
    lines = [ln for ln in x12.split("\n") if not ln.startswith("REF*F8*")]
    out = []
    for ln in lines:
        out.append(ln)
        if ln.startswith("CLM*"):
            out.append(f"REF*F8*{value}~")
    return "\n".join(out)



def reversal_draft(a: dict, now: dt.datetime, reason: str | None) -> dict:
    """The new action that undoes a submitted one, as the real systems require."""
    p = copy.deepcopy(a.get("payload") or {})
    kind = a["kind"]
    new_kind, target, summary = kind, a.get("target_system"), f"Reverse {a['action_id']}"
    if kind == "replacement_claim":
        lines = [dict(ln) for ln in p.get("lines") or []]
        for ch in p.get("changes") or []:
            # A line whose code the replacement changed gets its billed code back.
            if isinstance(ch, dict) and ch.get("op") == "code":
                for ln in lines:
                    if ln.get("code") == ch.get("to"):
                        ln["code"] = ch.get("from")
                        break
        restored = lines + [{**r, "units": r.get("units") or 1, "dx": r.get("dx") or []}
                            for r in p.get("removed_lines") or []]
        np = {**p, "frequency": "7", "clm05_3": "7", "lines": restored, "removed_lines": [],
              "original_claim_id": p.get("original_claim_id"), "reverses_payload": True,
              "dx": p.get("dx_before") or p.get("dx"), "dx_before": p.get("dx_after"),
              "dx_after": p.get("dx_before") or p.get("dx_after"), "changes": [], "lines_changed": [],
              "charge_correction": None}
        if lines or p.get("removed_lines"):
            np["billed"] = round(sum(float(ln.get("charge") or 0) for ln in restored), 2)
        np.update(_inverse_payment(p))
        # The payer numbered the claim again when it paid the replacement (835 CLP07); the reversal replaces that one.
        latest = next((d.get("new_payer_claim_number") for d in (e.get("detail") or {} for e in
                                                                 reversed(a.get("_events") or []))
                       if isinstance(d, dict) and d.get("new_payer_claim_number")), None)
        if latest:
            np.update({"ref_f8": latest, "ref_f8_payer_claim_number": latest,
                       "ref_f8_source": f"835 for {a['action_id']} (CLP07)", "ref_f8_fix": None})
        summary = f"Send a replacement claim that restores claim {p.get('original_claim_id')} as it was before {a['action_id']}."
        p = np
    elif kind == "void_claim":
        new_kind = "replacement_claim"
        paid = -(p.get("expected_payment_change") or 0) or None
        p = {**p, "frequency": "1", "clm05_3": "1", "void_reason": None,
             "type_of_bill": (p.get("type_of_bill") or "")[:3] + "1" if p.get("type_of_bill") else None,
             "expected_payment_change": paid, "rebill": None,
             "note": "A voided claim can't be reinstated; this sends it again as a new original claim."}
        summary = f"Send claim {p.get('original_claim_id')} again as a new claim, after void {a['action_id']}."
    elif kind == "coding_change":
        p = {**p, "dx_before": p.get("dx_after"), "dx_after": p.get("dx_before"),
             "add": [{"code": r["code"]} for r in p.get("remove") or []],
             "remove": [{"code": x["code"]} for x in p.get("add") or []],
             "replace": [{"from": r.get("to"), "to": r.get("from")} for r in p.get("replace") or []],
             "poa_changes": [{"code": c["code"], "from": c.get("to"), "to": c.get("from")} for c in
                             p.get("poa_changes") or []],
             "drg_before": p.get("drg_after"), "drg_after": p.get("drg_before"),
             "price_before": p.get("price_after"), "price_after": p.get("price_before")}
        summary = f"Restore the codes {a['action_id']} changed on account {p.get('hsp_account_id')}."
    elif kind == "claim_hold":
        p = {**p, "operation": "release"}
        summary = f"Release the hold {a['action_id']} placed on claim {p.get('claim_id')}."
    elif kind == "charge_correction":
        p = {**p, "credit": p.get("debit"), "debit": p.get("credit")}
        if p.get("lines"):
            p["credit"], p["debit"], p["lines"] = None, None, []
            p["credit_lines"] = (a.get("payload") or {}).get("lines")
        summary = f"Reverse charge correction {a['action_id']} on charge {p.get('charge_id')}."
    elif kind == "cdi_query":
        p = {**p, "operation": "retract"}
        summary = f"Retract query {p.get('query_id')} in the provider's In Basket."
    elif kind == "appeal":
        p = {**p, "operation": "withdraw_appeal",
             "appeal_confirmation": next((r.get("code") for r in (a.get("receipt") or {}).get("responses") or []
                                          if str(r.get("code") or "").startswith("APL-")), None)}
        summary = f"Withdraw the appeal {a['action_id']} on the payer's portal."
    elif kind == "quality_fix":
        p = {**p, "from": p.get("to"), "to": p.get("from")}
        summary = f"Restore the {p.get('field')} value and resend the QRDA I file, undoing {a['action_id']}."
    elif kind == "birth_certificate_correction":
        p = {**p, "from": p.get("to"), "to": p.get("from"), "amendment": True}
        item = (p.get("item") or "the worksheet item").split(": ", 1)[-1]
        summary = f"Ask the registrar to set {item} back to {p.get('to')}, undoing {a['action_id']}."
    elif kind == "problem_list_add":
        p = {**p, "operation": "entered_in_error",
             "condition_id": next((r.get("id") for r in (a.get("receipt") or {}).get("responses") or []
                                   if str(r.get("id") or "").startswith("Condition/")), None)}
        summary = f"Mark the problem list entry from {a['action_id']} as entered in error."
    _regenerate(p, new_kind, a, now)
    reason_text = f" Reason: {reason.rstrip('.')}." if reason else ""
    return {"action_id": f"{a['action_id']}-r1", "kind": new_kind, "finding_ids": list(a.get("finding_ids") or []),
            "tier": "approve", "target_system": target, "state": "drafted", "payload": p,
            "summary": summary + reason_text,
            "receipt": {"inputs": [{"label": f"Action {a['action_id']}, {a.get('state')}", "ref": f"action:{a['action_id']}"}],
                        "checks": [{"label": "A submitted action is undone by a new one, never withdrawn",
                                    "result": "passed"}],
                        "rule_versions": (a.get("receipt") or {}).get("rule_versions") or [],
                        "decided": "Reversal requested by a person."},
            "csn": a.get("csn"), "hsp_account_id": a.get("hsp_account_id"), "hospital_id": a.get("hospital_id"),
            "payer_id": a.get("payer_id"), "module": a.get("module"), "case_id": a.get("case_id"),
            "record": a.get("record"), "reverses": a["action_id"], "origin": "reversal", "attempts": 0,
            "tier_reason": "A person approves every reversal.", "dollars": -(a.get("dollars") or 0) if a.get("dollars")
            else None}


def _inverse_payment(p: dict) -> dict:
    """A reversal's payment fields: what the payer paid after the action becomes what it pays before, and back."""
    out: dict[str, Any] = {}
    for before, after in (("paid_before", "expected_paid"), ("allowed_before", "expected_allowed"),
                          ("price_before", "price_after")):
        if p.get(before) is not None or p.get(after) is not None:
            out[before], out[after] = p.get(after), p.get(before)
    if p.get("expected_payment_change") is not None:
        out["expected_payment_change"] = round(-float(p["expected_payment_change"]), 2)
    return out


def _regenerate(p: dict, kind: str, a: dict, now: dt.datetime) -> None:
    """The reversal's own transaction: a new 837, DFT, QRDA summary or registrar task from its payload, never the
    original's."""
    if kind == "replacement_claim" and (p.get("x12") or p.get("claim_kind")):
        p["x12"] = x12_for(p, p.get("original_claim_id") or "", p.get("setting") or "", p.get("payer_id"), now)
    elif kind == "charge_correction":
        mrn = p.get("mrn") or _pid_mrn(p.get("hl7"))
        if p.get("credit_lines"):
            p["hl7"] = formats.hl7_dft_lines(p.get("csn") or "", mrn, [], now, credit=p["credit_lines"])
        else:
            p["hl7"] = formats.hl7_dft({"charge_id": p.get("charge_id") or f"{p.get('csn')}-reversal"}, p.get("credit"),
                                       p.get("debit"), mrn, p.get("csn") or "", now)
    elif kind == "quality_fix" and isinstance(p.get("qrda"), dict):
        q = p["qrda"]
        p["qrda"] = formats.qrda_summary((q.get("patient") or {}).get("mrn") or "", q.get("encounter") or "",
                                         q.get("measures") or [], q.get("period") or "", p.get("field") or "",
                                         p.get("from"), p.get("to"), now)
    elif kind == "birth_certificate_correction" and p.get("task"):
        t = p["task"]
        p["task"] = formats.ncdave_task(t.get("child") or "", t.get("encounter") or "", p.get("item") or "",
                                        p.get("from"), p.get("to"), p.get("due_date") or t.get("due") or "",
                                        t.get("evidence") or [])
        p["current_value"], p["chart_value"] = p.get("from"), p.get("to")


def _pid_mrn(hl7: str | None) -> str:
    for seg in (hl7 or "").split("\r"):
        if seg.startswith("PID|"):
            parts = seg.split("|")
            return (parts[3] if len(parts) > 3 else "").split("^")[0]
    return ""


def x12_for(p: dict, claim_id: str, setting: str, payer_id: str | None, now: dt.datetime) -> str:
    return formats.x12_837(p.get("claim_kind") or "837P", claim_id, p.get("frequency") or "7",
                           float(p.get("billed") or 0), p.get("dx") or [], p.get("lines") or [], p.get("ref_f8"),
                           setting, p.get("type_of_bill"), now, payer_id,
                           p.get("payer") or plain.PAYERS.get(payer_id or ""), p.get("place_of_service"))
