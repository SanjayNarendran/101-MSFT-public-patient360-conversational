"""Write an engine run: the evidence snapshot, findings (keeping the status actions gave them), one repricing per
claim, the recomputed DRG, and the SPEC 5.2 payload GET /api/encounter/{csn} serves."""
from __future__ import annotations

import json

from ccc import db, evidence

from .payload import payload as make_payload

SOURCE = "engines"
FINDING_COLS = ["finding_id", "csn", "hsp_account_id", "module", "type", "record", "code_from", "code_to", "poa_from",
                "poa_to", "summary", "evidence", "rule_versions", "paths", "confidence", "direction", "dollars_delta",
                "quality", "status", "created_ts", "dollars_at_risk", "scenario", "appears_ts", "detail", "snapshot_id",
                "source"]


def _j(x):
    return json.dumps(db.jsonable(x)) if x is not None else None


def store(res: dict, con, body: dict | None = None) -> dict:
    """Write everything one run produced. Returns counts. Runs in the caller's write connection."""
    ev = res["ev"]
    csn = ev["csn"]
    now = res.get("now") or db.now()
    snap = evidence.snapshot(ev, con)
    sid = snap["snapshot_id"]
    # Findings: replace this run's rows, keep the workflow status and first-seen time of rows that already exist.
    ids = [f["finding_id"] for f in res["findings"]]
    # This run's earlier rows: the ones made from this encounter's evidence (a mother's run also writes the baby's
    # birth-certificate finding, so the encounter a finding is about isn't the key).
    old = {r["finding_id"]: r for r in db.rows(
        "SELECT finding_id, status, created_ts FROM finding WHERE coalesce(source, ?) = ? AND "
        "starts_with(coalesce(snapshot_id, ''), ?)", [SOURCE, SOURCE, f"{csn}-"], con=con)}
    stale = [fid for fid, r in old.items() if fid not in ids and (r.get("status") or "open") == "open"]
    if stale:
        con.execute(f"DELETE FROM finding WHERE finding_id IN ({','.join('?' * len(stale))}) AND coalesce(source, ?) = ?",
                    [*stale, SOURCE, SOURCE])
    prior = {r["finding_id"]: r for r in db.rows(
        f"SELECT finding_id, status, created_ts FROM finding WHERE finding_id IN ({','.join('?' * len(ids)) or 'NULL'})",
        ids, con=con)} if ids else {}
    rows = []
    for f in res["findings"]:
        p = prior.get(f["finding_id"]) or {}
        detail = dict(f.get("detail") or {})
        detail["run_csn"] = csn
        rows.append({
            "finding_id": f["finding_id"], "csn": f["csn"], "hsp_account_id": f.get("hsp_account_id"),
            "module": f["module"], "type": f["type"], "record": f["record"], "code_from": f.get("code_from"),
            "code_to": f.get("code_to"), "poa_from": f.get("poa_from"), "poa_to": f.get("poa_to"),
            "summary": f["summary"], "evidence": _j(f.get("evidence") or []), "rule_versions": _j(f.get("rule_versions") or []),
            "paths": _j(f.get("paths") or {}), "confidence": f.get("confidence"), "direction": f.get("direction"),
            "dollars_delta": f.get("dollars_delta"), "quality": _j(f.get("quality")),
            "status": p.get("status") or f.get("status") or "open", "created_ts": p.get("created_ts") or now,
            "dollars_at_risk": f.get("dollars_at_risk"), "scenario": f.get("scenario"), "appears_ts": f.get("appears_ts"),
            "detail": _j(detail), "snapshot_id": sid, "source": SOURCE})
    if rows:
        db.upsert("finding", rows, key="finding_id", con=con)
    # One repricing per claim (and the payer-review scenario), replacing this encounter's earlier rows.
    con.execute("DELETE FROM reprice WHERE csn = ?", [csn])
    acct = (ev.get("account") or {}).get("hsp_account_id")
    payer = ev["encounter"].get("payer_id")
    rp = [{"hsp_account_id": acct if r.get("record") != "pro_claim" else None, "scenario": r["scenario"],
           "drg": r.get("drg"), "weight": r.get("weight"), "price": r.get("price"), "versions": _j(r.get("versions")),
           "computed_ts": now, "csn": csn, "claim_id": r.get("claim_id"), "record": r.get("record"), "payer_id": payer,
           "method": r.get("method"), "detail": _j({"snapshot_id": sid, "mode": res.get("mode")})}
          for r in res.get("reprice") or []]
    if rp:
        db.insert("reprice", rp, con=con)
    # The recomputed DRG beside the billed one.
    g = (res.get("grouping") or {}).get("recomputed")
    p = (res.get("price") or {}).get("recomputed")
    if acct and g:
        con.execute("DELETE FROM account_drg WHERE hsp_account_id = ? AND kind = 'recomputed'", [acct])
        db.insert("account_drg", [{"hsp_account_id": acct, "kind": "recomputed",
                                   "grouper_version": f"MS-DRG {g.get('version')} ({g.get('grouper_run')})",
                                   "drg": g["drg"], "mdc": g.get("mdc"), "weight": (p or {}).get("weight"),
                                   "price": (p or {}).get("amount"), "payer_id": payer, "computed_ts": now}], con=con)
    body = body if body is not None else make_payload(res)
    con.execute("DELETE FROM engine_result WHERE csn = ? AND mode = ?", [csn, res.get("mode") or "reproduce"])
    db.insert("engine_result", [{"csn": csn, "mode": res.get("mode") or "reproduce", "as_of": res.get("as_of"),
                                 "computed_ts": now, "snapshot_id": sid, "fingerprint": snap["sha256"],
                                 "versions": _j(body.get("versions")), "payload": json.dumps(body)}], con=con)
    return {"csn": csn, "snapshot_id": sid, "findings": len(rows), "stale_removed": len(stale), "reprice": len(rp)}


def stored_payload(csn: str, con) -> dict | None:
    rows = db.rows("SELECT payload, computed_ts, snapshot_id FROM engine_result WHERE csn = ? AND mode = 'reproduce' "
                   "ORDER BY computed_ts DESC LIMIT 1", [csn], con=con)
    if not rows:
        return None
    body = rows[0]["payload"]
    return json.loads(body) if isinstance(body, str) else body


def seed_all(con=None) -> dict:
    """Register every rule the engines cite (signals, coding guidelines, edits, quality) with its version rows."""
    from ccc import edits, quality, signals  # noqa: PLC0415
    from ccc.codebuilder import rules as cb_rules  # noqa: PLC0415

    with db.use(con, write=True) as c:
        return {"signals": signals.seed(c), "coding": cb_rules.seed(c), "edits": edits.seed(c),
                "quality": quality.seed(c)}
