"""Draft actions for the open findings and leave the demo's starting states (owner E2).

    .venv/bin/python apps/coding/build/build_actions.py              the five reference cases, then the population
    .venv/bin/python apps/coding/build/build_actions.py --cases      the five reference cases only, back to their starting
                                                                     states (the population's actions stay)
    .venv/bin/python apps/coding/build/build_actions.py --target 600 about 600 population encounters (default 2800)
    .venv/bin/python apps/coding/build/build_actions.py --llm        query questions and appeal letters through the GitHub
                                                                     Copilot SDK (cached in data/llm-cache/actions)
    .venv/bin/python apps/coding/build/build_actions.py --json       print the summary as JSON
    .venv/bin/python apps/coding/build/build_actions.py --refresh-text
                                                                     rewrite the finding text the actions copied
                                                                     (receipt inputs, rule entries, quoted summaries)
                                                                     from the finding rows as they are now, and name
                                                                     each payer as its claims do, without redrafting
                                                                     (--dry-run counts and writes nothing)
    .venv/bin/python apps/coding/build/build_actions.py --export     write data/export/p360/p360_coding_action.parquet,
                                                                     the demo patients' actions for Patient 360 (every
                                                                     build writes it too)

What it leaves:
- The five reference cases drafted from the engines' findings when each case's simulation.json says the agent ran
  (the morning of 14 December 2026): every action drafted, numbered <case>-a01 on in drafting order, which the tests
  check against the case's expected.json. What the simulated systems answer when they are approved (c3's claim
  rejected once for the missing original claim reference, then accepted) comes from simulation.json, never from
  expected.json or the truth files.
- The population's actions: what the agent prepared over the last four days up to the population's clock (14 December
  2026, 16:00, the same "now" as P0's numbers). It doesn't draft all of the open findings. It drafts the ones a
  department would take first: those found in the last four days, then older ones whose deadline is near. Within that,
  it ranks by dollars at stake either way (underpaid or overpaid; what a query could change counts at half, since it
  depends on the provider's answer), the nearest deadline (the claim's bill hold, the
  appeal target, the birth certificate's 10 days, the QRDA I due date, a payer's change of rules) and compliance and
  quality risk. Each module gets its share of the slice (the CDI team's queries a share of their own) and each
  hospital its share of the module. An encounter the
  checks leave with nothing to send (a query after the bill, a denial that stands) gives its place to the next one.
- Reviewers decided during working hours (Monday to Friday, 07:30 to 17:30), sooner for higher-ranked actions and
  later for escalations. A few drafts were withdrawn. What was approved ran through the simulated systems on a
  real-time clock: coding changes filed, queries answered, holds released and corrections posted (some done today),
  claims accepted and waiting for their 835, appeals waiting for a decision. A few claims came back rejected; people
  have retried some of them with the safe fix, and the rest wait for someone to press Retry. The rest of the drafts
  wait for approval.
- The answers the simulated systems still owe stay scheduled; when the build runs after the population's clock they
  are moved forward by the same amount, so the board starts as it stood at 16:00 and moves on from the server's start.
- Mode Approval and pace demo (a rebuild resets them; the UI changes them through /api/mode).
Running it again replaces every action, event, scheduled answer and connector call, and puts the findings it had moved
back to open first; --cases does that for the five reference cases only, for another rehearsal of the demo. Either way
the claims drafted in the claim builder (/api/claims) and their links to findings are cleared. When the
finding table has nothing for a reference case yet (the engines haven't run), the case gets no actions and the summary
says so: nothing is drafted from a case's expected.json, which only the tests read.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import heapq
import itertools
import json
import math
import os
import sys
import time
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, refdata  # noqa: E402
from ccc.actions import clock, context, drafters, engine, lifecycle, policy, simulation, states, store  # noqa: E402
from ccc.actions import claims, export, refresh  # noqa: E402
from ccc.actions import findings as F  # noqa: E402
from ccc.actions.connectors import QRDA_DEADLINE, Env  # noqa: E402
from ccc.actions.lifecycle import Blocked, Machine  # noqa: E402

DAYS = 4                 # how far back the agent's drafting reaches
TARGET = 2800            # population encounters in the slice
# The department's work mix: each module's share of the slice (a module with fewer candidates gives the rest away).
SHARE = {"inpatient": 0.14, "quality": 0.12, "emergency": 0.14, "profee": 0.12, "births": 0.10, "denials": 0.09,
         "status": 0.07, "hcc": 0.08, "outpatient": 0.06, "crossrecord": 0.08,
         # The CDI team's own worklist: encounters whose open work is a documentation query (their dollars depend on
         # the provider's answer, so they would rarely outrank coding work that is certain).
         "cdi": 0.07}
WORK = (dt.time(7, 30), dt.time(17, 30))   # reviewers' hours, Monday to Friday
BILL_HOLD_DAYS = 4       # house rule: an inpatient or outpatient claim drops 4 days after discharge
APPEAL_DAYS = 30         # house target: an appeal goes out within 30 days of the denial
WITHDRAW_PER_MILLE = 30  # drafts a reviewer withdrew instead of approving
RETRIED_PERCENT = 65     # rejected claims someone has already retried with the safe fix
REPEAT_DECAY = 0.25      # how much each repeat of a finding pattern within a module lowers its rank
WITHDRAW_REASONS = ["A coder corrected it in Epic before the agent's change arrived",
                    "The reviewer kept the billed code after reading the note again",
                    "Duplicate of a correction already on the account",
                    "The provider addended the note; the finding no longer applies"]


def _h(*parts) -> int:
    return int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def _u(*parts) -> float:
    return _h(*parts) / 0xFFFFFFFF


def default_as_of(now: dt.datetime) -> dt.datetime:
    """The population's clock (P0's fixed "now", 14 December 2026 16:00) unless CCC_NOW fixes another or the real
    clock hasn't reached it."""
    if os.environ.get("CCC_NOW"):
        return now
    try:
        from ccc.synth.population_volumes import NOW as population_now
    except Exception:  # noqa: BLE001 - without P0's module the real clock stands
        return now
    return min(now, population_now)


