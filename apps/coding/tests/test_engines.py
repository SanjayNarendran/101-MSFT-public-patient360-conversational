"""The engines (owner E1) on the five reference encounters: findings, codes, DRGs (the CMS grouper), prices, checks,
signals, records and queries against data/cases/*/expected.json, field by field.

Where the engines and expected.json disagree on purpose, KNOWN says why (with the official source); those differences
are reported to the case author, not hidden. The database is built from data/reference (no network): F1c's DRG and
pricing tables, the code sets, the registry seeds and the cases (ccc.reconcile.testing)."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from ccc import db, paths

CASES = paths.CASES
AS_OF = dt.datetime(2026, 12, 14, 9, 0)
EXPECTED = {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(CASES.glob("c[0-9]-*/expected.json"))}
# The reference encounters, plus every encounter expected.json covers (the re-homed cases add pre-op and prenatal visits)
CSNS = sorted({"9100000001", "9100000002", "9100000003", "9100000004", "9100000005", "9100000006", "9100000007"} |
              {str(c) for e in EXPECTED.values() for c in (e.get("codes") or {})} |
              {str(f["csn"]) for e in EXPECTED.values() for f in e.get("findings") or [] if f.get("csn")})

# (csn, type, record, code_from, code_to): why the engines differ from expected.json. Empty since F3 took the
# corrections of 14 December 2026 (c1 R09.02, c2 SIRS 4 of 4, c2's contrast price); kept for the next disagreement.
KNOWN_EXTRA: dict[tuple, str] = {}
KNOWN_CODE_EXTRA: dict[str, set] = {}
KNOWN_SIGNAL_LABEL: dict[tuple, str] = {}
KEY = ("csn", "type", "record", "code_from", "code_to")


def key(f: dict) -> tuple:
    return tuple(f.get(k) for k in KEY)


def need_reference():
    from ccc.reconcile import testing

    if not testing.reference_ready():
        pytest.skip("data/reference lacks the code set files (build/all.py downloads them)")


@pytest.fixture(scope="session")
def engines_db(tmp_path_factory) -> Path:
    need_reference()
    from ccc.reconcile import testing

    path = tmp_path_factory.mktemp("engines") / "coding.duckdb"
    mp = pytest.MonkeyPatch()
    mp.setenv("CCC_DB", str(path))
    try:
        testing.prepare(path)
    finally:
        mp.undo()
    return path


@pytest.fixture
def con(engines_db, monkeypatch):
    from ccc import refdata

    monkeypatch.setenv("CCC_DB", str(engines_db))
    refdata.clear_cache()
    with db.reader(path=engines_db) as c:
        yield c
    refdata.clear_cache()


@pytest.fixture(scope="session")
def results(engines_db):
    """Every reference encounter through the engines once (path B only, so the result doesn't depend on the reader's
    cache), with its SPEC 5.2 payload."""
    from ccc import reconcile, refdata
    from ccc.reconcile.payload import payload

    mp = pytest.MonkeyPatch()
    mp.setenv("CCC_DB", str(engines_db))
    refdata.clear_cache()
    out = {}
    try:
        with db.reader(path=engines_db) as c:
            for csn in CSNS:
                res = reconcile.run(csn, c, path_a="off", now=AS_OF)
                out[csn] = {"res": res, "body": json.loads(json.dumps(payload(res)))}
    finally:
        mp.undo()
        refdata.clear_cache()
    return out


def _find_key(obj, key):
    """The first value of `key` anywhere in an expected.json structure."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            hit = _find_key(v, key)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = _find_key(v, key)
            if hit is not None:
                return hit
    return None


def all_findings(results) -> list[dict]:
    seen, out = set(), []
    for r in results.values():
        for f in r["res"]["findings"]:
            if f["finding_id"] not in seen:
                seen.add(f["finding_id"])
                out.append(f)
    return out


# --- findings ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_findings_match_expected(results, case_id):
    exp = EXPECTED[case_id]
    csns = {f["csn"] for f in exp["findings"]} | set(exp.get("codes") or {})
    mine = [f for f in all_findings(results) if f["csn"] in csns]
    problems = []
    used = set()
    for e in exp["findings"]:
        k = key(e)
        cands = [f for f in mine if key(f) == k and f["finding_id"] not in used]
        if not cands:
            problems.append(f"{e['finding_id']} {k}: no engine finding")
            continue
        f = cands[0]
        used.add(f["finding_id"])
        for fld in ("module", "poa_from", "poa_to", "direction", "confidence"):
            if f.get(fld) != e.get(fld):
                problems.append(f"{e['finding_id']} {fld}: engine {f.get(fld)!r}, expected {e.get(fld)!r}")
        if (f.get("dollars_delta") is None) != (e.get("dollars_delta") is None) or \
                round(f.get("dollars_delta") or 0, 2) != round(e.get("dollars_delta") or 0, 2):
            problems.append(f"{e['finding_id']} dollars_delta: engine {f.get('dollars_delta')}, expected "
                            f"{e.get('dollars_delta')}")
        mine_rule = ((f.get("detail") or {}).get("rule") or (f["rule_versions"] or [{}])[0]).get("rule_id")
        if (e.get("rule") or {}).get("rule_id") and mine_rule != e["rule"]["rule_id"]:
            problems.append(f"{e['finding_id']} rule: engine {mine_rule}, expected {e['rule']['rule_id']}")
        cited = {r["rule_id"] for r in f["rule_versions"]}
        missing = {r["rule_id"] for r in e.get("rule_versions") or []} - cited
        if missing:
            problems.append(f"{e['finding_id']} rule_versions lack {sorted(missing)}")
        if not f["summary"] or not f["evidence"] and f["type"] not in ("record_mismatch",):
            problems.append(f"{e['finding_id']}: summary or evidence empty")
    for f in mine:
        if f["finding_id"] not in used and key(f) not in KNOWN_EXTRA:
            problems.append(f"extra engine finding {f['finding_id']} {key(f)}")
    assert not problems, "\n".join(problems)


def test_questions_the_recording_raises(results):
    """DEMO.md round 4: a visit's recording states a codable fact its signed notes record differently (Bret smokes three
    or four a day; the note says former smoker) or leave out (Karly's daughter names vascular dementia and donepezil;
    the notes say memory deficit). Each is a query to the physician who heard it, citing the recorded turns as clinical
    indicators, the signed notes' own words, the prescription and the rules, never a code."""
    by = {f["finding_id"]: f for csn in ("9100000031", "9100000002") for f in results[csn]["res"]["findings"]}
    bret, karly = by["f-9100000031-query-tobacco-use"], by["f-9100000002-query-dementia"]
    for f in (bret, karly):
        ev = results[f["csn"]]["res"]["ev"]
        assert (f["type"], f["detail"]["topic"], f["dollars_delta"], f["code_to"]) == (
            "missing_documentation", "transcript", None, None)
        assert f["found_by"]["path"] == "transcript" and f["found_by"]["ai_reader"]["status"] == "off"
        assert {"GL-PROVIDER-DOCUMENTATION", "QUERY-TEMPLATE"} <= {c["rule_id"] for c in f["citations"] if c.get("rule_id")}
        # every quote is the record's own words, at its own place
        turns = {(t["transcript_id"], tu["turn"]): tu["text"] for t in ev["transcripts"] for tu in t["turns"]}
        said = [c for c in f["citations"] if c["kind"] == "transcript"]
        assert [c["says"] for c in said] == ["question", "statement"]
        assert all(c["quote"] == turns[(c["transcript_id"], c["turn"])] for c in said)
        assert said[1]["detail"].startswith("Clinical indicator")
        notes = {n["note_id"]: n["text"] for n in ev["notes"]}
        cited = [c for c in f["citations"] if c["kind"] == "note"]
        assert cited and all(notes[c["note_id"]][c["span_start"]:c["span_end"]] == c["quote"] for c in cited)
        assert {"quote matches the recorded turn word for word", "quote matches the signed note word for word"} <= \
            set(f["found_by"]["checks"])
    assert bret["detail"]["query"]["to"]["prov_id"] == "prov-lindqvist-g"
    assert (bret["code_from"], bret["critical"], bret["detail"]["note_says"]) == ("Z87891", False, "Former smoker, quit in 2005")
    assert bret["detail"]["if_answered"]["add"][0]["code"] == "F17210"
    assert bret["detail"]["if_answered"]["remove"] == [{"code": "Z87891"}]
    # The ED physician heard the daughter in her recorded evaluation and signed the note that leaves it out
    assert karly["detail"]["query"]["to"]["prov_id"] == "prov-okoro-d"
    assert (karly["critical"], karly["critical_reasons"]) == (True, ["missed_hcc"])
    assert "HCC 127" in karly["critical_reasons_text"][0] and karly["detail"]["hcc"]["version_id"] == "hcc-v28-py2027"
    assert [a["code"] for a in karly["detail"]["if_answered"]["add"]] == ["F0150"]
    assert karly["detail"]["notes_searched"] == ["c2-n01", "c2-n02", "c2-n04"]
    rx = next(c for c in karly["citations"] if c["kind"] == "med")
    assert (rx["order_id"], rx["result_ref"]) == ("910013001", "orders:medication@2026-04-08T10:25:00")
    assert "the prescription and its date match the chart" in karly["found_by"]["checks"]
    hcc = next(c for c in karly["citations"] if c.get("rule_id") == "HCC-V28")
    assert hcc["url"] and hcc["url"].startswith("https://www.cms.gov/")
    # Nothing else in the recordings starts a question: a patient who says she never smoked, a clinic note that agrees
    assert {f["finding_id"] for csn in CSNS for f in results[csn]["res"]["findings"]
            if (f.get("detail") or {}).get("topic") == "transcript"} == {bret["finding_id"], karly["finding_id"]}


def test_c1_has_no_money_at_risk_without_a_registry_policy(results):
    """Stanley Bernhard's plan is Medicare Advantage and the registry has no sepsis policy for it, so no finding claims
    money at risk and there's no payer-review scenario (DEMO.md: never invent a policy)."""
    res = results["9100000001"]["res"]
    fs = {x["code_to"]: x for x in res["findings"] if x.get("code_to")}
    assert fs["G9341"]["dollars_delta"] == 0.0 and fs["N179"]["dollars_delta"] == 0.0
    assert all(not x.get("dollars_at_risk") for x in res["findings"])
    assert not any(c["kind"] == "payer_policy" for c in res["checks"])
    assert not results["9100000001"]["body"]["drg"].get("scenarios")


# --- codes, DRGs and prices ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_codes_match_expected(results, case_id):
    for csn, c in EXPECTED[case_id]["codes"].items():
        rec = results[csn]["res"]["recomputed"]["dx"]
        if case_id.startswith("c3"):
            # IV.G fixes the first-listed diagnosis; the order of the others on an outpatient claim isn't fixed
            got = [x["code"] for x in rec]
            assert got[:1] == c["dx_expected"][:1] and sorted(got) == sorted(c["dx_expected"]), got
            continue
        want = {x["code"]: x.get("poa") for x in c["expected"]}
        got = {x["code"]: x.get("poa") for x in rec}
        extra = set(got) - set(want) - KNOWN_CODE_EXTRA.get(csn, set())
        assert not extra and set(want) <= set(got), f"{csn}: engine {sorted(got)}, expected {sorted(want)}"
        assert {k: got[k] for k in want} == want, f"{csn} POA"
        assert rec[0]["code"] == c["expected"][0]["code"], f"{csn} principal or first-listed"
        if c.get("px"):
            # UHDDS fixes only the principal procedure; the others are compared as a set
            got_px = [p["code"] for p in results[csn]["res"]["recomputed"]["px"]]
            want_px = [p["code"] for p in c["px"]]
            assert got_px[:1] == want_px[:1] and sorted(got_px) == sorted(want_px), f"{csn} px {got_px}"


@pytest.mark.parametrize("case_id", ["c1-medicine", "c5-births"])
def test_drgs_and_prices_match_expected_with_the_cms_grouper(results, case_id):
    from ccc.drg import grouper

    for csn, d in EXPECTED[case_id]["drg"].items():
        g = results[csn]["res"]["grouping"]
        p = results[csn]["res"]["price"]
        for side in ("as_billed", "recomputed"):
            assert g[side]["drg"] == d[side]["drg"], f"{csn} {side}"
            assert p[side]["weight"] == d[side]["weight"] and p[side]["amount"] == d[side]["price"], f"{csn} {side}"
            if grouper.available():
                assert g[side]["grouper_run"] == "cms_java", "the CMS grouper (JVM) confirms the DRG"
        steps = {s["code"] for s in results[csn]["body"]["drg"]["steps"]}
        assert {s["code"] for s in d.get("steps") or []} <= steps
    if case_id == "c5-births":
        sc = results["9100000005"]["body"]["drg"]["scenarios"]
        q = next(s for s in sc if s["id"].startswith("if_answered"))
        assert (q["recomputed"]["drg"], q["recomputed"]["price"]) == ("787", 12397.2)


