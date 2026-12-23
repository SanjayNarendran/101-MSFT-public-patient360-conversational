"""Sitemaps: read every page of URLs, keep the ones a source cares about, and compare each URL's lastmod with the
previous check. A new URL or a new lastmod becomes an item; on a source's first check only recent ones do.
"""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from ..classify import classify_for
from ..dates import long_date, parse_date
from ..classify import classify
from . import (Candidate, Ctx, ParseResult, humanize, item_id, other_state_slug, parser, relevant, short_hash, slugify,
               url_slug)

MAX_ITEMS = 40   # a site that regenerates every lastmod at once doesn't flood the timeline
BASELINE_DAYS = 14   # on a sitemap's first check, pages changed this recently become items


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_sitemap_xml(content: bytes) -> tuple[str, list[tuple[str, str | None]]]:
    """('index', [(sitemap url, lastmod)]) or ('urlset', [(page url, lastmod)])."""
    root = ET.fromstring(content.lstrip(b"\xef\xbb\xbf \t\r\n"))   # some sites send blank lines before <?xml
    kind = "index" if _local(root.tag) == "sitemapindex" else "urlset"
    out = []
    for el in root:
        loc = lastmod = None
        for child in el:
            name = _local(child.tag)
            if name == "loc":
                loc = (child.text or "").strip()
            elif name == "lastmod":
                lastmod = (child.text or "").strip() or None
        if loc:
            out.append((loc, lastmod))
    return kind, out


def read_sitemap(ctx: Ctx, url: str | None = None, sub_filter: list[str] | None = None,
                 max_pages: int = 150) -> tuple[list[tuple[str, str | None]], bytes, bool]:
    """All (url, lastmod) pairs under a sitemap or sitemap index; (entries, raw, not_modified)."""
    r = ctx.get(url)
    if r.not_modified:
        return [], b"", True
    kind, entries = parse_sitemap_xml(r.content)
    raws = [r.content]
    if kind == "urlset":
        return entries, r.content, False
    pages = [loc for loc, _ in entries if not sub_filter or any(re.search(p, loc) for p in sub_filter)]
    out: list[tuple[str, str | None]] = []
    for loc in pages[:max_pages]:
        sub = ctx.get(loc, conditional=False)
        raws.append(sub.content)
        sub_kind, sub_entries = parse_sitemap_xml(sub.content)
        if sub_kind == "urlset":
            out += sub_entries
    return out, b"\n".join(raws), False


def select(entries: list[tuple[str, str | None]], include: list[str], exclude: list[str] | None = None,
           skip_other_states: bool = False) -> dict[str, str | None]:
    inc = [re.compile(p, re.I) for p in include]
    exc = [re.compile(p, re.I) for p in exclude or []]
    out = {}
    for loc, lastmod in entries:
        if inc and not any(p.search(loc) for p in inc):
            continue
        if any(p.search(loc) for p in exc):
            continue
        if skip_other_states and other_state_slug(url_slug(loc)):
            continue
        out[loc] = lastmod
    return out


def diff_urls(ctx: Ctx | None, current: dict[str, str | None], prev: dict[str, list],
              ignore_lastmod: bool = False) -> list[tuple[str, str, str, bool]]:
    """(url, lastmod, base id, is_new) for URLs that are new or carry a new lastmod (only new URLs when the site's
    lastmod values are its generation time)."""
    changes = []
    for loc, lastmod in current.items():
        old = prev.get(loc)
        if old is None:
            changes.append((loc, "" if ignore_lastmod else lastmod or "", "", True))
        elif lastmod and old[0] != lastmod and not ignore_lastmod:
            changes.append((loc, lastmod, old[1], False))
    return changes


_PART = re.compile(r"-(ch(?:apter)?-?\d+|introduction|acronyms|table-(?:of-)?contents|appendix-?[a-z0-9]*|part-?\d+|"
                   r"f\d+|section-?\d+)$", re.I)


def group_key(loc: str) -> str:
    """Chapters and parts of one document share a key ('...-policy-manual-ch3.pdf' -> '...-policy-manual');
    pages are their own group."""
    path = urlsplit(loc).path
    if "/files/" not in path:
        return loc
    folder, name = path.rsplit("/", 1)
    name = re.sub(r"\.(pdf|zip|xlsx?|docx?|txt|csv)(-\d+)?$", "", name, flags=re.I)
    name = re.sub(r"-full-policy-manual$", "-policy-manual", name)
    while _PART.search(name):
        name = _PART.sub("", name)
    return f"{folder}/{name}"


