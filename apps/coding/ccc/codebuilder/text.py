"""Sentence-level note rules (path B's reading of notes): sections, sentences, and the assertion of a mention.

    sections(text)                 -> [(start, end, name)]   headings such as ASSESSMENT AND PLAN, IMPRESSION
    sentences(text)                -> [Sentence(start, end, text, section)]
    assertion(sentence, i, j)      -> present | absent | possible | historical | family
    clause(text, i, j)             -> (start, end) of the clause around a match, for a quotable span

The cues follow the NegEx family of rules (Chapman et al., J Biomed Inform 2001;34:301-10): a cue before the mention in
the same sentence, unless a terminating word (but, however, except, although) or a new clause stands between them.
Uncertainty uses the words of ICD-10-CM Section II.H and IV.H (probable, suspected, likely, questionable, possible,
rule out, compatible with, consistent with, working diagnosis) plus 'versus', 'concern for' and 'may represent'.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Section headings and what they mean for coding.
DIAGNOSTIC = {"assessment", "assessment_plan", "impression", "diagnoses", "discharge_diagnoses", "preop_diagnoses",
              "postop_diagnoses", "complications", "reason", "course", "procedure", "findings"}
SECTION_NAMES = [
    (r"assessment\s*(and|&|/)\s*plan|a\s*/\s*p", "assessment_plan"),
    (r"assessment", "assessment"), (r"impression", "impression"), (r"plan", "plan"),
    (r"discharge diagnos[ie]s", "discharge_diagnoses"),
    (r"diagnos[ie]s|diagnosis|dx|final diagnos[ie]s|ed diagnos[ie]s|clinical impression|principal diagnosis|"
     r"primary diagnosis|secondary diagnos[ie]s|visit diagnos[ie]s|working diagnosis", "diagnoses"),
    (r"impression\s*(and|&|/)\s*plan|a\s*&\s*p", "assessment_plan"),
    (r"pre-?operative diagnos[ie]s|preop(erative)? diagnosis", "preop_diagnoses"),
    (r"post-?operative diagnos[ie]s|postop(erative)? diagnosis", "postop_diagnoses"),
    (r"complications?", "complications"), (r"reason for (observation|admission|consultation|visit)", "reason"),
    (r"hospital course|course", "course"), (r"procedures?( performed)?", "procedure"), (r"findings", "findings"),
    (r"chief complaint|cc", "chief_complaint"), (r"history of present illness|hpi", "hpi"),
    (r"past medical history|pmh|medical history", "pmh"), (r"past surgical history|psh|surgical history", "psh"),
    (r"family history|fh", "family_history"), (r"social history|sh", "social_history"),
    (r"review of systems|ros", "ros"), (r"physical exam(ination)?|exam|objective|vitals", "exam"),
    (r"medications?( prior to admission)?|home medications|discharge medications|meds", "medications"),
    (r"allergies", "allergies"), (r"labs?|data|results( reviewed)?|discharge labs|micro(biology)?", "results"),
    (r"ob history( at delivery admission)?|obstetric history", "ob_history"), (r"prenatal care", "prenatal"),
    (r"birth history", "birth_history"), (r"subjective", "subjective"), (r"disposition", "disposition"),
    (r"follow-?up", "follow_up"), (r"condition at discharge", "condition"), (r"indications?", "indications"),
    (r"description of (the )?procedure", "procedure_description"), (r"estimated blood loss", "ebl"),
    (r"ed course( and medical decision making)?|medical decision making|mdm", "mdm"),
    (r"intake|anthropometrics|nutrition[- ]focused physical exam|malnutrition criteria.*|estimated needs|"
     r"nutrition diagnosis|interventions", "nutrition"),
    (r"pregnancy|labor|delivery|infant", "delivery_record"),
]
_SECTION_RES = [(re.compile(rf"^(?:{p})$", re.I), n) for p, n in SECTION_NAMES]

NEG_PRE = re.compile(
    r"\b(no|not|denies|denied|deny|without|negative for|free of|absence of|absent|ruled out|rules out|"
    r"never|neither|nor|non|did not|does not|do not|is not|was not|were not|cannot|no evidence of|no signs? of|"
    r"no history of|not in|resolved before)\b", re.I)
NEG_POST = re.compile(r"^\W{0,3}(?:was |were |is |has been )?(ruled out|excluded|negative|absent|not (?:present|seen|found)|"
                      r"none|unlikely)\b", re.I)
TERMINATE = re.compile(r"\b(but|however|although|though|except|aside from|apart from|other than|yet|which|who|whose|"
                       r"so|because|since|after|while|then|and now)\b|[;:]", re.I)
UNCERTAIN_PRE = re.compile(
    r"\b(suspected|suspect|suspicion (?:of|for)|possible|possibly|probable|probably|likely|questionable|question of|"
    r"query|rule out|r/o|ro|concern for|concerning for|worrisome for|differential (?:diagnosis )?includes?|"
    r"may represent|might represent|may be|could be|cannot exclude|can't exclude|cannot rule out|consistent with|"
    r"compatible with|working diagnosis|presumed|presumptive|versus|vs\.?|or)\b", re.I)
UNCERTAIN_POST = re.compile(r"^\W{0,3}(?:versus|vs\.?|or)\b|^[^.;]{0,40}\b(?:is|are) (?:suspected|possible|likely|probable)\b",
                            re.I)
HISTORY_PRE = re.compile(r"\b(history of|h/o|hx of|past history of|prior|previous|previously|status post|s/p|former|"
                         r"remote|(?<![-\w])old|healed|in remission)\b", re.I)
HISTORY_POST = re.compile(r"^[^.;]{0,40}\b(\d+ (?:years?|months?) ago|in (?:19|20)\d\d|as a child|years ago|"
                          r"long ago|treated as an outpatient|resolved before)\b", re.I)
FAMILY_PRE = re.compile(r"\b(mother|father|sister|brother|sibling|aunt|uncle|grand(?:mother|father|parent)|"
                        r"family history|maternal|paternal|daughter|son|parents?)\b", re.I)
LIST_ITEM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•]|[a-z][.)])\s+")
LIST_MARK = re.compile(r"(?:\d{1,2}[.)]|[-*•])\s+")


@dataclass
class Sentence:
    start: int
    end: int
    text: str
    section: str


def _heading(line: str) -> str | None:
    """The section a line opens, or None. A heading is a short line (optionally ending with ':') or a 'Label:' prefix."""
    s = line.strip()
    if not s:
        return None
    m = re.match(r"^([A-Za-z][A-Za-z /&\-]{1,60}?)\s*:", s)
    label = None
    if m and (len(s) <= len(m.group(0)) + 1 or m.group(1).isupper() or len(m.group(1).split()) <= 4):
        label = m.group(1)
    elif s.isupper() and len(s) <= 70 and not re.search(r"\d{3}", s):
        label = s.rstrip(":")
    if label is None:
        return None
    for rx, name in _SECTION_RES:
        if rx.match(label.strip()):
            return name
    return "other" if s.isupper() else None


def sections(text: str) -> list[tuple[int, int, str]]:
    """(start, end, section) for each run of text under a heading; text before the first heading is 'header'. The
    heading's own words are left out: a run starts after a heading line, or after the 'Label:' of an inline label."""
    out: list[tuple[int, int, str]] = []
    cur, start = "header", 0
    pos = 0
    for line in text.splitlines(keepends=True):
        name = _heading(line)
        if name is not None:
            if pos > start:
                out.append((start, pos, cur))
            cur = name
            stripped = line.strip()
            m = re.match(r"^\s*[A-Za-z][A-Za-z /&\-]{1,60}?\s*:", line)
            if m and stripped[len(m.group(0).strip()):].strip():
                start = pos + m.end()
            else:
                start = pos + len(line)
        pos += len(line)
    if pos > start:
        out.append((start, pos, cur))
    return out