# --- working hours ------------------------------------------------------------------------------------------------------
def next_work(t: dt.datetime) -> dt.datetime:
    """t when it falls in working hours, else the next opening."""
    while True:
        if t.weekday() < 5 and WORK[0] <= t.time() < WORK[1]:
            return t
        if t.weekday() < 5 and t.time() < WORK[0]:
            return dt.datetime.combine(t.date(), WORK[0])
        t = dt.datetime.combine(t.date() + dt.timedelta(days=1), WORK[0])


def add_work(t: dt.datetime, hours: float) -> dt.datetime:
    """t moved on by this many working hours."""
    t = next_work(t)
    left = dt.timedelta(hours=hours)
    while True:
        close = dt.datetime.combine(t.date(), WORK[1])
        if t + left <= close:
            return (t + left).replace(microsecond=0)
        left -= close - t
        t = next_work(close + dt.timedelta(seconds=1))


# --- reset --------------------------------------------------------------------------------------------------------------
def reset(con, cases_only: bool = False) -> dict:
    """Remove the actions a previous run left (only the reference cases' with cases_only), reopen the findings they
    had moved and remove the queries they had logged. The claims drafted in the claim builder go too: they rest on the
    actions and findings being reset."""
    have = set(db.tables(con))
    out = {"findings_reopened": 0, "queries_removed": 0, "actions_removed": 0,
           "claims_removed": claims.reset(con)}
    if "action" not in have:
        return out
    where = "WHERE case_id IS NOT NULL" if cases_only else ""
    old = [store._parse(r) for r in db.rows(f"SELECT action_id, kind, finding_ids, payload, csn FROM action {where}",
                                            con=con)]
    ids = [a["action_id"] for a in old]
    fids = sorted({f for a in old for f in a.get("finding_ids") or []})
    qids = sorted({(a.get("payload") or {}).get("query_id") for a in old if a["kind"] == "cdi_query"} - {None})
    out["findings_reopened"] = F.reset_statuses(con, fids)
    out["actions_removed"] = len(ids)
    if qids and "cdi_query" in have:
        out["queries_removed"] = int(db.scalar("SELECT count(*) FROM cdi_query WHERE query_id IN (SELECT unnest(?))",
                                               [qids], con=con) or 0)
        con.execute("DELETE FROM cdi_query WHERE query_id IN (SELECT unnest(?))", [qids])
    if not cases_only:
        for t in ("action", "action_event", "action_due", "connector_call", "action_blocked"):
            con.execute(f"DELETE FROM {t}")
        return out
    for t in ("action", "action_event", "action_due", "connector_call"):
        con.execute(f"DELETE FROM {t} WHERE action_id IN (SELECT unnest(?))", [ids or [""]])
    con.execute("DELETE FROM action_blocked WHERE csn IN (SELECT csn FROM encounter WHERE case_id IS NOT NULL)")
    return out


def load_reference(con) -> tuple[dict, list[str], list[str]]:
    """The reference encounters' open findings by encounter (rows only: the engines'), their csns, and the cases the
    engines haven't written findings for (they get no actions)."""
    case_of = {str(r["csn"]): r["case_id"] for r in db.rows("SELECT csn, case_id FROM encounter WHERE case_id IS NOT "
                                                            "NULL ORDER BY csn", con=con)}
    open_by = F.load_open(con, list(case_of)) if case_of else {}
    ref = sorted((c for c in case_of if open_by.get(c)), key=lambda c: (case_of[c], c))
    missing = sorted({k for k in case_of.values()} - {case_of[c] for c in ref})
    return open_by, ref, missing


