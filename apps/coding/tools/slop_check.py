"""Slop check for the coding command center (SPEC section 0). Run it before every commit:

    .venv/bin/python apps/coding/tools/slop_check.py            the whole app and its research doc
    .venv/bin/python apps/coding/tools/slop_check.py FILE ...   just these files

Writing: the banned words, AI-style phrasing a script can spot (negation framing, colon reveals, closing lines that
start with "So", bold lead-ins in lists) and emoji, in web/src, server, ccc, build, data/cases/**/README.md,
data/changewatch/seed.json, README.md and docs/coding-command-center.md. Clinical notes (data/cases/**/notes) aren't
scanned: physicians write the way they write. "transform" is also a CSS property and a code identifier, so it only
counts in prose (Markdown and JSON); identifiers such as `.unlock(` or `_harness` don't count either.

Style, in the web app's CSS and the inline styles in its TypeScript: gradients outside legend, hatch and swatch
classes, backdrop-filter, box-shadow other than var(--float), glow and blur filters, text-shadow, border-radius above
6 px, the Inter and Geist fonts, and fonts loaded from the network.

Skips SPEC.md and this file. Exits 1 when it finds anything, and prints each hit as path:line: what.
"""
from __future__ import annotations

import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
REPO = APP.parent.parent

BANNED = [
    "delve", "crucial", "pivotal", "seamless", "empower", "unlock", "transformative", "leverage", "robust",
    "cutting-edge", "cutting edge", "game-changer", "game changer", "revolutioni", "elevate", "harness", "streamline",
    "tapestry", "testament", "landscape", "realm", "vibrant", "intricate", "underscore", "showcase", "foster", "boasts",
    "ai-powered", "actionable", "next-gen", "single pane of glass", "at a glance", "magic",
]
TOKEN = re.compile(r"(?<![\w-])(" + "|".join(re.escape(w) for w in BANNED) + r")[\w-]*", re.I)
PROSE_WORD = re.compile(r"(?<![\w-])(transform|transforms|transformed|transforming)\b", re.I)
# Clinical words that share a stem with a banned one: "elevated lactate", "ST elevation", "foster care" (a social
# history code), "Pavlik harness" (a newborn hip device), "magic mouthwash"; and CSS's orientation: landscape.
ALLOWED_TOKENS = {"elevated", "elevation", "elevations"}
NAMES_OK = re.compile(r"foster care|pavlik harness|magic mouthwash|orientation\s*:\s*landscape", re.I)
CODE_EXT = {".py", ".ts", ".tsx", ".js", ".mjs", ".css", ".sql", ".html", ".svg"}

PHRASES = [
    (re.compile(r"\bnot (just|only|merely|simply)\b", re.I), "negation framing ('not just ...')"),
    (re.compile(r"\bnothing (is|was|gets|goes)\b", re.I), "negation framing ('nothing is ...')"),
    (re.compile(r"\b(is|are|was|were|it's|isn't|aren't)\s+not\b[^.!?;:\n]{1,40}?,?\s+but\b", re.I),
     "negation framing ('not X but Y')"),
    (re.compile(r"(^|[.!?]\s+|^\s*[-*]\s+)(The (result|answer|catch|twist|bottom line|upshot|takeaway|kicker|short "
                r"version|truth|secret|difference)|Here's the thing|Bottom line|In short|The best part):\s", re.I),
     "colon reveal"),
]
SO_CLOSER = re.compile(r"^\s*So[\s,]")
BOLD_LEAD = re.compile(r"^\s*([-*+]|\d+[.)])\s+(\*\*|__)[^*_]+(\*\*|__)")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u2B50\u2B06\u2B07\u2B05\u27A1]")

GRADIENT_OK = re.compile(r"legend|hatch|swatch", re.I)
SHADOW_OK = {"none", "var(--float)"}
FONT_BAD = re.compile(r"font(-family)?\s*[:=]?[^;{}]*\b(Inter|Geist)\b")
FONT_HOSTS = re.compile(r"fonts\.(googleapis|gstatic)\.com|use\.typekit\.net|rsms\.me/inter", re.I)

SKIP_DIRS = {"node_modules", "dist", "fonts", "__pycache__", ".pytest_cache",
             "fixtures"}  # fixtures: saved copies of publishers' pages and files, which we don't write
SKIP_FILES = {"SPEC.md", "slop_check.py"}
TEXT_EXT = {".ts", ".tsx", ".js", ".mjs", ".css", ".html", ".md", ".py", ".json", ".sql", ".txt", ".svg"}
STYLE_EXT = {".css", ".ts", ".tsx", ".js", ".html"}
PROSE_EXT = {".md", ".json", ".txt"}


def targets(app: Path = APP, repo: Path = REPO) -> list[Path]:
    """The files the full check reads."""
    out: list[Path] = []
    for d in (app / "web" / "src", app / "server", app / "ccc", app / "build"):
        out += _walk(d, app)
    cases = app / "data" / "cases"
    if cases.is_dir():
        out += [p for p in cases.rglob("README.md") if "notes" not in p.relative_to(cases).parts]
    for f in (app / "data" / "changewatch" / "seed.json", app / "README.md", repo / "docs" / "coding-command-center.md"):
        if f.is_file():
            out.append(f)
    return [p for p in out if p.name not in SKIP_FILES]


