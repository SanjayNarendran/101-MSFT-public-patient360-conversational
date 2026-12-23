"""Build the hospital-wide population (owner P0): account-level encounters for every hospital in the system profile.

    .venv/bin/python apps/coding/build/build_population.py              build (about 3 minutes), seed 20261214
    .venv/bin/python apps/coding/build/build_population.py --seed 7     another reproducible draw
    .venv/bin/python apps/coding/build/build_population.py --scale 0.1  a tenth of the real volumes, for a quick look
    .venv/bin/python apps/coding/build/build_population.py --json       print the summary as JSON

Writes encounter, patient, hsp_account, account_dx, account_px, account_drg, pro_charge, claim, remit, cdi_query,
ob_episode, finding and reprice rows (chart_level = false, all Simulated) plus pop_volume, pop_rate, pop_value,
pop_exposure (the Medicare audit lens) and pop_meta. Paid and denied claims carry the payer's claim number.
It needs build_reference's tables (code sets, DRG tables, the profile). Running it again replaces only the
population's own id ranges (see ccc/synth/population.py), never the five reference cases.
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

from ccc import db  # noqa: E402
from ccc.synth import population  # noqa: E402

NEEDS = ["hospital", "payer", "provider", "ref_code", "ref_drg", "ref_wage_index", "version"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the hospital-wide synthetic population (Simulated).")
    ap.add_argument("--seed", type=int, default=population.SEED, help=f"random seed (default {population.SEED})")
    ap.add_argument("--scale", type=float, default=1.0, help="multiply every volume (1.0 is real; tests use 0.02)")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--offline", action="store_true", help="accepted for build/all.py; the build never downloads")
    args = ap.parse_args(argv)
    t = time.perf_counter()
    with db.connect() as con:
        have = set(db.tables(con))
        missing = [x for x in NEEDS if x not in have]
        if missing or not con.execute("SELECT count(*) FROM hospital").fetchone()[0]:
            print(f"build_population needs build_reference first (missing: {', '.join(missing) or 'hospital rows'}).")
            return 1
        con.execute("BEGIN")
        try:
            summary = population.build(con, seed=args.seed, scale=args.scale)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    summary["seconds"] = round(time.perf_counter() - t, 1)
    if args.json:
        print(json.dumps(db.jsonable({k: v for k, v in summary.items() if k != "sources"}), indent=2))
        return 0
    print(f"\npopulation built in {summary['seconds']}s (seed {args.seed}, {summary['window']['from']} to "
          f"{summary['window']['to']})")
    for table, n in summary["counts"].items():
        print(f"  {table:<14} {n:>10,}")
    off = [r for r in summary["rates"] if r["realized"] is None or abs(r["realized"] - r["target"]) > r["tolerance"]]
    print(f"  rates: {len(summary['rates']) - len(off)} of {len(summary['rates'])} within tolerance")
    for r in off:
        print(f"    {r['rate_id']}: target {r['target']}, realized {r['realized']} (tolerance {r['tolerance']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