# --- the slice ----------------------------------------------------------------------------------------------------------
CANDIDATES = """
WITH f AS (
    SELECT CAST(f.csn AS VARCHAR) AS csn, f.module, f.type, f.record, f.direction, f.confidence, f.code_from, f.code_to,
           coalesce(f.dollars_delta, 0) AS dd, coalesce(f.dollars_at_risk, 0) AS dr, f.created_ts,
           coalesce(TRY_CAST(json_extract_string(f.detail, '$.if_answered') AS DOUBLE),
                    TRY_CAST(json_extract_string(f.detail, '$.if_answered.delta') AS DOUBLE), 0) AS ia,
           TRY_CAST(json_extract_string(f.detail, '$.due') AS DATE) AS due,
           TRY_CAST(json_extract_string(f.paths, '$.horizon') AS DATE) AS horizon,
           coalesce(nullif(json_extract_string(f.detail, '$.denial'), 'null'), '') <> '' AS denial
    FROM finding f
    WHERE coalesce(f.status, 'open') = 'open' AND f.created_ts <= $as_of
      AND CAST(f.csn AS VARCHAR) NOT IN (SELECT unnest($ref))
), e AS (
    SELECT csn, CASE WHEN bool_and(type IN ('missing_documentation', 'query_open')) THEN 'cdi'
                     ELSE arg_max(module, abs(dd) + abs(dr)) END AS module, count(*) AS n,
           sum(abs(dd)) + sum(abs(dr)) + 0.5 * sum(abs(ia)) AS stake, sum(abs(ia)) AS if_answered,
           sum(CASE WHEN dd > 0 THEN dd ELSE 0 END) AS up,
           sum(CASE WHEN dd < 0 THEN -dd ELSE 0 END) AS down, sum(abs(dr)) AS at_risk,
           max(created_ts) AS newest, min(created_ts) AS oldest,
           max(CASE confidence WHEN 'high' THEN 3 WHEN 'medium' THEN 2 ELSE 1 END) AS conf,
           bool_or(type IN ('coded_unsupported', 'status') OR direction = 'down') AS compliance,
           bool_or(record IN ('psi_hac', 'ecqm', 'risk_model')) AS quality,
           bool_or(record = 'birth_certificate') AS bc, bool_or(record = 'ecqm') AS ecqm,
           bool_or(module = 'denials' OR denial) AS denied,
           min(created_ts) FILTER (WHERE module = 'denials' OR denial) AS denial_seen,
           min(due) AS due, min(horizon) AS horizon, string_agg(DISTINCT type, ',') AS types,
           arg_max(type || ':' || coalesce(code_from, '') || '>' || coalesce(code_to, ''), abs(dd) + abs(dr)) AS pattern
    FROM f GROUP BY csn
), d AS (
    SELECT e.*, enc.hospital_id, enc.status AS enc_status, enc.admit_ts, enc.discharge_ts, enc.setting,
           CASE WHEN enc.status = 'open' THEN $as_of + INTERVAL 1 DAY
                WHEN enc.status = 'discharged' THEN coalesce(enc.discharge_ts, $as_of) + INTERVAL (%(bill)d) DAY
           END AS bill_due,
           CASE WHEN e.denied THEN e.denial_seen + INTERVAL (%(appeal)d) DAY END AS appeal_due,
           CASE WHEN e.bc THEN enc.admit_ts + INTERVAL (%(bc)d) DAY END AS bc_due,
           CASE WHEN e.ecqm THEN TIMESTAMP '%(qrda)s' END AS qrda_due,
           CAST(e.due AS TIMESTAMP) AS detail_due, CAST(e.horizon AS TIMESTAMP) AS horizon_due
    FROM e JOIN encounter enc ON CAST(enc.csn AS VARCHAR) = e.csn
    -- A documentation query goes out only before the bill (house rule): billed accounts aren't the CDI team's work.
    WHERE NOT (e.module = 'cdi' AND enc.status IN ('billed', 'paid', 'denied'))
), s AS (
    SELECT d.*, least(bill_due, appeal_due, bc_due, qrda_due, detail_due, horizon_due) AS deadline FROM d
), r AS (
    SELECT s.*, date_diff('minute', $as_of, s.deadline) / 1440.0 AS days_left, s.newest >= $since AS recent FROM s
), sc AS (
    SELECT r.*, (CASE r.conf WHEN 3 THEN 1.0 WHEN 2 THEN 0.85 ELSE 0.6 END) * (
                   log10(1 + r.stake)
                 + 1.2 * CASE WHEN r.deadline IS NULL THEN 0 WHEN r.days_left < -14 THEN 1
                              WHEN r.days_left <= 0 THEN 3 WHEN r.days_left <= 2 THEN 2.5
                              WHEN r.days_left <= 5 THEN 2 WHEN r.days_left <= 10 THEN 1.5 WHEN r.days_left <= 30 THEN 1
                              WHEN r.days_left <= 90 THEN 0.5 ELSE 0 END
                 + CASE WHEN r.compliance THEN 1 ELSE 0 END + CASE WHEN r.quality THEN 0.5 ELSE 0 END)
               + CASE WHEN r.recent THEN 2 ELSE 0 END AS score
    FROM r
)
SELECT *, row_number() OVER (PARTITION BY module, hospital_id ORDER BY score DESC, csn) AS rk,
       count(*) OVER (PARTITION BY module, hospital_id) AS cell_n
FROM sc
QUALIFY rk <= $cap
ORDER BY module, hospital_id, rk
""" % {"bill": BILL_HOLD_DAYS, "appeal": APPEAL_DAYS - 1, "bc": drafters.BIRTH_CERT_DAYS,
       "qrda": QRDA_DEADLINE.isoformat()}


def candidates(con, as_of: dt.datetime, ref: list[str], since: dt.datetime, cap: int = 400) -> list[dict]:
    """Every encounter with open findings outside the reference cases, scored, with its rank in its module and
    hospital (the top `cap` of each)."""
    if "finding" not in db.tables(con):
        return []
    return db.rows(CANDIDATES, {"as_of": as_of, "ref": ref or [""], "since": since, "cap": cap}, con=con)


