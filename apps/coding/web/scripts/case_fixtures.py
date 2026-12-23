"""Capture the encounter replay's fixtures from the app server: what GET /api/encounter/{csn} and its replay serve (SPEC
5.2, E1's engines) for the stays of the five reference cases. The view falls back to these files when no server answers.

    .venv/bin/python apps/coding/web/scripts/case_fixtures.py --base http://127.0.0.1:8774    capture and write
    .venv/bin/python apps/coding/web/scripts/case_fixtures.py --check                         check the files on disk
    .venv/bin/python apps/coding/web/scripts/case_fixtures.py --check --base http://...       and compare with a server

Capture from a server on a fresh copy of data/coding.duckdb (CCC_DB=<copy> CCC_JOBS=0), so every action is still a
draft and no population build is writing while it reads.

Writes, for 9100000001 to 9100000006 (9100000006 is c5's newborn):
  encounter.<csn>.json          what GET /api/encounter/{csn} serves
  encounter.<csn>.replay.json   for 9100000002 and 9100000005: the same plus `scenarios`, one per state of the version
                                control (`when`: mode and version) with the top-level fields its replay answer changes
                                (`patch`). Fixture mode applies them in place of GET /api/encounter/{csn}/replay: FY2027
                                MS-DRG weights from the correction notice against the final rule (c2's inpatient
                                contrast), the obstetric group's claim under CPT 2026 against CPT 2027 (c5)

A fixture never holds truth or an answer key: any `truth` block (a measure worked out on the corrected facts) and a
query's expected answer are left out. The check needs no server: each file against data/cases (the notes and transcripts
word for word, the billed diagnoses and procedures, the DRGs and prices in expected.json), spans that quote their text,
links that resolve, and nothing left that a fixture must not hold.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
APP = WEB.parent
CASES = APP / "data" / "cases"
OUT = WEB / "src" / "fixtures"

CSNS = {"9100000001": "c1-medicine", "9100000002": "c2-emergency", "9100000003": "c3-surgery", "9100000004": "c4-clinic",
        "9100000005": "c5-births", "9100000006": "c5-births"}

# The version control's states for the replay fixtures: the rules as decided first, then each reprice
REPLAYS = {
    "9100000002": [
        ("CMS-1849-CN", "Reproduce: the FY2027 weights in force, correction notice CMS-1849-CN", {"mode": "reproduce"}),
        ("CMS-1849-FR", "Reprice: FY2027 weights from the final rule CMS-1849-FR", {"mode": "reprice", "version": "CMS-1849-FR"}),
        ("CMS-1849-CN-reprice", "Reprice: FY2027 weights from the correction notice CMS-1849-CN",
         {"mode": "reprice", "version": "CMS-1849-CN"}),
    ],
    "9100000005": [
        ("cpt-2026", "Reproduce: CPT 2026, in force on the date of service", {"mode": "reproduce"}),
        ("cpt-2027", "Reprice: CPT 2027", {"mode": "reprice", "version": "cpt-2027"}),
    ],
}

# Fields of an answer that say when and how it was made rather than what it says
VOLATILE = ("served", "now_ts", "paths")


def is_secret(key: str) -> bool:
    """Truth and answer keys: a measure on the corrected facts, a query's expected answer."""
    k = key.lower()
    return "truth" in k or k.startswith("expected_answer")


def scrub(x):
    if isinstance(x, dict):
        return {k: scrub(v) for k, v in x.items() if not is_secret(k)}
    if isinstance(x, list):
        return [scrub(v) for v in x]
    return x


def fetch(base: str, path: str, query: dict | None = None):
    url = f"{base.rstrip('/')}/api/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    with urllib.request.urlopen(url, timeout=180) as r:
        return json.loads(r.read())


def capture(base: str) -> dict[str, dict]:
    files: dict[str, dict] = {}
    for csn in CSNS:
        e = scrub(fetch(base, f"encounter/{csn}"))
        files[f"encounter.{csn}.json"] = e
        if csn not in REPLAYS:
            continue
        scenarios = []
        for key, label, when in REPLAYS[csn]:
            r = scrub(fetch(base, f"encounter/{csn}/replay", when))
            patch = {k: v for k, v in r.items() if k not in VOLATILE and v != e.get(k)}
            scenarios.append({"key": key, "label": label, "when": when, "note": replay_note(r), "patch": patch})
        files[f"encounter.{csn}.replay.json"] = {**e, "scenarios": scenarios}
    return files


def replay_note(r: dict) -> str:
    """The replay's own words on what it assumes (a shifted stay), else none."""
    pc = r.get("pro_claim") or {}
    return pc.get("assumption") or ""


# Checks ----------------------------------------------------------------------------------------------------------------

def check_spans(e: dict) -> list[str]:
    errs = []
    spans = set()
    for n in e["lanes"]["notes"]:
        for s in n["spans"]:
            spans.add(s["span_id"])
            if n["text"][s["start"]:s["end"]] != s["text"]:
                errs.append(f"{e['csn']} {s['span_id']}: span text differs from the note")
    for t in e["lanes"]["transcripts"]:
        for tu in t["turns"]:
            for s in tu.get("spans", []):
                spans.add(s["span_id"])
                if tu["text"][s["start"]:s["end"]] != s["text"]:
                    errs.append(f"{e['csn']} {s['span_id']}: span text differs from the turn")
    fids = {f["finding_id"] for f in e["findings"]}
    aids = {a["action_id"] for a in e["actions"]}
    sigs = {s["signal_id"] for s in e["lanes"]["signals"]}
    for c in e["codes"]["path_b"]:
        errs += [f"{e['csn']} {c['indicator']}: no signal {s}" for s in c["signal_ids"] if s not in sigs]
    for c in e["codes"]["suggested"]:
        if c.get("finding_id") and c["finding_id"] not in fids:
            errs.append(f"{e['csn']} {c['code']}: finding {c['finding_id']} missing")
    for f in e["findings"]:
        errs += [f"{e['csn']} {f['finding_id']}: action {a} missing" for a in f.get("action_ids") or [] if a not in aids]
    return errs


