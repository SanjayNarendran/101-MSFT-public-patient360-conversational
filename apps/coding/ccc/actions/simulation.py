"""What the simulated target systems answer (owner E2). Never the answer key: truth.json and the truth table are for
ccc.evaluate and the tests, and expected.json is only what the tests compare against.

The five reference cases script what the outside systems say in data/cases/<case>/simulation.json (F3's file, read only
here; schema in data/cases/schema/simulation.schema.json):

    {"case_id": "c3-surgery", "actions": [
      {"action_id": "c3-a01", "kind": "replacement_claim", "target_system": "clearinghouse:837P",
       "subject": {"claim_id": "C3-837P-01", ...},
       "attempts": [{"attempt": 1, "sent_ts": "...", "when": {"ref_f8": null, "clm05_3": "7"},
                     "responses": [{"after_s": 28, "ts": "...", "from": "clearinghouse", "system": "...",
                                    "message_type": "999", "status": "accepted", "code": "IK5*A", "message": "...",
                                    "action_state": null}, ...]}]}],
     "claims_after_correction": [...]}

An attempt's responses apply when the action arrives as the attempt's `when` says (each key compared with the action's
payload); anything else gets the connector's default handling. after_s counts seconds from the step before (the first
from the send) at the systems' real pace; the demo pace compresses it. A query reply names the option the provider
picked and the note that documents it (documented_in, with its signed time), a 277CA rejection its X12 codes, an 835
the remittance, a problem list review the clinician's decision.

What the files don't script, and everything in the population, is answered by a generator seeded by the action id, at
rates a department sees (assumptions, labeled Simulated): a provider picks a clinically specific option 72% of the time,
says the condition isn't supported or is expected 12%, clinically undetermined 10% and other 6%; a clinician confirms
85% of problem list proposals; a payer overturns a denial at the finding's own overturn rate (P0's
paths.overturn_rate), else 40%. CCC_SIMULATION_DIR points at another folder of <case>/simulation.json files.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from ccc import paths

QUERY_RATES = (("specific", 0.72), ("negative", 0.12), ("undetermined", 0.10), ("other", 0.06))
CONFIRM_RATE = 0.85
OVERTURN_RATE = 0.40
GENERATED = "Simulated provider (the action's own seed; no answer key)"
SCRIPTED = "Scripted in the case's simulation.json"


def _u(*parts: Any) -> float:
    return int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def _dir() -> Path:
    return Path(os.environ.get("CCC_SIMULATION_DIR") or paths.CASES)


@functools.lru_cache(maxsize=32)
def _load(path: str, stamp: float) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def script(case_id: str | None) -> dict:
    """A reference case's simulation.json ({} when there is none)."""
    if not case_id:
        return {}
    p = _dir() / case_id / "simulation.json"
    try:
        stamp = p.stat().st_mtime
    except OSError:
        return {}
    return _load(str(p), stamp)


def entry(a: dict) -> dict | None:
    """The script for an action: by its id, else (while it is still being drafted) by its kind and the claim it
    replaces."""
    items = script(a.get("case_id")).get("actions") or []
    aid = str(a.get("action_id") or "")
    if aid and not aid.startswith("~"):
        # A named action (a reversal included) has only its own script.
        return next((x for x in items if x.get("action_id") == aid), None)
    claim = (a.get("payload") or {}).get("original_claim_id")
    if claim:
        return next((x for x in items if x.get("kind") in ((a["kind"],) if a.get("kind") else
                                                           ("replacement_claim", "void_claim"))
                     and (x.get("subject") or {}).get("claim_id") == claim), None)
    return None


def _value(a: dict, key: str) -> Any:
    p = a.get("payload") or {}
    if key in p:
        return p[key]
    q = p.get("query") or {}
    if key in q:
        return q[key]
    return a.get(key)


def _same(want: Any, have: Any) -> bool:
    if want is None or have is None or have == "":
        return want is None and have in (None, "")
    w, h = str(want).strip().replace(".", "").upper(), str(have).strip().replace(".", "").upper()
    if w.isdigit() and h.isdigit():
        return w.lstrip("0") == h.lstrip("0")
    return w == h


def matches(when: dict | None, a: dict) -> bool:
    return all(_same(v, _value(a, k)) for k, v in (when or {}).items())


def responses(a: dict, attempt: int | None = None) -> list[dict] | None:
    """The scripted responses to this attempt of the action when it arrives as the attempt's `when` says, else None."""
    e = entry(a)
    if not e:
        return None
    n = int(attempt or a.get("attempts") or 1)
    at = next((x for x in e.get("attempts") or [] if int(x.get("attempt") or 0) == n), None)
    if not at or not matches(at.get("when"), a):
        return None
    return list(at.get("responses") or []) or None


