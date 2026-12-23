"""Explore detail rows: the accounts, denials, claims or transactions behind any cell of the Explore pivot.

POST /api/explore/rows (and /rcm/api/explore/rows on the relay) with
    {"cube": "denials", "filters": {"payer": ["Aetna"], "reason": ["CO-197 ..."]}, "flag": "open_n", "ranges": {"denied": [10000, null]},
     "sort": "denied", "dir": "desc", "offset": 0, "limit": 100, "format": "json" | "csv", "extra": true}
returns the matching rows from the subject's DuckDB view (x_ar, x_denials, ...) with the total count and column sums. Every
filter column, flag and sort column is checked against the explore_meta table that the build writes, and every value is
a bound parameter, so the request can only select from the views the build defined. "extra": true adds the cube's extra
columns (build/explore.py EXTRA) after the usual ones; without it the columns are those the Explore tab shows.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import duckdb

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "rcm.duckdb"
MAX_JSON = 1000
MAX_CSV = 100_000
NUMERIC = {"usd", "usd2", "int", "number", "pct"}
_META: dict | None = None


def _conn():
    return duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": False})


def _meta(con) -> dict:
    global _META
    if _META is None:
        rows = con.execute("SELECT cube, view, kind, col, label, type, ord FROM explore_meta ORDER BY cube, kind, ord").fetchall()
        meta: dict = {}
        for cube, view, kind, col, label, typ, _ in rows:
            m = meta.setdefault(cube, {"view": view, "dims": set(), "flags": set(), "detail": [], "extra": [], "sort": None})
            if kind == "dim":
                m["dims"].add(col)
            elif kind == "flag":
                m["flags"].add(col)
            elif kind == "detail":
                m["detail"].append({"id": col, "label": label, "type": typ})
            elif kind == "extra":
                m["extra"].append({"id": col, "label": label, "type": typ})
            elif kind == "sort":
                m["sort"] = col
        _META = meta
    return _META


def _val(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)


def rows(body: dict) -> tuple[dict | str, int]:
    """(payload, status). payload is a dict for JSON or a CSV string when format is csv."""
    if not DB_PATH.exists():
        return {"error": "The revenue cycle database has not been built."}, 503
    con = _conn()
    try:
        meta = _meta(con)
        cube = str(body.get("cube") or "")
        m = meta.get(cube)
        if not m:
            return {"error": f"Unknown subject area '{cube}'."}, 400
        where, params = [], []
        filters = body.get("filters") or {}
        if not isinstance(filters, dict):
            return {"error": "filters must be an object of column: [values]."}, 400
        for col, vals in filters.items():
            if col not in m["dims"]:
                return {"error": f"'{col}' is not a dimension of {cube}."}, 400
            vals = vals if isinstance(vals, list) else [vals]
            vals = [str(v) for v in vals][:500]
            if not vals:
                continue
            where.append(f'"{col}" IN ({", ".join("?" for _ in vals)})')
            params.extend(vals)
        ranges = body.get("ranges") or {}
        numeric = {c["id"] for c in m["detail"] + m["extra"] if c["type"] in NUMERIC}
        if not isinstance(ranges, dict):
            return {"error": "ranges must be an object of column: [low, high]."}, 400
        for col, bounds in ranges.items():
            if col not in numeric:
                return {"error": f"'{col}' is not a numeric column of {cube}."}, 400
            lo, hi = (list(bounds) + [None, None])[:2] if isinstance(bounds, list) else (bounds, None)
            if lo is not None:
                where.append(f'"{col}" >= ?')
                params.append(float(lo))
            if hi is not None:
                where.append(f'"{col}" <= ?')
                params.append(float(hi))
        flag = body.get("flag")
        if flag:
            if flag not in m["flags"]:
                return {"error": f"'{flag}' is not a measure that lists rows in {cube}."}, 400
            where.append(f'"{flag}" = 1')
        cols = m["detail"] + (m["extra"] if body.get("extra") is True else [])
        ids = [c["id"] for c in cols]
        sort = body.get("sort") or m["sort"]
        if sort not in ids and sort not in {c["id"] for c in m["extra"]} and sort != m["sort"]:
            sort = m["sort"]
        direction = "ASC" if str(body.get("dir", "desc")).lower() == "asc" else "DESC"
        # the row's id breaks ties, so pages read one after another neither repeat nor skip rows
        key = next((c["id"] for c in m["detail"] if c["type"] == "id"), None)
        order = f'"{sort}" {direction} NULLS LAST' + (f', "{key}"' if key and key != sort else "")
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        select = ", ".join(f'"{c}"' for c in ids)
        fmt = body.get("format", "json")
        if fmt == "csv":
            data = con.execute(f'SELECT {select} FROM {m["view"]}{clause} ORDER BY {order} LIMIT {MAX_CSV}', params).fetchall()
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow([c["label"] for c in cols])
            for r in data:
                w.writerow(["" if v is None else (v.isoformat() if hasattr(v, "isoformat") else v) for v in r])
            return "\ufeff" + buf.getvalue(), 200
        limit = max(1, min(int(body.get("limit") or 100), MAX_JSON))
        offset = max(0, int(body.get("offset") or 0))
        nums = [c["id"] for c in cols if c["type"] in NUMERIC and c["type"] != "pct"]
        agg = ", ".join([f'sum("{c}")' for c in nums])
        head = con.execute(f'SELECT count(*){", " + agg if agg else ""} FROM {m["view"]}{clause}', params).fetchone()
        data = con.execute(f'SELECT {select} FROM {m["view"]}{clause} ORDER BY {order} LIMIT {limit} OFFSET {offset}', params).fetchall()
        out = [[_val(v) for v in r] for r in data]
        return {"cube": cube, "columns": cols, "rows": out, "total": int(head[0]), "sums": {c: (float(head[i + 1]) if head[i + 1] is not None else None) for i, c in enumerate(nums)},
                "offset": offset, "limit": limit, "sort": sort, "dir": direction.lower()}, 200
    except (duckdb.Error, ValueError) as e:
        return {"error": f"Query failed: {e}"}, 400
    finally:
        con.close()


def _as_of(con) -> str:
    try:
        return con.execute("SELECT value FROM build_info WHERE key = 'as_of'").fetchone()[0]
    except duckdb.Error:
        return "2026-07-15"


def account(aid) -> tuple[dict, int]:
    """One account in the shape of assets/accounts.js entries, so the drawer renders any account the same way."""
    try:
        aid = int(aid)
    except (TypeError, ValueError):
        return {"error": "Send a numeric account id."}, 400
    if not DB_PATH.exists():
        return {"error": "The revenue cycle database has not been built."}, 503
    con = _conn()
    try:
        cur = con.execute("SELECT a.*, p.short_name AS payer_short FROM account a JOIN payer p USING (payer_id) WHERE a.account_id = ?", [aid])
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
        if not row:
            return {"error": f"No account {aid}."}, 404
        r = dict(zip(cols, row))
        as_of = _as_of(con)
        end = f"{as_of} 23:59:59"
        short = dict(con.execute("SELECT payer_id, short_name FROM payer").fetchall())
        tl = [{"d": r["admit_dt"], "e": "Admitted" if r["patient_class"] == "Inpatient" else "Service"}]
        if r["patient_class"] == "Inpatient" and r["disch_dt"] is not None:
            los = int(r["los"] or 0)
            tl.append({"d": r["disch_dt"], "e": f"Discharged after {los} day{'s' if los != 1 else ''}"})
        if r["cdi_query"]:
            tl.append({"d": r["disch_dt"], "e": f"CDI query: {r['cdi_outcome'] or 'open'}"})
        for c in con.execute("""SELECT claim_kind, payer_id, submit_dt, edit_hold, rejected, adjud_dt, denied, carc, denial_category, paid_amt
                                FROM claim WHERE account_id = ? AND submit_dt <= CAST(? AS TIMESTAMP) ORDER BY submit_dt""", [aid, end]).fetchall():
            kind, pid, sub, hold, rej, adj, den, carc, cat, paid = c
            tl.append({"d": sub, "e": f"{kind} claim to {short.get(pid, pid)}" + (" (edit hold)" if hold else "") + (", rejected by clearinghouse" if rej else "")})
            if adj is not None and str(adj) <= end:
                tl.append({"d": adj, "e": (f"Denied {'CO-50' if carc == '50L' else f'CO-{carc}'} {cat}") if den else f"Paid ${float(paid or 0):,.2f}"})
        for action, act_dt, res_dt, outcome in con.execute("""SELECT action, action_dt, resolution_dt, outcome FROM denial WHERE account_id = ?
                                                            ORDER BY denial_dt""", [aid]).fetchall():
            if act_dt is not None and str(act_dt) <= end:
                tl.append({"d": act_dt, "e": f"{action} sent"})
            if res_dt is not None and outcome and str(res_dt) <= end:
                tl.append({"d": res_dt, "e": outcome})
        if r.get("first_statement_dt") is not None and r.get("patient_balance_orig") is not None:
            tl.append({"d": r["first_statement_dt"], "e": f"First patient statement ${float(r['patient_balance_orig']):,.2f}"})
        tl = [t for t in tl if t["d"] is not None and str(t["d"]) <= end]
        tl.sort(key=lambda t: str(t["d"]))
        ip = r["patient_class"] == "Inpatient"
        o = {"id": aid, "bill": r["bill_system"], "linked": bool(r["chart_linked"]), "name": r["patient_name"], "mrn": r["mrn"], "age": r["age"],
             "sex": r["sex"], "fac": r["facility_code"], "dept": r["department"], "cls": r["patient_class"], "sl": r["service_line"],
             "svc": f"DRG {r['drg']} {r['drg_name']}" if ip else f"{r['proc_code']} {r['proc_desc']}",
             "admit": r["admit_dt"], "disch": r["disch_dt"], "los": int(r["los"] or 0), "att": r["attending_name"], "payer": r["payer_name"],
             "plan": r["plan_type"], "gross": r["gross_charges"], "exp": r["expected_allowed"], "pr": r["patient_resp"], "auth": r["auth_status"],
             "elig": bool(r["elig_verified"]), "reg": r["registration_error"] or "", "status": r["status"], "bal": r["balance"],
             "ptbal": r["patient_balance"], "csn": r["PAT_ENC_CSN_ID"], "timeline": [{"d": _val(t["d"]), "e": t["e"]} for t in tl], "source": "server"}
        o["claims"] = [{"id": c[0], "seq": c[1], "kind": c[2], "form": c[3], "submitted": _val(c[4]), "status": c[5], "billed": c[6], "paid": c[7],
                        "denied": bool(c[8]), "carc": ("CO-50" if c[9] == "50L" else f"CO-{c[9]}") if c[9] else "", "category": c[10] or ""}
                       for c in con.execute("""SELECT claim_id, claim_seq, claim_kind, form, submit_dt, status, billed_amt, paid_amt, denied, carc, denial_category
                                               FROM claim WHERE account_id = ? AND submit_dt <= CAST(? AS TIMESTAMP) ORDER BY claim_seq""", [aid, end]).fetchall()]
        q = con.execute("SELECT denial_risk, likely_category, fix, risk_after_fix, stage FROM denial_risk WHERE account_id = ?", [aid]).fetchone()
        if q:
            o["risk"] = {"p": q[0], "cat": q[1], "fix": q[2], "after": q[3], "stage": q[4]}
        q = con.execute("SELECT p_recover, expected_recovery, days_to_deadline FROM appeal_priority WHERE account_id = ? ORDER BY expected_recovery DESC LIMIT 1", [aid]).fetchone()
        if q:
            o["appeal"] = {"p": q[0], "exp": q[1], "days": q[2]}
        if r.get("pay_probability") is not None:
            o["prop"] = {"p": r["pay_probability"], "seg": r["segment"]}
        if r.get("cdi_missed"):
            o["cdi"] = r["cdi_indicator"]
        if r.get("charge_missing"):
            o["missing"] = True
        q = con.execute("SELECT evidence FROM account_evidence WHERE account_id = ?", [aid]).fetchone()
        if q and q[0]:
            o["ev"] = json.loads(q[0])
        keep = ("timeline", "risk", "appeal", "prop", "ev", "claims")
        return {k: _val(v) for k, v in o.items() if k not in keep} | {k: o[k] for k in keep if k in o}, 200
    except duckdb.Error as e:
        return {"error": f"Query failed: {e}"}, 400
    finally:
        con.close()


def ids(body) -> tuple[dict, int]:
    """The MRN, the encounter (CSN) and the latest claim of up to 2,000 accounts, for the Operations account list."""
    raw = body.get("ids") if isinstance(body, dict) else None
    if not isinstance(raw, list):
        return {"error": "Send ids, a list of account ids."}, 400
    want = []
    for v in raw[:2000]:
        try:
            want.append(int(v))
        except (TypeError, ValueError):
            continue
    if not want:
        return {"rows": {}}, 200
    if not DB_PATH.exists():
        return {"error": "The revenue cycle database has not been built."}, 503
    con = _conn()
    try:
        end = f"{_as_of(con)} 23:59:59"
        q = """WITH w AS (SELECT unnest(?::BIGINT[]) AS account_id),
               c AS (SELECT account_id, arg_max(claim_id, claim_seq) AS claim_id, count(*) AS n FROM claim
                     WHERE account_id IN (SELECT account_id FROM w) AND submit_dt <= CAST(? AS TIMESTAMP) GROUP BY account_id)
               SELECT a.account_id, a.mrn, a.PAT_ENC_CSN_ID, a.bill_system, c.claim_id, c.n
               FROM account a JOIN w USING (account_id) LEFT JOIN c USING (account_id)"""
        rows = {str(r[0]): {"mrn": r[1], "csn": _val(r[2]), "bill": r[3], "claim": _val(r[4]), "claims": int(r[5] or 0)}
                for r in con.execute(q, [want, end]).fetchall()}
        return {"rows": rows}, 200
    except duckdb.Error as e:
        return {"error": f"Query failed: {e}"}, 400
    finally:
        con.close()
