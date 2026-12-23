"""Facts from documents: path B's own reading of notes and transcripts, and path A's spans mapped to the same concepts.

    spans_b(ev)          -> spans found by the sentence rules (E3's span shape, path "B")
    spans_a(ev)          -> path A spans from ccc.reader's output when it exists (path "A"), mapped to our concepts
    facts(spans)         -> spans that name a concept, with the qualifiers the code builder needs

A span carries `provider_documentation` (a signed physician or APP note), `pending_signature` (an unsigned provider
note) or neither (nursing, dietitian, transcripts: indicators only). Only provider documentation becomes a code
(ICD-10-CM I.A.19, III.B); the rest can start a query.
"""
from __future__ import annotations

import re

from . import lexicon as lx
from . import text as tx

# A qualifier the clause negates ("without severe features", "no organ dysfunction") isn't a qualifier.
QUAL_NEGATED = re.compile(r"\b(?:without|no|not|denies|negative for|absence of)\s+(?:\w+[\s-]+){0,2}$", re.I)


def qualifiers_in(concept: str, text: str) -> list[str]:
    out = []
    for name, rx in QUALIFIERS.get(concept, []):
        for m in re.finditer(rx, text or "", re.I):
            if not QUAL_NEGATED.search(text[max(0, m.start() - 40):m.start()]):
                out.append(name)
                break
    return out


# Qualifiers read from the clause around a mention, per concept: name -> regex.
QUALIFIERS: dict[str, list[tuple[str, str]]] = {
    "encephalopathy": [("metabolic", r"\bmetabolic\b"), ("septic", r"\bseptic\b|\bdue to sepsis\b|\bfrom sepsis\b"),
                       ("toxic", r"\btoxic\b"), ("hepatic", r"\bhepatic\b"), ("hypertensive", r"\bhypertensive\b"),
                       ("wernicke", r"\bwernicke\b")],
    "aki": [("atn", r"\bacute tubular necrosis\b|\bATN\b")],
    "ckd": [("esrd", r"\bend[- ]stage\b|\bESRD\b"), ("diabetic", r"\bdiabetic\b"), ("hypertensive", r"\bhypertensive\b"),
            ("dialysis", r"\b(?:chronic|maintenance|requiring|on) (?:hemo)?dialysis\b|\bdialysis[- ]dependent\b")],
    "respiratory_failure": [("hypoxic", r"\bhypox(?:ic|emic|ia)\b"), ("hypercapnic", r"\bhypercap(?:nic|nia)\b|\bhypercarbi[ac]\b"),
                            ("acute_on_chronic", r"\bacute on chronic\b"), ("chronic", r"\bchronic\b"),
                            ("acute", r"\bacute\b")],
    "diabetes_t2": [("hyperglycemia", r"\bhyperglycemi[ac]\b|\buncontrolled\b|\bpoorly controlled\b|\binadequately controlled\b"),
                    ("hypoglycemia", r"\bhypoglycemi[ac]\b"),
                    ("ckd", r"\bchronic kidney\b|\bdiabetic kidney\b|\bnephropathy\b|\bCKD\b"),
                    ("neuropathy", r"\bneuropathy\b"), ("without", r"\bwithout complications?\b")],
    "pneumonia": [("lobar", r"\blobar pneumonia\b"), ("aspiration", r"\baspiration\b"), ("viral", r"\bviral pneumonia\b")],
    "sepsis": [("organ_dysfunction", r"\borgan dysfunction\b|\bend[- ]organ\b|\bseptic shock\b")],
    "asthma": [("mild_intermittent", r"\bmild intermittent\b"), ("mild_persistent", r"\bmild persistent\b"),
               ("moderate_persistent", r"\bmoderate persistent\b"), ("severe_persistent", r"\bsevere persistent\b"),
               ("exacerbation", r"\bexacerbation\b"), ("status", r"\bstatus asthmaticus\b")],
    "meniscus_tear": [("medial", r"\bmedial\b"), ("lateral", r"\blateral\b"), ("complex", r"\bcomplex\b"),
                      ("bucket_handle", r"\bbucket[- ]handle\b"), ("peripheral", r"\bperipheral\b"),
                      ("old", r"\bold\b|\bdegenerative\b|\bchronic\b")],
    "chondromalacia": [("patella", r"\bpatell(?:a|ar)\b"), ("knee", r"\bknee\b|\bfemoral condyle\b|\btibial plateau\b|\btrochle")],
    "preeclampsia": [("severe", r"\bwith severe features\b|\bsevere\b"), ("hellp", r"\bHELLP\b"),
                     ("superimposed", r"\bsuperimposed\b|\bwith (?:chronic|pre-?existing) hypertension\b"),
                     ("mild", r"\bwithout severe features\b|\bmild\b|\bmoderate\b")],
    "pph": [("atony", r"\batony\b|\batonic\b"), ("retained", r"\bretained placenta\b"), ("delayed", r"\bdelayed\b|\bsecondary\b")],
    "anemia": [("blood_loss", r"\bblood loss\b|\bpost-?hemorrhagic\b|\bhemorrhage\b"), ("acute", r"\bacute\b"),
               ("postpartum", r"\bpost-?partum\b"), ("iron", r"\biron deficiency\b")],
    "laceration": [("d1", r"\b(?:first|1st)[- ]degree\b"), ("d2", r"\b(?:second|2nd)[- ]degree\b"),
                   ("d3", r"\b(?:third|3rd)[- ]degree\b"), ("d4", r"\b(?:fourth|4th)[- ]degree\b")],
    "gdm": [("diet", r"\bdiet[- ]controlled\b|\bA1 ?GDM\b|\bGDMA1\b"), ("insulin", r"\binsulin\b"),
            ("oral", r"\bmetformin\b|\bglyburide\b|\boral\b|\bA2 ?GDM\b|\bGDMA2\b")],
    "malnutrition": [("severe", r"\bsevere\b"), ("moderate", r"\bmoderate\b"), ("mild", r"\bmild\b")],
    "obesity": [("morbid", r"\bmorbid(?:ly)?\b|\bsevere obesity\b"), ("class1", r"\bclass (?:1|i)\b"),
                ("class2", r"\bclass (?:2|ii)\b"), ("class3", r"\bclass (?:3|iii)\b")],
    "heart_failure": [("systolic", r"\bsystolic\b|\bHFrEF\b|\breduced ejection fraction\b"),
                      ("diastolic", r"\bdiastolic\b|\bHFpEF\b|\bpreserved ejection fraction\b"),
                      ("combined", r"\bcombined\b"), ("acute_on_chronic", r"\bacute on chronic\b"),
                      ("acute", r"\bacute\b|\bdecompensated\b"), ("chronic", r"\bchronic\b|\bcompensated\b")],
    "cough": [("acute", r"\bacute\b"), ("chronic", r"\bchronic\b")],
    "fever": [],
    "hypoxemia": [("exertion", r"\bexertion(?:al)?\b|\bwith walking\b|\bambulat")],
}

