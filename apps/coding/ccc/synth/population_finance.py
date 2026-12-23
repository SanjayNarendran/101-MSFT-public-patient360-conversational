"""Grouping, pricing, claims, remits and the finding rows that close the population.

- Every inpatient-type account (non-delivery stays, deliveries, newborns) is grouped with CMS's grouper in Python
  (ccc.drg.group_py) by discharge date: the codes as billed, then the codes after each of its findings in turn, in
  batches of distinct claims.
- Prices come from ccc.drg.pricing through population_pricing.Pricer: as billed in reproduce mode (the versions the
  system used on the discharge date: claims discharged 1 to 8 October 2026 price on CMS-1849-FR because the correction
  CMS-1849-CN was deployed on 9 October) and every repricing in reprice mode (CMS-1849-CN).
- Each account is repriced once with all its findings applied (reprice scenario with_findings). The change from the
  billed codes priced the same way is split over the findings as a waterfall in a fixed order (removals and sequence
  fixes, replacements, POA, additions, then status), so findings' dollars add up to the account's change and no
  finding's separate effect is summed.
- Claims (837I per hospital account, 837P per encounter and provider), remits with CARC and RARC codes and denial
  categories at the published denial rates, payer DRGs for clinical and DRG validation denials, the CDI queries,
  maternity episodes, and finding rows.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
import re
from collections import Counter

import numpy as np
import pandas as pd

from ccc.drg import pygrouper
from ccc.synth import population as P
from ccc.synth import population_findings as F
from ccc.synth import population_library as L
from ccc.synth import population_exposure
from ccc.synth import population_rates as RT
from ccc.synth import population_volumes as V
from ccc.synth.population_inpatient import FY2027, cm_version, cond_of, fy, pcs_version

ORDER = {"coded_unsupported": 0, "sequencing": 1, "invalid_for_date": 2, "invalid_for_setting": 2, "too_vague": 3,
         "record_mismatch": 3, "poa": 4, "documented_not_coded": 5, "missing_documentation": 6, "query_open": 7,
         "status": 9}
CCH_FROM = dt.date(2026, 2, 26)
BCBSNC_FROM = dt.date(2025, 11, 26)
CIGNA_FROM = dt.date(2025, 10, 1)
# A claim no loaded method prices (a critical access hospital is paid on cost; a DRG without an NC Medicaid weight) is
# paid this share of its charges, an illustrative stand-in for a cost-to-charge ratio (Simulated).
UNPRICED_CHARGE_SHARE = 0.32
CARC = {"45": "Charges exceed the fee schedule or contracted amount",
        "50": "Not deemed a medical necessity by the payer",
        "150": "The information submitted doesn't support this level of service",
        "16": "The claim lacks information needed for adjudication",
        "197": "Precertification or authorization absent",
        "236": "Not compatible with another procedure on the same day under NCCI"}
RARC = {"N10": "Adjusted on the findings of a review", "MA130": "Contains incomplete or invalid information",
        "M80": "Not covered when performed in the same session as another service"}
INDICATOR_SOURCE = {"kidney_injury": "Laboratory results", "encephalopathy": "Nursing flowsheet and CAM-ICU",
                    "malnutrition": "Dietitian assessment", "respiratory_failure": "Vital signs and oxygen orders",
                    "blood_loss_anemia": "Laboratory results and transfusion record",
                    "hyponatremia": "Laboratory results", "heart_failure": "Laboratory, echocardiogram and MAR",
                    "sepsis": "Vital signs, laboratory results and cultures", "cardiomyopathy": "Echocardiogram"}
QUERY_TEXT = {
    "kidney_injury": ("Based on the creatinine trend, which of these best describes the kidney function?",
                      ["Acute kidney injury", "Acute tubular necrosis", "Chronic kidney disease without an acute change"]),
    "encephalopathy": ("Based on the change in mental status, which of these best describes the condition?",
                       ["Metabolic encephalopathy", "Delirium due to a known physiological condition",
                        "Altered mental status without a further diagnosis"]),
    "malnutrition": ("Based on the dietitian's assessment, which of these best describes the nutritional status?",
                     ["Severe protein-calorie malnutrition", "Moderate protein-calorie malnutrition",
                      "Mild protein-calorie malnutrition", "No malnutrition"]),
    "respiratory_failure": ("Based on the oxygen requirement and respiratory rate, which of these best describes "
                            "the condition?", ["Acute respiratory failure with hypoxia", "Hypoxemia",
                                               "Shortness of breath without respiratory failure"]),
    "blood_loss_anemia": ("Based on the hemoglobin change, which of these best describes the condition?",
                          ["Acute blood loss anemia", "Expected blood loss without anemia", "Dilutional anemia"]),
    "hyponatremia": ("Based on the sodium values and treatment, which of these best describes the condition?",
                     ["Hyponatremia", "Hyponatremia due to SIADH", "Laboratory value without clinical significance"]),
    "heart_failure": ("Based on the BNP, echocardiogram and diuretic dosing, which of these best describes the heart "
                      "failure?", ["Acute on chronic systolic heart failure", "Acute on chronic diastolic heart failure",
                                   "Chronic heart failure without an acute change"]),
    "sepsis": ("Based on the vital signs, lactate and cultures, which of these best describes the condition?",
               ["Sepsis due to the documented infection", "Infection without sepsis", "SIRS of noninfectious origin"]),
    "cardiomyopathy": ("Based on the echocardiogram, which of these best describes the condition?",
                       ["Dilated cardiomyopathy", "Ischemic cardiomyopathy", "Reduced ejection fraction without "
                                                                              "cardiomyopathy"]),
}


def _apply(dx: list[list], op) -> list[list]:
    if not op:
        return dx
    out = [list(x) for x in dx]
    kind = op[0]
    if kind == "add":
        if op[1] not in {c for c, _ in out}:
            out.append([op[1], op[2]])
    elif kind == "remove":
        out = [x for x in out if x[0] != op[1]] or out
    elif kind == "replace":
        for x in out:
            if x[0] == op[1]:
                x[0] = op[2]
    elif kind == "poa":
        for x in out[1:]:
            if x[0] == op[1]:
                x[1] = op[2]
    elif kind == "swap":
        hit = [x for x in out[1:] if x[0] == op[1]]
        if hit:
            out.remove(hit[0])
            out.insert(0, hit[0])
    elif kind == "unseq":
        if out and out[0][0] == op[1] and len(out) > 1:
            out = out[1:]
    return out


QUERY_TYPES = ("missing_documentation", "query_open")


def _allocate(findings: list[dict], prices: list, field: str) -> None:
    """Split one account's single repricing, prices[-1] - prices[0], across the findings whose steps made it.

    The findings run in sequence, so their steps can offset (a CC added, then the MCC it rode on removed). Only the net
    difference is counted, once: it goes to the findings that moved the price in the net direction, in proportion to
    their steps; a finding that moved against it, or didn't move it, gets $0. Amounts are in cents, with the leftover
    cent on the largest share, so the findings add up to the net exactly. With a price missing, every finding gets
    None."""
    if not findings:
        return
    if any(p is None for p in prices):
        for f in findings:
            f[field] = None
        return
    cents = [int(round(p * 100)) for p in prices]
    net = cents[-1] - cents[0]
    steps = [b - a for a, b in zip(cents, cents[1:])]
    sign = 1 if net > 0 else -1
    weights = [max(0, d * sign) for d in steps] if net else [0] * len(steps)
    total = sum(weights)
    shares = [abs(net) * w // total if total else 0 for w in weights]
    if total:
        shares[max(range(len(shares)), key=lambda k: weights[k])] += abs(net) - sum(shares)
    for f, c in zip(findings, shares):
        f[field] = round(sign * c / 100.0, 2)


class Grouper:
    """group_py over distinct claims, cached."""

    def __init__(self):
        self.cache: dict = {}
        self.calls = 0

    def key(self, a: dict, dx: list[list], px: list[str]):
        return (a["gv"], tuple((c, p or "") for c, p in dx), tuple(px), a["sex"], a["dstat"])

    def run(self, keys: set) -> None:
        todo = [k for k in keys if k not in self.cache]
        for k in todo:
            gv, dx, px, sex, dstat = k
            if not dx:
                raise ValueError(f"a claim to group has no diagnosis codes: {k}")
            claim = {"age": 50, "sex": sex, "discharge_status": dstat, "discharge_date": None, "los": 3,
                     "pdx": {"code": dx[0][0], "poa": dx[0][1]}, "sdx": [{"code": c, "poa": p} for c, p in dx[1:]],
                     "px": list(px)}
            r = pygrouper.group_one(claim, gv)
            self.cache[k] = (r["drg"], r["mdc"], r["drg_title"])
            self.calls += 1

    def __getitem__(self, k):
        return self.cache[k]


def finish(ctx: P.Ctx, inpatient: dict, op) -> None:
    accounts = inpatient["accounts"]
    ip = inpatient["inpatient"]
    rng = ctx.rng("finance")
    # --- identities -----------------------------------------------------------------------------------------------
    people = [{"age": a["age"], "sex": a["sex"], "payer_id": a["payer_id"], "hospital_id": a["hospital_id"],
               "ref": a["admit"].date()} for a in accounts]
    pats = P.make_patients(ctx, rng, people)
    csns = ctx.ids("csn", len(accounts))
    accts = ctx.ids("acct", len(accounts))
    for a, pid, c, h in zip(accounts, pats, csns, accts):
        a.update(pat_id=pid, csn=c, acct=h)
    for e in op.episode_rows:
        if e.get("mom"):
            e["pat_id"] = e.pop("mom")["pat_id"]

    # --- grouping -------------------------------------------------------------------------------------------------
    # The waterfall applies the code findings in ORDER. A query isn't a code: a missing_documentation or query_open
    # finding never enters it; its value is the conditional if_answered scenario, the price with the codes the query
    # asks about added on top of every code finding.
    grp = Grouper()
    for a in accounts:
        for f in a["findings"]:
            if f["type"] in QUERY_TYPES:
                f["dollars"], f["scenario"] = None, "if_answered"
    priced = [a for a in accounts if not a["open"]]
    keys = set()
    for a in priced:
        a["px_list"] = list(dict.fromkeys(a["px"]))
        steps = [a["billed_dx"]]
        ops = sorted([f for f in a["findings"] if f.get("op") and f["op"][0] != "status"
                      and f["type"] not in QUERY_TYPES], key=lambda f: ORDER.get(f["type"], 8))
        for f in ops:
            steps.append(_apply(steps[-1], f["op"]))
        a["steps"], a["step_findings"] = steps, ops
        qs = [f for f in a["findings"] if f.get("op") and f["type"] in QUERY_TYPES]
        answered = [steps[-1]]
        for f in qs:
            answered.append(_apply(answered[-1], f["op"]))
        a["answered_steps"], a["query_findings"] = answered[1:], qs
        for s in steps + answered[1:]:
            keys.add(grp.key(a, s, a["px_list"]))
    grp.run(keys)
    ctx.realized["groupings"] = grp.calls

    # --- pricing --------------------------------------------------------------------------------------------------
    pr = ctx.pricer
    rows_b = []      # billed, reproduce
    rows_r = []      # every step, reprice
    for i, a in enumerate(priced):
        g0 = grp[grp.key(a, a["steps"][0], a["px_list"])]
        rows_b.append((i, a["hospital_id"], a["payer_id"], a["d"], g0[0]))
        for j, s in enumerate(a["steps"] + a["answered_steps"]):
            g = grp[grp.key(a, s, a["px_list"])]
            rows_r.append((i, j, a["hospital_id"], a["payer_id"], a["d"], g[0]))
    fb = pd.DataFrame(rows_b, columns=["i", "hospital_id", "payer_id", "discharge_date", "drg"])
    pb = pr.price_accounts(fb, "reproduce")
    fr = pd.DataFrame(rows_r, columns=["i", "j", "hospital_id", "payer_id", "discharge_date", "drg"])
    prr = pr.price_accounts(fr, "reprice")
    fr = pd.concat([fr, prr], axis=1)
    for (i, w, price, ver) in zip(fb["i"], pb["weight"], pb["price"], pb["versions"]):
        a = priced[i]
        a["billed_price"], a["billed_weight"], a["billed_versions"] = price, w, ver
    step_prices: dict[int, list] = {}
    for i, j, drg, w, price, ver in zip(fr["i"], fr["j"], fr["drg"], fr["weight"], fr["price"], fr["versions"]):
        step_prices.setdefault(i, []).append((j, drg, w, price, ver))
    now_ts = V.NOW
    drg_rows, rep_rows = [], []
    for i, a in enumerate(priced):
        allp = sorted(step_prices[i])
        n_steps = len(a["steps"])
        sp, sq = allp[:n_steps], allp[n_steps - 1:]          # the waterfall, and the queries on top of its end
        g_b = grp[grp.key(a, a["steps"][0], a["px_list"])]
        g_f = grp[grp.key(a, a["steps"][-1], a["px_list"])]
        a["billed_drg"], a["billed_mdc"], a["billed_title"] = g_b
        a["rec_drg"], a["rec_mdc"] = g_f[0], g_f[1]
        p0 = sp[0][3]
        a["billed_reprice"] = p0
        final = sp[-1][3]
        _allocate(a["step_findings"], [x[3] for x in sp], "dollars")
        for f in a["query_findings"]:
            f["dollars"] = None
            f["scenario"] = "if_answered"
        _allocate(a["query_findings"], [x[3] for x in sq], "if_answered")
        if a["query_findings"] and sq[-1][3] is not None and final is not None:
            a["if_answered"] = (sq[-1][1], sq[-1][2], sq[-1][3], sq[-1][4])
        a["final_price"], a["final_weight"] = final, sp[-1][2]
        status_f = [f for f in a["findings"] if f["type"] == "status"]
        with_price = final
        if status_f and final is not None:
            with_price = round(final * RT.PART_B_RECOVERY, 2)
            status_f[0]["dollars"] = round(with_price - final, 2)
        elif status_f:
            status_f[0]["dollars"] = None
        a["with_price"] = with_price
        # The billed DRG and price as the system computed them at discharge, on the versions in force that day (the
        # reproduce mode of ccc.drg.pricing); a stay discharged 1 to 8 October 2026 was priced before CMS-1849-CN.
        computed = min(a["discharge"], now_ts)
        drg_rows.append({"hsp_account_id": a["acct"], "kind": "billed", "grouper_version": f"msdrg-{a['gv']}",
                         "drg": g_b[0], "mdc": g_b[1], "weight": a["billed_weight"], "price": a["billed_price"],
                         "payer_id": a["payer_id"], "computed_ts": computed})
        drg_rows.append({"hsp_account_id": a["acct"], "kind": "recomputed", "grouper_version": f"msdrg-{a['gv']}",
                         "drg": g_f[0], "mdc": g_f[1], "weight": sp[-1][2], "price": final, "payer_id": a["payer_id"],
                         "computed_ts": now_ts})
        extra = {"csn": a["csn"], "record": "facility_claim", "payer_id": a["payer_id"],
                 "method": (json.loads(a["billed_versions"]) if a["billed_versions"] else {}).get("method")}
        rep_rows.append({"hsp_account_id": a["acct"], "scenario": "as_billed", "drg": g_b[0], "weight": a["billed_weight"],
                         "price": a["billed_price"], "versions": _versions(a["billed_versions"], a["gv"], "reproduce",
                                                                            a["d"]),
                         "computed_ts": computed, **extra,
                         "detail": json.dumps({"discharge_status": a["dstat"], "grouper": "ccc.drg.group_py",
                                               "tag": "Simulated"})})
        bv = json.loads(a["billed_versions"]) if a["billed_versions"] else {}
        rv = json.loads(sp[0][4]) if sp[0][4] else {}
        if bv.get("msdrg_weights") and rv.get("msdrg_weights") and bv["msdrg_weights"] != rv["msdrg_weights"]:
            rep_rows.append({"hsp_account_id": a["acct"], "scenario": f"version:{rv['msdrg_weights']}", "drg": g_b[0],
                             "weight": sp[0][2], "price": p0, "versions": _versions(sp[0][4], a["gv"], "reprice", a["d"]),
                             "computed_ts": now_ts, **extra})
            a["correction"] = (a["billed_price"], p0)
        if a.get("if_answered"):
            drg_q, w_q, price_q, ver_q = a["if_answered"]
            vq = json.loads(_versions(ver_q, a["gv"], "reprice", a["d"]))
            vq["scenario"] = "if every open query is answered as its indicators suggest (conditional, never summed)"
            rep_rows.append({"hsp_account_id": a["acct"], "scenario": "if_answered", "drg": drg_q, "weight": w_q,
                             "price": price_q, "versions": json.dumps(vq), "computed_ts": now_ts, **extra})
        if len(sp) > 1 or status_f:
            vers = json.loads(_versions(sp[-1][4], a["gv"], "reprice", a["d"]))
            if status_f:
                vers["status"] = "outpatient: Part B rebill estimate, 27% of the DRG payment (CERT 2026, derived)"
            rep_rows.append({"hsp_account_id": a["acct"], "scenario": "with_findings", "drg": g_f[0],
                             "weight": sp[-1][2], "price": with_price, "versions": json.dumps(vers),
                             "computed_ts": now_ts, **extra})
    ctx.add("account_drg", drg_rows)
    ctx.add("reprice", rep_rows)

    _accounts_rows(ctx, accounts)
    charges = _inpatient_charges(ctx, accounts, rng)
    _outpatient_rows(ctx, op)
    all_charges = pd.concat([charges] + op.charges, ignore_index=True)
    _opps(ctx, op)
    _price_findings(ctx, accounts, op, rng)
    _claims(ctx, accounts, op, all_charges, rng, grp)
    _payer_claim_numbers(ctx)
    _queries(ctx, accounts, rng)
    _episodes(ctx, op)
    _finding_rows(ctx, accounts, op)
    population_exposure.compute(ctx, accounts, all_charges, grp, _hcc_factors(ctx))


def _versions(ver: str | None, gv: str, mode: str, d: dt.date) -> str:
    v = json.loads(ver) if ver else {}
    v.update({"msdrg": f"msdrg-{gv}", "icd10cm": cm_version(d), "mode": mode})
    return json.dumps(v)


# --- encounters and accounts ----------------------------------------------------------------------------------------
def _accounts_rows(ctx: P.Ctx, accounts: list[dict]) -> None:
    enc, acc, dx, px = [], [], [], []
    for a in accounts:
        mom = a.get("mother")
        enc.append({"csn": a["csn"], "pat_id": a["pat_id"], "hospital_id": a["hospital_id"], "setting": a["setting"],
                    "template": a["template"], "service_line": a["service_line"], "admit_ts": a["admit"],
                    "discharge_ts": a["discharge"], "attending_id": a["attending_id"], "payer_id": a["payer_id"],
                    "hsp_account_id": a["acct"], "mother_csn": mom["csn"] if mom else None,
                    "episode_id": a.get("episode_id") or (mom.get("episode_id") if mom else None), "chart_level": False,
                    "case_id": None, "status": "open" if a["open"] else "discharged"})
        price = a.get("billed_price")
        charges = (price or 14000.0) * ctx.rng("charges:" + a["acct"]).uniform(2.6, 4.2)
        acc.append({"hsp_account_id": a["acct"], "pat_id": a["pat_id"], "hospital_id": a["hospital_id"],
                    "payer_id": a["payer_id"], "account_class": "inpatient", "admit_date": a["admit"].date(),
                    "discharge_date": None if a["open"] else a["d"], "total_charges": round(charges, 2)})
        a["total_charges"] = round(charges, 2)
        if a["open"]:
            continue
        vid = cm_version(a["d"])
        for i, (c, p) in enumerate(a["billed_dx"]):
            dx.append({"hsp_account_id": a["acct"], "line": i + 1, "code": c, "poa": p, "version_id": vid,
                       "source": "final"})
        when = (a.get("delivery_ts") or a["admit"] + dt.timedelta(hours=20)).date()
        for i, c in enumerate(a.get("px_list") or a["px"]):
            px.append({"hsp_account_id": a["acct"], "line": i + 1, "code": c,
                       "px_date": min(when, a["d"]), "version_id": pcs_version(a["d"])})
    ctx.add("encounter", enc)
    ctx.add("hsp_account", acc)
    ctx.add("account_dx", dx)
    ctx.add("account_px", px)


def _outpatient_rows(ctx: P.Ctx, op) -> None:
    for f in op.enc:
        ctx.add("encounter", f)
    for f in op.accts:
        ctx.add("hsp_account", f)
    for f in op.dx:
        ctx.add("account_dx", f)


# --- professional charges for inpatient stays, deliveries and newborns ------------------------------------------------
def _inpatient_charges(ctx: P.Ctx, accounts: list[dict], rng: random.Random) -> pd.DataFrame:
    rows = []
    init = [("99221", 10), ("99222", 30), ("99223", 60)]     # assumption
    sub = [("99231", 15), ("99232", 55), ("99233", 30)]      # assumption
    for a in accounts:
        dxs = [c for c, _ in (a.get("billed_dx") or a["truth_dx"])][:4]
        base = {"csn": a["csn"], "state": a["state"], "payer_id": a["payer_id"], "hospital_id": a["hospital_id"],
                "modifiers": [], "units": 1, "dx": dxs, "setting": a["setting"], "acct_ref": a}
        doc = a["attending_id"]
        if a["setting"] == "inpatient":
            rows.append({**base, "prov_id": doc, "dos": a["admit"].date(), "code": P.weighted(rng, init)[0]})
            last = (a["discharge"] or V.NOW).date()
            days = (last - a["admit"].date()).days
            for k in range(1, min(days, 10) + (1 if a["open"] else 0)):
                rows.append({**base, "prov_id": doc, "dos": a["admit"].date() + dt.timedelta(days=k),
                             "code": P.weighted(rng, sub)[0]})
            if not a["open"] and days >= 1:
                rows.append({**base, "prov_id": doc, "dos": a["d"], "code": "99238" if rng.random() < 0.7 else "99239"})
        elif a["setting"] == "obstetric_inpatient":
            dd = a["delivery_ts"].date()
            ces = a["method"] == "cesarean"
            prior = a["truth_dx"][0][0] == "O34211"
            code = "59510" if ces else ("59610" if prior else "59400")
            rows.append({**base, "prov_id": doc, "dos": dd, "code": code})
            if ces or rng.random() < 0.7:
                anes = ctx.staff.pick(rng, a["hospital_id"], "anesthesiologist")
                rows.append({**base, "prov_id": anes, "dos": dd, "code": "01961" if ces else "01967"})
        elif a["setting"] == "newborn":
            rows.append({**base, "prov_id": doc, "dos": a["admit"].date(), "code": "99460"})
            last = (a["discharge"] or V.NOW).date()
            for k in range(1, min((last - a["admit"].date()).days, 6)):
                rows.append({**base, "prov_id": doc, "dos": a["admit"].date() + dt.timedelta(days=k), "code": "99462"})
            if not a["open"]:
                rows.append({**base, "prov_id": doc, "dos": a["d"], "code": "99238"})
    frame = pd.DataFrame(rows)
    # Inpatient E/M levels the record supports at another level, both ways (8-12% at an audited program).
    from ccc.synth.population_outpatient import ONE_DOWN, ONE_UP, level_plan
    level_rng = np.random.default_rng(ctx.seed + 31)
    u = level_rng.random(len(frame))
    rows_ip = [k for k, (code, a) in enumerate(zip(frame["code"], frame["acct_ref"]))
               if a["setting"] == "inpatient" and (code in ONE_DOWN or code in ONE_UP)]
    plan = level_plan(Counter(frame["code"].iloc[rows_ip]), RT.EVENT["em_level_error"], RT.EVENT["em_level_down_share"])
    hits = []
    for k in rows_ip:
        code = frame["code"].iat[k]
        p_down, p_up = plan[code]
        st = ctx.realized.setdefault("pro_level", {}).setdefault(code, [0, 0, 0])
        st[0] += 1
        if u[k] < p_down:
            st[1] += 1
            hits.append((k, "down"))
        elif u[k] < p_down + p_up:
            st[2] += 1
            hits.append((k, "up"))
    for k, direction in hits:
        row = frame.iloc[k]
        a = row["acct_ref"]
        code = row["code"]
        to = ONE_DOWN[code] if direction == "down" else ONE_UP[code]
        a["findings"].append({
            "module": "profee", "type": "level", "record": "pro_claim", "code_from": code, "code_to": to,
            "op": None, "direction": direction, "condition": "em_level", "confidence": "medium", "status": "open",
            "summary": f"The note for {row['dos']:%d %b} supports {to}; {code} was billed.",
            "rules": [F.em_mdm("hospital", row["dos"].year)],
            "quality": {"points": 0, "measures": []},
            "evidence": [{"kind": "note", "label": "Progress note problems, data and risk (Simulated)"}],
            "paths": {"final": "charge_correction"},
            "created": min(P.at(row["dos"], 18) + dt.timedelta(days=2), V.NOW),
            "price": {"from": code, "to": to, "dos": row["dos"], "state": row["state"],
                      "payer_id": row["payer_id"], "setting": "inpatient"}})
    return frame


# --- outpatient facility payment ---------------------------------------------------------------------------------------
def _opps(ctx: P.Ctx, op) -> None:
    """Each outpatient facility claim's payment from its APCs (pricing.price_outpatient through the pricer): the
    emergency visit level, the observation hours with the visit that started them (APC 8011), the surgical procedures.
    A claim the OPPS doesn't price (a critical access hospital is paid on cost) gets UNPRICED_CHARGE_SHARE of its
    charges."""
    op.opps_by_csn, op.opps_priced = {}, set()
    if not op.accts:
        return
    acc = pd.concat(op.accts, ignore_index=True)
    lines = acc["lines"] if "lines" in acc else pd.Series([()] * len(acc))
    frame = pd.DataFrame({"hospital_id": acc["hospital_id"], "payer_id": acc["payer_id"],
                          "dos": acc["discharge_date"], "lines": [x if isinstance(x, tuple) else () for x in lines]})
    amounts = ctx.pricer.opps_amounts(frame)
    for csn, amount, charges in zip(acc["csn"], amounts, acc["total_charges"]):
        if amount is None or pd.isna(amount):
            op.opps_by_csn[csn] = round(float(charges) * UNPRICED_CHARGE_SHARE, 2)
        else:
            op.opps_by_csn[csn] = float(amount)
            op.opps_priced.add(csn)


# --- dollars for findings that aren't DRG changes -------------------------------------------------------------------
def _price_findings(ctx: P.Ctx, accounts: list[dict], op, rng: random.Random) -> None:
    specs = [f for a in accounts for f in a["findings"] if f.get("price")] + [f for f in op.findings if f.get("price")]
    if specs:
        rows = []
        for f in specs:
            p = f["price"]
            units = p.get("units", 1)
            for code in (p["from"], p["to"]):
                rows.append({"code": code, "dos": p["dos"], "state": p["state"], "payer_id": p["payer_id"],
                             "units": units, "setting": p.get("setting")})
        frame = pd.DataFrame(rows)
        frame["code"] = frame["code"].fillna("")
        amounts = ctx.pricer.price_charges(frame)
        for k, f in enumerate(specs):
            a_from, a_to = amounts.iloc[2 * k], amounts.iloc[2 * k + 1]
            p = f["price"]
            if p["from"] and p["to"]:
                f["dollars"] = None if pd.isna(a_from) or pd.isna(a_to) else round(a_to - a_from, 2)
            elif p["from"]:
                f["dollars"] = None if pd.isna(a_from) else round(-a_from, 2)
            else:
                f["dollars"] = None if pd.isna(a_to) else round(a_to, 2)
    # Maternity changes: the payer's office fee for each service line that replaces the global code. Lines dated by the
    # population clock count; the visits still to come in 2026 are a forecast, kept apart in forecast.
    ml = [f for f in op.findings if f.get("lines_price")]
    if ml:
        every = [(f, ln) for f in ml for ln in f["lines"] + f.get("forecast_lines", [])]
        amounts = ctx.pricer.price_charges(pd.DataFrame([
            {"code": ln["code"], "dos": dt.date.fromisoformat(ln["dos"]), "state": f["lines_price"]["state"],
             "payer_id": f["lines_price"]["payer_id"], "units": ln["units"], "setting": "clinic"}
            for f, ln in every])).tolist()
        k = 0
        for f in ml:
            past = amounts[k:k + len(f["lines"])]
            k += len(f["lines"])
            ahead = amounts[k:k + len(f.get("forecast_lines", []))]
            k += len(f.get("forecast_lines", []))
            f["dollars"] = None if any(pd.isna(x) for x in past) else round(sum(past), 2)
            if f.get("forecast_lines"):
                f["forecast"] = {"lines": f["forecast_lines"],
                                 "amount": None if any(pd.isna(x) for x in ahead) else round(sum(ahead), 2)}
    # Endoscopy pairs: the claim's allowed amount without the unsupported line, less with it (multiple endoscopy rule).
    for f in op.findings:
        pr = f.get("pair")
        if pr:
            f["dollars"] = ctx.pricer.removal(pr["codes"], pr["remove"], pr["payer_id"], pr["dos"], pr["state"], True)
    # Emergency facility levels: the APC payment at the level the guideline supports, less the billed level's.
    lv = [f for f in op.findings if f.get("opps")]
    if lv:
        rows = []
        for f in lv:
            o = f["opps"]
            for code in (o["from"], o["to"]):
                rows.append({"hospital_id": o["hospital_id"], "payer_id": o["payer_id"], "dos": o["dos"],
                             "lines": ((code, 1),)})
        amounts = ctx.pricer.opps_amounts(pd.DataFrame(rows))
        for k, f in enumerate(lv):
            a_from, a_to = amounts.iat[2 * k], amounts.iat[2 * k + 1]
            f["dollars"] = None if a_from is None or a_to is None else round(a_to - a_from, 2)
    # Risk adjustment isn't claim dollars: a visit is paid by its level either way. The yearly value of the HCC goes in
    # risk_adjustment (the V28 coefficient times the payment year's FFS per capita cost), and the claim delta is 0.
    factors = _hcc_factors(ctx)
    for f in op.findings:
        h = f.get("hcc")
        if not h:
            continue
        f["risk_adjustment"] = risk_adjustment(factors, h["code"], h.get("to") if h["sign"] < 0 else None, h["d"])
        f["dollars"] = 0.0
    # Observation stays that meet the two-midnight benchmark: the DRG the stay would group to, minus the Part B share.
    if op.obs_status:
        g = Grouper()
        keys = []
        for o in op.obs_status:
            a = {"gv": pygrouper.normalize_version(_gv(o["d"])), "sex": o["sex"], "dstat": 1}
            k = g.key(a, [[o["pdx"], "Y"]] + [[c, "Y"] for c in o["sdx"]], [])
            keys.append(k)
        g.run(set(keys))
        frame = pd.DataFrame([{"hospital_id": o["hospital_id"], "payer_id": o["payer_id"], "discharge_date": o["d"],
                               "drg": g[k][0]} for o, k in zip(op.obs_status, keys)])
        prices = ctx.pricer.price_accounts(frame, "reprice")["price"]
        # The DRG payment the stay would earn as inpatient, less what its observation claim pays (APC 8011); where the
        # OPPS doesn't price it, the Part B share stands in.
        obs_paid = ctx.pricer.opps_amounts(pd.DataFrame([{"hospital_id": o["hospital_id"], "payer_id": o["payer_id"],
                                                          "dos": o["d"], "lines": o.get("lines") or ()}
                                                         for o in op.obs_status]))
        for o, price, paid in zip(op.obs_status, prices, obs_paid):
            if price is None or pd.isna(price):
                o["finding"]["dollars"] = None
            elif paid is not None:
                o["finding"]["dollars"] = round(price - paid, 2)
            else:
                o["finding"]["dollars"] = round(price * (1 - RT.PART_B_RECOVERY), 2)


def risk_adjustment(factors: dict, code: str, history: str | None, d: dt.date) -> dict:
    """The yearly risk-adjustment value of an HCC code on a visit: its V28 coefficient (less the history code's, for a
    code without support, negative) times the payment year's dollars per point. Illustrative."""
    vid = "hcc-v28-py2027" if d >= dt.date(2026, 1, 1) else "hcc-v28-py2026"
    val = factors.get((vid, code), 0.0)
    if history is not None:
        val = -(val - factors.get((vid, history), 0.0))
    return {"amount": round(val * RT.RISK_DOLLARS_PER_POINT[vid], 2), "period": "yearly", "payment_year": vid[-6:],
            "basis": RT.RISK_BASIS, "tag": "Illustrative",
            "source": {k: RT.CMS_RATE_2027.get(k) for k in ("title", "publisher", "url", "date", "figure")}}


