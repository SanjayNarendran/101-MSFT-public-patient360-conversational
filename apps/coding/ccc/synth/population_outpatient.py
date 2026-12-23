"""Emergency visits, observation stays, outpatient surgery, clinic visits and the maternity episodes still open on
1 January 2027: encounters, outpatient accounts, professional charges and their findings.

Emergency and clinic volumes run to hundreds of thousands, so their rows are drawn as numpy arrays; findings, which
touch a few percent of them, are built one at a time. Dollars for professional level and edit findings are set by
population_finance from the physician fee schedule, and facility levels from their APC payments (ccc.drg.pricing);
an uncertain diagnosis doesn't change the APC, so those findings carry no dollars.
"""
from __future__ import annotations

import datetime as dt
import random
from collections import Counter

import numpy as np
import pandas as pd

from ccc.synth import population as P
from ccc.synth import population_findings as F
from ccc.synth import population_library as L
from ccc.synth import population_rates as RT
from ccc.synth import population_sources as S
from ccc.synth import population_volumes as V
from ccc.synth.population_inpatient import cm_version, fy

DRIFT_FROM = dt.date(2026, 5, 1)
ED_LEVELS = ["99281", "99282", "99283", "99284", "99285"]
OFFICE_EST = ["99212", "99213", "99214", "99215"]
OFFICE_NEW = [("99202", 5), ("99203", 40), ("99204", 45), ("99205", 10)]   # assumption
FACILITY_CHARGE = {"99281": 420.0, "99282": 780.0, "99283": 1450.0, "99284": 2380.0, "99285": 3620.0}  # Simulated
PRO_CHARGE_MULT = 2.6   # charges are this times the Medicare fee schedule amount (Simulated chargemaster)
ONE_DOWN = {"99285": "99284", "99284": "99283", "99283": "99282", "99282": "99281", "99215": "99214", "99214": "99213",
            "99213": "99212", "99212": "99211", "99205": "99204", "99204": "99203", "99203": "99202", "99223": "99222", "99222": "99221",
            "99233": "99232", "99232": "99231", "99239": "99238"}
ONE_UP = {v: k for k, v in ONE_DOWN.items()}
# Modifiers on the prenatal E/M visits that replace a global maternity code, from each payer's 2027 policy in the
# registry: NC Medicaid and Blue Cross NC (E/M with TH from 1 September 2026) and UnitedHealthcare (E/M with TH);
# Aetna and Cigna list none.
MATERNITY_MODIFIERS = {"nc": ["TH"], "bcbsnc": ["TH"], "uhc": ["TH"], "aetna": [], "cigna": []}
# Payers that bill a split episode's antepartum care as a package: 59425 for 4 to 6 visits, 59426 for 7 or more, and
# E/M visits for 1 to 3. The others bill each visit by its date as an E/M visit.
ANTEPARTUM_PACKAGE = {"uhc", "cigna"}


def maternity_lines(key: str, visits: list[dt.date]) -> list[dict]:
    """The service lines that replace the global code for an episode's 2026 prenatal visits, one per service:
    {code, modifiers, units, dos}."""
    mods = MATERNITY_MODIFIERS[key]
    if key in ANTEPARTUM_PACKAGE and len(visits) >= 4:
        code = "59426" if len(visits) >= 7 else "59425"
        return [{"code": code, "modifiers": [], "units": 1, "dos": visits[-1].isoformat()}]
    return [{"code": "99213", "modifiers": list(mods), "units": 1, "dos": d.isoformat()} for d in visits]


def prenatal_dates(first: dt.date, edd: dt.date, n: int) -> list[dt.date]:
    """n prenatal visit dates in 2026, evenly spaced from the first visit to the end of the year (or the due date)."""
    end = min(dt.date(2026, 12, 31), edd - dt.timedelta(days=1))
    span = max((end - first).days, 0)
    return [first + dt.timedelta(days=round(i * span / max(n - 1, 1))) for i in range(n)]


def level_plan(counts: dict, rate: float, down_share: float) -> dict[str, tuple[float, float]]:
    """(chance lower, chance higher) for each level, so a visit's level is wrong at `rate` and the errors split
    `down_share` overcoded over this mix. A level with none above it (99285, 99215, 99223) can only be overcoded and
    one with none below only undercoded, so the middle levels take the direction that keeps the split."""
    only_down = sum(n for lv, n in counts.items() if lv in ONE_DOWN and lv not in ONE_UP)
    only_up = sum(n for lv, n in counts.items() if lv in ONE_UP and lv not in ONE_DOWN)
    both = sum(n for lv, n in counts.items() if lv in ONE_UP and lv in ONE_DOWN)
    total = only_down + only_up + both
    d = min(1.0, max(0.0, (down_share * total - only_down) / both)) if both else 0.5
    plan = {}
    for lv in counts:
        dn, up = lv in ONE_DOWN, lv in ONE_UP
        plan[lv] = (rate if dn and not up else rate * d if dn else 0.0,
                    rate if up and not dn else rate * (1 - d) if up else 0.0)
    return plan


def _share(d: dict) -> tuple[list[str], np.ndarray]:
    keys = list(d)
    w = np.array([d[k] for k in keys], dtype=float)
    return keys, w / w.sum()


