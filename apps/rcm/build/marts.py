"""Analytical marts for the dashboard and Copilot: KPI snapshot and history (HFMA MAP Key definitions), AR, denials,
payers, mid-cycle, patient access, patient finance, benchmarks, work queues and scheduled visits."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import reference as R
from .ledger import T, _dt, charge_post_dt, state_at
from .simulate import AS_OF, DAY

FY_START = pd.Timestamp("2025-10-01")
PY_START = pd.Timestamp("2024-10-01")
PY_END = pd.Timestamp("2025-07-15 23:59:59")
DISPLAY_START = pd.Timestamp(R.DISPLAY_START)
PAYER_NAME = {p["id"]: p["name"] for p in R.PAYERS}
PAYER_SHORT = {p["id"]: p["short"] for p in R.PAYERS}
TEAMS = R.TEAMS


def fy_mask(d: pd.Series, start=FY_START, end=T):
    d = pd.to_datetime(d)
    return (d >= start) & (d <= pd.Timestamp(end))


def net_remaining(a: pd.DataFrame, t) -> np.ndarray:
    """Expected net collectible still outstanding at t (net AR contribution of each account)."""
    from .ledger import plan_paid_by, reductions, charge_post_dt
    posted = (~a.charge_missing.values) & (charge_post_dt(a) <= t)
    red = np.zeros(len(a))
    for name, amt, dt, _ in reductions(a):
        if name == "Contractual adjustment":
            continue
        red += np.where((~np.isnat(dt)) & (dt <= t), amt, 0.0)
    red += plan_paid_by(a, t)
    return np.where(posted, np.maximum(a.expected_allowed.values - red, 0), 0.0)


def kpis(a, den, claims, state, flows, dnfb) -> tuple[list, pd.DataFrame]:
    """MAP Key snapshot (FYTD vs prior FYTD) and 24-month history."""
    cash = flows[flows.kind == "cash"]
    months = pd.period_range(DISPLAY_START, AS_OF, freq="M")
    hist = []
    gross_m = a[~a.charge_missing].groupby(a.disch_dt.dt.to_period("M")).gross_charges.sum()
    npr_m = a[~a.charge_missing].groupby(a.disch_dt.dt.to_period("M")).expected_allowed.sum()
    cash_m = cash.groupby(cash.date.dt.to_period("M")).amount.sum()
    prim = claims[claims.claim_kind == "Original"]
    adj_m = prim[prim.adjud_dt.notna()].groupby(prim.adjud_dt.dt.to_period("M")).agg(n=("denied", "size"), d=("denied", "sum"))
    clean_m = prim.groupby(prim.submit_dt.dt.to_period("M")).first_pass_clean.mean()
    wo = flows[flows.flow == "Denial write-off"].groupby(flows.date.dt.to_period("M")).amount.sum()
    bd = flows[flows.flow == "Bad debt"].groupby(flows.date.dt.to_period("M")).amount.sum()
    ch = flows[flows.flow == "Charity care"].groupby(flows.date.dt.to_period("M")).amount.sum()
    pos = flows[flows.flow == "Point-of-service collection"].groupby(flows.date.dt.to_period("M")).amount.sum()
    ptc = flows[flows.flow.isin(["Point-of-service collection", "Patient payment"])].groupby(flows.date.dt.to_period("M")).amount.sum()
    ip = a[(a.patient_class == "Inpatient") & (a.drg != "795")]
    cmi_m = ip.groupby(ip.disch_dt.dt.to_period("M")).drg_weight.mean()
    dn = dnfb.groupby("date").dnfb_amt.sum()
    for m in months:
        me = min(m.end_time.normalize(), AS_OF.normalize())
        t = np.datetime64(me.to_datetime64(), "ns") + np.timedelta64(86399, "s")
        net_ar = net_remaining(a, t)
        start90 = me - pd.Timedelta(days=89)
        npr90 = a[(a.disch_dt >= start90) & (a.disch_dt <= me + pd.Timedelta(hours=23)) & ~a.charge_missing].expected_allowed.sum() / 90
        gross90 = a[(a.disch_dt >= start90) & (a.disch_dt <= me + pd.Timedelta(hours=23)) & ~a.charge_missing].gross_charges.sum() / 90
        st = state_at(a, den, t)
        billed = (st.balance.values > 0) & ~st.unbilled.values & (st.days_since_bill.values >= 0)
        gt90 = billed & (st.days_since_service.values > 90)
        hist.append({
            "month": m.start_time.date().isoformat(),
            "gross_charges": float(gross_m.get(m, 0)), "net_revenue": float(npr_m.get(m, 0)), "cash": float(cash_m.get(m, 0)),
            "net_days_in_ar": float(net_ar.sum() / max(npr90, 1)),
            "ar_over_90_pct": float(st.balance.values[gt90].sum() / max(st.balance.values[billed].sum(), 1)),
            "initial_denial_rate": float(adj_m.d.get(m, 0) / max(adj_m.n.get(m, 1), 1)),
            "clean_claim_rate": float(clean_m.get(m, np.nan)),
            "denial_writeoff": float(wo.get(m, 0)), "bad_debt": float(bd.get(m, 0)), "charity": float(ch.get(m, 0)),
            "pos_cash_pct": float(pos.get(m, 0) / max(ptc.get(m, 1), 1)),
            "dnfb_days": float(dn.get(me, np.nan) / max(gross90, 1)) if me in dn.index else np.nan,
            "cmi": float(cmi_m.get(m, np.nan)),
        })
    H = pd.DataFrame(hist)

    def period(s, e):
        acc = a[(a.disch_dt >= s) & (a.disch_dt <= e) & ~a.charge_missing]
        c = cash[(cash.date >= s) & (cash.date <= e)].amount.sum()
        pc = prim[(prim.adjud_dt >= s) & (prim.adjud_dt <= e)]
        ps = prim[(prim.submit_dt >= s) & (prim.submit_dt <= e)]
        f = flows[(flows.date >= s) & (flows.date <= e)]
        ipp = acc[(acc.patient_class == "Inpatient") & (acc.drg != "795")]
        npr = acc.expected_allowed.sum()
        ptcash = f[f.flow.isin(["Point-of-service collection", "Patient payment"])].amount.sum()
        return {
            "net_revenue": npr, "gross_charges": acc.gross_charges.sum(), "cash": c, "cash_pct": c / max(npr, 1),
            "initial_denial_rate": pc.denied.mean(), "denied_dollars_rate": pc.denied_amt.sum() / max(pc.expected_amt.sum(), 1),
            "clean_claim_rate": ps.first_pass_clean.mean(),
            "denial_wo_pct": f[f.flow == "Denial write-off"].amount.sum() / max(npr, 1),
            "bad_debt_pct": f[f.flow == "Bad debt"].amount.sum() / max(npr, 1),
            "charity_pct": f[f.flow == "Charity care"].amount.sum() / max(npr, 1),
            "pos_pct": f[f.flow == "Point-of-service collection"].amount.sum() / max(ptcash, 1),
            "cmi": ipp.drg_weight.mean(), "accounts": len(acc), "discharges": len(ipp),
        }
    cur, pri = period(FY_START, T), period(PY_START, PY_END)
    last = H.iloc[-1]
    prior_m = H[H.month == (AS_OF - pd.DateOffset(years=1)).to_period("M").start_time.date().isoformat()]
    team_cost = sum(f * c for _, f, c, _, _ in TEAMS)
    vendor = 0.42 * len(prim[fy_mask(prim.submit_dt)]) + 0.18 * cur["cash"] * 0.0 + 0.2 * flows[(flows.flow == "Bad debt") & fy_mask(flows.date)].amount.sum() * 0.12
    fy_days = (AS_OF - FY_START).days + 1
    cost_fytd = team_cost * fy_days / 365 + vendor
    ctc = cost_fytd / max(cur["cash"], 1)

    partial = AS_OF.normalize() < (AS_OF + pd.offsets.MonthEnd(0)).normalize()
    flows_cols = {"gross_charges", "net_revenue", "cash", "denial_writeoff", "bad_debt", "charity"}

    def spark(col):
        # monthly totals stop at the last full month, so the as-of month's 15 days don't read as a fall
        rows = H.iloc[:-1] if partial and col in flows_cols else H
        return [{"m": r.month, "v": None if pd.isna(r[col]) else round(float(r[col]), 4)} for _, r in rows.iterrows()]
    K = [
        dict(id="net_revenue", label="Net patient revenue, FYTD", value=cur["net_revenue"], prior=pri["net_revenue"], fmt="usd", good="up",
             note="Expected reimbursement after contractual allowances for services from 1 Oct 2025", spark=spark("net_revenue")),
        dict(id="cash", label="Cash collected, FYTD", value=cur["cash"], prior=pri["cash"], fmt="usd", good="up",
             note=f"{cur['cash_pct']:.1%} of net revenue (FM-2)", spark=spark("cash")),
        dict(id="ar_days", label="Net days in AR", value=float(last.net_days_in_ar), prior=float(prior_m.net_days_in_ar.iloc[0]) if len(prior_m) else None,
             fmt="days", good="down", target=43.6, target_label="MAP Award median 43.6", note="FM-1: net AR / average daily net revenue (90 days)", spark=spark("net_days_in_ar")),
        dict(id="ar_90", label="Billed AR over 90 days", value=float(last.ar_over_90_pct), prior=float(prior_m.ar_over_90_pct.iloc[0]) if len(prior_m) else None,
             fmt="pct", good="down", target=0.337, target_label="Kodiak median 33.7%", note="Share of billed AR older than 90 days from service", spark=spark("ar_over_90_pct")),
        dict(id="denial_rate", label="Initial denial rate, FYTD", value=cur["initial_denial_rate"], prior=pri["initial_denial_rate"], fmt="pct", good="down",
             target=0.1063, target_label="Kodiak H1 2026: 10.63%", note=f"{cur['denied_dollars_rate']:.1%} of expected dollars", spark=spark("initial_denial_rate")),
        dict(id="denial_wo", label="Denial write-offs, % of net revenue", value=cur["denial_wo_pct"], prior=pri["denial_wo_pct"], fmt="pct", good="down",
             target=0.025, target_label="MAP Award median 2.5%", note="AR-6, FYTD", spark=spark("denial_writeoff")),
        dict(id="clean_claim", label="Clean claim rate, FYTD", value=cur["clean_claim_rate"], prior=pri["clean_claim_rate"], fmt="pct", good="up",
             note="CL-1: no edit, no rejection and no denial on first submission", spark=spark("clean_claim_rate")),
        dict(id="dnfb_days", label="DNFB days", value=float(last.dnfb_days), prior=float(prior_m.dnfb_days.iloc[0]) if len(prior_m) else None, fmt="days1", good="down",
             target=3.2, target_label="MAP Award DNSP median 3.2", note="PB-1: unbilled gross dollars / average daily gross charges", spark=spark("dnfb_days")),
        dict(id="bad_debt", label="Bad debt, % of net revenue", value=cur["bad_debt_pct"], prior=pri["bad_debt_pct"], fmt="pct", good="down",
             target=0.013, target_label="Kodiak median 1.3%", note="AR-7 on net revenue, FYTD", spark=spark("bad_debt")),
        dict(id="pos", label="Point-of-service cash", value=cur["pos_pct"], prior=pri["pos_pct"], fmt="pct", good="up",
             target=0.284, target_label="Kodiak top quartile 28.4%", note="PA-7: collected at or before the visit / all patient cash", spark=spark("pos_cash_pct")),
        dict(id="cmi", label="Case mix index, FYTD", value=cur["cmi"], prior=pri["cmi"], fmt="num3", good="up", note="FM-5, inpatient, excluding normal newborns",
             spark=spark("cmi")),
        dict(id="cost_to_collect", label="Cost to collect, FYTD", value=ctc, prior=None, fmt="pct", good="down", target=0.03, target_label="Typical 3% to 4%",
             note=f"FM-6: {sum(t[1] for t in TEAMS)} revenue cycle FTEs and vendor fees / cash", spark=[]),
    ]
    for k in K:
        for f in ("value", "prior", "target"):
            if k.get(f) is not None:
                k[f] = round(float(k[f]), 4)
    return K, H


def facility_monthly(a, claims, dnfb) -> pd.DataFrame:
    prim = claims[claims.claim_kind == "Original"].merge(a[["account_id", "facility_code"]], on="account_id")
    m = a.disch_dt.dt.to_period("M")
    base = a[~a.charge_missing].groupby([a.facility_code, m]).agg(net_revenue=("expected_allowed", "sum"), gross=("gross_charges", "sum"), accounts=("account_id", "size")).reset_index()
    base.columns = ["facility_code", "month", "net_revenue", "gross", "accounts"]
    den = prim[prim.adjud_dt.notna()].groupby(["facility_code", prim.adjud_dt.dt.to_period("M")]).denied.mean().rename("denial_rate").reset_index().rename(columns={"adjud_dt": "month"})
    cl = prim.groupby(["facility_code", prim.submit_dt.dt.to_period("M")]).first_pass_clean.mean().rename("clean_claim_rate").reset_index().rename(columns={"submit_dt": "month"})
    ip = a[(a.patient_class == "Inpatient") & (a.drg != "795")]
    cmi = ip.groupby([ip.facility_code, ip.disch_dt.dt.to_period("M")]).drg_weight.mean().rename("cmi").reset_index().rename(columns={"disch_dt": "month"})
    ev = a[a.patient_class == "Emergency"]
    el = ev.groupby([ev.facility_code, ev.disch_dt.dt.to_period("M")]).elig_verified.mean().rename("ed_elig_verified").reset_index().rename(columns={"disch_dt": "month"})
    out = base.merge(den, on=["facility_code", "month"], how="left").merge(cl, on=["facility_code", "month"], how="left").merge(cmi, on=["facility_code", "month"], how="left").merge(el, on=["facility_code", "month"], how="left")
    d = dnfb.assign(month=dnfb.date.dt.to_period("M")).sort_values("date").groupby(["facility_code", "month"]).tail(1)[["facility_code", "month", "dnfb_amt"]]
    out = out.merge(d, on=["facility_code", "month"], how="left")
    out["dnfb_days"] = out.dnfb_amt / (out.gross / out.month.dt.days_in_month)
    out = out[out.month >= DISPLAY_START.to_period("M")]
    out["month"] = out.month.dt.start_time.dt.date.astype(str)
    return out


# Hospitals and payers, the slices the global filters cut by
SLICES = {"facility_code": [v["code"] for v in R.FACILITIES.values()], "payer_id": [p["id"] for p in R.PAYERS]}
TILES = ["net_revenue", "cash", "ar_days", "ar_90", "denial_rate", "denial_wo", "clean_claim", "dnfb_days", "bad_debt", "pos", "cmi", "cost_to_collect"]


def claims_month(a, claims) -> pd.DataFrame:
    """Original claims adjudicated in each month by hospital and payer, with the denied ones and their dollars. The denial
    rate tile counts claims the same way (kpis), so any hospitals, payers and months of this table give the tile's rate."""
    prim = claims[(claims.claim_kind == "Original") & (claims.adjud_dt >= DISPLAY_START) & (claims.adjud_dt <= T)]
    prim = prim.merge(a[["account_id", "facility_code"]], on="account_id")
    prim = prim.assign(month=prim.adjud_dt.dt.to_period("M").dt.start_time.dt.date.astype(str))
    g = prim.groupby(["month", "facility_code", "payer_id"]).agg(claims=("denied", "size"), denied=("denied", "sum"),
                                                                denied_amt=("denied_amt", "sum")).reset_index()
    g["denied"] = g.denied.astype(int)
    g["denied_amt"] = g.denied_amt.round(2)
    return g


