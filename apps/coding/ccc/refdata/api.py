"""Look up codes by date: which release applies, whether a code is valid, its conventions, index terms and the
risk and quality groupings it feeds.

Dates pick versions under the registry's rules (ccc.rules.registry.select_version): ICD-10-CM/PCS change on 1 October
and 1 April, HCPCS by quarter, CPT by calendar year, CMS-HCC by year of service, Elixhauser by fiscal year. Without
`as_of` a lookup uses what is known now (mode 'reprice'); with `as_of` it reproduces what was known then
('reproduce'). Every function takes an optional `con`; without one it opens a short read-only connection per call,
so batch callers should pass theirs (or wrap the batch in `using(con)`). Results are cached; `clear_cache()` after
reloading the tables.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
import re
import threading
from typing import Any, Iterator

from .common import db_path, dotted, family_key, norm_code, to_date

_local = threading.local()
_cache: dict[tuple, Any] = {}
_CACHE_MAX = 200_000

CODE_FAMILIES = ("icd10cm", "icd10pcs", "hcpcs", "cpt")
CPT_NOTICE = "CPT © American Medical Association. All rights reserved."
NAMES = {"icd10cm": "ICD-10-CM", "icd10pcs": "ICD-10-PCS", "hcpcs": "HCPCS", "cpt": "CPT", "smm": "CDC SMM",
         "hcc": "CMS-HCC", "elixhauser": "Elixhauser"}


# --- connections and caching ----------------------------------------------------------------------------------

@contextlib.contextmanager
def using(con) -> Iterator[None]:
    """Make `con` the default connection for refdata calls in this thread for the duration of the block."""
    prev = getattr(_local, "con", None)
    _local.con = con
    try:
        yield
    finally:
        _local.con = prev


@contextlib.contextmanager
def _use(con=None):
    con = con if con is not None else getattr(_local, "con", None)
    if con is not None:
        yield con
        return
    try:
        from ccc import db
    except ImportError:  # pragma: no cover
        db = None
    if db is not None:
        with db.reader() as c:
            yield c
        return
    import duckdb  # pragma: no cover

    c = duckdb.connect(str(db_path()), read_only=True)  # pragma: no cover
    try:
        yield c
    finally:
        c.close()


def clear_cache() -> None:
    _cache.clear()


_stamp: dict[str, Any] = {"db": None}


def _freshen(con) -> None:
    """Drop cached answers when calls without a connection see a different or rewritten database file."""
    if con is not None or getattr(_local, "con", None) is not None:
        return
    p = db_path()
    parts: list = [str(p)]
    for f in (p, p.with_name(p.name + ".wal")):
        try:
            st = f.stat()
            parts += [st.st_mtime_ns, st.st_size]
        except OSError:
            parts += [None, None]
    stamp = tuple(parts)
    if stamp != _stamp["db"]:
        _cache.clear()
        _stamp["db"] = stamp


def _cached(key: tuple, fn):
    if key in _cache:
        return copy.deepcopy(_cache[key])
    value = fn()
    if len(_cache) > _CACHE_MAX:
        _cache.clear()
    _cache[key] = value
    return copy.deepcopy(value)


def _rows(con, sql: str, params: list | None = None) -> list[dict]:
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    out = []
    for r in cur.fetchall():
        d = dict(zip(cols, r))
        for k in ("extra", "target_codes", "factors", "drops"):
            if isinstance(d.get(k), str):
                try:
                    d[k] = json.loads(d[k])
                except ValueError:
                    pass
        out.append(d)
    return out


def _date(value) -> dt.date:
    return to_date(value)


# --- versions -------------------------------------------------------------------------------------------------

def _select_fallback(con, family: str, d: dt.date, as_of, version_id: str | None) -> dict | None:
    if version_id:
        rows = _rows(con, "SELECT * FROM version WHERE version_id = ?", [version_id])
        return rows[0] if rows else None
    rows = _rows(con, """
        SELECT * FROM version WHERE family = ? AND (valid_from IS NULL OR valid_from <= ?)
          AND (valid_to IS NULL OR ? < valid_to)
        ORDER BY recorded_at DESC NULLS LAST, published_on DESC NULLS LAST, version_id DESC""", [family, d, d])
    if as_of is not None:
        at = as_of if isinstance(as_of, dt.datetime) else dt.datetime.combine(_date(as_of), dt.time.max)
        rows = [r for r in rows if (r["recorded_at"] is None or r["recorded_at"] <= at)
                and (r["superseded_at"] is None or r["superseded_at"] > at)]
    else:
        rows = [r for r in rows if r["superseded_at"] is None] or rows
    return rows[0] if rows else None


def version_for(family: str, on_date, *, as_of=None, mode: str | None = None, version_id: str | None = None,
                con=None) -> dict | None:
    """The version of a code family that applies on a date, or None when no recorded release covers it.

    mode 'reprice' (the default without as_of): the latest recorded version valid on the date.
    mode 'reproduce' (the default with as_of): the version in use at as_of, per the registry's two clocks.
    """
    fam = family_key(family)
    d = _date(on_date)
    mode = mode or ("reproduce" if as_of is not None else "reprice")
    _freshen(con)
    key = ("version", fam, d, str(as_of), mode, version_id)

    def pick():
        with _use(con) as c:
            try:
                from ccc.rules import registry
            except ImportError:  # pragma: no cover
                registry = None
            if registry is not None:
                try:
                    v = registry.select_version(fam, d, as_of=as_of, mode=mode, version_id=version_id, con=c)
                except KeyError:
                    return None
            else:  # pragma: no cover
                v = _select_fallback(c, fam, d, as_of, version_id)
        if v is None:
            return None
        return {k: v.get(k) for k in ("version_id", "family", "label", "valid_from", "valid_to", "published_on",
                                      "recorded_at", "superseded_at", "approved_on", "deployed_on", "source_url",
                                      "source_sha256", "notes", "selection")}

    return _cached(key, pick)


def versions(family: str | None = None, con=None) -> list[dict]:
    """Every recorded version of the code-set families (or of one), oldest first."""
    fams = [family_key(family)] if family else list(("icd10cm", "icd10pcs", "cpt", "hcpcs", "smm", "hcc",
                                                     "elixhauser"))
    with _use(con) as c:
        return _rows(c, "SELECT * FROM version WHERE family IN (SELECT unnest(?)) "
                        "ORDER BY family, valid_from NULLS FIRST, recorded_at", [fams])


# --- codes ----------------------------------------------------------------------------------------------------

def _code_row(con, family: str, code: str, version_id: str) -> dict | None:
    def q():
        with _use(con) as c:
            rows = _rows(c, "SELECT * FROM ref_code WHERE family = ? AND version_id = ? AND code = ?",
                         [family, version_id, code])
        return rows[0] if rows else None

    return _cached(("code", family, code, version_id), q)


def _shape(row: dict, v: dict) -> dict:
    out = {
        "family": row["family"], "code": row["code"], "display": dotted(row["code"], row["family"]),
        "version_id": v["version_id"], "version_label": v["label"], "short_label": row["short_label"],
        "long_label": row["long_label"], "label": row["long_label"] or row["short_label"],
        "billable": row["billable"], "chapter": row["chapter"], "extra": row.get("extra") or {},
    }
    if row["family"] == "cpt":
        out["notice"] = CPT_NOTICE
    return out


def lookup(family: str, code: str, on_date, *, as_of=None, mode=None, version_id=None, con=None) -> dict | None:
    """The code as the release valid on the date has it (label, billable flag, chapter, extra), or None."""
    fam = family_key(family)
    v = version_for(fam, on_date, as_of=as_of, mode=mode, version_id=version_id, con=con)
    if v is None:
        return None
    row = _code_row(con, fam, norm_code(code), v["version_id"])
    return _shape(row, v) if row else None


def _children(con, family: str, code: str, version_id: str, limit: int = 40) -> list[dict]:
    with _use(con) as c:
        return _rows(c, """SELECT code, long_label AS label FROM ref_code WHERE family = ? AND version_id = ?
                           AND starts_with(code, ?) AND code <> ? AND billable ORDER BY code LIMIT ?""",
                     [family, version_id, code, code, limit])


def check(family: str, code: str, on_date, *, as_of=None, mode=None, version_id=None, con=None) -> dict:
    """is_valid with the reason: {'valid': bool, 'reason': str, 'version_id', 'version_label', 'code', ...}."""
    fam = family_key(family)
    if fam not in CODE_FAMILIES:
        raise ValueError(f"validity applies to code families {CODE_FAMILIES}, not {fam}")
    c = norm_code(code)
    d = _date(on_date)
    v = version_for(fam, d, as_of=as_of, mode=mode, version_id=version_id, con=con)
    base = {"family": fam, "code": c, "display": dotted(c, fam), "on_date": d.isoformat()}
    if v is None:
        return {**base, "valid": False, "reason": f"No {NAMES[fam]} release is recorded for {d.isoformat()}.",
                "version_id": None, "version_label": None}
    base.update(version_id=v["version_id"], version_label=v["label"])
    row = _code_row(con, fam, c, v["version_id"])
    if row is None:
        return {**base, "valid": False, "reason": f"{base['display']} isn't in {NAMES[fam]} {v['label']}."}
    extra = row.get("extra") or {}
    label = row["long_label"] or row["short_label"]
    if fam in ("icd10cm", "icd10pcs") and not row["billable"]:
        kids = _children(con, fam, c, v["version_id"])
        rule = seventh_char_rule(c, d, as_of=as_of, mode=mode, con=con) if fam == "icd10cm" else None
        reason = f"{base['display']} is a header in {NAMES[fam]} {v['label']}; a code with more characters is required."
        if rule and rule.get("requires_seventh"):
            reason = (f"{base['display']} needs a 7th character ({rule['placeholder_prefix']} plus one of "
                      f"{', '.join(sorted(rule['chars']))}).")
        return {**base, "valid": False, "reason": reason, "label": label,
                "children": [{"code": k["code"], "display": dotted(k["code"], fam), "label": k["label"]}
                             for k in kids]}
    if fam == "hcpcs":
        added, term = extra.get("added"), extra.get("terminated")
        if added and d < dt.date.fromisoformat(added):
            return {**base, "valid": False, "label": label, "reason": f"{c} takes effect on {added}."}
        if term and d > dt.date.fromisoformat(term):
            return {**base, "valid": False, "label": label, "reason": f"{c} ended on {term}."}
    return {**base, "valid": True, "reason": f"{base['display']} is valid in {NAMES[fam]} {v['label']}.", "label": label}


def is_valid(family: str, code: str, on_date, **kw) -> bool:
    """True when the code is reportable on that date: in the release, not a header, and (HCPCS) not ended."""
    return bool(check(family, code, on_date, **kw)["valid"])


# --- ICD-10-CM tabular ----------------------------------------------------------------------------------------

def _tabular_chain(con, code: str, version_id: str) -> list[dict]:
    """The tabular node for the code (trimming a 7th character and placeholders) and its ancestors, nearest first."""
    def q():
        with _use(con) as c:
            node = None
            probe = norm_code(code)
            while probe and node is None:
                rows = _rows(c, "SELECT * FROM ref_icd10cm_tabular WHERE version_id = ? AND node = ?",
                             [version_id, probe])
                if rows:
                    node = rows[0]
                else:
                    probe = probe[:-1]
            chain = []
            while node is not None:
                chain.append(node)
                if node["parent"] is None:
                    break
                rows = _rows(c, "SELECT * FROM ref_icd10cm_tabular WHERE version_id = ? AND node = ?",
                             [version_id, node["parent"]])
                node = rows[0] if rows else None
            return chain

    return _cached(("chain", version_id, norm_code(code)), q)


def notes(code: str, on_date, *, kinds: list[str] | None = None, as_of=None, mode=None, con=None) -> list[dict]:
    """Every Tabular instruction that applies to the code: its own and those of its subcategory, category, section
    and chapter, nearest first. Each note has kind, text, target_codes, from_node and from_kind."""
    v = version_for("icd10cm", on_date, as_of=as_of, mode=mode, con=con)
    if v is None:
        return []
    chain = _tabular_chain(con, code, v["version_id"])
    if not chain:
        return []
    order = {n["node"]: i for i, n in enumerate(chain)}
    kind_of = {n["node"]: n["kind"] for n in chain}

    def q():
        with _use(con) as c:
            return _rows(c, "SELECT * FROM ref_icd10cm_note WHERE version_id = ? AND code IN (SELECT unnest(?)) "
                            "ORDER BY seq", [v["version_id"], list(order)])

    rows = _cached(("notes", v["version_id"], tuple(order)), q)
    out = []
    for r in sorted(rows, key=lambda r: (order[r["code"]], r["seq"])):
        if kinds and r["kind"] not in kinds:
            continue
        out.append({"kind": r["kind"], "text": r["text"], "target_codes": r["target_codes"] or [],
                    "from_node": r["code"], "from_kind": kind_of[r["code"]], "extra": r.get("extra"),
                    "version_id": v["version_id"]})
    return out


def seventh_char_rule(code: str, on_date, *, as_of=None, mode=None, con=None) -> dict | None:
    """The 7th-character rule over a code, or None when none applies.

    For 'O321XX0': defined_at 'O32', base 'O321', placeholder_prefix 'O321XX', chars {'0': 'not applicable or
    unspecified', '1': 'fetus 1', ...}, given_char '0', valid True. For 'O321': the same rule with given_char None.
    """
    v = version_for("icd10cm", on_date, as_of=as_of, mode=mode, con=con)
    if v is None:
        return None
    c = norm_code(code)
    chain = _tabular_chain(con, c, v["version_id"])
    if not chain:
        return None
    rules = notes(c, on_date, kinds=["seventh_character"], as_of=as_of, mode=mode, con=con)
    if not rules:
        return None
    rule = rules[0]
    chars = (rule.get("extra") or {}).get("chars", {})
    leaf = chain[0]["node"]
    prefix = leaf.ljust(6, "X")
    given = c[6] if len(c) == 7 and c.startswith(leaf) else None
    out = {
        "code": c, "display": dotted(c), "version_id": v["version_id"], "version_label": v["label"],
        "defined_at": rule["from_node"], "base": leaf, "placeholder_prefix": prefix,
        "requires_seventh": True,
        "chars": chars, "note": rule["text"], "given_char": given,
        "given_char_meaning": chars.get(given) if given else None, "valid": None,
    }
    if given is not None:
        row = _code_row(con, "icd10cm", c, v["version_id"])
        out["valid"] = bool(row and row["billable"] and c[:6] == prefix and given in chars)
        if c[:6] != prefix:
            out["problem"] = f"Placeholders are missing: the code should start {prefix}."
        elif given not in chars:
            out["problem"] = f"7th character {given} isn't defined for {dotted(rule['from_node'])}."
    elif c != leaf:
        out["valid"] = False
        out["problem"] = f"{dotted(c)} isn't a complete code: it should be {prefix} plus a 7th character."
    with _use(con) as cn:
        out["valid_codes"] = [r["code"] for r in _rows(cn, """SELECT code FROM ref_code WHERE family = 'icd10cm'
            AND version_id = ? AND starts_with(code, ?) AND length(code) = 7 AND billable ORDER BY code""",
            [v["version_id"], prefix])]
    return out


# --- alphabetic index -----------------------------------------------------------------------------------------

def _norm_term(s: str) -> str:
    return " ".join(re.sub(r"[\s,;:]+$", "", s.strip().lower()).split())


def _loose(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _bare(s: str) -> str:
    """Without parenthesized words or a closing NEC/NOS ('Loss (of)' -> 'loss', 'Trait(s)' -> 'trait',
    'Hydronephrosis NEC' -> 'hydronephrosis'), lower case."""
    return re.sub(r"\s+(nec|nos)$", "", _norm_term(re.sub(r"\s*\([^)]*\)", "", s)))


def _term_forms(term: str) -> set[str]:
    """The ways a printed term can be named: itself, without parentheses, and each comma-separated form
    ('uterus, uterine' answers to 'uterus' and 'uterine')."""
    forms = {_norm_term(term), _bare(term), _loose(term)}
    for part in term.split(","):
        if part.strip():
            forms |= {_norm_term(part), _bare(part), _loose(part)}
    return {f for f in forms if f}


def _split_path(term_path) -> list[str]:
    if isinstance(term_path, (list, tuple)):
        return [str(t).strip() for t in term_path if str(t).strip()]
    s = str(term_path)
    if ">" in s:
        return [t.strip() for t in s.split(">") if t.strip()]
    return [s.strip()]


def _main_rows(con, version_id: str, source: str, main: str) -> list[dict]:
    """Rows of one main term: exact (case-insensitive), then ignoring punctuation ('Preeclampsia' finds
    'Pre-eclampsia'), then the main term it abbreviates ('Hypertension' finds 'Hypertension, hypertensive')."""
    def q():
        with _use(con) as c:
            rows = _rows(c, "SELECT * FROM ref_icd10cm_index WHERE version_id = ? AND source = ? AND main_term = ? "
                            "ORDER BY seq", [version_id, source, main.lower()])
            if not rows:
                rows = _rows(c, """SELECT * FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                    AND main_term IN (SELECT main_term FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                                      AND depth = 0 AND regexp_replace(main_term, '[^a-z0-9]', '', 'g') = ?
                                      LIMIT 1) ORDER BY seq""", [version_id, source, version_id, source, _loose(main)])
            if not rows:
                rows = _rows(c, """SELECT * FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                    AND main_term = (SELECT main_term FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                                     AND depth = 0 AND regexp_replace(trim(regexp_replace(main_term, ' *[(][^)]*[)]', '', 'g')), ' (nec|nos)$', '') = ?
                                     ORDER BY length(main_term) LIMIT 1) ORDER BY seq""",
                             [version_id, source, version_id, source, _bare(main)])
            if not rows:
                bare = _bare(main)
                rows = _rows(c, """SELECT * FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                    AND main_term = (SELECT main_term FROM ref_icd10cm_index WHERE version_id = ? AND source = ?
                                     AND depth = 0 AND (starts_with(main_term, ?) OR starts_with(main_term, ?)
                                                        OR starts_with(main_term, ?))
                                     ORDER BY length(main_term) LIMIT 1) ORDER BY seq""",
                             [version_id, source, version_id, source, bare + ",", bare + " (", bare + "("])
            return rows

    return _cached(("index", version_id, source, main.lower()), q)


def _resolve_see(con, version_id: str, source: str, see: str) -> list[str] | None:
    """'Hypertension, complicating pregnancy, pre-existing, with, pre-eclampsia' -> the term path it names, taking
    the longest main term that exists (main terms can contain commas)."""
    parts = [p.strip() for p in see.split(",") if p.strip()]
    for k in range(len(parts), 0, -1):
        main = ", ".join(parts[:k])
        rows = _main_rows(con, version_id, source, main)
        if rows:
            title_forms = _term_forms(rows[0]["term"])
            rest = parts[k:]
            while rest and _bare(rest[0]) in title_forms and not any(
                    _bare(rest[0]) in _term_forms(r["term"]) for r in rows[1:] if r["depth"] == 1):
                rest = rest[1:]
            return [rows[0]["term"]] + rest
    return None


def _node_view(r: dict) -> dict:
    return {"path": r["path"], "term": r["term"], "nemod": r["nemod"], "code": r["code"],
            "display": (dotted(r["code"]) + ("-" if r["needs_more"] else "")) if r["code"] else None,
            "needs_more": r["needs_more"], "manif": r["manif"], "see": r["see"], "see_also": r["see_also"],
            "see_cat": r["see_cat"]}


def _match_child(kids: list[dict], want: str) -> dict | None:
    """Exact (case-insensitive) first, then without punctuation, then any printed form of the subterm."""
    return next((k for k in kids if _norm_term(k["term"]) == _norm_term(want)), None) or \
        next((k for k in kids if _loose(k["term"]) == _loose(want)), None) or \
        next((k for k in kids if {_bare(want), _loose(want)} & _term_forms(k["term"])), None)


def index_lookup(term_path, on_date, *, source: str = "index", follow_see: bool = True, as_of=None, mode=None,
                 con=None, _hops: int = 0) -> dict | None:
    """Walk the Alphabetic Index: ['Pre-eclampsia', 'severe', 'complicating', 'childbirth'] (or the same joined by
    ' > ') -> the entry with its code (O14.14), its subterms (children) and cross-references. Terms match without
    case, punctuation or nonessential modifiers. With follow_see, a 'see' reference is followed where the walk would
    otherwise stop (a bare entry, or a subterm missing under an entry that says 'see'), and the rest of the path is
    walked there; via_see lists the entries passed through. Returns None when a term isn't found."""
    v = version_for("icd10cm", on_date, as_of=as_of, mode=mode, con=con)
    if v is None:
        return None
    terms = _split_path(term_path)
    if not terms:
        return None
    if len(terms) == 1 and "," in terms[0] and not _main_rows(con, v["version_id"], source, terms[0]):
        resolved = _resolve_see(con, v["version_id"], source, terms[0])
        if resolved:
            terms = resolved
    rows = _main_rows(con, v["version_id"], source, terms[0])
    if not rows:
        return None
    by_parent: dict[str, list[dict]] = {}
    for r in rows[1:]:
        by_parent.setdefault(r["path"].rsplit(" > ", 1)[0], []).append(r)

    def redirect(node: dict, rest: list[str]) -> dict | None:
        if not (follow_see and node["see"] and _hops < 3):
            return None
        target = _resolve_see(con, v["version_id"], source, node["see"])
        if not target:
            return None
        found = index_lookup(target + rest, on_date, source=source, follow_see=True, as_of=as_of, mode=mode,
                             con=con, _hops=_hops + 1)
        if found:
            found["via_see"] = [node["path"]] + found.get("via_see", [])
        return found

    def step(node: dict, want: str) -> list[dict] | None:
        """The subterm(s) that `want` names under node: one level, or several when a reference runs levels
        together ('complicating pregnancy' = 'complicating' > 'pregnancy'), or the only subterm it abbreviates."""
        kids = by_parent.get(node["path"], [])
        hit = _match_child(kids, want)
        if hit is not None:
            return [hit]
        words = want.split()
        for j in range(len(words) - 1, 0, -1):
            head = _match_child(kids, " ".join(words[:j]))
            if head is not None:
                tail = step(head, " ".join(words[j:]))
                if tail:
                    return [head] + tail
        starts = [k for k in kids if _norm_term(k["term"]).startswith(_norm_term(want) + " ")]
        return starts if len(starts) == 1 else None

    node = rows[0]
    matched = [node["term"]]
    for i, want in enumerate(terms[1:], start=1):
        hits = step(node, want)
        if not hits:
            return redirect(node, terms[i:])
        node = hits[-1]
        matched.extend(h["term"] for h in hits)
    if not node["code"]:
        found = redirect(node, [])
        if found:
            return found
    out = {**_node_view(node), "version_id": v["version_id"], "version_label": v["label"], "source": source,
           "matched": matched, "via_see": [], "children": [_node_view(k) for k in by_parent.get(node["path"], [])]}
    if node["code"]:
        row = _code_row(con, "icd10cm", node["code"], v["version_id"])
        out["code_label"] = (row["long_label"] or row["short_label"]) if row else None
        out["code_billable"] = bool(row and row["billable"])
        if node["needs_more"] or (row and not row["billable"]):
            out["tabular_children"] = [{"code": k["code"], "display": dotted(k["code"]), "label": k["label"]}
                                       for k in _children(con, "icd10cm", node["code"], v["version_id"])]
    return out


# --- risk adjustment, comorbidity and severe maternal morbidity --------------------------------------------------

_MODELS = {"v28": "V28", "cms-hcc v28": "V28", "v24": "V24", "v22": "V22", "esrd_v21": "ESRD_V21",
           "esrd_v24": "ESRD_V24", "rxhcc_v08": "RXHCC_V08", "rxhcc": "RXHCC_V08"}


def hcc_for(code: str, on_date, model: str = "V28", *, as_of=None, mode=None, con=None) -> dict | None:
    """CMS-HCC categories for a diagnosis on a date of service (payment year = the following year), with labels and
    the community, non-dual, aged relative factor where CMS's software gives one. None when no mapping covers the
    date; hccs is empty when the code maps to no HCC in that model."""
    m = _MODELS.get(str(model).strip().lower(), str(model).strip().upper())
    v = version_for("hcc", on_date, as_of=as_of, mode=mode, con=con)
    if v is None:
        return None
    c = norm_code(code)

    def q():
        with _use(con) as cn:
            maps = _rows(cn, "SELECT hcc, payment_year_flag FROM ref_hcc_map WHERE version_id = ? AND model = ? "
                             "AND code = ? ORDER BY hcc", [v["version_id"], m, c])
            hccs = []
            for r in maps:
                lab = _rows(cn, "SELECT label, factor_community_nondual_aged, factors FROM ref_hcc_label "
                                "WHERE version_id = ? AND model = ? AND hcc = ?", [v["version_id"], m, r["hcc"]])
                hier = _rows(cn, "SELECT drops FROM ref_hcc_hierarchy WHERE version_id = ? AND model = ? AND hcc = ?",
                             [v["version_id"], m, r["hcc"]])
                hccs.append({"hcc": r["hcc"], "label": lab[0]["label"] if lab else None,
                             "factor_community_nondual_aged": lab[0]["factor_community_nondual_aged"] if lab else None,
                             "in_payment_model": r["payment_year_flag"],
                             "drops": hier[0]["drops"] if hier else []})
            return hccs

    hccs = _cached(("hcc", v["version_id"], m, c), q)
    return {"code": c, "display": dotted(c), "model": m, "version_id": v["version_id"], "version_label": v["label"],
            "payment_year": int(v["label"][-4:]) if v["label"] and v["label"][-4:].isdigit() else None,
            "hccs": hccs}


def elixhauser_for(code: str, on_date, *, as_of=None, mode=None, con=None) -> dict | None:
    """Elixhauser comorbidities (AHRQ refined software) the diagnosis counts toward, by the version for the
    discharge date. uses_poa: the measure only counts a diagnosis present on admission."""
    v = version_for("elixhauser", on_date, as_of=as_of, mode=mode, con=con)
    if v is None:
        return None
    c = norm_code(code)

    def q():
        with _use(con) as cn:
            return _rows(cn, """SELECT m.measure, e.abbr, e.label, e.uses_poa, m.flag FROM ref_elixhauser_map m
                LEFT JOIN ref_elixhauser_measure e ON e.version_id = m.version_id AND e.measure = m.measure
                WHERE m.version_id = ? AND m.code = ? ORDER BY m.measure""", [v["version_id"], c])

    return {"code": c, "display": dotted(c), "version_id": v["version_id"], "version_label": v["label"],
            "comorbidities": _cached(("elix", v["version_id"], c), q)}


def _guess_family(code: str, con=None) -> list[str]:
    c = norm_code(code)
    if re.fullmatch(r"\d{4}[0-9A-Z]", c) or re.fullmatch(r"\d{2}", c):
        return ["cpt"]
    if re.fullmatch(r"[0-9][0-9A-HJ-NP-Z]{6}", c):
        return ["icd10pcs"]
    fams = []
    if re.fullmatch(r"[A-Z][0-9][0-9A-Z]{1,5}", c):
        fams.append("icd10cm")
    if re.fullmatch(r"[A-HJ-NP-Z][0-9A-HJ-NP-Z]{6}", c):
        fams.append("icd10pcs")
    if re.fullmatch(r"[A-Z]\d{4}", c) or re.fullmatch(r"[A-Z0-9]{2}", c):
        fams.append("hcpcs")
    return fams


def _today() -> dt.date:
    try:
        from ccc import db

        return db.now().date()
    except ImportError:  # pragma: no cover
        return dt.date.today()


def smm_indicator(code: str, *, family: str | None = None, on_date=None, con=None) -> dict | None:
    """The CDC severe maternal morbidity indicator a diagnosis or procedure code belongs to, by the latest CDC list
    (or the one recorded for on_date). Blood transfusion comes back with excluded_from_count True, as the CDC marks
    it. None when the code is on no indicator."""
    v = version_for("smm", on_date or _today(), con=con)
    if v is None:
        return None
    c = norm_code(code)
    fams = [family_key(family)] if family else [f for f in _guess_family(c) if f in ("icd10cm", "icd10pcs")]

    def q():
        with _use(con) as cn:
            return _rows(cn, """SELECT p.family, p.pattern, p.code_from, p.code_to, i.indicator_id, i.indicator,
                    i.kind, i.excluded_from_count
                FROM ref_smm_pattern p JOIN ref_smm_indicator i
                  ON i.version_id = p.version_id AND i.indicator_id = p.indicator_id
                WHERE p.version_id = ? AND p.family IN (SELECT unnest(?))
                  AND ((p.code_to IS NULL AND starts_with(?, p.code_from))
                    OR (p.code_to IS NOT NULL AND ? >= p.code_from AND (? <= p.code_to OR starts_with(?, p.code_to))))
                ORDER BY i.seq, p.seq""", [v["version_id"], fams, c, c, c, c])

    hits = _cached(("smm", v["version_id"], c, tuple(fams)), q)
    if not hits:
        return None
    h = hits[0]
    return {"code": c, "display": dotted(c, h["family"]), "family": h["family"], "indicator_id": h["indicator_id"],
            "indicator": h["indicator"], "kind": h["kind"], "excluded_from_count": h["excluded_from_count"],
            "pattern": h["pattern"], "version_id": v["version_id"], "version_label": v["label"],
            "also": [x["indicator_id"] for x in hits[1:] if x["indicator_id"] != h["indicator_id"]]}


# --- one call for a person-facing description ------------------------------------------------------------------

def describe(code: str, on_date, *, family: str | None = None, as_of=None, mode=None, con=None) -> dict:
    """Everything the reference tables say about a code on a date, with a plain one-line text."""
    c = norm_code(code)
    d = _date(on_date)
    tried = [family_key(family)] if family else (_guess_family(c) or list(CODE_FAMILIES))
    found = []
    for fam in tried:
        hit = lookup(fam, c, d, as_of=as_of, mode=mode, con=con)
        if hit:
            found.append(hit)
    if not found:
        fam = tried[0] if tried else "icd10cm"
        chk = check(fam, c, d, as_of=as_of, mode=mode, con=con) if fam in CODE_FAMILIES else None
        return {"code": c, "family": fam, "found": False, "on_date": d.isoformat(), "valid": False,
                "text": chk["reason"] if chk else f"{c} isn't in any loaded code set.", "check": chk}
    best = found[0]
    fam = best["family"]
    chk = check(fam, c, d, as_of=as_of, mode=mode, con=con)
    out: dict[str, Any] = {**best, "found": True, "on_date": d.isoformat(), "valid": chk["valid"],
                           "reason": chk["reason"], "also_in": [f["family"] for f in found[1:]]}
    out["text"] = f"{best['display']} {best['label']}. {NAMES[fam]} {best['version_label']}" + (
        ", valid on this date." if chk["valid"] else f". {chk['reason']}")
    if fam == "icd10cm":
        ns = notes(c, d, as_of=as_of, mode=mode, con=con)
        out["notes"] = {k: [n["text"] for n in ns if n["kind"] == k] for k in sorted({n["kind"] for n in ns})}
        out["notes"].pop("seventh_character", None)
        out["seventh_character"] = seventh_char_rule(c, d, as_of=as_of, mode=mode, con=con)
        out["poa_exempt"] = bool(best["extra"].get("poa_exempt"))
        out["hcc"] = hcc_for(c, d, as_of=as_of, mode=mode, con=con)
        out["elixhauser"] = elixhauser_for(c, d, as_of=as_of, mode=mode, con=con)
    if fam in ("icd10cm", "icd10pcs"):
        out["smm"] = smm_indicator(c, family=fam, con=con)
    if fam == "cpt":
        out["text"] += " " + CPT_NOTICE
    return out