def _payers_vec(rng: np.random.Generator, state: str, n: int, mix: dict) -> tuple[np.ndarray, np.ndarray]:
    """Payer ids and ages for n visits from a payer-group mix (HCUP shares) and the state's splits."""
    groups, p = _share(mix)
    g = rng.choice(len(groups), size=n, p=p)
    age = np.where(np.array(groups)[g] == "medicare",
                   np.where(rng.random(n) < 0.9, rng.normal(76, 7, n), rng.normal(50, 9, n)),
                   rng.normal(41, 13, n))
    age = np.clip(np.round(age), 18, 99).astype(int)
    payer = np.empty(n, dtype=object)
    names = np.array(groups)[g]
    med = names == "medicare"
    ma = med & (rng.random(n) < S.MA_PENETRATION.get(state, 0.55))
    ids, w = _share(dict(P.MA_PLANS))
    payer[ma] = rng.choice(ids, size=int(ma.sum()), p=w)
    payer[med & ~ma] = "medicare"
    mcd = names == "medicaid"
    if state == "NC":
        ids, w = _share(dict(P.NC_MEDICAID))
        payer[mcd] = rng.choice(ids, size=int(mcd.sum()), p=w)
    else:
        payer[mcd] = "sc-medicaid"
    prv = names == "private"
    ids, w = _share(dict(P.COMMERCIAL.get(state, P.COMMERCIAL["NC"])))
    payer[prv] = rng.choice(ids, size=int(prv.sum()), p=w)
    payer[names == "self_pay"] = "self-pay"
    return payer, age


def _pick_vec(rng: np.random.Generator, pool: list[tuple], n: int) -> np.ndarray:
    items = [c for c, w in pool if w > 0]
    w = np.array([w for c, w in pool if w > 0], dtype=float)
    out = np.empty(n, dtype=object)
    out[:] = np.array(items, dtype=object)[rng.choice(len(items), size=n, p=w / w.sum())]
    return out


