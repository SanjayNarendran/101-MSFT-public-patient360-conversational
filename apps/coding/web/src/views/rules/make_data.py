"""Data for the rules view (#/rules) and for the change watch's fixture mode, written next to the views.

    .venv/bin/python apps/coding/web/src/views/rules/make_data.py [weights] [registry] [correction] [changes] [--base URL]

weights.json              Table 5 of the FY2027 final rule (CMS-1849-FR, published 4 August 2026) and of the correction
                          notice (CMS-1849-CN, 29 September 2026), as downloaded to data/reference/drg/: every DRG's
                          weight under both. Read from the files; nothing else in the view comes from here.
registry.json             The rules registry as the app server answers GET /api/versions, /api/rules, /api/rules/{id}
                          and /api/rules/{id}/diff, for the view's fixture mode.
correction.json           The October correction as the app server answers it: GET /api/rules/impact?version_id=
                          CMS-1849-CN (accounts and dollars) and the correction block of GET /api/river (by day and by
                          account; the same function, ccc.reconcile.impact.fy2027_correction), with the hospitals' names
                          from GET /api/profile. The view reads the same three routes when the server is up.
../changes/snapshot.json  GET /api/changes and GET /api/changes/sources, for the change watch's fixture mode.
../changesplain/snapshot.json  GET /api/changes/plain (January 2025 to December 2028), for the plain Changes page.
../about/accuracy.json    GET /api/accuracy, cut to the About page's figures.

registry, correction and changes read a running app server (--base, default http://127.0.0.1:8784). Run it on a copy of
the database, so the snapshot never waits on a build that is writing the main one:

    cp apps/coding/data/coding.duckdb <copy>
    CCC_DB=<copy> CCC_PORT=8784 CCC_JOBS=0 CCC_CHANGEWATCH=0 .venv/bin/python apps/coding/server/server.py
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[3]  # apps/coding
TABLE5 = APP / "data" / "reference" / "drg" / "fy2027-ipps-fr-table-5"
CLAIM_COLUMNS = ["csn", "hsp_account_id", "hospital_id", "drg", "payer_id", "discharge", "priced_on", "reproduce",
                 "reprice", "delta"]

ACRONYMS = {"CC", "MCC", "MV", "D&C", "O.R.", "AMI", "ECMO", "HIV", "ENT", "GI", "PDX", "CDE", "TIA", "AICD", "PTCA",
            "CABG", "ICU", "COPD", "DVT", "UTI", "MDC", "ACS", "AV", "LVAD", "CNS", "TPA", "CAR-T", "ICH", "SCI",
            "BMI", "ALS", "CVA", "ED", "MRI", "CT", "NOS", "IV", "PCI", "TAVR"}


def sentence(title: str) -> str:
    """CMS's upper-case DRG titles in sentence case, acronyms kept."""
    words = []
    for i, w in enumerate(title.strip().strip('"').split()):
        core = w.strip(",;()")
        keep = all(p in ACRONYMS for p in core.upper().split("/") if p) or re.fullmatch(r"[A-Z]{1,3}\d.*|\d.*", core)
        if keep:
            words.append(w)
        else:
            words.append(w.capitalize() if i == 0 else w.lower())
    out = " ".join(words).replace(">96", "over 96").replace("<96", "under 96")
    return re.sub(r"\bw/o\b", "without", re.sub(r"\bw\b", "with", out))


def read_table5(name: str) -> dict[str, dict]:
    rows = {}
    text = (TABLE5 / name).read_text(encoding="latin-1").splitlines()
    for line in text[3:]:
        c = line.split("\t")
        if len(c) < 8 or not c[0].strip().isdigit():
            continue
        try:
            weight, paid = float(c[6]), float(c[7])
        except ValueError:  # the ungroupable DRGs carry "." instead of a weight
            continue
        rows[c[0].strip()] = {"mdc": c[3].strip(), "type": c[4].strip(), "title": c[5].strip(),
                              "weight": weight, "paid": paid}
    return rows


def weights() -> dict:
    fr, cn = read_table5("CMS-1849-FR Table 5.txt"), read_table5("CMS-1849-CN Table 5.txt")
    assert set(fr) == set(cn), "the two tables list different DRGs"
    drgs = sorted(fr)
    changed = [d for d in drgs if fr[d]["paid"] != cn[d]["paid"]]
    up = sum(1 for d in changed if cn[d]["paid"] > fr[d]["paid"])
    return {
        "about": "CMS FY2027 MS-DRG weights, Table 5 of the final rule and of the correction notice.",
        "sources": [
            {"id": "CMS-1849-FR", "label": "CMS-1849-FR Table 5", "published": "2026-08-04",
             "url": "https://www.cms.gov/files/zip/fy2027-ipps-fr-table-5.zip"},
            {"id": "CMS-1849-CN", "label": "CMS-1849-CN Table 5", "published": "2026-09-29",
             "url": "https://www.cms.gov/files/zip/fy2027-ipps-fr-table-5.zip"},
        ],
        "counts": {"drgs": len(drgs), "changed": len(changed), "up": up, "down": len(changed) - up},
        "drgs": [[d, fr[d]["mdc"], fr[d]["type"], fr[d]["paid"], cn[d]["paid"]] for d in drgs],
        "titles": {d: sentence(fr[d]["title"]) for d in drgs},
    }


class Server:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path: str, **q) -> dict:
        qs = f"?{urllib.parse.urlencode({k: v for k, v in q.items() if v is not None})}" if q else ""
        with urllib.request.urlopen(f"{self.base}/api/{path}{qs}", timeout=600) as r:
            return json.loads(r.read())


