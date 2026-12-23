"""Actions on the five reference cases: drafting, compliant queries, c3's lifecycle, c5's birth certificate due date,
Auto-mode veto timing, follow-ups from answers, reversal, idempotency and the events published."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil

import pytest

import ccc
from ccc import db, paths, rules
from ccc.actions import clock, context, drafters, engine, findings, lifecycle, llm, policy, queries, testing, titles
from ccc.actions.lifecycle import Blocked
from ccc.actions.states import IllegalTransition

NOW = dt.datetime(2026, 12, 14, 12, 0, 0)
T0 = dt.datetime(2026, 12, 14, 13, 0, 0)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("actions") / "template.duckdb"
    old = {k: os.environ.get(k) for k in ("CCC_DB", "CCC_SIMULATION_DIR")}
    os.environ["CCC_DB"] = str(path)
    try:
        summary = testing.reference_db(path, NOW)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return path, summary


@pytest.fixture
def adb(template, tmp_path, monkeypatch):
    p = tmp_path / "coding.duckdb"
    shutil.copyfile(template[0], p)
    monkeypatch.setenv("CCC_DB", str(p))
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(template[0].parent / "simulation"))
    return p


@pytest.fixture
def events():
    got: list[tuple[str, dict]] = []

    def sink(ev, data):
        got.append((ev, data))
    ccc.add_sink(sink)
    yield got
    ccc.remove_sink(sink)


def case_file(case: str, name: str) -> dict:
    return json.loads((paths.CASES / case / name).read_text())


def query_options(case: str, query_id: str) -> list[str]:
    return next(q["options"] for q in case_file(case, "expected.json")["queries"] if q["query_id"] == query_id)


def scripted_answer(case: str, action_id: str) -> str:
    """The option the simulated provider picks for this query (simulation.json)."""
    return next(r["answer"]["option"] for a in case_file(case, "simulation.json")["actions"]
                if a["action_id"] == action_id for at in a["attempts"] for r in at["responses"] if r.get("answer"))


def expected_codes(case: str, csn: str) -> list[str]:
    return [c["code"] for c in case_file(case, "expected.json")["codes"][csn]["expected"]]


def c3_facts() -> dict:
    """c3's payer claim numbers and 835 amounts as its case files script them."""
    sim = next(a for a in case_file("c3-surgery", "simulation.json")["actions"] if a["action_id"] == "c3-a01")
    remit = next(r["remit"] for at in sim["attempts"] for r in at["responses"] if r.get("remit"))
    claims = {c["claim_id"]: c for c in case_file("c3-surgery", "case.json")["claims"]}
    with db.reader() as con:
        payer = db.rows("SELECT coalesce(short, name) AS p FROM payer WHERE payer_id = ?",
                        [claims["C3-837P-01"]["payer_id"]], con=con)[0]["p"]
    return {"pcn": sim["attempts"][1]["when"]["ref_f8"], "payer": payer,
            "new_pcn": next(c["payer_claim_number"] for c in remit["claims"] if c["clp02"] == "1"),
            "void_pcn": claims["C3-837P-02"]["payer_claim_number"], "original_paid": remit["original_paid"],
            "new_paid": remit["new_paid"], "net": remit["net"], "billed": claims["C3-837P-01"]["billed"]}


def expected_actions() -> dict[str, dict]:
    out = {}
    for d in sorted(paths.CASES.glob("c[0-9]-*")):
        for a in json.loads((d / "expected.json").read_text())["actions"]:
            out[a["action_id"]] = a
    return out


def run(t: dt.datetime, seconds: int) -> dt.datetime:
    for _ in range(seconds):
        t += dt.timedelta(seconds=1)
        engine.tick(now=t)
    return t


def states_of(*ids: str) -> dict[str, str]:
    return {i: engine.get_action(i)["state"] for i in ids}


# --- drafting ----------------------------------------------------------------------------------------------------------
def test_reference_actions_match_the_cases(adb, template):
    exp = expected_actions()
    got = {a["action_id"]: a for a in engine.list_actions(limit=500)["items"]}
    assert set(got) == set(exp)
    for aid, e in exp.items():
        a = got[aid]
        assert (a["kind"], a["tier"], a["target_system"], a["state"]) == (e["kind"], e["tier"], e["target_system"],
                                                                          "drafted"), aid
        if a["kind"] == "quality_fix":
            # The QRDA I correction goes to CMS HQR; the Epic record it corrects at the source is in the payload.
            assert a["payload"]["source_record"] == e["payload"]["source_record"]
        assert sorted(a["finding_ids"]) == sorted(e["finding_ids"]), aid
        assert a["events"][0]["state"] == "drafted" and a["receipt"]["checks"] and a["receipt"]["inputs"] is not None
    assert template[1]["blocked"] == 0 and not template[1]["cases_without_findings"]


def test_c5_birth_certificate_correction_is_due_19_december(adb):
    a = engine.get_action("c5-a05")
    p = a["payload"]
    assert a["kind"] == "birth_certificate_correction" and a["target_system"] == "ncdave:facility_worksheet"
    # Days left count from the due date to today, as the finding counts them (4 on 15 December).
    left = (dt.date(2026, 12, 19) - clock.now().date()).days
    assert p["due_date"] == "2026-12-19" and p["days_left"] == left == a["due"]["days_left"]
    assert a["due"] == {"date": "2026-12-19", "label": "Birth certificate due", "days_left": left}
    assert p["field"] == "maternal_morbidity.maternal_transfusion"
    assert p["current_value"] is False and p["chart_value"] is True
    assert "red blood cells" in p["chart_evidence"] and "19 December" in a["summary"]


def test_a_signed_document_is_corrected_by_its_author(adb, events):
    """Alyssa's parity is wrong in the signed delivery summary, so its author is asked for an addendum in In Basket
    (never a direct edit); the simulated author opens it and signs the addendum (simulation.json)."""
    a = engine.get_action("c5-a04")
    p = a["payload"]
    assert (a["kind"], a["target_system"], p["request"], p["note_id"]) == ("quality_fix", "epic:inbasket", "addendum",
                                                                          "c5-n08")
    assert a["summary"] == expected_actions()["c5-a04"]["summary"] and p["simulated"] is True
    assert a["query_text"].startswith("To: Lauren Castellano, MD\nSubject: Addendum request for your delivery summary")
    assert "addendum" in a["epic_step"] and any("never edited directly" in c["label"] for c in a["receipt"]["checks"])
    engine.act("c5-a04", "approve", now=T0)
    assert engine.get_action("c5-a04")["who_acts"] == "Dr. Castellano"
    run(T0, 40)
    a = engine.get_action("c5-a04")
    seq = [e["state"] for e in a["events"]]
    assert [x for i, x in enumerate(seq) if i == 0 or x != seq[i - 1]] == expected_actions()["c5-a04"]["expected_sequence"]
    assert a["events"][-1]["detail"]["documented_in"]["kind"] == "addendum" and a["status_label"] == "Done"