def _hcc_factors(ctx: P.Ctx) -> dict:
    """(version_id, code) -> the CMS-HCC V28 community, non-dual, aged factor of the code's HCC."""
    return {(vid, code): f or 0.0 for vid, code, f in ctx.con.execute(
        "SELECT m.version_id, m.code, max(l.factor_community_nondual_aged) FROM ref_hcc_map m JOIN ref_hcc_label l "
        "ON l.version_id = m.version_id AND l.hcc = m.hcc AND l.model = m.model WHERE m.model = 'V28' "
        "GROUP BY 1, 2").fetchall()}


def _gv(d: dt.date) -> str:
    from ccc.drg.grouper import version_for_discharge
    return version_for_discharge(d)


# --- claims and remits ----------------------------------------------------------------------------------------------
def _remit_ts(submitted: dt.datetime, rng: random.Random, inpatient: bool) -> dt.datetime:
    return submitted + dt.timedelta(days=rng.uniform(12, 30) if inpatient else rng.uniform(9, 24))


def _kind(ctx: P.Ctx, pid: str) -> str:
    return ctx.payers[pid]["kind"]


def _claims(ctx: P.Ctx, accounts: list[dict], op, charges: pd.DataFrame, rng: random.Random, grp: Grouper) -> None:
    now = V.NOW
    claims, remits, extra_drg = [], [], []
    status_by_csn: dict[str, str] = {}
    denial_stats = ctx.realized.setdefault("denials", {})
    sepsis_stats = ctx.realized.setdefault("sepsis3", [0, 0])
    # --- facility claims for inpatient-type accounts ----------------------------------------------------------------
    # A payer disputes the code that moves the payment: a clinical validation or DRG validation denial removes the one
    # MCC or CC behind the DRG's severity level, or a principal diagnosis whose removal regroups the stay lower. Each
    # account's chance of each category is scaled by the share of accounts that have such a code, so the denial rate
    # by payer (Kodiak 2025) and the shares by category (ACDIS 2026) both hold.
    closed = [a for a in accounts if not a["open"]]
    _levers(ctx, closed, grp)
    cat_p = _category_probs(ctx, closed, denial_stats)
    ids = ctx.ids("claim", len(closed))
    it = iter(ids)
    for a in accounts:
        if a["open"]:
            status_by_csn[a["csn"]] = "open"
            continue
        cid = next(it)
        lag = math.exp(math.log(3.0) + 0.6 * rng.gauss(0, 1))
        submitted = a["discharge"] + dt.timedelta(days=lag + 0.5)
        invalid = any(f["type"] == "invalid_for_date" for f in a["findings"])
        codes = [c for c, _ in a["billed_dx"]]
        sepsis_billed = codes[0].startswith(("A40", "A41")) and not ({"R6520", "R6521"} & set(codes))
        if sepsis_billed and a["setting"] == "inpatient":
            sepsis_stats[0] += 1
            a["sepsis3_unsupported"] = rng.random() < RT.SEPSIS3_UNSUPPORTED
            sepsis_stats[1] += a["sepsis3_unsupported"]
        remit_at = _remit_ts(submitted, rng, True)
        cch_risk = (a["setting"] == "inpatient" and a["payer_id"] == "nc-cch" and a["d"] >= CCH_FROM and sepsis_billed
                    and a.get("sepsis3_unsupported") and a["pdx_lever"] is not None)
        if cch_risk and (submitted > now or remit_at > now):
            _at_risk(ctx, a, codes[0])
        if submitted > now:
            claims.append(_claim(cid, "837I", a["acct"], None, a["payer_id"], a["total_charges"], None, "drafted"))
            status_by_csn[a["csn"]] = "discharged"
            continue
        if invalid:
            claims.append(_claim(cid, "837I", a["acct"], None, a["payer_id"], a["total_charges"], submitted, "rejected"))
            status_by_csn[a["csn"]] = "billed"
            continue
        if remit_at > now:
            claims.append(_claim(cid, "837I", a["acct"], None, a["payer_id"], a["total_charges"], submitted, "submitted"))
            status_by_csn[a["csn"]] = "billed"
            continue
        kind = _kind(ctx, a["payer_id"])
        price = a.get("billed_price")
        category = planted = None
        u = rng.random()
        if cch_risk and u < RT.EVENT["cch_sepsis_denial"]:
            category, planted = "clinical_validation", "cch_sepsis"
        elif a["setting"] == "inpatient" and a["payer_id"] == "bcbsnc" and a["d"] >= BCBSNC_FROM and a["levers"] \
                and u < RT.EVENT["bcbsnc_prepay_extra"]:
            category, planted = "drg_validation", "bcbsnc_prepay"
        elif price is not None:  # an account the payer's method can't price (critical access, unweighted DRG) isn't denied
            al, be, ga, de = cat_p[(_group(a), kind)]
            t1 = al if (a["levers"] or a["pdx_lever"]) else 0.0
            t2 = t1 + (be if a["levers"] else 0.0)
            v = rng.random()
            category = ("clinical_validation" if v < t1 else "drg_validation" if v < t2 else
                        "medical_necessity" if v < t2 + ga else "technical" if v < t2 + ga + de else None)
        payer_drg, paid, carc, rarc, removed = None, 0.0, [], [], None
        if category in ("clinical_validation", "drg_validation"):
            if planted == "cch_sepsis":
                removed = codes[0]
            elif category == "drg_validation":
                removed = rng.choice(a["levers"])
            else:
                removed = rng.choice(a["levers"] + ([a["pdx_lever"][0]] if a["pdx_lever"] else []))
            if a["pdx_lever"] and removed == a["pdx_lever"][0]:
                paid, payer_drg = a["pdx_lever"][1], a["pdx_lever"][2]
            else:
                dx2 = [x for x in a["billed_dx"] if x[0] != removed]
                k = grp.key(a, dx2, a["px_list"])
                grp.run({k})
                payer_drg = grp[k][0]
                p2 = ctx.pricer.price_accounts(pd.DataFrame([{"hospital_id": a["hospital_id"], "payer_id": a["payer_id"],
                                                              "discharge_date": a["d"], "drg": payer_drg}]),
                                               "reproduce")["price"].iloc[0]
                paid = p2 if p2 is not None else price
            if paid >= price:  # the code wasn't the one behind the level (a CC exclusion): the payer has no dispute
                denial_stats["lever_misses"] = denial_stats.get("lever_misses", 0) + 1
                category, planted, removed, payer_drg, paid = "technical", None, None, None, 0.0
        if a["setting"] == "inpatient" and not planted:
            st = denial_stats.setdefault(("ip", kind), [0, 0])
            st[0] += 1
            st[1] += category is not None
        if category is None:
            paid = price if price is not None else round(a["total_charges"] * UNPRICED_CHARGE_SHARE, 2)
            claims.append(_claim(cid, "837I", a["acct"], None, a["payer_id"], a["total_charges"], submitted, "paid"))
            remits.append(_remit(cid, remit_at, paid, [("CO", "45", a["total_charges"] - paid)], [], None, None))
            status_by_csn[a["csn"]] = "paid"
            continue
        if category == "clinical_validation":
            carc, rarc = [("CO", "50", a["total_charges"] - paid)], ["N10"]
        elif category == "drg_validation":
            carc, rarc = [("CO", "150", a["total_charges"] - paid)], ["N10"]
        elif category == "medical_necessity":
            carc, rarc = [("CO", "50", a["total_charges"])], ["N10"]
        else:
            code = "197" if rng.random() < 0.5 else "16"
            carc, rarc = [("CO", code, a["total_charges"])], ["MA130"] if code == "16" else []
        if a["setting"] == "inpatient" and not planted:
            denial_stats.setdefault("ip_categories", {}).setdefault(category, 0)
            denial_stats["ip_categories"][category] += 1
        won = _denial_finding(ctx, a, category, removed, paid, price, remit_at, planted, rng) \
            if category != "technical" else None
        claims.append(_claim(cid, "837I", a["acct"], None, a["payer_id"], a["total_charges"], submitted,
                             "paid" if won else "denied"))
        remits.append(_remit(cid, remit_at, round(paid, 2), carc, rarc, category, payer_drg))
        if won:  # the appeal's 835 pays what the denial held back
            remits.append(_remit(cid, won[0], round(won[1], 2), [], [], None, None))
        status_by_csn[a["csn"]] = "paid" if won else "denied"
        if payer_drg:
            extra_drg.append({"hsp_account_id": a["acct"], "kind": "payer", "grouper_version": f"msdrg-{a['gv']}",
                              "drg": payer_drg, "mdc": None, "weight": None, "price": round(paid, 2),
                              "payer_id": a["payer_id"], "computed_ts": remit_at})
    # --- outpatient facility claims (emergency, observation, surgery) ---------------------------------------------------
    kind_of = {pid: p["kind"] for pid, p in ctx.payers.items()}
    acc = pd.concat(op.accts, ignore_index=True) if op.accts else pd.DataFrame()
    if len(acc):
        enc_end = {}
        for f in op.enc:
            enc_end.update(dict(zip(f["csn"], f["discharge_ts"])))
        n = len(acc)
        u = np.random.default_rng(ctx.seed + 41).random((n, 3))
        end = pd.to_datetime(acc["csn"].map(enc_end))
        submitted = end + pd.to_timedelta(1.5 + 4 * u[:, 0], unit="D")
        remit_at = submitted + pd.to_timedelta(9 + 15 * u[:, 1], unit="D")
        deny = acc["payer_id"].map(kind_of).map(RT.DENIAL_OUTPATIENT).fillna(0.0).to_numpy()
        status = np.select([submitted > now, remit_at > now, u[:, 2] < deny], ["drafted", "submitted", "denied"], "paid")
        ids = ctx.ids("claim", n)
        claims_f = pd.DataFrame({"claim_id": ids, "kind": "837I", "hsp_account_id": acc["hsp_account_id"],
                                 "charge_ids": None, "payer_id": acc["payer_id"], "frequency": "1",
                                 "original_claim_id": None, "billed": acc["total_charges"].round(2),
                                 "submitted_ts": submitted.where(status != "drafted"), "status": status})
        ctx.add("claim", claims_f)
        done = status == "paid"
        denied = status == "denied"
        paid = np.where(done, acc["csn"].map(op.opps_by_csn).to_numpy(dtype=float), 0.0)
        tech16 = u[:, 0] < 0.5
        carc = []
        for k in np.nonzero(done | denied)[0]:
            if done[k]:
                carc.append(json.dumps([{"group": "CO", "code": "45", "amount": round(float(acc["total_charges"].iat[k] - paid[k]), 2),
                                         "label": CARC["45"]}]))
            else:
                c = "16" if tech16[k] else "197"
                carc.append(json.dumps([{"group": "CO", "code": c, "amount": round(float(acc["total_charges"].iat[k]), 2),
                                         "label": CARC[c]}]))
        sel = np.nonzero(done | denied)[0]
        ctx.add("remit", pd.DataFrame({
            "claim_id": np.array(ids, dtype=object)[sel], "ts": remit_at.to_numpy()[sel], "paid": paid[sel], "carc": carc,
            "rarc": ["[]" if done[k] or not tech16[k] else json.dumps([{"code": "MA130", "label": RARC["MA130"]}])
                     for k in sel],
            "denial_category": np.where(denied[sel], "technical", None), "payer_drg": None}))
        enc_status = {"drafted": "discharged", "submitted": "billed", "paid": "paid", "denied": "denied"}
        status_by_csn.update({c: enc_status[s_] for c, s_ in zip(acc["csn"], status)})
    # --- professional claims --------------------------------------------------------------------------------------
    open_csn = {a["csn"] for a in accounts if a["open"]}
    ch = charges[charges["code"].notna() & ~charges["csn"].isin(open_csn)].reset_index(drop=True)
    ch["units"] = ch["units"].fillna(1).astype(int)
    ch["amount"] = ctx.pricer.price_charges(ch)
    # Knee arthroscopy pairs on one claim pay under the multiple endoscopy rule (ccc.edits.price_pro_lines).
    pairs = set(ch.loc[ch["code"] == "29877", "csn"]) & set(ch.loc[ch["code"] == "29881", "csn"])
    for idx in ch.index[ch["csn"].isin(pairs) & ch["code"].isin(["29881", "29877"])]:
        row = ch.loc[idx]
        amounts = ctx.pricer.endoscopy_lines(["29881", "29877"], row["payer_id"], row["dos"], row["state"], True)
        ch.at[idx, "amount"] = amounts[0] if row["code"] == "29881" else amounts[1]
    ch["billed_amount"] = np.where(ch["amount"].notna(), np.round(ch["amount"].fillna(0) * P_MULT(), 0), 450.0)
    ch["charge_id"] = ctx.ids("charge", len(ch))
    ch["paid_amount"] = ch["amount"].fillna(ch["billed_amount"] * 0.35)
    gid = ch.groupby(["csn", "prov_id"], sort=False).ngroup().to_numpy()
    ch["gid"] = gid
    agg = ch.groupby("gid", sort=True).agg(csn=("csn", "first"), payer_id=("payer_id", "first"), last=("dos", "max"),
                                            billed=("billed_amount", "sum"), paid=("paid_amount", "sum"))
    charge_lists = ch.groupby("gid", sort=True)["charge_id"].agg(list)
    n = len(agg)
    u = np.random.default_rng(ctx.seed + 43).random((n, 4))
    last = pd.to_datetime(agg["last"])
    submitted = last + pd.to_timedelta(19 / 24 + 2 + 5 * u[:, 0], unit="D")
    remit_at = submitted + pd.to_timedelta(8 + 14 * u[:, 1], unit="D")
    deny = agg["payer_id"].map(kind_of).map(RT.DENIAL_OUTPATIENT).fillna(0.0).to_numpy()
    status = np.select([submitted > now, remit_at > now, u[:, 2] < deny], ["drafted", "submitted", "denied"], "paid")
    cids = np.array(ctx.ids("claim", n), dtype=object)
    paid = agg["paid"].to_numpy().astype(float).copy()
    billed = agg["billed"].to_numpy().astype(float)
    extra_carc: dict[int, list] = {}
    # Cigna adjusts level 4 and 5 office visits one level when it reads them as unsupported (from 1 Oct 2025).
    cigna_dn = ctx.realized.setdefault("cigna", [0, 0])
    from ccc.synth.population_outpatient import ONE_DOWN
    level_found = {(f["csn"], f.get("code_from")) for f in op.findings if f["type"] == "level"}
    cig = ch[(ch["payer_id"] == "cigna") & ch["code"].isin(["99204", "99205", "99214", "99215"])]
    for j, row in zip(cig.index, cig.itertuples(index=False)):
        g = row.gid
        if status[g] != "paid" or row.dos < CIGNA_FROM:
            continue
        cigna_dn[0] += 1
        if u[g, 3] >= RT.EVENT["cigna_em_downcode"]:
            continue
        cigna_dn[1] += 1
        lower = ONE_DOWN[row.code]
        amt_lower = ctx.pricer.price_charges(pd.DataFrame([{"code": lower, "dos": row.dos, "state": row.state,
                                                            "payer_id": "cigna", "units": 1,
                                                            "setting": row.setting}])).iloc[0]
        cut = round(float((row.amount or 0) - (amt_lower or 0)), 2)
        paid[g] -= cut
        extra_carc.setdefault(g, []).append(cut)
        supported = (row.csn, row.code) not in level_found
        op.findings.append({
            "csn": row.csn, "acct": None, "module": "denials", "type": "level", "record": "pro_claim",
            "code_from": row.code, "code_to": lower, "op": None, "direction": "down", "condition": "em_level",
            "confidence": "medium", "status": "open",
            "summary": (f"Cigna paid {row.code} as {lower} under its E/M policy; the documented decision making "
                        f"supports {row.code}, so an appeal applies." if supported else
                        f"Cigna paid {row.code} as {lower} under its E/M policy, and the documentation supports "
                        f"{lower}."),
            "rules": [F.rule("payer-cigna-em-level-review")], "quality": {"points": 0, "measures": []},
            "evidence": [{"kind": "remit", "label": f"CARC 150 on claim {cids[g]}"}],
            "paths": {"final": "appeal" if supported else "accept", "appeal": supported},
            "created": min(remit_at.iat[g].floor("s").to_pydatetime() + dt.timedelta(days=1), V.NOW),
            "dollars": -cut})
    ctx.add("claim", pd.DataFrame({
        "claim_id": cids, "kind": "837P", "hsp_account_id": None,
        "charge_ids": [json.dumps(x) for x in charge_lists.to_list()], "payer_id": agg["payer_id"].to_numpy(),
        "frequency": "1", "original_claim_id": None, "billed": np.round(billed, 2),
        "submitted_ts": submitted.where(status != "drafted").to_numpy(), "status": status}))
    sel = np.nonzero((status == "paid") | (status == "denied"))[0]
    carc, rarc, paid_out = [], [], []
    for g in sel:
        if status[g] == "denied":
            c = "197" if u[g, 3] < 0.3 else "16"
            carc.append(json.dumps([{"group": "CO", "code": c, "amount": round(billed[g], 2), "label": CARC[c]}]))
            rarc.append(json.dumps([{"code": "MA130", "label": RARC["MA130"]}]) if c == "16" else "[]")
            paid_out.append(0.0)
        else:
            items = [{"group": "CO", "code": "45", "amount": round(billed[g] - paid[g], 2), "label": CARC["45"]}]
            for cut in extra_carc.get(g, []):
                items.append({"group": "CO", "code": "150", "amount": cut, "label": CARC["150"]})
            carc.append(json.dumps(items))
            rarc.append(json.dumps([{"code": "N10", "label": RARC["N10"]}]) if g in extra_carc else "[]")
            paid_out.append(round(paid[g], 2))
    ctx.add("remit", pd.DataFrame({"claim_id": cids[sel], "ts": remit_at.to_numpy()[sel], "paid": paid_out,
                                   "carc": carc, "rarc": rarc,
                                   "denial_category": np.where(status[sel] == "denied", "technical", None),
                                   "payer_drg": None}))
    charge_status = pd.Series(status[gid]).map({"drafted": "pending", "submitted": "submitted", "paid": "paid",
                                                 "denied": "denied"}).to_numpy()
    selfpay = {pid for pid, p in ctx.payers.items() if p["kind"] == "self_pay"}
    sp = ch["payer_id"].isin(selfpay).to_numpy()
    ch["status"] = np.where(sp & (charge_status != "pending"), "billed", charge_status)
    ctx.add("pro_charge", ch[["charge_id", "csn", "prov_id", "dos", "code", "modifiers", "units", "dx", "billed_amount",
                              "status"]].assign(modifiers=lambda x: x["modifiers"].map(json.dumps),
                                                dx=lambda x: x["dx"].map(json.dumps)))
    ctx.add("claim", claims)
    ctx.add("remit", remits)
    ctx.add("account_drg", extra_drg)
    # Expected payment per encounter, the dollar base of the gap river.
    prof = ch.groupby("csn")["paid_amount"].sum()
    fac = {a["csn"]: a.get("billed_price") for a in accounts if not a["open"]}
    if len(acc):
        fac.update(dict(zip(acc["csn"], acc["csn"].map(op.opps_by_csn))))
    every = set(prof.index) | set(fac)
    vals = pd.DataFrame({"csn": sorted(every)})
    vals["facility"] = vals["csn"].map(fac).astype(float).fillna(0.0).round(2)
    vals["professional"] = vals["csn"].map(prof).astype(float).fillna(0.0).round(2)
    vals["expected"] = (vals["facility"] + vals["professional"]).round(2)
    ctx.add("pop_value", vals)
    # Encounter status: the facility claim's outcome, else the professional claim's (clinic visits).
    rank = {"paid": 3, "denied": 2, "billed": 1, "discharged": 0}
    pro_status: dict = {}
    for csn, st_ in zip(agg["csn"], status):
        mapped = {"paid": "paid", "denied": "denied", "submitted": "billed", "drafted": "discharged"}[st_]
        if rank[mapped] >= rank.get(pro_status.get(csn), -1):
            pro_status[csn] = mapped
    # Self-pay accounts have no payer to send an 837 to: the patient is billed on the account. Their claims and remits
    # are dropped here, after every draw, and an account billed to the patient reads 'billed'.
    dropped = set()
    for frame in ctx.rows.get("claim", []):
        dropped |= set(frame.loc[frame["payer_id"].isin(selfpay), "claim_id"])
    ctx.rows["claim"] = [f[~f["payer_id"].isin(selfpay)].reset_index(drop=True) for f in ctx.rows.get("claim", [])]
    ctx.rows["remit"] = [f[~f["claim_id"].isin(dropped)].reset_index(drop=True) for f in ctx.rows.get("remit", [])]
    for frame in (ctx.rows.get("encounter") or []):
        new = [status_by_csn.get(c) or pro_status.get(c) or s_ for c, s_ in zip(frame["csn"], frame["status"])]
        frame["status"] = [("billed" if s_ in ("paid", "denied") else s_) if p_ in selfpay else s_
                           for s_, p_ in zip(new, frame["payer_id"])]


