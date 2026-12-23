"""The hospital-wide population: account-level encounters, codes, claims, remits, queries, findings and repricing.

    from ccc.synth import population
    summary = population.build(con, seed=20261214)        # writes every population table; returns counts and rates

Everything it writes is Simulated and chart_level = false: no notes, vitals or labs, only what an account carries
(codes with POA, DRGs, charges, claims, remits, queries). Identifiers have their own ranges so the five reference
cases (CSNs 9100000001 to 9100000005, accounts 7300000001 to 7300000005) and the engines' rows are never touched:

    patient PP########   csn 93########   hsp_account 75########   charge PCH#########   claim PCL#########
    finding PF########   query PQ#######  episode PE#######

A rebuild deletes the rows in those ranges and writes them again; the same seed gives the same rows.

How the population is put together, step by step:
1. population_volumes.plan(): annual volumes per hospital and setting from public figures and stated factors.
2. population_inpatient: non-delivery stays (each hospital's Medicare DRG mix), deliveries and newborns. For each
   account the codes the documentation supports are drawn first; coding errors at the published rates
   (population_rates) turn them into the codes as billed, and each error is a finding.
3. population_outpatient: emergency, observation, outpatient surgery, clinic visits, and the maternity episodes still
   open on 1 January 2027.
4. population_finance: CMS's grouper (ccc.drg.group_py) on the billed codes and on the codes with every finding
   applied, prices from ccc.drg.pricing, one reprice per account with a waterfall that splits its change over its
   findings; claims, remits with CARC and RARC codes and denial categories.
5. population_findings: finding rows with evidence, rule versions, paths and the quality effect.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ccc import db, paths
from ccc import profile as prof
from ccc.synth import population_rates as RT
from ccc.synth import population_sources as S
from ccc.synth import population_volumes as V

SEED = 20261214
PREFIX = {"patient": ("pat_id", "PP"), "encounter": ("csn", "93"), "hsp_account": ("hsp_account_id", "75"),
          "account_dx": ("hsp_account_id", "75"), "account_px": ("hsp_account_id", "75"),
          "account_drg": ("hsp_account_id", "75"), "reprice": ("hsp_account_id", "75"),
          "pro_charge": ("charge_id", "PCH"), "claim": ("claim_id", "PCL"), "remit": ("claim_id", "PCL"),
          "cdi_query": ("query_id", "PQ"), "finding": ("finding_id", "PF"), "ob_episode": ("episode_id", "PE")}
TABLE_ORDER = ["patient", "encounter", "hsp_account", "account_dx", "account_px", "account_drg", "pro_charge", "claim",
               "remit", "cdi_query", "ob_episode", "finding", "reprice"]
SIMULATED = "Simulated"

FIRST = ["Avery", "Blake", "Carmen", "Dana", "Eli", "Frances", "Gabe", "Harper", "Isaac", "Jolene", "Kendall", "Lena",
         "Marcus", "Nora", "Owen", "Paige", "Quincy", "Rosa", "Silas", "Tessa", "Uriel", "Violet", "Wade", "Ximena",
         "Yusuf", "Zoe", "Ada", "Brooks", "Celia", "Darius", "Esther", "Felix", "Greta", "Hollis", "Ivy", "Jasper",
         "Kira", "Leon", "Maeve", "Nolan", "Opal", "Pierce", "Reza", "Sadie", "Theo", "Una", "Vance", "Willa", "Xavier",
         "Yvette", "Zane", "Alma", "Boone", "Cora", "Dexter", "Elsa", "Flynn", "Gwen", "Hank", "Iris", "Jude", "Kay",
         "Lyle", "Mina", "Ned", "Ora", "Perry", "Ruth", "Seth", "Trudy", "Vern", "Wren", "Abel", "Bess", "Clyde",
         "Dot", "Earl", "Fay", "Gus", "Hazel", "Irving", "June", "Kurt", "Lois", "Merle", "Nell", "Otis", "Pearl"]
LAST = ["Alder", "Birchwood", "Calhoun", "Dorsey", "Ellery", "Finch", "Garrison", "Holcomb", "Ingram", "Jessup",
        "Kirby", "Lambeth", "Mercer", "Nash", "Oakes", "Pruitt", "Quarles", "Rhodes", "Sutter", "Tolliver", "Upton",
        "Vickers", "Whitfield", "Yancey", "Ashby", "Batson", "Corbin", "Duckett", "Eason", "Fulcher", "Gwynn",
        "Hatley", "Isley", "Jernigan", "Kinlaw", "Lassiter", "Mabe", "Norwood", "Oxendine", "Pegram", "Ramsey",
        "Sechrest", "Tatum", "Underwood", "Vestal", "Wooten", "Yount", "Barrier", "Culp", "Dellinger", "Efird",
        "Fesperman", "Goforth", "Honeycutt", "Isenhour", "Kluttz", "Lefler", "Misenheimer", "Nussman", "Overcash",
        "Plyler", "Ritchie", "Shoe", "Troutman", "Weddington", "Yow", "Beaver", "Cline", "Deal", "Earnhardt"]


@dataclass
class Ctx:
    con: object
    seed: int
    profile: dict
    plan: dict
    hospitals: dict
    payers: dict
    providers: pd.DataFrame
    pricer: object = None
    np_rng: np.random.Generator = None
    counters: dict = field(default_factory=lambda: {k: 0 for k in ("pat", "csn", "acct", "charge", "claim", "finding",
                                                                    "query", "episode")})
    rows: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)
    realized: dict = field(default_factory=dict)
    scale: float = 1.0

    def count(self, annual: float) -> int:
        """Encounters for the window from an annual volume, times the build's scale (1.0 is the real volume)."""
        return int(round(annual * V.SCALE * self.scale))

    def rng(self, stream: str) -> random.Random:
        return random.Random(f"{self.seed}:{stream}")

    def ids(self, kind: str, n: int) -> list[str]:
        start = self.counters[kind]
        self.counters[kind] += n
        fmt = {"pat": "PP{:08d}", "csn": "93{:08d}", "acct": "75{:08d}", "charge": "PCH{:09d}", "claim": "PCL{:09d}",
               "finding": "PF{:08d}", "query": "PQ{:07d}", "episode": "PE{:07d}"}[kind]
        return [fmt.format(i) for i in range(start + 1, start + n + 1)]

    def add(self, table: str, frame: pd.DataFrame | list[dict]) -> None:
        if isinstance(frame, list):
            frame = pd.DataFrame(frame)
        if len(frame):
            self.rows.setdefault(table, []).append(frame)

    def tick(self, label: str, t0: float) -> float:
        now = time.perf_counter()
        self.timings[label] = round(now - t0, 2)
        print(f"  {label}: {now - t0:.1f}s", flush=True)
        return now


