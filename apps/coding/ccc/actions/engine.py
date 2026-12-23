"""The actions engine: the verbs the API calls, the scheduler tick, the system mode, and the events it publishes.

    engine.act("c3-a01", "approve", by="Revenue integrity analyst")   -> {action_id, state, ts, detail, action}
    engine.tick()                                                       # veto windows, owed answers, holds, retries
    engine.set_mode("auto", by="...") / engine.mode_info()
    engine.list_actions(state=..., tier=..., hospital=..., limit=...) / engine.get_action(id)
    engine.for_encounter(csn)                                           # the 5.2 `actions` list for an encounter

Every change happens in one short writer transaction (ccc.db.writer()); each transition writes an action_event and,
after the commit, goes out as an SSE `action` event ({action_id, state, ts, detail, ...}). Finding statuses follow the
actions (in_progress once one is approved, resolved when they are done) and go out as `finding` events; a mode change
goes out as a `mode` event.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import logging
import time
from typing import Any, Iterator

import ccc
from ccc import db
from ccc.actions import clock, context, drafters, epic, lifecycle, plain, policy, states, store, titles
from ccc.actions.connectors import Env
from ccc.actions.lifecycle import Machine
from ccc.actions.states import IllegalTransition

log = logging.getLogger("ccc.actions")

DEFAULT_PERSON = "Coding command center user (Simulated)"


class NotFound(KeyError):
    pass


# --- sessions ----------------------------------------------------------------------------------------------------------
def env_for(con, pace: str | None = None) -> Env:
    cache: dict[str, Any] = {}

    def ctx(csn: str):
        if csn not in cache:
            cache[csn] = context.load(csn, con)
        return cache[csn]
    return Env(pace=pace or store.pace(con), context=ctx)


def _related(con):
    def related(relation: str, action_id: str) -> list[str]:
        needle = f'%"{action_id}"%'
        if relation == "holds":
            sql = ("SELECT action_id FROM action WHERE kind = 'claim_hold' AND state NOT IN ('done', 'withdrawn', "
                   "'reversed') AND CAST(json_extract(payload, '$.release_when') AS VARCHAR) LIKE ?")
        elif relation == "coding":
            # The coding changes on the same account (or encounter) as action_id.
            return [r["action_id"] for r in db.rows(
                "SELECT c.action_id FROM action c JOIN action q ON q.action_id = ? WHERE c.kind = 'coding_change' "
                "AND c.state NOT IN ('withdrawn', 'reversed') AND ((q.hsp_account_id IS NOT NULL AND "
                "c.hsp_account_id = q.hsp_account_id) OR (q.hsp_account_id IS NULL AND c.csn = q.csn))",
                [action_id], con=con)]
        else:
            sql = "SELECT action_id FROM action WHERE CAST(depends_on AS VARCHAR) LIKE ?"
        return [r["action_id"] for r in db.rows(sql, [needle], con=con)]
    return related


def machine(con, env: Env | None = None) -> Machine:
    return Machine(env or env_for(con), loader=lambda aid: store.get(con, aid),
                   loader_many=lambda ids: store.get_many(con, ids),
                   call_lookup=lambda key: store.call(con, key),
                   followup=lambda a, e, now: followup_draft(con, a, e, now),
                   reversal=lifecycle.reversal_draft, seq=store.max_seq(con), related=_related(con))


def publish_all(items: list[tuple[str, dict]]) -> None:
    for event, data in items:
        try:
            ccc.publish(event, db.jsonable(data))
        except Exception:  # noqa: BLE001
            log.exception("publish failed")


@contextlib.contextmanager
def session(now: dt.datetime | None = None, wait: float | None = None) -> Iterator[tuple[Any, Machine, dt.datetime]]:
    """A writer transaction with a Machine; saves on success and publishes after the commit."""
    now = now or clock.now()
    with db.writer(wait=wait) as con:
        m = machine(con)
        yield con, m, now
        m.settle(now)
        store.save(con, m, now)
        out = list(m.published)
    wake()
    publish_all(out)


# --- verbs -------------------------------------------------------------------------------------------------------------
def act(action_id: str, verb: str, by: str | None = None, role: str | None = None, reason: str | None = None,
        key: str | None = None, fix: dict | None = None, now: dt.datetime | None = None) -> dict:
    """Apply a verb (approve, withdraw, submit, retry, reverse). Raises NotFound, IllegalTransition or Blocked."""
    if verb not in states.VERBS:
        raise IllegalTransition(f"Unknown verb {verb!r}; use one of {', '.join(states.VERBS)}.", "unknown_verb")
    by = by or DEFAULT_PERSON
    created: dict | None = None
    with session(now) as (con, m, now):
        a = m.get(action_id)
        if not a:
            raise NotFound(action_id)
        if key:
            prior = db.rows("SELECT * FROM action_event WHERE action_id = ? AND json_extract_string(detail, "
                            "'$.request_key') = ? ORDER BY seq DESC LIMIT 1", [action_id, key], con=con)
            if prior:
                ev = prior[0]
                return {"action_id": action_id, "state": a["state"], "ts": ev["ts"], "detail": ev["detail"],
                        "replayed": True, "action": public(a, a.get("_events") or [], store.mode(con),
                                                           ecache=epic.load(con, [a]))}
        mode = store.mode(con)
        start = len(m.events)
        if verb == "approve":
            m.approve(a, now, by, role, mode)
        elif verb == "withdraw":
            m.withdraw(a, now, by, reason)
        elif verb == "submit":
            if a["state"] == "drafted" and not (a.get("tier") == "auto" and mode == "auto"):
                raise IllegalTransition("Approve this action first. Only an auto-tier action in Auto mode is sent "
                                        "without an approval.", "needs_approval", a["state"], "submitted", "submit")
            if a["state"] not in ("drafted", "approved"):
                states.check_verb("submit", a["state"])
            m.submit(a, now, by=by, detail={"skipped_veto": True} if a.get("veto_until") else None)
        elif verb == "retry":
            m.retry(a, now, by, fix)
        elif verb == "reverse":
            created = m.reverse(a, now, by, reason)
        mine = [e for e in m.events[start:] if e["action_id"] == action_id]
        if key and mine:
            mine[0]["detail"]["request_key"] = key
        last = mine[-1] if mine else {"ts": now, "detail": {}}
        result = {"action_id": action_id, "state": a["state"], "ts": last["ts"], "detail": last["detail"]}
        hist = (a.get("_events") or []) + [e for e in m.events if e["action_id"] == action_id]
        ecache = epic.load(con, [a, *([created] if created else [])])
        result["action"] = public(a, hist, mode, now, ecache=ecache)
        if created:
            result["created"] = public(created, [e for e in m.events if e["action_id"] == created["action_id"]], mode,
                                       now, ecache=ecache)
    return db.jsonable(result)


def set_mode(mode: str, by: str | None = None, now: dt.datetime | None = None) -> dict:
    if mode not in policy.MODES:
        raise ValueError(f"mode is approval or auto, not {mode!r}")
    with session(now) as (con, m, now):
        prev = store.mode(con)
        store.set_setting(con, "mode", mode, by or DEFAULT_PERSON, now)
        if mode == "approval":
            for r in db.rows("SELECT action_id FROM action WHERE veto_until IS NOT NULL AND state IN ('drafted', "
                             "'rejected')", con=con):
                a = m.get(r["action_id"])
                a["veto_until"] = None
                m.note(a, now, {"message": "Approval mode: waits for a person", "veto": "cleared"}, "agent")
        m.published.append(("mode", {"mode": mode, "previous": prev, "by": by or DEFAULT_PERSON, "ts": now.isoformat()}))
    return mode_info()


def set_pace(pace: str, by: str | None = None, now: dt.datetime | None = None) -> dict:
    if pace not in policy.PACES:
        raise ValueError(f"pace is demo or real, not {pace!r}")
    now = now or clock.now()
    with db.writer() as con:
        store.set_setting(con, "pace", pace, by or DEFAULT_PERSON, now)
    wake()
    return mode_info()


def mode_info() -> dict:
    with db.reader() as con:
        row = store.setting_row(con, "mode") if "action_setting" in db.tables(con) else None
        mode = store.mode(con)
        pace = store.pace(con)
        counts: dict = {}
        if "action" in db.tables(con):
            counts = {r["state"]: r["n"] for r in db.rows("SELECT state, count(*) AS n FROM action GROUP BY state",
                                                          con=con)}
            veto = db.rows("SELECT action_id, tier, veto_until FROM action WHERE veto_until IS NOT NULL ORDER BY "
                           "veto_until", con=con)
        else:
            veto = []
    return db.jsonable({"mode": mode, "pace": pace, "updated_ts": (row or {}).get("updated_ts"),
                        "updated_by": (row or {}).get("updated_by"), "now": clock.now(),
                        "veto_seconds": dict(policy.VETO_SECONDS), "veto_windows": veto, "states": counts,
                        "policy": policy.describe(),
                        "modes": {"approval": "Every action waits for a person; an approved action is sent at once.",
                                  "auto": "Auto-tier actions wait out a veto window and then go by themselves; "
                                          "approved actions wait out their tier's veto window before they are sent."}})


# --- the scheduler -----------------------------------------------------------------------------------------------------
# --- the scheduler -----------------------------------------------------------------------------------------------------
REFRESH_SECONDS = 15.0  # the longest an idle tick trusts its wake time (another process may have written meanwhile)
SWEEP_SECONDS = 60.0    # how often holds and waiting dependents are looked at, behind the releases done in-session
_wake: dict[str, Any] = {"db": None, "at": None, "read": float("-inf"), "sweep": float("-inf")}


def wake() -> None:
    """The next tick reads the database again (called after every write in this process)."""
    _wake["read"] = float("-inf")


def next_wake(con, now: dt.datetime, mode: str) -> dt.datetime | None:
    """When the scheduler next has work: the earliest answer a simulated system owes (action_due.due_ts, indexed),
    the earliest veto window, a hold's latest release; now when Auto mode has a window to open or a safe retry."""
    times = [db.scalar("SELECT min(due_ts) FROM action_due WHERE done_ts IS NULL", con=con),
             db.scalar("SELECT min(veto_until) FROM action WHERE veto_until IS NOT NULL AND state IN ('drafted', "
                       "'approved', 'rejected')", con=con),
             db.scalar("SELECT min(submitted_ts + to_days(TRY_CAST(json_extract_string(payload, "
                       "'$.release_after_days') AS INTEGER))) FROM action WHERE kind = 'claim_hold' AND state = "
                       "'acknowledged' AND TRY_CAST(json_extract_string(payload, '$.release_after_days') AS INTEGER) "
                       "IS NOT NULL", con=con)]
    if mode == "auto" and any(_auto_pending(con).values()):
        times.append(now)
    found = [clock.ts(t) for t in times if t]
    return min(found) if found else None