def _r4(v):
    return None if v is None or pd.isna(v) else round(float(v), 4)


def slices(a, den, claims, flows, keys=None) -> tuple[dict, dict]:
    """The 12 KPI tiles (value and prior) and the month-end AR behind net days in AR and billed AR over 90 days, for each
    hospital and each payer, on the definitions kpis() uses for the whole system. Cost to collect has no split by hospital
    or payer, so its slices are empty. keys maps an account column to its slice values (SLICES by default)."""
    keys = keys or SLICES
    code = {k: pd.Categorical(a[k].values, categories=v).codes for k, v in keys.items()}
    if any((c < 0).any() for c in code.values()):
        raise ValueError("an account's hospital or payer is not among the slices")
    months = pd.period_range(DISPLAY_START, AS_OF, freq="M")
    prior_m = (AS_OF - pd.DateOffset(years=1)).to_period("M")
    posted = ~a.charge_missing.values
    exp, gross = a.expected_allowed.values, a.gross_charges.values
    # unbilled at the end of a day as ledger.dnfb_daily counts it: charges posted by then, no final bill by then
    in_dnfb = posted & (a.payer_id.values != R.SELF)
    cp_day = charge_post_dt(a).astype("datetime64[D]")
    fb = _dt(a.final_bill_dt)
    fb_day = np.where(np.isnat(fb), np.datetime64("2100-01-01", "ns"), fb).astype("datetime64[D]")
    hist = {k: [] for k in keys}
    ar = {k: {} for k in keys}
    for m in months:
        me = min(m.end_time.normalize(), AS_OF.normalize())
        t = np.datetime64(me.to_datetime64(), "ns") + np.timedelta64(86399, "s")
        win = posted & (a.disch_dt >= me - pd.Timedelta(days=89)).values & (a.disch_dt <= me + pd.Timedelta(hours=23)).values
        st = state_at(a, den, t)
        bal = st.balance.values
        billed = (bal > 0) & ~st.unbilled.values & (st.days_since_bill.values >= 0)
        gt90 = billed & (st.days_since_service.values > 90)
        w = {"net_ar": net_remaining(a, t), "net_rev_90": np.where(win, exp, 0.0), "billed_ar": np.where(billed, bal, 0.0),
             "billed_ar_90": np.where(gt90, bal, 0.0)}
        if m in (months[-1], prior_m):
            day = np.datetime64(me.date(), "D")
            w["dnfb"] = np.where(in_dnfb, gross * ((cp_day <= day).astype(float) - (fb_day <= day).astype(float)), 0.0)
            w["gross_90"] = np.where(win, gross, 0.0)
        for k, labels in keys.items():
            s = {n: np.bincount(code[k], weights=v, minlength=len(labels)) for n, v in w.items()}
            for i, lab in enumerate(labels):
                hist[k].append({"month": m.start_time.date().isoformat(), k: lab,
                                **{n: round(float(s[n][i]), 2) for n in ("net_ar", "net_rev_90", "billed_ar", "billed_ar_90")}})
                if "dnfb" in s:
                    ar[k].setdefault(lab, {})["value" if m == months[-1] else "prior"] = {n: float(s[n][i]) for n in s}

    prim = claims[claims.claim_kind == "Original"].merge(a[["account_id", *[k for k in keys if k not in claims.columns]]], on="account_id")

    def period(s, e, k):
        acc = a[(a.disch_dt >= s) & (a.disch_dt <= e) & ~a.charge_missing]
        f = flows[(flows.date >= s) & (flows.date <= e)]
        pc = prim[(prim.adjud_dt >= s) & (prim.adjud_dt <= e)]
        ps = prim[(prim.submit_dt >= s) & (prim.submit_dt <= e)]
        ipp = acc[(acc.patient_class == "Inpatient") & (acc.drg != "795")]
        npr = acc.groupby(k, observed=True).expected_allowed.sum()
        cash = f[f.kind == "cash"].groupby(k, observed=True).amount.sum()
        fl = f.groupby([k, "flow"], observed=True).amount.sum()
        den_rate = pc.groupby(k, observed=True).denied.mean()
        clean = ps.groupby(k, observed=True).first_pass_clean.mean()
        cmi = ipp.groupby(k, observed=True).drg_weight.mean()
        out = {}
        for lab in keys[k]:
            n = float(npr.get(lab, 0.0))
            pos, pay = float(fl.get((lab, "Point-of-service collection"), 0.0)), float(fl.get((lab, "Patient payment"), 0.0))
            out[lab] = {"net_revenue": n, "cash": float(cash.get(lab, 0.0)), "denial_rate": den_rate.get(lab), "clean_claim": clean.get(lab),
                        "denial_wo": float(fl.get((lab, "Denial write-off"), 0.0)) / max(n, 1), "bad_debt": float(fl.get((lab, "Bad debt"), 0.0)) / max(n, 1),
                        "pos": pos / max(pos + pay, 1), "cmi": cmi.get(lab)}
        return out

    kpi = {k: [] for k in keys}
    for k, labels in keys.items():
        cur, pri = period(FY_START, T, k), period(PY_START, PY_END, k)
        for lab in labels:
            now, before = ar[k][lab]["value"], ar[k][lab]["prior"]
            pairs = {"ar_days": [r["net_ar"] / max(r["net_rev_90"] / 90, 1) for r in (now, before)],
                     "ar_90": [r["billed_ar_90"] / max(r["billed_ar"], 1) for r in (now, before)],
                     "dnfb_days": [r["dnfb"] / max(r["gross_90"] / 90, 1) for r in (now, before)],
                     "cost_to_collect": [None, None]}
            for tid in TILES:
                v, p = pairs[tid] if tid in pairs else (cur[lab][tid], pri[lab][tid])
                kpi[k].append({k: lab, "id": tid, "value": _r4(v), "prior": _r4(p)})
    return kpi, hist


