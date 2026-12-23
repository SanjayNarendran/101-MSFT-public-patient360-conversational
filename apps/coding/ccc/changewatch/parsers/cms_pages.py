"""cms.gov code-set pages: the ICD-10 file list, NCCI PTP and MUE, HCPCS quarterly files, MS-DRG versions and I/OCE.

The page's own headers are generation time, so changes come from the content: new file links, version strings and the
dates printed next to them ("Effective January 1, 2027; Posted December 1, 2026", "Updated 11/24/2026").
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import parse_qs, urlsplit

from ..classify import classify
from ..dates import MONTH_RE, first_of_month, long_date, parse_date, parse_http_date, quarter_of
from ..fetch import FetchError
from ..normalize import extract_html
from . import Candidate, Ctx, ParseResult, parser

CODE_AFFECTS = (["F", "P", "Y"], ["inpatient", "outpatient", "profee", "quality"])


def _page(ctx: Ctx):
    r = ctx.get()
    ex = extract_html(r.text, r.url)
    return r, ex


def _file_href(href: str) -> str:
    """The real file behind a licence click-through link (/license/ama?file=/files/zip/...)."""
    q = parse_qs(urlsplit(href).query)
    if "file" in q:
        return q["file"][0]
    return urlsplit(href).path


def _posted_by_head(ctx: Ctx | None, url: str, known: dict) -> str | None:
    """cms.gov /files/ downloads carry a real Last-Modified; read it once per new file."""
    if url in known:
        return known[url]
    if ctx is None:
        return None
    try:
        r = ctx.get(url, head=True, conditional=False, allow=(403, 404))
    except FetchError:
        return None
    lm = parse_http_date(r.last_modified) if r.status == 200 else None
    return lm.date().isoformat() if lm else None


# --- ICD-10 -------------------------------------------------------------------------------------------------------------
def icd10_release(href: str, label: str) -> dt.date | None:
    """The date a file's code set takes effect: 'april-1-2027-...' is 1 April 2027; '2027-...' is FY2027 (1 Oct 2026)."""
    m = re.search(rf"Effective ({MONTH_RE}\.? \d{{1,2}}, \d{{4}})", label, re.I)
    if m:
        return parse_date(m[1])
    name = href.rsplit("/", 1)[-1].lower()
    m = re.search(r"(january|april|july|october)-1-(\d{4})", name)
    if m:
        return first_of_month(m[1], m[2])
    m = re.search(r"(?:^|[-_])fy-?(\d{4})|^(\d{4})-", name)
    if m:
        fy = int(m[1] or m[2])
        return dt.date(fy - 1, 10, 1)
    return None


@parser("cms_icd10")
def cms_icd10(ctx: Ctx) -> ParseResult:
    r, ex = _page(ctx)
    return parse_icd10(ex, ctx, r.content)