def allocate(rows: list[dict], target: int) -> dict[tuple[str, str], int]:
    """Encounters per (module, hospital): each module its SHARE of the target (what a module can't fill goes to the
    others), each hospital its part of the module by open findings, one at least where it has any."""
    cells: dict[tuple[str, str], int] = {}
    for r in rows:
        cells[(r["module"], r["hospital_id"])] = int(r["cell_n"])
    avail = Counter()
    for (m, _), n in cells.items():
        avail[m] += n
    mods = [m for m in avail if avail[m]]
    weight = {m: SHARE.get(m, 0.03) for m in mods}
    quota: dict[str, int] = {}
    left = target
    open_mods = set(mods)
    while left > 0 and open_mods:
        total_w = sum(weight[m] for m in open_mods)
        gave = 0
        for m in sorted(open_mods, key=lambda m: -weight[m]):
            want = max(1, round(left * weight[m] / total_w))
            room = avail[m] - quota.get(m, 0)
            give = min(want, room, target - sum(quota.values()))
            quota[m] = quota.get(m, 0) + give
            gave += give
            if quota[m] >= avail[m]:
                open_mods.discard(m)
        left = target - sum(quota.values())
        if gave == 0:
            break
    out: dict[tuple[str, str], int] = {}
    for m, q in quota.items():
        mine = sorted(((k, n) for k, n in cells.items() if k[0] == m), key=lambda x: -x[1])
        n_all = sum(n for _, n in mine)
        raw = {k: q * n / n_all for k, n in mine}
        got = {k: min(n, max(1 if q >= len(mine) else 0, int(raw[k]))) for k, n in mine}
        rest = q - sum(got.values())
        for k, _ in sorted(mine, key=lambda x: -(raw[x[0]] - int(raw[x[0]]))):
            if rest <= 0:
                break
            if got[k] < cells[k]:
                got[k] += 1
                rest -= 1
        out.update({k: v for k, v in got.items() if v})
    return out


def priority_of(r: dict, as_of: dt.datetime) -> dict:
    """What the agent ranked the encounter by, in words: the stake, the nearest deadline, the risk."""
    why = []
    up, down, risk = float(r.get("up") or 0), float(r.get("down") or 0), float(r.get("at_risk") or 0)
    if up >= 1 and down >= 1:
        why.append(f"{drafters.money(up)} underpaid and {drafters.money(down)} overpaid")
    elif up >= 1:
        why.append(f"{drafters.money(up)} underpaid")
    elif down >= 1:
        why.append(f"{drafters.money(down)} overpaid")
    if risk >= 1:
        why.append(f"{drafters.money(risk)} at risk in a payer review")
    cond = float(r.get("if_answered") or 0)
    if cond >= 1:
        # Counted at half: it depends on what the provider documents.
        why.append(f"{drafters.money(cond)} if the provider's answer supports it")
    kinds = {"bill_due": "the claim drops", "appeal_due": "appeal target", "bc_due": "birth certificate due",
             "qrda_due": "QRDA I due", "detail_due": "due", "horizon_due": "payer rule changes"}
    due = [(r[k], k) for k in kinds if r.get(k)]
    deadline = None
    if due:
        when, k = min(due)
        days = (when - as_of).total_seconds() / 86400
        deadline = {"kind": k.removesuffix("_due"), "date": when.date().isoformat(), "days_left": round(days, 1)}
        why.append(f"{kinds[k]} {when:%-d %b}" + (" (overdue)" if days < 0 else ""))
    if r.get("compliance"):
        why.append("compliance risk if it stands")
    elif r.get("quality"):
        why.append("moves a quality measure")
    if r.get("recent"):
        why.append(f"found {r['newest']:%-d %b}")
    return {"score": round(float(r["score"]), 3), "why": why, "deadline": deadline}


# --- drafting -----------------------------------------------------------------------------------------------------------
def drafted_at(r: dict, start: dt.datetime, as_of: dt.datetime) -> dt.datetime:
    """When the agent drafted for this encounter: minutes after the newest finding appeared, or at one of its morning
    sweeps of older findings whose deadline came near."""
    if r.get("recent"):
        t = r["newest"] + dt.timedelta(minutes=3 + _h("lag", r["csn"]) % 23)
    else:
        days = [(start + dt.timedelta(days=i)).date() for i in range((as_of - start).days + 1)]
        runs = [dt.datetime.combine(d, dt.time(5, 30)) + dt.timedelta(minutes=_h("sweep", r["csn"]) % 40) for d in days]
        runs = [x for x in runs if start <= x <= as_of] or [start]
        t = runs[_h("day", r["csn"]) % len(runs)]
    return min(t, as_of - dt.timedelta(minutes=2)).replace(microsecond=0)