def registry(srv: Server) -> dict:
    out: dict = {"about": "The rules registry as the app server answers it; used by #/rules without a server."}
    out["versions"] = srv.get("versions")
    out["rules"] = srv.get("rules")
    out["details"], out["diffs"] = {}, {}
    for r in out["rules"]["rules"]:
        rid = urllib.parse.quote(r["rule_id"], safe="")
        out["details"][r["rule_id"]] = srv.get(f"rules/{rid}")
        if len(out["details"][r["rule_id"]].get("versions") or []) >= 2:
            out["diffs"][r["rule_id"]] = srv.get(f"rules/{rid}/diff")
    return out


def correction(srv: Server) -> dict:
    im = srv.get("rules/impact", version_id="CMS-1849-CN")
    im.pop("receipts", None)  # one per account; the river's block carries the accounts themselves
    block = srv.get("river", measure="count").get("as_of") or {}
    claims = block.pop("claims", None) or []
    block["claims_columns"] = CLAIM_COLUMNS
    block["claims"] = [[c.get(k) for k in CLAIM_COLUMNS] for c in claims]
    prof = srv.get("profile")
    hospitals = [{"hospital_id": h["hospital_id"], "short": h.get("short") or h["name"], "name": h["name"]}
                 for h in prof.get("hospitals") or []]
    return {"about": "The FY2027 correction as the app server answers it (ccc.reconcile.impact.fy2027_correction); "
                     "used by #/rules without a server. Simulated accounts.",
            "impact": im, "as_of": block, "hospitals": hospitals}


def changes(srv: Server) -> dict:
    body = srv.get("changes")
    for it in body.get("items") or []:
        im = it.get("impact")
        if isinstance(im, dict):
            im.pop("receipts", None)
    sources = srv.get("changes/sources")
    for s in sources.get("sources") or []:
        s.pop("recent_checks", None)  # the view shows each source's last check, not the log before it
    return {"about": "The change watch as the app server answers it; used by #/changes without a server.",
            "changes": body, "sources": sources}


def plain(srv: Server) -> dict:
    """GET /api/changes/plain for January 2025 to December 2028: the plain Changes page without a server. Of the stored
    impact only how it was counted stays (its calculation and payers, which tell a payer's part from the total); its
    receipts stay on the server (the page shows the sentence and the figures)."""
    body = srv.get("changes/plain?from=2025-01-01&to=2028-12-31")
    for it in body.get("items") or []:
        here = it.get("here")
        if isinstance(here, dict):
            im = here.pop("impact", None)
            if isinstance(im, dict) and im.get("calc"):
                payers = im.get("payers") if isinstance(im.get("payers"), dict) else None
                here["impact"] = {"calc": im["calc"], "payers": {"label": payers.get("label")} if payers else None}
    return body


ACCURACY_KEYS = ["planted_errors_detected", "code_precision", "code_recall", "codes_without_provider_evidence", "invalid_codes",
                 "unsupported_codes", "clean_charts_with_a_false_alarm", "drg_match", "cases"]


def accuracy(srv: Server) -> dict:
    """GET /api/accuracy, cut to what the About page shows: the run, the note on what the numbers measure, and the
    challenge set's figures for each method."""
    body = srv.get("accuracy")
    challenge = (body.get("metrics") or {}).get("challenge") or {}
    run = body.get("run") or {}
    return {
        "about": "The accuracy lab's results as the app server answers GET /api/accuracy, cut to the About page's figures; "
                 "used without a server. Synthetic challenge set.",
        "label": body.get("label"), "published_note": body.get("published_note"),
        "run": {k: run.get(k) for k in ("run_id", "created_ts", "model", "cases", "challenge_cases", "held_out_cases")}
               | {"reader": {"model": (run.get("reader") or {}).get("model")}},
        "metrics": {"challenge": {m: {k: v for k, v in (row or {}).items() if k in ACCURACY_KEYS} for m, row in challenge.items()}},
    }


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"{path.relative_to(APP)}  {path.stat().st_size / 1024:.0f} KB")


def main() -> None:
    args = sys.argv[1:]
    base = "http://127.0.0.1:8784"
    if "--base" in args:
        i = args.index("--base")
        base = args[i + 1]
        del args[i:i + 2]
    which = set(args) or {"weights", "registry", "correction", "changes", "plain", "accuracy"}
    srv = Server(base)
    if "weights" in which:
        w = weights()
        write(HERE / "weights.json", w)
        print(f"  {w['counts']['changed']} of {w['counts']['drgs']} weights changed")
    if "registry" in which:
        write(HERE / "registry.json", registry(srv))
    if "correction" in which:
        c = correction(srv)
        write(HERE / "correction.json", c)
        print(f"  {c['impact'].get('count')} accounts, {c['impact'].get('amount'):+,.2f} dollars "
              f"({len(c['as_of']['claims'])} accounts in the river's block)")
    if "changes" in which:
        ch = changes(srv)
        write(HERE.parent / "changes" / "snapshot.json", ch)
        print(f"  {len(ch['changes']['items'])} changes, {len(ch['sources']['sources'])} sources")
    if "plain" in which:
        p = plain(srv)
        write(HERE.parent / "changesplain" / "snapshot.json", p)
        print(f"  {len(p['items'])} plain changes, today {p.get('today')}")
    if "accuracy" in which:
        a = accuracy(srv)
        write(HERE.parent / "about" / "accuracy.json", a)
        print(f"  {len(a['metrics']['challenge'])} methods, run {a['run'].get('run_id')}")


if __name__ == "__main__":
    main()