def ar_snapshot(a, state) -> dict:
    s = state
    live = s.balance.values > 0.5
    df = pd.DataFrame({"fin_class": a.fin_class.values, "payer_id": a.payer_id.values, "facility_code": a.facility_code.values,
                       "status": s.status.values, "age": s.days_since_service.values, "balance": s.balance.values,
                       "patient": s.patient_balance.values, "unbilled": s.unbilled.values})[live]
    edges = [-1, 30, 60, 90, 120, 180, 365, 100000]
    labels = ["0-30", "31-60", "61-90", "91-120", "121-180", "181-365", "365+"]
    df["bucket"] = pd.cut(df.age, edges, labels=labels).astype(str)
    by_fc = df.groupby(["fin_class", "bucket"]).balance.sum().reset_index()
    by_payer = df.groupby(["payer_id", "bucket"]).balance.sum().reset_index()
    by_status = df.groupby("status").agg(balance=("balance", "sum"), accounts=("balance", "size")).reset_index().sort_values("balance", ascending=False)
    return {"by_fin_class": by_fc, "by_payer": by_payer, "by_status": by_status, "total": float(df.balance.sum()),
            "unbilled": float(df[df.unbilled].balance.sum()), "patient": float(df.patient.sum()),
            "credit": float(-s.balance[s.balance < -0.5].sum())}


