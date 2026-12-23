"""Feeds and JSON indexes: RSS 2.0, RSS 1.0 and Atom; the NC Medicaid blog list; Blue Cross NC's query-index.json;
Cigna's WordPress posts API (whose `modified` field shows silent edits)."""
from __future__ import annotations

import datetime as dt
import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit

from ..classify import classify_for
from ..dates import long_date, parse_date
from ..normalize import canonical_json, extract_html
from . import (Candidate, Ctx, ParseResult, first_sentences, item_id, other_state_title, parser, relevant, short_hash,
               slugify, url_slug)

_NCM_BLOG = re.compile(r"/blog/(\d{4})/(\d{2})/(\d{2})/([^/?#]+)")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: ET.Element, *names: str) -> ET.Element | None:
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _text(el: ET.Element, *names: str) -> str | None:
    c = _child(el, *names)
    return " ".join((c.text or "").split()) if c is not None and c.text else None


def parse_feed(content: bytes) -> list[dict]:
    """Entries of an RSS 2.0, RSS 1.0 (RDF) or Atom feed: title, link, published, guid, summary."""
    root = ET.fromstring(content)
    kind = _local(root.tag)
    if kind == "rss":
        channel = _child(root, "channel")
        nodes = [e for e in (channel if channel is not None else []) if _local(e.tag) == "item"]
    elif kind == "RDF":
        nodes = [e for e in root if _local(e.tag) == "item"]
    else:
        nodes = [e for e in root if _local(e.tag) == "entry"]
    out = []
    for n in nodes:
        link = _text(n, "link")
        if not link:
            for c in n:
                if _local(c.tag) == "link" and c.get("href") and c.get("rel", "alternate") == "alternate":
                    link = c.get("href")
                    break
        about = n.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")
        desc = _child(n, "description", "summary", "content", "encoded")
        summary_html = (desc.text or "") if desc is not None else ""
        out.append({"title": " ".join(html.unescape(_text(n, "title") or "").split()), "link": link or about,
                    "published": _text(n, "pubDate", "date", "published", "updated", "issued"),
                    "guid": _text(n, "guid", "id") or about or link,
                    "summary": extract_html(f"<body>{summary_html}</body>").text if summary_html else None})
    return out


# Last path segments that name a view of a page, not the page: a journal's .../article/<id>/fulltext.
_VIEW_SEGMENTS = {"fulltext", "abstract", "full", "pdf", "epdf", "html", "index", "view", "summary"}


def entry_id(prefix: str, link: str) -> str:
    """NC Medicaid posts get 'ncm-YYYYMMDD-slug' wherever they're found; other feeds use the URL's last segment, or
    the one before it when the last only names a view (a journal article's .../<id>/fulltext)."""
    m = _NCM_BLOG.search(urlsplit(link).path)
    if "medicaid.ncdhhs.gov" in link and m:
        return f"ncm-{m[1]}{m[2]}{m[3]}-{slugify(m[4], 48)}"
    slug = url_slug(link) if link else ""
    if slug.lower() in _VIEW_SEGMENTS:
        parts = [x for x in urlsplit(link).path.split("/") if x]
        slug = parts[-2] if len(parts) >= 2 else slug
    return item_id(prefix, slug) if slug and slug != "home" else f"{prefix}-{short_hash(link or '')}"


def _legacy_id(prefix: str, link: str) -> str | None:
    """The id an entry had before view segments were skipped, when it differs: its state then sat under that id."""
    slug = url_slug(link) if link else ""
    return item_id(prefix, slug) if slug.lower() in _VIEW_SEGMENTS else None


