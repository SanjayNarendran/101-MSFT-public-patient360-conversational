"""ccc.rules: the two clocks, local deployment, rules by date, diffs, impact and the query template."""
from __future__ import annotations

import copy
import datetime as dt
import json

import pytest

from ccc import db, paths, rules
from ccc.rules import registry, seeds

FR, CN = "CMS-1849-FR", "CMS-1849-CN"


@pytest.fixture
def seeded(ccc_db):
    rules.seed()
    return ccc_db


def pick(date, family="msdrg_weights", **kw):
    v = rules.select_version(family, date, **kw)
    return v and v["version_id"]


# --- the required FY2027 weights case (SPEC 3.1) -------------------------------------------------------------------
def test_fy2027_weights_reproduce_with_fr_and_reprice_with_cn(seeded):
    assert pick("2026-10-05") == FR
    assert pick("2026-10-05", mode="reprice") == CN
    assert pick("2026-10-12") == CN


@pytest.mark.parametrize("as_of, expected", [
    ("2026-10-01", FR), ("2026-10-08", FR), ("2026-10-08T23:59:59", FR),
    ("2026-10-09", CN), ("2026-10-09T00:00:00", CN), ("2026-12-14", CN),
])
def test_deployment_lag(seeded, as_of, expected):
    assert pick("2026-10-05", as_of=as_of) == expected


def test_reprice_uses_what_was_recorded_by_as_of(seeded):
    assert pick("2026-10-05", mode="reprice", as_of="2026-09-15") == FR   # before the correction was published
    assert pick("2026-10-05", mode="reprice", as_of="2026-09-29") == CN


def test_valid_and_recorded_bounds(seeded):
    assert pick("2026-10-05", as_of="2026-08-03") is None    # nothing recorded yet
    assert pick("2026-09-30") is None                         # a FY2026 discharge: these weights don't apply
    assert pick("2027-10-01", mode="reprice") is None         # valid_to is exclusive
    assert pick("2027-09-30", mode="reprice") == CN


def test_a_system_without_the_local_lag(seeded):
    assert pick("2026-10-05", system_id="another-health-system") == CN


def test_pinned_version_and_bad_arguments(seeded):
    v = rules.select_version("msdrg_weights", "2026-10-05", mode="reprice", version_id=FR)
    assert v["version_id"] == FR and v["selection"]["reason"] == "pinned"
    with pytest.raises(ValueError):
        rules.select_version("coding_guideline", "2026-10-05", version_id=FR)
    with pytest.raises(KeyError):
        rules.select_version("msdrg_weights", "2026-10-05", version_id="NOPE")
    with pytest.raises(ValueError):
        rules.select_version("msdrg_weights", "2026-10-05", mode="replay")


def test_selection_says_how(seeded):
    v = rules.select_version("msdrg_weights", "2026-10-05")
    assert v["selection"]["as_of"] == dt.datetime(2026, 10, 5, 23, 59, 59, 999999)
    assert v["selection"]["mode"] == "reproduce" and v["selection"]["system_id"] == paths.SYSTEM_ID
    cn = rules.select_version("msdrg_weights", "2026-10-12")
    assert cn["local"]["tracked"] and cn["local"]["deployed_on"] == dt.date(2026, 10, 9)
    assert rules.get_version(CN)["deployed_on"] == dt.date(2026, 10, 9)  # mirrored for the active profile
    fr = next(v for v in rules.versions("msdrg_weights") if v["version_id"] == FR)
    assert fr["superseded_by"] == [CN] and fr["superseded_at"] == dt.datetime(2026, 9, 29)


