"""Snapshot normalization: the main content of a page as plain text, without boilerplate, so its hash changes only
when the content does. Also canonical JSON, hashing and the verbatim test for quotes.

Page headers are never part of change detection: on cms.gov, AMA and eCQI, Last-Modified and ETag only show when the
page was generated.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin

_SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "nav", "footer", "aside", "form", "button",
              "select", "dialog", "head"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_BLOCK = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section", "article", "br",
          "hr", "dd", "dt", "dl", "blockquote", "pre", "main", "header", "figure", "figcaption", "details", "summary",
          "caption", "thead", "tbody", "time"}
_BOILERPLATE_CLASS = re.compile(
    r"(^|[-_])(breadcrumbs?|cookies?|share|sharing|social|skip-?link|skip|newsletter|signup|subscribe|sidebar|"
    r"navbar|menu|modal|feedback|back-to-top|pager|pagination|usa-banner|banner|site-footer|site-header|"
    r"last-modified|page-modified|email-updates|govdelivery|changed-date|updated-date|review-date|published-date|"
    r"last-updated|last-reviewed|metadata)([-_]|$)", re.I)
_BOILERPLATE_LINE = re.compile(
    r"^(page last modified:?.*|last (reviewed|updated|modified):?.*|get email updates.*|sign up to get the latest.*|"
    r"share|print|email|back to top|top of page|skip to (main )?content|an official website of the united states "
    r"government.*|here'?s how you know.*|opens in a new window|external link|was this page helpful\??|yes|no|"
    r"official websites use \.gov.*|secure \.gov websites use https.*|\|)$", re.I)
_PAGE_MODIFIED = re.compile(r"Page Last Modified:?\s*(?:<[^>]+>\s*)*(\d{1,2}/\d{1,2}/\d{4})", re.I)


@dataclass
class Extracted:
    text: str
    links: list[tuple[str, str]] = field(default_factory=list)   # (absolute href, link text) inside the main content
    meta: dict[str, str] = field(default_factory=dict)            # <meta name|property> -> content, whole document
    title: str = ""
    page_modified: str | None = None                              # cms.gov "Page Last Modified" (M/D/YYYY)


class _Extractor(HTMLParser):
    def __init__(self, root: str, base_url: str = ""):
        super().__init__(convert_charrefs=True)
        self.root, self.base = root, base_url
        self.inside = root == "body"          # collecting text?
        self.root_tag: str | None = None
        self.root_depth = 0
        self.done = False
        self.skip_tag: str | None = None
        self.skip_depth = 0
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.link: list | None = None
        self.meta: dict[str, str] = {}
        self.title = ""
        self.in_title = False

    def _is_root(self, tag: str, a: dict) -> bool:
        if self.root == "main":
            return tag == "main" or a.get("role") == "main"
        if self.root == "article":
            return tag == "article"
        if self.root == "content":
            return a.get("id") in ("content", "main-content", "main", "maincontent")
        return False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            key = a.get("name") or a.get("property")
            if key and "content" in a:
                self.meta.setdefault(key, a["content"])
            return
        if tag == "title":
            self.in_title = True
        if self.done:
            return
        if not self.inside:
            if self._is_root(tag, a):
                self.inside, self.root_tag, self.root_depth = True, tag, 1
            return
        if self.root_tag == tag and tag not in _VOID:
            self.root_depth += 1
        if self.skip_tag:
            if tag == self.skip_tag and tag not in _VOID:
                self.skip_depth += 1
            return
        classes = (a.get("class") or "").split() + ([a["id"]] if a.get("id") else [])
        if tag in _SKIP_TAGS or any(_BOILERPLATE_CLASS.search(c) for c in classes) or a.get("hidden") is not None \
                or a.get("aria-hidden") == "true":
            if tag not in _VOID:
                self.skip_tag, self.skip_depth = tag, 1
            return
        if tag in _BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")
        if tag == "a" and a.get("href"):
            self.link = [urljoin(self.base, a["href"].strip()), []]

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if self.done or not self.inside:
            return
        if self.skip_tag:
            if tag == self.skip_tag:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skip_tag = None
            return
        if tag == "a" and self.link is not None:
            self.links.append((self.link[0], " ".join("".join(self.link[1]).split())))
            self.link = None
        if tag in _BLOCK:
            self.parts.append("\n")
        if self.root_tag == tag:
            self.root_depth -= 1
            if self.root_depth == 0:
                self.done, self.inside = True, False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        if self.inside and not self.skip_tag and not self.done:
            self.parts.append(data)
            if self.link is not None:
                self.link[1].append(data)


def decode(raw: bytes, content_type: str | None = None) -> str:
    """Bytes to text using the declared charset, then the document's meta charset, then UTF-8."""
    charset = None
    if content_type and "charset=" in content_type.lower():
        charset = content_type.lower().split("charset=")[-1].split(";")[0].strip().strip('"')
    if not charset:
        m = re.search(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9_-]+)", raw[:4096], re.I)
        charset = m.group(1).decode("ascii") if m else "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def clean_text(text: str) -> str:
    """NFC, no non-breaking spaces, single spaces inside lines, no empty or boilerplate lines."""
    text = unicodedata.normalize("NFC", text).replace("\xa0", " ").replace("\u200b", "")
    lines = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        if line and not _BOILERPLATE_LINE.match(line):
            lines.append(line)
    return "\n".join(lines)


