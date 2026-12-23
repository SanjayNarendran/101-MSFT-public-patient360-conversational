"""Path A over a list of encounters: each document goes to the cache, then the model, then (when the model can't be
reached) the deterministic fallback; every answer is checked, and the encounter's output is written to
data/llm-cache/reader/encounters/<csn>.json with which path ran, tokens and latency."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections import Counter
from collections.abc import Callable
from typing import Any

from ccc import db

from . import cache, fallback
from .documents import Doc, Encounter
from .llm import CopilotLLM, LLMUnavailable
from .schema import ANSWER_SCHEMA, FORMAT, INSTRUCTIONS, PROMPT_VERSION, model as default_model, structured
from .verify import check_answer

log = logging.getLogger("ccc.reader")


def _hm(ts: str | None) -> str:
    return (ts or "")[:16].replace("T", " ") or "unknown"


def build_prompt(enc: Encounter, doc: Doc) -> str:
    """What the model is given for one document: the encounter's context and the document text."""
    lines = [f"Encounter (synthetic): setting {enc.setting.replace('_', ' ')}; admitted {_hm(enc.admit_ts)}; "
             f"discharged {_hm(enc.discharge_ts)}."]
    if enc.delivery_ts:
        lines.append(f"Delivery: {_hm(enc.delivery_ts)}" + (f"; labor began {_hm(enc.labor_start_ts)}."
                                                            if enc.labor_start_ts else "."))
    if doc.kind == "note":
        lines.append(f"Document: {(doc.note_kind or 'note').replace('_', ' ')} note \"{doc.title or ''}\"; author "
                     f"{doc.author_title or doc.author_role or 'unknown'}; service time {_hm(doc.service_from)}; "
                     f"status {doc.status or 'unknown'}"
                     + (f", signed {_hm(doc.signed_ts)}." if doc.signed_ts else "."))
        lines += ["Text:", "<<<", doc.text, ">>>"]
    else:
        lines.append(f"Document: ambient transcript \"{doc.title or ''}\", {_hm(doc.ts_start)} to {_hm(doc.ts_end)}. "
                     "Each line is one turn: [turn number] speaker role: words. Copy words from after the colon only.")
        lines += ["<<<", doc.body(), ">>>"]
    return "\n".join(lines)


def _doc_record(doc: Doc, *, path: str, cached: bool, key: str | None, model: str | None, tokens: dict | None,
                latency_ms: int | None, offered: int, kept: int, rejected: list[dict], cleared: int,
                error: str | None, cache_created_ts: str | None = None) -> dict:
    return {**doc.meta(), "path": path, "cached": cached, "cache_key": key, "cache_created_ts": cache_created_ts,
            "model": model, "tokens": tokens or {"input": 0, "output": 0, "cache_read": 0},
            "latency_ms": latency_ms or 0, "spans_offered": offered, "spans_kept": kept, "rejected": rejected,
            "cleared_values": cleared, "error": error}


def _assemble(enc: Encounter, docs: list[dict], spans: list[dict], *, model: str, now: dt.datetime,
              llm_status: str | None) -> dict:
    paths_run = {d["path"] for d in docs}
    path = paths_run.pop() if len(paths_run) == 1 else ("mixed" if paths_run else "none")
    rej = Counter(r["reason"] for d in docs for r in d["rejected"])
    llm_docs = [d for d in docs if d["path"] == "llm"]
    return {
        "format": FORMAT, "csn": enc.csn, "case_id": enc.case_id, "source": enc.source, "simulated": True,
        "path": path, "model": model if llm_docs else None, "prompt_version": PROMPT_VERSION,
        "created_ts": now.isoformat(), "llm_status": llm_status, "setting": enc.setting, "admit_ts": enc.admit_ts,
        "discharge_ts": enc.discharge_ts, "delivery_ts": enc.delivery_ts, "documents": docs, "spans": spans,
        "counts": {"documents": len(docs), "spans": len(spans), "rejected": sum(rej.values()),
                   "rejected_by_reason": dict(rej), "cleared_values": sum(d["cleared_values"] for d in docs),
                   "llm_documents": len(llm_docs), "fallback_documents": len(docs) - len(llm_docs)},
        "tokens": {"input": sum(d["tokens"]["input"] for d in llm_docs if not d["cached"]),
                   "output": sum(d["tokens"]["output"] for d in llm_docs if not d["cached"]),
                   "cache_read": sum(d["tokens"].get("cache_read", 0) for d in llm_docs if not d["cached"]),
                   "calls": sum(1 for d in llm_docs if not d["cached"]),
                   "cached_calls": sum(1 for d in llm_docs if d["cached"]),
                   "input_recorded": sum(d["tokens"]["input"] for d in llm_docs),
                   "output_recorded": sum(d["tokens"]["output"] for d in llm_docs)},
        "latency_ms": sum(d["latency_ms"] for d in llm_docs if not d["cached"]),
    }