def draft_batch(con, csns: list[str], open_by: dict, ids: drafters.Ids, when_of, use_llm: bool,
                found_of=None) -> dict:
    """{csn: (actions, blocked)} for these encounters. `found_of(finding, ctx)`: when a finding was found, if later."""
    mothers = [str(r["mother_csn"]) for r in db.rows("SELECT mother_csn FROM encounter WHERE CAST(csn AS VARCHAR) IN "
                                                     "(SELECT unnest(?)) AND mother_csn IS NOT NULL", [csns or [""]],
                                                     con=con)]
    ctxs: dict[str, context.Context] = {}
    every = list(dict.fromkeys(csns + mothers))
    for i in range(0, len(every), 2000):
        ctxs.update(context.load_many(every[i:i + 2000], con))
    out = {}
    for csn in csns:
        ctx = ctxs.get(csn)
        if not ctx:
            continue
        fs = open_by.get(csn, [])
        when = when_of(csn, ctx)
        try:
            drafts, blk = drafters.plan(ctx, fs, when, ids, con=con, contexts=ctxs, use_llm=use_llm,
                                        found_at=(lambda f, c=ctx: found_of(f, c)) if found_of else None)
        except Exception as e:  # noqa: BLE001 - one bad encounter mustn't stop the build
            out[csn] = ([], [{"kind": "error", "csn": csn, "finding_ids": [f.get("finding_id") for f in fs],
                              "checks": [{"code": "draft_error", "message": f"{type(e).__name__}: {e}"}], "draft": {}}])
            continue
        acts = []
        for d in drafts:
            a = drafters.to_action(d, ctx, when)
            a["_first_detail"] = {"note": d["payload"]["ref_f8_note"]} if (d.get("payload") or {}).get(
                "ref_f8_note") else {}
            acts.append(a)
        out[csn] = (acts, blk)
    return out


def draft_population(con, rows: list[dict], quota: dict, ids: drafters.Ids, start: dt.datetime, as_of: dt.datetime,
                     use_llm: bool) -> tuple[list[dict], list[dict], list[dict]]:
    """Draft each cell's best candidates until it has its quota of encounters with something to send (two rounds)."""
    # The same finding repeated across many encounters doesn't take a module's whole share: each repeat of a pattern
    # (type and code change) in the module ranks a little lower.
    seen: Counter = Counter()
    for r in sorted(rows, key=lambda r: (-r["score"], r["csn"])):
        r["rank_score"] = float(r["score"]) - REPEAT_DECAY * seen[(r["module"], r["pattern"])]
        seen[(r["module"], r["pattern"])] += 1
    by_cell: dict[tuple, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (-r["rank_score"], r["csn"])):
        by_cell.setdefault((r["module"], r["hospital_id"]), []).append(r)
    row_of = {r["csn"]: r for r in rows}
    when = {r["csn"]: drafted_at(r, start, as_of) for r in rows}
    kept: dict[tuple, list[str]] = {k: [] for k in quota}
    tried: dict[tuple, int] = {k: 0 for k in quota}
    results: dict[str, tuple] = {}
    for extra in (1.25, 2.5):
        batch = []
        for k, q in quota.items():
            need = q - len(kept[k])
            if need <= 0:
                continue
            take = by_cell.get(k, [])[tried[k]:tried[k] + math.ceil(need * extra) + 1]
            tried[k] += len(take)
            batch += [r["csn"] for r in take]
        if not batch:
            break
        open_by = F.load_open(con, batch)
        results.update(draft_batch(con, batch, open_by, ids, lambda c, _ctx: when[c], use_llm))
        for k, q in quota.items():
            for r in by_cell.get(k, [])[:tried[k]]:
                if len(kept[k]) >= q:
                    break
                if r["csn"] in kept[k]:
                    continue
                acts, _ = results.get(r["csn"], ([], []))
                if acts:
                    kept[k].append(r["csn"])
    chosen = [c for k in kept for c in kept[k]]
    actions, blocked = [], []
    for csn in chosen:
        acts, blk = results[csn]
        pr = priority_of(row_of[csn], as_of)
        for a in acts:
            a["priority"] = pr["score"]
            a["receipt"] = {**(a.get("receipt") or {}), "priority": pr}
        actions += acts
        blocked += blk
    # Encounters the agent tried and the checks left with nothing to send: their blocked drafts are part of the run.
    for csn, (acts, blk) in results.items():
        if csn not in set(chosen) and not acts:
            blocked += blk
    rank = sorted(actions, key=lambda a: -(a.get("priority") or 0))
    for i, a in enumerate(rank):
        a["receipt"]["priority"] = {**a["receipt"]["priority"], "rank": i + 1, "of": len(rank)}
    return actions, blocked, [row_of[c] for c in chosen]


