"""Path A: the reader. Verbatim evidence spans from notes and transcripts through the GitHub Copilot SDK, with a
deterministic fallback; never codes. The output contract is in README.md in this folder.

    from ccc import reader
    reader.load_output(csn)                          the encounter's checked output, or None
    reader.spans_for(csn, provider_only=True)        its spans, filtered
    reader.read(encounters, refresh=False)           run path A (cache first) and write the outputs
"""
from __future__ import annotations

from collections.abc import Iterable

from . import cache
from .documents import Doc, Encounter, challenge_cases, from_challenge, from_db, from_reference, reference_encounters
from .llm import CopilotLLM, LLMUnavailable
from .run import build_prompt, read, read_async
from .schema import ASSERTIONS, FORMAT, PROMPT_VERSION, model

__all__ = [
    "ASSERTIONS", "CopilotLLM", "Doc", "Encounter", "FORMAT", "LLMUnavailable", "PROMPT_VERSION", "build_prompt",
    "challenge_cases", "from_challenge", "from_db", "from_reference", "load_output", "model", "read", "read_async",
    "reference_encounters", "spans_for",
]


def load_output(csn: str) -> dict | None:
    """The encounter's path A output (data/llm-cache/reader/encounters/<csn>.json), or None when it hasn't run."""
    return cache.load_encounter(str(csn))


def spans_for(csn: str, *, provider_only: bool = False, assertions: Iterable[str] | None = None,
              kinds: Iterable[str] | None = None) -> list[dict]:
    """The encounter's spans, optionally only signed provider documentation, some assertions or some kinds."""
    out = load_output(csn)
    if not out:
        return []
    want_a = set(assertions) if assertions else None
    want_k = set(kinds) if kinds else None
    return [s for s in out.get("spans", [])
            if (not provider_only or s.get("provider_documentation"))
            and (want_a is None or s.get("assertion") in want_a)
            and (want_k is None or s.get("kind") in want_k)]
