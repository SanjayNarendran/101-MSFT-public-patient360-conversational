"""The rules registry: versions with two clocks, local deployment per health system, rules and their versions.

Clocks (SPEC 3.1):
- valid time: a version applies to service dates with valid_from <= date < valid_to (valid_to NULL: open-ended);
- recorded time: the registry knew the version from recorded_at until superseded_at;
- local deployment, per health system (table version_deployment): when that system started using it.

select_version(family, service_date, as_of, mode):
- mode='reproduce' ("what we decided then"): among the versions valid on the date and recorded by as_of, the one in
  use at as_of. A version with a deployment row for the system is in use only from its deployed_on. A superseded
  version stays in use until its successor is in use, so a correction published before the system deployed it leaves
  the old version in force until the deployment: claims priced 1 to 8 October 2026 reproduce on CMS-1849-FR, because
  the system deployed CMS-1849-CN on 9 October 2026. as_of defaults to the end of the service date.
- mode='reprice' ("what it comes to under version X"): version_id when given; otherwise the latest recorded version
  valid on the date that is current at as_of (default now).

rules_for(module, on_date, as_of, mode) applies the same clocks to each rule's versions through the version rows they
link to. Reproduction uses rule versions that are live or retired, repricing also approved ones. A rule version stays
in use until a successor of the same rule is eligible and available: approving version 2 leaves version 1 in force
until version 2 goes live (and, where the system tracks deployments, is deployed).

Dates may be date objects or ISO strings; an as_of given as a date means the end of that day.
"""
from __future__ import annotations

import datetime as dt
import logging
from collections import Counter
from typing import Any, Callable

import duckdb

from ccc import db, paths

log = logging.getLogger("ccc.rules")

MODES = ("reproduce", "reprice")
STATUSES = ("draft", "approved", "live", "retired")
KINDS = ("signal", "coding", "setting", "edit", "payer_policy", "quality", "pricing", "query_template")
MODULES = ("inpatient", "denials", "quality", "status", "emergency", "profee", "outpatient", "hcc", "births",
           "crossrecord", "all")
VERSION_FIELDS = ("family", "label", "valid_from", "valid_to", "published_on", "recorded_at", "superseded_at",
                  "approved_on", "deployed_on", "source_url", "source_sha256", "notes")
_DATE_FIELDS = {"valid_from", "valid_to", "published_on", "approved_on", "deployed_on"}
_TS_FIELDS = {"recorded_at", "superseded_at"}
_STATUS_FOR = {"reproduce": {"live", "retired"}, "reprice": {"approved", "live", "retired"}}

Con = duckdb.DuckDBPyConnection | None


# --- dates ------------------------------------------------------------------------------------------------------------
def to_date(x: Any) -> dt.date | None:
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    s = str(x).strip()
    return dt.date.fromisoformat(s[:10])


def to_ts(x: Any) -> dt.datetime | None:
    """A naive local timestamp; a date means midnight at its start."""
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x if x.tzinfo is None else x.astimezone(db.TZ).replace(tzinfo=None)
    if isinstance(x, dt.date):
        return dt.datetime.combine(x, dt.time())
    s = str(x).strip()
    if len(s) == 10:
        return dt.datetime.combine(dt.date.fromisoformat(s), dt.time())
    return to_ts(dt.datetime.fromisoformat(s))


def as_of_ts(x: Any) -> dt.datetime | None:
    """as_of as a timestamp: a bare date (or YYYY-MM-DD string) means the end of that day."""
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return to_ts(x)
    if isinstance(x, dt.date) or (isinstance(x, str) and len(x.strip()) == 10):
        return dt.datetime.combine(to_date(x), dt.time.max)
    return to_ts(x)


def _norm(field: str, value: Any) -> Any:
    if field in _DATE_FIELDS:
        return to_date(value)
    if field in _TS_FIELDS:
        return to_ts(value)
    return value


# --- versions ---------------------------------------------------------------------------------------------------------
def get_version(version_id: str, con: Con = None) -> dict | None:
    r = db.rows("SELECT * FROM version WHERE version_id = ?", [version_id], con=con)
    return r[0] if r else None


