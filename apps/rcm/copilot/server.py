"""Revenue cycle dashboard + GitHub Copilot SDK server, and the shared Copilot relay for the Fabric apps.

Local (default):
    .venv/bin/python apps/rcm/copilot/server.py
    Serves the revenue cycle dashboard and its chat API on http://127.0.0.1:8773 with local Copilot CLI sign-ins.

Relay (RELAY=1, a dedicated Azure Container App behind the Fabric apps healthcare-dqm and healthcare-rcm):
    Serves only the chat APIs to ALLOWED_ORIGIN (comma-separated). One process hosts two apps ("packs"):
      /api/*      the Digital Quality Measures app, unchanged (rules and tools loaded from apps/dqm/copilot)
      /rcm/api/*  the revenue cycle app
    Every call carries an HMAC-signed X-Chat-Ticket issued by the app's own `chatTicket` Rayfin Function (both apps share
    CHAT_TICKET_KEY). Each viewer signs in to GitHub once in a popup (/auth/github/*, shared by both apps) so questions run on
    their own Copilot plan. All tools run in-process against the bundled DuckDB files (read-only).
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import html
import importlib.util
import json
import logging
import os
import re
import secrets
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

import httpx
import uvicorn
from copilot import CopilotClient
from copilot.generated.rpc import AccountLoginRequest, ModelsListRequest
from copilot.generated.session_events import AssistantReasoningData, AssistantReasoningDeltaData, AssistantStreamingDeltaData
from copilot.session import PermissionHandler
from copilot.session_events import (AssistantMessageData, AssistantMessageDeltaData, SessionErrorData, SessionIdleData,
                                     ToolExecutionCompleteData, ToolExecutionStartData)
from copilot.tools import Tool, ToolInvocation, ToolResult
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

HERE = Path(__file__).resolve().parent
RCM_ROOT = HERE.parent
DQM_COPILOT = Path(os.environ.get("DQM_COPILOT_DIR") or (RCM_ROOT.parent / "dqm" / "copilot"))

RELAY = os.environ.get("RELAY") == "1"
CHAT_ENABLED = RELAY or os.environ.get("NO_CHAT") != "1"
PORT = int(os.environ.get("PORT") or os.environ.get("RCM_PORT", 8080 if RELAY else 8773))
KEEPALIVE = 15
CHAT_IDLE = 45 * 60
WORK_DIR = Path(os.environ.get("COPILOT_WORK_DIR") or RCM_ROOT / "data" / "runtime")
COOKIE = "rcm_account"
SOURCE = {"user": "Copilot CLI", "gh-cli": "GitHub CLI", "token": "Pasted token"}
TICKET_KEY = os.environ.get("CHAT_TICKET_KEY", "").encode()
CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "")
ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGIN", "").split(",") if o.strip()]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass
class Pack:
    key: str
    rules: object
    tools: object
    default_model: str
    default_effort: str
    TOOLS: list = field(default_factory=list)


PACKS: dict[str, Pack] = {
    "rcm": Pack("rcm", _load("rcm_rules", HERE / "rules.py"), _load("rcm_tools", HERE / "tools.py"),
                os.environ.get("RCM_MODEL", "claude-opus-5.5"), os.environ.get("RCM_EFFORT", "high")),
}
if RELAY and (DQM_COPILOT / "tools.py").exists():
    PACKS["dqm"] = Pack("dqm", _load("dqm_rules", DQM_COPILOT / "rules.py"), _load("dqm_tools", DQM_COPILOT / "tools.py"),
                        os.environ.get("DQM_MODEL", "claude-opus-5.5"), os.environ.get("DQM_EFFORT", "high"))

explore_api = _load("rcm_explore_api", HERE / "explore_api.py")
client: CopilotClient | None = None
pasted: dict[str, dict] = {}


@dataclass
class Chat:
    owner: str
    surface: str
    model: str
    effort: str | None
    pack: str = "rcm"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    session: object = None
    queue: asyncio.Queue | None = None
    loop: asyncio.AbstractEventLoop | None = None
    last_ping: float = 0.0
    used: float = field(default_factory=time.time)
    busy: bool = False
    seed: str = ""

    def emit(self, event: dict) -> None:
        if self.queue:
            self.queue.put_nowait(event)


chats: dict[str, Chat] = {}
by_session: dict[str, Chat] = {}


def dqm_figure(args: dict) -> dict:
    """The DQM app's figure payload, unchanged from apps/dqm/copilot/server.py."""
    return {
        "id": uuid.uuid4().hex[:8], "kind": args.get("kind", "bar"), "title": args.get("title", "Figure"), "subtitle": args.get("subtitle", ""),
        "rows": args.get("rows") or [], "label_field": args.get("label_field"), "value_field": args.get("value_field"),
        "from_field": args.get("from_field"), "to_field": args.get("to_field"), "ref_line": args.get("ref_line"), "ref_label": args.get("ref_label"),
        "direction": args.get("direction") or "higher", "unit": args.get("unit") if args.get("unit") is not None else "%",
    }