LINK = re.compile(r"\b(?:due to|secondary to|from|caused by|because of|related to|in the setting of)\b\s+([^.;]{2,80})",
                  re.I)

# Transcript and nursing phrasings that are indicators (never codes): concept -> regex.
INDICATOR_PHRASES = [
    ("ckd", r"\bkidneys? (?:were|was|are|is) (?:at )?stage (?:three|3)\b|\bstage (?:three|3) kidney\b"),
    ("edema", r"\bankles? (?:have been |has been |are |is )?swell(?:ing|en)\b|\bleaves a dent\b|\bpitting\b"),
    ("dyspnea", r"\bstop halfway\b|\bout of breath\b|\bshort of breath\b|\bwinded\b|\bbreathless"),
    ("orthopnea", r"\b(?:two|2|three|3) pillows\b"),
    ("encephalopathy", r"\bdidn'?t know what day\b|\bconfused\b|\bnot making sense\b|\bdisoriented\b|\bCAM-ICU\s+positive\b|"
                       r"\bpositive CAM\b"),
    ("anemia", r"\blight-?headed(?:ness)?\b|\bdizz(?:y|iness)\b"),
    ("malnutrition", r"\bdoes not meet criteria for malnutrition\b|\bmeets criteria for (?:\w+ )?malnutrition\b"),
]