SEVERITY_MCC = re.compile(r"\b(?:W|WITH) MCC\b")
SEVERITY_CC = re.compile(r"\b(?:W|WITH) CC(?:/MCC)?\b")


def _levers(ctx: P.Ctx, closed: list[dict], grp: Grouper) -> None:
    """The codes a payer could dispute to lower an account's payment: `levers`, the one MCC (or the one CC or MCC)
    behind its DRG's severity level, read from the DRG title; and `pdx_lever`, a principal diagnosis on the clinical
    validation list whose removal regroups the stay to a lower price, as (code, price, drg)."""
    need = []
    for a in closed:
        a["levers"], a["pdx_lever"] = [], None
        if a.get("billed_price") is None:
            continue
        gv = "v44" if a["gv"] == "v44" else a["gv"]
        title = (grp[grp.key(a, a["billed_dx"], a["px_list"])][2] or "").upper()
        if SEVERITY_MCC.search(title):
            sev = [c for c, _ in a["billed_dx"][1:] if pygrouper.code_level(c, gv) == "MCC"]
        elif SEVERITY_CC.search(title):
            sev = [c for c, _ in a["billed_dx"][1:] if pygrouper.code_level(c, gv) in ("CC", "MCC")]
        else:
            sev = []
        if len(sev) == 1:
            a["levers"] = sev
        if len(a["billed_dx"]) > 1 and cond_of(a["billed_dx"][0][0]) != "other":
            need.append(a)
    if not need:
        return
    keys = [grp.key(a, a["billed_dx"][1:], a["px_list"]) for a in need]
    grp.run(set(keys))
    frame = pd.DataFrame([{"hospital_id": a["hospital_id"], "payer_id": a["payer_id"], "discharge_date": a["d"],
                           "drg": grp[k][0]} for a, k in zip(need, keys)])
    for a, k, p2 in zip(need, keys, ctx.pricer.price_accounts(frame, "reproduce")["price"]):
        if p2 is not None and p2 < a["billed_price"]:
            a["pdx_lever"] = (a["billed_dx"][0][0], round(float(p2), 2), grp[k][0])


