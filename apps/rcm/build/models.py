"""Predictive models and detectors for the Intelligence pillar. Every model is trained only on what was known before the
day it scores, validated on a later period, and stored with its metrics so the app can show a model card.

- Denial risk before submission (gradient boosting) with the likely denial category and "what fixing it would do"
- Payment timing and a 13-week cash forecast with P10-P90 bands, backtested from 13 weeks earlier
- Payer behaviour drift: weekly denial and days-to-pay shifts by payer, category and service, with detection lead time
- Underpayment patterns against the contract model
- Propensity to pay and presumptive financial assistance for patient balances
- Appeal success and expected recovery for open denials
- Coding backlog (DNFB) forecast with a staffing what-if
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from . import reference as R
from .ledger import _dt, state_at
from .simulate import AS_OF, DAY

SEED = R.SEED
PAYER_SHORT = {p["id"]: p["short"] for p in R.PAYERS}
FAC_LONG = {v["code"]: k.title().replace("And", "and") for k, v in R.FACILITIES.items()}
CAT_COLS = ["payer_id", "plan_type", "patient_class", "facility_code", "service_line", "auth_status", "registration_error",
            "edit_type", "bill_system", "drg_family", "proc_code", "fin_class"]
NUM_COLS = ["log_charges", "drg_weight", "los", "age", "sched_lead_days", "coding_days", "charge_lag_days", "edit_days",
            "elig_verified", "auth_required", "claim_edit", "edit_overridden", "ch_rejected", "cdi_query", "late_charge",
            "estimate_given", "weekend", "payer_rate_28d", "payer_cat_rate_28d"]
FEATURE_LABELS = {
    "payer_id": "Payer", "plan_type": "Plan type", "patient_class": "Patient class", "facility_code": "Hospital",
    "service_line": "Service line", "auth_status": "Authorization status", "registration_error": "Registration error",
    "edit_type": "Claim edit type", "bill_system": "Hospital or professional claim", "drg_family": "DRG family",
    "proc_code": "Procedure", "fin_class": "Financial class", "log_charges": "Charges", "drg_weight": "DRG weight",
    "los": "Length of stay", "age": "Patient age", "sched_lead_days": "Days scheduled ahead", "coding_days": "Coding days",
    "charge_lag_days": "Charge lag", "edit_days": "Days in claim edits", "elig_verified": "Eligibility verified",
    "auth_required": "Authorization required", "claim_edit": "Claim edit raised", "edit_overridden": "Edit overridden",
    "ch_rejected": "Clearinghouse rejection", "cdi_query": "CDI query", "late_charge": "Late charge", "estimate_given": "Estimate given",
    "weekend": "Weekend service", "payer_rate_28d": "Payer's 28-day denial rate", "payer_cat_rate_28d": "Payer and class 28-day denial rate",
}


def _rolling_payer_rates(a: pd.DataFrame) -> pd.DataFrame:
    """Denial rate per payer and per payer x patient class over the 28 days before each day (by adjudication date)."""
    b = a[a.adjud_dt.notna() & (a.adjud_dt <= AS_OF)]
    out = {}
    for keys, name in [(["payer_id"], "payer_rate_28d"), (["payer_id", "patient_class"], "payer_cat_rate_28d")]:
        g = b.groupby([*keys, b.adjud_dt.dt.normalize().rename("date")]).agg(n=("denied", "size"), d=("denied", "sum")).reset_index()
        frames = []
        for k, sub in g.groupby(keys):
            s = sub.set_index("date")[["n", "d"]].asfreq("D", fill_value=0)
            r = s.rolling(28, min_periods=1).sum().shift(1)
            rate = (r.d + 1) / (r.n + 12)
            f = rate.rename(name).reset_index()
            k = k if isinstance(k, tuple) else (k,)
            for col, v in zip(keys, k):
                f[col] = v
            frames.append(f)
        out[name] = pd.concat(frames, ignore_index=True)
    return out


def _features(a: pd.DataFrame, rates: dict, at_col="submit_dt") -> pd.DataFrame:
    X = pd.DataFrame(index=a.index)
    for c in CAT_COLS:
        X[c] = a[c].astype(str).fillna("")
    X["log_charges"] = np.log1p(a.gross_charges.values)
    X["drg_weight"] = a.drg_weight.fillna(0).values
    for c in ["los", "age", "sched_lead_days", "coding_days", "charge_lag_days", "edit_days"]:
        X[c] = a[c].fillna(0).values
    for c in ["elig_verified", "auth_required", "claim_edit", "edit_overridden", "ch_rejected", "cdi_query", "late_charge", "estimate_given"]:
        X[c] = a[c].astype(float).values
    X["weekend"] = (a.admit_dt.dt.dayofweek >= 5).astype(float).values
    d = pd.to_datetime(a[at_col]).dt.normalize().fillna(AS_OF.normalize())
    k1 = pd.DataFrame({"payer_id": a.payer_id.values, "date": d.values})
    r1 = rates["payer_rate_28d"]
    X["payer_rate_28d"] = k1.merge(r1, on=["payer_id", "date"], how="left").payer_rate_28d.fillna(0.1).values
    k2 = pd.DataFrame({"payer_id": a.payer_id.values, "patient_class": a.patient_class.values, "date": d.values})
    r2 = rates["payer_cat_rate_28d"]
    X["payer_cat_rate_28d"] = k2.merge(r2, on=["payer_id", "patient_class", "date"], how="left").payer_cat_rate_28d.fillna(0.1).values
    for c in CAT_COLS:
        X[c] = X[c].astype("category")
    return X


def denial_model(a: pd.DataFrame, den: pd.DataFrame, state: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED + 1)
    rates = _rolling_payer_rates(a)
    insured = (a.payer_id != R.SELF) & a.final_bill_dt.notna()
    known = insured & a.adjud_dt.notna() & (a.adjud_dt <= AS_OF)
    train_m = known & (a.submit_dt >= "2024-07-01") & (a.submit_dt < "2026-03-16")
    valid_m = known & (a.submit_dt >= "2026-03-16") & (a.submit_dt <= "2026-06-20")
    tr_idx = a.index[train_m]
    if len(tr_idx) > 700_000:
        tr_idx = rng.choice(tr_idx, 700_000, replace=False)
    Xtr = _features(a.loc[tr_idx], rates)
    ytr = a.loc[tr_idx, "denied"].astype(int).values
    Xva = _features(a.loc[valid_m], rates)
    yva = a.loc[valid_m, "denied"].astype(int).values
    cats = [Xtr.columns.get_loc(c) for c in CAT_COLS]
    # align categories between train and validation
    for c in CAT_COLS:
        allc = pd.api.types.union_categoricals([Xtr[c], Xva[c]]).categories
        Xtr[c] = Xtr[c].cat.set_categories(allc)
        Xva[c] = Xva[c].cat.set_categories(allc)
    clf = HistGradientBoostingClassifier(max_iter=350, learning_rate=0.08, max_leaf_nodes=48, min_samples_leaf=80,
                                         l2_regularization=1.0, categorical_features=cats, random_state=SEED)
    clf.fit(Xtr, ytr)
    pva = clf.predict_proba(Xva)[:, 1]
    auc = roc_auc_score(yva, pva)
    ap = average_precision_score(yva, pva)
    brier = brier_score_loss(yva, pva)
    order = np.argsort(-pva)
    top10 = order[: max(1, len(order) // 10)]
    capture = yva[top10].sum() / max(1, yva.sum())
    precision10 = yva[top10].mean()
    deciles = pd.qcut(pva, 10, labels=False, duplicates="drop")
    calib = pd.DataFrame({"decile": deciles, "pred": pva, "obs": yva}).groupby("decile").agg(pred=("pred", "mean"), obs=("obs", "mean"), n=("obs", "size")).reset_index()
    lift = pd.DataFrame({"pct": np.arange(1, 11) * 10,
                         "captured": [yva[order[: int(len(order) * k / 10)]].sum() / max(1, yva.sum()) for k in range(1, 11)]})
    sub = rng.choice(len(Xva), min(40_000, len(Xva)), replace=False)
    imp = permutation_importance(clf, Xva.iloc[sub], yva[sub], scoring="roc_auc", n_repeats=3, random_state=SEED)
    importance = (pd.DataFrame({"feature": Xva.columns, "importance": imp.importances_mean})
                  .assign(label=lambda d: d.feature.map(FEATURE_LABELS))
                  .sort_values("importance", ascending=False).head(14))
    weekly_valid = pd.DataFrame({"week": a.loc[valid_m, "submit_dt"].dt.to_period("W-SAT").dt.end_time.dt.normalize().values,
                                 "pred": pva, "obs": yva}).groupby("week").agg(pred=("pred", "mean"), obs=("obs", "mean"), n=("obs", "size")).reset_index()

    # likely category (trained on denied claims)
    dtr = a.loc[tr_idx][a.loc[tr_idx, "denied"].values]
    Xc = _features(dtr, rates)
    for c in CAT_COLS:
        Xc[c] = Xc[c].cat.set_categories(Xtr[c].cat.categories)
    cat_clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, max_leaf_nodes=32, categorical_features=cats, random_state=SEED)
    cat_clf.fit(Xc, dtr.denial_category.values)

    # score: unbilled (pre-submission) and in-flight claims
    unb = state.unbilled.values & (a.payer_id.values != R.SELF)
    pend = state.pending.values
    score_m = unb | pend
    S = a[score_m].copy()
    S["score_at"] = np.where(unb[score_m], AS_OF, S.submit_dt)
    Xs = _features(S.assign(submit_dt=S.score_at), rates)
    for c in CAT_COLS:
        Xs[c] = Xs[c].cat.set_categories(Xtr[c].cat.categories)
    ps = clf.predict_proba(Xs)[:, 1]
    cat_pred = cat_clf.predict(Xs)
    # what fixing each issue would do
    fixes = []
    fix_specs = [
        ("Attach the authorization", lambda X: X.assign(auth_status=pd.Categorical(np.where(X.auth_status.isin(["Missing", "Denied"]), "Approved", X.auth_status.astype(str)), categories=X.auth_status.cat.categories)), lambda S: S.auth_status.isin(["Missing", "Denied"]).values),
        ("Verify eligibility and correct registration", lambda X: X.assign(elig_verified=1.0, registration_error=pd.Categorical(np.full(len(X), ""), categories=X.registration_error.cat.categories)), lambda S: (~S.elig_verified.values) | (S.registration_error.values != "")),
        ("Rework the overridden claim edit", lambda X: X.assign(edit_overridden=0.0), lambda S: S.edit_overridden.values),
    ]
    best_gain = np.zeros(len(S))
    best_fix = np.full(len(S), "", dtype=object)
    for name, f, applies in fix_specs:
        m = applies(S)
        if not m.any():
            continue
        p2 = clf.predict_proba(f(Xs))[:, 1]
        gain = np.where(m, ps - p2, 0)
        better = gain > best_gain
        best_gain = np.where(better, gain, best_gain)
        best_fix = np.where(better, name, best_fix)
        fixes.append((name, int(m.sum())))
    S["denial_risk"] = np.round(ps, 4)
    S["likely_category"] = np.where(ps >= 0.15, cat_pred, "")
    S["fix"] = best_fix
    S["risk_after_fix"] = np.round(ps - best_gain, 4)
    S["stage"] = np.where(unb[score_m], "Not yet billed", "Submitted, awaiting payer")
    S["at_risk_amt"] = np.round(S.expected_allowed.values * ps, 2)
    scores = S[["account_id", "stage", "denial_risk", "likely_category", "fix", "risk_after_fix", "at_risk_amt"]].reset_index(drop=True)
    card = {
        "name": "Denial risk before submission", "algorithm": "Gradient-boosted trees (scikit-learn HistGradientBoostingClassifier)",
        "target": "Primary claim denied in full or in part on first adjudication",
        "train_window": "Claims submitted 2024-07-01 to 2026-03-15", "validation_window": "Claims submitted 2026-03-16 to 2026-06-20",
        "train_rows": int(len(tr_idx)), "validation_rows": int(len(yva)), "features": len(Xtr.columns),
        "auc": round(float(auc), 3), "average_precision": round(float(ap), 3), "brier": round(float(brier), 4),
        "base_rate": round(float(yva.mean()), 4), "top_decile_capture": round(float(capture), 3), "top_decile_precision": round(float(precision10), 3),
        "scored": int(len(scores)), "scored_unbilled": int(unb.sum()), "scored_in_flight": int(pend.sum()),
        "fix_counts": fixes,
    }
    return {"card": card, "calibration": calib, "lift": lift, "importance": importance, "scores": scores, "weekly_valid": weekly_valid,
            "model": clf, "rates": rates}


def payer_drift(a: pd.DataFrame, den: pd.DataFrame) -> dict:
    """Weekly denial-rate tests over three slicings (payer x class x category, service line x category, hospital x class
    x category) plus days to pay by payer. Each week is tested as if it were today, so an alert carries the date it would
    first have fired; alerts stay listed while the rate is still well above its level before the shift."""
    b = a[a.adjud_dt.notna() & (a.adjud_dt <= AS_OF) & (a.payer_id != R.SELF)].copy()
    b["week"] = b.adjud_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize()
    b["all"] = "All"
    weeks = pd.DatetimeIndex(sorted(b.week.unique()))
    last_full = weeks[weeks <= AS_OF - pd.Timedelta(days=3)][-1]
    weeks = weeks[weeks <= last_full]
    slicings = [("payer", ["payer_id", "patient_class"]), ("service line", ["service_line", "all"]), ("hospital", ["facility_code", "patient_class"])]
    alerts, series = [], []
    for kind, keys in slicings:
        vol = b.groupby([*keys, "week"]).size().rename("n")
        dd = b[b.denied].groupby([*keys, "denial_category", "week"]).agg(d=("denied", "size"), amt=("denied_amt", "sum"))
        tot = dd.groupby(level=[0, 1, 2]).d.sum()
        for k3 in tot[tot >= 80].index:
            k2 = k3[:2]
            try:
                n = vol.loc[k2].reindex(weeks, fill_value=0).astype(float)
            except KeyError:
                continue
            sub = dd.loc[k3]
            d = sub.d.reindex(weeks, fill_value=0).astype(float)
            amt = sub.amt.reindex(weeks, fill_value=0).astype(float)
            first_fire, base_at_fire = None, None
            for i in range(30, len(weeks)):
                if first_fire is not None:
                    break
                base_n, base_d = n.iloc[i - 30:i - 4].sum(), d.iloc[i - 30:i - 4].sum()
                rec_n, rec_d = n.iloc[i - 4:i + 1].sum(), d.iloc[i - 4:i + 1].sum()
                if base_n < 300 or rec_n < 60:
                    continue
                p0 = (base_d + 0.5) / (base_n + 1)
                p1 = rec_d / rec_n
                z = (p1 - p0) / np.sqrt(p0 * (1 - p0) / rec_n)
                if z > 5.0 and p1 > 1.7 * p0 and rec_d >= 20 and (p1 - p0) > 0.01:
                    first_fire, base_at_fire = weeks[i], p0
            if first_fire is None or first_fire < pd.Timestamp("2025-09-01"):
                continue
            recent = d.iloc[-6:].sum() / max(1, n.iloc[-6:].sum())
            if recent < 2.0 * base_at_fire:
                continue
            onset = first_fire - pd.Timedelta(days=21)
            since = float(amt.loc[onset:].sum())
            excess = float(max(0.0, (d.loc[onset:].sum() - base_at_fire * n.loc[onset:].sum())) * (amt.loc[onset:].sum() / max(d.loc[onset:].sum(), 1)))
            # a monthly denial report shows a shift in the first full month after it starts, published mid-month after that month
            first_full = onset.normalize() if onset.day == 1 else (onset.normalize() + pd.offsets.MonthBegin(1))
            monthly_seen = first_full + pd.offsets.MonthBegin(1) + pd.Timedelta(days=14)
            if excess < 30_000:
                continue
            label = {"payer": lambda k: f"{PAYER_SHORT[int(k[0])]}, {k[1].lower()}", "service line": lambda k: f"{k[0]}, all payers",
                     "hospital": lambda k: f"{FAC_LONG[k[0]]}, {k[1].lower()}"}[kind](k2)
            al = {"slice": kind, "key1": str(k2[0]), "key2": str(k2[1]), "label": label, "category": k3[2],
                  "first_detected": first_fire.date().isoformat(), "monthly_report_date": monthly_seen.date().isoformat(),
                  "lead_days": int((monthly_seen - first_fire).days), "baseline_rate": round(float(base_at_fire), 4),
                  "recent_rate": round(float(recent), 4), "ratio": round(float(recent / max(base_at_fire, 1e-4)), 2),
                  "denied_since": round(since, 2), "excess_denied": round(excess, 2)}
            if kind == "payer":
                al["payer_id"], al["patient_class"] = int(k2[0]), k2[1]
            alerts.append(al)
            series.append({"slice": kind, "label": label, "category": k3[2], "key1": str(k2[0]), "key2": str(k2[1]),
                           "weeks": [w.date().isoformat() for w in weeks[-52:]], "rate": [round(float(x), 4) for x in (d / n.replace(0, np.nan)).fillna(0).iloc[-52:]],
                           "n": [int(x) for x in n.iloc[-52:]], "first_detected": first_fire.date().isoformat(), "baseline": round(float(base_at_fire), 4)})
    # a hospital or service-line alert whose denials mostly come from a payer alert's claims repeats that alert; drop it
    pay_keys = {(x["payer_id"], x["patient_class"], x["category"]) for x in alerts if x["slice"] == "payer"}
    keep = []
    for al, se in zip(alerts, series):
        if al["slice"] != "payer" and pay_keys:
            col = {"service line": "service_line", "hospital": "facility_code"}[al["slice"]]
            onset = pd.Timestamp(al["first_detected"]) - pd.Timedelta(days=21)
            m = (b[col].astype(str) == al["key1"]) & b.denied & (b.denial_category == al["category"]) & (b.adjud_dt >= onset)
            if al["slice"] == "hospital":
                m &= b.patient_class == al["key2"]
            sl = b[m]
            if len(sl) and np.mean([(int(p_), c_, al["category"]) in pay_keys for p_, c_ in zip(sl.payer_id.values, sl.patient_class.values)]) >= 0.5:
                continue
        keep.append((al, se))
    alerts, series = [k[0] for k in keep], [k[1] for k in keep]
    # days to pay by payer (clean claims), median by submission week; recent weeks are censored so they stop 5 weeks back
    pd_ = a[a.ins_pay_dt.notna() & (a.ins_pay_dt <= AS_OF) & (a.payer_id != R.SELF) & ~a.denied]
    pd_ = pd_.assign(dtp=((pd_.ins_pay_dt - pd_.submit_dt).dt.days), week=pd_.submit_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize())
    dtp = pd_.groupby(["payer_id", "week"]).dtp.median().reset_index()
    dtp = dtp[dtp.week <= last_full - pd.Timedelta(days=35)]
    slow = []
    for pid, g in dtp.groupby("payer_id"):
        g = g.sort_values("week").set_index("week").dtp
        if len(g) < 40:
            continue
        base = g.iloc[-30:-9].median()
        rec = g.iloc[-5:].median()
        if rec - base >= 6:
            roll = g.rolling(3).median()
            first = roll[(roll - base) >= 6].index.min()
            slow.append({"payer_id": int(pid), "payer": PAYER_SHORT[int(pid)], "baseline_days": float(base), "recent_days": float(rec),
                         "first_detected": (first + pd.Timedelta(days=35)).date().isoformat() if pd.notna(first) else None})
    al = pd.DataFrame(alerts)
    if len(al):
        al = al.sort_values("excess_denied", ascending=False).reset_index(drop=True)
    return {"alerts": al, "series": series, "days_to_pay": dtp, "slow_payers": slow}


def _sorted_groups(keys, vals, extra=None) -> dict:
    """key -> (durations sorted ascending, aligned extra values), plus None -> all rows; for conditional sampling."""
    out = {}
    for k in pd.unique(keys):
        m = keys == k
        o = np.argsort(vals[m], kind="stable")
        out[k] = (vals[m][o], None if extra is None else extra[m][o])
    o = np.argsort(vals, kind="stable")
    out[None] = (vals[o], None if extra is None else extra[o])
    return out


def _draw(groups: dict, keys, floor, rng, spill=(3, 35)):
    """For each row draw a historical case of its group whose duration exceeds floor (the time already waited), so a
    claim that has waited 60 days draws from claims that took longer than 60 days. Returns (duration, extra)."""
    dur, ext = np.empty(len(keys)), None
    for k in pd.unique(keys):
        m = keys == k
        arr, extra = groups.get(k) or groups[None]
        if len(arr) < 50:
            arr, extra = groups[None]
        fl, n = floor[m], len(arr)
        i0 = np.searchsorted(arr, fl, side="right")
        idx = np.minimum(i0 + (rng.random(m.sum()) * (n - i0)).astype(int), n - 1)
        v = arr[idx].astype(float)
        beyond = i0 >= n
        v[beyond] = fl[beyond] + rng.integers(*spill, beyond.sum())
        dur[m] = v
        if extra is not None:
            ext = np.empty(len(keys), dtype=extra.dtype) if ext is None else ext
            ext[m] = extra[idx]
    return dur, ext


def cash_forecast(a: pd.DataFrame, den: pd.DataFrame, flows: pd.DataFrame, t0: pd.Timestamp, weeks: int = 13, sims: int = 300,
                  sigma_level: float = 0.015) -> pd.DataFrame:
    """Weekly cash for the calendar weeks from t0's week, with P10, P50 and P90, using only what is known at t0:
    - claims at the payer: time to pay drawn from the payer's history given how long each claim has waited already;
    - unbilled accounts: time to bill given the time since discharge, then the payer's time to pay;
    - services not yet delivered: the last 8 weeks' insured discharges, scaled by last year's seasonality;
    - denial odds from each payer and patient class's last 60 days, each payer's recent yield on paid claims;
    - open denials: recovery share and timing by category, given how long each denial has been open;
    - payments already adjudicated and in transit, and cash already received in t0's week;
    - patient, secondary and underpayment cash at the recent weekly rate;
    - week-to-week variation bootstrapped from the past year's actual weekly cash, and a shared level uncertainty."""
    rng = np.random.default_rng(SEED + 7)
    t0n = np.datetime64(t0.to_datetime64(), "ns") + np.timedelta64(86399, "s")
    st = state_at(a, den, t0n)
    first_end = t0.normalize() + pd.Timedelta(days=(5 - t0.day_of_week) % 7)
    wk_index = pd.date_range(first_end, periods=weeks, freq="7D")
    wk_start = np.datetime64((first_end - pd.Timedelta(days=6)).to_datetime64(), "ns")

    def bins(cash_dt, amt):
        w = ((cash_dt - wk_start) // (7 * DAY)).astype(int)
        m = (w >= 0) & (w < weeks) & (cash_dt > t0n)
        return np.bincount(w[m], weights=amt[m], minlength=weeks)

    ins = a.payer_id.values != R.SELF
    sub, adj, dis = _dt(a.submit_dt), _dt(a.adjud_dt), _dt(a.disch_dt)
    payer, pclass = a.payer_id.values, a.patient_class.values
    hm = ins & ~np.isnat(sub) & ~np.isnat(adj) & (sub > t0n - 400 * DAY) & (sub <= t0n - 150 * DAY) & (adj <= t0n)
    LAG = _sorted_groups(payer[hm], ((adj[hm] - sub[hm]) // DAY).astype(int))
    bm = ins & ~np.isnat(sub) & (dis > t0n - 300 * DAY) & (dis <= t0n - 60 * DAY) & (sub <= t0n)
    BILL = _sorted_groups(pclass[bm], np.maximum(((sub[bm] - dis[bm]) // DAY).astype(int), 0))
    dd_, rd_ = _dt(den.denial_dt), _dt(den.resolution_dt)
    dh = (dd_ > t0n - 420 * DAY) & (dd_ <= t0n - 150 * DAY) & ~np.isnat(rd_) & (rd_ <= t0n)
    ratio_h = den.recovered_amt.values[dh] / np.maximum(den.denied_amt.values[dh], 1)
    dur_h = ((rd_[dh] - dd_[dh]) // DAY).astype(int)
    DEN_CAT = _sorted_groups(den.category.values[dh], dur_h, ratio_h)
    DEN_PAY = _sorted_groups(den.payer_id.values[dh], dur_h, ratio_h)

    rm = ins & ~np.isnat(adj) & (adj > t0n - 60 * DAY) & (adj <= t0n)
    rd = pd.DataFrame({"p": payer[rm], "c": pclass[rm], "d": a.denied.values[rm]})
    by_pc, by_p = rd.groupby(["p", "c"]).d.agg(["mean", "size"]), rd.groupby("p").d.mean()

    def p_den(idx):
        pc = by_pc.reindex(pd.MultiIndex.from_arrays([payer[idx], pclass[idx]]))
        v = np.where(pc["size"].values >= 200, pc["mean"].values, np.nan)
        return np.where(np.isnan(v), pd.Series(payer[idx]).map(by_p).fillna(0.1).values, v)

    exp_ins = np.maximum(a.expected_allowed.values - a.patient_resp.values, 0)
    ym = ins & ~np.isnat(adj) & (adj > t0n - 120 * DAY) & (adj <= t0n) & ~a.denied.values
    yd = pd.DataFrame({"p": payer[ym], "paid": a.ins_paid_primary.values[ym], "exp": exp_ins[ym]}).groupby("p").sum()
    yld = (yd.paid / yd.exp.where(yd.exp > 0)).clip(0.5, 1.05)
    exp_ins = exp_ins * pd.Series(payer).map(yld).fillna(0.95).values

    P = np.where(st.pending.values & ins)[0]
    U = np.where(st.unbilled.values & ins)[0]
    e_p = ((t0n - sub[P]) // DAY).astype(int)
    g_u = np.maximum(((t0n - dis[U]) // DAY).astype(int), 0)
    od = (dd_ <= t0n) & (np.isnat(rd_) | (rd_ > t0n))
    od_cat, od_amt, od_dt = den.category.values[od], den.denied_amt.values[od], dd_[od]
    od_e = ((t0n - od_dt) // DAY).astype(int)
    pay_dt_all = _dt(a.ins_pay_dt)
    transit = ~np.isnat(adj) & (adj <= t0n) & (pay_dt_all > t0n)
    known = bins(pay_dt_all[transit], a.ins_paid_primary.values[transit])
    known[0] += flows[(flows.kind == "cash") & (flows.date >= pd.Timestamp(wk_start)) & (flows.date <= t0)].amount.sum()
    rec = np.where(ins & (dis > t0n - 56 * DAY) & (dis <= t0n))[0]

    def last_year(lo, hi):
        return (ins & (dis > t0n - (365 - lo) * DAY) & (dis <= t0n - (365 - hi) * DAY)).sum()
    base = last_year(-56, 0) / 8
    season = np.array([last_year(7 * w, 7 * w + 7) for w in range(weeks)]) / base if base else np.ones(weeks)
    n_new = np.round(len(rec) / 8 * season).astype(int)
    hist = flows[(flows.kind == "cash") & (flows.date <= t0) & (flows.date > t0 - pd.Timedelta(days=84))]
    other = hist[hist.flow.isin(["Patient payment", "Point-of-service collection", "Secondary payment", "Underpayment recovery", "Refund"])]
    other_w = np.full(weeks, other.amount.sum() / 12)
    other_w[0] *= (first_end - t0.normalize()).days / 7

    def denial_cash(pay_dt, amt, keys):
        dur, ratio = _draw(DEN_PAY, keys, np.zeros(len(keys)), rng, spill=(20, 60))
        return bins(pay_dt - 2 * DAY + dur.astype(int) * DAY, amt * ratio)

    pd_P, pd_U, pd_rec = p_den(P), p_den(U), p_den(rec)
    out, open_part = np.zeros((sims, weeks)), np.zeros(weeks)
    for s in range(sims):
        tot = np.zeros(weeks)
        lag, _ = _draw(LAG, payer[P], e_p, rng)
        dn = rng.random(len(P)) < pd_P
        pay = sub[P] + (lag.astype(int) + 2) * DAY
        tot += bins(pay, exp_ins[P] * ~dn) + denial_cash(pay, exp_ins[P] * dn, payer[P])
        bw, _ = _draw(BILL, pclass[U], g_u, rng, spill=(2, 21))
        lag, _ = _draw(LAG, payer[U], np.zeros(len(U)), rng)
        dn = rng.random(len(U)) < pd_U
        pay = dis[U] + (bw.astype(int) + lag.astype(int) + 2) * DAY
        tot += bins(pay, exp_ins[U] * ~dn) + denial_cash(pay, exp_ins[U] * dn, payer[U])
        dur, ratio = _draw(DEN_CAT, od_cat, od_e, rng, spill=(7, 45))
        tot += bins(od_dt + dur.astype(int) * DAY, od_amt * ratio)
        open_part += tot / sims
        k = rng.integers(0, len(rec), n_new.sum())
        pick = rec[k]
        ddis = t0n + (np.repeat(np.arange(weeks) * 7, n_new) + rng.integers(1, 8, n_new.sum())) * DAY
        bw, _ = _draw(BILL, pclass[pick], np.full(len(pick), -1), rng)
        lag, _ = _draw(LAG, payer[pick], np.zeros(len(pick)), rng)
        dn = rng.random(len(pick)) < pd_rec[k]
        pay = ddis + (bw.astype(int) + lag.astype(int) + 2) * DAY
        tot += bins(pay, exp_ins[pick] * ~dn) + denial_cash(pay, exp_ins[pick] * dn, payer[pick])
        out[s] = tot
    aw = actual_weekly_cash(flows)
    aw = aw[(aw.index <= t0 - pd.Timedelta(days=7)) & (aw.index > t0 - pd.Timedelta(weeks=60))]
    ratio = (aw / aw.rolling(7, center=True).median()).dropna().values
    noise = rng.choice(ratio, (sims, weeks)) if len(ratio) > 10 else 1 + 0.05 * rng.standard_normal((sims, weeks))
    level = 1 + sigma_level * rng.standard_normal((sims, 1))
    total = (out + other_w) * noise * level + known
    return pd.DataFrame({"week_end": wk_index, "p10": np.percentile(total, 10, axis=0), "p50": np.percentile(total, 50, axis=0),
                         "p90": np.percentile(total, 90, axis=0), "known": known,
                         "pipeline_share": (open_part + known) / total.mean(axis=0)})


def actual_weekly_cash(flows: pd.DataFrame) -> pd.Series:
    c = flows[flows.kind == "cash"]
    return c.groupby(pd.Grouper(key="date", freq="W-SAT")).amount.sum()


def underpayments(a: pd.DataFrame, state: pd.DataFrame) -> dict:
    p = a[(a.under_amt > 0)]
    p = p.assign(month=p.disch_dt.dt.to_period("M").dt.to_timestamp())
    pat = (a[a.remit_dt.notna() & (a.remit_dt <= AS_OF) & ~a.denied & (a.payer_id != R.SELF)]
           .assign(month=lambda d: d.disch_dt.dt.to_period("M").dt.to_timestamp(), under=lambda d: d.under_amt > 0)
           .groupby(["payer_id", "patient_class", "month"]).agg(claims=("under", "size"), underpaid=("under", "sum"), variance=("under_amt", "sum"),
                                                                expected=("expected_allowed", "sum")).reset_index())
    pat["rate"] = pat.underpaid / pat.claims
    # systematic patterns: payer x class whose recent underpayment rate jumped. The test compares the last seven months with
    # the months before them; the rate stored is the share since the pattern began, the months the finding and its chart cover.
    found = []
    for (pid, cls), g in pat.groupby(["payer_id", "patient_class"]):
        g = g.sort_values("month")
        if g.claims.sum() < 2000 or len(g) < 12:
            continue
        base = g.iloc[:-7]
        rec = g.iloc[-7:]
        br = base.underpaid.sum() / base.claims.sum()
        rr = rec.underpaid.sum() / rec.claims.sum()
        if rr > 0.2 and rr > 4 * br:
            start = g[g.rate > max(0.2, 4 * br)].month.min()
            since = g[g.month >= start]
            found.append({"payer_id": int(pid), "patient_class": cls, "baseline_rate": round(float(br), 4),
                          "recent_rate": round(float(since.underpaid.sum() / since.claims.sum()), 4),
                          "since": start.date().isoformat(), "variance": round(float(since.variance.sum()), 2),
                          "claims": int(since.underpaid.sum())})
    open_m = state.under_open.values
    o = a[open_m]
    open_items = pd.DataFrame({"account_id": o.account_id.values, "variance": o.under_amt.values,
                               "expected_recovery": np.round(o.under_amt.values * 0.74, 2)})
    return {"patterns": pd.DataFrame(found), "monthly": pat, "open": open_items}


def propensity(a: pd.DataFrame, state: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED + 3)
    b = a[(a.patient_balance_orig >= 10) & a.first_statement_dt.notna()]
    cols_c = ["fin_class", "plan_type", "patient_class", "facility_code"]
    cols_n = ["patient_balance_orig", "age", "portal_active", "adi_decile", "payment_plan"]

    def X_of(d):
        X = d[cols_c + cols_n].copy()
        for c in cols_c:
            X[c] = X[c].astype("category")
        X["portal_active"] = X.portal_active.astype(float)
        X["payment_plan"] = X.payment_plan.astype(float)
        return X
    hist = b[(b.first_statement_dt >= "2024-07-01") & (b.first_statement_dt < "2026-01-15")]
    y = ((hist.pt_paid_total / hist.patient_balance_orig) >= 0.5).astype(int).values
    if len(hist) > 500_000:
        pick = rng.choice(len(hist), 500_000, replace=False)
        hist, y = hist.iloc[pick], y[pick]
    Xh = X_of(hist)
    cats = [Xh.columns.get_loc(c) for c in cols_c]
    clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, max_leaf_nodes=32, categorical_features=cats, random_state=SEED)
    cut = int(len(Xh) * 0.8)
    order = np.argsort(hist.first_statement_dt.values)
    tr, va = order[:cut], order[cut:]
    clf.fit(Xh.iloc[tr], y[tr])
    pv = clf.predict_proba(Xh.iloc[va])[:, 1]
    auc = roc_auc_score(y[va], pv)
    live = state.patient_balance.values > 10
    o = a[live].copy()
    Xo = X_of(o)
    for c in cols_c:
        Xo[c] = Xo[c].cat.set_categories(Xh[c].cat.categories)
    po = clf.predict_proba(Xo)[:, 1]
    bal = state.patient_balance.values[live]
    charity_like = (o.adi_decile.values >= 7) & (np.isin(o.fin_class.values, ["Self-pay", "Medicaid", "Managed Medicaid"]) | (bal > 2500))
    seg = np.select([charity_like & (po < 0.45), po >= 0.7, po >= 0.4], ["Screen for financial assistance", "Likely to pay online", "Offer a payment plan"], "High risk of bad debt")
    scores = pd.DataFrame({"account_id": o.account_id.values, "balance": bal, "pay_probability": np.round(po, 4), "segment": seg})
    presumptive = a[a.presumptive_charity & a.bad_debt_dt.notna() & (a.bad_debt_dt <= AS_OF) & (a.bad_debt_dt >= "2025-07-01")]
    return {"card": {"name": "Propensity to pay", "algorithm": "Gradient-boosted trees", "target": "Patient pays at least half of the balance",
                     "auc": round(float(auc), 3), "train_rows": int(len(tr)), "validation_rows": int(len(va)), "scored": int(len(scores))},
            "scores": scores, "presumptive": presumptive[["account_id", "bad_debt_amt", "bad_debt_dt", "adi_decile", "fin_class"]]}


def appeal_model(a: pd.DataFrame, den: pd.DataFrame, state: pd.DataFrame) -> dict:
    d = den.merge(a[["account_id", "patient_class", "facility_code", "chart_linked", "service_line"]], on="account_id")
    resolved = d[(d.resolution_dt <= AS_OF) & (d.denial_dt >= "2024-07-01") & ~d.outcome.isin(["Duplicate; original claim paid", "Small balance write-off"])]
    y = (resolved.recovered_amt > 0).astype(int).values
    cols_c = ["payer_id", "category", "carc", "patient_class", "facility_code", "service_line"]

    def X_of(f):
        X = pd.DataFrame({c: f[c].astype(str) for c in cols_c})
        X["log_amt"] = np.log1p(f.denied_amt.values)
        X["chart_linked"] = f.chart_linked.astype(float).values
        for c in cols_c:
            X[c] = X[c].astype("category")
        return X
    X = X_of(resolved)
    cats = list(range(len(cols_c)))
    order = np.argsort(resolved.denial_dt.values)
    cut = int(len(order) * 0.8)
    clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, max_leaf_nodes=32, categorical_features=cats, random_state=SEED)
    clf.fit(X.iloc[order[:cut]], y[order[:cut]])
    pv = clf.predict_proba(X.iloc[order[cut:]])[:, 1]
    auc = roc_auc_score(y[order[cut:]], pv)
    open_d = d[(d.denial_dt <= AS_OF) & (d.resolution_dt > AS_OF)]
    Xo = X_of(open_d)
    for c in cols_c:
        Xo[c] = Xo[c].cat.set_categories(X[c].cat.categories)
    po = clf.predict_proba(Xo)[:, 1]
    sc = pd.DataFrame({"denial_id": open_d.denial_id.values, "account_id": open_d.account_id.values, "p_recover": np.round(po, 4),
                       "expected_recovery": np.round(po * open_d.denied_amt.values, 2),
                       "days_to_deadline": ((open_d.appeal_deadline - AS_OF).dt.days).values})
    return {"card": {"name": "Appeal and rework success", "algorithm": "Gradient-boosted trees", "target": "Denied dollars recovered",
                     "auc": round(float(auc), 3), "train_rows": int(cut), "validation_rows": int(len(order) - cut), "scored": int(len(sc))},
            "scores": sc}


def coding_backlog(a: pd.DataFrame, dnfb: pd.DataFrame) -> dict:
    """Fluid-queue forecast of the medical center's inpatient coding backlog with 0-4 added contract coders."""
    ip = a[(a.facility_code == "CMC") & (a.patient_class == "Inpatient")]
    daily_dis = ip[(ip.disch_dt > AS_OF - pd.Timedelta(days=56)) & (ip.disch_dt <= AS_OF)].shape[0] / 56
    coded = ip[(ip.final_bill_dt > AS_OF - pd.Timedelta(days=28)) & (ip.final_bill_dt <= AS_OF)].shape[0] / 28
    unb = dnfb[(dnfb.facility_code == "CMC")].sort_values("date")
    cur = float(unb.dnfb_amt.iloc[-1])
    avg_chg = float(ip[ip.disch_dt > AS_OF - pd.Timedelta(days=90)].gross_charges.mean())
    backlog = cur / max(avg_chg, 1)
    per_coder = 22.0       # inpatient charts per coder per day
    days = pd.date_range(AS_OF + pd.Timedelta(days=1), periods=42, freq="D")
    out = []
    for add in [0, 1, 2, 3, 4]:
        b = backlog
        cap = coded + add * per_coder * 5 / 7
        for i, dday in enumerate(days):
            arrivals = daily_dis * (1.0 if dday.dayofweek < 5 else 0.85)
            b = max(b + arrivals - cap * (1.0 if dday.dayofweek < 5 else 0.3) * (7 / 5.6), daily_dis * 3)
            out.append({"date": dday.date().isoformat(), "added_coders": add, "dnfb_amt": round(b * avg_chg, 0)})
    return {"daily_discharges": round(daily_dis, 1), "coded_per_day": round(coded, 1), "current_dnfb": round(cur, 0),
            "avg_charges": round(avg_chg, 0), "forecast": pd.DataFrame(out)}
