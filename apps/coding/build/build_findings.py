"""Run the engines over the chart-level encounters and write what they find (owner E1).

    .venv/bin/python apps/coding/build/build_findings.py                 every chart-level encounter
    .venv/bin/python apps/coding/build/build_findings.py --csn 9100000005 one encounter (repeat --csn for more)
    .venv/bin/python apps/coding/build/build_findings.py --path-a off     deterministic rules only (no reader cache)
    .venv/bin/python apps/coding/build/build_findings.py --json          print the summary as JSON

For each encounter: evidence -> signals -> codes (path A spans from E3's reader cache when it exists, path B text rules
always) -> edits -> quality -> reconcile, then one repricing per claim. It writes, through ccc.db.connect():
- finding (source 'engines'; a status set by actions is kept, stale open rows of the same run are removed),
- reprice (as billed, with every finding, and the payer-review scenario), account_drg kind 'recomputed',
- evidence_snapshot (+ data/generated/snapshots/<csn>/<sha256>.json), and engine_result (the SPEC 5.2 payload that
  GET /api/encounter/{csn} serves).
It first registers every rule the engines cite (signals, coding guidelines, edits, quality) with its version rows, and
plugs the engines' impact calculators into the rules registry and the change watch.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, refdata  # noqa: E402
from ccc import reconcile  # noqa: E402
from ccc.reconcile import impact, store  # noqa: E402
from ccc.reconcile.payload import payload  # noqa: E402


def chart_level(con) -> list[str]:
    return [r["csn"] for r in db.rows("SELECT csn FROM encounter WHERE coalesce(chart_level, false) "
                                      "AND EXISTS (SELECT 1 FROM note n WHERE n.csn = encounter.csn) ORDER BY csn",
                                      con=con)]


def build(con, csns: list[str] | None = None, path_a: str = "auto", log=print) -> dict:
    out = {"seeded": store.seed_all(con), "encounters": [], "errors": [], "findings": 0, "dollars": 0.0}
    todo = csns or chart_level(con)
    now = db.now()
    with refdata.using(con):
        for csn in todo:
            t = time.time()
            try:
                res = reconcile.run(csn, con, path_a=path_a, now=now)
                body = payload(res)
                n = store.store(res, con, body)
            except Exception as e:  # noqa: BLE001 - one bad encounter is reported, the rest still build
                out["errors"].append({"csn": csn, "error": f"{type(e).__name__}: {e}"})
                log(f"  {csn}: FAILED {type(e).__name__}: {e}")
                continue
            dollars = round(sum(f.get("dollars_delta") or 0 for f in res["findings"]), 2)
            out["encounters"].append({**n, "dollars": dollars, "seconds": round(time.time() - t, 2),
                                      "path_a": res["path_a"].get("available", False)})
            out["findings"] += n["findings"]
            out["dollars"] = round(out["dollars"] + dollars, 2)
            log(f"  {csn}: {n['findings']} findings, {dollars:+,.2f}, snapshot {n['snapshot_id']}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csn", action="append", help="only this encounter (repeatable)")
    ap.add_argument("--path-a", choices=["auto", "off"], default="auto",
                    help="auto: use the reader's cached spans when they exist; off: deterministic rules only")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--offline", action="store_true", help="accepted for build/all.py; this step needs no network")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    log = (lambda *a: None) if args.json else print
    t = time.time()
    with db.connect() as con:
        db.apply_schemas(con)
        con.begin()
        try:
            summary = build(con, args.csn, args.path_a, log)
            con.commit()
        except BaseException:
            con.rollback()
            raise
    summary["registered_impact"] = impact.register()
    summary["seconds"] = round(time.time() - t, 1)
    if args.json:
        print(json.dumps(db.jsonable(summary), indent=1))
    else:
        print(f"engines: {len(summary['encounters'])} encounters, {summary['findings']} findings, "
              f"{summary['dollars']:+,.2f} with every change, {len(summary['errors'])} errors, "
              f"{summary['seconds']}s")
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
