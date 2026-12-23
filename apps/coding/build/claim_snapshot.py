"""Patient 360's claim builder for Fabric, computed ahead of time (owner E2): a read-only snapshot of the claims API.

    .venv/bin/python apps/coding/build/claim_snapshot.py                   the five demo patients, from the server on 8774
    .venv/bin/python apps/coding/build/claim_snapshot.py --pat Z1003261    one patient
    .venv/bin/python apps/coding/build/claim_snapshot.py --no-outcomes     previews only (no save, approve or submit)

What it asks the command center: dry runs only, GET /api/claims, POST /api/claims/preview and GET
/api/claims/{id}/document. `Api` refuses anything else before it is sent, so the demo can't change. What saving, the
second review and sending would do comes from the claims module itself, run in this process on a throwaway copy of the
database for each request (cloned from data/coding.duckdb at the start, deleted at the end).

Which requests: Patient 360's claim builder rules (codingClaims.linePick) on the export's code lines, findings and
actions: each line's own pick (its open issues when they change the claim, else the code when it isn't on a claim),
each open finding alone, each claim action's accept, the demo's combinations, the first two selectable lines of each
encounter and record, and everything selectable on each claim.

Writes apps/patient360/public/coding/claims-snapshot/<PAT_ID>.json and index.json. A patient's file is {pat_id,
generated, as_of, simulated, claims, entries [{key, request, sources, preview, save, approve, submit}], objects}:
- claims: GET /api/claims?pat= as it answers, each claim with document {html, x12}, the texts its links serve;
- key: "<record>|<csn>|<sorted add>|<sorted apply>", the same whatever order the selection comes in;
- preview: the preview as it answers (its document inline); save and approve: their answers, or the refusal;
- submit: {claim (after the 835), steps [the history events from submit on, each with after_s]} or {refusal};
- objects: a value {"$ref": k} anywhere stands for objects[k], so repeated documents, lines and claims are stored once.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, paths  # noqa: E402

BASE = "http://127.0.0.1:8774"
OUT = APP.parent / "patient360" / "public" / "coding" / "claims-snapshot"
EXPORT = paths.DATA / "export" / "p360"
SCRATCH = APP / ".scratch" / "claim_snapshot"
PATIENTS = ("Z1001644", "Z1002941", "Z1003261", "Z1009001", "Z1009002")
# The action kinds whose Accept change puts their findings on a claim.
CLAIM_ACTIONS = ("coding_change", "replacement_claim", "void_claim", "charge_correction")
# The combinations the demo's stills select, by code: (patient, encounter, record, codes).
COMBINATIONS = (("Z1001644", "9100000001", "hospital", ("R65.20", "N17.9")),
                ("Z1001644", "9100000001", "professional", ("99285", "99291")),
                ("Z1003261", "9100000003", "professional", ("29877",)),
                ("Z1002941", "9100000002", "hospital", ("J18.9", "R50.9")),
                ("Z1009001", "9100000005", "hospital", ("O62.1", "O14.13")),
                ("Z1009002", "9100000006", "hospital", ("Z38.00", "Z38.01")))
REVIEWER = {"reviewer": "Coding supervisor (Simulated)", "role": "Coding supervisor"}
STEP_SECONDS = 2  # how far apart Fabric plays the steps after submit
LEAST = 200  # the smallest repeated value (bytes of JSON) worth storing once

# The only calls the snapshot makes to the command center: its dry runs.
DRY_RUNS = (("GET", re.compile(r"/api/claims\?(pat|csn)=[\w.-]+")),
            ("POST", re.compile(r"/api/claims/preview")),
            ("GET", re.compile(r"/api/claims/[\w.-]+/document\?format=(html|x12)(&version=\d+)?")))


class DryRunOnly(PermissionError):
    """A call the snapshot doesn't make: anything that could change the demo (save, submit, approve, discard)."""


