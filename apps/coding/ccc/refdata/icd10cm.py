"""Parsers for the CMS/NCHS ICD-10-CM release files (all deterministic, no network)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .common import norm_code, text, zip_member

# --- order files ----------------------------------------------------------------------------------------------

def parse_order(data: str) -> list[dict]:
    """icd10cm_order_YYYY.txt (and the ICD-10-PCS order file, same layout): order number, code, 1 = valid for
    submission / 0 = header, short title (60), long title."""
    out = []
    for line in data.splitlines():
        if len(line) < 17 or not line[:5].isdigit():
            continue
        code = line[6:13].strip()
        if not code:
            continue
        out.append({
            "order": int(line[:5]),
            "code": code,
            "billable": line[14] == "1",
            "short_label": line[16:76].strip(),
            "long_label": line[77:].strip() or line[16:76].strip(),
        })
    return out


_ADDENDA_ACTIONS = {"add": "add", "delete": "delete", "revise from": "revise_from", "revise to": "revise_to"}


def parse_order_addenda(data: str, *, has_flag: bool = True) -> list[dict]:
    """icd10cm_order_addenda_YYYY.txt / ICD-10-PCS order_addenda_YYYY.txt: 'Add:', 'Delete:', 'Revise from:',
    'Revise to:' lines. ICD-10-CM lines carry the header flag before the code; ICD-10-PCS lines don't."""
    out = []
    for line in data.splitlines():
        m = re.match(r"^(Add|Delete|Revise from|Revise to):\s+", line)
        if not m:
            continue
        rest = line[m.end():]
        flag = None
        if has_flag:
            fm = re.match(r"([01])\s+", rest)
            if fm:
                flag = fm.group(1) == "1"
                rest = rest[fm.end():]
        cm = re.match(r"(\S+)\s+", rest)
        if not cm:
            continue
        code = cm.group(1)
        labels = rest[cm.end():]
        # The short title is padded to 60 characters; the long title follows.
        short, long_ = labels[:60].strip(), labels[61:].strip()
        if not long_:
            short, long_ = labels.strip(), labels.strip()
        out.append({"action": _ADDENDA_ACTIONS[m.group(1).lower()], "code": code, "billable": flag,
                    "short_label": short, "long_label": long_})
    return out


# --- tabular --------------------------------------------------------------------------------------------------

NOTE_KINDS = {
    "includes": "includes",
    "inclusionTerm": "inclusion_term",
    "excludes1": "excludes1",
    "excludes2": "excludes2",
    "codeFirst": "code_first",
    "useAdditionalCode": "use_additional",
    "codeAlso": "code_also",
    "notes": "note",
}

_CODE = r"[A-Z][0-9][0-9A-Z](?:\.[0-9A-Z]{1,4})?"
_TOKEN = re.compile(rf"({_CODE})(\.?-(?![A-Z0-9]))?(?:\s*-\s*({_CODE})(\.?-(?![A-Z0-9]))?)?")
_PAREN = re.compile(r"\(([^()]*)\)")


def note_targets(note: str) -> list[str]:
    """Codes and ranges named in a note's parentheses: '(O10.-, O11.-)' -> ['O10', 'O11']; '(D55-D58)' ->
    ['D55-D58']. A group counts only when it starts with a code, which skips '(vitamin B12 ...)' and the like."""
    out: list[str] = []
    for group in _PAREN.findall(note):
        g = group.strip()
        if not re.match(_CODE, g):
            continue
        for a, _dash_a, b, _dash_b in _TOKEN.findall(g):
            item = f"{norm_code(a)}-{norm_code(b)}" if b else norm_code(a)
            if item not in out:
                out.append(item)
    return out


def _texts(el: ET.Element) -> list[str]:
    return [" ".join("".join(n.itertext()).split()) for n in el.findall("note")]


