"""Write the five reference encounters from their case modules (c1.py to c5.py).

    .venv/bin/python apps/coding/scenarios/author_cases.py          # all five
    .venv/bin/python apps/coding/scenarios/author_cases.py c1 c5    # some

Notes under templates/ are written by hand; this script writes case.json, transcripts/*.json, truth.json,
expected.json and simulation.json (the outside world's scripted responses), and fails if a quoted span isn't
verbatim in its note or transcript.
"""
from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from casekit import CASES, dump  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import simulation  # noqa: E402

MODULES = {"c1": "c1-medicine", "c2": "c2-emergency", "c3": "c3-surgery", "c4": "c4-clinic", "c5": "c5-births"}


def write(key: str) -> None:
    d = CASES / MODULES[key]
    shutil.copytree(Path(__file__).parent / "templates" / MODULES[key] / "notes", d / "notes", dirs_exist_ok=True)
    mod = importlib.import_module(key)
    out = mod.build()
    dump(d / "case.json", out["case"])
    for tid, doc in out["transcripts"].items():
        dump(d / "transcripts" / f"{tid}.json", doc)
    dump(d / "truth.json", out["truth"])
    dump(d / "expected.json", out["expected"])
    dump(d / "simulation.json", simulation.BUILDERS[key](out))
    print(f"wrote {d.relative_to(CASES.parent.parent)}")


def write_org() -> None:
    """providers.json and payers.json for F1c to load or map (the app's tables are F1c's)."""
    import org  # noqa: PLC0415
    note = ("Synthetic providers used by the five reference encounters. Names are invented. F1c owns the provider "
            "table; load these rows or map their prov_id values.")
    dump(CASES / "providers.json", {"note": note, "simulated": True, "hospitals": list(org.HOSPITALS.values()),
                                    "locations": [org.CLINIC], "providers": org.PROVIDERS})
    dump(CASES / "payers.json", {"note": "Payers the reference encounters use, with the pricing method each case "
                                         "assumes. F1c owns the payer table; percentages marked illustrative are "
                                         "placeholders.", "payers": list(org.PAYERS.values())})


def main(argv: list[str]) -> None:
    keys = [a for a in argv if a in MODULES] or list(MODULES)
    for k in keys:
        write(k)
    write_org()


if __name__ == "__main__":
    main(sys.argv[1:])
