"""MS-DRG grouping in pure Python: CMS's own grouping formulas and code attributes, evaluated here.

The data comes from CMS's grouper data file (msdrg_combined.bin in CMS's Java package), exported once per version by
GrouperExport into data/reference/drg/derived/msdrg_<version>.json.gz. This module follows the order of CMS's
reference implementation: procedure clusters, code attributes, CC exclusions, pre-MDC formulas, MDC rerouting, the
principal diagnosis MDC's formulas (first match by rank), then hospital-acquired conditions and the final grouping.
It doesn't run the Medicare Code Editor; `ccc.drg.group` (the Java path) does.
"""

from __future__ import annotations

import gzip
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .grouper import DERIVED, normalize_version, version_for_discharge

ANY, PDX, SDX, ONLY, NONE = "ANY", "PDX", "SDX", "ONLY", ""
PREFIXES = {"ANY", "PDX", "SDX", "ONLY", "PT"}
SEV_RANK = {"MCC": 1, "CC": 2, "NON_CC": 3, "NONE": 0}
XFRNBA = {2, 5, 66, 82, 85, 94}
POA_CRITERIA_IGNORED = {"Y", "W"}
POA_INVALID = {"E", "", "1", "INVALID"}


# --------------------------------------------------------------------------------------------- formula parsing

_TOKEN = re.compile(r"\s*(\(|\)|&|\||~|[^\s()&|~]+)")


def _tokens(formula: str) -> list[str]:
    out, pos = [], 0
    formula = formula.strip()
    while pos < len(formula):
        m = _TOKEN.match(formula, pos)
        if not m:
            raise ValueError(f"bad formula at {pos}: {formula!r}")
        out.append(m.group(1))
        pos = m.end()
    return out


def parse(formula: str):
    """Parse a CMS grouper formula into nested tuples: ('or', a, b), ('and', a, b), ('not', a), ('atom', p, v)."""
    toks = _tokens(formula)
    i = 0

    def peek():
        return toks[i] if i < len(toks) else None

    def eat():
        nonlocal i
        t = toks[i]
        i += 1
        return t

    def or_expr():
        left = and_expr()
        while peek() == "|":
            eat()
            left = ("or", left, and_expr())
        return left

    def and_expr():
        left = unary()
        while peek() == "&":
            eat()
            left = ("and", left, unary())
        return left

    def unary():
        if peek() == "~":
            eat()
            return ("not", unary())
        if peek() == "(":
            eat()
            e = or_expr()
            if peek() == ")":
                eat()
            return e
        t = eat()
        if ":" in t:
            p, v = t.split(":", 1)
            p = p.upper()
            if p not in PREFIXES:
                p, v = NONE, t
        else:
            p, v = NONE, t
        return ("atom", p, v)

    if not toks:
        return ("false",)
    tree = or_expr()
    return tree


# Atoms CMS's grouper turns into functions instead of list lookups (matched on the value, case-insensitive;
# the prefix is dropped, as in the reference implementation).
SPECIAL = {
    "multst", "bilateral", "singlefusionctr", "multfuse", "sglantctr", "sglpost1ctr", "sglantsectxctr",
    "sglpostfusectr", "four_vessels", "four_stents", "invalid_dstat", "invalid_pdx", "invalid_sex", "pdx_ecode",
    "invalid_age", "mdc_20_fall_thru", "incident",
}
GRC = {"invalid_dstat": (NONE, 5), "invalid_pdx": (PDX, 7), "invalid_sex": (NONE, 4), "pdx_ecode": (PDX, 1),
       "invalid_age": (NONE, 3)}
RETURN_CODES = {0: "OK", 1: "DX_CANNOT_BE_PDX", 3: "INVALID_AGE", 4: "INVALID_SEX", 5: "INVALID_DISCHARGE_STATUS",
                7: "INVALID_PDX", 9: "HAC_MISSING_ONE_POA"}
SIG_TRAUMA = ["sthead", "stchest", "stabdom", "stkidney", "sturin", "stpel", "stuplimb", "stlolimb"]
BILATERAL = ["righthip", "rightknee", "rightankle", "lefthip", "leftknee", "leftankle"]