def parse_tabular(data: bytes) -> tuple[list[dict], list[dict]]:
    """icd10cm_tabular_YYYY.xml -> (nodes, notes). Nodes form the chapter > section > category > code tree;
    notes are the instructional notes on each node, one row per printed note."""
    root = ET.fromstring(data)
    nodes: list[dict] = []
    notes: list[dict] = []
    seq = [0]
    seven: dict[str, dict] = {}       # node key -> {"chars": {...}, "text": ...}
    parent_of: dict[str, str | None] = {}
    leaves: list[str] = []

    def add_notes(el: ET.Element, key: str):
        for child in el:
            kind = NOTE_KINDS.get(child.tag)
            if kind is None:
                continue
            for t in _texts(child):
                notes.append({"code": key, "kind": kind, "seq": len(notes), "text": t,
                              "target_codes": note_targets(t) if kind != "inclusion_term" else [], "extra": None})
        defn = el.find("sevenChrDef")
        if defn is not None:
            chars = {e.get("char"): " ".join("".join(e.itertext()).split()) for e in defn.findall("extension")}
            note_el = el.find("sevenChrNote")
            seven[key] = {"chars": chars, "text": " ".join(_texts(note_el)) if note_el is not None else ""}

    def add_node(key, kind, parent, depth, chapter, section, label):
        seq[0] += 1
        parent_of[key] = parent
        nodes.append({"node": key, "kind": kind, "parent": parent, "depth": depth, "chapter": chapter,
                      "section": section, "label": label, "seq": seq[0]})

    def walk_diag(el: ET.Element, parent: str, depth: int, chapter: str, section: str):
        key = norm_code(el.findtext("name"))
        children = el.findall("diag")
        kind = "category" if len(key) == 3 else ("subcategory" if children else "code")
        add_node(key, kind, parent, depth, chapter, section, " ".join((el.findtext("desc") or "").split()))
        add_notes(el, key)
        if not children:
            leaves.append(key)
        for c in children:
            walk_diag(c, key, depth + 1, chapter, section)

    for ch in root.findall("chapter"):
        num = (ch.findtext("name") or "").strip()
        ckey = f"CH{num}"
        add_node(ckey, "chapter", None, 0, num, None, " ".join((ch.findtext("desc") or "").split()))
        add_notes(ch, ckey)
        ranges = {r.get("id"): f"{r.get('first')}-{r.get('last')}" for r in ch.iter("sectionRef")}
        for sec in ch.findall("section"):
            skey = ranges.get(sec.get("id"), sec.get("id"))
            add_node(skey, "section", ckey, 1, num, skey, " ".join((sec.findtext("desc") or "").split()))
            add_notes(sec, skey)
            for d in sec.findall("diag"):
                walk_diag(d, skey, 2, num, skey)

    # Each 7th-character definition applies to the leaves beneath it that have no closer definition.
    owners: dict[str, list[str]] = {k: [] for k in seven}
    for leaf in leaves:
        k: str | None = leaf
        while k is not None and k not in seven:
            k = parent_of.get(k)
        if k is not None:
            owners[k].append(leaf)
    for key, info in seven.items():
        notes.append({"code": key, "kind": "seventh_character", "seq": len(notes), "text": info["text"],
                      "target_codes": owners[key], "extra": {"chars": info["chars"]}})
    return nodes, notes


# --- alphabetic index -----------------------------------------------------------------------------------------

def _title(el: ET.Element | None) -> tuple[str, str | None]:
    if el is None:
        return "", None
    parts = [el.text or ""]
    nemod = []
    for child in el:
        if child.tag == "nemod":
            nemod.append("".join(child.itertext()).strip())
        else:
            parts.append("".join(child.itertext()))
        parts.append(child.tail or "")
    term = " ".join("".join(parts).split())
    return term, (" ".join(nemod) or None)


def _code_parts(raw: str | None) -> tuple[str | None, bool]:
    if not raw:
        return None, False
    raw = raw.strip()
    needs_more = raw.endswith("-")
    return norm_code(raw.rstrip("-").rstrip(".")), needs_more


def parse_index(data: bytes, source: str = "index") -> list[dict]:
    """icd10cm_index_YYYY.xml or icd10cm_eindex_YYYY.xml -> one row per main term and subterm, in document order."""
    root = ET.fromstring(data)
    rows: list[dict] = []

    def walk(el: ET.Element, depth: int, trail: list[str], main: str):
        term, nemod = _title(el.find("title"))
        path = trail + [term]
        main = main or term.lower()
        raw = el.findtext("code")
        code, needs_more = _code_parts(raw)
        manif = el.findtext("manif")
        cat = el.findtext("seecat") or el.findtext("subcat")
        rows.append({
            "source": source, "seq": len(rows), "depth": depth, "main_term": main, "path": " > ".join(path),
            "term": term, "nemod": nemod, "code": code, "code_raw": raw.strip() if raw else None,
            "needs_more": needs_more, "manif": norm_code(manif) if manif else None,
            "see": (el.findtext("see") or "").strip() or None,
            "see_also": (el.findtext("seeAlso") or "").strip() or None,
            "see_cat": norm_code(cat) if cat else None,
        })
        for sub in el.findall("term"):
            walk(sub, int(sub.get("level") or depth + 1), path, main)

    for letter in root.findall("letter"):
        for mt in letter.findall("mainTerm"):
            walk(mt, 0, [], "")
    return rows