def collection_curves(a, flows) -> pd.DataFrame:
    """Share of expected reimbursement collected 30, 60, 90 and 120 days after discharge, by financial class (FY2025 services)."""
    c = a[(a.disch_dt >= "2025-01-01") & (a.disch_dt < "2026-01-01") & ~a.charge_missing & (a.payer_id != R.SELF)]
    rows = []
    t_dis = _dt(c.disch_dt)
    cash_cols = [("ins_paid_primary", "ins_pay_dt"), ("denial_recovered", "denial_recovered_dt"), ("sec_paid", "sec_pay_dt"),
                 ("under_recovered", "under_resolved_dt"), ("pt_paid_total", "pt_pay_dt"), ("pos_collected", "disch_dt")]
    for d in [15, 30, 45, 60, 90, 120, 180]:
        got = np.zeros(len(c))
        for amt, dcol in cash_cols:
            dt = _dt(c[dcol])
            got += np.where((~np.isnat(dt)) & (dt <= t_dis + d * DAY), c[amt].values, 0.0)
        g = pd.DataFrame({"fc": c.fin_class.values, "got": got, "exp": c.expected_allowed.values}).groupby("fc").sum()
        for fc, r in g.iterrows():
            rows.append({"fin_class": fc, "days": d, "share": round(float(r.got / max(r.exp, 1)), 4)})
    return pd.DataFrame(rows)


