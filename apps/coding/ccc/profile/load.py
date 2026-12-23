"""Loads a health system profile (data/profiles/<system>.json) into hospital, payer, payer_base_rate and provider,
registers the payer policies, and records the profile's version and local deployments."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from ccc import db, paths

from . import payer_list as P
from . import providers as PR

HOSPITAL_COLS = ["hospital_id", "ccn", "name", "short", "city", "state", "lat", "lon", "beds", "has_ld",
                 "nicu_level", "trauma", "region", "public", "system_id", "emergency", "campus_of", "address", "zip",
                 "joined_on", "services"]


def read(system_id: str | None = None, path: Path | None = None) -> dict:
    p = Path(path) if path else paths.profile_path(system_id)
    return json.loads(p.read_text())


def write(profile: dict, path: Path | None = None) -> Path:
    p = Path(path) if path else paths.profile_path(profile["system_id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(profile, indent=1, ensure_ascii=False) + "\n"
    if not p.exists() or p.read_text() != text:
        p.write_text(text)
    return p


def _val(x):
    return x.get("value") if isinstance(x, dict) else x


def hospital_rows(profile: dict) -> list[dict]:
    rows = []
    for h in profile["hospitals"]:
        s = h.get("services") or {}
        rows.append({
            "hospital_id": h["hospital_id"], "ccn": h.get("ccn"), "name": h.get("name"), "short": h.get("short"),
            "city": h.get("city"), "state": h.get("state"), "lat": h.get("lat"), "lon": h.get("lon"),
            "beds": h.get("beds"), "has_ld": bool(s.get("labor_delivery")), "nicu_level": _val(s.get("nicu")),
            "trauma": _val(s.get("trauma")), "region": h.get("region"), "public": h.get("public") or {},
            "system_id": profile["system_id"], "emergency": s.get("emergency"), "campus_of": h.get("campus_of"),
            "address": h.get("address"), "zip": h.get("zip"), "joined_on": h.get("joined_on"), "services": s,
        })
    return rows


def payer_rows(profile: dict) -> list[dict]:
    return [{"payer_id": p["payer_id"], "name": p["name"], "kind": p["kind"], "state": p.get("state"),
             "grouper": p["grouper"], "pricing": p.get("pricing") or {}, "system_id": profile["system_id"],
             "short": p.get("short"), "parent": p.get("parent")} for p in profile["payers"]]


def base_rate_rows(profile: dict, con) -> list[dict]:
    """Each payer's base rate (dollars per weight of 1.0) per hospital and pricing version."""
    from ccc.drg import pricing

    ipps_versions = [r[0] for r in con.execute(
        "SELECT DISTINCT version_id FROM ref_ipps_rate ORDER BY version_id").fetchall()]
    nc_versions = [r[0] for r in con.execute(
        "SELECT DISTINCT version_id FROM ref_nc_base_rate ORDER BY version_id").fetchall()]
    by_id = {h["hospital_id"]: h for h in profile["hospitals"]}
    out = []
    for p in profile["payers"]:
        rule = (p.get("pricing") or {}).get("inpatient") or {}
        method = rule.get("method")
        for h in profile["hospitals"]:
            ccn = h.get("ccn") or (by_id.get(h.get("campus_of")) or {}).get("ccn")
            if not ccn:
                continue
            if method in ("medicare_ipps", "pct_medicare", "aprdrg_placeholder"):
                pct = 1.0 if method == "medicare_ipps" else float(rule.get("pct", 1.0))
                basis = {"medicare_ipps": "medicare_ipps", "aprdrg_placeholder": "illustrative"}.get(
                    method, rule.get("basis") or "contract_pct_medicare")
                for vid in ipps_versions:
                    try:
                        b = pricing.medicare_base(ccn, vid, con)
                    except (KeyError, IndexError):
                        continue
                    note = (f"Medicare operating base: wage index {b['wage_index']}" if pct == 1.0 and
                            method == "medicare_ipps" else f"{pct:.0%} of the Medicare operating base "
                            f"${b['base']:,.2f}" + (" (illustrative)" if rule.get("illustrative") else ""))
                    out.append({"payer_id": p["payer_id"], "hospital_id": h["hospital_id"], "version_id": vid,
                                "base_rate": round(b["base"] * pct, 2), "basis": basis, "note": note})
            elif method == "nc_medicaid_drg" and h.get("state") == "NC":
                for vid in nc_versions:
                    b = pricing.nc_base(ccn, vid, con)
                    out.append({"payer_id": p["payer_id"], "hospital_id": h["hospital_id"], "version_id": vid,
                                "base_rate": round(b["base"] * float(rule.get("pct_of_ffs", 1.0)), 2),
                                "basis": b["basis"], "note": b.get("note") or f"NC Medicaid rate for "
                                                                             f"{b.get('source_name')}"})
    return out


