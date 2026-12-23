"""Dates as publishers write them: "January 1, 2027", "Oct. 1, 2026", "Sept. 2, 2026", "1 December 2026", "11/24/2026",
"2026-12-14", RFC 822 feed dates and epoch seconds."""
from __future__ import annotations

import datetime as dt
import email.utils
import re

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
MONTH_RE = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
            r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")

_MDY = re.compile(rf"\b({MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY = re.compile(rf"\b(\d{{1,2}})\s+({MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I)
_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MD = re.compile(rf"\b({MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!,?\s*\d{{4}})", re.I)
_YEAR = re.compile(r"\b(20\d{2})\b")


def month_number(name: str) -> int | None:
    return _MONTHS.get(name.lower().rstrip("."))


def _mk(y: int, m: int | None, d: int) -> dt.date | None:
    if not m:
        return None
    if y < 100:
        y += 2000
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def parse_date(value: object) -> dt.date | None:
    """One date from a value: date, datetime, ISO text, US text, month-name text, RFC 822 or epoch seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    s = str(value).strip()
    if re.fullmatch(r"\d{9,11}", s):  # epoch seconds (Blue Cross NC's query index)
        return dt.datetime.fromtimestamp(int(s), dt.timezone.utc).date()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return _mk(int(m[1]), int(m[2]), int(m[3]))
    for rx, order in ((_MDY, "mdy"), (_DMY, "dmy"), (_SLASH, "slash")):
        m = rx.search(s)
        if m:
            if order == "mdy":
                return _mk(int(m[3]), month_number(m[1]), int(m[2]))
            if order == "dmy":
                return _mk(int(m[3]), month_number(m[2]), int(m[1]))
            return _mk(int(m[3]), int(m[1]), int(m[2]))
    try:
        parsed = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        return None
    return parsed.date() if parsed else None


def parse_http_date(value: str | None) -> dt.datetime | None:
    """A Last-Modified header as an aware UTC datetime."""
    if not value:
        return None
    try:
        d = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if d and d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d


def find_dates(text: str) -> list[tuple[dt.date, int, int]]:
    """Every full date written in the text, with its span, in order."""
    out: list[tuple[dt.date, int, int]] = []
    for m in _MDY.finditer(text):
        d = _mk(int(m[3]), month_number(m[1]), int(m[2]))
        if d:
            out.append((d, m.start(), m.end()))
    for m in _DMY.finditer(text):
        d = _mk(int(m[3]), month_number(m[2]), int(m[1]))
        if d:
            out.append((d, m.start(), m.end()))
    for m in _SLASH.finditer(text):
        d = _mk(int(m[3]), int(m[1]), int(m[2]))
        if d:
            out.append((d, m.start(), m.end()))
    for m in _ISO.finditer(text):
        d = _mk(int(m[1]), int(m[2]), int(m[3]))
        if d:
            out.append((d, m.start(), m.end()))
    return sorted(out, key=lambda t: t[1])


def date_supported(d: dt.date, text: str) -> bool:
    """True when the text states this date: written in full, or as "Month D" with the year written elsewhere."""
    if any(found == d for found, _, _ in find_dates(text)):
        return True
    years = {int(y) for y in _YEAR.findall(text)}
    if d.year not in years:
        return False
    return any(month_number(m[1]) == d.month and int(m[2]) == d.day for m in _MD.finditer(text))


def date_sentence(d: dt.date, text: str, limit: int = 300) -> str | None:
    """The sentence of the text that states this date, verbatim, or None."""
    spans = [(s, e) for found, s, e in find_dates(text) if found == d]
    if not spans and d.year in {int(y) for y in _YEAR.findall(text)}:
        spans = [(m.start(), m.end()) for m in _MD.finditer(text)
                 if month_number(m[1]) == d.month and int(m[2]) == d.day]
    if not spans:
        return None
    s, e = spans[0]
    marks = [m.end() for m in re.finditer(r"[.!?](?=\s)|\n", text[:s])]
    start = marks[-1] if marks else 0
    m = re.search(r"[.!?](?=\s|$)|\n", text[e:])
    end = e + m.end() if m else len(text)
    sentence = " ".join(text[max(start, s - limit):min(end, e + limit)].split())
    return sentence or None


def long_date(d: dt.date | None) -> str:
    """'1 January 2027', the house style for dates in sentences."""
    return f"{d.day} {MONTH_NAMES[d.month - 1]} {d.year}" if d else ""


def first_of_month(name: str, year: int | str) -> dt.date | None:
    m = month_number(name)
    return dt.date(int(year), m, 1) if m else None


def quarter_of(d: dt.date) -> int:
    return (d.month - 1) // 3 + 1


def add_months(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    last = (dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(d.day, last))


def first_monday(year: int, month: int) -> dt.date:
    d = dt.date(year, month, 1)
    return d + dt.timedelta(days=(7 - d.weekday()) % 7)