def denial_marts(a, den, claims) -> dict:
    prim = claims[(claims.claim_kind == "Original") & claims.adjud_dt.notna()]
    fy = prim[fy_mask(prim.adjud_dt)]
    d = den[(den.denial_dt <= T)].merge(a[["account_id", "facility_code", "patient_class", "service_line", "fin_class", "chart_linked"]], on="account_id")
    dfy = d[fy_mask(d.denial_dt)]
    weekly = d[d.denial_dt >= AS_OF - pd.Timedelta(days=400)].assign(week=lambda x: x.denial_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize())
    wk_vol = prim[prim.adjud_dt >= AS_OF - pd.Timedelta(days=400)].assign(week=lambda x: x.adjud_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize()).groupby("week").size()
    w = weekly.groupby(["week", "category"]).agg(n=("denial_id", "size"), amt=("denied_amt", "sum")).reset_index()
    w["rate"] = w.n / w.week.map(wk_vol)
    heat = fy.groupby(["payer_id", "denial_category"]).size().unstack(fill_value=0)
    vol = fy.groupby("payer_id").size()
    heat = (heat.div(vol, axis=0)).drop(columns=[""], errors="ignore").stack().rename("rate").reset_index()
    carc = dfy.groupby("carc").agg(n=("denial_id", "size"), amt=("denied_amt", "sum"), wo=("writeoff_amt", "sum")).reset_index().sort_values("amt", ascending=False)
    carc["desc"] = carc.carc.map(lambda c: R.CARC.get(c, ("", "", ""))[1])
    carc["category"] = carc.carc.map(lambda c: R.CARC.get(c, ("", "", ""))[2])
    carc["label"] = carc.carc.map(lambda c: "CO-50" if c == "50L" else f"CO-{c}")
    owner = dfy.groupby(["owner", "preventable"]).agg(n=("denial_id", "size"), amt=("denied_amt", "sum"), wo=("writeoff_amt", "sum")).reset_index()
    resolved = d[(d.resolution_dt <= T) & fy_mask(d.denial_dt)]
    outcome = resolved.groupby("outcome").agg(n=("denial_id", "size"), amt=("denied_amt", "sum"), rec=("recovered_amt", "sum"), wo=("writeoff_amt", "sum")).reset_index()
    appeals = resolved[resolved.action == "Appeal"].groupby(["payer_id", "category"]).agg(n=("denial_id", "size"), won=("recovered_amt", lambda s: (s > 0).sum()),
                                                                                           amt=("denied_amt", "sum"), rec=("recovered_amt", "sum")).reset_index()
    appeals["overturn_rate"] = appeals.won / appeals.n
    by_cat = dfy.groupby("category").agg(n=("denial_id", "size"), amt=("denied_amt", "sum"), wo=("writeoff_amt", "sum"), rec=("recovered_amt", "sum")).reset_index().sort_values("amt", ascending=False)
    by_fac = dfy.groupby(["facility_code", "category"]).agg(n=("denial_id", "size"), amt=("denied_amt", "sum")).reset_index()
    open_d = d[(d.denial_dt <= T) & (d.resolution_dt > T)]
    open_stage = open_d.assign(stage=np.where(open_d.action_dt <= T, np.where(open_d.action == "Appeal", "Appeal submitted", "Corrected claim sent"), "In rework")).groupby(["category", "stage"]).agg(n=("denial_id", "size"), amt=("denied_amt", "sum")).reset_index()
    return {"weekly": w, "heat": heat, "carc": carc, "owner": owner, "outcome": outcome, "appeals": appeals, "by_category": by_cat,
            "by_facility": by_fac, "open_stage": open_stage, "fy_claims": int(len(fy)), "fy_denials": int(fy.denied.sum())}


