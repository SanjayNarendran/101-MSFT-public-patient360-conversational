"""Write the frozen challenge set to data/challenge/ (Simulated).

    .venv/bin/python apps/coding/scenarios/author_challenge.py            write cases and the manifest
    .venv/bin/python apps/coding/scenarios/author_challenge.py --check    rebuild in memory and compare

The templates are dated 14 December 2026. FROZEN.md records the SHA-256 of every locally generated file.
tests/test_cases_challenge.py checks the manifest and reproduces the files from the same inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ch_births  # noqa: E402
import ch_inpatient  # noqa: E402
import ch_outpatient  # noqa: E402
from casekit import AUTHORING  # noqa: E402
from challenge_kit import (CHALLENGE, REGISTRY, TEMPLATES, build, claims_for, prune_cache,  # noqa: E402
                           run_grouper)

FROZEN_ON = "2026-12-14"
EXTRA_REFS = AUTHORING / "extra_refs.json"


def define_all() -> None:
    if REGISTRY:
        return
    ch_inpatient.define()
    ch_births.define()
    ch_outpatient.define()


def render() -> dict[str, str]:
    """Every file of the set, path relative to data/challenge -> text."""
    define_all()
    claims: dict[str, dict] = {}
    for c in REGISTRY:
        claims.update(claims_for(c))
    groups = run_grouper(claims)
    cases = [build(c, groups) for c in REGISTRY]
    files: dict[str, str] = {}
    for case in cases:
        files[f"cases/{case['case_id']}.json"] = json.dumps(case, indent=1, ensure_ascii=False) + "\n"
    templates = []
    for t in TEMPLATES.values():
        ids = [c["case_id"] for c in cases if c["template_id"] == t["template_id"]]
        templates.append({**t, "case_ids": ids})
    files["templates.json"] = json.dumps({"frozen_on": FROZEN_ON, "simulated": True, "templates": templates},
                                         indent=1, ensure_ascii=False) + "\n"
    index = [{"case_id": c["case_id"], "template_id": c["template_id"], "variant": c["variant"],
              "held_out": c["held_out"], "module": c["module"], "setting": c["setting"], "clean": c["clean"],
              "fiscal_year": c["fiscal_year"], "discharge_date": c["discharge_date"], "features": c["features"],
              "title": c["title"], "finding_types": sorted({f["type"] for f in c["expected"]["findings"]}),
              "queries": len(c["expected"]["queries"])} for c in cases]
    files["index.json"] = json.dumps({"frozen_on": FROZEN_ON, "simulated": True, "cases": index}, indent=1,
                                     ensure_ascii=False) + "\n"
    files["README.md"] = readme(cases, templates)
    files["FROZEN.md"] = frozen(files)
    return files


def readme(cases: list[dict], templates: list[dict]) -> str:
    n = len(cases)
    clean = sum(c["clean"] for c in cases)
    held_t = sum(t["held_out"] for t in templates)
    held_c = sum(c["held_out"] for c in cases)
    feats = Counter(f for c in cases for f in c["features"])
    mods = Counter(c["module"] for c in cases)
    lines = [
        "# Frozen challenge set (Simulated)", "",
        f"{n} compact synthetic cases for the accuracy lab, written and frozen on 14 December 2026 before the "
        "engines were built. Every patient, note and transcript is made up. Each case carries the evidence an engine "
        "gets (structured rows, note excerpts, sometimes transcript turns), the clinical truth, what the "
        "documentation supports, the codes as coded, and the expected findings, queries and DRGs. A condition that is "
        "present but undocumented counts as a correct query, never as a correct code.", "",
        f"- {len(templates)} templates, {held_t} of them held out ({held_t / len(templates):.0%}, {held_c} cases). "
        "Engines and prompts must not be tuned on held-out templates.",
        f"- {clean} clean charts whose codes already match the documentation ({clean / n:.0%}).",
        "- Modules: " + ", ".join(f"{k} {v}" for k, v in sorted(mods.items())) + ".",
        "- Features: " + ", ".join(f"{k} {v}" for k, v in sorted(feats.items())) + ".", "",
        "Layout: `cases/ch-NNN.json` (one case each, schema in `../cases/schema/challenge-case.schema.json`), "
        "`templates.json`, `index.json`, and `FROZEN.md` with the SHA-256 of every file. CSNs are 98000000NN.", "",
        "DRGs were grouped with CMS's MS-DRG v44 grouper (v43 for discharges before 1 October 2026) and priced with "
        "each payer's method from the system profile: NC Medicaid weights times the hospital's NC base rate, the "
        "Medicare operating rate for Medicare and Medicare Advantage, and illustrative contract percentages for "
        "commercial plans. Findings use the field names of SPEC 5.2.", "",
        "Rebuild and check: `.venv/bin/python apps/coding/scenarios/author_challenge.py --check`. Never "
        "edit a frozen case; a changed set gets a new date and a new manifest.", "",
    ]
    return "\n".join(lines)


def frozen(files: dict[str, str]) -> str:
    rows = sorted((p, hashlib.sha256(t.encode("utf-8")).hexdigest()) for p, t in files.items() if p != "FROZEN.md")
    out = ["# FROZEN", "", f"Frozen on: {FROZEN_ON}", "",
           "The challenge set below was generated locally from the dated scenarios. The SHA-256 of every file "
           "is listed so the set can't change silently; tests/test_cases_challenge.py recomputes them.", "",
           "| File | SHA-256 |", "| --- | --- |"]
    out += [f"| {p} | {h} |" for p, h in rows]
    return "\n".join(out) + "\n"


def extra_refs() -> dict:
    """DRGs and CPT codes the set prices, for extract_reference.py."""
    define_all()
    drgs, cpts = set(), set()
    cache = json.loads((AUTHORING / "grouper_challenge.json").read_text())
    for v in cache.values():
        drgs.add(v["drg"])
    for c in REGISTRY:
        for line in (c.billed_pro or []) + (c.exp_pro or []):
            cpts.add(line["code"])
    return {"drgs": sorted(drgs), "pfs_codes": sorted(cpts)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="rebuild in memory and compare with the committed files")
    ap.add_argument("--refs", action="store_true", help="write extra_refs.json (DRGs and CPT codes to extract)")
    a = ap.parse_args()
    AUTHORING.mkdir(parents=True, exist_ok=True)
    if a.refs:
        define_all()
        claims: dict[str, dict] = {}
        for c in REGISTRY:
            claims.update(claims_for(c))
        run_grouper(claims)
        EXTRA_REFS.write_text(json.dumps(extra_refs(), indent=1) + "\n")
        print("wrote", EXTRA_REFS)
        return
    files = render()
    if a.check:
        bad = []
        for p, t in files.items():
            f = CHALLENGE / p
            if not f.exists() or f.read_text(encoding="utf-8") != t:
                bad.append(p)
        extra = [str(f.relative_to(CHALLENGE)) for f in CHALLENGE.rglob("*") if f.is_file()
                 and str(f.relative_to(CHALLENGE)) not in files]
        if bad or extra:
            print("differs:", bad[:20], "extra:", extra[:20])
            sys.exit(1)
        print(f"challenge set matches ({len(files)} files)")
        return
    for p, t in files.items():
        f = CHALLENGE / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t, encoding="utf-8")
    keys: set[str] = set()
    for c in REGISTRY:
        keys |= set(claims_for(c))
    dropped = prune_cache(keys)
    print(f"wrote {len(files)} files to {CHALLENGE}" + (f"; dropped {dropped} unused groupings" if dropped else ""))


if __name__ == "__main__":
    main()