def _auto_pending(con) -> dict:
    """Auto mode's work: drafted auto-tier actions without a window while fewer than AUTO_OPEN run, and rejections
    with a safe fix that have no retry window yet."""
    out = {"auto": int(db.scalar("SELECT count(*) FROM action WHERE state = 'drafted' AND tier = 'auto' AND "
                                 "veto_until IS NULL", con=con) or 0)}
    if out["auto"] and int(db.scalar("SELECT count(*) FROM action WHERE state = 'drafted' AND tier = 'auto' AND "
                                     "veto_until IS NOT NULL", con=con) or 0) >= policy.AUTO_OPEN:
        out["auto"] = 0
    out["retry"] = len(_safe_rejections(con, 1))
    return out


def _sweep(con, now: dt.datetime) -> tuple[list[str], list[str]]:
    """(holds whose waits have all settled or whose latest release has come, approved actions whose dependencies
    have settled), with reads only. The machine releases and sends these as transitions happen; this is the net."""
    held = [store._parse(r) for r in db.rows("SELECT action_id, payload, submitted_ts FROM action WHERE kind = "
                                             "'claim_hold' AND state = 'acknowledged'", con=con)]
    waiting = [store._parse(r) for r in db.rows("SELECT action_id, depends_on FROM action WHERE state = 'approved' AND "
                                                "veto_until IS NULL AND depends_on IS NOT NULL", con=con)]
    ids = sorted({w.get("action_id") for h in held for w in (h.get("payload") or {}).get("release_when") or []} |
                 {d for w in waiting for d in w.get("depends_on") or []} - {None})
    st = {r["action_id"]: r["state"] for r in db.rows("SELECT action_id, state FROM action WHERE action_id IN "
                                                      "(SELECT unnest(?))", [ids or [""]], con=con)}

    def settled(i: str | None) -> bool:
        return st.get(i or "", "done") in states.SETTLED

    def ready(h: dict) -> bool:
        p = h.get("payload") or {}
        if p.get("operation") == "release":
            return False
        waits = [w.get("action_id") for w in p.get("release_when") or []]
        late = p.get("release_after_days") and h.get("submitted_ts") and \
            clock.ts(h["submitted_ts"]) + dt.timedelta(days=int(p["release_after_days"])) <= now
        return bool(late) or bool(waits and all(settled(w) for w in waits))
    return ([h["action_id"] for h in held if ready(h)],
            [w["action_id"] for w in waiting if w.get("depends_on") and all(settled(d) for d in w["depends_on"])])


