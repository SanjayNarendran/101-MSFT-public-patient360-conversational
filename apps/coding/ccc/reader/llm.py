"""Model calls through the GitHub Copilot SDK, for path A and the accuracy lab's LLM-only baseline.

One client serves a batch; every call gets a fresh session with no tools. The system message keeps the SDK's safety
section, drops the sections about tools, code changes and the environment (none apply to a session without tools),
and puts the task's instructions in place of the general guidelines, which keeps each call near 3,000 input tokens.
A JSON schema can be sent for the SDK's structured-output mode; callers check every answer either way. Token use
(input, output, cache read) is read from the session's usage events, and latency is timed around the call. `LLMUnavailable` means the SDK isn't installed, didn't start, or no
account is signed in; callers fall back to the deterministic path and say so.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from ccc import paths

log = logging.getLogger("ccc.reader.llm")


class LLMUnavailable(Exception):
    """The Copilot SDK isn't installed, can't start, or no account is signed in."""


@dataclass
class Answer:
    content: dict
    model: str
    tokens: dict = field(default_factory=lambda: {"input": 0, "output": 0, "cache_read": 0})
    latency_ms: int = 0


class CopilotLLM:
    """`async with CopilotLLM(model) as llm: answer = await llm.ask(prompt, schema, instructions)`."""

    def __init__(self, model: str, *, timeout: float = 300.0, concurrency: int = 4):
        self.model, self.timeout = model, timeout
        self.client = None
        self._sem = asyncio.Semaphore(max(1, concurrency))

    async def __aenter__(self) -> "CopilotLLM":
        try:
            from copilot import CopilotClient  # noqa: PLC0415
        except ImportError as e:
            raise LLMUnavailable(f"the GitHub Copilot SDK isn't installed ({e})") from e
        try:
            self.client = CopilotClient()
            await self.client.start()
            auth = await self.client.get_auth_status()
        except Exception as e:  # noqa: BLE001
            await self._stop()
            raise LLMUnavailable(f"the Copilot SDK didn't start ({type(e).__name__}: {e})") from e
        if not getattr(auth, "isAuthenticated", False):
            await self._stop()
            raise LLMUnavailable("no GitHub account is signed in to Copilot on this computer")
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stop()

    async def _stop(self) -> None:
        if self.client is not None:
            try:
                await self.client.stop()
            except Exception:  # noqa: BLE001
                pass
            self.client = None

    async def ask(self, prompt: str, schema: dict | None, instructions: str) -> Answer:
        from copilot.session import PermissionHandler  # noqa: PLC0415
        from copilot.session_events import AssistantUsageData  # noqa: PLC0415

        work = paths.GENERATED / "copilot-reader"
        work.mkdir(parents=True, exist_ok=True)
        async with self._sem:
            session = await self.client.create_session(
                model=self.model, on_permission_request=PermissionHandler.approve_all, available_tools=[],
                working_directory=str(work), skip_custom_instructions=True, enable_skills=False,
                system_message=system_message(instructions))
            tokens = {"input": 0, "output": 0, "cache_read": 0}

            def on_event(event: Any) -> None:
                data = getattr(event, "data", None)
                if isinstance(data, AssistantUsageData):
                    tokens["input"] += int(data.input_tokens or 0)
                    tokens["output"] += int(data.output_tokens or 0)
                    tokens["cache_read"] += int(data.cache_read_tokens or 0)

            unsubscribe = session.on(on_event)
            t0 = time.perf_counter()
            try:
                kw = {"response_schema": schema} if schema else {}
                event = await session.send_and_wait(prompt, timeout=self.timeout, **kw)
                latency = int((time.perf_counter() - t0) * 1000)
                content = getattr(getattr(event, "data", None), "content", None) if event else None
                if not content:
                    raise ValueError("the model returned no answer")
                await asyncio.sleep(0.05)  # let a trailing usage event land
                return Answer(content=_parse(content), model=self.model, tokens=dict(tokens), latency_ms=latency)
            finally:
                try:
                    unsubscribe()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    await session.disconnect()
                except Exception:  # noqa: BLE001
                    pass


LEAN_SECTIONS = ("identity", "tool_efficiency", "environment_context", "code_change_rules", "tool_instructions",
                 "custom_instructions", "last_instructions", "runtime_instructions")


def system_message(instructions: str) -> dict:
    """The SDK's system prompt with only its safety section kept and the task's instructions as the guidelines."""
    sections = {k: {"action": "remove"} for k in LEAN_SECTIONS}
    sections["guidelines"] = {"action": "replace", "content": instructions}
    return {"mode": "customize", "sections": sections}


def _parse(content: str) -> dict:
    """The JSON object in the answer (a schema-bound answer is plain JSON; a stray code fence is tolerated)."""
    s = content.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        s = s.rsplit("```", 1)[0]
    if not s.startswith("{") and "{" in s:
        s = s[s.index("{"):]
    obj, _ = json.JSONDecoder().raw_decode(s)  # the first JSON object; a note the model adds after it is ignored
    if not isinstance(obj, dict):
        raise ValueError("the answer wasn't a JSON object")
    return obj
