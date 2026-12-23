"""Writes path A's outputs to the reader_doc and reader_span tables (schema.sql), replacing each encounter's rows."""
from __future__ import annotations

import datetime as dt

from ccc import db


def _ts(v):
    try:
        return dt.datetime.fromisoformat(str(v)[:19]) if v else None
    except ValueError:
        return None


def _date(v):
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def doc_rows(out: dict) -> list[dict]:
    return [{"csn": out["csn"], "case_id": out.get("case_id"), "source": out.get("source"), "doc_id": d["doc_id"],
             "kind": d["kind"], "note_id": d.get("note_id"), "transcript_id": d.get("transcript_id"),
             "author_role": d.get("author_role"), "provider_documentation": bool(d.get("provider_documentation")),
             "path": d["path"], "model": d.get("model"), "cached": bool(d.get("cached")),
             "cache_key": d.get("cache_key"), "text_sha256": d.get("text_sha256"),
             "input_tokens": int(d["tokens"].get("input") or 0), "output_tokens": int(d["tokens"].get("output") or 0),
             "cache_read_tokens": int(d["tokens"].get("cache_read") or 0), "latency_ms": int(d.get("latency_ms") or 0),
             "spans_offered": d.get("spans_offered"), "spans_kept": d.get("spans_kept"),
             "rejected": len(d.get("rejected") or []), "rejected_detail": d.get("rejected") or [],
             "cleared_values": d.get("cleared_values") or 0, "error": d.get("error"),
             "created_ts": _ts(out.get("created_ts"))} for d in out["documents"]]


def span_rows(out: dict) -> list[dict]:
    rows = []
    for s in out["spans"]:
        ga = (s.get("pregnancy") or {}).get("gestational_age") or {}
        t = s.get("timing") or {}
        rows.append({
            "span_id": s["span_id"], "csn": out["csn"], "case_id": out.get("case_id"), "doc_id": s["doc_id"],
            "source": s["source"], "note_id": s.get("note_id"), "transcript_id": s.get("transcript_id"),
            "turn": s.get("turn"), "start_char": s["start"], "end_char": s["end"], "text": s["text"],
            "concept": s["concept"], "kind": s["kind"], "assertion": s["assertion"], "episode": t.get("episode"),
            "onset": t.get("onset"), "condition_date": _date(t.get("date")), "documented_ts": _ts(t.get("documented_ts")),
            "acuity": s.get("acuity"), "severity": s.get("severity"), "laterality": s.get("laterality"),
            "site": s.get("site"), "organism": s.get("organism"), "due_to": s.get("due_to") or [],
            "qualifiers": s.get("qualifiers") or [], "index_terms": s.get("index_terms") or [],
            "speaker_role": s.get("speaker_role"), "author_role": s.get("author_role"),
            "provider_documentation": bool(s.get("provider_documentation")),
            "fetus": (s.get("pregnancy") or {}).get("fetus"), "ga_weeks": ga.get("weeks"), "ga_days": ga.get("days"),
            "section": s.get("section"), "path": s.get("path"),
            "model": out.get("model") if s.get("path") == "llm" else None, "created_ts": _ts(out.get("created_ts"))})
    return rows


def save(outputs: list[dict], con=None) -> dict:
    """Replace the rows of these encounters. Returns row counts."""
    csns = [o["csn"] for o in outputs]
    docs = [r for o in outputs for r in doc_rows(o)]
    spans = [r for o in outputs for r in span_rows(o)]
    with db.use(con, write=True) as c:
        if csns:
            c.execute("DELETE FROM reader_doc WHERE csn IN (SELECT unnest(?))", [csns])
            c.execute("DELETE FROM reader_span WHERE csn IN (SELECT unnest(?))", [csns])
        db.insert("reader_doc", docs, con=c)
        db.insert("reader_span", spans, con=c)
    return {"documents": len(docs), "spans": len(spans)}
