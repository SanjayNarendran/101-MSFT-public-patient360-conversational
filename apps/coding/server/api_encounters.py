"""One encounter in the SPEC 5.2 shape, and its replay under other clocks (owner E1).

GET /api/encounter/{csn}[?fresh=1]
    The engines' result for the encounter (evidence lanes, codes final / path A / path B / suggested, DRG as billed
    and recomputed with the grouper's steps, records that agree or differ, findings, actions, version context, links,
    receipts). Served from engine_result, written by build/build_findings.py, with the findings' live status and the
    actions as they stand; computed on the spot when the encounter has no stored result (or with fresh=1).
GET /api/encounter/{csn}/replay?as_of=&mode=reproduce|reprice&version=
    The same encounter recomputed under the chosen clocks: reproduce picks what was recorded and deployed by as_of
    (default now); reprice picks what applies to the service date as known now; version pins one version (for example
    CMS-1849-FR, or cpt-2027, which moves the care so labor starts on its first day). Nothing is written.

GET /api/findings?scope=demo[&patient=][&finding=]
    The demo patients' findings (DEMO.md) with critical and its reasons, why, citations and how each was found: the
    rows of p360_coding_finding in the Patient 360 export (build/export_p360.py).

The plural /api/encounters belongs to the population (P0).
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db, reconcile, rules
from ccc.reconcile import impact, store
from ccc.reconcile.payload import payload

MODES = ("reproduce", "reprice")
_LOCK = threading.Lock()   # one engine run at a time: the grouper and the reference caches are shared
_CACHE: OrderedDict = OrderedDict()
_CACHE_SIZE = 64

impact.register()


def _json(body, status: int = 200) -> JSONResponse:
    return JSONResponse(db.jsonable(body), status_code=status)


def _error(status: int, message: str) -> JSONResponse:
    return _json({"error": {400: "bad_request", 404: "not_found"}.get(status, "error"), "message": message}, status)


def _signature(csn: str, con) -> tuple:
    """Changes when the encounter's stored result or findings change, so cached replays don't go stale."""
    have = set(db.tables(con))
    a = db.scalar("SELECT max(computed_ts) FROM engine_result WHERE csn = ?", [csn], con=con) \
        if "engine_result" in have else None
    b = db.scalar("SELECT count(*) FROM finding WHERE csn = ?", [csn], con=con) if "finding" in have else None
    return (str(a), b)


def _cross_record(body: dict, csn: str, con) -> None:
    """Findings about this encounter made from another encounter's evidence (the mother's run checks the baby's birth
    certificate), from the finding table."""
    if "finding" not in db.tables(con):
        return
    have = {f["finding_id"] for f in body.get("findings") or []}
    for r in db.rows("SELECT * FROM finding WHERE csn = ? AND coalesce(source, 'engines') = 'engines' "
                     "AND NOT starts_with(coalesce(snapshot_id, ''), ?) ORDER BY finding_id", [csn, f"{csn}-"], con=con):
        if r["finding_id"] in have:
            continue
        for k in ("evidence", "rule_versions", "paths", "quality", "detail"):
            if isinstance(r.get(k), str):
                try:
                    r[k] = json.loads(r[k])
                except ValueError:
                    r[k] = None
        d = r.pop("detail", None) or {}
        view = {k: r.get(k) for k in ("finding_id", "csn", "hsp_account_id", "type", "record", "module", "summary",
                                      "code_from", "code_to", "poa_from", "poa_to", "direction", "dollars_delta",
                                      "dollars_at_risk", "scenario", "confidence", "evidence", "rule_versions",
                                      "quality", "paths", "appears_ts", "status")}
        rule = d.get("rule") or ((r.get("rule_versions") or [None])[0])
        if rule:
            view["rule"] = {"rule_id": rule.get("rule_id"), "citation": rule.get("citation"), "decides": rule.get("title") or ""}
        for k in ("due", "field", "query", "if_answered", "cc_mcc", "change", "edit_message", "critical",
                  "critical_reasons", "critical_reasons_text", "why", "citations", "found_by"):
            if d.get(k) is not None:
                view[k] = d[k]
        view["action_ids"] = []
        view["made_from"] = d.get("run_csn")
        body.setdefault("findings", []).append(view)


def _mother_parts(body: dict, csn: str, con) -> None:
    """A newborn's birth certificate is checked in the mother's run; show it on the baby's encounter too."""
    mother = (body.get("links") or {}).get("mother_csn")
    if not mother or body.get("birth_certificate"):
        return
    m = store.stored_payload(mother, con)
    bc = (m or {}).get("birth_certificate")
    if bc and bc.get("baby_csn") == csn:
        body["birth_certificate"] = bc
        body.setdefault("records", []).extend(r for r in (m.get("records") or []) if r["record"] == "birth_certificate")


