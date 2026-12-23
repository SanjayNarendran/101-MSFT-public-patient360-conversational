"""The claim builder (ccc/actions/claims.py, server/api_claims.py; DEMO.md round 3, "Claim work") on the reference
cases: the three modes, blocked lines, repricing against the findings, replacement references, save, submit, discard
and the reset. The database is the engines' reference data (code sets, groupers, fee schedules) with the cases, their
expected findings and actions, and code lines in the shape the engines' export writes."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import shutil

import pytest
from starlette.testclient import TestClient

import ccc
from ccc import db, paths
from ccc.actions import claim_docs, claims, testing

NOW = dt.datetime(2026, 12, 15, 9, 0, 0)
INTERNAL = re.compile(r"\b(?:f-\d{6,}|c\d-[afkq]\d{2})\b")  # finding and action ids
C3_REMOVE = {"csn": "9100000003", "record": "professional", "add": ["k-9100000003-professional-29877-8200000032"]}
C5_FIX = {"csn": "9100000005", "record": "hospital",
          "add": ["k-9100000005-hospital-O1414", "k-9100000005-hospital-O621", "k-9100000005-hospital-O721"]}


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    from ccc.reconcile import testing as engines

    if not engines.reference_ready():
        pytest.skip("data/reference lacks the code set files (build/all.py downloads them)")
    path = tmp_path_factory.mktemp("claims") / "template.duckdb"
    old = {k: os.environ.get(k) for k in ("CCC_DB", "CCC_SIMULATION_DIR")}
    os.environ["CCC_DB"] = str(path)
    try:
        testing.claims_db(path, NOW)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return path


@pytest.fixture
def cdb(template, tmp_path, monkeypatch):
    from ccc import refdata

    p = tmp_path / "coding.duckdb"
    shutil.copyfile(template, p)
    monkeypatch.setenv("CCC_DB", str(p))
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(template.parent / "simulation"))
    refdata.clear_cache()
    yield p
    refdata.clear_cache()


@pytest.fixture
def events():
    got: list[tuple[str, dict]] = []

    def sink(ev, data):
        got.append((ev, data))
    ccc.add_sink(sink)
    yield got
    ccc.remove_sink(sink)


def finding(fid: str) -> dict:
    from ccc.actions import findings as F
    with db.connect(read_only=True) as con:
        return F.load_by_ids(con, [fid])[fid]


def action(aid: str) -> dict:
    with db.connect(read_only=True) as con:
        a = db.rows("SELECT action_id, state FROM action WHERE action_id = ?", [aid], con=con)[0]
        a["events"] = db.rows("SELECT seq, state, detail FROM action_event WHERE action_id = ? ORDER BY seq", [aid],
                              con=con)
    for e in a["events"]:
        e["detail"] = json.loads(e["detail"]) if isinstance(e["detail"], str) else (e["detail"] or {})
    return a


def epic(csn: str, claim_id: str) -> dict:
    return next(c for c in claims.list_claims(csn=csn, now=NOW)["claims"] if c["claim_id"] == claim_id)


def segments(x12: str) -> list[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def with_a_charge_line(claim: dict) -> dict:
    """The claim with one itemized facility charge when its account has none here yet (as the account's charge lines
    would give it), so the 837I can be built."""
    if any(ln["kind"] == "service" for ln in claim["lines"]):
        return claim
    return {**claim, "lines": claim["lines"] + [{"kind": "service", "seq": 1, "revenue_code": "0720", "code": None,
                                                 "code_raw": None, "units": 1, "charge": 1000.0,
                                                 "dos": claim["statement_from"], "change": None}]}


def c3_replacement() -> dict:
    """The replacement claim the case expects (expected.json, action c3-a01)."""
    exp = json.loads((paths.CASES / "c3-surgery" / "expected.json").read_text())
    return next(a for a in exp["actions"] if a["action_id"] == "c3-a01")["payload"]


# --- modes -------------------------------------------------------------------------------------------------------------
def test_update_a_claim_not_sent_yet(cdb):
    p = claims.preview(C5_FIX, now=NOW)
    c = p["claim"]
    assert p["mode"] == "update" and p["target"]["claim_id"] == "C5-837I-01" and p["target"]["status"] == "drafted"
    assert (c["claim_id"], c["version"], c["frequency"], c["type_of_bill"]) == ("C5-837I-01", 2, "1", "0111")
    after = [ln for ln in p["lines_after"] if ln["kind"] == "dx" and ln["change"] != "removed"]
    assert [ln["code"] for ln in after[:3]] == ["O14.14", "O62.1", "O72.1"]
    assert after[1]["poa"] == "N"
    assert {ch["kind"] for ch in p["changes"]} == {"replace", "resequence", "poa", "add"}
    assert {ch["finding_id"] for ch in p["changes"]} == {"c5-f01", "c5-f02", "c5-f03", "c5-f04"}
    removed = [ln for ln in p["lines_after"] if ln["change"] == "removed"]
    assert [ln["code"] for ln in removed] == ["O14.13"]
    x = segments(claim_docs.x12(with_a_charge_line(c), NOW))
    assert next(s for s in x if s.startswith("CLM*")).split("*")[5] == "11:A:1"
    assert not any(s.startswith("REF*F8") for s in x)


def test_a_pending_claim_is_updated_not_replaced(cdb):
    p = claims.preview({"csn": "9100000005", "record": "professional", "claim_id": "C5-837P-01", "apply": ["c5-f01"]},
                       now=NOW)
    assert p["target"]["claim_id"] == "C5-837P-01" and p["target"]["status"] == "pending"
    assert p["mode"] == "update" and p["claim"]["frequency"] == "1"
    assert p["ok"] is False and p["blocked"][0]["reason"] == "It changes the hospital claim, not the professional one."


def test_replace_a_paid_professional_claim(cdb):
    orig = epic("9100000003", "C3-837P-01")
    assert orig["status"] == "paid" and orig["payer_claim_number"]
    p = claims.preview(C3_REMOVE, now=NOW)
    c = p["claim"]
    assert p["mode"] == "replacement" and p["mode_label"] == "Replacement claim (frequency 7) for C3-837P-01 (paid)"
    assert "adjudicated" in p["mode_help"] and "rejected" in p["mode_help"] and "appeal" in p["mode_help"]
    assert (c["claim_id"], c["frequency"], c["original_claim_id"]) == ("C3-837P-01-R1", "7", "C3-837P-01")
    assert c["original_payer_claim_number"] == orig["payer_claim_number"]
    x = segments(p["document"]["x12"])
    clm = next(s for s in x if s.startswith("CLM*")).split("*")
    assert clm[1] == "C3-837P-01-R1" and clm[5].split(":")[2] == "7"
    assert f"REF*F8*{orig['payer_claim_number']}" in x
    assert [s.split("*")[1].split(":")[1] for s in x if s.startswith("SV1*")] == ["29881"]
    # The case's replacement: 29881 alone, now pointing to both diagnoses, at the allowed amount it expects.
    want = c3_replacement()
    live = [ln for ln in p["lines_after"] if ln["kind"] == "service" and ln["change"] != "removed"]
    assert [(ln["code"], ln["modifiers"], [c.replace(".", "") for c in ln["pointer_codes"]]) for ln in live] == \
        [(x["code"], x["modifiers"], x["dx"]) for x in want["lines"]]
    assert live[0]["change"] == "changed" and p["payment"]["after"] == want["expected_allowed"]
    assert next(s for s in x if s.startswith("SV1*")).split("*")[7] == "1:2"
    assert x[0].startswith("ISA*") and x[-1].startswith("IEA*") and x[2].startswith("ST*837*")
    se = next(s for s in x if s.startswith("SE*"))
    assert int(se.split("*")[1]) == x.index(se) - x.index(next(s for s in x if s.startswith("ST*"))) + 1
    html = p["document"]["html"]
    assert "CMS-1500" in html and "Simulated" in html and orig["payer_claim_number"] in html
    assert "<link" not in html and "<script" not in html and "src=" not in html
    edit = next(e for e in p["edits"] if e["name"] == "Original claim reference")
    assert edit["passed"] and orig["payer_claim_number"] in edit["note"]


def test_replace_a_paid_hospital_outpatient_claim(cdb):
    orig = epic("9100000002", "C2-837I-01")
    p = claims.preview({"csn": "9100000002", "record": "hospital", "add": ["k-9100000002-hospital-R051"]}, now=NOW)
    c = p["claim"]
    assert p["mode"] == "replacement" and c["type_of_bill"] == "0137" and c["frequency"] == "7"
    assert p["mode_label"] == "Replacement claim (0137) for C2-837I-01 (paid)"
    assert c["original_payer_claim_number"] == orig["payer_claim_number"]
    x = segments(p["document"]["x12"])
    assert next(s for s in x if s.startswith("CLM*")).split("*")[5] == "13:A:7"
    assert f"REF*F8*{orig['payer_claim_number']}" in x
    # One finding (the observation setting): J18.9 goes, R09.02 moves up, the three signs are added.
    assert [(ch["kind"], ch["finding_id"]) for ch in p["changes"]][:2] == [("remove", "c2-f01"), ("resequence", "c2-f01")]
    dx = [ln["code"] for ln in p["lines_after"] if ln["kind"] == "dx" and ln["change"] != "removed"]
    assert dx[0] == "R09.02" and {"R50.9", "R05.1", "R91.8"} <= set(dx) and "J18.9" not in dx
    assert "UB-04" in p["document"]["html"]


def test_a_new_claim_once_the_note_is_signed(cdb):
    with db.connect() as con:
        con.execute("UPDATE note SET status = 'signed', signed_ts = ? WHERE csn = '9100000004' AND status = 'unsigned'",
                    [NOW])
        con.execute("UPDATE code_line SET can_add = TRUE, can_add_reason = NULL WHERE csn = '9100000004' AND "
                    "on_claim = FALSE AND source_ref LIKE 'pro_charge:%'")
    body = {"csn": "9100000004", "record": "professional",
            "add": ["k-9100000004-professional-99214-8200000041", "k-9100000004-professional-G2211-8200000042"]}
    p = claims.preview(body, now=NOW)
    c = p["claim"]
    assert p["mode"] == "new" and p["target"] is None and p["mode_label"] == "Create a claim"
    assert c["claim_id"] == "C4-837P-01" and c["frequency"] == "1" and c["place_of_service"] == "11"
    svc = [ln for ln in p["lines_after"] if ln["kind"] == "service"]
    assert [ln["code"] for ln in svc] == ["99214", "G2211"] and all(ln["change"] == "added" for ln in svc)
    assert all(1 <= len(ln["pointers"]) <= 4 for ln in svc)
    assert p["payment"]["before"] == 0.0 and p["payment"]["after"] > 0
    assert p["payment"]["delta"] == p["payment"]["after"]
    out = claims.save(body, now=NOW)
    assert out["claim"]["claim_id"] == "C4-837P-01" and out["claim"]["created_here"] is True
    assert out["claim"]["status"] == "draft" and out["claim"]["mode"] == "new"


# --- guardrails ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("body, code, reason", [
    ({"csn": "9100000004", "record": "professional", "add": ["k-9100000004-professional-99214-8200000041"]},
     "99214", "Dr. Abernethy's note for this visit isn't signed yet."),
    ({"csn": "9100000001", "record": "hospital", "add": ["k-9100000001-hospital-A403"]},
     "A40.3", "Waits for Dr. Raghavan's answer to the query."),
    ({"csn": "9100000001", "record": "hospital", "apply": ["c1-f04"]}, "A41.9", "Waits for Dr. Raghavan's answer"),
    ({"csn": "9100000003", "record": "hospital", "add": ["k-9100000001-hospital-G9341"]},
     "G93.41", "It belongs to another encounter (9100000001), not this one."),
    ({"csn": "9100000003", "record": "professional", "apply": ["c5-f01"]}, "O14.14", "It belongs to another encounter"),
    ({"csn": "9100000002", "record": "professional", "apply": ["c2-f02"]}, "99285", "A coder reviews the level first"),
])
def test_lines_that_cant_go_on_a_claim_are_blocked_with_the_reason(cdb, body, code, reason):
    p = claims.preview(body, now=NOW)
    assert p["ok"] is False and len(p["blocked"]) == 1
    b = p["blocked"][0]
    assert b["code"] == code and b["reason"].startswith(reason)
    with pytest.raises(claims.ClaimError) as e:
        claims.save(body, now=NOW)
    assert e.value.status == 409 and e.value.error == "blocked"


def test_blocked_lines_dont_stop_the_others(cdb):
    body = {"csn": "9100000005", "record": "hospital",
            "add": ["k-9100000005-hospital-O721", "k-9100000005-hospital-D62"]}
    p = claims.preview(body, now=NOW)
    assert p["ok"] is True and [b["code"] for b in p["blocked"]] == ["D62"]
    assert p["blocked"][0]["finding_id"] == "c5-f05"
    assert [ch["finding_id"] for ch in p["changes"]] == ["c5-f04"]


# --- payment and edits ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("body, fids", [(C3_REMOVE, ["c3-f01"]), (C5_FIX, ["c5-f01", "c5-f02", "c5-f03", "c5-f04"])])
def test_repricing_agrees_with_the_findings(cdb, body, fids):
    p = claims.preview(body, now=NOW)
    pay = p["payment"]
    effect = round(sum(finding(f)["dollars_delta"] or 0 for f in fids), 2)
    assert effect != 0
    assert pay["delta"] == effect == pay["findings_effect"] and pay["agrees"] is True
    assert round(pay["after"] - pay["before"], 2) == effect
    assert p["claim"]["payment"]["expected"] == pay["after"]


def test_anesthesia_is_priced_from_the_minutes_on_its_code_line(cdb):
    timed = epic("9100000003", "C3-837P-02")
    assert [ln["code"] for ln in timed["lines"] if ln["kind"] == "service"] == ["01400"]
    assert timed["payment"]["expected"] > 0
    with db.connect() as con:
        con.execute("UPDATE code_line SET anesthesia_minutes = NULL WHERE source_ref = 'pro_charge:C3-PC-03'")
    untimed = epic("9100000003", "C3-837P-02")["payment"]
    assert untimed["expected"] is None
    assert untimed["basis"] == "Not priced: the anesthesia time for 01400 isn't on its code line."


def test_the_edits_that_ran_with_their_rule_versions(cdb):
    p = claims.preview(C5_FIX, now=NOW)
    by = {e["name"]: e for e in p["edits"]}
    assert set(by) == {"NCCI procedure-to-procedure", "MUE (units per day)", "Code valid on the date of service", "POA",
                       "Sequencing", "Itemized charges"}
    assert by["POA"]["status"] == by["Sequencing"]["status"] == "passed"
    assert by["Itemized charges"]["status"] == ("passed" if p["document"]["complete"] else "failed")
    assert by["POA"]["rules"][0]["rule_id"] == "GL-POA" and by["POA"]["rules"][0]["version"] == "FY2027"
    assert by["Code valid on the date of service"]["rules"][0]["rule_id"] == "CODESET-VALID-DATE"
    c3 = {e["name"]: e for e in claims.preview(C3_REMOVE, now=NOW)["edits"]}
    assert c3["NCCI procedure-to-procedure"]["status"] == "passed" and c3["NCCI procedure-to-procedure"]["passed"]
    assert c3["NCCI procedure-to-procedure"]["checked"] == ["29881"]
    assert c3["NCCI procedure-to-procedure"]["rules"][0]["rule_id"] == "NCCI-CH4-E6"
    assert c3["POA"]["status"] == "not_applicable" and c3["POA"]["passed"] is None


def test_edit_coverage_is_reported_and_unchecked_codes_never_pass(cdb):
    p = claims.preview({"csn": "9100000002", "record": "hospital", "add": ["k-9100000002-hospital-R051"]}, now=NOW)
    by = {e["name"]: e for e in p["edits"]}
    ncci = by["NCCI procedure-to-procedure"]
    # The ED visit and the infusions are covered by the E/M beside drug administration rule; the labs aren't.
    assert {"99284", "96365"} <= set(ncci["checked"]) and "85025" in ncci["not_checked"]
    assert ncci["status"] == "partial" and ncci["passed"] is None and "Not checked" in ncci["note"]
    assert "NCCI-CH11-B8" in [r["rule_id"] for r in ncci["rules"]]
    mue = by["MUE (units per day)"]
    assert mue["checked"] == ["99284"] and mue["passed"] is None and "G0378" in mue["not_checked"]
    for e in p["edits"]:
        assert e["passed"] is not True or not e["not_checked"], e["name"]


# --- save, submit, discard -----------------------------------------------------------------------------------------------
def test_save_accepts_the_finding_and_finishes_its_action(cdb, events):
    before = action("c3-a01")
    assert before["state"] == "drafted"
    out = claims.save(C3_REMOVE, now=NOW)
    c = out["claim"]
    assert (c["claim_id"], c["status"], c["created_here"], c["mode"]) == ("C3-837P-01-R1", "draft", True, "replacement")
    assert out["accepted"] == [{"finding_id": "c3-f01", "action_id": "c3-a01",
                                "status_label": "Accepted, on draft claim C3-837P-01-R1"}]
    a = action("c3-a01")
    assert a["state"] == "done"
    assert [e["state"] for e in a["events"][len(before["events"]):]] == ["approved", "submitted", "acknowledged", "done"]
    assert all(e["detail"]["claim_id"] == "C3-837P-01-R1" for e in a["events"][len(before["events"]):])
    with db.connect(read_only=True) as con:
        link = db.rows("SELECT finding_id, claim_id, claim_status, action_id FROM claim_link", con=con)
    assert link == [{"finding_id": "c3-f01", "claim_id": "C3-837P-01-R1", "claim_status": "draft", "action_id": "c3-a01"}]
    listed = {x["claim_id"]: x for x in claims.list_claims(csn="9100000003", now=NOW)["claims"]}
    assert listed["C3-837P-01"]["replaced_by"] == "C3-837P-01-R1"
    draft = listed["C3-837P-01-R1"]
    assert draft["created_here"] and draft["original_claim_id"] == "C3-837P-01"
    assert [(ch["finding_id"], ch["code_row_id"]) for ch in draft["changes"]] == [
        ("c3-f01", "k-9100000003-professional-29877-8200000032")]
    assert draft["documents"]["x12"] == "/api/claims/C3-837P-01-R1/document?format=x12"
    assert ("claim", "C3-837P-01-R1", "draft") in [(ev, d.get("claim_id"), d.get("status")) for ev, d in events]
    assert ("action", "c3-a01", "done") in [(ev, d.get("action_id"), d.get("state")) for ev, d in events]
    # Saving again with the same line changes nothing: the finding is already on the draft.
    again = claims.preview(C3_REMOVE, now=NOW)
    assert again["ok"] is False and again["blocked"][0]["reason"].startswith("Already")


def test_a_draft_grows_and_its_action_finishes_when_all_its_findings_are_on(cdb):
    full = claims.preview(C5_FIX, now=NOW)
    first = claims.save({**C5_FIX, "add": C5_FIX["add"][:2]}, now=NOW)
    assert first["claim"]["claim_id"] == "C5-837I-01" and first["claim"]["version"] == 2
    assert {x["finding_id"] for x in first["accepted"]} == {"c5-f01", "c5-f02", "c5-f03"}
    assert action("c5-a02")["state"] == "drafted"  # O72.1 (c5-f04) isn't on the claim yet
    second = claims.save({**C5_FIX, "add": C5_FIX["add"][2:]}, now=NOW + dt.timedelta(minutes=1))
    c = second["claim"]
    assert (c["claim_id"], c["version"]) == ("C5-837I-01", 2)
    assert {ch["finding_id"] for ch in c["changes"]} == {"c5-f01", "c5-f02", "c5-f03", "c5-f04"}
    assert second["accepted"] == [{"finding_id": "c5-f04", "action_id": "c5-a02",
                                   "status_label": "Accepted, on draft claim C5-837I-01 v2"}]
    assert action("c5-a02")["state"] == "done"
    assert [h["event"] for h in c["history"]] == ["saved", "saved"]
    assert c["payment"]["expected"] == full["payment"]["after"]
    assert [ln["code"] for ln in c["lines"] if ln["kind"] == "dx" and ln["change"] != "removed"] == \
        [ln["code"] for ln in full["lines_after"] if ln["kind"] == "dx" and ln["change"] != "removed"]


def test_discard_puts_back_what_saving_changed(cdb, events):
    before = action("c3-a01")
    claims.save(C3_REMOVE, now=NOW)
    out = claims.discard("C3-837P-01-R1", now=NOW + dt.timedelta(minutes=1))
    assert out["discarded"] is True and out["restored"][0]["action_id"] == "c3-a01"
    after = action("c3-a01")
    assert after["state"] == "drafted" and len(after["events"]) == len(before["events"])
    assert finding("c3-f01")["status"] == "open"
    with db.connect(read_only=True) as con:
        assert db.scalar("SELECT claim_status FROM claim_link WHERE finding_id = 'c3-f01'", con=con) == "discarded"
    ids = [c["claim_id"] for c in claims.list_claims(csn="9100000003", now=NOW)["claims"]]
    assert "C3-837P-01-R1" not in ids
    assert claims.preview(C3_REMOVE, now=NOW)["ok"] is True
    with pytest.raises(claims.ClaimError) as e:
        claims.discard("C3-837P-01-R1", now=NOW)
    assert e.value.status == 404


def test_submit_then_the_clearinghouse_and_the_payer_answer(cdb, events):
    allowed = claims.preview(C3_REMOVE, now=NOW)["payment"]["after"]
    orig = epic("9100000003", "C3-837P-01")["payment"]
    paid = round(allowed * round(orig["paid"] / orig["expected"], 4), 2)
    claims.save(C3_REMOVE, now=NOW)
    s = claims.submit("C3-837P-01-R1", now=NOW)["claim"]
    assert s["status"] == "submitted"
    with pytest.raises(claims.ClaimError) as e:
        claims.discard("C3-837P-01-R1", now=NOW)
    assert e.value.status == 409
    t = NOW
    for _ in range(8):
        t += dt.timedelta(days=1)
        claims.tick(now=t)
    c = claims.get_claim("C3-837P-01-R1")
    assert c["status"] == "paid"
    assert [h["event"] for h in c["history"]] == ["saved", "submitted", "999", "277CA", "835"]
    # The payer pays its usual share of the new allowed amount and takes back what it paid on the original.
    assert c["payment"]["expected"] == allowed and c["payment"]["paid"] == paid < allowed
    assert paid == c3_replacement()["expected_paid"]
    last = c["history"][-1]
    assert last["net"] == round(paid - orig["paid"], 2) < 0 and "recovered" in last["text"]
    assert c["payer_claim_number"] and c["payer_claim_number"] != c["original_payer_claim_number"]
    with db.connect(read_only=True) as con:
        assert db.scalar("SELECT claim_status FROM claim_link WHERE finding_id = 'c3-f01'", con=con) == "paid"
    steps = [d.get("step") for ev, d in events if ev == "claim" and d.get("claim_id") == "C3-837P-01-R1"]
    assert steps[-3:] == ["999", "277ca", "835"]


def test_a_claim_failing_an_edit_isnt_sent(cdb, monkeypatch):
    real = claims.run_edits

    def failing(*a, **kw):
        return real(*a, **kw) + [{"name": "MUE (units per day)", "status": "failed", "ran": True, "passed": False,
                                  "note": "99214 is billed 2 units on one day", "rule_id": "NCCI-UNITS-PER-DAY",
                                  "rules": []}]
    monkeypatch.setattr(claims, "run_edits", failing)
    claims.save(C3_REMOVE, now=NOW)
    with pytest.raises(claims.ClaimError) as e:
        claims.submit("C3-837P-01-R1", now=NOW)
    assert e.value.status == 409 and e.value.error == "not_ready" and "2 units" in str(e.value)
    assert claims.get_claim("C3-837P-01-R1")["status"] == "draft"


def test_the_reset_clears_the_claims_made_here(cdb):
    claims.save(C3_REMOVE, now=NOW)
    claims.save(C5_FIX, now=NOW)
    spec = importlib.util.spec_from_file_location("ccc_build_actions", paths.BUILD / "build_actions.py")
    ba = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ba)
    with db.connect() as con:
        out = ba.reset(con, cases_only=True)
        assert out["claims_removed"] == 2
        assert db.scalar("SELECT count(*) FROM claim_work", con=con) == 0
        assert db.scalar("SELECT count(*) FROM claim_link", con=con) == 0


# --- the API -------------------------------------------------------------------------------------------------------------
def test_the_routes(cdb):
    import server

    with TestClient(server.app) as client:
        assert server.sse.runtime["modules"].get("api_claims") == "ok"
        lst = client.get("/api/claims?pat=Z1003261").json()
        assert {"C3-837I-01", "C3-837P-01", "C3-837P-02"} <= {c["claim_id"] for c in lst["claims"]}
        c = next(c for c in lst["claims"] if c["claim_id"] == "C3-837P-01")
        assert c["status"] == "paid" and c["history"][-1]["event"] == "835" and c["simulated"] is True
        assert all(ln.get("code_row_id") for ln in c["lines"])
        p = client.post("/api/claims/preview", json=C3_REMOVE).json()
        assert p["mode"] == "replacement" and set(p["document"]) == {"html", "x12", "complete"}
        assert client.post("/api/claims/preview", json={"record": "hospital"}).status_code == 400
        saved = client.post("/api/claims/save", json=C3_REMOVE)
        assert saved.status_code == 200 and saved.json()["claim"]["claim_id"] == "C3-837P-01-R1"
        assert client.post("/api/claims/save", json=C3_REMOVE).status_code == 409
        doc = client.get("/api/claims/C3-837P-01-R1/document?format=html")
        assert doc.status_code == 200 and doc.headers["content-type"].startswith("text/html")
        x = client.get("/api/claims/C3-837P-01-R1/document?format=x12")
        assert x.status_code == 200 and x.text.startswith("ISA*")
        assert client.get("/api/claims/C3-837P-01/document?format=x12").text.count("SV1*") == 2
        assert client.get("/api/claims/C3-837P-01-R1/document?format=pdf").status_code == 400
        assert client.get("/api/claims/NOPE/document").status_code == 404
        assert client.get("/api/claims/C3-837P-01-R1").json()["status"] == "draft"
        assert client.post("/api/claims/C3-837P-01-R1/approve", json={"reviewer": "Dana Whitfield"}).status_code == 409
        assert client.post("/api/claims/C3-837P-01-R1/submit").json()["claim"]["status"] == "submitted"
        assert client.post("/api/claims/C3-837P-01-R1/discard").status_code == 409
        assert client.post("/api/claims/C3-837P-01/submit").status_code == 404


# --- the review's checks: partial selections, the claim a finding belongs to, release ---------------------------------
def test_dependent_corrections_travel_together(cdb):
    # Making O14.14 principal needs O14.14 on the claim, and O62.1's POA moves with it out of first place.
    p = claims.preview({"csn": "9100000005", "record": "hospital", "apply": ["c5-f02"]}, now=NOW)
    assert p["ok"] is True
    assert {x["finding_id"] for x in p["pulled_in"]} == {"c5-f01", "c5-f03"}
    assert all(x["text"].startswith("Also ") for x in p["pulled_in"])
    dx = [ln for ln in p["lines_after"] if ln["kind"] == "dx" and ln["change"] != "removed"]
    assert (dx[0]["code"], dx[1]["code"], dx[1]["poa"]) == ("O14.14", "O62.1", "N")
    # The O62.1 line alone carries both of its issues and brings O14.14 with them.
    row = claims.preview({"csn": "9100000005", "record": "hospital", "add": ["k-9100000005-hospital-O621"]}, now=NOW)
    assert [x["finding_id"] for x in row["pulled_in"]] == ["c5-f01"]
    assert {c["kind"] for c in row["changes"]} == {"replace", "resequence", "poa"}
    # Replacing O14.13 alone is a correction of its own, but the claim then fails sequencing until O14.14 is first.
    alone = claims.preview({"csn": "9100000005", "record": "hospital", "apply": ["c5-f01"]}, now=NOW)
    seq = next(e for e in alone["edits"] if e["name"] == "Sequencing")
    assert alone["ok"] is True and alone["pulled_in"] == []
    assert seq["status"] == "failed" and "O62.1 is the principal diagnosis" in seq["note"]
    assert seq["finding_ids"] == ["c5-f02"] and not INTERNAL.search(seq["note"])
    assert "GL-CH15-PDX-DELIVERY" in [r["rule_id"] for r in seq["rules"]]


def test_severe_sepsis_brings_its_organ_dysfunction_or_is_blocked(cdb):
    body = {"csn": "9100000001", "record": "hospital", "add": ["k-9100000001-hospital-R6520"]}
    p = claims.preview(body, now=NOW)
    assert {x["finding_id"] for x in p["pulled_in"]} == {"c1-f01", "c1-f02"}
    assert all("I.C.1.d.1.b" in x["text"] and x["rule_id"] == "GL-CH1-SEVERE-SEPSIS" for x in p["pulled_in"])
    assert {"R65.20", "G93.41", "N17.9"} <= {ln["code"] for ln in p["lines_after"] if ln["kind"] == "dx"}
    # With one organ dysfunction chosen, the other documented one still comes: each is coded with severe sepsis.
    both = claims.preview({**body, "add": body["add"] + ["k-9100000001-hospital-N179"]}, now=NOW)
    assert [x["finding_id"] for x in both["pulled_in"]] == ["c1-f01"]
    with db.connect() as con:
        con.execute("UPDATE finding SET status = 'dismissed' WHERE finding_id IN ('c1-f01', 'c1-f02')")
    blocked = claims.preview(body, now=NOW)
    assert blocked["ok"] is False and blocked["pulled_in"] == []
    assert blocked["blocked"][0]["finding_id"] == "c1-f03"
    assert blocked["blocked"][0]["reason"].startswith("Severe sepsis needs its acute organ dysfunction coded with it")


def test_a_finding_goes_only_on_the_claim_that_carries_its_line(cdb):
    body = {**C3_REMOVE, "claim_id": "C3-837P-02"}
    p = claims.preview(body, now=NOW)
    assert p["ok"] is False and p["changes"] == []
    assert p["blocked"][0]["reason"] == "It is on claim C3-837P-01 (Line 2), not C3-837P-02."
    assert p["reason"].startswith("Nothing in the selection changes claim C3-837P-02.")
    with pytest.raises(claims.ClaimError) as e:
        claims.save(body, now=NOW)
    assert e.value.status == 409 and e.value.error == "blocked"
    # Without a claim named, it goes on the claim that carries it.
    assert claims.preview(C3_REMOVE, now=NOW)["target"]["claim_id"] == "C3-837P-01"


def test_a_bill_hold_or_an_open_query_stops_the_release(cdb):
    out = claims.save({"csn": "9100000001", "record": "hospital", "add": ["k-9100000001-hospital-G9341"]}, now=NOW)
    cid = out["claim"]["claim_id"]
    with db.connect() as con:
        con.execute("UPDATE action SET state = 'acknowledged' WHERE action_id = 'c1-a01'")  # the bill hold is placed
    with pytest.raises(claims.ClaimError) as e:
        claims.submit(cid, now=NOW)
    reasons, blockers = e.value.reasons, {b["kind"]: b for b in e.value.blockers}
    assert e.value.error == "not_ready" and e.value.payload()["reasons"] == reasons
    assert blockers["bill_hold"]["action_id"] == "c1-a01"
    assert blockers["bill_hold"]["text"].startswith(f"A bill hold is on claim {cid}; it releases once ")
    assert blockers["query"]["finding_id"] == "c1-f04" and "answered" in blockers["query"]["text"]  # the open query
    # The sentences carry no internal ids; what they refer to sits beside them.
    assert not any(INTERNAL.search(r) for r in reasons + [str(e.value)])
    with db.connect() as con:
        con.execute("UPDATE action SET state = 'done' WHERE action_id = 'c1-a01'")  # released
    with pytest.raises(claims.ClaimError) as e:
        claims.submit(cid, now=NOW)
    assert {b["kind"] for b in e.value.blockers} >= {"query"} and "bill_hold" not in {b["kind"] for b in e.value.blockers}
    assert claims.get_claim(cid)["status"] == "draft"


def test_a_correction_that_raises_payment_needs_a_second_review(cdb):
    # Stanley's ED charge went out as 99285; Dr. Whitlock documented 45 minutes of critical care, so 99291 (c1-f06).
    # The command center's 837 for it (c1-a04) is billed from the emergency room (23), as the claim builder's claim is:
    # the drafter reads the engines' per-line place of service, and --refresh-text corrects a draft written before.
    from ccc.actions import context, drafters, engine, refresh
    builder = epic("9100000001", "C1-837P-01")["place_of_service"]
    with db.connect() as con:
        p = engine.get_action("c1-a04", con=con)["payload"]
        p = {**{k: v for k, v in p.items() if k != "place_of_service"},
             "lines": [{k: v for k, v in ln.items() if k != "place_of_service"} for ln in p["lines"]],
             "x12": re.sub(r"(CLM\*C1-837P-01\*[^*]*\*\*\*)\d+(?=:B:7)", r"\g<1>21", p["x12"])}
        con.execute("UPDATE action SET payload = ? WHERE action_id = 'c1-a04'", [json.dumps(p)])
        assert refresh.refresh(con)["fields"]["place_of_service"] == 1
        ctx = context.load("9100000001", con)
    claim = next(c for c in ctx.claims if c["claim_id"] == "C1-837P-01")
    for x in (engine.get_action("c1-a04")["payload"],
              drafters.draft_replacement(ctx, claim, [finding("c1-f06")], NOW)["payload"]):
        assert x["place_of_service"] == builder == "23" and [ln["place_of_service"] for ln in x["lines"]] == ["23"]
        assert "CLM*C1-837P-01*" in x["x12"] and "***23:B:7*" in x["x12"]
    body = {"csn": "9100000001", "record": "professional", "apply": ["c1-f06"]}
    p = claims.preview(body, now=NOW)
    assert p["mode"] == "replacement" and p["claim"]["original_claim_id"] == "C1-837P-01"
    assert p["payment"]["delta"] == finding("c1-f06")["dollars_delta"] > 0 and p["payment"]["agrees"] is True
    assert p["second_review"]["required"] and "raises the expected payment" in p["second_review"]["reason"]
    saved = claims.save(body, now=NOW)["claim"]
    assert (saved["status"], saved["status_label"]) == ("needs_second_review", "Needs second review")
    # Saving is the first approval: the replacement-claim action waits, labelled the same way in the command center.
    a = engine.get_action("c1-a04")
    assert a["state"] == "drafted" and a["status_label"] == "Needs second review"
    assert a["events"][-1]["detail"]["approval"] == 1 and a["events"][-1]["detail"]["via"] == "claim builder"
    first = a["second_review"]["first_approval"]
    assert (first["via"], first["claim_id"]) == ("claim builder", saved["claim_id"])
    assert f"draft claim {saved['claim_id']} in Patient 360's claim builder" in a["next_step"]
    with pytest.raises(engine.IllegalTransition):
        engine.act("c1-a04", "approve", by="Coding supervisor (Simulated)", role="Coding supervisor", now=NOW)
    with pytest.raises(claims.ClaimError) as e:
        claims.submit(saved["claim_id"], now=NOW)
    assert e.value.error == "not_ready" and e.value.blockers[0]["kind"] == "second_review"
    with pytest.raises(claims.ClaimError) as e:
        claims.approve(saved["claim_id"], reviewer="Coding analyst (Simulated)", now=NOW)  # the person who saved it
    assert e.value.status == 409
    ok = claims.approve(saved["claim_id"], reviewer="Coding supervisor (Simulated)", role="Coding supervisor",
                        now=NOW)["claim"]
    assert ok["status"] == "draft" and ok["history"][-1]["event"] == "approved"
    a = engine.get_action("c1-a04")
    approved = next(e for e in a["events"] if e["state"] == "approved")
    assert a["state"] == "done" and approved["detail"]["approval"] == 2
    assert claims.submit(saved["claim_id"], now=NOW)["claim"]["status"] == "submitted"
    # The replacement names the payer as the original claim does (Clarity's PAYOR_NAME), in the API, the documents
    # and the history the clearinghouse and the payer write.
    name = epic("9100000001", "C1-837P-01")["payer"]
    with db.connect(read_only=True) as con:
        assert name == db.scalar("SELECT name FROM payer WHERE payer_id = ?", [saved["payer_id"]], con=con)
    for t in range(1, 6):
        claims.tick(now=NOW + dt.timedelta(days=t))
    sent = claims.get_claim(saved["claim_id"])
    assert sent["payer"] == name and f"NM1*PR*2*{name.upper()}*" in claims.document(saved["claim_id"], "x12")
    assert name in claims.document(saved["claim_id"], "html")
    assert [h["event"] for h in sent["history"] if name in h["text"]] == ["277CA", "835"]


def test_a_replacement_waits_for_the_payer_to_adjudicate_the_original(cdb, monkeypatch):
    monkeypatch.setattr(claims, "exported_remits", lambda: {})
    with db.connect() as con:
        con.execute("UPDATE claim SET status = 'submitted' WHERE claim_id = 'C3-837P-01'")
        con.execute("DELETE FROM remit WHERE claim_id = 'C3-837P-01'")
    p = claims.preview(C3_REMOVE, now=NOW)
    assert p["ok"] is False and "hasn't been adjudicated" in p["reason"]


# --- documents -----------------------------------------------------------------------------------------------------------
def test_a_facility_claim_without_itemized_charges_is_incomplete(cdb):
    c = claims.preview({"csn": "9100000006", "record": "hospital", "add": ["k-9100000006-hospital-Z3801"]},
                       now=NOW)["claim"]
    bare = {**c, "lines": [ln for ln in c["lines"] if ln["kind"] != "service"]}
    assert claim_docs.complete(bare) is False
    assert claim_docs.x12(bare, NOW).startswith("Incomplete: no itemized charges.")
    assert "Incomplete: no itemized charges." in claim_docs.html(bare)
    enc = claims.Encounter("9100000006", db.connect(read_only=True))
    edit = next(e for e in claims.run_edits(enc, "837I", bare["lines"], bare) if e["name"] == "Itemized charges")
    assert edit["status"] == "failed" and edit["note"].startswith("Incomplete: no itemized charges.")


def test_the_837i_structure(cdb):
    c = with_a_charge_line(claims.preview(C5_FIX, now=NOW)["claim"])
    x = segments(claim_docs.x12(c, NOW))
    hi = [s for s in x if s.startswith("HI*")]
    assert hi[0] == "HI*ABK:O1414:::::::Y" and hi[1].startswith("HI*ABJ:") and hi[2].startswith("HI*ABF:O621")
    assert any(s.startswith("HI*BBR:") and "*" not in s[3:] for s in hi) and any(s.startswith("HI*BBQ:") for s in hi)
    assert any(s.startswith("NM1*72*1*") for s in x)  # the cesarean's operating physician (loop 2310B)
    sub = x.index(next(s for s in x if s.startswith("NM1*IL*")))
    assert x[sub + 1].startswith("N3*") and x[sub + 2].startswith("N4*") and x[sub + 3].startswith("DMG*")
    html = claim_docs.html(c)
    assert '<span class="fl">56 Billing provider NPI</span>' in html and '<span class="fl">77 Operating</span>' in html
    assert '<span class="fl">33a Billing provider NPI</span>' in claims.document("C3-837P-01", "html")
    baby = with_a_charge_line(claims.preview({"csn": "9100000006", "record": "hospital",
                                              "add": ["k-9100000006-hospital-Z3801"]}, now=NOW)["claim"])
    assert (baby["admission"]["type"], baby["admission"]["source"]) == ("4", "5")
    assert "CL1*4*5*01" in segments(claim_docs.x12(baby, NOW))


def test_anesthesia_reports_minutes(cdb):
    x = segments(claims.document("C3-837P-02", "x12"))
    sv1 = next(s for s in x if s.startswith("SV1*"))
    assert sv1.split("*")[3:5] == ["MJ", "70"]
    assert "70 min" in claims.document("C3-837P-02", "html")


def test_a_claim_spanning_visits_is_listed_once_and_whole(cdb):
    lst = claims.list_claims(pat_id="Z1009001", now=NOW)["claims"]
    pkg = [c for c in lst if c["claim_id"] == "C5-837P-01"]
    assert len(pkg) == 1
    svc = [ln for ln in pkg[0]["lines"] if ln["kind"] == "service"]
    # The global maternity package carries the prenatal visit's 0500F beside the delivery's 59510, each with its date
    # and its own place of service.
    assert {"59510", "0500F"} <= {ln["code"] for ln in svc}
    prenatal = next(ln for ln in svc if ln["code"] == "0500F")
    assert prenatal["dos"] < pkg[0]["statement_to"] and prenatal["place_of_service"] == "11"
    x = segments(claims.document("C5-837P-01", "x12"))
    assert sum(s.startswith("SV1*") for s in x) == len(svc) and f"DTP*472*D8*{prenatal['dos'].replace('-', '')}" in x


def test_claim_lines_match_code_lines_on_code_when_the_lines_were_renumbered(cdb):
    """Code lines written before the account's lines were renumbered (a line inserted): each claim line still gets the
    code line of its own code, and a line no code line describes gets none."""
    before = {ln["seq"]: (ln["code"], ln["code_row_id"]) for ln in epic("9100000002", "C2-837I-01")["lines"]
              if ln["kind"] == "service"}
    codes = [c for c, _ in before.values()]
    # A line in the second half whose code is on no other line, as if the code lines were written before it was posted.
    inserted = next(seq for seq in sorted(before)[len(before) // 2:] if codes.count(before[seq][0]) == 1)
    with db.connect() as con:
        rows = db.rows("SELECT code_row_id, source_ref FROM code_line WHERE csn = '9100000002' AND source_ref LIKE "
                       "'account_lines:%'", con=con)
        for r in rows:
            n = int(r["source_ref"].split("#")[1])
            if n == inserted:
                con.execute("DELETE FROM code_line WHERE code_row_id = ?", [r["code_row_id"]])
            elif n > inserted:
                con.execute("UPDATE code_line SET source_ref = ? WHERE code_row_id = ?",
                            [r["source_ref"].split("#")[0] + f"#{n - 1}", r["code_row_id"]])
    after = {ln["seq"]: (ln["code"], ln["code_row_id"]) for ln in epic("9100000002", "C2-837I-01")["lines"]
             if ln["kind"] == "service"}
    assert after[inserted][1] is None
    assert {seq: rid for seq, (_, rid) in after.items() if seq != inserted} == \
        {seq: rid for seq, (_, rid) in before.items() if seq != inserted}
    ids = [rid for _, rid in after.values() if rid]
    assert len(ids) == len(set(ids))


def test_the_fabric_snapshot_makes_only_dry_runs_and_keeps_its_keys(cdb):
    """build/claim_snapshot.py reads the claims API with its dry runs only: save, submit, approve, discard and anything
    else are refused before they are sent, and nothing is saved. An entry's key is the same whatever order the
    selection or the lines come in, and a packed file unpacks to the same snapshot."""
    import server

    snap = testing._build_module("claim_snapshot")
    with TestClient(server.app) as client:
        def send(method: str, path: str, body):
            r = client.request(method, path, json=body)
            return r.status_code, r.text

        api = snap.Api(send=send)
        for method, path in (("POST", "/api/claims/save"), ("POST", "/api/claims/C3-837P-01/submit"),
                             ("POST", "/api/claims/C3-837P-01/approve"), ("POST", "/api/claims/C3-837P-01/discard"),
                             ("GET", "/api/actions"), ("GET", "/api/claims/C3-837P-01"),
                             ("POST", "/api/claims/preview/../save"), ("GET", "/api/claims/preview")):
            with pytest.raises(snap.DryRunOnly):
                api.call(method, path, {})
        assert api.calls == []
        with db.connect(read_only=True) as con:
            codes = db.rows("SELECT * FROM code_line WHERE pat_id = 'Z1003261'", con=con)
            actions = [{**a, "pat_id": "Z1003261"} for a in db.rows(
                "SELECT action_id, kind, finding_ids FROM action WHERE case_id = 'c3-surgery'", con=con)]
        findings = [{"finding_id": f, "pat_id": r["pat_id"], "csn": r["csn"], "record": r["record"],
                     "claim_id": r.get("claim_id"), "is_open": True} for r in codes for f in snap._split(r["finding_ids"])]
        out = snap.patient(api, "Z1003261", codes, findings, actions)
    assert {(m, snap._route(p)) for m, p in api.calls} == {
        ("GET", "/api/claims"), ("POST", "/api/claims/preview"), ("GET", "/api/claims/{id}/document")}
    assert any(e["preview"].get("ok") for e in out["entries"]) and all(c["document"]["x12"] for c in out["claims"])
    with db.connect(read_only=True) as con:
        assert db.scalar("SELECT count(*) FROM claim_work", con=con) == 0
    keys = [e["key"] for e in out["entries"]]
    assert [r["key"] for r in snap.requests_for("Z1003261", codes[::-1], findings[::-1], actions[::-1],
                                                out["claims"])] == keys
    body = {"record": "professional", "csn": "9100000003", "add": ["k-2", "k-1"], "apply": ["f-2", "f-1", "f-2"]}
    assert snap.key(body) == snap.key({**body, "add": ["k-1", "k-2"], "apply": ["f-1", "f-2"]}) == \
        "professional|9100000003|k-1,k-2|f-1,f-2"
    packed = snap.pack(out)
    objects = packed.pop("objects")
    assert snap.unref(packed, objects) == out and objects
    assert len(json.dumps(packed)) + len(json.dumps(objects)) < len(json.dumps(out))
