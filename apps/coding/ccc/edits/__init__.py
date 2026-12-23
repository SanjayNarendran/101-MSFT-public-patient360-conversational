"""Edits: the Medicare Code Editor (from CMS's own software through ccc.drg), Chapter 15 record checks, procedure-pair
and unit edits written as rules citing the NCCI policy manual, the multiple endoscopy payment rule, outpatient setting
rules, the two-midnight status check, and payer policies from the registry (Carolina Complete Health's Sepsis-3
policy CC.PP.073).

    mce(grouping)                       -> MCE edits CMS's code editor returned
    ch15(dx, ev)                        -> outcome-of-delivery, O80 and maternal-record problems
    ncci(charges)                       -> procedure-pair failures (NCCI-CH4-E6, NCCI-CH6-ENDOSCOPY)
    units(charges)                      -> once-per-date services with more than one unit
    price_pro_lines(lines, payer, ...)  -> allowed amounts with the multiple endoscopy rule and the payer's percentage
    two_midnight(ev)                    -> whether the patient status matched the two-midnight benchmark
    payer_policies(ev, date, ...)       -> payer policy rules in force for this payer on the date
    sepsis3(ev, policy, dx)             -> the CC.PP.073 check with SOFA by system, local infection points left out
    seed(con)                           -> write these rules into the registry
"""
from __future__ import annotations

import datetime as dt
import re

from ccc import db

from . import pfs
from .rules import BY_RULE, RULES, VERSIONS

__all__ = ["BY_RULE", "RULES", "ch15", "mce", "ncci", "payer_policies", "pfs", "price_pro_lines", "seed", "sepsis3",
           "two_midnight", "units"]


def mce(grouping: dict | None) -> list[dict]:
    m = (grouping or {}).get("mce") or {}
    out = []
    for e in m.get("code_edits") or []:
        out.append({"source": "MCE", "version": m.get("version"), **e})
    for name, v in (m.get("edits") or {}).items():
        out.append({"source": "MCE", "version": m.get("version"), "edit": name, "detail": v})
    return out


def ch15(dx: list[dict], ev: dict) -> list[dict]:
    """GL-CH15-OUTCOME-OF-DELIVERY, GL-CH15-O80-ALONE and GL-CH15-MATERNAL-RECORD over a list of codes."""
    codes = [c["code"] for c in dx]
    out = []
    d = ev.get("ob_delivery") or {}
    delivered = d.get("csn") == ev["csn"] and d.get("delivery_ts")
    if delivered and not any(c.startswith("Z37") for c in codes):
        out.append({"rule_id": "GL-CH15-OUTCOME-OF-DELIVERY", "problem": "missing_z37"})
    if "O80" in codes:
        others = [c for c in codes if c.startswith("O") and c != "O80"]
        z37 = [c for c in codes if c.startswith("Z37") and c != "Z370"]
        if others or z37 or codes[0] != "O80":
            out.append({"rule_id": "GL-CH15-O80-ALONE", "problem": "o80_not_alone", "codes": others + z37})
    if ev.get("setting") == "newborn":
        bad = [c for c in codes if c[:1] == "O" or c.startswith("Z37")]
        if bad:
            out.append({"rule_id": "GL-CH15-MATERNAL-RECORD", "problem": "maternal_code_on_newborn", "codes": bad})
    return out


def _mods(ch: dict) -> set[str]:
    return {str(m).upper() for m in ch.get("modifiers") or []}


def _side(ch: dict) -> str | None:
    m = _mods(ch)
    return "RT" if "RT" in m else "LT" if "LT" in m else None


