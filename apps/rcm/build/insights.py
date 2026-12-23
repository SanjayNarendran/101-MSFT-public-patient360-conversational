"""Automatic findings: computed from the marts and models at build time, each with its numbers, a pre-drawn chart, the
owner, the next step, the dollar impact and the roles it matters to. Wording rules: plain sentences with numbers, no
slogans; titles say what changed and by how much."""
from __future__ import annotations

import pandas as pd

from . import reference as R
from .simulate import AS_OF, STORY_CMC_CODING

PAYER_NAME = {p["id"]: p["name"] for p in R.PAYERS}
PAYER_SHORT = {p["id"]: p["short"] for p in R.PAYERS}
FAC_NAME = {v["code"]: k.title().replace("And", "and") for k, v in R.FACILITIES.items()}


def usd(x):
    x = float(x)
    if abs(x) >= 1e9:
        return f"${x / 1e9:.2f}B"
    if abs(x) >= 1e6:
        return f"${x / 1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"${x / 1e3:.0f}K"
    return f"${x:,.0f}"


def pct(x, d=1):
    return f"{float(x) * 100:.{d}f}%"


def d(x):
    return pd.Timestamp(x).strftime("%-d %B %Y")


def series_points(df, x, y, fmt=None):
    return [{"x": pd.Timestamp(r[x]).date().isoformat() if not isinstance(r[x], str) else r[x], "y": None if pd.isna(r[y]) else round(float(r[y]), 5)} for _, r in df.iterrows()]


# The Explore view behind each finding: the pivot an analyst would build to check it and drill to the rows
EXPLORE = {
    "uhcma-level-of-care": {"cube": "denials", "rows": ["payer", "reason"], "cols": "fiscal_year", "measure": "denied", "filters": {"category": ["Level of care"]}},
    "humana-imaging-auth": {"cube": "denials", "rows": ["patient_class", "reason"], "cols": "fiscal_year", "measure": "denied",
                            "filters": {"payer": ["Humana MA"], "category": ["Prior authorization"]}},
    "western-ed-eligibility": {"cube": "denials", "rows": ["hospital", "patient_class"], "cols": "fiscal_year", "measure": "denials",
                               "filters": {"category": ["Eligibility and registration"]}},
    "cmc-coding-backlog": {"cube": "ar", "rows": ["hospital", "patient_class"], "cols": "aging", "measure": "balance", "filters": {"status": ["Unbilled (DNFB)"]}},
    "cns-missing-charges": {"cube": "work", "rows": ["hospital", "payer"], "cols": "due", "measure": "amount",
                            "filters": {"queue": ["Charge review - Documented services without charges"]}},
    "cigna-underpayments": {"cube": "work", "rows": ["payer", "hospital"], "cols": "age", "measure": "amount", "filters": {"queue": ["Underpayments - Contract variance"]}},
    "anthem-slow-pay": {"cube": "ar", "rows": ["payer", "status"], "cols": "aging", "measure": "balance", "filters": {"fin_class": ["Commercial"]}},
    "cdi-gap": {"cube": "service", "rows": ["hospital", "service_line"], "cols": "fiscal_year", "measure": "cmi", "filters": {"patient_class": ["Inpatient"]}},
    "preventable-denials": {"cube": "denials", "rows": ["owner", "category"], "cols": "preventable", "measure": "denied", "filters": {"fiscal_year": ["FY2026"]}},
    "cash-forecast": {"cube": "ledger", "rows": ["fin_class", "payer"], "cols": "fiscal_year", "measure": "amount", "filters": {"kind": ["Cash"]}},
    "upcoming-auth": {"cube": "work", "rows": ["payer", "hospital"], "cols": "due", "measure": "amount",
                      "filters": {"queue": ["PA - Authorization needed for scheduled services"]}},
    "patient-propensity": {"cube": "patient", "rows": ["segment", "fin_class"], "cols": "balance_band", "measure": "patient_balance"},
    "ma-vs-tm": {"cube": "ar", "rows": ["fin_class", "payer"], "cols": "aging", "measure": "balance", "filters": {"fin_class": ["Medicare", "Medicare Advantage"]}},
    "ar-benchmark": {"cube": "ar", "rows": ["fin_class", "payer"], "cols": "aging", "measure": "balance"},
}


def _payers(*ids) -> dict:
    return {"payer": [str(i) for i in ids]}


