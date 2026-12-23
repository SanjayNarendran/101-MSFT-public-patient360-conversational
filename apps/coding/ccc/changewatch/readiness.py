"""Readiness for a change, read from the rules registry. Each of the four steps is done when the registry holds
evidence for it, and each carries a receipt that names the evidence, or says there is none:

    rule_drafted   a rule version for the change (draft, approved or live), or the code set's or pricing release's own
                   version row
    tests_passing  reference cases whose engine results cite the rule version, with no failing result
    approved       the rule version approved or live with its approver, or the version's local approval; a deployment
                   is named with it
    staff_told     nothing in the registry says so; only a person marks it

A change is matched to the registry by its address (the version's source), by its code set or pricing release and date,
or, for a payer's bulletin, by the payer's rules that share a topic with it. A person can still mark a step through the
API (kept in the item's readiness column); a step is done when either says so, and the receipt names both. Receipts are
shown to people, so they name rules by their titles and releases by their labels, never by their keys.

windows() sums readiness over the changes taking effect in a window (the next cluster date, the next 30 days, the last
6 months), so every view that shows a readiness count shows the same one, with its scope named.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import urlsplit

import duckdb

from ccc import paths
from . import payers
from .config import READINESS_KEYS
from .dates import long_date, parse_date

SOURCE_FAMILIES = {
    "cms-icd10": ("icd10cm", "icd10pcs"), "cms-hcpcs": ("hcpcs",), "cms-ncci-ptp": ("ncci",), "cms-ncci-mue": ("ncci",),
    "cms-msdrg": ("msdrg",), "ecqi-sitemap": ("ecqm",), "ama-sitemap": ("cpt", "em_guideline"),
    "ama-cpt-files": ("cpt", "em_guideline"), "fr-opps-rule-text": ("pricing_opps",), "cms-hcc-mappings": ("hcc",)}
LIFECYCLE_FAMILIES = {"cms-1850": ("pricing_opps",), "cms-1848": ("pricing_pfs",),
                      "cms-1849": ("msdrg_weights", "pricing_ipps")}
# Families whose version row is the rule itself (a code set, an edit set, a measure set or a pricing release).
DATA_FAMILIES = {"icd10cm", "icd10pcs", "cpt", "hcpcs", "msdrg", "msdrg_weights", "ncci", "ecqm", "hcc", "smm", "mce",
                 "ccmcc", "elixhauser", "pricing_opps", "pricing_pfs", "pricing_ipps", "pricing"}
PASSING = {"passes", "pass", "supported", "meets", "both_met", "appropriate", "inpatient_supported",
           "observation_correct", "correct", "met"}
FAILING = {"fails", "fail", "failed", "not_met", "unsupported", "incorrect", "error"}
_STOP = {"payer", "policy", "update", "updates", "changes", "change", "effective", "with", "from", "this", "that",
         "provider", "providers", "reminder", "billing", "code", "codes", "coding"}
FAMILY_WORDS = {"icd10cm": "ICD-10-CM", "icd10pcs": "ICD-10-PCS", "cpt": "CPT", "em_guideline": "CPT guidelines",
                "hcpcs": "HCPCS", "msdrg": "MS-DRG grouper", "msdrg_weights": "MS-DRG weights", "ncci": "NCCI",
                "ecqm": "eCQM", "hcc": "CMS-HCC mapping", "smm": "severe maternal morbidity", "mce": "MCE",
                "ccmcc": "CC and MCC", "elixhauser": "Elixhauser", "pricing_opps": "OPPS pricing",
                "pricing_pfs": "physician fee schedule", "pricing_ipps": "IPPS rates", "pricing": "pricing",
                "payer_policy": "payer policy", "coding_guideline": "coding guidelines",
                "ahrq_qi": "AHRQ quality indicators"}
# A CMS document number in a title or a release label, and what kind of document it is.
_DOC = re.compile(r"\bCMS-(\d{4})-(CN|FC|FR|F|P)\d*\b", re.I)
_DOC_KIND = {"CN": "correction", "FC": "final", "FR": "final", "F": "final", "P": "proposed"}

_cache: dict = {}


def _norm_url(url: str | None) -> str | None:
    if not url:
        return None
    p = urlsplit(url.strip().lower())
    host, path = p.netloc.removeprefix("www."), p.path.rstrip("/")
    if host == "federalregister.gov":
        m = re.search(r"(\d{4}-\d{5})", path)
        return f"fr:{m.group(1)}" if m else None
    return f"{host}{path}" if path else None     # a bare host names a whole site, not a document


def _tokens(*texts: str | None) -> set[str]:
    words = set()
    for t in texts:
        words |= {w for w in re.split(r"[^a-z0-9]+", (t or "").lower()) if len(w) >= 4 and not w.isdigit()}
    return words - _STOP


def _rows(con, sql: str, args: list | None = None) -> list[tuple]:
    try:
        return con.execute(sql, args or []).fetchall()
    except duckdb.Error:                          # a table (or a column) the registry hasn't built yet
        return []


def _digest(table: str, cols: str, order: str) -> str:
    return (f"(SELECT md5(coalesce(string_agg(concat_ws('|', {cols}), ',' ORDER BY {order}), '')) FROM {table})")


# What readiness reads, cheaply: a digest of the small registry tables (so an approval made in place counts), and the
# engines' latest run.
STAMP_SQL = ("SELECT " + ", ".join([
    _digest("version", "version_id, family, valid_from, valid_to, recorded_at, approved_on, deployed_on, source_url",
            "version_id"),
    _digest("rule_version", "rule_id, version, version_id, status, approved_by", "rule_id, version"),
    _digest("version_deployment", "system_id, version_id, approved_on, approved_by, deployed_on, deployed_by",
            "system_id, version_id"),
    "(SELECT count(*) FROM rule_test)", "(SELECT count(*) FROM engine_result)",
    "(SELECT max(computed_ts) FROM engine_result)"]))


def _database(con) -> str | None:
    rows = _rows(con, "SELECT file FROM pragma_database_list WHERE name = current_database()")
    return rows[0][0] if rows else None


def registry(con) -> dict:
    """The registry rows readiness reads, and which reference cases cite which rule versions. Kept until the registry
    or the engines' results change."""
    stamp = _rows(con, STAMP_SQL)
    if stamp:
        stamp = [(*stamp[0], paths.SYSTEM_ID, _database(con))]
    if stamp and _cache.get("stamp") == stamp[0]:
        return _cache["registry"]
    versions = {r[0]: {"version_id": r[0], "family": r[1], "label": r[2], "valid_from": r[3], "valid_to": r[4],
                       "recorded_at": r[5], "approved_on": r[6], "deployed_on": r[7], "url": _norm_url(r[8])}
                for r in _rows(con, "SELECT version_id, family, label, valid_from, valid_to, recorded_at, approved_on, "
                                    "deployed_on, source_url FROM version")}
    local = {r[0]: {"approved_on": r[1], "approved_by": r[2], "deployed_on": r[3], "deployed_by": r[4]}
             for r in _rows(con, "SELECT version_id, approved_on, approved_by, deployed_on, deployed_by "
                                 "FROM version_deployment WHERE system_id = ?", [paths.SYSTEM_ID])}
    rules = [{"rule_id": r[0], "version": r[1], "version_id": r[2], "status": r[3], "approved_by": r[4],
              "title": r[5]} for r in _rows(con, "SELECT rv.rule_id, rv.version, rv.version_id, rv.status, "
                                                 "rv.approved_by, r.title FROM rule_version rv JOIN rule r "
                                                 "USING (rule_id)")]
    tests: dict[tuple, list] = {}
    for rule_id, version, test_id, case_ref in _rows(con, "SELECT rule_id, version, test_id, case_ref FROM rule_test"):
        tests.setdefault((rule_id, version), []).append((test_id, case_ref))
    cites: dict[tuple, list] = {}
    outcomes: dict[str, set] = {}
    for csn, payload in _rows(con, "SELECT csn, payload FROM engine_result WHERE mode = 'reproduce'"):
        text = payload if isinstance(payload, str) else json.dumps(payload or {})
        body = json.loads(text)
        case = body.get("case_id") or csn
        found = []
        for kind in ("checks", "findings"):
            for x in body.get(kind) or []:
                result = str(x.get("result") or x.get("status") or "")
                outcomes.setdefault(csn, set()).add(result)
                for rv in x.get("rule_versions") or []:
                    found.append((rv, result))
        for s in (body.get("lanes") or {}).get("signals") or []:
            found.append((s, str(s.get("result") or "fired")))
        for rv, result in found:
            for key in (("rule", rv.get("rule_id"), str(rv.get("version"))), ("version", rv.get("version_id"))):
                if key[1]:
                    cites.setdefault(key, []).append((case, csn, result))
        for vid in versions:                      # the versions the case was reproduced with (its own selections)
            if re.search(rf'"version_id":\s*"{re.escape(vid)}"', text) and \
                    not any(c[1] == csn for c in cites.get(("version", vid), [])):
                cites.setdefault(("version", vid), []).append((case, csn, None))
    out = {"versions": versions, "local": local, "rules": rules, "tests": tests, "cites": cites,
           "outcomes": outcomes}
    _cache.update(stamp=stamp[0] if stamp else None, registry=out)
    return out