def test_c5_recoding_and_the_quality_fix(adb):
    a = engine.get_action("c5-a02")
    p = a["payload"]
    assert [d["code"] for d in p["dx_after"]] == ["O1414", "O621", "O721", "Z370", "Z3A37"]
    assert {d["code"]: d["poa"] for d in p["dx_after"]}["O621"] == "N"
    assert (p["drg_before"], p["drg_after"], a["dollars"]) == ("786", "788", -4543.47)
    q = engine.get_action("c5-a04")["payload"]
    assert (q["from"], q["to"], q["deadline"]) == ("G1 P1 (T1 P0 A0 L1)", "G1 P0 (T0 P0 A0 L0)", "2027-03-01")


def test_replacement_claims_carry_frequency_7_and_ref_f8(adb):
    c3 = engine.get_action("c3-a01")["payload"]
    assert c3["frequency"] == "7" and c3["clm05_3"] == "7" and c3["original_claim_id"] == "C3-837P-01"
    assert c3["ref_f8"] is None and c3["ref_f8_fix"]["value"] == c3_facts()["pcn"]
    assert [ln["code"] for ln in c3["lines"]] == ["29881"] and c3["lines"][0]["dx"] == ["S83231A", "M94261"]
    assert "CLM*C3-837P-01*" in c3["x12"] and "***22:B:7" in c3["x12"] and "REF*F8" not in c3["x12"]
    c2 = engine.get_action("c2-a01")["payload"]
    pcn = case_file("c2-emergency", "simulation.json")["actions"][0]["attempts"][0]["when"]["ref_f8"]
    assert c2["type_of_bill"] == "0137" and c2["ref_f8"] == pcn
    assert c2["dx_after"] == expected_codes("c2-emergency", "9100000002")
    assert f"REF*F8*{pcn}~" in c2["x12"]


def test_appeal_packet_cites_the_policy_version_in_force(adb):
    with db.connect() as con:
        a = engine.get_action(testing.kept_ready_appeal(con, NOW)["action_id"], con=con)
    p = a["payload"]
    stay = next(e for e in json.loads((paths.CASES / "c1-medicine" / "case.json").read_text())["encounters"]
                if e["csn"] == a["csn"])
    on = dt.date.fromisoformat(stay["discharge_ts"][:10])
    assert p["kept_ready"] and p["policy"]["policy"] == "CC.PP.073" and p["policy"]["in_force_on"] == on.isoformat()
    with db.reader() as con:
        in_force = {r["rule_id"]: r for r in rules.rules_for("all", on, mode="reproduce", kind="payer_policy", con=con)}
    cited = in_force[p["policy"]["rule_id"]]
    assert (cited["body"] or {}).get("policy") == "CC.PP.073"
    assert p["policy"]["version"] == cited["version"]
    assert p["evidence"] and all(q["quote"] and q["source"] for q in p["evidence"])
    assert p["data"] and all(d["ts"] for d in p["data"])
    assert {"A419", "R6520"} <= set(p["codes_after_correction"])


def test_auto_tier_only_for_validated_groups_that_add_no_diagnosis():
    hold = {"kind": "claim_hold", "payload": {"hold_reason": "coding review"}}
    assert policy.tier_for(hold, [{"confidence": "low"}])["tier"] == "auto"
    newborn = {"kind": "coding_change", "payload": {"replace": [{"from": "Z3800", "to": "Z3801"}]}}
    t = policy.tier_for(newborn, [])
    assert t["tier"] == "approve" and t["group"] == "newborn_birth_status_digit" and not t["validated"]
    successor = {"kind": "coding_change", "finding_types": ["invalid_for_date"],
                 "payload": {"replace": [{"from": "D691", "to": "D6911", "conversion_table": True}]}}
    assert policy.tier_for(successor, [])["tier"] == "auto"
    adds = {"kind": "coding_change", "finding_types": ["invalid_for_date"],
            "payload": {"replace": [{"from": "D691", "to": "E119", "conversion_table": True}]}}
    assert policy.adds_diagnosis(adds) and policy.tier_for(adds, [])["tier"] == "approve"
    assert policy.tier_for({"kind": "problem_list_add", "payload": {}}, [])["tier"] == "approve"
    assert policy.tier_for({"kind": "void_claim", "payload": {}}, [])["tier"] == "escalate"
    assert policy.tier_for({"kind": "coding_change", "payload": {}, "dollars": -12000}, [])["tier"] == "escalate"


# --- compliant queries -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("aid", ["c1-a03", "c4-a01", "c4-a02", "c5-a03"])
def test_queries_are_compliant(adb, aid):
    a = engine.get_action(aid)
    q = a["payload"]["query"]
    assert q["format"] == "multiple_choice" and q["options"][-2:] == ["Other (please specify)", "Clinically undetermined"]
    assert len(q["options"]) >= 3 and q["indicators"]
    assert all(i["source"] and i["text"] for i in q["indicators"])
    assert any(ch.isdigit() for i in q["indicators"] for ch in i["text"])
    assert rules.validate_query(q) == [] and a["payload"]["compliance"]["violations"] == []
    assert queries.unsupported_options(q) == []  # every clinical option rests on the cited indicators
    text = " ".join([q["title"], q["question"], *q["options"]]).lower()
    for word in ("drg", "payment", "reimbursement", "quality measure", "risk adjustment", "$"):
        assert word not in text
    assert q["condition"].lower() not in q["title"].lower()
    assert "dollars" not in json.dumps(q) and a["dollars"] is None


def test_c5_query_lists_the_hemoglobin_values_with_times(adb):
    q = engine.get_action("c5-a03")["payload"]["query"]
    hgb = next(i for i in q["indicators"] if i["text"].startswith("Hemoglobin"))
    assert "11.2 g/dL (12/08 19:05)" in hgb["text"] and "8.4 g/dL (12/10 05:10)" in hgb["text"]
    assert q["options"] == ["Acute blood loss anemia", "No separate anemia diagnosis", "Other (please specify)",
                            "Clinically undetermined"]
    assert q["title"] == "CDI provider query - hemoglobin after delivery"


def test_query_indicators_are_decisive_balanced_and_timed(adb):
    c4 = engine.get_action("c4-a02")["payload"]["query"]
    texts = [i["text"] for i in c4["indicators"]]
    # Both sides of the conflict: the draft note's exam and the exam in the recording, in whole sentences.
    assert any('"Extremities: No edema."' in t for t in texts) and any("leaves a dent" in t for t in texts)
    assert not [t for t in texts if t.rstrip('"').endswith("?") or "call us" in t or "emergency room" in t]
    c5 = engine.get_action("c5-a03")
    texts = [i["text"] for i in c5["payload"]["query"]["indicators"]]
    assert any("postpartum hemorrhage" in t and "1,250 mL" in t for t in texts)
    hr = next(t for t in texts if t.startswith("Heart rate"))
    assert "104 lying (12/10 06:28)" in hr and "118 sitting, lightheaded (12/10 06:30)" in hr and "112 (12/10 07:00)" in hr
    assert not [t for t in texts if "It should help" in t]
    # A draft carries no sent time; the label says where in the encounter's life it goes out.
    assert "sent_ts" not in c5["payload"]["query"]
    assert c5["payload"]["timing"]["label"] == "Retrospective: after discharge, after coding, before the bill"
    assert "house rule" in c5["payload"]["timing"]["house_rule"].lower()
    assert engine.get_action("c4-a01")["payload"]["query"]["options"] == query_options("c4-clinic", "c4-q01")


