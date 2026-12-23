"""Facility and professional pricing (F1c)."""

from __future__ import annotations

import os

import pytest

from ccc.drg import testing

pytestmark = pytest.mark.skipif(not testing.reference_ready(),
                                reason="pricing reference files not downloaded; run build/ref_drg.py")


@pytest.fixture(scope="module", autouse=True)
def ref_db():
    path = testing.build_test_db()
    saved = os.environ.get("CCC_DB")
    os.environ["CCC_DB"] = str(path)
    yield path
    if saved is None:
        os.environ.pop("CCC_DB", None)
    else:
        os.environ["CCC_DB"] = saved


def test_nc_medicaid_delivery_at_demo_hospital():
    from ccc import db
    from ccc.drg import pricing

    r = pricing.price({"hospital_id": "lakeshore", "discharge_date": "2026-12-09", "drg": "807"}, "nc-amerihealth")
    base = db.scalar("SELECT base_rate FROM ref_nc_base_rate WHERE version_id = 'nc-medicaid-base-2026-07' "
                     "AND ccn = '340053' ORDER BY base_rate DESC LIMIT 1")
    assert base == 11623.10 and r["base"] == base
    assert r["weight"] == 0.7119  # NC Medicaid's own v44 weight for DRG 807
    assert r["amount"] == round(11623.10 * 0.7119, 2)
    assert r["method"] == "nc_medicaid_drg" and r["basis"] == "nc_medicaid" and not r["illustrative"]
    assert r["versions"]["pricing_nc_medicaid_weights"]["version_id"] == "nc-medicaid-drg-v44"


def test_nc_medicaid_cesarean_steps_follow_nc_weights():
    from ccc.drg import pricing

    acct = {"ccn": "340141", "state": "NC", "discharge_date": "2026-12-09"}
    amounts = {d: pricing.price(dict(acct, drg=d), "nc-medicaid-direct")["amount"] for d in ("786", "787", "788")}
    assert amounts["786"] > amounts["787"] > amounts["788"]
    assert amounts["788"] == round(10693.31 * 0.9692, 2)


def test_nc_medicaid_after_the_v44_weights_end_says_so():
    from ccc.drg import pricing

    r = pricing.price({"hospital_id": "lakeshore", "discharge_date": "2027-05-04", "drg": "807"},
                      "nc-medicaid-direct")
    assert r["weight"] == 0.7119 and r["versions"]["pricing_nc_medicaid_weights"]["version_id"] == "nc-medicaid-drg-v44"
    assert any("No pricing_nc_medicaid_weights version is valid on 2027-05-04" in n for n in r["notes"])


def test_nc_medicaid_groups_codes_when_no_drg_given():
    from ccc.drg import pricing

    acct = {"ccn": "340141", "state": "NC", "discharge_date": "2026-12-09", "age": 27, "sex": "F",
            "pdx": {"code": "O621", "poa": "N"},
            "sdx": [{"code": "O1414", "poa": "Y"}, {"code": "O721", "poa": "N"}, {"code": "Z370", "poa": "Y"}],
            "px": ["10D00Z1"]}
    r = pricing.price(acct, "nc-amerihealth")
    assert r["drg"] == "787"  # O72.1 postpartum hemorrhage is a CC; O14.14 is neither
    assert r["grouped"]["mdc"] == "14"


def test_medicare_reproduce_vs_reprice_in_the_deployment_gap():
    from ccc.drg import pricing

    acct = {"hospital_id": "pinecrest", "discharge_date": "2026-10-05", "drg": "807"}
    then = pricing.price(acct, "medicare", {"mode": "reproduce"})
    now = pricing.price(acct, "medicare", {"mode": "reprice"})
    assert (then["weight"], now["weight"]) == (0.6802, 0.6805)
    assert then["versions"]["msdrg_weights"]["version_id"] == "CMS-1849-FR"
    assert now["versions"]["pricing_ipps"]["version_id"] == "ipps-fy2027-cn"
    assert now["amount"] == round(now["base"] * 0.6805, 2)
    # Correction-notice base: labor 4,245.76 x wage index 0.9765 + nonlabor 2,602.24 (wage index at or below 1).
    assert now["base"] == round(4245.76 * 0.9765 + 2602.24, 2)
    assert any("left out" in n for n in now["notes"])


