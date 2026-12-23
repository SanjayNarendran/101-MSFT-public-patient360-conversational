"""Ledger views of the simulated accounts: claims, the state of every account on a given day, daily cash and AR flows,
DNFB history and month-end AR. Everything is computed from the account events, so the KPIs, worklists and models
agree with each other to the cent.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import reference as R
from .simulate import AS_OF, DAY

T = np.datetime64(AS_OF.to_datetime64(), "ns") + np.timedelta64(86399, "s")   # end of the as-of day


def _dt(s):
    return pd.to_datetime(s).values.astype("datetime64[ns]")


def charge_post_dt(a: pd.DataFrame):
    return _dt(a.disch_dt.dt.normalize() + pd.to_timedelta(a.charge_lag_days, unit="D"))


def reductions(a: pd.DataFrame) -> list[tuple[str, np.ndarray, np.ndarray, str]]:
    """(name, amount, date, kind) for every event that lowers an account balance. kind is 'cash' or 'adjustment'."""
    plan = a.payment_plan.values
    pt_lump = np.where(plan, 0.0, a.pt_paid_total.values)
    return [
        ("Contractual adjustment", a.contractual.values, _dt(a.contractual_dt), "adjustment"),
        ("Insurance payment", a.ins_paid_primary.values, _dt(a.ins_pay_dt), "cash"),
        ("Denial recovery", a.denial_recovered.values, _dt(a.denial_recovered_dt), "cash"),
        ("Denial write-off", a.denial_writeoff.values, _dt(a.denial_writeoff_dt), "adjustment"),
        ("Secondary payment", a.sec_paid.values, _dt(a.sec_pay_dt), "cash"),
        ("Underpayment recovery", a.under_recovered.values, _dt(a.under_resolved_dt), "cash"),
        ("Underpayment write-off", a.under_writeoff.values, _dt(a.under_resolved_dt), "adjustment"),
        ("Point-of-service collection", a.pos_collected.values, _dt(a.disch_dt), "cash"),
        ("Patient payment", pt_lump, _dt(a.pt_pay_dt), "cash"),
        ("Charity care", a.charity_amt.values, _dt(a.charity_dt), "adjustment"),
        ("Bad debt", a.bad_debt_amt.values, _dt(a.bad_debt_dt), "adjustment"),
        ("Small balance write-off", a.small_bal_wo.values, _dt(a.small_bal_dt), "adjustment"),
        ("Refund", -a.credit_refund.values, _dt(a.credit_refund_dt), "cash"),
    ]


def plan_paid_by(a: pd.DataFrame, t) -> np.ndarray:
    """Payment-plan money received by t (paid evenly between the first payment and the plan's end)."""
    start = _dt(a.pt_pay_dt)
    end = _dt(a.pt_plan_end_dt)
    total = np.where(a.payment_plan.values, a.pt_paid_total.values, 0.0)
    span = (end - start) / DAY
    done = np.where(np.isnat(start) | (span <= 0), 0.0, np.clip(((t - start) / DAY) / np.where(span > 0, span, 1), 0, 1))
    return total * np.nan_to_num(done)


def state_at(a: pd.DataFrame, den: pd.DataFrame, t=T) -> pd.DataFrame:
    """Balances and status of every account at time t."""
    posted = (~a.charge_missing.values) & (charge_post_dt(a) <= t)
    charges = np.where(posted, a.gross_charges.values, 0.0)
    red = np.zeros(len(a))
    for _, amt, dt, _ in reductions(a):
        red += np.where((~np.isnat(dt)) & (dt <= t), amt, 0.0)
    red += plan_paid_by(a, t)
    bal = np.round(charges - red, 2)
    first = _dt(a.first_statement_dt)
    pt_paid = np.where(a.payment_plan.values, plan_paid_by(a, t), np.where(_dt(a.pt_pay_dt) <= t, a.pt_paid_total.values, 0.0))
    pt_red = pt_paid
    for col, dcol in [("charity_amt", "charity_dt"), ("bad_debt_amt", "bad_debt_dt"), ("small_bal_wo", "small_bal_dt")]:
        pt_red = pt_red + np.where(_dt(a[dcol]) <= t, a[col].values, 0.0)
    pt_bal = np.where((~np.isnat(first)) & (first <= t), np.maximum(a.patient_balance_orig.values - pt_red, 0), 0.0)
    pt_bal = np.round(np.minimum(pt_bal, np.maximum(bal, 0)), 2)
    fb = _dt(a.final_bill_dt)
    unbilled = posted & ((np.isnat(fb)) | (fb > t)) & (a.payer_id.values != R.SELF)
    adj = _dt(a.adjud_dt)
    pending = (~unbilled) & (~np.isnat(fb)) & (fb <= t) & ((np.isnat(adj)) | (adj > t)) & (a.payer_id.values != R.SELF)
    dd = den.set_index("account_id")
    d_dt = _dt(a.account_id.map(dd.denial_dt))
    r_dt = _dt(a.account_id.map(dd.resolution_dt))
    denial_open = (~np.isnat(d_dt)) & (d_dt <= t) & (r_dt > t)
    u_dt = _dt(a.under_resolved_dt)
    under_open = (a.under_amt.values > 0) & (_dt(a.remit_dt) <= t) & (u_dt > t)
    sec_open = (a.sec_paid.values > 0) & (adj <= t) & (_dt(a.sec_pay_dt) > t)
    plan_open = a.payment_plan.values & (pt_bal > 0)
    self_pay = a.payer_id.values == R.SELF
    status = np.select(
        [a.charge_missing.values, ~posted, unbilled, pending, denial_open, under_open, sec_open, plan_open, pt_bal > 0,
         (bal > 0.5) & self_pay, bal > 0.5, bal < -0.5],
        ["No charges posted", "Charges not yet posted", "Unbilled (DNFB)", "Billed, awaiting payer", "Denied, in rework or appeal",
         "Paid, underpayment open", "Secondary pending", "Payment plan", "Patient balance", "Self-pay, first statement pending",
         "Patient share, statement pending", "Credit balance"],
        "Closed")
    return pd.DataFrame({
        "account_id": a.account_id.values, "balance": bal, "patient_balance": pt_bal,
        "insurance_balance": np.round(np.where(bal > 0, bal - pt_bal, 0), 2), "status": status, "unbilled": unbilled,
        "pending": pending, "denial_open": denial_open, "under_open": under_open,
        "days_since_service": ((t - _dt(a.disch_dt)) / DAY).astype(int),
        "days_since_bill": np.where(np.isnat(fb) | (fb > t), -1, ((t - fb) / DAY)).astype(int),
    })


def daily_flows(a: pd.DataFrame, dims=("payer_id", "facility_code", "fin_class", "patient_class")) -> pd.DataFrame:
    """Daily sums of charges and every reduction, by the given dimensions (long format)."""
    keys = [a[d].values for d in dims]
    out = []

    def add(name, amt, dt, kind):
        m = (~np.isnat(dt)) & (amt != 0) & (dt <= T)
        if not m.any():
            return
        f = pd.DataFrame({"date": pd.to_datetime(dt[m]).normalize(), "amount": amt[m], **{d: k[m] for d, k in zip(dims, keys)}})
        g = f.groupby(["date", *dims], observed=True).amount.sum().reset_index()
        g["flow"], g["kind"] = name, kind
        out.append(g)

    posted = ~a.charge_missing.values
    add("Gross charges", np.where(posted, a.gross_charges.values, 0.0), charge_post_dt(a), "charge")
    add("Expected reimbursement", np.where(posted, a.expected_allowed.values, 0.0), _dt(a.disch_dt.dt.normalize()), "revenue")
    for name, amt, dt, kind in reductions(a):
        add(name, amt, dt, kind)
    # payment plans: monthly instalments
    plan = a[a.payment_plan.values & (a.pt_paid_total.values > 0)]
    if len(plan):
        months = plan.plan_months.clip(lower=1).values
        rep = np.repeat(np.arange(len(plan)), months)
        k = np.concatenate([np.arange(m) for m in months])
        dt = _dt(plan.pt_pay_dt)[rep] + (k * 30) * DAY
        amt = (plan.pt_paid_total.values / months)[rep]
        sub = plan.iloc[rep]
        m = dt <= T
        f = pd.DataFrame({"date": pd.to_datetime(dt[m]).normalize(), "amount": amt[m], **{d: sub[d].values[m] for d in dims}})
        g = f.groupby(["date", *dims], observed=True).amount.sum().reset_index()
        g["flow"], g["kind"] = "Patient payment", "cash"
        out.append(g)
    return pd.concat(out, ignore_index=True)


def claims_table(a: pd.DataFrame, den: pd.DataFrame) -> pd.DataFrame:
    """Primary claims, corrected claims and secondary claims (one row per submission), cut off at the as-of day."""
    b = a[a.final_bill_dt.notna() & (a.payer_id != R.SELF)]
    sub = _dt(b.submit_dt)
    prim = pd.DataFrame({
        "account_id": b.account_id.values, "claim_seq": 1, "claim_kind": "Original", "payer_id": b.payer_id.values,
        "form": np.where(b.bill_system.values == "PB", "837P", "837I"),
        "created_dt": pd.to_datetime(sub - b.edit_days.values * DAY), "submit_dt": pd.to_datetime(sub),
        "edit_hold": b.claim_edit.values, "edit_type": b.edit_type.values, "rejected": b.ch_rejected.values,
        "accept_dt": b.accept_dt.values, "adjud_dt": b.adjud_dt.values,
        "billed_amt": b.gross_charges.values, "expected_amt": b.expected_allowed.values,
        "paid_amt": b.ins_paid_primary.values, "denied_amt": b.denied_amt.values, "denied": b.denied.values,
        "carc": b.carc.values, "denial_category": b.denial_category.values,
    })
    prim["first_pass_clean"] = ~prim.edit_hold & ~prim.rejected & ~prim.denied
    dc = den[den.action == "Corrected claim"].merge(a[["account_id", "payer_id", "bill_system", "gross_charges"]], on=["account_id", "payer_id"])
    corr = pd.DataFrame({
        "account_id": dc.account_id.values, "claim_seq": 2, "claim_kind": "Corrected", "payer_id": dc.payer_id.values,
        "form": np.where(dc.bill_system.values == "PB", "837P", "837I"), "created_dt": dc.action_dt.values, "submit_dt": dc.action_dt.values,
        "edit_hold": False, "edit_type": "", "rejected": False, "accept_dt": dc.action_dt.values, "adjud_dt": dc.resolution_dt.values,
        "billed_amt": dc.gross_charges.values, "expected_amt": dc.denied_amt.values, "paid_amt": dc.recovered_amt.values,
        "denied_amt": np.where(dc.recovered_amt.values > 0, 0, dc.denied_amt.values), "denied": dc.recovered_amt.values <= 0,
        "carc": "", "denial_category": "", "first_pass_clean": False,
    })
    s = a[a.sec_paid > 0]
    sec = pd.DataFrame({
        "account_id": s.account_id.values, "claim_seq": 3, "claim_kind": "Secondary", "payer_id": s.secondary_payer_id.values,
        "form": np.where(s.bill_system.values == "PB", "837P", "837I"), "created_dt": pd.to_datetime(_dt(s.adjud_dt) + DAY),
        "submit_dt": pd.to_datetime(_dt(s.adjud_dt) + DAY), "edit_hold": False, "edit_type": "", "rejected": False,
        "accept_dt": pd.to_datetime(_dt(s.adjud_dt) + DAY), "adjud_dt": pd.to_datetime(_dt(s.sec_pay_dt) - 2 * DAY),
        "billed_amt": s.gross_charges.values, "expected_amt": s.pr_primary.values, "paid_amt": s.sec_paid.values,
        "denied_amt": 0.0, "denied": False, "carc": "", "denial_category": "", "first_pass_clean": True,
    })
    c = pd.concat([prim, corr, sec], ignore_index=True)
    c = c[_dt(c.submit_dt) <= T].copy()
    pending = _dt(c.adjud_dt) > T
    c.loc[pending, ["paid_amt", "denied_amt"]] = 0.0
    c.loc[pending, "denied"] = False
    c.loc[pending, ["carc", "denial_category"]] = ""
    c.loc[pending, "adjud_dt"] = pd.NaT
    c["status"] = np.select([pending, c.denied.values, c.paid_amt.values > 0], ["Pending", "Denied", "Paid"], "Paid, zero")
    c = c.sort_values(["submit_dt", "account_id", "claim_seq"]).reset_index(drop=True)
    c.insert(0, "claim_id", 8_000_000_000 + np.arange(1, len(c) + 1))
    return c


def dnfb_daily(a: pd.DataFrame, start, by="facility_code") -> pd.DataFrame:
    """Discharged-not-final-billed dollars and accounts at the end of every day from start to the as-of day."""
    m = (~a.charge_missing.values) & (a.payer_id.values != R.SELF)
    cp = charge_post_dt(a)[m]
    fb = _dt(a.final_bill_dt)[m]
    fb = np.where(np.isnat(fb), np.datetime64("2100-01-01", "ns"), fb)
    amt = a.gross_charges.values[m]
    key = a[by].values[m]
    days = pd.date_range(start, AS_OF.normalize(), freq="D")
    rows = []
    for k in np.unique(key):
        kk = key == k
        cpd = pd.to_datetime(cp[kk]).normalize()
        fbd = pd.to_datetime(fb[kk]).normalize()
        add = pd.Series(amt[kk], index=cpd).groupby(level=0).sum()
        rem = pd.Series(amt[kk], index=fbd).groupby(level=0).sum()
        addn = pd.Series(1, index=cpd).groupby(level=0).sum()
        remn = pd.Series(1, index=fbd).groupby(level=0).sum()
        idx = add.index.union(rem.index).union(days)
        dol = (add.reindex(idx, fill_value=0) - rem.reindex(idx, fill_value=0)).cumsum()
        cnt = (addn.reindex(idx, fill_value=0) - remn.reindex(idx, fill_value=0)).cumsum()
        rows.append(pd.DataFrame({"date": days, by: k, "dnfb_amt": dol.reindex(days).values, "dnfb_accounts": cnt.reindex(days).values}))
    return pd.concat(rows, ignore_index=True)


def month_ends(start, end=AS_OF):
    me = pd.date_range(start, end, freq="ME")
    return list(me) + ([end.normalize()] if me[-1] < end.normalize() else [])


def ar_history(a: pd.DataFrame, den: pd.DataFrame, start) -> pd.DataFrame:
    """Month-end total, billed and unbilled AR with aging buckets, by financial class."""
    rows = []
    bucket_edges = [-1, 30, 60, 90, 120, 180, 365, 100000]
    labels = ["0-30", "31-60", "61-90", "91-120", "121-180", "181-365", "365+"]
    for me in month_ends(start):
        t = np.datetime64(me.to_datetime64(), "ns") + np.timedelta64(86399, "s")
        s = state_at(a, den, t)
        live = s.balance.values > 0.5
        age = s.days_since_service.values
        bkt = pd.cut(age, bucket_edges, labels=labels)
        f = pd.DataFrame({"fin_class": a.fin_class.values, "bucket": bkt, "balance": np.where(live, s.balance.values, 0),
                          "unbilled": np.where(live & s.unbilled.values, s.balance.values, 0),
                          "patient": np.where(live, s.patient_balance.values, 0),
                          "denial_open": np.where(live & s.denial_open.values, s.balance.values, 0)})
        g = f.groupby(["fin_class", "bucket"], observed=True)[["balance", "unbilled", "patient", "denial_open"]].sum().reset_index()
        g["month_end"] = me.normalize()
        rows.append(g)
    return pd.concat(rows, ignore_index=True)