def _group(a: dict) -> str:
    return "inpatient" if a["setting"] == "inpatient" else "births"


def _category_probs(ctx: P.Ctx, closed: list[dict], stats: dict) -> dict:
    """Per (inpatient or births, payer kind): the chance of a clinical validation denial for an account with a code to
    dispute, of a DRG validation denial for one with a severity code, and of medical necessity and technical denials
    for any account. For medical and surgical stays the chances are scaled so the denial rate is the payer kind's
    (Kodiak) and the categories split as ACDIS reports. A delivery or newborn with a code to dispute is disputed as
    often as a medical stay with one; it isn't denied for medical necessity, and the rest of the payer's denial rate
    is technical (eligibility, newborn enrollment)."""
    n: dict = {}
    for a in closed:
        if a.get("billed_price") is None:
            continue
        st = n.setdefault((_group(a), _kind(ctx, a["payer_id"])), [0, 0, 0])
        st[0] += 1
        st[1] += bool(a["levers"] or a["pdx_lever"])
        st[2] += bool(a["levers"])
    s = RT.DENIAL_CATEGORY
    out = {}
    for (group, kind), (total, n_cv, n_dv) in sorted(n.items(), key=lambda x: x[0][0] != "inpatient"):
        r = RT.DENIAL_INPATIENT.get(kind, 0.0)
        if group == "inpatient":
            al = r * s["clinical_validation"] * total / max(n_cv, 1)
            be = r * s["drg_validation"] * total / max(n_dv, 1)
            ga = r * s["medical_necessity"]
            top = al + be + ga + r * s["technical"]
            if top > 1:  # too few accounts to dispute for this payer kind: scale the two disputes down
                k = max(0.0, (1 - ga - r * s["technical"]) / (al + be))
                al, be = al * k, be * k
        else:
            al, be, _, _ = out.get(("inpatient", kind), (0.0, 0.0, 0.0, 0.0))
            ga = 0.0
        de = max(0.0, r - ga - (al * n_cv + be * n_dv) / max(total, 1))
        out[(group, kind)] = (al, be, ga, de)
        stats.setdefault("eligible", {})[f"{group}:{kind}"] = {"accounts": total, "cv": n_cv, "dv": n_dv,
                                                                "p": [round(x, 4) for x in (al, be, ga, de)]}
    return out