TICK_ROWS = 50  # the most of each kind of work one pass takes on, so its write transaction stays short


def tick(now: dt.datetime | None = None, limit: int = TICK_ROWS) -> dict:
    """One pass of the scheduler, safe to call every second. It reads the database only when its wake time has come
    or every REFRESH_SECONDS (to see another process's writes); when nothing is due it stops there. What is due (the
    answers owed up to now, expired veto windows, Auto mode's windows and retries, the holds and dependents the sweep
    finds) runs in one short write transaction, at most `limit` of each, with the actions it touches loaded in one
    query; the rest waits for the next pass."""
    now = now or clock.now()
    mono = time.monotonic()
    key = str(db.current_path())
    sweep = mono - _wake["sweep"] >= SWEEP_SECONDS
    if _wake["db"] == key and mono - _wake["read"] < REFRESH_SECONDS and not sweep and \
            (_wake["at"] is None or now < _wake["at"]):
        return {"idle": True}
    holds: list[str] = []
    sendable: list[str] = []
    try:
        with db.reader() as con:
            if "action" not in db.tables(con):
                return {"idle": True, "reason": "no action table"}
            mode = store.mode(con)
            at = next_wake(con, now, mode)
            if sweep:
                holds, sendable = _sweep(con, now)
    except db.DatabaseUnavailable as e:
        return {"idle": True, "reason": e.reason}
    _wake.update(db=key, at=at, read=mono)
    if sweep:
        _wake["sweep"] = mono
    if (at is None or at > now) and not holds and not sendable:
        return {"idle": True}
    done: dict[str, int] = {"steps": 0, "submitted": 0, "windows": 0, "released": 0, "retried": 0}
    try:
        with session(now, wait=3.0) as (con, m, now):
            rows = store.due_rows(con, now, limit)
            vetoes = [r["action_id"] for r in db.rows(
                "SELECT action_id FROM action WHERE veto_until IS NOT NULL AND veto_until <= ? AND state IN "
                "('drafted', 'approved', 'rejected') ORDER BY veto_until LIMIT ?", [now, limit], con=con)]
            holds, sendable = holds[:limit], sendable[:limit]
            m.preload([r["action_id"] for r in rows] + vetoes + holds + sendable)
            for row in rows:
                m.step_due(row, now)
                done["steps"] += 1
            _veto_expired(con, m, now, mode, done, vetoes)
            if mode == "auto":
                _open_windows(con, m, now, done)
                _auto_retry(con, m, now, done, limit)
            late = [r["action_id"] for r in db.rows(
                "SELECT action_id FROM action WHERE kind = 'claim_hold' AND state = 'acknowledged' AND "
                "submitted_ts + to_days(TRY_CAST(json_extract_string(payload, '$.release_after_days') AS INTEGER)) "
                "<= ?", [now], con=con)]
            _release_holds(con, m, now, done, sorted(set(holds) | set(late)))
            _send_unblocked(con, m, now, done, sendable)
    except db.DatabaseUnavailable as e:
        return {"idle": True, "reason": e.reason}
    return {"idle": False, "mode": mode, **done}


def _veto_expired(con, m: Machine, now: dt.datetime, mode: str, done: dict, ids: list[str]) -> None:
    for aid in ids:
        a = m.get(aid)
        if not a or not a.get("veto_until") or clock.ts(a["veto_until"]) > now:
            continue
        if a["state"] == "rejected":
            a["veto_until"] = None
            try:
                m.retry(a, now, "agent")
                done["retried"] += 1
            except IllegalTransition as e:
                m.note(a, now, {"message": f"Automatic retry stopped: {e}"}, "agent")
            continue
        if a["state"] == "drafted" and (mode != "auto" or a.get("tier") != "auto"):
            a["veto_until"] = None
            m.note(a, now, {"message": "Waits for a person", "veto": "cleared"}, "agent")
            continue
        why = m.blocked(a, now)
        if why:
            a["veto_until"] = None
            if not m.too_late(a, now, why):
                m.note(a, now, {"waiting": why}, "agent")
            continue
        m.submit(a, now, agent=True, detail={"veto": "expired"})
        done["submitted"] += 1


def _open_windows(con, m: Machine, now: dt.datetime, done: dict) -> None:
    running = int(db.scalar("SELECT count(*) FROM action WHERE state = 'drafted' AND tier = 'auto' AND veto_until IS "
                            "NOT NULL", con=con) or 0)
    room = max(policy.AUTO_OPEN - running, 0)
    if not room:
        return
    rows = db.rows("SELECT action_id FROM action WHERE state = 'drafted' AND tier = 'auto' AND veto_until IS NULL "
                   "ORDER BY case_id IS NULL, drafted_ts, action_id LIMIT ?", [room * 3], con=con)
    opened = 0
    for r in rows:
        if opened >= room:
            break
        a = m.get(r["action_id"])
        if m.blocked(a, now):
            continue
        a["veto_until"] = now + dt.timedelta(seconds=policy.VETO_SECONDS["auto"] + opened * policy.AUTO_STAGGER)
        m.note(a, now, {"veto_until": a["veto_until"].isoformat(), "veto_seconds": policy.VETO_SECONDS["auto"]
                        + opened * policy.AUTO_STAGGER,
                        "message": f"Auto mode: the agent sends this at {a['veto_until']:%H:%M:%S} unless someone "
                                   f"stops it"}, "agent")
        opened += 1
        done["windows"] += 1