async def run_tool(inv: ToolInvocation) -> ToolResult:
    chat = by_session.get(inv.session_id)
    pack = PACKS.get(chat.pack) if chat else None
    spec = pack.tools.TOOL_BY_NAME.get(inv.tool_name) if pack else None
    args = dict(inv.arguments or {})
    if not chat or not spec:
        return ToolResult(text_result_for_llm="This conversation is closed.", result_type="failure")
    if spec["kind"] == "display":
        if hasattr(pack.tools, "display"):
            event, text = await asyncio.to_thread(pack.tools.display, inv.tool_name, args)
            event = {**event, "eid": uuid.uuid4().hex[:8]}
            if event.get("type") != "note":
                chat.emit({"type": "visual", "visual": event})
            return ToolResult(text_result_for_llm=text, result_type="success")
        fig = dqm_figure(args)
        chat.emit({"type": "figure", "figure": fig})
        return ToolResult(text_result_for_llm=f"Figure '{fig['title']}' rendered inline ({len(fig['rows'])} rows). Follow with a concise 2–4 sentence reading.",
                          result_type="success")
    result = await asyncio.to_thread(pack.tools.execute_data_tool, inv.tool_name, args)
    text = json.dumps(result, default=str)
    if not result.get("ok"):
        return ToolResult(text_result_for_llm=text, result_type="failure")
    return ToolResult(text_result_for_llm=text[:80_000], result_type="success")


for _p in PACKS.values():
    _p.TOOLS = [Tool(name=t["name"], description=t["description"], parameters=t["parameters"], handler=run_tool, skip_permission=True)
                for t in _p.tools.TOOL_SPECS]


def _clip(s: str, lim: int = 3000) -> str:
    return s if len(s) <= lim else s[:lim] + "\n…"


def forward(chat: Chat, event) -> None:
    match event.data:
        case AssistantMessageDeltaData() as d if not d.parent_tool_call_id:
            chat.emit({"type": "delta", "id": d.message_id, "text": d.delta_content})
        case AssistantMessageData() as d if not d.parent_tool_call_id:
            chat.emit({"type": "message", "id": d.message_id, "text": d.content})
        case AssistantReasoningDeltaData() as d:
            if d.delta_content:
                chat.emit({"type": "reasoning", "id": d.reasoning_id, "text": d.delta_content})
        case AssistantReasoningData() as d:
            chat.emit({"type": "reasoning_done", "id": d.reasoning_id, "text": d.content or ""})
        case AssistantStreamingDeltaData():
            now = time.monotonic()
            if now - chat.last_ping >= 1.0:
                chat.last_ping = now
                chat.emit({"type": "thinking"})
        case ToolExecutionStartData() as d:
            args = d.arguments if isinstance(d.arguments, dict) else {}
            label = args.get("purpose") or args.get("title") or args.get("finding_id") or args.get("account_id") or args.get("measure_id") or args.get("payer") or args.get("query") or ""
            chat.emit({"type": "tool", "id": d.tool_call_id, "name": d.tool_name, "label": str(label), "args": _clip(json.dumps(args, indent=2, default=str), 2500)})
        case ToolExecutionCompleteData() as d:
            res_text = getattr(d.result, "content", None) or ""
            chat.emit({"type": "tool_done", "id": d.tool_call_id, "ok": d.success, "error": d.error.message if d.error else None, "result": _clip(res_text, 2500)})
        case SessionErrorData() as d:
            chat.emit({"type": "error", "text": d.message})
        case SessionIdleData():
            chat.emit({"type": "done"})