def add_version(version_id: str, family: str | None = None, label: str | None = None, valid_from: Any = None,
                valid_to: Any = None, published_on: Any = None, recorded_at: Any = None, superseded_at: Any = None,
                approved_on: Any = None, deployed_on: Any = None, source_url: str | None = None,
                source_sha256: str | None = None, notes: str | None = None, con: Con = None) -> dict:
    """Record a version, or update the fields given for one already recorded (fields left as None don't change).

    A new version needs a family. recorded_at defaults to the publication date, then valid_from, then now: the registry
    stands in for the health system's own history, which recorded each version when it was published. Without a
    publication date the default never lies in the future (a version effective next year is recorded now), and an
    update heals a stored recorded_at that does.
    """
    given = {k: _norm(k, v) for k, v in dict(
        family=family, label=label, valid_from=valid_from, valid_to=valid_to, published_on=published_on,
        recorded_at=recorded_at, superseded_at=superseded_at, approved_on=approved_on, deployed_on=deployed_on,
        source_url=source_url, source_sha256=source_sha256, notes=notes).items() if v is not None}
    with db.use(con, write=True) as c:
        cur = get_version(version_id, c)
        if cur:
            if family and cur["family"] != family:
                raise ValueError(f"version {version_id} is in family {cur['family']}, not {family}")
            row = {**cur, **given}
        else:
            if not family:
                raise ValueError(f"version {version_id} is new: give its family")
            row = {"version_id": version_id, **{k: None for k in VERSION_FIELDS}, **given}
            row["label"] = row["label"] or version_id
            row["recorded_at"] = row["recorded_at"] or to_ts(row["published_on"] or row["valid_from"]) or db.now()
        # A version effective next year with no publication date is recorded now, never on its effective date (a stored
        # value like that is healed on update). A future publication date keeps it unknown until it is published.
        if (row["recorded_at"] and row["recorded_at"] > db.now() and "recorded_at" not in given
                and not row.get("published_on")):
            row["recorded_at"] = db.now()
        if row["valid_from"] and row["valid_to"] and row["valid_to"] <= row["valid_from"]:
            raise ValueError(f"version {version_id}: valid_to {row['valid_to']} isn't after valid_from {row['valid_from']}")
        db.upsert("version", [row], key="version_id", con=c)
    return row


def supersede(version_id: str, by_version_id: str, at: Any = None, con: Con = None) -> None:
    """Record that by_version_id replaced version_id at `at` (default now). Both must be in the same family."""
    at = to_ts(at) or db.now()
    with db.use(con, write=True) as c:
        old, new = get_version(version_id, c), get_version(by_version_id, c)
        if not old or not new:
            raise KeyError(f"unknown version: {version_id if not old else by_version_id}")
        if old["family"] != new["family"]:
            raise ValueError(f"{version_id} ({old['family']}) and {by_version_id} ({new['family']}) are different families")
        c.execute("UPDATE version SET superseded_at = ? WHERE version_id = ?", [at, version_id])
        db.upsert("version_supersession", [{"version_id": version_id, "by_version_id": by_version_id,
                                            "superseded_at": at, "recorded_at": at}],
                  key=["version_id", "by_version_id"], con=c)


def _local_event(version_id: str, system_id: str | None, con: Con, **fields: Any) -> dict:
    sys_id = system_id or paths.SYSTEM_ID
    with db.use(con, write=True) as c:
        if not get_version(version_id, c):
            raise KeyError(f"unknown version: {version_id}")
        cur = db.rows("SELECT * FROM version_deployment WHERE system_id = ? AND version_id = ?", [sys_id, version_id], con=c)
        on = fields.get("deployed_on") or fields.get("approved_on")
        row = cur[0] if cur else {"system_id": sys_id, "version_id": version_id, "recorded_at": to_ts(on) or db.now()}
        row.update({k: v for k, v in fields.items() if v is not None})
        db.upsert("version_deployment", [row], key=["system_id", "version_id"], con=c)
        if sys_id == paths.SYSTEM_ID:
            c.execute("UPDATE version SET approved_on = ?, deployed_on = ? WHERE version_id = ?",
                      [row.get("approved_on"), row.get("deployed_on"), version_id])
    return row


def mark_approved(version_id: str, on: Any = None, by: str | None = None, system_id: str | None = None,
                  notes: str | None = None, con: Con = None) -> dict:
    """The system approved the version for local use (default today). From here its deployment is tracked."""
    return _local_event(version_id, system_id, con, approved_on=to_date(on) or db.now().date(), approved_by=by, notes=notes)