def test_approved_but_not_deployed_stays_out_of_reproduction(ccc_db):
    kw = {"valid_from": "2026-10-01", "valid_to": "2027-10-01"}
    rules.add_version("W1", "test_weights", published_on="2026-08-01", **kw)
    rules.add_version("W2", "test_weights", published_on="2026-11-01", **kw)
    rules.supersede("W1", "W2", "2026-11-01")
    rules.mark_approved("W2", "2026-11-05", by="Coding lead (Simulated)")
    assert pick("2026-11-10", family="test_weights") == "W1"
    assert pick("2026-11-10", family="test_weights", mode="reprice") == "W2"
    rules.mark_deployed("W2", "2026-11-20")
    assert pick("2026-11-10", family="test_weights") == "W1"
    assert pick("2026-11-10", family="test_weights", as_of="2026-11-20") == "W2"
    w2 = rules.get_version("W2")
    assert (w2["approved_on"], w2["deployed_on"]) == (dt.date(2026, 11, 5), dt.date(2026, 11, 20))
    rules.add_version("W3", "test_weights", published_on="2027-02-01", **kw)  # recorded after now
    assert pick("2027-03-01", family="test_weights", mode="reprice") == "W2"


def test_a_retracted_version_without_successor(ccc_db):
    rules.add_version("P1", "payer_policy", valid_from="2026-01-01", published_on="2025-12-01",
                      superseded_at="2026-06-01")
    assert pick("2026-03-01", family="payer_policy", as_of="2026-03-01") == "P1"
    assert pick("2026-03-01", family="payer_policy", as_of="2026-07-01") is None


def test_add_version_changes_only_the_fields_given(ccc_db):
    rules.add_version("V", "icd10cm", label="FY2027", valid_from="2026-10-01", published_on="2026-06-01", source_url="u1")
    v = rules.add_version("V", source_sha256="abc")
    assert (v["source_url"], v["source_sha256"], v["recorded_at"]) == ("u1", "abc", dt.datetime(2026, 6, 1))
    with pytest.raises(ValueError):
        rules.add_version("V", "icd10pcs")
    with pytest.raises(ValueError):
        rules.add_version("NEW")
    with pytest.raises(ValueError):
        rules.add_version("BAD", "icd10cm", valid_from="2026-10-01", valid_to="2026-10-01")
    rules.add_version("X", "icd10pcs", valid_from="2026-10-01")
    with pytest.raises(ValueError):
        rules.supersede("V", "X")
    with pytest.raises(KeyError):
        rules.supersede("V", "NOPE")
    with pytest.raises(KeyError):
        rules.mark_deployed("NOPE")


def test_nothing_is_recorded_in_the_future(ccc_db, monkeypatch):
    monkeypatch.setenv("CCC_NOW", "2026-12-16T02:00:00")
    v = rules.add_version("NEXT-YEAR", "ncci", valid_from="2027-01-01")  # effective next year, no publication date
    assert v["recorded_at"] == dt.datetime(2026, 12, 16, 2, 0)
    assert pick("2027-01-05", family="ncci", mode="reprice") == "NEXT-YEAR"   # repricing can see it now
    db.upsert("version", [{"version_id": "NEXT-YEAR", "recorded_at": dt.datetime(2027, 1, 1)}], key="version_id")
    assert rules.add_version("NEXT-YEAR", label="NCCI 2027")["recorded_at"] == dt.datetime(2026, 12, 16, 2, 0)
    assert rules.add_version("NEXT-YEAR", recorded_at="2027-01-01")["recorded_at"] == dt.datetime(2027, 1, 1)  # given


def test_seed_is_idempotent(seeded):
    tables = ["version", "version_supersession", "version_deployment", "rule", "rule_version", "rule_test"]
    before = {t: db.scalar(f"SELECT count(*) FROM {t}") for t in tables}
    rules.seed()
    assert {t: db.scalar(f"SELECT count(*) FROM {t}") for t in tables} == before
    assert before["version"] == 6 and before["rule"] == 9 and before["rule_version"] == 18


def test_seed_keeps_a_loaders_source_and_sets_the_clocks(ccc_db):
    rules.add_version(FR, "msdrg_weights", source_url="https://www.cms.gov/files/zip/fy2027-ipps-fr-table-5.zip",
                      source_sha256="f00")
    rules.seed()
    fr = rules.get_version(FR)
    assert fr["source_url"].endswith("table-5.zip") and fr["source_sha256"] == "f00"
    assert (fr["published_on"], fr["superseded_at"]) == (dt.date(2026, 8, 4), dt.datetime(2026, 9, 29))
    assert rules.get_version(CN)["source_url"].startswith("https://www.federalregister.gov/documents/2026/09/29/")