def test_options_follow_the_measured_values():
    ctx = context.Context(csn="1", enc={"setting": "inpatient", "admit_ts": dt.datetime(2026, 12, 1, 8),
                                        "discharge_ts": dt.datetime(2026, 12, 4, 12)},
                          patient={"name": "Test Patient", "sex": "M"})
    on = dt.date(2026, 12, 4)

    def options(code: str, condition: str, label: str) -> dict[str, list[str]]:
        f = {"finding_id": "x", "type": "missing_documentation", "record": "facility_claim", "code_to": code,
             "condition": condition, "evidence": [{"kind": "indicator", "label": label}]}
        built = queries.pick_set([f], ctx).build([f], ctx, on)
        return {o["label"]: [a["code"] for a in o["codes"].get("add", [])] for o in built["options"]}
    hypoxic = options("J9601", "respiratory_failure", "SpO2 86% on room air and respiratory rate 28, on 4 L of oxygen")
    assert list(hypoxic) == ["Acute respiratory failure with hypoxia", "Hypoxemia without respiratory failure"]
    both = options("J9601", "respiratory_failure", "SpO2 84% on 2 L of oxygen, PaCO2 62 with pH 7.28")
    assert both["Acute respiratory failure with hypoxia and hypercapnia"] == ["J9601", "J9602"]
    assert options("J9690", "respiratory_failure", "Increased work of breathing")["Respiratory failure"] == ["J9690"]
    food = options("E440", "malnutrition", "Dietitian charts 8% weight loss in a month and intake under half of needs")
    assert list(food) == ["Severe protein-calorie malnutrition", "Moderate protein-calorie malnutrition",
                          "Not clinically supported"]
    aki = options("N179", "kidney_injury", "Creatinine rose from 0.9 to 2.1 mg/dL within 48 hours")
    assert list(aki) == ["Acute kidney injury", "Not clinically supported"]


def test_a_query_that_fails_the_template_is_blocked(adb):
    with db.reader() as con:
        ctx = context.load("9100000002", con)
        f = {"finding_id": "x-q1", "csn": "9100000002", "type": "missing_documentation", "record": "facility_claim",
             "module": "outpatient", "code_from": None, "code_to": "R0902", "status": "open", "confidence": "high",
             "evidence": [{"ref": "flowsheet:spo2@2026-12-02T07:10:00", "kind": "indicator", "value": "88 %",
                           "label": "SpO2"}]}
        drafts, blocked = drafters.plan(ctx, [f], T0, drafters.Ids(), con=con, contexts={ctx.csn: ctx})
    assert not [d for d in drafts if d["kind"] == "cdi_query"]
    assert blocked and blocked[0]["kind"] == "cdi_query"
    assert "after_final" in {v["code"] for v in blocked[0]["checks"]}


def test_a_query_after_the_bill_goes_out_only_on_a_record_that_disagrees_with_itself(adb):
    """Template 2026.1's post-bill exception (DEMO.md round 4): Karly's recorded ED evaluation says a neurologist
    diagnosed vascular dementia; Dr. Okoro's signed note says memory deficit. The query goes to the note's signer with
    the claim the template checks, lists the daughter's answer (not the question) beside the notes and the donepezil
    prescription, goes to the risk adjustment lead first, comes after the encounter's other work, and holds the
    replacement of the billed claim. Drafted before 15 Dec, the general rule still stops it."""
    turn = {"kind": "transcript", "role": "family", "transcript_id": "c2-t01", "indicator": True}
    f = {"finding_id": "x-dementia", "csn": "9100000002", "type": "missing_documentation", "record": "facility_claim",
         "module": "outpatient", "code_from": None, "code_to": None, "status": "open", "confidence": "high",
         "critical_reasons": ["missed_hcc"], "if_answered": {"add": [{"code": "F0150", "poa": None}], "remove": []},
         "query": {"kind": "transcript", "concept": "dementia", "condition": "cognitive status",
                   "to": {"prov_id": "prov-okoro-d"}},
         "evidence": [{**turn, "ref": "transcript:c2-t01#turn:36", "role": "physician", "says": "question",
                       "quote": "Has anyone looked into her memory, a neurologist or a memory clinic?"},
                      {**turn, "ref": "transcript:c2-t01#turn:37", "says": "statement",
                       "quote": "He said it was vascular dementia from the stroke and started her on donepezil."},
                      {"ref": "orders:medication@2026-04-08T10:25:00", "kind": "indicator",
                       "value": "Donepezil 10 mg tablet, take 1 tablet by mouth at bedtime"},
                      {"ref": "note:c2-n01", "kind": "provider_statement",
                       "quote": "Ischemic stroke in 1992 with a residual memory deficit."}]}
    late = dt.datetime(2026, 12, 15, 7, 30)
    with db.reader() as con:
        ctx = context.load("9100000002", con)
        fs = [*findings.load_open(con, ["9100000002"]).get("9100000002", []), f]
        drafts, _ = drafters.plan(ctx, fs, T0, drafters.Ids(), con=con, contexts={ctx.csn: ctx},
                                  found_at=lambda x: late if x["finding_id"] == "x-dementia" else None)
        early, blocked = drafters.plan(ctx, [f], T0, drafters.Ids(), con=con, contexts={ctx.csn: ctx})
    d = next(x for x in drafts if x["kind"] == "cdi_query")
    q = d["payload"]["query"]
    assert q["options"] == ["Vascular dementia", "Memory deficit without dementia", "Other (please specify)",
                            "Clinically undetermined"] and q["title"] == "CDI provider query - cognitive status"
    assert q["post_bill"] == {"reason": "record_conflict", "note_signer": "prov-okoro-d", "earlier_queries": 0,
                              "correction": "either_way"} and q["to"]["prov_id"] == "prov-okoro-d"
    refs = [i["ref"] for i in q["indicators"]]
    assert "transcript:c2-t01#turn:37" in refs and "transcript:c2-t01#turn:36" not in refs and "note:c2-n01" in refs
    assert any(i["text"].startswith("Order 04/08/2026") for i in q["indicators"])
    heard = next(i for i in q["indicators"] if i["ref"] == "transcript:c2-t01#turn:37")
    assert heard["text"].startswith("Family member at 07:08 in the ED recording: ")
    assert heard["source"] == "Recording: Emergency department evaluation, 12/02/2026 07:08"
    assert titles.title({"kind": "cdi_query", "payload": d["payload"], "summary": d["summary"]}) == \
        "Ask Dr. Okoro about cognitive status"
    assert rules.validate_query(q, on_date=late.date()) == [] and d["drafted_at"] == late
    assert d["payload"]["internal"]["option_codes"]["Vascular dementia"] == {"add": [{"code": "F0150", "poa": None}]}
    assert policy.tier_for(d, d["findings"])["role"] == "Risk adjustment coding compliance lead"
    replacement = next(x for x in drafts if x["kind"] == "replacement_claim")
    assert replacement["depends_on"] == [d["action_id"]] and drafts[-1] is d
    assert not [x for x in early if x["kind"] == "cdi_query"]
    assert "after_final" in {v["code"] for v in blocked[0]["checks"]}