def test_reprice_once_per_claim(results):
    r1 = results["9100000001"]["res"]["reprice"]
    d1 = EXPECTED["c1-medicine"]["drg"]["9100000001"]
    assert [(x["scenario"], x["drg"], x["price"]) for x in r1 if x["scenario"] in ("as_billed", "with_findings")
            and x["record"] == "facility_claim"] == \
        [("as_billed", "871", d1["as_billed"]["price"]), ("with_findings", "871", d1["recomputed"]["price"])]
    # The ED physician's documented critical care raises his claim: 99285 to 99291, priced once with the change
    pro1 = {c["claim_id"]: c for c in results["9100000001"]["res"]["pro_claims"]}
    exp1 = EXPECTED["c1-medicine"]["pro_pricing"]["C1-PC-01"]
    assert (pro1["C1-837P-01"]["before"]["allowed"], pro1["C1-837P-01"]["after"]["allowed"], pro1["C1-837P-01"]["delta"]) \
        == (exp1["as_billed"]["amount"], exp1["recomputed"]["amount"], exp1["delta"]) == (164.10, 191.28, 27.18)
    cc = next(f for f in results["9100000001"]["res"]["findings"] if f["type"] == "level")
    assert (cc["code_from"], cc["code_to"], cc["direction"], cc["critical"], cc["dollars_delta"]) == \
        ("99285", "99291", "up", True, 27.18)
    assert cc["evidence"][0]["quote"].startswith("Critical care time: 45 minutes")
    r5 = results["9100000005"]["res"]
    assert r5["facility_delta"] == -4543.47
    assert sum(f["dollars_delta"] or 0 for f in r5["findings"] if f["record"] == "facility_claim"
               and f["csn"] == "9100000005") == -4543.47
    pro = {c["claim_id"]: c for c in results["9100000002"]["res"]["pro_claims"]}
    assert pro["C2-837P-01"].get("delta") is None  # the visit level is a coder's review, not a correction
    pro3 = {c["claim_id"]: c for c in results["9100000003"]["res"]["pro_claims"]}
    exp3 = _find_key(EXPECTED["c3-surgery"], "allowed_before"), _find_key(EXPECTED["c3-surgery"], "allowed_after")
    assert (pro3["C3-837P-01"]["before"]["allowed"], pro3["C3-837P-01"]["after"]["allowed"]) == exp3
    # The hospitals' outpatient claims, priced from APCs: the corrections don't move them.
    for case_id, csn in (("c2-emergency", "9100000002"), ("c3-surgery", "9100000003")):
        rp = EXPECTED[case_id]["reprice"]
        op = results[csn]["res"]["price"]["outpatient"]
        assert (op["as_billed"]["amount"], op["recomputed"]["amount"]) == (rp["facility_before"], rp["facility_after"])
        paid = {ln.get("paid_apc") for ln in op["as_billed"]["lines"]} - {None}
        assert paid == {rp["facility_apc"]}
        assert results[csn]["body"]["drg"]["outpatient"]["delta"] == rp["facility_delta"] == 0.0


# --- checks, signals, records, queries --------------------------------------------------------------------------------
@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_checks_match_expected(results, case_id):
    csns = set(EXPECTED[case_id]["codes"])
    mine = [c for csn in csns for c in results[csn]["res"]["checks"]]
    for e in EXPECTED[case_id].get("checks") or []:
        hits = [c for c in mine if c["kind"] == e["kind"] and c["result"] == e["result"]]
        assert hits, f"{e['check_id']} {e['kind']} {e['result']}: engine has {[(c['kind'], c['result']) for c in mine]}"
        if e["kind"] == "payer_policy":
            d = hits[0]["detail"]
            assert (d["systemic_rise"], d["threshold"], d["baseline"]["total"]) == (3, 2, 0)
            assert hits[0]["rule_versions"][0]["version_id"] == "CC.PP.073-2025-11"
            assert hits[0]["if_denied"]["as_billed"]["drg"] == "195"


@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_signals_match_expected(results, case_id):
    csns = set(EXPECTED[case_id]["codes"])
    mine = {(csn, s["rule_id"]): s for csn in csns for s in results[csn]["res"]["signals_all"]}
    for e in EXPECTED[case_id].get("signals") or []:
        csn = next((c for c in csns if (c, e["rule_id"]) in mine), None)
        assert csn, f"{e['signal_id']} {e['rule_id']} missing"
        s = mine[(csn, e["rule_id"])]
        if (csn, e["rule_id"]) not in KNOWN_SIGNAL_LABEL and e["rule_id"] not in ("SIG-HELLP",):
            assert s.get("met"), e["rule_id"]
        assert s["indicators"] or e["rule_id"] == "SIG-HELLP"


@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_records_match_expected(results, case_id):
    csns = set(EXPECTED[case_id]["codes"])
    mine = [(r["record"], r["status"]) for csn in csns for r in results[csn]["body"]["records"]]
    for e in EXPECTED[case_id]["records"]:
        assert (e["record"], e["status"]) in mine, f"{e['label']}: {e['record']} {e['status']} not in {mine}"


@pytest.mark.parametrize("case_id", sorted(EXPECTED))
def test_queries_match_expected(results, case_id):
    csns = set(EXPECTED[case_id]["codes"])
    mine = [f for csn in csns for f in results[csn]["res"]["findings"] if f["type"] == "missing_documentation"]
    assert len([f for f in mine if key(f) not in KNOWN_EXTRA]) == len(EXPECTED[case_id].get("queries") or [])
    for f in mine:
        assert f["dollars_delta"] is None and f["detail"].get("query", {}).get("condition")


# --- the payload -------------------------------------------------------------------------------------------------------
SPEC_KEYS = {"csn", "patient", "hospital", "payer", "attending", "admit_ts", "discharge_ts", "lanes", "codes", "drg",
             "records", "findings", "actions", "versions", "links", "receipts"}


@pytest.mark.parametrize("csn", CSNS)
def test_payload_has_the_spec_shape(results, csn):
    b = results[csn]["body"]
    assert SPEC_KEYS <= set(b)
    assert set(b["lanes"]) >= {"vitals", "labs", "meds", "orders", "notes", "transcripts", "signals", "labor"}
    assert set(b["codes"]) >= {"final", "path_a", "path_b", "suggested"}
    assert set(b["drg"]) >= {"as_billed", "recomputed", "payer_method", "steps"}
    assert b["versions"]["mode"] == "reproduce" and b["versions"]["selected"]
    assert [r["id"] for r in b["receipts"]][:2] == ["as_billed", "recomputed"]
    fids = {f["finding_id"] for f in b["findings"]}
    for r in b["records"]:
        for i in r["items"]:
            assert not i["finding_id"] or i["finding_id"] in fids or i["finding_id"].startswith("f-")
    for f in b["findings"]:
        assert f["rule_versions"] and all(r.get("version_id") and r.get("citation") for r in f["rule_versions"])
        assert f["status"] in ("open", "in_progress", "resolved", "dismissed")


def test_every_rule_the_cases_cite_is_in_the_registry(con):
    from ccc import rules

    cited: dict[str, set] = {}

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("rule_id"), str):
                cited.setdefault(x["rule_id"], set()).add(x.get("version_id"))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(list(EXPECTED.values()))
    assert len(cited) >= 30
    missing = []
    for rid, vids in sorted(cited.items()):
        h = rules.history(rid, con=con) if hasattr(rules, "history") else None
        rows = db.rows("SELECT version, version_id FROM rule_version WHERE rule_id = ?", [rid], con=con)
        if not rows:
            missing.append(rid)
            continue
        cit = db.scalar("SELECT citation FROM rule WHERE rule_id = ?", [rid], con=con)
        assert cit, f"{rid} has no citation"
        for vid in vids - {None}:
            assert vid in {r["version_id"] for r in rows}, f"{rid}: version {vid} not registered"
        assert h is None or h
    assert not missing, f"not in the registry: {missing}"


# --- replay: the two clocks --------------------------------------------------------------------------------------------
SYN = "9199000001"  # a Medicare pneumonia discharge on 5 October 2026 (Simulated), between the FR and CN deployments


@pytest.fixture(scope="session")
def october_discharge(engines_db, results):
    with db.connect(path=engines_db) as c:
        acct = "7399000001"
        for t, k, v in (("patient", "pat_id", "P9199001"), ("encounter", "csn", SYN), ("hsp_account", "hsp_account_id", acct),
                        ("account_dx", "hsp_account_id", acct), ("account_drg", "hsp_account_id", acct)):
            c.execute(f"DELETE FROM {t} WHERE {k} = ?", [v])
        db.insert("patient", [{"pat_id": "P9199001", "mrn": "S9199001", "name": "Simulated Patient", "sex": "M",
                               "birth_date": dt.date(1951, 3, 2), "zip": "28204", "payer_id": "medicare"}], con=c)
        db.insert("encounter", [{"csn": SYN, "pat_id": "P9199001", "hospital_id": "lakeshore", "setting": "inpatient",
                                 "template": "medicine", "service_line": "medicine",
                                 "admit_ts": dt.datetime(2026, 10, 2, 14, 0), "discharge_ts": dt.datetime(2026, 10, 5, 11, 0),
                                 "payer_id": "medicare", "hsp_account_id": acct, "chart_level": False,
                                 "status": "billed"}], con=c)
        db.insert("hsp_account", [{"hsp_account_id": acct, "pat_id": "P9199001", "hospital_id": "lakeshore",
                                   "payer_id": "medicare", "account_class": "inpatient",
                                   "admit_date": dt.date(2026, 10, 2), "discharge_date": dt.date(2026, 10, 5),
                                   "total_charges": 18400.0}], con=c)
        db.insert("account_dx", [{"hsp_account_id": acct, "line": 1, "code": "J189", "poa": "Y",
                                  "version_id": "ICD10CM-FY2027", "source": "final"}], con=c)
        db.insert("account_drg", [{"hsp_account_id": acct, "kind": "billed", "grouper_version": "MS-DRG v44", "drg": "195",
                                   "mdc": "04", "weight": 0.6062, "payer_id": "medicare",
                                   "computed_ts": dt.datetime(2026, 10, 6, 8, 0)}], con=c)
    return SYN


@pytest.mark.parametrize("as_of, mode, version, weights, weight", [
    ("2026-10-06", "reproduce", None, "CMS-1849-FR", 0.6062),      # what was deployed when the claim went out
    ("2026-10-12", "reproduce", None, "CMS-1849-CN", 0.6063),      # after the correction was deployed on 9 October
    (None, "reprice", None, "CMS-1849-CN", 0.6063),                # what applies to 5 October as known now
    (None, "reprice", "CMS-1849-FR", "CMS-1849-FR", 0.6062),       # a pinned version
])
def test_replay_fr_against_cn_for_an_october_discharge(con, october_discharge, as_of, mode, version, weights, weight):
    from ccc import reconcile

    res = reconcile.run(october_discharge, con, as_of=as_of, mode=mode, version=version, now=AS_OF)
    p = res["price"]["as_billed"]
    assert res["grouping"]["as_billed"]["drg"] == "195"
    assert (p["versions"]["msdrg_weights"]["version_id"], p["weight"]) == (weights, weight)
    assert res["findings"] == []  # no chart: the account's own codes, repriced


def test_replay_c5_professional_claim_under_cpt_2027(con):
    from ccc import reconcile
    from ccc.reconcile.payload import payload

    body = payload(reconcile.run("9100000005", con, mode="reprice", version="cpt-2027", now=AS_OF))
    pc = body["pro_claim"]
    codes = [ln["code"] for ln in pc["lines"]]
    assert pc["year"] == "CY2027" and {"59081", "59083", "59502"} <= set(codes) and "59510" not in codes
    exp = EXPECTED["c5-births"]["pro_claim_2026_vs_2027"]
    assert pc["total"] == exp["repriced_2027"]["total"] == 2555.23  # each line rounded, then summed
    assert pc["compare"]["year"] == "CY2026" and pc["compare"]["total"] == 2158.24
    assert pc["difference"] == exp["difference"] == 396.99
    by_code = {ln["code"]: ln for ln in pc["lines"]}
    assert by_code["59425"]["amount"] == 505.28 and by_code["59425"]["date"] == "2026-08-30"  # 4 visits before 9/1
    assert sum(1 for ln in pc["lines"] if ln["code"] == "99213" and ln["date"] < "2027-01-01") == 7
    assert "59410" not in by_code and "99214" not in {ln["code"] for ln in pc["lines"] if ln["date"] < "2027-01-01"}
    # The replay's record was moved once: the due date is the same as the as-billed view's 2027 comparison
    billed = payload(reconcile.run("9100000005", con, now=AS_OF))["pro_claim"]["transition_2027"]
    for t in (pc["transition_2027"], billed):
        assert (t["edd"], t["shift_days"], t["gestational_age_at_delivery"]) == ("2027-01-20", 24, "37w3d")
    assert pc["transition_2027"]["shift_basis"] == ("Care moved 24 days so labor starts on 1 January 2027 and the "
                                                    "delivery falls on 2 January 2027.")
    days = {d["date"]: d["code_2027"] for d in body["lanes"]["labor"]["calendar_days"]}
    assert days == {"2027-01-01": "59081", "2027-01-02": "59083"}
    assert body["versions"]["mode"] == "reprice" and body["versions"]["shift_days"] == 24
    assert {v["version_id"] for v in body["versions"]["selected"]} >= {"cpt-2027", "pfs-cy2027"}
    assert body["drg"]["recomputed"]["drg"] == "788"  # the facility claim doesn't change with CPT
    # One precision in the headline sentence: every amount to the cent
    assert {p["format"] for p in body["headline"]["parts"] if isinstance(p, dict)} == {"usd_cents"}
    assert all(x in body["headline"]["text"] for x in ("$2,555.23", "$2,158.24", "$396.99")), body["headline"]["text"]


# --- the API -----------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(engines_db, october_discharge, monkeypatch):
    from starlette.testclient import TestClient

    import server

    monkeypatch.setenv("CCC_DB", str(engines_db))
    with TestClient(server.app) as c:
        yield c