def merge_groups(candidates: list[Candidate], publisher: str) -> list[Candidate]:
    """One item for the files of one document posted the same day."""
    groups: dict[tuple, list[Candidate]] = {}
    for c in sorted(candidates, key=lambda c: c.url or ""):
        groups.setdefault((group_key(c.url or ""), c.published_on, c.title.endswith("updated")), []).append(c)
    out = []
    for (key, day, _), members in groups.items():
        first = members[0]
        if len(members) > 1:
            names = [m.url.rsplit("/", 1)[-1] for m in members]
            first.title = humanize(key.rsplit("/", 1)[-1]) + (" files updated" if first.title.endswith("updated") else
                                                               " files")
            first.summary = (f"{publisher} posted {len(members)} files of this document dated {long_date(day)}, "
                             f"among them {', '.join(names[:4])}.")
            first.fields = {**first.fields, "files": [m.url for m in members]}
        out.append(first)
    return out


def sitemap_items(ctx: Ctx, current: dict[str, str | None], cfg: dict) -> tuple[list[Candidate], dict, list[str]]:
    prev = ctx.prev.get("urls") or {}
    prefix = cfg.get("prefix") or ctx.source.source_id
    publisher = cfg.get("publisher") or ctx.source.name
    used = {v[1] for v in prev.values()}
    state: dict[str, list] = {}
    for loc, lastmod in current.items():
        if loc in prev:
            state[loc] = [lastmod or prev[loc][0], prev[loc][1]]
    candidates, skipped = [], 0
    blind = bool(cfg.get("ignore_lastmod"))
    for loc, lastmod, base, is_new in diff_urls(ctx, current, prev, blind):
        d = parse_date(lastmod)
        if is_new:
            base = item_id(prefix, url_slug(loc, 2))
            if base in used:
                base = f"{base[:69]}-{short_hash(loc, n=6)}"
            used.add(base)
        state[loc] = [current.get(loc), base]
        if ctx.first_run and (blind or not ctx.fresh(d, cfg.get("baseline_days", BASELINE_DAYS))):
            continue
        label = humanize(url_slug(loc))
        if ctx.source.family in ("payers", "state", "clinical") and not relevant(label):
            skipped += 1
            continue
        kind = cfg.get("kind", "guidance")
        for pat, k in cfg.get("kind_rules") or []:
            if re.search(pat, loc, re.I):
                kind = k
                break
        affects, modules = classify_for(ctx.source.family, loc, label)
        when = long_date(d) if d else "an unstated date"
        candidates.append(Candidate(
            item_id=base if is_new else f"{base}-{d:%Y%m%d}" if d else f"{base}-{ctx.today:%Y%m%d}",
            title=label if is_new else f"{label} page updated", kind=kind,
            published_on=d or ctx.today, url=loc, affects=affects, modules=modules,
            summary=f"{publisher} {'posted' if is_new else 'updated'} this page; the sitemap dates it {when}.",
            needs_reading=ctx.source.llm_allowed, impact={"calc": "module_scope", "params": {}},
            fields={"lastmod": lastmod}))
    notes = [f"{skipped} changed pages didn't touch coding, billing, policy or quality and were left off the "
             f"timeline."] if skipped else []
    candidates = merge_groups(candidates, publisher)
    if len(candidates) > MAX_ITEMS:
        candidates.sort(key=lambda c: c.published_on or dt.date.min, reverse=True)
        notes.append(f"{len(candidates) - MAX_ITEMS} more pages changed in this check; the {MAX_ITEMS} newest "
                     f"became items.")
        candidates = candidates[:MAX_ITEMS]
    return candidates, state, notes


@parser("sitemap")
def sitemap(ctx: Ctx) -> ParseResult:
    cfg = ctx.source.config
    entries, raw, not_modified = read_sitemap(ctx, sub_filter=cfg.get("sitemaps"))
    if not_modified:
        return ParseResult(not_modified=True, http_status=304)
    current = select(entries, cfg.get("include") or [], cfg.get("exclude"), cfg.get("skip_other_states", False))
    items, state, notes = sitemap_items(ctx, current, {**cfg, "prefix": cfg.get("prefix") or _prefix(ctx)})
    normalized = "\n".join(f"{loc}\t{current[loc] or ''}" for loc in sorted(current))
    return ParseResult(raw=raw, normalized=normalized, items=items, state={"urls": state}, notes=notes,
                       content_type="application/xml")


def _prefix(ctx: Ctx) -> str:
    return {"cms-sitemap-rules": "cms-page", "cms-sitemap-codes": "cms-page", "cms-newsroom": "cms-news",
            "ama-sitemap": "ama-page", "uhc-sitemap": "uhc", "smfm-publications": "smfm",
            "awhonn-sitemap": "awhonn", "cdc-sitemap": "cdc-page"}.get(ctx.source.source_id, ctx.source.source_id)