def _span(doc: dict, start: int, end: int, text: str, concept: str, kind: str, assertion: str, section: str,
          attrs: dict, path: str = "B", turn: int | None = None) -> dict:
    if doc.get("transcript_id"):
        sid = f"{doc['transcript_id']}#{turn}:{start}-{end}"
    else:
        sid = f"{doc['note_id']}:{start}-{end}"
    author = doc.get("author") or {}
    return {
        "span_id": sid, "doc_id": f"transcript:{doc['transcript_id']}" if doc.get("transcript_id") else f"note:{doc['note_id']}",
        "source": "transcript" if doc.get("transcript_id") else "note", "note_id": doc.get("note_id"),
        "transcript_id": doc.get("transcript_id"), "turn": turn, "start": start, "end": end, "text": text,
        "concept": concept, "kind": kind, "assertion": assertion,
        "timing": {"episode": attrs.get("episode"), "onset": None, "date": None,
                   "documented_ts": doc.get("documented_ts")},
        "acuity": attrs.get("acuity"), "severity": attrs.get("severity"), "laterality": attrs.get("laterality"),
        "site": attrs.get("site"), "organism": attrs.get("organism"), "due_to": attrs.get("due_to") or [],
        "qualifiers": attrs.get("qualifiers") or [], "index_terms": [], "stage": attrs.get("stage"),
        "speaker_role": doc.get("speaker_role") or author.get("role"), "author_role": author.get("role"),
        "provider_documentation": bool(doc.get("provider_documentation")),
        "pending_signature": bool(doc.get("pending_signature")), "section": section, "path": path,
        "note_kind": doc.get("kind"), "csn": doc.get("csn"),
    }


def _attrs(concept: str, clause_text: str, sentence_text: str, note_text: str) -> dict:
    quals = qualifiers_in(concept, clause_text)
    acuity = lx.ACUITY_WORDS.search(clause_text)
    sev = lx.SEVERITY_WORDS.search(clause_text)
    links = []
    for m in LINK.finditer(clause_text):
        target = m.group(1)
        for c in lx.CONCEPTS:
            if c.cid != concept and c.regex.search(target):
                links.append({"concept": c.cid, "text": target.strip()})
    lat = lx.laterality_in(clause_text) or lx.laterality_in(sentence_text)
    if lat is None and concept in ("meniscus_tear", "chondromalacia"):
        lat = lx.laterality_in(note_text[:600])
    return {"qualifiers": quals, "acuity": acuity.group(1).lower().replace(" ", "_") if acuity else None,
            "severity": sev.group(1).lower() if sev else None, "laterality": lat,
            # The clause can stop at the abbreviation's period ("E. coli"), so the sentence is read too
            "organism": (lx.organism_in(clause_text) or lx.organism_in(sentence_text))
            if concept in ("sepsis", "pneumonia", "uti", "pyelonephritis") else None,
            "stage": lx.stage_in(clause_text) if concept in ("ckd", "pressure_injury") else None, "due_to": links}


def _items(text: str) -> list[tuple[int, int]]:
    """List items and paragraphs: (start, end) runs that a numbered or bulleted item or a blank line opens."""
    out, start = [], 0
    for m in re.finditer(r"\n\s*\n|\n(?=\s*\d{1,2}[.)]\s)|\n(?=\s*[-*•]\s)", text):
        out.append((start, m.start()))
        start = m.end()
    out.append((start, len(text)))
    return out


def note_docs(ev: dict, include_other: bool = True) -> list[dict]:
    docs = []
    for n in ev["notes"] + ([n for n in ev.get("other_notes") or []] if include_other else []):
        docs.append({"note_id": n["note_id"], "kind": n.get("kind"), "text": n["text"], "author": n.get("author") or {},
                     "provider_documentation": n.get("provider_documentation"),
                     "pending_signature": n.get("pending_signature"), "csn": n.get("csn"),
                     "documented_ts": n.get("service_from"), "signed_ts": n.get("signed_ts")})
    return docs


