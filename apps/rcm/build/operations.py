"""Work queues as they stand on the as-of day. Every item carries the dollars at stake, the probability that working
it pays off, a deadline, the expected value and the next step, so one ranked list can mix queues."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import reference as R
from .ledger import T, _dt
from .simulate import AS_OF, DAY

WQ = {w[0]: {"name": w[1], "team": w[2]} for w in R.WORK_QUEUES}
DENIAL_WQ = {"Eligibility and registration": "WQ401", "Provider enrollment": "WQ401", "Prior authorization": "WQ402",
             "Medical necessity": "WQ403", "Level of care": "WQ403", "Coding and bundling": "WQ404",
             "Missing information and documentation": "WQ404", "Non-covered service": "WQ404", "Duplicate claim": "WQ404", "Timely filing": "WQ404"}
NEXT_STEP = {
    "Eligibility and registration": "Run a new eligibility check, correct the coverage and send a corrected claim",
    "Provider enrollment": "Confirm the rendering provider's enrollment and resubmit",
    "Prior authorization": "Request a retro-authorization or appeal with the clinical record",
    "Medical necessity": "Appeal with the clinical record and the payer's medical policy",
    "Level of care": "Request a peer-to-peer review; appeal with the two-midnight documentation",
    "Coding and bundling": "Review the code pair and modifiers; send a corrected claim",
    "Missing information and documentation": "Attach the requested records and resubmit",
    "Non-covered service": "Check the waiver or ABN; bill the patient or write off",
    "Duplicate claim": "Confirm the original claim's status and void the duplicate",
    "Timely filing": "Send proof of timely filing or write off",
}


def _base(a: pd.DataFrame, ids) -> pd.DataFrame:
    s = a.set_index("account_id").loc[ids]
    return pd.DataFrame({
        "account_id": ids, "patient_name": s.patient_name.values, "mrn": s.mrn.values, "chart_linked": s.chart_linked.values,
        "facility_code": s.facility_code.values, "patient_class": s.patient_class.values, "payer_id": s.payer_id.values,
        "service_date": s.disch_dt.dt.normalize().values, "service": np.where(s.patient_class.values == "Inpatient", "DRG " + s.drg.astype(str).values, s.proc_code.astype(str).values),
        "service_desc": s.proc_desc.values,
    })


def build(a, den, claims, state, risk, appeal_scores, under_open, prop_scores, sched, midcycle_reasons) -> pd.DataFrame:
    items = []
    today = AS_OF.normalize()
    tf = a.payer_id.map({p["id"]: p["tf"] for p in R.PAYERS}).values
    filing_deadline = a.disch_dt.dt.normalize() + pd.to_timedelta(np.minimum(tf, 3650), unit="D")
    a = a.assign(filing_deadline=filing_deadline)
    risk_by = risk.set_index("account_id")

    def add(wq, df, amount, prob, deadline, reason, step):
        if not len(df):
            return
        f = df.copy()
        f["wq_id"] = wq
        f["amount"] = np.round(np.asarray(amount, dtype=float), 2)
        f["probability"] = np.round(np.clip(np.asarray(prob, dtype=float), 0, 1), 3)
        f["deadline"] = pd.to_datetime(deadline)
        f["reason"] = reason
        f["next_step"] = step
        items.append(f)

    unb = state.unbilled.values & (a.payer_id.values != R.SELF)
    U = a[unb]
    reasons = midcycle_reasons

    # HIM coding, CDI, claim edits (unbilled accounts by reason)
    for reason_name, wq, step in [("Coding not complete", "WQ201", "Code the account and release the claim"),
                                  ("CDI query open", "WQ202", "Follow up the open physician query"),
                                  ("Claim edit hold", "WQ301", "Fix the claim edit and release the claim")]:
        m = reasons == reason_name
        sub = U[m]
        f = _base(a, sub.account_id.values)
        r = risk_by.reindex(sub.account_id.values)
        add(wq, f, sub.gross_charges.values * 0 + sub.expected_allowed.values, 1 - r.denial_risk.fillna(0.1).values * 0.5,
            sub.filing_deadline.values, np.where(sub.patient_class.values == "Inpatient", "Discharged " + sub.disch_dt.dt.strftime("%d %b").values, reason_name),
            np.where(r.fix.fillna("").values != "", step + "; " + r.fix.fillna("").str.lower().values, step))
    # pre-bill CDI opportunities on unbilled inpatient accounts
    cdi = U[U.cdi_missed.values]
    if len(cdi):
        f = _base(a, cdi.account_id.values)
        add("WQ202", f, cdi.expected_allowed.values * 0.28, 0.7, cdi.filing_deadline.values, "Possible " + cdi.cdi_indicator.str.lower().values + " not documented",
            "Review the record and query the attending about " + cdi.cdi_indicator.str.lower().values)
    # documented services with no charge (last 90 days)
    miss = a[a.charge_missing.values & (a.disch_dt >= AS_OF - pd.Timedelta(days=90)) & (a.payer_id.values != R.SELF)]
    f = _base(a, miss.account_id.values)
    add("WQ203", f, miss.expected_allowed.values, 0.95, miss.filing_deadline.values,
        "Report signed, no " + miss.proc_code.astype(str).values + " charge posted", "Post the technical charge and bill the claim")
    # clearinghouse rejections not yet accepted
    rej = a[a.ch_rejected.values & (_dt(a.submit_dt) <= T) & (_dt(a.accept_dt) > T)]
    f = _base(a, rej.account_id.values)
    add("WQ302", f, rej.expected_allowed.values, 0.9, rej.filing_deadline.values, "Rejected by the clearinghouse (277CA)",
        "Correct the registration data and resubmit")
    # denials open
    d = den[(den.denial_dt <= T) & (den.resolution_dt > T)].merge(appeal_scores[["denial_id", "p_recover", "expected_recovery"]], on="denial_id", how="left")
    if len(d):
        f = _base(a, d.account_id.values)
        f["denial_id"] = d.denial_id.values
        stage = np.where(d.action_dt.values <= T, np.where(d.action.values == "Appeal", "Appeal submitted", "Corrected claim sent"), "Not started")
        carc_txt = np.where(d.carc.values == "50L", "CO-50", "CO-" + d.carc.astype(str).values)
        for wq in sorted(set(DENIAL_WQ.values())):
            m = d.category.map(DENIAL_WQ).values == wq
            if not m.any():
                continue
            add(wq, f[m], d.denied_amt.values[m], d.p_recover.fillna(0.5).values[m], d.appeal_deadline.values[m],
                carc_txt[m] + " " + d.category.values[m].astype(str) + " (" + stage[m] + ")",
                np.where(stage[m] == "Not started", d.category.map(NEXT_STEP).values[m], "Track the payer's response"))
    # no payer response; claims within 30 days of the payer's filing limit go to the timely filing queue instead
    pend = state.pending.values
    P = a[pend]
    age = ((T - _dt(P.submit_dt)) / DAY).astype(int)
    gov = np.isin(P.fin_class.values, ["Medicare", "Medicaid"])
    left = (P.filing_deadline - today).dt.days.values
    near = (left <= 30) & (left >= -5) & (age > 14)
    m = (age > np.where(gov, 45, 30)) & ~near
    Pm = P[m]
    f = _base(a, Pm.account_id.values)
    r = risk_by.reindex(Pm.account_id.values)
    add("WQ501", f, Pm.expected_allowed.values, 1 - r.denial_risk.fillna(0.1).values, Pm.filing_deadline.values,
        "No response for " + age[m].astype(str) + " days", "Check claim status (276/277) with the payer")
    # timely filing at risk: unbilled or rejected, deadline within 30 days
    tf_risk = a[(unb | (a.ch_rejected.values & (_dt(a.accept_dt) > T))) & ((a.filing_deadline - today).dt.days <= 30) & ((a.filing_deadline - today).dt.days >= -5)]
    f = _base(a, tf_risk.account_id.values)
    add("WQ502", f, tf_risk.expected_allowed.values, 0.9, tf_risk.filing_deadline.values,
        "Filing limit " + tf_risk.filing_deadline.dt.strftime("%d %b").values, "Bill the claim before the payer's filing limit")
    # submitted claims with no response near the filing limit: the payer may never have received them
    Pt = P[near]
    f = _base(a, Pt.account_id.values)
    add("WQ502", f, Pt.expected_allowed.values, 0.85, Pt.filing_deadline.values,
        "No response for " + age[near].astype(str) + " days; filing limit " + Pt.filing_deadline.dt.strftime("%d %b").values,
        "Confirm receipt (276/277); if not on file, resubmit with the 277CA acceptance as proof of timely filing")
    # underpayments
    if len(under_open):
        u = under_open.merge(a[["account_id", "expected_allowed", "allowed_paid", "remit_dt"]], on="account_id")
        f = _base(a, u.account_id.values)
        add("WQ601", f, u.variance.values, 0.74, u.remit_dt.values + np.timedelta64(180, "D"),
            "Paid $" + u.allowed_paid.round(0).astype(int).astype(str).values + " against $" + u.expected_allowed.round(0).astype(int).astype(str).values + " expected",
            "Dispute the variance with the payer's provider representative")
    # financial assistance screening and payment plans
    if len(prop_scores):
        ps = prop_scores[prop_scores.segment == "Screen for financial assistance"]
        f = _base(a, ps.account_id.values)
        add("WQ701", f, ps.balance.values, 0.6, today + pd.Timedelta(days=30), "Pay probability " + (ps.pay_probability * 100).round(0).astype(int).astype(str).values + "%",
            "Offer financial assistance (presumptive screen) before the next statement")
        pp = prop_scores[(prop_scores.segment == "High risk of bad debt") & (prop_scores.balance > 500)]
        f = _base(a, pp.account_id.values)
        add("WQ702", f, pp.balance.values, pp.pay_probability.values + 0.15, today + pd.Timedelta(days=21), "Pay probability " + (pp.pay_probability * 100).round(0).astype(int).astype(str).values + "%",
            "Call to set up a payment plan")
    # scheduled visits: eligibility and authorization
    if len(sched):
        s = sched[sched.auth_required & (sched.auth_status_today != "Approved")]
        f = pd.DataFrame({"account_id": s.case_id.values, "patient_name": s.patient_name.values, "mrn": "", "chart_linked": False,
                          "facility_code": s.facility_code.values, "patient_class": s.patient_class.values, "payer_id": s.payer_id.values,
                          "service_date": s.service_date.values, "service": np.where(s.patient_class.values == "Inpatient", "DRG " + s.drg.astype(str).values, s.proc_code.astype(str).values),
                          "service_desc": np.where(s.patient_class.values == "Inpatient", s.drg_name.values, s.proc_desc.values)})
        add("WQ102", f, s.expected_allowed.values, s.p_auth_missing.values, s.service_date.values,
            "Authorization " + s.auth_status_today.str.lower().values, np.where(s.auth_status_today.values == "Not started", "Submit the authorization request", "Follow up the pending request"))
        e = sched[sched.elig_status_today == "Not yet checked"]
        f = pd.DataFrame({"account_id": e.case_id.values, "patient_name": e.patient_name.values, "mrn": "", "chart_linked": False,
                          "facility_code": e.facility_code.values, "patient_class": e.patient_class.values, "payer_id": e.payer_id.values,
                          "service_date": e.service_date.values, "service": np.where(e.patient_class.values == "Inpatient", "DRG " + e.drg.astype(str).values, e.proc_code.astype(str).values),
                          "service_desc": np.where(e.patient_class.values == "Inpatient", e.drg_name.values, e.proc_desc.values)})
        add("WQ101", f, e.expected_allowed.values, 0.12, e.service_date.values, "Eligibility not yet verified", "Run the eligibility check (270/271)")
    # registration errors on recent, unbilled accounts
    reg = U[U.registration_error.values != ""]
    f = _base(a, reg.account_id.values)
    add("WQ101", f, reg.expected_allowed.values, 0.65, reg.filing_deadline.values, reg.registration_error.values, "Correct the coverage before the claim drops")

    W = pd.concat(items, ignore_index=True)
    W["days_left"] = (W.deadline - today).dt.days
    urgency = np.where(W.days_left < 7, 1.6, np.where(W.days_left < 21, 1.25, 1.0))
    W["expected_value"] = np.round(W.amount * W.probability, 2)
    W["priority"] = np.round(W.expected_value * urgency, 2)
    W["age_days"] = (today - pd.to_datetime(W.service_date)).dt.days
    W["queue"] = W.wq_id.map(lambda q: WQ[q]["name"])
    W["team"] = W.wq_id.map(lambda q: WQ[q]["team"])
    W["payer"] = W.payer_id.map({p["id"]: p["short"] for p in R.PAYERS})
    W = W.sort_values("priority", ascending=False).reset_index(drop=True)
    W.insert(0, "item_id", 6_000_000 + np.arange(len(W)))
    return W


def queue_flow(a, den, claims) -> pd.DataFrame:
    """Weekly items entering and leaving the main queues over the last 26 weeks."""
    start = AS_OF - pd.Timedelta(weeks=26)
    rows = []

    def weekly(dates, wq, kind):
        d = pd.to_datetime(pd.Series(dates)).dropna()
        d = d[(d >= start) & (d <= AS_OF)]
        g = d.dt.to_period("W-SAT").dt.end_time.dt.normalize().value_counts().sort_index()
        for w, n in g.items():
            rows.append({"wq_id": wq, "week": w, "kind": kind, "n": int(n)})
    ip = a[a.patient_class == "Inpatient"]
    weekly(ip.disch_dt, "WQ201", "in")
    weekly(ip.final_bill_dt[ip.final_bill_dt <= AS_OF], "WQ201", "out")
    e = a[a.claim_edit]
    weekly(e.submit_dt - pd.to_timedelta(e.edit_days, unit="D"), "WQ301", "in")
    weekly(e.submit_dt, "WQ301", "out")
    for cat, wq in DENIAL_WQ.items():
        d = den[den.category == cat]
        weekly(d.denial_dt, wq, "in")
        weekly(d.resolution_dt[d.resolution_dt <= AS_OF], wq, "out")
    q = a[a.cdi_query]
    opened = q.disch_dt.dt.normalize() + pd.Timedelta(days=1)
    weekly(opened, "WQ202", "in")
    weekly((opened + pd.to_timedelta(q.cdi_query_days, unit="D"))[lambda x: x <= AS_OF], "WQ202", "out")
    r = a[a.ch_rejected & a.final_bill_dt.notna()]
    weekly(r.final_bill_dt, "WQ302", "in")
    weekly(r.accept_dt[r.accept_dt <= AS_OF], "WQ302", "out")
    s = a[a.submit_dt.notna() & (a.payer_id != R.SELF)]
    wait = pd.to_timedelta(np.where(np.isin(s.fin_class.values, ["Medicare", "Medicaid"]), 45, 30), unit="D")
    late = s[(s.adjud_dt.isna()) | (s.adjud_dt > s.submit_dt + wait)]
    wait_l = wait[np.asarray((s.adjud_dt.isna()) | (s.adjud_dt > s.submit_dt + wait))]
    weekly(late.submit_dt + wait_l, "WQ501", "in")
    weekly(late.adjud_dt[late.adjud_dt <= AS_OF], "WQ501", "out")
    tf = s.payer_id.map({p["id"]: p["tf"] for p in R.PAYERS})
    flag = s.disch_dt.dt.normalize() + pd.to_timedelta(np.minimum(tf, 3650) - 30, unit="D")
    risk = s[(s.adjud_dt.isna() | (s.adjud_dt > flag)) & (flag > s.submit_dt + pd.Timedelta(days=14))]
    weekly(flag[risk.index], "WQ502", "in")
    weekly(risk.adjud_dt[risk.adjud_dt <= AS_OF], "WQ502", "out")
    u = a[a.under_amt > 0]
    weekly(u.remit_dt, "WQ601", "in")
    weekly(u.under_resolved_dt[u.under_resolved_dt <= AS_OF], "WQ601", "out")
    q = pd.DataFrame(rows).groupby(["wq_id", "week", "kind"]).n.sum().reset_index()
    return q
