"""Change watch: build step and command line (owner CW).

    .venv/bin/python apps/coding/build/build_changewatch.py --seed
        Create the change watch tables, load the sources registry and the seed calendar, generate expected events,
        confirm the ones seeded items already satisfy, and compute impacts.
    .venv/bin/python apps/coding/build/build_changewatch.py --once [--source fr-documents ...] [--no-llm]
        Check every due source now (or the ones named, whatever their schedule), then read queued items.
    .venv/bin/python apps/coding/build/build_changewatch.py --live-smoke [--llm]
        Check 6 sources against the live web in a scratch in-memory database (snapshots under
        data/changewatch/state/live-smoke) and print what each returned; NC Medicaid's feed is asked twice to show a
        conditional request answered 304. --llm also reads up to 3 items through the Copilot SDK.
    --reset drops the change watch tables before --seed; --watch keeps checking every 5 minutes; --json prints JSON.

With no action, as build/all.py runs it, the step is --seed: it needs no network (--offline is accepted).

Writes are short: one transaction per source checked, so the server keeps answering while this runs.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import shutil
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db  # noqa: E402
from ccc.changewatch import config, reader, runner, scheduler, seed, sources, store  # noqa: E402
from ccc.changewatch.fetch import Fetcher  # noqa: E402

SMOKE_SOURCES = ["fr-documents", "cms-ncci-ptp", "ncm-rss-hospital", "bcbsnc-index", "ama-cpt-files", "ecqi-sitemap"]


def _figures_line(f: dict) -> str:
    if f.get("status") == "loaded":
        return f"engine figures on {', '.join(f['calculators']) or 'no calculator'}"
    return f"engine figures unavailable ({f.get('note')})"


def _print_results(results: list[dict]) -> None:
    print(f"{'source':26} {'method':10} {'status':10} {'http':>4} {'req':>4} {'secs':>6} {'new':>4} {'upd':>4}  note")
    for r in results:
        src = sources.BY_ID[r["source_id"]]
        note = r.get("error") or "; ".join(r.get("notes") or []) or ""
        print(f"{r['source_id']:26} {src.method:10} {r['status']:10} {str(r.get('http_status') or ''):>4} "
              f"{r.get('requests', 0):>4} {r.get('seconds', 0):>6.1f} {len(r.get('items_new') or []):>4} "
              f"{len(r.get('items_updated') or []):>4}  {note[:110]}")


def cmd_seed(reset: bool) -> dict:
    now = config.now()
    with db.connect() as con:
        con.begin()
        try:
            if reset:
                seed.reset(con)
            out = seed.load(con, now)
        except BaseException:
            con.rollback()
            raise
        con.commit()
        return out


def cmd_once(source_ids: list[str] | None, read: bool) -> dict:
    if not db.current_path().exists():
        raise SystemExit(f"{db.current_path()} doesn't exist yet; run --seed first (or build/all.py).")
    unknown = [s for s in source_ids or [] if s not in sources.BY_ID]
    if unknown:
        raise SystemExit(f"unknown sources: {', '.join(unknown)}")
    return scheduler.run_due(source_ids=source_ids, read=read, publish=lambda *_: None)


def cmd_live_smoke(with_llm: bool) -> dict:
    """Six live checks in a scratch database; nothing touches coding.duckdb."""
    import duckdb  # noqa: PLC0415

    scratch = config.state_dir() / "live-smoke"
    shutil.rmtree(scratch, ignore_errors=True)
    os.environ["CCC_CW_DIR"] = str(scratch)
    con = duckdb.connect(":memory:")
    access = store.Access(con)
    now = config.now()
    seeded = seed.load(con, now)
    results, items = [], []
    with Fetcher() as fetcher:
        fetcher.cache = {}
        for sid in SMOKE_SOURCES:
            r = runner.check_source(sid, fetcher=fetcher, access=access, now=config.now())
            results.append(r.summary())
            for iid in r.items_new + r.items_updated:
                row = store.get_item(con, iid)
                items.append({"source_id": sid, "item_id": iid, "kind": row["kind"], "status": row["status"],
                              "published_on": row["published_on"], "effective_on": row["effective_on"],
                              "comment_close_on": row["comment_close_on"], "title": row["title"]})
        again = runner.check_source("ncm-rss-hospital", fetcher=fetcher, access=access, now=config.now())
        validators = store.source_row(con, "ncm-rss-hospital")
        read_stats = None
        if with_llm:
            read_stats = reader.read_pending(access, fetcher, now=config.now(), limit=3)
    queued = len(store.read_queue(con, 500))
    llm = []
    if with_llm:
        llm = store._rows(con, "SELECT item_id, event, detail FROM cw_item_event WHERE event LIKE 'llm_%' ORDER BY ts")
    return {"seeded": {k: seeded[k] for k in ("sources", "inserted", "expected_generated")},
            "results": results, "items": items,
            "conditional": {"source_id": "ncm-rss-hospital", "status": again.status, "http_status": again.http_status,
                            "etag": validators.get("etag"), "last_modified": validators.get("last_modified")},
            "read_queue": queued, "read": read_stats, "llm_events": llm, "snapshots": str(scratch)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", action="store_true", help="load sources, the seed calendar and expected events")
    ap.add_argument("--reset", action="store_true", help="drop the change watch tables before --seed")
    ap.add_argument("--once", action="store_true", help="check every due source now")
    ap.add_argument("--source", action="append", help="with --once: check this source now (repeatable)")
    ap.add_argument("--no-llm", action="store_true", help="with --once: don't read queued items")
    ap.add_argument("--live-smoke", action="store_true", help="check 6 sources against the live web")
    ap.add_argument("--llm", action="store_true", help="with --live-smoke: read up to 3 items with the Copilot SDK")
    ap.add_argument("--watch", action="store_true", help="keep checking every 5 minutes")
    ap.add_argument("--json", action="store_true", help="print JSON")
    ap.add_argument("--offline", action="store_true", help="accepted from build/all.py; the seed step needs no network")
    args = ap.parse_args(argv)
    if not (args.seed or args.once or args.live_smoke or args.watch):
        args.seed = True
    out: dict = {}
    t0 = time.monotonic()
    if args.seed:
        out["seed"] = cmd_seed(args.reset)
        s = out["seed"]
        if not args.json:
            print(f"Seeded {s['inserted']} new items from {s['seed_items']} seed entries and {s['sources']} sources; "
                  f"{s['expected_generated']} expected events generated, {len(s['expected_confirmed'])} confirmed by "
                  f"seeded items; impact {s['impact']}; {_figures_line(s['engine_figures'])}.")
    if args.once:
        out["once"] = cmd_once(args.source, not args.no_llm)
        o = out["once"]
        if not args.json:
            if o.get("status") != "done":
                print(o.get("note") or o.get("status"))
            else:
                print(f"Checked {o['checked']} sources: {o['by_status']}; {o['items_new']} new items, "
                      f"{o['items_updated']} updated, {len(o['confirmed'])} expected events confirmed; "
                      f"{o['impact_refreshed']} impacts recounted; {_figures_line(o['engine_figures'])}.")
                _print_results(o["results"])
                if o.get("read"):
                    print(f"Reader: {o['read']}")
    if args.live_smoke:
        out["live_smoke"] = cmd_live_smoke(args.llm)
        sm = out["live_smoke"]
        if not args.json:
            print(f"Live smoke run, {dt.datetime.now():%Y-%m-%d %H:%M}, user agent {config.USER_AGENT}")
            _print_results(sm["results"])
            c = sm["conditional"]
            print(f"\nSecond request to {c['source_id']}: {c['status']} (HTTP {c['http_status']}); "
                  f"ETag {c['etag']}, Last-Modified {c['last_modified']}.")
            print(f"\n{len(sm['items'])} items new or updated:")
            for it in sm["items"]:
                print(f"  {it['item_id'][:60]:60} {it['kind']:10} {it['status']:12} pub {it['published_on']} "
                      f"eff {it['effective_on']} cc {it['comment_close_on']}  {it['title'][:70]}")
            print(f"\n{sm['read_queue']} items queued for the LLM reader.")
            if sm.get("read") is not None:
                print(f"Reader: {sm['read']}")
                for e in sm["llm_events"]:
                    d = e["detail"] or {}
                    print(f"  {e['item_id'][:50]:50} {e['event']:13} {d.get('confidence') or ''} "
                          f"{(d.get('note') or d.get('summary') or '')[:120]}")
    if args.watch:
        print("Checking due sources every 5 minutes; Ctrl-C stops.", flush=True)
        try:
            asyncio.run(scheduler.run_forever())
        except KeyboardInterrupt:
            pass
    if args.json:
        print(json.dumps(db.jsonable(out), indent=1))
    elif not args.watch:
        print(f"({time.monotonic() - t0:.1f} s)")
    if args.live_smoke and all(r["status"] == "failed" for r in out["live_smoke"]["results"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
