"""A general Alphabetic Index lookup for diagnosis statements the lexicon doesn't name (path B).

A provider's diagnosis line ("Cellulitis of the left lower leg", "Acute pyelonephritis", "Paroxysmal atrial
fibrillation") is matched to an Index main term it contains, then walked down the subterms whose essential words the line
also contains, the way a coder reads the Index; the code is checked in the Tabular List (complete, valid on the date,
laterality from the line). A line is coded only when the walk accounts for most of its words, so a loose match
yields nothing rather than a wrong code.
"""
from __future__ import annotations

import re
from functools import lru_cache

from ccc import db

STOP = {"the", "a", "an", "of", "and", "or", "in", "on", "at", "for", "from", "by", "as", "is", "was", "are", "this",
        "that", "these", "there", "her", "his", "their", "patient", "pt", "secondary", "likely", "probable", "known",
        "status", "type", "unspecified", "noted", "presumed", "documented", "poa", "present", "admission", "new",
        "stable", "improving", "improved", "resolved", "resolving", "worsening", "controlled", "uncontrolled",
        "mild", "moderate", "severe", "s", "x", "now", "currently", "recurrent"}
SYN = {"leg": ["limb", "lower limb"], "legs": ["limb"], "arm": ["limb", "upper limb"], "pulmonary": ["lung"],
       "lung": ["pulmonary"], "renal": ["kidney"], "kidney": ["renal"], "cardiac": ["heart"], "heart": ["cardiac"],
       "gastric": ["stomach"], "stomach": ["gastric"], "hepatic": ["liver"], "liver": ["hepatic"],
       "a-fib": ["fibrillation", "atrial"], "afib": ["fibrillation", "atrial"], "af": ["fibrillation", "atrial"],
       "gerd": ["reflux", "gastroesophageal"], "dvt": ["thrombosis", "vein", "deep"], "mi": ["infarct", "myocardium"],
       "sinus": ["sinoatrial"],
       "copd": ["disease", "lung", "obstructive", "chronic"], "uti": ["infection", "urinary", "tract"],
       "cad": ["disease", "artery", "coronary"], "chf": ["failure", "heart", "congestive"]}
PLAN = re.compile(r"^\s*(?:continue|start|started|hold|held|stop|follow|discharge|diet|vte|disposition|code status|"
                  r"return|monitor|check|consult|repeat|will|plan|counsel|recheck|order|ordered|obtain|give|given|"
                  r"education|prophylaxis|activity|dvt|gi prophylaxis|full code|dnr)\b", re.I)
SIDES = {"left": "left", "right": "right", "bilateral": "bilateral", "both": "bilateral"}


def words(text: str) -> list[str]:
    t = re.sub(r"\([^)]*\)", " ", text.lower())
    t = re.sub(r"[^a-z0-9\- ]", " ", t)
    out = []
    for w in t.split():
        w = w.strip("-")
        if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is", "sis")):
            w = w[:-1]
        if w:
            out.append(w)
    return out


def _bare(term: str) -> list[str]:
    """A printed subterm's essential words: without parenthesized nonessential modifiers, NEC or NOS."""
    t = re.sub(r"\([^)]*\)", " ", term)
    t = re.sub(r"\b(?:NEC|NOS)\b", " ", t)
    return [w for w in words(t) if w not in STOP or w in ("with", "without", "due")]


class Tree:
    def __init__(self, rows: list[dict]):
        self.kids: dict[str, list[dict]] = {}
        self.mains: dict[str, list[dict]] = {}
        for r in rows:
            if r["depth"] == 0:
                for form in {r["term"].lower(), *[p.strip().lower() for p in r["term"].split(",")]}:
                    key = " ".join(_bare(form))
                    if key and r not in self.mains.setdefault(key, []):
                        self.mains[key].append(r)
            else:
                self.kids.setdefault(r["path"].rsplit(" > ", 1)[0], []).append(r)
        # One entry per name: the main term that has the most under it ('Disease, diseased' over a bare 'Disease').
        self.main = {k: max(v, key=lambda r: len(self.kids.get(r["path"], []))) for k, v in self.mains.items()}


@lru_cache(maxsize=4)
def _tree(version_id: str, db_path: str) -> Tree:
    with db.reader() as con:
        rows = db.rows("SELECT path, term, depth, code, needs_more, see FROM ref_icd10cm_index WHERE version_id = ? "
                       "AND source = 'index' ORDER BY seq", [version_id], con=con)
    return Tree(rows)


def tree(version_id: str, con=None) -> Tree:
    if con is not None:
        rows = db.rows("SELECT path, term, depth, code, needs_more, see FROM ref_icd10cm_index WHERE version_id = ? "
                       "AND source = 'index' ORDER BY seq", [version_id], con=con)
        return _tree_from(version_id, str(id(con)), rows)
    return _tree(version_id, str(db.current_path()))


_BY_CON: dict[tuple, Tree] = {}


def _tree_from(version_id: str, key: str, rows: list[dict]) -> Tree:
    k = (version_id, len(rows))
    if k not in _BY_CON:
        _BY_CON[k] = Tree(rows)
    return _BY_CON[k]


