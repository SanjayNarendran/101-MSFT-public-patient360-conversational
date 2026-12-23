"""Fixtures for the plain pages (Worklist, Overview): the demo findings, their actions and the changes in plain words.

    .venv/bin/python apps/coding/web/src/views/worklist/build_fixtures.py --live http://127.0.0.1:8774
        copies what the app server answers (E1's findings, E2's actions, the change watch's plain changes), so fixture
        mode shows the same rows and numbers as Patient 360. The usual way, once the server has the routes.
    .venv/bin/python apps/coding/web/src/views/worklist/build_fixtures.py --export
        writes the findings and actions in the routes' shape from the engines' export for Patient 360
        (data/export/p360/p360_coding_finding and p360_coding_action), for a server that hasn't loaded the routes yet.
    .venv/bin/python apps/coding/web/src/views/worklist/build_fixtures.py
        writes a stand-in from the five reference cases (data/cases) on the demo patients.

Each run with --live or --export also writes episodes.demo.json: the demo episodes with their own dates (start_date,
end_date, as Patient 360 shows them) from data/export/p360/p360_coding_episode, which no route serves yet. The
Worklist dates its episode rows from it until /api/findings carries episode_start and episode_end.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE.parents[1] / "fixtures"
CASES = HERE.parents[3] / "data" / "cases"
EXPORT = HERE.parents[3] / "data" / "export" / "p360"

ROUTES = {
    "profile": "/api/profile",
    "headline": "/api/headline",
    "river.dollars": "/api/river?measure=dollars",
    "river.count": "/api/river?measure=count",
    "river.quality": "/api/river?measure=quality",
    "actions": "/api/actions?limit=200&events=0",
    "versions.msdrg_weights": "/api/versions?family=msdrg_weights",
    "rules": "/api/rules",
    "changes": "/api/changes",
    "changes.sources": "/api/changes/sources",
    "findings.demo": "/api/findings?scope=demo",
    "actions.demo": "/api/actions?scope=demo",
    "changes.plain": "/api/changes/plain",
}


def fetch(base: str, path: str):
    req = urllib.request.Request(base.rstrip("/") + path, headers={"accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if "json" not in (r.headers.get("content-type") or ""):
            raise ValueError(f"{path} answered {r.headers.get('content-type')}")
        return json.loads(r.read())


def episodes(only: set[str] | None = None) -> int:
    """The demo episodes and their own dates, from the export for Patient 360 (no route serves them yet)."""
    if only and "episodes" not in only:
        return 0
    src = EXPORT / "p360_coding_episode.parquet"
    if not src.exists():
        print(f"episodes.demo: not written (no {src.name})")
        return 0
    import duckdb  # noqa: PLC0415

    con = duckdb.connect()
    rel = con.execute(f"SELECT * FROM read_parquet('{src}') ORDER BY episode_id")
    cols = [d[0] for d in rel.description]
    rows = []
    for r in rel.fetchall():
        e = dict(zip(cols, r))
        rows.append({"episode_id": str(e["episode_id"]), "pat_id": e.get("pat_id"), "name": e.get("name"),
                     "kind": e.get("kind"), "parent_episode_id": str(e["parent_episode_id"]) if e.get("parent_episode_id") else None,
                     "start_date": str(e["start_date"])[:10] if e.get("start_date") else None,
                     "end_date": str(e["end_date"])[:10] if e.get("end_date") else None, "status": e.get("status"),
                     "next_visit": e.get("next_visit") or None,
                     "next_visit_date": str(e["next_visit_date"])[:10] if e.get("next_visit_date") else None,
                     "next_visit_csn": str(e["next_visit_csn"]) if e.get("next_visit_csn") else None,
                     "csns": [c for c in str(e.get("csns") or "").split(",") if c]})
    body = {"episodes": rows, "source": f"data/export/p360/{src.name}", "simulated": True}
    (FIX / "episodes.demo.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
    print(f"episodes.demo: {len(rows)} episodes from {src.name}")
    return 1


def live(base: str, only: set[str] | None = None) -> int:
    done = episodes(only)
    for name, path in ROUTES.items():
        if only and name.split(".")[0] not in only:
            continue
        body = fetch(base, path)
        (FIX / f"{name}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
        print(f"{name}: copied from {path}")
        done += 1
    return 0 if done else 1


# The stand-in ----------------------------------------------------------------------------------------------------------

PATIENTS = {
    "c1": ("Z1001644", "Stanley Bernhard", "100164", 9001, "Sepsis admission and follow-up"),
    "c4": ("Z1001644", "Stanley Bernhard", "100164", 9001, "Sepsis admission and follow-up"),
    "c2": ("Z1002941", "Karly Lakin", "100294", 9002, "Emergency visit kept for observation"),
    "c3": ("Z1003261", "Bret Collier", "100326", 9003, "Outpatient knee surgery"),
    "c5": ("Z1009001", "Alyssa N. Moretz", "100900", 9004, "Pregnancy"),
}
NEWBORN = ("Z1009002", "Baby Girl Moretz", "100901", 9005, "Birth, linked to the mother's pregnancy")
ENCOUNTERS = {
    "9100000001": ("2026-11-23", "Inpatient stay"),
    "9100000002": ("2026-12-02", "Emergency, kept for observation"),
    "9100000003": ("2026-11-12", "Outpatient surgery"),
    "9100000004": ("2026-12-14", "Clinic visit"),
    "9100000005": ("2026-12-08", "Delivery stay"),
    "9100000006": ("2026-12-09", "Newborn stay"),
}
KIND = {
    "documented_not_coded": "Documented, not coded",
    "missing_documentation": "Documentation gap",
    "invalid_for_setting": "Code not valid here",
    "level": "Visit level",
    "edit_failure": "Billing edit",
    "record_mismatch": "Records disagree",
    "sequencing": "Wrong main diagnosis",
    "poa": "Present-on-admission flag",
}
# What the stand-in says about money, quality and deadlines (the engines decide these for the live data).
EXTRA = {
    "c2-f02": {"dollars": -61.24, "note": "Level 5 to level 4 visit"},
    "c3-f01": {"dollars": -185.36, "note": "Chondroplasty bundled into the meniscectomy"},
    "c5-f02": {"dollars": -4543.47, "note": "DRG 786 to 788"},
    "c5-f04": {"quality": "Counts toward severe maternal morbidity reporting"},
    "c5-f07": {"deadline": {"date": "2026-12-18", "label": "Birth certificate due"}},
    "c4-f01": {"reasons": ["A missed risk-adjusting (HCC) diagnosis"]},
    "c4-f02": {"reasons": ["A missed risk-adjusting (HCC) diagnosis"]},
}
# The rule each stand-in finding rests on (ids from the registry, GET /api/rules) and how it was found.
RULES = {
    "c1-f01": ["GL-PROVIDER-DOCUMENTATION", "GL-ADDITIONAL-DIAGNOSES"], "c1-f02": ["GL-PROVIDER-DOCUMENTATION", "SIG-KDIGO"],
    "c1-f03": ["GL-CH1-SEVERE-SEPSIS"], "c1-f04": ["QUERY-TEMPLATE"], "c1-f05": ["GL-ADDITIONAL-DIAGNOSES", "SIG-HYPOXEMIA"],
    "c2-f01": ["GL-UNCERTAIN-OUTPATIENT"], "c2-f02": ["EM-MDM-ED"], "c3-f01": ["NCCI-CH4-E6"],
    "c4-f01": ["QUERY-TEMPLATE", "SIG-CKD-EGFR"], "c4-f02": ["QUERY-TEMPLATE", "SIG-HEART-FAILURE"], "c4-f03": ["XREC-PROBLEM-LIST"],
    "c5-f01": ["GL-CH15-IN-CHILDBIRTH"], "c5-f02": ["GL-CH15-PDX-DELIVERY"], "c5-f03": ["GL-POA"], "c5-f04": ["GL-PROVIDER-DOCUMENTATION", "SIG-PPH"],
    "c5-f05": ["QUERY-TEMPLATE", "SIG-ABLA"], "c5-f06": ["XREC-PROBLEM-LIST"], "c5-f07": ["VITAL-NC-WORKSHEET"], "c5-f08": ["GL-CH16-Z38"],
}
PATH = {"documented_not_coded": "ai_reader+rules", "missing_documentation": "indicator"}

EPIC = {
    "documented_not_coded": ("Coding work queue item", "Coding quality reviewer"),
    "missing_documentation": ("In Basket query to the physician", "CDI specialist"),
    "invalid_for_setting": ("Coding work queue item", "Coding quality reviewer"),
    "level": ("Charge correction", "Charge reviewer"),
    "edit_failure": ("Claim correction through the clearinghouse", "Charge reviewer"),
    "record_mismatch": ("Problem list update", "Physician"),
    "sequencing": ("Coding work queue item", "Coding quality reviewer"),
    "poa": ("Coding work queue item", "Coding quality reviewer"),
}


def code_names() -> dict[str, str]:
    idx = json.loads((CASES / "code_index.json").read_text())
    out: dict[str, str] = {}
    for fam in ("icd10cm", "icd10pcs", "cpt_hcpcs"):
        for k, v in (idx.get(fam) or {}).items():
            out[k] = v if isinstance(v, str) else (v.get("name") or v.get("title") or "")
    return out


def dotted(code: str | None) -> str | None:
    if not code:
        return None
    return code if "." in code or len(code) <= 3 or code[0].isdigit() else f"{code[:3]}.{code[3:]}"


def stand_in() -> int:
    names = code_names()
    try:
        rule_titles = {r["rule_id"]: r.get("title") or r["rule_id"] for r in fetch("http://127.0.0.1:8774", "/api/rules").get("rules", [])}
    except Exception:  # noqa: BLE001
        rule_titles = {}
    findings, actions = [], []
    for case in sorted(CASES.glob("c*-*")):
        expected = json.loads((case / "expected.json").read_text())
        for f in expected.get("findings", []):
            fid = f["finding_id"]
            key = fid.split("-")[0]
            pat = NEWBORN if f.get("csn") == "9100000006" else PATIENTS[key]
            date, setting = ENCOUNTERS.get(f.get("csn"), ("", ""))
            extra = EXTRA.get(fid, {})
            summary = (f.get("summary") or "").split(". ")[0].rstrip(".") + "."
            reasons = list(extra.get("reasons", []))
            if extra.get("dollars"):
                reasons.append("Changes the payment")
                if extra["dollars"] < 0:
                    reasons.append("A billed code the record doesn't support")
            if extra.get("quality"):
                reasons.append("Moves a quality measure or public report")
            if extra.get("deadline"):
                reasons.append("A filing deadline within 7 days")
            epic, owner = EPIC.get(f.get("type"), ("Coding work queue item", "Coding quality reviewer"))
            cf, ct = dotted(f.get("code_from")), dotted(f.get("code_to"))
            findings.append({
                "finding_id": fid, "pat_id": pat[0], "patient_name": pat[1], "mrn": pat[2],
                "episode_id": pat[3], "episode_label": pat[4],
                "har": f.get("hsp_account_id"), "csn": f.get("csn"), "encounter_date": date, "setting": setting,
                "kind": KIND.get(f.get("type"), f.get("type")),
                "summary": summary, "why": f.get("summary"),
                "critical": bool(reasons), "critical_reasons": reasons, "is_open": True, "status": "open",
                "coded": [{"code": cf, "name": names.get(f.get("code_from") or "", "")}] if cf else [],
                "supported": [{"code": ct, "name": names.get(f.get("code_to") or "", "")}] if ct else [],
                "payment": {"dollars": extra.get("dollars", 0.0), "note": extra.get("note", "")},
                "quality": extra.get("quality"),
                "deadline": extra.get("deadline"),
                "citations": [
                    *[{"kind": "rule", "label": rule_titles.get(r, r), "ref": "", "rule_id": r, "rule_version": "FY2027"} for r in RULES.get(fid, [])],
                    {"kind": "note", "label": "Physician progress note", "ref": f.get("csn")},
                ],
                "found_by": {
                    "path": PATH.get(f.get("type"), "rules"),
                    "model": "AI reader (stand-in fixture)" if PATH.get(f.get("type")) == "ai_reader+rules" else None,
                    "rules": [{"rule_id": r, "version": "FY2027", "title": rule_titles.get(r, r)} for r in RULES.get(fid, [])],
                    "checks": ["code valid on the date of service"] + (["quote matches the signed note word for word"] if PATH.get(f.get("type")) == "ai_reader+rules" else []),
                },
                "owner_role": owner, "epic_action": epic,
            })
            actions.append({
                "action_id": f"{fid}-a1", "kind": "coding_change", "state": "drafted", "title": summary[:90],
                "epic_action": epic, "epic_step": "A work queue item on the hospital account, with the proposed codes.",
                "who_acts": owner, "status_label": "Waiting for approval", "verbs": ["approve", "withdraw"],
                "due": extra.get("deadline"), "finding_id": fid, "finding_ids": [fid], "pat_id": pat[0], "csn": f.get("csn"),
                "approver_role": owner, "dollars": extra.get("dollars"),
            })
    (FIX / "findings.demo.json").write_text(json.dumps({"findings": findings, "as_of": "2026-12-15", "simulated": True}, indent=1) + "\n")
    (FIX / "actions.demo.json").write_text(json.dumps({"items": actions, "count": len(actions), "total": len(actions)}, indent=1) + "\n")
    print(f"stand-in: {len(findings)} findings, {len(actions)} actions")
    return 0


def _json(v):
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _list(v) -> list:
    v = _json(v)
    if isinstance(v, list):
        return v
    return [x for x in str(v).split(",") if x] if v not in (None, "") else []


# What a person can do in each state (E2's verbs).
VERBS = {"drafted": ["approve", "withdraw"], "approved": ["submit", "withdraw"], "rejected": ["retry"],
         "acknowledged": ["reverse"], "done": ["reverse"]}


def from_export(only: set[str] | None = None) -> int:
    import duckdb  # noqa: PLC0415

    con = duckdb.connect()

    def table(name: str) -> list[dict]:
        rel = con.execute(f"SELECT * FROM read_parquet('{EXPORT / (name + '.parquet')}')")
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, r)) for r in rel.fetchall()]

    findings = []
    for r in table("p360_coding_finding"):
        r = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}
        for k in ("citations", "found_by", "critical_reasons_text", "review_json"):
            r[k] = _json(r[k])
        r["critical_reasons"] = _list(r.get("critical_reasons"))
        r["action_ids"] = _list(r.get("action_ids"))
        if isinstance(r.get("deadline"), str):
            r["deadline"] = r["deadline"][:10]
        findings.append(r)
    actions = []
    for r in table("p360_coding_action"):
        r = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}
        state = r.pop("status", None) or "drafted"
        r.update(state=state, csn=r.get("pat_enc_csn_id"), har=r.get("hsp_account_id"), verbs=VERBS.get(state, []),
                 finding_ids=_list(r.get("finding_ids")), depends_on=_list(r.get("depends_on")),
                 due={"date": r.pop("due_date")[:10], "label": r.pop("due_label") or "Due", "days_left": r.pop("due_days_left", None)}
                 if r.get("due_date") else None)
        r.pop("due_days_left", None)
        r.pop("due_date", None)
        r.pop("due_label", None)
        q = _json(r.pop("query_json", None))
        if isinstance(q, dict):
            r["payload"] = {"query": {k: v for k, v in q.items() if k != "text"}, "simulated": True}
            r["query_text"] = q.get("text")
        r["simulated"] = bool(r.get("simulated", True))
        actions.append(r)
    opened = [f for f in findings if f.get("is_open")]
    # What was checked: every demo encounter in the export, as the route counts them.
    encounters = table("p360_coding_encounter")
    body = {"findings": findings, "as_of": max((f.get("appears_ts") or "") for f in findings)[:10],
            "checked": {"encounters": len({e["pat_enc_csn_id"] for e in encounters}) or len({f["pat_enc_csn_id"] for f in findings}),
                        "patients": len({e["pat_id"] for e in encounters}) or len({f["pat_id"] for f in findings})},
            "counts": {"open": len(opened), "critical": sum(1 for f in opened if f.get("critical"))}, "simulated": True}
    if not only or "findings" in only:
        (FIX / "findings.demo.json").write_text(json.dumps(body, indent=1, ensure_ascii=False, default=str) + "\n")
    if not only or "actions" in only:
        (FIX / "actions.demo.json").write_text(json.dumps({"items": actions, "count": len(actions), "total": len(actions)},
                                                          indent=1, ensure_ascii=False, default=str) + "\n")
    print(f"export: {len(findings)} findings ({body['counts']['open']} open, {body['counts']['critical']} critical), {len(actions)} actions")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", metavar="BASE", help="copy the app server's answers, e.g. http://127.0.0.1:8774")
    ap.add_argument("--export", action="store_true", help="write the findings and actions from data/export/p360")
    ap.add_argument("--only", action="append", choices=["findings", "actions", "changes", "episodes"], help="write only these; repeatable")
    a = ap.parse_args(argv)
    FIX.mkdir(parents=True, exist_ok=True)
    only = set(a.only or [])
    if a.live:
        return live(a.live, only)
    if a.export:
        episodes(only)
        return from_export(only)
    return stand_in()


if __name__ == "__main__":
    sys.exit(main())