# --- dates ------------------------------------------------------------------------------------------------------------
WINDOW_DAYS = [V.WINDOW_START + dt.timedelta(days=i) for i in range(V.WINDOW_DAYS)]


def day_weights(kind: str) -> np.ndarray:
    w = np.ones(len(WINDOW_DAYS))
    for i, d in enumerate(WINDOW_DAYS):
        wd = d.weekday()
        if kind == "discharge":
            w[i] = 0.78 if wd >= 5 else 1.06
        elif kind == "weekday":
            w[i] = 0.0 if wd >= 5 or (d.month, d.day) in ((12, 25), (1, 1), (7, 4), (11, 26), (5, 25), (9, 7)) else 1.0
        elif kind == "ed":
            w[i] = 1.05 if wd == 0 else 1.0
    return w / w.sum()


def pick_days(rng: np.random.Generator, n: int, kind: str) -> np.ndarray:
    idx = rng.choice(len(WINDOW_DAYS), size=n, p=day_weights(kind))
    return np.array([WINDOW_DAYS[i] for i in idx], dtype=object)


def at(d: dt.date, hours: float) -> dt.datetime:
    return dt.datetime.combine(d, dt.time()) + dt.timedelta(hours=float(hours))


def weighted(rng: random.Random, pool: list[tuple], k: int = 1):
    items = [c for c, w in pool if w > 0]
    weights = [w for c, w in pool if w > 0]
    return rng.choices(items, weights=weights, k=k)


# --- payers -----------------------------------------------------------------------------------------------------------
# Medicare Advantage plans in the profile, split by an assumed market share (Simulated).
MA_PLANS = [("ma-uhc", 45), ("ma-humana", 33), ("ma-aetna", 22)]
COMMERCIAL = {"NC": [("bcbsnc", 55), ("uhc", 15), ("aetna", 15), ("cigna", 15)],
              "SC": [("bcbssc", 55), ("uhc", 15), ("aetna", 15), ("cigna", 15)]}
NC_MEDICAID = list(S.NC_MEDICAID_MEMBERS.items())


