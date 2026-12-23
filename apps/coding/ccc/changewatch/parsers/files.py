"""Files: expected AMA file names probed with HEAD, Aetna's monthly PDF, single files watched by Last-Modified, and
directory listings (ftp.cdc.gov). Licensed content is never downloaded; only names, dates, sizes and validators."""
from __future__ import annotations

import datetime as dt
import html
import re

from ..dates import MONTH_NAMES, add_months, long_date, parse_date, parse_http_date
from ..fetch import FetchError
from ..normalize import canonical_json
from . import Candidate, Ctx, ParseResult, parser, slugify

AMA_BASE = "https://www.ama-assn.org/system/files/"
PANEL_MONTHS = {2: ("february", ["feb", "february"]), 5: ("may", ["may"]), 9: ("september", ["sept", "september"])}


def ama_names(today: dt.date, fixed: list[str]) -> list[tuple[str, str, dt.date | None]]:
    """(file name, type, panel month) for the fixed files and the agendas and actions of nearby panel meetings."""
    out = [(f, "cat3" if "category3" in f else "pla" if "pla" in f else "file", None) for f in fixed]
    for year in (today.year - 1, today.year, today.year + 1):
        for month, (full, abbrs) in PANEL_MONTHS.items():
            meeting = dt.date(year, month, 1)
            if not (today - dt.timedelta(days=240) <= meeting <= today + dt.timedelta(days=150)):
                continue
            out.append((f"cpt-panel-{full}-{year}-agenda.pdf", "agenda", meeting))
            for a in abbrs:
                out.append((f"{a}-{year}-summary-of-panel-actions.pdf", "actions", meeting))
    return out


def _head(ctx: Ctx, url: str, known: dict | None) -> tuple[int, dict]:
    v = known or {}
    r = ctx.fetcher.head(url, etag=v.get("etag"), last_modified=v.get("last_modified"), allow=(403, 404, 410),
                         timeout=ctx.source.timeout, crawl_delay=ctx.source.crawl_delay)
    if r.status == 304:
        return 304, v
    meta = {k: val for k, val in (("etag", r.etag), ("last_modified", r.last_modified),
                                  ("length", r.headers.get("content-length"))) if val}
    return r.status, meta


@parser("ama_files")
def ama_files(ctx: Ctx) -> ParseResult:
    prev = ctx.prev.get("files") or {}
    state, items, lines = {}, [], []
    found_actions: set[dt.date] = set()
    for name, typ, meeting in ama_names(ctx.today, ctx.source.config.get("fixed") or []):
        if typ == "actions" and meeting in found_actions:
            continue
        status, meta = _head(ctx, AMA_BASE + name, prev.get(name))
        if status not in (200, 304):
            continue
        if typ == "actions":
            found_actions.add(meeting)
        state[name] = meta
        lines.append(f"{name}\t{meta.get('last_modified', '')}\t{meta.get('length', '')}")
        c = ama_candidate(ctx, name, typ, meeting, meta, prev.get(name))
        if c:
            items.append(c)
    return ParseResult(raw="\n".join(lines).encode(), normalized="\n".join(sorted(lines)), items=items,
                       state={"files": state}, content_type="text/plain")


def ama_candidate(ctx: Ctx, name: str, typ: str, meeting: dt.date | None, meta: dict, old: dict | None) -> Candidate | None:
    lm = parse_http_date(meta.get("last_modified"))
    d = lm.date() if lm else None
    if old is not None and old.get("last_modified") == meta.get("last_modified"):
        return None
    if old is None and ctx.first_run and not ctx.fresh(d):
        return None
    stem = name.rsplit(".", 1)[0]
    month = f"{MONTH_NAMES[meeting.month - 1]} {meeting.year}" if meeting else ""
    title, kind = {
        "agenda": (f"CPT Editorial Panel agenda for {month}", "meeting"),
        "actions": (f"CPT Editorial Panel actions from {month}", "guidance"),
        "cat3": ("CPT Category III code list", "final"),
        "pla": ("CPT proprietary laboratory analyses (PLA) code list", "final"),
    }.get(typ, (stem.replace("-", " "), "guidance"))
    if old is not None:
        title += " updated"
    return Candidate(
        item_id=f"ama-{stem}" if old is None else f"ama-{stem}-{d:%Y%m%d}" if d else f"ama-{stem}-{ctx.today:%Y%m%d}",
        title=title, kind=kind, published_on=d or ctx.today, url=AMA_BASE + name, affects=["P", "F"],
        modules=["profee", "outpatient"], lifecycle_id=f"cpt-panel-{meeting:%Y-%m}" if meeting else f"ama-{stem}",
        summary=(f"The AMA {'posted' if old is None else 'replaced'} this file; its Last-Modified date is "
                 f"{long_date(d)}. CPT content is licensed, so only the file's name and dates are kept."),
        impact=None, fields={"file": name, "length": meta.get("length")})