def feed_candidates(ctx: Ctx, entries: list[dict], cfg: dict) -> tuple[list[Candidate], dict, int]:
    prev = ctx.prev.get("entries") or {}
    prefix = cfg.get("id_prefix") or ctx.source.source_id
    publisher = cfg.get("publisher") or ctx.source.name
    filtered = cfg.get("relevance", ctx.source.family in ("payers", "state"))
    state, items, skipped = {}, [], 0
    baseline = cfg.get("baseline_items", True)
    for e in entries:
        if not e["link"]:
            continue
        iid = entry_id(prefix, e["link"])
        d = parse_date(e["published"])
        state[iid] = [e["title"], d.isoformat() if d else None]
        old = prev.get(iid)
        if old == state[iid]:
            continue
        # an entry whose id was the shared view segment's ran before under that id: it starts from a baseline too
        renamed = old is None and _legacy_id(prefix, e["link"]) in prev
        if old is None and (ctx.first_run or renamed) and not (baseline and ctx.fresh(d)):
            continue
        if filtered and not relevant(e["title"], e["summary"]):
            skipped += 1
            continue
        affects, modules = classify_for(ctx.source.family, e["title"], e["summary"])
        # a journal's abstract is the authors' text: the item keeps the facts (who published it, and when)
        summary = first_sentences(e["summary"]) if cfg.get("abstracts", True) else \
            f"{publisher} published this article{f' on {long_date(d)}' if d else ''}."
        items.append(Candidate(
            item_id=iid, title=e["title"] or publisher, kind=cfg.get("kind", "bulletin"),
            published_on=d or ctx.today, url=e["link"], affects=affects, modules=modules,
            summary=summary, needs_reading=ctx.source.llm_allowed,
            impact={"calc": "module_scope", "params": {}}, fields={"guid": e["guid"]}))
    return items, state, skipped


def _skipped_note(n: int) -> list[str]:
    return [f"{n} new entries didn't touch coding, billing, policy or quality and were left off the timeline."] if n else []


