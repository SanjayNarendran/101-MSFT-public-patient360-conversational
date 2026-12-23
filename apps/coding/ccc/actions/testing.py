"""Helpers for the actions tests: a scratch database with the five reference cases, their findings and their actions.

    path = testing.reference_db(tmp / "coding.duckdb", NOW)     # builds it (CCC_DB must point at path meanwhile)

It applies every schema, seeds the rules registry, loads the system profile (hospitals, payers, providers, payer
policies) and the five cases, writes the cases' expected findings and repricing into the finding and reprice tables the
way the engines write them (a fixture: the actions code reads only those tables, never a case's expected.json or truth),
copies the cases' simulation.json files and runs build_actions for the reference cases. No network, no code tables:
code checks report 'not run'.
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
import re
import os
import sys
from pathlib import Path

from ccc import db, paths, profile, rules

FINDING_COLS = ["finding_id", "csn", "hsp_account_id", "module", "type", "record", "code_from", "code_to", "poa_from",
                "poa_to", "summary", "evidence", "rule_versions", "paths", "confidence", "direction", "dollars_delta",
                "quality", "status", "created_ts"]


def _build_module(name: str):
    if str(paths.BUILD) not in sys.path:
        sys.path.insert(0, str(paths.BUILD))
    return importlib.import_module(name)


DETAIL_KEYS = ("change", "due", "mdm", "rule", "cc_mcc", "dollars_note", "pricing", "poa_exempt", "claim_id",
               "charge_id", "query", "field", "review", "urgency",
               # a query's what-if, topic and reasons, as the engines keep them for the transcript queries (round 4)
               "if_answered", "topic", "critical_reasons", "hcc", "note_says", "notes_searched")


def expected_findings() -> list[dict]:
    """The cases' expected findings as rows, the way the engines write them (the extras in `detail`). A test fixture:
    the actions code only ever reads the finding table."""
    out = []
    for d in sorted(paths.CASES.glob("c[0-9]-*")):
        exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        for f in exp.get("findings") or []:
            row = {k: f.get(k) for k in FINDING_COLS}
            row["status"] = "open"
            row["created_ts"] = exp.get("as_of")
            row["source"] = "engines"
            extra = f.get("detail") if isinstance(f.get("detail"), dict) else {}
            row["detail"] = json.dumps({**extra, **{k: f[k] for k in DETAIL_KEYS if k in f}})
            out.append(row)
    return out


def expected_actions() -> list[dict]:
    """The actions the reference cases expect, in case order."""
    return [a for d in sorted(paths.CASES.glob("c[0-9]-*"))
            for a in json.loads((d / "expected.json").read_text())["actions"]]


def expected_reprice() -> list[dict]:
    """The cases' repricing as the engines write it (reprice rows as_billed and with_findings), a test fixture."""
    out = []
    accounts = {}
    for d in sorted(paths.CASES.glob("c[0-9]-*")):
        case = json.loads((d / "case.json").read_text(encoding="utf-8"))
        accounts.update({e["csn"]: e.get("hsp_account_id") for e in case.get("encounters") or []})
        exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        for csn, g in (exp.get("drg") or {}).items():
            for scenario, key in (("as_billed", "as_billed"), ("with_findings", "recomputed")):
                if g.get(key):
                    out.append({"hsp_account_id": accounts.get(csn), "csn": csn, "scenario": scenario,
                                "drg": g[key].get("drg"), "weight": g[key].get("weight"), "price": g[key].get("price"),
                                "record": "facility_claim"})
    return out