def _at_risk(ctx: P.Ctx, a: dict, sepsis: str) -> None:
    """A Carolina Complete Health sepsis claim without Sepsis-3 support, not yet paid: the money the policy puts at
    risk (dollars_at_risk, never mixed into dollars_delta)."""
    price = a.get("billed_price")
    risk = None if price is None else round(a["pdx_lever"][1] - price, 2)
    a["findings"].append({
        "module": "denials", "type": "coded_unsupported", "record": "facility_claim", "code_from": sepsis,
        "code_to": a["billed_dx"][1][0], "op": None, "direction": "down",
        "condition": "sepsis", "confidence": "medium", "status": "open",
        "summary": f"Carolina Complete Health reviews sepsis under Sepsis-3; this claim's {F.label(sepsis)} has no "
                   "documented organ dysfunction, so the plan is likely to regroup it.",
        "rules": [F.rule("PAYER-CCH-SEPSIS")], "quality": {"points": 0, "measures": []},
        "evidence": [{"kind": "indicator", "label": "SIRS met, SOFA rise under 2 (Simulated)"}],
        "paths": {"final": "claim_hold"}, "planted": "cch_sepsis",
        "created": min(a["discharge"] + dt.timedelta(days=2), V.NOW),
        "dollars": None, "at_risk": risk, "scenario": "if_denied:PAYER-CCH-SEPSIS"})


