"""The frozen challenge set (owner F3): the FROZEN.md manifest, a byte-for-byte rebuild, schemas, composition (clean
charts, held-out templates, coverage), evidence offsets, codes valid on their dates, POA, compliant queries, and
grouper-confirmed DRGs with the dollars attributed to findings."""
from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter

import pytest

from ccc import paths
from test_cases import (AUTHORING, INPATIENT, cm_valid, cpt_listed, load, money, pcs_valid, poa_exempt,
                        query_violations, schema_errors, ts)

CH = paths.CHALLENGE
FILES = sorted((CH / "cases").glob("ch-*.json"))
CASES = [load(p) for p in FILES]
TEMPLATES = load(CH / "templates.json")["templates"]


def build_cases_module():
    sys.path.insert(0, str(paths.BUILD))
    try:
        import build_cases
    finally:
        sys.path.remove(str(paths.BUILD))
    return build_cases


# --- frozen -----------------------------------------------------------------------------------------------------------
def test_frozen_manifest_matches_every_file():
    bc = build_cases_module()
    text = (CH / "FROZEN.md").read_text(encoding="utf-8")
    assert "Frozen on: 2026-12-14" in text
    manifest = bc.frozen_manifest()
    assert len(manifest) == len(FILES) + 3  # the cases, templates.json, index.json and README.md
    assert bc.verify_frozen() == []
    assert len(bc.load_challenge()) == len(FILES)


def test_rebuild_reproduces_the_frozen_files():
    """The authoring code still produces exactly the frozen files (DRGs from grouper_challenge.json, no Java)."""
    sys.path.insert(0, str(AUTHORING))
    try:
        import author_challenge
        files = author_challenge.render()
    finally:
        sys.path.remove(str(AUTHORING))
    differ = [p for p, t in files.items() if (CH / p).read_text(encoding="utf-8") != t]
    assert not differ, differ[:10]


# --- shape and composition --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_case_matches_the_schema(case):
    errors = schema_errors("challenge-case.schema.json", case)
    assert not errors, "\n".join(errors[:20])


def test_size_clean_share_and_held_out_templates():
    assert 75 <= len(CASES) <= 95
    clean = [c for c in CASES if c["clean"]]
    assert len(clean) / len(CASES) >= 0.20
    held = [t for t in TEMPLATES if t["held_out"]]
    assert len(held) / len(TEMPLATES) == 0.25
    by_template = {t["template_id"]: t for t in TEMPLATES}
    for c in CASES:
        assert c["held_out"] == by_template[c["template_id"]]["held_out"], c["case_id"]
        assert c["case_id"] in by_template[c["template_id"]]["case_ids"]
    assert sorted(x for t in TEMPLATES for x in t["case_ids"]) == [c["case_id"] for c in CASES]


def test_clean_charts_have_nothing_to_find():
    for c in CASES:
        e = c["expected"]
        if c["clean"]:
            assert not e["findings"] and not e["queries"], c["case_id"]
            assert e["final_codes"] == c["billed"]["dx"] and e["px"] == c["billed"]["px"], c["case_id"]
            assert e["pro"] == c["billed"]["pro"], c["case_id"]
        else:
            assert e["findings"] or e["queries"], c["case_id"]


def test_coverage():
    feats = Counter(f for c in CASES for f in c["features"])
    for f in ("negation", "rule_out", "historical", "conflicting_documentation", "late_addendum", "transcript",
              "transcript_only", "family_history", "clinical_validation", "fy2026", "fy2027", "query"):
        assert feats[f], f
    templates = {c["template_id"].split("-", 1)[1] for c in CASES}
    for t in ("sepsis-definitions", "respiratory-failure", "encephalopathy", "malnutrition", "kidney-injury",
              "heart-failure", "blood-loss-anemia", "hyponatremia", "pressure-injury", "obesity-bmi",
              "hypertensive-pregnancy", "postpartum-hemorrhage", "chorio-vs-fever", "gestational-diabetes",
              "lacerations", "prior-cesarean", "preterm", "ed-levels", "two-midnight", "outpatient-edits",
              "clinic-transcript", "newborn", "code-dates"):
        assert t in templates, t
    modules = {c["module"] for c in CASES}
    assert {"inpatient", "births", "emergency", "status", "outpatient", "profee", "hcc", "quality",
            "denials"} <= modules
    types = Counter(f["type"] for c in CASES for f in c["expected"]["findings"])
    for t in ("documented_not_coded", "coded_unsupported", "too_vague", "sequencing", "poa", "invalid_for_date",
              "invalid_for_setting", "edit_failure", "record_mismatch", "status", "level", "missing_documentation"):
        assert types[t], t
    statuses = Counter(s["expected_status"] for c in CASES for s in c["documentation_supports"])
    for s in ("coded_correctly", "documented_not_coded", "coded_incorrectly", "coded_unsupported", "query_expected",
              "unsupported", "not_present"):
        assert statuses[s], s


