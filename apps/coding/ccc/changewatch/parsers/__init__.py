"""Deterministic parsers. Each takes a Ctx (the source, a fetcher, the previous structured state) and returns a
ParseResult: the raw bytes and normalized text for the snapshot, the structured state to compare next time, and
candidate cw_item rows (read_by='parser').

Item ids are stable and readable, so a seeded item and the parser that later detects it share one row.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from ..config import BASELINE_DAYS, horizon
from ..fetch import Fetcher, Response
from ..sources import Source


@dataclass
class Candidate:
    item_id: str
    title: str
    kind: str
    published_on: dt.date | None = None
    effective_on: dt.date | None = None
    comment_close_on: dt.date | None = None
    url: str | None = None
    affects: list[str] = field(default_factory=list)
    modules: list[str] = field(default_factory=list)
    summary: str | None = None
    quote: str | None = None
    lifecycle_id: str | None = None
    status: str | None = None          # None means 'detected'; parsers set 'needs_review' with a note
    note: str | None = None
    needs_reading: bool = False        # the LLM reader should read the item's page
    read_url: str | None = None
    read_text: str | None = None       # the part of a changed page the reader should read
    revised: bool = False              # the publisher edited it without changing a tracked field
    impact: dict | None = None         # {'calc': ..., 'params': {...}}
    fields: dict = field(default_factory=dict)  # extra source fields kept in the item's history


@dataclass
class ParseResult:
    raw: bytes = b""
    normalized: str = ""
    items: list[Candidate] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    not_modified: bool = False
    http_status: int | None = None
    content_type: str | None = None
    notes: list[str] = field(default_factory=list)


class Ctx:
    """What a parser gets: the source, the fetcher, the clock and the state from the previous check."""

    def __init__(self, source: Source, fetcher: Fetcher, now: dt.datetime, prev_state: dict | None):
        self.source, self.fetcher, self.now = source, fetcher, now
        self.today = now.date()
        self.prev = dict(prev_state or {})
        self.first_run = not prev_state
        self.horizon_start, self.horizon_end = horizon(self.today)
        self.http: dict[str, dict] = dict(self.prev.get("_http") or {})
        self.first: Response | None = None     # the main request's response, for the check's HTTP status
        self.last: Response | None = None
        self.prev_text: str | None = None      # the previous snapshot's normalized text, for page diffs

    @property
    def baseline_from(self) -> dt.date:
        return self.today - dt.timedelta(days=BASELINE_DAYS)

    def fresh(self, d: dt.date | None, days: int | None = None) -> bool:
        """On a first check, only entries dated this recently become items; afterwards every change does."""
        since = self.today - dt.timedelta(days=days) if days is not None else self.baseline_from
        return d is not None and d >= since

    def get(self, url: str | None = None, *, conditional: bool | None = None, head: bool = False,
            allow: tuple[int, ...] = (), timeout: float | None = None, headers: dict | None = None) -> Response:
        url = url or self.source.url
        use = self.source.trust_validators if conditional is None else conditional
        v = self.http.get(url, {}) if use else {}
        r = self.fetcher.request("HEAD" if head else "GET", url, etag=v.get("etag"),
                                 last_modified=v.get("last_modified"), allow=allow, headers=headers,
                                 timeout=timeout or self.source.timeout, crawl_delay=self.source.crawl_delay)
        if use and r.status == 200 and (r.etag or r.last_modified):
            self.http[url] = {k: val for k, val in (("etag", r.etag), ("last_modified", r.last_modified)) if val}
        self.first = self.first or r
        self.last = r
        return r


PARSERS: dict[str, Callable[[Ctx], ParseResult]] = {}


def parser(name: str):
    def wrap(fn: Callable[[Ctx], ParseResult]) -> Callable[[Ctx], ParseResult]:
        PARSERS[name] = fn
        return fn
    return wrap


# --- helpers ------------------------------------------------------------------------------------------------------------
_ACRONYMS = {"icd", "cms", "drg", "drgs", "ms", "ncci", "mue", "mues", "ptp", "hcpcs", "ipps", "opps", "pfs", "cy",
             "fy", "oce", "ioce", "ma", "pdf", "zip", "ecqm", "ecqms", "nc", "hhs", "cpt", "pla", "e/m", "em", "ltch",
             "asc", "radv", "hcc", "nchs", "cdc", "ahrq", "qi", "acog", "smfm", "uhc", "ed", "nicu", "mlrs", "qrda",
             "smm", "awhonn", "dme", "pa", "pas", "np", "nps", "fqhc", "rhc"}


def humanize(slug: str) -> str:
    """'medicare-ncci-procedure-procedure-ptp-edits' -> 'Medicare NCCI procedure procedure PTP edits'."""
    words = [w for w in re.split(r"[-_\s]+", unquote(slug)) if w]
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw in _ACRONYMS:
            out.append(lw.upper())
        elif re.fullmatch(r"icd10", lw):
            out.append("ICD-10")
        else:
            out.append(lw.capitalize() if i == 0 else lw)
    text = " ".join(out)
    return re.sub(r"\bICD 10\b", "ICD-10", re.sub(r"\bMS DRGS?\b", "MS-DRG", text))


def slugify(text: str, limit: int = 64) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", unquote(text).lower()).strip("-")
    return s[:limit].rstrip("-")


def url_slug(url: str, segments: int = 1) -> str:
    path = urlsplit(url).path.rstrip("/")
    parts = [p for p in path.split("/") if p]
    tail = parts[-segments:] if parts else ["home"]
    tail[-1] = re.sub(r"\.(html?|aspx|pdf|zip|xml)$", "", tail[-1], flags=re.I)
    return "-".join(tail)


def short_hash(*parts: str, n: int = 10) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:n]


def item_id(prefix: str, key: str, limit: int = 80) -> str:
    """A readable stable id: prefix plus a slug of the key; a long key is cut and given a short hash so ids that
    share a long beginning stay apart."""
    room = limit - len(prefix) - 1
    full = slugify(key, 1000)
    if len(full) <= room:
        return f"{prefix}-{full}"
    return f"{prefix}-{full[:room - 7].rstrip('-')}-{short_hash(full, n=6)}"


def first_sentences(text: str | None, limit: int = 420) -> str | None:
    if not text:
        return None
    t = " ".join(text.split())
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + " …").strip()


_STATES = ("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nd oh ok "
           "or pa ri sc sd tn tx ut vt va wa wv wi wy dc pr").split()
STATE_NAMES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
               "Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
               "Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|"
               "North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|"
               "Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|Puerto Rico")
_OTHER_STATE_TITLE = re.compile(rf"^(?:{STATE_NAMES})\b\s*(?:[—–:-]|\s)", re.I)


def other_state_slug(slug: str) -> bool:
    """A payer page for another state's Medicaid or community plan (UnitedHealthcare names them 'md-medicaid-...')."""
    m = re.match(r"^([a-z]{2})-(.+)$", slug)
    return bool(m and m[1] in _STATES and re.search(r"medicaid|commplan|community-plan|chip|dsnp|dual", m[2]))