# Where each finding lives: Insights topic, hospitals and payers (empty for the whole system),
# work page and filters, and the figure that shows it.
PLACE = {
    "uhcma-level-of-care": ("claims-denials", _payers(R.UHC_MA), ("my-work", {"payer": [str(R.UHC_MA)], "queue": ["WQ403"]}), "fig-early-warnings"),
    "humana-imaging-auth": ("patient-access", _payers(R.HUM_MA), ("my-work", {"payer": [str(R.HUM_MA)], "queue": ["WQ102"]}), "fig-early-warnings"),
    "western-ed-eligibility": ("patient-access", {"hospital": ["CWH"]}, ("my-work", {"hospital": ["CWH"], "queue": ["WQ101", "WQ401"]}),
                               "fig-ed-registration-off-hours"),
    "cmc-coding-backlog": ("mid-cycle", {"hospital": ["CMC"]}, ("queues-teams", {"hospital": ["CMC"], "queue": ["WQ201"]}), "fig-coding-backlog-forecast"),
    "cns-missing-charges": ("mid-cycle", {"hospital": ["CNS"]}, ("my-work", {"hospital": ["CNS"], "queue": ["WQ203"]}), "fig-missing-charges-weekly"),
    "cigna-underpayments": ("ar-cash", _payers(R.CIGNA), ("my-work", {"payer": [str(R.CIGNA)], "queue": ["WQ601"]}), "fig-underpayment-patterns"),
    "anthem-slow-pay": ("ar-cash", _payers(R.ANTHEM), ("my-work", {"payer": [str(R.ANTHEM)], "queue": ["WQ501"]}), "fig-days-to-pay"),
    "cardiology-ncci": ("claims-denials", {}, ("my-work", {"queue": ["WQ404"]}), "fig-early-warnings"),
    "cdi-gap": ("mid-cycle", {"hospital": ["CSC", "CCI"]}, ("my-work", {"hospital": ["CSC", "CCI"], "queue": ["WQ202"]}), "fig-cdi-review-cmi"),
    "preventable-denials": ("claims-denials", {}, ("queues-teams", {"topic": "claims-denials"}), "fig-denials-by-owner"),
    "denial-prevention": ("claims-denials", {}, ("my-work", {"risk": "high"}), "fig-denial-risk-fixes"),
    "cash-forecast": ("ar-cash", {}, None, "fig-cash-forecast"),
    "upcoming-auth": ("patient-access", {}, ("my-work", {"queue": ["WQ102"]}), "fig-auth-risk-by-payer"),
    "patient-propensity": ("patient-financial", {}, ("my-work", {"queue": ["WQ701"]}), "fig-propensity-segments"),
    "ma-vs-tm": ("payers", _payers(R.MCR, R.UHC_MA, R.HUM_MA, R.AET_MA), None, "fig-collection-curves"),
    "ar-benchmark": ("ar-cash", {}, None, "fig-peer-hospitals"),
}