def section_at(secs: list[tuple[int, int, str]], i: int) -> str:
    for a, b, n in secs:
        if a <= i < b:
            return n
    return "other"


_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"(])|\n\s*\n|\n(?=\s*(?:\d{1,2}[.)]|[-*•])\s)|\n(?=[A-Z][A-Z /&-]{3,}:?\s*$)|"
                       r"\n(?=[A-Z][A-Za-z /&-]{1,40}:\s)", re.M)


def sentences(text: str) -> list[Sentence]:
    """Sentences with offsets: split at sentence ends, blank lines, list items and headings. Line wraps inside a
    paragraph don't end a sentence."""
    secs = sections(text)
    out: list[Sentence] = []
    for a, b, name in secs:
        chunk = text[a:b]
        pos = 0
        pieces = []
        for m in _BOUNDARY.finditer(chunk):
            pieces.append((pos, m.start()))
            pos = m.end()
        pieces.append((pos, len(chunk)))
        for s, e in pieces:
            seg = chunk[s:e]
            lead = len(seg) - len(seg.lstrip())
            seg = seg.strip()
            if not seg:
                continue
            st = a + s + lead
            out.append(Sentence(st, st + len(seg), seg, name))
    return out


def clause(text: str, i: int, j: int, cap: int = 140) -> tuple[int, int]:
    """Widen a match to its clause: back to the previous sentence or list start, forward to the sentence end. A period
    between digits (2.14) is a decimal point, not a sentence end."""
    def stop_back(k: int) -> bool:
        ch = text[k - 1]
        if ch == "." and k - 2 >= 0 and text[k - 2].isdigit() and k < len(text) and text[k].isdigit():
            return False
        return ch in ".;:\n"

    def stop_fwd(k: int) -> bool:
        ch = text[k]
        if ch == "." and k > 0 and text[k - 1].isdigit() and k + 1 < len(text) and text[k + 1].isdigit():
            return False
        return ch in ".;\n"

    a = i
    while a > 0 and not stop_back(a) and i - a < cap // 2:
        a -= 1
    while a < i and text[a] in " \t":
        a += 1
    m = LIST_MARK.match(text, a)
    if m and m.end() <= i:
        a = m.end()
    b = j
    while b < len(text) and not stop_fwd(b) and b - j < cap // 2:
        b += 1
    # A line wrap inside a sentence: keep going when the next line continues in lower case.
    while b < len(text) - 1 and text[b] == "\n" and b - j < cap and text[b + 1:b + 2].islower():
        b += 1
        while b < len(text) and not stop_fwd(b) and b - j < cap:
            b += 1
    while b > j and text[b - 1] in " ,":
        b -= 1
    return a, b