def test_api_encounter_and_replay(client):
    j = client.get("/api/encounter/9100000005").json()
    assert j["csn"] == "9100000005" and j["drg"]["recomputed"]["drg"] == "788"
    assert {f["type"] for f in j["findings"]} >= {"invalid_for_setting", "sequencing", "poa", "documented_not_coded"}
    assert j["served"]["source"] in ("stored", "computed")
    baby = client.get("/api/encounter/9100000006").json()
    assert baby["drg"]["as_billed"]["drg"] == "795" and baby["links"]["mother_csn"] == "9100000005"
    r = client.get(f"/api/encounter/{SYN}/replay", params={"as_of": "2026-10-06"}).json()
    assert r["drg"]["as_billed"]["version_id"] == "CMS-1849-FR" and r["versions"]["mode"] == "reproduce"
    r = client.get(f"/api/encounter/{SYN}/replay", params={"mode": "reprice"}).json()
    assert r["drg"]["as_billed"]["version_id"] == "CMS-1849-CN"
    r = client.get("/api/encounter/9100000005/replay", params={"mode": "reprice", "version": "cpt-2027"}).json()
    assert r["pro_claim"]["year"] == "CY2027" and r["served"]["source"] == "replay"
    assert client.get("/api/encounter/9100000005/replay", params={"mode": "sideways"}).status_code == 400
    assert client.get("/api/encounter/9100000005/replay", params={"version": "nope"}).status_code == 404
    assert client.get("/api/encounter/123/replay").status_code == 404
    assert client.get("/api/encounter/123").status_code == 404


# --- writing, and the impact calculators ---------------------------------------------------------------------------------
def test_store_keeps_statuses_and_feeds_impact(engines_db, october_discharge, results, monkeypatch, tmp_path):
    import sys

    if str(paths.TOOLS) not in sys.path:
        sys.path.insert(0, str(paths.TOOLS))
    import reconcile_check
    from ccc import reconcile, refdata, rules
    from ccc.changewatch import impact as cwi
    import importlib

    from ccc.reconcile import impact, store

    snapshot = importlib.import_module("ccc.evidence.snapshot")

    monkeypatch.setenv("CCC_DB", str(engines_db))
    monkeypatch.setattr(snapshot, "SNAPSHOTS", tmp_path / "snapshots")
    with db.connect(path=engines_db) as c, refdata.using(c):
        for csn in CSNS + [SYN]:
            store.store(reconcile.run(csn, c, path_a="off", now=AS_OF), c)
        c.execute("UPDATE finding SET status = 'in_progress' WHERE finding_id = 'f-9100000005-ch15-o1413-o1414'")
        store.store(reconcile.run("9100000005", c, path_a="off", now=AS_OF), c)
        rows = db.rows("SELECT finding_id, status, csn FROM finding WHERE source = 'engines'", con=c)
        assert {r["finding_id"]: r["status"] for r in rows}["f-9100000005-ch15-o1413-o1414"] == "in_progress"
        assert "f-9100000006-bc-maternal-transfusion" in {r["finding_id"] for r in rows}
        assert db.scalar("SELECT count(*) FROM account_drg WHERE kind = 'recomputed'", con=c) == 4
        snap = db.rows("SELECT * FROM evidence_snapshot WHERE csn = '9100000005'", con=c)
        assert snap and len(snap[0]["sha256"]) == 64 and (tmp_path / "snapshots" / "9100000005").exists()
        assert store.stored_payload("9100000005", c)["drg"]["recomputed"]["drg"] == "788"
    import api_encounters

    with db.reader(path=engines_db) as c:
        baby = api_encounters._live(store.stored_payload("9100000006", c), "9100000006", c)
    assert {f["record"] for f in baby["findings"]} >= {"facility_claim", "birth_certificate"}
    impact.register()
    out = rules.impact(version_id="CMS-1849-CN")
    assert out["available"] and out["count"] == 1 and out["receipts"][0]["id"] == "7399000001"
    assert reconcile_check.check_payload(out, required=True) == []
    with db.reader(path=engines_db) as c:
        corr = impact.fy2027_correction(c)
        cw = impact.correction_impact(c, {"from_version": "CMS-1849-FR", "to_version": "CMS-1849-CN"})
    a = corr["accounts"][0]
    # One figure everywhere: the release sets priced together (weights, standardized amount, wage index)
    assert corr["versions"]["from"] == {"release": "ipps-fy2027-fr", "msdrg_weights": "CMS-1849-FR",
                                        "pricing_ipps": "ipps-fy2027-fr"}
    assert (a["csn"], a["drg"], a["payer_id"]) == (SYN, "195", "medicare") and a["delta"] == round(a["reprice"] - a["reproduce"], 2)
    assert out["amount"] == corr["amount"] == cw["dollars"] and cw["counts"]["accounts"] == corr["count"] == 1
    assert reconcile_check.check_payload(cw) == []
    cpt = rules.impact(version_id="cpt-2027")
    assert cpt["available"] and abs(cpt["amount"] - EXPECTED["c5-births"]["pro_claim_2026_vs_2027"]["difference"]) <= 0.05
    assert reconcile_check.check_payload(cpt) == []
    assert cwi is not None


# --- rules that need the code sets ----------------------------------------------------------------------------------------
def test_build_codes_for_a_newborn_from_rows(con):
    from ccc import codebuilder, refdata

    enc = {"csn": "T2", "setting": "newborn", "admit_ts": "2026-12-09T03:00:00", "discharge_ts": "2026-12-11T12:00:00",
           "age": 0, "sex": "F", "delivery_ts": "2026-12-09T03:00:00"}
    notes = [{"note_id": "T2-n1", "csn": "T2", "kind": "hp", "author_role": "physician", "provider_documentation": True,
              "status": "signed", "signed_ts": "2026-12-09T09:00:00", "service_from": "2026-12-09T08:00:00",
              "text": "NEWBORN H&P\nTerm female born at 39 weeks by repeat cesarean delivery.\nHepatitis B vaccine given.\n"}]
    rows = {"encounter": enc, "notes": notes,
            "ob_delivery": {"csn": "T2", "baby_csn": "T2", "delivery_ts": "2026-12-09T03:00:00", "plurality": 1}}
    with refdata.using(con):
        out = codebuilder.build_codes(enc, None, evidence=rows, con=con)
    codes = [c["code"] for c in out["dx"]]
    assert codes[0] == "Z3801" and "Z23" in codes
    assert not any(c.startswith(("Z37", "Z3A")) for c in codes)  # the outcome of delivery is the mother's code


@pytest.mark.parametrize("year, counted", [(2026, False), (2027, True)])
def test_pc07_v5_counts_a_missing_poa_as_not_present(con, year, counted):
    from ccc import quality, refdata

    ev = {"csn": "T3", "encounter": {"status": "discharged"}, "mar": [],
          "ob_delivery": {"csn": "T3", "delivery_ts": dt.datetime(year, 1 if year == 2027 else 12, 3, 4, 0), "ga_weeks": 39}}
    with refdata.using(con):
        out = quality.pc07(ev, [{"code": "N179", "poa": None}], [])
    assert out["version"] == ("CMS1028v5.1" if year == 2027 else "CMS1028v4")
    assert out["pc07a"]["numerator"] is counted and out["pc07b"]["numerator"] is counted


def test_chondroplasty_bundles_into_meniscectomy_in_the_same_knee(con):
    from ccc.edits import ncci

    day = dt.date(2026, 11, 12)
    base = {"prov_id": "p1", "dos": day, "units": 1}
    lines = [{**base, "charge_id": "a", "code": "29881", "modifiers": ["RT"]},
             {**base, "charge_id": "b", "code": "29877", "modifiers": ["59", "RT"]}]
    hits = ncci(lines)
    assert [(h["rule_id"], h["code"], h["against"], h["modifier_ignored"]) for h in hits] == \
        [("NCCI-CH4-E6", "29877", "29881", True)]
    other_knee = [lines[0], {**lines[1], "modifiers": ["59", "LT"]}]
    assert ncci(other_knee) == []


# --- the Alphabetic Index lookup, from path A spans and from the note rules (development-style statements) ----------
def _a_span(note_id: str, text: str, phrase: str, assertion: str = "present", terms=None, quals=None, onset=None) -> dict:
    i = text.index(phrase)
    return {"span_id": f"{note_id}:{i}-{i + len(phrase)}", "note_id": note_id, "start": i, "end": i + len(phrase),
            "text": phrase, "concept": phrase.lower(), "kind": "condition", "assertion": assertion,
            "timing": {"onset": onset}, "qualifiers": quals or [], "index_terms": terms or [],
            "provider_documentation": True}


def _note(note_id: str, csn: str, kind: str, when: str, text: str) -> dict:
    return {"note_id": note_id, "csn": csn, "kind": kind, "author_role": "physician", "provider_documentation": True,
            "status": "signed", "signed_ts": when, "service_from": when, "text": text}


def test_path_a_spans_reach_the_index_with_the_same_gates(con):
    from ccc import codebuilder, refdata

    enc = {"csn": "T4", "setting": "inpatient", "admit_ts": "2026-10-20T04:00:00", "discharge_ts": "2026-10-23T12:00:00",
           "age": 71, "sex": "F"}
    n1 = ("HISTORY AND PHYSICAL\nASSESSMENT AND PLAN\n1. Acute exacerbation of COPD.\n2. Cellulitis of the left lower "
          "leg.\n3. AKI on CKD 3b.\n4. Paroxysmal atrial fibrillation.\n")
    n2 = ("PROGRESS NOTE\nASSESSMENT\n1. Syncope due to sinus node dysfunction.\n2. No AKI: creatinine at baseline.\n"
          "3. H. pylori pending.\n4. History of colon polyps.\n")
    notes = [_note("T4-n1", "T4", "hp", "2026-10-20T05:00:00", n1), _note("T4-n2", "T4", "progress", "2026-10-22T08:00:00", n2)]
    spans = [_a_span("T4-n1", n1, "Acute exacerbation of COPD", onset="present_on_admission"),
             _a_span("T4-n1", n1, "Cellulitis of the left lower leg", onset="present_on_admission"),
             _a_span("T4-n1", n1, "AKI on CKD 3b"),
             _a_span("T4-n1", n1, "atrial fibrillation", quals=["paroxysmal"], terms=["Fibrillation", "atrial"]),
             _a_span("T4-n2", n2, "Syncope due to sinus node dysfunction"),
             _a_span("T4-n2", n2, "sinus node dysfunction"),
             _a_span("T4-n2", n2, "AKI", assertion="absent"),
             _a_span("T4-n2", n2, "H. pylori", assertion="possible"),
             _a_span("T4-n2", n2, "colon polyps", assertion="historical")]
    with refdata.using(con):
        out = codebuilder.build_codes(enc, spans, evidence={"encounter": enc, "notes": notes}, con=con)
    got = {c["code"]: c for c in out["dx"]}
    assert set(got) == {"J441", "L03116", "I480", "I495"}
    assert got["J441"]["poa"] == "Y" and got["L03116"]["poa"] == "Y"   # the reader's onset, present on admission
    assert all(c["path"] == "A" for c in out["dx"])
    # left out: AKI ruled out on day 3, syncope explained by its cause (I.B.4-5), a pending test, a history


def test_note_rules_reach_the_index_for_lines_the_lexicon_doesnt_name(con):
    from ccc import codebuilder, refdata

    enc = {"csn": "T5", "setting": "emergency", "admit_ts": "2026-12-05T09:30:00", "discharge_ts": "2026-12-05T13:15:00",
           "age": 34, "sex": "F"}
    note = ("ED PROVIDER NOTE\nRolled her ankle stepping off a curb.\nMDM: Acute uncomplicated injury.\n"
            "Dx: Right ankle sprain.\n")
    with refdata.using(con):
        out = codebuilder.build_codes(enc, None, evidence={"encounter": enc, "notes": [
            _note("T5-n1", "T5", "ed", "2026-12-05T10:00:00", note)]}, con=con)
    assert [c["code"] for c in out["dx"]] == ["S93401A"]  # the 7th character for initial care; no generic injury code
    clinic = {"csn": "T6", "setting": "clinic", "admit_ts": "2026-12-08T09:00:00", "discharge_ts": "2026-12-08T09:30:00",
              "age": 62, "sex": "M"}
    text = "OFFICE VISIT\nA/P:\nHypothyroidism - TSH 2.1 on levothyroxine 88 mcg, continue.\nNo GERD symptoms.\n"
    with refdata.using(con):
        out = codebuilder.build_codes(clinic, None, evidence={"encounter": clinic, "notes": [
            _note("T6-n1", "T6", "clinic", "2026-12-08T09:20:00", text)]}, con=con)
    assert [c["code"] for c in out["dx"]] == ["E039"]


def test_payload_cleanups_for_the_view(results):
    baby = results["9100000006"]["body"]["lanes"]["vitals"]
    hr = next(v for v in baby if v["measure"] == "hr")
    assert {(b["from"], b["to"]) for b in hr["bands"]} == {(205, None), (None, 100)}
    assert all(b.get("source") and "SIRS" not in b["label"] for v in baby for b in v["bands"])
    adult = next(v for v in results["9100000001"]["body"]["lanes"]["vitals"] if v["measure"] == "hr")
    assert any("SIRS" in b["label"] for b in adult["bands"])
    for r in results.values():
        lanes = r["body"]["lanes"]
        assert not any("{" in (x.get("unit") or "") for x in lanes["vitals"] + lanes["labs"])
    drg = results["9100000001"]["body"]["drg"]
    assert drg["as_billed"]["title"] == "Septicemia or severe sepsis without MV >96 hours with MCC"
    for fam in [drg["family"]] + [sc["family"] for sc in drg.get("scenarios") or []]:
        assert len({x["drg"] for x in fam}) == len(fam) and all(x["title"][:1].isupper() and not x["title"].isupper()
                                                                  for x in fam)