def _in_force(v: dict, day: dt.date | None) -> bool:
    return bool(day and v.get("valid_from") and v["valid_from"] <= day and (v.get("valid_to") is None or
                                                                            day < v["valid_to"]))


def _doc(text: str | None) -> tuple[str, str] | None:
    m = _DOC.search(text or "")
    return (m.group(1), _DOC_KIND[m.group(2).upper()]) if m else None


def _same_document(doc: tuple[str, str] | None, v: dict) -> bool:
    """A change that names a CMS document (a final rule, a correction) matches that document's releases only: a final
    rule and its correction take effect the same day."""
    other = _doc(f"{v.get('version_id') or ''} {v.get('label') or ''}")
    return doc is None or other is None or other == doc


def _stamp(value) -> float:
    if isinstance(value, dt.datetime):
        return value.timestamp()
    day = parse_date(value)
    return dt.datetime.combine(day, dt.time()).timestamp() if day else 0.0


def match(item: dict, reg: dict) -> tuple[list[dict], list[dict]]:
    """The registry versions and rule versions that stand for this change."""
    day = parse_date(item.get("effective_on")) or parse_date(item.get("published_on"))
    url = _norm_url(item.get("url"))
    families = set(SOURCE_FAMILIES.get(item.get("source_id") or "", ())) | \
        set(LIFECYCLE_FAMILIES.get(item.get("lifecycle_id") or "", ()))
    doc = _doc(f"{item.get('title') or ''} {item.get('item_id') or ''}")
    life = re.fullmatch(r"cms-(\d{4})", item.get("lifecycle_id") or "")
    if doc is None and life and item.get("kind") in ("final", "correction", "proposed"):
        doc = (life.group(1), item["kind"])           # a CMS rule's own document, from its lifecycle
    versions = {vid: v for vid, v in reg["versions"].items()
                if (url and v["url"] == url) or (v["family"] in families and day and v["valid_from"] == day
                                                 and _same_document(doc, v))}
    # The version at the change's own address first, then the latest recorded (a correction before what it corrects).
    versions = dict(sorted(versions.items(), key=lambda kv: (kv[1]["url"] != url or not url,
                                                             -_stamp(kv[1]["recorded_at"]))))
    rules = [r for r in reg["rules"] if r["version_id"] in versions and r["status"] != "retired"]
    slug = payers.slug_for(item.get("source_id"))
    if slug:
        topics = _tokens(item.get("lifecycle_id"), item.get("title")) - {slug}
        for r in reg["rules"]:
            v = reg["versions"].get(r["version_id"] or "") or {}
            ids = f"{r['rule_id']} {r['version_id'] or ''}".lower()
            words = _tokens(ids.replace(slug, " "))
            if r["status"] != "retired" and slug in ids and topics & words and _in_force(v, day) and r not in rules:
                rules.append(r)
                versions.setdefault(v["version_id"], v)
    return list(versions.values()), rules


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _title(r: dict) -> str:
    return f"\u201c{r.get('title') or r['rule_id']}\u201d"