# --------------------------------------------------------------------------------------------- data

@dataclass
class Formula:
    rank: int
    base: int
    drg: int
    surgical: str
    reroute: int
    severity: int
    suppress: frozenset
    text: str
    tree: tuple


@dataclass
class Data:
    version: str
    formulas: dict
    hac_formulas: dict
    drg_titles: dict
    base_titles: dict
    mdc_titles: dict
    hac_titles: dict
    dx: dict
    px: dict
    clusters: dict
    lists: list
    cluster_by_px: dict = field(default_factory=dict)


@lru_cache(maxsize=4)
def load(version: str) -> Data:
    v = normalize_version(version)
    if v == "v44.1":
        v = "v44"
    path = DERIVED / f"msdrg_{v}.json.gz"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run build/ref_drg.py")
    with gzip.open(path, "rt") as f:
        raw = json.load(f)
    lists = [frozenset(x) for x in raw["lists"]]
    formulas = {}
    for mdc, rows in raw["formulas"].items():
        fs = []
        for r in rows:
            supp = frozenset(s.lower() for s in r[6] if s)
            fs.append(Formula(r[0], r[1], r[2], r[3], r[4], r[5], supp, r[7], parse(r[7])))
        fs.sort(key=lambda f: f.rank)  # stable, like the Java sort
        formulas[int(mdc)] = fs
    hac_formulas = {int(k): [parse(f) for f in v_] for k, v_ in raw["hac_formulas"].items()}
    dx = {}
    for code, r in raw["dx"].items():
        dx[code] = (r[0], r[1], lists[r[2]], lists[r[3]], lists[r[4]], lists[r[5]],
                    {int(k): v_ for k, v_ in r[6].items()}, r[7], [int(h) for h in r[8]], sorted(lists[r[9]]))
    px = {code: (lists[r[0]], sorted(lists[r[1]])) for code, r in raw["px"].items()}
    clusters = {}
    for cid, c in raw["clusters"].items():
        choices = sorted(c["choices"].items(), key=lambda kv: int(kv[0]))
        clusters[cid] = (frozenset(c["mdcs"]), {int(k): frozenset(v_) for k, v_ in choices})
    return Data(v, formulas, hac_formulas, raw["drg_titles"], raw["base_drg_titles"], raw["mdc_titles"],
                raw["hac_titles"], dx, px, clusters, lists)


# --------------------------------------------------------------------------------------------- claim model

@dataclass
class Dx:
    code: str
    poa: str
    valid: bool = False
    mdc: int = -1
    severity: str = "NON_CC"
    attrs: frozenset = frozenset()
    cat: frozenset = frozenset()
    hac_attrs: frozenset = frozenset()
    excluded: bool = False
    death_excluded: bool = False
    suppressed: bool = False
    sex_conflict: bool = False
    hacs: list = field(default_factory=list)  # [[hac_number, list_name, status]]

    def has_attr(self, name: str) -> bool:
        n = name.lower()
        return any(a.lower() == n for a in self.attrs)


@dataclass
class Px:
    code: str
    attrs: set = field(default_factory=set)
    suppress: set = field(default_factory=set)
    valid: bool = False
    hac_usage: list = field(default_factory=list)


class Mask:
    """The set of attributes a formula is checked against: (prefix, name) -> MDCs where it's suppressed."""

    def __init__(self):
        self.items: dict[tuple[str, str], list[frozenset]] = {}

    def add(self, prefix: str, name: str, suppress=frozenset()):
        self.items.setdefault((prefix, name), []).append(frozenset(suppress))

    def contains(self, prefix: str, name: str, mdc: int | None) -> bool:
        keys = [(prefix, name)]
        if prefix == ANY:
            keys = [(ANY, name), (PDX, name), (SDX, name)]
        elif prefix in (PDX, SDX):
            keys.append((ANY, name))
        for k in keys:
            for supp in self.items.get(k, ()):
                if mdc is None or mdc not in supp:
                    return True
        return False