def test_an_option_the_indicators_dont_support_is_blocked(adb):
    """AHIMA/ACDIS 2026 V.II.A: Stanley's eGFRs from the year before the visit (20.6 and 21) are stage 4, so stage 4 is
    the only stage offered; the 2025 result (26.3) shows the trend. A stage the cited results don't reach is blocked
    when the query is drafted and again when it is sent."""
    q = engine.get_action("c4-a01")["payload"]["query"]
    assert [o for o in q["options"] if o.startswith("Chronic kidney disease")] == ["Chronic kidney disease, stage 4"]
    egfr = [i["text"] for i in q["indicators"] if i["text"].startswith("eGFR")]
    assert len(egfr) >= 3 and any("2025" in t for t in egfr)
    bad = {**q, "options": ["Chronic kidney disease, stage 3a", *q["options"]]}
    assert [v["code"] for v in queries.unsupported_options(bad)] == ["unsupported_option"]
    assert "stage 3a" in queries.unsupported_options(bad)[0]["message"]
    with db.writer() as con:
        a = engine.store.get(con, "c4-a01", with_events=False)
        a["payload"]["query"] = bad
        con.execute("UPDATE action SET payload = ? WHERE action_id = 'c4-a01'", [json.dumps(a["payload"])])
    r = engine.act("c4-a01", "approve", now=T0)
    assert r["state"] == "approved" and "unsupported_option" in r["detail"]["waiting"]
    with pytest.raises(Blocked):
        engine.act("c4-a01", "submit", now=T0)


def test_a_tampered_query_isnt_sent(adb):
    with db.writer() as con:
        a = engine.store.get(con, "c5-a03", with_events=False)
        q = a["payload"]["query"]
        q["question"] = "Is this acute blood loss anemia? Coding it moves the DRG to 787."
        q["format"], q["options"] = "yes_no", ["Yes", "No"]
        con.execute("UPDATE action SET payload = ? WHERE action_id = 'c5-a03'", [json.dumps(a["payload"])])
    r = engine.act("c5-a03", "approve", now=T0)
    assert r["state"] == "approved" and "compliance check" in r["detail"]["waiting"]
    with pytest.raises(Blocked):
        engine.act("c5-a03", "submit", now=T0)
    assert engine.get_action("c5-a03")["state"] == "approved"


def test_llm_text_is_cached_and_checked(adb, monkeypatch, tmp_path):
    monkeypatch.setenv("CCC_LLM_CACHE", str(tmp_path / "llm"))
    calls = []

    async def fake(text, model):
        calls.append(model)
        return "Based on your clinical judgment, can you clarify the significance of the results below?", 321, model
    monkeypatch.setattr(llm, "_ask", fake)
    d1 = llm.draft("cdi_query_question", {"x": 1}, "Template question?", call=True)
    d2 = llm.draft("cdi_query_question", {"x": 1}, "Template question?", call=True)
    assert (d1.source, d1.tokens, d1.model) == ("llm", 321, llm.DEFAULT_MODEL) and d2.cached and len(calls) == 1

    async def leading(text, model):
        return "Please confirm acute blood loss anemia, which moves the DRG.", 50, model
    monkeypatch.setattr(llm, "_ask", leading)
    d3 = llm.draft("cdi_query_question", {"y": 2}, "Template question?",
                   check=lambda t: rules.validate_query({"question": t, "options": ["A", "Other", "Clinically "
                                                                                     "undetermined"],
                                                         "indicators": [{"text": "x", "source": "y"}]}), call=True)
    assert d3.text == "Template question?" and d3.source == "template" and "set aside" in d3.note
    assert not llm.enabled() and llm.draft("p", {}, "T").source == "template"


# --- c3's lifecycle ----------------------------------------------------------------------------------------------------
def test_c3_rejected_once_then_accepted(adb, events):
    exp = expected_actions()["c3-a01"]
    f = c3_facts()
    r = engine.act("c3-a01", "approve", by="Revenue integrity analyst (Simulated)", now=T0)
    assert r["state"] == "submitted" and r["detail"]["scripted"] and r["action"]["payload"]["ref_f8"] is None
    t = run(T0, 8)
    a = engine.get_action("c3-a01")
    assert a["state"] == "rejected" and (a["status_label"], a["verbs"]) == ("Rejected, needs a fix", ["retry"])
    # The case's simulation.json answers: a 999 for the file, then the payer's 277CA rejection in its own words.
    ack = next(e["detail"] for e in a["events"] if e["detail"].get("message_type") == "999")
    assert ack["ack_999"].startswith("IK5*A") and ack["scripted"]
    rej = a["events"][-1]["detail"]
    assert rej["stc"] == "A7:21 / 464" and rej["transaction"] == "277CA" and rej["code"] == "A7:21 / 464"
    assert rej["x12_codes"]["464"] == "Payer Assigned Claim Control Number"
    # The fix is the agent's own, from the 835 that carries the payer's claim number.
    assert rej["proposed_fix"]["value"] == f["pcn"] and "835" in rej["proposed_fix"]["source"]
    assert a["retry_with"] == (f"Send it again with {f['payer']}'s original claim number {f['pcn']} from its "
                               "payment notice")
    assert a["retry_edi"] == f"REF*F8 {f['pcn']} \u00b7 835 CLP07"
    # The log leads with plain words; the EDI references sit apart in `edi`.
    lines = [(e["state"], e["message"], e["edi"]) for e in a["events"]]
    assert ("submitted", "Sent the corrected claim to the clearinghouse", "837P frequency 7 \u00b7 REF*F8 empty") \
        in lines
    assert ("submitted", "Accepted by the clearinghouse", "999 IK5*A") in lines
    assert lines[-1] == ("rejected", f"Rejected, missing {f['payer']}'s original claim number",
                         "277CA A7:21 / 464 \u00b7 REF*F8")
    with pytest.raises(IllegalTransition):
        engine.act("c3-a01", "withdraw", now=t)
    r = engine.act("c3-a01", "retry", by="Revenue integrity analyst (Simulated)", now=t)
    assert r["state"] == "submitted" and r["action"]["payload"]["ref_f8"] == f["pcn"]
    assert f"REF*F8*{f['pcn']}~" in r["action"]["payload"]["x12"]
    t = run(t, 30)
    a = engine.get_action("c3-a01")
    seq = [e["state"] for e in a["events"]]
    assert [s for i, s in enumerate(seq) if i == 0 or s != seq[i - 1]] == exp["expected_sequence"]
    done = a["events"][-1]["detail"]
    assert done["transaction"] == "835" and done["net"] == f["net"] and done["new_paid"] == f["new_paid"]
    assert (a["events"][-1]["message"], a["events"][-1]["edi"]) == (
        f"{f['payer']} paid the corrected claim, ${f['new_paid']:,.2f} in place of ${f['original_paid']:,.2f}",
        "835 CLP02 22 and 1")
    assert [e["message"] for e in a["events"] if e["state"] == "retrying"] == [
        f"Sent again with {f['payer']}'s original claim number {f['pcn']} from its payment notice"]
    assert (a["target_label"], a["epic_action"]) == ("Clearinghouse \u00b7 837P",
                                                     "Claim correction through the clearinghouse")
    assert (a["status_label"], a["who_acts"], a["verbs"]) == ("Done", None, ["reverse"])
    # The recovery follows from what the payer allowed on the line and the share it paid.
    why = a["receipt"]["recovery"]
    m = re.fullmatch(rf"{re.escape(f['payer'])} paid (\d+)% of the \$([\d,.]+) it allowed on the 29877 line, so it "
                     rf"recovers \${-f['net']:,.2f}", why)
    assert m and abs(int(m[1]) / 100 * float(m[2].replace(",", "")) + f["net"]) < 0.01, why
    assert why in a["summary"] and "patient" not in a["summary"].lower()
    # Payer amounts only: patient responsibility isn't modeled, in the summary, the payload or the 835.
    assert "patient" not in a["summary"] and not [k for k in (*a["payload"], *done) if "patient" in k]
    keys = [c["idempotency_key"] for c in a["calls"]]
    assert len(keys) == 2 and keys[0].startswith("c3-a01:1:") and keys[1].startswith("c3-a01:2:")
    published = [d["state"] for ev, d in events if ev == "action" and d["action_id"] == "c3-a01"]
    assert [x for i, x in enumerate(published) if i == 0 or x != published[i - 1]] == [
        "approved", "submitted", "rejected", "retrying", "submitted", "acknowledged", "done"]
    assert all({"action_id", "state", "ts", "detail"} <= set(d) for ev, d in events if ev == "action")
    assert any(ev == "finding" and d["finding_id"] == "c3-f01" and d["status"] == "resolved" for ev, d in events)


