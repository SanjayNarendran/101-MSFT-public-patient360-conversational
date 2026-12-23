"""Pages and small APIs: any page by normalized hash (with the added lines kept for the reader), CDC pages by DC.date,
Joint Commission manual releases, Coding Clinic release announcements, CMS Provider Data Catalog datasets, the FHIR
package registry, VSAC releases and PubMed."""
from __future__ import annotations

import datetime as dt
import difflib
import html
import re
from urllib.parse import urlencode

from ..dates import MONTH_RE, long_date, parse_date
from ..normalize import canonical_json, extract_html, sha256
from . import Candidate, Ctx, ParseResult, first_sentences, parser


def added_lines(old: str | None, new: str, limit: int = 6000) -> tuple[str, int, int]:
    """The lines added since the last snapshot (with one line of context), and counts of added and removed lines."""
    if not old:
        return new[:limit], new.count("\n") + 1, 0
    a, b = old.split("\n"), new.split("\n")
    out, added, removed = [], 0, 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
            out += b[max(j1 - 1, 0):j2]
    return "\n".join(dict.fromkeys(out))[:limit], added, removed


def page_date(ex) -> dt.date | None:
    for key in ("DC.date", "cdc:last_updated", "article:modified_time", "dcterms.modified", "last-modified"):
        if ex.meta.get(key):
            d = parse_date(ex.meta[key])
            if d:
                return d
    return parse_date(ex.page_modified) if ex.page_modified else None