def ncci(charges: list[dict]) -> list[dict]:
    """Procedure-pair failures among one provider's lines on one date. Modifier 59/XS only bypasses the knee
    arthroscopy edit when the lines are on different knees."""
    out = []
    knee = BY_RULE["NCCI-CH4-E6"]["body"]
    by_day: dict[tuple, list[dict]] = {}
    for ch in charges:
        by_day.setdefault((ch.get("prov_id"), ch.get("dos")), []).append(ch)
    for (_prov, dos), lines in by_day.items():
        codes = {ch["code"]: ch for ch in lines}
        for c2 in knee["column2"]:
            if c2 not in codes:
                continue
            line2 = codes[c2]
            for c1 in knee["column1"]:
                if c1 not in codes or c1 == c2:
                    continue
                line1 = codes[c1]
                same_knee = _side(line1) == _side(line2) or not (_side(line1) and _side(line2))
                if same_knee:
                    out.append({"rule_id": "NCCI-CH4-E6", "charge_id": line2.get("charge_id"), "code": c2,
                                "against": c1, "against_charge_id": line1.get("charge_id"), "dos": dos,
                                "modifiers": sorted(_mods(line2)), "action": "remove",
                                "modifier_ignored": bool(_mods(line2) & {"59", "XS", "XU", "XE", "XP"}),
                                "side": _side(line2)})
        # Diagnostic endoscopy with a surgical endoscopy of its family (ENDO BASE in the relative value file).
        for ch in lines:
            info = pfs.medicare_amount(ch["code"], dos) if dos else None
            base = (info or {}).get("endo_base")
            if base and base in codes and base != ch["code"] and not any(o["code"] == base for o in out):
                if ch["code"].startswith("29"):
                    continue  # knee arthroscopy has its own rule above
                out.append({"rule_id": "NCCI-CH6-ENDOSCOPY", "charge_id": codes[base].get("charge_id"), "code": base,
                            "against": ch["code"], "dos": dos, "action": "remove"})
    return out


def units(charges: list[dict]) -> list[dict]:
    once = set(BY_RULE["NCCI-UNITS-PER-DAY"]["body"]["once_per_date"])
    return [{"rule_id": "NCCI-UNITS-PER-DAY", "charge_id": ch.get("charge_id"), "code": ch["code"],
             "units": ch.get("units"), "action": "reduce to 1"}
            for ch in charges if ch["code"] in once and int(ch.get("units") or 1) > 1]


def price_pro_lines(lines: list[dict], payer, dos, setting: str = "facility", state: str = "NC", con=None,
                    ctx: dict | None = None) -> dict:
    """Allowed amount for one claim's lines: Medicare fee schedule per line, the multiple endoscopy rule within each
    endoscopy family, then the payer's percentage (illustrative for commercial plans)."""
    from ccc.drg import pricing  # noqa: PLC0415

    with db.use(con) as c:
        p = pricing._payer(payer, c)
        rule = (p.get("pricing") or {}).get("professional") or {"method": "medicare_pfs"}
        pct = float(rule.get("pct", 1.0)) if rule.get("method") == "pct_medicare" else 1.0
        priced = []
        for ln in lines:
            d = ln.get("dos") or dos
            mods = [str(m) for m in ln.get("modifiers") or []]
            units = int(ln.get("units") or 1)
            info = pfs.medicare_amount(ln["code"], d, state=state, facility=setting != "nonfacility", con=c, ctx=ctx,
                                       modifier=next((m for m in mods if m in ("26", "TC", "53")), ""), units=units)
            amt = (info or {}).get("amount")
            vid = (info or {}).get("version_id")
            if not amt and ln.get("anesthesia_minutes"):
                # Anesthesia isn't in the relative value file: base and time units times the anesthesia factor
                an = pfs.anesthesia_amount(ln["code"], ln["anesthesia_minutes"], d, state, mods, con=c)
                if an:
                    amt, vid = an["amount"], an["version_id"]
            if amt is None:
                amt = 0.0  # a code without a fee schedule row for its year is priced at 0
            priced.append({**ln, "medicare": amt, "mult_proc": (info or {}).get("mult_proc"),
                           "endo_base": (info or {}).get("endo_base"), "version_id": vid})
        families: dict[str, list[dict]] = {}
        for ln in priced:
            if ln.get("mult_proc") == "3" and ln.get("endo_base"):
                families.setdefault(ln["endo_base"], []).append(ln)
        notes = []
        for base, fam in families.items():
            if len(fam) < 2:
                continue
            b = pfs.medicare_amount(base, dos, state=state, facility=setting != "nonfacility", con=c, ctx=ctx)
            base_amt = (b or {}).get("amount") or 0.0
            top = max(fam, key=lambda x: x["medicare"])
            for ln in fam:
                if ln is not top:
                    ln["medicare_full"] = ln["medicare"]
                    ln["medicare"] = round(max(ln["medicare"] - base_amt, 0.0), 2)
            notes.append(f"In the {base} endoscopy family, {top['code']} pays in full and the others pay their value "
                         f"minus {base} (${base_amt:,.2f}).")
            for ln in fam:
                ln["endo_base_amount"] = base_amt
        medicare_total = round(sum(ln["medicare"] for ln in priced), 2)
        for ln in priced:
            ln["allowed"] = round(ln["medicare"] * pct, 2)
        allowed = round(medicare_total * pct, 2)
    return {"lines": priced, "medicare_total": medicare_total, "allowed": allowed, "pct_of_medicare": pct,
            "method": rule.get("method"), "illustrative": bool(rule.get("illustrative")), "notes": notes,
            "rule_ids": ["PRICING-MULTI-ENDOSCOPY"] if notes else []}


