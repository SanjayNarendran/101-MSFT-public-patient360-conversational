"""The accuracy lab (owner E3): the scorer on a hand-made truth table, the claim corrections, the frozen manifest, and
the API's shape. Nothing here calls a model or needs the built reference tables."""
from __future__ import annotations

import datetime as dt
import shutil

import pytest

from ccc import paths
from ccc.evaluate import cases, methods, score
from ccc.evaluate.cases import LabCase
from ccc.reader.documents import Doc, Encounter

INVALID = {"N17": {"valid": False, "kind": "needs_more_characters", "reason": "N17 is a header."},
           "X999": {"valid": False, "kind": "not_a_code", "reason": "X99.9 isn't a code."}}


@pytest.fixture(autouse=True)
def no_reference_tables(monkeypatch):
    """Code checks against a stub instead of the code-set tables."""
    monkeypatch.setattr(score, "check_code", lambda code, on_date: INVALID.get(code, {"valid": True, "kind": "valid",
                                                                                    "reason": "valid"}))


def _case(billed: list[str], truth: list[str], **truth_extra) -> LabCase:
    note = Doc(doc_id="note:t-n1", kind="note", note_id="t-n1", note_kind="discharge", author_role="physician",
               status="signed", service_from="2026-11-27T10:00:00", text="Discharge summary.")
    enc = Encounter(csn="9999000002", case_id="t-1", source="challenge", setting="inpatient",
                    admit_ts="2026-11-23T14:00:00", discharge_ts="2026-11-27T11:00:00", documents=[note])
    lines = lambda codes: [{"line": i, "code": c, "poa": "Y"} for i, c in enumerate(codes, start=1)]  # noqa: E731
    t = {"final_dx": lines(truth), "final_px": [], "queries": [], "documentation_supports": [], "findings": [],
         "mentions": [], "drg": None, **truth_extra}
    return LabCase(case_id="t-1", csn="9999000002", set="challenge", split="development", title="Hand-made case",
                   template_id="T-test", module="inpatient", setting="inpatient", features=[], clean=False,
                   held_out=False, hospital_id=None, payer_id=None, discharge_date="2026-11-27", encounter=enc,
                   billed={"dx": lines(billed), "px": [], "drg": None}, truth=t)


def _result(codes: list[str], queries: list[dict] | None = None, poa: str = "Y") -> dict:
    return {"dx": [{"code": c, "poa": poa, "line": i, "cited_provider": True} for i, c in enumerate(codes, start=1)],
            "px": [], "queries": queries or [], "builder": "test"}


def test_scorer_on_a_hand_made_truth_table():
    case = _case(["A419", "J189"], ["A419", "J189", "N179"],
                 queries=[{"condition": "Acute blood loss anemia"}],
                 documentation_supports=[{"code": "E871", "condition": "Hyponatremia", "expected_status": "unsupported"}],
                 findings=[{"finding_id": "f1", "type": "documented_not_coded", "record": "facility_claim",
                            "code_from": None, "code_to": "N179"}])
    good = score.score_case(case, "hybrid", _result(["A419", "J189", "N179"],
                                                    [{"condition": "hemoglobin after blood loss", "family": "anemia"}]))
    bad = score.score_case(case, "llm_only", _result(["J189", "A419", "E871", "N17"]))
    assert good["exact"] and good["principal_ok"] and good["detected"] == ["f1"]
    assert good["queries"]["correct"] == ["Acute blood loss anemia"] and not good["queries"]["extra"]
    assert bad["tp"] == ["A419", "J189"] and bad["fp"] == ["E871", "N17"] and bad["fn"] == ["N179"]
    assert bad["specificity"] == [["N17", "N179"]]
    assert bad["invalid"] == {"N17": {"kind": "needs_more_characters", "reason": "N17 is a header."}}
    assert list(bad["unsupported"]) == ["E871"]
    assert not bad["principal_ok"] and not bad["exact"] and bad["detected"] == []
    assert bad["queries"]["missed"] == ["Acute blood loss anemia"]

    m = score.aggregate([good, bad])
    assert (m["code_precision"]["numerator"], m["code_precision"]["denominator"]) == (5, 7)
    assert (m["code_recall"]["numerator"], m["code_recall"]["denominator"]) == (5, 6)
    assert m["code_f1"]["value"] == pytest.approx(2 * (5 / 7) * (5 / 6) / (5 / 7 + 5 / 6))
    assert m["encounter_exact_match"]["value"] == 0.5 and m["principal_match"]["value"] == 0.5
    assert m["invalid_codes"]["value"] == 1 and m["invalid_codes"]["detail"]["by_kind"] == {"needs_more_characters": 1}
    assert m["unsupported_codes"]["value"] == 1 and m["wrong_specificity"]["value"] == 1
    assert m["queries_correct"]["value"] == 0.5 and m["planted_errors_detected"]["value"] == 0.5
    kidney = score.by_family([good, bad])["kidney"]
    assert (kidney["tp"], kidney["fp"], kidney["fn"]) == (1, 1, 1) and kidney["precision"] == 0.5


