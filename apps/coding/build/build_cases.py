"""Load the five reference encounters into the DuckDB tables of SPEC 3.3-3.4 (owner F3).

    .venv/bin/python apps/coding/build/build_cases.py            load every case in data/cases/c*/ (idempotent)
    .venv/bin/python apps/coding/build/build_cases.py --check    read and check the files only, no database
    .venv/bin/python apps/coding/build/build_cases.py --json     print the load summary as JSON

What goes where:
- case.json sections go to the table of the same meaning (patients -> patient, encounters -> encounter, notes -> note,
  ...). Keys a table doesn't have are left out (the files carry extras such as ADT events and labor details).
- Note text is copied from notes/*.txt into note.text. Transcripts stay JSON files, referenced by path
  (data/cases/<case>/transcripts/<id>.json) in transcript.path.
- truth.json goes to the truth table, one row per encounter, read only by ccc.evaluate and tests.
- The cases' synthetic providers (data/cases/providers.json) are upserted into F1c's provider table by prov_id.

Running it again replaces the cases' rows. Every ccc/**/schema.sql is applied first; a table of SPEC 3.3-3.4 that no
schema file creates yet is created here from FALLBACK_DDL (the SPEC columns) and reported in the summary, so the step
works before the owner's schema lands and defers to it afterwards. The challenge set (data/challenge) isn't loaded into
tables: load_challenge() returns its cases after checking the FROZEN.md manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, paths  # noqa: E402

# case.json section -> table
SECTIONS = {
    "patients": "patient", "encounters": "encounter", "hsp_accounts": "hsp_account", "account_dx": "account_dx",
    "account_px": "account_px", "account_drg": "account_drg", "pro_charges": "pro_charge", "claims": "claim",
    "remits": "remit", "cdi_queries": "cdi_query", "flowsheet": "flowsheet", "lab": "lab", "mar": "mar",
    "orders": "orders", "notes": "note", "transcripts": "transcript", "problem_list": "problem_list",
    "ob_episode": "ob_episode", "ob_delivery": "ob_delivery", "birth_certificate": "birth_certificate",
}

# How each table's rows for a case are found before they are replaced: (column, where the values come from).
KEYS = {
    "patient": "pat_id", "encounter": "csn", "hsp_account": "hsp_account_id", "account_dx": "hsp_account_id",
    "account_px": "hsp_account_id", "account_drg": "hsp_account_id", "pro_charge": "charge_id", "claim": "claim_id",
    "remit": "claim_id", "cdi_query": "query_id", "flowsheet": "csn", "lab": "csn", "mar": "csn", "orders": "csn",
    "note": "note_id", "transcript": "transcript_id", "problem_list": "pat_id", "ob_episode": "episode_id",
    "ob_delivery": "csn", "birth_certificate": "baby_csn", "truth": "csn",
}

# SPEC 3.3-3.4 columns, for tables no schema.sql creates yet.
FALLBACK_DDL = {
    "patient": "pat_id VARCHAR, mrn VARCHAR, name VARCHAR, sex VARCHAR, birth_date DATE, zip VARCHAR, payer_id VARCHAR",
    "encounter": "csn VARCHAR, pat_id VARCHAR, hospital_id VARCHAR, setting VARCHAR, template VARCHAR, "
                 "service_line VARCHAR, admit_ts TIMESTAMP, discharge_ts TIMESTAMP, attending_id VARCHAR, "
                 "payer_id VARCHAR, hsp_account_id VARCHAR, mother_csn VARCHAR, episode_id VARCHAR, "
                 "chart_level BOOLEAN, case_id VARCHAR, status VARCHAR",
    "hsp_account": "hsp_account_id VARCHAR, pat_id VARCHAR, hospital_id VARCHAR, payer_id VARCHAR, "
                   "account_class VARCHAR, admit_date DATE, discharge_date DATE, total_charges DOUBLE",
    "account_dx": "hsp_account_id VARCHAR, line INTEGER, code VARCHAR, poa VARCHAR, version_id VARCHAR, "
                  "source VARCHAR",
    "account_px": "hsp_account_id VARCHAR, line INTEGER, code VARCHAR, px_date DATE, version_id VARCHAR",
    "account_drg": "hsp_account_id VARCHAR, kind VARCHAR, grouper_version VARCHAR, drg VARCHAR, mdc VARCHAR, "
                   "weight DOUBLE, price DOUBLE, payer_id VARCHAR, computed_ts TIMESTAMP",
    "pro_charge": "charge_id VARCHAR, csn VARCHAR, prov_id VARCHAR, dos DATE, code VARCHAR, modifiers JSON, "
                  "units INTEGER, dx JSON, billed_amount DOUBLE, status VARCHAR",
    "claim": "claim_id VARCHAR, kind VARCHAR, hsp_account_id VARCHAR, charge_ids JSON, payer_id VARCHAR, "
             "frequency VARCHAR, original_claim_id VARCHAR, billed DOUBLE, submitted_ts TIMESTAMP, status VARCHAR",
    "remit": "claim_id VARCHAR, ts TIMESTAMP, paid DOUBLE, carc JSON, rarc JSON, denial_category VARCHAR, "
             "payer_drg VARCHAR",
    "cdi_query": "query_id VARCHAR, hsp_account_id VARCHAR, csn VARCHAR, prov_id VARCHAR, condition VARCHAR, "
                 "question VARCHAR, options JSON, indicators JSON, status VARCHAR, sent_ts TIMESTAMP, "
                 "answered_ts TIMESTAMP, answer VARCHAR",
    "flowsheet": "csn VARCHAR, ts TIMESTAMP, measure VARCHAR, value DOUBLE, text VARCHAR, unit VARCHAR",
    "lab": "csn VARCHAR, ts TIMESTAMP, test VARCHAR, value DOUBLE, text VARCHAR, unit VARCHAR, flag VARCHAR",
    "mar": "csn VARCHAR, ts TIMESTAMP, drug VARCHAR, dose VARCHAR, unit VARCHAR, route VARCHAR, order_reason VARCHAR",
    "orders": "csn VARCHAR, ts TIMESTAMP, kind VARCHAR, detail VARCHAR",
    "note": "note_id VARCHAR, csn VARCHAR, author_id VARCHAR, kind VARCHAR, service_from TIMESTAMP, "
            "signed_ts TIMESTAMP, status VARCHAR, text VARCHAR",
    "transcript": "transcript_id VARCHAR, csn VARCHAR, ts_start TIMESTAMP, ts_end TIMESTAMP, path VARCHAR, "
                  "source VARCHAR, attribution VARCHAR",
    "problem_list": "pat_id VARCHAR, code VARCHAR, noted_ts TIMESTAMP, resolved_ts TIMESTAMP, status VARCHAR",
    "ob_episode": "episode_id VARCHAR, pat_id VARCHAR, start_date DATE, edd DATE, gravida INTEGER, para INTEGER, "
                  "prior_cesareans INTEGER, status VARCHAR, first_visit_date DATE, visits_2026 INTEGER, "
                  "visits_2027 INTEGER",
    "ob_delivery": "csn VARCHAR, episode_id VARCHAR, baby_csn VARCHAR, delivery_ts TIMESTAMP, "
                   "labor_start_ts TIMESTAMP, method VARCHAR, presentation VARCHAR, ga_weeks INTEGER, ga_days INTEGER, "
                   "plurality INTEGER, induction BOOLEAN, augmentation BOOLEAN, episiotomy BOOLEAN, "
                   "laceration_degree INTEGER, qbl_ml DOUBLE, apgar1 INTEGER, apgar5 INTEGER, birth_weight_g INTEGER, "
                   "nicu BOOLEAN, outcome VARCHAR",
    "birth_certificate": "baby_csn VARCHAR, fields JSON, filed_ts TIMESTAMP, due_date DATE, status VARCHAR",
    "truth": "csn VARCHAR, answer JSON",
}


def case_dirs(root: Path = paths.CASES) -> list[Path]:
    return sorted(p for p in root.glob("c[0-9]-*") if (p / "case.json").exists())


def read_case(d: Path) -> dict:
    """A case's rows by table, with note text read in and transcript paths made relative to apps/coding."""
    case = json.loads((d / "case.json").read_text(encoding="utf-8"))
    rows: dict[str, list[dict]] = {}
    for section, table in SECTIONS.items():
        out = []
        for r in case.get(section) or []:
            r = dict(r)
            if table == "note":
                r["text"] = (d / r["path"]).read_text(encoding="utf-8")
            if table == "transcript":
                r["path"] = (d / r["path"]).relative_to(paths.ROOT).as_posix()
            out.append(r)
        rows[table] = out
    truth = json.loads((d / "truth.json").read_text(encoding="utf-8"))
    rows["truth"] = [{"csn": e["csn"], "answer": {**e, "case_id": truth["case_id"]}} for e in truth["encounters"]]
    return {"case_id": case["case_id"], "rows": rows}