def test_the_tick_does_nothing_until_something_is_due(adb, monkeypatch):
    engine.act("c5-a05", "approve", now=T0)  # the scripted registrar opens the worksheet 12 seconds later (demo pace)
    opened = {"reader": 0, "writer": 0}
    for name in opened:
        real = getattr(db, name)

        def counted(*a, _real=real, _name=name, **k):
            opened[_name] += 1
            return _real(*a, **k)
        monkeypatch.setattr(db, name, counted)
    assert engine.tick(now=T0 + dt.timedelta(seconds=1)) == {"idle": True}
    assert opened == {"reader": 1, "writer": 0}
    for s in (2.0, 6.0, 11.5):  # the wake time hasn't come: no database at all
        assert engine.tick(now=T0 + dt.timedelta(seconds=s)) == {"idle": True}
    assert opened == {"reader": 1, "writer": 0}
    r = engine.tick(now=T0 + dt.timedelta(seconds=13))
    assert r["steps"] == 1 and opened == {"reader": 2, "writer": 1}
    assert engine.get_action("c5-a05")["state"] == "acknowledged"


def test_repeated_request_key_acts_once(adb):
    r1 = engine.act("c2-a02", "approve", now=T0, key="req-1")
    n = len(engine.get_action("c2-a02")["events"])
    r2 = engine.act("c2-a02", "approve", now=T0 + dt.timedelta(seconds=1), key="req-1")
    assert r2["replayed"] and r2["state"] == r1["state"] == "submitted"
    assert len(engine.get_action("c2-a02")["events"]) == n
    with pytest.raises(IllegalTransition):
        engine.act("c2-a02", "approve", now=T0 + dt.timedelta(seconds=2), key="req-2")


def test_a_repeated_submission_reuses_the_stored_answer(adb):
    engine.act("c2-a02", "approve", now=T0)
    with db.writer() as con:
        m = engine.machine(con)
        a = m.get("c2-a02")
        a["state"], a["attempts"] = "approved", 0
        m.submit(a, T0 + dt.timedelta(seconds=5))
        assert m.replays and not m.calls
    with db.reader() as con:
        assert db.scalar("SELECT count(*) FROM connector_call WHERE action_id = 'c2-a02'", con=con) == 1


# --- Auto mode and the veto window --------------------------------------------------------------------------------------
def test_auto_mode_veto_windows(adb):
    engine.set_mode("auto", by="test", now=T0)
    engine.tick(now=T0)
    a1, a5 = engine.get_action("c1-a01"), engine.get_action("c5-a01")
    assert a1["veto_until"] == (T0 + dt.timedelta(seconds=10)).isoformat()
    assert a5["veto_until"] == (T0 + dt.timedelta(seconds=13)).isoformat()
    engine.tick(now=T0 + dt.timedelta(seconds=9))
    assert states_of("c1-a01", "c5-a01") == {"c1-a01": "drafted", "c5-a01": "drafted"}
    engine.tick(now=T0 + dt.timedelta(seconds=10))
    assert engine.get_action("c1-a01")["state"] == "submitted"
    assert engine.get_action("c1-a01")["events"][-1]["detail"]["veto"] == "expired"
    r = engine.act("c5-a01", "withdraw", reason="Billing wants this one out tonight", now=T0 + dt.timedelta(seconds=11))
    assert r["state"] == "withdrawn"
    engine.tick(now=T0 + dt.timedelta(seconds=14))
    assert engine.get_action("c5-a01")["state"] == "withdrawn"
    assert engine.get_action("c1-a01")["state"] == "acknowledged"

    t = T0 + dt.timedelta(seconds=20)
    r = engine.act("c2-a02", "approve", now=t)
    assert r["state"] == "approved" and r["action"]["veto_seconds_left"] == 15
    engine.tick(now=t + dt.timedelta(seconds=14))
    assert engine.get_action("c2-a02")["state"] == "approved"
    engine.tick(now=t + dt.timedelta(seconds=15))
    assert engine.get_action("c2-a02")["state"] == "submitted"

    with db.writer() as con:
        con.execute("UPDATE action SET tier = 'escalate' WHERE action_id = 'c3-a01'")
    engine.act("c3-a01", "approve", role="Physician advisor", now=t)
    engine.tick(now=t + dt.timedelta(seconds=19))
    assert engine.get_action("c3-a01")["state"] == "approved"
    engine.tick(now=t + dt.timedelta(seconds=20))
    assert engine.get_action("c3-a01")["state"] == "submitted"
    # Karly's replacement waits for the open query on its record (c2-a03): approved, its window over, it isn't sent.
    engine.act("c2-a01", "approve", now=t)
    engine.tick(now=t + dt.timedelta(seconds=40))
    held = engine.get_action("c2-a01")
    assert held["state"] == "approved" and held["waiting_on"] == "dependency"


def test_approval_mode_waits_for_a_person(adb):
    engine.set_mode("auto", now=T0)
    engine.tick(now=T0)
    engine.set_mode("approval", now=T0 + dt.timedelta(seconds=2))
    assert engine.get_action("c1-a01")["veto_until"] is None
    engine.tick(now=T0 + dt.timedelta(seconds=30))
    assert engine.get_action("c1-a01")["state"] == "drafted"
    with pytest.raises(IllegalTransition) as e:
        engine.act("c1-a01", "submit", now=T0 + dt.timedelta(seconds=31))
    assert e.value.code == "needs_approval"
    r = engine.act("c1-a01", "approve", now=T0 + dt.timedelta(seconds=32))
    assert r["state"] == "submitted"
    info = engine.mode_info()
    assert info["mode"] == "approval" and info["veto_seconds"] == {"auto": 10, "approve": 15, "escalate": 20}


