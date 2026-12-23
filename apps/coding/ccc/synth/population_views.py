"""Data for the gap river, headlines, module pages and the encounter list (SPEC 5.2 shapes), read from the tables.

Every total sits beside its receipts and equals their sum exactly (tools/reconcile_check.py): sums are taken in
integer cents and each total is the sum of its rounded receipts. Findings from every writer count (the population's
and the engines' on the reference cases): the views read `finding` joined to `encounter`, nothing population-only.

The river (measure count, dollars or quality):
- Settings: inpatient, observation, emergency, outpatient_surgery, clinic, births (deliveries, newborns and prenatal
  visits together). The flow runs setting -> evidence -> documented -> coded -> reported, and each leak branches off
  at its stage: no_doc and the open queries at evidence; not_coded (with HCC gaps) and vague at documented;
  unsupported, invalid (date, setting, edits, sequencing), level, status, poa and mismatch at coded.
- count: encounters, each counted once at its first leak in that order (encounters without a finding reach
  reported). dollars: each finding's dollars_delta as a magnitude, its share of its account's one net repricing (the
  findings never offset each other; see population_finance._allocate), or its fee schedule or payer difference; an
  encounter flows in at its as-billed payment plus those magnitudes and reaches reported with the payment its billing
  and evidence agree on. A query carries no dollars: its value is the conditional if_answered scenario, shown apart
  (the no_doc node's `if_answered` block, a closing conditional part of the headline and the module pages' KPI) and
  never summed into a node, a gate or a total. quality: each finding's quality points; an encounter carries one
  record of its own plus its findings' points, so `reported` is the encounter count and `with_quality_findings` the
  encounters whose findings move at least one measure entry.
Findings count while open or in progress. Percent values are in percent units (13.7 means 13.7%). Payer denials
(module denials) come after billing, so the system river and headline leave them out; module=denials shows them,
with the share the record supports appealing.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
from collections import defaultdict

from ccc import db
from ccc.synth import population_rates as RT

MODULES = ["inpatient", "denials", "quality", "status", "emergency", "profee", "outpatient", "hcc", "births",
           "crossrecord"]
SETTINGS = [("inpatient", "Inpatient"), ("observation", "Observation"), ("emergency", "Emergency"),
            ("outpatient_surgery", "Outpatient surgery"), ("clinic", "Clinic"), ("births", "Births")]
LEAKS = [  # id, label, stage parent, finding types
    ("no_doc", "No provider documentation", "evidence", ["missing_documentation", "query_open"]),
    ("not_coded", "Documented, not coded", "documented", ["documented_not_coded", "hcc_gap"]),
    ("vague", "Too vague", "documented", ["too_vague"]),
    ("unsupported", "Coded without support", "coded", ["coded_unsupported"]),
    ("invalid", "Invalid for the date or setting", "coded", ["invalid_for_date", "invalid_for_setting", "edit_failure",
                                                            "sequencing"]),
    ("level", "Level", "coded", ["level"]),
    ("status", "Patient status", "coded", ["status"]),
    ("poa", "Wrong POA", "coded", ["poa"]),
    ("mismatch", "Record mismatch", "coded", ["record_mismatch"]),
]
LEAK_OF = {t: lid for lid, _, _, types in LEAKS for t in types}
LEAK_RANK = {lid: i for i, (lid, *_rest) in enumerate(LEAKS)}
MODULE_SCOPE = {
    "inpatient": ["inpatient"], "quality": ["inpatient", "births"], "status": ["inpatient", "observation"],
    "emergency": ["emergency", "observation"], "profee": ["inpatient", "observation", "emergency", "outpatient_surgery", "clinic", "births"],
    "outpatient": ["outpatient_surgery", "emergency", "observation"], "hcc": ["clinic"], "births": ["births"],
    "denials": [s for s, _ in SETTINGS], "crossrecord": [s for s, _ in SETTINGS],
}
TITLES = {
    "inpatient": "Inpatient DRG and clinical validation", "denials": "Denials and audit defense",
    "quality": "Quality coding", "status": "Patient status", "emergency": "Emergency levels",
    "profee": "Professional fees", "outpatient": "Outpatient and surgery claims", "hcc": "Risk adjustment",
    "births": "Births", "crossrecord": "Cross-record consistency", None: "System",
}
SIMULATED = "Simulated"
PAYER_MODULE = "denials"   # payer actions after billing: their own river and headline, outside the system's
_cache: dict = {}
_lock = threading.Lock()


# --- helpers -----------------------------------------------------------------------------------------------------------
def _stamp() -> tuple:
    p = db.current_path()
    out = [str(p)]
    for f in (p, p.with_name(p.name + ".wal")):
        try:
            st = f.stat()
            out += [st.st_mtime_ns, st.st_size]
        except OSError:
            out += [None, None]
    return tuple(out)


def cached(key: tuple, fn):
    k = (key, _stamp())
    with _lock:
        if k in _cache:
            return _cache[k]
    value = fn()
    with _lock:
        if len(_cache) > 64:
            _cache.clear()
        _cache[k] = value
    return value


def cents(x) -> int:
    return int(round(float(x or 0) * 100))


def dollars(c: int) -> float:
    return round(c / 100.0, 2)


def block(receipts: list[dict], unit: str = "amount") -> dict:
    """A total beside its receipts. unit amount: receipts carry cents-exact amounts; count: integer counts."""
    if unit == "amount":
        rs = [{**r, "amount": dollars(r.pop("_c"))} if "_c" in r else r for r in receipts]
        total = dollars(sum(cents(r["amount"]) for r in rs))
        return {"amount": total, "receipts": rs}
    total = int(sum(int(r["count"]) for r in receipts))
    return {"count": total, "receipts": receipts}


def number(key: str, value, fmt: str, receipts: list[dict], tone: str = "ink", unit: str = "amount", **extra) -> dict:
    """A headline number part: a stable key (open, up, down, ...), value, format, tone and receipts, with `total` equal
    to the receipts' sum."""
    if unit == "amount":
        total = dollars(sum(cents(r["amount"]) for r in receipts))
    else:
        total = int(sum(int(r["count"]) for r in receipts))
    return {"key": key, "value": total if value is None else value, "format": fmt, "tone": tone, "total": total,
            "receipts": receipts, **extra}


def text(s: str) -> dict:
    return {"text": s}


def _columns(con, table: str) -> set:
    try:
        return {r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()}
    except Exception:  # noqa: BLE001
        return set()


def _have(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [table]).fetchone()[0])


def _filters(params: dict) -> dict:
    out = {}
    for k in ("hospital", "module", "payer", "from", "to", "setting", "type", "status", "q", "direction",
              "service_line", "condition", "case"):
        v = params.get(k)
        if v not in (None, ""):
            out[k] = str(v)
    return out


def _enc_where(f: dict, alias: str = "e") -> tuple[str, list]:
    w, p = [], []
    if f.get("hospital"):
        w.append(f"{alias}.hospital_id = ?")
        p.append(f["hospital"])
    if f.get("payer"):
        w.append(f"{alias}.payer_id = ?")
        p.append(f["payer"])
    if f.get("from"):
        w.append(f"CAST(coalesce({alias}.discharge_ts, {alias}.admit_ts) AS DATE) >= ?")
        p.append(f["from"][:10])
    if f.get("to"):
        w.append(f"CAST(coalesce({alias}.discharge_ts, {alias}.admit_ts) AS DATE) <= ?")
        p.append(f["to"][:10])
    if f.get("service_line"):
        w.append(f"{alias}.service_line = ?")
        p.append(f["service_line"])
    return (" AND ".join(w) or "TRUE"), p


SETTING_GROUP = ("CASE WHEN e.setting IN ('obstetric_inpatient', 'newborn') OR coalesce(e.template, '') = 'births' "
                 "THEN 'births' ELSE e.setting END")
LEAK_CASE = "CASE " + " ".join(f"WHEN f.type IN ({', '.join(repr(t) for t in types)}) THEN '{lid}'"
                               for lid, _, _, types in LEAKS) + " ELSE 'mismatch' END"
