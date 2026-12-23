"""Inpatient accounts: non-delivery stays, open stays, deliveries and newborns, with their codes and coding findings.

For each account the codes the documentation supports ("truth") are drawn first, then coding errors at the rates in
population_rates turn them into the codes as billed. Every error is a finding spec whose `op` undoes it, so applying
all of an account's ops to the billed codes gives the codes with every finding applied (the reprice in
population_finance). Accounts are plain dicts; population_finance turns them into rows.
"""
from __future__ import annotations

import datetime as dt
import math
import random

import numpy as np

from ccc.drg import pygrouper
from ccc.drg.grouper import version_for_discharge
from ccc.synth import population as P
from ccc.synth import population_findings as F
from ccc.synth import population_library as L
from ccc.synth import population_rates as RT
from ccc.synth import population_volumes as V

FY2027 = dt.date(2026, 10, 1)
APR2026 = dt.date(2026, 4, 1)
# Chance a POA-sensitive condition arose in the hospital (assumption, Simulated).
HOSPITAL_ACQUIRED = {"L89152": .5, "L89153": .5, "L89154": .45, "N179": .25, "N170": .3, "J9601": .12, "J9602": .12,
                     "I2699": .2, "I82401": .25, "E871": .15, "D62": .5, "F05": .35, "G9341": .15, "R6520": .1,
                     "A419": .05, "J690": .3, "E1010": .05, "T83511A": 1.0, "T80211A": 1.0, "J95811": 1.0,
                     "S72001A": .0, "S0990XA": .5, "I214": .05, "O721": .95}
INDICATORS = {
    "sepsis": "Temperature 38.9 C, heart rate 118, white count 16.2 and lactate 2.6 within six hours of arrival",
    "respiratory_failure": "SpO2 86% on room air and respiratory rate 28, started on 4 L of oxygen",
    "encephalopathy": "New confusion charted by nursing and a positive CAM-ICU on day 2",
    "malnutrition": "Dietitian charts 8% weight loss in a month and intake under half of needs",
    "kidney_injury": "Creatinine rose from 0.9 to 2.1 mg/dL within 48 hours",
    "cardiomyopathy": "Echocardiogram shows an ejection fraction of 30% and a dilated left ventricle",
    "blood_loss_anemia": "Hemoglobin fell from 11.8 to 8.1 g/dL after the bleed, with 1 unit transfused",
    "hyponatremia": "Sodium 126 mmol/L treated with fluid restriction",
    "heart_failure": "BNP 1,840 pg/mL, IV furosemide twice a day and an ejection fraction of 35%",
}
QUERY_CODES = {  # condition: (code proposed if documented, label)
    "kidney_injury": ("N179", "acute kidney injury"), "encephalopathy": ("G9341", "metabolic encephalopathy"),
    "malnutrition": ("E440", "moderate protein-calorie malnutrition"),
    "respiratory_failure": ("J9601", "acute respiratory failure with hypoxia"),
    "blood_loss_anemia": ("D62", "acute blood loss anemia"), "hyponatremia": ("E871", "hyponatremia"),
}
UNSUPPORTED_ADD = [("respiratory_failure", "J9601", 0.80), ("encephalopathy", "G9341", 0.57),
                   ("malnutrition", "E440", 0.20), ("kidney_injury", "N179", 0.40), ("blood_loss_anemia", "D62", 0.20),
                   ("cardiomyopathy", "I420", 0.20)]
INFECTION_FAMILIES = {"pneumonia", "uti", "cellulitis", "resp_infection"}


def cm_version(d: dt.date) -> str:
    return "icd10cm-fy2027" if d >= FY2027 else "icd10cm-fy2026-apr" if d >= APR2026 else "icd10cm-fy2026"


def pcs_version(d: dt.date) -> str:
    return cm_version(d).replace("icd10cm", "icd10pcs")


def fy(d: dt.date) -> str:
    return "FY2027" if d >= FY2027 else "FY2026"


def cond_of(code: str) -> str:
    for k, v in L.CV_TARGETS.items():
        if code in v["codes"]:
            return k
    if code.startswith("I50"):
        return "heart_failure"
    if code == "E871":
        return "hyponatremia"
    return "other"


class Levels:
    """CC/MCC level of each code per grouper version, cached."""

    def __init__(self):
        self.cache = {}

    def __call__(self, code: str, gv: str) -> str:
        k = (code, gv)
        if k not in self.cache:
            self.cache[k] = pygrouper.code_level(code, "v44" if gv == "v44" else gv)
        return self.cache[k]


def _pool(pool, exclude=()):
    return [(c, w) for c, w in pool if c not in exclude and w > 0]


def tidy(dx: list[list]) -> list[list]:
    """Coherence rules on a diagnosis list [[code, poa], ...] (the first is the principal)."""
    seen, out = set(), []
    for c, p in dx:
        if c and c not in seen:
            seen.add(c)
            out.append([c, p])
    codes = {c for c, _ in out}
    drop = set()
    if codes & {"I110", "I130", "I160", "I161"} or any(c.startswith(("I11", "I13")) for c in codes):
        drop.add("I10")
    if any(c.startswith("E11") and c != "E119" for c in codes):
        drop.add("E119")
    ckd = sorted(c for c in codes if c.startswith("N18"))
    drop |= set(ckd[:-1])
    if codes & {"J441", "J440"}:
        drop.add("J449")
    af = [c for c in ("I4819", "I4820", "I480", "I4891") if c in codes]
    drop |= set(af[1:])
    if codes & {"D62", "D500", "D509"}:
        drop.add("D649")
    if "E6601" in codes:
        drop.add("E669")
    if codes & {"F332", "F331", "F322"}:
        drop.add("F329")
    if codes & {"E43", "E440", "E441"}:
        drop.add("E46")
    hf = [c for c in codes if c.startswith("I50")]
    if len(hf) > 1:
        drop |= set(sorted(hf, key=lambda c: (c != "I509", c))[:-1])
    principal = out[0][0] if out else None
    return [x for i, x in enumerate(out) if i == 0 or (x[0] not in drop and x[0] != principal)]


