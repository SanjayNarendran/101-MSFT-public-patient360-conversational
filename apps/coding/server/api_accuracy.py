"""Accuracy lab API (owner E3). Every payload is labeled "Synthetic challenge set: detection of planted errors".

    GET /api/accuracy
        The latest run: label and run facts (model, as-of time, frozen check, token use, builders, notes), `headline`
        (SPEC 5.2 parts; each number carries value and total with receipts by template split, so
        tools/reconcile_check.py can add them up), the methods,
        `metrics` (the claim after each method's corrections: exact match, DRG match, dollars both ways, invalid and
        unsupported codes, false positives, queries and abstentions, planted errors found) and `code_assignment` (the
        codes each method assigns from the evidence alone) by split (challenge, development, held_out, reference),
        `families` (precision, recall and F1 per code family), `held_out` (development against held-out templates),
        `extraction` (path A against the deterministic readers, scored apart from code assignment), `published`
        (real-chart results with citations), `gallery` (failure examples) and `cases` (one line per case).
    GET /api/accuracy/cases/{case_id}
        One case: the truth, the billed codes, each method's output in both views with what matched and why, path A's
        documents and spans (with which came from the cache), and the extraction scores.

503 with a JSON body when the lab hasn't run yet; 404 for an unknown case.
"""
from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ccc import db

NOT_RUN = {"error": "not_built", "reason": "accuracy_lab_not_run",
           "message": "The accuracy lab hasn't run yet. Run .venv/bin/python apps/coding/build/build_reader.py"}


def _has_tables(con) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'eval_run'").fetchone()[0])


def get_accuracy(_: Request) -> JSONResponse:
    from ccc import evaluate  # noqa: PLC0415

    with db.reader() as con:
        if not _has_tables(con):
            return JSONResponse(NOT_RUN, status_code=503, headers={"Retry-After": "30"})
        out = evaluate.summary(con)
    if out is None:
        return JSONResponse(NOT_RUN, status_code=503, headers={"Retry-After": "30"})
    return JSONResponse(db.jsonable(out))


def get_accuracy_case(req: Request) -> JSONResponse:
    from ccc import evaluate  # noqa: PLC0415

    case_id = req.path_params["case_id"]
    with db.reader() as con:
        if not _has_tables(con):
            return JSONResponse(NOT_RUN, status_code=503, headers={"Retry-After": "30"})
        out = evaluate.detail(case_id, con)
    if out is None:
        return JSONResponse({"error": "not_found", "message": f"No case {case_id} in the latest accuracy-lab run."},
                            status_code=404)
    return JSONResponse(db.jsonable(out))


routes = [
    Route("/api/accuracy", get_accuracy, methods=["GET"]),
    Route("/api/accuracy/cases/{case_id}", get_accuracy_case, methods=["GET"]),
]