# --- conversion table and POA-exempt list ---------------------------------------------------------------------

def _effective(raw: str) -> dt.date | None:
    raw = raw.strip()
    if re.fullmatch(r"\d{4}", raw):
        return dt.date(int(raw), 10, 1)   # 'Unless otherwise specified the code effective date is October 1'
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", raw)
    if m:
        year = int(m.group(3))
        return dt.date(year + 2000 if year < 100 else year, int(m.group(1)), int(m.group(2)))
    return None


def parse_conversion(data: bytes, name: str) -> list[dict]:
    """The ICD-10-CM conversion table (CSV or tab-delimited text): current code, effective date, previous code(s)."""
    s = text(data)
    delim = "\t" if name.lower().endswith(".txt") else ","
    rows = list(csv.reader(io.StringIO(s), delimiter=delim))
    start = next((i for i, r in enumerate(rows) if r and r[0].strip().lower().startswith("current code")), None)
    if start is None:
        raise ValueError(f"{name}: no 'Current code assignment' header")
    out = []
    for r in rows[start + 1:]:
        if len(r) < 3 or not r[0].strip():
            continue
        current, eff, prev = r[0].strip(), r[1].strip(), r[2].strip()
        for p in [x.strip() for x in re.split(r",|;|\band\b", prev) if x.strip()]:
            out.append({"code": norm_code(current), "effective_on": _effective(eff), "effective_raw": eff,
                        "previous_code": norm_code(p), "previous_raw": p})
    return out


def parse_poa_exempt(data: bytes) -> list[dict]:
    """POAexemptCodesFYyy.txt (tab-delimited: order, code, description)."""
    rows = list(csv.reader(io.StringIO(text(data)), delimiter="\t"))
    out = []
    for r in rows:
        if len(r) < 2 or not r[0].strip().isdigit():
            continue
        out.append({"code": norm_code(r[1]), "label": r[2].strip() if len(r) > 2 else None})
    return out


# --- a release folder -----------------------------------------------------------------------------------------

def release_files(folder: Path) -> dict[str, Path]:
    """Map the files present in a release folder to their kind."""
    kinds = {}
    for p in folder.glob("*"):
        n = p.name.lower()
        if "code-descriptions" in n:
            kinds["order"] = p
        elif "code-tables" in n:
            kinds["tables"] = p
        elif "conversion" in n:
            kinds["conversion"] = p
        elif "poa-exempt" in n:
            kinds["poa_exempt"] = p
        elif "addendum" in n:
            kinds["addenda"] = p
        elif n.endswith(".pdf") and "guidelines" in n:
            kinds["guidelines"] = p
    return kinds


def read_order(zip_path: Path) -> list[dict]:
    return parse_order(text(zip_member(zip_path, r"icd10cm_order_\d{4}\.txt$")))


def read_order_addenda(zip_path: Path) -> list[dict]:
    try:
        return parse_order_addenda(text(zip_member(zip_path, r"icd10cm_order_addenda_\d{4}\.txt$")))
    except FileNotFoundError:
        return []


def read_tabular(zip_path: Path) -> tuple[list[dict], list[dict]]:
    return parse_tabular(zip_member(zip_path, r"icd10cm_tabular_\d{4}\.xml$"))


def read_index(zip_path: Path) -> list[dict]:
    rows = parse_index(zip_member(zip_path, r"icd10cm_index_\d{4}\.xml$"), "index")
    try:
        rows += parse_index(zip_member(zip_path, r"icd10cm_eindex_\d{4}\.xml$"), "eindex")
    except FileNotFoundError:
        pass
    return rows


def read_conversion(zip_path: Path) -> list[dict]:
    import zipfile

    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
    pick = next((n for n in names if n.lower().endswith(".csv")), None) or \
        next((n for n in names if n.lower().endswith(".txt")), None)
    if pick is None:
        return []
    return parse_conversion(zip_member(zip_path, re.escape(pick) + "$"), pick)


def read_poa_exempt(zip_path: Path) -> list[dict]:
    return parse_poa_exempt(zip_member(zip_path, r"POAexemptCodesFY\d{2}\.txt$"))