CONDITION_PREFIXES = [("A40", "sepsis"), ("A41", "sepsis"), ("R652", "sepsis"), ("J96", "respiratory_failure"),
                      ("G934", "encephalopathy"), ("E43", "malnutrition"), ("E44", "malnutrition"),
                      ("N17", "kidney_injury"), ("I42", "cardiomyopathy"), ("D62", "blood_loss_anemia"),
                      ("I50", "heart_failure"), ("O72", "postpartum_hemorrhage"), ("O14", "preeclampsia"),
                      ("992", "em_level"), ("Z38", "newborn_record"), ("J18", "pneumonia")]


def _condition_sql(cols: set) -> str:
    parts = []
    if "detail" in cols:
        parts.append("json_extract_string(f.detail, '$.condition')")
    parts.append("json_extract_string(f.quality, '$.condition')")
    code = "coalesce(f.code_to, f.code_from, '')"
    mapping = "CASE " + " ".join(f"WHEN starts_with({code}, '{p}') THEN '{c}'" for p, c in CONDITION_PREFIXES) + \
        " ELSE f.type END"
    return f"coalesce({', '.join(parts)}, {mapping})"


# A query's conditional value in cents: the population stores detail.if_answered as a number, the engines (reference
# cases) as an object with the delta. Only queries carry one.
IF_ANSWERED_SQL = (f"CASE WHEN f.type IN ({', '.join(repr(t) for t in LEAKS[0][3])}) THEN CAST(round(coalesce("
                   "TRY_CAST(json_extract(f.detail, '$.if_answered') AS DOUBLE), "
                   "TRY_CAST(json_extract(f.detail, '$.if_answered.delta') AS DOUBLE), 0) * 100) AS BIGINT) ELSE 0 END")
IF_ANSWERED_NOTE = ("Conditional on each provider's answer: the price with the queried codes added. It isn't added to "
                    "missed dollars or to any gate.")


def base_findings(con, f: dict) -> str:
    """SQL for the open findings joined to their encounters, filtered (used as a CTE named ff)."""
    cols = _columns(con, "finding")
    return f"""
        SELECT f.finding_id, f.csn, f.module, f.type, f.record, f.direction, f.status, f.summary, f.code_from,
               f.code_to, f.confidence, f.created_ts,
               CAST(round(coalesce(f.dollars_delta, 0) * 100) AS BIGINT) AS dc,
               CAST(round(coalesce({'f.dollars_at_risk' if 'dollars_at_risk' in cols else 'NULL'}, 0) * 100) AS BIGINT) AS rc,
               coalesce(TRY_CAST(json_extract(f.quality, '$.points') AS INTEGER), 0) AS qp,
               coalesce(TRY_CAST(json_extract(f.paths, '$.appeal') AS BOOLEAN), false) AS appeal,
               {IF_ANSWERED_SQL if 'detail' in cols else '0'} AS ia,
               {"CAST(round(coalesce(TRY_CAST(json_extract(f.detail, '$.risk_adjustment.amount') AS DOUBLE), 0) * 100) "
                "AS BIGINT)" if 'detail' in cols else '0'} AS ra,
               {"CAST(round(coalesce(TRY_CAST(json_extract(f.detail, '$.forecast.amount') AS DOUBLE), 0) * 100) AS BIGINT)"
                if 'detail' in cols else '0'} AS fc,
               {LEAK_CASE} AS leak, {_condition_sql(cols)} AS condition,
               e.hospital_id, e.payer_id, e.service_line, e.setting, {SETTING_GROUP} AS sg, e.chart_level, e.case_id,
               coalesce(e.discharge_ts, e.admit_ts) AS ts
        FROM finding f JOIN encounter e ON e.csn = f.csn
        WHERE f.status IN ('open', 'in_progress')"""


# --- the river --------------------------------------------------------------------------------------------------------
def river(params: dict) -> dict:
    f = _filters(params)
    measure = params.get("measure") or "dollars"
    if measure not in ("count", "dollars", "quality"):
        raise ValueError("measure must be count, dollars or quality")
    data = cached(("river", tuple(sorted(f.items()))), lambda: _river_data(f))
    return _river_payload(data, measure, f)


def _river_data(f: dict) -> dict:
    module = f.get("module")
    scope = [s for s, _ in SETTINGS]
    ew, ep = _enc_where(f)
    with db.reader() as con:
        if module:  # every setting the module has findings in, so its river total equals its page's totals
            found = {r[0] for r in con.execute(f"""
                SELECT DISTINCT {SETTING_GROUP} FROM finding f JOIN encounter e ON e.csn = f.csn
                WHERE f.module = ? AND f.status IN ('open', 'in_progress')""", [module]).fetchall()}
            scope = [s for s in scope if s in found] or MODULE_SCOPE.get(module, scope)
        value_join = "LEFT JOIN pop_value v ON v.csn = e.csn" if _have(con, "pop_value") else ""
        value_col = "coalesce(v.expected, d.price, 0)" if value_join else "coalesce(d.price, 0)"
        mw = "AND ff.module = ?" if module else f"AND ff.module <> '{PAYER_MODULE}'"
        mp = [module] if module else []
        enc_sql = f"""
            SELECT e.csn, e.hospital_id, {SETTING_GROUP} AS sg,
                   CAST(round({value_col} * 100) AS BIGINT) AS base_c
            FROM encounter e {value_join}
            LEFT JOIN (SELECT hsp_account_id, max(price) AS price FROM account_drg WHERE kind = 'billed' GROUP BY 1) d
                   ON d.hsp_account_id = e.hsp_account_id
            WHERE {ew} AND {SETTING_GROUP} IN (SELECT unnest(?))"""
        # Per encounter: its setting, base payment, its findings' magnitudes, negative sum and points, first leak.
        sql = f"""
            WITH enc AS ({enc_sql}),
                 ff AS ({base_findings(con, f)}),
                 fe AS (SELECT ff.* FROM ff JOIN enc USING (csn) WHERE TRUE {mw}),
                 per AS (SELECT csn, sum(abs(dc)) AS mag, sum(CASE WHEN dc < 0 THEN -dc ELSE 0 END) AS neg,
                                sum(qp) AS pts, bool_or(qp <> 0) AS q_moves,
                                arg_min(leak, CASE leak {' '.join(f"WHEN '{lid}' THEN {r}" for lid, r in LEAK_RANK.items())} END) AS first_leak,
                                sum(CASE WHEN leak = 'level' THEN dc ELSE 0 END) AS level_net,
                                sum(CASE WHEN leak = 'status' THEN dc ELSE 0 END) AS status_net
                         FROM fe GROUP BY csn)
            SELECT enc.sg, enc.hospital_id, count(*) AS n,
                   count(per.csn) AS n_found,
                   sum(greatest(enc.base_c - coalesce(per.neg, 0), 0)) AS reported_c,
                   sum(coalesce(per.mag, 0)) AS mag_c, sum(coalesce(per.pts, 0)) AS pts,
                   per.first_leak, sum(CASE WHEN per.level_net > 0 THEN 1 ELSE 0 END) AS level_up,
                   sum(CASE WHEN per.status_net > 0 THEN 1 ELSE 0 END) AS status_up,
                   count(*) FILTER (WHERE per.q_moves) AS n_quality
            FROM enc LEFT JOIN per USING (csn)
            GROUP BY enc.sg, enc.hospital_id, per.first_leak"""
        flow = con.execute(sql, ep + [scope] + mp).fetchall()
        leak_sql = f"""
            WITH enc AS ({enc_sql}), ff AS ({base_findings(con, f)})
            SELECT ff.leak, ff.sg, ff.hospital_id, ff.direction,
                   sum(abs(ff.dc)) AS mag, sum(CASE WHEN ff.dc > 0 THEN ff.dc ELSE 0 END) AS up_c,
                   sum(CASE WHEN ff.dc < 0 THEN -ff.dc ELSE 0 END) AS down_c, sum(ff.qp) AS pts, count(*) AS n,
                   sum(abs(ff.rc)) AS risk_c, list(DISTINCT ff.type) AS types,
                   sum(CASE WHEN ff.appeal AND ff.dc < 0 THEN -ff.dc ELSE 0 END) AS appeal_c,
                   sum(ff.ia) AS ia_c, count(*) FILTER (WHERE ff.ia <> 0) AS n_ia
            FROM ff JOIN enc USING (csn) WHERE TRUE {mw}
            GROUP BY ALL"""
        leaks = con.execute(leak_sql, ep + [scope] + mp).fetchall()
        top_sql = f"""
            WITH enc AS ({enc_sql}), ff AS ({base_findings(con, f)}),
                 fe AS (SELECT ff.* FROM ff JOIN enc USING (csn) WHERE TRUE {mw})
            SELECT leak, csn, any_value(case_id) AS case_id, any_value(hospital_id) AS hospital_id,
                   any_value(sg) AS sg, bool_or(chart_level) AS chart, sum(abs(dc)) AS mag, sum(dc) AS net,
                   sum(qp) AS pts, arg_max(summary, abs(dc)) AS summary,
                   row_number() OVER (PARTITION BY leak ORDER BY bool_or(coalesce(chart_level, false)) DESC,
                                      sum(abs(dc)) DESC, csn) AS rk
            FROM fe GROUP BY leak, csn QUALIFY rk <= 10"""
        top = con.execute(top_sql, ep + [scope] + mp).fetchall()
        asof = _correction(con, f)
    return {"flow": flow, "leaks": leaks, "top": top, "scope": scope, "as_of": asof}


