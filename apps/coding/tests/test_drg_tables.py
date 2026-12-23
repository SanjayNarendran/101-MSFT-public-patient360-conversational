"""MS-DRG weights, versions and CC/MCC tables loaded from CMS's files (F1c)."""

from __future__ import annotations

import pytest

from ccc.drg import testing

pytestmark = pytest.mark.skipif(not testing.reference_ready(),
                                reason="DRG reference files not downloaded; run build/ref_drg.py")


@pytest.fixture(scope="module")
def con(request):
    import os

    from ccc import db

    path = testing.build_test_db()
    saved = os.environ.get("CCC_DB")
    os.environ["CCC_DB"] = str(path)
    c = db.connect(read_only=True, path=path)
    yield c
    c.close()
    if saved is None:
        os.environ.pop("CCC_DB", None)
    else:
        os.environ["CCC_DB"] = saved


def weight(con, version_id: str, drg: str) -> float:
    return con.execute("SELECT weight_capped FROM ref_drg WHERE version_id = ? AND drg = ?",
                       [version_id, drg]).fetchone()[0]


def test_fy2027_final_rule_vs_correction_notice(con):
    assert weight(con, "CMS-1849-FR", "807") == 0.6802
    assert weight(con, "CMS-1849-CN", "807") == 0.6805
    changed = con.execute("""
        SELECT count(*) FROM ref_drg f JOIN ref_drg c USING (drg)
        WHERE f.version_id = 'CMS-1849-FR' AND c.version_id = 'CMS-1849-CN' AND c.weight_capped IS NOT NULL
          AND f.weight_capped <> c.weight_capped""").fetchone()[0]
    paid = con.execute("SELECT count(*) FROM ref_drg WHERE version_id = 'CMS-1849-CN' AND weight_capped IS NOT NULL"
                       ).fetchone()[0]
    assert (changed, paid) == (683, 766)


@pytest.mark.parametrize("drg,fy2026,fy2027", [
    ("805", 1.0792, 1.1273), ("806", 0.7540, 0.7892), ("807", 0.6742, 0.6805),
    ("786", 1.6495, 1.6377), ("787", 1.1168, 1.0862), ("788", 0.9588, 0.9125),
])
def test_delivery_weights_fy2026_vs_fy2027(con, drg, fy2026, fy2027):
    assert weight(con, "CMS-1833-FR", drg) == fy2026
    assert weight(con, "CMS-1849-CN", drg) == fy2027


def test_weights_keep_both_columns(con):
    rows = con.execute("SELECT count(*) FROM ref_drg WHERE version_id = 'CMS-1849-CN' AND weight <> weight_capped"
                       ).fetchone()[0]
    assert rows > 0  # the 10 percent cap changes some weights; both columns are kept


def test_reproduce_uses_final_rule_until_local_deployment(con):
    from ccc import rules

    before = rules.select_version("msdrg_weights", "2026-10-05", mode="reproduce", con=con)
    after = rules.select_version("msdrg_weights", "2026-10-12", mode="reproduce", con=con)
    reprice = rules.select_version("msdrg_weights", "2026-10-05", mode="reprice", con=con)
    assert (before["version_id"], after["version_id"], reprice["version_id"]) == (
        "CMS-1849-FR", "CMS-1849-CN", "CMS-1849-CN")
    assert str(before["superseded_at"])[:10] == "2026-09-29"
    assert str(after["local"]["deployed_on"]) == "2026-10-09"


def test_fy2026_has_no_correction_notice(con):
    from ccc import rules

    v = rules.select_version("msdrg_weights", "2026-03-01", mode="reprice", con=con)
    assert v["version_id"] == "CMS-1833-FR"
    assert "No correction notice" in v["notes"]


def test_grouper_versions_by_discharge_date(con):
    from ccc import rules
    from ccc.drg import version_for_discharge

    for d, vid in [("2025-12-01", "msdrg-v43"), ("2026-05-01", "msdrg-v43.1"), ("2026-11-01", "msdrg-v44"),
                   ("2027-05-01", "msdrg-v44.1")]:
        assert rules.select_version("msdrg", d, mode="reprice", con=con)["version_id"] == vid
        assert "msdrg-" + version_for_discharge(d) == vid


@pytest.mark.parametrize("code,level", [("O1413", "MCC"), ("D62", "CC"), ("G9341", "MCC"), ("N179", "CC")])
def test_cc_mcc_levels_v44(con, code, level):
    got = con.execute("SELECT level FROM ref_ccmcc WHERE version_id = 'ccmcc-v44' AND code = ?", [code]).fetchone()
    assert got and got[0] == level


def test_o1414_is_neither_cc_nor_mcc_v44(con):
    assert con.execute("SELECT count(*) FROM ref_ccmcc WHERE version_id = 'ccmcc-v44' AND code = 'O1414'"
                       ).fetchone()[0] == 0


def test_cc_exclusion_by_principal_diagnosis(con):
    # Severe sepsis (R65.20) is an MCC but not with sepsis (A41.9) as the principal diagnosis.
    hit = con.execute("""
        SELECT count(*) FROM ref_cc_exclusion e JOIN ref_cc_exclusion_pdx p USING (version_id, collection)
        WHERE e.version_id = 'ccmcc-v44' AND e.code = 'R6520' AND p.pdx = 'A419'""").fetchone()[0]
    assert hit == 1


def test_tables_6i_6j_match_cms_grouper_data(con):
    from ccc.drg import pygrouper

    if not pygrouper.exists("v44"):
        pytest.skip("grouper export not built")
    d = pygrouper.load("v44")
    levels = dict(con.execute("SELECT code, level FROM ref_ccmcc WHERE version_id = 'ccmcc-v44'").fetchall())
    mismatches = [c for c, info in d.dx.items() if levels.get(c, "NCC") != info[1]]
    assert mismatches == []