class Api:
    """The command center's claims API, dry runs only. `send(method, path, body)` returns (status, text)."""

    def __init__(self, base: str = BASE, send: Callable[[str, str, Any], tuple[int, str]] | None = None):
        self.base = base.rstrip("/")
        self.calls: list[tuple[str, str]] = []
        self._send = send or self._http

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, str]:
        if not any(m == method and rx.fullmatch(path) for m, rx in DRY_RUNS):
            raise DryRunOnly(f"{method} {path} isn't one of the claims API's dry runs")
        self.calls.append((method, path))
        status, text = 503, ""
        for _ in range(10):
            status, text = self._send(method, path, body)
            if status != 503:  # 503: the database is busy (a build holds it); try again shortly
                break
            time.sleep(3)
        return status, text

    def json(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        status, text = self.call(method, path, body)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, {"error": "bad_response", "message": text[:200]}

    def claims(self, pat_id: str) -> list[dict]:
        status, body = self.json("GET", f"/api/claims?pat={urllib.parse.quote(pat_id)}")
        if status != 200:
            raise RuntimeError(f"GET /api/claims?pat={pat_id}: {status} {body}")
        return body.get("claims") or []

    def _http(self, method: str, path: str, body: Any) -> tuple[int, str]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")


# --- which requests ----------------------------------------------------------------------------------------------------
def key(body: dict) -> str:
    """An entry's key: record, encounter, and the sorted code rows and findings of the selection."""
    return "|".join((str(body["record"]), str(body["csn"]), ",".join(sorted(set(body.get("add") or []))),
                     ",".join(sorted(set(body.get("apply") or [])))))


def _split(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if x]
    s = str(v).strip()
    if s.startswith("["):
        return [str(x) for x in json.loads(s) if x]
    return [x.strip() for x in s.split(",") if x.strip()]


def _csn(r: dict) -> str:
    return str(r.get("csn") or r.get("pat_enc_csn_id") or "")


def _record(f: dict) -> str | None:
    """The claim builder's record for a finding: hospital (the facility claim) or professional; None for the others
    (problem list, birth certificate, eCQM), which no claim takes."""
    r = f.get("record")
    return {"facility_claim": "hospital", "pro_claim": "professional"}.get(r, r if r in ("hospital", "professional")
                                                                             else None)


def _claims_of(row: dict) -> list[str]:
    return _split(row.get("claim_ids")) or _split(row.get("claim_id"))


def pick(row: dict, open_ids: set[str]) -> dict | None:
    """What the line's checkbox selects in the claim builder (codingClaims.linePick): its open issues when they change
    the claim, else the code itself when it isn't on a claim; None for a line that selects nothing or can't go on
    now (a disabled checkbox)."""
    if row.get("can_add") is False:
        return None
    under = [f for f in _split(row.get("finding_ids")) if f in open_ids]
    kind = row.get("change_kind")
    claim = (_claims_of(row) or [None])[0]
    if under and kind and kind != "none":
        return {"add": [], "apply": under, "claim_id": claim, "row": row}
    if not row.get("on_claim") and row.get("can_add") is not None:
        return {"add": [row["code_row_id"]], "apply": [], "claim_id": claim, "row": row}
    return None


def _heads(claims: list[dict], csn: str, record: str) -> list[dict]:
    """The encounter's claims of the record that nothing replaces (codingClaims.targetClaim)."""
    form = "837I" if record == "hospital" else "837P"
    mine = [c for c in claims if c.get("kind") == form and str(c.get("csn")) == csn and c.get("status") != "discarded"]
    replaced = {c.get("original_claim_id") for c in mine if c.get("original_claim_id")}
    return [c for c in mine if not c.get("replaced_by") and c["claim_id"] not in replaced]


def requests_for(pat_id: str, codes: list[dict], findings: list[dict], actions: list[dict],
                 claims: list[dict]) -> list[dict]:
    """The selections to compute for a patient, one per key: [{key, request, sources}]."""
    rows = [r for r in codes if str(r.get("pat_id")) == pat_id]
    findings = [f for f in findings if str(f.get("pat_id")) == pat_id]
    actions = [a for a in actions if str(a.get("pat_id")) == pat_id]
    open_ids = {f["finding_id"] for f in findings if f.get("is_open") is not False}
    where = {f["finding_id"]: f for f in findings}
    out: dict[str, dict] = {}

    def single(csn: str, record: str) -> str | None:
        heads = _heads(claims, csn, record)
        return heads[0]["claim_id"] if len(heads) == 1 else None

    def put(csn: str, record: str, picks: list[dict], source: str, claim_id: str | None = None) -> None:
        add = sorted({a for p in picks for a in p["add"]})
        apply = sorted({f for p in picks for f in p["apply"]})
        if not add and not apply:
            return
        body: dict[str, Any] = {"pat_id": pat_id, "csn": csn, "record": record, "add": add, "apply": apply}
        if record == "professional":
            cid = claim_id or next((p["claim_id"] for p in picks if p.get("claim_id")), None) or single(csn, record)
            if cid:
                body["claim_id"] = cid
        k = key(body)
        hit = out.setdefault(k, {"key": k, "request": body, "sources": []})
        if source not in hit["sources"]:
            hit["sources"].append(source)
        if "claim_id" in body and "claim_id" not in hit["request"]:
            hit["request"]["claim_id"] = body["claim_id"]

    picks = [(r, pick(r, open_ids)) for r in rows]
    picks = [(r, p) for r, p in picks if p]
    # 1. Each line's own pick; a line not on a claim whose issue changes the claim also as the code itself.
    for r, p in picks:
        put(_csn(r), r["record"], [p], "line")
        if p["apply"] and not r.get("on_claim") and r.get("can_add") is not None:
            put(_csn(r), r["record"], [{"add": [r["code_row_id"]], "apply": [], "claim_id": p["claim_id"]}], "line")
    # 2. Each open finding alone.
    for f in findings:
        if f["finding_id"] in open_ids and _record(f):
            put(_csn(f), _record(f), [{"add": [], "apply": [f["finding_id"]], "claim_id": f.get("claim_id")}],
                "finding")
    # 3. Each claim action's Accept change: its open findings, by encounter and record.
    for a in actions:
        if a.get("kind") not in CLAIM_ACTIONS:
            continue
        groups: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
        for fid in _split(a.get("finding_ids")):
            f = where.get(fid)
            if f and fid in open_ids and _record(f):
                groups[(_csn(f), _record(f))].append({"add": [], "apply": [fid], "claim_id": f.get("claim_id")})
        for (csn, record), ps in groups.items():
            put(csn, record, ps, f"action:{a['action_id']}")
    # 4. The demo's combinations.
    for pat, csn, record, wanted in COMBINATIONS:
        if pat != pat_id:
            continue
        ps = [p for r, p in picks if _csn(r) == csn and r["record"] == record and r.get("code") in wanted]
        put(csn, record, ps, "combination")
    # 5. The first two selectable lines of each encounter and record, in the export's order.
    by_enc: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r, p in picks:
        by_enc[(_csn(r), r["record"])].append(p)
    for (csn, record), ps in by_enc.items():
        if len(ps) > 1:
            put(csn, record, ps[:2], "first_two")
    # 6. Everything selectable on each claim.
    by_claim: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for r, p in picks:
        csn, record = _csn(r), r["record"]
        claim = p.get("claim_id") or next((where[f].get("claim_id") for f in p["apply"]
                                           if (where.get(f) or {}).get("claim_id")), None) or single(csn, record)
        if claim:
            by_claim[(csn, record, claim)].append(p)
    for (csn, record, claim), ps in by_claim.items():
        put(csn, record, ps, f"claim:{claim}", claim if record == "professional" else None)
    return [out[k] for k in sorted(out)]


def load_export(pat_ids: list[str], folder: Path = EXPORT) -> tuple[list[dict], list[dict], list[dict]]:
    """(code lines, findings, actions) of the patients, from the Patient 360 export the Fabric app reads."""
    import duckdb

    with duckdb.connect() as c:
        def rows(name: str) -> list[dict]:
            cur = c.execute("SELECT * FROM read_parquet(?) WHERE pat_id IN (SELECT unnest(?))",
                            [str(folder / f"{name}.parquet"), list(pat_ids)])
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        return rows("p360_coding_code"), rows("p360_coding_finding"), rows("p360_coding_action")


# --- what saving, the second review and sending would do -----------------------------------------------------------------
def _clone(src: Path, dst: Path) -> None:
    """A copy-on-write clone where the disk can (APFS), else a plain copy."""
    if subprocess.run(["cp", "-c", str(src), str(dst)], capture_output=True).returncode != 0:
        shutil.copyfile(src, dst)


class Sandbox:
    """Throwaway copies of the database, one per request, that the claims module saves, approves and sends on."""

    def __init__(self, source: Path, folder: Path = SCRATCH):
        import duckdb

        self.folder = folder
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        self.template, self.work = folder / "template.duckdb", folder / "work.duckdb"
        _clone(source, self.template)
        wal = Path(f"{source}.wal")
        if wal.exists():
            _clone(wal, Path(f"{self.template}.wal"))
        with duckdb.connect(str(self.template)) as c:  # folds the WAL in, so every copy starts from one file
            c.execute("CHECKPOINT")

    def outcome(self, body: dict, now: dt.datetime) -> dict:
        for p in (self.work, Path(f"{self.work}.wal")):
            p.unlink(missing_ok=True)
        _clone(self.template, self.work)
        env = {k: os.environ.get(k) for k in ("CCC_DB", "CCC_NOW")}
        os.environ["CCC_DB"], os.environ["CCC_NOW"] = str(self.work), now.isoformat()
        try:
            return outcome(body, now)
        finally:
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def close(self) -> None:
        db.release_lease(self.work)
        shutil.rmtree(self.folder, ignore_errors=True)


def _next_due(claim_id: str, version: int) -> dt.datetime | None:
    with db.connect(read_only=True) as con:
        r = db.rows("SELECT next_step, next_due_ts FROM claim_work WHERE claim_id = ? AND version = ?",
                    [claim_id, version], con=con)
    return r[0]["next_due_ts"] if r and r[0]["next_step"] else None


def outcome(body: dict, now: dt.datetime) -> dict:
    """Save the selection, approve it when it needs a second review, send it, and let the 999, 277CA and 835 come, on
    the database CCC_DB names: {save, approve, submit}, each the answer the API gives, or its refusal."""
    from ccc.actions import claims

    out: dict[str, Any] = {"save": None, "approve": None, "submit": None}
    try:
        out["save"] = saved = claims.save(dict(body), now=now)
    except claims.ClaimError as e:
        out["save"] = e.payload()
        return out
    c = saved["claim"]
    cid, version = c["claim_id"], c.get("version") or 1
    t = now + dt.timedelta(minutes=1)
    if c.get("status") == claims.REVIEW:
        try:
            out["approve"] = claims.approve(cid, now=t, **REVIEWER)
        except claims.ClaimError as e:
            out["approve"] = e.payload()
            return out
        c, t = out["approve"]["claim"], t + dt.timedelta(minutes=1)
    seen = len(c.get("history") or [])
    try:
        claims.submit(cid, now=t)
    except claims.ClaimError as e:
        out["submit"] = {"refusal": e.payload()}
        return out
    for _ in range(12):
        due = _next_due(cid, version)
        if due is None:
            break
        t = max(t, due)
        claims.tick(now=t)
    final = claims.get_claim(cid, version)
    out["submit"] = {"claim": final, "steps": [{"after_s": STEP_SECONDS * i, **h}
                                               for i, h in enumerate((final.get("history") or [])[seen:])]}
    return out


# --- repeated values stored once -----------------------------------------------------------------------------------------
def pack(doc: dict, least: int = LEAST) -> dict:
    """The document with each value of at least `least` bytes that occurs more than once (documents, lines, claims)
    stored once in doc["objects"] and written as {"$ref": key} where it was. unref() puts them back."""
    sig: dict[int, tuple[str, int]] = {}

    def sign(x: Any) -> tuple[str, int]:
        if id(x) in sig:
            return sig[id(x)]
        if isinstance(x, dict):
            parts = [(json.dumps(k), sign(v)) for k, v in x.items()]
            canon = "{" + ",".join(f"{k}:{h}" for k, (h, _) in sorted(parts)) + "}"
            size = 1 + sum(len(k) + 2 + n for k, (_, n) in parts)
        elif isinstance(x, list):
            parts2 = [sign(v) for v in x]
            canon = "[" + ",".join(h for h, _ in parts2) + "]"
            size = 1 + sum(n + 1 for _, n in parts2)
        else:
            canon = json.dumps(x, ensure_ascii=False)
            size = len(canon.encode("utf-8"))
        h = hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12] if size >= least else canon
        sig[id(x)] = (h, size)
        return h, size

    counts: collections.Counter = collections.Counter()

    def count(x: Any) -> None:
        h, size = sign(x)
        if size >= least and isinstance(x, (dict, list, str)):
            counts[h] += 1
        if isinstance(x, dict):
            for v in x.values():
                count(v)
        elif isinstance(x, list):
            for v in x:
                count(v)

    objects: dict[str, Any] = {}

    def build(x: Any, top: bool = False) -> Any:
        h, size = sig[id(x)]
        if isinstance(x, dict):
            y: Any = {k: build(v) for k, v in x.items()}
        elif isinstance(x, list):
            y = [build(v) for v in x]
        else:
            y = x
        if not top and size >= least and counts[h] > 1 and isinstance(x, (dict, list, str)):
            objects.setdefault(h, y)
            return {"$ref": h}
        return y

    count(doc)
    out = build(doc, top=True)
    out["objects"] = dict(sorted(objects.items()))
    return out


