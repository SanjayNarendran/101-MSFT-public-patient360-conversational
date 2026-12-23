"""Federal Register documents and public inspection, and eCFR versions."""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urlencode

from ..classify import classify
from ..dates import long_date, parse_date
from ..normalize import canonical_json
from . import Candidate, Ctx, ParseResult, first_sentences, parser

FR_FIELDS = ["document_number", "title", "type", "action", "abstract", "publication_date", "effective_on",
             "comments_close_on", "dates", "cfr_references", "html_url", "docket_ids", "regulation_id_numbers",
             "correction_of", "corrections"]
CMS = "centers-for-medicare-medicaid-services"

# Programs outside the first build (SPEC 10.1: psychiatric, rehabilitation and skilled nursing payment systems) and
# CMS rules that don't touch coding, billing or quality reporting for this system.
_OUT_OF_SCOPE = re.compile(
    r"hospice|skilled nursing|inpatient rehabilitation|inpatient psychiatric|home health|end-stage renal|\besrd\b|"
    r"organ procurement|drug price negotiation|prescription drug benefit|\bpart d\b|marketplace|"
    r"notice of benefit and payment|clinical laboratory improvement|\bclia\b|global benchmark|nondiscrimination|"
    r"made in america|durable medical equipment|accrediting organizations|pharmacy benefit|"
    r"health care-related taxes|community engagement|master list of items|state directed payments|organ transplant|"
    r"rising drug costs|patient protection and affordable care act", re.I)
_RELEVANT = re.compile(
    r"inpatient prospective payment|outpatient prospective payment|physician fee schedule|medicare advantage|"
    r"contract year|conditions? of participation|hospital condition|program integrity|uncover|improper payment|"
    r"icd-10|code set|coding|obstetric|maternity|\bdrg|risk adjustment|quality reporting|episode|alternative payment|"
    r"prior authorization|administrative requirements", re.I)
_PREFIX = re.compile(r"^(?:Medicare(?: and Medicaid)?(?:, Medicaid, and [A-Za-z ]+)? Programs?)[;:]\s*", re.I)
_PROGRAMS = [
    (r"Inpatient Prospective Payment", "IPPS"), (r"Outpatient Prospective Payment", "OPPS and ASC"),
    (r"Physician Fee Schedule", "Physician fee schedule"),
    (r"Contract Year (\d{4}) Policy and Technical Changes to the Medicare Advantage", "CY{0} Medicare Advantage policy"),
]


def dockets(doc: dict) -> list[str]:
    out: list[str] = []
    for d in doc.get("docket_ids") or []:
        out += [p.strip() for p in re.split(r"\s+and\s+|,|;", d) if p.strip()]
    return out


def lifecycle_for(doc: dict) -> str | None:
    """CMS-1849-P, CMS-1849-F and CMS-1849-CN3 share 'cms-1849'; otherwise the first RIN."""
    for d in dockets(doc):
        m = re.match(r"(CMS-\d{4})", d, re.I)
        if m:
            return m[1].lower()
    rins = doc.get("regulation_id_numbers") or []
    return f"rin-{rins[0].lower()}" if rins else None


def kind_for(doc: dict) -> str:
    action = (doc.get("action") or "").lower()
    if "correct" in action or str(doc.get("document_number", "")).upper().startswith("C1-") or \
            any(re.search(r"-CN\d*$", d, re.I) for d in dockets(doc)):
        return "correction"
    if "request for information" in action or (doc.get("title") or "").lower().startswith("request for information"):
        return "guidance"
    t = (doc.get("type") or "").lower()
    if t in ("proposed rule", "prorule"):
        return "proposed"
    return "final"