def P_MULT() -> float:
    from ccc.synth.population_outpatient import PRO_CHARGE_MULT
    return PRO_CHARGE_MULT


def _payer_claim_numbers(ctx: P.Ctx) -> None:
    """The payer's claim control number (CLP07 on its 835) for every claim a payer has adjudicated, paid or denied
    (Simulated): Medicare's 13-digit ICN (region 21 for electronic claims, year, Julian day, batch, sequence), NC
    Medicaid Direct's 17-digit TCN (year, Julian day, sequence), and the other payers' own two-letter prefix, year,
    Julian day and sequence. Each is unique within its payer and day of receipt."""
    seq: dict = {}
    for f in ctx.rows.get("claim", []):
        numbers = np.full(len(f), None, dtype=object)
        idx = np.nonzero(f["status"].isin(["paid", "denied"]).to_numpy())[0]
        received = pd.to_datetime(f["submitted_ts"]).to_numpy()
        for k in idx:
            pid = f["payer_id"].iat[k]
            day = pd.Timestamp(received[k])
            n = seq[(pid, day.date())] = seq.get((pid, day.date()), 0) + 1
            yy, jjj = day.year % 100, day.day_of_year
            if pid == "medicare":
                numbers[k] = f"21{yy:02d}{jjj:03d}{n // 1000:03d}{n % 1000:03d}"
            elif _kind(ctx, pid) == "medicaid_ffs":
                numbers[k] = f"{yy:02d}{jjj:03d}{n:012d}"
            else:
                prefix = re.sub(r"[^a-z]", "", pid.split("-")[-1])[:2].upper()
                numbers[k] = f"{prefix}{yy:02d}{jjj:03d}{n:08d}"
        f["payer_claim_number"] = numbers