def unref(x: Any, objects: dict[str, Any]) -> Any:
    """A packed value with its references put back."""
    if isinstance(x, list):
        return [unref(v, objects) for v in x]
    if isinstance(x, dict):
        if len(x) == 1 and isinstance(x.get("$ref"), str):
            return unref(objects[x["$ref"]], objects)
        return {k: unref(v, objects) for k, v in x.items()}
    return x


# --- one patient ---------------------------------------------------------------------------------------------------------
def _as_of(preview: dict) -> dt.datetime | None:
    """The server's clock at a preview: its 837's BHT date and time."""
    m = re.search(r"BHT\*0019\*00\*[^*]*\*(\d{8})\*(\d{4})", str((preview.get("document") or {}).get("x12") or ""))
    return dt.datetime.strptime("".join(m.groups()), "%Y%m%d%H%M") if m else None


def patient(api: Api, pat_id: str, codes: list[dict], findings: list[dict], actions: list[dict],
            sandbox: Sandbox | None = None, log: Callable[[str], None] = lambda s: None) -> dict:
    """A patient's snapshot (unpacked): its claims, and an entry for each request with its outcome."""
    claims = api.claims(pat_id)
    for c in claims:
        links = c.get("documents") or {}
        c["document"] = {fmt: api.call("GET", links[fmt])[1] for fmt in ("html", "x12") if links.get(fmt)}
    entries, as_of = [], None
    reqs = requests_for(pat_id, codes, findings, actions, claims)
    for i, r in enumerate(reqs, 1):
        status, p = api.json("POST", "/api/claims/preview", r["request"])
        e = {**r, "preview": p if status == 200 else {**p, "status": status}, "save": None, "approve": None,
             "submit": None}
        as_of = as_of or (_as_of(p) if status == 200 else None)
        if sandbox is not None and status == 200 and p.get("ok"):
            e.update(sandbox.outcome(r["request"], as_of or db.now()))
        entries.append(e)
        log(f"  {i}/{len(reqs)} {r['key']}: {'ok' if p.get('ok') else p.get('reason') or p.get('error')}"[:160])
    return {"pat_id": pat_id, "generated": db.now().isoformat(), "as_of": (as_of or db.now()).isoformat(),
            "simulated": True, "claims": claims, "entries": entries}