class Ctx:
    def __init__(self, mask: Mask, mdc: int, dxs: list[Dx], pxs: list[Px], sev: str):
        self.mask, self.mdc, self.dxs, self.pxs, self.sev, self.grc = mask, mdc, dxs, pxs, sev, 0


def _count_attr(pxs: list[Px], names: list[str]):
    """Per-attribute and total counts of (procedure, attribute) matches."""
    per, total = {}, 0
    for p in pxs:
        for n in names:
            if n in p.attrs:
                per[n] = per.get(n, 0) + 1
                total += 1
    return per, total


def _special(name: str, ctx: Ctx, suppress_check: bool) -> bool:
    if name in GRC:
        prefix, code = GRC[name]
        if ctx.mask.contains(prefix, name, None):
            ctx.grc = code
            return True
        return False
    if name == "multst":
        found = set()
        for d in ctx.dxs:
            if len(found) == 2:
                break
            for a in SIG_TRAUMA:
                if d.has_attr(a) and a not in found:
                    found.add(a)
                    break
        return len(found) == 2
    if name == "bilateral":
        found = set()
        for p in ctx.pxs:
            if len(found) == 2:
                break
            for a in BILATERAL:
                if a in p.attrs and a not in found:
                    found.add(a)
                    break
        return len(found) == 2
    if name == "singlefusionctr":
        per, total = _count_attr(ctx.pxs, ["sglantfuse", "sglpostfuse"])
        return len(per) == 2 and total > 2
    if name == "multfuse":
        _, total = _count_attr(ctx.pxs, ["sglantfuse", "sglpostfuse1"])
        return total > 1
    if name == "sglantctr":
        per, total = _count_attr(ctx.pxs, ["sglantfuse"])
        return len(per) == 1 and total > 1
    if name == "sglpost1ctr":
        per, total = _count_attr(ctx.pxs, ["sglpostfuse1"])
        return len(per) == 1 and total > 1
    if name == "sglantsectxctr":
        _, total = _count_attr(ctx.pxs, ["sglantsectXfuse"])
        return total > 1
    if name == "sglpostfusectr":
        _, total = _count_attr(ctx.pxs, ["sglpostfuse"])
        return total > 1
    if name in ("four_vessels", "four_stents"):
        stem = "vessel" if name == "four_vessels" else "stent"
        count = 0
        for p in ctx.pxs:
            if count >= 4:
                break
            for k in (1, 2, 3, 4):
                if f"{stem}{k}" in p.attrs:
                    count += k
        return count >= 4
    if name == "mdc_20_fall_thru":
        return bool(ctx.dxs) and ctx.dxs[0].mdc == 20
    if name == "incident":
        return ctx.mask.contains(ONLY, "incident", ctx.mdc if suppress_check else None)
    raise KeyError(name)


def evaluate(tree, ctx: Ctx, suppress_check: bool = True) -> bool:
    kind = tree[0]
    if kind == "or":
        return evaluate(tree[1], ctx, suppress_check) or evaluate(tree[2], ctx, suppress_check)
    if kind == "and":
        return evaluate(tree[1], ctx, suppress_check) and evaluate(tree[2], ctx, suppress_check)
    if kind == "not":
        return not evaluate(tree[1], ctx, suppress_check)
    if kind == "false":
        return False
    _, prefix, value = tree
    low = value.lower()
    if low in SPECIAL:
        return _special(low, ctx, suppress_check)
    if prefix == NONE and value in ("MCC", "CC", "NON_CC", "NONE"):
        return ctx.sev == value
    return ctx.mask.contains(prefix, value, ctx.mdc if suppress_check else None)


# --------------------------------------------------------------------------------------------- grouping