def short_title(doc: dict) -> str:
    """A readable title: the program and year, the kind of document and the docket."""
    title = " ".join((doc.get("title") or "").split())
    k = kind_for(doc)
    kind = {"final": "final rule", "proposed": "proposed rule", "correction": "correction",
            "guidance": "request for information"}[k]
    if k == "final" and "final rule with comment" in (doc.get("action") or "").lower():
        kind = "final rule with comment period"
    year = None
    m = re.search(r"(?:Calendar Year|Fiscal Year|CY|FY)(?:\s*\((?:CY|FY)\))?\s*(\d{4})", title)
    if m:
        year = m[1]
    label = None
    for pat, name in _PROGRAMS:
        pm = re.search(pat, title, re.I)
        if pm:
            label = name.format(*pm.groups())
            break
    if label and not label.startswith("CY"):
        if year is None and k in ("final", "proposed"):  # these rules come out the year before the year they set
            pub = parse_date(doc.get("publication_date"))
            year = str(pub.year + 1) if pub else None
        if year:
            label = f"{'FY' if label == 'IPPS' else 'CY'}{year} {label}"
    if not label:
        label = _PREFIX.sub("", title).split(";")[0].strip()
        if len(label) > 110:
            label = label[:110].rsplit(" ", 1)[0] + " …"
    ds = dockets(doc)
    return f"{label} {kind}" + (f" ({ds[0]})" if ds else "")


def dates_quote(doc: dict) -> str | None:
    """The Federal Register's own DATES text, verbatim, trimmed to the sentences that carry dates."""
    text = " ".join((doc.get("dates") or "").split())
    if not text:
        return None
    if len(text) <= 400:
        return text
    sentences = re.split(r"(?<=\.)\s+", text)
    keep = [s for s in sentences if re.search(r"effective|comment|applicab", s, re.I)]
    return " ".join(keep)[:400] or text[:400]


def sanity(published: dt.date | None, effective: dt.date | None, comments: dt.date | None) -> str | None:
    """The API has data errors, so dates must make sense before they go on the timeline."""
    problems = []
    if published and comments and comments <= published:
        problems.append(f"comments close on {long_date(comments)}, before publication on {long_date(published)}")
    if published and effective and effective < published:
        problems.append(f"the effective date {long_date(effective)} comes before publication on "
                        f"{long_date(published)}")
    if not problems:
        return None
    return "The Federal Register lists " + " and ".join(problems) + ". A person checks the dates in the document."


def fr_candidate(doc: dict) -> Candidate | None:
    title = doc.get("title") or ""
    blob = f"{title} {doc.get('abstract') or ''}"
    if _OUT_OF_SCOPE.search(title) or not _RELEVANT.search(blob):
        return None
    affects, modules = classify(title, doc.get("abstract"))
    published = parse_date(doc.get("publication_date"))
    effective = parse_date(doc.get("effective_on"))
    comments = parse_date(doc.get("comments_close_on"))
    note = sanity(published, effective, comments)
    number = str(doc["document_number"])
    return Candidate(
        item_id=f"fr-{number.lower()}", title=short_title(doc), kind=kind_for(doc), published_on=published,
        effective_on=effective, comment_close_on=comments, url=doc.get("html_url"), affects=affects,
        modules=modules, summary=first_sentences(doc.get("abstract")), quote=dates_quote(doc),
        lifecycle_id=lifecycle_for(doc), status="needs_review" if note else None, note=note,
        impact={"calc": "module_scope", "params": {}},
        fields={"document_number": number, "fr_title": " ".join(title.split()), "dockets": dockets(doc),
                "cfr_references": doc.get("cfr_references") or [], "action": doc.get("action"),
                "rins": doc.get("regulation_id_numbers") or []})


@parser("federal_register")
def federal_register(ctx: Ctx) -> ParseResult:
    cfg = ctx.source.config
    since = ctx.today - dt.timedelta(days=int(cfg.get("lookback_days", 400)))
    params = [("conditions[agencies][]", CMS), ("conditions[type][]", "RULE"), ("conditions[type][]", "PRORULE"),
              ("conditions[term]", " | ".join(cfg["terms"])), ("conditions[publication_date][gte]", since.isoformat()),
              ("per_page", "100"), ("order", "newest")] + [("fields[]", f) for f in FR_FIELDS]
    url = f"{ctx.source.url}?{urlencode(params)}"
    docs, raws = [], []
    for _ in range(10):
        r = ctx.get(url)
        raws.append(r.content)
        data = r.json()
        docs += data.get("results") or []
        url = data.get("next_page_url")
        if not url:
            break
    return parse_documents(docs, b"\n".join(raws))


def parse_documents(docs: list[dict], raw: bytes = b"") -> ParseResult:
    keep = [{k: d.get(k) for k in FR_FIELDS} for d in sorted(docs, key=lambda d: str(d.get("document_number")))]
    items = [c for d in docs if (c := fr_candidate(d))]
    state = {"documents": {str(d["document_number"]): [d.get("publication_date"), d.get("effective_on"),
                                                         d.get("comments_close_on")] for d in docs}}
    return ParseResult(raw=raw, normalized=canonical_json(keep), items=items, state=state,
                       content_type="application/json")


