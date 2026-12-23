#!/usr/bin/env python3
"""Baseline values of the revenue cycle app (apps/rcm), read in headless Chrome and checked against a saved copy.

    .venv/bin/python apps/rcm/tests/baseline.py capture [URL]   # read every value and write apps/rcm/tests/baseline.json
    .venv/bin/python apps/rcm/tests/baseline.py check [URL]     # read them again from the app at URL and list each difference

URL defaults to http://127.0.0.1:8773/, the local server (.venv/bin/python apps/rcm/copilot/server.py). Every value is
read through the app itself: window.RCM.DATA (assets/data.js), its public objects (RCMPipeline, RCMActions, RCMReports,
RCMDeck), the server API calls it makes, the files it downloads and the text it shows. The probes below hold the
readers; each value records the probe that produced it. Capture a local baseline before comparing changes.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import io
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    from playwright.async_api import TimeoutError as PlaywrightTimeout
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover
    sys.exit("Playwright is missing. Install it with .venv/bin/pip install playwright")
try:
    import openpyxl
except ImportError:  # pragma: no cover
    sys.exit("openpyxl is missing. Install it with .venv/bin/pip install openpyxl")

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "baseline.json"
DEFAULT_URL = "http://127.0.0.1:8773/"
VIEWPORT = {"width": 1440, "height": 900}
TABS = ["overview", "briefing", "insights", "operations", "oi", "intelligence", "explore", "reports", "ask"]
WAIT_MS = 20_000          # the longest any single wait for the page may take
PROBE_LIMIT_S = 240       # the longest one probe may run

# Helpers every page gets before its own scripts run: text readers, a record of the last DOM change (for settle()),
# and the checks used after leaving Present or the appendix.
INIT_JS = r"""
(() => {
  window.__blMut = performance.now();
  new MutationObserver(() => { window.__blMut = performance.now(); })
    .observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  const T = (el) => (el ? String(el.innerText != null ? el.innerText : el.textContent).replace(/\s+/g, " ").trim() : null);
  const TC = (el) => (el ? String(el.textContent).replace(/\s+/g, " ").trim() : null);
  window.__bl = {
    T, TC,
    QA: (sel, root) => Array.from((root || document).querySelectorAll(sel)),
    // a figure and its unit in separate children ("50.4" and a "days" span) read as "50.4 days"
    parts: (el) => (el ? Array.from(el.childNodes).map((n) => String(n.textContent).replace(/\s+/g, " ").trim()).filter(Boolean).join(" ") : null),
    // text of an element without one labeled child (the "Ties to the dashboard" or "Totals check" tag)
    without(el, sel) { if (!el) return null; const c = el.cloneNode(true); c.querySelectorAll(sel).forEach((x) => x.remove()); return TC(c); },
    // the id of the element matching sel that spans the middle of the window
    at(sel) {
      const y = innerHeight / 2;
      const hit = Array.from(document.querySelectorAll(sel)).find((s) => { const r = s.getBoundingClientRect(); return r.top <= y && r.bottom >= y; });
      return hit ? hit.id || hit.className : null;
    },
    // anything a full-window mode can leave behind once it is closed
    leftBehind() {
      const out = [];
      if (document.fullscreenElement) out.push("fullscreen");
      const de = document.documentElement;
      if (de.style.overflow === "hidden" || getComputedStyle(de).overflow === "hidden") out.push("page scroll locked");
      if (getComputedStyle(document.body).overflow === "hidden") out.push("body scroll locked");
      if (document.querySelector(".br-presenting")) out.push("Present still on");
      if (document.querySelector(".dk-root")) out.push("appendix still open");
      const vw = innerWidth, vh = innerHeight;
      document.querySelectorAll("body *").forEach((el) => {
        const cs = getComputedStyle(el);
        if (cs.position !== "fixed" || cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) return;
        const r = el.getBoundingClientRect();
        if (r.width * r.height > 0.4 * vw * vh) out.push("layer over the page: " + (el.id ? "#" + el.id : "." + String(el.className).trim().split(/\s+/).join(".")));
      });
      return out.length ? out.join("; ") : "none";
    },
  };
})();
"""


class Failure(Exception):
    """A probe could not read what it needed from the page."""


def lead_number(text):
    """The figure at the start of a label such as '511 actions' or '$38.3M at stake'."""
    m = re.match(r"\s*([-−]?\$?[\d][\d,]*(?:\.\d+)?[KMB%]?)", text or "")
    return m.group(1) if m else text


# --- one browser page ----------------------------------------------------------------------------------------------------
class Page:
    def __init__(self, run: "Run", context, pw):
        self.run, self.context, self.pw = run, context, pw
        self.errors: list[str] = []
        self.requests: dict = {}
        self.net_at = time.monotonic()
        pw.on("console", self._console)
        pw.on("pageerror", lambda e: self.errors.append(f"Uncaught {e}"[:400]))
        pw.on("request", self._started)
        pw.on("requestfinished", self._ended)
        pw.on("requestfailed", self._ended)

    def _console(self, msg):
        if msg.type == "error":
            self.errors.append(msg.text[:400])

    def _started(self, req):
        self.requests[req] = time.monotonic()
        self.net_at = time.monotonic()

    def _ended(self, req):
        self.requests.pop(req, None)
        self.net_at = time.monotonic()

    def take_errors(self) -> list[str]:
        out, self.errors = self.errors, []
        return out

    async def open(self, hash_: str):
        await self.pw.goto(self.run.at(hash_), wait_until="load", timeout=WAIT_MS * 2)

    async def js(self, expr: str, arg=None):
        return await self.pw.evaluate(expr, arg)

    async def until(self, expr: str, arg=None, what: str = "", timeout: int = WAIT_MS):
        try:
            await self.pw.wait_for_function(expr, arg=arg, timeout=timeout, polling=100)
        except PlaywrightTimeout:
            raise Failure(f"timed out waiting for {what or expr[:90]}") from None

    async def pause(self, seconds: float):
        await asyncio.sleep(seconds)

    async def settle(self, quiet: float = 0.5, cap: float = 12.0) -> bool:
        """Waits until the page has sent no request and changed no element for `quiet` seconds and the scroll holds."""
        start, last_y = time.monotonic(), None
        await asyncio.sleep(0.15)
        while True:
            now = time.monotonic()
            busy = any(now - t < 8 for t in self.requests.values())
            dom_ms, y = await self.pw.evaluate("() => [performance.now() - (window.__blMut || 0), Math.round(scrollY)]")
            if not busy and now - self.net_at >= quiet and dom_ms >= quiet * 1000 and y == last_y:
                return True
            if now - start > cap:
                return False
            last_y = y
            await asyncio.sleep(0.1)

    async def download(self, click, timeout: int = 60_000):
        """Runs click() (the app's own export button) and returns (suggested file name, bytes) of the file it saves."""
        async with self.pw.expect_download(timeout=timeout) as info:
            await click()
        dl = await info.value
        failure = await dl.failure()
        if failure:
            raise Failure(f"the download of {dl.suggested_filename} failed: {failure}")
        path = Path(await dl.path())
        data = path.read_bytes()
        with contextlib.suppress(OSError):
            path.unlink()
        return dl.suggested_filename, data


# --- one run: the browser, the values read and the probes that failed --------------------------------------------------
class Run:
    def __init__(self, url: str):
        self.url = (url if "://" in url else f"http://{url}").split("#")[0]
        if self.url.count("/") == 2:
            self.url += "/"
        self.values: dict[str, dict] = {}
        self.failed: dict[str, str] = {}
        self.timing: dict[str, float] = {}
        self.meta: dict = {}
        self.browser = None
        self.sem: asyncio.Semaphore | None = None
        self.downloads = HERE / f".downloads-{os.getpid()}"

    def at(self, hash_: str) -> str:
        return self.url + (hash_ or "")

    @contextlib.asynccontextmanager
    async def page(self, hash_: str | None = "", theme: str = "light"):
        async with self.sem:
            context = await self.browser.new_context(viewport=VIEWPORT, color_scheme=theme, accept_downloads=True)
            await context.add_init_script(INIT_JS)
            pw = await context.new_page()
            pw.set_default_timeout(WAIT_MS)
            page = Page(self, context, pw)
            try:
                if hash_ is not None:
                    await page.open(hash_)
                yield page
            finally:
                await context.close()


class Recorder:
    """What a probe writes to: each value under its key, with a note on how it was read."""

    def __init__(self, run: Run, group: str):
        self.run, self.group = run, group

    def put(self, key: str, value, how: str, tol: float | None = None, detail=None):
        entry = {"value": value, "how": how, "group": self.group}
        if tol is not None:
            entry["tol"] = tol
        if detail:
            entry["detail"] = detail
        self.run.values[key] = entry

    def page(self, hash_: str | None = "", theme: str = "light"):
        return self.run.page(hash_, theme)


PROBES: dict = {}   # group name -> probe, in the order they start


def probe(name: str):
    def register(fn):
        PROBES[name] = fn
        return fn
    return register


async def together(jobs):
    """Runs (label, coroutine) pairs side by side and lets every one finish before reporting the ones that failed."""
    results = await asyncio.gather(*(job for _, job in jobs), return_exceptions=True)
    failed = [f"{label}: {r}" for (label, _), r in zip(jobs, results) if isinstance(r, BaseException)]
    if failed:
        raise Failure("; ".join(failed))


# =========================================================================================================================
# Probes. Each one opens its own pages (a fresh browser context, so no saved state carries over) and records its keys.
# They run in parallel; the order here is the order they start, longest first.
# =========================================================================================================================

# --- console errors on every tab, light and dark -------------------------------------------------------------------------
@probe("console")
async def console_errors(rec: Recorder):
    await together([("light", console_pass(rec, "light")), ("dark", console_pass(rec, "dark"))])


async def console_pass(rec: Recorder, theme: str):
    async with rec.page(None, theme=theme) as p:
        for i, tab in enumerate(TABS):
            if i == 0:
                await p.open(f"#{tab}")
            else:
                await p.js("(h) => { location.hash = h; }", f"#{tab}")
            await p.settle(quiet=0.6, cap=15)
            await p.js("() => window.scrollTo(0, document.documentElement.scrollHeight)")
            await p.settle(quiet=0.3, cap=5)
            await p.js("() => window.scrollTo(0, 0)")
            await p.settle(quiet=0.3, cap=5)
            if i == 0:
                rec.put(f"console.{theme}.theme", await p.js("() => document.documentElement.getAttribute('data-theme')"),
                        f"A fresh browser that prefers the {theme} color scheme: html[data-theme] after the first load")
            errs = p.take_errors()
            how = (f"{theme.capitalize()} theme, one page: console errors and uncaught exceptions while #{tab} "
                   + ("loads" if i == 0 else "opens by its hash") + " and the page is scrolled to the end and back")
            rec.put(f"console.{theme}.{tab}.errors", len(errs), how, detail=errs)


# --- the Briefing: the top band, Present and the appendix ------------------------------------------------------------------
@probe("briefing")
async def briefing(rec: Recorder):
    async with rec.page("#briefing") as p:
        await p.until("""() => { const v = document.querySelector('#brApp [data-band] [data-k="at_risk"] [data-v]');
                          return !!v && v.textContent.trim().length > 1; }""", what="the Briefing's band of numbers")
        await p.settle()
        band = await p.js(r"""() => __bl.QA('#brApp [data-band] .br-num').map((b) => ({ id: b.dataset.k,
            label: __bl.T(b.querySelector('.br-num-label')), shown: __bl.T(b.querySelector('[data-v]')),
            delta: __bl.T(b.querySelector('.br-num-delta')), note: __bl.T(b.querySelector('.br-num-bench')) }))""")
        rec.put("briefing.band.count", len(band), "#briefing: buttons in the band of headline numbers ([data-band] .br-num)")
        for b in band:
            where = f"#briefing, band button [data-k={b['id']}] ({b['label']})"
            rec.put(f"briefing.band.{b['id']}.shown", b["shown"], f"{where}: the number as shown ([data-v])")
            rec.put(f"briefing.band.{b['id']}.delta", b["delta"] or None, f"{where}: the line under the number (.br-num-delta)")
            rec.put(f"briefing.band.{b['id']}.note", b["note"] or None, f"{where}: the benchmark or note line (.br-num-bench)")
        p.take_errors()
        await present(rec, p)
        await appendix(rec, p)
        errs = p.take_errors()
        rec.put("briefing.present_and_appendix.errors", len(errs),
                "#briefing: console errors and uncaught exceptions while Present and the appendix are opened, stepped through and left",
                detail=errs)


COUNTER = "(sel) => __bl.T(document.querySelector(sel))"


async def walk(p: Page, counter_sel: str):
    """Presses the right arrow from the first step to one past the last; returns (N from '1 / N', distinct counters seen)."""
    first = await p.js(COUNTER, counter_sel)
    m = re.match(r"\s*1\s*/\s*(\d+)", first or "")
    if not m:
        raise Failure(f"the counter {counter_sel} reads {first!r}, expected '1 / N'")
    total, seen = int(m.group(1)), {first}
    for _ in range(total):
        await p.pw.keyboard.press("ArrowRight")
        await p.pause(0.25)
        seen.add(await p.js(COUNTER, counter_sel))
    return total, len(seen)


PRESENTING = "!!document.querySelector('#brApp.br-presenting')"


async def present(rec: Recorder, p: Page):
    presenting, left = f"() => {PRESENTING}", f"() => !{PRESENTING}"
    await p.js("() => window.scrollTo(0, 0)")
    await p.settle(quiet=0.3)
    await p.pw.click("#brApp [data-present]")
    await p.until(presenting, what="Present to start")
    await p.pause(0.4)
    total, seen = await walk(p, "#brApp [data-count]")
    rec.put("briefing.present.steps", total, "#briefing, Present clicked: N in the step counter '1 / N' ([data-count])")
    rec.put("briefing.present.walk", seen, "Present: distinct step counters seen pressing the right arrow from the first step to one past the last")
    await p.pw.keyboard.press("Escape")
    await p.until(left, what="Present to close on Escape")
    await p.pause(0.6)
    await p.settle(quiet=0.4)
    rec.put("briefing.present.escape.lands_on", await p.js("() => __bl.at('#brApp .br-slide')"),
            "Present left with Escape on the last step: id of the Briefing section in the middle of the window")
    rec.put("briefing.present.escape.left_behind", await p.js("() => __bl.leftBehind()"),
            "After leaving Present with Escape: fullscreen, a locked page scroll, a layer over the page, or Present or the appendix still open ('none' when clean)")

    await p.js("() => window.scrollTo(0, 0)")
    await p.settle(quiet=0.3)
    before = await p.js("() => Math.round(scrollY)")
    await p.pw.click("#brApp [data-present]")
    await p.until(presenting, what="Present to start again")
    await p.pause(0.4)
    await p.pw.click("#brApp [data-exit]")
    await p.until(left, what="Present to close with its Leave button")
    await p.pause(0.6)
    await p.settle(quiet=0.4)
    after = await p.js("() => Math.round(scrollY)")
    rec.put("briefing.present.leave_button.scroll_restored", abs(after - before) <= 2,
            "Present opened at the top of the Briefing and left with its Leave button on the first step: the page is back at the same scroll position")
    rec.put("briefing.present.leave_button.left_behind", await p.js("() => __bl.leftBehind()"),
            "After leaving Present with its Leave button: what is left behind ('none' when clean)")


async def appendix(rec: Recorder, p: Page):
    open_ = "() => !!document.querySelector('.dk-root')"
    closed = "() => !document.querySelector('.dk-root')"
    await p.js("() => window.scrollTo(0, 0)")
    await p.settle(quiet=0.3)
    before = await p.js("() => Math.round(scrollY)")
    await p.pw.click("#brApp [data-appendix]")
    await p.until(open_, what="the appendix to open")
    await p.pause(0.5)
    total, seen = await walk(p, ".dk-root .dk-count")
    rec.put("briefing.appendix.slides", total, "#briefing, 'Appendix: senior leadership detail' clicked: N in the slide counter '1 / N' (.dk-count)")
    rec.put("briefing.appendix.walk", seen, "Appendix: distinct slide counters seen pressing the right arrow from the first slide to one past the last")
    await p.pw.keyboard.press("Escape")
    await p.until(closed, what="the appendix to close on Escape")
    await p.pause(0.6)
    await p.settle(quiet=0.4)
    after = await p.js("() => Math.round(scrollY)")
    rec.put("briefing.appendix.escape.scroll_restored", abs(after - before) <= 2,
            "Appendix opened by its button at the top of the Briefing, stepped to the end and left with Escape: the page is back at the same scroll position")
    rec.put("briefing.appendix.escape.left_behind", await p.js("() => __bl.leftBehind()"),
            "After leaving the appendix with Escape: what is left behind ('none' when clean)")

    await p.js("() => { const s = document.getElementById('br-cash'); if (s) s.scrollIntoView({ block: 'start' }); }")
    await p.settle(quiet=0.3)
    before = await p.js("() => Math.round(scrollY)")
    await p.js("() => window.RCMDeck.open()")
    await p.until(open_, what="RCMDeck.open() to open the appendix")
    await p.pause(0.5)
    await p.pw.click(".dk-root [data-leave-deck]")
    await p.until(closed, what="the appendix to close with its Leave button")
    await p.pause(0.6)
    await p.settle(quiet=0.4)
    after = await p.js("() => Math.round(scrollY)")
    rec.put("briefing.appendix.leave_button.scroll_restored", before > 0 and abs(after - before) <= 2,
            "Appendix opened with RCMDeck.open() while scrolled to the cash section (#br-cash) and left with its Leave button: the page is back at the same scroll position")
    rec.put("briefing.appendix.leave_button.left_behind", await p.js("() => __bl.leftBehind()"),
            "After leaving the appendix with its Leave button: what is left behind ('none' when clean)")


# --- Reports: page counts and three Excel workbooks ------------------------------------------------------------------------
XLSX_REPORTS = ["atb", "appeals", "scorecard"]   # a sheet per group, a listing from the server, a values sheet

REPORT_STATE = r"""(title) => {
  const app = document.getElementById('repApp');
  const h = app && app.querySelector('.rep-vtitle h2');
  const pinfo = (app && __bl.T(app.querySelector('[data-pinfo]'))) || '';
  const note = app && app.querySelector('[data-note]');
  const noteText = note && !note.hidden ? __bl.T(note) : '';
  const slots = app ? app.querySelectorAll('.rep-desk .rep-slot').length : 0;
  const print = app && app.querySelector('[data-act=print]');
  const ready = !!h && __bl.TC(h) === title && !!pinfo && !!print && !print.disabled && !/Loading/.test(noteText) && slots > 0;
  return { ready, pinfo, slots, note: noteText };
}"""


@probe("reports")
async def reports(rec: Recorder):
    async with rec.page("#reports") as p:
        await p.until("() => !!window.RCMReports && !!document.querySelector('#rep-library .rep-cat')", what="the report library")
        reps = await p.js("() => RCMReports.list()")
        rec.put("reports.count", len(reps), "#reports: RCMReports.list().length")
        for r in reps:
            await p.js("(id) => { location.hash = '#rep-' + id; }", r["id"])
            st = await report_ready(p, r["title"])
            rec.put(f"reports.{r['id']}.pages", st["slots"],
                    f"#rep-{r['id']} ({r['title']}) with its default parameters: pages laid out (.rep-desk .rep-slot), once any listing from the server has loaded")
            rec.put(f"reports.{r['id']}.page_info", st["pinfo"], f"#rep-{r['id']}: the page count and paper line beside the buttons ([data-pinfo])")
            if r["id"] in XLSX_REPORTS:
                name, data = await p.download(lambda: p.pw.click("#repApp [data-act=xlsx]"))
                wb = openpyxl.load_workbook(io.BytesIO(data))
                rec.put(f"reports.{r['id']}.xlsx.file", name, f"#rep-{r['id']}, 'Download for Excel' clicked: the file name the app gives the workbook")
                rec.put(f"reports.{r['id']}.xlsx.sheets", [ws.title for ws in wb.worksheets],
                        f"#rep-{r['id']}, 'Download for Excel': sheet names of the downloaded workbook, read with openpyxl")
                for ws in wb.worksheets:
                    rec.put(f"reports.{r['id']}.xlsx.rows[{ws.title}]", ws.max_row,
                            f"#rep-{r['id']} workbook, sheet {ws.title}: rows used (max_row), title and note lines included")
        errs = p.take_errors()
        rec.put("reports.errors", len(errs), "#reports: console errors and uncaught exceptions while every report is opened and three are exported", detail=errs)


async def report_ready(p: Page, title: str) -> dict:
    last, same, start = None, 0, time.monotonic()
    while time.monotonic() - start < 45:
        st = await p.js(REPORT_STATE, title)
        if st["ready"]:
            same = same + 1 if st == last else 0
            if same >= 2:
                return st
        last = st
        await p.pause(0.1)
    raise Failure(f"the report {title!r} did not finish laying out its pages (last state {last})")


# --- Explore: every saved view, three cells drilled to the server, one CSV ---------------------------------------------------
# (key, saved view, row label, column label or None for the row's Total, download the CSV)
CELLS = [
    ("atb.medicare.91-120", "atb", "Medicare", "91–120", False),
    ("denials-owner.billing.preventable", "denials-owner", "Billing", "Preventable", True),
    ("work-aging.denials.total", "work-aging", "Denials", None, False),
]

GRAND = r"""() => {
  const g = document.querySelector('#exApp .xp-table tfoot tr.xp-grand');
  const tds = g ? g.querySelectorAll('td') : [];
  const note = __bl.T(document.querySelector('#exApp .xp-pfoot .xp-note')) || '';
  const m = note.match(/([\d,]+) rows? shown/);
  return { total: tds.length ? __bl.T(tds[tds.length - 1]) : null, rows: m ? Number(m[1].replace(/,/g, '')) : null,
           tie: __bl.without(document.querySelector('#exApp .xp-pfoot .xp-tie'), '.xp-k') };
}"""

CELL = r"""([row, col]) => {
  const t = document.querySelector('#exApp .xp-table');
  const rows = Array.from(t.querySelectorAll('tbody tr.xp-r'));
  const ri = rows.findIndex((r) => __bl.TC(r.querySelector('.xp-name')) === row);
  if (ri < 0) return { err: `row ${row} is not in the pivot` };
  const tds = rows[ri].querySelectorAll('td.xp-c');
  let ci = tds.length - 1;
  if (col != null) {
    const heads = Array.from(t.querySelectorAll('thead tr.xp-h2 th')).map((th) => __bl.TC(th));
    ci = heads.indexOf(col);
    if (ci < 0) return { err: `column ${col} is not in ${heads.join(', ')}` };
  }
  return { ri, ci };
}"""


@probe("explore")
async def explore(rec: Recorder):
    async with rec.page("#explore") as p:
        await p.until("() => !!document.querySelector('#exApp .xp-side [data-a=preset]') && !!document.querySelector('#exApp .xp-table tfoot tr.xp-grand')",
                      what="Explore and its saved views")
        await p.settle(quiet=0.3)
        views = await p.js("() => __bl.QA('#exApp .xp-side [data-a=preset]').map((b) => ({ id: b.dataset.v, label: __bl.T(b.querySelector('.xp-item-t')) }))")
        rec.put("explore.saved_views.count", len(views), "#explore: saved views listed in the side panel (.xp-side [data-a=preset])")
        rec.put("explore.saved_views.ids", [v["id"] for v in views], "#explore: the saved views' ids in side-panel order (data-v)")
        for v in views:
            await open_view(p, v["id"])
            g = await p.js(GRAND)
            where = f"#explore, saved view {v['label']} clicked in the side panel"
            rec.put(f"explore.view.{v['id']}.grand_total", g["total"], f"{where}: the Total cell of the Grand total row")
            rec.put(f"explore.view.{v['id']}.exact", await grand_tooltip(p),
                    f"{where}: the tooltip over that cell, the exact grand total and what it covers")
            rec.put(f"explore.view.{v['id']}.rows", g["rows"], f"{where}: N in 'N rows shown' under the pivot")
            rec.put(f"explore.view.{v['id']}.tie", g["tie"], f"{where}: the 'Ties to the dashboard' sentence under the pivot (null when the view has none)")
        for key, view, row, col, want_csv in CELLS:
            await drill(rec, p, key, next(v for v in views if v["id"] == view), row, col, want_csv)
        errs = p.take_errors()
        rec.put("explore.errors", len(errs), "#explore: console errors and uncaught exceptions while the saved views open and the cells drill to their rows", detail=errs)


async def open_view(p: Page, view_id: str):
    await p.pw.click(f'#exApp .xp-side [data-a=preset][data-v="{view_id}"]')
    await p.until("""(id) => { const b = document.querySelector(`#exApp .xp-side [data-a=preset][data-v="${id}"]`);
                      return !!b && b.classList.contains('on') && !!document.querySelector('#exApp .xp-table tfoot tr.xp-grand'); }""",
                  view_id, what=f"the saved view {view_id}")
    await p.settle(quiet=0.2)


async def grand_tooltip(p: Page) -> str:
    await p.pw.mouse.move(2, 2)
    await p.until("() => !document.getElementById('tooltip').classList.contains('on')", what="the tooltip to hide")
    await p.pw.locator("#exApp .xp-table tfoot tr.xp-grand td").last.hover()
    await p.until("() => { const t = document.getElementById('tooltip'); return t.classList.contains('on') && /Grand total/.test(t.textContent); }",
                  what="the grand total tooltip")
    rows = await p.js("() => __bl.QA('#tooltip .tt-row').map((r) => `${(r.firstChild && r.firstChild.textContent || '').trim()} ${__bl.TC(r.querySelector('b'))}`)")
    await p.pw.mouse.move(2, 2)
    return "; ".join(rows)


async def drill(rec: Recorder, p: Page, key: str, view: dict, row: str, col: str | None, want_csv: bool):
    await open_view(p, view["id"])
    pos = await p.js(CELL, [row, col])
    if "err" in pos:
        raise Failure(f"{view['label']}: {pos['err']}")
    cell = p.pw.locator("#exApp .xp-table tbody tr.xp-r").nth(pos["ri"]).locator("td.xp-c").nth(pos["ci"])
    shown = ((await cell.text_content()) or "").strip()
    async with p.pw.expect_response(lambda r: "/api/explore/rows" in r.url and r.request.method == "POST", timeout=WAIT_MS) as info:
        await cell.click()
    resp = await info.value
    body = json.loads(resp.request.post_data or "{}")
    data = await resp.json()
    await p.until("() => !!document.querySelector('#exApp .xp-detail .xp-d-sum')", what="the rows panel")
    await p.settle(quiet=0.3)
    panel = await p.js("""() => { const c = document.querySelector('#exApp .xp-detail .xp-check');
        return { title: __bl.T(document.querySelector('#exApp .xp-detail h3')),
                 check: c ? (c.classList.contains('ok') ? 'ok: ' : 'off: ') + __bl.without(c, '.xp-k') : null }; }""")
    where = f"#explore, saved view {view['label']}, row {row}, {'column ' + col if col else 'Total column'}"
    request = {k: body[k] for k in ("cube", "filters", "flag") if body.get(k) is not None}
    rec.put(f"explore.cell.{key}.shown", shown, f"{where}: the cell as shown in the pivot")
    rec.put(f"explore.cell.{key}.request", json.dumps(request, sort_keys=True, ensure_ascii=False),
            f"{where}, clicked: cube, filters and flag of the POST /api/explore/rows the app sent")
    rec.put(f"explore.cell.{key}.count", data.get("total"), f"{where}, clicked: total in the server's reply")
    for name, value in sorted((data.get("sums") or {}).items()):
        rec.put(f"explore.cell.{key}.sum.{name}", None if value is None else round(value, 2),
                f"{where}, clicked: sums.{name} in the server's reply, rounded to cents", tol=0.011)
    rec.put(f"explore.cell.{key}.panel", panel["title"], f"{where}, clicked: the title of the rows panel")
    rec.put(f"explore.cell.{key}.totals_check", panel["check"], f"{where}, clicked: the rows panel's Totals check, ok or off and its text")
    if not want_csv:
        return
    btn = "#exApp .xp-detail [data-a=d-csv]"
    await p.until(f"() => {{ const b = document.querySelector('{btn}'); return !!b && !b.disabled; }}", what="the CSV button")

    async def click_csv():
        await p.pw.click(btn)
        go = p.pw.locator("#exApp [data-a=d-csv-go]")
        if await go.count():
            await go.click()
    name, raw = await p.download(click_csv)
    text = raw.decode("utf-8-sig")
    _, _, table = text.partition("\r\n\r\n")
    records = [r for r in csv.reader(io.StringIO(table, newline="")) if any(x.strip() for x in r)]
    rec.put(f"explore.cell.{key}.csv_rows", max(0, len(records) - 1),
            f"{where}, 'Download every row (CSV)' in the rows panel: data rows in the file, after its header block and the column row")
    rec.put(f"explore.cell.{key}.csv_file", name, f"{where}: the file name the app gives the CSV")


# --- deep links: every hash route and section prefix core.js supports ---------------------------------------------------------
SHARED_VIEW = "#ex-eyJjIjoiZGVuaWFscyIsInIiOlsiaG9zcGl0YWwiLCJjYXRlZ29yeSJdLCJrIjoiZmlzY2FsX3llYXIiLCJtIjoiZGVuaWVkIiwibiI6IkRlbmlhbHMgYnkgaG9zcGl0YWwifQ"
# (key label, hash, kind, target element id)
DEEP_LINKS = [
    ("(no hash)", "", "view", None),
    *[(f"#{v}", f"#{v}", "view", None) for v in TABS],
    ("#no-such-page", "#no-such-page", "view", None),
    ("#ins-revenue", "#ins-revenue", "section", "ins-revenue"),
    ("#ins-benchmarks", "#ins-benchmarks", "section", "ins-benchmarks"),
    ("#ops-today", "#ops-today", "section", "ops-today"),
    ("#ops-auth", "#ops-auth", "section", "ops-auth"),
    ("#ops-actions", "#ops-actions", "section", "ops-actions"),
    ("#int-warnings", "#int-warnings", "section", "int-warnings"),
    ("#int-cash", "#int-cash", "section", "int-cash"),
    ("#ov-predict", "#ov-predict", "section", "ov-predict"),
    ("#ov-plain", "#ov-plain", "section", "ov-plain"),
    ("#br-money", "#br-money", "section", "br-money"),
    ("#br-decisions", "#br-decisions", "section", "br-decisions"),
    ("#act-escalate-loc", "#act-escalate-loc", "section", "act-escalate-loc"),
    ("#finding-western-ed-eligibility", "#finding-western-ed-eligibility", "section", "finding-western-ed-eligibility"),
    ("#finding-upcoming-auth", "#finding-upcoming-auth", "section", "finding-upcoming-auth"),
    ("#finding-uhcma-level-of-care", "#finding-uhcma-level-of-care", "section", "finding-uhcma-level-of-care"),
    ("#finding-ma-vs-tm", "#finding-ma-vs-tm", "section", "finding-ma-vs-tm"),
    ("#ex-atb", "#ex-atb", "explore", None),
    ("#ex-(shared link, Denials by hospital)", SHARED_VIEW, "explore", None),
    ("#rep-library", "#rep-library", "report", None),
    ("#rep-atb", "#rep-atb", "report", None),
    ("#rep-appeals", "#rep-appeals", "report", None),
]

LANDING = r"""([kind, target]) => {
  const view = document.documentElement.getAttribute('data-view');
  const main = view ? document.getElementById('view-' + view) : null;
  const out = { view: main && !main.hidden ? view : view ? view + ' (hidden)' : null, lands: null };
  if (kind === 'section') {
    const el = document.getElementById(target);
    if (!el) out.lands = 'absent';
    else {
      const r = el.getBoundingClientRect();
      out.lands = !(r.width || r.height) ? 'hidden' : r.top < innerHeight && r.bottom > 0 ? 'in view' : 'off screen';
    }
  } else if (kind === 'explore') {
    const g = document.querySelector('#exApp .xp-table tfoot tr.xp-grand');
    const tds = g ? g.querySelectorAll('td') : [];
    out.lands = [__bl.T(document.querySelector('#exApp .xp-trail .xp-root')), __bl.T(document.querySelector('#exApp .xp-table thead .xp-corner')),
                 tds.length ? __bl.T(tds[tds.length - 1]) : null].join(' | ');
  } else if (kind === 'report') {
    const lib = document.getElementById('rep-library');
    const h = document.querySelector('#repApp .rep-view:not([hidden]) .rep-vtitle h2');
    out.lands = lib && !lib.hidden ? 'Report library' : h ? __bl.TC(h) : 'nothing open';
  }
  return out;
}"""


@probe("deeplinks")
async def deeplinks(rec: Recorder):
    await together([(link[0], deeplink(rec, *link)) for link in DEEP_LINKS])


async def deeplink(rec: Recorder, label: str, hash_: str, kind: str, target: str | None):
    async with rec.page(hash_) as p:
        if kind == "explore":
            await p.until("() => !!document.querySelector('#exApp .xp-table tfoot tr.xp-grand')", what=f"Explore to open {label}")
        elif kind == "report":
            await p.until("() => !!document.querySelector('#rep-library .rep-cat, #repApp .rep-slot')", what=f"Reports to open {label}")
        await p.settle(quiet=0.5, cap=15)
        st = await p.js(LANDING, [kind, target])
        errs = p.take_errors()
        key = f"deeplink[{label}]"
        url = f"URL{hash_}" if hash_ else "the URL with no hash"
        rec.put(f"{key}.view", st["view"], f"Fresh load of {url}: the view showing (html[data-view], its <main> not hidden)")
        if kind == "section":
            rec.put(f"{key}.lands", st["lands"], f"Fresh load of {url}, once the page settles: whether #{target} is in the window, off screen or absent")
        elif kind == "explore":
            rec.put(f"{key}.lands", st["lands"], f"Fresh load of {url}: the view name in the drill path, the row fields and the grand total")
        elif kind == "report":
            rec.put(f"{key}.lands", st["lands"], f"Fresh load of {url}: the report library, or the title of the report that opened")
        rec.put(f"{key}.errors", len(errs), f"Fresh load of {url}: console errors and uncaught exceptions until the page settles", detail=errs)


# --- Operations: the account pipeline, the work list summary and the action center --------------------------------------------
WORKLIST_KEYS = [("item", "items"), ("at stake", "at_stake"), ("expected value", "expected_value"), ("due within 7 days", "due_7d")]
ACTION_KEYS = ["actions", "accounts", "at_stake", "expected_recovery", "staff_hours"]


@probe("operations")
async def operations(rec: Recorder):
    # today's work list is on Operational Intelligence (#oi); the pipeline and the action center are on Operations
    async with rec.page("#oi") as p:
        await p.until("() => !!document.querySelector('#opsWlFig [data-wl-sum] b')", what="the work list")
        await p.settle(quiet=0.5, cap=15)
        wl = await p.js("() => __bl.QA('#opsWlFig [data-wl-sum] > span').map((s) => [__bl.T(s), __bl.T(s.querySelector('b'))])")
        found = {}
        for text, figure in wl:
            words = text[len(figure or ""):].strip().lower()
            for start, name in WORKLIST_KEYS:
                if words.startswith(start):
                    found[name] = figure
        for start, name in WORKLIST_KEYS:
            rec.put(f"operations.worklist.{name}", found.get(name),
                    f"#oi, today's work list with no filters: the bold figure before '{start}' in the summary line ([data-wl-sum])")
        oi_errs = p.take_errors()
    async with rec.page("#operations") as p:
        await p.until("""() => !!window.RCMPipeline && !!document.querySelector('#opsPipeline .pl-caption')
                          && !!document.querySelector('#opsActions .ac-strip')""",
                      what="the pipeline and the action center")
        await p.settle(quiet=0.8, cap=25)   # the action center lists the credit balances from the server, then redraws
        await pipeline(rec, p)
        # the action center is the Agent actions tab; its figures are read the way a person sees them, with the tab open
        await p.pw.click("#opsTabActions")
        await p.until("() => !!document.querySelector('#ops-actions:not(.is-off) .ac-strip b')", what="the Agent actions tab")
        strip = await p.js("() => __bl.QA('#opsActions .ac-strip b').map((b) => __bl.T(b))")
        for i, name in enumerate(ACTION_KEYS):
            rec.put(f"actions.headline.{name}", lead_number(strip[i]) if i < len(strip) else None,
                    f"#operations, Agent actions tab, action center summary (.ac-strip): bold figure {i + 1}, {name.replace('_', ' ')}, after the credit balances have loaded")
        acts = await p.js("() => RCMActions.list().map((a) => ({ type: a.type, status: a.status }))")
        rec.put("actions.list.count", len(acts), "#operations: RCMActions.list().length after the credit balances have loaded")
        for t in sorted({a["type"] for a in acts}):
            rec.put(f"actions.list.type.{t}", sum(1 for a in acts if a["type"] == t), f"#operations: actions of type {t} in RCMActions.list()")
        rec.put("actions.list.waiting", sum(1 for a in acts if a["status"] == "waiting"),
                "#operations, fresh browser: actions in RCMActions.list() still waiting for a person")
        errs = oi_errs + p.take_errors()
        rec.put("operations.errors", len(errs), "#operations and #oi: console errors and uncaught exceptions while the tabs load and settle", detail=errs)


async def pipeline(rec: Recorder, p: Page):
    stages = await p.js("() => RCMPipeline.stages()")
    shown = await p.js("() => Object.fromEntries(__bl.QA('#opsPipeline .pl-stage').map((s) => [s.dataset.stage, `${__bl.T(s.querySelector('.pl-usd'))} · ${__bl.T(s.querySelector('.pl-count'))}`]))")
    rec.put("pipeline.stages.count", len(stages), "#operations: RCMPipeline.stages().length, the steps of the account pipeline")
    for s in stages:
        k, lab = f"pipeline.stage.{s['id']}", f"step {s['label']}"
        rec.put(f"{k}.accounts", s["accounts"], f"RCMPipeline.stages(), {lab}: accounts (this step counts {s['unit']})")
        rec.put(f"{k}.dollars", round(s["dollars"], 2), f"RCMPipeline.stages(), {lab}: dollars, rounded to cents", tol=0.011)
        rec.put(f"{k}.flag", s.get("flag"), f"RCMPipeline.stages(), {lab}: the flag text when the step is building up (null when not flagged)")
        rec.put(f"{k}.shown", shown.get(s["id"]), f"#operations, pipeline board button [data-stage={s['id']}]: dollars and count as shown")
    caption = await p.js("() => __bl.T(document.querySelector('#opsPipeline .pl-caption'))") or ""
    ties = re.search(r"add up to the open AR in Explore for all hospitals, ([\d,]+) accounts and (\$[\d.,]+[KMB]?)", caption)
    holds = re.search(r"hold ([\d,]+) accounts and (\$[\d.,]+[KMB]?) of the ([\d,]+) accounts and (\$[\d.,]+[KMB]?) open", caption)
    accounts, dollars = (ties.group(1), ties.group(2)) if ties else (holds.group(3), holds.group(4)) if holds else (None, None)
    where = "#operations, pipeline caption (.pl-caption)"
    rec.put("pipeline.tieout.ties", bool(ties), f"{where}: true when it says the nine account steps add up to the open AR in Explore")
    rec.put("pipeline.tieout.accounts", accounts, f"{where}: the open accounts it names")
    rec.put("pipeline.tieout.dollars", dollars, f"{where}: the open dollars it names")
    steps = await p.js("""() => { const s = RCMPipeline.stages().filter((o) => !/^Front end/i.test(o.group));
        const a = s.reduce((x, o) => x + o.accounts, 0), d = s.reduce((x, o) => x + o.dollars, 0);
        return { n: s.length, text: `${RCM.num(a)} accounts and ${RCM.usd(d, 1)}` }; }""")
    rec.put("pipeline.tieout.steps", f"{steps['n']} steps: {steps['text']}",
            "RCMPipeline.stages() for every step after the front end, added up and written with the app's RCM.num and RCM.usd(v, 1)")
    rec.put("pipeline.tieout.verified", steps["text"] == f"{accounts} accounts and {dollars}",
            "true when those added-up steps read the same as the caption's accounts and dollars")


# --- KPIs: the values in data.js and the Insights KPI strip --------------------------------------------------------------------
@probe("kpis")
async def kpis(rec: Recorder):
    async with rec.page("#insights") as p:
        d = await p.js("""() => ({ meta: RCM.DATA.meta, kpis: RCM.DATA.kpis.map((k) => ({ id: k.id, label: k.label, value: k.value,
                                   prior: k.prior === undefined ? null : k.prior, target: k.target === undefined ? null : k.target })) })""")
        rec.run.meta.update({k: d["meta"].get(k) for k in ("as_of", "built", "fy", "system")})
        rec.put("data.as_of", d["meta"].get("as_of"), "window.RCM.DATA.meta.as_of (assets/data.js), the data's as-of day")
        rec.put("data.fy_start", d["meta"].get("fy_start"), "window.RCM.DATA.meta.fy_start (assets/data.js), the first day of the fiscal year")
        rec.put("kpi.count", len(d["kpis"]), "window.RCM.DATA.kpis.length (assets/data.js)")
        for k in d["kpis"]:
            for field, what in (("value", ""), ("prior", ", the prior fiscal year to date"), ("target", ", the benchmark (null when there is none)")):
                rec.put(f"kpi.{k['id']}.{field}", k[field], f"window.RCM.DATA.kpis (assets/data.js), {k['label']}: {field}{what}")
        await p.until("() => document.querySelectorAll('#insKpis .kpi').length > 0", what="the Insights KPI strip")
        await p.settle()
        tiles = await p.js(r"""() => __bl.QA('#insKpis .kpi').map((t) => ({ id: t.dataset.kpi, label: __bl.T(t.querySelector('.kpi-label')),
            shown: __bl.parts(t.querySelector('.kpi-value')), delta: __bl.T(t.querySelector('.kpi-row')), note: __bl.T(t.querySelector('.kpi-note')) }))""")
        rec.put("insights.kpis.count", len(tiles), "#insights: tiles in the KPI strip (#insKpis .kpi)")
        for t in tiles:
            where = f"#insights, KPI strip tile [data-kpi={t['id']}] ({t['label']})"
            rec.put(f"insights.kpi.{t['id']}.shown", t["shown"], f"{where}: the value as shown (.kpi-value)")
            rec.put(f"insights.kpi.{t['id']}.delta", t["delta"] or None, f"{where}: the change on the prior year (.kpi-row)")
            rec.put(f"insights.kpi.{t['id']}.note", t["note"] or None, f"{where}: the benchmark or definition line (.kpi-note)")
        errs = p.take_errors()
        rec.put("insights.errors", len(errs), "#insights: console errors and uncaught exceptions while the tab loads and settles", detail=errs)


# =========================================================================================================================
# Reading, comparing and reporting
# =========================================================================================================================
async def read(url: str, groups: list[str], workers: int, headed: bool) -> Run:
    run = Run(url)
    run.sem = asyncio.Semaphore(workers)
    run.downloads.mkdir(parents=True, exist_ok=True)
    try:
        async with async_playwright() as pw:
            run.browser = await pw.chromium.launch(channel="chrome", headless=not headed, downloads_path=str(run.downloads))
            run.meta["browser"] = f"Chrome {run.browser.version}"
            try:
                await asyncio.gather(*(run_probe(run, name) for name in groups))
            finally:
                await run.browser.close()
    finally:
        shutil.rmtree(run.downloads, ignore_errors=True)
    return run


async def run_probe(run: Run, name: str):
    start = time.monotonic()
    try:
        await asyncio.wait_for(PROBES[name](Recorder(run, name)), PROBE_LIMIT_S)
    except asyncio.TimeoutError:
        run.failed[name] = f"stopped after {PROBE_LIMIT_S} s"
    except Exception as e:  # noqa: BLE001 (any failure is reported against the probe's keys)
        run.failed[name] = f"{type(e).__name__}: {str(e).strip().splitlines()[0] if str(e).strip() else ''}"
    run.timing[name] = time.monotonic() - start
    n = sum(1 for v in run.values.values() if v["group"] == name)
    state = f"FAILED, {run.failed[name]}" if name in run.failed else "read"
    print(f"  {name:<11} {n:>4} values  {run.timing[name]:5.1f} s  {state}", flush=True)


def same(a, b, tol) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol if tol is not None else math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y, tol) for x, y in zip(a, b))
    return a == b