def payer_scorecard(a, den, claims, state, flows) -> pd.DataFrame:
    prim = claims[(claims.claim_kind == "Original") & claims.adjud_dt.notna()]
    fy = prim[fy_mask(prim.adjud_dt)]
    acc = a[fy_mask(a.disch_dt) & ~a.charge_missing]
    paid = a[a.ins_pay_dt.notna() & fy_mask(a.ins_pay_dt) & ~a.denied]
    dtp = paid.assign(d=(paid.ins_pay_dt - paid.submit_dt).dt.days).groupby("payer_id").d.median()
    under = a[a.remit_dt.notna() & fy_mask(a.remit_dt) & ~a.denied].groupby("payer_id").agg(u_n=("under_amt", lambda s: (s > 0).mean()), u_amt=("under_amt", "sum"))
    d = den[fy_mask(den.resolution_dt) & (den.action == "Appeal")]
    over = d.groupby("payer_id").recovered_amt.apply(lambda s: (s > 0).mean())
    st = pd.DataFrame({"payer_id": a.payer_id.values, "bal": state.balance.values, "age": state.days_since_service.values,
                       "billed": (~state.unbilled.values) & (state.balance.values > 0)})
    ar = st[st.billed].groupby("payer_id").agg(ar=("bal", "sum"), ar90=("bal", lambda s: 0))
    ar90 = st[st.billed & (st.age > 90)].groupby("payer_id").bal.sum()
    closed = a[(a.disch_dt >= "2025-01-01") & (a.disch_dt < "2025-10-01") & ~a.charge_missing]
    coll = closed.assign(got=closed.ins_paid_primary + closed.denial_recovered + closed.sec_paid + closed.under_recovered).groupby("payer_id").agg(got=("got", "sum"), exp=("expected_allowed", "sum"))
    out = pd.DataFrame({"payer_id": [p["id"] for p in R.PAYERS if p["id"] != R.SELF]})
    out["payer"] = out.payer_id.map(PAYER_NAME)
    out["short"] = out.payer_id.map(PAYER_SHORT)
    out["fin_class"] = out.payer_id.map({p["id"]: R.FIN_CLASSES[p["fc"]] for p in R.PAYERS})
    out["claims"] = out.payer_id.map(fy.groupby("payer_id").size()).fillna(0).astype(int)
    out["net_revenue"] = out.payer_id.map(acc.groupby("payer_id").expected_allowed.sum()).fillna(0)
    out["denial_rate"] = out.payer_id.map(fy.groupby("payer_id").denied.mean())
    out["denied_amt"] = out.payer_id.map(fy.groupby("payer_id").denied_amt.sum()).fillna(0)
    out["days_to_pay"] = out.payer_id.map(dtp)
    out["underpaid_rate"] = out.payer_id.map(under.u_n)
    out["underpaid_amt"] = out.payer_id.map(under.u_amt).fillna(0)
    out["appeal_overturn"] = out.payer_id.map(over)
    out["billed_ar"] = out.payer_id.map(ar.ar).fillna(0)
    out["ar_over_90"] = out.payer_id.map(ar90).fillna(0) / out.billed_ar.replace(0, np.nan)
    out["net_collection_rate"] = out.payer_id.map(coll.got / coll.exp)
    out["timely_filing_days"] = out.payer_id.map({p["id"]: p["tf"] for p in R.PAYERS})
    # monthly denial rate for sparklines
    m = prim[prim.adjud_dt >= DISPLAY_START].assign(month=lambda x: x.adjud_dt.dt.to_period("M").dt.start_time.dt.date.astype(str)).groupby(["payer_id", "month"]).denied.mean().reset_index()
    out["spark"] = out.payer_id.map({pid: [{"m": r.month, "v": round(float(r.denied), 4)} for _, r in g.iterrows()] for pid, g in m.groupby("payer_id")})
    return out.sort_values("net_revenue", ascending=False).reset_index(drop=True)