def _names(rules: list[dict], limit: int = 2) -> str:
    more = len(rules) - limit
    return _join([_title(r) for r in rules[:limit]] + ([f"{more} more"] if more > 0 else []))


def _release(v: dict) -> str:
    family = FAMILY_WORDS.get(v["family"], v["family"].replace("_", " "))
    return f"the {family} release {v.get('label') or v['version_id']}"


def _cases(cases: list[str]) -> str:
    """Reference cases by their subject: c5-births is the births reference case."""
    words = sorted({c.split("-", 1)[1].replace("-", " ") if "-" in c else c for c in cases})
    return f"the {_join(words)} reference case{'s' if len(words) > 1 else ''}"


def _results(results) -> str:
    return ", ".join(sorted({str(r).replace("_", " ") for r in results if r})[:4])


def evidence(item: dict, reg: dict, matched: tuple[list[dict], list[dict]] | None = None
             ) -> dict[str, tuple[bool, str]]:
    """What the registry says about each step: (done, basis). matched gives the versions and rule versions when the
    caller already knows them (the plain timeline names its releases)."""
    versions, rules = matched if matched is not None else match(item, reg)
    out: dict[str, tuple[bool, str]] = {}
    data = [v for v in versions if v["family"] in DATA_FAMILIES]
    if rules:
        statuses = ", ".join(sorted({r["status"] for r in rules}))
        out["rule_drafted"] = (True, f"The registry holds {_names(rules)} ({statuses}).")
    elif data:
        v = data[0]
        more = f", and {len(data) - 1} more release{'s' if len(data) > 2 else ''}" if len(data) > 1 else ""
        out["rule_drafted"] = (True, f"The registry holds {_release(v)}, recorded "
                                     f"{long_date(parse_date(v['recorded_at']))}{more}.")
    else:
        out["rule_drafted"] = (False, "No rule version or code set version in the registry matches this change yet.")
    cited, ran, failing, defined = [], [], [], 0
    for r in rules:
        defined += len(reg["tests"].get((r["rule_id"], str(r["version"])), []))
        for case, csn, result in reg["cites"].get(("rule", r["rule_id"], str(r["version"])), []):
            cited.append((case, _title(r), result))
            if result.lower() in FAILING:
                failing.append((case, _title(r), result))
    for v in data:
        for case, csn, result in reg["cites"].get(("version", v["version_id"]), []):
            if result is None:                    # the case ran with this version: its own results decide
                ran.append((case, _release(v)))
                bad = sorted(x for x in reg["outcomes"].get(csn, ()) if x.lower() in FAILING)
                if bad:
                    failing.append((case, _release(v), bad[0]))
            else:
                cited.append((case, _release(v), result))
                if result.lower() in FAILING:
                    failing.append((case, _release(v), result))
    if failing:
        case, name, result = failing[0]
        out["tests_passing"] = (False, f"{_cap(_cases([case]))} runs with {name} and its result is "
                                       f"{_results([result])}.")
    elif cited or ran:
        parts = []
        if cited:
            cases = sorted({c for c, *_ in cited})
            parts.append(f"{_cases(cases)} cite{'' if len(cases) > 1 else 's'} {cited[0][1]} in {len(cited)} result"
                         f"{'s' if len(cited) > 1 else ''} ({_results(res for *_, res in cited)})")
        if ran:
            parts.append(f"{_cases(sorted({c for c, _ in ran}))} ran with {ran[0][1]}")
        out["tests_passing"] = (True, f"{_cap('; '.join(parts))}, and none fails.")
    else:
        why = "no reference case cites this change's rules yet" if rules or data else "there's no rule to test yet"
        out["tests_passing"] = (False, f"{defined} rule tests are defined, but {why}." if defined else
                                f"{why[0].upper()}{why[1:]}.")
    approvals = [r for r in rules if r["status"] in ("approved", "live") and r.get("approved_by")]
    local = [(v, reg["local"].get(v["version_id"]) or {}) for v in versions]
    dated = [(v, d) for v, d in local if d.get("approved_on") or v.get("approved_on")]
    deployed = deployments(versions, reg)
    deploy_words = (f" In use here since {long_date(deployed[0][1])}." if deployed else "")
    if approvals:
        r = approvals[0]
        out["approved"] = (True, f"{_title(r)} is {r['status']}, approved by {r['approved_by']}." + deploy_words)
    elif dated:
        v, d = dated[0]
        out["approved"] = (True, f"{_cap(_release(v))} was approved on "
                                 f"{long_date(parse_date(d.get('approved_on') or v.get('approved_on')))}"
                                 f"{' by ' + d['approved_by'] if d.get('approved_by') else ''}." + deploy_words)
    elif deployed:
        v, on = deployed[0]
        out["approved"] = (True, f"{_cap(_release(v))} has been in use here since {long_date(on)}, though the "
                                 f"registry records no separate approval.")
    elif data:
        out["approved"] = (False, f"The registry records no approval or deployment here of {_release(data[0])} "
                                  f"yet.")
    else:
        out["approved"] = (False, "The registry has no approval for this change's rules yet.")
    out["staff_told"] = (False, "The registry doesn't record who was told; a person marks this step.")
    return out


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def by_ids(version_ids, reg: dict) -> tuple[list[dict], list[dict]]:
    """The registry versions with these ids, and the live rule versions that use them."""
    versions = [reg["versions"][v] for v in version_ids if v in reg["versions"]]
    ids = {v["version_id"] for v in versions}
    return versions, [r for r in reg["rules"] if r["version_id"] in ids and r["status"] != "retired"]