def test_deployments_from_the_profile(ccc_db, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "PROFILES", tmp_path)
    (tmp_path / "test-system.json").write_text(json.dumps(
        {"deployments": [{"version_id": CN, "approved_on": "2026-09-30", "deployed_on": "2026-10-02"}]}))
    assert seeds.profile_deployments("test-system")[0]["deployed_on"] == "2026-10-02"
    monkeypatch.setattr(paths, "SYSTEM_ID", "test-system")
    rules.seed()
    assert pick("2026-10-05", system_id="test-system") == CN
    assert pick("2026-10-01", system_id="test-system", as_of="2026-10-01") == FR
    assert pick("2026-10-05", system_id=paths.DEFAULT_SYSTEM) == FR


# --- rules by date --------------------------------------------------------------------------------------------------
def test_rules_for_follows_the_date(seeded):
    old = {r["rule_id"]: r for r in rules.rules_for("births", "2026-03-01")}
    new = {r["rule_id"]: r for r in rules.rules_for("births", "2026-11-15")}
    assert old["GL-CH15-IN-CHILDBIRTH"]["version"] == "FY2026" and new["GL-CH15-IN-CHILDBIRTH"]["version"] == "FY2027"
    assert new["GL-CH15-IN-CHILDBIRTH"]["body"]["citation"]["url"].endswith("fy-2027-icd-10-cm-coding-guidelines.pdf")
    assert "QUERY-TEMPLATE" not in old and new["QUERY-TEMPLATE"]["version"] == "2026"  # the brief dates from Aug 2026
    inpatient = {r["rule_id"] for r in rules.rules_for("inpatient", "2026-11-15")}
    assert "GL-POA" in inpatient and "GL-CH15-O80-ALONE" not in inpatient
    assert [r["rule_id"] for r in rules.rules_for("inpatient", "2026-11-15", kind="query_template")] == ["QUERY-TEMPLATE"]


def test_rules_for_status_precedence_and_drafts(ccc_db):
    for vid, published in [("SC-1", "2025-09-01"), ("SC-2", "2026-11-01"), ("SC-3", "2026-12-01")]:
        rules.add_version(vid, "signal_criteria", valid_from="2025-10-01", published_on=published)
    rules.add_version("PP-1", "payer_policy", valid_from="2025-10-01", published_on="2025-09-15")
    rules.supersede("SC-1", "SC-2", "2026-11-01")
    rules.add_rule("SIG-SEPSIS", "signal", "inpatient", "Sepsis criteria")
    rules.add_rule_version("SIG-SEPSIS", "1", "SC-1", {"lactate": 2}, status="live")
    rules.add_rule_version("SIG-SEPSIS", "2", "SC-2", {"lactate": 4}, status="approved")
    rules.add_rule_version("SIG-SEPSIS", "3", "SC-3", {"lactate": 4, "sofa": 2}, status="draft")
    rules.add_rule("PAYER-SEPSIS", "payer_policy", "inpatient", "A payer's Sepsis-3 policy")
    rules.add_rule_version("PAYER-SEPSIS", "1", "PP-1", {"definition": "sepsis-3"}, status="live", precedence=10)

    got = rules.rules_for("inpatient", "2026-12-14")
    assert [r["rule_id"] for r in got] == ["PAYER-SEPSIS", "SIG-SEPSIS"]
    assert got[1]["version"] == "1"  # version 2 is approved, not live, so reproduction keeps version 1
    assert {r["rule_id"]: r["version"] for r in rules.rules_for("inpatient", "2026-12-14", mode="reprice")}[
        "SIG-SEPSIS"] == "2"
    with_drafts = rules.rules_for("inpatient", "2026-12-14", mode="reprice", include_drafts=True)
    assert {r["rule_id"]: r["body"] for r in with_drafts}["SIG-SEPSIS"] == {"lactate": 4, "sofa": 2}
    rules.set_rule_status("SIG-SEPSIS", "2", "live", approved_by="CDI lead (Simulated)")
    assert {r["rule_id"]: r["version"] for r in rules.rules_for("inpatient", "2026-12-14")}["SIG-SEPSIS"] == "2"
    with pytest.raises(KeyError):
        rules.add_rule_version("NOPE", "1", None, {})
    with pytest.raises(ValueError):
        rules.add_rule("BAD", "vibes", "inpatient", "x")