def test_dollars_are_counted_in_both_directions():
    rows = []
    for delta, match in ((1200.0, False), (-450.5, False), (0.0, True)):
        r = score.score_case(_case(["A419"], ["A419"]), "hybrid", _result(["A419"]))
        r["drg"] = {"method": "871", "truth": "872", "match": match, "delta": delta}
        rows.append(r)
    m = score.aggregate(rows)
    assert m["dollars_overpaid"]["value"] == 1200.0 and m["dollars_underpaid"]["value"] == 450.5
    assert m["dollars_net"]["value"] == 749.5 and m["dollars_absolute"]["value"] == 1650.5
    assert (m["drg_match"]["numerator"], m["drg_match"]["denominator"]) == (1, 3)


def test_no_output_corrects_nothing_and_counts_as_an_abstention():
    findings = [{"finding_id": "f-un", "type": "coded_unsupported", "record": "facility_claim", "code_from": "R6520",
                 "code_to": None}]
    case = _case(["A419", "R6520"], ["A419"], findings=findings)
    unavailable = score.score_case(case, "llm_only", {"dx": [], "px": [], "queries": [], "available": False,
                                                      "error": "the model is unavailable"})
    empty = score.score_case(case, "hybrid", _result([]))
    removed = score.score_case(case, "hybrid", _result(["A419"]))
    assert unavailable["output_status"] == "unavailable" and unavailable["detected"] == []
    assert empty["output_status"] == "empty" and empty["detected"] == []
    assert removed["output_status"] == "ok" and removed["detected"] == ["f-un"]
    clean = _case(["A419"], ["A419"])
    clean.clean = True
    m = score.aggregate([unavailable, empty, score.score_case(clean, "hybrid", _result([]))])
    assert (m["planted_errors_detected"]["numerator"], m["planted_errors_detected"]["denominator"]) == (0, 2)
    assert m["abstained_cases"]["numerator"] == 3 and m["abstained_cases"]["detail"] == {"unavailable": 1, "empty": 2}
    assert m["clean_charts_with_a_false_alarm"]["denominator"] == 0, "an abstention on a clean chart isn't an alarm"


def test_sequencing_credit_needs_the_right_principal():
    findings = [{"finding_id": "f-seq", "type": "sequencing", "record": "facility_claim", "code_from": "I10",
                 "code_to": "I110"}]
    case = _case(["I509", "I10"], ["I110", "I509"], findings=findings)
    second = score.score_case(case, "hybrid", _result(["I509", "I110"]))
    first = score.score_case(case, "hybrid", _result(["I110", "I509"]))
    assert second["detected"] == [] and first["detected"] == ["f-seq"]


def test_the_truth_is_regrouped_and_priced_with_the_current_tables(monkeypatch):
    case = _case(["O621"], ["O1414", "O621"], drg={"recomputed": {"drg": "788", "price": 12928.04}})
    grouped = []
    monkeypatch.setattr(score, "group_codes", lambda c, dx, px: grouped.append([x["code"] for x in dx]) or
                        {"drg": "788"})
    monkeypatch.setattr(score, "price_drg", lambda c, drg, con=None: {"amount": 12931.28} if drg == "788" else None)
    t = score.truth_drg(case)
    assert grouped == [["O1414", "O621"]], "the truth's own codes are grouped"
    assert (t["drg"], t["price"], t["stored_price"]) == ("788", 12931.28, 12928.04)
    monkeypatch.setattr(score, "price_drg", lambda c, drg, con=None: None)
    assert score.truth_drg(case)["price"] is None, "a stay that can't be priced now is unpriced, never priced from storage"