def _correction(con, f: dict) -> dict:
    """The FY2027 correction notice's accounts from ccc.reconcile.impact.fy2027_correction, the one function every
    screen uses (eligibility, the FR and CN release components, the amounts), filtered like the river and with daily
    receipts in exact cents."""
    try:
        from ccc.reconcile import impact

        r = impact.fy2027_correction(con)
    except Exception as e:  # noqa: BLE001 - the river still answers without the block
        return {"amount": 0.0, "count": 0, "receipts": [], "claims": [], "note": f"correction unavailable: {e}"}
    rows = []
    for a in r.get("accounts") or []:
        d = str(a["discharge_date"])[:10]
        if (f.get("hospital") and a["hospital_id"] != f["hospital"]) or (f.get("payer") and a["payer_id"] != f["payer"]) \
                or (f.get("from") and d < f["from"][:10]) or (f.get("to") and d > f["to"][:10]):
            continue
        rows.append(a)
    by_day: dict[str, list] = defaultdict(lambda: [0, 0])
    claims = []
    for a in sorted(rows, key=lambda x: (str(x["discharge_date"]), x["csn"])):
        day = str(a["discharge_date"])[:10]
        by_day[day][0] += cents(a["delta"])
        by_day[day][1] += 1
        priced = a.get("priced_on")
        claims.append({"csn": a["csn"], "hsp_account_id": a["hsp_account_id"], "hospital_id": a["hospital_id"],
                       "drg": a["drg"], "payer_id": a["payer_id"], "discharge": day,
                       "priced_on": (priced.isoformat(timespec="seconds") if isinstance(priced, dt.datetime) else
                                     priced.isoformat() if isinstance(priced, dt.date) else priced),
                       "reproduce": a["reproduce"], "reprice": a["reprice"], "delta": a["delta"],
                       "source": a.get("source")})
    receipts = [{"id": d, "amount": dollars(c), "count": n} for d, (c, n) in sorted(by_day.items())]
    return {"label": r.get("label"), "versions": r.get("versions"), "window": r.get("window"),
            "eligibility": r.get("eligibility"), "basis": r.get("basis"),
            "source": "The rules view and the change watch show the same accounts and amounts.",
            "amount": dollars(sum(cents(x["amount"]) for x in receipts)),
            "count": sum(x["count"] for x in receipts), "receipts": receipts, "claims": claims}