def mark_deployed(version_id: str, on: Any = None, by: str | None = None, system_id: str | None = None,
                  notes: str | None = None, con: Con = None) -> dict:
    """The system started using the version on `on` (default today)."""
    return _local_event(version_id, system_id, con, deployed_on=to_date(on) or db.now().date(), deployed_by=by, notes=notes)


_CLOCKS = """
SELECT v.*, d.system_id AS d_system_id, d.approved_on AS d_approved_on, d.approved_by AS d_approved_by,
       d.deployed_on AS d_deployed_on, d.deployed_by AS d_deployed_by, d.notes AS d_notes
FROM version v LEFT JOIN version_deployment d ON d.version_id = v.version_id AND d.system_id = ?
"""


def _with_local(r: dict, system_id: str) -> dict:
    """Moves the joined deployment columns into r['local']; for the active system, version.deployed_on counts too."""
    d = {k[2:]: r.pop(k) for k in list(r) if k.startswith("d_")}
    tracked = d["system_id"] is not None
    local = {"system_id": system_id, "tracked": tracked, "approved_on": d["approved_on"], "approved_by": d["approved_by"],
             "deployed_on": d["deployed_on"], "deployed_by": d["deployed_by"], "notes": d["notes"]}
    if not tracked and system_id == paths.SYSTEM_ID and (r.get("deployed_on") or r.get("approved_on")):
        local.update(tracked=True, approved_on=r.get("approved_on"), deployed_on=r.get("deployed_on"))
    r["local"] = local
    return r


def _clock_rows(where: str, params: list, system_id: str, con: Con) -> list[dict]:
    rows = db.rows(_CLOCKS + " WHERE " + where, [system_id, *params], con=con)
    return [_with_local(r, system_id) for r in rows]


def _successors(con: Con, ids: list[str]) -> dict[str, list[str]]:
    if not ids:
        return {}
    out: dict[str, list[str]] = {}
    for r in db.rows("SELECT version_id, by_version_id FROM version_supersession WHERE version_id IN (SELECT unnest(?))",
                     [ids], con=con):
        out.setdefault(r["version_id"], []).append(r["by_version_id"])
    return out


def versions(family: str | None = None, system_id: str | None = None, con: Con = None) -> list[dict]:
    """Every version (of one family), with both clocks and the system's local dates under 'local'."""
    sys_id = system_id or paths.SYSTEM_ID
    with db.use(con) as c:
        rows = _clock_rows("(? IS NULL OR v.family = ?)", [family, family], sys_id, c)
        succ = _successors(c, [r["version_id"] for r in rows])
    for r in rows:
        r["superseded_by"] = succ.get(r["version_id"], [])
    return sorted(rows, key=lambda r: (r["family"], r["valid_from"] or dt.date.min, r["recorded_at"] or dt.datetime.min,
                                       r["version_id"]))


# --- selection ----------------------------------------------------------------------------------------------------
def _in_force(v: dict, d: dt.date) -> bool:
    return (v["valid_from"] is None or v["valid_from"] <= d) and (v["valid_to"] is None or d < v["valid_to"])


def _known(v: dict, at: dt.datetime) -> bool:
    return v["recorded_at"] is None or v["recorded_at"] <= at


def _current(v: dict, at: dt.datetime) -> bool:
    return v["superseded_at"] is None or v["superseded_at"] > at


def _available(v: dict, at: dt.datetime) -> bool:
    """Recorded by `at` and, where the system tracks its deployment, deployed by then."""
    local = v["local"]
    return _known(v, at) and (not local["tracked"] or (local["deployed_on"] is not None and local["deployed_on"] <= at.date()))


def _in_use(v: dict, at: dt.datetime, successors: dict[str, list[str]], every: dict[str, dict]) -> bool:
    """Available, and either current or superseded by successors none of which is in use yet. `every` holds the
    versions that may take over (for a rule: the versions linked to its eligible rule versions). A version superseded
    with no successor recorded was withdrawn."""
    if not _available(v, at):
        return False
    if _current(v, at):
        return True
    links = successors.get(v["version_id"], [])
    if not links:
        return False
    return not any(_available(every[s], at) for s in links if s in every)


def _pick(cands: list[dict], d: dt.date, mode: str, at: dt.datetime, successors: dict[str, list[str]],
          every: dict[str, dict]) -> dict | None:
    if mode == "reprice":
        pool = [v for v in cands if _in_force(v, d) and _known(v, at) and _current(v, at)]
    else:
        pool = [v for v in cands if _in_force(v, d) and _in_use(v, at, successors, every)]
    if not pool:
        return None
    return max(pool, key=lambda v: (v["recorded_at"] or dt.datetime.min, v["published_on"] or dt.date.min,
                                    v["version_id"], str(v.get("version") or "")))