def _codes(items) -> list[str]:
    """The codes in an answer's add or remove list, which holds strings or {code} rows."""
    out = []
    for x in items or []:
        c = x.get("code") if isinstance(x, dict) else x
        if c:
            out.append(str(c))
    return out


def _queries(body: dict, acts: list[dict]) -> None:
    """The query as drafted by the actions (title, question, options, indicators in words) over the engines' candidate."""
    for q in body.get("queries") or []:
        a = next((x for x in acts if x.get("kind") == "cdi_query" and q.get("finding_id") in (x.get("finding_ids") or [])),
                 None)
        if not a:
            continue
        drafted = ((a.get("payload") or {}).get("query") or {})
        for k in ("query_id", "title", "question", "options", "format", "new_diagnosis", "indicators"):
            if drafted.get(k) is not None:
                q[k] = drafted[k]
        q["action_id"] = a["action_id"]
        q["status"] = a.get("state") or q.get("status")
        q["drafted_ts"] = a.get("drafted_ts")
        q["sent_ts"] = a.get("submitted_ts")
        f = next((x for x in body.get("findings") or [] if x["finding_id"] == q.get("finding_id")), {})
        q.setdefault("csn", f.get("csn"))
        q.setdefault("hsp_account_id", f.get("hsp_account_id"))
        receipt = a.get("receipt") or {}
        q["answer"] = receipt.get("answer")
        q["final_ts"] = receipt.get("answered_ts")
        ia = f.get("if_answered")
        if ia and q.get("options"):
            # Keyed by the answer that documents the condition, as the view reads it.
            yes = q["options"][0]
            removed, added = _codes(ia.get("remove")), _codes(ia.get("add"))
            shown = dict(zip(removed, added)) if removed and len(removed) == len(added) else {"add": ia.get("add")}
            q["if_answered"] = {yes: {**shown, "drg": ia.get("drg")}, "detail": ia}
        elif ia:
            q["if_answered"] = ia


def _live(body: dict, csn: str, con) -> dict:
    """Finding statuses and actions as they stand now (actions move findings after the engines wrote them)."""
    _cross_record(body, csn, con)
    _mother_parts(body, csn, con)
    ids = [f["finding_id"] for f in body.get("findings") or []]
    if ids and "finding" in db.tables(con):
        st = {r["finding_id"]: r["status"] for r in db.rows(
            "SELECT finding_id, status FROM finding WHERE list_contains(?, finding_id)", [ids], con=con)}
        for f in body["findings"]:
            f["status"] = st.get(f["finding_id"], f.get("status") or "open")
    try:
        from ccc.actions import engine as actions  # noqa: PLC0415

        csns = sorted({csn} | {f.get("csn") for f in body.get("findings") or [] if f.get("csn")})
        acts, by_f = [], {}
        for c in csns:
            for a in actions.for_encounter(c, con):
                if a["action_id"] not in {x["action_id"] for x in acts} and (
                        c == csn or set(a.get("finding_ids") or []) & set(ids)):
                    acts.append(a)
            for fid, aids in actions.action_ids_by_finding(c, con).items():
                by_f.setdefault(fid, [])
                by_f[fid] += [x for x in aids if x not in by_f[fid]]
        body["actions"] = sorted(acts, key=lambda a: a["action_id"])
        for f in body.get("findings") or []:
            f["action_ids"] = by_f.get(f["finding_id"], f.get("action_ids") or [])
        _queries(body, body["actions"])
        from ccc.reconcile.payload import finish_headline  # noqa: PLC0415

        finish_headline(body)
    except ImportError:
        pass
    return body