def show(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def reachable(url: str):
    """Stops with a clear message when nothing answers at the URL."""
    try:
        with urllib.request.urlopen(Run(url).url, timeout=10) as r:
            r.read(256)
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Nothing answers at {url} ({e}). Start the app first, for example: .venv/bin/python apps/rcm/copilot/server.py")


def groups_from(only: str | None) -> list[str]:
    if not only:
        return list(PROBES)
    names = [g.strip() for g in only.split(",") if g.strip()]
    unknown = [g for g in names if g not in PROBES]
    if unknown:
        sys.exit(f"Unknown group {', '.join(unknown)}. The groups are {', '.join(PROBES)}.")
    return names


def capture(args) -> int:
    groups = groups_from(args.only)
    reachable(args.url)
    out = Path(args.out)
    print(f"Reading {', '.join(groups)} from {args.url} with {args.workers} pages at a time")
    start = time.monotonic()
    run = asyncio.run(read(args.url, groups, args.workers, args.headed))
    secs = time.monotonic() - start
    if run.failed:
        print(f"\n{len(run.failed)} group(s) failed, so {out} was left as it was:")
        for name, why in run.failed.items():
            print(f"  {name}: {why}")
        return 1
    values = run.values
    old = json.loads(out.read_text()) if out.exists() else None
    if args.only and old:
        values = {k: v for k, v in old["values"].items() if v.get("group") not in groups} | values
    doc = {
        "about": "Baseline values of the revenue cycle app, written by apps/rcm/tests/baseline.py capture. Each entry has the value, "
                 "how it was read and the probe group that reads it.",
        "captured": datetime.now().isoformat(timespec="seconds"),
        "url": run.url,
        "browser": f"{run.meta.get('browser', '')}, headless, {VIEWPORT['width']} x {VIEWPORT['height']}",
        "data_built": run.meta.get("built") or (old or {}).get("data_built"),
        "data_as_of": run.meta.get("as_of") or (old or {}).get("data_as_of"),
        "runtime_seconds": round(secs, 1),
        "values": dict(sorted(values.items())),
    }
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(f"\nWrote {len(values)} values to {out} in {secs:.1f} s.")
    return 0


def check(args) -> int:
    path = Path(args.baseline)
    if not path.exists():
        sys.exit(f"{path} does not exist. Run baseline.py capture first.")
    base = json.loads(path.read_text())
    expected = base["values"]
    groups = groups_from(args.only)
    reachable(args.url)
    print(f"Checking {args.url} against {path.name} (captured {base.get('captured')} from {base.get('url')})")
    start = time.monotonic()
    run = asyncio.run(read(args.url, groups, args.workers, args.headed))
    secs = time.monotonic() - start
    got = run.values
    diffs, missing, tally = [], [], {}
    for key, e in expected.items():
        group = e.get("group") or "(none)"
        if args.only and group not in groups:
            continue
        t = tally.setdefault(group, [0, 0, 0])
        t[0] += 1
        if key not in got:
            missing.append(key)
            t[2] += 1
        elif not same(e["value"], got[key]["value"], e.get("tol")):
            diffs.append(key)
            t[1] += 1
    new = sorted(k for k in got if k not in expected)
    checked = sum(t[0] for t in tally.values())
    if run.meta.get("built") and base.get("data_built") and run.meta["built"] != base["data_built"]:
        print(f"\nThe data was rebuilt after the baseline: built {base['data_built']} then, {run.meta['built']} now.")
    if run.failed:
        print(f"\n{len(run.failed)} group(s) failed; their unread keys are listed as not read:")
        for name, why in run.failed.items():
            print(f"  {name}: {why}")
    unknown = sorted(g for g in tally if g not in PROBES)
    if unknown:
        print(f"\nThe baseline has keys of groups that no probe reads any more: {', '.join(unknown)}.")
    print(f"\n  {'group':<11} {'checked':>7} {'different':>9} {'not read':>8}")
    for group in sorted(tally, key=lambda g: list(PROBES).index(g) if g in PROBES else len(PROBES)):
        t = tally[group]
        print(f"  {group:<11} {t[0]:>7} {t[1]:>9} {t[2]:>8}")
    if diffs:
        print(f"\nDifferent ({len(diffs)}):")
        for key in sorted(diffs):
            e = expected[key]
            print(f"  {key}\n      baseline  {show(e['value'])}\n      now       {show(got[key]['value'])}\n      read      {e['how']}")
            if got[key].get("detail"):
                for line in got[key]["detail"][:5]:
                    print(f"      detail    {line}")
    if missing:
        print(f"\nIn the baseline but not read ({len(missing)}):")
        for key in sorted(missing):
            print(f"  {key}  (baseline {show(expected[key]['value'])}; {expected[key]['how']})")
    if new:
        print(f"\nRead but not in the baseline ({len(new)}), not compared; capture --only <group> adds them:")
        for key in new:
            print(f"  {key} = {show(got[key]['value'])}")
    bad = len(diffs) + len(missing)
    verdict = "PASS, every value matches" if not bad and not run.failed else f"FAIL, {len(diffs)} different and {len(missing)} not read"
    print(f"\nChecked {checked} values in {secs:.1f} s. {verdict}.")
    return 0 if not bad and not run.failed else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture the revenue cycle app's baseline values, or check an app against them.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, helptext in (("capture", "read every value and write baseline.json"), ("check", "read every value again and list each difference")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("url", nargs="?", default=DEFAULT_URL, help=f"base URL of the app (default {DEFAULT_URL})")
        sp.add_argument("--only", help=f"comma-separated groups to read: {', '.join(PROBES)}")
        sp.add_argument("--workers", type=int, default=6, help="browser pages open at once (default 6)")
        sp.add_argument("--headed", action="store_true", help="show the browser windows")
        if name == "capture":
            sp.add_argument("--out", default=str(BASELINE), help="where to write (default baseline.json beside this script); with --only, "
                                                                 "the other groups' values are kept from the existing file")
        else:
            sp.add_argument("--baseline", default=str(BASELINE), help="the baseline to compare with (default baseline.json beside this script)")
    args = ap.parse_args()
    return capture(args) if args.cmd == "capture" else check(args)


if __name__ == "__main__":
    sys.exit(main())