def _route(path: str) -> str:
    return re.sub(r"[?].*$", "", re.sub(r"/api/claims/[^/?]+/document", "/api/claims/{id}/document", path))


def _drafts(api: Api, pat_ids: list[str]) -> list[str]:
    """The claims made here on the server (drafts and everything after): the demo starts with none."""
    return sorted(f"{c['claim_id']} v{c.get('version') or 1}" for p in pat_ids for c in api.claims(p)
                  if c.get("created_here"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default=BASE, help=f"the command center (default {BASE})")
    ap.add_argument("--pat", action="append", help="a patient (default: the five demo patients)")
    ap.add_argument("--out", default=str(OUT), help=f"where the files go (default {OUT})")
    ap.add_argument("--db", default=None, help="the database the outcomes copy (default data/coding.duckdb)")
    ap.add_argument("--no-outcomes", action="store_true", help="previews only")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    t0 = time.time()
    pats = args.pat or list(PATIENTS)
    api = Api(args.base)
    before = _drafts(api, list(PATIENTS))
    if before:
        print(f"warning: the server has claims made here: {', '.join(before)}")
    codes, findings, actions = load_export(pats)
    sandbox = None if args.no_outcomes else Sandbox(Path(args.db) if args.db else paths.DB_PATH)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index = []
    try:
        for pat in pats:
            print(f"{pat}:", flush=True)
            snap = patient(api, pat, codes, findings, actions, sandbox, log=lambda s: print(s, flush=True))
            packed = pack(snap)
            text = json.dumps(packed, ensure_ascii=False, separators=(",", ":"))
            tmp = out / f".{pat}.json.part"
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(out / f"{pat}.json")
            es = snap["entries"]
            index.append({"pat_id": pat, "file": f"{pat}.json", "bytes": len(text.encode("utf-8")),
                          "claims": len(snap["claims"]), "entries": len(es),
                          "ok": sum(1 for e in es if e["preview"].get("ok")),
                          "submitted": sum(1 for e in es if (e.get("submit") or {}).get("claim")),
                          "second_reviews": sum(1 for e in es if e.get("approve")),
                          "objects": len(packed["objects"]), "as_of": snap["as_of"]})
            print(f"  {index[-1]}", flush=True)
    finally:
        if sandbox is not None:
            sandbox.close()
    after = _drafts(api, list(PATIENTS))
    calls = collections.Counter(f"{m} {_route(p)}" for m, p in api.calls)
    meta = {"generated": db.now().isoformat(), "simulated": True, "patients": index,
            "source": "the coding command center's claims API (dry runs) and its claims module on a copy of the "
                      "database", "calls": dict(sorted(calls.items())), "server_claims_made_here": after}
    (out / "index.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"{sum(p['entries'] for p in index)} entries, {sum(p['bytes'] for p in index):,} bytes in {out}; calls "
          f"{dict(calls)}; claims made here on the server before {len(before)}, after {len(after)}; "
          f"{time.time() - t0:.0f} s")
    return 0 if after == before else 1


if __name__ == "__main__":
    sys.exit(main())
