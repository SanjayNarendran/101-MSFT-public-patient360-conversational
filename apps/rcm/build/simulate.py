"""Simulates the revenue cycle for every account: the chart-linked core (the Epic patients' own visits and stays) and
the system-scale volume. Each account runs through registration, authorization, coding and CDI, claim edits,
submission, adjudication, denials and appeals, underpayments, secondary claims and the patient balance, and is then cut
off at AS_OF so the app sees only what was known that day.

Every behaviour that the app's insights and models find later is a parameter here (the STORY_* constants), so the
patterns are deliberate, not predictions about any actual payer.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import reference as R

ROOT = Path(__file__).resolve().parents[3]
CLARITY = ROOT / "data" / "generated" / "clarity"
DOCS = ROOT / "data" / "generated" / "documents"
CROSSWALK = ROOT / "data" / "generated" / "crosswalk"
RAW = ROOT / "data" / "raw" / "coherent"
SHIFT = pd.Timedelta(weeks=260)

AS_OF = pd.Timestamp(R.AS_OF)
START = pd.Timestamp(R.DATA_START)
DAY = np.timedelta64(1, "D")

# Story parameters (what changed, where and when). Each one is found again by the insights and models.
STORY_UHCMA_LOC = pd.Timestamp("2026-03-02")     # UHC Medicare Advantage starts denying short inpatient stays as observation
STORY_HUMANA_AUTH = pd.Timestamp("2026-02-02")   # Humana MA adds advanced imaging to its prior-auth list
STORY_WESTERN_ED = pd.Timestamp("2025-11-03")    # weekend ED registration at Contoso Western skips eligibility checks
STORY_CARDIO_NCCI = pd.Timestamp("2026-04-01")   # quarterly NCCI update hits cardiology procedure pairs
STORY_CMC_CODING = pd.Timestamp("2026-05-04")    # inpatient coding backlog at Contoso Medical Center (two coder vacancies)
STORY_CNS_CHARGES = pd.Timestamp("2026-04-13")   # CT/MRI technical charges stop posting at North Shore after a CDM change
STORY_CIGNA_RATES = pd.Timestamp("2026-01-01")   # Cigna pays outpatient imaging on the 2025 fee schedule (8.5% low)
STORY_ANTHEM_SLOW = pd.Timestamp("2026-05-01")   # Anthem claim processing slows by about 12 days
CDI_LOW_CAPTURE = {"CSC", "CCI"}                  # CDI coverage gaps at South Coast and Cape and Islands


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def lognorm(rng, median, sigma, n):
    return np.asarray(median) * np.exp(sigma * rng.standard_normal(n))


def days(td):
    return np.nan_to_num(np.round(np.asarray(td, dtype="float64")), nan=0).astype("int64")


def read_clarity(name, **kw):
    return pd.read_csv(CLARITY / f"{name}.csv.gz", **kw)


# --- Reference frames --------------------------------------------------------------------------------------------
def reference_frames(drg_weights: dict[str, float] | None):
    dep = read_clarity("CLARITY_DEP")
    fac = (dep.groupby(["REV_LOC_ID", "REV_LOC_NAME", "CITY"]).size().reset_index()[["REV_LOC_ID", "REV_LOC_NAME", "CITY"]])
    fac["code"] = fac.REV_LOC_NAME.map(lambda n: R.FACILITIES[n]["code"])
    fac["kind"] = fac.REV_LOC_NAME.map(lambda n: R.FACILITIES[n]["kind"])
    fac["share"] = fac.REV_LOC_NAME.map(lambda n: R.FACILITIES[n]["share"])
    fac["base"] = fac.REV_LOC_NAME.map(lambda n: R.FACILITIES[n]["base"])
    fac["markup"] = fac.REV_LOC_NAME.map(lambda n: R.FACILITIES[n]["markup"])
    drg = pd.DataFrame(R.DRGS, columns=["drg", "drg_name", "weight", "gmlos", "service_line", "family", "tier", "share"])
    if drg_weights:
        drg["weight"] = drg.apply(lambda r: drg_weights.get(r.drg, r.weight), axis=1)
    svc = pd.DataFrame(R.SERVICES, columns=["code", "desc", "cls", "service_line", "mcr", "auth", "share"])
    payer = pd.DataFrame(R.PAYERS)
    plans = pd.DataFrame(R.PLANS, columns=["plan_id", "payer_id", "plan_name", "plan_type", "share"])
    ser = read_clarity("CLARITY_SER", dtype={"PROV_ID": str})
    return dict(dep=dep, fac=fac, drg=drg, svc=svc, payer=payer, plans=plans, ser=ser)


# --- Chart-linked core -------------------------------------------------------------------------------------------
def core_accounts(ref, rng) -> pd.DataFrame:
    """One account per billable Epic encounter in the window, with the Synthea payer of that encounter."""
    pat = read_clarity("PATIENT", dtype=str)
    enc = read_clarity("PAT_ENC", parse_dates=["CONTACT_DATE", "APPT_TIME"])
    hsp = read_clarity("PAT_ENC_HSP", parse_dates=["HOSP_ADMSN_TIME", "HOSP_DISCH_TIME"])
    dep = ref["dep"]
    lo, hi = START, AS_OF + pd.Timedelta(hours=23, minutes=59)

    # Synthea payer per encounter, matched on (patient, start time)
    cw = pd.read_csv(CROSSWALK / "patients.csv", usecols=["SYNTHEA_PATIENT_ID", "PAT_ID"])
    syn = pd.read_csv(RAW / "encounters.csv", usecols=["START", "PATIENT", "PAYER"])
    syn["APPT_TIME"] = pd.to_datetime(syn.START, utc=True).dt.tz_localize(None) + SHIFT
    syn = syn[(syn.APPT_TIME >= lo - pd.Timedelta(days=2)) & (syn.APPT_TIME <= hi)]
    syn = syn.merge(cw, left_on="PATIENT", right_on="SYNTHEA_PATIENT_ID")
    payers = pd.read_csv(RAW / "payers.csv", usecols=["Id", "NAME"]) if (RAW / "payers.csv").exists() else None
    if payers is not None:
        syn["PAYER_NAME"] = syn.PAYER.map(payers.set_index("Id").NAME)
    else:
        syn["PAYER_NAME"] = None
    syn = syn.drop_duplicates(["PAT_ID", "APPT_TIME"])[["PAT_ID", "APPT_TIME", "PAYER_NAME"]]

    hsp = hsp[(hsp.HOSP_DISCH_TIME >= lo) & (hsp.HOSP_DISCH_TIME <= hi)]
    ip = hsp.assign(
        patient_class=np.where(hsp.ADT_PAT_CLASS_C == 1, "Inpatient", "Emergency"),
        admit_dt=hsp.HOSP_ADMSN_TIME, disch_dt=hsp.HOSP_DISCH_TIME, DEPARTMENT_ID=hsp.DEPARTMENT_ID,
        prov=hsp.DISCHARGE_PROV_ID.astype(str),
    )[["PAT_ENC_CSN_ID", "PAT_ID", "patient_class", "admit_dt", "disch_dt", "DEPARTMENT_ID", "prov"]]

    op = enc[(enc.APPT_STATUS_C == 2) & enc.ENC_TYPE_C.isin([1003, 101, 2101, 1214, 76])
             & (enc.CONTACT_DATE >= lo) & (enc.CONTACT_DATE <= hi) & ~enc.PAT_ENC_CSN_ID.isin(hsp.PAT_ENC_CSN_ID)]
    op = op.merge(dep[["DEPARTMENT_ID", "SPECIALTY"]], on="DEPARTMENT_ID", how="left")
    op_cls = np.select([(op.ENC_TYPE_C == 1003) & (op.SPECIALTY == "Radiology"), op.ENC_TYPE_C == 1003],
                       ["Outpatient imaging", "Outpatient clinic"], "Professional")
    op = op.assign(patient_class=op_cls, admit_dt=op.APPT_TIME, disch_dt=op.APPT_TIME, prov=op.VISIT_PROV_ID.astype(str))
    op = op[["PAT_ENC_CSN_ID", "PAT_ID", "patient_class", "admit_dt", "disch_dt", "DEPARTMENT_ID", "prov", "ENC_TYPE_C"]]

    acc = pd.concat([ip, op], ignore_index=True)
    # imaging studies with a signed report become their own outpatient imaging accounts (technical component)
    img = pd.read_csv(CROSSWALK / "imaging_orders.csv", parse_dates=["STUDY_DATETIME"],
                      usecols=["PAT_ID", "PAT_ENC_CSN_ID", "ORDER_PROC_ID", "ACC_NUM", "MODALITY", "BODYSITE", "STUDY_DATETIME", "DESCRIPTION"])
    img = img[(img.STUDY_DATETIME >= lo) & (img.STUDY_DATETIME <= hi) & ~img.MODALITY.isin(["SM"])]
    rad = pd.read_csv(DOCS / "document_index.csv", usecols=["DocumentId", "DocumentType", "ORDER_PROC_ID", "Campus", "IsScanned"])
    rad = rad[rad.DocumentType == "Radiology Report"].drop_duplicates("ORDER_PROC_ID")
    img = img.merge(rad[["ORDER_PROC_ID", "DocumentId", "Campus"]], on="ORDER_PROC_ID", how="left")
    img = img[~img.PAT_ENC_CSN_ID.isin(ip.PAT_ENC_CSN_ID)]
    code_map = {("CT", "Chest"): "71260", ("CT", None): "74177", ("MR", "Head"): "70553", ("MR", None): "72148",
                ("MG", None): "77067", ("US", "Heart"): "93306", ("US", None): "76700", ("BMD", None): "77080",
                ("DX", "Chest"): "71046", ("CR", "Chest"): "71046", ("PT", None): "78815"}

    def img_code(m, b):
        return code_map.get((m, b)) or code_map.get((m, None)) or "73030"

    img_acc = pd.DataFrame({
        "PAT_ENC_CSN_ID": img.PAT_ENC_CSN_ID, "PAT_ID": img.PAT_ID, "patient_class": "Outpatient imaging",
        "admit_dt": img.STUDY_DATETIME, "disch_dt": img.STUDY_DATETIME, "DEPARTMENT_ID": np.nan, "prov": "",
        "proc_code": [img_code(m, b if isinstance(b, str) else None) for m, b in zip(img.MODALITY, img.BODYSITE)],
        "order_proc_id": img.ORDER_PROC_ID, "accession": img.ACC_NUM, "report_doc_id": img.DocumentId,
        "study_desc": img.DESCRIPTION, "imaging_campus": img.Campus,
    })
    acc = pd.concat([acc, img_acc], ignore_index=True)
    acc = acc[~((acc.patient_class == "Outpatient imaging") & acc.proc_code.isna())]  # radiology visits replaced by studies

    acc = acc.merge(syn, left_on=["PAT_ID", "admit_dt"], right_on=["PAT_ID", "APPT_TIME"], how="left").drop(columns="APPT_TIME")
    acc = acc.merge(dep[["DEPARTMENT_ID", "DEPARTMENT_NAME", "REV_LOC_NAME"]], on="DEPARTMENT_ID", how="left")
    # imaging-only accounts take the campus that read the study
    acc["REV_LOC_NAME"] = acc.REV_LOC_NAME.fillna(acc.get("imaging_campus"))
    acc["REV_LOC_NAME"] = acc.REV_LOC_NAME.fillna("CONTOSO MEDICAL CENTER")
    p = pat.set_index("PAT_ID")
    acc["patient_name"] = acc.PAT_ID.map(p.PAT_FIRST_NAME) + " " + acc.PAT_ID.map(p.PAT_LAST_NAME)
    acc["mrn"] = acc.PAT_ID.map(p.PAT_MRN_ID)
    acc["birth_date"] = pd.to_datetime(acc.PAT_ID.map(p.BIRTH_DATE))
    acc["sex"] = acc.PAT_ID.map(p.SEX_C).map({"1": "F", "2": "M"}).fillna("U")
    acc["zip"] = acc.PAT_ID.map(p.ZIP).astype(str).str[:5]
    acc["age"] = ((acc.admit_dt - acc.birth_date).dt.days // 365.25).astype(int)
    acc["chart_linked"] = True
    acc["los"] = np.maximum(0, ((acc.disch_dt.dt.normalize() - acc.admit_dt.dt.normalize()) / DAY).astype(int))
    acc.loc[acc.patient_class == "Inpatient", "los"] = acc.loc[acc.patient_class == "Inpatient", "los"].clip(lower=1)

    # payer: Synthea's payer for the encounter, split Medicare into Traditional and Medicare Advantage
    pid = acc.PAYER_NAME.map(R.SYNTHEA_PAYER)
    u = rng.random(len(acc))
    ma_pick = np.select([u < 0.18, u < 0.29, u < 0.37], [R.UHC_MA, R.HUM_MA, R.AET_MA], R.MCR)
    pid = np.where((pid == R.MCR) & (acc.age >= 65), ma_pick, pid)
    pid = np.where((pid == R.HUM_MA) & (acc.age < 65), R.UHC, pid)
    pid = np.where((pid == R.MCD) & (rng.random(len(acc)) < 0.4), R.UHC_CP, pid)
    fallback = np.where(acc.age >= 65, R.MCR, R.BCBS)
    acc["payer_id"] = pd.Series(pid).fillna(pd.Series(fallback)).astype(int).values
    acc["dual"] = (acc.PAYER_NAME == "Dual Eligible").values
    return acc


# --- System-scale volume -----------------------------------------------------------------------------------------
def _daily_counts(rng, cls: str, annual: float) -> pd.Series:
    d = pd.date_range(START, AS_OF, freq="D")
    if cls in ("Inpatient", "Observation", "Emergency"):
        dow = np.array([1.05, 1.03, 1.0, 1.0, 1.0, 0.95, 0.97])
        mon = np.array([1.09, 1.07, 1.03, 0.99, 0.98, 0.95, 0.93, 0.94, 0.98, 1.0, 1.01, 1.04])
    else:
        dow = np.array([1.22, 1.2, 1.16, 1.16, 1.08, 0.12, 0.06])
        mon = np.array([0.93, 0.97, 1.02, 1.0, 1.0, 0.97, 0.93, 0.95, 1.0, 1.03, 1.02, 1.08])
    w = np.asarray(dow[d.dayofweek] * mon[d.month - 1] * (1 + 0.032 * np.asarray((d - START).days) / 365.0), dtype=float)
    hol = np.isin(d.strftime("%m-%d"), ["01-01", "07-04", "12-25", "11-27", "11-28", "05-26", "09-01"])
    if cls not in ("Inpatient", "Observation", "Emergency"):
        w = np.where(hol, w * 0.15, w)
    lam = annual / 365.0 * w / w.mean()
    return pd.Series(rng.poisson(lam), index=d)


def volume_accounts(ref, rng) -> pd.DataFrame:
    fac, drg, svc, ser, dep = ref["fac"], ref["drg"], ref["svc"], ref["ser"], ref["dep"]
    frames = []
    for cls, cfg in R.CLASSES.items():
        counts = _daily_counts(rng, cls, cfg["annual"])
        dates = np.repeat(counts.index.values, counts.values)
        n = len(dates)
        f = pd.DataFrame({"patient_class": cls, "svc_date": dates})
        # facility: the academic center carries the complex work
        fshare = fac.share.values.copy()
        if cls in ("Infusion and oncology", "Outpatient surgery"):
            fshare = fshare * np.where(fac.code == "CMC", 1.35, 0.92)
        f["REV_LOC_NAME"] = rng.choice(fac.REV_LOC_NAME.values, n, p=fshare / fshare.sum())
        if cls == "Inpatient":
            pick = rng.choice(len(drg), n, p=(drg.share / drg.share.sum()).values)
            f["drg"] = drg.drg.values[pick]
            # academic-only DRGs move to the medical center
            amc_only = np.isin(f.drg, ["014", "652", "216", "003", "266", "267", "025", "834", "790"])
            f.loc[amc_only, "REV_LOC_NAME"] = "CONTOSO MEDICAL CENTER"
            gm = drg.gmlos.values[pick]
            f["los"] = np.maximum(1, np.round(lognorm(rng, gm * 0.92, 0.5, n))).astype(int)
            # one- and two-day stays only where the DRG's typical stay is short (these are the stays payers review as observation)
            can_short = gm <= 4.5
            short = can_short & (rng.random(n) < min(0.6, 0.16 / max(can_short.mean(), 0.01)))
            f.loc[short, "los"] = rng.integers(1, 3, short.sum())
            f["los"] = np.where(gm > 4.5, np.maximum(f.los.values, np.floor(gm * 0.5)), f.los.values).astype(int)
        else:
            s = svc[svc.cls == cls]
            pick = rng.choice(len(s), n, p=(s.share / s.share.sum()).values)
            f["proc_code"] = s.code.values[pick]
            f["los"] = 1 if cls == "Observation" else 0
        age65 = rng.random(n) < cfg["age65"]
        if cls == "Inpatient":
            sl = f.drg.map(drg.set_index("drg").service_line)
            age65 = np.where(sl.isin(["Obstetrics", "Newborn"]), False, age65)
        age = np.where(age65, rng.integers(65, 96, n), rng.integers(18, 65, n))
        if cls == "Inpatient":
            age = np.where(f.drg == "795", 0, np.where(f.drg == "790", 0, age))
        f["age"] = age
        frames.append(f)
    v = pd.concat(frames, ignore_index=True)
    n = len(v)

    # payer by age band
    def draw(mix, m):
        ids = np.array(list(mix.keys()))
        w = np.array(list(mix.values()), dtype=float)
        return rng.choice(ids, m, p=w / w.sum())

    old = v.age >= 65
    pid = np.empty(n, dtype=int)
    pid[old.values] = draw(R.MIX_65_PLUS, old.sum())
    pid[~old.values] = draw(R.MIX_UNDER_65, (~old).sum())
    v["payer_id"] = pid
    v["dual"] = (v.payer_id == R.MCR) & (rng.random(n) < 0.17)

    # time of day and admit/discharge stamps
    hours = np.where(v.patient_class.isin(["Inpatient", "Observation", "Emergency"]), rng.integers(0, 24, n), rng.integers(7, 18, n))
    v["admit_dt"] = pd.to_datetime(v.svc_date) + pd.to_timedelta(hours, unit="h") + pd.to_timedelta(rng.integers(0, 60, n), unit="m")
    v["disch_dt"] = v.admit_dt + pd.to_timedelta(v.los, unit="D")
    v.loc[v.patient_class == "Emergency", "disch_dt"] = v.admit_dt + pd.to_timedelta(rng.integers(2, 9, n), unit="h")
    v = v[v.disch_dt <= AS_OF + pd.Timedelta(hours=23)].reset_index(drop=True)
    n = len(v)

    # synthetic patients (no clinical record): names, MRNs, ZIPs from the Epic patients' ZIPs
    zips = read_clarity("PATIENT", dtype=str).ZIP.astype(str).str[:5].values
    v["PAT_ID"] = "V" + pd.Series(rng.permutation(np.arange(1_000_001, 1_000_001 + n))).astype(str).values
    v["patient_name"] = rng.choice(R.FIRST_NAMES, n) + " " + rng.choice(R.LAST_NAMES, n)
    v["mrn"] = pd.Series(rng.integers(30_000_000, 39_999_999, n)).astype(str).values
    v["sex"] = np.where(rng.random(n) < 0.53, "F", "M")
    v.loc[v.drg.isin(["807", "806", "788", "787"]) if "drg" in v else False, "sex"] = "F"
    v["zip"] = rng.choice(zips, n)
    v["chart_linked"] = False
    v["PAT_ENC_CSN_ID"] = pd.array([pd.NA] * n, dtype="Int64")
    # attending: an Epic provider from the same campus when one exists
    sp = ser.merge(dep[["DEPARTMENT_ID", "REV_LOC_NAME"]], left_on="PRIMARY_DEPT_ID", right_on="DEPARTMENT_ID", how="left")
    by_fac = {k: g.PROV_ID.values for k, g in sp.dropna(subset=["REV_LOC_NAME"]).groupby("REV_LOC_NAME")}
    v["prov"] = [by_fac[f][i % len(by_fac[f])] for f, i in zip(v.REV_LOC_NAME, rng.integers(0, 10_000, n))]
    return v


# --- Assemble, price, and run the cycle --------------------------------------------------------------------------
def assemble(ref, core: pd.DataFrame, vol: pd.DataFrame, rng) -> pd.DataFrame:
    drg, svc, fac = ref["drg"], ref["svc"], ref["fac"]
    core = core.copy()
    # core inpatient DRGs from department, diagnosis and LOS (Synthea stays are short and often lack a principal dx)
    ipm = core.patient_class == "Inpatient"
    dname = core.DEPARTMENT_NAME.fillna("")
    fam_pick = np.where(dname.str.contains("LABOR"), "VAG", np.where(dname.str.contains("BEHAVIORAL"), "PSY",
                        np.where(dname.str.contains("INTENSIVE"), "SEPSIS", "")))
    med_drgs = drg[drg.service_line.isin(["Medicine", "Cardiology", "Pulmonary", "Nephrology", "Gastroenterology", "Neurosciences", "Oncology"])
                   & ~drg.family.isin(["BMT", "LEUK", "KTX", "TRACH", "VENT", "SEPSIS_MV"])]
    pick = rng.choice(len(med_drgs), ipm.sum(), p=(med_drgs.share / med_drgs.share.sum()).values)
    core.loc[ipm, "drg"] = med_drgs.drg.values[pick]
    fam_first = {"VAG": "807", "PSY": "885", "SEPSIS": "871"}
    for fam, code in fam_first.items():
        core.loc[ipm & (fam_pick == fam), "drg"] = code
    core.loc[core.patient_class == "Emergency", "proc_code"] = rng.choice(["99283", "99284", "99285", "99282"], (core.patient_class == "Emergency").sum(), p=[0.35, 0.38, 0.17, 0.10])
    pbm = core.patient_class == "Professional"
    enc_t = core.get("ENC_TYPE_C")
    core.loc[pbm, "proc_code"] = np.where(enc_t[pbm] == 76, "99442", rng.choice(["99213", "99214", "99215", "99204"], pbm.sum(), p=[0.42, 0.40, 0.10, 0.08]))
    clm = core.patient_class == "Outpatient clinic"
    core.loc[clm, "proc_code"] = rng.choice(["G0463", "36415", "97110"], clm.sum(), p=[0.7, 0.2, 0.1])
    core["svc_date"] = core.admit_dt.dt.normalize()

    cols = ["PAT_ID", "PAT_ENC_CSN_ID", "patient_name", "mrn", "sex", "zip", "age", "chart_linked", "patient_class",
            "REV_LOC_NAME", "drg", "proc_code", "admit_dt", "disch_dt", "los", "payer_id", "dual", "prov",
            "order_proc_id", "accession", "report_doc_id", "study_desc"]
    for c in cols:
        if c not in vol:
            vol[c] = np.nan
        if c not in core:
            core[c] = np.nan
    a = pd.concat([core[cols], vol[cols]], ignore_index=True)
    a = a.sort_values(["disch_dt", "PAT_ID"], kind="mergesort").reset_index(drop=True)
    n = len(a)
    a["bill_system"] = np.where(a.patient_class == "Professional", "PB", "HB")
    a["account_id"] = np.where(a.bill_system == "HB", 4_000_000_000, 5_000_000_000) + np.arange(1, n + 1)
    fi = fac.set_index("REV_LOC_NAME")
    a["facility_code"] = a.REV_LOC_NAME.map(fi.code)
    a["facility_kind"] = a.REV_LOC_NAME.map(fi.kind)
    a["payer_name"] = a.payer_id.map({p["id"]: p["name"] for p in R.PAYERS})
    a["fin_class"] = a.payer_id.map({p["id"]: R.FIN_CLASSES[p["fc"]] for p in R.PAYERS})

    # plan
    plans = ref["plans"]
    plan_id = np.zeros(n, dtype=int)
    for pid, g in plans.groupby("payer_id"):
        m = (a.payer_id == pid).values
        plan_id[m] = rng.choice(g.plan_id.values, m.sum(), p=(g.share / g.share.sum()).values)
    a["plan_id"] = plan_id
    a["plan_type"] = a.plan_id.map(plans.set_index("plan_id").plan_type)

    # DRG and service attributes
    di = drg.set_index("drg")
    a["drg_name"] = a.drg.map(di.drg_name)
    a["drg_weight"] = a.drg.map(di.weight)
    a["drg_family"] = a.drg.map(di.family)
    a["drg_tier"] = a.drg.map(di.tier)
    si = svc.drop_duplicates("code").set_index("code")
    extra = {"77080": ("Bone density scan (DXA)", "Imaging", 85, ""), "73030": ("Extremity X-ray, 2 views", "Imaging", 65, "")}
    a["proc_desc"] = a.proc_code.map(si.desc)
    a["service_line"] = np.where(a.patient_class == "Inpatient", a.drg.map(di.service_line), a.proc_code.map(si.service_line))
    a["auth_group"] = a.proc_code.map(si.auth).fillna("")
    mcr = a.proc_code.map(si.mcr)
    for code, (desc, sl, pay, auth) in extra.items():
        m = a.proc_code == code
        a.loc[m, "proc_desc"], a.loc[m, "service_line"] = desc, sl
        mcr = mcr.where(~m, pay)
    a["service_line"] = a.service_line.fillna("Primary care")
    a.loc[a.patient_class == "Inpatient", "proc_desc"] = a.drg_name
    a["attending_prov_id"] = a.prov.astype(str)
    ser = ref["ser"].set_index("PROV_ID")
    a["attending_name"] = a.attending_prov_id.map(ser.PROV_NAME)
    a["department"] = a.facility_code + " " + a.patient_class.map({
        "Inpatient": "INPATIENT", "Observation": "OBSERVATION", "Emergency": "EMERGENCY DEPT", "Outpatient surgery": "SURGERY CENTER",
        "Outpatient imaging": "RADIOLOGY", "Infusion and oncology": "INFUSION CENTER", "Outpatient clinic": "HOSPITAL CLINICS",
        "Professional": "PHYSICIAN GROUP"})

    # pricing
    base = a.REV_LOC_NAME.map(fi.base)
    markup = a.REV_LOC_NAME.map(fi.markup)
    noise = np.exp(0.12 * rng.standard_normal(n))
    is_ip = (a.patient_class == "Inpatient").values
    outlier = np.where(is_ip & (a.los > a.drg.map(di.gmlos).fillna(3) * 2.5), 1 + 0.25 * (a.los / a.drg.map(di.gmlos).fillna(3) - 2.5).clip(0, 6), 1.0)
    medicare = np.where(is_ip, base * a.drg_weight * outlier, mcr.fillna(150) * noise * np.where(a.facility_code == "CMC", 1.08, 1.0))
    cls_markup = a.patient_class.map({"Inpatient": 1.0, "Observation": 1.15, "Emergency": 1.25, "Outpatient surgery": 1.05,
                                      "Outpatient imaging": 1.45, "Infusion and oncology": 1.1, "Outpatient clinic": 1.2, "Professional": 0.78})
    a["medicare_ref"] = np.round(medicare, 2)
    a["gross_charges"] = np.round(medicare * markup * cls_markup * np.exp(0.15 * rng.standard_normal(n)), 2)
    grp = a.patient_class.map({k: v["group"] for k, v in R.CLASSES.items()}).values
    mult = np.array([[p["mult"][g] for g in range(3)] for p in R.PAYERS])
    pidx = a.payer_id.map({p["id"]: i for i, p in enumerate(R.PAYERS)}).values
    a["group"] = grp
    expected = medicare * mult[pidx, grp] * np.exp(0.03 * rng.standard_normal(n))
    self_pay = (a.payer_id == R.SELF).values
    expected = np.where(self_pay, a.gross_charges * 0.38, expected)
    a["expected_allowed"] = np.round(np.minimum(expected, a.gross_charges), 2)

    # patient responsibility under the benefit plan
    month = a.disch_dt.dt.month.values
    ded_left = np.clip(1 - (month - 1) / 12 * rng.uniform(0.6, 1.5, n), 0.05, 1)
    allowed = a.expected_allowed.values
    pt = a.plan_type.values
    yr = a.disch_dt.dt.year.values
    part_a = np.select([yr == 2024, yr == 2025], [1632, 1676], 1736)
    copay = a.patient_class.map({"Inpatient": 500, "Observation": 250, "Emergency": 250, "Outpatient surgery": 250, "Outpatient imaging": 100,
                                 "Infusion and oncology": 50, "Outpatient clinic": 30, "Professional": 30}).values
    ma_copay = a.patient_class.map({"Inpatient": 1500, "Observation": 300, "Emergency": 110, "Outpatient surgery": 350, "Outpatient imaging": 150,
                                    "Infusion and oncology": 400, "Outpatient clinic": 20, "Professional": 35}).values
    ded = np.where(pt == "HDHP", 3400, 1500) * ded_left
    coins = np.minimum(allowed, ded) + 0.2 * np.maximum(allowed - ded, 0)
    resp = np.select(
        [pt == "Medicare FFS", np.isin(pt, ["MA HMO", "MA PPO"]), np.isin(pt, ["Medicaid FFS", "Medicaid MCO"]), pt == "HMO",
         np.isin(pt, ["PPO", "HDHP"]), pt == "Workers' comp", pt == "Self-pay"],
        [np.where(is_ip, part_a, 0.2 * allowed), np.minimum(ma_copay, allowed * 0.5), np.minimum(3.0, allowed), np.minimum(copay, allowed),
         np.minimum(coins, 4500), 0, allowed], 0)
    a["patient_resp"] = np.round(np.minimum(resp, allowed), 2)
    a["secondary_payer_id"] = 0
    has_sec = (a.payer_id == R.MCR).values & ((rng.random(n) < 0.72) | a.dual.fillna(False).values)
    sec_pick = np.where(a.dual.fillna(False).values, R.MCD, np.where(rng.random(n) < 0.56, R.BCBS, R.UHC))
    a.loc[has_sec, "secondary_payer_id"] = sec_pick[has_sec]

    # ADI-style deprivation decile and portal activation (patient engagement)
    zip_hash = pd.util.hash_array(a.zip.astype(str).values) % 1000
    a["adi_decile"] = np.clip((zip_hash % 10) + 1 + np.where(a.fin_class.isin(["Medicaid", "Managed Medicaid", "Self-pay"]), 2, 0), 1, 10)
    a["portal_active"] = rng.random(n) < np.where(a.age >= 65, 0.55, 0.72)
    return a


def front_end(a: pd.DataFrame, rng) -> pd.DataFrame:
    n = len(a)
    cls = a.patient_class.values
    payer = a.payer_id.values
    managed = ~np.isin(payer, [R.MCR, R.SELF, R.MCD, R.WC])
    scheduled = np.isin(cls, ["Outpatient surgery", "Outpatient imaging", "Infusion and oncology", "Outpatient clinic"]) | (
        (cls == "Inpatient") & a.drg_family.isin(["JOINT", "SPINE", "CSPINE", "TAVR", "VALVE", "BMT", "KTX", "CHOLE", "BOWEL", "CHEMO"]).values)
    lead = np.where(scheduled, np.maximum(0, np.round(lognorm(rng, 9, 0.8, n))), 0).astype(int)
    a["sched_lead_days"] = lead
    auth_req = np.where(cls == "Inpatient", managed, (a.auth_group.values == "AUTH") & managed)
    # Humana MA adds advanced imaging to its prior-auth list; registration staff miss it at first
    hum_img = (payer == R.HUM_MA) & (cls == "Outpatient imaging") & np.isin(a.proc_code.values, ["70553", "72148", "73721", "71260", "74177", "78815"])
    auth_req = auth_req | (hum_img & (a.disch_dt.values >= STORY_HUMANA_AUTH.to_datetime64()))
    p_missing = np.where(cls == "Inpatient", np.where(scheduled, 0.03, 0.06), np.where(lead < 3, 0.11, 0.035))
    t_h = (a.disch_dt.values - STORY_HUMANA_AUTH.to_datetime64()) / DAY
    p_missing = np.where(hum_img & (t_h >= 0), np.clip(0.48 - 0.0008 * t_h, 0.34, 0.48), p_missing)
    u = rng.random(n)
    a["auth_required"] = auth_req
    a["auth_status"] = np.where(~auth_req, "Not required", np.where(u < p_missing, "Missing", np.where(u < p_missing + 0.012, "Denied", "Approved")))
    # eligibility checks; Contoso Western ED weekend registrations skip RTE after a staffing change
    p_ver = np.select([cls == "Emergency", cls == "Inpatient", cls == "Professional"], [0.86, 0.93, 0.95], 0.96)
    wknd = a.admit_dt.dt.dayofweek.values >= 5
    hr = a.admit_dt.dt.hour.values
    off_hours = wknd | (hr >= 19) | (hr < 7)
    west = (a.facility_code.values == "CWH") & (cls == "Emergency") & off_hours & (a.admit_dt.values >= STORY_WESTERN_ED.to_datetime64())
    p_ver = np.where(west, 0.5, p_ver)
    verified = rng.random(n) < p_ver
    p_err = np.where(verified, 0.012, np.where(west, 0.31, 0.16))
    p_err = np.where(payer == R.SELF, 0.0, p_err)
    reg_err = rng.random(n) < p_err
    a["elig_verified"] = verified
    a["registration_error"] = np.where(reg_err, rng.choice(["Coverage terminated", "Wrong payer selected", "Subscriber ID mismatch", "Missing secondary coverage"], n, p=[0.36, 0.26, 0.26, 0.12]), "")
    a["estimate_given"] = scheduled & (rng.random(n) < np.where(a.fin_class.values == "Commercial", 0.64, 0.41))
    # point-of-service cash: copays at clinic visits, deposits against the estimate for scheduled services, little in the ED
    pr_ = a.patient_resp.values
    copay = np.isin(cls, ["Professional", "Outpatient clinic"]) & (rng.random(n) < 0.62)
    deposit = a.estimate_given.values & (rng.random(n) < 0.58)
    ed_pos = (cls == "Emergency") & (rng.random(n) < 0.12)
    pos = np.select([deposit, copay, ed_pos], [np.minimum(pr_ * 0.75, 1500), np.minimum(pr_, 45), np.minimum(pr_, 100)], 0)
    a["pos_collected"] = np.round(np.where(payer == R.SELF, np.where(deposit | copay, np.minimum(a.expected_allowed.values * 0.2, 500), 0), pos), 2)
    return a


def mid_cycle(a: pd.DataFrame, rng) -> pd.DataFrame:
    n = len(a)
    cls = a.patient_class.values
    is_ip = cls == "Inpatient"
    disch = a.disch_dt.values.astype("datetime64[ns]")
    fac = a.facility_code.values

    # CDI: latent missing CC/MCC; low CDI coverage at two hospitals
    upgradable = a.drg.map(lambda d: R.DRG_UPGRADE.get(d) is not None if isinstance(d, str) else False).values & is_ip
    low = np.isin(fac, list(CDI_LOW_CAPTURE))
    true_opp = upgradable & (rng.random(n) < np.where(low, 0.22, 0.13))
    reviewed = is_ip & (rng.random(n) < np.where(low, 0.22, 0.58))
    queried = true_opp & reviewed & (rng.random(n) < 0.82)
    agreed = queried & (rng.random(n) < 0.74)
    a["cdi_reviewed"] = reviewed
    a["cdi_query"] = queried
    a["cdi_outcome"] = np.where(queried, np.where(agreed, "Agreed", np.where(rng.random(n) < 0.5, "Disagreed", "No response")), "")
    a["cdi_query_days"] = np.where(queried, np.round(lognorm(rng, 2.5, 0.6, n)), 0).astype(int)
    a["drg_initial"] = a.drg
    up = a.drg.map(R.DRG_UPGRADE)
    a.loc[agreed, "drg"] = up[agreed]
    a["cdi_missed"] = true_opp & ~agreed   # opportunity left on the table (found later by the models)
    # clinical indicators that support the opportunity (what the NLP and lab rules read)
    ind = np.where(true_opp, rng.choice(["Acute kidney injury", "Acute on chronic systolic heart failure", "Severe malnutrition", "Acute respiratory failure",
                                         "Sepsis with organ dysfunction", "Hyponatremia", "Acute blood loss anemia", "Morbid obesity (BMI 40+)"], n,
                                        p=[0.2, 0.15, 0.12, 0.13, 0.1, 0.12, 0.1, 0.08]), "")
    a["cdi_indicator"] = ind

    # coding lag (inpatient), with a backlog at the medical center from May 2026
    t = (disch - STORY_CMC_CODING.to_datetime64()) / DAY
    backlog = (fac == "CMC") & (t >= 0)
    med = np.where(backlog, 2.4 + np.clip(t, 0, 80) * 0.072, 2.4)
    coding_days = np.where(is_ip, np.round(lognorm(rng, med, 0.55, n)), np.where(cls == "Outpatient surgery", np.round(lognorm(rng, 1.6, 0.5, n)), 0))
    a["coding_days"] = coding_days.astype(int) + a.cdi_query_days.values
    # PB charge lag by provider (some providers close notes late)
    slow_prov = (pd.util.hash_array(a.attending_prov_id.astype(str).values) % 100) < 14
    charge_lag = np.where(cls == "Professional", np.round(lognorm(rng, np.where(slow_prov, 6.5, 1.4), 0.55, n)), np.where(is_ip, 1, np.round(lognorm(rng, 1.0, 0.5, n))))
    a["charge_lag_days"] = charge_lag.astype(int)
    a["slow_charge_provider"] = slow_prov & (cls == "Professional")

    # missing charges: CT/MRI technical charges stop posting at North Shore after a CDM change
    cns = (fac == "CNS") & (cls == "Outpatient imaging") & np.isin(a.proc_code.values, ["70450", "71260", "74177", "70553", "72148", "73721", "78815"])
    p_miss = np.where(cns & (disch >= STORY_CNS_CHARGES.to_datetime64()), 0.42, 0.004)
    p_miss = np.where(np.isin(cls, ["Outpatient imaging", "Infusion and oncology", "Outpatient surgery"]), p_miss, 0.0)
    missing = rng.random(n) < p_miss
    a["charge_missing"] = missing
    a["late_charge"] = (rng.random(n) < np.where(is_ip, 0.05, 0.02)) & ~missing

    bill_hold = np.select([is_ip, a.bill_system.values == "PB"], [3, 1], 2)
    ready = np.maximum(bill_hold, a.charge_lag_days.values) + np.where(is_ip, np.maximum(0, a.coding_days.values - 1), a.coding_days.values)
    # claim scrubber edits
    cardio = np.isin(a.service_line.values, ["Cardiology"]) & np.isin(cls, ["Outpatient surgery", "Professional", "Outpatient imaging"])
    p_edit = np.select([is_ip, cls == "Professional"], [0.21, 0.10, ], 0.16) + np.where(a.registration_error.values != "", 0.2, 0)
    p_edit = p_edit + np.where(cardio & (disch >= STORY_CARDIO_NCCI.to_datetime64()), 0.3, 0)
    edit = rng.random(n) < p_edit
    a["claim_edit"] = edit
    a["edit_type"] = np.where(edit, np.where(cardio & (disch >= STORY_CARDIO_NCCI.to_datetime64()) & (rng.random(n) < 0.7), "NCCI procedure-to-procedure",
                                             rng.choice(["Missing or invalid modifier", "Diagnosis does not support procedure", "Registration data missing",
                                                         "Invalid revenue code and HCPCS pair", "Medically unlikely edit (units)", "Attending NPI missing"], n,
                                                        p=[0.22, 0.18, 0.2, 0.15, 0.13, 0.12])), "")
    a["edit_overridden"] = edit & (rng.random(n) < np.where(a.edit_type.values == "NCCI procedure-to-procedure", 0.62, 0.12))
    edit_days = np.where(edit, np.round(lognorm(rng, 1.8, 0.7, n)), 0)
    a["edit_days"] = edit_days.astype(int)
    reject = rng.random(n) < (0.028 + np.where(a.registration_error.values != "", 0.12, 0))
    a["ch_rejected"] = reject
    a["reject_days"] = np.where(reject, np.round(lognorm(rng, 2.6, 0.6, n)), 0).astype(int)
    a["final_bill_dt"] = disch.astype("datetime64[D]") + (ready + edit_days).astype(int) * DAY
    a.loc[missing, "final_bill_dt"] = pd.NaT
    a.loc[(a.payer_id == R.SELF).values, "final_bill_dt"] = a.loc[(a.payer_id == R.SELF).values, "disch_dt"].dt.normalize() + pd.Timedelta(days=4)
    a["submit_dt"] = a.final_bill_dt
    a["accept_dt"] = a.final_bill_dt + pd.to_timedelta(np.where(reject, a.reject_days + 1, 1), unit="D")
    return a


def adjudicate(a: pd.DataFrame, rng):
    """Primary claims: denial model, category, payment, underpayments. Returns (accounts, claims, denials)."""
    n = len(a)
    billed = a.final_bill_dt.notna().values & (a.payer_id.values != R.SELF)
    cls = a.patient_class.values
    payer = a.payer_id.values
    grp = a.group.values
    disch = a.disch_dt.values.astype("datetime64[ns]")
    pidx = a.payer_id.map({p["id"]: i for i, p in enumerate(R.PAYERS)}).values
    base_rate = np.array([[p["denial"][g] for g in range(3)] for p in R.PAYERS])[pidx, grp]
    logit = np.log(np.maximum(base_rate, 1e-4) / (1 - np.maximum(base_rate, 1e-4))) - 0.3
    f_auth = (a.auth_status.values == "Missing") | (a.auth_status.values == "Denied")
    f_elig = ~a.elig_verified.values
    f_reg = a.registration_error.values != ""
    f_override = a.edit_overridden.values
    f_cdi = a.cdi_missed.values
    f_complex = (a.drg_weight.fillna(0).values > 2.5) | (a.gross_charges.values > np.nanpercentile(a.gross_charges.values, 95))
    short_ip = (cls == "Inpatient") & (a.los.values <= 2)
    t_loc = (disch - STORY_UHCMA_LOC.to_datetime64()) / DAY
    f_loc = short_ip & (payer == R.UHC_MA) & (t_loc >= 0)
    cardio = (a.edit_type.values == "NCCI procedure-to-procedure")
    t_ncci = (disch - STORY_CARDIO_NCCI.to_datetime64()) / DAY
    logit += 2.6 * f_auth + 0.9 * f_elig + 2.2 * f_reg + 1.6 * f_override + 0.7 * f_cdi + 0.45 * f_complex
    logit += np.where(f_loc, np.clip(1.2 + t_loc / 18, 1.2, 2.6), 0)
    logit += np.where(short_ip & np.isin(payer, [R.HUM_MA, R.AET_MA, R.UHC_CP]), 0.35, 0)
    logit += np.where(cardio & (t_ncci >= 0), 1.1, 0)
    logit += np.where(a.late_charge.values, 0.3, 0)
    # payer policies differ by service line and procedure (learnable interactions), rushed scheduling and long coding raise risk
    prng = np.random.default_rng(R.SEED + 99)
    lines = sorted(a.service_line.dropna().unique())
    eff = {(p["id"], sl): prng.normal(0, 0.9) for p in R.PAYERS for sl in lines}
    # centre each payer's effects on its own claims so the payer-level denial rates stay as configured
    for p_ in R.PAYERS:
        m_ = payer == p_["id"]
        if m_.any():
            shift = np.mean([eff[(p_["id"], s_)] for s_ in a.service_line.values[m_][:20000]])
            for sl in lines:
                eff[(p_["id"], sl)] -= shift
    logit += np.array([eff.get((p_, s_), 0.0) for p_, s_ in zip(payer, a.service_line.values)])
    codes = sorted(set(a.proc_code.dropna().astype(str)) | set(a.drg.dropna().astype(str)))
    ceff = {c: prng.normal(0, 0.8) for c in codes}
    key = np.where(cls == "Inpatient", a.drg.astype(str).values, a.proc_code.astype(str).values)
    cshift = np.mean([ceff.get(k, 0.0) for k in key[:50000]])
    ceff = {c: v - cshift for c, v in ceff.items()}
    logit += np.array([ceff.get(k, 0.0) for k in key])
    logit += np.where((a.sched_lead_days.values > 0) & (a.sched_lead_days.values < 3), 0.55, 0)
    logit += np.where((cls == "Inpatient") & (a.coding_days.values > 6), 0.35, 0)
    logit += np.where((cls == "Emergency") & (a.admit_dt.dt.dayofweek.values >= 5), 0.2, 0)
    logit += 0.25 * rng.standard_normal(n) - 0.55
    lag_days = days((a.submit_dt.values.astype("datetime64[ns]") - disch) / DAY)
    tf = a.payer_id.map({p["id"]: p["tf"] for p in R.PAYERS}).values
    timely = billed & (lag_days > tf)
    p_den = sigmoid(logit)
    denied = billed & ((rng.random(n) < p_den) | timely)
    a["true_denial_p"] = np.round(p_den, 4)

    # category: risk factors steer the category, base weights otherwise
    cats = [c[0] for c in R.DENIAL_CATEGORIES]
    W = np.tile(np.array([0.16, 0.08, 0.14, 0.0, 0.17, 0.25, 0.01, 0.06, 0.07, 0.03]), (n, 1))
    W[:, 3] = np.where(cls == "Inpatient", 0.03, 0.0)
    W[:, 0] *= np.where(f_elig, 5, 1) * np.where(f_reg, 8, 1)
    W[:, 5] *= np.where(f_reg, 2, 1)
    W[:, 1] *= np.where(f_auth, 40, 1)
    W[:, 2] *= np.where(f_cdi | f_complex, 3, 1)
    W[:, 3] *= np.where(f_loc, 60, np.where(short_ip, 4, 1))
    W[:, 4] *= np.where(f_override, 9, 1) * np.where(cardio & (t_ncci >= 0), 6, 1)
    W[:, 6] = np.where(timely, 1e6, W[:, 6])
    cum = np.cumsum(W / W.sum(axis=1, keepdims=True), axis=1)
    ci = (rng.random(n)[:, None] > cum).sum(axis=1)
    ci = np.minimum(ci, len(cats) - 1)
    a["denial_category"] = np.where(denied, np.array(cats)[ci], "")
    carc = np.empty(n, dtype=object)
    for i, c in enumerate(cats):
        m = denied & (ci == i)
        codes = list(R.CATEGORY_INFO[c]["carcs"].keys())
        w = np.array(list(R.CATEGORY_INFO[c]["carcs"].values()))
        carc[m] = rng.choice(codes, m.sum(), p=w / w.sum())
    a["carc"] = np.where(denied, carc, "")
    a["denied"] = denied

    # adjudication timing (Anthem slows from May 2026; Medicare pays no sooner than 14 days)
    adj_med = a.payer_id.map({p["id"]: p["adj"] for p in R.PAYERS}).values.astype(float)
    acc_dt = a.accept_dt.values.astype("datetime64[ns]")
    adj_med = adj_med + np.where((payer == R.ANTHEM) & (acc_dt >= STORY_ANTHEM_SLOW.to_datetime64()), 12, 0)
    adj_days = np.round(lognorm(rng, adj_med, 0.32, n))
    adj_days = np.where(payer == R.MCR, np.maximum(adj_days, 14), np.maximum(adj_days, 6))
    adj_days = np.where(denied, np.round(adj_days * 0.85), adj_days)
    lost = rng.random(n) < np.select([np.isin(payer, [R.WC]), np.isin(payer, [R.UHC_CP, R.MCD])], [0.14, 0.09], 0.045)
    adj_days = np.where(lost, adj_days + np.round(lognorm(rng, 112, 0.45, n)), adj_days)
    a["lost_claim"] = lost & billed
    a["adjud_dt"] = pd.to_datetime(np.where(billed, acc_dt + adj_days.astype(int) * DAY, np.datetime64("NaT")))

    # payment (allowed) and underpayments
    exp_allowed = a.expected_allowed.values
    under = np.zeros(n)
    cig = (payer == R.CIGNA) & (cls == "Outpatient imaging") & (disch >= STORY_CIGNA_RATES.to_datetime64())
    under = np.where(cig & (rng.random(n) < 0.86), 0.085, under)
    rand_under = np.isin(payer, [R.BCBS, R.UHC, R.AETNA, R.CIGNA, R.ANTHEM, R.UHC_MA, R.HUM_MA, R.AET_MA]) & (rng.random(n) < 0.022)
    under = np.where(rand_under & (under == 0), rng.uniform(0.05, 0.25, n), under)
    stoploss = (payer == R.BCBS) & (cls == "Inpatient") & (a.gross_charges.values > 180000) & (rng.random(n) < 0.5)
    under = np.where(stoploss, rng.uniform(0.15, 0.3, n), under)
    partial = denied & (a.denial_category.values == "Coding and bundling") & (cls != "Inpatient")
    den_frac = np.where(partial, rng.uniform(0.15, 0.45, n), 1.0)
    allowed_paid = np.where(billed & ~denied, exp_allowed * (1 - under), np.where(partial, exp_allowed * (1 - den_frac), 0))
    a["underpaid_frac"] = np.where(billed & ~denied, under, 0)
    a["allowed_paid"] = np.round(allowed_paid, 2)
    a["denied_amt"] = np.round(np.where(denied, exp_allowed * den_frac, 0), 2)
    pr = np.where(denied & ~partial, 0, np.minimum(a.patient_resp.values, allowed_paid))
    a["ins_paid_primary"] = np.round(np.maximum(allowed_paid - pr, 0), 2)
    a["pr_primary"] = np.round(pr, 2)
    a["contractual"] = np.round(np.where(billed, a.gross_charges.values - exp_allowed, 0), 2)

    # denial resolution
    d = a[denied].copy()
    m = len(d)
    cat = d.denial_category.values
    act = np.array([R.CATEGORY_INFO[c]["action"] for c in cat])
    p_over = d.payer_id.map({p["id"]: p["overturn"] for p in R.PAYERS}).values
    cat_f = pd.Series(cat).map({"Prior authorization": 0.9, "Medical necessity": 0.95, "Level of care": 0.72, "Timely filing": 0.25,
                                "Eligibility and registration": 1.55, "Coding and bundling": 1.6, "Missing information and documentation": 1.7,
                                "Provider enrollment": 1.7, "Non-covered service": 0.6, "Duplicate claim": 1.0}).values
    p_succ = np.clip(p_over * cat_f * 1.14, 0.05, 0.96)
    p_succ = np.where(d.chart_linked.values & (cat == "Medical necessity"), np.minimum(p_succ + 0.1, 0.95), p_succ)
    succ = rng.random(m) < p_succ
    adj = d.adjud_dt.values.astype("datetime64[ns]")
    # rework speed: clinical appeals queue grows in 2026
    clinical = np.isin(cat, ["Medical necessity", "Level of care", "Prior authorization"])
    prep_med = np.where(clinical, np.where(adj >= np.datetime64("2026-01-01"), 26, 16), 9)
    prep = np.round(lognorm(rng, prep_med, 0.6, m)).astype(int)
    appeal_window = d.payer_id.map({p["id"]: p["appeal"] for p in R.PAYERS}).values
    missed = prep > appeal_window
    succ = succ & ~missed
    decision = np.where(act == "Appeal", np.round(lognorm(rng, np.where(np.isin(d.payer_id.values, [R.UHC_MA, R.HUM_MA, R.AET_MA]), 34, 42), 0.35, m)),
                        np.round(lognorm(rng, d.payer_id.map({p["id"]: p["adj"] for p in R.PAYERS}).values, 0.3, m)))
    amt = d.denied_amt.values
    small = amt < 40
    dup = cat == "Duplicate claim"
    action_dt = adj + prep * DAY
    resolve_dt = action_dt + decision.astype(int) * DAY
    loc = cat == "Level of care"
    to_patient = (cat == "Non-covered service") & (rng.random(m) < 0.45) & ~small
    level = np.where((act == "Appeal") & ~small & ~missed, np.where((~succ) & (amt > 15000) & (rng.random(m) < 0.4), 2, 1), 0)
    succ2 = (level == 2) & (rng.random(m) < 0.33)
    # the outcome is decided first; the money follows from it so every account closes to zero
    outcome = np.select(
        [dup, small, to_patient, missed, succ2, succ & (act == "Appeal"), succ, loc],
        ["Duplicate; original claim paid", "Small balance write-off", "Transferred to patient", "Appeal window missed",
         "Overturned at second-level appeal", "Overturned on appeal", "Corrected claim paid", "Upheld, rebilled as observation"],
        "Upheld, written off")
    recovered = np.select(
        [dup, np.isin(outcome, ["Overturned on appeal", "Overturned at second-level appeal"]), outcome == "Corrected claim paid",
         outcome == "Upheld, rebilled as observation"], [amt, amt, amt * 0.97, amt * 0.34], 0.0)
    to_patient_amt = np.where(to_patient, amt, 0.0)
    resolve_dt = np.select([dup, small, to_patient, missed], [adj + 4 * DAY, adj + 2 * DAY, action_dt, adj + appeal_window * DAY], resolve_dt)
    resolve_dt = np.where(level == 2, resolve_dt + np.round(lognorm(rng, 55, 0.3, m)).astype(int) * DAY, resolve_dt)

    first_carc = d.carc.values
    rarc = np.array([R.CATEGORY_INFO[c]["rarc"] for c in cat])
    rec_r = np.round(recovered, 2)
    pt_r = np.round(to_patient_amt, 2)
    den = pd.DataFrame({
        "denial_id": 7_000_000_000 + np.arange(1, m + 1), "account_id": d.account_id.values, "payer_id": d.payer_id.values,
        "denial_dt": adj, "category": cat, "carc": first_carc, "rarc": rarc,
        "group_code": "CO", "owner": [R.CATEGORY_INFO[c]["owner"] for c in cat], "preventable": [R.CATEGORY_INFO[c]["preventable"] for c in cat],
        "denied_amt": amt, "action": np.select([small, dup], ["Small balance write-off", "Void duplicate"], act), "appeal_level": level,
        "action_dt": action_dt, "appeal_deadline": adj + appeal_window * DAY, "resolution_dt": resolve_dt,
        "outcome": outcome, "recovered_amt": rec_r, "writeoff_amt": np.round(amt - rec_r - pt_r, 2),
        "to_patient_amt": pt_r,
        "touches": np.where(act == "Appeal", rng.integers(3, 9, m), rng.integers(1, 5, m)),
        "partial": partial[denied],
    })
    return a, den


def payments(a: pd.DataFrame, den: pd.DataFrame, rng) -> pd.DataFrame:
    """Insurance payment dates, secondary claims, patient balances, payment plans, bad debt and charity."""
    n = len(a)
    adj = a.adjud_dt.values.astype("datetime64[ns]")
    billed = ~pd.isna(adj)
    a["ins_pay_dt"] = pd.to_datetime(np.where(billed & (a.ins_paid_primary.values > 0), adj + 2 * DAY, np.datetime64("NaT")))
    dd = den.set_index("account_id")
    rec = a.account_id.map(dd.recovered_amt).fillna(0).values
    rec_dt = a.account_id.map(dd.resolution_dt).values.astype("datetime64[ns]")
    to_pt = a.account_id.map(dd.to_patient_amt).fillna(0).values
    wo = a.account_id.map(dd.writeoff_amt).fillna(0).values
    a["denial_recovered"] = rec
    a["denial_recovered_dt"] = pd.to_datetime(np.where(rec > 0, rec_dt, np.datetime64("NaT")))
    a["denial_writeoff"] = wo
    a["denial_writeoff_dt"] = pd.to_datetime(np.where(wo > 0, rec_dt, np.datetime64("NaT")))

    # secondary claims (Medigap and dual-eligible crossovers)
    sec = (a.secondary_payer_id.values > 0) & billed & (a.pr_primary.values > 0)
    cover = np.where(a.secondary_payer_id.values == R.MCD, 0.45, 0.93)
    a["sec_paid"] = np.round(np.where(sec, a.pr_primary.values * cover, 0), 2)
    a["sec_pay_dt"] = pd.to_datetime(np.where(sec, adj + np.round(lognorm(rng, 16, 0.3, n)).astype(int) * DAY, np.datetime64("NaT")))
    self_pay = a.payer_id.values == R.SELF
    a.loc[a.charge_missing.values, "pos_collected"] = 0.0
    # self-pay accounts take the uninsured discount when the statement is produced
    a.loc[self_pay, "contractual"] = np.round(a.gross_charges.values[self_pay] - a.expected_allowed.values[self_pay], 2)
    a["contractual_dt"] = pd.to_datetime(np.where(self_pay, a.final_bill_dt.values.astype("datetime64[ns]"), adj))
    owed = np.where(self_pay, a.expected_allowed.values, a.pr_primary.values - a.sec_paid.values) + to_pt
    owed = np.where(a.charge_missing.values, 0, owed)
    pos_applied = np.minimum(a.pos_collected.values, np.maximum(owed, 0))
    a["credit_refund"] = np.round(a.pos_collected.values - pos_applied, 2)      # copay collected on a claim that later paid in full
    a["credit_refund_dt"] = pd.to_datetime(np.where(a.credit_refund.values > 0, adj + np.round(lognorm(rng, 38, 0.4, n)).astype(int) * DAY, np.datetime64("NaT")))
    pt_bal = np.maximum(np.round(owed - pos_applied, 2), 0)
    a["patient_balance_orig"] = pt_bal
    stmt_from = np.where(self_pay, a.final_bill_dt.values.astype("datetime64[ns]"),
                         np.where(sec, a.sec_pay_dt.values.astype("datetime64[ns]"), adj))
    stmt_from = np.where(to_pt > 0, np.maximum(stmt_from, rec_dt), stmt_from)
    a["first_statement_dt"] = pd.to_datetime(np.where(pt_bal > 0, stmt_from + 5 * DAY, np.datetime64("NaT")))

    # propensity to pay (true behaviour); presumptive charity for low-income self-pay
    bal = np.minimum(pt_bal, 6000)
    p_pay = sigmoid(2.7 - 0.0006 * bal + 1.15 * a.portal_active.values - 0.38 * (a.adi_decile.values - 5)
                    + 0.9 * (a.fin_class.values == "Commercial") - 1.4 * self_pay + 0.45 * (a.age.values >= 65)
                    + 0.6 * (a.patient_class.values == "Professional") + 0.35 * rng.standard_normal(n))
    a["true_pay_p"] = np.round(p_pay, 4)
    charity_elig = (((a.adi_decile.values >= 8) & (np.isin(a.fin_class.values, ["Self-pay", "Medicaid", "Managed Medicaid"]) | (a.age.values < 30)))
                    | (self_pay & (a.adi_decile.values >= 5) & (pt_bal > 2500))) & (pt_bal > 200)
    applied = charity_elig & (rng.random(n) < np.where(self_pay & (pt_bal > 2500), 0.62, 0.38))
    u = rng.random(n)
    plan = (pt_bal > 900) & ~applied & (rng.random(n) < 0.24)
    pays = (u < p_pay) & ~applied
    first = a.first_statement_dt.values.astype("datetime64[ns]")
    pay_lag = np.round(lognorm(rng, np.where(a.portal_active.values, 16, 31), 0.6, n)).astype(int)
    frac = np.where(plan, np.where(rng.random(n) < 0.82, 1.0, rng.uniform(0.4, 0.8, n)), np.where(pays, np.where(rng.random(n) < 0.9, 1.0, rng.uniform(0.6, 0.95, n)), 0))
    frac = np.where((pays | plan) & (pt_bal >= 10), frac, 0)
    plan_months = np.where(plan, rng.integers(4, 13, n), 0)
    a["payment_plan"] = plan
    a["plan_months"] = plan_months
    # patient payments: one date for the lump sum; payment plans pay evenly through their term
    a["pt_paid_total"] = np.round(pt_bal * frac, 2)
    a["pt_pay_dt"] = pd.to_datetime(np.where((pt_bal > 0) & (frac > 0), first + pay_lag * DAY, np.datetime64("NaT")))
    a["pt_plan_end_dt"] = pd.to_datetime(np.where(plan, first + (pay_lag + plan_months * 30) * DAY, np.datetime64("NaT")))
    a["charity_amt"] = np.round(np.where(applied & (pt_bal >= 10), pt_bal, 0), 2)
    a["charity_dt"] = pd.to_datetime(np.where(a.charity_amt.values > 0, first + np.round(lognorm(rng, 45, 0.4, n)).astype(int) * DAY, np.datetime64("NaT")))
    remain = np.round(pt_bal - a.pt_paid_total.values - a.charity_amt.values, 2)
    bad = remain >= 10
    small = (remain > 0) & ~bad
    end_dt = np.where(plan, a.pt_plan_end_dt.values.astype("datetime64[ns]"), first)
    a["bad_debt_amt"] = np.round(np.where(bad, remain, 0), 2)
    a["bad_debt_dt"] = pd.to_datetime(np.where(bad, end_dt + np.round(lognorm(rng, 128, 0.12, n)).astype(int) * DAY, np.datetime64("NaT")))
    a["presumptive_charity"] = bad & charity_elig      # should have been financial assistance, went to collections
    a["small_bal_wo"] = np.round(np.where(small, remain, 0), 2)
    a["small_bal_dt"] = pd.to_datetime(np.where(small, first + 35 * DAY, np.datetime64("NaT")))

    # underpayments: the variance stays on the account until managed care recovers it or writes it off
    paid_ok = billed & ~a.denied.values
    under_amt = np.round(np.where(paid_ok, a.expected_allowed.values * a.underpaid_frac.values, 0), 2)
    cig = (a.payer_id.values == R.CIGNA) & (a.patient_class.values == "Outpatient imaging") & (a.disch_dt.values >= STORY_CIGNA_RATES.to_datetime64())
    p_work = np.where(cig, 0.06, np.where(under_amt > 2000, 0.62, 0.35))
    worked = (under_amt > 25) & (rng.random(n) < p_work)
    won = worked & (rng.random(n) < 0.74)
    pay = adj + 2 * DAY   # remittance date
    a["remit_dt"] = pd.to_datetime(np.where(billed, pay, np.datetime64("NaT")))
    a["under_amt"] = under_amt
    a["under_worked"] = worked
    a["under_recovered"] = np.round(np.where(won, under_amt, 0), 2)
    a["under_resolved_dt"] = pd.to_datetime(np.where(under_amt > 0, pay + np.where(worked, np.round(lognorm(rng, 95, 0.35, n)), 150).astype(int) * DAY,
                                                     np.datetime64("NaT")))
    a["under_writeoff"] = np.round(under_amt - a.under_recovered.values, 2)
    return a