def _check_mode(mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, not {mode!r}")


def _default_as_of(as_of: Any, d: dt.date, mode: str) -> dt.datetime:
    if as_of not in (None, ""):
        return as_of_ts(as_of)
    return dt.datetime.combine(d, dt.time.max) if mode == "reproduce" else db.now()


def select_version(family: str, service_date: Any, as_of: Any = None, mode: str = "reproduce",
                   version_id: str | None = None, system_id: str | None = None, con: Con = None) -> dict | None:
    """The version of `family` that applies to `service_date` under the chosen clock (see the module docstring).

    version_id pins the version whatever the mode (repricing under version X). Returns the version row with the
    system's local dates under 'local' and how it was chosen under 'selection', or None when nothing applies.
    """
    _check_mode(mode)
    d = to_date(service_date)
    sys_id = system_id or paths.SYSTEM_ID
    at = _default_as_of(as_of, d, mode)
    with db.use(con) as c:
        if version_id:
            found = _clock_rows("v.version_id = ?", [version_id], sys_id, c)
            if not found:
                raise KeyError(f"unknown version: {version_id}")
            if found[0]["family"] != family:
                raise ValueError(f"version {version_id} is in family {found[0]['family']}, not {family}")
            chosen, reason = found[0], "pinned"
        else:
            every = {v["version_id"]: v for v in _clock_rows("v.family = ?", [family], sys_id, c)}
            successors = _successors(c, list(every))
            chosen, reason = _pick(list(every.values()), d, mode, at, successors, every), mode
    if chosen is None:
        return None
    chosen["selection"] = {"family": family, "service_date": d, "as_of": at, "mode": mode, "system_id": sys_id,
                           "reason": reason, "valid_on_date": _in_force(chosen, d)}
    return chosen


# --- rules --------------------------------------------------------------------------------------------------------
def add_rule(rule_id: str, kind: str, module: str, title: str, owner: str | None = None, citation: str | None = None,
             con: Con = None) -> dict:
    """Record a rule (or update it). kind and module come from the lists in SPEC 3.1; module 'all' means every module."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, not {kind!r}")
    if module not in MODULES:
        raise ValueError(f"module must be one of {MODULES}, not {module!r}")
    row = {"rule_id": rule_id, "kind": kind, "module": module, "title": title, "owner": owner, "citation": citation}
    db.upsert("rule", [row], key="rule_id", con=con)
    return row


def add_rule_version(rule_id: str, version: str, version_id: str | None, body: dict, status: str = "draft",
                     precedence: int = 0, change_note: str | None = None, approved_by: str | None = None,
                     tests: list[dict] | None = None, con: Con = None) -> dict:
    """Record a version of a rule. version_id links it to the version row that carries its clocks.

    tests: optional [{test_id, input, expected, case_ref}], stored in rule_test.
    """
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, not {status!r}")
    row = {"rule_id": rule_id, "version": str(version), "version_id": version_id, "status": status,
           "precedence": int(precedence), "body": body, "change_note": change_note, "approved_by": approved_by}
    with db.use(con, write=True) as c:
        if not db.scalar("SELECT count(*) FROM rule WHERE rule_id = ?", [rule_id], con=c):
            raise KeyError(f"unknown rule: {rule_id} (add_rule first)")
        db.upsert("rule_version", [row], key=["rule_id", "version"], con=c)
        for t in tests or []:
            add_rule_test(rule_id, version, t["test_id"], t.get("input"), t.get("expected"), t.get("case_ref"), con=c)
    return row


def add_rule_test(rule_id: str, version: str, test_id: str, input: Any, expected: Any, case_ref: str | None = None,
                  con: Con = None) -> None:
    db.upsert("rule_test", [{"rule_id": rule_id, "version": str(version), "test_id": test_id, "case_ref": case_ref,
                             "input": input, "expected": expected}], key=["rule_id", "version", "test_id"], con=con)


def set_rule_status(rule_id: str, version: str, status: str, approved_by: str | None = None, con: Con = None) -> None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, not {status!r}")
    with db.use(con, write=True) as c:
        if not db.scalar("SELECT count(*) FROM rule_version WHERE rule_id = ? AND version = ?", [rule_id, str(version)], con=c):
            raise KeyError(f"unknown rule version: {rule_id} {version}")
        c.execute("UPDATE rule_version SET status = ?, approved_by = coalesce(?, approved_by) WHERE rule_id = ? AND version = ?",
                  [status, approved_by, rule_id, str(version)])


_RULE_VERSIONS = """
SELECT r.rule_id, r.kind, r.module, r.title, r.owner, r.citation,
       rv.version, rv.version_id AS rv_version_id, rv.status, rv.precedence, rv.body, rv.change_note, rv.approved_by,
       (SELECT count(*) FROM rule_test t WHERE t.rule_id = rv.rule_id AND t.version = rv.version) AS tests
FROM rule r JOIN rule_version rv USING (rule_id)
"""
_NO_CLOCKS = {"family": None, "label": None, "valid_from": None, "valid_to": None, "published_on": None,
              "recorded_at": None, "superseded_at": None, "approved_on": None, "deployed_on": None, "source_url": None,
              "source_sha256": None, "notes": None}


def _rule_rows(where: str, params: list, system_id: str, con: Con) -> tuple[list[dict], dict[str, list[str]]]:
    """Rule versions matching `where`, each merged with its version row's clocks, and the supersession links."""
    rows = db.rows(_RULE_VERSIONS + " WHERE " + where, params, con=con)
    ids = sorted({r["rv_version_id"] for r in rows if r["rv_version_id"]})
    linked = {v["version_id"]: v for v in _clock_rows("v.version_id IN (SELECT unnest(?))", [ids], system_id, con)} if ids else {}
    successors = _successors(con, ids)
    out = []
    for r in rows:
        vid = r.pop("rv_version_id")
        clocks = linked.get(vid) or {**_NO_CLOCKS, "local": {"system_id": system_id, "tracked": False}}
        out.append({**r, **{k: v for k, v in clocks.items() if k not in ("version_id",)}, "version_id": vid})
    return out, successors


def rules_for(module: str, on_date: Any, as_of: Any = None, mode: str = "reproduce", system_id: str | None = None,
              kind: str | None = None, include_drafts: bool = False, con: Con = None) -> list[dict]:
    """The version of each rule in force for `module` (and module 'all') on `on_date` under the chosen clock.

    Reproduction uses rule versions whose status is live or retired; repricing also approved ones (and drafts with
    include_drafts=True). Each result carries the rule, its version, the parsed body and the clocks of its version row.
    Sorted by precedence (highest first), then rule_id.
    """
    _check_mode(mode)
    d = to_date(on_date)
    sys_id = system_id or paths.SYSTEM_ID
    at = _default_as_of(as_of, d, mode)
    statuses = _STATUS_FOR[mode] | ({"draft"} if include_drafts else set())
    with db.use(con) as c:
        rows, successors = _rule_rows("(r.module = ? OR r.module = 'all' OR ? = 'all') AND (? IS NULL OR r.kind = ?)",
                                      [module, module, kind, kind], sys_id, c)
    by_rule: dict[str, list[dict]] = {}
    for r in rows:
        if r["status"] in statuses:
            by_rule.setdefault(r["rule_id"], []).append(r)
    chosen = []
    for rule_id, cands in by_rule.items():
        # Only this rule's eligible versions can take over from a superseded one: an approved version that isn't
        # live yet leaves the live one in use.
        eligible = {c["version_id"]: c for c in cands if c["version_id"]}
        v = _pick(cands, d, mode, at, successors, eligible)
        if v:
            v["selection"] = {"on_date": d, "as_of": at, "mode": mode, "system_id": sys_id}
            chosen.append(v)
    return sorted(chosen, key=lambda r: (-(r["precedence"] or 0), r["rule_id"]))


def list_rules(module: str | None = None, kind: str | None = None, system_id: str | None = None,
               con: Con = None) -> list[dict]:
    """Every rule (of a module, including 'all', or of a kind) with all its versions and their clocks, bodies left out."""
    sys_id = system_id or paths.SYSTEM_ID
    with db.use(con) as c:
        rows, _ = _rule_rows("(? IS NULL OR r.module = ? OR r.module = 'all') AND (? IS NULL OR r.kind = ?)",
                                [module, module, kind, kind], sys_id, c)
    rules: dict[str, dict] = {}
    for r in rows:
        rule = rules.setdefault(r["rule_id"], {k: r[k] for k in ("rule_id", "kind", "module", "title", "owner", "citation")}
                                | {"versions": []})
        rule["versions"].append({k: v for k, v in r.items() if k not in ("kind", "module", "title", "owner", "citation", "body")})
    for rule in rules.values():
        rule["versions"].sort(key=_version_order)
    return sorted(rules.values(), key=lambda r: (r["module"], r["kind"], r["rule_id"]))


def _version_order(v: dict) -> tuple:
    return (v.get("valid_from") or dt.date.min, v.get("recorded_at") or dt.datetime.min, str(v.get("version")))


def get_rule(rule_id: str, con: Con = None) -> dict | None:
    r = db.rows("SELECT * FROM rule WHERE rule_id = ?", [rule_id], con=con)
    return r[0] if r else None


def history(rule_id: str, system_id: str | None = None, con: Con = None) -> dict | None:
    """The rule and every version, oldest first, with both clocks, local dates, body and tests. None if unknown."""
    sys_id = system_id or paths.SYSTEM_ID
    with db.use(con) as c:
        rule = get_rule(rule_id, c)
        if not rule:
            return None
        rows, _ = _rule_rows("r.rule_id = ?", [rule_id], sys_id, c)
        tests = db.rows("SELECT * FROM rule_test WHERE rule_id = ? ORDER BY version, test_id", [rule_id], con=c)
    for r in rows:
        for k in ("rule_id", "kind", "module", "title", "owner", "citation"):
            r.pop(k, None)
        r["tests"] = [t for t in tests if t["version"] == r["version"]]
    return {**rule, "versions": sorted(rows, key=_version_order)}


def get_rule_version(rule_id: str, version: str, system_id: str | None = None, con: Con = None) -> dict | None:
    h = history(rule_id, system_id, con)
    if not h:
        return None
    return next((v for v in h["versions"] if v["version"] == str(version)), None)


# --- diff ---------------------------------------------------------------------------------------------------------
def _path(parts: tuple) -> str:
    out = ""
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out or "(body)"


def _scalar(x: Any) -> bool:
    return x is None or isinstance(x, (str, int, float, bool))


def _diff_values(a: Any, b: Any, at: tuple = ()) -> list[dict]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b), key=str):
            if k not in a:
                out.append({"path": _path(at + (k,)), "op": "added", "to": b[k]})
            elif k not in b:
                out.append({"path": _path(at + (k,)), "op": "removed", "from": a[k]})
            else:
                out += _diff_values(a[k], b[k], at + (k,))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if all(_scalar(x) for x in a + b):
            ca, cb = Counter(map(repr, a)), Counter(map(repr, b))
            if ca == cb:
                return [] if a == b else [{"path": _path(at), "op": "reordered", "from": a, "to": b}]
            gone = [x for x in a if (ca - cb)[repr(x)] > 0]
            new = [x for x in b if (cb - ca)[repr(x)] > 0]
            return ([{"path": _path(at), "op": "removed", "from": x} for x in dict.fromkeys(gone)]
                    + [{"path": _path(at), "op": "added", "to": x} for x in dict.fromkeys(new)])
        if all(isinstance(x, dict) and "id" in x for x in a + b):
            ia, ib = {x["id"]: x for x in a}, {x["id"]: x for x in b}
            out = []
            for k in list(ia) + [k for k in ib if k not in ia]:
                if k not in ib:
                    out.append({"path": _path(at + (k,)), "op": "removed", "from": ia[k]})
                elif k not in ia:
                    out.append({"path": _path(at + (k,)), "op": "added", "to": ib[k]})
                else:
                    out += _diff_values(ia[k], ib[k], at + (k,))
            return out
        out = []
        for i in range(max(len(a), len(b))):
            if i >= len(b):
                out.append({"path": _path(at + (i,)), "op": "removed", "from": a[i]})
            elif i >= len(a):
                out.append({"path": _path(at + (i,)), "op": "added", "to": b[i]})
            else:
                out += _diff_values(a[i], b[i], at + (i,))
        return out
    if a == b and type(a) is type(b):
        return []
    return [{"path": _path(at), "op": "changed", "from": a, "to": b}]