async def new_chat(owner: str, pack: Pack, surface: str, model: str, effort: str | None, auth: dict, resume: dict | None = None) -> Chat:
    chat = Chat(owner, surface, model, effort, pack=pack.key, loop=asyncio.get_running_loop())
    config = dict(
        model=model, reasoning_effort=effort, streaming=True, tools=pack.TOOLS, available_tools=[f"custom:{t.name}" for t in pack.TOOLS],
        on_permission_request=PermissionHandler.approve_all, working_directory=str(WORK_DIR), skip_custom_instructions=True, enable_skills=False,
        system_message={"mode": "customize", "sections": {"code_change_rules": {"action": "remove"}, "environment_context": {"action": "remove"},
                                                          "guidelines": {"action": "append", "content": "\n" + pack.rules.instructions(surface)}}},
        **auth,
    )
    sid = str((resume or {}).get("session_id") or "")
    if sid:
        sdk_log = logging.getLogger("copilot")
        level, sdk_log.level = sdk_log.level, logging.CRITICAL
        try:
            chat.session = await client.resume_session(sid, **config)
        except Exception:  # noqa: BLE001
            chat.session = None
        finally:
            sdk_log.level = level
    if chat.session is None:
        chat.session = await client.create_session(**config)
        chat.seed = str((resume or {}).get("transcript") or "")[-12000:] if resume else ""
    chat.session.on(lambda e: chat.loop.call_soon_threadsafe(forward, chat, e))
    chats[chat.id] = chat
    by_session[chat.session.session_id] = chat
    return chat


async def close_chat(chat: Chat) -> None:
    chats.pop(chat.id, None)
    by_session.pop(getattr(chat.session, "session_id", ""), None)
    with contextlib.suppress(Exception):
        await chat.session.disconnect()


# --- Auth: local Copilot sign-ins vs. relay HMAC tickets + per-user GitHub OAuth -----------------------------------------
def account_entry(id_, info, token, source):
    cu = info.get("copilotUser") or {}
    return {"id": id_, "login": info.get("login") or cu.get("login"), "host": info.get("host") or "https://github.com",
            "source": SOURCE.get(source, source), "plan": cu.get("copilot_plan"), "token": token}


async def local_accounts():
    out = {}
    for u in await client.rpc.account.get_all_users():
        info = u.get("authInfo") or {}
        a = account_entry(u.get("selectionId"), info, u.get("token") or info.get("token"), info.get("type"))
        if a["id"] and a["token"] and a["login"]:
            out.setdefault((a["host"], a["login"].lower()), a)
    return [*out.values(), *pasted.values()]


async def active_account(req: Request):
    accs = await local_accounts()
    cid = req.cookies.get(COOKIE)
    if cid:
        found = next((a for a in accs if a["id"] == cid), None)
        if found:
            return found
    return accs[0] if len(accs) == 1 else None


def public_acc(a: dict) -> dict:
    return {k: v for k, v in a.items() if k != "token"}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def verify_ticket(raw: str | None) -> dict | None:
    if not raw or not TICKET_KEY or raw.count(".") != 1:
        return None
    body, sig = raw.split(".")
    if not hmac.compare_digest(sig, _b64(hmac.new(TICKET_KEY, body.encode(), hashlib.sha256).digest())):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    now = time.time()
    if not isinstance(data, dict) or not (now < float(data.get("exp", 0)) <= now + 3700):
        return None
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(data.get("oid", ""))):
        return None
    return data


@dataclass
class GitHubUser:
    login: str
    token: str
    refresh_token: str | None
    expires_at: float | None
    refresh_expires_at: float | None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


