"""Check prose and visual conventions in the revenue cycle app.

    .venv/bin/python apps/rcm/slop_check.py

Searches the app's HTML, JavaScript, CSS, Copilot rules and docs for banned words and phrases, and the CSS (and inline
styles in the JavaScript) for gradients outside data legends, backdrop-filter, coloured or wide box-shadows, corner radii
above 6 px and the Inter or Geist fonts. Exits non-zero on any hit. A person still reviews screenshots for the rest.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parents[1]
TEXT_FILES = [APP / "index.html", APP / "README.md", APP / "FABRIC_DEPLOY.md", APP / "copilot" / "rules.py", APP / "copilot" / "tools.py",
              APP / "build" / "insights.py"]
TEXT_DIRS = [APP / "assets" / "js"]
STYLE_FILES = [APP / "assets" / "rcm.css", APP / "assets" / "tab-insights.css", APP / "assets" / "tab-operations.css", APP / "assets" / "tab-intelligence.css",
               APP / "assets" / "glossary.css", APP / "assets" / "tab-explore.css", APP / "assets" / "tab-reports.css",
               APP / "assets" / "overview.css", APP / "assets" / "pipeline.css", APP / "assets" / "actions.css", APP / "assets" / "tab-briefing.css",
               APP / "assets" / "deck.css", APP / "assets" / "layout.css", APP / "assets" / "worklist.css"]
STYLE_DIRS = [APP / "assets" / "js"]
SKIP = {"vendor", "node_modules", "dist", "__pycache__"}

BANNED = [
    "delve", "crucial", "pivotal", "seamless", "empower", "unlock", "transformative", "leverage", "robust",
    "cutting-edge", "game-changer", "game changer", "revolutioni", "elevate", "harness", "streamline", "tapestry",
    "testament", "landscape", "realm", "vibrant", "intricate", "underscore", "showcase", "foster", "boasts",
    "ai-powered", "actionable", "next-gen", "single pane of glass", "at a glance", "magic",
]
WORD = re.compile(r"\b(" + "|".join(re.escape(w) for w in BANNED) + r")", re.I)
PROSE_WORD = re.compile(r"\b(transform|transforms|transformed|transforming)\b", re.I)
PHRASES = [re.compile(p, re.I) for p in [r"\bnot just\b", r"\bnot only\b.*\bbut\b", r"\bthe result:", r"\bhere's the (kicker|thing)\b"]]
GRADIENT_OK = re.compile(r"legend|ramp|swatch", re.I)


def files(items, dirs, exts):
    for f in items:
        if f.exists():
            yield f
    for d in dirs:
        for p in d.rglob("*"):
            if p.is_file() and p.suffix in exts and not (set(p.parts) & SKIP):
                yield p


def main() -> int:
    hits = []
    for p in files(TEXT_FILES, TEXT_DIRS, {".js", ".ts", ".tsx", ".html", ".md", ".py"}):
        prose = p.suffix in {".md", ".html"}
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            line = re.sub(r"https?://\S+", "", line)
            if "inflated words such as" in line:
                continue
            for m in WORD.finditer(line):
                hits.append(f"{p.relative_to(ROOT)}:{n}: banned word '{m.group(0)}'")
            if prose:
                for m in PROSE_WORD.finditer(line):
                    hits.append(f"{p.relative_to(ROOT)}:{n}: banned word '{m.group(0)}'")
            for rx in PHRASES:
                if rx.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{n}: banned phrase '{rx.pattern}'")
    for p in files(STYLE_FILES, STYLE_DIRS, {".css", ".js", ".ts", ".tsx"}):
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            where = f"{p.relative_to(ROOT)}:{n}"
            if re.search(r"gradient\(", line) and not GRADIENT_OK.search(line):
                hits.append(f"{where}: gradient outside a data legend")
            if "backdrop-filter" in line:
                hits.append(f"{where}: backdrop-filter")
            for m in re.finditer(r"box-shadow\s*:\s*([^;\"'`]+)", line):
                v = m.group(1).strip()
                if v not in ("none", "var(--float)", "var(--shadow)") and not v.startswith("inset"):
                    hits.append(f"{where}: box-shadow '{v}'")
            for m in re.finditer(r"border-radius\s*:\s*(\d+(?:\.\d+)?)px", line):
                if float(m.group(1)) > 6:
                    hits.append(f"{where}: border-radius {m.group(1)}px")
            if re.search(r"font-family[^;]*\b(Inter|Geist)\b", line):
                hits.append(f"{where}: Inter or Geist font")
    for h in hits:
        print(h)
    print(f"slop check: {len(hits)} hit{'s' if len(hits) != 1 else ''}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
