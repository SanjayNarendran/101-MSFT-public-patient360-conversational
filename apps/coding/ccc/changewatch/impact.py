"""Impact: how many of this system's encounters and claims a change touches, from coding.duckdb.

Each item's impact JSON carries its own recipe ({calc, params}) and the last result. Calculators are registered with
@calculator(name, needs=...): when a table they need isn't built yet (missing, or created empty by a schema before any
build fills it) the result is status 'pending_engines' with a note naming the tables, never an error. The engines add
their dollar figures to some calculators (ccc.reconcile.impact.register, loaded once by use_engine_figures). A
calculator that fails never stops a run: pricing that can't price yet (LookupError, TypeError) leaves the item pending
with the reason, anything else is recorded as an error. Stored results are recomputed when what they're made from
changes: a fingerprint of the input tables (row counts and newest timestamps), a finished build step (build_log), or
the engines' figures (refresh_if_stale, on every scheduler pass, the first at server start). Every count is about
synthetic data and carries the label "Simulated".
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import logging
import re
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import duckdb

from . import payers, store
from .dates import long_date, parse_date

log = logging.getLogger("ccc.changewatch")

MODULE_SETTINGS = {
    "inpatient": ["inpatient", "obstetric_inpatient"], "quality": ["inpatient", "obstetric_inpatient"],
    "births": ["obstetric_inpatient", "newborn"], "crossrecord": ["obstetric_inpatient", "newborn"],
    "emergency": ["emergency"], "status": ["observation"],
    "outpatient": ["outpatient_surgery", "emergency", "observation"], "profee": None, "denials": None,
    "hcc": ["clinic"],
}


@dataclass
class Calculator:
    name: str
    fn: Callable[..., dict]
    needs: tuple[str, ...]


CALCULATORS: dict[str, Calculator] = {}
_ORIGINALS: dict[str, Calculator] = {}    # each calculator as this module registered it, before any wrapper
# Calculators the change watch counts itself from the whole population. The engines' wrapper would put one reference
# case's figure in place of the population's, so it isn't kept on these.
OWN_FIGURES = ("maternity_cpt_2027",)
# Calculators that can count one payer's patients; a payer's bulletin using one of them is scoped to that payer.
PAYER_AWARE = {"module_scope", "payer_window", "maternity_cpt_2027"}


# What a person reads for the tables a count waits for, and for the payer kinds a change names.
TABLE_WORDS = {"encounter": "encounters", "ob_episode": "maternity episodes", "ob_delivery": "deliveries",
               "pro_charge": "professional charges", "claim": "claims", "hsp_account": "hospital accounts",
               "account_dx": "account diagnoses", "account_drg": "DRG assignments", "patient": "patients",
               "payer": "payers", "finding": "findings", "version": "the code set versions",
               "ref_code_change": "the code change lists", "ref_opps_remedy": "the 340B remedy list (Addendum R)"}
SINGULAR = {"ref_opps_remedy"}
KIND_WORDS = {"medicare": "Medicare fee-for-service", "medicare_advantage": "Medicare Advantage plans",
              "medicaid_ffs": "Medicaid fee-for-service", "medicaid_plan": "Medicaid health plans",
              "commercial": "commercial plans", "self_pay": "self-pay patients"}
FAILED_NOTE = "The count couldn't be made this time; the next check tries again."
# A snake_case key or a lowercase release key with digits (ipps-fy2027-cn): words people must not read.
KEYISH = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-[a-z]*\d[a-z0-9]*\b")


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _payer_words(params: dict) -> str | None:
    """Who a count covers, for its basis, in words: the payer or plan a bulletin names, or the payers params name.
    The ids stay in the result's `payers` field."""
    if params.get("payer_label"):
        if params.get("payer_ids"):
            return params["payer_label"]
        why = "not in this system's payer list" if params.get("payer_missing") else "none of the payers this change names"
        return f"{params['payer_label']} ({why})"
    if params.get("payer_name"):
        return params["payer_name"]
    if params.get("payer_kinds"):
        return _join([KIND_WORDS.get(k, k.replace("_", " ")) for k in params["payer_kinds"]])
    return None


def calculator(name: str, needs: tuple[str, ...] = ()):
    def wrap(fn):
        CALCULATORS[name] = _ORIGINALS[name] = Calculator(name, fn, needs)
        return fn
    return wrap


_engine_figures: dict = {}
_engine_lock = threading.Lock()


def use_engine_figures() -> dict:
    """Add the engines' dollar figures to the calculators (ccc.reconcile.impact.register), once per process. Without
    them the counts still work: a failure to load is logged and kept here, never raised."""
    with _engine_lock:
        if not _engine_figures:
            try:
                from ccc.reconcile import impact as engines  # noqa: PLC0415 - the engines import this module

                engines.register()
                _engine_figures["status"] = "loaded"
            except Exception as e:  # noqa: BLE001
                log.warning("the engines' impact figures couldn't be loaded: %s: %s", type(e).__name__, e)
                _engine_figures.update(status="unavailable", note=f"{type(e).__name__}: {e}")
        for name in OWN_FIGURES:
            if name in _ORIGINALS and CALCULATORS.get(name) is not _ORIGINALS[name]:
                CALCULATORS[name] = _ORIGINALS[name]
    return {**_engine_figures, "calculators": figures()}


