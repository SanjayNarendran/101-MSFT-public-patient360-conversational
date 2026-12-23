"""Read-only DuckDB tools and display tools for the revenue cycle Copilot.

Data tools query apps/rcm/data/rcm.duckdb (read-only). Display tools draw in the chat: a finding's pre-built chart
(show_finding), an account card (show_account) or a new chart in the app's own style (draw_figure). Every number in an
answer must come from a tool call.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb

RCM_DIR = Path(__file__).resolve().parents[1]
DB_PATH = RCM_DIR / "data" / "rcm.duckdb"
MAX_ROWS = 80
AS_OF = "2026-07-15"

FORBIDDEN_SQL = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|CALL|INSTALL|LOAD|SET)\b", re.I)

SCHEMA = """Main tables (DuckDB; dates are DATE/TIMESTAMP; money in dollars; rates are fractions 0-1):
- account: one row per hospital account (bill_system 'HB') or professional visit ('PB'), Jan 2024 to 2026-07-15.
  account_id, chart_linked (true = an Epic patient with a chart), patient_name, mrn, age, facility_code, patient_class
  ('Inpatient','Observation','Emergency','Outpatient surgery','Outpatient imaging','Infusion and oncology','Outpatient clinic','Professional'),
  service_line, drg, drg_name, drg_weight, proc_code, proc_desc, admit_dt, disch_dt, los, attending_name, payer_id, payer_name, fin_class
  ('Commercial','Medicare','Medicare Advantage','Medicaid','Managed Medicaid',"Workers' comp",'Self-pay'), plan_type, gross_charges,
  expected_allowed (contract expected payment), patient_resp, auth_required, auth_status, elig_verified, registration_error,
  cdi_query, cdi_outcome, cdi_missed (model-flagged documentation opportunity), cdi_indicator, coding_days, charge_lag_days,
  charge_missing (documented service with no charge), claim_edit, edit_type, edit_overridden, ch_rejected, final_bill_dt, adjud_dt,
  denied, denial_category, carc, denied_amt, ins_paid_primary, under_amt (underpaid variance), patient_balance_orig, pt_paid_total,
  payment_plan, charity_amt, bad_debt_amt, presumptive_charity, status (state on the as-of day), balance, patient_balance,
  insurance_balance, days_since_service, denial_risk, likely_category, fix, risk_after_fix (model scores for unbilled and in-flight
  claims), pay_probability, segment (propensity for open patient balances). Outcomes after 2026-07-15 are NULL.
- claim: one row per submission (claim_kind 'Original','Corrected','Secondary'): claim_id, account_id, payer_id,
  submit_dt, adjud_dt, edit_hold, edit_type, rejected, billed_amt, expected_amt, paid_amt, denied_amt, denied, carc,
  denial_category, first_pass_clean, status ('Paid','Denied','Pending').
- denial: denial_id, account_id, payer_id, denial_dt, category, carc ('50L' = level of care), rarc, owner, preventable, denied_amt,
  action, appeal_level, action_dt, appeal_deadline, resolution_dt, outcome, recovered_amt, writeoff_amt, status ('Open',
  'Action taken, awaiting payer','Resolved').
- payer (payer_id, payer_name, short_name, fin_class, timely_filing_days, appeal_window_days, contract multiples of Medicare);
  facility (facility_code CMC/CCH/CNS/CWH/CSC/CCI/CBH, facility_name, city, kind); carc_code (carc, label, description, category).
- work_item: open work queue items on the as-of day: item_id, wq_id, queue, team, account_id (or a scheduled case id), denial_id,
  patient_name, payer, facility_code, service, amount, probability, expected_value, priority, deadline, days_left, reason, next_step.
- scheduled_visit: next 21 days with auth_status_today, elig_status_today, p_auth_missing, at_risk_amt.
- Marts: kpi_snapshot (id,label,value,prior,target,target_label,note), kpi_month (system KPIs by month), kpi_month_facility,
  payer_scorecard, ar_aging (fin_class x bucket), ar_aging_payer, ar_status, collection_curve, denial_week, denial_payer_category,
  denial_carc, denial_owner, denial_outcome, appeal_payer_category, dnfb_day (date, facility_code, dnfb_amt), dnfb_reason,
  coding_lag_week, cdi_facility, pb_charge_lag_provider, access_ed_week, auth_missing_month, patient_resp_month, patient_cash_month,
  ledger_day (date, payer_id, facility_code, fin_class, flow, kind, amount; kind 'cash' for collections).
- Models: denial_risk, model_card, model_calibration, model_importance, drift_alert (early warnings), days_to_pay_week,
  cash_forecast, cash_backtest, underpayment_pattern, underpayment_month, propensity, presumptive_charity, appeal_priority,
  coding_backlog_forecast, charge_gap, finding (pre-built findings with id, title, body, owner, action, impact).
