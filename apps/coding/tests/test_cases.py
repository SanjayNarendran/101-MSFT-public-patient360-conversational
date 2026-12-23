"""The five reference encounters (owner F3): schemas, codes valid on their dates, internal consistency, compliant
queries, grouper-confirmed DRGs and prices, and the loader.

Codes are checked against data/cases/code_index.json, and the index against the official CMS/CDC files whenever
data/reference holds them (build/all.py downloads them)."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import jsonschema
import pytest

from ccc import paths

CASES = paths.CASES
SCHEMA = CASES / "schema"
AUTHORING = paths.ROOT / "scenarios"
CASE_DIRS = sorted(p for p in CASES.glob("c[0-9]-*") if (p / "case.json").exists())
CASE_IDS = [p.name for p in CASE_DIRS]
INDEX = json.loads((CASES / "code_index.json").read_text(encoding="utf-8"))
INPATIENT = {"inpatient", "obstetric_inpatient", "newborn"}


# --- helpers shared with test_cases_challenge.py ----------------------------------------------------------------------
def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def validator(name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(load(SCHEMA / name))


def schema_errors(name: str, doc: dict) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message[:160]}" for e in validator(name).iter_errors(doc)]


def fy(day: str) -> str:
    d = dt.date.fromisoformat(day[:10])
    return f"FY{d.year + 1}" if d.month >= 10 else f"FY{d.year}"


def cy(day: str) -> str:
    return f"CY{day[:4]}"


def cm_valid(code: str, fiscal_year: str) -> bool:
    return bool(INDEX["icd10cm"].get(code, {}).get(fiscal_year))


def pcs_valid(code: str, fiscal_year: str) -> bool:
    return bool(INDEX["icd10pcs"].get(code, {}).get(fiscal_year))


def cpt_listed(code: str, year: str) -> bool:
    """Listed in that year's physician fee schedule file; years before CY2026 (no file loaded) use CY2026."""
    entry = INDEX["cpt_hcpcs"].get(code, {})
    return bool(entry.get(year if year in entry else "CY2026"))


def poa_exempt(code: str, fiscal_year: str) -> bool:
    return bool(INDEX["icd10cm"].get(code, {}).get("poa_exempt", {}).get(fiscal_year))