def payer_for(rng: random.Random, state: str, age: int, setting: str = "inpatient") -> str:
    """A payer by state and age. Under 65: HCUP's stay or ED mix of Medicaid, private and self-pay plus 10% Medicare
    by disability (assumption); 65 and over: 93% Medicare (assumption), split between Medicare Advantage and
    fee-for-service by KFF's 2026 penetration for the state."""
    share = S.ED_PAYER_SHARE if setting == "emergency" else S.INPATIENT_PAYER_SHARE
    if age >= 65:
        kind = "medicare" if rng.random() < 0.93 else ("private" if rng.random() < 0.72 else "self_pay")
    else:
        r = rng.random()
        if r < 0.10:
            kind = "medicare"
        else:
            m, p, s = share["medicaid"], share["private"], share["self_pay"]
            x = rng.random() * (m + p + s)
            kind = "medicaid" if x < m else "private" if x < m + p else "self_pay"
    if kind == "medicare":
        if rng.random() < S.MA_PENETRATION.get(state, 0.55):
            return weighted(rng, MA_PLANS)[0]
        return "medicare"
    if kind == "medicaid":
        return weighted(rng, NC_MEDICAID)[0] if state == "NC" else "sc-medicaid"
    if kind == "private":
        return weighted(rng, COMMERCIAL.get(state, COMMERCIAL["NC"]))[0]
    return "self-pay"


# --- providers --------------------------------------------------------------------------------------------------------
ROLE_FOR = {"Hospital Medicine": "hospitalist", "Critical Care": "intensivist", "Cardiology": "cardiologist",
            "General Surgery": "surgeon", "Orthopaedics": "orthopedist", "Nephrology": "nephrologist",
            "Emergency Medicine": "emergency physician", "Primary Care": "primary care physician",
            "Obstetrics": "obstetrician", "Women's Services": "obstetrician", "Newborn": "neonatologist"}


class Staff:
    """Synthetic providers by hospital and role, with fallbacks when a hospital has none of a role."""

    def __init__(self, providers: pd.DataFrame):
        self.by = {}
        for (hid, role), g in providers.groupby(["hospital_id", "role"]):
            self.by[(hid, role)] = list(g["prov_id"])
        self.by_role = {role: list(g["prov_id"]) for role, g in providers.groupby("role")}
        self.by_h = {hid: list(g["prov_id"]) for hid, g in providers.groupby("hospital_id")}

    def pick(self, rng: random.Random, hid: str, role: str, fallback: tuple[str, ...] = ("hospitalist",)) -> str:
        for r in (role, *fallback):
            ids = self.by.get((hid, r))
            if ids:
                return rng.choice(ids)
        ids = self.by_role.get(role) or self.by_h.get(hid) or next(iter(self.by_role.values()))
        return rng.choice(ids)


# --- patients ---------------------------------------------------------------------------------------------------------
def make_patients(ctx: Ctx, rng: random.Random, people: list[dict]) -> list[str]:
    """people: [{age, sex, payer_id, hospital_id, ref (date the age is measured on)}]. Returns pat_ids."""
    ids = ctx.ids("pat", len(people))
    zips = {hid: (h.get("zip") or "27100")[:3] for hid, h in ctx.hospitals.items()}
    rows = []
    for pid, p in zip(ids, people):
        ref = p["ref"]
        born = ref - dt.timedelta(days=int(p["age"] * 365.25 + rng.randint(0, 364)))
        first = rng.choice(FIRST)
        name = f"{first} {chr(65 + rng.randint(0, 25))}. {rng.choice(LAST)}"
        rows.append({"pat_id": pid, "mrn": str(60000000 + int(pid[2:])), "name": name, "sex": p["sex"],
                     "birth_date": born, "zip": f"{zips.get(p['hospital_id'], '271')}{rng.randint(0, 99):02d}",
                     "payer_id": p["payer_id"]})
    ctx.add("patient", rows)
    return ids


# --- the build --------------------------------------------------------------------------------------------------------
def _clear(con) -> dict:
    """Delete the population's rows (its id ranges only). Returns the rows removed per table."""
    removed = {}
    have = set(db.tables(con))
    for table in TABLE_ORDER:
        if table not in have:
            continue
        col, pre = PREFIX[table]
        n = con.execute(f'SELECT count(*) FROM "{table}" WHERE starts_with("{col}", ?)', [pre]).fetchone()[0]
        if table == "encounter":
            con.execute('DELETE FROM encounter WHERE starts_with(csn, ?) AND length(csn) = 10 AND NOT coalesce(chart_level, false)',
                        [pre])
        else:
            con.execute(f'DELETE FROM "{table}" WHERE starts_with("{col}", ?)', [pre])
        removed[table] = n
    for t in ("pop_volume", "pop_rate", "pop_meta", "pop_value", "pop_exposure"):
        if t in have:
            con.execute(f"DELETE FROM {t}")
    return removed


BOOK_TABLES = ["pop_volume", "pop_rate", "pop_value", "pop_exposure"]