def _prepare(claim: dict, data: Data):
    sex = str(claim.get("sex") or "U")[:1].upper()
    sex_int = {"F": 2, "M": 1}.get(sex, -1)
    dstat = int(claim.get("discharge_status") or 1)

    def mk_dx(x) -> Dx:
        if isinstance(x, dict):
            code, poa = str(x.get("code", "")), str(x.get("poa") or "")
        else:
            code, poa = str(x), ""
        code = code.replace(".", "").strip().upper()
        d = Dx(code=code, poa=poa.strip().upper())
        info = data.dx.get(code)
        if info:
            d.valid = True
            d.mdc = info[0]
            d.severity = {"MCC": "MCC", "CC": "CC"}.get(info[1], "NON_CC")
            d.attrs, d.cat, d.hac_attrs = info[2], info[3], info[4]
        return d

    pdx_in = claim.get("pdx") or {"code": ""}
    pdx = mk_dx(pdx_in)
    if claim.get("pdx_poa") is not None:
        pdx.poa = str(claim["pdx_poa"]).upper()
    sdx = [mk_dx(s) for s in claim.get("sdx") or []]
    pxs = []
    for c in claim.get("px") or []:
        code = str(c.get("code") if isinstance(c, dict) else c).replace(".", "").strip().upper()
        pxs.append(Px(code=code))

    # Procedure clusters: a satisfied cluster adds its own attributes and suppresses its members in its MDCs.
    clusters_found = []
    cids = []
    for p in pxs:
        info = data.px.get(p.code)
        if info:
            for cid in info[1]:
                if cid not in cids:
                    cids.append(cid)
    for cid in cids:
        cl = data.clusters.get(cid)
        if not cl:
            continue
        mdcs, choices = cl
        done, chosen = set(), set()
        for p in pxs:
            for n, codes in choices.items():
                if p.code in codes:
                    done.add(n)
                    chosen.add(p.code)
                    break
            if len(done) >= len(choices):
                clusters_found.append((cid, mdcs))
                for q in pxs:
                    if q.code in chosen:
                        q.suppress |= set(mdcs)
                break

    for p in pxs:
        info = data.px.get(p.code)
        p.attrs = set(info[0]) if info else set()
        if "d477" in p.attrs or "d468" in p.attrs:
            p.attrs.add("ORPROC")
        p.valid = bool(info and info[0])

    cluster_attrs = []
    for cid, _mdcs in clusters_found:
        info = data.px.get(cid)
        attrs = set(info[0]) if info else set()
        if "d477" in attrs or "d468" in attrs:
            attrs.add("ORPROC")
        cluster_attrs.append(attrs)

    # CC exclusions by principal diagnosis, then the discharged-alive rule.
    pinfo = data.dx.get(pdx.code)
    excl = pinfo[5] if pinfo else frozenset()
    for s in sdx:
        if s.code in excl:
            s.excluded = True
    if dstat == 20:
        for s in sdx:
            if s.has_attr("mccalive"):
                s.death_excluded = True

    # Principal diagnosis MDC (sex-specific MDCs for some codes).
    if pinfo:
        gender = pinfo[6]
        if gender:
            if sex_int in gender:
                pdx.mdc = gender[sex_int]
            else:
                pdx.sex_conflict = True
                pdx.mdc = gender.get(2, pdx.mdc)
        else:
            pdx.mdc = pinfo[0]

    # HAC candidates on secondary diagnoses.
    for s in sdx:
        info = data.dx.get(s.code)
        if not info:
            continue
        hac_numbers, hac_operands = info[8], info[9]
        if any(a.startswith("HAC") for a in s.hac_attrs) and hac_numbers:
            distinct = len(set(hac_numbers))
            for i in range(distinct):
                num = hac_numbers[i]
                op = next((o for o in hac_operands if str(num) in o), "")
                s.hacs.append([num, op, "NOT_ON_HAC_LIST"])

    # The attribute mask.
    mask = Mask()
    for s in sdx:
        for a in s.attrs | s.cat | s.hac_attrs:
            mask.add(SDX, a)
    for p in pxs:
        for a in p.attrs:
            mask.add(NONE, a, p.suppress)
    for attrs in cluster_attrs:
        for a in attrs:
            mask.add(NONE, a)
    for a in pdx.attrs | pdx.hac_attrs | pdx.cat:
        mask.add(PDX, a)
    if not pdx.valid:
        mask.add(PDX, "invalid_pdx")
    if re.match(r"^[VWXYvwxy]", pdx.code):
        mask.add(PDX, "pdx_ecode")
    known = {1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 43, 50, 51, 61, 62, 63, 64, 65, 66, 69, 70, 81, 82, 83, 84, 85, 86,
             87, 88, 89, 90, 91, 92, 93, 94, 95}
    if dstat != 20:
        mask.add(NONE, "ALIVE")
    if dstat not in known:
        mask.add(NONE, "invalid_dstat")
    elif dstat == 7:
        mask.add(NONE, "AMA")
    elif dstat == 20:
        mask.add(NONE, "DIED")
    if dstat in XFRNBA:
        mask.add(NONE, "XFRNBA")
    mask.add(NONE, "ANYDX")
    if pdx.has_attr("incident"):
        if all((not s.valid) or s.has_attr("incident") for s in sdx):
            mask.add(ONLY, "incident")
    if sex_int == -1 and pdx.sex_conflict:
        mask.add(NONE, "invalid_sex")
    return pdx, sdx, pxs, mask, dstat