def _river_payload(data: dict, measure: str, f: dict) -> dict:
    scope = data["scope"]
    # Setting totals per measure, first leaks per measure (count) and reported values.
    set_n: dict = defaultdict(int)
    set_rep: dict = defaultdict(int)
    set_mag: dict = defaultdict(int)
    set_pts: dict = defaultdict(int)
    set_found: dict = defaultdict(int)
    first: dict = defaultdict(lambda: defaultdict(int))     # leak -> sg -> encounters
    first_h: dict = defaultdict(lambda: defaultdict(int))   # leak -> hospital -> encounters
    quality_h: dict = defaultdict(int)                      # hospital -> encounters whose findings move a measure entry
    level_up = status_up = 0
    for sg, hid, n, n_found, rep_c, mag_c, pts, fl, lup, sup, n_q in data["flow"]:
        set_n[sg] += n
        set_rep[sg] += int(rep_c or 0)
        set_mag[sg] += int(mag_c or 0)
        set_pts[sg] += int(pts or 0)
        set_found[sg] += int(n_found or 0)
        quality_h[hid] += int(n_q or 0)
        if fl:
            first[fl][sg] += n
            first_h[fl][hid] += n
            if fl == "level":
                level_up += int(lup or 0)
            if fl == "status":
                status_up += int(sup or 0)
    lk: dict = defaultdict(lambda: {"mag": 0, "up": 0, "down": 0, "pts": 0, "n": 0, "types": set(), "risk": 0,
                                    "by_sg": defaultdict(lambda: [0, 0]), "by_h": defaultdict(lambda: [0, 0]),
                                    "dir": defaultdict(lambda: [0, 0])})
    appeal_h: dict = defaultdict(int)
    risk_h: dict = defaultdict(int)
    ia_h: dict = defaultdict(lambda: [0, 0])    # hospital -> [cents if the open queries are answered, priced queries]
    ia_sg: dict = defaultdict(lambda: [0, 0])
    open_queries = 0
    for leak, sg, hid, direction, mag, up_c, down_c, pts, n, risk_c, types, appeal_c, ia_c, n_ia in data["leaks"]:
        appeal_h[hid] += int(appeal_c or 0)
        risk_h[hid] += int(risk_c or 0)
        if leak == "no_doc":
            open_queries += int(n or 0)
            for acc, k in ((ia_h, hid), (ia_sg, sg)):
                acc[k][0] += int(ia_c or 0)
                acc[k][1] += int(n_ia or 0)
        L = lk[leak]
        L["mag"] += int(mag or 0)
        L["up"] += int(up_c or 0)
        L["down"] += int(down_c or 0)
        L["pts"] += int(pts or 0)
        L["n"] += int(n or 0)
        L["risk"] += int(risk_c or 0)
        L["types"] |= set(types or [])
        L["by_sg"][sg][0] += int(mag or 0)
        L["by_sg"][sg][1] += int(pts or 0)
        L["by_h"][hid][0] += int(mag or 0)
        L["by_h"][hid][1] += int(pts or 0)
    top = defaultdict(list)
    for leak, csn, case_id, hid, sg, chart, mag, net, pts, summary, _rk in data["top"]:
        top[leak].append({"csn": csn, "case_id": case_id, "hospital_id": hid, "setting": sg, "summary": summary,
                          "direction": "up" if (net or 0) > 0 else "down" if (net or 0) < 0 else "neutral",
                          "chart_level": bool(chart), "link": f"#/encounter/{csn}",
                          "values": {"dollars": dollars(int(mag or 0)), "quality": int(pts or 0)}})

    def m_val(count, cents_, pts):
        return {"count": count, "dollars": dollars(cents_), "quality": pts}[measure]

    nodes, links = [], []
    setting_vals = {}
    for sid, label in SETTINGS:
        if sid not in scope:
            continue
        cnt = set_n[sid]
        dol = set_rep[sid] + set_mag[sid]
        qual = cnt + set_pts[sid]
        setting_vals[sid] = (cnt, dol, qual)
        nodes.append({"id": sid, "label": label, "stage": "setting", "value": m_val(cnt, dol, qual),
                      "values": {"count": cnt, "dollars": dollars(dol), "quality": qual},
                      "at_risk": {"count": set_found[sid], "dollars": dollars(set_mag[sid]), "quality": set_pts[sid]}})
        links.append({"source": sid, "target": "evidence", "value": m_val(cnt, dol, qual), "direction": "neutral",
                      "values": {"count": cnt, "dollars": dollars(dol), "quality": qual}})
    tot = [sum(v[i] for v in setting_vals.values()) for i in range(3)]
    stage_val = {"evidence": list(tot)}

    def leak_vals(lid):
        cnt = sum(first[lid].values())
        return cnt, lk[lid]["mag"], lk[lid]["pts"]

    cur = list(tot)
    receipts_top = []
    leak_nodes = []
    for stage, parent in (("evidence", None), ("documented", "evidence"), ("coded", "documented")):
        if parent:
            stage_val[stage] = list(cur)
        for lid, label, at, types in LEAKS:
            if at != stage:
                continue
            c, d, q = leak_vals(lid)
            cur = [cur[0] - c, cur[1] - d, cur[2] - q]
            L = lk[lid]
            # The node's receipts are by hospital in the measure it shows (its value equals their total); the other
            # measures are in values and by_hospital.
            hosp = sorted(set(first_h[lid]) | set(L["by_h"]))
            if measure == "dollars":
                rec = [{"id": h, "amount": dollars(L["by_h"][h][0])} for h in hosp if L["by_h"][h][0]]
                tot = {"format": "dollars", "amount": dollars(sum(cents(r["amount"]) for r in rec))}
            else:
                per = {h: first_h[lid].get(h, 0) if measure == "count" else L["by_h"][h][1] for h in hosp}
                rec = [{"id": h, "count": n} for h, n in per.items() if n]
                tot = {"format": "count", "count": sum(r["count"] for r in rec)}
            node = {"id": lid, "label": label, "stage": "leak", "value": m_val(c, d, q),
                    "values": {"count": c, "dollars": dollars(d), "quality": q}, "types": sorted(L["types"]) or types,
                    "direction": ("both" if L["up"] and L["down"] else "up" if L["up"] else "down" if L["down"]
                                  else "neutral"),
                    "by_setting": {"count": dict(first[lid]), "dollars": {k: dollars(v[0]) for k, v in L["by_sg"].items()},
                                   "quality": {k: v[1] for k, v in L["by_sg"].items()}},
                    "by_hospital": {"count": dict(first_h[lid]),
                                    "dollars": {k: dollars(v[0]) for k, v in L["by_h"].items()},
                                    "quality": {k: v[1] for k, v in L["by_h"].items()}},
                    **tot, "receipts": rec, "findings": L["n"], "up": dollars(L["up"]), "down": dollars(L["down"]),
                    "at_risk": dollars(L["risk"])}
            tp = top.get(lid, [])
            node["encounters"] = tp
            node["more"] = {"dollars": dollars(d - sum(cents(x["values"]["dollars"]) for x in tp)),
                            "quality": q - sum(x["values"]["quality"] for x in tp)}
            if lid == "no_doc":  # beside the node, never in its value, its dollars or the gates
                node["if_answered"] = {
                    **block([{"id": h, "amount": dollars(c), "queries": nq} for h, (c, nq) in sorted(ia_h.items()) if c]),
                    "format": "dollars", "queries": sum(nq for _, nq in ia_h.values()), "open_queries": open_queries,
                    "by_setting": {s: dollars(c) for s, (c, _) in sorted(ia_sg.items()) if c},
                    "conditional": True, "note": IF_ANSWERED_NOTE}
            leak_nodes.append(node)
            if measure == "dollars":
                receipts_top.append({"id": lid, "label": label, "amount": dollars(d)})
            else:
                receipts_top.append({"id": lid, "label": label, "count": c if measure == "count" else q})
            if lid in ("level", "status"):
                up_n = level_up if lid == "level" else status_up
                parts_ = [("up", up_n, L["up"]), ("down", c - up_n, L["down"])]
                for direction, n_, d_ in parts_:
                    share_q = q if direction == "down" else 0
                    links.append({"source": stage, "target": lid, "direction": direction,
                                  "value": m_val(n_, d_, share_q),
                                  "values": {"count": n_, "dollars": dollars(d_), "quality": share_q}})
            else:
                direction = "up" if L["up"] and L["up"] >= L["down"] else "down" if L["down"] else "neutral"
                links.append({"source": stage, "target": lid, "direction": direction, "value": m_val(c, d, q),
                              "values": {"count": c, "dollars": dollars(d), "quality": q}})
        nxt = {"evidence": "documented", "documented": "coded", "coded": "reported"}[stage]
        links.append({"source": stage, "target": nxt, "direction": "neutral", "value": m_val(*cur),
                      "values": {"count": cur[0], "dollars": dollars(cur[1]), "quality": cur[2]}})
    stage_val["reported"] = list(cur)
    labels = {"evidence": "What the evidence supports", "documented": "Documented by a provider", "coded": "Coded",
              "reported": "Billed and reported"}
    for sid in ("evidence", "documented", "coded", "reported"):
        v = stage_val[sid]
        nodes.append({"id": sid, "label": labels[sid], "stage": sid, "value": m_val(*v),
                      "values": {"count": v[0], "dollars": dollars(v[1]), "quality": v[2]}})
    nodes += leak_nodes
    total = (dollars(sum(cents(r["amount"]) for r in receipts_top)) if measure == "dollars"
             else sum(r["count"] for r in receipts_top))
    up_c = sum(lk[x]["up"] for x in lk)
    down_c = sum(lk[x]["down"] for x in lk)
    n_enc = sum(set_n.values())
    n_found = sum(set_found.values())
    parts = _river_headline(measure, lk, up_c, down_c, n_found, first_h, f, appeal_h, risk_h, quality_h)
    return {"measure": measure, "window": _window(f), "module": f.get("module"), "filters": f,
            "nodes": nodes, "links": links, "headline": {"parts": parts}, "total": total, "receipts": receipts_top,
            "encounters": n_enc, "with_findings": n_found, "with_quality_findings": sum(quality_h.values()),
            "as_of": data["as_of"], "tags": [SIMULATED],
            "notes": ["Encounters count once, at their first leak. Dollars are each finding's priced change, from one "
                      "reprice per encounter. Quality counts the measure entries each finding moves.",
                      "Outpatient facility claims are paid from their APCs (OPPS); a claim the OPPS doesn't price "
                      "(a critical access hospital is paid on cost) is paid an illustrative share of charges.",
                      "Payer denials come after billing, so the system river leaves them out; the denials page has a "
                      "river of its own."]}


def _window(f: dict) -> dict:
    return {"from": f.get("from") or "2025-10-01", "to": f.get("to") or "2026-12-14"}


def _river_headline(measure, lk, up_c, down_c, n_found, first_h, f, appeal_h, risk_h, quality_h) -> list[dict]:
    up_r = [{"id": lid, "amount": dollars(lk[lid]["up"])} for lid, *_ in LEAKS if lk[lid]["up"]]
    down_r = [{"id": lid, "amount": dollars(lk[lid]["down"])} for lid, *_ in LEAKS if lk[lid]["down"]]
    hosp: dict = defaultdict(int)
    for lid in first_h:
        for h, n in first_h[lid].items():
            hosp[h] += n
    enc_r = [{"id": h, "count": n} for h, n in sorted(hosp.items())]
    if f.get("module") == PAYER_MODULE and measure != "quality":
        appeal_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(appeal_h.items()) if c]
        risk_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(risk_h.items()) if c]
        parts = [text("Payers took back "), number("taken_back", None, "dollars", down_r, "accent"), text(" on "),
                 number("encounters", None, "count", enc_r, "ink", "count"),
                 text(" encounters; the record supports appealing "),
                 number("appeal", None, "dollars", appeal_r, "blue"), text(" of it")]
        if risk_r:
            parts += [text(", and "), number("at_risk", None, "dollars", risk_r, "accent"),
                      text(" more is at risk on claims not yet paid")]
        return parts + [text(".")]
    if measure == "quality":
        q_r = [{"id": lid, "count": lk[lid]["pts"]} for lid, *_ in LEAKS if lk[lid]["pts"]]
        moved_r = [{"id": h, "count": n} for h, n in sorted(quality_h.items()) if n]
        return [text("Coding and record differences move "), number("quality", None, "count", q_r, "accent", "count"),
                text(" quality measure entries on "), number("encounters", None, "count", moved_r, "ink", "count"),
                text(" encounters.")]
    return [text("Coding missed "), number("up", None, "dollars", up_r, "blue"),
            text(" and billed "), number("down", None, "dollars", down_r, "accent"),
            text(" the record doesn't support, across "), number("encounters", None, "count", enc_r, "ink", "count"),
            text(" encounters with a finding.")]


# --- headline ---------------------------------------------------------------------------------------------------------
def headline(params: dict) -> dict:
    f = _filters(params)
    return cached(("headline", tuple(sorted(f.items()))), lambda: _headline(f))