@pytest.mark.parametrize("hid,drg,fr,cn", [("pinecrest", "807", 4589.64, 4592.16),
                                          ("lakeshore", "274", 22482.64, 22460.10)])
def test_a_pinned_release_keeps_weights_and_rates_together(hid, drg, fr, cn):
    from ccc.drg import pricing

    acct = {"hospital_id": hid, "discharge_date": "2026-10-05", "drg": drg}
    for rid, amount, weights, wage in (("ipps-fy2027-fr", fr, "CMS-1849-FR", 0.9761),
                                       ("ipps-fy2027-cn", cn, "CMS-1849-CN", 0.9765)):
        ways = [{"release": rid}, {"release": dict(pricing.RELEASES[rid])},
                {"versions": {"msdrg_weights": weights}}, {"versions": {"pricing_ipps": rid}}]
        for ctx in ways:
            r = pricing.price(acct, "medicare", ctx)
            assert (r["amount"], r["release"], r["wage_index"]) == (amount, rid, wage), ctx
            assert r["versions"]["msdrg_weights"]["version_id"] == weights and not r["mixed_release"]
    then = pricing.price(acct, "medicare", {"mode": "reproduce", "as_of": "2026-10-05T12:00:00"})
    assert (then["amount"], then["release"]) == (fr, "ipps-fy2027-fr")
    mixed = pricing.price(acct, "medicare", {"versions": {"msdrg_weights": "CMS-1849-FR",
                                                          "pricing_ipps": "ipps-fy2027-cn"}})
    assert mixed["mixed_release"] and mixed["release"] is None and mixed["amount"] not in (fr, cn)
    assert any(n.startswith("Mixed release") for n in mixed["notes"])
    commercial = pricing.price(acct, "bcbsnc", {"release": "ipps-fy2027-fr"})
    assert commercial["amount"] == round(fr * 2.10, 2) and commercial["release"] == "ipps-fy2027-fr"
    with pytest.raises(LookupError, match="Unknown IPPS release"):
        pricing.price(acct, "medicare", {"release": "ipps-fy2027-xx"})


def test_medicare_fy2026_uses_fy2026_rates():
    from ccc.drg import pricing

    r = pricing.price({"hospital_id": "lakeshore", "discharge_date": "2026-03-10", "drg": "807"}, "medicare")
    assert r["weight"] == 0.6742
    assert r["versions"]["pricing_ipps"]["version_id"] == "ipps-fy2026"
    assert r["base"] == round(4186.62 * r["wage_index"] + 2565.99, 2)


def test_commercial_and_sc_medicaid_are_labeled():
    from ccc.drg import pricing

    c = pricing.price({"hospital_id": "oakfield", "discharge_date": "2026-11-02", "drg": "871"}, "bcbsnc")
    m = pricing.price({"hospital_id": "oakfield", "discharge_date": "2026-11-02", "drg": "871"}, "medicare")
    assert c["illustrative"] and c["amount"] == round(m["amount"] * c["pct"], 2)
    s = pricing.price({"ccn": "420089", "state": "SC", "discharge_date": "2026-11-02", "drg": "807"}, "sc-medicaid")
    assert s["placeholder"] and s["method"] == "aprdrg_placeholder"
    with pytest.raises(ValueError):
        pricing.price({"ccn": "420089", "state": "SC", "discharge_date": "2026-11-02", "drg": "807"},
                      "nc-medicaid-direct")


def test_professional_conversion_factors_and_2027_codes():
    from ccc.drg import pricing

    r26 = pricing.price_professional({"code": "59510", "dos": "2026-12-09", "state": "NC"}, "medicare")
    assert r26["cf"] == 33.4009
    r27 = pricing.price_professional({"code": "59502", "dos": "2027-01-02", "state": "NC"}, "medicare")
    assert r27["cf"] == 33.4002 and r27["rvus"]["work"] == 13.80
    with pytest.raises(KeyError):
        pricing.price_professional({"code": "59502", "dos": "2026-12-09", "state": "NC"}, "medicare")
    labor = pricing.price_professional({"code": "59081", "dos": "2027-01-02", "state": "NC"}, "medicare")
    g = labor["gpci"]
    expected = round((5.18 * g["work"] + 1.05 * g["pe"] + 1.60 * g["mp"]) * r27["cf"], 2)
    assert labor["amount"] == expected
    assert "American Medical Association" in labor["copyright"]