def deployments(versions: list[dict], reg: dict) -> list[tuple[dict, dt.date]]:
    """The matched releases this system has deployed, earliest first (version_deployment, or the version's own date)."""
    out = []
    for v in versions:
        on = parse_date((reg["local"].get(v["version_id"]) or {}).get("deployed_on") or v.get("deployed_on"))
        if on:
            out.append((v, on))
    return sorted(out, key=lambda x: x[1])


def derive(con, rows: list[dict], history: dict[str, list]) -> None:
    """Set each row's readiness from the registry and a person's marks, with a receipt per step, and the day its
    release reached this system (deployed_on), when the registry records one."""
    reg = registry(con)
    for r in rows:
        marks = r.get("readiness") or {}
        who = _marks(history.get(r["item_id"], []))
        found = evidence(r, reg)
        deployed = deployments(match(r, reg)[0], reg)
        r["deployed_on"] = deployed[0][1] if deployed else None
        receipts, ready = [], {}
        for step in READINESS_KEYS:
            done, basis = found[step]
            person = bool(marks.get(step))
            if person:
                by, when = who.get(step, ("a person", None))
                basis = (basis + " " if done else "") + f"Marked done by {by}" + \
                    (f" on {long_date(parse_date(when))}." if when else ".")
            ready[step] = done or person
            receipts.append({"id": step, "step": step, "done": ready[step],
                             "by": "registry and person" if done and person else "registry" if done else
                             "person" if person else None, "basis": basis})
        r["readiness"] = ready
        r["readiness_receipts"] = receipts