# --- history, diff, impact ----------------------------------------------------------------------------------------
def test_history_and_diff(seeded):
    h = rules.history("GL-POA")
    assert [v["version"] for v in h["versions"]] == ["FY2026", "FY2027"]
    fy27 = h["versions"][1]
    assert (fy27["valid_from"], fy27["valid_to"]) == (dt.date(2026, 10, 1), dt.date(2027, 10, 1))
    assert fy27["recorded_at"] == dt.datetime(2026, 6, 8) and fy27["status"] == "live"
    assert {t["test_id"] for t in fy27["tests"]} == {"c5-postpartum-hemorrhage", "c5-severe-preeclampsia"}
    assert rules.history("NOPE") is None

    d = rules.diff("GL-POA", "FY2026", "FY2027")
    assert {c["path"] for c in d["changes"]} == {"citation.document", "citation.url"}
    assert {m["field"] for m in d["meta_changes"]} >= {"version_id", "status", "valid_from", "change_note"}
    assert d["summary"] == "2 changes to the rule body from FY2026 to FY2027: 2 changed."
    with pytest.raises(KeyError):
        rules.diff("GL-POA", "FY2026", "FY1999")


def test_structured_diff_of_bodies():
    a = {"x": 1, "terms": ["a", "b"], "opts": [{"id": "o1", "v": 1}, {"id": "o2"}], "gone": True, "order": [1, 2]}
    b = {"x": 2, "terms": ["b", "c"], "opts": [{"id": "o1", "v": 2}, {"id": "o3"}], "new": [1], "order": [2, 1]}
    got = {(c["path"], c["op"]) for c in registry._diff_values(a, b)}
    assert got == {("x", "changed"), ("terms", "removed"), ("terms", "added"), ("opts.o1.v", "changed"),
                   ("opts.o2", "removed"), ("opts.o3", "added"), ("gone", "removed"), ("new", "added"),
                   ("order", "reordered")}
    assert registry._diff_values({"a": [1, 2]}, {"a": [1, 2]}) == []
    assert registry._diff_values({"n": 1}, {"n": 1.0}) == [{"path": "n", "op": "changed", "from": 1, "to": 1.0}]


def test_impact_calculators(seeded):
    assert rules.impact(version_id=CN)["available"] is False
    seen = {}

    def weights(spec):
        seen.update(spec)
        return {"count": 2, "amount": 30.5, "receipts": [{"id": "e1", "amount": 10.25}, {"id": "e2", "amount": 20.25}]}

    rules.register_impact("msdrg_weights", weights)
    rules.register_impact("coding", lambda spec: {"count": 0, "receipts": [], "previous": spec["previous"]["version"]})
    try:
        out = rules.impact(version_id=CN)
        assert out["available"] and out["count"] == 2 and out["family"] == "msdrg_weights"
        assert seen["previous"]["version_id"] == FR
        assert rules.impact("GL-POA")["previous"] == "FY2026"
        assert "msdrg_weights" in rules.impact_calculators()
        with pytest.raises(KeyError):
            rules.impact("GL-POA", version="FY1999")
        with pytest.raises(ValueError):
            rules.impact()
    finally:
        registry._impact.pop("msdrg_weights", None)
        registry._impact.pop("coding", None)


# --- compliant queries --------------------------------------------------------------------------------------------
def test_query_template_tests_stored_in_the_registry(seeded):
    versions = {v["version"]: v for v in rules.history("QUERY-TEMPLATE")["versions"]}
    assert list(versions) == ["2026", "2026.1"]
    assert len(versions["2026"]["tests"]) == len(seeds.QUERY_TESTS)
    assert len(versions["2026.1"]["tests"]) == len(seeds.QUERY_TESTS_2026_1)
    for v in versions.values():  # each version's stored tests, against that version's own body
        for t in v["tests"]:
            got = [x["code"] for x in rules.validate_query(t["input"], template_body=v["body"])]
            assert got == t["expected"]["violations"], (v["version"], t["test_id"])