def _clinsig_order(sdx: list[Dx]) -> list[Dx]:
    """Secondary diagnoses in the reference implementation's order: MCCs, then CCs, then the rest, by code."""
    return sorted(sdx, key=lambda s: ({"MCC": 0, "CC": 1}.get(s.severity, 2), s.code))


def _severity(sdx: list[Dx], suppress: frozenset, final: bool) -> str:
    best = "NON_CC"
    for s in sdx:
        s.suppressed = bool(suppress) and any(a.lower() in suppress for a in s.attrs)
        if s.suppressed or s.excluded or s.death_excluded:
            continue
        if final and any(h[2] == "HAC_CRITERIA_MET" for h in s.hacs):
            continue
        if SEV_RANK[s.severity] < SEV_RANK[best]:
            best = s.severity
    return best


def _eval_mdc(mdc: int, data: Data, pdx: Dx, sdx: list[Dx], pxs: list[Px], mask: Mask, final: bool):
    """First formula of the MDC that matches, with the claim severity it was evaluated with."""
    sev = "NONE"
    for f in data.formulas.get(mdc, []):
        sev = _severity(sdx, f.suppress, final)
        ctx = Ctx(mask, mdc, [pdx] + sdx, pxs, sev)
        if evaluate(f.tree, ctx):
            return f, ctx.grc, sev
    return None, 0, sev


def _run(data: Data, pdx: Dx, sdx: list[Dx], pxs: list[Px], mask: Mask, final: bool):
    """Pre-MDC, reroute, principal diagnosis MDC, reroute: the DRG chain of the reference implementation."""
    stops = [0]
    pre, grc, sev = _eval_mdc(0, data, pdx, sdx, pxs, mask, final)
    if pre is not None and grc:
        return {"ungroupable": grc}
    match, reroute_match = pre, None
    if pre is not None and pre.reroute:
        new, grc, sev = _eval_mdc(pre.reroute, data, pdx, sdx, pxs, mask, final)
        if new is not None and grc:
            return {"ungroupable": grc}
        if new is not None and new.reroute:
            new, grc, sev = _eval_mdc(new.reroute, data, pdx, sdx, pxs, mask, final)
            if new is not None and grc:
                return {"ungroupable": grc}
        stops.append(pre.reroute)
        reroute_match = new
    has_match = (pre is not None) or (reroute_match is not None)
    pdx_match = None
    if not has_match:
        pdx_match, grc, sev = _eval_mdc(pdx.mdc, data, pdx, sdx, pxs, mask, final)
        if pdx_match is not None and grc:
            return {"ungroupable": grc}
        stops.append(pdx.mdc)
        if reroute_match is None and pdx_match is not None and pdx_match.reroute:
            new, grc, sev2 = _eval_mdc(pdx_match.reroute, data, pdx, sdx, pxs, mask, final)
            if new is not None and grc:
                return {"ungroupable": grc}
            sev = sev2
            if new is not None and new.reroute:
                new, grc, sev = _eval_mdc(new.reroute, data, pdx, sdx, pxs, mask, final)
                if new is not None and grc:
                    return {"ungroupable": grc}
            stops.append(pdx_match.reroute)
            reroute_match = new
    if reroute_match is not None:
        match = reroute_match
    elif pdx_match is not None:
        match = pdx_match
    if match is None or match.drg == 0:
        return {"ungroupable": 0, "error": "no formula matched"}
    mdc = pdx.mdc
    if stops and stops[-1] == 29:
        mdc = 24 if 24 in stops else 25 if 25 in stops else stops[-2]
    elif stops[-1] != 0:
        mdc = stops[-1]
    if match.drg == 998:
        sev = "NONE"
    return {"formula": match, "mdc": mdc, "severity": sev}