def _words_between(window: str, cue_end: int) -> int:
    return len(window[cue_end:].split())


def assertion(sent: Sentence, i: int, j: int, kind: str = "condition") -> str:
    """The assertion of the mention at sentence-relative offsets [i, j)."""
    s = sent.text
    before = s[:i]
    after = s[j:]
    if sent.section == "family_history":
        return "family"
    # Window: back to the last terminating word before the mention.
    cut = 0
    for m in TERMINATE.finditer(before):
        cut = m.end()
    window = before[cut:]
    negs = list(NEG_PRE.finditer(window))
    if negs:
        neg = negs[-1]
        between = window[neg.end():]
        listy = re.search(r"\b(negative for|denies|no)\b", neg.group(0), re.I) and "," in between
        if (_words_between(window, neg.end()) <= 6 or (listy and _words_between(window, neg.end()) <= 16)) and \
                (not re.search(r"\b(with|and new|new)\b", between, re.I) or re.search(r"\bnegative for\b", window, re.I)):
            return "absent"
    if NEG_POST.search(after):
        return "absent"
    if FAMILY_PRE.search(window) and re.search(r"\b(with|has|had|history)\b", window, re.I):
        return "family"
    uns = list(UNCERTAIN_PRE.finditer(window))
    if uns:
        u = uns[-1]
        word = u.group(1).lower()
        near = _words_between(window, u.end()) <= 4
        if near and (word != "or" or re.search(r"\b(versus|vs|possible|suspected|may represent|likely)\b", s, re.I)):
            return "possible"
    if UNCERTAIN_POST.search(after):
        return "possible"
    if re.search(r"\b(differential (?:diagnosis )?includes?)\b", before, re.I):
        return "possible"
    hist = list(HISTORY_PRE.finditer(window))
    if hist and _words_between(window, hist[-1].end()) <= 4:
        return "historical"
    if HISTORY_POST.search(after):
        return "historical"
    return "present"


def qualifier_uncertain(sent: Sentence, j: int) -> bool:
    """'Acute encephalopathy, likely metabolic': the words after the mention carry an uncertainty cue."""
    tail = sent.text[j:j + 40]
    return bool(re.match(r"^\W{0,3}(likely|probably|possibly|suspected|presumed)\b", tail, re.I))


def list_marker_free(text: str) -> str:
    return LIST_ITEM.sub("", text)