def check(cases: list[dict]) -> list[str]:
    """Problems that would make a load wrong: missing files, duplicate keys across cases, unknown tables."""
    problems, seen = [], {}
    for c in cases:
        for table, rows in c["rows"].items():
            key = KEYS[table]
            for r in rows:
                if r.get(key) in (None, ""):
                    problems.append(f"{c['case_id']}: {table} row without {key}")
        for r in c["rows"]["encounter"]:
            if r["csn"] in seen:
                problems.append(f"{c['case_id']}: encounter {r['csn']} also in {seen[r['csn']]}")
            seen[r["csn"]] = c["case_id"]
        for r in c["rows"]["transcript"]:
            if not (paths.ROOT / r["path"]).exists():
                problems.append(f"{c['case_id']}: transcript file {r['path']} missing")
    return problems


def ensure_tables(con) -> list[str]:
    """Create the SPEC 3.3-3.4 tables no schema file has created; returns the ones created here."""
    have = set(db.tables(con))
    made = []
    for table, cols in FALLBACK_DDL.items():
        if table not in have:
            con.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({cols})')
            made.append(table)
    return made


def columns(con, table: str) -> list[str]:
    return [r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()]


def _cell(v):
    return json.dumps(v) if isinstance(v, (dict, list)) else v


def _unique(rows: list[dict]) -> list[dict]:
    """Rows in order, without exact repeats: cases that share a patient (c1 and c4) carry the same patient and
    problem-list rows."""
    seen, out = set(), []
    for r in rows:
        k = json.dumps(r, sort_keys=True, default=str)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def drop_stale(cases: list[dict], con) -> dict[str, int]:
    """Delete rows the cases no longer have: encounters a case dropped or renumbered (with their csn rows), and the
    patients, problem lists, accounts and episodes only those encounters pointed to."""
    have = set(db.tables(con))
    if "encounter" not in have:
        return {}
    rows = lambda t: [r for c in cases for r in c["rows"].get(t, [])]  # noqa: E731
    new = {"csn": {r["csn"] for r in rows("encounter")}, "pat_id": {r["pat_id"] for r in rows("patient")},
           "hsp_account_id": {r["hsp_account_id"] for r in rows("hsp_account")},
           "episode_id": ({r["episode_id"] for r in rows("ob_episode")}
                          | {r.get("episode_id") for r in rows("encounter")})}
    ids = [c["case_id"] for c in cases]
    old = con.execute("SELECT csn, pat_id, hsp_account_id, episode_id FROM encounter WHERE case_id IN "
                      "(SELECT unnest(?))", [ids]).fetchall()
    stale = {"csn": {r[0] for r in old} - new["csn"], "pat_id": {r[1] for r in old} - new["pat_id"],
             "hsp_account_id": {r[2] for r in old if r[2]} - new["hsp_account_id"],
             "episode_id": {r[3] for r in old if r[3]} - new["episode_id"]}
    out: dict[str, int] = {}
    for table in sorted(have & set(FALLBACK_DDL)):
        cols = set(columns(con, table))
        for col in ("csn", "pat_id", "hsp_account_id", "episode_id"):
            if col in cols and stale[col]:
                n = con.execute(f'SELECT count(*) FROM "{table}" WHERE CAST("{col}" AS VARCHAR) IN (SELECT unnest(?))',
                                [sorted(map(str, stale[col]))]).fetchone()[0]
                if n:
                    con.execute(f'DELETE FROM "{table}" WHERE CAST("{col}" AS VARCHAR) IN (SELECT unnest(?))',
                                [sorted(map(str, stale[col]))])
                    out[table] = out.get(table, 0) + n
    return out


