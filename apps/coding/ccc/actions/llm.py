"""Text an LLM drafts for an action (a query's question, an appeal letter), through the GitHub Copilot SDK.

Deterministic templates are the default, so the app and its demo work offline. With CCC_ACTIONS_LLM=1 (or
build_actions.py --llm) a template is sent to the model to be rewritten in plain words, the answer is checked (a query
must still pass validate_query; nothing may add a number or a code that isn't in the facts) and cached in
data/llm-cache/actions/<key>.json, keyed by the input hash and the model. A cached answer is used again without a call
and says so. Whatever the model writes, the receipt records the model and its tokens; when the check fails the template
is used and the receipt says why.

    d = llm.draft("cdi_query_question", facts, template, check=lambda text: violations)
    d.text, d.model, d.tokens, d.cached, d.source ('template', 'llm', 'llm-cache'), d.note
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from ccc import paths

log = logging.getLogger("ccc.actions.llm")

PROMPT_VERSION = "1"
DEFAULT_MODEL = os.environ.get("CCC_ACTIONS_MODEL", "claude-haiku-5.5")
TIMEOUT = float(os.environ.get("CCC_ACTIONS_LLM_TIMEOUT", "90"))

INSTRUCTIONS = """You rewrite one piece of text for a hospital's coding and documentation team. Keep every fact, date,
time, value and name exactly as given. Add no facts, numbers, codes or diagnoses. Write plain sentences. Never mention
payment, reimbursement, DRGs, risk adjustment or quality measures. Never suggest an answer. Return only the rewritten
text, with no preamble and no quotation marks."""

PURPOSE_GUIDE = {
    "cdi_query_question": "This is the question of a compliant provider query (AHIMA/ACDIS 2026). Keep it neutral and "
                          "open: it asks the provider to clarify, based on clinical judgment, and lists no diagnosis.",
    "appeal_intro": "This is the opening of an appeal letter to a health plan. Two plain sentences; no numbers, "
                    "dates, policy names or clinical details.",
}


@dataclass
class Draft:
    text: str
    model: str | None
    tokens: int | None
    cached: bool
    source: str           # template, llm, llm-cache
    note: str | None = None

    def receipt(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "text"}


def enabled() -> bool:
    return os.environ.get("CCC_ACTIONS_LLM", "0") == "1"


def cache_dir() -> Path:
    return Path(os.environ.get("CCC_LLM_CACHE") or paths.LLM_CACHE) / "actions"


def cache_key(purpose: str, facts: dict, template: str, model: str) -> str:
    raw = json.dumps({"v": PROMPT_VERSION, "purpose": purpose, "facts": facts, "template": template, "model": model},
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def prompt(purpose: str, facts: dict, template: str) -> str:
    return (f"{PURPOSE_GUIDE.get(purpose, '')}\n\nFacts (JSON):\n{json.dumps(facts, default=str, indent=1)}\n\n"
            f"Text to rewrite:\n{template}")


def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,:/]\d+)*", s))


def _sane(text: str, template: str, facts: dict) -> str | None:
    """Why a model's text can't be used, or None."""
    if not text or len(text) > 4 * max(len(template), 200):
        return "empty or far longer than the template"
    allowed = _numbers(template) | _numbers(json.dumps(facts, default=str))
    extra = _numbers(text) - allowed
    if extra:
        return f"numbers not in the facts: {', '.join(sorted(extra)[:5])}"
    if re.search(r"\b[A-Z]\d{2}(\.\d+)?\b", text) and not re.search(r"\b[A-Z]\d{2}(\.\d+)?\b", template):
        return "a code that isn't in the template"
    return None


async def _ask(text: str, model: str) -> tuple[str, int | None, str]:
    from copilot import CopilotClient
    from copilot.session import PermissionHandler
    from copilot.session_events import AssistantMessageData, SessionErrorData, SessionIdleData

    try:
        from copilot.generated.session_events import AssistantUsageData
    except ImportError:  # pragma: no cover - older SDKs
        AssistantUsageData = None  # type: ignore[assignment]

    work = cache_dir().parent / "actions-work"
    work.mkdir(parents=True, exist_ok=True)
    client = CopilotClient()
    await client.start()
    parts: list[str] = []
    tokens = {"in": 0, "out": 0}
    used_model = model
    done = asyncio.Event()
    error: list[str] = []
    try:
        session = await client.create_session(
            model=model, streaming=False, tools=[], available_tools=[],
            on_permission_request=PermissionHandler.approve_all, working_directory=str(work),
            skip_custom_instructions=True, enable_skills=False,
            system_message={"mode": "customize", "sections": {
                "code_change_rules": {"action": "remove"}, "environment_context": {"action": "remove"},
                "guidelines": {"action": "append", "content": "\n" + INSTRUCTIONS}}})
        loop = asyncio.get_running_loop()

        def on(event) -> None:
            nonlocal used_model
            data = event.data
            if isinstance(data, AssistantMessageData) and not getattr(data, "parent_tool_call_id", None):
                parts.append(data.content or "")
            elif AssistantUsageData is not None and isinstance(data, AssistantUsageData):
                tokens["in"] += int(data.input_tokens or 0)
                tokens["out"] += int(getattr(data, "output_tokens", 0) or 0)
                used_model = data.model or used_model
            elif isinstance(data, SessionErrorData):
                error.append(data.message)
                loop.call_soon_threadsafe(done.set)
            elif isinstance(data, SessionIdleData):
                loop.call_soon_threadsafe(done.set)

        session.on(on)
        await session.send(text)
        await asyncio.wait_for(done.wait(), TIMEOUT)
        try:
            await session.disconnect()
        except Exception:  # noqa: BLE001
            pass
    finally:
        await client.stop()
    if error:
        raise RuntimeError(error[0])
    total = (tokens["in"] + tokens["out"]) or None
    return (parts[-1] if parts else "").strip().strip('"').strip(), total, used_model


def draft(purpose: str, facts: dict, template: str, check: Callable[[str], list] | None = None,
          model: str | None = None, call: bool | None = None) -> Draft:
    """The text for `purpose`: the template unless LLM drafting is on; then the cache, then the model (when `call`)."""
    model = model or DEFAULT_MODEL
    if not (enabled() or call):
        return Draft(template, None, None, False, "template")
    key = cache_key(purpose, facts, template, model)
    path = cache_dir() / f"{key}.json"
    if path.exists():
        try:
            hit = json.loads(path.read_text(encoding="utf-8"))
            return Draft(hit["text"], hit.get("model") or model, hit.get("tokens"), True, "llm-cache", hit.get("note"))
        except (OSError, ValueError, KeyError):
            log.warning("unreadable cache entry %s", path)
    if call is False or os.environ.get("CCC_ACTIONS_LLM_OFFLINE") == "1":
        return Draft(template, None, None, False, "template", "No cached model answer; the template was used.")
    started = time.monotonic()
    try:
        text, tokens, used = asyncio.run(_ask(prompt(purpose, facts, template), model))
    except Exception as e:  # noqa: BLE001 - no SDK, no sign-in or no network: the template stands
        log.info("LLM drafting unavailable (%s); using the template", e)
        return Draft(template, None, None, False, "template", f"The model wasn't reachable ({type(e).__name__}).")
    why = _sane(text, template, facts)
    if not why and check:
        problems = check(text)
        if problems:
            why = "it failed the checks: " + "; ".join(p.get("code", str(p)) for p in problems)
    if why:
        return Draft(template, used, tokens, False, "template", f"The model's text was set aside because {why}.")
    entry = {"text": text, "model": used, "tokens": tokens, "purpose": purpose, "prompt_version": PROMPT_VERSION,
             "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "latency_ms": int((time.monotonic() - started) * 1000)}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry, indent=1), encoding="utf-8")
    except OSError:
        log.warning("couldn't write the cache entry %s", path)
    return Draft(text, used, tokens, False, "llm")