def figures() -> list[str]:
    """The calculators that carry the engines' figures: wrapped by the engines, or taken whole from a function they
    share (SHARED)."""
    mod = _engines_module()
    shared = {c for c, fn in SHARED.items() if mod is not None and callable(getattr(mod, fn, None))}
    return sorted({n for n, c in CALCULATORS.items() if getattr(c.fn, "_engines", False)} | shared)


# Calculators whose figures come whole from one function the engines share, so the change watch and the rules view
# give the same number.
SHARED = {"drg_weight_change": "correction_impact"}


def _engines_module():
    import sys  # noqa: PLC0415

    return sys.modules.get("ccc.reconcile.impact") if _engine_figures.get("status") == "loaded" else None


def engine_function(name: str):
    """A function the engines share in ccc.reconcile.impact, or None when the engines can't be loaded."""
    use_engine_figures()
    mod = _engines_module()
    return getattr(mod, name, None) if mod is not None else None


def table_exists(con, name: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name])
                .fetchone()[0])


def table_filled(con, name: str) -> bool:
    return table_exists(con, name) and bool(con.execute(f'SELECT EXISTS (SELECT 1 FROM "{name}")').fetchone()[0])


def unbuilt(con, needs) -> list[str]:
    """The tables in `needs` that hold no rows yet."""
    return [t for t in needs if not table_filled(con, t)]


# Build steps that don't change what the calculators count: this module's own step and the web assets.
QUIET_STEPS = ["build_changewatch", "build_assets"]
STATE_KEY = "_impact"   # cw_state row holding the signature the stored results were computed from
# What the stored counts and the engines' figures are made from: the population and claims, the stored reprices and
# billed DRGs, the engines' results and findings, the registry's versions, and every reference table (code sets and
# the pricing releases, ref_*). A run compares their row counts and newest timestamps, which DuckDB answers from its
# table statistics in a few milliseconds.
INPUT_TABLES = ("reprice", "account_drg", "finding", "engine_result", "encounter", "hsp_account", "account_dx",
                "pro_charge", "claim", "ob_episode", "ob_delivery", "patient", "payer", "version")