def _safe_rejections(con, limit: int | None = None) -> list[str]:
    """Rejected actions without a retry window whose rejection proposes a safe fix, found in SQL so a pass doesn't
    load every rejection it can't retry."""
    rows = db.rows("SELECT DISTINCT a.action_id FROM action a JOIN action_event e USING (action_id) WHERE a.state = "
                   "'rejected' AND a.veto_until IS NULL AND e.state = 'rejected' AND "
                   "json_extract_string(e.detail, '$.proposed_fix.safe') = 'true' ORDER BY a.action_id"
                   + (" LIMIT ?" if limit else ""), [limit] if limit else [], con=con)
    return [r["action_id"] for r in rows]


def _auto_retry(con, m: Machine, now: dt.datetime, done: dict, limit: int = TICK_ROWS) -> None:
    ids = _safe_rejections(con, limit)
    m.preload(ids)
    for aid in ids:
        a = m.get(aid)
        history = m.events_for(a)
        last = lifecycle.last_rejection(history)
        fix = ((last or {}).get("detail") or {}).get("proposed_fix") or {}
        if not fix.get("safe") or int(a.get("attempts") or 0) >= 3 or any(
                (e.get("detail") or {}).get("auto_retry") for e in history if e["seq"] > (last or {}).get("seq", 0)):
            continue
        a["veto_until"] = policy.veto_until(a.get("tier") or "approve", now)
        m.note(a, now, {"auto_retry": True, "veto_until": a["veto_until"].isoformat(),
                        "message": f"Auto mode: retries with the fix at {a['veto_until']:%H:%M:%S}"}, "agent")


def _release_holds(con, m: Machine, now: dt.datetime, done: dict, ids: list[str]) -> None:
    for aid in ids:
        a = m.get(aid)
        if not a or a["kind"] != "claim_hold" or a["state"] != "acknowledged":
            continue
        p = a.get("payload") or {}
        if p.get("operation") == "release":
            continue
        waits = p.get("release_when") or []
        settled, open_ = [], []
        for w in waits:
            d = m.get(w.get("action_id"))
            (settled if (not d or d["state"] in states.SETTLED) else open_).append(w.get("action_id"))
        late = p.get("release_after_days") and a.get("submitted_ts") and \
            clock.ts(a["submitted_ts"]) + dt.timedelta(days=int(p["release_after_days"])) <= now
        if waits and not open_ or late:
            why = (f"Released after {and_join(settled)} finished" if not late else
                   f"Released after {p['release_after_days']} days")
            m.step_due({"due_key": f"{a['action_id']}:release:{now.isoformat()}", "action_id": a["action_id"],
                        "attempt": a.get("attempts"), "step": "release",
                        "detail": {"message": f"{why}; claim {p.get('claim_id')} goes out in the next batch",
                                   "released_by": settled}}, now)
            done["released"] += 1


def _send_unblocked(con, m: Machine, now: dt.datetime, done: dict, ids: list[str]) -> None:
    for aid in ids:
        a = m.get(aid)
        if not a or a["state"] != "approved" or a.get("veto_until"):
            continue
        why = m.blocked(a, now)
        if why:
            m.too_late(a, now, why)
            continue
        m.submit(a, now, agent=True, detail={"message": "No longer waiting; sent"})
        done["submitted"] += 1