def test_reproduction_defaults_to_the_original_pricing_time(con, october_discharge):
    from ccc import reconcile

    res = reconcile.run(october_discharge, con, now=AS_OF)  # no as_of: priced on 6 October, before the correction
    assert res["as_of"] == dt.datetime(2026, 10, 6, 8, 0)
    assert res["price"]["as_billed"]["versions"]["msdrg_weights"]["version_id"] == "CMS-1849-FR"
    assert res["price"]["as_billed"]["versions"]["pricing_ipps"]["version_id"] == "ipps-fy2027-fr"


def test_population_drilldown_shows_the_stored_findings(engines_db, october_discharge, monkeypatch):
    from ccc import reconcile, refdata
    from ccc.reconcile.payload import payload

    monkeypatch.setenv("CCC_DB", str(engines_db))
    with db.connect(path=engines_db) as c:
        c.execute("DELETE FROM finding WHERE finding_id = 'PF-T1'")
        c.execute("DELETE FROM reprice WHERE csn = ? AND scenario IN ('as_billed', 'with_findings')", [SYN])
        db.insert("finding", [{"finding_id": "PF-T1", "csn": SYN, "hsp_account_id": "7399000001", "module": "inpatient",
                               "type": "documented_not_coded", "record": "facility_claim", "code_to": "J9601",
                               "summary": "Acute respiratory failure documented, not coded (Simulated).",
                               "evidence": "[]", "rule_versions": "[]", "paths": "{}", "confidence": "medium",
                               "direction": "up", "dollars_delta": 3120.55, "status": "open", "source": "population"}],
                  con=c)
        db.insert("reprice", [{"hsp_account_id": "7399000001", "csn": SYN, "scenario": "as_billed", "drg": "195",
                               "price": 4090.33, "record": "facility_claim"},
                              {"hsp_account_id": "7399000001", "csn": SYN, "scenario": "with_findings", "drg": "193",
                               "price": 7210.88, "record": "facility_claim"}], con=c)
    refdata.clear_cache()
    with db.reader(path=engines_db) as c:
        body = payload(reconcile.run(SYN, c, now=AS_OF))
    f = next(x for x in body["findings"] if x["finding_id"] == "PF-T1")
    assert f["source"] == "population" and f["dollars_delta"] == 3120.55
    rec = {r["id"]: r["amount"] for r in body["receipts"]}
    assert rec["recomputed"] - rec["as_billed"] == pytest.approx(3120.55) and rec["PF-T1"] == 3120.55
    assert body["drg"]["recomputed"]["drg"] == "193" and body["population"]["dollars"] == 3120.55
    shown = [f["record_source"], body["population"]["source"], body["population"]["note"]]
    assert not _served_text_problems(body) and not any(re.search(r"[a-z)]: [a-z]", t) for t in shown), shown


def test_professional_replay_uses_the_pinned_fee_schedule(con):
    from ccc import reconcile, rules

    if not rules.get_version("pfs-cy2025", con):
        pytest.skip("the CY2025 physician fee schedule isn't loaded")
    res = reconcile.run("9100000003", con, mode="reprice", version="pfs-cy2025", path_a="off", now=AS_OF)
    pc = next(p for p in res["pro_claims"] if p["claim_id"] == "C3-837P-01")
    assert {ln["version_id"] for ln in pc["before"]["lines"] + pc["after"]["lines"]} == {"pfs-cy2025"}
    # Priced on the CY2025 schedule, not the CY2026 one the claim was billed under
    exp = (_find_key(EXPECTED["c3-surgery"], "allowed_before"), _find_key(EXPECTED["c3-surgery"], "allowed_after"))
    assert (pc["before"]["allowed"], pc["after"]["allowed"]) != exp and pc["after"]["allowed"] < pc["before"]["allowed"]


# --- domain review: coding, quality and maternity rules ----------------------------------------------------------------
def _codes_from_note(con, text: str, setting: str = "inpatient", kind: str = "discharge", extra_notes=(), **enc):
    from ccc import codebuilder, refdata

    e = {"csn": "T9", "setting": setting, "admit_ts": "2026-11-02T10:00:00", "discharge_ts": "2026-11-05T12:00:00",
         "age": 61, "sex": "F", **enc}
    notes = [{"note_id": "T9-n1", "csn": "T9", "kind": kind, "author_role": "physician", "provider_documentation": True,
              "status": "signed", "signed_ts": "2026-11-05T11:00:00", "service_from": "2026-11-05T10:00:00",
              "text": text}] + list(extra_notes)
    with refdata.using(con):
        out = codebuilder.build_codes(e, None, evidence={"encounter": e, "notes": notes}, con=con)
    return {c["code"]: c for c in out["dx"]}, out


@pytest.mark.parametrize("text, has, lacks", [
    ("DISCHARGE DIAGNOSES\n1. Sepsis without organ dysfunction due to pneumonia.\n", {"A419"}, {"R6520"}),
    ("DISCHARGE DIAGNOSES\n1. Septic shock.\n", {"A419", "R6521"}, set()),
    ("DISCHARGE DIAGNOSES\n1. Acute renal insufficiency.\n", {"N289"}, {"N179"}),
    ("DISCHARGE DIAGNOSES\n1. Respiratory failure with hypoxia.\n", {"J9691"}, {"J9601"}),
    ("DISCHARGE DIAGNOSES\n1. Acute respiratory failure with hypoxia and hypercapnia.\n", {"J9601", "J9602"}, {"J9600"}),
    ("DISCHARGE DIAGNOSES\n1. Morbid obesity.\n", {"E6601"}, {"E66813"}),
    ("DISCHARGE DIAGNOSES\n1. E. coli pneumonia.\n", {"J155"}, {"J189"}),
    ("DISCHARGE DIAGNOSES\n1. Chronic kidney disease stage 5; transplant workup pending.\n", {"N185"}, {"N186"}),
    ("DISCHARGE DIAGNOSES\n1. Hypertension.\n2. Chronic systolic heart failure.\n3. End-stage renal disease.\n",
     {"I132", "N186"}, {"I130"}),
    ("DISCHARGE DIAGNOSES\n1. Type 1 diabetes with chronic kidney disease stage 3a.\n", {"E1022", "N1831"}, {"E109"}),
    ("DISCHARGE DIAGNOSES\n1. Type 2 diabetes.\n2. Acute kidney injury.\n", {"E119", "N179"}, {"E1122"}),
])
def test_review_code_rules(con, text, has, lacks):
    codes, _ = _codes_from_note(con, text)
    assert has <= set(codes) and not (lacks & set(codes)), sorted(codes)


def test_review_preeclampsia_without_severe_features_and_superimposed(con):
    enc = {"setting": "obstetric_inpatient", "delivery_ts": "2026-11-03T09:00:00", "ga_weeks": 38, "method": "vaginal"}
    codes, _ = _codes_from_note(con, "DISCHARGE DIAGNOSES\n1. Preeclampsia without severe features, delivered.\n",
                                **enc)
    assert any(c.startswith("O140") for c in codes) and not any(c.startswith("O141") for c in codes), sorted(codes)
    codes, _ = _codes_from_note(con, "DISCHARGE DIAGNOSES\n1. Chronic hypertension with superimposed preeclampsia, "
                                     "delivered.\n", **enc)
    assert any(c.startswith("O11") for c in codes) and any(c.startswith("O10") for c in codes), sorted(codes)
    assert not any(c.startswith("O14") for c in codes)


def test_review_uncertain_only_at_discharge_and_poa(con):
    hp = {"note_id": "T9-n0", "csn": "T9", "kind": "hp", "author_role": "physician", "provider_documentation": True,
          "status": "signed", "signed_ts": "2026-11-02T12:00:00", "service_from": "2026-11-02T11:00:00",
          "text": "ASSESSMENT AND PLAN\n1. Possible pneumonia.\n2. Hyponatremia.\n"}
    codes, out = _codes_from_note(con, "DISCHARGE DIAGNOSES\n1. Hyponatremia, resolved.\n", extra_notes=[hp])
    assert "J189" not in codes and any(d["reason"] == "uncertain_not_at_discharge" for d in out["dropped"])
    assert codes["E871"]["poa"] == "Y"  # documented in the H&P
    codes, _ = _codes_from_note(con, "DISCHARGE DIAGNOSES\n1. Hyponatremia; we are unable to determine whether it was "
                                     "present on admission.\n")
    assert codes["E871"]["poa"] == "W"


def test_review_newborn_triplet_by_cesarean(con):
    from ccc import codebuilder, refdata

    enc = {"csn": "T8", "setting": "newborn", "admit_ts": "2026-11-09T03:00:00", "discharge_ts": "2026-11-12T12:00:00",
           "age": 0, "sex": "M"}
    rows = {"encounter": enc, "notes": [], "ob_delivery": {"csn": "M8", "baby_csn": "T8", "plurality": 3,
                                                          "delivery_ts": "2026-11-09T03:00:00",
                                                          "method": "primary_cesarean"}}
    with refdata.using(con):
        out = codebuilder.build_codes(enc, None, evidence=rows, con=con)
    assert out["dx"][0]["code"] == "Z3862"


def test_review_pc02_pc07_rules(con):
    from ccc import quality, refdata

    birth = dt.datetime(2026, 11, 3, 9, 0)
    ev = {"csn": "Q1", "encounter": {"status": "discharged"}, "notes": [], "flowsheet": [], "mar": [],
          "ob_episode": {"episode_id": "E1", "gravida": 2, "para": 1, "first_visit_date": dt.date(2026, 4, 1)},
          "ob_delivery": {"csn": "Q1", "delivery_ts": birth, "ga_weeks": 39, "plurality": 1, "presentation": "vertex",
                          "method": "primary_cesarean", "outcome": "live_birth",
                          "recorded_history_at_admission": {"gravida": 2, "para": 1, "term": 0, "preterm": 0,
                                                            "recorded_ts": "2026-11-03T07:00:00"}}}
    # G2 P1, yet no previous term or preterm birth recorded before delivery: nulliparous under CMS334v7.1
    out = quality.pc02(ev, [])
    assert out["truth"]["denominator"] and out["truth"]["numerator"] and out["version"] == "CMS334v7.1"
    ev["ob_delivery"]["presentation"] = "breech"
    assert quality.pc02(ev, [])["truth"]["denominator"] is False  # abnormal presentation excluded
    with refdata.using(con):
        w = quality.pc07({**ev, "ob_delivery": {**ev["ob_delivery"], "delivery_ts": dt.datetime(2027, 1, 3)}},
                         [{"code": "N179", "poa": "W"}], [])
        assert not w["pc07a"]["numerator"]  # W sits with Y in both versions
        acc = {**ev, "ob_delivery": {**ev["ob_delivery"], "delivery_ts": dt.datetime(2027, 1, 3)}}
        x = quality.pc07(acc, [{"code": "O43213", "poa": "Y"}], [{"code": "30233N1"}])
        assert x["numerator_exclusion"]["applies"] and not x["pc07a"]["numerator"]  # v5.1: accreta joins the exclusion
        y = quality.pc07(ev, [{"code": "O43213", "poa": "Y"}], [{"code": "30233N1"}])
        assert y["pc07a"]["numerator"]  # v4 excludes only increta and percreta


def test_review_birth_certificate_items(con):
    from ccc import quality

    labor = dt.datetime(2026, 11, 2, 22, 0)
    birth = dt.datetime(2026, 11, 3, 9, 0)
    mother = {"mar": [{"drug": "cefazolin", "route": "IV", "ts": dt.datetime(2026, 11, 3, 8, 40)},
                      {"drug": "platelets", "route": "IV", "ts": dt.datetime(2026, 11, 3, 10, 0)}],
              "ob_delivery": {"delivery_ts": birth, "labor_start_ts": labor, "method": "primary_cesarean",
                              "cesarean_decision_ts": dt.datetime(2026, 11, 3, 8, 15)},
              "ob_episode": {"gravida": 3, "para": 2}, "payer": {"kind": "medicaid"}}
    cert = {"fields": {"characteristics_of_labor_and_delivery": {"antibiotics_during_labor": False},
                       "maternal_morbidity": {"maternal_transfusion": False},
                       "mother": {"previous_live_births_now_living": 2}}}
    bc = quality.birth_certificate(mother, "B1", cert, [], [{"code": "30233R1"}])
    assert bc["differences"] == []  # prophylaxis isn't labor antibiotics; platelets aren't red cells; para isn't living
    assert any("item 26" in (a.get("note") or "") for a in bc["agreements"])


