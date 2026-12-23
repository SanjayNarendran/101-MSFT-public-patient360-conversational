"""Build everything in order. Each step is a script in apps/coding/build/ that also runs on its own.

    .venv/bin/python apps/coding/build/all.py                      every step that exists
    .venv/bin/python apps/coding/build/all.py --only scenarios,cases  rebuild the simulated records
    .venv/bin/python apps/coding/build/all.py --skip reference     all but these
    .venv/bin/python apps/coding/build/all.py --list               the plan, without running it
    .venv/bin/python apps/coding/build/all.py -- --offline         arguments after -- go to every step

Steps, in order: build_reference, build_scenarios, build_cases, build_population,
build_reader, build_findings, build_actions, build_changewatch. Each runs as its own process with this Python, so a failing step can't
leave the runner in a bad state. The runner applies every schema first, logs each step in the build_log table (which
/api/health reads), stops at the first failure unless --keep-going, and prints the timings at the end.

A running app server holds the database; the runner asks it to let go for the whole build (a lease, see ccc.db), and
the server answers data requests with 503 until the build ends, then opens the database again.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, paths  # noqa: E402

STEPS = ["build_reference", "build_scenarios", "build_cases", "build_population", "build_reader",
         "build_findings", "build_actions", "build_changewatch"]


def _names(values: list[str] | None) -> list[str]:
    out = []
    for v in values or []:
        for name in v.split(","):
            name = name.strip().removesuffix(".py")
            if name:
                out.append(name if name.startswith("build_") else f"build_{name}")
    return out


def select_steps(only: list[str] | None = None, skip: list[str] | None = None,
                 build_dir: Path = paths.BUILD) -> list[tuple[str, Path | None]]:
    """The steps to run, in order, each with its file (None when the file doesn't exist yet)."""
    wanted, unwanted = _names(only), set(_names(skip))
    unknown = [n for n in [*wanted, *unwanted] if n not in STEPS]
    if unknown:
        raise SystemExit(f"Unknown step {', '.join(unknown)}. Steps: {', '.join(s.removeprefix('build_') for s in STEPS)}")
    chosen = [s for s in STEPS if (not wanted or s in wanted) and s not in unwanted]
    return [(s, (build_dir / f"{s}.py") if (build_dir / f"{s}.py").exists() else None) for s in chosen]


def _log(rows: list[dict]) -> None:
    try:
        db.insert("build_log", rows)
    except Exception as e:  # noqa: BLE001 - the log mustn't fail the build
        print(f"  (build_log not written: {e})", flush=True)


@contextlib.contextmanager
def lease(reason: str):
    """Hold the database for the whole build: a running app server lets go once (answering 503 meanwhile) instead of
    taking it back between steps. Refreshed every 15 s; released at the end."""
    stop = threading.Event()
    db.request_lease(reason=reason)
    beat = threading.Thread(target=lambda: [db.request_lease(reason=reason) for _ in iter(lambda: stop.wait(15), True)],
                            daemon=True, name="build-lease")
    beat.start()
    try:
        yield
    finally:
        stop.set()
        beat.join(2)
        db.release_lease()


def run(steps: list[tuple[str, Path | None]], extra: list[str], keep_going: bool = False) -> int:
    with lease("build/all.py"):
        return _run(steps, extra, keep_going)


def _run(steps: list[tuple[str, Path | None]], extra: list[str], keep_going: bool = False) -> int:
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    results: list[tuple[str, str, float]] = []
    try:
        db.apply_schemas()
    except db.SchemaError as e:
        print(f"warning: {e}", flush=True)
    failed = False
    for name, path in steps:
        if path is None:
            results.append((name, "not present", 0.0))
            continue
        if failed and not keep_going:
            results.append((name, "not run", 0.0))
            continue
        print(f"\n== {name} ==", flush=True)
        started = db.now()
        t = time.perf_counter()
        code = subprocess.call([sys.executable, str(path), *extra], cwd=str(paths.REPO),
                               env={**os.environ, "PYTHONUNBUFFERED": "1"})
        seconds = time.perf_counter() - t
        status = "ok" if code == 0 else "failed"
        results.append((name, status if code == 0 else f"failed (exit {code})", seconds))
        _log([{"run_id": run_id, "step": name, "started_ts": started, "finished_ts": db.now(),
               "seconds": round(seconds, 3), "status": status, "detail": f"exit {code}"}])
        failed = failed or code != 0
    width = max(len(n) for n, _, _ in results) if results else 10
    print(f"\n{'step':<{width}}  {'seconds':>8}  result")
    for name, status, seconds in results:
        print(f"{name:<{width}}  {seconds:8.1f}  {status}")
    print(f"{'total':<{width}}  {sum(s for _, _, s in results):8.1f}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    own = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description="Build the coding command center's data, step by step.")
    ap.add_argument("--only", action="append", help="steps to run (comma-separated, build_ prefix optional)")
    ap.add_argument("--skip", action="append", help="steps to leave out")
    ap.add_argument("--list", action="store_true", help="print the plan and stop")
    ap.add_argument("--keep-going", action="store_true", help="run the remaining steps after a failure")
    args = ap.parse_args(own)
    steps = select_steps(args.only, args.skip)
    if args.list:
        for name, path in steps:
            print(f"{name:<20} {'ready' if path else 'not present'}")
        return 0
    return run(steps, extra, args.keep_going)


if __name__ == "__main__":
    sys.exit(main())