def extract_html(html: str, base_url: str = "") -> Extracted:
    """Main content as text plus its links; falls back from <main> to <article>, a content id, then <body>."""
    low = html.lower()
    if "<main" in low or 'role="main"' in low:
        root = "main"
    elif "<article" in low:
        root = "article"
    elif re.search(r'id=["\'](content|main-content|main|maincontent)["\']', low):
        root = "content"
    else:
        root = "body"
    p = _Extractor(root, base_url)
    p.feed(html)
    p.close()
    if root != "body" and not "".join(p.parts).strip():
        p = _Extractor("body", base_url)
        p.feed(html)
        p.close()
    raw_text = "".join(p.parts)
    m = _PAGE_MODIFIED.search(html)
    return Extracted(text=clean_text(raw_text), links=p.links, meta=p.meta, title=" ".join(p.title.split()),
                     page_modified=m.group(1) if m else None)


def canonical_json(obj: object, drop: tuple[str, ...] = ()) -> str:
    """Sorted keys, no whitespace; keys in `drop` removed at any depth (volatile fields such as page view counts)."""
    def strip(o: object) -> object:
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in drop}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o

    return json.dumps(strip(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


_QUOTE_MAP = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                            "\u2011": "-", "\u00a0": " ", "\u2009": " ", "\u202f": " "})


def for_match(s: str) -> str:
    """Text compared for quotes: NFKC, plain quotes and dashes, single spaces. Case and words stay as written."""
    return " ".join(unicodedata.normalize("NFKC", s).translate(_QUOTE_MAP).split())


def quote_in_text(quote: str | None, text: str, min_len: int = 12) -> bool:
    """A quote counts only if it appears verbatim in the text (spacing, quote marks and dashes aside)."""
    if not quote:
        return False
    q = for_match(quote).strip("\"' ")
    return len(q) >= min_len and q in for_match(text)


def excerpt(text: str, quote: str | None = None, width: int = 700) -> str:
    """A passage of the text around the quote, or its opening, for the detail panel."""
    flat = for_match(text)
    if quote:
        q = for_match(quote).strip("\"' ")
        i = flat.find(q) if q else -1
        if i >= 0:
            start = max(0, i - width // 3)
            end = min(len(flat), i + len(q) + width // 3)
            return ("…" if start else "") + flat[start:end] + ("…" if end < len(flat) else "")
    return flat[:width] + ("…" if len(flat) > width else "")
