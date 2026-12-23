"""Build step: MS-DRG tables, CMS's grouper, the Python grouper's data, and pricing reference.

    .venv/bin/python apps/coding/build/ref_drg.py             # download what's missing, build, load
    .venv/bin/python apps/coding/build/ref_drg.py --offline   # use only the files already downloaded

1. Downloads Table 5 (FY2025-FY2027, final rules and correction notices), Tables 6A-6K (FY2026, FY2027), the MS-DRG
   definitions manuals and MCE definitions (v43, v43.1, v44), CMS's Java grouper and MCE packages (v43, v43.1, v44),
   the v44.1 code lists, IPPS Tables 1A-1E and 2 (FY2026, FY2027), NC Medicaid's v44 weights and base rates and the
   CY2026 and CY2027 physician fee schedule files. Every download is listed in data/reference/MANIFEST.json.
2. Unpacks CMS's Java package, compiles the open-source Grouper Foundation Classes it needs and the GrouperCli
   wrapper (ccc/drg/java), and exports each version's grouping data for ccc.drg.group_py.
3. Loads ref_drg, ref_ccmcc, ref_cc_exclusion(_pdx), ref_cc_drg_exclusion, ref_ipps_rate, ref_wage_index,
   ref_nc_drg_weight, ref_nc_base_rate, ref_pfs_rvu, ref_pfs_gpci and ref_pfs_cf, and records their versions.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db  # noqa: E402
from ccc.drg import fetch, grouper, load, pygrouper  # noqa: E402


def _java_step(offline: bool) -> dict:
    if not grouper.JAVA.exists():
        return {"java": False, "note": f"Java not found at {grouper.JAVA}; the Python grouper uses exported data "
                                       "if present"}
    info = grouper.setup(offline=offline)
    out = {"java": True, "exports": {}}
    for v in grouper.SUPPORTED:
        p = grouper.export_data(v)
        out["exports"][v] = p.stat().st_size
    return out


def _smoke() -> list[str]:
    """Both groupers on a few known claims; returns lines to print."""
    claims = [
        {"id": "cesarean O14.13", "discharge_date": "2026-12-11", "age": 28, "sex": "F",
         "pdx": {"code": "O621", "poa": "N"}, "sdx": [{"code": "O1413", "poa": "Y"}, {"code": "Z370", "poa": "Y"}],
         "px": ["10D00Z1"]},
        {"id": "cesarean O14.14", "discharge_date": "2026-12-11", "age": 28, "sex": "F",
         "pdx": {"code": "O621", "poa": "N"}, "sdx": [{"code": "O1414", "poa": "Y"}, {"code": "Z370", "poa": "Y"}],
         "px": ["10D00Z1"]},
        {"id": "sepsis + N17.9", "discharge_date": "2026-11-20", "age": 67, "sex": "M",
         "pdx": {"code": "A419", "poa": "Y"}, "sdx": [{"code": "N179", "poa": "Y"}]},
        {"id": "sepsis + G93.41", "discharge_date": "2026-11-20", "age": 67, "sex": "M",
         "pdx": {"code": "A419", "poa": "Y"}, "sdx": [{"code": "N179", "poa": "Y"}, {"code": "G9341", "poa": "Y"}]},
    ]
    lines = []
    py = pygrouper.group_py(claims)
    java = grouper.group(claims) if grouper.available() else [None] * len(claims)
    for c, p, j in zip(claims, py, java):
        jt = f"java {j['drg']}" if j else "java n/a"
        lines.append(f"  {c['id']:<18} python {p['drg']} {p['severity']:<6} {jt}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="MS-DRG tables, grouper and pricing reference.")
    ap.add_argument("--offline", action="store_true", help="don't download; use files already in data/reference")
    ap.add_argument("--db", default=None, help="database file (default data/coding.duckdb)")
    args, _ = ap.parse_known_args(sys.argv[1:] if argv is None else argv)
    t0 = time.perf_counter()

    files = load.download_all(offline=args.offline)
    print(f"ref_drg: {len(files)} reference files ready", flush=True)
    try:
        for fy, found in load.correction_check(offline=args.offline).items():
            print(f"  {fy} Federal Register: final rule {found['final']}; correction notices to the final rule "
                  f"{found['corrections'] or 'none'}", flush=True)
    except fetch.OfflineMissing:
        print("  Federal Register check skipped (offline, not cached)", flush=True)
    java = _java_step(args.offline)
    print(f"ref_drg: CMS grouper {'compiled' if java.get('java') else 'not available'}; "
          f"exports {java.get('exports', {})}", flush=True)

    db.apply_schemas()
    with db.connect(path=args.db) as con:
        drg = load.load_drg(con, files)
        pricing = load.load_pricing(con, files)
        n = load.register_versions(con, files)
    for k, v in drg.items():
        print(f"  {k}: {v}", flush=True)
    for k, v in pricing.items():
        print(f"  {k}: {v}", flush=True)
    print(f"ref_drg: {n} versions recorded", flush=True)
    for line in _smoke():
        print(line, flush=True)
    print(f"ref_drg: done in {time.perf_counter() - t0:.1f} s; manifest {fetch.MANIFEST}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