def midcycle(a, dnfb, state) -> dict:
    d = dnfb[dnfb.date >= AS_OF - pd.Timedelta(days=180)].copy()
    unb = a[state.unbilled.values].copy()
    s_unb = state[state.unbilled.values]
    today = AS_OF.normalize()
    hold_end = unb.disch_dt.dt.normalize() + pd.to_timedelta(np.select([unb.patient_class == "Inpatient", unb.bill_system == "PB"], [3, 1], 2), unit="D")
    coding_done = unb.disch_dt.dt.normalize() + pd.to_timedelta(np.where(unb.patient_class == "Inpatient", np.maximum(0, unb.coding_days - 1), unb.coding_days) + np.maximum(unb.charge_lag_days, 0), unit="D")
    reason = np.select(
        [hold_end > today, (unb.cdi_query.values) & (coding_done > today) & (unb.cdi_query_days.values > 0), coding_done > today, unb.claim_edit.values],
        ["Within bill hold", "CDI query open", "Coding not complete", "Claim edit hold"], "Charge review")
    reasons = pd.DataFrame({"facility_code": unb.facility_code.values, "reason": reason, "amt": unb.gross_charges.values,
                            "age": s_unb.days_since_service.values}).groupby(["facility_code", "reason"]).agg(amt=("amt", "sum"), n=("amt", "size"), oldest=("age", "max")).reset_index()
    ip = a[(a.patient_class == "Inpatient") & (a.final_bill_dt.notna()) & (a.disch_dt >= AS_OF - pd.Timedelta(days=400))]
    lag = ip.assign(week=ip.disch_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize(), lag=(ip.final_bill_dt - ip.disch_dt.dt.normalize()).dt.days)
    lag = lag[lag.week <= AS_OF - pd.Timedelta(days=10)].groupby(["facility_code", "week"]).lag.mean().reset_index()
    ipf = a[(a.patient_class == "Inpatient") & fy_mask(a.disch_dt)]
    cdi = ipf.groupby("facility_code").agg(discharges=("account_id", "size"), reviewed=("cdi_reviewed", "mean"), queried=("cdi_query", "mean"),
                                           agreed=("cdi_outcome", lambda s: (s == "Agreed").sum()), missed=("cdi_missed", "mean"), cmi=("drg_weight", "mean")).reset_index()
    pb = a[(a.bill_system == "PB") & fy_mask(a.disch_dt)]
    prov = pb.groupby(["attending_prov_id", "attending_name"]).agg(visits=("account_id", "size"), lag=("charge_lag_days", "mean"), slow=("slow_charge_provider", "max")).reset_index()
    prov = prov[prov.visits >= 60].sort_values("lag", ascending=False)
    late = a[fy_mask(a.disch_dt)].groupby("facility_code").late_charge.mean().rename("late_charge_rate").reset_index()
    return {"dnfb": d, "reasons": reasons, "unbilled_reason": reason, "coding_lag": lag, "cdi": cdi, "pb_lag": prov, "late": late,
            "pb_lag_summary": {"providers": int(len(prov)), "slow_providers": int(prov.slow.sum()),
                               "slow_share_of_lag_days": float((prov[prov.slow].lag * prov[prov.slow].visits).sum() / max((prov.lag * prov.visits).sum(), 1))}}


def access(a, claims) -> dict:
    m = a[a.disch_dt >= DISPLAY_START]
    ed = m[m.patient_class == "Emergency"]
    ed_w = ed.assign(week=ed.disch_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize(), off_hours=(ed.admit_dt.dt.dayofweek >= 5) | (ed.admit_dt.dt.hour >= 19) | (ed.admit_dt.dt.hour < 7))
    cwh = ed_w.assign(site=np.where(ed_w.facility_code == "CWH", "Contoso Western", "Other six hospitals")).groupby(["site", "off_hours", "week"]).agg(
        verified=("elig_verified", "mean"), reg_err=("registration_error", lambda s: (s != "").mean()), n=("account_id", "size")).reset_index()
    elig_m = m.groupby([m.facility_code, m.disch_dt.dt.to_period("M").dt.start_time.dt.date.astype(str)]).elig_verified.mean().rename("verified").reset_index()
    elig_m.columns = ["facility_code", "month", "verified"]
    ar = m[m.auth_required]
    auth_m = ar.assign(month=ar.disch_dt.dt.to_period("M").dt.start_time.dt.date.astype(str)).groupby(["payer_id", "patient_class", "month"]).agg(
        missing=("auth_status", lambda s: (s == "Missing").mean()), n=("account_id", "size")).reset_index()
    pos = m[m.bill_system.isin(["PB", "HB"]) & (m.patient_resp > 0)].groupby(m.disch_dt.dt.to_period("M").dt.start_time.dt.date.astype(str)).agg(
        pos_rate=("pos_collected", lambda s: (s > 0).mean())).reset_index().rename(columns={"disch_dt": "month"})
    est = m[m.sched_lead_days > 0].groupby("fin_class").estimate_given.mean().rename("estimate_rate").reset_index()
    return {"ed_weekly": cwh, "elig_monthly": elig_m, "auth_monthly": auth_m, "pos_monthly": pos, "estimates": est}


def patient_finance(a, flows, state) -> dict:
    m = a[(a.disch_dt >= DISPLAY_START) & ~a.charge_missing & (a.payer_id != R.SELF)]
    pr = m.groupby([m.disch_dt.dt.to_period("M").dt.start_time.dt.date.astype(str), "plan_type"]).patient_resp.sum().reset_index()
    pr.columns = ["month", "plan_type", "patient_resp"]
    hd = m.groupby(m.disch_dt.dt.to_period("M").dt.start_time.dt.date.astype(str)).agg(hdhp_share=("plan_type", lambda s: (s == "HDHP").mean()),
                                                                                      resp_share=("patient_resp", "sum"), exp=("expected_allowed", "sum")).reset_index()
    hd["resp_share"] = hd.resp_share / hd.exp
    hd = hd.drop(columns="exp").rename(columns={"disch_dt": "month"})
    pc = flows[flows.flow.isin(["Patient payment", "Point-of-service collection", "Bad debt", "Charity care"]) & (flows.date >= DISPLAY_START)]
    pcm = pc.groupby([pc.date.dt.to_period("M").dt.start_time.dt.date.astype(str), "flow"]).amount.sum().reset_index()
    pcm.columns = ["month", "flow", "amount"]
    st = a[(a.first_statement_dt.notna()) & (a.pt_pay_dt.notna()) & fy_mask(a.first_statement_dt)]
    days_to_pay = float((st.pt_pay_dt - st.first_statement_dt).dt.days.median()) if len(st) else None
    live = state.patient_balance.values > 0
    return {"resp_monthly": pr, "hdhp": hd, "patient_cash": pcm, "days_to_pay": days_to_pay,
            "open_patient_balance": float(state.patient_balance.values[live].sum()), "open_patient_accounts": int(live.sum()),
            "plans_active": int((a.payment_plan.values & live).sum())}