def spans_b(ev: dict, include_other: bool = True) -> list[dict]:
    """Path B: every concept mention in the encounter's notes (and the patient's earlier signed provider notes), with
    assertion and qualifiers, plus indicator phrasings in nursing notes and transcripts."""
    out: list[dict] = []
    newborn = ev.get("setting") == "newborn"
    for doc in note_docs(ev, include_other):
        text = doc["text"]
        items = _items(text)
        for sent in tx.sentences(text):
            for c in lx.CONCEPTS:
                if newborn and c.cid in OB_CONCEPTS:
                    continue
                for m in c.regex.finditer(sent.text):
                    i, j = m.start(), m.end()
                    if c.exclude and re.search(c.exclude, sent.text[max(0, i - 30):j + 40], re.I):
                        continue
                    a = tx.assertion(sent, i, j, c.kind)
                    if c.kind == "status" and c.cid == "tobacco_current" and a in ("historical",):
                        continue
                    abs_i, abs_j = sent.start + i, sent.start + j
                    ci, cj = tx.clause(text, abs_i, abs_j)
                    item = next(((a0, b0) for a0, b0 in items if a0 <= abs_i < b0), (sent.start, sent.end))
                    attrs = _attrs(c.cid, text[ci:cj], sent.text, text)
                    if c.cid == "sepsis" and "organ_dysfunction" in qualifiers_in("sepsis", text[item[0]:item[1]]):
                        attrs["qualifiers"] = sorted(set(attrs["qualifiers"]) | {"organ_dysfunction"})
                    if tx.qualifier_uncertain(sent, j):
                        attrs["qualifiers"] = sorted(set(attrs["qualifiers"]) | {"qualifier_uncertain"})
                    sp = _span(doc, ci, cj, text[ci:cj], c.cid, c.kind, a, sent.section, attrs)
                    sp["match"] = [abs_i, abs_j]
                    sp["item"] = list(item)
                    out.append(sp)
            if not doc["provider_documentation"] and not doc["pending_signature"]:
                for cid, pat in INDICATOR_PHRASES:
                    for m in re.finditer(pat, sent.text, re.I):
                        abs_i, abs_j = sent.start + m.start(), sent.start + m.end()
                        ci, cj = tx.clause(text, abs_i, abs_j)
                        a = tx.assertion(sent, m.start(), m.end())
                        sp = _span(doc, ci, cj, text[ci:cj], cid, "finding", a, sent.section, {})
                        sp["match"] = [abs_i, abs_j]
                        sp["indicator"] = True
                        out.append(sp)
    out += index_spans(ev, out)
    for t in ev.get("transcripts") or []:
        doc = {"transcript_id": t["transcript_id"], "provider_documentation": False, "pending_signature": False,
               "csn": t.get("csn") or ev["csn"]}
        for tu in t["turns"]:
            d = dict(doc, speaker_role=tu.get("role"), documented_ts=tu.get("ts"))
            for cid, pat in INDICATOR_PHRASES:
                for m in re.finditer(pat, tu["text"], re.I):
                    sent = tx.Sentence(0, len(tu["text"]), tu["text"], "transcript")
                    a = tx.assertion(sent, m.start(), m.end())
                    ci, cj = tx.clause(tu["text"], m.start(), m.end())
                    sp = _span(d, ci, cj, tu["text"][ci:cj], cid, "finding", a, "transcript", {}, turn=tu["turn"])
                    sp["match"] = [m.start(), m.end()]
                    sp["indicator"] = True
                    sp["ts"] = tu.get("ts")
                    out.append(sp)
    return dedupe(out)


INDEX_SECTIONS = {"assessment", "assessment_plan", "impression", "diagnoses", "discharge_diagnoses", "postop_diagnoses",
                  "complications", "reason"}
CLAUSE_END = re.compile(r"\.(?:\s|$)|;|:\s|\s[-\u2013\u2014]\s|,\s(?:on|continue|started|start|treated|s/p|status post|"
                        r"now|currently|improving|resolved|stable|managed|given|which|that|with plan)\b", re.I)