def _write(ctx: Ctx) -> dict:
    counts = {}
    for table in TABLE_ORDER + BOOK_TABLES:
        frames = ctx.rows.get(table) or []
        if not frames:
            counts[table] = 0
            continue
        frame = pd.concat(frames, ignore_index=True)
        cols = [r[0] for r in ctx.con.execute(f'DESCRIBE "{table}"').fetchall()]
        frame = frame[[c for c in frame.columns if c in cols]]
        name = f"_pop_{table}"
        ctx.con.register(name, frame)
        try:
            ctx.con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM {name}')
        finally:
            ctx.con.unregister(name)
        counts[table] = len(frame)
    return counts


def load_context(con, seed: int, scale: float = 1.0) -> Ctx:
    profile = prof.get()
    hospitals = {r["hospital_id"]: r for r in db.rows("SELECT * FROM hospital", con=con)}
    for h in profile["hospitals"]:
        if h["hospital_id"] in hospitals:
            hospitals[h["hospital_id"]].update({"zip": h.get("zip"), "profile": h})
    payers = {r["payer_id"]: r for r in db.rows("SELECT * FROM payer", con=con)}
    providers = con.execute('SELECT prov_id, name, specialty, hospital_id, "group", role FROM provider').df()
    titles = {}
    for r in con.execute("SELECT drg, title FROM ref_drg ORDER BY fiscal_year, version_id").fetchall():
        titles[r[0]] = r[1]
    plan = V.plan(profile, providers.to_dict("records"), titles)
    from ccc.synth.population_pricing import Pricer
    ctx = Ctx(con=con, seed=seed, profile=profile, plan=plan, hospitals=hospitals, payers=payers, providers=providers,
              np_rng=np.random.default_rng(seed), scale=scale)
    ctx.pricer = Pricer(con)
    ctx.titles = titles
    ctx.staff = Staff(providers)
    from ccc.synth import population_findings

    population_findings.load_titles(con)
    return ctx


def build(con, seed: int = SEED, scale: float = 1.0) -> dict:
    """Build the population into the open read-write connection `con`. Returns a summary.

    scale multiplies every volume (tests build at 0.02); rates don't change with it."""
    from ccc.synth import population_finance, population_inpatient, population_outpatient

    t_all = time.perf_counter()
    t = t_all
    db.apply_schemas(con)
    removed = _clear(con)
    ctx = load_context(con, seed, scale)
    t = ctx.tick("plan", t)
    inpatient = population_inpatient.generate(ctx)
    t = ctx.tick("inpatient, births and newborns", t)
    outpatient = population_outpatient.generate(ctx, inpatient)
    t = ctx.tick("emergency, observation, surgery and clinic", t)
    population_finance.finish(ctx, inpatient, outpatient)
    t = ctx.tick("grouping, pricing, claims and findings", t)
    _volumes(ctx)
    rates = population_finance.realized_rates(ctx)
    counts = _write(ctx)
    t = ctx.tick("write", t)
    meta = {"seed": seed, "scale": scale, "built_ts": db.now().isoformat(timespec="seconds"), "now": V.NOW.isoformat(),
            "window": {"from": V.WINDOW_START.isoformat(), "to": V.WINDOW_END.isoformat(), "days": V.WINDOW_DAYS},
            "counts": counts, "timings": ctx.timings, "removed": removed, "tag": SIMULATED, "sources": S.ALL,
            "denials": {k: v for k, v in ctx.realized.get("denials", {}).items() if isinstance(k, str)},
            "seconds": round(time.perf_counter() - t_all, 1)}
    db.insert("pop_meta", [{"key": k, "value": json.dumps(db.jsonable(v))} for k, v in meta.items()], con=con)
    meta["rates"] = rates
    return meta


def _volumes(ctx: Ctx) -> None:
    gen = ctx.realized.get("volumes", {})
    rows = []
    for p in ctx.plan["hospitals"]:
        hid = p["hospital_id"]
        for setting, annual in (("inpatient", p["inpatient_annual"]), ("births", p["births_annual"]),
                                ("observation", p["observation_annual"]), ("emergency", p["emergency_annual"]),
                                ("outpatient_surgery", p["outpatient_surgery_annual"]),
                                ("clinic", p["clinic_annual"]), ("open_stays", p["open_stays"])):
            target = int(round(annual * ctx.scale)) if setting == "open_stays" else ctx.count(annual)
            how = p["basis"]["inpatient"] if setting == "inpatient" else p["basis"].get(setting)
            basis = {"how": how, "mix": p["basis"].get("mix")} if setting == "inpatient" else {"how": how}
            rows.append({"hospital_id": hid, "setting": setting, "annual": round(annual, 1), "window_target": target,
                         "generated": int(gen.get((hid, setting), 0)), "basis": json.dumps(db.jsonable(basis))})
    ctx.add("pop_volume", rows)


def database_path() -> str:
    return str(db.current_path() or paths.DB_PATH)