github_users: dict[str, GitHubUser] = {}
oauth_pending: dict[str, dict] = {}


def _expiry(payload: dict, key: str) -> float | None:
    return time.time() + int(payload[key]) if payload.get(key) else None


async def github_user(oid: str) -> GitHubUser | None:
    user = github_users.get(oid)
    if not user or not user.expires_at or user.expires_at - 300 > time.time():
        return user
    async with user.lock:
        if user.expires_at and user.expires_at - 300 > time.time():
            return user
        if not user.refresh_token or (user.refresh_expires_at and user.refresh_expires_at < time.time()):
            github_users.pop(oid, None)
            return None
        async with httpx.AsyncClient(timeout=30) as http:
            r = await http.post("https://github.com/login/oauth/access_token", headers={"Accept": "application/json"},
                                data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "refresh_token", "refresh_token": user.refresh_token})
        payload = r.json() if r.status_code == 200 else {}
        if "access_token" not in payload:
            github_users.pop(oid, None)
            return None
        user.token = payload["access_token"]
        user.refresh_token = payload.get("refresh_token", user.refresh_token)
        user.expires_at = _expiry(payload, "expires_in")
        user.refresh_expires_at = _expiry(payload, "refresh_token_expires_in") or user.refresh_expires_at
        return user


def token_provider(oid: str):
    async def provide(_args):
        user = await github_user(oid)
        if not user:
            return {"kind": "cancelled"}
        return {"kind": "token", "accessToken": user.token, "expiresIn": max(60, int((user.expires_at or time.time() + 8 * 3600) - time.time()))}
    return provide


@dataclass
class Who:
    owner: str
    auth: dict
    models: object
    login: str


def fail(text: str, status: int, code: str | None = None) -> JSONResponse:
    return JSONResponse({"error": text, **({"code": code} if code else {})}, status_code=status)


async def who(req: Request) -> Who | JSONResponse:
    if RELAY:
        ticket = verify_ticket(req.headers.get("x-chat-ticket"))
        if not ticket:
            return fail("Chat ticket is missing or expired; reload the page.", 401, "ticket")
        user = await github_user(ticket["oid"])
        if not user:
            return fail("Sign in to GitHub first.", 401, "github")
        return Who(ticket["oid"], {"github_token_provider": token_provider(ticket["oid"])}, ModelsListRequest(git_hub_token=user.token), user.login)
    acc = await active_account(req)
    if not acc:
        return fail("Choose a signed-in GitHub account first.", 401, "account")
    pick = ModelsListRequest(git_hub_token=acc["token"]) if acc["id"].startswith("pasted-") else ModelsListRequest(selection_id=acc["id"])
    return Who(acc["id"], {"github_token": acc["token"]}, pick, acc["login"])


# --- API routes (one set per pack) ---------------------------------------------------------------------------------------
async def api_health(_):
    dbs = {k: bool(getattr(p.tools, "DB_PATH", Path("x")).exists()) for k, p in PACKS.items()}
    return JSONResponse({"ok": True, "mode": "relay" if RELAY else "local", "db": all(dbs.values()),
                         "apps": dbs, "chat": CHAT_ENABLED, "chats": len(chats)})


async def api_me(req: Request):
    if RELAY:
        ticket = verify_ticket(req.headers.get("x-chat-ticket"))
        if not ticket:
            return fail("Chat ticket is missing or expired; reload the page.", 401, "ticket")
        user = await github_user(ticket["oid"])
        return JSONResponse({"mode": "relay", "user": ticket.get("upn"), "github": {"login": user.login} if user else None})
    accs = await local_accounts()
    cur = await active_account(req)
    resp = JSONResponse({"mode": "local", "accounts": [public_acc(a) for a in accs], "github": {"login": cur["login"], "id": cur["id"]} if cur else None})
    if cur and not req.cookies.get(COOKIE):
        resp.set_cookie(COOKIE, cur["id"], max_age=30 * 86400, httponly=True, samesite="strict")
    return resp


