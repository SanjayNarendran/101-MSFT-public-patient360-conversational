"""Building blocks for the frozen challenge set (data/challenge).

Each challenge case is a compact chart: a few structured rows, short note excerpts and sometimes transcript turns,
with the clinical truth, what the documentation supports, the codes as coded, and the findings, queries and DRGs the
engines should produce. Content modules (ch_inpatient.py, ch_births.py, ch_outpatient.py) define the cases with the
Case class below; author_challenge.py writes them in a fixed order.

Quotes are located in the note and transcript text when the case is built, so every evidence span has exact
offsets. DRGs come from CMS's MS-DRG grouper (cached in grouper_challenge.json); prices follow the payer's method in
F1c's profile.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import textwrap
from typing import Any

from casekit import APP, AUTHORING, money
from org import HOSPITALS, PAYERS
from pricing import claim as grouper_claim, medicare_drg, nc_drg, pfs

CHALLENGE = APP / "data" / "challenge"
GROUPER_CACHE = AUTHORING / "grouper_challenge.json"
AS_OF = "2026-12-14T09:00:00"
INPATIENT_SETTINGS = ("inpatient", "obstetric_inpatient", "newborn")

GL = {"FY2026": "ICD10CM-GUIDELINES-FY2026", "FY2027": "ICD10CM-GUIDELINES-FY2027"}

# Rules the findings cite. GL-* rules take the guideline year of the claim; the rest have fixed versions.
# (version, version_id) for non-guideline rules.
FIXED = {
    "QUERY-TEMPLATE": ("2026", "AHIMA-ACDIS-QUERY-2026"),
    "EM-MDM-ED": ("CPT2026", "CPT-2026"),
    "EM-MDM-OFFICE": ("CPT2026", "CPT-2026"),
    "EM-CRITICAL-CARE": ("CPT2026", "CPT-2026"),
    "NCCI-CH6-ENDOSCOPY": ("2026", "NCCI-PM-2026"),
    "STATUS-TWO-MIDNIGHT": ("2024", "CMS-4201-F"),
    "PAYER-CCH-SEPSIS": ("2025-11", "CC.PP.073-2025-11"),
    "ECQM-PC02": ("CMS334v7", "ECQM-2026"),
    "ECQM-PC07": ("CMS1028v4", "ECQM-2026"),
    "VITAL-NC-WORKSHEET": ("2003-revision", "NCHS-WORKSHEET"),
    "HCC-V28": ("PY2027", "hcc-v28-py2027"),
    "CODESET-VALID-DATE": ("FY2027", "ICD10CM-FY2027"),
    "SIG-SIRS": ("1992", "SIG-SIRS-1992"),
    "SIG-SEPSIS3": ("2016", "SIG-SEPSIS3-2016"),
    "SIG-KDIGO": ("2012", "SIG-KDIGO-2012"),
    "SIG-ASPEN": ("2012", "SIG-ASPEN-AND-2012"),
    "SIG-GLIM": ("2019", "SIG-GLIM-2019"),
    "SIG-PPH": ("2017", "SIG-ACOG-PPH-2017"),
}
DEFAULT_CITATION = {
    "GL-PROVIDER-DOCUMENTATION": "Section I.A.19",
    "GL-ADDITIONAL-DIAGNOSES": "Section III",
    "GL-UNCERTAIN-INPATIENT": "Sections II.H and III.C",
    "GL-UNCERTAIN-OUTPATIENT": "Section IV.H",
    "GL-OUTPATIENT-DIAGNOSTIC": "Section IV.K",
    "GL-OUTPATIENT-FIRST-LISTED": "Sections IV.A.2, IV.G",
    "GL-POA": "Appendix I",
    "GL-CH1-SEVERE-SEPSIS": "Sections I.C.1.d.1.a, I.C.1.d.1.b, I.C.1.d.4",
    "GL-CH9-HTN-HEART": "Section I.C.9.a.1",
    "GL-CH10-RESP-FAILURE": "Section I.C.10.b",
    "GL-CH12-PRESSURE-ULCER": "Sections I.C.12.a, I.B.14",
    "GL-CH15-IN-CHILDBIRTH": "Section I.C.15.a.3",
    "GL-CH15-PDX-DELIVERY": "Section I.C.15.b.4",
    "GL-CH15-O80-ALONE": "Section I.C.15.n",
    "GL-CH15-PREEXISTING-HTN": "Section I.C.15.d",
    "GL-CH15-GDM": "Section I.C.15.i",
    "GL-CH16-Z38": "Sections I.C.16.a.2, I.C.21.c.12",
    "GL-CH16-Z05": "Section I.C.16.b",
    "GL-CH16-PREMATURITY": "Section I.C.16.d",
    "GL-CH21-HISTORY": "Section I.C.21.c.4",
    "GL-CH21-BMI": "Sections I.C.21.c.3 (Z68), I.B.14",
    "QUERY-TEMPLATE": "AHIMA/ACDIS Guidelines for Achieving a Compliant Query Practice (2026 Update)",
    "EM-MDM-ED": "CPT 2026 E/M guidelines, emergency department services, levels of medical decision making",
    "EM-MDM-OFFICE": "CPT 2026 E/M guidelines, office or other outpatient services, levels of medical decision making",
    "EM-CRITICAL-CARE": "CPT 2026 critical care services guidelines (99291 for the first 30-74 minutes)",
    "NCCI-CH6-ENDOSCOPY": "Medicare NCCI Policy Manual, effective 1 January 2026, Chapter VI (digestive system), "
                          "endoscopic services",
    "STATUS-TWO-MIDNIGHT": "42 CFR 412.3(d)(1), applied to Medicare Advantage by 42 CFR 422.101(b)(2)",
    "PAYER-CCH-SEPSIS": "Carolina Complete Health payment policy CC.PP.073, Sepsis Diagnosis, last review 11/2025",
    "ECQM-PC02": "eCQI Resource Center, CMS334v7 (PC-02 Cesarean Birth), 2026 performance period",
    "ECQM-PC07": "eCQI Resource Center, CMS1028v4 (PC-07 Severe Obstetric Complications), 2026 performance period",
    "VITAL-NC-WORKSHEET": "NCHS facility worksheet for the certificate of live birth, 2003 revision",
    "HCC-V28": "CMS-HCC model V28, payment year 2027 initial mappings",
    "CODESET-VALID-DATE": "HIPAA code set rule, 45 CFR 162.1002: the code set valid on the discharge or service date",
    "SIG-SIRS": "Bone RC et al., ACCP/SCCM consensus definitions (SIRS), Chest 1992",
    "SIG-SEPSIS3": "Singer M et al., Third International Consensus Definitions for Sepsis (Sepsis-3), JAMA 2016",
    "SIG-KDIGO": "KDIGO Clinical Practice Guideline for Acute Kidney Injury, 2012",
    "SIG-ASPEN": "ASPEN/Academy consensus characteristics for adult malnutrition (White et al., 2012)",
    "SIG-GLIM": "GLIM criteria for the diagnosis of malnutrition (Cederholm et al., 2019)",
    "SIG-PPH": "ACOG Practice Bulletin 183, postpartum hemorrhage (reVITALize definition), 2017",
}



REGISTRY: list["Case"] = []
TEMPLATES: dict[str, dict] = {}


def template(template_id: str, title: str, module: str, held_out: bool, covers: list[str]) -> str:
    TEMPLATES[template_id] = {"template_id": template_id, "title": title, "module": module, "held_out": held_out,
                              "covers": covers}
    return template_id


def T(s: str) -> str:
    """'2026-10-14 16:20' -> '2026-10-14T16:20:00'."""
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M").strftime("%Y-%m-%dT%H:%M:%S")


def fy(d: str) -> str:
    day = dt.date.fromisoformat(d[:10])
    return "FY2027" if day >= dt.date(2026, 10, 1) else "FY2026"


def clean_text(s: str) -> str:
    return textwrap.dedent(s).strip("\n").rstrip() + "\n"


class Case:
    """One challenge case. Methods add evidence, answers and expected output; build() returns the JSON."""

    def __init__(self, template_id: str, variant: str, *, title: str, setting: str, hospital: str, payer: str,
                 age: int, sex: str, admit: str, discharge: str, clean: bool = False, features: tuple = (),
                 module: str | None = None, summary: str = "", claim_state: str = "pre_bill",
                 age_days: tuple[int, int] | None = None):
        self.n = len(REGISTRY) + 1
        self.case_id = f"ch-{self.n:03d}"
        self.csn = f"98{self.n:08d}"
        self.tpl = TEMPLATES[template_id]
        self.variant = variant
        self.title, self.setting, self.hospital, self.payer = title, setting, hospital, payer
        self.module = module or self.tpl["module"]
        self.age, self.sex, self.age_days = age, sex, age_days
        self.admit, self.discharge = T(admit), T(discharge)
        self.clean, self.features, self.summary, self.claim_state = clean, list(features), summary, claim_state
        self.rows: dict[str, list[dict]] = {}
        self.notes: list[dict] = []
        self.turns: list[dict] = []
        self.transcript_meta: dict | None = None
        self.truths: list[dict] = []
        self.supported: list[dict] = []
        self.mentions_: list[dict] = []
        self.billed_dx: list = []
        self.billed_px: list = []
        self.billed_pro: list = []
        self.exp_dx: list | None = None
        self.exp_px: list | None = None
        self.exp_pro: list | None = None
        self.findings_: list[dict] = []
        self.queries_: list[dict] = []
        self.extra: dict[str, Any] = {}
        self.whatifs: dict[str, list] = {}
        self.code_fy = fy(self.discharge if setting in INPATIENT_SETTINGS else self.admit)
        REGISTRY.append(self)

    # --- evidence ---------------------------------------------------------------------------------------------
    def _row(self, table: str, ts: str, **fields) -> str:
        row = {"csn": self.csn, "ts": T(ts), **fields}
        self.rows.setdefault(table, []).append(row)
        key = fields.get("test") or fields.get("measure") or fields.get("drug") or fields.get("kind") or table
        return f"{table}:{key}@{T(ts)}"

    def lab(self, ts: str, test: str, value: float | None, unit: str, flag: str | None = None,
            text: str | None = None) -> str:
        return self._row("lab", ts, test=test, value=value, text=text, unit=unit, flag=flag)

    def vital(self, ts: str, measure: str, value: float | None, unit: str | None = None, text: str | None = None) -> str:
        units = {"sbp": "mmHg", "dbp": "mmHg", "map": "mmHg", "hr": "/min", "temp_c": "Cel", "rr": "/min",
                 "spo2": "%", "fio2": "%", "o2_lpm": "L/min", "gcs": "{score}", "weight_kg": "kg", "bmi": "kg/m2",
                 "urine_ml": "mL", "qbl_ml": "mL", "cervix_cm": "cm", "pain": "{score}", "cam_icu": None,
                 "o2_device": None, "rass": "{score}", "station": None, "fhr_category": None}
        return self._row("flowsheet", ts, measure=measure, value=value, text=text, unit=unit or units.get(measure))

    def vitals(self, ts: str, **values) -> list[str]:
        return [self.vital(ts, k, v) for k, v in values.items()]

    def med(self, ts: str, drug: str, dose: str, unit: str, route: str, reason: str | None = None) -> str:
        return self._row("mar", ts, drug=drug, dose=dose, unit=unit, route=route, order_reason=reason)

    def order(self, ts: str, kind: str, detail: str) -> str:
        return self._row("orders", ts, kind=kind, detail=detail)

    def table(self, table: str, **fields) -> None:
        self.rows.setdefault(table, []).append({"csn": self.csn, **fields} if table not in ("ob_episode",) else fields)

    def ev(self, ref_: str) -> dict:
        table, rest = ref_.split(":", 1)
        key, ts = rest.split("@")
        for r in self.rows.get(table, []):
            k = r.get("test") or r.get("measure") or r.get("drug") or r.get("kind")
            if k == key and r["ts"] == ts:
                value = r.get("value") if r.get("value") is not None else (r.get("text") or r.get("dose")
                                                                           or r.get("detail"))
                return {"ref": ref_, "kind": table, "ts": ts, "value": value}
        raise KeyError(f"{self.case_id}: no row {ref_}")

    def ev_table(self, table: str, idx: int, field: str) -> dict:
        row = self.rows[table][idx]
        return {"ref": f"{table}:{self.csn}#{field}", "kind": table, "field": field, "value": row[field]}

    def note(self, key: str, kind: str, author_role: str, service_from: str, signed: str | None, title: str,
             text: str, status: str = "signed") -> str:
        note_id = f"{self.case_id}-{key}"
        self.notes.append({"note_id": note_id, "csn": self.csn, "kind": kind, "author_role": author_role,
                           "service_from": T(service_from), "signed_ts": T(signed) if signed else None,
                           "status": status, "title": title, "text": clean_text(text)})
        return note_id

    def _note(self, key: str) -> dict:
        nid = f"{self.case_id}-{key}"
        for n in self.notes:
            if n["note_id"] == nid:
                return n
        raise KeyError(f"{self.case_id}: no note {key}")

    def q(self, key: str, quote: str, nth: int = 1) -> dict:
        """A span of a note. Whitespace in the quote matches any run of spaces and line breaks in the note; the
        returned quote is the note's own text between start and end."""
        n = self._note(key)
        pattern = r"\s+".join(re.escape(w) for w in quote.split())
        found = list(re.finditer(pattern, n["text"]))
        if len(found) < nth:
            raise ValueError(f"{self.case_id}: quote not in {n['note_id']}: {quote!r}")
        m = found[nth - 1]
        return {"ref": f"note:{n['note_id']}", "kind": "note", "note_id": n["note_id"], "start": m.start(),
                "end": m.end(), "quote": m.group(0)}

    def transcript(self, start: str, end: str, speakers: list[dict]) -> None:
        self.transcript_meta = {"transcript_id": f"{self.case_id}-t1", "ts_start": T(start), "ts_end": T(end),
                                "source": "ambient_synthetic", "speakers": speakers}

    def turn(self, ts: str, speaker: str, text: str) -> int:
        role = next(s["role"] for s in self.transcript_meta["speakers"] if s["id"] == speaker)
        self.turns.append({"turn": len(self.turns) + 1, "ts": T(ts), "speaker": speaker, "role": role,
                           "text": " ".join(text.split())})
        return len(self.turns)

    def tq(self, turn: int, quote: str) -> dict:
        t = self.turns[turn - 1]
        i = t["text"].find(quote)
        if i < 0:
            raise ValueError(f"{self.case_id}: quote not in turn {turn}: {quote!r}")
        tid = self.transcript_meta["transcript_id"]
        return {"ref": f"transcript:{tid}#turn:{turn}", "kind": "transcript", "transcript_id": tid, "turn": turn,
                "start": i, "end": i + len(quote), "quote": quote}

    # --- answers ----------------------------------------------------------------------------------------------
    def truth(self, condition: str, present: bool, detail: str = "", **extra) -> None:
        self.truths.append({"condition": condition, "present": present, "detail": detail, **extra})

    def supports(self, condition: str, code: str | None, status: str, why: str, evidence: list | tuple = ()) -> None:
        self.supported.append({"condition": condition, "code": code, "expected_status": status, "why": why,
                               "evidence": list(evidence)})

    def mention(self, key: str, quote: str, condition: str, assertion: str, nth: int = 1) -> None:
        if key.startswith("turn"):
            e = self.tq(int(key[4:]), quote)
        else:
            e = self.q(key, quote, nth)
        self.mentions_.append({**e, "condition": condition, "assertion": assertion})

    def billed(self, dx: list | None = None, px: list | None = None, pro: list | None = None) -> None:
        self.billed_dx, self.billed_px, self.billed_pro = list(dx or []), list(px or []), list(pro or [])

    def expect(self, dx: list | None = None, px: list | None = None, pro: list | None = None) -> None:
        self.exp_dx = list(dx) if dx is not None else list(self.billed_dx)
        self.exp_px = list(px) if px is not None else list(self.billed_px)
        self.exp_pro = list(pro) if pro is not None else list(self.billed_pro)

    def whatif(self, key: str, dx: list) -> None:
        """An alternate claim to group and price (for example, the claim if the payer removed a diagnosis)."""
        self.whatifs[key] = list(dx)

    def rv(self, rule_id: str, citation: str | None = None) -> dict:
        if rule_id.startswith("GL-"):
            version, version_id = self.code_fy, GL[self.code_fy]
        elif rule_id == "CODESET-VALID-DATE":
            version, version_id = self.code_fy, f"ICD10CM-{self.code_fy}"
        else:
            version, version_id = FIXED[rule_id]
        return {"rule_id": rule_id, "version": version, "version_id": version_id,
                "citation": citation or DEFAULT_CITATION[rule_id]}

    def finding(self, type_: str, summary: str, *, evidence: list, rules: list, code_from: str | None = None,
                code_to: str | None = None, direction: str = "neutral", record: str = "facility_claim",
                module: str | None = None, confidence: str = "high", poa_from: str | None = None,
                poa_to: str | None = None, dollars: str | float | None = "auto", decides: str = "") -> str:
        fid = f"{self.case_id}-f{len(self.findings_) + 1:02d}"
        rule_versions = [self.rv(r) if isinstance(r, str) else self.rv(*r) for r in rules]
        f = {"finding_id": fid, "csn": self.csn, "type": type_, "record": record, "module": module or self.module,
             "summary": summary, "code_from": code_from, "code_to": code_to, "direction": direction,
             "dollars_delta": None, "confidence": confidence, "evidence": evidence, "rule_versions": rule_versions,
             "status": "open", "action_ids": []}
        if poa_from is not None or poa_to is not None:
            f["poa_from"], f["poa_to"] = poa_from, poa_to
        f["rule"] = {"rule_id": rule_versions[0]["rule_id"], "citation": rule_versions[0]["citation"],
                     "decides": decides or summary}
        f["_dollars"] = dollars
        self.findings_.append(f)
        return fid

    def query(self, condition: str, title: str, question: str, options: list[str], indicators: list[dict], *,
              format_: str = "multiple_choice", new_diagnosis: bool = True, prov_role: str = "attending",
              sent: str | None = None, if_answered: dict | None = None, finding_id: str | None = None,
              poa: bool = False, kind: str = "clarification") -> str:
        qid = f"{self.case_id}-q{len(self.queries_) + 1:02d}"
        self.queries_.append({"query_id": qid, "csn": self.csn, "prov_role": prov_role, "condition": condition,
                              "kind": kind, "title": title, "question": question, "format": format_,
                              "options": options, "indicators": indicators, "new_diagnosis": new_diagnosis,
                              "poa": poa, "drafted_ts": sent or AS_OF, "sent_ts": None, "final_ts": None,
                              "status": "drafted", "_if_answered": if_answered or {}, "finding_id": finding_id})
        return qid

    def set(self, **kw) -> None:
        self.extra.update(kw)

    # --- grouping and pricing ---------------------------------------------------------------------------------
    def los(self) -> int:
        a, d = dt.date.fromisoformat(self.admit[:10]), dt.date.fromisoformat(self.discharge[:10])
        return max((d - a).days, 0)

    def grouper_claim(self, dx: list, px: list) -> dict:
        extra = {}
        if self.age_days:
            extra = {"age_days_admit": self.age_days[0], "age_days_discharge": self.age_days[1]}
        return grouper_claim(self.age, self.sex, self.discharge[:10], self.los(), dx=dx,
                             px=[c for c, _ in px], **extra)

    def price_drg(self, drg: str) -> dict:
        h = HOSPITALS[self.hospital]
        p = PAYERS[self.payer]
        if p["kind"] == "medicaid_plan":
            if self.code_fy != "FY2027":
                raise ValueError(f"{self.case_id}: NC Medicaid v43 weights aren't loaded; use FY2027 dates")
            out = nc_drg(drg, h["ccn"])
        else:
            m = (medicare_drg(drg, h["ccn"], "CMS-1833-FR", "ipps-fy2026")
                 if self.code_fy == "FY2026" else medicare_drg(drg, h["ccn"]))
            pct = p["pricing"].get("inpatient_pct_of_medicare", 1.0)
            out = dict(m, price=money(m["price"] * pct), pct_of_medicare=pct)
            if pct != 1.0:
                out["method"] = (f"{pct:.0%} of the Medicare {self.code_fy} IPPS operating payment (contract "
                                 f"modeled, illustrative).")
        return {"drg": drg, "title": out["title"], "weight": out["weight"], "price": out["price"],
                "version_id": out["version_id"], "base_rate": out["base_rate"], "method": out["method"]}

    def price_pro(self, code: str, modifiers: list | None = None, units: int = 1) -> float:
        p = PAYERS[self.payer]
        setting = "nonfacility" if self.setting == "clinic" else "facility"
        year = self.admit[:4]
        amt = pfs(code, year, setting, units)["amount"]
        return money(amt * p["pricing"].get("professional_pct_of_medicare", 1.0))