def register_policies(con) -> dict:
    from ccc import rules

    n_rules = n_versions = 0
    for pol in P.POLICIES:
        rules.add_rule(pol["rule_id"], "payer_policy", pol["module"], pol["title"], pol["owner"],
                       pol["versions"][-1]["source_url"], con=con)
        n_rules += 1
        prev = None
        for v in pol["versions"]:
            rules.add_version(v["version_id"], "payer_policy", f"{pol['title']} ({v['version']})", v["valid_from"],
                              v.get("valid_to"), v.get("published_on"),
                              recorded_at=v.get("published_on") or v["valid_from"], source_url=v["source_url"],
                              notes=("Read from the source on 14 December 2026." if v.get("verified") else
                                     "From the change-feeds research of 14 December 2026; the source wasn't "
                                     "re-read in this build."), con=con)
            body = {**v["body"], "payers": pol["payers"], "source_url": v["source_url"],
                    "verified": bool(v.get("verified"))}
            rules.add_rule_version(pol["rule_id"], v["version"], v["version_id"], body, status="live",
                                   precedence=10, change_note=v.get("change_note"),
                                   approved_by="Revenue integrity committee (Simulated)", con=con)
            if prev:
                rules.supersede(prev, v["version_id"], v.get("published_on") or v["valid_from"], con=con)
            prev = v["version_id"]
            n_versions += 1
    return {"rules": n_rules, "versions": n_versions}


def apply_deployments(profile: dict, con) -> int:
    from ccc import rules

    n = 0
    for d in profile.get("deployments") or []:
        if not rules.get_version(d["version_id"], con):
            continue
        if d.get("approved_on"):
            rules.mark_approved(d["version_id"], d["approved_on"], d.get("approved_by"), profile["system_id"],
                                d.get("notes"), con=con)
        if d.get("deployed_on"):
            rules.mark_deployed(d["version_id"], d["deployed_on"], d.get("deployed_by"), profile["system_id"],
                                d.get("notes"), con=con)
        n += 1
    return n


def load(profile: dict, con) -> dict:
    """Replace this system's rows and return counts."""
    from ccc import rules

    from ccc.profile import check_timezone

    sid = profile["system_id"]
    check_timezone(profile.get("timezone"))  # a bad zone fails the build, not the clocks in the browser
    hids = [h["hospital_id"] for h in profile["hospitals"]]
    before = [r[0] for r in con.execute("SELECT hospital_id FROM hospital WHERE system_id = ?", [sid]).fetchall()]
    ids = sorted(set(hids) | set(before))  # also clears the providers and rates of a renamed or dropped hospital
    con.execute("DELETE FROM provider WHERE hospital_id IN (SELECT unnest(?))", [ids])
    con.execute("DELETE FROM payer_base_rate WHERE hospital_id IN (SELECT unnest(?))", [ids])
    con.execute("DELETE FROM hospital WHERE system_id = ? OR hospital_id IN (SELECT unnest(?))", [sid, hids])
    con.execute("DELETE FROM payer WHERE system_id = ?", [sid])
    db.insert("hospital", hospital_rows(profile), con=con)
    db.insert("payer", payer_rows(profile), con=con)
    provs = PR.generate(profile)
    db.insert("provider", provs, con=con)
    rates = base_rate_rows(profile, con)
    db.insert("payer_base_rate", rates, con=con)
    pol = register_policies(con)
    rules.add_version(f"profile-{sid}", "profile", f"{profile['name']} profile", profile.get("valid_from"),
                      None, profile.get("refreshed"), recorded_at=profile.get("refreshed"),
                      source_url=f"apps/coding/data/profiles/{sid}.json",
                      notes=f"{len(hids)} hospitals, {len(profile['payers'])} payers; public figures carry their "
                            f"own sources and dates.", con=con)
    deps = apply_deployments(profile, con)
    return {"hospitals": len(hids), "payers": len(profile["payers"]), "providers": len(provs),
            "payer_base_rates": len(rates), "policies": pol, "deployments": deps}


def today() -> dt.date:
    return db.now().date()