def test_review_pc08_clock_and_persistence(con):
    from ccc import quality
    from ccc.signals import engine as se

    t = dt.datetime(2026, 11, 2, 18, 52)
    fs = []
    for mins, sbp, dbp in ((0, 164, 106), (12, 166, 112), (30, 162, 108), (44, 150, 98)):
        fs += [{"measure": "sbp", "value": sbp, "ts": t + dt.timedelta(minutes=mins)},
               {"measure": "dbp", "value": dbp, "ts": t + dt.timedelta(minutes=mins)}]
    mar = [{"drug": "labetalol", "route": "IV push", "ts": t + dt.timedelta(minutes=20), "dose": "20", "unit": "mg"},
           {"drug": "labetalol", "route": "IV push", "ts": t + dt.timedelta(minutes=34), "dose": "40", "unit": "mg"}]
    ev = {"csn": "P8", "flowsheet": fs, "mar": mar, "notes": [], "times": {}}
    sig = se.severe_htn(ev)
    p8 = quality.pc08(sig)
    assert (p8["minutes_from_first_severe"], p8["met"], p8["persistent"]) == (20, True, True)
    assert p8["clock"].startswith("From the first severe-range reading (18:52)")
    assert p8["single_unconfirmed_reading"] is None  # 19:22 belongs to the treated episode
    calm = [r if r["ts"] == t else {**r, "value": 140 if r["measure"] == "sbp" else 90} for r in fs]
    s2 = se.severe_htn({**ev, "flowsheet": calm, "mar": []})
    tr = next(x for x in s2 if x["rule_id"] == "SIG-SEVERE-HTN-TREATMENT")
    assert tr["criteria"]["persistent"] is False and tr["met"] is None


def test_review_cpt_2027_delivery_and_labor_codes():
    from ccc.codebuilder import profee

    def ev(method, prior=0, cont=None, disch="2027-01-07T12:00:00"):
        d = {"csn": "M1", "delivery_ts": dt.datetime(2027, 1, 6, 1, 30), "labor_start_ts": dt.datetime(2027, 1, 5, 21, 0),
             "induction_start_ts": dt.datetime(2027, 1, 5, 18, 0), "method": method, "plurality": 1,
             "presentation": "vertex", "continuous_attendance": cont or []}
        return {"csn": "M1", "ob_delivery": d, "ob_episode": {"prior_cesareans": prior}, "mar": [], "flowsheet": [],
                "notes": [], "orders": [], "times": {"discharge": dt.datetime.fromisoformat(disch)}}
    lines = profee.maternity_lines(ev("vaginal"), 2027)
    codes = [ln["code"] for ln in lines]
    assert "59431" in codes and "59410" not in codes and "99238" in codes
    days = profee.labor_days(ev("vaginal"))
    assert [d["date"] for d in days] == ["2027-01-05", "2027-01-06"] and days[0]["code_2027"] == "59080"
    assert profee.labor_days(ev("vbac", prior=1))[0]["code_2027"] == "59081"  # a prior cesarean is never straightforward
    assert "59432" in [ln["code"] for ln in profee.maternity_lines(ev("vbac", prior=1), 2027)]
    cont = [{"from": "2027-01-05T23:00:00", "to": "2027-01-06T01:30:00"}]
    assert len(profee.labor_days(ev("vaginal", cont=cont))) == 1  # one continuous visit across midnight
    same_day = profee.maternity_lines(ev("vaginal", disch="2027-01-06T18:00:00"), 2027)
    assert "99238" not in [ln["code"] for ln in same_day if not ln.get("forecast")]


def test_review_ckd_stage_follows_the_codes_that_direct_it(con):
    codes, out = _codes_from_note(con, "ASSESSMENT AND PLAN\n1. Chronic kidney disease stage 3a.\n2. Hypertension.\n"
                                       "3. Type 2 diabetes with diabetic chronic kidney disease. Continue metformin.\n",
                                  setting="clinic", kind="progress", admit_ts="2026-11-02T09:00:00",
                                  discharge_ts="2026-11-02T09:40:00")
    order = [c["code"] for c in out["dx"]]
    assert {"I129", "E1122", "N1831", "Z7984"} <= set(order), order
    assert order.index("N1831") > order.index("I129") and order.index("N1831") > order.index("E1122")


def test_review_ib14_other_clinicians_add_detail_never_a_diagnosis(con):
    nurse = {"note_id": "T9-n2", "csn": "T9", "kind": "nursing", "author_role": "nurse", "provider_documentation": False,
             "status": "signed", "signed_ts": "2026-11-03T08:00:00", "service_from": "2026-11-03T07:00:00",
             "text": "ASSESSMENT\nSacral pressure injury, stage 3.\nAcute kidney injury.\n"}
    codes, out = _codes_from_note(con, "DISCHARGE DIAGNOSES\n1. Pressure injury of the sacrum.\n", extra_notes=[nurse])
    f = out["facts"]["pressure_injury"]
    assert f["stage"] == "3" and "stage_from_other_clinician" in f["qualifiers"]
    assert "N179" not in codes  # the nurse's words alone don't make a diagnosis


@pytest.mark.parametrize("text, code, poa", [
    # Development cases T05 and T01: a normal value at admission places the onset after it
    ("PROGRESS NOTE HD#2\nAKI, prerenal: Cr 2.1 from 1.0 on admission. Holding lisinopril.\n", "N179", "N"),
    ("PROGRESS NOTE\n1. RLL pneumonia - improving on ceftriaxone.\n2. AKI - Cr 1.3 (1.1 on admission).\n", "N179", "N"),
    ("DISCHARGE SUMMARY\nPrincipal: Severe sepsis due to E. coli bacteremia from acute pyelonephritis, present on "
     "admission.\n", "A4151", "Y"),
    # Diagnosed during the stay with nothing placing the onset later: Y (Appendix I)
    ("DISCHARGE SUMMARY\nPrincipal: Community-acquired pneumonia.\nSecondary: hyponatremia.\n", "E871", "Y"),
])
def test_review_poa_from_development_examples(con, text, code, poa):
    codes, _ = _codes_from_note(con, text, kind="progress" if text.startswith("PROGRESS") else "discharge")
    assert codes[code]["poa"] == poa, (code, codes[code]["poa"], codes[code].get("poa_basis"))


@pytest.mark.parametrize("csn", CSNS)
def test_every_cited_span_resolves(results, csn):
    """A code or finding that cites note or transcript words points at a span the view can highlight."""
    body = results[csn]["body"]
    lanes = body["lanes"]
    listed = {s["span_id"] for n in lanes["notes"] for s in n["spans"]} | \
        {s["span_id"] for t in lanes["transcripts"] for tu in t["turns"] for s in tu.get("spans") or []}
    cited = set()
    for v in body["codes"].values():
        if isinstance(v, list):
            cited |= {sid for c in v if isinstance(c, dict) for sid in c.get("span_ids") or []}
    for f in body["findings"]:
        for e in f.get("evidence") or []:
            if e.get("span_id"):
                cited.add(e["span_id"])
            elif e.get("note_id") and e.get("start") is not None and e.get("end") is not None:
                cited.add(f"{e['note_id']}:{e['start']}-{e['end']}")
    assert not cited - listed, f"{csn}: cited spans the lanes don't list: {sorted(cited - listed)}"


def test_visual_review_payload_items(results):
    """Headlines without colon reveals, the multiple-choice query label, excluded CC/MCC flags, qualified quotes with
    their indicators, dated lab receipts, one citation per rule version, PCS titles and signing lags."""
    bodies = {csn: results[csn]["body"] for csn in CSNS}
    for csn, b in bodies.items():
        assert b["headline"]["text"] and not re.search(r"[a-z0-9]: [a-z$]", b["headline"]["text"]), b["headline"]["text"]
        for f in b["findings"]:
            keys = [(r["rule_id"], r.get("version")) for r in f["rule_versions"]]
            assert len(keys) == len(set(keys)), f["finding_id"]
            for e in f["evidence"]:
                if str(e.get("ref", "")).startswith("lab:"):
                    assert e.get("date"), e
    removed = round(_find_key(EXPECTED["c3-surgery"], "allowed_before") - _find_key(EXPECTED["c3-surgery"], "allowed_after"), 2)
    assert bodies["9100000003"]["headline"]["text"] == ("Removing the bundled 29877 lowers the surgeon's allowed amount "
                                                         f"by ${removed:,.2f}.")
    r6520 = next(s for s in bodies["9100000001"]["codes"]["suggested"] if s["code"] == "R6520")
    assert r6520["cc_mcc"] == "MCC" and r6520["cc_mcc_excluded"] and "excluded with principal" in r6520["cc_mcc_note"]
    sc = next(s for s in bodies["9100000005"]["drg"]["scenarios"] if s["id"].startswith("if_answered"))
    assert sc["label"] == "If the physician's answer documents acute blood loss anemia"
    c2 = next(f for f in bodies["9100000002"]["findings"] if f["type"] == "invalid_for_setting")
    quotes = [e["quote"] for e in c2["evidence"] if e.get("quote") and "pneumonia" in e["quote"]]
    assert quotes and all("uspected" in q for q in quotes) and len(quotes) == len({q.lower() for q in quotes})
    assert any(str(e.get("ref", "")).startswith("flowsheet:spo2") for e in c2["evidence"])
    assert {p["code"]: p["title"] for p in bodies["9100000005"]["codes"]["recomputed_px"]}["0U7C7DJ"].startswith(
        "Cervical ripening balloon")
    op = next(n for n in bodies["9100000003"]["lanes"]["notes"] if n["kind"] == "op")
    assert op["signing"]["text"] == "signed 48 min after the procedure ended"


# Served sentences name no build agent, internal key, table or version id (chart text is the chart's own words).
AGENT_NAMES = re.compile(r"(?<!G\d )\b(?:P0|E[123]|F[123][a-c]?|U1[ab]?|CW|SPEC)\b")
INTERNAL = re.compile(r"(?<![\w./-])[a-z][a-z0-9]*_[a-z0-9_]+\b|\b(?:pfs|cpt|icd10cm|icd10pcs|ipps)-[a-z0-9]+|"
                      r"\bccc\.[a-z]+")
# Abbreviations keep their capitals wherever a title is lowered into a sentence ("ED provider note", not "ed ...").
LOWERED_ACRONYM = re.compile(r"(?<![\w&/.-])(?:ed|er|icu|nicu|pacu|ob|h&p|l&d|ckd|aki|hcc|drg|poa|mcc|copd|hiv|"
                             r"egfr|ecg|ekg|bmi|sirs|sofa|gcs|cam-icu|rbc|wbc|bnp)(?![\w&/-])")


def _served_text_problems(body: dict) -> list[tuple[str, str]]:
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            for v in x:
                walk(v, f"{path}[]")
        elif isinstance(x, str) and " " in x and not re.match(r"\.lanes\.(notes|transcripts)\[\]\.(text|turns)", path):
            s = re.sub(r"https?://\S+", "", x)
            if AGENT_NAMES.search(s) or INTERNAL.search(s) or LOWERED_ACRONYM.search(s):
                out.append((path, x[:160]))
    walk(body, "")
    return out


def test_served_text_names_no_agent_key_or_table(results):
    for csn in CSNS:
        assert not _served_text_problems(results[csn]["body"]), (csn, _served_text_problems(results[csn]["body"]))
    c1 = results["9100000001"]["body"]
    org = next(it for r in c1["records"] for it in r.get("items") or [] if it.get("field") == "organism")
    assert org["value_evidence"].startswith("Streptococcus pneumoniae on culture")
    sirs = next(s for s in c1["lanes"]["signals"] if s.get("rule_id") == "SIG-SIRS")
    assert sirs["detail"].startswith("temperature ") and "heart rate" in sirs["detail"]
    dnc = [f["summary"] for f in c1["findings"] if f["type"] == "documented_not_coded"]
    assert any("(ED provider note, " in x for x in dnc), dnc
    edit = next(f for f in results["9100000003"]["body"]["findings"] if f["type"] == "edit_failure")
    assert edit["edit_message"] == "Included in 29881; not separately payable", edit
    assert edit["recovery"]["amount"] == 140.09 and "recovers $140.09" in edit["recovery"]["text"]


# --- DEMO.md: critical, why, citations, how each finding was found, and the Patient 360 export ---------------------------
def test_findings_say_why_what_they_rest_on_and_how_they_were_found(results):
    from ccc.reconcile import explain

    seen = {}
    for csn in CSNS:
        res, body = results[csn]["res"], results[csn]["body"]
        notes = {n["note_id"]: n["text"] for n in res["ev"]["notes"] + (res["ev"].get("other_notes") or [])}
        for f in res["findings"]:
            seen[f["finding_id"]] = f
            assert isinstance(f["critical"], bool) and set(f["critical_reasons"]) <= set(explain.TOKENS)
            assert f["critical"] == bool(f["critical_reasons"]) and len(f["critical_reasons_text"]) == len(f["critical_reasons"])
            assert f["why"] and len(re.findall(r"[.!?](?:\s|$)", f["why"])) <= 4, f["why"]
            assert f["found_by"]["path"] in ("rules", "ai_reader+rules", "indicator", "transcript") and \
                f["found_by"]["text"]
            rules = [c for c in f["citations"] if c.get("rule_id")]
            assert rules and all(c["rule_version"] and c["href"].endswith(f"#/library?rule={c['rule_id']}") for c in rules)
            for c in f["citations"]:
                if c["kind"] == "note" and c.get("span_start") is not None and c["note_id"] in notes:
                    span = notes[c["note_id"]][c["span_start"]:c["span_end"]]
                    assert re.sub(r"\s+", " ", span).strip().lower() == re.sub(r"\s+", " ", c["quote"]).strip().lower() \
                        or re.sub(r"\s+", " ", c["quote"]).strip().lower() in re.sub(r"\s+", " ", notes[c["note_id"]]).lower()
        view = {f["finding_id"]: f for f in body["findings"]}
        assert all("why" in view[fid] and "found_by" in view[fid] for fid in view if fid in seen)
    by = {k.split("-", 2)[2] if k.count("-") >= 2 else k: v for k, v in seen.items()}
    assert set(seen["f-9100000003-edit-ncci-ch4-e6-c3-pc-02"]["critical_reasons"]) == {"payment"}
    assert set(seen["f-9100000005-ch15-o1413-o1414"]["critical_reasons"]) == {"payment", "unsupported"}
    assert set(seen["f-9100000006-bc-maternal-transfusion"]["critical_reasons"]) == {"quality", "deadline"}
    # Tonight's claim batch is an internal release target: urgency, never a critical deadline
    n179 = seen["f-9100000001-dnc-n179"]
    assert not n179["critical"] and n179["urgency"]["label"] == "Goes out tonight"
    # G93.41 adds an Elixhauser comorbidity (quality); its first citation is the signed statement of metabolic
    # encephalopathy, and the recording is only context
    g = seen["f-9100000001-dnc-g9341"]
    assert g["critical_reasons"] == ["quality"] and "metabolic encephalopathy" in g["citations"][0]["quote"].lower()
    assert all(c["detail"] == "Context only; codes never come from the recording." for c in g["citations"]
               if c["kind"] == "transcript")
    r65 = seen["f-9100000001-dnc-r6520"]["citations"][0]["quote"]
    assert r65.startswith("Sepsis due to") and "organ dysfunction" in r65
    # A statement cited once: no second citation inside the span of one already given
    spans = [(c["note_id"], c["span_start"], c["span_end"]) for c in g["citations"] if c["kind"] == "note"]
    assert not any(a != b and a[0] == b[0] and b[1] <= a[1] and a[2] <= b[2] for a in spans for b in spans)
    lv = seen["f-9100000002-level-c2-pc-01"]
    assert lv["type"] == "level_review" and lv["dollars_delta"] is None and not lv["critical"]
    assert seen["f-9100000005-query-anemia"]["found_by"]["path"] == "indicator" and by