GOOD = seeds.QUERY_TESTS[0]["input"]


def codes(query, **kw):
    return [v["code"] for v in rules.validate_query(query, **kw)]


def test_validate_query_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_DB", str(tmp_path / "missing.duckdb"))
    assert codes(GOOD) == []
    v = rules.validate_query({**GOOD, "format": "yes_no", "options": ["Yes", "No"]})
    assert [x["code"] for x in v] == ["yes_no_new_diagnosis", "missing_other", "missing_undetermined"]
    assert all(x["citation"] and x["url"].startswith("https://") and x["rule_id"] == "QUERY-TEMPLATE" for x in v)


@pytest.mark.parametrize("change, expected", [
    ({"options": ["**Acute blood loss anemia**", "Other (please specify)", "Clinically undetermined"]}, ["emphasis"]),
    ({"options": [{"label": "Acute blood loss anemia", "recommended": True}, "Other (please specify)",
                  "Clinically undetermined"]}, ["emphasis"]),
    ({"options": ["Other (please specify)", "Clinically undetermined"]}, ["no_clinical_option"]),
    ({"indicators": [{"text": "Hemoglobin 8.4 g/dL"}]}, ["indicator_without_source"]),
    ({"dollars_delta": 4970}, ["shows_payment_or_quality"]),
    ({"question": "PC-07 counts this case. Please clarify."}, ["mentions_payment_or_quality"]),
    ({"indicators": [{"text": "$4,970 at stake", "source": "worklist"}]}, ["mentions_payment_or_quality"]),
    ({"indicators": [{"text": "ROM at 14:00, clear fluid", "source": "nursing note"}]}, []),
    ({"previous_answer": {"answer": "Clinically undetermined"}}, ["repeat_without_new_indicators"]),
    ({"previous_answer": {"answer": "Clinically undetermined"}, "new_indicators": True}, []),
    ({"title": "CDI provider query - Acute Blood Loss Anemia"}, ["leading_title"]),
    ({"sent_ts": "2026-12-10T10:00:00", "final_ts": "2026-12-12T09:00:00"}, []),
    ({"format": "carrier pigeon"}, ["unknown_format"]),
])
def test_validate_query_checks(change, expected):
    assert codes({**copy.deepcopy(GOOD), **change}, template_body=rules.QUERY_TEMPLATE_2026) == expected


def test_poa_yes_no_and_open_ended_queries():
    poa = {"title": "CDI provider query - timing of pressure injury", "format": "yes_no", "poa": True,
           "new_diagnosis": False, "question": "Was the documented pressure injury present on admission?",
           "options": ["Yes", "No", "Other (please specify)"],
           "indicators": [{"text": "Stage 2 sacral pressure injury noted on day 3", "source": "wound care note"}]}
    assert codes(poa, template_body=rules.QUERY_TEMPLATE_2026) == ["missing_undetermined"]
    assert codes({**poa, "options": [*poa["options"], "Unable to determine"]},
                 template_body=rules.QUERY_TEMPLATE_2026) == []
    open_ended = {"title": "CDI provider query - sodium", "format": "open_ended",
                  "question": "Please document the clinical significance of the sodium values, if any.",
                  "indicators": [{"text": "Sodium 122 mmol/L", "source": "lab"}]}
    assert codes(open_ended, template_body=rules.QUERY_TEMPLATE_2026) == []


