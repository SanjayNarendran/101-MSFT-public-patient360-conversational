"""The accuracy lab: rules only, LLM only, the hybrid, the current final codes and threshold-only coding scored side
by side on the frozen synthetic challenge set, labeled "Synthetic challenge set: detection of planted errors", with
published results from real charts beside them.

    from ccc import evaluate
    res = evaluate.run_lab(con)            # path A and the LLM-only baseline from the cache, every method, scores
    evaluate.save(res, con)                # the eval_* tables (schema.sql)
    evaluate.summary()                     # GET /api/accuracy
    evaluate.detail("ch-001")              # GET /api/accuracy/cases/{case_id}

Build: .venv/bin/python apps/coding/build/build_reader.py
"""
from __future__ import annotations

from .cases import verify_frozen
from .detail import detail
from .run import LABEL, run_lab
from .store import save, summary

__all__ = ["LABEL", "detail", "run_lab", "save", "summary", "verify_frozen"]