async def api_signin(req: Request):
    if RELAY:
        return fail("Not available in relay mode.", 404)
    body = await req.json()
    a = next((x for x in await local_accounts() if x["id"] == body.get("id")), None)
    if not a:
        return fail("Account not found.", 404)
    resp = JSONResponse({"ok": True, "login": a["login"]})
    resp.set_cookie(COOKIE, a["id"], max_age=30 * 86400, httponly=True, samesite="strict")
    return resp


async def api_add_account(req: Request):
    if RELAY:
        return fail("Not available in relay mode.", 404)
    body = await req.json()
    token, remember = (body.get("token") or "").strip(), bool(body.get("remember"))
    if not token:
        return fail("Paste a GitHub token.", 400)
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.get("https://api.github.com/user", headers={"Authorization": f"Bearer {token}"})
        if r.status_code != 200:
            return fail("GitHub rejected that token.", 400)
        login = r.json()["login"]
        await client.rpc.models.list(ModelsListRequest(git_hub_token=token))
    except Exception as e:  # noqa: BLE001
        return fail(f"Token cannot access Copilot: {e}", 400)
    a = None
    if remember:
        await client.rpc.account.login(AccountLoginRequest(host="https://github.com", token=token, login=login))
        a = next((x for x in await local_accounts() if x["token"] == token), None)
    if a is None:
        a = account_entry("pasted-" + uuid.uuid4().hex, {"login": login}, token, "token")
        pasted[a["id"]] = a
    resp = JSONResponse({"ok": True, "login": login})
    resp.set_cookie(COOKIE, a["id"], max_age=30 * 86400, httponly=True, samesite="strict")
    return resp


async def api_signout(req: Request):
    if RELAY:
        ticket = verify_ticket(req.headers.get("x-chat-ticket"))
        if not ticket:
            return fail("Chat ticket is missing or expired.", 401, "ticket")
        github_users.pop(ticket["oid"], None)
        owner = ticket["oid"]
    else:
        owner = req.cookies.get(COOKIE)
    for c in [x for x in chats.values() if x.owner == owner]:
        await close_chat(c)
    resp = JSONResponse({"ok": True})
    if not RELAY:
        resp.delete_cookie(COOKIE)
    return resp


def make_models(pack: Pack):
    async def api_models(req: Request):
        caller = await who(req)
        if isinstance(caller, JSONResponse):
            return caller
        seen, out = set(), []
        for m in (await client.rpc.models.list(caller.models)).models:
            if m.id not in seen:
                seen.add(m.id)
                out.append({"id": m.id, "name": m.name, "efforts": m.supported_reasoning_efforts or [], "default_effort": m.default_reasoning_effort})
        default = pack.default_model if pack.default_model in seen else next((m["id"] for m in out if "opus" in m["id"] or "sonnet" in m["id"]), out[0]["id"] if out else None)
        return JSONResponse({"models": out, "default": default, "default_effort": pack.default_effort, "login": caller.login})
    return api_models