# --- the build ----------------------------------------------------------------------------------------------------------
def build(con, now: dt.datetime, cases_only: bool = False, target: int | None = None, use_llm: bool = False,
          as_of: dt.datetime | None = None, days: int = DAYS) -> dict:
    t0 = time.perf_counter()
    as_of = (as_of or default_as_of(now)).replace(microsecond=0)
    start = as_of - dt.timedelta(days=days)
    drafters.clear_caches()
    summary: dict = {"now": now.isoformat(), "as_of": as_of.isoformat(), "since": start.isoformat()}
    summary["reset"] = reset(con, cases_only)
    open_ref, ref, missing = load_reference(con)
    summary["cases_without_findings"] = missing
    ids = drafters.Ids()
    with refdata.using(con):
        # A reference case is drafted when its simulation.json says the agent ran (else at the population's clock).
        res = draft_batch(con, ref, open_ref, ids, lambda c, ctx: clock.ts(simulation.agent_run_at(ctx.case_id))
                          or as_of, use_llm,
                          found_of=lambda f, ctx: clock.ts(simulation.found_at(ctx.case_id, f["finding_id"])))
        ref_actions = [a for c in ref for a in res.get(c, ([], []))[0]]
        blocked = [b for c in ref for b in res.get(c, ([], []))[1]]
        pop_actions, chosen = [], []
        if not cases_only:
            rows = candidates(con, as_of, ref, start)
            quota = allocate(rows, TARGET if target is None else target)
            pop_actions, pop_blocked, chosen = draft_population(con, rows, quota, ids, start, as_of, use_llm)
            blocked += pop_blocked
            summary["candidates"] = len({r["csn"] for r in rows})
    actions = ref_actions + pop_actions
    summary["drafted"] = len(actions)
    summary["blocked"] = len(blocked)
    summary["population_encounters"] = len(chosen)

    env = Env(pace="real", context=lambda c: None)
    ctx_cache: dict[str, context.Context] = {}

    def followup(a, e, t):
        csn = a.get("csn")
        if csn not in ctx_cache:
            ctx_cache[csn] = context.load(csn, con)
        return engine.followup_from_answer(ctx_cache[csn], a, e, t, con=con) if ctx_cache[csn] else None

    m = Machine(env, followup=followup, reversal=lifecycle.reversal_draft, seq=0)
    for a in sorted(actions, key=lambda x: (x["drafted_ts"], x["action_id"])):
        detail = a.pop("_first_detail", {})
        if a["kind"] == "appeal" and (a["payload"] or {}).get("kept_ready"):
            detail.setdefault("kept_ready", True)
        if a.get("depends_on"):
            detail.setdefault("blocked_by", (m.get(a["depends_on"][0]) or {}).get("payload", {}).get("query_id")
                              or a["depends_on"][0])
        if a.get("receipt", {}).get("priority"):
            detail.setdefault("priority", a["receipt"]["priority"].get("why"))
        m.add(a, a["drafted_ts"], detail)
    summary["plan"] = play(m, pop_actions, start, as_of) if pop_actions else {}
    shift = max(now - as_of, dt.timedelta(0))
    for r in m.due:
        if r["due_key"] not in m.due_done:
            r["due_ts"] = r["due_ts"] + shift
    summary["moved_forward_by"] = str(shift).split(".")[0]
    m.seq = store.max_seq(con)
    for e in m.events:
        m.seq += 1
        e["seq"] = m.seq
    store.save(con, m, as_of)
    store.block(con, blocked, as_of)
    store.set_setting(con, "mode", policy.DEFAULT_MODE, "build_actions.py", now)
    store.set_setting(con, "pace", policy.DEFAULT_PACE, "build_actions.py", now)
    summary.update(counts(con, as_of))
    summary["reference"] = [{"action_id": a["action_id"], "kind": a["kind"], "tier": a["tier"], "state": a["state"],
                             "target_system": a["target_system"], "summary": a["summary"]}
                            for a in sorted(m.actions.values(), key=lambda x: x["action_id"]) if a.get("case_id")]
    summary["blocked_reasons"] = dict(Counter(c.get("code", "check") for b in blocked for c in b.get("checks") or []))
    summary["events"] = len(m.events)
    summary["scheduled"] = sum(1 for r in m.due if r["due_key"] not in m.due_done)
    summary["queries_logged"] = len(m.query_rows)
    summary["seconds"] = round(time.perf_counter() - t0, 2)
    return summary


def counts(con, as_of: dt.datetime) -> dict:
    def by(col: str) -> dict:
        return {str(r["k"]): int(r["n"]) for r in db.rows(f"SELECT {col} AS k, count(*) AS n FROM action GROUP BY 1 "
                                                          "ORDER BY 2 DESC, 1", con=con)}
    day = as_of.date()
    return {"by_state": by("state"), "by_tier": by("tier"), "by_kind": by("kind"), "by_module": by("module"),
            "by_hospital": by("hospital_id"),
            "done_today": int(db.scalar("SELECT count(*) FROM action WHERE state = 'done' AND CAST(updated_ts AS DATE) "
                                        "= ?", [day], con=con) or 0),
            "retried": int(db.scalar("SELECT count(*) FROM action WHERE attempts >= 2", con=con) or 0),
            "rejected_once": int(db.scalar("SELECT count(DISTINCT action_id) FROM action_event WHERE state = "
                                           "'rejected'", con=con) or 0)}


# --- the department's days ---------------------------------------------------------------------------------------------
def review_hours(a: dict, pct: float) -> float:
    """Working hours from the draft to a reviewer's decision: a hold at once, an escalation slowest, and within a tier
    the higher-ranked sooner."""
    u = 0.5 + _u("review", a["action_id"])
    if a["kind"] == "claim_hold" and (a.get("payload") or {}).get("hold_reason") != "status review":
        return 0.1 + 0.5 * _u("hold", a["action_id"])
    if a["kind"] == "cdi_query":
        # CDI specialists work their own queue the same day: a query is worth asking while the record is open.
        return 2.0 * u * (0.35 + pct)
    base = {"auto": 1.0, "approve": 5.0, "escalate": 13.0}.get(a.get("tier") or "approve", 5.0)
    return base * u * (0.35 + 2.6 * pct)


