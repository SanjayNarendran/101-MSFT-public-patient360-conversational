"""The seed calendar, expected-event templates and their confirmation, lifecycles, and impact calculators."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys

import duckdb
import pytest

from ccc import paths
from ccc.changewatch import config, expected, impact, readiness, seed, sources, store
from ccc.changewatch.parsers import Candidate, cms_pages, item_id, url_slug
from ccc.changewatch.parsers.feeds import bcbsnc_id, entry_id

NOW = dt.datetime(2026, 12, 14, 19, 0)
SEED = json.loads(config.seed_path().read_text(encoding="utf-8"))


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_CW_DIR", str(tmp_path / "cw"))
    c = duckdb.connect(":memory:")
    seed.load(c, NOW)
    yield c
    c.close()


def test_seed_has_every_part_b_row_and_the_marks():
    rows = set()
    for it in SEED["items"]:
        rows.update(it.get("rows") or ([it["row"]] if it.get("row") else []))
    assert rows == set(range(1, 49))
    for it in SEED["items"]:
        row = seed.build_row(it, SEED)
        assert row["source_id"] in sources.BY_ID and row["url"] and row["affects"], it["item_id"]
        assert set(row["affects"]) <= set(config.AFFECTS) and set(row["modules"]) <= set(config.MODULES)
        if it.get("mark") == "P":
            assert row["kind"] == "expected" and row["status"] == "detected"
        if it.get("mark") == "U":
            assert row["status"] == "needs_review"


def test_seed_loads_once_and_keeps_reviews(con):
    n = con.execute("SELECT count(*) FROM cw_item").fetchone()[0]
    assert n >= len(SEED["items"])
    rows = {r["item_id"]: r for r in store.list_items(con)}
    assert rows["seed-radv-expansion"]["status"] == "needs_review"
    assert rows["seed-cms-hcc-py2027-mapping-unchanged"]["status"] == "needs_review"
    assert rows["seed-hcpcs-g2211-ends-2026"]["effective_on"] == dt.date(2027, 1, 1)
    assert rows["exp-ioce-quarterly-2027-01-01"]["kind"] == "expected"
    assert "exp-cm-meeting-2027-03-16" not in rows            # covered by the seeded March 2027 meeting
    assert rows["exp-ncci-quarterly-2027-01-01"]["confirmed_by"] == "ncci-ptp-v330r0"
    store.update_item(con, "fr-2026-22812", {"reviewed_by": "jlee", "status": "confirmed",
                                             "comment_close_on": dt.date(2027, 1, 12)})
    again = seed.load(con, NOW)
    assert again["inserted"] == 0
    assert con.execute("SELECT count(*) FROM cw_item").fetchone()[0] == n
    kept = store.get_item(con, "fr-2026-22812")
    assert kept["comment_close_on"] == dt.date(2027, 1, 12) and kept["status"] == "confirmed"


def test_seed_ids_match_what_the_parsers_produce():
    ids = {it["item_id"] for it in SEED["items"]}
    expected_ids = [
        bcbsnc_id("/providers/provider-news/2026/reminder-changes-to-billing-for-global-maternity-services-"
                  "effective-jan-1-27"),
        bcbsnc_id("/providers/provider-news/2026/reimbursement-policy-update-e-m-services-reported-with-xxx-"
                  "procedures"),
        entry_id("ncm", "https://medicaid.ncdhhs.gov/blog/2026/07/10/transition-american-medical-association-"
                        "maternity-current-procedural-terminology-2027-code-changes"),
        item_id("uhc", url_slug("https://www.uhcprovider.com/en/resource-library/news/2026/readmission-claims-"
                                "review-process-change.html", 2)),
        item_id("cigna-2495", url_slug("https://providernewsroom.com/cigna-healthcare/update-on-maternity-coding-"
                                       "and-reimbursement/"), limit=72),
        "tjc-tjc2027a1", "coding-clinic-icd-2026q4", "ncci-ptp-v330r0", "cms-hcpcs-2027-01", "cms-icd10-2027-04-01",
        "cms-msdrg-v44-1", "cdc-smm-2026-11-06", "ama-cpt-panel-february-2027-agenda", "aetna-olu-2026-12",
    ]
    assert [i for i in expected_ids if i not in ids] == []


def test_template_dates():
    t = {x["id"]: x for x in SEED["templates"]}
    cat3 = expected.occurrence_for(t["cpt-cat3"], dt.date(2027, 7, 1))
    assert cat3["published_on"] == dt.date(2027, 4, 1) and "February 2027 panel" in cat3["title"]
    rate = expected.occurrence_for(t["ma-rate-announcement"], dt.date(2028, 1, 1))
    assert rate["published_on"] == dt.date(2027, 4, 5)       # by law, by the first Monday in April
    drg = expected.occurrence_for(t["msdrg-oct"], dt.date(2027, 10, 1))
    assert drg["title"] == "MS-DRG v45 for FY2028 takes effect" and drg["lifecycle_id"] == "msdrg-v45"
    ipps = expected.occurrence_for(t["ipps-proposed"], dt.date(2027, 10, 1))
    assert ipps["comment_close_on"] == dt.date(2027, 6, 9) and ipps["lifecycle_id"] == "ipps-fy2028"
    assert {o["item_id"] for o in expected.occurrences(t["ncci-quarterly"], NOW.date())} >= {
        "exp-ncci-quarterly-2027-07-01", "exp-ncci-quarterly-2027-10-01"}


def test_detected_rule_confirms_expected_items_and_links_the_sepsis_lifecycle(con):
    proposed = Candidate(item_id="fr-2027-07211", title="FY2028 IPPS proposed rule (CMS-1857-P)", kind="proposed",
                         published_on=dt.date(2027, 4, 14), comment_close_on=dt.date(2027, 6, 10),
                         url="https://www.federalregister.gov/d/2027-07211", lifecycle_id="cms-1857")
    final = Candidate(item_id="fr-2027-16001", title="FY2028 IPPS final rule (CMS-1857-F)", kind="final",
                      published_on=dt.date(2027, 4, 20), effective_on=dt.date(2027, 10, 1))
    later = dt.datetime(2027, 4, 15, 9)
    assert store.upsert_candidate(con, "fr-documents", final, later) == "new"
    assert "exp-ipps-proposed-2027-10-01" not in expected.confirm_detected(con, ["fr-2027-16001"], later)
    assert store.upsert_candidate(con, "fr-documents", proposed, later) == "new"
    confirmed = expected.confirm_detected(con, ["fr-2027-07211"], later)
    assert set(confirmed) == {"exp-ipps-proposed-2027-10-01", "exp-icd10-fy2028-proposed-tables"}
    exp = store.list_items(con, ids=["exp-ipps-proposed-2027-10-01"])[0]
    assert exp["status"] == "confirmed" and exp["published_on"] == dt.date(2027, 4, 14)
    assert exp["comment_close_on"] == dt.date(2027, 6, 10) and exp["confirmed_by"] == "fr-2027-07211"
    assert store.list_items(con, ids=["fr-2027-07211"])[0]["confirms"]
    chain = [r["item_id"] for r in store.list_items(con, lifecycle="icd10-fy2028", order="published")]
    order = [chain.index(i) for i in ("nchs-cm-2026-09",                   # the September 2026 Sepsis-3 proposal,
                                      "exp-icd10-fy2028-proposed-tables",  # the proposed rule's code tables,
                                      "exp-icd10-oct-2027-10-01")]         # the final files for 1 October 2027
    assert order == sorted(order) and order[0] == 0
    assert "exp-icd10-apr-2028-04-01" in chain                             # and FY2028's April update


def test_ncci_quarter_detected_by_the_parser_confirms_the_expected_quarter(con):
    text = "Practitioner PTP Edits v331r0 (675,000 Records) 0001A/0591T -- 25393/G0471 - Effective April 1, 2027; " \
           "Posted March 2, 2027"
    res = cms_pages.parse_ncci(text, {"key": "ptp", "label": "procedure-to-procedure edits"}, None)
    later = dt.datetime(2027, 3, 2, 12)
    for c in res.items:
        store.upsert_candidate(con, "cms-ncci-ptp", c, later)
    assert expected.confirm_detected(con, [c.item_id for c in res.items], later) == ["exp-ncci-quarterly-2027-04-01"]


def test_overdue_expected_events_go_to_a_person(con):
    overdue = expected.mark_overdue(con, dt.datetime(2027, 5, 1, 8))
    assert "exp-ma-advance-notice-2027-02-05" in overdue
    item = store.list_items(con, ids=["exp-ma-advance-notice-2027-02-05"])[0]
    assert item["status"] == "needs_review" and "not detected yet" in item["note"]
    assert expected.mark_overdue(con, dt.datetime(2027, 5, 1, 9)) == []      # flagged once


def test_impact_waits_for_the_engines(con):
    imp = store.get_item(con, "cms-icd10-2027-04-01")["impact"]
    assert imp["status"] == "pending_engines" and "account_dx" in imp["needs"] and imp["note"].startswith("Counts")
    assert store.get_item(con, "fr-2026-19946")["impact"]["calc"] == "drg_weight_change"


def test_stored_counts_follow_their_inputs_without_a_build_log(con):
    access = store.Access(con)
    con.execute("CREATE TABLE pro_charge (charge_id VARCHAR, csn VARCHAR, dos DATE, code VARCHAR)")   # nothing built
    con.execute("CREATE TABLE build_log (run_id VARCHAR, step VARCHAR, started_ts TIMESTAMP, finished_ts TIMESTAMP, "
                "seconds DOUBLE, status VARCHAR, detail VARCHAR)")
    g2211 = "seed-hcpcs-g2211-ends-2026"
    impact.refresh_if_stale(access, NOW)                               # the new tables are inputs: counted once
    assert impact.refresh_if_stale(access, NOW) == []                  # nothing changed since
    con.execute("CREATE TABLE scratch (x INTEGER)")
    con.execute("INSERT INTO scratch VALUES (1)")
    assert impact.refresh_if_stale(access, NOW) == []                  # a table the counts don't read
    con.execute("INSERT INTO pro_charge VALUES ('k1', 'c1', DATE '2027-01-04', 'G2211'), "
                "('k2', 'c2', DATE '2026-12-01', 'G2211')")
    assert g2211 in impact.refresh_if_stale(access, NOW)               # an input was rewritten: no build log needed
    imp = store.get_item(con, g2211)["impact"]
    assert imp["status"] == "computed" and imp["counts"] == {"charges_after_end": 1, "charges_last_90_days": 1,
                                                             "claims": None}
    assert impact.refresh_if_stale(access, NOW) == []
    con.execute("INSERT INTO build_log VALUES ('r1', 'build_changewatch', NULL, TIMESTAMP '2026-12-14 18:00', 1, 'ok', "
                "NULL)")
    impact.refresh_if_stale(access, NOW)
    assert store.get_state(con, impact.STATE_KEY)["build"] is None     # this module's own step changes nothing
    con.execute("INSERT INTO build_log VALUES ('r1', 'build_population', NULL, TIMESTAMP '2026-12-14 18:30', 9, 'ok', "
                "NULL)")
    impact.refresh_if_stale(access, NOW)
    assert store.get_state(con, impact.STATE_KEY)["build"] == "2026-12-14 18:30:00"   # a data build: counted again


def test_the_october_correction_comes_from_the_engines_shared_function(con, monkeypatch):
    calls: list = []

    def shared(c, params):
        calls.append(params)
        return {"counts": {"accounts": 3, "claims": 3}, "dollars": 12.5, "receipts": [{"id": "a1", "amount": 12.5}],
                "basis": "Stored reprices.", "label": "Simulated"}

    monkeypatch.setattr(impact, "engine_function", lambda name: shared if name == "correction_impact" else None)
    con.execute("CREATE TABLE hsp_account (hsp_account_id VARCHAR, discharge_date DATE)")
    con.execute("CREATE TABLE account_drg (hsp_account_id VARCHAR, kind VARCHAR)")
    con.execute("INSERT INTO hsp_account VALUES ('a1', DATE '2026-10-05')")
    con.execute("INSERT INTO account_drg VALUES ('a1', 'billed')")
    imp = impact.compute(con, store.get_item(con, "fr-2026-19946"), NOW)
    assert imp["status"] == "computed" and imp["dollars"] == 12.5 and imp["counts"] == {"accounts": 3, "claims": 3}
    assert calls == [{"window_from": "2026-10-01", "window_to": "2026-10-08", "from_version": "CMS-1849-FR",
                      "to_version": "CMS-1849-CN"}]
    import sys

    from ccc import paths

    sys.path.insert(0, str(paths.TOOLS))
    import reconcile_check

    listed = store.item_json({**store.get_item(con, "fr-2026-19946"), "impact": imp})
    assert listed["impact"]["receipts"] == [{"id": "a1", "amount": 12.5}]          # lists carry the receipts too
    assert reconcile_check.check_payload({"items": [listed]}, required=True) == []
    assert imp["basis"] == "Stored reprices."                       # the rules view's own words, the same figure
    keyed = {"basis": "Priced once with ipps-fy2027-fr and once with ipps-fy2027-cn.", "source": "pkg.fn",
             "window": {"from": "2026-10-01", "to": "2026-10-08", "deployed_on": "2026-10-09"}}
    monkeypatch.setattr(impact, "engine_function", lambda name: (lambda c, p: dict(keyed)))
    imp = impact.compute(con, store.get_item(con, "fr-2026-19946"), NOW)
    assert "source" not in imp and imp["basis"].startswith("Accounts discharged from 1 October 2026 to 8 October "
                                                          "2026, before the correction reached this system")


def test_the_engines_figures_are_plugged_in_and_optional(con, monkeypatch):
    f = impact.use_engine_figures()
    assert f["status"] == "loaded"
    assert {"drg_weight_change", "icd10_code_changes"} <= set(f["calculators"])
    # the maternity change is counted from the whole population here, never replaced by one reference case's figure
    assert "maternity_cpt_2027" not in f["calculators"]
    assert impact.CALCULATORS["maternity_cpt_2027"] is impact._ORIGINALS["maternity_cpt_2027"]
    monkeypatch.setattr(impact, "_engine_figures", {})
    monkeypatch.setitem(sys.modules, "ccc.reconcile", None)              # the engines can't be imported
    assert impact.use_engine_figures()["status"] == "unavailable"
    assert impact.compute(con, store.get_item(con, "cms-icd10-2027-04-01"), NOW)["status"] == "pending_engines"


@pytest.mark.parametrize("exc, status", [(KeyError("no MS-DRG weights for CMS-1849-CN"), "pending_engines"),
                                         (TypeError("unsupported operand type(s)"), "pending_engines"),
                                         (RuntimeError("something else"), "error")])
def test_a_failing_calculator_never_stops_the_run(con, monkeypatch, exc, status):
    impact.use_engine_figures()     # the engines wrap the real calculators first, never the stand-in below

    def fails(con, item, params):
        raise exc

    monkeypatch.setitem(impact.CALCULATORS, "drg_weight_change", impact.Calculator("drg_weight_change", fails, ()))
    counts = impact.refresh_all(con, NOW)
    imp = store.get_item(con, "fr-2026-19946")["impact"]
    assert imp["status"] == status and imp["reason"].startswith(type(exc).__name__)
    assert type(exc).__name__ not in imp["note"]                     # the note is for people: plain words
    assert store.get_item(con, "cms-icd10-2026-10-01")["impact"]["calc"] == "icd10_code_changes"
    assert sum(counts.values()) > 100                                   # every other item was still counted


def test_impact_counts_once_the_tables_exist(con):
    con.execute("CREATE TABLE payer (payer_id VARCHAR, name VARCHAR, kind VARCHAR, state VARCHAR, grouper VARCHAR, "
                "pricing JSON)")
    con.execute("INSERT INTO payer VALUES ('bcbsnc', 'Blue Cross NC', 'commercial', 'NC', 'contract', NULL), "
                "('ncm', 'NC Medicaid Direct', 'medicaid_ffs', 'NC', 'msdrg_v44_nc', NULL)")
    con.execute("CREATE TABLE patient (pat_id VARCHAR, mrn VARCHAR, name VARCHAR, sex VARCHAR, birth_date DATE, "
                "zip VARCHAR, payer_id VARCHAR)")
    con.execute("INSERT INTO patient VALUES ('p1', 'm1', 'Simulated A', 'F', NULL, NULL, 'bcbsnc'), "
                "('p2', 'm2', 'Simulated B', 'F', NULL, NULL, 'ncm')")
    con.execute("CREATE TABLE ob_episode (episode_id VARCHAR, pat_id VARCHAR, start_date DATE, edd DATE, gravida INTEGER,"
                " para INTEGER, prior_cesareans INTEGER, status VARCHAR, first_visit_date DATE, visits_2026 INTEGER, "
                "visits_2027 INTEGER)")
    con.execute("INSERT INTO ob_episode VALUES ('e1', 'p1', DATE '2026-06-01', DATE '2027-02-20', 1, 0, 0, 'open', "
                "DATE '2026-06-10', 6, 2), ('e2', 'p2', DATE '2026-02-01', DATE '2026-11-05', 2, 1, 0, 'delivered', "
                "DATE '2026-02-10', 9, 0)")
    con.execute("CREATE TABLE encounter (csn VARCHAR, pat_id VARCHAR, hospital_id VARCHAR, setting VARCHAR, "
                "template VARCHAR, service_line VARCHAR, admit_ts TIMESTAMP, discharge_ts TIMESTAMP, attending_id VARCHAR,"
                " payer_id VARCHAR, hsp_account_id VARCHAR, mother_csn VARCHAR, episode_id VARCHAR, chart_level BOOLEAN,"
                " case_id VARCHAR, status VARCHAR)")
    con.execute("INSERT INTO encounter VALUES ('c1', 'p1', 'h1', 'clinic', 'clinic', 'ob', TIMESTAMP '2026-12-01 09:00', "
                "TIMESTAMP '2026-12-01 09:30', 'd1', 'bcbsnc', NULL, NULL, 'e1', false, NULL, 'billed'), "
                "('c2', 'p1', 'h1', 'clinic', 'clinic', 'ob', TIMESTAMP '2027-01-04 09:00', NULL, 'd1', 'bcbsnc', NULL, "
                "NULL, 'e1', false, NULL, 'open')")
    con.execute("CREATE TABLE pro_charge (charge_id VARCHAR, csn VARCHAR, prov_id VARCHAR, dos DATE, code VARCHAR, "
                "modifiers VARCHAR, units INTEGER, dx JSON, billed_amount DOUBLE, status VARCHAR)")
    con.execute("INSERT INTO pro_charge VALUES ('k1', 'c1', 'd1', DATE '2026-12-01', 'G2211', NULL, 1, '[\"Z3483\"]', 16, "
                "'billed'), ('k2', 'c2', 'd1', DATE '2027-01-04', 'G2211', NULL, 1, '[\"Z3483\"]', 16, 'draft')")
    con.execute("CREATE TABLE claim (claim_id VARCHAR, kind VARCHAR, hsp_account_id VARCHAR, charge_ids JSON, "
                "payer_id VARCHAR, frequency VARCHAR, original_claim_id VARCHAR, billed DOUBLE, submitted_ts TIMESTAMP, "
                "status VARCHAR)")
    con.execute("INSERT INTO claim VALUES ('cl1', '837P', NULL, '[\"k1\"]', 'bcbsnc', '1', NULL, 16, NULL, 'paid'), "
                "('cl2', '837P', NULL, '[\"k2\"]', 'bcbsnc', '1', NULL, 16, NULL, 'draft')")
    g2211 = impact.refresh_item(con, "seed-hcpcs-g2211-ends-2026", NOW)
    assert g2211["status"] == "computed" and g2211["label"] == "Simulated"
    assert g2211["counts"] == {"charges_after_end": 1, "charges_last_90_days": 1, "claims": 1}
    impact.refresh_all(con, NOW)                    # one counting pass: claims matched through the per-pass table
    assert store.get_item(con, "seed-hcpcs-g2211-ends-2026")["impact"]["counts"] == g2211["counts"]
    mat = impact.refresh_item(con, "bcbsnc-reminder-changes-to-billing-for-global-maternity-services-238a28", NOW)
    assert mat["counts"] == {"episodes": 1, "expected_deliveries": 1}     # Blue Cross NC's open episode, due in 2027
    assert mat["payers"]["ids"] == ["bcbsnc"] and "for Blue Cross NC open" in mat["basis"]
    assert "bcbsnc" not in mat["basis"]                              # payer names, never their keys
    assert "findings are built" in mat["note"]
    scope = impact.refresh_item(con, "seed-ma-rate-announcement-cy2027", NOW)
    assert scope["status"] == "computed" and scope["counts"]["encounters"] == 0   # no Medicare Advantage visits


def _maternity_population(con):
    con.execute("CREATE TABLE payer (payer_id VARCHAR, name VARCHAR, kind VARCHAR)")
    con.execute("INSERT INTO payer VALUES ('bcbsnc', 'Blue Cross NC', 'commercial'), "
                "('nc-medicaid-direct', 'NC Medicaid Direct', 'medicaid_ffs')")
    con.execute("CREATE TABLE patient (pat_id VARCHAR, payer_id VARCHAR)")
    con.execute("INSERT INTO patient VALUES ('p1', 'bcbsnc'), ('p2', 'nc-medicaid-direct'), ('p3', 'bcbsnc')")
    con.execute("CREATE TABLE ob_episode (episode_id VARCHAR, pat_id VARCHAR, edd DATE, status VARCHAR)")
    con.execute("INSERT INTO ob_episode VALUES ('e1', 'p1', DATE '2027-02-20', 'open'), "
                "('e2', 'p2', DATE '2027-03-01', 'open'), ('e3', 'p3', DATE '2026-12-28', 'open'), "
                "('e4', 'p3', DATE '2026-05-01', 'delivered')")
    con.execute("CREATE TABLE encounter (csn VARCHAR, hospital_id VARCHAR, payer_id VARCHAR, setting VARCHAR, "
                "discharge_ts TIMESTAMP, hsp_account_id VARCHAR, status VARCHAR)")
    con.execute("INSERT INTO encounter VALUES ('c1', 'h1', 'bcbsnc', 'clinic', '2026-12-01 09:30', NULL, 'billed'), "
                "('c2', 'h2', 'nc-medicaid-direct', 'clinic', '2026-12-02 09:30', NULL, 'billed'), "
                "('c3', 'h1', 'bcbsnc', 'clinic', '2026-12-03 09:30', NULL, 'billed')")
    con.execute("CREATE TABLE finding (finding_id VARCHAR, csn VARCHAR, status VARCHAR, dollars_delta DOUBLE, "
                "detail JSON)")
    con.execute("""INSERT INTO finding VALUES
        ('f1', 'c1', 'open', 120.50,
         '{"condition": "maternity_2027", "lines": [1, 2, 3], "forecast": {"amount": 80.25, "lines": [1, 2]}}'),
        ('f2', 'c2', 'open', 200.00, '{"condition": "maternity_2027", "lines": [1, 2, 3, 4]}'),
        ('f3', 'c3', 'resolved', 99.99,
         '{"condition": "maternity_2027", "lines": [1], "forecast": {"amount": 10.01, "lines": [1]}}'),
        ('f4', 'c1', 'open', 500.00, '{"condition": "something_else"}')""")


def test_the_maternity_change_counts_billed_and_projected_apart_for_the_payer_it_names(con):
    sys.path.insert(0, str(paths.TOOLS))
    import reconcile_check

    _maternity_population(con)
    every = impact.refresh_item(con, "ama-cpt-2027", NOW)              # the code set itself: every payer
    assert every["calc"] == "maternity_cpt_2027" and "payers" not in every
    assert every["counts"] == {"episodes": 3, "expected_deliveries": 2, "findings": 3, "visits_posted": 8,
                               "visits_forecast": 3}
    assert every["dollars"] == 420.49 and every["count"] == 3          # posted now: f1, f2 and f3, never f4
    assert every["forecast"]["dollars"] == 90.26 and every["forecast"]["count"] == 2     # as the visits happen
    assert {r["id"]: r["amount"] for r in every["receipts"]} == {"h1/bcbsnc": 220.49, "h2/nc-medicaid-direct": 200.0}
    assert every["split"] == {"billed_so_far": ["findings", "visits_posted"],
                              "projected": ["visits_forecast", "expected_deliveries"]}
    assert every["basis"].startswith("Prenatal visits in 2026 for pregnancies that deliver on or after 1 January "
                                     "2027 must be billed one date at a time before the global codes end. $420.49 is "
                                     "billable now for the 8 visits that have happened (3 episodes); $90.26 more")
    listed = store.item_json(store.get_item(con, "ama-cpt-2027"))
    assert reconcile_check.check_payload({"items": [listed]}, required=True) == []

    blue = impact.refresh_item(con, "bcbsnc-reminder-changes-to-billing-for-global-maternity-services-238a28", NOW)
    assert blue["payers"] == {"label": "Blue Cross NC", "ids": ["bcbsnc"], "not_in_profile": []}
    assert blue["counts"]["episodes"] == 2 and blue["counts"]["findings"] == 2
    assert blue["dollars"] == 220.49 and blue["forecast"]["dollars"] == 90.26
    assert "for pregnancies covered by Blue Cross NC that deliver" in blue["basis"]
    ends = impact.refresh_item(con, "seed-maternity-discretion-ends", NOW)     # 31 December 2027: no visit dollars
    assert ends["counts"] == {"episodes": 0} and "dollars" not in ends and "1 January 2027 change" in ends["note"]


def test_a_payer_bulletin_counts_only_the_plans_it_names(con):
    con.execute("CREATE TABLE payer (payer_id VARCHAR, name VARCHAR, kind VARCHAR)")
    con.execute("INSERT INTO payer VALUES ('bcbsnc', 'Blue Cross NC', 'commercial'), "
                "('ma-uhc', 'UnitedHealthcare Medicare Advantage', 'medicare_advantage')")
    con.execute("CREATE TABLE encounter (csn VARCHAR, hospital_id VARCHAR, payer_id VARCHAR, setting VARCHAR, "
                "discharge_ts TIMESTAMP, hsp_account_id VARCHAR, status VARCHAR)")
    con.execute("INSERT INTO encounter VALUES ('c1', 'h1', 'bcbsnc', 'inpatient', '2027-01-05 10:00', 'a1', 'billed'), "
                "('c2', 'h1', 'ma-uhc', 'inpatient', '2027-01-06 10:00', 'a2', 'billed'), "
                "('c3', 'h1', 'bcbsnc', 'inpatient', NULL, 'a3', 'open')")
    base = dict(kind="bulletin", published_on=dt.date(2026, 12, 1), effective_on=dt.date(2027, 1, 1),
                affects=["F"], modules=["inpatient"], impact={"calc": "module_scope", "params": {}})
    plan = Candidate(item_id="bcbsnc-experience-health-test", url="https://www.bcbsnc.com/providers/provider-news/"
                     "2026/experience-health-medicare-advantage-plan-to-end-12-31-2026",
                     title="Experience Health Medicare Advantage plan to end December 31, 2026", **base)
    commercial = Candidate(item_id="bcbsnc-commercial-test", url="https://www.bcbsnc.com/providers/provider-news/2026/"
                           "commercial-test", title="Commercial facility billing update effective 01/01/27", **base)
    for c in (plan, commercial):
        assert store.upsert_candidate(con, "bcbsnc-index", c, NOW) == "new"
    gone = impact.refresh_item(con, "bcbsnc-experience-health-test", NOW)
    assert gone["status"] == "computed" and gone["counts"]["encounters"] == 0
    assert gone["payers"]["ids"] == [] and gone["payers"]["not_in_profile"] == ["bcbsnc-experience-health"]
    assert "isn't in this system's payer list" in gone["note"] and "(not in this system's payer list)" in gone["basis"]
    blue = impact.refresh_item(con, "bcbsnc-commercial-test", NOW)
    assert blue["counts"]["encounters"] == 2 and blue["payers"]["ids"] == ["bcbsnc"]      # never UnitedHealthcare's
    assert blue["basis"].startswith("Encounters for Blue Cross NC commercial plans in inpatient")


def test_a_check_fills_a_seeded_items_quote_and_keeps_its_text(con):
    from ccc.changewatch.parsers import federal

    doc = {"document_number": "2026-19946", "docket_ids": ["CMS-1849-CN3"],
           "title": "Inpatient Prospective Payment correction", "publication_date": "2026-09-29",
           "effective_on": "2026-10-01", "dates": "Effective October 1, 2026."}
    cn, = federal.parse_documents([doc]).items
    assert store.upsert_candidate(con, "fr-documents", cn, NOW) == "updated"
    row = store.get_item(con, "fr-2026-19946")
    assert row["title"] == "FY2027 IPPS correction notice (CMS-1849-CN3)"     # the seed's wording stays
    assert row["quote"] == cn.quote and "October 1, 2026" in row["quote"]
    assert store.upsert_candidate(con, "fr-documents", cn, NOW) == "unchanged"


def test_the_rule_texts_quote_outranks_the_listings_and_stays(con):
    from ccc.changewatch.parsers import federal, rule_text
    from ccc.drg.sources import OPPS_RULE_TEXT

    doc = {"document_number": "2026-22739", "docket_ids": ["CMS-1850-FC"],
           "title": "Hospital Outpatient Prospective Payment", "publication_date": "2026-11-06",
           "effective_on": "2027-01-01", "dates": "Effective January 1, 2027."}
    listing, = federal.parse_documents([doc]).items
    text = (paths.REF / OPPS_RULE_TEXT["cy2027"][0]).read_text(encoding="latin-1")
    rule, remedy = rule_text.parse_rules([doc], {"2026-22739": text}, {}).items
    assert store.upsert_candidate(con, "fr-documents", listing, NOW) == "updated"        # the dates line, first
    assert store.upsert_candidate(con, "fr-opps-rule-text", rule, NOW) == "updated"
    item = store.get_item(con, "fr-2026-22739")
    assert item["quote"].startswith("For CY 2027, we are using a conversion factor of $99.970")
    assert item["read_by"] == "parser" and item["summary"].startswith("The conversion factor is $99.970, up 9.4%")
    assert store.quote_source(con, "fr-2026-22739") == "fr-opps-rule-text"
    assert store.upsert_candidate(con, "fr-documents", listing, NOW) == "unchanged"      # the listing can't undo it
    assert store.upsert_candidate(con, "fr-opps-rule-text", remedy, NOW) == "updated"
    rem = store.get_item(con, "opps-340b-remedy-cy2027")
    assert rem["quote"] == remedy.quote and rem["read_by"] == "parser" and rem["affects"] == ["F"]
    assert rem["effective_on"] == dt.date(2027, 1, 1) and "Addendum R" in rem["summary"]


def test_the_340b_remedy_counts_medicare_outpatient_visits_at_listed_hospitals(con):
    con.execute("CREATE TABLE ref_opps_remedy (version_id VARCHAR, ccn VARCHAR, name VARCHAR, state VARCHAR, "
                "ratio DOUBLE, si_list VARCHAR)")
    con.execute("INSERT INTO ref_opps_remedy VALUES ('opps-cy2027', '340053', 'Lakeshore', 'NC', 0.9804, 'J1,V'), "
                "('opps-cy2027', '340014', 'Pinecrest', 'NC', 0.9804, 'J1,V')")
    con.execute("CREATE TABLE payer (payer_id VARCHAR, name VARCHAR, kind VARCHAR)")
    con.execute("INSERT INTO payer VALUES ('mcr', 'Medicare', 'medicare'), ('bcbsnc', 'Blue Cross NC', 'commercial')")
    con.execute("CREATE TABLE encounter (csn VARCHAR, hospital_id VARCHAR, setting VARCHAR, discharge_ts TIMESTAMP, "
                "payer_id VARCHAR, hsp_account_id VARCHAR, status VARCHAR)")
    con.execute("INSERT INTO encounter VALUES ('c1', 'lakeshore', 'emergency', '2027-01-05 10:00', 'mcr', 'a1', "
                "'billed'), ('c2', 'oakfield', 'emergency', '2027-01-05 10:00', 'mcr', 'a2', 'billed'), "
                "('c3', 'lakeshore', 'emergency', '2026-12-20 10:00', 'mcr', 'a3', 'billed'), "
                "('c4', 'pinecrest', 'outpatient_surgery', '2027-02-01 10:00', 'bcbsnc', 'a4', 'billed')")
    con.execute("CREATE TABLE claim (claim_id VARCHAR, hsp_account_id VARCHAR, charge_ids JSON)")
    con.execute("INSERT INTO claim VALUES ('cl1', 'a1', NULL), ('cl2', 'a2', NULL)")
    imp = impact.refresh_item(con, "opps-340b-remedy-cy2027", NOW)
    assert imp["status"] == "computed" and imp["counts"] == {"encounters": 1, "accounts": 1, "claims": 1,
                                                             "encounters_90_days_before": 1}
    assert imp["ratio"] == 0.9804 and imp["hospitals_on_list"] == 2 and imp["hospitals_paid_under_opps"] == 3
    assert imp["hospitals_off_list"] == ["Oakfield"]


def test_a_persons_dates_hold_through_every_later_poll_and_proposals_wait(con):
    from dataclasses import replace

    rule = Candidate(item_id="t-rule", title="A rule", kind="final", published_on=dt.date(2026, 11, 2),
                     effective_on=dt.date(2027, 1, 1), url="https://x/t-rule", impact={"calc": "module_scope"})
    assert store.upsert_candidate(con, "fr-documents", rule, NOW) == "new"
    store.update_item(con, "t-rule", {"reviewed_by": "ana", "status": "confirmed"})
    store.add_event(con, "t-rule", NOW, "review", "ana", {"action": "confirm"})
    for moved in (dt.date(2027, 2, 1), dt.date(2027, 3, 1)):          # two changed polls
        assert store.upsert_candidate(con, "fr-documents", replace(rule, effective_on=moved), NOW) == "updated"
        item = store.list_items(con, ids=["t-rule"])[0]
        assert item["effective_on"] == dt.date(2027, 1, 1) and item["status"] == "needs_review"
        assert item["proposed"] == {"effective_on": moved.isoformat()}
    assert store.upsert_candidate(con, "fr-documents", replace(rule, effective_on=dt.date(2027, 3, 1)), NOW) \
        == "unchanged"                                                  # the same proposal again adds nothing
    fresh = Candidate(item_id="t-new", title="Another", kind="bulletin", published_on=dt.date(2026, 12, 1),
                      effective_on=dt.date(2027, 1, 1), impact={"calc": "module_scope"})
    store.upsert_candidate(con, "fr-documents", fresh, NOW)
    store.add_event(con, "t-new", NOW, "llm_read", "reader", {"proposed": {"effective_on": "2027-04-01"}})
    store.upsert_candidate(con, "fr-documents", replace(fresh, effective_on=dt.date(2027, 2, 1)), NOW)
    assert store.get_item(con, "t-new")["effective_on"] == dt.date(2027, 1, 1)   # waiting for review: held too


def test_impact_goes_stale_when_its_inputs_move_and_is_counted_outside_the_writer(con):
    from dataclasses import replace

    rule = Candidate(item_id="t-rule", title="A rule", kind="final", published_on=dt.date(2026, 11, 2),
                     effective_on=dt.date(2027, 1, 1), impact={"calc": "code_terminated",
                                                               "params": {"codes": ["G2211"]}})
    con.execute("CREATE TABLE pro_charge (charge_id VARCHAR, csn VARCHAR, dos DATE, code VARCHAR)")
    con.execute("INSERT INTO pro_charge VALUES ('k1', 'c1', DATE '2027-01-15', 'G2211')")
    store.upsert_candidate(con, "fr-documents", rule, NOW)
    assert store.get_item(con, "t-rule")["impact"]["stale"] is True                # new items start stale
    assert "t-rule" in impact.recount_stale(store.Access(con), NOW)
    assert store.get_item(con, "t-rule")["impact"]["counts"]["charges_after_end"] == 1
    store.upsert_candidate(con, "fr-documents", replace(rule, effective_on=dt.date(2027, 2, 1)), NOW)
    imp = store.get_item(con, "t-rule")["impact"]
    assert imp["stale"] is True and imp["counts"]["charges_after_end"] == 1       # marked in the write, not counted
    assert impact.recount_stale(store.Access(con), NOW) == ["t-rule"]
    assert store.get_item(con, "t-rule")["impact"]["counts"]["charges_after_end"] == 0
    assert store.stale_impact_ids(con) == []


# What people must never read: an agent's name, a snake_case key or table, a release or rule key, a case id, a call.
INTERNAL = re.compile(r"\b(?:P0|P1|E[1-4]|F1[a-c]?|U[12][ab]?|CW)\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"
                      r"|\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-[a-z]*\d[a-z0-9]*\b|\bc\d-[a-z]+\b|\w+\(\)")


def test_served_words_name_no_agents_tables_or_keys(con):
    _maternity_population(con)
    impact.refresh_all(con, NOW)
    rows = store.list_items(con)
    texts = [w["scope"] for w in readiness.windows(rows, NOW.date())]
    for r in rows:
        imp = r.get("impact") or {}
        texts += [r.get("title"), r.get("summary"), r.get("note"), imp.get("basis"), imp.get("note"),
                  (imp.get("forecast") or {}).get("basis")]
        texts += [x["basis"] for x in r.get("readiness_receipts") or []]
    texts += [e["evidence"] for e in SEED["items"] if e.get("evidence")]
    found = {t: INTERNAL.findall(t) for t in filter(None, texts) if INTERNAL.search(t)}
    assert found == {}
    assert not [t for t in filter(None, texts) if re.search(r"\b(bcbsnc|nc-medicaid-direct)\b", t)]   # payer keys