def make_chat(pack: Pack):
    async def api_chat(req: Request):
        caller = await who(req)
        if isinstance(caller, JSONResponse):
            return caller
        body = await req.json()
        prompt = (body.get("message") or "").strip()
        if not prompt:
            return fail("Ask a question.", 400)
        surface = "panel" if body.get("surface") == "panel" else "ask"
        model = body.get("model") or pack.default_model
        effort = body.get("effort") or None
        context = str(body.get("context") or "").strip()[:4000]
        full_prompt = f"[Context from dashboard]\n{context}\n\n{prompt}" if context else prompt
        chat = chats.get(body.get("chat_id") or "")
        if chat and (chat.owner != caller.owner or chat.pack != pack.key):
            chat = None
        if chat and chat.busy:
            return fail("Copilot is still answering; stop it first.", 409)

        async def stream():
            nonlocal chat
            finished = False
            try:
                resume = body.get("resume") if isinstance(body.get("resume"), dict) else None
                if chat is None or (chat.model, chat.effort) != (model, effort):
                    if chat:
                        await close_chat(chat)
                    chat = await new_chat(caller.owner, pack, surface, model, effort, caller.auth, resume)
                chat.surface = surface
                chat.queue, chat.used, chat.busy = asyncio.Queue(), time.time(), True
                yield json.dumps({"type": "chat", "chat_id": chat.id, "session_id": chat.session.session_id, "model": model, "effort": effort}) + "\n"
                send = full_prompt
                if chat.seed:
                    send = f"(Previous saved conversation transcript:)\n{chat.seed}\n\n(Continuing conversation:)\n{full_prompt}"
                    chat.seed = ""
                await chat.session.send(send)
                while True:
                    try:
                        ev = await asyncio.wait_for(chat.queue.get(), KEEPALIVE)
                    except asyncio.TimeoutError:
                        yield '{"type":"ping"}\n'
                        continue
                    yield json.dumps(ev, default=str) + "\n"
                    if ev["type"] in ("done", "error"):
                        finished = True
                        break
            except Exception as e:  # noqa: BLE001
                finished = True
                yield json.dumps({"type": "error", "text": f"{type(e).__name__}: {e}"}) + "\n"
            finally:
                if chat:
                    chat.used, chat.busy = time.time(), False
                    if not finished:
                        with contextlib.suppress(Exception):
                            await chat.session.abort()

        return StreamingResponse(stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    return api_chat


async def api_stop(req: Request):
    caller = await who(req)
    if isinstance(caller, JSONResponse):
        return caller
    body = await req.json()
    chat = chats.get(body.get("chat_id") or "")
    if chat and chat.owner == caller.owner:
        with contextlib.suppress(Exception):
            await chat.session.abort()
        chat.emit({"type": "done", "aborted": True})
    return JSONResponse({"ok": True})


# --- Relay: GitHub OAuth popup flow (shared by both apps) --------------------------------------------------------------
def public_url(req: Request) -> str:
    return PUBLIC_URL or str(req.base_url).rstrip("/")


def allowed_origin(origin: str | None) -> str | None:
    origin = (origin or "").rstrip("/")
    return origin if origin in ORIGINS else (ORIGINS[0] if ORIGINS else None)


async def auth_start(req: Request):
    ticket = verify_ticket(req.query_params.get("ticket"))
    if not ticket:
        return popup_page("This sign-in link has expired. Close this window and click Sign in with GitHub again.")
    state = secrets.token_urlsafe(24)
    oauth_pending[state] = {"oid": ticket["oid"], "origin": allowed_origin(req.query_params.get("origin")), "at": time.time()}
    query = urlencode({"client_id": CLIENT_ID, "redirect_uri": f"{public_url(req)}/auth/github/callback", "state": state, "scope": "read:user",
                       "allow_signup": "false", "prompt": "select_account"})
    return RedirectResponse(f"https://github.com/login/oauth/authorize?{query}", status_code=302)


async def auth_callback(req: Request):
    started = oauth_pending.pop(req.query_params.get("state", ""), None)
    if not started or time.time() - started["at"] > 600:
        return popup_page("This sign-in has expired. Close this window and try again.")
    if req.query_params.get("error"):
        return popup_page(f"GitHub sign-in was cancelled ({req.query_params['error']}).", origin=started["origin"])
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post("https://github.com/login/oauth/access_token", headers={"Accept": "application/json"},
                            data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": req.query_params.get("code", ""),
                                  "redirect_uri": f"{public_url(req)}/auth/github/callback"})
        payload = r.json() if r.status_code == 200 else {}
        if "access_token" not in payload:
            return popup_page(f"GitHub didn't issue a token ({payload.get('error_description') or r.status_code}).", origin=started["origin"])
        me = await http.get("https://api.github.com/user", headers={"Authorization": f"Bearer {payload['access_token']}", "Accept": "application/vnd.github+json"})
    login = me.json().get("login", "?") if me.status_code == 200 else "?"
    github_users[started["oid"]] = GitHubUser(login, payload["access_token"], payload.get("refresh_token"), _expiry(payload, "expires_in"),
                                              _expiry(payload, "refresh_token_expires_in"))
    return popup_page(f"Signed in to GitHub as {login}. You can close this window.", ok=True, origin=started["origin"], login=login)