def test_ids_are_unique():
    assert len({c["csn"] for c in CASES}) == len(CASES)
    fids = [f["finding_id"] for c in CASES for f in c["expected"]["findings"]]
    qids = [q["query_id"] for c in CASES for q in c["expected"]["queries"]]
    assert len(set(fids)) == len(fids) and len(set(qids)) == len(qids)


# --- evidence ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_evidence_points_at_real_text_and_rows(case):
    ev = case["evidence"]
    notes = {n["note_id"]: n["text"] for n in ev["notes"]}
    turns = {t["turn"]: t["text"] for t in (ev["transcript"] or {}).get("turns", [])}
    rows = {f"{table}:{r.get('test') or r.get('measure') or r.get('drug') or r.get('kind')}@{r['ts']}"
            for table, rs in ev["structured"].items() for r in rs if "ts" in r}
    items = [x for f in case["expected"]["findings"] for x in f["evidence"]]
    items += case["expected"]["mentions"] + [x for s in case["documentation_supports"] for x in s["evidence"]]
    for x in items:
        if x["kind"] == "note":
            assert notes[x["note_id"]][x["start"]:x["end"]] == x["quote"], (x["ref"], x["quote"])
        elif x["kind"] == "transcript":
            assert turns[x["turn"]][x["start"]:x["end"]] == x["quote"], (x["ref"], x["quote"])
        elif "@" in x["ref"]:
            assert x["ref"] in rows, x["ref"]
        else:
            table = x["ref"].split(":")[0]
            assert ev["structured"].get(table), x["ref"]


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_rows_and_evidence_are_unambiguous(case):
    keys = Counter((t, r.get("test") or r.get("measure") or r.get("drug") or r.get("kind"), r["ts"])
                   for t, rs in case["evidence"]["structured"].items() for r in rs if "ts" in r)
    assert not [k for k, n in keys.items() if n > 1], "two rows share a reference"
    for f in case["expected"]["findings"]:
        refs = [(x["ref"], x.get("start")) for x in f["evidence"]]
        assert len(refs) == len(set(refs)), f["finding_id"]


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_times_are_consistent(case):
    admit, discharge = ts(case["admit_ts"]), ts(case["discharge_ts"])
    assert admit <= discharge
    for n in case["evidence"]["notes"]:
        if n["kind"] != "clinic" or case["setting"] == "clinic":
            # a prenatal clinic note is the only note allowed before the stay
            assert admit <= ts(n["service_from"]) <= discharge, n["note_id"]
        assert n["signed_ts"] is None or ts(n["signed_ts"]) >= ts(n["service_from"]), n["note_id"]
        if n["status"] == "addendum":
            assert ts(n["signed_ts"]) > discharge, n["note_id"]
    for table in ("flowsheet", "mar", "orders"):
        for r in case["evidence"]["structured"].get(table, []):
            assert admit - dt.timedelta(hours=12) <= ts(r["ts"]) <= discharge, (table, r["ts"])
    for r in case["evidence"]["structured"].get("lab", []):
        # results drawn shortly before the stay (outpatient labs, prenatal screens) or finalized after it
        assert admit - dt.timedelta(days=40) <= ts(r["ts"]) <= discharge + dt.timedelta(days=2), r
    t = case["evidence"]["transcript"]
    if t:
        assert admit <= ts(t["ts_start"]) <= ts(t["ts_end"]) <= discharge
        assert all(ts(t["ts_start"]) <= ts(x["ts"]) <= ts(t["ts_end"]) for x in t["turns"])