def _marks(history: list) -> dict[str, tuple[str, object]]:
    """Who last marked each step done, from the item's readiness events."""
    out: dict[str, tuple[str, object]] = {}
    for e in history:
        if e["event"] == "readiness" and isinstance(e["detail"], dict):
            for step, change in (e["detail"].get("changes") or {}).items():
                if isinstance(change, list) and len(change) == 2 and change[1]:
                    out[step] = (e.get("actor") or "a person", e.get("ts"))
    return out


# --- readiness over a window -------------------------------------------------------------------------------------------
STEPS_PER_CHANGE = len(READINESS_KEYS)


def counts(row: dict) -> bool:
    """Whether a change counts in a readiness sum: not dismissed, and not an expected event that a published change has
    confirmed (that change counts instead)."""
    return row.get("status") != "dismissed" and not (
        row.get("kind") == "expected" and (row.get("status") == "confirmed" or row.get("confirmed_by")))


def is_ready(row: dict, today: dt.date) -> bool:
    """Ready here: its four steps are done, or the registry records its release deployed by today."""
    on = parse_date(row.get("deployed_on"))
    return all((row.get("readiness") or {}).get(k) for k in READINESS_KEYS) or bool(on and on <= today)


def summarize(rows: list[dict], key: str, label: str, lo: dt.date, hi: dt.date, today: dt.date) -> dict:
    """Readiness over the changes taking effect from lo to hi (both included). count (the steps done) is the sum of
    the receipts' counts, one receipt per change."""
    picked = sorted((r for r in rows if counts(r) and (d := parse_date(r.get("effective_on"))) and lo <= d <= hi),
                    key=lambda r: (parse_date(r.get("effective_on")), r["item_id"]))
    by_step = {k: 0 for k in READINESS_KEYS}
    receipts = []
    for r in picked:
        steps = [k for k in READINESS_KEYS if (r.get("readiness") or {}).get(k)]
        for k in steps:
            by_step[k] += 1
        receipts.append({"id": r["item_id"], "count": len(steps), "steps": steps, "ready": is_ready(r, today),
                         "title": r.get("title"), "effective_on": parse_date(r.get("effective_on")),
                         "deployed_on": parse_date(r.get("deployed_on"))})
    done = sum(x["count"] for x in receipts)
    when = long_date(lo) if lo == hi else f"from {long_date(lo)} to {long_date(hi)}"
    return {"key": key, "label": label, "from": lo, "to": hi,
            "scope": (f"Changes taking effect {'on ' if lo == hi else ''}{when}, not dismissed; an expected event "
                      f"that a published change confirmed counts once, as that change. Each change has "
                      f"{STEPS_PER_CHANGE} steps, and it's ready when they're all done or its release is in use here."),
            "changes": len(picked), "not_ready": sum(1 for x in receipts if not x["ready"]), "steps_done": done,
            "steps_total": STEPS_PER_CHANGE * len(picked), "by_step": by_step,
            "item_ids": [x["id"] for x in receipts], "count": done, "receipts": receipts}