def popup_page(text: str, ok: bool = False, origin: str | None = None, login: str | None = None) -> HTMLResponse:
    # "dqm-github" is the message type both apps listen for
    message = json.dumps({"type": "dqm-github", "ok": ok, "login": login})
    script = (f"<script>try{{window.opener&&window.opener.postMessage({message},{json.dumps(origin)});}}catch(e){{}}"
              f"{'setTimeout(function(){window.close()},600);' if ok else ''}</script>") if origin else ""
    return HTMLResponse("<!doctype html><meta charset=utf-8><title>GitHub sign-in</title>"
                        "<body style=\"font:15px/1.5 system-ui,sans-serif;color:#141413;background:#FAF9F5;margin:0;"
                        "display:grid;place-items:center;height:100vh\"><p style=\"max-width:380px;padding:0 24px\">"
                        f"{html.escape(text)}</p>{script}</body>", headers={"Cache-Control": "no-store"})


# --- Local chat history (local mode only; the Fabric app keeps history in the browser) ----------------------------------
async def api_history_list(_):
    import history  # noqa: PLC0415
    return JSONResponse(await asyncio.to_thread(history.list_chats))


async def api_history_chat(req: Request):
    import history  # noqa: PLC0415
    cid = req.path_params["cid"]
    if req.method == "DELETE":
        return JSONResponse(await asyncio.to_thread(history.delete_chat, cid))
    data = await asyncio.to_thread(history.get_chat, cid)
    return JSONResponse(data) if data else fail("Not found", 404)


async def api_history_turn(req: Request):
    import history  # noqa: PLC0415
    cid = req.path_params["cid"]
    body = await req.json()
    return JSONResponse(await asyncio.to_thread(history.save_turn, cid, body.get("folder", "Default"), body.get("title", "New chat"),
                                                body.get("session_id"), body.get("turn") or {}))


# Locally the page names each asset with its file's change time, as the Fabric build does with a content hash, and the
# browser checks every file again, so an edit shows on a plain reload instead of mixing new and cached scripts.
ASSET_REF = re.compile(r'\b(src|href)="(assets/[^"?#]+)"')


def versioned(m: re.Match) -> str:
    f = RCM_ROOT / m.group(2)
    return f'{m.group(1)}="{m.group(2)}?v={f.stat().st_mtime_ns}"' if f.is_file() else m.group(0)


async def index_page(_):
    page = ASSET_REF.sub(versioned, (RCM_ROOT / "index.html").read_text(encoding="utf-8"))
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})