def _secondaries(r: random.Random, fam: dict, sev: str, gv: str, lv: Levels, age: int) -> list[str]:
    codes: list[str] = []
    want_mcc = want_cc = 0
    if sev == "mcc":
        want_mcc = 1 + (r.random() < 0.25)
        want_cc = r.choice((0, 1, 1, 2))
    elif sev == "cc":
        want_cc = 1 + (r.random() < 0.35)
    elif sev == "nomcc":
        want_cc = 1 if r.random() < 0.5 else 0
    elif sev == "ccmcc":
        if r.random() < 0.4:
            want_mcc = 1
        else:
            want_cc = 1
    elif sev == "any":
        x = r.random()
        want_mcc, want_cc = (1, 1) if x < 0.3 else (0, 1) if x < 0.65 else (0, 0)
    for _ in range(want_mcc):
        pool = fam["mcc"] if fam["mcc"] and r.random() < 0.6 else L.MCC
        codes.append(P.weighted(r, pool)[0])
    for _ in range(want_cc):
        pool = fam["cc"] if fam["cc"] and r.random() < 0.6 else L.CC
        codes.append(P.weighted(r, pool)[0])
    n_plain = min(9, max(1, int(r.gauss(4.0 if age >= 65 else 2.5, 1.5))))
    for c in P.weighted(r, L.NONCC, n_plain):
        codes.append(c)
    for c, w in fam["extra"]:
        if r.random() < w / 100.0:
            codes.append(c)
    return codes