def _exposure(con, f: dict, module: str | None) -> list[tuple] | None:
    """Audit-lens rows (module, rate_id, hospital_id, claims, cents, label, source) for a module, or for every module
    on the denials page. None without the table or with a payer filter (the lens is Medicare's)."""
    if module is None or f.get("payer") or not _have(con, "pop_exposure"):
        return None
    w, p = [], []
    if module != PAYER_MODULE:
        w.append("module = ?")
        p.append(module)
    else:  # the denials page sums claim dollars; RADV exposure is risk adjustment, shown on the risk adjustment page
        w.append("rate_id <> 'oig_hcc_high_risk'")
    if f.get("hospital"):
        w.append("hospital_id = ?")
        p.append(f["hospital"])
    if f.get("from"):
        w.append("month >= date_trunc('month', CAST(? AS DATE))")
        p.append(f["from"][:10])
    if f.get("to"):
        w.append("month <= CAST(? AS DATE)")
        p.append(f["to"][:10])
    return con.execute(f"""
        SELECT module, rate_id, hospital_id, sum(claims), sum(CAST(round(amount * 100) AS BIGINT)), any_value(label),
               any_value(source)
        FROM pop_exposure WHERE {' AND '.join(w) or 'TRUE'} GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", p).fetchall()


def _exposure_kpi(rows: list[tuple] | None, module: str, period: dict) -> dict | None:
    if not rows:
        return None
    by: dict = defaultdict(int)
    rates: dict = {}
    for mod, rid, hid, claims, c, label, source in rows:
        by[f"{mod}:{rid}" if module == PAYER_MODULE else f"{rid}:{hid}"] += int(c or 0)
        src = json.loads(source) if isinstance(source, str) else (source or {})
        r = rates.setdefault(rid, {"rate_id": rid, "module": mod, "label": label, "claims": 0, "how": src.get("how"),
                                   "applies": src.get("applies"),
                                   "source": {k: src.get(k) for k in ("title", "publisher", "url", "date", "figure")}})
        r["claims"] += int(claims or 0)
    label = ("Yearly risk adjustment at risk on a RADV review (illustrative)" if module == "hcc" else
             "At risk on Medicare review")
    kpi = {"key": "at_risk_review", "label": label, "format": "dollars", "period": period,
           "lens": AUDIT_LENS, "rates": list(rates.values()), "tag": SIMULATED,
           **block([{"id": k, "amount": dollars(c)} for k, c in sorted(by.items())])}
    kpi["value"] = kpi["amount"]
    return kpi


def _summary_rows(f: dict, module: str | None) -> dict:
    ew, ep = _enc_where(f)
    with db.reader() as con:
        mw = "AND module = ?" if module else f"AND module <> '{PAYER_MODULE}'"
        mp = [module] if module else []
        rows = con.execute(f"""
            WITH ff AS ({base_findings(con, f)} AND {ew})
            SELECT hospital_id, type, direction, count(*) AS n, count(DISTINCT csn) AS enc,
                   sum(CASE WHEN dc > 0 THEN dc ELSE 0 END) AS up_c, sum(CASE WHEN dc < 0 THEN -dc ELSE 0 END) AS down_c,
                   sum(abs(rc)) AS risk_c, sum(qp) AS pts,
                   sum(CASE WHEN appeal AND dc < 0 THEN -dc ELSE 0 END) AS appeal_c,
                   sum(CASE WHEN ra > 0 THEN ra ELSE 0 END) AS ra_up, sum(CASE WHEN ra < 0 THEN -ra ELSE 0 END) AS ra_down,
                   count(*) FILTER (WHERE ra > 0) AS n_ra_up, count(*) FILTER (WHERE ra < 0) AS n_ra_down,
                   sum(fc) AS fc_c, sum(ia) AS ia_c, count(*) FILTER (WHERE ia <> 0) AS n_ia
            FROM ff WHERE TRUE {mw} GROUP BY ALL""", ep + mp).fetchall()
        n_h = con.execute("SELECT count(*) FROM hospital").fetchone()[0]
        exposure = _exposure(con, f, module) if module == PAYER_MODULE else None
    return {"rows": rows, "hospitals": n_h, "exposure": exposure}


def _headline(f: dict) -> dict:
    module = f.get("module")
    s = _summary_rows(f, module)
    rows = s["rows"]
    by_h_n: dict = defaultdict(int)
    up_h: dict = defaultdict(int)
    down_h: dict = defaultdict(int)
    risk_h: dict = defaultdict(int)
    appeal_h: dict = defaultdict(int)
    ra: dict = {k: defaultdict(int) for k in ("up", "down", "n_up", "n_down", "forecast", "ia", "n_ia")}
    for (hid, ftype, direction, n, enc, up_c, down_c, risk_c, pts, appeal_c, ra_up, ra_down, n_up, n_down, fc, ia_c,
         n_ia) in rows:
        by_h_n[hid] += n
        up_h[hid] += int(up_c or 0)
        down_h[hid] += int(down_c or 0)
        risk_h[hid] += int(risk_c or 0)
        appeal_h[hid] += int(appeal_c or 0)
        for k, v in (("up", ra_up), ("down", ra_down), ("n_up", n_up), ("n_down", n_down), ("forecast", fc),
                     ("ia", ia_c), ("n_ia", n_ia)):
            ra[k][hid] += int(v or 0)
    n_r = [{"id": h, "count": n} for h, n in sorted(by_h_n.items())]
    up_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(up_h.items()) if c]
    down_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(down_h.items()) if c]
    risk_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(risk_h.items()) if c]
    title = TITLES.get(module, module or "System")
    parts = [number("open", None, "count", n_r, "accent", "count"),
             text(f" findings are open{' in ' + title.lower() if module else ''} across {len(n_r)} hospitals. Coding "
                  "missed "), number("up", None, "dollars", up_r, "blue"), text(" and billed "),
             number("down", None, "dollars", down_r, "accent"), text(" the record doesn't support.")]
    forecast_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(ra["forecast"].items()) if c]
    if forecast_r and module == "births":
        parts = parts[:-1] + [text(" the record doesn't support, and "),
                              number("forecast", None, "dollars", forecast_r, "ink"),
                              text(" more comes due as the remaining 2026 prenatal visits happen.")]
    if module == "hcc":
        gaps = [{"id": h, "count": c} for h, c in sorted(ra["n_up"].items()) if c]
        unsupported = [{"id": h, "count": c} for h, c in sorted(ra["n_down"].items()) if c]
        parts = [number("open", None, "count", n_r, "accent", "count"),
                 text(f" findings are open in risk adjustment across {len(n_r)} hospitals; the record supports "),
                 number("gaps", None, "count", gaps, "ink", "count"), text(" diagnoses missing from claims, worth "),
                 number("risk_adjustment", None, "dollars",
                        [{"id": h, "amount": dollars(c)} for h, c in sorted(ra["up"].items()) if c], "blue"),
                 text(" a year in risk adjustment (illustrative)")]
        if unsupported:
            parts += [text(", and doesn't support "), number("unsupported", None, "count", unsupported, "ink", "count"),
                      text(" coded ones, worth "),
                      number("risk_adjustment_unsupported", None, "dollars",
                             [{"id": h, "amount": dollars(c)} for h, c in sorted(ra["down"].items()) if c], "accent"),
                      text(" a year")]
        parts.append(text("."))
    if module == PAYER_MODULE:
        appeal_r = [{"id": h, "amount": dollars(c)} for h, c in sorted(appeal_h.items()) if c]
        parts = [number("open", None, "count", n_r, "accent", "count"),
                 text(f" payer denials and downgrades are open across {len(n_r)} hospitals. Payers took back "),
                 number("taken_back", None, "dollars", down_r, "accent"), text("; the record supports appealing "),
                 number("appeal", None, "dollars", appeal_r, "blue"), text(" of it")]
        if risk_r:
            parts += [text(", and "), number("at_risk", None, "dollars", risk_r, "accent"),
                      text(" more is at risk on claims not yet paid")]
        parts.append(text("."))
        if s.get("exposure"):
            by: dict = defaultdict(int)
            for mod, rid, hid, claims, c, label, source in s["exposure"]:
                by[mod] += int(c or 0)
            parts += [text(" At Medicare audit rates (CERT 2026 and OIG), a review of its Medicare claims would put "),
                      number("at_risk_review", None, "dollars",
                             [{"id": m, "amount": dollars(c)} for m, c in sorted(by.items()) if c],
                             "ink"),
                      text(" at risk.")]
    answered_r = [{"id": h, "amount": dollars(c), "queries": ra["n_ia"][h]} for h, c in sorted(ra["ia"].items()) if c]
    if answered_r and module not in (PAYER_MODULE, "hcc"):  # conditional: never part of missed or of any total
        parts += [text(" Open queries could add "),
                  number("if_answered", None, "dollars", answered_r, "ink", conditional=True,
                         queries=sum(r["queries"] for r in answered_r), note=IF_ANSWERED_NOTE),
                  text(" more if providers confirm them.")]
    return {"module": module or "system", "title": title,
            "eyebrow": f"{title} · {s['hospitals']} hospitals · discharges since 1 Oct 2025",
            "parts": parts, "tags": [SIMULATED], "as_of": "2026-12-14T16:00:00", "window": _window(f),
            "lede": ("Every encounter's codes are compared with what its record supports under the rules in force on "
                     "its date, and each difference is priced once, in both directions.")}


# --- module pages -----------------------------------------------------------------------------------------------------
COVERS = {
    "inpatient": "Principal diagnosis, CC and MCC, POA and clinical validation of sepsis, respiratory failure, "
                 "encephalopathy, malnutrition, kidney injury and cardiomyopathy against each payer's criteria by date.",
    "denials": "Payer downgrades and denials by category, the payer policies behind them, and appeal packets that "
               "cite the rules in force on the date of service.",
    "quality": "POA accuracy, the HAC and PSI flags it moves, and the comorbidities risk models read from the codes.",
    "status": "Inpatient stays that the record fits as outpatient observation, and observation stays that meet the "
              "two-midnight benchmark.",
    "emergency": "Professional levels from the decision making, facility levels from each hospital's guideline, and "
                 "uncertain diagnoses coded in an outpatient setting.",
    "profee": "Inpatient, observation and office E/M levels, and payer E/M policies.",
    "outpatient": "Procedure-pair edits, modifier 59 and screening codes on outpatient surgery claims.",
    "hcc": "CMS-HCC V28 conditions documented and missing from the claim, and high-risk codes without support.",
    "births": "Deliveries and newborns: hemorrhage and preeclampsia coding, queries, and the maternity episodes "
              "that run into 2027.",
    "crossrecord": "The claim against the problem list, the birth certificate worksheet, eCQM data and the newborn "
                   "record.",
}
# Realized population rates shown as KPIs, with the published figure beside them (pop_rate ids).
MODULE_RATES = {
    "inpatient": ["ip_drg_change", "ip_drg_up_share", "code_accuracy", "cdi_query_rate"],
    "denials": ["denial_medicare_ip", "denial_ma_ip", "denial_cv_share", "sepsis3_unsupported"],
    "quality": ["poa_over", "poa_under"],
    "status": ["status_short_stay"],
    "emergency": ["ed_level_error", "level_down_share"],
    "profee": ["em_level_error", "level_down_share"],
    "outpatient": ["code_accuracy"],
    "hcc": ["code_accuracy"],
    "births": ["pph_not_coded"],
    "crossrecord": ["problem_list_missing", "birth_cert_transfusion"],
}
AUDIT_LENS = ("Medicare audit rates (CERT 2026 and OIG) applied to this system's Medicare claims: what a review would "
              "put at risk, not this system's own error rate")


def module_page(module: str, params: dict) -> dict:
    if module not in MODULES:
        raise KeyError(module)
    f = _filters(params)
    f["module"] = module
    return cached(("module", tuple(sorted(f.items()))), lambda: _module(module, f))


def _module(module: str, f: dict) -> dict:
    head = _headline(f)
    ew, ep = _enc_where(f)
    with db.reader() as con:
        ff = f"WITH ff AS ({base_findings(con, f)} AND {ew} AND f.module = ?)"
        p = ep + [module]
        totals = con.execute(f"""{ff}
            SELECT type, count(*) n, count(DISTINCT csn) enc, sum(CASE WHEN dc > 0 THEN dc ELSE 0 END) up_c,
                   sum(CASE WHEN dc < 0 THEN -dc ELSE 0 END) down_c, sum(abs(rc)) risk_c, sum(qp) pts,
                   sum(CASE WHEN appeal AND dc < 0 THEN -dc ELSE 0 END) appeal_c
            FROM ff GROUP BY 1 ORDER BY 2 DESC""", p).fetchall()
        weeks = con.execute(f"""{ff}
            SELECT CAST(date_trunc('week', ts) AS DATE) wk, count(*) n, sum(CASE WHEN dc > 0 THEN dc ELSE 0 END) up_c,
                   sum(CASE WHEN dc < 0 THEN -dc ELSE 0 END) down_c
            FROM ff GROUP BY 1 ORDER BY 1""", p).fetchall()
        drivers = {}
        names = _names(con)
        for dim, col in (("hospital", "hospital_id"), ("service_line", "service_line"), ("payer", "payer_id"),
                         ("condition", "condition")):
            rows = con.execute(f"""{ff}
                SELECT {col} AS k, count(*) n, count(DISTINCT csn) enc, sum(CASE WHEN dc > 0 THEN dc ELSE 0 END) up_c,
                       sum(CASE WHEN dc < 0 THEN -dc ELSE 0 END) down_c, sum(qp) pts
                FROM ff GROUP BY 1 ORDER BY abs(sum(dc)) DESC, count(*) DESC LIMIT 15""", p).fetchall()
            drivers[dim] = [{"id": k, "label": names.get(dim, {}).get(k, (k or "").replace("_", " ").capitalize()),
                             "findings": n, "encounters": enc, "up": dollars(u), "down": dollars(d),
                             "net": dollars(u - d), "quality": q} for k, n, enc, u, d, q in rows]
        status = con.execute(f"""{ff} SELECT status, count(*) FROM ff GROUP BY 1""", p).fetchall()
        paths_col = "json_extract_string(f.paths, '$.final')"
        actions = con.execute(f"""
            SELECT {paths_col} AS a, count(*) FROM finding f JOIN encounter e ON e.csn = f.csn
            WHERE f.status IN ('open', 'in_progress') AND f.module = ? AND {ew} GROUP BY 1 ORDER BY 2 DESC""",
                              [module] + ep).fetchall()
        top = con.execute(f"""{ff}
            SELECT csn, any_value(case_id), any_value(hospital_id), any_value(setting), any_value(sg),
                   bool_or(coalesce(chart_level, false)) chart, arg_max(type, abs(dc)), arg_max(summary, abs(dc)),
                   sum(dc) net, sum(abs(dc)) mag, count(*) n
            FROM ff GROUP BY csn ORDER BY chart DESC, mag DESC, n DESC, csn LIMIT 15""", p).fetchall()
        rates = {}
        if _have(con, "pop_rate"):
            for r in db.rows("SELECT * FROM pop_rate", con=con):
                rates[r["rate_id"]] = r
        patterns = _patterns(con, module, f)
        exposure = _exposure(con, f, module)
        answered = con.execute(f"""{ff} SELECT hospital_id, sum(ia), count(*) FROM ff WHERE ia <> 0 GROUP BY 1
                                   ORDER BY 1""", p).fetchall()
        yearly = con.execute(f"""{ff} SELECT hospital_id, sum(ra) FILTER (WHERE ra > 0), count(*) FILTER (WHERE ra > 0),
                                         -sum(ra) FILTER (WHERE ra < 0), count(*) FILTER (WHERE ra < 0)
                                  FROM ff WHERE ra <> 0 GROUP BY 1 ORDER BY 1""", p).fetchall()
        forecast = con.execute(f"""{ff} SELECT hospital_id, sum(fc), count(*) FROM ff WHERE fc <> 0 GROUP BY 1
                                   ORDER BY 1""", p).fetchall()
    period = _window(f)
    n_total = sum(r[1] for r in totals)
    kpis = [
        {"key": "open", "label": "Open findings", "value": n_total, "format": "count", "period": period,
         "tag": SIMULATED, **block([{"id": t, "count": n} for t, n, *_ in totals], "count")},
        {"key": "up", "label": "Priced up", "value": None, "format": "dollars", "period": period, "tag": SIMULATED,
         **block([{"id": t, "amount": dollars(u)} for t, n, e, u, *_ in totals if u])},
        {"key": "down", "label": "Priced down", "value": None, "format": "dollars", "period": period, "tag": SIMULATED,
         **block([{"id": t, "amount": dollars(d)} for t, n, e, u, d, *_ in totals if d])},
    ]
    if module == PAYER_MODULE:
        kpis[0]["label"], kpis[2]["label"] = "Open denials and downgrades", "Taken back by payers"
        kpis = [kpis[0], kpis[2], {"key": "appeal", "label": "Record supports an appeal", "value": None,
                                   "format": "dollars", "period": period, "tag": SIMULATED,
                                   **block([{"id": t, "amount": dollars(ap)} for t, n, e, u, d, rk, q, ap in totals
                                            if ap])}]
    for k in kpis[1:]:
        k["value"] = k["amount"]
    if any(r[5] for r in totals):
        kpis.append({"key": "at_risk", "label": "At risk on claims not yet paid", "format": "dollars", "period": period,
                     "tag": SIMULATED, **block([{"id": t, "amount": dollars(rk)} for t, n, e, u, d, rk, q, ap in totals
                                                if rk])})
        kpis[-1]["value"] = kpis[-1]["amount"]
    review = _exposure_kpi(exposure, module, period)
    if review:
        kpis.append(review)
    where = ("Counts where payment follows the risk score: Medicare Advantage risk contracts and the ACO benchmark. "
             "Never added to claim dollars: the visit's claim pays the same either way.")
    gap_r = [{"id": h, "amount": dollars(c), "findings": n} for h, c, n, _, _ in yearly if c]
    unsup_r = [{"id": h, "amount": dollars(c), "findings": n} for h, _, _, c, n in yearly if c]
    if gap_r:
        kpis.append({"key": "risk_adjustment", "label": "Yearly risk-adjustment value (illustrative)",
                     "format": "dollars", "period": period, "measure": "risk_adjustment", "tag": "Illustrative",
                     "basis": RT.RISK_BASIS, "note": where, **block(gap_r)})
        kpis[-1]["value"] = kpis[-1]["amount"]
    if unsup_r:
        kpis.append({"key": "risk_adjustment_unsupported",
                     "label": "Yearly risk-adjustment value of codes without support (illustrative)",
                     "format": "dollars", "period": period, "measure": "risk_adjustment", "tag": "Illustrative",
                     "basis": RT.RISK_BASIS, "note": "RADV and compliance exposure. " + where, **block(unsup_r)})
        kpis[-1]["value"] = kpis[-1]["amount"]
    if forecast:
        kpis.append({"key": "forecast", "label": "Remaining 2026 prenatal visits (forecast)", "format": "dollars",
                     "period": period, "measure": "forecast", "tag": SIMULATED,
                     "note": "Lines dated after the population clock (14 Dec 2026): they come due as the visits happen, "
                             "so they aren't counted as money missed.",
                     **block([{"id": h, "amount": dollars(c), "findings": n} for h, c, n in forecast])})
        kpis[-1]["value"] = kpis[-1]["amount"]
    if answered:
        kpis.append({"key": "if_answered", "label": "If the open queries are answered", "format": "dollars",
                     "period": period, "conditional": True, "tag": SIMULATED,
                     "note": "Conditional on each provider's answer: the price with the queried codes added, never "
                             "added to missed dollars.",
                     **block([{"id": h, "amount": dollars(c), "queries": n} for h, c, n in answered])})
        kpis[-1]["value"] = kpis[-1]["amount"]
    for rid in MODULE_RATES.get(module, []):
        r = rates.get(rid)
        if not r or r["realized"] is None:
            continue
        src = r["source"] if isinstance(r["source"], dict) else json.loads(r["source"] or "{}")
        kpis.append({"key": rid, "label": r["label"], "value": round(r["realized"] * 100, 2), "format": "percent",
                     "unit": r["unit"], "period": period, "tag": SIMULATED,
                     "comparison": {"label": "Published" if r["basis"] in ("published", "derived") else "Target",
                                    "value": round(r["target"] * 100, 2), "format": "percent", "basis": r["basis"],
                                    "source": {k: src.get(k) for k in ("title", "publisher", "url", "date", "figure")},
                                    "how": src.get("how")},
                     "numerator": r["numerator"], "denominator": r["denominator"]})
    trend = {"unit": "week", "points": [{"week": w.isoformat(), "count": n, "up": dollars(u), "down": dollars(d)}
                                        for w, n, u, d in weeks]}
    trend.update(block([{"id": w.isoformat(), "count": n} for w, n, u, d in weeks], "count"))
    worklist = {"by_status": {s: n for s, n in status}, "by_action": {a or "review": n for a, n in actions},
                **block([{"id": t, "count": n} for t, n, *_ in totals], "count")}
    top_rows = [{"csn": c, "case_id": cid, "hospital_id": h, "setting": st, "group": sg, "chart_level": bool(ch),
                 "type": t, "summary": s, "direction": "up" if net > 0 else "down" if net < 0 else "neutral",
                 "dollars": dollars(net), "findings": n, "link": f"#/encounter/{c}"}
                for c, cid, h, st, sg, ch, t, s, net, mag, n in top]
    return {"module": module, "title": TITLES[module], "covers": COVERS[module], "tags": [SIMULATED],
            "as_of": "2026-12-14T16:00:00", "window": period, "filters": f,
            "headline": {"parts": head["parts"], "eyebrow": head["eyebrow"]}, "kpis": kpis, "trend": trend,
            "drivers": drivers, "worklist": worklist, "top": top_rows, "patterns": patterns,
            "notes": ["Patients, encounters and every figure about them are Simulated; hospitals, code sets, DRG "
                      "weights and payment rates are real public files.",
                      "Each comparison shows the published figure the population's rate was drawn at, with its source.",
                      "At risk on Medicare review applies Medicare audit rates (CERT 2026 and OIG) to this system's "
                      "Medicare claims; it is the exposure to a review, not this system's own error rate."]}


CONDITION_LABELS = {"em_level": "E/M level", "ed_facility_level": "ED facility level", "hcc_capture": "HCC capture",
                    "hcc_high_risk": "High-risk HCC codes", "ncci_bundling": "NCCI bundling",
                    "maternity_2027": "Maternity codes for 2027", "drg_validation": "DRG validation"}


def _names(con) -> dict:
    out = {"hospital": {}, "payer": {}, "condition": dict(CONDITION_LABELS)}
    for hid, short in con.execute("SELECT hospital_id, coalesce(short, name) FROM hospital").fetchall():
        out["hospital"][hid] = short
    for pid, short in con.execute("SELECT payer_id, coalesce(short, name) FROM payer").fetchall():
        out["payer"][pid] = short
    if _have(con, "ref_elixhauser_measure"):  # Elixhauser comorbidities by their AHRQ labels, the latest version's
        for measure, lab in con.execute("""SELECT measure, arg_max(label, version_id) FROM ref_elixhauser_measure
                                           GROUP BY 1""").fetchall():
            out["condition"].setdefault(measure.lower(), lab)
    return out


def _patterns(con, module: str, f: dict) -> list[dict]:
    """The planted patterns a module page points to, each with its numbers (Simulated)."""
    out = []
    if module in ("denials", "inpatient"):
        rows = con.execute("""
            SELECT CAST(c.submitted_ts AS DATE) >= DATE '2026-02-26' AS after, count(DISTINCT c.claim_id) n,
                   count(DISTINCT c.claim_id) FILTER (WHERE r.denial_category = 'clinical_validation') cv
            FROM claim c JOIN remit r USING (claim_id) JOIN encounter e ON e.hsp_account_id = c.hsp_account_id
            JOIN account_dx d ON d.hsp_account_id = c.hsp_account_id AND d.line = 1
            WHERE c.payer_id = 'nc-cch' AND c.kind = '837I' AND e.setting = 'inpatient'
              AND (starts_with(d.code, 'A41') OR starts_with(d.code, 'A40'))
            GROUP BY 1 ORDER BY 1""").fetchall()
        out.append({"id": "cch_sepsis3", "label": "Carolina Complete Health applies Sepsis-3 from 26 Feb 2026",
                    "rule": "PAYER-CCH-SEPSIS", "effective": "2026-02-26",
                    "before": next(({"claims": n, "clinical_validation": cv} for a, n, cv in rows if not a), None),
                    "after": next(({"claims": n, "clinical_validation": cv} for a, n, cv in rows if a), None),
                    "tag": SIMULATED})
        rows = con.execute("""
            SELECT CAST(c.submitted_ts AS DATE) >= DATE '2025-11-26' AS after, count(DISTINCT c.claim_id) n,
                   count(DISTINCT c.claim_id) FILTER (WHERE r.denial_category = 'drg_validation') dv
            FROM claim c JOIN remit r USING (claim_id) JOIN encounter e ON e.hsp_account_id = c.hsp_account_id
            WHERE c.payer_id = 'bcbsnc' AND c.kind = '837I' AND e.setting = 'inpatient' GROUP BY 1 ORDER BY 1""").fetchall()
        out.append({"id": "bcbsnc_prepay", "label": "Blue Cross NC reviews DRG claims before payment from 26 Nov 2025",
                    "rule": "payer-bcbsnc-drg-prepayment-review", "effective": "2025-11-26",
                    "before": next(({"claims": n, "drg_validation": dv} for a, n, dv in rows if not a), None),
                    "after": next(({"claims": n, "drg_validation": dv} for a, n, dv in rows if a), None),
                    "tag": SIMULATED})
    if module == "inpatient":
        n = con.execute("""SELECT count(*), count(DISTINCT csn) FROM finding WHERE type = 'invalid_for_date'
                           AND module = 'inpatient'""").fetchone()
        out.append({"id": "fy2027_codes", "label": "Codes deleted on 1 Oct 2026 still coded on FY2027 discharges",
                    "findings": n[0], "codes": ["I42.0", "I42.8", "I49.8", "D69.1"], "effective": "2026-10-01",
                    "tag": SIMULATED})
        rows = con.execute("""
            SELECT CAST(e.discharge_ts AS DATE) >= DATE '2026-08-01' AS after, count(DISTINCT e.csn) n,
                   count(f.finding_id) FILTER (WHERE f.type = 'too_vague') vague
            FROM encounter e LEFT JOIN finding f ON f.csn = e.csn
            WHERE e.hospital_id = 'oakfield' AND e.template = 'heart_failure' AND e.setting = 'inpatient'
              AND e.discharge_ts IS NOT NULL GROUP BY 1 ORDER BY 1""").fetchall()
        out.append({"id": "oakfield_hf", "label": "Oakfield heart failure documentation reads less specific from "
                                                   "1 Aug 2026", "hospital": "oakfield",
                    "before": next(({"stays": n, "too_vague": v} for a, n, v in rows if not a), None),
                    "after": next(({"stays": n, "too_vague": v} for a, n, v in rows if a), None), "tag": SIMULATED})
    if module == "emergency":
        rows = con.execute("""
            SELECT CAST(e.admit_ts AS DATE) >= DATE '2026-05-01' AS after, count(*) n,
                   count(*) FILTER (WHERE p.code = '99285') l5
            FROM encounter e JOIN pro_charge p ON p.csn = e.csn
            WHERE e.hospital_id = 'huntersville' AND e.setting = 'emergency' AND p.code LIKE '9928%'
            GROUP BY 1 ORDER BY 1""").fetchall()
        out.append({"id": "huntersville_level5", "label": "Huntersville's emergency level 5 share rises from 1 May 2026",
                    "hospital": "huntersville",
                    "before": next(({"visits": n, "level_5": l5, "share": round(100 * l5 / n, 1)} for a, n, l5 in rows
                                    if not a), None),
                    "after": next(({"visits": n, "level_5": l5, "share": round(100 * l5 / n, 1)} for a, n, l5 in rows
                                   if a), None), "tag": SIMULATED})
    if module == "births":
        rows = con.execute("""
            SELECT count(*), sum(visits_2026), count(*) FILTER (WHERE edd >= DATE '2027-01-01')
            FROM ob_episode WHERE status = 'open'""").fetchone()
        out.append({"id": "maternity_2027", "label": "Maternity episodes open on 1 Jan 2027, when the global codes end",
                    "episodes": rows[0], "visits_2026": rows[1], "due_in_2027": rows[2], "effective": "2027-01-01",
                    "rules": ["payer-ncmedicaid-maternity-2027", "payer-bcbsnc-maternity-2027"], "tag": SIMULATED})
    if module == "profee":
        n = con.execute("""SELECT count(*), sum(dollars_delta) FROM finding WHERE module = 'denials' AND type = 'level'
                           """).fetchone()
        out.append({"id": "cigna_em", "label": "Cigna pays level 4 and 5 office visits one level lower from 1 Oct 2025",
                    "findings": n[0], "dollars": round(n[1] or 0, 2), "rule": "payer-cigna-em-level-review",
                    "tag": SIMULATED})
    return out


# --- the encounter list -----------------------------------------------------------------------------------------------
SORTS = {"dollars": "abs(coalesce(fa.net, 0)) DESC", "findings": "coalesce(fa.n, 0) DESC",
         "date": "coalesce(e.discharge_ts, e.admit_ts) DESC", "csn": "e.csn"}


def encounters(params: dict) -> dict:
    f = _filters(params)
    limit = max(1, min(int(params.get("limit") or 50), 500))
    offset = max(0, int(params.get("offset") or 0))
    sort = params.get("sort") or "dollars"
    order = SORTS.get(sort, SORTS["dollars"])
    ew, ep = _enc_where(f)
    fw, fp = ["f.status IN ('open', 'in_progress')"], []
    for key, col in (("module", "f.module"), ("type", "f.type"), ("direction", "f.direction")):
        if f.get(key):
            fw.append(f"{col} = ?")
            fp.append(f[key])
    need_finding = any(f.get(k) for k in ("module", "type", "direction"))
    w = [ew]
    p = list(ep)
    if f.get("setting"):
        w.append(f"{SETTING_GROUP} = ?" if f["setting"] == "births" else "e.setting = ?")
        p.append(f["setting"])
    if f.get("status"):
        w.append("e.status = ?")
        p.append(f["status"])
    if f.get("case"):
        w.append("coalesce(e.chart_level, false)")
    if f.get("q"):
        w.append("(starts_with(e.csn, ?) OR e.case_id = ?)")
        p += [f["q"], f["q"]]
    if need_finding:
        w.append("fa.csn IS NOT NULL")
    with db.reader() as con:
        agg = f"""SELECT f.csn, count(*) n, sum(coalesce(f.dollars_delta, 0)) net,
                         sum(CASE WHEN f.dollars_delta > 0 THEN f.dollars_delta ELSE 0 END) up,
                         sum(CASE WHEN f.dollars_delta < 0 THEN -f.dollars_delta ELSE 0 END) down,
                         list(DISTINCT f.type) AS ftypes, list(DISTINCT f.module) AS fmodules
                  FROM finding f WHERE {' AND '.join(fw)} GROUP BY 1"""
        base = f"FROM encounter e LEFT JOIN ({agg}) fa ON fa.csn = e.csn WHERE {' AND '.join(w)}"
        total = con.execute(f"SELECT count(*) {base}", fp + p).fetchone()[0]
        rows = con.execute(f"""SELECT e.csn, e.case_id, e.chart_level, e.hospital_id, e.setting, e.template,
                                      e.service_line, e.admit_ts, e.discharge_ts, e.payer_id, e.status, e.pat_id,
                                      e.hsp_account_id, coalesce(fa.n, 0), fa.net, fa.up, fa.down, fa.ftypes, fa.fmodules
                               {base} ORDER BY coalesce(e.chart_level, false) DESC, {order}, e.csn
                               LIMIT {limit} OFFSET {offset}""", fp + p).fetchall()
    out = []
    for (csn, case_id, chart, hid, setting, template, line, admit, disch, pid, status, pat, acct, n, net, up, down,
         types, modules) in rows:
        out.append({"csn": csn, "case_id": case_id, "chart_level": bool(chart), "hospital_id": hid, "setting": setting,
                    "template": template, "service_line": line, "admit_ts": admit.isoformat() if admit else None,
                    "discharge_ts": disch.isoformat() if disch else None, "payer_id": pid, "status": status,
                    "pat_id": pat, "hsp_account_id": acct, "findings": n,
                    "dollars_delta": None if net is None else round(net, 2), "up": round(up or 0, 2),
                    "down": round(down or 0, 2), "types": sorted(types or []), "modules": sorted(modules or []),
                    "link": f"#/encounter/{csn}", "tags": [SIMULATED]})
    return {"total": total, "limit": limit, "offset": offset, "sort": sort, "filters": f, "encounters": out,
            "tags": [SIMULATED]}