def play(m: Machine, population: list[dict], start: dt.datetime, end: dt.datetime) -> dict:
    """Run the population's actions through review and the simulated connectors on a real-time clock, up to `end`."""
    plans: Counter = Counter()
    queue: list[tuple] = []
    seq = itertools.count()
    order = sorted(population, key=lambda a: -(a.get("priority") or 0))
    pct = {a["action_id"]: i / max(len(order) - 1, 1) for i, a in enumerate(order)}

    def push(t: dt.datetime, what: str, aid: str, info: dict | None = None) -> None:
        heapq.heappush(queue, (t, next(seq), what, aid, info))

    def decide(a: dict, frm: dt.datetime) -> None:
        if (a["payload"] or {}).get("kept_ready"):
            plans["kept ready"] += 1
            return
        t = add_work(frm, review_hours(a, pct.get(a["action_id"], 0.5)))
        if t > end:
            plans["waiting for review"] += 1
            return
        what = "withdraw" if _h("withdraw", a["action_id"]) % 1000 < WITHDRAW_PER_MILLE and a["kind"] != "claim_hold" \
            else "approve"
        plans[what] += 1
        push(t, what, a["action_id"])

    for a in population:
        decide(a, a["drafted_ts"])
    holds_of: dict[str, set[str]] = {}

    def index_hold(h: dict) -> None:
        for w in (h.get("payload") or {}).get("release_when") or []:
            holds_of.setdefault(w.get("action_id"), set()).add(h["action_id"])

    for a in m.actions.values():
        if a["kind"] == "claim_hold":
            index_hold(a)
    seen_due, seen_events, seen_created = 0, len(m.events), set(m.created)

    def after(t: dt.datetime) -> None:
        nonlocal seen_due, seen_events
        for r in m.due[seen_due:]:
            push(r["due_ts"], "due", r["action_id"], r)
        seen_due = len(m.due)
        new_events = m.events[seen_events:]
        seen_events = len(m.events)
        touched = set()
        for e in new_events:
            a = m.get(e["action_id"])
            touched.add(e["action_id"])
            if a["kind"] == "claim_hold":
                index_hold(a)
            if e["state"] == "rejected" and e["action_id"] not in seen_rejected:
                seen_rejected.add(e["action_id"])
                fix = ((e.get("detail") or {}).get("proposed_fix") or {})
                if fix.get("safe") and _h("retry", e["action_id"]) % 100 < RETRIED_PERCENT:
                    push(add_work(t, 0.2 + 1.0 * _u("rework", e["action_id"])), "retry", e["action_id"])
            if e["state"] == "done" and a["kind"] == "cdi_query":
                for dep in m.waiting_on(a["action_id"]):
                    if dep["state"] == "approved" and not m.blocked(dep, t):
                        m.submit(dep, t, agent=True, detail={"message": "No longer waiting; sent"})
        for aid in sorted(set(m.created) - seen_created):
            seen_created.add(aid)
            new = m.get(aid)
            if new and new["state"] == "drafted":
                decide(new, t)
        for hid in sorted({h for aid in touched for h in holds_of.get(aid, ())}):
            release(m, m.get(hid), t)
        if len(m.events) > seen_events or len(m.due) > seen_due:
            after(t)

    seen_rejected: set[str] = set()
    while queue and queue[0][0] <= end:
        t, _, what, aid, info = heapq.heappop(queue)
        a = m.get(aid)
        try:
            if what == "due":
                m.step_due(info, t)
            elif what == "withdraw":
                role = (a.get("receipt") or {}).get("approver_role") or "Reviewer"
                m.withdraw(a, t, f"{role} (Simulated)", WITHDRAW_REASONS[_h(aid) % len(WITHDRAW_REASONS)])
            elif what == "retry":
                if a["state"] == "rejected":
                    m.retry(a, t, "Billing specialist (Simulated)")
                    plans["retried"] += 1
            elif what == "second_review":
                m.approve(a, t, f"{policy.SECOND_REVIEW_ROLE} (Simulated)", policy.SECOND_REVIEW_ROLE)
            else:
                role = (a.get("receipt") or {}).get("approver_role") or policy.ROLES.get(a["kind"], "Reviewer")
                by = "Revenue integrity analyst (Simulated)" if a["kind"] == "claim_hold" and a.get("tier") == "auto" \
                    else f"{role} (Simulated)"
                m.approve(a, t, by, role)
                if a["state"] == "drafted" and policy.second_review(a, m.events_for(a)):
                    # A payment rise waits for a coding supervisor, who works the queue within the day.
                    t2 = add_work(t, 0.5 + 3.0 * _u("second", aid))
                    if t2 <= end:
                        plans["second review"] += 1
                        push(t2, "second_review", aid)
        except (Blocked, states.IllegalTransition):
            pass
        after(t)
    return dict(plans)