def test_demo_findings_and_the_patient360_export(engines_db, tmp_path, monkeypatch):
    import shutil

    import duckdb

    from ccc.reconcile import demo

    path = tmp_path / "export.duckdb"
    shutil.copy(engines_db, path)
    monkeypatch.setenv("CCC_DB", str(path))
    sys_path = str(paths.ROOT / "build")
    import sys

    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    import build_findings
    import export_p360

    with db.connect(path=path) as c:
        build_findings.build(c, path_a="off", log=lambda *_: None)
    with db.connect(path=path) as c:
        rows = demo.findings(c)["findings"]
        assert rows and all(r["pat_id"].startswith("Z1") and r["episode_id"] for r in rows)
        assert {r["pat_id"] for r in rows} >= {"Z1001644", "Z1002941", "Z1003261", "Z1009001", "Z1009002"}
        assert all(r["p360_url"].endswith(f"/p/{r['pat_id']}?tab=coding&e={r['finding_id']}") for r in rows)
        baby = next(r for r in rows if r["pat_enc_csn_id"] == 9100000006)
        assert baby["episode_id"] == 91000005 and demo.BY_EPISODE[91000005]["parent_episode_id"] == 91000004
        export_p360._CON[0] = c
        tables = export_p360.build(c)
        out = tmp_path / "p360"
        m = export_p360.write(tables, out, c)
        # The command center's server reads the same code lines from the coding database
        assert export_p360.write_code_lines(c, tables["p360_coding_code"]) == len(tables["p360_coding_code"])
        assert c.execute("SELECT count(*), count(DISTINCT code_row_id) FROM code_line WHERE csn = '9100000001'"
                         ).fetchone()[0] > 0
    # The command center serves the same rows
    from starlette.testclient import TestClient

    import server

    with TestClient(server.app) as cl:
        j = cl.get("/api/findings", params={"scope": "demo"}).json()
    assert {f["finding_id"] for f in j["findings"]} == {r["finding_id"] for r in rows}
    assert j["counts"]["open"] == sum(r["is_open"] for r in rows) and isinstance(j["findings"][0]["citations"], list)

    q = duckdb.connect()
    assert m["tables"]["p360_coding_finding"]["rows"] == len(rows)
    # each row carries its episode's span as the export has it; the export names only a physician's claim, and
    # Patient 360 finds a hospital finding's facility claim from its account
    spans = {e: (a.isoformat(), b.isoformat() if b else None, nv) for e, a, b, nv in q.execute(
        f"SELECT episode_id, start_date, end_date, next_visit FROM '{out}/p360_coding_episode.parquet'").fetchall()}
    assert all((r["episode_start"], r["episode_end"], r["episode_next_visit"]) == spans[r["episode_id"]] for r in rows)
    # the pregnancy stays active through postpartum care (STATUS_C 1, no end date) and the episodes that have ended are
    # resolved (2), as Epic keeps them; the coding view's status is the coding review's, in the same words for all
    ep = {e: (st, end) for e, st, end in q.execute(
        f"SELECT EPISODE_ID, STATUS_C, END_DATE FROM '{out}/EPISODE.parquet'").fetchall()}
    assert ep[91000004] == (1, None) and all(ep[e][0] == 2 and ep[e][1] for e in demo.BY_EPISODE if e != 91000004)
    assert q.execute(f"SELECT status, end_date, next_visit, next_visit_date, next_visit_csn FROM "
                     f"'{out}/p360_coding_episode.parquet' WHERE episode_id = 91000004").fetchone() \
        == ("open", None, "Postpartum visit planned 20 Jan 2027", dt.date(2027, 1, 20), 9100000062)
    assert all(st == ("open" if n else "reviewed") for st, n in q.execute(
        f"SELECT status, open_findings FROM '{out}/p360_coding_episode.parquet'").fetchall())
    assert q.execute(f"SELECT CONTACT_DATE, APPT_STATUS_C FROM '{out}/PAT_ENC.parquet' "
                     f"WHERE PAT_ENC_CSN_ID = 9100000062").fetchone() == (dt.date(2027, 1, 20), 1)
    named = dict(q.execute(f"SELECT finding_id, claim_id FROM '{out}/p360_coding_finding.parquet'").fetchall())
    assert all(named[r["finding_id"]] == (r["claim_id"] if r["record"] == "pro_claim" else None) for r in rows)
    assert {"claim_id", "claim_link", "episode_start", "episode_end", "note_says", "notes_searched"} <= set(j["findings"][0])
    # Questions the recording raises (round 4): two more open queries, Karly's critical for the missed HCC
    assert (sum(r["is_open"] for r in rows), sum(r["is_open"] and r["critical"] for r in rows)) == (22, 10)
    # The code an answer would support waits on the query, beside the code it would replace
    cand = {c: rest for c, *rest in q.execute(
        f"SELECT code, assigned, supported, can_add, can_add_reason, line_note, hcc FROM '{out}/p360_coding_code.parquet' "
        f"WHERE blocked_by IN ('f-9100000031-query-tobacco-use', 'f-9100000002-query-dementia')").fetchall()}
    assert cand == {"F17.210": [False, False, False, "Waits for Dr. Lindqvist's answer to the query about his tobacco use",
                                "In place of Z87.891 if he still smokes", None],
                    "F01.50": [False, False, False, "Waits for Dr. Okoro's answer to the query about her cognitive status",
                               None, "HCC 127"]}
    z = q.execute(f"SELECT pat_enc_csn_id, record, finding_ids FROM '{out}/p360_coding_code.parquet' "
                  f"WHERE code = 'Z87.891' AND pat_id = 'Z1003261'").fetchall()
    assert {(c, r) for c, r, _ in z} == {(9100000031, "professional"), (9100000003, "hospital")}
    assert all("f-9100000031-query-tobacco-use" in (ids or "").split(",") for _, _, ids in z)
    # Karly's donepezil prescription is Patient 360's ORDER_MED on her outside visit, and the finding cites it by that id
    assert q.execute(f"SELECT PAT_ENC_CSN_ID, DESCRIPTION, REFILLS FROM '{out}/ORDER_MED.parquet' WHERE ORDER_MED_ID = "
                     f"910013001").fetchall() == [(200284201, "DONEPEZIL HYDROCHLORIDE 10 MG ORAL TABLET", 3)]
    assert q.execute(f"SELECT result_id FROM '{out}/p360_coding_citation.parquet' WHERE finding_id = "
                     f"'f-9100000002-query-dementia' AND kind = 'med'").fetchall() == [("910013001",)]
    said = {f: (n, json.loads(s_) if s_ else None) for f, n, s_ in q.execute(
        f"SELECT finding_id, note_says, notes_searched FROM '{out}/p360_coding_finding.parquet' WHERE finding_id IN "
        f"('f-9100000031-query-tobacco-use', 'f-9100000002-query-dementia')").fetchall()}
    assert said == {"f-9100000031-query-tobacco-use": ("Former smoker, quit in 2005", None),
                    "f-9100000002-query-dementia": ("A memory deficit only; no dementia diagnosis",
                                                    ["c2-n01", "c2-n02", "c2-n04"])}
    # Every finding's encounter is in PAT_ENC; every cited lab, vital and note resolves to its Clarity row
    assert q.execute(f"SELECT count(*) FROM '{out}/p360_coding_finding.parquet' f ANTI JOIN '{out}/PAT_ENC.parquet' e "
                     f"ON e.PAT_ENC_CSN_ID = f.pat_enc_csn_id").fetchone()[0] == 0
    labs = [r[0] for r in q.execute(f"SELECT result_id FROM '{out}/p360_coding_citation.parquet' WHERE kind = 'lab'")
            .fetchall()]
    have = {f"{o}-{n}" for o, n in q.execute(f"SELECT ORDER_PROC_ID, LINE FROM '{out}/ORDER_RESULTS.parquet'").fetchall()}
    # A lab on an encounter Patient 360 already holds (the outside-lab mirrors) is cited by Patient 360's own id
    assert labs and all(r in have or int(r.split("-")[0]) < export_p360.BASE for r in labs if r)
    assert sum(1 for r in labs if r) >= 0.8 * len(labs)
    vit = q.execute(f"SELECT result_id FROM '{out}/p360_coding_citation.parquet' WHERE kind = 'vital'").fetchall()
    fs = {f"{a}-{b}" for a, b in q.execute(f"SELECT FSD_ID, LINE FROM '{out}/IP_FLWSHT_MEAS.parquet'").fetchall()}
    assert all(r[0] in fs for r in vit)
    spans = q.execute(f"SELECT c.quote, substr(t.NOTE_TEXT, c.span_start + 1, c.span_end - c.span_start) FROM "
                      f"'{out}/p360_coding_citation.parquet' c JOIN '{out}/HNO_NOTE_TEXT.parquet' t ON t.NOTE_ID = c.note_id "
                      f"WHERE c.kind = 'note' AND c.span_start IS NOT NULL").fetchall()
    assert spans and sum(1 for qt, sp in spans if re.sub(r"\s+", " ", qt or "").strip().lower() ==
                         re.sub(r"\s+", " ", sp or "").strip().lower()) >= 0.8 * len(spans)
    eps = q.execute(f"SELECT EPISODE_ID, PAT_LINK_ID FROM '{out}/EPISODE.parquet'").fetchall()
    assert (91000005, "Z1009002") in eps
    # The two new patients, and the three who moved to North Carolina in 2026 with their new address
    pats = dict(q.execute(f"SELECT PAT_ID, STATE FROM '{out}/PATIENT.parquet'").fetchall())
    assert set(pats) == {"Z1001644", "Z1002941", "Z1003261", "Z1009001", "Z1009002"} and set(pats.values()) == {"NC"}
    assert {r[0] for r in q.execute(f"SELECT PAT_ID FROM '{out}/PATIENT_RACE.parquet'").fetchall()} == {"Z1009001", "Z1009002"}
    # One claim row per claim, and the masters every exported row points at
    assert q.execute(f"SELECT count(*) - count(DISTINCT CLAIM_PRINT_ID) FROM '{out}/HSP_CLAIM_PRINT.parquet'").fetchone()[0] == 0
    assert q.execute(f"SELECT count(*) FROM '{out}/IP_FLWSHT_MEAS.parquet' m WHERE TRY_CAST(FLO_MEAS_ID AS BIGINT) >= 9100001 "
                     f"AND FLO_MEAS_ID NOT IN (SELECT FLO_MEAS_ID FROM '{out}/IP_FLO_GP_DATA.parquet')").fetchone()[0] == 0

    # The coding director's review: each code's part in the DRG, as the record supports it
    def roles(csn):
        return {c: (r, n) for c, r, n in q.execute(
            f"SELECT code, drg_role, drg_role_note FROM '{out}/p360_coding_code.parquet' WHERE pat_enc_csn_id = {csn} "
            f"AND family = 'icd10cm' AND supported AND record = 'hospital'").fetchall()}
    st = roles(9100000001)
    assert {c: st[c][0] for c in ("A41.9", "J18.9", "G93.41", "N17.9", "R65.20")} == {
        "A41.9": "principal", "J18.9": "mcc", "G93.41": "mcc", "N17.9": "cc", "R65.20": "excluded"}
    assert "principal A41.9" in st["R65.20"][1]
    mom = roles(9100000005)
    assert mom["O14.14"][0] == "principal" and mom["O62.1"][0] == "secondary" and mom["O72.1"][0] == "excluded"
    # Outpatient claims list a first diagnosis, with no POA and no CC/MCC
    assert q.execute(f"SELECT count(*) FROM '{out}/p360_coding_code.parquet' c JOIN '{out}/p360_coding_encounter.parquet' e "
                     f"USING (pat_enc_csn_id) WHERE e.setting = 'outpatient' AND c.family = 'icd10cm' AND (c.poa IS NOT NULL "
                     f"OR c.cc_mcc IS NOT NULL OR c.drg_role NOT IN ('first_listed', 'secondary'))").fetchone()[0] == 0
    # Service lines stay one row per charge, each with its own date, modifiers, diagnoses and Epic transaction
    lines = q.execute(f"SELECT pat_enc_csn_id, code, service_date, modifiers, dx_pointers, tx_id, line_status, line_note, "
                      f"supported FROM '{out}/p360_coding_code.parquet' WHERE record = 'professional' AND family = 'cpt'"
                      ).fetchall()
    assert sum(1 for r in lines if r[0] == 9100000001 and r[1] == "99232") == 2
    assert sum(1 for r in lines if r[0] == 9100000006 and r[1] == "99462") == 2
    assert all(r[5] for r in lines)
    by = {(r[0], r[1]): r for r in lines}
    assert by[(9100000003, "29881")][3] == "RT" and by[(9100000003, "29877")][6:8] == (
        "flagged", "Included in 29881; not separately payable")
    assert by[(9100000031, "99214")][4].startswith("S83.231A")
    assert by[(9100000001, "99233")][6] == "flagged" and by[(9100000001, "99233")][8] is False
    assert by[(9100000002, "99285")][6] == "review" and by[(9100000002, "99285")][8] is True
    assert by[(9100000005, "59510")][6:8] == ("pending", "Pending until the postpartum visit")
    # Tonight's batch is urgency, never a deadline; the review asserts no money; the parity reads G1P1 -> G1P0
    fnd = {r[0]: r[1:] for r in q.execute(
        f"SELECT finding_id, critical, deadline, urgency_label, review_json, payment_effect, value_coded, value_supported "
        f"FROM '{out}/p360_coding_finding.parquet'").fetchall()}
    assert fnd["f-9100000001-dnc-n179"][:3] == (False, None, "Goes out tonight")
    assert json.loads(fnd["f-9100000002-level-c2-pc-01"][3]) == {"if_high": "99285", "if_moderate": "99284"}
    assert fnd["f-9100000002-level-c2-pc-01"][0] is False and fnd["f-9100000002-level-c2-pc-01"][4] is None
    assert fnd["f-9100000005-pc02-parity"][5].startswith("G1P1") and fnd["f-9100000005-pc02-parity"][6].startswith("G1P0")
    # One provisional DRG per hospital account, with what the open question could change
    acct = q.execute(f"SELECT drg_billed, drg_supported, price_billed, price_supported, drg_provisional, what_if FROM "
                     f"'{out}/p360_coding_account.parquet' WHERE hsp_account_id = 7300000005").fetchall()
    assert len(acct) == 1 and acct[0][:5] == ("786", "788", 15808.58, 11265.11, True)
    assert [(w["drg"], w["price"]) for w in json.loads(acct[0][5])] == [("787", 12397.2)]
    rec = q.execute(f"SELECT recovery, recovery_note FROM '{out}/p360_coding_account.parquet' WHERE claim_id = 'C3-837P-01'"
                    ).fetchone()
    assert rec[0] == -140.09 and "recovers $140.09" in rec[1]
    # Alyssa's postpartum visit is scheduled: a planned encounter in her pregnancy episode
    assert q.execute(f"SELECT APPT_STATUS_C FROM '{out}/PAT_ENC.parquet' WHERE PAT_ENC_CSN_ID = 9100000062").fetchone() == (1,)
    assert q.execute(f"SELECT status, episode_id FROM '{out}/p360_coding_encounter.parquet' WHERE pat_enc_csn_id = 9100000062"
                     ).fetchone() == ("planned", 91000004)
    # Claims: what has happened so far, one remittance per 835 payment, and what the record supports
    cp = {r[0]: r[1:] for r in q.execute(f"SELECT CLAIM_PRINT_ID, CLAIM_STATUS, PAYER_CLAIM_NUMBER, PAID_AMT, "
                                         f"EXPECTED_PAYMENT FROM '{out}/HSP_CLAIM_PRINT.parquet'").fetchall()}
    assert cp["C3-837P-01"] == ("paid", "AET26320144778", 526.28, 482.74)
    assert (cp["C1-837I-01"][0], cp["C5-837P-01"][0]) == ("drafted", "pending")
    rm = {r[0]: r[1:] for r in q.execute(f"SELECT CLAIM_PRINT_ID, ALLOWED_AMT, CLAIM_PAID_AMT, PAT_RESP_AMT, CARC_TEXT "
                                         f"FROM '{out}/CL_RMT_CLM_INFO.parquet'").fetchall()}
    assert set(rm) == {c for c, v in cp.items() if v[0] == "paid"}
    assert rm["C3-837P-01"] == (657.85, 526.28, 131.57, "CO-45 contractual adjustment $8,112.15; PR-2 coinsurance $131.57")
    assert all(round(paid + pr, 2) == allowed for allowed, paid, pr, _ in rm.values())
    assert rm["C3-837P-02"][0] > 0  # anesthesia, priced by its base and time units
    evs = q.execute(f"SELECT claim_id, source, status FROM '{out}/p360_coding_claim_event.parquet' ORDER BY claim_id, seq"
                    ).fetchall()
    assert [(s_, st) for c, s_, st in evs if c == "C3-837P-01"] == [
        ("Epic", "submitted"), ("Clearinghouse 999", "accepted"), ("Payer 277CA", "accepted"), ("Payer 835", "paid")]
    # the replacement claims' responses come only when the demo runs its actions
    assert {c for c, _, _ in evs} <= set(cp) and not any(st in ("rejected", "denied") for _, _, st in evs)
    sc = q.execute(f"SELECT scope, scope_note FROM '{out}/p360_coding_account.parquet' WHERE claim_id = 'C5-837P-01'"
                   ).fetchone()
    assert sc[0] == "episode" and "CPT2027-LABOR" in sc[1] and "postpartum" in sc[1]
    # Findings no code line carries name their topic and the record's value against the evidence
    tp = {r[0]: r[1:] for r in q.execute(f"SELECT finding_id, topic, value_coded, value_supported FROM "
                                         f"'{out}/p360_coding_finding.parquet'").fetchall()}
    assert tp["f-9100000004-query-ckd"] == ("Query: kidney function", "Not documented", "Answer pending")
    assert tp["f-9100000004-problems-n184"] == ("Problem list: chronic kidney disease", "N18.1 on the problem list",
                                                "Stage 4 (N18.4) documented")
    assert tp["f-9100000006-bc-maternal-transfusion"][:2] == ("Birth certificate: maternal transfusion",
                                                              "Maternal transfusion: unchecked")
    assert tp["f-9100000001-dnc-g9341"] == (None, None, None)
    # A setting correction owns every code it puts on the claim, not only the first-listed one
    linked = dict(q.execute(f"SELECT code, finding_id FROM '{out}/p360_coding_code.parquet' WHERE pat_enc_csn_id = "
                            f"9100000002 AND family = 'icd10cm' AND NOT assigned").fetchall())
    assert {k: v for k, v in linked.items() if k in ("R50.9", "R05.1", "R91.8")} == {
        c: "f-9100000002-setting-j189" for c in ("R50.9", "R05.1", "R91.8")}
    assert q.execute(f"SELECT code_supported FROM '{out}/p360_coding_finding.parquet' WHERE finding_id = "
                     f"'f-9100000002-setting-j189'").fetchone() == ("R09.02,R50.9,R05.1,R91.8",)