def _compute(csn: str, con, **kw) -> dict:
    with _LOCK:
        res = reconcile.run(csn, con, **kw)
        return payload(res)


def get_encounter(req: Request) -> JSONResponse:
    csn = req.path_params["csn"]
    fresh = req.query_params.get("fresh") in ("1", "true", "yes")
    with db.reader() as con:
        if not db.rows("SELECT csn FROM encounter WHERE csn = ?", [csn], con=con):
            return _error(404, f"No encounter {csn}.")
        body = None if fresh else store.stored_payload(csn, con)
        source = "stored"
        if body is None:
            body = _compute(csn, con)
            source = "computed"
        body = _live(body, csn, con)
    body["served"] = {"source": source, "at": db.now()}
    return _json(body)


def replay(req: Request) -> JSONResponse:
    csn = req.path_params["csn"]
    q = req.query_params
    mode = q.get("mode") or "reproduce"
    if mode not in MODES:
        return _error(400, f"mode is reproduce or reprice, not {mode}.")
    as_of = q.get("as_of") or None
    if as_of:
        try:
            as_of_ts = rules.as_of_ts(as_of)
        except ValueError:
            return _error(400, "as_of is a date (YYYY-MM-DD) or a timestamp (YYYY-MM-DDTHH:MM:SS).")
    else:
        as_of_ts = None
    version = q.get("version") or None
    with db.reader() as con:
        if not db.rows("SELECT csn FROM encounter WHERE csn = ?", [csn], con=con):
            return _error(404, f"No encounter {csn}.")
        if version and not rules.get_version(version, con):
            return _error(404, f"No version {version}.")
        key = (csn, str(as_of_ts), mode, version, _signature(csn, con))
        body = _CACHE.get(key)
        if body is None:
            body = _compute(csn, con, as_of=as_of_ts, mode=mode, version=version)
            _CACHE[key] = body
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
        else:
            _CACHE.move_to_end(key)
        body = _live(json.loads(json.dumps(body)), csn, con)
    body["served"] = {"source": "replay", "at": db.now(),
                      "query": {"as_of": as_of_ts, "mode": mode, "version": version}}
    return _json(body)


def demo_findings(req: Request) -> JSONResponse:
    """GET /api/findings?scope=demo[&patient=Z...][&finding=f-...]: the demo patients' findings (DEMO.md), the same rows
    as p360_coding_finding in the Patient 360 export, with JSON fields as JSON. Each row also names its claim
    (claim_id, a hospital finding's facility claim too, null for a question or another record's fix), the draft it was
    accepted onto (claim_link {claim_id, version, mode, status}, or null) and its episode's span (episode_start,
    episode_end)."""
    from ccc.reconcile import demo  # noqa: PLC0415

    q = req.query_params
    if (q.get("scope") or "demo") != "demo":
        return _error(400, "scope is demo.")
    with db.reader() as con:
        body = demo.findings(con)
    rows = body["findings"]
    if q.get("patient"):
        rows = [f for f in rows if f["pat_id"] == q["patient"]]
    if q.get("finding"):
        rows = [f for f in rows if f["finding_id"] == q["finding"]]
    body["findings"] = rows
    body["counts"] = {"open": sum(1 for f in rows if f["is_open"]),
                      "critical": sum(1 for f in rows if f["is_open"] and f["critical"])}
    body["tags"] = ["Simulated"]
    return _json(body)


routes = [
    Route("/api/encounter/{csn}", get_encounter),
    Route("/api/encounter/{csn}/replay", replay),
    Route("/api/findings", demo_findings),
]
