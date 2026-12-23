"""Build or deploy either dashboard and their optional shared Copilot relay. See FABRIC_DEPLOY.md."""
from __future__ import annotations

import argparse
import importlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

APPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APPS.parent / "scripts"))
import common  # noqa: E402
import request_report  # noqa: E402

IMAGE = "rcm-dqm-relay"
RELAY_FILES = (
    "rcm/copilot/Dockerfile", "rcm/copilot/requirements.txt", "rcm/copilot/server.py",
    "rcm/copilot/rules.py", "rcm/copilot/tools.py", "rcm/copilot/explore_api.py", "rcm/data/rcm.duckdb",
    "dqm/copilot/rules.py", "dqm/copilot/tools.py", "dqm/data/dqm.duckdb",
)


def required(cfg: dict, key: str) -> str:
    value = cfg.get(key, "").strip()
    if not value or value.startswith("<"):
        raise SystemExit(f"Set {key} in {common.SETTINGS_FILE.name}.")
    return value


def origin(url: str) -> str:
    value = url.rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", value):
        raise SystemExit("Expected a single HTTPS hosting origin with no path, query or fragment.")
    return value


def configure(app: Path, chat_url: str, redirect: str = "") -> None:
    # The CLI writes the hosting address back to rayfin.yml. Only the template is versioned.
    template = (app / "rayfin-template.yml").read_text()
    if redirect:
        template = template.replace("    allowedRedirectUris:\n", f"    allowedRedirectUris:\n      - {origin(redirect)}\n")
    (app / "rayfin" / "rayfin.yml").write_text(template)
    config = app / "rayfin" / "functions" / "src" / "config.generated.ts"
    config.write_text(f"export const CONFIG = {json.dumps({'chatUrl': chat_url})} as const;\n")


def build(name: str, chat_url: str = "", redirect: str = "") -> tuple[Path, dict]:
    site = APPS / name
    assets = ["data.js"] + (["accounts.js", "explore.js", "js/icons.js"] if name == "rcm" else [])
    if not all((site / "assets" / f).is_file() for f in assets):
        raise SystemExit(f"Run .venv/bin/python apps/{name}/build_{name}_data.py first.")
    app = site / "fabric-app"
    configure(app, chat_url, redirect)
    env = importlib.import_module("22_approval_app").node_env()
    functions = app / "rayfin" / "functions"
    for path in (app, functions):
        if not (path / "node_modules").is_dir():
            subprocess.run(["npm", "ci", "--legacy-peer-deps", "--no-audit", "--no-fund"], cwd=path, env=env, check=True)
    for path in (functions, app):
        subprocess.run(["npm", "run", "build"], cwd=path, env=env, check=True)
    return app, env


def relay_config(cfg: dict):
    # Reuse only the Azure CLI helpers, targeting a separate Container App, never Discovery's.
    relay = importlib.import_module("23_discovery_chat")
    relay.RG = required(cfg, "RCM_DQM_RESOURCE_GROUP")
    relay.APP = required(cfg, "RCM_DQM_CONTAINER_APP")
    if relay.APP in (cfg.get("DISCOVERY_CONTAINER_APP") or "cohort-discovery-chat",
                     cfg.get("PATIENT360_CHAT_APP") or "patient360-chat"):
        raise SystemExit("Use a dedicated Container App for the two dashboards.")
    return relay


def deploy_app(name: str, cfg: dict, state: dict, with_chat: bool) -> None:
    tenant = required(cfg, "FABRIC_TENANT_ID")
    workspace = state.get("workspace_id")
    try:
        if not workspace or not UUID(workspace).int or not UUID(tenant).int:
            raise ValueError
    except ValueError:
        raise SystemExit("Check FABRIC_TENANT_ID and run setup step 03 for this environment.") from None
    relay = relay_config(cfg) if with_chat else None
    chat_url = origin(f"https://{relay.app_fqdn()}") if relay else ""
    if chat_url and name == "rcm":
        chat_url += "/rcm"
    key = f"{name}_app"
    previous = state.get(key, {}).get("url", "")
    app, env = build(name, chat_url, previous)

    def up() -> str:
        subprocess.run(["npx", "rayfin", "up", "--workspace-id", workspace, "--tenant", tenant, "--yes"],
                       cwd=app, env=env, check=True)
        registry = json.loads((app / "rayfin" / ".deployments.json").read_text())
        for dep in registry["deployments"].values():
            if dep.get("fabricWorkspaceId") == workspace and dep.get("hostingUrl"):
                return origin(dep["hostingUrl"])
        raise SystemExit("No hosting URL recorded for this workspace. Check npx rayfin up status.")

    url = up()
    if url != previous:
        configure(app, chat_url, url)
        up()
    if relay:
        ticket_key = relay.secret("chat-ticket-key")
        if not ticket_key:
            raise SystemExit("Set the dedicated Container App's chat-ticket-key secret.")
        result = subprocess.run(["npx", "rayfin", "secret", "set", "CHAT_TICKET_KEY", "--stdin"],
                                cwd=app, env=env, input=ticket_key + "\n", text=True, capture_output=True)
        if result.returncode:
            raise SystemExit("Could not set CHAT_TICKET_KEY on this app.")
    common.save_state(**{key: {"url": url, "chat_url": chat_url}})
    folder = request_report.ensure_folder(workspace, cfg.get(f"{name.upper()}_APP_FOLDER") or name.upper())
    for item in common.fabric_list(f"/workspaces/{workspace}/items?type=AppBackend"):
        if item["displayName"] == f"healthcare-{name}" and item.get("folderId") != folder:
            common.fabric("POST", f"/workspaces/{workspace}/items/{item['id']}/move", {"targetFolderId": folder})
    subprocess.run(["npx", "rayfin", "up", "status"], cwd=app, env=env, check=True)
    print(f"{name.upper()}: {url}")