def fingerprint(con) -> str:
    """A short hash of the inputs' row counts and newest timestamps; it changes when any of them is rewritten."""
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' "
                                        "AND table_type = 'BASE TABLE'").fetchall()}
    names = sorted(t for t in tables if t in INPUT_TABLES or t.startswith("ref_"))
    stamp_col: dict[str, str] = {}
    for t, c in con.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = "
                            "'main' AND data_type LIKE 'TIMESTAMP%' ORDER BY table_name, ordinal_position").fetchall():
        stamp_col.setdefault(t, c)
    parts = []
    for t in names:
        col = stamp_col.get(t)
        row = con.execute(f'SELECT count(*), {f"max({_q(col)})" if col else "NULL"} FROM {_q(t)}').fetchone()
        parts.append(f"{t}:{row[0]}:{row[1]}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def signature(con) -> dict:
    """What the stored counts were computed from: the inputs' fingerprint, the last build step that writes them, and
    which calculators carry the engines' figures. Any of the three changing makes the stored counts stale."""
    use_engine_figures()
    stamp = None
    if table_exists(con, "build_log"):
        last = con.execute("SELECT max(finished_ts) FROM build_log WHERE status = 'ok' AND step NOT IN "
                           "(SELECT unnest(?::VARCHAR[]))", [QUIET_STEPS]).fetchone()[0]
        stamp = str(last) if last is not None else None
    return {"build": stamp, "figures": figures(), "inputs": fingerprint(con)}


def _material(result: dict | None) -> str:
    """A result as stored, without its timestamp: dates and numbers compare the way the JSON column keeps them."""
    return json.dumps({k: v for k, v in (result or {}).items() if k != "computed_ts"}, sort_keys=True, default=str)


def _list(con, sql: str, params: list) -> list:
    return [r[0] for r in con.execute(sql, params).fetchall()]


def item_date(item: dict, params: dict, key: str = "from") -> dt.date | None:
    return parse_date(params.get(key)) or parse_date(item.get("effective_on")) or parse_date(item.get("published_on"))


def compute(con, item: dict, now: dt.datetime) -> dict:
    use_engine_figures()
    spec = item.get("impact") or {}
    calc, params = spec.get("calc"), spec.get("params") or {}
    base = {"calc": calc, "params": params, "computed_ts": now.isoformat(), "label": "Simulated"}
    if not calc:
        return {**base, "status": "not_applicable", "note": "No impact calculator applies to this change."}
    c = CALCULATORS.get(calc)
    if c is None:
        return {**base, "status": "error", "reason": f"no calculator named {calc}",
                "note": "This change's impact can't be counted yet."}
    missing = unbuilt(con, c.needs)
    if missing:
        return {**base, "status": "pending_engines", "needs": missing,
                "note": f"Counts appear once {_join([TABLE_WORDS.get(t, t.replace('_', ' ')) for t in missing])} "
                        f"{'is' if len(missing) == 1 and missing[0] in SINGULAR else 'are'} loaded."}
    run, scope = params, None
    if calc in PAYER_AWARE:                       # a payer's bulletin counts that payer's (or plan's) patients only
        scope = payers.resolve(con, item.get("source_id"), item.get("title"))
        if scope is not None:
            named = payer_ids(con, params)
            ids = [i for i in scope["ids"] if named is None or i in named]
            run = {**params, "payer_ids": ids, "payer_label": scope["label"], "payer_missing": scope["missing"]}
    # Notes are shown to people, so they stay in plain words; the technical detail goes to `reason`.
    try:
        out = c.fn(con, item, run)
    except duckdb.Error as e:
        log.warning("impact of %s failed: %s", item.get("item_id"), e)
        return {**base, "status": "error", "reason": str(e).splitlines()[0], "note": FAILED_NOTE}
    except (LookupError, TypeError) as e:     # pricing that has nothing to price with yet
        reason = f"{type(e).__name__}: {e}"
        log.info("impact of %s waits: %s", item.get("item_id"), reason)
        return {**base, "status": "pending_engines", "reason": reason,
                "note": "The count waits for pricing that isn't loaded yet."}
    except Exception as e:  # noqa: BLE001 - a calculator plugged in from elsewhere never stops the run
        log.warning("impact of %s failed: %s: %s", item.get("item_id"), type(e).__name__, e)
        return {**base, "status": "error", "reason": f"{type(e).__name__}: {e}", "note": FAILED_NOTE}
    if out.get("engines_note"):               # the counts stand; the dollar figure is what's missing
        out["reason"] = out.pop("engines_note")
        out.setdefault("note", "The dollar figures couldn't be added this time; the counts stand.")
    if scope is not None:
        out["payers"] = {"label": scope["label"], "ids": run["payer_ids"], "not_in_profile": scope["missing"]}
        if not run["payer_ids"]:
            out["note"] = (f"{scope['label']} isn't in this system's payer list, so nothing here is counted for it."
                           if scope["missing"] else f"None of {scope['label']}'s plans are among the payers this "
                                                    f"change names, so nothing is counted.")
    return {**base, "status": out.pop("status", "computed"), **out}


def refresh_item(con, item_id: str, now: dt.datetime) -> dict | None:
    row = store.get_item(con, item_id)
    if row is None:
        return None
    result = compute(con, row, now)
    store.update_item(con, item_id, {"impact": result})
    return result


def refresh_all(con, now: dt.datetime) -> dict[str, int]:
    counts: dict[str, int] = {}
    with counting_pass(con):
        for iid in _list(con, "SELECT item_id FROM cw_item WHERE status <> 'dismissed'", []):
            res = refresh_item(con, iid, now)
            counts[res["status"]] = counts.get(res["status"], 0) + 1
    store.put_state(con, STATE_KEY, signature(con), now)
    return counts


def refresh_if_stale(access: store.Access, now: dt.datetime) -> list[str]:
    """Recompute the stored results when a build step finished since they were computed. The counting runs on a read
    connection; the write stores only the results that differ. Returns those items' ids."""
    with access.read() as con:
        sig = signature(con)
        if store.get_state(con, STATE_KEY) == sig:
            return []
        fresh: dict[str, dict] = {}
        with counting_pass(con):
            for iid in _list(con, "SELECT item_id FROM cw_item WHERE status <> 'dismissed'", []):
                row = store.get_item(con, iid)
                res = compute(con, row, now)
                if _material(res) != _material(row.get("impact")):
                    fresh[iid] = res
    with access.write() as con:
        for iid, res in fresh.items():
            store.update_item(con, iid, {"impact": res})
        store.put_state(con, STATE_KEY, sig, now)
    return list(fresh)


def _inputs(row: dict) -> str:
    spec = row.get("impact") or {}
    return json.dumps([str(row.get("published_on")), str(row.get("effective_on")), row.get("modules"),
                       spec.get("calc"), spec.get("params")], sort_keys=True, default=str)


def recount_stale(access: store.Access, now: dt.datetime, ids: list[str] | None = None) -> list[str]:
    """Count the items whose stored impact is stale (new, or an input changed): on a read connection, then one short
    write of the results. An item whose inputs moved again meanwhile stays stale for the next run. Returns the ids
    written."""
    with access.read() as con:
        todo = [i for i in (ids if ids is not None else store.stale_impact_ids(con))]
        if not todo:
            return []
        fresh: dict[str, tuple[str, dict]] = {}
        with counting_pass(con) if len(todo) > 1 else contextlib.nullcontext():
            for iid in todo:
                row = store.get_item(con, iid)
                if row is not None:
                    fresh[iid] = (_inputs(row), compute(con, row, now))
    done = []
    with access.write() as con:
        for iid, (inputs, res) in fresh.items():
            row = store.get_item(con, iid)
            if row is not None and _inputs(row) == inputs:
                store.update_item(con, iid, {"impact": res})
                done.append(iid)
    return done


# --- shared pieces ------------------------------------------------------------------------------------------------------
# Sets go to DuckDB as one list parameter joined with unnest, a hash semi-join; list_contains(?, col) would
# compare every row with every element, which the hospital-wide population (millions of rows) can't afford.
IN_LIST = "IN (SELECT unnest(?::VARCHAR[]))"


def payer_ids(con, params: dict) -> list[str] | None:
    """Payers named by params (payer_ids, or payer_name substring and payer_kinds); None when no payer filter is
    asked for."""
    if params.get("payer_ids") is not None:
        return list(params["payer_ids"])
    if not params.get("payer_name") and not params.get("payer_kinds"):
        return None
    if not table_exists(con, "payer"):
        return []
    where, args = [], []
    if params.get("payer_name"):
        where.append("name ILIKE ?")
        args.append(f"%{params['payer_name']}%")
    if params.get("payer_kinds"):
        where.append(f"kind {IN_LIST}")
        args.append(list(params["payer_kinds"]))
    return _list(con, f"SELECT payer_id FROM payer WHERE {' AND '.join(where)}", args)


_CLAIMS_BY_CHARGE = ("SELECT c.claim_id FROM claim c, unnest(from_json(coalesce(c.charge_ids, '[]'), '[\"VARCHAR\"]')) "
                     "AS t(cid) WHERE c.charge_ids IS NOT NULL AND t.cid IN (SELECT id FROM chg)")
_CLAIM_CHARGE = "cw_claim_charge"   # temporary, per connection: every claim's charge ids, read once per counting pass
_PASS: dict[int, dict] = {}        # what a counting pass has read once for all its items, by connection


def _pass_cached(con, key: str, read):
    """read() once per counting pass on this connection (every call reads when no pass is running)."""
    cache = _PASS.get(id(con))
    if cache is None:
        return read()
    if key not in cache:
        cache[key] = read()
    return cache[key]


def _in_pass(con) -> bool:
    return bool(con.execute("SELECT count(*) FROM duckdb_tables() WHERE temporary AND table_name = ?",
                            [_CLAIM_CHARGE]).fetchone()[0])


@contextlib.contextmanager
def counting_pass(con) -> Iterator[None]:
    """Many items counted on one connection: the claims' charge lists are parsed once instead of once per item, and
    reads every item shares (the maternity findings) are made once."""
    made = table_exists(con, "claim")
    if made:
        con.execute(f"CREATE OR REPLACE TEMP TABLE {_CLAIM_CHARGE} AS SELECT c.claim_id, t.cid AS charge_id FROM claim "
                    "c, unnest(from_json(coalesce(c.charge_ids, '[]'), '[\"VARCHAR\"]')) AS t(cid) WHERE c.charge_ids "
                    "IS NOT NULL")
    _PASS[id(con)] = {}
    try:
        yield
    finally:
        _PASS.pop(id(con), None)
        if made:
            con.execute(f"DROP TABLE IF EXISTS temp.{_CLAIM_CHARGE}")


def _claims_sql(con, by_charge: bool = True) -> str:
    """The count of distinct claims for the accounts in `acc` and, with by_charge, the charges in `chg` (CTEs of ids).
    Matching by charge reads every claim's charge list (once per counting pass), so a query whose `chg` is always
    empty leaves it out."""
    if not table_exists(con, "claim"):
        return "NULL"
    union = ""
    if by_charge:
        union = (f" UNION ALL SELECT claim_id FROM temp.{_CLAIM_CHARGE} WHERE charge_id IN (SELECT id FROM chg)"
                 if _in_pass(con) else f" UNION ALL {_CLAIMS_BY_CHARGE}")
    return ("(SELECT count(DISTINCT claim_id) FROM (SELECT claim_id FROM claim WHERE hsp_account_id IN "
            f"(SELECT id FROM acc){union}))")


def claims_for(con, accounts: list[str], charges: list[str]) -> int | None:
    if not table_exists(con, "claim"):
        return None
    if not accounts and not charges:
        return 0
    return con.execute(f"WITH acc AS (SELECT unnest(?::VARCHAR[]) AS id), chg AS (SELECT unnest(?::VARCHAR[]) AS id) "
                       f"SELECT {_claims_sql(con)}", [accounts, charges]).fetchone()[0]


def _encounters_sql(con, day: dt.date, settings: list[str] | None, payers: list[str] | None,
                    templates: list[str] | None = None, min_charges: float | None = None,
                    hospitals: list[str] | None = None) -> tuple[str, list]:
    """SQL for the encounters (csn, hsp_account_id) discharged on or after the day, or still open."""
    where = ["(e.discharge_ts >= ? OR (e.discharge_ts IS NULL AND e.status = 'open'))"]
    args: list = [dt.datetime.combine(day, dt.time())]
    if settings:
        where.append(f"e.setting {IN_LIST}")
        args.append(settings)
    if templates:
        where.append(f"e.template {IN_LIST}")
        args.append(templates)
    if payers is not None:
        where.append(f"e.payer_id {IN_LIST}")
        args.append(payers or ["-"])
    if hospitals is not None:
        where.append(f"e.hospital_id {IN_LIST}")
        args.append(hospitals or ["-"])
    join = ""
    if min_charges is not None and table_exists(con, "hsp_account"):
        join = "JOIN hsp_account a ON a.hsp_account_id = e.hsp_account_id"
        where.append("a.total_charges >= ?")
        args.append(float(min_charges))
    return f"SELECT e.csn, e.hsp_account_id FROM encounter e {join} WHERE {' AND '.join(where)}", args


def _scope_counts(con, enc_sql: str, args: list, charge_day: dt.date | None) -> dict:
    """Encounters (given as SQL), their accounts, their professional charges from charge_day, and the claims of
    either, counted in one query."""
    params = list(args)
    chg = "SELECT NULL::VARCHAR AS id WHERE false"
    if table_exists(con, "pro_charge"):
        chg = "SELECT charge_id AS id FROM pro_charge WHERE csn IN (SELECT csn FROM enc)"
        if charge_day:
            chg += " AND dos >= ?"
            params.append(charge_day)
    row = con.execute(f"WITH enc AS ({enc_sql}), acc AS (SELECT DISTINCT hsp_account_id AS id FROM enc WHERE "
                      f"hsp_account_id IS NOT NULL), chg AS ({chg}) SELECT (SELECT count(*) FROM enc), "
                      f"(SELECT count(*) FROM acc), (SELECT count(*) FROM chg), {_claims_sql(con)}", params).fetchone()
    return {"encounters": row[0], "accounts": row[1], "charges": row[2], "claims": row[3]}


def _charges_for(con, csns: list[str], day: dt.date | None = None) -> list[str]:
    if not csns or not table_exists(con, "pro_charge"):
        return []
    if day:
        return _list(con, f"SELECT charge_id FROM pro_charge WHERE csn {IN_LIST} AND dos >= ?", [csns, day])
    return _list(con, f"SELECT charge_id FROM pro_charge WHERE csn {IN_LIST}", [csns])


# --- calculators --------------------------------------------------------------------------------------------------------
@calculator("module_scope", needs=("encounter",))
def module_scope(con, item: dict, params: dict) -> dict:
    """Encounters in the settings of the change's modules with a discharge on or after its date, or still open."""
    day = item_date(item, params)
    if day is None:
        return {"status": "not_applicable", "note": "The change has no date yet, so nothing can be counted."}
    modules = params.get("modules") or item.get("modules") or []
    settings: list[str] | None = []
    for m in modules:
        s = MODULE_SETTINGS.get(m, None)
        if s is None:
            settings = None
            break
        settings += s
    settings = sorted(set(settings)) if settings is not None else None
    sql, args = _encounters_sql(con, day, settings, payer_ids(con, params))
    where = "every setting" if not settings else ", ".join(s.replace("_", " ") for s in settings)
    who = _payer_words(params)
    return {"counts": _scope_counts(con, sql, args, day),
            "basis": f"Encounters{f' for {who}' if who else ''} in {where} with a discharge on or after "
                     f"{long_date(day)} or still open, and their claims."}


@calculator("payer_window", needs=("encounter",))
def payer_window(con, item: dict, params: dict) -> dict:
    day = item_date(item, params)
    if day is None:
        return {"status": "not_applicable", "note": "The change has no date yet, so nothing can be counted."}
    sql, args = _encounters_sql(con, day, params.get("settings"), payer_ids(con, params), params.get("templates"),
                                params.get("min_charges"))
    who = _payer_words(params) or "every payer"
    return {"counts": _scope_counts(con, sql, args, day),
            "basis": f"Encounters for {who} with a discharge on or after {long_date(day)} or still open, and their "
                     f"claims."}


_NO_IDS = "SELECT NULL::VARCHAR AS id WHERE false"


CODE_CHANGE = dt.date(2027, 1, 1)      # the day the global maternity codes end


@calculator("maternity_cpt_2027", needs=("ob_episode",))
def maternity_cpt_2027(con, item: dict, params: dict) -> dict:
    """What the population says about the end of the global maternity codes: the 2026 prenatal visits that must be
    billed one date at a time (P0's maternity_2027 findings: posted now, and the rest as the visits happen), the
    episodes open on 1 January, and the deliveries from then that bill under the new codes. Posted and forecast
    dollars are separate blocks with their own receipts (by hospital and payer); each finding counts once. A later
    cutover (the end of the enforcement discretion) counts only the episodes still open when it passes."""
    cutover = parse_date(params.get("cutover")) or CODE_CHANGE
    payers = payer_ids(con, params)
    if payers is not None and not table_exists(con, "patient"):
        return {"status": "pending_engines", "needs": ["patient"],
                "note": "Counts for one payer appear once patients are loaded."}
    pat, args = "", [cutover]
    if payers is not None:
        pat = f" AND ep.pat_id IN (SELECT pat_id FROM patient WHERE payer_id {IN_LIST})"
        args.append(payers or ["-"])
    ep = con.execute(f"SELECT count(*), count(*) FILTER (WHERE ep.edd >= ?) FROM ob_episode ep WHERE ep.status = 'open'"
                     f"{pat}", args).fetchone()
    who = _payer_words(params)
    if cutover != CODE_CHANGE:
        return {"counts": {"episodes": ep[1]},
                "basis": f"Open maternity episodes{f' for {who}' if who else ''} due on or after {long_date(cutover)}, "
                         f"which would still be open when it passes ({ep[1]:,}).",
                "note": f"The 2026 prenatal visits billed one date at a time belong to the {long_date(CODE_CHANGE)} "
                        f"change and are counted there."}
    counts: dict = {"episodes": ep[0], "expected_deliveries": ep[1]}
    out: dict = {"counts": counts, "split": {"billed_so_far": ["findings", "visits_posted"],
                                             "projected": ["visits_forecast", "expected_deliveries"]}}
    groups = None
    if table_exists(con, "finding") and table_exists(con, "encounter"):
        groups = [g for g in _maternity_groups(con) if payers is None or g[1] in payers]
    if groups is not None:
        posted = [{"id": f"{h}/{p}", "hospital_id": h, "payer_id": p, "amount": round(d, 2), "count": n}
                  for h, p, n, d, _, _, _, _, _ in groups]
        later = [{"id": f"{h}/{p}", "hospital_id": h, "payer_id": p, "amount": round(f, 2), "count": nf}
                 for h, p, _, _, nf, f, _, _, _ in groups if nf]
        total, ahead = round(sum(r["amount"] for r in posted), 2), round(sum(r["amount"] for r in later), 2)
        n, visits, upcoming, resolved = (sum(g[2] for g in groups), sum(g[6] for g in groups),
                                         sum(g[7] for g in groups), sum(g[8] for g in groups))
        counts.update({"findings": n, "visits_posted": visits, "visits_forecast": upcoming})
        out.update({"dollars": total, "count": n, "receipts": posted,
                    "forecast": {"dollars": ahead, "count": sum(r["count"] for r in later), "receipts": later,
                                 "basis": f"The rest of the 2026 prenatal visits ({upcoming:,}), billable one date "
                                          f"at a time as they happen."}})
        out["basis"] = (f"Prenatal visits in 2026 for pregnancies{f' covered by {who}' if who else ''} that deliver on "
                        f"or after {long_date(cutover)} must be billed one date at a time before the global codes end. "
                        f"${total:,.2f} is billable now for the {visits:,} visits that have happened ({n:,} episodes); "
                        f"${ahead:,.2f} more comes as the remaining {upcoming:,} visits happen, and the two stay apart. "
                        f"{ep[0]:,} episodes are open today, and {ep[1]:,} of them are due on or after "
                        f"{long_date(cutover)}, so they cross it and bill under the new codes.")
    else:
        out["basis"] = (f"Maternity episodes{f' for {who}' if who else ''} open today ({ep[0]:,}), and the {ep[1]:,} "
                        f"due on or after {long_date(cutover)}, which cross it and bill under the new codes.")
        out["note"] = "The visit dollars appear once the billing findings are built."
    return out


def _maternity_groups(con) -> list[tuple]:
    """The maternity_2027 findings by hospital and payer: (hospital, payer, findings, posted, findings with a
    forecast, forecast, visits posted, visits to come, resolved). Read once per counting pass."""
    def read():
        return con.execute("""
            WITH m AS (SELECT csn, status, dollars_delta, detail FROM finding
                       WHERE json_extract_string(detail, '$.condition') = 'maternity_2027'),
                 x AS (SELECT csn, status, coalesce(dollars_delta, 0) AS posted,
                              coalesce(TRY_CAST(json_extract_string(detail, '$.forecast.amount') AS DOUBLE), 0) AS fc,
                              coalesce(json_array_length(detail, '$.lines'), 0) AS visits,
                              coalesce(json_array_length(detail, '$.forecast.lines'), 0) AS later FROM m)
            SELECT e.hospital_id, e.payer_id, count(*), sum(x.posted), count(*) FILTER (WHERE x.fc <> 0), sum(x.fc),
                   sum(x.visits), sum(x.later), count(*) FILTER (WHERE x.status = 'resolved')
            FROM x JOIN encounter e ON e.csn = x.csn GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()
    return _pass_cached(con, "maternity_groups", read)


@calculator("icd10_code_changes", needs=("account_dx", "hsp_account", "version", "ref_code_change"))
def icd10_code_changes(con, item: dict, params: dict) -> dict:
    """Diagnoses after the date that use a code the update deletes, or a code that the update splits."""
    day = parse_date(params.get("effective")) or parse_date(item.get("effective_on"))
    versions = _list(con, "SELECT version_id FROM version WHERE family = 'icd10cm' AND valid_from = ?", [day])
    if not versions:
        return {"status": "pending_engines", "needs": ["version"],
                "note": f"The ICD-10-CM release for {long_date(day)} isn't loaded yet."}
    deleted = _list(con, "SELECT DISTINCT code FROM ref_code_change WHERE family = 'icd10cm' AND action = 'delete' "
                         f"AND version_id {IN_LIST}", [versions])
    added = _list(con, "SELECT DISTINCT code FROM ref_code_change WHERE family = 'icd10cm' AND action = 'add' "
                       f"AND version_id {IN_LIST}", [versions])
    split = {a[:k] for a in added for k in range(3, len(a))}
    row = con.execute("WITH hit AS (SELECT DISTINCT d.hsp_account_id, d.code FROM account_dx d JOIN hsp_account a "
                      "USING (hsp_account_id) WHERE (a.discharge_date >= ? OR a.discharge_date IS NULL) AND "
                      f"d.code {IN_LIST}), acc AS (SELECT DISTINCT hsp_account_id AS id FROM hit), chg AS ({_NO_IDS}) "
                      f"SELECT (SELECT count(*) FROM acc), (SELECT count(*) FROM hit), {_claims_sql(con, False)}",
                      [day, sorted(set(deleted) | split)]).fetchone()
    return {"counts": {"accounts": row[0], "diagnoses": row[1], "deleted_codes": len(deleted),
                       "added_codes": len(added), "claims": row[2]},
            "basis": f"Accounts discharged on or after {long_date(day)}, or still open, with a diagnosis code the "
                     f"update deletes or splits into new codes."}


@calculator("drg_weight_change", needs=("account_drg", "hsp_account"))
def drg_weight_change(con, item: dict, params: dict) -> dict:
    """The October correction's accounts, claims and dollars: the engines' one shared function, which reuses the
    stored reprices (ccc.reconcile.impact.correction_impact). Without the engines, the accounts in the window."""
    shared = engine_function(SHARED["drg_weight_change"])
    if shared is not None:
        out = dict(shared(con, params))
        out.pop("source", None)                  # a function's name, never shown
        if not out.get("basis") or KEYISH.search(out["basis"]):   # the rules view's words, unless they name keys
            out["basis"] = _correction_basis(out, params)
        return out
    lo = parse_date(params.get("window_from")) or parse_date(item.get("effective_on"))
    hi = parse_date(params.get("window_to")) or lo
    row = con.execute("WITH acc AS (SELECT DISTINCT a.hsp_account_id AS id FROM hsp_account a JOIN account_drg g "
                      "USING (hsp_account_id) WHERE g.kind = 'billed' AND a.discharge_date BETWEEN ? AND ?), "
                      f"chg AS ({_NO_IDS}) SELECT (SELECT count(*) FROM acc), {_claims_sql(con, False)}",
                      [lo, hi]).fetchone()
    return {"counts": {"accounts": row[0], "claims": row[1]},
            "basis": f"Accounts discharged from {long_date(lo)} to {long_date(hi)} and priced with the weights in use "
                     f"before the correction reached this system.",
            "note": "The dollar figures aren't loaded, so these are the accounts in the window without dollars."}


def _release_words(version_id: str | None) -> str:
    v = (version_id or "").upper()
    if re.search(r"-CN\d*$", v):
        return f"the correction notice ({v})"
    if re.search(r"-FR?$", v):
        return f"the final rule ({v.removesuffix('R')})"
    return version_id or "the earlier release"


def _correction_basis(out: dict, params: dict) -> str:
    """The shared correction figure's basis in words (its own names the pricing releases by their keys)."""
    w = out.get("window") or {}
    lo, hi, dep = (parse_date(w.get(k)) for k in ("from", "to", "deployed_on"))
    old, new = _release_words(params.get("from_version")), _release_words(params.get("to_version"))
    when = f"Accounts discharged from {long_date(lo)} to {long_date(hi)}" if lo and hi else "Accounts"
    reached = f", before the correction reached this system on {long_date(dep)}," if dep else ""
    return (f"{when}{reached} priced with the weights and rates of {old} and again with those of {new}; the "
            f"difference is the correction's effect.")


@calculator("quality_measure", needs=("ob_delivery",))
def quality_measure(con, item: dict, params: dict) -> dict:
    lo = parse_date(params.get("period_from")) or parse_date(item.get("effective_on"))
    hi = parse_date(params.get("period_to")) or (lo + dt.timedelta(days=365) if lo else None)
    expected_n = 0
    if table_exists(con, "ob_episode"):
        expected_n = con.execute("SELECT count(*) FROM ob_episode WHERE status = 'open' AND edd >= ? AND edd < ?",
                                 [lo, hi]).fetchone()[0]
    acc = ("SELECT DISTINCT hsp_account_id AS id FROM encounter WHERE csn IN (SELECT csn FROM del) AND hsp_account_id "
           "IS NOT NULL" if table_exists(con, "encounter") else _NO_IDS)
    row = con.execute("WITH del AS (SELECT csn FROM ob_delivery WHERE delivery_ts >= ? AND delivery_ts < ?), "
                      f"acc AS ({acc}), chg AS ({_NO_IDS}) SELECT (SELECT count(*) FROM del), "
                      f"{_claims_sql(con, False)}",
                      [dt.datetime.combine(lo, dt.time()), dt.datetime.combine(hi, dt.time())]).fetchone()
    return {"counts": {"deliveries": row[0], "expected_deliveries": expected_n, "claims": row[1]},
            "basis": f"Deliveries from {long_date(lo)} to {long_date(hi - dt.timedelta(days=1))} (the "
                     f"{params.get('measure', 'measure')} population before exclusions) and open episodes due in that "
                     f"period."}


@calculator("code_terminated", needs=("pro_charge",))
def code_terminated(con, item: dict, params: dict) -> dict:
    codes = list(params.get("codes") or [])
    last = parse_date(params.get("last_day")) or (parse_date(item.get("effective_on")) - dt.timedelta(days=1))
    row = con.execute(f"WITH chg AS (SELECT charge_id AS id FROM pro_charge WHERE code {IN_LIST} AND dos > ?), "
                      f"acc AS ({_NO_IDS}) SELECT (SELECT count(*) FROM chg), (SELECT count(*) FROM pro_charge WHERE "
                      f"code {IN_LIST} AND dos BETWEEN ? AND ?), {_claims_sql(con)}",
                      [codes, last, codes, last - dt.timedelta(days=90), last]).fetchone()
    return {"counts": {"charges_after_end": row[0], "charges_last_90_days": row[1], "claims": row[2]},
            "basis": f"Professional charges with {', '.join(codes)} on visits after {long_date(last)}, which the code "
                     f"no longer covers, and in the 90 days before, for scale."}


@calculator("hcc_unmapped", needs=("account_dx", "hsp_account", "version", "ref_code_change"))
def hcc_unmapped(con, item: dict, params: dict) -> dict:
    day = parse_date(params.get("from")) or dt.date(2026, 10, 1)
    versions = _list(con, "SELECT version_id FROM version WHERE family = 'icd10cm' AND valid_from = ?", [day])
    added = _list(con, "SELECT DISTINCT code FROM ref_code_change WHERE family = 'icd10cm' AND action = 'add' "
                       f"AND version_id {IN_LIST}", [versions]) if versions else []
    if not added:
        return {"status": "pending_engines", "needs": ["ref_code_change"],
                "note": f"The codes added on {long_date(day)} aren't loaded yet."}
    payers = payer_ids(con, {"payer_kinds": ["medicare_advantage"]}) or ["-"]
    args: list = [day, added, payers]
    chg = _NO_IDS
    if table_exists(con, "pro_charge") and table_exists(con, "encounter"):
        chg = ("SELECT DISTINCT p.charge_id AS id FROM pro_charge p, unnest(from_json(coalesce(p.dx, '[]'), "
               f"'[\"VARCHAR\"]')) AS t(code) WHERE p.dos >= ? AND t.code {IN_LIST} AND p.csn IN (SELECT csn FROM "
               f"encounter WHERE payer_id {IN_LIST})")
        args += [day, added, payers]
    row = con.execute("WITH acc AS (SELECT DISTINCT a.hsp_account_id AS id FROM account_dx d JOIN hsp_account a USING "
                      f"(hsp_account_id) WHERE a.discharge_date >= ? AND d.code {IN_LIST} AND a.payer_id {IN_LIST}), "
                      f"chg AS ({chg}) SELECT (SELECT count(*) FROM acc), (SELECT count(*) FROM chg), "
                      f"{_claims_sql(con)}", args).fetchone()
    return {"counts": {"accounts": row[0], "charges": row[1], "unmapped_codes": len(added), "claims": row[2]},
            "basis": f"Medicare Advantage accounts and professional charges from {long_date(day)} with a diagnosis "
                     f"code added that day, which the PY2027 initial mapping doesn't map to an HCC."}


def _paid_under_opps(ccn: str) -> bool:
    """CMS provider numbers 1300 to 1399 (after the state code) are critical access hospitals, paid on cost."""
    tail = str(ccn).zfill(6)[2:]
    return not (tail.isdigit() and 1300 <= int(tail) <= 1399)


@calculator("opps_remedy", needs=("encounter", "ref_opps_remedy"))
def opps_remedy(con, item: dict, params: dict) -> dict:
    """Medicare outpatient encounters from the date at the system's hospitals on the year's Addendum R."""
    year = int(params.get("year") or (item_date(item, params) or dt.date.today()).year)
    day = item_date(item, params) or dt.date(year, 1, 1)
    rows = con.execute("SELECT DISTINCT ccn, ratio FROM ref_opps_remedy WHERE version_id = ?",
                       [params.get("version_id") or f"opps-cy{year}"]).fetchall()
    if not rows:
        return {"status": "pending_engines", "needs": ["ref_opps_remedy"],
                "note": f"Addendum R for CY{year} isn't loaded yet."}
    from ccc import profile  # noqa: PLC0415

    listed, ratio = {str(r[0]).zfill(6) for r in rows}, rows[0][1]
    opps = [h for h in profile.hospitals() if h.get("ccn") and _paid_under_opps(h["ccn"])]
    on = [h for h in opps if str(h["ccn"]).zfill(6) in listed]
    medicare = payer_ids(con, {"payer_kinds": ["medicare"]})
    hospital_ids = [h["hospital_id"] for h in on]
    sql, args = _encounters_sql(con, day, MODULE_SETTINGS["outpatient"], medicare, hospitals=hospital_ids)
    row = con.execute(f"WITH enc AS ({sql}), acc AS (SELECT DISTINCT hsp_account_id AS id FROM enc WHERE "
                      f"hsp_account_id IS NOT NULL), chg AS ({_NO_IDS}) SELECT (SELECT count(*) FROM enc), "
                      f"(SELECT count(*) FROM acc), {_claims_sql(con, False)}", args).fetchone()
    start = dt.datetime.combine(day, dt.time())
    before = con.execute(f"SELECT count(*) FROM encounter e WHERE e.discharge_ts >= ? AND e.discharge_ts < ? AND "
                         f"e.setting {IN_LIST} AND e.hospital_id {IN_LIST} AND e.payer_id {IN_LIST}",
                         [start - dt.timedelta(days=90), start, MODULE_SETTINGS["outpatient"], hospital_ids or ["-"],
                          medicare or ["-"]]).fetchone()[0]
    off = [h.get("short") or h["name"] for h in opps if h not in on]
    named = ", ".join(off[:-1]) + f" and {off[-1]}" if len(off) > 1 else "".join(off)
    return {"counts": {"encounters": row[0], "accounts": row[1], "claims": row[2], "encounters_90_days_before": before},
            "ratio": ratio, "hospitals_on_list": len(on), "hospitals_paid_under_opps": len(opps),
            "hospitals_off_list": off,
            "basis": f"Medicare outpatient surgery, emergency and observation encounters from {long_date(day)} at the "
                     f"{len(on)} of the system's {len(opps)} hospitals paid under the OPPS that are on Addendum R, "
                     f"where non-drug payments are multiplied by {ratio:g}, their claims, and the same encounters in "
                     f"the 90 days before, for scale"
                     + (f"; {named} {'is' if len(off) == 1 else 'are'}n't on the list." if off else ".")}