def _sp(concept: str, assertion: str, ts: str, provider: bool = True) -> dict:
    return {"span_id": f"s-{concept}-{ts}", "concept": concept, "text": concept, "kind": "condition",
            "assertion": assertion, "provider_documentation": provider, "timing": {"documented_ts": ts}}


def test_claim_corrections_need_evidence_to_remove_a_code():
    case = _case(["O1413", "J9601", "I10", "I4891"], ["O1414", "I10", "N179"])
    built = _result(["O1414", "N179"])
    spans = [_sp("acute respiratory failure", "possible", "2026-11-23T15:00:00"),
             _sp("respiratory failure", "absent", "2026-11-26T09:00:00"),
             _sp("atrial fibrillation", "present", "2026-11-24T09:00:00", provider=False)]
    claim = methods.audit_claim(case, built, spans)
    assert [x["code"] for x in claim["dx"]] == ["O1414", "I10", "N179"]
    assert {(c["change"], c.get("from"), c.get("to")) for c in claim["changes"]} == {
        ("replace", "O1413", "O1414"), ("remove", "J9601", None), ("remove", "I4891", None), ("add", None, "N179")}
    kept = methods.audit_claim(case, _result([]), [])
    assert [x["code"] for x in kept["dx"]] == ["O1413", "I10", "I4891"], "absence of evidence removes nothing ..."
    assert kept["changes"] == [{"change": "remove", "from": "J9601",
                                "why": "no provider statement in the record names it"}], \
        "... except an audited condition (respiratory failure) that nothing in the record names"
    poa_case = _case(["J441", "L89153"], ["J441", "L89153"])
    poa_fixed = methods.audit_claim(poa_case, {"dx": [{"code": "L89153", "poa": "N", "cited_provider": True}],
                                               "px": []}, [])
    assert [x["poa"] for x in poa_fixed["dx"]] == ["Y", "N"], "the builder's POA corrects the billed flag"
    assert {"change": "poa", "code": "L89153", "from": "Y", "to": "N"} in poa_fixed["changes"]
    seq_case = _case(["O621", "O1413"], ["O1414", "O621"])
    proposed = methods.audit_claim(seq_case, _result(["O1414", "O621"]), [])
    assert [x["code"] for x in proposed["dx"]] == ["O621", "O1414"], "the claim keeps its principal"
    assert {"change": "sequence_proposal", "from": "O621", "to": "O1414"} in proposed["changes"]
    scored = score.score_case(seq_case, "hybrid", proposed)
    assert scored["sequencing"]["proposed"] == 1 and scored["sequencing"]["right"] == 1 and not scored["principal_ok"]


def _reference_db_ready() -> bool:
    from ccc import db

    try:
        with db.reader() as con:
            return bool(con.execute("SELECT count(*) FROM ref_icd10cm_index").fetchone()[0])
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _reference_db_ready(), reason="needs the built reference tables (build/build_reference.py)")
def test_the_lab_builder_codes_provider_statements_and_queries_the_rest():
    """The lab's own builder, used when E1's code builder can't be imported."""
    from ccc.evaluate import builder

    case = _case([], ["N179", "J189"])
    spans = [{**_sp("acute kidney injury", "present", "2026-11-27T10:00:00"), "doc_id": "note:t-n1", "start": 0,
              "end": 5, "index_terms": ["Injury", "kidney", "acute"], "section": "diagnoses"},
             {**_sp("pneumonia", "possible", "2026-11-27T10:00:00"), "doc_id": "note:t-n1", "start": 6, "end": 9,
              "index_terms": ["Pneumonia"], "section": "diagnoses"},
             {**_sp("atrial fibrillation", "present", "2026-11-24T09:00:00", provider=False), "doc_id": "note:t-n1",
              "start": 10, "end": 12, "index_terms": ["Fibrillation", "atrial"], "speaker_role": "patient"}]
    out = builder.build(case.encounter, spans, [], {"codebuilder": False, "signals": False})
    assert out["builder"] == builder.LAB_BUILDER
    assert sorted(x["code"] for x in out["dx"]) == ["J189", "N179"], "an uncertain inpatient diagnosis is coded"
    assert [q["family"] for q in out["queries"]] == ["arrhythmia"], "a patient's words raise a query, never a code"