class Inpatient:
    def __init__(self, ctx: P.Ctx):
        self.ctx = ctx
        self.r = ctx.rng("inpatient")
        self.lv = Levels()
        self.fams = {c["key"]: c for c in L.INPATIENT}
        self.accounts: list[dict] = []
        self.np = np.random.default_rng(ctx.seed + 11)
        exempt = ctx.con.execute("SELECT version_id, code FROM ref_icd10cm_poa_exempt").fetchall()
        self.exempt: dict[str, set] = {}
        for vid, code in exempt:
            self.exempt.setdefault(vid, set()).add(code)
        self.elix = {}       # version -> code -> the comorbidity's AHRQ label (shown)
        self.elix_key = {}   # version -> code -> the comorbidity's measure key (the finding's condition)
        labels = {(v, m): lab for v, m, lab in ctx.con.execute(
            "SELECT version_id, measure, label FROM ref_elixhauser_measure").fetchall()}
        for vid, code, measure in ctx.con.execute("SELECT version_id, code, measure FROM ref_elixhauser_map").fetchall():
            self.elix.setdefault(vid, {})[code] = labels.get((vid, measure)) or measure
            self.elix_key.setdefault(vid, {})[code] = measure

    def elix_for(self, d: dt.date) -> dict:
        return self.elix.get("elixhauser-v2027.1" if d >= FY2027 else "elixhauser-v2026.1", {})

    def elix_keys_for(self, d: dt.date) -> dict:
        return self.elix_key.get("elixhauser-v2027.1" if d >= FY2027 else "elixhauser-v2026.1", {})

    def versioned(self, code: str, d: dt.date) -> str:
        return L.VERSIONED.get(code, code) if d >= FY2027 else code

    # --- non-delivery stays --------------------------------------------------------------------------------------
    def nondelivery(self) -> None:
        ctx, r = self.ctx, self.r
        for p in ctx.plan["hospitals"]:
            hid, state = p["hospital_id"], p["state"]
            mix = ctx.plan["families"][hid]
            fams = list(mix["shares"])
            weights = [mix["shares"][f] for f in fams]
            n = max(0, ctx.count(p["inpatient_annual"]) - ctx.count(p["births_annual"]))
            days = P.pick_days(self.np, n, "discharge")
            open_n = int(round(p["open_stays"] * ctx.scale))
            ctx.realized.setdefault("volumes", {})[(hid, "inpatient")] = n + ctx.count(p["births_annual"])
            ctx.realized["volumes"][(hid, "open_stays")] = open_n
            for i in range(n + open_n):
                is_open = i >= n
                fam_key = r.choices(fams, weights=weights)[0]
                a = self._stay(hid, state, fam_key, mix, None if is_open else days[i], is_open)
                self.poa(a)
                self.accounts.append(a)

    def _stay(self, hid: str, state: str, fam_key: str, mix: dict, d: dt.date | None, is_open: bool) -> dict:
        r, fam = self.r, self.fams[fam_key]
        sev_map = mix["severity"][fam_key]
        drg = r.choices(list(sev_map), weights=list(sev_map.values()))[0]
        sev = mix["drg_severity"].get(drg, "any")
        expired = mix["drg_expired"].get(drg, False)
        age = int(min(99, max(18, r.gauss(*fam["age"]))))
        sex = "F" if r.random() < fam["female"] else "M"
        los = max(0, int(round(math.exp(math.log(fam["los"][0]) + fam["los"][1] * r.gauss(0, 1)))))
        los = min(los, 45)
        if is_open:
            elapsed = min(int(r.expovariate(1 / max(fam["los"][0], 1.0))), 30)
            admit = P.at(V.NOW.date() - dt.timedelta(days=elapsed), r.uniform(0, 23.5))
            if admit > V.NOW:
                admit = V.NOW - dt.timedelta(hours=r.uniform(2, 20))
            discharge, d = None, V.NOW.date()
        else:
            discharge = P.at(d, r.gauss(13.0, 2.5))
            admit = discharge - dt.timedelta(days=los, hours=r.uniform(1, 20))
            if los == 0:
                admit = discharge - dt.timedelta(hours=r.uniform(8, 22))
        gv = pygrouper.normalize_version(version_for_discharge(d))
        payer = P.payer_for(r, state, age)
        line = fam["service_line"]
        role = P.ROLE_FOR.get(line, "hospitalist")
        if fam["kind"] == "med" and line in ("Cardiology", "Orthopaedics", "General Surgery", "Nephrology"):
            role = "hospitalist" if r.random() < 0.6 else role
        attending = self.ctx.staff.pick(r, hid, role)
        pdx = self.versioned(P.weighted(r, fam["pdx"])[0], d)
        sec = [self.versioned(c, d) for c in _secondaries(r, fam, sev, gv, self.lv, age)]
        # Combination codes need their partners.
        if pdx in ("I110", "I130"):
            hf = {"mcc": "I5033", "cc": "I5032", "none": "I509"}.get(sev, r.choice(["I5023", "I5033", "I5032"]))
            sec.insert(0, hf)
            if pdx == "I130":
                sec.insert(1, r.choice(["N1830", "N184"]))
        if fam_key == "sepsis" and not any(c in sec for c, _ in fam["extra"]):
            sec.insert(0, P.weighted(r, fam["extra"])[0])
        px = []
        if fam["px"]:
            px = list(P.weighted(r, fam["px"])[0])
        if drg in ("870", "207"):
            px.append("5A1955Z")
        elif drg == "208":
            px.append("5A1945Z")
        elif drg in ("061", "062", "063"):
            px.append("3E03317")
        if fam_key == "gi_bleed" and r.random() < 0.15:
            px.append(L.TRANSFUSION_PX)
        dstat = 20 if expired else r.choices([1, 6, 3, 62, 2, 50, 7], weights=[66, 14, 12, 3, 2, 2, 1])[0]
        dx = tidy([[pdx, "Y"]] + [[c, "Y"] for c in sec])
        return {"hospital_id": hid, "state": state, "setting": "inpatient", "family": fam_key, "template": fam["template"],
                "service_line": line, "drg_target": drg, "severity": sev, "age": age, "sex": sex, "payer_id": payer,
                "attending_id": attending, "admit": admit, "discharge": discharge, "d": d, "los": los, "dstat": dstat,
                "open": is_open, "gv": gv, "truth_dx": dx, "px": px, "findings": [], "queries": []}

    # --- present on admission ------------------------------------------------------------------------------------
    def poa(self, a: dict) -> None:
        """POA flags: truth by the chance a condition arose in the hospital, then Goldman et al.'s over- and
        under-reporting on the POA-sensitive codes the claim carries (open stays get no POA findings)."""
        r = self.r
        exempt = self.exempt.get(cm_version(a["d"]), set())
        if "billed_dx" not in a:
            a["billed_dx"] = [list(x) for x in a["truth_dx"]]
        truth = {x[0]: x for x in a["truth_dx"]}
        flagged = a.setdefault("poa_flagged", set())
        for i, x in enumerate(a["billed_dx"]):
            c = x[0]
            t = truth.get(c)
            if c in exempt:
                x[1] = None
                if t:
                    t[1] = None
                continue
            if i == 0 or c not in L.POA_SENSITIVE or t is None:
                continue
            hac = "N" if r.random() < HOSPITAL_ACQUIRED.get(c, 0.1) else "Y"
            if a["open"]:
                t[1] = x[1] = hac
                continue
            u = r.random()
            kind = "over" if u < RT.POA_OVER else "under" if u < RT.POA_OVER + RT.POA_UNDER else None
            t[1], x[1] = {"over": ("N", "Y"), "under": ("Y", "N"), None: (hac, hac)}[kind]
            stat = self.ctx.realized.setdefault("poa", {"n": 0, "over": 0, "under": 0})
            stat["n"] += 1
            if not kind:
                continue
            stat[kind] += 1
            flagged.add(c)
            self._finding(a, "quality", "poa", "psi_hac" if F.MEASURES.get(c) else "risk_model", code_from=c,
                          code_to=c, poa_from=x[1], poa_to=t[1], op=("poa", c, t[1]), confidence="medium",
                          condition=cond_of(c),
                          summary=f"{F.label(c)} is flagged {x[1]} for present on admission; the record shows {t[1]}.",
                          rules=[F.rule("GL-POA", fy(a["d"]))],
                          quality=F.quality_for([c], elix=self.elix_for(a["d"])),
                          evidence=[{"kind": "account_dx", "ref": f"account_dx:{c}", "label": f"POA {x[1]} on the claim"},
                                    {"kind": "indicator", "label": "Admission documentation and the timing of the first "
                                                                   "related order (Simulated)"}],
                          paths={"final": "coding_change"})

    # --- findings ---------------------------------------------------------------------------------------------------
    def _finding(self, a: dict, module: str, ftype: str, record: str, **kw) -> dict:
        spec = {"module": module, "type": ftype, "record": record, "status": "open",
                "created": (a["discharge"] or V.NOW) + dt.timedelta(days=self.r.uniform(0.5, 4)), **kw}
        if spec["created"] > V.NOW:
            spec["created"] = V.NOW - dt.timedelta(hours=self.r.uniform(1, 12))
        a["findings"].append(spec)
        return spec

    def coding_errors(self, a: dict, p_eff: dict) -> None:
        """Errors in both directions on a discharged non-delivery account (truth -> billed), each a finding."""
        r, d, gv = self.r, a["d"], a["gv"]
        billed = a["billed_dx"]
        codes = [c for c, _ in billed]
        fyl = fy(d)
        base_rules = [F.code_set(cm_version(d)), F.grouper(f"msdrg-{gv}")]
        # Missed: a documented CC or MCC left off the claim.
        flagged = a.get("poa_flagged", set())
        cand = [c for c, _ in billed[1:] if self.lv(c, gv) in ("CC", "MCC") and c not in flagged]
        if cand and r.random() < p_eff["dnc"]:
            w = [3.0 if cond_of(c) != "other" else 1.0 for c in cand]
            c = r.choices(cand, weights=w)[0]
            poa = next(p for x, p in billed if x == c)
            billed[:] = [x for x in billed if x[0] != c]
            cn = cond_of(c)
            self._finding(a, "inpatient", "documented_not_coded", "facility_claim", code_to=c, poa_to=poa,
                          op=("add", c, poa), confidence="high", condition=cn,
                          summary=f"{F.label(c)} is documented by the provider and missing from the final codes.",
                          rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fyl)] + base_rules,
                          quality=F.quality_for([c], elix=self.elix_for(d)),
                          evidence=[{"kind": "note", "label": f"Signed progress note states the diagnosis (Simulated)"},
                                    {"kind": "account_dx", "label": "Absent from the final codes"}],
                          paths={"A": "statement found", "B": INDICATORS.get(cn, "indicators present"),
                                 "final": "coding_change"})
            codes = [x for x, _ in billed]
        # Too vague: a specific code read as the unspecified one.
        cand = [c for c in codes if c in L.VAGUE and L.VAGUE[c] not in codes and c not in flagged]
        rate = p_eff["vague"]
        if a["hospital_id"] == "oakfield" and a["family"] == "heart_failure" and d >= dt.date(2026, 8, 1):
            rate *= RT.EVENT["drift_oakfield_vague"]
        if cand and r.random() < rate:
            c = r.choice(cand)
            v = L.VAGUE[c]
            for x in billed:
                if x[0] == c:
                    x[0] = v
            self._finding(a, "inpatient", "too_vague", "facility_claim", code_from=v, code_to=c,
                          op=("replace", v, c), confidence="high", condition=cond_of(c),
                          summary=f"The record supports {F.label(c)}; the claim carries the less specific {F.label(v)}.",
                          rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fyl)] + base_rules,
                          quality=F.quality_for([c], elix=self.elix_for(d)),
                          evidence=[{"kind": "note", "label": "Provider documents type and acuity (Simulated)"}],
                          paths={"A": "specific statement", "B": INDICATORS.get(cond_of(c), "indicators present"),
                                 "final": "coding_change"})
            codes = [x for x, _ in billed]
        # Unsupported: a code the documentation or the clinical criteria don't support.
        if r.random() < p_eff["unsup"]:
            self._unsupported(a, base_rules)
            codes = [x for x, _ in a["billed_dx"]]
        # Severe malnutrition on the claim and in the record. Unsupported E43 comes through the unsupported draw above,
        # at the baseline rate; OIG's 82% is a Medicare audit rate and prices only the audit lens.
        if r.random() < RT.EVENT["ip_malnutrition_billed"] and "E43" not in codes:
            a["billed_dx"].append(["E43", "Y"])
            a["truth_dx"].append(["E43", "Y"])
            codes = [x for x, _ in a["billed_dx"]]
        # Sequencing.
        if r.random() < p_eff["seq"]:
            self._sequencing(a, base_rules)
        # The October 2026 code set change: a secondary code expanded in FY2027 coded the old way, so it loses its CC.
        # (A deleted principal diagnosis would leave the stay ungroupable, DRG 999, and the claim stuck in edits.)
        if d >= FY2027 and not a["open"]:
            days = (d - FY2027).days
            p = RT.EVENT["invalid_oct_peak"] * math.exp(-days / RT.EVENT["invalid_oct_days"])
            for x in a["billed_dx"][1:]:
                old = next((o for o, n in L.VERSIONED.items() if n == x[0]), None)
                if old and r.random() < p:
                    new = x[0]
                    x[0] = old
                    self._finding(a, "inpatient", "invalid_for_date", "facility_claim", code_from=old, code_to=new,
                                  op=("replace", old, new), confidence="high", condition=cond_of(new),
                                  summary=f"{F.label(old)} was deleted from ICD-10-CM on 1 October 2026; this discharge "
                                          f"needs {F.label(new)}.",
                                  rules=[F.code_set("icd10cm-fy2027"), F.grouper("msdrg-v44")],
                                  quality=F.quality_for([new], elix=self.elix_for(d)),
                                  evidence=[{"kind": "account_dx", "label": f"{F.label(old)} on a {d.isoformat()} "
                                                                            "discharge"},
                                            {"kind": "code_set", "label": "Deleted from ICD-10-CM in the FY2027 release"}],
                                  paths={"final": "coding_change",
                                         "edit": "Invalid diagnosis edit (Medicare Code Editor)"})
                    break
        # Indicators without a provider statement: a query is due.
        if r.random() < p_eff["qopp"]:
            self._query_opportunity(a, base_rules)
        # Elixhauser comorbidities documented and left off (quality only).
        elix = self.elix_for(d)
        keys = self.elix_keys_for(d)
        for x in list(a["billed_dx"][1:]):
            c = x[0]
            if c in elix and c not in flagged and self.lv(c, gv) == "NON_CC" and r.random() < RT.ELIXHAUSER_OMIT:
                a["billed_dx"] = [y for y in a["billed_dx"] if y[0] != c]
                self._finding(a, "quality", "documented_not_coded", "risk_model", code_to=c, poa_to=x[1],
                              op=("add", c, x[1]), confidence="high", condition=keys[c].lower(),
                              summary=f"{F.label(c)} is documented and missing from the final codes, so the risk "
                                      f"models miss a comorbidity ({elix[c].lower()}).",
                              rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fyl)],
                              quality=F.quality_for([c], extra=["Mortality and readmission risk models"], elix=elix),
                              evidence=[{"kind": "note", "label": "Problem documented in the history and physical "
                                                                  "(Simulated)"}],
                              paths={"final": "coding_change"})
                break

    def _unsupported(self, a: dict, base_rules: list) -> None:
        r, d = self.r, a["d"]
        billed = a["billed_dx"]
        codes = [c for c, _ in billed]
        if a["family"] in INFECTION_FAMILIES and r.random() < 0.55:
            sep = r.choice(["A419", "A419", "A4151"])
            old = billed[0][0]
            billed.insert(0, [sep, "Y"])
            self._finding(a, "inpatient", "coded_unsupported", "facility_claim", code_from=sep, code_to=old,
                          op=("unseq", sep), confidence="medium", condition="sepsis",
                          summary=f"Sepsis ({F.label(sep)}) is coded first with no documented organ dysfunction; the "
                                  f"record supports {F.label(old)} as the principal diagnosis.",
                          rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fy(d))] + base_rules,
                          quality=F.quality_for([sep]),
                          evidence=[{"kind": "indicator", "label": "SIRS criteria met, SOFA rise under 2 (Simulated)"}],
                          paths={"A": "sepsis stated once in the history", "B": "Sepsis-3 not met",
                                 "final": "coding_change"})
            self.ctx.realized.setdefault("unsup_cond", {}).setdefault("sepsis", 0)
            self.ctx.realized["unsup_cond"]["sepsis"] += 1
            return
        opts = [(k, self.versioned(c, d), w) for k, c, w in UNSUPPORTED_ADD if self.versioned(c, d) not in codes]
        if not opts:
            return
        k, c, _ = r.choices(opts, weights=[w for *_, w in opts])[0]
        billed.append([c, "Y"])
        self.ctx.realized.setdefault("unsup_cond", {}).setdefault(k, 0)
        self.ctx.realized["unsup_cond"][k] += 1
        self._finding(a, "inpatient", "coded_unsupported", "facility_claim", code_from=c, op=("remove", c),
                      confidence="medium", condition=k,
                      summary=f"{F.label(c)} is on the claim without provider documentation that meets the clinical "
                              f"criteria.",
                      rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fy(d))] + base_rules,
                      quality=F.quality_for([c], elix=self.elix_for(d)),
                      evidence=[{"kind": "indicator", "label": "Criteria not met in the structured data (Simulated)"}],
                      paths={"A": "no statement found", "B": "criteria not met", "final": "coding_change"})

    def _sequencing(self, a: dict, base_rules: list) -> None:
        r, d = self.r, a["d"]
        billed = a["billed_dx"]
        if a["family"] == "sepsis" and len(billed) > 1:
            src = next((x for x in billed[1:] if x[0] in {c for c, _ in self.fams["sepsis"]["extra"]}), None)
            if not src:
                return
            sep = billed[0]
            billed.remove(src)
            billed[0] = src
            billed.insert(1, sep)
            self._finding(a, "inpatient", "sequencing", "facility_claim", code_from=src[0], code_to=sep[0],
                          op=("swap", sep[0]), confidence="high", condition="sepsis",
                          summary=f"Sepsis was present on admission, so {F.label(sep[0])} is the principal diagnosis; "
                                  f"the claim lists {F.label(src[0])} first.",
                          rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fy(d))] + base_rules,
                          quality=F.quality_for([sep[0]]),
                          evidence=[{"kind": "note", "label": "Sepsis documented in the emergency note (Simulated)"}],
                          paths={"final": "coding_change"})
        elif a["family"] in INFECTION_FAMILIES:
            old = billed[0][0]
            billed.insert(0, ["A419", "N"])
            a["truth_dx"].append(["A419", "N"])
            self._finding(a, "inpatient", "sequencing", "facility_claim", code_from="A419", code_to=old,
                          op=("swap", old), confidence="high", condition="sepsis",
                          summary=f"Sepsis developed after admission, so {F.label(old)} stays the principal diagnosis "
                                  f"and sepsis is secondary.",
                          rules=[F.rule("GL-POA", fy(d))] + base_rules, quality=F.quality_for(["A419"]),
                          evidence=[{"kind": "note", "label": "Sepsis first documented on day 3 (Simulated)"}],
                          paths={"final": "coding_change"})

    def _query_opportunity(self, a: dict, base_rules: list) -> None:
        r, d = self.r, a["d"]
        codes = {c for c, _ in a["billed_dx"]} | {c for c, _ in a["truth_dx"]}
        opts = [k for k, (c, _) in QUERY_CODES.items() if c not in codes]
        if not opts:
            return
        k = r.choice(opts)
        c, lab = QUERY_CODES[k]
        ftype = "query_open" if a["open"] else "missing_documentation"
        self._finding(a, "inpatient", ftype, "facility_claim", code_to=c, poa_to="Y", op=("add", c, "Y"),
                      confidence="low", condition=k,
                      summary=(f"Clinical indicators point to {lab} with no provider statement; a compliant query is "
                               f"due." if ftype == "missing_documentation" else
                               f"A query about {lab} is waiting for the provider's answer."),
                      rules=[F.rule("QUERY-TEMPLATE"), F.rule("GL-PROVIDER-DOCUMENTATION", fy(d))] + base_rules,
                      quality=F.quality_for([c], elix=self.elix_for(d)),
                      evidence=[{"kind": "indicator", "label": INDICATORS.get(k, "Indicators present") + " (Simulated)"}],
                      paths={"A": "no statement", "B": "indicators met", "final": "query",
                             "note": "No dollars until the provider answers. The scenario where the answer documents "
                                     "the condition carries the price, and the query itself never shows one."})

    def status(self, a: dict) -> None:
        los = a["los"]
        key = "0-1" if los <= 1 else str(los) if los <= 5 else "6+"
        # CERT's Medicare rate by length of stay, of which utilization review leaves a quarter (assumption).
        p = RT.STATUS_BY_LOS[key] * RT.MEDICAL_NECESSITY_SHARE * RT.EVENT["status_ur_share"]
        self.ctx.realized.setdefault("status", {}).setdefault(key, [0, 0])
        self.ctx.realized["status"][key][0] += 1
        if a["family"] in ("joint_replacement", "spinal_fusion", "cabg", "craniotomy") and los > 1:
            p *= 0.5
        if self.r.random() < p:
            self.ctx.realized["status"][key][1] += 1
            self._finding(a, "status", "status", "facility_claim", op=("status",), confidence="medium",
                          condition="patient_status",
                          summary=(f"An inpatient stay of {los} day{'s' if los != 1 else ''} without a documented "
                                   "expectation of two midnights; the record fits outpatient observation."),
                          rules=[F.two_midnight("Two-midnight rule, 42 CFR 412.3; binding on Medicare Advantage since "
                                                "2024")],
                          quality={"points": 0, "measures": []},
                          evidence=[{"kind": "order", "label": "Inpatient order without a two-midnight expectation "
                                                               "(Simulated)"},
                                    {"kind": "account", "label": f"Length of stay {los} days"}],
                          paths={"final": "status_change", "rebill": "Part B, about 27% of the DRG payment"})

    def queries(self, a: dict) -> None:
        """CDI queries sent during review: answered ones are already in the codes; open ones are findings."""
        r = self.r
        if r.random() >= RT.EVENT["cdi_review"]:
            return
        self.ctx.realized.setdefault("cdi", [0, 0])
        self.ctx.realized["cdi"][0] += 1
        if r.random() >= RT.EVENT["cdi_query"]:
            return
        self.ctx.realized["cdi"][1] += 1
        cand = [c for c, _ in a["truth_dx"][1:] if cond_of(c) != "other"]
        recent = a["open"] or (a["discharge"] and (V.NOW - a["discharge"]).days < 4)
        if cand and r.random() < RT.EVENT["cdi_agree"]:
            code, answer = r.choice(cand), "agree"
        else:
            k = r.choice(list(QUERY_CODES))
            code, answer = QUERY_CODES[k][0], "disagree"
        cond = cond_of(code)
        sent = (a["admit"] + dt.timedelta(hours=r.uniform(20, 60)))
        if sent > V.NOW:
            sent = V.NOW - dt.timedelta(hours=1)
        status = "open" if recent and r.random() < 0.5 else "answered"
        a["queries"].append({"code": code, "condition": cond, "answer": answer if status == "answered" else None,
                             "status": status, "sent": sent,
                             "answered": None if status == "open" else min(sent + dt.timedelta(hours=r.uniform(4, 48)),
                                                                           V.NOW)})
        if status == "open" and answer == "disagree":
            lab = dict(QUERY_CODES.values()).get(code, F.label(code))
            self._finding(a, "inpatient", "query_open", "facility_claim", code_to=code, poa_to="Y",
                          op=("add", code, "Y"), confidence="low", condition=cond,
                          summary=f"A query about {lab} sent {sent:%d %b} is waiting for the provider's answer.",
                          rules=[F.rule("QUERY-TEMPLATE")], quality=F.quality_for([code]),
                          evidence=[{"kind": "cdi_query", "label": "Multiple choice query with clinical indicators"}],
                          paths={"final": "query", "note": "Priced as if the answer documents the condition."})

    # --- deliveries and newborns ------------------------------------------------------------------------------------
    def births(self) -> None:
        ctx, r = self.ctx, self.r
        for p in ctx.plan["hospitals"]:
            n = ctx.count(p["births_annual"])
            if not n:
                continue
            hid, state = p["hospital_id"], p["state"]
            h = ctx.hospitals[hid]
            pc02 = (((h.get("public") or {}).get("pc02_2025") or {}).get("value") or 26.0) / 100.0
            p_ces = min(0.6, pc02 * 1.25)
            days = P.pick_days(self.np, n, "ed")
            ctx.realized.setdefault("volumes", {})[(hid, "births")] = n
            for i in range(n):
                self.accounts.extend(self._delivery(hid, state, days[i], p_ces))

    def _delivery(self, hid: str, state: str, d: dt.date, p_ces: float) -> list[dict]:
        r = self.r
        ces = r.random() < p_ces
        method = "cesarean" if ces else "vaginal"
        age = int(min(46, max(16, r.gauss(29, 5.5))))
        # Medicaid pays for about half of North Carolina births (NC Medicaid, cited in the research doc).
        if r.random() < 0.5:
            payer = P.weighted(r, P.NC_MEDICAID)[0] if state == "NC" else "sc-medicaid"
        else:
            payer = P.weighted(r, P.COMMERCIAL.get(state, P.COMMERCIAL["NC"]))[0] if r.random() < 0.94 else "self-pay"
        los = (2 if not ces else 3) + (r.random() < 0.15)
        discharge = P.at(d, r.gauss(12.5, 2))
        delivery = discharge - dt.timedelta(days=los - 1, hours=r.uniform(2, 20))
        admit = delivery - dt.timedelta(hours=r.uniform(3, 16))
        pdx = P.weighted(r, L.CESAREAN_PDX if ces else L.VAGINAL_PDX)[0]
        sec, px = ["Z370", P.weighted(r, L.GA_CODES)[0]], [L.DELIVERY_PX[method]]
        if pdx == "O701":
            px.append(L.LACERATION_REPAIR_PX)
        if ces and r.random() < RT.EVENT["sterilization_with_cesarean"]:
            px.append(L.STERILIZATION_PX)
        if r.random() < 0.08:
            sec.append("O99824")
        severe_pe = r.random() < RT.EVENT["severe_preeclampsia"]
        if severe_pe and pdx not in ("O1414", "O1404"):
            sec.append(L.PREECLAMPSIA_DELIVERY)
        pph = r.random() < RT.EVENT["pph"]
        transfusion = pph and r.random() < RT.EVENT["transfusion_given_pph"]
        if pph:
            sec.append(L.PPH)
            if transfusion:
                px.append(L.TRANSFUSION_PX)
        gv = pygrouper.normalize_version(version_for_discharge(d))
        role = "obstetrician" if r.random() < 0.6 else "laborist"
        if not ces and r.random() < 0.25:
            role = "certified nurse midwife"
        mom = {"hospital_id": hid, "state": state, "setting": "obstetric_inpatient", "family": "delivery",
               "template": "births", "service_line": "Women's Services", "age": age, "sex": "F", "payer_id": payer,
               "attending_id": self.ctx.staff.pick(r, hid, role, ("obstetrician", "laborist", "hospitalist")),
               "admit": admit, "discharge": discharge, "d": d, "los": los, "dstat": 1, "open": False, "gv": gv,
               "truth_dx": tidy([[pdx, "Y"]] + [[c, "Y"] for c in sec]), "px": px, "findings": [], "queries": [],
               "method": method, "delivery_ts": delivery, "pph": pph, "transfusion": transfusion,
               "para": r.choices([0, 1, 2, 3], weights=[40, 33, 17, 10])[0], "ga": None}
        for x in mom["truth_dx"]:
            if x[0] == L.PPH:
                x[1] = "N"
        mom["billed_dx"] = [list(x) for x in mom["truth_dx"]]
        mom["ga"] = int(next((c[3:] for c, _ in mom["truth_dx"] if c.startswith("Z3A")), "39"))
        self._birth_errors(mom, severe_pe)
        self.poa(mom)
        base = L.NEWBORN_BASE[method]
        extra = P.weighted(r, L.NEWBORN_EXTRA)[0]
        nb_los = los + (r.randint(2, 9) if extra in ("P0737", "P0738", "P221", "P369", "P704") else 0)
        nb_dx = [[base, None]] + ([[extra, "Y"]] if extra else [])
        baby = {"hospital_id": hid, "state": state, "setting": "newborn", "family": "newborn", "template": "newborn",
                "service_line": "Newborn", "age": 0, "sex": "F" if r.random() < 0.49 else "M", "payer_id": payer,
                "attending_id": self.ctx.staff.pick(r, hid, "neonatologist", ("primary care physician", "hospitalist")),
                "admit": delivery, "discharge": delivery + dt.timedelta(days=nb_los, hours=r.uniform(-3, 4)),
                "d": None, "los": nb_los, "dstat": 1, "open": False, "gv": gv, "truth_dx": nb_dx, "px": [],
                "findings": [], "queries": [], "mother": mom}
        baby["d"] = baby["discharge"].date()
        if baby["d"] > V.WINDOW_END:
            baby["discharge"], baby["open"] = None, True
            baby["d"] = V.NOW.date()
        baby["gv"] = pygrouper.normalize_version(version_for_discharge(baby["d"]))
        baby["billed_dx"] = [list(x) for x in nb_dx]
        mom["baby"] = baby
        if r.random() < RT.EVENT["newborn_mismatch"] and method == "cesarean":
            baby["billed_dx"][0][0] = L.NEWBORN_BASE["vaginal"]
            self._finding(baby, "crossrecord", "record_mismatch", "facility_claim", code_from=L.NEWBORN_BASE["vaginal"],
                          code_to=base, op=("replace", L.NEWBORN_BASE["vaginal"], base), confidence="high",
                          condition="newborn_record",
                          summary="The newborn claim says delivered vaginally; the mother's record shows a cesarean.",
                          rules=[F.rule("GL-CH15-OUTCOME-OF-DELIVERY", fy(d))],
                          quality={"points": 1, "measures": ["Newborn record agrees with the mother's"]},
                          evidence=[{"kind": "account_dx", "label": "Mother's claim: cesarean procedure 10D00Z1"}],
                          paths={"final": "coding_change"})
        return [mom, baby]

    def _birth_errors(self, mom: dict, severe_pe: bool) -> None:
        r, d = self.r, mom["d"]
        billed = mom["billed_dx"]
        fyl = fy(d)
        base_rules = [F.code_set(cm_version(d)), F.grouper(f"msdrg-{mom['gv']}")]
        if mom["pph"]:
            self.ctx.realized.setdefault("pph", [0, 0])
            self.ctx.realized["pph"][0] += 1
            if r.random() < RT.PPH_NOT_CODED:
                self.ctx.realized["pph"][1] += 1
                mom["billed_dx"] = [x for x in billed if x[0] != L.PPH]
                billed = mom["billed_dx"]
                self._finding(mom, "births", "documented_not_coded", "facility_claim", code_to=L.PPH, poa_to="N",
                              op=("add", L.PPH, "N"), confidence="high", condition="postpartum_hemorrhage",
                              summary="The operative note documents a postpartum hemorrhage; O72.1 is missing from the "
                                      "final codes.",
                              rules=[F.rule("GL-PROVIDER-DOCUMENTATION", fyl)] + base_rules,
                              quality=F.quality_for([L.PPH]),
                              evidence=[{"kind": "flowsheet", "label": "Quantitative blood loss 1,100 mL (Simulated)"},
                                        {"kind": "note", "label": "Operative note: uterine atony with hemorrhage"}],
                              paths={"A": "statement found", "B": "QBL over 1,000 mL", "final": "coding_change",
                                     "source": "Nearly 1 in 4 not coded (Griffin 2020)"})
        if severe_pe and r.random() < RT.EVENT["antepartum_on_delivery"]:
            for x in billed:
                if x[0] == L.PREECLAMPSIA_DELIVERY:
                    x[0] = L.PREECLAMPSIA_ANTEPARTUM
                    self._finding(mom, "births", "invalid_for_setting", "facility_claim",
                                  code_from=L.PREECLAMPSIA_ANTEPARTUM, code_to=L.PREECLAMPSIA_DELIVERY,
                                  op=("replace", L.PREECLAMPSIA_ANTEPARTUM, L.PREECLAMPSIA_DELIVERY),
                                  confidence="high", condition="preeclampsia",
                                  summary="O14.13 is an antepartum code; on a delivery admission the childbirth code "
                                          "O14.14 applies.",
                                  rules=[F.rule("GL-CH15-IN-CHILDBIRTH", fyl)] + base_rules,
                                  quality={"points": 0, "measures": []},
                                  evidence=[{"kind": "account_px", "label": "Delivery procedure on the same account"}],
                                  paths={"final": "coding_change"})
                    break
        if r.random() < RT.EVENT["blood_loss_anemia_query"] and "D62" not in {c for c, _ in billed}:
            self._finding(mom, "births", "missing_documentation", "facility_claim", code_to="D62", poa_to="N",
                          op=("add", "D62", "N"), confidence="low", condition="blood_loss_anemia",
                          summary="Hemoglobin fell after delivery with no provider statement of anemia; a compliant "
                                  "query is due.",
                          rules=[F.rule("QUERY-TEMPLATE"), F.rule("GL-PROVIDER-DOCUMENTATION", fyl)] + base_rules,
                          quality=F.quality_for(["D62"]),
                          evidence=[{"kind": "lab", "label": "Hemoglobin 11.4 to 8.6 g/dL (Simulated)"}],
                          paths={"final": "query"})
        if mom["transfusion"]:
            self.ctx.realized.setdefault("bc", [0, 0])
            self.ctx.realized["bc"][0] += 1
            if r.random() < RT.BIRTH_CERT_MISS:
                self.ctx.realized["bc"][1] += 1
                self._finding(mom, "crossrecord", "record_mismatch", "birth_certificate", code_from=None,
                              code_to=L.TRANSFUSION_PX, op=None, confidence="high", condition="maternal_transfusion",
                              summary="The birth certificate worksheet leaves maternal transfusion unchecked; the "
                                      "account carries transfusion 30233N1.",
                              rules=[F.cite("VITAL-NC-WORKSHEET", "2003-revision", "NCHS-WORKSHEET",
                                            "NCHS facility worksheet, maternal morbidity")],
                              quality={"points": 1, "measures": ["Birth certificate maternal morbidity"]},
                              evidence=[{"kind": "account_px", "label": "30233N1 transfusion"}],
                              paths={"final": "birth_certificate_correction"})
        if r.random() < RT.EVENT["parity_mismatch"]:
            self._finding(mom, "crossrecord", "record_mismatch", "ecqm", code_from=None, code_to=None, op=None,
                          confidence="medium", condition="parity",
                          summary="The delivery summary records parity differently from the prenatal record, which "
                                  "moves her in or out of PC-02.",
                          rules=[F.pc02(d.year)],
                          quality={"points": 1, "measures": ["PC-02 cesarean birth"]},
                          evidence=[{"kind": "ob_episode", "label": "Prenatal record parity differs (Simulated)"}],
                          paths={"final": "quality_fix"})