# --- citations against the published PDFs (needs the internet) ----------------------------------------------------
GUIDELINE_HEADINGS = {
    "I.A.19": "19. Code assignment and Clinical Criteria", "I.B.14": "14. Documentation by Clinicians Other than",
    "I.C.15.a.2": "2) Chapter 15 codes used only on the maternal record", "I.C.15.a.3": "3) Final character for trimester",
    "I.C.15.b.5": "5) Outcome of delivery", "I.C.15.n": "n. Normal Delivery, Code O80", "II.H": "H. Uncertain Diagnosis",
    "III.B": "B. Abnormal findings", "III.C": "C. Uncertain Diagnosis", "IV.H": "H. Uncertain diagnosis",
    "Appendix I": "Present on Admission Reporting Guidelines",
}
BRIEF_HEADINGS = {7: "No mention of impact on reimbursement", 10: "Multiple choice", 12: "Yes/no",
                  26: "\"Other\" and \"unable to determine\" options"}


@pytest.mark.network
def test_citations_match_the_published_pdfs():
    import hashlib
    import io

    import httpx
    import pypdf

    def fetch(url: str) -> bytes:
        r = httpx.get(url, follow_redirects=True, timeout=120, headers={"User-Agent": "CodingCommandCenter/0.1"})
        r.raise_for_status()
        return r.content

    for fy, g in seeds.GL.items():
        body = fetch(g["url"])
        assert hashlib.sha256(body).hexdigest() == g["sha256"], f"{fy} guidelines changed since they were checked"
        pages = pypdf.PdfReader(io.BytesIO(body)).pages
        for rule in seeds.GUIDELINE_RULES:
            for section, page in rule["sections"].items():
                assert GUIDELINE_HEADINGS[section] in pages[page - 1].extract_text(), (fy, rule["rule_id"], section)
    body = fetch(seeds.q.BRIEF_URL)
    assert hashlib.sha256(body).hexdigest() == seeds.QUERY_SHA256
    pages = pypdf.PdfReader(io.BytesIO(body)).pages
    for page, heading in BRIEF_HEADINGS.items():
        assert heading in pages[page - 1].extract_text(), page


# --- the post-bill exception (template 2026.1, approved 16 December 2026) ---------------------------------------------
def test_post_bill_exception_applies_when_every_condition_holds(seeded):
    query = seeds.POST_BILL_QUERY  # drafted 15 Dec, after the 2 Nov final bill; recording against the signed note
    assert rules.query_template(on_date="2026-12-15")[1] == "2026.1"
    assert rules.validate_query(query) == []
    # before the exception (template 2026, and every query dated before 15 December) the general rule stands
    assert rules.query_template(on_date="2026-12-14")[1] == "2026"
    assert codes({**query, "drafted_ts": "2026-12-14T10:00:00"}) == ["after_final"]
    pb = rules.history("QUERY-TEMPLATE")["versions"][-1]
    assert pb["approved_by"] == seeds.POST_BILL_APPROVER and "Timing of Queries (p.14)" in pb["change_note"]
    assert pb["body"]["post_bill"]["sources"][0]["sha256"] == rules.query.BRIEF_2022_SHA256


@pytest.mark.parametrize("change, unmet", [
    ({"campaign": True}, "no_campaign"),
    ({"batch": True}, "no_campaign"),
    ({"to": {"prov_id": "P-SIM-0202"}}, "to_signer"),
    ({"post_bill": {**seeds.POST_BILL_QUERY["post_bill"], "earlier_queries": 1}}, "one_query"),
    ({"post_bill": {**seeds.POST_BILL_QUERY["post_bill"], "correction": "up_only"}}, "either_way"),
    ({"indicators": seeds.POST_BILL_QUERY["indicators"][1:]}, "record_conflict"),
    ({"options": ["Current tobacco use, cigarettes", "Former tobacco use", "Other (please specify)"]}, "compliant"),
    ({"post_bill": None}, None),  # not claimed: the general rule
])
def test_post_bill_exception_does_not_apply_when_a_condition_fails(seeded, change, unmet):
    got = rules.validate_query({**seeds.POST_BILL_QUERY, **change})
    assert "after_final" in [v["code"] for v in got]
    conditions = [v for v in got if v["code"] == "post_bill_conditions"]
    if unmet is None:
        assert conditions == []
    else:
        assert len(conditions) == 1 and conditions[0]["message"].count(":") >= 1 and f"{unmet}:" in conditions[0]["message"]