class Outpatient:
    def __init__(self, ctx: P.Ctx):
        self.ctx = ctx
        self.np = np.random.default_rng(ctx.seed + 23)
        self.r = ctx.rng("outpatient")
        self.enc: list[pd.DataFrame] = []
        self.accts: list[pd.DataFrame] = []
        self.dx: list[pd.DataFrame] = []
        self.charges: list[pd.DataFrame] = []
        self.findings: list[dict] = []
        self.obs_status: list[dict] = []
        self.episode_rows: list[dict] = []

    def _people(self, hid: str, ages, sexes, payers, refs) -> list[str]:
        people = [{"age": int(a), "sex": s, "payer_id": p, "hospital_id": hid, "ref": d}
                  for a, s, p, d in zip(ages, sexes, payers, refs)]
        return P.make_patients(self.ctx, self.r, people)

    def _finding(self, **kw) -> dict:
        kw.setdefault("status", "open")
        kw.setdefault("confidence", "medium")
        self.findings.append(kw)
        return kw

    # --- emergency ------------------------------------------------------------------------------------------------
    def emergency(self) -> None:
        ctx, rng = self.ctx, self.np
        lv_keys, lv_p = _share(S.ED_LEVEL_SERVICES)
        for p in ctx.plan["hospitals"]:
            n = ctx.count(p["emergency_annual"])
            if not n:
                continue
            hid, state = p["hospital_id"], p["state"]
            ctx.realized.setdefault("volumes", {})[(hid, "emergency")] = n
            days = P.pick_days(rng, n, "ed")
            arrive = np.array([P.at(d, h) for d, h in zip(days, np.clip(rng.normal(14.5, 5.0, n), 0, 23.9))])
            leave = arrive + np.array([dt.timedelta(hours=h) for h in rng.uniform(1.8, 7.5, n)])
            payer, age = _payers_vec(rng, state, n, S.ED_PAYER_SHARE)
            sex = np.where(rng.random(n) < 0.55, "F", "M")
            pats = self._people(hid, age, sex, payer, days)
            csn = ctx.ids("csn", n)
            acct = ctx.ids("acct", n)
            level = np.array(lv_keys, dtype=object)[rng.choice(len(lv_keys), size=n, p=lv_p)]
            if hid == "huntersville":
                drift = np.array([d >= DRIFT_FROM for d in days]) & (level != "99285") & (
                    rng.random(n) < RT.EVENT["drift_huntersville_level5"] / (1 - lv_p[-1]))
                level[drift] = "99285"
            pdx = _pick_vec(rng, L.ED_DX, n)
            sec1 = _pick_vec(rng, L.ED_SECONDARY, n)
            sec2 = _pick_vec(rng, L.ED_SECONDARY, n)
            docs = [ctx.staff.pick(self.r, hid, "emergency physician") for _ in range(n)]
            self.enc.append(pd.DataFrame({
                "csn": csn, "pat_id": pats, "hospital_id": hid, "setting": "emergency", "template": "emergency",
                "service_line": "Emergency Medicine", "admit_ts": arrive, "discharge_ts": leave, "attending_id": docs,
                "payer_id": payer, "hsp_account_id": acct, "mother_csn": None, "episode_id": None,
                "chart_level": False, "case_id": None, "status": "discharged", "state": state, "kind": "ed"}))
            charges = np.array([FACILITY_CHARGE[x] for x in level]) * rng.uniform(0.9, 1.25, n)
            self.accts.append(pd.DataFrame({
                "hsp_account_id": acct, "pat_id": pats, "hospital_id": hid, "payer_id": payer,
                "account_class": "outpatient", "admit_date": days, "discharge_date": [x.date() for x in leave],
                "total_charges": np.round(charges, 2), "csn": csn, "kind": "ed",
                "lines": [((str(x), 1),) for x in level]}))
            vid = np.array([cm_version(x.date()) for x in leave], dtype=object)   # by discharge date
            billed_pdx = pdx.copy()
            # Uncertain diagnoses coded as if confirmed (invalid in the outpatient setting).
            unc = rng.random(n) < RT.EVENT["ed_uncertain"]
            unc_codes = [c for c in L.UNCERTAIN if c in ("J189", "N390", "I214", "G459", "A419")]
            for k in np.nonzero(unc)[0]:
                c = self.r.choice(unc_codes)
                billed_pdx[k] = c
                pdx[k] = L.UNCERTAIN[c][0]
                d = leave[k].date()   # the discharge date, as for the account's codes
                self._finding(csn=csn[k], acct=acct[k], module="emergency", type="invalid_for_setting",
                              record="facility_claim", code_from=c, code_to=pdx[k], op=None, direction="down",
                              condition="uncertain_diagnosis", confidence="high",
                              summary=f"The provider wrote a possible diagnosis; in the emergency setting the "
                                      f"symptoms are coded, so {F.label(c)} becomes {F.label(pdx[k])}.",
                              rules=[F.rule("GL-UNCERTAIN-OUTPATIENT", fy(d)), F.code_set(cm_version(d))],
                              quality={"points": 0, "measures": []},
                              evidence=[{"kind": "note", "label": "Emergency note: 'suspected' or 'rule out' (Simulated)"}],
                              paths={"final": "coding_change", "inpatient_rule": "GL-UNCERTAIN-INPATIENT"},
                              created=leave[k] + dt.timedelta(days=1), dollars=None)
            for line, col in ((1, billed_pdx), (2, sec1), (3, sec2)):
                m = np.array([c is not None for c in col])
                if line > 1:
                    m &= np.array([c != b for c, b in zip(col, billed_pdx)])
                    if line == 3:
                        m &= np.array([c != s for c, s in zip(col, sec1)])
                self.dx.append(pd.DataFrame({"hsp_account_id": np.array(acct, dtype=object)[m], "line": line,
                                             "code": col[m], "poa": None, "version_id": vid[m], "source": "final"}))
            dxl = [[c for c in (a, b, e) if c] for a, b, e in zip(billed_pdx, sec1, sec2)]
            self.charges.append(pd.DataFrame({
                "csn": csn, "prov_id": docs, "dos": days, "code": level, "modifiers": [[] for _ in range(n)],
                "units": 1, "dx": [list(dict.fromkeys(x))[:4] for x in dxl], "state": state, "payer_id": payer,
                "setting": "emergency", "hospital_id": hid}))
            # Levels the decision making supports at another level, both ways, and the planted drift at Huntersville,
            # where overcoding rises with the level-5 share.
            mix = Counter(str(x) for x in level)
            plan = level_plan(mix, RT.EVENT["ed_level_error"], RT.EVENT["ed_level_down_share"])
            fac_plan = level_plan(mix, 1.0, 0.5)   # facility levels off the guideline split about evenly too
            u = rng.random(n)
            st = ctx.realized.setdefault("ed_level", {})
            for k in range(n):
                lvl = level[k]
                p_down, p_up = plan.get(lvl, (0.0, 0.0))
                drift = hid == "huntersville" and days[k] >= DRIFT_FROM
                if drift:
                    p_down *= RT.EVENT["drift_huntersville_factor"]
                row = st.setdefault(("drift" if drift else "base", lvl), [0, 0, 0])
                row[0] += 1
                if u[k] < p_down:
                    row[1] += 1
                    self._level(csn[k], acct[k], lvl, ONE_DOWN[lvl], days[k], leave[k], payer[k], state, "emergency",
                                "down")
                elif u[k] < p_down + p_up:
                    row[2] += 1
                    self._level(csn[k], acct[k], lvl, ONE_UP[lvl], days[k], leave[k], payer[k], state, "emergency",
                                "up")
                elif u[k] > 0.5 and u[k] < 0.5 + RT.EVENT["ed_facility_level"]:
                    f_down, f_up = fac_plan[lvl]
                    coin = (u[k] - 0.5) / RT.EVENT["ed_facility_level"]
                    to = ONE_DOWN[lvl] if coin < f_down / (f_down + f_up) else ONE_UP[lvl]
                    f = self._finding(csn=csn[k], acct=acct[k], module="emergency", type="level", record="facility_claim",
                                  code_from=lvl, code_to=to, op=None, direction="down" if to < lvl else "up",
                                  condition="ed_facility_level", confidence="medium",
                                  summary=f"The hospital's facility guideline points to level {to[-1]}; the facility "
                                          f"claim has level {lvl[-1]}.",
                                  rules=[F.cite("ED facility level guideline", "2026", None,
                                                "Hospital facility level guideline under CMS's 11 principles "
                                                "(Claims Processing Manual ch. 4)")],
                                  quality={"points": 0, "measures": []},
                                  evidence=[{"kind": "orders", "label": "Interventions counted by the guideline (Simulated)"}],
                                  paths={"final": "charge_correction", "priced": "APC payment at each level (OPPS)"},
                                  created=leave[k] + dt.timedelta(days=1), dollars=None)
                    f["opps"] = {"hospital_id": hid, "payer_id": payer[k], "dos": leave[k].date(), "from": lvl,
                                 "to": to}

    def _level(self, csn, acct, code_from, code_to, dos, created, payer, state, module, direction, record="pro_claim",
               policy=None):
        year = (dos.date() if isinstance(dos, dt.datetime) else dos).year
        rules = [F.em_mdm("ed" if module == "emergency" else "office", year)]
        if policy:
            rules.append(F.rule(policy))
        word = "supports" if direction == "down" else "supports a higher level,"
        setting = "emergency" if module == "emergency" else "clinic"   # clinic visits are office visits (non-facility)
        return self._finding(csn=csn, acct=acct, module=module, type="level", record=record, code_from=code_from,
                             code_to=code_to, op=None, direction=direction, condition="em_level", confidence="medium",
                             summary=(f"The documented decision making supports {code_to}; {code_from} was billed."
                                      if direction == "down" else
                                      f"The documented decision making {word} {code_to}; {code_from} was billed."),
                             rules=rules, quality={"points": 0, "measures": []},
                             evidence=[{"kind": "note", "label": "Problems, data and risk elements (Simulated)"}],
                             paths={"final": "charge_correction"},
                             created=created + dt.timedelta(days=1) if isinstance(created, dt.datetime) else
                             P.at(created, 18), price={"from": code_from, "to": code_to, "dos": dos, "state": state,
                                                       "payer_id": payer, "setting": setting})

    # --- observation ----------------------------------------------------------------------------------------------
    def observation(self) -> None:
        ctx, r = self.ctx, self.r
        for p in ctx.plan["hospitals"]:
            n = ctx.count(p["observation_annual"])
            if not n:
                continue
            hid, state = p["hospital_id"], p["state"]
            ctx.realized.setdefault("volumes", {})[(hid, "observation")] = n
            days = P.pick_days(self.np, n, "discharge")
            rows, accts, dxr, chg, people = [], [], [], [], []
            csn, acct = ctx.ids("csn", n), ctx.ids("acct", n)
            for k in range(n):
                age = int(min(99, max(18, r.gauss(64, 16))))
                payer = P.payer_for(r, state, age)
                people.append({"age": age, "sex": "F" if r.random() < 0.55 else "M", "payer_id": payer,
                               "hospital_id": hid, "ref": days[k]})
            pats = P.make_patients(ctx, r, people)
            for k in range(n):
                d = days[k]
                hours = r.uniform(10, 46)
                leave = P.at(d, r.gauss(14, 2.5))
                arrive = leave - dt.timedelta(hours=hours)
                midnights = (leave.date() - arrive.date()).days
                doc = ctx.staff.pick(r, hid, "hospitalist")
                pdx = P.weighted(r, L.OBS_DX)[0]
                sec = [c for c in P.weighted(r, L.NONCC, r.randint(1, 4))]
                billed = pdx
                if pdx in L.UNCERTAIN and r.random() < 0.3:
                    sym = L.UNCERTAIN[pdx][0]
                    self._finding(csn=csn[k], acct=acct[k], module="emergency", type="invalid_for_setting",
                                  record="facility_claim", code_from=pdx, code_to=sym, op=None, direction="down",
                                  condition="uncertain_diagnosis", confidence="high",
                                  summary=f"Observation is an outpatient setting, so a possible {F.label(pdx)} is coded "
                                          f"as its symptoms ({F.label(sym)}).",
                                  rules=[F.rule("GL-UNCERTAIN-OUTPATIENT", fy(d)), F.code_set(cm_version(d))],
                                  quality={"points": 0, "measures": []},
                                  evidence=[{"kind": "note", "label": "Observation note: 'suspected' (Simulated)"}],
                                  paths={"final": "coding_change"}, created=leave + dt.timedelta(days=1), dollars=None)
                    pdx = sym
                codes = list(dict.fromkeys([billed] + sec))
                rows.append({"csn": csn[k], "pat_id": pats[k], "hospital_id": hid, "setting": "observation",
                             "template": "generic", "service_line": "Hospital Medicine", "admit_ts": arrive,
                             "discharge_ts": leave, "attending_id": doc, "payer_id": people[k]["payer_id"],
                             "hsp_account_id": acct[k], "mother_csn": None, "episode_id": None, "chart_level": False,
                             "case_id": None, "status": "discharged", "state": state, "kind": "obs"})
                accts.append({"hsp_account_id": acct[k], "pat_id": pats[k], "hospital_id": hid,
                              "payer_id": people[k]["payer_id"], "account_class": "outpatient",
                              "admit_date": arrive.date(), "discharge_date": d,
                              "total_charges": round(r.uniform(6500, 14500), 2), "csn": csn[k], "kind": "obs",
                              # The emergency visit that started the stay and its hours of observation (OPPS APC 8011).
                              "lines": (("99285" if hours > 24 else "99284", 1), ("G0378", int(round(hours))))})
                for i, c in enumerate(codes):
                    dxr.append({"hsp_account_id": acct[k], "line": i + 1, "code": c, "poa": None,
                                "version_id": cm_version(d), "source": "final"})
                lvl = "99223" if r.random() < 0.55 else "99222"
                chg.append({"csn": csn[k], "prov_id": doc, "dos": arrive.date(), "code": lvl, "modifiers": [],
                            "units": 1, "dx": codes[:4], "state": state, "payer_id": people[k]["payer_id"],
                            "setting": "observation", "hospital_id": hid})
                chg.append({"csn": csn[k], "prov_id": doc, "dos": d, "code": "99238" if r.random() < 0.7 else "99239",
                            "modifiers": [], "units": 1, "dx": codes[:4], "state": state,
                            "payer_id": people[k]["payer_id"], "setting": "observation", "hospital_id": hid})
                if midnights >= 2:
                    st = ctx.realized.setdefault("obs2", [0, 0])
                    st[0] += 1
                    if r.random() < RT.EVENT["obs_should_be_inpatient"]:
                        st[1] += 1
                        f = self._finding(csn=csn[k], acct=acct[k], module="status", type="status",
                                          record="facility_claim", code_from=None, code_to=None, op=None,
                                          direction="up", condition="patient_status", confidence="medium",
                                          summary=f"The stay crossed {midnights} midnights and the physician expected "
                                                  "it to; it meets the two-midnight benchmark for inpatient status.",
                                          rules=[F.two_midnight("Two-midnight rule, 42 CFR 412.3")],
                                          quality={"points": 0, "measures": []},
                                          evidence=[{"kind": "account", "label": f"{hours:.0f} hours, {midnights} "
                                                                                 "midnights"}],
                                          paths={"final": "status_change"}, created=leave + dt.timedelta(days=1))
                        self.obs_status.append({"finding": f, "hospital_id": hid, "payer_id": people[k]["payer_id"],
                                                "d": d, "pdx": billed, "sdx": sec, "sex": people[k]["sex"],
                                                "lines": accts[-1]["lines"]})
            self.enc.append(pd.DataFrame(rows))
            self.accts.append(pd.DataFrame(accts))
            self.dx.append(pd.DataFrame(dxr))
            self.charges.append(pd.DataFrame(chg))

    # --- outpatient surgery ---------------------------------------------------------------------------------------
    def surgery(self) -> None:
        ctx, r = self.ctx, self.r
        kinds = [(s, s["weight"]) for s in L.OP_SURGERY]
        for p in ctx.plan["hospitals"]:
            n = ctx.count(p["outpatient_surgery_annual"])
            if not n:
                continue
            hid, state = p["hospital_id"], p["state"]
            ctx.realized.setdefault("volumes", {})[(hid, "outpatient_surgery")] = n
            days = P.pick_days(self.np, n, "weekday")
            csn, acct = ctx.ids("csn", n), ctx.ids("acct", n)
            specs, people = [], []
            for k in range(n):
                sk = P.weighted(r, kinds)[0]
                mean = {"knee_arthroscopy": 52, "colonoscopy": 61}.get(sk["key"], 66)
                age = int(min(92, max(18, r.gauss(mean, 11))))
                payer = P.payer_for(r, state, age)
                specs.append(sk)
                people.append({"age": age, "sex": "F" if r.random() < 0.52 else "M", "payer_id": payer,
                               "hospital_id": hid, "ref": days[k]})
            pats = P.make_patients(ctx, r, people)
            rows, accts, dxr, chg = [], [], [], []
            for k in range(n):
                sk, d, payer = specs[k], days[k], people[k]["payer_id"]
                start = P.at(d, r.uniform(6.5, 14))
                end = start + dt.timedelta(hours=r.uniform(2.5, 6))
                role = "orthopedist" if sk["key"] == "knee_arthroscopy" else "surgeon"
                doc = ctx.staff.pick(r, hid, role, ("surgeon", "orthopedist"))
                dx = P.weighted(r, sk["dx"])[0]
                codes = [dx] + [c for c in P.weighted(r, L.NONCC, r.randint(0, 2))]
                codes = list(dict.fromkeys(codes))
                rows.append({"csn": csn[k], "pat_id": pats[k], "hospital_id": hid, "setting": "outpatient_surgery",
                             "template": "surgery", "service_line": sk["service_line"], "admit_ts": start,
                             "discharge_ts": end, "attending_id": doc, "payer_id": payer, "hsp_account_id": acct[k],
                             "mother_csn": None, "episode_id": None, "chart_level": False, "case_id": None,
                             "status": "discharged", "state": state, "kind": sk["key"]})
                accts.append({"hsp_account_id": acct[k], "pat_id": pats[k], "hospital_id": hid, "payer_id": payer,
                              "account_class": "outpatient", "admit_date": d, "discharge_date": d,
                              "total_charges": round(r.uniform(4200, 16500), 2), "csn": csn[k], "kind": sk["key"]})
                for i, c in enumerate(codes):
                    dxr.append({"hsp_account_id": acct[k], "line": i + 1, "code": c, "poa": None,
                                "version_id": cm_version(d), "source": "final"})
                if not sk["codes"]:
                    continue
                if sk["key"] == "knee_arthroscopy":
                    pair = r.random() < RT.EVENT["arthroscopy_pair"]
                    procs = ["29881", "29877"] if pair else [r.choice(["29881", "29881", "29881", "29880"])]
                else:
                    procs = [P.weighted(r, sk["codes"])[0][0]]
                accts[-1]["lines"] = tuple((c, 1) for c in procs)
                side = "RT" if dx.endswith(("1", "1A")) else "LT"
                for j, code in enumerate(procs):
                    mods = [side] if sk["key"] == "knee_arthroscopy" else []
                    if code == "29877" and j > 0:
                        mods = ["59", side]
                    chg.append({"csn": csn[k], "prov_id": doc, "dos": d, "code": code, "modifiers": mods, "units": 1,
                                "dx": codes[:4], "state": state, "payer_id": payer, "setting": "outpatient_surgery",
                                "hospital_id": hid})
                if sk["anesthesia"]:
                    chg.append({"csn": csn[k], "prov_id": ctx.staff.pick(r, hid, "anesthesiologist"), "dos": d,
                                "code": sk["anesthesia"], "modifiers": [], "units": 1, "dx": codes[:4], "state": state,
                                "payer_id": payer, "setting": "outpatient_surgery", "hospital_id": hid})
                if len(procs) > 1:
                    st = ctx.realized.setdefault("mod59", [0, 0])
                    st[0] += 1
                    ctx.realized.setdefault("mod59_billed", []).append((hid, payer, d, state))
                    if r.random() < RT.EVENT["modifier59_unsupported"]:
                        st[1] += 1
                        f = self._finding(csn=csn[k], acct=acct[k], module="outpatient", type="edit_failure",
                                          record="pro_claim", code_from="29877", code_to=None, op=None,
                                          direction="down", condition="ncci_bundling", confidence="high",
                                          summary="Chondroplasty 29877 was billed with modifier 59 beside 29881 on the "
                                                  "same knee; the procedure-pair edit bundles it.",
                                          rules=[F.ncci_knee(d.year)],
                                          quality={"points": 0, "measures": []},
                                          evidence=[{"kind": "note", "label": "Operative note: one compartment "
                                                                              "(Simulated)"}],
                                          paths={"final": "replacement_claim", "source": "OIG OEI-03-02-00771"},
                                          created=P.at(d, 20) + dt.timedelta(days=2))
                        # The claim's allowed amount with and without 29877, under the multiple endoscopy rule.
                        f["pair"] = {"codes": ["29881", "29877"], "remove": "29877", "dos": d, "state": state,
                                     "payer_id": payer}
                if sk["key"] == "colonoscopy" and procs == ["G0105"] and dx == "Z1211" and r.random() < 0.2:
                    self._finding(csn=csn[k], acct=acct[k], module="outpatient", type="coded_unsupported",
                                  record="pro_claim", code_from="G0105", code_to="G0121", op=None, direction="down",
                                  condition="screening_colonoscopy", confidence="medium",
                                  summary="G0105 is the high-risk screening code; the record lists no high-risk "
                                          "history, so G0121 applies.",
                                  rules=[F.cite("NCD 210.3", "2026", None,
                                                "Medicare NCD 210.3 colorectal cancer screening")],
                                  quality={"points": 0, "measures": []},
                                  evidence=[{"kind": "account_dx", "label": "Z12.11 only"}],
                                  paths={"final": "charge_correction"}, created=P.at(d, 20) + dt.timedelta(days=2),
                                  dollars=None)
            self.enc.append(pd.DataFrame(rows))
            self.accts.append(pd.DataFrame(accts))
            self.dx.append(pd.DataFrame(dxr))
            if chg:
                self.charges.append(pd.DataFrame(chg))

    # --- clinic ---------------------------------------------------------------------------------------------------
    def clinic(self) -> None:
        ctx, rng, r = self.ctx, self.np, self.r
        est_keys, est_p = _share(S.OFFICE_LEVEL_SERVICES)
        new_keys = [c for c, _ in OFFICE_NEW]
        new_p = np.array([w for _, w in OFFICE_NEW], float)
        new_p /= new_p.sum()
        pcps = ctx.providers[ctx.providers["role"] == "primary care physician"]
        hcc_codes = set(L.HCC_CHRONIC)
        for hid, g in pcps.groupby("hospital_id"):
            state = ctx.hospitals[hid]["state"]
            k_doc = len(g)
            n = ctx.count(k_doc * S.PCP_ENCOUNTERS_PER_DAY * S.PCP_CLINIC_DAYS_PER_YEAR)
            per_doc = [n // k_doc + (1 if i < n % k_doc else 0) for i in range(k_doc)]
            ctx.realized.setdefault("volumes", {})[(hid, "clinic")] = n
            # A panel of patients for each physician, seen about 2.7 times in the window (assumption).
            panel = max(1, int(n / k_doc / 2.7))
            n_pat = panel * len(g)
            payer, age = _payers_vec(rng, state, n_pat, {"medicare": 38, "medicaid": 15, "private": 42,
                                                          "self_pay": 5})
            sex = np.where(rng.random(n_pat) < 0.56, "F", "M")
            pats = self._people(hid, age, sex, payer, [V.WINDOW_END] * n_pat)
            chronic = [list(dict.fromkeys(_pick_vec(rng, L.CLINIC_DX, int(k)))) for k in rng.integers(1, 5, n_pat)]
            prov_of_pat = np.repeat(np.array(list(g["prov_id"]), dtype=object), panel)
            which = np.concatenate([rng.integers(0, panel, per_doc[i]) + i * panel for i in range(k_doc)])
            days = P.pick_days(rng, n, "weekday")
            start = np.array([P.at(d, h) for d, h in zip(days, rng.uniform(8, 16.5, n))])
            end = start + np.array([dt.timedelta(minutes=m) for m in rng.uniform(20, 55, n)])
            csn = ctx.ids("csn", n)
            new = rng.random(n) < RT.EVENT["office_new_share"]
            level = np.where(new, np.array(new_keys, dtype=object)[rng.choice(len(new_keys), size=n, p=new_p)],
                             np.array(est_keys, dtype=object)[rng.choice(len(est_keys), size=n, p=est_p)])
            pat_ids = np.array(pats, dtype=object)[which]
            pay = payer[which]
            docs = prov_of_pat[which]
            self.enc.append(pd.DataFrame({
                "csn": csn, "pat_id": pat_ids, "hospital_id": hid, "setting": "clinic", "template": "clinic",
                "service_line": "Primary Care", "admit_ts": start, "discharge_ts": end, "attending_id": docs,
                "payer_id": pay, "hsp_account_id": None, "mother_csn": None, "episode_id": None,
                "chart_level": False, "case_id": None, "status": "discharged", "state": state, "kind": "clinic"}))
            dx = []
            for k in range(n):
                cs = chronic[which[k]]
                pick = cs[: 1 + int(rng.integers(0, len(cs)))]
                dx.append(pick)
            # G2211 add-on on a third of established visits (assumption).
            g2211 = (~new) & (rng.random(n) < 0.33)
            frame = pd.DataFrame({"csn": csn, "prov_id": docs, "dos": days, "code": level,
                                  "modifiers": [[] for _ in range(n)], "units": 1, "dx": dx, "state": state,
                                  "payer_id": pay, "setting": "clinic", "hospital_id": hid})
            addon = frame[g2211].copy()
            addon["code"] = "G2211"
            self.charges.append(pd.concat([frame, addon], ignore_index=True))
            u = rng.random(n)
            ma = np.array([str(x).startswith("ma-") for x in pay])
            last_visit = {}
            plan = level_plan(Counter(str(x) for x in level), RT.EVENT["em_level_error"],
                              RT.EVENT["em_level_down_share"])
            for k in range(n):
                lvl = level[k]
                p_down, p_up = plan.get(lvl, (0.0, 0.0))
                st = ctx.realized.setdefault("pro_level", {}).setdefault(lvl, [0, 0, 0])
                st[0] += 1
                if u[k] < p_down:
                    st[1] += 1
                    self._level(csn[k], None, lvl, ONE_DOWN[lvl], days[k], end[k], pay[k], state, "profee", "down")
                elif u[k] < p_down + p_up:
                    st[2] += 1
                    self._level(csn[k], None, lvl, ONE_UP[lvl], days[k], end[k], pay[k], state, "profee", "up")
                last_visit[which[k]] = k
                if not ma[k]:
                    continue
                # Risk adjustment: documented HCC conditions left off, and high-risk codes without support.
                if u[k] > 0.5 and u[k] < 0.5 + RT.EVENT["hcc_gap"]:
                    missing = [c for c in L.HCC_CHRONIC if c not in dx[k]]
                    if missing:
                        c = r.choice(missing)
                        self._finding(csn=csn[k], acct=None, module="hcc", type="hcc_gap", record="hcc", code_from=None,
                                      code_to=c, op=None, direction="up", condition="hcc_capture", confidence="medium",
                                      summary=f"{F.label(c)} is assessed in the visit note and missing from the claim.",
                                      rules=[F.hcc_v28(days[k])],
                                      quality={"points": 1, "measures": ["CMS-HCC V28 risk score"]},
                                      evidence=[{"kind": "note", "label": "Assessment and plan addresses it (Simulated)"}],
                                      paths={"final": "coding_change", "view": "compliance"},
                                      created=end[k] + dt.timedelta(days=2), hcc={"code": c, "sign": 1, "d": days[k]})
                if u[k] < 0.5 and u[k] > 0.5 - RT.EVENT["hcc_high_risk_billed"]:
                    st = ctx.realized.setdefault("hcc_hr", [0, 0])
                    st[0] += 1
                    hr = r.choice(list(L.HCC_HIGH_RISK))
                    ctx.realized.setdefault("hcc_hr_billed", []).append((hid, str(pay[k]), hr, days[k]))
                    if r.random() < RT.EVENT["hcc_high_risk_unsupported"]:
                        st[1] += 1
                        to = L.HCC_HIGH_RISK[hr]
                        dx[k].insert(0, hr)
                        self._finding(csn=csn[k], acct=None, module="hcc", type="coded_unsupported", record="hcc",
                                      code_from=hr, code_to=to, op=None, direction="down", condition="hcc_high_risk",
                                      confidence="high",
                                      summary=f"{F.label(hr)} is an acute or active code on an office claim; the note "
                                              f"supports the history code {F.label(to)}.",
                                      rules=[F.hcc_v28(days[k]),
                                             F.cite("OIG A-05-24-00010", "2026", None,
                                                    "OIG A-05-24-00010, high-risk diagnosis codes")],
                                      quality={"points": 1, "measures": ["CMS-HCC V28 risk score", "RADV readiness"]},
                                      evidence=[{"kind": "note", "label": "History only, no active treatment "
                                                                          "(Simulated)"}],
                                      paths={"final": "coding_change", "view": "compliance"},
                                      created=end[k] + dt.timedelta(days=2), hcc={"code": hr, "to": to, "sign": -1,
                                                                                    "d": days[k]})
                    else:
                        dx[k].insert(0, hr)
            # The problem list: chronic HCC conditions on the claim, missing from the list (one per patient).
            for pi, k in last_visit.items():
                coded = [c for c in chronic[pi] if c in hcc_codes]
                if not coded:
                    continue
                st = ctx.realized.setdefault("problem_list", [0, 0])
                st[0] += 1
                if r.random() < RT.PROBLEM_LIST_MISSING:
                    st[1] += 1
                    c = coded[0]
                    self._finding(csn=csn[k], acct=None, module="crossrecord", type="record_mismatch",
                                  record="problem_list", code_from=None, code_to=c, op=None, direction="neutral",
                                  condition="problem_list", confidence="high",
                                  summary=f"{F.label(c)} is on the claim and missing from the problem list.",
                                  rules=[F.cite("XREC-PROBLEM-LIST", "2026", "HOUSE-2026",
                                                "Problem list completeness (JAMIA 2016)")],
                                  quality={"points": 1, "measures": ["Problem list agrees with the claim"]},
                                  evidence=[{"kind": "problem_list", "label": "Not on the active problem list"}],
                                  paths={"final": "problem_list_add"}, created=end[k] + dt.timedelta(days=1),
                                  dollars=0.0)

    # --- maternity episodes open on 1 January 2027 ----------------------------------------------------------------
    def episodes(self, accounts: list[dict]) -> None:
        """Pregnancies in prenatal care on the build date with an estimated delivery date from 15 December 2026 to
        19 July 2027 (assumption: first visit at about 9 weeks), one prenatal visit each in the window, and delivered
        episodes for the population's deliveries."""
        ctx, r = self.ctx, self.r
        for p in ctx.plan["hospitals"]:
            n = int(round(p["births_annual"] * 216 / 365 * ctx.scale))
            if not n:
                continue
            hid, state = p["hospital_id"], p["state"]
            ids = ctx.ids("episode", n)
            csn = ctx.ids("csn", n)
            people, eps = [], []
            for k in range(n):
                edd = dt.date(2026, 12, 15) + dt.timedelta(days=r.randint(0, 216))
                start = edd - dt.timedelta(days=280)
                first = start + dt.timedelta(days=r.randint(56, 84))
                if first > V.WINDOW_END - dt.timedelta(days=3):
                    first = V.WINDOW_END - dt.timedelta(days=r.randint(3, 20))
                age = int(min(45, max(16, r.gauss(29, 5.5))))
                if r.random() < 0.5:
                    payer = P.weighted(r, P.NC_MEDICAID)[0] if state == "NC" else "sc-medicaid"
                else:
                    payer = P.weighted(r, P.COMMERCIAL.get(state, P.COMMERCIAL["NC"]))[0]
                weeks_in_2026 = max(0, (min(dt.date(2026, 12, 31), edd) - first).days) / 7
                v26 = max(1, int(round(weeks_in_2026 / (4 if weeks_in_2026 < 20 else 2))))
                v27 = max(0, int(round(max(0, (edd - dt.date(2027, 1, 1)).days) / 7 / 2.5)))
                last = min(V.WINDOW_END - dt.timedelta(days=r.randint(0, 25)), V.WINDOW_END)
                last = max(last, first)
                people.append({"age": age, "sex": "F", "payer_id": payer, "hospital_id": hid, "ref": last})
                eps.append({"episode_id": ids[k], "edd": edd, "start": start, "first": first, "v26": v26, "v27": v27,
                            "payer": payer, "last": last, "gravida": r.choice([1, 1, 2, 2, 3, 4]),
                            "prior_ces": 1 if r.random() < 0.2 else 0})
            pats = P.make_patients(ctx, r, people)
            rows = []
            for k, e in enumerate(eps):
                e["pat_id"] = pats[k]
                doc = ctx.staff.pick(r, hid, "obstetrician", ("certified nurse midwife", "primary care physician"))
                ts = P.at(e["last"], r.uniform(8, 16))
                rows.append({"csn": csn[k], "pat_id": pats[k], "hospital_id": hid, "setting": "clinic",
                             "template": "births", "service_line": "Obstetrics", "admit_ts": ts,
                             "discharge_ts": ts + dt.timedelta(minutes=25), "attending_id": doc, "payer_id": e["payer"],
                             "hsp_account_id": None, "mother_csn": None, "episode_id": e["episode_id"],
                             "chart_level": False, "case_id": None, "status": "discharged", "state": state,
                             "kind": "prenatal"})
                self.episode_rows.append({"episode_id": e["episode_id"], "pat_id": pats[k], "start_date": e["start"],
                                      "edd": e["edd"], "gravida": e["gravida"], "para": e["gravida"] - 1,
                                      "prior_cesareans": e["prior_ces"], "status": "open", "first_visit_date": e["first"],
                                      "visits_2026": e["v26"], "visits_2027": e["v27"]})
                if e["edd"] < dt.date(2027, 1, 1):
                    continue
                policy = {"nc": "payer-ncmedicaid-maternity-2027", "bcbsnc": "payer-bcbsnc-maternity-2027",
                          "uhc": "payer-uhc-maternity-2027", "aetna": "payer-aetna-maternity-2027",
                          "cigna": "payer-cigna-maternity-2027"}
                key = "nc" if str(e["payer"]).startswith("nc-") else e["payer"]
                if key not in policy:
                    continue
                global_code = "59400" if not e["prior_ces"] else "59610"
                ends = key in ("nc", "bcbsnc")
                # Lines dated by the population clock are billable now; the rest are the visits still to come.
                every_line = maternity_lines(key, prenatal_dates(e["first"], e["edd"], e["v26"]))
                today = V.NOW.date().isoformat()
                lines = [ln for ln in every_line if ln["dos"] <= today]
                ahead = [ln for ln in every_line if ln["dos"] > today]
                first_line = every_line[0]
                billed_as = (f"antepartum care {first_line['code']} "
                             f"({'7 or more' if first_line['code'] == '59426' else '4 to 6'} visits)"
                             if first_line["code"] != "99213" else
                             "E/M visits" + (" with modifier TH" if MATERNITY_MODIFIERS[key] else "") + ", one per date")
                self._finding(csn=csn[k], acct=None, module="births", type="invalid_for_date", record="pro_claim",
                              code_from=global_code, code_to=first_line["code"], op=None, direction="up",
                              condition="maternity_2027", confidence="high" if ends else "medium",
                              summary=(f"Due {e['edd']:%d %b %Y} with {e['v26']} prenatal visits in 2026; the global "
                                       f"code {global_code} ends for this payer on 1 January 2027, so the 2026 visits "
                                       f"are billed as {billed_as}." if ends else
                                       f"Due {e['edd']:%d %b %Y} with {e['v26']} prenatal visits in 2026; this payer "
                                       f"splits 2026 and 2027 maternity care, so the 2026 visits are billed as "
                                       f"{billed_as}."),
                              rules=[F.rule(policy[key])], quality={"points": 0, "measures": []},
                              evidence=[{"kind": "ob_episode", "label": f"Episode {e['episode_id']}, first visit "
                                                                         f"{e['first']:%d %b %Y}"}],
                              paths={"final": "charge_correction", "horizon": "2027-01-01"},
                              created=V.NOW - dt.timedelta(hours=r.uniform(1, 60)),
                              lines=lines, forecast_lines=ahead, lines_price={"state": state, "payer_id": e["payer"]},
                              episode=e["episode_id"], modifiers=list(MATERNITY_MODIFIERS[key]))
            self.enc.append(pd.DataFrame(rows))
        # Delivered episodes for the population's deliveries.
        moms = [a for a in accounts if a["setting"] == "obstetric_inpatient"]
        ids = ctx.ids("episode", len(moms))
        for eid, mom in zip(ids, moms):
            mom["episode_id"] = eid
            delivered = mom["delivery_ts"].date()
            start = delivered - dt.timedelta(days=mom["ga"] * 7 + r.randint(0, 6))
            first = start + dt.timedelta(days=r.randint(56, 90))
            in_2026 = max(0, (min(delivered, dt.date(2026, 12, 31)) - max(first, dt.date(2026, 1, 1))).days)
            self.episode_rows.append({"episode_id": eid, "pat_id": None, "start_date": start,
                                  "edd": start + dt.timedelta(days=280), "gravida": mom["para"] + 1,
                                  "para": mom["para"], "prior_cesareans": 1 if mom["truth_dx"][0][0] == "O34211" else 0,
                                  "status": "delivered", "first_visit_date": first,
                                  "visits_2026": int(round(in_2026 / 7 / 3)), "visits_2027": 0, "mom": mom})


def generate(ctx: P.Ctx, inpatient: dict) -> Outpatient:
    op = Outpatient(ctx)
    op.emergency()
    op.observation()
    op.surgery()
    op.clinic()
    op.episodes(inpatient["accounts"])
    return op
