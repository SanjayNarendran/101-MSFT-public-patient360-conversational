"""The Coding command center in Fabric: a read-only snapshot Fabric App (Rayfin static hosting, no app server).

    PYTHONUNBUFFERED=1 .venv/bin/python apps/coding/deploy_fabric.py build    # save 8774's answers, build fabric-app/dist
    PYTHONUNBUFFERED=1 .venv/bin/python apps/coding/deploy_fabric.py deploy   # rayfin up (capacity running), then folder "Coding"

build reads the running app server (http://127.0.0.1:8774, or --base) and saves its answers into the web app's
fixtures: the demo findings, their actions and episodes (web/src/views/worklist/build_fixtures.py), and the changes,
the rules registry, the October correction's claims and the accuracy figures (web/src/views/rules/make_data.py). It
only reads; nothing on the server is approved or changed. It then writes fabric-app/snapshot.json (when the snapshot
was taken, on the system's clock, and Patient 360's Fabric address from the state file's patient360_app.url) and builds
fabric-app/dist: the web app in fixture mode, where Approve, Send and Withdraw step through the simulated flow in the
reader's browser and are kept there until "Reset the demo". It builds web/dist again as well, since the pages bundle
the fixtures it has just saved.

deploy uploads it with `rayfin up` (Node 22 or 24; the Rayfin CLI asks for its Keychain item, so run it yourself),
saves the URL in the state file as coding_app, and moves the app into the workspace folder CODING_FOLDER (default
"Coding"), creating the folder when it is missing. The workspace is the environment's (data/state.json by default).
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parent
WEB = APP / "web"
FABRIC_APP = APP / "fabric-app"
SNAPSHOT = FABRIC_APP / "snapshot.json"
DEPLOYMENTS = FABRIC_APP / "rayfin" / ".deployments.json"
PY = ROOT / ".venv" / "bin" / "python"
ITEM_NAME = "coding-command-center"

sys.path.insert(0, str(ROOT / "scripts"))
import common  # noqa: E402
import request_report  # noqa: E402


def node_env() -> dict[str, str]:
    return importlib.import_module("22_approval_app").node_env()


def get(base: str, path: str):
    req = urllib.request.Request(base.rstrip("/") + path, headers={"accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def snapshot_label(base: str) -> tuple[str, str]:
    """When the snapshot was taken, on the system's clock (the server's zone): "15 Dec 2026 23:30 ET"."""
    zone = "America/New_York"
    try:
        prof = get(base, "/api/profile")
        zone = (prof.get("system") or {}).get("timezone") or prof.get("timezone") or zone
    except Exception:  # noqa: BLE001
        pass
    now = dt.datetime.now(ZoneInfo(zone))
    abbr = {"America/New_York": "ET", "America/Chicago": "CT", "America/Denver": "MT", "America/Los_Angeles": "PT"}.get(zone, now.strftime("%Z"))
    return f"{now.day} {now:%b %Y %H:%M} {abbr}", now.isoformat(timespec="seconds")


def run(cmd: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, check=True)


def build(base: str) -> None:
    if not (APP / "data" / "export" / "p360" / "p360_coding_episode.parquet").exists():
        raise SystemExit("Run apps/coding/build/export_p360.py before starting the server.")
    try:
        health = get(base, "/api/health")
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"No app server at {base} ({e}). The snapshot is read from it; start it or pass --base.")
    print(f"Reading the snapshot from {base} (server since {(health.get('server') or {}).get('started', '?')})", flush=True)
    # The findings, actions and episodes; then the changes, the rules registry, the October correction's claims and
    # the accuracy figures. Read-only calls.
    run([PY, WEB / "src" / "views" / "worklist" / "build_fixtures.py", "--live", base])
    run([PY, WEB / "scripts" / "case_fixtures.py", "--base", base])
    run([PY, WEB / "src" / "views" / "rules" / "make_data.py", "--base", base])
    findings = json.loads((WEB / "src" / "fixtures" / "findings.demo.json").read_text())
    label, at = snapshot_label(base)
    state = common.load_state()
    p360 = ((state.get("patient360_app") or {}).get("url") or "").rstrip("/")
    SNAPSHOT.write_text(json.dumps({"label": label, "at": at, "p360_base": p360,
                                    "counts": findings.get("counts")}, indent=1) + "\n")
    print(f"Snapshot {label}: {findings.get('counts')}; Patient 360 links go to {p360 or 'http://127.0.0.1:5178'}", flush=True)
    env = node_env()
    if not (WEB / "node_modules").exists():
        run(["npm", "ci", "--no-audit", "--no-fund"], WEB, env)
    # The fixtures changed, and the pages bundle them: build web/dist again too, so the app server (it serves web/dist)
    # and the browser tests use the same files as the snapshot.
    run(["npm", "run", "build"], WEB, env)
    if not (FABRIC_APP / "node_modules").exists():
        run(["npm", "ci", "--no-audit", "--no-fund"], FABRIC_APP, env)
    run(["npm", "run", "build"], FABRIC_APP, env)
    print("Built. Deploy with:\n  PYTHONUNBUFFERED=1 .venv/bin/python apps/coding/deploy_fabric.py deploy", flush=True)


def hosting_origin(ws_id: str) -> str | None:
    if not DEPLOYMENTS.exists():
        return None
    for dep in (json.loads(DEPLOYMENTS.read_text()).get("deployments") or {}).values():
        if dep.get("fabricWorkspaceId") == ws_id and dep.get("hostingUrl"):
            return dep["hostingUrl"].rstrip("/")
    return None


def move_to_folder(ws_id: str, folder_name: str) -> None:
    folder = request_report.ensure_folder(ws_id, folder_name)
    for item in common.fabric_list(f"/workspaces/{ws_id}/items"):
        if item.get("displayName") == ITEM_NAME and item.get("folderId") != folder:
            common.fabric("POST", f"/workspaces/{ws_id}/items/{item['id']}/move", {"targetFolderId": folder})
            print(f"Moved {item['type']} {ITEM_NAME} to the folder {folder_name}", flush=True)


def deploy() -> None:
    if not SNAPSHOT.exists() or not (FABRIC_APP / "dist" / "index.html").exists():
        raise SystemExit("Nothing built: run `deploy_fabric.py build` first.")
    if not common.ENV_NAME:
        raise SystemExit("Select a named environment with COHORT_ENV or config/.cohort-env first.")
    state, cfg = common.load_state(), common.settings()
    ws_id, tenant = state.get("workspace_id"), cfg.get("FABRIC_TENANT_ID")
    try:
        if not ws_id or not tenant or not UUID(ws_id).int or not UUID(tenant).int:
            raise ValueError
    except ValueError:
        raise SystemExit("Set FABRIC_TENANT_ID and run step 03 for this environment.") from None
    snapshot = json.loads(SNAPSHOT.read_text())
    if snapshot["p360_base"] != ((state.get("patient360_app") or {}).get("url") or "").rstrip("/"):
        raise SystemExit("Patient 360 address changed. Build the snapshot again for this environment.")
    env = node_env()
    config = FABRIC_APP / "rayfin" / "rayfin.yml"
    config.parent.mkdir(exist_ok=True)
    config.write_text((FABRIC_APP / "rayfin-template.yml").read_text())
    cmd = ["npx", "rayfin", "up", "--workspace-id", ws_id, "--tenant", tenant, "--yes"]
    print(f"rayfin up {ITEM_NAME} into workspace {ws_id} (static hosting)...", flush=True)
    run(cmd, FABRIC_APP, env)
    url = hosting_origin(ws_id)
    if not url:
        raise SystemExit("Rayfin did not record a hosting URL for this workspace.")
    run(["npx", "rayfin", "up", "status"], FABRIC_APP, env)
    common.save_state(coding_app={"url": url, "snapshot": snapshot})
    move_to_folder(ws_id, cfg.get("CODING_FOLDER") or "Coding")
    print(f"Coding command center (snapshot): {url}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["build", "deploy"])
    ap.add_argument("--base", default="http://127.0.0.1:8774", help="the app server the snapshot is read from")
    a = ap.parse_args()
    if a.command == "build":
        build(a.base)
    else:
        deploy()


if __name__ == "__main__":
    main()
