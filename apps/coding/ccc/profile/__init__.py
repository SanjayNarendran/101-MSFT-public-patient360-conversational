"""The active health system profile: hospitals with public figures, payers, regions and local deployments.

    from ccc import profile
    profile.get()                 the profile JSON (data/profiles/<CCC_SYSTEM>.json, default contoso-health)
    profile.hospitals()           hospital entries
    profile.hospital("pinecrest")   one hospital
    profile.payers()              payer entries with grouper and pricing
    profile.label("pc02_2025")    a public figure's display label
    profile.timezone()            the system's IANA time zone for clocks shown to people (default America/New_York)

GET /api/profile (server/api_profile.py) serves the profile from the hospital and payer tables.

Another system's profile replaces this one: write data/profiles/<id>.json in the same shape, run
build/ref_profile.py --system <id> (it fills the public figures from CMS by CCN) and set CCC_SYSTEM=<id>.

Profile shape (schema "ccc-profile/1"):
    system_id, name, short, about, states [..], timezone, valid_from, regions [{id, name, state}],
    public {key: figure}                         system-level figures (state and national comparisons)
    service_lines [..]                           the system's service lines (encounter.service_line values)
    hospitals [{hospital_id, ccn, name, short, region, city, state, address, zip, lat, lon, beds,
                campus_of?, joined_on?, schs_name?, notes?,
                services {labor_delivery, emergency, nicu?: figure, trauma?: figure},
                public {key: figure}}]
    payers [{payer_id, name, short, kind, state, grouper, parent, pricing {inpatient {...}, professional {...}}}]
    deployments [{version_id, approved_on?, deployed_on, notes}]   local deployments the rules registry records
A figure is {value, source, url, as_of, retrieved, ...}: every real number carries where and when it came from.
timezone is an IANA name (America/Los_Angeles for a Pacific system): the web shows every clock in it. The database's
naive timestamps stay in America/New_York whatever the system (SPEC 3).
"""

from __future__ import annotations

import functools
import json

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ccc import paths

DEFAULT_TIMEZONE = "America/New_York"


LABELS = {
    "births_2024": "Births, 2024 (provisional)",
    "deliveries_2025": "Delivery hospitalizations, 2025",
    "pc02_2025": "Cesarean births, NTSV (PC-02), 2025",
    "pc07a_2025": "Severe obstetric complications (PC-07a), 2025",
    "pc07b_2025": "Severe obstetric complications without transfusion (PC-07b), 2025",
    "birthing_friendly": "Birthing-Friendly designation",
    "maternal_structural_measure": "Maternal morbidity structural measure",
    "medicare_cmi": "Medicare case mix index",
    "medicare_inpatient_2024": "Medicare inpatient discharges, 2024",
    "medicare_ipps_cases_fy2025": "Medicare inpatient cases, FY2025",
    "overall_star_rating": "CMS overall star rating",
    "ownership": "Ownership",
    "hospital_type": "Hospital type",
    "wage_index_fy2027": "Wage index, FY2027",
    "nc_births_2024": "Births in NC hospitals, 2024 (provisional)",
    "system_facts": "System facts",
}
_PLACES = {"national": "national", "nc": "North Carolina", "sc": "South Carolina"}


def label(key: str) -> str:
    """Display label for a public figure key; pc02_nc_2025 reads 'Cesarean births, NTSV (PC-02), 2025, North Carolina'."""
    if key in LABELS:
        return LABELS[key]
    parts = key.split("_")
    if len(parts) == 3 and parts[1] in _PLACES and f"{parts[0]}_{parts[2]}" in LABELS:
        return f"{LABELS[parts[0] + '_' + parts[2]]}, {_PLACES[parts[1]]}"
    return key.replace("_", " ").capitalize()


@functools.lru_cache(maxsize=8)
def _load(system_id: str, mtime_ns: int) -> dict:
    return json.loads(paths.profile_path(system_id).read_text())


def check_timezone(name: str | None) -> str:
    """name if it's a valid IANA time zone, the default when empty; ValueError otherwise."""
    if not name:
        return DEFAULT_TIMEZONE
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"profile timezone {name!r} isn't an IANA time zone (for example America/Chicago)") from e
    return name


def timezone(system_id: str | None = None, profile: dict | None = None) -> str:
    """The system's time zone for clocks shown to people: the profile's `timezone`, default America/New_York."""
    p = profile if profile is not None else get(system_id)
    try:
        return check_timezone(p.get("timezone"))
    except ValueError:
        return DEFAULT_TIMEZONE


def get(system_id: str | None = None) -> dict:
    """The profile JSON, read again when the file changes."""
    sid = system_id or paths.SYSTEM_ID
    return _load(sid, paths.profile_path(sid).stat().st_mtime_ns)


def available() -> list[dict]:
    """Every profile in data/profiles: [{profile_id, name}]."""
    out = []
    for f in sorted(paths.PROFILES.glob("*.json")):
        try:
            out.append({"profile_id": f.stem, "name": get(f.stem).get("name") or f.stem})
        except (OSError, ValueError):
            continue
    return out


def hospitals(system_id: str | None = None) -> list[dict]:
    return get(system_id)["hospitals"]


def hospital(hospital_id: str, system_id: str | None = None) -> dict:
    for h in hospitals(system_id):
        if h["hospital_id"] == hospital_id:
            return h
    raise KeyError(hospital_id)


def payers(system_id: str | None = None) -> list[dict]:
    return get(system_id)["payers"]


def payer(payer_id: str, system_id: str | None = None) -> dict:
    for p in payers(system_id):
        if p["payer_id"] == payer_id:
            return p
    raise KeyError(payer_id)