def generate(ctx: P.Ctx) -> dict:
    ip = Inpatient(ctx)
    ip.nondelivery()
    ip.births()
    # Effective event probabilities: published rates are shares of all discharged non-delivery accounts.
    nd = [a for a in ip.accounts if a["setting"] == "inpatient" and not a["open"]]
    lv = ip.lv
    elig_dnc = sum(1 for a in nd if any(lv(c, a["gv"]) in ("CC", "MCC") for c, _ in a["billed_dx"][1:])) / max(len(nd), 1)
    p_eff = {"dnc": min(1.0, RT.EVENT["ip_documented_not_coded"] / max(elig_dnc, 1e-6)),
             "vague": RT.EVENT["ip_too_vague"] * 4.0,
             "unsup": RT.EVENT["ip_coded_unsupported"], "seq": RT.EVENT["ip_sequencing"],
             "qopp": RT.EVENT["ip_query_opportunity"]}
    for a in ip.accounts:
        if a["setting"] != "inpatient":
            continue
        ip.queries(a)
        if a["open"]:
            if ip.r.random() < RT.EVENT["ip_query_opportunity"]:
                ip._query_opportunity(a, [])
            continue
        ip.coding_errors(a, p_eff)
        ip.status(a)
    ctx.realized["p_eff"] = p_eff
    return {"accounts": ip.accounts, "inpatient": ip}
