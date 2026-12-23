"""Claims API (DEMO.md round 3, "Claim work"), owner E2. Epic, the clearinghouse and the payers are simulated.

GET  /api/claims?pat=<PAT_ID> | csn=<CSN>
     {pat_id, csn, claims: [claim], simulated}: every claim of the patient or encounter, Epic's and the ones made here.
     A claim: {claim_id, version, kind 837I|837P, form UB-04|CMS-1500, csn, har, pat_id, payer_id, payer, status,
     status_label, sent, frequency 1|7|8, frequency_label, type_of_bill (837I) | place_of_service (837P),
     original_claim_id, original_payer_claim_number, payer_claim_number, replaced_by, created_here, mode, base_claim_id,
     statement_from, statement_to, billed, payment {expected, basis, paid, paid_rate}, lines, changes, edits (made here),
     history [{ts, event, text, ...}], version_history, documents {html, x12}, actions, simulated}.
     A line: {code_row_id, kind dx|px|service, seq, code, code_raw, label, poa, modifiers, units, charge, dos, pointers,
     pointer_codes, revenue_code, charge_id, source_ref, change added|removed|changed|null, note, finding_id (the
     finding that changed it), finding_ids and change_kind (the issues still open on its code line), claim_ref}.
GET  /api/claims/{id}[?version=]
POST /api/claims/preview   {pat_id?, csn, record: hospital|professional, add: [code_row_id], apply: [finding_id],
                            claim_id?}
     {mode update|replacement|new, mode_label, target, claim, lines_before, lines_after, changes [{kind, text,
     finding_id, code_row_id, new}], payment {before, after, delta, basis_before, basis, findings_effect, agrees},
     edits [{name, ran, passed, note, rule_id, rules [{rule_id, version, version_id, citation, title, kind}]}],
     blocked [{code_row_id, finding_id, code, reason}], ok, timing [], document {html, x12}, simulated}.
     An issue line's code_row_id in add accepts the findings on it whose change_kind isn't none.
POST /api/claims/save      the same body: {claim, mode, accepted [{finding_id, action_id, status_label}], blocked};
                           409 {error: "blocked"} when nothing in the body can go on a claim
GET  /api/claims/{id}/document?format=html|x12[&version=]   text/html (self-contained) or text/plain X12 837
POST /api/claims/{id}/submit    a draft made here goes out after it is checked again at release: the second review,
                                bill holds, open queries, unsigned notes and a fresh run of every edit. 409
                                {error: "not_ready", message, reasons: [sentence], blockers: [{kind second_review|
                                bill_hold|query|unsigned_note|edit, text, finding_id?, action_id?, edit?}]} when any
                                of them stops it (the sentences carry no internal ids; blockers say what they refer
                                to), {error: "conflict"} when it isn't a draft. The 999, 277CA and 835 follow on the
                                scheduler.
POST /api/claims/{id}/approve   {reviewer, role?}: the second review of a correction that raises the expected payment
                                (status needs_second_review, "Needs second review"), by a Coding supervisor other than
                                the person who saved it; the claim goes back to draft and can be submitted
POST /api/claims/{id}/discard   drops a draft made here (draft or needs_second_review) and puts back what saving it
                                changed
Errors are {error, message}: 400 a bad body, 404 an unknown claim or encounter, 409 as above. Claim changes go out on
/api/stream as `event: claim` {claim_id, version, status, step?, csn, ts}.
"""
from __future__ import annotations

import asyncio
import json

from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from ccc import db
from ccc.actions import claims
from sse import register_job

register_job("claims", claims.tick, 1.0)


def _json(payload, status: int = 200) -> JSONResponse:
    return JSONResponse(db.jsonable(payload), status_code=status)


async def _body(req: Request) -> dict:
    raw = await req.body()
    if not raw:
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _version(req: Request) -> int | None:
    v = req.query_params.get("version")
    return int(v) if v and v.isdigit() else None


async def _call(fn, *args, **kw) -> JSONResponse:
    try:
        return _json(await asyncio.to_thread(fn, *args, **kw))
    except claims.ClaimError as e:
        return _json(e.payload(), e.status)


async def list_claims(req: Request) -> JSONResponse:
    q = req.query_params
    return await _call(claims.list_claims, q.get("pat") or q.get("pat_id"), q.get("csn"))


async def one(req: Request) -> JSONResponse:
    cid = req.path_params["claim_id"]
    c = await asyncio.to_thread(claims.get_claim, cid, _version(req))
    return _json(c) if c else _json({"error": "not_found", "message": f"No claim {cid}."}, 404)


async def preview(req: Request) -> JSONResponse:
    return await _call(claims.preview, await _body(req))


async def save(req: Request) -> JSONResponse:
    body = await _body(req)
    return await _call(claims.save, body, body.get("by"))


async def document(req: Request) -> Response:
    fmt = (req.query_params.get("format") or "html").lower()
    try:
        text = await asyncio.to_thread(claims.document, req.path_params["claim_id"], fmt, _version(req))
    except claims.ClaimError as e:
        return _json(e.payload(), e.status)
    if fmt == "x12":
        return PlainTextResponse(text)
    return Response(text, media_type="text/html; charset=utf-8")


async def submit(req: Request) -> JSONResponse:
    body = await _body(req)
    return await _call(claims.submit, req.path_params["claim_id"], body.get("by"))


async def discard(req: Request) -> JSONResponse:
    body = await _body(req)
    return await _call(claims.discard, req.path_params["claim_id"], body.get("by"))


async def approve(req: Request) -> JSONResponse:
    body = await _body(req)
    return await _call(claims.approve, req.path_params["claim_id"], body.get("reviewer"), body.get("role"))


routes = [
    Route("/api/claims", list_claims),
    Route("/api/claims/preview", preview, methods=["POST"]),
    Route("/api/claims/save", save, methods=["POST"]),
    Route("/api/claims/{claim_id}", one),
    Route("/api/claims/{claim_id}/document", document),
    Route("/api/claims/{claim_id}/submit", submit, methods=["POST"]),
    Route("/api/claims/{claim_id}/discard", discard, methods=["POST"]),
    Route("/api/claims/{claim_id}/approve", approve, methods=["POST"]),
]