@parser("page")
def page(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    if r.not_modified:
        return ParseResult(not_modified=True, http_status=304)
    return parse_page(ctx, r.text, r.url, r.content)


def parse_page(ctx: Ctx, page_html: str, url: str, raw: bytes = b"") -> ParseResult:
    cfg = ctx.source.config
    ex = extract_html(page_html, url)
    if cfg.get("hash_raw"):  # a JavaScript app: the bundle names change when the content does
        normalized = "\n".join(sorted(set(re.findall(r'(?:src|href)="([^"]+\.(?:js|css))"', page_html))))
    else:
        normalized = ex.text
    digest = sha256(normalized)
    items = []
    if not ctx.first_run and ctx.prev.get("sha") and ctx.prev["sha"] != digest:
        text, added, removed = added_lines(getattr(ctx, "prev_text", None), normalized)
        d = page_date(ex)
        published = d if d and d >= (parse_date(ctx.prev.get("_checked")) or d) else ctx.today
        items.append(Candidate(
            item_id=f"{ctx.source.source_id}-{ctx.today:%Y%m%d}", title=f"{cfg.get('title') or ctx.source.name} changed",
            kind=cfg.get("kind", "bulletin"), published_on=published, url=url,
            summary=f"{added} lines added and {removed} removed since the previous check."
                    + ("" if ctx.source.llm_allowed else " A person reads the change at the source."),
            needs_reading=ctx.source.llm_allowed, read_text=text if not cfg.get("hash_raw") else None,
            impact={"calc": "module_scope", "params": {}}))
    pd = page_date(ex)
    state = {"sha": digest, "_checked": ctx.today.isoformat(), "page_date": pd.isoformat() if pd else None}
    return ParseResult(raw=raw, normalized=normalized, items=items, state=state, content_type="text/html")


@parser("cdc_dc_date")
def cdc_dc_date(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    return parse_cdc(ctx, r.text, r.url, r.content)


def parse_cdc(ctx: Ctx, page_html: str, url: str, raw: bytes = b"") -> ParseResult:
    """CDC pages carry a DC.date meta tag that moves when the page does; the code table's text is hashed too."""
    ex = extract_html(page_html, url)
    dc = parse_date(ex.meta.get("DC.date"))
    digest = sha256(ex.text)
    items = []
    prev_dc = ctx.prev.get("dc_date")
    if dc and dc.isoformat() != prev_dc and (not ctx.first_run or ctx.fresh(dc)):
        text_changed = bool(ctx.prev.get("sha")) and ctx.prev["sha"] != digest
        read, added, removed = added_lines(getattr(ctx, "prev_text", None), ex.text)
        title = ctx.source.config.get("title") or "CDC severe maternal morbidity code list"
        items.append(Candidate(
            item_id=f"{ctx.source.source_id}-{dc.isoformat()}", title=f"{title} updated", kind="guidance",
            published_on=dc, url=url, affects=["Q", "F"], modules=["quality", "births"],
            summary=(f"CDC dated the page {long_date(dc)}"
                     + (f"; {added} lines were added and {removed} removed." if text_changed else ".")),
            needs_reading=ctx.source.llm_allowed, read_text=read if text_changed else None,
            impact={"calc": "module_scope", "params": {}}, fields={"dc_date": ex.meta.get("DC.date")}))
    return ParseResult(raw=raw, normalized=ex.text, items=items,
                       state={"dc_date": dc.isoformat() if dc else None, "sha": digest}, content_type="text/html")


# --- Joint Commission ---------------------------------------------------------------------------------------------------
TJC_RELEASE = re.compile(r"\b(TJC(\d{4})([AB])(\d?))\b")
TJC_POSTED = re.compile(r"Posted:\s*(\d{1,2}/\d{1,2}/\d{4})")


@parser("tjc_releases")
def tjc_releases(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    releases = sorted(set(m[0] for m in TJC_RELEASE.findall(r.text)))
    prev = ctx.prev.get("releases") or {}
    posted: dict[str, str | None] = {}
    raws = [r.content]
    for rel in releases:
        if rel in prev:
            posted[rel] = prev[rel]
            continue
        if rel in r.url:
            m = TJC_POSTED.search(r.text)
        else:
            sub = ctx.get(f"https://manual.jointcommission.org/releases/{rel}/ReleaseNotes.html", conditional=False,
                          allow=(404,))
            raws.append(sub.content)
            m = TJC_POSTED.search(sub.text) if sub.status == 200 else None
        posted[rel] = parse_date(m[1]).isoformat() if m else None
    return tjc_items(ctx, posted, b"\n".join(raws))


def tjc_items(ctx: Ctx, posted: dict[str, str | None], raw: bytes = b"") -> ParseResult:
    prev = ctx.prev.get("releases") or {}
    items = []
    for rel, p in sorted(posted.items()):
        if rel in prev:
            continue
        d = parse_date(p)
        if ctx.first_run and not ctx.fresh(d):
            continue
        m = TJC_RELEASE.match(rel)
        year, letter = int(m[2]), m[3]
        eff = dt.date(year, 1 if letter == "A" else 7, 1)
        version = rel[3:]
        items.append(Candidate(
            item_id=f"tjc-{rel.lower()}", title=f"Joint Commission specifications manual {version}", kind="final",
            published_on=d or ctx.today, effective_on=eff,
            url=f"https://manual.jointcommission.org/releases/{rel}/ReleaseNotes.html", affects=["Q", "F"],
            modules=["quality", "births"], lifecycle_id=f"tjc-{year}{letter.lower()}",
            summary=f"Version {version} applies to discharges from {long_date(eff)}"
                    + (f"; the release notes were posted {long_date(d)}." if d else "."),
            impact={"calc": "module_scope", "params": {}}))
    normalized = "\n".join(f"{k}\t{v}" for k, v in sorted(posted.items()))
    return ParseResult(raw=raw, normalized=normalized, items=items, state={"releases": posted},
                       content_type="text/html")


# --- Coding Clinic ------------------------------------------------------------------------------------------------------
CC_RELEASE = re.compile(
    rf"The (?P<q>First|Second|Third|Fourth) Quarter (?P<y>\d{{4}}) (?:newsletter|issue) (?:of|for) (?:the )?"
    rf"(?:AHA )?Coding Clinic for (?P<ed>ICD-10-CM(?: and |/)ICD-10-PCS|HCPCS)(?: newsletter)? "
    rf"(?P<verb>was released|will be published|is now available|is available)(?: on)?"
    rf"(?:\s+(?P<date>{MONTH_RE}\.? \d{{1,2}}(?:, \d{{4}})?))?", re.I)
QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4}


@parser("coding_clinic")
def coding_clinic(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    ex = extract_html(r.text, r.url)
    return parse_coding_clinic(ctx, ex.text, r.content)


def coding_clinic_releases(text: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    flat = " ".join(text.split())
    for m in CC_RELEASE.finditer(flat):
        q, y = QUARTERS[m["q"].lower()], int(m["y"])
        edition = "hcpcs" if m["ed"].upper() == "HCPCS" else "icd"
        key = f"{edition}-{y}q{q}"
        d = None
        if m["date"]:
            d = parse_date(m["date"] if re.search(r"\d{4}", m["date"]) else f"{m['date']}, {y}")
        cur = out.get(key)
        if cur is None or (d and not cur["date"]):
            out[key] = {"edition": edition, "year": y, "quarter": q, "date": d.isoformat() if d else None,
                        "quote": m[0]}
    return out


def parse_coding_clinic(ctx: Ctx, text: str, raw: bytes = b"") -> ParseResult:
    releases = coding_clinic_releases(text)
    prev = ctx.prev.get("releases") or {}
    items = []
    for key, rel in sorted(releases.items()):
        if key in prev and prev[key].get("date") == rel["date"]:
            continue
        d = parse_date(rel["date"])
        if ctx.first_run and not ctx.fresh(d):
            continue
        edition = "HCPCS" if rel["edition"] == "hcpcs" else "ICD-10-CM and ICD-10-PCS"
        qname = ["first", "second", "third", "fourth"][rel["quarter"] - 1]
        items.append(Candidate(
            item_id=f"coding-clinic-{key}", title=f"Coding Clinic for {edition}, {qname} quarter {rel['year']}",
            kind="guidance", published_on=d or ctx.today, url=ctx.source.url, affects=["F", "P", "C"],
            modules=["inpatient", "outpatient", "profee"], lifecycle_id=f"coding-clinic-{rel['year']}q{rel['quarter']}",
            summary="AHA announced the release on its Coding Clinic site; the issue itself is paid content.",
            quote=rel["quote"], impact=None))
    return ParseResult(raw=raw, normalized=canonical_json(releases), items=items, state={"releases": releases},
                       content_type="text/html")


# --- CMS Provider Data Catalog ------------------------------------------------------------------------------------------
@parser("pdc")
def pdc(ctx: Ctx) -> ParseResult:
    datasets = ctx.source.config["datasets"]
    found, raws = {}, []
    for ident in datasets:
        r = ctx.get(f"{ctx.source.url}/{ident}", conditional=False)
        raws.append(r.content)
        found[ident] = r.json()
    return parse_pdc(ctx, found, b"\n".join(raws))


def parse_pdc(ctx: Ctx, found: dict[str, dict], raw: bytes = b"") -> ParseResult:
    labels = ctx.source.config["datasets"]
    prev = ctx.prev.get("datasets") or {}
    state, items = {}, []
    for ident, meta in found.items():
        modified, released = meta.get("modified"), meta.get("released")
        state[ident] = {"modified": modified, "released": released, "title": meta.get("title")}
        if prev.get(ident, {}).get("modified") == modified:
            continue
        d = parse_date(modified)
        if ctx.first_run and not ctx.fresh(d):
            continue
        label = labels.get(ident) or meta.get("title") or ident
        items.append(Candidate(
            item_id=f"pdc-{ident}-{modified}", title=f"{label} data refreshed on Care Compare", kind="bulletin",
            published_on=d or ctx.today, url=meta.get("landingPage") or f"https://data.cms.gov/provider-data/dataset/{ident}",
            affects=["Q"], modules=["quality"] + (["births"] if "aternal" in label else []),
            lifecycle_id=f"pdc-{ident}",
            summary=f"The catalog lists the dataset as modified {long_date(d)}"
                    + (f" and released {long_date(parse_date(released))}." if released else "."),
            impact=None, fields={"modified": modified, "released": released}))
    return ParseResult(raw=raw, normalized=canonical_json(state), items=items, state={"datasets": state},
                       content_type="application/json")


# --- FHIR package registry ----------------------------------------------------------------------------------------------
@parser("fhir_package")
def fhir_package(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    return parse_fhir_package(ctx, r.json(), r.content)


def parse_fhir_package(ctx: Ctx, data: dict, raw: bytes = b"") -> ParseResult:
    versions = {v: (meta or {}).get("date") for v, meta in (data.get("versions") or {}).items()}
    prev = ctx.prev.get("versions") or {}
    name = data.get("name") or ctx.source.source_id
    items = []
    for v, date_s in sorted(versions.items()):
        if v in prev:
            continue
        d = parse_date(date_s)
        if ctx.first_run and not ctx.fresh(d):
            continue
        items.append(Candidate(
            item_id=f"{ctx.source.source_id}-{v.lower().replace('.', '-')}", kind="proposed" if "ballot" in v else "final",
            title=f"HL7 birth and fetal death reporting guide {v}", published_on=d or ctx.today,
            url=f"https://packages2.fhir.org/packages/{name}/{v}", affects=["V"], modules=["births", "crossrecord"],
            lifecycle_id=name, summary=f"The FHIR package registry lists version {v}, dated {long_date(d)}.",
            impact=None))
    state = {"versions": versions, "latest": (data.get("dist-tags") or {}).get("latest")}
    return ParseResult(raw=raw, normalized=canonical_json(state), items=items, state=state,
                       content_type="application/json")


# --- VSAC ---------------------------------------------------------------------------------------------------------------
@parser("vsac")
def vsac(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    data = r.json()
    releases = {str(x.get("id")): {"name": x.get("name"), "date": str(x.get("releaseDate") or "")}
                for x in data.get("release") or []}
    prev = ctx.prev.get("releases") or {}
    items = []
    for rid, rel in sorted(releases.items()):
        if rid in prev:
            continue
        ds = rel["date"]
        d = parse_date(f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}") if len(ds) == 8 else None
        if ctx.first_run and not ctx.fresh(d):
            continue
        items.append(Candidate(
            item_id=f"vsac-{rid}", title=f"VSAC release, {rel['name']}", kind="final", published_on=d or ctx.today,
            url=ctx.source.url, affects=["Q"], modules=["quality"], lifecycle_id="vsac-ecqm",
            summary="VSAC published a new eCQM value set release; the value set content needs a UMLS licence.",
            impact=None))
    return ParseResult(raw=r.content, normalized=canonical_json(releases), items=items, state={"releases": releases},
                       content_type="application/json")


# --- PubMed -------------------------------------------------------------------------------------------------------------
@parser("pubmed")
def pubmed(ctx: Ctx) -> ParseResult:
    term = ctx.source.config["term"]
    r = ctx.get(f"{ctx.source.url}?{urlencode({'db': 'pubmed', 'term': term, 'retmode': 'json', 'retmax': 60, 'sort': 'pub_date'})}")
    ids = (r.json().get("esearchresult") or {}).get("idlist") or []
    prev = set(ctx.prev.get("ids") or [])
    new = [i for i in ids if i not in prev]
    summaries = {}
    if new:
        s = ctx.get(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?"
                    f"{urlencode({'db': 'pubmed', 'id': ','.join(new[:60]), 'retmode': 'json'})}")
        res = s.json().get("result") or {}
        summaries = {i: res.get(i) or {} for i in new}
    items = []
    for i in new:
        meta = summaries.get(i) or {}
        d = parse_date(meta.get("sortpubdate")) or parse_date(meta.get("pubdate"))
        if ctx.first_run and not ctx.fresh(d):
            continue
        title = html.unescape(" ".join((meta.get("title") or f"PubMed {i}").split())).rstrip(".")
        items.append(Candidate(
            item_id=f"pubmed-{i}", title=title, kind="guidance", published_on=d or ctx.today,
            url=f"https://pubmed.ncbi.nlm.nih.gov/{i}/", affects=["C"], modules=["births"],
            summary=first_sentences(f"{meta.get('source') or ''} {meta.get('pubdate') or ''}".strip()) or None,
            needs_reading=ctx.source.llm_allowed, impact=None))
    return ParseResult(raw=r.content, normalized="\n".join(sorted(ids)), items=items, state={"ids": sorted(ids)},
                       content_type="application/json")


@parser("none")
def none(ctx: Ctx) -> ParseResult:
    raise RuntimeError(f"{ctx.source.name} is followed by email and is never fetched")