def _walk(d: Path, app: Path) -> Iterator[Path]:
    if not d.is_dir():
        return
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.suffix in TEXT_EXT and not (set(p.relative_to(app).parts[:-1]) & SKIP_DIRS):
            yield p


def _identifier(line: str, m: re.Match) -> bool:
    """In code, `obj.unlock()`, `harness_x` and `unlockButton` are names, not prose."""
    token, before = m.group(0), line[m.start() - 1:m.start()]
    after = line[m.end():m.end() + 1]
    return before == "." or after == "(" or "_" in token or bool(re.search(r"[a-z][A-Z]", token))


def check_text(text: str, suffix: str) -> list[tuple[int, str]]:
    """Writing hits in one file's text: (line number, what)."""
    hits: list[tuple[int, str]] = []
    code = suffix in CODE_EXT
    lines = text.splitlines()
    for n, line in enumerate(lines, 1):
        scan = NAMES_OK.sub("", line)
        for m in TOKEN.finditer(scan):
            if m.group(0).lower() in ALLOWED_TOKENS or (code and _identifier(scan, m)):
                continue
            hits.append((n, f"banned word '{m.group(0)}'"))
        if suffix in PROSE_EXT:
            hits += [(n, f"banned word '{m.group(0)}'") for m in PROSE_WORD.finditer(line)]
        if suffix in PROSE_EXT or suffix in {".ts", ".tsx", ".html"}:
            hits += [(n, what) for rx, what in PHRASES if rx.search(line)]
        if suffix == ".md":
            if BOLD_LEAD.match(line):
                hits.append((n, "bold lead-in in a list"))
            nxt = next((x for x in lines[n:] if x.strip()), "")
            if SO_CLOSER.match(line) and (not nxt or nxt.lstrip().startswith("#")):
                hits.append((n, "closing line that starts with 'So'"))
        if EMOJI.search(line):
            hits.append((n, "emoji"))
    return hits


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


def check_style(text: str, suffix: str) -> list[tuple[int, str]]:
    """Style hits in CSS, or in TypeScript and HTML inline styles: (line number, what)."""
    hits: list[tuple[int, str]] = []
    if suffix == ".css":
        text = _strip_css_comments(text)
    selectors: list[str] = []
    for n, line in enumerate(text.splitlines(), 1):
        context = " ".join(selectors) + " " + line
        if suffix == ".css":
            for ch in re.findall(r"[{}]", line):
                if ch == "{":
                    selectors.append(line.split("{")[0])
                elif selectors:
                    selectors.pop()
        if re.search(r"gradient\(", line) and not GRADIENT_OK.search(context):
            hits.append((n, "gradient outside a legend, hatch or swatch"))
        if re.search(r"backdrop-?filter", line, re.I):
            hits.append((n, "backdrop-filter"))
        for m in re.finditer(r"(?:box-shadow|boxShadow)\s*[:=]\s*['\"`]?([^;'\"`}]+)", line):
            v = m.group(1).strip().rstrip(",").strip()
            if v and v not in SHADOW_OK and not v.startswith("${"):
                hits.append((n, f"box-shadow '{v}' (only var(--float))"))
        for m in re.finditer(r"(?:text-shadow|textShadow)\s*[:=]\s*['\"`]?([^;'\"`}]+)", line):
            if m.group(1).strip() != "none":
                hits.append((n, "text-shadow"))
        if re.search(r"(?<![\w-])filter\s*[:=][^;]*\b(drop-shadow|blur)\(", line):
            hits.append((n, "glow or blur filter"))
        for m in re.finditer(r"(?:border-radius|borderRadius|border-(?:top|bottom)-(?:left|right)-radius)\s*[:=]\s*"
                             r"['\"`]?([^;'\"`}]+)", line):
            for num, unit in re.findall(r"(\d+(?:\.\d+)?)(px|rem|em)\b", m.group(1)):
                px = float(num) * (16 if unit in ("rem", "em") else 1)
                if px > 6:
                    hits.append((n, f"border-radius {num}{unit}"))
        if FONT_BAD.search(line):
            hits.append((n, "Inter or Geist font"))
        if FONT_HOSTS.search(line):
            hits.append((n, "font loaded from the network"))
    return hits


def check_file(p: Path, root: Path = REPO) -> list[str]:
    text = p.read_text(errors="replace")
    rel = p.relative_to(root) if p.is_relative_to(root) else p
    found = check_text(text, p.suffix)
    in_web = "web" in p.parts and "src" in p.parts
    if p.suffix in STYLE_EXT and (in_web or p.suffix == ".css"):
        found += check_style(text, p.suffix)
    return [f"{rel}:{n}: {what}" for n, what in sorted(found)]


def main(argv: Iterable[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    files = [Path(a).resolve() for a in args] if args else targets()
    hits = [h for p in files if p.name not in SKIP_FILES for h in check_file(p)]
    for h in hits:
        print(h)
    print(f"slop check: {len(files)} files, {len(hits)} hit{'s' if len(hits) != 1 else ''}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