- Benchmarks: benchmark_published. If public CMS downloads succeeded, also benchmark_ma_hospital and benchmark_ma_drg.
Fiscal year FY2026 runs 2025-10-01 to 2026-09-30; FYTD ends 2026-07-15."""


def _conn():
    return duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": False})


def _rows(cur, limit=MAX_ROWS):
    cols = [d[0] for d in cur.description]
    rows = cur.fetchmany(limit + 1)
    return cols, [dict(zip(cols, r)) for r in rows[:limit]], len(rows) > limit


def run_sql(sql: str) -> dict:
    q = (sql or "").strip().rstrip(";")
    if not q:
        return {"ok": False, "error": "Provide a SELECT or WITH query."}
    if not re.match(r"^(SELECT|WITH)\b", q, re.I) or FORBIDDEN_SQL.search(q):
        return {"ok": False, "error": "Only read-only SELECT or WITH queries are allowed."}
    try:
        with _conn() as con:
            statements = con.extract_statements(q)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                return {"ok": False, "error": "Provide a single read-only query."}
            cols, recs, trunc = _rows(con.execute(q))
        return {"ok": True, "columns": cols, "row_count": len(recs), "truncated": trunc, "rows": recs}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"SQL error: {e}"}


def get_kpis(facility_code: str | None = None) -> dict:
    con = _conn()
    try:
        _, snap, _ = _rows(con.execute("SELECT id, label, value, prior, target, target_label, note FROM kpi_snapshot"))
        if facility_code and facility_code.upper() != "ALL":
            _, month, _ = _rows(con.execute("SELECT * FROM kpi_month_facility WHERE facility_code = ? ORDER BY month", [facility_code.upper()]), 40)
        else:
            _, month, _ = _rows(con.execute("SELECT * FROM kpi_month ORDER BY month"), 40)
        return {"ok": True, "as_of": AS_OF, "snapshot_fytd": snap, "monthly": month}
    finally:
        con.close()


def get_payer(payer: str | None = None) -> dict:
    con = _conn()
    try:
        if not payer or payer.upper() == "ALL":
            _, sc, _ = _rows(con.execute("SELECT * FROM payer_scorecard ORDER BY net_revenue DESC"))
            return {"ok": True, "scorecard": sc}
        row = con.execute("SELECT payer_id FROM payer WHERE lower(payer_name) LIKE lower(?) OR lower(short_name) LIKE lower(?) OR CAST(payer_id AS VARCHAR) = ? LIMIT 1",
                          [f"%{payer}%", f"%{payer}%", str(payer)]).fetchone()
        if not row:
            return {"ok": False, "error": f"No payer matches '{payer}'."}
        pid = row[0]
        _, sc, _ = _rows(con.execute("SELECT * FROM payer_scorecard WHERE payer_id = ?", [pid]))
        _, cats, _ = _rows(con.execute("SELECT denial_category, rate FROM denial_payer_category WHERE payer_id = ? ORDER BY rate DESC", [pid]))
        _, dtp, _ = _rows(con.execute("SELECT week, dtp FROM days_to_pay_week WHERE payer_id = ? AND week >= DATE '2025-10-01' ORDER BY week", [pid]), 60)
        _, alerts, _ = _rows(con.execute("SELECT * FROM drift_alert WHERE payer_id = ?", [pid]))
        _, appeals, _ = _rows(con.execute("SELECT category, n, overturn_rate, amt, rec FROM appeal_payer_category WHERE payer_id = ?", [pid]))
        return {"ok": True, "scorecard": sc, "denial_rate_by_category_fytd": cats, "median_days_to_pay_by_week": dtp, "early_warnings": alerts, "appeals": appeals}
    finally:
        con.close()


def get_denials(group_by: str = "category", payer: str | None = None, facility_code: str | None = None, category: str | None = None,
                start: str = "2025-10-01", end: str = AS_OF) -> dict:
    allowed = {"category": "d.category", "carc": "d.carc", "payer": "p.short_name", "facility": "a.facility_code", "owner": "d.owner",
               "month": "strftime(d.denial_dt, '%Y-%m')", "service_line": "a.service_line", "patient_class": "a.patient_class", "outcome": "d.outcome"}
    g = allowed.get(group_by, "d.category")
    where = ["d.denial_dt BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"]
    params = [start, end]
    if payer:
        where.append("(lower(p.short_name) LIKE lower(?) OR lower(p.payer_name) LIKE lower(?))")
        params += [f"%{payer}%", f"%{payer}%"]
    if facility_code and facility_code.upper() != "ALL":
        where.append("a.facility_code = ?")
        params.append(facility_code.upper())
    if category:
        where.append("lower(d.category) LIKE lower(?)")
        params.append(f"%{category}%")
    sql = f"""SELECT {g} AS grp, COUNT(*) AS denials, ROUND(SUM(d.denied_amt), 0) AS denied_amt,
                     ROUND(SUM(COALESCE(d.recovered_amt, 0)), 0) AS recovered_amt, ROUND(SUM(COALESCE(d.writeoff_amt, 0)), 0) AS writeoff_amt,
                     SUM(CASE WHEN d.status <> 'Resolved' THEN 1 ELSE 0 END) AS still_open,
                     ROUND(AVG(CASE WHEN d.preventable THEN 1.0 ELSE 0 END), 3) AS preventable_share
              FROM denial d JOIN account a USING (account_id) JOIN payer p ON p.payer_id = d.payer_id
              WHERE {' AND '.join(where)} GROUP BY 1 ORDER BY denied_amt DESC"""
    con = _conn()
    try:
        _, rows, trunc = _rows(con.execute(sql, params), 60)
        return {"ok": True, "group_by": group_by, "period": [start, end], "rows": rows, "truncated": trunc}
    finally:
        con.close()


def get_work_items(queue: str | None = None, team: str | None = None, payer: str | None = None, facility_code: str | None = None,
                   chart_linked_only: bool = False, limit: int = 20) -> dict:
    where, params = ["1=1"], []
    if queue:
        where.append("(lower(queue) LIKE lower(?) OR wq_id = ?)")
        params += [f"%{queue}%", queue.upper()]
    if team:
        where.append("lower(team) LIKE lower(?)")
        params.append(f"%{team}%")
    if payer:
        where.append("lower(payer) LIKE lower(?)")
        params.append(f"%{payer}%")
    if facility_code and facility_code.upper() != "ALL":
        where.append("facility_code = ?")
        params.append(facility_code.upper())
    if chart_linked_only:
        where.append("chart_linked")
    con = _conn()
    try:
        _, summary, _ = _rows(con.execute(f"SELECT wq_id, queue, team, COUNT(*) items, ROUND(SUM(amount),0) amount, ROUND(SUM(expected_value),0) expected_value, "
                                          f"SUM(CASE WHEN days_left <= 7 THEN 1 ELSE 0 END) due_7_days FROM work_item WHERE {' AND '.join(where)} GROUP BY 1,2,3 ORDER BY expected_value DESC", params), 20)
        _, items, _ = _rows(con.execute(f"SELECT item_id, queue, team, account_id, patient_name, chart_linked, payer, facility_code, service, service_desc, amount, probability, "
                                        f"expected_value, deadline, days_left, reason, next_step FROM work_item WHERE {' AND '.join(where)} ORDER BY priority DESC LIMIT ?",
                                        params + [max(1, min(int(limit or 20), 50))]), 50)
        return {"ok": True, "as_of": AS_OF, "queues": summary, "items": items}
    finally:
        con.close()


def get_account(account_id: int) -> dict:
    con = _conn()
    try:
        _, acc, _ = _rows(con.execute("SELECT * FROM account WHERE account_id = ?", [int(account_id)]), 1)
        if not acc:
            _, sv, _ = _rows(con.execute("SELECT * FROM scheduled_visit WHERE case_id = ?", [int(account_id)]), 1)
            if sv:
                return {"ok": True, "scheduled_visit": sv[0]}
            return {"ok": False, "error": f"No account {account_id}."}
        _, claims, _ = _rows(con.execute("SELECT * FROM claim WHERE account_id = ? ORDER BY submit_dt", [int(account_id)]), 10)
        _, dens, _ = _rows(con.execute("SELECT d.*, c.description AS carc_description FROM denial d LEFT JOIN carc_code c USING (carc) WHERE account_id = ?", [int(account_id)]), 5)
        _, work, _ = _rows(con.execute("SELECT queue, reason, next_step, deadline, expected_value FROM work_item WHERE account_id = ?", [int(account_id)]), 5)
        ev = con.execute("SELECT evidence FROM account_evidence WHERE account_id = ?", [int(account_id)]).fetchone()
        _, ap, _ = _rows(con.execute("SELECT p_recover, expected_recovery, days_to_deadline FROM appeal_priority WHERE account_id = ?", [int(account_id)]), 2)
        return {"ok": True, "as_of": AS_OF, "account": acc[0], "claims": claims, "denials": dens, "open_work": work,
                "appeal_model": ap, "chart_evidence": json.loads(ev[0]) if ev else None}
    finally:
        con.close()


def get_early_warnings() -> dict:
    con = _conn()
    try:
        _, alerts, _ = _rows(con.execute("SELECT * FROM drift_alert ORDER BY excess_denied DESC"))
        _, slow, _ = _rows(con.execute("""WITH w AS (SELECT payer_id, week, dtp FROM days_to_pay_week)
            SELECT p.short_name AS payer, ROUND(median(CASE WHEN week BETWEEN DATE '2025-10-01' AND DATE '2026-03-31' THEN dtp END),1) AS days_oct_mar,
                   ROUND(median(CASE WHEN week >= DATE '2026-05-01' THEN dtp END),1) AS days_since_may
            FROM w JOIN payer p USING (payer_id) GROUP BY 1 ORDER BY days_since_may - days_oct_mar DESC"""))
        _, under, _ = _rows(con.execute("SELECT * FROM underpayment_pattern"))
        return {"ok": True, "denial_shifts": alerts, "days_to_pay_by_payer": slow, "underpayment_patterns": under,
                "method": "Weekly binomial test of the last 5 weeks against a 26-week baseline (z > 5 and at least 1.7x), replayed week by week; days to pay compared to the October-March median."}
    finally:
        con.close()


def get_forecast() -> dict:
    con = _conn()
    try:
        _, fc, _ = _rows(con.execute("SELECT * FROM cash_forecast ORDER BY week_end"))
        _, bt, _ = _rows(con.execute("SELECT * FROM cash_backtest ORDER BY week_end"))
        _, recent, _ = _rows(con.execute("SELECT date_trunc('week', date) + INTERVAL 5 DAY AS week_end, ROUND(SUM(amount),0) AS cash FROM ledger_day WHERE kind = 'cash' AND date > DATE '2026-01-15' GROUP BY 1 ORDER BY 1"), 40)
        _, backlog, _ = _rows(con.execute("SELECT * FROM coding_backlog_forecast WHERE date IN (SELECT max(date) FROM coding_backlog_forecast) ORDER BY added_coders"))
        return {"ok": True, "cash_forecast_13_weeks": fc, "backtest_from_2026_04_15": bt, "recent_weekly_cash": recent, "coding_backlog_in_6_weeks": backlog}
    finally:
        con.close()


def get_finding(finding_id: str | None = None) -> dict:
    con = _conn()
    try:
        if finding_id:
            _, rows, _ = _rows(con.execute("SELECT id, pillar, title, body, metrics, owner, action, impact, ask FROM finding WHERE id = ?", [finding_id]))
        else:
            _, rows, _ = _rows(con.execute("SELECT id, pillar, roles, severity, title, owner, impact FROM finding ORDER BY rank"))
        # the app shows the forecasts on Insights and the work on Operational Intelligence; the data keeps the old pillar names
        tab = {"Intelligence": "Insights", "Operations": "Operational Intelligence"}
        for r in rows:
            if isinstance(r, dict) and r.get("pillar") in tab:
                r["pillar"] = tab[r["pillar"]]
        return {"ok": True, "findings": rows}
    finally:
        con.close()


DATA_TOOLS = {
    "query_rcm_sql": lambda a: run_sql(a.get("sql", "")),
    "get_kpis": lambda a: get_kpis(a.get("facility_code")),
    "get_payer": lambda a: get_payer(a.get("payer")),
    "get_denials": lambda a: get_denials(a.get("group_by", "category"), a.get("payer"), a.get("facility_code"), a.get("category"),
                                         a.get("start", "2025-10-01"), a.get("end", AS_OF)),
    "get_work_items": lambda a: get_work_items(a.get("queue"), a.get("team"), a.get("payer"), a.get("facility_code"), bool(a.get("chart_linked_only")), a.get("limit", 20)),
    "get_account": lambda a: get_account(a.get("account_id")),
    "get_early_warnings": lambda a: get_early_warnings(),
    "get_forecast": lambda a: get_forecast(),
    "list_findings": lambda a: get_finding(a.get("finding_id")),
}


def execute_data_tool(name: str, args: dict) -> dict:
    fn = DATA_TOOLS.get(name)
    if not fn:
        return {"ok": False, "error": f"Unknown tool {name}"}
    try:
        return fn(args or {})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _explore_meta(con) -> dict:
    meta: dict = {}
    for cube, view, kind, col, label, typ, expr in con.execute("SELECT cube, view, kind, col, label, type, expr FROM explore_meta").fetchall():
        m = meta.setdefault(cube, {"view": view, "dims": {}, "measures": {}, "label": cube, "grain": ""})
        if kind == "dim":
            m["dims"][col] = label
        elif kind in ("measure", "ratio"):
            m["measures"][col] = {"label": label, "fmt": typ, "expr": expr}
        elif kind == "cube":
            m["label"], m["grain"] = label, expr or ""
    return meta


def pivot(args: dict) -> dict:
    """Group an Explore subject area the way the Explore tab does; returns the config for the page and the numbers."""
    con = _conn()
    try:
        meta = _explore_meta(con)
        cube = args.get("cube")
        if cube not in meta:
            return {"ok": False, "error": f"cube must be one of {sorted(meta)}"}
        m = meta[cube]
        rows = [r for r in (args.get("rows") or []) if r][:3]
        cols = args.get("cols") or None
        measure = args.get("measure")
        bad = [d for d in rows + ([cols] if cols else []) if d not in m["dims"]]
        if not rows or bad:
            return {"ok": False, "error": f"rows (1 to 3) and cols must be dimensions of {cube}: {sorted(m['dims'])}"}
        if measure not in m["measures"]:
            return {"ok": False, "error": f"measure must be one of {sorted(m['measures'])} for {cube}"}
        filters = {k: ([str(x) for x in v] if isinstance(v, list) else [str(v)]) for k, v in (args.get("filters") or {}).items()}
        badf = [k for k in filters if k not in m["dims"]]
        if badf:
            return {"ok": False, "error": f"filters must use dimensions of {cube}: {sorted(m['dims'])}"}
        where, params = [], []
        for k, vals in filters.items():
            if vals:
                where.append(f'"{k}" IN ({", ".join("?" for _ in vals)})')
                params += vals
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        expr = m["measures"][measure]["expr"]
        top = con.execute(f'SELECT "{rows[0]}" AS k, {expr} AS v FROM {m["view"]}{clause} GROUP BY ALL ORDER BY v DESC NULLS LAST LIMIT 12', params).fetchall()
        total = con.execute(f"SELECT {expr} FROM {m['view']}{clause}", params).fetchone()[0]
        out = {"ok": True, "cube": cube, "subject": m["label"], "grain": m["grain"], "measure": m["measures"][measure]["label"],
               "fmt": m["measures"][measure]["fmt"], "total": total, "by_" + rows[0]: [{"value": k, "measure": v} for k, v in top]}
        if cols:
            keys = [k for k, _ in top[:8]]
            if keys:
                cells = con.execute(f'SELECT "{rows[0]}", "{cols}", {expr} FROM {m["view"]}{clause}{" AND" if clause else " WHERE"} "{rows[0]}" IN ({", ".join("?" for _ in keys)}) GROUP BY ALL',
                                    params + [str(k) for k in keys]).fetchall()
                out["cells"] = [{"row": a, "col": b, "measure": v} for a, b, v in cells][:120]
        if len(rows) > 1 and top:
            k0 = top[0][0]
            sub_rows = con.execute(f'SELECT "{rows[1]}", {expr} AS v FROM {m["view"]}{clause}{" AND" if clause else " WHERE"} "{rows[0]}" = ? GROUP BY ALL ORDER BY v DESC NULLS LAST LIMIT 8',
                                   params + [str(k0)]).fetchall()
            out[f"{rows[1]}_within_top_{rows[0]}"] = [{"value": a, "measure": v} for a, v in sub_rows]
        return out
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        con.close()


# The Reports tab's library (assets/js/reports.js RCMReports.list()); ids are stable
REPORTS = {
    "close": ("Month-end close package", "Finance and month-end close", "Monthly"),
    "atb": ("Aged trial balance", "Finance and month-end close", "Monthly"),
    "g2n": ("Gross to net", "Finance and month-end close", "Monthly"),
    "cash": ("Cash collections by payer and month", "Finance and month-end close", "Monthly"),
    "writeoffs": ("Write-offs and adjustments by month", "Finance and month-end close", "Monthly"),
    "ar-status": ("Receivables by status", "Business office and denials", "Weekly"),
    "denials": ("Denials by payer and reason code", "Business office and denials", "Monthly"),
    "appeals": ("Open denials near the appeal deadline", "Business office and denials", "Daily"),
    "claims": ("Clean claim, rejection and denial rates by payer", "Business office and denials", "Monthly"),
    "work": ("Work queue aging by team and queue", "Business office and denials", "Weekly"),
    "dnfb": ("Discharged not final billed (DNFB)", "HIM, coding and CDI", "Daily"),
    "cmi": ("Case mix index and length of stay by service line", "HIM, coding and CDI", "Monthly"),
    "auth": ("Authorizations needed in the next 21 days", "Patient access", "Daily"),
    "front-end": ("Front-end denials by hospital and reason", "Patient access", "Monthly"),
    "scorecard": ("Payer scorecard", "Managed care", "Quarterly"),
    "joc": ("Payer joint operating committee packet", "Managed care", "Quarterly"),
    "underpay": ("Underpayments by payer", "Managed care", "Monthly"),
    "payer-mix": ("Payer mix by hospital", "Managed care", "Quarterly"),
    "patient": ("Patient balances by likelihood segment", "Patient financial services", "Weekly"),
    "credits": ("Credit balance and refund worklist", "Patient financial services", "Weekly"),
    "map": ("HFMA MAP Keys scorecard", "Leadership", "Monthly"),
    "denial-trend": ("Denial trend by category, 13 months", "Leadership", "Monthly"),
    "preventable": ("Preventable denials by owning team", "Leadership", "Monthly"),
}


def display(name: str, args: dict) -> tuple[dict, str]:
    """Display tools: return (event for the page, text for the model)."""
    if name == "show_finding":
        res = get_finding(args.get("finding_id"))
        f = (res.get("findings") or [None])[0]
        if not f:
            return {"type": "note", "text": ""}, f"No finding with id {args.get('finding_id')}. Call list_findings for the ids."
        return {"type": "finding", "id": f["id"]}, f"Finding '{f['title']}' shown with its chart. Body: {f['body']} Owner: {f['owner']}. Next step: {f['action']}."
    if name == "show_account":
        res = get_account(args.get("account_id"))
        if not res.get("ok"):
            return {"type": "note", "text": ""}, res.get("error", "Not found")
        return {"type": "account", "id": int(args.get("account_id")), "summary": _account_summary(res)}, "Account card shown. Write two or three sentences on what matters about it."
    if name == "show_pivot":
        res = pivot(args)
        if not res.get("ok"):
            return {"type": "note", "text": ""}, res.get("error", "Could not build the pivot")
        config = {k: args.get(k) for k in ("cube", "rows", "cols", "measure", "filters") if args.get(k) is not None}
        if args.get("title"):
            config["title"] = args["title"]
        return ({"type": "pivot", "config": config, "rows": res.get("by_" + (args.get("rows") or [""])[0], [])[:8], "total": res.get("total"),
                 "measure": res.get("measure"), "fmt": res.get("fmt"), "subject": res.get("subject")},
                "Pivot shown with an Open in Explore button (the user can drill to the rows there). The numbers: " + json.dumps(res, default=str)[:6000]
                + " Read the two or three things that matter; do not repeat the whole table.")
    if name == "show_report":
        rid = args.get("report_id")
        if rid not in REPORTS:
            return {"type": "note", "text": ""}, f"report_id must be one of {sorted(REPORTS)}"
        params = {k: str(v) for k, v in (args.get("params") or {}).items()
                  if re.fullmatch(r"[a-z_]{1,16}", str(k)) and isinstance(v, (str, int)) and str(v) and len(str(v)) <= 60}
        title, aud, cad = REPORTS[rid]
        return ({"type": "report", "id": rid, "params": params, "title": title},
                f"Report card shown for '{title}' ({aud}, usually {cad.lower()}), with a button that opens the paginated report in the Reports tab, "
                "where it prints to PDF and downloads as Excel. Say in one or two sentences what the report holds and who uses it.")
    if name == "draw_figure":
        spec = {k: v for k, v in args.items() if k not in ("purpose",)}
        spec.setdefault("kind", "bars")
        n = len(spec.get("rows") or spec.get("points") or spec.get("series") or [])
        return {"type": "figure", "spec": spec}, f"Figure '{spec.get('title', '')}' drawn ({n} items). Follow it with a short reading of what it shows."
    return {"type": "note", "text": ""}, f"Unknown display tool {name}"


def _account_summary(res: dict) -> dict:
    if "scheduled_visit" in res:
        v = res["scheduled_visit"]
        return {"title": f"{v['patient_name']} · scheduled {v['service_date']}", "lines": [f"{v['proc_desc'] or v['drg_name']}", f"{v['payer_name']} · authorization {v['auth_status_today']}"]}
    a = res["account"]
    lines = [f"{a.get('patient_class')} · {a.get('proc_desc') or a.get('drg_name')}", f"{a.get('payer_name')} · {a.get('status')}",
             f"Charges ${a.get('gross_charges'):,.0f} · expected ${a.get('expected_allowed'):,.0f} · balance ${a.get('balance'):,.0f}"]
    if a.get("denial_risk") is not None:
        lines.append(f"Denial risk {a['denial_risk']:.0%}" + (f"; {a['fix'].lower()} brings it to {a['risk_after_fix']:.0%}" if a.get("fix") else ""))
    return {"title": f"{a.get('patient_name')} · account {a.get('account_id')}", "lines": lines, "chart_linked": bool(a.get("chart_linked"))}


FIG_KINDS = ["bars", "line", "bars_time", "stack", "heat", "table", "dumbbell", "waterfall", "funnel"]
TOOL_SPECS = [
    {"name": "query_rcm_sql", "kind": "data",
     "description": "Run one read-only DuckDB SELECT or WITH query over the revenue cycle database (max 80 rows returned). Prefer the marts for totals. " + SCHEMA,
     "parameters": {"type": "object", "properties": {"sql": {"type": "string"}, "purpose": {"type": "string", "description": "One short line on what the query answers"}}, "required": ["sql"]}},
    {"name": "get_kpis", "kind": "data", "description": "HFMA MAP Key KPIs: FYTD snapshot with prior year and benchmarks, and monthly history (system or one facility_code).",
     "parameters": {"type": "object", "properties": {"facility_code": {"type": "string", "description": "CMC, CCH, CNS, CWH, CSC, CCI, CBH or ALL"}}}},
    {"name": "get_payer", "kind": "data", "description": "Payer scorecard (all payers, or one payer by name or short name) with denial categories, days to pay by week, early warnings and appeal results.",
     "parameters": {"type": "object", "properties": {"payer": {"type": "string"}}}},
    {"name": "get_denials", "kind": "data", "description": "Denials grouped by category, carc, payer, facility, owner, month, service_line, patient_class or outcome, with optional filters and a date range (denial date).",
     "parameters": {"type": "object", "properties": {"group_by": {"type": "string", "enum": ["category", "carc", "payer", "facility", "owner", "month", "service_line", "patient_class", "outcome"]},
                                                    "payer": {"type": "string"}, "facility_code": {"type": "string"}, "category": {"type": "string"},
                                                    "start": {"type": "string", "description": "YYYY-MM-DD"}, "end": {"type": "string"}}}},
    {"name": "get_work_items", "kind": "data", "description": "Open work queue items on the as-of day ranked by priority (expected value x urgency), with a summary by queue. Filter by queue name or WQ id, team, payer, facility, or Epic-chart patients only.",
     "parameters": {"type": "object", "properties": {"queue": {"type": "string"}, "team": {"type": "string"}, "payer": {"type": "string"}, "facility_code": {"type": "string"},
                                                    "chart_linked_only": {"type": "boolean"}, "limit": {"type": "integer"}}}},
    {"name": "get_account", "kind": "data", "description": "Everything about one account (or a scheduled case id): facts, claims, denials with CARC text, open work, model scores and, for Epic patients, chart evidence (diagnoses, note and report excerpts, labs). Use it before drafting an appeal letter.",
     "parameters": {"type": "object", "properties": {"account_id": {"type": "integer"}}, "required": ["account_id"]}},
    {"name": "get_early_warnings", "kind": "data", "description": "Payer and process behaviour shifts found by the weekly tests (with detection dates and lead time over a monthly report), days to pay by payer, and underpayment patterns.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "get_forecast", "kind": "data", "description": "13-week cash forecast (P10, P50, P90), its backtest from 15 April 2026, recent weekly cash, and the coding backlog forecast in six weeks with 0-4 added coders.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "list_findings", "kind": "data", "description": "The automatic findings computed at build time (ids, titles, owners, impact); pass finding_id for one finding's full text.",
     "parameters": {"type": "object", "properties": {"finding_id": {"type": "string"}}}},
    {"name": "show_finding", "kind": "display", "description": "Show a pre-built finding in the chat with its chart, instantly. Use it when a question matches a finding (call list_findings first if unsure of the id).",
     "parameters": {"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]}},
    {"name": "show_pivot", "kind": "display",
     "description": ("Show a pivot table from the Explore tab in the chat, with an Open in Explore button where the user can expand it, filter it "
                     "and drill to the accounts behind any number, then take it to Excel. Use it for breakdowns such as 'denials by payer and reason', "
                     "'AR by financial class and aging', 'payer mix by hospital', 'clean claim rate by payer'. Subject areas (cube) and their dimensions: "
                     "ar (hospital, payer, fin_class, patient_class, status, aging; measures accounts, balance, insurance_balance, patient_balance); "
                     "denials (month 'YYYY-MM', fiscal_year 'FY2026', hospital, payer, fin_class, patient_class, reason (CARC label such as 'CO-197 ...'), "
                     "category, owner, preventable ('Preventable' or 'Clinical or payer decision'); measures denials, denied, recovered, written_off, "
                     "to_patient, open_amt, open_n, ratios recovery_rate, writeoff_rate); revenue (month, fiscal_year, hospital, payer, fin_class, "
                     "patient_class; measures accounts, gross_charges, expected_payment, contractual, patient_resp, ip_cases, drg_weight_sum, los_days, "
                     "ratios net_to_gross, cmi, alos); service (quarter 'FY2026 Q3', fiscal_year, hospital, fin_class, patient_class, service_line; same "
                     "measures and ratios as revenue except patient_resp); claims (month, fiscal_year, hospital, payer, fin_class, patient_class, form; "
                     "measures claims, billed_amt, expected_amt, clean, denied_n, rejected_n, edited_n, ratios clean_rate, denial_rate, rejection_rate); "
                     "ledger (month, fiscal_year, hospital, payer, fin_class, flow, kind 'Cash'|'Adjustment'|'Charges'|'Revenue'; measure amount); work "
                     "(team, queue, hospital, payer, due, age; measures items, amount, expected_value); patient (hospital, fin_class, plan_type, segment, "
                     "balance_band, payment_plan, portal; measures accounts, patient_balance, expected, ratio collect_rate). Hospitals are full names "
                     "('Contoso Medical Center'); payers are short names ('UHC MA', 'Humana MA', 'BCBS'). The tool returns the numbers."),
     "parameters": {"type": "object", "properties": {
         "cube": {"type": "string", "enum": ["ar", "denials", "revenue", "service", "claims", "ledger", "work", "patient"]},
         "rows": {"type": "array", "items": {"type": "string"}, "description": "1 to 3 row dimensions, outermost first"},
         "cols": {"type": "string", "description": "optional column dimension with few values (aging, fiscal_year, fin_class, kind, due)"},
         "measure": {"type": "string"}, "filters": {"type": "object", "description": "dimension -> list of values, e.g. {\"fiscal_year\": [\"FY2026\"]}"},
         "title": {"type": "string"}}, "required": ["cube", "rows", "measure"]}},
    {"name": "show_report", "kind": "display",
     "description": ("Show a card for one of the Reports tab's paginated reports, with a button that opens it ready to print as PDF or download "
                     "for Excel. Use it when someone asks for a recurring report, a month-end document, a payer packet or something to send. "
                     "Reports: close (month-end close package), atb (aged trial balance), g2n (gross to net), cash (cash collections by payer "
                     "and month), writeoffs, ar-status (receivables by status), denials (by payer and reason code), appeals (open denials near "
                     "the appeal deadline), claims (clean claim, rejection and denial rates), work (work queue aging), dnfb, cmi (case mix and "
                     "length of stay by service line), auth (authorizations needed in the next 21 days), front-end (front-end denials), "
                     "scorecard (payer scorecard), joc (payer joint operating committee packet), underpay (underpayments), payer-mix, patient "
                     "(patient balances by likelihood), credits (credit balance and refund worklist), map (HFMA MAP Keys scorecard), "
                     "denial-trend (13 months), preventable (preventable denials by owning team)."),
     "parameters": {"type": "object", "properties": {
         "report_id": {"type": "string", "enum": sorted(REPORTS)},
         "params": {"type": "object", "description": ("optional: hospital (full name), fy ('FY2026'), fc (financial class), payer (short name, "
                                                       "e.g. for joc), month ('2026-06', the close month for close; it defaults to the last full "
                                                       "month, June 2026)")}},
         "required": ["report_id"]}},
    {"name": "show_account", "kind": "display", "description": "Show an account card in the chat with a button that opens the full account drawer.",
     "parameters": {"type": "object", "properties": {"account_id": {"type": "integer"}}, "required": ["account_id"]}},
    {"name": "draw_figure", "kind": "display",
     "description": ("Draw a chart in the chat in the app's style. kind: bars (rows:[{label,value,highlight}]), line (series:[{name,points:[{x:'YYYY-MM-DD',y}]}], "
                     "marker:{x,label}), bars_time (points:[{x:'YYYY-MM-01',y}]), stack (keys:[...], rows:[{x, key:value}]), heat (rows:[...], cols:[...], values:[[...]]), "
                     "dumbbell (rows:[{label,from,to}], fromLabel, toLabel), waterfall (steps:[{label,value,total}]), funnel (rows:[{label,value}]), "
                     "table (columns:[{key,label,fmt,num}], rows:[...]). fmt: usd, pct (fractions), days, num. Keep 3-15 items; label payers with short names."),
     "parameters": {"type": "object", "properties": {"kind": {"type": "string", "enum": FIG_KINDS}, "title": {"type": "string"}, "subtitle": {"type": "string"},
                                                    "fmt": {"type": "string", "enum": ["usd", "pct", "days", "num"]}, "rows": {"type": "array", "items": {"type": "object"}},
                                                    "points": {"type": "array", "items": {"type": "object"}}, "series": {"type": "array", "items": {"type": "object"}},
                                                    "keys": {"type": "array", "items": {"type": "string"}}, "cols": {"type": "array", "items": {"type": "string"}},
                                                    "values": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}, "steps": {"type": "array", "items": {"type": "object"}},
                                                    "columns": {"type": "array", "items": {"type": "object"}}, "marker": {"type": "object"},
                                                    "fromLabel": {"type": "string"}, "toLabel": {"type": "string"}},
                    "required": ["kind", "title"]}},
]
TOOL_BY_NAME = {t["name"]: t for t in TOOL_SPECS}