EXPECT_TWO = re.compile(r"expect(?:ed)? (?:at least |her |him |a stay of )?(?:\d|two|three|four|several)[^.\n]{0,40}"
                        r"(?:nights|midnights)|at least (?:two|2|3|three) midnights", re.I)
EXPECT_SHORT = re.compile(r"less than two midnights|under two midnights|fewer than two midnights|"
                          r"(?:likely )?discharge in (?:24|12|36)\s*(?:to|-)\s*(?:36|48)? ?hours", re.I)


def two_midnight(ev: dict) -> dict | None:
    """STATUS-TWO-MIDNIGHT: the documented expectation at the decision against the status and the stay."""
    setting = ev.get("setting")
    if setting not in ("observation", "inpatient"):
        return None
    t = ev["times"]
    decision = t.get("observation_order") if setting == "observation" else t.get("inpatient_order")
    if not decision or not t.get("discharge"):
        return None
    mids = (t["discharge"].date() - decision.date()).days
    hours = round((t["discharge"] - decision).total_seconds() / 3600, 2)
    stmt = None
    for n in ev["notes"]:
        if not n.get("provider_documentation"):
            continue
        m = EXPECT_SHORT.search(n["text"]) or EXPECT_TWO.search(n["text"])
        if m:
            stmt = {"ref": f"note:{n['note_id']}", "kind": "provider_statement", "note_id": n["note_id"],
                    "quote": m.group(0), "start": m.start(), "end": m.end(), "assertion": "present",
                    "short": bool(EXPECT_SHORT.search(m.group(0)))}
            break
    expected_short = bool(stmt and stmt["short"])
    if setting == "observation":
        result = "observation_correct" if (expected_short or not stmt) and mids < 2 else "review_inpatient"
    else:
        result = "inpatient_supported" if (stmt and not stmt["short"]) or mids >= 2 else "review_observation"
    return {"check_id": f"k-{ev['csn']}-two-midnight", "module": "status", "kind": "two_midnight", "result": result,
            "rule_versions": [_rv("STATUS-TWO-MIDNIGHT")],
            "detail": {"decision_ts": decision, "expected": "less than two midnights" if expected_short else
                       ("two midnights or more" if stmt else "not documented"), "documented": stmt,
                       "actual_midnights": mids, "hours": hours}}


def _rv(rule_id: str) -> dict:
    r = BY_RULE[rule_id]
    return {"rule_id": rule_id, "version": r["version"], "version_id": r["version_id"], "citation": r["citation"]}