def _hac(data: Data, pdx: Dx, sdx: list[Dx], pxs: list[Px], mask: Mask, exempt: bool):
    """Hospital-acquired conditions: status per HAC on each secondary diagnosis; True if the claim is ungroupable."""
    met: dict[int, list[Dx]] = {}
    invalid_poa = False
    for s in sdx:
        for h in s.hacs:
            if s.poa in POA_CRITERIA_IGNORED:
                h[2] = "HAC_CRITERIA_NOT_MET"
            elif s.excluded:
                h[2] = "HAC_NOT_APPLICABLE_EXCLUSION"
            else:
                status = "HAC_CRITERIA_NOT_MET"
                ctx = Ctx(mask, 0, sdx, pxs, "NONE")
                for tree in data.hac_formulas.get(h[0], []):
                    if evaluate(tree, ctx, suppress_check=False):
                        status = "HAC_CRITERIA_MET"
                        break
                h[2] = status
                if s.poa in POA_INVALID or s.poa not in {"N", "U", "Y", "W"}:
                    invalid_poa = True
                if status == "HAC_CRITERIA_MET":
                    met.setdefault(h[0], []).append(s)
    for s in sdx:
        for h in s.hacs:
            if h[0] in (8, 10, 11, 12, 13, 14):
                tag = f"hac{h[0]:02d}_proc"
                for p in pxs:
                    if any(tag in a for a in p.attrs) and f"HAC_{h[0]:02d}" not in p.hac_usage:
                        p.hac_usage.append(f"HAC_{h[0]:02d}")
    if exempt:
        for s in sdx:
            for h in s.hacs:
                h[2] = "HAC_NOT_APPLICABLE_EXEMPT"
        return False
    on_show = any(any(h[1] == "hac06_show" for h in s.hacs) and s.has_attr("hac06_show") for s in sdx)
    ungroupable = False
    for num, codes in met.items():
        if num == 6:
            not_show = [s for s in codes if not any(a == "hac06_show" for a in s.hac_attrs)]
            if not_show and any(s.poa not in {"N", "U", "Y", "W"} for s in codes):
                ungroupable = True
        else:
            if any(s.poa not in {"N", "U", "Y", "W"} for s in codes) or invalid_poa:
                ungroupable = True
    del on_show
    return ungroupable


def _flag(s: Dx, final: bool) -> str:
    if s.death_excluded and not s.excluded:
        flag = "NEITHER"
    elif (s.death_excluded or s.excluded) and s.severity == "MCC":
        flag = "MCC_EXCLUDED"
    elif (s.death_excluded or s.excluded) and s.severity == "CC":
        flag = "CC_EXCLUDED"
    elif s.suppressed and s.severity == "MCC":
        flag = "MCC_EXCLUDED_BY_DRG_LOGIC"
    elif s.suppressed and s.severity == "CC":
        flag = "CC_EXCLUDED_BY_DRG_LOGIC"
    elif s.severity in ("MCC", "CC"):
        flag = s.severity
    else:
        flag = "NEITHER"
    if final and not s.suppressed and any(h[2] == "HAC_CRITERIA_MET" for h in s.hacs):
        flag = "NEITHER"
    return flag


def _result(data: Data, r: dict) -> dict:
    if "ungroupable" in r:
        return {"drg": "999", "mdc": "00", "base_drg": "999", "med_surg": "NONE", "severity": "NONE",
                "return_code": RETURN_CODES.get(r["ungroupable"], str(r["ungroupable"]))}
    f = r["formula"]
    ms = {"SURGICAL": "SURGICAL", "MEDICAL": "MEDICAL"}.get((f.surgical or "").upper(), "NONE")
    return {"drg": f"{f.drg:03d}", "mdc": f"{r['mdc']:02d}", "base_drg": f"{f.base:03d}", "med_surg": ms,
            "severity": r["severity"], "return_code": "OK"}


