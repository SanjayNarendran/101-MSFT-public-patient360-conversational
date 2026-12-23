"""server/api_actions.py through Starlette's TestClient: lists and filters, one action, the verbs, the mode, and the
action events on /api/stream."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from collections import Counter

import pytest
from starlette.testclient import TestClient

import server
import sse
from ccc.actions import testing

NOW = dt.datetime(2026, 12, 14, 12, 0, 0)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("actions-api") / "template.duckdb"
    old = {k: os.environ.get(k) for k in ("CCC_DB", "CCC_SIMULATION_DIR")}
    os.environ["CCC_DB"] = str(path)
    try:
        testing.reference_db(path, NOW)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return path


@pytest.fixture
def client(template, tmp_path, monkeypatch):
    p = tmp_path / "coding.duckdb"
    shutil.copyfile(template, p)
    monkeypatch.setenv("CCC_DB", str(p))
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(template.parent / "simulation"))
    with TestClient(server.app) as c:
        yield c


def test_routes_and_job_are_registered(client):
    assert server.sse.runtime["modules"].get("api_actions") == "ok"
    assert sse.jobs.get("actions") is not None and sse.jobs.get("actions").every_seconds == 1.0


N = len(testing.expected_actions())


def test_list_and_filters(client):
    j = client.get("/api/actions").json()
    assert j["total"] == N and j["count"] == N and j["mode"] == "approval"
    assert j["summary"]["by_tier"] == dict(Counter(a["tier"] for a in testing.expected_actions()))
    first = j["items"][0]
    for key in ("action_id", "kind", "tier", "state", "target_system", "summary", "payload", "receipt", "events",
                "csn", "hospital", "veto_until", "waiting_on", "next_step", "finding_ids"):
        assert key in first
    assert {a["action_id"] for a in client.get("/api/actions?tier=auto").json()["items"]} == {"c1-a01", "c5-a01"}
    assert {a["action_id"] for a in client.get("/api/actions?kind=cdi_query").json()["items"]} == \
        {"c1-a03", "c2-a03", "c3-a02", "c4-a01", "c4-a02", "c5-a03"}
    assert {a["action_id"] for a in client.get("/api/actions?hospital=oakfield").json()["items"]} == {"c3-a01",
                                                                                                      "c3-a02"}
    assert {a["action_id"] for a in client.get("/api/actions?module=births&csn=9100000006").json()["items"]} == \
        {"c5-a06"}
    assert client.get("/api/actions?state=done").json()["total"] == 0
    assert client.get("/api/actions?state=drafted,approved&limit=5").json()["count"] == 5
    assert client.get("/api/actions?finding=c1-f04").json()["total"] == 2
    assert client.get("/api/actions?limit=x").status_code == 400


def _slop():
    import importlib.util
    from ccc import paths
    spec = importlib.util.spec_from_file_location("slop_check", paths.ROOT / "tools" / "slop_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_titles_and_approver_roles(client):
    """Every action carries a strip title (90 characters or fewer, conditions in words, no colon, slop-free) and who
    decides it, in plain words from the tier policy."""
    slop = _slop()
    items = {a["action_id"]: a for a in client.get("/api/actions?order=drafted").json()["items"]}
    for a in items.values():
        t = a["title"]
        assert t and len(t) <= 90 and ":" not in t and not slop.check_text(t, ".txt"), t
        assert a["approver_role"] and a["approver_role"] != "Agent"
    assert items["c1-a03"]["title"] == "Ask Dr. Raghavan which organism the culture results show"
    assert items["c1-a02"]["title"] == ("Add severe sepsis, metabolic encephalopathy, kidney failure and hypoxemia to "
                                        "the codes")
    assert items["c2-a02"]["title"] == "Have a coder review Dr. Okoro's visit level, 99285 or 99284"
    assert items["c5-a05"]["title"] == "Check maternal transfusion on the birth certificate worksheet by 19 December"
    assert items["c1-a01"]["title"].startswith("Hold Pinecrest's facility claim until 4 coding additions")
    roles = {k: items[k]["approver_role"] for k in ("c1-a01", "c1-a02", "c1-a03", "c5-a05")}
    assert roles == {"c1-a01": "Revenue integrity analyst", "c1-a02": "Coding quality reviewer",
                     "c1-a03": "CDI specialist", "c5-a05": "Women's services quality coordinator"}
    assert items["c1-a02"]["summary"] != items["c1-a02"]["title"]  # the full summary stays for the receipt
    assert client.get("/api/actions/c3-a01").json()["title"].startswith("Rebill the claim without the 29877 line")


def test_target_and_record_labels(client):
    items = {a["action_id"]: a for a in client.get("/api/actions?order=drafted").json()["items"]}
    labels = {k: items[k]["target_label"] for k in ("c4-a01", "c5-a02", "c3-a01", "c5-a04", "c5-a05", "c1-a01",
                                                     "c4-a03")}
    assert labels == {"c4-a01": "Epic In Basket", "c5-a02": "Epic coding", "c3-a01": "Clearinghouse \u00b7 837P",
                      "c5-a04": "Epic In Basket",
                      "c5-a05": "NCDAVE birth registrar", "c1-a01": "Epic claim edit",
                      "c4-a03": "Epic problem list"}
    inputs = items["c2-a02"]["receipt"]["inputs"]
    assert inputs[0]["ref"] == "note:c2-n01" and inputs[0]["ref_label"].startswith("ED provider note, Dr. Okoro, signed 12/02")
    for a in items.values():
        stack = [a["payload"], a["receipt"]]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if isinstance(x.get("ref"), str):
                    assert x.get("ref_label") and ":" not in x["ref_label"].split(",")[0], (a["action_id"], x["ref"])
                stack += [v for v in x.values() if isinstance(v, (dict, list))]
            elif isinstance(x, list):
                stack += [v for v in x if isinstance(v, (dict, list))]


def _kept_ready() -> str:
    from ccc import db
    with db.writer() as con:
        return testing.kept_ready_appeal(con, NOW)["action_id"]


def test_a_kept_ready_appeal_is_never_sent_without_a_denial(client):
    aid = _kept_ready()
    assert client.get(f"/api/actions/{aid}").json()["target_label"] == "Carolina Complete Health"
    r = client.post(f"/api/actions/{aid}/approve", json={"by": "Denials specialist (Simulated)"})
    assert r.status_code == 200 and r.json()["state"] == "approved" and "Kept ready" in r.json()["detail"]["waiting"]
    r = client.post(f"/api/actions/{aid}/submit", json={})
    assert r.status_code == 409 and "adverse determination" in r.json()["message"]
    client.post("/api/mode", json={"mode": "auto", "by": "test"})
    from ccc.actions import engine
    t = dt.datetime.now().replace(microsecond=0)
    for k in range(25):  # past any veto window
        engine.tick(now=t + dt.timedelta(seconds=k))
    a = client.get(f"/api/actions/{aid}").json()
    assert a["state"] == "approved" and not a["submitted_ts"] and not a["receipt"].get("response")
    assert a["waiting_on"] == "condition" and a["title"].startswith("Keep an appeal packet ready")


def test_one_action(client):
    a = client.get("/api/actions/c3-a01").json()
    assert a["kind"] == "replacement_claim" and a["events"][0]["state"] == "drafted"
    assert a["lifecycle"] and a["expected_sequence"][-1] == "done" and a["findings"][0]["finding_id"] == "c3-f01"
    assert client.get("/api/actions/nope").status_code == 404


def test_verbs(client):
    r = client.post("/api/actions/c2-a02/approve", json={"by": "Revenue integrity analyst (Simulated)"})
    assert r.status_code == 200
    j = r.json()
    assert j["action_id"] == "c2-a02" and j["state"] == "submitted" and j["action"]["state"] == "submitted"
    r = client.post("/api/actions/c2-a02/withdraw")
    assert r.status_code == 409 and r.json()["error"] == "submitted_already"
    assert client.post("/api/actions/c2-a01/withdraw", json={"reason": "duplicate"}).json()["state"] == "withdrawn"
    assert client.post("/api/actions/c2-a01/approve").status_code == 409
    assert client.post("/api/actions/c1-a01/submit").json()["error"] == "needs_approval"
    assert client.post("/api/actions/c5-a04/reverse").status_code == 409
    assert client.post("/api/actions/c5-a04/explode").status_code == 404
    assert client.post("/api/actions/missing/approve").status_code == 404
    k = {"Idempotency-Key": "abc-1"}
    first = client.post("/api/actions/c3-a01/approve", headers=k).json()
    again = client.post("/api/actions/c3-a01/approve", headers=k).json()
    assert first["state"] == "submitted" and again["replayed"] is True


def test_mode(client):
    assert client.get("/api/mode").json()["mode"] == "approval"
    j = client.post("/api/mode", json={"mode": "auto", "by": "presenter"}).json()
    assert j["mode"] == "auto" and j["updated_by"] == "presenter" and j["veto_seconds"]["auto"] == 10
    assert client.post("/api/mode", json={"mode": "sideways"}).status_code == 400
    assert client.post("/api/mode", json={}).status_code == 400
    assert client.post("/api/mode", json={"pace": "real"}).json()["pace"] == "real"
    assert client.get("/api/actions").json()["mode"] == "auto"


def test_tick_and_blocked(client):
    assert client.post("/api/actions/tick").status_code == 200
    j = client.get("/api/actions/blocked").json()
    assert j["count"] == 0 and j["items"] == []


def test_action_events_on_the_stream(client):
    before = sse.hub.status()["last_id"]
    client.post("/api/actions/c5-a05/approve")
    with client.stream("GET", f"/api/stream?once=1&last_event_id={before or ''}") as r:
        text = "".join(r.iter_text())
    blocks = [b for b in text.split("\n\n") if "event: action" in b]
    data = [json.loads(b.split("data: ", 1)[1]) for b in blocks]
    mine = [d for d in data if d["action_id"] == "c5-a05"]
    assert [d["state"] for d in mine][:2] == ["approved", "submitted"]
    assert all({"action_id", "state", "ts", "detail"} <= set(d) for d in mine)
    assert mine[1]["detail"]["response"]["system"].startswith("NCDAVE")
    assert any("event: finding" in b for b in text.split("\n\n"))


def test_date_filters(client):
    # The agent drafted the cases on 14 Dec; the two queries from the recordings were found on 15 Dec (round 4).
    found_later = {"c2-a03", "c3-a02"}
    assert client.get("/api/actions?from=2026-12-14&to=2026-12-14").json()["total"] == N - len(found_later)
    assert {a["action_id"] for a in client.get("/api/actions?from=2026-12-15").json()["items"]} == found_later
    assert client.get("/api/actions?from=2026-12-16").json()["total"] == 0
    assert client.get("/api/actions?from=yesterday").status_code == 400


def test_demo_scope_and_the_epic_view(client):
    """The demo patients' actions read as Epic actions: the Epic name, HAR, CSN, claim, patient, whose turn it is, the
    status in words, what a person can do now and the links into Patient 360 and the worklist."""
    from ccc.actions import epic

    j = client.get("/api/actions?scope=demo&order=drafted").json()
    items = {a["action_id"]: a for a in j["items"]}
    assert j["total"] == N and set(items) == {a["action_id"] for a in client.get("/api/actions").json()["items"]}
    for a in items.values():
        assert a["epic_action"] in epic.EPIC_ACTION.values() and a["epic_step"], a["action_id"]
        assert a["har"] == a["hsp_account_id"] and a["csn"] and a["pat_id"] and a["finding_id"] == a["finding_ids"][0]
        assert a["har"] or a["csn"] in ("9100000004", "9100000031")  # clinic visits bill professionally only
        assert a["p360_url"] == f"http://127.0.0.1:5178/p/{a['pat_id']}?tab=coding&e={a['finding_id']}"
        assert a["worklist_url"] == f"http://127.0.0.1:8774/#/worklist?f={a['finding_id']}"
        assert a["pat_id"] in epic.demo_patients() and a["episode_id"], a["action_id"]
        assert a["status_label"] == "Waiting for approval" and a["who_acts"] == a["approver_role"]
        assert a["verbs"] == ["approve", "withdraw"]
    assert {k: items[k]["epic_action"] for k in ("c1-a01", "c1-a02", "c1-a03", "c3-a01", "c4-a03", "c5-a04",
                                                 "c5-a05")} == {
        "c1-a01": "Bill hold on the hospital account", "c1-a02": "Coding work queue item",
        "c1-a03": "In Basket query to the physician", "c3-a01": "Claim correction through the clearinghouse",
        "c4-a03": "Problem list update", "c5-a04": "Quality abstraction fix",
        "c5-a05": "Birth certificate worksheet fix"}
    assert {k: items[k]["claim_id"] for k in ("c1-a01", "c1-a02", "c1-a03", "c3-a01", "c4-a03", "c5-a05")} == {
        "c1-a01": "C1-837I-01", "c1-a02": "C1-837I-01", "c1-a03": "C1-837I-01", "c3-a01": "C3-837P-01",
        "c4-a03": None, "c5-a05": None}
    assert items["c5-a05"]["due"] == {"date": "2026-12-19", "label": "Birth certificate due",
                                      "days_left": items["c5-a05"]["payload"]["days_left"]}
    assert all(a["simulated"] is True and a["payload"]["simulated"] is True for a in items.values())
    queries = [a for a in items.values() if a["kind"] == "cdi_query"]
    assert queries and all(a["query_text"].startswith("To: ") and "Options (choose one):" in a["query_text"]
                           and all(o in a["query_text"] for o in a["payload"]["query"]["options"]) for a in queries)
    assert (items["c5-a01"]["pat_id"], items["c5-a05"]["pat_id"]) == ("Z1009001", "Z1009002")  # the newborn's own
    assert (items["c1-a01"]["episode_id"], items["c4-a01"]["episode_id"], items["c5-a05"]["episode_id"]) == \
        (91000001, 91000001, 91000005)
    c1 = items["c1-a01"]["pat_id"]
    assert {a["action_id"] for a in client.get(f"/api/actions?patient={c1}").json()["items"]} == \
        {k for k, a in items.items() if a["pat_id"] == c1}
    # Approve, then the query is in the physician's In Basket; `send` is submit.
    r = client.post("/api/actions/c1-a03/approve", json={"by": "CDI specialist (Simulated)"}).json()["action"]
    assert r["state"] == "submitted" and r["status_label"] == "Sent to the physician's In Basket"
    assert r["who_acts"].startswith("Dr. ") and r["verbs"] == []
    aid = _kept_ready()
    r = client.post(f"/api/actions/{aid}/approve").json()["action"]
    assert r["verbs"] == ["withdraw"] and client.post(f"/api/actions/{aid}/send").status_code == 409
    assert client.post("/api/actions/c5-a05/send").json()["error"] == "needs_approval"


def test_the_export_for_patient_360(client, tmp_path):
    import duckdb

    from ccc.actions import export

    out = export.write(folder=tmp_path)
    assert out["rows"] == N and out["path"].endswith("p360_coding_action.parquet")
    with duckdb.connect() as con:
        types = dict(con.execute(f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM "
                                 f"read_parquet('{out['path']}'))").fetchall())
        rows = {r[0]: r for r in con.execute(f"SELECT action_id, pat_enc_csn_id, hsp_account_id, claim_id, "
                                             f"epic_action, status, simulated FROM read_parquet('{out['path']}')")
                .fetchall()}
    assert types["pat_enc_csn_id"] == types["hsp_account_id"] == types["episode_id"] == "BIGINT"
    assert [c for c, _ in export.COLUMNS] == list(types)
    a = client.get("/api/actions/c3-a01").json()
    assert rows["c3-a01"] == ("c3-a01", int(a["csn"]), int(a["har"]), "C3-837P-01",
                              "Claim correction through the clearinghouse", "drafted", True)
    # A payment raise carries its two-approver review, so Patient 360 shows it without the command center.
    with duckdb.connect() as con:
        review = dict(con.execute(f"SELECT action_id, second_review FROM read_parquet('{out['path']}')").fetchall())
    c1 = json.loads(review["c1-a04"])
    assert c1["required"] and c1["role"] == "Coding supervisor" and c1["label"].startswith("Takes two approvals")
    assert review["c3-a01"] is None
