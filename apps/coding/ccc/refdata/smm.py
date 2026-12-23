"""Parser for the CDC page 'Identifying Severe Maternal Morbidity (SMM)': 21 indicators with ICD-10 codes.

Cells mix exact codes ('O72.3'), placeholders ('I21.xx', 'O15. X'), and ranges ('O29.112–O29.119',
'O88.012–O88.03'). Every pattern is kept as published and read as a prefix: 'I21.xx' covers every I21 code, and a
range covers the codes from its first code through every code that starts with its last one.
"""

from __future__ import annotations

import html as htmllib
import re

_FOOTNOTE_EXCLUDED = "excluded, but could be examined separately"


def _cell_text(cell: str) -> str:
    s = re.sub(r"<[^>]+>", " ", cell)
    s = htmllib.unescape(s).replace("\xa0", " ")
    return " ".join(s.split())


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _pattern_parts(token: str, family: str) -> tuple[str, str | None] | None:
    t = token.strip().upper().replace(" ", "")
    if not t:
        return None

    def clean(p: str) -> str:
        p = p.replace(".", "")
        # An ICD-10-CM code never ends in X (X only holds a place before a 7th character), so trailing x's in a
        # diagnosis pattern are wildcards. ICD-10-PCS codes are taken as printed.
        return p.rstrip("X") if family == "icd10cm" else p

    parts = re.split(r"[–—-]", t)
    if len(parts) == 2 and parts[0] and parts[1]:
        return clean(parts[0]), clean(parts[1])
    return clean(t), None


def parse_page(page: str) -> dict:
    """-> {"date": 'YYYY-MM-DD' or None, "indicators": [...], "patterns": [...], "footnotes": [...]}"""
    m = re.search(r'name="DC\.date"\s+content="(\d{4}-\d{2}-\d{2})', page)
    date = m.group(1) if m else None
    i, j = page.find("<table"), page.find("</table>")
    if i < 0 or j < 0:
        raise ValueError("the CDC page has no table")
    table = page[i:j]
    indicators: list[dict] = []
    patterns: list[dict] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.S):
        heads = re.findall(r"<th[^>]*>(.*?)</th>", row, flags=re.S)
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
        if len(heads) != 1 or len(cells) < 3:
            continue
        name = _cell_text(heads[0])
        starred = name.endswith("*")
        name = name.rstrip("*").strip()
        kind = _cell_text(cells[0]).lower()
        icd9, icd10 = _cell_text(cells[1]), _cell_text(cells[2])
        ind_id = slug(name)
        indicators.append({"indicator_id": ind_id, "indicator": name, "kind": kind,
                           "excluded_from_count": starred, "icd10_text": icd10, "icd9_text": icd9,
                           "seq": len(indicators)})
        family = "icd10pcs" if kind == "pr" else "icd10cm"
        for tok in [t for t in icd10.split(",") if t.strip()]:
            parts = _pattern_parts(tok, family)
            if parts is None:
                continue
            patterns.append({"indicator_id": ind_id, "family": family, "pattern": tok.strip(),
                             "code_from": parts[0], "code_to": parts[1], "seq": len(patterns)})
    after = _cell_text(re.sub(r"<(p|li|br|div)[^>]*>", "\n", page[j:j + 4000]).replace("\n", " \n "))
    footnotes = [f.strip() for f in re.findall(r"(\*[A-Z].{3,160}?\.(?=\s|$)|\b\d\.\s[A-Z].{3,200}?\.(?=\s|$))", after)]
    if not any(_FOOTNOTE_EXCLUDED in f.lower() for f in footnotes) and _FOOTNOTE_EXCLUDED in page.lower():
        footnotes.append("*Excluded, but could be examined separately.")
    return {"date": date, "indicators": indicators, "patterns": patterns, "footnotes": footnotes}


def matches(code: str, code_from: str, code_to: str | None) -> bool:
    if code_to is None:
        return code.startswith(code_from)
    return code_from <= code and (code <= code_to or code.startswith(code_to))
