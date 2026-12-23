"""Build step: the health system profile, its hospitals' public figures, payers, providers and payer policies.

    .venv/bin/python apps/coding/build/ref_profile.py              # refresh public figures, then load
    .venv/bin/python apps/coding/build/ref_profile.py --offline    # load from the files already downloaded
    .venv/bin/python apps/coding/build/ref_profile.py --system other-health   # another profile in data/profiles/

1. Builds the fictional Contoso profile or reads a supplied data/profiles/<system>.json.
2. Only for a supplied profile, refreshes each hospital's public figures from CMS (Hospital General Information, Maternal Health by hospital,
   state and nation, Birthing-Friendly geocoded addresses, Medicare inpatient discharges by DRG, the IPPS impact
   files), the NC State Center for Health Statistics births page when it answers, and the US Census geocoder for
   hospitals without coordinates; writes the JSON back when something changed.
3. Loads hospital, payer, payer_base_rate and provider (synthetic names), registers the payer policies as
   payer_policy rules, records the profile's version and the local deployments (CMS-1849-CN on 9 October 2026).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from ccc import db, paths  # noqa: E402
from ccc.profile import load as L  # noqa: E402
from ccc.profile import public  # noqa: E402


def contoso() -> dict:
    """The scenario campuses use public pricing benchmarks, never a real hospital's identity or results."""
    from ccc.profile.payer_list import PAYERS
    from ccc.synth.population_volumes import family_of
    from scenarios.org import HOSPITALS

    def simulated(value):
        return {"value": value, "source": "Contoso scenario (Simulated)", "as_of": "2026-12-14"}

    hospitals = []
    for key, beds, births, latitude, longitude in [
        ("pinecrest", 420, 2200, 36.10, -80.25),
        ("lakeshore", 360, 1800, 35.23, -80.84),
        ("oakfield", 160, 650, 35.12, -80.72),
    ]:
        mix = {code: 10 + (int(code) * beds // 100) % 35 for code in family_of()}
        hospitals.append({
            **HOSPITALS[key], "region": "nc", "beds": beds, "lat": latitude, "lon": longitude,
            "services": {"emergency": True, "labor_delivery": True, "nicu": simulated("III")},
            "public": {"births_2024": simulated(births), "deliveries_2025": simulated(births),
                       "medicare_ipps_cases_fy2025": simulated(beds * 10),
                       "medicare_inpatient_2024": simulated({"drgs": mix})},
        })
    return {
        "schema": "ccc-profile/1", "system_id": paths.DEFAULT_SYSTEM, "name": "Contoso Health",
        "short": "Contoso", "states": ["NC"], "timezone": paths.TIMEZONE,
        "about": "Simulated hospitals and volumes. CCNs select benchmark rates only.",
        "regions": [{"id": "nc", "name": "North Carolina", "state": "NC"}],
        "valid_from": "2025-10-01", "refreshed": "2026-12-14", "public": {},
        "hospitals": hospitals, "payers": PAYERS,
        "deployments": [{"version_id": version, "deployed_on": "2026-10-09", "notes": "Simulated rollout"}
                        for version in ("CMS-1849-CN", "ipps-fy2027-cn")],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Health system profile, payers, providers and payer policies.")
    ap.add_argument("--offline", action="store_true", help="don't download; use files already in data/reference")
    ap.add_argument("--system", default=None, help="profile id in data/profiles (default: CCC_SYSTEM or contoso-health)")
    ap.add_argument("--no-refresh", action="store_true", help="load the profile JSON as it is")
    args, _ = ap.parse_known_args(sys.argv[1:] if argv is None else argv)
    t0 = time.perf_counter()
    path = paths.profile_path(args.system)
    if path.stem == paths.DEFAULT_SYSTEM:
        L.write(contoso(), path)
    profile = L.read(path=path)
    before = json.dumps(profile, sort_keys=True)
    if not args.no_refresh and path.stem != paths.DEFAULT_SYSTEM:
        profile, notes = public.refresh(profile, offline=args.offline)
        for n in notes:
            print(f"  note: {n}", flush=True)
        if json.dumps(profile, sort_keys=True) != before:
            L.write(profile, path)
            print(f"ref_profile: {path.name} updated", flush=True)
    db.apply_schemas()
    with db.connect() as con:
        counts = L.load(profile, con)
    print(f"ref_profile: {profile['name']}: " + ", ".join(f"{k} {v}" for k, v in counts.items()), flush=True)
    for h in profile["hospitals"]:
        pub = h.get("public") or {}

        def v(key):
            x = pub.get(key)
            return x.get("value") if isinstance(x, dict) else None

        print(f"  {h['hospital_id']:<18} {h.get('ccn') or '':<7} beds {h.get('beds') or '-':>4}  births24 "
              f"{v('births_2024') or '-':>5}  deliv25 {v('deliveries_2025') or '-':>5}  PC-02 {v('pc02_2025') or '-':>4} "
              f" PC-07a {v('pc07a_2025') or '-':>5}  lat {h.get('lat')}", flush=True)
    print(f"ref_profile: done in {time.perf_counter() - t0:.1f} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