@parser("rss")
def rss(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    if r.not_modified:
        return ParseResult(not_modified=True, http_status=304)
    return parse_rss(ctx, r.content)


def parse_rss(ctx: Ctx, content: bytes) -> ParseResult:
    entries = parse_feed(content)
    items, state, skipped = feed_candidates(ctx, entries, ctx.source.config)
    normalized = "\n".join(sorted(f"{e['link']}\t{e['title']}\t{e['published'] or ''}" for e in entries))
    return ParseResult(raw=content, normalized=normalized, items=items, state={"entries": state},
                       content_type="application/rss+xml", notes=_skipped_note(skipped))


# --- NC Medicaid blog list --------------------------------------------------------------------------------------------
_BLOG_LINK = re.compile(r'href="(?P<href>/blog/\d{4}/\d{2}/\d{2}/[^"?#]+)"[^>]*?title="(?P<title>[^"]*)"', re.I)


@parser("ncm_blog")
def ncm_blog(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    return parse_ncm_blog(ctx, r.text, r.content)


def parse_ncm_blog(ctx: Ctx, page: str, raw: bytes = b"") -> ParseResult:
    seen, entries = set(), []
    for m in _BLOG_LINK.finditer(page):
        link = urljoin("https://medicaid.ncdhhs.gov/", m["href"])
        if link in seen:
            continue
        seen.add(link)
        y, mo, d = _NCM_BLOG.search(m["href"]).groups()[:3]
        entries.append({"title": " ".join(html.unescape(m["title"]).split()), "link": link, "published": f"{y}-{mo}-{d}",
                        "guid": link, "summary": None})
    items, state, skipped = feed_candidates(ctx, entries, {"publisher": "NC Medicaid", "kind": "bulletin"})
    normalized = "\n".join(sorted(f"{e['link']}\t{e['title']}" for e in entries))
    return ParseResult(raw=raw, normalized=normalized, items=items, state={"entries": state},
                       content_type="text/html", notes=_skipped_note(skipped))


# --- Blue Cross NC ------------------------------------------------------------------------------------------------------
_EFFECTIVE_LEAD = re.compile(r"(?:^|:\s)Effective\s+([A-Z][a-z]+\.?\s+\d{1,2},\s+\d{4})")
_NEWS_YEAR = re.compile(r"/provider-news/(20\d\d)/")


@parser("bcbsnc_index")
def bcbsnc_index(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    if r.not_modified:
        return ParseResult(not_modified=True, http_status=304)
    return parse_bcbsnc(ctx, r.json(), r.content)


def bcbsnc_id(path: str) -> str:
    return item_id("bcbsnc", url_slug(path), limit=72)


def parse_bcbsnc(ctx: Ctx, data: dict, raw: bytes = b"") -> ParseResult:
    rows = data.get("data") if isinstance(data, dict) else data
    prefix = ctx.source.config.get("prefix", "/providers/provider-news/")
    prev = ctx.prev.get("paths") or {}
    state, items, keep, skipped = {}, [], [], 0
    for row in rows or []:
        path = row.get("path") or ""
        ym = _NEWS_YEAR.search(path)
        if not path.startswith(prefix) or not ym or int(ym[1]) < ctx.today.year - 1:
            continue
        desc = " ".join((row.get("description") or "").split())
        changed = parse_date(row.get("lastModified")) or parse_date(row.get("date"))
        state[path] = [row.get("title"), desc, row.get("lastModified")]
        keep.append({"path": path, "title": row.get("title"), "description": desc,
                     "lastModified": row.get("lastModified")})
        old = prev.get(path)
        if old is not None and old[:2] == state[path][:2]:
            continue
        if old is None and ctx.first_run and not ctx.fresh(changed):
            continue
        em = _EFFECTIVE_LEAD.search(desc)
        title = " ".join((row.get("title") or "").split())
        if not relevant(title, desc):
            skipped += 1
            continue
        affects, modules = classify_for("payers", title, desc)
        items.append(Candidate(
            item_id=bcbsnc_id(path), title=title, kind="bulletin",
            published_on=(parse_date(old[2]) if old else None) or changed or ctx.today,
            effective_on=parse_date(em[1]) if em else None, url=f"https://www.bcbsnc.com{path}",
            affects=affects, modules=modules, summary=first_sentences(desc), quote=desc[:300] if em else None,
            needs_reading=ctx.source.llm_allowed, revised=old is not None,
            impact={"calc": "module_scope", "params": {}}, fields={"path": path}))
    keep.sort(key=lambda r: r["path"])
    return ParseResult(raw=raw, normalized=canonical_json(keep), items=items, state={"paths": state},
                       content_type="application/json", notes=_skipped_note(skipped))


# --- Cigna (WordPress) --------------------------------------------------------------------------------------------------
@parser("wordpress")
def wordpress(ctx: Ctx) -> ParseResult:
    r = ctx.get()
    if r.not_modified:
        return ParseResult(not_modified=True, http_status=304)
    return parse_wordpress(ctx, r.json(), r.content)


def parse_wordpress(ctx: Ctx, posts: list[dict], raw: bytes = b"") -> ParseResult:
    prev = ctx.prev.get("posts") or {}
    state, items, skipped = {}, [], 0
    for p in posts:
        pid = str(p.get("id"))
        title = html.unescape(" ".join(((p.get("title") or {}).get("rendered") or "").split()))
        link = p.get("link") or ""
        published = parse_date(p.get("date"))
        modified = p.get("modified")
        state[pid] = [title, p.get("date"), modified]
        old = prev.get(pid)
        if old == state[pid]:
            continue
        if other_state_title(title) and not title.lower().startswith("north carolina"):
            continue
        if old is None and ctx.first_run and not ctx.fresh(published):
            continue
        if not relevant(title):
            skipped += 1
            continue
        affects, modules = classify_for("payers", title)
        items.append(Candidate(
            item_id=item_id(f"cigna-{pid}", url_slug(link), limit=72) if link else f"cigna-{pid}", title=title,
            kind="bulletin",
            published_on=published or ctx.today, url=link, affects=affects, modules=modules,
            summary=(f"Cigna edited this post on {long_date(parse_date(modified))}." if old else None),
            needs_reading=ctx.source.llm_allowed, revised=old is not None,
            impact={"calc": "module_scope", "params": {}}, fields={"post_id": pid, "modified": modified}))
    normalized = canonical_json(sorted(([k] + v for k, v in state.items()), key=lambda r: r[0]))
    return ParseResult(raw=raw, normalized=normalized, items=items, state={"posts": state},
                       content_type="application/json", notes=_skipped_note(skipped))