def load(cases: list[dict], con) -> dict:
    """Replace the cases' rows in every table. Returns counts per table and the columns left out."""
    counts: dict[str, int] = {}
    dropped: dict[str, list[str]] = {}
    stale = drop_stale(cases, con)
    for table in list(FALLBACK_DDL):
        cols = columns(con, table)
        key = KEYS[table]
        rows = _unique([r for c in cases for r in c["rows"].get(table, [])])
        keys = sorted({str(r[key]) for r in rows if r.get(key) is not None})
        if keys:
            con.execute(f'DELETE FROM "{table}" WHERE CAST("{key}" AS VARCHAR) IN (SELECT unnest(?))', [keys])
        extra = sorted({k for r in rows for k in r} - set(cols))
        if extra:
            dropped[table] = extra
        clean = [{k: _cell(v) for k, v in r.items() if k in cols} for r in rows]
        counts[table] = db.insert(table, clean, con=con) if clean else 0
    return {"rows": counts, "columns_left_out": dropped, "stale_rows_deleted": stale}


def load_providers(con) -> int:
    """Upsert the cases' synthetic providers into F1c's provider table when it exists."""
    if "provider" not in db.tables(con):
        return 0
    data = json.loads((paths.CASES / "providers.json").read_text(encoding="utf-8"))
    cols = columns(con, "provider")
    rows = [{k: v for k, v in p.items() if k in cols} for p in data["providers"]]
    return db.upsert("provider", rows, "prov_id", con=con)