def _claim(cid, kind, acct, charge_ids, payer, billed, submitted, status) -> dict:
    return {"claim_id": cid, "kind": kind, "hsp_account_id": acct,
            "charge_ids": json.dumps(charge_ids) if charge_ids else None, "payer_id": payer, "frequency": "1",
            "original_claim_id": None, "billed": round(float(billed), 2), "submitted_ts": submitted, "status": status}


def _remit(cid, ts, paid, carc, rarc, category, payer_drg) -> dict:
    return {"claim_id": cid, "ts": ts, "paid": round(float(paid), 2),
            "carc": json.dumps([{"group": g, "code": c, "amount": round(float(a), 2), "label": CARC.get(c)}
                                for g, c, a in carc]),
            "rarc": json.dumps([{"code": r, "label": RARC.get(r)} for r in rarc]), "denial_category": category,
            "payer_drg": payer_drg}


# An appeal is filed about 20 days after the denial and decided 30 to 45 days later (assumption), so a denial that
# arrived more than 65 days before today was settled before today: appealed and won when the record supports the
# billed coding (overturned), accepted when it doesn't. Newer denials stay open for the agent (E2 drafts the appeals).
APPEAL_SETTLED_DAYS = 65


def _denial_finding(ctx, a, category, removed, paid, price, remit_at, planted, rng):
    """The finding for a clinical validation, DRG validation or medical necessity denial. Returns (ts, amount) of the
    appeal's payment when an older denial was overturned before today, else None."""
    own = {f.get("code_from") for f in a["findings"] if f["type"] in ("coded_unsupported", "sequencing")}
    supported = removed not in own and rng.random() < RT.OVERTURN if category != "medical_necessity" else \
        rng.random() < RT.OVERTURN
    ftype = {"clinical_validation": "coded_unsupported", "drg_validation": "coded_unsupported",
             "medical_necessity": "status"}[category]
    cond = cond_of(removed) if removed else ("patient_status" if category == "medical_necessity" else "drg_validation")
    rules = []
    if planted == "cch_sepsis":
        rules.append(F.rule("PAYER-CCH-SEPSIS"))
    if planted == "bcbsnc_prepay":
        late = a["d"] >= dt.date(2026, 9, 1)
        rules.append(F.cite("payer-bcbsnc-drg-prepayment-review", "2026-09" if late else "2025-11",
                            "policy-bcbsnc-drg-prepay-2026-09" if late else "policy-bcbsnc-drg-prepay-2025-11"))
    what = {"clinical_validation": f"removed {F.label(removed)} on clinical validation" if removed else
            "denied the claim on clinical validation", "drg_validation": f"regrouped the claim without {F.label(removed)}"
            if removed else "disputed the DRG", "medical_necessity": "denied inpatient status as not medically necessary"}
    payer_name = ctx.payers[a["payer_id"]].get("short") or ctx.payers[a["payer_id"]]["name"]
    dollars = None if price is None else round((paid if category != "medical_necessity" else
                                                price * RT.PART_B_RECOVERY) - price, 2)
    settled = (V.NOW - remit_at).days > APPEAL_SETTLED_DAYS
    won = None
    if settled and supported and price is not None:
        won = (remit_at + dt.timedelta(days=rng.uniform(50, APPEAL_SETTLED_DAYS)), price - paid)
    if not settled:
        tail = ("supports the billed coding, so it can be appealed." if supported else
                "doesn't support it, so the denial stands.")
    elif won:
        tail = f"supported the billed coding and the appeal was won on {won[0]:%-d %b %Y}."
    else:
        tail = "didn't support the billed coding and the denial was accepted." if not supported else \
            "supported the billed coding."
    a["findings"].append({
        "module": "denials", "type": ftype, "record": "facility_claim", "code_from": removed, "code_to": None,
        "op": None, "direction": "down", "condition": cond, "confidence": "medium",
        "status": "resolved" if settled else "open",
        "summary": f"{payer_name} {what[category]}; the record {tail}",
        "rules": rules, "quality": {"points": 0, "measures": []},
        "evidence": [{"kind": "remit", "label": f"Denial category {category.replace('_', ' ')}"}],
        "paths": {"final": "appeal" if supported else "accept", "appeal": supported,
                  "overturn_rate": RT.OVERTURN,
                  "outcome": None if not settled else "overturned" if won else "accepted"},
        "created": remit_at + dt.timedelta(days=1), "dollars": dollars, "denial": category, "planted": planted})
    return won


