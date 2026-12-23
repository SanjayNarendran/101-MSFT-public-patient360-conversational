"""server.py, api_health.py and api_rules.py: every route through Starlette's TestClient."""
from __future__ import annotations

import subprocess
import sys
import time

import duckdb
import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

import server
import sse
from ccc import paths, rules
from ccc.rules import registry

sys.path.insert(0, str(paths.TOOLS))
import reconcile_check  # noqa: E402


@pytest.fixture
def client(ccc_db):
    rules.seed()
    with TestClient(server.app) as c:
        yield c


def _build(path) -> subprocess.Popen:
    """A build in another process: db.connect() asks the running server to let go of the file, then holds it."""
    code = (f"import os, sys\nsys.path.insert(0, {str(paths.ROOT)!r})\nos.environ['CCC_DB'] = {str(path)!r}\n"
            "from ccc import db\ncon = db.connect(wait=20)\nprint('locked', flush=True)\nsys.stdin.read()\ncon.close()\n")
    p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


# --- health -----------------------------------------------------------------------------------------------------------
def test_health(client):
    j = client.get("/api/health").json()
    assert j["status"] in ("ok", "degraded")
    assert j["tables"]["version"] == 6 and j["tables"]["rule"] == 9
    assert j["modules"]["api_health"] == "ok" and j["modules"]["api_rules"] == "ok"
    assert j["freshness"]["rules"]["versions"] == 6 and "reference" in j["freshness"]
    assert j["build"]["built_at"] and j["database"]["exists"] and j["server"]["port"] == paths.PORT
    assert isinstance(j["jobs"], list) and "clients" in j["stream"]


def test_health_lists_the_mounted_api_routes(client):
    listed = client.get("/api/health").json()["paths"]
    mine = {(p["method"], p["path"], p["module"]) for p in listed}
    assert {("GET", "/api/health", "api_health"), ("GET", "/api/stream", "sse"), ("GET", "/api/rules", "api_rules"),
            ("GET", "/api/rules/{rule_id}/diff", "api_rules"), ("GET", "/api/versions/select", "api_rules")} <= mine
    assert all(p["path"].startswith("/api/") and p["method"] != "HEAD" for p in listed)
    assert listed == sorted(listed, key=lambda p: (p["path"], p["method"]))


def test_health_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_DB", str(tmp_path / "none.duckdb"))
    with TestClient(server.app) as c:
        r = c.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "no_database"


def test_startup_applies_schemas_to_an_empty_or_copied_database(tmp_path, monkeypatch):
    path = tmp_path / "copied.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE rule (rule_id VARCHAR PRIMARY KEY, kind VARCHAR NOT NULL)")  # an older copy of the table
    con.execute("INSERT INTO rule VALUES ('OLD-1', 'coding')")
    con.close()
    monkeypatch.setenv("CCC_DB", str(path))
    with TestClient(server.app) as c:
        j = c.get("/api/health").json()
        assert j["status"] in ("ok", "degraded") and j["tables"]["version"] == 0 and j["tables"]["rule"] == 1
        assert j["schemas"]["status"] == "ok" and {"rule.module", "rule.title", "rule.owner"} <= set(j["schemas"]["added_columns"])
        assert c.get("/api/rules").json()["count"] == 0  # the old row has no versions, and the query runs


def test_the_server_lets_go_while_a_build_writes(client, ccc_db):
    assert client.get("/api/rules").status_code == 200   # the server holds the file
    p = _build(ccc_db)
    try:
        assert client.get("/api/health").json()["status"] == "busy"
        r = client.get("/api/rules")
        assert r.status_code == 503 and r.headers["retry-after"] == "5"
        assert r.json()["reason"] == "locked" and f"pid {p.pid}" in r.json()["detail"]
        assert client.get("/api/health").json()["database"]["access"]["state"] == "released"
    finally:
        p.stdin.close()
        p.wait(10)
    for _ in range(40):  # the build's lease ends with its process; the server opens the file again
        if client.get("/api/rules").status_code == 200:
            break
        time.sleep(0.1)
    assert client.get("/api/rules").status_code == 200
    assert client.get("/api/health").json()["database"]["access"]["releases"] == 1


def test_data_routes_answer_503_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_DB", str(tmp_path / "none.duckdb"))
    with TestClient(server.app) as c:
        r = c.get("/api/versions")
    assert r.status_code == 503 and r.json()["reason"] == "missing" and "build/all.py" in r.json()["message"]