def parse_icd10(ex, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    prev_files = (ctx.prev.get("files") if ctx else None) or {}
    today = ctx.today if ctx else dt.date.today()
    start = ctx.horizon_start if ctx else today - dt.timedelta(days=183)
    files: dict[str, dict] = {}
    for href, label in ex.links:
        path = _file_href(href)
        if not re.match(r"^/files/(zip|document)/", path) or "medqtrly" in path or "broker" in path:
            continue
        eff = icd10_release(path, label)
        if eff is None:
            continue
        old = prev_files.get(path, {})
        files[path] = {"label": label, "release": eff.isoformat(), "posted": old.get("posted")}
    releases: dict[str, list[str]] = {}
    for path, f in files.items():
        if dt.date.fromisoformat(f["release"]) >= start:
            releases.setdefault(f["release"], []).append(path)
    items = []
    for rel, paths in sorted(releases.items()):
        new_paths = [p for p in paths if p not in prev_files]
        for p in new_paths:
            if files[p]["posted"] is None:
                files[p]["posted"] = _posted_by_head(ctx, f"https://www.cms.gov{p}", {})
        eff = dt.date.fromisoformat(rel)
        posted = sorted(x for x in (files[p]["posted"] for p in paths) if x)
        if ctx and ctx.first_run and not (posted and ctx.fresh(parse_date(posted[-1])) or eff > today):
            continue
        if ctx and not ctx.first_run and not new_paths:
            continue
        fy = eff.year + (1 if eff.month >= 10 else 0)
        names = sorted(files[p]["label"].replace(" (ZIP)", "").replace(" (PDF)", "") for p in paths)
        items.append(Candidate(
            item_id=f"cms-icd10-{rel}", kind="final",
            title=f"ICD-10-CM and ICD-10-PCS files for {long_date(eff)}",
            published_on=parse_date(posted[0]) if posted else today, effective_on=eff,
            url="https://www.cms.gov/medicare/coding-billing/icd-10-codes", affects=CODE_AFFECTS[0],
            modules=CODE_AFFECTS[1], lifecycle_id=f"icd10-fy{fy}",
            summary=f"CMS lists {len(paths)} files for this release: " + "; ".join(names[:8])
                    + ("; and more." if len(names) > 8 else "."),
            impact={"calc": "icd10_code_changes", "params": {"effective": rel}},
            fields={"files": sorted(paths), "new_files": sorted(new_paths)}))
    return ParseResult(raw=raw, normalized=ex.text, items=items, state={"files": files},
                       content_type="text/html")


# --- NCCI ---------------------------------------------------------------------------------------------------------------
NCCI_ENTRY = re.compile(
    rf"(?P<label>[^\n]*?)\s*-\s*Effective\s+(?P<eff>{MONTH_RE}\.?\s+\d{{1,2}},\s+\d{{4}})\s*[;,-]?\s*"
    rf"Posted\s+(?P<posted>{MONTH_RE}\.?\s+\d{{1,2}},\s+\d{{4}})", re.I)
NCCI_VERSION = re.compile(r"\bv(\d{3})r(\d+)\b", re.I)


def ncci_entries(text: str) -> list[dict]:
    out = []
    for line in text.split("\n"):
        for m in NCCI_ENTRY.finditer(line):
            v = NCCI_VERSION.search(m["label"])
            out.append({"label": " ".join(m["label"].split()), "effective": parse_date(m["eff"]),
                        "posted": parse_date(m["posted"]), "version": v[0].lower() if v else None})
    return out


def _ncci_key(e: dict) -> str:
    return f"{e['version'] or e['label']}|{e['effective']}|{e['posted']}"


@parser("ncci")
def ncci(ctx: Ctx) -> ParseResult:
    r, ex = _page(ctx)
    return parse_ncci(ex.text, ctx.source.config, ctx, r.content)


def parse_ncci(text: str, cfg: dict, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    entries = ncci_entries(text)
    start = ctx.horizon_start if ctx else dt.date.min
    key, label = cfg.get("key", "ptp"), cfg.get("label", "edits")
    seen = set((ctx.prev.get("entries") if ctx else None) or [])
    items: dict[str, Candidate] = {}
    by_quarter: dict[dt.date, list[dt.date]] = {}
    for e in entries:
        if not e["effective"] or e["effective"] < start:
            continue
        if ctx and not ctx.first_run and _ncci_key(e) in seen:
            continue
        q = f"{e['effective'].year}q{quarter_of(e['effective'])}"
        if e["version"]:
            vid = f"ncci-{key}-{e['version']}"
            rev = int(NCCI_VERSION.search(e["version"])[2])
            c = items.get(vid)
            if c is None or (e["posted"] and c.published_on and e["posted"] < c.published_on):
                items[vid] = Candidate(
                    item_id=vid, kind="correction" if rev else "final",
                    title=f"NCCI {label} {e['version']} for {e['effective'].year} Q{quarter_of(e['effective'])}",
                    published_on=e["posted"], effective_on=e["effective"], affects=["P", "F"],
                    modules=["profee", "outpatient"], lifecycle_id=f"ncci-{q}",
                    summary=f"CMS posted version {e['version']} on {long_date(e['posted'])}, effective "
                            f"{long_date(e['effective'])}.",
                    quote=f"{e['label']} - Effective", impact={"calc": "module_scope", "params": {}})
        elif key != "ptp":
            by_quarter.setdefault(e["effective"], []).append(e["posted"])
    for eff, posted in by_quarter.items():
        q = f"{eff.year}q{quarter_of(eff)}"
        for i, p in enumerate(sorted(set(x for x in posted if x))):
            vid = f"ncci-{key}-{q}-{p:%Y%m%d}"
            items[vid] = Candidate(
                item_id=vid, kind="correction" if i else "final",
                title=(f"NCCI {label} for {eff.year} Q{quarter_of(eff)}" + (f", revised {long_date(p)}" if i else "")),
                published_on=p, effective_on=eff, affects=["P", "F"], modules=["profee", "outpatient"],
                lifecycle_id=f"ncci-{q}",
                summary=(f"CMS posted revised {label} tables on {long_date(p)}, effective {long_date(eff)}." if i
                         else f"CMS posted the {label} tables on {long_date(p)}, effective {long_date(eff)}."),
                impact={"calc": "module_scope", "params": {}})
    state = {"entries": sorted({_ncci_key(e) for e in entries})}
    if ctx and ctx.first_run:
        keep = {k: c for k, c in items.items() if ctx.fresh(c.published_on) or (c.effective_on and c.effective_on > ctx.today)}
    else:
        keep = items
    return ParseResult(raw=raw, normalized=text, items=list(keep.values()), state=state, content_type="text/html")


# --- HCPCS --------------------------------------------------------------------------------------------------------------
HCPCS_ENTRY = re.compile(r"(?P<month>January|April|July|October) (?P<year>\d{4}) Alpha-Numeric HCPCS Files? \(ZIP\)"
                         r"(?:\s*-\s*Updated (?P<upd>\d{1,2}/\d{1,2}/\d{4}))?", re.I)


@parser("cms_hcpcs")
def cms_hcpcs(ctx: Ctx) -> ParseResult:
    r, ex = _page(ctx)
    return parse_hcpcs(ex, ctx, r.content)


def parse_hcpcs(ex, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    prev = (ctx.prev.get("files") if ctx else None) or {}
    start = ctx.horizon_start if ctx else dt.date.min
    links = {label: href for href, label in ex.links}
    files, items = {}, []
    for m in HCPCS_ENTRY.finditer(ex.text):
        eff = first_of_month(m["month"], m["year"])
        key = f"{eff:%Y-%m}"
        upd = parse_date(m["upd"]) if m["upd"] else None
        files[key] = upd.isoformat() if upd else None
        if eff < start:
            continue
        href = next((h for lbl, h in links.items() if lbl.lower().startswith(f"{m['month']} {m['year']}".lower())), None)
        old = prev.get(key, "missing")
        q = f"{eff.year}q{quarter_of(eff)}"
        base = dict(effective_on=eff, url=href or "https://www.cms.gov/medicare/coding-billing/"
                    "healthcare-common-procedure-system/quarterly-update", affects=["F", "P"],
                    modules=["outpatient", "profee"], lifecycle_id=f"hcpcs-{q}",
                    impact={"calc": "module_scope", "params": {}})
        if old == "missing":
            if ctx and ctx.first_run and not (ctx.fresh(upd) or eff > ctx.today):
                continue
            items.append(Candidate(item_id=f"cms-hcpcs-{key}", kind="final",
                                   title=f"HCPCS quarterly file for {m['month'].capitalize()} {m['year']}",
                                   published_on=upd or (ctx.today if ctx else None),
                                   summary=f"CMS posted the {m['month'].capitalize()} {m['year']} HCPCS file"
                                           + (f" on {long_date(upd)}." if upd else "."), **base))
        elif upd and old != upd.isoformat():
            items.append(Candidate(item_id=f"cms-hcpcs-{key}-r{upd:%Y%m%d}", kind="correction",
                                   title=f"HCPCS {m['month'].capitalize()} {m['year']} file re-posted",
                                   published_on=upd,
                                   summary=f"CMS replaced the {m['month'].capitalize()} {m['year']} HCPCS file on "
                                           f"{long_date(upd)}.", **base))
    return ParseResult(raw=raw, normalized=ex.text, items=items, state={"files": files}, content_type="text/html")


# --- MS-DRG -------------------------------------------------------------------------------------------------------------
@parser("cms_msdrg")
def cms_msdrg(ctx: Ctx) -> ParseResult:
    r, ex = _page(ctx)
    return parse_msdrg(ex, ctx, r.content)


def msdrg_version(href: str, label: str) -> tuple[str, str, dt.date | None] | None:
    """(version like '44.1', kind, effective date) for an MS-DRG file link."""
    name = href.rsplit("/", 1)[-1].lower()
    m = re.search(r"\bV(\d{2})(?:\.(\d))?\b", label) or re.search(r"v(\d{2})(?:-(\d))?(?:[-.]|$)", name)
    if not m:
        return None
    ver = m[1] + (f".{m[2]}" if m[2] else "")
    proposed = "nprm" in name or re.search(r"\b(proposed|draft)\b", label, re.I) is not None
    em = re.search(rf"Effective ({MONTH_RE}\.? \d{{1,2}},? \d{{4}})", label, re.I)
    eff = parse_date(em[1]) if em else None
    if eff is None:
        fm = re.search(r"fy-?(\d{4})", name)
        if fm:
            eff = dt.date(int(fm[1]) - 1, 10, 1)
    return ver, "proposed" if proposed else "final", eff


def parse_msdrg(ex, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    prev = (ctx.prev.get("files") if ctx else None) or {}
    start = ctx.horizon_start if ctx else dt.date.min
    groups: dict[tuple[str, str], dict] = {}
    files = {}
    for href, label in ex.links:
        path = _file_href(href) if "cms.gov" in href or href.startswith("/") else href
        if not re.search(r"/files/", path):
            continue
        v = msdrg_version(path, label)
        if not v or v[2] is None:
            continue
        ver, kind, eff = v
        files[path] = {"version": ver, "kind": kind, "effective": eff.isoformat(), "posted": prev.get(path, {}).get("posted")}
        g = groups.setdefault((ver, kind), {"effective": eff, "paths": []})
        g["paths"].append(path)
    items = []
    for (ver, kind), g in sorted(groups.items()):
        eff = g["effective"]
        if eff < start:
            continue
        new = [p for p in g["paths"] if p not in prev]
        for p in new:
            if files[p]["posted"] is None and p.startswith("/files/"):
                files[p]["posted"] = _posted_by_head(ctx, f"https://www.cms.gov{p}", {})
        posted = sorted(x for x in (files[p]["posted"] for p in g["paths"]) if x)
        if ctx and ctx.first_run and not ((posted and ctx.fresh(parse_date(posted[-1]))) or eff > ctx.today):
            continue
        if ctx and not ctx.first_run and not new:
            continue
        slug = ver.replace(".", "-")
        items.append(Candidate(
            item_id=f"cms-msdrg-v{slug}" + ("-proposed" if kind == "proposed" else ""), kind=kind,
            title=f"MS-DRG v{ver} {'proposed ' if kind == 'proposed' else ''}files, effective {long_date(eff)}",
            published_on=parse_date(posted[0]) if posted else (ctx.today if ctx else None), effective_on=eff,
            url="https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/"
                "ms-drg-classifications-and-software", affects=["F", "Y"], modules=["inpatient"],
            lifecycle_id=f"msdrg-v{ver.split('.')[0]}",
            summary=f"CMS lists {len(g['paths'])} MS-DRG v{ver} files on the classifications page.",
            impact={"calc": "module_scope", "params": {}}, fields={"files": sorted(g["paths"])}))
    return ParseResult(raw=raw, normalized=ex.text, items=items, state={"files": files}, content_type="text/html")


# --- I/OCE --------------------------------------------------------------------------------------------------------------
IOCE_ENTRY = re.compile(r"(?P<month>January|April|July|October) (?P<year>\d{4}) I/OCE Quarterly Data Files "
                        r"V(?P<ver>\d{2,3})\.R(?P<rel>\d+)", re.I)


@parser("cms_ioce")
def cms_ioce(ctx: Ctx) -> ParseResult:
    r, ex = _page(ctx)
    return parse_ioce(ex, ctx, r.content)


def parse_ioce(ex, ctx: Ctx | None, raw: bytes = b"") -> ParseResult:
    prev = set((ctx.prev.get("versions") if ctx else None) or [])
    versions, items = [], []
    newest = None
    for m in IOCE_ENTRY.finditer(ex.text):
        eff = first_of_month(m["month"], m["year"])
        vid = f"v{m['ver']}-r{m['rel']}"
        versions.append(vid)
        if newest is None or eff > newest[0]:
            newest = (eff, vid)
    page_date = parse_date(ex.page_modified) if ex.page_modified else None
    for m in IOCE_ENTRY.finditer(ex.text):
        eff = first_of_month(m["month"], m["year"])
        vid = f"v{m['ver']}-r{m['rel']}"
        if vid in prev or (ctx and eff < ctx.horizon_start):
            continue
        is_newest = newest and newest[1] == vid
        if ctx and ctx.first_run and not is_newest:
            continue
        items.append(Candidate(
            item_id=f"cms-ioce-{vid}", kind="correction" if m["rel"] != "0" else "final",
            title=f"I/OCE V{m['ver']}.R{m['rel']} for {m['month'].capitalize()} {m['year']}",
            published_on=(page_date if is_newest else None) or (ctx.today if ctx else None), effective_on=eff,
            url="https://www.cms.gov/medicare/coding-billing/outpatient-code-editor-oce/quarterly-release-files",
            affects=["F"], modules=["outpatient", "emergency"], lifecycle_id=f"ioce-{eff.year}q{quarter_of(eff)}",
            summary=f"CMS lists I/OCE version {m['ver']}.R{m['rel']} for {m['month'].capitalize()} {m['year']}.",
            impact={"calc": "module_scope", "params": {}}))
    return ParseResult(raw=raw, normalized=ex.text, items=items, state={"versions": sorted(set(versions))},
                       content_type="text/html")