_META = ("version_id", "status", "precedence", "change_note", "approved_by", "family", "label", "valid_from",
         "valid_to", "published_on", "recorded_at", "superseded_at", "source_url")


def diff(rule_id: str, a: str, b: str, system_id: str | None = None, con: Con = None) -> dict:
    """What changed from version a to version b of a rule: body changes by JSON path, and changes to the clocks."""
    h = history(rule_id, system_id, con)
    if not h:
        raise KeyError(f"unknown rule: {rule_id}")
    va = next((v for v in h["versions"] if v["version"] == str(a)), None)
    vb = next((v for v in h["versions"] if v["version"] == str(b)), None)
    if not va or not vb:
        raise KeyError(f"unknown version of {rule_id}: {a if not va else b}")
    changes = _diff_values(va["body"] or {}, vb["body"] or {})
    meta = [{"field": f, "from": va.get(f), "to": vb.get(f)} for f in _META if va.get(f) != vb.get(f)]
    n = Counter(c["op"] for c in changes)
    parts = [f"{n[o]} {o}" for o in ("added", "removed", "changed", "reordered") if n[o]]
    summary = (f"{len(changes)} change{'s' if len(changes) != 1 else ''} to the rule body from {a} to {b}"
               + (f": {', '.join(parts)}." if parts else "."))
    keep = ("version", "version_id", "status", "valid_from", "valid_to", "recorded_at", "superseded_at", "published_on")
    return {"rule_id": rule_id, "a": {k: va.get(k) for k in keep}, "b": {k: vb.get(k) for k in keep},
            "changes": changes, "meta_changes": meta, "summary": summary}