@parser("monthly_pdf")
def monthly_pdf(ctx: Ctx) -> ParseResult:
    cfg, prev = ctx.source.config, ctx.prev.get("files") or {}
    state, items, lines = {}, [], []
    for delta in (-1, 0, 1):
        month = add_months(ctx.today.replace(day=1), delta)
        name = cfg["pattern"].format(month=MONTH_NAMES[month.month - 1].lower(), year=month.year)
        status, meta = _head(ctx, ctx.source.url + name, prev.get(name))
        if status not in (200, 304):
            continue
        state[name] = meta
        lines.append(f"{name}\t{meta.get('last_modified', '')}\t{meta.get('length', '')}")
        old = prev.get(name)
        if old is not None and old.get("last_modified") == meta.get("last_modified"):
            continue
        lm = parse_http_date(meta.get("last_modified"))
        d = lm.date() if lm else ctx.today
        if old is None and ctx.first_run and not ctx.fresh(d):
            continue
        title = cfg["title"].format(Month=MONTH_NAMES[month.month - 1], year=month.year)
        items.append(Candidate(
            item_id=f"{ctx.source.source_id}-{month:%Y-%m}" + ("" if old is None else f"-r{d:%Y%m%d}"),
            title=title + ("" if old is None else " replaced"), kind="bulletin", published_on=d,
            url=ctx.source.url + name, affects=["Y", "P", "F"], modules=["denials", "profee"],
            summary=f"The PDF's Last-Modified date is {long_date(d)}; a person reads the coding and North Carolina "
                    f"sections.", impact=None, fields={"file": name}))
    return ParseResult(raw="\n".join(lines).encode(), normalized="\n".join(sorted(lines)), items=items,
                       state={"files": state}, content_type="text/plain")


@parser("named_files")
def named_files(ctx: Ctx) -> ParseResult:
    """Files whose names follow a yearly pattern ('{year}-initial-icd-10-cm-mappings.zip'), probed with HEAD for
    the years in config 'years' (offsets from this year). A file that appears, or whose Last-Modified moves, is an
    item."""
    cfg, prev = ctx.source.config, ctx.prev.get("files") or {}
    state, items, lines = {}, [], []
    for offset in cfg.get("years", [0, 1]):
        year = ctx.today.year + int(offset)
        for f in cfg["files"]:
            name = f["name"].format(year=year)
            status, meta = _head(ctx, ctx.source.url + name, prev.get(name))
            if status not in (200, 304):
                continue
            state[name] = meta
            lines.append(f"{name}\t{meta.get('last_modified', '')}\t{meta.get('length', '')}")
            old = prev.get(name)
            if old is not None and old.get("last_modified") == meta.get("last_modified"):
                continue
            lm = parse_http_date(meta.get("last_modified"))
            d = lm.date() if lm else ctx.today
            if old is None and ctx.first_run and not ctx.fresh(d):
                continue
            stem = name.rsplit(".", 1)[0]
            prefix = cfg.get("prefix", ctx.source.source_id)
            items.append(Candidate(
                item_id=f"{prefix}-{slugify(stem, 60)}" + ("" if old is None else f"-{d:%Y%m%d}"),
                title=f["title"].format(year=year) + ("" if old is None else " replaced"),
                kind=f.get("kind", "final") if old is None else "correction", published_on=d,
                url=ctx.source.url + name, affects=cfg.get("affects", []), modules=cfg.get("modules", []),
                lifecycle_id=cfg["lifecycle"].format(year=year) if cfg.get("lifecycle") else None,
                summary=f"The file's Last-Modified date is {long_date(d)}"
                        + (f"; it replaced a copy dated {long_date((parse_http_date(old.get('last_modified')) or lm).date())}."
                           if old else "."),
                impact=None, fields={"file": name, "length": meta.get("length")}))
    return ParseResult(raw="\n".join(lines).encode(), normalized="\n".join(sorted(lines)), items=items,
                       state={"files": state}, content_type="text/plain")