def payer_policies(ev: dict, on_date, con=None, as_of=None, mode: str = "reproduce") -> list[dict]:
    """Payer policy rules in force on the date for this encounter's payer, highest precedence first, one per policy."""
    from ccc import rules  # noqa: PLC0415

    pid = (ev.get("payer") or {}).get("payer_id") or ev["encounter"].get("payer_id")
    out, seen = [], set()
    for module in ("denials", "inpatient", "births", "profee"):
        for r in rules.rules_for(module, on_date, as_of=as_of, mode=mode, kind="payer_policy", con=con):
            body = r.get("body") or {}
            if pid not in (body.get("payers") or []):
                continue
            key = body.get("policy") or body.get("same_as") or r["rule_id"]
            if r["rule_id"] in seen or key in seen or r["rule_id"] in {x.get("same_policy_as") for x in out}:
                continue
            same = body.get("same_policy_as")
            seen.update({r["rule_id"], key} | ({same} if same else set()))
            out.append({**r, "same_policy_as": same})
    return sorted(out, key=lambda r: -(r.get("precedence") or 0))


LOCAL_SYSTEMS = {"pneumonia": "respiratory", "uti": "renal", "pyelonephritis": "renal"}


def sepsis3(ev: dict, policy: dict, dx: list[dict], source_concepts: set[str]) -> dict:
    """A Sepsis-3 payer policy against the record: SOFA in the first 24 hours against the baseline, with the organ
    system of the local infection left out, and the treatment the policy asks to see."""
    from ccc import signals  # noqa: PLC0415

    body = policy.get("body") or {}
    exclude = {LOCAL_SYSTEMS[c] for c in source_concepts if c in LOCAL_SYSTEMS} \
        if not body.get("local_infection_points_counted", True) else set()
    s = signals.sofa(ev, exclude_systems=exclude)
    rise = s["rise"]
    need = int(body.get("sofa_rise_min") or 2)
    treated = {"cultures": any(r.get("test") == "blood_culture" for r in ev["lab"]),
               "antibiotics": any(re.search(r"ceftriaxone|azithromycin|piperacillin|vancomycin|cefepime|meropenem",
                                            r.get("drug") or "", re.I) for r in ev["mar"]),
               "fluids": any(re.search(r"lactated ringer|normal saline", r.get("drug") or "", re.I) for r in ev["mar"])}
    meets = rise >= need and all(treated.values())
    systems = {}
    for k, v in s["systems"].items():
        item = {"points": v.get("points"), "value": v.get("value")}
        if v.get("ref"):
            item["ref"] = v["ref"]
        if k in exclude:
            item["points"] = None
            item["note"] = "Points from the local infection aren't counted under the policy."
        systems[k] = item
    scored = sorted(((k, v) for k, v in s["systems"].items() if (v.get("points") or 0) > 0 and k not in exclude),
                    key=lambda kv: -kv[1]["points"])
    parts = ", ".join(f"{'brain' if k == 'cns' else 'kidney' if k == 'renal' else k} {v['points']}" for k, v in scored)
    basis = s["baseline"]["basis"] or ""
    if s["baseline"]["total"] == 0 and basis:
        basis = basis[:1].upper() + basis[1:] + "; no known chronic organ dysfunction."
    summary = (f"Sepsis-3 is met, with SOFA up {rise} points from a baseline of {s['baseline']['total']} ({parts})."
               if meets else f"Sepsis-3 isn't met, with SOFA up only {rise} points from a baseline of "
                             f"{s['baseline']['total']}.")
    if exclude:
        summary += " Lung points from the pneumonia aren't counted under the policy." if "respiratory" in exclude else \
            " Points from the infection's own organ aren't counted under the policy."
    return {"check_id": f"k-{ev['csn']}-{policy['rule_id'].lower()}", "module": "denials", "kind": "payer_policy",
            "rule_versions": [_policy_citation(policy)],
            "result": "meets" if meets else "does_not_meet", "summary": summary,
            "detail": {"baseline": {"total": s["baseline"]["total"], "basis": basis},
                       "worst_first_24h": systems, "systemic_rise": rise, "threshold": need,
                       "treatment": treated, "excluded_systems": sorted(exclude),
                       "result": "meets" if meets else "does_not_meet"}}