def test_a_missing_table_is_503(client):
    from ccc import db
    with db.writer() as con:  # this test process is the server: the write goes through its shared instance
        con.execute("DROP TABLE rule_test")
    r = client.get("/api/rules/GL-POA")
    assert r.status_code == 503 and r.json()["error"] == "not_built"


# --- rules and versions -----------------------------------------------------------------------------------------------
def test_rules_list_and_filters(client):
    j = client.get("/api/rules").json()
    assert j["count"] == 9 and j["mode"] == "reproduce"
    poa = next(r for r in j["rules"] if r["rule_id"] == "GL-POA")
    assert [(v["version"], v["in_force"]) for v in poa["versions"]] == [("FY2026", False), ("FY2027", True)]
    assert "body" not in poa["versions"][0] and poa["versions"][1]["recorded_at"] == "2026-06-08T00:00:00"

    births = {r["rule_id"] for r in client.get("/api/rules?module=births").json()["rules"]}
    assert "GL-CH15-O80-ALONE" in births and "GL-POA" in births
    assert "GL-CH15-O80-ALONE" not in {r["rule_id"] for r in client.get("/api/rules?module=inpatient").json()["rules"]}
    assert [r["rule_id"] for r in client.get("/api/rules?kind=query_template").json()["rules"]] == ["QUERY-TEMPLATE"]
    old = client.get("/api/rules?to=2026-10-01").json()["rules"]
    assert {v["version"] for r in old for v in r["versions"]} == {"FY2026", "2026"}  # the brief dates from Aug 2026
    retired = client.get("/api/rules?status=retired").json()["rules"]
    assert retired and all(v["status"] == "retired" for r in retired for v in r["versions"])
    in_2026 = client.get("/api/rules?on=2026-03-01").json()["rules"]
    assert next(r for r in in_2026 if r["rule_id"] == "GL-POA")["versions"][0]["in_force"] is True
    assert client.get("/api/rules?from=yesterday").status_code == 400
    assert client.get("/api/rules?mode=guess").status_code == 400


def test_rule_detail_and_diff(client):
    h = client.get("/api/rules/GL-CH15-IN-CHILDBIRTH").json()
    assert [v["version"] for v in h["versions"]] == ["FY2026", "FY2027"]
    assert h["versions"][1]["body"]["citation"]["pages"] == {"I.C.15.a.3": 63}
    assert h["versions"][1]["tests"][0]["expected"]["code"] == "O1414"
    assert client.get("/api/rules/NOPE").status_code == 404

    d = client.get("/api/rules/GL-POA/diff").json()
    assert (d["a"]["version"], d["b"]["version"]) == ("FY2026", "FY2027") and len(d["changes"]) == 2
    assert client.get("/api/rules/GL-POA/diff?a=FY2027&b=FY2026").json()["a"]["version"] == "FY2027"
    assert client.get("/api/rules/GL-POA/diff?a=FY2026&b=FY1999").status_code == 404
    assert client.get("/api/rules/NOPE/diff").status_code == 404
    d = client.get("/api/rules/QUERY-TEMPLATE/diff").json()  # 2026 to 2026.1: the post-bill exception
    assert (d["a"]["version"], d["b"]["version"]) == ("2026", "2026.1")
    assert {"post_bill", "checks.post_bill_conditions"} <= {c["path"] for c in d["changes"] if c["op"] == "added"}


def test_rule_impact(client):
    assert client.get("/api/rules/impact").status_code == 400
    assert client.get("/api/rules/impact?rule_id=NOPE").status_code == 404
    none_yet = client.get("/api/rules/impact?version_id=CMS-1849-CN").json()
    assert none_yet["available"] is False and reconcile_check.check_payload(none_yet, required=True) == []

    rules.register_impact("msdrg_weights", lambda spec: {
        "count": 2, "amount": 41.2,
        "receipts": [{"id": "HA-1", "amount": 20.6, "csn": "E1"}, {"id": "HA-2", "amount": 20.6, "csn": "E2"}]})
    try:
        j = client.get("/api/rules/impact?version_id=CMS-1849-CN").json()
        assert j["available"] and j["count"] == 2 and reconcile_check.check_payload(j, required=True) == []
        assert reconcile_check.run(client, [("/api/rules/impact?version_id=CMS-1849-CN", True),
                                            ("/api/headline?module=nowhere", True)]) == (1, 0, 1)
    finally:
        registry._impact.pop("msdrg_weights", None)
    assert client.get("/api/rules/impact?rule_id=GL-POA&version=FY2026").json()["version"] == "FY2026"