def build(ctx) -> list[dict]:
    a, den, K = ctx["a"], ctx["den"], {k["id"]: k for k in ctx["kpis"]}
    drift, risk, cash, under, prop, mid, sched, backlog = (ctx["drift"], ctx["risk"], ctx["cash"], ctx["under"], ctx["prop"],
                                                            ctx["mid"], ctx["sched"], ctx["backlog"])
    F = []
    al = drift["alerts"]

    def alert(pid, cls=None, cat=None, kind="payer"):
        if not len(al):
            return None
        m = (al.slice == kind) & (al.key1 == str(pid))
        if cls:
            m &= al.key2 == cls
        if cat:
            m &= al.category == cat
        x = al[m]
        return x.iloc[0] if len(x) else None

    def series_for(pid, cls, cat, kind="payer"):
        for s in drift["series"]:
            if s["slice"] == kind and s["key1"] == str(pid) and s["key2"] == cls and s["category"] == cat:
                return s
        return None

    # 1 UHC MA level-of-care denials
    x = alert(R.UHC_MA, "Inpatient", "Level of care")
    if x is not None:
        s = series_for(R.UHC_MA, "Inpatient", "Level of care")
        short = a[(a.payer_id == R.UHC_MA) & (a.patient_class == "Inpatient") & (a.los <= 2) & (a.disch_dt >= "2026-03-02")]
        F.append(dict(
            id="uhcma-level-of-care", pillar="Intelligence", section="int-warnings", roles=["cfo", "vprc", "pfs", "contracting", "him"], severity=3,
            title=f"UnitedHealthcare Medicare Advantage now denies {pct(x.recent_rate)} of inpatient claims as observation-level care, up from {pct(x.baseline_rate)}",
            body=(f"The weekly test flagged the change on {d(x.first_detected)}, {x.lead_days} days before the monthly denial report would have shown it. "
                  f"The denials fall on stays of one or two midnights: {len(short):,} such stays since 2 March, with {usd(x.denied_since)} denied so far. "
                  "Upheld denials are rebilled at observation rates, about a third of the inpatient payment."),
            metrics=[{"label": "Denied since the change", "value": usd(x.denied_since)}, {"label": "Detected", "value": d(x.first_detected)},
                     {"label": "Earlier than the monthly report", "value": f"{x.lead_days} days"}],
            visual={"kind": "line", "title": "Level-of-care denials, UHC Medicare Advantage inpatient claims, share by week", "fmt": "pct",
                    "series": [{"name": "Denial rate", "points": [{"x": w, "y": r} for w, r in zip(s["weeks"], s["rate"])]}] if s else [],
                    "marker": {"x": x.first_detected, "label": "Alert"}},
            owner="Utilization review and managed care", action="Route one- and two-midnight UHC MA stays to pre-bill utilization review and open a payer escalation",
            impact=float(x.denied_since), ask="Which UHC Medicare Advantage inpatient stays were denied for level of care since March, and which open ones should go to peer-to-peer review first?"))

    # 2 Humana MA imaging authorizations
    x = alert(R.HUM_MA, "Outpatient imaging", "Prior authorization")
    if x is not None:
        s = series_for(R.HUM_MA, "Outpatient imaging", "Prior authorization")
        up = sched[(sched.payer_id == R.HUM_MA) & (sched.patient_class == "Outpatient imaging") & sched.auth_required & (sched.auth_status_today != "Approved")]
        F.append(dict(
            id="humana-imaging-auth", pillar="Intelligence", section="int-warnings", roles=["access", "vprc", "pfs"], severity=3,
            title=f"Humana Medicare Advantage authorization denials on CT, MRI and PET rose from {pct(x.baseline_rate)} to {pct(x.recent_rate)} of imaging claims",
            body=(f"Humana added advanced imaging to its prior-authorization list in February, and registration has not caught up: {usd(x.denied_since)} denied since the change. "
                  f"{len(up)} Humana imaging visits in the next 21 days still have no approved authorization, {usd(up.expected_allowed.sum())} of expected payment."),
            metrics=[{"label": "Denied since February", "value": usd(x.denied_since)}, {"label": "Upcoming visits without authorization", "value": f"{len(up)}"},
                     {"label": "Detected", "value": d(x.first_detected)}],
            visual={"kind": "line", "title": "Authorization denials, Humana MA outpatient imaging, share by week", "fmt": "pct",
                    "series": [{"name": "Denial rate", "points": [{"x": w, "y": r} for w, r in zip(s["weeks"], s["rate"])]}] if s else [],
                    "marker": {"x": x.first_detected, "label": "Alert"}},
            owner="Patient access (authorization team)", action="Add Humana MA advanced imaging to the authorization rules and work the 21-day list",
            impact=float(x.denied_since + up.at_risk_amt.sum()), ask="Show the Humana Medicare Advantage imaging visits in the next three weeks that still need an authorization."))

    # 3 Western ED weekend eligibility
    ed = ctx["access"]["ed_weekly"]
    cw = ed[(ed.site == "Contoso Western") & ed.off_hours]
    ot = ed[(ed.site == "Other six hospitals") & ed.off_hours]
    if len(cw):
        before = cw[cw.week < "2025-11-01"].verified.mean()
        after = cw[cw.week >= "2025-11-08"].verified.mean()
        elig_den = den.merge(a[["account_id", "facility_code", "patient_class", "admit_dt"]], on="account_id")
        e2 = elig_den[(elig_den.facility_code == "CWH") & (elig_den.patient_class == "Emergency") & (elig_den.category == "Eligibility and registration")
                      & ((elig_den.admit_dt.dt.dayofweek >= 5) | (elig_den.admit_dt.dt.hour >= 19) | (elig_den.admit_dt.dt.hour < 7)) & (elig_den.denial_dt >= "2025-11-03")]
        xw = alert("CWH", "Emergency", "Eligibility and registration", kind="hospital")
        lead = f" The weekly test flagged it on {d(xw.first_detected)}, {xw.lead_days} days before a monthly report would." if xw is not None else ""
        F.append(dict(
            id="western-ed-eligibility", pillar="Insights", section="ins-access", roles=["access", "vprc", "pfs"], severity=2,
            title=f"Night and weekend ED eligibility checks at Contoso Western fell from {pct(before, 0)} to {pct(after, 0)} of visits after 3 November 2025",
            body=(f"The other six hospitals hold at {pct(ot[ot.week >= '2025-11-08'].verified.mean(), 0)}. Since the change, {len(e2):,} night and weekend ED claims from Western "
                  f"were denied for eligibility or registration ({usd(e2.denied_amt.sum())}); {usd(e2.writeoff_amt.sum())} of it was written off." + lead),
            metrics=[{"label": "Weekend checks, Western", "value": pct(after, 0)}, {"label": "Eligibility denials since November", "value": usd(e2.denied_amt.sum())}],
            visual={"kind": "line", "title": "Night and weekend ED visits with eligibility verified, by week", "fmt": "pct",
                    "series": [{"name": "Contoso Western", "points": series_points(cw[cw.week >= "2025-01-01"], "week", "verified")},
                               {"name": "Other six hospitals", "points": series_points(ot[ot.week >= "2025-01-01"], "week", "verified")}],
                    "marker": {"x": "2025-11-03", "label": "Staffing change"}},
            owner="Patient access, Contoso Western", action="Turn on automatic eligibility checks at ED arrival and cover night and weekend registration shifts",
            impact=float(e2.writeoff_amt.sum()), ask="Compare night and weekend ED eligibility verification at Contoso Western with the other hospitals since November."))

    # 4 CMC coding backlog
    dn = mid["dnfb"]
    cmc = dn[dn.facility_code == "CMC"].groupby("date").dnfb_amt.sum()
    if len(cmc):
        before = cmc[(cmc.index >= "2026-03-01") & (cmc.index < "2026-05-01")].mean()
        now = cmc.iloc[-1]
        fc = backlog["forecast"]
        f0 = fc[fc.added_coders == 0].iloc[-1].dnfb_amt
        f2 = fc[fc.added_coders == 2].iloc[-1].dnfb_amt
        F.append(dict(
            id="cmc-coding-backlog", pillar="Intelligence", section="int-backlog", roles=["him", "cfo", "vprc"], severity=3,
            title=f"Unbilled inpatient dollars at Contoso Medical Center rose from {usd(before)} to {usd(now)} after two coder vacancies in May",
            body=(f"Discharges arrive at {backlog['daily_discharges']:.0f} a day and coding closes about {backlog['coded_per_day']:.0f}. "
                  f"Without help, DNFB reaches {usd(f0)} by late August; two contract coders bring it to {usd(f2)}."),
            metrics=[{"label": "DNFB today, CMC", "value": usd(now)}, {"label": "In six weeks, no change", "value": usd(f0)}, {"label": "With two coders", "value": usd(f2)}],
            visual={"kind": "line", "title": "Contoso Medical Center DNFB and the six-week forecast", "fmt": "usd",
                    "series": [{"name": "DNFB", "points": [{"x": i.date().isoformat(), "y": round(float(v), 0)} for i, v in cmc[cmc.index >= "2026-02-01"].items()]},
                               {"name": "Forecast, no change", "dash": True, "points": [{"x": r.date, "y": r.dnfb_amt} for r in fc[fc.added_coders == 0].itertuples()]},
                               {"name": "Forecast, two coders", "dash": True, "points": [{"x": r.date, "y": r.dnfb_amt} for r in fc[fc.added_coders == 2].itertuples()]}],
                    "marker": {"x": STORY_CMC_CODING.date().isoformat(), "label": "Vacancies"}},
            owner="HIM coding", action="Approve two contract inpatient coders for eight weeks and code the highest-dollar accounts first",
            impact=float(now - before), ask="How fast is the inpatient coding backlog at Contoso Medical Center growing, and what do one, two or three contract coders change?"))

    # 5 North Shore missing CT/MRI charges
    miss = a[a.charge_missing & (a.facility_code == "CNS") & (a.patient_class == "Outpatient imaging") & (a.disch_dt >= "2026-04-13")]
    if len(miss) > 30:
        wk = a[(a.facility_code == "CNS") & (a.patient_class == "Outpatient imaging") & a.proc_code.isin(["70450", "71260", "74177", "70553", "72148", "73721", "78815"]) & (a.disch_dt >= "2026-01-01")]
        w = wk.assign(week=wk.disch_dt.dt.to_period("W-SAT").dt.end_time.dt.normalize()).groupby("week").charge_missing.mean().reset_index()
        cl = miss[miss.chart_linked]
        F.append(dict(
            id="cns-missing-charges", pillar="Intelligence", section="int-integrity", roles=["vprc", "cfo", "him"], severity=3,
            title=f"{len(miss):,} CT and MRI studies at North Shore since 13 April have signed reports and no technical charge",
            body=(f"That is {usd(miss.expected_allowed.sum())} of expected payment that no work queue shows, because an account with no charges never reaches DNFB. "
                  f"Matching PACS studies and signed radiology reports to posted charges finds them; {len(cl)} of them belong to Epic patients whose reports are in the record. "
                  "The timing points to the chargemaster change made that week."),
            metrics=[{"label": "Studies without charges", "value": f"{len(miss):,}"}, {"label": "Expected payment", "value": usd(miss.expected_allowed.sum())}],
            visual={"kind": "line", "title": "North Shore CT and MRI studies with no technical charge, share by week", "fmt": "pct",
                    "series": [{"name": "Missing charges", "points": series_points(w, "week", "charge_missing")}], "marker": {"x": "2026-04-13", "label": "CDM change"}},
            owner="Revenue integrity", action="Restore the CT and MRI charge mapping, post the missing charges and bill within the filing limits",
            impact=float(miss.expected_allowed.sum()), ask="List the North Shore imaging studies that have a signed report but no charge, with their filing deadlines."))

    # 6 Cigna underpayments
    pat = under["patterns"]
    if len(pat):
        c = pat[(pat.payer_id == R.CIGNA)]
        if len(c):
            c = c.iloc[0]
            mon = under["monthly"]
            mm = mon[(mon.payer_id == R.CIGNA) & (mon.patient_class == c.patient_class) & (mon.month >= "2025-01-01")]
            F.append(dict(
                id="cigna-underpayments", pillar="Intelligence", section="int-underpay", roles=["contracting", "cfo", "vprc"], severity=2,
                title=f"Cigna has underpaid {pct(c.recent_rate, 0)} of outpatient imaging claims since January, against {pct(c.baseline_rate, 0)} before",
                body=(f"The allowed amounts sit about 8.5% under the 2026 contract rates, which matches the 2025 fee schedule. "
                      f"{c.claims:,} claims are short by {usd(c.variance)} in total; few have been disputed because each variance is small."),
                metrics=[{"label": "Variance since January", "value": usd(c.variance)}, {"label": "Claims", "value": f"{c.claims:,}"}],
                visual={"kind": "bars_time", "title": "Cigna outpatient imaging claims paid under contract, share by month", "fmt": "pct",
                        "points": series_points(mm, "month", "rate"), "marker": {"x": "2026-01-01", "label": "2026 rates due"}},
                owner="Managed care", action="Send Cigna a fee-schedule load dispute with the claim list and track the recoupment",
                impact=float(c.variance), ask="Show the Cigna outpatient imaging underpayments by month and the claims with the largest variance."))

    # 7 Anthem slower payment
    slow = [s for s in drift["slow_payers"] if s["payer_id"] == R.ANTHEM]
    dtp = drift["days_to_pay"]
    if slow:
        s0 = slow[0]
        an = dtp[(dtp.payer_id == R.ANTHEM) & (dtp.week >= "2025-07-01")]
        fcw = cash["forecast"]
        F.append(dict(
            id="anthem-slow-pay", pillar="Intelligence", section="int-cash", roles=["cfo", "vprc", "contracting", "pfs"], severity=2,
            title=f"Anthem now takes {s0['recent_days']:.0f} days to pay a clean claim, up from {s0['baseline_days']:.0f}",
            body=(f"The slowdown began with claims submitted in May. The cash forecast carries it: Anthem's open claims arrive about two weeks later than last quarter, "
                  f"and weekly cash dips to {usd(fcw.p50.min())} in the forecast's lowest week."),
            metrics=[{"label": "Median days to pay", "value": f"{s0['recent_days']:.0f}"}, {"label": "Before May", "value": f"{s0['baseline_days']:.0f}"}],
            visual={"kind": "line", "title": "Anthem median days from submission to payment, by submission week", "fmt": "days",
                    "series": [{"name": "Anthem", "points": series_points(an, "week", "dtp")}], "marker": {"x": "2026-05-01", "label": "Slowdown"}},
            owner="Managed care and AR follow-up", action="Raise the payment delay with Anthem's provider representative and check status on claims over 30 days",
            impact=0.0, ask="How has Anthem's time to pay changed since May, and how much Anthem cash is in the 13-week forecast?"))

    # 8 Cardiology NCCI coding denials
    xc = alert("Cardiology", "All", "Coding and bundling", kind="service line")
    cd = den.merge(a[["account_id", "service_line", "edit_overridden", "edit_type"]], on="account_id")
    cd = cd.merge(a[["account_id", "patient_class"]], on="account_id")
    card = cd[(cd.service_line == "Cardiology") & (cd.category == "Coding and bundling") & (cd.patient_class != "Inpatient")]
    if len(card):
        cw = card.assign(month=card.denial_dt.dt.to_period("M").dt.start_time)
        m = cw[cw.month >= "2025-07-01"].groupby("month").agg(n=("denial_id", "size"), amt=("denied_amt", "sum")).reset_index()
        before = m[m.month < "2026-04-01"].amt.mean()
        after = m[(m.month >= "2026-04-01") & (m.month < "2026-07-01")].amt.mean()
        ov = card[(card.denial_dt >= "2026-04-01")].edit_overridden.mean()
        F.append(dict(
            id="cardiology-ncci", pillar="Insights", section="ins-denials", roles=["him", "vprc", "pfs"], severity=2,
            title=f"Outpatient and professional cardiology coding denials rose from {usd(before)} to {usd(after)} a month after the April NCCI update",
            body=(f"{pct(ov, 0)} of these denied claims had a claim edit that was overridden before submission. The procedure pairs are coronary stents, "
                  "catheterization and echocardiograms billed on the same day."
                  + (f" The service-line test flagged it on {d(xc.first_detected)}." if xc is not None else "")),
            metrics=[{"label": "Monthly denials before April", "value": usd(before)}, {"label": "Since April", "value": usd(after)},
                     {"label": "Edit overridden", "value": pct(ov, 0)}],
            visual={"kind": "bars_time", "title": "Cardiology coding and bundling denials (outpatient and professional), dollars by month", "fmt": "usd", "points": series_points(m, "month", "amt"),
                    "marker": {"x": "2026-04-01", "label": "NCCI update"}},
            owner="HIM coding (cardiology)", action="Stop overrides of NCCI procedure-to-procedure edits in cardiology and review modifier use with the coders",
            impact=float((after - before) * 3), ask="Which cardiology procedure pairs drive the coding denials since April, and how many had overridden edits?"))

    # 9 CDI capture gap
    cdi = mid["cdi"]
    if len(cdi):
        low = cdi[cdi.facility_code.isin(["CSC", "CCI"])]
        rest = cdi[~cdi.facility_code.isin(["CSC", "CCI"])]
        miss_ip = a[(a.patient_class == "Inpatient") & a.cdi_missed & (a.disch_dt >= "2025-10-01")]
        lowm = miss_ip[miss_ip.facility_code.isin(["CSC", "CCI"])]
        val = (lowm.expected_allowed * 0.28).sum()
        F.append(dict(
            id="cdi-gap", pillar="Insights", section="ins-midcycle", roles=["him", "cfo"], severity=2,
            title=f"South Coast and Cape and Islands review {pct((low.reviewed * low.discharges).sum() / low.discharges.sum(), 0)} of inpatient records for documentation; the other hospitals review {pct((rest.reviewed * rest.discharges).sum() / rest.discharges.sum(), 0)}",
            body=(f"{len(lowm):,} stays at the two hospitals this fiscal year had clinical indicators for a missing CC or MCC that nobody queried, worth about {usd(val)}. "
                  "Their case mix index trails the system by the same margin."),
            metrics=[{"label": "Unqueried opportunities", "value": f"{len(lowm):,}"}, {"label": "Estimated value", "value": usd(val)}],
            visual={"kind": "bars", "title": "Inpatient records reviewed by CDI, FYTD", "fmt": "pct",
                    "rows": [{"label": FAC_NAME[r.facility_code], "value": round(float(r.reviewed), 4), "highlight": r.facility_code in ("CSC", "CCI")} for r in cdi.sort_values("reviewed").itertuples()]},
            owner="CDI", action="Extend remote CDI review to South Coast and Cape and Islands and work the pre-bill opportunities first",
            impact=float(val), ask="Which documentation opportunities were missed at South Coast and Cape and Islands, and which indicators come up most?"))

    # 10 Preventable denials
    fy = den[(den.denial_dt >= "2025-10-01") & (den.denial_dt <= AS_OF)]
    if len(fy):
        prev = fy[fy.preventable]
        F.append(dict(
            id="preventable-denials", pillar="Insights", section="ins-denials", roles=["vprc", "cfo", "access", "pfs"], severity=2,
            title=f"{pct(len(prev) / len(fy), 0)} of this year's {len(fy):,} denials were preventable at registration, authorization, coding or billing",
            body=(f"Preventable denials account for {usd(prev.denied_amt.sum())} denied and {usd(prev.writeoff_amt.sum())} written off this fiscal year. "
                  f"Reworking one costs $57 on average in staff time (Premier), so this year's preventable denials took about {usd(len(prev) * 57.23)} to fix."),
            metrics=[{"label": "Preventable denials", "value": f"{len(prev):,}"}, {"label": "Written off", "value": usd(prev.writeoff_amt.sum())}],
            visual={"kind": "bars", "title": "Denied dollars by owner, FYTD", "fmt": "usd",
                    "rows": [{"label": o, "value": round(float(v), 0)} for o, v in fy.groupby("owner").denied_amt.sum().sort_values(ascending=False).items()]},
            owner="Revenue cycle leadership", action="Set denial-prevention targets by owning team and review them weekly",
            impact=float(prev.writeoff_amt.sum()), ask="Break down this year's preventable denials by owning team, payer and reason."))

    # 11 Denial prevention model
    card = risk["card"]
    sc = risk["scores"]
    top = sc[sc.denial_risk >= 0.35]
    fixable = top[top.fix != ""]
    F.append(dict(
        id="denial-prevention", pillar="Intelligence", section="int-prevent", roles=["vprc", "pfs", "access", "him"], severity=2,
        title=f"{len(top):,} claims in flight have a denial risk of 35% or more, {usd(top.at_risk_amt.sum())} of expected payment",
        body=(f"The model ranks claims before and after submission (validation AUC {card['auc']:.2f}; its top tenth of claims holds {pct(card['top_decile_capture'], 0)} of denials). "
              f"{len(fixable):,} of the high-risk claims have a fix the model can test, such as attaching a missing authorization or correcting coverage."),
        metrics=[{"label": "High-risk claims", "value": f"{len(top):,}"}, {"label": "At risk", "value": usd(top.at_risk_amt.sum())}, {"label": "Validation AUC", "value": f"{card['auc']:.2f}"}],
        visual={"kind": "bars", "title": "High-risk claims by recommended fix", "fmt": "usd",
                "rows": [{"label": f or "Review the claim", "value": round(float(v), 0)} for f, v in top.groupby("fix").at_risk_amt.sum().sort_values(ascending=False).items()]},
        owner="Billing and patient access", action="Work the high-risk claims before they drop, starting with the ones the model can fix",
        impact=float(top.at_risk_amt.sum()), ask="Which unbilled claims have the highest denial risk today, and what fix does the model suggest for each?"))

    # 12 Cash forecast
    fcw = cash["forecast"]
    F.append(dict(
        id="cash-forecast", pillar="Intelligence", section="int-cash", roles=["cfo", "vprc"], severity=1,
        title=f"The next 13 weeks should bring {usd(fcw.p50.sum())} in cash, between {usd(fcw.p10.sum())} and {usd(fcw.p90.sum())}",
        body=(f"{pct(fcw.pipeline_share.mean(), 0)} of it comes from claims already open today. The same forecast run from 15 April was within "
              f"{pct(cash['backtest_mape'], 1)} of actual weekly cash on average."),
        metrics=[{"label": "13-week cash, P50", "value": usd(fcw.p50.sum())}, {"label": "Backtest error (MAPE)", "value": pct(cash['backtest_mape'], 1)}],
        visual={"kind": "band", "title": "Weekly cash: last 26 weeks and the 13-week forecast", "fmt": "usd",
                "actual": [{"x": w.date().isoformat(), "y": round(float(v), 0)} for w, v in cash["actual"].items()],
                "band": [{"x": r.week_end.date().isoformat(), "p10": round(r.p10, 0), "p50": round(r.p50, 0), "p90": round(r.p90, 0)} for r in fcw.itertuples()]},
        owner="Finance", action="Use the P10 line for the treasury plan", impact=0.0,
        ask="Walk me through the 13-week cash forecast by payer and the weeks with the widest range."))

    # 13 Upcoming authorizations
    if len(sched):
        need = sched[sched.auth_required & (sched.auth_status_today != "Approved")]
        F.append(dict(
            id="upcoming-auth", pillar="Operations", section="ops-auth", roles=["access", "vprc"], severity=2,
            title=f"{len(need):,} visits in the next 21 days still need an approved authorization, {usd(need.expected_allowed.sum())} of expected payment",
            body=(f"{(need.auth_status_today == 'Not started').sum():,} requests have not been submitted. The model expects {usd(need.at_risk_amt.sum())} to be denied "
                  "if nothing changes, most of it in the first week."),
            metrics=[{"label": "Visits", "value": f"{len(need):,}"}, {"label": "Not submitted", "value": f"{(need.auth_status_today == 'Not started').sum():,}"},
                     {"label": "Expected denials", "value": usd(need.at_risk_amt.sum())}],
            visual={"kind": "bars", "title": "Expected denials without action, by payer", "fmt": "usd",
                    "rows": [{"label": PAYER_SHORT[p], "value": round(float(v), 0)} for p, v in need.groupby("payer_id").at_risk_amt.sum().sort_values(ascending=False).head(8).items()]},
            owner="Authorization team", action="Work the authorization list by service date", impact=float(need.at_risk_amt.sum()),
            ask="Which scheduled visits next week have no approved authorization, by payer and service?"))

    # 14 Patient balances and presumptive charity
    pr = prop["scores"]
    pres = prop["presumptive"]
    if len(pr):
        seg = pr.groupby("segment").agg(n=("account_id", "size"), bal=("balance", "sum"))
        F.append(dict(
            id="patient-propensity", pillar="Intelligence", section="int-propensity", roles=["pfs", "cfo"], severity=1,
            title=f"{usd(pres.bad_debt_amt.sum())} sent to collections in the last 12 months belonged to patients who likely qualified for financial assistance",
            body=(f"The propensity model scores {len(pr):,} open patient balances ({usd(pr.balance.sum())}). "
                  f"{int(seg.n.get('Screen for financial assistance', 0)):,} should be screened for financial assistance before the next statement, "
                  "which keeps them out of collections and counts as charity care rather than bad debt."),
            metrics=[{"label": "Presumptive charity in bad debt", "value": usd(pres.bad_debt_amt.sum())}, {"label": "Balances to screen", "value": f"{int(seg.n.get('Screen for financial assistance', 0)):,}"}],
            visual={"kind": "bars", "title": "Open patient balances by recommended path", "fmt": "usd",
                    "rows": [{"label": s, "value": round(float(r.bal), 0)} for s, r in seg.sort_values("bal", ascending=False).iterrows()]},
            owner="Patient financial services", action="Run presumptive financial-assistance screening before accounts reach day 90",
            impact=float(pres.bad_debt_amt.sum()), ask="How many open patient balances look eligible for financial assistance, and how much went to collections last year that should not have?"))

    # 15 MA vs traditional Medicare
    curves = ctx["curves"]
    if len(curves):
        ma = curves[(curves.fin_class == "Medicare Advantage") & (curves.days == 30)].share
        tm = curves[(curves.fin_class == "Medicare") & (curves.days == 30)].share
        sc_p = ctx["payers"].set_index("payer_id")
        if len(ma) and len(tm):
            F.append(dict(
                id="ma-vs-tm", pillar="Insights", section="ins-revenue", roles=["cfo", "contracting"], severity=1,
                title=f"Medicare Advantage claims collect {pct(ma.iloc[0], 0)} of expected payment in 30 days; traditional Medicare collects {pct(tm.iloc[0], 0)}",
                body=(f"Denial rates differ by the same order: {pct(sc_p.loc[R.UHC_MA].denial_rate)} for UHC MA and {pct(sc_p.loc[R.HUM_MA].denial_rate)} for Humana MA, "
                      f"against {pct(sc_p.loc[R.MCR].denial_rate)} for traditional Medicare. Kodiak's national data show the same gap (40.7% against 70.9% after one month for inpatient claims)."),
                metrics=[{"label": "MA, 30 days", "value": pct(ma.iloc[0], 0)}, {"label": "Traditional Medicare, 30 days", "value": pct(tm.iloc[0], 0)}],
                visual={"kind": "curves", "title": "Share of expected payment collected, by days after discharge (2025 services)", "fmt": "pct",
                        "series": [{"name": fc, "points": [{"x": int(r.days), "y": r.share} for r in g.sort_values("days").itertuples()]}
                                   for fc, g in curves.groupby("fin_class") if fc in ("Medicare", "Medicare Advantage", "Commercial", "Medicaid", "Managed Medicaid")]},
                owner="Managed care", action="Bring the collection curves and denial rates to the next Medicare Advantage contract review", impact=0.0,
                ask="Compare Medicare Advantage and traditional Medicare on denials, days to pay and collection over time."))

    # 16 Benchmarks
    k = K["ar_days"]
    peers = ctx["bench"].get("ma_peers")
    if peers is not None and len(peers):
        med = float(peers.net_days_in_ar.median())
        F.append(dict(
            id="ar-benchmark", pillar="Insights", section="ins-benchmarks", roles=["cfo", "vprc"], severity=1,
            title=f"Net days in AR are {k['value']:.1f}; the median Massachusetts acute hospital reports {med:.1f} and HFMA's 2026 MAP Award winners {43.6}",
            body=(f"Massachusetts figures are from the CMS Hospital Provider Cost Report for 2024 ({len(peers)} acute hospitals). "
                  f"Billed AR over 90 days is {pct(K['ar_90']['value'])}, against Kodiak's 2025 median of 33.7%."),
            metrics=[{"label": "Net days in AR", "value": f"{k['value']:.1f}"}, {"label": "Massachusetts median", "value": f"{med:.1f}"}],
            visual={"kind": "strip", "title": "Net days in AR, Massachusetts acute hospitals (CMS cost report, 2024)", "fmt": "days",
                    "values": [round(float(v), 1) for v in peers.net_days_in_ar], "mark": round(float(k["value"]), 1), "mark_label": "Contoso Health"},
            owner="Finance", action="Track net days in AR against the peer median each month", impact=0.0,
            ask="How do our AR days, bad debt and charity compare with Massachusetts hospitals in the CMS cost report?"))
    for i, f in enumerate(F):
        f["rank"] = i + 1
        f["detected"] = f.get("detected") or AS_OF.date().isoformat()
    for f in F:
        if f["id"] in EXPLORE:
            f["explore"] = EXPLORE[f["id"]]
        topic, scope, work, figure = PLACE.get(f["id"], (None, {}, None, None))
        f["topic"], f["scope"] = topic, scope
        f["work"] = {"page": work[0], "filters": work[1]} if work else None
        f["figure"] = figure
    return F