def test_the_frozen_challenge_set_matches_its_manifest(tmp_path):
    assert cases.verify_frozen() == []
    manifest = cases.frozen_manifest()
    assert len([k for k in manifest if k.startswith("cases/")]) == 87
    copy = tmp_path / "challenge"
    shutil.copytree(paths.CHALLENGE, copy)
    p = copy / "cases" / "ch-001.json"
    p.write_bytes(p.read_bytes().replace(b'"A4151"', b'"A419"', 1))
    (copy / "cases" / "ch-999.json").write_text("{}")
    assert cases.verify_frozen(copy) == ["cases/ch-001.json (changed)", "cases/ch-999.json (not in manifest)"]


def test_the_lab_loads_every_case_with_its_answers_apart_from_its_evidence():
    lab = cases.challenge()
    assert len(lab) == 87 and sum(c.held_out for c in lab) == 22
    for c in lab:
        ev = c.encounter.evidence_dict()
        assert "billed" not in ev and "truth" not in ev and "expected" not in ev
        assert c.truth["final_dx"] or c.truth["final_px"]


def test_api_answers_503_before_a_run_then_the_labeled_summary(ccc_db):
    import sys

    from starlette.testclient import TestClient

    sys.path.insert(0, str(paths.TOOLS))
    import reconcile_check

    import server
    from ccc.evaluate import store
    from ccc.evaluate.run import LABEL

    with TestClient(server.create_app()) as client:
        r = client.get("/api/accuracy")
        assert r.status_code == 503 and r.json()["reason"] == "accuracy_lab_not_run"
        case = _case(["A419", "J189"], ["A419", "J189", "N179"])
        rows = []
        for mid in methods.METHOD_IDS:
            for view in ("coding", "claim"):
                row = score.score_case(case, mid, _result(["A419", "J189"]))
                rows.append({**row, "view": view})
        metrics = [{"method_id": mid, "split": split, "view": view, "metric": k, **v}
                   for mid in methods.METHOD_IDS for view in ("coding", "claim")
                   for split in ("challenge", "development")
                   for k, v in score.aggregate([r for r in rows if r["method_id"] == mid and r["view"] == view]).items()]
        now = dt.datetime(2026, 12, 14, 21, 0)
        res = {"run": {"run_id": "eval-test", "created_ts": now, "as_of": now, "label": LABEL, "frozen_ok": True,
                       "frozen_differs": [], "cases": 1, "challenge_cases": 1, "held_out_cases": 0,
                       "reference_cases": 0, "model": "fake-model", "reader": {}, "llm_only": {}, "builders": {},
                       "tokens": {}, "notes": []},
               "methods": [{**m, "ord": i, "implementation": "test"} for i, m in enumerate(methods.METHODS)],
               "metrics": metrics, "families": [], "extraction": [], "extraction_cases": [], "cases": rows,
               "outputs": {}, "failures": [], "published": [], "case_meta": {"t-1": {"title": "Hand-made case"}},
               "reader_outputs": []}
        store.save(res)
        body = client.get("/api/accuracy").json()
        assert body["label"] == "Synthetic challenge set: detection of planted errors" and body["tags"] == ["Simulated"]
        assert [m["method_id"] for m in body["methods"]] == methods.METHOD_IDS
        assert body["metrics"]["challenge"]["hybrid"]["code_recall"]["value"] == pytest.approx(2 / 3)
        numbers = [part for part in body["headline"]["parts"] if "value" in part]
        assert numbers and all(part["value"] == part["total"] == sum(x["count"] for x in part["receipts"])
                               for part in numbers)
        assert reconcile_check.check_payload(body, required=True) == []
        one = client.get("/api/accuracy/cases/t-1").json()
        assert set(one["methods"]["hybrid"]) == {"label", "coding", "claim"}
        assert client.get("/api/accuracy/cases/ch-000").status_code == 404