def index_spans(ev: dict, lexicon: list[dict]) -> list[dict]:
    """Diagnosis lines in a provider's assessment that no lexicon concept names, looked up in the Alphabetic Index
    (ccc.codebuilder.indexer). Each becomes a span with concept 'index:<code>'."""
    from ccc import refdata  # noqa: PLC0415

    from . import indexer  # noqa: PLC0415

    try:
        v = refdata.version_for("icd10cm", ev["times"].get("service_date"))
        t = indexer.tree(v["version_id"]) if v else None
    except Exception:  # noqa: BLE001 - no code sets loaded: the lexicon alone
        return []
    if t is None:
        return []
    out = []
    taken = [(sp.get("note_id"), sp["start"], sp["end"]) for sp in lexicon
             if sp.get("note_id") and not sp.get("indicator") and sp.get("assertion") != "absent"]
    for doc in note_docs(ev, include_other=False):
        if not (doc["provider_documentation"] or doc["pending_signature"]):
            continue
        text = doc["text"]
        prev = ""
        for sent in tx.sentences(text):
            numbered = bool(tx.LIST_ITEM.match(sent.text)) or bool(re.fullmatch(r"\s*\d{1,2}[.)]\s*", prev))
            prev = sent.text
            if sent.section not in INDEX_SECTIONS and not (numbered and sent.section in ("other", "header")):
                continue
            body = tx.LIST_ITEM.sub("", sent.text)
            lead = len(sent.text) - len(body)
            m = CLAUSE_END.search(body)
            clause = body[:m.start()] if m else body
            a0 = sent.start + lead
            a1 = a0 + len(clause)
            if not clause.strip() or indexer.PLAN.match(clause) or len(indexer.words(clause)) > 12:
                continue
            if any(n == doc.get("note_id") and i < a1 and j > a0 for n, i, j in taken):
                continue
            cand = indexer.match(clause, t, ev["times"].get("service_date"))
            if not cand or not cand["content"] or cand["cover"] < max(1, -(-3 * cand["content"] // 5)):
                continue
            a = tx.assertion(sent, lead, lead + len(clause))
            sp = _span(doc, a0, a1, text[a0:a1], f"index:{cand['code']}", "condition", a, sent.section,
                       {"qualifiers": []})
            sp["index"] = {"code": cand["code"], "needs_more": cand["needs_more"], "path": cand["path"],
                           "sides": indexer.side_words(clause), "words": sorted(indexer.expand(clause)),
                           "version_id": v["version_id"]}
            sp["match"] = [a0, a1]
            out.append(sp)
    return out


OB_CONCEPTS = {"preeclampsia", "hellp", "gestational_htn", "arrest_dilation", "arrest_descent", "prolonged_first_stage", "pph",
               "chorioamnionitis", "intrapartum_fever", "laceration", "gdm"}


def dedupe(spans: list[dict]) -> list[dict]:
    """One span per (document, clause, concept); the first wins."""
    seen, out = set(), []
    for s in spans:
        key = (s["span_id"], s["concept"])
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def spans_a(ev: dict) -> list[dict]:
    """Path A's spans from ccc.reader (E3) for this encounter, mapped to our concepts; [] when path A hasn't run."""
    try:
        from ccc import reader  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - path A not installed yet
        return []
    try:
        raw = reader.spans_for(ev["csn"], provider_only=False)
    except Exception:  # noqa: BLE001 - no output for this encounter
        return []
    return map_spans(raw or [], ev)


def map_spans(raw: list[dict], ev: dict, path: str = "A") -> list[dict]:
    """Spans in E3's shape mapped to our concepts. The reader's assertion, laterality, organism and qualifiers are kept;
    the concept comes from matching our lexicon against the span's text (index_terms are a hint we don't need). A span
    whose text isn't in the note at its offsets is dropped."""
    notes = {n["note_id"]: n for n in ev["notes"] + (ev.get("other_notes") or [])}
    turns = {(t["transcript_id"], tu["turn"]): tu["text"] for t in ev.get("transcripts") or [] for tu in t["turns"]}
    out = []
    for s in raw:
        txt = s.get("text") or ""
        note = notes.get(s.get("note_id"))
        if s.get("note_id"):
            if not note or note["text"][s.get("start", 0):s.get("end", 0)] != txt:
                continue
        elif s.get("transcript_id"):
            tt = turns.get((s["transcript_id"], int(s.get("turn") or 0)))
            if tt is None or tt[s.get("start", 0):s.get("end", 0)] != txt:
                continue
        for c in lx.CONCEPTS:
            m = c.regex.search(txt)
            if not m:
                continue
            if c.exclude and re.search(c.exclude, txt, re.I):
                continue
            sp = dict(s)
            sp["concept"] = c.cid
            sp["kind"] = c.kind
            sp["path"] = path
            quals = qualifiers_in(c.cid, txt)
            sp["qualifiers"] = sorted(set(quals) | {q for q in s.get("qualifiers") or [] if isinstance(q, str) and
                                                    q in {n for n, _ in QUALIFIERS.get(c.cid, [])}})
            org = lx.organism_in(txt) or (lx.organism_in(s.get("organism") or "") if s.get("organism") else None)
            sp["organism"] = org if c.cid in ("sepsis", "pneumonia", "uti", "pyelonephritis") else None
            sp["stage"] = lx.stage_in(txt) if c.cid in ("ckd", "pressure_injury") else None
            sp["laterality"] = s.get("laterality") or lx.laterality_in(txt)
            sp["due_to"] = [{"concept": d2.cid, "text": d.get("text")} for d in s.get("due_to") or []
                            for d2 in lx.CONCEPTS if d2.regex.search(d.get("text") or d.get("concept") or "")][:3]
            sp["note_kind"] = (note or {}).get("kind")
            sp["provider_documentation"] = bool((note or {}).get("provider_documentation"))
            sp["pending_signature"] = bool((note or {}).get("pending_signature"))
            sp["indicator"] = not (sp["provider_documentation"] or sp["pending_signature"])
            sp["csn"] = (note or {}).get("csn") or ev["csn"]
            sp.setdefault("section", None)
            if note and not sp.get("timing", {}).get("documented_ts"):
                sp["timing"] = {**(sp.get("timing") or {}), "documented_ts": note.get("service_from")}
            sp["match"] = [s.get("start", 0) + m.start(), s.get("start", 0) + m.end()]
            out.append(sp)
            break
        else:
            hit = _index_for_span(s, txt, note, ev)
            if hit:
                out.append(hit)
    return out


def _index_for_span(s: dict, txt: str, note: dict | None, ev: dict) -> dict | None:
    """A path A condition the lexicon doesn't name, looked up in the Alphabetic Index: the reader's index_terms first
    (walked exactly), else the span's words (ccc.codebuilder.indexer). Provider documentation only."""
    if s.get("kind") != "condition" or not note or not (note.get("provider_documentation") or
                                                        note.get("pending_signature")):
        return None
    from ccc import refdata  # noqa: PLC0415

    from . import indexer  # noqa: PLC0415

    on = ev["times"].get("service_date")
    code, path = None, None
    terms = [t for t in (s.get("index_terms") or []) if isinstance(t, str) and t.strip()]
    extra = [q for q in (s.get("qualifiers") or []) if isinstance(q, str)] + \
        [x.replace("_", " ") for x in (s.get("acuity"), s.get("severity")) if isinstance(x, str)
         and x not in ("acute_on_chronic",)]
    phrase = " ".join([txt] + [q for q in extra if q.lower() not in txt.lower()])

    def enough(cover: int, content: int) -> bool:
        return content > 0 and cover >= max(1, -(-3 * content // 5))

    try:
        best = (0, None, None)
        if terms:
            # The reader's Index path is a hint: walked exactly, and kept only when it accounts for the span's words.
            hit = refdata.index_lookup(terms, on)
            if hit and hit.get("code") and len(hit.get("matched") or []) == len(terms):
                cov, cont = indexer.coverage(phrase, hit.get("matched") or terms)
                if enough(cov, cont):
                    best = (cov, hit["code"], " > ".join(hit.get("matched") or terms))
        v = refdata.version_for("icd10cm", on)
        cand = indexer.match(phrase, indexer.tree(v["version_id"]), on) if v else None
        if cand and enough(cand["cover"], cand["content"]) and cand["cover"] > best[0]:
            best = (cand["cover"], cand["code"], cand["path"])
        code, path = best[1], best[2]
    except Exception:  # noqa: BLE001 - no code sets loaded: the lexicon alone
        return None
    if not code:
        return None
    sp = dict(s)
    sp.update({"concept": f"index:{code}", "path": "A", "qualifiers": [], "note_kind": note.get("kind"),
               "provider_documentation": bool(note.get("provider_documentation")),
               "pending_signature": bool(note.get("pending_signature")), "indicator": False,
               "csn": note.get("csn") or ev["csn"], "laterality": s.get("laterality") or lx.laterality_in(txt),
               "match": [s.get("start", 0), s.get("end", 0)], "due_to": []})
    sp.setdefault("section", None)
    if not (sp.get("timing") or {}).get("documented_ts"):
        sp["timing"] = {**(sp.get("timing") or {}), "documented_ts": note.get("service_from")}
    sides = indexer.side_words(txt) or ([s["laterality"]] if s.get("laterality") in ("left", "right", "bilateral")
                                        else [])
    sp["index"] = {"code": code, "needs_more": None, "path": path, "sides": sides,
                   "words": sorted(indexer.expand(txt)), "version_id": None}
    return sp


def path_a_status(csn: str) -> dict:
    """Whether path A output exists for an encounter and which path produced it (llm, fallback, mixed)."""
    try:
        from ccc import reader  # noqa: PLC0415

        out = reader.load_output(csn)
    except Exception:  # noqa: BLE001
        out = None
    if not out:
        return {"available": False}
    return {"available": True, "path": out.get("path"), "model": out.get("model"), "created_ts": out.get("created_ts"),
            "cached": all(d.get("cached") for d in out.get("documents") or [])}