def money(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def query_violations(q: dict) -> list[dict]:
    from ccc.rules import query as qmod
    provider_view = {k: v for k, v in q.items()
                     if k not in ("if_answered", "finding_id", "expected_answer_truth", "awaiting_answer")}
    # the template in force when the query was drafted (2026.1 brings the post-bill exception on 15 December)
    return qmod.validate_query(provider_view, template_body=qmod.builtin(q.get("drafted_ts"))[0])


# --- reference encounter fixtures -------------------------------------------------------------------------------------
@pytest.fixture(scope="module", params=CASE_IDS)
def case(request) -> dict:
    d = CASES / request.param
    return {"id": request.param, "dir": d, "case": load(d / "case.json"), "truth": load(d / "truth.json"),
            "expected": load(d / "expected.json"), "simulation": load(d / "simulation.json")}


def test_five_reference_encounters_exist():
    assert CASE_IDS == ["c1-medicine", "c2-emergency", "c3-surgery", "c4-clinic", "c5-births"]


def test_files_match_the_schemas(case):
    errors = schema_errors("case.schema.json", case["case"])
    errors += schema_errors("truth.schema.json", case["truth"])
    errors += schema_errors("expected.schema.json", case["expected"])
    errors += [f"simulation: {e}" for e in schema_errors("simulation.schema.json", case["simulation"])]
    for t in sorted((case["dir"] / "transcripts").glob("*.json")):
        errors += [f"{t.name}: {e}" for e in schema_errors("transcript.schema.json", load(t))]
    assert not errors, "\n".join(errors[:20])


def test_generated_notes_are_labelled_as_simulations(case):
    for note in case["case"]["notes"]:
        text = (case["dir"] / note["path"]).read_text(encoding="utf-8")
        assert text.startswith("SIMULATED TRAINING SCENARIO")


# --- codes on their dates ---------------------------------------------------------------------------------------------
def test_billed_codes_are_valid_on_their_dates(case):
    c = case["case"]
    accounts = {a["hsp_account_id"]: a for a in c["hsp_accounts"]}
    bad = []
    for r in c["account_dx"]:
        a = accounts[r["hsp_account_id"]]
        y = fy(a["discharge_date"] or a["admit_date"])
        if not cm_valid(r["code"], y):
            bad.append(f"account_dx {r['code']} {y}")
    for r in c["account_px"]:
        y = fy(accounts[r["hsp_account_id"]]["discharge_date"])
        if not pcs_valid(r["code"], y):
            bad.append(f"account_px {r['code']} {y}")
    for r in c["pro_charges"]:
        if not cpt_listed(r["code"], cy(r["dos"])):
            bad.append(f"pro_charge {r['code']} {cy(r['dos'])}")
        bad += [f"pro_charge dx {x} {fy(r['dos'])}" for x in r["dx"] if not cm_valid(x, fy(r["dos"]))]
    for r in c["problem_list"]:
        if not cm_valid(r["code"], "FY2027"):
            bad.append(f"problem_list {r['code']}")
    assert not bad, bad


def _codes(o, out: set, key: str = "") -> set:
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("code", "code_from", "code_to") and isinstance(v, str):
                out.add(v)
            elif k in ("codes", "adds", "dx", "codes_after_correction") and isinstance(v, list):
                out.update(x for x in v if isinstance(x, str))
                _codes([x for x in v if not isinstance(x, str)], out, k)
            else:
                _codes(v, out, k)
    elif isinstance(o, list):
        for x in o:
            _codes(x, out, key)
    return out


def test_expected_and_truth_codes_are_valid(case):
    """Every diagnosis and procedure code in expected.json and truth.json is valid in FY2027 (the five stays end
    between November and December 2026); CPT codes are listed in the fee schedule of the year they are used."""
    bad = []
    expected = dict(case["expected"])
    pro = expected.pop("pro_claim_2026_vs_2027", None)
    for code in sorted(_codes(expected, set()) | _codes(case["truth"], set())):
        if not re.fullmatch(r"[0-9A-Z]{3,7}", code):
            continue
        if code in INDEX["cpt_hcpcs"]:
            if not (cpt_listed(code, "CY2026") or cpt_listed(code, "CY2027")):
                bad.append(f"CPT {code}")
        elif code in INDEX["icd10pcs"]:
            if not pcs_valid(code, "FY2027"):
                bad.append(f"PCS {code}")
        elif not cm_valid(code, "FY2027"):
            bad.append(f"CM {code}")
    if pro:
        for line in pro["actual_2026"]["lines"]:
            assert cpt_listed(line["code"], "CY2026"), line
        for line in pro["repriced_2027"]["lines"]:
            if re.fullmatch(r"[0-9A-Z]{5}", line["code"]):
                assert cpt_listed(line["code"], cy(line["date"][:10])), line
    assert not bad, bad


def test_code_index_matches_the_official_files():
    """Skipped where data/reference hasn't been downloaded; the committed index is checked in every other test."""
    sys.path.insert(0, str(AUTHORING))
    try:
        import code_index
    finally:
        sys.path.remove(str(AUTHORING))
    needed = [paths.REF / rel for rel, _ in (*code_index.CM_FILES.values(), *code_index.PCS_FILES.values(),
                                             *code_index.POA_FILES.values(), *code_index.PFS_FILES.values())]
    if not all(p.exists() for p in needed):
        pytest.skip("official code files not downloaded (run build/all.py --only reference)")
    rebuilt = code_index.build()
    for system in ("icd10cm", "icd10pcs", "cpt_hcpcs"):
        assert rebuilt[system] == INDEX[system], system


# --- internal consistency ---------------------------------------------------------------------------------------------
def test_timestamps_fall_inside_each_stay(case):
    c = case["case"]
    enc = {e["csn"]: e for e in c["encounters"]}
    bad = []
    for table in ("flowsheet", "lab", "mar", "orders"):
        for r in c[table]:
            e = enc[r["csn"]]
            start = ts(e["admit_ts"])
            end = ts(e["discharge_ts"]) if e["discharge_ts"] else ts(case["expected"]["as_of"])
            # culture results can finalize after discharge; everything else happens during the stay
            if table == "lab" and r["test"].endswith("culture"):
                end += dt.timedelta(days=5)
            if not start <= ts(r["ts"]) <= end:
                bad.append(f"{table} {r['csn']} {r['ts']} outside {e['admit_ts']}..{e['discharge_ts']}")
    assert not bad, bad[:10]


def test_notes_are_signed_after_the_service(case):
    c = case["case"]
    enc = {e["csn"]: e for e in c["encounters"]}
    for n in c["notes"]:
        e = enc[n["csn"]]
        assert ts(e["admit_ts"]) <= ts(n["service_from"]), n["note_id"]
        if e["discharge_ts"]:
            assert ts(n["service_from"]) <= ts(e["discharge_ts"]), n["note_id"]
        if n["status"] == "unsigned":
            assert n["signed_ts"] is None, n["note_id"]
        else:
            assert ts(n["signed_ts"]) >= ts(n["service_from"]), n["note_id"]
        assert (case["dir"] / n["path"]).read_text(encoding="utf-8").strip(), n["note_id"]


def test_poa_follows_the_setting_and_the_exempt_list(case):
    c = case["case"]
    accounts = {a["hsp_account_id"]: a for a in c["hsp_accounts"]}
    for r in c["account_dx"]:
        a = accounts[r["hsp_account_id"]]
        y = fy(a["discharge_date"])
        if a["account_class"] == "inpatient":
            if poa_exempt(r["code"], y):
                assert r["poa"] is None, f"{r['code']} is POA-exempt and must be blank"
            else:
                assert r["poa"] in ("Y", "N", "U", "W"), f"{r['code']} needs a POA indicator"
        else:
            assert r["poa"] is None, f"outpatient {r['code']} carries no POA"
    for csn, codes in case["expected"]["codes"].items():
        enc = next(e for e in c["encounters"] if e["csn"] == csn)
        for line in codes.get("expected", []):
            if enc["setting"] in INPATIENT and not poa_exempt(line["code"], fy(enc["discharge_ts"])):
                assert line["poa"] in ("Y", "N", "U", "W"), (csn, line)
            elif enc["setting"] in INPATIENT:
                assert line["poa"] is None, (csn, line)


def test_mother_and_baby_are_linked(case):
    c = case["case"]
    babies = [e for e in c["encounters"] if e.get("mother_csn")]
    if case["id"] != "c5-births":
        assert not babies and not c["ob_delivery"]
        return
    assert len(babies) == 1 and len(c["ob_delivery"]) == 1
    baby, d = babies[0], c["ob_delivery"][0]
    mother = next(e for e in c["encounters"] if e["csn"] == baby["mother_csn"])
    assert mother["setting"] == "obstetric_inpatient" and baby["setting"] == "newborn"
    assert d["csn"] == mother["csn"] and d["baby_csn"] == baby["csn"]
    assert d["episode_id"] == mother["episode_id"] == c["ob_episode"][0]["episode_id"]
    assert ts(mother["admit_ts"]) <= ts(d["delivery_ts"]) <= ts(mother["discharge_ts"])
    assert baby["admit_ts"] == d["delivery_ts"]
    assert c["birth_certificate"][0]["baby_csn"] == baby["csn"]
    assert case["expected"]["links"] == {"mother_csn": mother["csn"], "baby_csn": baby["csn"],
                                         "episode_id": d["episode_id"]}


def test_evidence_quotes_are_verbatim(case):
    c = case["case"]
    notes = {n["note_id"]: (case["dir"] / n["path"]).read_text(encoding="utf-8") for n in c["notes"]}
    transcripts = {t["transcript_id"]: load(case["dir"] / t["path"]) for t in c["transcripts"]}
    checked = 0
    for f in case["expected"]["findings"]:
        for ev in f["evidence"]:
            if "note_id" in ev:
                assert notes[ev["note_id"]][ev["start"]:ev["end"]] == ev["quote"], (f["finding_id"], ev["quote"])
                checked += 1
            elif ev.get("kind") == "transcript":
                turn = transcripts[ev["transcript_id"]]["turns"][ev["turn"] - 1]
                assert turn["text"][ev["start"]:ev["end"]] == ev["quote"], (f["finding_id"], ev["quote"])
                checked += 1
    assert checked or not case["expected"]["findings"]


def test_ids_and_references_line_up(case):
    e = case["expected"]
    fids = [f["finding_id"] for f in e["findings"]]
    aids = [a["action_id"] for a in e["actions"]]
    assert len(set(fids)) == len(fids) and len(set(aids)) == len(aids)
    for a in e["actions"]:
        assert set(a.get("finding_ids", [])) <= set(fids), a["action_id"]
        states = [ev["state"] for ev in a["events"]]
        assert states[-1] == a["state"], a["action_id"]
    for r in e["records"]:
        for item in r["items"]:
            assert item["finding_id"] in (None, *fids), (r["record"], item)


def test_billed_anesthesia_time_is_stated_in_a_signed_anesthesia_record(case):
    c = case["case"]
    texts = {n["csn"]: [] for n in c["notes"]}
    for n in c["notes"]:
        if n["kind"] == "anesthesia" and n["status"] == "signed":
            texts[n["csn"]].append((case["dir"] / n["path"]).read_text(encoding="utf-8"))
    for ch in c["pro_charges"]:
        if ch.get("anesthesia_minutes"):
            totals = [int(m) for t in texts.get(ch["csn"], [])
                      for m in re.findall(r"^Total [a-z ]*time[a-z ]*: (\d+) minutes\.?$", t, re.M)]
            assert ch["anesthesia_minutes"] in totals, (ch["charge_id"], totals)


def test_facility_lines_are_dated_inside_the_stay(case):
    c = case["case"]
    accounts = {a["hsp_account_id"]: a for a in c["hsp_accounts"]}
    for line in c.get("account_lines", []):
        a = accounts[line["hsp_account_id"]]
        assert a["admit_date"] <= line["service_date"] <= a["discharge_date"], line


def test_facility_lines_add_up_to_each_account_total(case):
    c = case["case"]
    lines = c.get("account_lines", [])
    for a in c["hsp_accounts"]:
        mine = [x for x in lines if x["hsp_account_id"] == a["hsp_account_id"]]
        assert [x["line"] for x in mine] == list(range(1, len(mine) + 1)), a["hsp_account_id"]
        assert money(sum(x["charge"] for x in mine)) == a["total_charges"], a["hsp_account_id"]


def test_queries_follow_the_compliance_template(case):
    for q in case["expected"]["queries"]:
        assert not query_violations(q), (q["query_id"], query_violations(q))


def test_drgs_are_confirmed_and_priced(case):
    e = case["expected"]
    assert e["provisional"]["drg"] is False
    for run in (e.get("grouper") or {}).get("runs", {}).values():
        assert run["status"] == "match", run
    for csn, block in e["drg"].items():
        base = block["base_rate"]["amount"]
        for side in ("as_billed", "recomputed"):
            d = block[side]
            assert d["price"] == money(d["weight"] * base), (csn, side)
        assert block["delta"] == money(block["recomputed"]["price"] - block["as_billed"]["price"])
        assert block["provisional"] is False


def test_version_ids_are_the_registrys(case):
    """Code-set, grouper and pricing version ids are the registry's own, so E1's output compares field by field."""
    from ccc.drg import versions
    from ccc.refdata import sources

    fam = {f: {r["version_id"] for r in rows} for f, rows in versions.FAMILIES.items()}
    code_sets = {r.version_id: r for r in sources.ALL if r.version_id}

    def in_family(vid, *families):
        return any(vid in fam[f] for f in families)

    for table in ("account_dx", "account_px"):
        for r in case["case"].get(table) or []:
            rel = code_sets.get(r["version_id"])
            assert rel and rel.family == ("icd10cm" if table == "account_dx" else "icd10pcs"), r
    for r in case["case"].get("account_drg") or []:
        assert in_family(r["grouper_version"], "msdrg"), r
        assert in_family(r["weight_version_id"], "msdrg_weights", "pricing_nc_medicaid_weights"), r
    e = case["expected"]
    for csn, block in e["drg"].items():
        assert in_family(block["grouper_version_id"], "msdrg"), csn
        assert in_family(block["base_rate"]["version_id"], "pricing_ipps", "pricing_nc_medicaid_base"), csn
        for f, vid in block["versions"].items():
            assert vid in fam[f], (csn, f, vid)
        for side in ("as_billed", "recomputed"):
            assert in_family(block[side]["version_id"], "msdrg_weights", "pricing_nc_medicaid_weights"), (csn, side)
    contrast = (e.get("setting_contrast") or {}).get("if_inpatient")
    if contrast:
        for price in [contrast, *contrast["prices"], e["setting_contrast"]["as_coded_here"]]:
            assert all(vid in fam[f] for f, vid in price["versions"].items()), price.get("scenario")
    if e.get("facility_pricing"):
        assert all(vid in fam[f] for f, vid in e["facility_pricing"]["versions"].items())
    pro = e.get("pro_claim_2026_vs_2027")
    if pro:
        lines = pro["actual_2026"]["lines"] + pro["repriced_2027"]["lines"]
        assert all(x["version_id"] == f"pfs-cy{x['date'][:4]}" and x["version_id"] in fam["pricing_pfs"]
                   for x in lines)


@pytest.mark.parametrize("case_id", ["c2-emergency", "c3-surgery"])
def test_outpatient_facility_claims_are_priced_from_their_apc(case_id):
    """c2's observation claim and c3's surgery claim: one comprehensive APC pays each, from the CY2026 addenda."""
    case = {"case": load(CASES / case_id / "case.json"), "expected": load(CASES / case_id / "expected.json")}
    fp = case["expected"]["facility_pricing"]
    opps = load(CASES / "_authoring" / "reference_values.json")["opps"][fp["versions"]["pricing_opps"]]
    apc = opps["apcs"][fp["primary"]["apc"]]
    assert (fp["primary"]["rate"], fp["primary"]["si"]) == (apc["rate"], apc["si"])
    assert fp["wage_factor"] == round(opps["labor_share"] * fp["wage_index"] + 1 - opps["labor_share"], 6)
    assert fp["medicare_amount"] == money(apc["rate"] * fp["wage_factor"] * fp["remedy_ratio"])
    assert fp["amount"] == money(fp["medicare_amount"] * fp["pct"])
    claim = next(c for c in case["case"]["claims"] if c["claim_id"] == fp["claim_id"])
    billed = [(x["revenue_code"], x["hcpcs"], x["units"]) for x in case["case"]["account_lines"]
              if x["hsp_account_id"] == claim["hsp_account_id"]]
    assert billed == [(x["revenue_code"], x["hcpcs"], x["units"]) for x in fp["lines"]]
    assert [x["hcpcs"] for x in fp["lines"] if x["paid_as"] == "primary"] == [fp["primary"]["code"]]
    sis = [x["si"] for x in fp["lines"]]
    if fp["primary"]["apc"] == "8011":
        assert sum(x["units"] for x in fp["lines"] if x["hcpcs"] == "G0378") >= 8
        assert "T" not in sis and "J1" not in sis
    else:
        assert sis.count("J1") == 1 and opps["codes"][fp["primary"]["code"]]["apc"] == fp["primary"]["apc"]
    r = case["expected"]["reprice"]
    assert r["facility_before"] == r["facility_after"] == fp["amount"] and r["facility_delta"] == 0.0


def test_c3_replacement_claim_is_rejected_once_then_accepted():
    e = load(CASES / "c3-surgery" / "expected.json")
    claim = next(a for a in e["actions"] if a["kind"] == "replacement_claim")
    assert claim["state"] == "drafted" and [ev["state"] for ev in claim["events"]] == ["drafted"]
    states = [ev["state"] for ev in claim["lifecycle"]]
    assert states == claim["expected_sequence"]
    assert states.count("rejected") == 1 and states[-1] == "done"
    assert states.index("retrying") > states.index("rejected")
    assert claim["payload"]["frequency"] == "7"


def test_c5_professional_claim_comparison():
    p = load(CASES / "c5-births" / "expected.json")["pro_claim_2026_vs_2027"]
    assert [x["code"] for x in p["actual_2026"]["lines"]] == ["59510"]
    codes = [x["code"] for x in p["repriced_2027"]["lines"]]
    assert {"59081", "59083", "59502"} <= set(codes) and "59510" not in codes
    days = p["repriced_2027"]["calendar_days"]
    assert [d["date"] for d in days] == ["2027-01-01", "2027-01-02"] and all(d["level"] == "complex" for d in days)
    assert p["difference"] == money(p["repriced_2027"]["total"] - p["actual_2026"]["total"])
    r = p["repriced_2027"]
    assert r["total"] == money(sum(x["amount"] for x in r["lines"]))
    visit = next(x for x in r["lines"] if x["what"].startswith("Comprehensive postpartum visit"))
    gap = dt.date.fromisoformat(visit["date"]) - dt.date.fromisoformat(r["delivery_date"])
    assert gap == dt.timedelta(weeks=6)


def test_c5_2027_repricing_moves_the_due_date_and_splits_at_1_september():
    case_ = load(CASES / "c5-births" / "case.json")
    r = load(CASES / "c5-births" / "expected.json")["pro_claim_2026_vs_2027"]["repriced_2027"]
    edd = dt.date.fromisoformat(case_["ob_episode"][0]["edd"])
    shift = dt.date.fromisoformat(r["delivery_date"]) - dt.date(2026, 12, 9)
    assert dt.date.fromisoformat(r["edd"]) == edd + shift
    ga = 280 - (dt.date.fromisoformat(r["edd"]) - dt.date.fromisoformat(r["delivery_date"])).days
    assert f"{ga // 7}w{ga % 7}d" == r["gestational_age_at_delivery"] == "37w3d"
    prenatal = [x for x in r["lines"] if x["date"] < r["labor_start"][:10]]
    before = [x for x in prenatal if x["date"] < "2026-09-01"]
    assert [x["code"] for x in before] in (["59425"], ["59426"])
    after = [x for x in prenatal if x["date"] >= "2026-09-01"]
    assert after and all(x["code"].startswith("992") and x["patient_status"] == "established" and x["level_basis"]
                         for x in after)
    assert not [x for x in r["lines"] if x["date"] == r["delivery_date"] and x["code"].startswith("992")]


def test_c5_pc02_counts_her_through_gravidity():
    case_ = load(CASES / "c5-births" / "case.json")
    pc02 = load(CASES / "c5-births" / "expected.json")["quality"]["pc02"]
    recorded = case_["ob_delivery"][0]["recorded_history_at_admission"]
    assert recorded["gravida"] == 1 and recorded["para"] == 1
    assert pc02["as_recorded"]["denominator"] is True and pc02["effect"] == "none"


# --- the simulated outside world (simulation.json) --------------------------------------------------------------------
OUTSIDE = ("epic:inbasket", "epic:problem_list", "clearinghouse:", "cms:hqr", "ncdave:")
TRUTH_KEYS = {"expected_answer_truth", "clinical_truth", "documentation_supports", "expected_status", "truth",
              "records_truth", "if_answered", "present"}


def sim_runs(sim: dict):
    for s in sim["actions"]:
        for att in s["attempts"]:
            yield s, att
    for c in sim["claims_after_correction"]:
        yield c, c


def test_simulation_scripts_every_action_that_leaves_the_hospital(case):
    exp = {a["action_id"]: a for a in case["expected"]["actions"]}
    scripted = {s["action_id"]: s for s in case["simulation"]["actions"]}
    assert set(scripted) <= set(exp)
    for aid, s in scripted.items():
        assert (s["kind"], s["target_system"]) == (exp[aid]["kind"], exp[aid]["target_system"])
    outside = {aid for aid, a in exp.items() if a["target_system"].startswith(OUTSIDE)}
    assert outside <= set(scripted), outside - set(scripted)
    claims = {c["claim_id"] for c in case["case"]["claims"]}
    for c in case["simulation"]["claims_after_correction"]:
        assert c["claim_id"] in claims and {c["released_by"], *c["after"]} <= set(exp)


def test_simulation_clocks_add_up(case):
    for _owner, run in sim_runs(case["simulation"]):
        prev = ts(run["sent_ts"])
        for r in run["responses"]:
            assert r["after_s"] > 0 and ts(r["ts"]) == prev + dt.timedelta(seconds=r["after_s"]), r["ts"]
            prev = ts(r["ts"])


def test_simulation_holds_no_truth_labels(case):
    def keys(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from keys(v)
        elif isinstance(x, list):
            for v in x:
                yield from keys(v)
    assert not TRUTH_KEYS & set(keys(case["simulation"]))


def test_simulation_answers_every_query_with_one_of_its_options(case):
    actions = {a["action_id"]: a for a in case["expected"]["actions"]}
    replies = {}
    for s, att in sim_runs(case["simulation"]):
        for r in att["responses"]:
            if r.get("answer"):
                replies[r["answer"]["query_id"]] = (actions[s["action_id"]], att, r)
    # a query the demo leaves open (awaiting_answer) is delivered and opened, never answered
    waiting = {q["query_id"] for q in case["expected"]["queries"] if q.get("awaiting_answer")}
    assert set(replies) == {q["query_id"] for q in case["expected"]["queries"]} - waiting
    for q in case["expected"]["queries"]:
        if q["query_id"] in waiting:
            continue
        action, att, r = replies[q["query_id"]]
        doc = r["answer"]["documented_in"]
        assert r["answer"]["option"] in q["options"] and r["from"] == f"provider:{q['prov_id']}"
        assert doc["author_id"] == q["prov_id"] and ts(att["sent_ts"]) < ts(doc["signed_ts"])
        if doc["kind"] == "addendum":
            assert ts(doc["signed_ts"]) <= ts(r["ts"])
        else:
            assert action["payload"].get("deliver_before") == "note signature"


def test_c3_simulation_rejects_the_first_claim_then_accepts_the_retry():
    sim = load(CASES / "c3-surgery" / "simulation.json")
    exp = load(CASES / "c3-surgery" / "expected.json")
    case_ = load(CASES / "c3-surgery" / "case.json")
    claim = next(c for c in case_["claims"] if c["claim_id"] == "C3-837P-01")
    remit = next(r for r in case_["remits"] if r["claim_id"] == "C3-837P-01")
    life = next(a for a in exp["actions"] if a["action_id"] == "c3-a01")["lifecycle"]
    first, retry = next(s for s in sim["actions"] if s["action_id"] == "c3-a01")["attempts"]
    at = {s["state"]: s["ts"] for s in life}
    assert claim["payer_claim_number"] is None, "the first attempt must go out without REF*F8"
    assert first["when"]["ref_f8"] is None and retry["when"]["ref_f8"] == remit["payer_claim_number"]
    assert [(r["message_type"], r["status"]) for r in first["responses"]] == [("999", "accepted"), ("277CA", "rejected")]
    assert first["responses"][-1]["code"] == "A7:21 / 464" and first["responses"][-1]["ts"] == at["rejected"]
    assert [r["message_type"] for r in retry["responses"]] == ["999", "277CA", "835"]
    assert retry["responses"][1]["ts"] == at["acknowledged"] and retry["responses"][2]["ts"] == at["done"]


def test_simulation_remits_pay_the_expected_amounts(case):
    exp, k = case["expected"], case["case"]
    remits = {r["claim_id"]: r for r in k["remits"]}
    actions = {a["action_id"]: a for a in exp["actions"]}
    for s in case["simulation"]["actions"]:
        if s["kind"] != "replacement_claim":
            continue
        a, claim_id = actions[s["action_id"]], s["subject"]["claim_id"]
        remit = next(r["remit"] for r in s["attempts"][-1]["responses"] if r["message_type"] == "835")
        original = remits[claim_id]["paid"] if claim_id in remits else exp["facility_pricing"]["amount"]
        net = a["payload"].get("expected_payment_change")
        if net is None:
            net = next(x for x in a["lifecycle"] if x["state"] == "done")["detail"]["net"]
        assert (remit["original_paid"], remit["net"]) == (original, net)
        assert remit["new_paid"] == money(original + net)
    accounts = {e["hsp_account_id"]: e["csn"] for e in k["encounters"] if e.get("hsp_account_id")}
    claims = {c["claim_id"]: c for c in k["claims"]}
    for c in case["simulation"]["claims_after_correction"]:
        block = exp["drg"][accounts[claims[c["claim_id"]]["hsp_account_id"]]]
        prices = {block["recomputed"]["drg"]: block["recomputed"]["price"]}
        if block.get("if_query_answered"):
            prices[block["if_query_answered"]["drg"]] = block["if_query_answered"]["price"]
        remit = c["responses"][-1]["remit"]
        assert remit["paid"] == prices[c["when"]["drg"]] == remit["claims"][0]["paid"]
        assert remit["claims"][0]["payer_drg"] == c["when"]["drg"]


# --- the loader -------------------------------------------------------------------------------------------------------
def test_loader_is_idempotent(ccc_db):
    sys.path.insert(0, str(paths.BUILD))
    try:
        import build_cases
    finally:
        sys.path.remove(str(paths.BUILD))
    from ccc import db

    cases = [build_cases.read_case(d) for d in build_cases.case_dirs()]
    assert not build_cases.check(cases)
    counts = []
    for _ in range(2):
        with db.connect() as con:
            build_cases.ensure_tables(con)
            counts.append(build_cases.load(cases, con)["rows"])
    assert counts[0] == counts[1]
    assert counts[0]["encounter"] >= 6 and counts[0]["note"] >= 30 and counts[0]["truth"] >= 6
    with db.connect(read_only=True) as con:
        empty = con.execute("SELECT count(*) FROM note WHERE text IS NULL OR length(text) < 50").fetchone()[0]
        paths_ = [r[0] for r in con.execute("SELECT path FROM transcript").fetchall()]
        baby = con.execute("SELECT mother_csn FROM encounter WHERE csn = '9100000006'").fetchone()[0]
        # c1 and c4 are the same patient (Stanley Bernhard), so his patient and problem-list rows load once
        stanley = con.execute("SELECT count(*) FROM patient WHERE pat_id = 'Z1001644'").fetchone()[0]
        problems = con.execute("SELECT count(*), count(DISTINCT code) FROM problem_list "
                               "WHERE pat_id = 'Z1001644'").fetchone()
    assert empty == 0
    assert all((paths.ROOT / p).exists() for p in paths_)
    assert baby == "9100000005"
    assert stanley == 1 and problems[0] == problems[1]


def test_loader_deletes_encounters_a_case_no_longer_has(ccc_db):
    sys.path.insert(0, str(paths.BUILD))
    try:
        import build_cases
    finally:
        sys.path.remove(str(paths.BUILD))
    from ccc import db

    cases = [build_cases.read_case(d) for d in build_cases.case_dirs()]
    with db.connect() as con:
        build_cases.ensure_tables(con)
        build_cases.load(cases, con)
        # an encounter and patient from an earlier numbering of c5, with one vital sign
        con.execute("INSERT INTO encounter (csn, pat_id, case_id) VALUES ('9100000101', 'P9100005', 'c5-births')")
        con.execute("INSERT INTO patient (pat_id, name) VALUES ('P9100005', 'Old id')")
        con.execute("INSERT INTO flowsheet (csn, measure, value) VALUES ('9100000101', 'sbp', 108)")
        out = build_cases.load(cases, con)
        left = [con.execute(f"SELECT count(*) FROM {t} WHERE {c} = ?", [v]).fetchone()[0]
                for t, c, v in (("encounter", "csn", "9100000101"), ("flowsheet", "csn", "9100000101"),
                                ("patient", "pat_id", "P9100005"))]
        kept = con.execute("SELECT count(*) FROM encounter WHERE csn = '9100000051'").fetchone()[0]
    assert left == [0, 0, 0] and kept == 1
    assert out["stale_rows_deleted"] == {"encounter": 1, "flowsheet": 1, "patient": 1}