async def read_async(encounters: list[Encounter], *, refresh: bool = False, use_llm: bool = True,
                     model: str | None = None, concurrency: int = 4, now: dt.datetime | None = None,
                     llm_factory: Callable[[], Any] | None = None, write: bool = True,
                     progress: Callable[[str], None] | None = None) -> list[dict]:
    """Path A for every encounter. Cached answers are used unless refresh; misses go to the model when use_llm, and
    to the fallback when the model can't be reached or a call fails."""
    model = model or default_model()
    now = now or db.now()
    work: list[tuple[Encounter, Doc, str, str]] = []
    for enc in encounters:
        for doc in enc.documents:
            prompt = build_prompt(enc, doc)
            work.append((enc, doc, prompt, cache.key(prompt, model)))
    answers: dict[str, dict] = {}
    if not refresh:
        for _, _, _, k in work:
            rec = cache.get(k)
            if rec is not None:
                answers[k] = {**rec, "cached": True}
    misses = [w for w in work if w[3] not in answers]
    llm_status = None
    if misses and use_llm:
        factory = llm_factory or (lambda: CopilotLLM(model, concurrency=concurrency))
        try:
            async with factory() as llm:
                async def one(w):
                    enc, doc, prompt, k = w
                    try:
                        a = await llm.ask(prompt, ANSWER_SCHEMA if structured() else None, INSTRUCTIONS)
                    except Exception as e:  # noqa: BLE001 - one failed call falls back for that document only
                        log.warning("reader call failed for %s: %s", doc.doc_id, e)
                        return k, None, f"{type(e).__name__}: {e}"
                    rec = {"model": a.model, "prompt_version": PROMPT_VERSION, "created_ts": db.now().isoformat(),
                           "tokens": a.tokens, "latency_ms": a.latency_ms, "doc_id": doc.doc_id, "csn": enc.csn,
                           "answer": a.content}
                    cache.put(k, rec)
                    if progress:
                        progress(f"{enc.csn} {doc.doc_id}: {len(a.content.get('spans') or [])} spans, "
                                 f"{a.tokens['input']}+{a.tokens['output']} tokens, {a.latency_ms} ms")
                    return k, {**rec, "cached": False}, None

                for k, rec, err in await asyncio.gather(*(one(w) for w in misses)):
                    if rec is not None:
                        answers[k] = rec
                    else:
                        answers[k] = {"error": err}
            llm_status = "ok"
        except LLMUnavailable as e:
            llm_status = f"unavailable: {e}"
    elif misses:
        llm_status = "not used"
    outputs = []
    for enc in encounters:
        docs, spans = [], []
        for doc in enc.documents:
            k = next(w[3] for w in work if w[0] is enc and w[1] is doc)
            rec = answers.get(k)
            if rec and "answer" in rec:
                kept, rejected, cleared = check_answer(rec["answer"], doc, enc, path="llm")
                offered = len((rec["answer"] or {}).get("spans") or [])
                docs.append(_doc_record(doc, path="llm", cached=rec["cached"], key=k, model=rec.get("model"),
                                        tokens=rec.get("tokens"), latency_ms=rec.get("latency_ms"), offered=offered,
                                        kept=len(kept), rejected=rejected, cleared=cleared, error=None,
                                        cache_created_ts=rec.get("created_ts")))
            else:
                kept = fallback.extract_doc(doc, enc)
                err = (rec or {}).get("error") or (llm_status if llm_status and llm_status != "ok" else None)
                docs.append(_doc_record(doc, path="fallback", cached=False, key=k, model=None, tokens=None,
                                        latency_ms=None, offered=len(kept), kept=len(kept), rejected=[], cleared=0,
                                        error=err))
            spans += kept
        out = _assemble(enc, docs, spans, model=model, now=now, llm_status=llm_status)
        if write:
            cache.write_encounter(out)
        outputs.append(out)
    if write and outputs:
        cache.update_index(outputs)
    return outputs


def read(encounters: list[Encounter], **kw) -> list[dict]:
    """read_async() from synchronous code (a build step, a test)."""
    return asyncio.run(read_async(encounters, **kw))