def write_simulation(folder: Path) -> Path:
    """The cases' simulation.json files (what the outside systems say) copied to <folder>/<case>/simulation.json, so a
    test can point CCC_SIMULATION_DIR at them or at a folder without them."""
    for d in sorted(paths.CASES.glob("c[0-9]-*")):
        src = d / "simulation.json"
        if src.exists():
            (folder / d.name).mkdir(parents=True, exist_ok=True)
            (folder / d.name / "simulation.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return folder


def reference_db(path: Path, now: dt.datetime, with_findings: bool = True) -> dict:
    """Needs CCC_DB pointing at path. Copies the cases' simulation files next to it and points CCC_SIMULATION_DIR at
    them (the caller restores the variable)."""
    from ccc.profile import load as pload

    os.environ["CCC_SIMULATION_DIR"] = str(write_simulation(Path(path).parent / "simulation"))

    db.apply_schemas()
    rules.seed()
    with db.connect() as con:
        pload.load(profile.get(), con)
    bc = _build_module("build_cases")
    cases = [bc.read_case(d) for d in bc.case_dirs()]
    with db.connect() as con:
        bc.ensure_tables(con)
        bc.load(cases, con)
        bc.load_providers(con)
        if with_findings:
            db.insert("finding", expected_findings(), con=con)
            db.insert("reprice", expected_reprice(), con=con)
    ba = _build_module("build_actions")
    with db.connect() as con:
        con.begin()
        summary = ba.build(con, now, cases_only=True)
        con.commit()
    return summary


# --- a small population in P0's shape, for the slice and the routing ---------------------------------------------------
DETAIL_ONLY = ("lines", "forecast", "risk_adjustment")  # what P0 keeps in finding.detail
# (template, module, setting, encounter status, finding) per kind of work; paths.final carries P0's hint.
POPULATION = [
    ("coded_unsupported", "inpatient", "inpatient", "discharged",
     {"type": "coded_unsupported", "record": "facility_claim", "code_from": "E43", "code_to": None, "direction": "down",
      "dollars_delta": -6120.0, "paths": {"final": "coding_change"},
      "summary": "Severe malnutrition (E43) is on the claim; the record supports none that meets the criteria."}),
    ("poa", "quality", "inpatient", "discharged",
     {"type": "poa", "record": "psi_hac", "code_from": "N179", "code_to": "N179", "poa_from": "N", "poa_to": "Y",
      "direction": "neutral", "dollars_delta": 0.0, "paths": {"final": "coding_change"},
      "summary": "N17.9 is flagged N for present on admission; the record shows Y."}),
    ("pro_level", "profee", "clinic", "discharged",
     {"type": "level", "record": "pro_claim", "code_from": "99215", "code_to": "99214", "direction": "down",
      "dollars_delta": -38.4, "paths": {"final": "charge_correction"},
      "summary": "The documented decision making supports 99214; 99215 was billed."}),
    ("ed_facility", "emergency", "emergency", "discharged",
     {"type": "level", "record": "facility_claim", "code_from": "99285", "code_to": "99284", "direction": "down",
      "dollars_delta": -210.0, "paths": {"final": "charge_correction"},
      "summary": "The hospital's facility guideline points to level 4; the facility claim has level 5."}),
    ("hcc_gap", "hcc", "clinic", "discharged",
     {"type": "hcc_gap", "record": "hcc", "code_from": None, "code_to": "I4891", "direction": "up",
      "dollars_delta": 0.0, "paths": {"final": "coding_change"},
      "risk_adjustment": {"amount": 13632.0, "period": "yearly", "basis": "CMS-HCC V28 factor x $12,000 a year",
                          "tag": "Illustrative", "source": {"title": "CY 2027 Medicare Advantage rate announcement",
                                                            "publisher": "CMS"}},
      "summary": "I48.91 is assessed in the visit note and missing from the claim."}),
    ("maternity", "births", "clinic", "discharged",
     {"type": "invalid_for_date", "record": "pro_claim", "code_from": "59610", "code_to": "99213", "direction": "up",
      "dollars_delta": 233.64, "paths": {"final": "charge_correction", "horizon": "2027-01-01"},
      "lines": [{"code": "99213", "modifiers": ["TH"], "units": 1, "dos": d}
                for d in ("2026-10-14", "2026-11-11", "2026-12-09")],
      "forecast": {"lines": [{"code": "99213", "modifiers": ["TH"], "units": 1, "dos": "2026-12-28"}],
                   "amount": 77.88},
      "summary": "This payer splits 2026 and 2027 maternity care, so the 2026 visits are billed by date."}),
    ("denial_appeal", "denials", "inpatient", "denied",
     {"type": "coded_unsupported", "record": "facility_claim", "code_from": "G9341", "code_to": None,
      "direction": "down", "dollars_delta": -4800.0, "denial": "clinical_validation",
      "paths": {"final": "appeal", "appeal": True},
      "summary": "The payer removed G93.41 on clinical validation; the record supports the billed coding."}),
    ("denial_accept", "denials", "inpatient", "denied",
     {"type": "coded_unsupported", "record": "facility_claim", "code_from": "G9341", "code_to": None,
      "direction": "down", "dollars_delta": -4800.0, "denial": "clinical_validation",
      "paths": {"final": "accept", "appeal": False},
      "summary": "The payer removed G93.41 on clinical validation; the record doesn't support it, so it stands."}),
    ("status_prebill", "status", "inpatient", "discharged",
     {"type": "status", "record": "facility_claim", "direction": "down", "dollars_delta": -8173.19,
      "paths": {"final": "status_change"},
      "summary": "An inpatient stay of 1 day without a documented expectation of two midnights."}),
    ("status_billed", "status", "inpatient", "paid",
     {"type": "status", "record": "facility_claim", "direction": "down", "dollars_delta": -9641.0,
      "paths": {"final": "status_change"},
      "summary": "An inpatient stay of 1 day without a documented expectation of two midnights."}),
    ("query_open", "inpatient", "inpatient", "discharged",
     {"type": "query_open", "record": "facility_claim", "code_to": "E440", "direction": "up", "dollars_delta": 3200.0,
      "paths": {"final": "query"}, "condition": "malnutrition",
      "summary": "A query about malnutrition sent 08 Dec is waiting for the provider's answer."}),
    ("edit_billed", "outpatient", "outpatient_surgery", "paid",
     {"type": "edit_failure", "record": "pro_claim", "code_from": "29877", "code_to": None, "direction": "down",
      "dollars_delta": -182.0, "paths": {"final": "replacement_claim"},
      "summary": "Chondroplasty 29877 was billed with modifier 59 beside 29881; the edit bundles it."}),
    ("edit_unadjudicated", "outpatient", "outpatient_surgery", "billed",
     {"type": "edit_failure", "record": "pro_claim", "code_from": "29877", "code_to": None, "direction": "down",
      "dollars_delta": -182.0, "paths": {"final": "replacement_claim"},
      "summary": "Chondroplasty 29877 was billed with modifier 59 beside 29881; the edit bundles it."}),
    ("problem_list", "crossrecord", "clinic", "discharged",
     {"type": "record_mismatch", "record": "problem_list", "code_from": None, "code_to": "F331", "direction": "neutral",
      "dollars_delta": 0.0, "paths": {"final": "problem_list_add"},
      "summary": "F33.1 is on the claim and missing from the problem list."}),
]


def population(con, now: dt.datetime, per_template: int = 6) -> dict[str, list[str]]:
    """Encounters in P0's shape for each template, spread over hospitals, payers and the last days (some recent, some
    older): accounts, charges, claims, remits and one open finding each. Returns the csns by template."""
    hospitals = [r["hospital_id"] for r in db.rows("SELECT hospital_id FROM hospital ORDER BY 1", con=con)]
    provs = [r["prov_id"] for r in db.rows("SELECT prov_id FROM provider ORDER BY 1 LIMIT 40", con=con)]
    payers = ["aetna", "ma-humana", "nc-healthy-blue", "bcbsnc", "medicare", "uhc"]
    rows: dict[str, list[dict]] = {t: [] for t in ("patient", "encounter", "hsp_account", "account_dx", "pro_charge",
                                                   "claim", "remit", "finding")}
    out: dict[str, list[str]] = {}
    n = 0
    for name, module, setting, status, spec in POPULATION:
        for k in range(per_template):
            n += 1
            csn, pat, har = f"95{n:08d}", f"PP{n:06d}", f"76{n:08d}"
            hosp, payer, prov = hospitals[n % len(hospitals)], payers[n % len(payers)], provs[n % len(provs)]
            recent = k % 3 != 2
            found = now - dt.timedelta(hours=6 + 17 * k) if recent else now - dt.timedelta(days=20 + 9 * k)
            admit = found - dt.timedelta(days=3 if setting in ("inpatient", "obstetric_inpatient") else 1)
            discharge = found - dt.timedelta(hours=8) if status != "open" else None
            inpatient = setting == "inpatient"
            rows["patient"].append({"pat_id": pat, "mrn": f"88{n:06d}", "name": f"Test Patient{n} Simulated",
                                    "sex": "F" if n % 2 else "M", "birth_date": dt.date(1960, 1, 1), "zip": "27105",
                                    "payer_id": payer})
            rows["encounter"].append({"csn": csn, "pat_id": pat, "hospital_id": hosp, "setting": setting,
                                      "template": "generic", "admit_ts": admit, "discharge_ts": discharge,
                                      "attending_id": prov, "payer_id": payer, "hsp_account_id": har,
                                      "chart_level": False, "status": status})
            rows["hsp_account"].append({"hsp_account_id": har, "pat_id": pat, "hospital_id": hosp, "payer_id": payer,
                                        "account_class": "inpatient" if inpatient else "outpatient",
                                        "admit_date": admit.date(), "discharge_date": (discharge or admit).date(),
                                        "total_charges": 18000.0 if inpatient else 900.0})
            dx = ["A419", "N179", "E43", "G9341"] if inpatient else ["M23222", "I10"]
            rows["account_dx"] += [{"hsp_account_id": har, "line": i + 1, "code": c, "poa": "N" if c == "N179" else "Y",
                                    "source": "final"} for i, c in enumerate(dx)]
            billed = status in ("billed", "paid", "denied")
            charges = []
            if name in ("pro_level", "hcc_gap", "problem_list"):
                charges = [("99215" if name == "pro_level" else "99214", ["I10"])]
            elif name.startswith("edit"):
                charges = [("29881", ["M23222"]), ("29877", ["M23222"])]
            elif name == "ed_facility":
                charges = [("99285", ["S0990XA"])]
            ids = []
            for j, (code, cdx) in enumerate(charges):
                cid = f"PPC{n:06d}{j}"
                ids.append(cid)
                rows["pro_charge"].append({"charge_id": cid, "csn": csn, "prov_id": prov, "dos": admit.date(),
                                           "code": code, "modifiers": json.dumps(["59"] if code == "29877" else []),
                                           "units": 1, "dx": json.dumps(cdx), "billed_amount": 250.0 + 100 * j,
                                           "status": "submitted" if billed else "pending"})
            sent = (discharge or admit) + dt.timedelta(days=2)
            if inpatient or setting == "emergency":
                rows["claim"].append({"claim_id": f"PI{n:07d}", "kind": "837I", "hsp_account_id": har, "payer_id": payer,
                                      "frequency": "1", "billed": 18000.0, "submitted_ts": sent if billed else None,
                                      "status": status if billed else "pending",
                                      "payer_claim_number": f"PCN26{n:09d}" if status in ("paid", "denied") else None})
                if status in ("paid", "denied"):
                    rows["remit"].append({"claim_id": f"PI{n:07d}", "ts": sent + dt.timedelta(days=14),
                                          "paid": 9641.0 if status == "paid" else 0.0, "carc": json.dumps([]),
                                          "rarc": json.dumps([]),
                                          "denial_category": spec.get("denial") if status == "denied" else None})
            if ids and billed:
                rows["claim"].append({"claim_id": f"PP{n:07d}", "kind": "837P", "charge_ids": json.dumps(ids),
                                      "payer_id": payer, "frequency": "1", "billed": 600.0, "submitted_ts": sent,
                                      "status": status,
                                      "payer_claim_number": f"PCP26{n:09d}" if status in ("paid", "denied") else None})
                if status == "paid":
                    rows["remit"].append({"claim_id": f"PP{n:07d}", "ts": sent + dt.timedelta(days=12), "paid": 420.0,
                                          "carc": json.dumps([{"group": "CO", "code": "45", "amount": 180.0}]),
                                          "rarc": json.dumps([])})
            f = {**{k: v for k, v in spec.items() if k not in ("paths", "denial", "condition") + DETAIL_ONLY},
                 "finding_id": f"PF-{name}-{k}", "csn": csn, "hsp_account_id": har, "module": module,
                 "evidence": json.dumps([{"kind": "remit", "label": "Denial category clinical validation"}]
                                        if spec.get("denial") else
                                        [{"kind": "note", "label": "Described in the record (Simulated)"}]),
                 "rule_versions": json.dumps([]), "paths": json.dumps(spec.get("paths")), "confidence": "medium",
                 "quality": json.dumps({}), "status": "open", "created_ts": found, "source": "population",
                 "detail": json.dumps({"denial": spec.get("denial"), "condition": spec.get("condition"),
                                       "tag": "Simulated", **{k: spec[k] for k in DETAIL_ONLY if spec.get(k)}})}
            rows["finding"].append(f)
            out.setdefault(name, []).append(csn)
    for table, data in rows.items():
        if data:
            db.insert(table, data, con=con)
    return out


# --- a packet kept ready under a payer's clinical validation policy ---------------------------------------------------
def kept_ready_appeal(con, now: dt.datetime, csn: str = "9100000001", payer_id: str = "nc-cch",
                      action_id: str = "c1-a90") -> dict:
    """An appeal packet kept ready for c1's sepsis stay as if Carolina Complete Health covered it, under its Sepsis-3
    policy (CC.PP.073) in force on the date of service. The reference cases no longer carry one (the patient is on a
    Medicare Advantage plan), so the tests draft it here and store it beside them."""
    from ccc.actions import context, drafters, engine, store
    from ccc.actions import findings as F

    ctx = context.load(csn, con)
    ctx.enc = {**ctx.enc, "payer_id": payer_id}
    ctx.payer = next(iter(db.rows("SELECT * FROM payer WHERE payer_id = ?", [payer_id], con=con)), {"payer_id": payer_id})
    fs = [f for f in F.load_open(con, [csn]).get(csn, []) if f.get("record") == "facility_claim"]
    codes_after = list(dict.fromkeys([d["code"] for d in ctx.dx] + [f["code_to"] for f in fs if f.get("code_to")]))
    pol = drafters._policy_for(ctx, ctx.service_date, con, codes_after)
    d = drafters.draft_appeal(ctx, fs, now, pol, ctx.facility_claim, True, codes_after, False)
    d.update(action_id=action_id, finding_ids=[f["finding_id"] for f in d["findings"]])
    m = engine.machine(con)
    a = m.add(drafters.to_action(d, ctx, now), now)
    store.save(con, m, now)
    return a


# --- the engines' code lines, in the shape of table code_line (the export writes the real one) -------------------------
CODE_LINE_COLS = ("code_row_id", "csn", "pat_id", "record", "kind", "code", "line", "poa", "poa_supported", "claim_id",
                  "claim_ref", "on_claim", "supported", "finding_id", "finding_ids", "change_kind", "can_add",
                  "can_add_reason", "blocked_by", "source_ref", "tx_id", "modifiers", "units", "dx_pointers",
                  "anesthesia_minutes", "service_date", "place_of_service")
INTEGER_COLS = ("line", "units", "anesthesia_minutes")
HOSPITAL = ("facility_claim", "psi_hac")


def _case_minutes() -> dict[str, int]:
    """The anesthesia minutes on the cases' professional charges, which the coding DB's pro_charge doesn't hold (the
    engines' export carries them onto the code lines the same way)."""
    out = {}
    for f in sorted(paths.CASES.glob("c[0-9]-*/case.json")):
        for ch in json.loads(f.read_text(encoding="utf-8")).get("pro_charges") or []:
            if ch.get("anesthesia_minutes"):
                out[ch["charge_id"]] = int(ch["anesthesia_minutes"])
    return out
WAITS = ("missing_documentation", "query_open")


def code_lines(con, csns: list[str] | None = None) -> int:
    """A code_line table for the reference cases in the shape the engines' export writes (E1, DEMO.md round 3): every
    hospital diagnosis, procedure and line, every professional line, the codes not on a claim and a query's candidate
    codes, each with its findings and its role in them (change_kind). Tests use it; the demo reads the export's own."""
    con.execute("CREATE TABLE IF NOT EXISTS code_line (" + ", ".join(
        f"{c} {'BOOLEAN' if c in ('on_claim', 'supported', 'can_add') else 'INTEGER' if c in INTEGER_COLS else 'VARCHAR'}"
        for c in CODE_LINE_COLS) + ")")
    con.execute("ALTER TABLE code_line ADD COLUMN IF NOT EXISTS place_of_service VARCHAR")
    csns = csns or [r["csn"] for r in db.rows("SELECT CAST(csn AS VARCHAR) AS csn FROM encounter WHERE case_id IS NOT "
                                              "NULL ORDER BY 1", con=con)]
    rows = [r for csn in csns for r in _code_lines_for(con, csn)]
    con.execute("DELETE FROM code_line WHERE csn IN (SELECT unnest(?))", [csns or [""]])
    if rows:
        db.insert("code_line", [{c: r.get(c) for c in CODE_LINE_COLS} for r in rows], con=con)
    return len(rows)


def _role(f: dict, code: str) -> str:
    """The line's role in its finding (E1's rules): what accepting the finding does through this line."""
    t, frm, to = f.get("type"), f.get("code_from"), f.get("code_to")
    ch = f.get("change") if isinstance(f.get("change"), dict) else {}
    if t in WAITS or t in ("level_review", "status"):
        return "none"
    if ch:
        if code in (ch.get("remove") or []):
            return "remove"
        if code in (ch.get("add") or []):
            return "add"
        if code == ch.get("first_listed"):
            return "resequence"
    return {"documented_not_coded": "add", "coded_unsupported": "remove", "too_vague": "replace",
            "invalid_for_date": "replace", "invalid_for_setting": "replace", "record_mismatch": "replace",
            "sequencing": "resequence", "poa": "poa", "edit_failure": "remove", "level": "replace"}.get(t, "none") \
        if code in (frm, to) else "none"


def _code_lines_for(con, csn: str) -> list[dict]:
    from ccc import evidence, refdata
    from ccc.actions import context
    from ccc.actions import findings as F

    ctx, ev = context.load(csn, con), evidence.load(csn, con)
    if ctx is None:
        return []
    # A professional line's place of service, by the export's own rule (an ED physician's line is the emergency room).
    place = _build_module("export_p360").place_of_service
    fs = list(F.load_by_ids(con, [r["finding_id"] for r in db.rows(
        "SELECT finding_id FROM finding WHERE CAST(csn AS VARCHAR) = ? ORDER BY finding_id", [csn], con=con)]).values())
    fac = next((c for c in ctx.claims if c.get("kind") == "837I"), None)
    unsigned = next((n for n in ev.get("notes") or [] if n.get("pending_signature")), None)
    unsigned = f"{ctx.doctor(unsigned.get('author_id'))}'s note for this visit isn't signed yet." if unsigned else None
    seen: dict[str, int] = {}
    rows: list[dict] = []
    minutes = _case_minutes()

    def rid(record: str, code: str, tx: str | None = None) -> str:
        key = f"k-{csn}-{record}-{code.replace('.', '')}" + (f"-{tx}" if tx else "")
        seen[key] = seen.get(key, 0) + 1
        return key if seen[key] == 1 else f"{key}-{seen[key]}"

    def show(code: str, kind: str) -> str:
        return refdata.dotted(code, "icd10cm") if kind == "dx" else code

    def issues(record: str, code: str) -> dict:
        recs = HOSPITAL if record == "hospital" else ("pro_claim", "hcc")
        its = [(f, _role(f, code)) for f in fs if f.get("record") in recs and (
            code in (f.get("code_from"), f.get("code_to")) or code in ((f.get("change") or {}).get("add") or [])
            or code == (f.get("change") or {}).get("first_listed"))]
        return {"finding_id": its[0][0]["finding_id"] if its else None,
                "finding_ids": ",".join(f["finding_id"] for f, _ in its) or None,
                "change_kind": ",".join(r for _, r in its) or None,
                "supported": not any(f.get("type") == "coded_unsupported" and f.get("code_from") == code
                                     for f, _ in its)}

    def base(record: str, kind: str, code: str, **kw) -> dict:
        return {"csn": csn, "pat_id": ctx.enc.get("pat_id"), "record": record, "kind": kind,
                "code": show(code, kind), **issues(record, code), **kw}
    for d in ctx.dx:
        rows.append(base("hospital", "dx", d["code"], code_row_id=rid("hospital", d["code"]), line=d.get("line"),
                         poa=d.get("poa"), claim_id=(fac or {}).get("claim_id"), on_claim=bool(fac),
                         claim_ref=f"Diagnosis {d.get('line')}" + (" (principal)" if d.get("line") == 1 else ""),
                         source_ref=f"account_dx:{ctx.hsp_account_id}#{d.get('line')}"))
    for p in ctx.px:
        rows.append(base("hospital", "px", p["code"], code_row_id=rid("hospital", p["code"]), line=p.get("line"),
                         claim_id=(fac or {}).get("claim_id"), on_claim=bool(fac), claim_ref=f"Procedure {p.get('line')}",
                         source_ref=f"account_px:{ctx.hsp_account_id}#{p.get('line')}"))
    for ln in ev.get("account_lines") or []:
        code, tx = ln.get("hcpcs") or ln.get("revenue_code") or "", f"{8100000000 + int(ln.get('line') or 0)}"
        rows.append(base("hospital", "service", code, code_row_id=rid("hospital", code, tx), line=ln.get("line"),
                         claim_id=(fac or {}).get("claim_id"), on_claim=bool(fac), tx_id=tx, units=ln.get("units"),
                         claim_ref=f"Line {ln.get('line')}",
                         service_date=str(ln.get("service_date") or ctx.service_date)[:10],
                         source_ref=f"account_lines:{ctx.hsp_account_id}#{ln.get('line')}"))
    pro_dx: dict[str, str] = {}
    for n, (cid, ch) in enumerate(ctx.charges.items(), 1):
        claim = ctx.claim_for_charge(cid)
        tx = f"{8200000000 + int(csn[-3:]) * 10 + n}"
        row = base("professional", "service", ch["code"], code_row_id=rid("professional", ch["code"], tx),
                   claim_id=(claim or {}).get("claim_id"), on_claim=bool(claim), tx_id=tx,
                   claim_ref=f"Line {(claim or {}).get('charge_ids', []).index(cid) + 1}" if claim else None,
                   modifiers=",".join(ch.get("modifiers") or []) or None, units=ch.get("units"),
                   dx_pointers=",".join(show(d, "dx") for d in ch.get("dx") or []), source_ref=f"pro_charge:{cid}",
                   anesthesia_minutes=minutes.get(cid), service_date=str(ch.get("dos") or "")[:10] or None,
                   place_of_service=place(ch, ev))
        if not claim:
            row.update(can_add=not unsigned, can_add_reason=unsigned)
        rows.append(row)
        for i, d in enumerate(ch.get("dx") or [], 1):
            pro_dx.setdefault(d, f"pro_charge:{cid}#dx{i}")
    for d, src in pro_dx.items():
        cid = src.split(":", 1)[1].split("#")[0]
        claim = ctx.claim_for_charge(cid)
        row = base("professional", "dx", d, code_row_id=rid("professional", d), claim_id=(claim or {}).get("claim_id"),
                   on_claim=bool(claim), source_ref=src)
        if not claim:
            row.update(can_add=not unsigned, can_add_reason=unsigned)
        rows.append(row)
    have = {(r["record"], r["code"].replace(".", "")) for r in rows}
    for f in fs:
        record = "hospital" if f.get("record") in HOSPITAL else "professional"
        detail = f.get("detail") if isinstance(f.get("detail"), dict) else {}
        if f.get("type") in WAITS:
            who = next((ctx.doctor(q.get("to_prov_id") or q.get("prov_id")) for q in ctx.queries), None) or \
                ctx.doctor((ctx.enc or {}).get("attending_id"))
            for a in (detail.get("if_answered") or {}).get("add") or []:
                if (record, a["code"]) in have:
                    continue
                have.add((record, a["code"]))
                rows.append({"csn": csn, "pat_id": ctx.enc.get("pat_id"), "record": record, "kind": "dx",
                             "code": show(a["code"], "dx"), "code_row_id": rid(record, a["code"]), "on_claim": False,
                             "supported": False, "finding_id": f["finding_id"], "finding_ids": f["finding_id"],
                             "change_kind": "none", "can_add": False, "blocked_by": f["finding_id"],
                             "can_add_reason": f"Waits for {who}'s answer to the query.",
                             "source_ref": f"finding:{f['finding_id']}", "poa_supported": a.get("poa")})
            continue
        ch = f.get("change") if isinstance(f.get("change"), dict) else {}
        for code in [f.get("code_to"), *(ch.get("add") or [])]:
            if not code or (record, code) in have or not re.fullmatch(r"[A-Z]\d{2}[A-Z0-9]*", code):
                continue  # a service code (a level or an edit) changes its line; only diagnoses are new lines
            have.add((record, code))
            rows.append({"csn": csn, "pat_id": ctx.enc.get("pat_id"), "record": record, "kind": "dx",
                         "code": show(code, "dx"), "code_row_id": rid(record, code), "on_claim": False,
                         "supported": True, **issues(record, code), "can_add": not unsigned,
                         "can_add_reason": unsigned, "source_ref": f"finding:{f['finding_id']}",
                         "poa_supported": f.get("poa_to")})
    return rows


def claims_db(path: Path, now: dt.datetime) -> dict:
    """reference_db() on top of the engines' reference database (code sets, DRG tables, fee schedules), so claims
    reprice with the engines the findings use, and with the code lines. Needs CCC_DB pointing at path."""
    import shutil

    from ccc import refdata
    from ccc.reconcile import testing as engines

    from ccc.reconcile import store

    shutil.copy(engines.base_db(), path)
    refdata.clear_cache()
    summary = reference_db(path, now)
    with db.connect() as con:
        store.seed_all(con)
        # The open queries' what-ifs, as the engines keep them (detail.if_answered): their codes become candidate lines.
        for fid, add in IF_ANSWERED.items():
            r = db.rows("SELECT detail FROM finding WHERE finding_id = ?", [fid], con=con)
            if r:
                d = json.loads(r[0]["detail"]) if isinstance(r[0]["detail"], str) else (r[0]["detail"] or {})
                d["if_answered"] = {"add": add}
                con.execute("UPDATE finding SET detail = ? WHERE finding_id = ?", [json.dumps(d), fid])
        summary["code_lines"] = code_lines(con)
    return summary


IF_ANSWERED = {"c1-f04": [{"code": "A403", "poa": "Y"}, {"code": "J13", "poa": "Y"}],
               "c5-f05": [{"code": "O9081", "poa": "N"}, {"code": "D62", "poa": "N"}]}
