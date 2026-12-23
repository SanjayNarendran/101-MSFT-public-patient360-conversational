"""CMS's Java grouper and the Python grouper: known cases and agreement on a claim set (F1c)."""

from __future__ import annotations

import random

import pytest

from ccc.drg import grouper, pygrouper

needs_py = pytest.mark.skipif(not pygrouper.exists("v44"), reason="grouper data not exported; run build/ref_drg.py")
needs_java = pytest.mark.skipif(not grouper.available(), reason="CMS Java grouper not built; run build/ref_drg.py")


def delivery(pdx: str, sdx: list[tuple[str, str]], px: list[str], date: str = "2026-12-09") -> dict:
    return {"age": 29, "sex": "F", "discharge_status": 1, "discharge_date": date, "los": 3,
            "pdx": {"code": pdx, "poa": "Y"}, "sdx": [{"code": c, "poa": p} for c, p in sdx], "px": px}


CASES = [
    # (name, claim, expected DRG)
    ("vaginal delivery", delivery("O7021", [("Z3A39", "Y"), ("Z370", "Y")], ["10E0XZZ"]), "807"),
    ("vaginal delivery with D62", delivery("O7021", [("D62", "N"), ("Z3A39", "Y"), ("Z370", "Y")], ["10E0XZZ"]),
     "806"),
    ("cesarean with O14.13", delivery("O621", [("O1413", "Y"), ("Z3A39", "Y"), ("Z370", "Y")], ["10D00Z1"]), "786"),
    ("cesarean with O14.14", delivery("O621", [("O1414", "Y"), ("Z3A39", "Y"), ("Z370", "Y")], ["10D00Z1"]), "788"),
    ("septicemia without G93.41", {"age": 67, "sex": "M", "discharge_status": 1, "discharge_date": "2026-11-20",
                                   "pdx": {"code": "A419", "poa": "Y"}, "sdx": [{"code": "N179", "poa": "Y"}]},
     "872"),
    ("septicemia with G93.41", {"age": 67, "sex": "M", "discharge_status": 1, "discharge_date": "2026-11-20",
                                "pdx": {"code": "A419", "poa": "Y"},
                                "sdx": [{"code": "N179", "poa": "Y"}, {"code": "G9341", "poa": "Y"}]}, "871"),
]


@needs_py
@pytest.mark.parametrize("name,claim,expected", CASES, ids=[c[0] for c in CASES])
def test_python_grouper_known_cases(name, claim, expected):
    assert pygrouper.group_py(claim)["drg"] == expected


@needs_java
@pytest.mark.parametrize("name,claim,expected", CASES, ids=[c[0] for c in CASES])
def test_cms_grouper_known_cases(name, claim, expected):
    r = grouper.group(claim, use_cache=False)
    assert r["drg"] == expected
    assert r["grouper"] == "cms_java" and r["version"] == "v44"


@needs_py
def test_python_grouper_flags():
    r = pygrouper.group_py(CASES[3][1])  # O14.14 on the delivery
    flags = {s["code"]: s["severity_final"] for s in r["sdx"]}
    assert flags["O1414"] == "NEITHER" and r["severity"] == "NON_CC"
    r = pygrouper.group_py(CASES[2][1])
    assert {s["code"]: s["severity_final"] for s in r["sdx"]}["O1413"] == "MCC"
    assert pygrouper.code_level("O14.14") == "NON_CC" and pygrouper.code_level("O14.13") == "MCC"


@needs_java
def test_cms_code_editor_runs():
    r = grouper.group(delivery("O800", [], ["10E0XZZ"]), use_cache=False)  # O80 has no fourth character
    assert r["drg"] == "999"
    assert "INVALID_CODE" in r["mce"]["edits"]


@needs_java
def test_versions_by_discharge_date():
    claim = dict(CASES[5][1])
    for date, version in [("2026-01-15", "v43"), ("2026-05-15", "v43.1"), ("2026-11-20", "v44")]:
        r = grouper.group(dict(claim, discharge_date=date), use_cache=False)
        assert (r["version"], r["drg"]) == (version, "871")
    r = grouper.group(dict(claim, discharge_date="2027-04-15"), use_cache=False)
    assert r["requested_version"] == "v44.1" and r["version"] == "v44"


def claim_set(n: int, seed: int = 20261214) -> list[dict]:
    """Claims built from each MDC's diagnoses, CC/MCC codes and O.R. and non-O.R. procedures."""
    d = pygrouper.load("v44")
    by_mdc: dict[int, list[str]] = {}
    for code, info in d.dx.items():
        by_mdc.setdefault(info[0], []).append(code)
    for codes in by_mdc.values():
        codes.sort()
    ccmcc = sorted(c for c, i in d.dx.items() if i[1] in ("CC", "MCC"))
    or_px = sorted(c for c, i in d.px.items() if len(c) == 7 and ("d468" in i[0] or "d477" in i[0]))
    non_or = sorted(c for c, i in d.px.items() if len(c) == 7 and "nonor" in i[0] and len(i[0]) > 1)
    rng = random.Random(seed)
    focus = [1, 4, 5, 6, 8, 11, 14, 15, 18]
    out = []
    for i in range(n):
        mdc = focus[i % len(focus)] if i % 3 else rng.choice(sorted(by_mdc))
        pool = by_mdc.get(mdc) or by_mdc[18]
        out.append({"age": rng.randint(0, 95), "sex": rng.choice("FM"),
                    "discharge_status": rng.choice([1, 1, 1, 2, 3, 6, 7, 20, 62]), "discharge_date": "2026-11-15",
                    "pdx": {"code": rng.choice(pool), "poa": "Y"},
                    "sdx": [{"code": rng.choice(ccmcc if rng.random() < .5 else pool), "poa": rng.choice("YYYNNUW")}
                            for _ in range(rng.randint(0, 6))],
                    "px": [rng.choice(or_px) for _ in range(rng.choice([0, 0, 1, 2]))]
                    + [rng.choice(non_or) for _ in range(rng.choice([0, 1]))]})
    return out


@needs_py
@needs_java
def test_python_and_cms_groupers_agree():
    claims = claim_set(1200) + [c for _, c, _ in CASES]
    java = grouper.group(claims, "v44", use_cache=False)
    py = pygrouper.group_py(claims, "v44")
    fields = ("drg", "mdc", "severity", "return_code", "base_drg", "med_surg")
    diffs = [(c, {f: (a[f], b[f]) for f in fields if a[f] != b[f]}) for c, a, b in zip(claims, java, py)
             if any(a[f] != b[f] for f in fields) or a["initial"]["drg"] != b["initial"]["drg"]
             or [s["severity_final"] for s in a["sdx"]] != [s["severity_final"] for s in b["sdx"]]]
    assert diffs == []
    assert len({r["mdc"] for r in java}) >= 20