# --- eCQI ---------------------------------------------------------------------------------------------------------------
ECQM_URL = re.compile(r"/ecqm/(?P<setting>[a-z-]+)/(?P<year>\d{4})/cms(?P<num>\d{3,4})v(?P<ver>\d+)\b", re.I)
SETTINGS = {"hosp-inpt": "hospital inpatient", "hosp-outpt": "hospital outpatient", "ec": "eligible clinician"}
MEASURE_NAMES = {"0334": "PC-02 cesarean birth", "1028": "PC-07 severe obstetric complications",
                 "0506": "safe use of opioids", "0871": "hyperglycemia", "0816": "hypoglycemia",
                 "0108": "VTE prophylaxis", "0190": "ICU VTE prophylaxis", "0071": "stroke anticoagulation",
                 "0072": "stroke antithrombotic", "0104": "stroke discharge antithrombotics",
                 "1074": "CT radiation dose", "0986": "malnutrition care score"}


@parser("ecqi_sitemap")
def ecqi_sitemap(ctx: Ctx) -> ParseResult:
    entries, raw, _ = read_sitemap(ctx)
    return parse_ecqi(ctx, entries, raw)


def parse_ecqi(ctx: Ctx, entries: list[tuple[str, str | None]], raw: bytes = b"") -> ParseResult:
    settings = ctx.source.config.get("settings") or list(SETTINGS)
    prev = ctx.prev.get("urls") or {}
    current, items = {}, []
    for loc, lastmod in entries:
        m = ECQM_URL.search(loc)
        if not m or m["setting"] not in settings or int(m["year"]) < ctx.today.year:
            continue
        current[loc] = lastmod
        d = parse_date(lastmod)
        num = m["num"].zfill(4)
        base = f"ecqi-{m['setting']}-{m['year']}-cms{num}v{m['ver']}"
        old = prev.get(loc)
        if old is not None and old[0] == lastmod:
            continue
        if ctx.first_run and not ctx.fresh(d):
            continue
        name = MEASURE_NAMES.get(num)
        label = f"eCQM CMS{num}v{m['ver']}" + (f" ({name})" if name else "")
        modules = ["quality"] + (["births"] if num in ("0334", "1028") else [])
        is_new = old is None
        items.append(Candidate(
            item_id=base if is_new else f"{base}-u{d:%Y%m%d}" if d else f"{base}-u{ctx.today:%Y%m%d}",
            kind="final" if is_new else "correction",
            title=f"{label} for {m['year']} reporting, {SETTINGS.get(m['setting'], m['setting'])}"
                  + ("" if is_new else ", page updated"),
            published_on=d or ctx.today, effective_on=dt.date(int(m["year"]), 1, 1), url=loc, affects=["Q"],
            modules=modules, lifecycle_id=f"ecqm-{m['year']}",
            summary=(f"eCQI posted the {m['year']} specification on {long_date(d)}." if is_new else
                     f"eCQI updated the {m['year']} specification page on {long_date(d)}."),
            needs_reading=ctx.source.llm_allowed, impact={"calc": "module_scope", "params": {}}))
    state = {loc: [current[loc], ""] for loc in current}
    normalized = "\n".join(f"{loc}\t{current[loc] or ''}" for loc in sorted(current))
    return ParseResult(raw=raw, normalized=normalized, items=items[:MAX_ITEMS], state={"urls": state},
                       content_type="application/xml")


# --- ACOG ---------------------------------------------------------------------------------------------------------------
ACOG_URL = re.compile(r"/clinical/guidance/(?P<type>[^/]+)/(?P<y>\d{4})/(?P<m>\d{2})/(?P<slug>[^/]+)/?$", re.I)


@parser("acog_sitemap")
def acog_sitemap(ctx: Ctx) -> ParseResult:
    entries, raw, _ = read_sitemap(ctx)
    prev = set(ctx.prev.get("urls") or [])
    current, items = [], []
    for loc, _lastmod in entries:   # lastmod values were reset in bulk; the URL carries the real month
        m = ACOG_URL.search(loc)
        if not m:
            continue
        current.append(loc)
        if loc in prev:
            continue
        d = dt.date(int(m["y"]), int(m["m"]), 1)
        if ctx.first_run and not ctx.fresh(d):
            continue
        if "births" not in classify(m["slug"].replace("-", " "))[1]:
            continue  # gynecology and practice guidance; the change watch follows obstetric guidance
        kind_label = humanize(m["type"]).lower()
        items.append(Candidate(
            item_id=f"acog-{slugify(m['type'], 24)}-{m['y']}-{m['m']}-{slugify(m['slug'], 40)}", kind="guidance",
            title=f"ACOG {kind_label}, {humanize(m['slug']).lower()}", published_on=d, url=loc, affects=["C"],
            modules=["births"], needs_reading=False,
            summary=f"ACOG published this {kind_label} in {d:%B %Y}; the site's terms keep its text out of the "
                    f"model, so a person reads it.", impact=None))
    normalized = "\n".join(sorted(current))
    return ParseResult(raw=raw, normalized=normalized, items=items[:MAX_ITEMS], state={"urls": sorted(current)},
                       content_type="application/xml")