# --- impact -------------------------------------------------------------------------------------------------------
ImpactFn = Callable[[dict], dict]
_impact: dict[str, ImpactFn] = {}


def register_impact(family: str, fn: ImpactFn) -> None:
    """Plug in the calculator that lists the encounters a version or rule version would change.

    `family` is a version family (msdrg_weights, signal_criteria, ...), a rule kind or a rule_id; the most specific
    match wins (rule_id, then family, then kind). fn(spec) gets {rule_id, version, version_id, family, kind, module,
    body, previous} (previous: the version it replaces, if any) and returns a dict with at least `count` and
    `receipts` ([{id, count}] or [{id, amount}], summing to the totals, see tools/reconcile_check.py).
    """
    _impact[family] = fn


def impact_calculators() -> list[str]:
    return sorted(_impact)


def impact(rule_id: str | None = None, version: str | None = None, version_id: str | None = None,
           system_id: str | None = None, con: Con = None) -> dict:
    """Run the registered impact calculator for a rule version or a version. Never sums separate findings."""
    if not rule_id and not version_id:
        raise ValueError("give rule_id (and version) or version_id")
    sys_id = system_id or paths.SYSTEM_ID
    with db.use(con) as c:
        if rule_id:
            h = history(rule_id, sys_id, c)
            if not h:
                raise KeyError(f"unknown rule: {rule_id}")
            vs = h["versions"]
            if not vs:
                raise KeyError(f"{rule_id} has no versions")
            cur = next((v for v in vs if v["version"] == str(version)), None) if version else vs[-1]
            if not cur:
                raise KeyError(f"unknown version of {rule_id}: {version}")
            i = vs.index(cur)
            spec = {"rule_id": rule_id, "version": cur["version"], "version_id": cur["version_id"],
                    "family": cur.get("family"), "kind": h["kind"], "module": h["module"], "body": cur["body"],
                    "previous": vs[i - 1] if i else None}
            keys = [rule_id, cur.get("family"), h["kind"]]
        else:
            v = get_version(version_id, c)
            if not v:
                raise KeyError(f"unknown version: {version_id}")
            prev = db.rows("SELECT version_id FROM version_supersession WHERE by_version_id = ?", [version_id], con=c)
            spec = {"rule_id": None, "version": None, "version_id": version_id, "family": v["family"], "kind": None,
                    "module": None, "body": None, "previous": get_version(prev[0]["version_id"], c) if prev else None}
            keys = [v["family"]]
    fn = next((_impact[k] for k in keys if k and k in _impact), None)
    head = {k: spec[k] for k in ("rule_id", "version", "version_id", "family", "kind", "module")}
    if fn is None:
        return {**head, "available": False, "count": 0, "receipts": [],
                "message": f"No impact calculator is registered for {', '.join(k for k in keys if k)} yet."}
    result = dict(fn(spec) or {})
    result.setdefault("receipts", [])
    return {**head, "available": True, **result}