# --- grouper cache ----------------------------------------------------------------------------------------------
def load_cache() -> dict:
    return json.loads(GROUPER_CACHE.read_text()) if GROUPER_CACHE.exists() else {}


def run_grouper(claims: dict[str, dict]) -> dict[str, dict]:
    """Group claims with CMS's grouper (through ccc.drg.grouper) when Java is present; otherwise read the cache."""
    import sys  # noqa: PLC0415
    cache = load_cache()
    out, todo = {}, {}
    for k, c in claims.items():
        hit = cache.get(k)
        if hit and hit.get("claim") == c:
            out[k] = hit
        else:
            todo[k] = c
    if todo:
        sys.path.insert(0, str(APP))
        from ccc.drg import grouper  # noqa: PLC0415
        if not grouper.available():
            raise RuntimeError(f"{len(todo)} claims need CMS's grouper and Java isn't available")
        keys = list(todo)
        res = grouper.group([todo[k] for k in keys], use_cache=False)
        for k, r in zip(keys, res):
            cache[k] = out[k] = {
                "drg": r["drg"], "mdc": r["mdc"], "version": r["version"], "grouper": r["grouper"],
                "return_code": r["return_code"], "severity": r["severity"],
                "sdx": [{"code": x["code"], "severity": x["severity_final"]} for x in r.get("sdx", [])],
                "mce_edits": (r.get("mce") or {}).get("code_edits") or [], "claim": todo[k]}
        GROUPER_CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1) + "\n")
    return out