def and_join(items: list[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return "the review"
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


# --- follow-ups from a query's answer ----------------------------------------------------------------------------------
def followup_draft(con, a: dict, e: dict, now: dt.datetime) -> dict | None:
    """A coding change for what the provider's answer documents (it adds a diagnosis, so a person approves it)."""
    ctx = context.load(a.get("csn") or "", con)
    if not ctx:
        return None
    return followup_from_answer(ctx, a, e, now, con=con)


def followup_from_answer(ctx, a: dict, e: dict, now: dt.datetime, con=None) -> dict | None:
    """The answer's codes merged into the account's corrected coding: the diagnosis list after the coding change that
    still stands on the account (e["base"], applied first), never the list as billed, so the corrections already
    approved stay. The merged list is checked and regrouped once."""
    codes = e.get("codes") or {}
    adds = [x for x in codes.get("add") or [] if x.get("code")]
    reps = [x for x in codes.get("replace") or [] if x.get("from") and x.get("to")]
    qid = e.get("query_id")
    who = ctx.doctor((a.get("payload") or {}).get("prov_id"))
    facility = bool(ctx.hsp_account_id and ctx.is_inpatient)
    base = e.get("base") if facility else None
    bp = (base or {}).get("payload") or {}
    checks: list[dict] = []
    group = None
    if facility:
        corrected = bp.get("dx_after") or ctx.dx
        before = [{"code": d["code"], "poa": d.get("poa")} for d in corrected]
        after = [dict(x) for x in before]
        present = {x["code"] for x in after}
        reps = [r for r in reps if r["from"] in present]
        for r in reps:
            for x in after:
                if x["code"] == r["from"]:
                    x["code"] = r["to"]
        at = min(2, len(after))
        for k, x in enumerate(x for x in adds if x["code"] not in present):
            after.insert(at + k, {"code": x["code"], "poa": x.get("poa")})
        record, target = "facility_claim", "epic:coding"
        payload = {"hsp_account_id": ctx.hsp_account_id, "csn": ctx.csn, "dx_before": before, "dx_after": after}
        if base:
            payload["base_action"] = base["action_id"]
        group = drafters.regroup(ctx, after, con)
        prior = {"drg": bp.get("drg_after"), "price": bp.get("price_after")} if bp.get("drg_after") else \
            drafters.regroup(ctx, before, con)
        checks.append(drafters._code_checks([d["code"] for d in after], ctx.service_date))
        if group and group.get("drg"):
            payload.update({"drg_before": (prior or {}).get("drg"), "drg_after": group["drg"],
                            "price_before": (prior or {}).get("price"), "price_after": group.get("price"),
                            "repriced_by": group["grouper"]})
            moved = (prior or {}).get("drg") and prior["drg"] != group["drg"]
            checks.append({"label": f"Regrouped once with the answer and every correction before it: DRG "
                                    f"{prior['drg']} to {group['drg']}" if moved else
                           f"Regrouped once with the answer and every correction before it: DRG {group['drg']}",
                           "result": "passed", "rule_id": "MS-DRG", "version": group["grouper"]})
    else:
        charges = [c for c in ctx.charges.values() if (c.get("status") or "") not in ("paid", "denied")]
        if not charges:
            return None
        ch = sorted(charges, key=lambda c: str(c.get("code")))[0]
        dx = list(ch.get("dx") or [])
        reps = [r for r in reps if r["from"] in dx]
        new = [next((r["to"] for r in reps if r["from"] == d), d) for d in dx]
        new += [x["code"] for x in adds if x["code"] not in new]
        record, target = "pro_claim", "epic:coding"
        payload = {"charge_ids": [c["charge_id"] for c in charges], "csn": ctx.csn,
                   "dx_before": [{"code": d} for d in dx], "dx_after": [{"code": d} for d in new],
                   "workqueue": "Professional coding review"}
        checks.append(drafters._code_checks(new, ctx.service_date))
    payload.update({"add": [{k: v for k, v in x.items()} for x in adds], "remove": [],
                    "replace": [{"from": r["from"], "to": r["to"]} for r in reps], "poa_changes": [],
                    "resequence": None, "from_query": qid, "from_action": a["action_id"], "answer": e.get("answer"),
                    "workqueue": payload.get("workqueue") or "Final coding review",
                    "interface": "Epic Coding Bidirectional interface (simulated)"})
    parts = []
    if reps:
        pairs = [f"{drafters.dot(r['from'])} to {drafters.dot(r['to'])}" for r in reps]
        parts.append(f"change {and_join(pairs)}")
    if adds:
        poa = drafters._poa_words(adds)
        parts.append(f"add {and_join([drafters.dot(x['code']) for x in adds])}{poa}")
    if group and group.get("drg") and payload.get("drg_before") and payload["drg_before"] != group["drg"]:
        parts.append(f"the account regroups to DRG {group['drg']}")
    summary = f"Code {who}'s answer to {qid}: {', and '.join(parts)}."
    if base:
        summary += f" Applied after {base['action_id']}, whose corrections it keeps."
    where = plain.note_name(e.get("documented_in") or "the signed note")
    dollars = None
    if payload.get("price_after") is not None and payload.get("price_before") is not None:
        dollars = round(float(payload["price_after"]) - float(payload["price_before"]), 2)
    if facility and not group:
        checks.append({"label": "Repricing with every change waits for the engines", "result": "not run"})
    draft = {"action_id": f"{a['action_id']}-f1", "kind": "coding_change", "finding_ids": list(a.get("finding_ids")
                                                                                              or []),
             "target_system": target, "state": "drafted", "payload": payload, "summary": summary,
             "receipt": {"inputs": [{"label": f"{who}'s answer to {qid}, signed in {where}", "quote": e.get("answer"),
                                     "ref": f"cdi_query:{qid}"}],
                         "checks": [{"label": f"The diagnosis rests on the provider's answer, authenticated in {where}",
                                     "result": "passed", "rule_id": "GL-PROVIDER-DOCUMENTATION"}, *checks],
                         "rule_versions": (a.get("receipt") or {}).get("rule_versions") or [],
                         "decided": "The provider answered the query and signed it into the record; the coder codes "
                                    "it on top of the corrections already made."},
             "csn": a.get("csn"), "hsp_account_id": a.get("hsp_account_id"), "hospital_id": a.get("hospital_id"),
             "payer_id": a.get("payer_id"), "module": a.get("module"), "case_id": a.get("case_id"), "record": record,
             "origin": "answer", "attempts": 0, "dollars": dollars}
    if base and base.get("state") not in states.SETTLED:
        draft["depends_on"] = [base["action_id"]]
    t = policy.tier_for(draft, [])
    draft.update({"tier": t["tier"], "tier_reason": t["reason"], "policy_group": t["group"]})
    draft["receipt"]["approver_role"] = t["role"]
    return draft


# --- reading -----------------------------------------------------------------------------------------------------------
def _veto_left(a: dict, now: dt.datetime) -> int | None:
    v = clock.ts(a.get("veto_until"))
    return max(int((v - now).total_seconds()), 0) if v else None


def _role_words(role: str) -> str:
    """'Coding quality reviewer' -> 'coding quality reviewer'; 'CDI specialist' keeps its acronym."""
    return role if role[:2].isupper() else role[:1].lower() + role[1:]


def waiting_on(a: dict, mode: str, now: dt.datetime, others: dict[str, dict] | None = None) -> tuple[str | None, str]:
    st, tier = a["state"], a.get("tier")
    role = _role_words((a.get("receipt") or {}).get("approver_role") or policy.ROLES.get(a.get("kind") or "",
                                                                                          "reviewer"))
    p = a.get("payload") or {}
    deps = [d for d in a.get("depends_on") or [] if (others or {}).get(d, {}).get("state") not in states.SETTLED]
    if st == "drafted":
        if deps:
            return "dependency", lifecycle.wait_text(deps[0], (others or {}).get(deps[0]))
        if a.get("veto_until"):
            return "veto", f"Sent at {clock.ts(a['veto_until']):%H:%M:%S} unless someone stops it"
        if tier == "auto":
            return ("veto", "The agent opens its veto window shortly") if mode == "auto" else \
                ("approval", "Waits for a person in Approval mode")
        if tier == "escalate":
            return "escalation", f"With the {role}"
        if p.get("kept_ready"):
            return "approval", "Kept ready; sent only after an adverse determination"
        return "approval", f"Waits for a {role}"
    if st == "approved":
        if a.get("veto_until"):
            return "veto", f"Sent at {clock.ts(a['veto_until']):%H:%M:%S} unless someone withdraws it"
        if p.get("kept_ready"):
            return "condition", "Kept ready; sent only after an adverse determination"
        if deps:
            return "dependency", lifecycle.wait_text(deps[0], (others or {}).get(deps[0]))
        if p.get("waits_for_payer_number") and not p.get("ref_f8"):
            return "payer", p["waits_for_payer_number"]
        if a.get("kind") == "claim_hold" and p.get("hold_reason") == "status review":
            return "review", "Held for the physician advisor's status review"
        return "sending", "Being sent"
    if st in ("submitted", "retrying"):
        return "target", f"Waiting for {a.get('target_system')} to answer"
    if st == "acknowledged":
        if a.get("kind") == "claim_hold" and p.get("hold_reason") == "status review":
            return "review", "Held for the physician advisor's status review"
        if a.get("kind") == "claim_hold":
            return "release", "Held until the coding work it waits for is done"
        if a.get("kind") == "cdi_query":
            if ((a.get("receipt") or {}).get("response") or {}).get("status") == "answered":
                return "signature", "Answered; coded once the provider signs it into the record"
            return "answer", "Waiting for the provider's answer"
        return "target", "Acknowledged; waiting for the final answer"
    if st == "rejected":
        return "retry", a.get("retry_with") or "Rejected; retry after the fix"
    return None, ""


def verbs_now(a: dict, mode: str, key: str | None) -> list[str]:
    """The verbs a person can use on the action now (POST /api/actions/{id}/{verb}; `send` is `submit`)."""
    st = a["state"]
    if st == "drafted":
        return ["approve", "withdraw", *(["submit"] if a.get("tier") == "auto" and mode == "auto" else [])]
    if st == "approved":
        return [*([] if key in ("dependency", "condition", "payer") else ["submit"]), "withdraw"]
    if st == "rejected":
        return ["retry"]
    if st in ("acknowledged", "done") and not a.get("reversed_by"):
        return ["reverse"]
    return []


def due_of(a: dict, now: dt.datetime | None = None) -> dict | None:
    """The date the action has to beat, when it has one (the birth certificate's, the QRDA I file's, an appeal's), and
    the days left from today, counted as the findings count them: due date minus today's date."""
    p = a.get("payload") or {}
    when = p.get("due_date") or p.get("deadline")
    if not when:
        return None
    label = {"birth_certificate_correction": "Birth certificate due", "quality_fix": "QRDA I file due",
             "appeal": "Appeal due"}.get(a.get("kind") or "", "Due")
    day = dt.date.fromisoformat(str(when)[:10])
    return {"date": day.isoformat(), "label": label, "days_left": (day - (now or clock.now()).date()).days}


def public(a: dict, events: list[dict], mode: str | None = None, now: dt.datetime | None = None,
           hospitals: dict[str, dict] | None = None, others: dict[str, dict] | None = None,
           ecache: dict | None = None) -> dict:
    """An action in the shape the views read (SPEC 5.2 actions items, with additions), with its Epic view."""
    now = now or clock.now()
    mode = mode or policy.DEFAULT_MODE
    rec = plain.label_refs(dict(a.get("receipt") or {}))
    last = (rec.get("response") or {}).get("ts")
    rec["times"] = {"drafted": a.get("drafted_ts"), "approved": a.get("approved_ts"),
                    "submitted": a.get("submitted_ts"), "last_response": last, "updated": a.get("updated_ts")}
    lines = [plain.event_line(a, e) for e in events]
    if rec.get("response"):
        # The target system's latest answer, as its event line reads.
        k = next((i for i in range(len(events) - 1, -1, -1) if events[i]["state"] in (
            "submitted", "acknowledged", "rejected", "done") and (events[i].get("detail") or {}).get(
            "message_type") == rec["response"].get("message_type")), None)
        said, edi = lines[k] if k is not None else plain.event_line(a, {"state": a["state"],
                                                                         "detail": rec["response"]})
        rec["response"] = {**rec["response"], "plain": said, "edi": edi}
    why = plain.recovery(a)
    if why:
        rec["recovery"] = why
    key, text = waiting_on(a, mode, now, others)
    h = (hospitals or {}).get(a.get("hospital_id") or "") or {}
    out = {
        "action_id": a["action_id"], "kind": a["kind"], "tier": a.get("tier"), "state": a["state"],
        "target_system": a.get("target_system"), "target_label": plain.target_label(a.get("target_system")),
        "title": titles.title(a, h.get("short")), "approver_role": policy.approver_for(a),
        "summary": a.get("summary"), "payload": plain.label_refs(a.get("payload") or {}),
        "receipt": rec, "events": [{"ts": e["ts"], "state": e["state"], "message": line[0], "edi": line[1],
                                    "detail": e.get("detail") or {}, "actor": e.get("actor")}
                                   for e, line in zip(events, lines, strict=True)],
        "finding_ids": a.get("finding_ids") or [], "csn": a.get("csn"), "case_id": a.get("case_id"),
        "hospital_id": a.get("hospital_id"), "hospital": h.get("short") or a.get("hospital_id"),
        "payer_id": a.get("payer_id"), "module": a.get("module"), "record": a.get("record"),
        "hsp_account_id": a.get("hsp_account_id"), "drafted_ts": a.get("drafted_ts"),
        "approved_by": a.get("approved_by"), "approved_ts": a.get("approved_ts"),
        "submitted_ts": a.get("submitted_ts"), "updated_ts": a.get("updated_ts"),
        "model": a.get("model") or rec.get("model"), "tokens": a.get("tokens") or rec.get("tokens"),
        "veto_until": a.get("veto_until"), "veto_seconds": policy.veto_seconds(a.get("tier") or "approve"),
        "veto_seconds_left": _veto_left(a, now), "waiting_on": key, "next_step": text,
        "attempts": a.get("attempts") or 0, "retry_with": _retry_with(a, events),
        "retry_edi": _retry_edi(a, events),
        "reverses": a.get("reverses"), "reversed_by": a.get("reversed_by"), "depends_on": a.get("depends_on") or [],
        "dollars": a.get("dollars"), "policy_group": a.get("policy_group"), "tier_reason": a.get("tier_reason"),
        "priority": a.get("priority"), "origin": a.get("origin"), "expected_sequence": a.get("expected_sequence"),
        "tags": ["Simulated"],
    }
    out.update(epic.fields(a, ecache or {}, text))
    review = policy.second_review(a, events)
    out["second_review"] = review
    if review and a["state"] == "drafted" and review["first_approval"]:
        out["status_label"] = "Needs second review"
        out["waiting_on"] = "second_review"
        on = review["first_approval"].get("claim_id") if review["first_approval"].get("via") == "claim builder" else None
        out["next_step"] = (f"Waits for a {policy.SECOND_REVIEW_ROLE.lower()}'s approval" +
                            (f" of draft claim {on} in Patient 360's claim builder" if on else "") +
                            f": {review['reason']} {review['first_approval']['by']} approved it first.")
    out["verbs"] = verbs_now(a, mode, key)
    out["due"] = due_of(a, now)
    if out["due"] and "days_left" in out["payload"]:
        out["payload"] = {**out["payload"], "days_left": out["due"]["days_left"]}
    out["payload"] = {**out["payload"], "simulated": True}
    out["simulated"] = True
    out["query_text"] = epic.query_text(a)
    if a.get("lifecycle"):
        out["lifecycle"] = a["lifecycle"]
    return out


def _retry_fix(a: dict, events: list[dict]) -> dict:
    if a["state"] != "rejected":
        return {}
    last = lifecycle.last_rejection(events)
    return ((last or {}).get("detail") or {}).get("proposed_fix") or {}


def _retry_with(a: dict, events: list[dict]) -> str | None:
    """The fix a retry sends, in plain words (the EDI field it fills is in retry_edi)."""
    if a["state"] != "rejected":
        return None
    fix = _retry_fix(a, events)
    payer = plain.payer_name(a)
    if fix.get("field") == "resend":
        return "Send it again now that the account is free"
    if fix.get("field") == "REF*F8" and fix.get("value"):
        if "adjustment" in str(fix.get("source") or ""):
            return f"Send it again with {payer}'s current claim number {fix['value']}"
        return f"Send it again with {payer}'s original claim number {fix['value']} from its payment notice"
    scripted = next((s for s in a.get("lifecycle") or [] if s.get("state") == "retrying"), None)
    if scripted:
        return (scripted.get("detail") or {}).get("fix")
    return None


def _retry_edi(a: dict, events: list[dict]) -> str | None:
    fix = _retry_fix(a, events)
    if fix.get("field") == "REF*F8" and fix.get("value"):
        return f"REF*F8 {fix['value']} \u00b7 835 CLP07"
    return None


FILTERS = {"state": "a.state", "tier": "a.tier", "kind": "a.kind", "hospital": "a.hospital_id", "module": "a.module",
           "csn": "a.csn", "payer": "a.payer_id", "case": "a.case_id", "target": "a.target_system",
           "record": "a.record", "origin": "a.origin"}
ORDERS = {"updated": "a.updated_ts DESC, a.action_id", "drafted": "a.drafted_ts DESC, a.action_id",
          "attention": "CASE a.state WHEN 'rejected' THEN 0 WHEN 'drafted' THEN 1 WHEN 'approved' THEN 2 WHEN "
                       "'submitted' THEN 3 WHEN 'retrying' THEN 3 WHEN 'acknowledged' THEN 4 ELSE 5 END, "
                       "a.case_id IS NULL, a.updated_ts DESC, a.action_id",
          "dollars": "abs(coalesce(a.dollars, 0)) DESC, a.action_id",
          "priority": "a.case_id IS NULL, coalesce(a.priority, 0) DESC, a.updated_ts DESC, a.action_id"}
# The board: what the agent's strips show without a filter, a share of the page per group. Decisions first (the
# reference cases, then by the agent's ranking, a rejection a little ahead), then what is in flight and what landed,
# newest first.
BOARD_SHARE = (0.5, 0.2, 0.3)
BOARD_SQL = """
WITH g AS (
    SELECT a.*, CASE WHEN a.state IN ('drafted', 'rejected') THEN 0
                     WHEN a.state IN ('approved', 'submitted', 'retrying') THEN 1 ELSE 2 END AS board_group
    FROM action a {where}
), r AS (
    SELECT g.*, row_number() OVER (PARTITION BY board_group ORDER BY g.case_id IS NULL, g.case_id,
               CASE WHEN board_group = 0 THEN -(coalesce(g.priority, 0) + CASE WHEN g.state = 'rejected' THEN 1 ELSE 0
                                                                           END) END,
               g.updated_ts DESC, g.action_id) AS board_rank
    FROM g
)
SELECT * FROM r
-- One total order that keeps each group's share of any page (rank over share), so offset pages through the board.
ORDER BY board_rank / CASE board_group WHEN 0 THEN ? WHEN 1 THEN ? ELSE ? END, board_group, board_rank
LIMIT ? OFFSET ?
"""


def list_actions(filters: dict[str, list[str] | str | None] | None = None, date_from: Any = None, date_to: Any = None,
                 q: str | None = None, finding: str | None = None, limit: int = 200, offset: int = 0,
                 order: str = "attention", with_events: bool = True, con=None) -> dict:
    where, params = [], []
    for k, col in FILTERS.items():
        v = (filters or {}).get(k)
        if v:
            vals = v if isinstance(v, list) else [x.strip() for x in str(v).split(",") if x.strip()]
            where.append(f"{col} IN (SELECT unnest(?))")
            params.append(vals)
    if date_from:  # last activity on or after
        where.append("a.updated_ts >= ?")
        params.append(clock.ts(date_from))
    if date_to:  # last activity up to the end of that day
        where.append("a.updated_ts < ?")
        params.append(clock.ts(date_to) + dt.timedelta(days=1) if len(str(date_to)) == 10 else clock.ts(date_to))
    if finding:
        where.append("list_contains(CAST(json_extract_string(a.finding_ids, '$[*]') AS VARCHAR[]), ?)")
        params.append(finding)
    if q:
        where.append("(a.summary ILIKE ? OR a.action_id ILIKE ? OR a.csn ILIKE ?)")
        params += [f"%{q}%"] * 3
    scope = (filters or {}).get("scope")
    if scope and "demo" in (scope if isinstance(scope, list) else [scope]):
        where.append(epic.demo_where())
        params.append(list(epic.demo_patients()))
    patients = (filters or {}).get("patient")
    if patients:
        patients = patients if isinstance(patients, list) else [x.strip() for x in str(patients).split(",")]
        where.append(epic.patient_where())
        params += [patients, epic.demo_csns(patients)]
    sql_where = ("WHERE " + " AND ".join(where)) if where else ""
    with db.use(con) as c:
        mode = store.mode(c)
        total = int(db.scalar(f"SELECT count(*) FROM action a {sql_where}", params, con=c) or 0)
        summary = {
            "by_state": {r["k"]: r["n"] for r in db.rows(f"SELECT a.state AS k, count(*) AS n FROM action a "
                                                         f"{sql_where} GROUP BY 1", params, con=c)},
            "by_tier": {r["k"]: r["n"] for r in db.rows(f"SELECT a.tier AS k, count(*) AS n FROM action a "
                                                        f"{sql_where} GROUP BY 1", params, con=c)},
            "by_kind": {r["k"]: r["n"] for r in db.rows(f"SELECT a.kind AS k, count(*) AS n FROM action a "
                                                        f"{sql_where} GROUP BY 1", params, con=c)},
        }
        if order == "board":
            rows = [store._parse(r) for r in db.rows(BOARD_SQL.format(where=sql_where),
                                                     [*params, *BOARD_SHARE, int(limit), int(offset)], con=c)]
            # A page reads group by group: the decisions waiting, then what is in flight, then what is done.
            rows.sort(key=lambda r: (r["board_group"], r["board_rank"]))
            for r in rows:
                r.pop("board_group", None)
                r.pop("board_rank", None)
        else:
            rows = [store._parse(r) for r in db.rows(
                f"SELECT a.* FROM action a {sql_where} ORDER BY {ORDERS.get(order, ORDERS['attention'])} LIMIT ? OFFSET ?",
                [*params, int(limit), int(offset)], con=c)]
        evs = store.events(c, [r["action_id"] for r in rows]) if with_events else {}
        hospitals = {h["hospital_id"]: h for h in db.rows("SELECT hospital_id, short, name FROM hospital", con=c)} \
            if "hospital" in db.tables(c) else {}
        dep_ids = sorted({d for r in rows for d in r.get("depends_on") or []})
        others = {r["action_id"]: store._parse(r) for r in db.rows(
            "SELECT action_id, state, kind, json_object('query_id', json_extract_string(payload, '$.query_id')) "
            "AS payload FROM action WHERE action_id IN (SELECT unnest(?))", [dep_ids or [""]], con=c)}
        blocked = int(db.scalar("SELECT count(*) FROM action_blocked", con=c) or 0)
        titles.load_hospitals(hospitals)
        titles.load_labels(c, titles.codes_for(rows))
        plain.load(c, rows)
        ecache = epic.load(c, rows)
    now = clock.now()
    items = [public(r, evs.get(r["action_id"], []), mode, now, hospitals, others, ecache) for r in rows]
    return db.jsonable({"items": items, "count": len(items), "total": total, "offset": offset, "limit": limit,
                        "mode": mode, "now": now, "summary": summary, "blocked": blocked})


def get_action(action_id: str, con=None) -> dict | None:
    with db.use(con) as c:
        a = store.get(c, action_id)
        if not a:
            return None
        mode = store.mode(c)
        hospitals = {h["hospital_id"]: h for h in db.rows("SELECT hospital_id, short, name FROM hospital", con=c)} \
            if "hospital" in db.tables(c) else {}
        others = {r["action_id"]: store._parse(r) for r in db.rows("SELECT action_id, state, kind, summary, json_object("
                                                                 "'query_id', json_extract_string(payload, "
                                                                 "'$.query_id')) AS payload FROM action WHERE "
                                                                 "action_id IN (SELECT unnest(?))",
                                                     [[*(a.get("depends_on") or []), a.get("reverses") or "",
                                                       a.get("reversed_by") or ""]], con=c)}
        calls = db.rows("SELECT idempotency_key, attempt, ts, request, response, replays FROM connector_call WHERE "
                        "action_id = ? ORDER BY ts", [action_id], con=c)
        due = db.rows("SELECT step, due_ts, done_ts, outcome FROM action_due WHERE action_id = ? ORDER BY due_ts",
                      [action_id], con=c)
        titles.load_hospitals(hospitals)
        titles.load_labels(c, titles.codes_for([a]))
        plain.load(c, [a])
        ecache = epic.load(c, [a])
        findings = []
        if "finding" in db.tables(c) and a.get("finding_ids"):
            findings = db.rows("SELECT finding_id, type, record, module, summary, status, code_from, code_to, "
                               "direction, dollars_delta FROM finding WHERE finding_id IN (SELECT unnest(?))",
                               [a["finding_ids"]], con=c)
    out = public(a, a.get("_events") or [], mode, None, hospitals, others, ecache)
    out["calls"] = [{**cl, "response": {"outcomes": [{k: o.get(k) for k in ("state", "response")} for o in
                                                     ((cl.get("response") or {}).get("outcomes") or [])]}}
                    for cl in calls]
    out["scheduled"] = due
    out["findings"] = findings
    out["links"] = {k: others.get(v) for k, v in (("reverses", a.get("reverses")), ("reversed_by", a.get("reversed_by")))
                    if v}
    out["dependencies"] = [others.get(d) or {"action_id": d} for d in a.get("depends_on") or []]
    return db.jsonable(out)


def for_encounter(csn: str, con=None) -> list[dict]:
    """The `actions` list of GET /api/encounter/{csn} (SPEC 5.2), events included."""
    with db.use(con) as c:
        if "action" not in db.tables(c):
            return []
        res = list_actions({"csn": [csn]}, limit=500, order="drafted", con=c)
    return sorted(res["items"], key=lambda a: a["action_id"])


def action_ids_by_finding(csn: str, con=None) -> dict[str, list[str]]:
    """finding_id -> action ids, for the 5.2 findings' `action_ids`."""
    out: dict[str, list[str]] = {}
    with db.use(con) as c:
        if "action" not in db.tables(c):
            return out
        for r in db.rows("SELECT action_id, finding_ids FROM action WHERE csn = ? ORDER BY action_id", [csn], con=c):
            for fid in store._parse(r).get("finding_ids") or []:
                out.setdefault(fid, []).append(r["action_id"])
    return out


def blocked_drafts(con=None, limit: int = 200) -> list[dict]:
    with db.use(con) as c:
        if "action_blocked" not in db.tables(c):
            return []
        rows = db.rows("SELECT * FROM action_blocked ORDER BY ts DESC, block_id LIMIT ?", [limit], con=c)
    return db.jsonable(rows)