@parser("public_inspection")
def public_inspection(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    return parse_public_inspection(r.json(), r.content)


def parse_public_inspection(data: dict, raw: bytes = b"") -> ParseResult:
    docs = [d for d in data.get("results") or []
            if any((a.get("slug") == CMS) for a in d.get("agencies") or [])]
    keep = [{k: d.get(k) for k in ("document_number", "type", "title", "publication_date", "filed_at",
                                   "docket_numbers", "filing_type", "html_url")} for d in docs]
    items = []
    for d in docs:
        t = (d.get("type") or "").lower()
        if t not in ("rule", "proposed rule"):
            continue
        title = " ".join((d.get("title") or "").split())
        if _OUT_OF_SCOPE.search(title) or not _RELEVANT.search(title):
            continue
        doc = {"document_number": d["document_number"], "title": title, "type": d.get("type"),
               "docket_ids": d.get("docket_numbers") or [], "action": ""}
        affects, modules = classify(title)
        filed = parse_date(d.get("filed_at"))
        pub = parse_date(d.get("publication_date"))
        items.append(Candidate(
            item_id=f"fr-{str(d['document_number']).lower()}", title=short_title(doc), kind=kind_for(doc),
            published_on=pub, url=d.get("html_url"), affects=affects, modules=modules,
            summary=f"Filed for public inspection on {long_date(filed)}; publication is scheduled for "
                    f"{long_date(pub)}. Dates come from the published document.",
            lifecycle_id=lifecycle_for(doc), impact={"calc": "module_scope", "params": {}},
            fields={"document_number": d["document_number"], "fr_title": title, "filed_at": d.get("filed_at"),
                    "public_inspection": True}))
    keep.sort(key=lambda d: str(d["document_number"]))
    return ParseResult(raw=raw, normalized=canonical_json(keep), items=items,
                       state={"documents": sorted(d["document_number"] for d in keep)},
                       content_type="application/json")


@parser("ecfr_versions")
def ecfr_versions(ctx: Ctx) -> ParseResult:
    cfg = ctx.source.config
    payloads, raws = {}, []
    for section in cfg["sections"]:
        url = f"{ctx.source.url}?{urlencode({'part': cfg['part'], 'section': section})}"
        r = ctx.get(url, headers={"Accept": "application/json"})
        raws.append(r.content)
        payloads[section] = r.json()
    return parse_ecfr(payloads, ctx.prev, ctx, b"\n".join(raws))


def parse_ecfr(payloads: dict[str, dict], prev: dict, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    state: dict[str, list] = {}
    items = []
    for section, data in payloads.items():
        versions = sorted({(v.get("date"), v.get("amendment_date"), bool(v.get("substantive")),
                            bool(v.get("removed")), " ".join((v.get("name") or "").split()))
                           for v in data.get("content_versions") or []})
        state[section] = [list(v) for v in versions]
        seen = {tuple(v[:2]) for v in (prev.get("versions", {}).get(section) or [])}
        first = not prev
        for date_s, amended, substantive, removed, name in versions:
            d = parse_date(date_s)
            if (date_s, amended) in seen or not substantive or d is None:
                continue
            if first and not (ctx and ctx.fresh(d)) and not (ctx and d > ctx.today):
                continue
            label = name.split("Condition of participation:")[-1].strip(" .") if name else section
            affects, modules = classify(label, f"42 CFR {section} conditions of participation")
            items.append(Candidate(
                item_id=f"ecfr-{section.replace('.', '-')}-{date_s}", kind="final",
                title=f"42 CFR {section} amended ({label.lower()})" if label else f"42 CFR {section} amended",
                published_on=parse_date(amended) or d, effective_on=d,
                url=f"https://www.ecfr.gov/on/{date_s}/title-42/section-{section}", affects=affects,
                modules=modules, lifecycle_id=f"cfr-42-{section.replace('.', '-')}",
                summary=("The eCFR lists a new version of the section"
                         + (", which removes it." if removed else ".")),
                impact={"calc": "module_scope", "params": {}}))
    return ParseResult(raw=raw, normalized=canonical_json(state), items=items, state={"versions": state},
                       content_type="application/json")