CONNECTORS = {"with", "without", "due", "to", "in", "of"}


def _see_code(see: str, on_date) -> str | None:
    if not see or on_date is None:
        return None
    from ccc import refdata  # noqa: PLC0415

    try:
        hit = refdata.index_lookup(see, on_date)
    except Exception:  # noqa: BLE001
        return None
    return (hit or {}).get("code")


def match(phrase: str, t: Tree, on_date=None) -> dict | None:
    """The deepest Index entry the phrase reaches, with the words it used; None when no main term is in it or the
    walk ends on an entry without a code."""
    toks = words(phrase)
    have = set(toks)
    for w in list(have):
        have |= set(SYN.get(w, []))
    content = {w for w in toks if w not in STOP and w not in CONNECTORS}
    expanded = toks + [x for w in toks for x in SYN.get(w, []) if " " not in x]
    best = None
    for n in (4, 3, 2, 1):
        seq = toks if n > 1 else expanded
        for i in range(len(seq) - n + 1):
            key = " ".join(seq[i:i + n])
            row = t.main.get(key)
            if not row:
                continue
            used = set(seq[i:i + n])
            if not row["code"] and row.get("see") and not t.kids.get(row["path"]):
                row = _follow(t, row["see"]) or row
            node, path_codes = row, [row]
            while True:
                kids = t.kids.get(node["path"], [])
                scored = []
                for k in kids:
                    kw = _bare(k["term"])
                    alts = [a for a in (_bare(x) for x in re.split(r"\s+or\s+", k["term"])) if a] or [kw]
                    hit = next((a for a in alts if all(w in have or w in used for w in a)), None)
                    if kw and hit:
                        gain = len([w for w in hit if w not in used])
                        if gain:
                            scored.append((gain, k, hit))
                    elif kw and set(kw) <= CONNECTORS:
                        # 'with', 'due to': step through when a subterm under it is in the phrase
                        for g in t.kids.get(k["path"], []):
                            gw = _bare(g["term"])
                            if gw and all(w in have or w in used for w in gw):
                                gain = len([w for w in gw if w not in used])
                                if gain:
                                    scored.append((gain, g, kw + gw))
                if not scored:
                    break
                scored.sort(key=lambda x: -x[0])
                if len(scored) > 1 and scored[0][0] == scored[1][0] and \
                        scored[0][1]["code"] != scored[1][1]["code"]:
                    # Two subterms fit equally: take the one with a code if only one has it, else stop here.
                    with_code = [s for s in scored if s[0] == scored[0][0] and s[1]["code"]]
                    if len(with_code) != 1:
                        break
                    scored = with_code
                node = scored[0][1]
                used |= set(scored[0][2])
                path_codes.append(node)
            last = path_codes[-1]
            if last["code"]:
                coded = last
            elif last.get("see") and _see_code(last["see"], on_date):
                coded = {**last, "code": _see_code(last["see"], on_date), "needs_more": False}
            else:
                coded = next((x for x in reversed(path_codes) if x["code"]), None)
                tail = path_codes[path_codes.index(coded) + 1:] if coded else []
                if not coded or any(set(_bare(x["term"])) - CONNECTORS for x in tail):
                    continue  # the walk went past the last code into words that change it
            cover = len({w for w in content if w in used or any(w in SYN and set(SYN[w]) & used for _ in [0])})
            cand = {"code": coded["code"], "needs_more": coded["needs_more"], "path": coded["path"], "used": used,
                    "cover": cover, "content": len(content), "see": coded.get("see")}
            if best is None or (cand["cover"], len(cand["path"])) > (best["cover"], len(best["path"])):
                best = cand
        if best:
            break
    return best


def expand(phrase: str) -> set[str]:
    """The phrase's words with their synonyms (leg -> limb), for choosing among Tabular children."""
    out = set(words(phrase))
    for w in list(out):
        for x in SYN.get(w, []):
            out |= set(x.split())
    return out - STOP


def _follow(t: Tree, see: str) -> dict | None:
    """The entry a 'see' reference names ('Calculus, gallbladder'), walked in the tree: the main term, then each
    subterm by its essential words."""
    parts = [p.strip() for p in re.sub(r"\s*-\s*see also.*$", "", see).split(",") if p.strip()]
    for k in range(len(parts), 0, -1):
        row = t.main.get(" ".join(_bare(", ".join(parts[:k]))))
        if row:
            node = row
            for want in parts[k:]:
                ww = set(_bare(want))
                nxt = next((x for x in t.kids.get(node["path"], []) if set(_bare(x["term"])) == ww), None)
                if not nxt:
                    break
                node = nxt
            return node
    return None


def coverage(phrase: str, path_terms: list[str]) -> tuple[int, int]:
    """How many of the phrase's content words an Index path accounts for (synonyms count): (covered, content)."""
    toks = words(phrase)
    content = {w for w in toks if w not in STOP and w not in CONNECTORS}
    used = {w for term in path_terms for w in _bare(term)}
    cover = {w for w in content if w in used or set(SYN.get(w, [])) & used}
    return len(cover), len(content)


def side_words(phrase: str) -> list[str]:
    return [SIDES[w] for w in words(phrase) if w in SIDES]