def _months_back(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    m += 1
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(y, m, min(day.day, last))


def cluster_date(rows: list[dict], today: dt.date) -> dt.date | None:
    """The next day many changes take effect: the first day within 60 days with 3 or more, else the busiest day
    within 60 days (the earliest of a tie), else the next day any change takes effect."""
    by_day: dict[dt.date, int] = {}
    for r in rows:
        d = parse_date(r.get("effective_on"))
        if counts(r) and d and d >= today:
            by_day[d] = by_day.get(d, 0) + 1
    ahead = sorted(by_day)
    soon = [d for d in ahead if d <= today + dt.timedelta(days=60)]
    return (next((d for d in soon if by_day[d] >= 3), None)
            or (max(soon, key=lambda d: (by_day[d], -d.toordinal())) if soon else None)
            or (ahead[0] if ahead else None))


def window_range(today: dt.date) -> tuple[dt.date, dt.date]:
    """The dates the standard windows cover, for loading their rows."""
    return _months_back(today, 6), today + dt.timedelta(days=60)


def windows(rows: list[dict], today: dt.date) -> list[dict]:
    """The standard windows, in this order: the next cluster date (key: its date), the next 30 days (next30), and
    the last 6 months (in_effect, where not_ready is what the views show)."""
    out = []
    day = cluster_date(rows, today)
    if day:
        out.append(summarize(rows, day.isoformat(), f"{day.day} {day:%b %Y}", day, day, today))
    out.append(summarize(rows, "next30", "Next 30 days", today, today + dt.timedelta(days=30), today))
    out.append(summarize(rows, "in_effect", "In effect, last 6 months", _months_back(today, 6),
                         today - dt.timedelta(days=1), today))
    return out