def loose_spans(e: dict) -> list[str]:
    """Code spans the notes don't list (the view shows the code without that quote): reported, not fatal."""
    spans = {s["span_id"] for n in e["lanes"]["notes"] for s in n["spans"]}
    spans |= {s["span_id"] for t in e["lanes"]["transcripts"] for tu in t["turns"] for s in tu.get("spans", [])}
    return sorted({f"{e['csn']} {c['code']}: span {sid} is not in the lanes" for c in e["codes"]["path_a"] + e["codes"]["final"]
                   for sid in c.get("span_ids", []) if sid not in spans})


def secrets(x, path: str = "") -> list[str]:
    if isinstance(x, dict):
        return [p for k, v in x.items() for p in ([f"{path}.{k}"] if is_secret(k) else []) + secrets(v, f"{path}.{k}")]
    if isinstance(x, list):
        return [p for v in x for p in secrets(v, f"{path}[]")]
    return []


def case_facts(e: dict) -> list[str]:
    """The fixture against its case's files: notes and transcripts word for word, the billed codes, the DRGs."""
    csn, cdir = e["csn"], CASES / CSNS[e["csn"]]
    case = json.loads((cdir / "case.json").read_text())
    exp = json.loads((cdir / "expected.json").read_text())
    enc = next(x for x in case["encounters"] if x["csn"] == csn)
    errs = []
    notes = {n["note_id"]: n for n in e["lanes"]["notes"]}
    for n in case["notes"]:
        if n["csn"] != csn:
            continue
        got = notes.get(n["note_id"])
        if not got:
            errs.append(f"{csn}: note {n['note_id']} is missing")
        elif got["text"] != (cdir / n["path"]).read_text():
            errs.append(f"{csn}: note {n['note_id']} differs from {n['path']}")
    trs = {t["transcript_id"]: t for t in e["lanes"]["transcripts"]}
    for t in case["transcripts"]:
        if t["csn"] != csn:
            continue
        src = json.loads((cdir / t["path"]).read_text())
        got = trs.get(t["transcript_id"])
        if not got:
            errs.append(f"{csn}: transcript {t['transcript_id']} is missing")
        elif [u.get("text") for u in src.get("turns") or []] != [u.get("text") for u in got["turns"]]:
            errs.append(f"{csn}: transcript {t['transcript_id']} differs from {t['path']}")
    hsp = enc.get("hsp_account_id")
    for fam, table in (("icd10cm", "account_dx"), ("icd10pcs", "account_px")):
        billed = sorted(d["code"] for d in case.get(table) or [] if hsp and d["hsp_account_id"] == hsp)
        got = sorted(c["code"] for c in e["codes"]["final"] if c.get("record") == "facility_claim" and c.get("family") == fam)
        if billed != got:
            errs.append(f"{csn}: billed {fam} {billed}, the fixture has {got}")
    want = (exp.get("drg") or {}).get(csn)
    for k in ("as_billed", "recomputed") if want else ():
        w, g = want[k], e["drg"].get(k) or {}
        if (w["drg"], w["price"]) != (g.get("drg"), g.get("price")):
            errs.append(f"{csn}: DRG {k} {w['drg']} ${w['price']} in expected.json, {g.get('drg')} ${g.get('price')} here")
    return errs


def check(files: dict[str, str], base: str | None) -> int:
    bad = 0
    live = capture(base) if base else {}
    for name in [f"encounter.{c}.json" for c in CSNS] + [f"encounter.{c}.replay.json" for c in REPLAYS]:
        p = OUT / name
        if name not in files:
            print(f"missing: {p.relative_to(APP)}")
            bad += 1
            continue
        e = json.loads(files[name])
        errs = check_spans(e) + case_facts(e) + [f"{name}: holds {s}" for s in secrets(e)]
        if name in live:
            errs += [f"{name}: {k} differs from the server" for k in sorted(set(e) | set(live[name]))
                     if k not in VOLATILE and k != "actions" and e.get(k) != live[name].get(k)]
        for x in errs:
            print(x)
        bad += bool(errs)
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", help="the app server to capture from, e.g. http://127.0.0.1:8774")
    ap.add_argument("--check", action="store_true", help="check the files on disk (and compare them with --base) instead")
    args = ap.parse_args(argv)
    if args.check:
        files = {p.name: p.read_text() for p in OUT.glob("encounter.91000000*.json")}
        return check(files, args.base)
    if not args.base:
        ap.error("--base is required to capture (or use --check)")
    files = capture(args.base)
    for w in sorted({x for e in files.values() for x in loose_spans(e)}):
        print(f"note: {w}", file=sys.stderr)
    errs = [x for name, e in files.items() for x in check_spans(e) + case_facts(e)]
    if errs:
        print("\n".join(errs), file=sys.stderr)
        return 1
    for name, data in files.items():
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        (OUT / name).write_text(text)
        print(f"wrote {(OUT / name).relative_to(APP)} ({len(text) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