# --- round 3: every code line, its evidence and its claim -------------------------------------------------------------
@pytest.fixture(scope="module")
def code_lines(engines_db, tmp_path_factory):
    import shutil
    import sys

    path = tmp_path_factory.mktemp("lines") / "lines.duckdb"
    shutil.copy(engines_db, path)
    sys_path = str(paths.ROOT / "build")
    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    import build_findings
    import export_p360

    mp = pytest.MonkeyPatch()
    mp.setenv("CCC_DB", str(path))
    try:
        with db.connect(path=path) as c:
            build_findings.build(c, path_a="off", log=lambda *_: None)
        with db.connect(path=path) as c:
            export_p360._CON[0] = c
            tables = export_p360.build(c)
    finally:
        mp.undo()
    return tables


def test_every_supported_line_rests_on_the_signed_record_and_a_rule(code_lines):
    lines, cites = code_lines["p360_coding_code"], code_lines["p360_coding_code_citation"]
    by: dict[str, list] = {}
    for c in cites:
        by.setdefault(c["code_row_id"], []).append(c)
    notes = {r["NOTE_ID"]: r for r in code_lines["HNO_INFO"]}
    supported = [r for r in lines if r["supported"]]
    assert supported and all(r["support_summary"] and r["support_found_by"] for r in supported)
    for r in supported:
        cs = by.get(r["code_row_id"]) or []
        record = [c for c in cs if (c["kind"] == "note" and notes[c["note_id"]]["NOTE_STATUS"] == "Signed")
                  or (c["kind"] in ("lab", "vital", "med", "order") and c["result_id"])]
        assert record, (r["code_row_id"], [c["kind"] for c in cs])
        assert any(c["rule_id"] and c["rule_version"] for c in cs), r["code_row_id"]
        # a recording corroborates; it is never the only support and is labelled a clinical indicator
        assert all(c["label"].startswith("Clinical indicator") for c in cs if c["kind"] == "transcript")
    assert not any(r["support_summary"] for r in lines if not r["supported"])
    fb = json.loads(next(r for r in lines if r["code_row_id"] == "k-9100000005-professional-0500F-910000001"
                         or (r["code"] == "0500F")).get("support_found_by"))
    assert fb["path"] == "curated" and "first prenatal visit" in fb["text"]


def test_code_line_quotes_match_the_note_word_for_word(code_lines):
    texts = {r["NOTE_ID"]: r["NOTE_TEXT"] for r in code_lines["HNO_NOTE_TEXT"]}
    quotes = [c for c in code_lines["p360_coding_code_citation"] + code_lines["p360_coding_citation"]
              if c["kind"] == "note"]
    assert quotes and all(texts[c["note_id"]][c["span_start"]:c["span_end"]] == c["quote"] for c in quotes)
    # G93.41 rests on the signed 11/24 statement, the same words the finding cites
    g = [c for c in code_lines["p360_coding_code_citation"] if c["code_row_id"] == "k-9100000001-hospital-G9341"]
    assert g, sorted(r["code_row_id"] for r in code_lines["p360_coding_code"] if r["pat_enc_csn_id"] == 9100000001)
    assert g[0]["quote"].startswith("Acute metabolic encephalopathy due to sepsis") and g[0]["note_id"] == "c1-n05"


def test_the_build_fails_on_a_quote_that_isnt_the_notes_own_text(code_lines):
    import export_p360

    bad = {k: [dict(r) for r in v] for k, v in code_lines.items() if k in ("HNO_NOTE_TEXT", "p360_coding_citation",
                                                                              "p360_coding_code_citation")}
    c = next(c for c in bad["p360_coding_code_citation"] if c["kind"] == "note")
    c["quote"] = c["quote"] + " and more"
    with pytest.raises(ValueError, match="word for word"):
        export_p360._verify_quotes(bad)


def test_code_row_ids_are_unique_and_claim_places_match_the_claims(code_lines):
    lines = code_lines["p360_coding_code"]
    ids = [r["code_row_id"] for r in lines]
    assert len(ids) == len(set(ids)) and all(i.startswith(f"k-{r['pat_enc_csn_id']}-{r['record']}-")
                                             for i, r in zip(ids, lines))
    by = {r["code_row_id"]: r for r in lines}
    # R65.20 and E11.22 shared line 3 before; the claim places come from the account's own lists now
    e1122, r6520 = by["k-9100000001-hospital-E1122"], by["k-9100000001-hospital-R6520"]
    assert (e1122["on_claim"], e1122["claim_id"], e1122["claim_ref"]) == (True, "C1-837I-01", "Diagnosis 3")
    assert (r6520["on_claim"], r6520["claim_ref"], r6520["change_kind"], r6520["can_add"]) == (False, None, "add", True)
    dx_line = {(r["HSP_ACCOUNT_ID"], r["DX_ID"]): r["LINE"] for r in code_lines["HSP_ACCT_DX_LIST"]}
    import export_p360

    # Diagnosis masters Patient 360 already holds aren't exported again: read them with the export's own
    edg = {code: dx for dx, code in export_p360._bronze("SELECT DX_ID, CURRENT_ICD10_LIST FROM '{B}/CLARITY_EDG.parquet'")}
    edg.update({r["CURRENT_ICD10_LIST"]: r["DX_ID"] for r in code_lines["CLARITY_EDG"]})
    px_line = {(r["HSP_ACCOUNT_ID"], r["FINAL_ICD_PX_ID"]): r["LINE"] for r in code_lines["HSP_ACCT_PX_LIST"]}
    pxid = {r["REF_BILL_CODE"]: r["ICD_PX_ID"] for r in code_lines["CL_ICD_PX"]}
    tx_claim = {r["TX_ID"]: r["CLAIM_PRINT_ID"] for r in code_lines["ARPB_TRANSACTIONS"] + code_lines["HSP_TRANSACTIONS"]}
    for r in lines:
        if not r["on_claim"]:
            assert r["claim_ref"] is None and r["can_add"] is not None
            continue
        if r["kind"] == "dx" and r["record"] == "hospital":
            n = dx_line.get((r["hsp_account_id"], edg.get(r["code"])))
            assert r["claim_ref"].startswith(f"Diagnosis {n}") and r["line"] == n, r["code_row_id"]
        elif r["kind"] == "px":
            n = px_line[(r["hsp_account_id"], pxid[r["code"]])]
            assert r["claim_ref"] == f"Procedure {n}", r["code_row_id"]
        elif r["kind"] in ("service", "revenue"):
            assert tx_claim[int(r["tx_id"])] == r["claim_id"] and r["claim_ref"] == f"Line {r['line']}", r["code_row_id"]
    # each claim's service lines are numbered once, 1..n
    for cid in {r["claim_id"] for r in lines if r["kind"] == "service" and r["on_claim"]}:
        nums = sorted(r["line"] for r in lines if r["kind"] == "service" and r["on_claim"] and r["claim_id"] == cid
                      and r["record"] == "professional")
        assert nums == list(range(1, len(nums) + 1)) or not nums, cid
    # a line that can't go on a claim says why; a query names its physician and the line it waits for
    org = by["k-9100000001-hospital-A403"]
    assert (org["supported"], org["can_add"], org["blocked_by"]) == (False, False, "f-9100000001-query-organism")
    assert org["can_add_reason"].startswith("Waits for Dr. Raghavan's answer to the query")
    clinic = [r for r in lines if r["pat_enc_csn_id"] == 9100000004 and r["code"] in ("99214", "E11.9")]
    assert clinic and all(r["can_add"] is False and "isn't signed yet" in r["can_add_reason"] for r in clinic)
    assert by["k-9100000005-hospital-O621"]["change_kind"] == "resequence,poa"
    # A41.9 never reuses a Patient 360 record named for a death: it gets its own, under its title
    a419 = [r for r in code_lines["CLARITY_EDG"] if r["CURRENT_ICD10_LIST"] == "A41.9"]
    assert a419 and a419[0]["DX_NAME"] == "Sepsis, unspecified organism"
    assert dx_line[(7300000001, a419[0]["DX_ID"])] == 1