_RELEVANT_WORDS = re.compile(
    r"\bcod(e|es|ing)\b|\bbilling\b|reimburs|\bpayments?\b|\bclaims?\b|\bedits?\b|\bmodifiers?\b|\bpolic(y|ies)\b|"
    r"authorization|\breferrals?\b|\breview\b|\bdenials?\b|\bappeals?\b|\bdrgs?\b|maternity|obstetric|pregnan|"
    r"newborn|\bquality\b|\bmeasures?\b|fee schedule|\brates?\b|\beffective\b", re.I)


def relevant(title: str | None, summary: str | None = None) -> bool:
    """A payer or state notice matters here when it touches a module or talks about coding, billing or policy;
    webinars, directory reminders, awareness posts and benefit lines outside the app (dental, vision, pharmacy)
    don't."""
    from ..classify import classify

    if _OUT_OF_SCOPE_TITLE.search(title or ""):
        return False
    _, modules = classify(title, summary)
    return bool(modules) or bool(_RELEVANT_WORDS.search(f"{title or ''} {summary or ''}"))


_OUT_OF_SCOPE_TITLE = re.compile(r"\bdental\b|\bvision\b|hearing aid|\bpharmacy\b|formulary|webinar|you're invited|"
                                 r"you’re invited|registration is|\bcme\b|awareness month|heritage month", re.I)


def other_state_title(title: str) -> bool:
    """A title that opens with another state's name ('Massachusetts—Reminder to ...')."""
    return bool(_OTHER_STATE_TITLE.match(title.strip()))


from . import federal, cms_pages, sitemaps, feeds, files, misc, rule_text  # noqa: E402,F401  (register the parsers)