def test_rvu_table_holds_numbers_only():
    from ccc import db

    cols = [r["column_name"] for r in db.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'ref_pfs_rvu'")]
    assert not any("desc" in c for c in cols)


@pytest.mark.parametrize("drg,payer,words", [("999", "medicare", "ungroupable"), ("998", "nc-cch", "invalid"),
                                             ("990", "medicare", "isn't in the CMS-1849-CN weights"),
                                             ("885", "nc-cch", "no NC Medicaid weight")])
def test_unpriceable_drgs_raise_lookup_errors(drg, payer, words):
    from ccc.drg import pricing

    with pytest.raises(LookupError) as e:
        pricing.price({"hospital_id": "pinecrest", "discharge_date": "2026-11-20", "drg": drg}, payer)
    assert words in str(e.value) and not str(e.value).startswith("'")


def test_2025_professional_claims_price_on_their_own_year():
    from ccc.drg import pricing

    r = pricing.price_professional({"code": "99213", "dos": "2025-11-15"}, "medicare")
    assert r["versions"]["pricing_pfs"]["version_id"] == "pfs-cy2025" and r["cf"] == 32.3465
    g, v = r["gpci"], r["rvus"]
    assert r["amount"] == round((v["work"] * g["work"] + v["pe"] * g["pe"] + v["mp"] * g["mp"]) * 32.3465, 2)


SURGERY = {"66984": "J1", "49505": "J1", "47562": "J1", "29870": "J1", "45378": "T", "45380": "T", "43239": "T"}


def test_outpatient_surgery_codes_have_fee_schedule_and_opps_rows():
    from ccc import db

    for code, si in SURGERY.items():
        assert db.scalar("SELECT count(DISTINCT version_id) FROM ref_pfs_rvu WHERE code = ? AND modifier = ''",
                         [code]) == 3, code
        sis = db.rows("SELECT version_id, si, apc, rate FROM ref_opps_hcpcs WHERE code = ? ORDER BY version_id", [code])
        assert [r["version_id"] for r in sis] == ["opps-cy2025", "opps-cy2026", "opps-cy2027"], code
        assert {r["si"] for r in sis} == {si} and all(r["apc"] and r["rate"] > 0 for r in sis), code
    cols = [r["column_name"] for r in db.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'ref_opps_hcpcs'")]
    assert not any("desc" in c for c in cols)


def _factor(ccn: str, fy: str, remedy: float = 1.0) -> float:
    """Wage adjustment (60 percent labor share) times the 340B remedy offset ratio for hospitals on Addendum R."""
    from ccc import db

    w = db.scalar("SELECT wage_index FROM ref_wage_index WHERE version_id = ? AND ccn = ?", [fy, ccn])
    return (0.6 * w + 0.4) * remedy


def test_opps_conversion_factors_are_the_rules():
    from ccc import db

    cf = {r["version_id"]: r for r in db.rows("SELECT * FROM ref_opps_cf")}
    assert {k: v["cf"] for k, v in cf.items()} == {"opps-cy2025": 89.169, "opps-cy2026": 91.415,
                                                    "opps-cy2027": 99.970}
    assert "we are using a conversion factor of $99.970" in cf["opps-cy2027"]["note"]
    assert "budget neutrality adjustment of 1.075 for the final 340B-drug payment adjustment" in cf["opps-cy2027"]["note"]
    listed = {(r["version_id"], r["ccn"]): r["ratio"] for r in db.rows(
        "SELECT version_id, ccn, ratio FROM ref_opps_remedy WHERE ccn IN ('340171', '340190', '340195')")}
    assert listed == {("opps-cy2026", "340171"): 0.9951, ("opps-cy2027", "340171"): 0.9804}


def test_outpatient_surgery_pays_its_comprehensive_apc():
    from ccc.drg import pricing

    claim = {"hospital_id": "oakfield", "dos": "2026-11-03",
             "lines": [{"code": "66984"}, {"code": "93005"}, {"code": "G0463"}, {"code": "99213"}]}
    r = pricing.price_outpatient(claim, "medicare")
    assert r["payment"] == "comprehensive" and r["primary"]["apc"] == "5491"
    assert r["amount"] == round(2357.81 * _factor("340171", "ipps-fy2026", 0.9951), 2) and r["remedy_ratio"] == 0.9951
    status = {ln["code"]: ln["status"] for ln in r["lines"]}
    assert status == {"66984": "paid", "93005": "packaged", "G0463": "packaged", "99213": "not_paid"}
    r27 = pricing.price_outpatient({**claim, "dos": "2027-02-03"}, "medicare")
    assert r27["versions"]["pricing_opps"]["version_id"] == "opps-cy2027"
    assert r27["amount"] == round(2618.67 * _factor("340171", "ipps-fy2027-cn", 0.9804), 2)
    unlisted = pricing.price_outpatient({"lines": claim["lines"], "ccn": "340190", "state": "NC", "dos": "2027-02-03"}, "medicare")
    assert unlisted["remedy_ratio"] is None
    assert unlisted["amount"] == round(2618.67 * _factor("340190", "ipps-fy2027-cn"), 2)
    c = pricing.price_outpatient(claim, "bcbsnc")
    assert c["illustrative"] and c["amount"] == round(r["amount"] * 2.50, 2)


def test_endoscopies_take_the_multiple_procedure_discount():
    from ccc.drg import pricing

    r = pricing.price_outpatient({"hospital_id": "pinecrest", "dos": "2026-06-10",
                                  "lines": [{"code": "43239"}, {"code": "45380"}]}, "medicare")
    f = _factor("340014", "ipps-fy2026", 0.9951)
    paid = {ln["code"]: (ln["status"], ln["paid"]) for ln in r["lines"]}
    assert paid == {"45380": ("paid", round(1222.56 * f, 2)), "43239": ("discounted", round(926.63 * 0.5 * f, 2))}


def test_observation_with_an_emergency_visit():
    from ccc.drg import pricing

    lines = [{"code": "99285"}, {"code": "G0378", "units": 30}, {"code": "71045"}, {"code": "93005"}]
    f = _factor("340053", "ipps-fy2026", 0.9951)
    obs = pricing.price_outpatient({"hospital_id": "lakeshore", "dos": "2026-12-02", "lines": lines}, "medicare")
    assert obs["payment"] == "observation" and obs["primary"]["apc"] == "8011"
    assert obs["amount"] == round(2672.15 * f, 2)
    short = [{"code": "99285"}, {"code": "G0378", "units": 5}, {"code": "71045"}, {"code": "93005"}]
    ed = pricing.price_outpatient({"hospital_id": "lakeshore", "dos": "2026-12-02", "lines": short}, "medicare")
    paid = {ln["code"]: ln["status"] for ln in ed["lines"]}
    assert ed["payment"] == "separate" and paid == {"99285": "paid", "G0378": "packaged", "71045": "paid",
                                                     "93005": "packaged"}
    assert ed["amount"] == round(608.43 * f, 2) + round(88.91 * f, 2)


def test_outpatient_claims_outside_the_loaded_rows():
    from ccc.drg import pricing

    r = pricing.price_outpatient({"hospital_id": "pinecrest", "dos": "2026-06-10", "lines": [{"code": "27447"}]},
                                 "medicare")
    assert r["amount"] == 0 and r["lines"][0]["status"] == "not_found"
    with pytest.raises(LookupError):
        pricing.price_outpatient({"hospital_id": "pinecrest", "dos": "2024-06-10", "lines": [{"code": "66984"}]},
                                 "medicare")
    sc = pricing.price_outpatient({"ccn": "420089", "state": "SC", "dos": "2025-11-01", "lines": [{"code": "47562"}]},
                                  "medicare")
    assert any("FY2025 wage index isn't loaded" in n for n in sc["notes"]) and sc["remedy_ratio"] is None
    for fn, claim in ((pricing.price_outpatient, {"dos": "2026-05-01", "lines": [{"code": "99284"}]}),
                      (pricing.price, {"discharge_date": "2026-05-01", "drg": "871"})):
        with pytest.raises(LookupError, match="critical access hospital"):
            fn({"ccn": "341307", "state": "NC", **claim}, "medicare")