def load_challenge(root: Path = paths.CHALLENGE, verify: bool = True) -> list[dict]:
    """The frozen challenge cases, after checking every file against FROZEN.md (raises ValueError if any differ)."""
    if verify:
        bad = verify_frozen(root)
        if bad:
            raise ValueError("challenge set differs from FROZEN.md: " + ", ".join(bad[:10]))
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "cases").glob("ch-*.json"))]


def frozen_manifest(root: Path = paths.CHALLENGE) -> dict[str, str]:
    text = (root / "FROZEN.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| (\S+) \| ([0-9a-f]{64}) \|$", text, re.M))


def verify_frozen(root: Path = paths.CHALLENGE) -> list[str]:
    """Files whose SHA-256 differs from FROZEN.md, plus files missing from it or from the folder."""
    manifest = frozen_manifest(root)
    out = []
    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name != "FROZEN.md"}
    for rel in sorted(files | set(manifest)):
        p = root / rel
        if rel not in manifest:
            out.append(f"{rel} (not in manifest)")
        elif not p.exists():
            out.append(f"{rel} (missing)")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != manifest[rel]:
            out.append(f"{rel} (changed)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="read and check the case files only")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--offline", action="store_true", help="accepted for build/all.py; this step needs no network")
    a = ap.parse_args()
    cases = [read_case(d) for d in case_dirs()]
    problems = check(cases)
    frozen = verify_frozen()
    summary: dict = {"cases": [c["case_id"] for c in cases], "problems": problems,
                     "challenge_frozen_ok": not frozen, "challenge_differs": frozen[:20]}
    if problems:
        print(json.dumps(summary, indent=1))
        sys.exit(1)
    if not a.check:
        with db.connect() as con:
            db.apply_schemas(con)
            summary["tables_created_here"] = ensure_tables(con)
            con.begin()
            try:
                summary.update(load(cases, con))
                summary["providers"] = load_providers(con)
                con.commit()
            except BaseException:
                con.rollback()
                raise
    if a.json:
        print(json.dumps(summary, indent=1, default=str))
        return
    print(f"cases: {', '.join(summary['cases'])}")
    if a.check:
        print("files OK" + ("" if not frozen else f"; challenge set differs from FROZEN.md: {frozen[:5]}"))
        return
    if summary["tables_created_here"]:
        print("created from FALLBACK_DDL (no schema.sql defines them yet): " + ", ".join(summary["tables_created_here"]))
    print("rows: " + ", ".join(f"{t} {n}" for t, n in summary["rows"].items() if n))
    if summary.get("stale_rows_deleted"):
        print("stale rows deleted: " + ", ".join(f"{t} {n}" for t, n in summary["stale_rows_deleted"].items()))
    print(f"providers upserted: {summary['providers']}")
    if not summary["challenge_frozen_ok"]:
        print(f"warning: challenge set differs from FROZEN.md: {frozen[:5]}")


if __name__ == "__main__":
    main()