def release(m: Machine, a: dict | None, t: dt.datetime) -> None:
    """A hold whose coding work has finished is released (what the scheduler does at runtime)."""
    if not a or a["kind"] != "claim_hold" or a["state"] != "acknowledged":
        return
    waits = (a.get("payload") or {}).get("release_when") or []
    open_ = [w for w in waits if (m.get(w.get("action_id")) or {}).get("state") not in states.SETTLED]
    if waits and not open_:
        ids = [w["action_id"] for w in waits]
        m.step_due({"due_key": f"{a['action_id']}:release", "action_id": a["action_id"], "attempt": a.get("attempts"),
                    "step": "release",
                    "detail": {"message": f"Released after {engine.and_join(ids)} finished; claim "
                                          f"{(a.get('payload') or {}).get('claim_id')} goes out in the next batch",
                               "released_by": ids}}, t)


def refresh_text(dry_run: bool, as_json: bool) -> int:
    """--refresh-text: one short write under the build lease, with the counts by state before and after."""
    t0 = time.time()
    with db.connect() as con:
        con.begin()
        try:
            before = _by_state(con)
            out = refresh.refresh(con, dry_run=dry_run)
            out.update(before=before, after=_by_state(con))
            con.commit()
        except BaseException:
            con.rollback()
            raise
    out["seconds"] = round(time.time() - t0, 1)
    if as_json:
        print(json.dumps(db.jsonable(out), indent=1))
        return 0
    print(f"{'would refresh' if dry_run else 'refreshed'} {out['changed']} of {out['actions']} actions: " +
          ", ".join(f"{k} {n}" for k, n in out["fields"].items()))
    print("by state before: " + ", ".join(f"{k} {n}" for k, n in out["before"].items()))
    print("by state after:  " + ", ".join(f"{k} {n}" for k, n in out["after"].items()))
    if out["missing_findings"]:
        print(f"left alone, finding rows gone: {len(out['missing_findings'])} ({', '.join(out['missing_findings'][:8])})")
    if out["model_text"]:
        print(f"model-drafted text left as drafted on {len(out['model_text'])} actions")
    print(f"{out['seconds']} s")
    return 0


def _by_state(con) -> dict:
    return {r["state"]: r["n"] for r in db.rows("SELECT state, count(*) n FROM action GROUP BY 1 ORDER BY 2 DESC, 1",
                                                con=con)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", action="store_true", help="the five reference cases only")
    ap.add_argument("--target", "--limit", type=int, default=None, dest="target",
                    help=f"population encounters in the slice (default {TARGET})")
    ap.add_argument("--days", type=int, default=DAYS, help=f"how far back the agent's drafting reaches (default {DAYS})")
    ap.add_argument("--as-of", default=None, help="the population's clock (default P0's, 2026-12-14T16:00)")
    ap.add_argument("--llm", action="store_true", help="draft query questions and appeal letters with the model")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--offline", action="store_true", help="accepted for build/all.py; this step needs no network")
    ap.add_argument("--refresh-text", action="store_true",
                    help="rewrite the finding text the actions copied from the finding rows as they are now, and "
                         "name each payer as its claims do; ids, states, tiers, events and timestamps stay")
    ap.add_argument("--dry-run", action="store_true", help="with --refresh-text: count what would change, write nothing")
    ap.add_argument("--export", action="store_true",
                    help="only write p360_coding_action (the demo patients' actions) for Patient 360")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.refresh_text:
        return refresh_text(args.dry_run, args.json)
    if args.export:
        with db.reader(wait=30) as con:
            out = export.write(con)
        print(f"{export.NAME}: {out['rows']} actions on the demo patients in {out['path']}")
        return 0
    now = clock.now()
    with db.connect() as con:
        db.apply_schemas(con)
        con.begin()
        try:
            summary = build(con, now, cases_only=args.cases, target=args.target, use_llm=args.llm and not args.offline,
                            as_of=clock.ts(args.as_of) if args.as_of else None, days=args.days)
            con.commit()
        except BaseException:
            con.rollback()
            raise
        summary["export"] = export.write(con)
    if args.json:
        print(json.dumps(db.jsonable(summary), indent=1))
        return 0
    print(f"actions drafted: {summary['drafted']} ({summary['population_encounters']} population encounters of "
          f"{summary.get('candidates', 0)} with open findings), blocked by checks: {summary['blocked']}")
    if summary["cases_without_findings"]:
        print("no engine findings in the table for " + ", ".join(summary["cases_without_findings"]) +
              ": no actions drafted for them (run build_findings first)")
    print(f"as of {summary['as_of']} (the last {args.days} days); scheduled answers moved forward by "
          f"{summary['moved_forward_by']}")
    for k in ("by_state", "by_tier", "by_kind", "by_module"):
        print(f"{k[3:] + ':':8} " + ", ".join(f"{a} {b}" for a, b in summary[k].items()))
    print(f"done today {summary['done_today']}, rejected at least once {summary['rejected_once']}, retried "
          f"{summary['retried']}; hospitals {len(summary['by_hospital'])}")
    print(f"review plan: {summary['plan']}; events {summary['events']}, answers still owed {summary['scheduled']}, "
          f"queries logged {summary['queries_logged']}")
    for r in summary["reference"]:
        print(f"  {r['action_id']:9} {r['kind']:29} {r['tier']:8} {r['state']:9} {r['summary']}")
    print(f"mode approval, pace demo; {summary['seconds']} s")
    print(f"{export.NAME}: {summary['export']['rows']} actions on the demo patients in {summary['export']['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