# --- codes ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_codes_are_valid_on_the_case_date(case):
    year = case["fiscal_year"]
    traps = {f["code_from"] for f in case["expected"]["findings"] if f["type"] == "invalid_for_date"}
    for line in case["billed"]["dx"]:
        if line["code"] in traps:
            assert not cm_valid(line["code"], year), f"{line['code']} should be invalid in {year}"
        else:
            assert cm_valid(line["code"], year), (line["code"], year)
    for line in case["expected"]["final_codes"]:
        assert cm_valid(line["code"], year), (line["code"], year)
    for line in case["billed"]["px"] + case["expected"]["px"]:
        assert pcs_valid(line["code"], year), (line["code"], year)
    cal = f"CY{case['service_date'][:4]}"
    for line in case["billed"]["pro"] + case["expected"]["pro"]:
        assert cpt_listed(line["code"], cal), (line["code"], cal)
        for x in line["dx"]:
            assert cm_valid(x, year) or x in traps, x
    for s in case["documentation_supports"]:
        if s["code"] and not s["code"][0].isdigit():
            assert cm_valid(s["code"], year) or s["code"] in traps, s
    for q in case["expected"]["queries"]:
        for answer in (q.get("if_answered") or {}).values():
            assert all(cm_valid(x, year) for x in answer["codes"]), answer
    for f in case["expected"]["findings"]:
        if f["code_to"]:
            code = f["code_to"]
            ok = pcs_valid(code, year) if code[0].isdigit() and len(code) == 7 else (
                cpt_listed(code, cal) if len(code) == 5 and (code.isdigit() or code[0] == "G") else
                cm_valid(code, year))
            assert ok, (f["finding_id"], code)


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_poa_follows_the_setting(case):
    year = case["fiscal_year"]
    for line in case["billed"]["dx"] + case["expected"]["final_codes"]:
        if case["setting"] in INPATIENT:
            if poa_exempt(line["code"], year):
                assert line["poa"] is None, line
            elif line["code"] in {f["code_from"] for f in case["expected"]["findings"]
                                  if f["type"] == "invalid_for_date"}:
                continue
            else:
                assert line["poa"] in ("Y", "N", "U", "W"), line
        else:
            assert line["poa"] is None, line


# --- queries, DRGs and dollars ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("case", [c for c in CASES if c["expected"]["queries"]],
                         ids=[c["case_id"] for c in CASES if c["expected"]["queries"]])
def test_queries_are_compliant_and_sent_before_the_claim_is_final(case):
    fids = {f["finding_id"] for f in case["expected"]["findings"]}
    for q in case["expected"]["queries"]:
        assert not query_violations(q), (q["query_id"], query_violations(q))
        assert case["claim_state"] == "pre_bill" and q["final_ts"] is None
        assert q["finding_id"] in fids
    assert any(s["expected_status"] == "query_expected" for s in case["documentation_supports"])


@pytest.mark.parametrize("case", [c for c in CASES if c["expected"]["drg"]],
                         ids=[c["case_id"] for c in CASES if c["expected"]["drg"]])
def test_drgs_come_from_the_grouper_and_the_dollars_add_up(case):
    d = case["expected"]["drg"]
    g = d["grouper"]
    assert d["provisional"] is False and case["billed"]["drg"] == d["as_billed"]["drg"] == g["as_billed"]["drg"]
    assert d["recomputed"]["drg"] == g["expected"]["drg"]
    base = d["base_rate"]["amount"]
    for side in ("as_billed", "recomputed"):
        price = d[side]["price"]
        expected = money(d[side]["weight"] * base)
        pct = 1.0
        if case["payer_kind"] == "commercial":
            pct = price / expected if expected else 1.0
            assert pct in (pytest.approx(2.1, abs=1e-3), pytest.approx(2.25, abs=1e-3)), pct
        else:
            assert price == expected, (side, price, expected)
    assert d["delta"] == money(d["recomputed"]["price"] - d["as_billed"]["price"])
    carried = [f["dollars_delta"] for f in case["expected"]["findings"]
               if f["record"] == "facility_claim" and f["dollars_delta"] and "dollars_basis" not in f]
    assert money(sum(carried)) == pytest.approx(d["delta"], abs=0.02 * max(1, len(carried)))
    if d["delta"] == 0:
        assert not carried