def test_itemized_lines_are_dated_and_every_claim_diagnosis_links_to_its_lines(code_lines):
    lines = code_lines["p360_coding_code"]
    by = {r["code_row_id"]: r for r in lines}
    tx = {r["TX_ID"]: r for r in code_lines["HSP_TRANSACTIONS"]}
    # each facility line on its own service date, the transaction too: J0696 split by dose, observation on its start
    c2 = {(r["code"], str(r["service_date"])) for r in lines if r["pat_enc_csn_id"] == 9100000002 and r["kind"] == "service"
          and r["record"] == "hospital"}
    assert {("J0696", "2026-12-02"), ("J0696", "2026-12-03"), ("G0378", "2026-12-02")} <= c2
    assert all(tx[int(r["tx_id"])]["SERVICE_DATE"] == r["service_date"] for r in lines
               if r["record"] == "hospital" and r["kind"] in ("service", "revenue"))
    # the itemized stays add up to their accounts, and every revenue-only line has its own id on the claim
    totals = {r["HSP_ACCOUNT_ID"]: r["TOT_CHGS"] for r in code_lines["HSP_ACCOUNT"]}
    for har in (7300000001, 7300000005, 7300000006):
        assert round(sum(t["TX_AMOUNT"] for t in tx.values() if t["HSP_ACCOUNT_ID"] == har), 2) == totals[har]
    rev = [r for r in lines if r["kind"] == "revenue"]
    assert rev and all(r["on_claim"] and r["revenue_code"] == r["code"] and r["supported"] is None for r in rev)
    # every diagnosis a physician's claim carries is a line, and the service lines and diagnoses point at each other
    pro_dx = {(r["pat_enc_csn_id"], r["code"]): r for r in lines if r["kind"] == "dx" and r["record"] == "professional"}
    for r in lines:
        if r["kind"] == "service" and r["record"] == "professional" and r["dx_pointers"]:
            ids = r["dx_row_ids"].split(",")
            assert [by[i]["code"] for i in ids] == r["dx_pointers"].split(","), r["code_row_id"]
            assert all(r["code_row_id"] in by[i]["service_row_ids"].split(",") for i in ids)
    g = pro_dx[(9100000001, "G93.40")]
    assert g["claim_ids"] == "C1-837P-01,C1-837P-02" and g["claim_ref"].startswith("C1-837P-01: Diagnosis 5")
    # the ED physicians bill the emergency room as their place of service; the hospitalists the stay's
    pos = {(r["pat_enc_csn_id"], r["code"]): r["place_of_service"] for r in lines
           if r["kind"] == "service" and r["record"] == "professional"}
    assert pos[(9100000001, "99285")] == pos[(9100000002, "99285")] == "23"
    assert (pos[(9100000001, "99223")], pos[(9100000002, "99222")], pos[(9100000003, "29881")]) == ("21", "22", "22")
    arpb = {r["CPT_CODE"]: r["POS_TYPE_C"] for r in code_lines["ARPB_TRANSACTIONS"] if r["PAT_ENC_CSN_ID"] == 9100000002}
    assert arpb["99285"] == "23" and arpb["99222"] == "22"


def test_review_fixes_say_only_what_the_record_says(code_lines):
    lines, cites = code_lines["p360_coding_code"], code_lines["p360_coding_code_citation"]
    by = {r["code_row_id"]: r for r in lines}
    cs = lambda rid: [c for c in cites if c["code_row_id"] == rid]  # noqa: E731
    # what the note documents, in its words, then what that means for the code
    a419 = by["k-9100000001-hospital-A419"]["support_summary"]
    assert "documents sepsis secondary to right lower lobe community-acquired pneumonia and names no organism, so " \
           "A41.9 (sepsis, unspecified organism) applies" in a419
    norm = lambda t: re.sub(r"\s+", " ", t or "").strip().lower()  # noqa: E731
    for r in lines:
        if r["kind"] == "dx" and r["support_summary"]:
            # the code's title is never put in the note's mouth: only words the quoted note says stand after "documents"
            m = re.search(r"documents (.+?)(?:,? and names no |, and |, so )", r["support_summary"])
            said = " ".join(norm(c["quote"]) for c in cs(r["code_row_id"]) if c["kind"] == "note")
            assert "applies" in r["support_summary"], r["code_row_id"]
            assert not m or norm(m.group(1)) != norm(r["label"]) or norm(r["label"]) in said, r["code_row_id"]
    # observation hours from the documented start to the end of care, rounded, dated the day it began
    obs = next(r for r in lines if r["code"] == "G0378")
    fb = json.loads(obs["support_found_by"])
    assert "30 hours 15 minutes rounds to 30, the 30 hours billed" in obs["support_summary"]
    assert any("after the 15:30 discharge order" in c for c in fb["checks"])
    assert [c["rule_version"] for c in cs(obs["code_row_id"]) if c["rule_id"] == "OPPS-OBSERVATION-HOURS"]
    # the anesthesia record's own times, the POA the record supports, a draft note called a draft, no invented time
    for code, total in (("01967", "Total labor analgesia time: 565 minutes"),
                        ("01968", "Total anesthesia time for the cesarean: 82 minutes")):
        row = next(r for r in lines if r["code"] == code)
        assert any(c["quote"] == total and c["note_id"] == "c5-n17" for c in cs(row["code_row_id"]))
    o621 = json.loads(by["k-9100000005-hospital-O621"]["support_found_by"])
    assert "Present on admission as the record supports it: N (the claim says Y)" in o621["checks"]
    for code in ("99214", "G2211"):
        row = next(r for r in lines if r["pat_enc_csn_id"] == 9100000004 and r["code"] == code)
        checks = json.loads(row["support_found_by"])["checks"]
        assert not any("signed note" in c for c in checks) and any("pending signature" in c for c in checks)
    for r in lines:
        if r["code"] == "99238" and r["supported"]:
            assert "states no time" in r["support_summary"] and "30 minutes or less" in r["support_summary"]
    # the operative note's complex tear, and a panel's order with its results
    tear = cs("k-9100000003-hospital-S83231A")
    assert tear[0]["note_id"] == "c3-n03" and "complex tear" in tear[0]["quote"]
    bmp = cs(next(r["code_row_id"] for r in lines if r["code"] == "80048" and r["pat_enc_csn_id"] == 9100000002))
    assert [c["kind"] for c in bmp][:6] == ["order", "lab", "lab", "lab", "lab", "lab"]


def test_every_demo_encounter_answers_once_its_queries_are_drafted(engines_db, tmp_path, monkeypatch):
    """GET /api/encounter/<csn> answers for the demo encounters after the actions draft their queries: an answer's
    add and remove lists hold strings or {code} rows (c1's organism query swaps A41.9 and J18.9 for the named organism)."""
    import importlib.util
    import shutil
    import sys

    from starlette.testclient import TestClient

    path = tmp_path / "encounters.duckdb"
    shutil.copy(engines_db, path)
    monkeypatch.setenv("CCC_DB", str(path))
    sys_path = str(paths.ROOT / "build")
    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    import build_findings

    spec = importlib.util.spec_from_file_location("ccc_build_actions_e1", paths.BUILD / "build_actions.py")
    ba = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ba)
    with db.connect(path=path) as c:
        build_findings.build(c, path_a="off", log=lambda *_: None)
        c.begin()
        ba.build(c, dt.datetime(2026, 12, 16, 1, 0), cases_only=True)
        c.commit()
    import server

    with TestClient(server.app) as cl:
        for csn in ("9100000001", "9100000002", "9100000003", "9100000004", "9100000005", "9100000006", "9100000031"):
            r = cl.get(f"/api/encounter/{csn}")
            assert r.status_code == 200, (csn, r.text[:300])
        qs = cl.get("/api/encounter/9100000001").json()["queries"]
    q = next(x for x in qs if x.get("finding_id") == "f-9100000001-query-organism")
    shown = q["if_answered"][q["options"][0]]
    assert q["action_id"] and {k: v for k, v in shown.items() if k != "drg"} and \
        all(isinstance(k, str) and isinstance(v, str) for k, v in shown.items() if k != "drg")


def test_a_finding_accepted_onto_a_draft_claim_leaves_the_open_count(engines_db, tmp_path, monkeypatch):
    import shutil
    import sys

    from ccc.reconcile import demo

    path = tmp_path / "links.duckdb"
    shutil.copy(engines_db, path)
    monkeypatch.setenv("CCC_DB", str(path))
    sys_path = str(paths.ROOT / "build")
    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    import build_findings

    with db.connect(path=path) as c:
        build_findings.build(c, path_a="off", log=lambda *_: None)
        c.execute("CREATE TABLE IF NOT EXISTS claim_link (finding_id VARCHAR, claim_id VARCHAR, version INTEGER, "
                  "mode VARCHAR, claim_status VARCHAR, action_id VARCHAR, ts TIMESTAMP)")
        c.execute("DELETE FROM claim_link")
        c.execute("INSERT INTO claim_link (finding_id, claim_id, version, mode, claim_status, action_id, ts) VALUES ('f-9100000001-dnc-g9341', 'C1-837I-01', 2, 'update', 'draft', NULL, "
                  "'2026-12-15 17:00'), ('f-9100000001-dnc-n179', 'C1-837I-01', 2, 'update', 'discarded', NULL, "
                  "'2026-12-15 17:00')")
        rows = {r["finding_id"]: r for r in demo.findings(c)["findings"]}
    g, n = rows["f-9100000001-dnc-g9341"], rows["f-9100000001-dnc-n179"]
    assert (g["status"], g["is_open"], g["status_label"]) == ("accepted", False, "Accepted, on draft claim C1-837I-01 v2")
    assert n["is_open"] and n["status"] != "accepted"
    # the draft it went onto, structured as well as in words; a discarded draft leaves no link
    assert g["claim_link"] == {"claim_id": "C1-837I-01", "version": 2, "mode": "update", "status": "draft"}
    assert n["claim_link"] is None and g["claim_id"] == n["claim_id"] == "C1-837I-01"
    # the claim each finding's line is on: the account's facility claim, or the physician's
    assert rows["f-9100000001-dnc-r6520"]["claim_id"] == "C1-837I-01"
    assert (rows["f-9100000002-setting-j189"]["claim_id"], rows["f-9100000005-seq-o621-o1414"]["claim_id"],
            rows["f-9100000006-z38-z3800-z3801"]["claim_id"]) == ("C2-837I-01", "C5-837I-01", "C5-837I-02")
    assert (rows["f-9100000001-level-c1-pc-01"]["claim_id"], rows["f-9100000003-edit-ncci-ch4-e6-c3-pc-02"]["claim_id"]) \
        == ("C1-837P-01", "C3-837P-01")
    # a question for the physician, or a fix to another record, touches no claim
    quiet = [r for r in rows.values() if r["kind"] == "missing_documentation"
             or r["record"] in ("birth_certificate", "problem_list", "ecqm")]
    assert quiet and all(r["claim_id"] is None and r["claim_link"] is None for r in quiet)
    # an episode's own span: the pregnancy from its first prenatal visit, still active until the planned postpartum
    # visit; the newborn's stay has ended
    preg, baby = rows["f-9100000005-seq-o621-o1414"], rows["f-9100000006-z38-z3800-z3801"]
    assert (preg["episode_start"], preg["episode_end"], preg["episode_next_visit"]) \
        == ("2026-05-14", None, "Postpartum visit planned 20 Jan 2027")
    assert len({(r["episode_start"], r["episode_end"]) for r in rows.values() if r["episode_id"] == 91000004}) == 1
    assert (baby["episode_start"], baby["episode_end"], baby["episode_next_visit"]) == ("2026-12-09", "2026-12-12", None)