def test_versions_and_selection(client):
    j = client.get("/api/versions").json()
    assert j["count"] == 6 and j["families"] == {"coding_guideline": 2, "msdrg_weights": 2, "query_practice": 2}
    fr = next(v for v in client.get("/api/versions?family=msdrg_weights").json()["versions"]
              if v["version_id"] == "CMS-1849-FR")
    assert fr["superseded_at"] == "2026-09-29T00:00:00" and fr["superseded_by"] == ["CMS-1849-CN"]
    assert client.get("/api/versions?from=2027-10-01").json()["families"] == {"query_practice": 2}

    def sel(qs):
        return client.get(f"/api/versions/select?{qs}")

    assert sel("family=msdrg_weights&date=2026-10-05").json()["version_id"] == "CMS-1849-FR"
    assert sel("family=msdrg_weights&date=2026-10-05&mode=reprice").json()["version_id"] == "CMS-1849-CN"
    assert sel("family=msdrg_weights&date=2026-10-12").json()["version_id"] == "CMS-1849-CN"
    assert sel("family=msdrg_weights&date=2026-10-05&as_of=2026-10-09").json()["version_id"] == "CMS-1849-CN"
    pinned = sel("family=msdrg_weights&date=2026-10-05&mode=reprice&version=CMS-1849-FR").json()
    assert pinned["selection"]["reason"] == "pinned"
    assert sel("family=msdrg_weights").status_code == 400
    assert sel("family=msdrg_weights&date=2026-09-30").status_code == 404
    assert sel("family=msdrg_weights&date=2026-10-05&version=NOPE").status_code == 404
    assert sel("family=msdrg_weights&date=2026-10-05&mode=guess").status_code == 400


# --- the rest of the server -------------------------------------------------------------------------------------------
def test_stream_route(client):
    r = client.get("/api/stream?once=1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "event: heartbeat" in r.text


def test_index_page_and_web_dist(client, tmp_path, monkeypatch):
    if not (paths.WEB_DIST / "index.html").exists():
        page = client.get("/")
        assert page.status_code == 200 and "npm run build" in page.text
    assert client.get("/api/nope").status_code == 404 and client.get("/api/nope").json()["error"] == "not_found"

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>built</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(paths, "WEB_DIST", dist)
    with TestClient(server.create_app()) as c:
        assert "built" in c.get("/").text
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/assets/missing.js").status_code == 404
        assert c.get("/api/health").status_code == 200


def test_cors_for_the_vite_dev_server(client):
    for origin in ("http://127.0.0.1:5179", "http://localhost:5179"):
        r = client.options("/api/rules", headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                                  "Access-Control-Request-Headers": "last-event-id"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
        assert client.get("/api/health", headers={"Origin": origin}).headers["access-control-allow-origin"] == origin
    r = client.options("/api/rules", headers={"Origin": "http://elsewhere.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


def test_route_modules_load_on_their_own(tmp_path, monkeypatch):
    (tmp_path / "api_zz_good.py").write_text(
        "from starlette.responses import JSONResponse\nfrom starlette.routing import Route\n"
        "async def hi(_):\n    return JSONResponse({'hi': 1})\n"
        "async def boom(_):\n    raise RuntimeError('broken view')\n"
        "routes = [Route('/api/zz-good', hi), Route('/api/zz-boom', boom)]\n")
    (tmp_path / "api_zz_bad.py").write_text("raise ImportError('half-written module')\n")
    (tmp_path / "api_zz_none.py").write_text("x = 1\n")
    monkeypatch.setattr(server, "HERE", tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sse.runtime, "modules", {})
    app = server.create_app()
    assert sse.runtime["modules"]["api_zz_good"] == "ok"
    assert sse.runtime["modules"]["api_zz_bad"].startswith("ImportError")
    assert sse.runtime["modules"]["api_zz_none"].startswith("AttributeError")
    import api_health
    assert {(p["path"], p["module"]) for p in api_health.api_paths(app)} >= {
        ("/api/zz-good", "api_zz_good"), ("/api/zz-boom", "api_zz_good"), ("/api/stream", "sse")}
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.get("/api/zz-good").json() == {"hi": 1}
        r = c.get("/api/zz-boom")
        assert r.status_code == 500 and r.json() == {"error": "internal", "message": "RuntimeError: broken view"}


def test_every_route_of_these_modules_is_mounted():
    paths_mounted = {r.path for r in server.app.routes if isinstance(r, Route)}
    assert {"/", "/api/health", "/api/stream", "/api/rules", "/api/rules/impact", "/api/rules/{rule_id}",
            "/api/rules/{rule_id}/diff", "/api/versions", "/api/versions/select"} <= paths_mounted