def group_one(claim: dict, version: str | None = None, *, poa_exempt: bool = False) -> dict:
    v = normalize_version(version or claim.get("version") or version_for_discharge(claim.get("discharge_date")))
    data = load(v)
    pdx, sdx_in, pxs, mask, _dstat = _prepare(claim, data)
    sdx = _clinsig_order(sdx_in)

    initial = _run(data, pdx, sdx, pxs, mask, final=False)
    init_flags = {id(s): _flag(s, False) for s in sdx}
    init_res = _result(data, initial)
    hac_ungroupable = False
    if "ungroupable" not in initial:
        hac_ungroupable = _hac(data, pdx, sdx, pxs, mask, poa_exempt)
    if "ungroupable" in initial:
        final = initial
    elif hac_ungroupable:
        final = {"ungroupable": 9}
    else:
        final = _run(data, pdx, sdx, pxs, mask, final=True)
    fin = _result(data, final)
    flags = {id(s): _flag(s, True) for s in sdx}
    if "ungroupable" in initial:
        # The reference implementation stops before marking, so every flag keeps its default.
        flags = init_flags = {id(s): "NEITHER" for s in sdx}
    hac_changed = fin["drg"] != init_res["drg"] and any(h[2] == "HAC_CRITERIA_MET" for s in sdx for h in s.hacs)
    categories = len({h[0] for s in sdx for h in s.hacs if h[2] == "HAC_CRITERIA_MET"})
    out = {
        "grouper": "python",
        "version": data.version if v != "v44.1" else "v44",
        **fin,
        "drg_title": data.drg_titles.get(fin["drg"], ""),
        "mdc_title": data.mdc_titles.get(fin["mdc"], ""),
        "initial": {k: init_res[k] for k in ("drg", "mdc", "return_code", "severity")},
        "hac": {"status": "FINAL_DRG_CHANGES" if hac_changed else (
            "FINAL_DRG_NO_CHANGE" if categories else "NOT_APPLICABLE"), "categories": categories},
        "pdx": {"code": pdx.code, "poa": pdx.poa, "recognized": pdx.valid},
        "sdx": [{"code": s.code, "poa": s.poa, "recognized": s.valid, "severity_final": flags[id(s)],
                 "severity_initial": init_flags[id(s)],
                 "hacs": [{"hac": h[0], "list": h[1], "status": h[2],
                           "title": data.hac_titles.get(str(h[0]), "")} for h in s.hacs if h[0]]}
                for s in sdx_in],
        "px": [{"code": p.code, "recognized": p.valid, "or": p.valid and "nonor" not in p.attrs,
                "hac_usage": p.hac_usage} for p in pxs],
    }
    if v == "v44.1":
        out["requested_version"] = "v44.1"
        out["note"] = "v44.1 software isn't posted yet; grouped with v44"
    return out


def group_py(claims: list[dict] | dict, version: str | None = None, *, poa_exempt: bool = False):
    """Group one claim or a list of claims (same input as ccc.drg.group) without Java."""
    if isinstance(claims, dict):
        return group_one(claims, version, poa_exempt=poa_exempt)
    return [group_one(c, version, poa_exempt=poa_exempt) for c in claims]


def code_level(code: str, version: str = "v44") -> str:
    """CC/MCC level of a diagnosis code as a secondary diagnosis in a version: MCC, CC or NON_CC."""
    info = load(version).dx.get(code.replace(".", "").upper())
    return {"MCC": "MCC", "CC": "CC"}.get(info[1], "NON_CC") if info else "NON_CC"


def exists(version: str) -> bool:
    v = normalize_version(version)
    return (DERIVED / f"msdrg_{'v44' if v == 'v44.1' else v}.json.gz").exists()


def derived_path(version: str) -> Path:
    return DERIVED / f"msdrg_{normalize_version(version)}.json.gz"
