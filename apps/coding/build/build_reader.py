"""Path A (the reader) and the accuracy lab (owner E3).

    .venv/bin/python apps/coding/build/build_reader.py              cached model answers first, the model for the rest
    .venv/bin/python apps/coding/build/build_reader.py --refresh    ask the model again for every document and case
    .venv/bin/python apps/coding/build/build_reader.py --offline    no model calls: the cache, then the fallback reader
    .venv/bin/python apps/coding/build/build_reader.py --reader-only    path A only, no scoring
    .venv/bin/python apps/coding/build/build_reader.py --database --limit 50   also the population's notes

Path A reads every note and transcript of the five reference cases and the frozen challenge set and writes
data/llm-cache/reader/encounters/<csn>.json (the contract in ccc/reader/README.md) and the reader_doc and reader_span
tables. The accuracy lab then runs rules only, LLM only, the hybrid, the current final codes and threshold-only coding
on the same evidence, scores them against the challenge set's answers and writes the eval_* tables. The run stops
before scoring if the challenge set differs from its FROZEN.md manifest, unless --allow-changed is given.

Run it after build_cases (the providers and cases) and after the engines (ccc.signals and ccc.codebuilder), which the
lab calls when they are importable.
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


def _fmt(v) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="ask the model again instead of using cached answers")
    ap.add_argument("--offline", action="store_true", help="no model calls: cached answers, then the fallback reader")
    ap.add_argument("--reader-only", action="store_true", help="run path A only, without the accuracy lab")
    ap.add_argument("--database", action="store_true", help="also read the notes of the database's other encounters "
                                                            "(the population), cache first")
    ap.add_argument("--limit", type=int, default=None, help="with --database, at most this many encounters")
    ap.add_argument("--concurrency", type=int, default=6, help="model calls at once (default 6)")
    ap.add_argument("--allow-changed", action="store_true", help="score even if the challenge set differs from "
                                                                 "FROZEN.md")
    ap.add_argument("--json", action="store_true", help="print the run summary as JSON")
    a = ap.parse_args(argv)

    from ccc import evaluate  # noqa: PLC0415
    from ccc import reader as rd  # noqa: PLC0415
    from ccc.reader import store as reader_store  # noqa: PLC0415

    t0 = time.perf_counter()
    say = (lambda m: None) if a.json else (lambda m: print(f"  {m}", flush=True))
    differs = evaluate.verify_frozen()
    if differs and not a.allow_changed and not a.reader_only:
        print("The challenge set differs from data/challenge/FROZEN.md: " + ", ".join(differs[:10]), file=sys.stderr)
        return 2
    con = db.connect()
    try:
        db.apply_schemas(con)
        if a.database:
            done = {e.csn for e in rd.reference_encounters()}
            csns = [r[0] for r in con.execute("SELECT DISTINCT csn FROM note ORDER BY csn").fetchall()
                    if r[0] not in done][: a.limit]
            encs = [e for e in (rd.from_db(c, con) for c in csns) if e and e.documents]
            say(f"Path A over {len(encs)} database encounters")
            outs = rd.read(encs, refresh=a.refresh, use_llm=not a.offline, concurrency=a.concurrency, progress=say)
            reader_store.save(outs, con)
        if a.reader_only:
            encs = rd.reference_encounters() + [rd.from_challenge(c) for c in rd.challenge_cases()]
            outs = rd.read(encs, refresh=a.refresh, use_llm=not a.offline, concurrency=a.concurrency, progress=say)
            counts = reader_store.save(outs, con)
            summary = {"encounters": len(outs), **counts,
                       "paths": sorted({o["path"] for o in outs}),
                       "tokens_new": {k: sum(o["tokens"][k] for o in outs) for k in ("input", "output", "calls")}}
        else:
            res = evaluate.run_lab(con, refresh=a.refresh, use_llm=not a.offline, concurrency=a.concurrency,
                                   progress=say)
            saved = evaluate.save(res, con)
            run = res["run"]
            ch: dict = {}
            for m in res["metrics"]:
                if m["split"] == "challenge":
                    ch.setdefault(m["method_id"], {})[m["metric"]] = m["value"]
            summary = {"run_id": run["run_id"], "label": run["label"], "frozen_ok": run["frozen_ok"],
                       "cases": run["cases"], "builders": run["builders"], "reader": run["reader"],
                       "tokens": run["tokens"], "notes": run["notes"], "saved": saved,
                       "challenge": {mid: {k: ch[mid].get(k) for k in (
                           "code_precision", "code_recall", "code_f1", "encounter_exact_match", "drg_match",
                           "dollars_overpaid", "dollars_underpaid", "invalid_codes", "unsupported_codes",
                           "planted_errors_detected", "queries_correct")} for mid in ch}}
    finally:
        con.close()
    summary["seconds"] = round(time.perf_counter() - t0, 1)
    if a.json:
        print(json.dumps(db.jsonable(summary), indent=1))
        return 0
    if a.reader_only:
        print(f"Path A: {summary['encounters']} encounters, {summary['documents']} documents, {summary['spans']} "
              f"spans, paths {', '.join(summary['paths'])}; new tokens {summary['tokens_new']}.")
    else:
        print(f"\n{summary['label']} ({summary['cases']} cases, run {summary['run_id']}, frozen set "
              f"{'unchanged' if summary['frozen_ok'] else 'CHANGED'})")
        print(f"Path A: {summary['reader']['documents']} documents, {summary['reader']['llm_documents']} read by the "
              f"model ({summary['reader']['cached_documents']} from the cache), {summary['reader']['spans']} spans, "
              f"{summary['reader']['rejected']} rejected {summary['reader']['rejected_by_reason']}.")
        tk = summary["tokens"]
        print(f"Tokens recorded for this run's answers: path A {tk['path_a']['input']:,} in + "
              f"{tk['path_a']['output']:,} out over {tk['path_a']['calls']} calls; LLM only {tk['llm_only']['input']:,}"
              f" in + {tk['llm_only']['output']:,} out over {tk['llm_only']['calls']} calls; new calls this run "
              f"{tk['total']['new_calls']}.")
        print(f"Builders: {summary['builders']['codebuilder']}; signals: {summary['builders']['signals']}.")
        keys = ("code_precision", "code_recall", "code_f1", "encounter_exact_match", "drg_match", "dollars_overpaid",
                "dollars_underpaid", "invalid_codes", "unsupported_codes", "planted_errors_detected", "queries_correct")
        print(f"\n{'method':<16}" + "".join(f"{k[:12]:>13}" for k in keys))
        for mid, vals in summary["challenge"].items():
            print(f"{mid:<16}" + "".join(f"{_fmt(vals.get(k)):>13}" for k in keys))
        for n in summary["notes"]:
            print(f"Note: {n}")
    print(f"{summary['seconds']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