# --- queries, episodes and finding rows ------------------------------------------------------------------------------
def _queries(ctx: P.Ctx, accounts: list[dict], rng: random.Random) -> None:
    rows = []
    qs = [(a, q) for a in accounts for q in a["queries"]]
    ids = ctx.ids("query", len(qs))
    for qid, (a, q) in zip(ids, qs):
        cond = q["condition"] if q["condition"] in QUERY_TEXT else "heart_failure" if q["code"].startswith("I50") else \
            "kidney_injury"
        question, choices = QUERY_TEXT[cond]
        options = choices + ["Other (please specify)", "Clinically undetermined"]
        from ccc.synth.population_inpatient import INDICATORS
        answer = None
        if q["status"] == "answered":
            answer = choices[0] if q["answer"] == "agree" else "Clinically undetermined"
        rows.append({"query_id": qid, "hsp_account_id": a["acct"], "csn": a["csn"], "prov_id": a["attending_id"],
                     "condition": cond, "question": question, "options": json.dumps(options),
                     "indicators": json.dumps([{"text": INDICATORS.get(cond, "Clinical indicators in the record") +
                                                        " (Simulated)", "source": INDICATOR_SOURCE.get(cond, "Chart")}]),
                     "status": q["status"], "sent_ts": q["sent"], "answered_ts": q["answered"], "answer": answer})
    ctx.add("cdi_query", rows)


def _episodes(ctx: P.Ctx, op) -> None:
    rows = [{k: e[k] for k in ("episode_id", "pat_id", "start_date", "edd", "gravida", "para", "prior_cesareans",
                               "status", "first_visit_date", "visits_2026", "visits_2027")} for e in op.episode_rows]
    ctx.add("ob_episode", rows)


def _finding_rows(ctx: P.Ctx, accounts: list[dict], op) -> None:
    specs = []
    for a in accounts:
        for f in a["findings"]:
            f["csn"], f["acct"] = a["csn"], a["acct"]
            if a["open"]:
                f["dollars"] = None
            specs.append(f)
    specs += op.findings
    ids = ctx.ids("finding", len(specs))
    ctx.add("finding", F.rows(specs, ids))
    ctx.realized["finding_specs"] = len(specs)
    ctx.realized["accounts"] = accounts
    ctx.realized["specs"] = specs


# --- realized rates -------------------------------------------------------------------------------------------------
CODE_TYPES = {"documented_not_coded", "coded_unsupported", "too_vague", "sequencing", "invalid_for_date",
              "invalid_for_setting", "edit_failure", "level", "hcc_gap"}


def _code_accuracy(ctx: P.Ctx) -> tuple[int, int]:
    """(code-changing findings, billed codes). Codes: diagnoses and procedures on facility accounts, CPT and HCPCS
    lines, and one facility level per emergency visit. Findings: the coding baseline's code changes; payer denials,
    POA flags, record mismatches, queries, status and the 2027 maternity billing changes aren't code errors."""
    def n(table):
        return sum(len(f) for f in ctx.rows.get(table, []))

    enc = ctx.rows.get("encounter", [])
    ed = sum(int((f["setting"] == "emergency").sum()) for f in enc if "setting" in f)
    codes = n("account_dx") + n("account_px") + n("pro_charge") + ed
    wrong = 0
    for f in ctx.rows.get("finding", []):
        if not len(f):
            continue
        horizon = f["paths"].astype(str).str.contains("horizon", regex=False) if "paths" in f else False
        m = f["type"].isin(CODE_TYPES) & (f["module"] != "denials") & ~horizon
        wrong += int(m.sum())
    return wrong, codes


def realized_rates(ctx: P.Ctx) -> list[dict]:
    R = ctx.realized
    accounts = R.get("accounts", [])
    nd = [a for a in accounts if a["setting"] == "inpatient" and not a["open"] and a.get("billed_drg")]
    changed = [a for a in nd if a.get("rec_drg") and a["rec_drg"] != a["billed_drg"]]

    def higher(a) -> bool:
        if a.get("final_weight") is not None and a.get("billed_weight") is not None:
            return a["final_weight"] > a["billed_weight"]
        return (a.get("final_price") or 0) > (a.get("billed_reprice") or 0)

    up = sum(1 for a in changed if higher(a))
    poa = R.get("poa", {"n": 0, "over": 0, "under": 0})
    st = R.get("status", {})
    ed = R.get("ed_level", {})
    lv = R.get("pro_level", {})
    ed_base = [v for (key, _), v in ed.items() if key == "base"]
    ed_n, ed_down, ed_up = (sum(v[i] for v in ed_base) for i in range(3))
    em_n, em_down, em_up = (sum(v[i] for v in lv.values()) for i in range(3))
    den = R.get("denials", {})
    cats = den.get("ip_categories", {})
    ncat = sum(cats.values()) or 1
    realized = {
        "code_accuracy": None,
        "ip_drg_change": (len(changed), len(nd)),
        "ip_drg_up_share": (up, len(changed)),
        "ed_level_error": (ed_down + ed_up, ed_n),
        "em_level_error": (em_down + em_up, em_n),
        "level_down_share": (ed_down + em_down, ed_down + ed_up + em_down + em_up),
        "poa_over": (poa["over"], poa["n"]), "poa_under": (poa["under"], poa["n"]),
        "status_short_stay": (st.get("0-1", [0, 0])[1], st.get("0-1", [0, 0])[0]),
        "sepsis3_unsupported": (R.get("sepsis3", [0, 0])[1], R.get("sepsis3", [0, 0])[0]),
        "denial_cv_share": (cats.get("clinical_validation", 0), ncat),
        "denial_medicare_ip": (den.get(("ip", "medicare"), [0, 0])[1], den.get(("ip", "medicare"), [0, 0])[0]),
        "denial_ma_ip": (den.get(("ip", "medicare_advantage"), [0, 0])[1], den.get(("ip", "medicare_advantage"), [0, 0])[0]),
        "pph_not_coded": (R.get("pph", [0, 0])[1], R.get("pph", [0, 0])[0]),
        "problem_list_missing": (R.get("problem_list", [0, 0])[1], R.get("problem_list", [0, 0])[0]),
        "birth_cert_transfusion": (R.get("bc", [0, 0])[1], R.get("bc", [0, 0])[0]),
        "cdi_query_rate": (R.get("cdi", [0, 0])[1], R.get("cdi", [0, 0])[0]),
    }
    wrong, codes = _code_accuracy(ctx)
    realized["code_accuracy"] = (codes - wrong, codes)
    rows = []
    for rate in RT.RATES:
        num, den_ = realized.get(rate["rate_id"], (0, 0))
        val = (num / den_) if den_ else None
        rows.append({"rate_id": rate["rate_id"], "module": rate["module"], "type": rate["type"], "label": rate["label"],
                     "target": rate["target"], "realized": None if val is None else round(val, 6),
                     "tolerance": rate["tolerance"], "numerator": float(num), "denominator": float(den_),
                     "unit": rate["unit"], "basis": rate["basis"],
                     "source": json.dumps({**rate["source"], "how": rate.get("how")})})
    ctx.add("pop_rate", rows)
    return rows
