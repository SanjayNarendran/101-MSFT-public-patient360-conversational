"""Reference data: code sets, DRG tables and the system profile, then the rules registry.

    .venv/bin/python apps/coding/build/build_reference.py [--parts codesets,drg,profile | --parts none] [part flags]

1. Applies every schema (ccc.db.apply_schemas), so each part finds its tables.
2. Calls main(argv) in build/ref_codesets.py (F1a), build/ref_drg.py and build/ref_profile.py (F1c), when present.
   Flags this script doesn't know go to each part that declares them with argparse (`add_argument("--offline"`), so
   `--offline` reaches all three and `--family icd10cm` only ref_codesets; a part whose flags can't be read gets them
   all. A failing part is reported and the others still run.
3. Applies the schemas again and seeds the rules registry (ccc.rules.seed): the FY2027 MS-DRG weight clocks, the
   ICD-10-CM guideline rules and the compliant query template. Seeding is safe to repeat.
Exits 1 when a part or a schema file failed; the registry is seeded either way.
"""
from __future__ import annotations

import argparse
import importlib.util
import inspect
import re
import sys
import time
import traceback
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, paths, rules  # noqa: E402

PARTS = {"codesets": "ref_codesets", "drg": "ref_drg", "profile": "ref_profile"}
DECLARED = re.compile(r"""add_argument\(\s*["'](--[\w-]+)["']""")


def declared_flags(path: Path) -> set[str] | None:
    """The --flags a part declares with argparse, or None when its source declares none that can be read."""
    return set(DECLARED.findall(path.read_text())) or None


def flags_for(argv: list[str], declared: set[str] | None) -> list[str]:
    """The flags in argv (with their values) that a part declares; all of argv when its flags are unknown."""
    if declared is None:
        return list(argv)
    out, keep = [], False
    for token in argv:
        if token.startswith("-") and not token.lstrip("-").replace(".", "", 1).isdigit():
            keep = token.split("=", 1)[0] in declared
        if keep:
            out.append(token)
    return out


def run_part(name: str, path: Path, argv: list[str]) -> tuple[bool, float]:
    """Import build/<name>.py and call its main(argv) (or main() if it takes no arguments, with sys.argv set either
    way). Returns (ok, seconds)."""
    t = time.perf_counter()
    saved = sys.argv
    sys.argv = [str(path), *argv]
    try:
        spec = importlib.util.spec_from_file_location(f"ccc_build_{name}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result = mod.main(list(argv)) if inspect.signature(mod.main).parameters else mod.main()
        ok = result in (None, 0, True)
    except SystemExit as e:
        ok = e.code in (None, 0)
    except Exception:  # noqa: BLE001 - report and carry on with the other parts
        traceback.print_exc()
        ok = False
    finally:
        sys.argv = saved
    return ok, time.perf_counter() - t


def apply_schemas(label: str) -> bool:
    """Apply every schema; a broken file (another module's work in progress) is reported, the rest still applied."""
    try:
        print(f"{label}: {len(db.apply_schemas())} files applied", flush=True)
        return True
    except db.SchemaError as e:
        print(f"{label}: {e}", flush=True)
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Reference data and the rules registry.")
    ap.add_argument("--parts", default="codesets,drg,profile",
                    help="which parts to run: codesets, drg, profile (comma-separated) or none")
    args, rest = ap.parse_known_args(sys.argv[1:] if argv is None else argv)
    wanted = [] if args.parts.strip() == "none" else [p.strip() for p in args.parts.split(",") if p.strip()]
    unknown = [p for p in wanted if p not in PARTS]
    if unknown:
        raise SystemExit(f"Unknown part {', '.join(unknown)}. Parts: {', '.join(PARTS)}")

    present = {part: paths.BUILD / f"{PARTS[part]}.py" for part in wanted if (paths.BUILD / f"{PARTS[part]}.py").exists()}
    declared = {part: declared_flags(path) for part, path in present.items()}
    if rest and all(d is not None for d in declared.values()):
        known = set().union(*declared.values()) if declared else set()
        stray = [t for t in rest if t.startswith("--") and t.split("=", 1)[0] not in known]
        if stray:
            print(f"note: no part takes {', '.join(stray)}; ignored", flush=True)

    failed = []
    schemas_ok = apply_schemas("schemas")
    for part in wanted:
        if part not in present:
            print(f"{PARTS[part]}: not present, skipped", flush=True)
            continue
        part_argv = flags_for(rest, declared[part])
        print(f"{PARTS[part]}: running" + (f" with {' '.join(part_argv)}" if part_argv else ""), flush=True)
        ok, seconds = run_part(PARTS[part], present[part], part_argv)
        print(f"{PARTS[part]}: {'ok' if ok else 'failed'} in {seconds:.1f} s", flush=True)
        if not ok:
            failed.append(PARTS[part])

    schemas_ok = apply_schemas("schemas again") and schemas_ok
    counts = rules.seed()
    print("rules registry: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in counts.items()), flush=True)
    if failed or not schemas_ok:
        print(f"failed: {', '.join(failed + ([] if schemas_ok else ['schemas']))}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