class FreshStaticFiles(StaticFiles):
    """Static files the browser revalidates on every load (an unchanged file still answers 304)."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


async def janitor() -> None:
    while True:
        await asyncio.sleep(300)
        now = time.time()
        for c in [x for x in chats.values() if now - x.used > CHAT_IDLE and not x.busy]:
            await close_chat(c)
        for st in [k for k, v in oauth_pending.items() if now - v["at"] > 600]:
            oauth_pending.pop(st, None)


@contextlib.asynccontextmanager
async def lifespan(_):
    global client
    if not CHAT_ENABLED:
        yield
        return
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    client = CopilotClient(mode="empty", base_directory=str(WORK_DIR / "home"), use_logged_in_user=False, session_idle_timeout_seconds=CHAT_IDLE) if RELAY else CopilotClient()
    await client.start()
    task = asyncio.create_task(janitor())
    yield
    task.cancel()
    for c in list(chats.values()):
        await close_chat(c)
    await client.stop()


async def api_explore_rows(req: Request):
    """Rows behind an Explore cell. Locally open; on the relay the Fabric chat ticket is enough (no GitHub sign-in)."""
    if RELAY and not verify_ticket(req.headers.get("x-chat-ticket")):
        return fail("Chat ticket is missing or expired; reload the page.", 401, "ticket")
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        return fail("Send a JSON body.", 400)
    payload, status = await asyncio.to_thread(explore_api.rows, body if isinstance(body, dict) else {})
    if isinstance(payload, str):
        return Response(payload, status_code=status, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="explore-rows.csv"'})
    return JSONResponse(payload, status_code=status)


async def api_explore_account(req: Request):
    """Any account in the drawer's shape (the drawer's own sample holds about 2,500)."""
    if RELAY and not verify_ticket(req.headers.get("x-chat-ticket")):
        return fail("Chat ticket is missing or expired; reload the page.", 401, "ticket")
    payload, status = await asyncio.to_thread(explore_api.account, req.query_params.get("id"))
    return JSONResponse(payload, status_code=status)


async def api_explore_ids(req: Request):
    """The MRN, encounter and latest claim of the accounts on the Operations list."""
    if RELAY and not verify_ticket(req.headers.get("x-chat-ticket")):
        return fail("Chat ticket is missing or expired; reload the page.", 401, "ticket")
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        return fail("Send a JSON body.", 400)
    payload, status = await asyncio.to_thread(explore_api.ids, body if isinstance(body, dict) else {})
    return JSONResponse(payload, status_code=status)


def api_routes(prefix: str, pack: Pack) -> list:
    extra = [Route(f"{prefix}/api/explore/rows", api_explore_rows, methods=["POST"]),
             Route(f"{prefix}/api/explore/ids", api_explore_ids, methods=["POST"]),
             Route(f"{prefix}/api/explore/account", api_explore_account)] if pack.key == "rcm" else []
    extra.append(Route(f"{prefix}/api/health", api_health))
    if not CHAT_ENABLED:
        return extra
    return extra + [
        Route(f"{prefix}/api/me", api_me),
        Route(f"{prefix}/api/signin", api_signin, methods=["POST"]), Route(f"{prefix}/api/accounts/add", api_add_account, methods=["POST"]),
        Route(f"{prefix}/api/signout", api_signout, methods=["POST"]), Route(f"{prefix}/api/models", make_models(pack)),
        Route(f"{prefix}/api/chat", make_chat(pack), methods=["POST"]), Route(f"{prefix}/api/stop", api_stop, methods=["POST"]),
    ]


routes = [Route("/healthz", api_health)]
if RELAY:
    if "dqm" in PACKS:
        routes += api_routes("", PACKS["dqm"])
    routes += api_routes("/rcm", PACKS["rcm"])
    routes += [Route("/auth/github/start", auth_start), Route("/rcm/auth/github/start", auth_start), Route("/auth/github/callback", auth_callback)]
else:
    sys.path.insert(0, str(HERE))
    routes += api_routes("", PACKS["rcm"])
    routes += [
        Route("/", index_page),
        Route("/api/history", api_history_list),
        Route("/api/history/chats/{cid}", api_history_chat, methods=["GET", "DELETE"]),
        Route("/api/history/chats/{cid}/turns", api_history_turn, methods=["POST"]),
        Mount("/assets", app=FreshStaticFiles(directory=str(RCM_ROOT / "assets")), name="assets"),
    ]

middleware = ([Middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST", "OPTIONS"],
                          allow_headers=["content-type", "x-chat-ticket"], max_age=3600)] if RELAY else [])
app = Starlette(lifespan=lifespan, middleware=middleware, routes=routes)

if __name__ == "__main__":
    if RELAY:
        for name in ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "CHAT_TICKET_KEY", "ALLOWED_ORIGIN"):
            if not os.environ.get(name):
                raise SystemExit(f"Set {name}.")
        uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=PORT, log_level="warning", access_log=False, proxy_headers=True, forwarded_allow_ips="*")
    else:
        if not all((RCM_ROOT / f).is_file() for f in ("data/rcm.duckdb", "assets/data.js", "assets/explore.js",
                                                       "assets/accounts.js", "assets/js/icons.js")):
            raise SystemExit("Run .venv/bin/python apps/rcm/build_rcm_data.py first.")
        print(f"Revenue cycle dashboard: http://127.0.0.1:{PORT}", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
