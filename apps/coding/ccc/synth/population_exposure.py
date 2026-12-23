"""The payer-audit lens: what Medicare audit rates would put at risk on review (Simulated).

CERT's improper-payment rates and OIG's audit findings come from Medicare claims sampled or chosen for review, so the
population never draws its findings at them (population_rates.py). Here they are applied to this system's own Medicare
claims as an expected exposure: each rate times the dollars a reviewer would take back when it finds the error, summed
by module, rate, hospital and month into pop_exposure. Medicare means fee-for-service Medicare, except the high-risk
diagnosis codes, which OIG audits in Medicare Advantage.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict

import numpy as np
import pandas as pd

from ccc.synth import population as P
from ccc.synth import population_library as L
from ccc.synth import population_rates as RT

AUDIT = {a["rate_id"]: a for a in RT.AUDIT}
LENS = "Medicare audit rate"


def _month(d) -> dt.date:
    d = d.date() if isinstance(d, dt.datetime) else d
    return d.replace(day=1)


def compute(ctx: P.Ctx, accounts: list[dict], charges: pd.DataFrame, grp, factors: dict) -> None:
    acc: dict = defaultdict(lambda: [0, 0.0])

    def add(rid: str, hid: str, d, dollars: float, n: int = 1) -> None:
        k = (AUDIT[rid]["module"], rid, hid, _month(d))
        acc[k][0] += n
        acc[k][1] += dollars

    # Medicare inpatient claims: short-stay status, IPPS upcoding and severe malnutrition.
    e43 = []
    for a in accounts:
        if a["setting"] != "inpatient" or a["open"] or a["payer_id"] != "medicare" or a.get("billed_price") is None:
            continue
        price, hid, d, los = a["billed_price"], a["hospital_id"], a["d"], a["los"]
        key = "0-1" if los <= 1 else str(los) if los <= 5 else "6+"
        add("cert_status", hid, d, RT.STATUS_BY_LOS[key] * RT.MEDICAL_NECESSITY_SHARE * price * (1 - RT.PART_B_RECOVERY))
        add("cert_ipps_upcoding", hid, d, RT.IP_DOWN_DOLLARS * price)
        if any(c == "E43" for c, _ in a["billed_dx"][1:]):
            e43.append(a)
    if e43:
        keys = [grp.key(a, [x for x in a["billed_dx"] if x[0] != "E43"], a["px_list"]) for a in e43]
        grp.run(set(keys))
        frame = pd.DataFrame([{"hospital_id": a["hospital_id"], "payer_id": a["payer_id"], "discharge_date": a["d"],
                               "drg": grp[k][0]} for a, k in zip(e43, keys)])
        for a, p2 in zip(e43, ctx.pricer.price_accounts(frame, "reproduce")["price"]):
            lost = a["billed_price"] - p2 if p2 is not None and p2 < a["billed_price"] else 0.0
            add("oig_malnutrition", a["hospital_id"], a["d"], RT.MALNUTRITION_UNSUPPORTED * lost)

    # Medicare E/M and emergency levels: CERT's one-level rate by code times the fee difference to the level below.
    from ccc.synth.population_outpatient import ONE_DOWN
    rates = {**{c: ("cert_em_level", r) for c, r in RT.PRO_LEVEL_DOWN.items() if c in ONE_DOWN},
             **{c: ("cert_ed_level", r) for c, r in RT.ED_LEVEL_DOWN.items() if c in ONE_DOWN}}
    m = charges[(charges["payer_id"] == "medicare") & charges["code"].isin(list(rates))].copy()
    if len(m):
        m["month"] = [_month(d) for d in m["dos"]]
        m["year"] = [d.year for d in m["dos"]]
        m["setting"] = np.where(m["setting"] == "clinic", "clinic", "facility") if "setting" in m else "facility"
        g = m.groupby(["hospital_id", "code", "state", "month", "year", "setting"]).size().reset_index(name="n")
        uniq = g[["code", "state", "year", "setting"]].drop_duplicates()
        rows = []
        for code, state, year, setting in uniq.itertuples(index=False, name=None):
            for c in (code, ONE_DOWN[code]):
                rows.append({"code": c, "dos": dt.date(year, 1, 1), "state": state, "payer_id": "medicare", "units": 1,
                             "setting": setting})
        fees = ctx.pricer.price_charges(pd.DataFrame(rows))
        fee = {(r["code"], r["state"], r["dos"].year, r["setting"]): f for r, f in zip(rows, fees)}
        for hid, code, state, month, year, setting, n in g.itertuples(index=False, name=None):
            hi, lo = fee.get((code, state, year, setting)), fee.get((ONE_DOWN[code], state, year, setting))
            if hi is None or lo is None or pd.isna(hi) or pd.isna(lo):
                continue
            rid, rate = rates[code]
            add(rid, hid, month, rate * (hi - lo) * n, int(n))

    # High-risk diagnosis codes on Medicare Advantage visits: OIG's unsupported rate times the code's yearly risk
    # adjustment value (RADV exposure, not claim dollars: the denials page leaves it out of its claim total).
    for hid, pid, code, d in ctx.realized.get("hcc_hr_billed", []):
        if not pid.startswith("ma-"):
            continue
        vid = "hcc-v28-py2027" if d >= dt.date(2026, 1, 1) else "hcc-v28-py2026"
        val = factors.get((vid, code), 0.0) - factors.get((vid, L.HCC_HIGH_RISK[code]), 0.0)
        add("oig_hcc_high_risk", hid, d,
            RT.HCC_HIGH_RISK_UNSUPPORTED * max(val, 0.0) * RT.RISK_DOLLARS_PER_POINT[vid])

    # Medicare arthroscopy pairs billed with modifier 59: OIG's unsupported rate times what the bundled line adds to
    # the claim under the multiple endoscopy rule.
    for hid, pid, d, st in ctx.realized.get("mod59_billed", []):
        if pid == "medicare":
            added = -ctx.pricer.removal(["29881", "29877"], "29877", pid, d, st, True)
            add("oig_modifier59", hid, d, RT.MODIFIER59_UNSUPPORTED * added)

    out = []
    for (module, rid, hid, month), (n, dollars) in sorted(acc.items()):
        a = AUDIT[rid]
        out.append({"module": module, "rate_id": rid, "hospital_id": hid, "month": month, "claims": n,
                    "amount": round(dollars, 2), "label": a["label"], "lens": LENS,
                    "source": json.dumps({**a["source"], "how": a["how"], "applies": a["applies"]})})
    ctx.add("pop_exposure", out)
