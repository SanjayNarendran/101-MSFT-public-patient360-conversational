"""Build step: download the code-set files (unless --offline) and load them into data/coding.duckdb.

    .venv/bin/python apps/coding/build/ref_codesets.py              # download what's missing, then load
    .venv/bin/python apps/coding/build/ref_codesets.py --offline    # load the files already downloaded

Families: ICD-10-CM and ICD-10-PCS (FY2026, April 2026, FY2027, April 2027), HCPCS Level II (October 2025 to
January 2027), CPT (our curated table, CY2025 to CY2027), CDC severe maternal morbidity, CMS-HCC V28 (payment years
2026 and 2027) and AHRQ Elixhauser (v2026.1, v2027.1). Prints the row counts per family and version.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc.refdata import download, load  # noqa: E402
from ccc.refdata.common import REF, db_path  # noqa: E402

COUNTS_SQL = """
SELECT v.family, v.version_id, v.label, v.valid_from, v.valid_to, v.published_on, n.rows, n.detail
FROM version v JOIN (
    SELECT family, version_id, count(*) AS rows,
           printf('%d billable', count(*) FILTER (WHERE billable)) AS detail
    FROM ref_code GROUP BY ALL
    UNION ALL
    SELECT 'smm', version_id, count(*), printf('%d indicators', count(DISTINCT indicator_id))
    FROM ref_smm_code GROUP BY ALL
    UNION ALL
    SELECT 'hcc', version_id, count(DISTINCT code), printf('%d V28 HCCs', count(DISTINCT hcc))
    FROM ref_hcc_map WHERE model = 'V28' GROUP BY ALL
    UNION ALL
    SELECT 'elixhauser', version_id, count(DISTINCT code), printf('%d comorbidities', count(DISTINCT measure))
    FROM ref_elixhauser_map GROUP BY ALL
) n ON n.version_id = v.version_id AND n.family = v.family
ORDER BY v.family, v.valid_from, v.version_id
"""

EXTRA_SQL = """
SELECT 'ICD-10-CM tabular notes' AS what, version_id, count(*) AS n FROM ref_icd10cm_note GROUP BY ALL
UNION ALL SELECT 'ICD-10-CM index terms', version_id, count(*) FROM ref_icd10cm_index GROUP BY ALL
UNION ALL SELECT 'ICD-10-CM conversion pairs', version_id, count(*) FROM ref_icd10cm_conversion GROUP BY ALL
UNION ALL SELECT 'POA-exempt codes', version_id, count(*) FROM ref_icd10cm_poa_exempt GROUP BY ALL
UNION ALL SELECT 'Addenda lines', version_id, count(*) FROM ref_code_change GROUP BY ALL
ORDER BY 1, 2
"""


def _connect(path: str | None):
    try:
        from ccc import db

        return db.connect(path=path)
    except ImportError:  # pragma: no cover - before the platform module exists
        import duckdb

        return duckdb.connect(str(path or db_path()))


def print_counts(con) -> None:
    print("\nRows by family and version")
    print(f"  {'family':<11} {'version':<22} {'label':<14} {'valid from':<11} {'valid to':<11} {'published':<11}"
          f" {'rows':>8}  detail")
    for fam, vid, label, vf, vt, pub, n, detail in con.execute(COUNTS_SQL).fetchall():
        print(f"  {fam:<11} {vid:<22} {label or '':<14} {str(vf or ''):<11} {str(vt or 'open'):<11} "
              f"{str(pub or ''):<11} {n:>8,}  {detail}")
    print("\nConventions and lists")
    for what, vid, n in con.execute(EXTRA_SQL).fetchall():
        print(f"  {what:<28} {vid:<22} {n:>8,}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="load only files already downloaded")
    ap.add_argument("--refresh", action="store_true", help="download every file again")
    ap.add_argument("--family", action="append", choices=load.LOADERS, help="limit to one family (repeatable)")
    ap.add_argument("--db", help="database file (default: CCC_DB or data/coding.duckdb)")
    args = ap.parse_args(argv)

    t0 = time.time()
    ref = REF
    failed = []
    if not args.offline:
        print(f"Downloading into {ref} (one request at a time)")
        fams = [f for f in (args.family or []) if f != "cpt"] or None
        results = download.fetch_all(families=fams, refresh=args.refresh)
        by = {}
        for r in results:
            by[r.status] = by.get(r.status, 0) + 1
        print("  " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
        failed = [r for r in results if r.status in ("failed", "missing")]
        for r in failed:
            print(f"  could not get {r.path or r.family}: {r.detail}")

    target = args.db or str(db_path())
    print(f"\nLoading into {target}")
    con = _connect(args.db)
    try:
        load.load_all(con, ref=ref, families=args.family)
        print_counts(con)
    finally:
        con.close()
    print(f"\nDone in {time.time() - t0:.0f}s" + (f"; {len(failed)} file(s) missing" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