def benchmarks(pub, K) -> dict:
    out = {}
    cr = pub.get("cost_report")
    if cr is not None and len(cr):
        out["ma_peers"] = cr[["hospital", "beds", "teaching", "net_patient_revenue", "net_days_in_ar", "bad_debt_pct_npr", "charity_cost_pct_npr", "contractual_pct"]].copy()
    mup = pub.get("mup")
    if mup is not None and len(mup):
        g = mup.groupby("drg").apply(lambda d: pd.Series({"discharges": d.Tot_Dschrgs.sum(),
                                                         "avg_charge": (d.Avg_Submtd_Cvrd_Chrg * d.Tot_Dschrgs).sum() / d.Tot_Dschrgs.sum(),
                                                         "avg_medicare": (d.Avg_Mdcr_Pymt_Amt * d.Tot_Dschrgs).sum() / d.Tot_Dschrgs.sum(),
                                                         "avg_total": (d.Avg_Tot_Pymt_Amt * d.Tot_Dschrgs).sum() / d.Tot_Dschrgs.sum()}), include_groups=False).reset_index()
        out["ma_drg"] = g
    out["tic"] = pub.get("tic")
    out["published"] = [
        {"metric": "Net days in AR", "value": 43.6, "source": "HFMA 2026 MAP Award winners, median"},
        {"metric": "Net days in AR", "value": 52.6, "source": "Kodiak, all users, 2025 median"},
        {"metric": "Initial denial rate", "value": 0.1063, "source": "Kodiak, first half 2026"},
        {"metric": "Denial write-offs, % of net revenue", "value": 0.025, "source": "HFMA 2026 MAP Award winners, median"},
        {"metric": "Final denials, % of net revenue", "value": 0.0307, "source": "Kodiak, first half 2026"},
        {"metric": "AR over 90 days", "value": 0.337, "source": "Kodiak, 2025 median"},
        {"metric": "Bad debt, % of revenue", "value": 0.013, "source": "Kodiak, 2025 median"},
        {"metric": "Point-of-service cash", "value": 0.405, "source": "HFMA 2026 MAP Award winners, median"},
        {"metric": "Cost to collect", "value": 0.035, "source": "McKinsey, typical 3% to 4%"},
    ]
    return out


def scheduled_cases(a, rng) -> pd.DataFrame:
    """Visits scheduled for the 21 days after the as-of day, with their authorization and eligibility status today."""
    hist = a[(a.sched_lead_days > 0) & (a.disch_dt >= AS_OF - pd.Timedelta(days=60))]
    per_day = len(hist) / 60
    days = pd.date_range(AS_OF + pd.Timedelta(days=1), periods=21, freq="D")
    rows = []
    for d in days:
        k = int(per_day * (1.25 if d.dayofweek < 5 else 0.12))
        if k <= 0:
            continue
        s = hist.sample(k, random_state=int(d.strftime("%Y%m%d")) % 100000, replace=True)
        rows.append(s.assign(service_date=d))
    sc = pd.concat(rows, ignore_index=True)
    n = len(sc)
    out_days = (sc.service_date - AS_OF.normalize()).dt.days.values
    req = sc.auth_required.values
    hum = (sc.payer_id.values == R.HUM_MA) & (sc.patient_class.values == "Outpatient imaging") & np.isin(sc.proc_code.values, ["70553", "72148", "73721", "71260", "74177", "78815"])
    p_done = np.clip(0.97 - out_days * 0.028, 0.35, 0.97)
    p_done = np.where(hum, p_done * 0.55, p_done)
    u = rng.random(n)
    status = np.where(~req, "Not required", np.where(u < p_done, "Approved", np.where(u < p_done + (1 - p_done) * 0.45, "Submitted, pending", "Not started")))
    sc["auth_status_today"] = status
    sc["elig_status_today"] = np.where(rng.random(n) < np.clip(0.98 - out_days * 0.02, 0.55, 0.98), "Verified", "Not yet checked")
    # chance the authorization is still missing on the day of service, from history by status and lead time
    p_missing = np.select([status == "Approved", status == "Not required", status == "Submitted, pending"],
                          [0.01, 0.0, np.clip(0.25 - out_days * 0.006, 0.08, 0.25)], np.clip(0.75 - out_days * 0.02, 0.35, 0.75))
    p_missing = np.where(hum & (status != "Approved"), np.minimum(p_missing * 1.4, 0.92), p_missing)
    sc["p_auth_missing"] = np.round(p_missing, 3)
    sc["at_risk_amt"] = np.round(sc.expected_allowed.values * p_missing * 0.82, 2)
    sc["case_id"] = 9_100_000 + np.arange(n)
    sc["patient_name"] = rng.choice(R.FIRST_NAMES, n) + " " + rng.choice(R.LAST_NAMES, n)
    keep = ["case_id", "service_date", "patient_name", "facility_code", "patient_class", "service_line", "proc_code", "proc_desc", "drg", "drg_name",
            "payer_id", "payer_name", "plan_type", "fin_class", "expected_allowed", "gross_charges", "patient_resp", "auth_required",
            "auth_status_today", "elig_status_today", "p_auth_missing", "at_risk_amt", "estimate_given"]
    return sc[keep]