def scale(after_s: Any, pace: str) -> float:
    """Seconds until a scripted response arrives: as scripted at the real pace, 2 to 12 seconds at the demo pace."""
    s = float(after_s or 0)
    if pace == "real":
        return max(s, 1.0)
    return float(min(max(s / 25.0, 2.0), 12.0))


def lifecycle(a: dict) -> list[dict] | None:
    """The script as SPEC 5.2 lifecycle steps (each send, each state a response brings, retrying between attempts),
    for the flight strip's expected sequence."""
    e = entry(a)
    if not e:
        return None
    out: list[dict] = []
    for k, at in enumerate(sorted(e.get("attempts") or [], key=lambda x: int(x.get("attempt") or 0))):
        if k:
            out.append({"state": "retrying", "ts": at.get("sent_ts"), "detail": {"when": at.get("when")}})
        out.append({"state": "submitted", "ts": at.get("sent_ts"), "detail": {"when": at.get("when")}})
        for r in at.get("responses") or []:
            if r.get("action_state"):
                d = {"message": r.get("message"), "code": r.get("code"), "message_type": r.get("message_type")}
                if r.get("x12_codes"):
                    d["x12_codes"] = r["x12_codes"]
                out.append({"state": r["action_state"], "ts": r.get("ts"), "detail": d})
    return out or None


def agent_run_at(case_id: str | None) -> str | None:
    """When the simulated agent drafted for a case: the file's agent_run_at, else the ten minutes before its first
    send."""
    s = script(case_id)
    if s.get("agent_run_at"):
        return s["agent_run_at"]
    sent = sorted(str(at["sent_ts"]) for e in s.get("actions") or [] for at in e.get("attempts") or []
                  if at.get("sent_ts"))
    if not sent:
        return None
    t = dt.datetime.fromisoformat(sent[0])
    return t.replace(minute=t.minute - t.minute % 10, second=0, microsecond=0).isoformat()


def found_at(case_id: str | None, finding_id: str) -> str | None:
    """When the simulated agent found a finding that a later review of the record turned up (a visit recording read
    after the claims went out): the file's found_at {finding_id: ts}, else None (found at its agent run)."""
    return (script(case_id).get("found_at") or {}).get(finding_id)


# --- generated answers ---------------------------------------------------------------------------------------------------
def _kind(option: str) -> str:
    o = option.strip().lower()
    if o.startswith("other"):
        return "other"
    if "undetermined" in o:
        return "undetermined"
    if re.match(r"(not|no|expected)\b", o) or " without " in o or "not clinically" in o or "ruled out" in o:
        return "negative"
    return "specific"


def _words(text: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(w) > 2}


def closest(answer: str, options: list[str]) -> str:
    """The option a scripted reply names: the same label, else the one sharing most of its words."""
    if answer in options or not options:
        return answer
    want = _words(answer)
    best, score = answer, 0.0
    for o in options:
        have = _words(o)
        s = len(want & have) / max(len(want | have), 1)
        if s > score:
            best, score = o, s
    return best if score >= 0.5 else answer


def query_answer(a: dict) -> tuple[str, str]:
    """(the option a simulated provider picks, where it came from) for a query the case files don't script."""
    q = (a.get("payload") or {}).get("query") or {}
    options = [str(o) for o in q.get("options") or []]
    if not options:
        return "Clinically undetermined", GENERATED
    by = {k: [o for o in options if _kind(o) == k] for k, _ in QUERY_RATES}
    u, acc = _u(a.get("action_id"), "answer"), 0.0
    for k, rate in QUERY_RATES:
        acc += rate
        if u <= acc and by.get(k):
            return by[k][0], GENERATED
    return next((by[k][0] for k, _ in QUERY_RATES if by.get(k)), options[0]), GENERATED


def problem_decision(a: dict) -> tuple[bool, str]:
    """(whether the clinician confirms the proposed problem, where the decision came from)."""
    return _u(a.get("action_id"), "problem") < CONFIRM_RATE, GENERATED


def appeal_decision(a: dict, overturn_rate: float | None = None) -> tuple[str, str]:
    """("overturned" or "upheld", where the decision came from)."""
    rate = OVERTURN_RATE if overturn_rate is None else float(overturn_rate)
    return ("overturned" if _u(a.get("action_id"), "appeal") < rate else "upheld"), GENERATED