def prune_cache(keys: set[str]) -> int:
    """Drop cached groupings no case uses any more; returns how many were dropped."""
    cache = load_cache()
    stale = [k for k in cache if k not in keys]
    if stale:
        GROUPER_CACHE.write_text(json.dumps({k: v for k, v in sorted(cache.items()) if k in keys}, indent=1) + "\n")
    return len(stale)


def lines(dx: list) -> list[dict]:
    return [{"line": i, "code": c, "poa": p} for i, (c, p) in enumerate(dx, 1)]


def px_lines(px: list) -> list[dict]:
    return [{"line": i, "code": c, "px_date": d} for i, (c, d) in enumerate(px, 1)]


def build(case: Case, groups: dict[str, dict]) -> dict:
    """The case's JSON, with DRGs from `groups` and the dollars attributed to findings."""
    c = case
    exp_dx = c.exp_dx if c.exp_dx is not None else c.billed_dx
    exp_px = c.exp_px if c.exp_px is not None else c.billed_px
    exp_pro = c.exp_pro if c.exp_pro is not None else c.billed_pro
    drg_block = None
    delta = 0.0
    if c.setting in INPATIENT_SETTINGS:
        b, e = groups[f"{c.case_id}:billed"], groups[f"{c.case_id}:expected"]
        pb, pe = c.price_drg(b["drg"]), c.price_drg(e["drg"])
        delta = money(pe["price"] - pb["price"]) if pb["price"] is not None and pe["price"] is not None else None
        drg_block = {
            "as_billed": {k: pb[k] for k in ("drg", "title", "weight", "price", "version_id")},
            "recomputed": {k: pe[k] for k in ("drg", "title", "weight", "price", "version_id")},
            "payer_method": pe["method"], "base_rate": pe["base_rate"], "delta": delta,
            "provisional": False,
            "grouper_version": "MS-DRG v44" if c.code_fy == "FY2027" else "MS-DRG v43",
            "steps": [{"code": e["claim"]["pdx"]["code"], "effect": "principal diagnosis"}]
                     + [{"code": x["code"], "effect": x["severity"]} for x in e["sdx"]
                        if x["severity"] not in ("NEITHER",)]
                     + [{"code": x["code"], "effect": f"{x['severity']} as billed"} for x in b["sdx"]
                        if x["severity"] not in ("NEITHER",) and x["code"] not in {y["code"] for y in e["sdx"]}],
            "grouper": {"engine": "CMS MS-DRG grouper and Medicare Code Editor v44 (Java), run through "
                                  "ccc.drg.grouper", "run_on": "2026-12-14",
                        "as_billed": {k: b[k] for k in ("drg", "severity", "sdx", "mce_edits")},
                        "expected": {k: e[k] for k in ("drg", "severity", "sdx", "mce_edits")}},
        }
    # dollars attribution
    whatifs = {}
    for key, dx in c.whatifs.items():
        g = groups[f"{c.case_id}:whatif:{key}"]
        pr = c.price_drg(g["drg"])
        whatifs[key] = {"codes": [x[0] for x in dx], "drg": g["drg"], "title": pr["title"], "weight": pr["weight"],
                        "price": pr["price"],
                        "delta_from_billed": money(pr["price"] - drg_block["as_billed"]["price"])}
    findings = []
    drg_carriers = [f for f in c.findings_ if f["_dollars"] == "drg"]
    pro_total = 0.0
    for f in c.findings_:
        f = dict(f)
        mode = f.pop("_dollars")
        if mode == "drg":
            f["dollars_delta"] = money(delta / len(drg_carriers)) if delta is not None else None
        elif mode == "pro":
            f["dollars_delta"] = money(c.price_pro(f["code_to"]) - c.price_pro(f["code_from"])) \
                if f["code_from"] and f["code_to"] else None
            pro_total += f["dollars_delta"] or 0.0
        elif isinstance(mode, tuple) and mode[0] == "whatif":
            f["dollars_delta"] = whatifs[mode[1]]["delta_from_billed"]
            f["dollars_basis"] = f"what-if: {mode[1]}"
        elif mode == "auto":
            if f["type"] in ("missing_documentation", "query_open"):
                f["dollars_delta"] = None
            else:
                f["dollars_delta"] = 0.0 if f["record"] in ("facility_claim", "pro_claim") else None
        else:
            f["dollars_delta"] = mode
        findings.append(f)
    if drg_block is not None and delta and not drg_carriers:
        raise ValueError(f"{c.case_id}: the DRG moves ({delta}) but no finding carries the dollars")
    queries = []
    for q in c.queries_:
        q = dict(q)
        ifa = q.pop("_if_answered")
        if ifa:
            q["if_answered"] = {}
            for answer, codes in ifa.items():
                entry = {"codes": [x[0] for x in codes]}
                g = groups.get(f"{c.case_id}:query:{q['query_id']}:{answer}")
                if g:
                    pr = c.price_drg(g["drg"])
                    entry.update(drg=g["drg"], title=pr["title"], weight=pr["weight"], price=pr["price"],
                                 note="Internal only; never shown to the provider.")
                q["if_answered"][answer] = entry
        queries.append(q)
    hosp = HOSPITALS[c.hospital]
    payer = PAYERS[c.payer]
    out = {
        "case_id": c.case_id, "schema_version": "1.0", "simulated": True, "tag": "Simulated",
        "template_id": c.tpl["template_id"], "template_title": c.tpl["title"], "variant": c.variant,
        "held_out": c.tpl["held_out"], "title": c.title, "summary": c.summary,
        "module": c.module, "setting": c.setting, "csn": c.csn,
        "hospital_id": hosp["hospital_id"], "hospital": hosp["name"], "payer_id": payer["payer_id"],
        "payer": payer["name"], "payer_kind": payer["kind"],
        "patient": {"age": c.age, "sex": c.sex, **({"age_days": list(c.age_days)} if c.age_days else {})},
        "admit_ts": c.admit, "discharge_ts": c.discharge, "service_date": c.admit[:10],
        "discharge_date": c.discharge[:10], "fiscal_year": c.code_fy,
        "code_versions": {"icd10cm": c.code_fy, "icd10pcs": c.code_fy,
                          "msdrg": "v44" if c.code_fy == "FY2027" else "v43",
                          "cpt": f"CY{c.admit[:4]}"},
        "clean": c.clean, "features": features(c), "claim_state": c.claim_state,
        "evidence": {
            "structured": c.rows,
            "notes": c.notes,
            "transcript": ({**c.transcript_meta, "turns": c.turns} if c.transcript_meta else None),
        },
        "truth": c.truths,
        "documentation_supports": c.supported,
        "billed": {"dx": lines(c.billed_dx), "px": px_lines(c.billed_px), "pro": c.billed_pro,
                   "drg": drg_block["as_billed"]["drg"] if drg_block else None},
        "expected": {
            "final_codes": lines(exp_dx), "px": px_lines(exp_px), "pro": exp_pro,
            "mentions": c.mentions_, "findings": findings, "queries": queries, "drg": drg_block,
            **({"whatif": whatifs} if whatifs else {}),
            **c.extra,
        },
    }
    return out