# --- answers, holds, dependencies and reversal --------------------------------------------------------------------------
def test_an_answer_is_coded_once_it_is_signed(adb):
    """c4's provider answers in the In Basket at 11:31 and signs the visit note at 11:36 (simulation.json): the answer
    is recorded at once, the coding change only once it is in the signed note."""
    answer = scripted_answer("c4-clinic", "c4-a01")
    engine.act("c4-a01", "approve", now=T0)
    t = run(T0, 25)
    a = engine.get_action("c4-a01")
    reply = a["events"][-1]["detail"]
    assert a["state"] == "acknowledged" and reply["answer"] == answer
    assert reply["authenticated"] is False and reply["basis"].startswith("Scripted")
    assert a["waiting_on"] == "signature" and not engine.get_action("c4-a01-f1")
    with db.reader() as con:
        assert db.rows("SELECT status FROM cdi_query WHERE query_id = 'c4-q01'", con=con)[0]["status"] == "sent"
    run(t, 13)
    a = engine.get_action("c4-a01")
    assert a["state"] == "done" and a["events"][-1]["detail"]["authenticated"] is True
    assert a["receipt"]["response"]["status"] == "signed"
    said = [e["message"] for e in a["events"]]
    assert (f"Dr. Abernethy answered \u201c{answer}\u201d; it is coded once the office visit note for 12/14/2026 is "
            "signed") in said
    assert said[-1] == "Dr. Abernethy signed the answer in the office visit note for 12/14/2026, so it can be coded"
    assert not [m for m in said + [e["detail"].get("message") or "" for e in a["events"]] if "signed after" in m]
    follow = engine.get_action("c4-a01-f1")
    assert follow and follow["kind"] == "coding_change" and follow["tier"] == "approve"
    code = a["payload"]["internal"]["option_codes"][answer]["add"][0]["code"]
    assert {"code": code, "poa": None} in follow["payload"]["add"] and "signed" in follow["receipt"]["inputs"][0]["label"]
    p = engine.get_action("c4-a03")
    assert p["state"] == "drafted" and p["waiting_on"] == "approval"
    with db.reader() as con:
        q = db.rows("SELECT status, answer, answered_ts FROM cdi_query WHERE query_id = 'c4-q01'", con=con)[0]
    assert (q["status"], q["answer"]) == ("answered", answer)
    assert q["answered_ts"] < dt.datetime.fromisoformat(str(engine.get_action("c4-a01")["events"][-1]["ts"]))


def test_a_new_action_is_published_with_its_title_and_approver(adb, events):
    engine.act("c5-a03", "approve", now=T0)
    run(T0, 30)
    new = [d for ev, d in events if ev == "action" and d.get("new") and d["action_id"] == "c5-a03-f1"]
    assert new and new[0]["title"] == "Code acute blood loss anemia from Dr. Castellano's answer"
    assert new[0]["approver_role"] == "Coding quality reviewer"


def test_waits_for_names_the_dependency_and_its_kind(adb):
    """The waiting sentence names the action in depends_on, what it is, and what done means for that kind."""
    engine.act("c5-a03", "approve", now=T0)
    t = run(T0, 30)
    f1 = engine.get_action("c5-a03-f1")
    assert f1["depends_on"] == ["c5-a02"] and f1["payload"]["from_action"] == "c5-a03"
    assert f1["next_step"] == "Waits for c5-a02, the coding change it builds on, to be filed"
    r = engine.act("c4-a03", "approve", now=t)
    assert r["detail"]["waiting"] == "Waits for c4-a01 (c4-q01), the query, to be answered"
    items = engine.list_actions(limit=500, order="drafted", with_events=False)["items"]
    kinds = {a["action_id"]: a["kind"] for a in items}
    waiting = [a for a in items if a["waiting_on"] == "dependency"]
    assert {a["action_id"] for a in waiting} >= {"c5-a03-f1", "c4-a03"}
    for a in waiting:
        dep = a["depends_on"][0]
        assert a["next_step"].startswith(f"Waits for {dep}") and a["next_step"].endswith(
            "to be " + lifecycle.WAIT_WORDS[kinds[dep]]), a["next_step"]


def test_every_cited_note_span_is_in_its_note(adb):
    """A span an action cites is where its quote is in the note; data from the chart's tables is cited by its row."""
    with db.connect() as con:
        testing.kept_ready_appeal(con, NOW)  # an appeal packet quotes the notes
        texts = {r["note_id"]: r["text"] for r in db.rows("SELECT note_id, text FROM note", con=con)}
    cited = 0
    for a in engine.list_actions(limit=500, order="drafted", with_events=False)["items"]:
        stack = [a["payload"], a["receipt"]]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack += x
            elif isinstance(x, dict):
                stack += list(x.values())
                sp = x.get("span")
                if isinstance(sp, dict) and x.get("note_id"):
                    cited += 1
                    got = texts[x["note_id"]][sp["start"]:sp["end"]]
                    assert " ".join(got.split()) == " ".join(x["quote"].split()), (a["action_id"], x)
                    assert x["span_id"] == f"{x['note_id']}:{sp['start']}-{sp['end']}"
                ref = str(x.get("ref") or "")
                if ref.startswith("mar:") or ref.startswith("lab:"):
                    assert not x.get("span") and not x.get("span_id")
    assert cited


def test_query_answers_keep_the_corrections_already_made(adb):
    """An answer merges into the corrected diagnosis list (the coding change before it), not the list as billed, and
    the account is regrouped once with everything."""
    for aid in ("c5-a02", "c5-a03", "c1-a02", "c1-a03"):
        engine.act(aid, "approve", now=T0)
    run(T0, 30)
    c5 = engine.get_action("c5-a03-f1")["payload"]
    base = engine.get_action("c5-a02")["payload"]
    assert c5["base_action"] == "c5-a02" and c5["dx_before"] == base["dx_after"]
    codes = [d["code"] for d in c5["dx_after"]]
    assert {"O1414", "O621", "O721", "O9081", "D62"} <= set(codes) and "O1413" not in codes and codes[0] == "O1414"
    assert (c5["drg_before"], c5["drg_after"]) == ("788", "787")
    c1 = engine.get_action("c1-a03-f1")["payload"]
    assert c1["base_action"] == "c1-a02" and c1["dx_before"] == engine.get_action("c1-a02")["payload"]["dx_after"]
    after = [d["code"] for d in c1["dx_after"]]
    assert {"R6520", "G9341", "N179", "A403", "J13"} <= set(after) and not {"A419", "J189"} & set(after)


def test_problem_list_waits_for_the_answer(adb):
    r = engine.act("c4-a03", "approve", now=T0)
    assert r["state"] == "approved" and "Waits for c4-a01" in r["detail"]["waiting"]
    with pytest.raises(Blocked):
        engine.act("c4-a03", "submit", now=T0)
    engine.act("c4-a01", "approve", now=T0)
    run(T0, 60)
    assert engine.get_action("c4-a03")["state"] == "done"