@parser("file_head")
def file_head(ctx: Ctx) -> ParseResult:
    cfg, prev = ctx.source.config, ctx.prev.get("file") or {}
    status, meta = _head(ctx, ctx.source.url, prev if ctx.source.trust_validators else None)
    if status == 304:
        return ParseResult(not_modified=True, http_status=304)
    if status != 200:
        raise FetchError(f"HTTP {status} from {ctx.source.url}", url=ctx.source.url, status=status)
    items = []
    lm = parse_http_date(meta.get("last_modified"))
    d = lm.date() if lm else ctx.today
    if prev and (prev.get("last_modified"), prev.get("length")) != (meta.get("last_modified"), meta.get("length")):
        items.append(Candidate(
            item_id=f"{ctx.source.source_id}-{d:%Y%m%d}", title=f"{cfg['title']} updated", kind=cfg.get("kind", "guidance"),
            published_on=d, url=ctx.source.url, affects=cfg.get("affects", ["Y", "P"]),
            modules=cfg.get("modules", ["denials"]), lifecycle_id=cfg.get("lifecycle_id"),
            summary=f"The file was replaced; its Last-Modified date is now {long_date(d)}.",
            needs_reading=False, impact=None))
    line = f"{meta.get('last_modified', '')}\t{meta.get('length', '')}\t{meta.get('etag', '')}"
    return ParseResult(raw=line.encode(), normalized=line, items=items, state={"file": meta},
                       content_type="text/plain")


# --- directory listings (IIS on ftp.cdc.gov) ---------------------------------------------------------------------------
LISTING = re.compile(r"(?P<date>\d{1,2}/\d{1,2}/\d{4})\s+(?P<time>\d{1,2}:\d{2}\s*[AP]M)\s+(?P<size>&lt;dir&gt;|<dir>|\d+)\s+"
                     r"<A HREF=\"(?P<href>[^\"]+)\">(?P<name>[^<]+)</A>", re.I)


def parse_listing(page: str) -> list[dict]:
    out = []
    for m in LISTING.finditer(page):
        size = html.unescape(m["size"])
        out.append({"name": html.unescape(m["name"]), "href": m["href"], "date": parse_date(m["date"]),
                    "dir": size.lower() == "<dir>", "size": None if size.lower() == "<dir>" else int(size)})
    return out


@parser("dir_listing")
def dir_listing(ctx: Ctx) -> ParseResult:
    base = ctx.source.url
    root = ctx.get(base)
    entries = parse_listing(root.text)
    fy_now = ctx.today.year + (1 if ctx.today.month >= 10 else 0)
    years = [e for e in entries if e["dir"] and e["name"].isdigit() and int(e["name"]) >= fy_now]
    raws, files = [root.content], {}
    for e in entries:
        files[e["name"] + ("/" if e["dir"] else "")] = [e["date"].isoformat() if e["date"] else None, e["size"]]
    for y in sorted(years, key=lambda e: e["name"])[: int(ctx.source.config.get("years_ahead", 2))]:
        sub = ctx.get(base + y["name"] + "/")
        raws.append(sub.content)
        for e in parse_listing(sub.text):
            if not e["dir"]:
                files[f"{y['name']}/{e['name']}"] = [e["date"].isoformat() if e["date"] else None, e["size"]]
    return listing_items(ctx, files, b"\n".join(raws))


def listing_items(ctx: Ctx, files: dict[str, list], raw: bytes = b"") -> ParseResult:
    prev = ctx.prev.get("files") or {}
    publisher = ctx.source.config.get("publisher", "The publisher")
    fy_now = ctx.today.year + (1 if ctx.today.month >= 10 else 0)
    items = []
    for path, (date_s, size) in sorted(files.items()):
        old = prev.get(path)
        if old == [date_s, size]:
            continue
        d = parse_date(date_s)
        if old is None and ctx.first_run and not ctx.fresh(d):
            continue
        year = re.match(r"(\d{4})/?", path)
        if not year or int(year[1]) < fy_now:
            continue
        fy = int(year[1])
        is_dir = path.endswith("/")
        if is_dir and old is not None:
            continue  # a folder's date moves whenever a file inside changes; the files carry those changes
        name = path.split("/", 1)[1] if "/" in path.rstrip("/") else path
        kind = "meeting" if "presentation" in name.lower() else "final"
        items.append(Candidate(
            item_id=f"nchs-icd10cm-{slugify(path, 60)}" + ("" if old is None else f"-r{d:%Y%m%d}" if d else ""),
            title=(f"ICD-10-CM {fy} folder opened" if is_dir else
                   f"ICD-10-CM {fy} file {'posted' if old is None else 'replaced'}, {name}"),
            kind=kind, published_on=d or ctx.today, effective_on=dt.date(fy - 1, 10, 1),
            url=ctx.source.url + path, affects=["F", "P"], modules=["inpatient", "outpatient", "profee"],
            lifecycle_id=f"icd10-fy{fy}",
            summary=f"{publisher} lists this {'folder' if is_dir else 'file'} dated {long_date(d)}"
                    + (f", {size:,} bytes." if size else "."),
            impact=None, fields={"path": path, "size": size}))
    lines = [f"{p}\t{v[0]}\t{v[1]}" for p, v in sorted(files.items())]
    return ParseResult(raw=raw, normalized=canonical_json(lines), items=items, state={"files": files},
                       content_type="text/html")