def build_image(registry: str, tag: str) -> None:
    for path in RELAY_FILES:
        if not (APPS / path).is_file():
            raise SystemExit(f"Missing apps/{path}. Build both dashboards before deploying the shared relay.")
    # Never send the apps/ tree, deployment state or chat histories to the registry.
    with TemporaryDirectory(dir=APPS / "rcm" / "data", prefix="relay-build-") as context:
        for path in RELAY_FILES:
            dest = Path(context) / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(APPS / path, dest)
        subprocess.run(["az", "acr", "build", "-r", registry, "-t", f"{IMAGE}:{tag}",
                        "--platform", "linux/amd64", "--no-logs", "-f", "rcm/copilot/Dockerfile", "."],
                       cwd=context, check=True)


def deploy_relay(cfg: dict, state: dict, tag: str, no_build: bool) -> None:
    relay = relay_config(cfg)
    registry = required(cfg, "RCM_DQM_REGISTRY")
    client_id = required(cfg, "RCM_DQM_GITHUB_CLIENT_ID")
    url = origin(f"https://{relay.app_fqdn()}")
    origins = []
    for name, suffix in (("dqm", ""), ("rcm", "/rcm")):
        app = state.get(f"{name}_app", {})
        if app.get("url") and app.get("chat_url") == url + suffix:
            origins.append(origin(app["url"]))
    if not origins:
        raise SystemExit("Deploy a dashboard with app --with-chat in this environment first.")
    server = relay.az("acr", "show", "-n", registry, "--query", "loginServer", "-o", "tsv")
    if not no_build:
        build_image(registry, tag)
    image = f"{server}/{IMAGE}:{tag}"
    target = ["-g", relay.RG, "-n", relay.APP, "-o", "none"]
    relay.wait_ready()
    relay.az("containerapp", "update", *target, "--image", image, "--min-replicas", "0", "--max-replicas", "1",
             "--set-env-vars", f"GITHUB_CLIENT_ID={client_id}", "GITHUB_CLIENT_SECRET=secretref:github-client-secret",
             "CHAT_TICKET_KEY=secretref:chat-ticket-key", f"ALLOWED_ORIGIN={','.join(origins)}", f"PUBLIC_URL={url}")
    relay.wait_ready()
    relay.az("containerapp", "ingress", "update", *target, "--target-port", "8080")
    relay.wait_ready()
    relay.az("containerapp", "ingress", "cors", "enable", *target, "--allowed-origins", *origins,
             "--allowed-methods", "GET", "POST", "OPTIONS", "--allowed-headers", "content-type", "x-chat-ticket")
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"{url}/healthz", timeout=45) as r:
                body = json.load(r)
            if body.get("mode") == "relay" and all(body.get("apps", {}).get(k) for k in ("rcm", "dqm")):
                common.save_state(rcm_dqm_chat={"url": url, "image": image})
                print("Both dashboard databases are available on the shared relay.")
                return
        except (OSError, ValueError):
            pass
        time.sleep(8)
    raise SystemExit("The shared relay did not report both databases in time.")


def main(name="rcm") -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="Build functions and static assets locally, without deploying")
    app = commands.add_parser("app", help=f"Deploy the protected {name.upper()} Fabric app")
    app.add_argument("--with-chat", action="store_true", help="Connect to the dedicated Azure Container App")
    image = commands.add_parser("image", help="Build just the shared relay image in Azure")
    relay = commands.add_parser("relay", help="Build and roll out the shared relay in Azure")
    for command in (image, relay):
        command.add_argument("--tag", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    relay.add_argument("--no-build", action="store_true", help="Roll out an existing --tag")
    args = parser.parse_args()
    if args.command == "build":
        build(name)
        return
    if not common.ENV_NAME:
        raise SystemExit("Select a named environment with COHORT_ENV or config/.cohort-env first.")
    cfg, state = common.settings(), common.load_state()
    if args.command == "app":
        deploy_app(name, cfg, state, args.with_chat)
    elif args.command == "image":
        build_image(required(cfg, "RCM_DQM_REGISTRY"), args.tag)
    else:
        deploy_relay(cfg, state, args.tag, args.no_build)


if __name__ == "__main__":
    main()