def test_claim_hold_releases_when_its_work_is_done(adb):
    engine.act("c1-a01", "approve", now=T0)
    t = run(T0, 3)
    assert engine.get_action("c1-a01")["state"] == "acknowledged"
    engine.act("c1-a02", "approve", now=t)
    engine.act("c1-a03", "approve", now=t)
    t = run(t, 30)
    hold = engine.get_action("c1-a01")
    assert hold["state"] == "acknowledged"
    assert any(w["action_id"] == "c1-a03-f1" for w in hold["payload"]["release_when"])
    engine.act("c1-a03-f1", "approve", now=t)
    run(t, 20)
    hold = engine.get_action("c1-a01")
    assert hold["state"] == "done" and "Released after" in hold["events"][-1]["detail"]["message"]
    with db.reader() as con:
        status = {r["finding_id"]: r["status"] for r in db.rows(
            "SELECT finding_id, status FROM finding WHERE finding_id LIKE 'c1-%'", con=con)}
    # The findings the hold's work settles (those of c1-a01 to c1-a03); the ED critical care correction is its own.
    exp = {f["finding_id"] for f in json.loads((paths.CASES / "c1-medicine" / "expected.json").read_text())["findings"]
           if set(f.get("action_ids") or []) & {"c1-a01", "c1-a02", "c1-a03"}}
    assert exp and {status[f] for f in exp} == {"resolved"}


def test_reverse_after_done_is_a_new_action(adb):
    engine.act("c5-a06", "approve", now=T0)
    t = run(T0, 12)
    assert engine.get_action("c5-a06")["state"] == "done"
    with pytest.raises(IllegalTransition):
        engine.act("c5-a06", "withdraw", now=t)
    r = engine.act("c5-a06", "reverse", reason="The delivery record was wrong", now=t)
    new = r["created"]
    assert new["action_id"] == "c5-a06-r1" and new["reverses"] == "c5-a06" and new["state"] == "drafted"
    assert new["payload"]["replace"] == [{"from": "Z3801", "to": "Z3800"}]
    assert engine.get_action("c5-a06")["state"] == "done"
    engine.act("c5-a06-r1", "approve", now=t)
    run(t, 12)
    assert engine.get_action("c5-a06")["state"] == "reversed"
    with pytest.raises(IllegalTransition):
        engine.act("c5-a06", "reverse", now=t + dt.timedelta(seconds=13))


def test_reversing_c3_restores_the_claim_and_reopens_the_finding(adb):
    f = c3_facts()
    engine.act("c3-a01", "approve", now=T0)
    t = run(T0, 8)
    engine.act("c3-a01", "retry", now=t)
    t = run(t, 30)
    assert engine.get_action("c3-a01")["state"] == "done"
    new = engine.act("c3-a01", "reverse", reason="The meniscectomy was documented after all", now=t)["created"]
    p = new["payload"]
    assert [ln["code"] for ln in p["lines"]] == ["29881", "29877"] and p["billed"] == f["billed"]
    assert (p["paid_before"], p["expected_paid"], p["expected_payment_change"]) == (
        f["new_paid"], f["original_paid"], -f["net"])
    # It replaces the claim as the payer numbered it when it paid c3-a01 (835 CLP07), with its own 837.
    assert p["ref_f8"] == f["new_pcn"] and f"REF*F8*{f['new_pcn']}~" in p["x12"] and "29877" in p["x12"]
    # Billing 29877 again raises the expected payment, so the reversal takes two approvers too.
    assert engine.act(new["action_id"], "approve", now=t)["state"] == "drafted"
    engine.act(new["action_id"], "approve", by="Coding supervisor (Simulated)", role="Coding supervisor", now=t)
    t = run(t, 40)
    done = engine.get_action(new["action_id"])
    assert done["state"] == "done" and done["events"][-1]["detail"]["net"] == -f["net"]
    assert engine.get_action("c3-a01")["state"] == "reversed"
    with db.reader() as con:
        assert db.rows("SELECT status FROM finding WHERE finding_id = 'c3-f01'", con=con)[0]["status"] == "open"


def test_retracting_an_unanswered_query_withdraws_what_waits_for_it(adb):
    engine.act("c4-a01", "approve", now=T0)
    t = run(T0, 13)
    assert states_of("c4-a01", "c4-a03") == {"c4-a01": "acknowledged", "c4-a03": "drafted"}
    new = engine.act("c4-a01", "reverse", reason="Sent to the wrong provider", now=t)["created"]
    assert new["payload"]["operation"] == "retract"
    engine.act(new["action_id"], "approve", now=t)
    t = run(t, 20)
    r = engine.get_action(new["action_id"])
    assert r["state"] == "done" and r["receipt"]["response"]["status"] == "retracted"
    assert [e["state"] for e in r["events"]] == ["drafted", "approved", "submitted", "acknowledged", "done"]
    assert states_of("c4-a01", "c4-a03") == {"c4-a01": "reversed", "c4-a03": "withdrawn"}
    assert "before an answer" in engine.get_action("c4-a03")["events"][-1]["detail"]["reason"]
    assert not engine.get_action("c4-a01-f1")
    qid = new["payload"]["query_id"]
    with db.reader() as con:
        row = db.rows("SELECT status, sent_ts, answer FROM cdi_query WHERE query_id = ?", [qid], con=con)[0]
    assert row["status"] == "retracted" and row["sent_ts"] and row["answer"] is None


def test_nothing_is_drafted_from_the_case_files(tmp_path, monkeypatch):
    """No finding rows, no actions: expected.json never stands in for the engines, and nothing in ccc.actions opens a
    case's expected.json or truth files, or the truth table."""
    p = tmp_path / "empty-findings.duckdb"
    monkeypatch.setenv("CCC_DB", str(p))
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(tmp_path / "simulation"))
    summary = testing.reference_db(p, NOW, with_findings=False)
    assert summary["cases_without_findings"] == ["c1-medicine", "c2-emergency", "c3-surgery", "c4-clinic", "c5-births"]
    assert summary["drafted"] == 0
    code = "\n".join(f.read_text() for f in (paths.ROOT / "ccc" / "actions").glob("*.py") if f.name != "testing.py")
    assert not re.search(r"""/\s*["']expected\.json|["']expected["']\s*[,)]|["']truth["']\s*(in|[,)])|FROM truth\b|"""
                         r"""truth\.json["']""", code)


def test_engine_finding_ids_and_detail_extras(tmp_path, monkeypatch):
    """The engines write their own ids (f-<csn>-<slug>) and keep the 5.2 extras in a `detail` JSON column; actions still
    line up with the reference cases and use the extras."""
    p = tmp_path / "engines.duckdb"
    monkeypatch.setenv("CCC_DB", str(p))
    testing.reference_db(p, NOW, with_findings=False)
    rows = testing.expected_findings()
    exp = {f["finding_id"]: f for d in sorted(paths.CASES.glob("c[0-9]-*"))
           for f in json.loads((d / "expected.json").read_text())["findings"]}
    renamed = []
    for i, r in enumerate(rows):
        e = exp[r["finding_id"]]
        detail = {k: e[k] for k in testing.DETAIL_KEYS if k in e}
        renamed.append({**r, "finding_id": f"f-{r['csn']}-{i:02d}", "detail": json.dumps(detail)})
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(tmp_path / "simulation"))
    # A finding found later than its case's agent run (found_at) is named by the engines' id there, as in the live files.
    alias = {r["finding_id"]: n["finding_id"] for r, n in zip(rows, renamed, strict=True)}
    for sim in (tmp_path / "simulation").glob("*/simulation.json"):
        s = json.loads(sim.read_text())
        if s.get("found_at"):
            s["found_at"] = {alias.get(k, k): v for k, v in s["found_at"].items()}
            sim.write_text(json.dumps(s))
    with db.connect() as con:
        con.execute("ALTER TABLE finding ADD COLUMN IF NOT EXISTS detail VARCHAR")
        db.insert("finding", renamed, con=con)
        db.insert("reprice", testing.expected_reprice(), con=con)
        ba = testing._build_module("build_actions")
        con.begin()
        summary = ba.build(con, NOW, cases_only=True)
        con.commit()
    assert summary["drafted"] == len(expected_actions()) and not summary["cases_without_findings"]
    got = {a["action_id"]: a for a in engine.list_actions(limit=100)["items"]}
    assert set(got) == set(expected_actions())
    assert all(fid.startswith("f-") for a in got.values() for fid in a["finding_ids"])
    assert got["c2-a01"]["payload"]["dx_after"] == expected_codes("c2-emergency", "9100000002")
    assert got["c3-a01"]["lifecycle"] and got["c3-a01"]["payload"]["ref_f8"] is None
    assert got["c4-a03"]["depends_on"] == ["c4-a01"]


