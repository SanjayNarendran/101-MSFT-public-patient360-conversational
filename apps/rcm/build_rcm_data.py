"""Build the revenue cycle dataset for apps/rcm.

Reads the repository's Epic Clarity tables, clinical documents and crosswalks (read-only), downloads the public CMS
files once into data/raw/rcm/, simulates the revenue cycle, trains the models and writes:

    apps/rcm/data/rcm.duckdb      every table, for the Copilot tools and for loading into Fabric
    apps/rcm/assets/data.js       what the dashboard draws (window.RCM_DATA)
    apps/rcm/assets/accounts.js   account details for the drawer (window.RCM_ACCOUNTS)
    apps/rcm/assets/explore.js    pivots for Explore and Reports
    apps/rcm/assets/js/icons.js   local SVG sprite
    data/generated/rcm/clarity/   Epic Clarity-style tables (Parquet) for the Fabric lakehouse

Run (about four minutes):
    .venv/bin/python apps/rcm/build_rcm_data.py
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from rcm.build import evidence, explore, insights, ledger, marts, models, operations, public  # noqa: E402
from rcm.build import reference as R  # noqa: E402
from rcm.build import simulate as S  # noqa: E402
from rcm.tools.build_icons import build_sprite  # noqa: E402

ROOT = HERE.parents[1]
DATA = HERE / "data"
ASSETS = HERE / "assets"
BRONZE = ROOT / "data" / "generated" / "rcm" / "clarity"
T0 = time.time()


def log(msg):
    print(f"[{time.time() - T0:6.1f}s] {msg}", flush=True)


def clean(v):
    if v is None:
        return None
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, 4)
    if isinstance(v, (pd.Timestamp, datetime)):
        return None if pd.isna(v) else (v.date().isoformat() if v.hour == 0 and v.minute == 0 and v.second == 0 else v.isoformat(sep=" ", timespec="minutes"))
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, np.datetime64):
        return clean(pd.Timestamp(v)) if not np.isnat(v) else None
    if isinstance(v, pd.Period):
        return v.start_time.date().isoformat()
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [clean(x) for x in v]
    if v is pd.NaT:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def rows(df: pd.DataFrame, cols=None) -> list[dict]:
    if df is None or not len(df):
        return []
    d = df[cols] if cols else df
    return [clean(r) for r in d.to_dict("records")]


def main(*, offline=False):
    for path, step in [(S.RAW / "encounters.csv", "01"), (S.CLARITY / "PATIENT.csv.gz", "02"),
                       (S.CROSSWALK / "imaging_orders.csv", "02"), (S.DOCS / "document_index.csv", "11")]:
        if not path.is_file():
            raise SystemExit(f"Missing {path.relative_to(ROOT)}. Run setup step {step} first (apps/rcm/README.md).")
    DATA.mkdir(exist_ok=True)
    build_sprite()
    log("Public CMS files")
    pub = public.load_all(offline=offline)
    log(f"  {pub['status']}")
    weights = dict(zip(pub["table5"].drg, pub["table5"].weight)) if pub["table5"] is not None else None
    rng = np.random.default_rng(R.SEED)
    ref = S.reference_frames(weights)
    log("Chart-linked core accounts")
    core = S.core_accounts(ref, rng)
    log(f"  {len(core):,} accounts from the Epic visits")
    vol = S.volume_accounts(ref, rng)
    log(f"  {len(vol):,} system-scale accounts")
    a = S.assemble(ref, core, vol, rng)
    a = S.front_end(a, rng)
    a = S.mid_cycle(a, rng)
    a, den = S.adjudicate(a, rng)
    a = S.payments(a, den, rng)
    log(f"Simulated {len(a):,} accounts, {len(den):,} denials")

    state = ledger.state_at(a, den)
    flows = ledger.daily_flows(a)
    claims = ledger.claims_table(a, den)
    dnfb = ledger.dnfb_daily(a, "2024-06-30")
    log(f"Ledger: {len(claims):,} claims, {len(flows):,} daily flow rows")

    K, H = marts.kpis(a, den, claims, state, flows, dnfb)
    kpi_sl, ar_sl = marts.slices(a, den, claims, flows)
    cl_m = marts.claims_month(a, claims)
    log("KPI tiles and month-end AR by hospital and payer")
    fac_m = marts.facility_monthly(a, claims, dnfb)
    ar = marts.ar_snapshot(a, state)
    curves = marts.collection_curves(a, flows)
    dm = marts.denial_marts(a, den, claims)
    payers = marts.payer_scorecard(a, den, claims, state, flows)
    mid = marts.midcycle(a, dnfb, state)
    acc_m = marts.access(a, claims)
    pf = marts.patient_finance(a, flows, state)
    bench = marts.benchmarks(pub, K)
    sched = marts.scheduled_cases(a, np.random.default_rng(R.SEED + 11))
    log("Marts built")

    risk = models.denial_model(a, den, state)
    log(f"Denial model AUC {risk['card']['auc']} on {risk['card']['validation_rows']:,} validation claims; scored {risk['card']['scored']:,}")
    drift = models.payer_drift(a, den)
    log(f"Payer drift: {len(drift['alerts'])} alerts, {len(drift['slow_payers'])} slower payers")
    fc = models.cash_forecast(a, den, flows, S.AS_OF)
    t_bt = pd.Timestamp("2026-04-15")
    bt = models.cash_forecast(a, den, flows, t_bt)
    actual = models.actual_weekly_cash(flows)
    bt = bt.assign(actual=bt.week_end.map(actual))
    bt_ok = bt.dropna(subset=["actual"])
    bt_ok = bt_ok[bt_ok.week_end <= S.AS_OF - pd.Timedelta(days=4)]
    mape = float((abs(bt_ok.p50 - bt_ok.actual) / bt_ok.actual).mean())
    cash = {"forecast": fc, "backtest": bt, "backtest_mape": mape, "actual": actual[(actual.index > S.AS_OF - pd.Timedelta(weeks=26)) & (actual.index <= S.AS_OF - pd.Timedelta(days=4))]}
    log(f"Cash forecast 13 weeks P50 ${fc.p50.sum() / 1e6:.0f}M; backtest MAPE {mape:.1%}")
    under = models.underpayments(a, state)
    prop = models.propensity(a, state)
    appeal = models.appeal_model(a, den, state)
    backlog = models.coding_backlog(a, dnfb)
    log(f"Propensity AUC {prop['card']['auc']}, appeal AUC {appeal['card']['auc']}, {len(under['patterns'])} underpayment patterns")

    work = operations.build(a, den, claims, state, risk["scores"], appeal["scores"], under["open"], prop["scores"], sched, mid["unbilled_reason"])
    qflow = operations.queue_flow(a, den, claims)
    log(f"Work queues: {len(work):,} open items, ${work.amount.sum() / 1e6:.0f}M")

    ctx = dict(a=a, den=den, kpis=K, drift=drift, risk=risk, cash=cash, under=under, prop=prop, mid=mid, sched=sched, work=work,
               backlog=backlog, access=acc_m, curves=curves, payers=payers, bench=bench)
    findings = insights.build(ctx)
    log(f"Findings: {len(findings)}")

    docs = evidence.load_docs()
    gaps = evidence.charge_gaps(a, docs)

    # accounts shown in the app (work lists, model lists, findings)
    top_work = work.groupby("wq_id").head(150)
    shown = set(top_work.account_id[top_work.account_id < 9_000_000_000]) if len(top_work) else set()
    shown |= set(risk["scores"].sort_values("at_risk_amt", ascending=False).head(200).account_id)
    shown |= set(a[a.chart_linked & (a.denied | a.cdi_missed | a.charge_missing) & (a.disch_dt >= "2025-10-01")].account_id.head(400))
    shown |= set(gaps.account_id) if len(gaps) else set()
    shown = {int(x) for x in shown if x >= 4_000_000_000}
    ev = evidence.account_evidence(a, shown, docs)
    log(f"Account details: {len(shown):,} accounts, chart evidence for {len(ev):,}")

    write_duckdb(a, den, claims, state, flows, dnfb, H, K, fac_m, ar, curves, dm, payers, mid, acc_m, pf, bench, sched, risk, drift, cash,
                 under, prop, appeal, backlog, work, qflow, findings, gaps, ev)
    write_bundle(a, den, claims, state, H, K, fac_m, ar, curves, dm, payers, mid, acc_m, pf, bench, sched, risk, drift, cash,
                 under, prop, appeal, backlog, work, qflow, findings, gaps, ev, shown, pub, core, cl_m, kpi_sl, ar_sl, len(docs))
    write_bronze(a, den, claims, ref)
    log("Done")


def account_table(a, state, risk, prop):
    cols = ["account_id", "bill_system", "chart_linked", "PAT_ID", "PAT_ENC_CSN_ID", "patient_name", "mrn", "sex", "age", "zip", "facility_code",
            "department", "patient_class", "service_line", "drg", "drg_name", "drg_weight", "drg_initial", "proc_code", "proc_desc", "admit_dt", "disch_dt", "los",
            "attending_prov_id", "attending_name", "payer_id", "payer_name", "fin_class", "plan_id", "plan_type", "secondary_payer_id",
            "gross_charges", "medicare_ref", "expected_allowed", "patient_resp", "auth_required", "auth_status", "elig_verified", "registration_error",
            "estimate_given", "pos_collected", "cdi_reviewed", "cdi_query", "cdi_outcome", "cdi_missed", "cdi_indicator", "coding_days", "charge_lag_days",
            "charge_missing", "late_charge", "claim_edit", "edit_type", "edit_overridden", "ch_rejected", "final_bill_dt", "adjud_dt", "denied",
            "denial_category", "carc", "denied_amt", "allowed_paid", "ins_paid_primary", "ins_pay_dt", "underpaid_frac", "under_amt", "sec_paid",
            "patient_balance_orig", "first_statement_dt", "pt_paid_total", "payment_plan", "charity_amt", "bad_debt_amt", "presumptive_charity", "adi_decile", "portal_active",
            "order_proc_id", "accession", "report_doc_id"]
    t = a[cols].copy()
    # censor what was not yet known on the as-of day (the simulation knows every outcome; the app must not)
    asof = S.AS_OF + pd.Timedelta(hours=23, minutes=59)
    future_adj = ~(a.adjud_dt <= asof).values
    for c in ["denied", "denial_category", "carc", "denied_amt", "allowed_paid", "ins_paid_primary", "ins_pay_dt", "adjud_dt", "underpaid_frac", "under_amt"]:
        if t[c].dtype == bool:
            t[c] = t[c].astype("boolean")
        t.loc[future_adj, c] = None
    t.loc[~(a.final_bill_dt <= asof).values, "final_bill_dt"] = pd.NaT
    t.loc[~(a.sec_pay_dt <= asof).values, "sec_paid"] = None
    t.loc[~(a.first_statement_dt <= asof).values, "patient_balance_orig"] = None
    t.loc[~(a.first_statement_dt <= asof).values, "first_statement_dt"] = pd.NaT
    t.loc[~(a.pt_pay_dt <= asof).values, "pt_paid_total"] = 0.0
    t.loc[~(a.charity_dt <= asof).values, "charity_amt"] = 0.0
    t.loc[~(a.bad_debt_dt <= asof).values, "bad_debt_amt"] = 0.0
    t.loc[~(a.bad_debt_dt <= asof).values, "presumptive_charity"] = False
    t.loc[(a.cdi_query & ~(a.final_bill_dt <= asof)).values, "cdi_outcome"] = "Open"
    t["status"] = state.status.values
    t["balance"] = state.balance.values
    t["patient_balance"] = state.patient_balance.values
    t["insurance_balance"] = state.insurance_balance.values
    t["days_since_service"] = state.days_since_service.values
    t = t.merge(risk["scores"][["account_id", "denial_risk", "likely_category", "fix", "risk_after_fix"]], on="account_id", how="left")
    t = t.merge(prop["scores"][["account_id", "pay_probability", "segment"]], on="account_id", how="left")
    t["PAT_ENC_CSN_ID"] = t.PAT_ENC_CSN_ID.astype("Int64")
    for c in ["order_proc_id"]:
        t[c] = pd.to_numeric(t[c], errors="coerce").astype("Int64")
    return t


def write_duckdb(a, den, claims, state, flows, dnfb, H, K, fac_m, ar, curves, dm, payers, mid, acc_m, pf, bench, sched, risk, drift, cash,
                 under, prop, appeal, backlog, work, qflow, findings, gaps, ev):
    import duckdb
    path = DATA / "rcm.duckdb"
    tmp = DATA / "rcm.duckdb.tmp"
    for p in (tmp, Path(str(tmp) + ".wal")):
        if p.exists():
            p.unlink()
    con = duckdb.connect(str(tmp))

    def put(name, df, comment=None):
        if df is None:
            return
        df = df.copy()
        for c in df.columns:
            if df[c].dtype == "category":
                df[c] = df[c].astype(str)
            if df[c].dtype == object and len(df) and isinstance(df[c].dropna().iloc[0] if df[c].notna().any() else "", (list, dict)):
                df[c] = df[c].map(lambda x: json.dumps(clean(x)))
        con.register("_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
        con.unregister("_df")
        if comment:
            con.execute(f"COMMENT ON TABLE {name} IS '{comment.replace(chr(39), chr(39) * 2)}'")

    acc = account_table(a, state, risk, prop)
    hold = np.full(len(a), None, dtype=object)
    hold[state.unbilled.values] = mid["unbilled_reason"]
    acc["hold_reason"] = hold
    put("account", acc, "One row per billed visit or stay (hospital HAR or professional visit), with its state on the as-of day 2026-07-15")
    put("claim", claims, "One row per claim submission: original primary, corrected and secondary claims, cut off at the as-of day")
    d = den.copy()
    d.loc[d.resolution_dt > S.AS_OF, ["outcome", "recovered_amt", "writeoff_amt", "to_patient_amt"]] = [None, None, None, None]
    d["status"] = np.where(d.resolution_dt > S.AS_OF, np.where(d.action_dt <= S.AS_OF, "Action taken, awaiting payer", "Open"), "Resolved")
    d.loc[d.resolution_dt > S.AS_OF, "resolution_dt"] = pd.NaT
    d = d[d.denial_dt <= S.AS_OF]
    put("denial", d, "Denials (Epic BDC-style records) with CARC/RARC, owner, rework action, appeal level and outcome")
    put("payer", pd.DataFrame([{"payer_id": p["id"], "payer_name": p["name"], "short_name": p["short"], "fin_class": R.FIN_CLASSES[p["fc"]],
                               "timely_filing_days": p["tf"], "appeal_window_days": p["appeal"], "contract_ip_x_medicare": p["mult"][0],
                               "contract_op_x_medicare": p["mult"][1], "contract_pb_x_medicare": p["mult"][2]} for p in R.PAYERS]))
    put("facility", pd.DataFrame([{"facility_code": v["code"], "facility_name": k.title().replace("And", "and"), "city": v["city"], "kind": v["kind"],
                                  "medicare_base_rate": v["base"], "charge_markup": v["markup"]} for k, v in R.FACILITIES.items()]))
    put("carc_code", pd.DataFrame([{"carc": k, "label": "CO-50" if k == "50L" else f"CO-{k}", "group_code": v[0], "description": v[1], "category": v[2]} for k, v in R.CARC.items()]))
    put("work_queue", pd.DataFrame([{"wq_id": w[0], "wq_name": w[1], "team": w[2]} for w in R.WORK_QUEUES]))
    put("team", pd.DataFrame([{"team": t[0], "fte": t[1], "cost_per_fte": t[2], "work": t[3], "items_per_fte_day": t[4]} for t in marts.TEAMS]))
    put("work_item", work, "Open work queue items on the as-of day, ranked by priority (expected value x urgency)")
    put("work_queue_week", qflow)
    put("scheduled_visit", sched, "Visits scheduled for the 21 days after the as-of day with authorization and eligibility status")
    fl = flows.groupby(["date", "payer_id", "facility_code", "fin_class", "flow", "kind"], observed=True).amount.sum().reset_index()
    put("ledger_day", fl, "Daily charges, expected reimbursement, cash and adjustments by payer, hospital and financial class")
    put("dnfb_day", dnfb, "Discharged-not-final-billed dollars and accounts at the end of each day, by hospital")
    put("kpi_month", H, "System KPIs by month (HFMA MAP Key definitions)")
    put("kpi_snapshot", pd.DataFrame([{k: (json.dumps(clean(v)) if isinstance(v, list) else v) for k, v in x.items()} for x in K]))
    put("kpi_month_facility", fac_m)
    put("ar_aging", ar["by_fin_class"])
    put("ar_aging_payer", ar["by_payer"])
    put("ar_status", ar["by_status"])
    put("collection_curve", curves)
    put("denial_week", dm["weekly"])
    put("denial_payer_category", dm["heat"])
    put("denial_carc", dm["carc"])
    put("denial_owner", dm["owner"])
    put("denial_outcome", dm["outcome"])
    put("appeal_payer_category", dm["appeals"])
    put("payer_scorecard", payers.drop(columns=["spark"]))
    put("coding_lag_week", mid["coding_lag"])
    put("cdi_facility", mid["cdi"])
    put("pb_charge_lag_provider", mid["pb_lag"])
    put("dnfb_reason", mid["reasons"])
    put("access_ed_week", acc_m["ed_weekly"])
    put("auth_missing_month", acc_m["auth_monthly"])
    put("patient_resp_month", pf["resp_monthly"])
    put("patient_cash_month", pf["patient_cash"])
    if bench.get("ma_peers") is not None:
        put("benchmark_ma_hospital", bench["ma_peers"], "CMS Hospital Provider Cost Report 2024, Massachusetts short-term acute hospitals (public data)")
    if bench.get("ma_drg") is not None:
        put("benchmark_ma_drg", bench["ma_drg"], "CMS Medicare Inpatient Hospitals by Provider and Service, data year 2024, Massachusetts totals by DRG (public data)")
    put("benchmark_published", pd.DataFrame(bench["published"]))
    put("denial_risk", risk["scores"], "Denial risk for unbilled and in-flight claims, with the likely category and the fix the model tested")
    put("model_calibration", risk["calibration"])
    put("model_importance", risk["importance"])
    put("drift_alert", drift["alerts"], "Payer behaviour shifts found by the weekly tests, with when they were first detected")
    put("days_to_pay_week", drift["days_to_pay"])
    put("cash_forecast", cash["forecast"], "13-week cash forecast from 2026-07-15 with P10, P50 and P90")
    put("cash_backtest", cash["backtest"], "The same forecast run from 2026-04-15, with the actual weekly cash")
    put("underpayment_pattern", under["patterns"])
    put("underpayment_month", under["monthly"])
    put("propensity", prop["scores"])
    put("presumptive_charity", prop["presumptive"])
    put("appeal_priority", appeal["scores"])
    put("coding_backlog_forecast", backlog["forecast"])
    put("charge_gap", gaps if len(gaps) else None)
    cards = [risk["card"] | {"fix_counts": json.dumps(risk["card"]["fix_counts"])}, prop["card"], appeal["card"]]
    put("model_card", pd.DataFrame(cards))
    put("finding", pd.DataFrame([{k: (json.dumps(clean(v)) if isinstance(v, (list, dict)) else v) for k, v in f.items()} for f in findings]),
        "Automatic findings computed at build time, with their chart spec, owner, next step and impact")
    ev_rows = [{"account_id": k, "evidence": json.dumps(clean(v))} for k, v in ev.items()]
    put("account_evidence", pd.DataFrame(ev_rows), "Chart evidence for chart-linked accounts: diagnoses, documents with snippets, labs")
    put("build_info", pd.DataFrame([{"key": "as_of", "value": S.AS_OF.date().isoformat()}, {"key": "built", "value": datetime.now().isoformat(timespec="seconds")}]),
        "The as-of day of the data and when it was built")
    # Explore: one view per subject area, the cubes the browser pivots (GROUP BYs of those views) and the server's filter list
    explore.create_views(con)
    explore.write_meta(con)
    payload = explore.build(con)
    payload["meta"] = {"as_of": S.AS_OF.date().isoformat(), "built": datetime.now().isoformat(timespec="seconds"),
                       "system": "Contoso Health", "fy_start_month": 10}
    out = ASSETS / "explore.js"
    out.write_text("/* Explore cubes for the Explore and Reports tabs; written by apps/rcm/build_rcm_data.py. */\n" + explore.js(payload))
    log(f"Wrote assets/explore.js ({out.stat().st_size / 1e6:.1f} MB, {sum(len(c['rows']) for c in payload['cubes']):,} cube rows)")
    con.execute("CHECKPOINT")
    con.close()
    if path.exists():
        path.unlink()
    tmp.rename(path)
    log(f"Wrote {path.relative_to(ROOT)} ({path.stat().st_size / 1e6:.0f} MB)")


def account_details(a, den, claims, state, risk, appeal, prop, ev, ids):
    s = a[a.account_id.isin(ids)].set_index("account_id")
    st = state.set_index("account_id").loc[s.index]
    cl = claims[claims.account_id.isin(ids)]
    dd = den[den.account_id.isin(ids) & (den.denial_dt <= S.AS_OF)]
    rk = risk["scores"].set_index("account_id")
    ap = appeal["scores"].set_index("account_id")
    pr = prop["scores"].set_index("account_id")
    out = {}
    for aid, r in s.iterrows():
        tl = [{"d": r.admit_dt, "e": "Admitted" if r.patient_class == "Inpatient" else "Service"}]
        if r.patient_class == "Inpatient":
            tl.append({"d": r.disch_dt, "e": f"Discharged after {r.los} day{'s' if r.los != 1 else ''}"})
        if r.cdi_query:
            tl.append({"d": r.disch_dt + pd.Timedelta(days=1), "e": f"CDI query: {r.cdi_outcome or 'open'}"})
        for c in cl[cl.account_id == aid].itertuples():
            tl.append({"d": c.submit_dt, "e": f"{c.claim_kind} claim to {marts.PAYER_SHORT.get(c.payer_id, c.payer_id)}" + (" (edit hold)" if c.edit_hold else "") + (", rejected by clearinghouse" if c.rejected else "")})
            if pd.notna(c.adjud_dt) and c.adjud_dt <= S.AS_OF:
                tl.append({"d": c.adjud_dt, "e": ("Denied " + ("CO-50" if c.carc == "50L" else f"CO-{c.carc}") + f" {c.denial_category}") if c.denied else f"Paid ${c.paid_amt:,.2f}"})
        for x in dd[dd.account_id == aid].itertuples():
            if x.action_dt <= S.AS_OF:
                tl.append({"d": x.action_dt, "e": f"{x.action} sent"})
            if x.resolution_dt <= S.AS_OF:
                tl.append({"d": x.resolution_dt, "e": x.outcome})
        if pd.notna(r.first_statement_dt) and r.first_statement_dt <= S.AS_OF:
            tl.append({"d": r.first_statement_dt, "e": f"First patient statement ${r.patient_balance_orig:,.2f}"})
        tl = [t for t in tl if pd.notna(t["d"]) and t["d"] <= S.AS_OF + pd.Timedelta(hours=23)]
        tl.sort(key=lambda t: t["d"])
        o = {
            "id": int(aid), "bill": r.bill_system, "linked": bool(r.chart_linked), "name": r.patient_name, "mrn": r.mrn, "age": int(r.age), "sex": r.sex,
            "fac": r.facility_code, "dept": r.department, "cls": r.patient_class, "sl": r.service_line,
            "svc": ("DRG " + str(r.drg) + " " + str(r.drg_name)) if r.patient_class == "Inpatient" else f"{r.proc_code} {r.proc_desc}",
            "admit": r.admit_dt, "disch": r.disch_dt, "los": int(r.los), "att": r.attending_name, "payer": r.payer_name, "plan": r.plan_type,
            "gross": r.gross_charges, "exp": r.expected_allowed, "pr": r.patient_resp, "auth": r.auth_status, "elig": bool(r.elig_verified),
            "reg": r.registration_error, "status": st.loc[aid, "status"], "bal": st.loc[aid, "balance"], "ptbal": st.loc[aid, "patient_balance"],
            "timeline": [{"d": clean(t["d"]), "e": t["e"]} for t in tl],
        }
        if aid in rk.index:
            q = rk.loc[aid]
            o["risk"] = {"p": q.denial_risk, "cat": q.likely_category, "fix": q.fix, "after": q.risk_after_fix, "stage": q.stage}
        if aid in ap.index:
            q = ap.loc[aid]
            q = q.iloc[0] if isinstance(q, pd.DataFrame) else q
            o["appeal"] = {"p": q.p_recover, "exp": q.expected_recovery, "days": q.days_to_deadline}
        if aid in pr.index:
            q = pr.loc[aid]
            o["prop"] = {"p": q.pay_probability, "seg": q.segment}
        if r.cdi_missed:
            o["cdi"] = r.cdi_indicator
        if r.charge_missing:
            o["missing"] = True
        if int(aid) in ev:
            o["ev"] = ev[int(aid)]
        out[str(int(aid))] = clean(o)
    return out


def write_bundle(a, den, claims, state, H, K, fac_m, ar, curves, dm, payers, mid, acc_m, pf, bench, sched, risk, drift, cash,
                 under, prop, appeal, backlog, work, qflow, findings, gaps, ev, shown, pub, core, cl_m, kpi_sl, ar_sl, document_count):
    fy = a[(a.disch_dt >= "2024-10-01") & (a.disch_dt < "2025-10-01") & ~a.charge_missing]
    wsum = work.groupby(["wq_id", "queue", "team"]).agg(items=("item_id", "size"), amount=("amount", "sum"), ev=("expected_value", "sum"),
                                                        oldest=("age_days", "max"), due7=("days_left", lambda s: int((s <= 7).sum()))).reset_index()
    wcols = ["item_id", "wq_id", "queue", "team", "account_id", "denial_id", "patient_name", "chart_linked", "facility_code", "patient_class", "payer",
             "service_date", "service", "service_desc", "amount", "probability", "expected_value", "priority", "deadline", "days_left", "age_days", "reason", "next_step"]
    w = work.copy()
    if "denial_id" not in w:
        w["denial_id"] = np.nan
    top = pd.concat([w.head(400), w.groupby("wq_id").head(150)]).drop_duplicates("item_id").sort_values("priority", ascending=False)
    rk = risk["scores"].merge(a[["account_id", "patient_name", "facility_code", "patient_class", "payer_id", "proc_code", "drg", "expected_allowed", "chart_linked"]], on="account_id")
    rk_top = rk.sort_values("at_risk_amt", ascending=False).head(160)
    data = {
        "meta": {
            "as_of": S.AS_OF.date().isoformat(), "fy": "FY2026", "fy_start": "2025-10-01", "display_start": R.DISPLAY_START.isoformat(),
            "system": "Contoso Health", "built": datetime.now().isoformat(timespec="seconds"),
            "facilities": [{"code": v["code"], "name": k.title().replace("And", "and"), "city": v["city"], "kind": v["kind"]} for k, v in R.FACILITIES.items()],
            "payers": [{"id": p["id"], "name": p["name"], "short": p["short"], "fin_class": R.FIN_CLASSES[p["fc"]]} for p in R.PAYERS],
            "counts": {"accounts": int(len(a)), "chart_linked": int(a.chart_linked.sum()), "claims": int(len(claims)), "denials": int((den.denial_dt <= S.AS_OF).sum()),
                       "patients_epic": int(core.PAT_ID.nunique()), "fy25_accounts": int(len(fy)), "fy25_gross": float(fy.gross_charges.sum()),
                       "fy25_net": float(fy.expected_allowed.sum()), "work_items": int(len(work)), "documents": document_count},
            "public": pub["status"], "tic": clean(pub.get("tic")),
            "queues": [{"id": q, "name": name, "team": R.TEAM_IDS[team], "topic": R.QUEUE_TOPICS[q]} for q, name, team in R.WORK_QUEUES],
            "teams": [{"id": R.TEAM_IDS[t], "name": t, "hourly_cost": R.TEAM_HOURLY_COST[R.TEAM_IDS[t]]} for t in dict.fromkeys(w[2] for w in R.WORK_QUEUES)],
            "fin_classes": [{"id": i, "name": R.FIN_CLASSES[c]} for c, i in R.FIN_CLASS_IDS.items()],
            "costs": {"contract_coder_hour": R.CONTRACT_CODER_HOUR},
        },
        "kpis": clean(K),
        "kpi_month": rows(H),
        "fac_month": rows(fac_m),
        "ar": {"by_fin_class": rows(ar["by_fin_class"]), "by_payer": rows(ar["by_payer"]), "by_status": rows(ar["by_status"]),
               "total": ar["total"], "unbilled": ar["unbilled"], "patient": ar["patient"], "credit": ar["credit"]},
        "curves": rows(curves),
        "denials": {"weekly": rows(dm["weekly"]), "heat": rows(dm["heat"]), "carc": rows(dm["carc"].head(20)), "owner": rows(dm["owner"]),
                    "outcome": rows(dm["outcome"]), "appeals": rows(dm["appeals"]), "by_category": rows(dm["by_category"]),
                    "by_facility": rows(dm["by_facility"]), "open_stage": rows(dm["open_stage"]), "fy_claims": dm["fy_claims"], "fy_denials": dm["fy_denials"]},
        "payers": rows(payers),
        "mid": {"dnfb": rows(mid["dnfb"]), "reasons": rows(mid["reasons"]), "coding_lag": rows(mid["coding_lag"][mid["coding_lag"].week >= "2025-10-01"]),
                "cdi": rows(mid["cdi"]), "pb_lag": rows(mid["pb_lag"].head(40)), "late": rows(mid["late"]), "pb_summary": clean(mid["pb_lag_summary"])},
        "access": {"ed_weekly": rows(acc_m["ed_weekly"][acc_m["ed_weekly"].week >= "2025-01-01"]), "elig_monthly": rows(acc_m["elig_monthly"]),
                   "auth_monthly": rows(acc_m["auth_monthly"]), "pos_monthly": rows(acc_m["pos_monthly"]), "estimates": rows(acc_m["estimates"])},
        "patient": {"resp_monthly": rows(pf["resp_monthly"]), "hdhp": rows(pf["hdhp"]), "cash": rows(pf["patient_cash"]), "days_to_pay": pf["days_to_pay"],
                    "open_balance": pf["open_patient_balance"], "open_accounts": pf["open_patient_accounts"], "plans": pf["plans_active"]},
        "bench": {"peers": rows(bench.get("ma_peers")), "published": bench["published"], "tic": clean(bench.get("tic")),
                  "drg": rows(bench["ma_drg"].sort_values("discharges", ascending=False).head(25)) if bench.get("ma_drg") is not None else []},
        "work": {"queues": rows(wsum), "items": rows(top, [c for c in wcols if c in top.columns]), "flow": rows(qflow)},
        "sched": {"rows": rows(sched.sort_values("at_risk_amt", ascending=False).head(250)),
                  "by_status": rows(sched.groupby(["auth_status_today"]).agg(n=("case_id", "size"), amt=("expected_allowed", "sum"), risk=("at_risk_amt", "sum")).reset_index()),
                  "by_day": rows(sched.groupby(["service_date", "auth_status_today"]).size().rename("n").reset_index()), "total": int(len(sched))},
        "models": {
            "denial": {"card": clean(risk["card"]), "calibration": rows(risk["calibration"]), "lift": rows(risk["lift"]), "importance": rows(risk["importance"]),
                       "weekly": rows(risk["weekly_valid"]), "top": rows(rk_top),
                       "dist": rows(risk["scores"].assign(b=(risk["scores"].denial_risk * 20).astype(int).clip(0, 19) / 20).groupby(["b", "stage"]).agg(n=("account_id", "size"), amt=("at_risk_amt", "sum")).reset_index()),
                       "by_fix": rows(risk["scores"][risk["scores"].denial_risk >= 0.35].groupby("fix").agg(n=("account_id", "size"), amt=("at_risk_amt", "sum")).reset_index())},
            "drift": {"alerts": rows(drift["alerts"]), "series": clean(drift["series"]), "slow": clean(drift["slow_payers"]),
                      "dtp": rows(drift["days_to_pay"][drift["days_to_pay"].week >= "2025-07-01"])},
            "cash": {"forecast": rows(cash["forecast"]), "backtest": rows(cash["backtest"]), "mape": cash["backtest_mape"],
                     "actual": [{"x": i.date().isoformat(), "y": round(float(v), 0)} for i, v in cash["actual"].items()]},
            "under": {"patterns": rows(under["patterns"]), "monthly": rows(under["monthly"][under["monthly"].month >= "2025-01-01"]),
                      "open_total": float(under["open"].variance.sum()), "open_n": int(len(under["open"]))},
            "prop": {"card": clean(prop["card"]), "segments": rows(prop["scores"].groupby("segment").agg(n=("account_id", "size"), bal=("balance", "sum")).reset_index()),
                     "presumptive": {"n": int(len(prop["presumptive"])), "amt": float(prop["presumptive"].bad_debt_amt.sum())},
                     "dist": rows(prop["scores"].assign(b=(prop["scores"].pay_probability * 10).astype(int).clip(0, 9) / 10).groupby("b").agg(n=("account_id", "size"), bal=("balance", "sum")).reset_index())},
            "appeal": {"card": clean(appeal["card"]), "total_expected": float(appeal["scores"].expected_recovery.sum()), "n": int(len(appeal["scores"]))},
            "backlog": {k: clean(v) for k, v in backlog.items() if k != "forecast"} | {"forecast": rows(backlog["forecast"])},
            "cdi": {"opportunities": rows(a[(a.patient_class == "Inpatient") & a.cdi_missed & (a.disch_dt >= "2025-10-01")].groupby(["facility_code", "cdi_indicator"]).agg(
                n=("account_id", "size"), value=("expected_allowed", lambda s: float((s * 0.28).sum()))).reset_index())},
            "gaps": {"rows": rows(gaps), "weekly": rows(a[a.patient_class.isin(["Outpatient imaging"]) & (a.disch_dt >= "2026-01-01")].assign(
                week=lambda x: x.disch_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize()).groupby(["facility_code", "week"]).agg(
                missing=("charge_missing", "sum"), n=("account_id", "size"), amt=("expected_allowed", lambda s: 0.0)).reset_index())},
        },
        "findings": clean(findings),
        "claims_month": rows(cl_m),
        "kpi_slices": {"hospital": clean(kpi_sl["facility_code"]), "payer": clean(kpi_sl["payer_id"])},
        "ar_month": {"hospital": clean(ar_sl["facility_code"]), "payer": clean(ar_sl["payer_id"])},
    }
    js = "window.RCM_DATA = " + json.dumps(data, separators=(",", ":"), default=str) + ";\n"
    (ASSETS / "data.js").write_text(js)
    log(f"Wrote assets/data.js ({len(js) / 1e6:.1f} MB)")
    det = account_details(a, den, claims, state, risk, appeal, prop, ev, shown)
    js2 = "window.RCM_ACCOUNTS = " + json.dumps(det, separators=(",", ":"), default=str) + ";\n"
    (ASSETS / "accounts.js").write_text(js2)
    log(f"Wrote assets/accounts.js ({len(js2) / 1e6:.1f} MB, {len(det):,} accounts)")


def write_bronze(a, den, claims, ref):
    """Epic Clarity-style tables (Parquet) for the Fabric lakehouse."""
    BRONZE.mkdir(parents=True, exist_ok=True)
    asof = S.AS_OF + pd.Timedelta(hours=23, minutes=59)
    a = a.copy()
    known = a.adjud_dt <= asof
    a["ins_paid_primary"] = a.ins_paid_primary.where(known, 0.0)
    a["denied_amt"] = a.denied_amt.where(known, 0.0)
    a["final_bill_dt"] = a.final_bill_dt.where(a.final_bill_dt <= asof)
    hb = a[a.bill_system == "HB"]
    pb = a[a.bill_system == "PB"]
    acct_class = {"Inpatient": 1, "Outpatient surgery": 5, "Emergency": 3, "Observation": 4}
    tables = {
        "CLARITY_EPM": pd.DataFrame([{"PAYOR_ID": p["id"], "PAYOR_NAME": p["name"].upper(), "FINANCIAL_CLASS": p["fc"]} for p in R.PAYERS]),
        "CLARITY_EPP": ref["plans"].rename(columns={"plan_id": "BENEFIT_PLAN_ID", "payer_id": "PAYOR_ID", "plan_name": "BENEFIT_PLAN_NAME", "plan_type": "PRODUCT_TYPE"}).drop(columns="share"),
        "ZC_FINANCIAL_CLASS": pd.DataFrame([{"FINANCIAL_CLASS": k, "NAME": v} for k, v in R.FIN_CLASSES.items()]),
        "HSP_ACCOUNT": pd.DataFrame({
            "HSP_ACCOUNT_ID": hb.account_id, "PAT_ID": hb.PAT_ID, "PRIM_ENC_CSN_ID": hb.PAT_ENC_CSN_ID, "ACCT_CLASS_HA_C": hb.patient_class.map(acct_class).fillna(2).astype(int),
            "LOC_ID": hb.facility_code, "ADM_DATE_TIME": hb.admit_dt, "DISCH_DATE_TIME": hb.disch_dt, "PRIMARY_PAYOR_ID": hb.payer_id, "PRIMARY_PLAN_ID": hb.plan_id,
            "ACCT_FIN_CLASS_C": hb.payer_id.map({p["id"]: p["fc"] for p in R.PAYERS}), "FINAL_DRG_ID": hb.drg, "TOT_CHGS": hb.gross_charges,
            "ATTENDING_PROV_ID": hb.attending_prov_id, "FIRST_BILLED_DATE": hb.final_bill_dt, "CODING_STATUS_DAYS": hb.coding_days}),
        "HSP_BUCKET": pd.DataFrame({"BUCKET_ID": hb.account_id * 10 + 1, "HSP_ACCOUNT_ID": hb.account_id, "BKT_TYPE": "Primary claim", "PAYOR_ID": hb.payer_id,
                                    "EXPECTED_PYMT": hb.expected_allowed, "PAYMENT_TOTAL": hb.ins_paid_primary, "DENIED_AMT": hb.denied_amt}),
        "ARPB_VISITS": pd.DataFrame({"PB_VISIT_ID": pb.account_id, "PAT_ID": pb.PAT_ID, "PRIM_ENC_CSN_ID": pb.PAT_ENC_CSN_ID, "SERV_AREA_ID": pb.facility_code,
                                     "SERVICE_DATE": pb.disch_dt, "PROC_CODE": pb.proc_code, "BILLING_PROV_ID": pb.attending_prov_id, "PAYOR_ID": pb.payer_id,
                                     "TOTAL_CHARGES": pb.gross_charges, "CHARGE_POST_LAG_DAYS": pb.charge_lag_days}),
        "CLM_VALUES": claims.rename(columns=str.upper),
        "BDC_INFO": den.rename(columns={"denial_id": "BDC_ID", "account_id": "HSP_ACCOUNT_ID", "payer_id": "PAYOR_ID", "denial_dt": "CREATE_DATE",
                                        "carc": "DENIAL_CODE", "rarc": "REMARK_CODE", "category": "DENIAL_CATEGORY", "owner": "ROOT_CAUSE_OWNER",
                                        "denied_amt": "DENIED_AMT", "action": "ACTION", "outcome": "RESOLUTION"}).loc[lambda d: d.CREATE_DATE <= S.AS_OF]
                                        .assign(RESOLUTION=lambda d: d.RESOLUTION.where(d.resolution_dt <= asof), resolution_dt=lambda d: d.resolution_dt.where(d.resolution_dt <= asof),
                                                recovered_amt=lambda d: d.recovered_amt.where(d.resolution_dt <= asof), writeoff_amt=lambda d: d.writeoff_amt.where(d.resolution_dt <= asof)),
    }
    for name, df in tables.items():
        df = df.copy()
        for c in df.columns:
            if df[c].dtype == "category":
                df[c] = df[c].astype(str)
        df.to_parquet(BRONZE / f"{name}.parquet", index=False)
    log(f"Wrote {len(tables)} Epic-style tables to {BRONZE.relative_to(ROOT)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the synthetic revenue cycle dashboard and DuckDB store.")
    parser.add_argument("--offline", action="store_true", help="Use cached public files or fallback assumptions; do not download.")
    main(offline=parser.parse_args().offline)