def _policy_citation(policy: dict) -> dict:
    """A payer policy as a cited rule version: the registry's citation text, with the source URL in its own field."""
    body = policy.get("body") or {}
    cit = body.get("citation") if isinstance(body.get("citation"), str) else None
    raw = policy.get("citation") or ""
    url = body.get("source_url") or (raw if raw.startswith("http") else None)
    if not cit:
        cit = raw if raw and not raw.startswith("http") else (policy.get("title") or policy["rule_id"])
    return {"rule_id": policy["rule_id"], "version": policy["version"], "version_id": policy.get("version_id"),
            "citation": cit, "url": url}


def seed(con=None) -> dict:
    from ccc import rules  # noqa: PLC0415

    n = {"versions": 0, "rules": 0}
    with db.use(con, write=True) as c:
        for v in VERSIONS:
            cur = rules.get_version(v["version_id"], c)
            fields = {k: v.get(k) for k in ("family", "label", "valid_from", "valid_to", "published_on")
                      if v.get(k) is not None}
            for k in ("source_url", "source_sha256", "notes"):
                if v.get(k) and not (cur and cur.get(k)):
                    fields[k] = v[k]
            if cur and cur["family"] != v["family"]:
                continue
            rules.add_version(v["version_id"], con=c, **fields)
            n["versions"] += 1
        for r in RULES:
            rules.add_rule(r["rule_id"], r["kind"], r["module"], r["title"], r["owner"], r["citation"], con=c)
            rules.add_rule_version(r["rule_id"], r["version"], r["version_id"],
                                   {**r["body"], "citation": r["citation"]}, status="live",
                                   precedence=r.get("precedence", 0), change_note="First version in the registry.",
                                   approved_by="Coding policy committee (Simulated)", con=c)
            n["rules"] += 1
        n["policies"] = merge_policies(c)
    return n


def merge_policies(con) -> dict:
    """Make sure the payer policies are registered once: register the payer-policy seed's rules, add what E1 checked
    at the source, and remove the rows of the duplicate CC.PP.073 rule an earlier seed wrote."""
    from ccc import rules  # noqa: PLC0415
    from ccc.profile import load as profile_load  # noqa: PLC0415

    from .rules import POLICY_CHECKED, RETIRED  # noqa: PLC0415

    out = {"registered": 0, "removed": 0}
    if "payer" in db.tables(con):
        out["registered"] = profile_load.register_policies(con)["rules"]
    for vid, fields in POLICY_CHECKED.items():
        if rules.get_version(vid, con):
            rules.add_version(vid, con=con, **fields)
    have = set(db.tables(con))
    for rid in RETIRED["rules"]:
        for t in ("rule_test", "rule_version", "rule"):
            if t in have:
                out["removed"] += con.execute(f"DELETE FROM {t} WHERE rule_id = ?", [rid]).fetchone()[0] or 0
    for vid in RETIRED["versions"]:
        if db.scalar("SELECT count(*) FROM rule_version WHERE version_id = ?", [vid], con=con):
            continue
        for t, col in (("version_deployment", "version_id"), ("version_supersession", "version_id"),
                       ("version_supersession", "by_version_id"), ("version", "version_id")):
            if t in have:
                out["removed"] += con.execute(f"DELETE FROM {t} WHERE {col} = ?", [vid]).fetchone()[0] or 0
    return out


def days_between(a: dt.datetime, b: dt.datetime) -> int:
    return (b.date() - a.date()).days