def test_charge_correction_and_void_drafts(adb):
    with db.reader() as con:
        ctxs = context.load_many(["9100000003", "9100000004"], con)
        level = {"finding_id": "x-level", "csn": "9100000004", "type": "level", "record": "pro_claim", "module": "profee",
                 "code_from": "99214", "code_to": "99213", "confidence": "high", "status": "open", "dollars_delta": -38.5,
                 "evidence": [{"ref": "pro_charge:C4-PC-01", "kind": "record", "value": "99214"}]}
        d4, b4 = drafters.plan(ctxs["9100000004"], [level], T0, drafters.Ids(), con=con, contexts=ctxs)
        bundle = {"finding_id": "x-void", "csn": "9100000003", "type": "edit_failure", "record": "pro_claim",
                  "module": "profee", "code_from": "01400", "code_to": None, "confidence": "high", "status": "open",
                  "dollars_delta": None, "evidence": [{"ref": "pro_charge:C3-PC-03", "kind": "record", "value": "01400"}]}
        d3, b3 = drafters.plan(ctxs["9100000003"], [bundle], T0, drafters.Ids(), con=con, contexts=ctxs)
    assert not b4 and not b3
    cc = next(d for d in d4 if d["kind"] == "charge_correction")
    assert cc["target_system"] == "epic:charges" and cc["payload"]["transaction"] == "DFT^P03"
    assert cc["payload"]["credit"]["code"] == "99214" and cc["payload"]["debit"]["code"] == "99213"
    assert "DFT^P03" in cc["payload"]["hl7"] and "FT1|1" in cc["payload"]["hl7"]
    void = next(d for d in d3 if d["kind"] == "void_claim")
    assert void["payload"]["frequency"] == "8" and void["payload"]["ref_f8"] == c3_facts()["void_pcn"]
    assert void["payload"]["lines"] == [] and "CLM*C3-837P-02*0.00***22:B:8" in void["payload"]["x12"]
    a = drafters.to_action(void, ctxs["9100000003"], T0)
    assert a["tier"] == "escalate" and "refund" in a["tier_reason"]


def test_an_automatic_retry_keeps_the_proposed_fix(adb, tmp_path, monkeypatch):
    """Unscripted, the clearinghouse rejects c3's claim for the empty REF*F8 and proposes the 835's number; the note
    that opens the retry window is also recorded as 'rejected', and the retry must still use the rejection's fix."""
    monkeypatch.setenv("CCC_SIMULATION_DIR", str(tmp_path / "no-scripts"))
    engine.set_mode("auto", now=T0)
    engine.act("c3-a01", "approve", now=T0)
    t = run(T0, 22)
    a = engine.get_action("c3-a01")
    f = c3_facts()
    assert a["state"] == "rejected" and a["events"][-1]["detail"].get("auto_retry")
    assert a["retry_with"] == (f"Send it again with {f['payer']}'s original claim number {f['pcn']} from its "
                               "payment notice")
    t = run(t, 25)
    a = engine.get_action("c3-a01")
    retry = next(e for e in a["events"] if e["state"] == "retrying")
    assert retry["detail"]["ref_f8"] == f["pcn"] and a["payload"]["ref_f8"] == f["pcn"]
    assert a["state"] in ("acknowledged", "done") and [e["state"] for e in a["events"]].count("rejected") >= 1
    assert a["attempts"] == 2


def test_auto_mode_retries_a_safe_fix_after_the_veto_window(adb):
    engine.set_mode("auto", now=T0)
    engine.act("c3-a01", "approve", now=T0)
    t = run(T0, 15)
    assert engine.get_action("c3-a01")["state"] == "submitted"
    t = run(t, 8)
    a = engine.get_action("c3-a01")
    assert a["state"] == "rejected" and a["veto_until"]
    t = run(t, 15)
    a = engine.get_action("c3-a01")
    assert a["state"] in ("submitted", "acknowledged", "done")
    retry = next(e for e in a["events"] if e["state"] == "retrying")
    assert retry["actor"] == "agent" and retry["detail"]["ref_f8"] == c3_facts()["pcn"]


def test_a_correction_that_raises_payment_takes_two_approvers(adb, events):
    """Stanley's ED critical care (c1-a04, 99285 to 99291) raises the expected payment: the first approval leaves it
    drafted, labelled Needs second review, and a coding supervisor other than the first approver sends it on."""
    exp = expected_actions()["c1-a04"]
    a = engine.get_action("c1-a04")
    assert a["second_review"]["required"] and a["second_review"]["first_approval"] is None
    assert a["tier"] == "approve" and "two people approve it" in a["tier_reason"]
    first = "Revenue integrity analyst (Simulated)"
    r = engine.act("c1-a04", "approve", by=first, now=T0)
    a = engine.get_action("c1-a04")
    assert r["state"] == a["state"] == "drafted" and a["status_label"] == "Needs second review"
    assert a["events"][-1]["state"] == "drafted" and a["events"][-1]["detail"]["approval"] == 1
    assert a["second_review"]["first_approval"]["by"] == first and a["waiting_on"] == "second_review"
    with pytest.raises(IllegalTransition) as e:
        engine.act("c1-a04", "approve", by=first, now=T0)  # the same person again
    assert e.value.code == "second_review"
    with pytest.raises(IllegalTransition):
        engine.act("c1-a04", "submit", now=T0)  # not approved yet
    r = engine.act("c1-a04", "approve", by="Coding supervisor (Simulated)", role="Coding supervisor",
                   now=T0 + dt.timedelta(minutes=4))
    assert r["state"] in ("approved", "submitted")
    run(T0 + dt.timedelta(minutes=4), 60)
    a = engine.get_action("c1-a04")
    approved = next(e for e in a["events"] if e["state"] == "approved")
    assert approved["detail"]["approval"] == 2 and approved["detail"]["first_approval_by"] == first
    seq = [s for i, s in enumerate(e["state"] for e in a["events"]) if i == 0 or s != a["events"][i - 1]["state"]]
    assert seq == exp["expected_sequence"][:len(seq)] and a["state"] in exp["expected_sequence"]