def features(c: Case) -> list[str]:
    """The case's tags: the ones written with it plus those its content implies."""
    out = set(c.features)
    names = {"negated": "negation", "possible": "rule_out", "historical": "historical", "family": "family_history"}
    out |= {names[m["assertion"]] for m in c.mentions_ if m["assertion"] in names}
    if c.queries_:
        out.add("query")
    if any(q["kind"] == "conflict" for q in c.queries_):
        out.add("conflicting_documentation")
    if any(q["kind"] == "clinical_validation" for q in c.queries_):
        out.add("clinical_validation")
    if any(n["status"] == "addendum" for n in c.notes):
        out.add("late_addendum")
    if c.transcript_meta:
        out.add("transcript")
    if c.clean:
        out.add("clean")
    out.add(c.code_fy.lower())
    return sorted(out)


def claims_for(case: Case) -> dict[str, dict]:
    """Every claim this case needs grouped: as billed, as expected, and each query answer."""
    if case.setting not in INPATIENT_SETTINGS:
        return {}
    exp_dx = case.exp_dx if case.exp_dx is not None else case.billed_dx
    exp_px = case.exp_px if case.exp_px is not None else case.billed_px
    out = {f"{case.case_id}:billed": case.grouper_claim(case.billed_dx, case.billed_px),
           f"{case.case_id}:expected": case.grouper_claim(exp_dx, exp_px)}
    for key, dx in case.whatifs.items():
        out[f"{case.case_id}:whatif:{key}"] = case.grouper_claim(dx, exp_px)
    for q in case.queries_:
        for answer, codes in (q["_if_answered"] or {}).items():
            out[f"{case.case_id}:query:{q['query_id']}:{answer}"] = case.grouper_claim(codes, exp_px)
    return out
